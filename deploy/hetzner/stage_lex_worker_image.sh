#!/usr/bin/env bash
# Worker image staging only: no enrollment, config, mount, app restart, or listening socket.
set -euo pipefail
export LC_ALL=C
readonly revision=40df13b0f955b35ac64868152d3a5b764c857ead
readonly tag=iusentra-lex-voice-private:40df13b0f955
readonly image=sha256:3ed4e811da3a91b358e5286b4cd714e0644ebdde61349031244c37388554b890
readonly root=/opt/iusentra/import
readonly lock=/opt/iusentra/deploy.lock
# Read the exact, bounded artifact stream after checking the deployment lock and capacity.
[[ -d "$root" && ! -L "$root" && "$(realpath -e -- "$root")" == "$root" ]]
[[ "$(stat -c '%u' -- "$root")" == 0 ]]
exec 9<"$lock"
flock -xn 9 || { echo LEX_WORKER_IMPORT_RELEASE_BUSY; exit 75; }
function healthy() {
  local docker_root space min_ram app
  mapfile -t ids < <(docker ps -q --filter label=com.docker.compose.project=iusentra --filter label=com.docker.compose.service=app)
  [[ "${#ids[@]}" == 1 ]] || return 1
  app=${ids[0]}
  [[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]] || return 1
  docker_root=$(docker info --format '{{.DockerRootDir}}')
  [[ -d "$docker_root" && "$docker_root" == /* ]] || return 1
  for fs in "$root" "$docker_root"; do
    space=$(df -PB1 -- "$fs" | awk 'NR==2 {print $4}')
    [[ "$space" =~ ^[0-9]+$ ]] && (( space >= 8589934592 )) || return 1
  done
  min_ram=$(awk '$1=="MemAvailable:" {print $2}' /proc/meminfo)
  [[ "$min_ram" =~ ^[0-9]+$ ]] && (( min_ram >= 6291456 ))
}
function exact_image() {
  [[ "$(docker image inspect -f '{{.Id}}' "$tag" 2>/dev/null)" == "$image" ]] &&
  [[ "$(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$tag")" == "$revision" ]]
}
[[ "${1:-}" == stage ]]
hash=${2:-}; bytes=${3:-}
[[ "$hash" =~ ^[a-f0-9]{64}$ && "$bytes" =~ ^[1-9][0-9]{8,9}$ ]]
(( bytes <= 1000000000 )) && (( bytes >= 100000000 ))
healthy || { echo LEX_WORKER_IMPORT_HEALTH_OR_CAPACITY_GUARD; exit 75; }
if docker image inspect "$tag" > /dev/null 2>&1; then
  exact_image || { echo LEX_WORKER_IMPORT_TAG_CONFLICT; exit 1; }
  head -c "$bytes" >/dev/null
  echo LEX_WORKER_IMPORT_IMAGE_ALREADY_VERIFIED
  exit 0
fi
umask 077
dir=$(mktemp -d "$root/lex-worker.XXXXXXXXXXXXXXXX")
[[ "$(stat -c '%u:%a' -- "$dir")" == 0:700 ]]
archive="$dir/worker.tar.gz"
trap 'rm -f -- "$archive"; rmdir -- "$dir"' EXIT
head -c "$bytes" > "$archive"
[[ -f "$archive" && ! -L "$archive" && "$(stat -c '%u:%a:%h:%s' -- "$archive")" == "0:600:1:$bytes" ]]
printf '%s  %s\n' "$hash" "$archive" | sha256sum --strict -c --status -
healthy || { echo LEX_WORKER_IMPORT_HEALTH_OR_CAPACITY_GUARD; exit 75; }
docker load -i "$archive" >/dev/null
exact_image || { echo LEX_WORKER_IMPORT_IMAGE_NOT_EXACT; exit 1; }
echo LEX_WORKER_IMPORT_IMAGE_STAGED_NO_ACTIVATION
