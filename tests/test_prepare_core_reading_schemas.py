"""Una copia core attestata protegge entrambe le migrazioni, senza rilettura di fonti."""
from __future__ import annotations

import os
from pathlib import Path
import uuid

import pytest

from pct.storage import StudioDB
from tools import prepare_core_reading_schemas as preparation
from tools.prepare_historic_notification_schema import schema_prepared


@pytest.fixture(params=["sqlite", "postgresql"] if os.getenv("IUSENTRA_TEST_PG_DSN") else ["sqlite"])
def core(tmp_path, request):
    admin = None
    schema = ""
    if request.param == "postgresql":
        import psycopg2
        from psycopg2.extensions import make_dsn
        from pct.storage_postgres import PostgresStudioDB
        schema = "core_prepare_" + uuid.uuid4().hex
        admin = psycopg2.connect(os.environ["IUSENTRA_TEST_PG_DSN"])
        admin.autocommit = True
        with admin.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{schema}"')
        backend = PostgresStudioDB(make_dsn(os.environ["IUSENTRA_TEST_PG_DSN"],
                                           options=f"-c search_path={schema}"))
    else:
        backend = StudioDB(str(tmp_path / "studio.db"))
    backend.conn.execute("CREATE TABLE prova_originale (id TEXT PRIMARY KEY, contenuto TEXT)")
    backend.conn.execute("INSERT INTO prova_originale VALUES (?, ?)", ("1", "preservato"))
    backend.conn.execute("COMMIT")
    try:
        yield backend
    finally:
        backend.chiudi()
        if admin is not None:
            with admin.cursor() as cursor:
                cursor.execute(f'DROP SCHEMA "{schema}" CASCADE')
            admin.close()


def test_one_native_backup_precedes_both_schemas_and_ready_retry_is_readonly(core, tmp_path, monkeypatch):
    from scripts.query_index_backup import verified_backup as native_backup
    anchor = tmp_path / "fascicoli.json"
    mirror = tmp_path / "documenti_ai" / "documenti_ai.json"
    mirror.parent.mkdir()
    mirror.write_text("NON_JSON_ORIGINALE_DA_NON_APRIRE")
    calls = []
    def backup(database, destination):
        calls.append(Path(destination))
        assert not preparation.document_ai_prepared(database, anchor)
        assert not schema_prepared(database)
        return native_backup(database, destination)
    monkeypatch.setattr("scripts.query_index_backup.verified_backup", backup)
    outcome = preparation.prepare_core_reading_schemas(core, anchor, tmp_path / "backups")
    assert outcome["prepared"] and outcome["backup_verified"]
    assert outcome["document_ai_changed"] and outcome["historic_changed"]
    assert len(calls) == 1
    assert core.conn.execute("SELECT contenuto FROM prova_originale").fetchone()[0] == "preservato"
    monkeypatch.setattr("scripts.query_index_backup.verified_backup",
                        lambda *a, **kw: pytest.fail("seconda copia per schemi già preparati"))
    assert preparation.prepare_core_reading_schemas(core, anchor, tmp_path / "backups") == {
        "prepared": True, "migrated": False, "backup_required": False,
        "document_ai_changed": False, "historic_changed": False,
    }
    assert mirror.read_text() == "NON_JSON_ORIGINALE_DA_NON_APRIRE"


def test_backup_failure_blocks_both_schema_writers(core, tmp_path, monkeypatch):
    anchor = tmp_path / "fascicoli.json"
    def failed(*args, **kwargs):
        raise RuntimeError("copia sintetica non attestata")
    monkeypatch.setattr("scripts.query_index_backup.verified_backup", failed)
    with pytest.raises(RuntimeError, match="copia sintetica non attestata"):
        preparation.prepare_core_reading_schemas(core, anchor, tmp_path / "backups")
    assert not preparation.document_ai_prepared(core, anchor)
    assert not schema_prepared(core)


def test_retry_after_partial_preparation_has_a_new_backup_and_does_not_replay_ready_schema(core, tmp_path, monkeypatch):
    from scripts.query_index_backup import verified_backup as native_backup
    from pct.registro_notifiche_storiche import assicura_schema as native_schema
    anchor = tmp_path / "fascicoli.json"
    backups = []
    def backup(database, destination):
        backups.append(Path(destination))
        return native_backup(database, destination)
    monkeypatch.setattr("scripts.query_index_backup.verified_backup", backup)
    def interrupted(conn):
        raise RuntimeError("interruzione dopo DocumentAI")
    monkeypatch.setattr("pct.registro_notifiche_storiche.assicura_schema", interrupted)
    with pytest.raises(RuntimeError, match="interruzione dopo DocumentAI"):
        preparation.prepare_core_reading_schemas(core, anchor, tmp_path / "backups")
    assert preparation.document_ai_prepared(core, anchor)
    assert not schema_prepared(core)
    monkeypatch.setattr("pct.registro_notifiche_storiche.assicura_schema", native_schema)
    outcome = preparation.prepare_core_reading_schemas(core, anchor, tmp_path / "backups")
    assert outcome["historic_changed"] and not outcome["document_ai_changed"]
    assert len(backups) == 2 and backups[0] != backups[1]
    assert all((path / "manifest.json").is_file() for path in backups)


def test_sqlite_integrity_failure_prevents_all_schema_changes(tmp_path, monkeypatch):
    core = StudioDB(str(tmp_path / "studio.db"))
    anchor = tmp_path / "fascicoli.json"
    def failed(snapshot):
        raise RuntimeError("integrity_check sintetico fallito")
    monkeypatch.setattr(preparation, "_verify_sqlite_backup", failed)
    try:
        with pytest.raises(RuntimeError, match="integrity_check sintetico fallito"):
            preparation.prepare_core_reading_schemas(core, anchor, tmp_path / "backups")
        assert not preparation.document_ai_prepared(core, anchor) and not schema_prepared(core)
    finally:
        core.chiudi()
