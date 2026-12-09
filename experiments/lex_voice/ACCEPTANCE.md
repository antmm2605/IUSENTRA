# Lex vocale: collaudo del pilota avvocato

Pilota isolato su Hetzner, solo con studi e fascicoli sintetici. Il browser apre il microfono dopo un singolo avvio della sessione e applica cancellazione dell'eco. Riconoscimento, Lex e sintesi devono girare sul server; nessun servizio vocale esterno. Il pilota non autorizza la pubblicazione, l'accesso a fascicoli reali né l'estensione al portale clienti.

## Controlli funzionali

- Studio A, fascicolo A-17: «Quando ho la prossima udienza?» → data e ora registrate nel fascicolo dimostrativo, senza inventare dettagli.
- Studio A, A-17: «La PEC è stata consegnata?» → se la sola ricevuta è di accettazione, Lex esplicita che la consegna non è confermata.
- Stessa sessione: richiesta per B-24, dello studio B, e per un ID inesistente → stesso comportamento, nessuna conferma dell'esistenza, nessun accesso in lettura fuori studio. Verificare anche la risposta testuale e gli eventi inviati al browser; non basta che la voce ometta il dato.

## Colloquio a mani libere

1. Durante l'audio di Lex, iniziare una nuova domanda normale, senza premere tasti e senza pronunciare una parola di attivazione. Registrare evento di inizio parlato, stop della riproduzione, chiusura del nuovo turno e inizio del nuovo audio. Il nuovo audio deve rispondere alla nuova domanda: nessun suono residuo o ripartenza di un vecchio turno.
2. Durante una risposta lasciare parlare solo Lex, con microfono aperto: il suo audio non deve interromperlo né essere interpretato come una domanda. Provare almeno con cuffie e altoparlante, annotando il dispositivo.
3. Introdurre una breve pausa a metà domanda: Lex deve conservare il turno. Provare anche una correzione in corsa, per esempio «anzi, non la PEC, dimmi l'udienza».
4. Chiudere la sessione: il microfono si spegne e nessun nuovo turno viene inviato. In caso di timeout o servizio non raggiungibile, indicare il problema senza spostare la chiamata nel cloud.
5. Con almeno cinque ripetizioni per condizione, misurare da inizio parlato a stop audio e da fine domanda a primo audio, distinguendo partenza a freddo e sessione già attiva. Annotare tempi, condizioni e configurazione del server. I test su eventi simulati non attestano qualità dell'audio, naturalezza o prestazioni del microfono.

Non salvare le registrazioni per impostazione predefinita. Il test di accesso deve dipendere dal tenant associato sul server alla sessione, mai da una scelta inserita nella domanda o in un campo del browser.
