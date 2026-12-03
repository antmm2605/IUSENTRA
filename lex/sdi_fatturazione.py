"""Lettura delle evidenze SdI già associate a un documento di fatturazione."""
from __future__ import annotations

import re
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from pct.formatting import format_datetime_it
from web.services.react_fatturazione_archive_actions import _sdi_status_payload, _workflow_data

_PER_PAGINA = 8
_ESITI = {
    "CONSEGNATA": "Consegnata", "SCARTATA": "Scartata", "MANCATA_CONSEGNA": "Mancata consegna",
    "DECORRENZA_TERMINI": "Decorrenza termini", "ACCETTATA": "Accettata dal committente",
    "RIFIUTATA": "Rifiutata dal committente",
}


def _fonte_ricevuta(source: dict, sha256: str) -> str:
    identificativo = str(source.get("message_id") or "")
    if not identificativo or not re.fullmatch(r"[a-f0-9]{64}", sha256):
        return ""
    percorso = "/api/v1/ui/email/source/" + quote(identificativo, safe="")
    try:
        href = urlsplit(str(source.get("href") or ""))
        if href.scheme or href.netloc or href.path != percorso or href.fragment:
            return ""
        nomi = parse_qs(href.query).get("name", [])
    except ValueError:
        return ""
    if len(nomi) != 1 or not nomi[0]:
        return ""
    return percorso + "?" + urlencode({"name": nomi[0], "sha256": sha256})


def riscontro_sdi(parcella, pagina: int, *, fonti_pec: bool) -> tuple[str, list[dict]]:
    numero = parcella.numero_visibile or parcella.numero or parcella.id
    status = _sdi_status_payload(parcella)
    workflow = _workflow_data(parcella)
    campi = [
        {"label": titolo, "value": status[chiave]} for titolo, chiave in (
            ("Stato registrato", "sdiStateLabel"), ("Identificativo SdI", "sdiIdentifier"),
            ("Canale", "sdiChannel"), ("Data invio", "sdiSentLabel"), ("Data esito", "sdiOutcomeLabel"),
            ("Annotazione", "sdiNote"),
        ) if status[chiave]
    ]
    manuale = workflow.get("sdi_manual_outcome")
    if isinstance(manuale, dict) and manuale.get("status") == status["sdiState"]:
        campi.append({"label": "Origine dello stato", "value": "Registrazione manuale"})
    if status["sdiReceipt"] and not status["sdiReceipt"].startswith("/"):
        campi.append({"label": "Ricevuta o protocollo registrato", "value": status["sdiReceipt"]})
    blocchi = [{"type": "client_card", "title": f"SdI · {numero}", "fields": campi}]
    links = [{
        "label": "Apri la scheda SdI", "href": "/fatturazione?" + urlencode({"id_documento": parcella.id, "tab": "xml"}),
    }]
    eventi = []
    for chiave in ("sdi_receipts", "sdi_receipts_pending"):
        ricevute = workflow.get(chiave)
        if isinstance(ricevute, list):
            eventi.extend(r for r in ricevute if isinstance(r, dict))
    pagine = max(1, (len(eventi) + _PER_PAGINA - 1) // _PER_PAGINA)
    comando = f"Mostra le ricevute SdI della fattura ID {parcella.id}"
    if pagina > pagine:
        links.append({"label": "Ultima pagina disponibile", "prompt": f"{comando} pagina {pagine}"})
        blocchi.append({"type": "actions", "title": "Fonti SdI", "items": links})
        return f"Le ricevute disponibili occupano {pagine} pagine.", blocchi
    offset = (pagina - 1) * _PER_PAGINA
    for indice, ricevuta in enumerate(eventi[offset:offset + _PER_PAGINA], start=offset + 1):
        presente = ricevuta.get("source")
        fonte = presente if isinstance(presente, dict) else {}
        verificata = ricevuta.get("provenance_verified") is True
        valori = (
            ("Provenienza PEC", "Verificata" if verificata else "Da verificare"),
            ("Identificativo SdI", ricevuta.get("sdi_id")),
            ("File trasmesso", ricevuta.get("filename")),
            ("Ricezione", format_datetime_it(fonte.get("received_at"))),
            ("Tipo ricevuta", ricevuta.get("kind")),
        )
        campi = [{"label": titolo, "value": str(valore)} for titolo, valore in valori if valore]
        dettagli = ricevuta.get("errors")
        if isinstance(dettagli, list):
            campi.extend({"label": "Dettaglio ricevuta", "value": messaggio[:500]}
                         for messaggio in dettagli if isinstance(messaggio, str) and messaggio)
        stato = str(ricevuta.get("status") or "")
        titolo = _ESITI.get(stato, "Ricevuta SdI")
        blocchi.append({"type": "client_card", "title": titolo, "fields": campi})
        if fonti_pec and (href := _fonte_ricevuta(fonte, str(ricevuta.get("sha256") or ""))):
            links.append({"label": f"Apri l’allegato PEC della ricevuta {indice}", "href": href})
    if pagina > 1:
        links.append({"label": "Pagina precedente", "prompt": f"{comando} pagina {pagina - 1}"})
    if pagina < pagine:
        links.append({"label": "Pagina successiva", "prompt": f"{comando} pagina {pagina + 1}"})
    blocchi.append({"type": "actions", "title": "Fonti SdI", "items": links})
    messaggio = f"Stato SdI registrato per il documento {numero}."
    if workflow.get("sdi_reconciliation_required") is True:
        messaggio += " Sono presenti ricevute discordanti da riconciliare."
    if eventi:
        messaggio += f" Ricevute associate {len(eventi)}. Pagina {pagina} di {pagine}."
    else:
        messaggio += " Non risultano allegati di ricevuta associati al documento."
    return messaggio, blocchi


def ricevute_sdi_da_abbinare_http_payload(question: str) -> dict | None:
    import json
    import secrets
    import time

    from flask import current_app, g
    from pct.fatturazione_delivery_repository import FatturazioneDeliveryRepository
    from pct.template_atti_lex_service import normalize_text
    from web.helpers import get_fatturazione
    from web.services.react_fatturazione_sdi_acquisition import _tenant_context

    from .formatting.ui_payloads import direct_answer_payload

    match = re.fullmatch(
        r"(?:elenca|mostra|consulta) (?:le |la )?ricevut[ae] sdi (?:da abbinare|senza fattura)"
        r"(?: id ([a-f0-9]{64})| pagina ([1-9][0-9]{0,3}))?",
        normalize_text(question),
    )
    conferma = re.fullmatch(r"conferma riesame ricevuta sdi ([a-f0-9]{24})", normalize_text(question))
    if not (match or conferma):
        return None

    from .conferme_operazioni import TTL, crea_conferma, percorso_conferma

    def risposta(testo, blocchi=None):
        payload = direct_answer_payload(question, testo, query_type="ricevute_sdi_da_abbinare")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Fatturazione IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fatturazione.leggi", "messaggi.leggi")):
        return risposta("Servono i permessi di lettura di fatturazione e comunicazioni.")
    ambito = "riesame_ricevuta_sdi"
    puo_riesaminare = utente.ha_permesso("fatturazione.scrivi")
    if conferma and not puo_riesaminare:
        return risposta("Serve il permesso di scrittura di fatturazione per riesaminare una ricevuta.")
    ricezione_id = match[1] if match else None
    pagina = int(match[2] or 1) if match else 1
    tenant = g.get("tenant")
    try:
        slug = str(getattr(tenant, "slug", "") or ("default" if g.get("multi_tenant_enabled") is False else ""))
        identifier, _ = _tenant_context(slug)
        fatturazione = get_fatturazione()
        repo = FatturazioneDeliveryRepository(fatturazione._studio_db, identifier)
        if conferma:
            percorso = percorso_conferma(ambito, conferma[1])
            try:
                proposta = json.loads(percorso.read_text(encoding="utf-8"))
                if (proposta["utente"] != str(utente.id) or proposta["studio"] != identifier
                        or time.time() - proposta["creato"] > TTL):
                    return risposta("La conferma non è più valida.")
                percorso.unlink()
            except FileNotFoundError:
                return risposta("La conferma non è più valida.")
            righe = repo.ricevute_da_abbinare(limit=1, offset=0, ricezione_id=proposta["ricevuta"])
            if not righe:
                return risposta("La ricevuta non è più in attesa di abbinamento.")
            ricevuta = json.loads(righe[0]["receipt_json"])
            _, fattura_id = _azioni_fatture_candidate(fatturazione, ricevuta, utente)
            if fattura_id != proposta["fattura"]:
                return risposta("L’abbinamento non è più univoco o la fattura non è accessibile.")
            from web.services.react_fatturazione_sdi_acquisition import reprocess_unmatched_sdi_receipt

            esito = reprocess_unmatched_sdi_receipt(
                receipt_id=proposta["ricevuta"], expected_invoice_id=fattura_id,
            )
            return risposta(esito["message"])
        righe = repo.ricevute_da_abbinare(
            limit=_PER_PAGINA + 1, offset=(pagina - 1) * _PER_PAGINA, ricezione_id=ricezione_id,
        )
    except Exception:
        current_app.logger.exception("Lettura ricevute SdI da abbinare")
        return risposta("L’archivio delle ricevute SdI non è disponibile in questo momento.")

    blocchi = []
    azioni = []
    for riga in righe[:_PER_PAGINA]:
        ricevuta = json.loads(riga["receipt_json"])
        fonte = json.loads(riga["source_json"])
        correlazione = fonte.get("correlation") or {}
        campi = [
            {"label": "ID ricevuta", "value": riga["id"]},
            {"label": "Provenienza PEC", "value": "Verificata" if ricevuta.get("provenance_verified") is True else "Da verificare"},
        ]
        for etichetta, valore in (
            ("Identificativo SdI", ricevuta.get("sdi_id")), ("File trasmesso", ricevuta.get("filename")),
            ("Ricezione", format_datetime_it(riga["received_at"])),
            ("Fatture candidate all’acquisizione", correlazione.get("candidate_count")),
        ):
            if valore not in (None, ""):
                campi.append({"label": etichetta, "value": str(valore)})
        scheda = {
            "type": "client_card", "title": _ESITI.get(riga["status"], "Ricevuta SdI"),
            "subtitle": "Da abbinare", "fields": campi,
        }
        if ricezione_id:
            campi.append({"label": "Impronta SHA-256", "value": riga["receipt_hash"]})
            prova = fonte.get("provenance") or {}
            if prova.get("message"):
                campi.append({"label": "Dettaglio della verifica PEC", "value": prova["message"]})
            scheda["items"] = [errore for errore in ricevuta.get("errors", []) if isinstance(errore, str) and errore]
        else:
            scheda["actions"] = [{
                "label": "Mostra il dettaglio della ricevuta",
                "prompt": f"Mostra la ricevuta SdI da abbinare ID {riga['id']}",
            }]
        blocchi.append(scheda)
        if ricezione_id:
            fonti_fatture, fattura_id = _azioni_fatture_candidate(fatturazione, ricevuta, utente)
            azioni.extend(fonti_fatture)
            if puo_riesaminare and fattura_id:
                nonce = secrets.token_hex(12)
                crea_conferma(ambito, nonce, {
                    "utente": str(utente.id), "studio": identifier, "creato": time.time(),
                    "ricevuta": riga["id"], "fattura": fattura_id,
                })
                azioni.append({
                    "label": "Riesamina e abbina la ricevuta", "kind": "mutation", "requires_confirmation": True,
                    "prompt": f"Conferma riesame ricevuta SdI {nonce}",
                })
        if href := _fonte_ricevuta(fonte, riga["receipt_hash"]):
            azioni.append({"label": f"Apri l’allegato SdI {ricevuta.get('sdi_id') or riga['id']}", "href": href})
    comando = "Mostra le ricevute SdI da abbinare"
    if pagina > 1:
        azioni.append({"label": "Pagina precedente", "prompt": f"{comando} pagina {pagina - 1}"})
    if len(righe) > _PER_PAGINA:
        azioni.append({"label": "Pagina successiva", "prompt": f"{comando} pagina {pagina + 1}"})
    if azioni:
        blocchi.append({"type": "actions", "items": azioni})
    if ricezione_id:
        messaggio = ("Dettaglio della ricevuta SdI da abbinare." if righe
                     else "Nessuna ricevuta SdI da abbinare corrisponde a questo ID.")
        return risposta(messaggio, blocchi)
    messaggio = f"Ricevute SdI da abbinare · Pagina {pagina}." if righe else "Nessuna ricevuta SdI da abbinare in questa pagina."
    return risposta(messaggio, blocchi)


def _azioni_fatture_candidate(fatturazione, ricevuta: dict, utente) -> tuple[list[dict], str]:
    from pct.fatturazione_sdi_receipts import sdi_invoice_candidates
    from web.helpers import get_fascicoli
    from web.services.clienti_visibilita import cliente_visibile

    azioni = []
    candidati = sdi_invoice_candidates(fatturazione.tutte(), ricevuta)
    for fattura in candidati:
        if fattura.id_cliente and not cliente_visibile(fattura.id_cliente):
            continue
        if fattura.id_fascicolo:
            if not utente.ha_permesso("fascicoli.leggi"):
                continue
            fascicolo = get_fascicoli().get(fattura.id_fascicolo)
            if not fascicolo or (fascicolo.id_cliente and fascicolo.id_cliente != fattura.id_cliente):
                continue
        azioni.append({
            "label": f"Apri fattura candidata {fattura.numero_visibile or fattura.numero or fattura.id}",
            "href": "/fatturazione?" + urlencode({"id_documento": fattura.id, "tab": "xml"}),
        })
    fattura_univoca = candidati[0].id if len(candidati) == 1 and azioni else ""
    return azioni, fattura_univoca
