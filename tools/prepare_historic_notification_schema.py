"""Prepara il registro delle prove PEC storiche, dopo backup core verificato.

Esecuzione esplicita del deploy; nessun bootstrap dell'applicazione, invio PEC,
lettura degli originali o schema creato da una consultazione.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

PREPARATION = "notifiche-storiche-2026-12-09-v1"
REQUIRED_TABLES = frozenset({
    "notification_events", "evidence_documents", "procedure_audit_log",
    "notification_cases", "notification_recipients", "notification_messages",
    "notification_receipts", "notification_relata", "notification_proof_bundles",
    "notification_evidence_links", "conformity_attestations",
    "notification_historic_checks",
})


def schema_prepared(core):
    """SELECT sul backend effettivo; un guasto SQL non equivale a schema assente."""
    postgres = getattr(core, "backend_kind", "") == "postgresql"
    query = ("SELECT table_name FROM information_schema.tables WHERE table_schema=current_schema()"
             if postgres else "SELECT name FROM sqlite_master WHERE type='table'")
    return REQUIRED_TABLES <= {row[0] for row in core.conn.execute(query)}


def prepare_historic_notification_schema(core, destination):
    """La copia coerente verificata precede ogni prima installazione dello schema."""
    from pct.registro_notifiche_storiche import assicura_schema, concludi_transazione
    from scripts.query_index_backup import verified_backup

    if schema_prepared(core):
        return {"prepared": True, "migrated": False, "preparation": PREPARATION}
    snapshot, fingerprint = verified_backup(core, Path(destination) / PREPARATION)
    if not snapshot or not fingerprint:
        raise RuntimeError("Backup core non attestato: registro storico non preparato.")
    try:
        assicura_schema(core.conn)
        if not schema_prepared(core):
            raise RuntimeError("Schema delle prove PEC storiche incompleto.")
        concludi_transazione(core.conn)
    except Exception:
        concludi_transazione(core.conn, annulla=True)
        raise
    return {"prepared": True, "migrated": True, "preparation": PREPARATION,
            "backup_verified": True, "backup_sha256": fingerprint}


def _open_existing_core(studio, paths):
    from pct.postgres_runtime_support import database_config_to_dsn
    from pct.storage import StudioDB
    from pct.storage_postgres import PostgresStudioDB
    from pct.tenant import DbMode
    from web.services.storage_runtime import resolve_storage_runtime

    profile = resolve_storage_runtime(anchor_path=paths["FASCICOLI_DB"], tenant=studio)
    if profile.uses_sqlite:
        if not Path(profile.studio_db_path).is_file():
            return None, "database_non_provisionato"
        return StudioDB(profile.studio_db_path, initialize_schema=False), ""
    if profile.effective_mode == DbMode.POSTGRESQL:
        return PostgresStudioDB(database_config_to_dsn(studio.database), initialize_schema=False), ""
    return None, "archivio_non_sql"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-registry", required=True)
    parser.add_argument("--backup-dir", required=True, type=Path)
    args = parser.parse_args()
    from pct.tenant import GestioneTenant

    registry = GestioneTenant(registry_path=str(Path(args.tenant_registry).resolve(strict=True)))
    for studio in registry.lista():
        paths = registry.percorsi_dati(studio.slug, reconcile_aliases=False, ensure_baseline=False)
        core, excluded = _open_existing_core(studio, paths)
        if core is None:
            print(json.dumps({"status": excluded, "prepared": False}), flush=True)
            continue
        try:
            report = prepare_historic_notification_schema(core, args.backup_dir / studio.slug)
            print(json.dumps({"status": "prove_pec_storiche_preparate", **report}), flush=True)
        finally:
            core.chiudi()


if __name__ == "__main__":
    main()
