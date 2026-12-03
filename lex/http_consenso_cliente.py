"""Registrazione confermata del consenso comunicato dall’operatore."""
from __future__ import annotations

import json
import re
import secrets
import time
from datetime import date, datetime

from flask import current_app, g, url_for

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda
from .http_modifica_cliente import revisione_cliente

_RICHIESTA = re.compile(
    r"registra (?:il )?consenso (concesso|revocato) del cliente id ([a-z0-9_-]+)"
    r" del (\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}) via (cartaceo|email|digitale|orale)", re.I,
)
_INFORMATIVA = re.compile(
    r"(?:mostra|apri|scarica) (?:l[’'])?informativa privacy (?:del|per il) cliente (.+)", re.I,
)

_PORTABILITA = re.compile(
    r'(?:esporta|scarica) (?:i )?dati (?:personali )?del cliente (.+?) in json', re.I,
)

_CONFERMA = re.compile(r"conferma aggiornamento consenso cliente ([a-f0-9]{24})", re.I)
_AMBITO = "consenso_cliente"


def consenso_cliente_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _RICHIESTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    informativa = _INFORMATIVA.fullmatch(testo)
    portabilita = _PORTABILITA.fullmatch(testo)
    if not (richiesta or conferma or informativa or portabilita):
        return None

    def risposta(messaggio: str, blocco: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if blocco:
            payload["lex_unified_chat"] = {"engine": "Clienti e Anagrafiche", "renderer_blocks": [blocco]}
        return payload

    utente = g.get("utente_corrente")
    if informativa or portabilita:
        if not utente or not utente.ha_permesso("clienti.leggi"):
            return risposta("Il profilo attivo non consente di consultare i documenti privacy del cliente.")

        from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
        from web.helpers import get_clienti
        from web.services.clienti_visibilita import loader_clienti_visibili

        visibili = loader_clienti_visibili(get_clienti)().tutti(stato=None)
        clienti = clienti_per_riferimento(visibili, normalize_text((informativa or portabilita)[1]))
        if len(clienti) != 1:
            return risposta("Indica una sola scheda cliente visibile, usando l’ID o il codice fiscale.")
        cliente = clienti[0]
        if portabilita:
            scheda = _scheda(cliente.nome_completo, [("Documento", "Esportazione dei dati personali"), ("Formato", "JSON")])
            scheda["actions"] = [{
                "label": "Scarica i dati JSON",
                "href": url_for("gdpr_portabilita", id_cliente=cliente.id),
            }]
            return risposta("IUSENTRA prepara il file JSON quando apri il collegamento.", scheda)
        scheda = _scheda(cliente.nome_completo, [("Documento", "Informativa privacy IUSENTRA"), ("Formato", "PDF")])
        scheda["actions"] = [{
            "label": "Scarica l’informativa PDF",
            "href": url_for("informativa_privacy_pdf", id_cliente=cliente.id),
        }]
        return risposta("L’informativa viene generata da IUSENTRA quando apri il collegamento.", scheda)

    if not utente or not all(utente.ha_permesso(p) for p in ("clienti.leggi", "clienti.scrivi")):
        return risposta("Il profilo attivo non consente di registrare il consenso del cliente.")

    from pct.condivisione import RuoloCondivisione
    from web.helpers import get_clienti
    from web.services.registro_letture_runtime import tenant_corrente

    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].lower())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != tenant_corrente()
                    or time.time() - proposta["creato"] > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri la proposta.")
        ident, dati = proposta["id"], proposta["dati"]
    else:
        stato, ident, testo_data, canale = richiesta.groups()
        try:
            registrata = datetime.strptime(testo_data, "%d/%m/%Y").date() if "/" in testo_data else date.fromisoformat(testo_data)
        except ValueError:
            return risposta("Indica una data valida per il consenso.")
        dati = {
            "consenso_trattamento": "1" if stato.casefold() == "concesso" else "0",
            "data_consenso": registrata.isoformat(), "modalita_consenso": canale.casefold(),
        }
    accesso = (current_app.extensions.get("core_runtime") or {}).get("cliente_accessibile")
    cliente = get_clienti().get(ident)
    if not cliente or not callable(accesso) or not accesso(cliente.id, RuoloCondivisione.SCRITTURA):
        return risposta("La scheda cliente non è accessibile in scrittura.")
    revisione = revisione_cliente(cliente)
    if conferma:
        if proposta["revisione"] != revisione:
            return risposta("La scheda cliente è cambiata. Riapri la proposta.")
        vista = current_app.view_functions["aggiorna_consenso"]
        esito = current_app.make_response(vista(cliente.id, dati_consenso=dati)).get_json(silent=True) or {}
        return risposta(esito.get("message") or "Consenso non aggiornato.")

    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "creato": time.time(), "utente": str(utente.id), "studio": tenant_corrente(),
        "id": cliente.id, "dati": dati, "revisione": revisione,
    })
    scheda = _scheda(cliente.nome_completo, [
        ("Decisione del cliente", "Consenso concesso" if dati["consenso_trattamento"] == "1" else "Consenso revocato"),
        ("Data", dati["data_consenso"]), ("Modalità", dati["modalita_consenso"]),
    ])
    scheda["actions"] = [{
        "label": "Conferma la registrazione", "kind": "mutation", "requires_confirmation": True,
        "prompt": f"Conferma aggiornamento consenso cliente {nonce}",
    }]
    return risposta("Verifica la decisione comunicata dal cliente prima di registrarla.", scheda)
