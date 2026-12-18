"""Un solo backup core fresco per la preparazione DocumentAI e delle prove PEC."""
from __future__ import annotations

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import uuid

from pct.document_intelligence.repository import DocumentAIRepository, DocumentAISchemaNotPrepared
from tools.prepare_historic_notification_schema import _open_existing_core, schema_prepared

PREPARATION = "core-letture-prove-2026-12-09-v1"


def document_ai_prepared(core, anchor):
    try:
        DocumentAIRepository.from_fascicoli_db(anchor, structured_db=core, initialize_schema=False)
    except DocumentAISchemaNotPrepared:
        return False
    return True


def _verify_sqlite_backup(snapshot):
    """Preserva l'integrity_check completo richiesto dalla preparazione DocumentAI."""
    uri = Path(snapshot).resolve().as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as copy:
        results = [str(row[0]) for row in copy.execute("PRAGMA integrity_check")]
    if results != ["ok"]:
        raise RuntimeError("Backup core non integro: nessuna preparazione eseguita.")


def prepare_core_reading_schemas(core, anchor, destination):
    from pct.registro_notifiche_storiche import assicura_schema, concludi_transazione
    from scripts.query_index_backup import verified_backup

    document_ready = document_ai_prepared(core, anchor)
    historic_ready = schema_prepared(core)
    if document_ready and historic_ready:
        return {"prepared": True, "migrated": False, "backup_required": False,
                "document_ai_changed": False, "historic_changed": False}
    # Ogni tentativo ha un nuovo percorso: nessun manifest di un rilascio precedente.
    backup_dir = Path(destination) / PREPARATION / uuid.uuid4().hex
    snapshot, fingerprint = verified_backup(core, backup_dir)
    if not snapshot or not fingerprint:
        raise RuntimeError("Backup core non attestato: nessuna preparazione eseguita.")
    if getattr(core, "backend_kind", "") != "postgresql":
        _verify_sqlite_backup(snapshot)
    try:
        if not document_ready:
            # Identico writer del preparatore nativo, con backup già attestato.
            DocumentAIRepository.from_fascicoli_db(anchor, structured_db=core)
        if not historic_ready:
            assicura_schema(core.conn)
        if not document_ai_prepared(core, anchor) or not schema_prepared(core):
            raise RuntimeError("Preparazione core incompleta: worker non avviati.")
        concludi_transazione(core.conn)
    except Exception:
        concludi_transazione(core.conn, annulla=True)
        raise
    return {"prepared": True, "migrated": True, "backup_required": True,
            "backup_verified": True, "backup_sha256": fingerprint,
            "document_ai_changed": not document_ready, "historic_changed": not historic_ready}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-registry", required=True)
    parser.add_argument("--backup-dir", type=Path, required=True)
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
            result = prepare_core_reading_schemas(core, paths["FASCICOLI_DB"],
                                                 args.backup_dir / studio.slug)
            print(json.dumps({"status": "schemi_core_letture_preparati", **result}), flush=True)
        finally:
            core.chiudi()


if __name__ == "__main__":
    main()
