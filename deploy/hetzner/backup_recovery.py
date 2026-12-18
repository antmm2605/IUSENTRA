"""Recupero attribuito del tentativo SQLite interrotto il 9 dicembre 2026.

Non rilegge gli originali SQL: verifica le copie e completa le sole prove
tecniche dalla baseline, che resta presente fino alla pubblicazione atomica.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat

try:
    from .backup_runtime import configure_budget, progress, utc_now
    from .backup_publication import finish_retention, retention_plan
except ImportError:
    from backup_runtime import configure_budget, progress, utc_now
    from backup_publication import finish_retention, retention_plan

RECOVERY_SCOPE = {
    "run_id": "48255864853", "attempt": 1,
    "started_at": "2026-12-09T08:30:18+00:00",
    "stopped_at": "2026-12-09T08:35:14+00:00",
    "database_count": 4, "database_bytes": 15184474112,
    "technical_files": 131, "technical_bytes": 14218412629,
}
MARKER = "backup-recovery.json"


class BackupRecoveryError(RuntimeError):
    pass


def _require(condition, code):
    if not condition:
        raise BackupRecoveryError(code)


def _stamp(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    _require(parsed.tzinfo is not None, "recovery_time_not_aware")
    return parsed.timestamp()


def _source_digest(root):
    return hashlib.sha256(str(root.resolve()).encode()).hexdigest()


def _tree(root):
    files = {}
    for directory, subdirs, names in os.walk(root, followlinks=False):
        parent = Path(directory)
        for name in subdirs:
            _require(not (parent / name).is_symlink(), "recovery_symlink_rejected")
        for name in names:
            path = parent / name
            info = path.lstat()
            _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
                     "recovery_file_type_or_hardlink_rejected")
            files[str(path.relative_to(root))] = info
    return files


def _marker(path, source_root, scope):
    target = path / MARKER
    if not target.exists():
        return None
    _require(not target.is_symlink() and target.stat().st_size < 32768, "recovery_marker_invalid")
    try:
        value = json.loads(target.read_text())
    except (ValueError, OSError) as error:
        raise BackupRecoveryError("recovery_marker_invalid") from error
    _require(value.get("schema_version") == 1 and value.get("scope") == scope
             and value.get("source_root_sha256") == _source_digest(source_root)
             and value.get("inode") == path.stat().st_ino
             and value.get("device") == path.stat().st_dev, "recovery_marker_scope_mismatch")
    return value


def _candidate(path, source_root, scope, source_names):
    _require(not path.is_symlink(), "recovery_symlink_rejected")
    info = path.stat()
    if not path.is_dir() or not re.fullmatch(r"\.iusentra-structured-[A-Za-z0-9_-]{6,20}", path.name):
        return False
    if hasattr(os, "geteuid"):
        _require(info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700,
                 "recovery_directory_owner_or_mode_mismatch")
    marked = _marker(path, source_root, scope)
    if not marked:
        if not (_stamp(scope["started_at"]) <= info.st_mtime <= _stamp(scope["stopped_at"])
                and _stamp(scope["started_at"]) <= info.st_ctime <= _stamp(scope["stopped_at"])):
            return False
    tree = _tree(path)
    databases = {f"{name}/studio.db" for name in source_names}
    actual_db = {name for name in tree if name.endswith("/studio.db")
                 and not name.startswith("supplemental-technical/")}
    if actual_db != databases:
        return False
    technical = {name: entry for name, entry in tree.items() if name.startswith("supplemental-technical/")}
    _require(set(tree) <= databases | set(technical) | ({MARKER, "manifest.json"} if marked else set()),
             "recovery_unexpected_file")
    if not marked:
        return (len(actual_db) == scope["database_count"]
                and sum(tree[name].st_size for name in actual_db) == scope["database_bytes"]
                and len(technical) == scope["technical_files"]
                and sum(entry.st_size for entry in technical.values()) == scope["technical_bytes"])
    return True


def _previous(module, backup_dir, source_root, source_names):
    snapshots = []
    for path in backup_dir.glob(module.SNAPSHOT_PREFIX + "*"):
        _require(path.is_dir() and not path.is_symlink() and module._is_direct_child(path, backup_dir),
                 "recovery_previous_snapshot_unattributed")
        manifest = path / "manifest.json"
        _require(manifest.is_file() and not manifest.is_symlink(), "recovery_previous_manifest_missing")
        try:
            value = json.loads(manifest.read_text())
        except (OSError, ValueError) as error:
            raise BackupRecoveryError("recovery_previous_manifest_invalid") from error
        entries = value.get("entries", [])
        _require(value.get("schema_version") == 1 and value.get("source_of_truth") == "sqlite"
                 and value.get("scope") == "tenant_studio_databases"
                 and value.get("database_count") == len(entries) and bool(entries),
                 "recovery_previous_manifest_unattributed")
        names = set()
        for entry in entries:
            name = entry.get("tenant_id")
            _require(name in source_names and entry.get("destination") == "studio.db"
                     and entry.get("source") == str(source_root / name / "studio.db")
                     and re.fullmatch(r"[0-9a-f]{64}", str(entry.get("sha256", "")))
                     and entry.get("quick_check") == "ok", "recovery_previous_entry_unattributed")
            names.add(name)
        _require(names == source_names, "recovery_previous_studio_scope_mismatch")
        snapshots.append((path, module._sha256(manifest), path.stat().st_ino, value))
    _require(bool(snapshots), "recovery_verified_baseline_missing")
    return snapshots


def _technical_map(module, files):
    expected = {}
    entries = []
    for ordinal, source in enumerate(files, 1):
        progress("recovery_technical_source_verify", ordinal=ordinal, total=len(files))
        digest = module._sha256(source)
        if re.fullmatch(r"[0-9a-f]{64}", source.parent.name) and source.parent.parent.name == "objects":
            _require(source.parent.name == digest, "recovery_baseline_content_hash_mismatch")
        relative = f"supplemental-technical/objects/{digest}/{source.name}"
        expected[relative] = {"source": source, "sha256": digest, "bytes": source.stat().st_size}
        entries.append({"source": str(source), "stored": relative,
                        "sha256": digest, "bytes": source.stat().st_size})
    return expected, entries



def _verify_registered_technical(previous, technical_entries):
    """Le prove registrate nella baseline non possono sparire dal nuovo artefatto."""
    known = {entry["source"]: entry for entry in technical_entries}
    for root, _, _, manifest in previous:
        recorded = manifest.get("supplemental_technical")
        if recorded is None:
            continue  # Prime prove storiche aggiunte prima dell'introduzione dell'indice.
        _require(isinstance(recorded, dict), "recovery_baseline_technical_manifest_invalid")
        index = (root / str(recorded.get("index") or "")).resolve()
        _require(index.is_relative_to(root.resolve()) and str(index) in known
                 and known[str(index)]["sha256"] == recorded.get("index_sha256"),
                 "recovery_baseline_technical_index_missing_or_changed")
        try:
            rows = json.loads(index.read_text())["files"]
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise BackupRecoveryError("recovery_baseline_technical_index_invalid") from error
        destinations = {}
        for row in rows:
            target = (root / str(row.get("stored") or "")).resolve()
            item = known.get(str(target))
            _require(target.is_relative_to(root.resolve()) and item is not None
                     and item["sha256"] == row.get("sha256") and item["bytes"] == row.get("bytes"),
                     "recovery_baseline_registered_proof_missing_or_changed")
            destinations[str(target)] = item["bytes"]
        _require(len(destinations) == recorded.get("files")
                 and sum(destinations.values()) == recorded.get("bytes"),
                 "recovery_baseline_technical_totals_mismatch")


def recover_structured_backup(module, *, source_root, backup_dir, retention_count,
                              min_free_gib, prune_legacy_single_db, scope=None):
    """Il chiamante tiene il lock nativo esclusivo per l'intera operazione."""
    scope = dict(scope or RECOVERY_SCOPE)
    sources = {path.parent.name: path for path in source_root.glob("*/studio.db")
               if path.is_file() and not path.is_symlink() and not path.parent.is_symlink()}
    candidates = []
    for path in backup_dir.glob("." + module.SNAPSHOT_PREFIX + "*"):
        if _candidate(path, source_root, scope, set(sources)):
            candidates.append(path)
    _require(len(candidates) <= 1, "recovery_ambiguous_staging")
    if not candidates:
        return None
    staging = candidates[0]
    previous = _previous(module, backup_dir, source_root, set(sources))
    previous_paths = [item[0] for item in previous]
    technical = module._technical_evidence(previous_paths)
    signatures = lambda: {str(path): (path.stat().st_size, path.stat().st_mtime_ns, path.stat().st_ino)
                          for path in module._technical_evidence(previous_paths)}
    original_signatures = signatures()
    source_bytes = sum(path.stat().st_size for path in sources.values())
    technical_bytes = sum(path.stat().st_size for path in technical)
    configure_budget(source_bytes, technical_bytes)
    expected, technical_entries = _technical_map(module, technical)
    _verify_registered_technical(previous, technical_entries)
    tree = _tree(staging)
    allowed = {f"{name}/studio.db" for name in sources} | set(expected) | {
        MARKER, "manifest.json", "supplemental-technical/preservation-index.json"}
    _require(set(tree) <= allowed, "recovery_unexpected_file")
    entries = []
    verified_files = {}
    for ordinal, (name, source) in enumerate(sorted(sources.items()), 1):
        copy = staging / name / "studio.db"
        before = copy.stat()
        progress("recovery_sqlite_check", ordinal=ordinal, total=len(sources))
        connection = sqlite3.connect(copy.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
        try:
            connection.set_progress_handler(module._sql_check_progress, 100000)
            quick = str(connection.execute("PRAGMA quick_check(1)").fetchone()[0])
        finally:
            connection.close()
        _require(quick == "ok", "recovery_sqlite_check_failed")
        progress("recovery_sqlite_hash", ordinal=ordinal, total=len(sources))
        digest = module._sha256(copy)
        after = copy.stat()
        _require((before.st_size, before.st_mtime_ns, before.st_ino)
                 == (after.st_size, after.st_mtime_ns, after.st_ino), "recovery_copy_changed")
        verified_files[copy] = (after.st_size, after.st_mtime_ns, after.st_ino)
        entries.append({"tenant_id": name, "source": str(source), "destination": "studio.db",
                        "source_bytes": source.stat().st_size, "backup_bytes": after.st_size,
                        "sha256": digest, "quick_check": quick,
                        "copy_mtime_ns": after.st_mtime_ns,
                        "source_size_observed_at": utc_now()})
    missing = 0
    invalid = []
    for ordinal, (relative, wanted) in enumerate(expected.items(), 1):
        destination = staging / relative
        progress("recovery_technical_copy_verify", ordinal=ordinal, total=len(expected))
        if not destination.exists():
            missing += wanted["bytes"]
        else:
            before = destination.stat()
            digest = module._sha256(destination) if before.st_size == wanted["bytes"] else ""
            after = destination.stat()
            _require((before.st_size, before.st_mtime_ns, before.st_ino)
                     == (after.st_size, after.st_mtime_ns, after.st_ino), "recovery_copy_changed")
            if before.st_size != wanted["bytes"] or digest != wanted["sha256"]:
                invalid.append((destination, wanted["bytes"]))
            else:
                verified_files[destination] = (after.st_size, after.st_mtime_ns, after.st_ino)
    free = module.shutil.disk_usage(backup_dir).free
    # Copie parziali note possono essere sostituite dopo aver attestato la fonte della baseline.
    reclaimed = sum(path.stat().st_size for path, _ in invalid)
    needed = missing + sum(size for _, size in invalid) + max(0, min_free_gib) * module.GIB
    _require(free + reclaimed >= needed, "recovery_capacity_insufficient")
    _require(signatures() == original_signatures, "recovery_technical_source_changed")
    module._write_manifest(staging / MARKER, {
        "schema_version": 1, "scope": scope, "source_root_sha256": _source_digest(source_root),
        "inode": staging.stat().st_ino, "device": staging.stat().st_dev,
        "recovery_started_at": utc_now(),
    })
    module._sync_directory(staging)
    for path, _ in invalid:
        path.unlink()  # Solo duplicati parziali attribuiti, la baseline verificata resta intatta.
    # Le copie già riscontrate non vengono ricopiate né rilette più volte.
    for ordinal, (relative, wanted) in enumerate(expected.items(), 1):
        destination = staging / relative
        if destination in verified_files:
            continue
        progress("recovery_technical_copy", ordinal=ordinal, total=len(expected))
        destination.parent.mkdir(parents=True, exist_ok=True)
        module._copy_technical_file(wanted["source"], destination)
        _require(destination.stat().st_size == wanted["bytes"]
                 and module._sha256(destination) == wanted["sha256"], "recovery_technical_copy_failed")
        info = destination.stat()
        verified_files[destination] = (info.st_size, info.st_mtime_ns, info.st_ino)
        module._sync_directory(destination.parent)
    supplemental = None
    if expected:
        index = staging / "supplemental-technical/preservation-index.json"
        module._write_manifest(index, {"schema_version": 1, "files": technical_entries})
        module._sync_directory(index.parent)
        supplemental = {"index": str(index.relative_to(staging)), "index_sha256": module._sha256(index),
                        "files": len(expected), "bytes": sum(item["bytes"] for item in expected.values())}
    for path, expected_identity in verified_files.items():
        info = path.lstat()
        _require(stat.S_ISREG(info.st_mode) and not path.is_symlink()
                 and (info.st_size, info.st_mtime_ns, info.st_ino) == expected_identity,
                 "recovery_verified_copy_changed")
    _require(signatures() == original_signatures, "recovery_technical_source_changed")
    manifest = {"schema_version": 1, "created_at": scope["started_at"], "completed_at": utc_now(),
                "source_of_truth": "sqlite", "scope": "tenant_studio_databases",
                "database_count": len(entries), "source_bytes": source_bytes,
                "backup_bytes": sum(entry["backup_bytes"] for entry in entries),
                "retention_count": max(1, retention_count), "entries": entries,
                "recovered_from_attempt": scope,
                "source_snapshot_time_basis": "original_interrupted_attempt",
                "source_size_observed_at": utc_now()}
    manifest["publication"] = retention_plan(
        module, staging=staging, source_root=source_root,
        previous=previous_paths, retention_count=retention_count)
    if supplemental is not None:
        manifest["supplemental_technical"] = supplemental
    progress("recovery_manifest")
    module._write_manifest(staging / "manifest.json", manifest)
    module._sync_directory(staging)
    stamp = datetime.fromisoformat(scope["started_at"]).astimezone(timezone.utc).strftime("%Y%m%d_%H%M%S")
    final_dir = backup_dir / f"{module.SNAPSHOT_PREFIX}{stamp}_recovered_{scope['run_id']}_{scope['attempt']}"
    _require(not final_dir.exists(), "recovery_publication_destination_exists")
    for path, digest, inode, _ in previous:
        _require(path.stat().st_ino == inode and module._sha256(path / "manifest.json") == digest,
                 "recovery_baseline_identity_changed")
    staging.rename(final_dir)
    module._sync_directory(backup_dir)
    progress("recovery_retention")
    _require(signatures() == original_signatures, "recovery_technical_source_changed")
    finish_retention(module, final_dir, manifest)
    if prune_legacy_single_db:
        module._prune_legacy_single_db(backup_dir)
    return {"ok": True, "snapshot": str(final_dir), "source_of_truth": "sqlite",
            "database_count": len(entries), "source_bytes": source_bytes,
            "backup_bytes": manifest["backup_bytes"], "retention_count": max(1, retention_count),
            "recovered": True, "manifest_sha256": module._sha256(final_dir / "manifest.json"),
            "original_started_at": scope["started_at"],
            "original_stopped_at": scope["stopped_at"], "recovered_at": manifest["completed_at"]}
