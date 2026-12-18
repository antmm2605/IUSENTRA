"""Contratto immutabile dei byte preparati per una notifica dal PC."""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import re
from email.utils import getaddresses, parseaddr
from typing import Any

MAX_BYTES = 100 * 1024 * 1024
_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_PRIVATE_KEYS = {"password", "pin", "token", "access_token", "refresh_token",
                 "csrf_token", "authorization", "cookie"}


class SnapshotError(ValueError):
    """Errore di contratto; il chiamante non deve ripetere l'invio SMTP."""


class SnapshotNotFound(SnapshotError):
    """Lo snapshot non appartiene al perimetro autorizzato corrente."""


class SnapshotBusy(SnapshotError):
    """La stessa pubblicazione è già in corso; riprovare solo la conferma."""


def text(value: Any) -> str:
    return str(value or "").strip()


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                      allow_nan=False)


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def require_digest(value: Any) -> str:
    result = text(value)
    if not _DIGEST.fullmatch(result):
        raise SnapshotError("Impronta dello snapshot non valida.")
    return result


def pec(value: Any) -> str:
    raw = text(value)
    name, address = parseaddr(raw)
    if name or address != raw or raw.count("@") != 1 or any(c.isspace() for c in raw):
        raise SnapshotError("Indirizzo PEC non valido nel piano.")
    return raw.casefold()


def addresses(value: Any, *, comments: bool = False) -> list[str]:
    source = value.replace(";", ",").split(",") if isinstance(value, str) else value
    if comments:
        raw = [value] if isinstance(value, str) else value
        if (not isinstance(raw, (list, tuple)) or not all(isinstance(item, str) for item in raw)
                or any("\r" in item or "\n" in item for item in raw)):
            raise SnapshotError("Header dei destinatari non valido.")
        source = [address for _, address in getaddresses(raw)]
    if not isinstance(source, (list, tuple)):
        raise SnapshotError("Destinatari del piano mancanti.")
    result = [pec(item) for item in source if text(item)]
    if not result or len(result) != len(set(result)):
        raise SnapshotError("Destinatari del piano mancanti o duplicati.")
    return result


def safe_json(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): safe_json(v) for k, v in value.items()
                if str(k).casefold() not in _PRIVATE_KEYS and k != "content_base64"}
    if isinstance(value, (list, tuple)):
        return [safe_json(item) for item in value]
    return copy.deepcopy(value)


def freeze_context(context: dict[str, Any]) -> tuple[dict[str, Any], dict[str, bytes]]:
    frozen = safe_json(context)
    case_id = text(context.get("fascicoloId"))
    messages = context.get("localMessages")
    if not case_id or not isinstance(messages, list) or not messages:
        raise SnapshotError("Fascicolo o messaggi del piano mancanti.")
    notification_id = text((context.get("payload") or {}).get("notificationId")
                           or (context.get("resultPayload") or {}).get("notificationId")
                           or messages[0].get("notificationId"))
    if not notification_id:
        raise SnapshotError("Identificativo della notifica mancante.")
    blobs: dict[str, bytes] = {}
    manifest = []
    seen_messages: set[str] = set()
    all_documents: dict[str, dict[str, Any]] = {}
    for message in messages:
        local_id = text(message.get("id") or message.get("messageId"))
        if not local_id or local_id in seen_messages:
            raise SnapshotError("Identificativo del messaggio locale mancante o duplicato.")
        seen_messages.add(local_id)
        payload = message.get("payload") or {}
        recipient_pecs = addresses(payload.get("to") or payload.get("destinatari"), comments=True)
        if payload.get("cc") or payload.get("bcc"):
            raise SnapshotError("Il piano di notifica non ammette destinatari impliciti.")
        recipients = message.get("recipients") or [message.get("recipient")]
        if not isinstance(recipients, list) or not all(isinstance(r, dict) for r in recipients):
            raise SnapshotError("Identità dei destinatari mancanti.")
        identities = {}
        for recipient in recipients:
            address = pec(recipient.get("pec") or recipient.get("pec_address"))
            if address in identities:
                raise SnapshotError("Identità PEC duplicata nel messaggio.")
            identities[address] = safe_json(recipient)
        if set(identities) != set(recipient_pecs):
            raise SnapshotError("Identità e indirizzi del piano non coincidono.")
        attachments = payload.get("attachments")
        if not isinstance(attachments, list) or not attachments:
            raise SnapshotError("Allegati del piano mancanti.")
        documents = []
        seen_ids: set[str] = set()
        total_bytes = 0
        for ordinal, attachment in enumerate(attachments):
            if not isinstance(attachment, dict):
                raise SnapshotError("Allegato del piano non valido.")
            try:
                content = base64.b64decode(attachment["content_base64"], validate=True)
            except (KeyError, ValueError, TypeError) as exc:
                raise SnapshotError("Byte dell'allegato non disponibili.") from exc
            content_hash = sha256(content)
            if require_digest(attachment.get("sha256")) != content_hash:
                raise SnapshotError("I byte preparati non coincidono con la loro impronta.")
            filename = text(attachment.get("filename"))
            attachment_id = text(attachment.get("id")) or f"attachment_{ordinal}"
            if not filename or attachment_id in seen_ids:
                raise SnapshotError("Nome o identità dell'allegato non valido.")
            seen_ids.add(attachment_id)
            total_bytes += len(content)
            if total_bytes > MAX_BYTES:
                raise SnapshotError("Il piano supera il limite degli allegati.")
            descriptor = safe_json(attachment)
            descriptor.update(id=attachment_id, sha256=content_hash, size_bytes=len(content),
                              filename=filename,
                              mime_type=text(attachment.get("mime_type")) or "application/octet-stream")
            if attachment_id in all_documents and all_documents[attachment_id] != descriptor:
                raise SnapshotError("Lo stesso allegato identifica contenuti diversi.")
            all_documents[attachment_id] = descriptor
            blobs[content_hash] = content
            documents.append(descriptor)
        senders = addresses(payload.get("from") or payload.get("mittente")
                            or payload.get("username") or payload.get("indirizzo"), comments=True)
        if len(senders) != 1:
            raise SnapshotError("Il piano deve indicare un solo mittente PEC.")
        sender = senders[0]
        manifest.append({"localMessageId": local_id, "notificationId": notification_id,
                         "senderPec": sender, "recipientPecs": recipient_pecs,
                         "recipients": identities, "attachments": documents})
    frozen["snapshotManifest"] = {"schemaVersion": 1, "notificationId": notification_id,
                                  "fascicoloId": case_id, "messages": manifest}
    # La revisione della prova è il contenuto effettivamente congelato, non il numero 1.
    for document in frozen.get("documents") or []:
        content_hash = require_digest(document.get("content_sha256"))
        if content_hash not in blobs:
            raise SnapshotError("Documento della notifica estraneo ai byte preparati.")
        document["document_version"] = "sha256:" + content_hash
    return frozen, blobs


def exposed_context(context: dict[str, Any], plan_id: str, plan_sha256: str) -> dict[str, Any]:
    result = copy.deepcopy(context)
    result_payload = result.setdefault("resultPayload", {})
    result_payload.update(snapshotPlanId=plan_id, snapshotPlanSha256=plan_sha256)
    manifest = {m["localMessageId"]: m for m in result.get("snapshotManifest", {}).get("messages", [])}
    for message in result.get("localMessages") or []:
        local_id = text(message.get("id") or message.get("messageId"))
        message.setdefault("payload", {})["iusentraPlan"] = {
            "id": plan_id, "sha256": plan_sha256, "localMessageId": local_id,
            "notificationId": text(message.get("notificationId")
                                   or manifest.get(local_id, {}).get("notificationId")),
        }
    result_payload["localPecMessages"] = result.get("localMessages") or []
    return result
