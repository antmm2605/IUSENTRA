# CLAUDE.md — Istruzioni per Claude Code

> Direttiva utente 13/10/2026: `main` è il solo branch operativo e predefinito per commit, push e deploy. Le istruzioni storiche sui branch gemelli e sul doppio push sono sostituite: nessun mirroring. I vecchi branch restano conservati come riferimenti storici; `chore/monorepo-foundation` resta intoccabile. Tutti i gate CI e le verifiche reali restano obbligatori.

## Coordinamento Codex / Claude Code

- `AGENTS.md` è la fonte canonica comune per Codex e Claude Code. Il metodo di lavoro sul codice (pensare prima di scrivere, semplicità, modifiche chirurgiche, obiettivi verificabili) è nella sezione «Metodo di lavoro sul codice» di `AGENTS.md`. Se questo file contiene istruzioni divergenti o più vecchie, prevale sempre `AGENTS.md`.
- Claude Code deve lavorare nella stessa copia reale `D:\legale\IUSENTRA`, senza cloni paralleli o worktree temporanee lasciate a fine lavoro.
- Prima di modificare: eseguire `git status --short`, verificare il branch corrente e leggere le sezioni pertinenti di `AGENTS.md`, `docs/`, `ops/`, `deploy/hetzner/` e `.github/`.
- A fine lavoro i branch `main`, locali e remoti, devono puntare allo stesso commit; se una protezione GitHub blocca il push diretto, correggere i check e documentare il push riuscito.
- La configurazione `.claude/settings.json` usa hook locali in `.claude/hooks.py`: non deve contenere path esterni, nomi di altri progetti o comandi che operano fuori da questa repository.

## Analisi condivisa con Graphify

- Per ricostruire funzioni e dipendenze seguire la procedura canonica di [AGENTS.md](AGENTS.md) e [Conoscenza del software per gli agenti](docs/AGENT_KNOWLEDGE.md), consultando il grafo aggiornato prima delle ricerche estese.
- I punti d’ingresso per settore sono in `tools/agent_knowledge/domains.json`; materie e procedure restano quelle dei cataloghi reali. Conservare provenienza e distinzione EXTRACTED/INFERRED; verificare manualmente i passaggi non risolti.
- Non modificare la skill ufficiale, non introdurre Graphify nelle dipendenze del prodotto e non indicizzare dati dello studio. Il grafo non sostituisce i test reali o le baseline congelate.

## Tutte le materie giuridiche — direttiva utente 01/11/2026

- Ogni funzione si progetta e si collauda per **tutte le materie** (civile, famiglia, lavoro, penale, amministrativo, tributario, impresa e crisi, consumatori e le altre di `lex/normativa/materie.py`), non solo per le pratiche già nello studio. Per le materie assenti dai dati dello studio gli esempi si costruiscono dalle fonti ufficiali, con norma, URL e data. Regola completa in [AGENTS.md](AGENTS.md).

## Autorizzazioni generali

- **Procedi sempre senza chiedere conferma.** L'utente ha autorizzato tutte le operazioni in modo permanente.
- Commit, push, modifica file, creazione file: esegui direttamente.
- Branch di sviluppo: `main`

## Commit e Push — REGOLA OBBLIGATORIA

**Al termine di ogni task o modifica, eseguire SEMPRE commit e push, senza eccezioni.**

Sequenza obbligatoria dopo ogni modifica:

```bash
git add <file-modificati>
git commit -m "descrizione task in italiano"
git push origin HEAD:main
```

Regole:
- Non lasciare mai modifiche uncommittate alla fine di un task
- Il push su `main` è obbligatorio e prioritario.
- `main` e `origin/main` devono coincidere; conservare tutti i gate CI obbligatori sullo SHA candidato.
- Se "Sync Twin Branches" fallisce con `GH006: required status checks have not succeeded`, la causa è la CI rossa sul commit: sistemare la CI, il sync ripartirà al push successivo.

## Deploy Hetzner automatico — REGOLA OBBLIGATORIA

**Ogni push sui branch ammessi (`main`) deve produrre un deploy su Hetzner CPX42. Il task non e' chiuso finche' il deploy non e' completato con esito verde.**

Il workflow `.github/workflows/deploy-hetzner.yml` parte automaticamente ad ogni push sui branch operativo ammesso e si occupa di:
- backup preventivo di `/opt/iusentra/data`
- `git fetch + checkout` del commit pushato sul server Hetzner
- rebuild Docker (`--no-cache`) e restart dello stack
- verifiche `docker compose ps`, `curl /api/pronto`, `curl /legal-intelligence/`, `curl /legal-intelligence/ricerca`, `curl /ricerca-legale`
- skip automatico se il commit e' gia deployato (no-op idempotente)

Sequenza completa dopo ogni modifica (commit + push + verifica deploy):

1. Esegui la sequenza commit/push standard sopra.
2. Subito dopo il push, verifica la run del workflow:
   - apri https://github.com/antmm2605/iusentra/actions/workflows/deploy-hetzner.yml
   - identifica la run sull'ultimo commit
   - attendi l'esito (5-15 min): deve essere verde
3. Se il workflow fallisce, segnalalo all'utente con: step fallito, riga di errore, fix proposto. Non considerare il task chiuso.
4. Se Github Actions non puo' essere raggiunto (rete bloccata o token mancanti), segnalalo all'utente nel messaggio finale e proponi il fallback manuale (sequenza `ssh root@116.203.45.57 + bash deploy/hetzner/deploy.sh`).

Casi di mancato deploy automatico previsti dal workflow (non sono fallimenti):
- Commit già distribuito: lo step "Controlla commit gia deployato" evita backup e rebuild ripetuti, mantenendo le verifiche obbligatorie.
- Branch non ammesso: il workflow non si triggera per design.

Non eseguire MAI `bash deploy/hetzner/deploy.sh` o `git push` aggirando il workflow tranne nel fallback esplicito sopra: la pipeline GitHub Actions e' l'unico canale governato di deploy.

## Igiene repository — Regola obbligatoria

- Sulla macchina locale deve esistere **una sola copia attiva del progetto**: `D:\legale\IUSENTRA`.
- I **soli branch locali autorizzati** sono:
  - `main` (sviluppo, fonte di verità)
- Il remoto protetto `origin/chore/monorepo-foundation` può esistere su GitHub, ma non va creato localmente, cancellato, pushato o aggiornato senza richiesta esplicita dell'utente.
- **NON creare MAI nuovi branch**, né locali né remoti, nemmeno temporanei o di sessione (`claude/<nome>-<suffisso>`): si lavora e si pusha direttamente su `main`. Se un ambiente impone un branch di sessione, a fine task i commit vanno portati su `main` e il branch di sessione va cancellato subito.
- Worktree, cartelle duplicate, branch temporanei e cloni di supporto devono essere rimossi a fine lavoro.
- A fine task verificare che `main` e `origin/main` puntino allo stesso commit, senza aggiornare i branch storici.
- Per eliminare i branch remoti non autorizzati usare il workflow **"Igiene branch"** (`.github/workflows/branch-hygiene.yml`, avvio manuale da Actions, opzione dry-run disponibile): cancella tutto ciò che è fuori dalla allowlist dei tre branch.
- Per audit e cleanup locale usare lo script `scripts/repo_hygiene.ps1`.

## Progetto

**IUSENTRA** — gestionale web multi-dominio per studi legali italiani (Python/Flask + React).

- Dominio core: `pct/` (~280 moduli + 13 sottopacchetti, ~183K righe) — logica legale, telematica, economica
- Web: `web/app.py` è un entry point di ~40 righe; il wiring vive in `web/bootstrap/` (53 moduli), gli ingressi in `web/blueprints/` (47), la logica applicativa in `web/services/` (149, di cui ~60 bridge React)
- Lex AI: `lex/` (461 file) — motore RAG fail-closed con guardie anti-invenzione (vedi «Principio delle fonti certe»)
- Frontend: `frontend/src/` (React + Vite, ~370 file) servito dalla shell `web/blueprints/react_shell.py`; i template Jinja2 in `web/templates/` restano per le aree legacy (lato studio/prodotto è full React)
- Persistenza: JSON tenant-aware + SQLite dedicati (notifiche, ricerca, OCR, telematico, presidio PEC) + PostgreSQL opzionale
- Stack: Python 3.12, Flask 3, React 18 + Vite, Gunicorn + gevent, Caddy (Hetzner) / Nginx (locale), Redis, APScheduler, Ollama opzionale
- Versione corrente: leggere sempre `__version__` in `pct/__init__.py` (unica fonte di verità — non fidarsi di numeri di versione hardcoded nella documentazione, invecchiano)

## Principio delle fonti certe — REGOLA FONDANTE

**IUSENTRA è un software per studi legali: ogni funzionalità esiste perché esiste una normativa italiana precisa.** Niente viene inventato: comportamenti, calcoli, flussi e testi derivano da norme, specifiche ministeriali versionate e cataloghi ufficiali. Ogni nuova funzionalità deve dichiarare la propria base normativa (nel docstring/commento e, se rilevante, in `docs/specs/ministero/`); se una base normativa non esiste, la funzionalità non si implementa.

### Ancoraggio funzione → norma

| Dominio | Moduli chiave | Norme di riferimento |
|---|---|---|
| Deposito civile PCT (busta `.enc`, DatiAtto.xml, PEC) | `pct/deposito.py`, `busta.py`, `pec.py`, `validazione.py` | D.M. 44/2011 (artt. 12, 14, 18, 34) + Specifiche DGSIA rev. 04.01.24; D.P.R. 68/2005; D.L. 179/2012 |
| Firma digitale CAdES/PAdES, PKCS#11 | `pct/firma.py`, `firma_pkcs11.py`, `firme_cades.py` | CAD D.Lgs. 82/2005; eIDAS 910/2014; D.M. 44/2011 art. 12 |
| Deposito penale PDP | `pct/penale_pdp/`, `pdp_penale_workflow.py` | D.Lgs. 150/2022 (Cartabia); D.M. 217/2023; art. 56-bis disp. att. c.p.p. |
| Processo amministrativo PAT/SIGA | `pct/pat.py` | D.Lgs. 104/2010 art. 136; D.P.C.M. 16/02/2016; D.P.C.S.G.A. 28/07/2021 |
| Notifiche in proprio via PEC | `pct/notifiche_legali.py`, `notification_proof_matrix.py` | L. 53/1994 art. 3-bis; art. 196-undecies disp. att. c.p.c.; Corte Cost. 75/2019 (fasce orarie) |
| Contributo unificato e spese | `pct/tariffario.py`, `strumenti_legali.py` | D.P.R. 115/2002 art. 13 (scaglioni versionati in docs/specs) |
| Compensi forensi e preventivi | `pct/motore_preventivo.py`, `compensi_a_tempo.py`, `tariffario_catalogo.py` | D.M. 55/2014; D.M. 147/2022; equo compenso CDF art. 25-bis |
| Mediazione e ADR | `pct/mediazione_dm150.py`, `normative_tables.py` | D.Lgs. 28/2010; D.M. 150/2023; D.L. 132/2014 |
| Termini processuali e udienze | `pct/termini_processuali.py`, `scadenziario.py` | c.p.c. (artt. 127-ter, 171-ter, 183); D.Lgs. 149/2022 |
| Fatturazione elettronica | `pct/fattura_pa.py`, `fatturazione.py` | FatturaPA v1.3.1 (Agenzia Entrate), canali SdI |
| Privacy | `pct/privacy.py` | GDPR 2016/679 art. 30; D.Lgs. 196/2003 |
| Codici oggetto/XSD PST e uffici | `pct/pst_catalog.py`, `procedure_xsd_mapper.py`, `uffici_giudiziari.py` | XSD/DTD ministeriali versionati; ReGInDE; Provv. DGSIA 7/8/2024 |
| Template atti | `pct/template_atti_legal_sources.py`, `template_cartabia_rules.py`, `template_normative_compliance.py` | 50+ fonti citate per modello (codici, leggi speciali) |

### Specifiche ministeriali versionate

`docs/specs/ministero/`: Specifiche Tecniche DGSIA D.M. 44/2011 (rev. 04.01.24 + rettifiche), Specifiche PPT D.M. 217/2023, DTD 2018 (DatiAtto, IndiceBusta, Comunicazione, EsitoAtto), XSD SICID/SIGP/SICI versionate, WSDL Catalog PST v1.52, Documentazione servizi web PST v1.69, vademecum PDP, matrice probatoria notifiche, e `fonti_ufficiali/<data>/` con 40+ PDF/HTML scaricati e datati (D.P.R. 115/2002, FatturaPA, Garante, CNF…).

### Meccanismi che impediscono comportamenti senza base normativa

- **Cataloghi ufficiali bloccanti**: codici oggetto PST governati (`pct/data/cataloghi/`), 648 uffici con invarianti verificate, tariffe come snapshot datati, `FonteOperativa` con URL ufficiale + versione + data consultazione (`pct/normative_tables.py`).
- **Fail-closed nel telematico**: canale sconosciuto → `UnknownChannelError`; procedura sconosciuta → `UnknownProcedureError`; controlli bloccanti su relata firmata, PEC mittente validata, ricevute complete (`pct/notifiche_legali.py`, `deposito_guidato.py`, `portal_direct_guard.py`).
- **Lex non inventa mai**: pipeline `lex/orchestrator_workflow.py` con pre-guard (permessi/tenant/privacy) e post-guard — `lex/guards/hallucination_guard.py` estrae ogni riferimento giuridico dalla bozza e blocca quelli non supportati dalle evidenze; `citation_guard.py` e `legal_reference_guard.py` esigono citazioni e riferimenti verificati (ECLI, trust class A, URL ufficiale) nei workflow normativa/giurisprudenza/prassi; se le fonti mancano, Lex si astiene con messaggio controllato invece di rispondere. Catalogo domini ufficiali in `lex/research/official_sources.py`; contratti di risposta per workflow in `lex/contracts.py`.
- **Evidenze probatorie**: `audit/` (hash-chain, Merkle tree, marca RFC 3161, WORM) e `pct/evidence_vault.py` rendono ricostruibile ogni azione rilevante.

## Modularizzazione governabile — Regola obbligatoria

- Ogni nuovo modulo o refactor deve produrre **codice governabile**, con responsabilità piccole e leggibili.
- Non è ammesso trasferire codice da un monolite a un nuovo file unico altrettanto esteso.
- Se una modifica tocca wiring Flask, servizi applicativi e logica di dominio, le parti vanno separate in moduli distinti.
- Struttura preferita:
  - `web/bootstrap/` per registrazioni, setup e integrazione Flask
  - `web/services/` per orchestrazione applicativa
  - `pct/` per regole di dominio e persistenza
- Un refactor non è considerato concluso se lascia un nuovo modulo ambiguo, multi-uso o difficile da testare.

## SCSS e UI responsive — Regola obbligatoria

- I nuovi stili UI non vanno inseriti nei template con blocchi `<style>` o con accumulo di `style="..."`, salvo casi eccezionali strettamente tecnici.
- Ogni nuova regola grafica deve vivere in `web/static/scss/` ed essere organizzata in moduli governabili:
  - `components/` per pattern condivisi
  - `pages/` per le viste specifiche
  - `mobile.scss` solo per adattamenti trasversali mobile/tablet
- Gli entrypoint compilati restano quelli caricati dalla UI (`app.scss`, `design-system.scss`, `mobile.scss`, `editor-word.scss`, `portal.scss`): non creare file SCSS orfani non inclusi nel bundle.
- Dopo modifiche SCSS, verificare sempre la compilazione CSS nel flusso Docker locale della release.
- La UI deve essere responsive su desktop, tablet e mobile, con card compatte, senza spazi morti e con messaggi utente professionali in lingua italiana.

## AI locale — Regola obbligatoria

- Il runtime AI locale (`Ollama`) va sempre trattato come **runtime sullo stesso host che esegue IUSENTRA**, non come componente distribuito al browser del cliente.
- Strategia preferita:
  - Windows self-hosted → provisioning automatico del pacchetto standalone ufficiale sullo stesso host
  - altri host/server → guida chiara e non bloccante, senza installazioni opache dal browser
- Nessuna funzione core del gestionale deve bloccarsi se l'AI locale non è disponibile.

## Railway CLI — Regola obbligatoria

- L'ambiente è abilitato anche alla **Railway CLI** con accesso operativo.
- Quando un problema si manifesta solo su Railway o in modo diverso rispetto a `localhost`, la verifica deve includere anche il servizio online tramite Railway CLI.
- Controlli minimi da fare nei casi rilevanti:
  - shell del container Railway
  - log del servizio
  - stato e contenuto del volume `/data`
  - variabili/runtime effettivi in produzione
  - risposta reale delle route online coinvolte
- Per differenze ambiente locale/produzione, non considerare concluso un fix finché non è stato verificato anche online quando Railway è raggiungibile.

## Architettura del progetto

Ricognizione completa dell'11/06/2026 (numeri reali; il vecchio schema «web/app.py ~9200 righe» non esiste più).

```
iusentra/
├── pct/                      # Dominio legale core: ~280 moduli + 13 sottopacchetti (~183K righe)
├── web/
│   ├── app.py                # Entry point (~40 righe): delega tutto ai moduli sotto
│   ├── bootstrap/            # 53 moduli di wiring/route per dominio (factory, registry, route)
│   ├── blueprints/           # 47 blueprint API/UI (api_v1_react, react_shell, topbar, pec_*, admin…)
│   ├── services/             # 149 servizi applicativi, di cui ~60 react_*_bridge.py
│   ├── templates/            # Template Jinja2 (aree legacy; lato studio/prodotto è full React)
│   └── static/               # CSS compilati da SCSS, bundle React in static/react/
├── lex/                      # Motore Lex AI: 461 file, 30+ sottopacchetti (vedi sezione lex/)
├── core/                     # Hardening condiviso: config, database, cache Redis, jobs RQ, health, metrics, security/, resilience/, storage/
├── audit/                    # Evidenze legal-grade: hash-chain, Merkle, RFC 3161, WORM S3
├── legal_deposit/            # Policy e validazione pre-deposito (office_rules, penal_rules, payment_policies, orchestrator)
├── legal_document_ingestion/ # Intake documentale forense: ZIP sicuri, MIME, hash evidence, audit
├── legal_ocr/                # OCR legal-grade (engines, pipeline, postprocess)
├── legal_intelligence/       # Motore giornaliero fonti ufficiali (fetcher, detector, impact, store)
├── legal_regex/              # Regex versionate per OCR/fascicoli
├── integrations/             # SIGP/PST XML+sync, Lex deep research sidecar (privacy guard)
├── frontend/                 # React + Vite (~370 file in src/), build in web/static/react/
├── packages/                 # Workspace pnpm (ui, config, api-client)
├── tests/                    # 100+ moduli pytest
├── tools/                    # Local Signer (build, dist multi-OS)
├── scripts/                  # Generatori artefatti CI, gate locale, utilità
├── deploy/hetzner/           # Compose produzione (vedi tabella processi)
├── docs/specs/ministero/     # Specifiche DGSIA/XSD/DTD/WSDL versionate (fonti certe)
├── db/ + alembic/            # SQL hardening e migrazioni
├── wsgi.py / gunicorn.conf.py / worker.py   # Entry web (gevent), worker RQ
└── pct/scheduler_worker.py / pct/ocr_worker.py  # Processi worker dedicati
```

### Processi runtime (deploy Hetzner)

| Processo | Avvio | Ruolo |
|---|---|---|
| app | Gunicorn gevent (`wsgi.py`, WEB_CONCURRENCY=3) | HTTP, shell React, API `/api/v1/ui/*` |
| scheduler-worker | `python -m pct.scheduler_worker` | TUTTI i job periodici (console Pianificazioni) |
| ocr-worker | `python -m pct.ocr_worker` | Coda OCR documenti (thread pool) |
| rq-worker (profilo hardening) | `python worker.py` | Code RQ: default, documents, email, ocr, imports |
| redis / caddy | container | cache + rate limit / HTTPS |
| ollama (profilo ai) | container | AI locale (chat `gemma3:1b` + embedding `embeddinggemma:300m`) |

### Moduli principali in pct/

| Modulo | Responsabilità |
|--------|---------------|
| `fascicoli.py` | Fascicoli, documenti, attività processuali, `EsitoDepositoPCT` |
| `clienti.py` | Anagrafica clienti, contatti, documenti identità |
| `soggetti.py` | Parti processuali, avvocati, testimoni |
| `agenda.py` | Appuntamenti, calendario, export iCal |
| `scadenziario.py` | Scadenze, calcolo termini, notifiche |
| `deposito.py` | Logica deposito civile/penale, state machine |
| `busta.py` | Busta telematica `.enc` (ZIP + DatiAtto.xml) |
| `firma.py` | Firma CAdES/PAdES digitale |
| `firma_pkcs11.py` | Firma via smart card (Aruba Key, PKCS#11) |
| `pec.py` | Client PEC (SMTP/IMAP), invio + polling ricevute |
| `polisWeb.py` | Integrazione portale PST/polisWeb (civile) |
| `pdp.py` | Client PDP storico (invio diretto bloccato: il PDP non ha API); deposito penale reale in `pct/penale_pdp/` |
| `pat.py` | Integrazione PAT SOAP/SIGA (amministrativo) |
| `reginde.py` | Lookup ReGINde — PEC tribunali |
| `uffici_giudiziari.py` | Bundle 648 uffici giudiziari italiani |
| `messaggi.py` | Messaggistica multi-canale (email/SMS/WhatsApp/PEC) |
| `fatturazione.py` | Parcelle, fatture, pagamenti |
| `preventivi.py` | Preventivi e wizard tariffe |
| `pagamenti.py` | Stripe, SumUp — checkout pagamenti |
| `auth.py` | Autenticazione, ruoli, 2FA/TOTP, audit log |
| `condivisione.py` | Cartelle condivise, link temporanei, portale cliente |
| `backup.py` | Backup/ripristino dati JSON |
| `config_studio.py` | Configurazione studio (PEC, SMTP, API key) |
| `scheduler.py` | Task scheduling (APScheduler) |
| `search_index.py` | Ricerca full-text SQLite FTS5 + cache OCR |
| `ocr.py` | OCR documenti (pytesseract + pdfplumber) |
| `reports.py` | Generazione PDF (ReportLab) |
| `privacy.py` | Registro trattamenti GDPR |
| `tenant.py` | Multi-tenant SaaS — isolamento dati per studio |
| `legal_intelligence.py` | Ricerca giurisprudenza e normativa |
| `normative_tables.py` | Database norme italiane |
| `template_atti.py` | Template atti legali |
| `compilatore_atti.py` | Compilazione automatica atti da template |
| `calendar_sync.py` | Sincronizzazione iCal (Google Calendar/Outlook) |
| `portale.py` | Portale self-service per clienti |
| `workflow_onboarding.py` | Onboarding nuovi clienti |

### Moduli pct/ oltre la tabella storica (delta ricognizione 11/06/2026 — ~170 moduli)

Raggruppati per dominio (una riga = un gruppo; aprire i file per il dettaglio):
- **PEC/presidio**: `pec_pipeline.py` (presidio audit-grade: ingest MIME → parse → classify → OCR → signcheck → validate → link fascicolo, scadenze automatiche), `pec_control_tower.py`, `pec_ocr_pipeline.py`, `pec_legal_workflow.py` (classificatore famiglie/eventi/registri RG), `email_client.py`, `email_attachments.py`, `imap_runtime.py`, `polling_depositi.py`, `notification_proof_matrix.py`, `notifica.py`, `notifiche_wa.py`
- **Deposito/conformità**: `deposito_guidato.py`, `telematic_deposit_workflow.py`, `digital_signature_workflow.py`, `validazione.py` (PDF/A), `responsabile_conformita.py`, `post_acceptance_obligations.py`, `evidence_vault.py`, `portal_direct_guard.py`, `procedure_xsd_mapper.py`, `deposito_simulazione.py`, `rfc3161.py`, `sigit.py` (PTT tributario)
- **Aggiornamenti legali**: `legal_update_*.py` (12 moduli: pipeline, repository, autofetch fase 9 fonti verdi, job queue, batch runner, parser fonti, verifica web, health) + `legal_coverage_*.py` (6: audit → gap → draft AI → review → publish)
- **Giurisprudenza/ricerca**: `giurisprudenza*.py` (4), `legal_intelligence(_repository).py`, `legal_practice_research_matrix.py`, `legal_reference_extractor.py`, `legal_relevance.py`, `legal_context_questions.py`
- **Template atti**: 13 moduli `template_*` (catalogo master versionato, fonti legali per modello, regole Cartabia, conformità normativa, prefill, compiler bindings)
- **Economia**: `motore_preventivo.py`, `tariffario(_catalogo).py`, `tassonomia_preventivi.py`, `economic_dashboard.py`, `economic_pipeline.py`, `economico_context.py`, `compensi_a_tempo.py`, `fattura_pa.py`, `mediazione_dm150.py`
- **Procedure/pratica**: `procedure_lifecycle*.py`, `procedure_knowledge_*.py`, `procedure_source_*.py`, `practice_profiles.py`, `pratiche_collegate_catalog.py`, `termini_processuali.py`, `golden_paths.py`, `workflow_{pipeline,commerciale,onboarding}.py`
- **PST/portali**: `pst_catalog.py`, `pst_services.py`, `pst_servizi_catalogo.py`, `legal_platform_{catalog,seed}.py`, `pdp_penale_workflow.py`
- **AI locale**: `local_ai.py` (Ollama, RAG fascicoli con indicizzazione incrementale), `local_ai_runtime.py`, `assistente_redazionale.py`, `workspace_intelligente.py`
- **OCR**: **un solo motore**, `legal_ocr/motore/` (runtime Tesseract, immagine, lettura, consenso con PDF Inspector, pagina, testo, provisioning) + `legal_ocr/formulario/` (correzioni legali dichiarate). `pct/ocr.py`, `pct/editor.py`, `pct/document_intelligence/extraction.py`, `legal_ocr/engines.py`, `pct/pec_ocr_pipeline.py`, `lex/tools/_doc_extractor.py` e `web/services/document_ocr*.py` sono adattatori: **mai chiamare `pytesseract` direttamente altrove** (vedi `docs/OCR_LEGAL.md`)
- **Dati/infrastruttura**: `database.py`, `storage{,_postgres,_migration*}.py`, `core_storage_backend.py`, `postgres_runtime_support.py`, `cache.py`, `path_security.py`, `utf8_integrity.py`, `sync*.py`, `territorio_italia.py`, `codice_fiscale.py`, `runtime_{env,metrics,resilience}.py`, `operational_resilience*.py`, `scheduler_registry.py` (console Pianificazioni + agenti delegati)
- **Calendari**: `calendar_sync_engine.py`, `calendar_{bindings,credentials,conflicts}.py`, `cal_token.py`, `ical(_import).py` + provider in `calendar_providers/` (Google, Microsoft, Apple CalDAV, WebCal)
- **Studio/sito/supporto**: `studio_site*.py` (5), `studio_timbro.py`, `studio_demo.py`, `installation_*.py` (3), `support_{remote,repository}.py`, `product_governance.py`, `cli(_operational).py`, `client_portal.py`, `applicazioni_*.py` (3), `catalogo_strutturale.py`

### Sottopacchetti pct/

`practice_engine/` (19 moduli: regia operativa fascicolo — state machine, checklist, deadlines, deposit orchestrator, evidence pack), `editor_ai/` (11), `document_intelligence/` (12), `global_search/` (13), `guida_pratica/` (KB 22MB + 104 moduli → usare SEMPRE `get_guida_pratica_service()` singleton, mai `GuidaPraticaService()` diretto nei percorsi runtime), `notifications/` (centro notifiche + web push), `calendar_providers/`, `legal_rules/` (YAML Cartabia/PAT/PEC/PCT), `legal_sources/`, `template_atti_catalogo_data/` (asset JSON)

### lex/ — Motore Lex AI (fail-closed)

Flusso domanda: `routes.py` → `service.py` → `orchestrator.py` → **`orchestrator_workflow.run_workflow()`**: pre-guard (permessi/tenant/privacy) → retrieval → bozza LLM → post-guard → risposta. Sottopacchetti chiave: `retrieval/` (orchestrator + ranker + 18 sorgenti in `retrieval/sources/`: fascicoli, agenda, scadenziario, documenti, giurisprudenza, normative, legal_updates, guida_pratica, official_web, studio_database, telematico, preventivi…), `guards/` (29 guardie: hallucination, citation, legal_reference, permission, tenant, PII, lingua italiana…), `contracts.py` (AnswerContract per workflow: normativa/giurisprudenza esigono citazioni + fonti ufficiali con astensione ammessa; termini_processuali = provider deterministico), `operational_knowledge/` (source registry RBAC + micro-agenti notturni + tools), `research/` (ricerca pubblica governata, catalogo 26+ domini ufficiali), `router.py` (12 priorità di intent), `gateway/` + `providers/` (Ollama/deterministico), `memory/`, `telemetry/` (audit), `prompts/`, `workflows/`, `formatting/` (AnswerBuilder).

### web/ — bootstrap, blueprint, servizi

- `web/bootstrap/` (53): `flask_app_factory.py`, `app_wiring.py`, `runtime_bundle.py`, `blueprint_registry.py`, route per dominio (`fascicoli_*`, `clienti_routes`, `deposito_routes`, `telematico_*`, `scheduler_admin`, `react_route_gate`…)
- `web/blueprints/` (47): `api_v1_react.py` (payload `/api/v1/ui/*`), `react_shell.py` (shell + route→componente), `topbar.py`, `pec_pipeline_api.py`, `pec_control_tower_api.py`, `legal_intelligence.py`, `global_search.py`, admin vari, portali
- `web/services/` (149): ~60 `react_*_bridge.py` (un bridge per area → `build_react_*_payload()`), runtime per dominio (`fascicoli_runtime`, `mailbox_sync_runtime`, `pec_pipeline_runtime`, `telematico_runtime`, `local_ai_runtime`…), 18 moduli `assistente_*`, superfici admin (`scheduler_admin_surface`, `legal_update_surface`…), cache (`react_dashboard_cache`, `react_payload_cache`), `topbar_*`

### frontend/ — React

Shell: `web/blueprints/react_shell.py` registra route→componente (`_ROUTE_COMPONENTS`) e passa bootstrap (utente, permessi, feature flag). Pagine lazy in `frontend/src/components/*Page.tsx` (caricate via `lazyPage()` con auto-reload sui chunk di deploy precedenti), feature in `src/features/`, hook in `src/hooks/` (topbar: notifiche/scadenze), API client in `src/lib/apiClient.ts`, 77 feature flag in `src/lib/featureFlags.ts`. Design system: `src/components/ui/` (Radix + CVA, **inline style vietati** — gate CI). Dati: ogni pagina chiama `/api/v1/ui/<area>` servito dal bridge corrispondente.

### Persistenza reale

- JSON tenant-aware in `/data/tenants/<storage_key>/…` (agenda, clienti, fascicoli, soggetti, scadenze, parcelle, preventivi, messaggi, email, auth/audit, portale, template_atti, intelligence/…)
- SQLite dedicati: `notifications.db`, `search/index.db`, `ocr_jobs.db`, `telematico/workflow.db`, `email/pec_audit.sqlite` (presidio PEC), `intelligence/scheduler_registry.sqlite`, RAG `local_ai`, archivi Normattiva/Gazzetta/lex_sources
- PostgreSQL opzionale via `DATABASE_URL` (`pct/postgres_runtime_support.py`); parità struttura SQLite/PostgreSQL obbligatoria (vedi AGENTS.md)

### Struttura template web/templates/

```
templates/
├── base.html                    # Layout base (navbar, footer mobile, SSE)
├── home.html                    # Dashboard statistiche
├── auth/                        # Login, 2FA, profilo, gestione utenti
├── fascicoli/                   # Lista, form, dettaglio, documenti, wizard, editor
├── clienti/                     # Lista, form, dettaglio, cartella, faldone, portale
├── agenda.html / calendario.html
├── scadenziario/                # Lista, form, dettaglio
├── messaggi/                    # Lista, form, dettaglio
├── fatturazione/                # Lista, form, dettaglio
├── preventivi/                  # Lista, wizard tariffe
├── backup/                      # Lista, ripristino
├── polisWeb.html / polisWeb_documenti.html
├── pdp.html / pdp_documenti.html
├── pat.html / pat_documenti.html
├── soggetti/                    # Lista, form, dettaglio
├── admin/                       # Dashboard, database, studi (multi-tenant)
├── impostazioni/                # Impostazioni, calendario sync
├── privacy/                     # Registro GDPR
├── checklist/ template_atti/ wizard_pro/
├── legal_intelligence/ strumenti_legali/
├── statistiche/ email/ notifiche/ pagamenti/ portale/
└── includes/                    # _fascicolo_banner.html, _ufficio_picker.html
```

### Dipendenze principali

| Libreria | Uso |
|----------|-----|
| `flask>=3.0` | Web framework |
| `cryptography>=41` | AES-256-GCM, gestione certificati |
| `pyhanko>=0.20` | Firma PAdES PDF |
| `reportlab>=4.0` | Generazione PDF |
| `lxml>=4.9` | XML/HTML parsing (DatiAtto.xml) |
| `pdfplumber>=0.10` | Estrazione testo PDF |
| `pytesseract>=0.3.10` | OCR documenti |
| `mammoth>=1.6` | Conversione DOCX→HTML |
| `zeep>=4.2` | SOAP/WSDL client (portali giudiziari) |
| `apscheduler>=3.10` | Scheduling task |
| `twilio>=8.0` | WhatsApp/SMS |
| `stripe>=7.0` | Pagamenti carta |
| `gunicorn>=23` + `gevent>=24` | WSGI server async (SSE) |

## Regola obbligatoria — Portale Servizi Telematici

**Qualsiasi implementazione che coinvolga i portali telematici (PST/polisWeb, PDP, PAT) deve sempre rispettare le regole impartite dal Portale Servizi Telematici del Ministero della Giustizia.**

Regole chiave:
- **Vista documenti a buste (accordion)**: i documenti vanno sempre raggruppati per `id_deposito` — stessa UX per PST/polisWeb, PDP e PAT. Ogni busta è un accordion collassabile con i file della busta dentro.
- **Download non autonomo**: il gestionale mostra l'elenco degli atti ma non può scaricare documenti in autonomia — il download richiede sessione autenticata via browser sul portale ufficiale.
  - PST → `pst.giustizia.it` (autenticazione: CNS/CIE/SPID)
  - PDP → `appweb.giustizia.it` (autenticazione: CNS/CIE)
  - PAT → `giustizia-amministrativa.it/pac` (autenticazione: CNS/CIE/SPID)
- **Campi obbligatori nei modelli documento**: ogni `DocumentoXxx` (PST, PDP, PAT) deve avere `id_deposito` e `tipo_atto` per supportare la vista a buste.
- **Logica di raggruppamento nelle route**: le route `*/documenti` devono sempre costruire la lista `depositi` (dict con `id_deposito`, `tipo_atto`, `data_deposito`, `mittente`, `documenti[]`) ordinata per data decrescente, e passare sia `documenti` (lista flat) sia `depositi` (lista raggruppata) al template.
- **Fallback chiave raggruppamento**: se `id_deposito` è vuoto, usare `f"__{data_deposito}__{mittente}"` come chiave di raggruppamento.

## Script di simulazione e test — Riferimento rapido

Tutti gli script sono nella directory `tests/` ed eseguibili con `python -m pytest tests/<file> -v`.

### `tests/test_simulazione_deposito.py` — Simulazione deposito telematico (39 test)
**Riusabile per**: verificare che invio, accettazione e controllo siano conformi al PST dopo ogni modifica ai portali.

| Classe | Cosa testa |
|--------|------------|
| `TestPCTBusta` | Creazione busta `.enc`, struttura `DatiAtto.xml`, hash SHA-256, tag `Attoprincipale` |
| `TestPCTStateMachine` | Tutti i 7 stati (`INVIATO → ACCETTATO_PEC → CONSEGNATO → WARN_CONTROLLI → ERRORE_CONTROLLI → ACCETTATO_CANCELLERIA → RIFIUTATO_CANCELLERIA`) |
| `TestPCTInvioPEC` | Invio PEC mockato con struttura risposta conforme |
| `TestPDPDeposito` | Ciclo completo deposito penale: invio → accettazione PEC → controlli automatici → esito procura |
| `TestPATDeposito` | Ciclo completo deposito amministrativo: invio → accettazione PEC → controlli SIGA → esito segreteria TAR |
| `TestCoerenzaPortali` | Uniformità struttura risposta PDP/PAT, parità campi DocumentoPDP/PAT con DocumentoPolisWeb |

**Per rilanciare la simulazione completa:**
```bash
python -m pytest tests/test_simulazione_deposito.py -v
```

**Per simulare solo un portale:**
```bash
python -m pytest tests/test_simulazione_deposito.py::TestPDPDeposito -v
python -m pytest tests/test_simulazione_deposito.py::TestPATDeposito -v
python -m pytest tests/test_simulazione_deposito.py::TestPCTBusta -v
```

### Tutti i moduli di test (34 file)

| File | Cosa testa |
|------|------------|
| `test_busta.py` | Busta telematica: creazione, verifica, allegati, hash |
| `test_pec.py` | Client PEC: invio, ricevute, validazione |
| `test_fascicoli.py` | Modello fascicolo: EsitoDepositoPCT, stati, serializzazione |
| `test_reginde.py` | ReGINde: ricerca uffici, PEC tribunali |
| `test_agenda.py` | Appuntamenti: creazione, CRUD, export iCal |
| `test_auth.py` | Autenticazione, ruoli, 2FA/TOTP, permessi |
| `test_backup.py` | Backup/ripristino dati |
| `test_calendar_sync.py` | Sincronizzazione iCal — Google Calendar/Outlook |
| `test_clienti.py` / `test_clienti_workflow.py` | Anagrafica clienti, workflow onboarding |
| `test_compilatore_atti.py` | Compilazione automatica atti da template |
| `test_condivisione.py` | Cartelle condivise, link temporanei |
| `test_config_studio_smtp.py` | Configurazione studio — SMTP/PEC |
| `test_conformita_pst.py` | Conformità PST D.M. 44/2011 |
| `test_database.py` | Operazioni database, migrazioni |
| `test_legal_intelligence.py` | Ricerca giurisprudenza e normativa |
| `test_local_signer.py` | Firma locale documenti |
| `test_messaggi.py` | Messaggistica multi-canale |
| `test_motore_preventivo.py` | Motore calcolo preventivi |
| `test_normative_tables.py` | Database norme italiane |
| `test_polisweb.py` | Integrazione PolisWeb |
| `test_portale_economici.py` | Portale self-service clienti |
| `test_preventivi_wizard.py` | Wizard preventivi |
| `test_profili.py` | Profili utente e ruoli |
| `test_reports.py` | Generazione PDF report |
| `test_scadenziario.py` | Scadenze, calcolo termini |
| `test_search_index.py` | Ricerca full-text SQLite FTS5 |
| `test_simulazione_deposito.py` | Simulazione deposito telematico (39 test, vedi sopra) |
| `test_strumenti_legali.py` | Strumenti legali |
| `test_sync.py` | Sincronizzazione dati real-time |
| `test_tariffario.py` | Tariffario professionale |
| `test_template_atti_editor.py` | Editor template atti |
| `test_workflow_onboarding.py` | Workflow onboarding clienti |

**Esegui tutti i test del progetto:**
```bash
python -m pytest tests/ -v
```

**Esegui un singolo modulo:**
```bash
python -m pytest tests/test_fascicoli.py -v
```

---

## Conformità Portale Servizi Telematici — Stato attuale

**Conformità: ~98%** (idonea per produzione — valutazione basata sull'audit D.M. 44/2011; la versione applicativa corrente è in `pct/__init__.py`)

### Conforme ✅
| Componente | Norma | Dettaglio |
|-----------|-------|-----------|
| `DatiAtto.xml` struttura | D.M. 44/2011 Allegato 2 | Namespace, tag `Attoprincipale` (corretto), hash SHA-256, IdBusta, DataDeposito ISO8601 |
| Busta `.enc` (ZIP) | D.M. 44/2011 art. 14 | ZIP contenente DatiAtto.xml + atti firmati; il `.enc` è il formato "busta" (envelope), non richiede cifratura separata — il canale PEC garantisce integrità |
| Oggetto PEC | D.M. 44/2011 art. 14 c.3 | `"DEPOSITO TELEMATICO - {TipoAtto} - RG {n}/{anno}"` — riconosciuto automaticamente dal sistema PST |
| Firma CAdES-BES | D.M. 44/2011 art. 12 | PKCS#7, hash SHA-256, detached, estensione `.p7m`, chain certificati inclusa |
| Verifica scadenza certificato | D.M. 44/2011 art. 12 | Pre-deposito: blocca se certificato scaduto, avviso a 30 giorni |
| PDP (penale) | art. 111-bis c.p.p.; D.M. 217/2023; provv. DGSIA 11/07/2023 | Il PDP è solo una maschera web dell'avvocato autenticato: nessuna API per i gestionali. IUSENTRA prepara, controlla e registra (`pct/penale_pdp/`, sezione «Deposito penale» del fascicolo); ricevute lette e confrontate col deposito preparato. `ClientPDP.deposita_atto` resta bloccato dalla guardia del portale diretto |
| PAT SOAP SIGA | D.P.C.M. 16/02/2016 + D.P.C.S.G.A. 28/07/2021 | WSDL `depositoAtto`, atto in base64, autenticazione mTLS |
| Stato machine PCT | D.M. 44/2011 flusso 4 fasi | 7 stati, serializzazione JSON, `from_dict` per ripristino |
| Ricevute PEC (IMAP) | D.M. 44/2011 art. 15 | Polling accettazione + consegna, timeout 5 min |

### Parziale / Note ⚠️
| Aspetto | Nota |
|---------|------|
| **RFC 3161 Timestamp CAdES** | Opzionale per civile, consigliato per penale. Non implementato: il timestamp viene garantito dalla ricevuta PEC (valore legale equivalente per D.M. 44/2011). |
| **Validazione PDF/A** | Il sistema non verifica che i PDF da firmare siano PDF/A-1b (requisito per deposito). Responsabilità dell'avvocato caricare PDF/A corretti. |
| **IndiceDeposito.xml** | Non incluso nella busta. Il `DatiAtto.xml` funge da indice per D.M. 44/2011 base. Alcune corti possono richiedere file indice separato (variante regionale). |

### Regole invarianti da rispettare ad ogni modifica
1. **Mai cambiare il tag** `<Attoprincipale>` in `busta.py` — il vecchio `<AttoprincipAle>` era errato
2. **Oggetto PEC** deve sempre iniziare con `"DEPOSITO TELEMATICO"` (riconosciuto dal parser PST)
3. **Verifica scadenza certificato** deve essere chiamata prima di qualsiasi firma in `DepositoCivile.deposita()`
4. **Risposta `deposita_atto`** deve sempre contenere: `codiceEsito`, `idDeposito`, `dataDeposito`, `stato`, `ricevutaAccettazione`, `esitoControlli`, `esitoCancelleria` — sia per PDP che per PAT (per il PDP vale solo per il client demo e i test: il portale non espone un servizio di deposito)

## Local Signer — Eseguibili per utenti finali

**L'utente non sa installare Python o eseguire script.** Gli eseguibili vanno sempre rigenerati quando `tools/local_signer.py` o `tools/requirements_local_signer.txt` cambiano.

### File distribuiti in `tools/dist/`

| File | Piattaforma | Come l'utente lo esegue |
|------|-------------|------------------------|
| `SetupLocalSigner-<ver>.cmd` | **Windows** | Doppio clic (CMD auto-estraente offline, non richiede internet) |
| `InstallaLocalSigner-<ver>.command` | **macOS** | Doppio clic in Finder (richiede internet per scaricare dipendenze) |
| `InstallaLocalSigner-<ver>.run` | **Linux** | `bash InstallaLocalSigner-<ver>.run` in terminale (richiede internet) |

### Come rigenerare gli eseguibili

```bash
cd /opt/iusentra/repo
python3 tools/build_dist.py
```

Con URL personalizzato (es. istanza Railway diversa da quella di default):
```bash
python3 tools/build_dist.py --base-url https://mio-server.example.com
```

Solo macOS + Linux (salta Windows, più veloce):
```bash
python3 tools/build_dist.py --no-windows
```

### Regola obbligatoria — quando rigenerare

**Rigenerare SEMPRE** `tools/dist/` nei seguenti casi:
1. Modifica a `tools/local_signer.py` (qualsiasi patch)
2. Modifica a `tools/requirements_local_signer.txt`
3. Modifica a `tools/installa_local_signer_locale.ps1`
4. Bump di versione del Local Signer (`VERSION` in `local_signer.py`)

Dopo la rigenerazione, committare tutti i file in `tools/dist/` insieme alla modifica sorgente.

### Istruzioni da dare all'utente (copia-incolla)

**Windows:**
> Scarica `SetupLocalSigner-X.Y.Z.cmd`, fai doppio clic. L'installazione è automatica e non richiede internet. Se Windows SmartScreen mostra un avviso, clicca "Ulteriori informazioni" → "Esegui comunque".

**Mac:**
> Scarica `InstallaLocalSigner-X.Y.Z.command`, aprilo con doppio clic dal Finder. Se macOS blocca il file, vai in **Preferenze di Sistema → Privacy e Sicurezza** e clicca "Apri comunque".

**Linux:**
> Scarica `InstallaLocalSigner-X.Y.Z.run`, apri un terminale nella stessa cartella ed esegui: `bash InstallaLocalSigner-X.Y.Z.run`

Dopo l'installazione su tutte le piattaforme: tornare su IUSENTRA → Impostazioni → Firma digitale e cliccare **"Riverifica"**.

## Convenzioni

- Messaggi di commit in italiano, descrittivi
- Nessuna dipendenza esterna aggiunta senza necessità
- Mantenere coerenza visiva con Bootstrap 5 e le classi già usate nel progetto

## Modularizzazione governabile — REGOLA OBBLIGATORIA

- Ogni nuova funzionalità o refactor deve produrre **codice governabile**, quindi moduli piccoli, leggibili e con responsabilità chiare.
- **Non è ammesso** spostare logica da un monolite a un nuovo file grande equivalente: se un modulo cresce, va ulteriormente suddiviso in componenti gestibili.
- La separazione va mantenuta per livelli:
  - `web/bootstrap/` → wiring Flask, registrazioni, hook, bootstrap
  - `web/services/` → logica applicativa trasversale e servizi UI/runtime
  - `pct/` → dominio e logica di business legale/PCT
- Prima di aggiungere nuovo codice in `web/app.py`, verificare sempre se può vivere in un modulo dedicato.

## UI italiana e date — REGOLA OBBLIGATORIA

- Tutto il testo visibile in UI deve essere in **lingua italiana**. Evitare etichette miste come `Dashboard`, `Logout`, `Sync`, `Runtime: missing` quando sono esposte all'utente finale.
- Tutte le date/ore **esposte in UI** devono usare formati italiani tramite i filtri template condivisi (`fmt_data`, `fmt_dataora`, `fmt_data_estesa`, ecc.), non `strftime('%B')` o `strftime('%A')` direttamente nei template.
- Eccezione consentita: i valori tecnici per campi HTML `type=\"date\"`, `datetime-local`, attributi `data-*`, API o payload macchina possono restare in formato ISO.
- **Campi di inserimento data nel frontend React**: solo `CampoData` (`frontend/src/ui/CampoData.tsx`), che mostra e accetta `gg/mm/aaaa` (con `conOra` `gg/mm/aaaa hh:mm`) in qualunque lingua del browser e passa al codice lo stesso valore ISO dell'input nativo. L'input nativo `type="date"`/`datetime-local` mostra il formato della lingua del browser (in inglese `07/27/2026`) ed è vietato in `frontend/src`: lo blocca `tests/js/campo_data_guardia.test.mjs`.

## Fuso orario e confronti datetime — REGOLA OBBLIGATORIA

**L'utente lavora con date e orari italiani: il fuso di riferimento di TUTTA la logica utente è `Europe/Rome`** (agenda, scadenziario, dashboard/Panoramica, top bar, promemoria, calcolo termini). Lezione dell'11/06/2026: la Panoramica (`/api/v1/ui/dashboard`) crashava in produzione sul confronto tra datetime con e senza fuso, e l'eccezione ripetuta saturava i worker dell'app (la cache breve memorizza solo le costruzioni riuscite, quindi ogni richiesta rifaceva il lavoro da capo).

Regole:
1. **Mai confrontare datetime naive con datetime aware.** Prima di ogni confronto/sottrazione normalizzare entrambi i lati. Pattern condiviso:
   ```python
   from zoneinfo import ZoneInfo
   ROME_TZ = ZoneInfo("Europe/Rome")

   def _rome_aware(value: datetime) -> datetime:
       return value.replace(tzinfo=ROME_TZ) if value.tzinfo is None else value.astimezone(ROME_TZ)
   ```
   I dati persistiti (JSON agenda/scadenze) possono contenere stringhe sia naive sia con offset: il parsing deve gestire entrambe.
2. **"Oggi" e "adesso" lato utente** = `datetime.now(ROME_TZ)` / `datetime.now(ROME_TZ).date()`, mai `datetime.utcnow()` o `date.today()` nudi quando il confine di giornata conta (scadenze di oggi, agenda del giorno, conteggi della top bar): il server gira in UTC e tra mezzanotte e le 2 sbaglierebbe giorno.
3. **Input utente in formato italiano** (`gg/mm/aaaa`) dove c'è inserimento manuale; ISO 8601 solo per campi tecnici, API e payload macchina (vedi sezione UI sopra).
4. **Gli endpoint caldi (Panoramica, top bar) non devono mai propagare eccezioni di normalizzazione date**: gestire il dato sporco (skip della riga con log), perché un'eccezione ripetuta annulla la cache breve e satura i worker.
5. Nei test di regressione su agenda/scadenze includere sempre almeno un caso con datetime aware e uno naive mescolati.

## Versioning — REGOLA OBBLIGATORIA

**Ad ogni implementazione (nuova funzionalità, bug fix, qualsiasi modifica al codice) eseguire SEMPRE il bump di versione e aggiornare tutti i file versionati:**

| File | Campo | Esempio |
|---|---|---|
| `pct/__init__.py` | `__version__ = "X.Y.Z"` | unica fonte di verità |
| `setup.py` | `version="X.Y.Z"` | package Python |
| `Dockerfile` | `LABEL … version="X.Y.Z"` | immagine Docker |
| `railway.toml` | `#  version: X.Y.Z` | trigger redeploy Railway |
| `docs/openapi.yaml` | `version: X.Y.Z` | **rigenerare, non editare a mano**: `python scripts/react-migration/generate_api_contracts.py` |

**REGOLA OBBLIGATORIA — gate locale prima di OGNI push**: eseguire SEMPRE

```bash
bash scripts/ci_local_gate.sh
```

e pushare SOLO con esito "Tutti i gate verdi". Lo script replica i gate bloccanti della CI (lint statico Python **Ruff E9/F63/F7/F82 + Ruff governed + Flake8 + py_compile** identici al job "Lint + syntax", artefatti generati, contratti React, design system governance — che vieta gli inline style nei .tsx —, App V2, UI coverage, typecheck, build Vite, pytest dei gate). Se la CI introduce un nuovo gate, aggiungerlo allo script nello stesso commit. Questa regola esiste perché ogni gate scoperto "a posteriori" in CI blocca la catena CI → sync Codex (branch protetto) → deploy Hetzner.

**Targets Python lint** (devono coincidere con `.python-targets` di `ci.yml`): `core pct web lex tests tools/*.py worker.py gunicorn.conf.py visible_signature.py wsgi.py`. Errore tipico che SOLO Ruff cattura: `F821 Undefined name` quando si usa il nome di un'eccezione (`except … as exc`) fuori dal blocco `except` (Python 3 cancella il nome a fine blocco) → catturare il messaggio in una variabile prima di uscire dall'`except`.

**Dettaglio — artefatti generati**: la CI verifica con `--check` che i documenti generati siano allineati al codice. Se uno qualsiasi è stale, la CI fallisce, i required checks restano rossi e il branch protetto `Codex/` rifiuta la sincronizzazione automatica. Dopo OGNI bump di versione e dopo OGNI modifica a route/endpoint backend eseguire l'intera batteria di generatori e committare gli output insieme alla modifica:

```bash
python scripts/react-migration/generate_api_contracts.py          # docs/openapi.yaml + contratti API (sensibile a versione e route)
python scripts/react-migration/generate_backend_security_map.py   # docs/backend-endpoint-security-map.md (sensibile a nuovi endpoint)
python scripts/react-migration/generate_app_v2_page_registry.py   # registro pagine App V2
python scripts/react-migration/generate_app_v2_test_docs.py       # docs/test-inventory.md + test-plan-app-v2.md
python scripts/react-migration/generate_app_v2_area_requirements.py
python tools/sync_packaging_files.py --check                      # verifica packaging (rigenera senza --check se fallisce)
```

Quando si modifica `frontend/src/**` ricompilare e committare anche il bundle (`npm --prefix frontend run build`) nello stesso push: il bundle committato in `web/static/react/` e' la fonte del rilascio anche su Hetzner. Il Dockerfile compila Vite nello stage `frontend-builder` solo come guardrail, poi cancella quella build e copia `web/static/react/` dal repository (istruzione 21/09/2026): un cambio ai sorgenti senza bundle ricompilato passa la CI ma in produzione non arriva.

**La versione web è automaticamente sincronizzata** — `web/app.py` importa `pct.__version__` come `APP_VERSION` (riga 102) e la espone nel template `base.html` tramite `{{ app_version }}`. Non esiste una versione web separata.

**Schema SemVer:**
- `MAJOR.MINOR.PATCH`
- Patch (+0.0.1): bug fix, correzioni dati, aggiornamenti documentazione
- Minor (+0.1.0): nuova funzionalità retrocompatibile
- Major (+1.0.0): breaking change

**Deploy — Docker locale (REGOLA OBBLIGATORIA):**
- Dopo ogni bump di versione, ricostruire e riavviare il Docker locale con:
  ```bash
  cd /opt/iusentra/repo
  docker compose build --no-cache
  docker compose up -d
  ```
- Eseguire **sempre** `--no-cache` per garantire che la nuova versione del codice sia inclusa nell'immagine (il layer del codice si aggiorna solo con rebuild).
- Verificare che il container sia tornato healthy prima di considerare il deploy completato:
  ```bash
  docker compose ps          # Status deve essere "healthy"
  docker compose logs --tail=20 app   # Controllare errori di avvio
  ```
- URL locale: `http://localhost` (via Nginx) oppure `http://localhost:8080` (diretto Gunicorn).

**Deploy — Railway (produzione online):**
- Il deploy su Railway avviene dopo il bump di versione e il push sul branch.
- Ad ogni release va aggiornata anche la versione sul pannello Railway (variabile d'ambiente o redeploy dell'immagine).
- Versione corrente in produzione: la stessa di `pct/__init__.py` sul commit deployato (verificare con `curl https://<dominio>/api/pronto` o dal footer dell'app)

## Note tecniche

- **`web/app.py` — variabile `oggi` nei `render_template`**: passare **sempre** `oggi=date.today()` (oggetto `date`), **mai** `oggi=date.today().isoformat()` (stringa). `base.html` riga 350 chiama `oggi.strftime('%d/%m/%Y')` che è un metodo di `date`/`datetime`, non di `str` → se si passa la stringa si ottiene `AttributeError: 'str' object has no attribute 'strftime'`. I campi `min="{{ oggi }}"` degli input HTML `type="date"` ricevono comunque il formato corretto perché `str(date.today())` restituisce `YYYY-MM-DD`.

- **`web/app.py` — `SECRET_KEY`**: quando si imposta `app.secret_key`, impostare sempre anche `app.config["SECRET_KEY"] = app.secret_key`. La funzione `get_condivisioni()` usa `app.config["SECRET_KEY"]` e senza questa riga solleva `KeyError` causando un 500.

- **`web/app.py` — Route API senza try/except → 500 generico**: le route `/api/uffici`, `/api/uffici/stato`, `/api/uffici/aggiorna` **non hanno l'handler di errore HTTP** del Flask (a differenza di `/polisWeb`, `/polisWeb/ricerca`, `/polisWeb/documenti` che usano già try/except). Se lanciano un'eccezione non catturata, Flask risponde con "500 — Errore interno". Regola:
  - **Ogni route `/api/*` deve avere `try/except Exception`** e restituire JSON con HTTP 200 (o 4xx) — mai lasciare propagare l'eccezione al gestore Flask 500.
  - Esempio pattern corretto:
    ```python
    try:
        ...logica...
        return jsonify(risultato)
    except Exception as e:
        app.logger.exception("Errore nome_route: %s", e)
        return jsonify({"errore": str(e)}), 200  # o jsonify([]) per liste
    ```
  - Il 500 si manifesta tipicamente **dopo aggiornamenti al bundle uffici** (`pct/uffici_giudiziari.py`): `polisWeb.html` chiama `/api/uffici/stato` al caricamento e `/api/uffici?q=...` durante l'autocomplete — se il bundle lancia un'eccezione in quelle route, il template carica correttamente ma il badge e l'autocomplete generano 500.

- **`polisWeb` — ricerca uffici giudiziari**:
  - Il form (`polisWeb.html`) invia il **codice** ufficio nel campo hidden `name="tribunale"` (es. `0580010`), **non il nome**.
  - La route `polisWeb_ricerca` riceve il codice e deve risolvere il nome con:
    ```python
    _uff = next((u for u in get_gestore(cache_path).carica() if u.get("codice") == tribunale), None)
    tribunale_sel_nome = _uff["nome"] if _uff else tribunale
    ```
  - **NON usare** `cerca_ufficio_giudiziario(tribunale, ...)` per risolvere il nome: quella funzione cerca per testo nel nome, non per codice → restituisce `None` quando riceve un codice numerico.
  - `ricerca_fascicoli(tribunale=codice)` accetta sia codice che nome (il client reale usa `_risolvi_codice_ufficio` che riconosce `str.isdigit()`).
  - Il demo client (`_ClientPolisWebDemo`) usa `_nome_ufficio_demo(codice)` per risolvere il nome leggibile dal codice tramite `get_gestore().carica()`.

- **Uffici giudiziari — regole di consistenza del bundle** (`pct/uffici_giudiziari.py`):

  **Formato nomi** (helper `_t`, `_ca`, `_pr`, ecc.):
  - Tribunale → `"Tribunale di {città}"`
  - Corte d'Appello → `"Corte d'Appello di {città}"` (distretto == città)
  - Procura → `"Procura della Repubblica di {città}"` (generate auto da `_genera_procure`)
  - Procura Generale → `"Procura Generale di {città}"` (distretto == città)
  - Trib. Minorenni → `"Tribunale per i Minorenni di {città}"`
  - Trib. Sorveglianza → `"Tribunale di Sorveglianza di {città}"`
  - Corte d'Assise → `"Corte d'Assise di {città}"`
  - Giudice di Pace → `"Ufficio del Giudice di Pace di {città}"`
  - TAR → `"TAR {nome-regione-o-sezione}"`

  **Regole invarianti** (controllare dopo ogni modifica al bundle):
  1. **Slug PEC tutto minuscolo**: `tribunale.milano@giustiziapec.it` ✓ — `tribunale.reggioEmilia@…` ✗
  2. **Corte d'Appello**: `distretto` deve coincidere con la città nel nome
  3. **Procura Generale**: `distretto` deve coincidere con la città nel nome
  4. **Nessun codice duplicato** tra tutti gli uffici del bundle completo
  5. **Nessun nome duplicato** tra tutti gli uffici del bundle completo
  6. **Uffici geograficamente corretti**: es. Crotone → distretto Catanzaro, non Lecce
  7. **Codici standard**: 7 cifre per uffici ordinari, prefisso `T` per TAR, `CDS` per Consiglio di Stato

  **Script di verifica** (eseguire dopo modifiche al bundle):
  ```bash
  python3 - <<'EOF'
  import sys; sys.path.insert(0, '.')
  from pct.uffici_giudiziari import _build_bundle_completo, TIPI_UFFICIO
  from collections import Counter
  import re
  bundle = _build_bundle_completo()
  problemi = []
  dup_cod = {k for k,v in Counter(u['codice'] for u in bundle).items() if v>1}
  [problemi.append(f"CODICE-DUP {c}") for c in dup_cod]
  dup_nomi = {k for k,v in Counter(u['nome'] for u in bundle).items() if v>1}
  [problemi.append(f"NOME-DUP '{n}'") for n in dup_nomi]
  for u in bundle:
      slug = u.get('pec','').split('@')[0]
      if any(c.isupper() for c in slug):
          problemi.append(f"PEC-MAIUSC {u['codice']} {u['nome']} → {u['pec']}")
      if not u.get('distretto','').strip():
          problemi.append(f"DISTRETTO-VUOTO {u['codice']} {u['nome']}")
      if u['tipo'] == 'CORTE_APPELLO':
          citta = u['nome'].replace("Corte d'Appello di ","")
          if citta.lower() != u['distretto'].lower():
              problemi.append(f"CA-DISTRETTO {u['codice']} nome={u['nome']} dist={u['distretto']}")
      if u['tipo'] == 'PROCURA_GENERALE':
          citta = u['nome'].replace("Procura Generale di ","")
          if citta.lower() != u['distretto'].lower():
              problemi.append(f"PG-DISTRETTO {u['codice']} nome={u['nome']} dist={u['distretto']}")
  print(f"Uffici: {len(bundle)}  Problemi: {len(problemi)}")
  [print(f"  {p}") for p in problemi]
  EOF
  ```

  **Badge autocomplete** (`polisWeb.html`, funzione JS `seleziona(u)`):
  - Il badge mostra `u.nome` direttamente — **NON** aggiungere il prefisso `${label}: ` perché il tipo è già incluso in `u.nome` (es. "Tribunale di Milano").
  - Il distretto `(${u.distretto})` può apparire in parentesi per indicare il distretto di appartenenza (es. "Tribunale di Reggio Calabria (Catanzaro)" è **corretto**: Reggio Calabria appartiene al distretto Catanzaro).

  **Valore inviato dai form** (differenze per sezione app):
  - `polisWeb.html`: campo hidden invia `u.codice` (es. `0580010`)
  - `fascicoli/form.html`, `form_appuntamento.html`, `clienti/form.html`: `<select>` invia `u.nome` (es. `"Tribunale di Milano"`)

  **Verifica visiva dopo ogni modifica al bundle** — pannello admin in `polisWeb.html`:
  - Il badge "N uffici · aggiornati" (verde) è visibile solo agli admin.
  - Cliccandolo si apre il pannello con il **breakdown per tipo** (Tribunali, Procure, G.d.P., ecc.).
  - Dopo ogni modifica al bundle, cliccare **"Ricarica bundle"** per rigenerare la cache dal codice aggiornato (senza attendere TTL né fonti remote).
  - Valori attesi a bundle v1.0.2: 648 uffici totali — GDP: 155, TRIBUNALE: 146, PROCURA: 147, CORTE_APPELLO: 23, PROCURA_GENERALE: 23, SORVEGLIANZA: 26, TM: 26, TAR: 31, CORTE_ASSISE: 69.
  - Se i numeri non corrispondono dopo "Ricarica bundle", il deploy non ha incluso le modifiche a `pct/uffici_giudiziari.py`.

  **Auto-upgrade automatico** (`GestoreUfficiGiudiziari.carica()`):
  - Se la cache su disco ha **meno uffici del bundle interno**, `carica()` rigenera automaticamente la cache dal bundle al primo accesso dopo il redeploy.
  - Questo risolve il caso in cui Railway (o qualsiasi server) abbia una cache salvata da sorgente remota (PST/URL esterno) con meno uffici di quanti ne ha il bundle aggiornato.
  - Il log mostra: `Auto-upgrade cache uffici: N (cache) < M (bundle) → rigenero`
  - **Non modificare questa logica**: è la salvaguardia principale contro dati incompleti su produzione.

- **Mobile — Modal visualizzatore documenti** (`fascicoli/dettaglio.html`, `#modalVisualizzatore`):
  - Il modal deve avere **sempre** `modal-fullscreen-sm-down` per occupare tutto lo schermo su mobile.
  - Il `modal-content` deve avere `display:flex;flex-direction:column` affinché il body con l'iframe possa espandersi con `flex:1`.
  - Struttura corretta:
    ```html
    <div class="modal-dialog modal-xl modal-fullscreen-sm-down" style="max-width:95vw;height:92vh;margin:.5rem auto">
      <div class="modal-content" style="height:100%;display:flex;flex-direction:column">
        <div class="modal-header py-2">…</div>
        <div class="modal-body p-0" style="flex:1 1 auto;overflow:hidden;display:flex;flex-direction:column">
          <iframe … style="width:100%;flex:1;border:0;min-height:0"></iframe>
        </div>
      </div>
    </div>
    ```
  - **Senza `display:flex` sul `modal-content`**: il `flex:1` sul modal-body non funziona → l'iframe collassa a altezza 0 → maschera apparentemente vuota/troppo piccola.

- **Mobile — Modal Bootstrap: z-index backdrop e posizionamento**:
  - I modal devono essere **figli diretti del `<body>`**, non annidati dentro `#main` o altri container con `position:relative/absolute` → altrimenti il backdrop Bootstrap non copre correttamente tutta la pagina e il modal può apparire parzialmente nascosto o in posizione errata.
  - Regola: tutti i `<div class="modal fade" …>` vanno inseriti **in fondo al file HTML, fuori da qualsiasi wrapper**.

- **Mobile — footer navbar fisso e scroll**:
  - Il footer di navigazione mobile (`base.html`) usa `position:fixed;bottom:0` con `z-index:1030`.
  - Il contenuto principale `#main` deve avere `padding-bottom` sufficiente (≥ 70px) per non essere coperto dal footer.
  - Su iOS Safari il `100vh` include la barra URL → usare `min-height: -webkit-fill-available` come fallback per i modal fullscreen.

- **Mobile — Dropdown tagliati da `overflow:hidden` su `#main`**:
  - Su mobile `#main` è `position:fixed` con `overflow-y:auto; overflow-x:hidden` (vedi `app.css` riga ~614). Qualsiasi `position:absolute` dentro `#main` — inclusi i Bootstrap dropdown-menu — viene **clippato** ai bordi del container e risulta invisibile o troncato.
  - **Sintomo**: cliccando un dropdown (es. "Esporta") appare un rettangolo bianco vuoto invece dei voci del menu.
  - **Fix obbligatorio**: inizializzare i dropdown via JavaScript con `popperConfig: { strategy: 'fixed' }` — Popper usa `position:fixed` e aggira il clipping. Il fix globale è già in `base.html` (script alla fine del `<body>`):
    ```javascript
    new bootstrap.Dropdown(el, { popperConfig: { strategy: 'fixed' } });
    ```
  - **Regola**: ogni volta che si aggiunge un nuovo dropdown dentro `#main`, verificare che venga inizializzato dallo script globale (`[data-bs-toggle="dropdown"]` auto-rilevato). Non serve azione manuale se l'attributo standard è presente.
  - **Non usare** `data-bs-display="static"` come workaround: disabilita il posizionamento dinamico di Popper e il menu appare sempre in posizione fissa rispetto al pulsante, ignorando i bordi del viewport.

- **Mobile — pulsanti azione documento** (`fascicoli/dettaglio.html`, sezione atti):
  - I pulsanti (Visualizza, Scarica, Firma, Elimina) nelle card documento su mobile erano non cliccabili a causa di un overlay trasparente generato da un elemento parent con `pointer-events` errato.
  - Verificare sempre che i bottoni nelle card abbiano `position:relative;z-index` superiore a eventuali pseudo-elementi `::after` del container.
  - I titoli delle sezioni (es. "Atti") non devono sovrapporsi ai pulsanti: usare `d-flex align-items-center justify-content-between` per header sezione + pulsante "Aggiungi".

## Infrastruttura Docker

**Build multi-stage `Dockerfile`:**
1. **Stage 1 — builder**: compila pacchetti Python con gcc (incluso psycopg2, cryptography, lxml)
2. **Stage 2 — sass-builder**: compila SCSS → CSS con dart-sass v1.83.0
3. **Stage 3 — runtime**: immagine minimale `python:3.12-slim` con:
   - `tesseract-ocr` + lingua italiana (OCR)
   - `poppler-utils`, `ghostscript` (elaborazione PDF)
   - `libpcsclite1`, `opensc` (smart card PKCS#11)
   - Gunicorn con worker gevent per SSE/long-polling

**Variabili d'ambiente chiave (`.env.example`):**
```
PCT_SECRET_KEY          # Chiave sessione Flask
PCT_DOC_KEY             # Chiave AES-256-GCM per documenti (opzionale)
PCT_DATA_DIR            # Root directory dati JSON (/data)
PCT_MULTITENANT         # Abilita multi-tenant SaaS
SMTP_HOST/PORT/USER/PASS # Email uscita
PEC_HOST/PORT/USER/PASS  # PEC studio
TWILIO_*                # WhatsApp/SMS via Twilio
STRIPE_SECRET_KEY        # Pagamenti Stripe
OLLAMA_URL               # AI locale (opzionale)
STUDIO_NOME / STUDIO_CF / STUDIO_PIVA  # Dati studio
```

## Gruppi di route web/app.py

| Prefisso | Funzionalità |
|----------|-------------|
| `/fascicoli` | CRUD fascicoli, documenti, deposito PCT, wizard atti |
| `/clienti` | Anagrafica clienti, cartelle, portale self-service |
| `/agenda` | Calendario appuntamenti, import/export iCal |
| `/scadenziario` | Scadenze, calcolo termini legali |
| `/messaggi` | Messaggistica multi-canale |
| `/fatturazione` | Parcelle, fatture, export PDF |
| `/preventivi` | Preventivi, wizard tariffe |
| `/pagamenti` | Checkout Stripe/SumUp |
| `/polisWeb` | Portale civile PST — ricerca fascicoli + documenti |
| `/pdp` | Portale penale PDP — depositi |
| `/pat` | Portale amministrativo PAT/TAR |
| `/sigit` | Verifica firma digitale SIGIT |
| `/backup` | Backup e ripristino dati |
| `/impostazioni` | Configurazione studio, calendario sync |
| `/api/` | Endpoint JSON (statistiche, ricerca, sync, OCR) |
| `/admin/` | Pannello admin multi-tenant |
| `/auth/` | Login, logout, 2FA, profilo, utenti |
| `/privacy/` | Registro trattamenti GDPR |
| `/cal/<token>/` | Feed iCal pubblici condivisibili |
| `/sw.js` | Service Worker PWA |

## Multi-tenant

- Attivato con `PCT_MULTITENANT=true` in `.env`
- Ogni studio ha i propri file JSON isolati in `PCT_DATA_DIR/<studio_id>/`
- Registro studi in `tenant.py` (`GestioneTenant`)
- Pannello admin: `/admin/studi_lista`, `/admin/studio_nuovo`, `/admin/studio_dettaglio`
- `TenantAccessor` garantisce che ogni richiesta acceda solo ai dati del proprio studio

## Sicurezza

- **AES-256-GCM**: documenti cifrati su disco se `PCT_DOC_KEY` è impostata
- **CAdES/PAdES**: firma digitale PKCS#7 + smart card PKCS#11
- **2FA/TOTP**: Google Authenticator compatibile (`auth.py`)
- **Audit log**: ogni azione su dati sensibili registrata in `EventoAudit`
- **GDPR**: registro trattamenti dati in `privacy.py`, informative PDF per clienti
- **Session cookie**: `SECRET_KEY` + `SESSION_COOKIE_SECURE=True` in produzione
- **CSP**: script solo dai file dello studio e dagli host dichiarati, blocchi in linea con nonce per richiesta (`{{ csp_nonce() }}`); nessun `onclick=` nei template (`scripts/csp_gestori_legacy.py`, `web/static/js/iu-gestori.js`); la shell React usa un nonce stabile per documento e sessione per la rivalidazione 304
- **mTLS**: connessioni PAT autenticate con certificato client (P12/PEM); il PDP si usa solo dal browser dell'avvocato con CNS/CIE

## Registro delle letture — REGOLA OBBLIGATORIA (letture incrementali)

- Ogni lettore di documenti e PEC (OCR/indice di ricerca, indice documentale, catalogo, RAG locale, presidio PEC, presidio economico, proforma automatica, lettura del fascicolo) passa dal **registro delle letture** `pct/registro_letture/` (`docs/REGISTRO_LETTURE.md`): consulta `da_leggere`/`fascicolo_invariato` prima di leggere, legge solo gli oggetti nuovi o con impronta SHA-256 cambiata, registra l'esito con `segna_letto`/`segna_fascicolo`. Un lettore nuovo si censisce in `pct/registro_letture/lettori.py` con etichetta italiana e versione.
- **Vietato rileggere per abitudine**: nessun job periodico o endpoint può decifrare, estrarre o indicizzare tutti i documenti di un fascicolo se il registro dice che l'inventario è invariato. Chi cambia un documento o collega una PEC chiama gli eventi di `web/services/registro_letture_runtime.py` (`documento_aggiornato`, `documento_rimosso`, `pec_collegata`), che allineano l'inventario e invalidano la lettura in cache.
- **Verifica dei dati letti**: le date estratte da documenti e PEC passano da `pct/registro_letture/verifica_date.py`; le anomalie (data non di calendario, fuori orizzonte, incoerente con PEC o portale, giorno/mese invertiti, lettere al posto delle cifre) si registrano con `registra_anomalie` e restano aperte finché l'avvocato le conferma o corregge dal pannello «Letture e verifiche»; le correzioni (`correzioni`) prevalgono sul valore letto. Le confusioni tipiche dell'OCR si dichiarano solo in `legal_ocr/formulario/confusioni.py`.
- **Archivio di alimentazione (2.317.0)**: i dati letti dai documenti e dalle PEC (date con il loro campo, numeri di ruolo, prove di notifica, eventi) entrano nell'archivio `letture_fatti` solo attraverso i due motori di `pct/archivio_letture/` (motore documenti e motore PEC) e solo dopo il collaudo automatico (`collaudo.py`: calendario, forma, ancoraggio, orizzonte, doppia lettura, concordanza). I presìdi (documentale, notifiche, economico, Lettura del fascicolo) **consultano l'archivio** con `web/services/archivio_letture_runtime.fatti_fascicolo` e le viste di `pct/archivio_letture/presidi.py`: vietato rileggere o riparsare i documenti in un presidio o in una richiesta. Una data senza ancora nel testo non è un fatto; un fatto `respinto` non si propone; solo udienze e termini `plausibili` si chiedono in conferma. Nessuna lettura nella richiesta dell'avvocato: alimentano l'archivio la lettura automatica dello scheduler, gli eventi documento/PEC in sfondo e il worker OCR. Ogni nuova regola di estrazione va coperta dal corpus di collaudo (`legal_ocr/collaudo/corpus.py`), che gira con l'OCR reale nei test e ogni notte.
- **Riferimenti normativi, lessico e riconvalida (2.318.0)**: un riferimento normativo non è mai una data — le abbreviazioni forensi si dichiarano solo in `legal_ocr/formulario/riferimenti_normativi.py` e chi cerca date chiama `e_riferimento_normativo` prima di accettare un token. Le parole si correggono solo con `legal_ocr/lessico/` e solo quando la parola letta non è nel lessico e **una sola** parola del lessico si ottiene con le confusioni dichiarate: mai scegliere fra due parole esistenti, mai toccare numeri, date, codici o riferimenti normativi. Ogni regola che si stringe deve prevedere la **riconvalida** (`pct/registro_letture/riconvalida.py`): le anomalie aperte e i fatti già registrati che oggi non nascerebbero si chiudono o si respingono da soli, con il motivo e senza toccare le decisioni dell'avvocato. Si chiede conferma solo per le date che cambiano agenda o scadenziario (udienze, termini e costituzioni **future**, `da_confermare_ora`), e nessun oggetto dell'inventario può restare «da leggere» per sempre: se il documento o la PEC non ci sono più, la lettura si chiude come non leggibile con il motivo.
- **Riga di sintesi ed eventi da ogni via (2.470.0)**: ogni fascicolo ha una riga in `letture_sintesi_fascicolo` (`pct/registro_letture/sintesi.py`, identità in `pct/registro_letture/identita.py`) con cliente, tipo pratica, ufficio, RG, stato, date di apertura, definizione e archiviazione, prossima udienza **solo futura**, documenti/PEC/allegati presenti e, per ogni lettore, letti, da leggere, errori, versione e ultima lettura: chi deve sapere dove leggere consulta questa riga, non ricalcola. Ogni metodo dell'archivio che cambia un documento è decorato con `@documenti_cambiati` (`pct/fascicoli_osservatori.py`): una via nuova che tocca i documenti senza passare da quei metodi deve chiamare `documento_aggiornato`/`documento_rimosso`. La rilettura per versione passa da `superati()` (versioni compatibili escluse) e dai testi già salvati; un oggetto senza testo salvato si chiude con la lettura precedente, mai riproposto a ogni giro.
- **Il guasto di un documento non ferma il fascicolo (20/12/2026)**: ogni lettore classifica l'eccezione con `pct/document_intelligence/guasti.py` (`classifica`, `guasto_di_sistema`); il guasto del documento chiude quel solo documento con codice, motivo in italiano (`motivi_lettura.py`) e causa tecnica nel log, rilascia la prenotazione e prosegue; solo il guasto di sistema (database o registro non raggiungibili, memoria, disco) ferma il giro, che riprende da solo. Vietato far uscire dal ciclo dei documenti `FonteSuperata` o un'eccezione dell'estrattore. La riparazione (`pct/document_intelligence/riparazione/`, giro notturno `web/services/riparazione_documenti_runtime.py`) lavora solo su copie di lettura o ripristina l'originale identico verificato dal sigillo AES-GCM: **mai modificare l'originale**; tentativi limitati con attesa crescente. Un nuovo codice di guasto si aggiunge a `motivi_lettura.py` e a `riparazione/piano.py` (`docs/REGISTRO_LETTURE.md`, «Isolamento dei guasti e riparazione automatica»).
- Base normativa: art. 3 D.M. 44/2011 e art. 20 CAD (impronta e integrità dei documenti informatici).

## Presidio del fascicolo e fase di deposito — REGOLA OBBLIGATORIA

- **I controlli della busta valgono quando si deposita.** Il presidio del fascicolo e il percorso di deposito devono dire la stessa cosa: PDF/A (art. 12 D.M. 44/2011), firma CAdES, limiti dimensionali DGSIA, codice oggetto PST e generazione della busta si eseguono solo quando `pct/practice_engine/fase_deposito.fase_deposito()` dichiara la fase `preparazione` o `in_corso`. Fuori da quella fase i controlli restano dichiarati come rinviati (`NOT_APPLICABLE`, `status: NON_IN_DEPOSITO`) con il motivo in italiano e **non bloccano**: un fascicolo importato dal portale contiene copie di atti già depositati da altri, che non devono essere PDF/A né firmati da noi.
- **Ogni voce della checklist dichiara i propri controlli** in `pct/practice_engine/voci_checklist.py`: una voce senza controlli non può diventare «completata» e falsa il completamento. Aggiungendo una voce al catalogo delle procedure si aggiunge la sua riga in `CONTROLLI_PER_VOCE`; un controllo della busta si aggiunge anche a `CONTROLLI_DI_DEPOSITO`.
- **La percentuale di completamento è spiegabile**: conta solo le verifiche che il software può misurare ora (`pct/practice_engine/completamento.py`) ed espone `header.completionDetail`. Vietato contare nel denominatore requisiti rinviati o verifiche che nessun controllo automatico può decidere.
- **Lo stato del deposito è quello reale del fascicolo**: si legge da `depositi_pct` con `deposito_reale()` e si mostra con l'etichetta del flusso ufficiale PCT. Un deposito inviato e accettato non può risultare «non inviato» perché manca la sessione della regia.
- Base normativa: D.M. 44/2011 artt. 12 e 14 e Specifiche tecniche DGSIA per la busta; art. 196-quater disp. att. c.p.c. per l'obbligo di deposito telematico.
