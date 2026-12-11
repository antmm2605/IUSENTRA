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
[[ "$(docker inspect -f '{{.Config.Image}}' "$app")" != iusentra-app:a14449054b3de2de6140e100be7d57556b620afb ]] ||
  { echo LEX_READING_CANDIDATE_ALREADY_RUNNING_REVIEW; exit 1; }
docker exec "$app" grep -Fq 'intelligence/registro_letture.db' /app/pct/tenant.py
docker exec "$app" python -c 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8080/api/pronto", timeout=4).close()'
timeout 15 docker exec -i "$app" python - <<'PY_APP'
"""Read-only, bounded checks of known IUSENTRA web storage roles."""
from collections import Counter
import json
import os
from pathlib import Path
import re
import stat

UID, GID = 100, 101
TOKEN = re.compile(r"[A-Za-z0-9_-]{1,120}\Z")
R, W, X = os.R_OK, os.W_OK, os.X_OK


def safe(root, path):
    return path != root and path.is_relative_to(root) and path.resolve(strict=False) == path


def tenant_bases(root, rows):
    if not isinstance(rows, dict) or not 1 <= len(rows) <= 64:
        raise ValueError("registry-shape")
    bases = []
    for slug, row in rows.items():
        state = row.get("stato")
        if state in {"SOSPESO", "SCADUTO"}:
            continue
        if state not in {"ATTIVO", "TRIAL"} or not TOKEN.fullmatch(slug):
            raise ValueError("tenant-state")
        config = row.get("db_config") or {}
        key = row.get("storage_key") or config.get("directory_dati") or slug
        if not isinstance(key, str):
            raise ValueError("tenant-key")
        base = root / "tenants" / key if TOKEN.fullmatch(key) else Path(key)
        if base.parent != root / "tenants" or not safe(root, base) or base in bases:
            raise ValueError("tenant-storage-unverified")
        if not base.is_dir():
            raise ValueError("tenant-storage-absent")
        bases.append(base)
    if not bases:
        raise ValueError("no-active-scope")
    return bases


def requirements(base):
    items = []
    for label, relative in (("pec", "email/pec_audit.sqlite"),
                            ("reading-queue", "intelligence/registro_letture.db")):
        data = base / relative
        items += [(label + "-parent", data.parent, W | X, "dir"),
                  (label + "-sqlite", data, R | W, "file")]
        for suffix in ("-wal", "-shm", "-journal"):
            marker = data.with_name(data.name + suffix)
            if os.path.lexists(marker):
                items.append((label + "-" + suffix[1:], marker, R | W, "file"))
    return items

def check(root, path, mode, kind):
    if not safe(root, path):
        return "unexpected-path"
    try:
        info = path.lstat()
    except FileNotFoundError:
        return "missing"
    except PermissionError:
        return "inaccessible-parent"
    if kind == "dir":
        if not stat.S_ISDIR(info.st_mode):
            return "unexpected-type"
        if info.st_mode & stat.S_ISVTX and info.st_uid != UID:
            return "sticky-review"
    elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        return "unexpected-type"
    if os.access(path, mode):
        return "ready"
    if (info.st_uid, info.st_gid) == (0, 0):
        return "blocked-root-owned"
    return "blocked-other"


def main():
    root = Path("/data")
    registry = Path(os.environ.get("PCT_TENANTS_REGISTRY", "/data/tenants.json"))
    if registry != root / "tenants.json" or not safe(root, registry):
        raise ValueError("registry-location")
    fd = os.open(registry, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 4_000_000:
            raise ValueError("registry-type")
        bases = tenant_bases(root, json.loads(f.read(4_000_001)))
    checks = [entry for base in bases for entry in requirements(base)]
    os.setgroups([])
    os.setgid(GID)
    os.setuid(UID)
    assert (os.geteuid(), os.getegid(), os.getgroups()) == (UID, GID, [])
    counts = Counter((role, check(root, p, mask, kind)) for role, p, mask, kind in checks)
    print("LEX_READING_SCOPE_COUNT", len(bases))
    for (role, outcome), n in sorted(counts.items()):
        print("LEX_READING_WRITER", role, outcome, n)
    print("LEX_READING_WRITERS_READ_ONLY", "all-ready" if all(k[1] == "ready" for k in counts) else "review-needed")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, AttributeError, AssertionError, RuntimeError):
        print("LEX_READING_WRITER_SCOPE_UNVERIFIED")
        raise SystemExit(1) from None
PY_APP
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
echo LEX_READING_WRITERS_APP_HEALTHY_NO_CHANGE
