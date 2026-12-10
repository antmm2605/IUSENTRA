#!/usr/bin/env bash
# Readiness only: do not mutate a service, endpoint, Docker object or network.
set -euo pipefail
if ! (flock -sn 9) 9</opt/iusentra/deploy.lock; then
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
if ! command -v tailscale >/dev/null 2>&1; then
  echo 'TAILNET_CLIENT absent'
  exit 0
fi
timeout 6 tailscale status --json 2>/dev/null | python3 -c '
import json,sys
try:
    d=json.load(sys.stdin)
except (ValueError,TypeError):
    print("TAILNET_STATE unavailable")
    sys.exit(0)
print("TAILNET_RUNNING", "yes" if d.get("BackendState")=="Running" else "no")
net=d.get("CurrentTailnet") or {}
print("TAILNET_MAGIC_DNS", "yes" if net.get("MagicDNSEnabled") is True else "not-confirmed")
peers=d.get("Peer") or {}
print("TAILNET_ANDROID_PEER_ONLINE", "yes" if any(
    isinstance(p,dict) and p.get("Online") is True and str(p.get("OS","")).lower()=="android"
    for p in peers.values()) else "not-seen")
' || true
timeout 6 tailscale serve status --json 2>/dev/null | python3 -c '
import json,sys
try:
    d=json.load(sys.stdin) or {}
except (ValueError,TypeError):
    print("TAILNET_SERVE_STATUS unavailable")
    sys.exit(0)
print("TAILNET_SERVE_EXISTING", "yes" if any(d.get(x) for x in ("TCP","Web","Foreground","Services")) else "none-observed")
print("TAILNET_FUNNEL_EXISTING", "yes" if any((d.get("AllowFunnel") or {}).values()) else "none-observed")
' || true
