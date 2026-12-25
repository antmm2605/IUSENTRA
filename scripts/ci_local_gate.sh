#!/usr/bin/env bash
# ci_local_gate.sh — replica locale dei gate bloccanti della CI GitHub.
#
# REGOLA OBBLIGATORIA (CLAUDE.md): nessun push senza questo script verde.
# Rispecchia i job "Lint + syntax" (ci.yml) e "Frontend React CI"
# (frontend-ci.yml): se la CI aggiunge un gate, aggiungerlo anche qui.
#
# Uso:
#   bash scripts/ci_local_gate.sh            # batteria completa
#   bash scripts/ci_local_gate.sh --fast     # salta pytest lenti (solo check statici)
set -uo pipefail

cd "$(dirname "$0")/.."
FAST=0
[ "${1:-}" = "--fast" ] && FAST=1

# ---------------------------------------------------------------------------
# Interprete: la CI gira su Python 3.12 (.github/workflows/ci.yml). Se qui il
# `python3` di sistema e' piu' vecchio, il gate diventa cieco proprio dove
# serve: una sintassi valida in 3.12 (es. i backslash negli f-string, PEP 701)
# non compila, i moduli che passano da `web.app` non si importano e sei gate
# falliscono per l'ambiente invece che per il codice — indistinguibili da un
# guasto vero. Si usa il venv del progetto se c'e', altrimenti il primo
# interprete >= 3.12 disponibile.
# ---------------------------------------------------------------------------
PY_BIN="${IUSENTRA_PYTHON:-}"
if [ -z "$PY_BIN" ] && [ -x .venv/bin/python ]; then
  PY_BIN=".venv/bin/python"
fi
if [ -z "$PY_BIN" ]; then
  for candidato in python3 python3.13 python3.12 /usr/bin/python3.12 /usr/bin/python3.13; do
    command -v "$candidato" >/dev/null 2>&1 || [ -x "$candidato" ] || continue
    if "$candidato" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' 2>/dev/null; then
      # Percorso assoluto: con il solo nome «python3» la funzione python3() qui sotto richiamerebbe se stessa.
      PY_BIN="$(command -v "$candidato" || printf '%s' "$candidato")"
      break
    fi
  done
fi
if [ -z "$PY_BIN" ]; then
  printf '\033[31mNessun Python >= 3.12 trovato: il gate non replicherebbe la CI.\033[0m\n'
  printf 'Crea il venv del progetto: uv venv --python 3.12 .venv && VIRTUAL_ENV=.venv uv pip install -r requirements.txt -r requirements-dev.txt\n'
  exit 2
fi
python3() { "$PY_BIN" "$@"; }
export -f python3 2>/dev/null || true
printf 'Interprete gate: %s (%s)\n' "$PY_BIN" "$("$PY_BIN" -V 2>&1)"

pytest_core_ci() {
  # Il gate CI «Pytest core» sono 89 file su 10 shard paralleli. In locale si
  # eseguono in sequenza: e' la parte piu' lunga, ma e' l'unica che copre i file
  # che nessuno dei passi curati qui sotto nomina.
  # Lezione del 18/09/2026: `tests/test_regia_ui_react.py` non era in nessun
  # passo curato. La CI su 2.321.0 non l'aveva mostrato perche' il lint era
  # rosso e gli shard erano stati saltati; appena il lint e' tornato verde il
  # test e' fallito in CI con il gate locale verde.
  # IUSENTRA_GATE_PARALLELO=N (31/10/2026): N shard insieme, come le macchine
  # separate della CI, ognuno con la propria cartella temporanea; stessi test,
  # cambia solo l'ordine. Il gate da solo durava circa 2 ore e mezza.
  local shard part parts commands=()
  for shard in $(seq 1 10); do
    parts=$(python3 -c "from scripts.run_pytest_phases import CORE_CI_SUBSHARDS; print(CORE_CI_SUBSHARDS.get($shard, 1))") || return 1
    for part in $(seq 1 "$parts"); do
      if [ "$parts" -gt 1 ]; then
        commands+=("$shard.$part|--core-shard $shard --core-total-shards 10 --core-subshard $part --core-total-subshards $parts --core-subdivide-items --timeout-minutes 5")
      else
        commands+=("$shard.1|--core-shard $shard --core-total-shards 10 --timeout-minutes 5")
      fi
    done
  done
  local paralleli="${IUSENTRA_GATE_PARALLELO:-1}"
  if [ "$paralleli" -le 1 ]; then
    local item
    for item in "${commands[@]}"; do
      printf '  core %s\n' "${item%%|*}"
      # shellcheck disable=SC2086
      python3 scripts/run_pytest_phases.py ${item#*|} || return 1
    done
    return 0
  fi
  local cartella esito=0 item etichetta
  cartella=$(mktemp -d)
  printf '%s\n' "${commands[@]}" | PY_BIN="$PY_BIN" CARTELLA="$cartella" xargs -P "$paralleli" -I{} bash -c '
    item="{}"; etichetta="${item%%|*}"; argomenti="${item#*|}"
    mkdir -p "$CARTELLA/tmp-$etichetta"
    if TMPDIR="$CARTELLA/tmp-$etichetta" "$PY_BIN" scripts/run_pytest_phases.py $argomenti > "$CARTELLA/core-$etichetta.log" 2>&1; then
      echo ok > "$CARTELLA/core-$etichetta.esito"
    else
      echo fallito > "$CARTELLA/core-$etichetta.esito"
    fi'
  for item in "${commands[@]}"; do
    etichetta="${item%%|*}"
    printf '  core %s: %s\n' "$etichetta" "$(cat "$cartella/core-$etichetta.esito" 2>/dev/null || echo assente)"
    if [ "$(cat "$cartella/core-$etichetta.esito" 2>/dev/null)" != "ok" ]; then
      esito=1
      tail -40 "$cartella/core-$etichetta.log"
    fi
  done
  rm -rf "$cartella"
  return "$esito"
}

PASS=0
FAIL=0
FAILED_STEPS=()

step() {
  local name="$1"; shift
  printf '\n\033[1m== %s ==\033[0m\n' "$name"
  if "$@"; then
    PASS=$((PASS + 1))
    printf '\033[32mOK\033[0m %s\n' "$name"
  else
    FAIL=$((FAIL + 1))
    FAILED_STEPS+=("$name")
    printf '\033[31mFAIL\033[0m %s\n' "$name"
  fi
}

# ---------------------------------------------------------------------------
# 0. Lint statico Python — replica del job "Lint + syntax" (ci.yml).
#    Questi gate (Ruff/Flake8/py_compile) NON erano replicati localmente:
#    e' la causa storica di CI rossa su errori che il gate locale non vedeva
#    (es. F821 undefined-name). Targets identici a .python-targets della CI.
# ---------------------------------------------------------------------------
PYTHON_TARGETS=(core pct web lex tests worker.py gunicorn.conf.py visible_signature.py wsgi.py)
for f in tools/*.py; do PYTHON_TARGETS+=("$f"); done
# Filtra solo i path esistenti (shopt nullglob non garantito in ogni shell)
EXISTING_TARGETS=()
for t in "${PYTHON_TARGETS[@]}"; do [ -e "$t" ] && EXISTING_TARGETS+=("$t"); done

ensure_pytool() {
  # Installa il linter se assente, cosi' il gate non lo salta mai in silenzio.
  python3 -c "import $1" >/dev/null 2>&1 && return 0
  pip install -q "$2" >/dev/null 2>&1
}

ruff_ci() {
  ensure_pytool ruff "ruff>=0.6.0"
  python3 -m ruff check --output-format=concise --select E9,F63,F7,F82 "${EXISTING_TARGETS[@]}"
}
ruff_governed() {
  ensure_pytool ruff "ruff>=0.6.0"
  python3 -m ruff check --config pyproject.toml \
    packaging_manifest.py docker/entrypoint.py tools/sync_packaging_files.py \
    pct/giurisprudenza_corpus.py lex/http_bounded_bridge.py lex/context/studio_context.py \
    lex/retrieval lex/formatting/answer_builder.py \
    tests/test_packaging_consistency.py tests/test_docker_entrypoint.py
}
flake8_ci() {
  ensure_pytool flake8 "flake8>=7.0.0"
  python3 -m flake8 "${EXISTING_TARGETS[@]}"
}
pycompile_ci() {
  python3 - <<'PY'
import compileall, py_compile, sys
from pathlib import Path
ok = True
for d in (Path("pct"), Path("web"), Path("lex"), Path("tests")):
    if d.exists():
        ok = compileall.compile_dir(str(d), quiet=1) and ok
paths = sorted(Path("tools").glob("*.py"))
paths += [Path(f) for f in ("worker.py", "gunicorn.conf.py", "visible_signature.py", "wsgi.py") if Path(f).exists()]
# local_signer_mod non e' nei target CI ma lo compiliamo: e' distribuito ai client
paths += sorted(Path("local_signer_mod").glob("*.py"))
for p in paths:
    try:
        py_compile.compile(str(p), doraise=True)
    except py_compile.PyCompileError as exc:
        print(exc); ok = False
sys.exit(0 if ok else 1)
PY
}

step "Ruff (E9,F63,F7,F82)"   ruff_ci
step "Ruff governed modules"  ruff_governed
step "Flake8"                 flake8_ci
step "Compile Python"         pycompile_ci

# ---------------------------------------------------------------------------
# 1. Artefatti generati (i piu' frequenti colpevoli di CI rossa)
# ---------------------------------------------------------------------------
step "Packaging sync"            python3 tools/sync_packaging_files.py --check
step "API contracts + openapi"   python3 scripts/react-migration/generate_api_contracts.py --check
step "OpenAPI valido"            python3 scripts/validate_openapi.py docs/openapi.yaml
step "Backend security map"      python3 scripts/react-migration/generate_backend_security_map.py --check
step "App V2 page registry"      python3 scripts/react-migration/generate_app_v2_page_registry.py --check
step "App V2 test docs"          python3 scripts/react-migration/generate_app_v2_test_docs.py --check
step "App V2 area requirements"  python3 scripts/react-migration/generate_app_v2_area_requirements.py --check
step "Governance repo"           python3 tools/check_repo_governance.py

# ---------------------------------------------------------------------------
# 2. Gate frontend — la CI esegue TUTTI questi script, non solo i contratti
#    (pnpm --filter @iusentra/studio test)
# ---------------------------------------------------------------------------
# Suite `node --test` eseguita dalla CI dentro `pnpm --filter @iusentra/studio
# test`: copre rilevamento del foglio, acquisizione, OCR ed elenco documenti.
# Lezione del 13/09/2026: il gate locale non la eseguiva e una regressione del
# rilevamento su sfondo chiaro e' arrivata fino alla CI.
step "Test JS acquisizione"      node --test tests/js/document_capture.test.mjs tests/js/fascicolo_document_list.test.mjs tests/js/document_acquisition.test.mjs tests/js/acquisizione_cartella_portale.test.mjs tests/js/lettura_fascicolo.test.mjs tests/js/letture_fascicolo.test.mjs tests/js/ocr_blocks.test.mjs tests/js/salvataggio_cliente.test.mjs tests/js/conversazione_portale.test.mjs
# Lezione del 21/12/2026: la sola suite qui sopra non bastava; la CI esegue l'intero
# `pnpm --filter @iusentra/studio test` (job «Lint + syntax» e «Frontend React contratti») e i collaudi
# di Lex nel browser e su Android simulato (job «Storybook»): una voce di menu senza esempi e il test
# Android rimasto senza il saluto della segretaria sono arrivati fino alla CI con il gate locale verde.
step "Test studio completi"      pnpm --filter @iusentra/studio test
step "Lex nel browser e Android" bash -c 'node frontend/scripts/check-lex-read.mjs && node frontend/scripts/check-lex-android-read.mjs'
# Replica dello step CI «Published React source provenance» (ci.yml, job «Lint + syntax»): il bundle
# pubblicato registra l'impronta dei sorgenti, compreso frontend/package.json. Lezione del 29/10/2026:
# il solo cambio di versione in package.json ha fermato la CI con il gate locale verde.
step "Test JS catalogo modelli" node --test tests/js/schede_modelli_catalogo.test.mjs
step "Provenienza bundle React"  node frontend/scripts/check-published-react-sources.mjs
step "Ordine hook React"         node frontend/scripts/check-hook-order.mjs
step "React contracts"           node frontend/scripts/check-react-contracts.mjs
step "Presidi notifiche legali"  node frontend/scripts/check-notifiche-legali-presidi.mjs
step "UI preset sequence"        node scripts/react-migration/audit-ui-preset-sequence.mjs
step "Design system governance"  node scripts/react-migration/check-design-system-governance.mjs
step "App V2 frontend"           node frontend/scripts/check-app-v2-frontend.mjs
step "Assistente vocale studio"  node frontend/scripts/check-studio-voice-assistant.mjs
step "Legal skills"              node frontend/scripts/check-legal-skills.mjs
step "Storybook page coverage"   node frontend/scripts/check-storybook-page-coverage.mjs
step "UI coverage"               python3 scripts/validate_ui_coverage.py
step "TypeScript typecheck"      npm --prefix frontend run typecheck --silent
step "Vite build"                npm --prefix frontend run build:vite --silent
step "Storybook build statico"   npm --prefix frontend run build-storybook --silent
# Stesso gate del job CI «Storybook: pagine e accessibilità» (storie + controlli axe).
# Richiede Chromium di Playwright: `npx --prefix frontend playwright install chromium`.
step "Storybook accessibilità"   npm --prefix frontend run test:storybook --silent
step "CSS generato isolato"      npm --prefix frontend run test:generated-sources --silent

# ---------------------------------------------------------------------------
# 3. Pytest dei gate (salta con --fast)
# ---------------------------------------------------------------------------
if [ "$FAST" -eq 0 ]; then
  # Raccolta dell'INTERA suite: non esegue i test ma importa ogni modulo, quindi
  # scopre in 8 secondi cio' che altrimenti si vede solo nei 75 job sharded della
  # CI — un simbolo rimosso da un modulo e ancora importato da un test.
  # Lezione del 13/09/2026: la riscrittura di web/services/document_ocr.py ha
  # tolto `paragraphs_from_pdf` e 11 shard core sono andati rossi in CI.
  step "Raccolta pytest completa"  python3 -m pytest -q --collect-only tests/ --tb=short
  step "Pytest core CI (10 shard)" pytest_core_ci
  step "Pytest contratti openapi"  python3 -m pytest -q tests/test_openapi_contracts_phase6.py --tb=short
  # Acquisizione documenti (editor atti): OCR, impaginazione, contratti React,
  # ricerca del fascicolo. Sono i moduli piu' toccati e i piu' veloci da eseguire.
  # Strumenti forensi: 73 calcolatori con base normativa, il contratto fra
  # schema dei moduli e default del dominio e i termini processuali. Il contratto
  # si rompe ogni volta che si aggiunge un campo senza il suo default.
  step "Pytest strumenti legali" python3 scripts/run_pytest_phases.py --suite legal-tools \
    --suite-subdivide-items --batch-size 20 --timeout-minutes 5 -- --tb=short
  step "Pytest acquisizione/OCR" python3 scripts/run_pytest_phases.py --suite acquisition-ocr \
    --suite-subdivide-items --batch-size 20 --timeout-minutes 5 -- --tb=short
  # Catalogazione dal titolo (141 regole con fonte Normattiva) e lettura del
  # fascicolo di Lex: sono il cuore del fascicolo e non hanno dipendenze lente.
  step "Pytest catalogo/lettura"   python3 -m pytest -q tests/test_document_catalog_titoli.py tests/test_document_catalog_fields.py tests/test_document_catalog_structural_identity.py tests/test_fascicolo_lettura.py tests/test_lex_lettura_fascicolo.py tests/test_procedura_fasi.py tests/test_fascicolo_pec_presidio.py tests/test_fascicolo_lettura_verifiche.py tests/test_fascicolo_bonifico_ricevuto.py tests/test_document_catalog_conferma.py --tb=short
  # Catena del fascicolo (pct/catena): mappa confrontata col codice, guardiano, collaudo end-to-end di ogni materia.
  # Se una catena si interrompe (un termine certo senza scadenza, un'udienza fuori agenda, una riparazione che non
  # chiude) il gate è rosso.
  step "Pytest catena del fascicolo" python3 -m pytest -q tests/test_catena_mappa.py tests/test_catena_guardiano.py tests/test_catena_guardiano_runtime.py tests/test_catena_collaudo_notturno.py tests/test_termini_riti.py tests/test_catena_collaudo_materie.py --tb=short
  # Job CI «E2E smoke», passo «Compilation sheets and complete document flow».
  step "Pytest schede e flusso documentale" env PCT_MULTI_TENANT=0 "$PY_BIN" -m pytest -q --no-cov tests/test_schede_compilazione.py tests/test_patch_24410_guardrails.py tests/test_redazione_guidata.py
  step "Pytest registry/gates"     python3 -m pytest -q tests/test_app_v2_page_registry.py tests/test_app_v2_test_plan_phase10.py tests/test_ci_cd_gates_phase11.py --tb=short
  # Shell React e bridge di dominio: e' la suite che esercita ogni
  # `react_*_bridge.py`, cioe' il punto in cui cade quasi ogni modifica ai
  # presidi. La raccolta completa qui sopra non basta: uno stub di test con la
  # firma vecchia si importa benissimo e fallisce solo quando gira.
  # Lezione del 15/09/2026: l'aggiunta di `fatti_archivio=` alla chiamata del
  # presidio documentale ha lasciato uno stub a tre argomenti in
  # tests/test_react_shell.py e la CI e' andata rossa a gate locale verde,
  # bloccando la sincronizzazione del branch gemello e il deploy.
  step "Pytest shell React" python3 scripts/run_pytest_phases.py --suite react-shell \
    --suite-subdivide-items --batch-size 20 --timeout-minutes 5 -- --tb=short
  step "Pytest security fase 5"    python3 -m pytest -q tests/test_backend_security_phase5.py --tb=short
  # Replica dello step CI "RBAC tenant App V2 security gates" (ci.yml, job
  # "Lint + syntax"): senza questi il gate locale era cieco sui contratti
  # feature flag/routing App V2 (lezione del 05/08/2026: CI rossa su
  # test_app_v2_feature_flags mai eseguito localmente).
  step "Pytest RBAC/flag App V2"   python3 -m pytest -q tests/test_auth.py tests/test_tenant_isolation_runtime.py tests/test_app_v2_feature_flags.py tests/test_app_v2_routing.py --tb=short
  step "Pytest area requirements"  python3 -m pytest -q tests/test_app_v2_area_requirements_phase8.py tests/test_ui_coverage_phase9.py --tb=short
  # Packaging/dist + Local Signer: validano cio' che build_dist.py produce e i
  # file distribuiti ai client. Sono lo shard CI "Local Signer e PKCS#11" che
  # rompeva la CI quando il gate locale non li eseguiva (es. dist non allineato,
  # support_agent.py nei file richiesti). Vanno SEMPRE eseguiti quando si tocca
  # tools/, local_signer_mod/ o l'impacchettamento.
  step "Pytest packaging/dist"     python3 -m pytest -q tests/test_build_dist.py tests/test_packaging_consistency.py --tb=short
  step "Pytest local signer"       python3 -m pytest -q tests/test_local_signer.py --tb=short
  # Banco di prova di Lex (docs/LEX_BANCO_PROVA.md): 46 domande reali sullo studio
  # di esempio. Fallisce se una domanda gia' risolta (tests/lex_banco/soglia.json)
  # torna sbagliata. Dopo un miglioramento: scripts/lex_banco_prova.py --aggiorna-soglia.
  step "Lex banco di prova"        python3 -m pytest -q tests/test_lex_banco_prova.py --tb=short
fi

# ---------------------------------------------------------------------------
# Esito
# ---------------------------------------------------------------------------
printf '\n\033[1m================ ESITO GATE LOCALE ================\033[0m\n'
printf 'Passati: %d  Falliti: %d\n' "$PASS" "$FAIL"
if [ "$FAIL" -gt 0 ]; then
  printf '\033[31mGate falliti:\033[0m\n'
  for s in "${FAILED_STEPS[@]}"; do printf '  - %s\n' "$s"; done
  printf '\n\033[31mNON PUSHARE: correggi i gate falliti e rilancia.\033[0m\n'
  exit 1
fi
printf '\033[32mTutti i gate verdi: push consentito.\033[0m\n'
