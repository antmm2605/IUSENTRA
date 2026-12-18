#!/usr/bin/env python3
"""Read-only Docker diagnosis. No archive content, environment dump or writes."""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
SOCKETS = {"unix:///var/run/docker.sock", "unix:///run/docker.sock"}
CONTAINER_FORMAT = ('{{$data := ""}}{{$socket := ""}}{{range .Mounts}}'
                    '{{if eq .Destination "/data"}}{{$data = .Source}}{{end}}'
                    '{{if eq .Destination "/run/translation"}}{{$socket = .Source}}{{end}}{{end}}'
                    '{"id":{{json .ID}},"image_id":{{json .Image}},"image":{{json .Config.Image}},'
                    '"name":{{json .Name}},"running":{{json .State.Running}},"health":'
                    '{{if .State.Health}}{{json .State.Health.Status}}{{else}}"missing"{{end}},'
                    '"project":{{json (index .Config.Labels "com.docker.compose.project")}},'
                    '"service":{{json (index .Config.Labels "com.docker.compose.service")}},'
                    '"component":{{json (index .Config.Labels "io.iusentra.component")}},'
                    '"translation":{{json (eq (json .Config.Entrypoint) `["python","/app/deploy/translation/run_verified_worker.py"]`)}},'
                    '"data":{{json $data}},"socket_dir":{{json $socket}}}')
# Buildx history usa text/template senza FuncMap Docker: solo builtin, quattro stringhe.
HISTORY_FORMAT = ('{"context":"{{printf "%x" .Context}}","repository":"{{printf "%x" .VCSRepository}}",'
                  '"revision":"{{printf "%x" .VCSRevision}}","status":"{{printf "%x" .Status}}"}')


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


def category(item, roots):
    project, service = item.get("project"), item.get("service")
    name = str(item.get("name", "")).lstrip("/")
    image = str(item.get("image", "")).split("@")[0].split(":")[0]
    if project in {"iusentra", "iusentra-management"}:
        return project
    if not project and item.get("component") == "openga" and image == "iusentra-openga" and re.fullmatch(r"iusentra-openga-[0-9a-f]{12}", name):
        return "openga"
    if project in (None, "", "translation") and service == "translation" and item.get("translation") is True and any(
            root and item.get("socket_dir") == str(Path(root) / "runtime/traduzione") for root in roots):
        return "translation"
    if not project and name == "iusentra-portainer" and image == "portainer/portainer-ce":
        return "iusentra-management"
    if not project and name.startswith("buildx_buildkit_") and image in ("moby/buildkit", "docker.io/moby/buildkit"):
        return "buildkit_infrastructure"
    return "other_or_unverified"


def container_report(docker):
    ids = required(docker + ["ps", "-aq", "--no-trunc"], "container_list").split()
    require(len(ids) <= 500 and all(re.fullmatch(r"[0-9a-f]{64}", value) for value in ids), "container_ids_invalid")
    items = []
    for start in range(0, len(ids), 50):
        items.extend(rows(required(docker + ["container", "inspect", *ids[start:start + 50], "--format", CONTAINER_FORMAT], "container_metadata")))
    require({item.get("id") for item in items} == set(ids), "container_inventory_incomplete")
    roots = [item.get("data") for item in items if item.get("project") == "iusentra" and item.get("service") == "app"]
    counts, unknown = {}, []
    for item in items:
        kind = category(item, roots)
        counts[kind] = counts.get(kind, 0) + 1
        if kind == "other_or_unverified":
            unknown.append({"id": item["id"], "name": safe(str(item.get("name", "")).lstrip("/")),
                            "image": safe(item.get("image"), image=True), "project": safe(item.get("project")),
                            "service": safe(item.get("service")), "component": safe(item.get("component")),
                            "running": item.get("running") is True,
                            "verified_translation_entrypoint": item.get("translation") is True})
    return {"count": len(items), "categories": counts, "foreign_or_unverified_count": len(unknown),
            "unverified": unknown[:50], "unverified_truncated": len(unknown) > 50}


def inspect_report(prefix, ref):
    status, output = run(prefix + ["inspect", ref, "--format", HISTORY_FORMAT])
    if status["exit_code"] == 0:
        try:
            fields = json.loads(output)
            valid = isinstance(fields, dict) and set(fields) == {"context", "repository", "revision", "status"}
            require(valid and all(isinstance(value, str) and re.fullmatch(r"(?:[0-9a-f]{2})*", value)
                                  for value in fields.values()), "history_format_invalid")
            decoded = {key: bytes.fromhex(value).decode("utf-8") for key, value in fields.items()}
            status.update(format_valid=True, context_present=bool(decoded["context"]),
                          repository_present=bool(decoded["repository"]),
                          revision_is_sha=bool(re.fullmatch(r"[0-9a-f]{40}", decoded["revision"])),
                          status=decoded["status"] if decoded["status"] in {"completed", "running", "error", "canceled"} else "other")
        except (DiagnosticError, ValueError, UnicodeError):
            status["format_valid"] = False
    return status


def history_report(docker):
    prefix = docker + ["buildx", "--builder", docker[-1], "history"]
    status, output = run(prefix + ["ls", "--format=json", "--no-trunc"])
    report = {"list": status}
    if status["exit_code"] != 0:
        return report
    history = rows(output)
    report["record_count"] = len(history)
    if not history:
        report["comparison"] = "no_history_records"
        return report
    ref = str(history[0].get("ref", ""))
    parts = ref.split("/")
    require(len(parts) == 3 and parts[0] == docker[-1] and NAME.fullmatch(parts[1])
            and re.fullmatch(r"[A-Za-z0-9]{15,64}", parts[2]), "history_ref_invalid")
    report["full_ref"] = inspect_report(prefix, ref)
    report["record_id"] = inspect_report(prefix, parts[2])
    report["same_record"] = True
    report["comparison"] = ("full_ref_lookup_failed_record_id_succeeded"
                            if report["full_ref"]["stderr_code"] == "no_record_found"
                            and report["record_id"].get("format_valid") is True else "inspect_both_results")
    return report


def main():
    report = {"schema_version": 1, "read_only": True, "diagnosis_completed": False}
    try:
        docker = local_docker()
        report["local_daemon_verified"] = True
        version = json.loads(required(docker + ["version", "--format",
            '{"client":{{json .Client.Version}},"server":{{json .Server.Version}}}'], "docker_version"))
        report["docker_version"] = {key: safe(version.get(key)) for key in ("client", "server")}
        status, output = run(docker + ["buildx", "version"])
        match = re.search(r"(?:^|\s)(v[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9_.-]+)?)(?:\s|$)", output)
        report["buildx_version"] = {**status, "version": match.group(1) if match else "unrecognized"}
        report["containers"] = container_report(docker)
        report["history"] = history_report(docker)
        report["diagnosis_completed"] = True
    except (DiagnosticError, OSError, ValueError, TypeError, KeyError) as exc:
        report["error"] = str(exc) if isinstance(exc, DiagnosticError) else type(exc).__name__
    print(json.dumps(report, sort_keys=True))
    return 0 if report["diagnosis_completed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
