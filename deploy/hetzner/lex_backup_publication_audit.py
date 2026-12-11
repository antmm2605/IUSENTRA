#!/usr/bin/env python3
"""Read only the structured backup's metadata and emit counts, never names."""
import argparse
import collections
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat

PREFIX = "iusentra-structured-"
RECEIPT = "retention-completed.json"
META = {"manifest.json", "backup-attempt.json", "backup-recovery.json", RECEIPT, RECEIPT + ".tmp"}

def ensure(condition):
    if not condition:
        raise ValueError("metadata_scope_invalid")

def plain_tree(path, base):
    ensure(path.is_relative_to(base))
    relative = path.relative_to(base)
    current = base
    for p in relative.parts:
        ensure(p not in ("", ".", ".."))
        current = current / p
        ensure(not current.is_symlink())
    return current

def metadata(path, root, limit=32 * 1024 * 1024):
    path = plain_tree(path, root)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as f:
        info = os.fstat(f.fileno())
        ensure(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= limit)
        raw = f.read(limit + 1)
    ensure(len(raw) <= limit)
    return json.loads(raw), hashlib.sha256(raw).hexdigest()

def kind(name, expected):
    for suffix in ("-wal", "-shm", "-journal"):
        if name.endswith(suffix) and name.removesuffix(suffix) in expected:
            return "sidecar_" + suffix[1:]
    if name.startswith("supplemental-technical/"):
        return "unindexed_supplemental"
    if name.endswith(".tmp"):
        return "temporary"
    return "other"

def audit(root, source):
    ensure(root.is_dir() and not root.is_symlink() and root.resolve() == root)
    summary = collections.Counter()
    scope = hashlib.sha256(str(source).encode()).hexdigest()
    for snapshot in sorted(root.glob(PREFIX + "*")):
        ensure(not snapshot.is_symlink())
        mf = snapshot / "manifest.json"
        ensure(not mf.is_symlink())
        if not snapshot.is_dir() or not mf.is_file():
            continue
        manifest, digest = metadata(mf, snapshot)
        plan = manifest.get("publication")
        if plan is None:
            summary["legacy_publications"] += 1
            continue
        ensure(plan["source_root_sha256"] == scope)
        receipt = snapshot / RECEIPT
        ensure(not receipt.is_symlink())
        if receipt.is_file() and metadata(receipt, snapshot)[0] == {
            "publication_id": plan["publication_id"], "manifest_sha256": digest,
        }:
            summary["completed_publications"] += 1
            continue
        summary["unfinished_publications"] += 1
        expected, required = set(META), {"manifest.json"}
        entries = manifest["entries"]
        ensure(0 < len(entries) == manifest["database_count"])
        for entry in entries:
            tenant = entry["tenant_id"]
            ensure(isinstance(tenant, str) and tenant not in ("", ".", "..")
                   and Path(tenant).name == tenant and entry["destination"] == "studio.db")
            required.add(tenant + "/studio.db")
        supplemental = manifest.get("supplemental_technical")
        if supplemental:
            index_path = snapshot / supplemental["index"]
            index, index_hash = metadata(index_path, snapshot)
            ensure(index_hash == supplemental["index_sha256"])
            required.add(str(index_path.relative_to(snapshot)))
            for row in index["files"]:
                target = plain_tree(snapshot / row["stored"], snapshot)
                required.add(str(target.relative_to(snapshot)))
        expected.update(required)
        observed = set()
        def rethrow(exc):
            raise exc
        for directory, subdirs, names in os.walk(snapshot, followlinks=False, onerror=rethrow):
            for d in subdirs:
                ensure(not (Path(directory) / d).is_symlink())
            for name in names:
                p = Path(directory) / name
                rel = str(p.relative_to(snapshot))
                info = p.lstat()
                ensure(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
                observed.add(rel)
                if rel not in expected:
                    summary["extra_" + kind(rel, expected)] += 1
                    summary["extra_bytes"] += info.st_size
        summary["missing_required"] += len(required - observed)
        summary["planned_retirements"] += len(plan["snapshots"])
    return dict(sorted(summary.items()))

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", type=Path)
    args = parser.parse_args()
    base = args.fixture.resolve(strict=True) if args.fixture else Path("/opt/iusentra")
    if args.fixture:
        ensure(base.is_relative_to(Path("/tmp")))
    root, source = base / "backups", base / "data/tenants"
    ensure(root.resolve(strict=True) == root and source.resolve(strict=True) == source)
    with os.fdopen(os.open(base / "deploy.lock", os.O_RDONLY | os.O_NOFOLLOW), "rb") as dep, \
         os.fdopen(os.open(root / ".iusentra-backup-maintenance.lock", os.O_RDONLY | os.O_NOFOLLOW), "rb") as bak:
        for fd in (dep, bak):
            info = os.fstat(fd.fileno())
            ensure(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        print("LEX_BACKUP_METADATA_ONLY", json.dumps(audit(root, source), sort_keys=True))

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Even an OS exception can contain names; out-of-band inspection stays on host.
        print("LEX_BACKUP_METADATA_BLOCKED", type(exc).__name__)
        raise SystemExit(1) from None
