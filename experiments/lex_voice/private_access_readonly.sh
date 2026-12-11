#!/usr/bin/env bash
# Readiness only: do not mutate a service, endpoint, Docker object or network.
set -euo pipefail
if [[ ! -r /opt/iusentra/deploy.lock ]]; then
  echo 'SKIP: release lock unavailable'
  exit 0
fi
exec 9</opt/iusentra/deploy.lock
if ! flock -sn 9; then
  echo 'SKIP: release lock unavailable'
  exit 0
fi
app=$(docker ps -q --filter label=com.docker.compose.service=app)
if [[ "$app" =~ ^[0-9a-f]{12}$ ]] &&
  [[ $(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$app") == healthy ]]; then
  echo 'APP_HEALTHY yes'
else
  echo 'APP_HEALTHY no'
fi
awk '/^MemAvailable:/ {good=($2 >= 6291456)} END {print "RAM_GUARD", good ? "pass" : "fail"}' /proc/meminfo
df -Pk /var/lib/docker | awk 'END {print "DISK_GUARD", (NR == 2 && $4 >= 12582912) ? "pass" : "fail"}'
awk -v n="$(getconf _NPROCESSORS_ONLN)" '{ok=(n >= 4 && $1 < n * 0.40 && $2 < n * 0.50)} END{print "LOAD_GUARD", ok ? "pass" : "fail"}' /proc/loadavg

if ! [[ "$app" =~ ^[0-9a-f]{12}$ ]]; then
  echo 'APP_SOCKET_IDENTITY not-confirmed'
  exit 0
fi
if timeout 5 docker info --format '{{json .SecurityOptions}}' | grep -Eqi 'name=(userns|rootless)'; then
  echo 'APP_SOCKET_IDENTITY userns-mapping-needs-review'
  exit 0
fi
# Read effective IDs inside the PID namespace. Never print process arguments.
timeout 5 docker exec -i "$app" python - <<'PY'
from pathlib import Path
import pwd

runtime = pwd.getpwnam("iusentra")
expected = (runtime.pw_uid, runtime.pw_gid)
print(f"APP_SOCKET_EXPECTED uid={expected[0]} gid={expected[1]}")
found = set()
for process in Path("/proc").iterdir():
    if not process.name.isdecimal():
        continue
    try:
        labels = (process / "cmdline").read_bytes().split(b"\0")[:4]
        if not any(b"gunicorn" in part.rsplit(b"/", 1)[-1].lower().split(b" ", 1)[0] for part in labels):
            continue
        status = {line.split(":", 1)[0]: line.split(":", 1)[1].split()
                  for line in (process / "status").read_text().splitlines() if ":" in line}
        found.add((int(status["Uid"][1]), int(status["Gid"][1])))
    except (OSError, KeyError, ValueError, IndexError):
        continue
print("APP_SOCKET_OBSERVED", ",".join(f"{uid}:{gid}" for uid, gid in sorted(found)) or "not-seen")
if expected[0] > 0 and expected[1] > 0 and found == {expected}:
    print(f"APP_SOCKET_IDENTITY verified uid={expected[0]} gid={expected[1]}")
else:
    print("APP_SOCKET_IDENTITY not-confirmed")
PY
if timeout 5 docker inspect -f '{{range .Mounts}}{{println .Destination}}{{end}}' "$app" | grep -Fxq /run/iusentra-lex-voice; then
  echo 'DEMO_SOCKET_MOUNT configured'
else
  echo 'DEMO_SOCKET_MOUNT absent'
fi

mount=$(timeout 5 docker inspect -f '{{range .Mounts}}{{if eq .Destination "/host/opt/iusentra"}}{{.Source}}|{{.RW}}{{end}}{{end}}' "$app")
if [[ "$mount" == '/opt/iusentra|false' ]]; then
  echo 'APP_EXISTING_HOST_BIND readonly-verified'
else
  echo 'APP_EXISTING_HOST_BIND not-confirmed'
fi
# Do not emit any other environment entries, credentials, or log lines.
driver=$(awk -F= '$1=="IUSENTRA_DEPLOY_DRIVER" && ($2=="portainer" || $2=="compose"){print $2}' /opt/iusentra/.env.hetzner | tail -1)
if [[ "$driver" == portainer || "$driver" == compose ]]; then
  printf 'APP_DEPLOY_DRIVER %s\n' "$driver"
else
  echo 'APP_DEPLOY_DRIVER not-confirmed'
fi
started=$(timeout 5 docker inspect -f '{{.State.StartedAt}}' "$app")
if fallback=$(timeout 8 docker logs --since "$started" "$app" 2>&1 | awk '
  match($0, /Volume host non compatibile con scrittura come iusentra su [^;]+;.*continuo come root/) {
    path = substr($0, RSTART, RLENGTH)
    sub(/^.*come iusentra su /, "", path)
    sub(/;.*$/, "", path)
    last = path
  }
  END { print last }
'); then
  case "$fallback" in
    '') echo 'APP_PRIVILEGE_FALLBACK not-observed' ;;
    /data|/data/search|/data/system/installation|/data/system/installation/keys)
      printf 'APP_PRIVILEGE_FALLBACK_DIR %s\n' "$fallback" ;;
    /data/tenants|/data/tenants/*) echo 'APP_PRIVILEGE_FALLBACK_DIR tenant-tree-redacted' ;;
    /data/*) echo 'APP_PRIVILEGE_FALLBACK_DIR data-child-redacted' ;;
    *) echo 'APP_PRIVILEGE_FALLBACK_DIR unexpected-redacted' ;;
  esac
  case "$fallback" in
    /data|/data/*)
      parent_mount=$(timeout 5 docker inspect -f '{{range .Mounts}}{{println .Destination .RW}}{{end}}' "$app" |
        awk -v p="$fallback" '($1==p || index(p,$1"/")==1) && length($1)>n { n=length($1); mode=$2; base=$1 }
          END { if(n) print (base=="/data" ? "data-root" : "another-ancestor"), (mode=="true" ? "read-write" : "read-only"); else print "none" }')
      printf 'APP_FALLBACK_PARENT_MOUNT %s\n' "$parent_mount"
      # Only report whether deployed source has a literal reference; never print names or matching lines.
      if [[ "$fallback" =~ ^/data/[A-Za-z0-9._-]{3,100}$ ]] && git -C /opt/iusentra/repo rev-parse --verify HEAD >/dev/null 2>&1; then
        set +e
        timeout 8 git -C /opt/iusentra/repo grep -q -I -F -e "$fallback" -e "\"${fallback##*/}\"" HEAD -- docker deploy pct web lex 2>/dev/null
        hit=$?
        set -e
        case "$hit" in
          0)
            echo 'APP_FALLBACK_LITERAL_SOURCE reference-found'
            # Only relative, tracked source filenames (already public); never print matching contents.
            (
              timeout 8 git -C /opt/iusentra/repo grep -l -I -F -e "$fallback" -e "\"${fallback##*/}\"" HEAD -- docker deploy pct web lex 2>/dev/null || true
            ) | awk '/^HEAD:(docker|deploy|pct|web|lex)\/[A-Za-z0-9_.\/-]+\.(py|sh|yml|yaml|toml|json)$/ && count++ < 10 {
              sub(/^HEAD:/, ""); print "APP_FALLBACK_PUBLIC_CODE_FILE", $0
            }'
            ;;
          1) echo 'APP_FALLBACK_LITERAL_SOURCE none-observed' ;;
          *) echo 'APP_FALLBACK_LITERAL_SOURCE unavailable' ;;
        esac
      fi
      declared_mount=$(timeout 5 docker inspect -f '{{range .Mounts}}{{println .Destination .RW}}{{end}}' "$app" |
        awk -v p="$fallback" '$1==p && $2=="true"{print "read-write"} $1==p && $2=="false"{print "read-only"}')
      case "$declared_mount" in
        read-write|read-only) printf 'APP_FALLBACK_EXACT_MOUNT %s\n' "$declared_mount" ;;
        *) echo 'APP_FALLBACK_EXACT_MOUNT none' ;;
      esac
      timeout 8 docker exec --user 100:101 "$app" python -c '
import os, stat, sys
from pathlib import PurePosixPath, Path
raw = sys.argv[1]
candidate = PurePosixPath(raw)
if len(raw) > 1024 or not candidate.is_relative_to("/data") or ".." in candidate.parts:
    print("APP_PRIVILEGE_DIR_READONLY invalid")
    raise SystemExit(0)
try:
    info = Path(raw).lstat()
except OSError:
    print("APP_PRIVILEGE_DIR_READONLY missing-or-inaccessible")
    raise SystemExit(0)
known = {"agenda", "backups", "backup", "cache", "clienti", "collaboration", "ctu",
         "diagnostics", "email", "fascicoli", "firma", "giurisprudenza", "intelligence",
         "normativa", "notifiche", "ocr", "pat", "pct", "pdp", "portale", "presidio",
         "ptt", "scanner", "scadenziario", "scheduler", "search", "system", "tenants", "tmp",
         "uploads", "workflow", "lex", "logs", "temp", "lost+found"}
root = candidate.parts[2] if len(candidate.parts) >= 3 else ""
print("APP_PRIVILEGE_ALLOWED_CATEGORY", root if root in known else "redacted",
      "top-level" if len(candidate.parts) == 3 else "nested")
print("APP_PRIVILEGE_DIR_METADATA", "root-owned" if info.st_uid == 0 else "non-root-owner",
      "mode=" + oct(stat.S_IMODE(info.st_mode)))
selected = (
    "PCT_AGENDA_DB",
    "PCT_AUDIT_DB",
    "PCT_AUTH_DB",
    "PCT_BACKUP_DIR",
    "PCT_CALENDAR_SYNC_DB",
    "PCT_CLIENTI_DB",
    "PCT_CONDIVISIONI_DB",
    "PCT_EMAIL_DB",
    "PCT_EMAIL_ORDINARIA_DB",
    "PCT_FASCICOLI_ARCH",
    "PCT_FASCICOLI_DB",
    "PCT_FASCICOLI_DOCS",
    "PCT_FATTURAZIONE_DB",
    "PCT_GIURISPRUDENZA_DB",
    "PCT_LEGAL_INTELLIGENCE_DB",
    "PCT_LEGAL_SKILLS_PROFILE_DB",
    "PCT_LEGAL_SKILLS_RUNS_DB",
    "PCT_LEGAL_SKILLS_SCHEDULED_DB",
    "PCT_LEX_OFFICIAL_DB",
    "PCT_LEX_OFFICIAL_JSONL",
    "PCT_MESSAGGI_DB",
    "PCT_NORMATIVE_TABLES_DB",
    "PCT_NORMATTIVA_DB",
    "PCT_NORMATTIVA_JSONL",
    "PCT_NOTE_FALDONE_DB",
    "PCT_NOTIFICATIONS_DB",
    "PCT_NOTIFICHE_LOG",
    "PCT_OCR_QUEUE_DB",
    "PCT_PAGAMENTI_DIR",
    "PCT_PORTALE_DB",
    "PCT_PORTALE_IMPORT_LOG_DB",
    "PCT_PORTALE_UPLOADS",
    "PCT_PRACTICE_ENGINE_DB",
    "PCT_PREVENTIVI_DB",
    "PCT_PRIVACY_DB",
    "PCT_REDACTION_ASSISTANT_DB",
    "PCT_SCADENZIARIO_DB",
    "PCT_SEARCH_INDEX",
    "PCT_SOGGETTI_DB",
    "PCT_SOGGETTI_PARTI_DB",
    "PCT_STUDIO_CONFIG",
    "PCT_SUPPORT_DB",
    "PCT_TELEMATICO_DB",
    "PCT_TEMPLATE_ATTI_DB",
    "PCT_TEMPLATE_ATTI_PREFS_DB",
    "PCT_TENANTS_REGISTRY",
    "PCT_TIMESHEET_DB",
    "PCT_TIME_TRACKING_DB",
    "PCT_UFFICI_DB",
    "PCT_VALIDATION_RUNS_DB",
    "PCT_WIZARD_PRO_DB",
    "PCT_WORKSPACE_INTELLIGENCE_DB",
)
settings = []
for key in selected:
    value = os.getenv(key, "")
    if value.startswith("/data/") and PurePosixPath(value).is_relative_to(candidate):
        settings.append(key)
print("APP_FALLBACK_STORAGE_SETTING", ",".join(settings) or "none-in-allowlist")
print("APP_FALLBACK_HIDDEN", "yes" if candidate.name.startswith(".") else "no")
if not stat.S_ISDIR(info.st_mode):
    print("APP_PRIVILEGE_DIR_READONLY non-directory-or-symlink")
else:
    print("APP_PRIVILEGE_DIR_READONLY", "owner-match" if info.st_uid == os.geteuid() else "owner-other",
          "group-match" if info.st_gid == os.getegid() else "group-other",
          "writable-now" if os.access(raw, os.W_OK | os.X_OK) else "not-writable-now")
' "$fallback" ;;
  esac
else
  echo 'APP_PRIVILEGE_FALLBACK unreadable'
fi

# Read only the existing tenant directory index, not authentication records/password hashes.
# Return one aggregate status for the repository's conventional "admin" login, no identity fields.
timeout 5 docker exec -i "$app" python - <<'PY'
import json
import os
import re
from pathlib import Path

root = Path(os.environ.get("PCT_DATA_ROOT") or "/data")
registry = Path(os.environ.get("PCT_TENANTS_REGISTRY") or root / "tenants.json")
index = registry.parent / "tenant_user_directory.json"
try:
    if not index.resolve().is_relative_to(root.resolve()) or index.stat().st_size > 4_000_000:
        raise ValueError()
    snapshot = json.loads(index.read_text(encoding="utf-8"))
    user = snapshot.get("users", {}).get("admin")
    conflicts = snapshot.get("conflicts", [])
    if not isinstance(conflicts, list):
        raise ValueError()
    conflict = any(isinstance(c, dict) and c.get("key") == "admin" for c in conflicts)
    if conflict:
        result = "ambiguous"
    elif not isinstance(user, dict):
        result = "not-in-index"
    elif (user.get("attivo") is not True
          or user.get("ruolo") not in {"AMMINISTRATORE", "AVVOCATO"}
          or not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", str(user.get("user_id") or ""))
          or not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", str(user.get("tenant_slug") or ""))):
        result = "not-eligible"
    else:
        result = "one-indexed-eligible"
except (OSError, ValueError, TypeError, AttributeError):
    result = "index-unavailable"
print("LEX_PILOT_BOOTSTRAP_ACCOUNT", result)
PY


# Rehearse the deployed entrypoint's exact path selection without making its write probes.
timeout 12 docker exec -i "$app" python - <<'PY'
import os
import runpy
import stat

scope = runpy.run_path("/app/docker/entrypoint.py", run_name="lex_permission_preflight")
uid, gid = scope["_resolve_identity"]()
paths = scope["_candidate_write_roots"]()
if (uid, gid) != (100, 101) or not paths or len(paths) > 20 or any(
    not p.is_relative_to("/data") or p.resolve() != p for p in paths
):
    print("APP_STARTUP_PERMISSION_REHEARSAL unverified-paths")
    raise SystemExit(0)

os.setgroups([])
os.setgid(gid)
os.setuid(uid)
writable = missing = blocked = 0
for path in paths:
    try:
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode) and os.access(path, os.W_OK | os.X_OK):
            writable += 1
        else:
            blocked += 1
    except FileNotFoundError:
        missing += 1
    except OSError:
        blocked += 1
print("APP_STARTUP_PERMISSION_REHEARSAL", f"dirs={len(paths)} writable={writable} missing={missing} blocked={blocked}")
PY

# Corroborate only the nominated bootstrap actor with current authoritative metadata.
# No password hashes, personal/user/tenant IDs, or paths are sent back.
timeout 10 docker exec -i "$app" python - <<'PY'
import contextlib
import json
import os
import re
import sqlite3
from pathlib import Path

def safe_id(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,120}", value) is not None

try:
    root = Path(os.environ.get("PCT_DATA_ROOT") or "/data").resolve(strict=True)
    tenants = Path(os.environ.get("PCT_TENANTS_REGISTRY") or root / "tenants.json")
    index = (tenants.parent / "tenant_user_directory.json").resolve(strict=True)
    if not index.is_relative_to(root) or index.stat().st_size > 4_000_000:
        raise ValueError()
    snapshot = json.loads(index.read_text(encoding="utf-8"))
    conflicts = snapshot.get("conflicts", [])
    user = snapshot.get("users", {}).get("admin")
    if not isinstance(conflicts, list) or not isinstance(user, dict):
        raise ValueError()
    if any(isinstance(c, dict) and c.get("key") == "admin" for c in conflicts):
        print("LEX_PILOT_NATIVE_ACCOUNT ambiguous")
        raise SystemExit(0)
    slug, user_id = user.get("tenant_slug"), user.get("user_id")
    key = user.get("tenant_storage_key") or slug
    role = user.get("ruolo")
    if not all(safe_id(x) for x in (slug, user_id, key)) or user.get("attivo") is not True or role not in {"AMMINISTRATORE", "AVVOCATO"}:
        raise ValueError()
    base = (tenants.parent / "tenants" / key).resolve(strict=True)
    if not base.is_relative_to(root / "tenants"):
        raise ValueError()
    auth_file = (base / "auth/utenti.json").resolve(strict=True)
    if not auth_file.is_relative_to(base) or Path(str(user.get("auth_db") or "")).resolve(strict=True) != auth_file:
        raise ValueError()
    db = (base / "studio.db").resolve(strict=True)
    if not db.is_relative_to(base):
        raise ValueError()
    with contextlib.closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=1)) as conn:
        rows = conn.execute("SELECT id, username, ruolo, attivo, tenant_slug FROM utenti WHERE username = ? COLLATE NOCASE LIMIT 2", ("admin",)).fetchall()
    result = "one-corroborated-eligible" if rows == [(user_id, "admin", role, 1, slug)] else "not-corroborated"
except (OSError, sqlite3.Error, TypeError, ValueError, AttributeError):
    result = "read-only-verification-unavailable"
print("LEX_PILOT_NATIVE_ACCOUNT", result)
PY

# Read-only classification of required storage versus the entrypoint's broad tree scan.
timeout 15 docker exec -i "$app" python - <<'PY_APP_WRITE_CONTRACT'
"""Read-only rehearsal of app storage permissions under the intended runtime UID."""
from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping
from pathlib import Path
import stat

PATH_KEYS = (
    "PCT_AGENDA_DB",
    "PCT_AUDIT_DB",
    "PCT_AUTH_DB",
    "PCT_BACKUP_DIR",
    "PCT_CALENDAR_SYNC_DB",
    "PCT_CLIENTI_DB",
    "PCT_CONDIVISIONI_DB",
    "PCT_EMAIL_DB",
    "PCT_EMAIL_ORDINARIA_DB",
    "PCT_FASCICOLI_ARCH",
    "PCT_FASCICOLI_DB",
    "PCT_FASCICOLI_DOCS",
    "PCT_FATTURAZIONE_DB",
    "PCT_GIURISPRUDENZA_DB",
    "PCT_LEGAL_INTELLIGENCE_DB",
    "PCT_LEGAL_SKILLS_PROFILE_DB",
    "PCT_LEGAL_SKILLS_RUNS_DB",
    "PCT_LEGAL_SKILLS_SCHEDULED_DB",
    "PCT_LEX_OFFICIAL_DB",
    "PCT_LEX_OFFICIAL_JSONL",
    "PCT_MESSAGGI_DB",
    "PCT_NORMATIVE_TABLES_DB",
    "PCT_NORMATTIVA_DB",
    "PCT_NORMATTIVA_JSONL",
    "PCT_NOTE_FALDONE_DB",
    "PCT_NOTIFICATIONS_DB",
    "PCT_NOTIFICHE_LOG",
    "PCT_OCR_QUEUE_DB",
    "PCT_PAGAMENTI_DIR",
    "PCT_PORTALE_DB",
    "PCT_PORTALE_IMPORT_LOG_DB",
    "PCT_PORTALE_UPLOADS",
    "PCT_PRACTICE_ENGINE_DB",
    "PCT_PREVENTIVI_DB",
    "PCT_PRIVACY_DB",
    "PCT_REDACTION_ASSISTANT_DB",
    "PCT_SCADENZIARIO_DB",
    "PCT_SEARCH_INDEX",
    "PCT_SOGGETTI_DB",
    "PCT_SOGGETTI_PARTI_DB",
    "PCT_STUDIO_CONFIG",
    "PCT_SUPPORT_DB",
    "PCT_TELEMATICO_DB",
    "PCT_TEMPLATE_ATTI_DB",
    "PCT_TEMPLATE_ATTI_PREFS_DB",
    "PCT_TENANTS_REGISTRY",
    "PCT_TIMESHEET_DB",
    "PCT_TIME_TRACKING_DB",
    "PCT_UFFICI_DB",
    "PCT_VALIDATION_RUNS_DB",
    "PCT_WIZARD_PRO_DB",
    "PCT_WORKSPACE_INTELLIGENCE_DB",
)
DIRECTORY_KEYS = frozenset({"PCT_BACKUP_DIR", "PCT_FASCICOLI_DOCS", "PCT_FASCICOLI_ARCH",
                            "PCT_PORTALE_UPLOADS", "PCT_PAGAMENTI_DIR"})
TENANT_DIRS = (
    "auth", "clienti", "fascicoli", "fascicoli/documenti", "fascicoli/archivio",
    "fascicoli/practice_engine", "fascicoli/practice_engine/receipts",
    "fascicoli/practice_engine/evidence_packs", "agenda", "scadenziario", "timesheet",
    "fatturazione", "messaggi", "backup", "notifiche", "notifications", "pagamenti",
    "portale", "portale/uploads", "penale", "telematico", "privacy", "condivisioni",
    "template_atti", "wizard_pro", "intelligence", "search", "config", "preventivi",
    "email", "soggetti", "studio_data", "studio_data/db", "studio_data/vectors",
    "studio_data/memory", "studio_data/memory/facts", "studio_data/memory/timeline",
    "studio_data/memory/profiles", "studio_data/memory/economic", "studio_data/documents",
    "studio_data/attachments", "studio_data/cache", "studio_data/jobs", "studio_data/backups",
    "studio_data/audit", "studio_data/keys",
)
TENANT_FILES = ("studio.db", "auth/utenti.json", "config/studio.json")


class ContractUnknown(ValueError):
    """Report a safe status, not a path."""


def storage_contract(root: Path, settings: Mapping[str, str]) -> dict[Path, bool]:
    """Declared paths, with True for directories and False for files. Never create them."""
    root = root.resolve(strict=True)
    entries = {root: True, root / "search": True, root / "system/installation": True,
               root / "system/installation/keys": True}

    def add(raw: Path, directory: bool, *, permit_external: bool = False):
        if not raw.is_absolute():
            raise ContractUnknown("relative-storage-setting")
        path = raw.resolve(strict=False)
        if not path.is_relative_to(root):
            if permit_external:
                # A separately managed path must be assessed before claiming readiness.
                raise ContractUnknown("external-storage-setting-needs-review")
            raise ContractUnknown("tenant-storage-outside-root")
        previous = entries.get(path)
        if previous is not None and previous != directory:
            raise ContractUnknown("path-kind-conflict")
        entries[path] = directory

    for key in PATH_KEYS:
        value = settings.get(key)
        if value:
            add(Path(value), key in DIRECTORY_KEYS or key.endswith(("_DIR", "_UPLOADS")),
                permit_external=True)
    db = settings.get("DATABASE_URL", "")
    if db.startswith("sqlite:////"):
        add(Path(db.removeprefix("sqlite:///")), False, permit_external=True)

    registry = Path(settings.get("PCT_TENANTS_REGISTRY") or root / "tenants.json")
    add(registry, False)
    if not registry.is_file() or registry.stat().st_size > 4_000_000:
        raise ContractUnknown("tenant-registry-unavailable")
    rows = json.loads(registry.read_text(encoding="utf-8"))
    if not isinstance(rows, dict) or not rows or len(rows) > 250:
        raise ContractUnknown("tenant-registry-shape")
    for slug, tenant in rows.items():
        if not isinstance(tenant, dict):
            raise ContractUnknown("tenant-registry-entry")
        storage_key = str(tenant.get("storage_key") or "").strip()
        cfg = tenant.get("db_config") or {}
        if not isinstance(cfg, dict):
            raise ContractUnknown("tenant-config-shape")
        if storage_key:
            location = Path(storage_key)
            base = location if location.is_absolute() else registry.parent / "tenants" / location
        else:
            legacy = str(cfg.get("directory_dati") or "").strip()
            base = Path(legacy) if legacy else registry.parent / "tenants" / slug
        add(base, True)
        for directory in TENANT_DIRS:
            add(base / directory, True)
        for file in TENANT_FILES:
            add(base / file, False)
    return entries


def writable(path: Path, directory: bool, access: Callable = os.access) -> bool:
    """Check current identity's effective access; no file probe or chown."""
    candidate, expect_dir = path, directory
    while True:
        try:
            mode = candidate.stat().st_mode
            expected = stat.S_ISDIR(mode) if expect_dir else stat.S_ISREG(mode)
            if not expected or not access(candidate, os.W_OK | (os.X_OK if expect_dir else 0)):
                return False
            # Replacing a JSON snapshot also needs a writable parent directory.
            return expect_dir or access(candidate.parent, os.W_OK | os.X_OK)
        except FileNotFoundError:
            parent = candidate.parent
            if parent == candidate:
                return False
            candidate, expect_dir = parent, True
        except OSError:
            return False


def assess(root: Path, settings: Mapping[str, str], fallback: Path | None, access: Callable = os.access):
    contract = storage_contract(root, settings)
    related = False
    if fallback is not None:
        bad_root = fallback.resolve(strict=True)
        related = any(p.is_relative_to(bad_root) for p in contract)
    blocked = sum(not writable(path, is_dir, access) for path, is_dir in contract.items())
    return len(contract), blocked, related


import runpy
from collections import Counter

try:
    scope = runpy.run_path("/app/docker/entrypoint.py", run_name="lex_permission_classify")
    uid, gid = scope["_resolve_identity"]()
    root = Path("/data").resolve(strict=True)
    candidates = scope["_candidate_write_roots"]()
    if (uid, gid) != (100, 101) or not candidates or len(candidates) > 20 or any(
        not p.is_relative_to(root) or p.resolve() != p for p in candidates
    ):
        raise ContractUnknown("entrypoint-selection-not-verified")
    os.setgroups([])
    os.setgid(gid)
    os.setuid(uid)
    settings = {key: os.getenv(key, "") for key in (*PATH_KEYS, "DATABASE_URL", "PCT_TENANTS_REGISTRY")}
    declared = storage_contract(root, settings)
    blocked = [p for p, is_dir in declared.items() if not writable(p, is_dir)]
    counters = Counter()
    for path in candidates:
        if writable(path, True):
            continue
        required = any(p.is_relative_to(path) for p in declared)
        if os.statvfs(path).f_flag & os.ST_RDONLY:
            counters["read-only-required" if required else "read-only-not-declared"] += 1
        else:
            counters["read-write-required" if required else "read-write-not-declared"] += 1
    # Deduplicate the nearest real filesystem barriers: many missing paths may share one denominator.
    # Report only ordinary runtime role categories, never any path, file data or tenant name.
    barriers = {}
    def category(path):
        rel = path.relative_to(root).parts
        name = rel[0] if rel else ""
        if name == "tenants":
            tenant_area = rel[2] if len(rel) > 2 else ""
            if tenant_area in {"auth", "config", "search", "studio.db", "studio_data"}:
                return "tenant-runtime"
            if tenant_area in {"fascicoli", "clienti", "soggetti", "portale", "email",
                               "notifiche", "fatturazione", "telematico", "agenda", "scadenziario",
                               "messaggi", "notifications", "preventivi", "pagamenti", "penale"}:
                return "tenant-business"
            return "tenant-other"
        if name in {"auth", "config", "search", "system", ".startup-locks", "tenants.json"}:
            return "central-runtime"
        if name in {"backup", "normativa", "fonti_ufficiali"}:
            return "central-source-or-backup"
        return "central-other"

    for requested in blocked:
        existing = requested
        missing = False
        while not existing.exists() and existing != root:
            missing = True
            existing = existing.parent
        try:
            st = existing.lstat()
            owner = "root" if st.st_uid == 0 else "app" if st.st_uid == uid else "other"
            perm = "%03o" % stat.S_IMODE(st.st_mode)
            mount_mode = "ro" if os.statvfs(existing).f_flag & os.ST_RDONLY else "rw"
            if missing:
                barriers[existing] = (category(existing), "missing-under", owner, perm, mount_mode)
            elif stat.S_ISDIR(st.st_mode):
                barriers[existing] = (category(existing), "directory", owner, perm, mount_mode)
            elif not os.access(existing.parent, os.W_OK | os.X_OK):
                par = existing.parent
                pst = par.lstat()
                powner = "root" if pst.st_uid == 0 else "app" if pst.st_uid == uid else "other"
                barriers[par] = (category(par), "parent", powner, "%03o" % stat.S_IMODE(pst.st_mode), mount_mode)
            else:
                barriers[existing] = (category(existing), "file", owner, perm, mount_mode)
        except OSError:
            barriers[existing] = (category(existing), "inaccessible", "unknown", "unknown", "unknown")
    print("APP_CONTRACT_BARRIERS", len(barriers))
    for labels, count in sorted(Counter(barriers.values()).items()):
        print("APP_CONTRACT_BARRIER_CLASS", *labels, count)
    for path in candidates:
        if writable(path, True) or not any(p.is_relative_to(path) for p in declared):
            continue
        rel = path.relative_to(root).parts
        name = rel[0] if len(rel) == 1 else ""
        if name in {"auth", "config", "search", "system", ".startup-locks", "backup", "tenants", "normativa", "fonti_ufficiali"}:
            print("APP_DECLARED_STARTUP_ROOT", name)
        else:
            print("APP_DECLARED_STARTUP_ROOT", "other")

    print("APP_WRITE_CONTRACT", f"declared={len(declared)} blocked={len(blocked)}")
    for kind in ("read-write-required", "read-write-not-declared", "read-only-required", "read-only-not-declared"):
        print("APP_ENTRYPOINT_PERM_CLASS", kind, counters[kind])
    print("APP_WRITE_CONTRACT_RELEASE", "metadata-writable" if not blocked else "not-ready")
except ContractUnknown as exc:
    print("APP_WRITE_CONTRACT_RELEASE inconclusive", str(exc))
except (OSError, ValueError, TypeError):
    print("APP_WRITE_CONTRACT_RELEASE inconclusive metadata-unavailable")
PY_APP_WRITE_CONTRACT
