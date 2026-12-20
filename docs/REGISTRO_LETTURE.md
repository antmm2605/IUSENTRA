# Registro delle letture

## Stato e perimetro di questo documento

Questo è il contratto tecnico della **candidata 2.490.41**: descrive i collegamenti
presenti nei sorgenti proposti, non certifica una distribuzione o il comportamento
di uno studio reale. I risultati della suite integrata, del browser e delle
verifiche dopo il rilascio appartengono ai rispettivi verbali del publisher.

La mappa seguente deriva dalla lettura dei moduli e dei loro ingressi effettivi.
Non equivale a un aggiornamento verificato del grafo Graphify, né a una prova
completa di tutti i pannelli o di tutte le materie. Per i requisiti applicativi
restano di riferimento il [piano della catena documentale, sezioni 8 e 9](PIANO_CATENA_DOCUMENTALE_2026-10-29.md)
e il [contratto sintetico del controller](reading-controller-contracts.md).

Le descrizioni storiche che collegavano automaticamente una nuova versione del
lettore a una nuova lettura non descrivono il percorso candidato. La versione
può invalidare una proiezione o un calcolo derivato; da sola non autorizza a
rileggere una fonte già letta con esito positivo.

## Le tre responsabilità distinte

1. **Lettura della fonte.** Inventario e ricevuta identificano esattamente studio,
   fascicolo, tipo, oggetto, impronta e lettore. Un positivo corrente si riusa.
2. **Pubblicazione dei fatti.** I fatti riportano fonte, revisione, categoria,
   campo, valore e prove. Le correzioni professionali restano attribuite alla
   propria fonte; una prova obsoleta non diventa corrente per somiglianza.
3. **Consegna al consumatore.** Un dato letto può avere ancora una consegna
   incompleta. Si riprende quel destinatario dai dati SQL salvati senza annullare
   il successo del lettore e senza ripetere l'estrazione.

Il proprietario è [RegistroLetture](../pct/registro_letture/repository.py).
L'orchestrazione applicativa è in
[archivio_letture_runtime](../web/services/archivio_letture_runtime.py), con
il raccordo delle prenotazioni in
[archivio_letture_controller](../web/services/archivio_letture_controller.py).

## Identità, revisioni e stati

La chiave di lavoro per fonte è
`tenant_id, fascicolo_id, tipo, oggetto_id, sha256, lettore`.
L'inventario conserva sia il digest del contenuto sia quello dell'archivio.
`Oggetto.impronta` usa il contenuto in chiaro quando noto, altrimenti il digest
del file conservato con prefisso `archivio:`, infine la dimensione come
ripiego inventariale. Quest'ultimo ripiego non costituisce una prova
crittografica: i percorsi di verifica delle ricevute e delle acquisizioni
forensi richiedono il digest effettivo della fonte.
Fonte: [modello](../pct/registro_letture/modello.py).

| Situazione | Esito operativo |
| --- | --- |
| Stessa identità, impronta e lettore; ricevuta positiva | Riuso, anche se cambia la versione del software |
| Documento nuovo o impronta modificata | Lavoro limitato a quella revisione; le altre ricevute restano valide |
| Fonte rimossa o sostituita durante il lavoro | Pubblicazione rifiutata; il risultato precedente non viene attribuito alla nuova fonte |
| Fonte già occupata | Nessuna seconda esecuzione autorizzata dal controller |
| Ricevuta storica di owner ambiguo | Nessuna rilettura o adozione automatica; stato esplicito, con controllo dell'identità dichiarata nel registro studi |
| Errore o contenuto non leggibile già registrato | Esito visibile; nessun retry implicito della stessa fonte |
| Recupero esplicito | Bersagli negativi correnti persistiti, appartenenti alla generazione richiesta |
| Esito positivo ma destinatario SQL non aggiornato | Recupero della consegna, conservando la lettura positiva |

`letto` descrive il successo tecnico della lettura, non l'esito favorevole di
un adempimento. Una mancata consegna PEC verificata può essere letta
correttamente e produrre un fatto giuridicamente negativo. Un errore tecnico,
un testo parziale o un OCR non leggibile non diventano una lettura completa.
Un checkpoint del fascicolo, da solo, non sostituisce le ricevute dei documenti.

## Prenotazione, pubblicazione e recupero

`prenota_lettura` restituisce `ACQUISITA`, `GIA_LETTO`, `OCCUPATA` o
`NON_RICHIESTA`. Solo `ACQUISITA` consegna il token che autorizza il lavoro.
`lettura_in_corso` mantiene il contesto; `pubblicazione_lettura` ricontrolla
fonte, token, lease e, quando presente, proprietario dell'evento prima di
confermare fatti e ricevuta nella transazione del registro.

`PrenotazionePersa` e `FonteSuperata` interrompono la pubblicazione.
Non vanno convertite in una ricevuta negativa della fonte corrente. La
prenotazione di un altro worker non si rinnova e non si chiude come successo.
I produttori che scrivono in altri archivi usano anche il controllo della
revisione del destinatario e una scrittura ripetibile; il controller non offre
atomicità distribuita fra database diversi, registro probatorio e filesystem.

Il recupero è persistito in `letture_lavori.recovery_generation`. Il comando
esplicito fotografa i negativi correnti, conserva i successi e permette di
proseguire oltre il primo lotto senza ripetere continuamente i primi guasti.
Un risultato terminale chiude il proprio bersaglio; una fonte in corso non è
un risultato terminale. «Riprova errori» dell'indice documentale usa
`richiedi_recupero_lettore` ([recuperi](../pct/registro_letture/recuperi.py),
`richiedi_lettore`): registra i bersagli delle sole fonti con ricevuta `errore`
di quel lettore, anche con l'evento del fascicolo in attesa o in lavoro, senza
cambiare stato o generazione dell'evento, senza riaprire i successi e senza
doppioni (una fonte in lavorazione, o già richiesta e non ancora tentata, resta
com'è). La richiesta legge per pochi secondi
(`IUSENTRA_RIPROVA_ERRORI_SECONDI`, 25) e cataloga solo i documenti riletti; il
resto prosegue in sfondo con l'evento accodato con priorità. Il retry di un destinatario usa invece le prenotazioni
delle consegne e non riapre la lettura del documento.
**Letture interrotte e fonti non allineate (20/12/2026).** Una ricevuta `errore`
dell'indice documentale che dice soltanto che la lettura non si è conclusa
(`lettura_interrotta` in [recuperi](../pct/registro_letture/recuperi.py): motivo
«Lettura precedente non completata.» o `recupero_mirato_necessario`, senza un
codice proprio del documento) non è un errore del documento. Di notte, fuori
dalla finestra diurna, `riprendi_letture_interrotte`
([archivio_letture_runtime](../web/services/archivio_letture_runtime.py)) ne
registra i bersagli con `richiedi_recupero_lettore(..., solo_interrotte=True)` e
accoda il fascicolo: quattro fascicoli per giro, mai se la coda ha già lavoro per
tre giri. La coda li legge con i suoi limiti; un documento con il testo già
salvato si chiude `letto` senza riaprire il file, un documento che fallisce
ancora riceve la sua causa e non si ritenta ogni notte. File troppo grande,
pagine illeggibili e file alterato restano errori finché l'avvocato non li
riprova. Nella lettura dell'originale
([reading_controller](../pct/document_intelligence/reading_controller.py)):
l'impronta del contenuto uguale all'impronta del file conservato vale «contenuto
non ancora imparato» e si impara alla lettura; un file i cui byte non
corrispondono più all'impronta registrata è `stored_file_altered`, errore di
quel solo documento (l'impronta registrata non si riscrive: art. 20 CAD); una
`FonteSuperata` di una sola fonte, fuori da un evento del fascicolo, salta
quella fonte senza ricevuta, rilascia la prenotazione e fa riallineare
l'inventario con `documento_aggiornato`, mentre gli altri documenti proseguono.
Anche dentro un evento del fascicolo la fonte cambiata si salta da sola e il giro
prosegue sugli altri documenti; `PrenotazionePersa` resta soltanto la perdita
dell'evento o della prenotazione, che ferma il giro senza ricevute.
Fonti: [contratti](../pct/registro_letture/controller_modello.py),
[prenotazioni](../pct/registro_letture/prenotazioni.py),
[recuperi](../pct/registro_letture/recuperi.py),
[pubblicazione](../pct/registro_letture/pubblicazione.py).

## Isolamento dei guasti e riparazione automatica

Il guasto di un documento non è mai il guasto del fascicolo (regola del
20/12/2026). La classificazione vive in un solo modulo,
`pct/document_intelligence/guasti.py`:

- **guasto del documento** (file assente, permessi, cifrato danneggiato, chiave
  mancante, impronta diversa, PDF corrotto o protetto, immagine illeggibile, OCR
  caduto o fuori tempo, busta firmata o messaggio malformati, file oltre il
  limite, eccezione imprevista dell'estrattore o del catalogo): il lettore chiude
  quel solo documento con ricevuta negativa — codice, motivo in italiano
  (`motivi_lettura.py`), causa tecnica nel campo `causa` e traccia nel log, mai
  nel messaggio — rilascia la prenotazione e prosegue. Un'eccezione sconosciuta
  è del documento (scelta prudente);
- **guasto di sistema** (`guasto_di_sistema`: registro o database non
  raggiungibili — sqlite3, psycopg, psycopg_pool, psycopg2 — anche se avvolti da
  un'altra eccezione, perché si risale `__cause__`/`__context__`; connessione
  rifiutata o interrotta; `MemoryError`; disco pieno, sola lettura, EIO, ESTALE,
  EAGAIN, descrittori esauriti; chiave dei documenti mancante
  `ChiaveDocumentiMancante`; sigillo AES-GCM rifiutato da
  `CHIAVE_RIFIUTATA_CONSECUTIVI` (3) documenti di fila nello stesso giro, che
  risale come `ChiaveRifiutata`): il giro si ferma, la prenotazione in corso
  torna prenotabile senza contare il tentativo (memoria esaurita ed EIO si
  contano, perché possono dipendere dal file) e l'evento riprende con la sua
  attesa crescente. Anche il database bloccato mentre si scrive la ricevuta
  negativa rilascia il token senza contare il tentativo. Il codice
  `reading_timeout` nasce solo dai tipi (`TimeoutError`, timeout dichiarato
  dall'estrattore), mai dalla parola «timeout» nel messaggio.

Nessun documento si ritenta all'infinito: dopo la ricevuta negativa il lavoro è
`failed` e serve un recupero mirato; i motori dell'archivio chiudono come
`non_leggibile` al terzo tentativo; una lettura che non si conclude mai (lettore
caduto, memoria esaurita, fonte sempre «cambiata», ma anche riavvii del
servizio: la prenotazione scaduta non distingue) si chiude al quarto tentativo
con `reading_crashed_repeatedly` senza riaprire il file
(`Prenotazione.tentativi`), sempre come **errore riprovabile**, mai come
`non_leggibile`: «Riprova errori» e, per l'indice, la riparazione notturna la
riprendono azzerando i tentativi. Il catalogo registra la ricevuta `catalogo` in
errore del solo documento non classificato e non lo riprova finché non cambiano
le regole o non lo chiede l'avvocato.

La **riparazione automatica** (`pct/document_intelligence/riparazione/`) non
modifica mai l'originale (art. 20 CAD, art. 3 D.M. 44/2011):

- l'estrattore, quando il contenuto è difettoso, ripara una **copia di lettura**
  in memoria e la rilegge (`strumenti.py`: struttura del PDF con PyMuPDF o pypdf
  (Ghostscript escluso: non si esegue in automatico su documenti di terzi); contenuto della busta `.p7m` anche con firma non valida, che resta
  da verificare a parte; lettura tollerante di `.eml` e `.msg`; immagine troncata
  in PNG; i PDF senza testo passano dall'OCR dell'unico motore). La ricevuta
  `letto` porta `riparazione` con strumento e impronte di originale e copia;
- di notte `web/services/riparazione_documenti_runtime.py` prende le ricevute in
  errore dell'indice e, per codice (`piano.py`), chiede la rilettura del solo
  documento, ricostruisce l'originale cifrato rovinato dalla vecchia riparazione
  UTF-8 (accettato solo se il sigillo AES-GCM lo conferma e se il file non è
  cambiato durante la ricostruzione: inode, data di modifica, dimensione e byte
  si riconfrontano subito prima del cambio di nome; il file danneggiato resta in
  `riparazioni/danneggiati`, eliminato con l'eliminazione definitiva del
  documento e comunque dopo 90 giorni; se l'inventario era stato allineato al
  file rovinato, `Documento.hash_sha256` torna all'impronta verificata dal
  sigillo con il motivo nelle note), oppure segnala ciò che il software non
  deve correggere da solo: permessi (con percorso, proprietario e permessi),
  file assente (con la fonte da cui recuperarlo), chiave dello studio mancante;
- al più tre tentativi a 1, 2 e 4 giorni (`tentativi.py`, registro
  `intelligence/riparazione_documenti.json`); poi la ricevuta resta in errore con
  il motivo, l'esito della riparazione e l'azione per la persona, visibili nel
  pannello «Letture e verifiche». Le ricevute definitive non si riscrivono a ogni
  giro; un giro non riuscito si annota (`ultimo_errore`) e non si ripete prima
  di un'ora.

Prove: `tests/test_guasti_sistema_e_riavvii.py`, `tests/test_guasti_documento_isolati.py`,
`tests/test_guasti_catena_intera.py`, `tests/test_riparazione_documenti.py`.


## Dall'evento al pannello

Caricamento, modifica, rimozione e collegamento PEC aggiornano il contesto del
fascicolo e accodano una generazione in `letture_eventi`. Il worker reclama
quella generazione, prepara soltanto le fonti pendenti e applica i consumatori.
Le riprese con `solo_presidi` saltano la preindicizzazione: devono consegnare
dati già salvati, non riaprire i file.

Un guasto di catalogo, RAG, proposte, economia o altri destinatari controllati
deve produrre un esito strutturato di errore e `PresidiNonDisponibili`.
La coda può quindi riprendere la fase derivata. `feature_disabled` è un esito
distinto; assenza di schema o indisponibilità SQL non sono risultati vuoti
validi. I recuperi periodici residui selezionano incompleti, errori o verifiche
derivate scadute; non autorizzano una lettura positiva per la sola versione.
Fonte: [esiti delle consegne](../web/services/archivio_consegne_esiti.py).

### Matrice dei percorsi collegati

La tabella è un inventario mirato dei percorsi interessati dalla candidata,
non un conteggio di copertura dell'intera applicazione.

| Produttore e fonte | Persistenza proprietaria | Consumatore o consegna | API e superficie collegate |
| --- | --- | --- | --- |
| Indice documentale, documento della revisione corrente | DocumentAI: record, versioni e testi SQL; ricevuta `indice_documentale` | Catalogo, motore documenti e recupero Lex dai testi salvati | `api_v1_documenti_ai`; Documenti, indice Lex e Catalogazione documentale del fascicolo |
| `motore_documenti`, testo corrente del documento | `letture_fatti` e ricevuta per fonte | Modello della causa, presìdi, sintesi del fascicolo | Lettura, Letture e verifiche, quadro e dati derivati |
| `motore_pec`, messaggio e allegati collegati | `letture_fatti`, ricevute per PEC/allegato | Eventi di cancelleria, udienze, termini e riscontri di deposito | Lettura, Comunicazioni e sezioni deposito del fascicolo |
| Ricevute PEC verificate dal gestore, invio e relata | Registro storico SQL e fatti tipizzati | `spedizioni_fascicolo_salvate`, obblighi e presidio notifiche | Obblighi di notifica del fascicolo e presidio globale notifiche |
| Fatto corrente di udienza o termine | `letture_consegne` con revisione semantica e riferimento del destinatario | `consegna_presidi_runtime.consegna_fascicolo` | Agenda, Scadenziario e relative viste di calendario |
| Ricevute di deposito correlate alla busta del fascicolo | Fatti `esito_deposito` e dati di deposito proprietari | `depositi_da_archivio`, `abbina_depositi`, esiti delle udienze | Depositi e attività/scadenze collegate; nessuna equiparazione fra invio e accettazione del deposito |
| Perfezionamento notificatorio corrente e qualificato | Fatto esatto, decisione professionale e prova SQL corrente | Qualificazione nel pannello → `decorrenze_fascicolo` → schede dei termini → compilazione | Letture e verifiche, anteprima Redazione atti, campi delle schede e completamento scadenze di Lex |
| Audit economico già estratto | `sentenza_economic_audits`, eventi e ack di pubblicazione | `consegna_audit_salvato` e riconciliazione CU | Controllo economico sentenze e viste economiche che lo consumano |
| Proposta di definizione e decisione dell'avvocato | Ricevuta `proposta_definizione`; metadati di decisione e ack | `consegna_decisioni`, sintesi e registro probatorio | Proposte/registrazioni nel fascicolo e stato conseguente |
| Testo DocumentAI completo e corrente | Frammenti RAG e ricevuta `rag_locale` | `index_sql_text`, prenotazione del destinatario RAG | Retrieval di Lex sul fascicolo; preparazione degli embedding distinta dalla lettura |
| Snapshot Local Signer preparato e confermato | Piani, blob e risultati nel verticale PEC | Elenco/download dello snapshot, scheda PDF separata e retrieval dedicato | Originali notificati nella tab Documenti; originali e scheda dell'invio collegati da Lex |
| Acquisizione Document Understanding | Archivio forense SQLite, evidenze e registro dei due lettori | OCR forense, analisi della stessa revisione e proiezioni SQL correnti | API esistenti upload/OCR e consultazione Document Understanding |

Proprietari aggiuntivi della matrice:
[DocumentAI](../web/services/document_intelligence_runtime.py),
[consegna presìdi](../web/services/consegna_presidi_runtime.py),
[correlazioni deposito](../web/services/correlazioni_ricevute_archivio.py),
[proposte](../web/services/sentenza_proposte_runtime.py),
[RAG](../web/services/rag_archivio_runtime.py).
I cataloghi `pct/catena/mappa.py` e `web/services/pannelli_pronti_catalogo.py`
dichiarano dipendenze; il solo censimento di una voce non prova che il relativo
pannello abbia ricevuto un dato nuovo.

## Notifica, consegna, deposito e date

Il parser testuale [notifica_atto_l53](../pct/notifica_atto_l53.py) distingue
la mancata consegna dalla consegna positiva e conserva i motivi di ambiguità.
La correlazione testuale non viene promossa a verifica crittografica.
[notifiche_pec_storiche_prova](../pct/notifiche_pec_storiche_prova.py) verifica
le ancore comuni dell'invio e la ricevuta del singolo destinatario:
identità del tentativo, Message-ID originale, PEC normalizzata, atto e hash,
relata e ricevute pertinenti. L'identificativo esterno della ricevuta non
sostituisce quello del messaggio originale.

Una prova completa per un destinatario non chiude gli altri. Una negativa
verificata o un conflitto riguarda la sua correlazione; un'ambiguità delle
ancore comuni impedisce di certificare il tentativo. Invio, consegna e deposito
della prova restano stati distinti. Nessuna ricevuta o data viene ricostruita
dalla sola preparazione del messaggio.

Il loader [notifiche_pec_storiche_fonti](../web/services/notifiche_pec_storiche_fonti.py)
usa il backend core nativo, studio e fascicolo correnti, inventario completo
e impronte delle fonti. Il DTO include `revisione_sql`, derivata dal JSON
salvato, e le dipendenze necessarie al confronto prima di completare una voce.
Un errore SQL deve propagare; non è una lista vuota di prove.

I [fatti delle ricevute](../web/services/notifiche_pec_storiche_fatti.py)
separano `accettazione_pec_gestore`, `consegna_pec_gestore`,
`mancata_consegna_pec_gestore`, gli altri esiti osservati e
`perfezionamento_notifica_pec_gestore`. Conservano destinatario, tentativo,
identificativi e impronte delle ricevute, istante osservato e giorno efficace.
Le sostituzioni generiche dei fatti PEC non cancellano queste prove attribuite.

Per il calcolo, [decorrenze_notifica](../pct/decorrenze_notifica.py) e il
[suo loader SQL](../web/services/decorrenze_notifica_runtime.py) richiedono
la prova corrente e la qualificazione professionale persistita sulla riga
esatta. La sola prova di trasporto non qualifica automaticamente un termine.
`da_notifica` non usa RAC o comunicazione; `da_comunicazione` usa la propria
fonte. Atti, destinatari o tentativi pertinenti con date discordanti richiedono
una scelta esplicita: non si prende arbitrariamente la prima, la minima o la
massima. I parametri di richiesta possono selezionare l'identità, non fornire
flag di fiducia.

La sezione **Decorrenze delle notifiche** di Letture e verifiche presenta
le prove forti correnti con atto, destinatario e fonte. La decisione passa dal
POST dei fatti già esistente: il browser trasmette la revisione attesa, mai un
flag di prova o una dichiarazione di fiducia. Il server ricontrolla permessi,
fonte e ancore prima del commit. Decisione ed evento per i presìdi sono salvati
insieme; le modifiche successive richiedono la nuova revisione.
Fonte: [qualificazione](../web/services/decorrenze_qualificazione_runtime.py).

La stessa fonte alimenta [schede_termini](../pct/schede_termini.py),
[schede_compilazione_runtime](../web/services/schede_compilazione_runtime.py)
e [template_atti_lex_deadlines](../pct/template_atti_lex_deadlines.py).
Il flag `liberi` raggiunge il calcolatore nativo come `free_term`.
Questo raccordo non aggiunge formule legali e non attesta l'applicabilità
universale di una scheda a ogni materia o rito.

## Ripresa delle consegne senza rilettura

- **Agenda e scadenziario:** ack per fatto, destinatario e revisione semantica;
  una correzione del fatto richiede nuova consegna, il solo timestamp di lettura no.
- **Economia:** audit già salvato → eventi mancanti e ack SQL. La transazione
  locale include eventi e ack; un append probatorio precedente a un mancato
  commit si ritrova tramite chiave idempotente. Conferme e rifiuti manuali
  degli eventi non vengono sovrascritti.
- **Proposte:** una decisione aggiorna con CAS i soli metadati della ricevuta,
  conservando `letto_il`, versione e stato positivo. Sintesi, cache e registro
  probatorio mancanti vengono ripresi; il checkpoint storico non nasconde
  una fonte che non ha mai avuto una ricevuta.
- **RAG:** riprende dal testo SQL completo della versione corrente. Il destinatario
  ha una propria prenotazione; nessun fallback all'originale quando il repository
  SQL è guasto. Una nuova estrazione SQL può essere una nuova dipendenza, mentre
  il semplice cambio della versione del modello non riapre un positivo.
- **Prove PEC:** una nuova ricevuta verifica i nuovi byte pertinenti e riusa le
  ancore già salvate della stessa fonte. Dopo il commit si accoda la fase presìdi.
  Una derivazione legacy mancante resta esplicita e richiede recupero mirato.

Fonti: [consegne e revisioni](../pct/registro_letture/consegne.py),
[pubblicazione economica](../pct/sentenza_economic_publication.py),
[consegne delle proposte](../web/services/sentenza_proposte_delivery.py),
[pubblicazione RAG](../web/services/rag_archivio_controller.py).

## Originali notificati e ramo forense

Lo snapshot Local Signer conserva i byte effettivamente preparati per l'invio.
La conferma è legata a piano, digest, attore e prove del messaggio; una modifica
successiva del documento sorgente non cambia lo snapshot. La dicitura
**“(originale notificato)”** è metadato di archiviazione e presentazione:
non riscrive PDF, P7M o firme e non dichiara da sola conformità giuridica.

L'elenco è paginato per piano, mantiene tentativi e destinatari distinti ed
espone mittente/destinatario PEC, CF quando disponibile, Message-ID e istanti
con la loro provenienza. L'ora osservata/registrata non viene spacciata per ora
SMTP certificata. La GET elenco consulta metadati; il download autorizzato
restituisce il blob immutabile e non la copia corrente modificabile.
Fonti: [snapshot](../pct/pec_notification_presidio/local_send_snapshots.py),
[HTTP condiviso UI/Lex](../web/services/local_pec_snapshot_http.py),
[pannello](../frontend/src/components/OriginaliNotificatiPanel.tsx).

Il comando **Scheda dell’invio** scarica un PDF separato con dicitura originale
notificato, impronta, ID della notifica, piano, allegato, Message-ID, PEC, CF
quando registrato e data/ora con fuso italiano. Il PDF deriva soltanto dai
metadati congelati e dai destinatari accettati nello specifico invio; non legge
il BLOB originale. L'osservazione SMTP resta distinta dalle ricevute del gestore
e dal deposito della prova. La scheda è raggiungibile anche da Lex.
Fonte: [scheda PDF](../web/services/local_pec_snapshot_pdf.py).

Il ramo forense usa la factory
[legal_document_ingestion_runtime](../web/services/legal_document_ingestion_runtime.py).
`ocr_forense` e `analisi_forense` sono lettori su richiesta nell'ambito interno
`acquisizione-forense:<document-id>`, con digest reale; non sostituiscono
l'inventario di un fascicolo ordinario. Il POST OCR esistente con retry esplicito
punta la sola fonte negativa. Elaborazione in area temporanea, controllo della
fonte prima/dopo e risultati attribuiti alla revisione proteggono la pubblicazione.
Le viste operative escludono le revisioni superate, che restano nello storico.
L'archivio forense rimane SQLite anche quando il registro letture usa PostgreSQL:
non si dichiara una transazione unica con i file delle evidenze.
Fonti: [controller forense](../legal_document_ingestion/reading_controller.py),
[risultati correnti](../legal_document_ingestion/reading_results.py).

## Archivi SQL e preparazione

| Proprietario | Tabelle rilevanti | Backend e preparazione |
| --- | --- | --- |
| Registro letture | `letture_oggetti`, `letture`, `letture_fatti`, `letture_fascicoli`, `letture_anomalie`, `letture_viste`, `letture_sintesi_fascicolo` | SQLite e PostgreSQL nativi, sempre con ambito studio/fascicolo |
| Controller fonti/eventi | `letture_eventi`, `letture_lavori`, `letture_controller_versione` | Preparazione versionata prima dei worker; `recovery_generation` appartiene ai lavori |
| Controller consegne | `letture_consegne`, `letture_consegne_lavori`, `letture_consegne_versioni` | Prenotazione per destinatario e revisione semantica del fatto |
| Core DocumentAI | `fascicolo_documenti_ai`, `fascicolo_documenti_ai_versioni`, `fascicolo_documenti_ai_testi`, `fascicolo_documenti_ai_audit` | Schemi SQLite/PostgreSQL del proprietario DocumentAI |
| Core prove notifiche | `notification_historic_checks`, `notification_cases`, `notification_recipients`, `notification_messages`, `notification_receipts`, `notification_relata`, `notification_proof_bundles`, `notification_evidence_links` e tabelle probatorie associate | Backend core dello studio, distinto dal verticale PEC |
| Verticale PEC / snapshot | `pec_local_send_schema`, `pec_local_send_plans`, `pec_local_send_blobs`, `pec_local_send_results` | SQLite/PostgreSQL del repository PEC; schema snapshot versione 1 |
| Economia sentenze | `sentenza_economic_audits`, `fascicolo_economic_events`, `contributo_unificato_audits`, `sentenza_economic_audit_events` | SQLite/PostgreSQL; gli ack riusano la tabella eventi esistente |
| Acquisizioni forensi | `documents`, `document_versions`, `document_ocr_runs`, `document_ocr_tokens`, classificazioni/entità/eventi, `lex_index_jobs`, `lex_document_chunks` ed evidenze | Archivio proprietario SQLite; registro dei lettori separato |
| Recupero RAG | Frammenti e coda embedding del servizio locale già proprietario | Il controller conserva claim/receipt nel registro; non sposta i vettori nel core |

I nomi in tabella non sono un elenco di migrazioni da applicare manualmente.
La preparazione usa i writer proprietari. Su un archivio esistente,
**backup verificato prima di qualsiasi DDL**: se il backup o la verifica
falliscono, schema e avvio dei worker restano bloccati.

[prepare_core_reading_schemas](../tools/prepare_core_reading_schemas.py) verifica
prima gli schemi e, quando serve, crea una copia core fresca per DocumentAI e
prove storiche. Per SQLite verifica anche l'integrità della copia.
[prepare_reading_runtime](../tools/prepare_reading_runtime.py) coordina la
preparazione del core, del registro e degli snapshot. Il verticale PEC ha
il proprio backup: la copia del core non lo sostituisce.
Il ramo economico/proposte di questa candidata non introduce nuove tabelle.

Le GET e i loader consultivi interessati aprono gli archivi nativi senza
provisioning. Schema assente, schema non preparato ed errore SQL devono
rimanere riconoscibili; non è ammesso deviare da PostgreSQL verso un file
SQLite di ripiego. I digest e le identità del tenant si risolvono dal contesto
proprietario, non da valori arbitrari del browser. Il risolutore verifica
anche la configurazione grezza, prima che una property storica possa
normalizzarla in SQLite. Le ricevute del vecchio owner generico non vengono
trasferite automaticamente a uno studio canonico; una collisione esplicita
impedisce il nuovo accesso all'originale. Un'identità dichiarata deve risultare
dai metadati server, non da un UUID generato durante la deserializzazione.

## Superfici e verifica

Gli ingressi documentati comprendono lo stato
`GET /api/v1/ui/fascicoli/<id>/letture`, i comandi POST di aggiornamento e
decisione dei fatti/anomalie, il catalogo documentale, gli obblighi-notifica,
le schede economiche e l'anteprima Redazione atti. Il pannello nuovo
Originali notificati usa
`GET /api/v1/ui/notifiche-legali/originali-notificati` e il download
`.../originali-notificati/<plan>/<attachment>?fascicolo_id=<id>`.
La scheda separata usa
`.../originali-notificati/<plan>/<attachment>/scheda.pdf?fascicolo_id=<id>`.
Document Understanding conserva gli ingressi esistenti
`POST /api/documents/upload` e `POST /api/documents/<id>/ocr`.

Il catalogo degli endpoint e i componenti dichiarano il collegamento;
servono ancora risultati riferiti allo stesso insieme di sorgenti per
affermare il funzionamento integrato. Un aggiornamento della cache o una
risposta HTTP 200 non dimostrano, da soli, lettura completa, chiusura di un
adempimento o correttezza del calcolo.

Le regressioni dedicate sono indicate nel
[contratto dei controlli](reading-controller-contracts.md).
La prova browser prevista usa dati sintetici, app nativa, API di business reali,
URL autorizzati e verifica dei byte dello snapshot, anche dopo la modifica
dell'originale. Non equivale a un collaudo dello studio in produzione.

### Evidenza isolata già acquisita: backup e pulizia

Il [job 148203446036 del run 48275317693](https://github.com/antmm2605/IUSENTRA/actions/runs/48275317693/job/148203446036)
riporta **203 passed in 16.53s** per i cinque moduli
`test_hetzner_structured_backup`, `test_hetzner_backup_publication`,
`test_hetzner_backup_retention`, `test_hetzner_post_deploy_cleanup` e
`test_hetzner_cleanup_build_cache`. È un'esecuzione isolata effettiva su runner.
Questo riscontro riguarda quel perimetro e quei sorgenti: non certifica la
suite del controller candidato, il backup di un archivio reale o il deploy.

## Documentazione storica

Le osservazioni quantitative e i verbali riportati nelle precedenti revisioni
di questo documento restano consultabili nella
[versione precedente del registro](https://github.com/antmm2605/IUSENTRA/blob/7df5f307c34fea470edafa44e182c8d2b04c9d8b/docs/REGISTRO_LETTURE.md).
Non vengono trasferiti come prova della candidata corrente: riguardano le
versioni, i percorsi e i dati dichiarati in quei verbali.
