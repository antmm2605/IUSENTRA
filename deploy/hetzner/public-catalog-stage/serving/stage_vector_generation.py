"""Copy an exact committed native vector generation into private staging.

A successful copy is not authorization to publish. The caller must attest the
matching SQL snapshot with native fingerprints and hold the writer's lifecycle
lock until both artefacts are collected.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat

_FILES = {"vettori.i8": lambda n, d: n*d, "scale.f32": lambda n,d: n*4,
          "ids.i64": lambda n,d: n*8, "impronte.u64": lambda n,d: n*8}
_FORMAT = "iusentra-vettori-int8-v1"
_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def _identity(stat_result):
    if not stat.S_ISREG(stat_result.st_mode):
        raise ValueError("vector component is not a regular file")
    return (stat_result.st_dev, stat_result.st_ino, stat_result.st_size,
            stat_result.st_mtime_ns, stat_result.st_ctime_ns)


def stage_vector_generation(source: Path, target: Path) -> dict[str, str]:
    """Stage only five explicit files; refuse incomplete or moving generations."""
    if target.exists() or target.is_symlink() or target.parent.is_symlink():
        raise ValueError("invalid vector staging destination")
    if target.parent.stat().st_mode & 0o077:
        raise ValueError("staging parent must be private")
    src_fd = os.open(source, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        target.mkdir(mode=0o700)
    except BaseException:
        os.close(src_fd)
        raise
    made = []
    digests = {}
    seen = {}
    try:
        # Capture all component identities before copying any vector bytes.
        for name in ("meta.json", *_FILES):
            seen[name] = _identity(os.stat(name, dir_fd=src_fd, follow_symlinks=False))
        with os.fdopen(os.open("meta.json", _FLAGS, dir_fd=src_fd), "rb") as f:
            if _identity(os.fstat(f.fileno())) != seen["meta.json"]:
                raise ValueError("metadata changed before copy")
            data = f.read(1024*1024+1)
        if len(data) > 1024*1024:
            raise ValueError("metadata exceeds bound")
        meta = json.loads(data)
        n, d = meta.get("righe"), meta.get("dimensioni")
        if (meta.get("formato") != _FORMAT or type(n) is not int or type(d) is not int
            or not 1 <= n <= 100_000_000 or not 1 <= d <= 32_768
            or not meta.get("modello") or not meta.get("modello_versione")
            or ("prima_costruzione" in meta and (not (meta.get("prima_costruzione") or {}).get("completa")
                or meta.get("riconvalida_finale_richiesta") is not False))
            or meta.get("riconvalida_finale_richiesta")):
            raise ValueError("vector metadata is not a complete native generation")
        for name, length in [(key, size(n,d)) for key,size in _FILES.items()] + [("meta.json",len(data))]:
            if seen[name][2] != length:
                raise ValueError(f"{name}: file length differs from committed metadata")
            digest = hashlib.sha256()
            with os.fdopen(os.open(name, _FLAGS, dir_fd=src_fd), "rb") as src:
                if _identity(os.fstat(src.fileno())) != seen[name]:
                    raise ValueError("vector file changed before copy")
                with (target / name).open("xb") as dst:
                    made.append(name)
                    left = length
                    while left:
                        # Bounded by the committed generation, even if a writer appends.
                        block = src.read(min(left, 4*1024*1024))
                        if not block:
                            raise ValueError("vector file truncated during copy")
                        dst.write(block); digest.update(block); left -= len(block)
                    dst.flush()
                    os.fsync(dst.fileno())
                if _identity(os.fstat(src.fileno())) != seen[name]:
                    raise ValueError("vector file changed during copy")
            digests[name] = digest.hexdigest()
        if digests["meta.json"] != hashlib.sha256(data).hexdigest():
            raise ValueError("committed vector metadata changed")
        for name, prior in seen.items():
            if _identity(os.stat(name, dir_fd=src_fd, follow_symlinks=False)) != prior:
                raise ValueError("vector generation changed after copy")
        target_fd = os.open(target, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(target_fd)
        finally:
            os.close(target_fd)
        return digests
    except BaseException:
        for name in made:
            (target / name).unlink()
        target.rmdir()
        raise
    finally:
        os.close(src_fd)
