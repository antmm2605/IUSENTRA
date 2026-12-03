"""Conferma da Lex delle decisioni sulle prenotazioni del Sito Studio."""
from __future__ import annotations

import json
import re
import secrets
import time

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_AMBITO = "prenotazioni_sito_studio"
_RICHIESTA = re.compile(
    r"(approva|rifiuta) (?:la )?prenotazione (?:del|dal) sito(?: dello studio| studio)? id ([1-9][0-9]{0,17})[.!?]?",
    re.I,
)
_CONFERMA = re.compile(r"conferma decisione prenotazione sito ([a-f0-9]{24})[.!?]?", re.I)


def gestione_prenotazioni_sito_http_payload(question: str) -> dict | None:
    proposta = _RICHIESTA.fullmatch(question.strip())
    conferma = _CONFERMA.fullmatch(question.strip())
    if not (proposta or conferma):
        return None

    from flask import current_app, g
    from werkzeug.exceptions import Forbidden
    from web.services.studio_site_runtime import (
        booking_request_revision, find_site_for_current_tenant,
        review_booking_request_for_current_site, studio_site_repository,
    )

    def risposta(testo, schede=(), azioni=()):
        payload = direct_answer_payload(question, testo, query_type=_AMBITO)
        if schede or azioni:
            blocchi = list(schede)
            if azioni:
                blocchi.append({"type": "actions", "items": list(azioni)})
            payload["lex_unified_chat"] = {"engine": "Sito Studio IUSENTRA", "renderer_blocks": blocchi}
        return payload

    try:
        sito = find_site_for_current_tenant()
        if sito is None:
            return risposta("Lo studio attivo non ha ancora un sito configurato.")
        site_id = int(sito["id"])
        contesto = [str(g.utente_corrente.id), site_id]

        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            try:
                dati = json.loads(percorso.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return risposta("La conferma non è più disponibile. Consulta lo stato della prenotazione.")
            if dati["contesto"] != contesto or time.time() - dati["creato"] > TTL:
                return risposta("La conferma non è valida per la sessione attiva.")
            try:
                esito = review_booking_request_for_current_site(
                    dati["id"], approved=dati["approva"], expected_revision=dati["revisione"],
                )
            except ValueError as exc:
                return risposta(str(exc))
            percorso.unlink(missing_ok=True)
            azioni = [{"label": "Apri richieste dal sito", "href": "/sito-studio/contatti"}]
            if esito.get("status") == "approved" and esito.get("agenda_event_id"):
                event_id = esito["agenda_event_id"]
                if g.utente_corrente.ha_permesso("agenda.leggi") and re.fullmatch(r"[a-zA-Z0-9_-]+", event_id):
                    azioni.append({"label": "Apri appuntamento", "href": f"/agenda/{event_id}"})
                return risposta("Prenotazione approvata. L’appuntamento è presente in agenda.", azioni=azioni)
            if esito.get("status") == "rejected":
                return risposta("Prenotazione rifiutata.", azioni=azioni)
            return risposta("Il gestionale non ha confermato il nuovo stato della prenotazione.", azioni=azioni)

        approva = proposta[1].casefold() == "approva"
        booking_id = int(proposta[2])
        repo = studio_site_repository()
        voce = repo.get_booking_request(site_id, booking_id)
        if not voce or voce.get("status") != "pending":
            return risposta("Nel sito dello studio attivo non risulta una prenotazione in attesa con questo ID.")
        sede = repo.get_office(site_id, int(voce.get("office_id") or 0))
        if approva and not sede:
            return risposta("La sede collegata alla richiesta non è più disponibile.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "contesto": contesto, "creato": time.time(), "id": booking_id,
            "approva": approva, "revisione": booking_request_revision(voce),
        })
        azione = "approvazione" if approva else "rifiuto"
        scheda = _scheda(f"Prenotazione ID {booking_id}", [
            ("Richiedente", voce.get("customer_name")), ("Oggetto", voce.get("subject")),
            ("Data richiesta", voce.get("requested_date")), ("Orario richiesto", voce.get("requested_time")),
            ("Sede", (sede or {}).get("name")),
        ])
        return risposta(
            "Conferma l’approvazione per registrare l’appuntamento in agenda."
            if approva else "Conferma il rifiuto della richiesta di appuntamento.",
            [scheda],
            [{"label": f"Conferma {azione}", "prompt": f"Conferma decisione prenotazione sito {nonce}"}],
        )
    except Forbidden:
        return risposta("Il profilo attivo non consente di gestire le prenotazioni del Sito Studio.")
    except Exception:
        current_app.logger.exception("Gestione Lex della prenotazione Sito Studio non riuscita")
        return risposta("Operazione interrotta. Consulta lo stato della prenotazione prima di riprovare.")
