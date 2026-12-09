# Contratti del controller delle letture

**Stato: codice della candidata 2.490.41.** Questa scheda descrive gli invarianti
e le prove da associare all'insieme esatto dei sorgenti. Non è un verbale di test
eseguiti, un'autorizzazione al deploy o una certificazione di conformità.
La [mappa operativa](REGISTRO_LETTURE.md) riporta produttori, SQL e superfici.

## Identità e autorizzazione del lavoro

| Oggetto | Identità e controllo |
| --- | --- |
| Studio | Configurazione grezza e contesto nativo verificati prima della factory; PostgreSQL configurato non ripiega su SQLite dopo un errore |
| Fonte | Studio, fascicolo, tipo, ID e impronta corrente; la versione del lettore è metadato |
| Ricevuta legacy ambigua | Una ricevuta attribuita a un owner non dimostrato impedisce nuove aperture; nessun trasferimento implicito fra studi |
| Lettura | Fonte più lettore; solo `ACQUISITA` autorizza l'esecuzione con token valido |
| Evento | Studio, fascicolo, generazione, worker e lease; un proprietario superato non finalizza |
| Recupero | Bersaglio negativo corrente e `recovery_generation`; non comprende successi estranei |
| Consegna | Destinatario, fatto e revisione semantica; cambiamenti del solo orario non invalidano l'ack |
| Prova notificatoria | Atto/hash, tentativo/Message-ID, destinatario/PEC e ancore verificate; nessuna chiusura per somiglianza |

L'acquisizione e la pubblicazione sono operazioni diverse. Si verifica la
prenotazione prima dell'effetto e di nuovo al commit. Per fatti e ricevuta del
medesimo registro è disponibile una transazione SQL locale. Se il destinatario
vive in altro database o nel filesystem, si usano controllo di revisione e
idempotenza: non si promette un commit distribuito.

## Lettura, esito giuridico e consegna

| Stato osservato | Comportamento richiesto |
| --- | --- |
| Positivo corrente | Riuso anche dopo un cambio versione; nessuna apertura originale |
| Fonte cambiata | Nuovo lavoro soltanto per quel documento/revisione |
| Errore o parziale corrente | Visibile e incompleto; ripresa della fonte solo con recupero autorizzato |
| Nuova dipendenza SQL | Riesame del destinatario pertinente, per esempio testo completo arrivato per RAG |
| Ricevuta negativa PEC verificata | Lettura tecnicamente riuscita, risultato notificatorio negativo |
| Destinatario SQL indisponibile | `PresidiNonDisponibili`; ripresa dei presìdi senza nuova estrazione |
| Lease o fonte superata | Nessuna pubblicazione e nessun falso esito negativo dell'attuale fonte |
| Prova di notifica completa per uno dei destinatari | Aggiornamento del solo destinatario coperto; globale ancora parziale |
| Sola preparazione o sola accettazione PEC | Non attesta consegna, deposito della prova o decorrenza qualificata |

Il checkpoint di fascicolo non è la ricevuta di ogni documento. Un positivo
storico non si riapre per aggiornare la regola; una derivazione mai prodotta
resta invece un lavoro distinto da completare. Le decisioni manuali si
aggiornano con CAS dei metadati e mantengono la ricevuta di lettura positiva.

## Confini dei principali consumatori

- **Agenda/scadenziario:** `letture_consegne` e revisione del fatto accompagnano
  il riferimento della voce creata. Una correzione richiede una nuova consegna.
- **Notifiche:** `notification_historic_checks` e inventario corrente alimentano
  i consumer; `revisione_sql` serve al confronto prima della chiusura. Invio,
  esito del singolo destinatario e deposito della prova restano separati.
- **Qualificazione delle decorrenze:** la sezione dedicata di Letture e verifiche presenta
  soltanto prove forti correnti, con atto, destinatario e fonte. Il POST esistente
  verifica permessi e revisione; decisione ed evento per i presìdi sono atomici
  nel registro. Replay identico non duplica l'evento; prova superata non viene accettata.
- **Termini/atti:** `decorrenze_fascicolo` rilegge solo le righe SQL autorevoli;
  richiede la qualificazione professionale della prova corrente per atto e
  destinatario. Discordanze non si risolvono scegliendo min/max. `liberi`
  passa al calcolatore esistente; nessuna formula nuova nasce dal controller.
- **Economia/proposte:** audit e decisioni salvati consentono di riprendere
  eventi, sintesi e log mancanti; ack SQL e append probatorio sono idempotenti.
- **Lex/RAG:** testo SQL completo e corrente, claim del destinatario e nessun
  ripiego sul file originale per nascondere un guasto del repository. Il lettore
  SQL supporta il contesto applicativo dello studio singolo; per più studi
  richiede sempre il proprietario risolto dal server. La configurazione grezza
  è validata prima dei profili storici, anche per alias supportati.
- **Originali notificati:** piano/digest/attore e prova di conferma delimitano
  lo snapshot. Il download restituisce quei byte, anche se la fonte è cambiata.
  Una scheda PDF separata riporta i metadati congelati e i soli destinatari
  accettati; non legge i BLOB originali, non modifica le firme e non è una RAC/RdAC.
- **Forense:** ambito `acquisizione-forense:<id>`, lettori `ocr_forense` e
  `analisi_forense`; risultati correnti separati dallo storico. Il retry OCR
  esplicito riguarda la singola fonte, non i fascicoli ordinari.

## Schema e avvio

`tools/prepare_core_reading_schemas.py` prepara DocumentAI e storico notifiche
sul core dopo una copia fresca verificata quando necessaria.
`tools/prepare_reading_runtime.py` coordina registro e verticale PEC; la copia
del core non vale come backup del verticale PEC. Nessun DDL deve precedere
il backup attestato. Readiness in sola lettura prima dei worker; schema
assente e backend guasto devono restare errori riconoscibili.

Le nuove consegne economiche riusano `sentenza_economic_audit_events`; i metadati
di decisione delle proposte riusano `letture.esito_json`. Il ramo forense
conserva il proprio archivio SQLite e usa il registro nativo separato.
L'elenco delle tabelle e dei relativi backend è nella mappa operativa.

## Prove associate, senza anticiparne l'esito

| Contratto | Test dedicati |
| --- | --- |
| Fonti, claim, concorrenza e recupero su più lotti | `test_registro_letture_controller41`, `test_archivio_letture_controller41` |
| Contesto tenant/backend e assenza di fallback | `test_registro_letture_context41`, `test_registro_letture_raw_config41`, `test_registro_letture_legacy_owner41`, `test_studio_readonly_context41` |
| Prove PEC, negativi, dipendenze e fatti tipizzati | `test_notifiche_pec_storiche_sql`, `test_notifiche_pec_storiche_incrementali`, `test_notifiche_pec_storiche_fatti` |
| Qualificazione corrente → calcolo → compilazione | `test_decorrenze_notifica41`, `test_decorrenze_notifica_runtime41`, `test_decorrenze_qualificazione_http41`, `test_schede_compilazione` |
| Audit salvato ma consegna fallita; append prima del commit | `test_sentenza_consegne41`, `test_sentenza_economic_context41` |
| Decisione manuale, CAS, lease, storico, singolo documento | `test_sentenza_proposte_consegne41`, `test_sentenza_proposte_definizione`, `test_sentenza_automatica` |
| Snapshot HTTP, ACL, byte immutabili e scheda PDF | `test_local_pec_snapshots`, `test_local_pec_snapshot_http`, `test_local_pec_snapshot_pdf` |
| Acquisizione forense, riuso e revisione | `test_legal_document_controller41`, `test_legal_document_ingestion` |

Le fixture PostgreSQL richiedono un database sintetico configurato con
`IUSENTRA_TEST_PG_DSN`; uno skip non conta come prova PostgreSQL.
I test devono essere raccolti in gruppi entro il timeout del runner e legati
al manifesto dei blob realmente applicati. I quattro job delle letture sono
richiesti anche dal manifest `.github/required-checks.json`: la sola presenza
nel workflow non autorizza il deploy. `test_reading_required_gates41` verifica
il rifiuto di shard mancanti, saltati, annullati, falliti o ancora in corso. Per la riproduzione causale
economica il nodo è
`test_sentenza_consegne41.py::test_audit_salvato_senza_eventi_riprende_senza_analizzare_la_sentenza[sqlite]`.

Il browser nativo previsto da `tools/check_reading_release_browser.py`
verifica il pannello Originali notificati, paginazione, permessi, errori,
download, scheda PDF e immutabilità della fonte su formati desktop/tablet/mobile.
Il percorso aggiuntivo qualifica una decorrenza dal pannello nativo e verifica
il riuso della stessa data in compilazione e Lex, compreso il rifiuto delle prove superate.
Il probe `deploy/hetzner/verify_reading_registries.py` è un controllo separato
di soli contatori SQL: non legge originali e non certifica i pannelli né la
revisione semantica di ogni consegna. Va indicato come eseguito soltanto dopo
aver acquisito il relativo risultato sul target.

La distinta prova isolata di 203 test backup/pulizia è riportata, con il link
al job reale, in [Registro delle letture](REGISTRO_LETTURE.md#evidenza-isolata-già-acquisita-backup-e-pulizia).
Non viene sommata alle prove del controller o a quelle di produzione.
