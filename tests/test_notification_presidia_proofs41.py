"""Riconciliazione delle prove già verificate su repository reali SQLite/PostgreSQL."""
from __future__ import annotations

import copy
import os
import uuid
from types import SimpleNamespace

import pytest

from pct.pec_notification_presidio import NotificationPresidioRepository, NotificationPresidioService
from tests.test_archivio_letture_turni import lettura, _registro, _turno
from tests.test_archivio_letture_runtime import _fascicolo

TENANT = "studio-prove-sintetico"
CASE = "fascicolo-prove"
A = {"name": "Ente A", "pec_address": "ente-a@example.test", "fiscal_id": "12345678901"}
B = {"name": "Ente B", "pec_address": "ente-b@example.test", "fiscal_id": "12345678902"}


@pytest.fixture(params=["sqlite", "postgres"])
def presidio_repo(tmp_path, request):
    admin, dsn = None, ""
    if request.param == "postgres":
        configured = os.environ.get("IUSENTRA_TEST_PG_DSN", "")
        if not configured:
            pytest.skip("IUSENTRA_TEST_PG_DSN necessario: PostgreSQL reale non configurato")
        import psycopg2
        from psycopg2.extensions import make_dsn
        schema = "notification_test_" + uuid.uuid4().hex
        admin = psycopg2.connect(configured)
        admin.autocommit = True
        with admin.cursor() as cur:
            cur.execute('CREATE SCHEMA "' + schema + '"')
        dsn = make_dsn(configured, options="-c search_path=" + schema)
    repo = NotificationPresidioRepository(tmp_path / "presidio.sqlite", tenant_id=TENANT, postgres_dsn=dsn)
    try:
        yield repo
    finally:
        repo.close()
        if admin:
            with admin.cursor() as cur:
                cur.execute('DROP SCHEMA "' + schema + '" CASCADE')
            admin.close()


def candidate(repo, *, recipients=None, digest="a" * 64, source="ordine-1", fascicolo_id=CASE):
    result = NotificationPresidioService(repo).create_candidate({
        "fascicolo_id": fascicolo_id, "source_message_id": source,
        "source_effective_at": "2026-12-01T10:00:00+01:00", "live_pec_operational_event": True,
        "trigger_type": "EXPLICIT_NOTIFICATION_ORDER", "notification_case": "notifica_l53",
        "rulepack_version": "test", "proof_deposit_required": True,
        "documents": [{"content_sha256": digest, "document_role": "notified_act",
                       "document_version": "1", "original_filename": "Atto sintetico.pdf"}],
        "recipients": recipients or [A],
    })
    return str(result["id"])


def shipment(recipient=A, *, message="send-1@example.test", digest="a" * 64, day="2026-12-08"):
    rac = {"riferimento": "rac-" + message, "sha256": "2" * 64, "message_id": message,
           "ricevuta_message_id": "rac-" + message, "data": day + "T10:00:00+01:00"}
    rdac = {"riferimento": "rdac-" + message, "sha256": "3" * 64, "message_id": message,
            "ricevuta_message_id": "rdac-" + message, "data": day + "T10:01:00+01:00",
            "tipo": "avvenuta-consegna", "destinatario": recipient["pec_address"],
            "codice_fiscale": recipient.get("fiscal_id", ""), "prova_completa": True}
    return {"msgid": message, "provata": True, "corrente": True,
            "tipo_verifica": "ricevute_gestore", "verifica_crittografica": True,
            "identificativo": "provider-" + message, "impronta_fonti": "f" * 64,
            "invio": {"message_id": message, "riferimento": "sent-" + message, "sha256": "1" * 64},
            "accettazione": rac, "consegne": [rdac], "atti": [{"sha256": digest}],
            "esiti_destinatari": [], "destinatari": [recipient["pec_address"]]}


def rows(repo, pid):
    with repo.connection() as conn:
        return [dict(row) for row in conn.execute(
            "SELECT * FROM pec_legal_notification_recipients WHERE tenant_id=? AND presidio_id=? ORDER BY pec_address",
            (repo.tenant_id, pid)).fetchall()]


def counts(repo, pid):
    with repo.connection() as conn:
        return tuple(conn.execute(
            f"SELECT COUNT(*) FROM {table} WHERE tenant_id=? AND presidio_id=?", (repo.tenant_id, pid)).fetchone()[0]
            for table in ("pec_legal_notification_evidence", "pec_legal_notification_transitions"))


def source_fixture(monkeypatch, shipments):
    from web.services import notification_presidia_fascicolo_reconciliation as bridge
    from web.services import notification_presidia_proof_source as source
    bundle = {"shipments": shipments, "documents": [], "activities": []}
    monkeypatch.setattr(bridge, "_proof_audit", lambda repo: SimpleNamespace(tenant_id=repo.tenant_id))
    monkeypatch.setattr(source, "saved_proof_source", lambda audit, fid: bundle)
    return bundle, lambda repo, pid: bridge.reconcile_presidio_with_fascicolo_notification_proof(repo, pid, actor="test")


def test_parziale_forte_consegna_completa_e_deposito_distinto(presidio_repo, monkeypatch):
    repo = presidio_repo
    pid = candidate(repo, recipients=[A, B])
    partial = shipment()
    partial["provata"] = False
    partial["verifica_crittografica"] = False  # globale incompleta, RDAC singola ancora forte
    partial["destinatari"].append(B["pec_address"])
    bundle, reconcile = source_fixture(monkeypatch, [partial])
    first = reconcile(repo, pid)
    assert first["status"] == "PARTIAL_DELIVERY"
    assert repo.recipient_counts(pid)["recipients_delivered"] == 1
    bundle["shipments"].append(shipment(B, message="send-2@example.test", day="2026-12-09"))
    result = reconcile(repo, pid)
    assert result["status"] == "PROOF_TO_DEPOSIT" and result["changed"]
    assert repo.recipient_counts(pid)["recipients_delivered"] == 2
    before = counts(repo, pid)
    assert reconcile(repo, pid)["changed"] is False
    assert counts(repo, pid) == before and repo.verify_transition_chain(pid)["ok"]
    bundle["documents"].append({"id": "deposito-A", "document_role": "proof_deposit_receipt",
                                "notification_id": partial["identificativo"]})
    assert reconcile(repo, pid)["status"] == "PROOF_TO_DEPOSIT"
    bundle["documents"].append({"id": "deposito-B", "document_role": "proof_deposit_receipt",
                                "notification_id": bundle["shipments"][1]["identificativo"]})
    assert reconcile(repo, pid)["status"] == "PROOF_DEPOSITED"


def test_due_notifiche_stesso_fascicolo_non_si_scambiano_l_atto(presidio_repo, monkeypatch):
    first = candidate(presidio_repo)
    other = candidate(presidio_repo, digest="b" * 64, source="ordine-2")
    _, reconcile = source_fixture(monkeypatch, [shipment()])
    assert reconcile(presidio_repo, first)["status"] == "PROOF_TO_DEPOSIT"
    assert reconcile(presidio_repo, other)["changed"] is False
    assert rows(presidio_repo, other)[0]["delivery_status"] == "pending"


@pytest.mark.parametrize("invalid", ["stale", "other_attempt", "other_cf", "unverified_common", "missing_rac", "message_case"])
def test_prova_non_corrente_o_non_concordante_non_promuove(presidio_repo, monkeypatch, invalid):
    pid = candidate(presidio_repo)
    proof = shipment()
    if invalid == "stale":
        proof["corrente"] = False
    elif invalid == "other_attempt":
        proof["consegne"][0]["message_id"] = "another@example.test"
    elif invalid == "message_case":
        proof["consegne"][0]["message_id"] = proof["msgid"].upper()
    elif invalid == "other_cf":
        proof["consegne"][0]["codice_fiscale"] = "98765432109"
    elif invalid == "unverified_common":
        proof["consegne"][0]["prova_completa"] = False
    else:
        proof["accettazione"] = {}
    _, reconcile = source_fixture(monkeypatch, [proof])
    assert reconcile(presidio_repo, pid)["changed"] is False
    assert rows(presidio_repo, pid)[0]["delivery_status"] == "pending"


def test_invito_gia_associato_non_adotta_ricevuta_di_altro_tentativo(presidio_repo, monkeypatch):
    repo, pid = presidio_repo, candidate(presidio_repo)
    recipient = rows(repo, pid)[0]
    repo.mark_recipient_event(recipient["id"], kind="sent", message_id="current@example.test")
    _, reconcile = source_fixture(monkeypatch, [shipment(message="old@example.test")])
    result = reconcile(repo, pid)
    assert result["status"] == "SENT_WAITING_RAC"
    assert rows(repo, pid)[0]["sent_message_id"] == "current@example.test"
    assert rows(repo, pid)[0]["delivery_status"] == "pending"


def test_pec_condivisa_richiede_il_cf_corretto_per_ogni_soggetto(presidio_repo, monkeypatch):
    shared = dict(B, pec_address=A["pec_address"])
    pid = candidate(presidio_repo, recipients=[A, shared])
    proof = shipment()
    proof["consegne"][0]["codice_fiscale"] = ""
    bundle, reconcile = source_fixture(monkeypatch, [proof])
    assert not reconcile(presidio_repo, pid)["changed"]
    proof["consegne"][0]["codice_fiscale"] = A["fiscal_id"]
    assert reconcile(presidio_repo, pid)["status"] == "PARTIAL_DELIVERY"
    assert sum(row["delivery_status"] == "delivered" for row in rows(presidio_repo, pid)) == 1


def test_transazione_prove_non_lascia_destinatario_o_audit_a_meta(presidio_repo, monkeypatch):
    repo, pid = presidio_repo, candidate(presidio_repo, recipients=[A, B])
    _, reconcile = source_fixture(monkeypatch, [shipment(), shipment(B, message="send-2@example.test")])
    original = repo.apply_saved_recipient_proof
    calls = 0

    def broken(event):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("Interruzione sintetica")
        return original(event)

    before = counts(repo, pid)
    monkeypatch.setattr(repo, "apply_saved_recipient_proof", broken)
    with pytest.raises(RuntimeError, match="Interruzione"):
        reconcile(repo, pid)
    assert all(row["delivery_status"] == "pending" for row in rows(repo, pid))
    assert counts(repo, pid) == before


def test_negativa_verificata_rimane_un_esito_negativo(presidio_repo, monkeypatch):
    pid = candidate(presidio_repo)
    proof = shipment()
    proof["consegne"] = []
    receipt = dict(proof["accettazione"], tipo="errore-consegna", verifica_crittografica=True,
                   riferimento="fallita", ricevuta_message_id="failure@example.test", sha256="4" * 64)
    proof["esiti_destinatari"] = [{"pec": A["pec_address"], "codice_fiscale": A["fiscal_id"],
        "stato": "negativo", "ancore_verificate": True, "motivo": "Mancata consegna definitiva",
        "ricevute": [receipt]}]
    _, reconcile = source_fixture(monkeypatch, [proof])
    assert reconcile(presidio_repo, pid)["status"] == "DELIVERY_FAILED"
    assert rows(presidio_repo, pid)[0]["delivery_status"] == "failed"


def test_token_perso_dal_bridge_interrompe_il_worker_senza_riletture(lettura, tmp_path, monkeypatch):
    import sqlite3
    from web.services import archivio_letture_runtime as runtime
    from web.services import notification_presidia_runtime as factory
    from web.services import notification_presidia_proof_source as source

    app, fid, documents, read_ids = lettura
    registry, tenant = _registro(app)
    with app.app_context():
        runtime.leggi_fascicolo(_fascicolo(app, fid), limite=20)
    read_ids.clear()
    repo = NotificationPresidioRepository(tmp_path / "proof.sqlite", tenant_id=TENANT)
    pid = candidate(repo, fascicolo_id=fid)
    bundle, _ = source_fixture(monkeypatch, [shipment()])
    cache = []

    def source_after_takeover(audit, case):
        with sqlite3.connect(str(registry.db_path)) as conn:
            conn.execute("UPDATE letture_eventi SET worker_id='nuovo-worker' "
                         "WHERE tenant_id=? AND fascicolo_id=?", (tenant, fid))
        return bundle

    monkeypatch.setattr(source, "saved_proof_source", source_after_takeover)
    monkeypatch.setattr(factory, "build_notification_presidio_repository", lambda: repo)
    monkeypatch.setattr(runtime, "_bytes_documento", lambda *args: pytest.fail("Originale invariato riaperto"))
    monkeypatch.setattr(runtime, "_prepara_lettura", lambda *args: cache.append(args) or True)
    monkeypatch.setattr(runtime, "OGGETTI_PER_GIRO", 20)
    registry.accoda_evento(tenant, fid, presidi=True)
    _turno(app, fid)
    assert read_ids == [] and cache == []
    assert rows(repo, pid)[0]["delivery_status"] == "pending"
    with registry.connection() as conn:
        state = conn.execute("SELECT worker_id,stato FROM letture_eventi WHERE tenant_id=? AND fascicolo_id=?",
                             (tenant, fid)).fetchone()
        completed = conn.execute("SELECT COUNT(*) FROM letture_eventi_esiti "
                                 "WHERE tenant_id=? AND fascicolo_id=? AND stato='succeeded'", (tenant, fid)).fetchone()[0]
    assert state["worker_id"] == "nuovo-worker" and state["stato"] == "running"
    assert completed == 0


def test_backend_prove_riprende_solo_presidi_e_conserva_letture(lettura, tmp_path, monkeypatch):
    from web.services import archivio_letture_runtime as runtime
    from web.services import notification_presidia_runtime as factory
    from web.services import notification_presidia_proof_source as source
    from web.services import fascicolo_lettura_verifiche as checks

    app, fid, _, read_ids = lettura
    registry, tenant = _registro(app)
    with app.app_context():
        runtime.leggi_fascicolo(_fascicolo(app, fid), limite=20)
    read_ids.clear()
    repo = NotificationPresidioRepository(tmp_path / "proof-retry.sqlite", tenant_id=TENANT)
    pid = candidate(repo, fascicolo_id=fid)
    bundle, _ = source_fixture(monkeypatch, [shipment()])
    cache = []
    def unavailable(*args):
        raise RuntimeError("Backend temporaneamente indisponibile")
    monkeypatch.setattr(source, "saved_proof_source", unavailable)
    monkeypatch.setattr(factory, "build_notification_presidio_repository", lambda: repo)
    monkeypatch.setattr(runtime, "_bytes_documento", lambda *args: pytest.fail("Originale invariato riaperto"))
    monkeypatch.setattr(runtime, "_prepara_lettura", lambda *args: cache.append(args) or True)
    monkeypatch.setattr(checks, "esegui_verifiche", lambda *args, **kwargs: {})
    registry.accoda_evento(tenant, fid, presidi=True)
    _turno(app, fid)
    state = registry.esito_evento(tenant, fid)
    assert state["stato"] == "pending" and state["last_error_code"] == "PresidiNonDisponibili"
    assert state["available_at"] and not cache and read_ids == []
    assert all(item.stato == "letto" for item in registry.letture(tenant, fid, lettore=runtime.LETTORE_DOCUMENTI))
    with registry.connection() as conn:
        conn.execute("UPDATE letture_eventi SET available_at='' WHERE tenant_id=? AND fascicolo_id=?", (tenant, fid))
    monkeypatch.setattr(source, "saved_proof_source", lambda *args: bundle)
    monkeypatch.setattr(runtime, "_indicizza_fonti_pendenti", lambda *args, **kwargs: pytest.fail("Retry del solo consumer"))
    _turno(app, fid)
    assert registry.esito_evento(tenant, fid)["stato"] == "idle"
    assert repo.get_presidio(pid)["status"] == "PROOF_TO_DEPOSIT"
    assert read_ids == [] and len(cache) == 1
