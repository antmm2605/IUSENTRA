# Registro delle correzioni dalla verifica sul campo — app.iusentra.it, 31/10/2026

Giro in **sola lettura** dell'applicazione in produzione (utente amministratore dello studio, nessun salvataggio,
conferma, deposito o invio), per vedere come lavora davvero sui fascicoli e correggere ciò che sbaglia.
Nessun dato dei clienti: i fascicoli sono indicati con l'identificativo interno.

Strumenti: browser senza interfaccia (Playwright) con la sessione dell'utente e lettura delle stesse API delle
pagine (`/api/v1/ui/...`). Campione: Panoramica, Fascicoli, Scadenziario, Agenda, Casella PEC, Letture e
verifiche, Notifiche legali, fascicoli 916F1CAE, 9C089DF5, 58B19578, A8B49265.

**Versione in produzione al momento della verifica: 2.461.1.** Giro completo del pomeriggio (V18-V29): 94 pagine React su computer e telefono, 8 schede di fascicolo con tutte le schede interne, 40 PEC di sentenza lette alla fonte; solo lettura, scritture bloccate dal browser di prova. Le versioni 2.463-2.464 non erano state
distribuite (deploy del 29/10 fermo su un turno CI oltre il tempo).

## Registro dei punti

### 9 dicembre 2026 — Inventario Docker del deploy, candidata 2.490.37

La 2.490.36, commit `f3600ede360ddf8a3ff5d7aa19fe3fced65f39c4`, ha
superato i 132 controlli richiesti, il gate finale e i sei workflow di qualità.
Prove: [CI](https://github.com/antmm2605/IUSENTRA/actions/runs/48192067720)
e [Required Gates](https://github.com/antmm2605/IUSENTRA/actions/runs/48192067810).
Copertura critica accettata al 90,67144%, uguale alla 2.490.35, con baseline
rimisurata del 90,65239% e nessuna riga coperta persa.

Il [deploy](https://github.com/antmm2605/IUSENTRA/actions/runs/48192067819/job/147922202511)
si è fermato sull'inventario Docker prima del backup: il template di
`docker inspect` non era compatibile con il formatter della CLI. La ricevuta
attesta `cleanup_attempted: false`; la pulizia della cache non è stata tentata.
Il controllo immagini ha rimosso zero immagini e ne ha conservate tre.
Backup, build e distribuzione sono stati saltati: nessun rilascio della 2.490.36.

La candidata 2.490.37 corregge l'inventario dei container e il template della
cronologia Buildx. La suite dedicata supera 41 casi senza skip, con CLI
Docker e motore standard Go reali su dati sintetici; i formati precedenti
sono stati riprodotti in errore. Restano invariati i controlli preventivi
della manutenzione e le soglie del backup. L'integrata di manutenzione passa
126 test; i contratti CI ne passano 21, con i loro 146 statement coperti al
100%. Un nuovo step CI esegue la prova dei formatter con Docker e Go,
senza skip se gli strumenti mancano. Stato: correzione verificata localmente;
nuova CI, distribuzione e verifica sul daemon di produzione ancora da
riscontrare. Il verbale `VERIFICA_RICERCA_STUDIO_2026-12-08.md` conserva
ricevute, riferimenti e limiti.

### 9 dicembre 2026 — CI accettata, deploy fermo sullo spazio; candidata 2.490.36

Il commit `299abe14d4d000c6afd6dfd6afe8e19c7d7fd92c` (2.490.35) ha
superato i 132 controlli richiesti e il gate finale. Copertura critica
accettata: 90,67144%, baseline 90,65239%, zero righe coperte perse.
Prove: [CI](https://github.com/antmm2605/IUSENTRA/actions/runs/48180978472)
e [Required Gates](https://github.com/antmm2605/IUSENTRA/actions/runs/48180978570).
Il [deploy](https://github.com/antmm2605/IUSENTRA/actions/runs/48180978639/job/147883774693)
si è fermato prima della build per spazio insufficiente al backup:
20,455 GB liberi contro 31,675 GB richiesti. La distribuzione della nuova
release e la manutenzione successiva restano da verificare sul server.

La candidata 2.490.36 predispone il recupero della sola cache di build
inutilizzata sul daemon IUSENTRA identificato, prima del backup e dopo il
deploy. Restano invariati i requisiti del backup; archivi, volumi e immagini
non vengono usati da questa operazione per recuperare spazio. Nessun nuovo
aggiornamento delle dipendenze. Stato: nuova candidata da validare e
distribuire; dettagli nel verbale `VERIFICA_RICERCA_STUDIO_2026-12-08.md`.

### 8 dicembre 2026 — Completamento rilascio ricerca e manutenzione, candidata 2.490.35

La correzione di Ricerca Studio 2.490.34 è pubblicata su `main` nel commit
`753bd0cc5e4a27b9ba64f3f465498fcd2be64426`. Il seguito allinea cinque pin di
dipendenze segnalati dall'updater automatico e aggiunge una ricevuta della
manutenzione dopo il controllo reale della release sul server. L'audit
completo passa da 12 avvisi a zero senza modificare soglie o regole CI.
Gli esiti CI, deploy e pulizia del nuovo SHA devono essere riscontrati
separatamente: il codice della procedura non costituisce prova di esecuzione.
Restano esclusi gli archivi reali e le risorse tecniche non attribuite.

### 8 dicembre 2026 — Ricerca Studio, candidata 2.490.34

Il caso sintetico con 300 risultati privati altrui e un risultato consultabile
restituiva zero righe in FTS e LIKE. Il limite viene ora applicato ai candidati
ammessi; Lex anticipa anche i controlli del dominio rispetto alla paginazione.
Le regressioni sono in `tests/test_global_search.py`; il verbale riproducibile
è `VERIFICA_RICERCA_STUDIO_2026-12-08.md`. Stato alla preparazione:
verifiche automatiche positive, non verificato su macchina reale; CI e deploy
del nuovo commit da riscontrare. Nessun archivio reale usato o modificato.

### 16 novembre 2026 — Panoramica e Notizie utili, versione 2.489.32

Il profilo del processo web locale mostrava una lettura integrale dei fascicoli per Panoramica, due letture dell'indice dall'archivio per Notizie utili e una richiesta in attesa del calcolo di Panoramica. Le quattro richieste occupavano tutti i thread web durante l'accesso allo studio.

Il lavoro «Quadro studio» salva nello stesso risultato un indice con i soli campi consultati dalle due schermate. La Panoramica usa lo scadenziario corrente per le urgenze e mostra l'indisponibilità delle fonti mancanti. La richiesta usa la configurazione dello studio per scegliere il backend. Il grafo mirato collega il writer, il risultato salvato e i consumatori delle due API.

Prove automatiche superate con 42 test mirati e verifica dei contratti OpenAPI. Le due schermate sono state aperte dopo il login nella copia locale alle 13:25. La Panoramica mostrava il quadro parziale e Notizie utili ha completato il primo caricamento in circa 41 secondi. La preparazione del primo indice dei fascicoli in sola lettura era ancora in corso al controllo successivo. Caricamento completo e tempi a regime restano da verificare.

Lo stesso controllo locale ha rilevato 14 pubblicazioni del 16 novembre nell'archivio delle fonti ufficiali. La selezione delle sole schede verificate aveva 34 risultati validi e mostrava come data più recente l'11 novembre. Acquisizione e verifica delle schede hanno stati distinti nel registro.

La sincronizzazione della pagina ora legge i contatori con una connessione SQL consultiva. Il browser ritenta in silenzio gli errori transitori, accetta dalle altre schede soltanto revisioni confermate e mostra un avviso unico se il problema dura. La sessione scaduta ha un'azione dedicata. Superati 12 test del backend, 13 test JavaScript delle revisioni, controllo TypeScript e verifica di provenienza del bundle React. Nel browser autenticato della copia locale l'avviso ripetitivo era assente ai due controlli a distanza e l'endpoint delle revisioni risultava 200.

Stati: **corretto** = correzione fatta e provata con un test che riproduce il caso; **da verificare in
produzione** = da ricontrollare su app.iusentra.it dopo il deploy; **da fare** = non ancora corretto.

| N. | Problema visto in produzione | Correzione | Prova reale (test) | Stato |
|---|---|---|---|---|
| V1 | «PEC da leggere: 833 — oggi»: quasi tutte ricevute ed esiti già presidiati | il riquadro conta solo le PEC non aperte e non ancora prese in carico («PEC da esaminare») | `tests/test_dashboard_pec_da_esaminare.py` | corretto · da verificare in produzione |
| V2 | Panoramica letture «336 fermi, 0 da leggere» mentre solo 1.684 documenti su 12.404 sono letti dal motore corrente | stato «da aggiornare» per i fascicoli letti con un motore superato | `tests/test_letture_panoramica.py::test_un_fascicolo_letto_con_regole_superate_non_e_fermo` | corretto · da verificare in produzione |
| V3 | 277 fascicoli fermi alla lettura del 17/09/2026: le regole nuove non arrivano ai documenti già letti | rilettura notturna graduale (00-06, 2 fascicoli ogni 10 minuti) dai soli testi salvati, decisioni dell'avvocato conservate | `tests/test_rilettura_notturna_catena.py` (catena completa con PDF veri, 8,5 s), `tests/test_riletture_graduali.py`, `tests/test_archivio_letture_runtime.py::test_rilettura_superati_dai_testi_salvati_senza_riaprire_file` | corretto · da verificare in produzione (contatore «da aggiornare» che scende ogni notte) |
| V4 | 9C089DF5: tre voci per il termine 127-ter del 17/12/2026; 58B19578: due «Termine del 07/03/2027» | le scadenze automatiche dello stesso giorno e adempimento restano una voce (anche da copie diverse del provvedimento) | `tests/test_agenda_eventi_equivalenti.py::test_stesso_termine_da_due_copie_del_provvedimento_resta_una_scadenza`; nessun doppione nella prova V3 | corretto · da verificare in produzione |
| V5 | 916F1CAE: udienza del 24/11 ore 09:30 due volte (documenti + PEC) | regola unica dell'udienza equivalente in PEC, archivio, conferma proposte, PDP | `tests/test_agenda_eventi_equivalenti.py` | corretto · da verificare in produzione |
| V6 | Doppioni già presenti nei dati (V4, V5) | giro periodico che annulla con nota «Riunita a …» i soli doppioni automatici aperti (scadenze stesso giorno e adempimento, udienze stesso giorno e ora compatibile), conserva la voce più precisa e sposta i collegamenti; manuali e assegnate non si toccano (`pct/riunione_doppioni.py`) | `tests/test_riunione_doppioni.py` (casi di produzione: triplo 127-ter, doppio 07/03, udienza PEC+documenti) | corretto · da verificare in produzione |
| V7 | A8B49265: udienza in trattazione scritta intitolata «Opposizione alla trattazione scritta» e perentoria | il titolo spetta solo al termine di 5 giorni dalla comunicazione (art. 127-ter, comma 2, c.p.c.) | test esistenti dello scadenziario e dell'agenda | corretto · da verificare in produzione |
| V8 | Sentenze di Vicenza e Cosenza «da notificare» in fascicoli di Locri e Palmi | provvedimento di altro ufficio (dal nome del file) = precedente giurisprudenziale | `tests/test_agenda_eventi_equivalenti.py::test_sentenza_di_altro_ufficio_dal_nome_e_un_precedente`; prova V3 | corretto · da verificare in produzione |
| V9 | Ricorso e PEC di deposito classificati «Contributo unificato / pagamento»; ricevuta PEC come «Accettazione con beneficio d'inventario»; ricorso di lavoro come «Ricorso al TAR» | già corretto nelle versioni 2.463-2.464 non distribuite; versione del catalogo v32 per riclassificare | casi riprodotti con il risolutore attuale (esiti corretti) | corretto · **richiede il deploy** |
| V10 | A8B49265: fase «chiusa» con udienza futura il 14/04/2027, nessuna incoerenza | incoerenza dichiarata; testo «pratica definita» | `tests/test_fascicolo_lettura.py::test_fascicolo_chiuso_con_udienza_futura_e_incoerente` | corretto · da verificare in produzione |
| V11 | «Ricorso (originale notificato)» proposto come da notificare | dipende dalla rilettura (V3): la prova di notifica non era stata letta dal motore v7 | — | da verificare dopo V3 |
| V12 | Panoramica costruita in 3,7 s, di cui 2,0 s per la posta | — | — | **da fare** (punto 6 del piano) |
| V13 | 40-60% dei fatti respinti dal collaudo in tre fascicoli | Analisi in produzione del 01/11/2026 (workflow «Analisi dei fatti respinti dal collaudo», solo conteggi): studio principale 93.095 fatti in 316 fascicoli — verificati 38.625, plausibili 9.704, respinti 44.766 (48%). Dei respinti, 39.350 hanno come unico motivo la **riconvalida** (letture di versioni precedenti del motore che con le regole attuali non nascerebbero: chiusura automatica prevista dalla regola delle letture); i rifiuti per controlli veri sono circa 5.400 (orizzonte 4.802, pertinenza documentale 947, ufficio giudiziario 147, fonte non ancorata 6), cioè circa il 10% dei fatti delle regole attuali. La quota alta non misura la qualità della lettura di oggi. Campi con più rifiuti: data del provvedimento (17.162 su 34.263), termine (6.375 su 7.918), udienza (4.691 su 6.026) | `deploy/hetzner/analisi_fatti_respinti.py`, `tests/test_analisi_fatti_respinti.py` | analizzato; **da decidere**: escludere dai riepiloghi i respinti per sola riconvalida |
| V15 | A8B49265: liquidazione delle spese presa dalla sentenza di Vicenza (precedente) | regola unica dei precedenti (fatto letto o nome del file con altro ufficio) per notifiche, economia della sentenza e importi | `tests/test_rilettura_notturna_catena.py::test_precedente_di_altro_ufficio_fuori_da_notifiche_ed_economia` | corretto · da verificare in produzione |
| V16 | A8B49265: contributo «da registrare» con la ricevuta telematica nel fascicolo | per la ricevuta telematica XML senza ruolo né ufficio in contrasto, RG e ufficio si riscontrano se compaiono cliente o codice fiscale (`identita_ricevuta_prima_del_ruolo`); il riuso dello IUV resta segnalato | `tests/test_ricevuta_prima_del_ruolo.py` | corretto · da verificare in produzione (dopo la rilettura del fascicolo) |
| V14 | Versione in produzione 2.461.1 | deploy unico con tutti i controlli verdi | gate locale e CI | **da fare** |
| V17 | Lavoro presente solo sul PC dell'avvocato (copie WSL non pubblicate) | inventario in sola lettura dal PC; recuperati documenti «Codici e leggi», nota 2.458.1 e copia `openga-validazione` 2.461.2 (fusione a tre vie, impronta dell'archivio verificata); il resto era già in main in versione più recente | 144 test della copia passati dopo la fusione; gate locale | corretto · **richiede il deploy** |
| V18 | Deploy bloccato dal 29/10: la rimisura della copertura della versione accettata (2.461.1) supera 5 minuti nella parte 6; CodeQL segnala un'espressione regolare quadratica sul mittente | baseline con 10 minuti (la candidata resta a 5); scansione lineare dell'indirizzo | `tests/test_notifiche_ricevute.py::test_indirizzo_del_mittente_lineare_anche_su_intestazioni_costruite_ad_arte` | corretto · richiede il deploy (2.466.1) |
| V19 | Notifiche legali: 18 s per aprire l'elenco, che riallineava 50 presìdi dello studio a ogni consultazione | l'elenco è una sola lettura; il riallineamento avviene quando nel fascicolo entra un documento o una PEC, solo per i suoi presìdi (a evento, non a orario: indicazione dell'avvocato) | `tests/test_notification_presidia_reconcile_runtime.py` | corretto · richiede il deploy (2.467.0) |
| V20 | 31 proposte «Impugnazione sentenza - termine lungo» su 40 calcolate dalla ricezione della PEC (la comunicazione non fa decorrere il termine); il lettore delle date prendeva i precedenti citati nella sentenza allegata | per sentenze ed estinzioni: data dell'evento del registro, testo della comunicazione o timbro della sentenza con lo stesso numero; mai la ricezione, mai un precedente citato | `tests/test_pec_change_receipt.py`, `tests/test_termine_lungo_sentenza.py` (casi dalle PEC reali) | corretto · richiede il deploy (2.467.0): ordine delle fonti certe = data evento del registro → sentenza nel fascicolo telematico (PST) → testo della comunicazione → timbro della sentenza con lo stesso numero; senza fonte certa decide l'avvocato (avviso «data di deposito non certa»), e la bozza si corregge da sola quando arriva la copia dal portale (`tests/test_riconvalida_termine_lungo.py`). Simulazione sulle 40 bozze reali: 2 corrette (scadenza tardiva di un giorno: RG 806/2026 e 537/2026), 3 confermate, 35 da giudicare |
| V21 | Scheda fascicolo lenta (rimisurata): all'apertura 5 chiamate e dati in 0,7-1,8 s (le 25 chiamate contate prima venivano dal giro che apriva tutte le schede: le sezioni si caricano già a richiesta). Lente le singole schede quando si aprono: Lettura 10,4 s, Documenti 7,6 s, Provenienza AI 5,9 s; `time-tracking/links` circa 2 s su ogni pagina | — | rimisura del 31/10 senza clic (`apertura.js`) | in parte corretto (2.467.0): Documenti non rilegge né decifra i file non modificati per il controllo di firma (`tests/test_firma_documento_cache.py`); il timer della barra non legge due volte il fascicolo. Lettura (16-25 s alla prima apertura) preparata in sfondo alla fine della lettura del fascicolo, con la stessa chiave della scheda (`tests/test_notification_presidia_reconcile_runtime.py::test_la_lettura_del_fascicolo_si_prepara_in_sfondo_senza_fermare_la_lettura`); dopo un nuovo rilascio la prima apertura di un fascicolo non riletto resta lenta. **Da fare**: Provenienza AI (4-5 s: probabile costruzione dei servizi catalogo/editor a ogni richiesta, da misurare dopo il deploy) |
| V22 | Controllo delle modifiche (`sync/revisions`) ogni 2 s anche con la pagina in secondo piano | con la scheda del browser nascosta il controllo passa a uno ogni 60 s e riparte subito al ritorno sulla scheda (`OperationalLiveSync.tsx`, commit 45e1d6adb) | build e test del frontend | corretto (2.467.0) |
| V23 | Pagine lente: Ricerca legale 8,4 s, Servizi telematici 7,5 s, Template atti 6,8 s, Database 8,9 s | — | — | **da analizzare** |
| V24 | Scadenziario: 658 KB misurati con una chiamata di prova; la pagina chiede già il calcolatore escluso e scarica 342 KB (72 scadenze, 40 proposte, guardiano 63 KB) | — | rimisura del 31/10 sulla chiamata reale della pagina | **priorità bassa**: il costo vero è il tempo del server (2,1 s, vedi V23) |
| V25 | Dati tecnici mostrati all'avvocato: JSON grezzo (Audit, Registro attività), dizionario Python (Ricerca legale), date ISO «2026-10-31T14:43:41Z» (Template atti, Redazione atti, Giurisprudenza, Tribunali) | dettagli in «Chiave: valore» con date italiane (`frontend/src/datiLeggibili.ts`); dati campione «start 01/01/2024, end 31/12/2024, rate 2,5»; date con fuso di Roma in Template atti, Redazione atti, Registro attività, Agenti Lex (Giurisprudenza), elenco uffici (Tribunali, con origine in italiano invece di «sync_multi») | typecheck; test di giurisprudenza, ricerca legale, biblioteca locale e assistente vocale | corretto · da verificare in produzione (2.467.0); restano da controllare le pagine del secondo giro |
| V26 | Testi in inglese («Failed to fetch», «Mirror: OK», «Calendar Sync», «Open Data») e accenti mancanti («gia», «piu») in circa 50 testi | testi tradotti e accenti corretti in circa 11 file React e 10 servizi delle pagine; errore di rete in italiano | typecheck, ricerca dei testi nel codice | corretto · da verificare in produzione (2.467.0) con il giro delle pagine |
| V27 | Telefono: campi di ricerca alti 25 px e caselle di spunta 13-18 px; nella lista fascicoli il pulsante copre la terza scadenza e la barra in basso taglia «Ricerca» | 208 controlli piccoli nel giro su telefono, 109 sono le spunte della lista Fascicoli: regola unica per i dispositivi touch (spunte e scelte 24 px, WCAG 2.5.8; campi e menu alti 44 px), il computer non cambia | giro su telefono dopo il deploy | corretto (2.467.0): nel riquadro «Scadenze aperte» della lista fascicoli l'elenco a scorrimento interno di 180 px tagliava la terza scadenza sotto il pulsante: su telefono le prime 3 per intero e «Visualizza tutte» per le altre; il titolo non ripete più ruolo e data («RG 901/2026 - Deposito note … - 06/10/2026 - RG 901/2026»). La barra in basso è una fila scorrevole di 8 voci centrata sulla pagina attiva con il pulsante per richiuderla: «Ricerca» a metà indica lo scorrimento, non è un difetto |
| V28 | Scadenze passate ancora aperte (10 «scadute da chiudere») e conteggio diverso tra Fascicoli (9) e Scadenziario (10) | (1) regola unica del dominio `pct/scadenze_stato.py` usata da scadenziario, viste e barra in alto: un'udienza passata e aperta è «esito da registrare» (nuovo riquadro e vista), non «scaduta»; (2) l'esito si registra da solo quando la cancelleria lo comunica (`pct/esito_udienza.py`): primo evento letto dalla PEC dal giorno dell'udienza in poi (sentenza, provvedimento, rinvio con la nuova data), l'udienza si chiude con la nota della fonte e resta riapribile; senza fonte resta da registrare; eseguito a evento alla fine della lettura del fascicolo; (3) scadenze di deposito: con un deposito consegnato nel termine (RdAC, art. 16-bis, c. 7, D.L. 179/2012) di tipo compatibile e unico la scadenza si chiude con la nota della ricevuta, con un deposito generico («DEPOSITO PCT») riceve l'avviso e decide l'avvocato (`pct/deposito_adempimento.py`) | `tests/test_esito_udienza.py`, `tests/test_react_scadenziario_additions.py` | corretto (2.467.0) · da verificare online il conteggio |
| V29 | La Panoramica, a ogni apertura, avvia l'aggiornamento delle notizie (POST) | non è un difetto: l'aggiornamento parte solo se il server lo segnala necessario; nel giro restava necessario perché il browser di prova bloccava le scritture. Corretto il difetto collegato: «Failed to fetch» mostrato in inglese diventa un messaggio italiano | lettura del codice (`NotiziarioPanel.tsx`, `refreshRequired`) | non confermato · messaggio corretto (2.467.0) |
| V30 | In 6 presìdi di notifica su 6 la sentenza o il decreto arrivati con la PEC di cancelleria non erano nel fascicolo: letture, obblighi di notifica ed economia lavoravano su precedenti importati | il PDF del giudice (anche dentro lo zip) entra nel fascicolo come **copia informativa** (fonte PEC_CANCELLERIA, impronta SHA-256, una sola volta) e avvia la lettura; la copia da notificare resta quella scaricata dal Portale dei Servizi Telematici | `tests/test_pec_change_receipt.py::test_il_provvedimento_della_comunicazione_entra_nel_fascicolo_una_volta` | corretto · richiede il deploy (2.467.0) |
| V31 | RG 538/2026: appuntamenti del 2023-2024 e di altri procedimenti (RG 1814/2024, 901/2026) nella scheda del fascicolo | cause: (1) la scheda attribuiva al fascicolo le voci contenenti il solo numero «538» come testo qualsiasi (anche dentro l'identificativo di una PEC «…0538bf5» o il ruolo 538/2024): ora vale solo il ruolo completo come parola intera e una voce con ruolo diverso è esclusa, salvo collegamento esplicito; (2) le voci nate da una PEC prima del suo collegamento restavano senza fascicolo: al collegamento ora lo ricevono (solo se vuoto); (3) le udienze 2023-2024 nascono da una lettura del 16/09 con il motore vecchio su un documento del 538/2024: con il collaudo attuale sono respinte e la rilettura notturna le riallinea | `tests/test_agenda_del_fascicolo_ruolo.py`, `tests/test_pec_change_receipt.py::test_il_provvedimento_della_comunicazione_entra_nel_fascicolo_una_volta` | corretto · richiede il deploy (2.467.0) · (3) da verificare dopo le prime notti |
| V32 | Scadenze procedurali superate dalla sentenza restano aperte (RG 2848/2026: note del 09/10, sentenza del 12/10) | all'arrivo della PEC di sentenza le scadenze procedurali del fascicolo già passate ricevono l'avviso «Possibile scadenza superata dalla sentenza del …: verificare e chiudere»; nessuna chiusura automatica; escluse impugnazioni, notifiche, pagamenti, prescrizioni e decadenze | `tests/test_scadenze_superate_sentenza.py` | corretto · richiede il deploy (2.467.0) · vale per le sentenze nuove; quelle già arrivate restano nella scheda «Scadute da chiudere» |
| V33 | Decreto con ordine di notificazione riconosciuto (RG 1084/2026) ma nessuna scadenza della notifica proposta | testo reale dei decreti del lavoro: «ORDINA che il ricorso con il pedissequo decreto sia notificato … nei termini di legge»; fonte certa la norma: bozze «entro 10 giorni dalla pronuncia» (art. 415, c. 4, data in calce al decreto) e «almeno 30 giorni liberi prima dell'udienza o del termine per le note» (c. 5; 40 per l'estero), tipo notifica; senza data di pronuncia o d'udienza la relativa bozza non nasce | `tests/test_notifica_ricorso_lavoro.py`, `tests/test_pec_change_receipt.py::test_decreto_del_lavoro_con_ordine_di_notifica_propone_i_termini_dell_art_415` | corretto · richiede il deploy (2.467.0) · decreti con termine scritto dal giudice (non «di legge») da coprire quando se ne vedranno esempi reali |
| V34 | Promemoria vecchi in agenda («Classifica PEC e conferma adempimenti» del 2024-2025) | sono nell'agenda della scheda fascicolo: l'elenco era in ordine cronologico dal più vecchio, i passati in tono «da attenzionare» e il primo (anche del 2023) diventava il «prossimo appuntamento»; ora prima i prossimi dal più vicino, poi i passati dal più recente in tono neutro, giorno di Roma; il prossimo appuntamento è solo tra quelli non passati | `tests/test_agenda_del_fascicolo_ruolo.py::test_agenda_del_fascicolo_prima_i_prossimi_poi_i_passati_in_tono_neutro` | corretto (2.467.0) · nessuna voce cancellata o chiusa |
| V35 | Modello di catalogazione: Qwen addestrato 86% sui 271 disaccordi (regole 13%), 95% in verifica (regole 100%); 37 risposte illeggibili; Qwen di partenza misurato allo 0% per un difetto di lettura della voce; Spark non ancora misurato; addestramento su etichette superate | lettura tollerante della voce, risposte integrali salvate; misure di partenza di Qwen e Spark in corso sul PC; nuovo addestramento di **entrambi** sul pacchetto rifatto con il catalogo aggiornato (vedi `tools/addestramento_catalogo/LEGGIMI.md`, sezione 9) | `tests/test_addestramento_catalogo.py` | **in corso** · misure di partenza sul PC dalle 17:20 del 31/10 (passo a: circa 1.170 documenti, 14-15 s ciascuno, fine stimata verso le 22:00) · il modello non si adotta finché non batte le regole sui casi decisi dall'avvocato |
| V36 | Dopo il deploy di 2.466.1 la Panoramica mostrava ancora il quadro della versione precedente, costruito 2 ore prima («PEC da leggere: 833» invece di «PEC da esaminare: 711»), finché il browser non chiedeva il dato aggiornato | la versione entra nella chiave del quadro condiviso: un quadro di un'altra versione non si mostra più | `tests/test_react_dashboard_swr.py::test_quadro_di_una_versione_precedente_non_viene_mostrato_dopo_il_deploy` | corretto (2.467.0) · V1 verificato in produzione: «PEC da esaminare» 711 · costruzione completa ancora 7,2 s (V12: «workspace» 3,8 s, posta 1,6 s; dalla 2.467.0 il campo `build` riporta anche i pezzi del workspace per individuare il costo) |
| V37 | Lex usava solo 2 calcolatori; gli altri li spiegava senza calcolare | `lex/calcoli_certi`: Lex riconosce il calcolo richiesto, prende i dati dalla domanda (le ipotesi sono dichiarate), chiede quelli mancanti con il messaggio del calcolatore e risponde con il risultato del software, il dettaglio, le note, le avvertenze e le fonti ufficiali; usa **solo i calcolatori collaudati sulla norma** (`pct/calcolatori/collaudo.py` e `collaudo_casi/*.json`), per gli altri indica lo strumento senza dare numeri. Date, età, punti e giorni vanno al campo che la domanda nomina («liquidazione 31/10/2026», «20 giorni di inabilità totale»); un numero ambiguo non si assegna e lo chiede il calcolatore; nel risultato i totali vengono prima dei dati usati | `tests/test_lex_calcoli_certi.py` | corretto (2.467.0) |
| V38 | Collaudo normativo dei 77 calcolatori di Strumenti legali (richiesta del 31/10/2026) | 5 verifiche indipendenti con casi ricavati dalla norma e confrontati con il software. **Difformi corretti**: ravvedimento (1/15 esatto, D.Lgs. 87/2024), rateazione imposte (0,18% sulla seconda rata), imposta di registro (separazione/divorzio esenti; D.I. non esecutivo non si registra), pignoramento pensioni (doppio dell'assegno sociale, minimo 1.000 €, D.L. 115/2022), usura (senza decreto del trimestre nessun verdetto), canone/rivalutazione/tabella ISTAT (variazione a un decimale come pubblicata), improcedibilità (motivazione contestuale), pena nei riti (anno di 12 mesi), custodia cautelare, prescrizione civile (proroga festivi art. 2963), CTU (mezza vacazione), licenziamento (Corte cost. 118/2025), TFR, F/7, quote di riserva, diffamazione (1/3), successione legittima (artt. 571 e 582). Collaudati in seguito: danno biologico e usufrutto (V41), crediti di valore (V42), rivalutazione su media annua (medie FOI verificate sugli indici mensili ufficiali del servizio SDMX ISTAT; variazione a un decimale come la pubblica l'ISTAT), tabella ISTAT (ora mostra l'indice come pubblicato con la sua base, dal 2026 base 2025, e la variazione pubblicata; nuovo campo «Fino all'anno»), tabella dei tassi e uffici competenti (Giustizia Map; Monza e Crotone); Cassa Forense sul Regolamento unico della previdenza forense (G.U. n. 238 del 10/10/2024) e sulla tabella dei contributi minimi di cassaforense.it: valori 2025 del seed sbagliati (aliquota 15% invece del 16%, minimi 2.625/700 invece di 2.750/350, maternità 183 invece di 57,65), soggettivo ora con soglia di copertura, tetto e 3% oltre il tetto, minimi ridotti per i primi 6 anni, pensionati, arrotondamento e soglia dei 10 euro (art. 41), maternità 2026 non ancora pubblicata dichiarata come totale provvisorio, anni non coperti rifiutati invece del ripiego silenzioso; rateazione delle imposte con le frazioni dell'Agenzia (500 € x 4,20% = 21,00 €). Assegno di mantenimento e lite temeraria rifatti come stime motivate (V44) | `tests/test_lex_calcoli_certi.py::test_ogni_caso_di_collaudo_coincide_con_la_norma` | in corso: elenco certificato nella sezione «Calcolatori certificati» |
| V39 | Indici FOI fermi a giugno 2026, aggiornamento solo a mano | scaricamento automatico dal servizio ufficiale ISTAT (esploradati.istat.it, flusso IT1,169_748_DF_DCSP_FOI1B2025_1: indice e variazione annua pubblicata, solo Italia senza tabacchi); controlli: valori fuori misura o mesi saltati bloccano, rettifiche segnalate e non sovrascritte; lavoro notturno solo se manca un mese già pubblicato. Prova con i dati reali scaricati il 31/10/2026: entrano luglio (103,1; +2,8%), agosto (103,7; +3,4%) e settembre 2026 (104,3; +4,0%) e il canone ad agosto 2026 si calcola (1.000 € → 1.025,50 €) | `tests/test_istat_aggiornamento.py` (righe ufficiali reali in `tests/dati/istat/`) | corretto (2.467.0) · in produzione il server scarica da sé |
| V40 | Proposta dell'avvocato: una piccola agenda dentro il fascicolo, condivisa con quella principale | «Agenda del fascicolo» nella scheda: scadenze e appuntamenti del fascicolo in un'unica linea del tempo (le stesse voci di agenda e scadenziario, nessuna copia), prossimi dal più vicino, passati in un riquadro richiudibile, «Nuova scadenza» e «Nuovo appuntamento» già collegati al fascicolo (`frontend/src/components/fascicoli/AgendaFascicolo.tsx`) | `tests/js/agenda_fascicolo.test.mjs` | realizzato (2.467.0) |
| V41 | Fonti verificate sulla Gazzetta Ufficiale (rete aperta il 31/10/2026) | danno biologico art. 139: aggiunti D.M. 16/07/2024 (947,30 € / 55,24 €) e D.M. 18/07/2025 (963,40 € / 56,18 €); usufrutto: saggio non inferiore al 2,5% (art. 46, c. 5-ter, D.P.R. 131/1986; D.M. 24/12/2025; Corte cost. 89/2026), oltre 99 anni nessun coefficiente; confermate Corte cost. 118/2025 e 16/2025. tabella unica nazionale (D.P.R. 12/2025) versionata per decorrenza della tavola 1.B: testo originario, D.M. MIMIT 10/12/2025 (G.U. 299/2025, dal 01/04/2025) e D.M. MIMIT 28/09/2026 (G.U. 235/2026, dal 01/04/2026), scelta alla data di liquidazione; il calcolatore riproduce tutte le 109.200 celle dell'allegato II dei tre testi; il danno biologico entra fra i collaudati (69 su 69 registrati). **Resta da fare**: tabella Cassa Forense (serve accesso a cassaforense.it) | `tests/test_danno_biologico_tabelle.py`, `tests/test_calcolatori_lexday.py` | in parte corretto (2.467.0) |
| V42 | Il «Maggior danno da svalutazione» citava l'art. 1224, c. 2, c.c. ma applicava il metodo dei crediti di valore; la variazione ISTAT non era arrotondata come nella rivalutazione | Calcolatore rinominato «Rivalutazione e interessi sui crediti di valore» (artt. 1223 e 2056 c.c.; Cass. SS.UU. 1712/1995), variazione FOI accertata a un decimale, avviso che per i debiti di valuta il maggior danno segue Cass. SS.UU. 19499/2008 (dato dei titoli di Stato non presente nelle tabelle); collaudato e usato da Lex, che legge anche «da gennaio 2024 a gennaio 2025». Le tabelle dei tassi avevano solo il 2024-2026 (legali) e il 2025-2026 (mora commerciale): aggiunta la serie storica letta dai testi ufficiali in Gazzetta e su Normattiva il 31/10/2026 — saggio legale dal 19/04/1942 (5%, art. 1284 c.c. originario; 10% dal 16/12/1990, L. 353/1990; poi i D.M. annuali), mora commerciale dall'08/08/2002 con i 45 comunicati semestrali (riferimento BCE +7 fino al 2012, +8 dal 2013, D.Lgs. 192/2012), ognuno con decreto, Gazzetta e URL (`pct/data/tassi_storici.json`); corretti due URL di fonte sbagliati (2024 e 2025); campo «Data del contratto» per la mora (richiesta dell'avvocato del 31/10/2026): per i contratti anteriori al 01/01/2013 nei semestri successivi si applicano 7 punti (art. 3 D.Lgs. 192/2012), per quelli anteriori all'08/08/2002 il decreto non si applica (art. 11) | `pct/calcolatori/collaudo_casi/crediti_di_valore.json`, `collaudo_casi/credito.json`, `tests/test_tassi_storici.py`, `tests/test_lex_calcoli_certi.py` | corretto (2.467.0) |
| V43 | Proposta dell'avvocato del 31/10/2026: provare Xiaomi-OCR-0 (0,8B, pacchetto GGUF BF16 per Ollama di circa 1,8 GB) come lettore OCR | Prima di qualsiasi integrazione: verificare sulla scheda ufficiale del modello licenza, lingue e versione; misurarlo sul PC con scheda grafica (dopo la fine della catena di misure del classificatore) sul corpus di collaudo dell'OCR (`legal_ocr/collaudo/corpus.py`) e su un campione pseudonimizzato, confrontandolo con Tesseract su date, numeri di ruolo, importi e nomi, con tempi per pagina; il server Hetzner non ha scheda grafica, quindi va misurato anche sul solo processore. Se vince nettamente entra solo come secondo lettore dentro il motore unico `legal_ocr/motore/`, per le pagine dove Tesseract è incerto, con doppia lettura e collaudo delle date | — | **da fare** (dopo la catena) |
| V44 | Mantenimento e lite temeraria usavano coefficienti senza fonte (25% del reddito per un figlio, −40% per il collocamento paritetico, −10% per la casa, 25% del divario fra coniugi; un «passo» fisso per ogni indice dell'art. 96) | Stime motivate (richiesta dell'avvocato del 31/10/2026) che separano presupposti giuridici, calcolo economico e valutazioni discrezionali, con scheda di calcolo (metodo e versione, dati, ipotesi, fonti, campi da completare, valutazioni, motivazione) e tre stati: dati insufficienti, stima da verificare, proposta validata dallo studio (solo con tutte le valutazioni e la motivazione). **Mantenimento** in tre percorsi: figli (art. 337-ter c.c.: bilancio per voci con importi o intervalli, spese ordinarie e straordinarie, chi le sostiene e documento; quota reddituale, contributo teorico e trasferimento di base; fascia di sensibilità dalle ipotesi, non margine standard; assegno unico registrato a parte; cinque valutazioni scritte obbligatorie), separazione (art. 156 c.c.: addebito, differenza fra fabbisogno e risorse, non l'assegno) e divorzio (art. 5, c. 6, L. 898/1970; Cass. SS.UU. 18287/2018: differenza assistenziale e componente compensativa voce per voce con la prova; durata del matrimonio registrata senza coefficiente). **Lite temeraria** (art. 96 c.p.c.) a rami separati: comma 3 con il criterio dell'Osservatorio di Milano 2024 scelto espressamente (compenso × 0,5 / 1 / 1,5; verificato sul documento del 4 giugno 2024, pagg. 137-139) e scenario scelto dall'avvocato; prospetto danni dei commi 1-2 con prova, collegamento e stato (non quantificabile non vale zero); comma 4 a favore della Cassa delle ammende, 500-5.000 €, solo per i procedimenti instaurati dopo il 28/02/2023 (art. 3, c. 6, e art. 35 D.Lgs. 149/2022, come sostituito dall'art. 1, c. 380, L. 197/2022: verificati in Gazzetta); somme della parte, Cassa delle ammende e spese di lite mai sommate. Lex presenta queste stime come tali, con stato e voci da completare | `tests/test_stime_motivate.py`, `collaudo_casi/stime_motivate.json` | corretto (2.467.0) |
| V45 | Vecchie pagine Jinja ancora raggiungibili (con `?_legacy=1` o inviando i vecchi moduli) anche dove la pagina React esiste (indicazione dell'avvocato del 31/10/2026: non devono restare pagine Jinja se non quelle non ancora fatte in React) | Strumenti legali: la vista Jinja è stata eliminata (`?_legacy` e i POST portano alla pagina React). **Censimento del 31/10/2026** (ogni percorso React aperto con `?_legacy=1` in un'app di prova): 41 pagine rispondono ancora con la vista Jinja (fra cui Panoramica, Fascicoli, Clienti, Agenda, Scadenziario, Impostazioni, Profilo, PST, PDP e PAT, Preventivi, Ricerca legale, Sito dello studio, Utenti, Tariffario) e 18 alias reindirizzano a pagine Jinja. Ricognizione area per area (30 aree: 19 rimovibili subito, 10 dopo il porting di funzioni oggi solo Jinja, 1 da tenere: pagine pubbliche con link personale). Corretti subito due difetti visibili: il pulsante React «Esporta» dei Clienti puntava a `/clienti/esporta` (inesistente) e ora scarica il CSV, anche della sola selezione; `/fascicoli/<id>/collaboratori` apriva il dettaglio React invece della gestione dei collaboratori, che resta classica finché non è portata. **Indicazione dell'avvocato del 31/10/2026**: portare in React tutte le pagine che oggi esistono ancora solo in Jinja, provarne visivamente il funzionamento reale (computer e telefono) e solo dopo cancellare tutte le pagine Jinja. **Da fare, dopo il rilascio 2.467.0**: (1) togliere la vista Jinja delle 19 aree già complete in React; (2) portare in React le funzioni mancanti delle 10 aree (privacy ed esportazioni dei clienti, collaboratori e funzioni del dettaglio del fascicolo, importazione del calendario, giurisprudenza, eliminazioni di backup/articoli/conferimenti, manutenzione del pannello di piattaforma); (3) prova visiva di ogni pagina; (4) cancellazione di template, handler Jinja e link di recupero; restano solo le pagine pubbliche con link personale se non ancora portate | `tests/test_strumenti_legali.py::test_strumenti_legali_solo_react_anche_con_legacy_e_post` | in parte corretto (2.467.0) |
| V46 | Segnalazione dell'avvocato del 01/11/2026: «nessun fascicolo viene più caricato» (`/fascicoli?sort=cliente`) | L'elenco rispondeva 503 «Aggiornamento dei fascicoli in corso» finché nel registro delle letture restava anche un solo aggiornamento puntuale in sospeso: la lettura automatica scrive di continuo, quindi dopo ogni deploy l'elenco restava vuoto a lungo; la pagina riprovava solo per meno di un secondo; lo stesso controllo ha fatto fallire il deploy del 01/11 (`prepare_catalog`). Ora l'elenco risponde con tutti i fascicoli e dichiara quelli in aggiornamento (`refreshPending`, avviso in pagina); la pagina attende fino a circa un minuto se il catalogo è davvero in riallineamento; la preparazione del deploy non fallisce più per gli aggiornamenti in corso. Il registro non preparato resta un errore | `tests/test_fascicoli_list_writer.py`, `tests/js/fascicoli_page_loading.test.mjs` | corretto (2.467.1) |
| V47 | Giro visivo del 01/11/2026 (192 schermate, computer e telefono, versione 2.467.0): `/pst`, `/ptt`, `/portali`, `/portali/pst`, `/portali/pdp`, `/portali/pat`, `/portali/ptt`, `/portali/sigit`, `/telematici` e `/preventivi/conferimento` rispondevano «404 — Pagina non trovata» (già nel giro della 2.461) | Erano alias dichiarati per la shell React ma esclusi dal filtro delle pagine React e senza pagina propria; nessun pulsante dell'app li usa. Ora reindirizzano alla pagina canonica (`/polisweb`, `/sigit`, `/telematico`, `/pdp`, `/pat`, `/preventivi`) conservando i parametri; le pagine di acquisizione `/portali/<portale>/acquisizione` restano servite direttamente | `tests/test_alias_pagine_react.py` | corretto (2.467.1) |
| V48 | Giro visivo del 01/11/2026: un errore 500 su `/api/v1/ui/controllo-studio/discordanze` nelle pagine Registro attività e Database | Non riprodotto: 12 richieste contemporanee e una richiesta singola rispondono 200. Riprodotto nell'app di prova: con la richiesta non legata a uno studio (le due pagine sono di amministrazione) la rotta lasciava propagare l'eccezione «Studio non identificato». Ora risponde con un riepilogo vuoto; un guasto dell'archivio risponde 503 con messaggio in italiano. Aggiunta anche la diagnosi in sola lettura dei log del server (workflow «Diagnosi errori app Hetzner»: solo file, riga, funzione e classe dell'eccezione, mai messaggi o dati dello studio) | `tests/test_discordanze_senza_studio.py`, `tests/test_diagnosi_errori_app.py` | corretto (2.468.0) |
| V49 | Segnalazione dell'avvocato del 01/11/2026: nel fascicolo manca l'agenda compatta con le scadenze del fascicolo | L'agenda del fascicolo (V40) esisteva ma solo dentro la sezione richiusa «Udienze e scadenze», caricata solo aprendola. Ora «Prossimi impegni» sta in testa al fascicolo (primi cinque impegni dal più vicino, oggi in evidenza, perentori segnalati, aggiunta di scadenza e appuntamento già collegati) e le scadenze si caricano all'apertura. Provato nell'app di prova su computer e telefono | `tests/test_fascicolo_agenda_e_normativa_editor.py`, `tests/js/agenda_fascicolo.test.mjs` | corretto (2.468.0) |
| V50 | Segnalazione dell'avvocato del 01/11/2026: mentre si redige un atto non c'è un'icona per consultare la normativa | Pulsante «Normativa» nella barra dell'editor: pannello laterale che legge solo l'archivio locale di codici e leggi (lo stesso di «Codici e leggi»), con data di aggiornamento e fonte ufficiale; copia della citazione e del testo, nessun inserimento automatico nell'atto. Provato con l'archivio reale (art. 2043 c.c.) su computer e telefono | `tests/test_fascicolo_agenda_e_normativa_editor.py` | corretto (2.468.0) |
| V51 | Deploy della 2.467.1 fermato dalla CI su `main`: il test «solo fonti locali» di Lex riceveva risultati dalla ricerca web dal vivo (anche sulla versione accettata) | Difetto reale: con la domanda limitata ai testi locali la ricerca pubblica sul web partiva comunque quando l'archivio non bastava. Ora non parte. La misura della copertura in CI è isolata dalla rete per la baseline e per la candidata | `tests/test_normativa_runtime_catalog.py::test_local_normative_request_never_runs_public_web_research` | corretto (2.468.0) |
| V52 | Richiesta dell'avvocato del 01/11/2026: verificare che la liquidazione del giudice sia letta e applicata al fascicolo e al cliente giusti | Aggancio a cliente, RG, ufficio e codice fiscale già corretto. Difetti trovati su casi di prova: cliente soccombente letto come compenso dello studio, compensazione per metà letta per l'intero, pagamento a favore dello Stato (art. 133 D.P.R. 115/2002) trattato come credito, esborsi letti dall'importo dei compensi. Corretti con la direzione del capo spese (artt. 91, 92, 93 c.p.c.) | `tests/test_spese_liquidate_esito.py` | corretto (2.469.0) |
| V53 | Verifica dal vivo del presidio delle notifiche (01/11/2026): proposte create dalle PEC con le norme, ma tutte «Nessun termine espresso» | Il termine lungo delle sentenze e i termini dell'art. 415 c.p.c. erano già in scadenziario ma non collegati alla proposta: ora il presidio li mostra con il collegamento alla scadenza. Da fare: termini di notifica nel processo amministrativo (art. 41 c.p.a.) e tributario (art. 21 D.Lgs. 546/1992) | `tests/test_notification_legal_terms.py` | in parte corretto (2.469.0) |
| V54 | Riquadro «13 discordanze» (segnalazione dell'avvocato del 01/11/2026: molte sono errate) | Verificate una per una: 11 false (4 codici fiscali letti male dall'OCR, 4 enti al posto del cliente, 5 secondi nomi, nomi letti da titoli o intestazioni), 2 da valutare. Nuove regole di confronto e riconvalida automatica delle aperte | `tests/test_confronto_cliente.py` | corretto (2.469.0) · da verificare in produzione |
| V55 | Censimento del 01/11/2026: zero etichette certificate dal deposito telematico per addestrare il classificatore | Tipi generici della busta («ricorso», «istanza») non collegati alle voci; nomi dell'atto principale con estensioni di firma; depositi del portale senza file collegati (diagnosi aggiunta). Il classificatore impara dalle etichette certificate e si misura su di esse; regola dell'esenzione dal contributo unificato corretta | `tests/test_verita_catalogo.py`, `tests/test_classificatore_catalogo.py`, `tests/test_fascicolo_document_catalog.py` | corretto (2.469.0) · rimisurare sul server |
| V56 | Direttiva dell'avvocato del 01/11/2026: ogni funzione per tutte le materie giuridiche | Sentenze tributarie e penali («depositata il», «R.G.R.») non riconosciute: la loro liquidazione non era letta. Termine lungo proposto sempre come «Appello, art. 327 c.p.c.»: ora per giurisdizione (art. 92 c.p.a.; art. 51 D.Lgs. 546/1992) e mai per il penale (art. 585 c.p.p.). Regola scritta in AGENTS.md e CLAUDE.md; esempi sintetici: 304 voci del catalogo su 308 coperte, mancano 4 voci e alcune voci frequenti (misure cautelari TAR, avviso di addebito INPS, verbale di contestazione, appello tributario) | `tests/test_termine_lungo_giurisdizioni.py`, `tests/test_spese_liquidate_esito.py` | in corso |
| V57 | Giro visivo del 01/11/2026 sul fascicolo «Spadaro C. Miur» (computer e telefono): 76 oggetti «da leggere» in un fascicolo chiuso | Dopo il cambio di versione del motore il giro automatico non rileggeva i documenti già letti; con la correzione un documento senza testo salvato tornava da rileggere a ogni giro (rischio di ricalcolo della Lettura ogni 10 minuti). Rilettura dai testi salvati, conferma della lettura precedente, versioni compatibili escluse | `tests/test_archivio_letture_runtime.py`, `tests/test_rilettura_notturna_catena.py` | corretto (2.470.0) · da verificare in produzione |
| V58 | Richiesta dell'avvocato del 01/11/2026: un registro per fascicolo da cui tutti i motori sappiano che cosa leggere | Analisi: registro già per oggetto e per lettore, ma nessuna riga di identità del fascicolo, eventi mancanti da import, editor, firma e fusione dei doppioni, riga del motore PEC mai scritta, query PEC con il testo OCR per la sola impronta. Riga di sintesi, osservatore unico dei documenti, riga PEC, query unica | `tests/test_registro_sintesi_fascicolo.py`, `tests/test_registro_letture_osservatore.py` | corretto (2.470.0); indice documentale da ogni via e RAG legacy senza scritture ripetute (2.470.1) |
| V59 | Giro visivo dei pannelli del fascicolo (01/11/2026) | Gestione «Aperto» per un definito, prossima udienza trascorsa, 90 documenti contro 78, servizi telematici di altre materie, doppioni in Comunicazioni e Avanzamento, codici tecnici, parti lette non mostrate, avvisi di caricamento sopra il contenuto, 2,7 MB di catalogo dei depositi a ogni apertura | `tests/test_fascicolo_gestione_stato.py`, `tests/test_fascicolo_catalogo_depositi_leggero.py` | corretto (2.470.0) · ricontrollo visivo dopo il deploy |
| V60 | Deploy della 2.469.0 fermato con tutta la CI verde | Il controllo dei gate richiesti sceglieva la copia annullata del ramo di sessione (stesso commit) mentre la CI di `main` era ancora in corso e chiudeva in errore. Una copia annullata ora non nasconde mai una esecuzione vera; deploy rilanciato | `tests/test_ci_cd_gates_phase11.py::test_copia_annullata_non_nasconde_la_ci_vera_ancora_in_corso` | corretto (2.470.0) |
| V61 | Controllo visivo dopo la 2.470.2 (01/11/2026): il fascicolo «Spadaro C. Miur» ha ancora 76 oggetti da leggere, nessuna riga di sintesi; panoramica: 47 fascicoli fermi, 190 letti da un motore vecchio, 99 in errore, ultime letture riuscite a fine settembre | Il giro automatico ripartiva sempre dal primo fascicolo per codice con un tetto di 150 oggetti: i fascicoli in fondo non venivano mai raggiunti. Ora parte dai mai letti e da quelli esaminati da più tempo. I 99 in errore: «database is locked» (attesa di 5 s) e tempo esaurito nella rilettura notturna, mai più ritentati: attesa di 30 s ed errore chiuso dal primo giro completo (2.470.4) | `tests/test_archivio_letture_runtime.py::test_il_giro_automatico_parte_dai_fascicoli_esaminati_da_piu_tempo` | corretto (2.470.3) · da verificare in produzione |
| V62 | Dopo la 2.470.3 la panoramica non si muove per 40 minuti (35.516 oggetti letti, 47 fascicoli fermi) | Il job ogni 10 minuti lavora solo sulla coda degli eventi (direttiva del 07/10/2026); i fascicoli superati li accoda la rilettura notturna, 2 per giro e mai quelli in errore. Ora 4 per giro e anche i fascicoli in errore o parziali | `tests/test_riletture_graduali.py` | corretto (2.470.5) · verificare la panoramica dopo la notte |
| V63 | Richiesta dell'avvocato del 02/11/2026: il contenuto delle PEC collegate (provvedimenti, atti, .eml della notifica e delle ricevute) non entrava nel fascicolo, salvo i PDF delle comunicazioni di cancelleria con cambio di calendario | Flusso unico `pct/pec_fascicolo_documenti/` dal linker, dalla conferma dell'avvocato e dal recupero notturno a lotti (`pec_fascicolo_documenti_recupero`); solo collegamenti certificati o confermati; idempotente per Message-ID e impronta. Corretti anche: il secondo provvedimento della stessa PEC assorbito dal primo (chiave per allegato) e l'ultimo collegamento scelto a caso a parità di istante | `tests/test_pec_fascicolo_documenti.py` | corretto · da verificare in produzione con `deploy/hetzner/verifica_pec_fascicolo.py` |
| V64 | Richiesta dell'avvocato dell'08/11/2026: più fonti nelle «Notizie utili», sempre aggiornate e utili a completare le fonti del software. Misura sull'8080: 51 notizie da 5 pagine (Giustizia ferma al 29/09), aggiornate solo all'apertura della Panoramica o con «Aggiorna», nessun lavoro pianificato; pipeline degli aggiornamenti legali con 0 notizie | Archivio condiviso `pct/notiziario/` con 9 feed ufficiali verificati l'08/11 (GU Serie generale e 1a Serie speciale, EUR-Lex GU L, CURIA, CEDU-HUDOC, Agenzia delle Entrate, INPS circolari e messaggi, Garante) più le 5 pagine già lette; lavoro «Notizie utili dalle fonti ufficiali» ogni 30 minuti con frequenza per fonte; tipo, materia e atti citati; fascicoli pertinenti con il motivo; norme, pronunce e prassi inoltrate come documenti acquisiti alla revisione degli aggiornamenti legali; pagina con filtri lato server e pagine da 25 | `tests/test_notiziario_fonti.py`, `tests/test_notiziario_giro.py`, `tests/test_notiziario_react.py` | corretto (ramo `fix-notiziario`) · bundle React da ricompilare · da verificare nel browser dopo il primo giro |
| V65 | Controllo a vista sull'8081 (08/11/2026): in cima alle Notizie utili i comunicati AIFA sui medicinali della GU; i fascicoli pertinenti si basavano solo su titolo e oggetto («222050 - Retribuzione») | Rilevanza professionale dichiarata (`pct/notiziario/rilevanza.py`): emittente e tipo dell'atto dal titolo ufficiale del sommario GU, denominazione dell'atto UE; ordine per rilevanza poi data; comunicati di servizio nascosti con il filtro «Mostra anche i comunicati di servizio». Nuovo lettore del registro «Norme citate negli atti» (`norme_citate`, dai testi già salvati, in sfondo nel ciclo delle letture): la notizia che cita lo stesso atto è collegata al fascicolo con il motivo («Il fascicolo RG … cita l'art. … L. …») | `tests/test_notiziario_rilevanza_norme.py` | corretto (ramo `fix-notiziario`) · il riepilogo per fascicolo si riempie con il ciclo delle letture |

## Dettaglio delle osservazioni

### Panoramica
Azioni urgenti 6, fascicoli aperti 308, scadenze urgenti 11: coerenti. Casella PEC: 2.049 messaggi, 970 in
arrivo, 833 non aperti, 471 collegati in automatico ai fascicoli.

### Letture e verifiche
La pagina del singolo fascicolo dice correttamente «29 documenti su 29 da leggere» (confronto con la versione
corrente); la panoramica li diceva fermi. Per scelta progettuale il cambio di motore non riavviava la lettura:
ora la rilettura avviene di notte, a piccoli gruppi.

### Catalogo (fascicolo A8B49265, causa di lavoro)

| In produzione (2.461.1) | Con la versione attuale |
|---|---|
| «Ricorso.PDF», «Ricorso (originale notificato).pdf» → «Contributo unificato / pagamento» (95) | «Ricorso in materia di lavoro (art. 414 c.p.c.)» |
| PEC «DEPOSITO TELEMATICO: Ricorso …» → «Contributo unificato / pagamento» | «PEC di deposito telematico» |
| Ricevuta «ACCETTAZIONE: Notificazione L. 53/1994» → «Accettazione con beneficio d'inventario» | «Ricevuta PEC di accettazione» |
| Ricorso depositato → «Ricorso al TAR» | «Ricorso in materia di lavoro (art. 414 c.p.c.)» |
| Sentenze di altri uffici → «Sentenza» | precedente giurisprudenziale |

### Regia
«PROFILO_DA_CONFERMARE», completamento 0%: coerente con il profilo non confermato.

### 11 novembre 2026 — Integrazione locale PEC e motore di ragionamento

- Base `26d58ddd` con le correzioni Codex della copia `iusentra-2488` e il verbale «Collaudo IUSENTRA - PEC e scadenze». Motore, termini, udienze ed economia provengono da `fix-ragionamento`, `fix-termini-a` e `fix-termini-b`. Stato: candidata locale.
- In Prossimi passi una conclusione incompleta del motore non fa sparire una scadenza registrata. Verifica: `test_ragionamento_non_fa_sparire_una_scadenza_automatica_non_ricostruita`.
- Il termine che decorre da una comunicazione resta da verificare quando manca la PEC collegata. Un provvedimento successivo non chiude da solo un termine scaduto. Verifica: `test_termine_dalla_comunicazione_richiede_la_data_di_consegna`.
- Il motore riusa la regola PEC per l'art. 415 c.p.c. e distingue il termine ordinatorio dalla pronuncia e l'intervallo a difesa, che richiede la destinazione. Verifiche: `test_g3_ricevute_della_diffida_non_notificano_il_ricorso_e_obbligo_415` e `test_g9_note_scritte_alle_14_sono_un_termine_e_l_ordine_del_giudice_non_chiede_conferma`. [Fonte ufficiale](https://www.normattiva.it/atto/caricaDettaglioAtto?atto.articolo.numero=3&atto.articolo.sottoArticolo=1&atto.articolo.tipoArticolo=0&atto.codiceRedazionale=24G00183&atto.dataPubblicazioneGazzetta=2024-11-11).
- La bozza di relata per un presidio usa il database SQL PEC e verifica studio, fascicolo e stato anche al salvataggio. Verifica: `test_bozza_relata_riapribile_solo_nello_studio_e_fascicolo_del_presidio`.
- Replay in sola lettura dei testi SQL archiviati, con stessi ingressi per le due versioni e data 11/11/2026. Sei fascicoli, 188 documenti, 182 testi collegati per impronta, 21 conclusioni in entrambe le versioni. Nel caso di lavoro l'integrazione espone la destinazione mancante e conserva il calcolo dalla pronuncia. Un fascicolo non produce conclusioni e due conclusioni restano senza prova o motivo esplicito (giudicato e precetto). Il replay parziale non sostituisce le verifiche sui destinatari, sui documenti non letti, sulla catena fino alla bozza nel browser e su tutti i 16 esiti del collaudo.
- Da completare prima di estendere il motore ai pannelli: la prova di notifica ricavata dal solo testo della spedizione può ancora essere considerata verificata da `prove_per_atto`. Va legata a ricevute e destinatari con riscontro persistente prima di attestare un adempimento o aprire il termine breve.

### 11 novembre 2026 — Verifica dei 16 esiti e prova in Chromium

- Replay di sei fascicoli in sola lettura. Riscontro positivo sul motore per G-01, G-02, G-03, G-07, G-08, G-09, G-12, G-14 e G-16. Riscontri parziali per G-04, G-06, G-10, G-13 e G-15. G-05 e G-11 aperti. Il registro completo è nel verbale locale di collaudo.
- G-14/G-16: la liquidazione del decreto resta visibile senza attribuzione di credito se la parte è ignota. La verifica del contributo in volontaria giurisdizione distingue €27 dall'importo previsto dal rito senza assegnare un obbligo non dimostrato.
- Browser: su G-03 manca l'originale PST. Corretta la scrittura diretta della bozza, che ora restituisce 409 nelle stesse condizioni. Su un altro ordine reale con originale PST collegato, bozza salvata e riaperta in Chromium con gli stessi riferimenti. Entrambi i percorsi sono in copie isolate.
- Ricevute: firma S/MIME verificata offline per entrambi gli ordini e le quattro ricevute del primo fascicolo. Il daticert firmato raggruppa due coppie riferite a invii estranei al presidio G-03. Nel secondo presidio il destinatario è ancora in attesa di invio. G-05 resta da verificare sulla ricevuta originale e sul titolo, pur avendo escluso nel test il termine breve da una relata senza consegna datata.

### 11 novembre 2026 — Chiusura dei riscontri disponibili e integrazione dei rami

- G-04 e G-13 riprodotti su copie delle righe reali. La riconvalida rimuove lo stato automatico di incasso senza prova, marca una proforma superata e allinea il totale alla valida. Il secondo passaggio è idempotente.
- G-06 e G-10 verificati rileggendo con il profilo dello studio. Il termine ex art. 416 appartiene all'altra parte. Il monitorio cita il provvedimento che dichiara esecutivo il decreto prima del passo sul precetto. G-11 ora segnala sul fascicolo reale la decorrenza anteriore al decreto e la esclude dallo Scadenziario processuale.
- G-05: EML di deposito con allegato di impronta uguale alla sentenza. Le ricevute del fascicolo riguardano un altro invio. Il motore ammette una data di consegna univoca solo da prova verificata e correlata al singolo destinatario nel registro. G-15: RG ricostruito, trovate le copie di deposito. Controllati gli archivi locali e sei cartelle della casella configurata tramite IMAP in sola lettura. La PEC firmata del 21/04 riguarda un'altra sentenza. Restano aperte la prova di consegna G-05 e la prova di esito positivo G-15.
- Sorgenti integrati di pannelli precalcolati, pagine React e rimozione delle viste Jinja migrate, catalogazione documentale. Ricompilati i bundle frontend e sito pubblico.

- Suite di integrazione locale: 124 superati e 4 saltati. I riscontri positivi sui fascicoli sono 14 su 16. L'estensione del quadro unico a tutti i pannelli resta da collaudare dopo la chiusura dei due esiti.

### 11 novembre 2026 — Percorso processuale e controllo delle conclusioni

- Il modello espone gli eventi dall'apertura alla chiusura registrata, con data, tipo, stato e riferimento alla fonte. Separa l'invio di una busta dall'esito registrato, la fissazione dell'udienza dal suo svolgimento e la chiusura amministrativa dalla situazione processuale.
- La fase del monitorio distingue l'istanza dal provvedimento di esecutorietà, riusato anche nella regola sul precetto. Il maturare del termine breve segnala la verifica del giudicato. La sola copia della busta non prova l'adempimento di un termine assegnato.
- Il controllo delle conclusioni indica il fatto mancante per ciascuna delle sette domande. Lettura e Lex ricevono la fase, la fonte delle conclusioni e i riscontri richiesti. Restano da verificare le coperture per gli altri riti e il passaggio di tutti i pannelli al quadro.
- Replay in sola lettura su 14 fascicoli reali, inclusi i sei dell'audit, con 541 documenti. Nel percorso risultano 14 aperture, 9 chiusure registrate, 57 tracce di deposito e 29 esiti dal registro, dei quali 9 come accettati dalla cancelleria. Il controllo ha segnalato 43 conclusioni con almeno un elemento del termine incompleto. Restano aperte le prove G-05 e G-15.
- Prove ripetibili: `test_replay_dall_apertura_alla_chiusura_con_prove_distinte`, `test_collaudo_espone_che_cosa_manca_al_contratto`, `test_riscontro_per_lex_indica_la_prova_mancante_della_sentenza`. Stato: candidata locale.

### 11 novembre 2026 — Riscontri condivisi e verifica normativa

- Impugnazioni: la data in calce alla decisione non sostituisce la pubblicazione. Il termine lungo si calcola quando il documento attesta la pubblicazione. In caso di notifica la prova della consegna e la qualificazione dell'atto come titolo esecutivo sono presupposti distinti. La finestra di attesa prima del precetto contro l'amministrazione non è un termine ordinatorio. Riferimenti consultati: artt. 133, 153, 154, 327 e 475 c.p.c. nell'archivio Normattiva, art. 14 D.L. 669/1996 nel testo pubblicato in Gazzetta Ufficiale.
- Monitorio: la conferma richiede la prova di consegna riferita a ricorso e decreto. Per l'opposizione si usa il termine scritto nel decreto. Il termine di notificazione richiede la destinazione e l'istanza richiede un riscontro sul registro. Riferimenti consultati: artt. 641, 643, 644 e 647 c.p.c. nell'archivio Normattiva.
- Depositi: il motore usa la conferma di trasmissione collegata dal registro all'invio, verifica la data e l'ora italiana e richiede gli identificativi degli atti nella busta. Un esito negativo impedisce la conferma automatica. Le copie PEC senza ricevuta correlata generano una richiesta di riscontro. Riferimento consultato: art. 196-sexies disp. att. c.p.c. Le ricevute di notifica per mittente e destinatario restano distinte, come previsto dall'art. 3-bis L. 53/1994.
- Economia: un importo uguale in una fattura pagata non dimostra l'incasso della liquidazione. Il motore usa il riferimento al provvedimento e il collegamento al documento economico, oppure l'evidenza di pagamento o la decisione registrata dall'avvocato. Riferimento consultato: art. 2697 c.c.
- I riscontri del quadro sono esposti dalle API di Scadenze, Notifiche, Regia e Conto economico, con la stessa impronta della Lettura e il profilo della richiesta. I pannelli Notifiche ed Economia li mostrano nell'interfaccia. Quadro integra le scadenze operative del motore con quelle registrate. Le operazioni native dei pannelli continuano a usare i rispettivi registri.
- Replay in sola lettura su 14 fascicoli e 541 documenti: 21 segnalazioni sui termini con almeno un elemento mancante. G-05 mantiene il termine breve sospeso in assenza di consegna verificata. G-15 riconosce quattro copie PEC e indica l'esito della cancelleria da correlare. La fonte positiva di entrambi resta da acquisire. Candidata locale, copertura per gli altri riti da collaudare.

### 11 novembre 2026 — Apertura del fascicolo e persistenza dei pannelli

- Verifica sull'installazione locale in esecuzione: versione 2.488.0 con Quadro. I moduli del servizio dei pannelli pronti sono nella candidata. In `studio.db` e `registro_letture.db` sono stati rilevati zero trigger dei pannelli. L'archivio `pannelli_pronti.db` è da attivare con il rilascio.
- La candidata consulta i pannelli per profilo e revisione. Se il risultato manca o è superato, il browser riceve uno stato di preparazione. Il processo esistente salva il risultato nel database e il browser rilegge la singola sezione. Il dettaglio iniziale apre la testata indipendentemente dalle sezioni richieste dal collegamento.
- Prova ripetibile in ambiente isolato: `test_apertura_a_freddo_e_aggiornamento_passano_dal_database`. La richiesta iniziale e quella dopo modifica SQL non chiamano il motore. Il processo in sfondo calcola e salva un solo risultato per revisione verificata.
- Il percorso codice, API, database e processo è riportato in `docs/MAPPA_APPLICAZIONE.md`. La verifica dei tempi sull'installazione effettiva segue l'attivazione della candidata e dei contatori di revisione.

### 11 novembre 2026 — Verifica trasversale di IUSENTRA

- Installazione locale osservata: versione 2.488.0, immagine `locale-2489-32c60ccd`, con 17 montaggi applicativi. La candidata è stata esaminata separatamente. Sono state rilevate 1.684 registrazioni HTTP nella prima, 1.624 nella seconda, con 72 registrazioni esclusive della prima e 12 della seconda.
- Censimento dei sorgenti React e dei template, 119 percorsi del registro React provati con ciascuno dei sette ruoli in entrambe le copie. Prove di apertura Chromium con amministratore fittizio e riprove degli indirizzi con varianti note. Il controllo del contratto di migrazione segnala otto percorsi da verificare.
- Gli schemi dei database sono stati letti in sola lettura. La copia locale usa SQLite. Controllo statico del contratto dati passato nelle 15 aree dichiarate. Restano le prove di persistenza e sincronizzazione, il comportamento in PostgreSQL e le differenze degli ambienti di rilascio.
- L'unità WSL `iusentra-sentenzeweb-nightly.service` risulta in errore con codice 1. Il registro dello scheduler contiene esecuzioni fallite e mancate. Causa, impatto e prova di ripristino restano da verificare.
- Stato aperto. L'audit copre inventario, permessi HTTP, apertura delle pagine e prove mirate in isolamento. Restano la verifica materiale dei controlli e le varianti di configurazione, dati, ruoli e integrazioni. La mappa delle prove e l'inventario JSON sono conservati negli output dell'audit locale e richiamati dall'indice Graphify.

### 11 novembre 2026 — Regressioni Firma, PEC e PST

- I sei test su template dismessi o sul vecchio POST PolisWeb ora esercitano i contratti React e le API della candidata. La prova JSON verifica versione e collegamenti dei tre pacchetti, modalità PKCS#11, preferenza del certificato e rifiuto della ricerca server in modalità demo quando il canale locale è richiesto. I controlli del browser e del firmatario mantengono le operazioni PST e la sessione locale nella stessa catena.
- Suite di Firma, PEC, scheduler, OCR e traduzione dopo il riallineamento: 300 superati, 8 saltati. La verifica con chiave fisica, PIN e acquisizione ministeriale reale resta separata.

### 11 novembre 2026 — SentenzeWeb su disco D

- Il servizio locale era in errore per la riserva di spazio su C:. L’archivio pubblico attivo, inclusi originali, SQLite e dati di ripresa, è stato spostato su `D:\IUSENTRA\SentenzeWeb\corpus.ext4`. Confronto delle impronte e controllo SQLite riusciti. IUSENTRA e lo scheduler leggono lo stesso database su D: con 423.478 decisioni.
- Ricerca e apertura nel lettore interno verificate in Chromium con corpus reale e sessione di test. Giro di acquisizione locale delle 16:14 concluso alle 16:15 con esito positivo. Nessuna nuova decisione dalla fonte durante la prova. Il recupero ha esaminato 25 record in coda.
- Timer delle 23:35 abilitato e attivo. Verificata la rimozione della vecchia copia dopo il passaggio. La prova locale non attesta un rilascio su app.iusentra.it.

### 11 novembre 2026 — Riscontro del contratto React sulla candidata

- Suite `run-full-react-migration.mjs` superata. I controlli puntano ai componenti e alle API in uso e riconoscono il ripristino backup con conferma, autorizzazione e cartella dedicata. Il Tariffario non propone più il vecchio collegamento di recupero.
- Chromium, copia con SQLite e dati fittizi: calcolo Tariffario completato, scadenza in Regia, avvio udienza salvato, anteprima dell’atto e bozza riaperta nell’editor dopo ricarica. Verbale e schermate conservati negli output. Sui fascicoli reali G-05 e G-15 restano da correlare con le ricevute originali.

### 11/11/2026 — originali PEC nei fascicoli G-05 e G-15

- G-05: il fascicolo contiene l'invio della sentenza, la RAC e quattro RdAC complete del 20/04/2026. Il Message-ID dell'invio coincide con il riferimento nel daticert firmato. Tutte e quattro le consegne corrispondono ai destinatari dichiarati e contengono la sentenza con la stessa impronta SHA-256. La firma S/MIME delle cinque ricevute supera OpenSSL alla data di emissione con catena AgID CA1 / Actalis.
- La firma PAdES copre tutta la relata. Il certificato della firma è valido alla data indicata, con il certificato della CA ArubaPEC pubblicato dal gestore. La CRL firmata dell'11/11/2026 non elenca il certificato. Nella relata figurano i quattro indirizzi e i nomi dei due PDF allegati.
- In una riproduzione isolata con i documenti del fascicolo e la consegna fornita esplicitamente come prova, il motore riconosce la sentenza come notificata e calcola il termine breve al 20/05/2026. Il database dell'installazione in uso non contiene ancora la catena nel registro delle prove. Resta da verificare il passaggio automatico dal fascicolo importato al registro, quindi alla vista nel browser.
- Candidata: la raccolta del ragionamento usa un bundle verificato con più destinatari quando tutte le consegne sono datate e convergono sullo stesso giorno italiano. Le ricevute e il bundle ereditano lo studio dal caso di notifica. Il test usa le tabelle e il validatore del registro e copre consegne mancanti, date discordanti e orari privi di fuso.
- G-15: i 49 documenti includono cinque invii di deposito e le relative copie non crittografate. I 1.986 messaggi dell'archivio PEC e il contenuto dei 114 esiti positivi indicizzati non danno una corrispondenza con gli invii. Le due PEC di cancelleria del fascicolo sono comunicazioni di udienza, senza identificativo di busta. Il registro telematico locale non ha una trasmissione per quel fascicolo. L'accettazione rimane da provare tramite l'esito ufficiale o il registro di cancelleria con un identificativo della stessa busta.
- Riferimenti verificati: art. 326 c.p.c. nella versione risultante dal d.lgs. 149/2022, art. 3-bis L. 53/1994, indicazioni DGSIA sulle ricevute del PCT e sul quarto messaggio di accettazione.

### 11/11/2026 — originali PEC storici, registro SQL e Lettura

- La lettura in sfondo usa il contenuto coperto dalla firma CMS. Verifica la catena PEC alla data firmata nel daticert. Confronta Message-ID, identificativo del gestore, mittente, destinatari e SHA-256 degli allegati in tutte le RdAC complete. Il controllo è documentale e resta distinto dal perfezionamento giuridico.
- Replay isolato dei file reali: G-05 ha due invii ricostruiti, rispettivamente con due e quattro consegne. G-15 ha tre notifiche storiche riscontrate e conserva il RG 792/2025. Le notifiche di G-15 non costituiscono esito delle buste di deposito. Due esecuzioni consecutive hanno scritto rispettivamente 2 e 0 righe per G-05, 3 e 0 per G-15.
- G-05: la verifica eIDAS della relata ha confermato integrità e catena fidata, con esito complessivo non determinabile e revoca non verificata. Due certificati dei gestori PEC sono scaduti dopo l'invio. Per usare il termine breve serve un riscontro storico sufficiente e il riscontro della relata e dei domicili digitali.
- Chromium sulla candidata con il risultato del replay privato dei dati identificativi: aperta la Lettura, espanso il riscontro della sentenza, verificati fonte, norme, azione e dubbio sul termine. Schermata nel verbale locale.
- Verifiche: 38 test superati. TypeScript e build Vite superati. Bundle versionato verificato contro 869 sorgenti e 330 asset. Graphify aggiornato. Nessuna modifica ai database dell'installazione attiva.

### 11/11/2026 — ricostruzione PEC dei depositi storici e controllo fonti

- Copia locale: il percorso di manutenzione ha riusato i repository di fascicoli, PEC, ricevute, Agenda, Scadenziario e anagrafiche. Il ruolo proviene dagli esiti originali e la data di apertura si conserva solo se documentata. Associazioni con più fascicoli candidati richiedono riscontro sui documenti.
- La PEC protocollata di un ente segue la classificazione già disponibile. I metadati della busta non la fanno apparire come ricevuta o come evento PST. Verificato il risultato nella casella locale dopo il nuovo controllo del messaggio.
- Il dettaglio Agenda tratta la mezzanotte segnaposto come orario da verificare anche nella riga derivata dalla PEC. Nel lettore condiviso, la descrizione «comunicazione di cancelleria» cede al file indicizzato o alla PEC intera quando manca il nome dell'allegato.
- I test del collegamento da remoto controllano separatamente udienza, ricezione e proposta del termine di costituzione. I test di classificazione, Agenda e apertura delle fonti sono stati eseguiti sulla candidata. Il verbale locale contiene i riscontri visuali e i limiti della ricostruzione.

### 11/11/2026 — ricerca PEC esatta per RG e anno nella copia locale

- Il filtro usa i campi RG già salvati dall'analisi PEC e dagli esiti di deposito. Rispetta la cartella selezionata e mantiene la ricerca testuale per gli altri criteri.
- Chrome sulla copia attiva, Cestino del gestore: Vicenza 1817/2026 restituisce due esiti, 1830/2026 uno e 1831/2026 uno. Prima della modifica 1831/2026 restituiva zero risultati. I ricorsi integrali e i dati delle parti restano da acquisire. G-15 sospeso.
- 42 test mirati superati. Graphify incrementale aggiornato a 1.763 nodi e 5.437 relazioni.

### 11/11/2026 — riconciliazione dei collegamenti PEC e apertura del fascicolo

- La ricognizione delle proiezioni storiche considera identificativi PEC con 24 o 64 cifre esadecimali. Ha riallineato 65 voci Agenda e 15 Scadenziario. Collegati 28 messaggi a fascicoli esistenti tramite RG, ufficio ufficiale, esito di cancelleria e RefID oppure originale PAT. Il registro letture ha ricevuto gli eventi per i 13 fascicoli interessati dai collegamenti. Nel perimetro controllato resta in Agenda una ricevuta amministrativa priva di RG.
- In Agenda e Scadenziario il fascicolo confermato fornisce l'ufficio concreto quando i vecchi metadati sono generici. In Chrome verificati il Tribunale di Palmi, il RG 699/2026, lo stato della proposta e l'apertura del decreto originale. Verificato a video anche il Presidio Milano RG 13817/2026 con due consegne e verifica della prova di deposito ancora aperta.
- TAR Calabria, sede Reggio Calabria, RG 425/2025. Completata la scheda preesistente con nove PEC e otto PDF verificati per impronta. Confermata l'identità con le istanze, la registrazione PAT e la sentenza n. 543/2026 pubblicata il 25/07/2026. Definizione registrata dal dispositivo. Nel browser verificati conteggio PEC, stato Da archiviare e apertura della sentenza.
- Il presidio del fascicolo confronta l'intero RG quando l'anno è noto e verifica i confini numerici prima di leggere i dettagli dei candidati. G-05 non propone più la PEC del RG 1617/2023 nel RG 161/2026. Il registro SQL conserva la distinta verifica documentale delle quattro consegne e il riscontro storico dei domicili resta da acquisire.
- Nel dettaglio fascicolo, riepilogo, riquadro economia e presidio usano lo stesso calcolo dei pagamenti. Il profilo locale sul G-05 passa da tre chiamate a una, con circa 3,3–3,9 secondi prima e 3,0 secondi dopo nel costruttore del payload. Il caricamento completo nel browser e gli aggiornamenti ripetuti delle sezioni restano da ottimizzare.
- 45 test su Agenda e Scadenziario superati. Altri 86 test superati nella suite di fascicoli, Lettura e PEC. L'asserzione frontend sul vecchio caricamento delle sezioni è stata allineata alla funzione in uso e il test ripetuto con esito positivo. Patch verificata. Graphify incrementale aggiornato. G-15 sospeso.

### 11 novembre 2026 – Persistenza locale della catena PEC e pannelli del fascicolo

- Lo studio locale dispone dei trigger di revisione su studio.db e sul registro delle letture. Backup SQLite verificati su D:. La modifica di prova dell'Agenda ha incrementato la revisione del solo fascicolo interessato ed è stata annullata nella stessa transazione.
- La sincronizzazione IMAP scrive nel repository SQL dello studio. Il collegamento usato dalla cronologia proviene dal registro PEC e distingue fascicoli con identico R.G. presso uffici diversi. Recuperate 36 attività su 11 fascicoli dopo confronto delle fonti. Il secondo passaggio ha trovato zero attività da recuperare nello stesso insieme.
- La Regia usa il catalogo SQL PEC per mostrare le accettazioni della cancelleria riferite al fascicolo. Un nuovo report invalida l'accettazione da riallineare, la ricevuta di un altro fascicolo rimane leggibile. La data proviene dalla ricevuta originale, con avviso se assente.
- La consultazione della Regia salva verifiche, slot e profilo quando cambiano i contenuti. Gli orari del ricalcolo da soli non riscrivono SQL o il mirror. Il calcolatore usa il lock della radice dati condivisa e la pagina unifica le richieste simultanee per la stessa sezione.
- Suite PEC e sincronizzazione 81 superati. Suite indice ricevute 13 superati e 8 PostgreSQL saltati. Suite salvataggio e pannelli 31 superati. Test JavaScript mirati 17 superati, typecheck e build completati. Verifica server locale, senza attestazione di produzione pubblica.
- In Chrome, Palmi RG 2208/2025: dall'accettazione nel pannello Deposito si apre la PEC e si legge EsitoAtto.xml, con codice 2, data 09/11/2026 11:29 e IdBusta 36929364. Nel confronto locale con sessione autentica i pannelli pronti Dettaglio e Regia hanno risposto in 29–62 ms e le impronte sono rimaste ferme.
- Controllo su 349 fascicoli, con zero riferimenti a fascicoli mancanti per Agenda, Scadenziario, PEC e indice ricevute dopo la rettifica dell'unica scadenza orfana. Decreto originale di Palmi RG 1733/2026 aperto in Chrome e voce del 10/09/2026 riscontrata nello storico, con il fascicolo corretto. Recuperate inoltre 9 date dall'EsitoAtto.xml originale, con aggiornamento dell'indice SQL e identità invariate. I 40 test su casi di ragionamento ed economia sono positivi. Ulteriori 11 test JavaScript su Scadenziario e collegamenti Agenda positivi.
- Verifica della sequenza notturna locale, 21:30–07:30. Due passi di lettura rinviati perché il coordinatore chiedeva lo stesso semaforo usato dai thread lettori e il recupero ordinario era classificato con priorità urgente. Il coordinatore ora delega il semaforo ai thread e il recupero usa la priorità del suo evento SQL. Il battito dello scheduler e il controllo dei pannelli sono in corsia infrastrutturale. Presidio documenti ed economia recuperato e giro periodico delle 23:43 completato. SentenzeWeb ha completato l'acquisizione delle 23:35 sul disco D:, con una sola pianificazione attiva sul PC.
- G-05, verifica del collegamento nel Presidio. Il pulsante relativo al deposito storico riapriva il fascicolo. Le consegne della sentenza di aprile devono essere distinte dal deposito di febbraio del ricorso. Il pannello verifica la sequenza delle date e apre il documento che usa come riscontro.

### 13 novembre 2026 — ripresa locale dopo arresto WSL

- L'ultimo boot precedente finisce il 12/11 alle 06:13; quello nuovo inizia il 13/11 alle 10:19. Nessuna evidenza di un giro automatico completo fra il 12 e il 13. Docker è ora ordinato dopo il montaggio della biblioteca normativa; il riavvio integrale del PC non è stato usato come collaudo.
- Il timer persistente SentenzeWeb scattava prima che la web app diventasse healthy, ma il collettore avvia un container isolato con la sola immagine distribuita e l'archivio pubblico su D. Rimosso il controllo di salute della web app dal runner mantenendo versione minima, mount e riserva; servizio reale concluso 10:49:02, batch completo, 0 nuovi. Timer delle 23:35 attivo. HUDOC ha completato il recupero del timer al boot alle 10:23:38.
- Il guardiano ha interrotto APScheduler durante la scrittura del battito; il vecchio lettore classificava una lettura vuota come data epoca zero. Il test riproduce il falso positivo. Battito ora sostituito in modo atomico; richieste del guardiano distinte dal normale stop, con escalation se i thread non si arrestano. Sette test guardiano/worker verdi e scheduler locale ricreato; app web rimasta attiva.
- Piano del 13/11 verificato in SQL e a video sulla copia locale: priorità, agenda, PEC, fascicoli e presidio economico. La sessione browser ordinaria ha ricevuto 403 dalla console amministrativa: il registro dei job è stato verificato direttamente in SQL.
- Gazzetta: il giro dedicato ha raggiunto tutte e sei le serie alle 11:10, senza atti nuovi. Separato dal lotto progressivo automatico, che in precedenza la scaricava in doppio e produceva timeout; assenza dal lotto verificata in test e nella coda reale successiva.
- Fonti ufficiali: PAT puntato alla pagina istituzionale; per Documentazione tributaria configurato solo il bundle del portale MEF con intermedio Sectigo verificato rispetto alle radici di sistema. Test HTTP 200 per entrambe e recupero SQL reale (run 4, 2 fonti, zero errori).
- Piano completo: 275 voci nello studio reale e 35 nello studio di prova, zero errori. Presidio: 328 fascicoli esaminati, 73 voci, zero errori.

### 14 novembre 2026 — RG 7646/2023, consultazione dei pannelli dal salvataggio

La prima consultazione dell’archivio dei pannelli da un processo appena avviato apriva SQLite anche per installare lo schema. Le letture per chiave e generazione ora si collegano in sola lettura; le operazioni di scrittura mantengono la preparazione dello schema. Il test di regressione verifica la consultazione di un pannello già salvato durante una transazione di scrittura concorrente e l’assenza di inizializzazione quando il file manca. Suite mirata: 39 test superati.

Verifica su Chrome e sulla copia locale. Dopo un riavvio del worker, il primo Quadro ha risposto in 1.734 ms, la Lettura aperta in 46 ms e il Quadro successivo in 27 ms, secondo il server. I due pannelli concordano su accoglimento, pubblicazione del 02/02/2024, termine lungo del 02/08/2024 e controllo della consegna della notifica. La prima apertura richiede ulteriori misure e il deploy non è stato ancora verificato.

### 14 novembre 2026 — RG 7646/2023, consegna del risultato prima della registrazione della consultazione

La profilazione locale ha isolato 224 ms nel commit SQLite che aggiorna la consultazione di un pannello già pronto. Il server ora invia il risultato valido e registra la consultazione alla chiusura della risposta. La coda per un pannello da preparare continua a registrarsi prima della risposta. Suite dei pannelli pronti: 40 test superati.

Prova in Chrome dopo il riavvio del worker. Primo Quadro 896,5 ms e Lettura 43,1 ms nei log. Accoglimento visibile a 1,81 s dall’avvio della navigazione, riscontri di Lettura visibili a 1,38 s dall’azione di apertura. Esito, fonte, termine lungo e verifica sulla consegna confermati. L’accesso iniziale completo resta da migliorare e il deploy resta aperto.

### 15 novembre 2026 — apertura della PEC esatta dal fascicolo

Nel RG 2539/2025 il collegamento alla comunicazione dell'8 ottobre apriva la casella e selezionava un altro messaggio quando l'identificativo richiesto era oltre la prima pagina. Il lettore puntuale già disponibile ha mostrato la comunicazione corretta e aperto l'allegato 20708622s.pdf. I collegamenti diretti ora passano da quel lettore in sola lettura, preservando l'accesso esplicito alla casella. Il test HTTP verifica il reindirizzamento, l'identificativo e l'accesso alla casella. Verificato in Chrome sulla candidata locale: l’apertura del collegamento ordinario ha portato alla comunicazione esatta e il pulsante Leggi ha aperto il visualizzatore dell’allegato. Verifica in produzione da registrare.

### 15 novembre 2026 — RG 792/2025: rinvio sostituito dalle note

Il verbale del 2 novembre, aperto nel lettore del fascicolo, rinvia al 21/12/2026 e sostituisce la comparizione con note entro il termine perentorio del 16/12/2026. Il termine era già registrato dal motore documentale. La PEC dello stesso atto aveva lasciato una seconda voce operativa del 21/12, in agenda e scadenziario. Il presidio di rettifica riusa i due fatti verificati dello stesso documento e l'identità della PEC. Ritira gli avvisi automatici pertinenti con traccia e fonte. Lo stesso esito impedisce al presidio documentale di ricreare la comparizione dalla copia del verbale. Il giorno assegnato per le note vale come data d'udienza ai sensi dell'art. 127-ter c.p.c. Il caso reale e il caso negativo con una PEC diversa o una nota modificata sono stati riprodotti. Verifica dell'applicazione in agenda e della rappresentazione a video da registrare.

### 15 novembre 2026 — RG 425/2025: decisione amministrativa e data della sentenza citata

La Lettura attribuiva al TAR il 25/01/2024, data della sentenza di lavoro oggetto del giudizio di ottemperanza. Il PDF del TAR 202600543_01.pdf indica la decisione in camera di consiglio del 30/06/2026 e l'improcedibilità per sopravvenuto difetto di interesse, con spese compensate. La sentenza non contiene un'attestazione leggibile della data del deposito. La motivazione precisa che il giudice non ha accertato il pieno soddisfacimento del credito, in mancanza di prova documentale dell'accredito. L'estrattore salva data e motivo dal provvedimento. Quadro e Lettura usano gli stessi campi. Nei prossimi passi il motore seleziona giurisdizione e grado prima di applicare la regola per le impugnazioni. Per l'amministrativo indica il registro PAT come fonte della decorrenza e gli artt. 35, 87, 89, 92 e 100 c.p.a. secondo la circostanza. Il collaudo automatico riproduce data, esito e norme. Prova a video della candidata e pubblicazione ancora da registrare.

### 15 novembre 2026 — allineamento delle due installazioni

- RG 7646/2023, 2.489.3 locale. Quadro e Lettura mostrano accoglimento, decisione del 01/02/2024 e termine lungo decorso il 02/08/2024. Fonte «Sentenza (originale notificato).pdf»; artt. 324, 327, 434 c.p.c. Richiesta della Lettura preparata 116 ms lato server. Sul server 2.488.0 il Quadro risultava in aggiornamento e senza esito del dispositivo.
- RG 1100/2026. Riaperte a video la liquidazione di € 1.030,00 con fonte e la bozza PF-2026/086 da € 1.233,88. Segnalazione residua sul termine di opposizione proposto per il 01/06/2026. La correzione usa la stessa regola dello Scadenziario per mantenere la data nello storico e apre direttamente la PEC indicata nei riscontri.
- RG 1477/2026. Conto economico locale «Versato € 21,50», ricevute PDF e XML. Apertura dell'XML verificata. La correzione economica interviene sull'avviso sulle spese solo quando la Lettura identifica la sentenza della causa.
- RG 425/2025. Il 30/06/2026 il TAR ha dichiarato l'improcedibilità per sopravvenuto difetto di interesse. Esito e motivazione corrispondono in Quadro e Lettura locale. L'assenza di ricevuta nel fascicolo definito non genera un ordine di versamento. Il riscontro rimanda al fascicolo PAT e alla prova di pagamento o esenzione.
- Il trigger del registro invalidava la proiezione del fascicolo quando si salvava l'esperienza ricavata dalla stessa Lettura. La prova di regressione conserva l'impronta in questo caso e la cambia quando scrive il motore documentale.
- La CI 43659149157 ha completato 91 job core. Il rapporto 14139574485 ha bloccato il rilascio sul perimetro di copertura. Il perimetro è dichiarato al commit baseline e all'impronta del repository SQLite di revisione Lex. Le nuove prove coprono migrazione delle decisioni storiche, contatori, mancato accesso alle fonti e proprietà del ruolo amministratore. Nessuna modifica al controllo o alle soglie. Verifica in produzione ancora aperta.

### 15/11/2026 — RG 7646/2023 e proiezioni dei fascicoli

- In produzione 2.489.4 Quadro e Lettura mostrano Accoglimento, decisione del 01/02/2024 e termine lungo decorso il 02/08/2024. La guida 220050 mostra il riepilogo e le spese compensate. Il Quadro indicava ancora una notifica della sentenza da verificare ai fini del termine breve.
- Collaudo a video locale nella 2.489.5. Quadro e Prossimi passaggi mostrano il riscontro storico per la stessa sentenza. La notifica del decreto ex art. 415 c.p.c. rimane distinta. La guida espone scheda 220050 e dispositivo economico. La proiezione degli obblighi usa gli identificativi dell'originale e delle copie, senza nuove assunzioni sulla consegna.
- Durante il collaudo locale l'archivio SQLite dei pannelli conteso ha fatto attendere alcune richieste per circa 10 s. La correzione riduce l'attesa di accodamento sul thread web, rende consultabile l'ultima Lettura salvata mentre la registrazione è occupata e invalida i pannelli dipendenti nella stessa transazione che aggiorna la sorgente. Nuova immagine e verifica in produzione ancora da completare.

- La 2.489.5 è risultata operativa e verificata in produzione nel RG 7646/2023. Restava possibile che una sintesi già salvata o una checklist prodotta mentre la Lettura era in preparazione desse una risposta precedente.
- La candidata 2.489.6 prepara anche i Passaggi in sfondo, esclude conseguenze generiche e persistenza definitiva senza Lettura, e invalida i dipendenti a ogni nuova impronta della fonte. La sintesi storica degli obblighi prende le identità dal pannello salvato soltanto se orari, contenuti e profilo sono compatibili. I test mirati coprono attesa, cambio di impronta e riscontro divergente. Da collaudare in esercizio.
- La 2.489.6 e5e2f403 è attiva su copia locale e produzione. Sul RG 7646/2023 verificate in Chrome la scheda 220050, la sentenza, il termine lungo decorso del 02/08/2024 e la stessa conclusione in Quadro e Lettura. Il registro online prima e dopo la consultazione è identico. Il dettaglio locale riproponeva la notifica storica come azione.
- La candidata 2.489.7 proietta il risultato corrente della Lettura anche nel dettaglio degli obblighi di notifica. La voce storica resta nei Riscontri con la fonte; una notifica riferita a un altro documento o a un'altra finalità resta distinta. La prova sulla proiezione locale del RG 7646 ha conservato il decreto art. 415 già notificato. Nel RG 3302 la riconciliazione conserva le relate omonime con identificativi distinti e lo storico delle versioni.
- La 2.489.7 mantiene la versione del risultato persistito della 2.489.6. Le modifiche di questa release ricompongono il dettaglio e riguardano le scritture di riconciliazione. Le impronte continuano a cambiare quando cambiano la fonte, il giorno operativo o le regole che alterano il risultato archiviato.
- La candidata 2.489.8 prepara le note scritte dalla conclusione archiviata, con identità del provvedimento, termine di deposito e data dell'udienza sostituita. Non propone bozze per termini passati, adempimenti già eseguiti o conclusioni dubbie. Passaggi e redazione usano la stessa bozza, aperta nell'editor con conservazione delle modifiche e senza duplicare il documento. Sul RG 792/2025 il PDF 12631033s.pdf collega l'udienza sostituita del 21/12/2026 al termine perentorio del 16/12/2026, con richiamo all'art. 631 c.p.c. Da verificare sulla candidata attiva.

### 15/11/2026 — Pertinenza delle date negli allegati PEC e impronta delle bozze

- Problema visto a video. Una data di udienza estratta da due buste PEC compariva tra i dati da confermare di un altro fascicolo. L'analisi degli originali ha trovato lo stesso decreto in entrambe le buste, con un altro ruolo. Il decreto della causa aveva il proprio termine per le note scritte ex art. 127-ter c.p.c.
- Il motore documentale attribuisce la data alla singola sezione del testo MIME, individua l'autorità giudiziaria e il ruolo nell'intestazione del provvedimento. Un ruolo univoco e diverso esclude la data da conferme e scadenze e conserva il motivo nel registro. Le date della fonte pertinente restano utilizzabili. Il presidio riapre una volta le buste già lette che alimentano date giudiziali e usa il testo archiviato.
- Verifica sui testi acquisiti dei due allegati e del decreto pertinente. Entrambe le date estranee sono respinte con prova di ruolo, anche con il giorno indicato fra le date note. Il termine del decreto pertinente resta verificato. La prova automatica usa due allegati all'interno della stessa busta per verificare il confine tra le fonti. Collaudo della proiezione in Chrome sulla nuova immagine da eseguire.
- La bozza di Redazione del caso di trattazione scritta è stata aperta in Chrome sulla copia locale e sulla copia online. Identificativo, contenuto in chiaro e marcatore dell'unica bozza risultano uguali. L'Editor registra da questa candidata due impronte distinte per contenuto e file cifrato.

### 15/11/2026 — Ufficio dell'intestazione e precedenti citati nel corpo

- In Lettura una citazione giurisprudenziale in un ricorso escludeva tutto l'atto. Il ricorso rimane disponibile al ragionamento se il numero di ruolo incompatibile è citato fuori dall'intestazione. La citazione resta respinta come dato del fascicolo. Le incompatibilità provate dall'intestazione continuano a escludere la fonte.
- Una prova sui testi archiviati, prima dell'installazione della candidata, ha recuperato il ricorso e la posizione attiva del cliente. Il termine per la memoria difensiva risulta a carico della controparte. Il controllo della consegna PEC resta separato e usa il relativo riscontro documentale.
- Un giro che aggiorna letture e catalogo esegue l'allineamento degli obblighi di notifica in chiusura, dopo la consegna dei fatti ai presìdi. Il giro di sola riconvalida mantiene l'allineamento. La modifica evita il doppio calcolo sul medesimo giro prima e dopo il catalogo.
- Test mirati di pertinenza e riconvalida superati. Restano da eseguire la prova di apertura della Lettura sulla nuova immagine e il confronto in produzione.
- Il modello verifica l’identità dell’invio e delle ricevute storiche mediante le impronte archiviate. Per un ordine relativo al ricorso e al decreto, trova l’unico ricorso pertinente e il decreto nella stessa spedizione. La Lettura dà conto della consegna e apre l’originale PEC, con l’indicazione dei controlli di validità rimasti. Provato sui dati salvati e con i casi automatici di prove congiunte e incomplete.
- Il primo deploy della regola sugli allegati ha fermato il rilascio al test di compatibilità delle epigrafi. La nuova versione del motore conserva tutte le precedenti combinazioni compatibili con il suffisso della regola PEC. La prova storica di compatibilità fa parte del collaudo mirato.

### 15 novembre 2026 — Contratto della rotta degli obblighi di notifica

La 2.489.15 ha superato il controllo locale del pannello Notifiche e i 96 test mirati. La CI 43707954577 ha fermato la pubblicazione perché il contratto generato manteneva i riferimenti alla rotta precedente. Nella 2.489.16 sono stati rigenerati OpenAPI e la mappa degli endpoint. Il collaudo del rilascio in produzione resta aperto.

### 15 novembre 2026 — Dati di Guida pratica e Redazione guidata

Il riquadro della Redazione trattava come assenti il valore all’iscrizione e il contributo unificato già verificato nell’applicazione. Mostrava come futura anche una data passata. La Guida pratica si dilatava per l’altezza della colonna accanto. La 2.489.17 condivide i dati salvati della Lettura e del Conto economico e adegua l’altezza della Guida al contenuto. Il registro delle prove documenta il collaudo di valore, udienza e contributo.

- **15/11/2026, candidata 2.489.18.** Aggiunta la prova della catena del valore dalla Nota d’iscrizione archiviata fino alla fonte mostrata nella Lettura. La CI della 2.489.17 ha superato la suite funzionale e ha bloccato il deploy nel confronto della copertura critica (31725/38100 contro 31722/38095).

- **15/11/2026, candidata 2.489.19.** Sul RG 1270/2023 la nota già registrata attribuisce € 500,00. In Redazione il dato si vede con il link, la Testata mostrava ancora «Valore non indicato». La proiezione riusa ora il fatto verificato senza aspettare tutta la Lettura. Anche un aggiornamento parziale di Registro conserva il dato. Se manca la Lettura, la Guida mostra i fatti salvati, mentre una conclusione sulle udienze richiede il suo riscontro. Test di proiezione SQL, disaccordo e aggiornamento parziale, prova con dati reali in preparazione.

- **15/11/2026, candidata 2.489.19.** Conservata la compatibilità della Redazione con le proiezioni che contengono solo Economia. I test della proiezione parziale e del recupero del Conto economico passano. Gazzetta Ufficiale ripristinata in produzione dai sommari ufficiali già in archivio, con 1.833 atti. La Panoramica indica l’eventuale ritardo dell’aggiornamento e offre il collegamento ufficiale quando l’archivio è vuoto. La pagina completa conserva i dettagli delle singole serie.

### 15/11/2026 · Fonti ufficiali del Notiziario e verifiche documentali (2.489.20)

- Panoramica → Notizie utili → Stato delle fonti ufficiali. Il server perdeva il flusso di quattro fonti e il riepilogo accorpava tutte le anomalie sotto «non raggiungibili». Il ripristino del 15/11 ha reintegrato 160 voci pubbliche in produzione; in Chrome a larghezza 430 px sono tornati visibili 101 elementi della Serie generale, 17 della Corte costituzionale, 30 della Gazzetta UE e 12 del CNF. Il nuovo riepilogo distingue l’archivio consultabile dal controllo non riuscito. Le fonti della Gazzetta rimandano agli indici ufficiali leggibili.
- Il feed EUR-Lex rispondeva HTTP 202 con una pagina di controllo. Il server di produzione ha acquisito 15 risultati tramite Cellar, dell’Ufficio delle pubblicazioni dell’Unione europea, con data di pubblicazione e collegamento ufficiale. Cinque elementi mancavano nell’archivio. Si mantiene lo stesso identificativo quando è disponibile il CELEX e si conservano descrizione ed eventuale verifica già archiviate. Prova di regressione: test del feed 202 in `tests/test_notiziario_giro.py`. I timeout diretti verso la Gazzetta italiana e la risposta HTTP 403 dal CNF restano riprodotti dal server.
- Il confronto del nominativo usa l’identità del cliente nello stesso originale e con la stessa impronta prima di confondere coassistiti e grafie discordanti. Nei fascicoli definiti o archiviati la sola intestazione del provvedimento documenta il magistrato dell’atto. La prova esplicita di sostituzione mantiene il percorso di confronto. Gli originali e i dati dello studio restano distinti. Prove di regressione in `tests/test_discordanze_letture.py`. La presa visione dell’avvocato resta separata dal riscontro automatico.

### 15/11/2026 · Prove distinte per originale e stato della coda (2.489.21)

- La proiezione canonica destinata ai pannelli deduplicava correttamente i nominativi ma conservava talvolta il primo co-ricorrente sotto una copia e il secondo sotto un'altra. Il verificatore dei nomi usa i fatti salvati per originale e impronta. Il confronto non rilancia l'OCR. Prova reale in sola lettura sui fascicoli 2026/265 e RG 1548/2023, con entrambi gli originali aperti in Chrome: la decisione riprodotta dai fatti salvati supera i due avvisi.
- Il contatore usa la scadenza della presa in carico per le letture in corso e mostra a parte i fascicoli in coda. Un fascicolo in attesa non ritarda la consultazione delle verifiche già pronte per le altre pratiche. Il test del registro distingue l'evento appena accodato da quello preso in carico.

### 15/11/2026 · Primo accesso al RG 7646/2023 (2.489.22)

- In Chrome locale, durante l'aggiornamento il Quadro ometteva il termine lungo del 02/08/2024 visibile nell'ultima Lettura. Il Quadro ora riprende il termine decorso e la norma dalla stessa Lettura e li qualifica come riscontro della lettura precedente. Le proposte di adempimento rimangono legate alle fonti correnti.
- Il trigger SQL di `letture_eventi` incrementava l'impronta consultiva al solo rinnovo della prenotazione. Si escludono il rinnovo e il timestamp tecnico dalla verifica degli aggiornamenti, mantenendo le variazioni effettive nel fascicolo interessato. La prova di regressione cambia la prenotazione e poi lo stato della coda, confrontando anche l'impronta di un altro fascicolo.

### 15 novembre 2026 · Piano del giorno e Controllo Studio

Nel collaudo locale il Piano personale riportava zero attività immediate e 235 attività da assegnare. Il database del Piano ne conservava tre immediate in coda allo studio, tra cui il termine perentorio del RG 901/2026. Il Piano espone il conteggio delle attività P0 aperte senza assegnatario leggendo le stesse righe già materializzate, con collegamento a Controllo Studio.

Sul RG 795/2026 la voce di cancelleria del 21 ottobre «Fissazione termine per note in sostituzione udienza» era registrata nello scadenziario storico come udienza e il Piano chiedeva di registrarne l’esito. La regola comune riconosce il termine perentorio di deposito ex art. 127-ter c.p.c. dal profilo del termine o dalla modalità e dal testo dell’evento. Dopo la scadenza del termine, la priorità richiede di controllare la prova dell’adempimento e il provvedimento successivo. Il Piano conserva la data legale quando è distinto un anticipo organizzativo.
Nel RG 957/2026 la scadenza del 19 novembre e la riga di agenda erano collegate dallo stesso identificativo dell’appuntamento. Entrambe le superfici presentavano la stessa trattazione scritta due volte e Controllo Studio proponeva anche la preparazione di un’udienza. La presentazione riusa il collegamento al termine documentato per mostrare un solo adempimento. Il dettaglio usa la qualificazione del termine anche quando la tipologia storica conservata nello scadenziario è «UDIENZA».
Sul RG 1733/2026, dopo l’aggiornamento del Piano, la riga indicava il 10 dicembre nel titolo e il 15 settembre come termine decorso. Nel record era rimasta la precedente data tecnica di calcolo. Le viste usano la data corrente dello scadenziario e conservano un orario legale calcolato solo quando corrisponde allo stesso giorno. Il motore di modifica distingue l’opposizione alla trattazione scritta dal successivo termine per il deposito, anche per i termini storicamente salvati come udienza.
Il collegamento della data aggiornata sul RG 1733/2026 riapriva il decreto di settembre. L’originale documentava il termine precedente. La fonte attiva segue l’identificativo della PEC di modifica registrato per il giorno corrente del termine. Il decreto precedente resta tra gli atti del fascicolo.

### 15 novembre, Quadro del fascicolo e preparazione in background

- Sulla versione locale 2.489.29 il RG 7646/2023 mostra in Quadro e Lettura lo stesso esito, il termine lungo decorso e il passo sulle eventuali impugnazioni. La Guida pratica conserva la scheda 220050. Il primo accesso ha mostrato la cornice a circa 3,9 secondi e i risultati entro 12,3 secondi, con l’Agenda ancora in aggiornamento.
- Nella candidata 2.489.30 il Quadro accoda il calcolo quando manca la proiezione. Il browser vede l’ultimo Quadro disponibile, ricomposto dalla Lettura, anche dopo un tentativo fallito del calcolatore. I cambiamenti ricevuti mentre la scheda del fascicolo è nascosta restano accodati. Una prova isolata copre accodamento, riuso e recupero del Quadro. I 13 test JavaScript della coda, compresa la prova di visibilità, sono passati. La prova a video della candidata e la pubblicazione sono ancora da registrare.

### 16 novembre 2026 · Data di consegna dei depositi civili

- Nel fascicolo `5E712C67`, Priorità dello studio mostra il termine del 29/10 come scaduto. Dal dettaglio della priorità si apre la PEC contenente il provvedimento. Nel fascicolo il deposito accettato compare al giorno di inserimento della busta importata. Il Daticert firmato della ricevuta attesta una consegna in una data precedente, e l'esito di cancelleria indica un'altra data.
- Lettura, cronologia e pannello Deposito riusano la data della ricevuta collegata per la busta importata. Il controllo degli adempimenti usa la consegna documentata. La sola data di invio o di registrazione non alimenta più una chiusura automatica. Art. 196-sexies disp. att. c.p.c. e [fasi ministeriali del deposito](https://www.giustizia.it/giustizia/it/mg_1_8_1.page?contentId=SDC1422340), consultate il 16/11/2026.
- 88 test mirati su Lettura e deposito superati. La corrispondenza con il singolo termine di trattazione scritta e il collaudo sul rilascio sono ancora da verificare.
- In locale aperta la cronologia con la consegna del 29/09 e l'accettazione del 30/09. La vista Cancelleria mostra la stessa busta e il relativo esito. In Agenda del fascicolo `795C50AC` il decreto apre la stessa bozza delle 14:00 già presente nei Prossimi impegni e nel pannello esteso. Il presidio non propone una seconda creazione. Altri cinque fascicoli con un presidio precedente sono stati aperti e le due viste dell'Agenda rimandano allo stesso termine in ognuno.
- Il rilascio precedente ha trattenuto la coda attendendo la CI di un commit sostituito. Il gate del deploy ora ricontrolla il commit in testa al branch durante l'attesa. Le verifiche del branch corrente restano obbligatorie. 14 test sulla catena CI/CD e 97 su depositi, Lettura e Agenda superati.

## 16 novembre 2026 — runner CI Ubuntu 26.04

I log del gate obbligatorio (job 133168384226) e del deploy (job 133168384754) del commit `3c832afb` attestano l’uso di Ubuntu 26.04 e il successo di entrambi. I workflow ora selezionano `ubuntu-26.04` esplicitamente. La matrice firmatario conserva gli otto nomi dei check attesi. Verifica prima del commit con confronto strutturale YAML e contratto dei check. Esito del nuovo deploy da documentare dopo l’esecuzione.

## 16 novembre 2026 — catalogo v34, provvedimenti, atti difensivi e buste PCT

Verifica sugli originali e sul testo SQL di tre fascicoli. Il titolo della memoria può trovarsi nella stessa riga del tribunale e della sezione. L'avviso amministrativo riporta l'art. 89 c.p.a. e la nota dell'Ufficio scolastico la formula di trasmissione. Il decreto del presidente assegna il ricorso al giudice. La nota di Avvocatura e la memoria della PA usano l'art. 417-bis c.p.c. L'invito alla rettifica espone l'anno chiesto dal tribunale. Le copie MIME hanno oggetto di deposito, destinatario di giustizia e allegato Atto.enc. La categoria resta distinta dalla ricevuta di consegna o accettazione. Prove sintetiche in `tests/test_catalogo_casi_reali.py`. Verifiche a video e deploy da registrare.

## 16 novembre 2026 · Ripresa del collaudo locale e catalogo v35

- L'indice operativo condiviso dei 320 fascicoli attivi è stato salvato alle 13:35. Alla successiva apertura autenticata la Panoramica ha ancora mostrato il quadro parziale delle 13:14. Notizie utili ha mostrato 34 schede e 5 collegamenti ai fascicoli, dopo una risposta del server in 100,4 secondi. L'ultima scheda verificata visibile era dell'11 novembre. Nel candidato la lettura delle preferenze del notiziario usa una connessione consultiva e salta l'inizializzazione dello schema. Un test con transazione di scrittura concorrente verifica che la preferenza già salvata resti leggibile.
- Una classificazione Lex superata viene risolta automaticamente quando la struttura della busta PCT è documentata. La classificazione precedente resta nell'audit. Una rilettura esplicita conserva una sola risoluzione. Le specifiche vigenti all'epoca dei documenti del RG 821/2024 e quelle efficaci dal 30 settembre 2024 distinguono la busta dalle ricevute. [Provvedimento DGSIA del 16 aprile 2014](https://www.giustizia.it/giustizia/it/mg_1_8_1.wp?contentId=SDC1007352), [circolare ministeriale sull'efficacia delle specifiche 2024](https://www.giustizia.it/giustizia/it/mg_1_8_1.page?contentId=SDC1422812).
- Passati i 39 test mirati su Panoramica, Notizie utili e catalogatore. Restano aperti il tempo della prima apertura, il passaggio dalle acquisizioni alle Notizie verificate e la prova a video delle due buste reali con il catalogatore v35.
- Dopo l'attivazione locale, entrambe le buste reali `EF0CC99C` e `1B0F2477` del RG 821/2024 sono state ricatalogate dal testo già persistito con confidenza 99. In Chrome risultano distinte dalle rispettive copie non crittografate. Il catalogo mostra 45 documenti pronti e nessuno da verificare. Nella prova dell'autocertificazione, il collegamento al D.M. 44/2011, art. 13 è visibile. L'estratto «Oggetto» e le fonti generiche sul profilo lavoro rendono ancora poco evidente il riscontro puntuale della busta.
- Dopo il rilascio locale del percorso consultivo, la GET di Notizie utili è scesa a 1,05 secondi e le 34 schede sono comparse in Chrome. Il quadro completo di Panoramica ha richiesto 244,8 secondi, di cui 237,4 per la posta. La revisione successiva legge le due caselle SQL tramite il lettore consultivo esistente e misura separatamente PEC, posta ordinaria e presidio. Il collaudo della revisione con le caselle reali resta aperto.
- Alle 14:10, sulla stessa copia autenticata, il ricalcolo della Panoramica ha risposto in 905 ms e l'aggiornamento esplicito in 681 ms. La schermata mostra il quadro completo e il conteggio invariato di 724 PEC da esaminare. Notizie utili ha risposto in 283 ms. Rimane da ricontrollare in presenza di contesa I/O prolungata.
- Nel RG 7646/2023 il Quadro e la Lettura mostrano lo stesso accoglimento, il controllo delle eventuali impugnazioni a registro e il termine lungo del 02/08/2024. Nei Riscontri della Lettura sono visibili la sentenza n. 472/2024, il timbro del 02/02/2024 e gli artt. 327, 324 e 434 c.p.c. Il Quadro mostra ancora un calcolo delle notifiche in attesa, mentre Lettura mostra evidenze storiche. Tempi al primo accesso e coerenza del pannello Notifiche ancora da collaudare.
- In Chrome il Piano del giorno distingue «Priorità assegnate a te» dalle 8 urgenze di studio da assegnare. Le schede mostrate hanno una sola etichetta «Da confermare». Il nuovo bundle è stato servito dalla copia locale e la verifica di provenienza ha controllato 872 sorgenti e 322 asset. Controllo Studio mostra il termine del 6 ottobre sul RG 901/2026 come perentorio, ma il dettaglio richiede ancora di rileggere l'ordine. Il lettore del documento collegato è rimasto in caricamento durante la prova.

## 16 novembre 2026 · Quadro, prova del deposito e Notizie utili

- Quando la sintesi delle notifiche deve essere riallineata, il Quadro riusa i riscontri storici documentati nella Lettura e rinvia al pannello Notifiche per gli altri obblighi. Riscontro in Chrome sul RG 821/2024. Sul RG 7646/2023 la prima GET del Quadro ha impiegato 146 ms. L'esito, il termine lungo del 02/08/2024 e i riferimenti al decreto e alla sentenza risultano visibili. Nel dettaglio Notifiche le ricevute candidate potevano produrre erroneamente «Completato» nella tappa della prova. Corretto e verificato nei test. Resta la verifica della nuova tappa in Chrome.
- Per le due buste PCT del RG 821/2024 la versione v36 riusa il testo salvato, espone oggetto MIME, destinatario di giustizia e allegato Atto.enc e collega le fonti pertinenti alla busta. Due righe SQL aggiornate con confidenza 99. Nessuna rilettura degli originali nel ricalcolo. La busta resta distinta dalla consegna e dall'accettazione.
- RG 901/2026. Il decreto originale fissa il deposito delle note al 06/10/2026 ore 14:00. Le note riferite a quella data sono agli atti. La prova della consegna e l'esito di cancelleria restano da collegare. Le priorità indicano le prove puntuali da cercare e il controllo del provvedimento successivo. [Testo ufficiale dell’art. 127-ter c.p.c.](https://www.normattiva.it/atto/caricaDettaglioAtto?atto.articolo.numero=3&atto.articolo.sottoArticolo=1&atto.articolo.tipoArticolo=0&atto.codiceRedazionale=24G00183&atto.dataPubblicazioneGazzetta=2024-11-11)
- Le Notizie utili possono riusare la verifica pubblica quando l'archivio legale attesta la pubblicazione e coincidono fonte, URL, titolo, data e testo. La pianificazione inoltra fino a cinque acquisizioni recenti alla coda legale esistente. Il giro locale ha acquisito 15 pubblicazioni del 16/11 e analizzato cinque voci. Due approvate, tre chiuse e nessuna pubblicata nella coda al momento della prova. Il notiziario verificato aveva ancora 34 voci, con l’ultima dell’11/11.
- Suite mirate passate, comprese le regressioni su riscontri del Quadro, catalogo, priorità, riuso delle fonti e stato della prova di notifica. Candidato locale 2.489.32, online 2.489.31. Rilascio del candidato ancora aperto.

- Prove salvate in Chrome dopo il login. Sul RG 821/2024 la scheda mostra i tre riscontri MIME e un solo riferimento ufficiale, D.M. 44/2011, art. 13. Sul RG 901/2026 il dettaglio delle Priorità espone i riscontri mancanti e apre il decreto originale con le ore 14:00. Sul RG 7646/2023 la tappa «RAC, RdAC e deposito prova» distingue i candidati dalla prova collegata al singolo adempimento.
- Il pubblicatore ordinario, avviato in locale, ha pubblicato due voci della coda generale. Una coincideva con un'acquisizione del notiziario del 16/11 ed è stata riusata con prova ufficiale. In Chrome risultano 35 schede e il filtro «Pubblicate da ieri» apre quella pubblicazione EUR-Lex. Lo stesso giro pianificato è stato esteso per passare al pubblicatore soltanto le nuove revisioni ammissibili e riusarne i risultati, con un limite di 45 secondi per il passaggio di pubblicazione.
- Graphify, mappa circoscritta ai percorsi verificati, 37 file, 2.598 nodi e 8.245 archi. Restano da coprire il collaudo completo di tutti i fascicoli e generatori di bozze, il riallineamento degli archivi e la verifica del rilascio online.

- RG 901/2026, esito aggiornato dopo il riscontro nel registro del deposito. Il documento firmato A9F2D1DC è collegato alla busta BBFA0245 per identificativo. Consegna del 30/09/2026 alle 11:27 e successiva accettazione di cancelleria. Il pannello Deposito mostra l’accettazione. Il motore v22, eseguito sui dati reali già indicizzati, riconosce l’adempimento riferito al decreto 599A9B2E e al termine del 06/10/2026. Le conclusioni del 03/11 e 23/11 hanno fonti diverse e la stessa ricevuta non le soddisfa.
- Prossimi passaggi. Nel RG 901/2026 rilevate una ripetizione per le note del 23/11 proveniente dallo Scadenziario e una per il deposito delle graduatorie del 16/11 proveniente da una bozza. Il riconoscimento dei termini per le note riusa il parser di cancelleria, che comprende anche le riassegnazioni. La ripetizione relativa alle graduatorie va ancora risolta.

- RG 901/2026, prova della riconciliazione. La richiesta al flusso nativo di preparare la sola Lettura ha completato nel database la scadenza del 06/10 con tracciato del deposito. La scadenza annullata duplicata è rimasta nel registro. In Chrome la Lettura espone «già fatto», il decreto, la consegna e l’accettazione. La ricerca 901/2026 nelle Priorità conserva il termine del 23/11 e non presenta più quello del 06/10. In Prossimi passaggi le note del 23/11 compaiono una volta. Acquisite le prove `IUSENTRA-RG901-lettura-adempimento-documentato.jpg`, `IUSENTRA-RG901-priorita-dopo-riconciliazione.jpg`.
- Per le conclusioni che hanno la prova strutturata del deposito, la Lettura espone «adempiuto» e omette la rimessione in termini, che la scheda storica precedente mostrava anche per il deposito tempestivo. L’esito positivo di 105 test su ragionamento, adempimenti, coerenza dei termini e Lettura copre la riconciliazione. La successiva verifica mirata copre la resa del termine adempiuto.
- Il giro di Notizie utili sulla copia locale ha concluso la verifica delle nuove revisioni disponibili, con 35 schede e una pubblicazione del 16/11 a video. La prova a video non copre ancora il recupero automatico di tutte le fonti e la qualità operativa di tutte le sintesi. È aperto il collaudo della Gazzetta e della Corte costituzionale.
- Mappa Graphify aggiornata per questa tranche, 44 file, 2.771 nodi e 8.655 archi. Controllo online delle 15:05, versione 2.489.31. Copia locale alla 2.489.32. Commit, deploy e parità degli archivi ancora aperti.

- Collaudo finale di questa tranche. Dopo il ricalcolo del solo pannello Lettura del RG 901/2026, in Chrome il termine mostra «adempiuto» con decreto, ricevuta, accettazione e norme. La raccomandazione di rimessione in termini è assente su questa scadenza. Lo stato è rimasto completato alla successiva riapertura. Passati anche i due test mirati sulla prova esatta e la sua proiezione. La suite del notiziario e del pubblicatore ha passato tutti i test con la modalità monostudio prevista dalle fixture. La prima esecuzione aveva ereditato la modalità multistudio dell’immagine e aveva restituito errori di contesto tenant.

## 16 novembre 2026 · RG 901/2026, proposta graduatorie

- La bozza per le graduatorie e la conclusione della Lettura provengono dalla stessa PEC. L'ordinanza del 4 novembre, documento C56F543B, assegna alla parte ricorrente ulteriori dieci giorni. Il termine operativo è il 16 novembre. Il deposito delle note del 23 novembre alle 14:00 ha una prescrizione distinta nello stesso provvedimento.
- La Lettura v42 accorpa solo una bozza e una conclusione con lo stesso messaggio di origine, la stessa data e un solo ordine di deposito. Usa il testo più completo della prescrizione insieme al riferimento al provvedimento e al collegamento allo Scadenziario. La bozza esistente resta disponibile con «Visualizza fonte», «Conferma scadenza» e «Scarta». Nessuna modifica alla decisione registrata nella bozza.
- Superati 60 test su Lettura e termini. Ripreparato il solo pannello Lettura del RG 901/2026. Verificati in Chrome l'ordinanza, il passaggio unico e l'apertura della bozza. Dalla vista integrata lo Scadenziario apre ancora il riquadro generale delle proposte, con la voce delle graduatorie in testa. Screenshot `IUSENTRA-RG901-graduatorie-proposta-unica.jpg`, `IUSENTRA-RG901-graduatorie-scadenziario.jpg` e `IUSENTRA-RG901-graduatorie-ordinanza.jpg`.
- L'ordinanza dà atto delle note del 21 ottobre e giudica insufficiente la documentazione depositata in quella sede. La Lettura espone ancora come aperti i precedenti termini del 23 ottobre per le graduatorie e del 3 novembre per le note. Serve distinguere nel percorso storico la prova già presentata, il giudizio di insufficienza e il nuovo ordine.
- Graphify aggiornato sul percorso Lettura, proposta PEC e Scadenziario, 50 file, 2.945 nodi e 9.041 archi. Locale 2.489.32, online 2.489.31 alle 15:39.

## 16 novembre 2026 · RG 2539/2025, prove e termine lungo

- La Lettura locale riconosce l'ordine del 01/04/2026 e la rinnovazione eseguita il 12/04. L'invio e le ricevute collegano i tre provvedimenti per impronta e la relata identifica il ricorso nella stessa busta. Le quattro PEC segnalate rimangono consultabili. Il calcolo sui dati reali mostra zero PEC con riscontri aperti e zero termini PEC da registrare.
- Il modello registra una sola volta l'invio del 09/12. Nella copia in chiaro 8819ACAD, il documento principale è intitolato per l'udienza del 16/12/2025. La ricerca nell'archivio audit per RefID e oggetto non ha restituito ricevute che provino il perfezionamento di quel deposito. Aggiunta la conversione al fuso italiano per data e ora delle PEC.
- La sentenza 1073D101 e la comunicazione 7C05351E provengono dalla stessa PEC dell'08/10. Nell'indice locale la prima documenta la pronuncia del 07/10, la seconda documenta la comunicazione. La ricerca nei metadati del portale e nei fatti locali non ha trovato il deposito della sentenza né il verbale di lettura integrale firmato. Il termine del 07/04/2027 si riusa come indicazione prudenziale solo per la stessa PEC e la stessa data di decisione. Superati 26 test su riconvalida, corrispondenza e regole di ragionamento. Collaudo dopo l'applicazione locale e aggiornamento online da verificare. [Corte di cassazione, rassegna civile di luglio 2026](https://www.cortedicassazione.it/resources/cms/documents/Rassegna_mensile_LUGLIO_2026__Settore_civile.pdf)
- Lettura v51. Verificati con dati reali il termine storico delle note alle 12:00 del 16/12, gli orari delle due udienze da remoto e il Conto economico con € 250,00 oltre accessori e due fonti collegate. Il Presidio Notifiche riusa il riscontro della rinnovazione, collega l’EML del 12/04 e indica atti e relata acquisiti. Una busta con RefID non basta per attestare il deposito della prova. La rinnovazione non è in Prossimi passaggi. La scadenza del 01/06 è già chiusa nello Scadenziario locale con una decisione registrata. In 51 test mirati verificata anche la chiusura automatica di una proposta con ordinanza e data esatte e la conservazione di quelle distinte. Resta la verifica della resa nel browser.

## 16 novembre 2026 · Riuso della Lettura e versione delle regole

- Ripreparate in lotti le Letture mancanti per cui era registrato «risposta 200 non salvabile». Verificato il riuso a richiesta autenticata sui fascicoli ripreparati dal collaudo. Il nuovo censimento del database locale conta 256 fascicoli con richiesta, 256 risultati salvati e zero errori di salvataggio della Lettura. Le registrazioni salvate possono appartenere a revisioni diverse. Resta un errore registrato separatamente nel contesto Redazione.
- L'impronta della Lettura include la versione delle regole, con la stessa verifica in consultazione e in sfondo. Un cambio di versione marca la Lettura da riallineare. Il salvataggio del nuovo esito aggiorna le dipendenze già registrate. Passato il test che modifica la versione senza cambiare il fascicolo e verifica selezione e riuso del nuovo esito.
- Sul RG 7646/2023, le richieste autenticate dal salvato hanno restituito accoglimento e termine decorso del 02/08/2024 con gli artt. 324, 327 e 434 c.p.c. La Lettura cita 9B2CEFB3 e il Quadro riporta il controllo delle eventuali impugnazioni a registro. Prima prova dopo salvataggio di 33 ms per il Quadro e 61 ms per la Lettura. La Guida 220050 è disponibile. L’endpoint della scheda ha impiegato 13,45 s a cache fredda. Queste misure sono lato applicazione.
- Guida pratica. Eliminata la seconda copia e fusione dei record di provenienza già uniti e la copia del catalogo poi scartata. Confronto isolato sulla stessa immagine, in secondi CPU da 12,70 a 10,41. Uguali l'impronta di tutti i 2.221 record e la scheda 220050, confrontata senza il timestamp di generazione. Il tempo a freddo resta da migliorare.
- Dopo il riavvio locale con il pacchetto v47, la Guida 220050 ha risposto dal salvato in 68 ms, la Lettura in 356 ms e il Quadro in 47 ms. Ripreparato anche il contesto Redazione che aveva l'ultimo errore registrato, sul RG 7646/2023. Il contesto restituisce `fontiConsultate=true` ed è stato riusato in 84 ms. Queste prove coprono gli endpoint autenticati e il riuso tra processi. Resta il collaudo visuale sul candidato corrente.

## 16 novembre 2026 · Presidio consultivo e Guida pratica

- RG 2539/2025, copia locale 2.489.32, pacchetto v51. La Lettura salva il collegamento della busta cifrata e della copia in chiaro con lo stesso RefID, RG e ricevute della stessa rinnovazione. In Chrome autenticato il Presidio mostra la rinnovazione del 12/04/2026, i documenti acquisiti e «Apri busta già inviata». Il pulsante apre la copia in chiaro 8A133CA8 con relata, una RAC e due RdAC. L'esito di cancelleria rimane da riscontrare. Verificati nei test i casi di ruolo, notifica e numero di consegne differenti. Il presidio dal salvato ha risposto in 28 ms lato applicazione. [Portale dei servizi telematici, deposito telematico e ricevute](https://pst.giustizia.it/PST/it/paginadettaglio.page?contentId=ACC239)
- RG 7646/2023, copia locale 2.489.32, pacchetto v51. Visti in Chrome Quadro, Lettura e Prossimi passaggi con accoglimento, termine lungo decorso il 02/08/2024, artt. 327, 324 e 434 c.p.c. e rinvio al registro per le impugnazioni. Aperta la sentenza n. 472/2024 dal link della Lettura. Il P.Q.M. reca «Così deciso il 01.02.2024» e il timbro indica pubblicazione il 02/02/2024. Aperta la Guida curata 220050. Risposta applicativa dal salvato 31 ms per la Lettura e 35 ms per il Quadro dopo preparazione. La Guida a freddo ha richiesto oltre 10 s. Il Contesto riportava il valore assente e richiedeva la fase ogni cinque secondi. Osservata anche la dicitura «0 PEC collegate» nel Quadro mentre l'indice Comunicazioni comprende le PEC importate.
- Pacchetto v52. La Guida conserva la scheda curata 220050; il pulsante chiuso è orizzontale alla larghezza del collaudo. Un’unica richiesta di fase riusa la Lettura disponibile, indica se precedente e disabilita l'apertura delle bozze basate su tale esito. In Chrome, «Pratica definita», € 1.500,00, esenzione con fonte e nessuna udienza futura registrata. Aperta dalla Guida la nota d'iscrizione e verificato il valore. Richieste del browser per scheda e fase in 84 e 81 ms lato server. Test mirati di Guida, presìdi e pannelli e compilazione frontend superati.
- La nota d’iscrizione riporta il codice oggetto 222050 e l’importo di 49,00 € nel campo contributo unificato. Il Contesto della Guida indica 220050 come «Codice ufficiale» ed «Esente» con autocertificazione. Occorre distinguere, con le relative fonti, il codice assegnato per il fascicolo dalla scheda 220050 e l'importo indicato nel modulo dall'effettivo stato del contributo. La nota non costituisce una ricevuta di pagamento.

## 16 novembre 2026 · Fonti nel Quadro, nella Guida e nelle udienze

- Candidato locale 2.489.32, pacchetti v53 e v54. Nel RG 7646/2023 il Quadro mostra 44 documenti classificati e il menu mantiene le 23 comunicazioni. Il riepilogo nomina la casella per i collegamenti PEC esistenti e omette il conteggio a zero. Controllati Quadro e Guida da Chrome autenticato.
- La Guida mantiene la scheda curata 220050 e mostra i valori con provenienza distinta. Il codice 220050 è registrato in anagrafica. Il codice 222050 è documentato dalla nota d’iscrizione 7DF00975, consultabile dalla Guida. Il dato è registrato insieme alle impronte delle fonti che già attestano il valore di € 1.500,00. Resta il riscontro del codice iscritto presso l’ufficio. Le descrizioni ufficiali distinguono la retribuzione nel lavoro dipendente da privato e nel pubblico impiego. [Tribunale di Trani, tabella dei codici oggetto](https://tribunale-trani.giustizia.it/pages/it/homepage/sezione_per_il_professionista/info_iscrizioni_a_ruolo/)
- RG 2539/2025. Verificati in Chrome il decreto di rinvio al 01/04/2026 ore 09:45 e l’ordinanza che dispone la rinnovazione entro il 01/06/2026. Il presidio mantiene i due collegamenti dopo la sincronizzazione del dettaglio. La data del 15/12 tratta dalla ricevuta è uscita dal presidio e la trattazione scritta del 16/12 compare in una sola voce nel riquadro delle date lette. In Cronologia i precedenti delle altre cause compaiono come rilevazioni rettificate, esplicitamente escluse dai dati operativi.
- La data storica del 06/12/2025 per la costituzione del resistente resta da riconciliare con il provvedimento, il rinvio e il computo a ritroso. La verifica visuale delle altre pratiche e delle bozze rimane aperta. Test mirati e compilazione frontend superati. Graphify circoscritto ai flussi toccati, 4.761 nodi e 14.599 relazioni. L’estrattore TypeScript segnala un’estrazione parziale in `guidaPraticaData.ts`, mentre il typecheck del progetto è riuscito.

## 16 novembre 2026 · Termine originario e copertura del collaudo

- RG 2539/2025. Il motore usa già il 05/12/2025 per l’originaria udienza del 16/12. Il presidio storico mostrava il sabato 06/12 dalla sottrazione semplice. La proiezione usa il termine già calcolato quando coincidono data grezza e fonte. Ha riconosciuto il decreto 7AF9F4FF in entrambe le notifiche grazie alle impronte degli allegati e delle ricevute. Verificato in Chrome sul candidato locale v56 il 05/12 con l’indicazione che spetta alla controparte e il decreto originale con gli artt. 415, 416 e 127-ter c.p.c. Il decreto di rinvio è un evento successivo. Prove `IUSENTRA-RG2539-costituzione-05-12-v56.jpg` e `IUSENTRA-RG2539-decreto-originario-costituzione-v56.jpg`. [Legge 533/1973, art. 416 c.p.c.](https://www.normattiva.it/atto/caricaDettaglioAtto?atto.codiceRedazionale=073U0533&atto.dataPubblicazioneGazzetta=1973-09-13&qId=&tipoDettaglio=multivigenza) [Cassazione, ord. 23634/2025 sul termine a ritroso](https://www.cortedicassazione.it/resources/cms/documents/Rassegna_mensile_LUGLIOAGOSTO_2025__Settore_civile.pdf#page=259)
- Inventario dei record del fascicolo nella copia locale, 348 totali, 320 in elenco e 28 archiviati. Al primo censimento 255 Letture salvate e 93 assenti, 14 delle quali in pratiche in corso. Il calcolatore nativo ha salvato tutte le 14 Letture mancanti in corso, con zero errori. La misura attesta copertura del database. La matrice locale mantiene separato il collaudo visuale e include anche i fascicoli archiviati.
- La bozza locale 4811136B del RG 1851/2026 è ancora visibile nell’editor con il nome storico `.html` e campi per difensore, parte e conclusioni ancora da completare. Resta da verificare tutto il percorso dal modello al PDF visualizzato, con le fonti disponibili. La bozza esistente non è stata modificata durante questo collaudo.

## 16 novembre 2026 · Udienza registrata e ottemperanza

- RG 2539/2025. Il riquadro Udienze usa il provvedimento già riscontrato dalla Lettura e conserva il collegamento alla stessa voce registrata. In Chrome una sola voce mostra il 07/10/2026, 10:45 e art. 127-bis c.p.c. «Apri fonte» apre l’ordinanza 6D3A021D. Verificati il dispositivo a pagina 2 e il riepilogo storico senza ripetizione dell’intestazione. Prove `IUSENTRA-RG2539-date-storiche-senza-ripetizione.jpg` e `IUSENTRA-RG2539-udienza-07-10-ordinanza-v58.jpg`.
- Il calcolatore di sfondo ha salvato anche tutte le 14 Letture mancanti dei fascicoli archiviati e tutte le 65 dei definiti. Il censimento successivo rileva 348 Letture, 256 Quadri e 5 Guide salvati. Lo stato `salvato` include revisioni precedenti. Compilazione TypeScript e verifica della provenienza degli asset superate. Le prove visive restano registrate per singola superficie.
- RG 1159/2025. In Chrome verificati epigrafe e dispositivo della sentenza 2087FC79 del TAR Veneto, decisa l’11/12/2025 e pubblicata il 15/12/2025. Il titolo civile del RG 195/2024 appartiene al procedimento da eseguire. La Lettura riusa il NRG 1159/2025 estratto dal provvedimento amministrativo e segnala la fase decisa. Il certificato di giudicato rimane un atto di cancelleria. Le verifiche di impugnazione del procedimento amministrativo puntano soltanto alla sentenza del TAR. Verificata da sessione autenticata la Lettura salvata in 32 ms e il Quadro in 37 ms, dopo la prima preparazione. [Art. 114 c.p.a. su Normattiva](https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:decreto.legislativo:2010-07-02;104~art114)
- Pacchetto v60, RG 1159/2025. Quadro e Lettura mostrano in Chrome «Riscontrare l’esecuzione ordinata dal TAR» e accoglimento. La Lettura espone i 60 giorni assegnati all’Amministrazione, la decorrenza da riscontrare e la nomina condizionata del commissario. Il calcolo consultato una seconda volta ha risposto in 34 ms per la Lettura e 36 ms per il Quadro. Prove `IUSENTRA-RG1159-quadro-ottemperanza-v60.jpg` e `IUSENTRA-RG1159-lettura-ottemperanza-v60.jpg`.
- Il risultato salvato di Obblighi di notifica unisce 28CA704F e 2087FC79 in un’unica riga «Sentenza: notificato». I documenti sono due decisioni di due procedimenti. La riga aggregata non prova la data di notificazione della sentenza TAR. Il riconoscimento dell’adempimento e il computo dell’ordine richiedono prove attribuite al singolo provvedimento. Graphify aggiornato su 87 file, 4.862 nodi e 15.088 archi. La verifica a video complessiva e il rilascio restano aperti.
- Pacchetto v61. Il presidio richiede identità documentale per aggregare le sentenze e riusa le impronte già archiviate. Nel RG 1159/2025 il risultato persistito separa il titolo civile 28CA704F, riscontro del 16/10/2024, dalla sentenza tar 2087FC79, invio del 15/12/2025 con richiesta di verifica dei requisiti storici. Per quest’ultima sono già collegate la copia d’invio, tre consegne e un’accettazione. Il riepilogo della Lettura non ha ancora acquisito queste fonti come evidenza specifica dell’ordine di esecuzione. Test di riconciliazione e ragionamento superati.
- Pacchetto v62. Il presidio espone nella scheda della sentenza amministrativa gli artt. 92 c.p.a. e 3-bis L. 53/1994. Il termine breve usa il rito applicabile prima di ogni computo. Verificato in Chrome il 15/12/2025 come invio con ricevute correlate e la scheda distinta del titolo civile. Prova `IUSENTRA-RG1159-notifica-tar-art92-v62.jpg`. Passati i 31 test degli obblighi di notifica e la verifica del bundle frontend, 872 sorgenti e 322 asset. Graphify aggiornato su 92 file, 4.956 nodi, 15.331 archi, con estrazione parziale di `guidaPraticaData.ts` già segnalata.
- Su v62, nuova verifica in Chrome del RG 7646/2023. Quadro, Lettura e Guida curata 220050 mostrano accoglimento e lo stesso controllo delle impugnazioni. Quadro e Riscontri espongono il 02/08/2024 come termine lungo decorso. In Lettura si vedono la pubblicazione del 02/02/2024 sulla sentenza 9B2CEFB3 e gli artt. 327, 324 e 434 c.p.c. Dal salvato, misure applicative 41 ms per il Quadro e 42 ms per la Lettura. La scheda della Guida ha richiesto 11,4 s alla prima preparazione misurata. Prove `IUSENTRA-RG7646-quadro-v62.jpg`, `IUSENTRA-RG7646-lettura-termine-v62.jpg` e `IUSENTRA-RG7646-guida-curata-v62.jpg`.

## 16 novembre 2026 · RG 1159/2025, prova PEC e importi nelle viste

- La Lettura riutilizza l'invio E64CEE0E, l'accettazione 1C39F713 e le consegne 258BFAC9, 47F61581 e BE8109DF già associate alla sentenza amministrativa 2087FC79. In Chrome si apre la ricevuta 258BFAC9 dai riscontri. La consegna documentata è del 15/12/2025. Decorrenza dell'ordine ed esecuzione effettiva restano da accertare sulla prova pertinente. Evidenze `IUSENTRA-RG1159-riscontri-ricevute-v64.jpg` e `IUSENTRA-RG1159-ricevuta-aperta-dai-riscontri-v64.jpg`.
- La Lettura e il Quadro consultati da sessione autenticata e il Conto economico verificato anche in Chrome espongono € 800,00 con fonte 2087FC79 e incasso distinto. Gli € 500,00 appartengono al titolo civile 28CA704F. A video la motivazione e il dispositivo si aprono nella riga economica, senza una seconda scheda per la stessa voce. Evidenze `IUSENTRA-RG1159-conto-economico-v65.jpg` e `IUSENTRA-RG1159-conto-economico-riscontro-v65.jpg`. Nessuna proforma creata durante il collaudo.
- La matrice locale registra 348 Letture e 348 risposte salvate per la vista canonica della Guida pratica, 256 Quadri e 203 Conti economici. Gli altri pannelli e le bozze richiedono il collaudo a video. Alla prima apertura del Conto durante il ricalcolo è apparsa temporaneamente una riga priva dell'importo, poi corretta alla riapertura. Il comportamento alla prima apertura resta da verificare anche a impronta cambiata.
- Passati i 96 test mirati su ragionamento, Lettura, economia e liquidazioni. Build e controllo dei sorgenti React pubblicati riusciti su 872 sorgenti e 322 asset. Graphify del percorso verificato aggiornato a 5.051 nodi e 15.591 archi con estrazione parziale di `guidaPraticaData.ts`. Commit, deploy e parità online di versione e dati restano aperti.
- Con v66 il Conto usa la Lettura già aperta anche per la scadenza di esecuzione verso la P.A. Verificato in Chrome che il Quadro mostra gli stessi € 800,00 e una sola indicazione sulla proforma, con evidenza `IUSENTRA-RG1159-quadro-economia-v66.jpg`. Passati i due test mirati sulla sintesi economica.

## 16 novembre 2026 · Conto economico al cambio di impronta

- Con v67 il Conto usa la Lettura corrente prima della preparazione in sfondo. Un Conto già salvato con i Riscontri resta consultabile durante il ricalcolo. Il risultato è indicato come precedente e le azioni fiscali ricompaiono dopo la conferma dell'esito corrente. La versione della Lettura entra nell'impronta del Conto.
- Collaudo sul RG 1159/2025 con invalidazione del solo risultato derivato. In Chrome i € 800,00 e il collegamento alla sentenza 2087FC79 sono rimasti visibili. «Prepara la proforma» è tornato automaticamente dopo circa 16 secondi, mentre era in corso la preparazione di altri fascicoli. Evidenze `IUSENTRA-RG1159-conto-in-aggiornamento-v67.jpg` e `IUSENTRA-RG1159-conto-aggiornato-senza-ricarica-v67.jpg`. Dal salvato, la prova autenticata ha risposto in 23 ms a caldo. Nessuna modifica alle fonti o ai documenti fiscali.
- La preparazione estesa confronta l'impronta effettiva per il profilo autenticato. Alcune Letture contate come archiviate dalla matrice precedente appartenevano a impronte superate. Il primo lotto ha raggiunto il limite di 120 richieste al minuto del client interno. Il nuovo lotto del solo collaudo locale rispetta la dipendenza Lettura → Conto e ha già prodotto risultati correnti. Giacenza del lotto e copertura visiva completa restano da verificare.
- Verifica per SHA-256 di 71 sorgenti Python modificati rispetto alla revisione di partenza. Sette differenze tra copia di lavoro e sorgenti nel server locale: `lex/context/fascicolo_lettura_context.py`, `pct/editor_ai/editor_renderer.py`, `pct/editor_linked_fields.py`, `pct/note_127_ter/bozza.py`, `pct/scheduler.py`, `web/bootstrap/editor_finalize_routes.py` e `web/services/passaggi_runtime.py`. L'editor a video poteva quindi ancora usare la generazione precedente. Attivazione unitaria dei sorgenti e collaudo visivo di bozze e PDF restano aperti.
- Preparata la configurazione locale v68 con i sette sorgenti individuati. La v67 resta attiva durante il lotto di preparazione già avviato. Al controllo dei log il secondo lotto aveva salvato 30 risultati correnti. Il primo lotto aveva salvato un risultato prima del nuovo avvio.
- Sul RG 1851/2026 ricalcolati Lettura e Passaggi per il profilo autenticato. Una bozza per il 22/12/2026 punta al provvedimento 6B425D14. La risposta v67 conferma quattro campi ancora in sospeso: difensore costituito, parte resistente, istanze e conclusioni, data e firma. Il pannello Passaggi ha poi risposto dal salvato in circa 110 ms.
- Controllo TypeScript e build React superati, 872 sorgenti e 322 asset concordanti. Graphify aggiornato a 5.053 nodi e 15.599 archi.

## 16 novembre 2026 · RG 1851/2026, bozza e notifica

- Verificato l'allineamento della v68 locale: 71 sorgenti Python modificati nella copia di lavoro coincidevano per SHA-256 con quelli attivi. In Chrome, da Andamento → Lettura → Come ha lavorato il software, la bozza del 22/12/2026 mostra il decreto 6B425D14, il link agli atti e i campi mancanti. Nell'archivio di questo fascicolo risultano il decreto, la comunicazione di cancelleria e la bozza già creata. Non risulta l'atto introduttivo. Il referente dello studio non è indicato. Fonte: `IUSENTRA-RG1851-bozza-campi-v68.jpg`.
- Il pulsante riapre la bozza già esistente 4811136B, conservata nel formato HTML originario. Le nuove bozze si salvano come DOCX con data italiana. Il salvataggio PDF della bozza incompleta restituisce 409 e in Chrome compare un solo messaggio con i dati mancanti. Evidenza `IUSENTRA-RG1851-pdf-avviso-unico-v68.jpg`. Il test del percorso PDF copre sia il rifiuto sia l'accettazione di un contenuto senza segnaposto, con nome in data italiana e convertitore simulato. Il PDF finale del caso reale non è stato prodotto.
- La notifica del 20/11/2026 era ripetuta in «Prossimi passaggi» e «Prossimi impegni». L'ordine 6B425D14 e il messaggio originale 74690B3A appartengono alla stessa PEC. Le due proposte aperte sono af4417f2-c5b5-4245-8d76-01a9c2ae38a8 e 411b7322-68b7-4c90-9b11-c80e548afb83. La correzione v69 abbina le righe per PEC, giorno e profilo dell'obbligo e conserva le fonti in archivio. Il riscontro di consegna resta distinto. Evidenza prima della correzione `IUSENTRA-RG1851-impegni-notifica-doppia-v68.jpg`.
- Passati 5 test mirati su Lettura salvata e apertura delle bozze, 1 sul salvataggio PDF e 3 sulle proposte equivalenti e le consegne. Build React e controllo di pubblicazione riusciti su 872 sorgenti e 322 asset. Graphify aggiornato a 5.153 nodi e 15.771 archi.
- Con v69, verificato in Chrome che la notifica del 20/11 compare una sola volta in «Prossimi impegni» e in «Prossimi passaggi». L'impegno delle note resta separato al 22/12/2026 entro le 14:00. Evidenze `IUSENTRA-RG1851-impegni-notifica-unica-v69.jpg` e `IUSENTRA-RG1851-prossimi-passaggi-notifica-unica-v69.jpg`. La correzione riguarda le viste del fascicolo. Il controllo dei duplicati nello Scadenziario generale, nell'Agenda globale e nel Piano del giorno resta aperto.
- Aperto il PDF del decreto dal link della bozza. Il dispositivo ordina all'istante di notificare il ricorso con il decreto nei termini di legge e assegna al convenuto la costituzione almeno dieci giorni prima. La bozza esistente usa «Sezione Lavoro», mentre l'intestazione del decreto riporta «Sezione Prima». La Lettura elenca la bozza e un evento di deposito tra le prove di fase. Va verificato a quale atto appartiene l'accettazione prima di mostrare che è stato depositato. Evidenze `IUSENTRA-RG1851-bozza-campi-data-italiana-v69.jpg`, `IUSENTRA-RG1851-decreto-fonte-note-v69.jpg` e `IUSENTRA-RG1851-decreto-dispositivo-v69.jpg`.
- Il lotto locale v69 delle Letture correnti e dei Conti economici era attivo e scriveva risultati al controllo delle 19:58. Va verificato fino al riepilogo finale.

## 16 novembre 2026 · Intestazione documentata e ricollaudo 7646/2023

- Il deposito del 10/11/2026 nel RG 1851/2026 è identificato come «Ricorso (originale notificato).pdf», busta 157920954. L'altra busta del 05/11/2026 è registrata con titolo generico. Nel processo di collaudo della candidata v70, sui dati reali, la fase di iscrizione espone il nome e la busta dell'atto accettato. La bozza 4811136B rimane tra i documenti e viene esclusa dalle prove di fase. Questo riscontro non identifica il contenuto delle ricevute di notifica al destinatario.
- Nella stessa prova la nuova bozza del RG 1851/2026 assume «Sezione Prima» dal testo indicizzato del decreto 6B425D14, con titolo e sezione verificati anche nell'originale a video. I quattro campi incompleti restano dichiarati nel payload. La bozza storica HTML non è stata sovrascritta e il PDF del fascicolo resta da completare. Il candidato backend v70 è predisposto e non attivato nel servizio locale. Passati 3 test mirati su intestazione, bozza e prova di fase, TypeScript e bundle React. Graphify aggiornato a 5.320 nodi e 16.268 archi.
- RG 7646/2023 nuovamente verificato in Chrome sulla v69 servita. Quadro e Lettura concordano su accoglimento, verifica a registro delle impugnazioni e termine lungo del 02/08/2024. I Riscontri mostrano la sentenza n. 472/2024, pubblicazione il 02/02/2024, norme e computo. La scheda curata 220050 mostra lo stesso esito e lo stesso passo. Contesto mostra € 1.500,00 dalla nota d'iscrizione a ruolo e l'esenzione con autocertificazione. Evidenze `IUSENTRA-RG7646-quadro-v69.jpg`, `IUSENTRA-RG7646-lettura-fonte-termine-v69.jpg`, `IUSENTRA-RG7646-guida-e-lettura-v69.jpg` e `IUSENTRA-RG7646-guida-contesto-v69.jpg`.
- Consultazioni autenticate dal salvato del RG 7646/2023: Lettura 87 ms, Quadro 45 ms. La prima preparazione osservata per la Guida ha richiesto 13,2 s. Alla successiva apertura da Chrome la Guida e la sua fase hanno risposto in circa 97 e 93 ms dal server. Il lotto corrente v69 contava 110 Conti salvati al controllo, con processo ancora attivo. Restano aperti il completamento del lotto, il collaudo della candidata a video e il rilascio.

## 16 novembre 2026 · Guida pratica, riuso dei risultati e adempimenti

- Nella copia autenticata, RG 7646/2023, la scheda curata 220050 conserva le cinque viste. «Atto» e «Adempimenti» presentano il modello per un nuovo atto e i relativi adempimenti. Rimossi il titolo generico «Sezione» ripetuto, la duplicazione del testo dell’azione e i campi tecnici già espressi dall’elenco o dalla qualifica. Evidenze `IUSENTRA-RG7646-guida-atto-v70-frontend.jpg` e `IUSENTRA-RG7646-guida-adempimenti-v70-frontend.jpg`. In Normativa, i riferimenti primari sono leggibili e le tre voci osservate non hanno il collegamento diretto al testo ufficiale. Evidenza `IUSENTRA-RG7646-guida-normativa-v69.jpg`.
- La candidata backend include la fase già salvata nella risposta della scheda, senza avviare una lettura documentale. Nel collaudo autenticato isolato del RG 7646/2023 la ricomposizione ha impiegato 77 ms e ha mantenuto intatta la scheda. Il risultato reale, il valore di € 1.500,00 e il riscontro ancora richiesto sul registro coincidono. Sul servizio locale attivo v69 il frontend usa ancora l’endpoint di fase separato per compatibilità.
- Il catalogo completo ricostruito dopo l’eliminazione delle copie ripetute ha conservato 2.221 schede e la stessa impronta SHA-256. In una misura a freddo il costruttore è passato da 9,56 s a 7,01 s. Misura del costruttore isolato, non del caricamento in Chrome. La prima apertura a freddo del backend candidato resta da collaudare nel servizio.
- Passati 12 test mirati, TypeScript e verifica di provenienza del bundle servito, 872 sorgenti e 322 asset. La mappa Graphify del perimetro conta 5.321 nodi e 16.271 archi. Estrazione parziale di `guidaPraticaData.ts` da parte del parser Graphify. Al controllo delle 20:26 il lotto locale aveva scritto 231 Conti, con un salvataggio da ritentare per contesa SQLite (691E1E6B).

## 16 novembre 2026 · Testo normativo dalla Guida pratica

- I riferimenti primari della scheda curata 220050 usano il lettore normativo già installato. Il collegamento si compone anche per una scheda salvata, con identità del codice, articolo e raccolta della biblioteca. I collegamenti espliciti della scheda sono preservati. I riferimenti multipli o non univoci restano invariati. L’art. 2948 n. 4 apre l’articolo intero.
- Nel processo autenticato di collaudo, sulle fonti reali locali, i tre collegamenti hanno risposto 200 e reso testo e provenienza con SHA-256: art. 2099 c.c. in 32 ms, art. 36 Cost. in 12 ms, art. 2948 c.c. in 19 ms. Il dato è del server in una sessione con il database già consultato. Il confronto isolato dell’art. 2099 ha reso la stessa impronta con il solo URL e con la raccolta esplicita, rispettivamente in 90 e 7 ms. L’apertura precedente con il solo URL aveva toccato 22 s a freddo.
- Verificato in Chrome l’art. 2099 nel lettore locale, con edizione acquisita del 09/10/2026. Evidenza `IUSENTRA-RG7646-art2099-archivio.jpg`. Il collegamento esterno a Normattiva avviato dal lettore è rimasto senza riscontro a video perché lo strumento non ha potuto riconoscere l’indirizzo della scheda. Il clic dal pannello Normativa resta da collaudare dopo l’attivazione del backend.
- Aggiornata la mappa Graphify del perimetro della Guida, del risolutore e del lettore normativo a 5.383 nodi e 16.434 archi. Il parser Graphify indica estrazione parziale di `guidaPraticaData.ts`; TypeScript, build e verifica di corrispondenza dei 322 asset con gli 872 sorgenti sono passati.

## 16 novembre 2026 · Fine del lotto e invalidazione delle impronte PEC

- Il lotto v69 ha salvato 344 dei 347 Conti selezionati. I tre casi di contesa SQLite (691E1E6B, C3565650, C4725C8F) sono stati ritentati singolarmente e hanno salvato Lettura e Conto. Verificata l’impronta effettiva di entrambe le risposte dopo il ritentativo.
- Il controllo delle chiavi correnti dopo il lotto ha trovato 90 Letture su 348 con impronta corrente. L’invalidazione interessa anche i Conti e fascicoli appena calcolati come il RG 7646/2023. La data dei risultati precedenti coincide con la finestra in cui si è modificato il file PEC condiviso. Il registro PEC documenta alle 20:29:34 e 20:29:35 due eventi `pec.mime.opened`; alle 20:29:36 cambia la data di modifica di `pec_audit.sqlite`. Fino all’ora della verifica non risulta alcuna nuova ricezione dalle 20:29. La funzione `file_dello_studio` include l’intero file PEC e `impronta` ne usa la data di modifica per tutti i fascicoli. Evidenza in sola lettura: `/tmp/iusentra-impronte-pannelli-2041.log` e log SQLite del presidio.
- Rinviata l’attivazione locale v70 in attesa di rimuovere questa causa di invalidazione e provare il riuso a fonti ferme. Conservata copia della configurazione e dei sorgenti serviti v69. Passati 14 test del lettore normativo e il test della Guida archiviata con fase e riferimenti.

## 16 novembre 2026 · Separazione delle prove PEC dagli eventi di consultazione

- L’impronta dei pannelli ora legge i contatori SQL dell’archivio PEC quando è preparato dai trigger. Le variazioni ai messaggi, ai collegamenti, alle letture, agli eventi e agli atti estratti incidono sulla revisione. Il registro di audit, i job e gli aggiornamenti senza modifica ai campi sostanziali non incidono. Il percorso esplicito dell’archivio PEC prevale sulla convenzione del nome accanto alla casella.
- La revisione dei contenuti PEC è condivisa nello studio perché la ricerca corrente ammette anche corrispondenze dal ruolo o dal nominativo, prima del collegamento formale. Un archivio precedente alla preparazione conserva l’impronta del file. L’installazione dei trigger entra nel comando di rilascio esistente, con backup verificato.
- Graphify aggiornato con la preparazione, la lettura dei contatori e le fonti del presidio PEC. Sottografo di 5.501 nodi e 16.805 archi.

## 16 novembre 2026 · RG 1851/2026, modelli e associazioni dell’editor

- Confermato il perimetro sull’editor del documento 4811136B. Aperti in Chrome «Dati collegati», «Normativa», «Modelli» e «Timbro studio». Il documento storico è ancora la bozza di origine con «Sezione Lavoro» e il difensore da indicare. Il decreto 6B425D14 indica «Sezione Prima». Non è stato sovrascritto il documento e non è stato esportato un PDF della bozza incompleta. Evidenze `IUSENTRA-RG1851-editor-bozza-dati-v70.jpg`, `IUSENTRA-RG1851-editor-modelli-v70.jpg`, `IUSENTRA-RG1851-editor-timbro-v70.jpg`.
- La generazione DOCX delle nuove note conserva i campi collegati, tra cui ruolo, parti e termine dal provvedimento, e il collegamento all’art. 127-ter c.p.c. Il salvataggio come modello tramite il meccanismo esistente rimuove i valori del primo fascicolo. La compilazione riusa la sola proposta corrente univoca. Il test DOCX → riapertura → modello → altro fascicolo conserva il termine sostitutivo e segnala il difensore assente. L’associazione automatica e il salvataggio del modello partendo dalla bozza storica 4811136B restano aperti.
- Corretto a video il filtro di «Normativa». Prima la ricerca «c.p.c.» + «127-ter» restituisce anche il Testo unico bancario senza applicare il filtro scritto. Dopo, la ricerca usa l’identificativo del codice di procedura civile e apre il testo esatto dalla biblioteca. Evidenze `IUSENTRA-RG1851-editor-normativa-prima.jpg` e `IUSENTRA-RG1851-editor-normativa-127ter-v71.jpg`. In v71 il comando «Timbro studio» il 16/11 alle 21:13 risponde con un’unica richiesta `campi-collegati?timbro=1`, HTTP 200.
- Le versioni locali v70 e v71 sono state attivate con app e scheduler healthy. La preparazione PEC in v70 ha creato 33 trigger con backup verificato. Una GET dell’originale PEC ha aggiunto un evento effettivo al registro e ha modificato il file fisico. Le impronte dei fascicoli 58B00837 e 9DC39668 sono rimaste identiche. Entrambe le Letture erano ancora «pronto», in 48 e 52 ms dopo l’apertura. Passati i 19 test mirati della persistenza, i riscontri mirati su campi e DOCX e i 12 test JavaScript. Il controllo GET leggero dello stato editor è nel sorgente, successivo alla versione v71 servita.
- Riscontro autenticato nella v71 servita, sul fascicolo 86176401. La risposta unica dei Dati collegati e del Timbro contiene «Sezione Prima», «22/12/2026 entro le ore 14:00», otto righe di timbro configurato e il difensore costituito ancora non disponibile.

## 16 novembre 2026 · Modelli dello studio e verifica sugli originali

- Salvato dall’editor il modello personale per le note ex art. 127-ter c.p.c. a partire dal documento 4811136B. Nel RG 1477/2026 il collaudo Chrome della prima versione mostra il termine del 17/12/2026, i dati collegati, la norma e i campi mancanti. Le prove sono nei file `IUSENTRA-RG1477-modello-note-*.jpg` e `IUSENTRA-RG1851-editor-modello-salvato-v72.jpg`.
- Dopo il confronto con quattro pagine di ciascun originale depositato nei RG 292/2026 di Vicenza e 808/2026 di Palmi, aggiornato localmente lo stesso modello personale (UUID fd64cb95-a500-4876-8615-6d4b33efd3c6) con margini, gerarchia dei titoli, recapiti in corpo e firma in calce. La sostituzione ha conservato ID e copia d’origine con verifica dell’impronta. Testo, istanze, conclusioni e allegati dei due fascicoli storici richiedono fonti del singolo nuovo fascicolo. Nota legale a contenuto circoscritto a istanze e conclusioni ai sensi dell’art. 127-ter c.p.c.
- Il PDF finale ora intercetta anche i campi collegati irrisolti o ancora attribuiti a un altro fascicolo, con la consueta uscita di bozza editor. La correzione è presente nella v75 locale. I 26 test mirati per modelli e salvataggio PDF sono passati; resta la riapertura a video del modello aggiornato e la comparazione della resa finale.
- Il catalogo locale contiene 711 voci complessive, una delle quali è il modello personale appena corretto. L’incrocio con il catalogatore evidenzia ricorsi lavoro, procure, relate, attestazioni, note, istanze, correzioni, ricorsi TAR e ottemperanze. I conteggi delle assegnazioni comprendono più versioni dello stesso documento e non dimostrano chi lo ha redatto. Il Word di attestazione dello studio è riconoscibile, e il percorso Notifiche legali dispone già di un modello Word parametrico per gli atti scelti. L’impronta dell’originale storico e quella del modello nativo differiscono; resta il confronto di layout e comportamento. Restano da verificare gli originali e le varianti d’uso delle altre famiglie e la parità online.


### Riscontro a video dei Dati collegati nelle note

- Nell’editor autenticato del documento 4811136B il testo storico mostra Neri Caterina e il 22/12/2026. In un documento di prova separato, scegliendo il modello e il fascicolo 2026/355 la compilazione parte da sola. Il nuovo modello aperto mostra Tribunale di Vicenza, Sezione Prima, giudice Neri Caterina, udienza 22.12.2026, R.G. 1851/2026, termine 22/12/2026 alle 14:00 e riferimento all’art. 127-ter c.p.c. Evidenze `IUSENTRA-RG1851-modello-studio-compilato.jpg` e `IUSENTRA-RG1851-modello-studio-termine.jpg`. La bozza di prova non è stata salvata sul fascicolo.
- Nell’anagrafica e nei fatti strutturati letti per il RG 1851/2026 risultano associazioni per assistito e giudice, senza un difensore proprio costituito o una parte resistente risolti. L’Avvocatura distrettuale compare come difensore. Le conclusioni del ricorso restano da derivare dall’atto introduttivo pertinente. La v76 recupera il numero del ruolo e l’assistito dall’anagrafica collegata anche senza una proposta univoca. Per l’oggetto usa la descrizione PST quando è disponibile il codice ufficiale. Termine e data dell’udienza continuano a derivare dal provvedimento collegato.


## 16 novembre 2026 · Rilettura dei termini nel fascicolo amministrativo

- Sulla v77 locale, senza forzare il ricalcolo, Quadro e Lettura del RG 7646/2023 hanno restituito HTTP 200 e stato `pronto` in 118 e 36 ms. Entrambi riportano accoglimento, documento 9B2CEFB3, termine lungo del 02/08/2024 e controllo del registro delle impugnazioni. Sul RG 425/2025 lo stesso confronto ha confermato l’improcedibilità nelle due viste, ma ha lasciato in bianco il termine. Il nuovo controllo a video sulla v77 si è fermato per la verifica dell’indirizzo della scheda Chrome.
- Il PDF originale 202600543_01.pdf del RG 425/2025 reca il timbro PAT «Pubblicato il 25/07/2026» sopra REG.PROV.COLL. e REG.RIC. Il 30/06/2026 è la data della decisione. L’epigrafe identifica l’ottemperanza. Il calcolo condiviso restituisce il 25/11/2026 come limite dalla pubblicazione, applicando i tre mesi degli artt. 87 e 92 c.p.a. e i 31 giorni di sospensione dell’art. 54, comma 2. Una notifica valida riferita allo stesso provvedimento può anticipare il limite. Il riscontro PAT e la valutazione dell’interesse a impugnare restano azioni aperte, senza una scadenza confermata d’ufficio.
- Verificata sul testo effettivo la candidata v78. Il test a fonti isolate distingue il timbro PAT da una data generica, l’ottemperanza decisa dal giudice da quella citata per altri motivi e la notifica della sentenza dalle prove di altri atti. Passati 83 test. Sottografo Graphify aggiornato, 5.583 nodi e 17.006 relazioni. Il riscontro nel browser e il rilascio online restano aperti.


- La prima integrazione v78 sulla copia locale ha confermato che il testo indicizzato del provvedimento PAT perde il timbro visibile nella resa dell’originale. Il ricalcolo conservava l’esito ma ometteva la data. In v79 il lettore documentale estrae quel timbro dalla prima pagina quando l’intestazione PAT lo rende pertinente. Il recupero puntuale sul documento A4D695D7 ha scritto un fatto verificato per la stessa impronta. Quadro, Lettura e Prossimi passaggi hanno poi mostrato il limite del 25/11/2026 e il riscontro richiesto. Sul RG 7646/2023 restano concordi esito, fonte e data del 02/08/2024. I test coprono anche l’esclusione di un fatto con impronta superata. 83 test passati. App e scheduler healthy. Graphify 5.587 nodi e 17.017 relazioni. Verifica browser e produzione ancora aperte.


## 16 novembre 2026 · Censimento delle proiezioni correnti e preparazione dello studio

- Verificata l’impronta corrente per 348 fascicoli e 22 pannelli predisposti nel catalogo applicativo, per il profilo operativo di collaudo. Prima del lotto risultavano correnti 2 Letture, 10 Quadri e 1 Passaggi. I risultati precedenti o assenti sono distinti nella matrice `IUSENTRA-impronte-pannelli-v79.csv`. L’audit tecnico delle impronte non sostituisce il collaudo visivo.
- Avviato un solo lotto locale a priorità ridotta per Lettura → Quadro → Passaggi, riusando la sessione di collaudo e il calcolatore applicativo. Ai primi 40 fascicoli risultavano 118 pannelli salvati, 0 errori e 0 risposte non salvate. Verifica finale del lotto ancora aperta. Log `/tmp/iusentra-prepara-pannelli-v79.log` e `/tmp/iusentra-prepara-pannelli-v79.err` nell’ambiente Docker locale.
- Nelle 18 prime pratiche risultate correnti in tutte e tre le superfici, 2 esiti documentati e fonti coincidevano, 16 erano prive di un esito in entrambe le viste. Nessuna ripetizione di azione e termine nella Lettura né di chiave in Passaggi in quel campione. Le risposte autenticate pronte hanno impiegato 22–281 ms per singolo pannello. Evidenza `IUSENTRA-concordanza-pannelli-v79.csv`.
- Confrontate le impronte di 87 file Python tracciati e modificati nella copia di lavoro. 86 coincidono con il container locale. `lex/normativa/biblioteca/recupero_domanda.py` differisce e sostituisce la mappa locale delle sigle con la chiave già dichiarata nel catalogo. Aggiunto il montaggio al comando locale di attivazione successivo, in attesa della fine del lotto. GitHub main è fermo alla revisione 3568b13b e /api/pronto online conferma la versione 2.489.31 al controllo delle 22:27. Rilascio e confronto dei dati online ancora aperti.


## 16 novembre 2026 · Bozza automatica delle note e campi collegati

- Il percorso «Apri bozza» di Prossimi passaggi compila le nuove bozze sullo schema di studio già usato nell’editor. Usa lo stesso catalogo Dati collegati, il cliente del fascicolo quando autorizzato, il timbro dello studio e l’udienza e il termine del provvedimento selezionato. L’impronta della fonte continua a identificare la bozza. Il percorso riapre quella già salvata.
- La candidata è stata provata in sola lettura sulla sessione locale del RG 1851/2026. Il DOCX convertito e riaperto riporta Neri Caterina, Sezione Prima, RG 1851/2026, udienza 22.12.2026 e deposito entro le 14:00 del 22/12/2026, con il link normativo e i marcatori del fascicolo. Fonte 6B425D14. Il modello personale preesistente è stato collaudato a video nelle due schermate IUSENTRA-RG1851-modello-studio. L’apertura a video della nuova bozza automatica resta da eseguire dopo l’attivazione della candidata.
- Verifica tecnica estesa a 52 fascicoli correnti con tre superfici. Cinque esiti documentati concordi. Negli altri 47 entrambe le viste erano prive di un esito. Nessuna chiave duplicata nei Passaggi e nessuna ripetizione esatta di azione e termine nella Lettura nel campione. Evidenza IUSENTRA-concordanza-pannelli-v79-secondo.csv.
- Il collegamento alle norme nei riscontri processuali e nei Passaggi riusa il lettore ufficiale dell’applicazione. Otto disposizioni di c.p.c. e c.p.a. risultano consultabili con sessione reale. La prima richiesta dell’art. 327 ha impiegato circa 23 secondi con il lotto in esecuzione. Restano da verificare a video l’apertura dal link e la sua latenza. La Lettura conserva l’indicazione di registrazione economica per le voci che risultano effettivamente in quello stato.
- Graphify per il percorso di compilazione ha prodotto un sottografo separato di 180 nodi e 402 relazioni. La baseline più ampia è stata conservata perché il controllo incrementale ha rilevato un calo di nodi. Al controllo successivo il lotto ha prodotto 384 pannelli salvati su 130 fascicoli, con un singolo Passaggi HTTP 202 da riprovare sul fascicolo 19E16D9F e zero errori.

## 16 novembre 2026 · Bozza unica dalla Guida e resa PDF

- Collegata la Guida pratica allo stesso comando delle note in Prossimi passaggi. La chiave viene dal pannello salvato e deve corrispondere sia al documento sia alla data; la stessa selezione serve alla Redazione guidata. Sul RG 1851/2026 il controllo autenticato ha confermato la stessa chiave per il provvedimento 6B425D14 dopo aver preparato puntualmente Passaggi. I collegamenti storici ai modelli restano da riesaminare per le bozze precedenti.
- Prima conversione delle note e prova minima entrambe scadute a 45 secondi. Osservato blocco durante la scansione della cache dei font Noto. Completata la scansione nativa, l’anteprima A4 è uscita. Il primo rendering mostrava la testata blu predefinita di Word e interlinea eccessiva. Imponendo nero e interlinea 1,15 nello schema delle note il rendering aggiornato è coerente con la testata vista in editor. Controllata a video la resa A4 su una pagina. Evidenza IUSENTRA-RG1851-anteprima-PDF-studio-1.png.
- Il PDF di anteprima è rimasto fuori dal fascicolo. Sul campione mancano nell’editor difensore costituito, parte resistente, oggetto e istanze e conclusioni. Il recupero documentale resta aperto per il ricorso della busta 157920954. Due test del comando PDF confermano il rifiuto se restano campi aperti e il salvataggio idempotente. Dieci test Guida e Passaggi, due verifiche mirate successive e TypeScript passati. Il browser con il nuovo pulsante e la conversione a freddo restano da verificare dopo l’attivazione.
- Lo scheduler locale è degradato per due avvisi IMAP dello studio di prova classificati come esito parziale. Il registro mostra PEC e posta ordinaria dello studio operativo completate senza avvisi nello stesso giro. Il job dei pannelli continua. Graphify aggiornato su Guida, Passaggi e Dati collegati, 272 nodi e 632 relazioni. L’estrattore segnala una zona TypeScript parziale in guidaPraticaData.ts.

## 16 novembre 2026 · Importo liquidato e fonti ripetute

- La candidata proietta la fonte dell’importo verificato dal presidio economico verso Lettura e Prossimi passaggi. Il collegamento punta al provvedimento con l’impronta corrente. Se importo registrato e importo della fonte coincidono e non ci sono contestazioni, la Lettura non ripropone la conferma dell’importo. Lo stato del pagamento rimane distinto. Versione Lettura candidata v56, da attivare dopo il lotto corrente.
- Il registro locale contiene fatti di liquidazione verificati in due fascicoli. Sul RG 860/2026 risultano € 500,00, fonti A96A1129 e 31a5c907903a48e48ec3883bea2b426a. Sul RG 900/2026 risultano € 1.300,00, fonti AF0BF021, DC4CE8E3 e due allegati PEC. Per entrambi coincidono RG, data letta e importo. Le impronte testuali e dei contenitori differiscono, quindi la prova va completata sui provvedimenti. Il confronto fra fonti mostra che nel RG 900/2026 le quattro evidenze apparivano due volte. La candidata ne riporta quattro dopo aver eliminato la ripetizione della stessa coppia documento e impronta. La verifica sull’identità delle copie resta aperta per entrambi i fascicoli.
- Passati 168 test Python sulle tre suite economiche e Lettura, con due skip. I 12 test JS di Lettura e TypeScript passano. Il primo tentativo delle suite usava la sorgente in sola lettura anche per il database di prova. Con il database di prova in tmpfs, le suite sono passate. Sottografo Graphify economia 699 nodi e 2.215 relazioni. Il lotto ha raggiunto 214 fascicoli all’ultimo controllo. Il collaudo a video resta aperto.

## 16 novembre 2026 · Prova d’identità dei dispositivi economici

- RG 860/2026. Il PDF 9917048s.pdf da A96A1129 coincide byte per byte con quello dentro lo ZIP PEC collegato. Il motore candidato mostra una liquidazione di € 500,00 con due fonti. Nessuna conferma dell’importo e nessun incasso attribuito.
- RG 900/2026. I PDF conservati AF0BF021 e DC4CE8E3 coincidono ciascuno con il proprio PDF acquisito da PEC. Il confronto dei due dispositivi conserva lo stesso testo decisorio e individua il blocco tecnico di firma e pubblicazione inserito alla separazione di pagina nella sentenza n. 789/2026. Il motore candidato mostra € 1.300,00 con quattro fonti accessibili, senza conferma dell’importo e senza attribuzione dell’incasso.
- La stessa funzione confronta le copie per l’economia e per il ragionamento sulla sentenza. I motori salvano l’impronta del dispositivo nel fatto economico. Resta una verifica aperta se le date, i dispositivi o i numeri di sentenza disponibili sono incompatibili. Le versioni precedenti dei lettori restano compatibili e si riaprono una sola volta le fonti che contengono già una liquidazione. I testi già archiviati hanno prodotto impronte concordanti per entrambi i fascicoli reali.
- Il nuovo overlay è stato preparato e il comando di attivazione verificato con bash -n. Passati 171 test con due skip sulle suite mirate e altri due test dopo aver incluso il timbro interno a pagina nel collaudo. Sottografo Graphify aggiornato, 930 nodi e 2.745 relazioni. Il lotto locale ha toccato 262 fascicoli. Le prove reali della nuova aggregazione sono del processo di collaudo in sola lettura. Restano l’attivazione e il collaudo UI a video.

## 16 novembre 2026 · Rilettura economica mirata e limiti del collaudo

- Rifinita la prova d’identità del dispositivo. Un numero ufficiale discordante tra intestazione e timbro impedisce di usare l’impronta per unire le copie. Nuova prova in sola lettura sui RG 860 e 900 con i testi già salvati, i PDF e gli allegati PEC. Esiti € 500,00 e € 1.300,00, due e quattro fonti, senza blocchi di conferma e senza stato d’incasso attribuito. Quattro test mirati passati.
- Conservata la versione generale v55 di Lettura. Il nuovo campo facoltativo emerge quando cambia il relativo fatto economico. La coda confronta i fatti di liquidazione con la fonte e con l’ultimo esito del motore. Accoda di nuovo le sole fonti attuali interessate dalla regola, senza riaprire i fascicoli già completi che hanno soltanto la versione immediatamente precedente. I guasti e gli incompleti conservano il recupero esistente.
- Primo confronto esteso: completati 115 fascicoli, con 35 esiti concordi e 80 senza esito documentato in entrambe le viste. Nessun duplicato esatto nel campione. I 155 tentativi successivi hanno trovato HTTP 429 (36 in Lettura e 119 in Quadro). La classificazione iniziale li registrava erroneamente come cambi d’impronta. Otto controlli distanziati di cinque secondi sul RG 7646/2023 non hanno visto cambiare i componenti dell’impronta. Il confronto successivo usa una pausa di 0,7 secondi per fascicolo e separa lo stato HTTP dagli esiti.
## 17 novembre 2026 · Registro notifiche e Piano del giorno

- Il controllo della pertinenza confronta il numero di ruolo del frontespizio già indicizzato e l’impronta dell’allegato PEC. La proposta estranea viene annullata solo se le due fonti concordano sul ruolo diverso e il presidio è ancora iniziale, senza conferma, invii o ricevute. Gli originali, la motivazione e l’audit restano consultabili.
- Il Piano del giorno aggiorna le attività di notifica dal registro al momento della materializzazione. Un’attività annullata non occupa più una fascia oraria. L’acquisizione dell’originale pertinente è indicata con la stessa azione nel Registro, nel Piano e nelle Priorità dello studio.
- Per dichiarare depositata la prova si richiedono la correlazione dello stesso atto e della relata, l’invio e le relative ricevute per i destinatari attesi, e un deposito riferito a quella stessa notifica. L’apertura del dettaglio non esegue la riconciliazione delle prove. Verifiche mirate sul repository delle notifiche, il Piano e la proiezione dei termini passate. TypeScript e build completati. Stato della correzione locale e collaudo delle superfici nel verbale esterno al repository. Produzione da verificare.



### Verifica scheduler e fonti del 30 novembre 2026 — rilascio 2.490.17 in verifica

- Sequenza del 29/11 conclusa: 43 passi, con 20 completati, 4 falliti, 8 rinviati, 7 saltati e 4 spenti. Gli esiti storici non sono stati riscritti.
- Recuperi reali sul server: sincronizzazione delle caselle operative senza errori; controllo RAG senza documenti fuori misura o mancanti; 16 agenti Lex senza errori; riconvalida esplicita di 781 schede di conoscenza senza anomalie. I rapporti privati di manutenzione conservano prima/dopo e provenienza.
- Cause corrette nei sorgenti: radice dati persistente della conoscenza; riconoscimento REG.RIC.; distinzione fra termine delle note e opposizione; rinvii espressi con antecedente unico; data effettiva delle note distinta dall'udienza sostituita. Le stesse modifiche sono presenti nella copia locale di lavoro.
- Fonte della maggiorazione storica di sette punti: copia ministeriale MASAF letta e verificata, SHA-256 d5e8e66abce8932c0511590342e586d4283ddde4d7fe95a68d3e7f5a66f8fd7d2. I valori della tabella restano invariati.
- Prove numeriche: 77 calcolatori, 274 casi di riferimento riusciti sia sul server sia in locale; controllati separatamente i valori ufficiali 2026 e il computo di cinque giorni con scadenza festiva. Questo non certifica automaticamente ogni tabella o ogni materia.
- Restano aperti: completamento delle riletture e ricalcolo del guardiano, acquisizioni esterne non riuscite, verifica delle otto tabelle segnalate, campagna reale sul nuovo codice, gate completi e rilascio sul medesimo commit. Nessuna conclusione di funzionamento finale prima di queste prove.

- Prova reale del 30/11 sul server: nella pratica esecutiva il controllo della catena risulta verificato; il modello conserva la data sostituita e usa il termine delle note. Rilevato e corretto anche un impegno generato dal titolo in `daticert.xml`: originale verificato tramite impronta, fatti giudiziali respinti con prova, scadenza superata annullata con storico. Rilettura mirata della sentenza TAR: 13 fatti estratti, 11 verificati; eliminata la natura automatica errata di precedente. Restano da completare le verifiche visive successive e locali.

### 30/11/2026 — controllo conclusivo della copertura 2.490.17
Tutti i test dei 132 job CI eseguiti sono riusciti salvo il confronto finale, bloccato correttamente da un file nuovo non dichiarato nel perimetro. Il nuovo lex/tests/test_conoscenza_runtime_paths.py risulta coperto su 26/26 istruzioni. La baseline resta a789ccf6302820774ce372dba0da052dade09b12: 40.826/46.080 (88,5980903%); la candidata misura 43.502/48.813 (89,1197017%), con perimetro comune all’88,7974277% e nessuna riga coperta persa nei sorgenti invariati. Dichiarata la sola impronta del file aggiunto mediante il contratto già previsto in config/critical-coverage-scope-addition.json; nessuna modifica a soglie, esclusioni, baseline o codice del gate. Rilancio completo sul nuovo commit ancora da verificare; deploy bloccato fino al suo esito.

### 30/11/2026 — riconferma del ciclo dopo la revisione del catalogo, 2.490.18
Causa verificata sul TAR: il catalogo era aggiornato al 30 novembre, mentre la conferma del ciclo documentale restava al 16 novembre; il solo evento non superava il percorso per inventario invariato. Il recupero puntuale tramite API ha aggiornato davvero il ciclo al 30 novembre e chiuso l’avviso. Il riparatore richiede ora questa riconferma attraverso la coda normale, senza rileggere gli oggetti validi. Il test di integrazione con due PDF, catalogo e coda SQL reali fallisce prima della modifica e passa dopo: nessuna rilettura delle fonti valide, avviso chiuso e giro successivo fermo. I 31 test dei moduli guardiano/runtime/verifica-letture passano; controlli pre-push positivi. Primo recupero dei pannelli: 786 salvati su 131 fascicoli, zero errori; secondo giro in corso. Nuovo commit, build locale, CI completa, verifica visiva e deploy della 2.490.18 ancora da completare.

### 30/11/2026 — passaggio delle impostazioni persistenti al worker, 2.490.19
Il primo tentativo registrato dopo il deploy 2.490.18 ha riprodotto il limite inventario e il certificato tributario: i due valori erano presenti nel file ambiente del server, ma assenti dalla mappa condivisa del Compose. Aggiunto il passaggio esplicito a tutti i servizi applicativi, senza ampliare la fiducia TLS e senza cambiare i limiti predefiniti. Il timeout aggiornamenti 300 secondi era gia effettivamente presente. Rilasci e verifiche successive ancora in corso; nessuna attestazione di job riusciti per questi tentativi falliti.

### 30/11/2026 — appuntamenti rinviati nella vista degli impegni, 2.490.20
La prova visiva locale ha mostrato ancora il vecchio appuntamento del 20 aprile 2027 dopo il riallineamento dello stato RINVIATO al provvedimento successivo. La proiezione degli appuntamenti non escludeva quel terminale e lo presentava come udienza futura. La selezione condivisa esclude ora rinviati e annullati; archivio SQL, data e note originali restano conservati. Il nuovo test usa Agenda e repository SQL reali, ricarica i dati e controlla entrambe le condizioni e la conservazione dello storico. Prima della correzione fallisce sulla voce rinviata. Verifiche successive, immagine locale e rilascio ancora da completare.

- Dopo la CI 2.490.19 tutta positiva, il server ha caricato realmente app/scheduler/OCR 58d4cad9 e i tre valori600/CA/300 sono stati letti nel worker. Il workflow si e fermato sulla successiva lettura dello SHA per un reset SSH (exit255), non per un commit diverso. Lo step di sola lettura ritenta ora solo quel codice di connessione, con limite di cinque tentativi; errori applicativi e SHA diversi continuano a fallire. Il test shell con SSH controllato riproduce il fallimento prima della correzione. Nessun ritentativo automatico di comandi remoti mutanti e nessuna modifica alle verifiche della chiave host.

- Collaudo della 2.490.20: 38 test delle viste agenda/fascicolo e 14 test di deploy positivi, inclusi tre casi shell sul reset SSH, errore applicativo e SHA remoto diverso. I due difetti sono riprodotti nei log prima della correzione e risolti nei controlli successivi; controlli pre-push e documenti generati allineati. Verifiche reali della nuova immagine e CI/deploy ancora in corso.

### 30/11/2026 — PDF ufficiale riletto a ogni tentativo, 2.490.21
La verifica della notizia 10162 richiede 195,7 secondi senza scadenza; il tentativo normale successivo impiega ancora 182,3 secondi e viene rinviato, nonostante il PDF sia già scaricato. La cache dei byte non riusava l'esito dell'ispezione. La lettura integrale riuscita è ora registrata dal RegistroLetture in un archivio delle sole fonti pubbliche, separato dai fascicoli. Chiave SHA-256, nome e formato; versione del lettore legata al PDF inspector. Non sono memorizzati come riusciti errori o testo vuoto; una cache indisponibile lascia eseguire l'ispezione originale. Nessun taglio di pagine o testo, nessuna modifica alle soglie, al controllo delle fonti o alla pubblicazione. Due regressioni falliscono prima; tutti i 16 test del modulo passano dopo. Verifica reale con scadenza normale, CI e immagine ancora da completare.

- Collaudo 2.490.21: 36 test mirati positivi (allegati ufficiali, agenda e deploy); verificata invalidazione per byte, nome e versione e conservazione del testo completo. Controlli pre-push e documenti generati allineati. CI e verifica reale sul PDF lento ancora da completare.

### 30/11/2026 — lettura delle notizie CNF, 2.490.22
Il browser e il client curl del server ricevono le pagine originali CNF, mentre requests riceve un 403 CloudFront. Confrontati HTTP/1.1 e HTTP/2: curl funziona in entrambi i casi anche con l'identificazione IUSENTRA invariata; non è dimostrato un problema del solo protocollo HTTP. Aggiunto recupero con curl solo dopo un 403 del client normale sugli host CNF già ammessi. Rimangono HTTPS e verifica TLS, nessun redirect automatico o shell, stessi controlli delle destinazioni, tempi limitati e corpo massimo 3 MiB. Curl e certificati CA inclusi nell'immagine runtime. Gli errori restano errori e non si altera il registro per ottenere un esito positivo.
La regressione della risposta 403 fallisce prima della correzione; 63 prove dei lettori/notiziario passano dopo, inclusi redirect non ammesso, TLS, timeout, dimensioni, metadati errati, client assente e separazione dalle altre fonti. Lettore reale locale: quattro notizie originali datate 26/11/2026 in 2,13 secondi, con URL e sintesi ufficiali. Immagine, CI, job registrato e interfacce del nuovo rilascio ancora da verificare.
Prima di questa correzione, gli archivi ufficiali 2.490.21 hanno completato tutti gli otto passaggi senza errori o incompleti: risolto anche il precedente blocco dei download Normattiva. Copertura successiva 1.031.153 chunk su 1.031.153, zero mancanti, obsoleti attivi o duplicati. Avvisi del guardiano zero. Recupero del controllo PEC storico completato in 5,4 secondi, 322 fascicoli invariati e nessun errore.

- Collaudo 2.490.22: controlli pre-push e documenti generati positivi; 77 test dei lettori, del notiziario e del deploy superati. Verifica reale del raccoglitore CNF su quattro pagine ufficiali positiva. Restano da attestare build immagine locale senza cache, CI completa e lettura del CNF dal runtime installato.

### 30/11/2026 — lettura CNF condivisa tra raccolta, contenuto e verifica, 2.490.23
La prova sul contenuto originale https://www.consiglionazionaleforense.it/web/cnf-news/-/24697-449 ha mostrato il secondo percorso ancora privo di testo: il raccoglitore e il lettore interno usavano trasporti distinti. Il download del lettore e delle verifiche riusa ora il medesimo recupero CNF dopo 403. Restano i controlli preesistenti sugli URL e sui redirect, il limite di byte del chiamante e il budget residuo della verifica; il recupero non riparte con un nuovo budget intero. La risposta riutilizzabile supporta anche la lettura a blocchi. Nessuna modifica alle soglie di pubblicazione, ai modelli o ai dati dei fascicoli.
La regressione del lettore fallisce prima della modifica. Dopo: 115 test positivi su raccoglitori, notiziario, API del lettore, allegati ufficiali e deploy. Inclusi redirect non ammessi, limite configurabile oltre 3 MiB, budget residuo/esaurito e trasporto assente. Prova reale sul medesimo articolo: lettore interno positivo con nove blocchi testuali in 0,62 secondi; la raccolta di quattro notizie ufficiali datate era già positiva in 2,13 secondi. Sorgenti riportati anche nella copia locale di lavoro. Build, CI completa e verifica delle viste installate ancora da completare.

- Collaudo 2.490.23: controlli pre-push e documenti generati positivi; 115 test dei lettori, del notiziario e del deploy superati. Verifica reale del raccoglitore CNF su quattro pagine ufficiali positiva. Restano da attestare build immagine locale senza cache, CI completa e lettura del CNF dal runtime installato.

### 30/11/2026 — controllo periodico CNF sul medesimo trasporto, 2.490.24
Anche il monitor periodico delle fonti usava una richiesta HTTP distinta. Il GET ordinario sugli host CNF passa ora dallo stesso lettore istituzionale con recupero controllato già collaudato; client iniettati, richieste con opzioni specifiche e altre fonti mantengono il percorso esistente. La verifica TLS resta piena e il controllo del certificato non viene ridotto. La regressione con monitor_source e repository reali fallisce prima; dopo, 149 test positivi di raccolta, lettore, verifica, monitor, motori giornalieri e deploy.
Prova reale del monitor su archivio temporaneo isolato: fonte originale CNF HTTP 200, stato ok, confronto del testo normalizzato e nessun avviso, in 2,07 secondi. Rimangono positive le prove reali della raccolta (quattro notizie datate) e del lettore interno (nove blocchi dell'articolo ufficiale). Tutte le modifiche applicative sono riportate nella copia locale; le altre modifiche personali della copia primaria sono conservate. Collaudo dell'immagine definitiva, CI e produzione ancora da attestare.

- Collaudo 2.490.24: controlli pre-push e documenti generati positivi; 149 test dei lettori, del notiziario e del deploy superati. Verifica reale del raccoglitore CNF su quattro pagine ufficiali positiva. Restano da attestare build immagine locale senza cache, CI completa e lettura del CNF dal runtime installato.

### 30/11/2026 — uscita IPv6 delle fonti ufficiali, 2.490.25
La prova sul runtime installato ha isolato un limite ulteriore: CNF restituisce 403 all'IPv4 del server, anche con curl, e 200 all'IPv6 dello stesso server. Il container aveva soltanto IPv4. La rete aggiuntiva Docker, IPv6 con NAT e comunicazione tra container disabilitata, permette la lettura CNF senza ridurre TLS o usare proxy esterni. Applicazione, scheduler e OCR mantengono le proprie reti esistenti; la rete delle fonti non pubblica nuove porte. Il deploy assicura e verifica la rete esterna prima di attivare lo stack; Compose conserva il collegamento ai successivi deploy. File riportati integralmente nella copia primaria locale senza alterare le altre modifiche dell'utente.
Prova reale prima del consolidamento: curl host IPv4 403, host IPv6 200, container IPv4 403; collegato alla rete IPv6 il container restituisce 200 e il lettore interno ricava tre blocchi dalla pagina iniziale CNF. Il collaudo locale 2.490.24 aveva già verificato raccolta, articolo e monitor; tutti i 132 controlli CI sono passati. Collaudo completo e rilascio persistente 2.490.25 in corso.

- Collaudo rete 2.490.25: 157 test mirati e controlli pre-push positivi. Runtime server 2.490.24 collegato alla rete: giro effettivo di 14 fonti senza errori, CNF 12 voci e 6 nuove, articolo nove blocchi, monitor HTTP 200 senza avviso, 9,72 secondi. I 132 gate CI della 2.490.24 sono passati; build e CI della configurazione persistente 2.490.25 da attestare.

### 30/11/2026 — ricalcolo solo al cambiamento delle fonti effettive, 2.490.26
La verifica reale del fascicolo già calcolato ha mostrato un incremento del registro mentre documenti e fatti erano invariati: stato della coda, registro dei tentativi e riscrittura del medesimo esito venivano trattati come fonti nuove. Tre regressioni riproducono il difetto prima della modifica; un controllo positivo dimostra che un documento nuovo invalida solo il fascicolo cui appartiene.
Esclusi dalle revisioni delle fonti le code, gli esiti tecnici dei tentativi e la sintesi derivata. Restano i contatori dei documenti, fatti, verifiche, provvedimenti, dati del fascicolo e delle altre fonti reali. Registrare nuovamente lo stesso esito non modifica il record o il suo orario; il lettore delle proposte già completo non riscrive il riepilogo se non ha oggetti nuovi. Nessuna formula o decisione legale modificata.
Separata la firma del piano dei trigger dall'identità delle fonti: se la migrazione toglie soltanto i trigger tecnici e lascia identici tutti i trigger delle fonti, conserva l'identità precedente e i pannelli già validi. Una modifica reale al piano delle fonti cambia invece identità. Il preparatore resta idempotente e non genera un nuovo backup a ogni controllo. Sullo schema effettivo della produzione, copiato solo nella struttura in memoria senza dati dei clienti, verificati dodici trigger tecnici rimossi, trentasei delle fonti conservati, identità preservata e seconda installazione senza cambiamenti. Il database di produzione è rimasto in sola lettura durante questa prova.
Collaudi su tutte le venti materie: il solo aggiornamento tecnico non invalida alcun fascicolo; un nuovo documento invalida solo quello interessato. Verificati anche due controlli successivi dei pannelli pronti senza nuovo lavoro. La validazione completa e il rilascio installato sono ancora da attestare. Le modifiche sono riportate puntualmente nella copia primaria locale, preservando le altre modifiche dell'utente.
Chiusura CNF 2.490.25: distribuzione e 132 controlli CI positivi, servizi applicativi sani sul server e in locale. Prova del runtime server: 14 fonti raggiunte senza errori, 12 voci CNF, nove blocchi dell'articolo, monitor HTTP 200 senza avvisi. Job registrati completati: monitor 14/14 senza errori in 10,4 secondi e controllo notizie senza fonti scadute. I recuperi generali manuali dei pannelli sono stati fermati alla richiesta dell'avvocato; la nuova correzione evita di usare le scritture di servizio come motivo di altro lavoro.

- Collaudo 2.490.26: 312 test mirati, zero errori, fallimenti o esclusioni; controlli pre-push e documenti generati positivi. Incluse le venti materie, nuova fonte positiva sul solo fascicolo interessato, fonti invariate con due selezioni senza lavoro, idempotenza del riepilogo e compatibilità del piano. Prova in memoria dello schema effettivo del server positiva: identità delle fonti conservata, dodici soli trigger tecnici rimossi, trentasei conservati e seconda preparazione senza cambiamenti. Restano da attestare build senza cache, CI e comportamento della versione installata.

### 30/11/2026 — aggiornamento dei soli fascicoli coinvolti da Agenda e PEC, 2.490.27
Il controllo successivo alla 2.490.26 ha rilevato una seconda origine di lavoro non necessario: la pubblicazione di una voce Agenda prima priva di fascicolo e poi collegata, le corrispondenze PEC e il contatore generale della casella rendevano superati anche i pannelli di pratiche senza nuovi documenti o fatti. La prima correzione delle code resta valida; questa modifica circoscrive la consegna delle fonti ai destinatari effettivi.
Agenda pubblica subito il fascicolo già noto del produttore PEC. Le scritture native riusano il matcher esistente della Lettura per le voci storiche riferite a RG, numero interno o cliente, senza inventare un'associazione: aggiorna le pratiche corrispondenti prima e dopo il cambiamento nella stessa transazione. Il fallback conservativo resta per i writer precedenti o esterni; il marcatore transazionale non sopravvive a un errore o a un rollback. Inclusa la rettifica composta delle udienze duplicate, senza modificare date, equivalenze o verificatori delle prove.
Il linker PEC pubblica le pratiche certe o candidate; le modifiche ai riscontri aggiornano soltanto quelle pratiche, comprese le corrispondenze precedenti da togliere. Le PEC ancora da attribuire restano nel presidio della posta, senza avviare i calcoli di tutte le pratiche. Una nuova esecuzione del linker con esito identico conserva la traccia ma non costituisce una nuova fonte. La casella generale non è più una dipendenza globale dei calcoli: messaggi collegati, allegati e documenti entrano tramite il presidio PEC, il registro delle letture e le fonti del fascicolo.
Un aggiornamento SQL identico dell'Agenda non riscrive il record; mantiene il controllo di concorrenza e salva un modello effettivamente modificato dal chiamante. I collaudi distinguono il controllo tecnico di instradamento dalla validazione della verità giuridica della fonte. Nessuna formula o decisione giudiziale è cambiata. La firma delle fonti resta compatibile soltanto per il passaggio esatto dai vecchi piani: ulteriori tabelle o regole richiedono una nuova impronta. La versione dei pannelli non è aumentata per il solo rilascio.
Collaudi locali: tutte le venti materie, pratiche dello stesso cliente con RG diversi, corrispondenze multiple, cambiamento e rimozione del collegamento, operazioni sulla casella senza nuova fonte del fascicolo, assenza di variazioni, conflitti e rollback. Il test esteso iniziale ha eseguito 664 casi con otto integrazioni non attivate: le sole due attese incompatibili con il nuovo criterio sono state aggiornate e ricontrollate. La verifica completa della versione e la distribuzione sono ancora da attestare. I sorgenti della correzione sono riportati puntualmente nella copia locale primaria, preservando le altre modifiche dell'utente.

- Collaudo finale sorgenti 2.490.27: {"tests": 830, "failures": 0, "errors": 0, "skipped": 8}; tutti i controlli pre-push positivi. Gli undici file funzionali e di test coincidono con la copia locale primaria. Prova dello schema effettivo del server in memoria positiva per tutti e tre gli archivi: conservate le cinque impronte esaminate e preparazione idempotente. Build, CI e verifica dei servizi aggiornati ancora da completare.

### 30/11/2026 — compatibilità dell’Agenda transazionale, 2.490.28
La CI completa della candidata 2.490.27 ha individuato una regressione dell’ottimizzazione delle scritture identiche: la copia in memoria usata dal comando nativo di esito udienza non inizializza il repository dell’Agenda persistente. La candidata 27 non è stata attivata né localmente né sul server. La condizione di ottimizzazione verifica ora esplicitamente la presenza del repository: le copie in memoria mantengono la consegna atomica già esistente tramite lo scrittore SQL, mentre l’Agenda persistente mantiene deduplicazione e controllo di concorrenza. Nessuna regola, formula o data è cambiata. Correzione riportata anche nella copia locale primaria. Primo collaudo 71 test tutti superati; ulteriori comandi, gate, build e verifica reale della versione 28 ancora da completare.

- Collaudo finale sorgenti 2.490.28: 111 test superati, zero errori e zero esclusioni, compresi tutti i test dei comandi e della consegna degli esiti della preparazione udienza, Agenda SQL, modelli in memoria, concorrenza e instradamento delle fonti. Pre-push e contratti generati positivi. La CI della candidata 27 ha dimostrato il difetto prima dell’attivazione; nuova CI, build e prove reali 28 ancora da completare.

### 01/12/2026 — catalogo e richieste di calcolo in Lex, collaudo locale

Nel catalogo generato di Lex mancava il modello «Termine processuale civile in giorni», già disponibile nel motore. La rigenerazione lo riallinea. Le richieste composte dal solo titolo di un calcolatore chiedono ora i dati del caso. Le consultazioni di categorie catastali, indici ISTAT e tassi possono mostrare le rispettive tabelle anche senza filtri. Prima della correzione alcuni moduli restituivano importi iniziali pari a zero o un esito di regolarità in assenza dei dati del caso.

Il test del catalogo verifica la selezione e la risposta deterministica per ciascuno degli 84 titoli. Confronto di impronte, confronto testuale e OCR usano tre componenti dedicati di Strumenti legali. La loro esecuzione tramite Lex e la verifica delle altre aree di IUSENTRA restano aperte. Modifiche nel checkout di collaudo, verifica sul prodotto installato da eseguire.

### 01/12/2026 — accesso agli strumenti documentali dalla chat Lex

Le richieste per confronto di impronte, confronto testuale e OCR aprono dalla chat i moduli originali di Strumenti legali. I due confronti elaborano gli input sul dispositivo. L’OCR usa il flusso di selezione, revisione ed esportazione già autorizzato dell’applicazione. Le domande normative e le operazioni negate non attivano i moduli. Il comando nella cronologia conserva esclusivamente il collegamento al modulo e il suo titolo.

Collaudo locale con studio sintetico autenticato: tutte e tre le destinazioni aprono la shell incorporata e l’API seleziona il componente atteso. Passati 61 test tra instradamento e servizio OCR. La prova del renderer verifica l’azione nella cronologia e il rifiuto di indirizzi estranei. Restano da verificare l’interazione nei tre moduli sul prodotto installato e l’esecuzione diretta su allegati già acquisiti in Lex.

### 01/12/2026 — menu e sottomenu IUSENTRA nella chat Lex

Le richieste di navigazione della chat usano le stesse voci della ricerca laterale, comprese le sezioni chiuse e i raggruppamenti di Gestione e strumenti. L’elenco deriva dal profilo e dai moduli abilitati nella sessione. Le risposte riportano il percorso della voce e il collegamento. Le richieste giuridiche e quelle di calcolo mantengono il proprio instradamento.

Browser Chromium con studio sintetico autenticato: 70 voci disponibili, collegamenti confrontati con quelli della ricerca laterale e risposta Lex per Nuovo Appuntamento verificata. Positivi controllo TypeScript, test di ricerca e rendering della chat, build del bundle e verifica della provenienza. Collaudo servito su porta separata. Il servizio installato sulla porta 8080 richiede ancora verifica della candidata. Il riconoscimento del menu copre le destinazioni, mentre la descrizione e l’esecuzione di ogni operazione interna richiedono prove per modulo.

### 01/12/2026 — funzioni dei moduli consultabili nella chat Lex

Le richieste «Cosa posso fare in Agenda?» e «Come funziona Preventivi e Incarichi?» ora descrivono le operazioni accessibili oltre alla posizione nel menu. Per i moduli censiti Lex riusa titoli, descrizioni e schede operative dell’applicazione. Le schede collegate vengono filtrate con le stesse verifiche di permesso e abilitazione della navigazione. Per Agenda sono state verificate le azioni visibili nella pagina e i dati richiesti per preparare un appuntamento.

Nel browser con studio sintetico autenticato risultano disponibili il collegamento d’importazione del calendario e la descrizione del conferimento di incarico. Il quesito sul termine per il deposito mantiene il percorso giuridico. Passati test di navigazione e renderer, controllo TypeScript, build e controllo provenienza. La consultazione delle schede non attesta l’esecuzione di tutte le operazioni né copre le azioni senza scheda nei singoli moduli.

### 01/12/2026 — preparazione e salvataggio di un appuntamento da Lex

Per una richiesta esplicita con titolo tra virgolette, data e ora, Lex prepara il modulo Agenda per appuntamento, udienza o promemoria. L’eventuale durata rispetta gli incrementi del modulo. I dati della bozza restano nella sessione del browser e sono rileggibili dal profilo e dallo studio che l’hanno preparata. L’indirizzo contiene soltanto un identificativo temporaneo. Il salvataggio usa il modulo originale, con controllo disponibilità, gestione conflitti e autorizzazione del server. La bozza è rimossa al salvataggio confermato.

Prova Chromium con studio sintetico: chat → modulo incorporato → dati precompilati → salvataggio → lettura dall’API Agenda. Verificato un singolo evento con data, ora e durata corrette e ripristino del modulo vuoto riaprendo la bozza consumata. Passati undici test JavaScript, verifica del renderer, controllo TypeScript, build, provenienza e due controlli di cache dello script Lex. La prova copre il salvataggio dell’appuntamento e la validazione della richiesta di udienza. Restano da verificare gli altri tipi e operazioni di Agenda e le azioni negli altri moduli. La candidata è stata provata su una porta di collaudo separata da 8080.

### 01/12/2026 — scadenza manuale da Lex

Per una richiesta esplicita con titolo e data, Lex apre il modulo Nuova Scadenza precompilato. Usa il tipo generico Altro e lascia al profilo la verifica di classificazione, fascicolo e responsabile. La data proviene dalla richiesta. La compilazione non imposta un termine processuale, un profilo di calcolo o il carattere perentorio. La richiesta di calcolare un termine continua a usare il percorso dei calcolatori. Il modulo salva con la route nativa dopo conferma dell’utente. Il contenuto della bozza è legato alla sessione, allo studio e al profilo con permesso di scrittura.

Prova Chromium con studio sintetico: nessuna scadenza prima della conferma, salvataggio di una sola scadenza alla data indicata, verifica dal registro via API e rimozione della bozza. Riprovata la creazione di un appuntamento dopo la condivisione della gestione delle bozze. Passati 23 test JavaScript, verifica del renderer, due controlli di cache dello script, TypeScript, build e provenienza. La prova riguarda la creazione manuale e non certifica l’esecuzione di tutte le operazioni dello Scadenziario.

### 01/12/2026 — anagrafiche e procura alle liti con cliente nominato in Lex

Lex prepara schede distinte per cliente persona fisica, cliente persona giuridica e soggetto. Il ruolo del soggetto è indicato dall’utente. Il modulo nativo conserva i propri controlli e richiede all’utente di completare gli ulteriori dati obbligatori. Le bozze Lex usano la sessione del browser e restano separate dalle bozze automatiche del modulo. Prova Chromium con studio sintetico: salvataggio nativo e successiva rilettura dei tre tipi di scheda.

Per «Genera una procura alle liti per [cliente]», la scheda nominata prevale sul contesto aperto. Il risolutore distingue omonimi, riconosce nome completo o identificativo e verifica che il fascicolo appartenga al cliente. Un fascicolo espressamente richiesto e assente non viene sostituito. Il modello ufficiale del catalogo interno mostra un’anteprima con i dati disponibili, segnala i campi da completare e apre il compilatore con la scheda selezionata. Con app sintetica autenticata è stato verificato il passaggio dall’anagrafica alla risposta di chat con codice fiscale e indirizzo, oltre al percorso del compilatore. L’anteprima del caso provato richiedeva dati ulteriori e non è stata firmata o salvata come atto definitivo.

### 01/12/2026 — riuso dell’anagrafica negli altri atti e lettura diretta

Per le richieste di compilazione che indicano esplicitamente «per il cliente …», Lex cerca il riferimento nell’anagrafica, verifica il profilo e riusa i campi nel modello individuato. Il cliente nominato prevale sul contesto aperto. Il fascicolo indicato deve appartenere al cliente e non è sostituito se assente. Se manca un fascicolo, si può aprire il compilatore con i dati già disponibili e completare la pratica prima di salvare. Prova autenticata su procura e diffida con verifica del collegamento alla scheda, del codice fiscale e dell’indirizzo.

Per «Mostrami tutti i dati anagrafici del cliente …», Lex legge le schede ammesse dalla stessa regola di visibilità delle cartelle cliente. Mostra nelle schede della chat i campi compilati del modulo anagrafico raggruppati per identità, recapiti, indirizzi, documento e dati di studio. Il collegamento apre la fonte concreta. Il perimetro di questa prova è la scheda anagrafica, con dati sintetici verificati nel browser. Allegati, comunicazioni, procedimenti e altri contenuti della cartella richiedono prove distinte.

### 01/12/2026 — consultazione della cartella cliente da Lex

Richieste come «Mostrami la cartella completa del cliente Mario Rossi» o «Elenca i documenti del cliente Mario Rossi» riusano le letture della cartella IUSENTRA. Ogni sezione è letta con il permesso corrispondente e soltanto per una scheda cliente visibile e risolta. La risposta mostra il conteggio per sezione, le voci impaginate e i collegamenti alle fonti. È possibile chiedere una singola sezione e la pagina successiva. La funzione consulta il catalogo dei documenti, senza attestare la lettura del loro contenuto.

Prova Chromium con studio sintetico autenticato: fascicolo, documento associato, appuntamento e scadenza mostrati nella chat, collegamento alla cartella corretto e fascicolo estraneo escluso. Test mirati su permessi, pagine successive e repository delle sezioni non richieste. Restano da verificare su dati di collaudo le altre sezioni e la consultazione integrale dei singoli documenti e messaggi.

### 01/12/2026 — lettura del contenuto dei documenti da Lex

Richieste come «Leggi il documento “Atto.pdf” del cliente Mario Rossi pagina 2» risolvono il documento per nome o ID all’interno dei fascicoli autorizzati del cliente, oppure nel fascicolo aperto. I nomi ambigui richiedono una scelta e i documenti eliminati sono esclusi. La trascrizione riusa il lettore nativo e l’estrazione documentale di IUSENTRA, mostra pagina, parti successive e fonte originale, e distingue il risultato OCR dal testo nativo. Il testo trascritto viene mostrato come testo semplice.

Nel browser con studio sintetico sono stati verificati il contenuto di un file TXT, la seconda pagina di un PDF nativo e i collegamenti ai documenti originali. I test mirati coprono anche un messaggio EML in archivio, l’uscita oltre l’ultima pagina e l’esclusione di un duplicato eliminato. La prova non attesta la lettura delle caselle di posta né il riconoscimento OCR per ogni formato e dispositivo.

### 01/12/2026 — lettura diretta di PEC e posta ordinaria da Lex

La richiesta «Leggi la PEC con oggetto …» o «Leggi l’email ordinaria con id …» usa la casella del tenant attivo e il permesso di lettura dei messaggi. La ricerca per oggetto è esatta e gestisce gli omonimi indicando ID, mittente e data. Il dettaglio riusa il lettore nativo della casella, mostra corpo e allegati disponibili, distingue il MIME originale dal testo ricostruito e conserva lo stato di lettura. Il corpo esteso è consultabile in parti. La richiesta non sincronizza la posta né crea un catalogo mancante.

Prova Chromium con studio sintetico: verificati una PEC e un’email ordinaria, con corpo, allegato, provenienza EML, collegamento alla casella e stato non letto invariato. Eseguiti 36 test del repository su SQLite e PostgreSQL isolato, oltre alle prove di autorizzazione, renderer e dettaglio nativo. Resta da verificare la lettura diretta di ogni tipo di allegato e gli altri flussi operativi della posta.

### 01/12/2026 — lettura diretta degli allegati di casella da Lex

La richiesta «Leggi l’allegato “Atto.pdf” della PEC con oggetto “Invito” pagina 2» risolve il messaggio nel tenant attivo e usa il recupero nativo degli allegati da file, archivio o EML. Il testo riusa il lettore documentale, con pagine, parti, fonte originale e indicazione OCR quando applicabile. Allegati omonimi si distinguono per indice della casella.

Verifica Chromium autenticata su studio sintetico con lettura da EML di un allegato TXT via nome nella PEC e via indice nella posta ordinaria, collegamenti originali e stato non letto conservato. I test verificano anche la separazione fra oggetto, nome, pagina e parte, e il rifiuto prima di accedere alla casella senza permesso. La verifica browser riguarda il TXT.

### 01/12/2026 — sentenza dal fascicolo per cliente, RG e ufficio

Lex risolve il cliente visibile e il numero/anno di ruolo nei fascicoli a lui associati. Si può aggiungere «presso il Tribunale di Milano» oppure «ufficio giudiziario …» dopo il RG. Il nome o codice ufficio deve coincidere con il fascicolo. Più fascicoli dello stesso cliente con quel RG richiedono un’ulteriore scelta. L’apertura mostra il PDF nella chat e offre il collegamento al visualizzatore nativo.

Per la sintesi o con l’ufficio indicato, Lex confronta anche l’intestazione del PDF con il fascicolo, rifiuta le discordanze rilevate e distingue il riscontro nel fascicolo dalla conferma nel documento. La sintesi legge le pagine del PDF selezionato e mostra estratti di fatti, motivazione e dispositivo con rimandi alla pagina e indicazione di eventuali estrazioni mancanti. Una richiesta immediatamente successiva come «Fammi una sintesi» conserva i riferimenti della richiesta precedente.

La ricerca riguarda le sentenze archiviate nei fascicoli IUSENTRA. Le comunicazioni presenti esclusivamente in PEC richiedono l’acquisizione nel fascicolo o la lettura per messaggio e allegato.

Verificati in Chromium il rifiuto di un ufficio diverso da quello registrato, la conferma dell’ufficio dall’intestazione del PDF, la restituzione dei byte originali, la sintesi contestuale su due pagine e l’esclusione di un altro cliente. Test mirati su selezione con RG uguale tra uffici, normalizzazione del numero e dell’ufficio, codice del portale e mantenimento dell’ufficio nella richiesta successiva.

### 01/12/2026 — apertura fascicolo dal modulo nativo tramite Lex

«Prepara un fascicolo civile per il cliente Mario Rossi titolo “Restituzione del bene” oggetto “Consegna del bene trattenuto”» verifica il permesso di scrittura, seleziona la scheda visibile del cliente e apre la normale pagina di creazione con tipo, titolo, oggetto e cliente. Il modulo salva con la normale richiesta di IUSENTRA dopo l’azione dell’utente. Il collegamento riusa i parametri di precompilazione della pagina nativa.

Verifica Chromium autenticata su studio sintetico con comando dalla chat, precompilazione dei quattro dati e risposta positiva al salvataggio dal pulsante del modulo. Test per il permesso di scrittura, l’esclusione di un cliente estraneo e la distinzione tra accesso a un fascicolo esistente e creazione.

### 01/12/2026 — consultazione delle ore lavorate tramite Lex

Lex applica i filtri di cliente e periodo di Ore lavorate alle registrazioni visibili. Il riepilogo usa le statistiche native per tempo, valore fatturabile e voci annullate. Mostra le righe in pagine da otto e apre il timesheet con gli stessi filtri. La domanda «Quante ore ho lavorato…» restringe la lettura alle registrazioni del profilo attivo.

Verifica Chromium autenticata con registrazioni sintetiche. Due righe di novembre per il cliente richiesto hanno totalizzato 105 minuti nella chat e nell’API nativa. Sono state escluse una voce di ottobre e una di un altro cliente. Test mirato sul parsing del periodo e sul permesso di lettura.

### 01/12/2026 — registrazione del tempo tramite Lex

«Registra 75 minuti per “Esame contratto” il 20/11/2026 non fatturabile» apre Ore lavorate con descrizione, durata, data e fatturabilità compilate. Il modulo lascia selezionabili cliente e fascicolo e usa il normale comando Salva attività. La bozza resta nella sessione del titolare e viene rimossa dopo la conferma del server.

Verificati in Chromium i dati precompilati dalla chat, il salvataggio dalla finestra del timesheet, la lettura della voce dall’API nativa e il consumo della bozza. Passati i test del parser, il controllo TypeScript, la build e la verifica degli asset pubblicati.

### 01/12/2026 — consultazione degli appuntamenti di Agenda tramite Lex

Lex consulta gli appuntamenti operativi per giorno o intervallo, eventualmente per cliente visibile, oppure mostra solo le udienze. Riusa la normalizzazione degli appuntamenti dell’Agenda e mostra ora locale, durata, responsabile, luogo, procedimento, note e collegamento al record quando presenti. Le voci completate e annullate seguono il filtro dell’Agenda operativa. Questa verifica riguarda gli appuntamenti del repository Agenda.

Prova Chromium autenticata su studio sintetico con consultazione e udienza nello stesso giorno, esclusione dei record di un’altra data o di un altro cliente, filtro udienze e verifica di orario e collegamento confrontati con l’API nativa.

### 01/12/2026 — consultazione delle scadenze registrate tramite Lex

Lex riusa le viste native dello Scadenziario per mostrare scadenze aperte, scadute, imminenti, completate o tutte. I filtri per periodo e cliente si applicano alle voci visibili. Nella chat compaiono data, stato, priorità, fascicolo e collegamento al record. I periodi relativi e assoluti condividono la stessa interpretazione con l’Agenda. La consultazione legge le scadenze già registrate.

Prova Chromium autenticata con scadenze sintetiche. Confrontati data, stato e collegamento con l’API dello Scadenziario. Una scadenza fuori periodo e una collegata al fascicolo di un altro cliente sono risultate escluse. Test su filtro, periodo condiviso e permesso.

### 01/12/2026 — consultazione di Soggetti e Parti tramite Lex

«Mostrami tutti i dati anagrafici del soggetto Carlo Verdi» legge i campi della scheda nativa Soggetti e Parti. «Mostrami le parti del fascicolo …» legge il cliente collegato, i ruoli espliciti dei soggetti e la controparte inserita direttamente nel fascicolo. La consultazione distingue i ruoli del soggetto e rispetta la visibilità del fascicolo. I riferimenti ambigui richiedono un identificativo.

Prova Chromium autenticata su studio sintetico. Verificati recapiti e indirizzo nella scheda nativa, due ruoli dello stesso soggetto, la nota del ruolo e il collegamento al fascicolo. Test del riconoscimento delle richieste e del permesso.

### 01/12/2026 — dettaglio preventivo tramite Lex

Lex apre in chat un preventivo archiviato individuato per numero, ID o oggetto esatto associato al cliente. Usa la stessa proiezione della scheda nativa per totale, stato, scadenza e importi delle singole voci. L’eventuale piano di pagamento salvato viene mostrato con rate, date e stato registrato. Numero e fonte accompagnano ogni pagina del dettaglio.

Prova Chromium autenticata su studio sintetico con due preventivi di clienti diversi e oggetto uguale. Verificati importo totale, importo e descrizione della voce, collegamento al preventivo e rifiuto della combinazione con il cliente errato. La prova browser riguarda i preventivi con voci professionali.

### 01/12/2026 — dettaglio conferimento d’incarico tramite Lex

Lex consulta il conferimento salvato per numero, ID oppure per oggetto esatto e cliente. Riusa la proiezione della scheda nativa per compenso, data dell’incarico, referente, stato della firma e dati collegati. Il preventivo di origine è mostrato quando risulta associato allo stesso cliente. I collegamenti aprono il conferimento e il preventivo nello studio.

Prova Chromium autenticata su studio sintetico con preventivo convertito in conferimento. Verificati compenso, data, referente e collegamenti contro l’API nativa. Superati i test mirati sul permesso e il riconoscimento del comando.

### 01/12/2026 — dettaglio di parcelle, fatture e proforma tramite Lex

Lex risolve il documento per numero oppure ID, con verifica facoltativa del cliente. Usa la proiezione della scheda di fatturazione per totale, stato, scadenze e voci. Gli importi di cassa e il residuo provengono dal riscontro degli incassi. Se il saldo non è riscontrato, Lex lo dichiara senza desumerlo dallo stato del documento.

Prova Chromium autenticata su studio sintetico per totale, voci, collegamento e rifiuto del cliente errato. Il saldo dopo un acconto è stato verificato con il repository SQLite reale e il payload di Lex. La prova PostgreSQL del medesimo test era disattivata in questa esecuzione. La fixture Chromium non ha la preparazione SQL di Prima nota per registrare incassi.

### 01/12/2026 — consultazione dei depositi e delle ricevute tramite Lex

Lex riusa la proiezione dei depositi del fascicolo e permette di selezionare un deposito per ID. Mostra stato, canale e riscontri delle ricevute registrate. Le prove collegate sono apribili dalla chat con il permesso di lettura dei messaggi. I depositi di simulazione sono identificati come tali. Il risultato deriva dall’archivio IUSENTRA.

Prova Chromium autenticata su studio sintetico con un esito accettato registrato e un esito di simulazione. Verificati stato, quattro indicatori delle ricevute, filtro per ID e collegamento alla sezione Deposito del fascicolo. La prova non include la sincronizzazione con un portale esterno.

### 01/12/2026 — consultazione dei presìdi di notifica tramite Lex

«Mostrami lo stato delle notifiche legali del fascicolo …» legge il registro dei presìdi attivo per lo studio. Il risultato mostra stato, canale, documento, destinatari e conteggio delle consegne PEC collegate. Si può individuare un singolo presidio per ID e aprirlo nel modulo nativo. Lex legge il repository in sola lettura e rispetta entrambi i permessi di messaggi e fascicoli.

Prova Chromium autenticata su studio sintetico con registro attivo. Confrontati stato del presidio e del destinatario con l’API nativa. Verificati collegamento, consultazione per ID e rifiuto di un ID appartenente a un altro fascicolo.

### 01/12/2026 — ricerca trasversale negli archivi tramite Lex

«Cerca nello studio “…”» interroga l’indice di Ricerca Studio in sola lettura. Le categorie sono filtrate per permesso, le cartelle collegate per visibilità corrente. I documenti ancora presenti nel fascicolo rimandano direttamente all’originale. I risultati consultabili sono impaginati e il collegamento al modulo nativo conserva la ricerca.

Prova Chromium autenticata su studio sintetico con fascicolo e documento indicizzati. Confrontati i risultati della chat con l’API di Ricerca Studio e verificato il collegamento diretto al documento. Test con cartella condivisa per l’esclusione di un fascicolo estraneo e la mancata modifica dello schema in lettura.

### 01/12/2026 — consultazione di Priorità dello studio tramite Lex

Lex riusa il quadro operativo di Priorità dello studio con il suo ordinamento, filtri per area e fascia, e i collegamenti alle voci. Verifica la visibilità delle cartelle collegate prima di mostrarle. Eventuali sorgenti non disponibili sono indicate nella risposta.

Prova Chromium autenticata su studio sintetico con una scadenza per oggi e una per domani. La chat ha mostrato la scadenza di oggi con la stessa indicazione e lo stesso collegamento registrati nel quadro nativo. Verificato il filtro del giorno; le altre aree richiedono prove dedicate.

### 01/12/2026 — consultazione del piano Oggi tramite Lex

«Mostrami il piano di oggi» consulta lo snapshot personale dello stesso servizio della pagina Oggi. Le attività mostrano motivo, priorità, scadenza, fonte e collegamento quando presenti. Lex distingue un giorno senza piano e segnala quando la copertura delle fonti è incompleta. La consultazione non genera lo snapshot.

Prova Chromium autenticata su studio sintetico. Verificate l’attività personale confrontata con l’API nativa, l’esclusione di un'attività di un altro operatore e la risposta per domani senza piano. Il blocco degli appuntamenti fissi richiede una prova browser separata.

### 01/12/2026 — indicatori della Panoramica tramite Lex

«Mostrami la panoramica dello studio» legge il quadro della schermata iniziale tramite lo stesso servizio e la stessa cache. Gli indicatori richiedono i permessi delle fonti corrispondenti. Una fonte degradata appare come dato non disponibile e un quadro in attesa di aggiornamento viene riconosciuto come tale.

Prova Chromium autenticata su studio sintetico con corrispondenza del conteggio Agenda tra chat e API nativa, e verifica dei collegamenti. Test mirati su autorizzazione, fonte PEC assente, cache e percorso HTTP nativo. Gli altri indicatori non sono stati tutti collaudati nel browser.

### 01/12/2026 — sentenza allegata a una PEC tramite Lex

Se il fascicolo non contiene ancora la sentenza, Lex può cercare la PEC in arrivo o archiviata nello stesso studio, con il permesso di lettura. La ricerca considera le comunicazioni giudiziarie riconducibili al fascicolo con allegato identificabile come sentenza. Prima di mostrare l'originale verifica nel PDF cliente, numero e anno RG e ufficio giudiziario. Se il riscontro è incompleto o risultano più PDF distinti, Lex non seleziona un allegato per supposizione.

Collaudo Chromium su studio sintetico. Verificati anteprima del PDF originale dalla PEC, collegamento alla comunicazione, sintesi successiva con riferimento alla seconda pagina e stato di lettura invariato. Un PDF intestato a un altro cliente con lo stesso RG e ufficio è stato escluso. Il collaudo non ha interrogato servizi giudiziari esterni.

### 01/12/2026 — riscontro della sentenza sul catalogo PolisWeb

Per una sentenza archiviata, Lex cerca un riscontro aggiuntivo nel catalogo PolisWeb già acquisito nello stesso fascicolo. Il riscontro richiede il codice dell'ufficio sul fascicolo, una voce del catalogo PolisWeb/PST, l'identificativo esatto del documento e la corrispondenza esplicita di numero e anno RG. Se disponibile, la risposta cita il catalogo e collega il fascicolo. Questo riscontro riguarda i metadati associati al documento e non verifica i byte presso il portale.

Test mirato con riscontro positivo e rifiuto di RG, anno, identificativo e fonte discordanti o ufficio assente. Durante la verifica non è stato contattato il portale ministeriale.

### 01/12/2026 — inventario dei documenti del fascicolo tramite Lex

«Elencami i documenti del fascicolo» consulta l'inventario della schermata Documenti. Si può filtrare per documenti archiviati, del portale o da acquisire. Lex mostra lo stato e collega il file locale oppure il percorso nativo di acquisizione. Il fascicolo va identificato senza ambiguità e deve essere visibile al profilo.

Collaudo Chromium con fascicolo sintetico. Verificati la risposta nella chat, l'apertura del PDF originale e il filtro senza risultati quando nessuna voce è da acquisire. Test Flask sull'inventario con entrambi gli stati, sul link di acquisizione PST per l'identificativo esatto, sui permessi e sull'esclusione del fascicolo di un cliente non visibile. L'acquisizione dal portale non è stata eseguita.

### 01/12/2026 — sentenza disponibile per acquisizione da PolisWeb

Quando Lex trova solo i metadati della sentenza nel catalogo acquisito e non ha un PDF verificabile in archivio o in PEC, indica il percorso nativo di acquisizione per l'identificativo esatto. La sincronizzazione conserva ora numero e anno RG per ciascuna voce. Una voce priva di questi dati richiede un nuovo allineamento per poter fornire il riscontro.

Collaudo Chromium su studio sintetico con catalogo scritto dal servizio nativo. Verificati il link all'identificativo pertinente, l'esclusione di una sentenza di altro RG e la risposta alla richiesta di sintesi in assenza del PDF. Passati 11 test mirati. Il download dal portale ministeriale non è stato eseguito.

### 01/12/2026 — collegamento Lex all'acquisizione mirata PST

Il collegamento dalla sentenza individua il fascicolo locale e apre il wizard per un solo documento, con ufficio, numero e anno RG precompilati. Se è disponibile l'identificativo ministeriale, anteprima e selezione usano quell'identificativo e non ripiegano sul nome o su altri documenti quando manca una corrispondenza.

Collaudo Chromium dallo studio sintetico fino al wizard con verifica del numero RG nel modulo. Quattro test mirati includono il caso con nome coincidente ma identificativo diverso e il caso con identificativo assente dall'anteprima. Typecheck e bundle pubblicato verificati. L'accesso al registro reale, il download e l'importazione effettiva restano da collaudare.

### 01/12/2026 — controllo dell'identificativo durante l'importazione PST

Nell'acquisizione mirata, l'importazione PST verifica che il file ricevuto riporti esattamente l'identificativo ministeriale richiesto, prima di completarne i metadati con quelli dell'anteprima. I percorsi di importazione ordinaria e assistita escludono file omonimi e privi dell'identificativo, e interrompono l'operazione se più file distinti riportano l'identificativo richiesto.

Quindici test mirati passati. Le prove HTTP con fixture sintetiche hanno verificato entrambi i percorsi e riletto dal fascicolo il solo documento con l'identificativo corretto. La prova verifica i metadati consegnati dal percorso di importazione e non ha interrogato il registro ministeriale.

### 01/12/2026 — cronologia del fascicolo tramite Lex

«Mostrami la cronologia del fascicolo» consulta attività processuali e cambi di stato secondo le regole della schermata nativa. Sono consultabili anche le sole attività, i cambi di stato o gli eventi tecnici. Le voci riportano i collegamenti documentali quando registrati. La conferma delle udienze usa l'Agenda solo con il permesso di lettura.

In Chromium, su studio sintetico, un'attività inserita dal servizio nativo è stata riletta in chat e ritrovata da lì nella Cronologia della pratica. Passati 26 test nella suite mirata, inclusi storico, eventi tecnici, collegamento documentale e visibilità. La conferma delle udienze in Agenda non è stata provata in Chromium.

### 01/12/2026 — registro di cancelleria tramite Lex

«Mostrami le variazioni dal registro di cancelleria del fascicolo» consulta gli stessi dati del pannello nativo, con verifica dei permessi e della visibilità del fascicolo. La risposta indica ufficio, RG, ultimo allineamento e ultime variazioni conservate. La consultazione non avvia una sincronizzazione.

In Chromium una variazione sintetica della data di udienza è stata confrontata con il valore dell'API nativa. Passati 27 test nella suite mirata, inclusi visibilità e archivio delle variazioni invariato. Il registro remoto non è stato interrogato.

### 01/12/2026 — registrazione di un'attività processuale da Lex

Lex risolve il fascicolo visibile e compila data, titolo, tipo e descrizione nel modulo della Cronologia della pratica. Il modulo lascia verificare e modificare i dati prima del salvataggio con «Aggiungi». I dati precompilati viaggiano nel frammento del collegamento e sono rimossi dalla barra dopo l'apertura del modulo.

In Chromium su studio sintetico verificati i quattro valori precompilati, il salvataggio attraverso il modulo nativo e la successiva lettura in chat. Passati 28 test della suite mirata, il typecheck e la verifica del bundle pubblicato.

### 01/12/2026 — profilo e stato del fascicolo tramite Lex

Lex consulta la scheda visibile del fascicolo usando le righe del profilo nativo. Sono disponibili stato registrato, dati di ruolo e scheda completa, con collegamenti al profilo e all'anagrafica associata. L'agenda contribuisce alle date solo quando consultabile dal profilo e il compenso pattuito richiede il permesso di lettura della fatturazione.

In Chromium, su studio sintetico, numero RG e ufficio in chat sono stati confrontati con il profilo restituito dall'API nativa. Passati 29 test nella suite mirata, inclusi stato, autorizzazioni e omissione delle note riservate.

### 01/12/2026 — udienze e scadenze del fascicolo tramite Lex

Lex consulta udienze, appuntamenti e scadenze del fascicolo, con i permessi distinti delle due fonti. Usa i dati in formato nativo e le precedenze della vista Agenda del fascicolo, inclusa la riconciliazione di voci equivalenti e l'ordine tra eventi prossimi e passati.

In Chromium su studio sintetico verificati udienza e termine rispetto all'API nativa e il collegamento alla sezione. Passati 30 test nella suite mirata, inclusi permessi, ordine, deduplicazione e isolamento degli altri fascicoli.

### 01/12/2026 — esportazione della procura precompilata con l'anagrafica

Provato in Chromium il percorso da «Genera una procura alle liti per Mario Rossi» all'esportazione RTF dal redattore nativo. Il file scaricato è un RTF e contiene il nominativo registrato, il codice fiscale e l'indirizzo della scheda sintetica selezionata da Lex. Passato anche il test HTTP di regressione sull'esportazione con cliente selezionato. Il caso senza fascicolo produce una bozza da completare con il procedimento prima dell'uso. Non è stata apposta una firma.

### 01/12/2026 — procura con RG e ufficio giudiziario

Lex distingue, entro i fascicoli visibili del cliente, numero e anno RG e ufficio giudiziario, anche tramite il codice dell'ufficio. La verifica dei duplicati di IUSENTRA include ora l'ufficio, evitando di accorpare pratiche dello stesso cliente con uguali estremi di ruolo in tribunali diversi.

In Chromium, su studio sintetico, creati due fascicoli con stesso cliente, numero e anno presso Roma e Milano. Lex ha scelto Milano su richiesta. L'RTF esportato contiene l'oggetto del fascicolo di Milano e i dati anagrafici del cliente. I fascicoli già accorpati prima della modifica richiedono verifica sui dati originari. La proiezione SQL dell'elenco deve essere riallineata con `scripts/fascicoli_list_query_index.py` al passaggio alla nuova versione. Nessun riallineamento dei dati reali è stato eseguito.

### 01/12/2026 — procura alle liti per persona giuridica

Lex e il compilatore nativo leggono dall'anagrafica la natura giuridica, gli identificativi della società, la sede legale e il rappresentante con il suo codice fiscale, quando registrato. La bozza distingue la società conferente dal nominativo in firma. Se il rappresentante manca, Lex segnala il campo da completare e il controllo della bozza lo riporta come obbligatorio.

Collaudo Chromium da richiesta Lex al download RTF su società sintetica. Verificate sede legale, partita IVA, generalità e codice fiscale del rappresentante, nominativo in firma ed esclusione dell'indirizzo di recapito. Verifiche automatiche anche sul rappresentante mancante e sui modelli esistenti.

### 01/12/2026 — audit del fascicolo tramite Lex

Lex consulta lo stesso servizio del pannello Audit, con i permessi di fascicolo e audit e il controllo di visibilità. Le voci operative mostrano dettagli e documenti collegati. Le voci probatorie riportano gli indicatori del registro e i collegamenti alle prove quando disponibili.

In Chromium su studio sintetico verificato un evento registrato dal servizio operativo e confrontato con l'API nativa. Passati 34 test delle suite mirate, inclusi autorizzazione, fonte documentale e distinzione tra audit operativo e probatorio. Firma, conservazione immutabile e download del pacchetto probatorio non sono stati collaudati in browser.

### 01/12/2026 — Registro attività dello studio tramite Lex

Lex consulta il Registro attività con il permesso audit.leggi e usa il servizio nativo per filtrare per operatore, azione e periodo prima del limite di 200 eventi. Il collegamento riapre il Registro con gli stessi parametri. La risposta mostra i dettagli già elaborati dal servizio del registro.

In Chromium su studio sintetico verificati l'evento selezionato, l'esclusione dell'altra azione e la conservazione dei filtri nell'API richiamata dal pannello nativo. Passati 38 test mirati, il controllo dei tipi e la verifica del bundle pubblicato.

### 01/12/2026 — utenti, profili e permessi dello studio tramite Lex

Lex consulta gli utenti dello studio con il filtro facoltativo per stato e ruolo. La scheda nominativa legge i valori autorizzati di Gestione utenti e può mostrare i permessi effettivi con gli override. La vista Profili riporta i permessi di base del ruolo. Il permesso utenti.leggi precede l'accesso a entrambe le fonti.

In Chromium su studio sintetico verificati scheda, ruolo e consultazione dei permessi con confronto alle API native. Passati 58 test mirati, inclusi isolamento tra studi, override e assenza di credenziali nel payload. La funzionalità è di consultazione.

### 01/12/2026 — compilazione PEC ed email ordinaria tramite Lex

Lex risolve il destinatario dall'anagrafica visibile, direttamente o dal cliente del fascicolo. Usa l'indirizzo del canale richiesto e apre il compositore con destinatario, oggetto e testo. Il contenuto passa nel frammento del collegamento, che viene rimosso dopo l'apertura. La modifica manuale del destinatario rimuove l'associazione automatica all'anagrafica. La composizione non salva una bozza nel repository e non invia.

In Chromium su studio sintetico verificati i valori PEC precompilati, l'associazione al cliente, la rimozione dell'associazione cambiando destinatario e l'assenza di richieste di invio. Passati 34 test della suite mirata, incluso il recapito del canale ordinario, oltre a typecheck e verifica del bundle. L'invio non è stato eseguito.

### 01/12/2026 — Conto economico del fascicolo tramite Lex

Lex usa la proiezione del pannello Conto economico per consultare le voci e il percorso contabile del fascicolo visibile. Mostra importo, stato e fonte, con collegamenti interni alle evidenze disponibili. Durante un aggiornamento segnala che usa l'ultimo conto e omette il prossimo passo. La richiesta non registra pagamenti né genera documenti economici.

Collaudo Chromium su studio sintetico. La spesa di 42,50 euro e la sua fonte coincidono con l'API del pannello nativo. Sono passati 70 test nelle suite mirate, compresi visibilità del fascicolo, dati provenienti dalla sentenza e stato in aggiornamento.

### 01/12/2026 — elenco dei fascicoli non archiviati tramite Lex

Lex consulta il catalogo SQL nativo con filtri per cliente, stato, ufficio, RG e testo, e usa conteggio e paginazione SQL. Per profili senza visibilità globale l'ambito include solo fascicoli senza cliente o collegati a clienti condivisi. Il collegamento tra fascicolo e cliente viene verificato sulla fonte proprietaria prima del conteggio se la proiezione non è ancora aggiornata.

In Chromium su studio sintetico verificato il confronto con l'API elenco per cliente, stato e tribunale. Nella suite SQLite verificati conteggio e paginazione per cliente condiviso, con esclusione di due proiezioni che riportavano un collegamento precedente. PostgreSQL non era configurato per queste prove. L'archivio dei fascicoli richiede un percorso di consultazione dedicato.

### 01/12/2026 — archivio fascicoli tramite Lex

«Mostrami i fascicoli archiviati» consulta le righe dell'Archivio IUSENTRA, con filtri per cliente, ufficio, RG o testo e visibilità applicata prima della paginazione. La risposta mostra esito, motivo e data quando registrati e collega lo ZIP disponibile attraverso il download nativo.

In Chromium su studio sintetico verificati un fascicolo archiviato, l'esito confrontato con l'API nativa, l'esclusione della pratica aperta e la risposta ZIP dal collegamento prodotto da Lex. Passati 44 test mirati. La consultazione dell'archivio usa la proiezione nativa e pagina dopo la lettura delle righe, a differenza dell'elenco operativo paginato nel database.

### 01/12/2026 — documento nominato nel fascicolo tramite Lex

«Leggi il documento “Atto.pdf” del fascicolo “Pratica Rossi” pagina 2» risolve il fascicolo visibile prima della ricerca nel suo inventario. La trascrizione passa dal lettore nativo e può essere consultata per pagina e parte. «Visualizza il documento» porta all'originale nella vista del fascicolo. Se il fascicolo o il documento non sono univoci, Lex chiede un riferimento più preciso.

Collaudo Chromium su studio sintetico con file omonimi in due fascicoli. Verificati collegamenti distinti, testo della seconda pagina e corrispondenza dei byte del PDF originale. Passati 44 test mirati, inclusa l'esclusione del fascicolo del cliente non visibile.

### 01/12/2026 — sintesi per estratti di un documento tramite Lex

«Fammi una sintesi del documento “Atto.pdf” del fascicolo “Pratica Rossi”» legge il file autorizzato con il lettore nativo e riporta estratti con il numero di pagina. Ogni richiesta può elaborare fino a otto pagine. La risposta indica l'intervallo effettivo, l'eventuale OCR, le pagine senza testo e il collegamento al documento originale.

Collaudo Chromium con PDF sintetico di due pagine. Verificati i riferimenti a entrambe le pagine, il collegamento al fascicolo corretto in presenza di un file omonimo e l'esclusione della prima pagina quando l'intervallo richiesto comprende solo la seconda. Test mirato aggiuntivo su limite, OCR e pagina senza testo.

### 01/12/2026 — collaboratori della cartella e del fascicolo tramite Lex

Lex legge le condivisioni registrate dai servizi nativi. Per la cartella cliente si applica la visibilità dell'anagrafica. Per il fascicolo servono la delega di gestore oppure il permesso di scrittura insieme alla visibilità sul cliente. La risposta riporta collaboratore, ruolo, autore della condivisione e scadenza, con il collegamento al pannello nativo.

In Chromium su studio sintetico verificato lo stesso collaboratore con accesso Lettura alla cartella cliente e Scrittura al singolo fascicolo, confrontando i due risultati con le rispettive API. Passati 48 test delle suite Lex e repository. Il percorso Lex è in sola lettura.

### Lex — modifica guidata di un recapito cliente (2026-12-01)

- Lex risolve l’anagrafica accessibile e verifica il permesso di scrittura prima di aprire il modulo nativo. Il modulo applica il valore proposto al solo campo richiesto. Il salvataggio richiede la conferma nel modulo.
- Verifica Playwright con dati sintetici: la richiesta ha aggiornato la PEC dal modulo nativo. La rilettura della scheda ha confermato il valore salvato e la conservazione dell’email già registrata.
- Typecheck e build Vite superati. Il controllo degli asset ha riscontrato 900 sorgenti e 328 asset coerenti con il bundle.

### Lex — modifica guidata di un recapito soggetto (2026-12-01)

- La richiesta per nome o identificativo apre la scheda soggetto con il solo recapito richiesto precompilato. Lex verifica i permessi anagrafici e, per i soggetti collegati, l’accesso in scrittura alla cartella cliente.
- Verifica Playwright con dati sintetici per cliente e soggetto: il salvataggio dal modulo nativo ha aggiornato la PEC e conservato l’email registrata. Test Python della suite cartella cliente 42 passati, compresi i controlli del permesso sul soggetto collegato. Typecheck, build e controllo del bundle superati.

### Lex — modifica guidata di un recapito della parte per ruolo (2026-12-01)

- Lex risolve un solo fascicolo visibile, poi cerca il ruolo fra i soggetti collegati. La scheda mostra ruolo e fascicolo e precompila il recapito nella scheda nativa del soggetto. Il salvataggio aggiorna il recapito nell’anagrafica del soggetto.
- Playwright con dati sintetici: il fascicolo conteneva una controparte e un testimone. Lex ha aperto la scheda della controparte e il salvataggio ha aggiornato la PEC conservando l’email. Dopo l’aggiunta di una seconda controparte, la richiesta ha chiesto il nominativo e la risposta non ha proposto un link di modifica.
- Suite anagrafica: 43 test passati, compresi permesso sui fascicoli, riferimento esplicito, contesto del fascicolo corrente e ruolo ambiguo.

- Risoluzione dell’ambiguità: la richiesta ora può aggiungere, dopo il ruolo, il nominativo completo o l’identificativo tra virgolette o parentesi. Lex verifica comunque il collegamento al ruolo nello stesso fascicolo. La prova Playwright ha selezionato la seconda di due controparti per nome e la rilettura di entrambe le schede ha confermato i due valori PEC distinti. La suite anagrafica ha verificato anche che il nominativo di un testimone non risolva una richiesta per la controparte.

### Lex — archiviazione e riattivazione cliente (2026-12-01)

- Lex risolve una sola anagrafica visibile, verifica il permesso di scrittura e apre Modifica cliente con il nuovo stato nel selettore nativo. Il salvataggio del modulo applica il cambiamento. Una richiesta per uno stato già corrente restituisce una conferma senza aprire il modulo.
- In Playwright con dati sintetici, le due richieste hanno lasciato lo stato persistito invariato fino al salvataggio. La rilettura ha confermato prima ARCHIVIATO e poi ATTIVO, con la PEC conservata. Verificata anche la modifica PEC sul modulo aggiornato.
- Suite anagrafica 44 test passati. Typecheck, build e verifica di coerenza del bundle passati.

### Lex — archiviazione con ZIP e ripristino fascicolo (2026-12-01)

- Lex richiede accesso al fascicolo e permesso di archiviazione. La risoluzione del riferimento RG riusa il confronto per anno e ufficio giudiziario già impiegato nella generazione degli atti. Il link apre la sezione Gestione del fascicolo. L'azione avviene mediante il pulsante nativo e relativa conferma.
- Playwright con due fascicoli sintetici dello stesso cliente e con uguale RG e anno, presso Roma e Milano: la richiesta senza ufficio ha chiesto un riferimento più preciso. La richiesta specifica per Milano ha consentito l'archiviazione con disponibilità dello ZIP e il successivo ripristino. Il fascicolo di Roma è rimasto fuori dall'archivio in entrambe le letture.
- Suite anagrafica e flussi atti passate, incluso il controllo che un ufficio errato impedisca di proporre l'azione.

### Lex — sospensione e ripresa fascicolo (2026-12-01)

- Lex risolve un solo fascicolo visibile e verifica il permesso di scrittura. Propone Sospeso da Aperto o In corso e propone In corso da Sospeso. Il modulo Gestione precompila il valore solo se identificativo e stato attuale coincidono con la proposta. Il salvataggio avviene dal comando Aggiorna stato.
- Playwright con dati sintetici e stesso RG presso Roma e Milano: la rilettura ha confermato il passaggio a Sospeso e poi a In corso solo a Milano, dopo il salvataggio nativo. Il fascicolo di Roma ha conservato il proprio stato.
- Suite anagrafica 46 test passati. Typecheck, build e verifica di coerenza del bundle passati.

### Lex — definizione del fascicolo con esito (2026-12-01)

- Lex risolve fascicolo e ufficio e verifica il permesso di scrittura. Il modulo Gestione apre i campi esito, motivo e note proposti se identificativo e stato coincidono. Il pulsante Definisci registra lo stato e prepara lo ZIP con il flusso nativo.
- Playwright con fascicoli sintetici dello stesso RG presso Roma e Milano: la definizione e lo ZIP sono stati verificati a Milano, con lo stato di Roma conservato. L’archiviazione successiva ha permesso di rileggere esito, motivo e note dalla voce dell’archivio.
- Suite anagrafica 47 test passati. Typecheck, build e verifica di coerenza del bundle passati.

### Lex — lettura esito e inventario ZIP fascicolo (2026-12-01)

- Lex risolve fascicolo e ufficio giudiziario, legge esito finale, motivo e note registrati e verifica la disponibilità dello ZIP tramite il lettore nativo. Per una richiesta di inventario mostra fino a 40 voci, il totale e il link di scaricamento completo.
- Playwright con dati sintetici: Lex ha mostrato i dati e l'inventario relativi a Milano, il link ha restituito lo ZIP e la richiesta con lo stesso RG a Roma ha segnalato l'assenza di dati di definizione.
- Suite anagrafica 48 test passati, compresi permesso di lettura e assenza di collegamento quando lo ZIP è indisponibile.

### Lex — scaricamento di un singolo file dallo ZIP (2026-12-01)

- Lex risolve fascicolo e ufficio e confronta il nome richiesto con l’inventario dello ZIP. Per nomi omonimi mostra i riferimenti interni da precisare. Per una corrispondenza univoca fornisce il link al download nativo.
- Playwright con dati sintetici: il download ha restituito il file dei metadati con l’identificativo del fascicolo di Milano. Un nome inesistente non ha generato un secondo link. Suite anagrafica 49 test passati, compresa la risoluzione di due file omonimi tramite il percorso interno.

### Lex — lettura diretta delle note operative del fascicolo (2026-12-01)

- La richiesta di note o annotazioni operative mostra il campo Note del profilo fascicolo e il collegamento al profilo. La ricerca usa visibilità del fascicolo e disambiguazione per ufficio, e segnala l'assenza del campo compilato.
- Playwright con dati sintetici e uguale RG a Roma e Milano: la richiesta senza ufficio ha chiesto una precisazione, Milano ha restituito la nota registrata e Roma ha segnalato di non avere note operative. Suite anagrafica 50 test passati.

### Lex — modifica guidata delle note operative del fascicolo (2026-12-01)

- Lex risolve fascicolo e ufficio giudiziario, verifica i permessi e apre il modulo nativo di modifica con la nota proposta. Il modulo applica il testo iniziale solo se ID e revisione corrispondono. Il salvataggio richiede il comando nativo Salva modifiche.
- Playwright con dati sintetici e uguale RG a Roma e Milano: la nota è cambiata solo a Milano dopo il salvataggio. La riapertura dello stesso collegamento, ormai riferito a una revisione precedente, ha mostrato l'avviso del modulo. Suite anagrafica 51 test passati. Typecheck, build e coerenza del bundle passati.

### Lex — aggiunta alle note operative del fascicolo (2026-12-01)

- Il comando di aggiunta precompila il modulo nativo con la nota già registrata e il nuovo testo su una riga successiva. Il modulo di modifica riceve il testo originale dal server, così le date esistenti non vengono riformattate quando si salva. Identificativo e revisione devono corrispondere alla proposta.
- Playwright con dati sintetici: il fascicolo di Milano ha conservato il testo e la data ISO esistenti nel modulo di modifica e ha acquisito la nuova riga dopo il salvataggio. Roma ha conservato la nota vuota. La riapertura del collegamento precedente ha mostrato l'avviso sulla revisione. Suite anagrafica 51 test passati. Typecheck, build e coerenza del bundle passati.

### Lex — collegamento di un soggetto esistente a un fascicolo per ruolo (2026-12-01)

- Lex risolve fascicolo e ufficio giudiziario, soggetto visibile e ruolo registrabile. Soggetti e parti mostra la proposta e il comando di conferma. La rotta nativa verifica scrittura sui fascicoli e visibilità dei clienti collegati.
- Playwright con dati sintetici e uguale RG a Roma e Milano: la richiesta senza ufficio ha chiesto di precisarlo, poi il salvataggio ha collegato il soggetto come Testimone a Milano. La rilettura per ID ha confermato il collegamento e la ripetizione della richiesta ha segnalato il ruolo già presente.
- Suite anagrafica 51 test e due test della rotta React passati. Typecheck, build e coerenza del bundle passati.

### Lex — scollegamento di un ruolo del soggetto dal fascicolo (2026-12-01)

- Lex risolve fascicolo, soggetto e ruolo, inoltra alla conferma il solo identificativo del collegamento e la sua revisione. La rotta nativa verifica scrittura sul fascicolo, visibilità dei clienti e revisione del collegamento.
- Playwright con dati sintetici: il ruolo Testimone è stato rimosso dopo la conferma, il ruolo Altro è rimasto sul medesimo fascicolo e la scheda soggetto è rimasta disponibile. La ripetizione della richiesta ha segnalato l'assenza del ruolo rimosso. Suite anagrafica 52 test passati. Typecheck, build e coerenza del bundle passati.

### Lex — fascicoli e ruoli di un soggetto (2026-12-01)

- La ricerca inversa risolve un'anagrafica visibile, verifica il permesso di lettura sui fascicoli e mostra tutti i ruoli registrati per ciascun fascicolo visibile, anche archiviato. Ogni voce indica numero interno, RG, ufficio e stato.
- Playwright con dati sintetici: Lex ha mostrato entrambi i fascicoli con lo stesso RG a Roma e Milano, distinguendo gli uffici e i ruoli; a Milano sono comparsi entrambi i ruoli dello stesso soggetto. La suite anagrafica (53 test) ha verificato anche che i ruoli del fascicolo non visibile non venissero letti.

### Lex — parti di un fascicolo filtrate per ruolo (2026-12-01)

- Lex riconosce i ruoli registrati e varianti come testimoni, CTU e difensore della controparte. La risposta mostra i soggetti visibili con quel ruolo e le eventuali note collegate. La controparte già registrata nel profilo fascicolo è disponibile anche per fascicoli privi di relativo soggetto strutturato.
- Playwright con dati sintetici e uguale RG a Roma e Milano: la ricerca testimoni ha mostrato il testimone di Milano escludendo la controparte di Milano, e ha segnalato l'assenza di testimoni a Roma. Suite anagrafica 54 test passati, compresi visibilità del soggetto e controparte del profilo.

### Lex — incarichi registrati nel profilo fascicolo (2026-12-01)

- La ricerca per ruolo considera anche i campi del profilo fascicolo per giudice, cancelliere, CTU, CTP, istruttore/PM/GIP e controparte. In caso di valori diversi, Lex distingue le fonti e riporta sia il dato di profilo sia il soggetto collegato. Nominativi coincidenti compaiono una volta.
- Playwright con dati sintetici e uguale RG a Roma e Milano: a Milano Lex ha mostrato giudice, cancelliere ed entrambe le indicazioni CTU con le relative fonti; a Roma ha segnalato l'assenza del CTU. Suite anagrafica 55 test passati.

### Lex — lettura registro CTU e perizie (2026-12-01)

- Lex risolve fascicolo e ufficio giudiziario e legge gli incarichi dal registro nativo. Mostra stato, ruolo dello studio, albo, PEC, quesiti, date registrate, consulenti di parte e avvisi sui termini, con accesso alla sezione CTU e perizie.
- Playwright con dati sintetici: dopo la registrazione nativa dell'incarico e del CTP, Lex ha mostrato a Milano entrambe le persone, il quesito e i termini. Per il fascicolo omonimo a Roma ha segnalato l'assenza di incarichi. Suite anagrafica e integrità API CTU: 71 test passati.

### Lex — preparazione di un nuovo incarico CTU (2026-12-01)

- Lex risolve fascicolo e ufficio e verifica la scrittura. Il modulo CTU precompila nominativo e date esplicitamente indicate di nomina, bozza, osservazioni e deposito. Il pulsante Registra incarico usa il protocollo nativo.
- Playwright con dati sintetici e uguale RG a Roma e Milano: il registro era vuoto prima della conferma. La rilettura ha confermato il nominativo e le quattro date nel fascicolo di Milano. Il fascicolo di Roma è rimasto privo di incarichi.
- Suite anagrafica e integrità API CTU: 72 test passati. Typecheck, build e coerenza del bundle passati.

### Lex — proposta delle scadenze CTU in bozza (2026-12-01)

- Lex risolve fascicolo e singolo incarico, usa la stessa funzione del gestionale per anticipare le date proponibili e punta alla scheda dell'incarico. Il pulsante Proponi scadenze genera le bozze tramite il protocollo nativo.
- Playwright con dati sintetici: a Milano, con due incarichi, la richiesta generica ha chiesto il nominativo. Il comando sul primo incarico ha generato due bozze dopo la conferma, verificate tramite la lettura delle scadenze. Nel fascicolo omonimo a Roma non sono comparse scadenze CTU.
- Suite anagrafica e integrità API CTU: 73 test passati. Typecheck, build e coerenza del bundle passati.

### Lex — aggiunta di un consulente di parte all'incarico CTU (2026-12-01)

- Lex risolve fascicolo e singolo incarico, controlla il permesso di scrittura ed eventuale presenza del consulente per la stessa parte. La scheda dell'incarico si apre con nome, parte ed email precompilati. Il pulsante Registra consulente usa la rotta e il protocollo nativi CTU.
- Playwright con dati sintetici e due incarichi: la rilettura ha confermato nome, parte ed email solo nell'incarico selezionato. Ripetendo la richiesta, Lex ha indicato che il consulente era già registrato.
- Suite anagrafica e integrità API CTU: 74 test passati. Typecheck, build e coerenza del bundle passati.

### Lex — consultazione del registro operazioni peritali (2026-12-01)

- Lex legge le operazioni native CTU e consente di filtrare per nominativo o ID dell’incarico. Mostra data, ora, tipo, descrizione, luogo, durata ed eventuale presenza del giudice. Il link apre la gestione dello stesso incarico.
- Playwright con dati sintetici e due incarichi: la richiesta ha restituito solo il sopralluogo dell'incarico scelto e il relativo link ha aperto il registro con la stessa operazione. Suite anagrafica e integrità API CTU: 75 test passati. Typecheck, build e coerenza del bundle passati.

### Lex — preparazione e registrazione di un'operazione peritale (2026-12-01)

- Lex risolve fascicolo e singolo incarico CTU, verifica scrittura e validità dei dati e precompila attività, data, ora, durata, luogo, descrizione ed eventuale presenza del giudice. Il pulsante Registra operazione usa il comando nativo.
- Playwright con dati sintetici e due incarichi: il sopralluogo con durata di 95 minuti, luogo e presenza del giudice è stato riletto nell'incarico scelto dopo la conferma. L'altro incarico ha conservato il proprio registro.
- Suite anagrafica e integrità API CTU: 76 test passati. Typecheck, build e coerenza del bundle passati.

### Lex — consultazione della liquidazione CTU (2026-12-01)

- Lex risolve fascicolo e incarico e legge stato, deposito della relazione, comunicazione del decreto e importo registrato. Il collegamento apre la gestione dello stesso incarico in Stato e liquidazione. Gli importi assenti sono indicati come non registrati.
- Playwright con dati sintetici e due incarichi: Lex ha mostrato importo e data del decreto del solo incarico indicato. L'importo letto nella scheda nativa coincide con quello mostrato in chat. Suite anagrafica e integrità API CTU: 77 test passati.

### Lex — registrazione dell’importo liquidato CTU (2026-12-01)

- Lex risolve fascicolo e singolo incarico, controlla il permesso di scrittura e precompila l’importo liquidato e, quando indicata, la data di comunicazione del decreto. Il salvataggio passa dal comando nativo nella sezione Stato e liquidazione.
- Playwright con dati sintetici e due incarichi: l’importo precedente è rimasto registrato fino al salvataggio. La rilettura ha confermato nuovo importo e nuova data del decreto, con conservazione dello stato e della data di deposito della relazione. L’altro incarico è rimasto senza importo.
- Suite anagrafica e integrità API CTU: 78 test passati. Typecheck, build e coerenza del bundle passati.

### Lex — preparazione della bozza di istanza di liquidazione CTU (2026-12-01)

- Lex risolve fascicolo e incarico, controlla il permesso di scrittura e il ruolo Ausiliario, indica il criterio di compenso già salvato e apre la sezione Compenso sull’incarico scelto. Il comando nativo Bozza istanza di liquidazione registra il documento nel fascicolo e offre il link all’editor.
- Playwright con dati sintetici: il percorso ha escluso l'incarico con ruolo Parte. Nell'incarico Ausiliario il modulo ha ripreso il criterio Vacazioni; dopo conferma è comparso il documento nell'inventario del fascicolo e l'editor della bozza era raggiungibile.
- Suite anagrafica e integrità API CTU: 79 test passati. Typecheck, build e coerenza del bundle passati.

### Lex — consultazione delle mediazioni collegate al fascicolo (2026-12-01)

- Lex risolve fascicolo e ufficio e legge il registro SQL nativo. Mostra stato, organismo, protocollo, oggetto, mediatore, esito e incontri registrati. La ricerca accetta titolo, protocollo o ID del procedimento; il link apre la scheda corrispondente in Mediazione.
- Playwright con dati sintetici e uguale RG presso Roma e Milano: la ricerca per protocollo ha aperto il procedimento giusto fra due registrati a Milano, con data e dettagli dell'incontro. A Roma ha segnalato l'assenza di procedimenti.
- Suite anagrafica e procedimenti di mediazione: 74 test passati. Typecheck, build e coerenza del bundle passati.

### Lex — preparazione e salvataggio di una nuova mediazione (2026-12-01)

- Lex risolve fascicolo e ufficio e verifica la scrittura. Il modulo Nuova mediazione riprende la proposta nativa per le parti e i dati del fascicolo e precompila titolo e oggetto indicati. Il salvataggio registra una bozza e la risposta identifica il procedimento appena creato.
- Playwright con dati sintetici e uguale RG a Roma e Milano: la rilettura ha confermato il nuovo procedimento in bozza con il titolo e l’oggetto proposti solo a Milano, dopo il comando Salva procedimento.
- Suite Python anagrafica e mediazione: 75 test passati. Sette test JavaScript della mediazione passati. Typecheck, build e coerenza del bundle passati.

### Lex — aggiunta guidata di un incontro di mediazione (2026-12-01)

- Lex risolve fascicolo e singolo procedimento, verifica la scrittura e lega data, ora, luogo, presenze e note proposte alla versione letta. Il modulo aggiunge la nuova riga conservando quelle esistenti. Il salvataggio resta nel flusso nativo e un incontro identico già registrato viene segnalato.
- Playwright con dati sintetici e due procedimenti nello stesso fascicolo: la rilettura ha confermato il secondo incontro nel solo procedimento selezionato e la conservazione del primo. La ripetizione della richiesta ha segnalato l’incontro già registrato.
- Suite Python anagrafica e mediazione: 76 test passati. Sette test JavaScript della mediazione passati. Typecheck, build e coerenza del bundle passati.

### Lex — preparazione e recupero della bozza PDF di mediazione (2026-12-01)

- Lex risolve fascicolo e singolo procedimento, verifica la scrittura per la generazione e apre la scheda corrispondente. Il comando nativo Prepara bozza dai dati della mediazione genera e collega il PDF. Il modulo ne consente l’apertura e Lex offre lo scaricamento della bozza registrata.
- Playwright con dati sintetici e due procedimenti nello stesso fascicolo: la bozza è stata creata solo sul procedimento selezionato. Lex ha restituito il link del documento collegato e la risposta di download conteneva il PDF.
- Suite Python anagrafica e mediazione: 77 test passati. Typecheck, build e coerenza del bundle passati.

### Lex — documenti collegati al procedimento di mediazione (2026-12-01)

- Lex risolve fascicolo e singolo procedimento, mostra i documenti effettivamente collegati e offre apertura e scaricamento. Le richieste per verbale, ricevuta, allegati, accordo, ordinanza o delega filtrano i collegamenti. Un documento associato in più ruoli appare una volta con tutte le etichette pertinenti.
- Playwright con dati sintetici e due procedimenti nello stesso fascicolo: sono stati verificati l’inventario senza duplicati, la ricevuta del solo procedimento richiesto e l’assenza di verbali. I test Python hanno verificato anche il verbale di un singolo incontro e l’esclusione di un ID privo di documento nel fascicolo.
- Suite Python anagrafica e mediazione: 78 test passati.

### Lex — collegamento di un documento alla mediazione (2026-12-01)

- Lex risolve fascicolo, singolo procedimento, documento e ruolo. Il modulo applica la proposta se versione, permesso e appartenenza del documento restano validi. Il comando evita duplicati e preserva i ruoli singoli già occupati.
- Playwright con dati sintetici e due procedimenti nello stesso fascicolo: un PDF esistente è stato collegato come allegato al solo procedimento indicato dopo il salvataggio. La ripetizione ha segnalato il collegamento già presente.
- Suite Python anagrafica e mediazione: 79 test passati. Typecheck, build e coerenza del bundle passati.

### Lex — scollegamento di un documento dalla mediazione (2026-12-01)

- Lex risolve fascicolo, procedimento, documento e ruolo. Verifica che il collegamento esista e apre il modulo con la rimozione proposta per la stessa versione. Il salvataggio agisce sul collegamento e conserva il file nell’archivio documentale.
- Playwright con dati sintetici e un PDF associato sia come allegato sia come ricevuta: la conferma ha rimosso solo l’allegato. La ricevuta è rimasta collegata e il PDF era ancora scaricabile. La ripetizione ha segnalato l’assenza del ruolo rimosso.
- Suite Python anagrafica e mediazione: 79 test passati. Typecheck, build e coerenza del bundle passati.

### Lex — consultazione dello storico delle modifiche alla mediazione (2026-12-01)

- Lex risolve fascicolo e singolo procedimento e legge data, versione, azione e identificativo utente dal registro nativo. Il filtro del procedimento si applica prima del limite di 100 eventi. Il link apre lo storico del medesimo procedimento.
- Playwright con dati sintetici e due procedimenti nello stesso fascicolo: Lex e la sezione nativa hanno mostrato solo le due versioni del procedimento richiesto. Un test Python ha verificato che oltre 100 eventi di un altro procedimento non nascondano quelli selezionati.
- Suite Python anagrafica e mediazione: 80 test passati. Typecheck, build e coerenza del bundle passati.

### Lex — parti e difensori del procedimento di mediazione (2026-12-01)

- Lex risolve fascicolo e singolo procedimento e legge le parti registrate, con ruolo, difensore, delegato e recapiti presenti. È possibile filtrare per istanti, invitati, aderenti o difensori. La ricerca difensori mostra il legame con la parte rappresentata.
- Playwright con dati sintetici: Lex ha mostrato le parti e i relativi difensori del procedimento richiesto. Con il filtro istanti ha mostrato soltanto la parte istante. La suite Python ha verificato anche il filtro invitati e difensori.
- Suite Python anagrafica e mediazione: 81 test passati.

### Lex — aggiunta di una parte alla mediazione da anagrafica (2026-12-01)

- Lex risolve fascicolo e singolo procedimento, verifica la scrittura e può riprendere da un cliente o soggetto visibile nominativo, identificativo fiscale, indirizzo, PEC ed email. Il ruolo e l’eventuale difensore esplicito sono precompilati accanto alle parti già registrate. Il modulo verifica la versione e applica il collegamento al salvataggio.
- Playwright con dati sintetici e due procedimenti nello stesso fascicolo: un soggetto censito è stato registrato come aderente, con recapiti e difensore indicato, solo nel procedimento selezionato. Il test Python ha verificato anche la lettura del cliente e il filtro di visibilità.
- Suite Python anagrafica e mediazione: 82 test passati. Typecheck, build e coerenza del bundle passati.

### Lex — rimozione guidata di una parte dalla mediazione (2026-12-01)

- Lex risolve fascicolo e singolo procedimento, identifica la parte per nominativo o codice fiscale ed eventualmente ruolo e precompila la rimozione della sola riga. Il modulo applica la proposta solo sulla versione corrispondente e salva dal flusso nativo. Il controllo conserva almeno una parte istante quando restano altre parti.
- Playwright con dati sintetici e stessa persona sia istante sia aderente: Lex ha chiesto il ruolo, poi la conferma ha rimosso solo la riga dell’aderente, conservando la riga dell’istante e la parte invitata.
- Suite Python anagrafica e mediazione: 83 test passati. Typecheck, build e coerenza del bundle passati.

### Lex — calendario e proroghe della mediazione (2026-12-01)

- Lex risolve fascicolo e singolo procedimento e legge il calendario tramite la stessa funzione del gestionale, sui dati salvati. Mostra decorrenza, scadenza, intervallo del primo incontro e proroghe documentate. La richiesta di sole proroghe restituisce gli accordi e gli eventuali documenti collegati, filtrati per fascicolo.
- Playwright con dati sintetici: scadenza e date del primo incontro coincidevano con la risposta nativa. La ricerca di sole proroghe ha mostrato le date dell’accordo e della nuova scadenza e il link del documento collegato.
- Suite Python anagrafica e mediazione: 84 test passati.

### Lex — registrazione guidata di una proroga di mediazione (2026-12-01)

- Lex risolve fascicolo e singolo procedimento, verifica la scrittura, seleziona il documento dell’accordo nel fascicolo e riusa i controlli nativi sulle date prima di proporre la riga. Il modulo verifica versione e documenti e applica la proroga al salvataggio.
- Playwright con dati sintetici e due procedimenti nello stesso fascicolo: la rilettura ha confermato il documento e la nuova scadenza del calendario nel solo procedimento scelto. Ripetendo la richiesta, Lex ha segnalato la proroga già registrata.
- Suite Python anagrafica e mediazione: 85 test passati. Typecheck, build e coerenza del bundle passati.

### Lex — registrazione guidata dell’esito di mediazione (2026-12-01)

- Lex risolve fascicolo e singolo procedimento, verifica la scrittura, seleziona il verbale e l'eventuale accordo indicati nel fascicolo e riusa i controlli nativi prima di precompilare l’esito. Il modulo applica la proposta alla versione corrispondente e salva con il flusso nativo.
- Playwright con dati sintetici e organismo simulato: il procedimento selezionato ha conservato lo stato Depositata fino al salvataggio, poi ha registrato mancato accordo, data, verbale e nota. L'altro procedimento è rimasto in bozza. La suite Python ha verificato anche la proposta con accordo e il rifiuto in caso di accordo mancante o di data anteriore al deposito.
- Suite Python anagrafica e mediazione: 86 test passati. Typecheck, build e coerenza del bundle passati.

### Lex — registrazione guidata di un deposito di mediazione già effettuato (2026-12-01)

- Lex risolve fascicolo e singolo procedimento, verifica la scrittura, seleziona istanza e ricevuta nel fascicolo e propone i dati del deposito dopo i controlli nativi. Il modulo applica data, documenti ed eventuali protocollo e mediatore al salvataggio, con verifica della versione. La registrazione è interna al gestionale.
- Playwright con dati sintetici e organismo simulato: il procedimento è rimasto in bozza fino al salvataggio. La rilettura ha confermato stato Depositata, data, istanza, ricevuta, protocollo e mediatore solo nel procedimento scelto.
- Suite Python anagrafica e mediazione: 87 test passati. Typecheck, build e coerenza del bundle passati.

### Lex — verifiche da completare per il procedimento di mediazione (2026-12-01)

- Lex risolve fascicolo e singolo procedimento e riusa la checklist del gestionale sui dati salvati. Può mostrare tutte le verifiche o soltanto quelle da completare.
- Playwright con dati sintetici: il conteggio e i messaggi delle verifiche mancanti coincidevano con la risposta nativa. La consultazione completa mostrava anche i controlli soddisfatti. La suite Python ha verificato il controllo dell’ordinanza quando previsto dal tipo di procedimento.
- Suite Python anagrafica e mediazione: 88 test passati. Corretto un test delle operazioni CTU che dipendeva dall’ordine di creazione di due incarichi registrati nello stesso secondo.

### 01/12/2026 — consultazione delle comunicazioni associate al fascicolo tramite Lex

- Lex risolve il fascicolo visibile per titolo, numero interno, ID o RG con ufficio. «Mostrami le PEC del fascicolo …» usa la stessa casella della pagina nativa e il collegamento al fascicolo registrato nell'audit PEC. «Mostrami i messaggi archiviati del fascicolo …» elenca gli EML tra i documenti correnti mediante la stessa funzione della pagina nativa. «Mostrami le comunicazioni del fascicolo …» riunisce le due fonti e consente di sfogliare i risultati.
- In Chromium sullo studio sintetico, chat e API nativa hanno mostrato la stessa PEC. Esclusi un ufficio errato e due PEC con lo stesso RG, una collegata altrove e una priva di collegamento. Il link all'originale PEC è stato controllato. Verifiche Python sulle rotte casella, presidio PEC, accesso ai fascicoli e selezione email.
- La consultazione diretta del contenuto dei messaggi archiviati dalla chat e il perimetro delle email ordinarie nella casella dedicata restano da verificare.

### 01/12/2026 — testo PEC ed email ordinaria dalla chat Lex

- «Leggi la PEC id …», «Leggi l’email ordinaria id …» e «Leggi /email/messaggio/…» richiamano il lettore nativo della casella indicata. Lex espone il testo disponibile e la relativa indicazione di completezza, i metadati essenziali, gli allegati disponibili e il link al messaggio. Il testo lungo è sfogliabile. La consultazione usa il permesso messaggi.leggi e il percorso tenant-aware.
- Prova Chromium con due messaggi sintetici. Il corpo in chat coincide con quello della API nativa, il link all’allegato PEC corrisponde alla rotta nativa, l’interrogazione della casella errata restituisce messaggio assente ed entrambi gli stati rimangono non letti. Rieseguito anche il collaudo delle PEC del fascicolo. Tre test dedicati verificano il riferimento esplicito, il permesso e il blocco del percorso globale in multi-studio.
- Restano da verificare la ricerca delle email ordinarie per oggetto o mittente, la lettura in chat degli EML provenienti dal solo archivio documentale o dall’audit PEC e lo storico delle comunicazioni inviate.

### 01/12/2026 — ricerca nella casella PEC o ordinaria per oggetto e mittente

- Lex accetta «Cerca PEC per oggetto …», «Cerca email ordinarie da …» e richieste equivalenti. Cerca nel campo indicato e in tutte le cartelle con il permesso messaggi.leggi. Mostra il totale, il mittente, la cartella, la data e i link nativi. Riusa la lettura delle caselle con paginazione e senza avviare sincronizzazioni. Per PEC cerca anche nell'audit dello studio senza il limite di 200 record della lista generale.
- In Chromium sullo studio sintetico verificati la ricerca per oggetto e mittente, il link alla casella ordinaria, l'esclusione del corpo dalla ricerca per oggetto, la separazione fra caselle, lo stato non letto invariato e una PEC presente soltanto nell'audit oltre 205 record più recenti. Superati i test mirati sulle rotte casella, selezione, filtri e autorizzazione della lettura Lex.
- Secondo collaudo Chromium con 205 PEC corrispondenti. Lex ha indicato 26 pagine e restituito 16 messaggi distinti nelle prime due pagine da otto.

### 01/12/2026 — storico delle comunicazioni in uscita tramite Lex

- Lex consulta lo storico operativo e i messaggi registrati dal Local Signer nello stesso studio, con deduplicazione per ID e precedenza del record operativo. La pagina Messaggi e i collegamenti di dettaglio usano lo stesso lettore. In chat è possibile consultare lo storico generale, filtrare per cliente o fascicolo con ufficio e leggere il testo e l'esito disponibile di uno specifico invio tramite il collegamento o l'ID.
- Collaudo Chromium su studio sintetico. La lista nativa ha letto tre messaggi, la chat ne ha mostrati due nel caso selezionato, uno SQL e uno del Local Signer. Verificati testi e collegamenti nativi, esclusione dell'invio estraneo, rifiuto dell'ufficio errato e filtro per cliente. Test dedicato alla visibilità del cliente dalla lista e tramite ID diretto, più le suite native dello storico, degli errori di invio e dell'accesso ai fascicoli.
- La lista nativa e il dettaglio condividono la verifica di visibilità di cliente e fascicolo con Lex, anche per gli invii recuperati dalla seconda fonte. Dopo questo allineamento sono stati rieseguiti il collaudo Chromium e 27 test Python mirati.

### 01/12/2026 — lettura Lex degli originali EML e MIME archiviati

- I risultati della ricerca email e delle comunicazioni del fascicolo offrono «Leggi in chat» oltre al collegamento originario. Lex legge gli EML correnti dei fascicoli con il lettore documentale e risolve i MIME dell'audit PEC dallo studio attivo. Si può indicare il collegamento o il nome esatto dell'EML, insieme al fascicolo con RG e ufficio giudiziario. La lettura mostra intestazioni, corpo, nomi degli allegati e link all'originale. I messaggi di archivio richiedono messaggi.leggi e per il fascicolo si applicano anche fascicoli.leggi e visibilità.
- Collaudo Chromium con un EML presente solo nel fascicolo e una PEC presente solo nell'audit. Verificati i comandi «Leggi in chat», il corpo e il nome di un allegato, l'apertura degli originali, la ricerca per nome esatto con controllo dell'ufficio e la conversione in testo leggibile del corpo HTML senza lo script. L'anteprima degli allegati contenuti nell'EML archivistico resta disponibile tramite l'originale.

### 01/12/2026 — condivisione e revoca di accessi tramite Lex

- Lex risolve un cliente o fascicolo visibile e un solo collaboratore, usando username o nome completo. Per una condivisione apre il pannello nativo già compilato con utente, ruolo ed eventuale scadenza ISO. Per una revoca apre la conferma relativa all’accesso selezionato. Il pannello confronta il contesto, le opzioni correnti e, per la revoca, il momento di condivisione prima di applicare la proposta. La scrittura avviene mediante le rotte native dopo il comando di conferma dell’utente.
- Collaudo Chromium su studio sintetico. Verificate l'assenza di scritture all'apertura della proposta per cliente e fascicolo, una condivisione cliente con scadenza e ruolo Lettura, una condivisione fascicolo con ruolo Scrittura e le relative revoche. La revoca del fascicolo ha lasciato attivo l'accesso alla cartella cliente fino alla sua conferma separata. Il collaboratore sintetico era privo di indirizzo email.

### 01/12/2026 — consultazione di Cartelle condivise tramite Lex

- Lex legge il riepilogo, le cartelle gestite e ricevute, i fascicoli condivisi, gli accessi scaduti o in scadenza a sette giorni e i link temporanei attivi dalla stessa fonte della pagina nativa. La ricerca usa titoli, cliente, numero fascicolo, profili e descrizione e consente di sfogliare i risultati. Per i link temporanei mostra ruolo, scadenza e modalità d'uso dalle informazioni disponibili nel gestionale.
- Collaudo Chromium su studio sintetico con un gestore e un collaboratore senza permesso globale di lettura di clienti e fascicoli. Verificati conteggio nativo, accesso scaduto, filtro per nome del cliente sul fascicolo in scadenza, link monouso e accessi ricevuti. Il collaboratore non ha visto gli accessi altrui o i link gestiti. Superati dieci test mirati sulle condivisioni React e sul repository SQL.

### 01/12/2026 — completamento di scadenze registrate tramite Lex

- Lex trova la scadenza per titolo esatto o ID e può risolvere il fascicolo mediante RG e ufficio giudiziario. In caso di omonimia chiede un riferimento univoco. Mostra stato, data e fascicolo e apre il dettaglio nativo. Il completamento avviene mediante il pulsante «Completa». La rotta puntuale verifica il permesso di scrittura e la visibilità dell'eventuale fascicolo collegato.
- Nel collaudo Chromium su studio sintetico, due scadenze con lo stesso titolo e data erano registrate in fascicoli con uguale RG a Milano e Roma. Verificati il rifiuto della richiesta ambigua o con l'ufficio errato, l'assenza di aggiornamenti all'apertura del dettaglio, il completamento esplicito della sola scadenza di Milano e il riscontro successivo di stato completato.

### 01/12/2026 — modifica della data manuale di una scadenza tramite Lex

- Lex accetta «Sposta la scadenza … al …» con data italiana o ISO, risolve la scadenza visibile per titolo o ID e, quando indicato, il fascicolo mediante ufficio e RG. Il modulo nativo mostra data attuale e proposta. Con «Salva nuova data» registra solo la data, verifica la revisione del record e lascia i termini con calcolo associato al percorso per il ricalcolo.
- Chromium su dati sintetici ha verificato la selezione fra fascicoli con lo stesso RG, titolo e scadenza, l'ufficio errato, la data invariata prima della conferma, il salvataggio per il solo fascicolo selezionato, tutti gli altri valori restituiti dal modulo invariati e il rifiuto della proposta obsoleta. Test mirati su permessi, revisione e termini con calcolo associato. Typecheck e controllo dei bundle React completati.

### 01/12/2026 — consultazione e revisione delle proposte di scadenza tramite Lex

- Lex consulta la coda nativa, distinguendo proposte confermabili e termini decorsi da verificare. Può filtrare per fascicolo con RG e ufficio e mostrare data, provenienza, documento ed eventuale estratto. Identifica una singola proposta per titolo o ID e apre il pannello filtrato. Conferma, scarto e chiusura restano azioni del pannello con controlli di scrittura e visibilità. La coda nativa e Lex applicano il medesimo controllo di accesso per le proposte collegate a un fascicolo.
- Chromium su dati sintetici. Verificati conteggio nativo, estratto della fonte e omonimia fra Roma e Milano, conferma nativa della sola proposta di Milano, permanenza della proposta di Roma in coda e chiusura del termine decorso con motivazione. Typecheck e controllo dei bundle React completati.

### 01/12/2026 — spostamento di appuntamenti tramite Lex

- Lex accetta «Sposta l’appuntamento … al …» con orario facoltativo e ricerca per titolo esatto o ID. Se indicato, risolve il fascicolo mediante RG e ufficio e usa il collegamento esplicito dall’Agenda. Il modulo applica data e ora solo se corrisponde la revisione, mantenendo disponibilità, conflitti e salvataggio nel flusso nativo. Il salvataggio verifica i permessi e la visibilità dell'appuntamento e dell’eventuale fascicolo.
- Chromium su dati sintetici con appuntamenti omonimi a Roma e Milano. Verificati ambiguità e rifiuto dell’ufficio errato, apertura senza salvataggio, orario mantenuto in assenza di un nuovo orario, conferma nativa per il solo record di Milano, conservazione di cliente, fascicolo, durata, luogo e note, allineamento della scadenza collegata, rifiuto della proposta obsoleta. Superati 39 test Python mirati, typecheck e controllo bundle React.

### 01/12/2026 — aggiornamento dello stato degli appuntamenti tramite Lex

- Lex risolve un solo appuntamento visibile per titolo o ID, con eventuale controllo di RG e ufficio giudiziario. Il pannello nativo confronta lo stato registrato con quello proposto. Sono disponibili conferma, completamento, riprogrammazione dello stato, rinvio come stato e annullamento. Il comando usa la rotta di stato dell'Agenda e la revisione del record. La visibilità di cliente e fascicolo viene controllata prima dell'aggiornamento.
- Chromium su dati sintetici con appuntamenti omonimi a Roma e Milano. Verificati ambiguità, ufficio errato, conferma nativa della sola voce a Milano, rifiuto della revisione precedente, annullamento nativo con scollegamento della scadenza e conservazione della nota, stato dell'appuntamento di Roma invariato. Typecheck e verifica del bundle pubblicato completati.

### 01/12/2026 — gestione dello stato delle voci Timesheet tramite Lex

- Lex prepara validazione, annullamento o riapertura di una voce individuata per ID o descrizione esatta, con eventuale controllo di fascicolo, RG e ufficio giudiziario. Il pannello nativo carica la singola voce e preseleziona lo stato solo se corrisponde la revisione. Il salvataggio usa il comando «Aggiorna» e la rotta di stato con controllo di permessi, revisione e visibilità. Le voci già fatturate rimandano alla verifica della parcella.
- Chromium su dati sintetici con voci omonime a Milano e Roma. Verificati ambiguità, ufficio errato, validazione e annullamento mediante conferma del solo record di Milano, stabilità dei minuti, delle note e dei collegamenti, stato del record di Roma invariato e rifiuto della revisione obsoleta. Typecheck e controllo bundle React completati.

### 01/12/2026 — parcella da ore validate tramite Lex

- Lex risolve un cliente o fascicolo visibile e, se presente, il periodo. Usa le regole del Timesheet per la selezione delle ore validate fatturabili, mostra il numero di voci, il tempo e il valore delle attività, quindi apre il pannello filtrato. Il comando di generazione richiede il permesso di scrittura in fatturazione e voci visibili esplicitamente selezionate. Per le proposte Lex il pannello verifica la revisione della selezione e invia le revisioni delle voci confermate.
- Chromium su dati sintetici con fascicoli omonimi per RG. Verificati esclusione di ufficio errato e voce aperta, rifiuto della revisione obsoleta, generazione e apertura della parcella dal pannello nativo e aggiornamento della sola voce fatturata. La voce di Roma resta validata. Superati i test mirati, typecheck e controlli bundle React. Il collaudo non ha simulato scritture concorrenti sulla generazione contabile.

### 01/12/2026 — concorrenza sulle stesse voci nella parcella da Timesheet

- Nel backend SQL, la parcella e le modifiche dello stato Timesheet sono ora salvate nella stessa transazione del database proprietario. La scrittura di ciascuna voce usa lo snapshot del gestore Timesheet. Un conflitto annulla tutte le scritture, compresa la parcella. La selezione esplicita rifiuta le richieste da cui siano nel frattempo scomparse voci eleggibili. Il documento registra gli ID delle attività da cui è stato generato.
- Due test di regressione eseguiti sia con SQLite sia con PostgreSQL 16 isolato. Con due richieste simultanee per la stessa attività, una sola parcella è registrata. Con una voce modificata da un altro processo, la parcella non è registrata, nessuna delle voci selezionate risulta fatturata e la modifica concorrente si conserva. Rieseguito anche il collaudo Chromium della generazione dal pannello nativo e la suite Timesheet/Fatturazione. Rimane il percorso di compatibilità con archivi JSON, senza la garanzia transazionale SQL.

### 01/12/2026 — proposte da tracking passivo del Timesheet tramite Lex

- Lex elenca le attività rilevate e in bozza, mostra data, orario, incaricato, descrizione e minuti stimati, e cerca per ID o descrizione con eventuale controllo di RG e ufficio giudiziario. Il filtro del fascicolo precede la paginazione SQL. Il collegamento riapre la singola proposta nel pannello nativo, che conserva i comandi «Conferma» e «Scarta». Agenda, fascicolo e cliente devono essere visibili e le azioni mantengono il permesso di scrittura in fatturazione.
- Chromium su dati sintetici con due proposte omonime a Milano e Roma. Verificati ambiguità, ufficio errato, conferma nativa della voce di Milano con correzione a 27 minuti, conservazione del fascicolo, scarto nativo della proposta di Roma e assenza di una seconda voce. Typecheck e verifica del bundle pubblicato completati.

### 01/12/2026 — consultazione degli incassi di una parcella tramite Lex

- Lex accetta «Mostrami gli incassi della fattura …» o «Mostrami i pagamenti registrati della parcella …», con numero o ID e cliente facoltativo. Usa il lettore nativo di Prima nota in sola lettura e confronta la revisione con il documento visibile. Mostra netto, incassi, residuo, movimenti, metodo, data, note, storni ed eventuali riscontri da fare. Il collegamento apre direttamente la scheda Incassi.
- Chromium su dati sintetici con adozione SQL e preparazione di Prima nota tramite procedura nativa. Verificati due incassi e uno storno, netto incassato 150 euro e residuo 850 euro coerenti con l'API, cliente errato escluso, pagamento storico senza movimenti indicato da riscontrare e saldo invariato dopo la consultazione. Typecheck e controllo bundle React completati.

### 01/12/2026 — preparazione della registrazione di un incasso tramite Lex

- Lex accetta «Prepara un incasso di … euro per la fattura … il … tramite bonifico» con data effettiva, importo e metodo, e con il cliente facoltativo. Controlla visibilità, permesso di scrittura, residuo e revisione. Apre Incassi con una bozza associata al documento. Una bozza esistente viene conservata e una proposta superata non viene applicata. «Registra incasso» continua a usare il comando nativo e la revisione del riepilogo.
- Chromium su dati sintetici con Prima nota SQL. Verificati esclusione del cliente errato, rifiuto dell'importo oltre il residuo, importo e metodo precompilati, assenza di movimenti fino alla conferma, preservazione della bozza, nuova registrazione di 125,50 euro, residuo di 724,50 euro e proposta ormai superata respinta dopo il salvataggio. Typecheck, controllo bundle React e test sui comandi Incassi completati.

### 01/12/2026 — preparazione dello storno di un incasso tramite Lex

- Lex accetta «Prepara lo storno dell’incasso di … euro del … della fattura …» o «Storna l’incasso id … della fattura …». Risolve il documento visibile e il movimento originale, distingue gli incassi già stornati e i pagamenti confermati dal gestore. La scheda Incassi ricontrolla la revisione e lo stato del movimento, conserva eventuali bozze e richiede il motivo prima di confermare con il comando nativo. La consultazione Lex mostra anche l’ID movimento per distinguere voci della stessa data e importo.
- Chromium su dati sintetici con Prima nota SQL. Verificati esclusione del cliente errato, rilevazione di un precedente storno, selezione del movimento da 150 euro, assenza di scritture prima della conferma, motivo obbligatorio, conservazione dell’originale e aggiunta dello storno collegato, residuo da 850 a 1.000 euro e revisione superata respinta. Typecheck, controllo bundle React e test sui comandi Incassi completati.

### 2026-12-01 — Lex controlla l’ufficio giudiziario prima di mostrare la sentenza

- La lettura della prima pagina confronta l’ufficio giudiziario in intestazione con il fascicolo anche quando la domanda indica soltanto cliente e RG. Un conflitto blocca anteprima e sintesi. La risposta indica se l’intestazione conferma l’ufficio. In presenza di più sentenze archiviate Lex apre il fascicolo per la verifica dei documenti.
- Collaudo Playwright con dati sintetici: rifiuto dell’ufficio esplicitamente errato, PDF originale byte per byte e sintesi con riferimenti di pagina per Milano, rifiuto sia dell’anteprima sia della sintesi quando il PDF di Milano è caricato in un fascicolo di Roma con lo stesso RG e anno. Passati 12 test mirati. Collaudo eseguito sul checkout locale.

### 2026-12-01 — Lex consulta la Prima nota

- Lex legge il registro nativo con il permesso fatturazione.leggi. Mostra movimenti paginati, periodi, filtri per incasso o pagamento e riepilogo per categoria. I saldi riguardano il periodo e il conteggio dei movimenti segue il filtro. Il collegamento riapre Prima nota con gli stessi filtri.
- Collaudo Playwright con tre movimenti SQL sintetici, inclusi due incassi e uno storno. Verificati ID e saldo contro la risposta nativa, periodo senza movimenti, apertura filtrata e integrità del registro dopo le letture. Suite Prima nota Python passate con cinque casi saltati. Passati 43 test JS, typecheck e controllo del bundle pubblicato. Collaudo sul checkout locale.

### 2026-12-01 — Lex prepara il movimento manuale di Prima nota

- Con i permessi di lettura e scrittura in fatturazione, Lex compila la bozza nativa di un incasso o pagamento con data, importo e gli eventuali dati di categoria, metodo, controparte, causale e documento. Usa le opzioni del registro. Il modulo conserva il recupero dei comandi pendenti. Il salvataggio usa il comando nativo Registra.
- Collaudo Playwright con registro SQL sintetico. Una categoria riservata agli incassi è stata rifiutata per un pagamento. Verificati tutti i campi della bozza, registro invariato prima della conferma e un solo pagamento da 45,50 euro dopo la conferma. Passate le suite Python e JS della Prima nota, il typecheck e la verifica del bundle. Collaudo sul checkout locale.

### 2026-12-01 — Lex prepara lo storno del movimento di Prima nota

- Lex risolve l’ID del movimento nel registro dello studio, controlla il permesso di scrittura e apre lo storno nativo sulla riga corrispondente. Per i movimenti manuali compila il motivo se indicato. Gli incassi collegati aprono la sezione Incassi per la conferma con aggiornamento del saldo. Un movimento già stornato viene respinto.
- Collaudo Playwright con registro SQL sintetico. Verificati motivo precompilato, registro invariato prima della conferma, un solo movimento contrario con originale conservato, rifiuto della seconda richiesta e apertura del pannello Incassi con registro invariato. Passati 7 test Python mirati, 43 test JS, typecheck e controllo bundle. Collaudo sul checkout locale.

### 2026-12-01 — Lex esporta il CSV della Prima nota

- Con il permesso di lettura in fatturazione, Lex fornisce il collegamento al download nativo per tutto il registro o un intervallo. Il filtro incassi o pagamenti si applica al CSV sia da Lex sia dalla pagina Prima nota. L'esportazione conserva il formato, le protezioni delle celle e l'audit nativo.
- Collaudo Playwright con tre movimenti SQL sintetici. Verificati l'intervallo invertito respinto, il download con nome e codifica originali, le sole due righe di incasso per il filtro, e l'allineamento del collegamento al cambio di tipo nel registro. Passati il test Python CSV, 43 test JS, typecheck e verifica del bundle. Collaudo sul checkout locale.

### 2026-12-01 — Lex consulta il riepilogo annuale e il registro delle fatture emesse

- Lex e la pagina Prima nota usano lo stesso servizio annuale e la configurazione fiscale dello studio. Lex legge i totali per cassa, le stime del programma e il registro IVA quando presente. Apre il riepilogo con anno e opzione dei primi cinque anni già impostati e fornisce il collegamento al CSV nativo del registro fatture emesse.
- Collaudo Playwright con dati SQL sintetici per ordinario e forfettario. Confrontati compensi per cassa e stime con l’endpoint nativo, verificati il 5% selezionato nel secondo scenario, apertura con gli stessi parametri e download CSV nel primo. Passati 8 test Python, 43 test JS, typecheck e verifica del bundle. Collaudo sul checkout locale.

### 2026-12-01 — Lex prepara la riconciliazione delle parcelle pagate

- Lex mostra numero, importo totale, data e importo delle singole parcelle pagate da importare, con paginazione. La conferma usa la rotta nativa di Prima nota e ripete la validazione sulla base dei dati mostrati. Una modifica del lotto invalida l’anteprima. La lettura richiede fatturazione.leggi e la conferma fatturazione.scrivi.
- Collaudo Playwright con SQL sintetico. Il registro è rimasto invariato durante anteprima e apertura. La conferma ha importato una sola parcella storica, ha lasciato intatti i movimenti esistenti e la stessa anteprima è stata rifiutata alla seconda conferma. Passati 28 test Python mirati, typecheck e controllo bundle. Collaudo sul checkout locale.

### 2026-12-01 — Lex consulta le proposte di riconciliazione bancaria

- Lex apre il pannello nativo per caricare il CSV. Nella stessa scheda può leggere le proposte dell’estratto attivo, cercare per ID riga e aprire l’operazione sulla riga. I dati della consultazione restano nella memoria della scheda e Lex li presenta senza richiesta al suo endpoint di chat. Abbinamento e creazione usano le conferme e i controlli nativi.
- Collaudo Playwright con registro SQL e CSV sintetici. Verificati un abbinamento e un pagamento da registrare, registro invariato prima delle conferme, navigazione alla riga nella stessa scheda, assenza della descrizione bancaria nella memoria persistente del browser e nuove scritture attraverso i comandi nativi. Passati 27 test bancari, 2 verifiche cache, suite renderer JS, typecheck e controllo bundle. Collaudo locale.

### 2026-12-01 — Lex consulta le fatture emesse e le liquidazioni IVA

- Lex mostra dal registro nativo le liquidazioni mensili e trimestrali, le fatture trasmesse, gli importi per riga e il collegamento al documento visibile. CSV e schermata Prima nota conservano anno e periodicità. Le proforma restano escluse e l’IVA in scissione dei pagamenti non concorre al debito.
- Collaudo Playwright con due fatture trasmesse sintetiche, una con scissione dei pagamenti. Verificati dettaglio fattura e link nativo, CSV, importo mensile, apertura di Prima nota con periodicità impostata e ricalcolo trimestrale con gli interessi riportati dalla fonte. Passati 8 test Python, 43 test JS, typecheck e controllo bundle. Collaudo locale.

### 2026-12-01 — Lex consulta l’archivio Parcelle e Fatture

- La ricerca Lex filtra per cliente visibile, fascicolo risolto anche per RG e ufficio giudiziario, anno, stato e tipo documento. Presenta l’elenco paginato nello stesso formato di riepilogo dell’archivio e apre sia le singole schede sia la pagina filtrata. L’archivio segnala i filtri ricevuti e mantiene i totali di studio.
- Collaudo Playwright con dati SQL sintetici. Verificati fattura pagata per nome e anno, assenza di risultati per l’altro cliente, selezione di una proforma in bozza ed equivalenza con l’endpoint nativo aperto dalla risposta. Passata l’intera suite del bridge fatturazione, il typecheck e la verifica bundle. Il filtro del fascicolo è collegato alla risoluzione Lex esistente. Collaudo locale.

### 2026-12-01 — Lex prepara il modulo di fattura, parcella o proforma

- Lex risolve una sola anagrafica cliente visibile e, quando richiesto, il fascicolo tramite ID, titolo o RG e ufficio giudiziario. Il modulo nativo precompila l’anagrafica del destinatario e riceve fino a cinque voci con importi unitari, quantità e tipo. Le voci passano nel frammento di navigazione e non nella richiesta di apertura al server. Il salvataggio usa la conferma nativa.
- Collaudo Playwright con dati SQL sintetici. Verificati importo zero respinto, ufficio giudiziario discordante respinto, codice fiscale dall’anagrafica, due voci esatte nel modulo e nella richiesta di salvataggio e una sola proforma in stato BOZZA dopo la conferma. Passati 9 test del bridge fatturazione, typecheck e verifica del bundle. Collaudo locale.

### 2026-12-01 — Lex prepara il cambio di stato di una fattura o proforma

- Lex risolve il documento visibile per numero o ID e verifica il cliente indicato. L’archivio mostra stato corrente e stato proposto e confronta la revisione prima di consentire la conferma. La rotta nativa verifica la revisione ricevuta. Il comando «pagata» apre la scheda Incassi e lascia che lo stato segua il saldo registrato. L’emissione della proforma conserva la conferma specifica del modulo.
- Collaudo Playwright con SQL sintetico. Verificati esclusione del cliente errato, nessuna scrittura prima della conferma, passaggio da Emessa a Scaduta, proposta scaduta respinta anche dalla rotta con 409 e apertura della scheda Incassi senza variazione dello stato. Passati 9 test mirati, typecheck e controllo bundle. Collaudo locale.

### 2026-12-01 — Lex mostra il PDF e scarica PDF e XML di fatturazione

- Lex verifica numero o ID e cliente indicato, apre l’anteprima PDF nativa in chat e fornisce il download del PDF o dell’XML FatturaPA. L’XML della proforma resta escluso fino alla conferma. Le rotte di anteprima e download verificano permesso fatturazione.leggi e accesso a cliente e fascicolo.
- Collaudo Playwright con dati SQL sintetici. Verificati anteprima e pagina PDF, download nativo con tipo allegato e magic byte PDF, XML con codice fiscale atteso, 409 per XML della proforma, rifiuto del cliente errato, HTTP 403 senza permesso fatturazione e 404 senza visibilità del cliente. Documenti invariati. Passati 10 test Python mirati e suite renderer JS con verifica degli URL iframe. Collaudo locale.

### 2026-12-01 — Lex consulta stato ed evidenze SdI della fattura

- Lex risolve la fattura tramite numero o ID e verifica il cliente. Mostra stato registrato, canale, date, ricevute associate con verifica di provenienza, scarti e discordanza da riconciliare se presente. Chi può leggere la posta riceve il collegamento al documento PEC con il digest della ricevuta. La scheda fattura si apre sulla sezione XML e SdI.
- Collaudo Playwright con dati SQL e PEC sintetici. Verificati esclusione del cliente errato, esito di scarto, due ricevute con provenienza distinta, parametri del collegamento PEC, apertura della scheda e revisione e stato contabile invariati. Passati 8 test mirati SdI, typecheck e controllo bundle. Collaudo locale con attestazioni simulate.

### 2026-12-01 — Lex prepara la registrazione manuale dell’esito SdI

- Lex apre il modulo XML e SdI della fattura esatta e precompila esito, identificativo e protocollo. Respinge un identificativo discordante. Il comando nativo Registra esito confronta la revisione e conserva l’origine manuale, che Lex mostra nella lettura successiva. I dati del flusso SdI restano distinti dai dati economici usati per il riscontro degli incassi.
- Collaudo Playwright con dati SQL sintetici. Verificati identificativo discordante respinto, protocollo nel modulo, nessuna scrittura prima della conferma, salvataggio manuale, revisione superata respinta in pagina e con HTTP 409, saldo e stato contabile invariati. Passati 8 test SdI, regressioni contabili su SQLite, typecheck e controllo bundle. I due casi PostgreSQL della selezione sono stati saltati. Collaudo locale.

### 2026-12-01 — Lex prepara la modifica di note e scadenza di una bozza

- Lex verifica documento e cliente, accetta note o scadenza per bozze non trasmesse e apre il dettaglio con i nuovi valori. Le proposte usano un frammento di navigazione e la revisione del documento. Il salvataggio passa dal comando nativo. Una revisione superata non autorizza il salvataggio.
- Collaudo Playwright con proforma SQL sintetica. Verificati data impossibile respinta, note e scadenza già compilate, nessuna scrittura prima della conferma, salvataggio con voci e stato di bozza conservati e revisione scaduta respinta da interfaccia e API. Passati 3 test mirati, typecheck e verifica del bundle. Collaudo locale.

### 2026-12-01 — Lex prepara le modifiche alle voci delle bozze

- Lex predispone l’aggiunta, la sostituzione per posizione o la rimozione di una voce in una bozza non trasmessa. Il dettaglio identifica la posizione, preserva le altre righe, verifica la revisione e usa il salvataggio nativo. Una bozza deve conservare almeno una voce.
- Collaudo Playwright con proforma SQL sintetica. Verificati aggiunta con quantità e tipo, sostituzione e rimozione della seconda voce, rifiuto della rimozione dell’ultima voce e di una proposta ormai superata. Importi, scadenza, note e stato della bozza sono stati verificati nel dettaglio nativo. Passati 6 test del bridge, typecheck e controllo bundle. Collaudo locale.

### 2026-12-01 — Lex prepara una nota di credito collegata alla fattura originaria

- Lex risolve una fattura emessa, il cliente e la revisione e apre il modulo TD04 con anagrafica, causale e voci eventualmente indicate. La creazione nativa verifica nuovamente origine, cliente e fascicolo e salva numero e data della fattura collegata. L’XML TD04 include DatiFattureCollegate.
- Collaudo Playwright con dati SQL sintetici. Verificati cliente errato respinto, precompilazione da anagrafica e voce Lex, una sola nota di credito in bozza dopo il comando nativo, numero e data dell’origine nell’XML, fattura originaria invariata e revisione errata respinta con HTTP 409. Passati 28 test FatturaPA e bridge. Collaudo locale.

### 2026-12-01 — Lex esporta l’archivio fatturazione in CSV

- Lex prepara il download nativo con filtri di cliente, fascicolo, anno, intervallo di emissione, stato e tipo. La pagina raggiunta con quei filtri mantiene il collegamento al CSV corrispondente. L’export verifica i permessi di fatturazione e visibilità dei documenti e protegge le celle di testo interpretate come formule.
- Collaudo Playwright con dati SQL sintetici. Verificati conteggio e ID coerenti con l’archivio filtrato, download con BOM e nome nativo, cella protetta, permesso negato con HTTP 403 e registro invariato. Passati 21 test Python, typecheck e controllo bundle. Collaudo locale.

### 2026-12-01 — Lex consulta e prepara la numerazione delle fatture

- Lex legge per anno ultimo numero configurato ed esistente e i prossimi progressivi fiscale e proforma. Una richiesta di modifica apre il pannello nativo sull’anno e sul numero proposti. La conferma confronta la revisione della numerazione letta.
- Collaudo Playwright con dati SQL sintetici. Verificati anno selezionato, nessuna modifica prima del salvataggio, prossimo numero fiscale aggiornato da 2027/001 a 2027/041, serie proforma e anno 2026 invariati e proposta superata respinta in pagina e con HTTP 409. Passati 5 test mirati, typecheck e controllo bundle. Collaudo locale.

### 2026-12-01 — Lex consulta crediti aperti, insoluti e incassato annuale

- Lex riprende i totali e le righe del cruscotto Incassi e pagamenti. Mostra le righe visibili, filtra per cliente e apre il riepilogo nativo o la scheda Incassi del documento. I totali di studio restano indicati come tali. Il residuo proviene dai movimenti verificati quando il documento è gestito dal registro SQL.
- Collaudo Playwright con dati SQL sintetici. Verificati residuo di 850 euro dopo incassi parziali e uno storno, insoluto di 300 euro dell’anno precedente, esclusione delle righe dell’altro cliente, apertura del cruscotto filtrato e valori invariati. Passati 5 test mirati con un caso saltato. Collaudo locale.

### 2026-12-01 — Lex consulta i collegamenti di pagamento registrati

- Lex elenca i collegamenti per stato, cliente o ID. Verifica visibilità del cliente e corrispondenza della fattura collegata. Apre il riepilogo di stato o la singola riga operativa in Incassi e pagamenti. Il riepilogo espone anche scaduti e annullati.
- Collaudo Playwright con dati SQL sintetici. Verificati collegamento atteso e fallito, cliente errato escluso, importo dal cruscotto, URL pubblico assente dalle risposte, apertura di una sola riga nativa e archivio invariato. Passati 6 test Python, typecheck e controllo bundle. Il test di accesso pubblico usa l’API di avvio corrente. Collaudo locale.

### 2026-12-01 — Lex prepara il link di pagamento per il residuo

- Lex verifica fattura e cliente, legge il residuo dal servizio nativo e imposta la validità scelta nel pannello Pagamento online. La generazione confronta revisione e residuo e usa il comando nativo. Il collegamento pubblico viene mostrato nella scheda dopo la conferma.
- Collaudo Playwright con fattura e incassi SQL sintetici. Verificati cliente errato, validità di 12 giorni, residuo di 850 euro su fattura di 1.000, archivio vuoto prima della conferma, unico link atteso e importo discordante respinto con HTTP 409. Revisione contabile invariata. Passati 2 test mirati, typecheck e controllo bundle. Collaudo locale.

### 2026-12-01 — Lex prepara il riscontro di un link di pagamento fallito

- Lex verifica l’ID, il cliente e lo stato Atteso. Apre la riga esatta del cruscotto con la proposta e usa il comando nativo Fallito. La rotta e il repository ricontrollano lo stato del collegamento prima della scrittura.
- Collaudo Playwright con dati SQL sintetici. Verificati cliente errato, riga esatta, archivio invariato fino alla conferma, unico link passato da Atteso a Fallito, fattura e altri link invariati e tentativo ripetuto rifiutato dall’interfaccia e dall’API. Passati 6 test Python, typecheck e controllo bundle. Collaudo locale.

### 2026-12-01 — Lex esporta selezioni di Incassi e pagamenti

- Lex fornisce il CSV nativo del riepilogo o del link richiesto, con eventuale filtro cliente. L’export per filtro e quello per selezione manuale condividono formato, audit e verifica di accesso per cliente, fattura e fascicolo.
- Collaudo Playwright con dati SQL sintetici. Verificati CSV dei due crediti del cliente con residui, esclusione delle righe dell’altro cliente, CSV di un solo link atteso identico byte per byte alla selezione manuale, rifiuto del filtro sconosciuto e archivio invariato. Passati 6 test Python. Collaudo locale.

### 2026-12-01 — Lex consulta lo storico di preventivi e incarichi

- La chat legge il registro con i permessi di fatturazione e la visibilità di cliente e fascicolo, con filtri per cliente, fascicolo, stato e anno. La ricerca RG riusa il confronto dell’ufficio giudiziario. Le schede e i collegamenti riprendono i dati del registro nativo.
- Playwright con dati SQL sintetici ha verificato il filtro cliente, stato e anno dei preventivi, il collegamento al preventivo esatto e l’esclusione dell’annata diversa. Passati 64 test Python nel modulo cartella cliente. Collaudo locale.

### 2026-12-02 — Lex apre il modulo di preventivo o conferimento con il cliente selezionato

- La chat verifica i permessi di fatturazione e identifica il cliente dalla sua anagrafica. Se richiesto verifica il fascicolo tramite identificativi o RG e ufficio giudiziario, oltre alla coerenza con il cliente. Apre il modulo nativo per il completamento e il salvataggio.
- Playwright con dati SQL sintetici ha verificato entrambi i collegamenti della chat, il cliente selezionato nei moduli React e nelle inizializzazioni API, e il registro invariato all’apertura. Passati i due test Python mirati al dettaglio e ai permessi di preventivi e incarichi. Collaudo locale.

### 2026-12-02 — Lex compila l’oggetto e gli importi dei moduli Preventivi

- Il preventivo accetta l’oggetto e fino a cinque voci con importi. Il conferimento accetta l’oggetto e il compenso pattuito. I valori passano nel frammento locale del modulo e il salvataggio rimane nel flusso nativo.
- Playwright ha verificato entrambi i moduli con cliente selezionato, oggetto, due voci e importi 150,50 e 2 nel preventivo, compenso 200,50 nel conferimento e registro invariato all’apertura. Passati typecheck, controllo del bundle pubblicato e due test Python mirati. Collaudo locale.

### 2026-12-02 — Lex visualizza e scarica i PDF di preventivi e incarichi

- La chat individua la registrazione per numero o ID e, quando indicato, verifica il cliente. L’anteprima usa il lettore documentale nativo e il download usa lo stesso PDF. Le rotte PDF applicano i permessi di lettura e ricontrollano i collegamenti con cliente e fascicolo.
- Playwright con dati SQL sintetici ha verificato entrambe le anteprime in chat, la prima pagina PNG, i download PDF nativi e l’esclusione del cliente errato. Passati sei test Python mirati e i test JavaScript del renderer, incluso il controllo dei percorsi ammessi. Collaudo locale.

### 2026-12-02 — Lex propone il cambio di stato di preventivo e conferimento

- Lex verifica permessi, tipo di registrazione, riferimento, eventuale cliente e stato richiesto. La scheda nativa presenta lo stato corrente e quello proposto e ricontrolla la revisione prima della conferma. L’API applica anche la visibilità di cliente e fascicolo prima della scrittura.
- Playwright con dati SQL sintetici ha verificato il passaggio da Bozza a Verificato e da Attivo a Definito, il registro invariato prima della conferma e la risposta 409 quando si ripresenta la revisione precedente. Passati due test Python mirati, typecheck e controllo bundle. Collaudo locale.

### 2026-12-02 — Lex apre il conferimento precompilato dal preventivo

- Lex verifica il preventivo esatto, l’eventuale cliente, l’associazione con il fascicolo e gli stati selezionabili nel registro nativo. Apre una scheda con preventivo d’origine, cliente, oggetto e compenso già popolati. Se esiste già un conferimento, Lex mostra il collegamento alla registrazione. Il salvataggio nativo rifiuta l’abbinamento a un cliente diverso.
- Playwright con dati SQL sintetici ha verificato la precompilazione, l’archivio invariato prima del salvataggio, il rifiuto del cliente errato sia nella chat sia nell’API, la creazione nel modulo, il collegamento e lo stato Convertito. Una nuova richiesta in chat ha aperto il conferimento già registrato. Passati due test Python mirati. Collaudo locale.

### 2026-12-02 — Lex prepara parcella, fattura o proforma da preventivo

- Lex verifica il preventivo esatto e apre il modulo nativo del documento richiesto. Il modulo riprende anagrafica, fascicolo e singole voci dal preventivo, conservando il collegamento al documento di origine. Il salvataggio verifica la coerenza di origine, cliente e fascicolo.
- Playwright con dati SQL sintetici ha verificato la trasformazione da preventivo a proforma in bozza con due voci, il fascicolo registrato, il codice fiscale ricavato dall’anagrafica, un ID assente e il rifiuto del salvataggio con associazione alterata. Passati 20 test del bridge fatturazione e due test Lex mirati. Collaudo locale.

### 2026-12-02 — Lex guida la registrazione dell’accettazione in studio

- Lex verifica preventivo, cliente, visibilità e revisione. Apre la scheda esatta per confermare che il cliente ha già accettato. Il comando usa il flusso nativo e rigetta una revisione superata. Una pratica con dati anagrafici completi può proseguire al conferimento da firmare.
- Playwright con dati SQL sintetici ha verificato il rifiuto del cliente errato, l’annullamento senza modifiche, lo stato Accettato dopo conferma, il conferimento collegato non firmato e la risposta 409 al tentativo ripetuto. Passati typecheck, controllo del bundle pubblicato e due test Python mirati. Collaudo locale.

### 2026-12-02 — Lex guida la registrazione della firma in studio sul conferimento

- Lex verifica il conferimento e il cliente e apre la scheda nativa per registrare una firma già apposta. Il comando usa lo stesso flusso della vista storica, ricontrolla la revisione e applica i permessi di fatturazione e fascicoli. Se l’apertura del fascicolo non riesce dopo la registrazione, il messaggio distingue la firma registrata dall’apertura da completare.
- Playwright con dati SQL sintetici ha verificato il rifiuto del cliente errato, l’annullamento senza modifiche, la firma registrata con modalità Studio, il fascicolo creato e collegato, e la risposta 409 al tentativo ripetuto. Passati typecheck, controllo bundle e due test Python mirati. Collaudo locale.

### 2026-12-02 — Lex legge la cronologia commerciale di preventivo e conferimento

- Lex mostra gli eventi datati presenti nei registri con i collegamenti autorizzati a preventivo, conferimento e fascicolo. Esclude le registrazioni collegate a un altro cliente o a un fascicolo non visibile. Lo stato Accettato o Convertito senza un evento datato è segnalato come tale.
- Playwright con dati SQL sintetici ha verificato la cronologia ordinata da entrambe le schede, con creazione preventivo, accettazione, creazione incarico, firma e apertura fascicolo. Verificati anche i tre collegamenti nativi, il rifiuto del cliente errato e lo stato impostato manualmente senza data di accettazione. Passati due test Python mirati. Collaudo locale.

### 2026-12-02 — Lex consulta e crea revisioni dei preventivi

- Lex segue le relazioni registrate tra versioni visibili del medesimo cliente e mostra numero, stato, totale e collegamento nativo. La nuova revisione passa dalla conferma sulla scheda e usa il metodo nativo che conserva la precedente e crea una nuova bozza. Revisione attesa e presenza di un successore sono controllate in API.
- Playwright con dati SQL sintetici ha verificato l’annullamento senza modifiche, la nuova bozza con voci e totale identici, l’origine nello stato Revisionato, il rifiuto della richiesta senza revisione o ripetuta, la ricostruzione delle due versioni e il rifiuto del cliente errato. Passati typecheck, controllo bundle e due test Python mirati. Collaudo locale.

### 2026-12-02 — Lex legge il piano di pagamento e aggiunge una rata al preventivo

- Lex mostra importo, scadenza, stato e data di pagamento quando registrata. Per aggiungere una rata, Lex presenta i dati sul preventivo esatto e apre la conferma nativa. Il salvataggio valida i dati, ricontrolla la revisione e aggiunge la nuova riga conservando quelle esistenti.
- Playwright con dati SQL sintetici ha verificato il piano vuoto, il rifiuto della data invalida, l’annullamento senza modifiche, il salvataggio di 50,25 euro con scadenza 15 gennaio 2027, la conservazione della prima rata e il rifiuto con revisione superata. Passati typecheck, controllo bundle e due test Python mirati. Collaudo locale.

### 2026-12-02 — Lex consulta le voci e usa il motore nativo del Tariffario

- Lex consulta profili e regole per codice con i permessi di lettura. Il calcolo usa materia, grado e valore nel motore canonico del Tariffario. La chat mostra minimo, base e massimo, dettaglio delle fasi e avvisi del motore. Il collegamento riapre il Tariffario con gli stessi parametri.
- Playwright ha verificato la voce di catalogo, il rifiuto di un grado incompatibile, la corrispondenza dei tre totali con l’API del motore e la riapertura con il valore di 5.201,50 euro. Passati i sette test della console tariffaria, typecheck e controllo bundle. Collaudo locale.

### 2026-12-02 — Lex apre preventivo guidato e parcella dal Tariffario

- Lex riusa i collegamenti prodotti dal calcolo nativo. Verifica il cliente nell’anagrafica e identifica il fascicolo tramite RG e ufficio giudiziario oppure ID. Con i permessi di scrittura espone il preventivo guidato con i parametri del calcolo e il modulo parcella con le voci calcolate. Il preventivo guidato React trasmette i parametri di apertura alla propria API.
- Playwright con dati SQL sintetici ha verificato due fascicoli con lo stesso RG e anno in uffici diversi, il rifiuto dell’ufficio errato, l’apertura con il fascicolo di Milano, il cliente selezionato e la corrispondenza delle voci con il risultato nativo. Verificato il registro fatturazione invariato dopo l’apertura. Passati typecheck e controllo bundle. Collaudo locale.

### 2026-12-02 — Lex legge la singola ricevuta PEC di deposito

- Lex individua una fase del deposito per ID o numero di busta nel fascicolo verificato, con i permessi di fascicoli e messaggi. Apre corpo e nomi degli allegati dall’originale PEC con correlazione registrata e impronta SHA-256 corrispondente; offre il download EML. Segnala separatamente il testo storico e la simulazione.
- Playwright con dati SQL sintetici ha verificato il rifiuto dell’ufficio errato con lo stesso RG e anno, la busta esatta, corpo e allegato dell’EML, uguaglianza dell’impronta dell’originale, testo storico e simulazione. Passati 14 test di correlazione e archivi delle ricevute e tre test mirati. Collaudo locale.

### 2026-12-02 — Lex apre l’allegato esatto di una ricevuta PEC di deposito

- Lex risolve fascicolo, busta, fase e nome dell’allegato nell’EML verificato. Mostra in chat il testo di XML e altri allegati testuali e offre il download di quello originale. La rotta ricontrolla permessi e impronta SHA-256 dell’EML prima di estrarre l’allegato.
- Playwright con dati SQL sintetici ha verificato la lettura di EsitoAtto.xml, il download byte per byte, il rifiuto di ufficio, nome o impronta errati e l’assenza di originali per la simulazione. La lettura della ricevuta intera resta verificata. Passati 14 test Python sugli archivi e sulle correlazioni. Collaudo locale.

### 2026-12-02 — Lex prepara la registrazione manuale di un esito di deposito

- Lex verifica il fascicolo tramite identificativi o RG e ufficio giudiziario, normalizza tipo di atto e stato e apre il modulo con la nota precompilata. Il salvataggio passa dalla rotta del registro e ricontrolla il permesso di scrittura.
- Playwright con dati SQL sintetici ha verificato due fascicoli con lo stesso RG e anno, il rifiuto di un ufficio estraneo, la precompilazione, l’assenza di modifiche all’apertura e la registrazione dello stato Consegnato solo nel fascicolo selezionato. Rifiutato lo stato invalido e verificata l’assenza di ricevute PEC attribuite al dato manuale. Passati typecheck, controllo bundle e tre test Python mirati. Collaudo locale.

### 2026-12-02 — Lex rettifica lo stato di un esito manuale di deposito

- Lex verifica fascicolo, ID esatto del deposito e revisione. Apre il modulo con stato registrato, stato proposto ed eventuale nota. La rettifica usa la rotta nativa, preserva i campi esistenti e blocca gli esiti con fonti ufficiali collegate.
- Playwright con dati SQL sintetici ha verificato il rifiuto dell’ufficio errato con lo stesso RG e anno, lo stato invariato all’apertura, il salvataggio sulla stessa riga, la conservazione del testo storico di consegna e la risposta 409 con revisione superata. Passati typecheck, controllo bundle e tre test Python mirati. Collaudo locale.

### 2026-12-02 — Lex consulta il quadro del deposito tributario PTT

- Lex verifica il fascicolo tributario e usa il quadro nativo per mostrare depositi e identificativi registrati, documenti classificati, nota di iscrizione e termini calcolati. Apre la scheda pertinente o il documento locale. L’API del quadro richiede il permesso di lettura o la chiave API autorizzata.
- Playwright con dati sintetici ha verificato due corti con stesso RG e anno, l’esclusione del deposito dell’altro ufficio, la ricevuta testuale registrata, la classificazione del documento, il collegamento alla nota e l’apertura diretta della scheda Depositi. Passati dieci test PTT, typecheck e controllo bundle. Collaudo locale con monitor di connessione simulato.

### 2026-12-02 — Lex consulta i registri PAT e PDP dei fascicoli

- Lex verifica fascicolo e tipo di procedimento, recupera depositi, stati, documenti e identificativi dalle stesse sorgenti del software e apre le schede native. Il quadro penale comprende registri e udienze. Una consultazione Lex di un fascicolo senza quadro PDP non lo inizializza.
- Playwright con dati sintetici ha verificato il PAT per due uffici con stesso RG e anno, il deposito esatto con identificativo Formweb, la bozza e il registro PDP, le schede native e l’assenza di creazione nel fascicolo PDP vuoto. Passate le suite API PAT e PDP, il typecheck e il controllo bundle. Collaudo locale con monitor di connessione simulato.

### 2026-12-02 — Lex prepara il pacchetto ZIP di deposito PAT e PTT

- Lex verifica fascicolo, RG e ufficio giudiziario, legge la selezione nativa dei documenti e mostra i controlli disponibili. Il download usa la rotta nativa autorizzata, ricontrolla la revisione della selezione e confronta le impronte disponibili dei file.
- Playwright con dati sintetici ha verificato il rifiuto del fascicolo senza documenti selezionati, la risposta 409 quando cambia la selezione e il download di entrambi gli ZIP. I documenti e gli indici coincidono byte per byte con quelli ottenuti dalle API native. Passate le suite API PAT e PTT. Collaudo locale.

### 2026-12-02 — Lex propone la classificazione dei documenti PAT e PTT

- Lex verifica fascicolo, nome o ID del documento e ruolo ammesso dal modulo. Apre la scheda Documenti con la proposta da confermare. Il salvataggio nativo ricontrolla la revisione e confronta la classificazione corrente sotto il blocco dell’archivio.
- Playwright con dati sintetici ha verificato il rifiuto del documento assente nell’altro fascicolo, il file esatto in entrambi i moduli, il ruolo invariato all’apertura, il salvataggio dopo la conferma e la risposta 409 con revisione precedente. Passati 26 test PAT e PTT, typecheck e controllo bundle. Collaudo locale.

### 2026-12-02 — Lex porta nello scadenzario un termine PTT calcolato

- Lex verifica il fascicolo tributario e identifica il termine per titolo o ID. Mostra la scadenza del quadro nativo e apre la conferma sulla singola voce. Il salvataggio ricalcola il termine, verifica la revisione e usa il registro ordinario mantenendo la registrazione esistente in caso di ripetizione.
- Playwright con dati sintetici ha verificato l’assenza del termine nell’altro fascicolo, una proposta superata respinta dopo il cambio della data di notifica, il salvataggio della data aggiornata sul fascicolo corretto e due ripetizioni concorrenti ricondotte alla stessa scadenza. Passati dieci test PTT, typecheck e controllo bundle. Collaudo locale.

### 2026-12-02 — Lex legge le parti PAT e scarica il foglio Excel Formweb

- Lex mostra le parti del fascicolo per ruolo con i dati registrati e apre la scheda Parti. Il foglio Excel usa la stessa selezione dell’interfaccia Formweb e il download ricontrolla la revisione del ruolo richiesto.
- Playwright con dati sintetici ha verificato il ruolo senza parti, l’apertura della scheda, l’identità delle celle e dei valori con il foglio nativo e la risposta 409 quando cambia la parte selezionata. Typecheck e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex propone il ruolo di una parte nel Formweb

- Lex verifica il fascicolo PAT e identifica una parte per nome esatto, codice fiscale o ID. La scheda Parti mostra la proposta e applica il ruolo tramite la conferma nativa con controllo della revisione.
- Playwright con dati sintetici ha verificato il rifiuto della parte assente, il ruolo invariato all’apertura, il salvataggio dopo la conferma e la risposta 409 con revisione precedente. Typecheck e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex legge procedimento, atto impugnato e contributo PAT

- Il quadro Lex legge la scheda nativa Formweb e mostra gli estremi del ricorso, l’atto impugnato, il contributo unificato proposto e i dati F24 registrati. I dati estratti da confermare e l’importo proposto sono indicati come tali nella risposta.
- Playwright con dati sintetici ha verificato l’oggetto del ricorso, gli estremi dell’atto, l’importo di 300 euro restituito dal calcolatore nativo e il protocollo della quietanza F24. Collaudo locale.

### 2026-12-02 — Lex porta alla conferma dei dati rilevati per il PAT

- Lex mostra NRG, sede e fonti proposte per il fascicolo. La conferma usa il salvataggio nativo e rilegge i dati per verificare la revisione. Una sede suggerita discordante dall’ufficio registrato esclude la proposta.
- Playwright con dati sintetici ha verificato la fonte in chat, la discordanza di sede, il salvataggio solo dopo conferma e il collegamento scaduto dopo il salvataggio. Le suite PAT verificano anche la risposta 409 e il salvataggio dei valori rilevati lato server. Typecheck e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex propone la registrazione e l’aggiornamento dei depositi PAT

- Lex apre il modulo nativo con il tipo di deposito previsto o con lo stato proposto sulla riga individuata per ID nel fascicolo. La revisione del registro o della singola riga è verificata sotto il blocco dell’archivio.
- Playwright con dati sintetici ha verificato la registrazione dopo conferma, il rifiuto della ripetizione con revisione superata, l’aggiornamento della sola riga richiesta con conservazione delle note e il rifiuto di un ID assente. Typecheck e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex verifica il riepilogo Formweb già archiviato

- Lex apre il riepilogo esatto del fascicolo per nome archiviato o ID, applica il controllo nativo di firma e impronte e confronta la sede del riepilogo con quella registrata. Mostra le singole impronte con l’esito e il collegamento al documento originale.
- Playwright con dati sintetici ha verificato il riepilogo di Bari, la sede discordante di Roma in un riepilogo con le stesse impronte, il rifiuto del documento cercato nell’altro fascicolo e l’assenza di modifiche al registro e ai documenti. Passate le suite PAT. Collaudo locale.

### 2026-12-02 — Lex legge la scheda di compilazione Formweb

- Per gli otto tipi di deposito Lex legge la stessa scheda del software, riporta valori, stato, indicazioni e collegamenti alle sezioni di correzione. Il collegamento alla compilazione conserva il tipo scelto.
- Playwright con dati sintetici ha confrontato tutte le pagine e tutti i valori con le schede API native per gli otto tipi, verificato il rifiuto del tipo sconosciuto e aperto Ricorso nel browser quando il fascicolo suggeriva Atto successivo. Typecheck e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex propone la registrazione e l’aggiornamento dei depositi PTT

- Lex apre il modulo Depositi con la tipologia richiesta o con lo stato NIR proposto per la singola riga individuata per ID o ricevuta. La conferma usa il salvataggio nativo e ricontrolla la revisione sotto il blocco del registro.
- Playwright con dati sintetici ha verificato la registrazione dopo conferma, il rifiuto della ripetizione con revisione superata e la conservazione di ricevuta, RG e note nell’aggiornamento della sola riga richiesta. Typecheck e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex legge la scheda NIR per ogni tipologia PTT

- Lex mostra valori, stato e istruzioni di ogni riga della scheda nativa, con il collegamento al tipo PTT richiesto nel fascicolo.
- Playwright con dati sintetici ha confrontato tutte le pagine e tutti i valori delle cinque tipologie con l’API nativa. Ha inoltre verificato il rifiuto della tipologia inesistente e l’apertura del ricorso quando il fascicolo suggeriva altri atti. Passati i test PTT, typecheck e controllo bundle. Collaudo locale.

### 2026-12-02 — Lex esegue il controllo tecnico dei file PTT

- Il controllo usa il servizio nativo per il pacchetto o per un singolo documento selezionato. Lex riporta le anomalie bloccanti e gli avvisi, compreso il controllo PDF/A, con collegamento al documento.
- Playwright con dati sintetici ha confrontato gli esiti con l’API nativa, verificato il documento esatto e respinto sia il documento dell’altro ufficio sia il documento escluso dal deposito. Collaudo locale.

### 2026-12-02 — Lex legge il dettaglio di ricevute, esiti e controlli PDP

- Lex individua il deposito nel fascicolo tramite ID o identificativo di invio. Mostra il confronto della ricevuta registrato in IUSENTRA, i controlli memorizzati e i collegamenti ai documenti effettivamente archiviati. Il collegamento alla scheda nativa espande il deposito richiesto.
- Playwright con dati sintetici ha verificato il confronto registrato, i collegamenti esatti di ricevuta ed esito, l’apertura della singola riga e il rifiuto della richiesta nell’altro fascicolo senza inizializzare il suo quadro. Typecheck e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex propone lo stato di un deposito PDP già inviato

- Lex identifica la riga per ID o identificativo di invio, propone uno stato ammesso e apre la conferma nel dettaglio nativo. Il salvataggio confronta la revisione e le colonne attese della riga, conservando i documenti collegati e la verifica della ricevuta.
- Playwright con dati sintetici ha verificato il rifiuto della bozza, l’assenza di aggiornamento prima della conferma, il nuovo stato nel fascicolo, la conservazione della ricevuta e il rifiuto di una revisione superata. Typecheck e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex apre la preparazione di un nuovo deposito PDP

- Lex cerca il tipo di atto nel catalogo ammesso per ufficio e soggetti e il documento principale nel fascicolo. Il modulo nativo precompila l’atto e il file e consente di completare i dati. Il salvataggio ricontrolla atto, ufficio e documento della proposta, comprese le impronte disponibili.
- Playwright con dati sintetici ha verificato il rifiuto del documento assente, l’assenza di una bozza prima della conferma, il rifiuto di una revisione superata e la preparazione con atto, ufficio e documento richiesti. Typecheck e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex consulta l’accesso agli atti PDP

- Lex legge il quadro nativo del procedimento per richieste, documenti, attività, cronologia e avvisi PEC. La ricerca di una richiesta per riferimento mostra i soli documenti collegati a quella richiesta; i collegamenti aprono i file del fascicolo effettivamente disponibili.
- Playwright con dati sintetici ha verificato la richiesta esatta, l’esclusione del documento senza relazione dal dettaglio, la lettura delle attività, l’apertura della scheda e la consultazione senza creazione del procedimento. Collaudo locale.

### 2026-12-02 — Lex porta alla generazione della richiesta PDF di accesso agli atti PDP

- Lex mostra ufficio, registro, assistito e difensore e apre la conferma nel fascicolo. La generazione nativa ricontrolla la revisione e archivia il PDF collegato alla richiesta. L’API React restituisce il messaggio della rotta nativa e il documento si apre dalla scheda.
- Playwright con dati sintetici ha verificato l’assenza di una scrittura prima della conferma, il PDF originale leggibile e il rifiuto della ripetizione con revisione superata. Typecheck e controllo bundle passati. La conversione PDF/A locale non era disponibile. Collaudo locale.

### 2026-12-02 — Lex completa un’attività dell’accesso agli atti PDP

- Lex individua un’attività aperta per ID o titolo esatto e apre la conferma sulla riga del fascicolo. Il salvataggio nativo verifica la revisione e le colonne attese e mantiene l’evento di cronologia.
- Playwright con dati sintetici ha verificato il rifiuto di due attività omonime, la chiusura della sola attività indicata dopo la conferma e il rifiuto della ripetizione con un solo evento nativo registrato. Typecheck e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex apre la creazione di un’attività per l’accesso agli atti PDP

- Lex precompila titolo e priorità nel modulo del fascicolo. Il titolo passa nel frammento del collegamento. La registrazione nativa verifica sotto blocco la revisione del procedimento e dell’elenco delle attività.
- Playwright con dati sintetici ha verificato il titolo con caratteri speciali, la priorità selezionata, l’assenza di scritture prima di «Aggiungi» e il rifiuto della ripetizione. Passati i test API e del workflow PDP, typecheck e controllo bundle. Collaudo locale.

### 2026-12-02 — Lex collega documenti all’accesso agli atti PDP

- Lex individua un documento locale del fascicolo per nome esatto o ID e propone un ruolo previsto nella scheda. Il salvataggio nativo controlla la revisione del documento, del procedimento e dei collegamenti.
- Playwright con dati sintetici ha verificato il rifiuto del documento assente, la registrazione solo dopo conferma, il documento originale con il ruolo scelto e il rifiuto della ripetizione. Passati i test API e del workflow PDP, typecheck e controllo bundle. Collaudo locale.

### 2026-12-02 — Lex registra una richiesta già presentata per l’accesso agli atti PDP

- Lex precompila tipo, stato e riferimento dalla richiesta dell’utente. Il modulo lascia completare date, diritti e note. La registrazione nativa verifica stato, tipo, revisione del registro e unicità del riferimento nel procedimento.
- Playwright con dati sintetici ha verificato il riferimento mantenuto nel frammento, la precompilazione, l’assenza di modifiche prima della conferma, il salvataggio dei diritti e il rifiuto della ripetizione. Typecheck e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex apre l’importazione dei file scaricati dal PDP

- Lex mostra fascicolo, ufficio e registro, poi apre il modulo per la selezione dei file. Il salvataggio verificato usa i file caricati e la revisione del fascicolo. L’importazione conserva i byte originali e distingue i documenti omonimi con impronte diverse.
- Playwright con dati sintetici ha verificato il rifiuto della conferma senza file, la corrispondenza byte per byte dei due PDF omonimi archiviati e il rifiuto di una seconda conferma con revisione superata. Aggiunto un test di regressione per l’importazione nativa e il reinvio del medesimo archivio. Typecheck e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex registra le ricevute PDP sul deposito individuato

- Lex apre il modulo sul deposito esatto. La registrazione guidata ricontrolla la revisione, il tipo di ricevuta, l’identificativo, la sede e il registro quando presente. Un esito richiede l’identificativo di invio già registrato.
- Playwright con dati sintetici ha verificato il rifiuto della ricevuta di Roma per il deposito di Palmi con lo stesso RG e identificativo, il salvataggio del PDF corretto, il rifiuto della ripetizione e la registrazione separata dell’esito associato allo stesso invio. Test PDP, typecheck e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex apre l’importazione degli export PDP del fascicolo

- Lex porta all’anteprima di procedimenti, depositi e udienze. L’import associa il registro e verifica l’ufficio riportato. La conferma guidata è legata al contenuto del file e allo stato del procedimento. Per uno storico udienze senza ufficio leggibile serve la conferma della provenienza.
- Playwright con dati sintetici ha verificato l’anteprima senza scritture, l’esclusione della riga con stesso RG in un altro ufficio, il rifiuto di un file alterato dopo l’anteprima, l’import della sola riga pertinente e la registrazione in agenda dell’udienza dopo conferma della provenienza. Test PDP, typecheck e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex apre l’inserimento del registro PDP

- Lex precompila ufficio da catalogo, tipo e numero di registro, anno e denominazione quando già presente. La conferma richiede la denominazione e ricontrolla la revisione del procedimento. Il registro corrente cambia solo se selezionato nel modulo.
- Playwright con dati sintetici ha verificato il rifiuto della denominazione incompatibile con il tipo di ufficio, la scrittura dopo conferma, il mantenimento del registro corrente e il rifiuto della ripetizione. Test PDP, typecheck e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex riutilizza le anagrafiche per i soggetti rappresentati nel PDP

- Lex mostra i soggetti già rappresentati e propone una persona prelevata dall’anagrafica cliente o dai soggetti collegati al fascicolo. La conferma rilegge l’anagrafica, lega il ruolo scelto e verifica i duplicati nel procedimento.
- Playwright con dati sintetici ha verificato il riuso dell’anagrafica cliente e di una persona giuridica collegata al fascicolo, il codice fiscale e il ruolo, il rifiuto della modifica del ruolo sulla proposta, il rifiuto della ripetizione e la successiva lettura in chat. Test PDP, navigazione Lex, typecheck e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex registra autorizzazione e avocazione del procedimento PDP

- Lex mostra lo stato registrato e apre la conferma di autorizzazione o avocazione. Il salvataggio verifica la revisione del procedimento e registra la fonte manuale dell’autorizzazione.
- Playwright con dati sintetici ha verificato l’assenza di aggiornamenti prima della conferma, il salvataggio della fonte, il rifiuto della proposta superata e la conservazione dell’autorizzazione quando cambia l’avocazione. Typecheck e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex consulta il catalogo degli atti PDP per il fascicolo

- Lex usa gli stessi filtri nativi su ufficio, soggetti, avocazione, menu e testo. Per un atto mostra la scheda, i dati richiesti e gli atti contestuali e apre il catalogo con il filtro scelto.
- Playwright con dati sintetici ha confrontato i risultati con l’API del catalogo, verificato la scheda dell’atto per codice e il rifiuto del codice inesistente, e controllato gli stessi filtri e la stessa lista nella schermata nativa. Typecheck e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex legge la scheda di compilazione del deposito PDP

- Lex apre il deposito preciso e riporta il percorso nel portale, l’ufficio, il registro, l’atto, i soggetti e i file preparati. Per i file disponibili in archivio verifica l’impronta registrata prima di proporre il collegamento.
- Playwright con dati sintetici ha verificato la scheda in chat e nella schermata nativa dopo l’aggiunta di un nuovo registro corrente presso lo stesso ufficio. Entrambe mostrano il numero di ruolo salvato con il deposito e Lex apre il documento preparato. Collaudo locale.

### 2026-12-02 — Lex consulta la panoramica PDP dello studio

- Lex legge il riepilogo nativo dei fascicoli penali visibili e mostra stato, registro, ultima attività, prossima udienza e azione. I filtri da fare, in attesa di esito e non autorizzati sono conservati nel collegamento alla pagina PDP.
- Playwright con dati sintetici ha confrontato il filtro e la prossima azione con l’API nativa, verificato ricerca e filtro all’apertura e controllato che la consultazione non inizializzi i procedimenti ancora privi di quadro. Typecheck e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex consulta le panoramiche PAT e PTT

- Lex usa le stesse panoramiche native di Formweb e SIGIT per mostrare i fascicoli visibili, l'ufficio e il registro, i dati mancanti, lo stato dell'ultimo deposito e il termine PTT registrato. Consente la ricerca e il filtro dei fascicoli da completare.
- Playwright con dati sintetici ha confrontato i risultati, gli uffici e i collegamenti con le API native, incluso il filtro di due fascicoli PAT con lo stesso NRG presso sedi diverse. Suite PAT e PTT passata. Collaudo locale.

### 2026-12-02 — Lex consulta il Centro Servizi Telematici

- Lex legge la cabina nativa per PST, PDP, PAT e PTT. Consente la consultazione delle pratiche visibili, degli esiti in attesa, degli import incompleti, delle anomalie e dei controlli prima del deposito. Il predeposito della cabina mostra il motivo del controllo e il fascicolo associato.
- Playwright ha confrontato stato PAT, dettagli della pratica, collegamento e controllo per documenti mancanti tra API nativa e widget Lex con dati sintetici. Suite Centro, catalogo pratiche e workflow passata. Collaudo locale.

### 2026-12-02 — Lex cerca ed esporta pratiche e presidi telematici

- Lex consulta lo stesso catalogo SQL del Centro e mantiene canale, ricerca, ambito e pagina nel collegamento al gestionale. L'esportazione usa lo stesso CSV nativo per tutti i risultati filtrati o per la pagina richiesta. Lettura ed esportazione applicano la visibilità delle cartelle cliente.
- Playwright con 26 pratiche PAT sintetiche ha verificato la pagina 2 in chat e nella finestra del gestionale, il CSV di quella sola pagina e l'esportazione completa dei presidi filtrati per Avviso. Suite catalogo e dashboard, typecheck e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex consulta il repertorio degli uffici giudiziari

- Lex ricerca gli uffici per denominazione, distretto, codice, PEC e tipo usando il repertorio di Tribunali / PEC. Mostra l'uso e la fonte della PEC, lo stato del certificato di cifratura e l'aggiornamento dell'elenco. Il collegamento riapre il repertorio con ricerca e tipo.
- Playwright ha confrontato sede, PEC, uso e certificato con l'API nativa e ha verificato l'apertura dei filtri. Un report sintetico ha verificato la lettura delle variazioni già registrate e la distinzione tra confronto su cache e fonte in tempo reale. Suite repertorio e controllo bundle passati. Collaudo locale.

### 2026-12-02 — Lex avvia le operazioni native del repertorio giudiziario

- Lex avvia aggiornamento, verifica delle variazioni e sincronizzazione multi-sorgente tramite le funzioni del gestionale, con le stesse autorizzazioni e registrazione di audit. La conferma è temporanea, abbinata a studio e utente e consumata prima di avviare l'operazione.
- Playwright con sorgenti simulate ha verificato l'avvio di ciascuna operazione solo dopo conferma, il rifiuto del riuso e la lettura del report di sincronizzazione. Sono passati i 10 test del repertorio e dei comuni. Collaudo locale, nessuna sincronizzazione live eseguita.

### 2026-12-02 — Lex consulta la checklist e avvia il check predeposito

- Lex mostra le checklist del Centro, i controlli e i documenti richiesti nel presidio del fascicolo. Un comando esplicito, con permesso di scrittura, avvia la validazione nativa e riporta stato, blocchi, avvisi e risultati. La proposta di profilo da confermare resta visibile prima dei controlli specifici.
- Playwright con dati sintetici ha confrontato la guida PCT, la checklist, i documenti e lo stato del predeposito con le API native, compreso il caso di profilo da confermare. Suite API regia, validatori e checklist dei portali passata. Collaudo locale.

### 2026-12-02 — Lex consulta e applica il profilo procedurale

- Lex mostra il profilo applicato o le proposte native della Regia Operativa. La scelta esplicita per codice, con conferma monouso, usa la funzione del gestionale e rigenera checklist e documenti richiesti. La conferma confronta la revisione del profilo e del fascicolo prima di applicare la scelta.
- Playwright ha verificato proposta, conferma, salvataggio, rigenerazione, rifiuto del riuso e rifiuto dopo una modifica intermedia dalla API. Test mirati della Regia e verifica delle operazioni del repertorio uffici passati. Collaudo locale.

### 2026-12-02 — Lex collega e valida i documenti richiesti della Regia

- Lex propone il collegamento di un documento archiviato a un requisito preciso del fascicolo. La conferma monouso passa alla funzione nativa con la revisione del requisito, del profilo e del documento. Lex può eseguire i validatori nativi e riportarne gli esiti.
- Playwright ha verificato il rifiuto della proposta dopo un collegamento effettuato da API, l'associazione esatta dopo una nuova conferma, il rifiuto del riuso e il confronto della validazione con l'API nativa. Cinque test mirati della Regia passati. Collaudo locale.

### 2026-12-02 — Lex consulta sessioni, ricevute e prove del deposito nella Regia

- Lex mostra le sessioni del fascicolo e, dopo la scelta della sessione, la cronologia, le ricevute e il collegamento al pacchetto prove. Il download controlla il fascicolo, la sessione e l'impronta registrata. Le API della regia rifiutano anche l'importazione di una ricevuta con una sessione estranea.
- Playwright con due sessioni sintetiche ha verificato la scelta esplicita, la separazione delle ricevute, l'originale identico e il rifiuto delle richieste relative a un altro fascicolo. Verificati anche i contenuti del pacchetto ZIP e l'impronta della ricevuta. Cinque test mirati passati. Collaudo locale.

### 2026-12-02 — Lex prepara una sessione di deposito della Regia

- Lex avvia la preparazione nativa dopo conferma monouso. La proposta è riferita al profilo, ai documenti, ai collegamenti e alla sessione più recente del fascicolo. Il gestionale salva l'esito del predeposito sulla sessione e riporta blocchi, avvisi e messaggi coerenti con lo stato effettivo.
- Playwright ha confrontato la preparazione da chat e la chiamata diretta al gestionale, verificando il rifiuto dopo una nuova sessione intermedia e dopo il riuso della conferma. La sessione sintetica è rimasta in preparazione senza invio. Verificati in isolamento anche lo stato pronto e i controlli da completare. Dieci test mirati passati. Collaudo locale.

### 2026-12-02 — Lex registra nella Regia una ricevuta già archiviata

- Il comando identifica il documento e la sessione dello stesso fascicolo. La conferma è monouso e vincola sessione, tipo dichiarato, esito dichiarato e documento. Il gestionale confronta l'impronta con l'originale e riusa la ricevuta se i medesimi byte sono già registrati con lo stesso tipo ed esito.
- Playwright ha verificato una ricevuta XML sintetica prelevata dall'archivio, l'originale scaricato identico, l'acquisizione della sessione e l'assenza di doppia registrazione. I test verificano anche che «non accettato» resti negativo e che una ricevuta intermedia tardiva non sostituisca il riferimento finale. Dieci test mirati passati. Collaudo locale.

### 2026-12-02 — Lex apre il caricamento guidato di un originale della Regia

- Lex apre il modulo per la sessione selezionata. Il modulo mostra fascicolo, ufficio, numero di ruolo e canale. L'operatore sceglie il file originale, il tipo e l'esito dichiarato. Il gestionale verifica permessi, revisione della sessione e duplicati e conserva i byte originali.
- Playwright ha verificato apertura dalla chat, rifiuto dopo una registrazione concorrente, caricamento multipart, download identico e assenza di doppia registrazione. Dieci test mirati passati. Collaudo locale con risorse esterne disattivate.

### 2026-12-02 — Lex consulta la guida alla firma e apre il controllo Local Signer

- Lex mostra la guida nativa, la versione pubblicata e i collegamenti agli installer per Windows, macOS e Linux. Gli utenti con permesso di lettura utenti possono vedere data, versione ed esito delle diagnosi registrate. Il collegamento di verifica apre il passo Accesso in cui il browser controlla il servizio sul PC.
- Playwright ha confrontato guida e installer con il payload nativo, verificato la lettura di una diagnosi senza PIN e log, e aperto il controllo al passo corretto con risposta locale simulata. Test diagnostica, typecheck e controllo bundle passati. Nessun dispositivo fisico collaudato.

### 2026-12-02 — Lex verifica la firma del documento archiviato

- Lex seleziona un documento del fascicolo per nome esatto o ID e usa le funzioni native per leggere firmatari e certificati o avviare la verifica eIDAS. Verifica che il file letto corrisponda all'impronta archiviata quando disponibile. Le due API native verificano il permesso di lettura e la visibilità della cartella cliente.
- Playwright ha confrontato CAdES e PDF senza firma con l'API nativa, verificato il rifiuto dopo la sostituzione del file e collaudato la visualizzazione dell'esito eIDAS con Trusted List simulate. Passati i test mirati firma, CAdES ed eIDAS. Collaudo locale.

### 2026-12-02 — Lex apre la firma del documento esatto

- Lex seleziona il documento nel fascicolo, mostra impronta e stato della firma e apre la scheda nativa. La scelta «firma esterna» porta al pannello di caricamento. Il caricamento guidato verifica di nuovo l'impronta del documento di partenza e rifiuta una scheda divenuta obsoleta. Permessi e visibilità sono verificati prima di salvare.
- Playwright ha verificato l'avviso su un documento già firmato, il pannello del documento selezionato, il caricamento effettivo di un CAdES sintetico e il rifiuto della vecchia impronta. Test mirati firma, CAdES e rotte di firma remota, typecheck e controllo bundle passati. Collaudo locale senza firma da dispositivo o prestatore reale.

### 2026-12-02 — Lex apre l'attestazione di conformità sul PDF esatto

- Lex apre il modulo nativo sul PDF individuato per nome esatto o ID nel fascicolo. Il modulo applica i permessi del fascicolo e verifica l'impronta del PDF durante l'apertura guidata, l'anteprima e l'applicazione. La scheda di firma riceve l'impronta della versione con attestazione.
- Playwright ha verificato l'apertura del PDF scelto, l'anteprima senza scritture, l'applicazione e il passaggio alla firma, oltre al rifiuto della vecchia impronta. Nove test dell'attestazione, typecheck e controllo bundle passati. Collaudo locale con PDF sintetico.

### 2026-12-02 — Lex converte il PDF del fascicolo in PDF/A-2B

- Lex seleziona il PDF esatto e avvia la conversione nativa dopo conferma monouso. Il gestionale verifica l'originale prima di salvare la nuova versione e conserva i byte precedenti nello storico. I documenti firmati e gli originali acquisiti dal portale restano protetti.
- Playwright con Ghostscript estratto localmente ha verificato una conversione effettiva, la presenza dei marcatori PDF/A-2B nell'output, lo storico byte-identico, il blocco del provvedimento del portale e il rifiuto della conferma riutilizzata. Test nativo di conversione passato. Collaudo locale con il controllo PDF/A del gestionale.

### 2026-12-02 — Lex consulta e scarica le versioni del documento

- Lex mostra la versione corrente e lo storico numerato. Il download controlla il fascicolo, il documento e l'impronta della versione scelta. Le voci storiche prive del file sono segnalate come indisponibili. Le nuove sostituzioni conservano il nome e l'impronta del contenuto nella scheda della versione precedente.
- Playwright ha verificato il download di tre versioni con byte diversi, la selezione per numero, il rifiuto di riferimenti a un altro fascicolo e il rifiuto dopo alterazione dei byte. Verificata anche la decifratura di una versione cifrata sintetica. Dieci test nativi di PDF/A e attestazione passati. Collaudo locale.

### 2026-12-02 — Lex legge e sintetizza la versione indicata del documento

- Lex trascrive la pagina richiesta o produce una sintesi per estratti della versione storica scelta. Il lettore riceve i byte verificati della versione, conserva i riferimenti di pagina e mostra il collegamento al file letto. Un testo illeggibile o una pagina inesistente sono segnalati esplicitamente.
- Playwright con due versioni PDF sintetiche ha verificato che la trascrizione e la sintesi storica riportino le clausole storiche, che la versione corrente riporti le clausole aggiornate e che i due download siano distinti. Quindici test di lettura Lex passati. Collaudo locale.

### 2026-12-02 — Lex rinomina il documento esatto del fascicolo

- Lex mostra il nome attuale e quello proposto e chiama la rinomina nativa dopo conferma monouso. La transazione verifica nome, percorso e impronta correnti e applica i permessi del fascicolo. La nuova denominazione mantiene l'estensione e i byte del file.
- Playwright ha verificato la rinomina, il rifiuto dopo una modifica intermedia, il rifiuto del riuso e quello del cambio di estensione. Tutti i 17 casi mirati sono passati, compresi quelli SQLite e PostgreSQL in un contenitore isolato. Collaudo locale.

### Lex — Ufficio di provenienza del catalogo PolisWeb

- L'importazione documentale PolisWeb conserva il codice ufficio della pratica restituita dal portale. Lex dichiara il riscontro del catalogo solo se coincidono codice ufficio, RG, anno e identificativo del documento. Le righe storiche prive del codice restano consultabili e richiedono un aggiornamento dal portale per confermare la provenienza. Collaudo locale con identificativo e RG identici e codice ufficio discordante. Consultazione in tempo reale da verificare.
- Passati 69 test di cartella cliente e sincronizzazione del registro e 5 test di importazione PolisWeb. Il test server-side di «Espandi tutto» della suite estesa riceve la shell React e l'asserzione fallisce.

### Lex — Rinvio alla verifica aggiornata sul registro

- Il PDF e la sintesi offrono al profilo abilitato il collegamento al comando nativo «Aggiorna dal registro» quando manca il riscontro del catalogo. Il comando esige un solo risultato coerente per RG, anno, ufficio e registro (se disponibile); un mero primo risultato di ricerca non viene più utilizzato. Collaudo con portale simulato che restituisce prima un fascicolo di altra sede, con codice discordante e con risultati ambigui. Passati 70 test mirati. Resta la prova con certificato e registro reali.
- Chromium su dati sintetici ha verificato che il collegamento Lex apre il comando del fascicolo corretto e che la sola apertura non invia la richiesta di sincronizzazione. Confermati PDF originale byte per byte, sintesi con rimandi a due pagine e rifiuto del PDF dell’ufficio errato.

### Lex — Modifica dei metadati dei documenti

- Lex propone la modifica di note, etichette o data sul documento identificato nel fascicolo. La conferma è monouso, vincolata a utente, studio e revisione. Il salvataggio passa dal comando nativo dei metadati con audit e nullo impatto sul file.
- Chromium su dati sintetici ha verificato l’aggiornamento di tutti e tre i campi, la conservazione dei campi non richiesti, il rifiuto della data impossibile, della proposta obsoleta dopo salvataggio nativo e della conferma riutilizzata. Verificati anche i byte originali e 25 test mirati sul repository e riallineamento dei documenti.

### Lex — Consultazione delle informazioni di un documento

- Lex restituisce la scheda del documento individuato tramite fascicolo o cliente e nome o ID. La scheda mostra le note e le etichette visibili, la data, la provenienza e gli eventuali riferimenti del portale, con collegamento all'originale. La lettura non richiede apertura del file e usa le regole di visibilità del lettore del fascicolo.
- Chromium su dati sintetici ha verificato la lettura dopo la modifica nativa, tutte e sette le etichette, la data e la provenienza, il collegamento al documento esatto e l'esclusione di un fascicolo inesistente. Passati 90 test delle suite cartella cliente e sentenze Lex.

### Lex — Consultazione, spostamento e ripristino nel cestino del fascicolo

- Lex mostra il cestino per fascicolo con data, autore, nota e ID del documento, paginazione e collegamento al cestino nativo. Spostamento e ripristino passano dai comandi nativi dopo una conferma monouso vincolata al documento, allo studio e alla revisione.
- Chromium su dati sintetici ha verificato il cestino vuoto e popolato, lo spostamento, il rifiuto della proposta dopo ripristino e nuovo spostamento da interfaccia nativa, il ripristino dal documento selezionato, i byte originali e il rifiuto del riuso. Passati 143 test delle suite fascicoli e cartella cliente. L’eliminazione definitiva resta da collaudare da Lex.

### Lex — Eliminazione definitiva della singola voce del cestino

- Lex passa al comando nativo la revisione esatta della voce già nel cestino, con conferma esplicita monouso. La stessa rotta verifica il permesso di scrittura e la visibilità del fascicolo. Ripristino e nuovo spostamento rendono obsoleta la conferma precedente.
- Chromium su dati sintetici ha verificato che il file permane prima della conferma, che il file e la voce selezionati spariscono dopo la conferma e che un altro file nello stesso cestino rimane disponibile. Il test copre anche il rifiuto della cancellazione di una voce attiva e dei riusi. Passati 143 test delle suite fascicoli e cartella cliente. La verifica su disco riguarda il file corrente della voce.

### Lex — Salvataggio di una copia PDF ruotata

- Il comando identifica il documento nel fascicolo, propone 90, 180 o 270 gradi in senso orario e attende la conferma monouso. La rotta nativa verifica l'impronta dei byte letti prima di salvare una nuova copia. Verifica inoltre la presenza di firma anche quando il solo metadato non la segnala.
- Chromium su dati sintetici ha verificato la rotazione effettiva di 90, 180 e 270 gradi, il testo della pagina, lo scaricamento di un documento distinto, l'originale byte per byte e il rifiuto di CAdES, PDF sostituito dopo la proposta e riuso della conferma. Passati 79 test delle suite strumenti documento e cartella cliente.

### Lex — Archiviazione di un allegato della chat nel fascicolo

- Il browser trattiene il file originale in memoria per gli allegati letti da Lex. Il comando risolve il fascicolo, richiede una scelta esplicita se ci sono più allegati e vincola la conferma all'impronta SHA-256. I byte arrivano al comando nativo di caricamento solo dopo conferma e verifica. Il flusso mantiene la classificazione automatica e la normale elaborazione IUSENTRA all’ingresso.
- Chromium su dati sintetici con due file ha verificato il rifiuto dell'ambiguità, la mancata archiviazione con byte alterati dopo la proposta, lo scaricamento byte per byte del file di testo corretto dal fascicolo richiesto e il rifiuto del riuso. Passati quattro test Python mirati e lo smoke test del widget. Resta la prova con file non leggibili dal parser della chat e con il companion remoto reale.
- Ripetuto il collaudo nel browser simulando una risposta del parser priva dell'indice di caricamento. L'originale è stato associato al solo file con nome e dimensione corrispondenti.

### Lex — Archiviazione di allegati senza testo estraibile

- Il selettore accetta i file anche quando il lettore non estrae testo o non risponde. I file idonei restano nella chat per l'archiviazione, fuori dalle fonti testuali. I caricamenti confermati da Lex conservano i byte originali anche per i PDF, mediante l'opzione di conservazione della rotta nativa. Il limite della chat è di quattro file contemporanei da 12 MB ciascuno.
- Chromium ha verificato PDF valido senza testo, PNG e indisponibilità simulata del lettore, oltre al normale file testuale. Confermati i byte originali, l'esclusione dalle fonti testuali, il rifiuto del file alterato e del riuso della conferma. Passati quattro test Python mirati e lo smoke test del widget. Collaudo locale con dati sintetici.

### Lex — Nuova versione di un documento da allegato della chat

- Lex chiede la conferma di documento, fascicolo e allegato, lega la proposta all'impronta di entrambi i file e usa la sostituzione del repository con storico. Conserva l'ID del documento corrente e rifiuta modifiche intermedie, estensioni diverse e la sostituzione diretta di documenti firmati o acquisiti dal portale o dalla cancelleria.
- Chromium su dati sintetici ha verificato il nuovo file e il precedente nello storico byte per byte, l'ID invariato, il rifiuto della conferma superata dopo una rinomina nativa, il rifiuto del riuso e della sostituzione di un CAdES o di un provvedimento del portale. Verificata anche la normale archiviazione di un PDF senza testo. Passati 143 test delle suite fascicoli e cartella cliente.

### Lex — Ripristino della versione storica di un documento

- Lex verifica l'impronta della versione storica e di quella corrente, propone la versione esatta e usa la sostituzione del repository dopo una conferma monouso. La versione corrente precedente rimane nello storico e l'ID del documento resta invariato. Si applicano i controlli di formato e provenienza della sostituzione.
- Chromium su dati sintetici, anche con allegato già presente nella chat, ha verificato il ripristino della versione 2, la conservazione byte per byte della versione precedente e il rifiuto di numero inesistente, versione già corrente, conferma superata o riutilizzata e file storico alterato dopo la proposta. Passati 143 test delle suite fascicoli e cartella cliente.

### Lex — Apertura del riconoscimento del testo sul documento esatto

- Lex verifica la visibilità del fascicolo e la presenza del documento nell’elenco OCR nativo. Il collegamento apre il pannello nel fascicolo con il documento preselezionato. Se il riferimento non è disponibile il pannello lascia vuota la scelta. Avvio, revisione, esportazione e salvataggio restano nel pannello nativo.
- Chromium ha verificato la preselezione in presenza di più documenti, la lettura di un PDF con testo e il riconoscimento ottico effettivo di una scansione PNG sintetica. In entrambi i casi verificati il download TXT e l’originale byte per byte. Verificato anche il riferimento inesistente. Passati 110 test Python, 27 test JavaScript, typecheck e controllo del bundle pubblicato.

### Lex — Acquisizione da scanner, webcam e fotocamera

- Lex apre il pannello nativo nel fascicolo selezionato. Il comando richiede visibilità del fascicolo e permesso di scrittura. La scelta del dispositivo, l’ordinamento e la rotazione delle pagine, l’anteprima e il salvataggio sono quelli di IUSENTRA.
- Chromium ha verificato apertura senza attivazione automatica della webcam, uno scatto da webcam virtuale e il percorso di scelta dell’immagine della fotocamera. Dopo riordino e rotazione, il salvataggio è rimasto bloccato fino alla conferma. Il PDF scaricato conteneva due pagine nell’ordine atteso, con rotazioni 90 e 0. La richiesta inviata a un altro fascicolo non ha servito il file. Passati 18 test Python, 11 JavaScript, typecheck e controllo bundle. Non eseguita la prova su scanner Windows o fotocamera fisici.

### Lex — Copertine e PDF di fascicolo e faldone cliente

- Lex risolve fascicolo o cliente e restituisce il collegamento al PDF nativo. Sono disponibili copertina e rapporto del fascicolo e copertina e indice del faldone cliente. Il rapporto del singolo fascicolo verifica permesso e visibilità anche all’apertura diretta e non lascia il PDF sul disco temporaneo.
- Chromium su dati sintetici ha verificato apertura o download e contenuto dei quattro PDF, e ha distinto due fascicoli con identico RG e uffici diversi dopo aver rifiutato il riferimento ambiguo. Passati 147 test Python di fascicoli, cartella cliente, copertine ed esportazioni.

### Lex — Esportazione di clienti, fascicoli e scadenziario

- Lex genera i collegamenti nativi CSV e PDF per clienti, fascicoli e scadenze. Applica i filtri espliciti, verifica i riferimenti puntuali e rifiuta i filtri non supportati senza ampliare l’estrazione. Per lo scadenziario PDF e CSV condividono i filtri per fascicolo, tipo, priorità e stato. Le rotte di esportazione verificano il permesso di lettura e la visibilità dei record collegati.
- Chromium su dati sintetici ha verificato sei esportazioni, con download, intestazioni senza cache, filtri applicati e righe incluse ed escluse per ogni elenco. Rifiutato il tipo fascicolo sconosciuto. Passati sei test Python di copertine ed esportazioni.

### Lex — Download dell’agenda e del calendario

- Lex apre gli export nativi Agenda CSV/ICS, Scadenze ICS e Calendario completo ICS. I download autenticati applicano gli stessi filtri per intervallo inclusivo e fascicolo, verificano i permessi di lettura e filtrano le voci collegate a fascicoli o clienti non visibili. Il calendario completo richiede accesso sia all’agenda sia allo scadenziario.
- Chromium su dati sintetici ha verificato quattro download, le esclusioni per altro ufficio e fuori periodo, l'orario UTC dell'udienza e il rifiuto di un intervallo inverso o di data impossibile. Passati i test mirati di agenda, calendario e compatibilità delle rotte React, con una prova saltata dalla suite.

### Lex — Importazione da un allegato ICS della chat

- Lex apre l’importazione di Agenda e, quando è disponibile un ICS identificato nella chat, consegna il file originale alla rotta nativa di anteprima. L’importazione resta soggetta alla selezione e alla conferma nel modulo nativo, che verifica il permesso di scrittura in agenda e il token CSRF. Senza allegato, Lex collega la scelta di file o sorgente nella pagina di importazione.
- Chromium su dati sintetici ha verificato l’anteprima di due appuntamenti senza scrittura, la conferma di un solo evento, l’esclusione di quello deselezionato e la conservazione dell’ora UTC. Durante il collaudo è stato chiuso il banner di Local Signer che copriva il pulsante. Passati 35 test di agenda e sincronizzazione, cinque test React mirati e lo smoke test del widget. Nessuna sorgente di calendario remota è stata consultata.

### Lex — Profili e stato dei calendari dello studio

- Lex mostra sorgenti ICS, calendari collegati, stato e ultimo allineamento, conflitti aperti e sincronizzazioni recenti usando le stesse sorgenti delle Impostazioni. La consultazione richiede la configurazione amministrativa. Il risultato non include URL di sottoscrizione, indirizzi degli account, credenziali, errori grezzi o note dei conflitti. Per profili omonimi Lex chiede l’ID.
- Chromium su dati sintetici ha verificato una sorgente ICS e un calendario dimostrativo omonimi, la selezione puntuale per ID, gli esiti e contatori della sorgente, una sincronizzazione fallita e un conflitto fra due orari. Verificata anche l’assenza del valore di prova inserito in URL, messaggi di errore e note. Passati 15 test Python del calendario. La lettura non ha contattato fornitori esterni.

### Lex — Pausa e riattivazione delle configurazioni calendario

- Lex propone lo stato esplicito del calendario selezionato, da sorgente ICS o da account collegato. L’operazione nativa viene eseguita dopo conferma monouso. Le modifiche di stato sono serializzate e la conferma verifica la revisione della configurazione. Il flusso richiede il permesso di configurazione amministrativa.
- Chromium su dati sintetici ha verificato pausa e riattivazione sui due tipi di profilo omonimi, selezione per ID, assenza di modifiche prima della conferma, rifiuto della conferma dopo una modifica dall’API nativa e del riuso. Lo stato dell’altro calendario è rimasto distinto. Passati 15 test Python del calendario. La prova non ha chiamato fornitori esterni.

### Lex — Sincronizzazione manuale di profilo, calendario e account

- Lex propone e conferma l’allineamento di una sorgente ICS, di un singolo calendario collegato o di tutti i calendari attivi dell’account indicato. Mostra la direzione e l’ambito prima di confermare. Il comando usa i servizi nativi, confronta la revisione della configurazione e mostra i contatori dell’esito senza riportare credenziali, indirizzi di sottoscrizione o errori grezzi. Ogni calendario usa il proprio cursore di lettura.
- Chromium su dati sintetici ha verificato la sorgente ICS simulata, un singolo calendario dimostrativo senza importare il secondo, poi l’account completo che ha importato il secondo senza duplicare il primo. Verificati anche assenza di modifiche prima della conferma e rifiuto della proposta obsoleta e del riuso. Passati 16 test Python del calendario, incluso il caso di regressione dei cursori separati. La prova non ha chiamato fornitori esterni.

### Lex — Risoluzione dei conflitti del calendario

- Lex mostra il confronto e permette di mantenere IUSENTRA, applicare la voce esterna, ignorare il conflitto o chiuderlo dopo verifica manuale. La conferma è monouso e vincolata al conflitto, alla voce attuale e, per la pubblicazione, alle destinazioni registrate. Le voci esterne cancellate o senza data non sono applicabili. La scelta IUSENTRA non pubblica su calendari in pausa o account scollegati.
- Chromium su dati sintetici ha verificato le quattro scelte, l’aggiornamento della voce locale, la pubblicazione su provider dimostrativo, l’assenza di modifiche alle voci per ignora e verifica manuale, e il rifiuto della proposta obsoleta, del riuso e della cancellazione esterna senza data. Passati 17 test Python, inclusa la regressione del calendario in pausa. Nessun fornitore esterno è stato contattato.

### Lex — collegamento delle sorgenti di calendario

- In collaudo Chromium con studio sintetico, Lex ha aperto e portato il focus sul controllo nativo richiesto per Google Calendar, Outlook, Apple iCloud, WebCal e ambiente prova locale. La richiesta generica ha mostrato cinque collegamenti.
- L’apertura dei controlli ha prodotto zero richieste di collegamento. Il pulsante dimostrativo ha eseguito il collegamento effettivo con esito positivo. Le autorizzazioni OAuth e i collegamenti a sorgenti esterne reali restano da verificare.

### Lex — disconnessione account calendario

- Chromium ha verificato che la proposta precede la modifica, che un cambio concorrente invalida la conferma e che una conferma usata viene respinta. L’account selezionato ha perso credenziali locali e sincronizzazione. Un secondo account e il profilo ICS sono rimasti attivi.
- 17 test Python dei calendari superati. Verifica eseguita sullo studio sintetico.

### Lex — rimozione profili calendario WebCal e ICS

- Chromium ha verificato la ricerca per nome e ID, la rimozione dopo conferma del profilo storico selezionato e il mantenimento del calendario collegato omonimo. Una variazione del profilo dopo la proposta e il riutilizzo della conferma sono stati respinti.
- Superati il nuovo collaudo, la ripetizione del flusso di disconnessione account e 17 test Python dei calendari. Ambiente locale con studio sintetico.

### Lex — rigenerazione dei link calendario

- Chromium ha verificato che la proposta lascia validi i link esistenti, una variazione da IUSENTRA invalida la conferma in sospeso e una conferma valida revoca tutti e tre i link precedenti (HTTP 403). I nuovi link per Agenda, Scadenze e Calendario completo hanno restituito file ICS validi.
- La chat ha rimandato alle impostazioni senza riportare il token e ha respinto il riutilizzo della conferma. 17 test Python dei calendari superati. Ambiente locale con studio sintetico.

### Lex — sottoscrizioni calendario e modulo WebCal

- Chromium ha seguito da Lex i tre collegamenti interni per Agenda, Scadenze e Calendario completo. I pulsanti nativi hanno copiato negli appunti il percorso del feed esatto. La chat non ha mostrato il percorso riservato. Il collegamento alla pagina Aggiungi da URL di Google Calendar è raggiungibile da IUSENTRA.
- Dal modulo WebCal aperto da Lex, Chromium ha completato la configurazione di una sorgente simulata e verificato la creazione del profilo e del calendario collegato in sola ricezione. La rete del fornitore e la sottoscrizione in un account Google reale restano da verificare.
- TypeScript, build Vite e corrispondenza del bundle passati.

### Lex — cronologia delle sincronizzazioni dei calendari

- Chromium ha consultato la seconda pagina di uno storico di dieci operazioni per un account disconnesso. Verificati la ricerca per nome e ID account, il filtro per esito e la ricerca per ID sincronizzazione.
- La cronologia ha escluso una voce aggiunta per un altro studio e il testo grezzo dell’errore. Superati 17 test Python del calendario.

### Lex — cronologia dei conflitti calendario

- Chromium ha verificato la lettura dopo la risoluzione e dopo l’archiviazione come ignorato, il filtro per stato, la consultazione per ID e la vista predefinita dei conflitti aperti. La scheda ha mostrato decisione e data di chiusura del conflitto; le note degli snapshot non sono comparse in chat.
- Superati 17 test Python e il collaudo delle quattro scelte di risoluzione con provider dimostrativo.

### Lex — dati dello studio

- Chromium ha confrontato nome, titolare, CAP, email, partita IVA, PEC e IBAN con il payload nativo delle impostazioni dopo il salvataggio in uno studio sintetico. Le richieste specifiche di IBAN e sede hanno mostrato i dati richiesti senza riportare password.
- Passate le suite mirate per impostazioni SdI, AI locale e PEC.

### Lex — modifica dei dati dello studio

- Chromium ha aggiornato il telefono tramite conferma in Lex e verificato i valori persistiti dal servizio nativo. Il salvataggio ha mantenuto gli altri campi. Una modifica da IUSENTRA dopo la proposta ha invalidato la conferma precedente. Il riutilizzo della conferma è stato respinto.
- La validazione nativa respinge un CAP esplicito malformato prima di usare i dati del comune. Il collaudo ha verificato la conservazione del CAP precedente. Passate le suite mirate per impostazioni SdI e PEC.

### Lex — lettura delle impostazioni di fatturazione

- Chromium ha confrontato i valori della risposta con le impostazioni native di uno studio sintetico. Verificati regime RF19, IVA effettiva non applicata, percentuale decimale, termine di zero giorni e metodo di pagamento.
- Verificato il conteggio con una proforma aggiornabile e una già inviata, esclusa. Passate le suite Python sul regime fiscale e sul bridge di fatturazione.

### Lex — modifica delle impostazioni di fatturazione

- Chromium ha verificato il salvataggio dopo conferma delle spese generali, la conservazione di scadenza e metodo di pagamento, il rifiuto di una proposta superata da una modifica nativa e il rifiuto di una conferma riutilizzata.
- Verificati il rifiuto di un’aliquota non ammessa, l’IVA disattivata dal regime RF19 e la sua attivazione esplicita dopo il cambio a RF01. Ripetuto il collaudo di modifica dei dati dello studio.

### Lex — applicazione delle impostazioni di fatturazione alle proforme

- Chromium ha verificato l’anteprima senza scritture, il rifiuto della conferma superata da una modifica della proforma e il rifiuto del riutilizzo. Dopo nuova conferma sono stati applicati regime, pagamento, spese generali e aliquota alla proforma idonea, preservando scadenza e note. La proforma inviata e la fattura sono rimaste invariate.
- Il servizio nativo ora applica anche l’aliquota IVA configurata e usa la revisione del record nel salvataggio SQL. Superati i 26 test mirati e il nuovo test di regressione sull’anteprima superata e sull’aliquota.

### Lex — configurazione PEC ed email ordinaria

- Chromium ha confrontato i parametri PEC, SMTP e IMAP di Lex con quelli salvati nelle impostazioni di uno studio sintetico. La chat ha mostrato la presenza delle password, senza riportarne il valore.
- Verificata l’apertura delle sezioni PEC ed Email, incluso l’accesso al controllo nativo di ricezione PEC. Per la richiesta di verifica dell’invio PEC Lex ha indicato il controllo IUSENTRA che usa Local Signer. In questa prova non sono state aperte connessioni ai fornitori di posta.
- Passati sette test Python mirati per PEC, Local Signer e SdI.

### Lex — verifica delle connessioni di posta

- In Chromium Lex ha invocato i controlli nativi con i parametri salvati: riuscita IMAP PEC, errore IMAP ordinaria, riuscita SMTP Gmail. I trasporti simulati hanno verificato host, porta, autenticazione, STARTTLS dove previsto e timeout IMAP di 15 secondi. Messaggio grezzo e password sono rimasti fuori dalla chat.
- Verificato che l’invio PEC e l’SMTP ordinario demandato a Local Signer richiedono il modulo sul PC e non avviano un trasporto dal server. Otto test Python mirati passati. La prova non ha usato server di posta reali.

### Lex — modifica dei parametri di posta

- Chromium ha verificato la modifica confermata di porta IMAP PEC e nome mittente SMTP, il mantenimento degli altri parametri, il funzionamento dell’autenticazione simulata dopo il salvataggio e il rifiuto della porta fuori intervallo.
- Cambiare la password con il modulo nativo ha invalidato la proposta già aperta in Lex. Verificati anche il rifiuto di riutilizzare una conferma e il collegamento al modulo riservato per impostare la password. Nessuna credenziale mostrata in chat.

### Lex — configurazione della firma e certificato

- Chromium ha confrontato titolare, emittente, scadenza registrata e preavviso con le impostazioni dello studio. Verificati configurazione dello studio come ripiego, selezione del profilo personale, prestatore registrato e apertura del modulo «La mia firma». Identificativo del certificato e utente remoto di prova sono rimasti fuori dalla chat.
- Con PKCS#11 impostato sullo studio, Lex ha indicato il dispositivo e il modulo nativo ha mostrato Local Signer. Il test Python della pagina dismessa è stato aggiornato per verificare il contratto JSON React, mentre Chromium ha verificato il pannello effettivo. Sette test mirati passati. Nessun dispositivo o prestatore reale usato nel collaudo.

### Lex — modifica della firma dello studio

- In Chromium è stato verificato il salvataggio, dopo conferma, del canale dispositivo, della posizione in basso a sinistra e del preavviso di 45 giorni. Prestatore, codice fiscale e scadenza del certificato sono stati mantenuti.
- Un aggiornamento nativo del certificato ha invalidato la conferma in sospeso. Dopo il salvataggio, la conferma già usata e il valore fuori intervallo sono stati respinti. Studio di prova senza dispositivo o prestatore reale.

### Lex — modifica del canale di firma personale

- Chromium ha verificato il passaggio a dispositivo, il ritorno alle impostazioni dello studio e la scelta della firma remota con prestatore e parametri già configurati. La configurazione dello studio è rimasta invariata. Gli identificativi remoti non sono comparsi nella chat.
- Una modifica del profilo in IUSENTRA ha invalidato la proposta in sospeso. Il riutilizzo della conferma è stato respinto. Sette test mirati passati, compresa la verifica dei profili di più utenti. Nessun dispositivo o prestatore reale è stato contattato.

### Lex — orari e preferenze delle automazioni

- Chromium ha verificato lettura e aggiornamento confermato delle preferenze, conservazione dell'orario dell'altra automazione, rifiuto di un orario non valido e rifiuto di conferme superate o riutilizzate. Il pannello Lex ha distinto la preferenza backup dal blocco effettivo della creazione in applicazione.
- Uno scheduler simulato ha ricevuto i trigger con gli orari richiesti e il fuso Europe/Rome anche dopo la ripianificazione. Nessun backup o messaggio è stato avviato nel collaudo.
- Il job WhatsApp attuale verifica la configurazione del canale senza leggere la preferenza registrata di attivazione. La verifica del comportamento operativo è distinta dal salvataggio della preferenza e resta aperta.

### Lex — applicazione operativa della preferenza promemoria WhatsApp

- Il worker ora rilegge configurazione, orario e preferenza dello studio. La pianificazione predefinita controlla gli orari locali Europe/Rome dei singoli studi e mantiene separati archivi e canali. Una pianificazione centrale modificata esplicitamente resta valida e la pausa centrale ferma il job.
- Corretto il passaggio della data dell’appuntamento alla composizione del messaggio. La prenotazione locale della giornata precede il trasporto per prevenire invii duplicati anche quando un tentativo fallisce in parte. Una giornata prenotata non viene ritentata in automatico.
- Verificati tre archivi sintetici con orari e preferenze diversi e il worker reale con backend SQLite e trasporto simulato. Il cambio della preferenza è stato letto senza riavvio. Passati 33 test di promemoria, registro scheduler e backup. Nessun messaggio inviato a un provider reale.

### Lex — archivio, download e integrità backup

- In Chromium Lex ha consultato i due record dello studio sintetico e aperto il download della copia selezionata. Il file scaricato è risultato identico alla copia registrata tramite SHA-256.
- Verificati il controllo positivo, il rifiuto della conferma superata da una modifica del file, la segnalazione della copia alterata dopo una nuova conferma e il rifiuto del riutilizzo. Lo stato nativo ha registrato una copia corrotta. La chat non ha mostrato le impronte del registro.
- Passati 32 test mirati sulle copie di sicurezza, sui permessi e sulle directory. Il collaudo ha usato archivi di prova. Restano da verificare da Lex creazione, ripristino ed eliminazione.

### Lex — creazione copie di sicurezza

- Chromium ha verificato il blocco quando l'applicazione disabilita la creazione, l'anteprima senza scritture, il rifiuto della conferma superata da una copia concorrente e il rifiuto del riutilizzo.
- Dopo conferma sono state create una copia completa di Agenda con nota e una incrementale di Agenda e Clienti. Il limite impostato a una copia ha fatto rimuovere esattamente il numero di copie precedenti indicato nell'anteprima. Tutte le prove hanno usato archivi sintetici.
- Passate le suite mirate su backup, permessi delle rotte e politica di resilienza operativa.

### Lex — ripristino delle copie di sicurezza

- Chromium ha verificato l’estrazione selettiva di Agenda e quella completa in cartella dedicata, confrontando gli hash dei file con quelli del backup. Verificati il mantenimento del file preesistente per impostazione predefinita e la sovrascrittura quando esplicitamente richiesta in conferma.
- Una variazione della cartella e il riutilizzo della conferma hanno bloccato l’operazione. Anche una destinazione che era un collegamento simbolico è stata respinta. Passati 31 test mirati. Il ripristino segue il servizio nativo, che estrae il contenuto della singola copia, incluso il solo contenuto presente nelle copie incrementali.

### Lex — eliminazione delle copie e protezione degli incrementali

- Chromium ha verificato l'eliminazione dal disco e dal registro della copia selezionata dopo conferma. Una modifica del file ha invalidato la proposta e la conferma riutilizzata è stata respinta.
- Una copia incrementale creata dopo la proposta ha bloccato l'eliminazione del backup di base. La rotazione conserva la base delle copie incrementali mantenute e l'anteprima di creazione usa lo stesso calcolo. Con un limite a una copia, il test di regressione ha verificato la conservazione congiunta di base e incrementale.
- Passati 33 test mirati e ripetuto il collaudo Chromium della creazione. Tutte le eliminazioni sono state eseguite su dati sintetici.

### Lex — ricostruzione da copia completa e incrementale

- Chromium ha verificato la ricostruzione nella cartella di ripristino, confrontando gli hash dei file invariati della copia di base e dei file più recenti dell’incrementale. Modificare la base dopo l’anteprima ha invalidato la conferma senza creare la cartella.
- La creazione di un incrementale sceglie una copia completa che copra i componenti richiesti. Il test di regressione ha verificato la ricerca di una base compatibile e il rifiuto di una base alterata prima dell’estrazione. Passati 33 test mirati.
- La ricostruzione sovrappone i file dell’incrementale alla base. Il formato degli archivi non registra le eliminazioni effettuate dopo la copia di base.

### Lex — console Pianificazioni

- Chromium ha aperto il widget Lex direttamente nella console di piattaforma e ha verificato il dettaglio di una pianificazione e la cronologia filtrata. Il test HTTP ha verificato la seconda pagina per ID, il rispetto del ruolo superadmin e l'assenza del messaggio grezzo del worker dalla chat.
- Superati TypeScript, build Vite e verifica di corrispondenza del bundle. In questo collaudo non sono state modificate né avviate pianificazioni.

### Lex — modifica delle pianificazioni

- Chromium ha verificato pausa, modifica dell’orario giornaliero, riattivazione, modalità solo manuale e intervallo di 45 minuti. Uno scheduler APS effettivo, avviato in pausa per il collaudo, ha recepito i trigger senza eseguire il job.
- Una variazione da console e il riutilizzo della conferma hanno bloccato l’operazione. Le pianificazioni protette hanno respinto la modifica. Il passaggio di un job integrato al solo avvio manuale ora sospende il cron. Passati 38 test mirati e un test di regressione dedicato.

### Lex — avvio manuale e stato delle pianificazioni

In un'istanza isolata Chromium ha verificato la conferma prima dell'accodamento, il rifiuto di una proposta superata, il riuso della richiesta aperta, l'esecuzione di un job fittizio e la lettura del suo esito tramite ID. I 40 test delle suite della console e del registro pianificazioni sono passati, compreso il caso di quattro richieste concorrenti deduplicate. La prova non ha usato servizi o dati di produzione.

### Lex — catalogo dei modelli di pianificazione

La chat dell'amministratore di piattaforma legge lo stesso catalogo dei modelli delegati della console. Chromium ha verificato elenco, seconda pagina e lettura dei criteri del modello tramite ID. Il test HTTP ha verificato anche il rifiuto a un amministratore di studio.

### Lex — nuova pianificazione da un modello

Con un account di piattaforma in un'istanza isolata Chromium ha verificato che Lex riconosca il modello autorizzato, mostri la proposta, aspetti la conferma, salvi la pianificazione nel registro nativo e restituisca l'ID. Il caso provato crea una pianificazione manuale in pausa. Un modello interno non creatabile e il riuso della conferma sono stati respinti.

### Lex — diagnostica della console Pianificazioni

Lex legge gli stessi servizi della console per sequenza notturna, presidi, semaforo dei motori e stato dell'archivio legale. In un'istanza isolata Chromium ha aperto tutte e quattro le viste. Le 40 prove HTTP e di registro sono passate, comprese la lettura del dettaglio di un esito notturno sintetico nella prima pagina e la verifica che un amministratore di studio non possa accedere alla diagnostica di piattaforma.

### Lex — scelta dell'ufficio per sentenze con lo stesso R.G.

In Chromium sono stati creati due fascicoli dello stesso cliente sintetico con R.G. 123/2026, uno a Milano e uno a Roma. Lex ha chiesto la sede e ha mostrato entrambe le scelte prima di aprire un PDF. Rispondendo «Tribunale di Milano» ha aperto il PDF originale, confrontato byte per byte, e ha riusato l'ufficio nella sintesi successiva. Selezionando Roma ha bloccato il PDF con intestazione milanese. Sono passati anche i test delle suite archivio cliente e ricerca sentenze. La prova non ha interrogato il registro giudiziario in produzione.

### Lex — sentenza dal fascicolo aperto

Chromium ha verificato l'apertura della sentenza dal fascicolo attivo senza ripetere i dati del cliente, il confronto byte per byte del PDF originale, la sintesi contestuale e il cambio effettivo di documento passando a un secondo fascicolo senza R.G. in scheda. Un identificativo di fascicolo inesistente è stato respinto senza un collegamento al PDF. Le suite mirate di archivio cliente, sentenze, accesso e instradamento sono passate. Collaudo eseguito con fascicoli sintetici e senza interrogare il registro giudiziario.

### Lex — scelta tra più sentenze archiviate

In Chromium due sentenze sintetiche dello stesso fascicolo sono apparse con azioni individuali di apertura e sintesi. La scelta del secondo provvedimento ha restituito il PDF originale, confrontato byte per byte, e la successiva richiesta breve ha mantenuto la scelta. Il pulsante di sintesi del primo provvedimento ha prodotto l'estratto dell'altro dispositivo. Lex ha rifiutato un ID documento inesistente senza aprire un PDF. Passati i 116 test mirati. Il riscontro con il registro giudiziario in produzione non ha fatto parte della prova.

### Lex — registro e subprocedimento nel riscontro PolisWeb

Il riscontro considera il registro esplicitamente restituito quando disponibile, normalizza gli alias conosciuti e richiede gli identificativi di subprocedimento, DFA e fascicolo PST se registrati. I test su risposte simulate hanno distinto pratiche con lo stesso ufficio e R.G. Il salvataggio del catalogo conserva registro e subprocedimento. In Chromium, tra quattro voci di catalogo sintetiche Lex ha offerto solamente l'acquisizione relativa a R.G., registro e subprocedimento corretti. Il collaudo non ha interrogato il servizio giudiziario in produzione.

### Lex — continuità del fascicolo nell'acquisizione mirata PST

Il collegamento di Lex precompila l'acquisizione con documento, fascicolo locale, ufficio, R.G., registro, subprocedimento, DFA e identificativo PST quando disponibili. Il wizard inoltra i parametri di consultazione, filtra i risultati sui sotto-identificativi espliciti e l'importazione mirata ricontrolla i dati del fascicolo locale. Chromium ha verificato il collegamento effettivo e la precompilazione di numero e anno. Sono passati 82 test mirati, il controllo TypeScript e la verifica di corrispondenza del bundle. La prova in browser non ha effettuato lo scarico dal servizio giudiziario in produzione.

### Lex — data e fonte del riscontro per la sentenza

Le risposte con PDF o sintesi distinguono l'ultimo allineamento complessivo del fascicolo dal riscontro sul singolo documento nel catalogo acquisito. La voce documentale espone identificativi di documento e deposito, codice ufficio e data di registrazione della busta quando disponibili. Chromium ha verificato entrambe le schede con dati sintetici sia accanto al PDF sia dopo la richiesta di sintesi. Sono passati 93 test mirati. Il riscontro mostrato proviene dal catalogo salvato durante il collaudo.

### Lex — aggiornamento del fascicolo dal registro

Lex può proporre dalla chat lo stesso aggiornamento usato dal comando nativo. Verifica visibilità del fascicolo, permesso di scrittura, dati di ruolo e canale di accesso; richiede una conferma legata all'identità del fascicolo e riporta l'esito. In Chromium, un trasporto simulato ha verificato l'assenza di consultazioni prima della conferma, il rifiuto della proposta superata, la registrazione dell'allineamento e il rifiuto del riuso. Il percorso assistito resta disponibile ai profili con smart card. La prova non ha interrogato il registro in produzione.

### Lex — verifica PolisWeb in sola lettura

Dalla chat si può interrogare PolisWeb per l'identità di un fascicolo e, se il PDF archiviato ha un identificativo ministeriale, per la voce del documento nel catalogo. Il comando usa lo stesso confronto del registro adottato per l'allineamento e non importa dati né cambia l'ultimo allineamento. Chromium ha verificato l'azione a partire dal PDF e il risultato del fascicolo e del catalogo tramite trasporto simulato. Nell'istanza locale sono state osservate configurazioni PKCS#11 o automatiche senza P12/PEM configurati, quindi non è stato interrogato il registro giudiziario in produzione.

### Lex — percorso di sola consultazione tramite smart card

Quando serve Local Signer, Lex apre la consultazione assistita con fascicolo, R.G., ufficio, registro e identificativo del documento se presenti. La vista chiude il flusso all'anteprima, confronta i riferimenti dei risultati con quelli della richiesta iniziale e segnala le occorrenze del documento nel catalogo. Chromium ha verificato il passaggio dal PDF alla vista, la precompilazione di numero e anno e l'assenza degli step di scarico e importazione. Sono passati 79 test mirati, TypeScript e il controllo del bundle. La prova in browser non ha effettuato autenticazione con un token fisico o consultazione del portale in produzione.

### Lex — procura alle liti dal fascicolo aperto

Il compilatore nativo usa il fascicolo aperto e la sua anagrafica collegata per le richieste contestuali di procura. Chromium ha verificato l'anteprima e il collegamento al modello CIV_PROC_001 con codice fiscale e indirizzo, il rifiuto di un fascicolo inesistente e l'esclusione di un cliente e di un modello estranei passati dal contesto della chat. Le suite mirate di schede e instradamento sono passate. Nell'ulteriore suite del workspace quattro test attendono testo HTML del percorso precedente e ricevono il contenitore React.

### Compilatore atti — collaudo del percorso React

Le quattro prove precedentemente legate all'HTML legacy ora verificano i contratti effettivi della pagina React: modello personalizzato e collegamento al compilatore, catalogo e filtri, scheda con campi guidati e generazione nell'editor. Il test di generazione confronta tutti e sei i campi con l'anteprima, tenendo conto dell'intestazione in maiuscolo. Tutti i sette test del workspace sono passati, compresa l'esportazione RTF di una procura con anagrafica sintetica. Chromium ha verificato catalogo, scheda del precetto e generazione dell'atto di citazione nell'editor.

### Lex — continuità del fascicolo nell'esportazione della procura

Il compilatore verifica la visibilità dell'anagrafica e del fascicolo; per la procura respinge identificativi tra loro discordanti anche quando riceve testo già composto. I selettori espongono i fascicoli e i clienti accessibili. In Chromium la procura del fascicolo aperto ha mantenuto cliente, codice fiscale e indirizzo fino all'RTF; il tentativo con un secondo cliente sintetico è stato rifiutato. Le suite di workspace, schede Lex e instradamento sono passate.

### Lex — scaricamento diretto della bozza di procura

L'anteprima della procura in Lex offre lo scaricamento RTF nativo senza passare dall'editor. Il collegamento trasmette gli identificativi della pratica, risolve nuovamente l'anagrafica, applica i controlli di accesso e coerenza e consegna una bozza senza scrivere nel fascicolo. Chromium ha verificato il clic dalla chat e il contenuto del file, compresi codice fiscale, indirizzo e oggetto del fascicolo sintetico. Passati 44 test mirati e il test Javascript del renderer della chat.

### Lex — salvataggio della procura nell'editor del fascicolo

Dalla chat si può proporre il salvataggio della procura modificabile. Il comando usa il cliente collegato, controlla i permessi e la conformità, vincola la conferma all'impronta del testo e usa il salvataggio nativo del compilatore. Chromium ha verificato che il fascicolo resti senza documenti prima della conferma, che contenga la bozza dopo il salvataggio, che il collegamento apra l'editor e che il riuso della conferma non generi un duplicato. Il collaudo ha usato dati sintetici.

### Lex — riapertura delle bozze di procura

Lex individua le bozze modificabili di procura salvate dal compilatore nel fascicolo accessibile tramite i metadati del modello. L'elenco usa pagine da otto documenti ed esclude documenti firmati, cestinati e caricamenti ordinari. In Chromium una nuova chat ha ritrovato la bozza, riaperto l'editor con lo stesso identificativo e respinto un identificativo sconosciuto. Il conteggio dei documenti è rimasto invariato. Il test di accesso in sola lettura ha verificato l'assenza dell'azione di modifica.

### Lex — redazione dei modelli dal fascicolo aperto

Le richieste di redazione riferite esplicitamente al fascicolo aperto passano al compilatore nativo con il cliente collegato. Lex sceglie il modello dalla richiesta anche se il contesto della chat indica un modello precedente e respinge un cliente nominato che non coincide con quello della pratica. Chromium ha verificato precetto, citazione e procura su un fascicolo sintetico; una richiesta senza fascicolo ha chiesto di aprirlo e una con un altro cliente è stata respinta.

### Lex — salvataggio degli atti del catalogo

Il salvataggio confermato dalla chat usa il codice del modello richiesto e mostra l'anteprima precompilata con i dati del fascicolo. Il codice del modello, il fascicolo, il cliente e l'impronta del testo restano associati alla conferma. Chromium ha creato citazione e precetto come bozze separate nel fascicolo sintetico dopo le rispettive conferme e ha verificato il rifiuto del riuso di una conferma. I controlli del compilatore e il writer dell'editor sono quelli nativi.

### Lex — elenco e riapertura delle bozze del compilatore

Lex elenca le bozze modificabili del compilatore nel fascicolo accessibile, con filtri per modello e per ID documento. Il filtro del modello viene mantenuto tra le pagine. Chromium ha ritrovato due bozze sintetiche di citazione e precetto, verificato un filtro selettivo e riaperto la citazione per ID nell'editor senza creare nuovi documenti. Le suite di schede Lex, flusso atti e instradamento sono passate.

### Lex — scaricamento RTF delle bozze dei modelli

Lo scaricamento diretto dalla chat usa il codice del modello e l'esportatore RTF nativo. Il percorso verifica visibilità dell'anagrafica, corrispondenza con il fascicolo e validità del modello, e non registra il documento nel fascicolo. Chromium ha scaricato direttamente una citazione e un precetto dal fascicolo sintetico e ne ha verificato formato e riferimenti. Passati 46 test mirati e il test del renderer Javascript.

### Lex — scaricamento DOCX delle bozze salvate

La scheda di una bozza del compilatore permette di scaricare il file DOCX corrente tramite il servizio nativo del fascicolo. Chromium ha salvato una modifica mediante l'API dell'editor e ha verificato che il DOCX scaricato da Lex contiene la modifica, coincide byte per byte con l'archivio e mantiene lo stesso ID documento. Passati 81 test Python mirati e il test del renderer Javascript. L'archivio sintetico non disponeva della tabella di audit operativo dei documenti.

### Lex — storico e scaricamento delle versioni delle bozze

L'azione Versioni della bozza apre dalla scheda lo storico del documento e fascicolo selezionati. Le azioni di scaricamento invocano il servizio nativo con l'impronta della specifica versione. In Chromium, il file precedente coincideva byte per byte con l'originale e quello attuale con la copia modificata. Un'impronta errata è stata respinta con HTTP 409. Passati 81 test Python mirati e il test del renderer Javascript, che verifica anche il rifiuto di indirizzi esterni e parametri aggiuntivi.

### Lex — confronto testuale tra versioni archiviate

Dallo storico si confronta una versione precedente con quella attuale e, indicando i due numeri nella domanda, anche due versioni precedenti. Il confronto verifica le impronte delle copie archiviate e mostra le differenze del testo estratto per pagina o unità di lettura, con i link ai file. Chromium ha verificato il confronto fra la bozza originale e quella modificata, la presenza del testo nuovo e dei due link. Passati 81 test mirati e il test del renderer Javascript.

### Lex — ripristino dalla scheda di una versione storica

I profili con scrittura sui fascicoli possono proporre il ripristino dalla scheda della singola versione. Si riusa il flusso di conferma associato alla versione storica, al documento e allo stato corrente. In Chromium il DOCX corrente è rimasto invariato prima della conferma, il ripristino ha riportato il file originale byte per byte, il file sostituito è rimasto scaricabile come versione storica e il secondo invio della conferma è stato respinto. Passati 81 test Python mirati e il test del renderer Javascript.

### Lex — scaricamento, lettura e sintesi dall’inventario del fascicolo

L'inventario nativo permette di scaricare, leggere e sintetizzare i documenti archiviati tramite schede con riferimenti esatti a fascicolo e documento. Il comando accetta il fascicolo attivo e mantiene il filtro e l'ID del fascicolo al cambio pagina. I documenti cestinati sono esclusi. Le voci telematiche da acquisire conservano il percorso già disponibile. In Chromium, con due fascicoli sintetici dello stesso cliente, stesso RG e stesso nome file, l'ufficio giudiziario ha determinato il fascicolo corretto. Verificati il download byte per byte, l'estrazione del testo del PDF, la sintesi e l'accesso dal fascicolo attivo. Passati 106 test mirati, inclusa la paginazione con ID ambiguo rispetto al titolo di un altro fascicolo.

### Lex — continuazione di lettura e sintesi dei documenti

La lettura offre pagine e parti precedenti e successive. Le sintesi per estratti offrono l'intervallo successivo. I comandi conservano gli identificativi esatti di fascicolo, documento ed eventuale versione richiesta. In Chromium sono stati verificati passaggio alla seconda pagina, ritorno alla prima e continuazione della sintesi su un PDF sintetico di due pagine. Passati 106 test mirati e il test aggiuntivo per la navigazione da una pagina priva di testo.

### Lex — lettura e sintesi degli allegati di PEC e posta ordinaria

Dalla scheda di un allegato disponibile in casella si può leggere o sintetizzare il file. I comandi per continuare associano la richiesta alla casella, all'ID del messaggio e all'indice dell'allegato. Chromium ha verificato lettura e avanzamento della sintesi su PDF multipagina nelle due caselle sintetiche, con messaggi dallo stesso oggetto e allegati dallo stesso nome. Lo stato non letto è rimasto invariato. Passati 107 test mirati, inclusa la verifica che un profilo senza accesso non apra la casella.

### Lex — scaricamento originale degli allegati in casella

La scheda degli allegati disponibili e la fonte della lettura e della sintesi offrono il download nativo del file originale. L'interfaccia accetta i percorsi previsti per PEC e posta ordinaria. In Chromium i download dei due PDF erano identici byte per byte ai rispettivi originali MIME e i messaggi sono rimasti non letti. Passati 107 test Python mirati e il test del renderer Javascript.

### Lex — allegati incorporati negli originali EML e nell’audit PEC

Lex usa l'estrattore MIME della casella per consultare gli allegati incorporati. Lettura, navigazione e sintesi mantengono il riferimento all'originale, all'indice dell'allegato e alla sua impronta. In Chromium sono stati verificati lettura e sintesi di un PDF multipagina incorporato in un EML del fascicolo, lettura di un allegato dal MIME di audit PEC e rifiuto di un'impronta diversa. L'originale EML resta accessibile dalla fonte. Passati 107 test Python mirati.

### Lex — apertura e download degli allegati EML del fascicolo

La scheda degli allegati dell'EML del fascicolo apre il PDF originale e scarica il file selezionato. Il servizio applica i permessi di fascicolo e messaggi, verifica accesso al fascicolo, presenza nell'archivio corrente, indice e impronta. Chromium ha verificato la risposta PDF inline, il download con nome e byte originali e il rifiuto HTTP 409 di un'impronta errata. Passati 107 test Python mirati e il test del renderer Javascript.

### Lex — apertura e download degli allegati dell’audit PEC

La scheda degli allegati usa il servizio nativo dell'audit quando il MIME archiviato coincide con l'impronta registrata. In Chromium, anteprima PDF e download hanno restituito il file originale byte per byte. Un'impronta errata è stata respinta e l'allegato testuale è rimasto scaricabile come file anche richiedendo l'anteprima.
Passati 282 test Python, inclusi i controlli dell’audit PEC e dell’isolamento tra studi, e il test del renderer Javascript.

### Lex — ricerca di sentenze incorporate negli EML del fascicolo

Quando manca la sentenza come documento autonomo, Lex verifica gli allegati PDF negli EML correnti del fascicolo, prima di consultare la casella PEC. Il PDF deve riportare nome del cliente, RG, anno e ufficio giudiziario compatibili nell'intestazione. Il contenitore EML non viene trattato come PDF, anche se il suo nome contiene «sentenza». In Chromium, tra tre allegati omonimi, Lex ha escluso quello con altro cliente e quello con altro ufficio, ha restituito il PDF originale byte per byte e ha sintetizzato il dispositivo della seconda pagina. Passati 107 test Python mirati e il test del renderer Javascript.

### Lex — scelta fra sentenze allegate con la stessa identità di fascicolo

Quando emergono più PDF verificati nelle comunicazioni, Lex offre schede con impronta e messaggio d'origine per aprire o sintetizzare fino a otto allegati. La scelta fissa l'impronta e l'ID del fascicolo. Chromium ha verificato che due sentenze omonime con dispositivi differenti producono due schede, che l'apertura restituisce i byte della seconda scelta, che la successiva richiesta breve di sintesi mantiene quella scelta e che un'impronta sconosciuta non ripiega su un altro documento. Passati 107 test Python mirati.

### Lex — ricerca fra EML del fascicolo e casella PEC

Dalla sentenza salvata come PDF autonomo si può cercare anche tra gli allegati delle comunicazioni. Lex consulta gli EML del fascicolo e la casella PEC, riunisce i PDF verificati e mostra una sola voce per impronta. Chromium ha verificato la ricerca avviata dal PDF autonomo, l'unione dei due archivi, la deduplicazione della copia identica e l'apertura e la sintesi di una sentenza differente reperibile nella sola casella PEC. Passati 107 test Python mirati.

### Lex — ricerca diretta delle sentenze allegate per cliente, RG e ufficio

La richiesta delle sentenze allegate è disponibile dalla chat generale per cliente, RG e anno, con verifica dell'ufficio giudiziario. La scelta dell'ufficio mantiene la ricerca negli allegati e la successiva scelta del PDF mantiene l'impronta. Chromium ha verificato due fascicoli con lo stesso cliente e RG in uffici diversi, la selezione di Milano e l'apertura e la sintesi del PDF esatto dalla PEC. Passati 107 test Python mirati.

### Lex — scaricamento delle sentenze originali

Le fonti della sentenza e le schede di selezione degli allegati consentono il download originale tramite i servizi nativi. Chromium ha confrontato byte per byte tre PDF scaricati dalla chat con le rispettive copie originali del fascicolo, dell'EML e della casella PEC. Passati 107 test Python mirati e il test del renderer Javascript.

### Lex — impronta della sentenza nei link alla casella PEC

I link di Lex alla sentenza della casella PEC conservano l'impronta SHA-256 dei byte verificati. Il servizio nativo controlla e serve gli stessi byte. Anche i riferimenti di pagina e il download generati dal lettore conservano l'impronta. In Chromium sono stati verificati anteprima e download corretti, rifiuto HTTP 409 di un'impronta diversa in tre percorsi e disponibilità del download ordinario della casella. Passati 107 test Python mirati e il test del renderer Javascript.

### Lex — scaricamento vincolato alla sentenza del fascicolo

Il download della sentenza da Lex trasmette l'impronta SHA-256 dei byte letti. Il servizio verifica l'accesso al fascicolo, lo stato del documento e la corrispondenza dell'impronta prima di servire il file. Chromium ha verificato il download iniziale e, dopo la sostituzione del PDF sotto lo stesso ID, il rifiuto HTTP 409 dal vecchio link. Il download corrente del gestionale ha restituito la nuova copia. Passati 107 test Python mirati e il test del renderer Javascript.

### Lex — anteprima della sentenza del fascicolo vincolata all’impronta

L'anteprima e il lettore della sentenza verificano l'impronta usata anche dal download. Il lettore la conserva nei link alle singole pagine. In Chromium, anteprima e prima pagina erano accessibili prima della sostituzione del PDF. Dopo la sostituzione sotto lo stesso ID, anteprima, pagina e download da Lex hanno restituito HTTP 409. La copia corrente restava raggiungibile nel gestionale. Passati 107 test Python mirati e il test del renderer Javascript.

### Lex — sintesi del PDF esatto mostrato

Il comando Sintetizza questo PDF conserva fascicolo, documento quando presente e impronta dei byte. Chromium ha verificato la sintesi in un PDF autonomo e in un allegato PEC con esiti diversi. Dopo la sostituzione del PDF autonomo sotto lo stesso ID, il comando già mostrato ha chiesto di riaprire la richiesta invece di sintetizzare la nuova copia. Passati 107 test Python mirati.

### Lex — lettura del dispositivo con collegamento alla pagina

Il comando Mostra il dispositivo apre il testo estratto dalla parte dispositiva e collega la pagina iniziale nel PDF verificato. Il comando conserva l'impronta usata dalla scheda della sentenza. Chromium ha verificato il testo e il riferimento alla seconda pagina per due sentenze con esiti diversi, una del fascicolo e una della PEC. Passati 108 test Python mirati, incluso il dispositivo su due pagine.

### Lex — fatti e motivazione della sentenza con riferimenti al PDF

Lex permette di leggere separatamente fatti, motivazione e dispositivo con la pagina iniziale nel PDF verificato. L'estrattore si ferma all'intestazione della sezione successiva. Chromium ha verificato fatti a pagina 1 e motivazione a pagina 2, oltre alla richiesta diretta con cliente, RG e ufficio giudiziario. Passati 109 test Python mirati, inclusa una motivazione che prosegue sulla pagina successiva e termina prima del dispositivo.

### Lex — procura alle liti per società con denominazioni omonime

La redazione può identificare il cliente con denominazione e partita IVA oppure codice fiscale. I due dati devono coincidere sulla stessa scheda e il campo fiscale viene verificato secondo la formula usata nella domanda. In Chromium, tra due società omonime, Lex ha chiesto di scegliere per il solo nome e ha precompilato sede legale, rappresentante e relativo codice fiscale dopo l'indicazione della partita IVA. Verificati salvataggio della bozza e apertura nell'editor. Passati 81 test del flusso atti e il test aggiuntivo sugli identificativi.

### Lex — scelta di cliente e fascicolo nella redazione

Quando il cliente o il fascicolo è ambiguo, Lex offre scelte dirette nella chat. Il comando usa gli ID selezionati e mantiene il modello. Per il cliente mostra le ultime cifre dell'identificativo fiscale disponibili. Chromium ha verificato la scelta fra due società omonime, l'anteprima con sede e rappresentante corretti e il salvataggio della bozza di procura. Passati 82 test Python mirati, inclusa la scelta del fascicolo di Milano con RG condiviso.

### Lex — continuità del fascicolo nella scelta di una variante

La scelta di un modello alternativo conserva gli ID del cliente e del fascicolo già identificati. Chromium ha aperto il compilatore incorporato dalla scheda della Procura generale alle liti dopo la scelta della società omonima e ha verificato entrambi i riferimenti nella risposta caricata dal compilatore. L'apertura della variante ha lasciato il fascicolo senza nuove bozze. Passati 83 test Python mirati.

### Lex — completamento del rappresentante e aggiornamento della procura

Se manca il rappresentante della società, Lex offre ai profili abilitati il collegamento alla modifica dell'anagrafica e un comando per ricaricare l'anteprima con gli stessi cliente, fascicolo e modello. Chromium ha verificato l'assenza del dato iniziale, l'aggiornamento tramite la rotta nativa, la nuova anteprima con codice fiscale e rappresentante e il salvataggio della bozza nel fascicolo. Passati 83 test Python mirati.

### Lex — aggiornamento del legale rappresentante dalla chat

Il comando sul cliente identificato per ID usa i controlli nativi di scrittura della cartella e il repository dell'anagrafica. La proposta è associata alla revisione, all'utente e allo studio e richiede una conferma monouso. Chromium ha verificato l'anagrafica invariata prima della conferma, il nuovo rappresentante dopo la conferma, il rifiuto del riuso e la successiva compilazione e conservazione della procura con il dato aggiornato. Passati 154 test Python mirati.

### Lex — aggiornamento del rappresentante con denominazione e identificativo fiscale

Il comando accetta denominazione e partita IVA o codice fiscale oltre all'ID cliente. Verifica una corrispondenza univoca e conserva l'ID effettivo nella conferma. Chromium ha verificato il rifiuto di un nome ambiguo e di una combinazione incoerente, poi l'aggiornamento della sola scheda identificata e la compilazione della procura con il dato aggiornato. Passati 154 test mirati e il test aggiuntivo sul profilo senza scrittura.

### Lex — aggiornamento selettivo dei recapiti cliente

La chat offre una conferma monouso per aggiornare PEC, email, telefono o cellulare sulla scheda cliente risolta. Si usa il servizio nativo dei recapiti, passando soltanto il campo richiesto. Chromium ha verificato la selezione mediante denominazione e partita IVA, il mantenimento della PEC iniziale fino alla conferma, il nuovo valore, la conservazione di telefono e sede e il rifiuto di una proposta ormai superata. Passati 155 test Python mirati.

### Lex — aggiornamento selettivo dei recapiti dei soggetti

La conferma dei recapiti si applica anche ai soggetti. Lex verifica al salvataggio permessi, revisione del soggetto ed eventuale ruolo nel fascicolo. Chromium ha aggiornato la PEC della controparte lasciando il telefono e la scheda del testimone invariati. Una proposta successiva è stata respinta dopo l'aggiunta di una seconda controparte al fascicolo. Passati 155 test Python mirati.

### Lex — archiviazione e riattivazione della scheda cliente

Le richieste di archiviazione e riattivazione consentono di confermare la modifica dello stato dalla chat. Lex verifica permesso di scrittura, revisione e corrispondenza della conferma. Chromium ha verificato entrambi i passaggi tra attivo e archiviato, lo stato invariato prima di ogni conferma, il rifiuto del riuso e la conservazione di sede e PEC. Passati 155 test Python mirati.

### Lex — aggiornamento degli indirizzi italiani del cliente

La chat offre una conferma dedicata per sede legale, domicilio o residenza nel formato «Via, civico, CAP Comune (Provincia)». Il salvataggio usa il servizio nativo e la revisione della scheda e mantiene gli altri dati. Chromium ha verificato il rifiuto di un indirizzo incompleto, il salvataggio confermato della sede legale, la conservazione della PEC e la nuova sede nell'anteprima della procura. Passati 155 test Python mirati.

### Lex — indirizzi esteri nell’anagrafica cliente

Gli indirizzi esteri accettano il formato «Via, civico, codice postale, città, paese», con il campo del codice postale vuoto dove non previsto. Il codice alfanumerico e il paese sono registrati nei rispettivi campi nativi. Chromium ha verificato il cambio confermato da sede italiana a sede di Londra e la presenza di codice postale, città e paese nella procura. Passati 156 test Python mirati.

### Lex — indirizzi dei soggetti collegati al fascicolo

Il comando indirizzo accetta un soggetto nominato oppure una parte risolta dal ruolo nel fascicolo. La conferma riapplica la verifica di permessi, revisione e ruolo e cambia soltanto l'indirizzo della scheda soggetto. Chromium ha verificato il salvataggio di un indirizzo estero della controparte, la conservazione della PEC e dei dati del testimone e il rifiuto della proposta dopo l'aggiunta di una seconda controparte. Passati 156 test Python mirati.

### Lex — collegamento confermato di un soggetto al fascicolo

La chat risolve il soggetto e il fascicolo tramite identificativi o riferimenti univoci e mostra il ruolo, il registro generale e l'ufficio giudiziario prima di chiedere conferma. Al salvataggio riapplica la verifica di permessi, studio e identità, registra il legame con il gestore nativo e annota l'operazione nel registro di audit. Chromium ha verificato l'aggiunta del ruolo di controparte alla persona già registrata come testimone, il mantenimento del ruolo preesistente, il rifiuto della conferma già usata e l'assenza di duplicati. Verifica condotta sullo studio di prova. I test mirati sulle schede Lex e sull'anagrafica clienti hanno superato 93 casi.

### Lex — scollegamento confermato di un ruolo

La chat offre una conferma monouso dedicata allo scollegamento e mantiene il collegamento alla scheda nativa. Controlla alla conferma l'ID e la revisione del singolo legame, l'identità di fascicolo e soggetto, i permessi e lo studio. Chromium ha verificato sullo studio di prova lo scollegamento del ruolo di controparte, il mantenimento del ruolo di testimone e la rilettura della scheda soggetto. Il nonce di scollegamento è respinto se presentato come autorizzazione al collegamento. I 93 test mirati includono il rifiuto dopo una modifica concorrente alla nota del legame.

### Lex — creazione confermata di un soggetto

La chat riceve i campi nominati della scheda e mostra i dati prima del salvataggio. Il modulo e Lex usano la stessa preparazione dei campi anagrafici e lo stesso gestore. La conferma è monouso e riesamina permessi, studio e omonimie. Chromium ha verificato nello studio di prova il rifiuto di un cliente già presente, la creazione di un nuovo soggetto con PEC e indirizzo, la rilettura della scheda nativa e il rifiuto del secondo inserimento e del riuso della conferma. Sono passati i test mirati sulle schede Lex, anagrafiche e modelli e il test del renderer del widget.

### Lex — eliminazione confermata di un soggetto

La chat offre una conferma monouso per eliminare una scheda soggetto priva di collegamenti. Verifica permessi, studio, revisione e assenza di collegamenti prima di chiamare il gestore nativo e registrare l'audit. Chromium ha verificato nello studio di prova il rifiuto per un soggetto collegato a un fascicolo, la presenza della scheda di prova fino alla conferma, il successivo 404 della scheda eliminata, l'integrità della scheda del testimone e il rifiuto del riuso della conferma. Sono passati 93 test mirati e il test del renderer del widget.

### Lex — correzione confermata della scheda soggetto

La chat può salvare in un'unica conferma più dati identificativi e professionali, oltre a note e tag. Il gestore nativo riceve i soli campi selezionati e la revisione verificata. Chromium ha controllato nello studio di prova il rifiuto della collisione anagrafica, la modifica di nome e qualifica, la permanenza della PEC e del ruolo di testimone con lo stesso ID e il rifiuto di una seconda proposta ormai obsoleta. Sono passati i 93 test mirati e il test di rendering del widget.

### Lex — elenco filtrato di Soggetti e Parti

La chat consulta le righe del modulo nativo, con ricerca, filtri per tipo, qualifica, fascicolo e completezza, ordinamento e paginazione. I collegamenti dei fascicoli sono filtrati secondo la visibilità dell'utente prima di calcolare conteggi e ricerca. Chromium ha verificato nello studio di prova 13 risultati su due pagine, il passaggio dalla prima alla seconda, la combinazione tra PEC, RG e ufficio giudiziario, il filtro per qualifica e tipo e il caso senza risultati. Sono passati i 93 test mirati e il test del renderer del widget.

### Lex — eliminazione multipla confermata di schede soggetto

La chat riceve gli ID espliciti, presenta le schede e lega la conferma monouso alla selezione e alle revisioni. Nel collaudo Chromium una scheda collegata ha bloccato l'intera selezione, una modifica successiva ha invalidato la proposta e la nuova conferma ha eliminato soltanto i due soggetti selezionati. Un test SQLite con errore forzato sulla seconda cancellazione ha verificato il ripristino della prima e la conservazione di entrambe le schede. Sono passati i test mirati sulle schede Lex, anagrafiche, database e renderer del widget.

### Lex — nuova parte con scheda soggetto e ruolo

La creazione dalla chat può comprendere un fascicolo, un ruolo processuale e la nota del collegamento in una sola conferma. La conferma riapplica i permessi e la verifica dell'identità del fascicolo. Chromium ha verificato il rifiuto dell'ufficio giudiziario errato e il salvataggio della scheda, della PEC, del ruolo di testimone e della relativa nota presso l'ufficio corretto. In SQLite l'assenza del fascicolo al salvataggio ha annullato sia l'inserimento della scheda sia quello della parte. Il collaudo ha usato dati fittizi e 110 test mirati sono passati.

### Lex — nota nel collegamento di un soggetto esistente

Durante l'aggiunta di un ruolo Lex mostra la nota nella scheda di conferma e la salva con il legame, senza inserirla nell'indirizzo del fascicolo. Chromium ha verificato la conservazione del testo e della punteggiatura, la rilettura dalla chat e dal gestore nativo e l'integrità del ruolo preesistente. Sono passati 110 test mirati sullo studio di prova e sui contratti coinvolti.

### Lex — nuova anagrafica cliente e riuso nella procura

La chat offre una conferma monouso per inserire una persona fisica o giuridica. La preparazione dei campi è condivisa con il modulo nativo e convalida i dati prima dell'inserimento. Chromium ha verificato nello studio di prova la creazione e rilettura di una società con sede, PEC, partita IVA e rappresentante, il rifiuto del riuso della conferma e del duplicato, e la generazione della procura usando il rappresentante della nuova scheda. Un test indipendente ha verificato che un tipo documento non valido non lascia una scheda parziale. Sono passati i test mirati sulle anagrafiche, i permessi, gli identificativi, i modelli e il widget.

### Lex — rettifica confermata della scheda cliente

La chat può rettificare più campi con la stessa conferma, mantenendo identificativo della scheda e campi non selezionati. Lex controlla il permesso di scrittura sulla cartella, la revisione e le collisioni fiscali. Chromium ha verificato nello studio di prova la scelta della società omonima esatta mediante partita IVA, il rifiuto della partita IVA già occupata, la rettifica di denominazione e PEC, la conservazione di sede e rappresentante e il riuso della scheda aggiornata nella procura. Una seconda proposta, basata sulla vecchia revisione, è stata respinta. Sono passati i test mirati sulle schede, sui permessi e sul renderer.

### Lex — eliminazione confermata di schede cliente

La chat offre l'eliminazione singola e multipla con conferma monouso. Ogni scheda richiede accesso in scrittura, revisione invariata e verifica dei fascicoli anche archiviati. In SQLite il controllo si ripete nella transazione di cancellazione. Chromium ha verificato l'eliminazione singola, il rifiuto della conferma già usata, l'eliminazione di due schede insieme e la conservazione del cliente con un fascicolo archiviato. Un controllo indipendente su SQLite ha verificato l'annullamento dell'intera selezione quando la seconda scheda ha un fascicolo. Sono passati i test mirati sulle schede, anagrafiche, permessi e renderer.

### Lex — procedimenti nella scheda cliente

La chat può registrare, dopo conferma monouso, numero RG, anno, ufficio giudiziario, data di apertura e descrizione nella scheda selezionata. Il comando di lettura restituisce le annotazioni e i fascicoli collegati che il profilo può consultare. Chromium ha verificato nello studio di prova il salvataggio, il rifiuto di un doppione con lo stesso ufficio, la distinzione di due uffici per RG e anno identici, il rifiuto della conferma riutilizzata e la lettura del fascicolo già collegato. Sono passati i test mirati sulle schede, le anagrafiche, i permessi e il renderer.

### Lex — lettura e aggiornamento delle note del faldone

La chat può leggere le note e sostituire il testo di una sezione dopo conferma. Lex, il salvataggio nativo e l'esportazione leggono il percorso dati dello studio. La scrittura verifica la revisione sotto lock, aggiorna soltanto la sezione specificata e mantiene l'archivio in caso di dati illeggibili. Chromium ha verificato nello studio di prova lo scambio di note con la rotta nativa, il rifiuto di una proposta obsoleta dopo un salvataggio nativo e la conservazione di un'altra sezione. Sono passati i test mirati sulle schede, le anagrafiche, i permessi e il renderer. Resta da controllare sullo studio effettivo se vi siano note storiche rimaste nel vecchio archivio globale, da attribuire allo studio prima del recupero.

### Archivio storico delle note del faldone nell'installazione effettiva

Controllo in sola lettura del servizio attivo sulla porta 8080. Riscontrate zero schede nell'archivio globale configurato e zero schede negli archivi dei due studi. Nessuna nota presente soltanto nell'archivio globale. Il controllo si è limitato a struttura, conteggi e corrispondenze tra chiavi.

### Lex — note nel PDF nativo del faldone

Il generatore tratta i titoli delle sezioni e il testo delle note come testo letterale, mantenendo i ritorni a capo. Chromium ha salvato una nota da Lex, individuato la scheda cliente e scaricato il PDF dall'azione proposta in chat. L'estrazione con pypdf ha verificato entrambe le sezioni, inclusi i caratteri speciali, e l'assenza del testo provvisorio respinto. Sono passati i 93 test mirati sulle schede Lex e sulle anagrafiche.

### Lex — scaricamento ZIP della cartella cliente

Il comando della chat seleziona il cliente per riferimento univoco e apre l'esportazione nativa, con opzione per includere i fascicoli archiviati. Lo ZIP contiene l'anagrafica strutturata, le schede dei fascicoli e i documenti disponibili; l'indice segnala i documenti non recuperabili. I nomi delle voci restano univoci e le letture restano entro i percorsi dello studio. Chromium ha scaricato entrambi gli ZIP nello studio di prova e il controllo del contenuto ha verificato l'anagrafica, la selezione dei fascicoli e i byte esatti, anche per il documento cifrato presente soltanto nello ZIP storico del fascicolo. Sono passati i test mirati sulle schede, le anagrafiche, i permessi e il renderer.

### Lex — inviti del Portale Clienti

La chat consulta gli inviti del cliente, prepara un invito per il fascicolo selezionato e revoca il singolo invito per ID dopo conferma. Usa il repository e il servizio operativi del Portale Clienti. Il link riservato resta nella funzione del pannello autenticato. Chromium ha verificato nello studio di prova il rifiuto dell'ufficio giudiziario errato, l'invito con durata selezionata, la rilettura nel pannello, la revoca e l'invalidazione del link pubblico. Un test SQLite ha verificato il rifiuto della revoca con stato obsoleto e che la lettura delle schede invito esclude le credenziali. Sono passati i test del portale, delle schede Lex e del widget. Sul servizio effettivo è stata controllata soltanto la presenza della configurazione di cifratura.

### Lex — richieste documentali del Portale Clienti

Lex consulta le richieste della pratica associata al fascicolo e, dopo conferma monouso, può usare il servizio nativo per creare una richiesta con titolo, descrizione, scadenza, formati e obbligatorietà. Chromium ha verificato nello studio di prova il rifiuto dell'ufficio giudiziario errato, l'assenza del record prima della conferma, il salvataggio sul fascicolo atteso, la facoltatività e la scadenza, la rilettura nel pannello e in chat e il rifiuto della conferma riutilizzata.

### Lex — documenti ricevuti nel Portale Clienti

Lex elenca i documenti del portale associati alla pratica del fascicolo e offre anteprima PDF, download, lettura paginata e sintesi. Il comando esplicito Portale Clienti convive con l'inventario già presente dei documenti telematici. Chromium ha caricato un PDF fittizio di due pagine da un invito del portale, verificato il documento associato al fascicolo, i byte dell'anteprima, il rifiuto dell'impronta errata, la lettura della seconda pagina e la sintesi dell'intervallo. Sono passati i test mirati del repository, dell'accesso al portale, delle schede Lex e del widget.

### Lex — revisione dei documenti ricevuti nel Portale Clienti

La chat può approvare o respingere un documento per ID e fascicolo, con nota e conferma monouso. La conferma riapplica permessi, funzionalità attiva, corrispondenza della pratica, stato e impronta. Il repository confronta anche la nota precedente durante il salvataggio. Chromium ha verificato nello studio di prova il rifiuto dell'ufficio giudiziario errato, l'invalidazione della proposta dopo una revisione nativa e il salvataggio di approvazione e rifiuto con nota. Un controllo SQLite ha confermato il blocco di una revisione obsoleta anche quando la nota precedente era cambiata nello stesso secondo.

### Lex — storico ed esportazione delle conversazioni del Portale Clienti

Lex legge la conversazione della pratica con paginazione cronologica e offre il download JSON dall'API nativa. L'esportazione usa l'intero storico della pratica, anche oltre il precedente limite di 200 elementi, con controllo della cartella e intestazione che disabilita la cache. Chromium ha verificato nello studio di prova l'accesso alla prima, seconda e ultima pagina, il file con tutti i 201 messaggi fittizi e l'ordine del primo e dell'ultimo record. Sono passati i test mirati sulle schede Lex, sul repository e sull'accesso al portale.

### Lex — invio confermato nella conversazione del Portale Clienti

Lex presenta destinatario, RG, ufficio giudiziario e testo prima di pubblicare il messaggio tramite il servizio nativo. La conferma è monouso e riapplica permessi di scrittura e associazione fra cliente e fascicolo. Chromium ha verificato nello studio di prova il rifiuto dell'ufficio errato, l'assenza del messaggio prima della conferma, il singolo record visibile dal lato cliente e dalla chat dello studio e il rifiuto del riuso della conferma. Sono passati i test mirati sulle schede Lex, sul repository, sull'accesso al portale e sul widget.

### Lex — appuntamenti del Portale Clienti

Lex consulta gli appuntamenti del fascicolo e può proporne uno con conferma esplicita, data, ora, durata e luogo. L'ora viene mostrata a Roma e salvata in UTC. Chromium ha verificato nello studio di prova il rifiuto dell'ufficio errato e di un orario inesistente nel passaggio all'ora legale, la creazione, il rifiuto del riuso della conferma e la rilettura in chat dell'esito confermato dal cliente. Un controllo SQLite ha verificato che la risposta del cliente si applica soltanto agli appuntamenti della pratica del suo invito. Sono passati i test mirati sulle schede Lex, sul repository, sull'accesso al portale e sul widget.

### Lex — impostazioni del Portale Clienti

Lex legge i valori correnti e consente a un amministratore di modificare durata degli inviti, limite di caricamento e preferenze supportate, con conferma monouso. Le preferenze memorizzate sono indicate accanto allo stato delle funzionalità configurate. Chromium ha verificato nello studio di prova il rifiuto di una proposta superata da un salvataggio nativo, l'aggiornamento dei valori scelti, la conservazione del fornitore e dei formati già presenti e la validità effettiva di 21 giorni applicata a un nuovo invito. Sono passati i test mirati sulle schede Lex, sul repository, sull'accesso al portale e sul widget.

### Lex — riepiloghi finali del Portale Clienti

Lex può preparare il riepilogo finale della pratica dopo conferma e consultare quelli già registrati. Il servizio nativo conta documenti, firme, messaggi, consensi e appuntamenti sull'intera pratica. Chromium ha verificato nello studio di prova il rifiuto dell'ufficio errato, l'assenza del riepilogo prima della conferma, il conteggio di tutti i 201 messaggi, la rilettura nel pannello e in chat e il rifiuto della conferma riutilizzata. Sono passati i test mirati sulle schede Lex, sul repository, sull'accesso al portale e sul widget.

### Lex — richieste di firma del Portale Clienti

Lex consulta lo stato delle richieste di firma e può predisporne una dopo conferma per un PDF del portale o un PDF archiviato nel fascicolo. Prima della conferma identifica cliente, fascicolo e documento, verifica l'impronta e valida la scadenza. Chromium ha verificato nello studio di prova entrambe le origini, l'associazione esatta del documento a ogni richiesta, la scadenza, i byte del PDF proveniente dal fascicolo e il rifiuto della conferma duplicata. Sono passati i test mirati sulle schede Lex, sul repository, sull'accesso al portale e sul widget.

### Lex — registrazioni privacy del Portale Clienti

Lex legge le registrazioni della pratica con stato, data e versione e recupera l'informativa e la dichiarazione associate a un ID consenso. È disponibile anche la lettura del testo corrente del portale. Chromium ha verificato nello studio di prova il testo storico e la dichiarazione salvati per una versione di collaudo, la lettura della versione corrente, il controllo dell'ufficio giudiziario e l'associazione al fascicolo selezionato. Sono passati i test mirati sulle schede Lex, sul repository, sulla privacy del portale e sul widget.

### Lex — questionari, risposte e sondaggi del Portale Clienti

Lex elenca i questionari e i sondaggi del fascicolo e mostra le risposte associate al singolo ID questionario. Chromium ha compilato un questionario e inviato un sondaggio dal lato cliente nello studio di prova. La chat ha riletto le due risposte, la valutazione di quattro su cinque e il commento, e ha respinto una ricerca presso l'ufficio giudiziario errato. Sono passati i test mirati sulle schede Lex, sul repository, sull'accesso al portale e sul widget.

### Lex — nuova data e completamento di scadenze

Lex può spostare una scadenza manuale e registrare il completamento con nota dopo conferma monouso. Le conferme verificano studio, utente, permessi, revisione e visibilità del fascicolo. Le scadenze con un calcolo associato aprono il modulo per la revisione del termine. Chromium ha verificato nello studio di prova il salvataggio della nuova data, il rifiuto della proposta di completamento ormai obsoleta, la conservazione della nota precedente e il completamento con una nuova nota. Sono passati i test mirati dello Scadenziario, delle schede Lex e del widget.

### Parità Lex — creazione confermata di scadenze manuali (2026-12-02)

- Dalla chat si può creare una scadenza manuale nello Scadenziario indicando titolo e data, con tipo, fascicolo, responsabile, descrizione e nota facoltativi. L'anteprima mostra il fascicolo, il R.G. e l'ufficio giudiziario prima del salvataggio. La conferma è monouso e ricontrolla permessi, studio, fascicolo e responsabile.
- Chromium in studio sintetico: verificati data inesistente, ufficio errato, assenza di scritture prima della conferma, salvataggio dei campi, mancata duplicazione al riuso della conferma e creazione autonoma. Passati i test mirati dello Scadenziario, delle schede Lex, delle proiezioni calendario e del renderer.
- Evidenza del checkout di collaudo. Il percorso per i termini calcolati richiede una verifica separata.

### Parità Lex — creazione confermata di scadenze calcolate (2026-12-02)

- La chat può creare una scadenza calcolata dalla data o data/ora dell'evento, dal preset o profilo dello Scadenziario e dal fascicolo esatto, con anticipo operativo facoltativo. Condivide il calcolatore e la preparazione dei campi persistenti con il modulo nativo. L'anteprima mostra il termine, la data operativa e il dettaglio del calcolo. La conferma ricalcola e confronta i dati prima di scrivere.
- Chromium in studio sintetico: verificato il preset Appello (termine breve) con evento alle 13:30, fascicolo di Milano e anticipo operativo di tre giorni. Profilo, termine legale, termine operativo e traccia del record salvato coincidono con l'anteprima prodotta dal calcolatore nativo per gli stessi dati. Verificate anche le creazioni manuali già coperte.
- La selezione delle regole locali dell'ufficio e delle relative fonti rimane da verificare separatamente.

### Parità Lex — ufficio e regole locali del termine calcolato (2026-12-02)

- La chat risolve nome e codice dell'ufficio dal repertorio IUSENTRA e li confronta con il fascicolo. La regola locale può includere patrono, giorno e mese, modalità operativa, fonte indicata, data di verifica indicata e impostazione dell'osservanza di ottobre. Identità e parametri sono mostrati in anteprima e ricalcolati alla conferma.
- Chromium nello studio sintetico: al R.G. 345/2026 di Milano è stato rifiutato il Tribunale di Roma. La chiusura fittizia di un giorno ha modificato il termine come nel calcolatore nativo, con identici esito legale, anticipo operativo e persistenza del codice ufficio e del riferimento all'avviso di prova. Passati i test mirati dello Scadenziario, del repertorio uffici e del renderer.
- Il collaudo ha usato il repertorio dell'applicazione e un avviso fittizio. La fonte e la data di verifica inserite sono dichiarate, e la conferma da fonte esterna resta una verifica distinta.

### Parità Lex — eliminazione confermata di scadenze (2026-12-02)

- «Elimina la scadenza ID … del fascicolo RG … presso …» individua una sola voce visibile e mostra titolo, stato, data, ID, fascicolo, R.G. e ufficio in anteprima. La conferma è monouso, verifica di nuovo permessi, revisione e dati del fascicolo e usa l'eliminazione, l'audit e la sincronizzazione nativi.
- Chromium nello studio sintetico: verificati rifiuto del Tribunale di Roma con R.G. del fascicolo milanese, assenza di scritture prima della conferma, rifiuto dell'anteprima precedente dopo il completamento, eliminazione della sola voce completata selezionata e rifiuto del riuso della conferma. Passati i test mirati dello Scadenziario, delle proiezioni calendario e del renderer.

### Parità Lex — modifica confermata dei dati di una scadenza (2026-12-02)

- «Modifica la scadenza ID … del fascicolo RG … presso …; titolo …; descrizione …; note …; tipo …; perentoria sì» mostra valori prima e dopo e applica i soli campi indicati dopo verifica di permessi, revisione e dati del fascicolo. Il titolo manuale usa la provenienza nativa che lo protegge dalla riscrittura automatica.
- Chromium nello studio sintetico: aggiornati cinque campi di una scadenza calcolata preservando evento, profilo, risultato e traccia del calcolo. Verificati anteprima senza scritture, ufficio errato e campi duplicati respinti, conferma monouso. Passati i test mirati dello Scadenziario, delle proiezioni calendario e del renderer.

### Parità Lex — riassegnazione di scadenze (2026-12-02)

- Si possono aggiornare o rimuovere dalla chat il responsabile e il fascicolo di una scadenza manuale. L'anteprima mostra il responsabile e il fascicolo prima e dopo, compresi R.G. e ufficio giudiziario. La conferma ricontrolla la visibilità e l'identità dei fascicoli, il responsabile attivo e la revisione della scadenza. La riassegnazione del fascicolo di un termine calcolato continua a richiedere la revisione del calcolo.
- Chromium nello studio sintetico: verificati il rifiuto della destinazione ambigua con R.G. identico per Milano e Roma, il rifiuto del responsabile inesistente, l'assegnazione al fascicolo di Roma e al responsabile esatto, la successiva rimozione di entrambi e la protezione del termine calcolato. Passati i test mirati dello Scadenziario, delle proiezioni calendario e del renderer.

### Parità Lex — ricalcolo al cambio di fascicolo (2026-12-02)

- Una scadenza con evento origine e profilo nativo registrati può essere spostata da Lex con «fascicolo …; ricalcola sì». Il motore usa il fascicolo e l'ufficio di destinazione e mostra date prima e dopo, regola locale e traccia. Le impostazioni del vecchio ufficio non vengono riusate presso un altro ufficio. Alla conferma Lex verifica di nuovo identità, permessi, revisione ed esito del calcolo. Le fonti documentali e gli appuntamenti associati richiedono una verifica nel modulo.
- Chromium nello studio sintetico: verificati cambio tra fascicoli con R.G. identico presso Milano e Roma, risultati legale e operativo coincidenti con il modulo nativo, rimozione della regola del vecchio ufficio, preservazione dell'evento originale e rifiuto del trasferimento di una scadenza con fonte PEC. Passati i test mirati dello Scadenziario, dei termini a ritroso, delle proiezioni calendario e del renderer.

### Parità Lex — calcolo senza salvataggio e catalogo termini (2026-12-02)

- «Elenca i preset dello Scadenziario» e «Mostra i profili dei termini» leggono i cataloghi nativi. «Calcola un termine dal …; giorni …; computo …» usa il calcolatore semplice. Con «preset …» o «profilo …» il calcolo usa anche il fascicolo, l'ufficio e le regole locali eventualmente indicati. La risposta riporta date e traccia senza avviare flussi di salvataggio.
- Chromium nello studio sintetico: verificati catalogo, computo lavorativo semplice e termine a ritroso con fascicolo di Milano. Data legale e anticipo operativo coincidono con l'endpoint del modulo per gli stessi dati. Passati i test mirati dello Scadenziario, dei termini a ritroso e a mesi, e del renderer.

### Parità Lex — lettura del dettaglio e della fonte delle scadenze (2026-12-02)

- «Mostra la fonte della scadenza ID … del fascicolo RG … presso …» legge identificativi, stato, date, evento origine, nome del documento, passaggio registrato e traccia del calcolo da una singola scadenza visibile. Riusa il collegamento nativo alla fonte PEC o al documento del fascicolo, quando presente.
- Chromium in studio sintetico: verificati il rifiuto dell'ufficio errato prima di mostrare alcun passaggio, la visualizzazione dell'estratto e della traccia, il collegamento alla PEC e l'identità byte per byte del PDF restituito con l'allegato originale nell'archivio PEC di prova. Passati i test mirati dello Scadenziario, delle schede Lex e del renderer.

### Parità Lex — esportazione filtrata dello Scadenziario (2026-12-02)

- «Esporta tutte le scadenze del cliente … dal … al … in CSV, PDF o iCal» applica la stessa selezione della consultazione Lex e usa il generatore nativo del formato richiesto. Il download ricalcola visibilità, cliente, periodo e vista al momento dell'apertura.
- Chromium nello studio sintetico: selezione esatta del cliente omonimo tramite partita IVA e download nei tre formati. Verificato il contenuto dei tre file, incluso il testo estratto dal PDF. Tutti includono solo la scadenza richiesta, escludendo la scadenza fuori periodo e quella senza fascicolo. Passati i test mirati dello Scadenziario, delle API calendario, delle esportazioni e del renderer.

### Parità Lex — completamento multiplo delle scadenze (2026-12-02)

- «Completa le scadenze ID …, ID … del fascicolo RG … presso …; nota …» mostra ogni voce e registra l'intera selezione con una conferma monouso. Disponibilità, fascicolo e revisione sono ricontrollati per tutte le voci. Il repository usa una singola scrittura per il lotto e gli eventi di audit seguono il completamento.
- Chromium nello studio sintetico: verificati ufficio errato, anteprima senza modifiche, rifiuto dell'intera selezione dopo uno spostamento, completamento di entrambe le voci con stessa data/ora, note conservate e riuso della conferma respinto. Test di concorrenza SQLite: un conflitto su una voce annulla anche la scrittura sull'altra. Passati i test mirati dello Scadenziario, delle proiezioni calendario e del renderer.

### Parità Lex — lettura e registrazione dell'esito di udienza (2026-12-02)

- «Registra esito udienza ID … del fascicolo RG … presso …; esito rinvio; rinvio …; termine “…” al … perentorio» mostra udienza, fascicolo, ufficio, esito e seguiti prima della conferma. «Mostra esito udienza ID …» rilegge l'esito, i termini, le note e il rinvio. La conferma ricontrolla preparazione, udienza e fascicolo, e usa il comando transazionale nativo negli studi con adozione SQL o il gestore nativo negli studi ancora sul flusso storico.
- Chromium in studio sintetico sul flusso storico: verificati ufficio errato, anteprima senza modifiche, completamento dell'evento, data del rinvio, creazione del termine e rilettura della nota dalla chat. Test integrato SQL: verificati salvataggio con una revisione, effetti persistiti in Agenda, Scadenziario e fascicolo, e conferma monouso. Passati i test mirati di preparazione, consegna esito e avvio.

### Parità Lex — avvio e riapertura di una preparazione udienza (2026-12-02)

- «Prepara l’udienza del … del fascicolo RG … presso …» individua l'appuntamento per data e ora, oppure tramite ID. L'anteprima mostra il fascicolo, l'ufficio e l'evento. Alla conferma usa il comando nativo SQL ove adottato, altrimenti il gestore storico. Se già esiste una preparazione valida, Lex offre il collegamento al passo corrente. Nel percorso JSON la verifica e la scrittura finale dell'avvio condividono il lock nativo per evitare duplicati.
- Chromium nello studio sintetico: verificati ufficio errato, omonimia di data, risoluzione tramite ora, assenza di scritture prima della conferma, associazione dell'appuntamento corretto, riapertura per ID e singola scheda persistita. Venti test mirati di avvio, runtime, collegamenti Agenda e API passati. La suite separata delle pagine classiche richiede aggiornamento del fixture e verifica del contratto HTML/JSON sugli errori.

### Parità Lex — lettura e aggiornamento dei passi di preparazione udienza (2026-12-02)

- «Mostra preparazione udienza ID …» legge stato dei passi, campi, checklist e verifiche. «Aggiorna preparazione udienza ID …; passo …» permette di aggiornare campi e stato di conferma. La stessa scheda consente di aggiungere un documento, cambiarne lo stato e registrare le verifiche. Il controllo dei dati riusa il comando nativo e la conferma verifica la revisione della preparazione.
- Chromium nello studio sintetico: verificati ufficio errato, tipo cartolare, nota del quadro, verifica note scritte, nuovo documento impostato come pronto, strategia, controllo di partenza e collegamento al passo corrente. Passati i test mirati dei comandi, dei moduli, del runtime e delle API di preparazione.

### Parità Lex — creazione e apertura del verbale della preparazione udienza (2026-12-02)

- «Crea verbale preparazione udienza ID … del fascicolo RG … presso …» mostra il testo salvato e il fascicolo in anteprima. Dopo conferma rilegge la bozza, ricontrolla l'identità e usa la stessa scrittura dell'editor nativo in archivio SQL. «Mostra verbale preparazione udienza ID …» apre o scarica lo stesso DOCX associato.
- Chromium in studio sintetico con scheda di preparazione simulata e documenti in SQL reale: verificati ufficio errato, nessun documento prima della conferma, unico DOCX collegato, download e riscontro delle righe nel DOCX. Test integrato dell'editor: rifiuto della bozza cambiata e riapertura dello stesso documento. Passati i test mirati dell'editor, delle API di preparazione, del runtime e del renderer.

### Parità Lex — elenco, archiviazione ed eliminazione delle preparazioni d'udienza (2026-12-02)

- «Elenca le preparazioni d’udienza [in corso|concluse|archiviate|tutte]» paginato può filtrare il fascicolo mediante ID oppure R.G. e ufficio giudiziario. Le azioni per archiviare ed eliminare chiedono conferma monouso e ricontrollano fascicolo e revisione. Nel flusso SQL usano i comandi nativi del repository.
- Chromium nello studio sintetico: verificati filtro per fascicolo, rifiuto dell'ufficio errato, anteprima senza modifiche, passaggio da in corso ad archiviata e successiva eliminazione della preparazione. Test SQL integrato: archiviazione ed eliminazione della scheda di esito mantenendo i due eventi in Agenda e il termine generato nello Scadenziario. Passati i test mirati delle API, dell'avvio, del runtime, della consegna esito e del renderer.

### Parità Lex — recupero della bozza dal collegamento alla preparazione (2026-12-02)

- Una richiesta inviata tramite modulo classico che incontra conflitto o errore temporaneo mostra i dati inviati in una pagina di recupero. Quando il salvataggio non è confermato, la pagina consente di ripetere l'identico comando con la stessa revisione. Le richieste API continuano a ricevere il contratto JSON.
- Chromium con studio SQLite sintetico e primo salvataggio forzato a errore temporaneo: testo e identificativo recuperati dalla pagina, secondo invio riuscito, una sola revisione persistita. Test mirati verificano anche escaping del testo in conflitto, assenza del pulsante di ripetizione per i rifiuti definitivi e preservazione delle risposte JSON.

### Parità Lex — dettaglio appuntamento e udienza in Agenda (2026-12-02)

- «Mostra i dettagli dell’udienza ID … del fascicolo RG … presso …» legge orario, stato, luogo, promemoria, note e collegamenti del singolo appuntamento visibile. Si può usare il titolo se univoco. Gli eventi chiusi restano consultabili nello storico e il collegamento operativo remoto usa il controllo nativo di Agenda.
- Chromium nello studio sintetico: collaudati titolo ambiguo, ufficio errato, esattezza di orario, luogo, nota e URL verificato, e consultazione di un evento annullato senza apertura del link remoto non verificato. Passati i test mirati di Agenda, fonti, orari e collegamenti della preparazione.

### Parità Lex — spostamento e cambio di stato in Agenda (2026-12-02)

- «Sposta l’appuntamento ID … del fascicolo … al … alle …» e i comandi di stato possono essere confermati dalla chat. Lex ricontrolla fascicolo, permessi, revisione dell'appuntamento e sovrapposizioni al salvataggio, poi riusa gli allineamenti nativi tra Agenda e Scadenziario. Le anteprime mantengono il collegamento al modulo.
- Chromium nello studio sintetico: verificati sovrapposizione respinta, proposta superata dopo cambio di stato, nuovo orario persistito, scadenza d'udienza spostata insieme all'evento e scollegata dopo annullamento. Passati i test mirati di Agenda, concorrenza, fuso orario, proiezioni calendario e schede Lex.

### Parità Lex — creazione confermata di appuntamenti in Agenda (2026-12-02)

- «Crea un appuntamento “…” il … alle … per … minuti» permette di salvare in Agenda con conferma dalla chat. Il fascicolo esatto porta con sé cliente, R.G. e ufficio giudiziario. Si possono indicare anche tipo, luogo, avvocato, promemoria e note. Prima della scrittura Lex ricontrolla identità, permessi, orario e sovrapposizioni.
- Chromium nello studio sintetico: verificati ufficio errato, rifiuto del cliente omonimo con partita IVA diversa, anteprima senza modifiche, persistenza di tutti i campi forniti, conferma monouso e orario occupato respinto. Passati i test mirati di Agenda, collegamento fascicolo, orari e schede Lex.

### Parità Lex — modifica dei campi ed eliminazione di appuntamenti (2026-12-02)

- «Modifica l’appuntamento ID …; titolo …; luogo …; durata …; note …» consente la modifica di titolo, tipo, luogo, durata, avvocato, note e promemoria. Lex mostra prima e dopo e ricontrolla la revisione e le sovrapposizioni se cambia la durata. «Elimina l’appuntamento ID …» richiede il permesso nativo di eliminazione e una conferma monouso. Le scadenze collegate sono trattate come nel modulo Agenda.
- Chromium nello studio sintetico: verificati ufficio errato, aggiornamento dei campi, svuotamento delle note, rifiuto della conferma superata, eliminazione della sola voce selezionata e conservazione della scadenza scollegata e dell'evento omonimo. Passati i test mirati di Agenda, revisioni, concorrenza, proiezioni calendario e schede Lex.

### Parità Lex — riassegnazione dei collegamenti in Agenda (2026-12-02)

- «Modifica l’appuntamento ID …; fascicolo RG … presso …» aggiorna insieme fascicolo, cliente, R.G. e ufficio giudiziario. Il cliente esplicito deve corrispondere al fascicolo. Prima della conferma Lex mostra la nuova associazione e rivalida le identità. Un collegamento a una scadenza o a una preparazione d'udienza richiede la revisione della dipendenza prima del cambio di fascicolo.
- Chromium nello studio sintetico: verificati R.G. ambiguo senza ufficio, rifiuto del cliente omonimo con partita IVA diversa, cambio di fascicolo da Milano a Roma con identico R.G., cliente di destinazione e orario originario conservato. Verificato il rifiuto del trasferimento per l'evento con scadenza collegata. Passati i test mirati di Agenda, collegamenti udienza e schede Lex.

### Parità Lex — controllo trasversale delle destinazioni e guida ai comandi (2026-12-02)

- «Cosa posso fare in …?» mostra esempi di comandi diretti per i moduli censiti, filtrati per permessi, insieme alle operazioni e ai collegamenti del modulo. I flussi già collaudati includono Agenda, preparazione udienza, Scadenziario, ricerca della sentenza e generazione della procura.
- Chromium nello studio sintetico: 70 destinazioni autorizzate, incluse tutte e cinque le voci iniziali e tutte le sezioni richieste. Ogni risultato della ricerca laterale ha trovato la destinazione corrispondente nell'indice Lex. Gli esempi erano visibili su otto destinazioni: due Agenda, due Fascicoli, una Clienti, tre Scadenze e Termini. Il conteggio degli esempi riguarda la guida e non determina la copertura operativa di un modulo.
- Restano da censire e verificare sistematicamente le operazioni interne delle altre destinazioni e i flussi in produzione. Passati undici test di navigazione, TypeScript, build e confronto del bundle pubblicato con le sorgenti.

### Parità Lex — riscontro anagrafico della sentenza archiviata (2026-12-02)

- Accanto alla verifica dell'ufficio e del R.G., Lex confronta le parti riconosciute nell'epigrafe del PDF con il cliente del fascicolo. Se sono identificate entrambe le parti senza il cliente richiesto, oppure l'identificativo esplicito della parte con nome corrispondente è diverso dall'anagrafica, Lex blocca anteprima e sintesi. La risposta distingue il riscontro sul nominativo da quello sull'identificativo.
- Chromium nello studio sintetico: tre sentenze archiviate con medesimi R.G., anno e ufficio giudiziario. Respinti il PDF di un altro cliente e quello con nominativo coincidente e codice fiscale discordante. Per la sentenza coerente verificati il riscontro anagrafico, il PDF originale byte per byte e la sintesi dai passaggi letti. Passati i test mirati di identità, fascicolo cliente e archivio letture. Prova svolta sui documenti locali.

### Parità Lex — riscontro anagrafico delle sentenze ricevute via PEC (2026-12-02)

- I PDF candidati nella casella PEC e negli EML del fascicolo passano entrambi dal confronto dell'epigrafe con l'anagrafica prima di apparire tra le scelte. La selezione per impronta riesegue il controllo, e la scheda indica quando l'identificativo fiscale letto coincide.
- Chromium nello studio sintetico: quattro PDF con stesso cliente per nome, ufficio, R.G. e anno. Per ciascuno dei due archivi è stato escluso il PDF con codice fiscale discordante ed è stato aperto il PDF coerente, identico byte per byte all'originale. Passati i test mirati di identità, archivio, conservazione delle fonti firmate e renderer.

### Parità Lex — evidenze della consultazione PolisWeb (2026-12-02)

- Una consultazione univoca confronta anche le denominazioni complete dell’ufficio quando disponibili. Il test copre una denominazione incompatibile a parità di codice e un identificativo fiscale incompatibile a parità di nominativo. In entrambi i casi si interrompe prima del catalogo.
- Il catalogo riporta l’identificativo ministeriale e l’eventuale coincidenza di numero e anno R.G. della riga, con nome, tipo e data di deposito se restituiti. La prova copre anche un anno discordante a parità di identificativo documento e l’assenza di aggiornamento dell’archivio.
- Verificati 18 test mirati con risposte sintetiche. Il confronto dei byte con il PDF ministeriale e la consultazione autenticata del registro reale restano da collaudare.
- In Chromium, la chat autenticata ha mostrato il riscontro fiscale, la coincidenza di ID documento e R.G., il nome restituito dal catalogo simulato e l’indicazione esplicita sul confronto dei byte. Indice Graphify aggiornato.

### Parità Lex — anteprima della consultazione PolisWeb con smart card (2026-12-02)

- La ricerca assistita esclude una denominazione completa incompatibile anche se coincide il codice ufficio. L’anteprima distingue il semplice riscontro dell’ID documento dalla coincidenza di numero e anno R.G. nei metadati della riga. Mostra nome, tipo e data se esposti e indica che il contenuto del PDF non è stato confrontato.
- Typecheck e build Vite superati, provenienza del bundle verificata per 904 sorgenti e 330 asset. In Chromium, il comando con fascicolo e documento esatti apre il percorso in sola lettura con ufficio, R.G. e ID documento corretti, con profilo PKCS#11 simulato.
- Rimangono da provare l’anteprima dopo la consultazione con Local Signer reale, il confronto anagrafico nel percorso assistito e l’identità del PDF ministeriale. Nessun aggiornamento all’installazione sulla porta 8080.

### Parità Lex — cliente e fonte del catalogo con Local Signer (2026-12-02)

- L’anteprima assistita controlla il fascicolo locale visibile e confronta cliente, ufficio, R.G., registro e identificativi disponibili. Confronta il codice fiscale o la partita IVA solo se l’anagrafica è leggibile dal profilo attivo. Un conflitto fiscale sospende il riscontro della sentenza.
- Il riscontro documentale usa le righe della risposta assistita prima della fusione con il catalogo locale. Una voce presente soltanto nel catalogo aggregato non conferma la consultazione corrente.
- Verificati 22 test mirati, typecheck, bundle e provenienza degli asset. Con sessione autenticata in Chromium e dati sintetici, l’API ha distinto cliente coincidente, omonimo con codice fiscale diverso, ufficio diverso e documento presente soltanto nel catalogo aggregato. Verificata anche l’apertura del wizard dalla chat.
- Restano da verificare la scheda dopo la consultazione con Local Signer reale e il confronto con il PDF ministeriale. Installazione sulla porta 8080 non aggiornata.

### Parità Lex — confronto binario con il PDF ministeriale (2026-12-02)

- Dal comando Lex di verifica di una sentenza con ID ministeriale, il wizard in sola lettura trasmette l’ID documento anche senza modalità di importazione mirata. Verifica che il documento archiviato sia attivo, appartenga al fascicolo visibile e abbia lo stesso ID PolisWeb.
- Con un solo esito di catalogo compatibile, il pulsante richiede l’originale al Local Signer e legge il file locale tramite la route di download protetta di IUSENTRA. Verifica identificativo, modalità originale e intestazione PDF prima di confrontare i byte. Rimangono distinti gli esiti di originali P7M. Il confronto non aggiunge o sostituisce documenti nel fascicolo.
- Chromium con server di collaudo e Local Signer simulato ha percorso il comando nella chat, ricerca e anteprima, scarico e confronto. Verificati PDF identico, file con un byte cambiato e risposta con un altro ID. Passati 22 test mirati, typecheck, build e provenienza del bundle.
- Restano da verificare la consultazione e lo scarico con smart card e PolisWeb reali. Installazione sulla porta 8080 non aggiornata.

### Parità Lex — registrazione manuale in Ore lavorate (2026-12-02)

- Lex registra minuti oppure ore intere con descrizione, data e opzione non fatturabile. Usa la data corrente in Italia quando omessa e l’utente autenticato. Per una voce collegata risolve un solo fascicolo visibile e riusa il cliente associato.
- Chromium con dati sintetici ha registrato dalla chat 75 minuti non fatturabili in un fascicolo esplicito, ha aperto la voce in Ore lavorate e ha rifiutato una data impossibile. Il test JavaScript della chat è passato.
- Passati 21 test timesheet. Tre test delle proposte restituivano 404 perché il caricatore fittizio dichiarava inesistente il fascicolo inserito nel database di collaudo. Il caricatore del test ora legge quel database. L’installazione sulla porta 8080 non è stata aggiornata.

### Parità Lex — conferma stato delle voci Ore lavorate (2026-12-02)

- Dalla chat si può validare, riaprire o annullare una voce identificata univocamente. La proposta è legata a utente, studio e revisione. Alla conferma Lex ricontrolla visibilità e revisione e usa la stessa scrittura del timesheet con audit. Le voci già fatturate sono protette.
- Chromium con dati sintetici ha eseguito validazione, riapertura e annullamento, con stato finale visibile nella pagina nativa. Respinte una conferma riferita alla revisione precedente e la ripetizione di una conferma già usata.
- Passati 40 test timesheet, inclusi quelli di concorrenza SQL, e i test JavaScript della chat. Installazione sulla porta 8080 non aggiornata.

### Parità Lex — conferma e scarto delle proposte Ore lavorate (2026-12-02)

- Lex risolve una proposta visibile per identificativo o descrizione univoca, mostra la decisione e chiede conferma. Il comando ammette correzioni a durata e descrizione e un motivo per lo scarto.
- Chat e pagina usano lo stesso comando transazionale SQL, con verifica dei permessi sul fascicolo, titolarità attribuita all’operatore rilevato e audit. La prova in Chromium con dati sintetici ha verificato l’ambiguità fra due proposte omonime, la conferma da 12 a 20 minuti con descrizione modificata, la voce nella pagina nativa, il rifiuto del riuso e lo scarto con motivo.
- Passati i 40 test timesheet, compresi i test SQL di concorrenza, e i test JavaScript della chat. Installazione sulla porta 8080 non aggiornata.

### Parità Lex — timer operativo Ore lavorate (2026-12-02)

- Lex consulta, avvia, modifica, mette in pausa, riprende o ferma il timer personale tramite i servizi della barra IUSENTRA. Verifica visibilità del fascicolo o del cliente prima di usare un collegamento. Lo scarto richiede una conferma legata all’utente, allo studio e al timer corrente.
- Chromium con dati sintetici ha verificato l’avvio sul fascicolo esplicito, pausa, modifica di descrizione e tipo, ripresa, salvataggio in Ore lavorate e scarto dopo conferma. Stato letto anche dall’API della barra e voce finale visibile nella pagina nativa.
- Passati i test della barra operativa e del timesheet e il test JavaScript della chat. Restano da collaudare gli arresti concorrenti e il recupero se il salvataggio si interrompe tra timer e voce Timesheet. Installazione sulla porta 8080 non aggiornata.

### Parità Lex — arresto atomico del timer su SQL (2026-12-02)

- Arresto, inserimento della voce e collegamento del timer vengono salvati nella stessa transazione dello studio. Arresti ripetuti restituiscono la voce già collegata. Lo scarto è persistito e un arresto successivo non può trasformarlo in una voce. Le altre modifiche SQL aggiornano il singolo timer e rifiutano uno snapshot superato.
- Passati 29 test mirati. Le prove SQLite hanno verificato arresti concorrenti, rollback dopo la scrittura della voce, scarto persistente e recupero di una voce storica senza collegamento, senza duplicarla.
- L’atomicità è verificata su SQLite. Il percorso storico JSON mantiene la persistenza precedente. L’installazione sulla porta 8080 non è stata aggiornata.
- La copia di collaudo può risolvere due archivi SQLite distinti. In questo caso il timer conserva la registrazione in sospeso e la voce ha un identificativo deterministico. Un nuovo arresto recupera la voce dopo un collegamento interrotto. Un test dedicato ha simulato l’interruzione dopo l’inserimento e verificato il recupero con una sola voce.
- Chromium ha inoltre verificato il ciclo della chat e due richieste HTTP di arresto concorrenti per il timer avviato da Lex. Entrambe hanno restituito la stessa voce, poi aperta nella pagina IUSENTRA.

### Parità Lex — recupero del timer negli archivi JSON storici (2026-12-02)

- Timer e voci JSON salvano solo il record modificato dopo rilettura sotto lock, mantenendo le altre voci. L’arresto riusa l’identificativo deterministico e rende recuperabile il collegamento se una delle scritture si interrompe.
- Passati 30 test mirati, inclusi arresti JSON concorrenti, recupero dopo un collegamento interrotto e preservazione di una voce manuale scritta da uno snapshot precedente. Il percorso SQL di salvataggio a più voci mantiene la semantica transazionale.
- Ripetuto il ciclo del timer in Chromium con archivi SQLite di collaudo, inclusi la registrazione e lo scarto dalla chat e due arresti HTTP concorrenti. Il JSON è verificato al livello dei repository. PostgreSQL e l’installazione sulla porta 8080 restano da collaudare.

### Parità Lex — dettaglio e azioni di Priorità dello studio (2026-12-02)

- Lex filtra la coda nativa per fascicolo visibile, area e fascia. Dal risultato apre una priorità esatta e mostra i collegamenti operativi, il fascicolo e i riferimenti disponibili.
- Dalla priorità di scadenza si apre la proposta di completamento già protetta da conferma. La PEC può essere segnata come letta dalla sua scheda usando la stessa funzione della pagina nativa e il controllo della casella in arrivo.
- Chromium con dati sintetici ha verificato il filtro che esclude il termine di domani, il dettaglio, la proposta che lascia aperta la scadenza fino alla conferma, il collegamento alla PEC e la rimozione dalla coda della sola PEC selezionata. Passati 14 test mirati e il test JavaScript della chat.
- Installazione sulla porta 8080 non aggiornata.
- Ripetuta la prova fino alla conferma del termine. Prima del clic la voce era ancora in coda, dopo la conferma la stessa voce scompariva dal quadro nativo.

### Parità Lex — ricerca per tipo e fascicolo (2026-12-02)

- «Cerca nello studio … solo in documenti nel fascicolo ID …» applica i filtri al motore dell’indice prima del limite, sia per la ricerca a testo pieno sia per il ripiego LIKE. La pagina nativa riusa i filtri quando viene aperta dalla chat e consente di rimuovere il fascicolo selezionato. L’API verifica l’accesso al fascicolo.
- Passati cinque test dell’indice, il test JavaScript della chat, typecheck, build e provenienza degli asset. Chromium con due fascicoli sintetici ha verificato l’esclusione del documento estraneo, la riapertura con i filtri e la ricomparsa del documento dopo rimozione del filtro fascicolo.
- Installazione sulla porta 8080 non aggiornata.

### Parità Lex — ricostruzione dell’indice di Ricerca Studio (2026-12-02)

- «Aggiorna l’indice di Ricerca Studio» chiede una conferma monouso legata a utente e studio. Lex e la pagina condividono ricostruzione, blocco e intervallo minimo tra le richieste. Se l’apertura dell’indice fallisce, il blocco viene rilasciato.
- Chromium con dati sintetici ha verificato che il documento manca dall’indice prima della conferma, compare dopo e che l’API nativa rifiuta una ricostruzione immediata con HTTP 429. Verificato anche il rifiuto della ripetizione della conferma.
- Installazione sulla porta 8080 non aggiornata.
- Passati dieci test mirati, inclusa la riapertura del servizio dopo un errore in apertura dell’indice, e il test JavaScript della chat.

### Parità Lex — aggiornamento delle attività di Oggi (2026-12-02)

- Lex espone l’ID attività e consente di accettare, avviare, completare, rinviare, rifiutare o delegare dalla chat. Il rinvio richiede una data futura, il rifiuto può includere una motivazione e la delega richiede un operatore attivo. La conferma è legata a utente, studio e revisione della voce. La scrittura usa lo stesso servizio della pagina e verifica la revisione anche nell’aggiornamento SQL.
- Chromium con dati sintetici ha verificato le sei transizioni nella fonte nativa, il rifiuto di una conferma superata e il rifiuto di agire dopo la delega. Passati 47 test di API, repository e permessi del piano e il test JavaScript della chat.
- Le proposte applicative del piano restano da coprire dalla chat. Installazione sulla porta 8080 non aggiornata.

### Parità Lex — proposte applicative dal piano di Oggi (2026-12-02)

- Dall’ID di un’attività visibile Lex può proporre compito, scadenza, appuntamento o bozza PEC. Usa i controlli di abilitazione della pagina, la conferma legata alla revisione e lo stesso servizio di creazione delle proposte. La bozza resta nella coda di approvazione.
- Chromium con funzioni abilitate nello studio sintetico ha verificato tutte e quattro le proposte. Prima della conferma la coda non cambia. Dopo la conferma compare la proposta con il titolo richiesto. Lo stato dell’attività originale resta invariato.
- Installazione sulla porta 8080 non aggiornata.
- Passati 47 test del piano giornaliero e il test JavaScript della chat.

### Parità Lex — dettaglio e fonti di Oggi (2026-12-02)

- «Dettaglio e fonti» apre l’attività esatta dalla chat, legge motivo, priorità e stato e usa il risolutore delle fonti della pagina Oggi. Le fonti documentali del fascicolo richiedono un documento attivo e visibile. Il PDF esatto apre il visualizzatore interno; per PEC e altre schede è disponibile il collegamento al lettore nativo.
- Chromium con dati sintetici ha verificato l’anteprima PDF identica all’originale, il rifiuto dell’ID assegnato a un altro operatore e il messaggio per un’attività priva di fonti consultabili. Passati 20 test di fonti, serializzazione e autorizzazioni e il test JavaScript della chat.
- Installazione sulla porta 8080 non aggiornata.

### Parità Lex — richiesta e stato dell’aggiornamento di Oggi (2026-12-02)

- «Aggiorna il piano del giorno» usa la stessa coda e lo stesso scheduler della pagina. La ricostruzione completa richiede un profilo amministrativo, come nella pagina. Ogni richiesta espone l’ID per leggere lo stato registrato nello studio.
- Passati 15 test mirati su aggiornamenti e scheduler e il test JavaScript della chat. Il collaudo Chromium ha verificato l’accodamento, lo stesso ID nell’API e lo stato in coda. Il completamento da parte di un worker reale non è stato osservato in questa prova.
- Installazione sulla porta 8080 non aggiornata.
- Prova completa successiva in Chromium. Lex ha accodato il piano di domani e la pagina ha restituito lo stesso ID in stato `queued`. Eseguito il codice nativo del worker su uno studio SQLite isolato, senza attendere la pianificazione periodica. Il job è terminato in stato `done`, con data richiesta e orario di conclusione. La chat ha mostrato «il piano è pronto» e l’API ha restituito lo snapshot della data richiesta in stato `pronto`.

### Parità Lex — copertura delle fonti di Oggi (2026-12-02)

- «Controlla la copertura delle fonti» dalla chat legge lo snapshot del giorno e gli ultimi esiti registrati dalle fonti dello studio. Mostra due campi distinti e, se presente, la data dell’ultima lettura riuscita. Applica i permessi della fonte e omette errori tecnici e filigrane.
- Chromium con dati sintetici ha verificato Agenda disponibile, PEC da aggiornare nello snapshot con ultima lettura in errore, data senza piano e omissione del dettaglio tecnico. Installazione sulla porta 8080 non aggiornata.
- Passati 20 test di serializzazione, fonti e autorizzazioni e il test JavaScript della chat.

### Parità Lex — anteprima del piano di Oggi (2026-12-02)

- «Mostra anteprima» è disponibile quando manca lo snapshot e la data cade nella finestra del modulo Oggi. Lex usa il calcolo nativo in sola lettura, mostra fonti e impegni visibili e indica che l’anteprima non è salvata. Gli identificativi provvisori non offrono azioni destinate alle attività persistenti.
- Chromium con dati sintetici ha verificato la riunione registrata nell’Agenda di domani, il piano ancora non generato dopo l’anteprima e il rifiuto di una data oltre sette giorni. Passati quattro test di anteprima e snapshot e il test JavaScript della chat.
- Installazione sulla porta 8080 non aggiornata.

### Parità Lex — arretrato del piano di Oggi (2026-12-02)

- «Mostra le attività arretrate» apre nella chat la coda personale per la data richiesta, con paginazione nativa e collegamenti al dettaglio e alle fonti. La query verifica assegnazione e visibilità. Il cursore aggiunge l’ID per non perdere attività che condividono priorità e posizione.
- Chromium con dieci attività sintetiche a parità di priorità e posizione ha verificato due pagine con le stesse voci dell’API, senza ripetizioni, e l’esclusione di un altro operatore. Passati tre test mirati, incluso il caso della posizione condivisa, e il test JavaScript della chat.
- Installazione sulla porta 8080 non aggiornata.

### Parità Lex — Coda della Panoramica (2026-12-02)

Lex legge «Da lavorare adesso» dal quadro nativo, conserva l’ordine della coda e apre il dettaglio per ID. Verifica sui registri correnti le voci di Agenda, Scadenziario, PEC e preventivi. Le altre destinazioni restano da integrare. Per una scadenza verificata il dettaglio propone il comando nativo di completamento, soggetto a conferma.

Verifica nel tenant sintetico su porta 18747 con Chromium, confrontando i link e l’ordine con l’API del cruscotto e aprendo un appuntamento per ID. Passati i cinque test di ordinamento della coda nativa, il test del renderer e git diff --check. Installazione su porta 8080 invariata.

### Parità Lex — Schede della Panoramica (2026-12-02)

Lex legge Agenda, PEC, Email ordinarie, Conferimenti mancanti e Fascicoli prioritari dal cruscotto nativo. Conserva l'ordine e i collegamenti originali e consente di selezionare un ID all'interno di una scheda, previa verifica del record e dei permessi.

Verifica Chromium con coda, Agenda, PEC e ID inesistente su tenant sintetico. Superati 13 test Python di Panoramica e coda, il test del renderer e git diff --check. Verifica diretta delle altre tre schede ancora da eseguire.

Completata la verifica diretta in Chromium delle tre schede sul tenant sintetico. Email ordinaria SQL OR33, preventivo accettato senza conferimento e fascicolo con termine prioritario e indice Workspace materializzato restituiscono via chat lo stesso ID e collegamento dell'API nativa. Ripetuti anche i casi Agenda, PEC, coda e ID inesistente. Nessun aggiornamento distribuito su porta 8080.

### Parità Lex — Messaggi dei clienti in Panoramica (2026-12-02)

La scheda usa le voci native e verifica la visibilità attraverso lo stesso storico della pagina Messaggi. Il dettaglio per ID apre il testo integrale in Lex. Verificati in Chromium elenco, collegamento, azione per il testo e omissione di un messaggio collegato a un fascicolo irreperibile. Rieseguite le verifiche delle altre schede integrate. Collaudo su porta 18747.

### Parità Lex — Distribuzione scadenze in Panoramica (2026-12-02)

Lex legge i conteggi e le percentuali delle quattro fasce dal cruscotto nativo, con i permessi di Scadenziario, Fascicoli e accesso globale ai clienti richiesti per consultare i totali dello studio. In Chromium verificata la corrispondenza di ciascuna fascia con il payload nativo, inclusi due valori al 50% e due a zero, su tenant sintetico. Passati i test del renderer e di Panoramica e coda.

### Parità Lex — Riepilogo economico in Panoramica (2026-12-02)

Lex legge Fatturato mese, Incassi mese, Da incassare e Ore lavorate dall'API nativa, applica i permessi dei moduli e segnala le fonti degradate. Chromium ha confrontato tutte le quattro schede con il cruscotto del tenant sintetico, incluso un tempo lavorato di 90 minuti. L'installazione su porta 8080 non è stata aggiornata.

### Parità Lex — Incassi da seguire in Panoramica (2026-12-02)

Lex legge la scheda usando l'ordine nativo e conferma dal registro lo stato aperto, la parcella e la visibilità di cliente e fascicolo. In Chromium verificati dettaglio per ID, descrizione con importo, collegamento alla registrazione incasso e stato invariato dopo l'apertura, su una parcella emessa in un tenant sintetico. La registrazione di un incasso via chat rimane da integrare.

### Parità Lex — Registrazione di un incasso (2026-12-02)

Lex prepara la registrazione per ID parcella, importo, data effettiva e metodo. Dopo la conferma esplicita usa il repository SQL nativo di Prima nota con revisione del saldo e chiave idempotente. Il contesto di conferma lega studio, operatore e documento.

Verificati in Chromium su tenant sintetico con Prima nota adottata e registro incassi preparato: proposta senza scrittura, registrazione di € 40,25, aggiornamento del residuo e ripetizione della stessa conferma con un solo movimento. Installazione su porta 8080 non aggiornata.

### Parità Lex — Movimenti e storno degli incassi (2026-12-02)

Lex elenca i movimenti per ID parcella e prepara lo storno per ID movimento, data e motivo. Usa la stessa revisione e lo stesso comando atomico del registro nativo. Verificati in Chromium su tenant sintetico: consultazione dell'ID, preparazione senza scrittura, storno effettivo con collegamento all'originale, ripristino del residuo, ripetizione idempotente della conferma e rifiuto di un nuovo storno sullo stesso movimento. Installazione su porta 8080 non aggiornata.

### Parità Lex — Saldo della parcella e paginazione incassi (2026-12-02)

Dal dettaglio Incassi da seguire in Panoramica si apre in chat il riepilogo di netto, incassato, residuo e movimenti nativi. Collaudo Chromium con il comando dalla scheda e nove movimenti nel registro, navigando alla seconda pagina. Ripetuti anche registrazione, ripetizione idempotente e storno in Prima nota.

### Parità Lex — Presìdi di notifica in Panoramica (2026-12-02)

Lex usa la scheda nativa dei presìdi aperti, verifica permessi, attivazione del registro e visibilità del fascicolo. Dal dettaglio per ID apre la consultazione dei destinatari e delle prove registrate. In Chromium verificati il collegamento nativo, l'esclusione di un presidio con fascicolo irreperibile e il destinatario nel dettaglio chat. Collaudo su tenant sintetico.

### Parità Lex — Anagrafiche da completare in Panoramica (2026-12-02)

Lex legge la percentuale complessiva, il totale da completare e i conteggi Clienti e Soggetti dall'API nativa. Se una fonte è degradata mostra il dato disponibile e sospende i totali. Verificati in Chromium su tenant sintetico i quattro valori corrispondenti all'API con clienti incompleti e un soggetto incompleto creato dal percorso nativo.

### Parità Lex — Azioni urgenti di oggi in Panoramica (2026-12-02)

Lex legge la scheda nativa Azioni urgenti di oggi e apre le singole voci per ID. Le azioni aggregate richiedono i permessi dei moduli e accesso globale ai clienti. Verificati in Chromium, su tenant sintetico, titolo, testo, collegamento e dettaglio dell'azione aggregata Scadenziario. Le varianti con destinazione Agenda, Impostazioni calendario e Fascicoli restano da collaudare direttamente.

Completata la verifica in Chromium delle azioni native Agenda, Impostazioni calendario, elenco Fascicoli attenzionati e filtro R.G. per pratiche doppie. Il collaudo usa due snapshot sintetici serializzati dal servizio nativo. Aggiunto il collegamento aggregato /fascicoli, che la serializzazione del cruscotto usa al posto del riferimento puntuale della pratica attenzionata.

### Parità Lex — Suggerimenti in Panoramica (2026-12-02)

Lex usa i suggerimenti emessi dal cruscotto e propone il comando di consultazione pertinente quando l'utente dispone dei permessi. Verificati in Chromium ordine e testo dei tre suggerimenti nativi e l'apertura della scheda Anagrafiche da completare a partire dal suggerimento. Collaudo su tenant sintetico.

Dal dettaglio di Conferimenti mancanti Lex apre preventivo e proposta di conferimento per ID esatto. In Chromium verificati il modulo precompilato con l'ID del preventivo accettato e l'assenza di un conferimento registrato dopo la sola apertura della proposta.

Verificato end-to-end in Chromium il salvataggio dal modulo aperto dalla chat. Il conferimento reale nel tenant sintetico conserva l'ID del preventivo esatto, resta senza firma e rimuove correttamente la voce dalla scheda Conferimenti mancanti. Il salvataggio è avvenuto nel modulo nativo.

### Parità Lex — Salvataggio del conferimento in chat (2026-12-02)

Lex propone il salvataggio per ID preventivo, data e avvocato referente. Rilegge la revisione e usa il servizio nativo alla conferma. In Chromium verificati proposta senza salvataggio, persistenza, associazione, assenza di firma e di attestazione dell'informativa, aggiornamento della scheda e recupero ripetendo la stessa conferma. La serializzazione copre le conferme Lex sullo stesso archivio; la concorrenza con salvataggi da altri percorsi non è stata collaudata.

### Parità Lex — Registrazione della firma già apposta in studio (2026-12-02)

Lex prepara la registrazione per ID conferimento e, su conferma esplicita, richiama la procedura nativa con controllo della revisione. In Chromium verificati lo stato prima della conferma, il metodo STUDIO dopo la conferma e la ripetizione senza alterare il conferimento. Collaudo su tenant sintetico con anagrafica incompleta; l'apertura automatica del fascicolo dopo questa conferma non è stata collaudata.

Verificata anche l'apertura automatica con anagrafica sintetica completa. Dopo la conferma in chat, l'API del conferimento riporta il fascicolo del cliente corretto, Lex espone lo stesso collegamento e la pagina risponde correttamente. Ripetendo la conferma, il conferimento conserva lo stesso fascicolo.

L'evento di audit della firma in studio è ora scritto dalla procedura comune a Lex, API e vista nativa. Verificato con Chromium e lo storico del tenant sintetico un unico evento con operatore e ID conferimento corretti dopo conferma e ripetizione.

Dall'esito del salvataggio in Lex si può preparare la registrazione di una firma già apposta sullo stesso conferimento. Il comando usa l'ID del record salvato ed è disponibile anche quando si recupera una conferma ripetuta, finché manca la firma. Verificata in Chromium la transizione con il pulsante, la conferma separata e l'esito nativo.

Verificata in Chromium la revisione della firma: una modifica allo stato del conferimento dal percorso nativo dopo la proposta fa rifiutare la vecchia conferma senza firmare. La nuova proposta registra la firma sulla revisione corrente e produce un solo evento di audit.

### Parità Lex — Accettazione del preventivo in studio (2026-12-02)

Lex usa la procedura nativa, previa verifica di permessi, revisione e conferma esplicita di un'accettazione già espressa. In Chromium verificati il preventivo inviato prima della conferma, il conferimento collegato e in attesa di firma dopo la conferma, e la ripetizione senza nuova registrazione. Il caso con anagrafica incompleta resta da collaudare dalla chat.

Verificata in Chromium anche l'accettazione con anagrafica incompleta. Il preventivo passa ad ACCETTATO, il conferimento resta tra quelli da predisporre e la risposta espone i campi mancanti e il collegamento alla modifica del cliente esatto.

La proposta di accettazione mostra anche totale e stato del preventivo. Quando il gestionale crea il conferimento, Lex verifica il collegamento al preventivo e al cliente e permette di aprire la proposta di registrazione della firma già apposta. Il collaudo Chromium verifica che tale apertura mantenga il nuovo conferimento non firmato fino alla conferma separata.

Verificate in Chromium le formule «Registra l’accettazione in studio del preventivo ID …» e «Annota la firma già apposta del conferimento ID …». Entrambe aprono la proposta direttamente nella chat e richiedono la conferma separata.

Il menu di aiuto di Lex include esempi operativi per Panoramica, Preventivi e Incassi e pagamenti. Gli esempi di scrittura richiedono i permessi di lettura e scrittura del modulo. Verificati il filtro dei permessi, gli URL con barra finale e gli 11 test di navigazione. Modifica nel sorgente frontend del collaudo.

### Parità Lex — Identità delle voci del catalogo PolisWeb (2026-12-02)

Per riscontrare o proporre l'acquisizione di una sentenza, Lex richiede il codice ufficio esplicito sulla voce del catalogo e la corrispondenza del subprocedimento. Verificati codice mancante e discordante, registro discordante e separazione tra procedimento principale e subprocedimento. Passati 15 test PolisWeb e ufficio giudiziario. Il riscontro reale autenticato e il rilascio su porta 8080 restano da verificare.

Verificato anche il flusso Chromium sul catalogo sintetico. A parità di R.G., Lex propone solo l'ID del documento con ufficio, registro e subprocedimento corrispondenti. L'acquisizione conserva codice ufficio e subprocedimento nel collegamento. Se il PDF è ancora da acquisire, la richiesta di sintesi restituisce lo stesso percorso di acquisizione.

Rieseguito in Chromium con PDF sintetici il percorso completo di anteprima e sintesi per cliente, R.G., anno e ufficio, da fascicolo e da PEC. Anteprima, lettore, download e richiesta di sintesi restano legati all'impronta del PDF scelto. Dopo una sostituzione del PDF, i riferimenti obsoleti sono rifiutati e la nuova versione è raggiungibile. Il download coincide byte per byte con l'originale di collaudo.

Il comando PolisWeb dalla scheda della sentenza conserva l'impronta del PDF. In Chromium verificati il riscontro simulato con l'impronta giusta e il rifiuto di un'impronta discordante prima della consultazione. Il percorso assistito propaga l'impronta all'URL di download protetto; la nuova propagazione non è stata collaudata su smart card reale.

Verificata in Chromium la propagazione dell'impronta con una build isolata del frontend e un Local Signer simulato. La stessa SHA-256 compare nel collegamento della chat, nella richiesta al server e nel download del PDF archiviato. Verificati confronto identico byte per byte, divergenza di un byte e risposta con ID documento errato.

Verificata la disponibilità locale per il collaudo reale PolisWeb. Windows non ha riportato un lettore o una smart card presenti, il servizio Smart Card era arrestato e non risultava un listener Local Signer sulla porta 27272. Rieseguito indipendentemente in Chromium il collaudo sintetico della procura: generazione usando l'anagrafica, salvataggio dopo conferma nel fascicolo, riapertura nell'editor e assenza di duplicazione al riuso della conferma.

Rieseguito in Chromium, sul checkout corrente, il collaudo della procura societaria. Due omonime sono distinte per partita IVA e la bozza usa solo sede, legale rappresentante e codice fiscale del soggetto selezionato. Verificati salvataggio confermato nel fascicolo, riapertura e mancata duplicazione al riuso.

### Parità Lex — Dettaglio del Registro attività degli utenti (2026-12-02)

Lex riconosce l'etichetta del menu, mostra gli ID dei record dell'audit nativo e apre i dettagli per ID con permesso audit.leggi. In Chromium verificati il recupero del record nativo di creazione del conferimento con l'operatore corretto, l'apertura dalla scheda e la risposta per un ID inesistente.

Dal Registro attività Lex apre l'esportazione CSV nativa con filtri di operatore, azione e periodo. In Chromium verificati URL filtrato, inclusione dell'intera data finale e contenuto del CSV con l'evento di firma del conferimento corretto ed esclusione dell'evento di creazione.

### Parità Lex — Consultazione del Registro dei trattamenti (2026-12-02)

Lex legge la proiezione nativa del registro con permesso utenti.leggi, lista paginata e dettaglio per ID. In Chromium verificati apertura dall'elenco, corrispondenza di finalità, base giuridica, conservazione e misure di sicurezza, oltre alla gestione di un ID inesistente. La scrittura dalla chat resta da integrare.

Lex ora propone e salva un trattamento con permessi utenti.leggi e admin.configura. Usa il repository nativo, registra l'audit e recupera la voce tramite lo stesso ID ripetendo la conferma. Verificati in Chromium proposta senza scrittura, creazione, conservazione, stato del trasferimento extra UE e ripetizione senza duplicati. Scritture simultanee da percorsi diversi ed eliminazione dalla chat restano da collaudare o integrare.

Il repository dei trattamenti rilegge l'archivio sotto lock prima di creazione, modifica o eliminazione. Verificati due salvataggi su istanze già aperte del registro JSON e il collaudo Chromium con conferma da Lex e invio simultaneo del modulo nativo. Entrambe le voci sono presenti una sola volta. Il lock è condiviso dai processi che usano lo stesso percorso di registro.

Lex elimina un trattamento per ID solo dopo conferma esplicita e controllo della revisione sotto lock. Verificati in Chromium persistenza prima della conferma, eliminazione della sola voce selezionata, ripetizione del comando e rifiuto della vecchia conferma di creazione dopo l'eliminazione via Lex. Verificato a livello repository il rifiuto di una revisione superata.

La conferma Lex di creazione conserva l'esito anche dopo un'eliminazione dal modulo nativo. Verificato in Chromium che ripetere la conferma originale segnala la voce assente e non la ricrea.

L'aiuto dei sottomenu Audit e Registro dei trattamenti espone i comandi collaudati per lettura, dettaglio, esportazione e scrittura. Verificati dal test di navigazione il filtraggio per ruolo, i collegamenti con query e quelli con barra finale. Modifica nel sorgente frontend.

Lex espone il riepilogo nativo del Registro dei trattamenti e filtra l'elenco per stato, trasferimenti extra UE, segnalazioni o misure mancanti. Verificati in Chromium totale, conteggio extra UE, conteggio delle segnalazioni e apertura del filtro extra UE dal riepilogo.

### Parità Lex — Permessi personalizzati (2026-12-02)

Lex legge permessi aggiunti, negati ed effettivi dal servizio Profili. In Chromium verificato sul profilo sintetico che il permesso negato compare nella sezione corretta ed è assente dagli effettivi. La scrittura nativa POST profili ha rifiutato il parametro userId nel collaudo; la personalizzazione di prova è stata predisposta dal repository del tenant sintetico. La scrittura dalla chat resta da integrare.

Corretto il contratto di trasporto Profili: il frontend invia targetUserId per il soggetto da modificare, l'operatore resta quello autenticato e il filtro dei parametri riservati resta attivo. Passati 25 test Profili e collaudo con API autenticata, modifica effettiva del profilo sintetico e rilettura dalla chat. Il clic sul modulo con la nuova build non è stato collaudato.

Verificato in Chromium anche il clic su Salva permessi dal modulo Profili con build frontend isolata. La richiesta invia targetUserId, l'API risponde 200 e il permesso rimosso è assente dagli effettivi nella rilettura nativa del profilo sintetico.

### Modifica puntuale dei permessi da Lex — collaudo isolato 2026-12-02

Chromium ha verificato che la proposta lascia intatta la configurazione, la conferma nega `agenda.scrivi` mantenendo il diniego preesistente su `agenda.elimina` e la ripetizione della stessa conferma viene respinta dopo il cambiamento. La scheda nativa restituisce gli override e il permesso effettivo attesi. Passano i 25 test di `tests/test_profili.py` e il test di rendering JavaScript. Un secondo collaudo Chromium ha verificato la concessione di `fascicoli.scrivi` a un utente Segreteria e il ripristino del profilo base: dopo ogni conferma la scheda nativa mostra il valore effettivo atteso e conserva il diniego preesistente su `agenda.scrivi`. Chromium ha verificato anche che una scrittura completata dal modulo nativo dopo la proposta Lex invalida la conferma in sospeso e conserva integralmente i dati nativi. Resta da verificare la sovrapposizione di due scritture nello stesso intervallo tra lettura e salvataggio.

Il servizio di scrittura Profili ora serializza le richieste della scheda e di Lex per archivio utenti. La conferma confronta la configurazione precedente dopo aver acquisito il lock e prima del salvataggio. I 25 test Profili e il flusso Chromium descritto sopra passano dopo la modifica. Il lock riguarda questo servizio e la prova Chromium esegue le scritture in ordine controllato.

Il test di regressione in `tests/test_profili.py` accavalla due chiamate al servizio sullo stesso utente: il salvataggio nativo si ferma prima della persistenza mentre la conferma Lex raggiunge il lock. La conferma riparte dopo il salvataggio, rileva la configurazione aggiornata e viene respinta. Il diniego nativo persiste e il permesso extra richiesto da Lex non viene assegnato. Passano tutti i 26 test Profili. Il test copre due thread con archivio locale nello stesso processo.

### Parità Lex — Matrice dei ruoli per permesso

Il comando «Quali ruoli hanno il permesso fascicoli.scrivi?» legge la matrice del servizio Profili tramite il permesso utenti.leggi. Chromium ha confrontato il risultato per tutti e sei i ruoli con la risposta del modulo nativo e ha verificato il messaggio per un codice sconosciuto. La risposta indica le autorizzazioni di base del ruolo.

### Parità Lex — Modifica dei trattamenti e aiuto del sottomenu

In Chromium una voce creata dal modulo nativo è stata modificata da Lex per ID con conferma esplicita. Prima della conferma la voce rimaneva uguale. Dopo il salvataggio, l'API del Registro mostrava finalità e stato aggiornati e la base giuridica originale. La ripetizione della conferma è stata respinta grazie al controllo della revisione sotto lock. L'aiuto del sottomenu espone anche riepilogo, filtri per trasferimenti extra UE e voci da completare, e modifica riservata ai profili autorizzati. Passano i test di navigazione per lettura e scrittura.

### Parità Lex — Identificativi del repertorio giudiziario

La ricerca esatta accetta codice ufficio, codice ministeriale o PEC. I test coprono anche i valori parziali e il filtro per tipo. Chromium ha selezionato un codice univoco nella risposta nativa del repertorio, confrontato la scheda Lex e verificato l'esito senza risultati per un codice inesistente. La prova riguarda il repertorio di IUSENTRA e usa un'istanza isolata.

### Parità Lex — Controlli prima del deposito

In Chromium, sulla chat ordinaria di un'istanza isolata, le voci Kit base e PCT civile coincidono con la superficie Checklist nativa e il riepilogo dei blocchi e degli avvisi coincide con la Regia del fascicolo sintetico selezionato. Il test di regressione separato, con esiti controllati, verifica paginazione senza rilancio, filtri per blocchi e avvisi e link limitati ai documenti del fascicolo.

### Parità Lex — Procura societaria dopo cambiamenti in anagrafica

Chromium ha verificato, con dati sintetici e due società omonime, l'indicazione del rappresentante mancante e la rigenerazione dall'anagrafica selezionata. Dopo una proposta di salvataggio, una nuova modifica della sede dal modulo nativo invalida la conferma in sospeso e lascia vuoto il fascicolo. Una nuova proposta salva una sola bozza, apribile nell'editor del fascicolo corretto, e la conferma ripetuta non crea duplicati.

### Parità Lex — Statistiche, CRM e Contratti

Nell'istanza isolata Chromium ha confrontato conteggi, serie mensili, riepilogo, indicatori e quattro esportazioni di Statistiche con le superfici native. Il CSV clienti usa residenza o sede legale secondo il tipo di cliente. Per il CRM sono stati verificati con dati sintetici consultazione, creazione, modifica, cambio stato, controllo conflitti, conversione con recapiti e adeguata verifica. I test CRM coprono le barriere, le decisioni sul conflitto e il controllo della lista UE con fonte simulata.

Nel modulo Contratti, Chromium ha esercitato il catalogo, la creazione, l'anteprima e i DOCX, compilazione, questionario, valutazione su un punto, passaggio di stato, collegamento del documento, eliminazione della sola pratica e consultazione dello storico. I percorsi Lex usano il compilatore e l'archivio nativi. Le prove sono su dati sintetici in istanza isolata.

### Parità Lex — Acquisizione PST e accesso agli atti PDP

- 3 dicembre 2026, copia locale 2.490.29. Il comando di acquisizione PST o PDP per un fascicolo specifico finiva nella risposta generica. Ora il percorso di Lex parte dal fascicolo visibile, verifica il tipo di pratica e apre il wizard PST con R.G., sede e riferimenti ministeriali salvati oppure la scheda Accesso agli atti del fascicolo penale.
- Collegamenti verificati nei sorgenti: `lex/orchestrator_http.py` → `lex/http_acquisizione_assistita.py` → `lex/fascicolo_accesso.py` e archivio dello studio. La scheda PDP riusa la destinazione di `web/services/penale_pdp_panoramica.py`. Il wizard PST legge i parametri in `frontend/src/components/TelematicoSurfacePage.tsx`.
- Prova Chromium con fascicoli di collaudo: PST 123/2026 e PDP 456/2025 aperti dalla rispettiva destinazione Lex, PAT Reggio Calabria 123/2026 e PTT Bari 456/2025 ancora precompilati. Test HTTP `test_lex_apre_acquisizione_pst_e_accesso_atti_pdp_del_fascicolo` con lo stesso R.G. su Palmi e Roma e incompatibilità dei due canali.
- Suite storica PolisWeb: 130 passati e 25 fallimenti su HTML, script inline, modelli Jinja rimossi e nomi dei bundle attesi. Restano da verificare i comportamenti equivalenti sulle schermate React. Riscontro autenticato con il portale ministeriale ancora aperto.

### Parità Lex — Atti PolisWeb con lo stesso nome

- 3 dicembre 2026, copia locale 2.490.29. Il confronto per nome nell’elenco del fascicolo nascondeva un atto da acquisire se esisteva un file omonimo in archivio. Il confronto per nome rimane disponibile per le righe storiche prive di identificativi del portale. Lex mostra anche data e identificativo del deposito, quando disponibili.
- Catena verificata: `GestioneFascicoli.sincronizza_deposito_portale` → `react_fascicoli_bridge._documents` → sezione React Documenti e atti e `lex/http_inventario_documenti.py`. Chromium ha mostrato entrambe le righe con nome identico nel fascicolo. La chat ha mostrato DOC-1 in archivio e DOC-2 da acquisire con deposito BUSTA-DOC-2. Test di regressione `test_lex_inventario_documenti_portale_non_nasconde_atti_omonimi`. Fascicolo e metadati di collaudo, consultazione ministeriale autenticata da completare.
- Il collegamento PST di ogni riga porta anche i riferimenti del fascicolo al wizard. Con ufficio, R.G. e identificativo del documento disponibili, apre l’acquisizione mirata del singolo atto. Test HTTP sul collegamento e tre controlli del backend di importazione mirata passati. La verifica del portale autenticato resta aperta.
- Chromium, copia locale 2.490.29: il collegamento al visualizzatore dell’atto acquisito mostra il suo identificativo ministeriale nell’etichetta. Il download restituisce i byte del file archiviato. Il comando Informazioni del documento apre la scheda di DOC-1 senza usare il nome in comune con DOC-2. Due test HTTP dell’inventario passati.
- Il lettore Lex accetta «Apri il documento ID ministeriale DOC-1 nel fascicolo ID …». Il confronto usa l’identificativo ministeriale esatto tra i documenti archiviati e visibili. Il test copre l’apertura di DOC-1 e l’assenza di un collegamento locale per DOC-2, che è soltanto censito sul portale.
- La ricerca per identificativo ministeriale usa anche le righe censite dal portale quando non trova una copia archiviata. Restituisce la stessa destinazione di acquisizione dell’inventario, con gli identificativi di atto e deposito. Il test distingue una copia archiviata, una voce da acquisire e un ID assente.
- Per una voce da acquisire, il comando delle informazioni mostra ID ministeriale, deposito, data e disponibilità dalla stessa proiezione dell’inventario. I test HTTP verificano la scheda di DOC-2 e confermano che l’originale resta disponibile solo tramite il percorso di acquisizione.
- L’inventario Lex filtra per ID esatto del documento o del deposito prima di applicare la paginazione. La proiezione condivisa recupera l’ID ministeriale della busta anche per le copie archiviate collegate al deposito tramite l’ID interno. Il test copre una busta archiviata, una da acquisire e un prefisso che non coincide con alcun ID.
- La richiesta di una sentenza per cliente, RG e ufficio ora mostra una scheda per ciascuna sentenza censita e ancora da acquisire. Data, deposito e ID ministeriale distinguono gli atti omonimi. Due test passati, compreso il controllo che esclude righe riferite a un diverso RG o prive del riscontro con l’ufficio.
- Dalle schede delle sentenze censite si può aprire il riscontro PolisWeb in sola lettura per l’ID selezionato. Chromium ha aperto il wizard per S-2 con l’identificativo ministeriale e senza riferimento a una copia archiviata. I due test mirati sono passati. L’esito ministeriale autenticato resta da acquisire.
- Quando IUSENTRA dispone del canale PolisWeb server configurato, la scheda della sentenza censita avvia il riscontro in Lex. Il comando esige un ID ministeriale nel catalogo associato a ufficio, RG e registro del fascicolo. Il test con risposta simulata verifica che arrivi al servizio solo l’ID selezionato e che un ID assente non produca una chiamata. Il riscontro ministeriale effettivo resta aperto.
- Il riscontro documentale PST confronta anche l’ID di deposito e la data disponibili in entrambe le fonti. I canali server e Local Signer condividono il controllo. Una discordanza sospende il confronto con il PDF archiviato. Tre test passati con dati simulati, compresa l’anteprima del wizard che sopprime i collegamenti al confronto. TypeScript verificato. Il riscontro ministeriale effettivo resta aperto.
- Prova Chromium con Local Signer simulato e bundle compilato dalla copia locale. La busta discordante mostra il messaggio specifico e il pulsante di confronto è assente. Con la busta coerente il pulsante ricompare e il confronto raggiunge l’esito di uguaglianza byte per byte. Il test esegue un solo scaricamento simulato, nel caso coerente, e non prova l’accesso autenticato al portale.

### Parità Lex — Operazioni di Ore lavorate

- 3 dicembre 2026, copia locale 2.490.29. La guida del menu Ore lavorate espone filtri, registrazione, validazione, annullamento, riapertura, proposte e parcella secondo i permessi. Le schede delle voci permettono di avviare i cambi di stato ammessi e riusano il servizio di conferma con revisione.
- Prova Chromium con studio isolato: registrati 25 minuti non fatturabili dalla chat, trovata la voce con il filtro, aperta la proposta di validazione, letto lo stato APERTO dall’API nativa prima della conferma e VALIDATO dopo. Due test HTTP passati. Il bundle temporaneo è stato rimosso dopo il collaudo.

### Parità Lex — Ricerca di Priorità dello studio

- 3 dicembre 2026, copia locale 2.490.29. La ricerca Lex combina parole, area, periodo e fascicolo prima della paginazione. Il collegamento alla pagina React conserva i filtri. Ricerca e pagina usano gli stessi campi della coda di lavoro e ignorano gli accenti.
- Chromium con studio isolato: «ATTIVITA Rossi» ha restituito una sola scadenza, escludendo una scadenza odierna diversa e una del giorno successivo. La pagina nativa ha mantenuto ricerca, periodo, area e fascicolo mostrando lo stesso risultato. Test Python di accesso e parsing passato, TypeScript verificato e bundle di collaudo rimosso.
- I filtri avanzati di Priorità dello studio sono disponibili in Lex e vengono conservati nel collegamento alla pagina React. Chromium ha verificato ricerca, fascicolo, urgenza, stato, intervallo di date e ordinamento su una coda di collaudo. Test di accesso e parsing passato, TypeScript verificato e bundle di collaudo rimosso.
- Priorità dello studio consente a Lex di preparare il completamento collettivo di tutte le scadenze scadute della ricerca, anche oltre la pagina visibile. La conferma usa il servizio SQL nativo e la revisione delle voci selezionate. In Chromium, dalla seconda pagina, dieci scadenze di collaudo sono rimaste aperte prima della conferma e sono state completate dopo. Una scaduta fuori filtro e una futura sono rimaste aperte. Otto test passati.
- Priorità dello studio presenta le udienze passate come esiti da registrare. La scheda Lex può aprire l’esito quando l’appuntamento è collegato a una sola preparazione del fascicolo. Il completamento singolo da Lex e la chiusura collettiva da Lex o dal gestionale respingono le udienze passate. Chromium ha confermato il percorso senza preparazione collegata, con l’udienza ancora aperta e il rifiuto della chiusura come adempimento. Quindici test mirati passati, compreso il rifiuto atomico di un insieme misto.
- Prova Chromium dalla priorità alla preparazione collegata, con registrazione confermata di un rinvio e di un termine. Nella stessa operazione viene completata la voce dello Scadenziario che riporta lo stesso appuntamento, fascicolo e data. L’udienza collegata è uscita dalla coda degli esiti e una seconda udienza dello stesso giorno è rimasta in coda. Dodici test dell’esito e della preparazione passati.

### Parità Lex — Apertura del risultato in Cerca nello studio

- 3 dicembre 2026, copia locale 2.490.29. Le schede Lex aprono l’elenco nativo conservando testo, categoria e fascicolo, con l’anteprima già impostata sulla voce selezionata. Il collegamento identifica la voce tramite tipo e ID dell’indice.
- Prova Chromium con due clienti che corrispondevano alla ricerca. Aprendo dalla seconda scheda Lex, il filtro Clienti è rimasto attivo e l’anteprima nativa ha mostrato l’ID e il collegamento del secondo risultato. Test HTTP di confronto con l’API nativa superato e bundle di collaudo rimosso.
- Il pulsante Chiedi a Lex dell’anteprima passa gli identificativi della voce selezionata. Per cliente, fascicolo e documento precompila una richiesta di sola lettura quando il campo della chat è vuoto. Chromium ha verificato il secondo risultato Cliente, la richiesta con il suo ID e il ritorno della sua cartella. TypeScript e test JavaScript della chat passati.
- Chiedi a Lex precompila le consultazioni per ID anche da scadenze, appuntamenti, soggetti, preventivi, conferimenti, fatture, pagamenti, comunicazioni, modelli e depositi. I messaggi di casella usano la rotta di origine per distinguere PEC, posta ordinaria e storico invii. Chromium ha verificato l’intero passaggio per una scadenza e un appuntamento selezionati nell’indice. TypeScript verificato e bundle di collaudo rimosso.
- Il filtro Agenda della Ricerca Studio raggruppa appuntamenti e udienze nella pagina React e in Lex. Il filtro Comunicazioni usa lo stesso elenco di tipi sui due percorsi e comprende messaggi, PEC e posta ordinaria. In Chromium il filtro Agenda ha restituito un appuntamento e un’udienza, escludendo una scadenza con la stessa parola chiave. Due test API e TypeScript passati.
- L’anteprima di Ricerca Studio distingue PEC e posta ordinaria. In Chromium, il filtro Comunicazioni ha restituito due messaggi di collaudo con oggetto identico. Il pulsante Chiedi a Lex ha predisposto una richiesta per la casella e l’ID corretti e la chat ha mostrato i due testi distinti. TypeScript verificato e bundle di prova rimosso.

### Parità Lex — Filtri di Agenda

- Lex accetta testo, stato, priorità, fascicolo e responsabile per consultare gli appuntamenti. Il collegamento ad Agenda riapre i filtri avanzati e conserva i criteri nella pagina React.
- Chromium, su uno studio isolato con due appuntamenti nello stesso giorno che corrispondevano alla parola chiave, ha verificato la selezione del solo appuntamento associato al fascicolo richiesto. Aprendo Agenda dalla chat, testo, stato, priorità, fascicolo e giorno sono rimasti attivi e la pagina ha mostrato una sola attività. Test mirato degli appuntamenti, controllo TypeScript e controllo diff passati.

### Parità Lex — Controllo delle anagrafiche selezionate

- «Chiedi controllo a Lex» nell’elenco clienti precompila la consultazione con gli ID della selezione visibile. Lex usa gli stessi dati e permessi dell’elenco e mostra campi mancanti, recapiti assenti, consenso da verificare e documento di identità scaduto.
- Chromium su uno studio isolato con due clienti ha verificato che selezionandone uno la chat riceve il suo ID e mostra soltanto la sua anagrafica con l’indicazione dei recapiti assenti. Il test Python ha verificato anche una selezione mista, con due clienti condivisi e uno riservato escluso. TypeScript verificato.

### Parità Lex — Filtri dell’elenco anagrafico

- La consultazione Lex combina ricerca, stato, tipo, referente, ordinamento e filtri di qualità. Distingue i campi mancanti dalle altre verifiche e include il filtro per clienti con procedimenti. I collegamenti da Lex applicano i filtri nella pagina React e il collegamento Archivio clienti inizializza lo stato Archiviato.
- Chromium su uno studio isolato ha verificato che la chat e il collegamento alla pagina anagrafica restituiscono lo stesso cliente con ricerca, referente, stato attivo, persona fisica, ordinamento per completezza e filtri di verifica e recapiti assenti. Il test Python ha verificato che la paginazione di Lex conserva i criteri. TypeScript verificato.

### Parità Lex — Filtri di Soggetti e Parti

- I collegamenti da Lex applicano nell’elenco React ricerca, fascicolo, tipo, qualifica anagrafica, indicatore di qualità e ordinamento. La ricerca normalizza accenti e punteggiatura sui due percorsi.
- Chromium su uno studio isolato con due soggetti dallo stesso cognome ha verificato che il filtro combinato per ricerca, persona fisica, qualifica, dati da completare e ordinamento restituisce lo stesso soggetto in chat e nella pagina. TypeScript verificato. Il ruolo processuale nei fascicoli è distinto dalla qualifica anagrafica e rimane da riportare nel collegamento.

### Parità Lex — Ruolo processuale in Soggetti e Parti

- Lex e l’API React applicano lo stesso filtro sul ruolo processuale dei fascicoli visibili. Il collegamento conserva ruolo e fascicolo, distinti dalla qualifica anagrafica. L’API verifica i permessi di lettura e risponde con 400 per un ruolo non valido.
- Chromium su uno studio isolato con due soggetti della stessa qualifica, collegati come testimone e controparte allo stesso fascicolo, ha verificato che chat e pagina mostrano soltanto il testimone. TypeScript verificato. Il test di scollegamento è stato aggiornato per esercitare i permessi reali e le revisioni del collegamento. Suite SQLite 11 passati, 11 casi PostgreSQL saltati.
- Chromium ha verificato che il ruolo rimane attivo ricaricando la pagina e che il pulsante di rimozione mantiene fascicolo e ricerca corrente. Dopo la rimozione tornano visibili entrambi i soggetti. Il filtro del menu è identificato come qualifica anagrafica, distinta dal ruolo nel fascicolo.

### Parità Lex — Filtri di PEC e posta ordinaria

- Lex apre la casella corretta con ricerca testuale, oggetto o mittente, stato di lettura, cartella, allegati e intervallo di date. La pagina espone i filtri di intestazione e data e li trasmette anche alla selezione multipagina. La cartella Bozze ora filtra effettivamente i messaggi in bozza.
- Chromium su uno studio isolato ha verificato entrambe le caselle con messaggi contenenti la stessa parola nell’oggetto o nel corpo. Il collegamento di Lex ha conservato oggetto, cartella, stato e periodo e l’API ha restituito soltanto il messaggio previsto. La consultazione Bozze ha restituito separatamente la bozza di ciascuna casella. TypeScript verificato, 21 test Python e 2 sottotest passati.
- Lex applica anche i filtri telematici PEC/PST, auto-esiti registrati, da presidiare ed esito PCT. Chromium su uno studio isolato con tre PEC ha verificato che, combinando i quattro filtri, la chat e la pagina mostrano soltanto il messaggio previsto. I controlli risultano attivi nella pagina. TypeScript e 17 test Python passati.
- «Leggi in Lex» nell’anteprima di PEC e posta ordinaria precompila l’ID esatto e il canale. Chromium con due messaggi di uguale ID e oggetto ha verificato che ciascuna casella apre il proprio testo e che la lettura in chat conserva lo stato Non letta. I messaggi lunghi hanno pulsanti di pagina che conservano canale e ID. Quattro test Python passati, TypeScript verificato.
- Lex legge anche le PEC conservate soltanto nel registro di audit dello studio, con un riferimento esplicito distinto dall’ID della posta in arrivo. La ricerca offre il comando di lettura e l’apertura nella casella. Chromium ha verificato il testo ricostruito, il collegamento al MIME e lo scarico esatto di un allegato da una PEC presente soltanto in audit. Gli allegati omonimi sono indicati nel MIME per evitare collegamenti ambigui. Otto test di lettura e isolamento tra studi passati, TypeScript verificato.
- Lex distingue gli allegati PEC omonimi conservati in audit usando la posizione nel MIME originale e la sua impronta. Chromium ha scaricato separatamente due file con lo stesso nome e contenuti distinti. Una richiesta con impronta discordante ha restituito 404. Otto test di lettura e isolamento passati.

### Parità Lex — Filtri dello Scadenziario

- Lex combina vista, cliente, fascicolo, periodo, tipo, priorità, perentorietà, calcolo avanzato e data operativa. Il collegamento conserva i criteri nella pagina React. La pagina e Lex applicano il filtro del cliente tramite la stessa selezione per fascicoli visibili.
- In Chromium due clienti con scadenze nello stesso giorno hanno permesso di verificare che la chat e la pagina restituiscono soltanto la scadenza perentoria del cliente richiesto. Test mirato del parsing e dei permessi e controllo TypeScript passati. Il controllo dei collegamenti di esportazione della pagina resta aperto.
- I collegamenti CSV, PDF e iCal della pagina conservano i filtri. La ricerca testuale usa le righe proiettate dallo Scadenziario anche in Lex e nelle esportazioni. Chromium ha verificato il contenuto effettivo dei tre file, incluso il testo estratto dal PDF, e il CSV richiesto direttamente da Lex. Tutti contenevano soltanto la scadenza corrispondente a cliente, testo, tipo e perentorietà.
- La scheda Lex apre il dettaglio esatto con i filtri di origine. Chromium ha verificato che «Torna allo scadenziario» chiude il dettaglio e riapre lo stesso elenco filtrato. Due test Python hanno verificato parsing, permessi, paginazione e conservazione dei filtri nei collegamenti.
- «Leggi in Lex» nel dettaglio dello Scadenziario precompila l’ID della scadenza selezionata e il contesto del fascicolo. Chromium ha verificato la richiesta, la risposta con lo stesso ID e il ritorno all’elenco filtrato. TypeScript verificato.
- Il dettaglio Lex della scadenza usa la stessa proiezione della pagina React per fonti e profili PEC, dopo la risoluzione dell’ID e dei permessi. Chromium con PEC di collaudo ha confrontato esattamente il collegamento alla fonte e l’ufficio «Tribunale di Palmi» restituiti dalla pagina e dalla chat. Quattro test mirati passati.
- Quando la fonte PEC di una scadenza è ambigua, Lex mostra le stesse alternative dello Scadenziario, con data e tipo di ricevuta disponibili. Chromium con due PEC di collaudo ha confrontato i due collegamenti e verificato che nessuna fosse indicata come fonte confermata. Quattro test mirati passati.
- Dal dettaglio di una scadenza, Lex può leggere direttamente il messaggio PEC della fonte confermata o di un’alternativa esplicitamente selezionata. Chromium ha selezionato la seconda fra due possibili fonti, mostrato il testo e verificato l’ID del MIME. La lettura non conferma il collegamento. Nove test di lettura e isolamento passati.

### Parità Lex — Filtri dell’Archivio fascicoli

- Lex apre l’Archivio fascicoli conservando ricerca, cliente, ufficio e RG. Archivio React e Lex usano gli stessi filtri e la stessa regola di visibilità delle anagrafiche collegate. La pagina mostra i criteri ricevuti e consente di azzerarli.
- Chromium con tre fascicoli archiviati ha verificato che il collegamento mantiene testo, ufficio e RG con zeri iniziali. La pagina ha escluso un RG simile e un fascicolo con lo stesso RG di un altro ufficio. «Azzera filtri» ha ripristinato l’elenco. Due test Python e TypeScript passati.
- Per i fascicoli attivi Lex combina tipo, assenza di RG, alert, comunicazioni non lette, pagamenti in sospeso e duplicati. Il collegamento trasmette gli stessi criteri e la pagina legge anche i filtri cliente e RG dal collegamento. Chromium ha verificato la combinazione cliente, tipo e RG assente, escludendo tre pratiche che fallivano ciascuna uno dei criteri. Due test Python e TypeScript passati. La riapertura di una pagina di risultati successiva alla prima resta da verificare.
- Per i fascicoli attivi il collegamento Lex conserva anche numero di pagina e dimensione della pagina. Chromium, con dieci pratiche corrispondenti, ha verificato che il gestionale mostrava esattamente le due pratiche della seconda pagina di Lex, anche dopo aver ricaricato il browser. Due test Python e TypeScript passati.
- Lex può esportare in CSV e PDF tutti i risultati dei fascicoli attivi filtrati. L’esportazione usa la stessa selezione del catalogo, in un’unica lettura coerente, e ricontrolla la visibilità delle pratiche all’apertura. Chromium dalla seconda pagina ha verificato che entrambi i file contengono tutti e soli i dieci fascicoli corrispondenti. Due test Python passati.
- Il comando diretto «Esporta i fascicoli… in CSV/PDF» usa i medesimi filtri dell’elenco, inclusi cliente, ufficio, RG e filtri operativi. Chromium ha verificato entrambi i formati per una ricerca di dieci fascicoli per cliente, tipo e RG assente. Tre test Python passati, compresa la conservazione dei separatori nei valori tra virgolette.
- Ricerca ed esportazione dell’Archivio fascicoli supportano anche i filtri «con ZIP» e «con esito finale». La pagina offre CSV e PDF con i filtri attivi. Chromium ha verificato il contenuto dei due file dalla pagina con ufficio, RG, testo e ZIP, e il CSV richiesto direttamente da Lex con ufficio e ZIP. Tre test Python e TypeScript passati.
- La pagina dei fascicoli attivi esporta la ricerca in CSV e PDF con i filtri ricevuti da Lex o impostati nella pagina. «Esporta selezione» incrocia gli ID selezionati con gli stessi criteri e permessi. Chromium ha verificato entrambi i file con dieci fascicoli filtrati e il CSV con una sola riga selezionata. Sei test Python e TypeScript passati.
- Lex può filtrare i fascicoli attivi per stato del contributo unificato, della liquidazione e della parcella. Il collegamento riapre la vista economica con i criteri corrispondenti. Chromium ha verificato che chat, pagina e CSV mostrano lo stesso fascicolo con contributo pagato, escludendo un contributo parziale e il pagamento di un altro cliente. Tre test Python e TypeScript passati.
- Nella ricerca «parcella da emettere» Lex mostra lo stato del documento economico già collegato, compresa la dicitura «Bozza proforma da visionare». Chromium con una proforma di collaudo in bozza ha confrontato questa dicitura con la vista economica e verificato che il collegamento ai documenti punta allo stesso fascicolo. Tre test Python passati.
- Dalla vista economica Lex offre l’apertura delle sole bozze di Fatturazione del fascicolo. Chromium ha verificato una bozza del fascicolo selezionato, escludendo un documento emesso dello stesso fascicolo e una bozza di un altro fascicolo dello stesso cliente. Un ID inesistente non allarga la ricerca. Tre test della fatturazione passati.
- Lex riconosce le richieste dirette di bozze di fatturazione, proforma o fatture. Chromium con due fascicoli dello stesso RG presso uffici diversi ha verificato la richiesta di precisazione e, una volta indicato l’ufficio, la sola proforma in bozza del fascicolo corretto. Il collegamento alla Fatturazione conserva fascicolo, stato e tipo. Passato anche il test di regressione della consultazione paginata.
- I collegamenti dei documenti di Fatturazione in Lex mantengono i criteri dell’archivio. Chromium ha aperto una delle due proforma in bozza del fascicolo corretto e ha verificato che, chiuso il dettaglio, entrambe restano visibili nel medesimo elenco filtrato. L’ID del dettaglio viene rimosso dall’indirizzo. TypeScript verificato.
- Ogni scheda dell’elenco di Fatturazione può aprire «Leggi in Lex» per il documento selezionato. Chromium con due proforma nello stesso fascicolo ha verificato il comando precompilato e la restituzione dell’ID esatto. Test Python di riconoscimento e permessi e TypeScript passati.
- I dettagli di Fatturazione e Incassi in Lex offrono «Pagina precedente» e «Pagina successiva» con lo stesso ID documento. Chromium con una proforma da dieci voci ha verificato l’ottava voce in prima pagina, le due successive in seconda e il ritorno alla prima pagina. Il test di riconoscimento e permessi è passato.
- «Leggi incassi in Lex» in Incassi e pagamenti passa l’ID della parcella al registro Prima nota. La risposta indica ID del documento, note dei movimenti, navigazione e collegamento alla scheda Incassi di Fatturazione. Chromium ha verificato l’ID, i tre movimenti registrati e la nota di un pagamento POS. Il test SQLite sui saldi è passato, il caso PostgreSQL è stato saltato. TypeScript verificato.
- Ogni movimento nel riepilogo degli incassi di Lex ora apre il dettaglio di Prima nota per ID. Chromium ha selezionato uno storno e, dal suo dettaglio, aperto il movimento originale con l’ID riportato nel registro. Il test SQLite sui saldi è passato, il caso PostgreSQL è stato saltato.
- Lex apre il movimento esatto nel registro nativo di Prima nota. La pagina lo evidenzia accanto agli altri movimenti dello stesso giorno. Chromium con due registrazioni alla stessa data ha verificato l’unica riga selezionata e il passaggio inverso dal registro alla chat con lo stesso ID. TypeScript verificato.
- Prima nota applica gli stessi filtri per periodo, tipo, categoria e metodo in Lex, nel registro e nel CSV. Chromium con due incassi dello stesso giorno ha verificato la singola corrispondenza POS, la riapertura del registro con i criteri selezionati e i CSV identici. I saldi restano riferiti all’intero periodo. 143 test Python passati e 5 saltati. TypeScript verificato.
- In Prima nota Lex offre «Pagina successiva» e «Pagina precedente» senza perdere i filtri. Chromium ha navigato avanti e indietro tra dieci incassi POS su due pagine, escluso il movimento con metodo diverso e verificato che il collegamento al registro conserva gli stessi criteri. Passato anche il test di registrazione del movimento manuale da Lex.
- Prima nota e Lex mostrano i totali dei soli movimenti filtrati accanto al saldo del periodo. Chromium ha verificato 240 euro per dieci incassi POS e 640 euro per tutti gli undici incassi dello stesso giorno. Anche il CSV e la navigazione fra le pagine conservano i filtri. TypeScript verificato.
- Dal riepilogo annuale di Prima nota si possono leggere in Lex il riepilogo e, quando disponibile, il registro IVA, con l’anno e la periodicità selezionati. Chromium ha verificato il passaggio dalla pagina alla chat per il 2025 mensile, il ritorno alla pagina con gli stessi criteri e l’identico collegamento al CSV. Nove test contabili e TypeScript passati.
- Lex elenca i movimenti da riconciliare in Prima nota e permette di aprire il registro con lo stesso filtro o scaricarne il CSV. Chromium con un incasso POS e un incasso bancario stornato ha verificato una sola riga utile e CSV identici fra Lex e pagina. Passati 71 test di Prima nota e riconciliazione. TypeScript verificato.
- Il dettaglio di Prima nota in Lex mostra data di riconciliazione e ID della riga dell’estratto conto, riportati anche nel registro quando il movimento è selezionato. Chromium ha analizzato un CSV bancario di collaudo, confermato l’abbinamento POS tramite l’endpoint nativo e verificato lo stesso riferimento nelle due viste e il ritorno alla riga esatta. Passati 71 test e TypeScript.
- Lex ritrova il movimento esatto di Prima nota per ID della riga dell’estratto conto. Dal pannello di riconciliazione, una riga già abbinata offre «Leggi l’abbinamento in Lex» con quel riferimento. Chromium ha verificato la ricerca diretta, il comando precompilato caricando nuovamente lo stesso CSV e la risposta esplicita per un riferimento inesistente. Passati 27 test di riconciliazione e TypeScript.
- Nella lettura di una sentenza priva di identificativo PolisWeb, Lex indica «Verifica i dati del fascicolo con PolisWeb» e spiega che il confronto del PDF richiede la copia archiviata con identificativo ministeriale. Chromium ha verificato il testo, la sintesi e la riapertura dello stesso PDF da un fascicolo isolato. Su Windows il servizio smart card risulta fermo e non è presente un lettore rilevato. Il riscontro autenticato reale resta da eseguire.
- Lex riporta il subprocedimento restituito da PolisWeb quando presente. Se il fascicolo coincide ma il documento ha dati discordanti o manca una corrispondenza univoca, l’esito lo indica anche nel messaggio principale. I test su dati simulati verificano che in caso di deposito discordante non sia disponibile il confronto con l’originale. Passati 3 test di integrazione mirati e 9 del servizio PolisWeb.
- In Nuovi incarichi in arrivo ogni scheda apre Lex con il proprio ID, e il dettaglio in chat riporta alla stessa scheda evidenziata nella pipeline. Chromium con due incarichi omonimi ha verificato il passaggio in entrambe le direzioni e l’unica scheda selezionata. Passati 12 test CRM e TypeScript.
- Nuovi incarichi in arrivo usa una ricerca comune per nome e stato, applicata dopo i controlli di visibilità. Lex apre la pipeline con entrambi i criteri selezionati. Chromium con tre incarichi ha verificato l’intersezione, l’esclusione di un omonimo in stato diverso e la modifica della ricerca nella pagina. Passati 12 test CRM e TypeScript.
- Da una ricerca negli incarichi in arrivo Lex apre la scheda esatta nella pipeline, conservando nome e stato. «Deseleziona incarico» rimuove l’ID dall’indirizzo e mantiene i filtri. Chromium ha verificato il passaggio, la deselezione e il ricaricamento senza riaprire la scheda né allargare la ricerca. Passati 12 test CRM e TypeScript.
- La scheda degli incarichi in Lex mostra la decisione sui conflitti e permette di consultare i riscontri già registrati, con tipo, ruolo e corrispondenza certa oppure omonimia. Chromium ha aperto il riscontro di un cliente registrato nel collaudo. I test CRM hanno verificato la lettura con soli permessi di consultazione e che la decisione non cambia. Passati 12 test.
- Dall’incarico convertito Lex può leggere l’anagrafica o aprire la cartella usando l’ID cliente registrato nel CRM. Il collegamento è disponibile quando il cliente è visibile al profilo. Chromium ha convertito un incarico di collaudo, letto il recapito nella scheda cliente e verificato che il collegamento alla cartella usi lo stesso ID. Passati 12 test CRM, compresa l’assenza del riferimento per un profilo senza visibilità.
- Dall’anagrafica letta in Lex si possono consultare gli incarichi CRM collegati all’ID cliente e aprire la relativa pipeline filtrata. Chromium con due incarichi omonimi ha visto soltanto quello collegato e li ha rivisti entrambi dopo la rimozione del filtro. Passati 12 test CRM, compresa la negazione per un cliente non visibile, e TypeScript.
- Dall’anagrafica letta in Lex, «Prepara una procura alle liti» avvia il modello CIV_PROC_001 con l’ID del cliente selezionato. Chromium con due omonimi ha verificato l’anteprima con il codice fiscale, l’indirizzo e il fascicolo del cliente corretto. Passati 4 test mirati, compreso lo stesso RG presso due uffici e il rifiuto di un modello inesistente.
- Nella scelta del fascicolo per una procura, Lex mostra R.G., ufficio e, quando registrati, registro e subprocedimento. Chromium con due fascicoli dallo stesso titolo e R.G. presso uffici diversi ha verificato che l’anteprima attende la scelta e che il comando trasmette l’ID del fascicolo corretto. Passati 4 test mirati sulla procura e sull’anagrafica.
- La scelta di clienti o fascicoli nella compilazione di un atto mostra le alternative in pagine da sei. In Chromium, da una procura con otto fascicoli compatibili, sono stati verificati avanzamento, ritorno e apertura dell’anteprima scegliendo il fascicolo di Palmi dalla seconda pagina. Passati 4 test mirati sulla procura e sull’anagrafica.
- Dalla sentenza Lex può leggere l’anagrafica o aprire la cartella del cliente collegato, quando il profilo ha accesso, usando l’ID riportato nella scheda di riscontro. Chromium ha controllato ID, collegamento alla cartella, lettura dalla fonte anagrafica e riapertura dello stesso PDF dopo la sintesi.
- Quando una richiesta trova più sentenze archiviate nello stesso fascicolo, Lex elenca sei documenti per pagina, con ID archivio e identificativo ministeriale quando disponibile. Chromium con sette PDF ha verificato l’avanzamento alla seconda pagina e l’apertura del documento per ID, mantenendo il fascicolo selezionato.
- Lex elenca anche le sentenze allegate nelle comunicazioni in pagine da sei, mostrando provenienza PEC o EML archiviato, numero di pagine e impronta. Chromium con sette PDF omonimi in EML ha aperto il PDF dalla seconda pagina usando l’impronta del documento scelto. Passati 3 test mirati sulla sentenza e PolisWeb.
- Lex elenca in pagine da sei le sentenze censite nel catalogo PolisWeb locale i cui PDF attendono acquisizione. Il comando diretto per fascicolo permette di consultare tale elenco anche in presenza di PDF già in archivio. Chromium con sette voci omonime ha verificato che dalla seconda pagina i collegamenti di acquisizione e riscontro conservano lo stesso identificativo e l’ufficio. Collaudo eseguito con dati di catalogo simulati.
- La guida di Lex mostra i comandi per le sentenze archiviate e allegate sotto Fascicoli e per le sentenze da acquisire sotto PolisWeb. Il comando sugli allegati compare con il permesso di lettura delle comunicazioni. Chromium ha verificato la guida in chat e la ricerca per funzione. Passati 25 test di navigazione e TypeScript.
- La guida di Lex rende reperibili i comandi di Prima nota per filtri combinati, movimenti da riconciliare e ricerca per ID riga dell’estratto. Per il CRM mostra la ricerca per nome e stato, gli incarichi per ID cliente e la consultazione dei riscontri già registrati. Chromium ha verificato l’aiuto e la ricerca per funzione. Passati 25 test di navigazione e TypeScript.
- Regressione trasversale Lex: 105 test JavaScript passati su navigazione, ricerca, lettura del fascicolo, acquisizione documenti, confronto PDF PST e Prima nota. La suite Python trasversale è stata avviata sul checkout di collaudo; il risultato finale è ancora da verificare.
- Completata la regressione trasversale Python di Lex sul checkout di collaudo: 167 test passati su richieste contestuali, CRM, Prima nota, riconciliazione e servizio PolisWeb. Passata anche la suite separata di 24 test su instradamento e lavori automatici. Il riscontro con una sessione PST reale rimane da eseguire.
- Integrazione 2.490.30 pubblicata su main. Dopo il trasferimento di Ubuntu WSL su D:, il checkout e l’istanza locale precedente sono tornati accessibili. Corretti i rilievi della prima CI sui contratti API, sui campi data della posta e sulla dimensione dei moduli di avvio. Aggiornata la dipendenza transitiva cross-spawn alla versione corretta; l’audit di produzione non riporta criticità. Superati 548 test frontend e 16 test sulle dipendenze in locale.

### 4 dicembre 2026 — Rilascio 2.490.32 e collaudo Lex

- La CI della 2.490.32 su `main` ha superato il confronto di copertura dopo il nuovo tentativo dello shard 4/12. Il deploy ha completato backup preventivo, aggiornamento e verifica del modello Lex. L’endpoint pubblico ha riportato `2.490.32` e il container sano su Hetzner corrispondeva al commit `94d23106`.
- Nella candidata 2.490.33, la verifica della connessione ai portali PAT e SIGIT usa gli stessi controlli dei moduli amministrativo e tributario. Due prove sulla chat autenticata hanno confrontato l’esito di Lex con quello dell’API nativa, per risposta valida e risposta inattesa del portale. Sono passati anche i 28 test di navigazione e il controllo del bundle.
- Restano da verificare la parità operativa completa e il riscontro di una sentenza reale sul PST con il certificato dello studio. Windows rilevava il dispositivo ArubaKey come memoria USB.
- In «Cerca nello studio», Lex accetta il filtro per categoria prima o dopo il riferimento al fascicolo. La suite della ricerca ha superato nove prove, compreso il confronto dei risultati e dei collegamenti per i due ordini dei filtri. Correzione collaudata in locale.
- Lex consulta l’archivio documentale e il cestino dello studio tramite il servizio della pagina Documenti. Ricerca, tipo, formato, fascicolo e paginazione si conservano nel collegamento alla pagina. La prova locale copre due fascicoli con visibilità diversa, la seconda pagina e le azioni di sola lettura.
- La chat autenticata ha restituito lo stesso ricorso selezionato dall’API nativa Documenti. Il collegamento di scaricamento ha restituito gli stessi byte del PDF di prova archiviato. Cinque test dell’archivio superati.
- Dall’archivio documentale nella chat, un profilo abilitato alla scrittura può predisporre spostamento nel cestino, ripristino o eliminazione definitiva. La prova autenticata verifica due conferme distinte per spostamento e ripristino, e il download byte per byte dopo il ripristino.
- La pagina Documenti e Lex applicano lo stesso filtro di visibilità prima dei conteggi. Lex può aprire l’esportazione con gli originali della pagina già selezionati. Il test di chat autenticata ha confrontato gli identificativi della selezione con quelli restituiti dall’API nativa. Chromium ha scritto due PDF nel filesystem di prova e li ha riletti con impronte SHA-256 uguali agli originali. Resta da provare il selettore di cartella di Windows.

### 9 dicembre 2026 — deploy delle letture e controllo dello spazio

- Il tentativo `48306452051` sul commit `4ef8e302` si è fermato sul controllo CI; tutti i passi SSH, backup, capacità e build sono stati saltati. Non è stato osservato un errore di spazio in quel tentativo. Il 9 dicembre alle 15:36, ora italiana, `/api/pronto` ha risposto HTTP 200 con versione `2.490.40`.
- La riparazione della candidata `2.490.41` aggiorna la mappa generata degli endpoint, riallinea due fixture ai contratti di storico e contesto studio e protegge l'identità volatile PostgreSQL con una chiave casuale. I controlli locali pertinenti sono passati; PostgreSQL nativo, CodeQL e CI completa restano richiesti sul commit finale. Le prove della preparazione e i limiti sono registrati in `docs/verification/reading-controller-249041.md`.
- L'ultima ricevuta della produzione `45300886`, alle 12:25 ora italiana, misurava 38.826.622.976 byte liberi e una copia strutturata verificata conservata. La soglia del precedente backup, incluse evidenze tecniche e riserva, era 31.675.481.331 byte. Il nuovo deploy deve acquisire misure fresche e verificare prima backup e poi spazio di build; il dato storico non certifica la capacità attuale.
- La chiusura rimane subordinata al deploy dello stesso SHA, alla salute di app/static/scheduler/OCR, alle ricevute di manutenzione e al probe del registro reale. Originali, database, ultima copia verificata e immagini effettivamente utilizzate sono preservati. La sola disponibilità HTTPS non attesta che ogni lettura o pannello sia completo.

### 9 dicembre — regressioni estese prima del nuovo tentativo

- Sul commit `b42edc29` sono passati CodeQL, qualità, frontend, supply chain, lint, governance, smoke e i quattro gate nativi delle letture: PostgreSQL 16.16 effettivo, 1.550 esecuzioni, nessuno skip. Gli shard core/E2E/coverage hanno però individuato altri difetti: il rilascio resta subordinato alla CI completa della candidata corretta.
- Le fixture CRM, udienze, sito, economia e schede Lex riproducevano 20 errori di contesto o contratto. Con proprietari e percorsi nativi corretti, i cinque moduli completi passano: 107 test, una variante PostgreSQL non eseguita localmente. Restano testati permessi, revisione delle conferme, isolamento fra studi e consultazioni senza nuove analisi dei documenti.
- Il pacchetto del firmatario è stato realmente ricostruito su Windows come 1.6.141: [esecuzione 48339031108](https://github.com/antmm2605/IUSENTRA/actions/runs/48339031108), 80 test passati senza skip. Gli EXE sono stati acquisiti e confrontati con tutti i 22 input; ulteriori 29 controlli integrati Linux passati. La ricevuta è `docs/verification/local-signer-1.6.141-windows.json`. Questa prova non attesta un'installazione sul PC dello studio e non ha inviato PEC reali.
- La misura aggiornata dello spazio, le ricevute di backup/manutenzione e lo SHA effettivo sul server restano da acquisire nel deploy della candidata finale. Il dettaglio delle correzioni funzionali e delle regressioni è nella verifica 2.490.41; nessun esito solo locale viene qualificato come verifica di produzione.

### 9 dicembre, ore 17:14 — capacità effettiva e correzioni concluse in locale

- La diagnosi SSH in sola lettura [48346440657](https://github.com/antmm2605/IUSENTRA/actions/runs/48346440657) è riuscita: 37.690.580.992 byte liberi sul volume comune a Docker, repository, temporanei e backup; 18.004.708 inode disponibili. Il budget ordinario della build di 25 GiB è inferiore allo spazio osservato. Rimane necessario il preflight con inventario fresco del nuovo backup. Non è stato osservato un disco pieno e il tentativo precedente si era fermato in CI prima dell'SSH.
- Docker riporta cache di build vuota e 8,1 GB potenzialmente recuperabili dalle immagini; è una stima, non una verifica di eliminabilità. È presente una copia strutturata di quattro database; in questa diagnosi sono state controllate soltanto struttura e dimensioni. Non sono stati letti i documenti o i contenuti dei database, modificati archivi, riavviati servizi o eseguite pulizie. Artefatto `16306880431`, SHA-256 `edf8b7f9f240ddf6233138ca4a624af41bc05adacc65c2e9544c3e788dc816a3`.
- La migrazione v2 conserva i dati e rifiuta ricostruzioni SQLite con relazioni esterne non gestite; il caso causale di perdita `ON DELETE CASCADE` è stato corretto e rivisto indipendentemente. Il gruppo passa con 43 test e una variante PostgreSQL non disponibile localmente. Il presidio mantiene tutti i destinatari, i recapiti nativi e i conflitti di prova; il gruppo pertinente passa con 78 test e otto varianti PostgreSQL locali non eseguite.
- I test PDF reali hanno riprodotto e corretto letture incomplete di pagine miste o scansionate. I 17 casi finali passano senza skip con Tesseract reale, compresa la data presente soltanto nell'ultima immagine e il riuso successivo senza aprire l'originale. I negativi rimangono recuperabili singolarmente. La catena notturna, le pubblicazioni e il riuso delle prove PEC passano con 80 test; le nove varianti PostgreSQL deselezionate nel solo comando locale restano nella CI obbligatoria.
- Questi esiti attestano le correzioni locali, non il rilascio. La CI completa deve essere verde sullo SHA finale; solo dopo si acquisiscono backup, identità e salute dei quattro servizi, probe del registro e ricevute della pulizia selettiva. Il dettaglio riproducibile è in `docs/verification/reading-controller-249041.md`.
- Un'ulteriore prova causale ha identificato ricevute PDF storiche registrate come lette pur contenendo l'errore esplicito «documento non leggibile». Ora contatori e viste le distinguono senza scritture e il recupero governato corregge soltanto quelle ricevute, preservando ogni positivo valido e le altre proprietà. I tre casi rossi passano; il gruppo conclusivo comprende 34 test passati e 14 varianti PostgreSQL non eseguite localmente, mantenute nel gate nativo.


### 10 dicembre 2026 — Crescita degli archivi: cause confermate e correzione 2.490.42

- Misura online: studio principale 14.344.265.728 byte, tabella testi documentali 12.051.542.016 byte; registro letture 4.015.796.224 byte, cache 2.350.256.128 byte. Nessuna duplicazione dello stesso version_id nella tabella testi. Esistono versioni dello stesso originale con motori differenti: non vengono eliminate in base alla sola impronta del blob.
- Difetti riprodotti prima della correzione: le chiavi scadute della cache rimangono quando cambia la revisione; la riacquisizione identica scrive una nuova versione e un nuovo JSON; la preparazione CLI dei contatori conserva i backup dei piani precedenti, diversamente dal percorso runtime. Correzioni nel repository comune di ciascuna procedura, soltanto nella copia Docker/main.
- Pulizia online sotto lock di manutenzione: eliminate 17.142 sole voci scadute. Il registro è stato compattato da 4.015.796.224 a 1.365.970.944 byte dopo riscontro SHA-256 del backup e quick_check prima/dopo. Ricevute server: /opt/iusentra/maintenance/expired-reading-cache-20261210.json e compact-reading-registry-20261210.json. Nessuna cancellazione di originali, fatti letti, fonti normative, versioni documentali o modelli attivi.
- Incidente durante la diagnosi: una query aggregata non sufficientemente limitata ha impegnato circa 10 GB di RAM. Interrotta la sola query diagnostica, sono tornati circa 12 GB disponibili; app, scheduler, OCR e Ollama risultano sani e /api/pronto risponde 2.490.40. Scheduler e Ollama hanno un riavvio: l'accettazione finale richiede una nuova verifica di stabilità. Le interrogazioni successive hanno timeout, cache limitata e temporanei su file.
- Due raccolte normative da 780.165.120 byte hanno identico SHA-256 1cd5fa4af99f8486df38b5feace5daa71f45830102d9fa023ebe2926d845d548. Il percorso PCT_CODICI_LEGGI_DB è ancora quello storico; nessuna eliminazione prima del controllo di tutti i lettori. I soli modelli Ollama installati sono iusentra-lex-v3:9b ed embeddinggemma:300m.
- Stato: correzioni locali, test e rilascio in corso; non ancora verificate in produzione. Il rilascio precedente si è fermato al controllo di capacità del backup. Backup generale e deposito preservati.


### 10 dicembre 2026 — Pulizia automatica Docker: pilota vocale non riconosciuto

- La candidata 0592d257274016d5cef83f840b15271b4a03eca0 ha superato la CI completa 48580779467, tentativo 2. Il primo tentativo aveva un guasto del runner prima dei test (pacchetti OCR non trovati); nessun controllo escluso. Il rilascio 48580779491/3 ha verificato il backup generale iusentra-structured-20261210_161225_137055, poi si è fermato dopo la build, prima delle preparazioni e dell'avvio: foreign_or_unverified_stack. L'app resta 2.490.40 sana.
- Causa: iusentra-lex-voice-pilot, del ramo sperimentale, non aveva le etichette Compose riconosciute. Verifica online in sola lettura: immagine sha256:c1bc9c11dc837e81d9ff0556cdc6b020adb747f57c06f491dc89bc9b08ad1d4e; server.py SHA-256 85cbf4cbfa340b2dd171bb040a6e1fc3dac1b6ecd03a353c82988003fdd16f91 concordante con il sorgente del commit IUSENTRA 29bd68f49035236f6bf25c20e273da3d36cf4119. Nessuna modifica o interruzione del pilota.
- Correzione 8e536475f1 del classificatore condiviso tra preflight e post-deploy: riconoscimento limitato a nome, tag e impronta immutabile osservati, scopo voice-pilot, comando previsto, rete assente e bind scrivibile del socket verificato. Il formatter restituisce soltanto un indicatore, mai comandi o variabili d'ambiente. Ogni difformità continua a bloccare la pulizia; immagini, contenitori e volumi devono restare identici prima/dopo.
- Regressione riprodotta prima della correzione; dopo passano 133 test Linux, inclusi formatter Docker reale contro endpoint sintetico e negativi di identità; un controllo Go locale non disponibile resta obbligatorio nella CI. La stessa classificazione, provata online in sola lettura con il formatter reale, restituisce zero componenti non riconosciuti. Nuova CI e rilascio ancora da completare.
