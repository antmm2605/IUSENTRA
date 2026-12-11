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
if timeout 5 docker info --format '{{json .SecurityOptions}}' | grep -qi 'name=userns'; then
  echo 'APP_SOCKET_IDENTITY userns-mapping-needs-review'
  exit 0
fi
wanted_uid=$(timeout 5 docker exec "$app" id -u iusentra)
wanted_gid=$(timeout 5 docker exec "$app" id -g iusentra)
effective=$(timeout 5 docker top "$app" -eo pid,uid,gid,args | awk '
  tolower($0) ~ /gunicorn/ && $1 ~ /^[0-9]+$/ && $2 ~ /^[0-9]+$/ && $3 ~ /^[0-9]+$/ { print $2 ":" $3 }
' | sort -u)
if [[ "$wanted_uid" =~ ^[1-9][0-9]*$ && "$wanted_gid" =~ ^[1-9][0-9]*$ && "$effective" == "$wanted_uid:$wanted_gid" ]]; then
  printf 'APP_SOCKET_IDENTITY verified uid=%s gid=%s\n' "$wanted_uid" "$wanted_gid"
else
  echo 'APP_SOCKET_IDENTITY not-confirmed'
fi
if timeout 5 docker inspect -f '{{range .Mounts}}{{println .Destination}}{{end}}' "$app" | grep -Fxq /run/iusentra-lex-voice; then
  echo 'DEMO_SOCKET_MOUNT configured'
else
  echo 'DEMO_SOCKET_MOUNT absent'
fi
