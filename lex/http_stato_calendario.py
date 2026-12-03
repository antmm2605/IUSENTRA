"""Pausa e riattivazione confermate di una configurazione del calendario."""
from __future__ import annotations

import json
import re
import secrets
import time

from flask import current_app, g, session, url_for

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r'(?P<azione>metti in pausa|sospendi|disattiva|riattiva|attiva) (?:il )?(?:calendario|profilo calendario)'
    r' (?P<nome>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»|id [a-z0-9_-]+)', re.I,
)
_CONFERMA = re.compile(r"conferma stato calendario ([a-f0-9]{24})", re.I)
_AMBITO = "stato_calendario"


def stato_calendario_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _RICHIESTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    from pct.template_atti_lex_service import normalize_text
    from web.helpers import get_calendar_sync
    from web.services.react_impostazioni_calendar import (
        stati_calendari_configurati, toggle_calendar_profile, toggle_linked_calendar,
    )

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Calendari IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("admin.configura"):
        return risposta("Il profilo attivo non consente di modificare le impostazioni del calendario.")

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            vincoli = {"revisione_attesa": proposta["revisione"], "attivo": proposta["attivo"]}
            if proposta["tipo"] == "ics":
                esito = toggle_calendar_profile(profile_id=proposta["id"], get_calendar_sync=get_calendar_sync, **vincoli)
            else:
                esito = toggle_linked_calendar(proposta["id"], **vincoli)
            if not esito.get("ok"):
                return risposta(esito["message"])
            stato = "Attivo" if proposta["attivo"] else "In pausa"
            scheda = _scheda(proposta["nome"], [("Stato", stato)])
            scheda["actions"] = [{"label": "Apri impostazioni calendario", "href": url_for("impostazioni_calendario")}]
            return risposta(f"Calendario «{proposta['nome']}» aggiornato. Stato: {stato}.", scheda)

        riferimento = richiesta["nome"]
        per_id = riferimento.lower().startswith("id ")
        valore = riferimento[3:].strip().casefold() if per_id else normalize_text(riferimento[1:-1])
        candidati = [voce for voce in stati_calendari_configurati(get_calendar_sync)
                     if valore == (voce["id"].casefold() if per_id else normalize_text(voce["nome"]))]
        if len(candidati) > 1:
            return risposta("Più calendari hanno questo nome. Consulta l’elenco e indica l’ID del calendario.")
        if not candidati:
            return risposta("Il calendario richiesto non è presente nelle impostazioni dello studio.")
        voce = candidati[0]
        attivo = richiesta["azione"].casefold() in {"riattiva", "attiva"}
        stato = "Attivo" if attivo else "In pausa"
        if voce["enabled"] == attivo:
            return risposta(f"Il calendario «{voce['nome']}» è già nello stato richiesto: {stato}.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {"creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
                       "id": voce["id"], "tipo": voce["tipo"], "nome": voce["nome"],
                       "attivo": attivo, "revisione": voce["revisione"]})
        scheda = _scheda(voce["nome"], [
            ("ID calendario", voce["id"]), ("Stato attuale", "Attivo" if voce["enabled"] else "In pausa"),
            ("Nuovo stato", stato),
        ])
        scheda["actions"] = [{"label": "Conferma stato calendario", "kind": "mutation", "requires_confirmation": True,
                             "prompt": f"Conferma stato calendario {nonce}"}]
        return risposta("Verifica il calendario e conferma il nuovo stato.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Stato calendario da Lex non aggiornato")
        return risposta("Il gestionale non ha aggiornato lo stato del calendario.")
