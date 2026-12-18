from __future__ import annotations

import json
import sqlite3
import pytest
from contextlib import closing
from pathlib import Path

from deploy.hetzner.backup_structured import create_structured_backup


def _create_database(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    try:
        connection.execute("CREATE TABLE records (value TEXT NOT NULL)")
        connection.execute("INSERT INTO records(value) VALUES (?)", (value,))
        connection.commit()
    finally:
        connection.close()


def test_structured_backup_is_consistent_and_rotates_to_one_copy(tmp_path: Path) -> None:
    source_root = tmp_path / "tenants"
    backup_dir = tmp_path / "backups"
    _create_database(source_root / "studio-a" / "studio.db", "prima")
    _create_database(source_root / "studio-b" / "studio.db", "seconda")
    backup_dir.mkdir()
    legacy = backup_dir / "studio-legale-prova-studio-20260801-1200.db"
    legacy.write_bytes(b"vecchio")
    legacy.with_suffix(".db.sha256").write_text("vecchio", encoding="utf-8")

    first = create_structured_backup(
        source_root=source_root,
        backup_dir=backup_dir,
        retention_count=1,
        min_free_gib=0,
        prune_legacy_single_db=True,
    )
    assert first["ok"] is True
    assert first["source_of_truth"] == "sqlite"
    assert first["database_count"] == 2
    assert not legacy.exists()
    assert not legacy.with_suffix(".db.sha256").exists()

    snapshots = sorted(backup_dir.glob("iusentra-structured-*"))
    assert len(snapshots) == 1
    manifest = json.loads((snapshots[0] / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["source_of_truth"] == "sqlite"
    assert manifest["scope"] == "tenant_studio_databases"
    assert manifest["database_count"] == 2
    assert manifest["backup_bytes"] == sum(entry["backup_bytes"] for entry in manifest["entries"])
    assert manifest["retention_count"] == 1
    assert {entry["tenant_id"] for entry in manifest["entries"]} == {"studio-a", "studio-b"}
    assert {entry["quick_check"] for entry in manifest["entries"]} == {"ok"}

    with closing(sqlite3.connect(snapshots[0] / "studio-a" / "studio.db")) as connection:
        assert connection.execute("SELECT value FROM records").fetchone()[0] == "prima"

    with closing(sqlite3.connect(source_root / "studio-a" / "studio.db")) as connection:
        connection.execute("INSERT INTO records(value) VALUES ('aggiornata')")
        connection.commit()

    second = create_structured_backup(
        source_root=source_root,
        backup_dir=backup_dir,
        retention_count=1,
        min_free_gib=0,
    )
    assert second["ok"] is True
    snapshots = sorted(backup_dir.glob("iusentra-structured-*"))
    assert len(snapshots) == 1
    with closing(sqlite3.connect(snapshots[0] / "studio-a" / "studio.db")) as connection:
        values = [row[0] for row in connection.execute("SELECT value FROM records ORDER BY rowid")]
    assert values == ["prima", "aggiornata"]


def test_structured_backup_rejects_empty_tenant_root(tmp_path: Path) -> None:
    source_root = tmp_path / "tenants"
    backup_dir = tmp_path / "backups"
    source_root.mkdir()

    try:
        create_structured_backup(
            source_root=source_root,
            backup_dir=backup_dir,
            min_free_gib=0,
        )
    except RuntimeError as exc:
        assert "Nessun database tenant studio.db" in str(exc)
    else:
        raise AssertionError("Il backup senza database tenant doveva fallire chiuso")


def test_structured_backup_failure_preserves_last_valid_snapshot(tmp_path: Path) -> None:
    source_root = tmp_path / "tenants"
    backup_dir = tmp_path / "backups"
    database = source_root / "studio-a" / "studio.db"
    _create_database(database, "valida")

    create_structured_backup(
        source_root=source_root,
        backup_dir=backup_dir,
        retention_count=1,
        min_free_gib=0,
    )
    previous = next(backup_dir.glob("iusentra-structured-*"))
    database.write_bytes(b"database non valido")

    try:
        create_structured_backup(
            source_root=source_root,
            backup_dir=backup_dir,
            retention_count=1,
            min_free_gib=0,
        )
    except sqlite3.DatabaseError:
        pass
    else:
        raise AssertionError("Il backup corrotto doveva fallire chiuso")

    assert previous.is_dir()
    assert list(backup_dir.glob("iusentra-structured-*")) == [previous]
    assert not list(backup_dir.glob(".iusentra-structured-*"))


def test_deploy_workflow_runs_structured_backup_on_push() -> None:
    workflow = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "deploy-hetzner.yml").read_text(
        encoding="utf-8"
    )

    assert "default: false" in workflow
    no_backup_line = next(line for line in workflow.splitlines() if "NO_BACKUP_REQUESTED:" in line)
    assert "github.event_name == 'push'" not in no_backup_line
    assert "inputs.skip_backup" in no_backup_line
    assert "[no-backup]" in no_backup_line
    assert "deploy/hetzner/backup_structured.py" in workflow
    assert "deploy/hetzner/build_backup_runner.py" in workflow
    assert "timeout --kill-after=60 3660 python3" in workflow
    assert "--recover-interrupted" in workflow and "sha256sum -c -" in workflow
    assert "--retention-count 1" in workflow
    assert "--prune-legacy-single-db" in workflow


def test_rotation_preserves_supplemental_evidence_and_its_hashes(tmp_path):
    import hashlib

    source = tmp_path / "tenants"
    backups = tmp_path / "backups"
    _create_database(source / "studio-a" / "studio.db", "dato")
    first = Path(create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)["snapshot"])
    extra = first / "supplemental-technical"
    extra.mkdir()
    (extra / "technical.tar.zst").write_bytes(b"prova originale compressa")
    (extra / "manifest.json").write_text('{"sha":"originale"}', encoding="utf-8")
    second = Path(create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)["snapshot"])
    assert not first.exists()
    preserved = list((second / "supplemental-technical").rglob("technical.tar.zst"))
    assert len(preserved) == 1 and preserved[0].read_bytes() == b"prova originale compressa"
    manifest = json.loads((second / "manifest.json").read_text())
    evidence = manifest["supplemental_technical"]
    assert evidence["files"] == 2
    index = second / evidence["index"]
    assert hashlib.sha256(index.read_bytes()).hexdigest() == evidence["index_sha256"]
    for row in json.loads(index.read_text())["files"]:
        assert hashlib.sha256((second / row["stored"]).read_bytes()).hexdigest() == row["sha256"]
    third = Path(create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)["snapshot"])
    assert len(list(backups.glob("iusentra-structured-*"))) == 1
    assert [p.read_bytes() for p in (third / "supplemental-technical").rglob("technical.tar.zst")] == [
        b"prova originale compressa"
    ]


def test_corrupt_technical_copy_stops_retention(tmp_path, monkeypatch):
    import deploy.hetzner.backup_structured as module

    source = tmp_path / "tenants"
    backups = tmp_path / "backups"
    _create_database(source / "studio-a" / "studio.db", "dato")
    first = Path(create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)["snapshot"])
    extra = first / "supplemental-technical"
    extra.mkdir()
    file = extra / "audit.json"
    file.write_text("originale")
    monkeypatch.setattr(
        module, "_copy_technical_file", lambda source, destination: Path(destination).write_text("corrotto")
    )

    with pytest.raises(RuntimeError, match="non verificata"):
        create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)
    assert first.exists() and file.read_text() == "originale"
    assert list(backups.glob("iusentra-structured-*")) == [first]


def test_new_evidence_during_backup_stops_retention(tmp_path, monkeypatch):
    import deploy.hetzner.backup_structured as module

    source = tmp_path / "tenants"
    backups = tmp_path / "backups"
    _create_database(source / "studio-a" / "studio.db", "dato")
    first = Path(create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)["snapshot"])
    extra = first / "supplemental-technical"
    extra.mkdir()
    (extra / "audit.json").write_text("originale")
    original = module._backup_sqlite

    def changed(*args):
        result = original(*args)
        (extra / "arrivato-dopo.json").write_text("nuova prova")
        return result

    monkeypatch.setattr(module, "_backup_sqlite", changed)
    with pytest.raises(RuntimeError, match="Contenuti tecnici cambiati"):
        create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)
    assert first.exists() and (extra / "arrivato-dopo.json").exists()


def test_retention_never_deletes_new_snapshot_for_old_future_mtime(tmp_path):
    import os
    import time

    source = tmp_path / "tenants"
    backups = tmp_path / "backups"
    _create_database(source / "studio-a" / "studio.db", "dato")
    first = Path(create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)["snapshot"])
    os.utime(first, (time.time() + 86400, time.time() + 86400))
    second = Path(create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)["snapshot"])
    assert second.exists() and not first.exists()


def test_maintenance_lock_stops_a_second_backup(tmp_path):
    from deploy.hetzner.backup_structured import _maintenance_lock

    source = tmp_path / "tenants"
    backups = tmp_path / "backups"
    backups.mkdir()
    _create_database(source / "studio-a" / "studio.db", "dato")
    with _maintenance_lock(backups):
        with pytest.raises(RuntimeError, match="già in corso"):
            create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)
    assert not list(backups.glob("iusentra-structured-*"))


def test_space_budget_includes_technical_evidence(tmp_path, monkeypatch):
    import shutil
    import deploy.hetzner.backup_structured as module

    source = tmp_path / "tenants"
    backups = tmp_path / "backups"
    _create_database(source / "studio-a" / "studio.db", "dato")
    first = Path(create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)["snapshot"])
    extra = first / "supplemental-technical"
    extra.mkdir()
    (extra / "audit.bin").write_bytes(b"a" * 4096)
    available = (source / "studio-a" / "studio.db").stat().st_size + 4095
    monkeypatch.setattr(module.shutil, "disk_usage", lambda _: shutil._ntuple_diskusage(available, 0, available))
    with pytest.raises(RuntimeError, match="Spazio insufficiente"):
        create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)
    assert first.exists() and (extra / "audit.bin").read_bytes() == b"a" * 4096


def _recovery_fixture(tmp_path):
    import hashlib
    import tempfile
    from datetime import datetime, timedelta, timezone
    from deploy.hetzner import backup_structured as module

    start = datetime.now(timezone.utc) - timedelta(seconds=1)
    source, backups = tmp_path / "tenants", tmp_path / "backups"
    for name in ("private-studio-a", "private-studio-b"):
        _create_database(source / name / "studio.db", "prima")
    first = Path(create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)["snapshot"])
    extra = first / "supplemental-technical"
    extra.mkdir()
    (extra / "originale.tar").write_bytes(b"originale tecnico immutabile" * 1000)
    (extra / "audit.json").write_bytes(b"prova tecnica integra")
    baseline = Path(create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)["snapshot"])
    staging = Path(tempfile.mkdtemp(prefix=".iusentra-structured-", dir=backups))
    for database in sorted(source.glob("*/studio.db")):
        module._backup_sqlite(database, staging / database.parent.name / "studio.db")
    technical = module._technical_evidence([baseline])
    for number, original in enumerate(technical[:2]):
        digest = hashlib.sha256(original.read_bytes()).hexdigest()
        target = staging / "supplemental-technical/objects" / digest / original.name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(original.read_bytes() if number == 0 else original.read_bytes()[:3])
    copies = list(staging.glob("*/studio.db"))
    technical_copies = [p for p in (staging / "supplemental-technical").rglob("*") if p.is_file()]
    scope = {"run_id": "12345", "attempt": 1, "started_at": start.isoformat(),
             "stopped_at": (datetime.now(timezone.utc) + timedelta(seconds=60)).isoformat(),
             "database_count": len(copies), "database_bytes": sum(p.stat().st_size for p in copies),
             "technical_files": len(technical_copies),
             "technical_bytes": sum(p.stat().st_size for p in technical_copies)}
    return module, source, backups, baseline, staging, scope


def _recover(fixture):
    from deploy.hetzner.backup_recovery import recover_structured_backup
    module, source, backups, _, _, scope = fixture
    with module._maintenance_lock(backups):
        return recover_structured_backup(module, source_root=source, backup_dir=backups,
            retention_count=1, min_free_gib=0, prune_legacy_single_db=False, scope=scope)


def test_recovery_verifies_existing_copies_without_reopening_original_sql(tmp_path, monkeypatch):
    fixture = _recovery_fixture(tmp_path)
    module, source, backups, baseline, staging, scope = fixture
    original_connect = sqlite3.connect
    def scoped_connect(path, *args, **kwargs):
        assert str(source) not in str(path), "Il recupero non rilegge i database originali"
        return original_connect(path, *args, **kwargs)
    monkeypatch.setattr(sqlite3, "connect", scoped_connect)
    monkeypatch.setattr(module, "_backup_sqlite", lambda *a: (_ for _ in ()).throw(AssertionError("ricopia SQL")))
    outcome = _recover(fixture)
    final = Path(outcome["snapshot"])
    assert outcome["recovered"] and outcome["original_started_at"] == scope["started_at"]
    assert final.exists() and not staging.exists() and not baseline.exists()
    manifest = json.loads((final / "manifest.json").read_text())
    assert manifest["created_at"] == scope["started_at"] and manifest["completed_at"] != manifest["created_at"]
    assert list(backups.glob("iusentra-structured-*")) == [final]
    assert next((final / "supplemental-technical").rglob("originale.tar")).read_bytes() == b"originale tecnico immutabile" * 1000


def test_recovery_then_fresh_backup_contains_latest_data_and_preserves_time_audit(tmp_path):
    fixture = _recovery_fixture(tmp_path)
    _, source, backups, baseline, _, scope = fixture
    with closing(sqlite3.connect(source / "private-studio-a/studio.db")) as conn:
        conn.execute("INSERT INTO records VALUES ('dopo il tentativo interrotto')")
        conn.commit()
    result = create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0,
                                     recover_interrupted=True, recovery_scope=scope)
    final = Path(result["snapshot"])
    manifest = json.loads((final / "manifest.json").read_text())
    assert manifest["verified_recovery_before_fresh_backup"]["original_started_at"] == scope["started_at"]
    assert result["recovery"]["manifest_sha256"]
    with closing(sqlite3.connect(final / "private-studio-a/studio.db")) as conn:
        assert len(conn.execute("SELECT value FROM records").fetchall()) == 2
    assert not baseline.exists() and len(list(backups.glob("iusentra-structured-*"))) == 1


def test_recovery_keeps_last_copy_when_following_fresh_backup_fails(tmp_path, monkeypatch):
    fixture = _recovery_fixture(tmp_path)
    module, source, backups, _, _, scope = fixture
    monkeypatch.setattr(module, "_backup_sqlite", lambda *a: (_ for _ in ()).throw(RuntimeError("nuova copia fallita")))
    with pytest.raises(RuntimeError, match="nuova copia fallita"):
        create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0,
                                 recover_interrupted=True, recovery_scope=scope)
    remaining = list(backups.glob("iusentra-structured-*"))
    assert len(remaining) == 1
    assert json.loads((remaining[0] / "manifest.json").read_text())["recovered_from_attempt"] == scope


def test_recovery_rejects_ambiguous_or_foreign_staging_without_removal(tmp_path):
    import shutil
    from deploy.hetzner.backup_recovery import BackupRecoveryError
    fixture = _recovery_fixture(tmp_path)
    _, _, backups, baseline, staging, _ = fixture
    twin = backups / ".iusentra-structured-ambiguous"
    shutil.copytree(staging, twin)
    with pytest.raises(BackupRecoveryError, match="ambiguous"):
        _recover(fixture)
    assert baseline.exists() and staging.exists() and twin.exists()
    shutil.rmtree(twin)
    (staging / "estraneo.txt").write_text("non eliminare")
    with pytest.raises(BackupRecoveryError, match="unexpected_file"):
        _recover(fixture)
    assert (staging / "estraneo.txt").read_text() == "non eliminare" and baseline.exists()


def test_recovery_rejects_symlink_and_wrong_attempt_time(tmp_path):
    from deploy.hetzner.backup_recovery import BackupRecoveryError
    fixture = _recovery_fixture(tmp_path)
    _, _, _, baseline, staging, scope = fixture
    (staging / "link").symlink_to(baseline, target_is_directory=True)
    with pytest.raises(BackupRecoveryError, match="symlink"):
        _recover(fixture)
    (staging / "link").unlink()
    scope["stopped_at"] = "2000-01-01T00:00:00+00:00"
    assert _recover(fixture) is None
    assert staging.exists() and baseline.exists()


def test_recovery_source_hash_and_space_guards_preserve_baseline(tmp_path, monkeypatch):
    import shutil
    from deploy.hetzner.backup_recovery import BackupRecoveryError
    fixture = _recovery_fixture(tmp_path)
    module, _, _, baseline, staging, _ = fixture
    with monkeypatch.context() as patch:
        patch.setattr(module.shutil, "disk_usage", lambda _: shutil._ntuple_diskusage(0, 0, 0))
        with pytest.raises(BackupRecoveryError, match="capacity"):
            _recover(fixture)
    assert staging.exists() and baseline.exists()
    original = next((baseline / "supplemental-technical/objects").rglob("originale.tar"))
    original.write_bytes(b"contenuto diverso")
    with pytest.raises(BackupRecoveryError, match="hash_mismatch"):
        _recover(fixture)
    assert staging.exists() and baseline.exists()


def test_sigterm_cleans_only_its_own_uncommitted_staging(tmp_path, monkeypatch):
    import signal
    from deploy.hetzner import backup_runtime, backup_structured as module
    source, backups = tmp_path / "tenants", tmp_path / "backups"
    _create_database(source / "private-studio/studio.db", "origine")
    first = Path(create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)["snapshot"])
    extra = first / "supplemental-technical"
    extra.mkdir()
    (extra / "keep").write_text("prova da conservare")
    foreign = backups / ".iusentra-structured-unattributed"
    foreign.mkdir()
    (foreign / "keep").write_text("non toccare")
    monkeypatch.setattr(module, "_copy_technical_file", lambda *a: signal.raise_signal(signal.SIGTERM))
    with backup_runtime.operation(), pytest.raises(backup_runtime.BackupInterrupted, match="terminated"):
        create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)
    assert first.exists() and (extra / "keep").read_text() == "prova da conservare"
    assert list(backups.glob(".iusentra-structured-*")) == [foreign]


def test_backup_runner_is_autonomous_and_reports_only_aggregated_progress(tmp_path):
    import subprocess
    import sys
    from deploy.hetzner.build_backup_runner import build_runner
    source, backups = tmp_path / "tenants", tmp_path / "backups"
    _create_database(source / "PRIVATE-STUDIO-SYNTHETIC/studio.db", "origine")
    runner = tmp_path / "backup.pyz"
    build_runner(runner)
    result = subprocess.run([sys.executable, str(runner), "--source-root", str(source),
        "--backup-dir", str(backups), "--min-free-gib", "0", "--attempt-id", "123:1"],
        cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["ok"]
    assert "IUSENTRA_BACKUP_PROGRESS_JSON=" in result.stderr
    assert "PRIVATE-STUDIO-SYNTHETIC" not in result.stderr and "origine" not in result.stderr


def test_backup_budget_scales_to_observed_thirty_gigabytes_without_dropping_checks():
    from deploy.hetzner.backup_runtime import estimate_budget
    assert 900 < estimate_budget(15184195584, 14343724219) < 1200
    assert estimate_budget(4096, 0) == 600


def test_recovery_rejects_nonprivate_staging_owner_scope(tmp_path):
    from deploy.hetzner.backup_recovery import BackupRecoveryError
    fixture = _recovery_fixture(tmp_path)
    _, _, _, baseline, staging, _ = fixture
    staging.chmod(0o755)
    with pytest.raises(BackupRecoveryError, match="owner_or_mode"):
        _recover(fixture)
    assert baseline.exists() and staging.exists()


def test_budget_abort_keeps_baseline_and_removes_only_current_attempt(tmp_path, monkeypatch):
    import time
    from deploy.hetzner import backup_runtime, backup_structured as module
    source, backups = tmp_path / "tenants", tmp_path / "backups"
    _create_database(source / "studio-a/studio.db", "dato")
    baseline = Path(create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)["snapshot"])
    native = module._backup_sqlite
    with backup_runtime.operation() as state:
        def overdue(*args):
            state["deadline"] = time.monotonic() - 1
            return native(*args)
        monkeypatch.setattr(module, "_backup_sqlite", overdue)
        with pytest.raises(backup_runtime.BackupInterrupted, match="budget_exhausted"):
            create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)
    assert baseline.exists() and list(backups.glob("iusentra-structured-*")) == [baseline]
    assert not list(backups.glob(".iusentra-structured-*"))


def test_recovery_retention_resumes_after_crash_with_partially_removed_old_copy(tmp_path, monkeypatch):
    fixture = _recovery_fixture(tmp_path)
    module, source, backups, _, _, scope = fixture
    native = module.shutil.rmtree
    def interrupted(path, *args, **kwargs):
        if Path(path).name.startswith(".iusentra-retired-"):
            next(Path(path).glob("*/studio.db")).unlink()
            raise RuntimeError("interruzione durante retention")
        return native(path, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(module.shutil, "rmtree", interrupted)
        with pytest.raises(RuntimeError, match="interruzione"):
            create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0,
                                     recover_interrupted=True, recovery_scope=scope)
    assert len(list(backups.glob(".iusentra-retired-*"))) == 1
    result = create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0,
                                     recover_interrupted=True, recovery_scope=scope)
    manifest = json.loads((Path(result["snapshot"]) / "manifest.json").read_text())
    assert manifest["resumed_publications_before_fresh_backup"][0]["recovered_from_attempt"] == scope
    assert not list(backups.glob(".iusentra-retired-*"))
    assert len(list(backups.glob("iusentra-structured-*"))) == 1
