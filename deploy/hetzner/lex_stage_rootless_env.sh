#!/usr/bin/env bash
# Exact app access checks. No file writes, recursive traversal, restart or paths in logs.
set -euo pipefail
export LC_ALL=C
exec 9</opt/iusentra/deploy.lock
flock -xn 9 || { echo LEX_PREFLIGHT_DEPLOY_LOCK_BUSY; exit 75; }
mapfile -t ids < <(docker ps -q --filter label=com.docker.compose.project=iusentra --filter label=com.docker.compose.service=app)
[[ "${#ids[@]}" == 1 ]] || { echo LEX_PREFLIGHT_NO_UNIQUE_APP; exit 1; }
app=${ids[0]}
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]] || { echo LEX_PREFLIGHT_NOT_HEALTHY; exit 1; }
mount=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Type}}|{{.Source}}|{{.RW}}{{end}}{{end}}' "$app")
[[ "$mount" == 'bind|/opt/iusentra/data|true' ]] || { echo LEX_PREFLIGHT_UNEXPECTED_MOUNT; exit 1; }
[[ "$(docker exec "$app" id -u iusentra):$(docker exec "$app" id -g iusentra)" == 100:101 ]] || { echo LEX_PREFLIGHT_UNEXPECTED_RUNTIME_ID; exit 1; }
timeout 45 python3 - <<'PY_STAGE'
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


"""One exact app-only flag, with byte-for-byte rollback of our own suffix."""
import hashlib
import json
import os
from pathlib import Path
import tempfile


KEY = b"IUSENTRA_WEB_UID_GID=100:101\n"


def append_bytes(original):
    if not original or not original.endswith(b"\n"):
        raise ValueError("unexpected env termination")
    return original + KEY


def revert_bytes(current, digest):
    if not current.endswith(KEY):
        raise ValueError("environment changed")
    prior = current[:-len(KEY)]
    if hashlib.sha256(prior).hexdigest() != digest:
        raise ValueError("environment changed")
    return prior


def atomic_env(path, old, updated):
    before = path.lstat()
    if not (before.st_uid == 0 and not before.st_mode & 0o077 and not path.is_symlink()):
        raise ValueError("environment shape")
    # Caller's lock serializes release tools. Reject an independent change.
    fd, temp = tempfile.mkstemp(prefix=".lex-env-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchown(stream.fileno(), before.st_uid, before.st_gid)
            os.fchmod(stream.fileno(), before.st_mode & 0o777)
            stream.write(updated)
            stream.flush()
            os.fsync(stream.fileno())
        check = path.lstat()
        if (check.st_dev, check.st_ino) != (before.st_dev, before.st_ino) or path.read_bytes() != old:
            raise ValueError("environment concurrently changed")
        os.replace(temp, path)
        dirfd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(dirfd)
        finally:
            os.close(dirfd)
    finally:
        if os.path.lexists(temp):
            os.unlink(temp)

def stage():
    snapshot = json.loads(private_read(SNAPSHOT, 200_000))
    current = private_read(HOME / ".env.hetzner", 100_000)
    if hashlib.sha256(current).hexdigest() != snapshot["env_digest"]:
        raise ValueError("configuration changed")
    auth = private_read(HOME / "portainer/admin-password", 4096).decode().strip()
    token = request("/auth", data={"Username": "admin", "Password": auth})["jwt"]
    del auth
    sid = snapshot["stack"]
    if not isinstance(sid, int):
        raise ValueError("stack id")
    stack = request(f"/stacks/{sid}", token)
    if (sha_from_stack(stack) != (snapshot["old_sha"], snapshot["old_reference"])
            or stack["Env"] != snapshot["redeploy"]["Env"]
            or stack.get("Name") != "iusentra"):
        raise ValueError("stack drift")
    candidate = b"a14449054b3de2de6140e100be7d57556b620afb"
    main = subprocess.check_output(["git", "ls-remote", "--refs", REPO, "refs/heads/main"],
                                   stderr=subprocess.DEVNULL, timeout=10).split()
    if main != [b"ef4c84c305efb57879abb193bed1bcdf30b14904", b"refs/heads/main"]:
        raise ValueError("main changed")
    # Ensure the validated candidate still exists. Do not select or publish it here.
    import urllib.request
    req = urllib.request.Request(
        "https://api.github.com/repos/antmm2605/IUSENTRA/commits/" + candidate.decode(),
        headers={"Accept": "application/vnd.github+json"})
    with urlopen(req, timeout=8) as response:
        if json.load(response)["sha"].encode() != candidate:
            raise ValueError("candidate pin")
    path = HOME / ".env.hetzner"
    revised = append_bytes(current)
    atomic_env(path, current, revised)
    try:
        verify = private_read(path, 100_000)
        if verify != revised or hashlib.sha256(revert_bytes(verify, snapshot["env_digest"])).hexdigest() != snapshot["env_digest"]:
            raise ValueError("stage verification failed")
    except BaseException:
        if private_read(path, 100_000) == revised:
            atomic_env(path, revised, current)
        raise
    print("LEX_WEB_IDENTITY_STAGED_PILOT_OFF_NO_RESTART", flush=True)


if __name__ == "__main__":
    try:
        stage()
    except (OSError, RuntimeError, TypeError, KeyError, ValueError, subprocess.SubprocessError):
        print("LEX_WEB_IDENTITY_STAGE_UNVERIFIED", flush=True)
        raise SystemExit(1) from None

PY_STAGE
