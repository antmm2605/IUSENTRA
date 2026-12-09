"""Scheda PDF nativa da metadati SQL: originali, firme e byte restano invariati."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import io
import re

from pypdf import PdfReader
import pytest

from pct.pec_notification_presidio.local_send_contract import SnapshotError
from pct.pec_notification_presidio.local_send_snapshots import LocalSendSnapshotRepository
from tests.test_local_pec_snapshot_http import BASE, confirmation, prepare
from tests.test_local_pec_snapshot_http import http_runtime as http_runtime
from tests.test_local_pec_snapshots import ORIGINAL, confirm, prepared, result
from tests.test_local_pec_snapshots import native as native
from web.services import local_pec_snapshot_pdf as pdf
from web.services.local_pec_snapshot_runtime import describe_case_sent_original


def _text(content):
    assert content.startswith(b"%PDF-")
    return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(content)).pages)


def _ack(env, *, partial=False):
    if partial:
        env.state.recipients = [
            {"pec": "prima@example.test", "name": "Prima", "fiscalId": "PRIMA"},
            {"pec": "rifiutata@example.test", "name": "Rifiutata", "fiscalId": "RIFIUTATA"},
        ]
    plan = prepare(env.client)
    payload = confirmation(plan)
    if partial:
        payload["results"][0]["sendEvidence"]["recipientPecs"] = ["prima@example.test"]
        payload["results"][0]["partial"] = True
        payload["results"][0]["refusedRecipients"] = ["rifiutata@example.test"]
    response = env.client.post(BASE + "/invio-pec-locale/conferma", json=payload)
    assert response.status_code == 200, response.get_json()
    listing = env.client.get(BASE + "/originali-notificati?fascicolo_id=fascicolo-a")
    assert listing.status_code == 200
    return listing.get_json()["items"][0], payload


@contextmanager
def _metadata_only(monkeypatch):
    statements = []
    original = LocalSendSnapshotRepository.connection

    class Connection:
        def __init__(self, connection):
            self.connection = connection

        def execute(self, query, params=()):
            statements.append(query)
            assert not re.match(r"\s*(INSERT|UPDATE|DELETE|CREATE|ALTER|DROP|REPLACE)\b", query, re.I)
            if "pec_local_send_blobs" in query.lower():
                # require_prepared esegue SELECT 1 WHERE 1=0 per lo schema:
                # nessuna colonna BLOB e nessun byte sono richiesti.
                assert re.fullmatch(r"\s*SELECT\s+1\s+FROM\s+pec_local_send_blobs\s+WHERE\s+1=0\s*", query, re.I)
            return self.connection.execute(query, params)

    @contextmanager
    def checked(self, *, write=False):
        assert write is False
        with original(self, write=write) as connection:
            yield Connection(connection)

    with monkeypatch.context() as patch:
        patch.setattr(LocalSendSnapshotRepository, "connection", checked)
        patch.setattr(LocalSendSnapshotRepository, "document",
                      lambda *a, **k: pytest.fail("la scheda ha letto i byte dello snapshot"))
        yield statements


def test_native_pdf_route_uses_frozen_metadata_without_blob_or_source_read(http_runtime, monkeypatch):
    env = http_runtime
    document, payload = _ack(env)
    before = env.client.get(document["downloadPath"]).data
    assert before == ORIGINAL
    env.original.unlink()
    database_before = env.native.db_path.read_bytes()
    with _metadata_only(monkeypatch) as statements:
        response = env.client.get(document["accompanyingPdfPath"])
    assert response.status_code == 200, response.get_json()
    assert statements and response.mimetype == "application/pdf"
    assert response.headers["Cache-Control"] == "private, no-store"
    assert "attachment;" in response.headers["Content-Disposition"]
    assert "(originale notificato)" in response.headers["Content-Disposition"]
    text = _text(response.data)
    for expected in ("(originale notificato)", "09/12/2026 10:30:00", "Europe/Rome", "UTC+01:00",
                     "studio@example.test", "parte@example.test", "CODICEFISCALE01",
                     "notifica-1", payload["results"][0]["messageId"], document["snapshotPlanId"],
                     hashlib.sha256(ORIGINAL).hexdigest()):
        assert expected in text
    assert "non è una ricevuta RAC o RdAC" in text
    assert "non attesta la consegna" in text
    assert env.native.db_path.read_bytes() == database_before
    assert env.client.get(document["downloadPath"]).data == before
    assert env.state.prepare_reads == 1


def test_partial_submission_sheet_contains_only_smtp_accepted_recipients(http_runtime):
    document, _ = _ack(http_runtime, partial=True)
    response = http_runtime.client.get(document["accompanyingPdfPath"])
    assert response.status_code == 200
    content = _text(response.data)
    assert "prima@example.test" in content and "PRIMA" in content
    assert "rifiutata@example.test" not in content and "RIFIUTATA" not in content


def test_metadata_accessor_and_renderer_use_native_sql_on_both_backends(native, monkeypatch):
    plan = prepared(native)
    confirm(native, plan, [result(plan)])
    with _metadata_only(monkeypatch):
        document = describe_case_sent_original(native, fascicolo_id="fascicolo-a",
            plan_id=plan["resultPayload"]["snapshotPlanId"], attachment_id="atto", authorize=lambda fid: True)
        content = pdf.render_submission_sheet(document)
    assert "CODICEFISCALE01" in _text(content)
    assert document["sha256"] == hashlib.sha256(ORIGINAL).hexdigest()


@pytest.mark.parametrize("scope,status", [("permission", 403), ("tenant", 404), ("case", 403)])
def test_sheet_respects_native_scope(http_runtime, scope, status):
    env = http_runtime
    document, _ = _ack(env)
    path = document["accompanyingPdfPath"]
    if scope == "permission":
        env.state.allowed = False
    elif scope == "tenant":
        env.state.tenant = "studio-b"
    else:
        path = path.replace("fascicolo_id=fascicolo-a", "fascicolo_id=altro-fascicolo")
    response = env.client.get(path)
    assert response.status_code == status
    assert "CODICEFISCALE01" not in response.get_data(as_text=True)


def test_sheet_acl_and_auth_run_before_database_open(http_runtime, monkeypatch):
    env = http_runtime
    env.state.allowed = False
    monkeypatch.setattr(pdf, "_repository", lambda *a, **k: pytest.fail("query prima dei permessi"))
    path = BASE + "/originali-notificati/plan/atto/scheda.pdf?fascicolo_id=fascicolo-a"
    assert env.client.get(path).status_code == 403
    env.state.authenticated = False
    assert env.client.get(path).status_code == 401


def test_sheet_is_absent_before_ack_and_for_unknown_attachment(http_runtime):
    env = http_runtime
    plan = prepare(env.client)
    prefix = BASE + "/originali-notificati/" + plan["snapshotPlanId"]
    assert env.client.get(prefix + "/atto/scheda.pdf?fascicolo_id=fascicolo-a").status_code == 404
    response = env.client.post(BASE + "/invio-pec-locale/conferma", json=confirmation(plan))
    assert response.status_code == 200
    assert env.client.get(prefix + "/unknown/scheda.pdf?fascicolo_id=fascicolo-a").status_code == 404


def test_renderer_escapes_metadata_and_uses_italian_summer_offset(native):
    plan = prepared(native)
    confirm(native, plan, [result(plan)])
    document = describe_case_sent_original(native, fascicolo_id="fascicolo-a",
        plan_id=plan["resultPayload"]["snapshotPlanId"], attachment_id="atto", authorize=lambda fid: True)
    document["displayName"] = "<b>Nome & caratteri</b>"
    document["sent"][0]["sentAt"] = "2026-07-15T12:15:00Z"
    document["sent"][0]["fiscalId"] = ""
    content = _text(pdf.render_submission_sheet(document))
    assert "<b>Nome & caratteri</b> (originale notificato)" in content
    assert "15/07/2026 14:15:00" in content and "UTC+02:00" in content
    assert "Non registrato" in content
    document["sent"][0]["sentAt"] = "2026-07-15T12:15:00"
    with pytest.raises(SnapshotError):
        pdf.render_submission_sheet(document)


def test_sheet_schema_error_is_not_an_empty_or_generated_document(http_runtime):
    env = http_runtime
    document, _ = _ack(env)
    with env.native.connection() as conn:
        conn.execute("DROP TABLE pec_local_send_schema")
    before = env.native.db_path.read_bytes()
    response = env.client.get(document["accompanyingPdfPath"])
    assert response.status_code == 503
    assert response.get_json()["code"] == "snapshot_schema_not_prepared"
    assert env.native.db_path.read_bytes() == before
