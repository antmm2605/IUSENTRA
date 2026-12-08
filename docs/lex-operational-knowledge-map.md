# Lex AI Operational Knowledge Map

Aggiornamento 08/12/2026, Ricerca Studio 2.490.34: il percorso verificato nei
sorgenti è `lex/http_ricerca_studio.py` → `GlobalSearchService.search` →
`GlobalSearchRepository.search` → `can_view_result` e filtro di dominio →
ranking → card, suggerimenti e pagine. FTS/LIKE ordinano ID e leggono blocchi
con tenant esplicito; le righe escluse non consumano la quota. Relazioni
riscontrate nei sorgenti e nei test sintetici, non estratte da Graphify:
il grafo non era disponibile nell'ambiente della verifica. Dettagli e limiti
in `VERIFICA_RICERCA_STUDIO_2026-12-08.md`.

Aggiornamento 2026-08-15, Guida Avvocato set42–49 2.278.57: Lex legge anche le 399 schede operative importate dai moduli `kb_98_set42_*`–`kb_98_set49_*`, con termini, fonti, presupposti, adempimenti e avvertimenti originali. Sono tutte guide interne non depositabili: nelle risposte Lex deve separarle dal `codice_oggetto_pst` ufficiale selezionato nel fascicolo e non può trasformarle in codici di deposito. La fonte `415120` sull'esecutore testamentario resta esclusa perché duplicava con contenuto divergente la guida canonica già disponibile; gli undici DOCX scolastici consegnati insieme agli archivi non sono fonte Lex né contenuto della guida professionale.

Aggiornamento 2026-06-07, gate reali avvocato/RAG/Ricerca Legale: ogni nuova
logica Lex deve essere verificata su domande operative reali, non solo su test
di presenza. Sono gate obbligatori: fonte correttiva Cartabia civile con D.Lgs.
149/2022 e D.Lgs. 164/2024; sintesi fascicolo attivo con documenti chiave,
rischi, mancanti e prossimi passi; prova completa notifica PEC con accettazione
e consegna lette dalla Control Tower del tenant reale; Ricerca Legale con
riferimenti nominali filtrabili per materia. Il report operativo è
`artifacts/legal-sources/legal-work-real-gates-2026-06-07.md`.

Regola tenant PEC 2026-06-07: se nello stesso database dello studio sono
presenti alias autorizzati (`tenant_slug`, `tenant_id`, `tenant_storage_key`),
Lex deve usare l'alias con i dati giuridici più completi della PEC Control
Tower, non il primo identificativo della sessione. Questo evita risposte a zero
quando ricevute, prove e scadenze sono salvate sotto il tenant storage canonico.

Aggiornamento 2026-05-23, Notifiche legali e relata fascicolo 2.248.21: Lex deve conoscere il flusso IUSENTRA per notifica ex L. 53/1994 con documento d'ufficio rilasciato dal portale. Il sistema monitora i depositi del fascicolo, crea notifica di sistema quando il documento è disponibile, precompila il collegamento al Portale Servizi con fascicolo, R.G. e ufficio, acquisisce il file scaricato dall'avvocato, lo collega alla relata e blocca la generazione definitiva finché non risulta acquisito.

Nelle risposte Lex deve descrivere questi passaggi come procedura software governata: rilevazione rilascio, avviso, accesso assistito al portale ufficiale, import nel fascicolo, preparazione relata, controlli L. 53/1994, verifica pubblici elenchi, attestazioni per allegati, firma, invio PEC, conservazione RAC/RdAC e deposito prova. Le azioni dispositive restano all'avvocato: il software non conserva credenziali del portale, non accede automaticamente al posto del professionista e non invia senza revisione.

Aggiornamento 2026-05-23, Guida Pratica TOP9 set7 2.248.25: Lex deve leggere anche le schede importate da `kb_top9_set7_parte1.json` e `kb_top9_set7_parte2.json`. Il knowledge base contiene 1.087 schede complessive, con 1.018 codici ufficiali depositabili e 69 guide interne non depositabili. Le 63 schede iper-dettagliate ricevute dall'utente sono controllate campo per campo: 0 perdite tra KB, servizio/API, UI e Lex, e 0 sostituzioni da profili automatici.

Per il set7 Lex deve usare `011001` e `170001` come codici ufficiali quando sono nel fascicolo; per `GUIDA_GARANZIA_VIZI_COSA_VENDUTA_140011`, `GUIDA_RESPONSABILITA_COSE_CUSTODIA_160021`, `GUIDA_DISTANZE_LEGALI_COSTRUZIONI_130011`, `GUIDA_SCIOGLIMENTO_SOCIETA_PERSONE_211001`, `GUIDA_TUTELA_MAGGIORE_GRAVE_HANDICAP_413051`, `GUIDA_RISOLUZIONE_MUTUO_DECADENZA_TERMINE_142001` e `GUIDA_OPPOSIZIONE_PRECETTO_199001` deve spiegare la pratica come guida interna e indicare che il deposito richiede un codice ministeriale ufficiale selezionato nel fascicolo.

Aggiornamento 2026-05-23, Guida Pratica TOP9 set6 2.248.19: Lex deve leggere anche le schede importate da `kb_top9_set6_parte1.json` e `kb_top9_set6_parte2.json`. Il knowledge base contiene 1.080 schede complessive, con 1.018 codici ufficiali depositabili e 62 guide interne non depositabili. Le 54 schede iper-dettagliate ricevute dall'utente sono controllate campo per campo: 0 perdite tra KB, servizio/API, UI e Lex, e 0 sostituzioni da profili automatici.

Aggiornamento 2026-05-23, ragionamento operativo Guida Pratica 2.248.19: `GuidaPraticaSource` deve passare a Lex un ragionamento da usare nelle risposte: separare guida interna e codice ministeriale, verificare presupposti e condizioni di procedibilità, preparare l'atto, presidiare allegati e termini, distinguere fatti del fascicolo, norme e limiti. Le voci specialistiche della scheda sono conoscenza conversazionale e devono restare interrogabili.

Aggiornamento 2026-05-23, Guida Pratica TOP9 set5 2.248.18: Lex deve leggere anche le schede importate da `kb_top9_set5_parte1.json` e `kb_top9_set5_parte2.json`. Il knowledge base contiene 1.072 schede complessive, con 1.018 codici ufficiali depositabili e 54 guide interne non depositabili. Le guide ricevute con codici ministeriali incoerenti o assenti restano alias interni con `codice_originale_ricevuto`, e non possono sostituire il codice oggetto PST/XSD del fascicolo o della busta.

Aggiornamento 2026-05-22, Guida Pratica facoltativa e loader fascicoli 2.248.11: Lex deve arricchirsi sempre in modo conversazionale con le fonti curate dello studio. La Guida Pratica collegata al fascicolo è conoscenza operativa interrogabile, non un blocco: il dettaglio React e `GuidaPraticaSource` leggono lo stesso fascicolo reale anche in fallback JSON legacy, e la UI espone `Uso facoltativo` per chiarire all'avvocato che può usare la guida quando serve.

Aggiornamento 2026-05-22, Guida Pratica facoltativa e TOP9 set2 2.248.10: la sorgente operativa `guida_pratica_pst_xsd` distingue oggetto pratica, oggetto guida e codice ministeriale. Quando codice e descrizione ministeriale coincidono, la scheda può essere collegata al fascicolo; quando non coincidono, la scheda resta guida interna facoltativa e non deve diventare codice deposito. Il fascicolo senza codice può ricevere una proposta da confermare, senza blocco operativo.

Aggiornamento 2026-05-22, Lex conversazionale e Guida Pratica 2.248.10: `GuidaPraticaSource` porta nel retrieval Lex l'intera scheda pratica curata, non solo il codice. Lex deve usare normativa, presupposti, adempimenti, atto, campi, allegati, avvertimenti, termini, atti collegati ed esiti per rispondere in modo conversazionale all'avvocato, con linguaggio operativo e senza rendere la guida un vincolo di deposito. Ogni nuovo contenuto pratico curato deve arricchire anche la conoscenza linguistica di Lex.

Aggiornamento 2026-05-22, Guida Pratica fascicolo e codici PST/XSD 2.248.9: la sorgente operativa `guida_pratica_pst_xsd` usa il knowledge base separato in `pct/data/legal_knowledge_base.full.json` e nei moduli `pct/data/legal_knowledge_base_modules/`. Per i codici ufficiali depositabili deve usare il catalogo PST/XSD ministeriale caricato nel prodotto; per gli alias interni deve indicare guida interna non depositabile e chiedere selezione del codice ministeriale corretto prima del deposito.

Audit obbligatorio: `scripts/validate_guida_pratica.py --require-official-curated --fail-on-generated` deve restare verde con 1.018/1.018 codici ufficiali curati e 0 mancanti. Il dettaglio fascicolo React mostra questa sorgente come Guida Pratica, con checklist, normativa, atto, allegati, adempimenti e stato operativo non bloccante.

Aggiornamento 2026-05-21, hotfix PEC UI/Lex 2.246.4: le PEC storiche della casella che non hanno ancora una riga persistita in `pec_audit.sqlite` ricevono un presidio provvisorio in `web.services.react_email_bridge`, marcato come `MIME originale da acquisire`. Lex deve considerare domande come `Che PEC di deposito devo controllare?` e `Quale atto risulta notificato, depositato o comunicato negli allegati?` consultazioni operative su `email_pec`, `pec_audit`, `email_ordinaria` e `messaggi`, non richieste di bozza o template. La risposta deve elencare PEC da controllare, fase deposito/notifica, allegati rilevanti, anomalie, domande guida e prossima acquisizione audit-grade.

Aggiornamento 2026-05-21, PEC audit-grade e notifiche giudiziarie 2.246.4: Lex conosce la sorgente `pec_audit` e gli strumenti `list_pec_audit_messages`, `get_pec_audit_message` e `get_pec_audit_for_email`. Per PEC con segnali PCT, L. 53/1994, Giudice di Pace, UNEP, PAT, PTT, SNT, PDP, pubblici elenchi, ricevute PEC o firme digitali l'agente deve leggere il controllo automatico, esporre confidence e motivazioni, distinguere MIME originale, dato estratto, inferenza normativa e lacuna, registrare o descrivere scadenze operative automatiche quando `deadline_proposal.auto_create=true`, ma non inviare, depositare o assumere termini legali conclusivi senza validazione dell'avvocato. Dopo un deposito PCT deve conoscere la sequenza attesa: accettazione PEC, avvenuta consegna, esito controlli deposito e accettazione/rifiuto deposito. Domande come `Quale atto risulta notificato, depositato o comunicato negli allegati?` sono lookup su PEC/email e audit, non ricerche nel catalogo template.

## Scopo

Questa mappa descrive le sorgenti operative reali che Lex AI puo' interrogare in IUSENTRA. Il principio di progetto e' semplice: Lex non legge file a caso, non usa dati finti e non deduce dati gestionali dal prompt. Ogni risposta su clienti, fascicoli, scadenze, agenda, preventivi, documenti, messaggi o altri dati riservati deve passare da tool deterministici, tenant corrente, permessi utente e audit.

Il layer operativo resta governato da feature flag, fail-closed in multi-studio e compatibile con Flask, App V2/React, JSON, SQLite e PostgreSQL dove gia' previsto. Dal 2026-05-15 e' attivo di default nel bounded workflow Lex, con opt-out esplicito per rollback.

Aggiornamento 2026-05-20, Lex Studio Reasoner conversazionale 2.245.63: la chat operativa ora risolve follow-up da collega sui riferimenti appena mostrati. La memoria conversazionale estrae solo link e identificativi interni già esposti in risposta (`/email/messaggio/...`, `/email-ordinaria/messaggio/...`, `/fascicoli/...`, documenti editor e cartelle cliente) e li converte in `active_context` verificabile per il turno successivo.

I casi coperti includono "e gli allegati?" dopo una PEC, "preparami una risposta" dopo una PEC, "chi è la controparte?" e "e le scadenze?" dopo un fascicolo, e "quali fascicoli ha?" dopo una scheda cliente. Lo scope fascicolo/cliente è vincolante: se il collegamento non è certo, Lex dichiara la lacuna e non usa risultati globali come surrogato. Le domande di bozza passano da `draft_communication`, che prima recupera la comunicazione interna e poi redige.

Aggiornamento 2026-05-20, Template Atti in chat unica 2.245.64: Lex usa ora il workflow deterministico `atto_da_template` per richieste come "crea atto di citazione", "usa il template diffida", "quali atti posso creare per decreto ingiuntivo?" e "crea la bozza nell'editor". La sorgente `TemplateAttiSource` legge solo modelli reali da `pct.compilatore_atti`, produce evidenze `template_atto` con authority `iusentra_template_atti`, trust `B` e riferimento verificato, e non inventa template assenti.

Il servizio `pct.template_atti_lex_service` risolve modello, cliente, fascicolo, parti, documenti e dati studio; usa `prefill_payload`, `validate_payload` e `render_compiled_act`; espone campi compilati, campi mancanti, fonti interne e azioni verificabili. `create_editor_draft` resta azione dispositiva confermata: senza conferma esplicita Lex propone il compilatore e la bozza editor come azione, ma non salva documenti.

La pratica web professionale usa `source_mode=pratica_professionale` nel gateway pubblico: può navigare risultati liberi su siti di studi legali e contenuti per avvocati per acquisire spunti di prassi, struttura e lessico. Tali risultati sono marcati `knowhow_professionale`, non sono fonti vincolanti, non alimentano pubblicazione automatica e non autorizzano Lex a contraddire l'avvocato. La correzione dell'avvocato richiede fonte primaria verificata con confidenza almeno 99%.

Il retrieval web libero tenta DuckDuckGo HTML, Google pubblico, Yahoo ed Ecosia, fermandosi al primo canale che restituisce risultati pubblici significativi. Nel merge RAG la pratica professionale resta separata: alimenta `professional_practice_sources`, conserva le regole d'uso nel metadata e non entra in `trusted_sources` né rende sufficiente l'evidence pack.

La fase linguaggio giuridico/date 2.245.63 normalizza le date visibili direttamente nella composizione operativa: PEC/email, scadenze, agenda, documenti, pagamenti, schede cliente/soggetto, privacy e timeline devono uscire come `17 maggio 2026` o `21 maggio 2026 alle 10:00`. La guardia qualità rifiuta date ISO tecniche nei workflow professionali e l'audit dedicato richiede almeno il 99% su cento turni.

Aggiornamento 2026-05-19, Lex Unified Chat operativa 2.245.61: `LexUnifiedChat` diventa il contratto unico della chat professionale. Ogni sezione può passare `active_context` con tipo contesto, fascicolo, cliente, PEC, documento e scope permessi; il bridge normalizza questi dati con `LexContextProvider` prima di interrogare Operational Knowledge.

Il payload risultante contiene `detected_intent`, `lex_structured_context`, `message_blocks`, `lex_actions` e `source_verification`. Il renderer mostra card PEC/email, allegati, fascicolo, cliente, documenti, scadenze, timeline, fatture/pagamenti e fonti interne. Le bozze non partono da sole: per "ultima PEC ricevuta" Lex consulta e cita la PEC; "Prepara bozza risposta" resta un'azione successiva.

Aggiornamento 2026-05-19, Lex Studio Reasoner fase 3 2.245.60: il bridge HTTP bounded porta il reasoner fino alla chat Lex con campi top-level `studio_reasoner`, `entity_map`, `fascicolo_timeline`, `rag_governato`, `reasoner_mode` e `operational_links`. Le UI possono aprire oggetti interni autorizzati senza rileggere path filesystem o introdurre prompt grezzi.

Aggiornamento 2026-05-19, Lex Studio Reasoner fase 2 2.245.59: i tool operativi arricchiscono le evidenze con `action_url` applicativi reali e il report `studio_reasoner` espone `entity_map` e `fascicolo_timeline`. PEC/email, allegati, fascicoli e documenti sono apribili dalla risposta quando esiste una route interna, senza path filesystem e dopo tenant/RBAC.

Aggiornamento 2026-05-19, Lex Studio Reasoner fase 1 2.245.58: `OperationalKnowledgeService` costruisce un piano governato `llm_rag_governato` e un report `studio_reasoner` per le risposte operative. Il report verifica solo fonti interne tenant-aware, registra fonti mancanti e lacune, esclude fonti legali/pubbliche e dichiara `no_legacy_aggregator=true`. Questa è una memoria di lavoro verificabile per Lex, non un dump grezzo dei dati studio.

Aggiornamento 2026-05-19, editor/dettatura/documenti caricati 2.245.57: le risposte documentali di Lex aprono l'editor professionale come azione primaria quando l'import nel fascicolo è disponibile; `Scarica Markdown` non è più proposto nel widget. La dettatura attende la prima trascrizione prima di avviare il timer di silenzio. I documenti caricati dall'avvocato entrano nel workflow `documento` quando la domanda chiede spiegazione, sintesi, analisi o punti importanti, mantenendo evidenze `user_attachment` citabili e tenant-aware.

Aggiornamento 2026-05-19, Lex contesto studio 2.245.55: aggiunto il profilo `studio_context_lookup` per richieste generali sul contesto operativo dello studio. Il router operativo espone una vista interna su clienti, fascicoli, agenda, scadenze, PEC/email, preventivi e conferimenti, senza usare fonti legali pubbliche e senza addestramento grezzo sui dati. `comunicazioni_lookup` ha precedenza sul drafting, così "ultima PEC ricevuta" legge le caselle tenant-aware invece di produrre una bozza.

Aggiornamento 2026-05-19, Web libero e documenti caricati 2.245.55: il bridge HTTP genera risposte dirette per `Web libero` con soli risultati pubblici non salvati (`web_libero`, `verified_reference=false`) e instrada gli allegati caricati al workflow `documento`. Le bozze generate da Lex riconoscono titoli `BOZZA — ...` e possono aprire l'editor professionale quando la route di import è disponibile.

Aggiornamento 2026-05-19, Fase 10 audit finale aggiornamenti legali: tutte le fonti `DEFAULT_SOURCE_ROWS` sono classificate dalla policy macchina prima di arrivare a Lex. Le fonti verdi alimentano pubblicazione guarded e RAG; le fonti RAG-only e gli archivi locali alimentano solo ricerca/contesto; le fonti in osservazione restano bloccate dalla pubblicazione; le fonti secondarie non ufficiali restano fuori perimetro e utilizzabili solo con Web libero manuale. Questo evita che una fonte ufficiale priva di classe venga trattata come materiale certo.

Aggiornamento 2026-05-19, Fase 11 regime controllato aggiornamenti legali: il comando `legal-updates-health-report --json` diventa il quadro di manutenzione ordinaria per fonti, coda, retry, scheduler, PDF/OCR, riferimenti, domande, review e pubblicazioni guarded. La dashboard admin espone gli stessi segnali di qualità. Lex non deve promuovere fonti in osservazione, RAG-only o non pubblicabili; i backfill ammessi sono solo mirati e senza pubblicazione automatica.

Aggiornamento 2026-05-19, Fase 11.5 buchi residui fonti: il comando `legal-updates-run-progressive --guarded-only` è l'unico ciclo CLI ammesso prima del popolamento produzione, con fonti verdi, budget, timeout e dry-run. `legal-updates-giurisprudenza-structured-canary --json` blocca le schede giurisprudenziali senza chiavi complete. `QSP50194` è raggiungibile come detail diretto e coperto da fixture/test, ma se manca nel DB corrente Lex deve dichiarare la lacuna invece di inventare la scheda. EUR-Lex resta RAG-only anche con CELEX riconosciuto se mancano le altre chiavi; OpenGA tabellare resta RAG-only.

Aggiornamento 2026-05-19, Lex Studio Database 2.245.54: `lex/retrieval/sources/studio_database.py` diventa il ponte unico tra Lex e Ricerca Studio. Il router lo carica tra le sorgenti locali per le richieste ordinarie e lo esclude completamente in modalità `Web libero`. La sorgente legge `GlobalSearchService.search_for_lex()`, conserva identità, URL applicativo e metadati, filtra i tipi legali già governati e produce evidenze `studio_db:*` per clienti, soggetti, fascicoli, documenti, agenda, scadenze, comunicazioni, PEC/email, depositi, preventivi, fatture e pagamenti.

Aggiornamento 2026-05-19, reindex comunicazioni 2.245.54: la Ricerca Studio riceve anche `GestioneMessaggi`, PEC ed email ordinaria tramite helper tenant-aware. Gli adapter indicizzano oggetto, mittente, destinatari, data, stato, metadati PCT e allegati; i path restano `MESSAGGI_DB`, `EMAIL_CASELLA_DB` ed `EMAIL_ORDINARIA_DB` del tenant corrente.

Aggiornamento 2026-05-17: il registro operativo non e' piu' solo una mappa di lettura. I template della console pianificazioni alimentano micro-agenti Lex interni che girano di notte o su comando (`lex-agenti-operativi`) e salvano `lex_operational_agents.json`. Ogni agente ispeziona solo archivi tenant-aware, non compie azioni dispositive e marca l'esito `Da verificare` quando mancano archivi, documenti indicizzati o fonti citabili. Il perimetro copre clienti/soggetti, agenda/scadenze, preventivi/parcelle/tariffario, PEC, posta ordinaria, fascicoli/documenti/timeline, editor normale/professionale con chat Lex, citazioni Cassazione, PCT, fatturazione/SDI, portale cliente, GDPR/antiriciclaggio, AI locale/RAG e integrazioni native.

Aggiornamento 2026-05-18: le domande operative reali sono diventate gate obbligatori. `Dammi la scheda cliente ...` deve restituire la scheda cliente con recapiti e fascicoli reali autorizzati; `Dammi la scheda soggetto ...` e `Quali sono le parti del fascicolo?` devono leggere soggetti, assistiti, controparti e ruoli processuali reali; `Qual è l'ultima PEC?` deve leggere la casella PEC tenant-aware senza filtro sul testo della domanda e mostrare oggetto, mittente, destinatari, data, cartella e numero allegati. Il bridge HTTP deve tenere queste letture nel workflow `operational_knowledge` anche quando il profilo le classifica come `pec_comunicazioni`. L'indicizzazione documentale deve inoltre dichiarare i file non letti: i `.pdf.p7m` leggibili vengono trattati come PDF interni o estratti tramite CAdES, i `.txt` vengono letti come testo puro e i `.eml` vengono indicizzati con oggetto, mittente, destinatari, data, corpo e allegati supportati; errori e formati non supportati arrivano alla pagina fascicolo come avvisi per-file. Le bozze di diffida/messa in mora devono uscire come documento leggibile anche quando il modello produce una riga piatta: il backend normalizza titolo, destinatario, oggetto, sezioni, chiusura e dati da completare prima della risposta e il click sul titolo/pulsante della bozza in chat salva il documento nel fascicolo e apre subito l'editor professionale.

Aggiornamento 2026-05-18, caso pilota fonti pubbliche: `Questione Penale Pendente del ricorso R.G. 9926/2026` è la prova obbligatoria prima di scalare il generatore corpus. Il layer operativo deve recuperare scheda Cassazione, allegato, OCR e discrepanza R.G., poi rispondere alla domanda dell'avvocato con sintesi, natura dell'atto, punto di diritto, motivi/censure, articoli, udienza, ricorrente/relatore, PDF, stato e limiti. Le domande sugli articoli possono attivare `web_libero`, che resta separato dalle fonti ufficiali e non viene promosso a corpus.

Aggiornamento 2026-05-18, regola attribuzione scheda/PDF: per `QSP50194` non va ripetuta la verifica del collegamento tra scheda e PDF. Il PDF resta ufficialmente collegato e citabile, ma Lex deve separare i dati della scheda `R.G. 9926/2026` dai dati letti nel PDF con numero interno `R.G. 9966/2026`. Le risposte e il futuro generatore corpus devono quindi registrare tre blocchi distinti: scheda, PDF collegato, nota R.G.; nessun OCR sporco o dato processuale del PDF deve essere fuso come fatto certo autonomo della scheda.

Aggiornamento 2026-05-18, test reale definitivo: l'utente ha confermato che la risposta alla sintesi della questione penale `R.G. 9926/2026` è corretta. Il percorso approvato è DB -> pagina ufficiale -> allegato -> OCR/PDF -> retrieval operativo -> risposta Lex -> test. Questa forma diventa baseline per il generatore corpus: sintesi unica, norme spiegate, PDF cliccabile, nota R.G. separata, nessun OCR grezzo e nessuna sezione ripetuta.

Aggiornamento 2026-05-18, tranche Cassazione prima del corpus: il backfill delle evidenze Cassazione produce ora report qualità per documento con pagina, PDF/allegato, hash, OCR/testo, norme estratte, riferimenti R.G., discrepanze, link cliccabile, stato pronto/non pronto e `question_matrix` con le domande da avvocato. Il download allegati riusa prima i PDF già presenti nello storage server (`/data/intelligence/downloads`, `/data/fonti_ufficiali`, `/data/tenants` o directory configurate) e il generatore corpus filtra solo schede documentali Cassazione, escludendo pagine generiche del sito.

Aggiornamento 2026-05-18, destinazioni delle fonti pronte: quando una fonte Cassazione o giurisprudenziale supera il controllo qualità, il risultato non deve restare nel job o nel corpus. Deve alimentare tre superfici utente: Lex Chat AI per le risposte, `/ricerca-legale` per la ricerca/scheda operativa e Archivio Giurisprudenza per la consultazione delle fonti giurisprudenziali.

Aggiornamento 2026-05-18, pagina Cassazione `ultime_sent_ord_e_questioni`: la fonte è una pagina indice e va navigata fino alle pagine Civile/Penale prima di acquisire le schede. Sono valide solo schede `*_dettaglio.page?contentId=...`; pagine privacy, supporto, preferenze e navigazione non entrano nel corpus. Le domande da avvocato nascono dal testo PDF/OCR letto: articoli e riferimenti normativi vanno estratti ed esposti, PDF e R.G. diventano controlli espliciti, e `web_libero` resta solo integrazione della singola domanda sugli articoli senza salvataggio DB.

Aggiornamento 2026-05-18, isolamento reale `Web libero`: quando l'avvocato attiva il flag manuale, Lex non deve fondere il risultato con contesto studio, fascicolo, template atti, impostazioni o fonti interne già disponibili. Il contesto bounded viene costruito con sole fonti web libere della singola richiesta; `saved_to_db=false`, `verified_reference=false`, nessun avviso visibile e risposta sempre in italiano.

Aggiornamento 2026-05-18, `Web libero` chat Lex: quando il flag manuale è attivo, il router deve usare solo la ricerca web libera della singola richiesta, senza fonti DB/fascicolo come contesto di risposta, senza allowlist ufficiale, senza blocco da fonte autorizzata e senza warning visibili. I risultati restano `web_libero`, `verified_reference=false`, `saved_to_db=false`; controllo e responsabilità professionale spettano all'avvocato.

Aggiornamento 2026-05-18, fonti aggiornamenti legali 2.245.40: `LegalUpdateRepository.search_lex_sources()` restituisce anche riferimenti normativi, riferimenti R.G., domande contestuali e stato allegato/PDF/OCR provenienti dalle evidenze web. Questi dati alimentano Ricerca Legale e Lex senza duplicare contesto operativo e contenuto, e senza promuovere le fonti `web_libero` nel corpus ufficiale.

Aggiornamento 2026-05-19, fonti aggiornamenti legali 2.245.41: il registro capability fonte per fonte rende esplicito se una sorgente alimenta normativa, prassi, giurisprudenza, news, RAG-only o fuori perimetro. I parser deterministici per HTML, feed, CKAN/OpenGA, Cassazione e autorità indipendenti salvano testo dettaglio, allegati candidati, ragioni di scarto e destinazione; Lex usa questi segnali nel corpus ufficiale e nel ranking, mentre Web libero resta separato e manuale.

Aggiornamento 2026-05-19, strumenti sicuri fonti 2.245.42: prima di qualsiasi popolamento esteso, una fonte passa da `legal-updates-canary` con limite obbligatorio, budget tempo, `--no-publish`, `--direct-only`, diagnostica salvabile e fixture offline. I backfill mirati separano allegati, OCR, riferimenti e domande contestuali, così Lex riceve testo pagina/PDF/OCR, riferimenti e domande senza import massivo live e senza promozione automatica nel corpus.

Aggiornamento 2026-05-19, correzione fonti gialle 2.245.44: la Fase 3 post-canary porta Gazzetta Ufficiale a verde leggendo i PDF già normalizzati anche sugli invariati; ANAC e Garante rimuovono allegati fittizi e restano verdi quando il testo ufficiale HTML è sufficiente; PST Giustizia download resta `RAG-only` tecnico non pubblicabile; OpenGA tabellare resta `RAG-only`, mentre eventuali PDF/documenti giurisprudenziali concreti vanno promossi solo con pilot separato.

Aggiornamento 2026-05-19, pilot guarded fonti 2.245.45: il primo pilot ha pubblicato 9 contenuti su `cassazione_ultime_sent_ord_questioni`, `inps_circolari` e `agcom_provvedimenti`, limitando la pubblicazione ai soli documenti letti dal canary corrente. Lex deve usare testo pagina, PDF/OCR e allegati ufficiali salvati; quando la domanda chiede PDF/allegato/documento, il risultato con `attachment_url` va ordinato prima della sola pagina. Le schede Cassazione senza corte/numero/anno completi restano RAG ufficiale e preparazione per Archivio Giurisprudenza, non voce strutturata. Le circolari INPS restano notizie/prassi verificate se non esiste una chiave normativa coerente.

Aggiornamento 2026-05-19, Fase 5 fonti verdi 2.245.46: il repository fonti ufficiali contiene ora 20 pubblicazioni guarded aggiuntive/riconfermate su Cassazione, INPS, AGCOM, Corte dei conti e Curia CGUE. Lex e Ricerca Legale devono interrogare questi contenuti con filtro fonte quando la domanda nomina la fonte o un identificativo specifico, soprattutto per cause Curia come `C-797/23` dove una query generica su `Sentenza della Corte` può favorire Corte dei conti. ANAC e Garante restano acquisizioni da verificare, non contenuti pubblicati. PST tecnico e OpenGA tabellare restano RAG-only e non vanno proposti come news.

Aggiornamento 2026-05-19, Fase 6 normativa e archivi base 2.245.47: Lex deve interrogare gli archivi Normattiva/Gazzetta locali prima dei fallback esterni quando la domanda è normativa. Le query sui codici fondamentali riconoscono codice e articolo e, se il DB non ha il chunk autonomo, leggono il raw ZIP Normattiva già presente senza inventare URL. Gazzetta viene deduplicata per documento. EUR-Lex resta fonte UE ufficiale `RAG-only` finché il parser CELEX non è stabilizzato; Studio Cataldi e Avvocato Andreani restano fuori dal corpus ufficiale.

Aggiornamento 2026-05-19, Fase 7 backfill mirato 2.245.48: gli aggiornamenti legali possono essere completati con `legal-updates-backfill-diagnostics --missing` singolo o multiplo, sempre con limite e `--no-publish`. La fase reale ha confermato 0 PDF/OCR mancanti nel perimetro, 14 evidenze aggiornate con 20 riferimenti aggiunti e nessuna domanda contestuale mancante. Lex e Ricerca Legale devono considerare aggiornato il contesto delle evidenze modificate, ma non devono pubblicare, promuovere RAG-only o inventare sintesi in assenza di testo fonte.

Aggiornamento 2026-05-19, Fase 8 scheduler progressivo 2.245.49: lo scheduler automatico degli aggiornamenti legali abilita solo `cassazione_ultime_sent_ord_questioni`, `inps_circolari`, `inps_messaggi` e `agcom_provvedimenti`, con budget 2 fonti, timeout 120 secondi, massimo 5 pubblicazioni guarded e 5 schede Cassazione ultime. ANAC, Garante, fonti tecniche, RAG-only e archivi Normattiva/Gazzetta fuori dal batch fonte restano esclusi dallo step 1; Lex può usarli come certezza solo se arrivano da archivi ufficiali verificati o da evidenze già validate, altrimenti lo stato resta da verificare.

Aggiornamento 2026-05-19, Fase 9 fonti verdi 2.245.50: Lex considera abilitate nel popolamento progressivo solo le fonti verdi `cassazione_ultime_sent_ord_questioni`, `corte_conti`, `curia_cgue_rss`, `inps_circolari`, `inps_messaggi`, `agcom_provvedimenti`, `anac_documenti`, `garante_privacy` e `gazzetta_ufficiale`. Le evidenze OpenGA, PST, Dati Normattiva, EUR-Lex e ISTAT restano RAG-only/no-publish; Normattiva e codici restano archivi locali. La fase ha pubblicato 14 documenti guarded e registrato 17 PDF/OCR, 340 riferimenti e 740 domande contestuali nei report fonte. Archivio Giurisprudenza non riceve schede strutturate senza chiavi complete.

## Regole di accesso

- Tenant: ricavato dal contesto Flask (`g.tenant`, `g.tenant_context_slug`, `g.data_paths`) o da contesto applicativo esplicito nei test.
- Utente: ricavato da `g.utente_corrente` o da contesto esplicito.
- Permessi: base `ai.usa`, piu' permesso dominio quando la sorgente contiene dati operativi riservati.
- Storage: usare solo repository/helper tenant-aware (`web.helpers`, `web.services.tenant_paths`, repository gia' esistenti).
- Privacy: non esporre path filesystem, segreti, token, credenziali o dati di tenant diversi.
- Web: vietato per dati cliente/studio; ammesso solo per fonti pubbliche se la policy Lex pubblica lo consente.

## Tabella sorgenti

| Sorgente | Moduli principali | Tipo dati | Chiave tenant/storage | Permessi minimi | API/repository disponibili | Stato Lex | Rischi | Test necessari |
|---|---|---|---|---|---|---|---|---|
| Clienti | `pct/clienti.py`, `web.helpers.get_clienti`, `web/services/react_clienti_bridge.py` | Anagrafiche, recapiti, documento identita', procedimenti collegati | `CLIENTI_DB`, `STUDIO_DB` | `ai.usa`, `clienti.leggi` | `GestioneClienti.get`, `tutti`, `cerca`, `get_by_codice_fiscale`, `get_by_partita_iva` | Integrato nel layer operativo: scheda cliente reale con recapiti/fascicoli | PII, ricerca ambigua, fallback tenant globale | lookup id, ricerca, scheda cliente, ambiguita', RBAC, tenant A/B |
| Soggetti e parti | `pct/soggetti.py`, `web.helpers.get_soggetti`, `lex/context/anagrafica_context.py` | Controparti, parti processuali, ruoli nel fascicolo | `SOGGETTI_DB`, `SOGGETTI_PARTI_DB` | `ai.usa`, `clienti.leggi` o `fascicoli.leggi` se legati a fascicolo | `GestioneSoggetti.get`, `tutti`, `cerca`, `parti_fascicolo`, `fascicoli_con_soggetto` | Integrato nel layer operativo: scheda soggetto reale e parti del fascicolo con ruoli | PII e legame a fascicoli non autorizzati | ricerca soggetti, parti fascicolo, negato senza permessi |
| Fascicoli | `pct/fascicoli.py`, `web.helpers.get_fascicoli`, `lex/context/fascicolo_context.py` | Pratiche, stato, ufficio, documenti, attivita', depositi | `FASCICOLI_DB`, `FASCICOLI_DOCS`, `FASCICOLI_ARCH` | `ai.usa`, `fascicoli.leggi` | `GestioneFascicoli.get`, `tutti`, `cerca`, `fascicoli_con_scadenze_imminenti` | Integrato ma non come registry unico | Path documenti, allegati, attivita' sensibili | get/search, documenti senza path, tenant isolation |
| Agenda | `pct/agenda.py`, `web.helpers.get_agenda`, `lex/context/agenda_context.py` | Appuntamenti, udienze, promemoria | `AGENDA_DB` | `ai.usa`, `agenda.leggi` | `Agenda.get`, `tutti`, `per_giorno`, `per_settimana`, `per_cliente`, `cerca` | Integrata nel retrieval | Date non normalizzate, eventi cliente sensibili | range settimana, cliente, permesso negato |
| Scadenziario | `pct/scadenziario.py`, `web.helpers.get_scadenziario`, `lex/context/scadenze_context.py` | Termini, calcoli, priorita', trace calcolo | `SCADENZIARIO_DB` | `ai.usa`, `scadenziario.leggi` | `GestioneScadenziario.get`, `tutte`, `imminenti`, `scadute`, `calcola_avanzata` | Integrato nel retrieval | Spiegazioni termine senza trace/fonti interne | scadenze fascicolo/cliente, settimana, perche' calcolo |
| Preventivi | `pct/preventivi.py`, `web.helpers.get_preventivi`, `lex/context/operational_context.py` | Preventivi, stati, voci, totali, piani pagamento | `PREVENTIVI_DB` | `ai.usa`, `fatturazione.leggi` | `get_preventivo`, `tutti_preventivi`, `preventivi_per_cliente`, `preventivi_per_fascicolo`, `select_best_preventivi_runtime` | Integrato parzialmente nel workflow economico | Importi inventati, collegamenti mancanti a cliente/fascicolo | get, cliente, fascicolo, assenza dati, no importi inventati |
| Conferimenti incarico | `pct/preventivi.py`, `web.helpers.get_preventivi` | Conferimenti, firma, compenso pattuito, collegamento preventivo | `PREVENTIVI_DB` | `ai.usa`, `fatturazione.leggi` | `get_conferimento`, `tutti_conferimenti`, `conferimenti_per_preventivo`, `conferimenti_per_cliente`, `conferimenti_per_fascicolo` | Parziale nel contesto economico | Stato firma non verificato, confusione con preventivo | get, preventivo collegato, fascicolo, gap se assente |
| Tariffario forense | `pct/tariffario.py`, `pct/motore_preventivo.py`, `pct/data/tariffario_dm147_2022.json` | Calcolo compensi, scaglioni, fasi, complessita' | Statico versionato nel repo + dati preventivo | `ai.usa`, `fatturazione.leggi` | `calcola_compenso`, cataloghi materie/gradi/fasi | Parziale nel workflow economico | Calcolo senza parametri, norma non citata come fonte pubblica | parametri completi, parametri mancanti, no stime inventate |
| Parcelle e fatturazione | `pct/fatturazione.py`, `web.helpers.get_fatturazione`, `web/services/react_fatturazione_bridge.py` | Parcelle, fatture, saldi, incassi | `FATTURAZIONE_DB` | `ai.usa`, `fatturazione.leggi` | `GestioneFatturazione.get`, `tutte`, `per_cliente`, `per_fascicolo`, `saldo_cliente`, `statistiche` | Parziale nel contesto economico | Importi sensibili, stato pagamento | cliente, fascicolo, saldo, RBAC |
| Attivita' e timesheet | `pct/timesheet.py`, `web.helpers.get_timesheet`, `pct/economic_dashboard.py` | Attivita' lavorate, ore, valore, stato fatturazione | `TIMESHEET_DB` | `ai.usa`, `fatturazione.leggi` | `GestioneTimesheet.get`, `tutte`, `per_cliente`, `per_fascicolo`, `riepilogo_cliente`, `riepilogo_fascicolo` | Da integrare | Attivita' non fatturate e valore economico sensibili | svolte non fatturate, cliente/fascicolo, permesso negato |
| Documenti fascicolo | `pct/fascicoli.py`, `pct/document_intelligence/*`, `lex/context/document_context.py`, `lex/tools/fascicolo_documents.py` | Metadati documenti, testo estratto, versioni, hash, chunk | `FASCICOLI_DOCS`, `FASCICOLI_DB`, `documenti_ai/` | `ai.usa`, `fascicoli.leggi` | `GestioneFascicoli`, `DocumentAIRepository`, `DocumentAIService.search_fascicolo_document` | Integrato con indice Lex e avvisi per-file; `.pdf.p7m` letto come PDF interno o payload CAdES, `.txt` come testo puro, `.eml` con intestazioni/corpo/allegati supportati | Path file, testo non estratto, documenti non pronti | elenco senza path, search citabile, hash/versione, p7m leggibile, txt/eml leggibili, avvisi file non letti |
| Messaggi, PEC, email ordinaria | `pct/messaggi.py`, `pct/email_client.py`, `web/services/mailbox_sync_runtime.py`, `web/services/react_email_bridge.py` | Messaggi inviati, inbox PEC, posta ordinaria, allegati | `MESSAGGI_DB`, `EMAIL_CASELLA_DB`, `EMAIL_ORDINARIA_DB` | `ai.usa`, `messaggi.leggi` | `GestioneMessaggi`, `GestioneEmailRicevute.tutte`, `get` | Integrato nel layer operativo: ultima PEC/email e inventario comunicazioni | Segreti SMTP/IMAP, allegati, PII, fallback globale email | messaggi cliente/fascicolo, ultima PEC, no segreti/path, tenant fail-closed |
| PEC audit-grade | `pct/pec_pipeline.py`, `web/blueprints/pec_pipeline_api.py`, `web/services/react_email_bridge.py`, `lex/operational_knowledge/tools.py` | MIME originale immutabile, parsed JSON versionato, allegati, firme, validation report, contesto normativo, linkage fascicolo, digest | `PEC_AUDIT_DB`, fallback tenant-aware accanto a `EMAIL_CASELLA_DB` | `ai.usa`, `messaggi.leggi`; `fascicoli.leggi` per collegamenti fascicolo | `PecAuditRepository`, `list_pec_audit_messages`, `get_pec_audit_message`, `get_pec_audit_for_email` | Integrato: controlli non bloccanti su PCT, L. 53/1994, Giudice di Pace, UNEP, PAT, PTT, SNT, PDP, pubblici elenchi, ricevute e firme | Dati giudiziari e termini processuali; inferenze normative da non trasformare in azioni automatiche | ingest sintetico 5 PEC, dedup, parser confidence, matrice semantica, Lex tools, quick actions non dispositive |
| Notifiche | `pct/notifications/*`, `web/services/notifications_runtime.py`, `web/services/topbar_operational.py` | Notifiche utente, preferenze, delivery | `NOTIFICATIONS_DB` | `ai.usa` e utente corrente | `NotificationRepository.list_notifications`, `NotificationService` | Da integrare | Notifiche di altri utenti/tenant | lista utente corrente, tenant A/B |
| Portali e telematico | `pct/pst_*`, `pct/pdp_*`, `web/services/pdp_penale_runtime.py`, `lex/context/telematico_context.py`, `lex/retrieval/sources/telematico.py` | Stato portali, checklist, depositi, import, esiti | `TELEMATICO_DB`, `PDP_PENALE_DB`, `PORTALE_DB`, `EMAIL_CASELLA_DB` | `ai.usa`, `telematico.leggi` | Servizi runtime telematici, contesto Lex telematico | Integrato nel workflow telematico | Credenziali, sessioni portale, azioni dispositive | solo read-only, niente depositi automatici, audit |
| Template atti | `pct/template_atti.py`, `pct/template_atti_repository.py`, `lex/tools/template_atti_tool.py` | Template, categorie, corpo, metadata editor | `TEMPLATE_ATTI_DB`, repository SQL opzionale | `ai.usa`, `fascicoli.leggi` | `GestioneTemplateAtti.tutti`, `get`, `select_best_templates` | Integrato parzialmente | Template scambiato per documento fascicolo reale | search, get, citazione come template |
| Editor Lex e chat redazionale | `lex/tools/editor_ai.py`, `docs/EDITOR_AI_FASCICOLO.md`, API `/api/v1/ui/fascicoli/<id>/editor-ai/*` | Bozza, documento corrente, proposte modifica, export DOCX/PDF | `FASCICOLI_DB`, `FASCICOLI_DOCS`, `TEMPLATE_ATTI_DB`, `LOCAL_AI_DB` | `ai.usa`, `fascicoli.leggi` | `collect_fascicolo_context`, `generate_editor_draft`, `read_editor_document`, `propose_editor_edits`, `export_editor_document` | Governato da agente `redazione_atti_editor` | Modifiche non confermate, fonti non verificate, documenti non indicizzati | proposta pending, niente applicazione automatica, citazioni verificate |
| Citazioni Cassazione verificate | `pct/giurisprudenza.py`, `pct/legal_update_pipeline.py`, `lex/retrieval/official_web.py` | Massime, sentenze, ordinanze, riferimenti numerici | `GIURISPRUDENZA_DB`, `LEGAL_INTELLIGENCE_DB`, archivi ufficiali | `ai.usa` | ricerca fonti ufficiali, legal update repository, corpus giurisprudenza | Governato da agente `giurisprudenza_cassazione` | Numero/data/sezione inventati o non riscontrati | riferimento esatto, testo/estratto, stato `Da verificare` se manca riscontro |
| Legal intelligence | `pct/legal_intelligence.py`, `web/helpers.get_legal_intelligence`, `lex/retrieval/sources/legal_intelligence.py` | Fonti ufficiali, motori, alert, trace, dashboard | `LEGAL_INTELLIGENCE_DB`, `NORMATIVE_TABLES_DB` | `ai.usa` | `GestioneLegalIntelligence.catalogo_fonti`, `catalogo_motori`, `recent_alerts`, `build_dashboard_snapshot` | Integrata come sorgente legale | Fonte pubblica non equivalente a diritto vincolante | alert, fonte, distinzione pubblico/operativo |
| Update intelligence | `pct/legal_update_pipeline.py`, `pct/legal_update_repository.py`, `lex/retrieval/sources/legal_updates.py` | News normative, review queue, fonti, analisi | Derivato da `LEGAL_INTELLIGENCE_DB`, SQLite/PostgreSQL | `ai.usa` | `LegalUpdateRepository.search_lex_sources`, `list_news`, `list_published_*` | Integrata nel retrieval legale | Web live non autorizzato, update non revisionati | search locale, no network, stato review |
| Fonti ufficiali Legal Source Engine | `lex/legal_sources/*`, `docs/lex_ai_legal_source_engine*.md` | Normattiva, Gazzetta, giurisprudenza, prassi, fonti UE/CEDU | `data/legal_sources`, `indexes/legal_sources`, `artifacts/legal_sources` ignorati | `ai.usa`; rete off salvo flag esplicito | `LegalSourceTools`, `LegalSourceRetriever`, adapter registrati | Integrata come motore nativo locale | Nessuna citazione inventata, rete off default | search fixture/indice locale, citation policy |
| Web libero chat Lex | `lex/retrieval/official_web.py`, `lex/retrieval/sources/official_web.py`, `lex/operational_knowledge/tools.py` | Risultati pubblici non necessariamente ufficiali | Nessuno storage tenant, singola richiesta | `ai.usa` | `search_free_public_web` | Libero quando l'avvocato attiva il flag: nessuna allowlist ufficiale, nessun DB/corpus, nessun warning visibile | Confusione tra risultato web e fonte ufficiale | source_type `web_libero`, `verified_reference=false`, `saved_to_db=false`, nessuna promozione automatica |
| Audit | `pct/auth.py`, `audit/*`, `web/services/audit_surface.py`, `lex/telemetry/audit.py` | Eventi utente, azioni, esiti, AI trace | `AUDIT_DB`, `STUDIO_DB` | `ai.usa`, `ai.audit` per lettura; scrittura audit sempre interna | `GestioneUtenti.registra_evento`, `audit_log` | Telemetria Lex esistente, da estendere per query operative | PII nei dettagli, leak domanda integrale se sensibile | evento generato, esito negato, dettagli minimizzati |

## Stato integrazione Lex attuale

- `lex/context/builder.py` carica gia' sezioni strutturate per studio, agenda, scadenziario, economico, fascicolo, documenti e anagrafica.
- `lex/retrieval/source_router.py` instrada workflow operativi e legali verso source adapter distinti e carica `StudioDatabaseSource` come indice operativo interno governato, escluso solo in `Web libero`.
- `lex/tools/studio_data_gateway.py` offre lookup cliente/fascicolo, ma e' parziale, usa fallback tenant poco severi fuori da Flask e non copre tutte le aree operative.
- `lex/formatting/answer_builder.py` ha un percorso `studio_data_lookup`, ma non espone un registry unico, non registra audit operativo completo e non restituisce sempre fonti interne strutturate.
- `lex/legal_sources/*` fornisce il Legal Source Engine nativo per fonti ufficiali, con rete disabilitata di default.

## Implementazione introdotta

Il layer `lex/operational_knowledge/` e' il punto unico governato per:

1. Registry delle sorgenti operative.
2. Permission guard centralizzato.
3. Query router deterministico.
4. Tool interni per dati strutturati.
5. Retrieval documentale citabile quando disponibile.
6. Response composer con fonti, limiti, confidence e coverage gaps.
7. Audit degli accessi e dei blocchi.
8. Feature flag default-on con rollback esplicito.
9. `LexStudioReasoner` con piano `llm_rag_governato`, verifica fonti interne, lacune e policy RAG senza aggregatori legacy.

Integrazioni runtime:

- `lex/http_bounded_bridge.py` prova il layer operativo solo quando non ci sono allegati e `LEX_OPERATIONAL_KNOWLEDGE_ENABLED` non e' spento esplicitamente; in caso di rifiuto o errore controllato ricade sul bounded workflow esistente.
- `lex/tools/registry.py` registra `operational_knowledge` come tool interno, senza endpoint pubblico nuovo.
- Le risposte operative espongono `workflow=operational_knowledge`, `provider=deterministic`, `coverage_gaps`, `permissions_applied`, `operational_objects` e `audit_event_id`.
- Le domande dispositive come invio PEC, deposito, firma, pagamento o cancellazione vengono bloccate e trasformate in richiesta di consultazione/revisione.

## Prompt verso il modello locale (2.435.0)

- I dati operativi dello studio arrivano al modello solo nei workflow che li
  riguardano, come estratto compatto (`lex/providers/prompt_budget.py`,
  `compact_studio_context`), mai nei workflow giuridici e mai con codici
  fiscali, partite IVA o IBAN.
- Formato fisso del messaggio: `Domanda` / `Dati dello studio` (facoltativo) /
  `Fonti` numerate; parametri di generazione unici in `lex/settings.py`.

## Test prioritari

- Default on: query cliente/fascicolo/scadenze/preventivi usano repository reali.
- Opt-out flag off: Lex non attiva il nuovo layer.
- Tenant A/B: dati non condivisi.
- RBAC: negato senza `ai.usa` o permesso dominio.
- Privacy: nessun path, token, password o segreto in output.
- Dati assenti: risposta prudente con coverage gap.
- Dati ambigui: richiesta di restringimento.
- Web: mai usato per dati cliente/studio.
- Audit: evento `lex.operational.query` o `lex.operational.blocked` generato.
- Documenti: chunk/testo solo se indicizzato e citabile.

## 07/10/2026 — EmbeddingGemma 2 locale, candidatura ancora aperta

Richiesta utente: sostituzione soltanto con elaborazione sul medesimo host.
Il candidato testuale float32 768D usa revisione pubblica fissata, prefissi
query/documento, servizio Docker isolato e indici separati dal precedente.
Non cambia OCR, chat, guardie legali o flussi dispositivo/firma/PEC.
Il retrieval RAG restituisce il segmento migliore per chunk e combina FTS
sull'identità originaria; testo completo, pagina e provenienza restano in SQL.
Cache numerica float32 derivata, ricostruibile da vettori già verificati senza
rileggere i documenti. Quantizzazione dei pesi respinta: 11/12 contro 12/12.
Migrazione straordinaria a lotti con backup e checkpoint su due copie locali:
626 e 790 chunk terminati, negativi motivati conservati. Non è una promozione
di tutte le fonti a prova: CID/binario e riferimenti a casi assenti restano
problemi espliciti. Servono qualità/provenienza, confronto sul volume reale,
indice Normattiva, UI reale e rilascio coerente prima dell'attivazione.
Dettagli verificati e limiti: deploy/embeddinggemma2/README.md e
artifacts/react-migration/pytest-open-issues.md. Il modello operativo precedente
resta attivo; nessuna API esterna riceve documenti dello studio.

- **Diagnosi Consulta 07/10/2026**: timeout della verifica a 15 minuti sul commit 97959fa, con Lex v2 e Normattiva verificati. Aggiunta diagnosi separata in sola lettura di processo, conteggi e download; completamento dei tre corpus ancora da accertare.

- **Consulta completata, correzione attesa 07/10/2026**: diagnosi server conferma 3/3 corpus completi, 22.398 pronunce ciascuno e 46.577 massime lette; import effettivo 1.254,1 secondi. Attesa post-deploy portata da 15 a 30 minuti con conteggi intermedi, mantenendo obbligatorio il marcatore di import completo su tutti i corpus.

## 13/10/2026 — Acquisizione XML Normattiva, candidata 2.437.23

Il download ufficiale restituiva HTML anziché XML e le 13 fonti fallivano con errore di parsing. Il comando esistente conserva ora in memoria la sessione pubblica tra risoluzione dell’atto e download AKN, senza credenziali o documenti degli studi. Restano invariati allowlist, limiti, controllo XML, identità FRBRWork e impronte.

Prova con il comando nativo: 13/13 XML acquisiti e validati. Workflow GitHub 38466034723 riuscito sul codice ba2ed8f285; artefatti recuperati, tutte le impronte concordanti. Nessuna importazione delle fonti sul server, nessuna modifica a Lex, indici o dati degli studi. Versione finale, CI e deploy ancora da verificare; incarichi generali aperti.

## 15/10/2026 — Candidata 2.437.43, catalogo puntuale e prove pertinenti

La seconda lettura del catalogo usa il testo SQL della sola fonte selezionata tramite tenant, fascicolo, document_ai_id, versione e impronta correnti; non carica i testi degli altri documenti. Il modello resta nel motore locale esistente. Sul PC il solo hostname configurato è host.docker.internal; nessun testo dello studio viene inviato a servizi esterni e EmbeddingGemma 300M resta invariato.

Una frase presente può essere estranea alla natura proposta: i riscontri necessari già dichiarati dalle regole del catalogo vengono ora verificati anche per la proposta Lex. Citazione e natura hanno esiti distinti nella provenienza; una mancanza non viene descritta falsamente come citazione assente. La guardia non dimostra da sola ogni possibile classificazione semantica e non rende automatici gli effetti del documento.

Conferme manuali, nuove revisioni della catalogazione o fonte non più corrente impediscono l'applicazione tardiva tramite controllo SQL atomico nello stesso savepoint. Lo scarto è auditato, senza riportare la decisione umana a proposta. La UI consente Rileggi categoria sul singolo documento tramite la pipeline esistente, solo con permesso di scrittura; nessuna nuova estrazione OCR, indicizzazione generale o lettura di altri testi.

Riproduzioni negative iniziali e guardie native SQLite/PostgreSQL; 78 test estesi positivi e 11 casi finali pertinenti dopo la guardia RBAC, gruppi sovrapposti non sommabili. Gate locale 28/28; il primo passaggio aveva segnalato soltanto l'inventario test da rigenerare. Verifica reale del recupero D8EA2D0A, confronto della persistenza, responsive, CI e deploy ancora necessari. Candidata isolata, copia ufficiale e produzione restano 2.437.42. Nessuna modifica ai dati reali, nessuna riconvalida massiva, nessun cambiamento dei flussi congelati.

15/10/2026 — Collaudo43 in corso: ripresa delle due fonti sintetiche senza modificare testo, impronta o versione; proposta precedente conservata nell'audit. La prova nella scheda attiva10 ha richiesto di aumentare a44px i target touch del catalogo su mobile/tablet. Il deploy del primo commit43 è stato annullato prima di SSH; produzione42 invariata. Copertura critica940c617152 identica alla baseline accettata42:27598/33996,81,1801388%,dodici shard e ambiente omogenei. Correzione touch con28gate locali positivi; resta da accettare e rilasciare il nuovo commit. Nessuna estensione di questi risultati alla copertura globale dell'applicativo.
15/10/2026, ore 16:39 — Ultima guardia43 prima della nuova build: riprodotta su entrambi i backend la sovrascrittura di una catalogazione concorrente con updated_at identico (timestamp nativo al secondo). Aggiunto confronto dell'intera assegnazione originale dopo l'UPDATE condizionale che acquisisce il lock e prima della scrittura nello stesso savepoint. Nessuna modifica dello schema, delle date storiche o dei salvataggi senza guardia. Runtime Lex passa lo snapshot letto prima del modello. Due test negativi iniziali, poi37test pertinenti positivi su SQLite/PostgreSQL, senza skip; include15casi del nuovo file. Ruff e documenti test positivi. Il percorso aggiuntivo è solo applicazione asincrona del risultato, non consultazione. CSS touch già verificato dai28gate locali; la prova finale sulle tre dimensioni e sul nuovo SHA resta da eseguire. Produzione42 e deploy43iniziale annullato prima di SSH.

## 15 ottobre 2026 — Firecrawl tramite metodo REA, incarico aperto

Direttiva utente: usare REA per analizzare le capacità di Firecrawl utili a Lex Web quando mancano informazioni pubbliche. Eseguite due analisi statiche reali con rea-agents 6.5.0 sul codice pubblico fissato a b24ee937fe86cc812af013a7930b85e8e9cbe6cf. Ricostruzione, evidenze, limiti, percorsi esistenti e prove ancora necessarie: `artifacts/data-flow/lex-web-firecrawl-rea-20261015.md`. Nessuna integrazione runtime, acquisizione dello studio, configurazione MCP o installazione di servizi Firecrawl effettuata. Non confondere l'indagine con una funzione rilasciata. Riutilizzare regia e recuperatori esistenti; preservare Web libero, provenienza, limiti e distinzione dalle fonti ufficiali. Nessun dato privato a servizi esterni. Restano confronto su fonti reali, scelta dell'implementazione, sicurezza, accettazione 8080 e rilascio.

Candidata45,15ottobre2026: acquisizione e confronto nativi dei contenuti pubblici implementati, guardie tecniche e prova effettiva del provider locale eseguite; nessuna promozione a fonte normativa verificata e nessun dato studio nei canali pubblici. UI e rilascio ancora da accettare. Registro completo: artifacts/data-flow/lex-web-firecrawl-rea-20261015.md.


## 16 ottobre 2026 — Rilascio 2.437.48 e prossimo intervento sugli indici

Rilasciato `33048d2d5a0db23165d1a6f1aae95b0709f909eb`: il percorso pubblico nativo riconosce gli URL espliciti anche con Web spento, separa la lettura letterale dal confronto e usa il V2 locale già configurato soltanto per il secondo. EmbeddingGemma 300M seleziona un lotto pertinente limitato; nessun modello EG2, servizio Firecrawl o dato dello studio nel canale pubblico. Selezione per frasi e sezione proprietaria, conservazione delle condizioni testuali e controllo di ambiti/mezzi estranei; inventario originale preservato. Questo non certifica universalmente la semantica delle parafrasi.

Prova reale su8080 e produzione selezionata: lettura dei due URL Andreani/Brocardi3,2s e1,6s; confronto civile80s e58s, due fonti, termine breve dalla notifica e lungo dalla pubblicazione, eccezione completa, nessun altro mezzo sviluppato. Bozza/focus/scroll preservati nella prova locale; erroreDNS esplicito e persistito, link originali aperti, responsive provato. 244guardie tecniche,89gate e aggregatore positivi; dodici shard candidata e dodici baseline47 omogenei,81,3169585%→81,3663338%,ambiente invariato. Deploy38847668274 positivo,9287file senza differenze locale/server, unicoiusentra-app healthy e pulizia nativa senza volumi/dati. Evidenze operative nei registri pytest e incarico permanente; dossier privato lex48-release-confirmed.json. Catalogo360 e qualità globale restano aperti; una voce di valutazione del sito resta tra gli estratti generici ed è registrata.

Intervento successivo ancora in analisi: il resolver Lex può passare a LIKE sull’archivio locale Normattiva da56.655.478.784byte privo diFTS, causando attesa e timeout. La biblioteca nativa codici_leggi.sqlite è già indicizzata; in produzione l’archivio generale4GB è anch’esso indicizzato e non va sostituito con una biblioteca più piccola. Riutilizzare i motori/indici e la procedura nativa, mantenendo identità semantiche dei chunk, origine, impronta, acquisizione e vigenza realmente attestata (`EDIZIONE_ACQUISITA` non significa vigente). Nessuna costruzione di indici, scansione generale o acquisizione nella richiesta; nessun cambiamento dei dati reali durante l’analisi. Va verificato il percorso ricerca→risultato→apertura della fonte e reso esplicito qualsiasi catalogo incompleto, senza collisioni degli ID fra archivi. Non è ancora una correzione implementata né accettata.


16/10/2026 — Candidata49, ricerca normativa indicizzata: riprodotti prima della modifica quattro fallimenti su cinque casi. Il percorso applicativo sceglie l’archivio generale se ha l’indice nativo; altrimenti consulta la biblioteca codici/leggi già indicizzata dichiarandone il perimetro. In assenza di un indice consultabile restituisce una diagnostica esplicita, senza scansioni LIKE, ZIP, JSONL o costruzione indici nella richiesta. Le ispezioni offline con db_path esplicito restano nella procedura esistente. Conservati identificatore semantico, impronta XML, acquisizione e stato EDIZIONE_ACQUISITA, senza attestare vigenza o copertura integrale. La cache normativa dipende dalla revisione dei soli due archivi e WAL; richieste dello studio e Web libero non ispezionano il catalogo. Diagnostica server non falsificabile dal payload e conservata negli esiti in cache. Dieci guardie nuove positive; gruppo retrieval/importer di22 casi e ricerca React36 casi positivi sul Python host. Necessari guardrail nel runtime nativo, immagine canonica, prova materiale8080 e nuovo ciclo GitHub/deploy. Runtime locale/produzione ancora48; incarichi generali aperti.


16/10/2026 — Prima candidata49 918e2d0dae NON accettata e non pushata. Immagine senza cache, pacchetti/Python identici alla48,9288sorgenti senza differenze, tre container healthy. La domanda sui termini ha attivato il calcolatore nativo (1,4s): non prova il retrieval modificato. La richiesta diretta dell’art.327 ha invece dichiarato il testo assente (2,6s), benché il lettore SQL nativo sulla biblioteca codici/leggi trovi513caratteri e statoEDIZIONE_ACQUISITA. Individuato il percorso verbatim risposta_certa→testi_ufficiali, alimentato dal solo percorso applicativo e non dal resolver del catalogo indicizzato. Prova negativa e screenshot conservati. Correzione in verifica: lo stesso selettore dei cataloghi viene attivato soltanto per una richiesta di articolo; calcoli e ispezioni esplicite mantengono il percorso esistente. Nessun indice costruito nella richiesta. Assenza di indice distinta da articolo non trovato nel catalogo consultato; perimetro biblioteca e vigenza non attestata visibili nel testo. Venti guardie host verbatim/catalogo e21guardie consultazione/HTTP pubblico positive; nuovo gruppo nativo in corso. Necessari seconda immagine e ripetizione materiale, prima di push, CI e deploy. Produzione48 invariata; nessuna chiusura dell’incarico.


16/10/2026 — Seconda candidata49 3b7ff9fcf1 ancora NON accettata e non pushata. Tre container healthy sullo stessoSHA,9288file senza differenze, Python e pacchetti identici alla48. Stessa richiesta verbatim ora mostra l’art.327: confronto materiale del blockquote visibile con il testo SQL,513caratteri identici; fonte ufficiale, edizione acquisita e perimetro biblioteca visibili. Il successivo quesito interpretativo esplicitamente limitato ai testi locali ha impiegato3minuti58secondi e ha incluso12evidenze, fra cui sentenze costituzionali non pertinenti. Il testo normativo è usato, ma il percorso non è accettato per pertinenza e tempi. Il trasporto SSE governato consegnava soltanto answer come token, perdendo warnings/fonti/politica esportazione del payload già prodotto. Bozza e focus preservati, ma scroll4334→5625: difetto registrato, non dichiarato positivo. ModelloV2:9b caricato suCPU,EmbeddingGemma300M invariato; non cambiati i parametri per coprire il difetto.
Guardie negative riproducono selezione di cataloghi estranei, perdita del payload e salto di scroll. Rifinitura in verifica: la sola richiesta esplicita di riferimento normativo esatto da testi/fonti locali attiva il produttore normativo già esistente e non inietta contesto studio; ricerche miste/giurisprudenziali e fascicoli/documenti collegati restano nei percorsi esistenti. Nessuna scansione o nuovo indice. Trasporto SSE del payload completo, memoria della sola risposta mostrata con campi delimitati (fonti/citazioni/avvisi/blocco export, senza prompt o contesto strutturato), ripristino e scroll coerenti anche per token ordinari. Link Normattiva costruito dal builder nativo, conservandoURN e identificativo semantico: il numero dell’articolo non è dedotto dalla chiave interna del chunk.43guardie host e testJS positivi; gruppo nativo esteso in corso. Il recupero recente/non pertinente degli altri cataloghi nelle ricerche più generali resta censito nel lavoro di qualità globale delle fonti, non viene dichiarato risolto da questo recinto esplicito. Restano nuova immagine, stesso collaudo reale, CI/copertura e deploy; produzione48 invariata.


16/10/2026 — Verifica aggiuntiva candidata49: lettura SQL in sola consultazione sul server conferma che il catalogo generale indicizzato non contiene art.327 c.p.c., mentre la biblioteca indicizzata restituisce513caratteri EDIZIONE_ACQUISITA. Il recupero puntuale consulta al massimo i due cataloghi esistenti, conserva i riferimenti esatti già trovati nel generale e integra soltanto quelli mancanti. Il lettore verbatim usa gli identificativi documento/articolo prodotti dall’indice, con verifica dell’atto; preservata la distinzione codice civile/preleggi. Nessuna enumerazione dell’archivio nella richiesta. Guardie native finali57positive in41,892s; gruppo precedente182positivo, sovrapposto e non sommabile. Produzione ancora48; nuova immagine, prova reale, CI e deploy ancora necessari.


16/10/2026 — Terza prova reale49 9e69f93a59: testo327 mostrato1,1s,513caratteri; domanda interpretativa111s contro238s,una sola evidenza pertinente contro12. Bozza e focus conservati; scroll3311→4135 ancora negativo. Intestazione erronea configurazione studio dovuta al contesto pagina, separata dal workflow normativo effettivo. Candidata non pushata. Correzione mirata: preservare scroll anche nel ridisegno delle fasi di attesa e disabilitare l’ancoraggio automatico sul solo contenitore della chat; intestazione derivata dal workflow normativo esplicito già risolto. ParametriV2 invariati. Restano nuovo runtime, collaudo e gate.


16/10/2026 — Ripresa esplicita dopo pausa. Avvio Docker Desktop ripristinato tramite stop/start ufficiale, senza modifiche a credenziali o volumi. Candidata2c6eeb9fcc: immagine senza cache, Python/pacchetti identici alla48,9288file senza differenze,app/OCR/scheduler healthy. Prova reale visibile1366×768: verbatim1,4s,513caratteri identici al testoSQL già verificato; analisiV2 suCPU132s,una evidenza pertinente,etichetta ricerca normativa locale. Durante il gesto manuale scroll224→162, poi posizione stabile162 prima e dopo l’esito,bozza/focus conservati. Limiti su vigenza e revisione conservati. Riapertura: fonti/avvisi presenti, ma intestazione e scheda affidabilità non ripristinate; difetto riprodotto dal testJS, correzione in verifica sul salvataggio dei soli campi di presentazione. Nessun prompt o contesto privato aggiunto alla cronologia. Necessaria nuova immagine e prova materiale della riapertura prima di push/CI/deploy. Produzione48 invariata.


16/10/2026 — Collaudo mobile candidata2c:375px senza overflow orizzontale,invio44px; espansa raggiunge fondo3759+251=4010. Nel passaggio da desktop flottante a telefono il riquadro lettura restava27px: difetto riprodotto, ora il resize aperto verso mobile attiva la vista espansa nativa senza salvare la preferenza desktop e preserva lettura/fondo. TestJS negativo prima della correzione della cronologia, poi positivo per intestazione,affidabilità,fonti,avvisi,blocco esportazione e assenza di contesto privato.11guardie native widget positive. Nuova immagine e ripetizione materiale ancora necessarie; nessun push49/deploy.


16/10/2026 — Prova5d59842197:105s per l’analisi,una evidenza; scroll2093 invariato,bozza/focus conservati. Riapertura conserva ora intestazione ricerca normativa locale,affidabilità22%,fonte e avvisi. Resta censito nella qualità generale il dubbio interpretativo aggiunto dal modello; nessuna certificazione semantica universale o vigenza attestata. Tempi osservati non equivalgono a benchmark globale,anche per addestramento utente parallelo,che non viene toccato. Telefono automatico:7883+251=8134,larghezza375 senza overflow,invio44. Secondo resize verso tablet ripristinava la preferenza desktop: correzione puntuale della stessa condizione,provata in diagnostica hot sulla8080,dopo backupJS,con sequenza805→375→805 e area lettura428→315→428px. Tale diagnostica hot non è accettazione dell’immagine immutabile; richiesta nuova buildsenza cache e ripetizione finale. Nessun push49/deploy.

## 16/10/2026 — Interrogazioni operative SQL, sviluppo non ancora rilasciato

Il percorso PEC semplice identifica dominio, data civile italiana, direzione e cartella prima del contesto esteso. Dopo autorizzazione consulta una pagina del repository SQL proprietario, senza cataloghi di altri domini, manager MIME, importazioni, OCR o modello AI. Le domande per cliente/contenuto/allegati conservano il loro percorso specifico; non si eliminano filtri per farle rientrare nella nuova selezione.

Stato della prova: guardrail nativi su SQLite e PostgreSQL positivi, con date equivalenti, confini di giorno, permessi, due studi, sorgente cambiata, rollback, retry finito, backup SQLite e ripresa del cursore. Paginazione firmata con studio/utente/scadenza e filtri assoluti; un token non autorizza l'accesso e RBAC viene ripetuto a ogni pagina. Zero risultati, data mancante e consultazione fallita restano distinti. Nessuna modifica ad addestramento, EmbeddingGemma300M o flusso firma/deposito/invio PEC.

La proiezione è derivata: i messaggi SQL restano fonte primaria. Scritture native aggiornano fonte e indice nella medesima transazione; gli altri cambiamenti producono eventi puntuali nell'outbox esistente, senza una coda parallela. Migrazione separata, con backup nativo verificato, hash, autore e cursore SQL persistente; nessuna preparazione dello schema in una domanda. Il worker tratta soltanto consegne pendenti, con massimo cinque tentativi e causa conservata.

Runtime attivo ancora41375ed64f/2.437.49. Restano aperti gli altri domini richiesti (Agenda, Scadenziario, depositi e notificazioni), collaudo reale visibile8080, gate, commit/deploy e pulizia della nuova tranche. Il pannello browser ha restituito non visibile durante il tentativo odierno: nessuna accettazione visiva positiva dichiarata. Dettagli, difetti trovati e riprove: docs/LEX_STUDIO_QUERY_ACCEPTANCE.md.


## 23/10/2026 — Ricerca OpenGA progressiva, candidato in verifica

La ricerca approfondita richiede prima la stessa ricerca lessicale autenticata e
mostra immediatamente il suo esito. Il riordino approfondito viene richiesto solo
dopo una risposta rapida valida e su scelta iniziale esplicita dell'avvocato.
La lista approfondita pronta viene annunciata, senza sostituire quella visibile:
il passaggio avviene soltanto con un comando esplicito, con ritorno alla rapida.
Errori del secondo canale conservano la prima lista e sono dichiarati; uscita
dalla pagina annulla la richiesta browser. Nessuna cache di query o dato di studio
e nessuna modifica a fonti, indice, permessi o capacità probatoria metadata_only.
Il pool operativo resta 100: 40 e 30 sono varianti da misurare su CPU server prima
di qualsiasi promozione. Il banco server di 30 casi è ora banco di regressione;
la conferma conclusiva richiede un ulteriore campione congelato prima dei risultati.
Stato: implementazione e accettazione in corso, nessuna nuova misura prestazionale.


### Contatori distinti di studio e archivio pubblico
Le schede fonti contano le schede interne con judgment_count, non i corpus
pubblici. La UI dichiara tale perimetro e carica separatamente il conteggio SQL
del catalogo OpenGA dal servizio privato sullo stesso host. Il conteggio remoto
non disponibile resta sconosciuto, mai trasformato in zero. L'inventario è
read-only, non avvia modelli, non legge fascicoli e non crea tabelle o database.
Gli archivi pubblici non vengono copiati nelle schede dello studio. L'apertura
del testo ufficiale resta da completare: il modulo pubblico riscontra la
decisione ma il documento ha fallito la prova browser; il client HTTP di ricerca
pubblica ha ricevuto 403. Nessun aggiramento, token trasferito o download massivo.

### Correzione leggibilità fonti (24 ottobre 2026)
La pagina legge i conteggi per fonte dal solo corpus SQLite dello studio corrente in modalità read-only, separati dalle schede manuali e dal catalogo OpenGA condiviso. Database assente o illeggibile significa conteggio sconosciuto, non zero. Nessuna aggregazione fra studi. Il pannello del risultato OpenGA espone gli estremi copiabili e il modulo ufficiale; non dichiara un collegamento diretto al documento, che resta non disponibile nel catalogo. Il documento specifico segnalato dall'utente è consultabile nel suo Chrome; il fallimento del browser integrato non dimostra indisponibilità della fonte.


### Procedura atti 2.449.1: contratto delle Fonti
lex.procedura_atti resta una libreria senza endpoint, UI, chiamate a modelli o persistenza.
Il chiamante deve fornire per ogni riferimento la provenienza: tipo (norma/decisione),
url (indirizzo ufficiale o archivio dichiarato), versione, acquisita_il (data reale
gg/mm/aaaa), sha256 del testo effettivo; per le decisioni anche testo_integrale: true.
Il controllo verifica struttura e impronta, non autentica il fornitore e non scarica
il documento. Acquisizione governata e approvazione dell'avvocato restano distinte.
Nessun valore sostitutivo viene generato per la provenienza mancante.
L'impronta comprende l'intero riferimento e la provenienza. La valutazione ricontrolla
scheda, fascicolo, Fonti e calcoli rispetto alla preparazione.
Gli spunti R6 metadata_only non vengono promossi a Fonti né inseriti nel messaggio di stesura.
Il catalogo dei requisiti degli atti resta provvisorio: occorre riscontro sulle norme vigenti
prima del collegamento operativo. Nessun esito automatico certifica correttezza giuridica.


### Lettura ufficiale OpenGA — 2.450.0
Ingresso autenticato: POST giurisprudenza/testo-ufficiale; polling GET per job.
Il browser fornisce soltanto relazione e risorsa con SHA. Il worker pubblico
risolve l'identità nel catalogo corrente in sola lettura. Nessun URL del browser
viene scaricato. Il processo web acquisisce il testo tramite trasporto limitato,
riscontra gli estremi e l'organo e conserva originale, sezioni, provenienza e SHA
nella coda LegalUpdateJobQueue, in un file derivato dal database del solo studio.
Le letture si deduplicano per relazione/risorsa/versione. I job non approvano
schede né modificano indice, catalogo o stato di verifica del corpus.
L'utente vede il documento solo dopo esito acquisito; altrimenti resta uno spunto.
Il testo pubblicato è distinto da motivazioni ricostruite: nessuna sintesi legale
viene inventata. La successiva approvazione della scheda resta dell'avvocato.
I metadati tecnici di rilascio non vengono esposti nel testo. Letture automatiche
non riuscite devono avere esito esplicito, mai falsa attestazione di acquisizione.

### Biblioteca e Fonti di stesura — 2.454.0 (integrazione in verifica)
Il coordinatore `redazione_lex_runtime.stesura` chiama prima
`biblioteca.ricerca_fonti.integra_fonti`, poi `stesura_blocchi.scrivi_blocchi`.
La ricerca fonde i candidati della biblioteca e delle schede; la scelta del modello
è vincolata agli identificatori ricevuti e viene completata dalla classifica.
`lettura_normativa_rag.completa_lettura_normativa` conserva il testo integrale
se entra nel limite, oppure registra la lettura non completata. Le norme senza
riscontro della versione e della provenienza non vengono certificate dal modello.

Le importazioni esplicite verificano SHA dei file fisici, identità congiunta,
partizione XML e intervallo di edizione. Le rettifiche dei soli metadati mantengono
originale, derivato tecnico e prova del corpo invariato; non producono una nuova
fonte ufficiale. La data di acquisizione proviene dalla ricevuta, mai dalla data
SQL di importazione. Il registro delle transitorie richiede approvazioni riferite
all'impronta della regola e riscontro fisico della fonte; non si creano approvazioni
professionali automatiche. I riferimenti storici rimossi restano consultabili
per ID e SHA e non diventano Fonti attive.

Le prove automatiche sono guardrail tecnici. Al momento di questo aggiornamento
restano da attestare integrazione finale dei dati, misura reale del 35B, prova
visibile sulla copia reale8080, CI e parità dopo deploy. Nessuna copertura giuridica
globale è dedotta dal conteggio dei file o degli articoli.
