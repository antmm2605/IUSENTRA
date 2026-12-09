"""Connessioni reali del lettore: contesto app singolo e proprietario SQL nativo."""
from dataclasses import asdict
import json
import sqlite3

from flask import Flask, g
import pytest

from pct.document_intelligence.repository import DocumentAIRepository
from pct.storage import StudioDB
from pct.storage_postgres import PostgresStudioDB
from pct.tenant import StudioLegale
from tests.test_registro_letture_controller41 import registry
from tests.test_registro_letture_context41 import config_for
from web.services import studio_readonly as runtime


def prepare_document_schema(backend, anchor):
    # Preparazione della sola fixture; la consultazione non crea lo schema.
    backend.conn.execute("CREATE TABLE IF NOT EXISTS _meta (chiave TEXT PRIMARY KEY, valore TEXT)")
    DocumentAIRepository.from_fascicoli_db(str(anchor), structured_db=backend, initialize_schema=True)


@pytest.fixture
def native_context(registry, tmp_path, monkeypatch):
    saved, _ = registry
    config = config_for(saved, monkeypatch)
    config.connessione_ok = True
    config.core_runtime_enabled = True
    owner = StudioLegale(slug="studio-a", db_config=asdict(config))
    root = tmp_path / "tenants" / owner.slug
    root.mkdir(parents=True)
    anchor = root / "fascicoli" / "fascicoli.json"
    registry_path = tmp_path / "tenants.json"
    registry_path.write_text(json.dumps({owner.slug: owner.to_dict()}), encoding="utf-8")
    if saved.backend_kind == "sqlite":
        sqlite3.connect(root / "studio.db").close()
    backend = (PostgresStudioDB(saved.postgres_dsn, initialize_schema=False)
               if saved.backend_kind == "postgres"
               else StudioDB(str(root / "studio.db"), initialize_schema=False))
    backend.conn.execute("CREATE TABLE reading_context_probe (id TEXT PRIMARY KEY, value TEXT)")
    backend.conn.execute("INSERT INTO reading_context_probe VALUES ('saved','testo salvato')")
    (backend.raw_conn if saved.backend_kind == "postgres" else backend.conn).commit()
    prepare_document_schema(backend, anchor)
    app = Flask(__name__)
    app.config.update(MULTI_TENANT=True, TENANTS_REGISTRY=str(registry_path))
    try:
        yield app, owner, anchor, backend, saved.backend_kind
    finally:
        backend.chiudi()


@pytest.mark.parametrize("alias", [False, True])
def test_native_request_reader_enforces_readonly_and_closes(native_context, monkeypatch, alias):
    app, owner, anchor, backend, kind = native_context
    if alias:
        owner.db_config["mode"] = "POSTGRES" if kind == "postgres" else "SQLITE3"
    opened = []
    factory = runtime.build_core_storage_backend

    def checked(config, **kwargs):
        assert kwargs["readonly"] is True and kwargs["initialize_schema"] is False
        result = factory(config, **kwargs)
        opened.append(result)
        return result

    monkeypatch.setattr(runtime, "build_core_storage_backend", checked)
    with app.test_request_context("/internal/reading"):
        g.tenant = owner
        g.tenant_context_slug = owner.slug
        with runtime.request_studio_reader(str(anchor)) as reader:
            assert reader is not backend
            assert reader.fetchall_readonly("SELECT value FROM reading_context_probe")[0][0] == "testo salvato"
            connection = reader.raw_conn if kind == "postgres" else reader.conn
            error = sqlite3.OperationalError
            if kind == "postgres":
                import psycopg2
                error = psycopg2.Error
            with pytest.raises(error):
                reader.conn.execute("DELETE FROM reading_context_probe")
        assert len(opened) == 1
        if kind == "postgres":
            assert connection.closed
        else:
            with pytest.raises(sqlite3.ProgrammingError):
                connection.execute("SELECT 1")
    assert backend.fetchall_readonly("SELECT COUNT(*) FROM reading_context_probe")[0][0] == 1



def test_explicit_single_app_config_selects_native_sql(native_context):
    app, owner, anchor, _, kind = native_context
    app.config.update(MULTI_TENANT=False, STORAGE_MODE_DEFAULT="SQLITE",
                      TENANT_DATABASE_CONFIG=owner.database, FASCICOLI_DB=str(anchor))
    from web.services.document_intelligence_runtime import build_document_ai_service
    with app.app_context():
        with runtime.request_studio_reader(str(anchor)) as reader:
            assert reader.fetchall_readonly("SELECT value FROM reading_context_probe")[0][0] == "testo salvato"
            if kind == "postgres":
                assert reader.backend_kind == "postgresql"
                assert not (anchor.parent.parent / "studio.db").exists()
        expected = "postgresql" if kind == "postgres" else "sqlite"
        assert build_document_ai_service(read_only=True).repository.backend_kind == expected
        with pytest.raises(RuntimeError):
            with runtime.worker_studio_writer(str(anchor)):
                pytest.fail("La configurazione app non autorizza uno scrittore")

def test_single_app_reader_uses_saved_sql_without_request_or_writer(tmp_path, monkeypatch):
    root = tmp_path / "single"
    root.mkdir()
    path = root / "studio.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE saved_text (value TEXT)")
        db.execute("INSERT INTO saved_text VALUES ('letto una volta')")
    prepared = StudioDB(str(path), initialize_schema=False)
    try:
        prepare_document_schema(prepared, root / "fascicoli" / "fascicoli.json")
    finally:
        prepared.chiudi()
    before = path.read_bytes()
    app = Flask(__name__)
    app.config.update(MULTI_TENANT=False, STORAGE_MODE_DEFAULT="SQLITE",
                      FASCICOLI_DB=str(root / "fascicoli" / "fascicoli.json"))

    def forbidden(*args, **kwargs):
        raise AssertionError("Singleton scrivibile o apertura originale non richiesta")

    monkeypatch.setattr(StudioDB, "get", forbidden)
    monkeypatch.setattr(DocumentAIRepository, "_ensure_sql_schema", forbidden)
    from web.services import document_intelligence_runtime as document_ai
    monkeypatch.setattr(document_ai, "get_request_studio_db", forbidden)
    with app.app_context():
        with runtime.request_studio_reader(app.config["FASCICOLI_DB"]) as reader:
            assert reader.fetchall_readonly("SELECT value FROM saved_text")[0][0] == "letto una volta"
            with pytest.raises(sqlite3.OperationalError):
                reader.conn.execute("CREATE TABLE forbidden(value TEXT)")
        assert document_ai.build_document_ai_service(read_only=True).repository.backend_kind == "sqlite"
        with pytest.raises(RuntimeError):
            with runtime.worker_studio_writer(app.config["FASCICOLI_DB"]):
                pytest.fail("Un contesto app non autorizza uno scrittore")
    assert path.read_bytes() == before


@pytest.mark.parametrize("context", ["missing", "app", "wrong-slug"])
def test_multistudio_context_denied_before_backend(native_context, monkeypatch, context):
    app, owner, anchor, _, _ = native_context
    monkeypatch.setattr(runtime, "build_core_storage_backend",
                        lambda *a, **kw: pytest.fail("Backend aperto senza proprietario"))
    scope = app.app_context() if context == "app" else app.test_request_context("/internal/reading")
    with scope:
        if context != "missing":
            g.tenant = owner
        if context == "wrong-slug":
            g.tenant_context_slug = "altro-studio"
        with pytest.raises((RuntimeError, PermissionError)):
            with runtime.request_studio_reader(str(anchor)):
                pytest.fail("Contesto non autorizzato")


@pytest.mark.parametrize("raw", [
    {"mode": "backend-inesistente"},
    {"mode": "POSTGRESQL", "host": "127.0.0.1", "db_name": "", "utente": "synthetic"},
    ["SQLITE"],
])
def test_invalid_raw_config_precedes_profile_and_backend(native_context, monkeypatch, raw):
    app, owner, anchor, _, _ = native_context
    owner.db_config = raw
    monkeypatch.setattr(runtime, "get_request_storage_runtime",
                        lambda *a: pytest.fail("Profilo storico consultato prima della validazione"))
    monkeypatch.setattr(runtime, "build_core_storage_backend",
                        lambda *a, **kw: pytest.fail("Ripiego su un archivio alternativo"))
    with app.test_request_context("/internal/reading"):
        g.tenant = owner
        with pytest.raises((ValueError, TypeError, RuntimeError)):
            with runtime.request_studio_reader(str(anchor)):
                pytest.fail("Configurazione non valida")


def test_connection_closes_after_native_query_failure(native_context):
    app, owner, anchor, _, kind = native_context
    with app.test_request_context("/internal/reading"):
        g.tenant = owner
        error = sqlite3.OperationalError
        if kind == "postgres":
            import psycopg2
            error = psycopg2.Error
        with pytest.raises(error):
            with runtime.request_studio_reader(str(anchor)) as reader:
                connection = reader.raw_conn if kind == "postgres" else reader.conn
                reader.fetchall_readonly("SELECT * FROM table_not_present")
        if kind == "postgres":
            assert connection.closed
        else:
            with pytest.raises(sqlite3.ProgrammingError):
                connection.execute("SELECT 1")


def test_missing_single_database_is_not_created(tmp_path):
    app = Flask(__name__)
    app.config.update(MULTI_TENANT=False, STORAGE_MODE_DEFAULT="SQLITE")
    anchor = tmp_path / "absent" / "fascicoli" / "fascicoli.json"
    with app.app_context(), pytest.raises(RuntimeError, match="non inizializzato"):
        with runtime.request_studio_reader(str(anchor)):
            pytest.fail("Archivio assente")
    assert not anchor.parent.parent.exists()


def test_no_application_context_does_not_open_backend(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, "build_core_storage_backend",
                        lambda *a, **kw: pytest.fail("Backend aperto senza applicazione"))
    with pytest.raises(RuntimeError, match="Contesto"):
        with runtime.request_studio_reader(str(tmp_path / "fascicoli.json")):
            pytest.fail("Contesto assente")
