"""Lettura e proposta di configurazione della numerazione annuale."""
from __future__ import annotations

import json
import re
import secrets
import time
from datetime import date
from urllib.parse import urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload

_AMBITO = "numerazione_fatture"
_CONFERMA = re.compile(r"conferma numerazione fatture ([a-f0-9]{24})", re.I)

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
    conferma = _CONFERMA.fullmatch(domanda)
    proposta = _IMPOSTA.fullmatch(domanda)
    richiesta = proposta or _LEGGI.fullmatch(domanda)
    if not (richiesta or conferma):
        return None

    from flask import current_app, g, session
    from web.helpers import get_fatturazione

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type=_AMBITO)
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Parcelle e Fatture IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fatturazione.leggi"):
        return risposta("Il profilo attivo non consente di consultare la numerazione delle fatture.")
    if (proposta or conferma) and not utente.ha_permesso("fatturazione.scrivi"):
        return risposta("Il profilo attivo non consente di configurare la numerazione delle fatture.")
    contesto = [str(utente.id), session.get("tenant_slug")]
    if conferma:
        from web.services.react_fatturazione_bridge import update_react_fatturazione_numbering

        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        try:
            dati = json.loads(percorso.read_text(encoding="utf-8"))
            if dati["contesto"] != contesto or time.time() - dati["creato"] > TTL:
                return risposta("La conferma non è più valida. Riapri la numerazione.")
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più disponibile. Riapri la numerazione.")
        esito, _ = update_react_fatturazione_numbering(
            get_fatturazione=get_fatturazione, current_user=utente, payload=dati["parametri"],
        )
        if not esito["ok"]:
            return risposta(esito["message"])
        anno = dati["parametri"]["anno"]
        return risposta(esito["message"], [{"type": "actions", "items": [
            {"label": "Verifica la numerazione salvata", "prompt": f"Mostra la numerazione delle fatture del {anno}"},
        ]}])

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
    azioni = []
    if proposta:
        ultimo = int(proposta[2])
        successivo = max(ultimo, numerazione["ultimoNumeroEsistente"]) + 1
        campi.extend([
            {"label": "Ultimo numero proposto", "value": str(ultimo)},
            {"label": "Prossimo numero fiscale con la proposta", "value": f"{anno}/{successivo:03d}"},
        ])
        query = urlencode({"anno": anno, "ultimo": ultimo, "revisione": numerazione["revision"]})
        href = f"/fatturazione?anno={anno}#numerazione-lex?{query}"
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "contesto": contesto, "creato": time.time(),
            "parametri": {"anno": anno, "ultimoNumeroUsato": ultimo, "expected_revision": numerazione["revision"]},
        })
        azioni.append({"label": "Conferma numerazione fatture", "kind": "mutation", "requires_confirmation": True,
                       "prompt": f"Conferma numerazione fatture {nonce}"})
        testo = "Verifica l’anno e il prossimo numero fiscale prima di salvare."
    return risposta(testo, [
        {"type": "client_card", "title": f"Numerazione {anno}", "fields": campi},
        {"type": "actions", "title": "Parcelle e Fatture", "items": [
            {"label": "Apri il pannello numerazione", "href": href}, *azioni,
        ]},
    ])
