from __future__ import annotations

from hashlib import sha256
from web.services.archivio_letture_controller import pubblicazione_derivata
from typing import Any

from pct.pec_notification_presidio.models import PresidioStatus, ReceiptKind, canonical_json
from pct.registro_letture.controller_modello import PrenotazionePersa


_PROOF_RECONCILIABLE_STATUSES = {
    PresidioStatus.DETECTED.value,
    PresidioStatus.NEEDS_REVIEW.value,
    PresidioStatus.ORIGINAL_TO_ACQUIRE.value,
    PresidioStatus.ORIGINAL_ACQUIRED.value,
    PresidioStatus.NOTIFICATION_CONFIRMED.value,
    PresidioStatus.RECIPIENTS_TO_VERIFY.value,
    PresidioStatus.READY_FOR_RELATA.value,
    PresidioStatus.RELATA_DRAFTED.value,
    PresidioStatus.RELATA_SIGNED.value,
    PresidioStatus.READY_TO_SEND.value,
    PresidioStatus.SENT_WAITING_RAC.value,
    PresidioStatus.RAC_RECEIVED.value,
    PresidioStatus.PARTIAL_DELIVERY.value,
    PresidioStatus.DELIVERY_COMPLETE.value,
    PresidioStatus.DELIVERY_FAILED.value,
    PresidioStatus.PROOF_TO_DEPOSIT.value,
    PresidioStatus.LEGACY_REVIEW_REQUIRED.value,
}


def _notification_document_role(fascicolo_id: str, document: dict[str, Any]) -> tuple[str, str]:
    """Confronta il ruolo del fascicolo con il frontespizio già letto, per impronta."""
    from pct.ragionamento.testo import rg_frontespizio, rg_normale
    from web.helpers import get_fascicoli
    from web.services.document_intelligence_runtime import build_document_ai_repository, document_ai_tenant_id
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

    fascicolo = get_fascicoli().get(fascicolo_id)
    expected = rg_normale(getattr(fascicolo, "numero_rg", ""), getattr(fascicolo, "anno_rg", ""))
    if not expected:
        return "", ""
    hashes = {document.get("content_sha256"), document.get("outer_sha256")} - {None, ""}
    if not hashes:
        return expected, ""
    registro = registro_corrente(sola_lettura=True)
    oggetto = registro.oggetto(tenant_corrente(), fascicolo_id, "documento", document["fascicolo_document_id"])
    if not oggetto or not oggetto.presente or not hashes.intersection({oggetto.sha256, oggetto.sha256_archivio}):
        return expected, ""
    hashes.add(oggetto.sha256)
    repo = build_document_ai_repository()
    tenant = document_ai_tenant_id()
    for record in repo.list_documents(tenant, fascicolo_id):
        if record.sha256 not in hashes or not record.current_version_id:
            continue
        extraction = repo.get_extracted_text(tenant, fascicolo_id, record.id, record.current_version_id)
        role = rg_frontespizio(getattr(extraction, "text", "") or "")
        if role:
            return expected, role
    return expected, ""


def _rettifica_fonte_di_altro_ruolo(repo, audit, row, documents, recipients, actor) -> bool:
    if row["status"] not in {"DETECTED", "NEEDS_REVIEW", "ORIGINAL_TO_ACQUIRE", "ORIGINAL_ACQUIRED"} or row.get("confirmed_at"):
        return False
    if any(
        any(recipient.get(field) for field in ("sent_message_id", "rac_message_id", "rdac_message_id", "failure_message_id"))
        for recipient in recipients
    ):
        return False
    originals = [
        doc for doc in documents
        if doc.get("document_role") == "portal_original" and doc.get("authoritative") and doc.get("fascicolo_document_id")
    ]
    if len(originals) != 1 or any(doc.get("document_role") not in {"portal_original", "office_pec_copy"} for doc in documents):
        return False
    expected, found = _notification_document_role(row["fascicolo_id"], originals[0])
    if not expected or not found or found == expected:
        return False

    from pct.pec_pipeline import extract_rg_candidates
    from pct.ragionamento.testo import rg_normale

    copies = {doc.get("content_sha256") for doc in documents if doc.get("document_role") == "office_pec_copy"} - {None, ""}
    message_id = str(row.get("source_message_id") or "")
    if len(copies) != 1 or not message_id:
        return False
    with audit.connect() as conn:
        parsed = audit.latest_parsed_row(conn, message_id)
        if parsed is None:
            return False
        attachments = audit.attachment_rows(conn, message_id, parsed["id"])
    matches = [a for a in attachments if a["sha256"] in copies]
    if len(matches) != 1:
        return False
    roles = {rg_normale(rg) for rg in extract_rg_candidates(matches[0]["ocr_text"][:1500])} - {""}
    if roles != {found}:
        return False
    result = repo.transition(
        row["id"], PresidioStatus.CANCELLED, actor=actor, expected_status=row["status"],
        reason=f"Il provvedimento e l’allegato della PEC riguardano il R.G. {found}. Il fascicolo ha R.G. {expected}.",
        evidence={"source": "frontespizio_e_allegato_pec", "expected_rg": expected, "document_rg": found,
                  "attachment_sha256": matches[0]["sha256"], "document_id": originals[0]["fascicolo_document_id"],
                  "source_message_id": message_id},
        idempotency_key=f"rettifica-ruolo:{matches[0]['sha256']}:{expected}",
    )
    return bool(result.inserted)


def _proof_audit(repo):
    from pct.pec_pipeline import PecAuditRepository
    from web.services.notification_presidia_runtime import _tenant_id
    from web.services.tenant_paths import tenant_data_path

    if str(repo.tenant_id) != _tenant_id():
        raise PermissionError("Tenant del presidio diverso dal contesto corrente")
    return PecAuditRepository(
        repo.db_path, tenant_id=repo.tenant_id, read_only=True,
        fascicoli_db_path=tenant_data_path("FASCICOLI_DB", require_tenant=True))


def _append_saved_evidence(repo, presidio_id, event):
    receipts = [("rac", event["rac"])]
    if event["state"] == "consegnato":
        receipts.append(("rdac", event["delivery"]))
    else:
        receipts.extend((str(item.get("tipo") or "receipt"), item)
                        for item in event["delivery"].get("ricevute") or [])
    for kind, receipt in receipts:
        reference = str(receipt.get("riferimento") or "")
        digest = str(receipt.get("sha256") or "")
        if not reference or not digest:
            continue
        repo.append_evidence(presidio_id, {
            "recipient_id": event["recipient_id"], "evidence_type": kind,
            "evidence_key": f"verified:{event['original_message_id']}:{event['recipient_id']}:{kind}:{digest}",
            "source_type": "verified_historic_receipt", "source_id": reference,
            "message_id": str(receipt.get("ricevuta_message_id") or ""),
            "eml_sha256": digest, "confidence": 1.0,
            "text_excerpt": "Ricevuta del gestore verificata per questo invio e destinatario.",
        })


def reconcile_presidio_with_fascicolo_notification_proof(
    repo: Any, presidio_id: str, *, actor: str,
    idempotency_prefix: str = "fascicolo-proof-deposited",
) -> dict[str, Any]:
    """Comando di riconciliazione SQL; la consultazione non lo esegue."""
    from pct.pec_notification_presidio.fascicolo_proof import proof_from_records
    from pct.pec_notification_presidio.reconciler import PecNotificationReconciler
    from web.services.notification_presidia_payloads import _detail_rows
    from web.services.notification_presidia_proof_source import saved_proof_source
    from web.services.notification_presidia_saved_proof import proof_deposit_ids, select_saved_proof

    row, documents, recipients = _detail_rows(repo, presidio_id)
    current_status = str(row.get("status") or "")
    if current_status == PresidioStatus.PROOF_DEPOSITED:
        return {"ok": True, "changed": False, "status": current_status, "reason": "already_proof_deposited"}
    if current_status not in _PROOF_RECONCILIABLE_STATUSES:
        return {"ok": True, "changed": False, "status": current_status, "reason": "status_not_reconciliable"}
    fascicolo_id = str(row.get("fascicolo_id") or "")
    if not fascicolo_id:
        return {"ok": True, "changed": False, "status": current_status, "reason": "missing_fascicolo_id"}
    try:
        audit = _proof_audit(repo)
        with pubblicazione_derivata():
            if _rettifica_fonte_di_altro_ruolo(repo, audit, row, documents, recipients, actor or "sistema"):
                return {"ok": True, "changed": True, "status": "CANCELLED", "reason": "another_docket"}
        source = saved_proof_source(audit, fascicolo_id)
        selected = select_saved_proof(row, documents, recipients, source["shipments"])
    except PrenotazionePersa:
        raise
    except Exception as exc:
        return {"ok": False, "changed": False, "status": current_status,
                "reason": getattr(exc, "codice", "fascicolo_proof_unavailable"),
                "error": type(exc).__name__}

    changed = False
    with pubblicazione_derivata(), repo.atomic() as conn:
        fresh = repo._presidio_row(conn, presidio_id, lock=True)
        if str(fresh["status"]) != current_status:
            return {"ok": True, "changed": False, "status": str(fresh["status"]),
                    "reason": "presidio_changed_during_proof_read"}
        # Rilegge anche i destinatari sotto il lock: un nuovo SENT non è sovrascritto.
        _, current_documents, current_recipients = _detail_rows(repo, presidio_id)
        if documents != current_documents:
            return {"ok": True, "changed": False, "status": current_status, "reason": "act_changed_during_proof_read"}
        selected = select_saved_proof(fresh, current_documents, current_recipients, source["shipments"])
        for event in selected["events"]:
            result = repo.apply_saved_recipient_proof(event)
            changed = changed or bool(result.get("changed"))
            _append_saved_evidence(repo, presidio_id, event)
        target = PecNotificationReconciler._aggregate_target(repo.recipient_counts(presidio_id))
        if target is not None and current_status not in {target.value, "PROOF_TO_DEPOSIT"}:
            signature = sha256(canonical_json(selected["events"]).encode()).hexdigest()[:32]
            transition = repo.transition(
                presidio_id, target, actor=actor or "sistema",
                reason="Riconciliazione delle ricevute verificate per singolo destinatario e tentativo.",
                evidence={"source": "verified_historic_receipts", "signature": signature},
                idempotency_key=f"historic:{signature}:{target.value}", expected_status=current_status)
            changed = changed or transition.inserted
            current_status = target.value
        elif target == PresidioStatus.NEEDS_REVIEW and current_status == "PROOF_TO_DEPOSIT":
            transition = repo.transition(
                presidio_id, target, actor=actor or "sistema",
                reason="Ricevute discordanti dello stesso invio: occorre verificare il singolo destinatario.",
                evidence={"source": "verified_historic_receipts"},
                idempotency_key="historic:conflicting-receipts", expected_status=current_status)
            changed = changed or transition.inserted
            current_status = target.value
        if target != PresidioStatus.DELIVERY_COMPLETE:
            return {"ok": True, "changed": changed, "status": current_status, "reason": selected["reason"]}

        deposit_ids = proof_deposit_ids(source["documents"], selected["events"]) if selected["complete"] else []
        if not deposit_ids:
            # Percorso nativo: ricevute già riconciliate e deposito della stessa notifica.
            native = proof_from_records(
                source["documents"], source["activities"],
                source_effective_at=fresh.get("source_effective_at"),
                source_message_id=str(fresh.get("source_message_id") or ""),
                candidate_documents=current_documents, candidate_recipients=current_recipients,
                require_deposit=True)
            deposit_ids = native.get("proof_deposit_ids") or []
        next_status = (PresidioStatus.PROOF_DEPOSITED if deposit_ids else
                       PresidioStatus.PROOF_TO_DEPOSIT if bool(fresh.get("proof_deposit_required")) else
                       PresidioStatus.DELIVERY_COMPLETE)
        if current_status != next_status.value:
            signature = sha256(canonical_json([presidio_id, deposit_ids, selected["events"]]).encode()).hexdigest()[:32]
            transition = repo.transition(
                presidio_id, next_status, actor=actor or "sistema",
                reason=("Prova della stessa notifica già depositata." if deposit_ids else
                        "Notifica eseguita: resta da depositare la prova."),
                evidence={"source": "fascicolo_notification_relata",
                          "proof_deposit_document_ids": deposit_ids},
                idempotency_key=f"{idempotency_prefix}:{signature}:{next_status.value}",
                expected_status=current_status)
            changed = changed or transition.inserted
            current_status = next_status.value
    return {"ok": True, "changed": changed, "status": current_status,
            "reason": "proof_deposited_from_fascicolo" if deposit_ids else "delivery_complete_proof_pending"}
