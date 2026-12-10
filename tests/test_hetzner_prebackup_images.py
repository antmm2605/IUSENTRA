"""Preparazione del backup: Docker sintetico e script immagini nativo, nessun server."""
from __future__ import annotations

import copy
import json
import os
import subprocess
from pathlib import Path

import pytest

if os.name != "nt":
    from deploy.hetzner import cleanup_superseded_images as clean

pytestmark = pytest.mark.skipif(os.name == "nt", reason="manutenzione Linux del server")
TARGET, CURRENT = "a" * 40, "b" * 40
OLD_IMAGE, SUPERSEDED = "sha256:" + "b" * 64, "sha256:" + "d" * 64
ROOT = Path(__file__).resolve().parents[1]


class Daemon:
    def __init__(self, repo):
        self.repo, self.calls, self.cleanups = repo, [], 0
        self.head, self.dirty = TARGET, ""
        self.origin = "https://github.com/antmm2605/IUSENTRA.git"
        self.host, self.daemon = "unix:///var/run/docker.sock", "local-daemon"
        self.images = {OLD_IMAGE, SUPERSEDED, "sha256:" + "c" * 64}
        self.volumes = {"synthetic-volume"}
        self.items = [{"id": letter * 64, "image_id": OLD_IMAGE, "image": "iusentra-app:" + CURRENT,
                       "project": "iusentra", "service": service, "name": "iusentra-" + service,
                       "running": True, "health": "healthy", "data": str(repo.parent / "data")}
                      for letter, service in (("1", "app"), ("2", "static-assets"))]

    def __call__(self, args):
        self.calls.append(args)
        if args[:3] == ["git", "-C", str(self.repo)]:
            if args[-2:] == ["rev-parse", "HEAD"]:
                return self.head
            if args[-2:] == ["status", "--porcelain"]:
                return self.dirty
            assert args[-3:] == ["remote", "get-url", "origin"]
            return self.origin
        if args == ["docker", "context", "show"]:
            return "default"
        if args[:3] == ["docker", "context", "inspect"]:
            return json.dumps(self.host)
        if args == ["docker", "info", "--format", "{{.ID}}"]:
            return self.daemon
        assert args[:3] == ["docker", "--context", "default"], args
        tail = args[3:]
        if tail[:1] == ["info"]:
            return self.daemon if tail[-1] == "{{.ID}}" else json.dumps({"id": self.daemon, "root": str(self.repo.parent)})
        if tail == ["ps", "-aq", "--no-trunc"]:
            return "\n".join(item["id"] for item in self.items)
        if tail[:2] == ["container", "inspect"]:
            return "\n".join(json.dumps(item) for item in self.items if item["id"] in tail)
        if tail == ["image", "ls", "-aq", "--no-trunc"]:
            return "\n".join(sorted(self.images))
        if tail == ["volume", "ls", "-q"]:
            return "\n".join(sorted(self.volumes))
        raise AssertionError(args)

    def retire(self, repo, expected, context):
        assert (repo, expected, context) == (self.repo, TARGET, "default")
        contender = os.open(repo.parent / "deploy.lock", os.O_RDWR)
        try:
            with pytest.raises(BlockingIOError):
                clean.cache.fcntl.flock(contender, clean.cache.fcntl.LOCK_EX | clean.cache.fcntl.LOCK_NB)
        finally:
            os.close(contender)
        self.cleanups += 1
        self.images.remove(SUPERSEDED)
        return "Pulizia immagini IUSENTRA: rimosse=1, conservate=2\n"


@pytest.fixture
def daemon(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.setenv("BUILDX_CONFIG", str(tmp_path / "buildx"))
    for key in ("DOCKER_HOST", "DOCKER_CONTEXT"):
        monkeypatch.delenv(key, raising=False)
    return Daemon(repo)


def perform(daemon, **kwargs):
    return clean.cleanup(daemon.repo, TARGET, execute=daemon, run_cleanup=kwargs.pop("run_cleanup", daemon.retire),
                         processes=kwargs.pop("processes", lambda: 0), **kwargs)


def test_new_checkout_retires_only_superseded_images_under_lock(daemon):
    before = copy.deepcopy(daemon.items)
    report = perform(daemon)
    assert report["ok"] and report["cleanup_attempted"] and daemon.cleanups == 1
    assert report["runtime_before"]["git_head"] == TARGET
    assert report["runtime_before"]["app"]["image_id"] == OLD_IMAGE
    assert report["runtime_before"] == report["runtime_after"]
    assert report["containers_preserved"] and report["volumes_preserved"] and report["no_images_created"]
    assert daemon.items == before and OLD_IMAGE in daemon.images
    assert report["before"]["resources"]["images"]["count"] == 3
    assert report["after"]["resources"]["images"]["count"] == 2
    assert report["images"]["removed_references"] == 1
    assert isinstance(report["before"]["free_bytes"], int) and isinstance(report["after"]["docker_free_bytes"], int)


@pytest.mark.parametrize("cause", ["origin", "sha", "dirty", "remote", "unhealthy", "active"])
def test_guard_failures_do_not_start_image_cleanup(daemon, cause):
    if cause == "origin":
        daemon.origin = "https://github.com/foreign/repository"
    if cause == "sha":
        daemon.head = CURRENT
    if cause == "dirty":
        daemon.dirty = " M private-name"
    if cause == "remote":
        daemon.host = "tcp://foreign:2375"
    if cause == "unhealthy":
        daemon.items[0]["health"] = "unhealthy"
    report = perform(daemon, processes=lambda: int(cause == "active"))
    assert not report["ok"] and not report["cleanup_attempted"] and daemon.cleanups == 0
    assert SUPERSEDED in daemon.images and "private-name" not in json.dumps(report)


def test_busy_deploy_lock_blocks_before_any_docker_access(daemon):
    owner = os.open(daemon.repo.parent / "deploy.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        clean.cache.fcntl.flock(owner, clean.cache.fcntl.LOCK_EX | clean.cache.fcntl.LOCK_NB)
        report = perform(daemon)
        assert not report["ok"] and not report["cleanup_attempted"] and daemon.calls == []
    finally:
        os.close(owner)


@pytest.mark.parametrize("change", ["container", "volume", "image_added", "head", "daemon", "command_failure"])
def test_after_snapshot_does_not_claim_success_after_unexpected_changes(daemon, change):
    def retire(*args):
        output = daemon.retire(*args)
        if change == "container":
            daemon.items[0]["health"] = "unhealthy"
        if change == "volume":
            daemon.volumes.clear()
        if change == "image_added":
            daemon.images.add("sha256:" + "e" * 64)
        if change == "head":
            daemon.head = CURRENT
        if change == "daemon":
            daemon.daemon = "different-daemon"
        if change == "command_failure":
            raise clean.cache.CleanupError("image_cleanup_failed:exit_17")
        return output
    report = perform(daemon, run_cleanup=retire)
    assert not report["ok"] and report["cleanup_attempted"] and report["errors"]
    assert report["before"] and report["after"]


def test_native_script_keeps_running_stopped_rollback_target_and_pilot(tmp_path, monkeypatch):
    repo, binaries = tmp_path / "repo", tmp_path / "bin"
    (repo / "deploy/hetzner").mkdir(parents=True)
    (repo / ".git").mkdir()
    binaries.mkdir()
    (repo / "deploy/hetzner/cleanup_docker_images.sh").write_bytes(
        (ROOT / "deploy/hetzner/cleanup_docker_images.sh").read_bytes())
    (tmp_path / ".iusentra-rollback-image").write_text("iusentra-app:" + "c" * 40 + "\n")
    calls, removed = tmp_path / "calls", tmp_path / "removed"
    docker = binaries / "docker"
    docker.write_text('''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
with open(os.environ["CALLS"], "a") as f:
    f.write(json.dumps({"args": a, "context": os.environ.get("DOCKER_CONTEXT"),
        "host": os.environ.get("DOCKER_HOST"), "cache": os.environ.get("IUSENTRA_DOCKER_CACHE_IDS"),
        "repositories": os.environ.get("IUSENTRA_DOCKER_IMAGE_REPOSITORIES"),
        "rollback_override": os.environ.get("IUSENTRA_DOCKER_ROLLBACK_IMAGE_FILE")}) + "\\n")
if a == ["ps", "-aq"]:
    print("container-current container-stopped container-pilot")
elif a and a[0] == "inspect":
    print("\\n".join("sha256:" + c * 64 for c in "bfe"))
elif a and a[0] == "ps":
    print("iusentra-app:" + "b" * 40)
elif a and a[0] == "images":
    for c in "abcdf": print("iusentra-app\\t" + c * 40 + "\\tsha256:" + c * 64)
    print("iusentra-app\\toffline-pilot-integrated-r6\\tsha256:" + "e" * 64)
    print("iusentra-app\\twip\\tsha256:" + "7" * 64)
    print("foreign-app\\t" + "8" * 40 + "\\tsha256:" + "8" * 64)
    print("<none>\\t<none>\\tsha256:" + "9" * 64)
elif a[:2] == ["image", "rm"]:
    with open(os.environ["REMOVED"], "a") as f: f.write(a[2] + "\\n")
else: raise SystemExit(94)
''')
    docker.chmod(0o700)
    git = binaries / "git"
    git.write_text("#!/bin/sh\nprintf '%s\\n' '" + TARGET + "'\n")
    git.chmod(0o700)
    monkeypatch.setenv("PATH", str(binaries) + os.pathsep + os.environ["PATH"])
    for key, value in {"CALLS": str(calls), "REMOVED": str(removed), "DOCKER_HOST": "tcp://foreign:2375",
                       "DOCKER_CONTEXT": "foreign", "IUSENTRA_DOCKER_CACHE_IDS": "cache-not-authorized",
                       "IUSENTRA_DOCKER_IMAGE_REPOSITORIES": "foreign-app",
                       "IUSENTRA_DOCKER_ROLLBACK_IMAGE_FILE": str(tmp_path / "wrong-rollback"),
                       "IUSENTRA_DOCKER_KEEP_REFS": "", "EXPECTED_SHA": "d" * 40,
                       "GITHUB_SHA": "d" * 40, "RELEASE_SHA": "d" * 40}.items():
        monkeypatch.setenv(key, value)
    output = clean.native_cleanup(repo, TARGET, "default")
    # Le due immagini fuori allowlist non entrano nel conteggio della retention.
    assert "rimosse=1, conservate=6" in output
    assert removed.read_text().splitlines() == ["iusentra-app:" + "d" * 40]
    records = [json.loads(row) for row in calls.read_text().splitlines()]
    assert all(row["context"] == "default" and row["host"] is None and row["cache"] == ""
               and row["repositories"] is None and row["rollback_override"] is None for row in records)
    assert not any(word in row["args"] for row in records for word in ("--force", "-f", "prune", "volume", "stop"))


def workflow_steps():
    import yaml
    value = yaml.safe_load((ROOT / ".github/workflows/deploy-hetzner.yml").read_text())
    return next(iter(value["jobs"].values()))["steps"]


def test_workflow_runs_the_copied_candidate_sync_script_not_the_old_server_script(tmp_path):
    step = next(item for item in workflow_steps() if item.get("id") == "source_sync")
    runner, server, remote, binaries = (tmp_path / name for name in ("runner", "server", "remote", "bin"))
    for path in (runner / "deploy/hetzner", server / "repo/deploy/hetzner", remote, binaries):
        path.mkdir(parents=True)
    candidate = runner / "deploy/hetzner/deploy.sh"
    candidate.write_text('#!/bin/bash\nprintf "%s:%s:%s\\n" "$EXPECTED_SHA" "$BRANCH" "$*" > "$SYNC_TRACE"\n')
    old = server / "repo/deploy/hetzner/deploy.sh"
    old.write_text('#!/bin/bash\nprintf "old-script-ran\\n" > "$SYNC_TRACE"\nexit 97\n')
    ssh = binaries / "ssh"
    ssh.write_text('#!/bin/sh\nfor command; do :; done\nexec bash -c "$command"\n')
    ssh.chmod(0o700)
    scp = binaries / "scp"
    scp.write_text('''#!/usr/bin/env python3
import shutil, sys
shutil.copyfile(sys.argv[-2], sys.argv[-1].split(":", 1)[1])
''')
    scp.chmod(0o700)
    script = step["run"].replace("/tmp/iusentra-preflight-", str(remote / "iusentra-preflight-"))
    script = script.replace("/opt/iusentra", str(server))
    trace = tmp_path / "sync-trace"
    env = dict(os.environ, PATH=str(binaries) + os.pathsep + os.environ["PATH"],
               GITHUB_SHA=TARGET, DEPLOY_BRANCH="main", HETZNER_USER="tester", HETZNER_HOST="synthetic",
               SYNC_TRACE=str(trace))
    result = subprocess.run(["bash", "-c", script], cwd=runner, env=env,
                            capture_output=True, text=True, check=False, timeout=10)
    assert result.returncode == 0, result.stderr
    assert trace.read_text() == TARGET + ":main:--sync-only\n"
    assert not list(remote.iterdir())


@pytest.mark.parametrize("remote_exit", [0, 17])
def test_workflow_preserves_image_receipt_and_failure_before_backup(tmp_path, remote_exit):
    steps = workflow_steps()
    by_id = {item.get("id"): item for item in steps}
    step = by_id["images_preflight"]
    order = [steps.index(by_id[name]) for name in ("ci_gate", "gate", "source_sync", "current",
                                                  "cache_preflight", "images_preflight", "backup", "deploy")]
    assert order == sorted(order)
    assert "steps.gate.outputs.superato != 'true'" in step["if"]
    assert "steps.current.outputs.already_deployed != 'true'" in step["if"]
    assert "env.NO_BACKUP_REQUESTED != 'true'" in by_id["backup"]["if"]
    assert any("always()" in item.get("if", "") and item.get("with", {}).get("path") == "artifacts/deploy/"
               for item in steps)
    runner, server, binaries = (tmp_path / name for name in ("runner", "server", "bin"))
    for path in (runner, server / "repo/deploy/hetzner", binaries):
        path.mkdir(parents=True)
    helper = server / "repo/deploy/hetzner/cleanup_superseded_images.py"
    helper.write_text('''import argparse, json, os
from pathlib import Path
p = argparse.ArgumentParser()
p.add_argument("--expected-sha")
p.add_argument("--repo")
p.add_argument("--report")
a = p.parse_args()
Path(a.report).write_text(json.dumps({"target_sha": a.expected_sha, "ok": os.environ["REMOTE_EXIT"] == "0"}))
raise SystemExit(int(os.environ["REMOTE_EXIT"]))
''')
    ssh = binaries / "ssh"
    ssh.write_text('#!/bin/sh\nfor command; do :; done\nexec bash -c "$command"\n')
    ssh.chmod(0o700)
    scp = binaries / "scp"
    scp.write_text('''#!/usr/bin/env python3
import shutil, sys
shutil.copyfile(sys.argv[-2].split(":", 1)[1], sys.argv[-1])
''')
    scp.chmod(0o700)
    command = step["run"].replace("/opt/iusentra", str(server))
    env = dict(os.environ, PATH=str(binaries) + os.pathsep + os.environ["PATH"],
               GITHUB_SHA=TARGET, GITHUB_RUN_ID="123", GITHUB_RUN_ATTEMPT="2",
               HETZNER_USER="tester", HETZNER_HOST="synthetic", REMOTE_EXIT=str(remote_exit))
    result = subprocess.run(["bash", "-c", command], cwd=runner, env=env,
                            capture_output=True, text=True, check=False, timeout=10)
    assert result.returncode == remote_exit, result.stderr
    receipt = json.loads((runner / "artifacts/deploy/images-preflight.json").read_text())
    assert receipt == {"target_sha": TARGET, "ok": remote_exit == 0}


def test_cli_publishes_private_atomic_failure_receipt(daemon, monkeypatch, capsys):
    daemon.head = CURRENT
    monkeypatch.setattr(clean.cache, "command", daemon)
    path = daemon.repo.parent / "receipt.json"
    result = clean.main(["--expected-sha", TARGET, "--repo", str(daemon.repo), "--report", str(path)])
    receipt = json.loads(path.read_text())
    assert result == 1 and receipt == json.loads(capsys.readouterr().out)
    assert receipt["errors"] == ["repository_sha_mismatch"] and not receipt["cleanup_attempted"]
    assert path.stat().st_mode & 0o777 == 0o600
