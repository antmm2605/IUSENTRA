"""Lettura e proposta di configurazione della numerazione annuale."""
from __future__ import annotations

import re
from datetime import date
from urllib.parse import urlencode

from .formatting.ui_payloads import direct_answer_payload

_LEGGI = re.compile(
    r"(?:mostra(?:mi)?|consulta|qual [eè])\s+(?:la |il )?"
    r"(?:numerazione (?:delle fatture|fatture|di fatturazione)|prossimo numero (?:delle fatture|fattura|di fattura))"
    r"(?:\s+(?:del |per il |dell['’]anno )?(\d{4}))?",
    re.I,
)
_IMPOSTA = re.compile(
    r"(?:imposta|configura|prepara)\s+(?:la\s+)?numerazione (?:delle fatture|fatture|di fatturazione)"
    r"\s+(?:del |per il |dell['’]anno )?(\d{4})\s+(?:con\s+)?ultimo (?:numero\s+)?(?:usato\s+)?(\d{1,9})",
    re.I,
)


def numerazione_fatture_http_payload(question: str) -> dict | None:
    domanda = question.strip().rstrip(".!?").rstrip()
    proposta = _IMPOSTA.fullmatch(domanda)
    richiesta = proposta or _LEGGI.fullmatch(domanda)
    if not richiesta:
        return None

    from flask import current_app, g
    from web.helpers import get_fatturazione

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="numerazione_fatture")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Parcelle e Fatture IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fatturazione.leggi"):
        return risposta("Il profilo attivo non consente di consultare la numerazione delle fatture.")
    if proposta and not utente.ha_permesso("fatturazione.scrivi"):
        return risposta("Il profilo attivo non consente di configurare la numerazione delle fatture.")
    anno = int(richiesta[1]) if richiesta[1] else date.today().year
    if not 2000 <= anno <= 2100:
        return risposta("Indica un anno dal 2000 al 2100.")
    try:
        numerazione = get_fatturazione().carica_numerazione(anno)
    except Exception:
        current_app.logger.exception("Lettura della numerazione da Lex non riuscita")
        return risposta("La numerazione delle fatture non è disponibile.")

    campi = [
        {"label": "Ultimo numero configurato", "value": str(numerazione["ultimoNumeroConfigurato"])},
        {"label": "Ultimo numero esistente", "value": str(numerazione["ultimoNumeroEsistente"])},
        {"label": "Prossimo numero fiscale", "value": numerazione["prossimoNumero"]},
        {"label": "Prossimo numero proforma", "value": numerazione["prossimoNumeroProforma"]},
    ]
    href = f"/fatturazione?anno={anno}#fatturazione-numerazione"
    testo = f"Numerazione fatture del {anno}."
    if proposta:
        ultimo = int(proposta[2])
        successivo = max(ultimo, numerazione["ultimoNumeroEsistente"]) + 1
        campi.extend([
            {"label": "Ultimo numero proposto", "value": str(ultimo)},
            {"label": "Prossimo numero fiscale con la proposta", "value": f"{anno}/{successivo:03d}"},
        ])
        query = urlencode({"anno": anno, "ultimo": ultimo, "revisione": numerazione["revision"]})
        href = f"/fatturazione?anno={anno}#numerazione-lex?{query}"
        testo = "Verifica la numerazione proposta e premi Salva numerazione nel pannello."
    return risposta(testo, [
        {"type": "client_card", "title": f"Numerazione {anno}", "fields": campi},
        {"type": "actions", "title": "Parcelle e Fatture", "items": [
            {"label": "Apri il pannello numerazione", "href": href},
        ]},
    ])
