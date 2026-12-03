"""Accesso al DOCX del verbale della preparazione d'udienza."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from urllib.parse import quote
from uuid import uuid4

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_AMBITO = "verbale_udienza"
_RICHIESTA = re.compile(
    r"(crea|mostra|apri) (?:il )?(?:documento del )?verbale (?:della )?preparazione (?:dell['’])?udienza "
    r"ID ([a-z0-9_-]+)(?: del fascicolo (.+?))?[.!?]?", re.I,
)
_CONFERMA = re.compile(r"conferma documento verbale udienza ([a-f0-9]{24})", re.I)


def verbale_udienza_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip()
    conferma = _CONFERMA.fullmatch(testo.rstrip(".!?"))
    domanda = _RICHIESTA.fullmatch(testo)
    if not (conferma or domanda):
        return None

    from flask import current_app, g, session
    from web.helpers import get_fascicoli, get_wizard_pro
    from web.services.preparazione_udienza_verbale import contenuto_verbale, linked_document, source
    from .http_completa_scadenza import _identita_fascicolo

    def risposta(messaggio: str, blocchi=()) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="verbale_preparazione_udienza")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Preparazione udienza IUSENTRA", "renderer_blocks": blocchi}
        return payload

    scrive = bool(conferma or domanda[1].casefold() == "crea")
    permessi = ("agenda.leggi", "fascicoli.leggi") + (("agenda.scrivi", "fascicoli.scrivi") if scrive else ())
    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in permessi):
        return risposta("Il profilo attivo non consente questa operazione sul verbale della preparazione.")
    studio = session.get("tenant_slug")
    manager, fascicoli = get_wizard_pro(), get_fascicoli()
    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio
                    or time.time() - proposta["creato"] > TTL):
                raise FileNotFoundError
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri la proposta.")
        sid = proposta["sid"]
        riferimento, contesto = f"ID {proposta['fascicolo']}", ""
    else:
        sid = domanda[2]
        riferimento, contesto = (domanda[3] or "").strip(' «»“”"'), fascicolo_id
    scheda = manager.carica(sid)
    if not scheda:
        return risposta("Non ho trovato una preparazione visibile con questo riferimento.")
    if not (riferimento or contesto):
        riferimento = f"ID {scheda.id_fascicolo}"
    candidati = fascicoli_per_riferimento(fascicoli, riferimento, contesto)
    if len(candidati) != 1 or candidati[0].id != scheda.id_fascicolo:
        return risposta("La preparazione non è visibile con questo fascicolo e ufficio giudiziario.")
    pratica = candidati[0]
    if getattr(scheda, "reference_issue", ""):
        return risposta(scheda.reference_issue)

    def documento(id_documento: str, messaggio: str) -> dict:
        base = f"/fascicoli/{quote(str(pratica.id), safe='')}/documenti/{quote(str(id_documento), safe='')}"
        return risposta(messaggio, [{"type": "actions", "title": "Preparazione udienza", "items": [
            {"label": "Apri il verbale nell’editor", "href": base + "/editor"},
            {"label": "Scarica il DOCX", "href": base + "/scarica"},
        ]}])

    if scrive:
        try:
            scheda = source(sid, pratica.id)
        except ValueError as exc:
            return risposta(str(exc))
    collegato = linked_document(sid, pratica.id, pratica.documenti)
    if collegato.get("message"):
        return risposta(collegato["message"])
    if collegato.get("documentId"):
        return documento(collegato["documentId"], "Verbale già disponibile nel fascicolo.")
    if not scrive:
        return risposta("La preparazione non ha ancora un documento del verbale collegato.")

    try:
        titolo, html = contenuto_verbale(scheda, pratica)
    except ValueError as exc:
        return risposta(str(exc))
    impronta = hashlib.sha256(json.dumps(
        [_identita_fascicolo(pratica), titolo, html], ensure_ascii=False,
    ).encode()).hexdigest()
    if conferma:
        if impronta != proposta["impronta"]:
            return risposta("La bozza del verbale o il fascicolo è cambiato. Riapri la proposta.")
        crea = current_app.extensions["crea_documento_editor"]
        response, codice = crea(pratica.id, {
            "titolo": titolo, "html": html, "command_id": proposta["comando"], "preparazione_id": sid,
        })
        dati = response.get_json() or {}
        if codice != 201 or not dati.get("document_id"):
            return risposta(dati.get("errore") or "Creazione del verbale non confermata.")
        return documento(dati["document_id"], "Bozza del verbale creata nel fascicolo.")

    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(),
        "sid": sid, "fascicolo": pratica.id, "impronta": impronta, "comando": str(uuid4()),
    })
    campi = [("Fascicolo", pratica.titolo), ("R.G.", pratica.rg_completo),
             ("Ufficio giudiziario", pratica.tribunale), ("Bozza salvata", scheda.verbale_preparazione)]
    return risposta("Verifica il testo salvato prima di creare il verbale nel fascicolo.", [
        {"type": "client_card", "title": titolo, "fields": [
            {"label": label, "value": valore} for label, valore in campi if valore]},
        {"type": "actions", "title": "Preparazione udienza", "items": [{
            "label": "Conferma documento verbale udienza", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma documento verbale udienza {nonce}",
        }]},
    ])
