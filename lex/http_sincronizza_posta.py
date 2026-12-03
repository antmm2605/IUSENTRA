"""Conferma da Lex della sincronizzazione IMAP della casella dello studio."""
from __future__ import annotations

import json
import re
import secrets
import time

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_AMBITO = "sincronizzazione_posta"
_RICHIESTA = re.compile(
    r"(?:sincronizza|aggiorna) (?:(?:la |l[’'])?casella |la |l[’'])?(PEC|e-?mail ordinaria|posta ordinaria)[.!?]?",
    re.I,
)
_AUTO_ESITI = re.compile(
    r"(?:aggiorna|rielabora|collega) (?:gli )?esiti(?: dei depositi)?(?: telematici)? (?:dalle PEC|dalla PEC)(?: gi[àa] ricevut[ae])?[.!?]?"
    r"|(?:avvia|esegui) (?:gli )?auto[- ]esiti (?:PEC|della PEC)[.!?]?", re.I,
)
_CONFERMA = re.compile(r"conferma sincronizzazione posta ([a-f0-9]{24})[.!?]?", re.I)
_CASELLE = {
    "pec": ("PEC", "email_client.sincronizza", "/email/"),
    "ordinaria": ("Email ordinaria", "email_ordinaria.sincronizza", "/email-ordinaria/"),
    "esiti": ("Auto-esiti PEC", "email_client.auto_esiti", "/email/"),
}


def sincronizza_posta_http_payload(question: str) -> dict | None:
    proposta = _RICHIESTA.fullmatch(question.strip())
    auto_esiti = _AUTO_ESITI.fullmatch(question.strip())
    conferma = _CONFERMA.fullmatch(question.strip())
    if not (proposta or auto_esiti or conferma):
        return None

    from flask import current_app, g, session
    from pct.sync import FileLock

    def risposta(testo, schede=(), azioni=()):
        payload = direct_answer_payload(question, testo, query_type=_AMBITO)
        blocchi = list(schede)
        if azioni:
            blocchi.append({"type": "actions", "items": list(azioni)})
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Comunicazioni IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("messaggi.leggi"):
        return risposta("Il profilo attivo non consente di sincronizzare la posta dello studio.")
    contesto = [str(utente.id), session.get("tenant_slug")]
    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            try:
                dati = json.loads(percorso.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return risposta("La conferma non è più disponibile.")
            if dati["contesto"] != contesto or time.time() - dati["creato"] > TTL:
                return risposta("La conferma non è valida per la sessione attiva.")
            canale = dati["canale"]
            nome, endpoint, href = _CASELLE[canale]
            with FileLock(str(percorso.with_name(canale))):
                if not percorso.exists():
                    return risposta("La conferma non è più disponibile.")
                percorso.unlink()
                esito = current_app.make_response(current_app.view_functions[endpoint]())
            dati_esito = esito.get_json(silent=True) or {}
            if canale == "esiti" and esito.status_code == 200 and dati_esito.get("ok"):
                return risposta(dati_esito.get("messaggio") or "Elaborazione delle PEC ricevute completata.", [
                    _scheda(nome, [
                        ("Esiti deposito aggiornati", str(dati_esito.get("esiti_aggiornati", 0))),
                        ("PEC PST da abbinare", str(dati_esito.get("non_abbinati", 0))),
                        ("PEC PST da verificare", str(dati_esito.get("pst_in_attesa", 0))),
                        ("Comunicazioni di cancelleria collegate", str(dati_esito.get("comunicazioni_aggiornate", 0))),
                    ]),
                ], [{"label": "Apri PEC", "href": href}])
            errore = esito.status_code != 200 or not dati_esito.get("ok") or dati_esito.get("warning")
            if errore:
                return risposta(dati_esito.get("errore") or f"Sincronizzazione {nome} non completata.", azioni=[
                    {"label": f"Apri {nome}", "href": href},
                ])
            campi = [("Nuovi messaggi", str(dati_esito["nuove"])), ("Totale in casella", str(dati_esito["totale"]))]
            if canale == "pec":
                campi.extend([
                    ("Comunicazioni PST trovate", str(dati_esito["pst_trovate"])),
                    ("Esiti aggiornati", str(dati_esito["esiti_aggiornati"])),
                ])
            return risposta(dati_esito["messaggio"], [_scheda(nome, campi)], [
                {"label": f"Apri {nome}", "href": href},
            ])

        canale = "esiti" if auto_esiti else "pec" if proposta[1].casefold() == "pec" else "ordinaria"
        nome, _, _ = _CASELLE[canale]
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {"contesto": contesto, "creato": time.time(), "canale": canale})
        messaggi = {
            "pec": "Conferma la sincronizzazione della PEC. IUSENTRA aggiornerà anche gli esiti telematici disponibili.",
            "ordinaria": "Conferma la sincronizzazione della posta ordinaria tramite IMAP.",
            "esiti": "Conferma l’elaborazione delle PEC già ricevute per aggiornare gli esiti deposito e i collegamenti ai fascicoli.",
        }
        etichetta = "Conferma aggiornamento esiti" if auto_esiti else "Conferma sincronizzazione posta"
        return risposta(messaggi[canale], [_scheda(nome, [("Casella", nome)])], [
            {"label": etichetta, "prompt": f"Conferma sincronizzazione posta {nonce}"},
        ])
    except Exception:
        current_app.logger.exception("Sincronizzazione Lex della posta non riuscita")
        return risposta("Sincronizzazione interrotta. Verifica lo stato nella casella.")
