"""Stato del singolo tentativo, con discordanza esplicita e audit conservato."""
from __future__ import annotations

from datetime import datetime

from .models import ReceiptKind, canonical_json, canonical_timestamp, json_load, sanitize_operational_error


class TentativoSuperato(RuntimeError):
    """Una ricevuta non può mutare il nuovo invio del destinatario."""


def message_key(value):
    return str(value or "").strip("<> ")


def _conflict(values):
    values.update(delivery_status="failed", failure_attribution="uncertain",
                  failure_reason="ricevute_discordanti: RdAC e avviso definitivo dello stesso invio.")
    return values


def next_event(current, *, kind, message_id, original_message_id, failure_reason,
               failure_attribution, evidence, occurred_at):
    values = {}
    metadata = json_load(current.get("evidence_json"), default={})
    if not isinstance(metadata, dict):
        metadata = {}
    stored = message_key(current.get("sent_message_id"))
    original = message_key(original_message_id)
    if kind != ReceiptKind.SENT and original and original != stored:
        raise TentativoSuperato("La ricevuta appartiene a un tentativo non corrente")
    if kind == ReceiptKind.SENT:
        replacement = stored and stored != message_key(message_id)
        previous_time = metadata.get("sent_occurred_at")
        if replacement and previous_time and datetime.fromisoformat(canonical_timestamp(occurred_at)) < datetime.fromisoformat(canonical_timestamp(previous_time)):
            raise TentativoSuperato("L'invio precedente non può sostituire quello corrente")
        if replacement:
            previous = {key: current.get(key) for key in (
                "sent_message_id", "rac_message_id", "rdac_message_id", "failure_message_id",
                "send_status", "rac_status", "delivery_status", "failure_reason", "failure_attribution")}
            metadata = {"previous_attempt": previous}
            values.update(rac_status="pending", delivery_status="pending", rac_message_id="",
                          rdac_message_id="", failure_message_id="", failure_reason="", failure_attribution="")
        if not stored or replacement:
            metadata.update(dict(evidence or {}))
            metadata["sent_occurred_at"] = canonical_timestamp(occurred_at)
        values.update(send_status="sent", sent_message_id=message_id,
                      evidence_json=canonical_json(metadata))
    elif kind == ReceiptKind.RAC:
        values.update(rac_status="received", rac_message_id=message_id)
    elif kind == ReceiptKind.RDAC:
        values.update(delivery_status="delivered", rdac_message_id=message_id)
        if current.get("delivery_status") == "failed" or current.get("failure_message_id"):
            _conflict(values)
    elif kind == ReceiptKind.FAILURE:
        values.update(delivery_status="failed", failure_message_id=message_id,
                      failure_reason=sanitize_operational_error(failure_reason),
                      failure_attribution=failure_attribution)
        if current.get("delivery_status") == "delivered" or current.get("rdac_message_id"):
            _conflict(values)
    return values


def saved_event(current, event):
    original = str(event["original_message_id"])
    if current.get("sent_message_id") and message_key(current["sent_message_id"]) != message_key(original):
        raise TentativoSuperato("Il destinatario ha già un altro invio corrente")
    delivery, rac = event["delivery"], event["rac"]
    state = event["state"]
    metadata = json_load(current.get("evidence_json"), default={})
    metadata = dict(metadata) if isinstance(metadata, dict) else {}
    metadata["saved_proof"] = {
        "attempt": original, "source_fingerprint": event.get("source_fingerprint", ""),
        "act_hashes": event["act_hashes"], "rac": rac, "delivery": delivery,
    }
    values = {"send_status": "sent", "sent_message_id": original, "rac_status": "received",
              "evidence_json": canonical_json(metadata)}
    if rac.get("ricevuta_message_id"):
        values["rac_message_id"] = str(rac["ricevuta_message_id"])
    if state == "consegnato":
        values["delivery_status"] = "delivered"
        if delivery.get("ricevuta_message_id"):
            values["rdac_message_id"] = str(delivery["ricevuta_message_id"])
        if current.get("delivery_status") == "failed" or current.get("failure_message_id"):
            _conflict(values)
    else:
        values.update(delivery_status="failed", failure_attribution="uncertain",
                      failure_reason=sanitize_operational_error(delivery.get("motivo")))
        receipts = delivery.get("ricevute") or []
        for receipt in receipts:
            field = ("failure_message_id" if receipt.get("tipo") in {"errore-consegna", "non-accettazione"}
                     else "rdac_message_id" if receipt.get("tipo") == "avvenuta-consegna" else "")
            if field and receipt.get("ricevuta_message_id"):
                values[field] = str(receipt["ricevuta_message_id"])
        if state == "discordante" or current.get("delivery_status") == "delivered" or current.get("rdac_message_id"):
            _conflict(values)
    return values
