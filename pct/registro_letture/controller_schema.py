"""Schema del controller: aggiornamenti solo nella preparazione dopo backup."""
import re

VERSIONE = "letture-controller-2"
IDENTITA = ("tenant_id", "fascicolo_id", "tipo", "oggetto_id", "sha256", "motore", "chiave")
PRECEDENTE = tuple(c for c in IDENTITA if c != "fascicolo_id")
LAVORI_SQL = """CREATE TABLE IF NOT EXISTS letture_lavori (
    tenant_id TEXT NOT NULL, fascicolo_id TEXT NOT NULL, tipo TEXT NOT NULL,
    oggetto_id TEXT NOT NULL, sha256 TEXT NOT NULL, lettore TEXT NOT NULL,
    stato TEXT NOT NULL CHECK(stato IN ('pending','running','completed','failed')),
    token TEXT NOT NULL DEFAULT '', lease_until TEXT NOT NULL DEFAULT '',
    recovery_generation BIGINT NOT NULL DEFAULT 0,
    tentativi INTEGER NOT NULL DEFAULT 0, disponibile_dal TEXT NOT NULL DEFAULT '',
    ultimo_errore TEXT NOT NULL DEFAULT '', aggiornato_il TEXT NOT NULL,
    PRIMARY KEY(tenant_id,fascicolo_id,tipo,oggetto_id,sha256,lettore))"""
INDICE_SQL = """CREATE INDEX IF NOT EXISTS idx_letture_lavori_pendenti
    ON letture_lavori(tenant_id,fascicolo_id,lettore,stato,disponibile_dal,lease_until)"""
VERSIONE_SQL = """CREATE TABLE IF NOT EXISTS letture_controller_versione (
    id INTEGER PRIMARY KEY CHECK(id=1), versione TEXT NOT NULL)"""


class ControllerSchemaNonPreparato(RuntimeError):
    pass


def esiste(conn, nome, *, postgres=False):
    if nome not in {"letture_oggetti", "letture_lavori", "letture_controller_versione"}:
        raise ValueError("Tabella non autorizzata")
    if postgres:
        return bool(conn.execute("SELECT to_regclass(?)", (nome,)).fetchone()[0])
    return conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (nome,)).fetchone() is not None


def require_prepared(conn, *, postgres=False):
    if not esiste(conn, "letture_controller_versione", postgres=postgres):
        raise ControllerSchemaNonPreparato("Controller letture non preparato: eseguire la preparazione dopo backup.")
    row = conn.execute("SELECT versione FROM letture_controller_versione WHERE id=1").fetchone()
    if not row or row[0] != VERSIONE or not esiste(conn, "letture_lavori", postgres=postgres):
        raise ControllerSchemaNonPreparato("Revisione dello schema letture non preparata.")
    from pct.discordanze_letture_repository import schema_preparato as discordanze_preparate
    from pct.controllo_studio.letture import schema_preparato as controllo_preparato

    if not discordanze_preparate(conn, postgres=postgres) or not controllo_preparato(conn, postgres=postgres):
        raise ControllerSchemaNonPreparato("Esiti, discordanze e prese visione non preparati: eseguire la preparazione dopo backup.")


def _colonne_vincolo(definizione):
    match = re.fullmatch(r'UNIQUE\s*\(([^)]+)\)', definizione.strip(), flags=re.I)
    return tuple(c.strip().strip('"') for c in match[1].split(",")) if match else ()


def _unique_postgres(conn, tabella, identita):
    rows = conn.execute("SELECT conname,pg_get_constraintdef(oid) AS definition FROM pg_constraint "
                        "WHERE conrelid=?::regclass AND contype='u'", (tabella,)).fetchall()
    precedente = tuple(c for c in identita if c != "fascicolo_id")
    scoped = False
    for row in rows:
        columns = _colonne_vincolo(row["definition"])
        if columns == identita:
            scoped = True
        elif columns == precedente:
            name = str(row["conname"]).replace('"', '""')
            conn.execute('ALTER TABLE ' + tabella + ' DROP CONSTRAINT "' + name + '"')
    if not scoped:
        conn.execute("ALTER TABLE " + tabella + " ADD CONSTRAINT " + tabella + "_fascicolo_unica "
                     "UNIQUE(" + ",".join(identita) + ")")


def _vincoli_postgres(conn):
    from .fatti_repository import CATEGORIE

    _unique_postgres(conn, "letture_fatti", IDENTITA)
    _unique_postgres(conn, "letture", ("tenant_id", "fascicolo_id", "tipo", "oggetto_id", "sha256", "lettore"))
    row = conn.execute("SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                       "WHERE conrelid='letture_fatti'::regclass AND conname='letture_fatti_categoria_check'").fetchone()
    if not row or not all("'" + categoria + "'" in row[0] for categoria in CATEGORIE):
        conn.execute("ALTER TABLE letture_fatti DROP CONSTRAINT IF EXISTS letture_fatti_categoria_check")
        conn.execute("ALTER TABLE letture_fatti ADD CONSTRAINT letture_fatti_categoria_check "
                     "CHECK(categoria IN (" + ",".join("'" + categoria + "'" for categoria in CATEGORIE) + "))")


def _fatti_sqlite(conn):
    legacy = False
    for index in conn.execute("PRAGMA main.index_list(letture_fatti)").fetchall():
        if not index[2]:
            continue
        name = str(index[1]).replace('"', '""')
        columns = tuple(row[2] for row in conn.execute('PRAGMA main.index_info("' + name + '")').fetchall())
        legacy |= columns == PRECEDENTE
    if not legacy:
        return
    from .repository import _sostituisci_tabella_sqlite, _verifica_assenza_riferimenti_esterni

    _verifica_assenza_riferimenti_esterni(conn, "letture_fatti")
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='letture_fatti'").fetchone()
    sql = re.sub(r'CREATE TABLE(?: IF NOT EXISTS)?\s+["\[]?letture_fatti["\]]?',
                 "CREATE TABLE letture_fatti_scope_tmp", row[0], count=1, flags=re.I)
    pattern = r'UNIQUE\s*\(\s*tenant_id\s*,\s*tipo\s*,\s*oggetto_id\s*,\s*sha256\s*,\s*motore\s*,\s*chiave\s*\)'
    sql, count = re.subn(pattern, "UNIQUE(" + ",".join(IDENTITA) + ")", sql, flags=re.I)
    if count != 1:
        raise ControllerSchemaNonPreparato("Vincolo storico dei fatti non riconosciuto: nessuna conversione.")
    names = ",".join('"' + row[1].replace('"', '""') + '"' for row in conn.execute("PRAGMA table_info(letture_fatti)"))
    objects = conn.execute("SELECT sql FROM sqlite_master WHERE tbl_name='letture_fatti' "
                           "AND type='index' AND sql IS NOT NULL").fetchall()
    conn.execute(sql)
    conn.execute("INSERT INTO letture_fatti_scope_tmp (" + names + ") SELECT " + names + " FROM letture_fatti")
    if conn.execute("SELECT " + names + " FROM letture_fatti EXCEPT SELECT " + names +
                    " FROM letture_fatti_scope_tmp").fetchone() or conn.execute(
            "SELECT " + names + " FROM letture_fatti_scope_tmp EXCEPT SELECT " + names +
            " FROM letture_fatti").fetchone():
        raise ControllerSchemaNonPreparato("Confronto dei fatti non riuscito: migrazione annullata.")
    _sostituisci_tabella_sqlite(conn, "letture_fatti", "letture_fatti_scope_tmp", [obj[0] for obj in objects])


def install(conn, *, postgres=False):
    """Il chiamante possiede backup verificato e transazione; nessun commit qui."""
    if not esiste(conn, "letture_oggetti", postgres=postgres):
        raise ControllerSchemaNonPreparato("Registro non provisionato")
    if postgres:
        _vincoli_postgres(conn)
    else:
        from .repository import SCHEMA_SQLITE, _allinea_identita_ricevute, _allinea_vincolo_categorie

        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        schema = SCHEMA_SQLITE.read_text(encoding="utf-8")
        _allinea_vincolo_categorie(conn, schema)
        _allinea_identita_ricevute(conn, schema)
        _fatti_sqlite(conn)
    # Compatibilità delle code precedenti: migrazione qui, dopo backup,
    # mai nel costruttore chiamato dal worker o da una consultazione.
    from .event_retry import columns
    present = columns(conn, postgres=postgres)
    for field in ("pending_presidi", "claimed_presidi", "priorita"):
        if field not in present:
            conn.execute(f"ALTER TABLE letture_eventi ADD COLUMN {field} INTEGER NOT NULL DEFAULT 0")
    conn.execute(LAVORI_SQL)
    conn.execute(INDICE_SQL)
    from .consegne_prenotazioni import assicura_schema_consegne
    assicura_schema_consegne(conn, postgres=postgres)
    from pct.discordanze_letture_repository import install_schema as install_discordanze
    from pct.controllo_studio.letture import install_schema as install_controllo

    install_discordanze(conn, postgres=postgres)
    install_controllo(conn, postgres=postgres)
    conn.execute(VERSIONE_SQL)
    conn.execute("INSERT INTO letture_controller_versione(id,versione) VALUES(1,?) "
                 "ON CONFLICT(id) DO UPDATE SET versione=excluded.versione", (VERSIONE,))
