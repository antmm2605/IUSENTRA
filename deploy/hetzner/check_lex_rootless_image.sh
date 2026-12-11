#!/usr/bin/env bash
# Exact Dockerfile/Gunicorn, no studio files, Docker socket, host listener, or network in the test runtime.
set -euo pipefail
candidate=${1:?candidate directory required}
readonly revision=ad0649294e74cb3e6b46885577d574464cd7151a
test "$(git -C "$candidate" rev-parse HEAD)" = "$revision"
test -z "$(git -C "$candidate" status --porcelain)"
image="iusentra-lex-rootless-qa:${revision:0:12}"
docker build --label "org.opencontainers.image.revision=$revision" --tag "$image" "$candidate"
[[ "$(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$image")" == "$revision" ]]
temp=$(mktemp -d)
container=iusentra-lex-rootless-qa
cleanup() {
  docker rm -f "$container" >/dev/null 2>&1 || true
  sudo rm -rf -- "$temp"
}
trap cleanup EXIT
mkdir "$temp/data"
chmod 0700 "$temp"
sudo chown 100:101 "$temp/data"
PCT_SECRET_KEY=$(python3 -c 'import secrets; print(secrets.token_hex(40))')
PCT_BOOTSTRAP_ADMIN_PASSWORD=$(python3 -c 'import secrets; print(secrets.token_urlsafe(34) + "aZ9!")')
export PCT_SECRET_KEY PCT_BOOTSTRAP_ADMIN_PASSWORD
docker run --detach --init --name "$container" --network none --user 100:101 \
  --cap-drop ALL --security-opt no-new-privileges \
  --mount "type=bind,source=$temp/data,target=/data" \
  --env PCT_SECRET_KEY --env PCT_BOOTSTRAP_ADMIN_PASSWORD \
  --env DATABASE_URL=sqlite:////data/iusentra.sqlite \
  --env PCT_HTTPS=false --env IUSENTRA_DISABLE_BACKUP_JOBS=1 \
  --env IUSENTRA_LEX_PRIVATE_DEMO=0 --env IUSENTRA_STARTUP_GOVERNANCE_AUTORUN=0 \
  "$image" >/dev/null
unset PCT_SECRET_KEY PCT_BOOTSTRAP_ADMIN_PASSWORD
test "$(docker inspect -f '{{.Config.User}}:{{.HostConfig.NetworkMode}}' "$container")" = 100:101:none
ok=0
for unused in $(seq 1 36); do
  [[ "$(docker inspect -f '{{.State.Running}}' "$container")" == true ]] || break
  if docker exec "$container" python -c \
      'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8080/api/pronto", timeout=3).close()' >/dev/null 2>&1; then
    ok=1; break
  fi
  sleep 3
done
if [[ "$ok" != 1 ]]; then
  echo 'LEX_ROOTLESS_READINESS_NOT_CONFIRMED (fixture service only)'
  docker logs "$container" 2>&1 | grep -Ei 'Traceback|ModuleNotFoundError|PermissionError|OperationalError|failed to boot|Address already in use|Read-only file system' | tail -15 || true
  exit 1
fi
docker exec -i "$container" python - <<'PY'
import os
from pathlib import Path
import urllib.request

assert (os.geteuid(), os.getegid()) == (100, 101)
status = Path("/proc/1/status").read_text().splitlines()
assert [line.split()[1:] for line in status if line.startswith("Uid:")] == [["100"] * 4]
with urllib.request.urlopen("http://127.0.0.1:8080/login", timeout=5) as response:
    assert response.status == 200 and b"csrf-token" in response.read(2_000_000)
with urllib.request.urlopen("http://127.0.0.1:8080/api/pronto", timeout=3) as response:
    assert response.status == 200
print("LEX_ROOTLESS_GUNICORN_READY_AND_LOGIN_REACHABLE")
PY
