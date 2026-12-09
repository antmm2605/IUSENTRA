"""Endpoint Flask reali, repository PEC nativo e documenti esclusivamente temporanei."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from flask import Flask, g

from pct.pec_notification_presidio.repository import NotificationPresidioRepository
from pct.pec_notification_presidio.local_send_schema import install
from tests.test_local_pec_snapshots import ORIGINAL, context, result
from web.blueprints import api_v1_react as api
from web.services import local_pec_snapshot_http as http

BASE = "/api/v1/ui/notifiche-legali"


@pytest.fixture
def http_runtime(tmp_path, monkeypatch):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="snapshot-test-only", MULTI_TENANT=False)
    app.register_blueprint(api.api_v1_react)
    database = tmp_path / "pec.sqlite"
    native = NotificationPresidioRepository(database, tenant_id="studio-a")
    with native.connection() as conn:
        install(conn)
    original = tmp_path / "original.p7m"
    original.write_bytes(ORIGINAL)
    state = SimpleNamespace(actor="avvocato-a", tenant="studio-a", allowed=True, authenticated=True,
                            prepare_reads=0, publish_ok=True, publishes=0, recipients=None)
    audit, sync = [], []
    case = SimpleNamespace(id="fascicolo-a", id_cliente="cliente-a", documenti=[])
    manager = SimpleNamespace(get=lambda fid: case if fid == case.id else None)
    app.extensions["core_runtime"] = {
        "get_condivisioni": lambda: SimpleNamespace(
            ids_clienti_accessibili=lambda actor: {"cliente-a"} if state.allowed else set()),
    }

    @app.before_request
    def current_context():
        g.utente_corrente = (SimpleNamespace(
            id=state.actor, username=state.actor, ha_permesso=lambda permission: permission == "fascicoli.leggi")
            if state.authenticated else None)
        g.tenant = SimpleNamespace(id=state.tenant, slug=state.tenant)
        g.data_paths = {"PEC_AUDIT_DB": str(database),
                        "NOTIFICATIONS_DB": str(tmp_path / "notifications.sqlite"),
                        "EMAIL_CASELLA_DB": str(tmp_path / "email" / "casella.json"),
                        "_TENANT_NOTIFICATION_ID": state.tenant, "_TENANT_PRESIDIO_ID": state.tenant}

    def prepare(payload, *, include_content):
        assert include_content is True
        assert payload["fascicolo_id"] == "fascicolo-a"
        state.prepare_reads += 1
        value = context(body=original.read_bytes(), recipients=state.recipients)
        value["resultPayload"]["ok"] = True
        value["documents"][0]["authoritative"] = True
        return value

    def publish(*args, **kwargs):
        state.publishes += 1
        return {"ok": state.publish_ok}

    monkeypatch.setattr(api, "get_fascicoli", lambda: manager)
    monkeypatch.setattr(api, "_notifiche_prepare_local_pec_context", prepare)
    monkeypatch.setattr(api, "_pec_audit_db_path_for_request", lambda: database)
    monkeypatch.setattr(api, "_audit_event", lambda *args: audit.append(args))
    monkeypatch.setattr(api, "_sync_event", lambda *args: sync.append(args))
    monkeypatch.setattr(api, "_actor_label", lambda: "Avvocato sintetico")
    monkeypatch.setattr(api, "clear_dashboard_payload_cache", lambda: None)
    monkeypatch.setattr(
        "web.services.notifications_runtime.materialize_selected_advanced_notification_presidia_for_paths", publish)
    yield SimpleNamespace(client=app.test_client(), app=app, native=native, original=original,
                          state=state, audit=audit, sync=sync)
    native.close()


def prepare(client):
    response = client.post(BASE + "/invio-pec-locale", json={"fascicoloId": "fascicolo-a"})
    assert response.status_code == 200, response.get_json()
    assert response.headers["Cache-Control"] == "private, no-store"
    return response.get_json()


def confirmation(prepared):
    row = result({"localMessages": prepared["localPecMessages"]})
    return {"fascicoloId": "fascicolo-a", "snapshotPlanId": prepared["snapshotPlanId"],
            "snapshotPlanSha256": prepared["snapshotPlanSha256"],
            "notificationId": prepared["notificationId"], "results": [row]}


def test_real_routes_confirm_frozen_bytes_after_source_replaced_and_never_reopen(http_runtime, monkeypatch):
    env = http_runtime
    prepared = prepare(env.client)
    env.original.write_bytes(b"revisione successiva")
    monkeypatch.setattr(api, "_notifiche_prepare_local_pec_context",
                        lambda *a, **kw: pytest.fail("conferma ha riaperto gli originali"))
    payload = confirmation(prepared)
    first = env.client.post(BASE + "/invio-pec-locale/conferma", json=payload)
    assert first.status_code == 200, first.get_json()
    assert first.headers["Cache-Control"] == "private, no-store"
    outcome = first.get_json()
    assert outcome["ok"] is True
    assert outcome["status"] == "SENT_WAITING_RAC"
    assert outcome["replayed"] is False and outcome["publicationPending"] is False
    second = env.client.post(BASE + "/invio-pec-locale/conferma", json=payload)
    assert second.status_code == 200 and second.get_json()["replayed"] is True
    assert second.get_json()["presidioId"] == outcome["presidioId"]
    assert env.state.publishes == 1
    assert len([row for row in env.audit if row[0].endswith(".confermato")]) == 1
    assert len(env.sync) == 1
    before = env.native.db_path.read_bytes()
    response = env.client.get(BASE + "/originali-notificati?fascicolo_id=fascicolo-a")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "private, no-store"
    documents = response.get_json()["items"]
    assert len(documents) == 1
    doc = documents[0]
    assert doc["notificationId"] == prepared["notificationId"]
    assert doc["sent"][0]["sentAt"] == payload["results"][0]["sentAt"]
    assert doc["sent"][0]["fiscalId"] == "CODICEFISCALE01"
    assert doc["deliveryCertified"] is False
    content = env.client.get(doc["downloadPath"])
    assert content.status_code == 200 and content.data == ORIGINAL
    assert content.headers["Cache-Control"] == "private, no-store"
    assert env.native.db_path.read_bytes() == before
    with env.native.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM pec_legal_notification_presidia").fetchone()[0] == 1


def test_real_routes_partial_ack_only_marks_exact_accepted_recipient(http_runtime):
    env = http_runtime
    env.state.recipients = [
        {"pec": "prima@example.test", "name": "Prima", "fiscalId": "PRIMA"},
        {"pec": "seconda@example.test", "name": "Seconda", "fiscalId": "SECONDA"},
    ]
    prepared = prepare(env.client)
    payload = confirmation(prepared)
    payload["results"][0]["sendEvidence"]["recipientPecs"] = ["prima@example.test"]
    payload["results"][0]["partial"] = True
    payload["results"][0]["refusedRecipients"] = ["seconda@example.test"]
    response = env.client.post(BASE + "/invio-pec-locale/conferma", json=payload)
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["partial"] is True
    assert len(response.get_json()["sent"][0]["recipients"]) == 1
    assert response.get_json()["sent"][0]["recipients"][0]["fiscalId"] == "PRIMA"
    with env.native.connection() as conn:
        rows = conn.execute(
            "SELECT pec_address,send_status FROM pec_legal_notification_recipients ORDER BY pec_address").fetchall()
    assert rows[0]["pec_address"] == "prima@example.test" and rows[0]["send_status"] == "sent"
    assert rows[1]["pec_address"] == "seconda@example.test" and rows[1]["send_status"] == "pending"


def test_publication_pending_is_truthful_and_retry_only_confirms(http_runtime, monkeypatch):
    env = http_runtime
    prepared = prepare(env.client)
    payload = confirmation(prepared)
    env.state.publish_ok = False
    first = env.client.post(BASE + "/invio-pec-locale/conferma", json=payload)
    assert first.status_code == 200 and first.get_json()["publicationPending"] is True
    assert first.get_json()["retryConfirmationOnly"] is True
    monkeypatch.setattr(api, "_notifiche_prepare_local_pec_context",
                        lambda *a, **kw: pytest.fail("nessuna nuova preparazione"))
    env.state.publish_ok = True
    second = env.client.post(BASE + "/invio-pec-locale/conferma", json=payload)
    assert second.status_code == 200 and second.get_json()["publicationPending"] is False
    assert env.state.publishes == 2
    assert len([row for row in env.audit if row[0].endswith(".confermato")]) == 1
    third = env.client.post(BASE + "/invio-pec-locale/conferma", json=payload)
    assert third.status_code == 200 and third.get_json()["replayed"] is True
    assert env.state.publishes == 2


@pytest.mark.parametrize("mutation", ["user", "tenant", "case", "digest", "no_evidence", "naive_time"])
def test_confirmation_rejects_wrong_scope_or_legacy_proof(http_runtime, mutation):
    env = http_runtime
    prepared = prepare(env.client)
    payload = confirmation(prepared)
    expected = 400
    if mutation == "user":
        env.state.actor = "altro-avvocato"
        expected = 404
    elif mutation == "tenant":
        env.state.tenant = "studio-b"
        expected = 404
    elif mutation == "case":
        payload["fascicoloId"] = "altro-fascicolo"
        expected = 403
    elif mutation == "digest":
        payload["snapshotPlanSha256"] = "f" * 64
    elif mutation == "no_evidence":
        del payload["results"][0]["sendEvidence"]
    else:
        payload["results"][0]["sentAt"] = "2026-12-09T09:30:00"
    response = env.client.post(BASE + "/invio-pec-locale/conferma", json=payload)
    assert response.status_code == expected
    assert env.state.publishes == 0
    with env.native.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM pec_local_send_results").fetchone()[0] == 0


def test_native_case_acl_precedes_any_snapshot_query(http_runtime, monkeypatch):
    env = http_runtime
    env.state.allowed = False
    monkeypatch.setattr(http, "_repository", lambda *a, **kw: pytest.fail("DB aperto prima dei permessi"))
    for response in (
        env.client.post(BASE + "/invio-pec-locale", json={"fascicoloId": "fascicolo-a"}),
        env.client.get(BASE + "/originali-notificati?fascicolo_id=fascicolo-a"),
        env.client.get(BASE + "/originali-notificati/plan/document?fascicolo_id=fascicolo-a"),
    ):
        assert response.status_code == 403


def test_unauthenticated_routes_remain_closed(http_runtime):
    env = http_runtime
    env.state.authenticated = False
    assert env.client.get(BASE + "/originali-notificati?fascicolo_id=fascicolo-a").status_code == 401
    assert env.client.post(BASE + "/invio-pec-locale", json={"fascicoloId": "fascicolo-a"}).status_code == 401


def test_prepared_original_cannot_be_downloaded_before_ack(http_runtime):
    env = http_runtime
    prepared = prepare(env.client)
    assert env.client.get(BASE + "/originali-notificati?fascicolo_id=fascicolo-a").get_json()["items"] == []
    path = BASE + f"/originali-notificati/{prepared['snapshotPlanId']}/atto?fascicolo_id=fascicolo-a"
    assert env.client.get(path).status_code == 404


def test_get_on_legacy_schema_is_readonly_and_does_not_claim_empty_archive(http_runtime):
    env = http_runtime
    with env.native.connection() as conn:
        conn.execute("DROP TABLE pec_local_send_schema")
    before = env.native.db_path.read_bytes()
    response = env.client.get(BASE + "/originali-notificati?fascicolo_id=fascicolo-a")
    assert response.status_code == 503
    assert response.get_json()["code"] == "snapshot_schema_not_prepared"
    assert env.native.db_path.read_bytes() == before


def test_deleted_source_is_not_eligible_for_new_snapshot():
    case = SimpleNamespace(documenti=[
        SimpleNamespace(id="corrente", eliminato_il=None),
        SimpleNamespace(id="eliminato", eliminato_il="2026-12-09T09:00:00+00:00"),
    ])
    assert api._notifiche_find_fascicolo_document(case, "corrente").id == "corrente"
    assert api._notifiche_find_fascicolo_document(case, "eliminato") is None
