"""Preparazione e conferma Local Signer senza rilettura degli originali correnti."""
from __future__ import annotations

import copy
from urllib.parse import quote

from pct.pec_notification_presidio.local_send_contract import (
    SnapshotError, SnapshotNotFound, exposed_context, freeze_context, text,
)
from pct.pec_notification_presidio.local_send_evidence import validate_results
from pct.pec_notification_presidio.local_send_snapshots import LocalSendSnapshotRepository


def _repository(repository):
    return (repository if isinstance(repository, LocalSendSnapshotRepository)
            else LocalSendSnapshotRepository(repository))


def prepare_local_pec_snapshot(repository, *, context, actor_id):
    frozen, blobs = freeze_context(context)
    saved = _repository(repository).store(actor_id=actor_id, context=frozen, blobs=blobs)
    # La risposta conserva i byte già letti per l'invio. Il DB non conserva password o PIN.
    result = copy.deepcopy(context)
    result["snapshotManifest"] = frozen["snapshotManifest"]
    result["documents"] = frozen.get("documents") or []
    return exposed_context(result, saved["id"], saved["sha256"])


def confirm_local_pec_snapshot(repository, *, actor_id, fascicolo_id, plan_id, plan_sha256,
                               notification_id, results, register):
    archive = _repository(repository)
    context = archive.load(actor_id=actor_id, fascicolo_id=fascicolo_id,
                           plan_id=plan_id, plan_sha256=plan_sha256)
    validated = validate_results(context, plan_id=plan_id, plan_sha256=plan_sha256,
                                 notification_id=notification_id, results=results)
    claim = archive.claim_publication(actor_id=actor_id, fascicolo_id=fascicolo_id,
                                      plan_id=plan_id, results=validated)
    context = exposed_context(context, plan_id, plan_sha256)
    if claim["replayed"]:
        return {"context": context, "sent": claim["sent"],
                "registration": claim["registration"], "replayed": True,
                "newlyRecorded": False, "publicationPending": False}
    context["snapshotPublicationId"] = f"{plan_id}:{claim['fingerprint']}"
    try:
        # Il callback nativo è idempotente per notifica + Message-ID; mai SMTP o parsing.
        registration = register(context, claim["sent"])
        if not isinstance(registration, dict):
            raise SnapshotError("Registrazione nativa della notifica non disponibile.")
        publication = registration.get("publication")
        pending = isinstance(publication, dict) and publication.get("ok") is False
        if pending:
            archive.release_publication(plan_id=plan_id, token=claim["token"], registration=registration)
        else:
            archive.finish_publication(plan_id=plan_id, token=claim["token"],
                                       fingerprint=claim["fingerprint"], registration=registration)
    except Exception:
        archive.release_publication(plan_id=plan_id, token=claim["token"])
        raise
    return {"context": context, "sent": claim["sent"],
            "registration": registration, "replayed": False,
            "newlyRecorded": claim["newlyRecorded"], "publicationPending": pending}


def _authorize(authorize, fascicolo_id):
    if not callable(authorize) or authorize(text(fascicolo_id)) is not True:
        raise PermissionError("Originali notificati non accessibili per il fascicolo corrente.")


def list_case_sent_originals(repository, *, fascicolo_id, authorize, limit=100, offset=0):
    """Il chiamante usa la politica nativa del fascicolo; nessun byte viene letto."""
    return case_sent_originals_page(repository, fascicolo_id=fascicolo_id, authorize=authorize,
                                    limit=limit, offset=offset)["items"]


def case_sent_originals_page(repository, *, fascicolo_id, authorize, limit=25, offset=0):
    _authorize(authorize, fascicolo_id)
    plans = _repository(repository).confirmed_plans(fascicolo_id=fascicolo_id,
        limit=limit, offset=offset, with_more=True)
    selected = plans[:int(limit)]
    return {"items": _case_sent_documents(selected, fascicolo_id), "hasMore": len(plans) > int(limit),
            "nextOffset": int(offset) + len(selected), "limit": int(limit), "offset": int(offset),
            "paginationUnit": "snapshot_plan"}


def _case_sent_documents(plans, fascicolo_id):
    documents = []
    for plan in plans:
        sent_ids = {row["localMessageId"] for row in plan["sent"]}
        seen = set()
        for message in plan["context"]["snapshotManifest"]["messages"]:
            if message["localMessageId"] not in sent_ids:
                continue
            for document in message["attachments"]:
                if document["id"] in seen:
                    continue
                seen.add(document["id"])
                documents.append({
                    **document, "id": f"local-send:{plan['planId']}:{document['id']}",
                    "snapshotPlanId": plan["planId"], "snapshotAttachmentId": document["id"],
                    "fascicoloId": text(fascicolo_id),
                    "sourceDocumentId": document.get("documentId") or "",
                    "documentVersion": "sha256:" + document["sha256"],
                    "displayName": document.get("studioTelematicoDisplayName") or document["filename"],
                    "notificationId": plan["context"]["snapshotManifest"]["notificationId"],
                    "presidioId": plan["registration"].get("presidioId") or "",
                    "sent": _document_submissions(plan, document["id"]),
                    "evidenceType": "local_signer_smtp_ack", "deliveryCertified": False,
                    "publicationPending": plan["publicationPending"],
                    "downloadPath": ("/api/v1/ui/notifiche-legali/originali-notificati/"
                                     f"{quote(plan['planId'], safe='')}/{quote(document['id'], safe='')}"
                                     f"?fascicolo_id={quote(text(fascicolo_id), safe='')}"),
                    "accompanyingPdfPath": ("/api/v1/ui/notifiche-legali/originali-notificati/"
                                            f"{quote(plan['planId'], safe='')}/{quote(document['id'], safe='')}/scheda.pdf"
                                            f"?fascicolo_id={quote(text(fascicolo_id), safe='')}"),
                })
    return documents


def describe_case_sent_original(repository, *, fascicolo_id, plan_id, attachment_id, authorize):
    """Scheda di un solo originale confermato, ricavata dai metadati immutabili."""
    _authorize(authorize, fascicolo_id)
    plan = _repository(repository).confirmed_plan(fascicolo_id=fascicolo_id, plan_id=plan_id)
    for document in _case_sent_documents([plan], fascicolo_id):
        if document["snapshotAttachmentId"] == text(attachment_id):
            return document
    raise SnapshotNotFound("Originale notificato non disponibile.")


def read_case_sent_original(repository, *, fascicolo_id, plan_id, attachment_id, authorize):
    _authorize(authorize, fascicolo_id)
    return _repository(repository).document(fascicolo_id=fascicolo_id, plan_id=plan_id,
                                            attachment_id=attachment_id)


def _document_submissions(plan, attachment_id):
    messages = {message["localMessageId"]: message
                for message in plan["context"]["snapshotManifest"]["messages"]
                if any(a["id"] == attachment_id for a in message["attachments"])}
    result = []
    for sent in plan["sent"]:
        if sent["localMessageId"] not in messages:
            continue
        for recipient in sent["recipients"]:
            result.append({
                "localMessageId": sent["localMessageId"], "messageId": sent["messageId"],
                "observedAt": sent["sentAt"], "sentAt": sent["sentAt"],
                "timestampSource": sent["timestampSource"],
                "senderPec": sent["sendEvidence"]["senderPec"],
                "recipientPec": recipient.get("pec") or recipient.get("pec_address") or "",
                "fiscalId": (recipient.get("fiscalId") or recipient.get("fiscal_id")
                             or recipient.get("codice_fiscale_piva") or recipient.get("codiceFiscalePiva") or ""),
                "recipientName": recipient.get("name") or recipient.get("nome") or "",
                "recipientIdentityKey": recipient.get("recipientIdentityKey") or recipient.get("recipient_identity_key") or "",
            })
    return result
