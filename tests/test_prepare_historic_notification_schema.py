"""Backup core e DDL storico: database temporanei, nessuna fonte PEC originale."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from types import SimpleNamespace

import pytest

from pct.storage import StudioDB
from tools.prepare_historic_notification_schema import (
    PREPARATION, _open_existing_core, prepare_historic_notification_schema, schema_prepared,
)


@pytest.fixture(params=["sqlite", "postgresql"] if os.getenv("IUSENTRA_TEST_PG_DSN") else ["sqlite"])
def core(tmp_path, request):
    admin = None
    schema = ""
    if request.param == "postgresql":
        import psycopg2
        from psycopg2.extensions import make_dsn
        from pct.storage_postgres import PostgresStudioDB
        schema = "historic_prepare_" + uuid.uuid4().hex
        admin = psycopg2.connect(os.environ["IUSENTRA_TEST_PG_DSN"])
        admin.autocommit = True
        with admin.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{schema}"')
        dsn = make_dsn(os.environ["IUSENTRA_TEST_PG_DSN"], options=f"-c search_path={schema}")
        backend = PostgresStudioDB(dsn, initialize_schema=False)
    else:
        path = tmp_path / "studio.db"
        sqlite3.connect(path).close()
        backend = StudioDB(str(path), initialize_schema=False)
    backend.conn.execute("CREATE TABLE audit_originali_sintetici (id TEXT PRIMARY KEY, valore TEXT)")
    backend.conn.execute("INSERT INTO audit_originali_sintetici VALUES (?, ?)", ("originale", "firma-immutata"))
    backend.conn.execute("COMMIT")
    try:
        yield backend
    finally:
        backend.chiudi()
        if admin is not None:
            with admin.cursor() as cursor:
                cursor.execute(f'DROP SCHEMA "{schema}" CASCADE')
            admin.close()


def test_verified_native_core_backup_precedes_schema_and_is_idempotent(core, tmp_path, monkeypatch):
    from scripts.query_index_backup import verified_backup as native_backup
    observed = []
    def recording_backup(database, destination):
        assert not schema_prepared(database)
        observed.append("backup")
        return native_backup(database, destination)
    monkeypatch.setattr("scripts.query_index_backup.verified_backup", recording_backup)
    outcome = prepare_historic_notification_schema(core, tmp_path / "backups")
    assert outcome["prepared"] and outcome["migrated"] and outcome["backup_verified"]
    assert observed == ["backup"] and schema_prepared(core)
    assert core.conn.execute("SELECT valore FROM audit_originali_sintetici").fetchone()[0] == "firma-immutata"
    directory = tmp_path / "backups" / PREPARATION
    manifest = json.loads((directory / "manifest.json").read_text())
    filename = "studio.dump" if getattr(core, "backend_kind", "") == "postgresql" else "studio.db"
    assert hashlib.sha256((directory / filename).read_bytes()).hexdigest() == manifest["backup"]["sha256"]
    assert outcome["backup_sha256"] == manifest["backup"]["sha256"]
    if filename == "studio.db":
        with sqlite3.connect(f"file:{directory / filename}?mode=ro", uri=True) as backup:
            assert backup.execute("SELECT valore FROM audit_originali_sintetici").fetchone()[0] == "firma-immutata"
            assert not backup.execute("SELECT 1 FROM sqlite_master WHERE name='notification_historic_checks'").fetchone()
    assert prepare_historic_notification_schema(core, tmp_path / "backups") == {
        "prepared": True, "migrated": False, "preparation": PREPARATION,
    }
    assert observed == ["backup"]


def test_failed_backup_prevents_even_calling_historic_schema(core, tmp_path, monkeypatch):
    def failed(*args, **kwargs):
        raise RuntimeError("backup core sintetico fallito")
    monkeypatch.setattr("scripts.query_index_backup.verified_backup", failed)
    monkeypatch.setattr("pct.registro_notifiche_storiche.assicura_schema",
                        lambda conn: pytest.fail("DDL chiamato prima di un backup verificato"))
    with pytest.raises(RuntimeError, match="backup core sintetico fallito"):
        prepare_historic_notification_schema(core, tmp_path / "backups")
    assert not schema_prepared(core)
    assert core.conn.execute("SELECT valore FROM audit_originali_sintetici").fetchone()[0] == "firma-immutata"


def test_native_core_open_never_bootstraps_before_backup(tmp_path, monkeypatch):
    path = tmp_path / "studio.db"
    sqlite3.connect(path).close()
    profile = SimpleNamespace(uses_sqlite=True, studio_db_path=str(path), effective_mode=None)
    monkeypatch.setattr("web.services.storage_runtime.resolve_storage_runtime",
                        lambda **kwargs: profile)
    calls = []
    original = StudioDB
    def opened(db_path, *, initialize_schema):
        calls.append(initialize_schema)
        return original(db_path, initialize_schema=initialize_schema)
    monkeypatch.setattr("pct.storage.StudioDB", opened)
    backend, reason = _open_existing_core(SimpleNamespace(), {"FASCICOLI_DB": str(tmp_path / "fascicoli.json")})
    try:
        assert calls == [False] and reason == ""
        assert backend.conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0] == 0
    finally:
        backend.chiudi()
    path.unlink()
    backend, reason = _open_existing_core(SimpleNamespace(), {"FASCICOLI_DB": str(tmp_path / "fascicoli.json")})
    assert backend is None and reason == "database_non_provisionato" and not path.exists()


def test_backend_error_does_not_become_unprovisioned_schema():
    class Broken:
        def execute(self, *args):
            raise RuntimeError("backend sintetico indisponibile")
    with pytest.raises(RuntimeError, match="backend sintetico indisponibile"):
        schema_prepared(SimpleNamespace(conn=Broken()))
