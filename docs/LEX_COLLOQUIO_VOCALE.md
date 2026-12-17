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
6. **Voce** (`web/services/lex_voce_naturale.py`): accanto al testo scritto, preciso, il campo `voice` dice la
   risposta come al telefono (date «oggi»/«giovedì 24 dicembre», orari, importi, telefoni, uffici).

Ponte, seguiti, operazioni e compensi sono attivi in esercizio e spenti nei test unitari del colloquio
(`LEX_COLLOQUIO_PONTE_LEX_AI`), che verificano le risposte del colloquio da sole.
Test: `tests/test_lex_colloquio_voce_e_ponte.py`.
