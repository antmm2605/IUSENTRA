"""Apertura del foglio bianco con il contesto verificato del fascicolo."""

import re
from urllib.parse import urlencode

from .formatting.ui_payloads import direct_answer_payload


_APRI = re.compile(
    r"(?:apri (?:l['’]editor su |un )?foglio bianco|scrivi su foglio bianco)"
    r"(?: nel fascicolo ID ([a-z0-9_-]+)| (?:in|per) questo fascicolo)?[.!?]?",
    re.I,
)

_PREPARA = re.compile(
    r'(?:prepara|apri) un foglio bianco(?: nel fascicolo ID ([a-z0-9_-]+))?'
    r' con testo (?:"([^"]{1,1600})"|“([^”]{1,1600})”)[.!?]?',
    re.I,
)


def editor_libero_http_payload(question: str, fascicolo_attivo: str = "") -> dict | None:
    testo = question.strip()
    prepara = _PREPARA.fullmatch(testo)
    match = _APRI.fullmatch(testo)
    if not (match or prepara):
        return None

    from flask import g
    from web.helpers import get_fascicoli

    from .fascicolo_accesso import fascicoli_per_riferimento

    def risposta(messaggio: str) -> dict:
        return direct_answer_payload(question, messaggio, query_type="editor_libero")

    utente = g.get("utente_corrente")
    if not utente:
        return risposta("Accedi allo studio per aprire il foglio bianco.")
    href = "/template-atti/editor"
    messaggio = "Apri un foglio bianco nell’editor di IUSENTRA."
    fascicolo_id = (prepara or match)[1]
    if fascicolo_id or (match and "questo fascicolo" in testo.casefold()):
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        candidati = fascicoli_per_riferimento(get_fascicoli(), "", fascicolo_id or fascicolo_attivo)
        if len(candidati) != 1:
            return risposta("Il fascicolo richiesto non è disponibile con il profilo attivo.")
        fascicolo = candidati[0]
        href += "?" + urlencode({"id_fascicolo": fascicolo.id})
        messaggio = f"Apri un foglio bianco per «{fascicolo.titolo}»."
    if prepara:
        testo_editor = prepara[2] or prepara[3]
        if not testo_editor.strip():
            return risposta("Indica il testo da inserire nel foglio bianco.")
        href += "#" + urlencode({"testo_lex": testo_editor})
        messaggio += " Il testo sarà disponibile nell’editor come bozza da salvare."
    payload = risposta(messaggio)
    payload["lex_unified_chat"] = {"engine": "Editor IUSENTRA", "renderer_blocks": [{
        "type": "actions", "title": "Editor di atti e documenti", "items": [
            {"label": "Apri il foglio bianco", "href": href},
        ],
    }]}
    return payload


_RIAPRI_BOZZA = re.compile(
    r"apri (?:la )?bozza ID ([a-z0-9_-]+) del fascicolo ID ([a-z0-9_-]+) nell['’]editor[.!?]?",
    re.I,
)


def bozza_apribile_nell_editor(documento) -> bool:
    from pct.bozze_passi.modello import e_bozza_del_software

    return not documento.eliminato_il and (
        e_bozza_del_software(documento) or (
            documento.fonte_documento in {"TEMPLATE_ATTI_COMPILATORE", "REDAZIONE_STUDIO"}
            and "bozza-editor" in (documento.tags or [])
        )
    )


def riapri_bozza_editor_http_payload(question: str) -> dict | None:
    match = _RIAPRI_BOZZA.fullmatch(question.strip())
    if not match:
        return None

    from flask import g, url_for
    from web.helpers import get_fascicoli

    from .fascicolo_accesso import fascicoli_per_riferimento

    def risposta(messaggio: str) -> dict:
        return direct_answer_payload(question, messaggio, query_type="riapri_bozza_editor")

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di aprire la bozza in modifica.")
    documento_id, fascicolo_id = match.groups()
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), f"ID {fascicolo_id}")
    if len(fascicoli) != 1:
        return risposta("Il fascicolo richiesto non è disponibile con il profilo attivo.")
    fascicolo = fascicoli[0]
    bozza = next((doc for doc in fascicolo.documenti if str(doc.id).casefold() == documento_id.casefold()
                  and bozza_apribile_nell_editor(doc)), None)
    if bozza is None:
        return risposta("La bozza richiesta non è disponibile nel fascicolo indicato.")
    payload = risposta(f"Apri «{bozza.nome}» nell’editor del fascicolo «{fascicolo.titolo}».")
    payload["lex_unified_chat"] = {"engine": "Editor IUSENTRA", "renderer_blocks": [{
        "type": "actions", "title": "Bozza del fascicolo", "items": [{
            "label": "Apri la bozza nell’editor",
            "href": url_for("editor_documento", id_fasc=fascicolo.id, id_doc=bozza.id),
        }],
    }]}
    return payload
