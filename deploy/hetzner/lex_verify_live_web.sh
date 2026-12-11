#!/usr/bin/env bash
# Post-release verification only. Check actual processes and unauthenticated boundaries.
set -euo pipefail
export LC_ALL=C
exec 9</opt/iusentra/deploy.lock
flock -sn 9 || { echo LEX_LIVE_DEPLOY_LOCK_BUSY; exit 75; }
revision=2100ef3bff8393406fb67fe429301a804c4467de
mapfile -t ids < <(docker ps -q --filter label=com.docker.compose.project=iusentra --filter label=com.docker.compose.service=app)
[[ "${#ids[@]}" == 1 ]] || { echo LEX_LIVE_NO_UNIQUE_APP; exit 1; }
app=${ids[0]}
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]] || { echo LEX_LIVE_NOT_HEALTHY; exit 1; }
[[ "$(docker inspect -f '{{.Config.User}}:{{.Config.Image}}' "$app")" == "100:101:iusentra-app:$revision" ]] ||
  { echo LEX_LIVE_EXPECTED_RELEASE_NOT_RUNNING; exit 1; }
[[ "$(docker inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$app")" == "$revision" ]] ||
  { echo LEX_LIVE_IMAGE_REVISION_MISMATCH; exit 1; }
docker exec "$app" python -c 'import os, urllib.request; assert os.getenv("IUSENTRA_LEX_PRIVATE_DEMO") != "1"; urllib.request.urlopen("http://127.0.0.1:8080/api/pronto", timeout=4).close()'
docker exec -i "$app" python - <<'PY_APP'
"""Attest already serving Gunicorn processes; print only coarse counts."""
from pathlib import Path


def _is_gunicorn(cmdline: bytes) -> bool:
    for arg in cmdline.split(b"\0")[:3]:
        first = arg.split(b" ", 1)[0].rsplit(b"/", 1)[-1].lower()
        if first in {b"gunicorn", b"gunicorn:", b"gunicorn.py"}:
            return True
    return False


def inspect_serving_processes(proc: Path = Path("/proc")) -> tuple[int, int]:
    rows = {}
    for entry in proc.iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            if not _is_gunicorn((entry / "cmdline").read_bytes()[:4096]):
                continue
            status = dict(line.split(":", 1) for line in (entry / "status").read_text().splitlines()
                          if ":" in line)
            if status["State"].split()[0] in {"X", "Z"}:
                continue
            values = tuple(tuple(int(n) for n in status[key].split()) for key in ("Uid", "Gid"))
            rows[int(entry.name)] = (int(status["PPid"]), values)
        except (FileNotFoundError, ProcessLookupError):
            continue
    masters = {pid for pid, (parent, _) in rows.items() if parent not in rows}
    workers = {pid for pid, (parent, _) in rows.items() if parent in masters}
    if len(masters) != 1 or not workers or len(rows) != len(masters | workers):
        raise SystemExit("LEX_GUNICORN_MASTER_WORKERS_NOT_VERIFIED")
    if any(values != ((100,) * 4, (101,) * 4) for _, values in rows.values()):
        raise SystemExit("LEX_GUNICORN_UNEXPECTED_IDENTITY")
    return len(masters), len(workers)


if __name__ == "__main__":
    master, workers = inspect_serving_processes()
    print(f"LEX_GUNICORN_SERVING_UID_VERIFIED masters={master} workers={workers} uid=100 gid=101")
PY_APP
umask 077
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
base=https://app.iusentra.it
curl -fsS --max-time 10 --proto '=https' -D "$scratch/login.headers" "$base/login" -o "$scratch/login"
grep -Eiq '<meta +name="csrf-token"' "$scratch/login" || { echo LEX_LIVE_LOGIN_SHELL_UNVERIFIED; exit 1; }
grep -Eiq '^permissions-policy:.*microphone=\(self\)' "$scratch/login.headers" ||
  { echo LEX_LIVE_MIC_POLICY_UNVERIFIED; exit 1; }
require_login_redirect() {
  local name=$1 status=$2
  [[ "$status" == 302 || "$status" == 303 ]] &&
    grep -Eiq '^location:[[:space:]]*(https://app\.iusentra\.it)?/login([?[:space:]]|$)' "$name"
}
code=$(curl -sS --max-time 10 --proto '=https' -D "$scratch/lex.headers" -o /dev/null -w '%{http_code}' "$base/lex-operativo")
require_login_redirect "$scratch/lex.headers" "$code" || { echo LEX_LIVE_ROUTE_AUTH_EXPECTATION_UNVERIFIED; exit 1; }
demo=$(curl -sS --max-time 10 --proto '=https' -D "$scratch/demo.headers" -o /dev/null -w '%{http_code}' "$base/api/assistente/voce-demo/stato?case=demo-lex-voce")
[[ "$demo" == 404 ]] || require_login_redirect "$scratch/demo.headers" "$demo" ||
  { echo LEX_LIVE_DEMO_OFF_UNVERIFIED; exit 1; }
echo LEX_LIVE_ROOTLESS_HTTPS_LOGIN_BASELINE_VERIFIED_DEMO_OFF

# Resume the exact official catalog gate skipped by the earlier permission error.
repo=/opt/iusentra/repo
[[ "$(git -C "$repo" rev-parse HEAD)" == "$revision" ]]
[[ "$(git -C "$repo" status --porcelain -- deploy/hetzner/verifica_fonti_lex.py)" == "" ]]
if ! git -C "$repo" show "$revision:deploy/hetzner/verifica_fonti_lex.py" |
  timeout 480 docker exec -i iusentra-app python - > "$scratch/catalog"; then
  grep -E '^KO |^conteggi:|^ricerca |^semantica:' "$scratch/catalog" | head -15 || true
  exit 1
fi
grep -q '^BIBLIOTECA_SCHEDE_SERVER_JSON=' "$scratch/catalog"
grep -q '^BIBLIOTECA_SEMANTICA_SERVER_JSON=' "$scratch/catalog"
grep -qx 'OK archivio Normattiva verificato' "$scratch/catalog"
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
echo LEX_EXACT_OFFICIAL_CATALOG_CHECK_PASSED
