#!/usr/bin/env bash
# Post-release verification only. Check actual processes and unauthenticated boundaries.
set -euo pipefail
export LC_ALL=C
exec 9</opt/iusentra/deploy.lock
flock -sn 9 || { echo LEX_LIVE_DEPLOY_LOCK_BUSY; exit 75; }
revision=e40fcd295f0775fe46ccd782bba1b6c923d1b5fb
mapfile -t ids < <(docker ps -q --filter label=com.docker.compose.project=iusentra --filter label=com.docker.compose.service=app)
[[ "${#ids[@]}" == 1 ]] || { echo LEX_LIVE_NO_UNIQUE_APP; exit 1; }
app=${ids[0]}
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]] || { echo LEX_LIVE_NOT_HEALTHY; exit 1; }
[[ "$(docker inspect -f '{{.Config.User}}:{{.Config.Image}}' "$app")" == "100:101:iusentra-app:$revision" ]] ||
  { echo LEX_LIVE_EXPECTED_RELEASE_NOT_RUNNING; exit 1; }
[[ "$(docker inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$app")" == "$revision" ]] ||
  { echo LEX_LIVE_IMAGE_REVISION_MISMATCH; exit 1; }
docker exec "$app" python -c 'import os, urllib.request; from pathlib import Path; assert os.getenv("IUSENTRA_LEX_PRIVATE_DEMO") == "1"; assert os.getenv("IUSENTRA_LEX_PRIVATE_DEMO_DEFERRED") == "1"; assert os.getenv("IUSENTRA_LEX_PRIVATE_DEMO_TRANSPORT") == "portainer-bind"; assert "IUSENTRA_LEX_PRIVATE_DEMO_GRANT" not in os.environ; assert not Path("/run/iusentra-lex-voice-private/control/enrollment.json").exists(); urllib.request.urlopen("http://127.0.0.1:8080/api/pronto", timeout=4).close()'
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
echo LEX_LIVE_ROOTLESS_HTTPS_LOGIN_VERIFIED_NO_GRANT
curl -fsS --max-time 10 --proto '=https' "$base/static/js/lex-colloquio.js" -o "$scratch/lex-colloquio.js"
printf '%s  %s\n' edd16729c8190cea2bf7f91a623743b79827b21f7cd47845e620a09fa74c89e6 "$scratch/lex-colloquio.js" | sha256sum --check --status
echo LEX_BROWSER_ASSET_SERVED_FOR_EXACT_REVISION
docker exec -i --user 100:101 "$app" python - <<'PY_CATALOGUE'
import os
from pathlib import Path
from lex.retrieval.normativa_catalog import library_path
from hashlib import sha256
RECEIPT="1b15bba9e900938972cc9efe48e533c2e70245e57af98f808175f79b629f5a1d"
PAIR="/data/normativa/.lex-read-catalogue/gen-"+RECEIPT[:20]
LIB=Path("/data/normativa/biblioteca-20261030-1cd5fa4a/codici_leggi.sqlite")
assert os.getenv("PCT_NORMATTIVA_DB")==PAIR+"/normattiva.sqlite"
assert os.getenv("LEX_NORMATTIVA_VETTORI_DIR")==PAIR+"/vettori_normattiva"
assert os.getenv("PCT_CODICI_LEGGI_DB")==str(LIB)
assert library_path(Path(PAIR)/"normattiva.sqlite").resolve(strict=True)==LIB
assert LIB.is_file() and os.access(LIB,os.R_OK)
assert sha256((Path(PAIR)/"manifest.json").read_bytes()).hexdigest()==RECEIPT
import os,json
from pathlib import Path
from lex.ricerca_giuridica.ibrida import MotoreRicercaNormattiva
assert (os.geteuid(), os.getegid())==(100,101)
db=Path(PAIR)/"normattiva.sqlite"
assert db.parent.parent==Path("/data/normativa/.lex-read-catalogue")
assert not os.access(db.parent,os.W_OK)
assert not os.access(Path("/data/normativa/.lex-normattiva-read-staging"),os.X_OK)
assert os.access(db,os.R_OK) and not os.access(db,os.W_OK)
for suffix in ("-wal","-shm","-journal"):
    assert not Path(str(db)+suffix).exists()
from contextlib import closing
import sqlite3
with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as c:
    assert c.execute("PRAGMA journal_mode").fetchone()[0]=="delete"
    assert c.execute("SELECT COUNT(*) FROM normative_chunks").fetchone()[0]==1040775
v=db.parent/"vettori_normattiva"
for f in ("meta.json","vettori.i8","scale.f32","ids.i64","impronte.u64"):
    assert os.access(v/f,os.R_OK) and not os.access(v/f,os.W_OK)
m=MotoreRicercaNormattiva(db,cartella_vettori=v)
status=m.stato()
assert status.get("semantica_attiva")
questions=("risarcimento danno ingiusto responsabilità civile","notificazione a mezzo posta elettronica certificata")
totals=[]
for q in questions:
    for retry in range(3):
        if not m.riscalda(timeout=90):
            raise RuntimeError("model warm-up did not complete")
        rows=m.cerca(q,limite=5,modalita="semantica")
        ranks=[r.get("ricerca",{}).get("rango_semantico",0) for r in rows]
        ranks=[x for x in ranks if x>0]
        if ranks:
            totals.append(len(ranks))
            break
    else:
        raise RuntimeError("no actual semantic rank on Normattiva")
print("LEX_NORMATTIVA_RANKS_ACTUAL",json.dumps({"queries":len(totals),"positive":totals,"vector_rows":status["righe_vettori"]}))
PY_CATALOGUE
mapfile -t schedulers < <(docker ps -q --filter label=com.docker.compose.project=iusentra --filter label=com.docker.compose.service=scheduler-worker)
[[ "${#schedulers[@]}" == 1 ]] || { echo LEX_LIVE_NO_UNIQUE_SCHEDULER; exit 1; }
docker exec "${schedulers[0]}" python -c 'import os; assert os.environ["PCT_NORMATTIVA_DB"]=="/data/normativa/normattiva.sqlite"; assert os.environ.get("LEX_NORMATTIVA_VETTORI_DIR", "") in ("", "/data/normativa/vettori_normattiva")'
docker inspect -f '{{range .Mounts}}{{println .Source .Destination .RW}}{{end}}' "$app" | python3 -c '
import sys
rows=[x.split() for x in sys.stdin if x.strip()]
expected = {
  "/opt/iusentra/lex-voice-private/socket": "/run/iusentra-lex-voice-private/socket",
  "/opt/iusentra/lex-voice-private/control": "/run/iusentra-lex-voice-private/control",
}
for path in expected:
    [match] = [r for r in rows if r[0] == path]
    assert match[1:] == [expected[path], "false"]
assert not any(r[0]=="/opt/iusentra/lex-voice-private" or r[1]=="/run/iusentra-lex-voice-private" for r in rows)
'
docker exec -i --user 100:101 "$app" python - <<'PY_ARMED'
import os
from flask import Flask
from redis import Redis
from lex.voice_demo_host import WORKER_SOCKET, ENROLLMENT_FILE, private_socket_ready
from lex.voice_demo_routes import register_voice_demo_from_env
assert not ENROLLMENT_FILE.exists() and not ENROLLMENT_FILE.is_symlink()
assert (os.geteuid(), os.getegid()) == (100,101)
assert private_socket_ready(WORKER_SOCKET, os.geteuid())
store=os.environ.get("REDIS_URL") or os.environ.get("IUSENTRA_REDIS_URL")
assert store and Redis.from_url(store,socket_timeout=1,socket_connect_timeout=1).ping()
probe=Flask("deferred-admission-read-only")
probe.config["REDIS_URL"]=store
assert register_voice_demo_from_env(probe)
response=probe.test_client().get("/api/assistente/voce-demo/stato?case=demo-lex-voce",
                                 base_url="https://app.iusentra.it")
assert response.status_code==404
print("LEX_ARMED_DYNAMIC_ROUTE_AND_WORKER_VERIFIED_NO_GRANT")
PY_ARMED
echo LEX_DEFERRED_WEB_READY_FOR_SCOPED_GRANT_ONLY
