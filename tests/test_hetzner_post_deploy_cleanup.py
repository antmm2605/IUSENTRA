"""Ricevute e guardie della manutenzione: solo Docker finto e file temporanei."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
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
        services = ("app", "static-assets", "scheduler-worker", "ocr-worker")
        self.health = dict.fromkeys(services, "healthy")
        self.images = dict.fromkeys(services, "iusentra-app:" + SHA)
        self.image_ids = dict.fromkeys(services, IMAGE_ID)
        self.absent = set()
        self.duplicate = set()
        self.labels_by_image = {}
        self.source_mismatch_services = set()
        self.running = True
        self.cache = []
        self.cache_error = False
        self.docker_context = "default"
        self.docker_endpoint = "unix:///var/run/docker.sock"
        self.cleanup_error = False
        self.removed = False
        self.translation = None
        self.labels = {"org.opencontainers.image.version": "1.2.3"}
        self.source_mismatch = False
        self.dirty = False
        self.app_mounts = [{"Type": "bind", "Source": str(repo.parent / "data"), "Destination": "/data"}]

    def __call__(self, args, *, env=None):
        self.calls.append((args, env))
        if args == ["docker", "context", "show"]:
            return self.docker_context
        if args[:3] == ["docker", "context", "inspect"]:
            return json.dumps(self.docker_endpoint)
        if args[:3] == ["docker", "--context", self.docker_context]:
            assert args[3:6] == ["buildx", "--builder", self.docker_context]
            args = ["docker", "buildx", *args[6:]]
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
                return json.dumps(self.labels_by_image.get(args[3], self.labels))
            return IMAGE_ID
        if args[:2] == ["docker", "exec"]:
            hashes = {name: hashlib.sha256((self.repo / name).read_bytes()).hexdigest() for name in cleanup.SOURCE_FILES}
            if self.source_mismatch or args[2] in self.source_mismatch_services:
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
            if service in self.absent:
                return ""
            if service in self.duplicate:
                return service + "\n" + service + "-duplicate"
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
    assert result["after"]["cache"]["builder"] == "default"
    assert any(args[:6] == ["docker", "--context", "default", "buildx", "--builder", "default"]
               for args, _ in docker.calls)


@pytest.mark.parametrize("problem", ["invalid_context", "remote_endpoint"])
def test_cache_inventory_rejects_an_unverified_daemon(repository, docker, problem):
    if problem == "invalid_context":
        docker.docker_context = "untrusted context"
    else:
        docker.docker_endpoint = "ssh://different-server"
    result = cleanup.cleanup(repository, SHA)
    assert not result["ok"] and not result["cleanup_attempted"]
    assert result["before"]["cache"]["status"] == "error"
    assert not any("du" in args or args[0] == "bash" for args, _ in docker.calls)


@pytest.mark.parametrize("phase", ["preflight", "postdeploy"])
@pytest.mark.parametrize("remote_exit", [0, 17])
def test_cache_workflow_keeps_the_receipt_and_remote_exit(tmp_path, phase, remote_exit):
    import yaml

    if not shutil.which("bash"):
        pytest.skip("bash non disponibile")
    root = Path(__file__).resolve().parents[1]
    workflow = yaml.safe_load((root / ".github/workflows/deploy-hetzner.yml").read_text())
    steps = next(iter(workflow["jobs"].values()))["steps"]
    by_id = {step.get("id"): step for step in steps}
    step = by_id["cache_" + phase]
    assert "steps.gate.outputs.superato != 'true'" in step["if"]
    assert steps.index(by_id["current"]) < steps.index(by_id["cache_preflight"])
    assert steps.index(by_id["cache_preflight"]) < next(i for i, item in enumerate(steps)
                                                       if item.get("name") == "Backup preventivo")
    assert steps.index(by_id["cache_postdeploy"]) < steps.index(by_id["cleanup_report"])
    assert "success()" in by_id["cache_postdeploy"]["if"]

    runner, server, remote, binaries = (tmp_path / name for name in ("runner", "server", "remote", "bin"))
    for path in (runner, server / "repo", remote, binaries):
        path.mkdir(parents=True)
    untouched = server / "backups" / "keep.db"
    untouched.parent.mkdir()
    untouched.write_bytes(b"synthetic existing backup")
    helper_source = '''import argparse, json, os
from pathlib import Path
p = argparse.ArgumentParser()
p.add_argument("--phase", required=True)
p.add_argument("--expected-sha", required=True)
p.add_argument("--repo")
p.add_argument("--report", required=True)
a = p.parse_args()
Path(a.report).write_text(json.dumps({"phase": a.phase, "expected_sha": a.expected_sha}))
raise SystemExit(int(os.environ["TEST_REMOTE_EXIT"]))
'''
    for base in (runner, server / "repo"):
        helper = base / "deploy/hetzner/cleanup_build_cache.py"
        helper.parent.mkdir(parents=True)
        helper.write_text(helper_source)
    ssh = binaries / "ssh"
    ssh.write_text('#!/bin/sh\nfor remote_command; do :; done\nexec bash -c "$remote_command"\n')
    ssh.chmod(0o700)
    scp = binaries / "scp"
    scp.write_text('''#!/usr/bin/env python3
import shutil, sys
def local(value):
    return value.split(":", 1)[1] if value.startswith("tester@synthetic:") else value
shutil.copyfile(local(sys.argv[-2]), local(sys.argv[-1]))
''')
    scp.chmod(0o700)
    command = step["run"].replace("/opt/iusentra", str(server))
    command = command.replace("/tmp/iusentra-cache-cleanup-", str(remote / "iusentra-cache-cleanup-"))
    env = dict(os.environ, PATH=str(binaries) + os.pathsep + os.environ["PATH"],
               GITHUB_SHA=SHA, GITHUB_RUN_ID="123", GITHUB_RUN_ATTEMPT="2",
               HETZNER_USER="tester", HETZNER_HOST="synthetic", TEST_REMOTE_EXIT=str(remote_exit))
    result = subprocess.run(["bash", "-c", command], cwd=runner, env=env,
                            text=True, capture_output=True, check=False)
    assert result.returncode == remote_exit, result.stderr
    receipt = json.loads((runner / "artifacts/deploy" / f"build-cache-{phase}.json").read_text())
    assert receipt == {"phase": phase, "expected_sha": SHA}
    assert (server / f"build-cache-{phase}-{SHA}-123-2.json").exists()
    assert not list(remote.iterdir())
    assert untouched.read_bytes() == b"synthetic existing backup"


def test_cache_workflow_rejects_bad_revision_before_ssh(tmp_path):
    import yaml

    if not shutil.which("bash"):
        pytest.skip("bash non disponibile")
    root = Path(__file__).resolve().parents[1]
    workflow = yaml.safe_load((root / ".github/workflows/deploy-hetzner.yml").read_text())
    step = next(step for job in workflow["jobs"].values() for step in job["steps"]
                if step.get("id") == "cache_preflight")
    result = subprocess.run(["bash", "-c", step["run"]], cwd=tmp_path,
                            env=dict(os.environ, GITHUB_SHA="not-a-revision"),
                            text=True, capture_output=True, check=False)
    assert result.returncode != 0
    assert not list(tmp_path.iterdir())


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
    docker.images.update({"app": "iusentra-app", "static-assets": "iusentra-app:latest"})
    result = cleanup.cleanup(repository, SHA)
    assert result["ok"]
    assert result["runtime_before"]["verification_method"] == "compose_source_hashes"
    assert result["runtime_before"]["version"] == "1.2.3"
    assert set(result["runtime_before"]["source_hashes"]) == set(cleanup.SOURCE_FILES)


@pytest.mark.parametrize("problem", ["version", "revision", "source", "dirty", "malformed_labels"])
def test_compose_mismatch_blocks_every_deletion(repository, docker, problem):
    docker.images.update({"app": "iusentra-app", "static-assets": "iusentra-app"})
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


@pytest.mark.parametrize("size,estimated", [("1024", False), ("1.024kB", True)])
def test_unknown_cache_never_becomes_an_authorized_prune(repository, docker, monkeypatch, size, estimated):
    docker.cache = [{"ID": "unknowncache123456", "Size": size, "Reclaimable": True,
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
    assert cache["bytes_estimated"] is cache["reclaimable_bytes_estimated"] is estimated
    assert cache["records"][0]["bytes_estimated"] is estimated
    assert isinstance(result["after"]["free_bytes"], int)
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
                                             [{"ID": "unknowncache123456", "Size": "1GiB", "Reclaimable": True}],
                                             [{"ID": "unknowncache123456", "Size": True, "Reclaimable": True}],
                                             [{"ID": "unknowncache123456", "Size": "1GB", "Reclaimable": "true"}]])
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


@pytest.mark.parametrize("residual", ["none", "cache", "temporary", "legacy"])
def test_cli_pipeline_reports_incomplete_cleanup_without_removing_residuals(repository, tmp_path, residual):
    preserved = [manifest_path(repository), manifest_path(repository).parent / "synthetic-study/studio.db"]
    if residual == "temporary":
        candidate = repository.parent / "tmp-backup-snapshot/unknown-copy.bin"
        candidate.parent.mkdir()
        candidate.write_bytes(b"synthetic unverified backup")
        preserved.append(candidate)
    elif residual == "legacy":
        candidate = repository.parent / "backups/studio-legale-synthetic-studio-old.db"
        candidate.write_bytes(b"synthetic legacy backup")
        preserved.append(candidate)
    before = {path: (path.read_bytes(), path.stat().st_ino, path.stat().st_mtime_ns) for path in preserved}
    runner = tmp_path / "cleanup_cli_fixture.py"
    runner.write_text("""
import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("cleanup_cli_fixture", sys.argv[1])
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
docker = fixture.Docker(Path(sys.argv[2]))
if sys.argv[3] == "cache":
    docker.cache = [{"ID": "unattributedcache123", "Size": 1024, "Reclaimable": True}]
fixture.cleanup.command = docker
raise SystemExit(fixture.cleanup.main(sys.argv[4:]))
""", encoding="utf-8")
    report = tmp_path / "receipt.json"
    captured = tmp_path / "pipeline.json"
    result = subprocess.run(
        ["bash", "-o", "pipefail", "-c", '"$@" | tee "$CAPTURE"', "cleanup-cli",
         sys.executable, str(runner), str(Path(__file__)), str(repository), residual,
         "--repo", str(repository), "--expected-sha", SHA, "--report", str(report)],
        env=dict(os.environ, CAPTURE=str(captured)), capture_output=True, text=True, check=False, timeout=15,
    )
    assert result.returncode == (0 if residual == "none" else 1), result.stderr
    saved = json.loads(report.read_text())
    assert saved == json.loads(captured.read_text()) == json.loads(result.stdout)
    assert saved["ok"] is True and saved["errors"] == []
    assert saved["cleanup_complete"] is (residual == "none")
    assert saved["runtime_before"] == saved["runtime_after"]
    assert report.stat().st_mode & 0o777 == 0o600
    assert {path: (path.read_bytes(), path.stat().st_ino, path.stat().st_mtime_ns) for path in preserved} == before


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


def test_missing_shared_cache_parser_blocks_cleanup(repository, docker, monkeypatch, tmp_path):
    monkeypatch.setattr(cleanup, "__file__", str(tmp_path / "isolated" / "post_deploy_cleanup.py"))
    result = cleanup.cleanup(repository, SHA)
    assert not result["ok"] and not result["cleanup_attempted"] and not docker.removed
    assert result["before"]["cache"]["error"] == "cache_parser_unavailable"
    assert not any("prune" in args for args, _ in docker.calls)


@pytest.mark.parametrize("kind", ["absent", "directory", "file", "directory_symlink", "dangling_symlink"])
def test_deploy_preserves_unverified_snapshot_and_receipt_remains_incomplete(repository, docker, tmp_path, kind):
    bash = shutil.which("bash")
    assert bash is not None, "Bash richiesto per verificare la sezione reale del deploy"
    temporary = repository.parent / "tmp-backup-snapshot"
    protected = tmp_path / "independent-backup"
    protected.mkdir()
    original = protected / "original.bin"
    original.write_bytes(b"synthetic original backup")
    if kind == "directory":
        temporary.mkdir()
        (temporary / "unknown-copy.bin").write_bytes(b"synthetic unverified copy")
    elif kind == "file":
        temporary.write_bytes(b"synthetic unverified copy")
    elif kind == "directory_symlink":
        temporary.symlink_to(protected, target_is_directory=True)
    elif kind == "dangling_symlink":
        temporary.symlink_to(tmp_path / "missing-backup", target_is_directory=True)
    before = temporary.lstat() if os.path.lexists(temporary) else None
    image_cleanup = repository / "deploy/hetzner/cleanup_docker_images.sh"
    image_cleanup.write_text("echo 'fixture image cleanup'\n", encoding="utf-8")
    script = SOURCE.with_name("deploy.sh").read_text(encoding="utf-8")
    start = script.index('echo "Pulizia immagini IUSENTRA obsolete e cache build Docker rigenerabile..."')
    end = script.index("# 9. Cron backup automatico", start)
    result = subprocess.run([bash, "-c", "set -euo pipefail\n" + script[start:end]],
                            env={**os.environ, "IUSENTRA_HOME": str(repository.parent), "REPO_DIR": str(repository)},
                            capture_output=True, text=True, check=False, timeout=10)
    assert result.returncode == 0, result.stderr
    assert "fixture image cleanup" in result.stdout
    assert original.read_bytes() == b"synthetic original backup"
    assert os.path.lexists(temporary) is (kind != "absent")
    if before is not None:
        after = temporary.lstat()
        assert (before.st_ino, before.st_mtime_ns, before.st_size) == (after.st_ino, after.st_mtime_ns, after.st_size)
        assert "Snapshot temporaneo non verificato conservato" in result.stdout
    if kind == "directory":
        assert (temporary / "unknown-copy.bin").read_bytes() == b"synthetic unverified copy"
    elif kind == "file":
        assert temporary.read_bytes() == b"synthetic unverified copy"
    elif kind.endswith("symlink"):
        assert temporary.is_symlink()
    report = cleanup.cleanup(repository, SHA)
    assert report["ok"] is True
    assert report["cleanup_complete"] is (kind == "absent")
    assert report["backup"]["temporary_snapshot"] == ("absent" if kind == "absent" else "retained_unverified")
    assert os.path.lexists(temporary) is (kind != "absent")
    assert original.read_bytes() == b"synthetic original backup"


@pytest.mark.parametrize("service", ["scheduler-worker", "ocr-worker"])
@pytest.mark.parametrize("problem,code", [
    ("missing", "container_count"), ("duplicate", "container_count"),
    ("unhealthy", "container_unhealthy"), ("starting", "container_unhealthy"),
    ("other_sha", "container_image_mismatch"), ("same_tag_other_id", "image_tag_id_mismatch"),
])
def test_every_worker_must_match_the_release_before_cleanup(repository, docker, service, problem, code):
    if problem == "missing":
        docker.absent.add(service)
    elif problem == "duplicate":
        docker.duplicate.add(service)
    elif problem in ("unhealthy", "starting"):
        docker.health[service] = problem
    elif problem == "other_sha":
        docker.images[service] = "iusentra-app:" + "c" * 40
    else:
        docker.image_ids[service] = "sha256:" + "c" * 64
    manifest = manifest_path(repository)
    before = manifest.read_bytes(), manifest.stat().st_mtime_ns
    result = cleanup.cleanup(repository, SHA)
    assert not result["ok"] and not result["cleanup_attempted"]
    assert result["errors"] == [code + ":" + service]
    assert not docker.removed and not any("prune" in args for args, _ in docker.calls)
    assert (manifest.read_bytes(), manifest.stat().st_mtime_ns) == before


def compose_workers(docker):
    for service, digest in (("scheduler-worker", "c"), ("ocr-worker", "d")):
        docker.images[service] = "iusentra-" + service
        docker.image_ids[service] = "sha256:" + digest * 64


def test_native_compose_worker_tags_are_verified_inside_each_container(repository, docker):
    import yaml

    compose = yaml.safe_load((SOURCE.parent / "docker-compose.hetzner.yml").read_text())["services"]
    compose_workers(docker)
    result = cleanup.cleanup(repository, SHA)
    assert result["ok"] and result["runtime_before"] == result["runtime_after"]
    for service in ("app", "static-assets", "scheduler-worker", "ocr-worker"):
        assert compose[service]["healthcheck"]["test"]
        assert result["runtime_before"][service]["health"] == "healthy"
    for service in ("scheduler-worker", "ocr-worker"):
        assert compose[service]["image"] == "${IUSENTRA_APP_IMAGE:-iusentra-" + service + "}"
        assert result["runtime_before"][service]["verification_method"] == "compose_source_hashes"
        assert any(args[:3] == ["docker", "exec", service] for args, _ in docker.calls)
    assert set(result["runtime_before"]["source_services"]) == {"scheduler-worker", "ocr-worker"}
    assert {"pct/ocr_worker.py", "pct/scheduler_worker.py", "pct/registro_letture/repository.py",
            "web/services/archivio_letture_runtime.py"} <= set(result["runtime_before"]["source_hashes"])


@pytest.mark.parametrize("service", ["scheduler-worker", "ocr-worker"])
@pytest.mark.parametrize("problem,code", [
    ("source", "container_source_mismatch"), ("revision", "image_revision_mismatch"),
    ("version", "image_version_mismatch"),
])
def test_native_worker_provenance_cannot_hide_behind_healthy_app(repository, docker, service, problem, code):
    compose_workers(docker)
    if problem == "source":
        docker.source_mismatch_services.add(service)
    else:
        labels = dict(docker.labels)
        labels["org.opencontainers.image." + problem] = "0.0.0" if problem == "version" else "c" * 40
        docker.labels_by_image[docker.image_ids[service]] = labels
    result = cleanup.cleanup(repository, SHA)
    assert not result["ok"] and not result["cleanup_attempted"] and not docker.removed
    assert result["errors"] == [code + ":" + service]
