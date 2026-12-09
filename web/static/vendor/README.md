# Risorse grafiche della shell

La shell React serve localmente gli stessi fogli di stile e font che prima richiedeva a jsDelivr:
Bootstrap 5.3.3 e Bootstrap Icons 1.11.3. Non occorre una connessione al CDN per leggere le pagine.

Le copie sono byte per byte quelle dei repository ufficiali ai tag indicati in `bootstrap-assets.json`.
Il manifesto conserva per ogni file l'identità Git blob verificata; le due licenze MIT sono conservate
nelle rispettive cartelle. Le versioni fanno parte del percorso pubblico, così un aggiornamento futuro
non può riutilizzare involontariamente una risorsa precedente nella cache del browser.

Fonti: https://github.com/twbs/bootstrap/tree/v5.3.3 e https://github.com/twbs/icons/tree/v1.11.3.
Il test `tests/test_search_bootstrap_assets.py` controlla tutte le impronte. La prova browser della ricerca
richiede zero richieste a origini esterne e zero errori di caricamento.
