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
ref=$(docker inspect -f '{{.Config.Image}}' "$app")
[[ "$ref" =~ ^iusentra-app:([a-f0-9]{10}|[a-f0-9]{40})$ ]] || { echo LEX_RELEASE_UNPINNED_CURRENT_APP; exit 1; }
image=$(docker inspect -f '{{.Image}}' "$app")
[[ "$(docker image inspect -f '{{.Id}}' "$ref")" == "$image" ]] ||
  { echo LEX_RELEASE_PRIOR_IMAGE_UNAVAILABLE; exit 1; }
hostbind=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/host/opt/iusentra"}}{{.Type}}|{{.Source}}|{{.RW}}{{end}}{{end}}' "$app")
[[ "$hostbind" == 'bind|/opt/iusentra|false' ]] || { echo LEX_RELEASE_UNEXPECTED_HOST_BIND; exit 1; }
envfile=/opt/iusentra/.env.hetzner
[[ -f "$envfile" && ! -L "$envfile" && "$(stat -c %u "$envfile")" == 0 ]] ||
  { echo LEX_RELEASE_ENV_BASELINE_NOT_SAFE; exit 1; }
mode=$(stat -c %a "$envfile")
(( (8#$mode & 077) == 0 )) || { echo LEX_RELEASE_ENV_BASELINE_ACCESS_REVIEW; exit 1; }
docker exec "$app" python -c 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8080/api/pronto", timeout=4).close()'
docker_root=$(docker info --format '{{.DockerRootDir}}')
[[ "$docker_root" == /* && -d "$docker_root" ]]
free_kib=$(df --output=avail -k -- "$docker_root" | tail -1 | tr -d ' ')
free_ram=$(awk '/^MemAvailable:/{print $2; exit}' /proc/meminfo)
[[ "$free_kib" =~ ^[0-9]+$ && "$free_ram" =~ ^[0-9]+$ ]]
(( free_kib >= 25*1024*1024 && free_ram >= 5*1024*1024 )) ||
  { echo LEX_RELEASE_CAPACITY_REVIEW_NEEDED; exit 1; }
echo LEX_RELEASE_RUNNING_IMMUTABLE_IMAGE_AVAILABLE
echo LEX_RELEASE_HOST_BIND_ENV_HEALTH_CAPACITY_VERIFIED_READ_ONLY
