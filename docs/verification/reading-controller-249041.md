# Letture incrementali e prove processuali — verifica 2.490.41

## Esecuzione effettiva

- Runner: https://github.com/antmm2605/IUSENTRA/actions/runs/48302404758
- Baseline: 7df5f307c34fea470edafa44e182c8d2b04c9d8b
- Candidata: overlay di blob immutabili elencati nella ricevuta dell'esecuzione.
- Riproduzione: 15 regressioni causali con asserzioni fallite sulla baseline; zero errori di raccolta.
- controller-contracts: 733 casi; 0 failure, 0 errori, 0 skip.
- affected-regressions: 632 casi; 0 failure, 0 errori, 0 skip.
- integration-regressions: 193 casi; 0 failure, 0 errori, 0 skip.
- SQLite e PostgreSQL reali: nessuno skip ammesso nei contratti nuovi; pg_dump della stessa versione maggiore.
- Typecheck, contratti JavaScript, build React, provenienza degli asset e browser Chromium eseguiti nello stesso job.

## Contratti implementati

| Esigenza | Proprietario e verifica |
|---|---|
| Ricerca autorizzata prima della quota | GlobalSearchRepository, policy HTTP/Lex comune; FTS/LIKE e paginazione restano in regressione. |
| Lettura una sola volta per revisione | Registro per studio/fascicolo/fonte/impronta/motore; prenotazione prima dell'I/O, esito persistente, lease e fencing. |
| Documento invariato | Riuso del testo e dell'esito positivo; una versione del programma non autorizza da sola la riapertura dell'originale. |
| Documento modificato | Cambia solo la revisione della fonte interessata; il vecchio lavoratore non può pubblicarla come corrente. |
| Pannelli e destinatari SQL | Consegne con ricevuta persistente, identità stabile e ripresa dopo errore; il recupero dei derivati non rilegge le fonti positive. |
| Fatti processuali | Date tipizzate, fonte, revisione, verifica e prove; accettazione, consegna, esito negativo e perfezionamento sono distinti. |
| Notifica già eseguita | Correlazione forte atto, tentativo e destinatario, confronto della revisione prima del commit, completamento e audit atomici. |
| Deposito della prova | Rimane distinto dal completamento dell'invio/consegna; destinatari parziali non chiudono gli altri. |
| Originali notificati | Byte immutabili, SHA, PEC, data/ora, CF, Message-ID e ID notifica; scheda PDF separata con riferimenti congelati, senza modificare i byte firmati. |
| Conferma interrotta | Riprova la pubblicazione dello stesso invio; un esito di trasporto incerto non autorizza una ritrasmissione automatica. |
| Consultazione Lex | Testi salvati e riferimenti SQL; niente OCR, indicizzazione o fallback agli originali nella domanda dell'avvocato. |
| RAG e pubblicazione differita | Claim del solo derivato; un errore del destinatario resta recuperabile dal testo SQL già letto. |
| OCR ordinario e acquisizione forense | Prenotazione prima dei byte, staging e pubblicazione della revisione corrente, storico e decisioni preservati. |
| Economia e proposte | Ripresa dalle analisi SQL e ricevuta degli effetti; una mancata consegna non autorizza una nuova lettura della sentenza. |
| Calcolatori e compilazione | Qualificazione professionale raggiungibile dal pannello, prove correnti associate al destinatario e all’atto, distinzione fra comunicazione e notifica, giorni liberi trasmessi al calcolatore. |

Matrice dei produttori e dei pannelli: `docs/reading-controller-contracts.md`. Il gate permanente usa quattro shard, PostgreSQL reale e limite di cinque minuti per comando pytest; i contratti nuovi non possono passare con skip.

## Confini delle prove

Gli archivi, i messaggi, i certificati di prova e i destinatari del collaudo sono sintetici. Non sono state inviate PEC reali. Il riscontro locale di invio non è una RAC o RDAC. Il calcolo di termini richiede l'evento pertinente e la sua qualificazione; una ricevuta non autorizza la scelta arbitraria di una data o di un destinatario. Le decisioni professionali già modificate non sono sovrascritte.

Questa preparazione crea blob e prove, senza modificare main o installare sul server. La consegna richiede successivamente CI completa sul commit pubblicato, deploy, confronto dello SHA in esecuzione e ricevuta della manutenzione. Il probe in produzione usa dati temporanei sintetici e verifica le barriere anonime: non è una verifica dei contenuti riservati di tutti i fascicoli reali.

## Correzione collegata successiva alla preparazione

La revisione finale normalizza soltanto la chiave di ordinamento delle bozze
quando la data di creazione SQL è nulla; conserva il valore storico e tutte le
righe persistite. La regressione
`test_bozze_sql_con_data_creazione_nulla_si_ordinano_senza_modificare_le_fonti`
usa due bozze nella stessa data, con creazione nulla e nota, e verifica due
caricamenti senza scritture. Questa prova appartiene alla CI del commit
pubblicato, nei gruppi permanenti letture e coverage, e **non è compresa nei
conteggi del preparatore riportati sopra**. Il deploy richiede anche tutti e
quattro i job nativi delle letture conclusi con successo sullo stesso SHA.

## 9 dicembre 2026 — riparazione della CI prima del rilascio

Il deploy [48306452051](https://github.com/antmm2605/IUSENTRA/actions/runs/48306452051)
del commit `4ef8e3021ab18598a888b32254c0ea16abf46af3` si è fermato
nel controllo della CI richiesta: accesso SSH, misura dello spazio, backup,
build e verifiche sul server sono stati saltati. Questo tentativo non fornisce
quindi evidenza di esaurimento del disco. La precedente versione 2.490.40 è
stata osservata ancora pronta via HTTPS il 9 dicembre alle 15:36, ora italiana.

Sono stati risolti i tre difetti effettivamente segnalati dai job:

- La mappa della sicurezza degli endpoint è stata rigenerata dal suo generatore:
  include le tre rotte autenticate degli originali notificati, senza cambiare
  le regole di autenticazione.
- Le fixture dell'archivio e della consegna delle parti rispettano i contratti
  correnti: lo storico rimane immutabile, una fonte superata non pubblica nuovi
  fatti e la consegna usa il registro del contesto applicativo dello studio.
  Il nuovo inventario dei test è prodotto dal generatore canonico.
- L'identità volatile delle connessioni PostgreSQL usa CMAC AES-256 con chiave
  casuale, evitando un digest deterministico del DSN contenente credenziali.
  L'identità serve soltanto ai confronti dei contesti di pubblicazione e
  consegna: non modifica impronte documentali, schema o dati persistiti.
  Restano distinti credenziali, utente, opzioni e thread; istanze equivalenti
  nel medesimo processo restano equivalenti. Due nuovi interpreti indipendenti
  producono identità diverse. Non sono state aggiunte esclusioni CodeQL.

Prima della riparazione, la regressione sull'identità riproduceva il digest
uguale fra interpreti. Dopo la riparazione sono stati eseguiti localmente
67 test del gruppo qualità, 57 su sicurezza/scadenze/gate e 16 sul controller
e sulle consegne SQLite, senza failure o errori. Le 12 varianti PostgreSQL del
modulo controller sono state saltate in locale per assenza del DSN: non sono
una prova del backend PostgreSQL. Anche la regressione della data di creazione
nulla delle bozze è stata effettivamente eseguita nel gruppo dei 57 test.

La successiva esecuzione congiunta, a sorgenti stabilizzati, ha confermato
140 test passati, 12 varianti PostgreSQL saltate, zero failure ed errori in
20,891 secondi. Mappa endpoint, inventario dei test, Ruff sui file modificati
e controllo degli spazi del diff sono passati. Questi 140 casi ripetono i
gruppi sopra e non si sommano ad essi come nuove prove indipendenti.

L'ambiente locale usa Python 3.12.16 e cryptography 49.0.0; il lock Linux
Python 3.12 della release richiede cryptography 50.0.2. Questi risultati non
sostituiscono la CI sullo SHA finale con le dipendenze governate, CodeQL e i
quattro job nativi SQLite/PostgreSQL obbligatori. Non sono stati ridotti gate,
soglie, copertura o requisiti di deploy. La 2.490.41 rimane la release in
preparazione, non ancora attestata sul server in questa nota.

### Capacità da misurare durante il deploy

L'ultima misura conservata della release 2.490.40, alle 12:25 ora italiana,
riporta 38.826.622.976 byte liberi; è un dato storico, non una nuova misura del
server. Il backup strutturato verifica lo spazio per database, evidenze
tecniche e 2 GiB di riserva, pubblica e verifica la nuova copia, quindi applica
la retention conservandone una valida. L'ultimo inventario richiedeva
31.675.481.331 byte per il nuovo backup. La build successiva richiede, con i
budget predefiniti e i percorsi sullo stesso volume, 25 GiB liberi. Le due
fasi sono sequenziali e devono usare l'inventario fresco del nuovo tentativo.

La chiusura del rilascio richiede le ricevute di pulizia selettiva e backup,
lo stesso SHA nei quattro servizi, le loro condizioni di salute, HTTPS e il
probe SQL del registro reale. `schema_pronto` non equivale a `letture_complete`
e il probe non certifica da solo tutti i pannelli. Nessuna eliminazione
generica di volumi, documenti o ultime copie di sicurezza è prevista.
