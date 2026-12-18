#!/usr/bin/env python3
"""Read-only attribution of the two observed offline pilot containers."""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
SOCKETS = {"unix:///var/run/docker.sock", "unix:///run/docker.sock"}
CONTAINER_FORMAT = ('{"id":{{json .ID}},"image_id":{{json .Image}},"image":{{json .Config.Image}},'
                    '"name":{{json .Name}},"running":{{json .State.Running}},'
                    '"project":{{json (index .Config.Labels "com.docker.compose.project")}},'
                    '"service":{{json (index .Config.Labels "com.docker.compose.service")}},'
                    '"compose_files":{{json (index .Config.Labels "com.docker.compose.project.config_files")}},'
                    '"compose_dir":{{json (index .Config.Labels "com.docker.compose.project.working_dir")}},'
                    '"compose_hash":{{json (index .Config.Labels "com.docker.compose.config-hash")}}}')
IMAGE_FORMAT = ('{"id":{{json .ID}},'
                '"source":{{json (index .Config.Labels "org.opencontainers.image.source")}},'
                '"revision":{{json (index .Config.Labels "org.opencontainers.image.revision")}},'
                '"title":{{json (index .Config.Labels "org.opencontainers.image.title")}},'
                '"version":{{json (index .Config.Labels "org.opencontainers.image.version")}}}')
REPO = Path("/opt/iusentra/repo")

class DiagnosticError(RuntimeError):
    pass


def require(value, code):
    if not value:
        raise DiagnosticError(code)


def stderr_code(value):
    text = str(value or "")[:65536].lower()
    patterns = (
        ("no_record_found", r"no record found for ref"),
        ("format_flag_unsupported", r"unknown flag:?\s+--format"),
        ("format_field_unsupported", r"can't evaluate field|cannot evaluate field"),
        ("history_unsupported", r'unknown command [^\n]*history|history[^\n]*not supported|unimplemented[^\n]*history'),
        ("permission_denied", r"permission denied|access denied"),
        ("daemon_unreachable", r"cannot connect|connection refused|deadline exceeded"),
        ("format_invalid", r"template:|error parsing|invalid format"),
    )
    return next((code for code, pattern in patterns if re.search(pattern, text)), "unclassified" if text else "empty")


def run(arguments):
    env = dict(os.environ)
    env.pop("BUILDX_BUILDER", None)
    try:
        result = subprocess.run(arguments, check=False, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=20, env=env)
    except subprocess.TimeoutExpired:
        return {"exit_code": None, "stderr_code": "timeout"}, ""
    except OSError:
        return {"exit_code": None, "stderr_code": "command_unavailable"}, ""
    status = {"exit_code": result.returncode, "stderr_code": stderr_code(result.stderr),
              "stderr_truncated": len(result.stderr) > 65536}
    if len(result.stdout) > 8 * 1024 * 1024:
        return {**status, "stderr_code": "stdout_limit", "exit_code": None}, ""
    return status, result.stdout.strip()


def required(arguments, operation):
    status, output = run(arguments)
    require(status["exit_code"] == 0, operation + ":" + status["stderr_code"])
    return output


def safe(value, *, image=False):
    value = str(value or "")
    pattern = r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,255}(?:@sha256:[0-9a-f]{64})?" if image else r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}"
    return value if not value or (re.fullmatch(pattern, value) and "://" not in value) else "[redacted]"


def rows(value):
    result = json.loads(value) if value.startswith("[") else [json.loads(line) for line in value.splitlines()]
    require(isinstance(result, list) and all(isinstance(item, dict) for item in result), "json_shape_invalid")
    return result


def local_docker():
    context = required(["docker", "context", "show"], "context")
    require(NAME.fullmatch(context), "context_invalid")
    host = json.loads(required(["docker", "context", "inspect", context, "--format", "{{json .Endpoints.docker.Host}}"], "endpoint"))
    require(host in SOCKETS, "daemon_not_local")
    require(not os.environ.get("DOCKER_HOST") or os.environ.get("DOCKER_CONTEXT")
            or os.environ["DOCKER_HOST"] in SOCKETS, "docker_host_not_local")
    config = Path(os.environ.get("BUILDX_CONFIG") or (Path(os.environ.get("DOCKER_CONFIG", str(Path.home() / ".docker"))) / "buildx"))
    descriptor = config / "instances" / context
    require(not any(item.is_symlink() for item in (descriptor, *descriptor.parents)), "builder_symlink")
    if descriptor.exists():
        require(descriptor.is_file() and descriptor.stat().st_size <= 262144, "builder_descriptor_invalid")
        item = json.loads(descriptor.read_text())
        require(isinstance(item, dict) and item.get("Name") == context and item.get("Driver") == "docker"
                and isinstance(item.get("Nodes"), list) and item["Nodes"]
                and all(isinstance(node, dict) and node.get("Endpoint") in SOCKETS | {context}
                        for node in item["Nodes"]), "builder_not_local_docker")
    docker = ["docker", "--context", context]
    daemon = required(docker + ["info", "--format", "{{.ID}}"], "daemon")
    require(daemon and daemon == required(["docker", "info", "--format", "{{.ID}}"], "default_daemon"), "daemon_mismatch")
    return docker



def repository_source(value):
    value = str(value or "")
    if value.startswith("git@github.com:"):
        value = "https://github.com/" + value.removeprefix("git@github.com:")
    try:
        parsed = urlsplit(value)
        return parsed.hostname == "github.com" and parsed.path.rstrip("/").removesuffix(".git").lower() == "/antmm2605/iusentra"
    except ValueError:
        return False


def checkout_identity(workdir):
    path = Path(workdir)
    info = {"repository_matches": False, "revision": None}
    if (not workdir or not path.is_absolute()
            or not any(root in path.parents or root == path for root in (Path("/opt/iusentra"), Path("/opt/iusentra-offline-pilot")))
            or {"data", "tenants", "backups", "originali", "archivio", "archives", ".."}.intersection(part.lower() for part in path.parts)
            or any(item.is_symlink() for item in (path, *path.parents))):
        return info, None
    status, root = run(["git", "-C", str(path), "rev-parse", "--show-toplevel"])
    if status["exit_code"] != 0:
        return info, None
    checkout = Path(root)
    if not checkout.is_absolute() or not (checkout == path or checkout in path.parents):
        return info, None
    status, origin = run(["git", "-C", str(checkout), "remote", "get-url", "origin"])
    if status["exit_code"] != 0 or not repository_source(origin):
        return info, None
    status, head = run(["git", "-C", str(checkout), "rev-parse", "HEAD"])
    if status["exit_code"] == 0 and re.fullmatch(r"[0-9a-f]{40}", head):
        return {"repository_matches": True, "revision": head}, checkout
    return info, None


def configuration_metadata(raw, checkout=REPO):
    path = Path(raw)
    result = {"name": safe(path.name), "path_sha256": hashlib.sha256(raw.encode()).hexdigest(),
              "scope_verified": False, "tracked_in_source_checkout": False}
    allowed = any(path == root or root in path.parents for root in (Path("/opt/iusentra"), Path("/opt/iusentra-offline-pilot")))
    forbidden = {"data", "tenants", "backups", "originali", "archivio", "archives", ".env", ".."}
    if (not path.is_absolute() or not allowed or forbidden.intersection(part.lower() for part in path.parts)
            or not re.fullmatch(r"(?:docker-)?compose(?:[A-Za-z0-9_.-]*)\.(?:yml|yaml)", path.name)):
        result["status"] = "outside_reviewed_configuration_scope"
        return result
    result["scope_verified"] = True
    if any(item.is_symlink() for item in (path, *path.parents)):
        result["status"] = "symlink_rejected"
        return result
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor, "rb") as handle:
            info = os.fstat(handle.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_size <= 1048576, "configuration_size_or_type_invalid")
            content = handle.read(1048577)
        require(len(content) <= 1048576, "configuration_size_or_type_invalid")
    except FileNotFoundError:
        result["status"] = "missing_configuration"
        return result
    result.update(status="hashed_only", bytes=len(content), sha256=hashlib.sha256(content).hexdigest())
    actual_blob = hashlib.sha1(b"blob " + str(len(content)).encode() + b"\0" + content).hexdigest()
    if checkout in path.parents:
        rel = path.relative_to(checkout).as_posix()
        status, expected = run(["git", "-C", str(checkout), "rev-parse", "--verify", "HEAD:" + rel])
        if status["exit_code"] == 0 and re.fullmatch(r"[0-9a-f]{40}", expected):
            result.update(tracked_in_source_checkout=True, tracked_blob=expected,
                          matches_tracked_blob=expected == actual_blob)
    return result


def pilot_report(docker):
    expected = {"iusentra-offline-pilot": "web", "iusentra-offline-pilot-worker": "worker"}
    ids = required(docker + ["ps", "-aq", "--no-trunc"], "container_list").split()
    require(len(ids) <= 500 and all(re.fullmatch(r"[0-9a-f]{64}", value) for value in ids), "container_ids_invalid")
    items = []
    for start in range(0, len(ids), 50):
        items.extend(rows(required(docker + ["container", "inspect", *ids[start:start + 50], "--format", CONTAINER_FORMAT], "container_metadata")))
    require({item.get("id") for item in items} == set(ids), "container_inventory_incomplete")
    pilots = [item for item in items if item.get("project") == "iusentra-offline-pilot"]
    result, images = [], {}
    for item in pilots:
        name = str(item.get("name", "")).lstrip("/")
        record = {"id": item["id"], "name": safe(name), "project": safe(item.get("project")),
                  "service": safe(item.get("service")), "image": safe(item.get("image"), image=True),
                  "running": item.get("running") is True,
                  "observed_tuple_matches": expected.get(name) == item.get("service")
                      and item.get("image") == "iusentra-app:offline-pilot-integrated-20261116-r6"}
        image_id = str(item.get("image_id", ""))
        require(re.fullmatch(r"sha256:[0-9a-f]{64}", image_id), "image_identity_invalid")
        if image_id not in images:
            meta = json.loads(required(docker + ["image", "inspect", image_id, "--format", IMAGE_FORMAT], "image_metadata"))
            require(meta.get("id") == image_id, "image_identity_mismatch")
            images[image_id] = {"id": image_id, "source_present": bool(meta.get("source")),
                "source_matches_repository": repository_source(meta.get("source")),
                "revision": meta.get("revision") if re.fullmatch(r"[0-9a-f]{40}", str(meta.get("revision", ""))) else None,
                "title_is_iusentra": meta.get("title") == "IUSENTRA", "version": safe(meta.get("version"))}
        record["image_provenance"] = images[image_id]
        config_hash = str(item.get("compose_hash", ""))
        record["compose_config_hash"] = config_hash if re.fullmatch(r"[0-9a-f]{64}", config_hash) else None
        workdir = str(item.get("compose_dir", ""))
        record["compose_checkout"], checkout = checkout_identity(workdir)
        record["compose_workdir_present"] = bool(workdir)
        record["compose_workdir_sha256"] = hashlib.sha256(workdir.encode()).hexdigest() if workdir else None
        paths = [value for value in str(item.get("compose_files") or "").split(",") if value]
        require(len(paths) <= 8, "configuration_count_limit")
        record["compose_files"] = [configuration_metadata(path, checkout or REPO) for path in paths]
        result.append(record)
    return {"count": len(pilots), "expected_count": 2, "containers": result}


def main():
    report = {"schema_version": 1, "read_only": True, "diagnosis_completed": False,
              "scope": "offline_pilot_metadata_and_configuration_hashes"}
    try:
        docker = local_docker()
        report["local_daemon_verified"] = True
        head = required(["git", "-C", str(REPO), "rev-parse", "HEAD"], "server_revision")
        require(re.fullmatch(r"[0-9a-f]{40}", head), "server_revision_invalid")
        report["server_checkout"] = head
        report["pilot"] = pilot_report(docker)
        report["diagnosis_completed"] = True
    except (DiagnosticError, OSError, ValueError, TypeError, KeyError) as exc:
        report["error"] = str(exc) if isinstance(exc, DiagnosticError) else type(exc).__name__
    print(json.dumps(report, sort_keys=True))
    return 0 if report["diagnosis_completed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
