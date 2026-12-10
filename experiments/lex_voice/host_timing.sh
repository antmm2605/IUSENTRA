#!/usr/bin/env bash
set -euo pipefail
skip() { printf 'SKIP: %s\n' "$1"; return 0; }
guard() {
  test -f /opt/iusentra/deploy.lock &&
  (flock -sn 9) 9</opt/iusentra/deploy.lock
}
benchmark() (
  [[ "$1" =~ ^[0-9]+-[0-9]+$ ]]
  local name="iusentra-lex-voice-timing-$1"
  local image="iusentra-lex-voice-pilot:29bd68f49035236f6bf25c20e273da3d36cf4119"
  local id="" app label health
  if ! guard; then skip 'deployment lock unavailable'; return; fi
  if ! app=$(docker ps -q --filter label=com.docker.compose.service=app); then skip 'app status unavailable'; return; fi
  if [[ ! "$app" =~ ^[0-9a-f]{12}$ ]]; then skip 'production app not uniquely observable'; return; fi
  if ! health=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$app"); then skip 'app health unavailable'; return; fi
  if [[ "$health" != healthy ]]; then skip 'app not healthy'; return; fi
  if ! df -Pk /var/lib/docker | awk 'END {exit !(NR == 2 && $4 >= 12582912)}'; then skip 'less than 12 GiB free or disk unconfirmed'; return; fi
  if ! awk '/^MemAvailable:/ {good=($2 >= 6291456)} END {exit !good}' /proc/meminfo; then skip 'less than 6 GiB available memory'; return; fi
  if ! awk -v n="$(getconf _NPROCESSORS_ONLN)" '{ok=(n >= 4 && $1 < n * 0.40 && $2 < n * 0.50)} END{exit !ok}' /proc/loadavg; then skip 'CPU load too high'; return; fi
  if ! label=$(docker image inspect -f '{{index .Config.Labels "io.iusentra.purpose"}}' "$image"); then skip 'pinned local demo image not present'; return; fi
  if [[ "$label" != voice-pilot ]]; then skip 'wrong image label'; return; fi
  if ! guard; then skip 'deployment started during preflight'; return; fi
  cleanup() {
    if [[ -n "$id" ]]; then docker rm -f "$id" >/dev/null 2>&1 || true; fi
  }
  trap 'cleanup' EXIT
  # The exec timeout also applies if the SSH client is disconnected.
  id=$(docker create -i --pull=never --name "$name" --label io.iusentra.purpose=voice-timing \
      --network none --read-only --tmpfs /tmp:rw,noexec,size=64m --pids-limit 96 \
      --memory 2g --memory-swap 2g --cpus 1.5 --cap-drop ALL --security-opt no-new-privileges \
      "$image" timeout -k 3 65 nice -n 10 python -)
  if ! guard; then skip 'deployment started before benchmark'; return; fi
  echo 'Preflight passed; running isolated synthetic benchmark.'
  docker start -ai "$id"
  docker rm "$id" >/dev/null
  id=""
  trap - EXIT
  health=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$app" 2>/dev/null || true)
  if [[ "$health" == healthy ]]; then echo 'Post-check: previously observed app still healthy.'; else echo 'Post-check: original app health not confirmed.'; fi
)
