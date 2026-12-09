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
