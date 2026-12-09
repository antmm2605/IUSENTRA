"""Preparazione dello schema letture: backup prima del DDL, prove su dati temporanei."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from pct.registro_letture import Fatto, Oggetto, RegistroLetture, RegistroLettureError
from pct.registro_letture import controller_schema, event_retry
from pct.registro_letture.repository import SCHEMA_SQLITE, _SQLITE_PRONTI
from tools.prepare_reading_runtime import prepare_queue


def legacy(tmp_path, *, incomplete_v1=False):
    path = tmp_path / "legacy.db"
    schema = SCHEMA_SQLITE.read_text(encoding="utf-8").replace(
        "UNIQUE (tenant_id, fascicolo_id, tipo, oggetto_id, sha256, motore, chiave)",
        "UNIQUE (tenant_id, tipo, oggetto_id, sha256, motore, chiave)")
    if incomplete_v1:
        schema = schema.replace(", 'parte', 'metadato_fascicolo'", "").replace(
            "UNIQUE (tenant_id, fascicolo_id, tipo, oggetto_id, sha256, lettore)",
            "UNIQUE (tenant_id, tipo, oggetto_id, sha256, lettore)")
    with sqlite3.connect(path) as conn:
        conn.executescript(schema)
        conn.execute(
            "INSERT INTO letture_fatti (id,tenant_id,fascicolo_id,tipo,oggetto_id,sha256,motore,"
            "versione_motore,categoria,campo,valore_letto,valore,etichetta,contesto,posizione,"
            "origine,confidenza,verifica,prove_json,chiave,letto_il,aggiornato_il) "
            "VALUES ('fatto','studio','caso','documento','fonte',?,'documenti','vecchia','data',"
            "'udienza','2027-01-20','2027-01-21','Udienza','',0,'nativo',1,'corretta','[]',"
            "'chiave','2026-01-01','2026-01-01')", ("a" * 64,))
        if incomplete_v1:
            conn.execute(
                "INSERT INTO letture (id,tenant_id,fascicolo_id,tipo,oggetto_id,sha256,lettore,stato,letto_il,aggiornato_il) "
                "VALUES ('ricevuta','studio','caso','documento','fonte',?,'ocr','letto','date','date')", ("a" * 64,))
            # La v1 preparava il controller ma non i due vincoli storici.
            event_retry.install(conn)
            conn.execute(controller_schema.LAVORI_SQL)
            conn.execute(controller_schema.INDICE_SQL)
            from pct.registro_letture.consegne_prenotazioni import assicura_schema_consegne
            assicura_schema_consegne(conn)
            conn.execute(controller_schema.VERSIONE_SQL)
            conn.execute("INSERT INTO letture_controller_versione VALUES (1,'letture-controller-1')")
    return RegistroLetture(path, read_only=True)


def test_archivio_v1_preparato_allinea_categorie_e_ricevute_senza_riletture(tmp_path):
    registry = legacy(tmp_path, incomplete_v1=True)
    with registry.connection() as conn:
        before_facts = [tuple(row) for row in conn.execute("SELECT * FROM letture_fatti")]
        before_receipts = [tuple(row) for row in conn.execute("SELECT * FROM letture")]
    assert prepare_queue(registry, "studio", tmp_path / "backups")
    snapshot = tmp_path / "backups" / controller_schema.VERSIONE / "studio.db"
    with sqlite3.connect(snapshot) as backup:
        assert backup.execute("SELECT versione FROM letture_controller_versione").fetchone()[0] == "letture-controller-1"
        assert backup.execute("SELECT * FROM letture_fatti").fetchall() == before_facts
        assert backup.execute("SELECT * FROM letture").fetchall() == before_receipts
    writer = RegistroLetture(registry.db_path)
    source = Oggetto(tipo="documento", oggetto_id="fonte", sha256="a" * 64)
    writer.registra_inventario("studio", "caso", [source])
    assert writer.da_leggere("studio", "caso", "ocr") == []
    writer.registra_inventario("studio", "altro-caso", [source])
    writer.segna_letto("studio", "altro-caso", source, "ocr")
    writer.registra_fatti("studio", "altro-caso", source, "documenti", [
        Fatto(categoria="parte", campo="attore", valore="Parte sintetica", verifica="verificata"),
        Fatto(categoria="metadato_fascicolo", campo="giudice", valore="Giudice sintetico", verifica="verificata"),
    ])
    with registry.connection() as conn:
        controller_schema.require_prepared(conn)
        assert [tuple(row) for row in conn.execute("SELECT * FROM letture_fatti WHERE fascicolo_id='caso'")] == before_facts
        assert [tuple(row) for row in conn.execute("SELECT * FROM letture WHERE fascicolo_id='caso'")] == before_receipts
    assert {fact.categoria for fact in writer.fatti("studio", "altro-caso")} == {"parte", "metadato_fascicolo"}
    assert len(writer.letture("studio", "caso")) == len(writer.letture("studio", "altro-caso")) == 1
    assert prepare_queue(registry, "studio", tmp_path / "backups") is False


def test_errore_dopo_migrazione_v1_annulla_anche_ddl_e_non_attesta_versione(tmp_path, monkeypatch):
    registry = legacy(tmp_path, incomplete_v1=True)
    with sqlite3.connect(registry.db_path) as conn:
        before = list(conn.iterdump())
    install = controller_schema.install

    def interrupted(conn, *, postgres=False):
        install(conn, postgres=postgres)
        raise RuntimeError("interruzione sintetica prima del commit")

    monkeypatch.setattr(controller_schema, "install", interrupted)
    with pytest.raises(RuntimeError, match="prima del commit"):
        prepare_queue(registry, "studio", tmp_path / "backups")
    with sqlite3.connect(registry.db_path) as conn:
        assert list(conn.iterdump()) == before
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


@pytest.mark.parametrize("table,reference,incomplete_v1", [
    ("letture_fatti", "fatto", True), ("letture", "ricevuta", True),
    ("letture_fatti", "fatto", False),
])
def test_preparazione_non_cancella_relazioni_esterne_e_annulla_ddl_parziale(
    tmp_path, monkeypatch, table, reference, incomplete_v1,
):
    from web.services import fascicoli_list_events_runtime

    registry = legacy(tmp_path, incomplete_v1=incomplete_v1)
    with sqlite3.connect(registry.db_path) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(f"CREATE TABLE legame_esterno (id TEXT REFERENCES {table}(id) ON DELETE CASCADE)")
        conn.execute("INSERT INTO legame_esterno VALUES (?)", (reference,))
        conn.commit()
        before = list(conn.iterdump())
    native_writer = fascicoli_list_events_runtime.registry_outbox_writer

    @contextmanager
    def writer_with_foreign_keys(registry):
        with native_writer(registry) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
            yield conn

    monkeypatch.setattr(fascicoli_list_events_runtime, "registry_outbox_writer", writer_with_foreign_keys)
    with pytest.raises(RegistroLettureError, match="riferimenti esterni"):
        prepare_queue(registry, "studio", tmp_path / "backups")
    snapshot = tmp_path / "backups" / controller_schema.VERSIONE / "studio.db"
    with sqlite3.connect(snapshot) as backup:
        assert list(backup.iterdump()) == before
    with sqlite3.connect(registry.db_path) as conn:
        assert list(conn.iterdump()) == before
        assert conn.execute("SELECT id FROM legame_esterno").fetchone()[0] == reference
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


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
        before_facts = [tuple(row.values()) for row in conn.execute("SELECT * FROM letture_fatti").fetchall()]
        before_receipts = [tuple(row.values()) for row in conn.execute("SELECT * FROM letture").fetchall()]
        rows = conn.execute("SELECT conname,pg_get_constraintdef(oid) AS definition FROM pg_constraint "
                            "WHERE conrelid='letture_fatti'::regclass AND contype='u'").fetchall()
        for row in rows:
            if controller_schema._colonne_vincolo(row["definition"]) == controller_schema.IDENTITA:
                name = str(row["conname"]).replace('"', '""')
                conn.execute('ALTER TABLE letture_fatti DROP CONSTRAINT "' + name + '"')
        conn.execute("ALTER TABLE letture_fatti ADD CONSTRAINT legacy_fact_unique "
                     "UNIQUE(tenant_id,tipo,oggetto_id,sha256,motore,chiave)")
        for row in conn.execute("SELECT conname,pg_get_constraintdef(oid) AS definition FROM pg_constraint "
                                "WHERE conrelid='letture'::regclass AND contype='u'").fetchall():
            if controller_schema._colonne_vincolo(row["definition"]) == (
                    "tenant_id", "fascicolo_id", "tipo", "oggetto_id", "sha256", "lettore"):
                name = str(row["conname"]).replace('"', '""')
                conn.execute('ALTER TABLE letture DROP CONSTRAINT "' + name + '"')
        conn.execute("ALTER TABLE letture ADD CONSTRAINT legacy_receipt_unique "
                     "UNIQUE(tenant_id,tipo,oggetto_id,sha256,lettore)")
        conn.execute("ALTER TABLE letture_fatti DROP CONSTRAINT letture_fatti_categoria_check")
        conn.execute("ALTER TABLE letture_fatti ADD CONSTRAINT letture_fatti_categoria_check "
                     "CHECK(categoria IN ('data','ruolo','prova_notifica','importo','evento'))")
        event_retry.install(conn, postgres=True)
        conn.execute("UPDATE letture_controller_versione SET versione='letture-controller-1'")
    backup_calls = []

    def backup(database, destination):
        # Verifica il contratto di backup prima del DDL; pg_dump ha il suo gate separato.
        assert database.backend_kind == "postgresql"
        assert database.conn.execute("SELECT versione FROM letture_controller_versione").fetchone()[0] == "letture-controller-1"
        backup_calls.append(Path(destination))

    monkeypatch.setattr("scripts.query_index_backup.verified_backup", backup)
    readonly = RegistroLetture(postgres_dsn=r.postgres_dsn, read_only=True)
    try:
        assert prepare_queue(readonly, TENANT, tmp_path / "backup")
        assert prepare_queue(readonly, TENANT, tmp_path / "backup") is False
    finally:
        readonly.close()
    assert backup_calls == [tmp_path / "backup" / controller_schema.VERSIONE]
    with r.connection() as conn:
        controller_schema.require_prepared(conn, postgres=True)
        assert [tuple(row.values()) for row in conn.execute("SELECT * FROM letture_fatti").fetchall()] == before_facts
        assert [tuple(row.values()) for row in conn.execute("SELECT * FROM letture").fetchall()] == before_receipts
        constraints = [controller_schema._colonne_vincolo(row[0]) for row in conn.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='letture_fatti'::regclass "
            "AND contype='u'").fetchall()]
    assert controller_schema.IDENTITA in constraints and controller_schema.PRECEDENTE not in constraints
    assert len(r.fatti(TENANT, CASE)) == 1
    r.registra_inventario(TENANT, "altro-caso", [source])
    complete(r, source, case="altro-caso")
    assert len(r.letture(TENANT, CASE)) == len(r.letture(TENANT, "altro-caso")) == 1
    r.registra_fatti(TENANT, "altro-caso", source, "documenti", [
        Fatto(categoria="parte", campo="attore", valore="Parte sintetica", verifica="verificata"),
        Fatto(categoria="metadato_fascicolo", campo="giudice", valore="Giudice sintetico", verifica="verificata"),
    ])
    assert {fact.categoria for fact in r.fatti(TENANT, "altro-caso")} == {"parte", "metadato_fascicolo"}
    assert len(r.fatti(TENANT, CASE)) == 1


# Fixture condivisa: entrambi i backend sono reali e hanno un ambito temporaneo proprio.
from tests.test_registro_letture_controller41 import registry
