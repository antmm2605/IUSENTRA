"""Stage a standalone public catalogue; never publish or open a studio archive."""
from __future__ import annotations

from contextlib import closing
import os
from pathlib import Path
import sqlite3
import time

COUNTS = ('normative_documents', 'normative_articles', 'normative_chunks')


def catalogue_signature(c: sqlite3.Connection) -> tuple:
    schema = tuple(c.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY name"))
    counts = tuple(c.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] for table in COUNTS)
    if not all(counts):
        raise ValueError('empty public catalogue')
    fts = c.execute('SELECT COUNT(*) FROM normative_fts_info').fetchone()[0]
    if fts != counts[-1]:
        raise ValueError('catalogue full-text metadata count differs')
    return schema, counts


def stage_catalogue(source: sqlite3.Connection, target: Path, *, seconds: float = 300) -> tuple[int, ...]:
    """Use a caller-supplied public read connection and an empty private staging directory."""
    if source.in_transaction or target.parent.is_symlink() or not target.parent.is_dir():
        raise ValueError('source not idle or invalid staging directory')
    if target.parent.stat().st_mode & 0o077:
        raise ValueError('staging directory is not private')
    if any((target.with_name(target.name + suffix)).exists() for suffix in ('-wal','-shm','-journal')):
        raise ValueError('staging path has companions')
    fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    deadline = time.monotonic() + seconds
    def progress(status, remaining, total):
        if time.monotonic() > deadline and status != sqlite3.SQLITE_DONE:
            raise TimeoutError('public catalogue staging deadline')
    source.execute('BEGIN')
    try:
        expected = catalogue_signature(source)
        with closing(sqlite3.connect(target)) as dst:
            source.backup(dst, pages=128, progress=progress, sleep=0.1)
            if dst.execute('PRAGMA journal_mode=DELETE').fetchone()[0].lower() != 'delete':
                raise ValueError('staging catalogue cannot be made standalone')
            if dst.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
                raise ValueError('staging integrity check failed')
            if catalogue_signature(dst) != expected:
                raise ValueError('staging catalogue differs from the source snapshot')
        if any((target.with_name(target.name + suffix)).exists() for suffix in ('-wal','-shm','-journal')):
            raise ValueError('staging catalogue has companions')
        with target.open('rb') as f:
            os.fsync(f.fileno())
        directory = os.open(target.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        return expected[1]
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    finally:
        source.rollback()
