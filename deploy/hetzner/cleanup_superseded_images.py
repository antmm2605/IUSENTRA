"""Ritira immagini superate dopo il checkout verificato, prima del backup dati."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from contextlib import suppress
from pathlib import Path

from . import cleanup_build_cache as cache


def snapshot(repo, storage, execute, docker, items):
    inventory = cache.resources(execute, docker, items)
    return {"free_bytes": shutil.disk_usage(repo.parent).free,
            "docker_free_bytes": shutil.disk_usage(storage).free,
            "resources": {key: {"count": len(values), "ids_sha256": hashlib.sha256(
                "\n".join(sorted(values)).encode()).hexdigest()} for key, values in inventory.items()}}, inventory


def native_cleanup(repo, expected, context):
    env = dict(os.environ, DOCKER_CONTEXT=context, EXPECTED_SHA=expected, GITHUB_SHA=expected,
               RELEASE_SHA=expected, IUSENTRA_REPO_DIR=str(repo), IUSENTRA_DOCKER_CACHE_IDS="")
    for name in ("DOCKER_HOST", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH", "BUILDX_BUILDER",
                 "IUSENTRA_DOCKER_IMAGE_REPOSITORIES", "IUSENTRA_DOCKER_ROLLBACK_IMAGE_FILE"):
        env.pop(name, None)
    try:
        return subprocess.run(["bash", str(repo / "deploy/hetzner/cleanup_docker_images.sh")],
                              check=True, capture_output=True, text=True, timeout=300, env=env).stdout
    except subprocess.CalledProcessError as exc:
        raise cache.CleanupError("image_cleanup_failed:exit_" + str(exc.returncode)) from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise cache.CleanupError("image_cleanup_unavailable") from exc


def cleanup(repo, expected, *, execute=None, run_cleanup=None, processes=None):
    execute = execute or cache.command
    run_cleanup = run_cleanup or native_cleanup
    processes = processes or cache.active_clients
    report = {"schema_version": 1, "phase": "images_before_backup", "target_sha": expected,
              "ok": False, "cleanup_attempted": False, "errors": [],
              "scope": "native_iusentra_superseded_release_images",
              "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    try:
        cache.require(cache.SHA.fullmatch(expected), "invalid_expected_sha")
        repo = cache.safe_path(repo.absolute())
        with cache.locked(repo.parent / "deploy.lock"):
            cache.require(cache.project_repository(execute(["git", "-C", str(repo), "remote", "get-url", "origin"])),
                          "repository_origin_mismatch")
            cache.require(execute(["git", "-C", str(repo), "rev-parse", "HEAD"]) == expected,
                          "repository_sha_mismatch")
            cache.require(not execute(["git", "-C", str(repo), "status", "--porcelain"]), "repository_dirty")
            docker, report["daemon"], storage = cache.local_daemon(execute)
            items = cache.containers(execute, docker)
            report["runtime_before"] = cache.runtime(repo, execute, items)
            report["before"], prior = snapshot(repo, storage, execute, docker, items)
            try:
                report["active_client_count"] = processes()
                cache.require(report["active_client_count"] == 0, "build_or_docker_client_active")
                report["cleanup_attempted"] = True
                output = run_cleanup(repo, expected, docker[-1])
                counts = re.search(r"rimosse=(\d+), conservate=(\d+)", output)
                cache.require(counts is not None, "image_cleanup_receipt_missing")
                report["images"] = {"removed_references": int(counts[1]), "preserved_references": int(counts[2]),
                                    "output_sha256": hashlib.sha256(output.encode()).hexdigest()}
            except cache.ERRORS as exc:
                report["errors"].append(cache.error_code(exc))
            finally:
                try:
                    after_items = cache.containers(execute, docker)
                    report["after"], following = snapshot(repo, storage, execute, docker, after_items)
                    report["containers_preserved"] = ({item["id"]: item for item in items}
                                                       == {item["id"]: item for item in after_items})
                    report["volumes_preserved"] = prior["volumes"] == following["volumes"]
                    report["no_images_created"] = following["images"] <= prior["images"]
                    cache.require(report["containers_preserved"] and report["volumes_preserved"]
                                  and report["no_images_created"], "docker_resource_inventory_changed")
                    report["runtime_after"] = cache.runtime(repo, execute, after_items)
                    cache.require(report["runtime_after"] == report["runtime_before"], "runtime_changed")
                except cache.ERRORS as exc:
                    report["errors"].append("after_inventory:" + cache.error_code(exc))
                try:
                    cache.require(execute(docker + ["info", "--format", "{{.ID}}"] ) == report["daemon"]["id"],
                                  "daemon_changed")
                except cache.ERRORS as exc:
                    report["errors"].append("after_daemon:" + cache.error_code(exc))
            report["ok"] = not report["errors"]
    except cache.ERRORS as exc:
        report["errors"].append(cache.error_code(exc))
    report["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-sha", required=True)
    parser.add_argument("--repo", type=Path, default=Path("/opt/iusentra/repo"))
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    report = cleanup(args.repo, args.expected_sha)
    temporary = None
    try:
        cache.safe_path(args.report)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=args.report.parent,
                                         prefix=".images-preflight-", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(report, handle, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(args.report)
    except (OSError, cache.CleanupError):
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
