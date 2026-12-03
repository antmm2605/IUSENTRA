"""Disconnette l'account calendario selezionato dopo conferma esplicita."""
from __future__ import annotations

import json
import re
import secrets
import time

from flask import current_app, g, session, url_for

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RIFERIMENTO = r'(?P<nome>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»|id [a-z0-9_-]+)'
_RICHIESTA = re.compile(r"""(?:scollega|disconnetti) (?:l[’'])?account calendario """ + _RIFERIMENTO, re.I)
_RIMOZIONE = re.compile(r"(?:rimuovi|elimina) (?:il )?profilo calendario " + _RIFERIMENTO, re.I)
_CONFERMA = re.compile(r"conferma disconnessione calendario ([a-f0-9]{24})", re.I)
_AMBITO = "scollega_calendario"


def scollega_calendario_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    rimozione = _RIMOZIONE.fullmatch(testo)
    richiesta = rimozione or _RICHIESTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Calendari IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("admin.configura"):
        return risposta("Il profilo attivo non consente di scollegare calendari dello studio.")

    from pct.template_atti_lex_service import normalize_text
    from web.helpers import get_calendar_sync
    from web.services.react_impostazioni_calendar import (
        accounts_disconnessione_calendario, delete_calendar_profile, disconnect_calendar_account,
        stati_calendari_configurati,
    )

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            if proposta.get("profilo"):
                esito = delete_calendar_profile(
                    profile_id=proposta["id"], get_calendar_sync=get_calendar_sync,
                    revisione_attesa=proposta["revisione"],
                )
            else:
                esito = disconnect_calendar_account(proposta["id"], revisione_attesa=proposta["revisione"])
            return risposta(esito["message"])

        riferimento = richiesta["nome"]
        per_id = riferimento.lower().startswith("id ")
        valore = riferimento[3:].lower() if per_id else normalize_text(riferimento[1:-1])
        if rimozione:
            voci = [dict(profilo, display_name=profilo["nome"], provider_label="WebCal / ICS")
                    for profilo in stati_calendari_configurati(get_calendar_sync) if profilo["tipo"] == "ics"]
        else:
            voci = accounts_disconnessione_calendario()
        candidati = [voce for voce in voci
                     if valore == (voce["id"].lower() if per_id else normalize_text(voce["display_name"]))]
        oggetto = "profilo calendario" if rimozione else "account calendario"
        if len(candidati) > 1:
            scheda = _scheda("Risultati con lo stesso nome", [
                (voce["provider_label"], voce["id"]) for voce in candidati
            ])
            return risposta(f"Indica l’ID del {oggetto}.", scheda)
        if not candidati:
            return risposta(f"Nessun {oggetto} corrisponde al nome o ID indicato.")
        voce = candidati[0]
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
            "id": voce["id"], "revisione": voce["revisione"], "profilo": bool(rimozione),
        })
        campi = [("ID", voce["id"]), ("Fornitore", voce["provider_label"])]
        if not rimozione:
            campi.append(("Calendari da disattivare", " · ".join(cal["name"] for cal in voce["calendars"])))
        scheda = _scheda(voce["display_name"], campi)
        conferma_label = "Conferma rimozione profilo calendario" if rimozione else "Conferma disconnessione calendario"
        scheda["actions"] = [
            {"label": conferma_label, "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma disconnessione calendario {nonce}"},
            {"label": "Apri impostazioni calendario", "href": url_for("impostazioni_calendario")},
        ]
        if rimozione:
            return risposta("La rimozione elimina il profilo WebCal / ICS e interrompe i futuri aggiornamenti da questa sorgente.", scheda)
        return risposta("La disconnessione disattiva la sincronizzazione dei calendari di questo account.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Disconnessione calendario da Lex non riuscita")
        return risposta("Il gestionale non ha completato la disconnessione.")
