"""Azioni JSON sicure per l'archivio fatturazione React."""

from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import re
from datetime import date, datetime, timezone
from pathlib import Path, PurePath
from typing import Any, Callable
from zoneinfo import ZoneInfo

from pct.fatturazione import StatoParcella, VoceParcella, ParcellaConcurrentUpdate, parcella_revision
from pct.formatting import format_euro_it
from werkzeug.security import safe_join

_ALLOWED_STATUS_FIELDS = {
    "stato",
    "data_pagamento",
    "metodo_pagamento",
    "note",
    "confermaProforma",
    "conferma_proforma",
    "expected_revision",
}
_ALLOWED_DETAIL_FIELDS = {"voci", "note", "data_emissione", "data_scadenza", "fiscal", "payment", "expected_revision"}
_ALLOWED_DETAIL_FISCAL_FIELDS = {
    "applica_iva",
    "applica_cassa",
    "applica_ritenuta",
    "applica_bollo",
    "bollo_a_carico_studio",
    "percentuale_spese_generali",
    "regime_fiscale",
}
_ALLOWED_DETAIL_PAYMENT_FIELDS = {"metodo_pagamento"}
_ALLOWED_SDI_OUTCOME_FIELDS = {"expected_revision", "sdi_stato", "sdi_identificativo", "sdi_ricevuta", "sdi_note", "sdi_data_esito"}
_ALLOWED_COMMERCIALISTA_CHANNELS = {"ordinaria", "pec"}
_ALLOWED_COMMERCIALISTA_ATTACHMENTS = {"pdf", "pdf_xml_firmato"}
_SDI_OUTCOME_STATUSES = {"CONSEGNATA", "MANCATA_CONSEGNA", "SCARTATA", "DECORRENZA_TERMINI", "INVIATA"}
_CANONICAL_AMOUNT_FIELDS = {
    "totale",
    "totale_documento",
    "totale_fattura",
    "iva",
    "cassa",
    "cassa_forense",
    "ritenuta",
    "netto",
    "netto_a_pagare",
    "imponibile",
    "base_iva",
    "bollo",
}
_SDI_STATUS_LABELS = {
    "": ("Da registrare", "warning", "XML originale disponibile; invio ed esito SdI devono essere registrati."),
    "PREPARATA": ("Preparata", "warning", "XML preparato; invio SdI non ancora registrato."),
    "INVIATA": ("Inviata", "info", "Invio registrato; attendere ricevuta SdI."),
    "CONSEGNATA": ("Consegnata", "success", "Ricevuta di consegna registrata."),
    "MANCATA_CONSEGNA": ("Mancata consegna", "warning", "Ricevuta di impossibilita' di recapito registrata."),
    "SCARTATA": ("Scartata", "danger", "Ricevuta di scarto: la fattura risulta non emessa e va corretta/ritrasmessa."),
    "DECORRENZA_TERMINI": ("Decorrenza termini", "info", "Esito registrato per decorrenza termini."),
}
_LOCAL_SIGNER_BASE_URL = "http://127.0.0.1:27272"
_MAX_SIGNED_XML_BYTES = 25 * 1024 * 1024
_REGIME_LABELS = {
    "RF01": "Regime ordinario",
    "RF19": "Regime forfettario",
    "RF02": "Regime minimo",
}
_PAYMENT_CODES = {
    "Non indicato": "",
    "Bonifico": "MP05",
    "Contanti": "MP01",
    "Assegno": "MP02",
    "Carta di credito": "MP08",
    "PayPal": "MP08",
}


def _iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _rome_now() -> str:
    return datetime.now(ZoneInfo("Europe/Rome")).replace(microsecond=0).isoformat()


def _text(value: Any, *, limit: int | None = None) -> str:
    raw = str(value or "").strip()
    return raw[:limit] if limit else raw


def _enum(value: Any) -> str:
    return _text(getattr(value, "value", value))


def _money(value: Any) -> str:
    return format_euro_it(value)


def _date_label(value: Any) -> str:
    raw = _text(value)
    if not raw:
        return ""
    try:
        return date.fromisoformat(raw[:10]).strftime("%d/%m/%Y")
    except ValueError:
        return raw[:10]


def _sdi_status_payload(parcella: Any) -> dict[str, Any]:
    if _is_proforma(parcella):
        return {
            "sdiState": "",
            "sdiStateLabel": "",
            "sdiStateTone": "neutral",
            "sdiStatusMessage": "XML e invio SdI saranno disponibili dopo la conferma della proforma.",
            "sdiIdentifier": "",
            "sdiChannel": "",
            "sdiSentAt": "",
            "sdiSentLabel": "",
            "sdiOutcomeAt": "",
            "sdiOutcomeLabel": "",
            "sdiReceipt": "",
            "sdiNote": "",
        }
    raw_status = _text(getattr(parcella, "sdi_stato", "")).upper()
    label, tone, message = _SDI_STATUS_LABELS.get(
        raw_status,
        (raw_status or "Da registrare", "neutral", "Stato SdI da verificare."),
    )
    return {
        "sdiState": raw_status,
        "sdiStateLabel": label,
        "sdiStateTone": tone,
        "sdiStatusMessage": message,
        "sdiIdentifier": _text(getattr(parcella, "sdi_identificativo", "")),
        "sdiChannel": _text(getattr(parcella, "sdi_canale", "")),
        "sdiSentAt": _text(getattr(parcella, "sdi_data_invio", "")),
        "sdiSentLabel": _date_label(getattr(parcella, "sdi_data_invio", "")),
        "sdiOutcomeAt": _text(getattr(parcella, "sdi_data_esito", "")),
        "sdiOutcomeLabel": _date_label(getattr(parcella, "sdi_data_esito", "")),
        "sdiReceipt": _text(getattr(parcella, "sdi_ricevuta", "")),
        "sdiNote": _text(getattr(parcella, "sdi_note", "")),
    }


def _status_tone(status: str) -> str:
    return {
        "PAGATA": "success",
        "EMESSA": "primary",
        "SCADUTA": "danger",
        "ANNULLATA": "neutral",
        "BOZZA": "warning",
    }.get(status.upper(), "neutral")


def _status_label(status: str) -> str:
    return {
        "PAGATA": "Pagata",
        "EMESSA": "Emessa",
        "SCADUTA": "Scaduta",
        "ANNULLATA": "Annullata",
        "BOZZA": "Bozza",
    }.get(status.upper(), status or "Non indicato")


def _document_payload(parcella: Any) -> dict[str, Any]:
    data = getattr(parcella, "dati_personalizzati", {}) or {}
    if not isinstance(data, dict):
        return {}
    document = data.get("document")
    return document if isinstance(document, dict) else {}


def _is_proforma(parcella: Any) -> bool:
    return _text(_document_payload(parcella).get("documento_operativo")).upper() == "PROFORMA"


def _document_kind_label(parcella: Any) -> str:
    if _is_proforma(parcella):
        return "Proforma"
    return _text(_document_payload(parcella).get("tipo_documento_label")) or "Fattura"


def _client_label(cliente: Any) -> str:
    return (
        _text(getattr(cliente, "nome_completo", ""))
        or _text(getattr(cliente, "denominazione", ""))
        or _text(getattr(cliente, "nome", ""))
        or "Cliente non indicato"
    )


def _case_label(fascicolo: Any) -> str:
    title = _text(getattr(fascicolo, "titolo", "")) or _text(getattr(fascicolo, "oggetto", ""))
    rg = _text(getattr(fascicolo, "numero_rg", ""))
    if title and rg:
        return f"{title} - RG {rg}"
    return title or rg or "Pratica senza titolo"


def _safe_all(loader: Callable[[], Any], method: str) -> list[Any]:
    try:
        func = getattr(loader(), method, None)
        if callable(func):
            return list(func())
    except Exception:
        return []
    return []


def _record(parcella: Any, clienti: dict[str, Any], fascicoli: dict[str, Any]) -> dict[str, Any]:
    pid = _text(getattr(parcella, "id", ""))
    status = _enum(getattr(parcella, "stato", ""))
    id_cliente = _text(getattr(parcella, "id_cliente", ""))
    id_fascicolo = _text(getattr(parcella, "id_fascicolo", ""))
    payload = {
        "id": pid,
        "number": _text(getattr(parcella, "numero_visibile", "") or getattr(parcella, "numero", "")) or pid,
        "customerName": _client_label(clienti.get(id_cliente)),
        "caseId": id_fascicolo,
        "caseTitle": _case_label(fascicoli.get(id_fascicolo)) if id_fascicolo else "",
        "amountDisplay": _money(getattr(parcella, "totale", 0)),
        "issuedAt": _date_label(getattr(parcella, "data_emissione", "")),
        "dueAt": _date_label(getattr(parcella, "data_scadenza", "")),
        "paidAt": _date_label(getattr(parcella, "data_pagamento", "")),
        "state": status,
        "stateLabel": _status_label(status),
        "stateTone": _status_tone(status),
        "isProforma": _is_proforma(parcella),
        "documentKindLabel": _document_kind_label(parcella),
        "paymentMethod": _text(getattr(parcella, "metodo_pagamento", "")),
        "detailHref": f"/fatturazione?id_documento={pid}" if pid else "",
        "pdfHref": f"/fatturazione/{pid}/pdf" if pid else "",
        "xmlHref": f"/fatturazione/{pid}/xml" if pid and not _is_proforma(parcella) else "",
    }
    payload.update(_sdi_status_payload(parcella))
    return payload


def _audit(get_utenti: Callable[[], Any], current_user: Any, action: str, resource_id: str, ip_address: str) -> None:
    try:
        registrar = getattr(get_utenti(), "registra_evento", None)
        if not callable(registrar):
            return
        registrar(
            action,
            id_utente=_text(getattr(current_user, "id", "")),
            username=_text(getattr(current_user, "username", "")),
            risorsa_tipo="parcella",
            risorsa_id=resource_id,
            dettagli="origine=react_operational_full",
            ip=ip_address,
            esito="OK",
        )
    except Exception:
        return


def _can(user: Any, permission: str) -> bool:
    checker = getattr(user, "ha_permesso", None)
    return bool(user and callable(checker) and checker(permission))


def _safe_payload_fields(payload: dict[str, Any]) -> dict[str, str]:
    errors: dict[str, str] = {}
    unknown = {key for key in payload if key not in _ALLOWED_STATUS_FIELDS}
    if unknown:
        errors["payload"] = "Campi non consentiti: " + ", ".join(sorted(unknown))
    if "expected_revision" in payload and not re.fullmatch(r"[a-f0-9]{64}", _text(payload.get("expected_revision"))):
        errors["revision"] = "Riapri il documento aggiornato prima di modificare lo stato."
    for field in sorted(_CANONICAL_AMOUNT_FIELDS & set(payload.keys())):
        errors[field] = "Importo calcolato non accettato dalla pagina."
    return errors


def _status_result(item: Any) -> dict[str, Any]:
    status = _enum(getattr(item, "stato", ""))
    payload = {
        "id": _text(getattr(item, "id", "")),
        "number": _text(getattr(item, "numero_visibile", "") or getattr(item, "numero", "")),
        "amountDisplay": _money(getattr(item, "totale", 0)),
        "state": status,
        "stateLabel": _status_label(status),
        "stateTone": _status_tone(status),
        "isProforma": _is_proforma(item),
        "documentKindLabel": _document_kind_label(item),
        "paidAt": _date_label(getattr(item, "data_pagamento", "")),
        "paymentMethod": _text(getattr(item, "metodo_pagamento", "")),
    }
    if callable(getattr(item, "to_dict", None)):
        payload["revision"] = parcella_revision(item)
    payload.update(_sdi_status_payload(item))
    return payload


def _safe_file_token(value: str, fallback: str = "documento") -> str:
    raw_name = PurePath((_text(value) or fallback).replace("\\", "/")).name
    token = re.sub(r"[^A-Za-z0-9_.-]+", "-", raw_name or fallback).strip(".-")
    return token[:120] or fallback


def _safe_storage_root(storage_root: str | Path) -> Path:
    root = Path(storage_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _storage_path(root: Path, filename: str) -> Path:
    safe_name = _safe_file_token(filename)
    joined = safe_join(str(root), safe_name)
    if not joined:
        raise ValueError("Percorso documento fatturazione non autorizzato.")
    return Path(joined)


def _workflow_data(parcella: Any) -> dict[str, Any]:
    data = getattr(parcella, "dati_personalizzati", {}) or {}
    if not isinstance(data, dict):
        data = {}
    workflow = data.get("fatturapa_workflow")
    return workflow if isinstance(workflow, dict) else {}


def _set_workflow_data(parcella: Any, workflow: dict[str, Any]) -> dict[str, Any]:
    data = getattr(parcella, "dati_personalizzati", {}) or {}
    if not isinstance(data, dict):
        data = {}
    data = dict(data)
    data["fatturapa_workflow"] = dict(workflow)
    return data


def _workflow_payload(parcella: Any, *, sdi_cfg: Any | None = None) -> dict[str, Any]:
    workflow = _workflow_data(parcella)
    signed_xml = workflow.get("signed_xml") if isinstance(workflow.get("signed_xml"), dict) else {}
    sdi_send = workflow.get("sdi_send") if isinstance(workflow.get("sdi_send"), dict) else {}
    commercialista = workflow.get("commercialista") if isinstance(workflow.get("commercialista"), dict) else {}
    return {
        "signedXml": signed_xml,
        "sdiSend": sdi_send,
        "commercialista": commercialista,
        "sdiPecAddress": _text(getattr(sdi_cfg, "pec_notifiche", "")) if sdi_cfg is not None else "",
        "commercialistaEmail": _text(getattr(sdi_cfg, "email_commercialista", "")) if sdi_cfg is not None else "",
        "commercialistaPec": _text(getattr(sdi_cfg, "pec_commercialista", "")) if sdi_cfg is not None else "",
        "commercialistaName": _text(getattr(sdi_cfg, "nome_commercialista", "")) if sdi_cfg is not None else "",
    }


def _float_value(value: Any, field: str, errors: dict[str, str], *, minimum: float = 0.0, default: float = 0.0) -> float:
    raw = _text(value)
    if not raw:
        return default
    try:
        parsed = float(raw.replace(",", "."))
    except ValueError:
        errors[field] = "Valore numerico non valido."
        return default
    if parsed < minimum:
        errors[field] = f"Inserisci un valore maggiore o uguale a {minimum:g}."
        return default
    return parsed


def _bool_value(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return _text(value).casefold() in {"1", "true", "si", "sì", "yes", "on"}


def _detail_date(value: Any, field: str, errors: dict[str, str], *, default: str = "", required: bool = False) -> str:
    raw = _text(value) or _text(default)
    if not raw:
        if required:
            errors[field] = "Inserisci la data."
        return ""
    try:
        return date.fromisoformat(raw[:10]).isoformat()
    except ValueError:
        errors[field] = "Inserisci una data valida."
        return ""


def _normalise_iban(value: Any) -> str:
    return "".join(character for character in _text(value).upper() if character.isalnum())[:34]


def _iban_is_valid(value: Any) -> bool:
    iban = _normalise_iban(value)
    if len(iban) < 15 or len(iban) > 34 or not iban[:2].isalpha() or not iban[2:4].isdigit():
        return False
    numeric = "".join(str(ord(character) - 55) if character.isalpha() else character for character in iban[4:] + iban[:4])
    remainder = 0
    for character in numeric:
        remainder = (remainder * 10 + int(character)) % 97
    return remainder == 1


def _validate_detail_voices(raw_voices: Any) -> tuple[list[VoceParcella], dict[str, str]]:
    errors: dict[str, str] = {}
    if not isinstance(raw_voices, list) or not raw_voices:
        return [], {"voci": "Aggiungi almeno una voce."}
    voices: list[VoceParcella] = []
    for index, raw_item in enumerate(raw_voices):
        if not isinstance(raw_item, dict):
            errors[f"voci.{index}"] = "Voce non valida."
            continue
        unknown = {key for key in raw_item if key not in {"descrizione", "quantita", "prezzo_unitario", "tipo"}}
        if unknown:
            errors[f"voci.{index}"] = "Campi non consentiti: " + ", ".join(sorted(unknown))
        descrizione = _text(raw_item.get("descrizione"), limit=240)
        if not descrizione:
            errors[f"voci.{index}.descrizione"] = "Inserisci la descrizione della voce."
        quantita = _float_value(raw_item.get("quantita"), f"voci.{index}.quantita", errors, minimum=0.01, default=1.0)
        prezzo = _float_value(raw_item.get("prezzo_unitario"), f"voci.{index}.prezzo_unitario", errors, minimum=0.0, default=0.0)
        tipo = _text(raw_item.get("tipo") or "ONORARIO", limit=40).upper() or "ONORARIO"
        if descrizione:
            voices.append(VoceParcella(descrizione=descrizione, quantita=quantita, prezzo_unitario=prezzo, tipo=tipo))
    if not voices and "voci" not in errors:
        errors["voci"] = "Aggiungi almeno una voce valida."
    return voices, errors


def _xml_bytes(parcella: Any, cliente: Any, config: dict[str, Any]) -> tuple[bytes, str]:
    from pct.fattura_pa import genera_xml_fattura_pa, nome_file_fattura_pa

    pec_cl = ""
    if cliente and getattr(cliente, "recapiti", None):
        pec_cl = getattr(cliente.recapiti, "pec", "")
    studio_piva = _text(getattr(parcella, "studio_piva", "")) or _text(config.get("STUDIO_PIVA"))
    xml = genera_xml_fattura_pa(
        parcella=parcella,
        cliente=cliente,
        studio_nome=_text(config.get("STUDIO_NOME")) or "Studio Legale",
        studio_piva=studio_piva,
        studio_cf=_text(getattr(parcella, "studio_cf", "")) or _text(config.get("STUDIO_CF")),
        studio_indirizzo=_text(getattr(parcella, "studio_indirizzo", "")) or _text(config.get("STUDIO_INDIRIZZO")),
        pec_destinatario=pec_cl,
    )
    from lxml import etree
    root = etree.fromstring(xml, etree.XMLParser(no_network=True, resolve_entities=False))
    sender = root.find("FatturaElettronicaHeader/DatiTrasmissione/IdTrasmittente")
    return xml, nome_file_fattura_pa(
        sender.findtext("IdCodice"), getattr(parcella, "numero", ""), paese=sender.findtext("IdPaese")
    )


def _pdf_bytes(parcella: Any, cliente: Any, fascicolo: Any, config: dict[str, Any]) -> tuple[bytes, str]:
    from web.blueprints.fatturazione import _genera_pdf

    buf = _genera_pdf(parcella, cliente, fascicolo, config)
    name = f"parcella_{_safe_file_token(str(getattr(parcella, 'numero', '')).replace('/', '-'))}.pdf"
    return buf.getvalue(), name


def _write_bytes(root: Path, filename: str, payload: bytes) -> dict[str, Any]:
    safe_name = _safe_file_token(filename)
    path = _storage_path(root, safe_name)
    path.write_bytes(payload)
    return {
        "fileName": safe_name,
        "storageFile": safe_name,
        "sizeBytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest().upper(),
        "storedAt": _rome_now(),
    }


def _stored_file(root: Path, metadata: dict[str, Any]) -> Path:
    name = _safe_file_token(_text(metadata.get("storageFile") or metadata.get("fileName")))
    if not name:
        raise ValueError("File firmato non disponibile.")
    path = _storage_path(root, name)
    if not path.is_file():
        raise ValueError("File firmato non trovato nello storage fatturazione.")
    return path


def _attachment_from_path(path: Path, *, filename: str | None = None) -> dict[str, Any]:
    payload = path.read_bytes()
    name = filename or path.name
    return {
        "filename": name,
        "storageFile": path.name,
        "mime_type": mimetypes.guess_type(name)[0] or "application/octet-stream",
        "size_bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest().upper(),
        "content_base64": base64.b64encode(payload).decode("ascii"),
    }


def _pec_cfg_payload(pec_cfg: Any) -> dict[str, Any]:
    smtp_port = int(getattr(pec_cfg, "smtp_port", 465) or 465)
    use_ssl = bool(getattr(pec_cfg, "use_ssl", smtp_port == 465))
    indirizzo = _text(getattr(pec_cfg, "indirizzo", ""))
    return {
        "indirizzo": indirizzo,
        "username": _text(getattr(pec_cfg, "username", "")) or indirizzo,
        "from": indirizzo,
        "smtp_host": _text(getattr(pec_cfg, "smtp_host", "")),
        "smtp_port": smtp_port,
        "use_ssl": use_ssl,
        "use_tls": bool(getattr(pec_cfg, "use_tls", not use_ssl)),
    }


def _local_pec_payload(
    *,
    pec_cfg: Any,
    destinatario: str,
    oggetto: str,
    corpo: str,
    attachments: list[dict[str, Any]],
) -> dict[str, Any]:
    payload = {
        **_pec_cfg_payload(pec_cfg),
        "to": destinatario,
        "subject": oggetto,
        "body": corpo,
        "attachments": attachments,
    }
    return {
        "endpoint": f"{_LOCAL_SIGNER_BASE_URL}/pec/send",
        "requiresCredential": True,
        "channel": "local_signer",
        "message": "Invio PEC reale dal PC locale tramite Local Signer. La credenziale non viene salvata da IUSENTRA.",
        "payload": payload,
    }


def fatturazione_detail_item(
    parcella: Any, clienti: dict[str, Any], fascicoli: dict[str, Any], *, sdi_cfg: Any | None = None,
) -> dict[str, Any]:
    item = _record(parcella, clienti, fascicoli)
    item["voci"] = [
        {
            "descrizione": _text(getattr(voce, "descrizione", "")),
            "quantita": _text(getattr(voce, "quantita", "")),
            "prezzoUnitario": _text(getattr(voce, "prezzo_unitario", "")),
            "prezzoDisplay": _money(getattr(voce, "prezzo_unitario", 0)),
            "importoDisplay": _money(getattr(voce, "importo", 0)),
            "tipo": _text(getattr(voce, "tipo", "")) or "ONORARIO",
        }
        for voce in list(getattr(parcella, "voci", []) or [])
    ]
    item["note"] = _text(getattr(parcella, "note", ""))
    item["revision"] = parcella_revision(parcella)
    personalized = getattr(parcella, "dati_personalizzati", {}) or {}
    if not isinstance(personalized, dict):
        personalized = {}
    document = personalized.get("document") if isinstance(personalized.get("document"), dict) else {}
    payment = personalized.get("payment") if isinstance(personalized.get("payment"), dict) else {}
    item["dataEmissione"] = _text(getattr(parcella, "data_emissione", ""))[:10]
    item["dataScadenza"] = _text(getattr(parcella, "data_scadenza", ""))[:10]
    item["fiscal"] = {
        "applica_iva": bool(getattr(parcella, "applica_iva", False)),
        "applica_cassa": bool(getattr(parcella, "applica_cassa", False)),
        "applica_ritenuta": bool(getattr(parcella, "applica_ritenuta", False)),
        "applica_bollo": bool(getattr(parcella, "bollo_applicato", getattr(parcella, "applica_bollo", False))),
        "bollo_a_carico_studio": document.get("bollo_a_carico_studio") is True,
        "bollo_dovuto_per_legge": bool(getattr(parcella, "bollo_dovuto", False)),
        "bollo_etichetta": _text(getattr(parcella, "bollo_etichetta", "")) or "Imposta di bollo",
        "percentuale_spese_generali": _text(getattr(parcella, "percentuale_spese_generali", 0)),
        "regime_fiscale": _text(document.get("regime_fiscale")).upper() or "RF01",
    }
    item["payment"] = {
        "metodo_pagamento": _text(getattr(parcella, "metodo_pagamento", "")) or _text(payment.get("modalita_pagamento_label")) or "Non indicato",
    }
    item["workflow"] = _workflow_payload(parcella, sdi_cfg=sdi_cfg)
    return item


def build_react_fatturazione_detail_payload(
    *,
    get_fatturazione: Callable[[], Any],
    get_clienti: Callable[[], Any],
    get_fascicoli: Callable[[], Any],
    id_documento: str,
    sdi_cfg: Any | None = None,
) -> tuple[dict[str, Any], int]:
    try:
        parcella = get_fatturazione().get(id_documento)
    except Exception:
        parcella = None
    if not parcella:
        return {"ok": False, "message": "Documento non trovato.", "errors": {"id_documento": "Identificativo non valido."}, "item": None}, 404
    clienti = {_text(getattr(item, "id", "")): item for item in _safe_all(get_clienti, "tutti")}
    fascicoli = {_text(getattr(item, "id", "")): item for item in _safe_all(get_fascicoli, "tutti")}
    item = fatturazione_detail_item(parcella, clienti, fascicoli, sdi_cfg=sdi_cfg)
    return {
        "ok": True,
        "source": "repository_reali",
        "generated_at": _iso_now(),
        "contracts": {"mock_fallback": False, "writes": "json_api", "route_owner": "react_shell", "operational": True},
        "item": item,
        "warnings": [],
    }, 200


def update_react_fatturazione_detail(
    *,
    get_fatturazione: Callable[[], Any],
    get_utenti: Callable[[], Any],
    current_user: Any,
    id_documento: str,
    payload: dict[str, Any],
    studio_config: dict[str, Any] | None = None,
    ip_address: str = "",
) -> tuple[dict[str, Any], int]:
    if not _can(current_user, "fatturazione.scrivi"):
        return {"ok": False, "message": "Permesso fatturazione.scrivi richiesto.", "errors": {"permission": "Operazione non autorizzata."}, "item": None}, 403
    try:
        manager = get_fatturazione()
        parcella = manager.get(id_documento)
    except Exception:
        parcella = None
    if not parcella:
        return {"ok": False, "message": "Documento non trovato.", "errors": {"id_documento": "Identificativo non valido."}, "item": None}, 404
    expected_revision = _text(payload.get('expected_revision'))
    sql_storage = getattr(manager, '_studio_db', None) is not None
    if sql_storage and not re.fullmatch(r'[a-f0-9]{64}', expected_revision):
        return {'ok': False, 'message': 'Salvataggio non eseguito.', 'errors': {'revision': 'Riapri il dettaglio aggiornato prima di salvare. La bozza locale è conservata.'}, 'item': None}, 428
    if expected_revision and expected_revision != parcella_revision(parcella):
        return {"ok": False, "message": "La bozza è cambiata. Riapri il dettaglio aggiornato.",
                "errors": {"revision": "La revisione indicata non coincide con quella corrente."}, "item": None}, 409
    if _enum(getattr(parcella, "stato", "")) != "BOZZA":
        return {
            "ok": False,
            "message": "Solo una bozza può essere modificata.",
            "errors": {"stato": "Per correggere un documento già emesso usa la procedura fiscale appropriata."},
            "item": None,
        }, 409
    if _text(getattr(parcella, "sdi_data_invio", "")):
        return {
            "ok": False,
            "message": "Documento già inviato a SdI: non può essere modificato da questa pagina.",
            "errors": {"sdi": "Registra l’esito o predisponi una rettifica."},
            "item": None,
        }, 409

    errors: dict[str, str] = {}
    unknown = {key for key in payload if key not in _ALLOWED_DETAIL_FIELDS}
    if unknown:
        errors["payload"] = "Campi non consentiti: " + ", ".join(sorted(unknown))
    for field in sorted(_CANONICAL_AMOUNT_FIELDS & set(payload.keys())):
        errors[field] = "Importo calcolato non accettato dalla pagina."
    voices, voice_errors = _validate_detail_voices(payload.get("voci"))
    errors.update(voice_errors)
    raw_fiscal = payload.get("fiscal") or {}
    if not isinstance(raw_fiscal, dict):
        errors["fiscal"] = "Impostazioni fiscali non valide."
        raw_fiscal = {}
    fiscal_unknown = {key for key in raw_fiscal if key not in _ALLOWED_DETAIL_FISCAL_FIELDS}
    if fiscal_unknown:
        errors["fiscal"] = "Campi non consentiti: " + ", ".join(sorted(fiscal_unknown))
    raw_payment = payload.get("payment") or {}
    if not isinstance(raw_payment, dict):
        errors["payment"] = "Impostazioni di pagamento non valide."
        raw_payment = {}
    payment_unknown = {key for key in raw_payment if key not in _ALLOWED_DETAIL_PAYMENT_FIELDS}
    if payment_unknown:
        errors["payment"] = "Campi non consentiti: " + ", ".join(sorted(payment_unknown))

    data_emissione = _detail_date(
        payload.get("data_emissione"),
        "data_emissione",
        errors,
        default=_text(getattr(parcella, "data_emissione", "")),
        required=True,
    )
    data_scadenza = _detail_date(
        payload.get("data_scadenza"),
        "data_scadenza",
        errors,
        default=_text(getattr(parcella, "data_scadenza", "")),
    )
    if data_emissione and data_scadenza and data_scadenza < data_emissione:
        errors["data_scadenza"] = "La scadenza non può precedere la data del documento."

    personalized = getattr(parcella, "dati_personalizzati", {}) or {}
    if not isinstance(personalized, dict):
        personalized = {}
    personalized = dict(personalized)
    document = dict(personalized.get("document") or {})
    payment = dict(personalized.get("payment") or {})
    studio_values = dict(studio_config or {})
    regime = _text(raw_fiscal.get("regime_fiscale") or document.get("regime_fiscale") or "RF01").upper()
    if regime not in _REGIME_LABELS:
        errors["fiscal.regime_fiscale"] = "Seleziona un regime fiscale valido."
        regime = "RF01"
    percentuale = _float_value(
        raw_fiscal.get("percentuale_spese_generali"),
        "fiscal.percentuale_spese_generali",
        errors,
        minimum=0.0,
        default=float(getattr(parcella, "percentuale_spese_generali", 0) or 0),
    )
    if percentuale > 100:
        errors["fiscal.percentuale_spese_generali"] = "Inserisci una percentuale compresa tra 0 e 100."
    metodo_pagamento = _text(raw_payment.get("metodo_pagamento") or getattr(parcella, "metodo_pagamento", "") or payment.get("modalita_pagamento_label") or "Non indicato")
    if metodo_pagamento not in _PAYMENT_CODES:
        errors["payment.metodo_pagamento"] = "Seleziona una modalità di pagamento valida."
        metodo_pagamento = "Non indicato"
    configured_iban = _normalise_iban(studio_values.get("STUDIO_IBAN"))
    stored_iban = _normalise_iban(payment.get("iban") or getattr(parcella, "studio_iban", ""))
    effective_iban = configured_iban or stored_iban
    if metodo_pagamento == "Bonifico" and not _iban_is_valid(effective_iban):
        errors["payment.iban"] = "Inserisci un IBAN valido nelle coordinate dello studio prima di scegliere Bonifico."

    applica_iva = _bool_value(raw_fiscal.get("applica_iva"), bool(getattr(parcella, "applica_iva", True)))
    if regime in {"RF19", "RF02"}:
        applica_iva = False
    applica_cassa = _bool_value(raw_fiscal.get("applica_cassa"), bool(getattr(parcella, "applica_cassa", True)))
    applica_ritenuta = _bool_value(raw_fiscal.get("applica_ritenuta"), bool(getattr(parcella, "applica_ritenuta", False)))
    from pct.fatturazione_regime import scelta_bollo

    bollo_attuale = getattr(parcella, "applica_bollo", None)
    applica_bollo = (bollo_attuale if raw_fiscal.get("applica_bollo") is None
                     else scelta_bollo(_bool_value(raw_fiscal.get("applica_bollo"), False), bollo_attuale))
    if errors:
        return {"ok": False, "message": "Controlla i dati fiscali, il pagamento e le voci.", "errors": errors, "item": None}, 400

    document.update({
        "data_documento": data_emissione,
        "regime_fiscale": regime,
        "regime_fiscale_label": _REGIME_LABELS[regime],
        "bollo_a_carico_studio": _bool_value(raw_fiscal.get("bollo_a_carico_studio"), document.get("bollo_a_carico_studio") is True),
        "percentuale_spese_generali": _text(percentuale),
    })
    payment.update({
        "modalita_pagamento": _PAYMENT_CODES[metodo_pagamento],
        "modalita_pagamento_codice": _PAYMENT_CODES[metodo_pagamento],
        "modalita_pagamento_label": metodo_pagamento,
        "data_decorrenza": data_scadenza,
    })
    if metodo_pagamento == "Bonifico":
        payment.update({
            "beneficiario": _text(studio_values.get("STUDIO_BENEFICIARIO") or payment.get("beneficiario"), limit=160),
            "istituto_finanziario": _text(studio_values.get("STUDIO_BANCA") or payment.get("istituto_finanziario"), limit=160),
            "iban": effective_iban,
            "bic_swift": _text(studio_values.get("STUDIO_BIC_SWIFT") or payment.get("bic_swift"), limit=11).upper(),
        })
    personalized["document"] = document
    personalized["payment"] = payment
    try:
        updated = manager.aggiorna(
            id_documento,
            **({'expected_revision': expected_revision} if sql_storage else {}),
            voci=voices,
            note=_text(payload.get("note"), limit=2000),
            data_emissione=data_emissione,
            data_scadenza=data_scadenza or None,
            applica_iva=applica_iva,
            applica_cassa=applica_cassa,
            applica_ritenuta=applica_ritenuta,
            applica_bollo=applica_bollo,
            percentuale_spese_generali=percentuale,
            metodo_pagamento=metodo_pagamento,
            studio_iban=effective_iban if metodo_pagamento == "Bonifico" else getattr(parcella, "studio_iban", ""),
            dati_personalizzati=personalized,
        )
    except ParcellaConcurrentUpdate as exc:
        return {'ok': False, 'message': 'Modifica concorrente.', 'errors': {'revision': str(exc)}, 'item': None}, 409
    except KeyError:
        return {"ok": False, "message": "Documento non trovato.", "errors": {"id_documento": "Identificativo non valido."}, "item": None}, 404
    _audit(get_utenti, current_user, "fatturazione.dettaglio", id_documento, ip_address)
    label = "Proforma aggiornata." if _is_proforma(updated) else "Documento aggiornato."
    return {"ok": True, "message": label, "errors": {}, "item": _status_result(updated)}, 200


def apply_react_fatturazione_defaults_to_proformas(
    *,
    get_fatturazione: Callable[[], Any],
    get_utenti: Callable[[], Any],
    current_user: Any,
    defaults: dict[str, Any],
    studio_config: dict[str, Any],
    confirm: bool,
    ip_address: str = "",
    anteprima: bool = False,
    revisione_attesa: str | None = None,
) -> tuple[dict[str, Any], int]:
    """Riallinea solo le proforme operative, senza alterare fatture o invii SdI."""

    if not (_can(current_user, "admin.configura") and _can(current_user, "fatturazione.scrivi")):
        return {
            "ok": False,
            "message": "Permessi insufficienti per aggiornare le proforme.",
            "errors": {"permission": "Sono richiesti i permessi di configurazione e fatturazione."},
        }, 403
    if confirm is not True and not anteprima:
        return {
            "ok": False,
            "message": "Conferma esplicitamente il riallineamento delle proforme.",
            "errors": {"confirm": "Conferma richiesta."},
        }, 400

    regime = _text(defaults.get("regime_fiscale")).upper() or "RF01"
    metodo = _text(defaults.get("metodo_pagamento")) or "Bonifico"
    if regime not in _REGIME_LABELS or metodo not in _PAYMENT_CODES:
        return {
            "ok": False,
            "message": "Le impostazioni fiscali non sono valide.",
            "errors": {"defaults": "Salva nuovamente le impostazioni di fatturazione."},
        }, 400
    iban = _normalise_iban(studio_config.get("STUDIO_IBAN"))
    if metodo == "Bonifico" and not _iban_is_valid(iban):
        return {
            "ok": False,
            "message": "IBAN dello studio mancante o non valido.",
            "errors": {"studio.iban": "Correggi l’IBAN nei Dati Studio prima del riallineamento."},
        }, 400

    try:
        manager = get_fatturazione()
        records = list(manager.tutte())
    except Exception:
        return {
            "ok": False,
            "message": "Archivio fatturazione non disponibile.",
            "errors": {"archive": "Impossibile leggere le proforme dello studio."},
        }, 500

    aggiornabili = []
    excluded = 0
    for record in records:
        if not _is_proforma(record):
            continue
        stato = _enum(getattr(record, "stato", "")).upper()
        if stato == "ANNULLATA" or _text(getattr(record, "sdi_data_invio", "")):
            excluded += 1
        else:
            aggiornabili.append(record)

    if anteprima or revisione_attesa is not None:
        snapshot = [defaults, studio_config, excluded, sorted(
            (str(record.id), parcella_revision(record)) for record in aggiornabili
        )]
        revisione = hashlib.sha256(json.dumps(snapshot, sort_keys=True, default=str).encode()).hexdigest()
        if anteprima:
            return {"ok": True, "revisione": revisione, "aggiornabili": len(aggiornabili), "escluse": excluded}, 200
        if revisione != revisione_attesa:
            return {"ok": False, "message": "Le proforme o le impostazioni sono cambiate. Riapri la proposta.",
                    "errors": {"revision": "Anteprima superata."}}, 409

    updated_ids: list[str] = []
    failures: list[str] = []
    sql_storage = getattr(manager, "_studio_db", None) is not None
    for record in aggiornabili:
        personalized = getattr(record, "dati_personalizzati", {}) or {}
        if not isinstance(personalized, dict):
            personalized = {}
        personalized = dict(personalized)
        document = dict(personalized.get("document") or {})
        payment = dict(personalized.get("payment") or {})
        studio = dict(personalized.get("studio") or {})
        document.update({
            "regime_fiscale": regime,
            "regime_fiscale_label": _REGIME_LABELS[regime],
            "aliquota_iva": _text(defaults.get("aliquota_iva") or "22"),
            "percentuale_spese_generali": _text(defaults.get("percentuale_spese_generali")),
        })
        payment.update({
            "modalita_pagamento": _PAYMENT_CODES[metodo],
            "modalita_pagamento_codice": _PAYMENT_CODES[metodo],
            "modalita_pagamento_label": metodo,
            "beneficiario": _text(studio_config.get("STUDIO_BENEFICIARIO")),
            "istituto_finanziario": _text(studio_config.get("STUDIO_BANCA")),
            "iban": iban if metodo == "Bonifico" else "",
            "bic_swift": _text(studio_config.get("STUDIO_BIC_SWIFT"), limit=11).upper() if metodo == "Bonifico" else "",
        })
        studio.update({
            "nome_denominazione": _text(studio_config.get("STUDIO_NOME")),
            "partita_iva": _text(studio_config.get("STUDIO_PIVA")),
            "codice_fiscale": _text(studio_config.get("STUDIO_CF")),
            "indirizzo": _text(studio_config.get("STUDIO_INDIRIZZO")),
            "citta": _text(studio_config.get("STUDIO_CITY")),
            "provincia": _text(studio_config.get("STUDIO_PROVINCE")),
        })
        personalized.update({"document": document, "payment": payment, "studio": studio})
        record_id = _text(getattr(record, "id", ""))
        try:
            manager.aggiorna(
                record_id,
                **({"expected_revision": parcella_revision(record)} if sql_storage else {}),
                applica_iva=bool(defaults.get("applica_iva")) and regime not in {"RF02", "RF19"},
                applica_cassa=bool(defaults.get("applica_cassa")),
                applica_ritenuta=bool(defaults.get("applica_ritenuta")),
                applica_bollo=True if bool(defaults.get("applica_bollo")) else None,  # None: regola di legge
                percentuale_spese_generali=float(defaults.get("percentuale_spese_generali") or 0.0),
                metodo_pagamento=metodo,
                studio_piva=_text(studio_config.get("STUDIO_PIVA")),
                studio_cf=_text(studio_config.get("STUDIO_CF")),
                studio_indirizzo=_text(studio_config.get("STUDIO_INDIRIZZO")),
                studio_iban=iban if metodo == "Bonifico" else "",
                dati_personalizzati=personalized,
            )
            updated_ids.append(record_id)
        except Exception:
            failures.append(record_id)

    if failures:
        return {
            "ok": False,
            "message": "Riallineamento non completato per tutte le proforme.",
            "errors": {"records": f"{len(failures)} proforme non aggiornate."},
            "result": {"aggiornate": len(updated_ids), "escluse": excluded, "errori": len(failures)},
        }, 500
    _audit(get_utenti, current_user, "fatturazione.proforme.riallinea", "proforme", ip_address)
    return {
        "ok": True,
        "message": (
            f"Aggiornate {len(updated_ids)} proforme con le impostazioni dello studio."
            if updated_ids
            else "Nessuna proforma da aggiornare."
        ),
        "errors": {},
        "result": {"aggiornate": len(updated_ids), "escluse": excluded, "errori": 0},
    }, 200


def prepare_react_fatturazione_xml_signature(
    *,
    get_fatturazione: Callable[[], Any],
    get_clienti: Callable[[], Any],
    current_user: Any,
    id_documento: str,
    config: dict[str, Any],
) -> tuple[dict[str, Any], int]:
    if not _can(current_user, "fatturazione.leggi"):
        return {"ok": False, "message": "Permesso fatturazione.leggi richiesto.", "errors": {"permission": "Operazione non autorizzata."}}, 403
    try:
        parcella = get_fatturazione().get(id_documento)
    except Exception:
        parcella = None
    if not parcella:
        return {"ok": False, "message": "Documento non trovato.", "errors": {"id_documento": "Identificativo non valido."}}, 404
    if _is_proforma(parcella):
        return {
            "ok": False,
            "message": "Conferma la proforma prima di preparare la fattura elettronica.",
            "errors": {"proforma": "È richiesta la conferma finale dell’avvocato."},
        }, 409
    cliente = get_clienti().get(getattr(parcella, "id_cliente", ""))
    from pct.fattura_pa import FatturaPAValidationError
    try:
        xml, filename = _xml_bytes(parcella, cliente, config)
    except FatturaPAValidationError as exc:
        return {"ok": False, "message": str(exc), "errors": {"xml": str(exc)}}, 422
    return {
        "ok": True,
        "message": "XML FatturaPA pronto per la firma digitale.",
        "document": {
            "fileName": filename,
            "mimeType": "application/xml",
            "sizeBytes": len(xml),
            "sha256": hashlib.sha256(xml).hexdigest().upper(),
            "contentBase64": base64.b64encode(xml).decode("ascii"),
        },
        "localSigner": {
            "endpoint": f"{_LOCAL_SIGNER_BASE_URL}/firma",
            "requiresPin": True,
            "message": "Inserisci il PIN solo nel pannello locale: viene usato dal Local Signer sul PC.",
        },
        "errors": {},
    }, 200


def confirm_react_fatturazione_xml_signed(
    *,
    get_fatturazione: Callable[[], Any],
    get_utenti: Callable[[], Any],
    current_user: Any,
    id_documento: str,
    payload: dict[str, Any],
    storage_root: str | Path,
    ip_address: str = "",
) -> tuple[dict[str, Any], int]:
    if not _can(current_user, "fatturazione.scrivi"):
        return {"ok": False, "message": "Permesso fatturazione.scrivi richiesto.", "errors": {"permission": "Operazione non autorizzata."}, "workflow": None}, 403
    signed_b64 = _text(payload.get("signed_base64") or payload.get("firmato_b64") or payload.get("contentBase64"))
    original_name = _safe_file_token(_text(payload.get("fileName") or payload.get("filename")) or f"fattura-{id_documento}.xml")
    if not signed_b64:
        return {"ok": False, "message": "File XML firmato mancante.", "errors": {"signed_base64": "Firma non ricevuta dal Local Signer."}, "workflow": None}, 400
    try:
        signed = base64.b64decode(signed_b64, validate=True)
    except Exception:
        return {"ok": False, "message": "File firmato non valido.", "errors": {"signed_base64": "Contenuto base64 non valido."}, "workflow": None}, 400
    if len(signed) <= 128 or len(signed) > _MAX_SIGNED_XML_BYTES:
        return {"ok": False, "message": "Dimensione XML firmato non valida.", "errors": {"signed_base64": "Controlla il file generato dal Local Signer."}, "workflow": None}, 400
    try:
        manager = get_fatturazione()
        parcella = manager.get(id_documento)
        if not parcella:
            raise KeyError(id_documento)
        root = _safe_storage_root(Path(storage_root) / _safe_file_token(id_documento, "fattura"))
        signed_name = original_name if original_name.lower().endswith(".p7m") else f"{original_name}.p7m"
        stored = _write_bytes(root, signed_name, signed)
        workflow = _workflow_data(parcella)
        workflow["signed_xml"] = {
            **stored,
            "originalFileName": original_name,
            "signedBy": _text(payload.get("intestatario"), limit=160),
            "certificateExpires": _text(payload.get("scadenza"), limit=40),
            "localSigner": True,
        }
        updated = manager.aggiorna(
            id_documento,
            dati_personalizzati=_set_workflow_data(parcella, workflow),
            sdi_stato=_text(getattr(parcella, "sdi_stato", "")) or "PREPARATA",
            sdi_note=_text(getattr(parcella, "sdi_note", "")) or "XML FatturaPA firmato digitalmente con Local Signer.",
        )
    except KeyError:
        return {"ok": False, "message": "Documento non trovato.", "errors": {"id_documento": "Identificativo non valido."}, "workflow": None}, 404
    except ValueError as exc:
        return {"ok": False, "message": "Salvataggio firma non completato.", "errors": {"storage": _text(exc)}, "workflow": None}, 400
    _audit(get_utenti, current_user, "fatturazione.xml_firmato", id_documento, ip_address)
    return {"ok": True, "message": "XML firmato salvato nella fattura.", "errors": {}, "item": _status_result(updated), "workflow": _workflow_payload(updated)}, 200


def prepare_react_fatturazione_sdi_pec(
    *,
    get_fatturazione: Callable[[], Any],
    current_user: Any,
    id_documento: str,
    storage_root: str | Path,
    pec_cfg: Any,
    sdi_cfg: Any,
) -> tuple[dict[str, Any], int]:
    if not _can(current_user, "fatturazione.leggi"):
        return {"ok": False, "message": "Permesso fatturazione.leggi richiesto.", "errors": {"permission": "Operazione non autorizzata."}}, 403
    try:
        parcella = get_fatturazione().get(id_documento)
    except Exception:
        parcella = None
    if not parcella:
        return {"ok": False, "message": "Documento non trovato.", "errors": {"id_documento": "Identificativo non valido."}}, 404
    if _is_proforma(parcella):
        return {
            "ok": False,
            "message": "Conferma la proforma prima dell’invio al Sistema di Interscambio.",
            "errors": {"proforma": "La proforma non è una fattura emessa."},
        }, 409
    destinatario = _text(getattr(sdi_cfg, "pec_notifiche", ""))
    if not destinatario:
        return {"ok": False, "message": "PEC per notifiche SdI non configurata.", "errors": {"pec_notifiche": "Compila la PEC per notifiche SdI in Impostazioni > Canali SdI."}}, 400
    signed_xml = _workflow_data(parcella).get("signed_xml")
    if not isinstance(signed_xml, dict):
        return {"ok": False, "message": "Firma XML richiesta prima della PEC SdI.", "errors": {"signed_xml": "Firma l'XML FatturaPA con Local Signer."}}, 400
    try:
        root = _safe_storage_root(Path(storage_root) / _safe_file_token(id_documento, "fattura"))
        signed_path = _stored_file(root, signed_xml)
    except ValueError as exc:
        return {"ok": False, "message": "XML firmato non disponibile.", "errors": {"signed_xml": _text(exc)}}, 400
    numero = _text(getattr(parcella, "numero", "")) or id_documento
    oggetto = f"Invio FatturaPA {numero} a Sistema di Interscambio"
    corpo = (
        "Si trasmette in allegato il file XML FatturaPA firmato digitalmente per l'invio al Sistema di Interscambio.\n\n"
        f"Documento IUSENTRA: {numero}\n"
        "Invio predisposto da IUSENTRA e completato dal PC locale tramite Local Signer."
    )
    local_pec = _local_pec_payload(
        pec_cfg=pec_cfg,
        destinatario=destinatario,
        oggetto=oggetto,
        corpo=corpo,
        attachments=[_attachment_from_path(signed_path, filename=_text(signed_xml.get("fileName")) or signed_path.name)],
    )
    return {
        "ok": True,
        "message": "PEC SdI pronta per controllo e invio dal PC locale.",
        "draft": {"to": destinatario, "subject": oggetto, "body": corpo, "attachments": [local_pec["payload"]["attachments"][0]]},
        "localPec": local_pec,
        "errors": {},
    }, 200


def confirm_react_fatturazione_sdi_sent(
    *,
    get_fatturazione: Callable[[], Any],
    get_utenti: Callable[[], Any],
    current_user: Any,
    id_documento: str,
    payload: dict[str, Any],
    ip_address: str = "",
) -> tuple[dict[str, Any], int]:
    if not _can(current_user, "fatturazione.scrivi"):
        return {"ok": False, "message": "Permesso fatturazione.scrivi richiesto.", "errors": {"permission": "Operazione non autorizzata."}, "item": None}, 403
    message_id = _text(payload.get("message_id") or payload.get("messageId"), limit=240)
    if not message_id:
        return {"ok": False, "message": "Message-ID PEC mancante.", "errors": {"message_id": "Conferma Local Signer incompleta."}, "item": None}, 400
    try:
        manager = get_fatturazione()
        parcella = manager.get(id_documento)
        if not parcella:
            raise KeyError(id_documento)
        sent_at = _rome_now()
        workflow = _workflow_data(parcella)
        workflow["sdi_send"] = {
            "sentAt": sent_at,
            "messageId": message_id,
            "recipient": _text(payload.get("destinatario") or payload.get("to"), limit=240),
            "subject": _text(payload.get("oggetto") or payload.get("subject"), limit=240),
            "channel": "PEC locale tramite Local Signer",
        }
        updated = manager.aggiorna(
            id_documento,
            dati_personalizzati=_set_workflow_data(parcella, workflow),
            sdi_stato="INVIATA",
            sdi_canale="PEC locale tramite Local Signer",
            sdi_data_invio=sent_at,
            sdi_ricevuta=message_id,
            sdi_note="PEC SdI inviata dal PC locale; attendere e registrare la ricevuta SdI.",
        )
    except KeyError:
        return {"ok": False, "message": "Documento non trovato.", "errors": {"id_documento": "Identificativo non valido."}, "item": None}, 404
    _audit(get_utenti, current_user, "fatturazione.sdi_pec_inviata", id_documento, ip_address)
    return {"ok": True, "message": "Invio PEC SdI registrato sulla fattura.", "errors": {}, "item": _status_result(updated), "workflow": _workflow_payload(updated)}, 200


def record_react_fatturazione_sdi_outcome(
    *,
    get_fatturazione: Callable[[], Any],
    get_utenti: Callable[[], Any],
    current_user: Any,
    id_documento: str,
    payload: dict[str, Any],
    ip_address: str = "",
) -> tuple[dict[str, Any], int]:
    if not _can(current_user, "fatturazione.scrivi"):
        return {"ok": False, "message": "Permesso fatturazione.scrivi richiesto.", "errors": {"permission": "Operazione non autorizzata."}, "item": None}, 403
    unknown = {key for key in payload if key not in _ALLOWED_SDI_OUTCOME_FIELDS}
    errors: dict[str, str] = {}
    if unknown:
        errors["payload"] = "Campi non consentiti: " + ", ".join(sorted(unknown))
    status = _text(payload.get("sdi_stato"), limit=40).upper()
    if status not in _SDI_OUTCOME_STATUSES:
        errors["sdi_stato"] = "Seleziona un esito SdI valido."
    if errors:
        return {"ok": False, "message": "Esito SdI non registrato.", "errors": errors, "item": None}, 400
    try:
        manager = get_fatturazione()
        parcella = manager.get(id_documento)
        if not parcella:
            raise KeyError(id_documento)
        if _is_proforma(parcella):
            return {"ok": False, "message": "Conferma la proforma prima di registrare un esito SdI.",
                    "errors": {"sdi": "Esito disponibile per una fattura."}, "item": None}, 409
        revisione = _text(payload.get("expected_revision"))
        if revisione and revisione != parcella_revision(parcella):
            raise ParcellaConcurrentUpdate("La fattura è cambiata. Riapri la scheda prima di registrare l’esito.")
        esito = {
            "status": status,
            "identifier": _text(payload.get("sdi_identificativo"), limit=120) or _text(getattr(parcella, "sdi_identificativo", "")),
            "recorded_at": _text(payload.get("sdi_data_esito"), limit=40) or _rome_now(),
            "receipt": _text(payload.get("sdi_ricevuta"), limit=240) or _text(getattr(parcella, "sdi_ricevuta", "")),
        }
        workflow = {**_workflow_data(parcella), "sdi_manual_outcome": esito}
        updated = manager.aggiorna(
            id_documento,
            sdi_stato=status,
            sdi_identificativo=esito["identifier"],
            sdi_data_esito=esito["recorded_at"],
            sdi_ricevuta=esito["receipt"],
            sdi_note=_text(payload.get("sdi_note"), limit=500),
            dati_personalizzati=_set_workflow_data(parcella, workflow),
            **({"expected_revision": revisione} if revisione and getattr(manager, "_studio_db", None) is not None else {}),
        )
    except ParcellaConcurrentUpdate as exc:
        return {"ok": False, "message": str(exc), "errors": {"revision": str(exc)}, "item": None}, 409
    except KeyError:
        return {"ok": False, "message": "Documento non trovato.", "errors": {"id_documento": "Identificativo non valido."}, "item": None}, 404
    _audit(get_utenti, current_user, "fatturazione.sdi_esito", id_documento, ip_address)
    return {"ok": True, "message": "Esito SdI registrato sulla fattura.", "errors": {}, "item": _status_result(updated), "workflow": _workflow_payload(updated)}, 200


def prepare_react_fatturazione_commercialista(
    *,
    get_fatturazione: Callable[[], Any],
    get_clienti: Callable[[], Any],
    get_fascicoli: Callable[[], Any],
    current_user: Any,
    id_documento: str,
    payload: dict[str, Any],
    storage_root: str | Path,
    pec_cfg: Any,
    sdi_cfg: Any,
    config: dict[str, Any],
) -> tuple[dict[str, Any], int]:
    if not _can(current_user, "fatturazione.leggi"):
        return {"ok": False, "message": "Permesso fatturazione.leggi richiesto.", "errors": {"permission": "Operazione non autorizzata."}}, 403
    channel = _text(payload.get("channel") or payload.get("canale") or "ordinaria").lower()
    attachment_mode = _text(payload.get("attachments") or payload.get("allegati") or "pdf").lower()
    errors: dict[str, str] = {}
    if channel not in _ALLOWED_COMMERCIALISTA_CHANNELS:
        errors["channel"] = "Scegli email ordinaria o PEC."
    if attachment_mode not in _ALLOWED_COMMERCIALISTA_ATTACHMENTS:
        errors["attachments"] = "Scegli PDF oppure PDF più XML firmato."
    email_commercialista = _text(getattr(sdi_cfg, "email_commercialista", ""))
    pec_commercialista = _text(getattr(sdi_cfg, "pec_commercialista", "")) or email_commercialista
    destinatario = pec_commercialista if channel == "pec" else email_commercialista
    if not destinatario:
        if channel == "pec":
            errors["pec_commercialista"] = "Compila la PEC commercialista in Impostazioni > Canali SdI."
        else:
            errors["email_commercialista"] = "Compila l'email commercialista in Impostazioni > Canali SdI."
    if errors:
        return {"ok": False, "message": "Bozza commercialista non preparata.", "errors": errors}, 400
    try:
        manager = get_fatturazione()
        parcella = manager.get(id_documento)
    except Exception:
        parcella = None
    if not parcella:
        return {"ok": False, "message": "Documento non trovato.", "errors": {"id_documento": "Identificativo non valido."}}, 404
    clienti = {_text(getattr(item, "id", "")): item for item in _safe_all(get_clienti, "tutti")}
    fascicoli = {_text(getattr(item, "id", "")): item for item in _safe_all(get_fascicoli, "tutti")}
    cliente = clienti.get(_text(getattr(parcella, "id_cliente", "")))
    fascicolo = fascicoli.get(_text(getattr(parcella, "id_fascicolo", "")))
    try:
        root = _safe_storage_root(Path(storage_root) / _safe_file_token(id_documento, "fattura"))
        pdf, pdf_name = _pdf_bytes(parcella, cliente, fascicolo, config)
        pdf_meta = _write_bytes(root, pdf_name, pdf)
        attachment_paths = [_stored_file(root, pdf_meta)]
        if attachment_mode == "pdf_xml_firmato":
            signed_xml = _workflow_data(parcella).get("signed_xml")
            if not isinstance(signed_xml, dict):
                return {"ok": False, "message": "XML firmato richiesto per allegarlo al commercialista.", "errors": {"signed_xml": "Firma prima l'XML FatturaPA."}}, 400
            attachment_paths.append(_stored_file(root, signed_xml))
    except ValueError as exc:
        return {"ok": False, "message": "Allegati commercialista non disponibili.", "errors": {"attachments": _text(exc)}}, 400
    numero = _text(getattr(parcella, "numero", "")) or id_documento
    subject = f"Fattura {numero} - documenti per contabilità"
    body = (
        "Gentile Commercialista,\n\n"
        "trasmetto in allegato la documentazione della fattura indicata in oggetto.\n\n"
        f"Cliente: {_client_label(cliente)}\n"
        f"Numero documento: {numero}\n"
        f"Importo: {_money(getattr(parcella, 'totale', 0))}\n\n"
        "Cordiali saluti."
    )
    attachments = [_attachment_from_path(path) for path in attachment_paths]
    response = {
        "ok": True,
        "message": "Bozza commercialista pronta.",
        "draft": {
            "channel": channel,
            "to": destinatario,
            "subject": subject,
            "body": body,
            "attachments": attachments,
            "attachmentMode": attachment_mode,
        },
        "errors": {},
    }
    if channel == "pec":
        response["localPec"] = _local_pec_payload(
            pec_cfg=pec_cfg,
            destinatario=destinatario,
            oggetto=subject,
            corpo=body,
            attachments=attachments,
        )
    return response, 200


def send_react_fatturazione_commercialista_email(
    *,
    get_fatturazione: Callable[[], Any],
    get_utenti: Callable[[], Any],
    current_user: Any,
    id_documento: str,
    payload: dict[str, Any],
    attachment_root: str | Path,
    smtp_cfg: Any,
    studio_name: str,
    messages_db_path: str,
    ip_address: str = "",
) -> tuple[dict[str, Any], int]:
    if not _can(current_user, "fatturazione.scrivi"):
        return {"ok": False, "message": "Permesso fatturazione.scrivi richiesto.", "errors": {"permission": "Operazione non autorizzata."}}, 403
    destinatario = _text(payload.get("to") or payload.get("destinatario"), limit=240)
    subject = _text(payload.get("subject") or payload.get("oggetto"), limit=240)
    body = _text(payload.get("body") or payload.get("corpo"), limit=4000)
    raw_attachments = payload.get("attachmentFiles")
    if not isinstance(raw_attachments, list):
        raw_attachments = []
    if not destinatario or not subject:
        return {"ok": False, "message": "Destinatario e oggetto sono obbligatori.", "errors": {"draft": "Completa la bozza commercialista."}}, 400
    try:
        root = _safe_storage_root(Path(attachment_root) / _safe_file_token(id_documento, "fattura"))
        attachment_paths = [
            str(_stored_file(root, {"storageFile": _safe_file_token(_text(item))}))
            for item in raw_attachments
            if _text(item)
        ]
        from pct.messaggi import ConfigEmail, ConfigMessaggistica, GestioneMessaggi, StatoMessaggio

        config = ConfigMessaggistica(
            email=ConfigEmail(
                smtp_host=_text(getattr(smtp_cfg, "host", "")),
                smtp_port=int(getattr(smtp_cfg, "port", 587) or 587),
                username=_text(getattr(smtp_cfg, "username", "")),
                password=_text(getattr(smtp_cfg, "password", "")),
                use_tls=bool(getattr(smtp_cfg, "use_tls", True)),
                mittente_email=_text(getattr(smtp_cfg, "from_address", "")),
                mittente_nome=_text(getattr(smtp_cfg, "from_name", "")) or studio_name or "Studio Legale",
            )
        )
        messaggi = GestioneMessaggi(config=config, db_path=messages_db_path)
        msg = messaggi.invia_email(
            destinatario=destinatario,
            oggetto=subject,
            corpo_testo=body,
            allegati=attachment_paths,
            id_fascicolo=_text(getattr(get_fatturazione().get(id_documento), "id_fascicolo", "")),
        )
        if getattr(msg, "stato", None) == StatoMessaggio.FALLITO:
            return {"ok": False, "message": _text(getattr(msg, "errore", "")) or "Invio email commercialista non completato.", "errors": {"smtp": "Controlla impostazioni Email SMTP."}}, 400
    except ValueError as exc:
        return {"ok": False, "message": "Allegati commercialista non disponibili.", "errors": {"attachments": _text(exc)}}, 400
    except Exception as exc:
        return {"ok": False, "message": "Invio email commercialista non disponibile.", "errors": {"server": type(exc).__name__}}, 500
    try:
        manager = get_fatturazione()
        parcella = manager.get(id_documento)
        if parcella:
            workflow = _workflow_data(parcella)
            workflow["commercialista"] = {
                "sentAt": _rome_now(),
                "channel": "ordinaria",
                "messageId": _text(getattr(msg, "sid_esterno", "")),
                "recipient": destinatario,
                "attachments": [Path(path).name for path in attachment_paths],
            }
            manager.aggiorna(id_documento, dati_personalizzati=_set_workflow_data(parcella, workflow))
    except Exception:
        pass
    _audit(get_utenti, current_user, "fatturazione.commercialista_email", id_documento, ip_address)
    return {"ok": True, "message": "Email al commercialista inviata e registrata.", "errors": {}, "messageId": _text(getattr(msg, "sid_esterno", ""))}, 200


def confirm_react_fatturazione_commercialista_pec(
    *,
    get_fatturazione: Callable[[], Any],
    get_utenti: Callable[[], Any],
    current_user: Any,
    id_documento: str,
    payload: dict[str, Any],
    ip_address: str = "",
) -> tuple[dict[str, Any], int]:
    if not _can(current_user, "fatturazione.scrivi"):
        return {"ok": False, "message": "Permesso fatturazione.scrivi richiesto.", "errors": {"permission": "Operazione non autorizzata."}}, 403
    message_id = _text(payload.get("message_id") or payload.get("messageId"), limit=240)
    if not message_id:
        return {"ok": False, "message": "Message-ID PEC mancante.", "errors": {"message_id": "Conferma Local Signer incompleta."}}, 400
    try:
        manager = get_fatturazione()
        parcella = manager.get(id_documento)
        if not parcella:
            raise KeyError(id_documento)
        workflow = _workflow_data(parcella)
        workflow["commercialista"] = {
            "sentAt": _rome_now(),
            "channel": "pec",
            "messageId": message_id,
            "recipient": _text(payload.get("destinatario") or payload.get("to"), limit=240),
            "subject": _text(payload.get("oggetto") or payload.get("subject"), limit=240),
        }
        manager.aggiorna(id_documento, dati_personalizzati=_set_workflow_data(parcella, workflow))
    except KeyError:
        return {"ok": False, "message": "Documento non trovato.", "errors": {"id_documento": "Identificativo non valido."}}, 404
    _audit(get_utenti, current_user, "fatturazione.commercialista_pec", id_documento, ip_address)
    return {"ok": True, "message": "PEC al commercialista registrata sulla fattura.", "errors": {}, "messageId": message_id}, 200


def update_react_fatturazione_status(
    *,
    get_fatturazione: Callable[[], Any],
    get_utenti: Callable[[], Any],
    current_user: Any,
    id_documento: str,
    payload: dict[str, Any],
    ip_address: str = "",
    get_fascicoli: Callable[[], Any] | None = None,
) -> tuple[dict[str, Any], int]:
    from pct.fatturazione_sql_commands import ParcellaPaymentRequiresReceipt
    if not _can(current_user, "fatturazione.scrivi"):
        return {"ok": False, "message": "Permesso fatturazione.scrivi richiesto.", "errors": {"permission": "Operazione non autorizzata."}, "item": None}, 403
    errors = _safe_payload_fields(payload)
    try:
        status = StatoParcella(_text(payload.get("stato")).upper())
    except ValueError:
        errors["stato"] = "Stato documento non valido."
        status = StatoParcella.BOZZA
    if errors:
        return {"ok": False, "message": "Controlla i campi evidenziati.", "errors": errors, "item": None}, 400
    try:
        manager = get_fatturazione()
        current = manager.get(id_documento)
        if not current:
            raise KeyError(id_documento)
        sql_storage = getattr(manager, "_studio_db", None) is not None
        revisione_indicata = _text(payload.get("expected_revision"))
        if revisione_indicata and revisione_indicata != parcella_revision(current):
            raise ParcellaConcurrentUpdate("La revisione indicata non coincide con quella corrente.")
        expected_revision = (revisione_indicata or parcella_revision(current)) if sql_storage else None
        confirms_proforma = payload.get("confermaProforma") is True or payload.get("conferma_proforma") is True
        if status == StatoParcella.EMESSA and _is_proforma(current) and not confirms_proforma:
            return {
                "ok": False,
                "message": "Conferma la proforma prima di emettere la fattura.",
                "errors": {"confermaProforma": "Conferma esplicita richiesta."},
                "item": _status_result(current),
            }, 409
        if status == StatoParcella.PAGATA and _text(getattr(current, "id_fascicolo", "")) and callable(get_fascicoli):
            from web.services.fascicolo_bonifico_ricevuto import METODO_BONIFICO, registra_bonifico_ricevuto

            result, result_status = registra_bonifico_ricevuto(
                get_fascicoli=get_fascicoli, get_fatturazione=get_fatturazione,
                id_fasc=_text(current.id_fascicolo),
                payload={**({"parcella_revision": expected_revision} if expected_revision else {}), "parcella_id": id_documento, "importo": float(current.netto_a_pagare),
                         "data_pagamento": _text(payload.get("data_pagamento")), "note": _text(payload.get("note"))},
                actor=_text(getattr(current_user, "nome_completo", "") or getattr(current_user, "username", "") or getattr(current_user, "id", "")) or "Operatore",
                metodo_pagamento=_text(payload.get("metodo_pagamento")) or _text(getattr(current, "metodo_pagamento", "")) or METODO_BONIFICO,
            )
            if result_status >= 400:
                return {**result, "item": _status_result(get_fatturazione().get(id_documento))}, result_status
            item = get_fatturazione().get(id_documento)
        else:
            manager.cambia_stato(
                id_documento,
                status,
                data_pagamento=_text(payload.get("data_pagamento")) or None,
                metodo_pagamento=_text(payload.get("metodo_pagamento")) or None,
                **({"expected_revision": expected_revision} if expected_revision else {}),
            )
            item = manager.get(id_documento)
    except ParcellaPaymentRequiresReceipt as exc:
        return {"ok": False, "message": str(exc), "errors": {"incassi": str(exc)},
                "item": None, "code": "receipt_required"}, 409
    except ParcellaConcurrentUpdate as exc:
        return {"ok": False, "message": "Modifica concorrente. Riapri il documento aggiornato.",
                "errors": {"revision": str(exc)}, "item": None, "conflict": True}, 409
    except KeyError:
        return {"ok": False, "message": "Documento non trovato.", "errors": {"id_documento": "Identificativo non valido."}, "item": None}, 404
    _audit(get_utenti, current_user, "fatturazione.stato", id_documento, ip_address)
    return {"ok": True, "message": "Stato documento aggiornato.", "errors": {}, "item": _status_result(item)}, 200


def cancel_react_fatturazione_document(
    *,
    get_fatturazione: Callable[[], Any],
    get_utenti: Callable[[], Any],
    current_user: Any,
    id_documento: str,
    payload: dict[str, Any],
    ip_address: str = "",
) -> tuple[dict[str, Any], int]:
    payload = dict(payload)
    payload["stato"] = StatoParcella.ANNULLATA.value
    return update_react_fatturazione_status(
        get_fatturazione=get_fatturazione,
        get_utenti=get_utenti,
        current_user=current_user,
        id_documento=id_documento,
        payload=payload,
        ip_address=ip_address,
    )


def mark_react_fatturazione_paid(
    *,
    get_fatturazione: Callable[[], Any],
    get_utenti: Callable[[], Any],
    current_user: Any,
    id_documento: str,
    payload: dict[str, Any],
    ip_address: str = "",
    get_fascicoli: Callable[[], Any] | None = None,
) -> tuple[dict[str, Any], int]:
    payload = dict(payload)
    payload["stato"] = StatoParcella.PAGATA.value
    return update_react_fatturazione_status(
        get_fatturazione=get_fatturazione,
        get_fascicoli=get_fascicoli,
        get_utenti=get_utenti,
        current_user=current_user,
        id_documento=id_documento,
        payload=payload,
        ip_address=ip_address,
    )
