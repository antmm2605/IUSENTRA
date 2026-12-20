"""Indice nativo e controller reali su archivi sintetici SQLite/PostgreSQL."""
from dataclasses import replace
import hashlib
from pathlib import Path

import pytest

from pct.document_intelligence import DocumentAIRepository, DocumentAIService
from pct.document_intelligence.extraction import ExtractionResult
from pct.document_intelligence.models import DocumentAIText, utc_now
from pct.document_intelligence.reading_controller import DocumentReadingController
from pct.document_intelligence.sources import DocumentAISource
from pct.registro_letture import Oggetto
from pct.registro_letture.controller_modello import PrenotazionePersa
from tests.test_registro_letture_controller41 import registry, TENANT, CASE
from tests.test_document_intelligence_repository_sql import _record, _version

CONTEXT = {"user_id": "controller-sintetico", "skip_permission_check": True}


@pytest.fixture
def indexed(registry, tmp_path):
    r, reopen = registry
    if r.backend_kind == "postgres":
        repo = DocumentAIRepository.from_postgres_dsn(r.postgres_dsn, storage_root=tmp_path / "index")
    else:
        repo = DocumentAIRepository.from_sqlite_db(tmp_path / "index.db", storage_root=tmp_path / "index")
    service = DocumentAIService(repo)
    service._reading_controller_factory = lambda tenant, fid, sources: DocumentReadingController(
        r, tenant, fid, r.oggetti(tenant, fid), lambda obj: None)
    try:
        yield r, reopen, repo, service
    finally:
        repo.close()


def source(tmp_path, identifier="d1", content=b"Contenuto sintetico del documento.", *, encrypted=False):
    path = tmp_path / (identifier + ".txt")
    raw = b"CIFRATO:" + content if encrypted else content
    path.write_bytes(raw)
    digest, archived = hashlib.sha256(content).hexdigest(), hashlib.sha256(raw).hexdigest()
    obj = Oggetto(tipo="documento", oggetto_id=identifier, nome=path.name,
                  sha256="" if encrypted else digest, sha256_archivio=archived, dimensione=len(raw))
    item = DocumentAISource(TENANT, CASE, identifier, "documenti_fascicolo", path.name, path.name,
                            "txt", "text/plain", len(raw), archived, "",
                            metadata={"documento_id": identifier}, content_path=path,
                            decrypt=(lambda data: data.removeprefix(b"CIFRATO:")) if encrypted else None)
    return obj, item


def run(service, sources, **options):
    return service.process_lex_indexing_sources(TENANT, CASE, sources, CONTEXT,
                                                aggiorna_catalogo=False, **options)


def trace_reads(monkeypatch, paths):
    calls, original = [], Path.read_bytes
    selected = {Path(p).resolve() for p in paths}
    def read(path):
        if path.resolve() in selected:
            calls.append(path.name)
        return original(path)
    monkeypatch.setattr(Path, "read_bytes", read)
    return calls


def legacy_ready(repo, obj, *, warnings=None, text="Testo integrale già estratto."):
    record = _record(id="old", tenant_id=TENANT, fascicolo_id=CASE,
                     sha256=obj.sha256, status="ready", current_version_id="v-old")
    repo.create_document_record(record)
    repo.create_version(_version(document_id="old", id="v-old", tenant_id=TENANT,
                                 fascicolo_id=CASE, sha256=obj.sha256))
    repo.save_extracted_text(DocumentAIText(
        "old", "v-old", TENANT, CASE, text, [], "pdf-inspector.versione-storica",
        utc_now(), warnings or []))
    return record


def test_due_zero_uno_zero_e_versione_nuova_non_rilegge(indexed, tmp_path, monkeypatch):
    r, _, repo, service = indexed
    one, first = source(tmp_path)
    two, second = source(tmp_path, "d2", b"Secondo documento sintetico.")
    r.registra_inventario(TENANT, CASE, [one, two])
    calls = trace_reads(monkeypatch, [first.content_path, second.content_path])
    assert run(service, [first, second]).summary.ready == 2
    assert sorted(calls) == ["d1.txt", "d2.txt"]
    before = {item.oggetto_id: item.to_dict() for item in r.letture(TENANT, CASE)}
    calls.clear()
    monkeypatch.setattr("pct.registro_letture.repository.versione_lettore", lambda _: "nuova")
    # Nuove sorgenti pigre, nessuna cache RAM di byte usata per nascondere letture.
    one, first = source(tmp_path)
    two, second = source(tmp_path, "d2", b"Secondo documento sintetico.")
    assert run(service, [first, second]).summary.ready == 2 and calls == []
    changed, first = source(tmp_path, content=b"Revisione nuova del primo documento.")
    r.registra_inventario(TENANT, CASE, [changed, two])
    assert run(service, [first, second]).summary.ready == 2 and calls == ["d1.txt"]
    assert next(item for item in r.letture(TENANT, CASE) if item.oggetto_id == "d2").to_dict() == before["d2"]
    calls.clear()
    assert run(service, [first, second]).summary.ready == 2 and calls == []


def test_testo_positivo_storico_riusato_senza_originale_ne_versione(indexed, tmp_path, monkeypatch):
    r, _, repo, service = indexed
    obj, item = source(tmp_path)
    item.filename = item.safe_filename = "documento.pdf"
    r.registra_inventario(TENANT, CASE, [obj])
    legacy_ready(repo, obj)
    calls = trace_reads(monkeypatch, [item.content_path])
    monkeypatch.setattr("pct.document_intelligence.pdf_inspector_engine.ENGINE_VERSION", "versione-futura")
    assert run(service, [item]).summary.ready == 1
    assert calls == [] and r.letture(TENANT, CASE)[0].stato == "letto"


@pytest.mark.parametrize("warnings,text", [(["text_truncated"], "Estratto parziale"), ([], "")])
def test_successo_legacy_incompleto_non_si_certifica_ne_rilegge(indexed, tmp_path, monkeypatch, warnings, text):
    r, _, repo, service = indexed
    obj, item = source(tmp_path)
    r.registra_inventario(TENANT, CASE, [obj])
    legacy_ready(repo, obj, warnings=warnings, text=text)
    calls = trace_reads(monkeypatch, [item.content_path])
    result = run(service, [item])
    assert result.summary.errors == 1 and result.summary.ready == 0 and calls == []
    assert r.letture(TENANT, CASE)[0].stato == "errore"


def test_digest_cifrato_appreso_solo_nella_prenotazione_corrente(indexed, tmp_path):
    r, _, _, service = indexed
    obj, item = source(tmp_path, encrypted=True)
    r.registra_inventario(TENANT, CASE, [obj])
    assert run(service, [item]).summary.ready == 1
    current = r.oggetto(TENANT, CASE, "documento", obj.oggetto_id)
    assert current.sha256 == hashlib.sha256(b"Contenuto sintetico del documento.").hexdigest()
    assert r.letture(TENANT, CASE)[0].sha256 == current.sha256


def test_token_perso_durante_parser_non_scrive_indice_cache_o_negativo(indexed, tmp_path, monkeypatch):
    import pct.document_intelligence.service as native
    r, reopen, repo, service = indexed
    obj, item = source(tmp_path)
    r.registra_inventario(TENANT, CASE, [obj])
    original, other = native.extract_text_from_document, reopen()
    def lost(*args, **kwargs):
        with other.connection() as conn:
            conn.execute("UPDATE letture_lavori SET token='nuovo-worker' WHERE stato='running'")
        return original(*args, **kwargs)
    monkeypatch.setattr(native, "extract_text_from_document", lost)
    with pytest.raises(PrenotazionePersa):
        run(service, [item])
    assert repo.list_documents(TENANT, CASE) == [] and r.letture(TENANT, CASE) == []
    assert not list(repo.storage_root.glob("**/*.json"))
    assert not list(repo.storage_root.glob("**/*.txt"))


def test_errore_parziale_riprende_solo_bersaglio_esplicito(indexed, tmp_path, monkeypatch):
    import pct.document_intelligence.service as native
    from pct.registro_letture.recuperi import prepara_conn
    r, _, _, service = indexed
    obj, item = source(tmp_path)
    r.registra_inventario(TENANT, CASE, [obj])
    actual = native.extract_text_from_document
    monkeypatch.setattr(native, "extract_text_from_document", lambda *a, **k:
                        ExtractionResult(True, "Solo inizio", [], "sintetico", ["text_truncated"]))
    assert run(service, [item]).summary.errors == 1
    assert r.letture(TENANT, CASE)[0].stato == "errore"
    calls = trace_reads(monkeypatch, [tmp_path / "d1.txt"])
    monkeypatch.setattr(native, "extract_text_from_document", actual)
    obj, item = source(tmp_path)
    assert run(service, [item], retry_errors=True).summary.errors == 1 and calls == []
    with r.transazione_pubblicazione() as conn:
        prepara_conn(r, conn, TENANT, CASE, 1)
    assert run(service, [item]).summary.ready == 1 and calls == ["d1.txt"]
    assert r.letture(TENANT, CASE)[0].stato == "letto"


def test_altro_tenant_o_fonte_sostituita_non_legge(indexed, tmp_path, monkeypatch):
    r, _, _, service = indexed
    obj, item = source(tmp_path)
    r.registra_inventario(TENANT, CASE, [replace(obj, sha256="f" * 64, sha256_archivio="e" * 64)])
    calls = trace_reads(monkeypatch, [item.content_path])
    # La fonte non corrente si salta lei sola (pct/document_intelligence/guasti.py): nessuna lettura
    # dell'originale, nessuna ricevuta sulla revisione sbagliata, il giro degli altri documenti prosegue.
    result = run(service, [item])
    assert calls == [] and r.letture(TENANT, CASE) == []
    assert item.metadata.get("_controller_superata") is True and result.summary.ready == 0


def test_recupero_supera_dodici_file_guasti_senza_affamare_il_tredicesimo(indexed, tmp_path):
    from pct.registro_letture.recuperi import prepara_conn
    r, _, _, service = indexed
    pairs = [source(tmp_path, "d" + str(i), ("Documento " + str(i)).encode()) for i in range(13)]
    r.registra_inventario(TENANT, CASE, [obj for obj, _ in pairs])
    for obj, item in pairs:
        r.segna_letto(TENANT, CASE, obj, "indice_documentale", stato="errore")
    for _, item in pairs[:-1]:
        item.content_path.unlink()
    with r.transazione_pubblicazione() as conn:
        prepara_conn(r, conn, TENANT, CASE, 1)
    result = run(service, [item for _, item in pairs])
    assert result.summary.ready == 1 and result.summary.errors == 12
    readings = {item.oggetto_id: item.stato for item in r.letture(TENANT, CASE)}
    assert readings["d12"] == "letto"
    assert sum(value == "errore" for value in readings.values()) == 12
