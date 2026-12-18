"""Acquisizioni forensi reali e controller SQLite/PostgreSQL, solo fonti sintetiche."""
import hashlib
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from legal_document_ingestion import LegalDocumentIngestionService, LegalDocumentRepository
from pct.registro_letture.controller_modello import FonteSuperata, PrenotazionePersa
from tests.test_registro_letture_controller41 import CASE, TENANT, doc, registry


@pytest.fixture
def acquired(registry, tmp_path):
    r, open_registry = registry
    repository = LegalDocumentRepository(tmp_path / "forense.db", tmp_path / "evidenze")
    service = LegalDocumentIngestionService(repository, [{
        "id": "F-1234", "numero_rg": "1234/2026", "ufficio": "Tribunale di Milano",
        "nome_cliente": "Mario Rossi", "controparte": "Alfa S.r.l.",
    }])
    service.reading_registry, service.reading_tenant_id = r, TENANT
    service.source_tenant_id = TENANT
    return SimpleNamespace(service=service, repository=repository, registry=r,
                           open_registry=open_registry)


def source(s, name="atto.txt", text="Tribunale di Milano Atto di citazione R.G. 1234/2026 attore: Mario Rossi"):
    return s.service.ingest_bytes(tenant_id=TENANT, filename=name, content=text.encode(),
                                  fascicolo_id="F-1234", auto_process=False)["document"]


def replace_source(s, document, text):
    data = text.encode()
    uri = s.repository.write_file(TENANT, document["original_filename"], data)
    with s.repository.connect() as conn:
        conn.execute("UPDATE documents SET stored_uri=?,sha256=?,file_size=? WHERE tenant_id=? AND id=?",
                     (uri, hashlib.sha256(data).hexdigest(), len(data), TENANT, document["id"]))
        conn.commit()


def count(s, table):
    assert table in {"document_ocr_runs", "document_classifications", "document_events"}
    with s.repository.connect() as conn:
        return conn.execute("SELECT count(*) FROM " + table).fetchone()[0]


def test_forense_due_zero_uno_zero_senza_versione_o_altri_documenti(acquired, monkeypatch):
    s = acquired
    ordinary = doc("ordinario")
    s.registry.registra_inventario(TENANT, CASE, [ordinary])
    documents = [source(s, "primo.txt"), source(s, "secondo.txt")]
    calls = []
    native = s.repository.read_file
    def observed(uri):
        calls.append(uri)
        return native(uri)
    monkeypatch.setattr(s.repository, "read_file", observed)
    for document in documents:
        result = s.service.process_document(TENANT, document["id"])
        assert result["ocr"]["ocr_run"]["corrected_text"]
    assert len(calls) == 2 and count(s, "document_ocr_runs") == 2
    counts = count(s, "document_classifications"), count(s, "document_events")
    monkeypatch.setattr("pct.registro_letture.lettori._VERSIONI",
                        {**__import__("pct.registro_letture.lettori", fromlist=["_VERSIONI"])._VERSIONI,
                         "ocr_forense": lambda: "versione-successiva",
                         "analisi_forense": lambda: "versione-successiva"})
    for document in documents:
        s.service.process_document(TENANT, document["id"])
    assert len(calls) == 2
    assert counts == (count(s, "document_classifications"), count(s, "document_events"))
    replace_source(s, documents[0], "Tribunale di Milano Atto di citazione R.G. 1234/2026 attore: Mario Rossi testo nuovo")
    for document in documents:
        s.service.process_document(TENANT, document["id"])
    assert len(calls) == 3 and count(s, "document_ocr_runs") == 3
    for document in documents:
        s.service.process_document(TENANT, document["id"])
    assert len(calls) == 3 and s.registry.oggetti(TENANT, CASE) == [ordinary]


@pytest.mark.parametrize("fault", ["token", "source"])
def test_forense_token_o_fonte_persi_non_pubblicano(acquired, monkeypatch, fault):
    from legal_document_ingestion import reading_controller as controller
    s = acquired
    document = source(s)
    native = controller.compute
    def changed(*args):
        calculated = native(*args)
        if fault == "source":
            replace_source(s, document, "Revisione sopraggiunta")
        else:
            other = s.open_registry()
            with other.connection() as conn:
                conn.execute("UPDATE letture_lavori SET token='altro-worker' WHERE lettore='ocr_forense'")
        return calculated
    monkeypatch.setattr(controller, "compute", changed)
    with pytest.raises(PrenotazionePersa):
        s.service.run_ocr(TENANT, document["id"])
    assert count(s, "document_ocr_runs") == 0
    assert count(s, "document_classifications") == 0
    fid = "acquisizione-forense:" + document["id"]
    assert s.registry.letture(TENANT, fid) == []
    assert not list((s.repository.storage_root / "legal_ocr").rglob("runs_index.jsonl"))
    assert not list(s.repository.storage_root.glob("pending-ocr-*"))


def test_forense_parziale_non_completa_e_recupero_riguarda_solo_fonte(acquired, monkeypatch):
    from legal_document_ingestion import reading_controller as controller
    s = acquired
    document = source(s)
    other = source(s, "altro.txt")
    native = controller.compute
    def partial(*args):
        value = native(*args)
        value["run"]["warnings"] = ["Estrazione parziale: testo troncato"]
        return value
    monkeypatch.setattr(controller, "compute", partial)
    first = s.service.process_document(TENANT, document["id"])
    assert first["validation"]["result"] == "needs_review" and first["lex"]["status"] == "blocked"
    assert count(s, "document_classifications") == 0
    fid = "acquisizione-forense:" + document["id"]
    assert all(receipt.stato != "letto" for receipt in s.registry.letture(TENANT, fid))
    with monkeypatch.context() as unchanged:
        unchanged.setattr(s.repository, "read_file", lambda *a: pytest.fail("Negativo riletto automaticamente"))
        s.service.process_document(TENANT, document["id"])
    monkeypatch.setattr(controller, "compute", native)
    result = s.service.run_ocr(TENANT, document["id"], retry=True)
    assert not result["ocr_run"]["warnings"]
    assert any(receipt.stato == "letto" for receipt in s.registry.letture(TENANT, fid))
    assert s.registry.letture(TENANT, "acquisizione-forense:" + other["id"]) == []
    assert count(s, "document_ocr_runs") == 2  # il tentativo negativo resta conservato


def test_forense_successo_sql_senza_ack_riusato_senza_originale(acquired, monkeypatch):
    s = acquired
    document = source(s)
    s.service.run_ocr(TENANT, document["id"])
    fid = "acquisizione-forense:" + document["id"]
    with s.registry.connection() as conn:
        conn.execute("DELETE FROM letture WHERE tenant_id=? AND fascicolo_id=? AND lettore='ocr_forense'", (TENANT, fid))
        conn.execute("UPDATE letture_lavori SET stato='pending',token='',lease_until='' WHERE tenant_id=? AND fascicolo_id=?",
                     (TENANT, fid))
    monkeypatch.setattr(s.repository, "read_file", lambda *a: pytest.fail("Originale riletto dopo commit tecnico"))
    result = s.service.run_ocr(TENANT, document["id"])
    assert result["ocr_run"]["corrected_text"] and count(s, "document_ocr_runs") == 1
    assert s.registry.letture(TENANT, fid)[0].stato == "letto"


def test_forense_testo_storico_attribuibile_riusato_e_correzioni_preservate(acquired, monkeypatch):
    from legal_document_ingestion.evidence_hash import utc_now
    s = acquired
    document = source(s)
    s.repository.insert_ocr_run(TENANT, document["id"], {
        "id": "run-storico", "engine": "native-text", "engine_version": "precedente",
        "started_at": utc_now(), "completed_at": utc_now(), "raw_text": "testo originario",
        "corrected_text": "testo corretto", "page_count": 1, "confidence_document": 1,
        "warnings": [], "errors": [],
    }, [], actor="avvocato")
    s.repository.complete_review(TENANT, document["id"], {"status": "validated"}, actor="avvocato")
    monkeypatch.setattr(s.repository, "read_file", lambda *a: pytest.fail("Esito storico riletto"))
    result = s.service.run_ocr(TENANT, document["id"])
    assert result["ocr_run"]["id"] == "run-storico"
    assert result["ocr_run"]["corrected_text"] == "testo corretto"
    assert s.repository.get_document(TENANT, document["id"])["reviewed_by"] == "avvocato"


def test_forense_impronta_fisica_discordante_o_studio_estraneo_non_certificati(acquired, monkeypatch):
    s = acquired
    document = source(s)
    with pytest.raises(KeyError):
        s.service.run_ocr("studio-estraneo", document["id"])
    from legal_document_ingestion.repository import safe_join
    safe_join(s.repository.storage_root, document["stored_uri"]).write_bytes(b"file alterato")
    with pytest.raises(FonteSuperata):
        s.service.run_ocr(TENANT, document["id"])
    assert count(s, "document_ocr_runs") == 0


def test_forense_senza_controller_non_apre_originali(tmp_path, monkeypatch):
    repository = LegalDocumentRepository(tmp_path / "forense.db", tmp_path / "evidenze")
    service = LegalDocumentIngestionService(repository)
    document = service.ingest_bytes(tenant_id=TENANT, filename="a.txt", content=b"testo", auto_process=False)["document"]
    monkeypatch.setattr(repository, "read_file", lambda *a: pytest.fail("Lettura priva di controller"))
    with pytest.raises(RuntimeError, match="Registro nativo"):
        service.process_document(TENANT, document["id"])


def test_repository_forense_consultivo_non_crea_schema_o_originali(tmp_path, monkeypatch):
    repository = LegalDocumentRepository(tmp_path / "forense.db", tmp_path / "evidenze")
    repository.insert_document(dict(id="d", tenant_id=TENANT, original_filename="d.txt", mime_type="text/plain"), content=b"testo")
    before = repository.db_path.read_bytes()
    monkeypatch.setattr(Path, "read_bytes", lambda *a: pytest.fail("Consultazione apre originale"))
    readonly = LegalDocumentRepository(repository.db_path, repository.storage_root, read_only=True)
    assert readonly.get_document(TENANT, "d")["id"] == "d"
    assert readonly.get_ocr_overlay(TENANT, "d")["ocr_run"] is None
    with readonly.connect() as conn, pytest.raises(sqlite3.OperationalError):
        conn.execute("CREATE TABLE proibita(id INTEGER)")
    monkeypatch.undo()
    assert repository.db_path.read_bytes() == before


def test_factory_web_nativa_usa_controller_e_consultazione_sola_lettura(tmp_path, monkeypatch):
    from tests.test_archivio_letture_runtime import _app
    from web.services.legal_document_ingestion_runtime import (
        build_legal_document_repository, build_legal_document_service, legal_document_tenant_id,
    )
    from legal_document_ingestion.repository import safe_join
    app = _app(tmp_path)
    app.config.update(LEGAL_DOCUMENTS_DB=str(tmp_path / "forense.db"),
                      LEGAL_DOCUMENTS_STORAGE=str(tmp_path / "prove-forensi"))
    with app.test_request_context("/api/documents/upload", method="POST"):
        service = build_legal_document_service()
        tenant = legal_document_tenant_id()
        document = service.ingest_bytes(tenant_id=tenant, filename="atto.txt",
            content=b"Tribunale di Milano Atto di citazione R.G. 1234/2026", auto_process=False)["document"]
        first = service.run_ocr(tenant, document["id"])
        assert first["ocr_run"]["corrected_text"]
        original = safe_join(service.repository.storage_root, document["stored_uri"])
    read = Path.read_bytes
    def guarded(path):
        if path.resolve() == original.resolve():
            pytest.fail("La factory web riapre un originale invariato")
        return read(path)
    monkeypatch.setattr(Path, "read_bytes", guarded)
    with app.test_request_context("/api/documents/ocr", method="POST"):
        service = build_legal_document_service()
        assert service.run_ocr(tenant, document["id"])["ocr_run"]["id"] == first["ocr_run"]["id"]
    with app.test_request_context("/api/documents", method="GET"):
        repository = build_legal_document_repository()
        assert repository.read_only and repository.get_ocr_overlay(tenant, document["id"])["ocr_run"]["id"]
        with repository.connect() as conn, pytest.raises(sqlite3.OperationalError):
            conn.execute("CREATE TABLE proibita(id INTEGER)")


def test_forense_revisione_nuova_esclude_date_vecchie_preserva_decisione_storica(acquired):
    s = acquired
    document = source(s, text="Verbale udienza R.G. 1234/2026 udienza rinviata al 10/10/2026 Tribunale di Milano")
    first = s.service.process_document(TENANT, document["id"])
    event = next(row for row in first["events"] if row["event_type"] == "udienza")
    s.repository.approve_events(TENANT, document["id"], [event["id"]], actor="avvocato")
    replace_source(s, document, "Verbale udienza R.G. 1234/2026 udienza rinviata al 12/12/2026 Tribunale di Milano")
    second = s.service.process_document(TENANT, document["id"])
    assert second["events"] and event["id"] not in {row["id"] for row in second["events"]}
    assert all("10/10/2026" not in str(row) for row in second["entities"] + second["events"])
    assert any("12/12/2026" in str(row) or "2026-12-12" in str(row) for row in second["events"])
    with s.repository.connect() as conn:
        old = conn.execute("SELECT status FROM document_events WHERE id=?", (event["id"],)).fetchone()
    assert old["status"] == "approved"
