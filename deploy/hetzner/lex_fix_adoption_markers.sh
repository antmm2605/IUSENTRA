#!/usr/bin/env bash
set -euo pipefail
umask 077
exec 8>/run/lock/iusentra-lex-adoption-markers.lock
flock -n 8
app=$(docker ps --filter label=com.docker.compose.project=iusentra --filter label=com.docker.compose.service=app -q)
[[ "$app" =~ ^[a-f0-9]{12,64}$ ]]
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
journal=$(mktemp /opt/iusentra/lex-adoption-markers-rollback.XXXXXXXX)
result=0
docker exec -i --user 0:0 "$app" python - >"$journal" 2>&1 || result=$?
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
if (( result != 0 )); then
  grep -E '^LEX_PRIMA_NOTA_REPAIR_REFUSED|^JOURNAL_ROLLED_BACK' "$journal" || true
  exit "$result"
fi
grep -qx LEX_PRIMA_NOTA_MARKERS_EXACT_TWO_READABLE_UNCHANGED "$journal"
echo LEX_PRIMA_NOTA_MARKERS_EXACT_TWO_READABLE_UNCHANGED
