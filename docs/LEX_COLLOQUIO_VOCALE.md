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

## Passo di una persona al telefono (24/12/2026)

L'avvocato: «mi sembra che rispetto a una persona parli un poco più veloce, tarala come una persona reale». Misura
sul processo audio (Piper `it_IT-paola-medium`, quattro risposte tipiche di Lex, sillabe contate sul testo detto):

| `length_scale` | sillabe al secondo, in tutto | mentre parla |
|---|---|---|
| 1,10 | 5,62 | 7,68 |
| 1,20 | 5,26 | 7,22 |
| 1,25 | 5,12 | 6,99 |
| 1,30 | 5,01 | 6,84 |

Una persona calma al telefono parla intorno alle 6,5-7 sillabe al secondo: nuovi valori predefiniti
`LENGTH_SCALE = 1.25` e `SENTENCE_PAUSE_MS = 600`. Il processo audio di produzione (`lex-voice-private`) non si
aggiorna con il deploy ordinario: va ricostruito dall'immagine di `experiments/lex_voice/Dockerfile`.

## Conversazione come con una persona (24/12/2026)

Prova a voce con frasi dette liberamente (scenario `g` in `~/iusentra-controlli/misure/chiamata-20261219/prova-audio/`).
Difetti trovati e corretti (test: `tests/test_lex_colloquio_come_persona.py`):

- **Saluto con «come va?»**: «Buonasera Lex, come va?» → «Buonasera, Avvocato …. Bene, grazie. Mi dica pure.»;
  senza saluto «Bene, grazie, Avvocato. Mi dica pure.» (`risposta_al_saluto` in `lex_segretaria.py`).
- **«Domani ho qualcosa di importante?»**, «sono libero domani?», «domani cosa ho?»: con un giorno detto,
  «qualcosa» sono udienze, appuntamenti e scadenze insieme (`_AGENDA_DETTA` in `lex_colloquio_studio.py`); prima
  si leggeva solo l'agenda e si taceva un appello in scadenza.
- **«Me lo ripeti?»**, «come hai detto?», «non ho sentito»: Lex ridice l'ultima risposta («Certo, le ripeto. …»),
  con la stessa fonte; nella lettura di un atto resta la ripetizione propria della lettura.
- **Recapito mancante**: «Non ho un numero di telefono registrato», non «il telefono è non registrato».
- **«Quella dell'appello quando scade esattamente?»**: la scadenza è quella appena nominata (o la prossima), il
  titolo senza la coda tecnica e con la pratica, e le omonime si contano solo fra quelle ancora da venire
  (`_seguito_scadenza` in `lex_colloquio_seguiti.py`).

Revisione indipendente e telefonate `g` e `h` del 25/12/2026 (test: `tests/test_lex_colloquio_revisione_20261225.py`):

- **Disponibilità**: «sono libero/disponibile/impegnato», «ho tempo» con un giorno detto riguardano tutto lo studio
  anche mentre si parla di una pratica, e la risposta comincia con sì o no («No, lunedì 28 ha 1 scadenza. Scade…»).
  Le forme sono una sola (`LIBERO_DETTO`), usata anche da `lex_colloquio_panoramica._agenda`.
- **Ripetere**: solo se la frase chiede soltanto di ripetere (`_SOLO_RIPETERE`); una risposta conservata tagliata si
  ripete dall'inizio dicendolo.
- **Nome ridotto**: se per trovare il cliente si toglie una parola detta accanto al nome, Lex chiede «Intende …?» e
  il «sì» sceglie l'unico cliente proposto (`cliente_detto`).
- **Frase storpiata**: il modello piccolo risponde `NON CAPITO` e Lex dice «Scusi, non ho capito bene. Può
  ripetere?» senza perdere il contesto; le domande di diritto sul termine vanno a Lex AI.
- **Guardia dei giorni**: «oggi», «domani» e i giorni della settimana solo se nei dati o calcolati da una data in
  cifre; ogni «lunedì 28» deve corrispondere ai dati. Gli intercalari in apertura («Ok, perfetto.») si tolgono.
- **Riconoscimento**: giorni della settimana, agenda e «PEC nuove oggi» nel lessico e nel contesto del dettato.

Secondo giro del 25/12/2026 («deve essere tutto perfetto», stesso file di test):

- **Permessi**: senza `agenda.leggi` la panoramica non legge l'agenda e le letture del colloquio (agenda, scadenze,
  casella PEC) rifiutano da sole; con una sola fonte consultabile Lex non dice «libero» ma «Domani non ha scadenze.
  L’agenda non è consultabile con i permessi attuali.».
- **Intercalari**: «Allora.», «Ehm», «Ecco» detti da soli (anche il frammento rimasto parlando sopra Lex) ricevono
  «Mi dica.» in pochi centesimi di secondo; «Senti» riceve «Certo, la ascolto.». Con una conferma, una scelta o una
  lettura in corso la frase resta ai loro gestori (`_solo_intercalare`, `_IN_SOSPESO`).
- **Pause**: «Un attimo», «aspetta un momento» → «Certo, faccia con calma.»; «ti spiego» → «Prego, la ascolto.»;
  «ne parliamo dopo» → «Va bene, ne parliamo quando vuole.» (`_scambio_breve` in `lex_filo_dialogo.py`).
- **A chiamata avviata** «Pronto?», «Mi senti?», «Ci sei?», «Lex?» non risalutano: «Sì, la sento, Avvocato. Mi dica
  pure.» (`risposta_al_saluto(..., in_corso=True)` quando la storia della chiamata non è vuota).
- **Periodi detti per intero**: «dal 4 al 10 gennaio», «dal 04/01/2027 al 10/01/2027», «fra il … e il …», «fino al
  10 gennaio», «nei prossimi 15 giorni», «questo mese», «il mese prossimo», «a gennaio» (`_periodo_detto`); un periodo
  rovesciato chiede di ripeterlo.
- **Offerte mantenute**: al «sì» dopo «Ce ne sono altri N: vuole che continui?» Lex prosegue («Proseguo. …»,
  `more`/`offset` nello stato degli impegni), al «no» chiude con garbo; tolte le offerte senza seguito. La voce
  riformulata non aggiunge domande che non stanno nei dati e chiude con la domanda dei dati se c'è
  (`_domande_dei_dati`), e tiene il «Sì»/«No» iniziale della risposta (`_con_risposta`).
- **Scadenze**: la stessa scadenza registrata da più ricevute PEC si dice una volta, con la pratica; le parole vuote
  («della», «prossima», i mesi) non scelgono una scadenza per titolo.
- **Lei, non tu**: gli elenchi chiedono «Dica “continua”».

## Modello della voce sulla scheda grafica del PC (24/12/2026)

Il motore del modello della voce (`web/services/lex_voce_motore.py`) è il PC dello studio attraverso il ponte privato
(`web/services/lex_pc_privato.py`, `deploy/private-lex/README.md`) per i soli studi di `PCT_LEX_PC_PRIVATO_STUDI`;
in produzione, se il PC è spento, Lex legge la frase dei dati (`PCT_LEX_VOCE_SOLO_PC=1`). Le pause dopo una
risposta lenta valgono per il solo motore lento; la scheda grafica dell'Ollama dello stesso host si legge dai modelli
in memoria (`size_vram`) o si dichiara con `PCT_LEX_VOCE_SCHEDA_GRAFICA`; quanto visto resta ricordato anche dopo
un riavvio dell'app (file `iusentra-lex-voce-scheda.json` nella cartella temporanea), così il modello si precarica
all'inizio della chiamata. La verifica del PC gira sempre in sottofondo e un solo caricamento per motore.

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

## Voce sempre pronta: niente swap per il processo audio (25/12/2026)

Prova a voce di sera sul PC: il saluto non si sentiva («Lettura vocale non disponibile») e poi il riconoscimento della
prima domanda superava i 14 secondi ammessi, con risposta 503. Causa: il container `iusentra-lex-voce` era stato
creato con `--memory 3g` senza `--memory-swap`, e Docker in quel caso concede altrettanto swap. Fra una chiamata e
l'altra i modelli (Piper e faster-whisper) finivano sul disco (730 MB) e la prima frase li ricaricava a pochi MB al
secondo. Regole:

- **Memoria senza swap** per il processo audio: sul PC `--memory 3g --memory-swap 3g` (applicato anche al container in
  uso con `docker update` e riavvio), in produzione `memswap_limit` uguale a `mem_limit` in
  `deploy/hetzner/docker-compose.lex-voice-private.yml`. Gli script di creazione del PC lo riportano.
- **Causa nel registro**: un 503 della voce scrive operazione, tipo d'errore, causa e durata
  (`web/services/lex_colloquio_audio.py`, «Voce del server non disponibile (sintesi): AudioWorkerError <- TimeoutError
  dopo 32.0 s»), mai il testo detto o sentito. Test: `tests/test_lex_voce_code_e_scheda_video.py`.
- Dopo la correzione (giro `giro-h10` in `~/iusentra-controlli/misure/chiamata-20261219/prova-audio/`): 7 turni su 7
  capiti, riconoscimento in 1,9-2,7 s, voce pronta 0,5-3 s dopo la risposta. Nella stessa prova: a chiamata avviata il
  saluto non ripete il cognome («Buonasera, Avvocato. Mi dica pure.», `web/services/lex_segretaria.risposta_al_saluto`)
  e «1 udienza» si dice «un'udienza», «1 appuntamento» «un appuntamento» (`lex/voce_giuridica/pronuncia.py`).

## Domande di vita quotidiana: risposta onesta (25/12/2026)

L'avvocato ha chiesto a Lex parla «Domani vado al lavaggio a lavare la macchina, come mi conviene andare, a piedi o
in macchina?». La domanda finiva a Lex AI: con «domani» leggeva un resoconto tecnico dell'agenda, senza «domani»
dopo 60 secondi diceva di non aver finito. Il modello locale del PC (gemma3:4b), provato su domande di questo tipo,
sbaglia circa metà delle risposte di buon senso; l'avvocato ha scelto la **risposta onesta**:

- Lex risponde subito «Su questo non saprei aiutarla, Avvocato: io seguo l'agenda, le pratiche e la posta dello
  studio.» Se la domanda nomina un giorno (oggi, domani, dopodomani, un giorno della settimana) aggiunge che cosa dice
  l'agenda di quel giorno, letta dal colloquio come «impegni di domani»: «Su questo non saprei aiutarla, Avvocato. Le
  posso dire però che domani non ha impegni.» Le frasi sono fisse (`web/services/lex_colloquio_vita.py`): il modello
  non scrive niente di ciò che Lex dice qui.
- **Chi riconosce la domanda**: le regole senza modello di `lex/ambito_domande.py` (le stesse della chat, che dà la
  risposta «fuori ambito» immediata) oppure il modello locale, che fra le forme del colloquio può rispondere «FUORI»
  (`lex_colloquio_naturale.capisci`). Basta una parola del diritto, dello studio o del software (danni, multa,
  condominio, termini, udienza, PEC, cliente…) perché la domanda resti a Lex.
- **Quando**: solo dove la domanda finirebbe a Lex AI, cioè quando nessun gestore dello studio l'ha riconosciuta.
  «Domani ho tempo per andare dal meccanico?» resta una domanda di agenda («Sì, domani non ha impegni…»).
- **Posta solo se nominata**: il modello proponeva «pec non lette di oggi» a domande di diritto («incidente… a chi
  chiede i danni?»); una richiesta della posta vale solo se l'avvocato ha nominato posta, PEC, messaggi, notifiche o
  cancelleria, nella frase o nella precedente.
- **Saluto e pause**: l'apertura scrive nel contesto che il saluto è stato detto (il primo «Buonasera»
  dell'avvocato riceve «Buonasera, Avvocato. Mi dica pure.»). Dopo più di un quarto d'ora di silenzio a chiamata aperta
  il contesto scade: la chiamata riprende da capo e risponde, e solo una conferma, una scelta o una lettura in sospeso
  si annullano con «È passato troppo tempo e ho annullato quello che era in sospeso. Mi ripete la richiesta?».
- Test: `tests/test_lex_colloquio_vita_quotidiana.py`.

## Domande di diritto dette in generale (25/12/2026)

Nella stessa prova serale tre domande di diritto, dette come le direbbe un cliente, non ricevevano una risposta da
avvocato:

- «Il mio cliente ha avuto un incidente con la macchina, a chi chiede i danni?»: «il cliente» faceva cercare un
  nominativo («Non trovo un cliente con questo nominativo»). Una domanda di diritto che nomina il cliente senza dire chi
  è (`lex/ambito_domande.questione_giuridica`: danni, incidenti, multe, contratti, famiglia, casa, lavoro) va ora
  subito a Lex AI, senza passare dal modello locale. In Lex AI «a chi chiede i danni?», «chi mi paga i danni?», «come
  chiediamo i danni?» indicano il danneggiato (`lex/harness/lato.py`): la risposta è quella del sinistro stradale
  (art. 2054 c.c., procedura verso l'assicurazione), non più la scelta fra danneggiato e responsabile.
- «Il condominio può vietarmi di tenere il cane?»: nel catalogo di Lex AI mancava la regola e l'indice dei vicini
  proponeva «difesa del condominio» e «impugnazione della delibera». Nuova regola `dr_animali_condominio`
  (`lex/harness/fattispecie/materia_civile_sostanziale.py`): art. 1138, ultimo comma, c.c., art. 1137 c.c. e art. 5
  d.lgs. 28/2010, con il testo vigente dell'archivio Normattiva. A voce: «No: il regolamento di condominio non può
  vietare di possedere o detenere animali domestici…».
- Una regola aggiunta dopo la costruzione dell'indice dei vicini non ha esempi nell'indice: nella variante S i vicini
  la «smentivano» sempre. Ora i vicini non possono smentire una regola che non conoscono (`lex/harness/vicini.conosce`):
  con il segnale sicuro delle regole decide la regola, come quando l'indice non c'è. Non serve ricostruire l'indice
  sul server per ogni regola nuova.
- «Ho preso una multa per eccesso di velocità, posso fare ricorso?» resta una domanda fra due strade (ricorso al
  Prefetto o al Giudice di pace, termini e giudici diversi): è la regola dei rimedi gemelli voluta dall'avvocato.
- Voce delle risposte di Lex AI: titoli condizionali («Se il caso riguarda…»), «Questi riferimenti sono pertinenti
  all'ipotesi» e righe dei riferimenti con l'indirizzo Normattiva restano scritti e non si dicono; una riga senza
  punto si dice come frase a sé (`web/services/lex_voce_naturale.lex_parlato`).
- Test: `tests/test_lex_colloquio_vita_quotidiana.py`, `tests/test_lex_harness_lato_ruoli.py`,
  `tests/test_lex_harness_materia_civile_sostanziale.py`, `tests/test_lex_harness_riconoscimento_s.py`.

## Chiamata senza il modello della voce (26/12/2026)

Sul PC dello studio la scheda video (12 GB) non contiene insieme il modello della voce (`gemma3:4b`, 3 GB), il modello
di Lex AI (`iusentra-lex:9b`, 7,2 GB con il suo contesto), quello delle ricerche (`embeddinggemma`) e il riconoscimento
della voce. Quando Lex AI carica il suo modello, Ollama toglie quello della voce; ricaricarlo di notte, con la memoria
del PC quasi piena, ha richiesto oltre 30 secondi (prova del 26/12/2026). Nel frattempo la voce naturale va oltre i 4
secondi di attesa e si sospende per un minuto, e la chiamata prosegue con le sole regole. Le regole devono quindi bastare
da sole per le frasi comuni:

- gli acquisti di tutti i giorni («dove posso comprare un caricabatterie per il telefono?») ricevono la risposta onesta
  prima della ricerca di un cliente che la frase non nomina; con una parola del consumatore (garanzia, difetto,
  restituzione) la domanda resta dello studio;
- «me lo ripeto», come il riconoscimento scrive talvolta «me lo ripeti», ridice l'ultima risposta.

Il riconoscimento della voce sul PC usa la scheda video anche senza `nvidia-container-toolkit`: il container riceve
`/dev/dxg` e le librerie di `/usr/lib/wsl/lib` (frase di 4,6 s: 0,3-0,4 s invece di 2,2-2,8 s sul processore). Sul
server di produzione non c'è scheda video: riconoscimento e sintesi restano sul suo processore.

### I modelli insieme sulla scheda video (misura del 26/12/2026)

| Modello | Uso | Memoria della scheda |
|---|---|---|
| `gemma3:4b`, contesto 4096 | voce | 4,2 GB |
| `iusentra-lex:9b`, contesto 8192 | Lex AI | 5,4 GB |
| `iusentra-lex:9b`, contesto 16384 | Lex AI | 5,7 GB (Ollama ne prevede 7,2 e toglie gli altri) |
| `embeddinggemma:300m` | ricerche | 0,6 GB |

Con `LEX_NUM_CTX=16384` Ollama toglie il modello della voce a ogni domanda per Lex AI; con 8192, il valore predefinito
del software e quello della produzione, restano insieme e la voce risponde in 0,1 s. Sul PC servono quindi
`LEX_NUM_CTX=8192` nel container e `OLLAMA_MAX_LOADED_MODELS=3` nel servizio Ollama: con 2 le ricerche tolgono uno
degli altri due modelli.

## Dal racconto alla risposta: modello di decisione (27/12/2026)

Base normativa: ogni risposta è una voce di legge con le parole della norma vigente (archivio Normattiva); il modello sceglie la voce, non scrive il testo.

1. **Porta** (`lex/ambito_domande.py`, `lex/harness/voci_vicine.questione_di_legge`). Un ordine («prepara…», «mi leggi…»), una battuta o una domanda sui dati restano allo studio. Un fatto raccontato va alla legge se il modello è certo che si parli di diritto (`CERTO_RACCONTO`, `CERTO_DOMANDA`, `CERTO_CORTA`).
2. **Regole**. `scheda_di_base` riconosce la voce breve dalle parole; `dati/confini.txt` dice con quali parole deve lasciare il posto; `voce_avvocato` dà la precedenza allo strumento completo quando parla l'avvocato per un cliente.
3. **Prima lettura** (`decisione.py`). Il vettore della frase (embeddinggemma) e le parole danno una percentuale per ogni argomento; vi si somma la somiglianza con i racconti più vicini di ciascun argomento (`PESO_STORIA`, media dei `STORIE` più simili), che riconosce i casi rari. Gli argomenti esclusi da `confini.txt` escono dalle candidate. I pesi stanno in `dati/decisione.npz`, con l'impronta delle frasi di addestramento: se le frasi cambiano, `test_lex_harness_decisione.py` chiede di riaddestrare.
4. **Seconda lettura** (`giudice.pesi`). Se la certezza è sotto 0,90 il modello locale di Lex AI legge la frase e le voci in testa, dalla meno alla più probabile, e restituisce la probabilità di ciascuna. Le due letture pesano uguale.
5. **Soglie**. Una lettura: 0,90 sicura, 0,55 probabile. Due letture: 0,80 sicura (99,1% giuste sulle 476 frasi di prova), 0,50 probabile (95,5%). Sotto si chiede.
6. **Conferma** (`conferma.py`, `affini.py`). Lo strumento o la regola riconosciuti dalle parole rispondono se il modello non è certo di un argomento estraneo; se un'altra lettura resta possibile (`ALTERNATIVA`) la risposta la offre accanto.
7. **«Nessuna di queste»**. La frase e gli argomenti rifiutati restano in memoria; il particolare aggiunto si legge insieme al racconto (`decisione.senza`).

8. **Scelta detta a vuoto e compensi**. «La prima» senza una scelta in corso riceve una risposta immediata (`lex_colloquio_scelte.scelta_a_vuoto`). La domanda sul proprio compenso (`ambito_domande.chiede_il_proprio_compenso`) va al calcolatore del D.M. 55/2014 prima della legge; il seguito su cassa e IVA dice solo il totale.

9. **In chiamata il dubbio si chiede** (27/12/2026). Se un'altra lettura vale almeno `voci_vicine.ALTRA_LETTURA_AL_TELEFONO` (un quinto) di quella che Lex sta per dire, propone la scelta prima di rispondere; se il modello di decisione tace vale la certezza sotto `CERTEZZA_AL_TELEFONO` (0,85). Nella chat scritta resta la risposta pronta con le alternative a un clic.
10. **«No, non è questo»**. Le altre letture della frase restano in memoria (`altre_lex`) e Lex le propone (`lex_colloquio_scelte.non_era_questo`), anche quando viene interrotta; senza altre letture chiede un particolare. La scelta proposta si ricorda su ogni percorso (`lex_colloquio_studio._con_le_scelte`). «La seconda» detta da sola è la posizione, anche se una voce si chiama «secondo…».

11. **Battute della conversazione** (`web/services/lex_colloquio_battute.py`, 27/12/2026). «E quindi?», «lei che cosa mi consiglia?» leggono il seguito della risposta; «ho capito», «ci penso», «può parlare più piano?», «che bella giornata» ricevono una frase subito. Una battuta non riconosciuta (`_conversazione` per il modello) si fa ripetere: cercarla fra norme e dati porta solo attesa. Il tempo scaduto del modello in chiamata dice `in_chiamata.TROPPO_TEMPO`, senza leggere dati presi a caso. La velocità della voce non si può ancora cambiare durante la chiamata: Lex lo dice.

12. **Persone, luoghi e uffici** (`web/services/lex_voce_nomi.py`, 28/12/2026). Una maiuscola dentro la frase è il nome di un cliente solo se non è un luogo, un ufficio o una sigla. Il luogo si riconosce da come è detto («a Milano», «dal Marocco», «il tribunale di Lodi»), perché Messina, Genova e Ferrara sono anche cognomi. Comuni e Stati vengono da `pct/data/belfiore.json`.
13. **Numeri di articolo** (`lex/voce_giuridica/suffissi.py`, 28/12/2026). Un solo elenco di suffissi latini per lettura, citazioni e controlli. Un articolo può avere due nomi: «2545-quinquiesdecies» in Gazzetta, «2545-quindecies» nell'indice dell'archivio.
14. **Norme che cambiano a una data certa** (`lex/harness/vigenza_differita.py`). `dati/passaggi_testi_unici.tsv` dice per ogni articolo fiscale di oggi quello dei testi unici in vigore dal 01/01/2027 e, se servono, le parole nuove. Un argomento nuovo che cita una norma fiscale va aggiunto alla tabella: lo controlla `tests/test_lex_harness_testi_unici_fiscali.py`.

Misura del 27/12/2026 (1.512 argomenti, frasi mai usate per l'addestramento, percorso completo del colloquio): 100 storie nuove, circa 90 giuste subito; 1.490 frasi di tutti i banchi, 80% subito, 91% subito o dopo una domanda, 94% almeno a un clic. Il numero va rimisurato a ogni lotto con frasi nuove: quelle già viste dicono solo se si è tornati indietro.

Misure oneste del 27/12/2026, ciascuna su 100 frasi mai usate né per addestrare né per scegliere gli argomenti, con giudizio severo su ogni risposta letta per intero. Banco 33 (2.390 argomenti): senza la regola della chiamata 73 giuste subito, 81 subito o dopo una domanda, 17 sbagliate dette; con la regola 67, 94 e 1. Banco 34 (2.421 argomenti): 71 subito, 86 subito o dopo una domanda, 4 sbagliate, 9 domande senza la voce giusta: mancavano gli argomenti, scritti lo stesso giorno. Il numero da considerare è quello del primo passaggio, non quello dopo le correzioni. Tutti i banchi insieme (556 frasi etichettate): 66,7% subito, 96,4% subito o dopo una domanda. Provati in locale due modelli di lettura più grandi (Qwen3-Embedding 0.6B e BGE-M3): da soli 82,7% e 86,1% contro 86,7% di quello in uso; insieme al massimo 88,4%. Non adottati. Il banco va eseguito a macchina libera e con il modello di Lex AI già caricato: altrimenti la seconda lettura manca e il numero scende.

Misure oneste del 28/12/2026, stesso metodo. Banco 36 (3.020 argomenti): circa 95 su 100. Banco 37 (4.009 argomenti): 87; 13 errori, quasi tutti argomenti con pochi racconti, più il difetto dei luoghi presi per clienti. Banco 38 (4.013 argomenti, dopo le correzioni): 97, delle quali circa metà dopo una domanda. Banco 39 (casi comuni, dopo le ultime correzioni): 99, 65 subito e 34 dopo una domanda. Le frasi sono scritte da chi costruisce gli argomenti: dicono se la copertura cresce, non sostituiscono le telefonate vere.

Partenza degli argomenti precisi (27/12/2026, 1.896 argomenti): quelli dei lotti sono casi rari e partono un poco indietro (`decisione.PARTENZA_PRECISI`), così a parità di lettura vince l'argomento comune. Misura del solo modello su 1.425 frasi mai viste: primo posto giusto dall'86,0% all'86,7%, fra i primi tre 96,3%, errori sopra il 90% di certezza dal 2,3% all'1,5%.

Ascolto: con la scheda video il riconoscimento usa un contesto con le sigle dello studio (`LEX_VOICE_STT_CONTESTO_SCHEDA`), il modello piccolo su processore tiene quello precedente; `sigle_sentite.py` corregge le sigle sentite male solo accanto alle parole che le confermano. L'ascolto si chiude dopo 40 secondi di silenzio.

Come si aggiunge un argomento: file in `lex/harness/dati/argomenti/` (`@ regola | materia | nome`, righe `+` con le parole della norma fra graffe, `>` consigli, `?` dati, `~` almeno otto racconti), poi `scripts/lex_harness_norme_materie.py`, `scripts/controlla_argomenti.py`, `scripts/addestra_decisione.py`. Due argomenti con la stessa risposta vanno sulla stessa riga di `dati/gemelli.txt`. Dopo ogni aggiunta si eseguono tutte le prove `tests/test_lex_harness*.py` e `tests/test_lex_colloquio*.py`: una voce nuova può prendere domande destinate a un'altra.

## Parti, linguaggio giuridico, latino e numeri romani (27/12/2026)

Richiesta dell'avvocato: «Lex parla deve sapere leggere le parti, il linguaggio giuridico, il linguaggio giuridico in latino, i numeri romani».

**Lettura** (`lex/voce_giuridica/`):
- `parti.py`: «c/», «c.», «vs», la barra fra due nomi e i titoli dei registri («ROSSI MARIO+ 1 / MINISTERO…+ 2») diventano «contro», «più un altro», «più altri due»; «p.c.» è «parte civile» davanti a un nome e «per conoscenza» davanti a un titolo; le intestazioni tutte maiuscole si leggono come parole, le sigle (INPS, MIM) restano sigle.
- `numerali.py` e `numeri.py`: numeri romani da I a CCCXCIX letti come ordinali dove la lingua lo vuole («Giovanni XXIII», «XX secolo», «comma II», «IV-V sez.»); «XXX» resta com'è, perché negli atti copre un nome omesso; frazioni e quote («1/3»).
- `dizionario.json`: abbreviazioni degli atti (ricorrente, resistente, rappresentato e difeso, elettivamente domiciliato…) e 386 locuzioni latine con l'accento. È l'unica fonte anche per il browser (`python -m lex.voce_giuridica.esporta`).

**Comprensione**:
- `latino_sentito.py`: il riconoscimento scrive il latino con parole italiane di suono vicino. Solo nelle domande sul significato si confronta il suono con il dizionario; se due locuzioni sono ugualmente vicine non si sceglie. Misura: 357 su 386 capite, 29 non capite (Lex lo dice), nessuna scambiata.
- `lex/harness/glossario_latino.py` con `dati/latino.txt`: traduzione, significato e norma vigente. Se l'argomento è incerto e la domanda usa una locuzione che ha la sua norma, il significato prende il posto della scelta fra argomenti lontani.
- `lex/harness/partizioni.py`: «che cosa prevede il titolo III del libro IV del codice civile?», dall'albero ufficiale di Normattiva.

**Prova**: 443 frasi dette con la voce del PC e riascoltate dal riconoscimento; telefonata vera del 27/12/2026 con latino, parti, libri e titoli (`tests/test_lex_voce_giuridica_parti_romani_latino.py`, `test_lex_voce_giuridica_latino_sentito.py`, `test_lex_harness_glossario_latino.py`, `test_lex_harness_partizioni.py`).
