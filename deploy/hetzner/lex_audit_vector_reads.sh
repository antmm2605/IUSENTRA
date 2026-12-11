#!/usr/bin/env bash
set -euo pipefail
umask 077
exec 8</opt/iusentra/deploy.lock
flock -n 8
app=$(docker ps --filter label=com.docker.compose.project=iusentra --filter label=com.docker.compose.service=app -q)
[[ "$app" =~ ^[a-f0-9]{12,64}$ ]]
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
[[ "$(docker inspect -f '{{.Config.Image}}' "$app")" == iusentra-app:2100ef3bff8393406fb67fe429301a804c4467de ]]
[[ "$(docker inspect -f '{{.Config.User}}' "$app")" == 100:101 ]]
docker exec -i --user 0:0 "$app" python -
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
