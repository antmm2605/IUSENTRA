"""Proposta di modifica delle note operative nel modulo nativo del fascicolo."""
from __future__ import annotations

import json
import re
from urllib.parse import quote, urlencode

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(?:imposta|aggiorna|modifica|sostituisci)\s+(?:le\s+)?(?:note|annotazioni)(?:\s+operative)?"
    r"\s+(?:del fascicolo|della pratica)(?:\s+(.+?))?\s+(?:a|con|in)\s+"
    r'(?:"([^"\r\n]+)"|“([^”\r\n]+)”|«([^»\r\n]+)»)\s*[.!?]?\s*$',
    re.I,
)


_AGGIUNGI = re.compile(
    r"\s*aggiungi\s+(?:la\s+nota\s+)?"
    r'(?:"([^"\r\n]+)"|“([^”\r\n]+)”|«([^»\r\n]+)»)\s+'
    r"(?:alle note(?: operative)? del|al)\s+fascicolo(?:\s+(.+?))?\s*[.!?]?\s*$",
    re.I,
)

_IN_CHAT = re.compile(r"^(imposta|aggiorna|modifica|sostituisci|aggiungi) in chat\s+", re.I)


def modifica_note_fascicolo_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    domanda = _IN_CHAT.sub(r"\1 ", question, count=1)
    in_chat = domanda != question
    aggiunta = _AGGIUNGI.fullmatch(domanda)
    match = aggiunta or _RICHIESTA.fullmatch(domanda)
    if not match:
        return None

    from flask import current_app
    from web.helpers import get_fascicoli
    from web.services.permessi_route import utente_ha_permesso

    def risposta(testo: str, blocco: dict | None = None, azioni: tuple = ()) -> dict:
        payload = direct_answer_payload(question, testo, query_type="modifica_note_fascicolo")
        if blocco:
            blocchi = [blocco]
            if azioni:
                blocchi.append({"type": "actions", "items": list(azioni)})
            payload["lex_unified_chat"] = {"engine": "Fascicoli IUSENTRA", "renderer_blocks": blocchi}
        return payload

    if not all(utente_ha_permesso(chiave) for chiave in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di modificare le note del fascicolo.")
    if aggiunta:
        *testi, riferimento = match.groups()
    else:
        riferimento, *testi = match.groups()
    nota = next(testo.strip() for testo in testi if testo is not None)
    if not nota or len(nota) > 500:
        return risposta("Indica il testo delle nuove note tra virgolette, fino a 500 caratteri.")
    try:
        pratiche = fascicoli_per_riferimento(
            get_fascicoli(), (riferimento or "").strip(' “„”«»"'), fascicolo_id,
        )
    except Exception:
        current_app.logger.exception("Lex non ha potuto risolvere il fascicolo per aggiornare le note")
        return risposta("La ricerca del fascicolo non è disponibile in questa richiesta.")
    if len(pratiche) != 1:
        return risposta("Indica un solo fascicolo visibile. Puoi usare il numero interno o il numero e l’anno di RG con l’ufficio giudiziario.")
    fascicolo = pratiche[0]
    campo = "aggiungi_note" if aggiunta else "note"
    valori = json.dumps({campo: nota}, ensure_ascii=False)
    comando = f"Modifica i dati del fascicolo id {fascicolo.id} {valori}"
    if in_chat:
        from .http_modifica_dati_fascicolo import modifica_dati_fascicolo_http_payload

        return modifica_dati_fascicolo_http_payload(comando)
    fid = quote(str(fascicolo.id), safe="")
    dati = {"id": fascicolo.id, "revisione": fascicolo.revisione_modifica, "note": nota}
    if aggiunta:
        dati["operazione"] = "aggiungi"
    parametri = urlencode(dati)
    azione = "aggiungere il testo alle" if aggiunta else "sostituire le"
    campi = [{"label": "Testo da aggiungere" if aggiunta else "Nuove note operative", "value": nota}]
    if fascicolo.tribunale:
        campi.append({"label": "Ufficio giudiziario", "value": fascicolo.tribunale})
    return risposta(f"Verifica il testo e premi «Salva modifiche» per {azione} note operative.", {
        "type": "client_card", "title": fascicolo.titolo, "fields": campi,
        "actions": [{"label": "Apri Modifica fascicolo", "href": f"/fascicoli/{fid}/modifica#lex-note?{parametri}"}],
    }, ({"label": "Prepara modifica note in chat", "prompt": comando},))
