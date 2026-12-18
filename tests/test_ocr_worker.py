from __future__ import annotations

import os
import sqlite3
import threading
import time
from pathlib import Path

from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
from pct.ocr_jobs import OCRJobStore
from pct.ocr_worker import serve_ocr_worker
from web.services.ocr_runtime import build_ocr_runtime


def test_ocr_runtime_persistente_accoda_job(tmp_path: Path):
    search_index = tmp_path / "search" / "index.db"
    queue_db = tmp_path / "search" / "ocr_jobs.db"
    runtime = build_ocr_runtime(queue_db_path=str(queue_db), search_index_path=str(search_index))

    runtime.enqueue(
        percorso=str(tmp_path / "documento.pdf"),
        hash_sha256="hash-001",
        id_fasc="FASC1",
        id_doc="DOC1",
        nome_doc="documento.pdf",
        tipo_doc="ATTO",
        index_path=str(search_index),
    )

    snapshot = runtime.status_snapshot()
    assert snapshot["enabled"] is True
    assert snapshot["in_coda"] == 1
    assert queue_db.exists()


def test_ocr_worker_processa_job_e_marca_completato(tmp_path: Path, monkeypatch):
    from tests.test_archivio_letture_runtime import _app, _seed, _fascicolo
    from pct.ocr_worker import _lavora_un_job
    from web.services.registro_letture_runtime import aggiorna_inventario, registro_corrente, tenant_corrente
    app = _app(tmp_path)
    fid, did, _ = _seed(app)
    store = OCRJobStore(str(tmp_path / "search" / "ocr_jobs.db"))
    with app.test_request_context("/__fixture/ocr", method="POST"):
        case = _fascicolo(app, fid)
        registry, tenant = registro_corrente(), tenant_corrente()
        aggiorna_inventario(case, registro=registry, con_pec=False)
        document = next(doc for doc in case.documenti if doc.id == did)
        manager = app.extensions["core_runtime"]["get_fascicoli"]()
        store.enqueue(percorso=str(manager.percorso_documento(fid, did)),
            hash_sha256=document.hash_sha256, id_fasc=fid, id_doc=did,
            nome_doc=document.nome, tipo_doc="ATTO", index_path=app.config["SEARCH_INDEX"],
            tenant_id=tenant, registro_path=str(registry.db_path))
    monkeypatch.setattr("pct.ocr_worker.ocr_estrai_testo", lambda payload, nome: "Testo OCR di prova")
    _lavora_un_job(store, "ocr-worker", app=app)
    assert store.status_snapshot()["completati"] == 1
    assert store.status_snapshot()["errori"] == 0
    with app.app_context():
        assert next(doc for doc in _fascicolo(app, fid).documenti if doc.id == did).ocr_estratto
        assert registro_corrente().letture(tenant, fid, lettore="ocr")[0].stato == "letto"

def test_ocr_job_store_fallback_su_delete_quando_wal_non_disponibile(monkeypatch, tmp_path: Path):
    commands: list[str] = []

    class FakeConnection:
        def __init__(self):
            self.row_factory = None

        def execute(self, sql, *args, **kwargs):
            commands.append(sql)
            if sql == "PRAGMA journal_mode = WAL":
                raise sqlite3.OperationalError("database is locked")
            return self

        def executescript(self, script):
            commands.append(script)
            return None

        def commit(self):
            return None

    monkeypatch.setattr("pct.ocr_jobs.sqlite3.connect", lambda *args, **kwargs: FakeConnection())

    OCRJobStore(str(tmp_path / "search" / "ocr_jobs.db"))

    assert "PRAGMA busy_timeout = 5000" in commands
    assert "PRAGMA journal_mode = WAL" in commands
    assert "PRAGMA journal_mode = DELETE" in commands
