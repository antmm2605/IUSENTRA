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

MANIFEST_SHA = "49077290294ca6a21fe43c1e8f4ebc6aa7326749"
BASE_SHA = "7df5f307c34fea470edafa44e182c8d2b04c9d8b"
REPOSITORY = "antmm2605/IUSENTRA"
ROOT = Path.cwd()
OUT = ROOT / "artifacts/reading-release"
ALLOWED_ROOTS = {"pct", "web", "lex", "tools", "tests", "frontend", "local_signer_mod", "deploy", "docs", ".github", "legal_document_ingestion", "scripts"}
PREPARATION_ONLY = {".github/workflows/prepare-reading-release.yml", "tools/prepare_reading_candidate.py", "deploy/hetzner/diagnose_structured_backup.py"}
# Patch backup verificata separatamente: 203 test, zero failure/error/skip.
# Ricevuta: actions/runs/48275317693/artifacts/16270075380.
VALIDATED_BASE_OVERRIDES = {
    "docs/test-inventory.md": "a077bfdeb189a6bfbed8874fe750b61b6737f61e",
    "docs/test-plan-app-v2.md": "f2016f6ca1cccf36519724d27958b55e562912b7",
    "deploy/hetzner/backup_runtime.py": "dc8227c355ea2806fc1812b8e371cce98c6b8923",
    "deploy/hetzner/backup_publication.py": "e8e166036c0510529e1797677ec66ec60e7c9741",
    "deploy/hetzner/backup_recovery.py": "6c2e9f9223b97f832619f7a9e72066554334c464",
    "deploy/hetzner/backup_structured.py": "44d6af88a7adbd9d3149d2263600d407bff1ece1",
    "deploy/hetzner/build_backup_runner.py": "b9f2aafec5eeec2a780f4ac0dcb0cd15ffced7d5",
    "tests/test_hetzner_structured_backup.py": "5a965aaa32cbf1d154d0c85bd65ac94ac0021536",
    ".github/workflows/deploy-hetzner.yml": "e591683f9d8b7d5a238f8be957b6414a8b7875b8",
    "tests/test_hetzner_backup_publication.py": "2f568df558a36ff2e92ce10b3eae25f93b1ecc25",
    ".github/workflows/ci.yml": "7826d88b0ebf1f00e5af7a7b560ae3557a39bdfc"
}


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
    unreviewed = changed - PREPARATION_ONLY - set(VALIDATED_BASE_OVERRIDES)
    if unreviewed:
        raise SystemExit("La base contiene altre modifiche: " + json.dumps(sorted(unreviewed)))
    for name in changed & set(VALIDATED_BASE_OVERRIDES):
        expected = VALIDATED_BASE_OVERRIDES[name]
        actual = subprocess.check_output(["git", "rev-parse", "HEAD:" + name]).decode().strip()
        if actual != expected:
            raise SystemExit("Patch di base non corrispondente alla prova: " + name)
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
