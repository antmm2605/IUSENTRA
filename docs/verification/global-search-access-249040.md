# Ricerca Studio: collaudo dei permessi 2.490.40

## Riscontro eseguito

- Esecuzione: https://github.com/antmm2605/IUSENTRA/actions/runs/48248447947
- Commit di preparazione: 21ebcd19054944db750e62ad17d8071aff3bf486
- Baseline: 287a491215a515488bdff8c296c4ab1a562faf16; tre regressioni riprodotte con asserzioni fallite, zero errori di avvio.
- Candidata: 68 casi selezionati, 0 failure, 0 errori, 0 skip; dettagli nel JUnit allegato all'esecuzione.
- Buildx: errore del riferimento riprodotto sulla baseline; test di manutenzione e contratto reale del comando eseguiti sul daemon sintetico del runner. Nessun prune nel test del contratto.
- Contratti frontend, typecheck, build Vite e controllo della provenienza degli asset eseguiti nello stesso job.
- Collaudo Chromium su Flask reale e dati sintetici: pagina Ricerca Studio e ricerca rapida, lettore/amministratore, desktop/mobile, indice popolato/vuoto. Report, DOM e schermate allegati all'esecuzione.

## Collegamenti verificati nel codice (EXTRACTED)

- web/services/global_search_access.py definisce la policy comune alle API, alla ricerca rapida, alla ricerca diretta Lex e alla sorgente StudioDatabaseSource.
- pct/global_search/repository.py applica visibilità e callback prima della quota e degli snippet; has_documents interroga soltanto lo studio corrente.
- lex/retrieval/sources/studio_database.py usa identità, studio e percorso autorevoli durante una richiesta HTTP e chiude il repository in sola lettura.
- frontend/src/searchData.ts e useGlobalSearch.ts conservano lo stato indice da preparare e la mancanza di autorizzazione alle statistiche.

## Limiti della prova

Questa esecuzione prepara file e prove; non modifica il riferimento main e non accede al server. La promozione richiede un commit separato, tutti i gate CI sul commit finale e la verifica dello SHA in produzione. I fascicoli e gli originali sono sintetici. Questa patch non costituisce prova del controllore generale di lettura, delle ricevute PEC o del completamento delle scadenze su archivi reali.
