"""Create and guard a standalone candidate for the one installed public library. No cutover."""
from __future__ import annotations

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat

from consolidate_public_catalog import stage_catalogue

BASE = Path('/opt/iusentra/data/normativa/biblioteca-20261030-1cd5fa4a')
FILE = 'codici_leggi.sqlite'
LEASE = (386929, 780165120, 1793362792000000000, 1793372130385240343)
STAGE = '.lex-catalog-stage-2100ef3b'
SUFFIXES = ('-wal','-shm','-journal')


def identifiers(info):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_uid!=0 or info.st_gid!=0:
        raise ValueError('unexpected public source ownership or type')
    return info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def expect_no_companions(source: Path):
    for suffix in SUFFIXES:
        try:
            Path(str(source)+suffix).lstat()
        except FileNotFoundError:
            continue
        raise ValueError('source has WAL, SHM, journal or symlink; refuse file snapshot')


def candidate(base: Path, expected, *, stage_name=STAGE):
    if base.resolve(strict=True)!=base or base.stat().st_uid!=0:
        raise ValueError('invalid root-owned public source directory')
    file=base/FILE
    stage=base/stage_name
    if identifiers(file.lstat())!=expected or shutil.disk_usage(base).free < expected[1]*3 + (8<<30):
        raise ValueError('source changed or insufficient free space')
    expect_no_companions(file)
    stage.mkdir(mode=0o700)
    try:
        raw=stage/'source-checkpoint.sqlite'
        target=stage/FILE
        original_hash=hashlib.sha256()
        with os.fdopen(os.open(file,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as original:
            if identifiers(os.fstat(original.fileno()))!=expected:
                raise ValueError('public source changed before snapshot')
            with raw.open('xb') as copied:
                while block:=original.read(8<<20):
                    original_hash.update(block)
                    copied.write(block)
                copied.flush()
                os.fsync(copied.fileno())
            if identifiers(os.fstat(original.fileno()))!=expected:
                raise ValueError('public source changed while copying')
        expect_no_companions(file)
        if identifiers(file.lstat())!=expected:
            raise ValueError('path does not refer to same public checkpoint')
        with closing(sqlite3.connect(raw.as_uri()+'?mode=ro',uri=True)) as src:
            counts=stage_catalogue(src,target)
        with target.open('rb') as f:
            target_hash=hashlib.file_digest(f,'sha256').hexdigest()
        if identifiers(file.lstat())!=expected:
            raise ValueError('original public checkpoint changed during validation')
        expect_no_companions(file)
        for p in (raw, *(Path(str(raw)+ext) for ext in SUFFIXES)):
            p.unlink(missing_ok=True)
        if sorted(p.name for p in stage.iterdir())!=[FILE]:
            raise ValueError('unexpected staged files')
        target.chmod(0o444)
        stage.chmod(0o555)
        print('LEX_PUBLIC_LIBRARY_PRIVATE_STAGE',json.dumps({'counts':counts,'original_sha256':original_hash.hexdigest(),
               'staged_sha256':target_hash,'staged_bytes':target.stat().st_size},sort_keys=True),flush=True)
        return target
    except BaseException:
        stage.chmod(0o700)
        for stem in ('source-checkpoint.sqlite',FILE):
            for ext in ('',*SUFFIXES):
                (stage/(stem+ext)).unlink(missing_ok=True)
        stage.rmdir()
        raise


if __name__=='__main__':
    if os.geteuid()!=0 or BASE.parent!=Path('/opt/iusentra/data/normativa'):
        raise SystemExit('requires approved host maintenance identity')
    candidate(BASE,LEASE)
