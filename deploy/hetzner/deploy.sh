#!/usr/bin/env bash
# deploy.sh — sincronizza branch, ricrea servizi, imposta cron backup.
# Eseguire come root in /opt/iusentra/repo o da qualsiasi path tramite REPO_DIR.
set -euo pipefail

if [ "$#" -gt 1 ]; then
  echo "Un solo modo di deploy e consentito." >&2
  exit 2
fi
case "${1:-}" in
  ""|--check-only|--sync-only) ;;
  *) echo "Modo di deploy non riconosciuto." >&2; exit 2 ;;
esac

IUSENTRA_HOME="${IUSENTRA_HOME:-/opt/iusentra}"
REPO_DIR="${REPO_DIR:-${IUSENTRA_HOME}/repo}"
REPO_URL="${REPO_URL:-https://github.com/antmm2605/IUSENTRA.git}"
BRANCH="${BRANCH:-main}"
ENV_FILE="${IUSENTRA_ENV_FILE:-${IUSENTRA_HOME}/.env.hetzner}"
COMPOSE_FILE="deploy/hetzner/docker-compose.hetzner.yml"
EXPECTED_SHA="${EXPECTED_SHA:-}"
if [ -n "$EXPECTED_SHA" ] && ! [[ "$EXPECTED_SHA" =~ ^[0-9a-f]{40}$ ]]; then
  echo "EXPECTED_SHA non valido" >&2
  exit 1
fi
if [ "${1:-}" = "--sync-only" ]; then
  if [ -z "$EXPECTED_SHA" ]; then
    echo "EXPECTED_SHA obbligatorio per sincronizzare la release verificata." >&2
    exit 1
  fi
  if [ ! -d "$REPO_DIR/.git" ]; then
    echo "Repository mancante: sincronizzazione senza deploy interrotta." >&2
    exit 1
  fi
  readonly IUSENTRA_SYNC_VERIFIED_SHA="$EXPECTED_SHA"
fi

# ---------------------------------------------------------------------------
# 1. Verifica file ambiente
# ---------------------------------------------------------------------------
if [ ! -f "$ENV_FILE" ]; then
  echo "File ambiente mancante: $ENV_FILE" >&2
  echo "Copia deploy/hetzner/env.hetzner.example in $ENV_FILE e compila dominio e secrets." >&2
  exit 1
fi

set -a
# shellcheck source=/dev/null
source "$ENV_FILE"
set +a
if [ "${1:-}" = "--sync-only" ] && [ "${EXPECTED_SHA:-}" != "$IUSENTRA_SYNC_VERIFIED_SHA" ]; then
  echo "EXPECTED_SHA modificato dal file ambiente: sincronizzazione interrotta." >&2
  exit 1
fi

: "${IUSENTRA_DOMAIN:?Impostare IUSENTRA_DOMAIN in $ENV_FILE}"
: "${ACME_EMAIL:?Impostare ACME_EMAIL in $ENV_FILE}"
: "${PCT_SECRET_KEY:?Impostare PCT_SECRET_KEY in $ENV_FILE}"
: "${SECRET_KEY:?Impostare SECRET_KEY in $ENV_FILE}"
: "${FERNET_PRIMARY_KEY:?Impostare FERNET_PRIMARY_KEY in $ENV_FILE}"
: "${AUDIT_HMAC_KEY:?Impostare AUDIT_HMAC_KEY in $ENV_FILE}"

# ---------------------------------------------------------------------------
# 2. Directory runtime
# ---------------------------------------------------------------------------
mkdir -p \
  "${IUSENTRA_DATA_DIR:-$IUSENTRA_HOME/data}" \
  "${IUSENTRA_BACKUP_DIR:-$IUSENTRA_HOME/backups}" \
  "${IUSENTRA_CADDY_DATA_DIR:-$IUSENTRA_HOME/caddy_data}" \
  "${IUSENTRA_CADDY_CONFIG_DIR:-$IUSENTRA_HOME/caddy_config}" \
  "$IUSENTRA_HOME/import" \
  /var/log/iusentra
chmod 750 \
  "${IUSENTRA_DATA_DIR:-$IUSENTRA_HOME/data}" \
  "${IUSENTRA_BACKUP_DIR:-$IUSENTRA_HOME/backups}" \
  "$IUSENTRA_HOME/import" || true

# ---------------------------------------------------------------------------
# 3. Sincronizza repository
# ---------------------------------------------------------------------------
exec 9>"$IUSENTRA_HOME/deploy.lock"
flock -n 9 || { echo "Deploy già in corso sul server." >&2; exit 1; }
if [ ! -d "$REPO_DIR/.git" ]; then
  if [ "${1:-}" = "--check-only" ] || [ "${1:-}" = "--sync-only" ]; then
    echo "Repository mancante: verificare il primo impianto prima del deploy." >&2
    exit 1
  fi
  git clone --branch "$BRANCH" "$REPO_URL" "$REPO_DIR"
else
  git -C "$REPO_DIR" fetch origin "$BRANCH"
  REMOTE_SHA="$(git -C "$REPO_DIR" rev-parse FETCH_HEAD)"
  TARGET_REF="${EXPECTED_SHA:-$REMOTE_SHA}"
  if [ "$TARGET_REF" != "$REMOTE_SHA" ]; then
    echo "Deploy bloccato: il commit richiesto non è più la testa del branch." >&2
    exit 1
  fi

  # Una release non può cancellare hotfix o sorgenti non consolidati.
  # Richiedere l'allineamento prima di cambiare checkout o creare immagini.
  # Un file tracciato già uguale alla release (anche cancellato qui e tolto
  # dalla release) non è un hotfix: il checkout non perde nulla. Caso reale
  # del 25/09/2026: backup/config.json e backup/registro.json, file di runtime
  # entrati per errore nel repository, cancellati sul server e tolti in 2.401.2.
  DIRTY=""
  while IFS= read -r riga; do
    [ -z "$riga" ] && continue
    stato="${riga:0:2}"
    percorso="${riga:3}"
    if [[ "$stato" != "??" && "$stato" =~ ^[\ MD][\ MD]$ && "$percorso" != \"* && "$percorso" != *" -> "* ]]; then
      if [ -e "$REPO_DIR/$percorso" ]; then
        if git -C "$REPO_DIR" cat-file -e "$TARGET_REF:$percorso" 2>/dev/null \
          && [ "$(git -C "$REPO_DIR" rev-parse "$TARGET_REF:$percorso")" = "$(git -C "$REPO_DIR" hash-object -- "$percorso")" ]; then
          continue
        fi
      elif ! git -C "$REPO_DIR" cat-file -e "$TARGET_REF:$percorso" 2>/dev/null; then
        continue
      fi
    fi
    DIRTY+="$riga"$'\n'
  done <<< "$(git -C "$REPO_DIR" status --porcelain)"
  if [ -n "$DIRTY" ]; then
    echo "Deploy bloccato: modifiche locali da preservare e consolidare in $REPO_DIR." >&2
    printf '%s\n' "$DIRTY" | head -50 >&2
    exit 1
  fi
  if ! git -C "$REPO_DIR" merge-base --is-ancestor HEAD "$TARGET_REF"; then
    echo "Deploy bloccato: la release non contiene tutti i commit del server." >&2
    exit 1
  fi
  # Leggere il presidio dalla release candidata, prima di cambiare sorgenti.
  GUARD_FILE="$(mktemp)"
  trap 'rm -f "$GUARD_FILE"' EXIT
  git -C "$REPO_DIR" show "$TARGET_REF:deploy/hetzner/check_runtime_sources.py" > "$GUARD_FILE"
  python3 "$GUARD_FILE" --repo "$REPO_DIR" --target "$TARGET_REF"
  rm -f "$GUARD_FILE"
  trap - EXIT
  if [ "${1:-}" = "--check-only" ]; then
    echo "Verifica pre-deploy superata; nessun checkout o riavvio eseguito."
    exit 0
  fi
  # Qui le sole differenze rimaste coincidono con la release: -f le allinea
  # senza perdere nulla (senza -f git rifiuta un file già uguale alla release).
  git -C "$REPO_DIR" checkout -f -B "$BRANCH" "$TARGET_REF"

fi

DEPLOYED_COMMIT="$(git -C "$REPO_DIR" rev-parse --short HEAD)"
echo "Branch: $BRANCH — commit: $DEPLOYED_COMMIT"

cd "$REPO_DIR"
if [ -n "$EXPECTED_SHA" ] && [ "$(git rev-parse HEAD)" != "$EXPECTED_SHA" ]; then
  echo "Commit diverso da quello verificato dalla CI" >&2
  exit 1
fi
if [ "${1:-}" = "--sync-only" ]; then
  echo "Sorgenti sincronizzati al commit verificato; runtime e migrazioni non avviati."
  exit 0
fi

# ---------------------------------------------------------------------------
# 4. Profilo Docker Compose
# ---------------------------------------------------------------------------
# COMPOSE_PROFILES può essere impostato in .env.hetzner.
# Valore consigliato: "ai" per avviare il sidecar Ollama.
# Lasciare vuoto per disabilitare Ollama (PCT_LOCAL_AI_ENABLED=0).
PROFILES="${COMPOSE_PROFILES:-}"
PROFILE_ARGS=()
if [ -n "$PROFILES" ]; then
  IFS=',' read -r -a profile_list <<< "$PROFILES"
  for p in "${profile_list[@]}"; do
    p="$(echo "$p" | xargs)"
    [ -n "$p" ] && PROFILE_ARGS+=("--profile" "$p")
  done
fi

profile_enabled() {
  local wanted="$1"
  local p
  IFS=',' read -r -a profile_check_list <<< "${PROFILES:-}"
  for p in "${profile_check_list[@]}"; do
    p="$(echo "$p" | xargs)"
    [ "$p" = "$wanted" ] && return 0
  done
  return 1
}

wait_for_compose_services() {
  local timeout="${IUSENTRA_DEPLOY_HEALTH_TIMEOUT:-180}"
  if ! [[ "$timeout" =~ ^[0-9]+$ ]] || (( timeout < 30 )); then
    timeout=180
  fi

  local deadline=$((SECONDS + timeout))
  local container_ids=()
  local container_id
  local name
  local running
  local health
  local pending
  local status_lines=()
  local services=("$@")

  while true; do
    pending=0
    status_lines=()
    mapfile -t container_ids < <(docker compose \
      --env-file "$ENV_FILE" \
      -f "$COMPOSE_FILE" \
      "${PROFILE_ARGS[@]}" \
      ps -q "${services[@]}")

    if (( ${#container_ids[@]} == 0 )); then
      pending=1
      status_lines+=("nessun container rilevato")
    fi

    for container_id in "${container_ids[@]}"; do
      name="$(docker inspect --format '{{.Name}}' "$container_id" 2>/dev/null | sed 's#^/##' || true)"
      running="$(docker inspect --format '{{.State.Running}}' "$container_id" 2>/dev/null || echo false)"
      health="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$container_id" 2>/dev/null || echo unknown)"
      status_lines+=("${name:-$container_id}: running=${running}, health=${health}")

      if [[ "$running" != "true" ]]; then
        pending=1
      elif [[ "$health" == "starting" || "$health" == "unhealthy" || "$health" == "unknown" ]]; then
        pending=1
      fi
    done

    if (( pending == 0 )); then
      return 0
    fi

    if (( SECONDS >= deadline )); then
      printf 'Timeout health container dopo %ss:\n' "$timeout" >&2
      printf ' - %s\n' "${status_lines[@]}" >&2
      return 1
    fi

    sleep 5
  done
}

cleanup_compose_conflict_containers() {
  local cleanup_script="${REPO_DIR}/deploy/hetzner/cleanup_compose_conflicts.sh"
  if [ ! -f "$cleanup_script" ]; then
    echo "Script pulizia container Compose non trovato: $cleanup_script" >&2
    return 0
  fi

  IUSENTRA_COMPOSE_PROJECT=iusentra \
    IUSENTRA_CLEANUP_RUNNING_TEMP="${IUSENTRA_CLEANUP_RUNNING_TEMP:-1}" \
    bash "$cleanup_script" || echo "Attenzione: pulizia container temporanei Compose non completata."
}

compose_up_with_cleanup() {
  local attempt=1
  while true; do
    if docker compose \
      --env-file "$ENV_FILE" \
      -f "$COMPOSE_FILE" \
      "${PROFILE_ARGS[@]}" \
      up "$@"; then
      return 0
    fi

    if (( attempt >= 2 )); then
      return 1
    fi

    echo "docker compose up non riuscito: pulisco container temporanei e riprovo una volta..." >&2
    cleanup_compose_conflict_containers
    attempt=$((attempt + 1))
  done
}

# ---------------------------------------------------------------------------
# 5. Build e avvio servizi
# ---------------------------------------------------------------------------
PREPARATION_REGISTRY=""

preparation_python() {
  docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "${PROFILE_ARGS[@]}" \
    run --no-deps --rm --entrypoint python -e "PCT_TENANTS_REGISTRY=$PREPARATION_REGISTRY" app "$@"
}

prepare_release_registry() {
  PREPARATION_REGISTRY="/data/.tenants-preflight-$(git rev-parse --short HEAD)-$$.json"
  preparation_python -m tools.prepare_deploy_registry --tenant-registry /data/tenants.json --output "$PREPARATION_REGISTRY"
  trap cleanup_release_registry EXIT
}

cleanup_release_registry() {
  preparation_python -c 'import sys; from pathlib import Path; Path(sys.argv[1]).unlink(missing_ok=True)' "$PREPARATION_REGISTRY"
}

adopt_termini_before_start() {
  [ "${IUSENTRA_DEPLOY_ADOPT_TERMINI:-0}" = "1" ] || return 0
  local compose=(docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "${PROFILE_ARGS[@]}")
  local service container running
  echo "Adozione SQL termini: arresto dei produttori prima del backup coerente."
  "${compose[@]}" stop app scheduler-worker ocr-worker
  for service in app scheduler-worker ocr-worker; do
    for container in $(docker ps -aq --filter label=com.docker.compose.project=iusentra --filter "label=com.docker.compose.service=$service"); do
      running="$(docker inspect --format '{{.State.Running}}' "$container")"
      if [ "$running" != "false" ]; then
        echo "Produttore $service ancora attivo: adozione e avvio sospesi." >&2
        return 1
      fi
    done
  done
  # Percorso stabile per riprendere lo stesso backup dopo un'interruzione.
  # Un errore lascia i produttori fermi: non riaprire il vecchio scrittore JSON.
  preparation_python \
    -m scripts.migra_termini_sql --tenant all \
    --report /data/backup/termini-sql-20261012/deploy-report.jsonl \
    --backup-dir /data/backup/termini-sql-20261012/adozione \
    --apply --writers-drained --initialize-missing
}

prepare_client_case_index_before_start() {
  # Catalogo derivato: preparazione esplicita della release, mai nella GET.
  # SQLite conserva un backup coerente; PostgreSQL usa DDL/transazione nativi.
  # Solo directory di lavoro degli indici, senza modificare il padre o i file di backup.
  local index_uid
  index_uid="$(preparation_python -c 'import os; print(os.geteuid())')"
  [[ "$index_uid" =~ ^[0-9]+$ ]] || return 1
  docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "${PROFILE_ARGS[@]}" \
    run --no-deps --rm --user 0:0 --entrypoint python app -c '
import os, sys
uid = int(sys.argv[1])
flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
base = os.open("/data", flags)
try:
    os.mkdir("backup", 0o711, dir_fd=base)
except FileExistsError:
    pass
backup = os.open("backup", flags, dir_fd=base)
for name in ("fascicoli-list-query-20261016", "receipt-query-index-20261017",
             "fascicoli-clienti-index-20261014", "reading-runtime-20261020",
             "operational-query-index-20261016", "pannelli-pronti",
             "tracking-proposals-sql-20261017"):
    try:
        os.mkdir(name, 0o700, dir_fd=backup)
    except FileExistsError:
        pass
    child = os.open(name, flags, dir_fd=backup)
    if uid and os.fstat(child).st_uid != uid:
        os.fchown(child, uid, -1)
    os.close(child)
os.close(backup)
os.close(base)
' "$index_uid"
  preparation_python -m tools.prepare_fascicoli_client_index --tenant-registry "$PREPARATION_REGISTRY" \
    --backup-dir /data/backup/fascicoli-clienti-index-20261014
  preparation_python -m tools.prepare_reading_runtime --tenant-registry "$PREPARATION_REGISTRY" \
    --backup-dir /data/backup/reading-runtime-20261020
  preparation_python -m tools.prepare_operational_query_indexes --tenant-registry "$PREPARATION_REGISTRY" \
    --backup-dir /data/backup/operational-query-index-20261016
  local list_check=0 service container
  preparation_python -m scripts.fascicoli_list_query_index --tenant all --check \
    --report /data/backup/fascicoli-list-query-20261016/deploy-check.jsonl || list_check=$?
  if [ "$list_check" = "2" ]; then
    # Righe dell'elenco da ricalcolare tutte (regole o fonti cambiate): lo scheduler della versione in uso
    # consumerebbe gli stessi aggiornamenti con le regole vecchie. Si ricalcola a produttori fermi (25/12/2026).
    echo "Elenco dei fascicoli: arresto dei produttori prima del ricalcolo delle righe."
    docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "${PROFILE_ARGS[@]}" stop app scheduler-worker ocr-worker
    for service in app scheduler-worker ocr-worker; do
      for container in $(docker ps -q --filter label=com.docker.compose.project=iusentra \
        --filter "label=com.docker.compose.service=$service"); do
        echo "Produttore ancora attivo: $container" >&2
        return 1
      done
    done
  elif [ "$list_check" != "0" ]; then
    return "$list_check"
  fi
  preparation_python -m scripts.fascicoli_list_query_index --tenant all --apply \
    --backup-dir /data/backup/fascicoli-list-query-20261016 \
    --report /data/backup/fascicoli-list-query-20261016/deploy-report.jsonl
  # Pannelli del fascicolo pronti: contatori di revisione delle fonti (trigger), backup solo se il piano cambia.
  preparation_python -m scripts.pannelli_pronti_prepara --tenant all --apply \
    --backup-dir /data/backup/pannelli-pronti
  preparation_python -m scripts.prepare_receipt_query_indexes --tenant all \
    --backup-dir /data/backup/receipt-query-index-20261017
}

prepare_template_catalog_before_start() {
  local compose=(docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "${PROFILE_ARGS[@]}")
  local result=0 container service
  preparation_python -m tools.prepare_template_catalog --tenant-registry "$PREPARATION_REGISTRY" --check || result=$?
  [ "$result" = "0" ] && return 0
  [ "$result" = "2" ] || return "$result"
  echo "Preparazione modelli: arresto degli scrittori prima del backup e dell'adozione SQL."
  "${compose[@]}" stop app scheduler-worker ocr-worker
  for service in app scheduler-worker ocr-worker; do
    for container in $(docker ps -q --filter label=com.docker.compose.project=iusentra \
      --filter "label=com.docker.compose.service=$service"); do
      echo "Scrittore ancora attivo: $container" >&2
      return 1
    done
  done
  preparation_python -m tools.prepare_template_catalog --tenant-registry "$PREPARATION_REGISTRY" --writers-drained \
    --backup-dir /data/backup/template-catalog-20261017
}

prepare_backup_dir_before_start() {
  # 23/12/2026: le migrazioni del deploy girano con l'utente dell'applicazione e creano qui la copia di sicurezza;
  # una /data/backup di root le faceva fallire con l'app già ferma. Come root si assegna soltanto la cartella:
  # nessun file interno cambia proprietario e un collegamento simbolico al suo posto ferma il deploy.
  docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "${PROFILE_ARGS[@]}" \
    run --no-deps --rm --user 0:0 --entrypoint sh app -c \
    'd=/data/backup; if [ -L "$d" ]; then echo "ERRORE: $d è un collegamento simbolico" >&2; exit 1; fi; mkdir -p "$d"; chown -h iusentra:iusentra "$d"'
}

prepare_scadenziario_before_start() {
  local domain="${1:-scadenziario}" module backup_dir
  local check_args=()
  case "$domain" in
    scadenziario) module=tools.prepare_scadenziario_sql ;;
    agenda) module=tools.prepare_agenda_sql ;;
    incassi)
      module=tools.prepare_invoice_receipts
      check_args=(--backup-dir /data/backup/incassi-sql-20261020)
      ;;
    *) return 1 ;;
  esac
  backup_dir="/data/backup/$domain-sql-20261019"
  [ "$domain" != "incassi" ] || backup_dir=/data/backup/incassi-sql-20261020
  local compose=(docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "${PROFILE_ARGS[@]}")
  local result=0 service container
  preparation_python -m "$module" --tenant-registry "$PREPARATION_REGISTRY" "${check_args[@]}" --check || result=$?
  [ "$result" = "0" ] && return 0
  [ "$result" = "2" ] || return "$result"
  echo "$domain: arresto dei produttori prima del backup e dell'adozione SQL."
  "${compose[@]}" stop app scheduler-worker ocr-worker
  for service in app scheduler-worker ocr-worker; do
    for container in $(docker ps -q --filter label=com.docker.compose.project=iusentra \
      --filter "label=com.docker.compose.service=$service"); do
      echo "Produttore ancora attivo: $container" >&2
      return 1
    done
  done
  preparation_python -m "$module" --tenant-registry "$PREPARATION_REGISTRY" \
    --writers-drained --backup-dir "$backup_dir"
}

install_lex_indexes_before_start() {
  # Indici del riconoscimento di Lex (vicini e schede): senza, in produzione la modalità S, la risposta pronta e la
  # wiki restano spente. Viaggiano con la versione (deploy/hetzner/lex_indici, impronte in manifesto.json) e si
  # installano in /data/lex con lo stesso installatore dell'8080, dall'immagine nuova e prima dell'avvio: i processi
  # leggono l'indice alla prima domanda. Un errore ferma il deploy.
  local compose=(docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "${PROFILE_ARGS[@]}")
  echo "Indici di Lex: installazione in /data/lex dagli indici della versione..."
  # Come root si prepara soltanto la cartella: /data è scrivibile dall'applicazione, quindi un collegamento simbolico
  # al posto di /data/lex ferma il deploy e «chown -h» non segue mai i collegamenti. Nessun file viene copiato,
  # cancellato o rinominato come root.
  "${compose[@]}" run --no-deps --rm --user 0:0 --entrypoint sh app -c \
    'd=/data/lex; if [ -L "$d" ]; then echo "ERRORE: $d è un collegamento simbolico" >&2; exit 1; fi; mkdir -p "$d"; [ -d "$d" ] && [ ! -L "$d" ] && chown -h iusentra "$d"'
  # L'installazione gira con l'utente dell'applicazione (quello dell'immagine): i file nascono già suoi e
  # l'installatore rifiuta qualsiasi collegamento simbolico nel percorso.
  "${compose[@]}" run --no-deps --rm --entrypoint python -e "IUSENTRA_COMMIT=$(git rev-parse --short HEAD)" app \
    scripts/installa_indice_vicini.py --rilascio --dati /data
  preparation_python scripts/installa_indice_vicini.py --stato --tutti --dati /data
}

verify_lex_indexes_after_start() {
  # Dopo l'avvio, dentro il servizio che risponde in chat: indici presenti, integri e uguali a quelli della versione.
  local compose=(docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "${PROFILE_ARGS[@]}")
  if ! "${compose[@]}" exec -T app python scripts/installa_indice_vicini.py --stato --tutti --dati /data \
     || ! "${compose[@]}" exec -T app python scripts/installa_indice_vicini.py --rilascio --controlla --dati /data; then
    echo "ERRORE: indici di Lex assenti, rovinati o diversi da quelli della versione in /data/lex: deploy non riuscito." >&2
    return 1
  fi
  echo "Indici di Lex: installati e integri."
}

prepare_tracking_proposals_before_start() {
  local compose=(docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "${PROFILE_ARGS[@]}")
  local result=0 container service
  preparation_python -m tools.migrate_tracking_passivo_sql --tenant-registry "$PREPARATION_REGISTRY" --tenant all --check || result=$?
  [ "$result" = "0" ] && return 0
  [ "$result" = "2" ] || return "$result"
  # Verifica con lo stesso utente della migrazione prima di fermare i servizi.
  preparation_python -c '
import os, tempfile
directory = "/data/backup/tracking-proposals-sql-20261017"
if os.path.islink(directory):
    raise RuntimeError("Directory backup Timesheet non valida")
with tempfile.TemporaryDirectory(dir=directory, prefix=".preflight-") as work:
    with tempfile.TemporaryFile(dir=work) as probe:
        probe.write(b"ok")
        probe.flush()
        os.fsync(probe.fileno())
'
  # La copia integrale dell'archivio SQL la decide la migrazione, studio per studio: solo prima di una scrittura
  # vera (proposte da inserire). Uno studio già pronto, o senza niente da migrare, non viene ricopiato.
  echo "Preparazione proposte Timesheet: arresto degli scrittori prima dell'adozione SQL (backup solo se si scrive)."
  "${compose[@]}" stop app scheduler-worker ocr-worker
  for service in app scheduler-worker ocr-worker; do
    for container in $(docker ps -q --filter label=com.docker.compose.project=iusentra \
      --filter "label=com.docker.compose.service=$service"); do
      echo "Scrittore ancora attivo: $container" >&2
      return 1
    done
  done
  preparation_python -m tools.migrate_tracking_passivo_sql --tenant-registry "$PREPARATION_REGISTRY" --tenant all --writers-drained \
    --backup-dir /data/backup/tracking-proposals-sql-20261017
}

CORE_BOOT_SERVICES=(redis)
CORE_HEALTH_SERVICES=(redis app)
if profile_enabled audit-worm; then
  CORE_BOOT_SERVICES+=(audit-postgres audit-worm audit-worm-init)
  CORE_HEALTH_SERVICES+=(audit-postgres audit-worm)
fi
CORE_BOOT_SERVICES+=(app)

check_build_capacity() {
  # Budget fisici cumulativi sullo stesso volume; il disco Docker non basta.
  python3 tools/check_build_space.py \
    --path-budget "$REPO_DIR=4" \
    --path-budget "${TMPDIR:-/tmp}=2" \
    --docker-root-budget-gib "${IUSENTRA_BUILD_DOCKER_BUDGET_GIB:-19}"
}

# Conserva una sola immagine precedente per il ripristino operativo.
if previous_image="$(docker container inspect --format '{{.Config.Image}}' iusentra-app 2>/dev/null)"; then
  export IUSENTRA_DOCKER_KEEP_REFS="${IUSENTRA_DOCKER_KEEP_REFS:-} ${previous_image}"
  candidate_sha="$(git rev-parse HEAD)"
  if [ "$previous_image" != "iusentra-app:$candidate_sha" ] && [ "$previous_image" != "iusentra-app:${candidate_sha:0:10}" ]; then
    rollback_ref_file="${IUSENTRA_DOCKER_ROLLBACK_IMAGE_FILE:-$REPO_DIR/../.iusentra-rollback-image}"
    rollback_ref_tmp="$(mktemp "${rollback_ref_file}.XXXXXX")"
    printf '%s\n' "$previous_image" > "$rollback_ref_tmp"
    mv -- "$rollback_ref_tmp" "$rollback_ref_file"
  fi
fi

python3 deploy/hetzner/ensure_official_sources_network.py

if [ "${IUSENTRA_DEPLOY_DRIVER:-compose}" = "portainer" ]; then
  # Build once; app and workers use the same immutable release image.
  RELEASE_SHA="$(git rev-parse HEAD)"
  if ! docker image inspect "iusentra-app:${RELEASE_SHA}" >/dev/null 2>&1; then
    prebuilt_loaded=0
    if [ -n "${IUSENTRA_PREBUILT_IMAGE_URL:-}" ]; then
      # Il workflow ha già verificato CI e concluso il backup preventivo.
      # Acquisizione e caricamento sequenziali evitano il picco con il backup.
      if python3 deploy/hetzner/load_verified_release_image.py \
        --revision "$RELEASE_SHA" --directory "$IUSENTRA_HOME/import"; then
        prebuilt_loaded=1
      else
        # Se e stata richiesta un'immagine verificata, non sostituirla
        # con una build diversa da quella collaudata sul PC.
        echo "Impossibile caricare l'immagine verificata della release: deploy interrotto." >&2
        exit 1
      fi
    fi
    if [ "$prebuilt_loaded" != "1" ]; then
      check_build_capacity
      docker build --label "org.opencontainers.image.revision=${RELEASE_SHA}" -t "iusentra-app:${RELEASE_SHA}" -f Dockerfile .
    fi
  fi
  # Anche un hotfix arrivato durante la build deve fermare il rimpiazzo.
  test -z "$(git status --porcelain)"
  python3 deploy/hetzner/check_runtime_sources.py --repo "$REPO_DIR" --target "$RELEASE_SHA"
  test "$(git rev-parse HEAD)" = "$RELEASE_SHA"
  # La build/caricamento e conclusa: libera la sola cache attribuita prima dei
  # backup di migrazione, mantenendo il runtime sano e il lock del deploy.
  python3 deploy/hetzner/cleanup_build_cache.py --phase preflight \
    --expected-sha "$RELEASE_SHA" --repo "$REPO_DIR" --deploy-lock-fd 9 \
    --report "$IUSENTRA_HOME/build-cache-after-image-${RELEASE_SHA}-$$.json"
  export IUSENTRA_APP_IMAGE="iusentra-app:${RELEASE_SHA}"
  prepare_release_registry
  if [ "${IUSENTRA_DEPLOY_ADOPT_TERMINI:-0}" = "1" ]; then
    export IUSENTRA_APP_IMAGE="iusentra-app:${RELEASE_SHA}"
    adopt_termini_before_start
  fi
  prepare_backup_dir_before_start
  prepare_scadenziario_before_start agenda
  prepare_scadenziario_before_start
  prepare_client_case_index_before_start
  prepare_scadenziario_before_start incassi
  prepare_template_catalog_before_start
  prepare_tracking_proposals_before_start
  install_lex_indexes_before_start
  python3 deploy/hetzner/prepare_lex_private_mounts.py
  python3 deploy/hetzner/portainer_deploy.py
else
  RELEASE_SHA="$(git rev-parse HEAD)"
  check_build_capacity
  docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "${PROFILE_ARGS[@]}" build
  test -z "$(git status --porcelain)"
  python3 deploy/hetzner/check_runtime_sources.py --repo "$REPO_DIR" --target "$RELEASE_SHA"
  test "$(git rev-parse HEAD)" = "$RELEASE_SHA"
  # Libera la cache della build prima dei backup di migrazione con il lock attivo.
  python3 deploy/hetzner/cleanup_build_cache.py --phase preflight \
    --expected-sha "$RELEASE_SHA" --repo "$REPO_DIR" --deploy-lock-fd 9 \
    --report "$IUSENTRA_HOME/build-cache-after-image-${RELEASE_SHA}-$$.json"
  prepare_release_registry
  adopt_termini_before_start
  prepare_backup_dir_before_start
  prepare_scadenziario_before_start agenda
  prepare_scadenziario_before_start
  prepare_client_case_index_before_start
  prepare_scadenziario_before_start incassi
  prepare_template_catalog_before_start
  prepare_tracking_proposals_before_start
  install_lex_indexes_before_start
  cleanup_compose_conflict_containers
  compose_up_with_cleanup -d --no-build --remove-orphans "${CORE_BOOT_SERVICES[@]}"

  echo "Attendo health app..."
  wait_for_compose_services "${CORE_HEALTH_SERVICES[@]}"

  cleanup_compose_conflict_containers
  compose_up_with_cleanup -d --no-build --remove-orphans
fi

# Il risultato del collaudo del lettore lo scrive l'utente del gestionale: un file creato dall'amministratore
# del server lo bloccava con «permesso negato» ogni notte (07/11/2026). Nessun altro file viene toccato.
# Il comando gira come root dentro il container: «chown -h» non segue i collegamenti simbolici e si tocca
# solo una cartella o un file regolare veri, mai un collegamento che punti a file di sistema.
docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "${PROFILE_ARGS[@]}" exec -T -u root scheduler-worker \
  sh -c 'd=/data/intelligence; f=$d/collaudo_lettore.json; [ -L "$d" ] && exit 0; mkdir -p "$d"; if [ -d "$d" ] && [ ! -L "$d" ]; then chown -h iusentra "$d"; fi; if [ -f "$f" ] && [ ! -L "$f" ]; then chown -h iusentra "$f"; fi' \
  || echo "Permessi del file del collaudo non riallineati (non bloccante)."

# Verifica del deploy: senza gli indici di Lex installati e integri il rilascio non è riuscito.
verify_lex_indexes_after_start

# ---------------------------------------------------------------------------
# 5b. Caddyfile della release
# ---------------------------------------------------------------------------
# Il Caddyfile e' montato come file singolo: il checkout lo sostituisce con un
# file nuovo, ma il container continua a vedere quello vecchio finche' non
# viene ricreato. Si ricrea solo Caddy, e solo se la configurazione e' cambiata.
sync_caddyfile() {
  local host_file="${IUSENTRA_CADDYFILE:-./Caddyfile}"
  case "$host_file" in
    /*) ;;
    *) host_file="$REPO_DIR/deploy/hetzner/${host_file#./}" ;;
  esac
  [ -f "$host_file" ] || return 0
  local compose=(docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "${PROFILE_ARGS[@]}")
  local atteso in_uso
  atteso="$(sha256sum "$host_file" | cut -d' ' -f1)"
  in_uso="$("${compose[@]}" exec -T caddy sha256sum /etc/caddy/Caddyfile 2>/dev/null | cut -d' ' -f1 || true)"
  if [ -n "$in_uso" ] && [ "$in_uso" = "$atteso" ]; then
    echo "Caddyfile invariato."
    return 0
  fi
  echo "Caddyfile cambiato: ricreo il solo container Caddy."
  "${compose[@]}" up -d --no-deps --force-recreate caddy \
    || echo "Caddy non ricreato: resta attiva la configurazione precedente." >&2
}
if [ "${IUSENTRA_DEPLOY_DRIVER:-compose}" = "portainer" ]; then
  # Con Portainer lo stack lo gestisce Portainer: un container Caddy creato da
  # qui si contenderebbe le porte con il suo.
  echo "Driver Portainer: se il Caddyfile e' cambiato, ricreare Caddy dallo stack."
else
  sync_caddyfile
fi

# ---------------------------------------------------------------------------
# 6. Pull modello Ollama (solo se il sidecar è attivo)
# ---------------------------------------------------------------------------
AI_ENABLED="${PCT_LOCAL_AI_ENABLED:-1}"
if [ "$AI_ENABLED" != "0" ] && [ "$AI_ENABLED" != "false" ]; then
  OLLAMA_CHAT_MODEL="${PCT_LOCAL_AI_CHAT_MODEL:-gemma3:1b}"
  if [ -n "$OLLAMA_CHAT_MODEL" ] && docker compose \
       --env-file "$ENV_FILE" \
       -f "$COMPOSE_FILE" \
       "${PROFILE_ARGS[@]}" \
       ps --services 2>/dev/null | grep -q "^ollama$"; then
    # Ollama aggiornato all'ultima versione pubblicata: i modelli nuovi (per
    # esempio l'architettura spark2_5 di Spark-X2.5, usata dalla catalogazione)
    # richiedono un motore recente. Il container si ricrea solo se l'immagine cambia.
    if [ "${IUSENTRA_DEPLOY_DRIVER:-compose}" = "portainer" ]; then
      echo "Driver Portainer: aggiornare l'immagine Ollama dallo stack."
    elif docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "${PROFILE_ARGS[@]}" pull ollama; then
      docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "${PROFILE_ARGS[@]}" up -d --no-deps ollama \
        || echo "Attenzione: Ollama non ricreato con l'immagine aggiornata." >&2
    else
      echo "Attenzione: aggiornamento dell'immagine Ollama non riuscito: resta la versione in uso." >&2
    fi
    # Il modello della seconda lettura del catalogo si scarica solo se è accesa (PCT_LEX_CATALOGO=1).
    MODELLI_OLLAMA=("$OLLAMA_CHAT_MODEL")
    case "${PCT_LEX_CATALOGO:-0}" in 1|true|yes|on) MODELLI_OLLAMA+=("${PCT_LEX_CATALOGO_MODELLO:-maternion/spark-x2.5:4b}") ;; esac
    for OLLAMA_MODEL in "${MODELLI_OLLAMA[@]}"; do
      echo "Verifico modello Ollama locale: $OLLAMA_MODEL"
      # Un modello gia' installato (anche un tag creato in locale con
      # `ollama create`, che nel registry non esiste) non blocca il deploy:
      # se il pull fallisce si usa la copia locale.
      if docker compose \
          --env-file "$ENV_FILE" \
          -f "$COMPOSE_FILE" \
          "${PROFILE_ARGS[@]}" \
          exec -T ollama ollama show "$OLLAMA_MODEL" >/dev/null 2>&1; then
        OLLAMA_MODEL_PRESENTE=1
      else
        OLLAMA_MODEL_PRESENTE=0
      fi
      if docker compose \
          --env-file "$ENV_FILE" \
          -f "$COMPOSE_FILE" \
          "${PROFILE_ARGS[@]}" \
          exec -T ollama ollama pull "$OLLAMA_MODEL"; then
        echo "Modello Ollama $OLLAMA_MODEL aggiornato."
      elif [ "$OLLAMA_MODEL_PRESENTE" = "1" ]; then
        echo "Modello Ollama $OLLAMA_MODEL non presente nel registry o registry non raggiungibile: uso la copia gia' installata."
      else
        echo "Attenzione: pull modello Ollama $OLLAMA_MODEL non riuscito e modello assente in locale — verificare manualmente."
      fi
    done
  fi
fi

# ---------------------------------------------------------------------------
# 7. Stato servizi
# ---------------------------------------------------------------------------
echo "Attendo health container..."
wait_for_compose_services

docker compose \
  --env-file "$ENV_FILE" \
  -f "$COMPOSE_FILE" \
  "${PROFILE_ARGS[@]}" \
  ps || true

# ---------------------------------------------------------------------------
# 7b. Leggi ordinarie essenziali nell'archivio Normattiva (Open Data non le distribuisce)
# ---------------------------------------------------------------------------
# Idempotente: inserisce solo gli atti mancanti o cambiati rispetto a lex/normativa/integrazioni/leggi_essenziali.jsonl.
# I vettori dei chunk nuovi li calcola il job notturno. Un errore qui non ferma il deploy.
if [ "${IUSENTRA_DEPLOY_IMPORT_FONTI:-0}" = "1" ]; then
if docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "${PROFILE_ARGS[@]}" \
     exec -T scheduler-worker test -f /data/normativa/normattiva.sqlite 2>/dev/null; then
  # Riallineamento degli articoli divisi male (c.p.a., articoli -bis/-ter fusi, articoli troncati sui rimandi).
  # Prima volta: copia di sicurezza del database se c'e' spazio (una sola, non si sovrascrive).
  docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "${PROFILE_ARGS[@]}" exec -T scheduler-worker sh -c '
    db=/data/normativa/normattiva.sqlite; copia=/data/normativa/normattiva.prima_riallineamento.sqlite
    if [ ! -f "$copia" ]; then
      serve=$(( $(stat -c %s "$db") / 1024 * 2 )); libero=$(df -k --output=avail /data/normativa | tail -1 | tr -dc 0-9)
      if [ "${libero:-0}" -gt "$serve" ]; then sqlite3 "$db" ".backup $copia" 2>/dev/null || cp "$db" "$copia"; echo "Copia di sicurezza: $copia";
      else echo "Spazio insufficiente per la copia di sicurezza: riallineamento rinviato al job notturno"; exit 0; fi
    fi
    python tools/normattiva_riallinea.py --db "$db"' \
    || echo "Attenzione: riallineamento degli articoli non riuscito (ci riprova il job notturno)." >&2
  echo "Integro le leggi ordinarie essenziali nell'archivio Normattiva..."
  docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "${PROFILE_ARGS[@]}" \
    exec -T scheduler-worker python tools/normattiva_integra_leggi.py --db /data/normativa/normattiva.sqlite \
    || echo "Attenzione: integrazione delle leggi essenziali non riuscita (ci riprova il job notturno)." >&2
else
  echo "Archivio Normattiva assente nel worker: integrazione delle leggi essenziali rinviata al job notturno."
fi

# ---------------------------------------------------------------------------
# 7c. Archivio completo della Corte costituzionale nel corpus giurisprudenziale di Lex (una tantum)
# ---------------------------------------------------------------------------
# Open data ufficiali (CC BY-SA 3.0): ~22.400 pronunce con massime, ~5 minuti e ~800 MB per corpus.
# Gira in background nel worker solo per i corpus (globale e di ogni studio) che non hanno ancora registrato
# l'import completo; un import interrotto riparte al deploy successivo. Se il download dal sito ufficiale
# non riesce il deploy prosegue: ci riprova il deploy successivo, il job settimanale tiene aggiornati gli anni recenti.
echo "Corte costituzionale: import una tantum dell'archivio open data (in background, solo se manca)..."
docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "${PROFILE_ARGS[@]}" exec -d -T scheduler-worker sh -c '
  cartella=/data/fonti_ufficiali/cortecost; mkdir -p "$cartella"
  python tools/cortecost_importa.py --cartella "$cartella" --scarica --tutti-i-tenant --se-assente \
    >> "$cartella/import.log" 2>&1' \
  || echo "Attenzione: import dell'archivio della Corte costituzionale non avviato (ci riprova il deploy successivo)." >&2
else
  echo "Importazioni delle fonti durante il deploy disattivate: archivi correnti preservati."
fi

# ---------------------------------------------------------------------------
# 8. Pulizia immagini e cache build Docker
# ---------------------------------------------------------------------------
echo "Pulizia immagini IUSENTRA obsolete e cache build Docker rigenerabile..."
if [ ! -f "$REPO_DIR/deploy/hetzner/cleanup_docker_images.sh" ]; then
  echo "Errore: procedura obbligatoria di pulizia Docker assente." >&2
  exit 1
fi
bash "$REPO_DIR/deploy/hetzner/cleanup_docker_images.sh"
if [ -e "$IUSENTRA_HOME/tmp-backup-snapshot" ] || [ -L "$IUSENTRA_HOME/tmp-backup-snapshot" ]; then
  # Il nome non prova contenuto, inattivita' o copertura del backup verificato.
  # post_deploy_cleanup.py segnala il residuo e mantiene cleanup_complete=false.
  echo "Snapshot temporaneo non verificato conservato: la pulizia resta da completare."
fi

# ---------------------------------------------------------------------------
# 9. Cron backup automatico (opt-in esplicito)
# ---------------------------------------------------------------------------
CRONTAB_MARKER="# iusentra-backup"
SKIP_BACKUP_CRON_FLAG="${IUSENTRA_SKIP_BACKUP_CRON:-0}"
DISABLE_BACKUP_JOBS_FLAG="${IUSENTRA_DISABLE_BACKUP_JOBS:-1}"
if [[ "${SKIP_BACKUP_CRON_FLAG,,}" =~ ^(1|true|yes|on)$ || "${DISABLE_BACKUP_JOBS_FLAG,,}" =~ ^(1|true|yes|on)$ ]]; then
  ( crontab -l 2>/dev/null | grep -v "$CRONTAB_MARKER" || true ) | crontab -
  echo "Cron backup: disattivato"
else
  CRON_SCHEDULE="${IUSENTRA_BACKUP_CRON_SCHEDULE:-15 2 * * *}"
  CRON_CMD="${CRON_SCHEDULE} bash ${REPO_DIR}/deploy/hetzner/backup.sh >> /var/log/iusentra/backup.log 2>&1"
  ( crontab -l 2>/dev/null | grep -v "$CRONTAB_MARKER" || true; echo "${CRON_CMD}  ${CRONTAB_MARKER}" ) | crontab -
  echo "Cron backup: ${CRON_SCHEDULE}"
fi

echo ""
echo "Deploy completato: commit=${DEPLOYED_COMMIT}  branch=${BRANCH}"
echo "Health: https://${IUSENTRA_DOMAIN}/api/pronto"
