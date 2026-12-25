#!/usr/bin/env bash
# Avvia il PostgreSQL 16 dei contratti di lettura (job «Letture native SQLite/PostgreSQL» di ci.yml).
#
# 25/12/2026: il registro pubblico AWS ha risposto «Data limit exceeded» e il servizio del job non partiva,
# fermando la CI e quindi il deploy. Si scarica la stessa immagine ufficiale (stessa impronta sha256, cioè lo
# stesso contenuto byte per byte) da tre registri che replicano le immagini ufficiali Docker, con più tentativi
# per ciascuno; il primo che risponde vince.
set -euo pipefail

IMPRONTA="sha256:a58e0deb74f7f4e9241cabc21dc18b9ba9d1e6d311fe099edbfd52fc8692c811"
REGISTRI=(public.ecr.aws/docker/library/postgres mirror.gcr.io/library/postgres docker.io/library/postgres)
UTENTE="${PG_UTENTE:-iusentra_test}"
DATABASE="${PG_DATABASE:-iusentra_reading}"

immagine=""
for registro in "${REGISTRI[@]}"; do
  for tentativo in 1 2 3; do
    if docker pull --quiet "${registro}@${IMPRONTA}"; then
      immagine="${registro}@${IMPRONTA}"
      break 2
    fi
    echo "::warning::${registro}: scaricamento non riuscito (tentativo ${tentativo}/3)"
    sleep $((tentativo * 10))
  done
done
if [ -z "$immagine" ]; then
  echo "::error::Immagine PostgreSQL 16 non scaricabile da nessuno dei registri"
  exit 1
fi

docker run -d --name iusentra-pg-ci \
  -e POSTGRES_USER="$UTENTE" \
  -e POSTGRES_PASSWORD="${PG_PASSWORD:-synthetic-test-only}" \
  -e POSTGRES_DB="$DATABASE" \
  -p 127.0.0.1:5432:5432 \
  --health-cmd "pg_isready -U $UTENTE -d $DATABASE" \
  --health-interval 5s --health-timeout 5s --health-retries 12 \
  "$immagine" > /dev/null

for _ in $(seq 1 60); do
  if [ "$(docker inspect -f '{{.State.Health.Status}}' iusentra-pg-ci)" = healthy ]; then
    echo "PostgreSQL 16 pronto (immagine da ${immagine%%@*})"
    exit 0
  fi
  sleep 2
done
docker logs iusentra-pg-ci 2>&1 | tail -20
echo "::error::PostgreSQL 16 non pronto entro 120 secondi"
exit 1
