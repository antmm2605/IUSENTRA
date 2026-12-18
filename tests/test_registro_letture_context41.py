"""Factory del registro reali, backend nativi e nessuna apertura dopo un errore."""
from pathlib import Path
from types import SimpleNamespace
import sqlite3

from flask import Flask, g, session
import pytest

from pct.registro_letture import Oggetto, RegistroLetture
from pct.registro_letture.controller_modello import PrenotazionePersa
from pct.tenant import DatabaseConfig
from tests.test_registro_letture_controller41 import registry
from web.services import registro_letture_runtime as runtime


def config_for(registry, monkeypatch):
    if registry.backend_kind == "sqlite":
        return DatabaseConfig(mode="SQLITE")
    from psycopg2.extensions import parse_dsn
    values = parse_dsn(registry.postgres_dsn)
    monkeypatch.setenv("PGOPTIONS", values["options"])
    return DatabaseConfig(mode="POSTGRESQL", host=values.get("host", "localhost"),
                          porta=int(values.get("port", 5432)), db_name=values["dbname"],
                          utente=values["user"], password=values.get("password", ""), ssl=False)


def paths_for(registry, tmp_path, monkeypatch):
    return {"REGISTRO_LETTURE_DB": str(registry.db_path if registry.backend_kind == "sqlite"
                                      else tmp_path / "vietato-sqlite.db"),
            "_TENANT_DATABASE_CONFIG": config_for(registry, monkeypatch)}


def test_server_paths_choose_native_backend_and_enforce_readonly(registry, tmp_path, monkeypatch):
    saved, _ = registry
    item = Oggetto("documento", "doc", sha256="a" * 64)
    saved.registra_inventario("studio-a", "F", [item])
    paths = paths_for(saved, tmp_path, monkeypatch)
    monkeypatch.setenv("IUSENTRA_REGISTRO_LETTURE_DSN", "postgresql://foreign.invalid/foreign")
    reader = runtime.registro_per_percorsi(paths, sola_lettura=True)
    try:
        assert reader.backend_kind == saved.backend_kind
        assert reader.read_only and reader.oggetti("studio-a", "F") == [item]
        assert reader.oggetti("studio-b", "F") == []
        error = sqlite3.OperationalError
        if saved.backend_kind == "postgres":
            import psycopg2
            error = psycopg2.Error
        with pytest.raises(error):
            with runtime.connessione_registro(reader) as conn:
                conn.execute("CREATE TABLE lettura_vietata(id INTEGER)")
        assert saved.oggetti("studio-a", "F") == [item]
        if saved.backend_kind == "postgres":
            assert not Path(paths["REGISTRO_LETTURE_DB"]).exists()
    finally:
        reader.close()


def test_server_recovery_queue_uses_native_backend_and_owner(registry, tmp_path, monkeypatch):
    saved, _ = registry
    paths = paths_for(saved, tmp_path, monkeypatch)
    writer = runtime.registro_per_percorsi(paths)
    try:
        writer.accoda_evento("studio-a", "F", presidi=True)
        assert len(saved.eventi_da_riprendere("studio-a", limite=10)) == 1
        assert saved.eventi_da_riprendere("studio-b", limite=10) == []
        assert writer.backend_kind == saved.backend_kind
    finally:
        writer.close()


@pytest.mark.parametrize("field", ["host", "db_name", "utente", "mode"])
def test_invalid_postgres_config_never_opens_sqlite(tmp_path, monkeypatch, field):
    database = DatabaseConfig(mode="POSTGRESQL", host="127.0.0.1", db_name="synthetic", utente="synthetic")
    setattr(database, field, "unknown" if field == "mode" else "")
    monkeypatch.setattr(runtime, "RegistroLetture", lambda *a, **k: pytest.fail("Repository aperto senza proprietario valido"))
    with pytest.raises(RuntimeError):
        runtime.registro_per_percorsi({"REGISTRO_LETTURE_DB": str(tmp_path / "vietato.db"),
                                      "_TENANT_DATABASE_CONFIG": database})
    assert not (tmp_path / "vietato.db").exists()


def test_backend_failure_is_not_a_sqlite_fallback(tmp_path, monkeypatch):
    import psycopg2
    monkeypatch.delenv("IUSENTRA_REGISTRO_LETTURE_DSN", raising=False)
    path = tmp_path / "vietato.db"
    # Loopback/porta chiusa: nessuna rete o archivio reale.
    database = DatabaseConfig(mode="POSTGRESQL", host="127.0.0.1", porta=1,
                              db_name="inesistente", utente="synthetic")
    with pytest.raises(psycopg2.Error):
        runtime.registro_per_percorsi({"REGISTRO_LETTURE_DB": str(path),
                                      "_TENANT_DATABASE_CONFIG": database})
    assert not path.exists()


def test_driver_failure_is_not_a_sqlite_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr("pct.postgres_runtime_support._HAS_PSYCOPG2", False)
    path = tmp_path / "vietato.db"
    database = DatabaseConfig(mode="POSTGRESQL", host="127.0.0.1", db_name="synthetic", utente="synthetic")
    with pytest.raises(RuntimeError, match="psycopg2"):
        runtime.registro_per_percorsi({"REGISTRO_LETTURE_DB": str(path),
                                      "_TENANT_DATABASE_CONFIG": database})
    assert not path.exists()


@pytest.mark.parametrize("missing", [False, True])
def test_missing_multistudio_context_cannot_use_user_or_session(tmp_path, missing):
    app = Flask(__name__)
    app.secret_key = "synthetic"
    app.config.update(MULTI_TENANT=True, REGISTRO_LETTURE_DB=str(tmp_path / "globale.db"))
    with app.test_request_context("/api/letture"):
        g.tenant = None
        g.tenant_context_missing = missing
        g.utente_corrente = SimpleNamespace(tenant_slug="studio-altrui")
        session["tenant_slug"] = "studio-altrui"
        with pytest.raises(RuntimeError):
            runtime.tenant_corrente()
        with pytest.raises(RuntimeError):
            runtime.registro_corrente()
    assert not (tmp_path / "globale.db").exists()


def test_single_studio_configuration_and_consultive_scope_remain_valid(tmp_path, monkeypatch):
    monkeypatch.delenv("IUSENTRA_REGISTRO_LETTURE_DSN", raising=False)
    app = Flask(__name__)
    app.secret_key = "synthetic"
    app.config.update(MULTI_TENANT=False, REGISTRO_LETTURE_DB=str(tmp_path / "registro.db"))
    with app.test_request_context("/api/letture", method="POST"):
        g.utente_corrente = SimpleNamespace(tenant_slug="sessione-vecchia")
        session["tenant_slug"] = "sessione-vecchia"
        assert runtime.tenant_corrente() == "single-studio"
        writable = runtime.registro_corrente()
        writable.accoda_evento("single-studio", "F")
        with runtime.registro_consultivo():
            a = runtime.registro_corrente()
            b = runtime.registro_per_percorsi({"REGISTRO_LETTURE_DB": str(tmp_path / "registro.db")})
            try:
                assert a.read_only and b.read_only and a is not writable
                assert len(b.eventi_da_riprendere("single-studio", limite=10)) == 1
                with pytest.raises(sqlite3.OperationalError):
                    with runtime.connessione_registro(b) as conn:
                        conn.execute("DELETE FROM letture_eventi")
            finally:
                a.close()
                b.close()
        assert not runtime.registro_corrente().read_only
        writable.close()


@pytest.mark.parametrize("core_mode", [None, "SQLITE"])
def test_documented_single_studio_dsn_is_consistent_in_request_and_recovery(tmp_path, monkeypatch, core_mode):
    from web.services.archivio_letture_runtime import _studi_della_coda
    dsn = "postgresql://synthetic@127.0.0.1/synthetic"
    monkeypatch.setenv("IUSENTRA_REGISTRO_LETTURE_DSN", dsn)
    app = Flask(__name__)
    app.config.update(MULTI_TENANT=False, REGISTRO_LETTURE_DB=str(tmp_path / "registro.db"),
                      TENANT_DATABASE_CONFIG=DatabaseConfig(mode=core_mode) if core_mode else None)
    with app.test_request_context("/api/letture"):
        assert runtime._dsn_postgres() == dsn
    owner, paths = _studi_della_coda(app)[0]
    assert owner == "single-studio" and runtime._dsn_postgres(paths) == dsn


def test_single_studio_pg_mode_without_config_is_not_sqlite(tmp_path, monkeypatch):
    monkeypatch.delenv("IUSENTRA_REGISTRO_LETTURE_DSN", raising=False)
    app = Flask(__name__)
    app.config.update(MULTI_TENANT=False, STORAGE_MODE_DEFAULT="POSTGRESQL",
                      REGISTRO_LETTURE_DB=str(tmp_path / "vietato.db"))
    with app.app_context(), pytest.raises(RuntimeError):
        runtime.registro_corrente()
    assert not (tmp_path / "vietato.db").exists()


def test_real_tenant_paths_cache_and_cross_studio_path_guard(tmp_path):
    from tests.test_tenant_isolation_runtime import _app, _tenant
    from web.services.tenant_isolation_runtime import TenantIsolationError
    app = _app(tmp_path, multi_tenant=True)
    one, paths_one = _tenant(app, "Studio uno", "studio-uno", "synthetic-one")
    two, paths_two = _tenant(app, "Studio due", "studio-due", "synthetic-two")
    with app.test_request_context("/__fixture", method="POST"):
        for owner, paths in [(one, paths_one), (two, paths_two)]:
            g.tenant, g.tenant_context_slug, g.data_paths = owner, owner.slug, paths
            registry = runtime.registro_corrente()
            registry.registra_inventario(owner.slug, "F", [Oggetto("documento", owner.slug, sha256="b" * 64)])
            registry.close()
    with app.test_request_context("/api/letture"):
        g.tenant, g.tenant_context_slug, g.data_paths = one, one.slug, paths_one
        first = runtime.registro_corrente(sola_lettura=True)
        g.tenant, g.tenant_context_slug, g.data_paths = two, two.slug, paths_two
        second = runtime.registro_corrente(sola_lettura=True)
        try:
            assert first is not second
            assert [o.oggetto_id for o in first.oggetti(one.slug, "F")] == [one.slug]
            assert [o.oggetto_id for o in second.oggetti(two.slug, "F")] == [two.slug]
            assert runtime.tenant_corrente() == two.slug
            g.data_paths = {**paths_two, "REGISTRO_LETTURE_DB": str(first.db_path)}
            with pytest.raises(TenantIsolationError):
                runtime.registro_corrente(sola_lettura=True)
        finally:
            first.close()
            second.close()


def test_source_collection_backend_failure_does_not_open_original(tmp_path, monkeypatch):
    from pct.document_intelligence.sources import source_from_fascicolo_document
    document = SimpleNamespace(id="D", nome="atto.pdf", percorso="atto.pdf", hash_sha256="a" * 64,
                               hash_contenuto_sha256="", dimensione_bytes=20)
    (tmp_path / document.percorso).write_bytes(b"originale sintetico")
    class Broken:
        def impronta_contenuto(self, *a):
            raise sqlite3.OperationalError("backend sintetico indisponibile")
    hashes = runtime.ImpronteContenuto(Broken(), "studio", "F")
    monkeypatch.setattr(Path, "read_bytes", lambda *a: pytest.fail("Fallback SQL verso originale"))
    with pytest.raises(sqlite3.OperationalError):
        source_from_fascicolo_document(tenant_id="studio", fascicolo_id="F", document=document,
                                      documents_root=tmp_path, decrypt=lambda b: b, impronte=hashes)
    assert hashes._cache == {}


def test_hash_learning_lost_claim_does_not_cache_unconfirmed_sha(tmp_path):
    from pct.document_intelligence.sources import source_from_fascicolo_document
    document = SimpleNamespace(id="D", nome="atto.pdf", percorso="atto.pdf", hash_sha256="a" * 64,
                               hash_contenuto_sha256="", dimensione_bytes=20)
    (tmp_path / document.percorso).write_bytes(b"originale sintetico")
    class Lost:
        def impronta_contenuto(self, *a):
            return ""
        def registra_impronta_contenuto(self, *a, **k):
            raise PrenotazionePersa("claim sintetico perso")
    hashes = runtime.ImpronteContenuto(Lost(), "studio", "F")
    with pytest.raises(PrenotazionePersa):
        source_from_fascicolo_document(tenant_id="studio", fascicolo_id="F", document=document,
                                      documents_root=tmp_path, decrypt=lambda b: b, impronte=hashes)
    assert hashes._cache.get("a" * 64, "") == ""


def test_explicit_upload_source_without_registry_still_works(tmp_path):
    from pct.document_intelligence.sources import source_from_fascicolo_document
    from hashlib import sha256
    data = b"contenuto sintetico esplicito"
    (tmp_path / "atto.pdf").write_bytes(data)
    document = SimpleNamespace(id="D", nome="atto.pdf", percorso="atto.pdf", hash_sha256="",
                               hash_contenuto_sha256="", dimensione_bytes=len(data))
    source = source_from_fascicolo_document(tenant_id="studio", fascicolo_id="F", document=document,
                                           documents_root=tmp_path, decrypt=lambda b: b, impronte=None)
    assert source.content_bytes == data and source.sha256 == sha256(data).hexdigest()


def test_worker_unresolved_owner_retries_without_accessing_case(registry, tmp_path, monkeypatch):
    from pct.tenant import GestioneTenant
    from web.services import archivio_letture_runtime as worker
    saved, _ = registry
    saved.registra_inventario("studio-a", "F", [Oggetto("documento", "D", sha256="a" * 64)])
    saved.accoda_evento("studio-a", "F")
    app = Flask(__name__)
    app.config.update(MULTI_TENANT=True, TENANTS_REGISTRY=str(tmp_path / "studi.json"))
    GestioneTenant(registry_path=app.config["TENANTS_REGISTRY"])
    paths = paths_for(saved, tmp_path, monkeypatch)
    class Inline:
        def __init__(self, *, target, **kwargs):
            self.target = target
        def start(self):
            self.target()
    monkeypatch.setattr(worker.threading, "Thread", Inline)
    monkeypatch.setattr("pct.semaforo_motori.in_turno", lambda name, fn, **kw: fn)
    monkeypatch.setattr(worker, "_ATTIVE", set())
    monkeypatch.setattr(worker, "_IN_CORSO", set())
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: pytest.fail("Accesso al fascicolo senza studio"))
    with app.app_context():
        assert worker.avvia_lettura_in_background(app, "F", paths=paths,
                                                 tenant_slug="studio-a", _accoda_evento=False)
    event = saved.esito_evento("studio-a", "F")
    assert event["stato"] == "pending" and event["attempts"] == 1
    assert event["last_error_code"] == "RuntimeError" and event["available_at"]
    assert saved.oggetto("studio-a", "F", "documento", "D").presente


def test_single_studio_recovery_enumerates_only_canonical_owner(tmp_path):
    from web.services.archivio_letture_runtime import _studi_della_coda
    path = str(tmp_path / "registro.db")
    app = SimpleNamespace(config={"MULTI_TENANT": False, "REGISTRO_LETTURE_DB": path})
    owners = _studi_della_coda(app)
    assert owners == [("single-studio", {"REGISTRO_LETTURE_DB": path})]


def test_request_native_backend_cannot_be_overridden_by_other_paths(tmp_path):
    app = Flask(__name__)
    app.config["MULTI_TENANT"] = True
    with app.test_request_context("/api/letture"):
        g.tenant = SimpleNamespace(slug="studio-a", database=DatabaseConfig(mode="SQLITE"))
        paths = {"REGISTRO_LETTURE_DB": str(tmp_path / "registro.db"),
                 "_TENANT_DATABASE_CONFIG": DatabaseConfig(mode="POSTGRESQL", host="127.0.0.1",
                                                           db_name="other", utente="synthetic")}
        with pytest.raises(RuntimeError, match="discordante"):
            runtime._dsn_postgres(paths)


def test_tenant_resolution_failure_is_not_single_studio():
    class Broken:
        @property
        def slug(self):
            raise RuntimeError("Configurazione non leggibile")
    app = Flask(__name__)
    with app.test_request_context("/api/letture"):
        g.tenant = Broken()
        with pytest.raises(RuntimeError, match="Configurazione non leggibile"):
            runtime.tenant_corrente()
