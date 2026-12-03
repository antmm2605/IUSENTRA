"""Consultazione e creazione confermata di richieste documentali nel Portale Clienti."""
from __future__ import annotations

import json
import re
import secrets
import time
from datetime import date

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .portale_cliente_link import url_portale_cliente

_AMBITO = "richiesta_documento_portale"
_LEGGI = re.compile(
    r"(?:elenca(?:mi)?|mostra(?:mi)?|leggi(?:mi)?) (?:le )?richieste di documenti (?:del|nel) portale del fascicolo\s+(.+)",
    re.I,
)
_CREA = re.compile(
    r'(?:richiedi|chiedi) (?:il documento )?[«“"](.+?)[»”"] (?:nel|dal) portale del fascicolo\s+([^;\n]+)'
    r'(?:\s*;\s*(facoltativo|obbligatorio))?(?:\s*;\s*scadenza\s+(\d{4}-\d{2}-\d{2}))?'
    r'(?:\s*;\s*formati\s+([^;\n]+))?(?:\s*;\s*descrizione\s+(.+))?',
    re.I | re.S,
)
_CONFERMA = re.compile(r"conferma richiesta documento portale ([a-f0-9]{24})", re.I)


def richieste_documenti_portale_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".!?")
    lettura = _LEGGI.fullmatch(testo)
    creazione = _CREA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (lettura or creazione or conferma):
        return None

    from flask import current_app, g, session
    from pct.client_portal import ClientPortalError
    from pct.condivisione import RuoloCondivisione
    from web.helpers import get_clienti, get_fascicoli
    from web.services.react_client_portal_bridge import (
        _current_tenant_id, _shape_document_requests, repository_for_current_request, studio_add_document_request,
    )

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Portale Clienti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("clienti.leggi", "fascicoli.leggi")):
        return risposta("Il profilo attivo non consente di consultare le richieste del portale.")
    if not lettura and not utente.ha_permesso("clienti.scrivi"):
        return risposta("Il profilo attivo non consente di creare richieste nel portale.")

    gestore = get_fascicoli()
    studio = session.get("tenant_slug")
    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        scaduta = "La conferma non è più valida. Riapri la proposta."
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio
                    or time.time() - proposta["creato"] > TTL):
                return risposta(scaduta)
            percorso.unlink()
        except FileNotFoundError:
            return risposta(scaduta)
        candidati = fascicoli_per_riferimento(gestore, "", proposta["fascicolo"])
    else:
        candidati = fascicoli_per_riferimento(gestore, lettura[1] if lettura else creazione[2].strip())
    if len(candidati) != 1:
        return risposta("Indica un solo fascicolo visibile. Se il RG è condiviso, specifica l’ufficio giudiziario.")
    fascicolo = candidati[0]
    cliente = get_clienti().get(fascicolo.id_cliente)
    runtime = current_app.extensions.get("core_runtime") or {}
    accessibile = runtime.get("cliente_accessibile")
    permesso = RuoloCondivisione.LETTURA if lettura else RuoloCondivisione.SCRITTURA
    if not cliente or not callable(accessibile) or not accessibile(cliente.id, permesso):
        return risposta("La cartella del cliente collegato non è accessibile con il profilo attivo.")

    repo = repository_for_current_request()
    tenant_id = _current_tenant_id()
    pratica = repo.pratica_del_fascicolo(tenant_id, fascicolo.id)
    if not pratica or pratica["client_id"] != cliente.id:
        return risposta("Per questo fascicolo non risulta una pratica nel Portale Clienti.")
    url = url_portale_cliente(cliente.id, pratica["id"])
    if lettura:
        stato = repo.matter_snapshot(tenant_id, pratica["id"])
        richieste = _shape_document_requests(stato["documentRequests"], stato["documents"])
        blocchi = []
        for voce in richieste:
            formati = json.loads(voce.get("accepted_types_json") or "[]")
            valori = (
                ("ID richiesta", voce["id"]), ("Descrizione", voce.get("description")),
                ("Scadenza", voce.get("due_at")), ("Formati", ", ".join(formati)),
                ("Obbligatorio", "Sì" if voce.get("required") else "No"),
                ("Documento ricevuto", voce.get("document_filename")),
            )
            blocchi.append({
                "type": "client_card", "title": voce["title"], "subtitle": str(voce["status"]).capitalize(), "url": url,
                "fields": [{"label": label, "value": valore} for label, valore in valori if valore],
            })
        testo_risposta = f"Richieste di documenti nel portale per «{fascicolo.titolo}»." if blocchi else "La pratica non contiene richieste di documenti."
        return risposta(testo_risposta, blocchi)

    identita = [cliente.id, cliente.nome_completo, fascicolo.id, fascicolo.titolo,
                fascicolo.rg_completo, fascicolo.tribunale, pratica["id"]]
    if conferma:
        if identita != proposta["identita"]:
            return risposta("I dati del cliente o della pratica sono cambiati. Riapri la proposta.")
        try:
            esito = studio_add_document_request(proposta["dati"])
        except ClientPortalError as exc:
            return risposta(str(exc))
        if not esito.get("ok"):
            return risposta(str(esito.get("message") or "Richiesta non salvata."))
        return risposta("Richiesta documento aggiunta nel Portale Clienti.", [{
            "type": "client_card", "title": proposta["dati"]["title"], "subtitle": fascicolo.titolo, "url": url,
            "fields": [{"label": "ID richiesta", "value": esito.get("item", {}).get("id", "")}],
        }])

    titolo, _, obbligatorio, scadenza, formati, descrizione = creazione.groups()
    if not titolo.strip():
        return risposta("Indica il titolo del documento da richiedere.")
    if scadenza:
        try:
            date.fromisoformat(scadenza)
        except ValueError:
            return risposta("Indica una scadenza valida nel formato AAAA-MM-GG.")
    formati_richiesti = list(dict.fromkeys(valore.strip() for valore in (formati or "").split(",") if valore.strip()))
    dati = {
        "matterId": pratica["id"], "title": titolo.strip(), "required": (obbligatorio or "").casefold() != "facoltativo",
        "dueAt": scadenza or "", "acceptedTypes": formati_richiesti, "description": (descrizione or "").strip(),
    }
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(),
        "fascicolo": fascicolo.id, "identita": identita, "dati": dati,
    })
    valori = (
        ("Cliente", cliente.nome_completo), ("Registro generale", fascicolo.rg_completo),
        ("Ufficio giudiziario", fascicolo.tribunale), ("Descrizione", dati["description"]),
        ("Obbligatorio", "Sì" if dati["required"] else "No"), ("Scadenza", dati["dueAt"]),
        ("Formati", ", ".join(formati_richiesti)),
    )
    return risposta("Verifica la pratica e il documento prima di aggiungere la richiesta al portale.", [{
        "type": "client_card", "title": dati["title"], "subtitle": fascicolo.titolo, "url": url,
        "fields": [{"label": label, "value": valore} for label, valore in valori if valore],
        "actions": [{"label": "Conferma richiesta documento portale", "kind": "mutation", "requires_confirmation": True,
                     "prompt": f"Conferma richiesta documento portale {nonce}"}],
    }])
