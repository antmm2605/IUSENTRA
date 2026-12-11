#!/usr/bin/env bash
set -euo pipefail
umask 077
exec 8>/run/lock/iusentra-lex-panel-lock-owner.lock
flock -n 8
app=$(docker ps --filter label=com.docker.compose.project=iusentra --filter label=com.docker.compose.service=app -q)
[[ "$app" =~ ^[a-f0-9]{12,64}$ ]]
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
journal=$(mktemp /opt/iusentra/lex-panel-lock-owner-rollback.XXXXXXXX)
result=0
docker exec -i --user 0:0 "$app" python - >"$journal" 2>&1 || result=$?
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
if (( result != 0 )); then
  grep -E '^LEX_PANEL_LOCK_REPAIR_REFUSED|^JOURNAL_ROLLED_BACK' "$journal" || true
  exit "$result"
fi
grep -qx LEX_PANEL_LOCK_OWNER_EXACT_NINE_VERIFIED_NO_CONTENT_CHANGE "$journal"
echo LEX_PANEL_LOCK_OWNER_EXACT_NINE_VERIFIED_NO_CONTENT_CHANGE
