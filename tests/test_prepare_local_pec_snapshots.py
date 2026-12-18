"""La migrazione esplicita non tocca i byte originari e precede il runtime."""
from __future__ import annotations

import hashlib
import json

import pytest

from pct.pec_notification_presidio.repository import NotificationPresidioRepository
from pct.pec_notification_presidio.local_send_schema import SnapshotSchemaNotPrepared, require_prepared
from tools.prepare_local_pec_snapshots import prepare_local_pec_snapshots


def test_native_verified_backup_precedes_schema_and_retry_reuses_it(tmp_path):
    database = tmp_path / "pec.sqlite"
    native = NotificationPresidioRepository(database, tenant_id="studio-a")
    try:
        outcome = prepare_local_pec_snapshots(native, tmp_path / "backups")
        assert outcome["prepared"] and outcome["migrated"] and outcome["backup_verified"]
        backup_dir = tmp_path / "backups" / "pec-local-send-snapshots-v1"
        manifest = json.loads((backup_dir / "manifest.json").read_text())
        assert hashlib.sha256((backup_dir / "studio.db").read_bytes()).hexdigest() == manifest["backup"]["sha256"]
        assert outcome["backup_sha256"] == manifest["backup"]["sha256"]
        with native.connection() as conn:
            require_prepared(conn)
        assert prepare_local_pec_snapshots(native, tmp_path / "backups") == {
            "schema_version": 1, "prepared": True, "migrated": False,
        }
    finally:
        native.close()


def test_backup_failure_blocks_snapshot_schema(tmp_path, monkeypatch):
    native = NotificationPresidioRepository(tmp_path / "pec.sqlite", tenant_id="studio-a")
    def denied(*args, **kwargs):
        raise RuntimeError("backup sintetico fallito")
    monkeypatch.setattr("scripts.query_index_backup.verified_backup", denied)
    try:
        with pytest.raises(RuntimeError, match="backup sintetico fallito"):
            prepare_local_pec_snapshots(native, tmp_path / "backups")
        with native.connection() as conn:
            with pytest.raises(SnapshotSchemaNotPrepared):
                require_prepared(conn)
    finally:
        native.close()


def test_explicit_provisioning_can_create_a_never_existing_vertical(tmp_path, monkeypatch):
    path = tmp_path / "new-owner" / "pec.sqlite"
    native = NotificationPresidioRepository(path, tenant_id="studio-new", read_only=True)
    monkeypatch.setattr("scripts.query_index_backup.verified_backup",
                        lambda *a, **kw: pytest.fail("non esiste un archivio precedente da attestare"))
    assert not path.exists()
    outcome = prepare_local_pec_snapshots(native, tmp_path / "backups")
    assert outcome["new_store"] is True and outcome["backup_required"] is False
    assert outcome["backup_verified"] is False
    with native.connection() as conn:
        require_prepared(conn)
        assert conn.execute("SELECT COUNT(*) FROM pec_local_send_plans").fetchone()[0] == 0
    native.close()


def test_current_tenant_hook_uses_native_readonly_repository_before_migration(tmp_path, monkeypatch):
    from tools.prepare_local_pec_snapshots import prepare_current_local_pec_snapshots
    path = tmp_path / "pec.sqlite"
    original = NotificationPresidioRepository(path, tenant_id="studio-a")
    original.close()
    calls = []
    def native_factory(*, read_only):
        calls.append(read_only)
        return NotificationPresidioRepository(path, tenant_id="studio-a", read_only=read_only)
    monkeypatch.setattr("web.services.notification_presidia_runtime.build_notification_presidio_repository",
                        native_factory)
    outcome = prepare_current_local_pec_snapshots(tmp_path / "backups")
    assert calls == [True]
    assert outcome["migrated"] and outcome["backup_verified"]
