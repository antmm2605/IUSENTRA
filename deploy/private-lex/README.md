# Lex attraverso la rete privata

Il modello esistente resta su loopback 8090. Il ponte `bridge.py` può ascoltare soltanto su un indirizzo Tailscale IPv4, porta 8091. Richiede sia l'indirizzo del server autorizzato sia una chiave casuale conservata fuori dal repository. Espone elenco modelli e generazione non streaming, oltre a proprietà del contesto, applicazione del template e conteggio dei token autenticati. Mantiene limiti di dimensione e concorrenza e non registra richieste o risposte.

`prepare-private-lex.yml` prepara soltanto Tailscale sul server, senza modificare l'applicazione. Il collegamento personale di autorizzazione viene restituito cifrato con la chiave pubblica di questa consegna. La chiave privata resta sul PC, fuori dal repository. Non usare l'invito alla rete come chiave applicativa.

`configure-private-lex.yml` riceve la chiave applicativa da un Secret GitHub e la trasmette nello standard input SSH. Verifica prima l'accesso al modello privato; solo dopo conserva un backup protetto e aggiorna atomicamente le sole variabili llama.cpp. Il riavvio applicativo resta subordinato alla CI e al deploy ordinario.

Sul PC il servizio deve essere vincolato all'IP privato e al solo peer Hetzner; prima di rimuovere shields-up devono essere installate regole di ingresso dedicate che preservino le altre interfacce. Nessuna esposizione pubblica, Tailscale SSH, exit node o Funnel è richiesta.

Le risposte vanno collaudate con casi inventati e marcate come bozze da revisionare. Questa configurazione non addestra modelli e non autorizza spegnimenti.

Il collaudo `verify_questions.py` richiede singoli frammenti (fatti o conclusioni), non atti completi: controlla importi, dato mancante e rimedio. Il checker originale dei 300 caratteri resta attivo; un frammento corretto può essere classificato bozza incompleta. Il report conserva tale stato ed esclude soltanto questo rilievo di lunghezza dal giudizio funzionale del frammento. Tutti gli altri errori della revisione restano bloccanti. Questo collaudo non è una misura indipendente della qualità giuridica e conserva prima stesura e correzione.

## Voce di Lex sulla scheda grafica del PC (24/12/2026)

Il server non ha scheda grafica: il modello della voce (`PCT_LEX_VOCE_MODELLO`, oggi `gemma3:4b`) vi scrive circa
7 parole al secondo. Il ponte 8091 inoltra quindi anche a Ollama del PC (loopback 11434) le sole rotte
`GET /api/version`, `GET /api/ps`, `POST /api/chat` e `POST /api/generate`, con la stessa chiave e lo stesso peer
autorizzato. Il corpo non si inoltra così com'è: si ricostruisce dai soli campi ammessi (`OLLAMA_FIELDS`), con
`stream` obbligatoriamente `false`, senza chiavi doppie a nessun livello e solo per i modelli di
`LEX_BRIDGE_OLLAMA_MODELS` (predefiniti `gemma3:4b` per la voce e `iusentra-lex:9b`, che dice con le probabilità della
prima parola, `logprobs`, quanto crede a ciascun argomento). Le opzioni di generazione sono
limitate (`OLLAMA_OPTIONS`: al più 1024 parole generate, tetto messo anche quando la richiesta non ne indica uno;
contesto fra 1.024 e 8.192, scheda grafica mai scelta da fuori) e il
modello resta in memoria al più un'ora (`keep_alive`). Non esistono rotte per scaricare, creare, copiare o
cancellare modelli.

Posti separati: la stesura sul modello grande (llama-server 8090) e la voce (Ollama) hanno due posti ciascuna, così
una stesura lunga non toglie il posto alla voce. Le letture di stato (`/api/version`, `/api/ps`) non occupano posti
e attendono al più 5 secondi.

Sul server `web/services/lex_pc_privato.py` ricava indirizzo e chiave da `LLAMACPP_BASE_URL` e `LLAMACPP_API_KEY`
(solo indirizzi 100.64.0.0/10, chiave di almeno 32 caratteri; vale anche con `LLAMACPP_ENABLED=0`, che riguarda
solo la stesura) e passa dal PC **solo per gli studi elencati** in `PCT_LEX_PC_PRIVATO_STUDI` (in produzione lo
studio già replicato sul PC): per la voce gli altri studi ospitati sul server non mandano mai dati al PC (la stesura
con llama.cpp segue invece `LLAMACPP_ENABLED` e `LEX_STESURA_PROVIDER`). Il PC si controlla al più una volta al
minuto con `/api/version`, sempre in sottofondo: il turno usa l'esito dell'ultima verifica e non aspetta la rete;
«occupato» (429) non vuol dire spento. Un solo caricamento del modello per volta per ciascun motore.
`PCT_LEX_PC_PRIVATO=0` spegne il passaggio dal PC.

Se il PC è spento, con `PCT_LEX_VOCE_SOLO_PC=1` (produzione) Lex legge subito la frase dei dati, senza interpellare
il modello lento del server e senza togliergli dalla memoria Lex AI. Le pause dopo una risposta lenta valgono per il
solo motore lento: un minuto sul PC (intanto il modello si carica se era scarico), un quarto d'ora su un motore
senza scheda grafica. L'app sul PC dichiara la propria scheda grafica con `PCT_LEX_VOCE_SCHEDA_GRAFICA=1`.

Aggiornare il ponte installato sul PC (richiede la password dell'utente):

```bash
sudo install -m 644 deploy/private-lex/bridge.py /opt/iusentra-lex/bridge.py
sudo systemctl restart iusentra-lex-bridge
```

## Embedding e modello 35B sulla stessa GPU

Il file `ollama-cpu-with-35b.conf`, installato come
`/etc/systemd/system/ollama.service.d/zz-iusentra-lex35-cpu.conf`, mantiene
Ollama sulla CPU e su loopback 11434. Il prefisso `zz-` applica il limite
`OLLAMA_NUM_PARALLEL=1` anche dopo gli altri drop-in esistenti. Per rendere
effettivo il drop-in servono `systemctl daemon-reload` e il riavvio del solo
servizio Ollama, dopo avere verificato l'assenza di richieste attive.

Il gateway embedding già governato sulla porta Docker 11435 inoltra soltanto
le richieste di embedding consentite a Ollama: non è un secondo gateway di
stesura e non espone chat. La stesura usa il provider esplicito `llamacpp`
attraverso il ponte privato 8091. Il modello della chat generale è una
configurazione distinta: non sostituirlo per dedurre la rotta della stesura.

Il budget della stesura deve leggere il contesto effettivo da `/props` e
contare il messaggio con `/apply-template` e `/tokenize`; non assumere che il
contesto complessivo del server coincida con quello disponibile al singolo
slot. Il riscontro corrente è di 16.384 token per slot. La disponibilità del
ponte e un conteggio positivo non sostituiscono la prova di generazione con
Fonti effettivamente ricevute e lette.

### Versione del motore embedding

Le definizioni Compose locale e Hetzner fissano la stessa immagine ufficiale
Ollama 0.35.0 mediante digest del registro, oltre al digest del modello registrato
nell'indice. Il PC WSL è stato riscontrato sulla 0.35.0; l'aggiornamento del server
0.34.2 deve avvenire con il rilascio governato, conservando l'immagine precedente.
La verifica finale richiede versione effettiva, digest di EmbeddingGemma e
confronto delle query sulle due copie. Il pin non cambia il modello 9B della chat,
il provider 35B della stesura o i rispettivi checkpoint.
