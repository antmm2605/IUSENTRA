"""Provisioning esplicito degli originali PEC, solo dopo un backup nativo verificato."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

from pct.pec_notification_presidio.local_send_schema import (
    VERSION, SnapshotSchemaNotPrepared, install, require_prepared,
)


def prepare_local_pec_snapshots(repository, destination):
    """Non apre fonti documentali. Il repository è il verticale PEC del tenant."""
    from scripts.query_index_backup import verified_backup
    from pct.pec_notification_presidio.repository import NotificationPresidioRepository

    postgres = repository.backend_kind == "postgresql"
    if not postgres and not repository.db_path.exists():
        fresh = _prepare_new_store(repository)
        if fresh is not None:
            return fresh
    with repository.connection() as conn:
        try:
            require_prepared(conn, postgres=postgres)
        except SnapshotSchemaNotPrepared:
            pass
        else:
            return {"schema_version": VERSION, "prepared": True, "migrated": False}
        adapter = SimpleNamespace(conn=conn, db_path=repository.db_path,
                                  backend_kind=repository.backend_kind,
                                  dsn=repository.postgres_dsn)
        backup_dir = Path(destination) / f"pec-local-send-snapshots-v{VERSION}"
        snapshot, backup_sha256 = verified_backup(adapter, backup_dir)
    writer = NotificationPresidioRepository(
        repository.db_path, tenant_id=repository.tenant_id,
        postgres_dsn=repository.postgres_dsn)
    try:
        with writer.connection() as conn:
            if not postgres:
                conn.execute("BEGIN IMMEDIATE")
            install(conn, postgres=postgres)
    finally:
        writer.close()
    return {"schema_version": VERSION, "prepared": True, "migrated": True,
            "backup_sha256": backup_sha256, "backup_verified": bool(snapshot)}


def _prepare_new_store(repository):
    """Nuovo verticale mai esistito: nessun archivio da migrare o originale da leggere."""
    from pct.pec_notification_presidio.repository import NotificationPresidioRepository
    path = Path(repository.db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600)
    except FileExistsError:
        return None  # Un writer concorrente lo ha creato: il chiamante esegue il backup.
    os.close(descriptor)
    writer = NotificationPresidioRepository(path, tenant_id=repository.tenant_id)
    try:
        with writer.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            install(conn)
    finally:
        writer.close()
    return {"schema_version": VERSION, "prepared": True, "migrated": False,
            "new_store": True, "backup_required": False, "backup_verified": False}


def prepare_current_local_pec_snapshots(destination):
    """Raccordo per il preparatore dei tenant: percorsi nativi, nessun app bootstrap."""
    from web.services.notification_presidia_runtime import build_notification_presidio_repository
    repository = build_notification_presidio_repository(read_only=True)
    try:
        return prepare_local_pec_snapshots(repository, destination)
    finally:
        repository.close()
