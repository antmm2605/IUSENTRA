#!/usr/bin/env bash
set -euo pipefail
umask 077
image=${1:?}
[[ $image =~ ^iusentra-lex-voice-pilot:[a-f0-9]{40}$ ]]
name=iusentra-lex-voice-pilot
dir=/var/lib/iusentra-lex-voice-pilot
# The lock is used by existing production jobs; never wait while holding it.
exec 8>>/opt/iusentra/deploy.lock
flock -n 8
df -Pk /var/lib/docker | awk 'END {exit !($4 >= 12582912)}'
awk '/^MemAvailable:/ {exit !($2 >= 3145728)}' /proc/meminfo
test ! -e "$dir"
if docker inspect "$name" >/dev/null 2>&1; then exit 1; fi
test "$(docker image inspect -f '{{index .Config.Labels "io.iusentra.purpose"}}' "$image")" = voice-pilot
keys=$(mktemp)
created=
made_dir=
finish() {
  result=$?
  rm -f -- "$keys"
  if [ "$result" -ne 0 ]; then
    if [ -n "$created" ]; then docker rm -f "$created" >/dev/null || true; fi
    if [ -n "$made_dir" ]; then
      if [ -S "$dir/lex.sock" ]; then rm -- "$dir/lex.sock"; fi
      rmdir -- "$dir" || true
    fi
  fi
}
trap finish EXIT
mkdir -m 0700 "$dir"
made_dir=1
chown 26518:26518 "$dir"
printf 'LEX_VOICE_KEY_A=%s\nLEX_VOICE_KEY_B=%s\n' "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" > "$keys"
created=$(docker create --name "$name" --label io.iusentra.purpose=voice-pilot \
  --network none --read-only --tmpfs /tmp:rw,noexec,size=96m --pids-limit 96 \
  --memory 2g --memory-swap 2g --cpus 1.5 --cap-drop ALL --security-opt no-new-privileges \
  --env-file "$keys" -e LEX_VOICE_SOCKET=/run/voice/lex.sock \
  --mount "type=bind,src=$dir,dst=/run/voice" --restart unless-stopped "$image")
docker start "$created" >/dev/null
for attempt in $(seq 1 30); do
  [ -S "$dir/lex.sock" ] && break
  sleep 1
done
test -S "$dir/lex.sock"
test "$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$created")" = none
test "$(docker inspect -f '{{len .HostConfig.PortBindings}}' "$created")" = 0
test "$(docker inspect -f '{{len .Mounts}}' "$created")" = 1
docker exec "$created" python stage_probe.py
echo "Isolated voice pilot verified over private Unix socket; no host TCP port."
