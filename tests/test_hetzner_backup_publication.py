"""Regressioni causali: nessuna rimozione di file estranei alla copia verificata."""
from pathlib import Path
import sqlite3

import pytest

from deploy.hetzner import backup_structured as backup
from deploy.hetzner.backup_publication import BackupPublicationError


def _baseline(tmp_path):
    source, backups = tmp_path / "tenants", tmp_path / "backups"
    database = source / "studio-a" / "studio.db"
    database.parent.mkdir(parents=True)
    connection = sqlite3.connect(database)
    try:
        connection.execute("CREATE TABLE prova (valore TEXT)")
        connection.execute("INSERT INTO prova VALUES ('dato sintetico')")
        connection.commit()
    finally:
        connection.close()
    result = backup.create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)
    return source, backups, Path(result["snapshot"])


def test_unregistered_file_outside_technical_archive_stops_retention(tmp_path):
    source, backups, baseline = _baseline(tmp_path)
    foreign = baseline / "diagnostica.sqlite"
    foreign.write_bytes(b"contenuto estraneo da preservare")
    with pytest.raises(BackupPublicationError, match="unregistered_file"):
        backup.create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)
    assert foreign.read_bytes() == b"contenuto estraneo da preservare"
    assert list(backups.glob("iusentra-structured-*")) == [baseline]
    assert not list(backups.glob(".iusentra-structured-*"))


def test_new_file_in_partially_retired_directory_is_preserved_on_resume(tmp_path, monkeypatch):
    source, backups, baseline = _baseline(tmp_path)
    native = backup.shutil.rmtree
    def interrupted(path, *args, **kwargs):
        if Path(path).name.startswith(".iusentra-retired-"):
            next(Path(path).glob("*/studio.db")).unlink()
            raise RuntimeError("crash sintetico durante retention")
        return native(path, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(backup.shutil, "rmtree", interrupted)
        with pytest.raises(RuntimeError, match="crash sintetico"):
            backup.create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)
    retired = next(backups.glob(".iusentra-retired-*"))
    assert not baseline.exists()
    foreign = retired / "aggiunto-dopo.sqlite"
    foreign.write_bytes(b"prova estranea")
    with pytest.raises(BackupPublicationError, match="inventory_changed"):
        backup.create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)
    assert foreign.read_bytes() == b"prova estranea"
    assert retired.exists() and len(list(backups.glob("iusentra-structured-*"))) == 1


def test_manifest_symlink_is_rejected_before_any_outside_content_read(tmp_path, monkeypatch):
    source, backups, baseline = _baseline(tmp_path)
    foreign = tmp_path / "estraneo.json"
    foreign.write_text('{"non": "leggere"}')
    (baseline / "manifest.json").unlink()
    (baseline / "manifest.json").symlink_to(foreign)
    native = Path.open
    def guarded(path, *args, **kwargs):
        assert path != foreign and path != baseline / "manifest.json", "Lettura estranea"
        return native(path, *args, **kwargs)
    monkeypatch.setattr(Path, "open", guarded)
    with pytest.raises(BackupPublicationError, match="symlink_rejected"):
        backup.create_structured_backup(source_root=source, backup_dir=backups, min_free_gib=0)
    assert baseline.exists() and foreign.exists()
