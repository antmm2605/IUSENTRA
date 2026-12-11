#!/usr/bin/env bash
# Exact app access checks. No file writes, recursive traversal, restart or paths in logs.
set -euo pipefail
export LC_ALL=C
exec 9</opt/iusentra/deploy.lock
flock -sn 9 || { echo LEX_PREFLIGHT_DEPLOY_LOCK_BUSY; exit 75; }
mapfile -t ids < <(docker ps -q --filter label=com.docker.compose.project=iusentra --filter label=com.docker.compose.service=app)
[[ "${#ids[@]}" == 1 ]] || { echo LEX_PREFLIGHT_NO_UNIQUE_APP; exit 1; }
app=${ids[0]}
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]] || { echo LEX_PREFLIGHT_NOT_HEALTHY; exit 1; }
mount=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Type}}|{{.Source}}|{{.RW}}{{end}}{{end}}' "$app")
[[ "$mount" == 'bind|/opt/iusentra/data|true' ]] || { echo LEX_PREFLIGHT_UNEXPECTED_MOUNT; exit 1; }
[[ "$(docker exec "$app" id -u iusentra):$(docker exec "$app" id -g iusentra)" == 100:101 ]] || { echo LEX_PREFLIGHT_UNEXPECTED_RUNTIME_ID; exit 1; }
docker exec "$app" grep -Fq 'os.replace(tmp, p)' /app/pct/cache.py ||
  { echo LEX_PREFLIGHT_SNAPSHOT_WRITER_NOT_VERIFIED; exit 1; }
timeout 12 docker exec -i "$app" python - <<'PY_APP'
import json
import os
from pathlib import Path
import re
import stat

root = Path("/data")
APP_USER = (100, 101)
def checked(path):
    if not path.is_relative_to(root) or path.resolve(strict=False) != path:
        raise ValueError("outside storage contract")
    return path

def file_status(path, requirement):
    try:
        info = path.lstat()
        if requirement == "directory":
            if not stat.S_ISDIR(info.st_mode):
                return "unexpected-type"
        elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            return "unexpected-type"
        mask = {"directory": os.W_OK | os.X_OK, "read-only": os.R_OK,
                "read-write": os.R_OK | os.W_OK}[requirement]
        if os.access(path, mask):
            return "ready"
        return "blocked-root-owned" if (info.st_uid, info.st_gid) == (0, 0) else "blocked-other"
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unavailable"

def id_valid(value):
    return isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,120}", value) is not None

try:
    if os.environ.get("PCT_DATA_ROOT", "/data") != "/data":
        raise ValueError()
    registry = checked(Path(os.environ.get("PCT_TENANTS_REGISTRY", "/data/tenants.json")))
    index = checked(registry.parent / "tenant_user_directory.json")
    if index.stat().st_size > 4_000_000:
        raise ValueError()
    snapshot = json.loads(index.read_text(encoding="utf-8"))
    row = snapshot.get("users", {}).get("admin")
    conflicts = snapshot.get("conflicts", [])
    if not isinstance(row, dict) or not isinstance(conflicts, list):
        raise ValueError()
    if any(isinstance(c, dict) and c.get("key") == "admin" for c in conflicts):
        raise ValueError()
    slug, user_id = row.get("tenant_slug"), row.get("user_id")
    key = row.get("tenant_storage_key") or slug
    role = row.get("ruolo")
    if not all(id_valid(x) for x in (slug, user_id, key)) or row.get("attivo") is not True:
        raise ValueError()
    if role not in {"AMMINISTRATORE", "AVVOCATO"}:
        raise ValueError()
    base = checked(registry.parent / "tenants" / key)
    auth = checked(base / "auth/utenti.json")
    if Path(str(row.get("auth_db") or "")).resolve(strict=True) != auth:
        raise ValueError()
    db = checked(base / "studio.db")
    # The exact indexed account was independently corroborated in prior host QA.
    # Inspect only the two SQLite header format bytes here; a SQLite read-only
    # connection may create -shm/-wal files when they are absent.
    fd = os.open(db, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError()
        format_bytes = os.pread(fd, 2, 18)
    finally:
        os.close(fd)
    if format_bytes not in {b"\x01\x01", b"\x02\x02"}:
        raise ValueError()
    journal = "wal" if format_bytes == b"\x02\x02" else "rollback"
    checks = [
        ("tenant-db-parent", checked(db.parent), "directory"),
        ("tenant-db", db, "read-write"),
        ("tenant-auth-parent", checked(auth.parent), "directory"),
        ("tenant-user-snapshot-source", auth, "read-only"),
        ("tenant-audit-snapshot-source", checked(auth.parent / "audit.json"), "read-only"),
        ("startup-locks", checked(root / ".startup-locks"), "directory"),
        ("directory-index", index, "read-only"),
    ]
    if journal == "wal":
        checks.extend((
            ("tenant-db-wal", checked(db.with_name(db.name + "-wal")), "read-write"),
            ("tenant-db-shm", checked(db.with_name(db.name + "-shm")), "read-write"),
        ))
    backup = checked(Path(os.environ.get("PCT_BACKUP_DIR", "/data/backup")))
    raw = os.environ.get("IUSENTRA_DISABLE_BACKUP_JOBS", "1").strip().casefold() or "1"
    if raw not in {"0", "false", "no", "off", "1", "true", "yes", "on"}:
        raise ValueError()
    active = raw in {"0", "false", "no", "off"}
    if active:
        checks.extend((
            ("app-backup-parent", backup, "directory"),
            ("app-backup-register", checked(backup / "registro.json"), "read-write"),
        ))
    meta = auth.parent.lstat()
    if not stat.S_ISDIR(meta.st_mode):
        raise ValueError()
    snapshot_policy = ("sticky-needs-owner-review" if meta.st_mode & stat.S_ISVTX
                       and meta.st_uid != APP_USER[0] else "parent-replace-permitted-by-mode")
    os.setgroups([])
    os.setgid(APP_USER[1])
    os.setuid(APP_USER[0])
    if (os.geteuid(), os.getegid()) != APP_USER:
        raise ValueError()
    print("LEX_SCOPED_PREFLIGHT", "journal=wal" if journal == "wal" else "journal=rollback",
          "app-backup-env=enabled" if active else "app-backup-env=disabled",
          "auth-snapshots=" + snapshot_policy)
    for label, path, operation in checks:
        print("LEX_SCOPED_ACCESS", label, file_status(path, operation))
except (OSError, ValueError, TypeError, AttributeError):
    print("LEX_SCOPED_PREFLIGHT_CONTRACT_UNVERIFIED")
    raise SystemExit(1) from None
PY_APP
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
echo LEX_SCOPED_PREFLIGHT_HEALTHY_NO_CHANGE
