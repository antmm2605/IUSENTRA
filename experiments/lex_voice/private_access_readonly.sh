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
