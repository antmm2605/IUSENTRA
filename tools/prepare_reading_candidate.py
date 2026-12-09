#!/usr/bin/env python3
"""Applica una candidata immutabile al solo runner, senza aggiornare riferimenti Git."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import urllib.request

MANIFEST_SHA = "6b7c0041735c43c3681128f256bb3cfa1a29406e"
BASE_SHA = "7df5f307c34fea470edafa44e182c8d2b04c9d8b"
REPOSITORY = "antmm2605/IUSENTRA"
ROOT = Path.cwd()
OUT = ROOT / "artifacts/reading-release"
ALLOWED_ROOTS = {"pct", "web", "lex", "tools", "tests", "frontend", "local_signer_mod", "deploy", "docs", ".github"}
PREPARATION_ONLY = {".github/workflows/prepare-reading-release.yml", "tools/prepare_reading_candidate.py", "deploy/hetzner/diagnose_structured_backup.py"}


def git_sha(content):
    return hashlib.sha1(b"blob " + str(len(content)).encode() + b"\0" + content).hexdigest()


def read_blob(sha):
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("Impronta Git non valida.")
    request = urllib.request.Request(
        "https://api.github.com/repos/" + REPOSITORY + "/git/blobs/" + sha,
        headers={"Accept": "application/vnd.github+json",
                 "Authorization": "Bearer " + os.environ["GH_TOKEN"],
                 "X-GitHub-Api-Version": "2022-11-28"})
    with urllib.request.urlopen(request, timeout=90) as response:
        payload = json.load(response)
    if payload.get("encoding") != "base64":
        raise ValueError("Codifica blob inattesa.")
    content = base64.b64decode(payload["content"])
    if payload.get("sha") != sha or git_sha(content) != sha:
        raise ValueError("Contenuto Git non corrispondente.")
    return content


def target_path(name):
    candidate = PurePosixPath(name)
    if (candidate.is_absolute() or ".." in candidate.parts
            or candidate.as_posix() != name or candidate.parts[0] not in ALLOWED_ROOTS):
        raise ValueError("Percorso della candidata non ammesso: " + name)
    target = ROOT / candidate
    if target.is_symlink():
        raise ValueError("Collegamento simbolico non ammesso: " + name)
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def main():
    if (os.environ.get("GITHUB_REPOSITORY") != REPOSITORY
            or os.environ.get("GITHUB_REF") != "refs/heads/main"):
        raise SystemExit("Repository o branch non autorizzato.")
    subprocess.run(["git","merge-base","--is-ancestor",BASE_SHA,"HEAD"],check=True)
    changed = set(subprocess.check_output(
        ["git","diff","--name-only",BASE_SHA,"HEAD"]).decode().splitlines())
    if not changed.issubset(PREPARATION_ONLY):
        raise SystemExit("La base contiene altre modifiche: " + json.dumps(sorted(changed-PREPARATION_ONLY)))
    manifest = json.loads(read_blob(MANIFEST_SHA))
    if manifest.get("base_sha") != BASE_SHA:
        raise SystemExit("Baseline diversa.")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT/"overlay.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
    paths = set()
    for entry in manifest["files"]:
        name = entry["path"]
        if name in paths or entry.get("mode","100644") != "100644" or entry.get("type","blob") != "blob":
            raise SystemExit("File duplicato o modalità inattesa: " + name)
        paths.add(name)
        target_path(name).write_bytes(read_blob(entry["sha"]))
    for transform in manifest["transforms"]:
        name = transform["name"]
        if not re.fullmatch(r"[a-z0-9_]+", name):
            raise SystemExit("Nome trasformatore non valido.")
        script = OUT / ("transform_" + name + ".py")
        script.write_bytes(read_blob(transform["sha"]))
        subprocess.run([sys.executable,str(script)],check=True,cwd=ROOT)
    for runner in manifest["runners"]:
        if runner["name"] not in {"run_tests.py", "publish.py"}:
            raise SystemExit("Nome di collaudo non ammesso.")
        (OUT/runner["name"]).write_bytes(read_blob(runner["sha"]))
    actual_changes = set(subprocess.check_output(["git","diff","--name-only"]).decode().splitlines())
    allowed = paths | {path for item in manifest["transforms"] for path in item["targets"]}
    if actual_changes - allowed:
        raise SystemExit("Trasformatore ha modificato file non autorizzati: "+json.dumps(sorted(actual_changes-allowed)))
    print(json.dumps({"base":BASE_SHA,"overlay_manifest":MANIFEST_SHA,"files":len(paths),
                      "transforms":len(manifest["transforms"]),"main_updated":False}))


if __name__ == "__main__":
    main()
