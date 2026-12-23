"""Manutenzione cache: daemon sintetico, nessun accesso a Docker o archivi reali."""
from __future__ import annotations

import copy
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import unquote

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
        self.pilot_metadata = {"id": "sha256:c04880779022c733c1f098d7d58ab76e13ad7545c46b72e7fbf6993fa846d70f",
                               "revision": "3568b13b1c22ca5329a67e1433aee1ac03bcceb3",
                               "version": "2.489.31", "title": "IUSENTRA"}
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
        if tail[:2] == ["image", "inspect"]:
            assert tail[2] == cleanup.OFFLINE_PILOT_IMAGE_ID and tail[-1] == cleanup.PILOT_IMAGE_FORMAT
            return json.dumps(self.pilot_metadata)
        if tail == ["image", "ls", "-aq", "--no-trunc"]:
            return "\n".join(sorted({item["image_id"] for item in self.items})) if not (self.pruned and self.remove_image) else ""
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
            if "/" in sub[2]:
                raise cleanup.CleanupError("command_failed:docker.buildx.history.inspect:exit_1")
            result = self.history_details[sub[2]]
            if isinstance(result, Exception):
                raise result
            if isinstance(result, str):
                return result
            return json.dumps({key: value.encode("utf-8").hex() for key, value in result.items()})
        if sub == ["prune", "--all", "--force"]:
            self.pruned = True
            if self.prune_error:
                raise cleanup.CleanupError("command_failed:docker:exit_17")
            return "Total reclaimed space: 2kB"
        raise AssertionError(args)

    def add_history(self, **fields):
        ref = "default/default/historyrecord12345"
        status = fields.pop("status", "completed")
        self.history = [{"ref": ref, "status": status}]
        self.history_details[ref.rsplit("/", 1)[1]] = {"context": str(self.repo), "repository": self.origin, "revision": CURRENT, "status": status, **fields}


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


NORMATIVA = {"project": "iusentra-normativa", "service": "repertorio", "name": "/iusentra-normativa-repertorio-1",
             "image": "iusentra-app:" + CURRENT, "data": "",
             "compose_file": "/opt/iusentra/normativa-windows/compose.yaml"}


def test_normativa_windows_is_governed_only_with_its_exact_shape(engine):
    # 23/12/2026: il repertorio delle sole fonti normative pubbliche (21/12) bloccava la pulizia e il deploy.
    engine.items.append({**engine.items[0], "id": "7" * 64, **NORMATIVA})
    report = perform(engine)
    assert report["ok"] and report["stack"]["foreign_or_unverified_count"] == 0
    assert report["stack"]["categories"]["iusentra-normativa"] == 1


@pytest.mark.parametrize("override", [
    {"data": "/opt/iusentra/data"},
    {"compose_file": "/tmp/compose.yaml"},
    {"image": "altra-immagine:1"},
    {"service": "app"},
    {"name": "/altro-nome"},
])
def test_normativa_windows_with_other_shape_stays_unverified(engine, override):
    engine.items.append({**engine.items[0], "id": "7" * 64, **NORMATIVA, **override})
    report = perform(engine)
    assert not report["ok"] and not engine.pruned
    assert report["stack"]["foreign_or_unverified_count"] == 1


@pytest.mark.parametrize("where", ["ls", "inspect"])
@pytest.mark.parametrize("unsupported", [True, False])
def test_history_unsupported_is_explicit_but_real_errors_block(engine, where, unsupported):
    error = cleanup.HistoryUnavailable("build_history_unsupported") if unsupported else cleanup.CleanupError("command_failed:docker:exit_1")
    if where == "ls":
        engine.history_error = error
    else:
        engine.add_history()
        engine.history_details[engine.history[0]["ref"].rsplit("/", 1)[1]] = error
    report = perform(engine)
    assert report["ok"] is unsupported and engine.pruned is unsupported
    if unsupported:
        assert report["history"].get("error") == "build_history_unsupported" or report["history"].get("details_unsupported") == 1


@pytest.mark.parametrize("payload,code", [
    ([], "history_shape_invalid"),
    ({"context": ""}, "history_shape_invalid"),
    ({"context": None, "repository": "", "revision": "", "status": ""}, "history_shape_invalid"),
    ({"context": "z1", "repository": "", "revision": "", "status": ""}, "history_hex_invalid"),
    ({"context": "1", "repository": "", "revision": "", "status": ""}, "history_hex_invalid"),
    ({"context": "ff", "repository": "", "revision": "", "status": ""}, "history_utf8_invalid"),
])
def test_malformed_history_blocks_before_prune(engine, payload, code):
    engine.add_history()
    engine.history_details[engine.history[0]["ref"].rsplit("/", 1)[1]] = json.dumps(payload)
    report = perform(engine)
    assert not report["ok"] and not report["cleanup_attempted"] and not engine.pruned
    assert report["errors"] == [code]
    assert report["runtime_after"] == report["runtime_before"]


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


@pytest.mark.parametrize("arguments,expected", [
    (["ps", "-aq", "--no-trunc"], "docker.ps"),
    (["--context", "private-context", "container", "inspect", "private-id", "--format", "private-template"], "docker.container.inspect"),
    (["--context", "private-context", "image", "inspect", "private-id", "--format", "private-template"], "docker.image.inspect"),
    (["--context", "private-context", "buildx", "--builder", "private-builder", "history", "inspect", "private-ref"], "docker.buildx.history.inspect"),
])
def test_command_error_identifies_operation_without_exposing_arguments(monkeypatch, arguments, expected):
    def failed(args, **_kwargs):
        raise subprocess.CalledProcessError(17, args, output="private-stdout", stderr="private-stderr")
    monkeypatch.setattr(cleanup.subprocess, "run", failed)
    with pytest.raises(cleanup.CleanupError) as caught:
        cleanup.command(["docker", *arguments])
    assert str(caught.value) == "command_failed:" + expected + ":exit_17"
    assert "private" not in str(caught.value)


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


def assert_lock_still_held(path):
    contender = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
    try:
        with pytest.raises(BlockingIOError):
            cleanup.fcntl.flock(contender, cleanup.fcntl.LOCK_EX | cleanup.fcntl.LOCK_NB)
    finally:
        os.close(contender)


@pytest.mark.parametrize("prune_fails", [False, True])
def test_child_adopts_real_parent_lock_and_never_releases_it(engine, prune_fails):
    lock_path = engine.repo.parent / "deploy.lock"
    owner = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    cleanup.fcntl.flock(owner, cleanup.fcntl.LOCK_EX | cleanup.fcntl.LOCK_NB)
    program = """
import importlib.util, json, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("cache_test_fixture", sys.argv[1])
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
engine = fixture.Docker(Path(sys.argv[2]))
engine.head = fixture.TARGET
engine.prune_error = json.loads(sys.argv[4])
def execute(args):
    if args[3:] == ["image", "ls", "-aq", "--no-trunc"]:
        return fixture.IMAGE + "\\nsha256:" + "1" * 64
    return engine(args)
fixture.cleanup.command = execute
fixture.cleanup.active_clients = lambda: 0
raise SystemExit(fixture.cleanup.main([
    "--phase", "preflight", "--expected-sha", fixture.TARGET,
    "--repo", sys.argv[2], "--deploy-lock-fd", sys.argv[3],
    "--report", str(Path(sys.argv[2]).parent / "child-receipt.json")]))
"""
    try:
        assert_lock_still_held(lock_path)
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-c", program, str(Path(__file__).resolve()),
             str(engine.repo), str(owner), json.dumps(prune_fails)],
            pass_fds=(owner,), capture_output=True, text=True, timeout=20, check=False,
        )
        assert result.returncode == int(prune_fails), result.stderr
        report = json.loads(result.stdout)
        assert report["ok"] is not prune_fails and report["cleanup_attempted"]
        assert report["runtime_before"]["git_head"] == TARGET
        assert report["runtime_before"]["app"]["image_id"] == IMAGE
        assert report["runtime_before"] == report["runtime_after"]
        assert report["resources_preserved"]
        assert report["before"]["resources"]["images"]["count"] == 2
        assert report["before"]["resources"] == report["after"]["resources"]
        assert_lock_still_held(lock_path)
    finally:
        os.close(owner)


@pytest.mark.parametrize("kind", ["negative", "closed", "different_inode", "directory", "symlink"])
def test_invalid_inherited_lock_is_rejected_before_docker(engine, kind):
    lock_path = engine.repo.parent / "deploy.lock"
    lock_path.write_text("")
    other = engine.repo.parent / "other.lock"
    descriptor = -1
    owned = False
    try:
        if kind in {"closed", "different_inode", "symlink"}:
            descriptor = os.open(other, os.O_CREAT | os.O_RDWR, 0o600)
            owned = True
        if kind == "closed":
            os.close(descriptor)
            owned = False
        if kind == "directory":
            descriptor = os.open(engine.repo.parent, os.O_RDONLY | os.O_DIRECTORY)
            owned = True
        if kind == "symlink":
            lock_path.unlink()
            lock_path.symlink_to(other)
        report = cleanup.cleanup(engine.repo, TARGET, "preflight", execute=engine,
                                 processes=lambda: 0, deploy_lock_fd=descriptor)
        assert not report["ok"] and not report["cleanup_attempted"]
        assert report["errors"] and engine.calls == []
    finally:
        if owned:
            os.close(descriptor)


def test_same_inode_separate_open_cannot_bypass_parent_lock(engine):
    lock_path = engine.repo.parent / "deploy.lock"
    owner = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    contender = os.open(lock_path, os.O_RDWR)
    try:
        cleanup.fcntl.flock(owner, cleanup.fcntl.LOCK_EX | cleanup.fcntl.LOCK_NB)
        report = cleanup.cleanup(engine.repo, TARGET, "preflight", execute=engine,
                                 processes=lambda: 0, deploy_lock_fd=contender)
        assert not report["ok"] and not report["cleanup_attempted"]
        assert report["errors"] == ["BlockingIOError"] and engine.calls == []
        assert_lock_still_held(lock_path)
    finally:
        os.close(contender)
        os.close(owner)


@pytest.mark.parametrize("driver,case,exit_code", [
    ("portainer", "build", 0), ("portainer", "load", 0), ("portainer", "reuse", 0),
    ("portainer", "build_failure", 41), ("portainer", "cleanup_failure", 42),
    ("portainer", "voice_mount_failure", 43),
    ("compose", "build", 0), ("compose", "build_failure", 41), ("compose", "cleanup_failure", 42),
])
def test_completed_image_is_cleaned_before_any_preparation(tmp_path, driver, case, exit_code):
    source = SOURCE.with_name("deploy.sh").read_text()
    start = source.index('if [ "${IUSENTRA_DEPLOY_DRIVER:-compose}" = "portainer" ]; then')
    end = source.index("\nelse\n", start)
    if driver == "compose":
        start = end + len("\nelse\n")
        end = source.index('\n  echo "Attendo health app..."', start)
        branch = source[start:end]
    else:
        branch = source[start:end] + "\nfi\n"
    preamble = r"""
set -euo pipefail
PROFILE_ARGS=()
CORE_BOOT_SERVICES=(redis app)
git() { case "$*" in 'rev-parse HEAD') printf '%s\n' "$EXPECTED_SHA" ;; 'status --porcelain') : ;; *) return 90 ;; esac; }
docker() {
  if [ "$1 $2" = 'image inspect' ]; then [ "$CASE" = reuse ]; return; fi
  if [ "$1" = build ] || { [ "$1" = compose ] && [ "${!#}" = build ]; }; then
    printf 'build\n' >> "$TRACE"
    [ "$CASE" != build_failure ] || return 41
    return 0
  fi
  return 91
}
python3() {
  case "$1" in
    */load_verified_release_image.py) printf 'load\n' >> "$TRACE" ;;
    */check_runtime_sources.py) printf 'sources\n' >> "$TRACE" ;;
    */cleanup_build_cache.py)
      printf 'cleanup %s\n' "$*" >> "$TRACE"
      printf 'protected %s\n' "$IUSENTRA_DOCKER_KEEP_REFS" >> "$TRACE"
      [ "$CASE" != cleanup_failure ] || return 42 ;;
    */prepare_lex_private_mounts.py)
      printf 'voice-mount-scope\n' >> "$TRACE"
      [ "$CASE" != voice_mount_failure ] || return 43 ;;
    */portainer_deploy.py) printf 'rollout\n' >> "$TRACE" ;;
    *) return 92 ;;
  esac
}
check_build_capacity() { printf 'capacity\n' >> "$TRACE"; }
prepare_release_registry() { printf 'registry\n' >> "$TRACE"; }
adopt_termini_before_start() { printf 'writer-preparation\n' >> "$TRACE"; }
prepare_scadenziario_before_start() { printf 'writer-preparation\n' >> "$TRACE"; }
prepare_backup_dir_before_start() { printf 'backup-dir\n' >> "$TRACE"; }
prepare_client_case_index_before_start() { printf 'indexes\n' >> "$TRACE"; }
prepare_template_catalog_before_start() { printf 'templates\n' >> "$TRACE"; }
prepare_tracking_proposals_before_start() { printf 'tracking\n' >> "$TRACE"; }
install_lex_indexes_before_start() { printf 'lex-indexes\n' >> "$TRACE"; }
cleanup_compose_conflict_containers() { printf 'conflicts\n' >> "$TRACE"; }
compose_up_with_cleanup() { printf 'rollout\n' >> "$TRACE"; }
"""
    trace = tmp_path / "trace"
    protected_refs = f"iusentra-app:{CURRENT} iusentra-app:{TARGET}"
    env = dict(os.environ, CASE=case, TRACE=str(trace), EXPECTED_SHA=TARGET,
               IUSENTRA_HOME=str(tmp_path), REPO_DIR=str(tmp_path / "repo"),
               ENV_FILE=str(tmp_path / "synthetic.env"), COMPOSE_FILE="synthetic-compose.yml",
               IUSENTRA_DOCKER_KEEP_REFS=protected_refs,
               IUSENTRA_DEPLOY_DRIVER=driver, IUSENTRA_DEPLOY_ADOPT_TERMINI="0",
               IUSENTRA_PREBUILT_IMAGE_URL="synthetic-image" if case == "load" else "")
    result = subprocess.run(["bash", "-c", preamble + branch], env=env,
                            capture_output=True, text=True, check=False, timeout=10)
    assert result.returncode == exit_code, result.stderr
    rows = trace.read_text().splitlines()
    events = [row.split()[0] for row in rows]
    if case == "voice_mount_failure":
        assert events.index("cleanup") < events.index("tracking") < events.index("voice-mount-scope")
        assert "rollout" not in events
    elif exit_code:
        assert not {"registry", "writer-preparation", "indexes", "templates", "tracking", "lex-indexes", "voice-mount-scope",
                    "rollout"} & set(events)
    else:
        assert events.index("cleanup") < events.index("registry") < events.index("writer-preparation") < events.index("rollout")
        # Gli indici di Lex si installano dopo le preparazioni e prima dell'avvio dei servizi.
        assert events.index("tracking") < events.index("lex-indexes") < events.index("rollout")
        if driver == "portainer":
            assert events.index("tracking") < events.index("voice-mount-scope") < events.index("rollout")
        else:
            assert "voice-mount-scope" not in events
    if case == "build_failure":
        assert "cleanup" not in events
    else:
        command = next(row for row in rows if row.startswith("cleanup "))
        assert "--phase preflight" in command and "--deploy-lock-fd 9" in command
        assert "--expected-sha " + TARGET in command
        assert "--report " + str(tmp_path / ("build-cache-after-image-" + TARGET + "-")) in command
        assert "protected " + protected_refs in rows
    if case == "load":
        assert events.index("load") < events.index("cleanup") and "build" not in events and "capacity" not in events
    if case == "reuse":
        assert "build" not in events and "capacity" not in events


@pytest.mark.parametrize("entrypoint,health,labels", [
    (["/docker-entrypoint.sh"], {"Status": "healthy"}, {"com.docker.compose.project": "iusentra",
                                                      "com.docker.compose.config-hash": "c" * 64}),
    (None, None, None),
    ([], None, {}),
    (["python", "/app/deploy/translation/run_verified_worker.py"], {"Status": "healthy"}, None),
    (None, None, {"io.iusentra.purpose": "voice-pilot"}),
    (["other-entrypoint"], None, {"io.iusentra.purpose": "voice-pilot"}),
])
def test_real_docker_cli_formats_synthetic_container_metadata(tmp_path, entrypoint, health, labels):
    """Formatter Docker vero; unico endpoint un'API HTTP locale con dati sintetici."""
    docker = shutil.which("docker")
    if docker is None:
        if os.environ.get("GITHUB_ACTIONS") == "true":
            pytest.fail("Docker CLI obbligatorio per verificare il formatter nella CI")
        pytest.skip("Docker CLI assente nell'ambiente locale")
    container_id = "d" * 64
    name = '/iusentra-"quoted"\\worker\nline'
    data = '/synthetic/"quoted"\\directory\nline'
    state = {"Running": True, "Status": "running"}
    if health is not None:
        state["Health"] = health
    body = {"Id": container_id, "Name": name, "Image": IMAGE, "State": state,
            "Config": {"Image": "iusentra-app:" + CURRENT, "Entrypoint": entrypoint, "Labels": labels,
                       "Env": ["SYNTHETIC_SECRET=must-not-appear"], "Cmd": ["must-not-appear"]},
            "Mounts": [{"Type": "bind", "Source": data, "Destination": "/data"}]}
    voice = (labels or {}).get("io.iusentra.purpose") == "voice-pilot"
    if voice:
        body["Config"]["Cmd"] = ["python", "server.py"]
        body["HostConfig"] = {"NetworkMode": "none"}
        body["Mounts"].append({"Type": "bind", "Source": "/var/lib/iusentra-lex-voice-pilot",
                               "Destination": "/run/voice", "RW": True})
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            requests.append((self.command, self.path))
            if self.path == "/_ping":
                payload = b"OK"
            elif self.path == "/v1.47/containers/" + container_id + "/json":
                payload = json.dumps(body).encode()
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Api-Version", "1.47")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(payload)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    env = {key: value for key, value in os.environ.items()
           if key not in ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH", "BUILDX_BUILDER")}
    env.update(DOCKER_API_VERSION="1.47", DOCKER_CONFIG=str(tmp_path / "docker-config"))
    try:
        result = subprocess.run([docker, "--host", "tcp://127.0.0.1:" + str(server.server_port),
                                 "container", "inspect", container_id, "--format", cleanup.CONTAINER_FORMAT],
                                check=False, capture_output=True, text=True, timeout=15, env=env)
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
    assert result.returncode == 0, result.stderr
    value = json.loads(result.stdout)
    assert value["id"] == container_id and value["name"] == name and value["data"] == data
    assert value["health"] == ("healthy" if health else "missing")
    assert value["project"] == (labels or {}).get("com.docker.compose.project", "")
    assert value["compose_hash"] == (labels or {}).get("com.docker.compose.config-hash", "")
    assert value["translation"] is (entrypoint == ["python", "/app/deploy/translation/run_verified_worker.py"])
    assert value["voice_pilot"] is (voice and entrypoint is None)
    assert value["voice_socket_dir"] == ("/var/lib/iusentra-lex-voice-pilot" if voice else "")
    assert "must-not-appear" not in result.stdout and "Env" not in result.stdout and "Cmd" not in result.stdout
    assert requests and all(method in ("GET", "HEAD") for method, _ in requests)


@pytest.fixture(scope="module")
def standard_go_template(tmp_path_factory):
    go = os.environ.get("IUSENTRA_TEST_GO")
    if not go and os.environ.get("GITHUB_ACTIONS") == "true":
        go = shutil.which("go")
    if not go:
        if os.environ.get("GITHUB_ACTIONS") == "true":
            pytest.fail("Compilatore Go obbligatorio per verificare il template history nella CI")
        pytest.skip("Impostare IUSENTRA_TEST_GO al compilatore Go locale per questa prova")
    root = tmp_path_factory.mktemp("standard-go-template")
    source = root / "main.go"
    source.write_text('''package main
import ("encoding/json"; "os"; "text/template")
type Record struct { Context, VCSRepository, VCSRevision, Status string; BuildArgs map[string]string }
func main() {
    var input struct { Format string; Record Record }
    if err := json.NewDecoder(os.Stdin).Decode(&input); err != nil { panic(err) }
    compiled, err := template.New("inspect").Parse(input.Format)
    if err != nil { panic(err) }
    if err := compiled.Execute(os.Stdout, input.Record); err != nil { panic(err) }
}
''')
    executable = root / "template-probe"
    env = dict(os.environ, GOTOOLCHAIN="local", GO111MODULE="off", GOPROXY="off", GOSUMDB="off",
               GOENV="off", GOWORK="off", GOPATH=str(root / "gopath"), GOCACHE=str(root / "cache"))
    started = time.monotonic()
    result = subprocess.run([go, "build", "-o", str(executable), str(source)], check=False,
                            capture_output=True, text=True, timeout=90, cwd=root, env=env)
    assert result.returncode == 0, result.stderr
    print("Compilazione probe Go standard (secondi):", round(time.monotonic() - started, 3))
    return executable


def test_real_go_standard_template_formats_only_allowed_history_fields(standard_go_template):
    fields = {"context": '/synthetic/"quote"\\dir\nrow\x00/π',
              "repository": "https://github.com/antmm2605/IUSENTRA", "revision": CURRENT, "status": "completed"}
    record = dict(zip(("Context", "VCSRepository", "VCSRevision", "Status"), fields.values()))
    record["BuildArgs"] = {"SYNTHETIC_SECRET": "must-not-appear"}
    result = subprocess.run([str(standard_go_template)], check=False, capture_output=True, text=True, timeout=10,
                            input=json.dumps({"Format": cleanup.HISTORY_FORMAT, "Record": record}))
    assert result.returncode == 0, result.stderr
    assert cleanup.decode_history_fields(result.stdout) == fields
    assert "must-not-appear" not in result.stdout and "BuildArgs" not in result.stdout


@pytest.mark.parametrize("size,expected,estimated", [
    (0, 0, False), ("0", 0, False), (1024, 1024, False), ("1024", 1024, False),
    ("9223372036854775807", 9223372036854775807, False),
    ("0B", 0, True), ("824B", 824, True), ("8.224kB", 8224, True),
    ("1.653GB", 1653000000, True), ("1MB", 1000000, True), ("9.223EB", 9223000000000000000, True),
])
def test_buildx_json_size_supports_raw_bytes_and_si_estimates(size, expected, estimated):
    # https://github.com/docker/buildx/blob/v0.29.1/commands/diskusage.go
    # https://github.com/docker/go-units/blob/v0.5.0/size.go
    payload = {"ID": "cachefixture123456", "Size": size, "Reclaimable": True}
    result = cleanup.cache_inventory(lambda args: json.dumps(payload), ["docker", "--context", "default"])
    assert result["bytes"] == result["reclaimable_bytes"] == expected
    assert result["bytes_estimated"] is result["reclaimable_bytes_estimated"] is estimated
    assert result["records"] == [{"id": payload["ID"], "bytes": expected,
                                  "bytes_estimated": estimated, "reclaimable": True}]


@pytest.mark.parametrize("size", [
    True, False, None, -1, 1.5, float("nan"), float("inf"), "", "-1", "-1B",
    "NaN", "NaNGB", "1GiB", "1XB", "1,2GB", " 1GB ", "1GB*", "1e3B", "0.1B",
    "9.224EB", "9223372036854775808", "１２３",
])
def test_buildx_inventory_rejects_unknown_or_lossy_size_shapes(size):
    payload = {"ID": "cachefixture123456", "Size": size, "Reclaimable": True}
    with pytest.raises(cleanup.CleanupError, match="^cache_inventory_size_invalid$"):
        cleanup.cache_inventory(lambda args: json.dumps(payload), ["docker", "--context", "default"])


@pytest.mark.parametrize("override", [
    {"ID": 1234567890123456}, {"ID": "cachefixture123456*"},
    {"Reclaimable": "true"}, {"Reclaimable": "false"}, {"Reclaimable": 1},
])
def test_human_sizes_do_not_relax_cache_identity_or_reclaimable_types(override):
    payload = {"ID": "cachefixture123456", "Size": "1MB", "Reclaimable": True, **override}
    with pytest.raises(cleanup.CleanupError, match="^cache_inventory_invalid$"):
        cleanup.cache_inventory(lambda args: json.dumps(payload), ["docker", "--context", "default"])


def test_duplicate_cache_ids_with_different_size_formats_are_rejected():
    records = [{"ID": "cachefixture123456", "Size": size, "Reclaimable": True} for size in ("1024", "1.024kB")]
    with pytest.raises(cleanup.CleanupError, match="^cache_inventory_duplicate$"):
        cleanup.cache_inventory(lambda args: "\n".join(map(json.dumps, records)), ["docker", "--context", "default"])


@pytest.mark.parametrize("blocked", [False, True])
def test_preflight_human_size_keeps_scope_checks_and_authoritative_disk_stats(engine, blocked):
    if blocked:
        engine.items.append({**engine.items[0], "id": "f" * 64, "project": "foreign", "service": "web"})

    def execute(args):
        output = engine(args)
        if args[-2:] == ["du", "--format=json"]:
            records = [json.loads(line) for line in output.splitlines()]
            for item in records:
                item["Size"] = {"1024": "1.024kB", "2048": "2.048kB"}[item["Size"]]
            return "\n".join(map(json.dumps, records))
        return output

    report = cleanup.cleanup(engine.repo, TARGET, "preflight", execute=execute, processes=lambda: 0)
    assert report["ok"] is (not blocked) and report["cleanup_attempted"] is (not blocked)
    assert engine.pruned is (not blocked)
    assert report["before"]["cache"]["bytes"] == 3072 and report["before"]["cache"]["bytes_estimated"] is True
    assert report["before"]["cache"]["reclaimable_bytes_estimated"] is True
    assert report["runtime_before"] == report["runtime_after"] and report["resources_preserved"]
    assert isinstance(report["before"]["free_bytes"], int) and isinstance(report["before"]["docker_free_bytes"], int)
    if blocked:
        assert report["errors"] == ["foreign_or_unverified_stack"]
        assert not any("prune" in call for call in engine.calls)
    else:
        assert report["after"]["cache"]["reclaimable_count"] == 0
        assert report["after"]["cache"]["reclaimable_bytes_estimated"] is False


def test_preflight_remains_standalone_when_copied_before_checkout(tmp_path):
    helper = tmp_path / "standalone-cache-preflight.py"
    helper.write_bytes(SOURCE.read_bytes())
    result = subprocess.run([sys.executable, str(helper), "--help"], cwd=tmp_path,
                            check=False, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert "--phase" in result.stdout and "--expected-sha" in result.stdout


def test_history_inspection_uses_record_id_with_original_builder_scope(engine):
    """The daemon fixture rejects FullRef exactly like BuildKit's record lookup."""
    engine.add_history()
    report = perform(engine)
    assert report["ok"] and report["history"]["inspected_count"] == 1
    assert report["history"]["foreign_count"] == 0
    calls = [call for call in engine.calls if "inspect" in call and "history" in call]
    assert calls and all(call[:8] == ["docker", "--context", "default", "buildx",
                                    "--builder", "default", "history", "inspect"] for call in calls)
    assert all(call[8] == "historyrecord12345" for call in calls)


@pytest.mark.parametrize("ref", [
    "other/default/historyrecord12345", "default//historyrecord12345",
    "default/default/historyrecord12345/extra", "default/default/--unsafe",
])
def test_invalid_full_history_reference_blocks_before_inspection_and_prune(engine, ref):
    engine.add_history()
    engine.history[0]["ref"] = ref
    report = perform(engine)
    assert not report["ok"] and report["errors"] == ["history_ref_invalid"]
    assert not report["cleanup_attempted"] and not engine.pruned
    assert not any("history" in call and "inspect" in call for call in engine.calls)


def add_observed_offline_pilot(engine):
    for index, (name, (service, config_hash)) in enumerate(cleanup.OFFLINE_PILOT_ROLES.items(), 1):
        engine.items.append({**engine.items[0], "id": str(index) * 64, "name": name, "service": service,
                             "project": "iusentra-offline-pilot", "image": cleanup.OFFLINE_PILOT_IMAGE,
                             "image_id": cleanup.OFFLINE_PILOT_IMAGE_ID, "compose_hash": config_hash})
    return engine.items[-2:]


def test_observed_offline_pilot_uses_exact_image_revision_roles_and_config(engine):
    pilots = add_observed_offline_pilot(engine)
    before = copy.deepcopy(pilots)
    report = perform(engine)
    assert report["ok"] and report["stack"]["categories"]["iusentra-offline-pilot"] == 2
    assert report["stack"]["foreign_or_unverified_count"] == 0
    assert report["resources_preserved"] and report["runtime_before"] == report["runtime_after"]
    assert engine.items[-2:] == before
    inspections = [call for call in engine.calls if call[3:5] == ["image", "inspect"]]
    assert len(inspections) == 2  # One immutable image, once per inventory snapshot.


@pytest.mark.parametrize("field,value", [
    ("project", "iusentra-offline-pilot-foreign"),
    ("name", "iusentra-offline-pilot-extra"),
    ("service", "other"),
    ("image", "iusentra-app:offline-pilot-integrated-20261116-r7"),
    ("image_id", "sha256:" + "f" * 64),  # Same tag, different immutable content.
    ("compose_hash", "f" * 64),
    ("compose_hash", None),
])
def test_changed_pilot_tuple_remains_unverified_and_blocks_cleanup(engine, field, value):
    pilots = add_observed_offline_pilot(engine)
    pilots[0][field] = value
    report = perform(engine)
    assert not report["ok"] and report["errors"] == ["foreign_or_unverified_stack"]
    assert not report["cleanup_attempted"] and not engine.pruned
    assert report["resources_preserved"] and report["stack"]["foreign_or_unverified_count"] == 1


@pytest.mark.parametrize("field,value", [
    ("revision", "f" * 40), ("revision", None), ("version", "2.490.39"), ("version", None),
    ("title", "Other"), ("title", None),
])
def test_pilot_oci_metadata_is_required_in_addition_to_immutable_image_and_names(engine, field, value):
    add_observed_offline_pilot(engine)
    engine.pilot_metadata[field] = value
    report = perform(engine)
    assert not report["ok"] and report["errors"] == ["foreign_or_unverified_stack"]
    assert not report["cleanup_attempted"] and not engine.pruned
    assert report["stack"]["foreign_or_unverified_count"] == 2


def test_unexpected_pilot_service_is_not_authorized_by_project_or_image(engine):
    pilots = add_observed_offline_pilot(engine)
    engine.items.append({**pilots[0], "id": "3" * 64, "name": "iusentra-offline-pilot-third", "service": "third"})
    report = perform(engine)
    assert not report["ok"] and report["errors"] == ["foreign_or_unverified_stack"]
    assert report["stack"]["categories"]["iusentra-offline-pilot"] == 2
    assert report["stack"]["foreign_or_unverified_count"] == 1 and not engine.pruned


@pytest.mark.parametrize("metadata", [{}, {"id": "sha256:" + "f" * 64}])
def test_missing_or_mismatched_pilot_image_identity_fails_closed(engine, metadata):
    add_observed_offline_pilot(engine)
    engine.pilot_metadata = metadata
    report = perform(engine)
    assert not report["ok"] and "pilot_image_identity_invalid" in report["errors"]
    assert not report["cleanup_attempted"] and not engine.pruned


@pytest.mark.parametrize("labels", [
    {"org.opencontainers.image.title": "IUSENTRA",
     "org.opencontainers.image.version": "2.489.31",
     "org.opencontainers.image.revision": "a" * 40},
    {"org.opencontainers.image.title": 'IUSENTRA "quoted"\\title\nline',
     "org.opencontainers.image.version": "synthetic\\version",
     "org.opencontainers.image.revision": "not-a-revision"},
    None,
])
def test_real_docker_image_inspect_renders_complete_selected_json(tmp_path, labels):
    docker = shutil.which("docker")
    if docker is None:
        if os.environ.get("GITHUB_ACTIONS") == "true":
            pytest.fail("Docker CLI obbligatorio per il formatter image-inspect in CI")
        pytest.skip("Docker CLI non disponibile nell'ambiente locale")
    image_id = "sha256:" + "d" * 64
    body = {"Id": image_id, "Config": {
        "Labels": labels, "Env": ["SYNTHETIC_SECRET=must-not-appear"],
        "Cmd": ["must-not-appear"], "Entrypoint": ["must-not-appear"]}}
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            requests.append((self.command, self.path))
            if self.path == "/_ping":
                payload = b"OK"
            elif unquote(self.path) == "/v1.47/images/" + image_id + "/json":
                payload = json.dumps(body).encode()
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Api-Version", "1.47")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(payload)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    env = {key: value for key, value in os.environ.items() if key not in {
        "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH", "BUILDX_BUILDER"}}
    env.update(DOCKER_API_VERSION="1.47", DOCKER_CONFIG=str(tmp_path / "docker-config"))
    try:
        result = subprocess.run(
            [docker, "--host", f"tcp://127.0.0.1:{server.server_port}", "image", "inspect",
             image_id, "--format", cleanup.PILOT_IMAGE_FORMAT],
            check=False, capture_output=True, text=True, timeout=15, env=env)
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
    assert result.returncode == 0, result.stderr
    actual = json.loads(result.stdout)
    assert actual == {"id": image_id,
                      "title": (labels or {}).get("org.opencontainers.image.title", ""),
                      "revision": (labels or {}).get("org.opencontainers.image.revision", ""),
                      "version": (labels or {}).get("org.opencontainers.image.version", "")}
    assert "must-not-appear" not in result.stdout
    assert requests and all(method in ("GET", "HEAD") for method, _ in requests)


def add_observed_voice_pilot(engine):
    item = {**engine.items[0], "id": "4" * 64, "name": "iusentra-lex-voice-pilot",
            "project": None, "service": None,
            "image": "iusentra-lex-voice-pilot:29bd68f49035236f6bf25c20e273da3d36cf4119",
            "image_id": "sha256:c1bc9c11dc837e81d9ff0556cdc6b020adb747f57c06f491dc89bc9b08ad1d4e",
            "voice_pilot": True, "voice_socket_dir": "/var/lib/iusentra-lex-voice-pilot"}
    engine.items.append(item)
    return item


def test_observed_voice_pilot_is_preserved_during_project_cache_cleanup(engine):
    pilot = add_observed_voice_pilot(engine)
    before = copy.deepcopy(pilot)
    report = perform(engine)
    assert report["ok"] and report["stack"]["categories"]["iusentra-lex-voice-pilot"] == 1
    assert report["resources_preserved"] and report["runtime_before"] == report["runtime_after"]
    assert pilot == before


@pytest.mark.parametrize("field,value", [
    ("name", "iusentra-lex-voice-pilot-other"), ("project", "foreign"),
    ("image", "iusentra-lex-voice-pilot:other"), ("image_id", "sha256:" + "f" * 64),
    ("voice_pilot", False), ("voice_socket_dir", "/another-project/socket"),
])
def test_voice_name_or_purpose_alone_does_not_authorize_cache_cleanup(engine, field, value):
    pilot = add_observed_voice_pilot(engine)
    pilot[field] = value
    report = perform(engine)
    assert not report["ok"] and report["errors"] == ["foreign_or_unverified_stack"]
    assert report["resources_preserved"] and not engine.pruned


@pytest.mark.parametrize("change", ["none", "revision", "tag", "network", "privileged", "extra_mount", "stage", "command"])
def test_private_voice_worker_requires_staged_image_and_isolation(engine, change):
    image_id = "sha256:" + "d" * 64
    worker = {**engine.items[0], "id": "5" * 64, "name": "/lex-voice-private", "project": "", "service": "",
              "image": image_id, "image_id": image_id}
    engine.items.append(worker)
    image = {"id": image_id, "revision": cleanup.PRIVATE_REVISION}
    row = {"id": worker["id"], "image": image_id, "stage": "f" * 32, "user": "100:101",
           "cmd": ["python", "/app/audio_ipc.py"], "network": "none", "readonly": True, "privileged": False,
           "drop": ["ALL"], "security": ["no-new-privileges:true"], "ports": {}, "memory": 2 * 1024**3,
           "tmpfs": {"/tmp": "rw,noexec,nosuid,size=64m"},
           "mounts": [{"Source": "/opt/iusentra/lex-voice-private/socket", "Destination": "/run/iusentra-lex-voice",
                       "Type": "bind", "RW": True}]}
    if change == "revision":
        image["revision"] = "0" * 40
    elif change == "tag":
        image["id"] = "sha256:" + "e" * 64
    elif change == "network":
        row["network"] = "bridge"
    elif change == "privileged":
        row["privileged"] = True
    elif change == "extra_mount":
        row["mounts"].append({"Type": "bind", "Destination": "/data"})
    elif change == "stage":
        row["stage"] = ""
    elif change == "command":
        row["cmd"] = ["other"]

    def execute(args):
        if args[3:6] == ["image", "inspect", cleanup.PRIVATE_TAG]:
            return json.dumps(image)
        if args[-1] == cleanup.PRIVATE_FORMAT:
            assert args[3:6] == ["container", "inspect", worker["id"]]
            return json.dumps(row)
        return engine(args)

    report = cleanup.cleanup(engine.repo, TARGET, "preflight", execute=execute, processes=lambda: 0)
    assert report["resources_preserved"]
    assert report["ok"] is engine.pruned is (change == "none")
    if change == "none":
        assert report["stack"]["categories"]["lex-voice-private"] == 1
    else:
        assert report["errors"] == ["foreign_or_unverified_stack"]
