"""Approvazione o rifiuto confermato dei documenti del Portale Clienti."""
from __future__ import annotations

import json
import re
import secrets
import time

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .portale_cliente_link import url_portale_cliente

_AMBITO = "revisione_documento_portale"
_REVISIONE = re.compile(
    r'(approva|respingi|rifiuta) (?:il )?documento\s+(?:id\s+)?([a-z0-9_-]+)\s+'
    r'(?:nel|del) Portale Clienti del fascicolo\s+([^;\n]+)'
    r'(?:\s*;\s*nota\s+(.+))?',
    re.I | re.S,
)
_CONFERMA = re.compile(r"conferma revisione documento portale ([a-f0-9]{24})", re.I)


def revisione_documento_portale_http_payload(question: str) -> dict | None:
    testo = question.strip()
    comando = _REVISIONE.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo.rstrip(".!?"))
    if not (comando or conferma):
        return None

    from flask import current_app, g, session, url_for
    from pct.client_portal import CLIENT_PORTAL_DOCUMENT_FINAL_STATUS
    from pct.condivisione import RuoloCondivisione
    from web.helpers import get_fascicoli
    from web.services.client_portal_signing_bridge import _signing_enabled, studio_review_document
    from web.services.react_client_portal_bridge import _current_tenant_id, repository_for_current_request, studio_document_download

    def risposta(messaggio: str, blocco: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if blocco:
            payload["lex_unified_chat"] = {"engine": "Portale Clienti IUSENTRA", "renderer_blocks": [blocco]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("clienti.leggi", "clienti.scrivi", "fascicoli.leggi")):
        return risposta("Il profilo attivo non consente di revisionare documenti del portale.")
    if not _signing_enabled():
        return risposta("La revisione dei documenti del portale non è attiva per questo studio.")

    studio = session.get("tenant_slug")
    gestore = get_fascicoli()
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
        documento_id, decisione, nota = (proposta[chiave] for chiave in ("documento", "decisione", "nota"))
    else:
        candidati = fascicoli_per_riferimento(gestore, comando[3].strip())
        documento_id = comando[2]
        decisione = "approvato" if comando[1].casefold() == "approva" else "respinto"
        nota = (comando[4] or "").strip().strip('«»“”"')
        if len(nota) > 1000:
            return risposta("La nota può contenere fino a 1000 caratteri.")
    if len(candidati) != 1:
        return risposta("Indica un solo fascicolo visibile. Se il RG è condiviso, specifica l’ufficio giudiziario.")
    fascicolo = candidati[0]
    runtime = current_app.extensions.get("core_runtime") or {}
    scrivibile = runtime.get("cliente_accessibile")
    if not fascicolo.id_cliente or not callable(scrivibile) or not scrivibile(fascicolo.id_cliente, RuoloCondivisione.SCRITTURA):
        return risposta("La cartella del cliente collegato non è accessibile in scrittura.")

    repo = repository_for_current_request()
    tenant_id = _current_tenant_id()
    pratica = repo.pratica_del_fascicolo(tenant_id, fascicolo.id)
    documento = repo.get_document(tenant_id, documento_id)
    if (not pratica or not documento or pratica["client_id"] != fascicolo.id_cliente
            or documento["matter_id"] != pratica["id"] or documento["client_id"] != fascicolo.id_cliente):
        return risposta("Il documento non risulta nella pratica del portale associata al fascicolo.")
    if documento["status"] == CLIENT_PORTAL_DOCUMENT_FINAL_STATUS:
        return risposta("Il documento firmato è definitivo e non può essere modificato.")

    atteso = (documento["status"], documento["reviewed_at"], documento["sha256"], documento["review_note"])
    identita = [fascicolo.id_cliente, fascicolo.titolo, fascicolo.rg_completo, fascicolo.tribunale,
                pratica["id"], documento["filename"], *atteso]
    if conferma:
        if identita != proposta["identita"]:
            return risposta("Il documento o la pratica sono cambiati. Riapri la proposta.")
        controllo = studio_document_download(documento_id, sha_atteso=atteso[2])
        if isinstance(controllo, dict):
            return risposta(controllo.get("message", "Il file non è disponibile per la revisione."))
        esito = studio_review_document(documento_id, {"decision": decisione, "note": nota}, atteso=atteso)
        if not esito.get("ok"):
            return risposta(str(esito.get("message") or "Revisione non registrata."))
        return risposta(f"Documento «{documento['filename']}» {decisione} nel Portale Clienti.")

    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(),
        "fascicolo": fascicolo.id, "documento": documento_id, "identita": identita,
        "decisione": decisione, "nota": nota,
    })
    parametri = {"sha256": atteso[2]} if atteso[2] else {}
    file_url = url_for("api_v1_client_portal.studio_document_file", document_id=documento_id, **parametri)
    return risposta("Verifica il documento e l’esito prima di registrare la revisione.", {
        "type": "client_card", "title": documento["filename"], "subtitle": fascicolo.titolo,
        "url": url_portale_cliente(fascicolo.id_cliente, pratica["id"]),
        "fields": [{"label": label, "value": valore} for label, valore in (
            ("ID documento", documento_id), ("Esito attuale", documento["status"]),
            ("Esito proposto", decisione.capitalize()), ("Ufficio giudiziario", fascicolo.tribunale),
            ("Nota", nota),
        ) if valore],
        "actions": [
            {"label": "Scarica il documento", "href": file_url},
            {"label": "Conferma revisione documento portale", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma revisione documento portale {nonce}"},
        ],
    })
