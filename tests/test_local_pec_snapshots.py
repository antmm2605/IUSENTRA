"""Contratto dello snapshot nativo: SQL temporaneo, nessun SMTP o archivio reale."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
import uuid

import pytest

from pct.pec_notification_presidio.repository import NotificationPresidioRepository
from pct.pec_notification_presidio.local_send_contract import SnapshotBusy, SnapshotError
from pct.pec_notification_presidio.local_send_schema import (
    SnapshotSchemaNotPrepared, install,
)
from pct.pec_notification_presidio.local_send_snapshots import LocalSendSnapshotRepository
from web.services.local_pec_snapshot_runtime import (
    confirm_local_pec_snapshot, list_case_sent_originals, prepare_local_pec_snapshot,
    read_case_sent_original,
)

ORIGINAL = b"%PDF-1.7\nOriginale firmato sinteticamente\x00\xff\n%%EOF"


@pytest.fixture(params=["sqlite", "postgresql"] if os.getenv("IUSENTRA_TEST_PG_DSN") else ["sqlite"])
def native(tmp_path, request):
    dsn = ""
    admin = None
    schema = ""
    if request.param == "postgresql":
        import psycopg2
        from psycopg2.extensions import make_dsn
        schema = "local_send_" + uuid.uuid4().hex
        admin = psycopg2.connect(os.environ["IUSENTRA_TEST_PG_DSN"])
        admin.autocommit = True
        with admin.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{schema}"')
        dsn = make_dsn(os.environ["IUSENTRA_TEST_PG_DSN"], options=f"-c search_path={schema}")
    repository = NotificationPresidioRepository(
        tmp_path / "pec.sqlite", tenant_id="studio-a", postgres_dsn=dsn)
    try:
        with repository.connection() as conn:
            install(conn, postgres=bool(dsn))
        yield repository
    finally:
        repository.close()
        if admin is not None:
            with admin.cursor() as cursor:
                cursor.execute(f'DROP SCHEMA "{schema}" CASCADE')
            admin.close()


def context(*, body=ORIGINAL, recipients=None):
    recipients = recipients or [{"pec": "parte@example.test", "name": "Parte",
                                  "fiscalId": "CODICEFISCALE01", "role": "convenuto"}]
    fingerprint = hashlib.sha256(body).hexdigest()
    attachment = {"id": "atto", "documentId": "doc-1", "filename": "atto.pdf.p7m",
                  "mime_type": "application/pkcs7-mime", "sha256": fingerprint,
                  "size_bytes": len(body), "content_base64": base64.b64encode(body).decode(),
                  "role": "notified_act", "studioTelematicoDisplayName": "Atto (originale notificato).p7m"}
    return {
        "fascicoloId": "fascicolo-a", "fascicoloLabel": "Fascicolo sintetico",
        "payload": {"notificationId": "notifica-1"},
        "resultPayload": {"notificationId": "notifica-1"},
        "deliveryPlan": {"notificationId": "notifica-1", "recipients": recipients},
        "attachments": [{k: v for k, v in attachment.items() if k != "content_base64"}],
        "documents": [{"document_role": "notified_act", "fascicolo_document_id": "doc-1",
                       "content_sha256": fingerprint, "outer_sha256": fingerprint,
                       "original_filename": attachment["filename"], "document_version": "1"}],
        "localMessages": [{
            "id": "locale-1", "notificationId": "notifica-1", "recipients": recipients,
            "payload": {"from": "studio@example.test", "to": [r["pec"] for r in recipients],
                        "attachments": [attachment], "subject": "Notifica sintetica", "body": "Prova"},
        }],
    }


def prepared(native, **kwargs):
    return prepare_local_pec_snapshot(native, context=context(**kwargs), actor_id="avvocato-a")


def result(prepared_context, *, local_id="locale-1", message_id="<invio-1@example.test>"):
    message = next(m for m in prepared_context["localMessages"] if m["id"] == local_id)
    plan = message["payload"]["iusentraPlan"]
    attachments = message["payload"]["attachments"]
    stamp = "2026-12-09T09:30:00+00:00"
    return {"localMessageId": local_id, "messageId": message_id, "sentAt": stamp,
            "sendEvidence": {
                "schemaVersion": 1, "messageId": message_id, "planId": plan["id"], "planSha256": plan["sha256"],
                "localMessageId": local_id, "notificationId": "notifica-1",
                "senderPec": "studio@example.test", "recipientPecs": message["payload"]["to"],
                "observedAt": stamp, "timestampSource": "local_signer_smtp_ack",
                "attachments": [{"filename": a["filename"], "sha256": a["sha256"],
                                 "sizeBytes": a["size_bytes"], "mimeType": a["mime_type"]}
                                for a in attachments],
            }}


def confirm(native, plan, rows, register=lambda context, sent: {"presidioId": "presidio-1"}, **kwargs):
    return confirm_local_pec_snapshot(
        native, actor_id=kwargs.get("actor_id", "avvocato-a"),
        fascicolo_id=kwargs.get("fascicolo_id", "fascicolo-a"),
        plan_id=plan["resultPayload"]["snapshotPlanId"],
        plan_sha256=plan["resultPayload"]["snapshotPlanSha256"],
        notification_id="notifica-1", results=rows, register=register)


def counts(native):
    with native.connection() as conn:
        return {name: conn.execute(f"SELECT COUNT(*) FROM pec_local_send_{name}").fetchone()[0]
                for name in ("plans", "blobs", "results")}


def test_prepare_freezes_bytes_and_is_idempotent_without_credentials(native):
    source = context()
    source["localMessages"][0]["payload"]["password"] = "non-conservare"
    first = prepare_local_pec_snapshot(native, context=source, actor_id="avvocato-a")
    second = prepare_local_pec_snapshot(native, context=source, actor_id="avvocato-a")
    assert first["resultPayload"]["snapshotPlanId"] == second["resultPayload"]["snapshotPlanId"]
    assert counts(native) == {"plans": 1, "blobs": 1, "results": 0}
    with native.connection() as conn:
        stored = conn.execute("SELECT context_json FROM pec_local_send_plans").fetchone()[0]
    assert "non-conservare" not in stored
    assert "content_base64" not in stored
    assert list_case_sent_originals(native, fascicolo_id="fascicolo-a", authorize=lambda fid: True) == []


def test_changed_source_does_not_change_notified_original(native):
    source = context()
    plan = prepare_local_pec_snapshot(native, context=source, actor_id="avvocato-a")
    sent = result(plan)
    source["localMessages"][0]["payload"]["attachments"][0]["content_base64"] = base64.b64encode(b"nuova revisione").decode()
    calls = []
    def register(frozen, rows):
        calls.append((frozen, rows))
        assert "content_base64" not in json.dumps(frozen)
        assert frozen["documents"][0]["document_version"] == "sha256:" + hashlib.sha256(ORIGINAL).hexdigest()
        return {"presidioId": "presidio-immutabile"}
    first = confirm(native, plan, [sent], register=register)
    second = confirm(native, plan, [sent], register=register)
    assert first["replayed"] is False and second["replayed"] is True
    assert first["registration"] == second["registration"]
    assert len(calls) == 1
    documents = list_case_sent_originals(native, fascicolo_id="fascicolo-a", authorize=lambda fid: True)
    assert len(documents) == 1
    assert documents[0]["deliveryCertified"] is False
    assert documents[0]["sourceDocumentId"] == "doc-1"
    data = read_case_sent_original(native, fascicolo_id="fascicolo-a",
        plan_id=plan["resultPayload"]["snapshotPlanId"], attachment_id="atto", authorize=lambda fid: True)
    assert data["content"] == ORIGINAL
    assert data["filename"] == "atto.pdf.p7m"


@pytest.mark.parametrize("field,value", [
    ("sentAt", ""), ("sentAt", "2026-12-09T09:30:00"), ("sentAt", "non-una-data"),
    ("messageId", ""), ("messageId", "<a@example.test>\r\nX: injected"),
    ("localMessageId", "non-pianificato"), ("sendEvidence", None),
])
def test_confirmation_missing_or_unbound_evidence_does_not_publish(native, field, value):
    plan = prepared(native)
    row = result(plan)
    row[field] = value
    with pytest.raises(SnapshotError):
        confirm(native, plan, [row], register=lambda *_: pytest.fail("callback non consentito"))
    assert counts(native)["results"] == 0


@pytest.mark.parametrize("field,value", [
    ("planId", "altro-piano"), ("planSha256", "f" * 64), ("senderPec", "estraneo@example.test"),
    ("recipientPecs", ["estraneo@example.test"]), ("schemaVersion", True),
    ("notificationId", "altra-notifica"), ("observedAt", "2026-12-09T10:30:00+00:00"),
    ("timestampSource", "certified_rdac"), ("messageId", "<altro@example.test>"),
])
def test_confirmation_rejects_evidence_from_another_plan(native, field, value):
    plan = prepared(native)
    row = result(plan)
    row["sendEvidence"][field] = value
    with pytest.raises(SnapshotError):
        confirm(native, plan, [row])
    assert counts(native)["results"] == 0


@pytest.mark.parametrize("field,value", [
    ("sha256", "f" * 64), ("filename", "altro.pdf"), ("sizeBytes", 1),
    ("mimeType", "text/plain"), ("sizeBytes", True),
])
def test_different_sent_bytes_or_attachment_identity_cannot_be_confirmed(native, field, value):
    plan = prepared(native)
    row = result(plan)
    row["sendEvidence"]["attachments"][0][field] = value
    with pytest.raises(SnapshotError):
        confirm(native, plan, [row])
    assert counts(native)["results"] == 0


@pytest.mark.parametrize("actor,case", [
    ("altro-utente", "fascicolo-a"), ("avvocato-a", "altro-fascicolo"),
])
def test_owner_and_case_are_bound_to_plan(native, actor, case):
    plan = prepared(native)
    with pytest.raises(SnapshotError):
        confirm(native, plan, [result(plan)], actor_id=actor, fascicolo_id=case)


def test_other_tenant_cannot_confirm_or_download(native):
    plan = prepared(native)
    confirm(native, plan, [result(plan)])
    other = NotificationPresidioRepository(native.db_path, tenant_id="studio-b",
                                          postgres_dsn=native.postgres_dsn, read_only=True)
    try:
        with pytest.raises(SnapshotError):
            confirm(native=other, plan=plan, rows=[result(plan)])
        assert list_case_sent_originals(other, fascicolo_id="fascicolo-a", authorize=lambda fid: True) == []
        with pytest.raises(SnapshotError):
            read_case_sent_original(other, fascicolo_id="fascicolo-a",
                plan_id=plan["resultPayload"]["snapshotPlanId"], attachment_id="atto", authorize=lambda fid: True)
    finally:
        other.close()


def test_authorization_is_checked_before_any_snapshot_read(native, monkeypatch):
    archive = LocalSendSnapshotRepository(native)
    monkeypatch.setattr(archive, "document", lambda **kw: pytest.fail("byte letti prima del permesso"))
    monkeypatch.setattr(archive, "confirmed_plans", lambda **kw: pytest.fail("lista letta prima del permesso"))
    with pytest.raises(PermissionError):
        read_case_sent_original(archive, fascicolo_id="fascicolo-a",
            plan_id="piano", attachment_id="atto", authorize=lambda fid: False)
    with pytest.raises(PermissionError):
        list_case_sent_originals(archive, fascicolo_id="fascicolo-a", authorize=lambda fid: None)


def test_prepared_but_not_sent_original_is_not_downloadable(native):
    plan = prepared(native)
    with pytest.raises(SnapshotError):
        read_case_sent_original(native, fascicolo_id="fascicolo-a",
            plan_id=plan["resultPayload"]["snapshotPlanId"], attachment_id="atto", authorize=lambda fid: True)


def test_tampered_stored_bytes_are_not_returned(native):
    plan = prepared(native)
    confirm(native, plan, [result(plan)])
    with native.connection() as conn:
        conn.execute("UPDATE pec_local_send_blobs SET content=?", (b"alterato",))
    with pytest.raises(SnapshotError):
        read_case_sent_original(native, fascicolo_id="fascicolo-a",
            plan_id=plan["resultPayload"]["snapshotPlanId"], attachment_id="atto", authorize=lambda fid: True)


def test_partial_smtp_ack_binds_only_accepted_recipient_and_frozen_fiscal_id(native):
    recipients = [
        {"pec": "prima@example.test", "fiscalId": "PRIMA", "name": "Prima"},
        {"pec": "seconda@example.test", "fiscalId": "SECONDA", "name": "Seconda"},
    ]
    plan = prepared(native, recipients=recipients)
    row = result(plan)
    row["sendEvidence"]["recipientPecs"] = ["prima@example.test"]
    row["recipients"] = [{"pec": "seconda@example.test", "fiscalId": "CLIENTE-ALTERATO"}]
    actual = confirm(native, plan, [row])["sent"][0]
    assert actual["partial"] is True
    assert actual["recipients"] == [recipients[0]]
    assert actual["acceptedRecipientPecs"] == ["prima@example.test"]


def test_message_id_cannot_be_reused_for_another_snapshot(native):
    plan = prepared(native)
    confirm(native, plan, [result(plan)])
    later = prepared(native, body=b"revisione successiva")
    with pytest.raises(SnapshotError):
        confirm(native, later, [result(later)])
    assert counts(native)["results"] == 1


def test_different_confirmation_cannot_overwrite_first_result(native):
    plan = prepared(native)
    row = result(plan)
    confirm(native, plan, [row])
    changed = result(plan, message_id="<nuovo@example.test>")
    with pytest.raises(SnapshotError):
        confirm(native, plan, [changed])
    assert counts(native)["results"] == 1


def test_failed_publication_retries_only_registration_without_source_read(native):
    plan = prepared(native)
    calls = []
    def fail_once(context, sent):
        calls.append(sent[0]["messageId"])
        if len(calls) == 1:
            raise RuntimeError("pubblicazione interrotta")
        return {"presidioId": "stabile"}
    with pytest.raises(RuntimeError):
        confirm(native, plan, [result(plan)], register=fail_once)
    assert counts(native)["results"] == 1
    docs = list_case_sent_originals(native, fascicolo_id="fascicolo-a", authorize=lambda fid: True)
    assert docs[0]["publicationPending"] is True
    outcome = confirm(native, plan, [result(plan)], register=fail_once)
    assert outcome["registration"]["presidioId"] == "stabile"
    assert counts(native)["results"] == 1


def test_concurrent_confirmation_does_not_call_publisher_twice(native):
    plan = prepared(native)
    started, finish = threading.Event(), threading.Event()
    errors = []
    def callback(context, sent):
        started.set()
        assert finish.wait(5)
        return {"presidioId": "unico"}
    def first():
        try:
            confirm(native, plan, [result(plan)], register=callback)
        except Exception as exc:
            errors.append(exc)
        finally:
            native.close()
    worker = threading.Thread(target=first)
    worker.start()
    try:
        assert started.wait(5)
        with pytest.raises(SnapshotBusy):
            confirm(native, plan, [result(plan)], register=lambda *_: pytest.fail("doppio publisher"))
    finally:
        finish.set()
        worker.join(5)
    assert not worker.is_alive() and not errors
    assert confirm(native, plan, [result(plan)])["replayed"] is True


def test_expired_publication_is_recoverable_with_fencing(native):
    plan = prepared(native)
    archive = LocalSendSnapshotRepository(native)
    from pct.pec_notification_presidio.local_send_evidence import validate_results
    frozen = archive.load(actor_id="avvocato-a", fascicolo_id="fascicolo-a",
        plan_id=plan["resultPayload"]["snapshotPlanId"], plan_sha256=plan["resultPayload"]["snapshotPlanSha256"])
    rows = validate_results(frozen, plan_id=plan["resultPayload"]["snapshotPlanId"],
        plan_sha256=plan["resultPayload"]["snapshotPlanSha256"], notification_id="notifica-1", results=[result(plan)])
    args = dict(actor_id="avvocato-a", fascicolo_id="fascicolo-a",
                plan_id=plan["resultPayload"]["snapshotPlanId"], results=rows)
    old = archive.claim_publication(**args, now=100, lease_seconds=30)
    current = archive.claim_publication(**args, now=131, lease_seconds=30)
    with pytest.raises(SnapshotBusy):
        archive.finish_publication(plan_id=args["plan_id"], token=old["token"],
            fingerprint=old["fingerprint"], registration={"presidioId": "vecchio"})
    archive.finish_publication(plan_id=args["plan_id"], token=current["token"],
        fingerprint=current["fingerprint"], registration={"presidioId": "corrente"})


def test_unprepared_read_does_not_create_schema(tmp_path):
    repository = NotificationPresidioRepository(tmp_path / "legacy.sqlite", tenant_id="studio-a")
    repository.close()
    read_only = NotificationPresidioRepository(tmp_path / "legacy.sqlite", tenant_id="studio-a", read_only=True)
    try:
        with pytest.raises(SnapshotSchemaNotPrepared):
            list_case_sent_originals(read_only, fascicolo_id="fascicolo-a", authorize=lambda fid: True)
        with read_only.connection() as conn:
            assert conn.execute("SELECT name FROM sqlite_master WHERE name LIKE 'pec_local_send_%'").fetchall() == []
    finally:
        read_only.close()


def test_native_presidio_recovery_after_crash_does_not_duplicate_sent_effects(native):
    from pct.pec_notification_presidio import (
        NotificationPresidioService, NotificationReceiptEnvelope, PecNotificationReconciler, ReceiptKind,
    )
    plan = prepared(native)
    calls = []
    def register(frozen, rows):
        first = rows[0]
        candidate = NotificationPresidioService(native).create_candidate({
            "fascicolo_id": frozen["fascicoloId"], "source_message_id": first["messageId"],
            "source_effective_at": first["sentAt"], "event_or_order_at": first["sentAt"],
            "source_order_or_event_id": "notifica-1", "trigger_type": "EXPLICIT_NOTIFICATION_ORDER",
            "notification_case": "notifica_l53", "rulepack_version": "snapshot-synthetic-test-v1",
            "priority": "P1", "confidence": 1.0, "live_pec_operational_event": True,
            "notification_instance_document_key": "notifica-1", "channel": "pec",
            "documents": frozen["documents"],
            "recipients": [{"name": "Parte", "fiscal_id": "CODICEFISCALE01",
                            "pec_address": "parte@example.test", "required": True}],
        })
        outcome = PecNotificationReconciler(native).process(
            NotificationReceiptEnvelope(
                kind=ReceiptKind.SENT, message_id=first["messageId"], presidio_id=candidate["id"],
                recipient_address="parte@example.test", recipient_fiscal_id="CODICEFISCALE01",
                occurred_at=first["sentAt"]),
            actor="synthetic-test")
        calls.append(candidate["id"])
        if len(calls) == 1:
            raise RuntimeError("crash dopo il commit nativo, prima della ricevuta snapshot")
        return {"presidioId": candidate["id"], "status": outcome["status"]}
    with pytest.raises(RuntimeError):
        confirm(native, plan, [result(plan)], register=register)
    with native.connection() as conn:
        transitions_before = conn.execute(
            "SELECT COUNT(*) FROM pec_legal_notification_transitions WHERE tenant_id=?",
            (native.tenant_id,)).fetchone()[0]
    outcome = confirm(native, plan, [result(plan)], register=register)
    assert calls[0] == calls[1] == outcome["registration"]["presidioId"]
    with native.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM pec_legal_notification_presidia").fetchone()[0] == 1
        assert conn.execute(
            "SELECT COUNT(*) FROM pec_legal_notification_transitions WHERE tenant_id=?",
            (native.tenant_id,)).fetchone()[0] == transitions_before


def test_confirmation_does_not_store_unrelated_client_secrets(native):
    plan = prepared(native)
    row = result(plan)
    row["sendEvidence"]["password"] = "segreto-estraneo"
    sent = confirm(native, plan, [row])["sent"]
    assert "segreto-estraneo" not in json.dumps(sent)
    with native.connection() as conn:
        assert "segreto-estraneo" not in conn.execute(
            "SELECT result_json FROM pec_local_send_results").fetchone()[0]


def test_native_cf_comments_are_bound_to_exact_recipient_without_changing_header(native):
    source = context()
    header = "parte@example.test (codice fiscale: CODICEFISCALE01 pubblico elenco: INI-PEC)"
    source["localMessages"][0]["payload"]["to"] = header
    plan = prepare_local_pec_snapshot(native, context=source, actor_id="avvocato-a")
    assert plan["localMessages"][0]["payload"]["to"] == header
    assert plan["snapshotManifest"]["messages"][0]["recipientPecs"] == ["parte@example.test"]
    row = result(plan)
    row["sendEvidence"]["recipientPecs"] = ["parte@example.test"]
    assert confirm(native, plan, [row])["sent"][0]["recipients"][0]["fiscalId"] == "CODICEFISCALE01"


def test_panel_publication_warning_can_retry_without_repeating_recorded_send(native):
    plan = prepared(native)
    attempts = []
    def register(context, sent):
        attempts.append(1)
        return {"presidioId": "stabile", "publication": {"ok": len(attempts) > 1}}
    first = confirm(native, plan, [result(plan)], register=register)
    assert first["publicationPending"] is True and first["newlyRecorded"] is True
    second = confirm(native, plan, [result(plan)], register=register)
    assert second["publicationPending"] is False and second["newlyRecorded"] is False
    assert confirm(native, plan, [result(plan)], register=register)["replayed"] is True
    assert len(attempts) == 2
    assert counts(native)["results"] == 1
