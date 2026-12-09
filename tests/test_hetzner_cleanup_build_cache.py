"""Manutenzione cache: daemon sintetico, nessun accesso a Docker o archivi reali."""
from __future__ import annotations

import copy
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.name == "nt", reason="manutenzione del server Linux")
SOURCE = Path(__file__).resolve().parents[1] / "deploy/hetzner/cleanup_build_cache.py"
SPEC = importlib.util.spec_from_file_location("cleanup_build_cache", SOURCE)
cleanup = importlib.util.module_from_spec(SPEC)
if os.name != "nt":
    SPEC.loader.exec_module(cleanup)
TARGET, CURRENT = "a" * 40, "b" * 40
IMAGE = "sha256:" + "c" * 64


class Docker:
    def __init__(self, repo):
        self.repo, self.calls, self.pruned = repo, [], False
        self.head, self.host = CURRENT, "unix:///var/run/docker.sock"
        self.origin = "https://github.com/antmm2605/IUSENTRA.git"
        self.history, self.history_details = [], {}
        self.history_error = None
        self.prune_error = False
        self.cache_error_after = False
        self.runtime_change = False
        self.remove_image = False
        self.items = [{"id": character * 64, "image_id": IMAGE, "image": "iusentra-app:" + CURRENT,
                       "name": "iusentra-" + service, "project": "iusentra", "service": service,
                       "component": "", "running": True, "health": "healthy", "data": str(repo.parent / "data"),
                       "translation": False, "socket_dir": ""}
                      for character, service in (("d", "app"), ("e", "static-assets"))]

    def __call__(self, args):
        self.calls.append(args)
        if args[:3] == ["git", "-C", str(self.repo)]:
            return self.head if args[-2:] == ["rev-parse", "HEAD"] else self.origin
        if args == ["docker", "context", "show"]:
            return "default"
        if args[:3] == ["docker", "context", "inspect"]:
            return json.dumps(self.host)
        if args == ["docker", "info", "--format", "{{.ID}}"]:
            return "daemon-local"
        assert args[:3] == ["docker", "--context", "default"], args
        tail = args[3:]
        if tail[:1] == ["info"]:
            return "daemon-local" if tail[-1] == "{{.ID}}" else json.dumps({"id": "daemon-local", "root": str(self.repo.parent)})
        if tail == ["ps", "-aq", "--no-trunc"]:
            return "\n".join(item["id"] for item in self.items)
        if tail[:2] == ["container", "inspect"]:
            items = copy.deepcopy(self.items)
            if self.pruned and self.runtime_change:
                items[0]["health"] = "unhealthy"
            return "\n".join(json.dumps(item) for item in items if item["id"] in tail)
        if tail == ["image", "ls", "-aq", "--no-trunc"]:
            return IMAGE if not (self.pruned and self.remove_image) else ""
        if tail == ["volume", "ls", "-q"]:
            return "iusentra_data\niusentra_cache"
        assert tail[:3] == ["buildx", "--builder", "default"], tail
        sub = tail[3:]
        if sub == ["du", "--format=json"]:
            if self.pruned and self.cache_error_after:
                raise cleanup.CleanupError("cache_read_failed")
            records = [{"ID": "activecache123456", "Size": "1024", "Reclaimable": False}]
            if not self.pruned:
                records.append({"ID": "unusedcache123456", "Size": "2048", "Reclaimable": True})
            return "\n".join(json.dumps(item) for item in records)
        if sub == ["history", "ls", "--format=json", "--no-trunc"]:
            if self.history_error:
                raise self.history_error
            return json.dumps(self.history)
        if sub[:2] == ["history", "inspect"]:
            result = self.history_details[sub[2]]
            if isinstance(result, Exception):
                raise result
            return json.dumps(result)
        if sub == ["prune", "--all", "--force"]:
            self.pruned = True
            if self.prune_error:
                raise cleanup.CleanupError("command_failed:docker:exit_17")
            return "Total reclaimed space: 2kB"
        raise AssertionError(args)

    def add_history(self, **fields):
        ref = "default/default/historyrecord12345"
        self.history = [{"ref": ref, "status": fields.pop("status", "completed")}]
        self.history_details[ref] = {"context": str(self.repo), "repository": self.origin, "revision": CURRENT, **fields}


@pytest.fixture
def engine(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    for name in ("DOCKER_HOST", "DOCKER_CONTEXT", "BUILDX_BUILDER"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BUILDX_CONFIG", str(tmp_path / "buildx"))
    return Docker(repo)


def perform(engine, phase="preflight", processes=0):
    return cleanup.cleanup(engine.repo, TARGET, phase, execute=engine, processes=lambda: processes)


def test_preflight_pins_current_release_and_prunes_only_unused_cache(engine):
    engine.add_history()
    report = perform(engine)
    assert report["ok"] and report["cleanup_complete"] and report["cleanup_attempted"]
    assert report["target_sha"] == TARGET and report["runtime_before"]["git_head"] == CURRENT
    assert report["runtime_before"] == report["runtime_after"]
    assert report["before"]["cache"]["reclaimable_bytes"] == 2048
    assert report["after"]["cache"]["reclaimable_count"] == 0
    assert report["after"]["cache"]["count"] == 1  # Cache attiva preservata.
    assert report["resources_preserved"] and report["before"]["resources"] == report["after"]["resources"]
    assert report["command"] == ["docker", "--context", "default", "buildx", "--builder", "default", "prune", "--all", "--force"]
    assert sum("prune" in call for call in engine.calls) == 1
    assert not any(word in call for call in engine.calls for word in ("rm", "rmi", "stop", "restart", "system"))


@pytest.mark.parametrize("phase,head,success", [("postdeploy", TARGET, True), ("postdeploy", CURRENT, False)])
def test_postdeploy_requires_target_sha(engine, phase, head, success):
    engine.head = head
    report = perform(engine, phase)
    assert report["ok"] is success and engine.pruned is success
    if not success:
        assert report["errors"] == ["repository_sha_mismatch"]


@pytest.mark.parametrize("cause", ["foreign_container", "foreign_history", "active_history", "active_client", "unhealthy", "different_image"])
def test_scope_and_runtime_block_before_any_mutation(engine, cause):
    if cause == "foreign_container":
        engine.items.append({**engine.items[0], "id": "f" * 64, "project": "other-client", "service": "web"})
    if cause == "foreign_history":
        engine.add_history(repository="https://github.com/another/project.git")
    if cause == "active_history":
        engine.add_history(status="running")
    if cause == "unhealthy":
        engine.items[0]["health"] = "unhealthy"
    if cause == "different_image":
        engine.items[1]["image_id"] = "sha256:" + "f" * 64
    report = perform(engine, processes=1 if cause == "active_client" else 0)
    assert not report["ok"] and not report["cleanup_attempted"] and not engine.pruned
    assert report["errors"]
    assert not any("prune" in call for call in engine.calls)


def test_governed_management_openga_translation_and_builder_infrastructure(engine):
    extras = [
        {"project": "iusentra-management", "name": "iusentra-portainer", "image": "portainer/portainer-ce:2.45"},
        {"project": "", "name": "iusentra-openga-" + CURRENT[:12], "image": "iusentra-openga:" + CURRENT, "component": "openga"},
        {"project": "translation", "service": "translation", "translation": True,
         "socket_dir": str(engine.repo.parent / "data/runtime/traduzione")},
        {"project": "", "name": "buildx_buildkit_local0", "image": "moby/buildkit:buildx-stable-1"},
    ]
    for index, fields in enumerate(extras, 1):
        engine.items.append({**engine.items[0], "id": str(index) * 64, "service": "worker", **fields})
    report = perform(engine)
    assert report["ok"] and report["stack"]["foreign_or_unverified_count"] == 0
    assert set(report["stack"]["categories"]) == {"iusentra", "iusentra-management", "openga", "translation", "buildkit_infrastructure"}


@pytest.mark.parametrize("where", ["ls", "inspect"])
@pytest.mark.parametrize("unsupported", [True, False])
def test_history_unsupported_is_explicit_but_real_errors_block(engine, where, unsupported):
    error = cleanup.HistoryUnavailable("build_history_unsupported") if unsupported else cleanup.CleanupError("command_failed:docker:exit_1")
    if where == "ls":
        engine.history_error = error
    else:
        engine.add_history()
        engine.history_details[engine.history[0]["ref"]] = error
    report = perform(engine)
    assert report["ok"] is unsupported and engine.pruned is unsupported
    if unsupported:
        assert report["history"].get("error") == "build_history_unsupported" or report["history"].get("details_unsupported") == 1


@pytest.mark.parametrize("failure", ["prune_error", "cache_error_after", "runtime_change", "remove_image"])
def test_failures_preserve_receipt_and_independent_after_checks(engine, failure):
    setattr(engine, failure, True)
    report = perform(engine)
    assert not report["ok"] and report["cleanup_attempted"] and report["errors"]
    if failure == "cache_error_after":
        assert report["runtime_after"] == report["runtime_before"]
    elif failure == "runtime_change":
        assert report["after"]["cache"]["reclaimable_count"] == 0
    else:
        assert report["after"] and report["runtime_after"]
    if failure == "remove_image":
        assert report["resources_preserved"] is False


def test_nonlocal_daemon_never_contacted(engine):
    engine.host = "ssh://remote-host"
    report = perform(engine)
    assert report["errors"] == ["docker_daemon_not_local"] and not engine.pruned
    assert not any("info" in call or "buildx" in call for call in engine.calls)


def test_descriptor_cannot_shadow_daemon_builder(engine):
    path = engine.repo.parent / "buildx/instances/default"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"Name": "default", "Driver": "docker-container", "Nodes": [{"Endpoint": "ssh://remote"}]}))
    report = perform(engine)
    assert report["errors"] == ["builder_does_not_match_daemon"] and not engine.pruned
    assert not any("info" in call or "buildx" in call for call in engine.calls)


def test_lock_contention_blocks_without_docker(engine):
    with cleanup.locked(engine.repo.parent / "deploy.lock"):
        report = perform(engine)
    assert not report["ok"] and report["errors"] == ["BlockingIOError"] and engine.calls == []


@pytest.mark.parametrize("stderr,unsupported", [
    ('ERROR: unknown command "history" for "buildx"', True),
    ('rpc error: code = Unimplemented desc = unknown method ListenBuildHistory', True),
    ('permission denied while connecting to the Docker daemon socket', False),
    ('cannot connect to Docker daemon', False),
])
def test_command_sanitizes_env_and_classifies_only_unsupported_history(monkeypatch, stderr, unsupported):
    monkeypatch.setenv("BUILDX_BUILDER", "remote-secret-builder")
    calls = []
    def failed(args, **kwargs):
        calls.append(kwargs)
        raise subprocess.CalledProcessError(1, args, stderr=stderr)
    monkeypatch.setattr(cleanup.subprocess, "run", failed)
    with pytest.raises(cleanup.CleanupError) as caught:
        cleanup.command(["docker", "--context", "default", "buildx", "--builder", "default", "history", "ls"])
    assert isinstance(caught.value, cleanup.HistoryUnavailable) is unsupported
    assert "BUILDX_BUILDER" not in calls[0]["env"]
    assert stderr not in str(caught.value)


def test_copied_standalone_cli_runs_outside_checkout_without_imports(tmp_path):
    path = tmp_path / "cache-cleanup.py"
    shutil.copyfile(SOURCE, path)
    result = subprocess.run([sys.executable, str(path), "--help"], capture_output=True, text=True, check=False, cwd=tmp_path)
    assert result.returncode == 0 and "--phase" in result.stdout and "--expected-sha" in result.stdout


def test_cli_writes_atomic_private_json_for_guard_failure(engine, monkeypatch, capsys):
    monkeypatch.setattr(cleanup, "command", engine)
    monkeypatch.setattr(cleanup, "active_clients", lambda: 0)
    report_path = engine.repo.parent / "receipt.json"
    result = cleanup.main(["--phase", "postdeploy", "--expected-sha", TARGET, "--repo", str(engine.repo), "--report", str(report_path)])
    report = json.loads(report_path.read_text())
    assert result == 1 and not report["ok"] and report["errors"] == ["repository_sha_mismatch"]
    assert report == json.loads(capsys.readouterr().out)
    assert report_path.stat().st_mode & 0o777 == 0o600
