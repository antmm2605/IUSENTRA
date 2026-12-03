"""Apre la finestra nativa di acquisizione nel fascicolo indicato."""
from __future__ import annotations

import re
from urllib.parse import quote

from flask import g

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r'(?:scansiona (?:un |il )?documento|acquisisci (?:un |il )?documento'
    r'(?: (?:da|con) (?:(?:il|lo|la|un|uno|una) )?(?:scanner(?: Windows)?|webcam|fotocamera))?'
    r'|apri (?:lo scanner|la fotocamera|la webcam|l[’\']acquisizione da dispositivo))'
    r'(?: (?:nel|per il|del) fascicolo(?: (?P<fascicolo>.+?))?)?', re.I,
)


def acquisizione_dispositivo_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    richiesta = _RICHIESTA.fullmatch(question.strip().rstrip(".?!"))
    if not richiesta:
        return None

    from web.helpers import get_fascicoli

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="acquisizione_dispositivo")
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Documenti e atti", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di acquisire documenti nel fascicolo.")
    riferimento = (richiesta["fascicolo"] or "").strip(' “„”«»"')
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
    if len(fascicoli) != 1:
        return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
    fascicolo = fascicoli[0]
    scheda = _scheda("Acquisizione da dispositivo", [("Fascicolo", fascicolo.titolo)])
    scheda["actions"] = [{
        "label": "Apri acquisizione da dispositivo",
        "href": f"/fascicoli/{quote(str(fascicolo.id), safe='')}?acquisizione=1#documenti",
    }]
    return risposta("Apri il pannello nel fascicolo selezionato, scegli il dispositivo e verifica il PDF prima di salvarlo.", scheda)
