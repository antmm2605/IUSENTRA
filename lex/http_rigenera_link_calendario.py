"""Rigenera i link di sottoscrizione dopo conferma esplicita."""
from __future__ import annotations

import json
import re
import secrets
import time

from flask import current_app, g, session, url_for

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(r"(?:rigenera|rinnova|revoca) (?:i )?link (?:del )?calendario(?: dello studio)?", re.I)
_CONFERMA = re.compile(r"conferma rigenerazione link calendario ([a-f0-9]{24})", re.I)
_AMBITO = "rigenera_link_calendario"


def rigenera_link_calendario_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    conferma = _CONFERMA.fullmatch(testo)
    if not conferma and not _RICHIESTA.fullmatch(testo):
        return None

    def risposta(messaggio: str, azione: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if azione:
            scheda = _scheda("Link calendario dello studio", [])
            scheda["actions"] = [azione]
            payload["lex_unified_chat"] = {"engine": "Calendari IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("admin.configura"):
        return risposta("Il profilo attivo non consente di rigenerare i link calendario dello studio.")

    from web.services.react_impostazioni_calendar import regenerate_calendar_token, revisione_link_calendario

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            esito = regenerate_calendar_token(revisione_attesa=proposta["revisione"])
            link_impostazioni = {
                "label": "Apri impostazioni calendario", "href": url_for("impostazioni_calendario"),
            }
            return risposta(esito["message"], link_impostazioni if esito["ok"] else None)

        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
            "revisione": revisione_link_calendario(),
        })
        return risposta(
            "La rigenerazione revoca i link già condivisi per Agenda, Scadenze e Calendario completo.",
            {"label": "Conferma rigenerazione link calendario", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma rigenerazione link calendario {nonce}"},
        )
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Rigenerazione link calendario da Lex non riuscita")
        return risposta("Il gestionale non ha completato la rigenerazione dei link.")
