#!/usr/bin/env python3
"""Cache rigenerabile del daemon locale IUSENTRA; nessuna pulizia di dati o immagini."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
from contextlib import contextmanager, suppress
from pathlib import Path
from urllib.parse import urlsplit

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
SHA = re.compile(r"[0-9a-f]{40}")
SOCKETS = {"unix:///var/run/docker.sock", "unix:///run/docker.sock"}
PROJECTS = {"iusentra", "iusentra-management"}
NORMATIVA_COMPOSE = "/opt/iusentra/normativa-windows/compose.yaml"
# Legacy pilot observed read-only in Actions run 48245998643 / job 148104504923.
# Its image revision belongs to this repository; the external compose is not assumed tracked.
OFFLINE_PILOT_IMAGE_ID = "sha256:c04880779022c733c1f098d7d58ab76e13ad7545c46b72e7fbf6993fa846d70f"
OFFLINE_PILOT_IMAGE = "iusentra-app:offline-pilot-integrated-20261116-r6"
OFFLINE_PILOT_REVISION = "3568b13b1c22ca5329a67e1433aee1ac03bcceb3"
OFFLINE_PILOT_VERSION = "2.489.31"
OFFLINE_PILOT_ROLES = {
    "iusentra-offline-pilot": ("web", "1f3612978dd804e1469b7623510c7fc759753a649c27874852bf36aa89b39bd9"),
    "iusentra-offline-pilot-worker": ("worker", "c41012c6906aaba92e913c7fedfde29382857336665c6c8290b7083ebadceb33"),
}
# Pilota legacy verificato: server.py coincide con il commit 29bd68f49035236f6bf25c20e273da3d36cf4119.
# shortcut: solo questa immagine legacy, aggiornare la prova quando il pilota viene sostituito.
VOICE_PILOT_IMAGE = "iusentra-lex-voice-pilot:29bd68f49035236f6bf25c20e273da3d36cf4119"
VOICE_PILOT_IMAGE_ID = "sha256:c1bc9c11dc837e81d9ff0556cdc6b020adb747f57c06f491dc89bc9b08ad1d4e"
# Run 48928586130 verified the local tag against the CI layers and process.
# Docker load on this host uses a different image ID from the OCI archive.
PRIVATE_REVISION = "40df13b0f955b35ac64868152d3a5b764c857ead"
PRIVATE_TAG = "iusentra-lex-voice-private:" + PRIVATE_REVISION[:12]
PRIVATE_FORMAT = (
    '{"id":{{json .ID}},"image":{{json .Image}},'
    '"stage":{{json (index .Config.Labels "it.iusentra.lex.private_stage")}},'
    '"user":{{json .Config.User}},"cmd":{{json .Config.Cmd}},'
    '"network":{{json .HostConfig.NetworkMode}},"readonly":{{json .HostConfig.ReadonlyRootfs}},'
    '"privileged":{{json .HostConfig.Privileged}},"drop":{{json .HostConfig.CapDrop}},'
    '"security":{{json .HostConfig.SecurityOpt}},"ports":{{json .HostConfig.PortBindings}},'
    '"memory":{{json .HostConfig.Memory}},"tmpfs":{{json .HostConfig.Tmpfs}},'
    '"mounts":{{json .Mounts}}}'
)
PILOT_IMAGE_FORMAT = ('{"id":{{json .ID}},'
                      '"revision":{{json (index .Config.Labels "org.opencontainers.image.revision")}},'
                      '"version":{{json (index .Config.Labels "org.opencontainers.image.version")}},'
                      '"title":{{json (index .Config.Labels "org.opencontainers.image.title")}}}')
# ID è il campo Go: Id forza il fallback JSON, che cambia i tipi e i campi null.
CONTAINER_FORMAT = ('{{$data := ""}}{{$socket := ""}}{{$voice := ""}}{{$isolated := false}}'
                    '{{if .HostConfig}}{{if eq .HostConfig.NetworkMode "none"}}{{$isolated = true}}{{end}}{{end}}'
                    '{{range .Mounts}}'
                    '{{if eq .Destination "/data"}}{{$data = .Source}}{{end}}'
                    '{{if eq .Destination "/run/translation"}}{{$socket = .Source}}{{end}}'
                    '{{if and (eq .Destination "/run/voice") (eq .Type "bind") .RW}}{{$voice = .Source}}{{end}}{{end}}'
                    '{"id":{{json .ID}},"image_id":{{json .Image}},"image":{{json .Config.Image}},'
                    '"name":{{json .Name}},"running":{{json .State.Running}},"health":'
                    '{{if .State.Health}}{{json .State.Health.Status}}{{else}}"missing"{{end}},'
                    '"project":{{json (index .Config.Labels "com.docker.compose.project")}},'
                    '"service":{{json (index .Config.Labels "com.docker.compose.service")}},'
                    '"component":{{json (index .Config.Labels "io.iusentra.component")}},'
                    '"compose_hash":{{json (index .Config.Labels "com.docker.compose.config-hash")}},'
                    '"compose_file":{{json (index .Config.Labels "com.docker.compose.project.config_files")}},'
                    '"translation":{{json (eq (json .Config.Entrypoint) `["python","/app/deploy/translation/run_verified_worker.py"]`)}},'
                    '"voice_pilot":{{json (and $isolated (eq (json .Config.Cmd) `["python","server.py"]`) '
                    '(eq (json .Config.Entrypoint) `null`) '
                    '(eq (json (index .Config.Labels "io.iusentra.purpose")) `"voice-pilot"`))}},'
                    '"voice_socket_dir":{{json $voice}},'
                    '"data":{{json $data}},"socket_dir":{{json $socket}}}')
# Buildx history usa text/template senza FuncMap Docker: solo builtin, quattro stringhe.
HISTORY_FORMAT = ('{"context":"{{printf "%x" .Context}}","repository":"{{printf "%x" .VCSRepository}}",'
                  '"revision":"{{printf "%x" .VCSRevision}}","status":"{{printf "%x" .Status}}"}')


class CleanupError(RuntimeError):
    """Errore tecnico senza output, credenziali o argomenti dei sottoprocessi."""


class HistoryUnavailable(CleanupError):
    """La versione installata non implementa il comando/API della history."""


ERRORS = (CleanupError, OSError, ValueError, TypeError, KeyError, IndexError, AttributeError)


def error_code(exc):
    return str(exc) if isinstance(exc, CleanupError) else type(exc).__name__


def require(value, code):
    if not value:
        raise CleanupError(code)


def operation(args):
    """Nome tecnico in allowlist: nessun ID, template, percorso o argomento utente."""
    if args[0] != "docker":
        return Path(args[0]).name
    parts = args[3:] if args[1:2] == ["--context"] else args[1:]
    if parts[:2] == ["buildx", "--builder"]:
        parts = ["buildx", *parts[3:]]
    for prefix in (("ps",), ("info",), ("context", "show"), ("context", "inspect"),
                   ("container", "inspect"), ("image", "ls"), ("image", "inspect"), ("volume", "ls"),
                   ("buildx", "du"), ("buildx", "prune"),
                   ("buildx", "history", "ls"), ("buildx", "history", "inspect")):
        if parts[:len(prefix)] == list(prefix):
            return "docker." + ".".join(prefix)
    return "docker"


def command(args):
    try:
        env = dict(os.environ)
        if args[0] == "docker":
            env.pop("BUILDX_BUILDER", None)
        value = subprocess.run(args, check=True, capture_output=True, text=True, timeout=300, env=env).stdout.strip()
        require(len(value) <= 8 * 1024 * 1024, "command_output_limit")
        return value
    except subprocess.CalledProcessError as exc:
        if "history" in args and re.search(
                r'unknown command [^\n]*history|unknown command [^\n]*(?:ls|inspect)[^\n]*history|'
                r'history[^\n]*not supported|unknown (?:method|service)[^\n]*(?:BuildHistory|History)|'
                r'Unimplemented[^\n]*[Hh]istory', exc.stderr or "", re.IGNORECASE):
            raise HistoryUnavailable("build_history_unsupported") from exc
        raise CleanupError("command_failed:" + operation(args) + ":exit_" + str(exc.returncode)) from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise CleanupError("command_failed:" + operation(args)) from exc


def safe_path(path):
    require(not any(item.is_symlink() for item in (path, *path.parents)), "symlink_rejected")
    return path


@contextmanager
def locked(path, inherited_fd=None):
    path = safe_path(path)
    if inherited_fd is None:
        descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    else:
        require(isinstance(inherited_fd, int) and not isinstance(inherited_fd, bool)
                and inherited_fd >= 3, "deploy_lock_fd_invalid")
        try:
            descriptor = os.dup(inherited_fd)
        except OSError as exc:
            raise CleanupError("deploy_lock_fd_invalid") from exc
    try:
        info = os.fstat(descriptor)
        require(stat.S_ISREG(info.st_mode), "lock_not_regular")
        if inherited_fd is not None:
            expected = path.lstat()
            require(stat.S_ISREG(expected.st_mode), "lock_not_regular")
            require((info.st_dev, info.st_ino) == (expected.st_dev, expected.st_ino), "deploy_lock_fd_mismatch")
        # Il dup condivide il lock del parent; il flock resta obbligatorio anche
        # su un fd ereditato. La chiusura non deve sbloccare il deploy chiamante.
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(descriptor)


def rows(value):
    result = json.loads(value) if value.startswith("[") else [json.loads(line) for line in value.splitlines()]
    require(isinstance(result, list) and all(isinstance(item, dict) for item in result), "invalid_json_shape")
    return result


def project_repository(value):
    value = str(value or "")
    if value.startswith("git@github.com:"):
        value = "https://github.com/" + value.removeprefix("git@github.com:")
    parsed = urlsplit(value)
    return parsed.hostname == "github.com" and parsed.path.rstrip("/").removesuffix(".git").lower() == "/antmm2605/iusentra"


def decode_history_fields(payload):
    value = json.loads(payload)
    require(isinstance(value, dict) and set(value) == {"context", "repository", "revision", "status"}
            and all(isinstance(item, str) for item in value.values()), "history_shape_invalid")
    require(all(re.fullmatch(r"(?:[0-9a-f]{2})*", item) for item in value.values()), "history_hex_invalid")
    try:
        return {key: bytes.fromhex(item).decode("utf-8") for key, item in value.items()}
    except UnicodeDecodeError as exc:
        raise CleanupError("history_utf8_invalid") from exc


def local_daemon(execute):
    context = execute(["docker", "context", "show"])
    require(NAME.fullmatch(context), "invalid_docker_context")
    host = json.loads(execute(["docker", "context", "inspect", context, "--format", "{{json .Endpoints.docker.Host}}"] ))
    require(host in SOCKETS, "docker_daemon_not_local")
    require(not os.environ.get("DOCKER_HOST") or os.environ.get("DOCKER_CONTEXT")
            or os.environ["DOCKER_HOST"] in SOCKETS, "docker_host_not_local")
    config = Path(os.environ.get("BUILDX_CONFIG") or (Path(os.environ.get("DOCKER_CONFIG", str(Path.home() / ".docker"))) / "buildx"))
    descriptor = safe_path(config / "instances" / context)
    if descriptor.exists():
        require(descriptor.is_file() and descriptor.stat().st_size <= 262144, "builder_descriptor_invalid")
        item = json.loads(descriptor.read_text())
        require(isinstance(item, dict) and item.get("Name") == context and item.get("Driver") == "docker"
                and isinstance(item.get("Nodes"), list) and item["Nodes"]
                and all(isinstance(node, dict) and node.get("Endpoint") in SOCKETS | {context}
                        for node in item["Nodes"]), "builder_does_not_match_daemon")
    docker = ["docker", "--context", context]
    info = json.loads(execute(docker + ["info", "--format", '{"id":{{json .ID}},"root":{{json .DockerRootDir}}}']))
    require(isinstance(info, dict) and isinstance(info.get("id"), str)
            and re.fullmatch(r"[A-Za-z0-9:-]{1,128}", info["id"])
            and isinstance(info.get("root"), str) and Path(info["root"]).is_absolute(), "daemon_identity_invalid")
    require(execute(["docker", "info", "--format", "{{.ID}}"] ) == info["id"], "deploy_daemon_mismatch")
    return docker, {"context": context, "id": info["id"], "endpoint": "local_unix_socket",
                    "storage_path_sha256": hashlib.sha256(os.path.normpath(info["root"]).encode()).hexdigest()}, Path(info["root"])


def cache_size(value):
    """Byte grezzi o stima SI di Buildx; nessuna dimensione autorizza la pulizia."""
    # Buildx v0.28/0.29, commands/diskusage.go: Size() chiama HumanSize anche in JSON;
    # il formatter non espone SizeBytes. go-units usa base 1000 e quattro cifre significative.
    if type(value) is int:
        size, estimated = value, False
    else:
        require(isinstance(value, str), "cache_inventory_size_invalid")
        match = re.fullmatch(r"([0-9]{1,19})(?:\.([0-9]{1,6}))?(B|kB|MB|GB|TB|PB|EB|ZB|YB)?", value)
        require(match is not None, "cache_inventory_size_invalid")
        whole, fraction, unit = match.groups()
        require(not fraction or unit is not None, "cache_inventory_size_invalid")
        fraction = fraction or ""
        units = ("B", "kB", "MB", "GB", "TB", "PB", "EB", "ZB", "YB")
        scale = 1000 ** units.index(unit) if unit else 1
        size, remainder = divmod(int(whole + fraction) * scale, 10 ** len(fraction))
        require(remainder == 0, "cache_inventory_size_invalid")
        estimated = unit is not None
    require(0 <= size <= 2 ** 63 - 1, "cache_inventory_size_invalid")
    return size, estimated


def cache_inventory(execute, docker):
    records = []
    for item in rows(execute(docker + ["buildx", "--builder", docker[-1], "du", "--format=json"])):
        require(isinstance(item.get("ID"), str) and re.fullmatch(r"[A-Za-z0-9]{15,64}", item["ID"])
                and isinstance(item.get("Reclaimable"), bool), "cache_inventory_invalid")
        size, estimated = cache_size(item.get("Size"))
        records.append({"id": item["ID"], "bytes": size, "bytes_estimated": estimated,
                        "reclaimable": item["Reclaimable"]})
    require(len({item["id"] for item in records}) == len(records), "cache_inventory_duplicate")
    # I conteggi decidono se resta cache; free_bytes/docker_free_bytes misurano il disco.
    return {"count": len(records), "bytes": sum(item["bytes"] for item in records),
            "bytes_estimated": any(item["bytes_estimated"] for item in records),
            "reclaimable_count": sum(item["reclaimable"] for item in records),
            "reclaimable_bytes": sum(item["bytes"] for item in records if item["reclaimable"]),
            "reclaimable_bytes_estimated": any(item["bytes_estimated"] for item in records if item["reclaimable"]),
            "records": records}


def verified_private_worker(item, execute, docker):
    # Only the read-only worker with the dedicated socket may be attributed.
    image_id = item.get("image_id") or ""
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", image_id) or item.get("image") != image_id:
        return False
    image = json.loads(execute(docker + ["image", "inspect", PRIVATE_TAG, "--format", PILOT_IMAGE_FORMAT]))
    if image.get("id") != image_id or image.get("revision") != PRIVATE_REVISION:
        return False
    row = json.loads(execute(docker + ["container", "inspect", item["id"], "--format", PRIVATE_FORMAT]))
    mounts = [m for m in row["mounts"] if not (m.get("Type") == "tmpfs" and m.get("Destination") == "/tmp")]
    return bool(row.get("id") == item["id"] and row.get("image") == image_id
                and re.fullmatch(r"[a-f0-9]{32}", row.get("stage") or "")
                and row.get("user") == "100:101" and row.get("cmd") == ["python", "/app/audio_ipc.py"]
                and row.get("network") == "none" and row.get("readonly") is True
                and row.get("privileged") is False and row.get("drop") == ["ALL"]
                and row.get("security") == ["no-new-privileges:true"] and not row["ports"]
                and row.get("memory") == 2 * 1024**3 and set(row["tmpfs"]) == {"/tmp"}
                and len(mounts) == 1 and mounts[0].get("Type") == "bind" and mounts[0].get("RW") is True
                and mounts[0].get("Source") == "/opt/iusentra/lex-voice-private/socket"
                and mounts[0].get("Destination") == "/run/iusentra-lex-voice")


def containers(execute, docker):
    ids = execute(docker + ["ps", "-aq", "--no-trunc"]).split()
    require(all(re.fullmatch(r"[0-9a-f]{64}", item) for item in ids), "container_ids_invalid")
    result = []
    for start in range(0, len(ids), 100):
        result.extend(rows(execute(docker + ["container", "inspect", *ids[start:start + 100], "--format", CONTAINER_FORMAT])))
    require({item.get("id") for item in result} == set(ids), "container_inventory_incomplete")
    pilot_metadata = None
    for item in result:
        if str(item.get("name", "")).lstrip("/") == "lex-voice-private":
            item["private_worker_verified"] = verified_private_worker(item, execute, docker)
        if item.get("project") != "iusentra-offline-pilot" or item.get("image_id") != OFFLINE_PILOT_IMAGE_ID:
            continue
        if pilot_metadata is None:
            pilot_metadata = json.loads(execute(docker + ["image", "inspect", OFFLINE_PILOT_IMAGE_ID, "--format", PILOT_IMAGE_FORMAT]))
            require(isinstance(pilot_metadata, dict) and pilot_metadata.get("id") == OFFLINE_PILOT_IMAGE_ID,
                    "pilot_image_identity_invalid")
        item["image_revision"] = pilot_metadata.get("revision")
        item["image_version"] = pilot_metadata.get("version")
        item["image_title"] = pilot_metadata.get("title")
    return result


def runtime(repo, execute, items):
    result = {"git_head": execute(["git", "-C", str(repo), "rev-parse", "HEAD"])}
    require(SHA.fullmatch(result["git_head"]), "repository_sha_invalid")
    for service in ("app", "static-assets"):
        matches = [item for item in items if item.get("project") == "iusentra" and item.get("service") == service]
        require(len(matches) == 1, "container_count:" + service)
        item = matches[0]
        require(item.get("running") is True and item.get("health") == "healthy", "container_unhealthy:" + service)
        require(isinstance(item.get("image_id"), str) and re.fullmatch(r"sha256:[0-9a-f]{64}", item["image_id"])
                and str(item.get("image", "")).split(":")[0] == "iusentra-app", "runtime_image_invalid")
        result[service] = {"container_id": item["id"], "image_id": item["image_id"], "health": "healthy"}
    require(result["app"]["image_id"] == result["static-assets"]["image_id"], "runtime_images_differ")
    return result


def stack_scope(items):
    data_roots = [item.get("data") for item in items if item.get("project") == "iusentra" and item.get("service") == "app"]
    foreign, classified = 0, {}
    for item in items:
        project, service, name = item.get("project"), item.get("service"), str(item.get("name", "")).lstrip("/")
        image = str(item.get("image", "")).split("@")[0].split(":")[0]
        category = project if project in PROJECTS else None
        if (not project and not service and name == "lex-voice-private"
                and item.get("private_worker_verified") is True):
            category = "lex-voice-private"
        pilot_role = OFFLINE_PILOT_ROLES.get(name)
        if (not category and project == "iusentra-offline-pilot" and pilot_role
                and (service, item.get("compose_hash")) == pilot_role
                and item.get("image") == OFFLINE_PILOT_IMAGE and item.get("image_id") == OFFLINE_PILOT_IMAGE_ID
                and item.get("image_revision") == OFFLINE_PILOT_REVISION and item.get("image_version") == OFFLINE_PILOT_VERSION
                and item.get("image_title") == "IUSENTRA"):
            category = "iusentra-offline-pilot"
        if (not category and not project and not service and name == "iusentra-lex-voice-pilot"
                and item.get("image") == VOICE_PILOT_IMAGE and item.get("image_id") == VOICE_PILOT_IMAGE_ID
                and item.get("voice_pilot") is True
                and item.get("voice_socket_dir") == "/var/lib/iusentra-lex-voice-pilot"):
            category = "iusentra-lex-voice-pilot"
        if not category and not project and item.get("component") == "openga" and image == "iusentra-openga" and re.fullmatch(r"iusentra-openga-[0-9a-f]{12}", name):
            category = "openga"
        if not category and project in (None, "", "translation") and service == "translation" and item.get("translation") is True and any(
                root and item.get("socket_dir") == str(Path(root) / "runtime/traduzione") for root in data_roots):
            category = "translation"
        # Repertorio delle sole fonti normative pubbliche (21/12/2026): compose fuori dallo stack, immagine IUSENTRA,
        # nessun accesso ai dati degli studi (/data).
        if (not category and project == "iusentra-normativa" and service == "repertorio"
                and name == "iusentra-normativa-repertorio-1" and image == "iusentra-app" and not item.get("data")
                and item.get("compose_file") == NORMATIVA_COMPOSE):
            category = "iusentra-normativa"
        if not category and not project and name == "iusentra-portainer" and image == "portainer/portainer-ce":
            category = "iusentra-management"
        if not category and not project and name.startswith("buildx_buildkit_") and image in ("moby/buildkit", "docker.io/moby/buildkit"):
            category = "buildkit_infrastructure"
        category = category or "other_or_unverified"
        foreign += category == "other_or_unverified"
        classified[category] = classified.get(category, 0) + 1
    return {"categories": classified, "foreign_or_unverified_count": foreign}


def history_scope(repo, execute, docker):
    prefix = docker + ["buildx", "--builder", docker[-1], "history"]
    result = {"available": False, "inspected_count": 0, "foreign_count": 0, "active_count": 0, "revisions": []}
    try:
        history = rows(execute(prefix + ["ls", "--format=json", "--no-trunc"]))
    except HistoryUnavailable as exc:
        result["error"] = str(exc)
        return result  # Versioni senza history: nessun requisito di ledger storico.
    result["available"] = True
    result["active_count"] = sum(str(item.get("status", "")).lower() in ("running", "in_progress") for item in history)
    result["record_count"], result["truncated"] = len(history), len(history) > 100
    for entry in history[:100]:
        ref = str(entry.get("ref", ""))
        parts = ref.split("/")
        require(len(parts) == 3 and parts[0] == docker[-1] and NAME.fullmatch(parts[1])
                and re.fullmatch(r"[A-Za-z0-9]{15,64}", parts[2]), "history_ref_invalid")
        try:
            # `history ls` exposes builder/node/id; inspect queries the record ID.
            # Keep the full reference validation above and the explicit builder scope.
            item = decode_history_fields(execute(prefix + ["inspect", parts[2], "--format", HISTORY_FORMAT]))
        except HistoryUnavailable:
            result["details_unsupported"] = result.get("details_unsupported", 0) + 1
            continue
        require(isinstance(item, dict), "history_shape_invalid")
        source, directory = str(item.get("repository") or ""), str(item.get("context") or "")
        known = project_repository(source)
        # Un URL VCS diverso è prova concreta; una history assente o incompleta non lo è.
        foreign = bool(source) and not known
        if directory and Path(directory).is_absolute() and not known:
            normalized = Path(os.path.normpath(directory))
            foreign |= normalized != repo and repo.parent not in normalized.parents and not any(
                part.lower() == "iusentra" or part.lower().startswith("iusentra-") for part in normalized.parts)
        result["foreign_count"] += foreign
        result["inspected_count"] += 1
        revision = item.get("revision")
        if isinstance(revision, str) and SHA.fullmatch(revision) and revision not in result["revisions"]:
            result["revisions"].append(revision)
    return result


def active_clients():
    """Solo comm, mai cmdline/argomenti o ambiente dei processi."""
    clients = 0
    for path in Path("/proc").iterdir():
        if not path.name.isdigit():
            continue
        try:
            name = (path / "comm").read_text().strip()
        except FileNotFoundError:
            continue
        if name in ("docker", "docker-buildx", "docker-compose", "buildctl", "buildctl-daemon"):
            clients += 1
    return clients


def resources(execute, docker, items):
    return {"containers": {item["id"] for item in items},
            "images": set(execute(docker + ["image", "ls", "-aq", "--no-trunc"]).split()),
            "volumes": set(execute(docker + ["volume", "ls", "-q"]).split())}


def snapshot(repo, storage, execute, docker, items):
    sets = resources(execute, docker, items)
    return {"cache": cache_inventory(execute, docker), "free_bytes": shutil.disk_usage(repo.parent).free,
            "docker_free_bytes": shutil.disk_usage(storage).free,
            "resources": {key: {"count": len(values), "ids_sha256": hashlib.sha256("\n".join(sorted(values)).encode()).hexdigest()}
                          for key, values in sets.items()}}, sets


def cleanup(repo, expected, phase, *, execute=None, processes=None, deploy_lock_fd=None):
    execute, processes = execute or command, processes or active_clients
    report = {"schema_version": 1, "phase": phase, "target_sha": expected, "ok": False,
              "scope": "local_deploy_daemon_unused_build_cache", "cleanup_complete": False,
              "cleanup_attempted": False, "errors": [], "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    try:
        require(SHA.fullmatch(expected) and phase in ("preflight", "postdeploy"), "invalid_arguments")
        repo = safe_path(repo.absolute())
        with locked(repo.parent / "deploy.lock", inherited_fd=deploy_lock_fd):
            require(project_repository(execute(["git", "-C", str(repo), "remote", "get-url", "origin"])), "repository_origin_mismatch")
            docker, report["daemon"], storage = local_daemon(execute)
            items = containers(execute, docker)
            report["runtime_before"] = runtime(repo, execute, items)
            require(phase == "preflight" or report["runtime_before"]["git_head"] == expected, "repository_sha_mismatch")
            report["before"], prior = snapshot(repo, storage, execute, docker, items)
            try:
                report["stack"] = stack_scope(items)
                report["history"] = history_scope(repo, execute, docker)
                report["active_client_count"] = processes()
                if report["before"]["cache"]["reclaimable_count"]:
                    require(report["stack"]["foreign_or_unverified_count"] == 0, "foreign_or_unverified_stack")
                    require(report["history"]["foreign_count"] == 0, "foreign_build_history")
                    require(report["history"]["active_count"] == 0 and report["active_client_count"] == 0, "build_or_docker_client_active")
                    report["command"] = docker + ["buildx", "--builder", docker[-1], "prune", "--all", "--force"]
                    report["cleanup_attempted"] = True
                    output = execute(report["command"])
                    report["command_result"] = {"exit_code": 0, "output_sha256": hashlib.sha256(output.encode()).hexdigest()}
                    report["decision"] = "pruned_unused_daemon_cache"
                else:
                    report["decision"] = "no_reclaimable_cache"
            except ERRORS as exc:
                report["errors"].append(error_code(exc))
                if report["cleanup_attempted"]:
                    report["command_result"] = {"exit_code": getattr(exc.__cause__, "returncode", None), "error": error_code(exc)}
            finally:
                try:
                    after_items = containers(execute, docker)
                except ERRORS as exc:
                    after_items = None
                    report["errors"].append("after_containers:" + error_code(exc))
                if after_items is not None:
                    try:
                        report["after"], following = snapshot(repo, storage, execute, docker, after_items)
                        report["resources_preserved"] = all(prior[key] <= following[key] for key in prior)
                        require(report["resources_preserved"], "docker_resource_inventory_changed")
                    except ERRORS as exc:
                        report["errors"].append("after_inventory:" + error_code(exc))
                    try:
                        report["runtime_after"] = runtime(repo, execute, after_items)
                        require(report["runtime_after"] == report["runtime_before"], "runtime_changed")
                    except ERRORS as exc:
                        report["errors"].append("after_runtime:" + error_code(exc))
                try:
                    require(execute(docker + ["info", "--format", "{{.ID}}"] ) == report["daemon"]["id"], "daemon_changed")
                except ERRORS as exc:
                    report["errors"].append("after_daemon:" + error_code(exc))
            if not report["errors"]:
                report["cleanup_complete"] = report["after"]["cache"]["reclaimable_count"] == 0
                require(report["cleanup_complete"], "reclaimable_cache_remaining")
                report["ok"] = True
    except ERRORS as exc:
        report["errors"].append(error_code(exc))
    report.setdefault("decision", "cleanup_failed" if report["cleanup_attempted"] else "cleanup_blocked")
    report["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", required=True, choices=("preflight", "postdeploy"))
    parser.add_argument("--expected-sha", required=True)
    parser.add_argument("--repo", type=Path, default=Path("/opt/iusentra/repo"))
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--deploy-lock-fd", type=int,
                        help="Descrittore del lock deploy ereditato e verificato, senza rilasciare il lock del chiamante")
    args = parser.parse_args(argv)
    report = cleanup(args.repo, args.expected_sha, args.phase, deploy_lock_fd=args.deploy_lock_fd)
    temporary = None
    try:
        safe_path(args.report)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=args.report.parent, prefix=".cache-cleanup-", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(report, handle, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(args.report)
    except (OSError, CleanupError):
        report["ok"] = False
        report["errors"].append("report_write_failed")
    finally:
        if temporary is not None:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)
    print(json.dumps(report, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
