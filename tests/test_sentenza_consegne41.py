"""Consegna economica recuperabile su archivi sintetici SQLite e PostgreSQL."""
from __future__ import annotations

from dataclasses import replace
import hashlib
import os
from types import SimpleNamespace
import uuid

from flask import Flask
import pytest

from pct.registro_letture import Oggetto, RegistroLetture
from pct.sentenza_economic_repository import SentenzaEconomicRepository
from tests.test_sentenza_economic_runtime import CU_TIERS, SENT_DISTRAZIONE, _fasc

TENANT, CASE = "studio-consegne", "F1"


@pytest.fixture(params=["sqlite", "postgres"])
def stores(tmp_path, request):
    admin, schema = None, ""
    parameters = {}
    if request.param == "postgres":
        dsn = os.environ.get("IUSENTRA_TEST_PG_DSN", "")
        if not dsn:
            pytest.skip("IUSENTRA_TEST_PG_DSN necessario per PostgreSQL reale")
        import psycopg2
        from psycopg2.extensions import make_dsn
        schema = "consegne_test_" + uuid.uuid4().hex
        admin = psycopg2.connect(dsn)
        admin.autocommit = True
        with admin.cursor() as cursor:
            cursor.execute('CREATE SCHEMA "' + schema + '"')
        parameters["postgres_dsn"] = make_dsn(dsn, options="-c search_path=" + schema)
    repo = SentenzaEconomicRepository(tmp_path / "economia.db", decisions_path=tmp_path / "decisioni.jsonl",
                                      **parameters)
    registry = RegistroLetture(**parameters) if parameters else RegistroLetture(tmp_path / "letture.db")
    try:
        yield SimpleNamespace(repo=repo, registry=registry, tmp_path=tmp_path)
    finally:
        registry.close()
        repo.close()
        if admin:
            with admin.cursor() as cursor:
                cursor.execute('DROP SCHEMA "' + schema + '" CASCADE')
            admin.close()


def source():
    digest = hashlib.sha256(SENT_DISTRAZIONE.encode()).hexdigest()
    item = Oggetto(tipo="documento", oggetto_id="D1", nome="sentenza.pdf",
                   sha256=digest, sha256_archivio=digest)
    document = SimpleNamespace(id="D1", nome="sentenza.pdf", tipo="SENTENZA", hash_sha256=digest)
    return item, _fasc(documenti=[document])


def analyze(repo, fascicolo, item):
    from web.services.sentenza_economic_runtime import run_analysis
    return run_analysis(fascicolo=fascicolo, testo=SENT_DISTRAZIONE, repo=repo, cu_tiers=CU_TIERS,
                        fonte="ARCHIVIO_LETTURE", tenant_id=TENANT, actor_id="avvocato-sintetico",
                        documento_id=item.oggetto_id, document_hash_sha256=item.impronta)


def forbid(*_args, **_kwargs):
    raise AssertionError("Una consegna SQL non deve riaprire o rianalizzare la fonte")


def context(monkeypatch, stores, fascicolo):
    from web.services import archivio_letture_runtime as archive
    from web.services import registro_letture_runtime as registry_runtime
    from web.services import sentenza_economic_runtime as runtime
    registry = stores.registry
    monkeypatch.setattr(runtime, "_flag_on", lambda: True)
    monkeypatch.setattr(runtime, "_tenant_id", lambda: TENANT)
    monkeypatch.setattr(runtime, "_actor_id", lambda: "avvocato-sintetico")
    monkeypatch.setattr(runtime, "_repo", lambda: stores.repo)
    monkeypatch.setattr(runtime, "_resolve_fascicolo", lambda fid: fascicolo if fid == CASE else None)
    monkeypatch.setattr(registry_runtime, "registro_corrente", lambda **_: registry)
    monkeypatch.setattr(registry_runtime, "tenant_corrente", lambda: TENANT)
    monkeypatch.setattr(archive, "fatti_fascicolo", lambda f, **kw: registry.fatti(
        TENANT, f.id, **{k: v for k, v in kw.items() if k != "canonico"}))
    monkeypatch.setattr(archive, "testi_indice_archivio", forbid)
    monkeypatch.setattr(runtime, "_document_texts_for_fascicolo", forbid)
    return runtime


def test_audit_salvato_senza_eventi_riprende_senza_analizzare_la_sentenza(stores, monkeypatch):
    """RED causale sul prodotto precedente: l'audit salvato impediva ogni ripresa."""
    item, fascicolo = source()
    stores.registry.registra_inventario(TENANT, CASE, [item])
    add = stores.repo.add_economic_event
    with monkeypatch.context() as fault:
        fault.setattr(stores.repo, "add_economic_event",
                      lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("consegna interrotta")))
        with pytest.raises(RuntimeError, match="consegna interrotta"):
            analyze(stores.repo, fascicolo, item)
    assert len(stores.repo.list_sentenza_audits(TENANT, fascicolo_id=CASE)) == 1
    assert stores.repo.list_economic_events(TENANT, fascicolo_id=CASE) == []
    assert stores.repo.add_economic_event == add
    runtime = context(monkeypatch, stores, fascicolo)
    monkeypatch.setattr(runtime, "build_audit", forbid)
    with Flask(__name__).app_context():
        report = runtime.ensure_fascicolo_sentenza_economic_analysis(CASE)
    events = stores.repo.list_economic_events(TENANT, fascicolo_id=CASE)
    assert events, "L'audit già salvato deve consegnare gli eventi mancanti"
    assert report["errors"] == report["analyzed"] == 0 and report["recovered"] == 1
    assert len(stores.repo.list_decisions(tenant_id=TENANT)) == 1
    with Flask(__name__).app_context():
        again = runtime.ensure_fascicolo_sentenza_economic_analysis(CASE)
    assert again["analyzed"] == again["recovered"] == 0
    assert stores.repo.list_economic_events(TENANT, fascicolo_id=CASE) == events
    assert stores.repo.verify_decisions()


def test_append_riuscito_commit_fallito_non_duplica_log_o_eventi(stores, monkeypatch):
    from web.services.sentenza_economic_delivery import KIND, consegna_audit_salvato
    from pct.sentenza_economic_publication import revision
    item, fascicolo = source()
    with monkeypatch.context() as fault:
        fault.setattr(stores.repo, "complete_publication",
                      lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("ack non salvato")))
        with pytest.raises(RuntimeError, match="ack non salvato"):
            analyze(stores.repo, fascicolo, item)
    saved = stores.repo.list_sentenza_audits(TENANT, fascicolo_id=CASE)[0]
    before = stores.repo.list_decisions(tenant_id=TENANT)
    assert len(before) == 1
    assert stores.repo.list_economic_events(TENANT, fascicolo_id=CASE) == []
    assert not stores.repo.publication_complete(TENANT, KIND, saved["id"], revision(saved["audit"]))
    result = consegna_audit_salvato(saved, repo=stores.repo, tenant=TENANT)
    assert result["delivery_completed"] and result["eventi"]
    assert stores.repo.list_decisions(tenant_id=TENANT) == before
    assert stores.repo.publication_complete(TENANT, KIND, saved["id"], revision(saved["audit"]))
    assert sorted(e["id"] for e in result["eventi"]) == before[0]["evidence"]["eventi"]
    assert stores.repo.verify_decisions()


def test_ripresa_preserva_conferme_rifiuti_e_isola_studio_fascicolo(stores):
    from web.services.sentenza_economic_delivery import consegna_audit_salvato
    item, fascicolo = source()
    result = analyze(stores.repo, fascicolo, item)
    saved = result["audit"]
    events = result["eventi"]
    assert events
    for i, event in enumerate(events):
        stores.repo.update_event_status(TENANT, event["id"], status="confirmed" if i == 0 else "rejected",
                                        reviewed_by="decisione-manuale")
    expected = stores.repo.list_economic_events(TENANT, fascicolo_id=CASE)
    with stores.repo.connection() as conn:
        conn.execute("DELETE FROM sentenza_economic_audit_events WHERE tenant_id=? AND action=?",
                     (TENANT, "publication.completed"))
    replay = consegna_audit_salvato(saved, repo=stores.repo, tenant=TENANT)
    assert replay["delivery_completed"]
    assert stores.repo.list_economic_events(TENANT, fascicolo_id=CASE) == expected
    assert stores.repo.list_economic_events("altro-studio", fascicolo_id=CASE) == []
    assert stores.repo.list_economic_events(TENANT, fascicolo_id="altro-fascicolo") == []
    with pytest.raises(ValueError, match="studio"):
        consegna_audit_salvato(saved, repo=stores.repo, tenant="altro-studio")


@pytest.mark.parametrize("mutation", ["payload", "case", "hash"])
def test_snapshot_audit_superato_non_riceve_ack(stores, monkeypatch, mutation):
    from web.services.sentenza_economic_delivery import KIND, consegna_audit_salvato
    from pct.sentenza_economic_publication import SourcePublicationChanged, revision
    item, fascicolo = source()
    with monkeypatch.context() as fault:
        fault.setattr(stores.repo, "add_economic_event",
                      lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("arresto")))
        with pytest.raises(RuntimeError):
            analyze(stores.repo, fascicolo, item)
    saved = stores.repo.list_sentenza_audits(TENANT, fascicolo_id=CASE)[0]
    with stores.repo.connection() as conn:
        if mutation == "payload":
            conn.execute("UPDATE sentenza_economic_audits SET audit_json=? WHERE id=?", ('{}', saved["id"]))
        elif mutation == "case":
            conn.execute("UPDATE sentenza_economic_audits SET fascicolo_id=? WHERE id=?", ("altro", saved["id"]))
        else:
            conn.execute("UPDATE sentenza_economic_audits SET document_hash_sha256=? WHERE id=?", ("f" * 64, saved["id"]))
    with pytest.raises(SourcePublicationChanged):
        consegna_audit_salvato(saved, repo=stores.repo, tenant=TENANT)
    assert not stores.repo.publication_complete(TENANT, KIND, saved["id"], revision(saved["audit"]))
    assert stores.repo.list_economic_events(TENANT) == []
    assert stores.repo.list_decisions(tenant_id=TENANT) == []


def test_fatto_economico_corrente_consegna_senza_aprire_originali(stores, monkeypatch):
    import json
    from pct.registro_letture import Fatto
    from web.services.sentenza_economic_runtime import build_audit
    item, fascicolo = source()
    registry = stores.registry
    registry.registra_inventario(TENANT, CASE, [item])
    audit = build_audit(fascicolo=fascicolo, testo=SENT_DISTRAZIONE, cu_tiers=CU_TIERS,
                        documento_id=item.oggetto_id, document_hash_sha256=item.impronta)
    fact = Fatto(categoria="importo", campo="controllo_economico", valore="prova sintetica",
                 verifica="verificata", prove=[{"codice": "audit_economico", "dettaglio": json.dumps(audit.to_dict())}])
    registry.registra_fatti(TENANT, CASE, item, "documenti", [fact])
    runtime = context(monkeypatch, stores, fascicolo)
    monkeypatch.setattr(runtime, "build_audit", forbid)
    with Flask(__name__).app_context():
        report = runtime.ensure_fascicolo_sentenza_economic_analysis(CASE)
    assert report["analyzed"] == 1 and report["errors"] == 0
    assert stores.repo.list_economic_events(TENANT, fascicolo_id=CASE)
    assert stores.repo.verify_decisions()


def test_fatto_precaricato_superato_non_viene_attribuito_alla_nuova_fonte(stores, monkeypatch):
    import json
    from pct.registro_letture import Fatto
    from web.services import archivio_letture_runtime as archive
    from web.services.sentenza_economic_runtime import build_audit
    item, fascicolo = source()
    registry = stores.registry
    registry.registra_inventario(TENANT, CASE, [item])
    audit = build_audit(fascicolo=fascicolo, testo=SENT_DISTRAZIONE, cu_tiers=CU_TIERS)
    registry.registra_fatti(TENANT, CASE, item, "documenti", [
        Fatto(categoria="importo", campo="controllo_economico", valore="sintetico", verifica="verificata",
              prove=[{"codice": "audit_economico", "dettaglio": json.dumps(audit.to_dict())}])])
    cached = registry.fatti(TENANT, CASE)
    changed = replace(item, sha256="b" * 64, sha256_archivio="b" * 64)
    registry.registra_inventario(TENANT, CASE, [changed])
    fascicolo.documenti[0].hash_sha256 = changed.sha256_archivio
    runtime = context(monkeypatch, stores, fascicolo)
    monkeypatch.setattr(archive, "fatti_fascicolo", lambda *_a, **_kw: cached)
    monkeypatch.setattr(runtime, "build_audit", forbid)
    with Flask(__name__).app_context():
        report = runtime.ensure_fascicolo_sentenza_economic_analysis(CASE)
    assert report["errors"] == 1 and report["analyzed"] == 0
    assert stores.repo.list_sentenza_audits(TENANT, fascicolo_id=CASE) == []
    assert stores.repo.list_economic_events(TENANT) == []


def test_due_pubblicazioni_concorrenti_condividono_un_solo_ack(stores, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    from web.services.sentenza_economic_delivery import consegna_audit_salvato
    item, fascicolo = source()
    with monkeypatch.context() as fault:
        fault.setattr(stores.repo, "add_economic_event",
                      lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("interrotto")))
        with pytest.raises(RuntimeError):
            analyze(stores.repo, fascicolo, item)
    saved = stores.repo.list_sentenza_audits(TENANT, fascicolo_id=CASE)[0]
    workers = [SentenzaEconomicRepository(stores.repo.db_path, postgres_dsn=stores.repo.postgres_dsn,
                                          decisions_path=stores.repo._decisions.path) for _ in range(2)]
    start = threading.Barrier(2)

    def publish(repo):
        try:
            start.wait(timeout=10)
            return consegna_audit_salvato(saved, repo=repo, tenant=TENANT)
        finally:
            repo.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(publish, workers))
    assert sum(bool(r.get("delivery_completed")) for r in results) == 1
    assert sum(bool(r.get("delivery_reused")) for r in results) == 1
    assert len(stores.repo.list_decisions(tenant_id=TENANT)) == 1
    events = stores.repo.list_economic_events(TENANT, fascicolo_id=CASE)
    assert events and len({e["id"] for e in events}) == len(events)
    assert sorted(e["id"] for e in events) == sorted(e["id"] for e in results[0]["eventi"])
    assert stores.repo.verify_decisions()
