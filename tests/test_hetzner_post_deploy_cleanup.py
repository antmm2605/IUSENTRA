"""Ricevute e guardie della manutenzione: solo Docker finto e file temporanei."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sqlite3
import stat
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.name == "nt", reason="manutenzione del server Linux")
SOURCE = Path(__file__).resolve().parents[1] / "deploy/hetzner/post_deploy_cleanup.py"
SPEC = importlib.util.spec_from_file_location("post_deploy_cleanup", SOURCE)
cleanup = importlib.util.module_from_spec(SPEC)
if os.name != "nt":
    SPEC.loader.exec_module(cleanup)
SHA = "a" * 40
IMAGE_ID = "sha256:" + "b" * 64


@pytest.fixture
def repository(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    for name in cleanup.SOURCE_FILES:
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('__version__ = "1.2.3"\n' if name == "pct/__init__.py" else "# synthetic source\n")
    snapshot = tmp_path / "backups/iusentra-structured-synthetic"
    database = snapshot / "synthetic-study/studio.db"
    database.parent.mkdir(parents=True)
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE synthetic (id INTEGER)")
        connection.execute("INSERT INTO synthetic VALUES (1)")
        assert connection.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
    content = database.read_bytes()
    entry = {"tenant_id": "synthetic-study", "destination": "studio.db", "quick_check": "ok",
             "backup_bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
    manifest = {"schema_version": 1, "source_of_truth": "sqlite", "scope": "tenant_studio_databases",
                "retention_count": 1, "database_count": 1, "backup_bytes": len(content), "entries": [entry]}
    (snapshot / "manifest.json").write_text(json.dumps(manifest))
    return repo


class Docker:
    def __init__(self, repo):
        self.repo = repo
        self.calls = []
        self.head = SHA
        self.health = {"app": "healthy", "static-assets": "healthy"}
        self.images = {"app": "iusentra-app:" + SHA, "static-assets": "iusentra-app:" + SHA}
        self.image_ids = {"app": IMAGE_ID, "static-assets": IMAGE_ID}
        self.running = True
        self.cache = []
        self.cache_error = False
        self.cleanup_error = False
        self.removed = False
        self.translation = None
        self.labels = {"org.opencontainers.image.version": "1.2.3"}
        self.source_mismatch = False
        self.dirty = False
        self.app_mounts = [{"Type": "bind", "Source": str(repo.parent / "data"), "Destination": "/data"}]

    def __call__(self, args, *, env=None):
        self.calls.append((args, env))
        if args[0] == "git":
            if "diff" in args:
                if self.dirty:
                    raise cleanup.CleanupError("command_failed:git")
                return ""
            return self.head
        if args[0] == "bash":
            self.removed = True
            if self.cleanup_error:
                raise cleanup.CleanupError("command_failed:bash")
            return "Cache non attribuita conservata.\nPulizia immagini IUSENTRA: rimosse=1, conservate=2"
        if args[:3] == ["docker", "image", "inspect"]:
            if args[-1] == "{{json .Config.Labels}}":
                return json.dumps(self.labels)
            return IMAGE_ID
        if args[:2] == ["docker", "exec"]:
            hashes = {name: hashlib.sha256((self.repo / name).read_bytes()).hexdigest() for name in cleanup.SOURCE_FILES}
            if self.source_mismatch:
                hashes[cleanup.SOURCE_FILES[0]] = "c" * 64
            return json.dumps(hashes)
        if args[:3] == ["docker", "buildx", "du"]:
            if self.cache_error:
                raise cleanup.CleanupError("command_failed:docker")
            return "\n".join(json.dumps(item) for item in self.cache)
        if args[:2] == ["docker", "images"]:
            return "current\n" if self.removed else "current\nobsolete\n"
        if args[:2] == ["docker", "ps"]:
            service = args[-1].split("=")[-1]
            return "translation" if service == "translation" and self.translation else "" if service == "translation" else service
        if args[:2] == ["docker", "inspect"]:
            service = args[2]
            if args[-1] == "{{json .Mounts}}":
                return json.dumps(self.app_mounts)
            if service == "translation":
                return json.dumps(self.translation)
            return json.dumps({"image": self.images[service], "id": self.image_ids[service],
                               "health": self.health[service], "running": self.running})
        raise AssertionError(args)


@pytest.fixture
def docker(repository, monkeypatch):
    fake = Docker(repository)
    monkeypatch.setattr(cleanup, "command", fake)
    return fake


def manifest_path(repo):
    return repo.parent / "backups/iusentra-structured-synthetic/manifest.json"


def test_success_verifies_same_release_and_existing_backup(repository, docker):
    database = manifest_path(repository).parent / "synthetic-study/studio.db"
    before = database.read_bytes(), database.stat().st_mtime_ns
    result = cleanup.cleanup(repository, SHA)
    assert result["ok"] and result["cleanup_complete"]
    assert result["runtime_before"] == result["runtime_after"]
    assert result["images"] == {"removed": 1, "preserved": 2}
    assert result["before"]["image_count"] == 2 and result["after"]["image_count"] == 1
    assert result["backup"]["status"] == "verified_existing_manifest"
    assert result["backup"]["content_hashes_recomputed"] is False
    assert result["socket"]["status"] == "not_configured"
    assert result["before"]["cache"]["status"] == "empty"
    assert (database.read_bytes(), database.stat().st_mtime_ns) == before
    assert "synthetic-study" not in json.dumps(result)


@pytest.mark.parametrize("problem", ["head", "app_health", "static_health", "tag", "image_id", "stopped"])
def test_release_or_health_mismatch_never_deletes(repository, docker, problem):
    if problem == "head":
        docker.head = "c" * 40
    elif problem == "app_health":
        docker.health["app"] = "starting"
    elif problem == "static_health":
        docker.health["static-assets"] = "unhealthy"
    elif problem == "tag":
        docker.images["app"] = "iusentra-app:old"
    elif problem == "image_id":
        docker.image_ids["static-assets"] = "sha256:" + "c" * 64
    else:
        docker.running = False
    result = cleanup.cleanup(repository, SHA)
    assert not result["ok"] and not result["cleanup_attempted"]
    assert not any(args[0] == "bash" for args, _ in docker.calls)


def test_compose_uses_version_and_source_provenance(repository, docker):
    docker.images = {"app": "iusentra-app", "static-assets": "iusentra-app:latest"}
    result = cleanup.cleanup(repository, SHA)
    assert result["ok"]
    assert result["runtime_before"]["verification_method"] == "compose_source_hashes"
    assert result["runtime_before"]["version"] == "1.2.3"
    assert set(result["runtime_before"]["source_hashes"]) == set(cleanup.SOURCE_FILES)


@pytest.mark.parametrize("problem", ["version", "revision", "source", "dirty", "malformed_labels"])
def test_compose_mismatch_blocks_every_deletion(repository, docker, problem):
    docker.images = {"app": "iusentra-app", "static-assets": "iusentra-app"}
    if problem == "version":
        docker.labels["org.opencontainers.image.version"] = "0.0.0"
    elif problem == "revision":
        docker.labels["org.opencontainers.image.revision"] = "c" * 40
    elif problem == "source":
        docker.source_mismatch = True
    elif problem == "dirty":
        docker.dirty = True
    else:
        docker.labels = []
    result = cleanup.cleanup(repository, SHA)
    assert not result["ok"] and not result["cleanup_attempted"] and not docker.removed


def test_unknown_cache_never_becomes_an_authorized_prune(repository, docker, monkeypatch):
    docker.cache = [{"ID": "unknowncache123456", "Size": "1024", "Reclaimable": True,
                     "Description": "private build argument must not appear"},
                    {"ID": "activecache1234567", "Size": "2048", "Reclaimable": False}]
    monkeypatch.setenv("IUSENTRA_DOCKER_CACHE_IDS", "unknowncache123456")
    monkeypatch.setenv("IUSENTRA_DOCKER_IMAGE_REPOSITORIES", "foreign-project")
    monkeypatch.setenv("IUSENTRA_DOCKER_ROLLBACK_IMAGE_FILE", "/unverified/location")
    monkeypatch.setenv("IUSENTRA_DOCKER_KEEP_REFS", "iusentra-app:" + "d" * 40)
    result = cleanup.cleanup(repository, SHA)
    assert result["ok"] and not result["cleanup_complete"]
    cache = result["after"]["cache"]
    assert (cache["count"], cache["bytes"], cache["reclaimable_count"], cache["reclaimable_bytes"]) == (2, 3072, 1, 1024)
    assert cache["attributed_ids"] == [] and cache["status"] == "preserved_unattributed"
    env = next(env for args, env in docker.calls if args[0] == "bash")
    assert env["IUSENTRA_DOCKER_CACHE_IDS"] == ""
    assert "IUSENTRA_DOCKER_IMAGE_REPOSITORIES" not in env
    assert "IUSENTRA_DOCKER_ROLLBACK_IMAGE_FILE" not in env
    assert env["IUSENTRA_DOCKER_KEEP_REFS"] == "iusentra-app:" + "d" * 40
    assert not any("prune" in args for args, _ in docker.calls)
    assert "private build argument" not in json.dumps(result)


@pytest.mark.parametrize("problem", ["quick_check", "digest", "count", "size", "extra_snapshot", "symlink"])
def test_invalid_backup_prevents_cleanup(repository, docker, problem):
    path = manifest_path(repository)
    manifest = json.loads(path.read_text())
    if problem == "quick_check":
        manifest["entries"][0]["quick_check"] = "corrupt"
    elif problem == "digest":
        manifest["entries"][0]["sha256"] = "not-a-hash"
    elif problem == "count":
        manifest["database_count"] = 2
    elif problem == "size":
        manifest["entries"][0]["backup_bytes"] += 1
    elif problem == "extra_snapshot":
        (path.parent.parent / "iusentra-structured-older").mkdir()
    else:
        database = path.parent / "synthetic-study/studio.db"
        database.rename(database.with_suffix(".original"))
        database.symlink_to(database.with_suffix(".original"))
    path.write_text(json.dumps(manifest))
    result = cleanup.cleanup(repository, SHA)
    assert not result["ok"] and not result["cleanup_attempted"]
    assert not docker.removed


def test_supplemental_index_is_checked_without_following_source_paths(repository, docker):
    path = manifest_path(repository)
    supplemental = path.parent / "supplemental-technical"
    supplemental.mkdir()
    evidence = supplemental / "evidence.txt"
    evidence.write_bytes(b"synthetic technical evidence")
    index = supplemental / "preservation-index.json"
    index.write_text(json.dumps({"schema_version": 1, "files": [
        {"stored": "supplemental-technical/evidence.txt", "bytes": evidence.stat().st_size,
         "source": "/must-not-open-a-real-archive", "sha256": hashlib.sha256(evidence.read_bytes()).hexdigest()}]}))
    manifest = json.loads(path.read_text())
    manifest["supplemental_technical"] = {"index": "supplemental-technical/preservation-index.json",
                                         "index_sha256": hashlib.sha256(index.read_bytes()).hexdigest()}
    path.write_text(json.dumps(manifest))
    assert cleanup.cleanup(repository, SHA)["ok"]
    docker.removed = False
    index.write_text("{}")
    result = cleanup.cleanup(repository, SHA)
    assert not result["ok"] and result["errors"] == ["backup_supplemental_index_mismatch"]
    assert not docker.removed


def test_temporary_and_legacy_copies_are_reported_but_not_deleted(repository, docker):
    temporary = repository.parent / "tmp-backup-snapshot"
    temporary.mkdir()
    sample = temporary / "unknown-copy"
    sample.write_text("preserve")
    legacy = repository.parent / "backups/studio-legale-synthetic-studio-old.db"
    legacy.write_text("preserve")
    result = cleanup.cleanup(repository, SHA)
    assert result["ok"] and not result["cleanup_complete"]
    assert result["backup"]["temporary_snapshot"] == "retained_unverified"
    assert result["backup"]["legacy_copies_retained"] == 1
    assert sample.read_text() == legacy.read_text() == "preserve"


@pytest.mark.parametrize("bad_inventory", [None, [{"ID": "bad", "Size": "1", "Reclaimable": True}],
                                             [{"ID": "unknowncache123456", "Size": "1GB", "Reclaimable": True}]])
def test_cache_inventory_errors_are_reported_and_do_not_delete(repository, docker, bad_inventory):
    docker.cache_error = bad_inventory is None
    docker.cache = bad_inventory or []
    result = cleanup.cleanup(repository, SHA)
    assert not result["ok"] and not result["cleanup_attempted"]
    assert result["before"]["cache"]["status"] == "error"
    assert result["before"]["cache"]["error"]
    assert not docker.removed


def test_image_cleanup_failure_has_after_inventory(repository, docker):
    docker.cleanup_error = True
    result = cleanup.cleanup(repository, SHA)
    assert not result["ok"] and result["cleanup_attempted"]
    assert result["errors"] == ["command_failed:bash"]
    assert result["before"]["image_count"] == 2 and result["after"]["image_count"] == 1


def configured_translation(repository, docker):
    directory = repository.parent / "data/runtime/traduzione"
    directory.mkdir(parents=True)
    docker.translation = {"entrypoint": ["python", "/app/deploy/translation/run_verified_worker.py"],
                          "cmd": ["--model", "/model/synthetic.gguf"],
                          "mounts": [{"Type": "bind", "Source": str(directory), "Destination": "/run/translation"}]}
    return directory / "motore.sock"


def test_only_verified_translation_mount_is_eligible(repository, docker):
    path = configured_translation(repository, docker)
    assert cleanup.translation_socket("app") == path
    docker.translation["mounts"][0]["Source"] = "/run"
    result = cleanup.cleanup(repository, SHA)
    assert not result["ok"] and result["errors"] == ["translation_mount_unverified"]
    assert not docker.removed


def test_missing_socket_does_not_create_directory_or_lock(tmp_path):
    path = tmp_path / "absent/motore.sock"
    assert cleanup.clean_socket(path) == {"status": "absent"}
    assert not path.parent.exists()


class Probe:
    """Probe sintetico: inode, lstat e flock restano quelli reali del filesystem."""
    def __init__(self, connect):
        self.connect = connect

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def settimeout(self, value):
        pass


def refused(address):
    raise ConnectionRefusedError


def test_refused_orphan_socket_is_removed_under_lock(repository, docker, monkeypatch):
    path = configured_translation(repository, docker)
    os.mknod(path, stat.S_IFSOCK | 0o600)
    monkeypatch.setattr(cleanup.socket, "socket", lambda *args: Probe(refused))
    result = cleanup.cleanup(repository, SHA)
    assert result["ok"] and result["socket"]["status"] == "removed_orphan"
    assert not path.exists()
    assert (path.parent / "worker.lock").exists()


def test_active_and_locked_socket_are_preserved(tmp_path, monkeypatch):
    path = tmp_path / "motore.sock"
    os.mknod(path, stat.S_IFSOCK | 0o600)
    monkeypatch.setattr(cleanup.socket, "socket", lambda *args: Probe(lambda address: None))
    assert cleanup.clean_socket(path)["status"] == "active_preserved"
    with cleanup.locked(tmp_path / "worker.lock"):
        assert cleanup.clean_socket(path)["status"] == "locked_preserved"
    assert path.exists()


@pytest.mark.parametrize("symlink", [False, True])
def test_non_socket_and_symlink_are_never_removed(tmp_path, symlink):
    path = tmp_path / "motore.sock"
    target = tmp_path / "preserve"
    target.write_text("synthetic")
    if symlink:
        path.symlink_to(target)
    else:
        path.write_text("synthetic")
    with pytest.raises(cleanup.CleanupError):
        cleanup.clean_socket(path)
    assert path.exists() and target.read_text() == "synthetic"


def test_socket_replaced_during_probe_is_preserved(tmp_path, monkeypatch):
    path, replacement = tmp_path / "motore.sock", tmp_path / "replacement.sock"
    for location in (path, replacement):
        os.mknod(location, stat.S_IFSOCK | 0o600)
    replacement_inode = replacement.lstat().st_ino

    def replace_before_refusal(address):
        replacement.replace(path)
        raise ConnectionRefusedError

    monkeypatch.setattr(cleanup.socket, "socket", lambda *args: Probe(replace_before_refusal))
    with pytest.raises(cleanup.CleanupError, match="translation_socket_changed"):
        cleanup.clean_socket(path)
    assert path.lstat().st_ino == replacement_inode


def test_failure_still_writes_private_json_receipt(repository, docker, tmp_path, capsys):
    docker.head = "c" * 40
    report = tmp_path / "receipt.json"
    assert cleanup.main(["--repo", str(repository), "--expected-sha", SHA, "--report", str(report)]) == 1
    saved = json.loads(report.read_text())
    assert saved == json.loads(capsys.readouterr().out)
    assert saved["errors"] == ["repository_sha_mismatch"]
    assert report.stat().st_mode & 0o777 == 0o600


def test_command_error_does_not_disclose_output(monkeypatch):
    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, args[0], output="private-data", stderr="secret-value")

    monkeypatch.setattr(cleanup.subprocess, "run", fail)
    with pytest.raises(cleanup.CleanupError, match="^command_failed:docker$"):
        cleanup.command(["docker", "inspect"])


@pytest.mark.parametrize("value", [None, [], "malformed"])
def test_non_object_manifest_is_a_json_failure(repository, docker, value):
    manifest_path(repository).write_text(json.dumps(value))
    result = cleanup.cleanup(repository, SHA)
    assert not result["ok"] and result["errors"] == ["backup_manifest_invalid"]
    assert not docker.removed


def test_symlink_report_is_not_followed(repository, docker, tmp_path, capsys):
    existing = tmp_path / "existing.json"
    existing.write_text("preserve")
    report = tmp_path / "receipt.json"
    report.symlink_to(existing)
    assert cleanup.main(["--repo", str(repository), "--expected-sha", SHA, "--report", str(report)]) == 1
    result = json.loads(capsys.readouterr().out)
    assert not result["ok"] and "report_write_failed" in result["errors"]
    assert existing.read_text() == "preserve"


def test_unexpected_socket_probe_error_never_unlinks(tmp_path, monkeypatch):
    path = tmp_path / "motore.sock"
    os.mknod(path, stat.S_IFSOCK | 0o600)

    def denied(address):
        raise PermissionError("synthetic denial")

    monkeypatch.setattr(cleanup.socket, "socket", lambda *args: Probe(denied))
    with pytest.raises(PermissionError):
        cleanup.clean_socket(path)
    assert path.exists()
