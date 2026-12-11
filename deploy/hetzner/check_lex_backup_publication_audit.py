#!/usr/bin/env python3
"""Prove scope, redaction, no metadata writes, and safe busy refusal."""
import hashlib
import json
from pathlib import Path
import tempfile
import subprocess
import sys
import fcntl

script = Path(__file__).with_name("lex_backup_publication_audit.py")
with tempfile.TemporaryDirectory(dir="/tmp") as name:
    root = Path(name)
    source = root / "data/tenants"
    source.mkdir(parents=True)
    (root / "deploy.lock").touch()
    backup = root / "backups"
    backup.mkdir()
    lock = backup / ".iusentra-backup-maintenance.lock"
    lock.touch()
    shot = backup / "iusentra-structured-fixture"
    (shot / "fictional").mkdir(parents=True)
    (shot / "fictional/studio.db").write_bytes(b"fixture database not to be opened")
    unregistered = shot / "fictional/studio.db-wal"
    unregistered.write_bytes(b"fictional payload")
    tech = shot / "supplemental-technical"
    tech.mkdir()
    index = tech / "index.json"
    index.write_text(json.dumps({"files": [{"stored":"supplemental-technical/entry"}]}))
    (tech / "entry").touch()
    (tech / "unexpected-confidential-name").touch()
    manifest = shot / "manifest.json"
    manifest.write_text(json.dumps({"entries":[{"tenant_id":"fictional","destination":"studio.db"}],
        "database_count":1,"publication":{"source_root_sha256":hashlib.sha256(str(source).encode()).hexdigest(),
        "publication_id":"synthetic","snapshots":[]},"supplemental_technical":{
        "index":"supplemental-technical/index.json","index_sha256":hashlib.sha256(index.read_bytes()).hexdigest()}}))
    def run():
        return subprocess.run([sys.executable,str(script),"--fixture",str(root)], capture_output=True,text=True)
    fixtures = {p: (p.stat().st_ino,p.stat().st_mtime_ns,p.stat().st_size) for p in root.rglob("*")}
    result = run()
    assert result.returncode == 0, result.stdout
    report = json.loads(result.stdout.split(" ",1)[1])
    assert report == {"extra_bytes":17,"extra_sidecar_wal":1,"extra_unindexed_supplemental":1,
                      "missing_required":0,"planned_retirements":0,"unfinished_publications":1}, report
    assert "fictional" not in result.stdout and "confidential" not in result.stdout
    assert all(value == (p.stat().st_ino,p.stat().st_mtime_ns,p.stat().st_size) for p,value in fixtures.items())
    with lock.open("rb") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert run().returncode != 0
    (tech / "unexpected-confidential-name").unlink()
    unregistered.write_bytes(b"fixture nonempty WAL")
    shm = shot / "fictional/studio.db-shm"
    shm.write_bytes(bytes(32768))
    data = json.loads(manifest.read_text())
    data["publication"]["snapshots"] = [{"name": "fixture"}]
    manifest.write_text(json.dumps(data))
    result = run()
    assert result.returncode == 0 and '"companion_pair": 1' in result.stdout
    assert "wal_zero_and_shm_32k" not in result.stdout
    unregistered.write_bytes(b"")
    result = run()
    assert result.returncode == 0 and '"wal_zero_and_shm_32k": 1' in result.stdout
    (shot / "bad-link").symlink_to(unregistered)
    result = run()
    assert result.returncode != 0 and "bad-link" not in result.stdout
print("LEX_BACKUP_AUDIT_FIXTURE_OK")

from unittest import mock
import os
from lex_backup_publication_audit import move_empty_pair

for fail in (True, False):
    with tempfile.TemporaryDirectory(dir="/tmp") as name:
        root = Path(name)
        snapshot = root / "iusentra-structured-fixture-restore"
        dbdir = snapshot / "fictional"
        dbdir.mkdir(parents=True)
        wal = dbdir / "studio.db-wal"
        shm = dbdir / "studio.db-shm"
        primary = dbdir / "studio.db"
        primary.write_bytes(b"fixture database")
        wal.touch()
        shm.write_bytes(bytes(32768))
        identities = [p.stat().st_ino for p in (wal, shm)]
        fsync = os.fsync
        fired = False
        def once_after_move(fd):
            global fired
            if fail and not fired and not wal.exists() and not shm.exists():
                fired = True
                raise OSError("fixture forced sync failure")
            return fsync(fd)
        moved = False
        try:
            with mock.patch("os.fsync", once_after_move):
                move_empty_pair(root, snapshot, ["fictional/studio.db-wal", "fictional/studio.db-shm"])
            moved = True
        except OSError:
            assert fail and fired
        assert moved != fail
        assert primary.read_bytes() == b"fixture database"
        (hold,) = tuple(root.glob(".iusentra-backup-companions-*"))
        assert (hold / "journal.json").is_file()
        if fail:
            assert [p.stat().st_ino for p in (wal, shm)] == identities
        else:
            assert not wal.exists() and not shm.exists()
            assert [(hold/p.name).stat().st_ino for p in (wal, shm)] == identities
            assert [(hold/p.name).stat().st_size for p in (wal, shm)] == [0,32768]
print("LEX_EMPTY_COMPANIONS_QUARANTINE_FIXTURE_AND_ROLLBACK_OK")
