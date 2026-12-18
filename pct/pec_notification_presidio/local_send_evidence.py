"""Riscontro delle osservazioni SMTP locali: non sono ricevute PEC certificate."""
from __future__ import annotations

from datetime import datetime, timezone
from collections import Counter

from .local_send_contract import SnapshotError, addresses, digest, pec, require_digest, text


def observed_at(value):
    raw = text(value)
    if not raw or "T" not in raw:
        raise SnapshotError("Istante osservato dell'invio mancante.")
    try:
        instant = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise SnapshotError("Istante osservato dell'invio non valido.") from exc
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise SnapshotError("L'istante dell'invio deve indicare il fuso orario.")
    return instant.astimezone(timezone.utc).isoformat()


def _attachment_key(item, *, public=False):
    if not isinstance(item, dict):
        raise SnapshotError("Prova dell'allegato non valida.")
    size = item.get("sizeBytes" if public else "size_bytes")
    if isinstance(size, bool) or not isinstance(size, int) or size < 0:
        raise SnapshotError("Dimensione dell'allegato non valida.")
    return (text(item.get("filename")), require_digest(item.get("sha256")), size,
            text(item.get("mimeType" if public else "mime_type")).casefold())


def validate_results(context, *, plan_id, plan_sha256, notification_id, results):
    manifest = context["snapshotManifest"]
    if text(notification_id) != manifest["notificationId"]:
        raise SnapshotError("La conferma appartiene a un'altra notifica.")
    planned = {row["localMessageId"]: row for row in manifest["messages"]}
    if not isinstance(results, list) or not results:
        raise SnapshotError("Mancano le osservazioni di invio da acquisire.")
    validated = []
    seen = set()
    for result in results:
        if not isinstance(result, dict):
            raise SnapshotError("Conferma del messaggio non valida.")
        local_id = text(result.get("localMessageId"))
        if local_id not in planned or local_id in seen:
            raise SnapshotError("Messaggio locale estraneo al piano o duplicato.")
        seen.add(local_id)
        expected = planned[local_id]
        proof = result.get("sendEvidence")
        if not isinstance(proof, dict):
            raise SnapshotError("Prova dei byte inviati mancante: acquisire l'invio senza ripeterlo.")
        expected_keys = {"schemaVersion": 1, "planId": plan_id,
                         "planSha256": plan_sha256, "localMessageId": local_id,
                         "notificationId": notification_id,
                         "timestampSource": "local_signer_smtp_ack"}
        for key, value in expected_keys.items():
            if proof.get(key) != value or (key == "schemaVersion" and isinstance(proof.get(key), bool)):
                raise SnapshotError("L'osservazione SMTP non coincide con il piano preparato.")
        message_id = text(result.get("messageId"))
        if (not message_id or len(message_id) > 998 or
                any(c.isspace() for c in message_id) or
                not message_id.startswith("<") or not message_id.endswith(">") or
                "@" not in message_id):
            raise SnapshotError("Message-ID mancante o non valido per l'invio.")
        if text(proof.get("messageId")) != message_id:
            raise SnapshotError("Il Message-ID non coincide con l'osservazione SMTP.")
        stamp = observed_at(result.get("sentAt"))
        if stamp != observed_at(proof.get("observedAt")):
            raise SnapshotError("Gli istanti dell'osservazione SMTP non coincidono.")
        if pec(proof.get("senderPec")) != expected["senderPec"]:
            raise SnapshotError("Il mittente SMTP non coincide con il piano.")
        accepted = addresses(proof.get("recipientPecs"))
        if not set(accepted).issubset(expected["recipientPecs"]):
            raise SnapshotError("Destinatario SMTP estraneo al piano.")
        attachments = proof.get("attachments")
        if not isinstance(attachments, list) or Counter(
                _attachment_key(a, public=True) for a in attachments) != Counter(
                _attachment_key(a) for a in expected["attachments"]):
            raise SnapshotError("I byte inviati non coincidono con gli originali congelati.")
        # Identità, CF e ruolo provengono dal piano del server, mai dalla conferma del client.
        recipients = [expected["recipients"][address] for address in accepted]
        source_message = next(message for message in context["localMessages"]
                              if text(message.get("id") or message.get("messageId")) == local_id)
        validated.append({
            "to": ", ".join(accepted), "subject": text(source_message.get("payload", {}).get("subject")),
            "localMessageId": local_id, "messageId": message_id, "sentAt": stamp,
            "recipients": recipients, "recipient": recipients[0],
            "acceptedRecipientPecs": sorted(accepted),
            "partial": set(accepted) != set(expected["recipientPecs"]),
            "timestampSource": "local_signer_smtp_ack",
            "sendEvidence": {
                **expected_keys, "messageId": message_id, "senderPec": expected["senderPec"],
                "observedAt": stamp, "recipientPecs": sorted(accepted),
                "attachments": [{"filename": filename, "sha256": content_hash,
                                 "sizeBytes": size, "mimeType": mime_type}
                                for filename, content_hash, size, mime_type in
                                sorted(_attachment_key(a, public=True) for a in attachments)],
            },
        })
    return sorted(validated, key=lambda row: row["localMessageId"])


def result_fingerprint(results):
    return digest(sorted(results, key=lambda row: row["localMessageId"]))
