# Colloquio vocale con Lex

Il colloquio si apre dall'icona telefono della top bar (sul telefono a schermo intero, come una chiamata).
Interfaccia: `web/templates/_lex_colloquio.html`, `web/static/js/lex-colloquio.js`; API: `POST /api/dashboard/lex-colloquio`.

## Catena di una risposta

1. **Conferme e operazioni** (`web/services/lex_colloquio_operazioni.py`): una richiesta parlata («fissami un
   appuntamento con Mario Rossi domani alle 16») diventa il comando governato di Lex AI; la proposta torna come
   domanda («Confermo?») e il comando di conferma monouso parte solo dopo un «sì» esplicito. Se manca il giorno o
   l'ora, Lex lo chiede.
2. **Compensi forensi**: «quanto mi spetta per una causa da 50.000 euro?» → calcolatore nativo
   (`lex/http_compensi_forensi.py`, D.M. 55/2014 e D.M. 147/2022); i seguiti («e con complessità alta?») ricalcolano.
3. **Seguiti** (`web/services/lex_colloquio_seguiti.py`): «a che ora è?», «chi è il giudice?», «il cliente come lo
   chiamo?», «cosa dice quella del tribunale?», «la conclusionale è perentoria?» usano i riferimenti minimi
   dell'ultima risposta, firmati nel contesto.
4. **Colloquio** (`web/services/lex_colloquio_studio.py`, `lex_dialogo_professionale.py`, `lex_filo_dialogo.py`):
   agenda, udienze, PEC, scadenze, depositi, fascicoli, clienti e atti, in sola lettura.
5. **Ponte verso Lex AI** (`web/services/lex_colloquio_ponte.py`): ogni altro argomento passa al motore completo
   della chat, con gli stessi permessi, guardie e limiti; i seguiti restano a Lex AI.
2-bis. **Comandi detti a voce** (`web/services/lex_colloquio_comandi.py`): scadenze, spostamenti, attività, bozze di
   PEC/email/SMS/WhatsApp tradotte nei comandi di Lex AI, con la scelta della pratica quando il nome è ambiguo; il
   deposito telematico resta all'avvocato (firma digitale).
6. **Voce** (`web/services/lex_voce_naturale.py`): accanto al testo scritto, preciso, il campo `voice` dice la
   risposta come al telefono (date «oggi»/«giovedì 24 dicembre», orari, importi, telefoni, uffici).

Ponte, seguiti, operazioni e compensi sono attivi in esercizio e spenti nei test unitari del colloquio
(`LEX_COLLOQUIO_PONTE_LEX_AI`), che verificano le risposte del colloquio da sole.
Test: `tests/test_lex_colloquio_voce_e_ponte.py`.

## Verifica all'ascolto

La voce si verifica con la sintesi di produzione (Piper, `it_IT-paola-medium`) e un riconoscitore indipendente
(faster-whisper `medium`): ogni risposta parlata viene pronunciata, trascritta e confrontata con il testo voluto.
Le parole che la voce rende incomprensibili si correggono nello strato voce, mai nella risposta scritta.
Esempi verificati: «PEC» si dice «messaggi di posta certificata», un intervallo settimanale «questa settimana», e «Da
lunedì» (che la voce rende «dal lune di») si evita.

## Panoramica dello studio (2.495.0)

`web/services/lex_colloquio_panoramica.py` risponde in sola lettura alle domande d'insieme: clienti, pratiche aperte e di un cliente, documenti del fascicolo in discorso, agenda del giorno e disponibilità per fascia (mattina 8-13, pomeriggio 13-19), scadenze perentorie, fatturato e fatture da incassare (fatturazione.leggi), ore e attività del solo utente che parla, ultimo deposito telematico (`deposito_reale`). Le ore si registrano a voce solo dopo la conferma (`ore_a_voce` → comando governato di `lex/http_ore_lavorate.py`).

## Consultazioni della pratica e lessico forense (2.496.0)

`web/services/lex_colloquio_consultazioni.py` traduce le domande parlate nei comandi deterministici di Lex AI (checklist di deposito, presidio delle notifiche, ricevute dei depositi) con il fascicolo in discorso; se manca, chiede di quale pratica si parla. `lessico_forense()` in `lex_voce_naturale.py` scioglie per la voce le abbreviazioni del linguaggio giuridico che la sintesi vocale leggerebbe lettera per lettera; le sigle normative restano a `voceGiuridica` nel browser.

## Inizio della voce e Guida pratica (2.497.0)

La prima porzione audio parte con 0,45 s di silenzio (`conAttacco` in `lex-colloquio.js`) e solo con l'AudioContext attivo; nella conversazione con interruzioni la voce attende l'apertura del microfono (massimo 800 ms), perché il cambio di instradamento audio del telefono copriva la prima frase. Se Lex AI non ha una risposta verificata, `lex_colloquio_guide.risposta_da_guida` usa la scheda «GUIDA_…» più pertinente della Guida pratica, solo con pertinenza netta.

## Voce giuridica: pronuncia e comprensione del linguaggio legale (18/12/2026)

`lex/voce_giuridica/` è il punto unico della lingua giuridica a voce, con funzioni pubbliche usabili da colloquio,
chiamata e chat:

- `pronuncia(testo, per_esteso=False)` prepara il testo per la sintesi come lo leggerebbe un avvocato: «art. 2051
  c.c.» → «articolo duemilacinquantuno del codice civile», «473-bis.30» → «quattrocentosettantatré bis punto
  trenta», «Cass. civ., sez. III, ord. n. 1234/2024» → «Cassazione civile, sezione terza, ordinanza numero
  milleduecentotrentaquattro del duemilaventiquattro»; date, ore, importi, percentuali e tassi detti per intero;
  più citazioni della stessa fonte dette una volta («articoli 325, 326 e 327 del codice di procedura civile»).
  Codici fiscali, partite IVA, IBAN, targhe ed ECLI a voce sono «riportati per iscritto»; si leggono lettera per
  lettera solo se la domanda li chiede (`chiede_lettura_per_esteso`, `codici_riservati`).
- `domanda_da_parlato(testo)` riporta la trascrizione alla grafia che la ricerca di Lex riconosce già
  (`lex.ricerca_unica.domanda.leggi_domanda`): «articolo duemila cinquantuno codice civile» → «art. 2051 c.c.»,
  «decreto legislativo centosessantacinque del duemilauno» → «d.lgs. 165/2001», «cassazione sezioni unite» →
  «Cass. SS.UU.», sigle dette lettera per lettera («ci ti u» → «CTU») e latinismi trascritti male. I numeri comuni
  («due udienze») non diventano cifre. Una sigla si usa solo se la ricerca di Lex la legge come atto.
- `dizionario.json` dichiara codici, fonti, organi, provvedimenti, sigle del processo, abbreviazioni, titoli,
  suffissi, sezioni e circa 190 latinismi con la pronuncia (gli accenti scritti guidano l'accento tonico di Piper).
  Una voce nuova è una riga del file; `dizionario.controlla()` ne verifica la forma.

Agganci: `web/services/lex_colloquio_audio.py` (`testo_per_la_voce` prima della sintesi, `domanda_riconosciuta`
dopo la trascrizione; se la preparazione fallisce si legge il testo com'è) e `web/services/lex_voce_naturale.py`
(a «entro quando?» la data calcolata viene detta per prima; il punto di una sigla non spezza più la frase;
`lex_parlato(..., resto=[])`, `resto_parlato` e `chiede_il_resto` danno la sintesi, l'offerta «Se vuole, le leggo
anche il resto» e il seguito: vanno collegati allo stato del colloquio). Il processo audio lascia 0,2 secondi fra
una frase e l'altra (`LEX_VOICE_SENTENCE_PAUSE_MS`) e conosce il lessico delle norme nel riconoscimento.
Test: `tests/test_lex_voce_giuridica_pronuncia.py` (226 letture per categoria più ogni voce del dizionario),
`tests/test_lex_voce_giuridica_ascolto.py`, `tests/test_lex_voce_naturale_stile.py`.

## La segretaria al telefono: apertura, capacità e conferme (18/12/2026)

- **Apertura.** Toccando il telefono, `saluta()` (`web/static/js/lex-colloquio.js`) chiede al server il primo turno (`POST /api/dashboard/lex-colloquio` con `apertura: true`) e lo dice a voce, poi ascolta. Il testo lo compone `web/services/lex_segretaria.py`: saluto secondo l'ora di Roma (Buongiorno dalle 5:00, Buon pomeriggio dalle 13:00, Buonasera dalle 18:00), fasce configurabili con `LEX_SEGRETARIA_FASCE` nella configurazione o `IUSENTRA_LEX_SEGRETARIA_FASCE` nell'ambiente («05:00,13:00,18:00» oppure «13:00,18:00»), «Avvocato» e cognome dal profilo solo per i ruoli Avvocato e Amministratore e solo se il cognome è certo, promemoria facoltativo («Oggi ha due udienze e una scadenza: vuole che gliele legga?»; di sera guarda a domani) letto con gli stessi permessi del colloquio.
- **Richieste tradotte nei comandi di Lex AI** (`web/services/lex_segretaria_comandi.py`): nota su una pratica (`lex/http_modifica_note_fascicolo.py`), nota generale come promemoria in Agenda con giorno e ora chiesti (`lex/http_crea_appuntamento.py`), bozza di un atto con l'anagrafica (`lex/http_template_bridge.py`, sintesi in `lex_segretaria_atti.py`), invio della bozza di email o PEC appena riletta (`lex/http_bozza_messaggio.py`), correzione di un passaggio di una bozza dei prossimi passi con la versione precedente conservata (`lex/http_regole_studio.py`), PEC e conto economico di una pratica, termine con la data detta a voce.
- **Norme.** `web/services/lex_segretaria_norme.py` legge l'articolo dal testo ufficiale restituito dalla chat (`lex/testi_ufficiali.py`); il comma si isola solo se i commi sono numerati nel testo, altrimenti si legge l'articolo e lo si dice. Se il testo non c'è, non si ricostruisce.
- **Conferme** (`web/services/lex_segretaria_conferme.py`). Scritture ordinarie: «sì», «confermo», «sì, salva». Invii: «confermo l'invio». Eliminazioni: «confermo l'eliminazione». «Ok», «perfetto», «vai» non confermano: la proposta resta in sospeso e Lex ripete l'operazione. `proposta()` riconosce come conferma ogni pulsante con il codice monouso, anche senza `requires_confirmation` e anche dentro una scheda. Il codice e la scadenza restano di `lex/conferme_operazioni.py`.
- **Resto e codici.** Se la risposta di Lex AI è lunga, il seguito resta nel contesto firmato e si legge quando `chiede_il_resto` è vero; codici fiscali, IBAN e targhe si dicono lettera per lettera solo se la domanda lo chiede.
- **Note dell'avvocato.** Le note non legate a una pratica vanno nella raccolta personale (`pct/note_avvocato/`, un file `note_avvocato.sqlite` per studio; ogni utente vede solo le proprie): «prendi nota: …» propone «aggiungi alle mie note “…”» e salva solo dopo la conferma, «leggimi le mie note» le legge, «elimina la nota sulle marche» chiede «confermo l'eliminazione» (`lex/http_note_avvocato.py`). Si consultano e si scrivono anche dalla pagina «Le mie note» dell'Agenda (`/agenda/note`, `web/blueprints/api_v1_note_avvocato.py`), con i permessi dell'Agenda.
- **Riassunto e nomi dei documenti.** «Riassumilo» compone il riassunto dal codice, senza modello: parti, ufficio e oggetto dal fascicolo, fatti di merito ancorati (`pct/archivio_letture/estrazione_merito.py`) e passaggi letterali su richieste, motivi, decisione, udienza, termini e importi, con la pagina quando il motore l'ha salvata; se il testo non dà nulla di certo lo dice (`web/services/lex_segretaria_documenti.py`). A voce i nomi dei documenti si dicono senza estensione, codici del deposito e numero di ruolo.
- **Materia della pratica.** Se Lex AI chiede «civile o penale?» e la chiamata è dentro una pratica, la domanda viene riproposta con la materia che il fascicolo dichiara (`_con_la_materia_della_pratica` in `lex_colloquio_ponte.py`); fuori da una pratica valgono le regole della chat.
- **Correzione dei documenti caricati.** Word (`.docx`) e testo: «correggi il documento …: sostituisci X con Y» propone la correzione, la applica solo con «sì, applica» e sempre come nuova versione, con l'originale nello storico (`lex/http_correggi_documento.py`). Documenti firmati e PDF non si modificano: lo dice e propone una bozza corretta.
- **Accesso.** Ogni comando che riceve una pratica dalla pagina, dal contesto o dal nome detto verifica prima che l'utente possa accedere al fascicolo; senza accesso la risposta è generica e senza nomi.
- **Limiti.** Depositi e invii sui portali restano in preparazione. Il riassunto dipende dal testo salvato del documento: per una scansione senza testo o per il messaggio di deposito dice che non trova passaggi certi. La correzione non vale per PDF e atti firmati.
- **Test.** `tests/test_lex_segretaria_saluto.py`, `tests/test_lex_segretaria_capacita.py` (dall'endpoint reale con un motore di Lex AI finto; due guardie falliscono se un'azione che scrive non chiede conferma).

### Una sola fonte di verità anche nel browser (18/12/2026)

`python -m lex.voce_giuridica.esporta` genera `web/static/js/lex-tts/dizionario-giuridico.js` dal dizionario del
server (`--check` per verificare l'allineamento; lo controlla anche `tests/test_lex_voce_naturale_stile.py`). Il
lettore della chat (`lex-tts/legal-speech-normalizer.js`, `expandLegalAbbreviations`) e `voceGiuridica` del
colloquio leggono solo quel file: nel browser non c'è più nessun elenco di sigle scritto a mano. Dopo ogni modifica
a `dizionario.json` si rigenera il file e lo si mette nello stesso commit. `speechChunk` chiude le porzioni di
lettura a fine frase (poi a punto e virgola, due punti, virgola; allo spazio solo in mancanza).

### Chiarezza della voce (18/12/2026)

Misurata con il riascolto automatico locale sui 28 audio di prova
(`~/iusentra-controlli/misure/voce-20261218/CALIBRAZIONE.md`). Interventi: i numeri lunghi arrivano alla voce
a gruppi staccati (`scandisci`: «seicento trentatré», perché la parola unica ha un solo accento e si confonde); la
vibrante piena sulla «r» che apre una frase è stata provata nelle misure ma **non è nel codice** del processo audio
(verifica del 19/12/2026: `experiments/lex_voice/speech_engine.py` non la contiene); velocità e variabilità della voce
si regolano con `LEX_VOICE_LENGTH_SCALE`, `LEX_VOICE_NOISE_SCALE` e `LEX_VOICE_NOISE_W` (senza variabili valgono i
valori del modello).

## Apertura unica della chiamata e audio del server sul PC (19/12/2026)

- **Una sola apertura.** `apriChiamata()` in `web/static/js/lex-colloquio.js` (esposta come
  `window.iusentraApriChiamataLex`) è l'unico modo di aprire la chiamata: la usano il pulsante del riepilogo, il
  telefono della barra in alto (`apriColloquioLex` in `frontend/src/features/lex/LexColloquioSheet.tsx`) e, di
  riflesso, la schermata da telefono (`lex-chiamata.js` osserva il dialogo). Apre il dialogo, chiede il saluto al
  server (`apertura: true`), lo mostra e lo dice, poi passa all'ascolto. A chiamata in corso non ricomincia; a saluto
  già detto riparte l'ascolto; se il saluto non arriva si ascolta comunque. Prima del 19/12 il telefono della barra
  apriva il dialogo e avviava la voce senza salutare. Test: `tests/js/lex_colloquio_apertura.test.mjs`.
- **Motore di riserva.** Quando il colloquio dello studio non è disponibile nella pagina, il motore del browser
  (`colloquioVocale.ts`) saluta con `salutoDellOra()`: stesse fasce del server, ora di Roma, senza nome.
- **Sul computer.** Se il browser non ha il riconoscimento italiano locale, `listen()` passa direttamente al
  microfono elaborato dal processo audio di IUSENTRA (`capture`), senza messaggi di errore; il messaggio
  «Riconoscimento italiano locale non disponibile» resta solo se l'audio del server è spento.
- **Processo audio sul PC dello studio.** Stessa immagine di produzione (`experiments/lex_voice/Dockerfile`: Piper
  `it_IT-paola-medium` e faster-whisper), container `iusentra-lex-voce` senza rete, in sola lettura, senza privilegi,
  che parla con l'applicazione solo dal socket privato (volume `iusentra-lex-voce-socket`, montato in
  `/run/iusentra-lex-voice-private/socket`). Variabili dell'applicazione: `IUSENTRA_LEX_GENERAL_SERVER_AUDIO=1` e,
  solo sul PC dove il container gira come root, `IUSENTRA_LEX_VOICE_LOCAL_ROOT=1` (`private_socket_ready(...,
  allow_root=True)`: stessi controlli su proprietario e permessi; in produzione la variabile non c'è e root resta
  rifiutato). Script: `~/iusentra-controlli/rilascio-locale-20261219/crea-iusentra-lex-voce.sh`.
- **Periodo con impegni già trascorsi.** «Quali udienze ho questa settimana?» a settimana quasi finita: se non ne
  restano ma nel periodo ce n'erano, la risposta dice «Da oggi fino al … non risultano altre udienze» e nomina
  quelle già trascorse (`already_held` in `web/services/lex_colloquio_studio.py`), invece di «Non trovo riscontri».
  Test: `tests/test_lex_colloquio_orario_note.py`.

## Correzioni dalla prova con audio vero (19/12/2026)

Prova: Chromium di prova con microfono simulato da file (domande dette con Piper, voce diversa da quella di Lex),
processo audio locale, fascicoli reali; trascrizioni e audio in
`~/iusentra-controlli/misure/chiamata-20261219/prova-audio/`. Difetti trovati e corretti:

- **Comandi storpiati dal riconoscimento** (`lex/voce_giuridica/comandi_detti.py`, applicato da `domanda_da_parlato`):
  la prima parola della frase torna il comando detto quando dista una lettera da un solo comando dell'elenco
  («Segnani» → «Segnami», «Fisami» → «Fissami», «Triassumilo» → «Riassumilo»); «annula», «a nulla», «annolla» →
  «annulla»; «Leggi 1000 articolo» → «Leggimi l'articolo». Parole vere («segnali», «fissati», «termine») e
  conferme non si toccano. Test: `tests/test_lex_voce_comandi_detti.py`.
- **Annullare.** «Annulla» non è mai una domanda per Lex AI: chiude il chiarimento rimasto in sospeso o dice che
  non c'è nulla in sospeso. Con una proposta in attesa, una frase che comincia con «no» o che dice «annulla» la
  lascia cadere (`rifiuto_di_una_proposta` in `lex_segretaria_conferme.py`).
- **Date senza anno** (`period` in `lex_colloquio_studio.py`): vale l'occorrenza più vicina a oggi.
- **Quadro della pratica a voce** (`quadro_parlato` in `lex_voce_naturale.py`): niente nome dell'ultimo file,
  istruzioni da schermo, stato tecnico del deposito, codice dell'oggetto e ripetizioni della stessa data. Il testo
  scritto resta completo.
- **Atti, scadenze, appuntamenti.** «…per il cliente di questa pratica» è il cliente del fascicolo; la scadenza
  chiesta senza pratica mentre è aperta una pratica si propone per quella; il titolo dell'appuntamento non porta
  l'articolo della data; i campi «Nessuno» non si dicono.
- **Documenti.** Per una lettura semplice («leggimi il ricorso») si sceglie l'atto il cui nome comincia con il tipo
  chiesto; la porzione letta si chiude a fine frase (`lex_lettura_atti.py`).
- **Presentazione sul computer.** `lex-chiamata.js` applica la schermata della chiamata anche sul computer
  (`is-scrivania`: scheda al centro). Chiusura a voce: `FINE_CHIAMATA` in `lex-colloquio.js`.
- **Tempi misurati** (PC dello studio, processo audio con 8 processori): dalla fine della frase al testo riconosciuto
  2,1-3,5 s (0,7-1,1 s sono la pausa che chiude il turno); risposta del colloquio 0,0-1,2 s (atti e Lex AI fino a
  9 s, con la frase d'attesa); inizio della voce 0,6-2 s.
- **Limiti.** Il riconoscitore locale (faster-whisper `small`) sbaglia ancora parole dentro il testo dettato (una
  nota, un nome): per questo ogni scrittura viene riletta prima della conferma. Il modello `medium` non ha dato
  risultati migliori sulle stesse frasi ed è tre volte più lento.

## Ritmo della voce scelto dall'avvocato (19/12/2026)

L'avvocato ha ascoltato tre campioni (`length_scale` 1,10, 1,20 e 1,30, pausa fra le frasi 450 ms) e ha scelto il
primo. Valori predefiniti nel codice del processo audio (`experiments/lex_voice/speech_engine.py`): `LENGTH_SCALE =
1.10` e `SENTENCE_PAUSE_MS = 450`; `LEX_VOICE_LENGTH_SCALE` e `LEX_VOICE_SENTENCE_PAUSE_MS` li cambiano senza
ricostruire l'immagine. Nel browser la voce del dispositivo usa `rate = 0.94` (`lex-colloquio.js`,
`colloquioVocale.ts`). Variabilità della voce (`noise_scale`, `noise_w`): restano i valori del modello, perché il
riascolto automatico non ha misurato differenze (parole ritrovate su 100, sei risposte vere della chiamata: 89,8 alla
velocità di prima, 89,3 a 1,10, 89,5 con la dizione più ferma; misure e audio in
`~/iusentra-controlli/misure/chiamata-20261219/voce-lenta/`). Le pause sulle virgole sono quelle della voce,
allungate del dieci per cento dalla velocità: non si spezza la frase alle virgole per non alterare l'intonazione.
L'articolo chiesto in sigla si annuncia «articolo 2043 c.c.», che la voce legge «articolo duemilaquarantatré del
codice civile».
