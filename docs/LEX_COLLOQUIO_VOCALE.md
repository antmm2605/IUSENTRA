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
