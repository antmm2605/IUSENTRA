from dataclasses import dataclass
from pathlib import Path

import pytest

from lex.retrieval.documenti import search_document_sources
from lex.tools import fascicolo_documents
from pct.document_intelligence.models import (
    DocumentAIPageText,
    DocumentAIRecord,
    DocumentAIText,
    utc_now,
)
from pct.document_intelligence.security import DocumentAIValidationError


@dataclass
class FakeIndexService:
    calls: list

    def list_fascicolo_documents(self, tenant_id, fascicolo_id, user_context):
        self.calls.append(("list", tenant_id, fascicolo_id, user_context))
        return [
            _record(id="doc-ready", status="ready", original_filename="atto.pdf"),
            _record(id="doc-error", status="error", original_filename="bozza.pdf"),
        ]

    def get_fascicolo_document(self, tenant_id, fascicolo_id, document_id, user_context):
        self.calls.append(("get", tenant_id, fascicolo_id, document_id, user_context))
        status = "ready" if document_id == "doc-ready" else "error"
        return _record(id=document_id, status=status)

    def get_fascicolo_document_text(self, tenant_id, fascicolo_id, document_id, user_context):
        self.calls.append(("text", tenant_id, fascicolo_id, document_id, user_context))
        return DocumentAIText(
            document_id=document_id,
            version_id="ver-1",
            tenant_id=tenant_id,
            fascicolo_id=fascicolo_id,
            text="Clausola risolutiva e testo indicizzato.",
            pages=[DocumentAIPageText(page_number=1, text="Clausola risolutiva e testo indicizzato.")],
            extraction_engine="test-index",
            created_at=utc_now(),
        )

    def search_fascicolo_document(self, tenant_id, fascicolo_id, document_id, query, user_context, max_results=20):
        self.calls.append(("search", tenant_id, fascicolo_id, document_id, query, max_results))
        return []


def _record(**overrides):
    payload = {
        "id": "doc-ready",
        "tenant_id": "tenant-a",
        "fascicolo_id": "fas-1",
        "original_filename": "atto.pdf",
        "safe_filename": "atto.pdf",
        "file_type": "pdf",
        "mime_type": "application/pdf",
        "size_bytes": 10,
        "sha256": "a" * 64,
        "status": "ready",
        "current_version_id": "ver-1",
        "page_count": 1,
        "created_by": "user",
        "created_at": utc_now(),
        "updated_at": utc_now(),
    }
    payload.update(overrides)
    return DocumentAIRecord(**payload)


def test_tool_list_mostra_solo_documenti_ready_e_count_non_pronti():
    service = FakeIndexService([])

    payload = fascicolo_documents.list_fascicolo_documents(
        "fas-1",
        service=service,
        tenant_id="tenant-a",
        user_context={"user_id": "lex"},
    )

    assert [item["document_id"] for item in payload["documents"]] == ["doc-ready"]
    assert payload["not_ready_count"] == 1


def test_tool_read_rifiuta_documento_non_ready():
    service = FakeIndexService([])

    with pytest.raises(DocumentAIValidationError):
        fascicolo_documents.read_fascicolo_document(
            "fas-1",
            "doc-error",
            service=service,
            tenant_id="tenant-a",
            user_context={"user_id": "lex"},
        )


def test_retrieval_documenti_usa_indice_automatico_senza_filesystem():
    service = FakeIndexService([])

    items = search_document_sources(
        "fas-1",
        "clausola",
        {
            "document_ai_service": service,
            "document_ai_tenant_id": "tenant-a",
            "document_ai_user_context": {"user_id": "lex"},
        },
    )

    assert any(item.source_type == "documento_indicizzato" for item in items)
    assert any(item.source_type == "documento_indice_stato" for item in items)
    assert "Clausola risolutiva" in " ".join(item.content for item in items)
    assert not any(call[0] == "filesystem" for call in service.calls)


def test_tool_non_legge_file_direttamente():
    source = Path("lex/tools/fascicolo_documents.py").read_text(encoding="utf-8")

    assert "read_text(" not in source
    assert "read_bytes(" not in source
    assert "open(" not in source
    assert "Path(" not in source



def test_retrieval_consultivo_non_avvia_indicizzazione_o_retry(monkeypatch):
    import lex.retrieval.documenti as documents
    service = FakeIndexService([])
    starts = []
    monkeypatch.setattr(documents, "_resolve_index_runtime",
                        lambda context: (service, "tenant-a", {"user_id": "lex"}))
    monkeypatch.setattr(documents, "_prepare_index_for_lex", lambda *args: starts.append(args))
    items = search_document_sources("fas-1", "clausola", {})
    assert any(item.source_type == "documento_indicizzato" for item in items)
    assert starts == []


def test_indice_indisponibile_non_riapre_originali_e_non_diventa_ricerca_vuota(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import lex.retrieval.documenti as documents
    import web.helpers
    original = tmp_path / "atto.txt"
    original.write_text("testo da non rileggere", encoding="utf-8")
    doc = SimpleNamespace(id="original", nome=original.name, percorso=original.name,
                          tipo=SimpleNamespace(value="ATTO"), note="", descrizione="")
    store = SimpleNamespace(documents_dir=tmp_path, get=lambda _: SimpleNamespace(documenti=[doc]))
    reads = []
    monkeypatch.setattr(documents, "_resolve_index_runtime", lambda context: None)
    monkeypatch.setattr(documents, "_extract_docling_result", lambda *args: (None, ""))
    monkeypatch.setattr(documents, "_extract_text", lambda *args: reads.append(args) or "testo riletto")
    monkeypatch.setattr(web.helpers, "get_fascicoli", lambda: store)
    items = search_document_sources("fas-1", "atto", {})
    assert reads == []
    assert len(items) == 1
    assert items[0].metadata["status"] == "unavailable"
    assert items[0].metadata["file_reads"] == 0


@pytest.mark.parametrize(
    "errore_sql",
    [False, True],
    ids=["letture-pendenti", "archivio-sql-indisponibile"],
)
def test_consultazione_sql_distingue_letture_pendenti_e_archivio_indisponibile(
    monkeypatch, errore_sql
):
    import sqlite3

    from flask import Flask

    import lex.retrieval.documenti as documents
    from web.services import document_intelligence_runtime as runtime

    user_context = {"user_id": "avvocato-a"}
    factory_calls = []
    forbidden_calls = []

    class EmptyOrUnavailableIndex(FakeIndexService):
        def list_fascicolo_documents(self, tenant_id, fascicolo_id, user_context):
            self.calls.append(("list", tenant_id, fascicolo_id, user_context))
            if errore_sql:
                raise sqlite3.OperationalError(
                    "SQL_PRIVATE_SENTINEL: database temporaneamente indisponibile"
                )
            return []

    service = EmptyOrUnavailableIndex([])

    def build_service(*, read_only=False):
        factory_calls.append(read_only)
        return service

    def forbidden_operation(*args, **kwargs):
        forbidden_calls.append((args, kwargs))
        raise AssertionError(
            "La consultazione non deve indicizzare o leggere gli originali"
        )

    monkeypatch.setattr(runtime, "build_document_ai_service", build_service)
    monkeypatch.setattr(runtime, "document_ai_tenant_id", lambda: "tenant-a")
    monkeypatch.setattr(runtime, "document_ai_user_context", lambda: user_context)
    monkeypatch.setattr(
        runtime, "build_lex_indexing_summary_payload", forbidden_operation
    )
    monkeypatch.setattr(
        documents, "_prepare_index_for_lex", forbidden_operation
    )
    monkeypatch.setattr(documents, "_extract_text", forbidden_operation)
    monkeypatch.setattr(
        documents, "_extract_docling_result", forbidden_operation
    )

    app = Flask(__name__)
    with app.test_request_context("/assistente"):
        items = search_document_sources(
            "fas-1",
            "clausola",
            {"lex_indexing": {"total_documents": 3, "ready": 0}},
        )

    assert factory_calls == [True]
    assert service.calls == [
        ("list", "tenant-a", "fas-1", user_context),
    ]
    assert service.calls[0][3] is user_context
    assert forbidden_calls == []
    assert len(items) == 1

    item = items[0]
    assert item.source_type == "documento_indice_stato"
    assert item.metadata["authority"] == "internal_document_intelligence_index"
    assert "SQL_PRIVATE_SENTINEL" not in (
        f"{item.title} {item.content} {item.metadata!r}"
    )

    if errore_sql:
        assert item.source_id == "fas-1:documenti-ai:unavailable"
        assert item.metadata["status"] == "unavailable"
        assert item.metadata["read_mode"] == "sql_only"
        assert item.metadata["file_reads"] == 0
        assert "not_ready_count" not in item.metadata
    else:
        assert item.source_id == "fas-1:documenti-ai:not-ready"
        assert item.metadata["not_ready_count"] == 3
        assert "3 documenti non ancora indicizzati o non pronti" in item.content
        assert item.metadata.get("status") not in {
            "unavailable",
            "no_saved_text",
        }
