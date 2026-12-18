# Ricerca Studio

`Ricerca Studio` e' il motore globale operativo di IUSENTRA.

Obiettivo: trovare rapidamente fascicoli, clienti, soggetti, documenti, scadenze, agenda, preventivi, conferimenti, fatture, pagamenti, comunicazioni, template atti, depositi telematici e dati interni di intelligence senza interrogare tutti i moduli a ogni ricerca.

## Superfici

- pagina UI: `/global-search`
- statistiche leggere: `/api/global-search/stats`
- ricerca JSON: `/api/global-search?q=...&type=...&limit=...`
- suggerimenti: `/api/global-search/suggest?q=...`
- reindicizzazione completa: `POST /api/global-search/reindex`
- reindicizzazione singola entita': `POST /api/global-search/reindex/entity`

## Caricamento leggero

La pagina React usa `GET /api/global-search/stats` per aprire il quadro statistiche senza costruire il contesto completo dei repository applicativi.

`GET /api/global-search` non esegue piu' un reindex sincrono nascosto quando l'indice e' vuoto. Se arriva una query e `stats.total == 0`, la risposta resta `ok: true`, contiene `indexing_required: true`, `results: []` e le statistiche correnti. L'utente puo' avviare la ricostruzione con `POST /api/global-search/reindex`, che resta la sola operazione di reindicizzazione completa.

## Storage

La ricerca usa un indice centrale tenant-aware:

- tabella: `global_search_index`
- audit manuale: `global_search_audit`
- SQLite: FTS5 quando disponibile, fallback LIKE sicuro quando FTS5 non e' disponibile
- PostgreSQL: schema predisposto con `tsvector` e `pg_trgm`

Migrazioni:

- `pct/sql/20260426_global_search.sql`
- `pct/sql/20260426_global_search_postgres.sql`

## Adapter

Gli adapter convertono i record reali in documenti normalizzati:

- `FascicoliSearchAdapter`
- `ClientiSearchAdapter`
- `SoggettiSearchAdapter`
- `ScadenzeSearchAdapter`
- `AgendaSearchAdapter`
- `DocumentiSearchAdapter`
- `PreventiviSearchAdapter`
- `FattureSearchAdapter`
- `PagamentiSearchAdapter`
- `ComunicazioniSearchAdapter`
- `TemplateAttiSearchAdapter`
- `DepositiSearchAdapter`
- `LegalIntelligenceSearchAdapter`

Gli adapter sono difensivi: se un modulo non e' disponibile, la reindicizzazione continua e riporta l'errore nel report.

## Sicurezza

- filtro obbligatorio per `tenant_id`
- nessuna indicizzazione di campi con nomi sensibili come password, token, PIN, secret o chiavi private
- snippet HTML sanitizzati
- reindex manuale tracciato in audit
- funzione `search_for_lex(...)` per Lex AI con fonte interna verificata

## Selezione e visibilità — 2.490.34

FTS e LIKE applicano in SQL studio, tipologia e fascicolo. Un unico cursore
ordina gli identificativi; le righe complete vengono lette in blocchi di al
massimo 100, sempre con il filtro studio. Non vengono caricati né ordinati in
memoria tutti i corpi documentali, né ripetute query con OFFSET crescente.

Il controllo `can_view_result` esclude i privati non appartenenti all'utente.
Il parametro interno `result_filter` del repository e del servizio permette
di aggiungere i controlli del consumatore prima del limite. La finestra del
ranking conserva fino a tre volte il limite richiesto, contando soltanto
candidati ammessi: i risultati esclusi non la consumano. L'ordine SQL ha l'ID
come spareggio stabile. Il ranking applicativo e il limite massimo di 100
risultati restituiti restano quelli esistenti. Se FTS non produce candidati
ammessi, si prova LIKE con gli stessi filtri.

Lex usa `result_filter` per verificare clienti condivisi, soggetti, fascicoli,
documenti ancora presenti e URL locali. Le pagine da 8 elementi e i
suggerimenti derivano dagli stessi primi 100 risultati consultabili. Le cache
dei controlli vivono nella singola richiesta, con al massimo 128 chiavi per
fascicoli e soggetti. Il filtro dei privati viene sempre applicato anche in
presenza del filtro aggiuntivo; `permission_scope` mantiene il contratto
precedente, senza introdurre nuovi privilegi.

La correzione non modifica schema, indici o archivi e non richiede una
ricostruzione dell'indice. L'ordinamento dei candidati e la verifica dei
permessi possono comunque attraversare tutte le corrispondenze se quasi
nessuna è consultabile: il blocco limita le righe complete materializzate,
non garantisce un tempo costante. Prove e limiti della verifica sono in
`docs/VERIFICA_RICERCA_STUDIO_2026-12-08.md`.

## Uso Lex AI

La funzione riusabile e':

```python
from pct.global_search.service import search_for_lex

results = search_for_lex(context, "RG 466/2023 Alessi", limit=10)
```

Ogni risultato per Lex contiene fonte, titolo, tipo, URL, snippet, affidabilita' e metadata non sensibili.
