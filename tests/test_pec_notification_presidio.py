from __future__ import annotations

import json
import sqlite3
from email import policy
from email.message import EmailMessage
from pathlib import Path

import pytest

from pct.pec_notification_presidio import (
    NotificationPresidioRepository,
    NotificationPresidioService,
    NotificationReceiptEnvelope,
    PecNotificationReconciler,
    PresidioStatus,
    Priority,
    ReceiptKind,
)
from pct.pec_notification_presidio.historical_policy import classify_historical_record
from pct.pec_pipeline import PecAuditRepository


def _repo(tmp_path: Path) -> NotificationPresidioRepository:
    return NotificationPresidioRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="tenant-notifiche-test",
    )


def _candidate(
    service: NotificationPresidioService,
    *,
    recipients: list[dict[str, str]],
) -> str:
    result = service.create_candidate(
        {
            "fascicolo_id": "FASC-001",
            "source_message_id": "ordine-notifica-001",
            "source_effective_at": "2026-07-20T10:00:00+02:00",
            "trigger_type": "EXPLICIT_NOTIFICATION_ORDER",
            "notification_case": "notifica_l53",
            "rulepack_version": "legal-notification-rulepack-v1",
            "priority": "P1",
            "confidence": 0.99,
            "detection_reason": "Ordine espresso di notifica rilevato.",
            "documents": [
                {
                    "content_sha256": "a" * 64,
                    "original_filename": "Ricorso.pdf",
                    "document_version": "1",
                    "document_role": "notified_act",
                }
            ],
            "recipients": recipients,
        }
    )
    assert result["created"] is True
    return str(result["id"])


def _sent(
    reconciler: PecNotificationReconciler,
    *,
    presidio_id: str,
    message_id: str,
    recipient: dict[str, str],
) -> None:
    reconciler.process(
        NotificationReceiptEnvelope(
            kind=ReceiptKind.SENT,
            message_id=message_id,
            presidio_id=presidio_id,
            recipient_address=recipient["pec_address"],
            recipient_name=recipient["name"],
            recipient_fiscal_id=recipient["fiscal_id"],
            occurred_at="2026-07-20T10:30:00+02:00",
        )
    )


def _recipient_rows(repo: NotificationPresidioRepository, presidio_id: str) -> list[dict[str, str]]:
    with repo.connection() as conn:
        rows = conn.execute(
            """
            SELECT * FROM pec_legal_notification_recipients
            WHERE tenant_id=? AND presidio_id=?
            ORDER BY pec_address
            """,
            (repo.tenant_id, presidio_id),
        ).fetchall()
    return [dict(row) for row in rows]


def test_correzione_decisione_confermata_richiede_motivazione_e_resta_auditabile(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    presidio_id = _candidate(
        NotificationPresidioService(repo),
        recipients=[{"name": "Ministero", "role": "controparte"}],
    )
    repo.transition(
        presidio_id,
        PresidioStatus.NOTIFICATION_CONFIRMED,
        actor="avvocato-test",
        reason="Notifica necessaria confermata dopo la verifica.",
        evidence={"source": "ui_presidio"},
        idempotency_key="conferma-decisione",
    )

    with pytest.raises(ValueError, match="motivazione chiara"):
        repo.transition(
            presidio_id,
            PresidioStatus.NEEDS_REVIEW,
            actor="avvocato-test",
            reason="errore",
            evidence={"source": "ui_presidio", "operation": "decision_revision"},
            idempotency_key="correzione-troppo-breve",
            expected_status=PresidioStatus.NOTIFICATION_CONFIRMED,
        )

    repo.transition(
        presidio_id,
        PresidioStatus.NEEDS_REVIEW,
        actor="avvocato-test",
        reason="La conferma era stata selezionata per errore e richiede un nuovo esame.",
        evidence={
            "source": "ui_presidio",
            "operation": "decision_revision",
            "previous_decision": "NOTIFICATION_CONFIRMED",
            "target_decision": "NEEDS_REVIEW",
        },
        idempotency_key="correzione-decisione",
        expected_status=PresidioStatus.NOTIFICATION_CONFIRMED,
    )

    with repo.connection() as conn:
        transition = dict(conn.execute(
            """
            SELECT actor, reason, evidence_json, occurred_at
            FROM pec_legal_notification_transitions
            WHERE tenant_id=? AND presidio_id=? AND idempotency_key=?
            """,
            (repo.tenant_id, presidio_id, "correzione-decisione"),
        ).fetchone())
    assert transition["actor"] == "avvocato-test"
    assert transition["reason"].startswith("La conferma era stata selezionata")
    assert json.loads(transition["evidence_json"])["operation"] == "decision_revision"
    assert transition["occurred_at"].endswith("Z")
    assert repo.get_presidio(presidio_id)["status"] == PresidioStatus.NEEDS_REVIEW.value
    assert repo.verify_transition_chain(presidio_id)["ok"] is True


def test_repository_sqlite_schema_non_viene_riallineato_senza_lock_a_ogni_lettura() -> None:
    presidio_source = Path("pct/pec_notification_presidio/repository.py").read_text(encoding="utf-8")
    pec_source = Path("pct/pec_pipeline.py").read_text(encoding="utf-8")

    assert "_SQLITE_SCHEMA_LOCKS" in presidio_source
    assert "_SQLITE_SCHEMA_READY" in presidio_source
    assert "_sqlite_is_locked" in presidio_source
    assert "for delay in (0.0, 0.2, 0.5, 1.0)" in presidio_source

    assert "_PEC_AUDIT_SCHEMA_LOCKS" in pec_source
    assert "_PEC_AUDIT_SCHEMA_READY" in pec_source
    assert "_sqlite_is_busy" in pec_source
    assert "for delay in (0.0, 0.2, 0.5, 1.0)" in pec_source


def test_identita_semantica_pec_unifica_prove_documentali_della_stessa_sentenza(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    service = NotificationPresidioService(repo)
    payload = {
        "fascicolo_id": "FASC-001",
        "source_message_id": "pec-sentenza-unica",
        "source_order_or_event_id": "pec-sentenza-unica",
        "source_effective_at": "2026-07-20T10:00:00+02:00",
        "trigger_type": "STRATEGIC_NOTIFICATION_REVIEW",
        "notification_case": "judgment_to_notify_review",
        "notification_instance_document_key": "pec-sentenza-unica:FASC-001:judgment_to_notify_review",
        "rulepack_version": "pytest",
        "priority": "P1",
        "confidence": 0.9,
        "live_pec_operational_event": True,
        "recipients": [{"name": "Ministero dell'Istruzione", "role": "controparte"}],
    }
    first = service.create_candidate(
        {
            **payload,
            "documents": [{"content_sha256": "a" * 64, "original_filename": "sentenza.pdf"}],
        }
    )
    second = service.create_candidate(
        {
            **payload,
            "documents": [{"content_sha256": "b" * 64, "original_filename": "sentenza.pdf.zip"}],
        }
    )

    assert first["created"] is True
    assert second["created"] is False
    with repo.connection() as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM pec_legal_notification_presidia WHERE tenant_id=?",
            (repo.tenant_id,),
        ).fetchone()[0] == 1
        assert conn.execute(
            "SELECT COUNT(*) FROM pec_legal_notification_documents WHERE tenant_id=? AND presidio_id=?",
            (repo.tenant_id, first["id"]),
        ).fetchone()[0] == 2


def test_audit_riconcilia_duplicati_della_stessa_pec_e_stesso_documento(tmp_path: Path) -> None:
    db_path = tmp_path / "pec_audit.sqlite"
    repo = NotificationPresidioRepository(db_path, tenant_id="tenant-notifiche-test")
    service = NotificationPresidioService(repo)
    base = {
        "fascicolo_id": "FASC-001",
        "source_message_id": "pec-duplicata",
        "source_order_or_event_id": "pec-duplicata",
        "source_effective_at": "2026-07-20T10:00:00+02:00",
        "trigger_type": "STRATEGIC_NOTIFICATION_REVIEW",
        "notification_case": "judgment_to_notify_review",
        "rulepack_version": "pytest",
        "priority": "P1",
        "confidence": 0.9,
        "live_pec_operational_event": True,
        "documents": [{"content_sha256": "c" * 64, "original_filename": "sentenza.pdf"}],
    }
    first = service.create_candidate(
        {
            **base,
            "recipients": [{"name": "Ministero dell'Istruzione si dà atto", "role": "controparte"}],
        }
    )
    second = service.create_candidate(
        {
            **base,
            "recipients": [{"name": "Ministero dell'Istruzione", "role": "controparte"}],
        }
    )
    assert first["created"] is True
    assert second["created"] is True
    audit = PecAuditRepository(db_path, tenant_id="tenant-notifiche-test")

    report = audit.reconcile_duplicate_notification_presidia(message_id="pec-duplicata", actor="pytest")

    assert report["checked_groups"] == 1
    assert report["cancelled"] == 1
    assert len(report["cancelled_presidio_ids"]) == 1
    with repo.connection() as conn:
        statuses = [
            row[0]
            for row in conn.execute(
                "SELECT status FROM pec_legal_notification_presidia WHERE tenant_id=? ORDER BY status",
                (repo.tenant_id,),
            ).fetchall()
        ]
    assert statuses.count(PresidioStatus.CANCELLED.value) == 1
    assert len([status for status in statuses if status != PresidioStatus.CANCELLED.value]) == 1


def test_presidio_mixed_rdac_and_failure_stays_partial_with_p0(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    service = NotificationPresidioService(repo)
    reconciler = PecNotificationReconciler(repo)
    first = {
        "name": "Mario Rossi",
        "fiscal_id": "RSSMRA80A01H501U",
        "pec_address": "mario.rossi@pec.test",
        "role": "controparte",
    }
    second = {
        "name": "Anna Bianchi",
        "fiscal_id": "BNCNNA80A41H501Y",
        "pec_address": "anna.bianchi@pec.test",
        "role": "controparte",
    }
    presidio_id = _candidate(service, recipients=[first, second])

    _sent(reconciler, presidio_id=presidio_id, message_id="sent-mario", recipient=first)
    _sent(reconciler, presidio_id=presidio_id, message_id="sent-anna", recipient=second)
    reconciler.process(
        NotificationReceiptEnvelope(
            kind=ReceiptKind.RDAC,
            message_id="rdac-mario",
            original_message_id="sent-mario",
            recipient_address=first["pec_address"],
            occurred_at="2026-07-20T10:40:00+02:00",
        )
    )
    reconciler.process(
        NotificationReceiptEnvelope(
            kind=ReceiptKind.FAILURE,
            message_id="failure-anna",
            original_message_id="sent-anna",
            recipient_address=second["pec_address"],
            failure_reason="casella destinatario piena",
            failure_attribution="attributable_to_recipient",
            occurred_at="2026-07-20T10:45:00+02:00",
        )
    )

    presidio = repo.get_presidio(presidio_id)
    assert presidio["status"] == PresidioStatus.PARTIAL_DELIVERY.value
    assert presidio["priority"] == Priority.P0.value
    assert not bool(presidio["human_review_required"])
    rows = _recipient_rows(repo, presidio_id)
    assert [row["delivery_status"] for row in rows] == ["failed", "delivered"]
    assert rows[0]["failure_attribution"] == "attributable_to_recipient"


@pytest.mark.parametrize("job_type", ["reconcile_unmatched", "retry"])
def test_scoped_reconciliation_preserves_other_presidia(tmp_path: Path, job_type: str) -> None:
    from web.services.pec_pipeline_runtime import run_workers_for_paths

    repo = _repo(tmp_path)
    reconciler = PecNotificationReconciler(repo)
    recipient = {"name": "Mario Rossi", "fiscal_id": "RSSMRA80A01H501U", "pec_address": "mario.rossi@pec.test", "role": "controparte"}
    presidio_id = _candidate(NotificationPresidioService(repo), recipients=[recipient])
    receipt = NotificationReceiptEnvelope(
        kind=ReceiptKind.RDAC, message_id="rdac-mario", original_message_id="<sent-mario>",
        recipient_address=recipient["pec_address"], occurred_at="2026-07-20T10:40:00+02:00",
    )

    unrelated = NotificationReceiptEnvelope(
        kind=ReceiptKind.RDAC, message_id="rdac-anna", original_message_id="sent-anna",
        recipient_address="anna.bianchi@pec.test",
    )
    unmatched = reconciler.process(unrelated)["unmatchedId"]
    receipt_id = reconciler.process(receipt)["unmatchedId"]
    _sent(reconciler, presidio_id=presidio_id, message_id="sent-mario", recipient=recipient)

    assert reconciler.process(receipt, expected_presidio_id="altro") == {"matched": False}
    assert repo.get_presidio(presidio_id)["status"] == PresidioStatus.SENT_WAITING_RAC.value
    job, _ = reconciler.queue.enqueue(job_type, {"presidio_id": presidio_id}, idempotency_key="test-receipts")
    interrupted = job_type == "retry"
    if interrupted:
        assert reconciler.queue.claim_next_job("interrotto")["id"] == job["id"]
        assert reconciler.queue.claim_unmatched("interrotto", item_id=receipt_id)["id"] == receipt_id
        with repo.connection() as conn:
            conn.execute(
                "UPDATE pec_legal_notification_jobs SET heartbeat_at=? WHERE id=?",
                ("2020-01-01T00:00:00Z", job["id"]),
            )
            conn.execute(
                "UPDATE pec_legal_notification_unmatched_receipts SET locked_at=? WHERE id=?",
                ("2020-01-01T00:00:00Z", receipt_id),
            )
    report = run_workers_for_paths({"PEC_AUDIT_DB": str(repo.db_path)}, tenant_label=repo.tenant_id, limit=1)
    assert report["notification_presidio_jobs"] == {
        "completed": 1, "failed": 0, "matched_receipts": 1,
        "recovered": int(interrupted), "recovered_receipts": int(interrupted),
    }
    assert reconciler.queue.get(job["id"])["status"] == "completed"
    assert reconciler.reconcile_unmatched_for_presidio(presidio_id, "worker-test") == 0
    untouched = reconciler.queue.claim_unmatched("test-verifica")
    assert untouched["id"] == unmatched
    assert untouched["attempts"] == 1
    assert repo.get_presidio(presidio_id)["status"] == PresidioStatus.DELIVERY_COMPLETE.value


def test_uncertain_failure_requires_review_and_late_rdac_does_not_close(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    service = NotificationPresidioService(repo)
    reconciler = PecNotificationReconciler(repo)
    recipient = {
        "name": "Mario Rossi",
        "fiscal_id": "RSSMRA80A01H501U",
        "pec_address": "mario.rossi@pec.test",
        "role": "controparte",
    }
    presidio_id = _candidate(service, recipients=[recipient])

    _sent(reconciler, presidio_id=presidio_id, message_id="sent-mario", recipient=recipient)
    reconciler.process(
        NotificationReceiptEnvelope(
            kind=ReceiptKind.FAILURE,
            message_id="failure-mario",
            original_message_id="sent-mario",
            recipient_address=recipient["pec_address"],
            failure_reason="errore consegna non attribuibile con certezza",
            failure_attribution="uncertain",
            occurred_at="2026-07-20T10:45:00+02:00",
        )
    )
    failed = repo.get_presidio(presidio_id)
    assert failed["status"] == PresidioStatus.DELIVERY_FAILED.value
    assert failed["priority"] == Priority.P0.value
    assert bool(failed["human_review_required"])
    [negative] = _recipient_rows(repo, presidio_id)
    assert negative["failure_message_id"] == "failure-mario"
    assert negative["rdac_message_id"] == ""
    assert negative["delivery_status"] == "failed"
    assert negative["failure_attribution"] == "uncertain"

    reconciler.process(
        NotificationReceiptEnvelope(
            kind=ReceiptKind.RDAC,
            message_id="rdac-tardiva",
            original_message_id="sent-mario",
            recipient_address=recipient["pec_address"],
            occurred_at="2026-07-20T10:55:00+02:00",
        )
    )

    presidio = repo.get_presidio(presidio_id)
    # Due esiti opposti dello stesso invio richiedono un riesame: la RdAC
    # tardiva non cancella la prova negativa e non completa la notifica.
    assert presidio["status"] == PresidioStatus.NEEDS_REVIEW.value
    assert presidio["priority"] == Priority.P0.value
    assert bool(presidio["human_review_required"])
    [row] = _recipient_rows(repo, presidio_id)
    assert row["delivery_status"] == "failed"
    assert row["failure_attribution"] == "uncertain"
    assert row["failure_message_id"] == "failure-mario"
    assert row["rdac_message_id"] == "rdac-tardiva"
    assert row["failure_reason"].startswith("ricevute_discordanti:")
    assert repo.recipient_counts(presidio_id)["recipients_conflicted"] == 1
    with repo.connection() as conn:
        transitions = [record[0] for record in conn.execute(
            "SELECT next_status FROM pec_legal_notification_transitions "
            "WHERE tenant_id=? AND presidio_id=? ORDER BY chain_index",
            (repo.tenant_id, presidio_id),
        )]
    assert transitions[-2:] == [PresidioStatus.DELIVERY_FAILED.value, PresidioStatus.NEEDS_REVIEW.value]
    assert not {PresidioStatus.DELIVERY_COMPLETE.value, PresidioStatus.CLOSED.value}.intersection(transitions)
    assert repo.verify_transition_chain(presidio_id)["ok"]


def test_cutoff_storico_non_chiude_sentenza_pec_operativa_senza_prova() -> None:
    decision = classify_historical_record(
        {
            "notification_case": "judgment_to_notify_review",
            "live_pec_operational_event": True,
            "pec_official_delivery_at": "2026-07-16T13:01:03+02:00",
            "complete_proof": False,
        }
    )

    assert decision.status == PresidioStatus.DETECTED
    assert decision.legacy_assumed_handled is False
    assert decision.human_review_required is True


def test_richiesta_espressa_ante_cutoff_resta_operativa_senza_prova() -> None:
    decision = classify_historical_record(
        {
            "notification_case": "judgment_to_notify_review",
            "trigger_type": "EXPLICIT_NOTIFICATION_ORDER",
            "pec_official_delivery_at": "2026-07-16T13:01:03+02:00",
            "complete_proof": False,
        }
    )

    assert decision.status == PresidioStatus.DETECTED
    assert decision.legacy_assumed_handled is False


def test_termine_esplicito_dopo_cutoff_resta_attivo() -> None:
    decision = classify_historical_record(
        {
            "notification_case": "judgment_to_notify_review",
            "pec_official_delivery_at": "2026-07-16T13:01:03+02:00",
            "explicit_due_at": "2026-07-20T09:00:00+02:00",
            "complete_proof": False,
        }
    )

    assert decision.status == PresidioStatus.DETECTED
    assert decision.legacy_assumed_handled is False


def test_revisione_puo_registrare_storico_gestito_con_traccia_audit(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    service = NotificationPresidioService(repo)
    recipient = {
        "name": "Ministero dell'Istruzione e del Merito",
        "fiscal_id": "",
        "pec_address": "",
        "role": "controparte",
    }
    presidio_id = _candidate(service, recipients=[recipient])
    repo.transition(
        presidio_id,
        PresidioStatus.NEEDS_REVIEW,
        actor="pytest",
        reason="Verifica storica richiesta dallo studio.",
        evidence={"source": "audit"},
        idempotency_key="review-history",
    )
    repo.transition(
        presidio_id,
        PresidioStatus.LEGACY_ASSUMED_HANDLED,
        actor="pytest",
        reason="Dichiarazione dello studio registrata nell'audit storico.",
        evidence={"source": "tenant-declaration", "cutoff": "19/07/2026"},
        idempotency_key="legacy-history",
    )

    assert repo.get_presidio(presidio_id)["status"] == PresidioStatus.LEGACY_ASSUMED_HANDLED.value


def test_pipeline_materializza_sentenza_429_in_presidio_notifica(tmp_path: Path) -> None:
    audit = PecAuditRepository(tmp_path / "pec_audit.sqlite", tenant_id="tenant-notifiche-test")
    msg = EmailMessage()
    msg["Subject"] = "Tribunale Ordinario di Padova Notificazione ai sensi del D.L. 179/2012"
    msg["From"] = "Cancelleria <tribunale.padova@giustiziacert.it>"
    msg["To"] = "studio@example.test"
    msg["Date"] = "Mon, 20 Jul 2026 13:01:03 +0200"
    msg["Message-ID"] = "<sentenza-429-presidio@example.test>"
    msg.set_content(
        "SENTENZA A VERBALE (art. 127 ter cpc). Il Giudice decide la causa con sentenza "
        "a norma degli artt. 429 e 127ter cpc. Il Giudice, definitivamente decidendo, "
        "condanna il Ministero alle spese che liquida in € 1.030,00 con distrazione in favore "
        "del procuratore antistatario."
    )

    ingest = audit.ingest_mime(msg.as_bytes(policy=policy.SMTP), account_email="studio@example.test", folder="INBOX", imap_uid="1")
    audit.parse_and_store(ingest["id"], actor="pytest")
    with audit.connect() as conn:
        conn.execute(
            "UPDATE pec_messages SET linked_fascicolo_id=?, status=? WHERE tenant_id=? AND id=?",
            ("C3565650", "linked", audit.tenant_id, ingest["id"]),
        )

    result = audit.validate_message(ingest["id"], actor="pytest")
    assert result["notification_presidia"]["created"] == 1
    rerun = audit.validate_message(ingest["id"], actor="pytest-rerun")
    assert rerun["notification_presidia"]["created"] == 0

    with audit.connect() as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM pec_legal_notification_presidia WHERE tenant_id=?",
            (audit.tenant_id,),
        ).fetchone()[0] == 1
        presidio = conn.execute(
            "SELECT * FROM pec_legal_notification_presidia WHERE tenant_id=?",
            (audit.tenant_id,),
        ).fetchone()
        assert presidio is not None
        assert presidio["fascicolo_id"] == "C3565650"
        assert presidio["status"] == PresidioStatus.DETECTED.value
        assert presidio["notification_case"] == "judgment_to_notify_review"
        recipient = conn.execute(
            "SELECT * FROM pec_legal_notification_recipients WHERE tenant_id=? AND presidio_id=?",
            (audit.tenant_id, presidio["id"]),
        ).fetchone()
        assert recipient is not None
        assert recipient["name"] == "Destinatario da verificare"


def test_pipeline_importa_accettazione_e_consegna_notifica_in_fascicolo_e_presidio(tmp_path: Path) -> None:
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo

    tenant_id = "tenant-notifiche-test"
    audit_db = tmp_path / "pec_audit.sqlite"
    fascicoli_db = tmp_path / "fascicoli.json"
    fascicoli_docs = tmp_path / "documenti"
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs))
    fascicolo = fascicoli.nuovo("Notifica PEC L. 53/1994", TipoFascicolo.CIVILE, numero_rg="203", anno_rg=2026)
    repo = NotificationPresidioRepository(audit_db, tenant_id=tenant_id)
    service = NotificationPresidioService(repo)
    recipient = {
        "name": "Avvocatura distrettuale di Stato di Milano",
        "role": "controparte",
        "pec_address": "ads.mi@mailcert.avvocaturastato.it",
        "fiscal_id": "97021490152",
    }
    presidio_id = str(service.create_candidate({
        "fascicolo_id": fascicolo.id,
        "source_message_id": "provvedimento-da-notificare",
        "source_effective_at": "2026-07-24T14:20:00+02:00",
        "trigger_type": "EXPLICIT_NOTIFICATION_ORDER",
        "notification_case": "decreto_fissazione",
        "rulepack_version": "pytest",
        "priority": "P1",
        "confidence": 1,
        "detection_reason": "Procedura notifica L. 53/1994 generata dal software.",
        "documents": [{"content_sha256": "a" * 64, "original_filename": "decreto.pdf"}],
        "recipients": [recipient],
    })["id"])
    sent_message_id = "<sent-notifica-jkobkrqc@example.test>"
    _sent(
        PecNotificationReconciler(repo),
        presidio_id=presidio_id,
        message_id=sent_message_id,
        recipient=recipient,
    )
    audit = PecAuditRepository(
        audit_db,
        tenant_id=tenant_id,
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
    )

    def _receipt(kind: str, message_id: str) -> str:
        label = "ACCETTAZIONE" if kind == "accettazione" else "CONSEGNA"
        msg = EmailMessage()
        msg["Subject"] = (
            f"{label}: Notificazione ai sensi della legge n. 53 - 1994 e succ. mod. "
            "[JQ203-L01] [Notifica_ID:JkObKrQc]"
        )
        msg["From"] = "postacert <postacert@pec.example.test>"
        msg["To"] = "studio@example.test"
        msg["Date"] = "Fri, 24 Jul 2026 14:31:00 +0200"
        msg["Message-ID"] = message_id
        msg["X-Riferimento-Message-ID"] = sent_message_id
        msg.set_content(f"Ricevuta di {kind} per la notificazione ai sensi della legge n. 53/1994.")
        msg.add_attachment(
            (
                "<postacert>"
                f"<tipo>{kind}</tipo>"
                "<msgid>sent-notifica-jkobkrqc@example.test</msgid>"
                "<destinatario>ads.mi@mailcert.avvocaturastato.it</destinatario>"
                "<data>2026-07-24T14:31:00+02:00</data>"
                "</postacert>"
            ),
            subtype="xml",
            filename="daticert.xml",
        )
        ingested = audit.ingest_mime(
            msg.as_bytes(policy=policy.SMTP),
            account_email="studio@example.test",
            folder="INBOX",
            imap_uid=message_id.strip("<>"),
        )
        audit.parse_and_store(ingested["id"], actor="pytest")
        result = audit.validate_message(ingested["id"], actor="pytest")
        assert result["notification_receipt_automation"]["matched"] is True
        assert result["notification_receipt_automation"]["fascicolo"]["ok"] is True
        return ingested["id"]

    rac_audit_id = _receipt("accettazione", "<rac-jkobkrqc@example.test>")
    rdac_audit_id = _receipt("avvenuta_consegna", "<rdac-jkobkrqc@example.test>")

    presidio = repo.get_presidio(presidio_id)
    assert presidio["status"] == PresidioStatus.DELIVERY_COMPLETE.value
    [recipient_row] = _recipient_rows(repo, presidio_id)
    assert recipient_row["sent_message_id"] == sent_message_id
    assert recipient_row["rac_message_id"] == "<rac-jkobkrqc@example.test>"
    assert recipient_row["rdac_message_id"] == "<rdac-jkobkrqc@example.test>"
    with repo.connection() as conn:
        roles = {
            row["document_role"]: row["fascicolo_document_id"]
            for row in conn.execute(
                """
                SELECT document_role, fascicolo_document_id
                FROM pec_legal_notification_documents
                WHERE tenant_id=? AND presidio_id=? AND document_role IN ('rac', 'rdac')
                """,
                (tenant_id, presidio_id),
            ).fetchall()
        }
    assert set(roles) == {"rac", "rdac"}
    saved = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs)).get(fascicolo.id)
    assert saved is not None
    assert sum("IUSENTRA_LEGAL_NOTIFICATION_RECEIPT" in doc.note for doc in saved.documenti) == 2
    assert sum("IUSENTRA_LEGAL_NOTIFICATION_RECEIPT" in activity.note for activity in saved.attivita) == 2
    assert any("receipt_kind: RAC" in doc.note for doc in saved.documenti)
    assert any("receipt_kind: RdAC" in doc.note for doc in saved.documenti)

    repeat = audit.validate_message(rdac_audit_id, actor="pytest-repeat")
    assert repeat["notification_receipt_automation"]["matched"] is True
    saved_repeat = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs)).get(fascicolo.id)
    assert saved_repeat is not None
    assert sum("IUSENTRA_LEGAL_NOTIFICATION_RECEIPT" in doc.note for doc in saved_repeat.documenti) == 2
    assert sum("IUSENTRA_LEGAL_NOTIFICATION_RECEIPT" in activity.note for activity in saved_repeat.attivita) == 2
    assert rac_audit_id != rdac_audit_id


@pytest.mark.parametrize("identity", [
    "pec", "cf", "assente", "pec_diversa", "cf_diverso", "soggetti", "omonimi", "discordante",
    "tredicesimo_non_notificato", "tredici_completi",
    "attore_omonimo", "proiezione_duplicata",
    "profilo_completo",
    "appello_parziale", "appello_completo", "appellato_senza_regola",
    "ruolo_ignoto_parziale", "ruolo_ignoto_completo",
])
def test_pipeline_chiude_sentenza_429_se_prova_notifica_gia_presente(tmp_path: Path, identity: str) -> None:
    from pct.pec_pipeline import canonical_json, sha256_json

    studio_db = tmp_path / "studio.db"
    with sqlite3.connect(str(studio_db)) as conn:
        conn.execute(
            """
            CREATE TABLE fascicoli (
                id TEXT PRIMARY KEY,
                documenti_json TEXT,
                attivita_json TEXT
            )
            """
        )
        conn.execute(
            "INSERT INTO fascicoli (id, documenti_json, attivita_json) VALUES (?, ?, ?)",
            (
                "C3565650",
                "[]",
                "[]",
            ),
        )

    audit = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="tenant-notifiche-test",
        fascicoli_db_path=studio_db,
    )
    msg = EmailMessage()
    msg["Subject"] = "Tribunale Ordinario di Padova Notificazione ai sensi del D.L. 179/2012"
    msg["From"] = "Cancelleria <tribunale.padova@giustiziacert.it>"
    msg["To"] = "studio@example.test"
    msg["Date"] = "Thu, 16 Jul 2026 13:01:03 +0200"
    msg["Message-ID"] = "<sentenza-429-presidio-proof@example.test>"
    msg.set_content(
        "SENTENZA A VERBALE (art. 127 ter cpc). Il Giudice decide la causa con sentenza "
        "a norma degli artt. 429 e 127ter cpc. Il Giudice, definitivamente decidendo, "
        "condanna il Ministero alle spese con distrazione in favore del procuratore antistatario."
    )
    if identity in {"appello_parziale", "appello_completo"}:
        msg.set_content(
            "Corte d'Appello di Padova - Sezione Lavoro. Decreto ex art. 435 c.p.c. "
            "Fissa l'udienza per il 10 settembre 2026. Ordina all'appellante di notificare "
            "il ricorso in appello e il decreto agli appellati."
        )

    ingest = audit.ingest_mime(msg.as_bytes(policy=policy.SMTP), account_email="studio@example.test", folder="INBOX", imap_uid="2")
    audit.parse_and_store(ingest["id"], actor="pytest")
    recipient_pec = "avvocatura.padova@avvocaturastato.it"
    recipient_cf = "12345678901"
    recipient = {"nome": "Ministero", "ruolo": "Resistente principale"}
    if identity in {"pec", "pec_diversa", "cf_diverso"}:
        recipient["pec"] = "altro-destinatario@example.test" if identity == "pec_diversa" else recipient_pec
    if identity in {"cf", "cf_diverso"}:
        recipient["codice_fiscale"] = "12345678902" if identity == "cf_diverso" else recipient_cf
    structured = []
    expected_recipients = {(recipient.get("pec", ""), recipient.get("codice_fiscale", ""))}
    if identity in {"soggetti", "omonimi", "discordante", "tredicesimo_non_notificato", "tredici_completi",
                    "attore_omonimo", "proiezione_duplicata", "profilo_completo",
                    "appello_parziale", "appello_completo", "appellato_senza_regola",
                    "ruolo_ignoto_parziale", "ruolo_ignoto_completo"}:
        structured = [dict(recipient, pec=recipient_pec, codice_fiscale=recipient_cf)]
        expected_recipients = {(recipient_pec, recipient_cf)}
        if identity in {"tredicesimo_non_notificato", "tredici_completi"}:
            structured.extend(dict(recipient, nome=f"Ministero {index}", pec=f"ente-{index}@example.test", codice_fiscale=str(12345678901 + index))
                              for index in range(2, 14))
            expected_recipients = {(item["pec"], item["codice_fiscale"]) for item in structured}
        elif identity == "omonimi":
            structured.append(dict(structured[0], codice_fiscale="12345678902"))
            expected_recipients.add((recipient_pec, "12345678902"))
            expected_recipients.add(("", ""))
        elif identity == "discordante":
            expected_recipients.add(("", ""))
        elif identity == "attore_omonimo":
            structured[0]["ruolo"] = "Attore principale"
            expected_recipients = {("", "")}
        elif identity == "proiezione_duplicata":
            expected_recipients.add(("", ""))
        elif identity == "profilo_completo":
            structured.append({"nome": "Cliente sintetico", "ruolo": "Ricorrente principale"})
        elif identity in {"appello_parziale", "appello_completo", "appellato_senza_regola",
                          "ruolo_ignoto_parziale", "ruolo_ignoto_completo"}:
            structured[0]["ruolo"] = "Convenuto principale"
            structured.append({"nome": "Parte distinta", "ruolo": "Consulente" if identity.startswith("ruolo_ignoto") else "Appellato principale",
                               "pec": "parte-distinta@example.test", "codice_fiscale": "12345678902"})
            expected_recipients.add(("parte-distinta@example.test", "12345678902"))
            if identity.startswith("ruolo_ignoto") or identity == "appellato_senza_regola":
                expected_recipients.add(("", ""))
    with audit.connect() as conn:
        previous = audit.latest_parsed_row(conn, ingest["id"])
        parsed = json.loads(previous["parsed_json"])
        # Versione acquisita del profilo sintetico: l'identità appartiene
        # alla parte, mai agli header di trasporto o a una somiglianza del nome.
        profile = parsed["procedural_profile"]
        profile["parti_processuali"] = [recipient] if not structured else [
            "Società diversa" if identity == "discordante" else "Ministero"]
        if identity == "proiezione_duplicata":
            profile["parti_processuali"].append("Ministero")
        elif identity in {"tredicesimo_non_notificato", "tredici_completi"}:
            profile["parti_processuali"] = [item["nome"] for item in structured]
        elif identity == "profilo_completo":
            profile["parti_processuali"] = ["Cliente sintetico", "Ministero"]
        elif identity in {"appello_parziale", "appello_completo", "appellato_senza_regola",
                          "ruolo_ignoto_parziale", "ruolo_ignoto_completo"}:
            profile["parti_processuali"] = structured
        profile["soggetti_parti"] = structured
        conn.execute(
            "INSERT INTO pec_parsed_versions "
            "(id,message_id,version,parser_version,parsed_json,parsed_sha256,created_at,created_by) "
            "VALUES (?,?,?,?,?,?,?,?)",
            ("profilo-identificato", ingest["id"], previous["version"] + 1, previous["parser_version"],
             canonical_json(parsed), sha256_json(parsed), previous["created_at"], "fixture-acquisizione-atti"),
        )
    notification_id = "notifica-sentenza-abc"
    sent_message_id = "notifica-sentenza-abc@pec.example.test"
    documents = [
        {
            "data_documento": "2026-07-16",
            "document_role": "notified_act",
            "notification_id": notification_id,
            "notified_source_message_id": ingest["id"],
        },
        {
            "data_documento": "2026-07-16",
            "document_role": "relata",
            "notification_id": notification_id,
            "notified_source_message_id": ingest["id"],
        },
    ]
    activities = [
        {
            "data": "2026-07-16",
            "event_type": "SENT_NOTIFICATION",
            "notification_id": notification_id,
            "message_id": sent_message_id,
            "recipient_pec": recipient_pec,
            "recipient_fiscal_id": recipient_cf,
            "legal_basis": "Legge 53/1994",
        },
        {
            "data": "2026-07-16",
            "receipt_kind": "RAC",
            "notification_id": notification_id,
            "sent_message_id": sent_message_id,
        },
        {
            "data": "2026-07-16",
            "receipt_kind": "RdAC",
            "notification_id": notification_id,
            "sent_message_id": sent_message_id,
            "recipient_pec": recipient_pec,
            "recipient_fiscal_id": recipient_cf,
        },
    ]
    if identity in {"tredicesimo_non_notificato", "tredici_completi", "appello_completo",
                    "appellato_senza_regola", "ruolo_ignoto_completo"}:
        # Il tredicesimo è una parte attesa anche quando non è mai stato
        # notificato: la completezza non può dipendere da un taglio di pagina.
        notified = structured[1:12] if identity == "tredicesimo_non_notificato" else structured[1:]
        for index, person in enumerate(notified, start=2):
            message_id = f"notifica-sentenza-{index}@pec.example.test"
            for record in list(activities[:3]):
                item = dict(record, recipient_pec=person["pec"], recipient_fiscal_id=person["codice_fiscale"])
                item["message_id" if item.get("event_type") else "sent_message_id"] = message_id
                activities.append(item)
    with sqlite3.connect(str(studio_db)) as conn:
        conn.execute(
            "UPDATE fascicoli SET documenti_json=?, attivita_json=? WHERE id=?",
            (json.dumps(documents), json.dumps(activities), "C3565650"),
        )
    with audit.connect() as conn:
        conn.execute(
            "UPDATE pec_messages SET linked_fascicolo_id=?, status=? WHERE tenant_id=? AND id=?",
            ("C3565650", "linked", audit.tenant_id, ingest["id"]),
        )

    result = audit.validate_message(ingest["id"], actor="pytest")
    assert result["notification_presidia"]["created"] == 1

    with audit.connect() as conn:
        rows = conn.execute(
            "SELECT id, status, notification_case, resolution_code, human_review_required "
            "FROM pec_legal_notification_presidia WHERE tenant_id=?",
            (audit.tenant_id,),
        ).fetchall()
        assert len(rows) == 1
        completed = identity in {"pec", "cf", "soggetti", "tredici_completi", "profilo_completo", "appello_completo"}
        assert rows[0]["status"] == (PresidioStatus.CLOSED if completed else PresidioStatus.DETECTED).value
        assert rows[0]["notification_case"] == ("explicit_order" if identity.startswith("appello_") else "judgment_to_notify_review")
        assert rows[0]["resolution_code"] == ("proof_already_present" if completed else "")
        if not completed:
            assert bool(rows[0]["human_review_required"])
        saved = conn.execute(
            "SELECT pec_address, fiscal_id FROM pec_legal_notification_recipients WHERE tenant_id=? AND presidio_id=?",
            (audit.tenant_id, rows[0]["id"]),
        ).fetchall()
        assert {(item["pec_address"], item["fiscal_id"]) for item in saved} == expected_recipients
        [event] = conn.execute("SELECT event_json FROM pec_legal_events WHERE tenant_id=? AND message_id=?",
                               (audit.tenant_id, ingest["id"])).fetchall()
        event_data = json.loads(event[0])
        parties = event_data["procedimento"]
        assert parties["parti"] == profile["parti_processuali"]
        assert parties["soggetti_parti"] == structured
        if identity.startswith("appello_"):
            [candidate] = [item for item in event_data["notifications"] if item.get("creates_notification_candidate")]
            assert {item["code"] for item in candidate["recipient_policies"]} == {
                "LAV_435_NOTIFICA_DIECI_GIORNI", "LAV_435_NOTIFICA_VENTICINQUE_GIORNI",
            }


@pytest.mark.parametrize("source_case", ["altro_allegato", "fonti_omonime"])
def test_policy_destinatari_non_si_trasferisce_da_una_fonte_diversa_o_ambigua(tmp_path, source_case):
    from pct.pec_legal_event_understanding import build_legal_event_understanding

    generic_order = "Il Giudice ordina di notificare il provvedimento alle parti indicate."
    appeal_order = ("Corte d'Appello - Sezione Lavoro. Decreto ex art. 435 c.p.c. "
                    "Fissa l'udienza per il 10 settembre 2026. Ordina all'appellante di notificare "
                    "il ricorso in appello e il decreto agli appellati.")
    attachments = [{"filename": "decreto.pdf", "text": appeal_order}]
    if source_case == "altro_allegato":
        attachments[0]["source_role"] = "previous_act"
    else:
        attachments.append({"filename": "decreto.pdf", "text": generic_order})
    parties = [
        {"nome": "Convenuto sintetico", "ruolo": "Convenuto", "pec": "convenuto@example.test"},
        {"nome": "Appellato sintetico", "ruolo": "Appellato", "pec": "appellato@example.test"},
    ]
    understanding = build_legal_event_understanding({
        "headers": {"date": "2026-07-16T13:00:00+02:00"},
        "body_text": generic_order if source_case == "altro_allegato" else "",
        "attachments": attachments, "procedural_profile": {"soggetti_parti": parties},
    }, {})
    [candidate] = [item for item in understanding["notifications"] if item.get("creates_notification_candidate")]
    assert not candidate.get("recipient_policies")
    audit = PecAuditRepository(tmp_path / "pec.sqlite", tenant_id="tenant-notifiche-test")
    recipients = audit._notification_candidate_recipients(understanding, candidate)
    assert {item.get("pec_address", "") for item in recipients} == {
        "convenuto@example.test", "appellato@example.test", "",
    }


def test_due_notifiche_indipendenti_nello_stesso_fascicolo_non_chiudono_un_terzo_atto(tmp_path: Path) -> None:
    studio_db = tmp_path / "studio.db"

    def _chain(notification_id: str, act_message_id: str, recipient: str) -> tuple[list[dict], list[dict]]:
        sent_message_id = f"{notification_id}@pec.example.test"
        documents = [
            {
                "data_documento": "2026-07-17",
                "nome": f"Sentenza {notification_id}.pdf",
                "document_role": "notified_act",
                "notification_id": notification_id,
                "notified_source_message_id": act_message_id,
            },
            {
                "data_documento": "2026-07-17",
                "nome": f"Relata {notification_id}.pdf",
                "document_role": "relata",
                "notification_id": notification_id,
                "notified_source_message_id": act_message_id,
            },
        ]
        activities = [
            {
                "data": "2026-07-17",
                "titolo": "Notificazione ai sensi della Legge 53/1994",
                "event_type": "SENT_NOTIFICATION",
                "notification_id": notification_id,
                "message_id": sent_message_id,
                "recipient_pec": recipient,
                "legal_basis": "Legge 53/1994",
            },
            {
                "data": "2026-07-17",
                "receipt_kind": "RAC",
                "notification_id": notification_id,
                "sent_message_id": sent_message_id,
            },
            {
                "data": "2026-07-17",
                "titolo": "Ricevuta completa di avvenuta consegna",
                "receipt_kind": "RdAC",
                "notification_id": notification_id,
                "sent_message_id": sent_message_id,
                "recipient_pec": recipient,
            },
        ]
        return documents, activities

    documents_a, activities_a = _chain("notifica-a", "atto-c-corrente", "destinatario-a@example.test")
    documents_b, activities_b = _chain("notifica-b", "atto-c-corrente", "destinatario-b@example.test")
    documents_a.append({
        "id": "deposito-a", "data_documento": "2026-07-18", "document_role": "proof_deposit_receipt",
        "notification_id": "notifica-a",
    })
    with sqlite3.connect(str(studio_db)) as conn:
        conn.execute(
            """
            CREATE TABLE fascicoli (
                id TEXT PRIMARY KEY,
                documenti_json TEXT,
                attivita_json TEXT
            )
            """
        )
        conn.execute(
            "INSERT INTO fascicoli (id, documenti_json, attivita_json) VALUES (?, ?, ?)",
            (
                "FASC-DUE-NOTIFICHE",
                json.dumps([*documents_a, *documents_b]),
                json.dumps([*activities_a, *activities_b]),
            ),
        )

    audit = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="tenant-notifiche-test",
        fascicoli_db_path=studio_db,
    )
    proof = audit._notification_complete_proof_from_fascicolo(
        fascicolo_id="FASC-DUE-NOTIFICHE",
        source_effective_at="2026-07-16T13:01:03+02:00",
        source_message_id="atto-c-corrente",
        candidate_documents=[],
        candidate_recipients=[{"pec_address": "destinatario-c@example.test"}],
    )

    assert proof == {}

    for recipient, depositi in (("a", ["deposito-a"]), ("b", [])):
        parameters = dict(
            fascicolo_id="FASC-DUE-NOTIFICHE",
            source_effective_at="2026-07-16T13:01:03+02:00",
            source_message_id="atto-c-corrente",
            candidate_recipients=[{"pec_address": f"destinatario-{recipient}@example.test"}],
        )
        result = audit._notification_complete_proof_from_fascicolo(**parameters)
        assert result["complete_proof"]
        assert result["proof_deposit_ids"] == depositi
        assert bool(audit._notification_complete_proof_from_fascicolo(**parameters, require_deposit=True)) == bool(depositi)


def test_stessa_notifica_due_destinatari_con_una_sola_rdac_resta_aperta(tmp_path: Path) -> None:
    studio_db = tmp_path / "studio.db"
    source_message_id = "atto-multi-destinatario"
    notification_id = "notifica-multi-destinatario"
    recipient_a = "destinatario-a@example.test"
    recipient_b = "destinatario-b@example.test"
    documents = [
        {
            "data_documento": "2026-07-17",
            "document_role": "notified_act",
            "notification_id": notification_id,
            "notified_source_message_id": source_message_id,
        },
        {
            "data_documento": "2026-07-17",
            "document_role": "relata",
            "notification_id": notification_id,
            "notified_source_message_id": source_message_id,
        },
    ]
    activities = [
        {
            "data": "2026-07-17",
            "event_type": "SENT_NOTIFICATION",
            "notification_id": notification_id,
            "message_id": "invio-a@example.test",
            "recipient_pec": recipient_a,
            "legal_basis": "Legge 53/1994",
        },
        {
            "data": "2026-07-17",
            "event_type": "SENT_NOTIFICATION",
            "notification_id": notification_id,
            "message_id": "invio-b@example.test",
            "recipient_pec": recipient_b,
            "legal_basis": "Legge 53/1994",
        },
        {
            "data": "2026-07-17",
            "receipt_kind": "RAC",
            "notification_id": notification_id,
            "sent_message_id": "invio-a@example.test",
        },
        {
            "data": "2026-07-17",
            "receipt_kind": "RAC",
            "notification_id": notification_id,
            "sent_message_id": "invio-b@example.test",
        },
        {
            "data": "2026-07-17",
            "receipt_kind": "RdAC",
            "notification_id": notification_id,
            "sent_message_id": "invio-a@example.test",
            "recipient_pec": recipient_a,
        },
    ]
    with sqlite3.connect(str(studio_db)) as conn:
        conn.execute(
            """
            CREATE TABLE fascicoli (
                id TEXT PRIMARY KEY,
                documenti_json TEXT,
                attivita_json TEXT
            )
            """
        )
        conn.execute(
            "INSERT INTO fascicoli (id, documenti_json, attivita_json) VALUES (?, ?, ?)",
            (
                "FASC-MULTI-DESTINATARIO",
                json.dumps(documents),
                json.dumps(activities),
            ),
        )

    audit = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="tenant-notifiche-test",
        fascicoli_db_path=studio_db,
    )
    proof = audit._notification_complete_proof_from_fascicolo(
        fascicolo_id="FASC-MULTI-DESTINATARIO",
        source_effective_at="2026-07-16T13:01:03+02:00",
        source_message_id=source_message_id,
        candidate_documents=[],
        candidate_recipients=[
            {"pec_address": recipient_a},
            {"pec_address": recipient_b},
        ],
    )
    decision = classify_historical_record(
        {
            "source_effective_at": "2026-07-16T13:01:03+02:00",
            "live_pec_operational_event": True,
            "trigger_type": "EXPLICIT_NOTIFICATION_ORDER",
            "notification_case": "judgment_to_notify_review",
            "complete_proof": bool(proof),
        }
    )

    assert proof == {}
    assert decision.status == PresidioStatus.DETECTED


def test_filtro_canale_non_pec_comprende_i_due_alias(tmp_path: Path) -> None:
    # NOT-10 (03/11/2026): il canale «Non PEC» compariva due volte nel filtro (non_pec e nonpec).
    repo = _repo(tmp_path)
    service = NotificationPresidioService(repo)
    destinatario = {"name": "Destinatario Prova", "pec_address": "prova@pec.example", "role": "controparte"}
    presidio_id = _candidate(service, recipients=[destinatario])
    with repo.connection() as conn:
        conn.execute("UPDATE pec_legal_notification_presidia SET channel='nonpec' WHERE id=?", (presidio_id,))
        conn.commit()
    ids = [str(item["id"]) for item in repo.list_presidia(channel="non_pec").to_public_dict()["items"]]
    assert ids == [presidio_id]
    assert repo.list_presidia(channel="pec").to_public_dict()["items"] == []


def test_bozza_relata_riapribile_solo_nello_studio_e_fascicolo_del_presidio(tmp_path, monkeypatch):
    from web.services import notification_presidia_drafts as drafts

    repo = _repo(tmp_path)
    presidio_id = _candidate(NotificationPresidioService(repo), recipients=[{"name": "Controparte", "role": "controparte"}])
    monkeypatch.setattr(drafts, "build_notification_presidio_repository", lambda **_: repo)
    draft = {"practiceId": "FASC-001", "relataText": "Prima bozza"}
    assert drafts.load_presidio_draft(presidio_id, "FASC-001") is None
    assert not drafts.save_presidio_draft(presidio_id, draft)

    with repo.connection() as conn:
        conn.execute(
            "UPDATE pec_legal_notification_presidia SET status = 'NOTIFICATION_CONFIRMED' WHERE tenant_id = ? AND id = ?",
            (repo.tenant_id, presidio_id),
        )

    repo.upsert_document(presidio_id, {
        "document_role": "office_pec_copy", "fascicolo_document_id": "COPIA-01",
        "content_sha256": "b" * 64, "original_filename": "Copia PEC.pdf", "authoritative": True,
    })
    assert not drafts.save_presidio_draft(presidio_id, draft)
    repo.upsert_document(presidio_id, {
        "document_role": "portal_original", "fascicolo_document_id": "ORIGINALE-01",
        "content_sha256": "c" * 64, "original_filename": "Originale PST.pdf", "authoritative": True,
    })
    assert not drafts.save_presidio_draft(presidio_id, {**draft, "practiceId": "altro-fascicolo"})
    assert drafts.save_presidio_draft(presidio_id, draft)
    aggiornata = {**draft, "relataText": "Bozza aggiornata"}
    assert drafts.save_presidio_draft(presidio_id, aggiornata)
    assert drafts.load_presidio_draft(presidio_id, "FASC-001") == {**aggiornata, "presidioId": presidio_id}
    assert drafts.load_presidio_draft(presidio_id, "altro-fascicolo") is None

    altro_studio = NotificationPresidioRepository(repo.db_path, tenant_id="altro-studio", read_only=True)
    monkeypatch.setattr(drafts, "build_notification_presidio_repository", lambda **_: altro_studio)
    assert drafts.load_presidio_draft(presidio_id, "FASC-001") is None


@pytest.mark.parametrize("prova_storica", [False, True])
def test_rettifica_del_presidio_solo_con_pec_e_duplicato_coerenti(tmp_path, prova_storica):
    repo = _repo(tmp_path)
    service = NotificationPresidioService(repo)
    erroneo = _candidate(service, recipients=[{"name": "Ministero", "role": "controparte"}])
    if prova_storica:
        repo.transition(erroneo, "PROOF_DEPOSITED", actor="test", reason="prova",
                        evidence={"source": "fascicolo_notification_relata"}, idempotency_key="storico")
    with repo.connection() as conn:
        conn.execute("CREATE TABLE pec_messages (tenant_id TEXT, id TEXT, linked_fascicolo_id TEXT)")
        conn.execute("INSERT INTO pec_messages VALUES (?,?,?)",
                     (repo.tenant_id, "ordine-notifica-001", "FASC-002"))
    source = {
        "fascicolo_id": "FASC-002", "source_message_id": "ordine-notifica-001",
        "source_effective_at": "2026-07-20T10:00:00+02:00", "trigger_type": "EXPLICIT_NOTIFICATION_ORDER",
        "notification_case": "notifica_l53", "rulepack_version": "legal-notification-rulepack-v1",
        "documents": [{"content_sha256": "a" * 64, "document_role": "notified_act"}],
        "recipients": [{"name": "Ministero", "role": "controparte"}],
    }
    with pytest.raises(ValueError, match="fascicolo della PEC"):
        service.create_candidate({**source, "fascicolo_id": "FASC-003"})
    corretto = service.create_candidate(source)["id"]
    if not prova_storica:
        with pytest.raises(ValueError, match="fascicolo della PEC"):
            repo.transition(erroneo, "PROOF_DEPOSITED", actor="test", reason="prova",
                            evidence={}, idempotency_key="prova-errata")
    with pytest.raises(ValueError, match="Rettifica"):
        repo.annulla_presidio_sul_fascicolo_errato(corretto, erroneo, actor="test")
    assert repo.annulla_presidio_sul_fascicolo_errato(erroneo, corretto, actor="test").inserted
    assert not repo.annulla_presidio_sul_fascicolo_errato(erroneo, corretto, actor="test").inserted
    assert repo.get_presidio(erroneo)["status"] == "CANCELLED"
    assert repo.get_presidio(corretto)["status"] == "DETECTED"
    assert repo.verify_transition_chain(erroneo)["ok"]


def test_lex_presa_in_carico_protegge_assegnazione_successiva(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from flask import Flask, g

    from lex.http_notifiche_legali import notifiche_legali_http_payload

    repo = _repo(tmp_path)
    pid = _candidate(NotificationPresidioService(repo), recipients=[{"name": "Destinatario QA", "role": "controparte"}])
    monkeypatch.setattr("lex.fascicolo_accesso.fascicolo_accessibile", lambda fid: fid)
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: str(tmp_path / "letture.json"))
    monkeypatch.setattr("web.services.notification_presidia_runtime.assert_notification_presidia_enabled", lambda: None)
    monkeypatch.setattr("web.services.notification_presidia_runtime.build_notification_presidio_repository", lambda **_kw: repo)
    monkeypatch.setattr("web.services.notification_presidia_payloads.build_presidio_detail_payload",
                        lambda repo, pid: {"presidio": repo.get_presidio(pid)})
    app = Flask(__name__)
    app.secret_key = "qa"

    def prepara():
        risposta = notifiche_legali_http_payload(f"Prendi in carico il presidio ID {pid} del fascicolo ID FASC-001")
        return risposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]

    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="lex-qa", username="avvocato.qa", ha_permesso=lambda _p: True)
        conferma = prepara()
        assert not repo.get_presidio(pid)["assigned_user_id"]
        repo.assign_presidio(pid, "altro-operatore", actor="studio")
        assert "è cambiata" in notifiche_legali_http_payload(conferma)["answer"]
        assert repo.get_presidio(pid)["assigned_user_id"] == "altro-operatore"
        valida = prepara()
        discordante = valida.replace("presa in carico", "assegnazione")
        assert "non corrisponde" in notifiche_legali_http_payload(discordante)["answer"]
        assert repo.get_presidio(pid)["assigned_user_id"] == "altro-operatore"
        assert "Presidio preso in carico." in notifiche_legali_http_payload(valida)["answer"]
        assert repo.get_presidio(pid)["assigned_user_id"] == "avvocato.qa"
        assert "non è più disponibile" in notifiche_legali_http_payload(valida)["answer"]

        collega = SimpleNamespace(username="collega.qa", ha_permesso=lambda _p: True)
        attivi = [collega]
        monkeypatch.setattr("web.helpers.get_utenti", lambda: SimpleNamespace(tutti=lambda **_kw: attivi))
        domanda = f"Assegna il presidio ID {pid} del fascicolo ID FASC-001 all’utente collega.qa."
        scheda, = notifiche_legali_http_payload(domanda)["lex_unified_chat"]["renderer_blocks"]
        proposta, = scheda["actions"]
        assert repo.get_presidio(pid)["assigned_user_id"] == "avvocato.qa"
        attivi.clear()
        assert "non è disponibile" in notifiche_legali_http_payload(proposta["prompt"])["answer"]
        assert repo.get_presidio(pid)["assigned_user_id"] == "avvocato.qa"
        attivi.append(collega)
        assert "Presidio assegnato a collega.qa." in notifiche_legali_http_payload(proposta["prompt"])["answer"]
        assert repo.get_presidio(pid)["assigned_user_id"] == "collega.qa"

        documento = SimpleNamespace(id="D1", nome="Prova collegabile.pdf", hash_sha256="b" * 64)
        fascicolo = SimpleNamespace(id="FASC-001", titolo="Fascicolo QA", documenti=[documento])
        monkeypatch.setattr("web.helpers.get_fascicoli", lambda: None)
        monkeypatch.setattr("lex.http_notifiche_legali.fascicoli_per_riferimento", lambda _g, _r: [fascicolo])
        domanda = f"Collega il documento ID D1 al presidio ID {pid} del fascicolo ID FASC-001"

        def proposta_collegamento():
            risposta = notifiche_legali_http_payload(domanda)
            [azione] = risposta["lex_unified_chat"]["renderer_blocks"][0]["actions"]
            assert azione["kind"] == "mutation" and azione["requires_confirmation"]
            return azione["prompt"]

        assert "non è presente" in notifiche_legali_http_payload(domanda.replace("ID D1", "ID D2"))["answer"]
        collegamento = proposta_collegamento()
        documento.hash_sha256 = "c" * 64
        assert "Il documento è cambiato" in notifiche_legali_http_payload(collegamento)["answer"]
        assert "Documento collegato" in notifiche_legali_http_payload(proposta_collegamento())["answer"]
        with repo.connection() as conn:
            righe = conn.execute(
                "SELECT document_role, content_sha256 FROM pec_legal_notification_documents "
                "WHERE presidio_id=? AND fascicolo_document_id=?", (pid, "D1"),
            ).fetchall()
        assert [tuple(riga) for riga in righe] == [("notified_act", "c" * 64)]
        monkeypatch.setattr("lex.http_notifiche_legali.fascicoli_per_riferimento", lambda *_args: [fascicolo])
        monkeypatch.setattr("web.services.notification_presidia_runtime.legal_notification_presidia_rollout",
                            lambda **_kwargs: {"enabled": True})
        generale = "Mostra le notifiche legali del fascicolo ID FASC-001"
        riepilogo = notifiche_legali_http_payload(generale)
        scheda_presidio, = riepilogo["lex_unified_chat"]["renderer_blocks"]
        assert scheda_presidio["subtitle"] == f"ID {pid}"
        assert "Pagina 1" in riepilogo["answer"]
        assert "disponibili in una sola pagina" in notifiche_legali_http_payload(generale + " pagina 2")["answer"]

        comando = f"Mostra presidio ID {pid} del fascicolo ID FASC-001"
        dettaglio = notifiche_legali_http_payload(comando)["lex_unified_chat"]["renderer_blocks"]
        scheda, azioni = dettaglio
        assert {"label": "Consegne PEC collegate", "value": "0 di 1 richieste"} in scheda["fields"]
        assert any(campo["label"] == "Destinatario QA" for campo in scheda["fields"])
        assert [a["label"] for a in azioni["items"]] == ["Mostra evidenze", "Mostra storico", "Mostra documenti"]
        assert "una sola pagina" in notifiche_legali_http_payload(comando + " pagina 2")["answer"]

        elenco = notifiche_legali_http_payload(f"Mostra i documenti del presidio ID {pid} del fascicolo ID FASC-001")
        collegato = next(blocco for blocco in elenco["lex_unified_chat"]["renderer_blocks"] if blocco["subtitle"] == "ID D1")
        assert [azione["href"] for azione in collegato["actions"]] == [
            "/fascicoli/FASC-001/documenti/D1/visualizza", "/fascicoli/FASC-001/documenti/D1/scarica",
        ]

        richiesta = (
            f"Segna la notifica non necessaria per il presidio ID {pid} del fascicolo ID FASC-001; "
            "motivazione: Decisione sintetica verificata dall’operatore"
        )

        def prepara_decisione():
            return notifiche_legali_http_payload(richiesta)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]

        decisione = prepara_decisione()
        repo.transition(pid, "NEEDS_REVIEW", actor="studio", reason="Verifica successiva", evidence={}, idempotency_key="test-revisione")
        assert "Stato atteso" in notifiche_legali_http_payload(decisione)["answer"]
        assert repo.get_presidio(pid)["status"] == "NEEDS_REVIEW"
        valida = prepara_decisione()
        discordante = valida.replace("notifica non necessaria", "notifica necessaria")
        assert "non corrisponde" in notifiche_legali_http_payload(discordante)["answer"]
        assert repo.get_presidio(pid)["status"] == "NEEDS_REVIEW"
        assert "Notifica registrata come non necessaria." in notifiche_legali_http_payload(valida)["answer"]
        assert repo.get_presidio(pid)["status"] == "NOT_REQUIRED"
        assert repo.verify_transition_chain(pid)["ok"]


@pytest.mark.parametrize("prova_presente", [False, True])
def test_lex_conferma_notifica_rispetta_riconciliazione(tmp_path, monkeypatch, prova_presente):
    from types import SimpleNamespace
    from flask import Flask, g
    from lex.http_notifiche_legali import notifiche_legali_http_payload

    repo = _repo(tmp_path)
    pid = _candidate(NotificationPresidioService(repo), recipients=[{"name": "Destinatario QA", "role": "controparte"}])
    monkeypatch.setattr("lex.fascicolo_accesso.fascicolo_accessibile", lambda fid: fid)
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: str(tmp_path / "letture.json"))
    monkeypatch.setattr("web.services.notification_presidia_runtime.assert_notification_presidia_enabled", lambda: None)
    monkeypatch.setattr("web.services.notification_presidia_runtime.build_notification_presidio_repository", lambda **_kw: repo)
    stato_iniziale = repo.get_presidio(pid)["status"]
    monkeypatch.setattr(
        "web.services.notification_presidia_fascicolo_reconciliation.reconcile_presidio_with_fascicolo_notification_proof",
        lambda *_args, **_kw: {"status": "PROOF_DEPOSITED" if prova_presente else stato_iniziale},
    )
    monkeypatch.setattr(
        "web.services.notification_presidia_payloads.build_presidio_detail_payload",
        lambda repo, pid: {"presidio": {"status": "PROOF_DEPOSITED"} if prova_presente else repo.get_presidio(pid)},
    )
    app = Flask(__name__)
    app.secret_key = "qa"
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="lex-qa", username="avvocato.qa", ha_permesso=lambda _p: True)
        for azione, tipo in (("Riprova l’elaborazione", "retry"), ("Riconcilia le ricevute", "reconcile_unmatched")):
            proposta_coda = notifiche_legali_http_payload(f"{azione} del presidio ID {pid} del fascicolo ID FASC-001")
            comando_coda = proposta_coda["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
            scambio = (comando_coda.replace("nuovo tentativo", "riconciliazione") if tipo == "retry"
                       else comando_coda.replace("riconciliazione", "nuovo tentativo"))
            assert "non corrisponde all’azione proposta" in notifiche_legali_http_payload(scambio)["answer"]
            esito_coda = notifiche_legali_http_payload(comando_coda)
            if prova_presente and tipo == "reconcile_unmatched":
                assert "prova di notifica già depositata" in esito_coda["answer"]
            else:
                scheda, = esito_coda["lex_unified_chat"]["renderer_blocks"]
                job = next(campo["value"] for campo in scheda["fields"] if campo["label"] == "ID elaborazione")
                with repo.connection() as conn:
                    riga = conn.execute("SELECT job_type, status FROM pec_legal_notification_jobs WHERE id=?", (job,)).fetchone()
                assert tuple(riga) == (tipo, "queued")
                if tipo == "retry":
                    from pct.pec_notification_presidio import NotificationPresidioWorkQueue
                    from lex import http_notifiche_legali as lex

                    monkeypatch.setattr(lex, "fascicoli_per_riferimento",
                                        lambda *_args: [SimpleNamespace(id="FASC-001", titolo="QA")])
                    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: None)
                    monkeypatch.setattr("web.services.notification_presidia_runtime.legal_notification_presidia_rollout",
                                        lambda **_kw: {"enabled": True})
                    prompt_stato = scheda["actions"][0]["prompt"]
                    def stato():
                        blocchi = notifiche_legali_http_payload(prompt_stato)["lex_unified_chat"]["renderer_blocks"]
                        return next(campo["value"] for campo in blocchi[0]["fields"] if campo["label"] == "Stato")

                    assert stato() == "In coda"
                    assert "non è disponibile per il presidio indicato" in notifiche_legali_http_payload(
                        prompt_stato.replace(job, "00000000-0000-4000-8000-000000000000")
                    )["answer"]
                    assert "Non ho trovato il presidio nel fascicolo indicato" in notifiche_legali_http_payload(
                        prompt_stato.replace(pid, "presidio-estraneo")
                    )["answer"]
                    coda = NotificationPresidioWorkQueue(repo)
                    assert coda.claim_next_job("test-worker", job_types=["retry"])["id"] == job
                    assert stato() == "In corso"
                    assert coda.complete(job, worker_id="test-worker")
                    assert stato() == "Completata"

            assert "non è più disponibile" in notifiche_legali_http_payload(comando_coda)["answer"]

        proposta = notifiche_legali_http_payload(
            f"Segna la notifica necessaria per il presidio ID {pid} del fascicolo ID FASC-001; "
            "motivazione: Decisione sintetica dell’operatore",
        )
        comando = proposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        assert repo.get_presidio(pid)["status"] == stato_iniziale
        esito = notifiche_legali_http_payload(comando)["answer"]
        if prova_presente:
            assert "prova di notifica già depositata" in esito
            assert repo.get_presidio(pid)["status"] != "NOTIFICATION_CONFIRMED"
        else:
            assert "Notifica registrata come necessaria." in esito
            assert repo.get_presidio(pid)["status"] == "NOTIFICATION_CONFIRMED"
            rettifica = (
                f"Rettifica la decisione del presidio ID {pid} del fascicolo ID FASC-001 a NEEDS_REVIEW; "
                "motivazione: Decisione da rivalutare dopo verifica"
            )
            bozza = notifiche_legali_http_payload(rettifica)
            token = bozza["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
            assert repo.get_presidio(pid)["status"] == "NOTIFICATION_CONFIRMED"
            assert "Decisione del presidio rettificata." in notifiche_legali_http_payload(token)["answer"]
            assert repo.get_presidio(pid)["status"] == "NEEDS_REVIEW"

            repo.transition(pid, "NOTIFICATION_CONFIRMED", actor="studio", reason="Verifica successiva",
                            evidence={}, idempotency_key="test-nuova-conferma")
            bozza = notifiche_legali_http_payload(rettifica)
            token = bozza["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
            repo.upsert_document(pid, {
                "document_role": "sent_pec", "content_sha256": "b" * 64, "original_filename": "invio.eml",
            })
            assert "sono già presenti prove" in notifiche_legali_http_payload(token)["answer"]
            assert repo.get_presidio(pid)["status"] == "NOTIFICATION_CONFIRMED"
