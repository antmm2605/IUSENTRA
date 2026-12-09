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

## 9 dicembre — esito della CI estesa e pacchetto del firmatario

La [CI del commit b42edc29](https://github.com/antmm2605/IUSENTRA/actions/runs/48329272105)
ha superato lint, sintassi, mappe generate, governance e smoke. I quattro job
obbligatori delle letture hanno eseguito PostgreSQL 16.16 reale: 735 casi nativi
e 815 regressioni, per 1.550 esecuzioni senza failure, errori o skip. I job sono
148398919508, 148398919548, 148398919952 e 148398919439. Questi risultati non
rendono verde l'intera CI: gli shard core, E2E e coverage hanno esposto ulteriori
difetti e fixture da riallineare prima del rilascio.

[CodeQL sullo stesso commit](https://github.com/antmm2605/IUSENTRA/actions/runs/48329272023)
è passato: l'artefatto SARIF 16299161380, SHA-256
`d3cefb881c874b09249447a3d036ebb1d42068b874adc591e3b9104ef76c0695`,
contiene quattro risultati, nessuno bloccante, e nessun rilievo
`py/weak-sensitive-data-hashing`. È il gate sul SARIF prodotto dal job;
non è una dichiarazione di chiusura di un alert pubblicato nel servizio
GitHub Code Scanning. Sono passati anche Quality Overlay, frontend e supply chain.

La distribuzione del Local Signer conteneva ancora moduli precedenti. È stata
preparata la versione 1.6.141, necessaria perché il client riconosca
l'aggiornamento. Il [job Windows nativo 48339031108](https://github.com/antmm2605/IUSENTRA/actions/runs/48339031108)
ha costruito gli EXE con IExpress e superato 80 test senza errori o skip,
compresi estrazione del pacchetto, allineamento dei moduli e protocollo degli
snapshot PEC. Il trasporto SMTP è sintetico e il collaudo non installa il
firmatario sul PC dell'avvocato.

L'artefatto 16303810295 ha SHA-256
`80491cfd6d258fd21f7ce958b940c674abcc9af73eba20a7ca5ce87e98fabec1`.
I due EXE, versionato e alias, sono identici: 434.176 byte e SHA-256
`c0969c8bfb7048b37c4d13026d6bf437dcb3951f7c35070361be358e0809e291`.
Le impronte dei 22 file sorgente usati dal job coincidono con quelli acquisiti
nella candidata. La ricevuta completa è
`docs/verification/local-signer-1.6.141-windows.json`.
Gli installer Unix sono stati corretti nel generatore per mantenere shebang,
indentazione e delimitatori degli script validi; due regressioni causali
falliscono sul generatore precedente. Il controllo integrato Linux di
pacchetti, generatore e prove d'invio passa con 29 test senza skip.

Le fixture dei consumer CRM, preparazione udienza, sito studio, economia e
schede Lex hanno riprodotto 20 fallimenti prima dell'allineamento al contesto
del registro. Ora i cinque moduli completi passano: 107 test, una variante
PostgreSQL saltata localmente per assenza del DSN. Le conferme del sito usano
proprietari e percorsi nativi separati; una conferma di uno studio non esiste
nel registro dell'altro, rimane consumabile dal proprietario e non viene
consumata dal tentativo esterno. Restano verificate revisioni, permessi,
salvataggi dopo conferma e assenza di analisi documentali nelle consultazioni.

La nuova candidata richiede nuovamente tutti i gate sul suo SHA finale:
le prove di b42edc29 e del preparatore Windows non attestano un nuovo deploy.

## Verifiche, cache e riuso delle prove PEC

Il ciclo notturno poteva completare i presidi e poi aspettare la propria
prenotazione ancora attiva durante la preparazione della scheda. Ora il
completamento di quel solo claim e la scheda condividono la transazione:
un errore della cache annulla entrambi; una nuova richiesta rimane pendente.
Il confronto usa worker, generazione, lease, studio e fascicolo. La conferma
SQL usa `RETURNING` per essere compatibile anche con l'adapter PostgreSQL.

La cache nativa Lettura usa SQL come unica fonte autorevole. Le regressioni
hanno riprodotto sia la pubblicazione anticipata in memoria prima del commit,
sia il ritorno di una voce vecchia con la stessa chiave, sia una race in cui
un lettore concorrente ripopolava la memoria dopo l'invalidazione. Il lookup
SQL puntuale elimina queste repliche incoerenti; un errore o un'assenza del
dato produce un cache miss. La pubblicazione rifiuta anche un registro,
uno studio o un fascicolo diversi dalla prenotazione corrente.

Il testo indicizzato dell'EML comprende gli allegati, ma la busta non è
trattata come se fosse essa stessa il provvedimento giudiziario. Il PDF
allegato continua a essere esaminato e ad alimentare la proposta e il credito.
Il vecchio consumer `notifiche_storiche_archivio` riapriva gli EML a ogni giro:
ora proietta le spedizioni correnti già provate dal motore PEC incrementale,
con controllo delle impronte, del proprietario e dell'inventario. Aggiorna il
solo proprio campo e conserva gli altri fatti PEC. La mancanza o l'obsolescenza
della prova SQL non mantiene un precedente riscontro positivo.

Il bundle locale conclusivo comprende 80 test passati, nessun errore,
fallimento o skip, in 54,33 secondi. Nove parametrizzazioni PostgreSQL sono
state esplicitamente deselezionate nel solo comando locale per assenza del
DSN: restano obbligatorie nella CI nativa. Il nuovo test di pubblicazione
presidi usa la fixture SQLite/PostgreSQL del file già incluso in tale gate.
JUnit `night-final-all.xml`: SHA-256
`c54ebf70f24502cbcd91de1541b87aa10bc91dbd378ba0846067f72fbdbea342`.
Manifesto dei nove file del bundle: SHA-256
`8e05a11c933a1a1b9928c79165d0fb192485e58abe13ceb4f779a4235855e657`.
Flake8 configurato, Ruff fatal e controllo del diff passano.

La prova del giro completo include un passaggio successivo con zero
riaperture EML. Le prove PEC usano il produttore incrementale e una CA
sintetica, non messaggi reali dello studio. Nella catena notturna il trasporto
AI è esplicitamente sintetico, mentre code, prenotazioni, worker e repository
sono nativi; nessun modello viene scaricato dal collaudo.

## Migrazione, destinatari e letture PDF complete

La preparazione governata del controller usa ora la versione
`letture-controller-2`. La migrazione conserva fatti, ricevute, indici,
trigger e decisioni professionali e aggiorna insieme i vincoli e il marcatore
di versione. Il backup precede il DDL. Nessuna consultazione migra lo schema.
Una revisione indipendente ha riprodotto la perdita di una relazione esterna
SQLite con `ON DELETE CASCADE`: ora tutte le ricostruzioni controllano prima
le dipendenze esterne e, se non gestibili, rifiutano la migrazione lasciando
dump, righe e collegamenti invariati. Il gruppo conclusivo passa con 43 casi
e una variante PostgreSQL non eseguita localmente. JUnit
`reading-migration-v2-reviewed-green.xml`, SHA-256
`38862732ae72de0fc79b9da38100960dc8383ab13013dd358809e6fb0dc19b80`.

Il presidio notifiche conserva PEC e codice fiscale delle parti native,
separatamente dalle proiezioni testuali dei nomi. Non deduce l'identità dal
solo nome o dall'intestazione di un messaggio. Una proiezione parziale o
ambigua mantiene la verifica aperta; non viene escluso il tredicesimo
destinatario. Per i ruoli già previsti dal catalogo, come l'appellato, riusa
la politica del provvedimento quando la fonte e il localizzatore coincidono
in modo univoco. Una regola trovata in un altro allegato non viene trasferita.
Un invio con esito negativo seguito da una ricevuta tardiva discordante
mantiene il conflitto da verificare. Il gruppo passa con 78 test e otto
varianti PostgreSQL non eseguite localmente. JUnit
`pec-profile-and-conflicts-green.xml`, SHA-256
`89c51b51b52e96d31131de70a69a052a13748ae0dbd422347837c36b34bc9bad`.
Queste correzioni riusano le regole del prodotto: non introducono nuove
regole giuridiche né attestano la validità di una notifica reale.

Il lettore asincrono delle scadenze PDF prenota la singola fonte e verifica
studio, backend, catalogo e impronta prima di pubblicare. Gli originali
cifrati conservano sia l'impronta dei byte archiviati sia quella del testo
in chiaro; gli errori restano esiti negativi persistenti e il recupero
esplicito riguarda soltanto la fonte richiesta. Le consultazioni successive
leggono gli esiti SQL senza riaprire l'originale e senza scrivere il registro.

La lettura asincrona copre tutte le pagine fisiche del PDF. Usa il testo
nativo dove sufficiente e il motore OCR esistente sulle singole pagine
scansionate, conservando il numero della pagina originale. La regressione
ha riprodotto il falso successo sia su un PDF misto con pagina bianca
intermedia e data nell'ultima immagine, sia su un PDF scansionato con un
limite OCR di una pagina. I due casi ora passano con Tesseract reale, una
sola apertura dell'originale e nessuna nuova apertura nei due polling
successivi. Una pagina non elaborata non diventa un successo.

Il gruppo finale comprende 17 casi, zero failure, errori o skip, in 37,193
secondi: i 13 test del worker, i due dell'importatore PDF e i due consumer
Lex pertinenti. JUnit `scadenze-pdf-final-complete-green.xml`, SHA-256
`2c753efa483f71e40637fc40b1c5e5c1fb6d80f49f0c75d9d067ffc429c92b12`.
Il budget di 600 secondi è controllato tra le pagine e prima/dopo l'OCR;
la singola chiamata OCR mantiene i timeout nativi e non viene terminata
forzatamente al secondo 600. La prenotazione è rinnovata durante
l'avanzamento. La CI installa esplicitamente Tesseract e i dati eng, osd e
ita nei job nativi, core e coverage, mantenendo la stessa preparazione nella
baseline. I test usano eng e non scaricano modelli AI.

### Recupero delle ricevute PDF storiche con errore esplicito

Il vecchio gestore delle eccezioni registrava come `letto` l'esito
`{"candidati": [], "errore": "documento non leggibile"}`. Tre regressioni
hanno dimostrato che quella ricevuta era conteggiata come positiva e non
recuperabile. La classificazione condivisa riconosce esclusivamente tale
combinazione nel lettore `scadenze_pdf`; la consultazione e i contatori la
presentano come errore senza scrivere nel registro.

Soltanto il recupero esplicito della fonte o del fascicolo normalizza quella
ricevuta nella medesima transazione della richiesta, controllando fonte
corrente ed esito precedente. Le versioni dei motori, le guardie dei positivi
e il worker non cambiano. Le prove verificano rollback, isolamento di studio,
fascicolo e motore, immutabilità del positivo adiacente, una sola apertura
della fonte recuperata e polling successivi senza letture o scritture.

Il gruppo successivo comprende 34 test passati e 14 varianti PostgreSQL non
eseguite localmente, zero failure ed errori, in 39,611 secondi. Comprende
anche i casi PDF sopra: non va sommato a essi come insieme disgiunto.
I due nuovi casi PostgreSQL sono nel controller già incluso nel gate
`reading-native`. JUnit `scadenze-pdf-storico-complete-green.xml`, SHA-256
`284333f0655c34d8ccb9f3dba8fe60594e94e47ba339da1d142b4cab44b5895f`.
Il riconoscimento non invalida altre ricevute storiche e non avvia riletture
automatiche dei documenti già acquisiti correttamente.

I controlli statici finali hanno superato Ruff con la selezione CI e Flake8
configurato; i sei casi del contratto CI raggiungono il 100% di copertura
del relativo modulo. Diciassette controlli mirati del packaging, `bash -n`
sugli installer reali e il confronto dei 22 input Windows sono passati.
Le sole modifiche al workflow CI installano i quattro pacchetti Tesseract
nei quattro gruppi di job previsti; non alterano gate o soglie.

## Capacità Hetzner misurata il 9 dicembre alle 17:14

La [diagnosi in sola lettura 48346440657](https://github.com/antmm2605/IUSENTRA/actions/runs/48346440657)
è terminata con successo sul commit `165b8eeef49c48eadfba322cef7fe23358c4b6db`.
La misura è del 9 dicembre 2026, 17:14:21–17:14:26 in Europe/Rome.
Repository, backup, temporanei e Docker condividono il dispositivo 2049.
Docker dispone di 37.690.580.992 byte liberi e 18.004.708 inode disponibili;
il budget ordinario della build sullo stesso volume è 26.843.545.600 byte.
Il confronto è positivo al momento della misura, ma non sostituisce il
preflight del deploy né verifica eventuali configurazioni diverse dai default.

Docker riporta 16 immagini, 15 attive, 19 container di cui 13 in esecuzione,
nessun volume Docker e nessuna cache di build. Gli 8,1 GB indicati come
recuperabili sono una stima del daemon: ogni eliminazione deve ancora
verificare riferimenti e protezioni. Le immagini dei container arrestati
non sono considerate automaticamente eliminabili.

È presente una copia strutturata con quattro database e 15.184.683.008 byte,
manifesto SHA-256
`57fb6a861fdffe7c106f977d152e32da3ec85a73eb4eddee0d8974de4263bc59`.
Questa diagnosi ha controllato struttura e dimensioni, senza ricalcolare
gli hash dei database o leggere gli archivi tecnici. Non risultano directory
di staging o copie legacy. Il backup del nuovo rilascio deve verificare
nuovamente capacità e contenuti secondo il flusso ordinario.

L'artefatto `16306880431` contiene `server-capacity.json`; lo ZIP ha SHA-256
`edf8b7f9f240ddf6233138ca4a624af41bc05adacc65c2e9544c3e788dc816a3`.
Il controllo ha usato il daemon locale già verificato, senza leggere `.env`,
contenuti dei documenti o database, senza importare codice applicativo,
senza riavvii, pulizia o deploy. Il workflow temporaneo di diagnosi viene
rimosso dalla candidata finale. La produzione resta da aggiornare e
verificare dopo la CI completa delle correzioni.
