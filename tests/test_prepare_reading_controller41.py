"""Preparazione dello schema letture: backup prima del DDL, prove su dati temporanei."""
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from pct.registro_letture import RegistroLetture
from pct.registro_letture import controller_schema
from pct.registro_letture.repository import SCHEMA_SQLITE, _SQLITE_PRONTI
from tools.prepare_reading_runtime import prepare_queue


def legacy(tmp_path):
    path = tmp_path / "legacy.db"
    schema = SCHEMA_SQLITE.read_text(encoding="utf-8").replace(
        "UNIQUE (tenant_id, fascicolo_id, tipo, oggetto_id, sha256, motore, chiave)",
        "UNIQUE (tenant_id, tipo, oggetto_id, sha256, motore, chiave)")
    with sqlite3.connect(path) as conn:
        conn.executescript(schema)
        conn.execute(
            "INSERT INTO letture_fatti (id,tenant_id,fascicolo_id,tipo,oggetto_id,sha256,motore,"
            "versione_motore,categoria,campo,valore_letto,valore,etichetta,contesto,posizione,"
            "origine,confidenza,verifica,prove_json,chiave,letto_il,aggiornato_il) "
            "VALUES ('fatto','studio','caso','documento','fonte',?,'documenti','vecchia','data',"
            "'udienza','2027-01-20','2027-01-21','Udienza','',0,'nativo',1,'corretta','[]',"
            "'chiave','2026-01-01','2026-01-01')", ("a" * 64,))
    return RegistroLetture(path, read_only=True)


def test_backup_fallito_blocca_ogni_ddl_e_preserva_i_fatti(tmp_path, monkeypatch):
    registry = legacy(tmp_path)
    before = registry.db_path.read_bytes()
    calls = []

    def fail(database, destination):
        calls.append(Path(destination))
        raise RuntimeError("backup non verificato")

    monkeypatch.setattr("scripts.query_index_backup.verified_backup", fail)
    with pytest.raises(RuntimeError, match="backup non verificato"):
        prepare_queue(registry, "studio", tmp_path / "backups")
    assert calls == [tmp_path / "backups" / controller_schema.VERSIONE]
    assert registry.db_path.read_bytes() == before
    with registry.connection() as conn:
        assert not controller_schema.esiste(conn, "letture_lavori")
        assert conn.execute("SELECT valore,verifica FROM letture_fatti").fetchone()[0] == "2027-01-21"


def test_backup_sqlite_reale_e_migrazione_preservano_identita_e_decisioni(tmp_path):
    registry = legacy(tmp_path)
    assert prepare_queue(registry, "studio", tmp_path / "backups")
    snapshot = tmp_path / "backups" / controller_schema.VERSIONE / "studio.db"
    assert snapshot.is_file()
    with sqlite3.connect(snapshot) as backup:
        assert backup.execute("SELECT id,valore,verifica FROM letture_fatti").fetchone() == (
            "fatto", "2027-01-21", "corretta")
        assert not controller_schema.esiste(backup, "letture_lavori")
    with registry.connection() as conn:
        controller_schema.require_prepared(conn)
        assert tuple(conn.execute("SELECT id,valore,verifica FROM letture_fatti").fetchone()) == (
            "fatto", "2027-01-21", "corretta")
        uniques = []
        for index in conn.execute("PRAGMA index_list(letture_fatti)").fetchall():
            if index[2]:
                name = str(index[1]).replace('"', '""')
                uniques.append(tuple(c[2] for c in conn.execute('PRAGMA index_info("' + name + '")')))
        assert controller_schema.IDENTITA in uniques
        assert controller_schema.PRECEDENTE not in uniques
    assert prepare_queue(registry, "studio", tmp_path / "backups") is False


def test_revisione_nuova_ottiene_una_fotografia_nuova(tmp_path, monkeypatch):
    registry = legacy(tmp_path)
    assert prepare_queue(registry, "studio", tmp_path / "backups")
    first = tmp_path / "backups" / controller_schema.VERSIONE / "studio.db"
    first_bytes = first.read_bytes()
    with sqlite3.connect(registry.db_path) as conn:
        conn.execute("UPDATE letture_fatti SET valore='2027-02-15'")
    monkeypatch.setattr(controller_schema, "VERSIONE", "letture-controller-test-2")
    assert prepare_queue(registry, "studio", tmp_path / "backups")
    second = tmp_path / "backups" / controller_schema.VERSIONE / "studio.db"
    with sqlite3.connect(second) as conn:
        assert conn.execute("SELECT valore FROM letture_fatti").fetchone()[0] == "2027-02-15"
    assert first.read_bytes() == first_bytes
    assert prepare_queue(registry, "studio", tmp_path / "backups") is False


def test_writer_legacy_non_esegue_migrazioni_implicite(tmp_path):
    registry = legacy(tmp_path)
    before = registry.db_path.read_bytes()
    _SQLITE_PRONTI.discard(str(registry.db_path.resolve()))
    with pytest.raises(controller_schema.ControllerSchemaNonPreparato):
        RegistroLetture(registry.db_path)
    assert registry.db_path.read_bytes() == before


@pytest.mark.parametrize("registry", ["postgres"], indirect=True)
def test_postgres_vincolo_fatti_migrato_solo_dopo_backup(registry, tmp_path, monkeypatch):
    from tests.test_registro_letture_controller41 import TENANT, CASE, doc, complete
    r, _ = registry
    source = doc()
    r.registra_inventario(TENANT, CASE, [source])
    complete(r, source)
    with r.connection() as conn:
        rows = conn.execute("SELECT conname,pg_get_constraintdef(oid) AS definition FROM pg_constraint "
                            "WHERE conrelid='letture_fatti'::regclass AND contype='u'").fetchall()
        for row in rows:
            if controller_schema._colonne_vincolo(row["definition"]) == controller_schema.IDENTITA:
                name = str(row["conname"]).replace('"', '""')
                conn.execute('ALTER TABLE letture_fatti DROP CONSTRAINT "' + name + '"')
        conn.execute("ALTER TABLE letture_fatti ADD CONSTRAINT legacy_fact_unique "
                     "UNIQUE(tenant_id,tipo,oggetto_id,sha256,motore,chiave)")
        conn.execute("DELETE FROM letture_controller_versione")
    backup_calls = []

    def backup(database, destination):
        # Verifica il contratto di backup prima del DDL; pg_dump ha il suo gate separato.
        assert database.backend_kind == "postgresql"
        assert database.conn.execute("SELECT COUNT(*) FROM letture_controller_versione").fetchone()[0] == 0
        backup_calls.append(Path(destination))

    monkeypatch.setattr("scripts.query_index_backup.verified_backup", backup)
    readonly = RegistroLetture(postgres_dsn=r.postgres_dsn, read_only=True)
    try:
        assert prepare_queue(readonly, TENANT, tmp_path / "backup")
    finally:
        readonly.close()
    assert backup_calls == [tmp_path / "backup" / controller_schema.VERSIONE]
    with r.connection() as conn:
        controller_schema.require_prepared(conn, postgres=True)
        constraints = [controller_schema._colonne_vincolo(row[0]) for row in conn.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='letture_fatti'::regclass "
            "AND contype='u'").fetchall()]
    assert controller_schema.IDENTITA in constraints and controller_schema.PRECEDENTE not in constraints
    assert len(r.fatti(TENANT, CASE)) == 1


# Fixture condivisa: entrambi i backend sono reali e hanno un ambito temporaneo proprio.
from tests.test_registro_letture_controller41 import registry
