#!/usr/bin/env bash
# Exact Dockerfile/Gunicorn, no studio files, Docker socket, host listener, or network in the test runtime.
set -euo pipefail
candidate=${1:?candidate directory required}
scripts=$(dirname "$(realpath -- "$0")")
readonly revision=a14449054b3de2de6140e100be7d57556b620afb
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
LEX_ROOTLESS_FIXTURE_PASSWORD=$(python3 -c 'import secrets; print(secrets.token_urlsafe(34) + "aZ9!")')
export PCT_SECRET_KEY PCT_BOOTSTRAP_ADMIN_PASSWORD LEX_ROOTLESS_FIXTURE_PASSWORD
runtime=(--network none --user 100:101 --cap-drop ALL --security-opt no-new-privileges
  --mount "type=bind,source=$temp/data,target=/data"
  --env PCT_SECRET_KEY --env PCT_BOOTSTRAP_ADMIN_PASSWORD
  --env IUSENTRA_ROOTLESS_QA_FIXTURE=1 --env LEX_ROOTLESS_FIXTURE_PASSWORD
  --env DATABASE_URL=sqlite:////data/iusentra.sqlite
  --env PCT_HTTPS=false --env IUSENTRA_DISABLE_BACKUP_JOBS=1
  --env IUSENTRA_LEX_PRIVATE_DEMO=0 --env IUSENTRA_STARTUP_GOVERNANCE_AUTORUN=0)
docker run --rm -i "${runtime[@]}" --entrypoint python "$image" - < "$scripts/seed_lex_rootless_fixture.py"
docker run --detach --init --name "$container" "${runtime[@]}" "$image" >/dev/null
unset PCT_SECRET_KEY PCT_BOOTSTRAP_ADMIN_PASSWORD LEX_ROOTLESS_FIXTURE_PASSWORD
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
docker exec -i "$container" python - < "$scripts/verify_lex_gunicorn.py"
docker exec -i "$container" python - < "$scripts/check_authenticated_lex_fixture.py"
