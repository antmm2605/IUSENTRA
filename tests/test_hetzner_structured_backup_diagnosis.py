"""Il diagnostico non legge i byte degli archivi e non attribuisce processi generici."""
from __future__ import annotations

import json
import os
from pathlib import Path

from deploy.hetzner.diagnose_structured_backup import diagnose, _lock_state


def test_metadata_only_reports_staging_and_exact_backup_process(tmp_path):
    sources = tmp_path / "tenants"
    backups = tmp_path / "backups"
    proc = tmp_path / "proc"
    database = sources / "nome-studio-da-non-pubblicare" / "studio.db"
    database.parent.mkdir(parents=True)
    database.write_bytes(b"contenuto originale da non leggere")
    (Path(str(database) + "-wal")).write_bytes(b"wal")
    staging = backups / ".iusentra-structured-residual" / database.parent.name
    staging.mkdir(parents=True)
    copy = staging / "studio.db"
    copy.write_bytes(b"copia interrotta")
    proc.mkdir()
    (proc / "uptime").write_text("100.0 0.0")
    for pid, argv in ((101, ["/usr/bin/python3", "/tmp/iusentra-backup-structured.py"]),
                      (102, ["/usr/bin/python3", "/opt/other/backup_structured.py", "password=segreta"])):
        folder = proc / str(pid)
        folder.mkdir()
        (folder / "cmdline").write_bytes(b"\0".join(a.encode() for a in argv))
        fields = ["0"] * 50
        fields[0], fields[1] = "S", "1"
        fields[11], fields[12], fields[19] = "100", "10", str(10 * os.sysconf("SC_CLK_TCK"))
        (folder / "stat").write_text(f"{pid} (python3) " + " ".join(fields))
        (folder / "fd").mkdir()
        (folder / "fd" / "3").symlink_to(database)
        (folder / "fd" / "4").symlink_to(copy)
    before = database.stat()
    report = diagnose(sources, backups, proc, interval=0)
    assert report["diagnosis_completed"] and report["read_only"]
    assert report["before"]["snapshots"]["staging_count"] == 1
    rows = report["before"]["backup_processes"]["processes"]
    assert len(rows) == 1 and rows[0]["pid"] == 101
    assert rows[0]["source_descriptors"] == rows[0]["staging_descriptors"] == 1
    assert report["processes_signalled"] == report["files_created_or_removed"] == 0
    output = json.dumps(report)
    for secret in (database.parent.name, "contenuto originale", "password=segreta", str(sources)):
        assert secret not in output
    after = database.stat()
    assert (before.st_size, before.st_mtime_ns, before.st_atime_ns) == (
        after.st_size, after.st_mtime_ns, after.st_atime_ns)


def test_missing_lock_is_not_created_and_busy_lock_is_not_released(tmp_path):
    import fcntl
    assert _lock_state(tmp_path) == "absent"
    assert not list(tmp_path.iterdir())
    lock = tmp_path / ".iusentra-backup-maintenance.lock"
    lock.write_bytes(b"")
    with lock.open("rb") as owner:
        fcntl.flock(owner.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert _lock_state(tmp_path) == "held"
        assert _lock_state(tmp_path) == "held"
        fcntl.flock(owner.fileno(), fcntl.LOCK_UN)
    assert _lock_state(tmp_path) == "available"
