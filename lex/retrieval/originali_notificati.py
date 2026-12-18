"""Riferimenti degli originali inviati, consultati dal deposito SQL immutabile.

Questo contributo descrive l'invio osservato, senza trasformarlo in una
ricevuta certificata o autorizzare la chiusura di un adempimento.
"""
from __future__ import annotations

from urllib.parse import quote

from lex.contracts import EvidenceItem
from lex.evidence_scope import private_evidence_metadata


def _text(value):
    return " ".join(str(value or "").split())


def _item(fascicolo_id, tenant_id, row, *, accompanying_sheet=False):
    sent = row.get("sent") or []
    if (row.get("fascicoloId") != fascicolo_id
            or row.get("evidenceType") != "local_signer_smtp_ack"
            or row.get("deliveryCertified") is not False
            or not row.get("sha256") or not row.get("snapshotPlanId") or not sent):
        raise ValueError("Riferimenti dell'originale notificato non validi.")
    base = ("/api/v1/ui/notifiche-legali/originali-notificati/"
            + quote(str(row["snapshotPlanId"]), safe="") + "/"
            + quote(str(row.get("snapshotAttachmentId") or ""), safe=""))
    suffix = "?fascicolo_id=" + quote(str(fascicolo_id), safe="")
    if (row.get("downloadPath") != base + suffix
            or row.get("accompanyingPdfPath") != base + "/scheda.pdf" + suffix):
        raise ValueError("Collegamenti dell'originale notificato fuori ambito.")
    details = []
    for delivery in sent:
        details.append(
            f"Destinatario: {_text(delivery.get('recipientName'))}; "
            f"PEC: {_text(delivery.get('recipientPec'))}; "
            f"codice fiscale: {_text(delivery.get('fiscalId')) or 'non registrato'}; "
            f"invio osservato: {_text(delivery.get('sentAt'))}; "
            f"PEC mittente: {_text(delivery.get('senderPec'))}; "
            f"Message-ID: {_text(delivery.get('messageId'))}.")
    return EvidenceItem(
        source_type="documento_scheda_invio" if accompanying_sheet else "documento_originale_notificato",
        source_id=f"originale-notificato:{row['snapshotPlanId']}:{row['snapshotAttachmentId']}"
                  + (":scheda" if accompanying_sheet else ""),
        title=("Scheda dell’invio — " if accompanying_sheet else "")
              + _text(row.get("displayName") or row.get("filename")),
        content=(
            f"Originale conservato della notifica {_text(row.get('notificationId'))}. "
            f"Impronta SHA-256: {row['sha256']}. " + " ".join(details)
            + f" Scheda PDF dei metadati: {row['accompanyingPdfPath']}. "
              "La scheda è un documento separato e non modifica i byte o le firme dell’originale."
            + " La registrazione documenta l'invio osservato dal programma di firma. "
              "La consegna certificata e l'eventuale deposito della prova richiedono "
              "i rispettivi riscontri del presidio; non sono attestati da questo riferimento."),
        score=0.95,
        metadata={
            **private_evidence_metadata(tenant_id=tenant_id, fascicolo_id=fascicolo_id,
                                        document_id=row.get("sourceDocumentId") or ""),
            "href": row["accompanyingPdfPath"] if accompanying_sheet else row["downloadPath"],
            "original_href": row["downloadPath"], "accompanying_pdf_href": row["accompanyingPdfPath"],
            "document_kind": "submission_metadata_sheet" if accompanying_sheet else "sent_original",
            "sha256": row["sha256"],
            "notification_id": row.get("notificationId"), "snapshot_plan_id": row["snapshotPlanId"],
            "evidence_type": "local_signer_smtp_ack", "delivery_certified": False,
            "publication_pending": row.get("publicationPending") is True,
            "read_mode": "sql_metadata", "file_reads": 0,
        },
        authority="internal_local_pec_submission",
        trust_class="B", source_level=3, verified_reference=True,
    )


def search_sent_originals(fascicolo_id, message):
    from flask import has_request_context
    if not has_request_context() or not any(
            word in str(message or "").lower()
            for word in ("notific", "pec", "consegn", "deposit", "original", "document", "atti", "atto", "invio")):
        return []
    from web.services.document_intelligence_runtime import document_ai_tenant_id
    from web.services.local_pec_snapshot_http import lista_originali_fascicolo
    try:
        page = lista_originali_fascicolo(fascicolo_id, limit=25, offset=0)
        sheet = any(word in str(message or "").lower() for word in ("scheda", "riepilogo", "esporta"))
        items = [_item(fascicolo_id, document_ai_tenant_id(), row, accompanying_sheet=sheet)
                 for row in page["items"]]
        if page["hasMore"]:
            items.append(EvidenceItem(
                source_type="documento_indice_stato",
                source_id=f"{fascicolo_id}:originali-notificati:continuazione",
                title="Altri originali notificati disponibili",
                content=("Questa consultazione comprende i primi 25 invii registrati. "
                         "L'elenco prosegue nel pannello Originali notificati del fascicolo; "
                         "non dedurre l'assenza di altri invii dall'estratto."),
                score=0.71, metadata={
                    **private_evidence_metadata(tenant_id=document_ai_tenant_id(), fascicolo_id=fascicolo_id),
                    "has_more": True, "next_offset": page["nextOffset"],
                    "href": f"/fascicoli/{fascicolo_id}#documenti", "file_reads": 0,
                }, authority="internal_local_pec_submission", trust_class="B",
                source_level=3, verified_reference=True))
        return items
    except PermissionError:
        return []
    except Exception:
        return [EvidenceItem(
            source_type="documento_indice_stato",
            source_id=f"{fascicolo_id}:originali-notificati:unavailable",
            title="Riferimenti degli originali notificati non disponibili",
            content=("Non è stato possibile consultare i riferimenti degli invii salvati. "
                     "Questo esito non attesta che la notifica sia ancora da eseguire."),
            score=0.71, metadata={**private_evidence_metadata(fascicolo_id=fascicolo_id),
                      "status": "unavailable", "file_reads": 0},
            authority="internal_local_pec_submission", trust_class="B",
            source_level=3, verified_reference=True)]
