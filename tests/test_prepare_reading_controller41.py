"""Preparazione dello schema letture: backup prima del DDL, prove su dati temporanei."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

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


def _dependency_snapshot(conn):
    objects = {row[0]: (row[1], row[2]) for row in conn.execute(
        "SELECT name,type,sql FROM sqlite_master WHERE type IN ('index','view','trigger') "
        "AND sql IS NOT NULL ORDER BY rowid"
    )}
    tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
              if row[0] != "letture_controller_versione" and not row[0].startswith("sqlite_")]
    rows = {table: sorted((tuple(row) for row in conn.execute('SELECT * FROM "' + table + '"')), key=repr)
            for table in tables}
    return objects, rows


def _assert_backup_destination(destination, version_directory):
    assert destination.parent == version_directory
    assert UUID(destination.name).hex == destination.name


def _only_backup_snapshot(version_directory):
    snapshots = list(version_directory.glob("*/studio.db"))
    assert len(snapshots) == 1
    _assert_backup_destination(snapshots[0].parent, version_directory)
    assert (snapshots[0].parent / "manifest.json").is_file()
    return snapshots[0]


def _add_native_dependencies(registry):
    from pct.registro_letture import ricevute_query
    from pct.registro_letture.consegne_prenotazioni import assicura_schema_consegne

    with sqlite3.connect(registry.db_path) as conn:
        conn.execute("UPDATE letture_fatti SET categoria='prova_notifica',campo='rdac',"
                     "risolta_da='avvocato-sintetico',risolta_il='2026-01-02' WHERE id='fatto'")
        conn.execute("INSERT OR IGNORE INTO letture "
                     "(id,tenant_id,fascicolo_id,tipo,oggetto_id,sha256,lettore,stato,letto_il,aggiornato_il) "
                     "VALUES ('ricevuta','studio','caso','documento','fonte',?,'ocr','letto','date','date')",
                     ("a" * 64,))
        conn.execute("INSERT INTO letture_oggetti "
                     "(id,tenant_id,fascicolo_id,tipo,oggetto_id,sha256,nome,censito_il,aggiornato_il) "
                     "VALUES ('oggetto','studio','caso','documento','fonte',?,'Ricevuta sintetica','date','date')",
                     ("a" * 64,))
        event_retry.install(conn)
        conn.execute(controller_schema.LAVORI_SQL)
        conn.execute(controller_schema.INDICE_SQL)
        assicura_schema_consegne(conn)
        conn.execute("INSERT INTO letture_lavori "
                     "(tenant_id,fascicolo_id,tipo,oggetto_id,sha256,lettore,stato,token,lease_until,aggiornato_il) "
                     "VALUES ('studio','caso','documento','fonte',?,'ocr','running','claim-lettura','2099-01-01','date')",
                     ("a" * 64,))
        conn.execute("INSERT INTO letture_consegne_lavori VALUES "
                     "('studio','caso','presidi','claim-consegna','2099-01-01',7,'date')")
        conn.execute("INSERT INTO letture_eventi "
                     "(id,tenant_id,fascicolo_id,generation,claimed_generation,stato,worker_id,lease_until,creato_il,aggiornato_il) "
                     "VALUES ('evento','studio','caso',7,7,'running','worker-sintetico','2099-01-01','date','date')")
        ricevute_query.install(conn, "studio")
        conn.execute("INSERT INTO transactional_outbox "
                     "(id,tenant_id,aggregate_type,aggregate_id,aggregate_version,event_type,idempotency_key,"
                     "actor_id,correlation_id,payload_json,attempts,available_at,created_at) VALUES "
                     "('outbox','studio','receipt_archive_query','caso',1,'receipt_archive.refresh_requested',"
                     "'idempotenza','attore','correlazione','{}',2,'date','date')")
        for statement in (
            "CREATE INDEX migrazione_fatti_indice ON letture_fatti(valore COLLATE NOCASE) WHERE verifica='corretta'",
            "CREATE INDEX migrazione_ricevute_indice ON letture(versione_lettore DESC)",
            "CREATE TABLE migrazione_audit (fonte TEXT NOT NULL, valore TEXT NOT NULL)",
            "INSERT INTO migrazione_audit VALUES ('decisione-preesistente','corretta')",
            "CREATE TRIGGER migrazione_fatti_audit AFTER UPDATE ON letture_fatti "
            "BEGIN INSERT INTO migrazione_audit VALUES ('fatti',NEW.valore); END",
            "CREATE TRIGGER migrazione_ricevute_audit AFTER UPDATE ON letture "
            "BEGIN INSERT INTO migrazione_audit VALUES ('ricevute',NEW.stato); END",
            "CREATE VIEW migrazione_fatti_vista AS SELECT id,valore FROM letture_fatti",
            "CREATE VIEW migrazione_fatti_catena AS SELECT id,valore FROM migrazione_fatti_vista",
            "CREATE VIEW migrazione_ricevute_vista AS SELECT id,stato FROM letture",
            "CREATE TRIGGER migrazione_vista_update INSTEAD OF UPDATE OF valore ON migrazione_fatti_vista "
            "BEGIN UPDATE letture_fatti SET valore=NEW.valore WHERE id=OLD.id; END",
        ):
            conn.execute(statement)
        conn.commit()
        return list(conn.iterdump()), _dependency_snapshot(conn)


@pytest.mark.parametrize("incomplete_v1", [False, True])
def test_prepare_con_trigger_nativo_esterno_viste_e_claim_preserva_tutto(tmp_path, incomplete_v1):
    registry = legacy(tmp_path, incomplete_v1=incomplete_v1)
    before_dump, (before_objects, before_rows) = _add_native_dependencies(registry)
    assert prepare_queue(registry, "studio", tmp_path / "backups")
    with sqlite3.connect(registry.db_path) as conn:
        controller_schema.require_prepared(conn)
        objects, rows = _dependency_snapshot(conn)
        assert {name: objects[name] for name in before_objects} == before_objects
        for kind in ("view", "trigger"):
            assert [name for name in objects if name in before_objects and objects[name][0] == kind] == [
                name for name in before_objects if before_objects[name][0] == kind]
        assert {table: rows[table] for table in before_rows} == before_rows
        assert conn.execute("SELECT * FROM migrazione_fatti_catena").fetchall() == [("fatto", "2027-01-21")]
        assert conn.execute("SELECT * FROM migrazione_ricevute_vista").fetchall() == [("ricevuta", "letto")]
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        # Il trigger reale dell'archivio ricevute torna operativo sulla tabella esterna.
        conn.execute("UPDATE letture_oggetti SET nome='Ricevuta aggiornata' WHERE id='oggetto'")
        assert conn.execute("SELECT COUNT(*) FROM transactional_outbox").fetchone()[0] == 2
        # Anche INSTEAD OF e trigger del target conservano il loro comportamento.
        conn.execute("UPDATE migrazione_fatti_vista SET valore='2027-02-01' WHERE id='fatto'")
        assert conn.execute("SELECT valore FROM letture_fatti WHERE id='fatto'").fetchone()[0] == "2027-02-01"
        assert conn.execute("SELECT * FROM migrazione_audit").fetchall() == [
            ("decisione-preesistente", "corretta"), ("fatti", "2027-02-01")]
        conn.execute("UPDATE letture SET versione_lettore='stessa-ricevuta' WHERE id='ricevuta'")
        assert conn.execute("SELECT COUNT(*) FROM migrazione_audit").fetchone()[0] == 3
    with sqlite3.connect(registry.db_path) as conn:
        after = list(conn.iterdump())
    assert prepare_queue(registry, "studio", tmp_path / "backups") is False
    with sqlite3.connect(registry.db_path) as conn:
        assert list(conn.iterdump()) == after
    snapshot = _only_backup_snapshot(tmp_path / "backups" / controller_schema.VERSIONE)
    with sqlite3.connect(snapshot) as backup:
        assert list(backup.iterdump()) == before_dump


def test_errore_ripristino_trigger_annulla_swap_e_intera_preparazione(tmp_path, monkeypatch):
    from web.services import fascicoli_list_events_runtime

    registry = legacy(tmp_path, incomplete_v1=True)
    before, _ = _add_native_dependencies(registry)
    native_writer = fascicoli_list_events_runtime.registry_outbox_writer
    refused = []

    @contextmanager
    def deny_trigger_restore(registry):
        with native_writer(registry) as conn:
            def authorizer(action, name, *unused):
                if action == sqlite3.SQLITE_CREATE_TRIGGER and name == "migrazione_fatti_audit":
                    refused.append(name)
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            conn.set_authorizer(authorizer)
            try:
                yield conn
            finally:
                conn.set_authorizer(None)

    monkeypatch.setattr(fascicoli_list_events_runtime, "registry_outbox_writer", deny_trigger_restore)
    with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
        prepare_queue(registry, "studio", tmp_path / "backups")
    assert refused == ["migrazione_fatti_audit"]
    with sqlite3.connect(registry.db_path) as conn:
        assert list(conn.iterdump()) == before
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


@pytest.mark.parametrize("outer_transaction", [False, True])
def test_install_errore_dopo_swap_prima_versione_non_committa(tmp_path, monkeypatch, outer_transaction):
    from pct.controllo_studio import letture as controllo

    registry = legacy(tmp_path, incomplete_v1=True)
    before, (before_objects, _) = _add_native_dependencies(registry)
    reached = []

    def fail_after_rebuild(conn, *, postgres=False):
        assert conn.in_transaction and not postgres
        objects, _ = _dependency_snapshot(conn)
        assert {name: objects[name] for name in before_objects} == before_objects
        reached.append(True)
        raise RuntimeError("interruzione sintetica prima della versione")

    monkeypatch.setattr(controllo, "install_schema", fail_after_rebuild)
    with sqlite3.connect(registry.db_path) as conn:
        if outer_transaction:
            conn.execute("BEGIN IMMEDIATE")
        with pytest.raises(RuntimeError, match="prima della versione"):
            with conn:
                controller_schema.install(conn)
        assert reached == [True]
        assert not conn.in_transaction
        assert list(conn.iterdump()) == before
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


@pytest.mark.parametrize("temporary_sql", [
    "CREATE TEMP VIEW migrazione_temp AS SELECT id FROM main.letture_fatti",
    "CREATE TEMP TRIGGER migrazione_temp AFTER UPDATE ON main.letture_fatti BEGIN SELECT NEW.id; END",
    "CREATE TEMP TRIGGER migrazione_temp AFTER UPDATE ON main.letture_oggetti "
    "BEGIN SELECT id FROM letture_fatti; END",
])
def test_rebuild_rifiuta_oggetti_temp_prima_del_ddl(tmp_path, temporary_sql):
    registry = legacy(tmp_path)
    before, _ = _add_native_dependencies(registry)
    with sqlite3.connect(registry.db_path) as conn:
        conn.execute(temporary_sql)
        temporary = conn.execute("SELECT type,name,sql FROM sqlite_temp_master").fetchall()
        statements = []
        conn.set_trace_callback(statements.append)
        with pytest.raises(RegistroLettureError, match="temporanei"):
            with conn:
                controller_schema.install(conn)
        assert not any(sql.lstrip().upper().startswith(("CREATE ", "DROP ", "ALTER ")) for sql in statements)
        assert list(conn.iterdump()) == before
        assert conn.execute("SELECT type,name,sql FROM sqlite_temp_master").fetchall() == temporary


def test_swap_senza_transazione_non_apre_ne_conferma_ddl():
    from pct.registro_letture.repository import _sostituisci_tabella_sqlite

    with sqlite3.connect(":memory:") as conn:
        assert not conn.in_transaction
        with pytest.raises(RegistroLettureError, match="senza transazione"):
            _sostituisci_tabella_sqlite(conn, "letture", "letture_identita_nuova", [])
        assert not conn.in_transaction
        assert conn.execute("SELECT name FROM sqlite_master").fetchall() == []


@pytest.mark.parametrize("migration,temporary_name", [
    ("_allinea_identita_ricevute", "LeTtUrE"),
    ("_allinea_identita_ricevute", "LeTtUrE_IdEnTiTa_NuOvA"),
    ("_allinea_vincolo_categorie", "LeTtUrE_FaTtI"),
    ("_allinea_vincolo_categorie", "LeTtUrE_FaTtI_CaTeGoRiE_NuOvE"),
    ("_fatti_sqlite", "LeTtUrE_FaTtI"),
    ("_fatti_sqlite", "LeTtUrE_FaTtI_ScOpE_TmP"),
])
def test_rebuild_rifiuta_tabelle_temp_che_ombreggiano_i_nomi(tmp_path, migration, temporary_name):
    from pct.registro_letture import repository

    registry = legacy(tmp_path, incomplete_v1=True)
    with sqlite3.connect(registry.db_path) as conn:
        conn.execute('CREATE TEMP TABLE "' + temporary_name + '" (id TEXT)')
        conn.execute('INSERT INTO temp."' + temporary_name + '" VALUES (?)', ("riga-temporanea",))
        conn.commit()
        before = conn.execute("SELECT name,sql FROM main.sqlite_master ORDER BY rowid").fetchall()
        temporary = conn.execute("SELECT name,sql FROM sqlite_temp_master ORDER BY rowid").fetchall()
        statements = []
        conn.set_trace_callback(statements.append)
        with pytest.raises(RegistroLettureError, match="temporanei"):
            if migration == "_fatti_sqlite":
                controller_schema._fatti_sqlite(conn)
            else:
                getattr(repository, migration)(conn, SCHEMA_SQLITE.read_text(encoding="utf-8"))
        assert not any(sql.lstrip().upper().startswith(("CREATE ", "DROP ", "ALTER ")) for sql in statements)
        assert conn.execute("SELECT name,sql FROM main.sqlite_master ORDER BY rowid").fetchall() == before
        assert conn.execute("SELECT name,sql FROM sqlite_temp_master ORDER BY rowid").fetchall() == temporary
        assert conn.execute('SELECT id FROM temp."' + temporary_name + '"').fetchall() == [("riga-temporanea",)]


@pytest.mark.parametrize("migration", ["_allinea_identita_ricevute", "_allinea_vincolo_categorie"])
def test_rebuild_standalone_possiede_solo_la_propria_transazione(tmp_path, migration):
    from pct.registro_letture import repository

    registry = legacy(tmp_path, incomplete_v1=True)
    _, (before_objects, before_rows) = _add_native_dependencies(registry)
    with sqlite3.connect(registry.db_path) as conn:
        assert not conn.in_transaction
        getattr(repository, migration)(conn, SCHEMA_SQLITE.read_text(encoding="utf-8"))
        assert not conn.in_transaction
        objects, rows = _dependency_snapshot(conn)
        assert objects == before_objects
        assert rows == before_rows
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    with sqlite3.connect(registry.db_path) as conn:
        assert conn.execute("SELECT * FROM migrazione_fatti_catena").fetchall() == [("fatto", "2027-01-21")]
        assert conn.execute("SELECT * FROM migrazione_ricevute_vista").fetchall() == [("ricevuta", "letto")]


@pytest.mark.parametrize("migration", ["scope", "categories", "receipts"])
def test_relazioni_uscita_conservate_o_migrazione_rifiutata(migration):
    from pct.registro_letture import repository

    canonical = SCHEMA_SQLITE.read_text(encoding="utf-8")
    schema = canonical
    table = "letture" if migration == "receipts" else "letture_fatti"
    unique = "UNIQUE (tenant_id, fascicolo_id, tipo, oggetto_id, sha256, " + (
        "lettore)" if migration == "receipts" else "motore, chiave)")
    if migration in {"scope", "receipts"}:
        old_unique = unique.replace("fascicolo_id, ", "")
        schema = schema.replace(unique, old_unique)
        unique = old_unique
    if migration == "categories":
        schema = schema.replace(", 'parte', 'metadato_fascicolo'", "")
    schema = schema.replace(unique, unique + ",\n    FOREIGN KEY (tenant_id) REFERENCES migrazione_owner(id)")
    with sqlite3.connect(":memory:") as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("CREATE TABLE migrazione_owner (id TEXT PRIMARY KEY)")
        conn.executescript(schema)
        conn.execute("INSERT INTO migrazione_owner VALUES ('studio')")
        if table == "letture_fatti":
            conn.execute("INSERT INTO letture_fatti "
                         "(id,tenant_id,fascicolo_id,tipo,oggetto_id,motore,categoria,campo,verifica,chiave,letto_il,aggiornato_il) "
                         "VALUES ('fatto','studio','caso','documento','fonte','documenti','data','udienza',"
                         "'corretta','chiave','date','date')")
        else:
            conn.execute("INSERT INTO letture "
                         "(id,tenant_id,fascicolo_id,tipo,oggetto_id,lettore,stato,letto_il,aggiornato_il) "
                         "VALUES ('ricevuta','studio','caso','documento','fonte','ocr','letto','date','date')")
        conn.commit()
        before = list(conn.iterdump())
        relations = conn.execute('PRAGMA foreign_key_list("' + table + '")').fetchall()
        if migration == "scope":
            conn.execute("BEGIN IMMEDIATE")
            controller_schema._fatti_sqlite(conn)
            assert conn.in_transaction
            conn.commit()
        else:
            migrate = repository._allinea_vincolo_categorie if migration == "categories" else repository._allinea_identita_ricevute
            with pytest.raises(RegistroLettureError, match="Relazioni della tabella non conservate"):
                migrate(conn, canonical)
            assert not conn.in_transaction
            assert list(conn.iterdump()) == before
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute('PRAGMA foreign_key_list("' + table + '")').fetchall() == relations
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            conn.execute('UPDATE "' + table + '" SET tenant_id=?', ("owner-assente",))
        conn.rollback()
        assert conn.execute('SELECT tenant_id FROM "' + table + '"').fetchall() == [("studio",)]


def test_archivio_v1_preparato_allinea_categorie_e_ricevute_senza_riletture(tmp_path):
    registry = legacy(tmp_path, incomplete_v1=True)
    with registry.connection() as conn:
        before_facts = [tuple(row) for row in conn.execute("SELECT * FROM letture_fatti")]
        before_receipts = [tuple(row) for row in conn.execute("SELECT * FROM letture")]
    assert prepare_queue(registry, "studio", tmp_path / "backups")
    snapshot = _only_backup_snapshot(tmp_path / "backups" / controller_schema.VERSIONE)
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
@pytest.mark.parametrize("foreign_keys", [False, True])
@pytest.mark.parametrize("shadow_foreign_key_table", [False, True])
def test_preparazione_non_cancella_relazioni_esterne_e_annulla_ddl_parziale(
    tmp_path, monkeypatch, table, reference, incomplete_v1, foreign_keys, shadow_foreign_key_table,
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
            conn.execute("PRAGMA foreign_keys=" + str(int(foreign_keys)))
            assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == int(foreign_keys)
            if shadow_foreign_key_table:
                conn.execute("CREATE TEMP TABLE legame_esterno (id TEXT)")
            yield conn

    monkeypatch.setattr(fascicoli_list_events_runtime, "registry_outbox_writer", writer_with_foreign_keys)
    with pytest.raises(RegistroLettureError, match="riferimenti esterni"):
        prepare_queue(registry, "studio", tmp_path / "backups")
    snapshot = _only_backup_snapshot(tmp_path / "backups" / controller_schema.VERSIONE)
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
    assert len(calls) == 1
    _assert_backup_destination(calls[0], tmp_path / "backups" / controller_schema.VERSIONE)
    assert registry.db_path.read_bytes() == before
    with registry.connection() as conn:
        assert not controller_schema.esiste(conn, "letture_lavori")
        assert conn.execute("SELECT valore,verifica FROM letture_fatti").fetchone()[0] == "2027-01-21"


def test_backup_sqlite_reale_e_migrazione_preservano_identita_e_decisioni(tmp_path):
    registry = legacy(tmp_path)
    assert prepare_queue(registry, "studio", tmp_path / "backups")
    snapshot = _only_backup_snapshot(tmp_path / "backups" / controller_schema.VERSIONE)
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
    first = _only_backup_snapshot(tmp_path / "backups" / controller_schema.VERSIONE)
    first_bytes = first.read_bytes()
    with sqlite3.connect(registry.db_path) as conn:
        conn.execute("UPDATE letture_fatti SET valore='2027-02-15'")
    monkeypatch.setattr(controller_schema, "VERSIONE", "letture-controller-test-2")
    assert prepare_queue(registry, "studio", tmp_path / "backups")
    second = _only_backup_snapshot(tmp_path / "backups" / controller_schema.VERSIONE)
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
    assert len(backup_calls) == 1
    _assert_backup_destination(backup_calls[0], tmp_path / "backup" / controller_schema.VERSIONE)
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
