"""Factory consultiva reale: SQL readonly, revisione corrente, nessun originale."""
from contextlib import contextmanager
import json
from types import SimpleNamespace

import pytest
from flask import Flask

from pct.document_intelligence.models import DocumentAIText, utc_now
from pct.document_intelligence.repository import DocumentAIRepository
from pct.registro_letture import Oggetto, RegistroLetture
from pct.storage import StudioDB
from pct.storage_postgres import PostgresStudioDB
from tests.test_document_intelligence_repository_sql import _record, _version
from tests.test_fascicoli_rinomina_sql_mirata import rename_case, commit


@pytest.fixture
def consultazione(rename_case, tmp_path, monkeypatch):
    manager, backend, original, digest = rename_case
    anchor = str(tmp_path / "fascicoli.json")
    # Preparazione solo della fixture, prima di proibire qualsiasi DDL.
    wrapped = SimpleNamespace(conn=backend.conn, backend_kind=getattr(backend, "backend_kind", "sqlite"))
    if getattr(backend, "backend_kind", "") == "postgresql":
        wrapped.raw_conn = backend.raw_conn
    repository = DocumentAIRepository.from_fascicoli_db(anchor, structured_db=wrapped)
    record = _record(id="doc-ai", tenant_id="tenant-a", fascicolo_id="F1",
                     sha256=digest, status="ready", current_version_id="v1")
    repository.create_document_record(record)
    repository.create_version(_version(id="v1", document_id=record.id, tenant_id="tenant-a",
                                      fascicolo_id="F1", sha256=digest))
    repository.save_extracted_text(DocumentAIText(record.id, "v1", "tenant-a", "F1",
                                                "Testo corrente sintetico.", [], "storico", utc_now()))
    registry = RegistroLetture(tmp_path / "letture.db")
    registry.registra_inventario("tenant-a", "F1", [
        Oggetto("documento", "D1", sha256=digest, sha256_archivio=digest)])
    app = Flask(__name__)
    app.config.update(REGISTRO_LETTURE_DB=str(tmp_path / "letture.db"), MULTI_TENANT=False)
    from web.services import document_intelligence_runtime as runtime
    from web.services import document_intelligence_readonly as readonly
    from web.services import registro_letture_runtime as reads
    monkeypatch.setattr(runtime, "fascicoli_db_path", lambda: anchor)
    monkeypatch.setattr(runtime, "document_ai_tenant_id", lambda: "tenant-a")
    monkeypatch.setattr(reads, "tenant_corrente", lambda: "tenant-a")
    monkeypatch.setattr(reads, "cifratura_attiva", lambda: False)

    @contextmanager
    def native_reader(_anchor):
        if getattr(backend, "backend_kind", "") == "postgresql":
            reader = PostgresStudioDB(backend.dsn, initialize_schema=False, readonly=True)
        else:
            reader = StudioDB(str(backend.db_path), initialize_schema=False, readonly=True)
        try:
            yield reader
        finally:
            reader.chiudi()

    monkeypatch.setattr(readonly, "request_studio_reader", native_reader)
    def forbidden(*args, **kwargs):
        raise AssertionError("Consultazione ha inizializzato o scritto")
    monkeypatch.setattr(runtime, "get_request_studio_db", forbidden)
    monkeypatch.setattr(runtime, "get_fascicoli", forbidden)
    monkeypatch.setattr(DocumentAIRepository, "_ensure_sql_schema", forbidden)
    try:
        yield SimpleNamespace(app=app, backend=backend, repository=repository, record=record,
                              original=original, digest=digest, native_reader=native_reader)
    finally:
        registry.close()


def test_lex_readonly_riusa_testo_e_audit_consultativo_senza_writer(consultazione, monkeypatch):
    from web.services.document_intelligence_runtime import build_document_ai_service
    from pathlib import Path
    s = consultazione
    original = Path.read_bytes
    def no_source(path):
        if path.resolve() == s.original.resolve():
            raise AssertionError("Un originale non deve essere aperto dalla consultazione")
        return original(path)
    monkeypatch.setattr(Path, "read_bytes", no_source)
    with s.app.test_request_context("/lex"):
        service = build_document_ai_service(read_only=True)
        result = service.get_fascicolo_document_text(
            "tenant-a", "F1", "doc-ai", {"skip_permission_check": True, "user_id": "operatore"})
        assert result.text == "Testo corrente sintetico."
        assert len(service.list_fascicolo_documents("tenant-a", "F1", {"skip_permission_check": True})) == 1
        assert service.repository.get_extracted_text("tenant-a", "F1", "doc-ai", "altra-versione") is None
        with pytest.raises(PermissionError):
            service.repository.list_documents("altro-studio", "F1")
    with s.native_reader("") as readonly:
        with pytest.raises(Exception):
            readonly.conn.execute("UPDATE fascicoli SET documenti_json='[]' WHERE id='F1'")


def test_sha_corrente_cambiato_esclude_testo_prima_del_worker(consultazione):
    from web.services.document_intelligence_runtime import build_document_ai_service
    s = consultazione
    row = s.backend.conn.execute("SELECT documenti_json FROM fascicoli WHERE id='F1'").fetchone()
    docs = json.loads(row[0])
    docs[0]["hash_sha256"] = docs[0]["hash_contenuto_sha256"] = "f" * 64
    s.backend.conn.execute("UPDATE fascicoli SET documenti_json=? WHERE id='F1'", (json.dumps(docs),))
    commit(s.backend)
    # Ricevuta e indice vecchi rimangono intatti: è il metadato vivo a escluderli.
    with s.app.test_request_context("/lex"):
        service = build_document_ai_service(read_only=True)
        assert service.repository.list_documents("tenant-a", "F1") == []
        assert service.repository.get_extracted_text("tenant-a", "F1", "doc-ai", "v1") is None
        assert service.repository.search_extracted_text("tenant-a", "F1", "doc-ai", "corrente", {}) == []
    assert s.repository.get_document("tenant-a", "F1", "doc-ai").sha256 == s.digest


def test_testo_sql_parziale_non_viene_esposto_dalla_consultazione(consultazione):
    from web.services.document_intelligence_runtime import build_document_ai_service
    s = consultazione
    text = s.repository.get_extracted_text("tenant-a", "F1", "doc-ai", "v1")
    text.warnings = ["text_truncated"]
    s.repository.save_extracted_text(text)
    with s.app.test_request_context("/lex"):
        assert build_document_ai_service(read_only=True).repository.get_extracted_text(
            "tenant-a", "F1", "doc-ai", "v1") is None
