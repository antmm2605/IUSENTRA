"""Worker OCR con sorgente core SQLite/PostgreSQL, registro e coda nativi."""
from contextlib import contextmanager
from dataclasses import replace
import json
from pathlib import Path

import pytest

from pct.ocr_jobs import OCRJobStore
from pct.ocr_worker import _lavora_un_job
from pct.storage import StudioDB
from pct.storage_postgres import PostgresStudioDB
from tests.test_document_ai_readonly41 import consultazione
from tests.test_fascicoli_rinomina_sql_mirata import rename_case, commit


@pytest.fixture
def native(consultazione, tmp_path, monkeypatch):
    s = consultazione
    from web.services import ocr_job_context as context
    s.app.config.update(SEARCH_INDEX=str(tmp_path / "index.db"), FASCICOLI_DOCS=str(s.original.parent.parent))
    monkeypatch.setattr(context, "request_studio_reader", s.native_reader)

    @contextmanager
    def writer(_anchor):
        if getattr(s.backend, "backend_kind", "") == "postgresql":
            backend = PostgresStudioDB(s.backend.dsn, initialize_schema=False)
        else:
            backend = StudioDB(str(s.backend.db_path), initialize_schema=False)
        try:
            yield backend
        finally:
            backend.chiudi()
    monkeypatch.setattr(context, "worker_studio_writer", writer)
    s.store = OCRJobStore(str(tmp_path / "queue.db"))
    s.arguments = dict(percorso=str(s.original), hash_sha256=s.digest, id_fasc="F1",
                       id_doc="D1", nome_doc="prima.pdf", tipo_doc="ATTO",
                       index_path=s.app.config["SEARCH_INDEX"], tenant_id="tenant-a",
                       registro_path=s.app.config["REGISTRO_LETTURE_DB"])
    return s


def _run(s, monkeypatch, extractor=lambda *args: "Testo OCR sintetico"):
    monkeypatch.setattr("pct.ocr_worker.ocr_estrai_testo", extractor)
    with s.app.test_request_context("/__worker/ocr"):
        _lavora_un_job(s.store, "worker")


def _document(s):
    row = s.backend.conn.execute("SELECT documenti_json FROM fascicoli WHERE id='F1'").fetchone()
    return json.loads(row[0])[0]


def test_worker_nativo_preserva_originale_e_marca_solo_documento_corrente(native, monkeypatch):
    s = native
    before = s.original.read_bytes()
    other = dict(s.backend.fetchall_readonly("SELECT * FROM fascicoli WHERE id='F2'")[0])
    s.store.enqueue(**s.arguments)
    _run(s, monkeypatch)
    assert s.store.status_snapshot()["completati"] == 1
    assert _document(s)["ocr_estratto"] is True
    assert dict(s.backend.fetchall_readonly("SELECT * FROM fascicoli WHERE id='F2'")[0]) == other
    assert s.original.read_bytes() == before
    s.store.enqueue(**s.arguments)
    original = Path.read_bytes
    def no_original(path):
        if path.resolve() == s.original.resolve():
            pytest.fail("Esito positivo invariato riletto dall'OCR")
        return original(path)
    monkeypatch.setattr(Path, "read_bytes", no_original)
    _run(s, monkeypatch, lambda *a: pytest.fail("Motore OCR ripetuto"))
    assert s.store.status_snapshot()["completati"] == 2


@pytest.mark.parametrize("mismatch", ["tenant", "registry", "index", "path", "digest", "current_metadata"])
def test_job_non_corrente_non_legge_o_scrive_altro_studio(native, monkeypatch, mismatch, tmp_path):
    s = native
    args = dict(s.arguments)
    field = {"tenant": "tenant_id", "registry": "registro_path", "index": "index_path",
             "path": "percorso", "digest": "hash_sha256"}.get(mismatch)
    if field:
        args[field] = "b" * 64 if mismatch == "digest" else str(tmp_path / ("estraneo-" + mismatch))
    else:
        row = s.backend.conn.execute("SELECT documenti_json FROM fascicoli WHERE id='F1'").fetchone()
        documents = json.loads(row[0])
        documents[0]["hash_sha256"] = documents[0]["hash_contenuto_sha256"] = "b" * 64
        s.backend.conn.execute("UPDATE fascicoli SET documenti_json=? WHERE id='F1'", (json.dumps(documents),))
        commit(s.backend)
    s.store.enqueue(**args)
    monkeypatch.setattr(Path, "read_bytes", lambda *a: pytest.fail("Job non corrente apre un originale"))
    _run(s, monkeypatch, lambda *a: pytest.fail("Job non corrente avvia OCR"))
    assert s.store.status_snapshot()["errori"] == 1
    assert not Path(s.arguments["index_path"]).exists()
    assert not _document(s).get("ocr_estratto")
    from pct.registro_letture import RegistroLetture
    registry = RegistroLetture(s.arguments["registro_path"])
    assert registry.letture("tenant-a", "F1", lettore="ocr") == []


def test_cambio_core_durante_ocr_non_pubblica_la_revisione_nuova(native, monkeypatch):
    s = native
    def substitute(*args):
        row = s.backend.conn.execute("SELECT documenti_json FROM fascicoli WHERE id='F1'").fetchone()
        documents = json.loads(row[0])
        documents[0]["hash_sha256"] = documents[0]["hash_contenuto_sha256"] = "f" * 64
        s.backend.conn.execute("UPDATE fascicoli SET documenti_json=? WHERE id='F1'", (json.dumps(documents),))
        commit(s.backend)
        return "Testo della revisione precedente"
    s.store.enqueue(**s.arguments)
    _run(s, monkeypatch, substitute)
    assert s.store.status_snapshot()["completati"] == 0
    assert s.store.status_snapshot()["errori"] == 1
    assert not Path(s.arguments["index_path"]).exists() and not _document(s).get("ocr_estratto")
