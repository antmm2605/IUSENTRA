#!/usr/bin/env bash
# One directory only. No recursion, file edits, restart, or disclosure of logs.
set -euo pipefail
export LC_ALL=C
readonly target=/opt/iusentra/data/.startup-locks
readonly runtime_target=/data/.startup-locks
exec 9</opt/iusentra/deploy.lock
if ! flock -xn 9; then echo 'LEX_LOCK_OWNER_REPAIR_RELEASE_BUSY'; exit 75; fi
mapfile -t ids < <(docker ps -q --filter label=com.docker.compose.project=iusentra --filter label=com.docker.compose.service=app)
[[ "${#ids[@]}" == 1 ]] || { echo 'LEX_LOCK_OWNER_REPAIR_NO_UNIQUE_APP'; exit 1; }
app=${ids[0]}
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]] || { echo 'LEX_LOCK_OWNER_REPAIR_APP_NOT_HEALTHY'; exit 1; }
mount=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Type}}|{{.Source}}|{{.RW}}{{end}}{{end}}' "$app")
[[ "$mount" == 'bind|/opt/iusentra/data|true' ]] || { echo 'LEX_LOCK_OWNER_REPAIR_UNEXPECTED_MOUNT'; exit 1; }
[[ -d "$target" && ! -L "$target" && "$(realpath -e -- "$target")" == "$target" ]] ||
  { echo 'LEX_LOCK_OWNER_REPAIR_UNEXPECTED_DIRECTORY'; exit 1; }
uid=$(docker exec "$app" id -u iusentra)
gid=$(docker exec "$app" id -g iusentra)
[[ "$uid" == 100 && "$gid" == 101 ]] || { echo 'LEX_LOCK_OWNER_REPAIR_UNEXPECTED_RUNTIME_ID'; exit 1; }
docker exec "$app" grep -Fq 'return root / ".startup-locks"' /app/web/bootstrap/startup_governance.py ||
  { echo 'LEX_LOCK_OWNER_REPAIR_SOURCE_NOT_VERIFIED'; exit 1; }
started=$(docker inspect -f '{{.State.StartedAt}}' "$app")
fallback=$(timeout 8 docker logs --since "$started" "$app" 2>&1 | awk '
  match($0, /Volume host non compatibile con scrittura come iusentra su [^;]+;.*continuo come root/) {
    path = substr($0, RSTART, RLENGTH); sub(/^.*come iusentra su /, "", path); sub(/;.*$/, "", path); last=path
  }
  END { print last }')
[[ "$fallback" == "$runtime_target" ]] || { echo 'LEX_LOCK_OWNER_REPAIR_EXACT_CAUSE_NOT_CONFIRMED'; exit 1; }
before=$(stat -c '%u:%g:%a:%d:%i' -- "$target")
case "$before" in
  100:101:755:*) echo 'LEX_LOCK_OWNER_ALREADY_CORRECT' ;;
  0:0:755:*)
    inode=$(stat -c '%d:%i' -- "$target")
    chown --no-dereference 100:101 -- "$target"
    if [[ -L "$target" || "$(stat -c '%u:%g:%a:%d:%i' -- "$target")" != "100:101:755:$inode" ]] ||
       ! docker exec --user 100:101 "$app" test -w "$runtime_target" ||
       ! docker exec --user 100:101 "$app" test -x "$runtime_target" ||
       [[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" != healthy ]]; then
      if [[ ! -L "$target" && "$(stat -c '%u:%g:%a:%d:%i' -- "$target")" == "100:101:755:$inode" ]]; then
        chown --no-dereference 0:0 -- "$target"
        echo 'LEX_LOCK_OWNER_REPAIR_ROLLED_BACK'
      else
        echo 'LEX_LOCK_OWNER_REPAIR_ROLLBACK_REQUIRES_REVIEW'
      fi
      exit 1
    fi
    echo 'LEX_LOCK_OWNER_REPAIRED_NONRECURSIVE'
    ;;
  *) echo 'LEX_LOCK_OWNER_REPAIR_UNEXPECTED_ORIGINAL_MODE_OR_OWNER'; exit 1 ;;
esac
docker exec --user 100:101 "$app" test -w "$runtime_target"
docker exec --user 100:101 "$app" test -x "$runtime_target"
echo 'LEX_LOCK_DIRECTORY_WRITABLE_AS_APP_USER'
echo 'LEX_LOCK_OWNER_REPAIR_NO_RESTART'
