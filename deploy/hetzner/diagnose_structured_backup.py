#!/usr/bin/env python3
"""Diagnosi in sola lettura del backup interrotto: metadati aggregati, mai righe SQL."""
from __future__ import annotations

import argparse
import errno
import json
import os
from pathlib import Path
import shutil
import stat
import time

PREFIX = "iusentra-structured-"
SCRIPTS = {
    "/tmp/iusentra-backup-structured.py",
    "/opt/iusentra/repo/deploy/hetzner/backup_structured.py",
}


def _regular(path):
    try:
        return stat.S_ISREG(path.lstat().st_mode)
    except FileNotFoundError:
        return False


def _database_sizes(root):
    items = []
    for path in sorted(root.glob("*/studio.db")):
        if path.parent.is_symlink() or not _regular(path):
            continue
        info = path.stat()
        wal = Path(str(path) + "-wal")
        items.append({"ordinal": len(items) + 1, "bytes": info.st_size,
                      "mtime_age_seconds": max(0, round(time.time() - info.st_mtime)),
                      "wal_bytes": wal.stat().st_size if _regular(wal) else 0})
    return {"count": len(items), "bytes": sum(item["bytes"] for item in items),
            "wal_bytes": sum(item["wal_bytes"] for item in items), "databases": items}



def _technical_metadata(root):
    """Dimensioni delle sole copie tecniche attribuite; nessun nome o contenuto."""
    directory = root / "supplemental-technical"
    if not directory.exists():
        return {"files": 0, "bytes": 0, "max_file_bytes": 0, "scan_complete": True}
    if directory.is_symlink():
        return {"files": 0, "bytes": 0, "max_file_bytes": 0, "scan_complete": False}
    sizes = []
    complete = True
    visited = 0
    for current, directories, filenames in os.walk(directory, followlinks=False):
        parent = Path(current)
        directories[:] = [name for name in directories if not (parent / name).is_symlink()]
        for name in filenames:
            visited += 1
            if visited > 10000:
                complete = False
                break
            path = parent / name
            if _regular(path):
                sizes.append(path.stat().st_size)
        if not complete:
            break
    return {"files": len(sizes), "bytes": sum(sizes), "max_file_bytes": max(sizes, default=0),
            "scan_complete": complete}


def _snapshot_metadata(root):
    completed, staging = [], []
    for path in sorted(root.iterdir()):
        if path.is_symlink() or not path.is_dir():
            continue
        pending = path.name.startswith("." + PREFIX)
        if not pending and not path.name.startswith(PREFIX):
            continue
        files = [p for p in path.glob("*/studio.db") if not p.parent.is_symlink() and _regular(p)]
        row = {"database_files": len(files), "bytes": sum(p.stat().st_size for p in files),
               "mtime_age_seconds": max(0, round(time.time() - path.stat().st_mtime)),
               "manifest_present": False,
               "technical": _technical_metadata(path)}
        manifest = path / "manifest.json"
        if _regular(manifest):
            row["manifest_present"] = True
            if manifest.stat().st_size <= 1024 * 1024:
                try:
                    data = json.loads(manifest.read_text(encoding="utf-8"))
                    row["manifest_valid_json"] = isinstance(data, dict)
                    for key in ("database_count", "source_bytes", "backup_bytes", "retention_count"):
                        value = data.get(key) if isinstance(data, dict) else None
                        if isinstance(value, int) and value >= 0:
                            row["manifest_declared_" + key] = value
                except (OSError, ValueError):
                    row["manifest_valid_json"] = False
            else:
                row["manifest_too_large"] = True
        (staging if pending else completed).append(row)
    return {"completed_count": len(completed), "staging_count": len(staging),
            "completed": completed, "staging": staging, "content_hashes_recomputed": False}


def _lock_state(root):
    path = root / ".iusentra-backup-maintenance.lock"
    if not path.exists():
        return "absent"
    if not _regular(path):
        return "unverified_file_type"
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        import fcntl
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return "held"
        else:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            return "available"
    finally:
        os.close(descriptor)


def _processes(proc, source_root, backup_dir):
    ticks = os.sysconf("SC_CLK_TCK")
    uptime = float((proc / "uptime").read_text().split()[0])
    rows, errors = [], 0
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            args = (entry / "cmdline").read_bytes().split(b"\0")
            argv = [arg.decode("utf-8", errors="replace") for arg in args if arg]
            if not argv or not any(arg in SCRIPTS for arg in argv[1:]):
                continue
            executable = Path(argv[0]).name
            if not (executable == "python" or executable.startswith("python3")):
                continue
            raw = (entry / "stat").read_text()
            fields = raw[raw.rfind(")") + 2:].split()
            row = {"pid": int(entry.name), "ppid": int(fields[1]), "state": fields[0],
                   "elapsed_seconds": max(0, round(uptime - int(fields[19]) / ticks)),
                   "cpu_seconds": round((int(fields[11]) + int(fields[12])) / ticks, 3),
                   "source_descriptors": 0, "staging_descriptors": 0,
                   "maintenance_lock_descriptors": 0}
            for fd in (entry / "fd").iterdir():
                try:
                    target = os.readlink(fd)
                except FileNotFoundError:
                    continue
                if target.endswith(" (deleted)"):
                    target = target[:-10]
                value = Path(target)
                if value.is_absolute() and value.is_relative_to(source_root):
                    row["source_descriptors"] += 1
                if value.is_absolute() and value.is_relative_to(backup_dir):
                    if value.name == ".iusentra-backup-maintenance.lock":
                        row["maintenance_lock_descriptors"] += 1
                    elif any(part.startswith("." + PREFIX) for part in value.parts):
                        row["staging_descriptors"] += 1
            rows.append(row)
        except (FileNotFoundError, ProcessLookupError):
            continue
        except (OSError, ValueError, IndexError):
            errors += 1
    return {"attributed_count": len(rows), "processes": rows, "scan_errors": errors,
            "attribution": "exact_backup_script_path", "processes_signalled": 0}


def diagnose(source_root, backup_dir, proc=Path("/proc"), interval=2):
    source_root = source_root.resolve(strict=True)
    backup_dir = backup_dir.resolve(strict=True)
    report = {"schema_version": 1, "read_only": True, "diagnosis_completed": False,
              "original_content_read": False, "files_created_or_removed": 0,
              "processes_signalled": 0, "errors": []}
    try:
        report["sources"] = _database_sizes(source_root)
        report["free_bytes"] = shutil.disk_usage(backup_dir).free
        report["lock"] = _lock_state(backup_dir)
        report["before"] = {"snapshots": _snapshot_metadata(backup_dir),
                            "backup_processes": _processes(proc, source_root, backup_dir)}
        time.sleep(max(0, min(interval, 5)))
        report["after"] = {"snapshots": _snapshot_metadata(backup_dir),
                           "backup_processes": _processes(proc, source_root, backup_dir)}
        report["diagnosis_completed"] = True
    except OSError as error:
        report["errors"].append("permission_denied" if error.errno in {errno.EACCES, errno.EPERM}
                                else "metadata_unavailable")
    except (ValueError, TypeError):
        report["errors"].append("metadata_invalid")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, default=Path("/opt/iusentra/data/tenants"))
    parser.add_argument("--backup-dir", type=Path, default=Path("/opt/iusentra/backups"))
    args = parser.parse_args()
    report = diagnose(args.source_root, args.backup_dir)
    print(json.dumps(report, sort_keys=True))
    return 0 if report["diagnosis_completed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
