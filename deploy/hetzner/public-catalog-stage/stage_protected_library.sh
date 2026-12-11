#!/bin/bash
set -euo pipefail
umask 077
revision=2100ef3bff8393406fb67fe429301a804c4467de
repo=/opt/iusentra/repo
stage="/data/normativa/biblioteca-20261030-1cd5fa4a/.lex-catalog-stage-2100ef3b/codici_leggi.sqlite"
candidate=${stage/\/data\//\/opt\/iusentra\/data\/}
exec 8>/opt/iusentra/deploy.lock
flock -n 8
test "$(git -C "$repo" rev-parse HEAD)" = "$revision"
test "$(docker inspect -f '{{.State.Health.Status}} {{.Config.Image}} {{.Config.User}}' iusentra-app)" = "healthy iusentra-app:$revision 100:101"
test "$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Source}}{{end}}{{end}}' iusentra-app)" = /opt/iusentra/data
test "$(docker exec iusentra-app python -c 'from pathlib import Path; from lex.retrieval.normativa_catalog import library_path; print(library_path(Path("/data/normativa/normattiva.sqlite")).resolve(strict=True))')" = "/data/normativa/biblioteca-20261030-1cd5fa4a/codici_leggi.sqlite"
installtool="$1/stage_installed_library.py"
python3 "$installtool"
test -f "$candidate"
basic=$(git -C "$repo" show "$revision:deploy/hetzner/verifica_schede_fonti.py" | docker exec --user 100:101 -i -e PCT_CODICI_LEGGI_DB="$stage" iusentra-app python -)
grep -E '^SCHEDE_FONTI_SERVER_JSON=' <<< "$basic"
source=$(git -C "$repo" show "$revision:deploy/hetzner/verifica_fonti_lex.py")
result=$(printf '%s\n' "$source" | docker exec --user 100:101 -i -e PCT_CODICI_LEGGI_DB="$stage" iusentra-app python -c 'import json,os,sys; from pathlib import Path; from lex.ricerca_giuridica.ibrida import MotoreRicercaNormattiva; assert (os.geteuid(),os.getegid())==(100,101); ns={"__name__":"read_only_probe"}; exec(compile(sys.stdin.read(),"verified_catalogue_gate","exec"),ns); p=Path(os.environ["PCT_CODICI_LEGGI_DB"]); print("BIBLIOTECA_SCHEDE_SERVER_JSON="+json.dumps(ns["verifica_biblioteca_schede"](p))); print("BIBLIOTECA_SEMANTICA_SERVER_JSON="+json.dumps(ns["verifica_biblioteca_semantica"](p,MotoreRicercaNormattiva)))')
grep -E '^BIBLIOTECA_(SCHEDE|SEMANTICA)_SERVER_JSON=' <<< "$result"
test "$(docker inspect -f '{{.State.Health.Status}} {{.Config.Image}} {{.Config.User}}' iusentra-app)" = "healthy iusentra-app:$revision 100:101"
echo LEX_PUBLIC_LIBRARY_SNAPSHOT_STAGED_EXACT_MODELS_AND_SEMANTIC_PASSED_NO_CUTOVER
