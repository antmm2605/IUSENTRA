"""Pubblicazione e retention riprendibili: mai cancellare l'ultima copia verificata."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import uuid

try:
    from .backup_runtime import configure_budget, progress
except ImportError:
    from backup_runtime import configure_budget, progress

RECEIPT = "retention-completed.json"


class BackupPublicationError(RuntimeError):
    pass


def _require(condition, code):
    if not condition:
        raise BackupPublicationError(code)


def _identity(path):
    info = path.lstat()
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def _inside(root, name):
    target = root / name
    _require(not Path(name).is_absolute() and target.resolve().is_relative_to(root.resolve()),
             "publication_path_outside_snapshot")
    _require(not target.is_symlink(), "publication_symlink_rejected")
    return target



def _inventory(root):
    files, directories = {}, {}
    for directory, subdirs, names in os.walk(root, followlinks=False):
        for name in subdirs:
            path = Path(directory) / name
            _require(not path.is_symlink(), "retention_symlink_rejected")
            directories[str(path.relative_to(root))] = _identity(path)[:2]
        for name in names:
            path = Path(directory) / name
            info = path.lstat()
            _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "retention_file_type_rejected")
            files[str(path.relative_to(root))] = _identity(path)
    return {"files": files, "directories": directories}


def _attributed_inventory(root, manifest):
    inventory = _inventory(root)
    allowed = {"manifest.json", "backup-attempt.json", "backup-recovery.json", RECEIPT, RECEIPT + ".tmp"}
    for entry in manifest.get("entries", []):
        name = entry.get("tenant_id")
        _require(isinstance(name, str) and name not in ("", ".", "..") and Path(name).name == name
                 and entry.get("destination") == "studio.db", "retention_database_scope_invalid")
        allowed.add(f"{name}/studio.db")
    _require(all(name in allowed or name.startswith("supplemental-technical/")
                 for name in inventory["files"]), "retention_unregistered_file")
    # Anche una directory estranea vuota resta estranea alla retention.
    _require(all(any(file.startswith(directory + "/") for file in inventory["files"])
                 for directory in inventory["directories"]), "retention_unregistered_directory")
    return inventory


def _check_inventory(root, expected, *, subset):
    actual = _inventory(root)
    for kind in ("files", "directories"):
        _require((set(actual[kind]) <= set(expected[kind]) if subset else set(actual[kind]) == set(expected[kind]))
                 and all(expected[kind][name] == identity for name, identity in actual[kind].items()),
                 "retention_inventory_changed")


def retention_plan(module, *, staging, source_root, previous, retention_count):
    selected = sorted(previous, key=lambda path: path.stat().st_mtime, reverse=True)[max(1, retention_count) - 1:]
    publication_id = uuid.uuid4().hex
    snapshots = []
    for ordinal, path in enumerate(selected):
        _require(module._is_direct_child(path, staging.parent) and not path.is_symlink(),
                 "retention_previous_scope_invalid")
        manifest = path / "manifest.json"
        _require(manifest.is_file() and not manifest.is_symlink(), "retention_previous_manifest_missing")
        value = json.loads(manifest.read_text())
        _require(value.get("source_of_truth") == "sqlite"
                 and value.get("scope") == "tenant_studio_databases"
                 and value.get("database_count") == len(value.get("entries", []))
                 and value.get("database_count", 0) > 0, "retention_previous_manifest_invalid")
        snapshots.append({"name": path.name, "identity": _identity(path)[:2],
                          "manifest_sha256": module._sha256(manifest),
                          "retired": f".iusentra-retired-{publication_id}-{ordinal}",
                          "inventory": _attributed_inventory(path, value),
                          "technical": {str(item.relative_to(path)): _identity(item)
                                        for item in module._technical_evidence([path])}})
    return {"schema_version": 1, "tool": "iusentra_structured_backup",
            "publication_id": publication_id, "identity": _identity(staging)[:2],
            "source_root_sha256": hashlib.sha256(str(source_root).encode()).hexdigest(),
            "snapshots": snapshots}


def _verify_snapshot(module, root, manifest):
    """Rieseguito solo dopo un'interruzione della pubblicazione/retention."""
    files = set()
    for directory, subdirs, names in os.walk(root, followlinks=False):
        for name in subdirs + names:
            item = Path(directory) / name
            _require(not item.is_symlink(), "publication_symlink_rejected")
        files.update(str((Path(directory) / name).relative_to(root)) for name in names)
    entries = manifest.get("entries", [])
    _require(bool(entries) and len(entries) == manifest.get("database_count"),
             "publication_database_count_invalid")
    configure_budget(manifest.get("backup_bytes", 0), manifest.get("supplemental_technical", {}).get("bytes", 0))
    expected = {"manifest.json", "backup-attempt.json", "backup-recovery.json", RECEIPT, RECEIPT + ".tmp"}
    tenants = set()
    for ordinal, entry in enumerate(entries, 1):
        name = entry["tenant_id"]
        _require(isinstance(name, str) and name not in ("", ".", "..") and Path(name).name == name
                 and name not in tenants and entry.get("destination") == "studio.db",
                 "publication_database_scope_invalid")
        tenants.add(name)
        copy = _inside(root, f"{name}/studio.db")
        expected.add(f"{name}/studio.db")
        before = _identity(copy)
        progress("publication_sqlite_reverify", ordinal=ordinal, total=len(entries))
        connection = sqlite3.connect(copy.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
        try:
            connection.set_progress_handler(module._sql_check_progress, 100000)
            _require(connection.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok",
                     "publication_sqlite_check_failed")
        finally:
            connection.close()
        _require(copy.stat().st_size == entry["backup_bytes"]
                 and module._sha256(copy) == entry["sha256"] and _identity(copy) == before,
                 "publication_sqlite_hash_mismatch")
    supplemental = manifest.get("supplemental_technical")
    if supplemental:
        index = _inside(root, supplemental["index"])
        _require(module._sha256(index) == supplemental["index_sha256"], "publication_index_hash_mismatch")
        expected.add(str(index.relative_to(root)))
        verified = {}
        for row in json.loads(index.read_text())["files"]:
            copy = _inside(root, row["stored"])
            expected.add(str(copy.relative_to(root)))
            if copy in verified:
                _require(verified[copy] == (row["sha256"], row["bytes"]), "publication_duplicate_proof_mismatch")
                continue
            before = _identity(copy)
            progress("publication_technical_reverify", ordinal=len(verified) + 1)
            _require(copy.stat().st_size == row["bytes"] and module._sha256(copy) == row["sha256"]
                     and _identity(copy) == before, "publication_technical_hash_mismatch")
            verified[copy] = (row["sha256"], row["bytes"])
        _require(len(verified) == supplemental["files"]
                 and sum(size for _, size in verified.values()) == supplemental["bytes"],
                 "publication_technical_totals_mismatch")
    _require(files <= expected, "publication_unregistered_file")


def finish_retention(module, root, manifest, *, verify=False):
    plan = manifest["publication"]
    _require(plan.get("schema_version") == 1 and plan.get("tool") == "iusentra_structured_backup"
             and re.fullmatch(r"[0-9a-f]{32}", plan.get("publication_id", ""))
             and _identity(root)[:2] == plan.get("identity"), "publication_identity_invalid")
    _require(not (root / "manifest.json").is_symlink(), "publication_symlink_rejected")
    digest = module._sha256(root / "manifest.json")
    if verify:
        _verify_snapshot(module, root, manifest)
    for target in plan["snapshots"]:
        name = target["name"]
        _require(name.startswith(module.SNAPSHOT_PREFIX) and Path(name).name == name and name != root.name,
                 "retention_target_name_invalid")
        old = root.parent / name
        retired_name = target["retired"]
        _require(re.fullmatch(r"\.iusentra-retired-" + plan["publication_id"] + r"-[0-9]+", retired_name),
                 "retention_target_name_invalid")
        retired = root.parent / retired_name
        _require(not (old.exists() and retired.exists()), "retention_target_ambiguous")
        if old.exists() or old.is_symlink():
            _require(not old.is_symlink() and _identity(old)[:2] == target["identity"]
                     and module._sha256(old / "manifest.json") == target["manifest_sha256"],
                     "retention_previous_identity_changed")
            actual = {str(item.relative_to(old)): _identity(item) for item in module._technical_evidence([old])}
            _require(actual == target["technical"], "retention_previous_technical_changed")
            _check_inventory(old, target["inventory"], subset=False)
            old.rename(retired)
            module._sync_directory(root.parent)
        if retired.exists() or retired.is_symlink():
            _require(not retired.is_symlink() and _identity(retired)[:2] == target["identity"],
                     "retention_retired_identity_changed")
            _check_inventory(retired, target["inventory"], subset=True)
            progress("retention_remove")
            module.shutil.rmtree(retired)
            module._sync_directory(root.parent)
    _require(module._sha256(root / "manifest.json") == digest, "publication_manifest_changed")
    temporary = root / (RECEIPT + ".tmp")
    module._write_manifest(temporary, {"publication_id": plan["publication_id"], "manifest_sha256": digest})
    temporary.replace(root / RECEIPT)
    module._sync_directory(root)


def resume_retention(module, *, backup_dir, source_root):
    resumed = []
    for root in sorted(backup_dir.glob(module.SNAPSHOT_PREFIX + "*")):
        _require(not root.is_symlink(), "publication_symlink_rejected")
        _require(not (root / "manifest.json").is_symlink(), "publication_symlink_rejected")
        if not root.is_dir() or not (root / "manifest.json").is_file():
            continue
        manifest = json.loads((root / "manifest.json").read_text())
        plan = manifest.get("publication")
        if plan is None:
            continue
        _require(plan.get("source_root_sha256") == hashlib.sha256(str(source_root).encode()).hexdigest(),
                 "publication_source_scope_mismatch")
        digest = module._sha256(root / "manifest.json")
        receipt = root / RECEIPT
        if receipt.is_file() and not receipt.is_symlink():
            recorded = json.loads(receipt.read_text())
            if recorded == {"publication_id": plan["publication_id"], "manifest_sha256": digest}:
                continue
        finish_retention(module, root, manifest, verify=True)
        resumed.append({"manifest_sha256": digest, "created_at": manifest["created_at"],
                        "recovered_from_attempt": manifest.get("recovered_from_attempt")})
    return resumed
