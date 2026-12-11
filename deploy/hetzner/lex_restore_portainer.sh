#!/usr/bin/env bash
# Exact app access checks. No file writes, recursive traversal, restart or paths in logs.
set -euo pipefail
export LC_ALL=C
exec 9</opt/iusentra/deploy.lock
flock -xn 9 || { echo LEX_PREFLIGHT_DEPLOY_LOCK_BUSY; exit 75; }
timeout 375 python3 - <<'PY_RESTORE'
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

def recovery_stack_in_scope(stack, snapshot, candidate):
    old = snapshot["old_sha"]
    git = stack["GitConfig"]
    expected_refs = {f"refs/tags/iusentra-release-{sha}" for sha in (old, candidate)}
    if (git.get("ConfigHash") not in {old, candidate} or git.get("ReferenceName") not in expected_refs
            or git.get("URL") not in {REPO, REPO.removesuffix(".git")}
            or stack.get("EntryPoint") != ENTRY or stack.get("AdditionalFiles") != [ADDON]
            or stack.get("Name") != "iusentra"):
        raise ValueError("unrelated stack state")
    def normal(env):
        return {item["name"]: item["value"] for item in env
                if item["name"] not in {"IUSENTRA_WEB_UID_GID", "IUSENTRA_APP_IMAGE"}}
    if normal(stack["Env"]) != normal(snapshot["redeploy"]["Env"]):
        raise ValueError("unrelated environment drift")
    return git["ConfigHash"]


def restore():
    snap = json.loads(private_read(SNAPSHOT, 200_000))
    path = HOME / ".env.hetzner"
    current = private_read(path, 100_000)
    if hashlib.sha256(current).hexdigest() == snap["env_digest"]:
        before = current
    else:
        before = revert_bytes(current, snap["env_digest"])
    auth = private_read(HOME / "portainer/admin-password", 4096).decode().strip()
    token = request("/auth", data={"Username": "admin", "Password": auth})["jwt"]
    del auth
    sid, endpoint = snap["stack"], snap["endpoint"]
    if not isinstance(sid, int) or not isinstance(endpoint, int):
        raise ValueError("stack id")
    stack = request(f"/stacks/{sid}", token)
    sha = recovery_stack_in_scope(stack, snap, "a14449054b3de2de6140e100be7d57556b620afb")
    if len(snap["images"]) != 4 or stack.get("Name") != "iusentra":
        raise ValueError("stack identity")
    for image in snap["images"].values():
        actual = subprocess.check_output(["docker", "image", "inspect", "-f", "{{.Id}}", image["ref"]],
                                         text=True, timeout=5).strip()
        if actual != image["id"]:
            raise ValueError("prior image no longer available")
    if before != current:
        atomic_env(path, current, before)
    if sha != snap["old_sha"] or stack["Env"] != snap["redeploy"]["Env"]:
        req = Request(BASE + f"/stacks/{sid}/git/redeploy?endpointId={endpoint}",
                      method="PUT",
                      headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
                      data=json.dumps(snap["redeploy"]).encode())
        with urlopen(req, timeout=240) as response:
            if response.status not in (200, 201):
                raise ValueError("redeploy not accepted")
    import time
    until = time.monotonic() + 120
    while time.monotonic() < until:
        stack = request(f"/stacks/{sid}", token)
        if sha_from_stack(stack)[0] == snap["old_sha"] and stack["Env"] == snap["redeploy"]["Env"]:
            fields = subprocess.check_output(["docker", "inspect", "-f",
                "{{.Image}} {{.State.Health.Status}}", "iusentra-app"], text=True, timeout=5).split()
            if fields == [snap["images"]["app"]["id"], "healthy"]:
                print("LEX_PORTAINER_OLD_RELEASE_RESTORED_HEALTHY", flush=True)
                return
        time.sleep(4)
    raise RuntimeError("health not confirmed")


if __name__ == "__main__":
    try:
        restore()
    except (OSError, RuntimeError, TypeError, KeyError, ValueError, subprocess.SubprocessError):
        print("LEX_PORTAINER_RESTORE_NOT_VERIFIED", flush=True)
        raise SystemExit(1) from None

PY_RESTORE
