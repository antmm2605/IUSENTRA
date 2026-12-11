#!/usr/bin/env python3
"""Read only the structured backup's metadata and emit counts, never names."""
import argparse
import collections
from contextlib import closing
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import sqlite3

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

def sidecar_checks(snapshot, paths, entries, plan):
    checks = collections.Counter()
    if len(paths) != 2 or len(plan["snapshots"]) != 1:
        return checks
    wal = [p for p in paths if p.endswith('/studio.db-wal')]
    if len(wal) != 1:
        return checks
    db_name = wal[0].removesuffix("-wal")
    if set(paths) != {db_name + "-wal", db_name + "-shm"}:
        return checks
    checks["companion_pair"] = 1
    db = snapshot / db_name
    files = [db, snapshot / wal[0], snapshot / (db_name + "-shm")]
    infos = [p.lstat() for p in files]
    ensure(all(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 for s in infos))
    if infos[1].st_size != 0 or infos[2].st_size != 32768:
        return checks
    checks["wal_zero_and_shm_32k"] = 1
    if not production:
        return checks
    entry = next(e for e in entries if db_name == e["tenant_id"] + "/studio.db")
    ensure(infos[0].st_size == entry["backup_bytes"])
    targets = {(s.st_dev, s.st_ino) for s in infos}
    busy = False
    for proc in Path("/proc").iterdir():
        if not proc.name.isdecimal():
            continue
        try:
            for fd in (proc / "fd").iterdir():
                try:
                    record = fd.stat()
                except FileNotFoundError:
                    continue
                if (record.st_dev, record.st_ino) in targets:
                    busy = True
                    break
            if busy:
                break
            with (proc / "maps").open() as mapped:
                for line in mapped:
                    fields = line.split(maxsplit=5)
                    if len(fields) < 5 or fields[4] == "0":
                        continue
                    major, minor = (int(x, 16) for x in fields[3].split(":"))
                    if (os.makedev(major, minor), int(fields[4])) in targets:
                        busy = True
                        break
        except (FileNotFoundError, ProcessLookupError):
            continue
        if busy:
            break
    if busy:
        checks["active_backup_handles"] = 1
        return checks
    checks["no_backup_handles_seen"] = 1
    digest = hashlib.sha256()
    with os.fdopen(os.open(db, os.O_RDONLY | os.O_NOFOLLOW), "rb") as conn:
        for chunk in iter(lambda: conn.read(1024 * 1024), b""):
            digest.update(chunk)
    ensure(digest.hexdigest() == entry["sha256"])
    with closing(sqlite3.connect(db.resolve(strict=True).as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
        ensure(conn.execute("PRAGMA quick_check(1)").fetchone() == ("ok",))
    def identity(s):
        return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns
    ensure([identity(p.lstat()) for p in files] == [identity(s) for s in infos])
    checks["base_copy_verified"] = 1
    return checks

production = False

def move_empty_pair(root, snapshot, paths):
    import ctypes
    import tempfile
    libc = ctypes.CDLL(None, use_errno=True)
    rename = libc.renameat2
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int

    def inside_rename(fromdir, name, todir, target):
        if rename(fromdir, os.fsencode(name), todir, os.fsencode(target), 1) != 0:
            failure = ctypes.get_errno()
            raise OSError(failure, os.strerror(failure))

    def identity(info):
        return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_uid, info.st_gid, info.st_mode]

    def sync(path):
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    ensure(os.geteuid() == 0 or root.is_relative_to(Path("/tmp")))
    files = [plain_tree(snapshot / name, snapshot) for name in sorted(paths)]
    ensure(len(files) == 2 and files[0].parent == files[1].parent)
    recorded = {p.name: identity(p.lstat()) for p in files}
    ensure({p.suffix: p.stat().st_size for p in files} == {".db-shm":32768, ".db-wal":0})
    for path in (root, snapshot, files[0].parent):
        p = path.lstat()
        ensure(stat.S_ISDIR(p.st_mode) and not p.st_mode & 0o022 and p.st_uid == os.geteuid())
    hold = Path(tempfile.mkdtemp(prefix=".iusentra-backup-companions-", dir=root))
    info = hold.lstat()
    ensure(stat.S_IMODE(info.st_mode) == 0o700 and info.st_uid == os.geteuid())
    with (hold / "journal.json").open("x", encoding="utf-8") as journal:
        json.dump({"snapshot": snapshot.name, "entries": {str(p.relative_to(snapshot)): recorded[p.name] for p in files}}, journal)
        journal.flush()
        os.fsync(journal.fileno())
    sync(hold)
    sync(root)
    src = os.open(files[0].parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    dst = os.open(hold, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    changed = []
    try:
        try:
            for path in files:
                name = path.name
                ensure(identity(os.stat(name, dir_fd=src, follow_symlinks=False)) == recorded[name])
                inside_rename(src, name, dst, name)
                changed.append(name)
                ensure(identity(os.stat(name, dir_fd=dst, follow_symlinks=False)) == recorded[name])
            os.fsync(src)
            os.fsync(dst)
        except BaseException:
            for name in reversed(changed):
                inside_rename(dst, name, src, name)
            os.fsync(src)
            os.fsync(dst)
            raise
    finally:
        os.close(src)
        os.close(dst)

def audit(root, source, *, quarantine=False):
    ensure(root.is_dir() and not root.is_symlink() and root.resolve() == root)
    summary = collections.Counter()
    ready = []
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
        observed, extras = set(), []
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
                    extras.append(rel)
                    summary["extra_" + kind(rel, expected)] += 1
                    summary["extra_bytes"] += info.st_size
        summary["missing_required"] += len(required - observed)
        summary["planned_retirements"] += len(plan["snapshots"])
        verification = sidecar_checks(snapshot, extras, entries, plan)
        summary.update(verification)
        if verification.get("base_copy_verified"):
            ready.append((snapshot, extras))
    if quarantine:
        ensure(len(ready) == 1 and summary["unfinished_publications"] == 1
               and summary["missing_required"] == 0 and summary["extra_sidecar_wal"] == 1
               and summary["extra_sidecar_shm"] == 1 and summary["extra_bytes"] == 32768
               and sum(count for key, count in summary.items() if key.startswith("extra_") and key != "extra_bytes") == 2)
        move_empty_pair(root, *ready[0])
        summary["quarantined_preserved"] = 2
    return dict(sorted(summary.items()))

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", type=Path)
    parser.add_argument("--quarantine-exact", action="store_true")
    args = parser.parse_args()
    global production
    production = not args.fixture
    ensure(not args.fixture or not args.quarantine_exact)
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
            fcntl.flock(fd, (fcntl.LOCK_EX if args.quarantine_exact else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        print("LEX_BACKUP_METADATA_ONLY", json.dumps(audit(root, source, quarantine=args.quarantine_exact), sort_keys=True))

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Even an OS exception can contain names; out-of-band inspection stays on host.
        print("LEX_BACKUP_METADATA_BLOCKED", type(exc).__name__)
        raise SystemExit(1) from None
