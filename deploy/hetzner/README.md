# Deploy Hetzner CPX42

> Direttiva utente 13/10/2026: `main` è il solo branch operativo e predefinito per commit, push e deploy. Le istruzioni storiche sui branch gemelli e sul doppio push sono sostituite: nessun mirroring. I vecchi branch restano conservati come riferimenti storici; `chore/monorepo-foundation` resta intoccabile. Tutti i gate CI e le verifiche reali restano obbligatori.

Questa cartella contiene il profilo di produzione per spostare IUSENTRA su un server Hetzner Ubuntu, mantenendo Railway come sorgente dati solo durante la migrazione.

Guida di release collegata: `docs/DEPLOY_HETZNER_CPX42.md`.

## Protezione dei sorgenti prima del deploy

`deploy.sh --check-only` verifica senza checkout o riavvio: esclusione di deploy
concorrenti tramite lock sul server, testa remota ancora attuale, repository
pulito, inclusione di tutti i commit del server e hotfix dei container già
presenti nei sorgenti candidati. Lo stesso controllo precede anche il percorso
GitHub che riconosce un commit già distribuito.

Un errore blocca il rilascio. Non usare reset, clean, stash automatici o checkout
forzati per aggirarlo. Conservare una copia dei sorgenti effettivi del container,
confrontarli con repository e release, integrare le differenze corrette e provare
il comportamento prima del rebuild. I bundle React modificati sono confrontati integralmente con quelli del commit.
La release del 21/09/2026 conserva il bundle operativo copiato dal server;
per le modifiche successive si compila e verifica il bundle prima del commit.
Il controllo non è un backup dei dati e non autorizza rollback o ripristini.

Target validato per il server indicato:

- server: `ubuntu-16gb-nbg1-1`
- IP: `116.203.45.57`
- taglio: CPX42, 8 vCPU, 16 GB RAM, 320 GB disco locale
- runtime: Docker Compose, Caddy HTTPS, Redis, worker scheduler e worker OCR; sidecar Ollama solo con profilo `ai` esplicito
- persistenza: `/opt/iusentra/data`

## Prerequisiti DNS

Prima di avviare HTTPS automatico, puntare il dominio scelto al server:

```text
A    iusentra.tuodominio.it    116.203.45.57
AAAA iusentra.tuodominio.it    2a01:4f8:1c18:e49f::1
```

Usare il record `AAAA` solo se IPv6 e firewall sono configurati correttamente sul server.

## Bootstrap server

Sul server, come `root`:

```bash
curl -fsSL https://raw.githubusercontent.com/antmm2605/IUSENTRA/main/deploy/hetzner/bootstrap_ubuntu.sh | bash
```

Oppure copiare lo script e lanciarlo localmente:

```bash
bash deploy/hetzner/bootstrap_ubuntu.sh
```

Lo script installa Docker, Compose plugin, Git, UFW, OpenSC/pcscd, `zstd`, `unzip` e apre solo SSH, 80 e 443.

## Ambiente

Creare `/opt/iusentra/.env.hetzner` partendo da `env.hetzner.example`:

```bash
cp /opt/iusentra/repo/deploy/hetzner/env.hetzner.example /opt/iusentra/.env.hetzner
nano /opt/iusentra/.env.hetzner
```

Valori obbligatori per il deploy:

- `IUSENTRA_DOMAIN`
- `ACME_EMAIL`
- `PCT_SECRET_KEY`
- `SECRET_KEY`
- `FERNET_PRIMARY_KEY`
- `AUDIT_HMAC_KEY`
- `AUDIT_DATABASE_URL` per l'indice query/cache Postgres dell'audit probatorio
- `AUDIT_WORM_*` verso bucket S3-compatible con versioning e Object Lock
- `AUDIT_SIGNING_*` e, in modalita CAdES, `AUDIT_CADES_LOCAL_SIGNER_URL` / `AUDIT_CADES_VERIFY_URL`
- `AUDIT_TSA_URL` se `AUDIT_REQUIRE_TSA_FOR_SNAPSHOT=true`
- `PCT_DOC_KEY` se i documenti cifrati sono attivi

Se non e' ancora disponibile un provider WORM esterno, configurare il presidio
probatorio self-hosted S3-compatible con Object Lock prima del deploy:

```bash
cd /opt/iusentra/repo
bash deploy/hetzner/configure_audit_worm.sh
```

Lo script abilita il profilo `audit-worm`, genera credenziali WORM, Postgres
audit dedicato e chiave JWS in `/opt/iusentra/data/audit/keys` fuori dal
repository. Il deploy avvia poi `audit-worm`, `audit-worm-init` e
`audit-postgres` prima dell'app.

Variabili opzionali per PWA/Web Push:

- `IUSENTRA_WEB_PUSH_ENABLED=0` o `1`
- `IUSENTRA_VAPID_PUBLIC_KEY`
- `IUSENTRA_VAPID_PRIVATE_KEY`
- `IUSENTRA_VAPID_SUBJECT=mailto:admin@example.com`

Lasciare il canale disattivo finche' le chiavi VAPID reali non sono state generate e inserite solo nell'ambiente del server.

Default performance da mantenere su CPX42:

```bash
COMPOSE_PROFILES=
PCT_LOCAL_AI_ENABLED=0
IUSENTRA_LOCAL_AI_MAINTENANCE_ENABLED=0
IUSENTRA_MAILBOX_SYNC_AUTOMATIC_LIMIT=25
IUSENTRA_PEC_DOCUMENT_PRESIDIO_LIMIT=0
IUSENTRA_DEPOSIT_POLL_DAYS=3
IUSENTRA_PEC_CANCELLERIA_POLL_DAYS=2
```

Con questi valori i job frequenti controllano solo il nuovo o le code pendenti. Eventuali recuperi storici devono essere avviati come manutenzione esplicita, non lasciati allo scheduler automatico.

Configurazione guidata sul server:

```bash
cd /opt/iusentra/repo
bash deploy/hetzner/configure_web_push.sh
IUSENTRA_SKIP_BACKUP_CRON=1 IUSENTRA_DISABLE_BACKUP_JOBS=1 bash deploy/hetzner/deploy.sh
bash deploy/hetzner/verify_web_push.sh
```

`IUSENTRA_SKIP_BACKUP_CRON=1` e `IUSENTRA_DISABLE_BACKUP_JOBS=1` mantengono
disattivati il cron e gli archivi completi automatici. Non disattivano il backup
SQLite preventivo del workflow di deploy, che viene creato a ogni aggiornamento
effettivo salvo richiesta manuale esplicita.
Lo script genera chiavi VAPID EC P-256 se mancanti, abilita il canale, aggiorna `/opt/iusentra/.env.hetzner` con permessi `600` e non stampa la chiave privata nei log normali. Usare `--force` solo quando si vuole rigenerare la coppia di chiavi.

Generazione chiavi:

```bash
python3 - <<'PY'
import secrets
for name in ("PCT_SECRET_KEY", "PCT_DOC_KEY", "SECRET_KEY", "AUDIT_HMAC_KEY"):
    print(f"{name}={secrets.token_hex(32)}")
PY
```

Per `FERNET_PRIMARY_KEY` usare il generatore applicativo:

```bash
docker run --rm iusentra-app python -c "from core.security.secrets_manager import SecretsManager; print(SecretsManager.generate_key())"
```

## Deploy

Regola operativa obbligatoria: dopo ogni aggiornamento completato, committato e pushato sui branch operativo `main`, eseguire sempre il deploy su Hetzner CPX42. Il lavoro non e' concluso finche' `/opt/iusentra/repo` non punta al commit pushato, i container non sono healthy e `/api/pronto` non risponde.

**Da v2.241.1 il deploy parte automaticamente** da GitHub Actions quando viene pushato uno dei branch operativo ammesso, `main`. Workflow: `.github/workflows/deploy-hetzner.yml`. Per setup secrets, rotazione chiavi e rollback vedere `docs/DEPLOY_HETZNER_CPX42.md` sezione "Deploy automatico via GitHub Actions".

Il comando manuale sotto resta valido per esecuzioni fuori banda. Prima del deploy crea una copia SQLite coerente di tutti i tenant; il workflow GitHub esegue automaticamente gli stessi controlli.

```bash
cd /opt/iusentra/repo
python3 deploy/hetzner/backup_structured.py \
  --source-root /opt/iusentra/data/tenants \
  --backup-dir /opt/iusentra/backups \
  --retention-count 1 \
  --min-free-gib 2 \
  --prune-legacy-single-db
bash deploy/hetzner/deploy.sh
```
Verifiche:

```bash
docker compose --env-file /opt/iusentra/.env.hetzner -f deploy/hetzner/docker-compose.hetzner.yml ps
git rev-parse --short HEAD
curl -fsS https://iusentra.tuodominio.it/api/pronto
curl -I https://iusentra.tuodominio.it/app-v2/agenda/nuovo
curl -I https://iusentra.tuodominio.it/legal-intelligence/
curl -I https://iusentra.tuodominio.it/legal-intelligence/ricerca
curl -I https://iusentra.tuodominio.it/ricerca-legale
```

Pulizia obbligatoria dopo build/deploy:

```bash
bash deploy/hetzner/cleanup_docker_images.sh
```

Le immagini IUSENTRA vecchie non piu' usate dai container attivi e la cache di build Docker sono rigenerabili e non contengono dati degli studi. Dopo ogni deploy Hetzner vanno eliminate per evitare che il disco del server venga saturato da build precedenti. Non usare comandi che rimuovono volumi o dati applicativi.

Le ultime tre `curl` verificano il routing canonico di Ricerca legale (da v2.242.0): `/ricerca-legale` e i suoi sotto-path sono serviti dalla shell React come superficie principale, mentre `/legal-intelligence/` e `/legal-intelligence/ricerca` devono rispondere `301` verso i corrispondenti path `/ricerca-legale/*`. Restano serviti dal blueprint Flask solo il download `/ricerca-legale/fonte/<id>/scarica` e il diff `/ricerca-legale/daily/*`.

## Migrazione dati da Railway

Opzione preferita:

1. generare un backup applicativo o un archivio del volume `/data` su Railway;
2. scaricare il file in locale;
3. caricarlo sul server:

```bash
scp iusentra-data.tar.zst root@116.203.45.57:/opt/iusentra/import/
```

4. ripristinare:

```bash
bash /opt/iusentra/repo/deploy/hetzner/restore_data.sh /opt/iusentra/import/iusentra-data.tar.zst
bash /opt/iusentra/repo/deploy/hetzner/deploy.sh
```

## Backup server

### Copia preventiva del deploy

```bash
python3 /opt/iusentra/repo/deploy/hetzner/backup_structured.py \
  --source-root /opt/iusentra/data/tenants \
  --backup-dir /opt/iusentra/backups \
  --retention-count 1 \
  --min-free-gib 2 \
  --prune-legacy-single-db
```

La copia usa l'API SQLite, valida ogni database tenant con quick_check, salva SHA-256 e manifest e conserva una sola istantanea. La copia precedente viene rimossa soltanto dopo il successo completo della nuova. Il workflow la esegue sui push ordinari; può saltarla esclusivamente con l'input manuale skip_backup=true o il marcatore [no-backup].

La copia preventiva protegge i dati strutturati studio.db; non è un backup completo di documenti, allegati, posta, indici verticali o altri dati sotto /opt/iusentra/data.

### Archivio completo

```bash
bash /opt/iusentra/repo/deploy/hetzner/backup.sh
```

Il backup completo produce archivio e checksum in /opt/iusentra/backups e verifica il checksum generato. Va eseguito solo quando la destinazione dispone di spazio sufficiente; il controllo fail-closed non consente di saturare il nodo. Per il corpus completo è raccomandato uno storage separato dimensionato rispetto a /opt/iusentra/data.

I backup .tar.zst usano zstd a budget server e partono con nice/ionice prudenti. Ollama, modelli locali e download rigenerabili sono esclusi. Host e container applicativi usano Europe/Rome.

Dopo ogni deploy Hetzner il deploy esegue `bash deploy/hetzner/cleanup_docker_images.sh` e rimuove `/opt/iusentra/tmp-backup-snapshot` se presente. La posta multi-studio non deve essere sincronizzata in `/data/email`: scheduler e route devono usare solo `/data/tenants/<studio>/email`.

La retention dell'archivio completo resta governata da `IUSENTRA_BACKUP_RETENTION_COUNT`, `IUSENTRA_BACKUP_RETENTION_MIN_COUNT`, `IUSENTRA_BACKUP_RETENTION_DAYS` e `IUSENTRA_BACKUP_RETENTION_MAX_GIB`. Gli allegati PEC/email nuovi possono usare `IUSENTRA_EMAIL_ATTACHMENT_STORAGE=archive`; il lettore resta compatibile con i file storici sciolti.

## Ricerca legale e archivio fonti (v2.240.0)

Da v2.240.0 il motore giornaliero `LegalIntelligenceDailyEngine` salva ogni snapshot acquisito nel database SQLite `/opt/iusentra/data/legal_intelligence/daily.sqlite` (tabella `legal_source_snapshots`, campo `normalized_text`). Da quello stesso archivio la UI offre il pulsante "Scarica testo archiviato" su ogni scheda fonte (`/legal-intelligence/fonte/<id>/scarica`).

Per popolare l'archivio dopo il primo deploy:

```bash
# trigger manuale del controllo giornaliero (autenticato)
curl -fsS -X POST -H "Cookie: session=<session_id>" \
  https://iusentra.tuodominio.it/legal-intelligence/daily/esegui -o /dev/null -w "%{http_code}\n"
```

In alternativa il cron applicativo dello scheduler esegue lo stesso controllo alle 04:30. Lo studio puo' anche cliccare `Esegui controllo ora` dalla tab Fonti del nuovo `Motori Legali`.

Per verificare la persistenza:

```bash
docker compose --env-file /opt/iusentra/.env.hetzner \
  -f deploy/hetzner/docker-compose.hetzner.yml \
  exec app sqlite3 /data/legal_intelligence/daily.sqlite \
  "SELECT source_id, fetched_at, length(normalized_text) FROM legal_source_snapshots ORDER BY id DESC LIMIT 5"
```

Il backup completo (`backup.sh`) include `/opt/iusentra/data/legal_intelligence/` come parte di `/opt/iusentra/data`; il backup preventivo strutturato del deploy copre invece soltanto i database `studio.db` dei tenant.

## Note operative

- Il server CPX42 e' adeguato per app, Redis, OCR, scheduler e monitoring leggero.
- Lex/Ollama puo' girare sullo stesso host solo per modelli piccoli CPU; per carichi AI pesanti serve nodo dedicato o runtime locale dello studio.
- Il profilo Hetzner avvia il servizio Docker `ollama` e `deploy.sh` verifica/scarica `PCT_LOCAL_AI_CHAT_MODEL` (default `gemma3:1b`; consigliato `qwen3.5:9b` sul CPX42 senza GPU, da impostare in `.env.hetzner`; un tag creato in locale con `ollama create` e assente dal registry non blocca il deploy: se il pull fallisce si usa la copia installata). I parametri di generazione di Lex si regolano con `LEX_NUM_CTX` (uguale a `OLLAMA_CONTEXT_LENGTH`), `LEX_NUM_PREDICT`, `LEX_TEMPERATURE`, `LEX_LLM_TIMEOUT_S` e `LEX_THINK`, cosi' il widget Lex usa una sola pipeline backend senza dipendere dal companion browser per la risposta finale. La manutenzione AI automatica dello scheduler resta disattivata salvo opt-in esplicito con `IUSENTRA_LOCAL_AI_MAINTENANCE_ENABLED=1`, per evitare che il server carichi Ollama in background durante l'uso dell'app.
- Indici del riconoscimento di Lex (vicini e schede): viaggiano con la versione in `deploy/hetzner/lex_indici/` (impronte in `manifesto.json`). `deploy.sh` li installa in `/opt/iusentra/data/lex` prima dell'avvio con `scripts/installa_indice_vicini.py --rilascio --dati /data`, eseguito con l'utente dell'applicazione (come root si crea soltanto la cartella `/data/lex`, senza seguire collegamenti simbolici; l'installatore rifiuta ogni collegamento nel percorso) e dopo l'avvio verifica con `--stato --tutti` e `--rilascio --controlla`: se mancano o sono diversi il deploy fallisce. Senza indici la modalita' S, la risposta pronta e la wiki restano spente. Per aggiornare gli indici: sostituire i file della cartella, rigenerare `manifesto.json` e rilanciare `tests/test_installa_indice_vicini.py`.
- Local Deep Research non e' attivo nel deploy standard. Se lo studio decide di abilitarlo, usare `docker-compose.ldr.yml` come overlay solo con `IUSENTRA_DATA_DIR=/opt/iusentra/data`, bind LDR su `127.0.0.1` o dietro proxy autenticato, e mantenere fascicoli/dati cliente nel retrieval tenant-aware di Lex.
- Il Local Signer resta sul PC dell'avvocato e dialoga con `127.0.0.1`; non va spostato nel cloud.
- Gli artefatti PST/PDP/PAT runtime restano sotto `/opt/iusentra/data`, mai nel path del repository.

## Gestione Portainer

Procedura, stato e architettura: [PORTAINER.md](PORTAINER.md).


## Pulizia limitata al progetto

`cleanup_docker_images.sh` conserva le immagini usate dai container, i
riferimenti di ripristino e gli alias senza una release consolidata.
Non esegue prune globali: le immagini senza nome non dimostrano appartenenza
al progetto e la cache del motore può essere condivisa con altri lavori.

Per la cache il chiamante registra prima/dopo la build il censimento
`docker buildx du --format '{{json .}}'` e la provenienza del lavoro. Passa in
`IUSENTRA_DOCKER_CACHE_IDS` esclusivamente gli ID attribuiti a quella build,
separati da spazi. La rimozione usa un filtro esatto per ogni ID; un
identificativo non valido blocca tutto prima delle operazioni di pulizia,
mentre un errore di rimozione restituisce un esito non positivo.
L'assenza di ID conserva la cache non attribuita: non dimostra che la cache
del lavoro sia stata pulita. Il responsabile del rilascio deve riconciliare
l'inventario, conservare le parti richieste dalle immagini e registrare
spazio, elementi protetti ed eventuali problemi prima di chiudere il lavoro.
Volumi, database, dati e progetti estranei restano esclusi.

### Cache del daemon del deploy prima del backup e dopo il rilascio

Dalla 2.490.36 il workflow esegue `cleanup_build_cache.py` dopo il controllo
della CI, la protezione degli hotfix e la lettura del runtime, prima del
backup preventivo. Il checkout remoto può ancora essere quello precedente:
il workflow copia in `/tmp` soltanto l'helper della candidata verificata,
lo esegue e rimuove quella copia. Il rapporto distingue SHA candidato e
stato realmente in esecuzione. La stessa verifica viene ripetuta dopo il
deploy, prima della ricevuta complessiva della manutenzione.

Dalla 2.490.37 il template dei container usa il campo Go `ID` e confronta
l'entrypoint come lista JSON esatta. Il formato della cronologia Buildx usa
soltanto funzioni Go standard e trasporta in esadecimale i quattro campi
tecnici selezionati, poi decodificati e validati dall'helper. Non richiede
le funzioni aggiuntive disponibili soltanto nel formatter Docker.
Il gate iniziale della CI esegue il client Docker reale contro un'API HTTP
locale sintetica e il motore Go `text/template` usato da Buildx. Verifica
anche campi facoltativi assenti e caratteri speciali; in GitHub Actions
l'assenza degli strumenti richiesti fa fallire il controllo.

La candidata 2.490.40 corregge anche il riferimento della cronologia:
`history ls --format=json` restituisce `builder/nodo/id`, mentre
`history inspect` interroga BuildKit con il solo ID del record. L'helper
convalida prima tutte e tre le parti e conserva il builder esplicito; un
errore di lookup resta bloccante. La
[diagnosi in sola lettura del server](https://github.com/antmm2605/IUSENTRA/actions/runs/48244359804/job/148099029090)
ha verificato Docker 29.4.1 e Buildx 0.33.0: sullo stesso record il riferimento
completo fallisce con `no_record_found`, l'ID breve restituisce i campi
previsti. Sul
[runner della candidata](https://github.com/antmm2605/IUSENTRA/actions/runs/48248447947/job/148112621532)
la regressione contro la baseline 39 fallisce per una sola asserzione;
con la correzione, i tre moduli di manutenzione totalizzano 163 test passati
in 21,41 secondi, inclusi i casi della registrazione specifica del pilot e un
builder Docker/Buildx reale, isolato e temporaneo.
Quel risultato riguarda questi controlli: non attesta un deploy sul server.

Il pilot storico viene registrato in modo specifico, con prove ottenute
dalla
[seconda diagnosi in sola lettura](https://github.com/antmm2605/IUSENTRA/actions/runs/48245998643/job/148104504923).
Sono riconosciuti esclusivamente il progetto `iusentra-offline-pilot`,
i due container `iusentra-offline-pilot` e `iusentra-offline-pilot-worker`,
i ruoli `web` e `worker`, e le rispettive impronte Compose registrate
nell'helper. Devono coincidere anche il tag
`iusentra-app:offline-pilot-integrated-20261116-r6`,
l'ID immutabile
`sha256:c04880779022c733c1f098d7d58ab76e13ad7545c46b72e7fbf6993fa846d70f`
e i metadati OCI titolo IUSENTRA, versione 2.489.31 e revisione
`3568b13b1c22ca5329a67e1433aee1ac03bcceb3`.
Il commit e il Dockerfile di quella revisione sono presenti nel repository.
Il campo OCI source è assente e la configurazione Compose non è risultata
una fonte versionata verificabile: la registrazione non afferma il contrario.
Un terzo servizio, lo stesso tag con un altro ID, un metadato assente o una
qualunque discordanza lasciano il container non attribuito e bloccano la
pulizia. Il controllo legge soltanto i metadati selezionati dell'immagine;
non contatta GitHub dal server e non ferma né modifica il pilot.

Il valore Size di Buildx può essere una stima SI già arrotondata:
`bytes_estimated` e `reclaimable_bytes_estimated` lo dichiarano.
Non confondere tali somme con lo spazio effettivamente liberato, che va
riscontrato confrontando i byte liberi prima e dopo.

L'helper identifica il daemon Unix locale e fissa esplicitamente contesto e
builder negli inventari. Esamina lo stack e i metadati disponibili della
build, rifiutando indicatori di progetti estranei, build attive o runtime
discordanti. Sotto il lock del deploy rimuove soltanto la cache di build
inutilizzata del daemon verificato. Non richiede una provenienza storica
per ogni record per riconoscere il perimetro del server IUSENTRA, ma non
scambia una semplice lista di ID per una prova di tale perimetro.

La ricevuta registra inventari, byte della cache, spazio libero, decisioni,
errori e confronto del runtime prima e dopo. Il prune non rimuove immagini,
container, volumi, backup o dati applicativi. I record condivisi con immagini
possono liberare meno spazio del loro totale nominale; la futura build può
richiedere di rigenerare la cache eliminata.

La verifica di capacità del backup resta invariata. Se la cache recuperata
non basta, il backup continua a fermare il rilascio prima della sostituzione
dei servizi: non si riducono margini, non si saltano le copie preventive e
non si cancellano backup per ottenere spazio senza una verifica pertinente.

### Ricevuta dopo il deploy

Dalla 2.490.35 il workflow richiama `post_deploy_cleanup.py` dopo i controlli
di salute della release. Il comando richiede lo SHA atteso e un percorso
per il rapporto JSON; prima di rimuovere risorse confronta nuovamente il
commit remoto e i servizi applicativi con la release distribuita.

La ricevuta registra gli inventari tecnici prima e dopo, le immagini
protette, l'esito della pulizia attribuita, i manifest dei backup strutturati,
lo spazio disponibile e i socket di prodotto effettivamente verificabili.
Le copie dei database operativi e gli archivi dei tenant non vengono letti
o modificati dalla manutenzione. La retention dei backup rimane quella del
backup preventivo verificato, senza cancellazioni aggiuntive per supposizione.

Il solo inventario finale non autorizza un prune aggiuntivo: la cache è
governata dal controllo del daemon descritto sopra. Eventuali residui
reclaimable rimangono espliciti e impediscono di dichiarare completa la
pulizia. Un socket attivo, un collegamento simbolico o un percorso non
riconosciuto non viene rimosso. Un errore produce una ricevuta con esito non
positivo.

GitHub conserva `post-deploy-cleanup-<SHA>-<run>-<tentativo>` per 14 giorni,
con i rapporti JSON della cache prima/dopo il rilascio, il rapporto complessivo
e il log della pulizia delle immagini. Ogni tentativo
usa un percorso remoto distinto, evitando ricevute vecchie nei rerun.
Per attestare la manutenzione leggere
le rimozioni e le risorse conservate del rapporto, oltre all'esito del job.


### Immagine verificata dopo il backup preventivo

Per trasferire una build gia collaudata senza sommare il picco dell'immagine
al picco del backup, impostare `IUSENTRA_PREBUILT_IMAGE_URL` e
`IUSENTRA_PREBUILT_IMAGE_SHA256` nell'ambiente di deploy. L'URL deve indicare
l'archivio della release esatta su un'origine autorizzata (per questo studio,
il PC attraverso Tailscale). Il workflow conserva l'ordine CI, backup,
installazione del modello, deploy. Solo in quest'ultimo passo il driver scarica
il tar, ne verifica lo SHA prima di `docker load` e verifica il tag e la label
`org.opencontainers.image.revision` contro il commit corrente. Il tar e limitato
a 2 GiB; i budget di staging e Docker si sommano quando usano lo stesso disco.
Gli errori bloccano il deploy senza passare a una build alternativa. Nessun
container viene avviato dal caricatore e l'archivio temporaneo viene rimosso.
Senza URL resta il percorso di build con i suoi controlli di spazio originali.
Non precaricare l'immagine prima del backup quando il budget non lo permette.
