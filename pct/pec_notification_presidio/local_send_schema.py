"""Schema esplicito degli snapshot PEC; nessun DDL nelle consultazioni."""
from __future__ import annotations

VERSION = 1


class SnapshotSchemaNotPrepared(RuntimeError):
    pass


def require_prepared(conn, *, postgres=False):
    if postgres:
        present = conn.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_schema=current_schema() "
            "AND table_name='pec_local_send_schema'"
        ).fetchone()
    else:
        present = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='pec_local_send_schema'"
        ).fetchone()
    if not present:
        raise SnapshotSchemaNotPrepared("Schema degli originali notificati non preparato.")
    row = conn.execute("SELECT version FROM pec_local_send_schema WHERE singleton=1").fetchone()
    if not row or int(row[0]) != VERSION:
        raise SnapshotSchemaNotPrepared("Versione dello schema degli originali notificati incompatibile.")
    # Una migrazione parziale non è un archivio vuoto.
    for table in ("pec_local_send_plans", "pec_local_send_blobs", "pec_local_send_results"):
        conn.execute(f"SELECT 1 FROM {table} WHERE 1=0")


def install(conn, *, postgres=False):
    binary = "BYTEA" if postgres else "BLOB"
    statements = (
        "CREATE TABLE IF NOT EXISTS pec_local_send_schema "
        "(singleton INTEGER PRIMARY KEY CHECK(singleton=1), version INTEGER NOT NULL)",
        """CREATE TABLE IF NOT EXISTS pec_local_send_plans (
            tenant_id TEXT NOT NULL, id TEXT NOT NULL, actor_id TEXT NOT NULL,
            fascicolo_id TEXT NOT NULL, notification_id TEXT NOT NULL,
            sha256 TEXT NOT NULL, context_json TEXT NOT NULL, created_at TEXT NOT NULL,
            publication_token TEXT NOT NULL DEFAULT '', lease_until DOUBLE PRECISION NOT NULL DEFAULT 0,
            publication_sha256 TEXT NOT NULL DEFAULT '', registration_json TEXT NOT NULL DEFAULT '',
            published_at TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(tenant_id,id),
            UNIQUE(tenant_id,actor_id,fascicolo_id,notification_id,sha256))""",
        f"""CREATE TABLE IF NOT EXISTS pec_local_send_blobs (
            tenant_id TEXT NOT NULL, sha256 TEXT NOT NULL, content {binary} NOT NULL,
            size_bytes BIGINT NOT NULL CHECK(size_bytes>=0), PRIMARY KEY(tenant_id,sha256))""",
        """CREATE TABLE IF NOT EXISTS pec_local_send_results (
            tenant_id TEXT NOT NULL, plan_id TEXT NOT NULL, local_message_id TEXT NOT NULL,
            message_id TEXT NOT NULL, result_sha256 TEXT NOT NULL, result_json TEXT NOT NULL,
            created_at TEXT NOT NULL, PRIMARY KEY(tenant_id,plan_id,local_message_id),
            UNIQUE(tenant_id,message_id),
            FOREIGN KEY(tenant_id,plan_id) REFERENCES pec_local_send_plans(tenant_id,id))""",
        "CREATE INDEX IF NOT EXISTS pec_local_send_case_idx "
        "ON pec_local_send_plans(tenant_id,fascicolo_id,published_at,id)",
    )
    for statement in statements:
        conn.execute(statement)
    conn.execute("INSERT INTO pec_local_send_schema(singleton,version) VALUES(1,?) "
                 "ON CONFLICT(singleton) DO NOTHING", (VERSION,))
    require_prepared(conn, postgres=postgres)
