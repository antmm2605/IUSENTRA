# Prova riservata «Parla con Lex»

Questa prova mostra un solo colloquio in **Lex Operativo**. Il fascicolo è fittizio: il motore non può leggere fascicoli, PEC, credenziali o cookie dello studio. L’audio viaggia solo nel socket Unix locale. La conferma PEC è limitata all’accettazione della fixture: non dichiara una consegna.

## Prima di attivare

1. Verificare la build del gestionale e dei suoi **asset React operativi**. La semplice build CI non sostituisce il bundle versionato richiesto dalla procedura di rilascio.
2. Verificare salute, spazio, carico, memoria disponibile e assenza di deploy concorrenti. Conservare la configurazione e la versione attiva. Non riutilizzare directory o socket del pilota già presente.
3. Verificare l’UID/GID numerico effettivo del processo applicativo sul server. Preparare una directory dedicata, nuova, proprietario quell’UID, permessi 0700. Il socket nasce con permessi 0600, non richiede porte, DNS o modifiche Caddy. Usare l’overlay separato con un’immagine audio verificata e fissata per digest, senza bind degli archivi, Docker socket o rete.
4. Validare su staging con due account sintetici, veri flussi di login e un browser HTTPS pulito. Coprire: account escluso, microfono negato/ripristinabile, domanda sull’udienza, interruzione vocale per chiedere della PEC, fine del microfono, cache condivisa e assenza del motore.
5. Per il rilascio riservato identificare l’account IUSENTRA autorizzato dal proprietario tramite ID nativo e tenant verificati. Configurare **solo** nel servizio app il flag `IUSENTRA_LEX_PRIVATE_DEMO=1` e la stringa JSON `IUSENTRA_LEX_PRIVATE_DEMO_GRANT` con `tenant_id`, `user_id`, `starts_at` ed `expires_at` UTC, durata non oltre 72 ore. Non riportare identificativi o configurazione negli output CI.
6. Verificare tramite il normale HTTPS del gestionale salute e login, percorso `/lex-operativo`, pulsante visibile solo all’account ammesso e nessun cambiamento per gli altri. Non promettere una prova pronta se è passato solo il browser sintetico. Misurare risposta e interruzione con una prova reale solo quando l’accesso è disponibile.

## Disattivazione

Togliere il flag del demo e riavviare/rilasciare solo il servizio applicativo con la procedura ordinaria e il controllo salute. Verificare che scompaiano percorso API e pulsante per l’account già ammesso. Poi fermare **solo** il container `lex-voice-private`; non effettuare cleanup globale né toccare i fascicoli o il vecchio pilota. Non trasferire su questo servizio i dati del gestionale.

## Portainer: trasporto su due bind dedicati al solo web

Quando il preflight conferma che il processo applicativo non è root e che l’overlay Portainer monta in sola lettura le sole directory `control` e `socket` sotto `/run/iusentra-lex-voice-private`, per lo stack Git usare solo i due parametri Compose del servizio app: `IUSENTRA_WEB_LEX_PRIVATE_DEMO=1` e `IUSENTRA_WEB_LEX_PRIVATE_DEMO_TRANSPORT=portainer-bind`. Non inserire i corrispondenti flag runtime o il grant nel file di ambiente condiviso dai worker. Il valore predefinito resta disattivato. Se manca un controllo, il demo resta spento.

- Il deploy normale prepara, senza attivare la prova, due directory **separate**, `/opt/iusentra/lex-voice-private/control` e `/opt/iusentra/lex-voice-private/socket`, ciascuna 0700 e di proprietà dell'UID applicativo verificato. L'enrollment JSON va solo in `control/enrollment.json`, file regolare 0600, proprietario l'UID applicativo, nessun link, stessi quattro campi descritti sopra. Il file non deve entrare in Git, GitHub Actions o in un'immagine.
- Avviare il worker come utente privo di privilegi, con il solo bind della directory `socket`, senza rete né altri volumi. Nel worker la destinazione rimane `/run/iusentra-lex-voice`; l'app vede il medesimo socket dal bind in sola lettura dedicato al web. Non dare al worker accesso a `control`, archivi o credenziali.
- Consegnare l'app solo con il normale deploy Portainer e la versione verificata. Non ricreare manualmente il servizio `app` fuori da Portainer.
- Per chiudere l'accesso, togliere il file di enrollment: le richieste successive e i risultati ancora in lavorazione si bloccano senza riavviare il gestionale. Fermare quindi soltanto il worker Lex. Il ripristino del flag o l'enrollment di un altro account richiede una nuova attivazione verificata, non la sostituzione a caldo del file.

## Aggiornare il processo audio (25/12/2026)

Il processo audio non si aggiorna con il deploy: l'immagine si ricostruisce a parte, con il consenso dell'avvocato,
da `experiments/lex_voice/` (velocità, pause, lessico del riconoscimento). Dal 25/12/2026 il processo, fermato con
`docker stop`, toglie il proprio socket (`arresto_ordinato` in `audio_ipc.py`); un processo più vecchio lo lascia, e
il nuovo non parte («Address already in use»): prima di avviarlo si toglie soltanto `speech.sock` rimasto nella
directory `socket`, dopo aver verificato che è un socket e che nessun processo audio è in esecuzione. Il contenitore
precedente si conserva fermo per tornare indietro.
