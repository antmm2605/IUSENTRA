#!/usr/bin/env bash
# Exact app access checks. No file writes, recursive traversal, restart or paths in logs.
set -euo pipefail
export LC_ALL=C
exec 9</opt/iusentra/deploy.lock
flock -sn 9 || { echo LEX_PREFLIGHT_DEPLOY_LOCK_BUSY; exit 75; }
mapfile -t ids < <(docker ps -q --filter label=com.docker.compose.project=iusentra --filter label=com.docker.compose.service=app)
[[ "${#ids[@]}" == 1 ]] || { echo LEX_PREFLIGHT_NO_UNIQUE_APP; exit 1; }
app=${ids[0]}
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]] || { echo LEX_PREFLIGHT_NOT_HEALTHY; exit 1; }
mount=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Type}}|{{.Source}}|{{.RW}}{{end}}{{end}}' "$app")
[[ "$mount" == 'bind|/opt/iusentra/data|true' ]] || { echo LEX_PREFLIGHT_UNEXPECTED_MOUNT; exit 1; }
[[ "$(docker exec "$app" id -u iusentra):$(docker exec "$app" id -g iusentra)" == 100:101 ]] || { echo LEX_PREFLIGHT_UNEXPECTED_RUNTIME_ID; exit 1; }
timeout 45 python3 - <<'PY_CAPTURE'
"""Capture only the known IUSENTRA stack's prior state, entirely on the host."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from urllib.request import Request, urlopen

BASE = "http://127.0.0.1:19000/api"
REPO = "https://github.com/antmm2605/IUSENTRA.git"
HOME = Path("/opt/iusentra")
SNAPSHOT = HOME / ".lex-rootless-rollback-a1444905.json"
FLAG = "IUSENTRA_WEB_UID_GID"
ADDON = "deploy/hetzner/docker-compose.portainer-release.yml"
ENTRY = "deploy/hetzner/docker-compose.hetzner.yml"


def request(route, token=None, data=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = Request(BASE + route, headers=headers,
                  data=json.dumps(data).encode() if data is not None else None)
    with urlopen(req, timeout=5) as r:
        return json.load(r)


def private_read(path, size):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as f:
        meta = os.fstat(f.fileno())
        if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != 0
                or meta.st_mode & 0o077 or meta.st_nlink != 1
                or not 1 <= meta.st_size <= size):
            raise ValueError("file scope")
        data = f.read(size + 1)
        if len(data) > size:
            raise ValueError("file scope")
        return data


def pick(items):
    if len(items) != 1:
        raise ValueError("not unique")
    return items[0]


def sha_from_stack(current):
    git = current["GitConfig"]
    sha = git["ConfigHash"]
    if not re.fullmatch(r"[a-f0-9]{40}", sha):
        raise ValueError("pin")
    expected = f"refs/tags/iusentra-release-{sha}"
    if (git.get("ReferenceName") != expected or git.get("URL") not in {REPO, REPO.removesuffix(".git")}
            or current.get("EntryPoint") != ENTRY
            or current.get("AdditionalFiles") != [ADDON]):
        raise ValueError("stack config")
    return sha, expected


def capture():
    auth = private_read(HOME / "portainer/admin-password", 4096).decode().strip()
    if not auth:
        raise ValueError("auth")
    token = request("/auth", data={"Username": "admin", "Password": auth})["jwt"]
    del auth
    endpoint = pick([e for e in request("/endpoints", token)
                     if e.get("Type") == 1 and e.get("URL") == "unix:///var/run/docker.sock"])["Id"]
    summary = pick([s for s in request("/stacks", token)
                    if s.get("Name") == "iusentra" and s.get("EndpointId") == endpoint])
    sid = summary["Id"]
    if not isinstance(sid, int) or not isinstance(endpoint, int):
        raise ValueError("stack id")
    current = request(f"/stacks/{sid}", token)
    sha, reference = sha_from_stack(current)
    # Check that the exact old tag can be fetched for an ordinary Portainer redeploy.
    ref = subprocess.check_output(["git", "ls-remote", "--refs", REPO, reference],
                                  stderr=subprocess.DEVNULL, text=True, timeout=10).split()
    if ref != [sha, reference]:
        raise ValueError("remote rollback tag")
    # Read only Docker image identity/health; never dump container configuration.
    images = {}
    for service in ("app", "scheduler-worker", "ocr-worker", "static-assets"):
        names = subprocess.check_output(["docker", "ps", "-q", "--filter",
            "label=com.docker.compose.project=iusentra", "--filter",
            "label=com.docker.compose.service=" + service], text=True, timeout=5).split()
        name = pick(names)
        config_ref, image_id = subprocess.check_output(["docker", "inspect", "-f",
            "{{.Config.Image}} {{.Image}}", name], text=True, timeout=5).split()
        local_id = subprocess.check_output(["docker", "image", "inspect", "-f", "{{.Id}}",
                                            config_ref], text=True, timeout=5).strip()
        if local_id != image_id or not re.fullmatch(r"sha256:[a-f0-9]{64}", image_id):
            raise ValueError("missing prior image")
        if service != "static-assets" and config_ref != f"iusentra-app:{sha}":
            raise ValueError("image pin")
        images[service] = dict(ref=config_ref, id=image_id)
    env = current["Env"]
    names = [entry["name"] for entry in env]
    if len(set(names)) != len(names):
        raise ValueError("duplicate environment")
    if any(entry["name"] == FLAG and entry["value"] not in {"0:0", "'0:0'"} for entry in env):
        raise ValueError("unexpected web identity")
    local_env = private_read(HOME / ".env.hetzner", 100_000)
    if re.search(rb"(?m)^[ \t]*(?:export[ \t]+)?IUSENTRA_WEB_UID_GID[ \t]*=", local_env):
        raise ValueError("already configured")
    if re.search(rb"(?m)^[ \t]*(?:export[ \t]+)?IUSENTRA_LEX_PRIVATE_DEMO[ \t]*=", local_env):
        raise ValueError("demo flag review")
    payload = dict(stack=sid, endpoint=endpoint, old_sha=sha,
                   old_reference=reference, images=images,
                   env_digest=hashlib.sha256(local_env).hexdigest(),
                   redeploy=dict(RepositoryReferenceName=reference, Env=env,
                                 Prune=False, RepullImageAndRedeploy=False))
    fd = os.open(SNAPSHOT, os.O_WRONLY | os.O_NOFOLLOW | os.O_EXCL | os.O_CREAT | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(payload, f, separators=(",", ":"))
        f.flush()
        os.fsync(f.fileno())
    dirfd = os.open(HOME, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
    try:
        os.fsync(dirfd)
    finally:
        os.close(dirfd)
    print("LEX_PORTAINER_ROLLBACK_SNAPSHOT_VERIFIED_HOST_ONLY", flush=True)


if __name__ == "__main__":
    try:
        capture()
    except (OSError, RuntimeError, TypeError, KeyError, ValueError, subprocess.SubprocessError):
        print("LEX_PORTAINER_ROLLBACK_SNAPSHOT_SCOPE_UNVERIFIED", flush=True)
        raise SystemExit(1) from None
PY_CAPTURE
