"""Attest an offline SQLite snapshot against the exact copied vectors, not just row counts."""
from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import struct
import time

from consolidate_public_catalog import catalogue_signature


def attest_pair(db: Path, vectors: Path, *, seconds=900, verify=None) -> dict[str, int]:
    if verify is None:
        # Match the deployed renderer and fingerprint, not a second implementation.
        from lex.ricerca_giuridica.ibrida import _verifica_firme_correnti as verify
    if db.is_symlink() or vectors.is_symlink():
        raise ValueError("attestation requires a prepared generation")
    companions = tuple(db.with_name(db.name+suffix) for suffix in ("-wal","-shm","-journal"))
    if any(p.exists() or p.is_symlink() for p in companions):
        raise ValueError("snapshot must be standalone")
    deadline = time.monotonic() + seconds
    n = json.loads((vectors / "meta.json").read_text())["righe"]
    def abort_after_deadline():
        return int(time.monotonic() >= deadline)
    valid = set()
    tombstones = 0
    with (vectors/"ids.i64").open("rb") as ids, (vectors/"impronte.u64").open("rb") as stamps:
        with closing(sqlite3.connect(db.resolve(strict=True).as_uri()+"?mode=ro", uri=True, timeout=1)) as conn:
            conn.set_progress_handler(abort_after_deadline, 10000)
            conn.execute("PRAGMA query_only=ON")
            if conn.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
                raise ValueError("snapshot journal mode must be DELETE")
            _, counts = catalogue_signature(conn)
            for offset in range(0,n,500):
                if time.monotonic() >= deadline:
                    raise TimeoutError("catalogue pair attestation deadline")
                size = min(500,n-offset)*8
                a,b = ids.read(size),stamps.read(size)
                if len(a) != size or len(b) != size:
                    raise ValueError("vector index is truncated")
                pairs = []
                for (ident,), (stamp,) in zip(struct.iter_unpack("<q",a),struct.iter_unpack("<Q",b),strict=True):
                    if ident == -1:
                        tombstones += 1
                        continue
                    if ident < 1 or ident in valid:
                        raise ValueError("invalid or duplicate vector ID")
                    pairs.append((ident,stamp))
                    valid.add(ident)
                if verify(conn,pairs) != set(pairs):
                    raise ValueError("a vector fingerprint does not match the SQL snapshot")
            if ids.read(1) or stamps.read(1):
                raise ValueError("vector generation has uncommitted tail")
            if len(valid) != counts[-1]:
                raise ValueError("vector generation does not cover the staged corpus")
    return {"documents":counts[0],"articles":counts[1],"chunks":counts[2],
            "matching_vectors":len(valid),"tombstones":tombstones}
