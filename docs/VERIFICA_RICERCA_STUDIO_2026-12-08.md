# Verifica Ricerca Studio — 8 dicembre 2026

## Perimetro e stato della candidata

Base della correzione iniziale: `main`, commit
`e553eac7504ac6ec86c2c8f66e9b30bcbbc1d1b8`, versione **2.490.33**.
Correzione iniziale pubblicata: commit
`753bd0cc5e4a27b9ba64f3f465498fcd2be64426`, versione **2.490.34**.
Base del seguito corrente: `main`, commit
`f3600ede360ddf8a3ff5d7aa19fe3fced65f39c4`, versione **2.490.36**,
pubblicata sopra `299abe14d4d000c6afd6dfd6afe8e19c7d7fd92c` (**2.490.35**).
Versione candidata attuale: **2.490.37**.

La richiesta riguarda il limite applicato prima dei permessi nella ricerca
SQLite, i filtri aggiuntivi di Lex e le regressioni su FTS, LIKE, paginazione
e visibilità. Sono stati usati soltanto dati sintetici in directory temporanee.
Nessun archivio reale è stato consultato, modificato o reindicizzato durante
lo sviluppo. La patch non introduce migrazioni né modifica le regole RBAC.

La CI completa della 2.490.36 è passata; il deploy si è fermato durante
l'inventario Docker, prima del backup, senza tentare la pulizia della cache.
La candidata 2.490.37 è dedicata alla correzione di questo controllo; CI e
distribuzione del nuovo SHA restano da verificare, come descritto in fondo
al verbale. **Non verificato su macchina reale**: questa sessione
non dispone della copia Docker dell'utente
su `127.0.0.1:8080`. Le prove sotto non costituiscono accettazione visiva su
quella macchina. Il workflow esistente distribuisce solo dopo i gate dello
stesso commit; il suo esito va verificato separatamente.

## Causa riprodotta

`GlobalSearchRepository.search()` richiedeva a FTS o LIKE al massimo
`limit * 3` righe, quindi applicava `can_view_result()`. Con limite 100,
300 righe private di altri utenti precedenti all'unica voce consultabile
produceva **zero risultati** in entrambi i motori. Aumentare il tetto avrebbe
soltanto spostato il problema.

Lex aveva un secondo limite: chiedeva 100 risultati al servizio e soltanto
dopo escludeva clienti non condivisi, soggetti assenti, fascicoli non
consultabili, documenti eliminati o incoerenti e URL non locali. Anche una
correzione dei soli permessi dell'indice avrebbe lasciato questo difetto.

## Correzione e catena dei controlli

1. FTS/LIKE filtrano sempre studio, tipi richiesti e fascicolo in SQL, e
   ordinano ID e rango con spareggio stabile sull'ID.
2. Un solo cursore legge i candidati. Le righe complete vengono caricate in
   blocchi di `min(100, limit * 3)` e con un ulteriore predicato sullo studio.
   Non vengono ripetute query con OFFSET crescente né caricati tutti i corpi.
3. `can_view_result()` esegue il controllo dei privati; segue l'eventuale
   `result_filter` del consumatore. Le righe negate non consumano la quota.
4. Si raccolgono fino a `limit * 3` candidati ammessi per il ranking esistente;
   score e anteprime vengono calcolati solo per questi. Il risultato finale
   rimane limitato a 100. Se FTS non fornisce candidati ammessi, si prova LIKE.
5. Lex passa i propri controlli correnti mediante `result_filter` e conserva
   il collegamento canonico dei documenti. Card e suggerimenti derivano dalla
   stessa lista autorizzata, suddivisa nelle pagine esistenti da 8 elementi.

Le cache di Lex vivono solo nella richiesta: un gestore per dominio e fino a
128 esiti per fascicoli e soggetti. Non si conservano oggetti completi dei
fascicoli nelle cache del filtro. Il proprietario dei privati continua a
essere confrontato con la stessa normalizzazione stringa; metadati non
oggetto non permettono l'accesso. `permission_scope` mantiene la semantica
precedente, senza introdurre nuovi ruoli o autorizzazioni.

La revisione indipendente ha individuato e corretto anche un possibile
peggioramento della prima implementazione: ridurre il blocco alla quota
residua avrebbe prodotto query singole quando mancava l'ultimo candidato.
Il blocco rimane costante, con interruzione del ciclo interno alla quota.

## Regressioni

`tests/test_global_search.py` contiene 17 nuovi casi parametrizzati e 26
test complessivi, inclusi quelli precedenti. Il file è già registrato nella
suite shardabile `coverage-critical`.

| Area | Riscontro |
| --- | --- |
| FTS e LIKE | 300 privati altrui non nascondono pubblico e privato proprio successivi |
| Isolamento | Studio, tipo e fascicolo restano filtrati oltre le righe negate |
| Visibilità | Utente assente, proprietario numerico/stringa, JSON malformato/non oggetto |
| Fallback | FTS con soli risultati negati non blocca un risultato LIKE consultabile |
| Dominio | Il filtro aggiuntivo precede il limite, score e anteprime |
| Carico | Finestre limitate; 299 ammessi e 1.000 privati non generano query singole |
| Ranking | ID, ordine e punteggi equivalenti alla baseline sui risultati tutti visibili |
| Lex | 305 righe escluse e 17 consultabili producono pagine 8 + 8 + 1 |
| Pagine | Nessun duplicato, ripetizione stabile, pagina fuori intervallo esplicita |
| Suggerimenti | Stesso insieme autorizzato delle card |
| Sola lettura | Byte del database invariati dopo ricerche, pagine e suggerimenti |

Prima della correzione sono stati riprodotti risultati vuoti nel caso dei
300 privati in entrambi i motori e nelle prove di Lex. I test che verificano
la nuova callback fallivano inizialmente anche perché il parametro non era
ancora presente; questa distinzione evita di attribuire tutti i fallimenti
alla sola prova dei 300 privati.

## Controlli della correzione iniziale 2.490.34

Ambiente isolato: Python 3.12.16; dipendenze di test installate rispettando
`requirements/constraints.txt`, senza modificare dipendenze del progetto.
L'auto-caricamento dei plugin pytest dell'ambiente condiviso è stato escluso
per evitare un warning incompatibile di AnyIO, estraneo a queste suite;
nessun test del progetto è stato saltato.

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -o addopts='' -q \
  tests/test_global_search.py tests/test_global_search_indexer.py \
  tests/test_global_search_api.py tests/test_global_search_stats.py \
  tests/test_global_search_consolidamento.py tests/test_lex_studio_database_source.py \
  tests/test_ricerca_unica_collaudo_2490_15.py tests/test_ricerca_unica_rami.py \
  tests/test_packaging_consistency.py tests/test_openapi_contracts_phase6.py --tb=short
```

Esito: **120 passed in 49,23 s**. Inoltre:

- Ruff e Flake8 con le selezioni della CI sui file modificati: superati.
- Hook `.githooks/pre-push`: superato, inclusi packaging, editor PDF,
  provenienza React, contratti API, mappe di sicurezza, registro e documenti
  di test App V2, requisiti delle aree e lint dei moduli governati.
- Build Vite dalla configurazione versionata: superata. Nessun asset del
  bundle cambia; viene aggiornato il manifesto di provenienza per la versione
  di `frontend/package.json`.
- Provenienza verificata: 905 sorgenti e 330 asset; sei test del verificatore
  della provenienza passati.
- Versione allineata in package Python, setup, Docker, Railway, frontend e
  OpenAPI; nessuna modifica alle dipendenze o al lockfile.

## Gate preesistente su main

Il commit base aveva il gate «Regressioni della copertura critica» in errore
nel run `47402849966`. La percentuale aggregata era salita da 90,6547027% a
90,6616270%, ma due righe precedentemente coperte erano diventate scoperte:
`lex/ricerca_unica/__init__.py:232` e `lex/ricerca_unica/altre_fonti.py:183`.
Il deploy `47402850081` era quindi fermo prima di SSH, backup e distribuzione.

Quattro casi parametrizzati aggiuntivi nei due moduli di test già registrati
verificano la prontezza dopo una ricerca completata e il limite dei modelli
dopo deduplicazione. La misura locale prima/dopo conferma entrambe le righe
coperte; 51 test dei due moduli passano. Nessuna soglia, baseline, workflow o
protezione è stata modificata. Questo riscontro non sostituisce il gate
completo del nuovo SHA su GitHub.

## Prestazioni sintetiche e limiti

Confronto sullo stesso database aperto in sola lettura, corpi da 2.048 byte,
limite 100, SQLite 3.53.1, due warmup e cinque misure alternate per variante.
Tempi mediani della sola `search()`, esclusi preparazione e apertura.

| Scenario | Motore | Prima, ms | Dopo, ms | Risultati prima → dopo |
| --- | --- | ---: | ---: | --- |
| 10.000 consultabili | FTS | 140,129 | 141,895 | 100 → 100 |
| 10.000 consultabili | LIKE | 155,096 | 157,089 | 100 → 100 |
| 20.000 consultabili | LIKE | 187,670 | 188,007 | 100 → 100 |
| 300 privati + 1 consultabile | FTS | 4,464 | 3,886 | 0 → 1 |
| 300 privati + 1 consultabile | LIKE | 4,226 | 3,977 | 0 → 1 |
| 10.000 privati + 100 consultabili | FTS | 16,790 | 272,812 | 0 → 100 |
| 10.000 privati + 100 consultabili | LIKE | 20,370 | 270,725 | 0 → 100 |
| 299 consultabili + 10.000 privati in coda | FTS | 149,920 | 357,611 | 100 → 100 |
| 299 consultabili + 10.000 privati in coda | LIKE | 149,533 | 369,804 | 100 → 100 |

Il caso FTS con 20.000 consultabili ha mostrato una differenza da approfondire:
prima misura 202,172 → 244,303 ms, sovrapposta ad altri processi; due ripetizioni
senza quei processi 162,170 → 177,876 ms e 177,808 → 196,677 ms. Isolando la
selezione SQL, il caricamento e il parsing dei candidati su dieci misure,
le mediane sono 30,008 → 30,196 ms. Si conserva il delta completo osservato,
senza dichiarare equivalenza prestazionale generale o attribuirlo con
certezza a una sola causa.

Sui 10.000 e 20.000 risultati tutti visibili vengono materializzate soltanto
300 righe complete, in tre query di caricamento, con payload identico alla
baseline. I 10.000 privati più 100 visibili richiedono 101 blocchi; la coda
di 10.000 privati dopo 299 ammessi ne richiede 103. Proseguire fino alla
finestra di ranking autorizzata può quindi richiedere più lavoro: il tempo
precedente di un risultato erroneamente vuoto non misura un comportamento
equivalente. Non è previsto un limite artificiale che riproduca il difetto.

Queste prove non misurano il database di produzione, concorrenza, latenza
della rete o tempo percepito nel browser. Graphify e la mappa nel percorso
documentato non erano disponibili: i collegamenti sono stati ricostruiti
dai sorgenti, senza affermare una copertura estratta dal grafo.

## Distribuzione e ripristino

Usare il percorso esistente: push del commit revisionato su `main`, gate
richiesti sullo stesso SHA, quindi workflow `deploy-hetzner.yml` con preflight,
backup, controllo `EXPECTED_SHA`, salute dei container e `/api/pronto`.
Non richiamare reindicizzazioni o correzioni dei dati per questa patch.
In caso di errore, fermarsi al gate che lo segnala; il ripristino del codice
segue la procedura del profilo `deploy/hetzner`, senza ripristinare database
per una modifica che non ne cambia schema o contenuti.

## Seguito della pubblicazione: 2.490.35

La 2.490.34 è stata pubblicata su `main` nel commit
`753bd0cc5e4a27b9ba64f3f465498fcd2be64426`, con albero identico a quello
verificato localmente. Il connettore GitHub era già autorizzato: la codifica
Base64 prevista dall'API ha consentito il trasferimento integrale dei file
per i quali il percorso UTF-8 non aveva completato l'operazione.

Un run indipendente di Dependabot ha rilevato vincoli che impedivano
l'aggiornamento automatico delle dipendenze. Non era un test della ricerca
né uno dei 132 controlli richiesti. Sono stati corretti gli override di
glob, hono, minimatch, ws e cross-spawn e i duplicati nel package frontend;
il lockfile è stato rigenerato senza aggiornamenti generali. L'audit completo
passa da 12 avvisi (3 elevati, 8 moderati, 1 basso) a zero. I 16 test di
sicurezza delle dipendenze e il typecheck passano.

La richiesta successiva comprende la manutenzione del server dopo il deploy.
La 2.490.35 aggiunge `post_deploy_cleanup.py` e una ricevuta Actions per lo
stesso SHA, con verifica preventiva del commit e dei servizi, inventari
prima/dopo e distinzione fra rimozioni riuscite e risorse conservate. Le
protezioni delle immagini in uso e di ripristino rimangono nel comando
esistente. I backup dei tenant non vengono modificati dalla manutenzione;
la rotazione resta nel backup preventivo verificato. Cache non attribuite
e socket non dimostrati orfani restano conservati e dichiarati.

I collegamenti fra workflow, script di pulizia, backup e servizi sono stati
ricostruiti dai sorgenti (**INFERRED**); Graphify non è disponibile in questa
sessione. La suite aggiuntiva è registrata nel core (fase 10) e nella
copertura critica. La CI completa, la verifica della release realmente in
esecuzione e la ricevuta della manutenzione costituiscono controlli distinti;
nessuno degli esiti remoti è sostituito dalle prove locali.

La verifica integrata della 2.490.35 comprende **98 test Python superati in
31,09 secondi**, su manutenzione, protezione del rollback, retention,
backup strutturati, sincronizzazione del deploy, packaging e contratti API.
Include 40 nuovi casi di manutenzione e verifica il codice d'uscita dello
step immagini completo anche attraverso `tee`, mediante SSH e Docker finti.
Sono superati anche i 16 test di sicurezza delle dipendenze, i sei test
della provenienza, il typecheck e la build Vite. I 905 sorgenti e 330 asset
risultano concordanti: nessun asset pubblicato cambia, soltanto il manifesto
dei tre input aggiornati. I test usano dati sintetici e non attestano una
prova sulla macchina Windows/Docker reale dell'utente.

## CI accettata e ostacolo al deploy della 2.490.35

Il commit `299abe14d4d000c6afd6dfd6afe8e19c7d7fd92c` ha superato tutti
i **132 controlli richiesti e il gate finale**: [run CI](https://github.com/antmm2605/IUSENTRA/actions/runs/48180978472)
e [Required Gates](https://github.com/antmm2605/IUSENTRA/actions/runs/48180978570).
La copertura critica è
stata accettata al **90,67144%**, rispetto al **90,65239%** della baseline,
con **zero righe precedentemente coperte perse**. Non sono state modificate
soglie o regole per ottenere l'accettazione. Il gate ha rimisurato la
baseline, confermando i suoi 78.398 statement coperti su 86.482; la candidata
ne copre 78.458 su 86.530. Il
[confronto della copertura](https://github.com/antmm2605/IUSENTRA/actions/runs/48180978472/job/147904776258)
riporta `status: accepted`, `blocking: false` e nessuna riga coperta persa.
SHA-256 dell'archivio della ricevuta:
`2b2f087420d786e15b862755b14b36b76a542a35512180f88b3a0e44f1b57ac1`.

Il [successivo tentativo di deploy](https://github.com/antmm2605/IUSENTRA/actions/runs/48180978639/job/147883774693)
si è fermato **prima della build**:
il controllo preventivo del backup ha rilevato **20,455 GB liberi** contro
**31,675 GB richiesti**. Questo esito non attesta una distribuzione della
2.490.35 né l'esecuzione della manutenzione successiva al deploy. La verifica
effettiva della release in esecuzione rimane aperta. Il controllo immagini
sempre eseguito ha conservato tre immagini e non ne ha rimosse; lo step
della ricevuta di manutenzione dopo il deploy è stato saltato.

## 9 dicembre 2026 — Recupero dello spazio: 2.490.36

La 2.490.36 predispone il recupero della sola cache di build Docker
inutilizzata, prima del backup e dopo il deploy, subordinato all'identificazione
del daemon IUSENTRA. Mantiene il requisito di spazio libero del backup,
senza usare archivi, volumi o immagini come fonte di spazio da eliminare.
Le operazioni e i relativi esiti devono risultare in una ricevuta.

La versione è allineata nelle fonti di packaging e nel contratto OpenAPI
generato. Le dipendenze restano quelle della 2.490.35, con audit completo
già a zero; questo seguito non introduce ulteriori aggiornamenti.

Verifiche locali della versione e del bundle: **20 test packaging/OpenAPI
superati in 27,43 secondi**, generatore dei contratti in modalità `--check`
concordante e build Vite completata in 3,29 secondi. Il controllo della
provenienza conferma **905 sorgenti e 330 asset**: tutti gli asset restano
identici, cambia soltanto l'impronta di `frontend/package.json` nel manifesto.
Resta l'avviso Vite preesistente sull'import statico e dinamico di
`RiscontriProcessuali.tsx`; la build si conclude correttamente.

La verifica integrata locale della 2.490.36 comprende **132 test superati in
30,53 secondi**, su cache, manutenzione, retention, rollback, backup
strutturati, sincronizzazione del deploy, packaging e API. Il numero dei casi
locali è distinto dai 132 check richiesti su GitHub. Include 27 nuovi casi
dell'helper cache e sette casi aggiuntivi di integrazione/contesto nella suite
post-deploy. Ruff e pre-push erano superati; al momento di queste prove non
era disponibile una verifica Docker reale locale. Queste prove non
attestavano il funzionamento del formatter sul daemon di produzione.

## CI accettata e arresto prima del backup della 2.490.36

Il commit `f3600ede360ddf8a3ff5d7aa19fe3fced65f39c4` ha superato i
**132 controlli richiesti e il gate finale**: [CI](https://github.com/antmm2605/IUSENTRA/actions/runs/48192067720)
e [Required Gates](https://github.com/antmm2605/IUSENTRA/actions/runs/48192067810).
Sono riusciti anche [Frontend React CI](https://github.com/antmm2605/IUSENTRA/actions/runs/48192067772),
[CI Quality Overlay](https://github.com/antmm2605/IUSENTRA/actions/runs/48192067716),
[Security Supply Chain](https://github.com/antmm2605/IUSENTRA/actions/runs/48192067727)
e [CodeQL](https://github.com/antmm2605/IUSENTRA/actions/runs/48192067876):
sei workflow di qualità complessivamente conclusi con successo.

Il gate della copertura critica riporta `status: accepted`, `blocking: false`
e **zero righe precedentemente coperte perse**. La candidata misura
**90,67144%** (78.458 statement coperti su 86.530), uguale alla 2.490.35;
la baseline rimisurata resta **90,65239%** (78.398 su 86.482). Soglie e regole
restano invariate. SHA-256 dell'archivio del confronto:
`aa4d72109dd05c6c4e51675c662a2e92cedf6854094a77cb5b551dd37ae388ac`.

Il [deploy](https://github.com/antmm2605/IUSENTRA/actions/runs/48192067819/job/147922202511)
è fallito nello step «Verifica e pulisci cache build prima del backup»:
il formato usato per `docker inspect` non era compatibile con il formatter
della CLI. Backup, build, distribuzione e manutenzione successiva sono stati
saltati. La ricevuta del preflight registra `cleanup_attempted: false`,
`cleanup_complete: false`, `decision: cleanup_blocked` e
`command_failed:docker:exit_1`. Non è stata tentata la pulizia della cache.
Il controllo immagini sempre eseguito riporta **0 immagini rimosse e 3
conservate**. Questo tentativo non costituisce un rilascio della 2.490.36.

La ricevuta è nell'artefatto Actions `16232744263`, archivio SHA-256
`fda8d59d596caf9807a093cfe66a4db4aa4a438e61f92f6c0599e508421bab45`.
Le prove automatiche avevano verificato la logica della manutenzione senza
intercettare questa incompatibilità del comando Docker; il seguito aggiunge
una prova sul formatter reale con dati sintetici.

## 9 dicembre 2026 — Formatter Docker: candidata 2.490.37

La candidata corregge l'inventario dei container usato dal controllo della
cache: `.ID` mantiene `docker inspect` sul percorso tipizzato; il confronto
JSON esatto dell'entrypoint elimina il `join` incompatibile con la risposta
del percorso generico. La prova copre anche salute assente, etichette nulle,
entrypoint vuoto o nullo e caratteri da proteggere nella codifica.

La revisione ha individuato e corretto anche la funzione `json` usata nel
template della cronologia Buildx: non è disponibile nel motore standard
`text/template`. Il nuovo formato usa soltanto `printf` incorporato e
codifica esadecimale dei quattro campi ammessi; la decodifica UTF-8 è
controllata prima della pulizia. Gli altri dati del record non entrano
nell'inventario.

La suite `tests/test_hetzner_cleanup_build_cache.py` passa con **41 casi e
zero skip**, usando **Docker CLI 28.5.2** e **Go 1.23.12** reali, con
`GITHUB_ACTIONS=true`. Il test
`test_real_docker_cli_formats_synthetic_container_metadata` esegue quattro
varianti contro una API HTTP locale sintetica; il test
`test_real_go_standard_template_formats_only_allowed_history_fields` esegue
il motore standard Go. I due formati precedenti sono stati riprodotti in
errore, rispettivamente per il tipo dell'entrypoint e per `function json not
defined`; quelli corretti passano. Sei casi di cronologia malformata
confermano il blocco prima della pulizia. Ruff è superato.

La verifica integrata dei sei moduli di manutenzione comprende **126 test
superati in 10,63 secondi**, inclusa questa suite; la compilazione del
programma Go del controllo richiede 4,29 secondi. I contratti CI superano
**21 test in 6,86 secondi**, con **146 statement coperti al 100%** nel loro
perimetro. Questo valore riguarda i contratti CI; la copertura critica
aggregata del progetto è riportata separatamente nelle sezioni dei run.
Lo step CI «Formatter Docker e Buildx per deploy», dopo le dipendenze di
sviluppo, controlla `docker --version` e `go version` ed esegue il modulo
di test con limite di due minuti. In CI l'assenza degli strumenti è un
errore, senza saltare la prova.

Queste prove usano eseguibili reali con metadati sintetici: non sono un
collaudo del daemon di produzione. La pulizia resta subordinata all'identità
verificata del daemon e dei servizi; un errore dell'inventario continua a
bloccare le rimozioni. Non cambiano il requisito di spazio del backup, la
protezione degli archivi e dei volumi o le dipendenze applicative.

Versione e OpenAPI sono allineati: **20 test packaging/OpenAPI superati in
27,38 secondi** e controllo del generatore in modalità `--check` riuscito.
La build Vite si conclude in 3,22 secondi e la provenienza conferma **905
sorgenti e 330 asset**. Gli asset restano identici; cambia soltanto l'impronta
di `frontend/package.json` nel manifesto. È ancora presente l'avviso Vite
preesistente sull'import statico e dinamico di `RiscontriProcessuali.tsx`.

Inventario e piano test sono stati rigenerati dal proprietario, senza
variazioni, e il controllo `--check` è superato: i nuovi casi appartengono
alla suite già registrata. Restano necessari CI sul nuovo SHA, backup e
deploy riusciti, verifica reale della release sul server e ricevuta della
manutenzione finale; nessun esito della 2.490.36 sostituisce questi controlli.
