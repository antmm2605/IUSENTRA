"""Campi correlati delle prove di notifica già conservate: nessuna lettura di documenti."""
from __future__ import annotations

import re
from typing import Any


def clean_text(value: Any, limit: int = 0) -> str:
    text = " ".join(str(value or "").replace("\x00", " ").split())
    return text[:limit - 1].rstrip() + "…" if limit and len(text) > limit else text


nested_containers = ("notification", "notifica", "correlation", "receipt", "evidence")

def _marker_payload(item: dict[str, Any]) -> dict[str, Any]:
    raw = "\n".join(
        clean_text(item.get(key), 1200)
        for key in ("note", "descrizione", "titolo", "email_oggetto", "nome", "nome_originale")
        if item.get(key)
    )
    if not raw:
        return {}
    payload: dict[str, Any] = {}
    marker_map = {
        "notification_id": (
            r"\bnotification_id\s*:\s*([^\r\n]+)",
            r"\bnotifica_id\s*:\s*([^\r\n]+)",
            r"\[Notifica_ID:([^\]]+)\]",
        ),
        "sent_message_id": (
            r"\bsent_message_id\s*:\s*([^\r\n]+)",
            r"\bmessage_id_originario\s*:\s*([^\r\n]+)",
            r"\boriginal_message_id\s*:\s*([^\r\n]+)",
        ),
        "recipient_pec": (
            r"\brecipient_pec\s*:\s*([^\r\n]+)",
            r"\bdestinatario_pec\s*:\s*([^\r\n]+)",
        ),
        "receipt_kind": (
            r"\breceipt_kind\s*:\s*([^\r\n]+)",
            r"\btipo_ricevuta\s*:\s*([^\r\n]+)",
        ),
    }
    for key, patterns in marker_map.items():
        for pattern in patterns:
            match = re.search(pattern, raw, flags=re.I)
            if match:
                payload[key] = clean_text(match.group(1), 240)
                break
    lowered = raw.casefold()
    if any(
        token in lowered
        for token in ("avviso di mancata consegna:", "mancata_consegna", "avviso di non accettazione:",
                      "non_accettazione", "non-accettazione", "errore-consegna", "errore_consegna")
    ):
        payload.setdefault("receipt_kind", "MANCATA_CONSEGNA")
    elif "consegna:" in lowered or "rdac" in lowered or "ricevuta completa di avvenuta consegna" in lowered:
        payload.setdefault("receipt_kind", "RdAC")
    elif "accettazione:" in lowered or "rac" in lowered or "ricevuta di accettazione" in lowered:
        payload.setdefault("receipt_kind", "RAC")
    if "legge 53/1994" in lowered or "l. 53/1994" in lowered:
        payload.setdefault("legal_basis", "Legge 53/1994")
    return {key: value for key, value in payload.items() if value}

def _values(item: dict[str, Any], *keys: str) -> list[Any]:
    containers = [item]
    containers.extend(
        nested
        for key in nested_containers
        for nested in [item.get(key)]
        if isinstance(nested, dict)
    )
    marker_payload = _marker_payload(item)
    if marker_payload:
        containers.append(marker_payload)
    return [
        value
        for container in containers
        for key in keys
        for value in [container.get(key)]
        if value not in (None, "")
    ]

def _token(value: Any, *, message_id: bool = False) -> str:
    token = clean_text(value, 320)
    return token.strip("<> ") if message_id else token.casefold()

def _first_token(item: dict[str, Any], *keys: str, message_id: bool = False) -> str:
    return next(
        (
            token
            for value in _values(item, *keys)
            for token in [_token(value, message_id=message_id)]
            if token
        ),
        "",
    )

def _stage(item: dict[str, Any]) -> str:
    raw = " ".join(
        _token(value)
        for value in _values(
            item,
            "notification_stage",
            "stage",
            "evidence_role",
            "document_role",
            "receipt_kind",
            "event_type",
            "kind",
            "type",
            "tipo",
            "categoria",
        )
    )
    if any(
        marker in raw
        for marker in ("mancata_consegna", "delivery_failure", "negative_delivery", "failed", "non_accettazione",
                       "non-accettazione", "errore_consegna", "errore-consegna", "rilevazione_virus")
    ):
        return "failure"
    deposit_status = {_token(value) for value in _values(item, "status", "stato", "outcome", "esito")}
    if "proof_deposit_receipt" in raw or "notification_proof_deposited" in raw or (
        "deposito_prova" in raw and deposit_status.intersection({"depositato", "accettato", "esito positivo"})
    ):
        return "proof_deposit"
    if any(marker in raw for marker in ("rdac", "avvenuta_consegna", "delivered_receipt", "delivery_receipt")):
        return "rdac"
    if any(marker in raw for marker in ("rac", "accettazione", "acceptance_receipt")):
        return "rac"
    if any(marker in raw for marker in ("relata", "service_report")):
        return "relata"
    if any(marker in raw for marker in ("notified_act", "atto_notificato", "notification_act")):
        return "act"
    if any(marker in raw for marker in ("sent_notification", "notification_sent", "pec_inviata", "invio_notifica")):
        return "sent"
    return ""

def _correlation_id(item: dict[str, Any]) -> str:
    return _first_token(
        item,
        "notification_id",
        "notifica_id",
        "id_notifica",
        "notification_instance_id",
        "notification_instance_key",
    )

def _sent_message_id(item: dict[str, Any], stage: str) -> str:
    linked = _first_token(
        item,
        "sent_message_id",
        "notification_message_id",
        "original_message_id",
        "linked_message_id",
        "source_sent_message_id",
        message_id=True,
    )
    if linked:
        return linked
    if stage == "sent":
        return _first_token(item, "message_id", "pec_message_id", message_id=True)
    return ""

def _recipient_pec(item: dict[str, Any]) -> str:
    return _first_token(item, "recipient_pec", "destinatario_pec", "pec_destinatario",
                        "pec_address", "recipient_address", "address", "pec").replace(" ", "")


def _recipient_cf(item: dict[str, Any]) -> str:
    return re.sub(r"[^a-z0-9]", "", _first_token(
        item, "recipient_fiscal_id", "destinatario_cf", "codice_fiscale_destinatario",
        "fiscal_id", "codice_fiscale"))


def _recipient_identity(item: dict[str, Any]) -> str:
    address = _recipient_pec(item)
    if "@" in address:
        return f"pec:{address}"
    fiscal_id = _recipient_cf(item)
    if fiscal_id:
        return f"cf:{fiscal_id}"
    explicit = _first_token(item, "recipient_identity_key", "destinatario_identity_key")
    return f"identity:{explicit}" if explicit else ""


def _same_recipient(expected: dict[str, Any], observed: dict[str, Any], *, shared_pec: bool = False) -> bool:
    address, actual = _recipient_pec(expected), _recipient_pec(observed)
    fiscal, actual_fiscal = _recipient_cf(expected), _recipient_cf(observed)
    if fiscal and actual_fiscal and fiscal != actual_fiscal:
        return False
    if address:
        return address == actual and (not shared_pec or bool(fiscal and fiscal == actual_fiscal))
    return bool(fiscal and fiscal == actual_fiscal) or bool(
        _recipient_identity(expected) and _recipient_identity(expected) == _recipient_identity(observed))


def _act_bindings(item: dict[str, Any]) -> set[str]:
    bindings = {
        f"msg:{token}"
        for value in _values(
            item,
            "notified_source_message_id",
            "source_act_message_id",
            "legal_event_message_id",
            "act_source_message_id",
        )
        for token in [_token(value, message_id=True)]
        if token
    }
    bindings.update(
        f"sha256:{token}"
        for value in _values(
            item,
            "notified_document_sha256",
            "act_sha256",
            "document_sha256",
            "content_sha256",
        )
        for token in [_token(value)]
        if re.fullmatch(r"[a-f0-9]{64}", token)
    )
    return bindings

def _has_l53_basis(item: dict[str, Any]) -> bool:
    selected = " ".join(
        _token(value)
        for value in _values(item, "notification_law", "legal_basis", "norma", "legal_regime")
    )
    compact = re.sub(r"\s+", "", selected)
    return bool("l53" in compact or "53/1994" in compact or "legge53" in compact)

