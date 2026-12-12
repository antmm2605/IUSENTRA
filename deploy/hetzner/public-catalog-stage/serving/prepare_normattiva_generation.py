"""Prepare and fully validate a public serving generation without activating it."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from hashlib import file_digest
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile

from attest_catalogue_pair import attest_pair
from consolidate_public_catalog import stage_catalogue
from stage_vector_generation import stage_vector_generation

DB_NAME = "normattiva.sqlite"
VECTOR_DIR = "vettori_normattiva"
GB = 1024**3


def _source_revision(db):
    result = []
    for suffix in ("","-wal","-journal"):
        p = db.with_name(db.name+suffix)
        if p.is_symlink():
            raise ValueError("linked SQLite source companion")
        try:
            s = p.stat()
        except FileNotFoundError:
            if not suffix:
                raise
            s = None
        # SQLite may reapply the sidecar mode while opening a read-only WAL.
        # Its ctime is not a content revision. Keep inode/bytes/mtime and
        # separately require an unchanged SQLite data_version.
        result.append((s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns if not suffix else None)
                      if s is not None and (not suffix or s.st_size) else None)
    return tuple(result)


def _sync_dir(path):
    fd = os.open(path, os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def prepare(db: Path, vectors: Path, private_root: Path, *, disk_reserve: int = 25*GB,
            verify=None) -> Path:
    """Only creates/deletes one owned staging dir; never switches current or removes history."""
    if db.name != DB_NAME or db.is_symlink() or vectors.name != VECTOR_DIR or vectors.is_symlink():
        raise ValueError("unexpected public source names")
    if private_root.is_symlink() or not private_root.is_dir() or private_root.stat().st_mode & 0o077:
        raise ValueError("preparation parent must be private")
    size = db.stat().st_size
    before = _source_revision(db)
    if before[1]:
        size += before[1][2]
    for name in ("meta.json","vettori.i8","scale.f32","ids.i64","impronte.u64"):
        p = vectors / name
        if p.is_symlink() or not p.is_file():
            raise ValueError("unexpected public index file")
        size += p.stat().st_size
    if shutil.disk_usage(private_root).free < size + disk_reserve:
        raise OSError("insufficient free disk for verified public generation")
    stage=Path(tempfile.mkdtemp(prefix=".normattiva-",dir=private_root))
    try:
        with closing(sqlite3.connect(db.resolve(strict=True).as_uri()+"?mode=ro",uri=True,timeout=5)) as reader:
            reader.execute("PRAGMA query_only=ON")
            # Establish the native WAL read connection before taking the
            # revision; opening SQLite itself can initialize coordination.
            reader.execute("SELECT name FROM sqlite_schema LIMIT 1").fetchone()
            version=reader.execute("PRAGMA data_version").fetchone()[0]
            opened=_source_revision(db)
            if opened[0]!=before[0]:
                raise ValueError("public SQL main changed while opening")
            opened_sidecar_bytes=sum(x[2] for x in opened[1:] if x is not None)
            old_wal_bytes=before[1][2] if before[1] else 0
            if shutil.disk_usage(private_root).free < size-old_wal_bytes+opened_sidecar_bytes+disk_reserve:
                raise OSError("insufficient free disk after opening catalogue")
            stage_catalogue(reader,stage/DB_NAME,seconds=900)
            vector_hashes=stage_vector_generation(vectors,stage/VECTOR_DIR)
            after=_source_revision(db)
            changed=[part for part,old,new in zip(("main","wal","journal"),opened,after,strict=True) if old!=new]
            if reader.execute("PRAGMA data_version").fetchone()[0] != version:
                changed.append("data_version")
            if changed:
                raise ValueError("public SQL source changed during collection: "+",".join(changed))
        proof=attest_pair(stage/DB_NAME,stage/VECTOR_DIR,verify=verify)
        with (stage/DB_NAME).open("rb") as f:
            sql_hash=file_digest(f,"sha256").hexdigest()
        receipt={"format":"lex-public-serving-generation-v1",
                 "validated_at_utc":datetime.now(timezone.utc).isoformat(),
                 "catalogue_sha256":sql_hash,"vector_sha256":vector_hashes,
                 "proof":proof}
        with (stage/"manifest.json").open("x",encoding="utf-8") as manifest:
            json.dump(receipt,manifest,sort_keys=True)
            manifest.flush()
            os.fsync(manifest.fileno())
        _sync_dir(stage)
        _sync_dir(private_root)
        return stage
    except BaseException:
        shutil.rmtree(stage)
        raise
