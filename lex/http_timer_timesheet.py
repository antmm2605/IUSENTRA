"""Comandi Lex per il timer operativo di IUSENTRA."""
from __future__ import annotations

import json
import re
import secrets
import time

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_AMBITO = "scarto_timer_timesheet"
_BASE = r"(?:il\s+)?timer(?:\s+(?:di\s+lavoro|timesheet))?"
_TESTO = r'["«“]([^"»”\n]+)["»”]'
_COLLEGAMENTO = r"(?:\s+(?:nel fascicolo (.+?)|per il cliente id ([a-z0-9_-]+)))?"
_AVVIA = re.compile(rf"avvia {_BASE}(?:\s+per {_TESTO})?{_COLLEGAMENTO}[.!?]?", re.I)
_MODIFICA = re.compile(rf"modifica {_BASE}(?:\s+descrizione {_TESTO})?(?:\s+tipo ([a-z]+))?{_COLLEGAMENTO}[.!?]?", re.I)
_AZIONE = re.compile(rf"(mostra|leggi|pausa|sospendi|riprendi|ferma|scarta) {_BASE}[.!?]?", re.I)
_CONFERMA = re.compile(r"conferma scarto timer ([a-f0-9]{24})", re.I)


def timer_timesheet_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip()
    avvio = _AVVIA.fullmatch(testo)
    modifica = _MODIFICA.fullmatch(testo)
    azione = _AZIONE.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not any((avvio, modifica, azione, conferma)):
        return None

    from flask import current_app, g, session, url_for
    from web.helpers import get_clienti, get_fascicoli, get_time_tracking
    from web.services import topbar_timer
    from web.services.clienti_visibilita import loader_clienti_visibili
    from web.services.topbar_operational import TopbarApiError

    def risposta(messaggio, blocchi=None):
        payload = direct_answer_payload(question, messaggio, query_type="timer_timesheet")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Timer IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("agenda.leggi"):
        return risposta("Il profilo attivo non consente di consultare il timer.")
    verbo = azione[1].casefold() if azione else ""
    if verbo not in {"mostra", "leggi"} and not utente.ha_permesso("agenda.scrivi"):
        return risposta("Il profilo attivo non consente di modificare il timer.")
    gestore = get_time_tracking()
    timer = gestore.active_for_user(str(utente.id))
    if not timer and verbo == "ferma":
        sospesi = gestore.da_registrare_per_utente(str(utente.id))
        if len(sospesi) > 1:
            return risposta("Più timer attendono la registrazione. Verifica le voci in Ore lavorate.")
        timer = sospesi[0] if sospesi else None
    if not avvio and not timer:
        return risposta("Non hai un timer attivo o in pausa.")
    if avvio and timer:
        return risposta("Hai già un timer in corso. Fermalo prima di avviarne un altro.")

    if timer and timer.case_id:
        if not utente.ha_permesso("fascicoli.leggi") or not fascicoli_per_riferimento(get_fascicoli(), "", timer.case_id):
            return risposta("Il fascicolo associato al timer non è più visibile.")
    if timer and timer.client_id and not loader_clienti_visibili(get_clienti)().get(timer.client_id):
        return risposta("Il cliente associato al timer non è più visibile.")

    dati = {}
    if avvio or modifica:
        descrizione, tipo, riferimento, cliente_id = modifica.groups() if modifica else (avvio[1], "", avvio[2], avvio[3])
        if descrizione is not None:
            dati["description"] = descrizione.strip()
        if tipo:
            tipo = tipo.casefold()
            if tipo not in topbar_timer.ACTIVITY_LABELS:
                return risposta("Indica un tipo tra call, drafting, research, hearing, meeting, email, filing e other.")
            dati["activityType"] = tipo
        if riferimento or (avvio and fascicolo_id and not cliente_id):
            if not utente.ha_permesso("fascicoli.leggi"):
                return risposta("Il profilo attivo non consente di consultare il fascicolo.")
            candidati = fascicoli_per_riferimento(get_fascicoli(), (riferimento or "").strip(' “„”«»"'), fascicolo_id)
            if len(candidati) != 1:
                return risposta("Indica un solo fascicolo visibile, usando l’ID o il R.G. con l’ufficio giudiziario.")
            dati["caseId"] = candidati[0].id
        if cliente_id:
            clienti = loader_clienti_visibili(get_clienti)()
            cliente = clienti.get(cliente_id) or clienti.get(cliente_id.upper())
            if not cliente:
                return risposta("Il cliente indicato non è visibile.")
            dati["clientId"] = cliente.id
        if modifica and not dati:
            return risposta("Indica una descrizione, un tipo o un collegamento da modificare.")

    studio = session.get("tenant_slug")
    revisione = [timer.id, timer.status, timer.updated_at, timer.description, timer.case_id, timer.client_id,
                 timer.activity_type, timer.started_at, timer.paused_at] if timer else []
    if verbo == "scarta":
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "utente": str(utente.id), "studio": studio, "creato": time.time(), "timer": revisione,
        })
        return risposta("Conferma se vuoi fermare il timer senza registrare i minuti.", [
            {"type": "actions", "title": "Timer", "items": [{
                "label": "Conferma lo scarto del timer", "kind": "mutation", "requires_confirmation": True,
                "prompt": f"Conferma scarto timer {nonce}",
            }]},
        ])

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio
                    or time.time() - proposta["creato"] > TTL or proposta["timer"] != revisione):
                return risposta("Il timer è cambiato o la conferma è scaduta. Riapri la proposta.")
            percorso.unlink()
            esito = topbar_timer.stop_timer_payload(utente, timer.id, {"discard": True})
        elif avvio:
            esito = topbar_timer.start_timer_payload(utente, dati)
        elif modifica:
            esito = topbar_timer.update_timer_payload(utente, timer.id, dati)
        elif verbo in {"pausa", "sospendi"}:
            esito = topbar_timer.pause_timer_payload(utente, timer.id)
        elif verbo == "riprendi":
            esito = topbar_timer.resume_timer_payload(utente, timer.id)
        elif verbo == "ferma":
            esito = topbar_timer.stop_timer_payload(utente, timer.id)
        else:
            esito = topbar_timer.active_timer_payload(utente)
    except FileNotFoundError:
        return risposta("La conferma non è più valida.")
    except TopbarApiError as errore:
        return risposta(str(errore))
    except Exception:
        current_app.logger.exception("Comando timer tramite Lex non riuscito")
        return risposta("L’operazione non è stata confermata. Controlla il timer e Ore lavorate prima di riprovare.")

    dati_timer = esito.get("timer") or {}
    stato = {"running": "In corso", "paused": "In pausa", "stopped": "Fermato"}.get(dati_timer.get("status"), "")
    secondi = dati_timer.get("elapsedSeconds", 0)
    campi = [{"label": label, "value": valore} for label, valore in (
        ("Stato", stato), ("Tempo rilevato", f"{secondi // 60} min {secondi % 60} s"),
        ("Fascicolo", dati_timer.get("caseLabel")), ("Cliente", dati_timer.get("clientLabel")),
    ) if valore]
    blocchi = [{"type": "client_card", "title": dati_timer.get("description") or "Timer", "fields": campi}]
    if voce := esito.get("timeEntry"):
        blocchi.append({"type": "actions", "title": "Ore lavorate", "items": [{
            "label": "Apri la voce registrata",
            "href": url_for("timesheet_lista", id_voce=voce["id"], _anchor="voce-timesheet"),
        }]})
    return risposta(esito.get("message") or f"Timer {stato.lower()}.", blocchi)
