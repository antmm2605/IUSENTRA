# Integrazione privata: primo collegamento in sola lettura

Ramo separato dal pilota già installato su Hetzner. Nessun aggiornamento dello staging e nessuna nuova route pubblica.

- `lex.voice_consultazione.consulta_trascrizione_voce` è il lato IUSENTRA dell'adattatore. Riceve la trascrizione, ma fascicolo e presidio provengono dal controllo della pagina sul server. L'applicazione deve chiamarlo solo nel contesto della sessione IUSENTRA autentica. L'adattatore controlla lo studio abilitato alla prova, i permessi di modulo e l'accesso al fascicolo prima di consultare fonti; verifica anche l'identità tenant del repository PEC. Non passa testo al router capace di scrivere, non inoltra audio o dati a LLM/rete e non trasforma ricevute in azioni.
- Usa gli helper Lex e IUSENTRA per visibilità, ordinamento dell'agenda e proiezioni di notifica, con il repository PEC aperto in sola lettura. Per udienze usa data italiana, non sceglie un orario inventato e salta orari noti già trascorsi oggi. Accettazione, consegna parziale, più invii e ricevute discordanti rimangono distinti. I link consentiti rimangono interni all'app.
- Non è ancora l'integrazione UI con il trasporto audio. Il pilota HTTP standalone rimane su fixture: non può chiamare dati di studio o impersonare una sessione. La prossima fase deve usare un bridge UDS accessibile solo al backend IUSENTRA, con permessi/studio risolti nell'app e nessun endpoint per l'audio del sidecar pubblicato. Non riusare i login Basic Auth dimostrativi.
- Il pilota ora separa i lock di trascrizione e di sintesi, rimuove i turni obsoleti prima e dopo ogni fase e misura accodamento, STT, consultazione e TTS. Una chiamata nativa già in corso non viene forzata a terminare: la nuova trascrizione può procedere mentre una vecchia sintesi finisce, non mentre un'altra trascrizione occupa lo stesso motore. Il browser continua a riprodurre solo il turno corrente.
- Cinque ripetizioni controllate di `bench_replacement.py` hanno dato mediana 540,7 ms con lock per intero turno e 380,5 ms con lock separati, a parità di ritardi artificiali. Misura concorrenza locale, non CPU del server, microfono, naturalezza o velocità di risposta reale. La fase successiva deve misurare primo audio con tempi di STT e TTS reali: la risposta attuale è ancora inviata come WAV completo.
- Verificati 8 test dell'adattatore con contesto Flask e fonti di studio sintetiche, 6 test Python del pilota e 4 test Node; il test locale del socket Unix resta esplicitamente saltato nell'ambiente che vieta quel tipo di socket. I permessi, il routing chiuso e le prove PEC sono stati verificati con fixture, non con lo studio reale.

## Prova verticale privata

- `audio_ipc.py` accetta solo WAV PCM mono a 16 kHz per la trascrizione o testo breve per la sintesi. Il socket appartiene allo stesso utente del backend, dentro una directory privata; non apre porte e non riceve sessioni, tenant, ID o documenti. Gli errori non restituiscono dettagli né vengono registrati.
- `lex.voice_audio_pilot.audio_to_lex` fa il controllo IUSENTRA prima dell'audio, chiama la consultazione governata e valuta nuovamente generazione e selezione prima e dopo STT, consultazione e sintesi. Un cambio di fascicolo invalida l'audio già pendente. L'app deve ancora implementare la revisione autorevole della pagina e annullare la riproduzione nel browser quando cambia.
- Verificati in locale la correzione «No, aspetti… per la PEC, è stata consegnata?», le richieste incomplete, il rifiuto delle richieste di scrittura e di riferimenti pronunciati, e l'invalidazione se cambia il fascicolo. Le voci locali non sono state eseguite qui: il workflow senza credenziali verifica IPC, audio e fonti sintetiche, con rete disabilitata nella prova. I tempi totali al file WAV nel runner non si possono attribuire a Hetzner né a un microfono fisico.

### Riconoscimento italiano e misure

Nel primo confronto reale nel runner, il riconoscimento con beam 3 impiegava circa 1,15–1,31 s sulle battute di prova, con 0,10–0,22 s per sintesi e trasporto. Il confronto con beam 1 non è risultato più veloce in quel campione e ha perso una domanda sull'udienza; resta un'alternativa di benchmark, non la scelta predefinita. Il runner non riproduce le prestazioni di Hetzner. Il browser ora include una stima separata dell'attesa di fine frase, che non era contata nella vecchia metrica, e dispone di un controllo per annullare una richiesta o riproduzione quando cambia il contesto della pagina. L'app web deve collegare quel controllo all'effettiva navigazione.

### Collaudo nel browser

`preview_browser.py` riusa Whisper/Piper e l'adattatore governato con fascicoli finti, su Chromium all'interno di un container senza rete esterna. Il listener di test è solo loopback; una sessione Flask firmata viene installata dal test e le viste sono scelte sul server da un insieme di fixture. Non è il login del prodotto e non pubblica un URL. Il test chiede l'udienza, interrompe Lex senza click con la domanda sulla PEC, cambia fascicolo durante una richiesta e confronta i riferimenti non consultabile e mancante. Registra stop e inizio del nuovo audio; non misura acustica reale del microfono o tempi di Hetzner.

### Confronto riconoscimento

`bench_asr.py` confronta small a 2 thread, base a 2 e small a 4 (beam 3), nella stessa esecuzione offline. Dopo il riscaldamento alterna l'ordine per 3 ripetizioni, controllando udienze, PEC, correzioni, pausa interna di 420 ms, isolamento e nessuna azione su «Invia la PEC». Le misure sono della sola trascrizione, non del browser né del server di produzione. Non cambiare predefinito finché il profilo non conserva la correttezza e il vantaggio si ripete nel percorso completo.

Il confronto precedente (`48517768866`) ha confermato che base è più veloce ma perde la correzione; small mantiene più risposte corrette. Il nuovo esperimento `bench_hybrid.py` accetta base solo quando riconosce con confidenza una forma completa e inequivocabile delle due domande. Altrimenti passa a small, senza avviare azioni e senza toccare la selezione del fascicolo. Confronta la voce nota Paola con Riccardo e richieste non usate per tarare il candidato. Nessun nuovo profilo di runtime è abilitato automaticamente.

### Anticipo durante la pausa (solo prova)

La vista privata può avviare l'elaborazione dopo 480 ms di silenzio, ma non mostra né riproduce il risultato fino alla chiusura del turno a 720 ms. Se ricompare voce o cambia il fascicolo, abbandona la generazione precedente e non usa quel risultato. Non attivato di default. Chromium confronta le due configurazioni sullo stesso runner in ordine alternato ABBA; controlla una pausa interna di 550 ms, una correzione durante l'audio, il cambio di fascicolo e i rifiuti. La prova non include un microfono fisico o il server Hetzner.

### Innesto IUSENTRA (ramo di collaudo)

Il gateway `lex/voice_routes.py` non è disponibile con la configurazione ordinaria. La factory lo registra solo con una app di test, configurazione UAT esplicita, uno worker Flask, tenant sintetici e worker audio privato iniettato dall'ambiente di prova. Usa l'utente di IUSENTRA e ripete i controlli di autorizzazione, origine e token CSRF. Una vista ha un identificatore opaco, legato a sessione e studio, creato dal backend dopo aver verificato il fascicolo. Il WAV non può selezionare un altro fascicolo. Aprire una nuova vista rimuove il riferimento precedente; la cancellazione della generazione blocca il riutilizzo di una risposta. Mancano ancora il collegamento al frontend IUSENTRA e il collaudo nel suo ambiente isolato completo.
