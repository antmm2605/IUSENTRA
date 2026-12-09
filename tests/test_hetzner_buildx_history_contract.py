"""Real Buildx history contract on a dedicated, disposable CI builder."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[1] / "deploy/hetzner/cleanup_build_cache.py"
SPEC = importlib.util.spec_from_file_location("cleanup_build_cache_history_contract", SOURCE)
cleanup = importlib.util.module_from_spec(SPEC)
if os.name != "nt":
    SPEC.loader.exec_module(cleanup)


@pytest.mark.skipif(os.name == "nt", reason="the deployment uses Linux")
def test_real_buildx_inspect_accepts_record_id_from_full_history_reference(tmp_path):
    """Use the real CLI/daemon; no production host, image or archive is touched."""
    if os.environ.get("GITHUB_ACTIONS") != "true" and os.environ.get("IUSENTRA_SYNTHETIC_DOCKER_TEST") != "1":
        pytest.skip("requires the disposable CI daemon or explicit local synthetic opt-in")
    docker = shutil.which("docker")
    assert docker is not None, "Docker CLI is required for this deployment contract"
    env = {key: value for key, value in os.environ.items()
           if key not in {"DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH", "BUILDX_BUILDER"}}
    base = [docker, "--host", "unix:///var/run/docker.sock"]
    name = "iusentra-history-test-" + uuid.uuid4().hex[:12]
    assert re.fullmatch(r"iusentra-history-test-[0-9a-f]{12}", name)
    context = tmp_path / "context"
    context.mkdir()
    (context / "Dockerfile").write_text("FROM scratch\nCOPY payload.txt /payload.txt\n", encoding="utf-8")
    (context / "payload.txt").write_text("synthetic history fixture\n", encoding="utf-8")
    metadata = tmp_path / "metadata.json"
    output = tmp_path / "output"
    created = False

    def execute(arguments, timeout=30, *, check=True):
        result = subprocess.run(arguments, capture_output=True, text=True, check=False, timeout=timeout, env=env)
        if check:
            assert result.returncode == 0, result.stderr
        return result

    try:
        execute(base + ["info", "--format", "{{.ID}}"])
        execute(base + ["buildx", "create", "--name", name, "--driver", "docker-container",
                        "unix:///var/run/docker.sock"])
        created = True
        builder = base + ["buildx", "--builder", name]
        execute(builder + ["inspect", "--bootstrap"], timeout=120)
        execute(builder + ["build", "--progress", "plain", "--metadata-file", str(metadata),
                           "--output", "type=local,dest=" + str(output), str(context)], timeout=90)
        assert (output / "payload.txt").read_text(encoding="utf-8") == "synthetic history fixture\n"
        ref = json.loads(metadata.read_text(encoding="utf-8"))["buildx.build.ref"]
        parts = ref.split("/")
        assert len(parts) == 3 and parts[0] == name
        assert cleanup.NAME.fullmatch(parts[1]) and re.fullmatch(r"[A-Za-z0-9]{15,64}", parts[2])
        records = cleanup.rows(execute(builder + ["history", "ls", "--format=json", "--no-trunc"]).stdout.strip())
        assert ref in {record["ref"] for record in records}
        valid = execute(builder + ["history", "inspect", parts[2], "--format", cleanup.HISTORY_FORMAT])
        fields = cleanup.decode_history_fields(valid.stdout.strip())
        assert set(fields) == {"context", "repository", "revision", "status"}
        assert fields["status"] == "completed"
        # v0.33 (observed server) forwards FullRef unmodified to BuildKit, which
        # expects the record ID. A future CLI may explicitly support FullRef too.
        full = execute(builder + ["history", "inspect", ref, "--format", cleanup.HISTORY_FORMAT], check=False)
        if full.returncode:
            assert "no record found for ref" in full.stderr.lower()
        else:
            assert cleanup.decode_history_fields(full.stdout.strip()) == fields
    finally:
        if created:
            # Remove only this random, dedicated fixture builder. Never prune a daemon.
            execute(base + ["buildx", "rm", "--force", name], timeout=30)
