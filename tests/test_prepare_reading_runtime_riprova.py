"""Il deploy ritenta la preparazione del registro se è occupato dalla versione in servizio (01/11/2026)."""

import hashlib
import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest

from tools import prepare_reading_runtime as strumento


def test_blocco_temporaneo_si_ritenta(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _s: None)
    tentativi = []

    def operazione():
        tentativi.append(1)
        if len(tentativi) < 3:
            raise sqlite3.OperationalError("database is locked")
        return ["ok"]

    assert strumento._con_riprova(operazione) == ["ok"]
    assert len(tentativi) == 3


def test_blocco_persistente_ferma_il_deploy(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _s: None)

    def operazione():
        raise sqlite3.OperationalError("database is locked")

    with pytest.raises(sqlite3.OperationalError):
        strumento._con_riprova(operazione, tentativi=2)


def test_altri_errori_non_si_ritentano():
    tentativi = []

    def operazione():
        tentativi.append(1)
        raise sqlite3.OperationalError("no such table: letture_eventi")

    with pytest.raises(sqlite3.OperationalError):
        strumento._con_riprova(operazione)
    assert len(tentativi) == 1


@pytest.fixture
def registro_legacy(tmp_path):
    from tests.test_prepare_reading_controller41 import legacy

    registry = legacy(tmp_path)
    try:
        yield registry
    finally:
        registry.close()


def _dump(path):
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        return list(conn.iterdump())


def test_riprova_dopo_rollback_fotografa_il_live_corrente_e_preserva_la_copia(
    registro_legacy, tmp_path, monkeypatch,
):
    from pct.registro_letture import controller_schema

    registry = registro_legacy
    destination = tmp_path / "backups"
    before = _dump(registry.db_path)
    install = controller_schema.install

    def interrupted(conn, *, postgres=False):
        install(conn, postgres=postgres)
        raise RuntimeError("interruzione sintetica prima del commit")

    monkeypatch.setattr(controller_schema, "install", interrupted)
    with pytest.raises(RuntimeError, match="prima del commit"):
        strumento.prepare_queue(registry, "studio", destination)
    assert _dump(registry.db_path) == before
    first_manifest, = destination.rglob("manifest.json")
    first_snapshot = first_manifest.parent / "studio.db"
    first_bytes = first_snapshot.read_bytes()
    first_manifest_bytes = first_manifest.read_bytes()
    first_proof = json.loads(first_manifest_bytes)["backup"]
    assert first_proof["sha256"] == hashlib.sha256(first_bytes).hexdigest()
    assert _dump(first_snapshot) == before

    with closing(sqlite3.connect(registry.db_path)) as conn:
        conn.execute("UPDATE letture_fatti SET valore='2027-02-15'")
        conn.commit()
    current = _dump(registry.db_path)
    assert current != before
    monkeypatch.setattr(controller_schema, "install", install)
    assert strumento.prepare_queue(registry, "studio", destination)
    manifests = set(destination.rglob("manifest.json"))
    assert len(manifests) == 2, "Ogni tentativo non pronto richiede una fotografia corrente distinta"
    second_manifest, = manifests - {first_manifest}
    second_snapshot = second_manifest.parent / "studio.db"
    assert _dump(second_snapshot) == current
    second_proof = json.loads(second_manifest.read_text())["backup"]
    assert second_proof["sha256"] == hashlib.sha256(second_snapshot.read_bytes()).hexdigest()
    assert second_proof["sha256"] != first_proof["sha256"]
    assert first_snapshot.read_bytes() == first_bytes
    assert first_manifest.read_bytes() == first_manifest_bytes
    with closing(sqlite3.connect(registry.db_path)) as conn:
        controller_schema.require_prepared(conn)
        assert conn.execute("SELECT valore FROM letture_fatti").fetchone()[0] == "2027-02-15"

    def unexpected_backup(*_args, **_kwargs):
        pytest.fail("Lo schema pronto non deve creare una nuova copia")

    monkeypatch.setattr("scripts.query_index_backup.verified_backup", unexpected_backup)
    snapshots_before = {path: path.read_bytes() for path in destination.rglob("*") if path.is_file()}
    assert strumento.prepare_queue(registry, "studio", destination) is False
    assert {path: path.read_bytes() for path in destination.rglob("*") if path.is_file()} == snapshots_before


def test_backup_nuovo_fallito_blocca_writer_e_preserva_la_copia_precedente(
    registro_legacy, tmp_path, monkeypatch,
):
    from pct.registro_letture import controller_schema
    from scripts.query_index_backup import verified_backup

    registry = registro_legacy
    destination = tmp_path / "backups"
    previous = destination / controller_schema.VERSIONE
    with closing(sqlite3.connect(registry.db_path)) as conn:
        adapter = SimpleNamespace(conn=conn, db_path=registry.db_path, backend_kind="sqlite", dsn="")
        verified_backup(adapter, previous)
    previous_files = {path: path.read_bytes() for path in previous.rglob("*") if path.is_file()}
    before = _dump(registry.db_path)
    calls = []

    def fail_backup(_database, target):
        calls.append(target)
        raise RuntimeError("backup non verificato")

    def forbidden_writer(*_args, **_kwargs):
        pytest.fail("Il writer non deve aprirsi prima del backup verificato")

    monkeypatch.setattr("scripts.query_index_backup.verified_backup", fail_backup)
    monkeypatch.setattr("web.services.fascicoli_list_events_runtime.registry_outbox_writer", forbidden_writer)
    with pytest.raises(RuntimeError, match="backup non verificato"):
        strumento.prepare_queue(registry, "studio", destination)
    assert len(calls) == 1 and calls[0].parent == previous
    assert _dump(registry.db_path) == before
    assert {path: path.read_bytes() for path in previous.rglob("*") if path.is_file()} == previous_files
