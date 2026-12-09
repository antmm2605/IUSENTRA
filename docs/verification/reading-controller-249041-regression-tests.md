# Registro letture 2.490.41: prove di regressione

Data delle prove: 9 dicembre 2026. Ambito: dati sintetici e database di
test. Questo verbale non certifica un rilascio o dati reali.

## Comportamenti corretti

- La scheda preparata durante la conclusione di un evento usa lo stato
  prospettico soltanto nella stessa transazione, nello stesso registro,
  studio, fascicolo, evento e generazione. Un altro lettore continua a
  vedere il lavoro in corso fino alla conclusione. Dopo la conclusione
  la consultazione riusa il risultato salvato senza riaprire gli originali.
- I costruttori dei repository di discordanza e controllo consultano lo
  schema preparato; non eseguono DDL o commit impliciti. Gli schemi
  accessori vengono creati nella preparazione governata del controller.
- Il contesto ordinario Lex riusa il testo DocumentAI corrente dei
  documenti P7M/PM7. Non apre né decifra nuovamente file o versioni e non
  attribuisce una verifica crittografica alla sola disponibilità del testo.
  Una modifica invalida soltanto la fonte interessata. Le capacità dei
  formati non firmati e i comandi espliciti di verifica restano invariati.
- Le conferme operative di un altro utente non sono consumabili, anche
  quando i due utenti appartengono allo stesso studio.

## Esiti acquisiti

| Gruppo | Passati | Fallimenti/errori | Skip |
| --- | ---: | ---: | ---: |
| Pannelli e riuso delle proposte | 27 | 0 | 0 |
| Preparazione e schema del controller, ambiente locale | 28 | 0 | 18 |
| Discordanze, Lex, sito, originali notificati e contratto CI | 67 | 0 | 0 |

I diciotto skip sono le varianti PostgreSQL del secondo gruppo: manca il
database di prova nell'ambiente locale. Restano obbligatorie nella CI
completa, insieme ai controlli di copertura e sicurezza.

Una precedente esecuzione integrata delle pubblicazioni e dei consumatori
aveva ottenuto 116 casi passati su 117, compresi tredici casi PostgreSQL.
L'unico errore era nella fixture delle proposte: dichiarava diciassette
letture senza inventario né ricevute. La fixture corretta crea diciassette
fonti e ricevute attraverso le API native, ricava la sintesi dal motore e
verifica due consultazioni senza nuove prenotazioni, estrazioni o scritture.
La funzione produttiva interessata non è stata modificata per la prova.

Ruff, flake8, compilazione, controllo delle differenze e aggiornamento dei
documenti generati hanno avuto esito positivo. Soglie, comparatore della
copertura e prove obbligatorie non sono stati attenuati. Questi risultati
sono distinti dalla verifica completa dello SHA finale e dall'osservazione
delle viste effettivamente utilizzate.

## Verifica completa e allineamento delle fixture

La CI del commit `9ef373f6db3f9924c4b8c7a894799325cadbcaa6` ha completato
positivamente tutti i 91 gruppi applicativi e i quattro gruppi delle letture:
779 contratti nativi e 817 regressioni, per 1.596 casi passati senza errori,
fallimenti o skip. Fra questi, 278 casi esplicitamente PostgreSQL sono stati
eseguiti con il database reale di prova. Anche firma Linux/Windows, frontend,
end-to-end e controlli di sicurezza hanno avuto esito positivo.

La misura della copertura ha rilevato due fixture residue da allineare:

- `test_lex_lettura_fascicolo.py` attendeva ancora il vecchio identificativo
  `default`. Ora richiede quello canonico `single-studio` e verifica inoltre
  che due studi creati dal gestore nativo abbiano chiavi distinte a parità
  di fascicolo e versione. Il caso originario è stato riprodotto fallente;
  l'intero file corretto ha 13 test passati, senza skip o errori.
- La prova della presa visione in `test_lex_assistente_context_real_requests.py`
  sostituiva il registro con due callback prive del parametro di sola lettura.
  Usa ora il percorso nativo del tenant, senza quelle sostituzioni. Il caso
  originario è stato riprodotto fallente, poi è passato; tre casi direttamente
  analoghi sono passati. Le asserzioni su revisione, studio e fonte restano
  identiche.

La parte 4 della misura storica ha superato il limite di 600 secondi dopo
che pytest aveva mostrato il 100%; non ha completato regolarmente il processo
e resta fallita. Non si considera dimostrata una semplice instabilità:
è richiesta una nuova esecuzione verde della stessa baseline, con gli stessi
limiti. Nessun sorgente produttivo o gate viene modificato da questo ulteriore
allineamento delle fixture. Il nuovo SHA deve superare la CI completa prima
del rilascio; i risultati precedenti non sostituiscono tale requisito.

## Verifica successiva delle fixture

La CI completa del commit `6c70bdae80a90e315dc5251f66a4cf654dde2b7a`
ha concluso positivamente tutti i 136 job. I quattro gruppi delle letture
hanno eseguito 1.596 casi distinti senza fallimenti, errori o skip,
compresi 278 casi PostgreSQL con database di prova reale. Tutti i 91 gruppi
applicativi, firma Linux/Windows, frontend, end-to-end e gate separati
hanno avuto esito positivo sullo stesso commit.

La misura storica della copertura è stata ripetuta sullo stesso commit di
baseline e con lo stesso limite di 600 secondi: la parte precedentemente
interrotta è terminata regolarmente in 386,4 secondi. La copertura degli
statement è 90,6601% per la candidata e 90,6524% per la baseline. Il
comparatore ha accettato il solo ampliamento di perimetro già dichiarato,
senza rimozione di file né perdita di linee coperte negli 863 sorgenti
invariati. I nove sorgenti modificati sono inclusi nei confronti delle
percentuali, non nel confronto delle linee per numero. Anche i due casi
delle fixture corrette sono stati effettivamente eseguiti nelle rispettive
parti della misura.

Questa verifica attesta la CI di quel commit; non certifica la migrazione
di ogni schema storico, il rilascio o l'osservazione dei pannelli reali.

## Migrazioni SQLite con dipendenze e riprova del backup

Due prove causali su schemi storici diversi hanno riprodotto l'errore del
trigger nativo dell'archivio ricevute: il trigger appartiene a
`letture_oggetti` e consulta `letture_fatti`, che manca nell'intervallo
fra eliminazione della vecchia tabella e rinomina della nuova. Conservare
soltanto i trigger appartenenti alla tabella ricostruita non copriva questa
dipendenza.

I tre percorsi di ricostruzione, categorie dei fatti, identità delle
ricevute e identità dei fatti, condividono ora la sostituzione atomica.
La definizione SQL esatta delle viste e dei trigger viene conservata e
ripristinata nella stessa transazione, insieme agli indici del target.
Le viste precedono i trigger nel ripristino, compresi quelli `INSTEAD OF`;
l'ordine relativo originario dei trigger viene mantenuto. I controlli
sulle chiavi esterne restano attivi, e un errore nel ripristino si propaga
con rollback. Non si disattivano le verifiche SQLite e non si usa
`executescript` nella migrazione. La conferma della transazione resta al
preparatore anche dopo il completamento dei singoli passaggi.

Le prove usano `ricevute_query.install()` e il suo trigger reale, viste
concatenate, trigger sulla vista e sulle tabelle, indici, ricevute positive,
fatti corretti dall'avvocato, audit, outbox e prenotazioni attive. Verificano
la conservazione dei dati, il funzionamento dei trigger dopo la migrazione,
l'idempotenza, `integrity_check` e `foreign_key_check`. Le interruzioni
forzate durante il ripristino e dopo la ricostruzione, prima della versione,
devono ripristinare lo stato completo precedente senza attestare lo schema.

Una seconda regressione riproduce il riuso di un backup della stessa
revisione dopo un tentativo fallito e un successivo aggiornamento del
registro. Ogni tentativo necessario acquisisce ora una fotografia verificata
in una directory distinta, preservando le copie precedenti. Lo schema già
pronto non crea ulteriori backup. Un errore del nuovo backup impedisce
l'apertura del writer e qualsiasi migrazione. La prova confronta i dati
delle due fotografie e i rispettivi digest, senza archivi reali.

La suite collegata comprende sette file e ha ottenuto 113 casi passati,
nessun fallimento o errore e 30 varianti PostgreSQL non eseguite localmente
per assenza del database di prova. Nessun caso SQLite è stato saltato.
I casi PostgreSQL restano obbligatori nella CI del nuovo commit. Le prove
causali registrano due fallimenti del trigger originale, un caso di FK
entrante nascosta da una tabella temporanea omonima e due fallimenti del
contratto di backup prima delle rispettive correzioni. La revisione
indipendente ha controllato anche l'helper reale con lettori concorrenti
in WAL e il rollback completo dopo il suo ritorno.

Questa procedura conserva le dipendenze dello schema; non costituisce un
controllo semantico generale di viste già invalide prima della migrazione.
Il successivo commit richiede nuovamente la CI completa e la verifica del
rilascio: i risultati del commit precedente non vengono riutilizzati come
certificazione della nuova patch.

## Selezione obbligatoria delle regressioni del backup

Il controllo dell'inventario eseguito dai job ha rilevato che
`test_prepare_reading_runtime_riprova.py` apparteneva soltanto alla suite
complementare. Il file è stato aggiunto alla suite `reading-native`, già
obbligatoria per il deploy. Un nuovo contratto richiede che i tre file di
preparazione, backup e controller siano selezionati una sola volta nel
gruppo nativo: fallisce prima dell'aggiunta e passa dopo. Il file dei gate
completo e le regressioni del backup hanno ottenuto 33 casi passati, senza
skip, fallimenti o errori. Runner, limiti, soglie e controlli richiesti
restano invariati; viene ampliata la selezione delle prove eseguite.
