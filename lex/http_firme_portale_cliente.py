"""Richieste di firma del Portale Clienti legate a un documento verificato."""
from __future__ import annotations

import hashlib
import io
import json
import re
import secrets
import time
from datetime import date

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .portale_cliente_link import url_portale_cliente

_AMBITO = "firma_portale_cliente"
_LISTA = re.compile(
    r"(?:elenca(?:mi)?|mostra(?:mi)?|leggi(?:mi)?) (?:le )?richieste (?:di )?firma (?:del|nel) "
    r"Portale Clienti del fascicolo\s+(.+?)(?: pagina ([1-9]\d{0,3}))?",
    re.I,
)
_CREA = re.compile(
    r'richiedi (?:la )?firma (?:del|per il) (documento|PDF archiviato) ID ([a-z0-9_-]+) '
    r'(?:nel|sul) Portale Clienti del fascicolo\s+([^;\n]+)'
    r'(?:\s*;\s*titolo\s+([^;\n]+))?(?:\s*;\s*scadenza\s+(\d{4}-\d{2}-\d{2}))?'
    r'(?:\s*;\s*descrizione\s+(.+))?',
    re.I | re.S,
)
_CONFERMA = re.compile(r"conferma richiesta firma portale cliente ([a-f0-9]{24})", re.I)
_PER_PAGINA = 12


def firme_portale_cliente_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".!?")
    elenco = _LISTA.fullmatch(testo)
    creazione = _CREA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (elenco or creazione or conferma):
        return None

    from flask import current_app, g, session
    from pct.condivisione import RuoloCondivisione
    from pct.document_crypto import decrypt_doc
    from web.helpers import get_clienti, get_fascicoli
    from web.services.feature_flags import is_feature_enabled
    from web.services.react_client_portal_bridge import (
        _current_tenant_id, _iso_to_rome_label, repository_for_current_request, studio_add_signature_request,
        studio_document_download, studio_upload_signature_document,
    )
    from werkzeug.datastructures import FileStorage

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Portale Clienti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("clienti.leggi", "fascicoli.leggi")):
        return risposta("Il profilo attivo non consente di consultare le richieste di firma del portale.")
    if not elenco:
        if not utente.ha_permesso("clienti.scrivi"):
            return risposta("Il profilo attivo non consente di predisporre richieste di firma.")
        if not is_feature_enabled("routes.appV2.clientPortal.signatures", current_app.config):
            return risposta("Le richieste di firma del portale non sono attive per questo studio.")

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
        candidati = fascicoli_per_riferimento(gestore, elenco[1] if elenco else creazione[3].strip())
    if len(candidati) != 1:
        return risposta("Indica un solo fascicolo visibile. Se il RG è condiviso, specifica l’ufficio giudiziario.")
    fascicolo = candidati[0]
    cliente = get_clienti().get(fascicolo.id_cliente)
    accessibile = (current_app.extensions.get("core_runtime") or {}).get("cliente_accessibile")
    permesso = RuoloCondivisione.LETTURA if elenco else RuoloCondivisione.SCRITTURA
    if not cliente or not callable(accessibile) or not accessibile(cliente.id, permesso):
        return risposta("La cartella del cliente collegato non è accessibile.")

    repo = repository_for_current_request()
    tenant_id = _current_tenant_id()
    pratica = repo.pratica_del_fascicolo(tenant_id, fascicolo.id)
    if not pratica or pratica["client_id"] != cliente.id:
        return risposta("Per questo fascicolo non risulta una pratica nel Portale Clienti.")
    url = url_portale_cliente(cliente.id, pratica["id"])
    if elenco:
        richieste = repo.firme_della_pratica(tenant_id, pratica["id"])
        if not richieste:
            return risposta("La pratica non contiene richieste di firma nel portale.")
        pagina = int(elenco[2] or 1)
        pagine = (len(richieste) + _PER_PAGINA - 1) // _PER_PAGINA
        if pagina > pagine:
            return risposta(f"La pagina richiesta non è disponibile. Le pagine sono {pagine}.")
        inizio = (pagina - 1) * _PER_PAGINA
        blocchi = [{
            "type": "client_card", "title": riga["title"], "subtitle": riga["status"].replace("_", " ").capitalize(), "url": url,
            "fields": [{"label": label, "value": valore} for label, valore in (
                ("ID richiesta", riga["id"]), ("Documento", riga["filename"]), ("ID documento", riga["document_id"]),
                ("Descrizione", riga["description"]), ("Scadenza", riga["due_at"]),
                ("Creata il", _iso_to_rome_label(riga["created_at"])), ("Completata il", _iso_to_rome_label(riga["completed_at"])),
            ) if valore],
        } for riga in richieste[inizio:inizio + _PER_PAGINA]]
        pulsanti = [{"label": label, "prompt": f"Elenca le richieste di firma del Portale Clienti del fascicolo ID {fascicolo.id} pagina {numero}"}
                    for label, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1))
                    if 1 <= numero <= pagine]
        if pulsanti:
            blocchi.append({"type": "actions", "title": "Richieste di firma nel portale", "items": pulsanti})
        return risposta(f"Richieste di firma per «{fascicolo.titolo}». Pagina {pagina} di {pagine}.", blocchi)

    archiviato = proposta["archiviato"] if conferma else creazione[1].casefold() == "pdf archiviato"
    doc_id = proposta["documento"] if conferma else creazione[2]
    pdf = b""
    if archiviato:
        documento = next((voce for voce in fascicolo.documenti if voce.id == doc_id and not voce.eliminato_il), None)
        if not documento:
            return risposta("Il documento non risulta nell’archivio corrente del fascicolo.")
        try:
            percorso_doc = gestore.percorso_documento_lettura(fascicolo.id, doc_id).resolve(strict=True)
            if not percorso_doc.is_relative_to(gestore.documents_dir.resolve()):
                return risposta("Il file del fascicolo non è accessibile.")
            limite = int(repo.get_settings(tenant_id)["maxUploadMb"]) * 1024 * 1024
            if percorso_doc.stat().st_size > limite + 64:
                return risposta("Il file supera il limite del Portale Clienti.")
            pdf = decrypt_doc(percorso_doc.read_bytes())
        except Exception:
            return risposta("Il file del fascicolo non è leggibile.")
        if not pdf.startswith(b"%PDF-") or len(pdf) > limite:
            return risposta("Per la richiesta di firma serve un PDF entro il limite del portale.")
        nome, sha = documento.nome, hashlib.sha256(pdf).hexdigest()
    else:
        riga = repo.get_document(tenant_id, doc_id)
        if not riga or riga["matter_id"] != pratica["id"] or riga["client_id"] != cliente.id:
            return risposta("Il documento non appartiene alla pratica del portale associata al fascicolo.")
        if riga["content_type"] != "application/pdf":
            return risposta("Per la richiesta di firma serve un PDF.")
        nome, sha = riga["filename"], riga["sha256"]
        accesso = studio_document_download(doc_id, sha_atteso=sha)
        if isinstance(accesso, dict):
            return risposta("Il PDF del portale non è disponibile con l’impronta registrata.")
        try:
            with accesso[0].open("rb") as file:
                if file.read(5) != b"%PDF-":
                    return risposta("Il contenuto del documento non è un PDF.")
        except OSError:
            return risposta("Il PDF del portale non è disponibile.")

    identita = [cliente.id, cliente.nome_completo, fascicolo.id, fascicolo.titolo,
                fascicolo.rg_completo, fascicolo.tribunale, pratica["id"], doc_id, nome, sha]
    if conferma:
        if identita != proposta["identita"]:
            return risposta("I dati della pratica o del documento sono cambiati. Riapri la proposta.")
        dati = proposta["dati"]
        if archiviato:
            file = FileStorage(stream=io.BytesIO(pdf), filename=nome, content_type="application/pdf")
            esito = studio_upload_signature_document(file, dati)
        else:
            esito = studio_add_signature_request({**dati, "documentId": doc_id})
        if not esito.get("ok"):
            return risposta(str(esito.get("message") or "Richiesta di firma non salvata."))
        return risposta("Richiesta di firma registrata nel Portale Clienti.", [{
            "type": "client_card", "title": dati["title"], "subtitle": fascicolo.titolo, "url": url,
            "fields": [{"label": "ID richiesta", "value": (esito.get("item") or {}).get("id", "")}],
        }])

    scadenza = creazione[5] or ""
    if scadenza:
        try:
            date.fromisoformat(scadenza)
        except ValueError:
            return risposta("Indica una scadenza valida nel formato AAAA-MM-GG.")
    dati = {
        "matterId": pratica["id"], "title": (creazione[4] or nome).strip(),
        "dueAt": scadenza, "description": (creazione[6] or "").strip(),
    }
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(),
        "fascicolo": fascicolo.id, "identita": identita, "documento": doc_id, "archiviato": archiviato, "dati": dati,
    })
    return risposta("Verifica il destinatario, il fascicolo e il PDF prima di inviare la richiesta di firma.", [{
        "type": "client_card", "title": dati["title"], "subtitle": fascicolo.titolo, "url": url,
        "fields": [{"label": label, "value": valore} for label, valore in (
            ("Cliente", cliente.nome_completo), ("Ufficio giudiziario", fascicolo.tribunale),
            ("PDF", nome), ("ID documento", doc_id), ("Scadenza", scadenza), ("Descrizione", dati["description"]),
        ) if valore],
        "actions": [{"label": "Conferma richiesta firma Portale Clienti", "kind": "mutation", "requires_confirmation": True,
                     "prompt": f"Conferma richiesta firma portale cliente {nonce}"}],
    }])
