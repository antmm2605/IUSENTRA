#!/usr/bin/env bash
set -euo pipefail
umask 077
exec 8>/run/lock/iusentra-lex-catalog-acl.lock
flock -n 8
app=$(docker ps --filter label=com.docker.compose.project=iusentra --filter label=com.docker.compose.service=app -q)
[[ "$app" =~ ^[a-f0-9]{12,64}$ ]]
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
[[ "$(docker inspect -f '{{.Config.Image}}' "$app")" == iusentra-app:2100ef3bff8393406fb67fe429301a804c4467de ]]
[[ "$(docker inspect -f '{{.Config.User}}' "$app")" == 100:101 ]]
journal=$(mktemp /opt/iusentra/lex-catalog-acl-rollback.XXXXXXXX)
result=0
docker exec -i --user 0:0 "$app" python - >"$journal" 2>&1 || result=$?
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
if (( result != 0 )); then
  grep -E '^LEX_CATALOG_ACL_REPAIR_REFUSED|^JOURNAL_ROLLED_BACK' "$journal" || true
  exit "$result"
fi
grep -qx LEX_CATALOG_ACL_EXACT_READ_ONLY_SQL_VERIFIED "$journal"
echo LEX_CATALOG_ACL_EXACT_READ_ONLY_SQL_VERIFIED
