#!/usr/bin/env python3
"""Pulizia attribuita dopo un rilascio verificato, con ricevuta senza dati degli studi."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import tempfile
import time
from contextlib import contextmanager, suppress
from pathlib import Path

SOURCE_FILES = ("pct/__init__.py", "pct/global_search/repository.py", "pct/global_search/service.py",
                "pct/global_search/permissions.py", "lex/http_ricerca_studio.py",
                "deploy/hetzner/post_deploy_cleanup.py", "deploy/hetzner/cleanup_build_cache.py",
                "pct/ocr_worker.py", "pct/scheduler_worker.py", "pct/registro_letture/repository.py",
                "web/services/archivio_letture_runtime.py")
SERVICES = ("app", "static-assets", "scheduler-worker", "ocr-worker")


class CleanupError(RuntimeError):
    """Errore tecnico sicuro da riportare senza stdout/stderr dei processi."""


def require(condition, code):
    if not condition:
        raise CleanupError(code)


def command(args, *, env=None):
    try:
        return subprocess.run(args, check=True, capture_output=True, text=True,
                              env=env, timeout=120).stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise CleanupError("command_failed:" + Path(args[0]).name) from exc


def safe_path(path):
    require(not any(p.is_symlink() for p in (path, *path.parents)), "symlink_rejected")
    return path


@contextmanager
def locked(path):
    safe_path(path)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        require(stat.S_ISREG(os.fstat(fd).st_mode), "lock_not_regular")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def container_ids(service):
    return command(["docker", "ps", "-aq", "--filter",
                    "label=com.docker.compose.project=iusentra", "--filter",
                    "label=com.docker.compose.service=" + service]).split()


def runtime(repo, expected):
    require(command(["git", "-C", str(repo), "rev-parse", "HEAD"]) == expected,
            "repository_sha_mismatch")
    image = "iusentra-app:" + expected
    result, refs = {}, {}
    template = ('{"image":{{json .Config.Image}},"id":{{json .Image}},'
                '"running":{{json .State.Running}},"health":'
                '{{if .State.Health}}{{json .State.Health.Status}}{{else}}"missing"{{end}}}')
    for service in SERVICES:
        ids = container_ids(service)
        require(len(ids) == 1, "container_count:" + service)
        info = json.loads(command(["docker", "inspect", ids[0], "--format", template]))
        require(isinstance(info, dict) and isinstance(info.get("id"), str)
                and re.fullmatch(r"sha256:[0-9a-f]{64}", info["id"]), "invalid_image_id")
        # I fallback sono quelli del Compose versionato; nessuna immagine
        # omonima di un altro progetto o di un'altra revisione è ammessa.
        native = "iusentra-" + service if service.endswith("-worker") else "iusentra-app"
        require(info["image"] in (image, "iusentra-app", "iusentra-app:latest", native, native + ":latest"),
                "container_image_mismatch:" + service)
        require(info["running"] is True and info["health"] == "healthy",
                "container_unhealthy:" + service)
        result[service] = {"container_id": ids[0], "image_id": info["id"], "health": "healthy"}
        refs[service] = info["image"]
    require(result["app"]["image_id"] == result["static-assets"]["image_id"],
            "container_image_id_mismatch")
    tagged_id, hashes, version = None, None, None
    source_services = []
    for service in SERVICES:
        image_id = result[service]["image_id"]
        labels = json.loads(command(["docker", "image", "inspect", image_id, "--format", "{{json .Config.Labels}}"]))
        require(isinstance(labels, dict) and labels.get("org.opencontainers.image.revision") in (None, "", expected),
                "image_revision_mismatch:" + service)
        if refs[service] == image:
            if tagged_id is None:
                tagged_id = command(["docker", "image", "inspect", image, "--format", "{{.Id}}"])
            require(tagged_id == image_id, "image_tag_id_mismatch:" + service)
            result[service]["verification_method"] = "sha_tag"
            continue
        if hashes is None:
            match = re.search(r'^__version__ = "([0-9.]+)"$', (repo / "pct/__init__.py").read_text(), re.MULTILINE)
            require(match is not None, "image_version_mismatch")
            version = match[1]
            command(["git", "-C", str(repo), "diff", "--exit-code", "HEAD", "--", *SOURCE_FILES])
            hashes = {name: hashlib.sha256(safe_path(repo / name).read_bytes()).hexdigest() for name in SOURCE_FILES}
        require(labels.get("org.opencontainers.image.version") == version, "image_version_mismatch:" + service)
        probe = ("import hashlib,json,pathlib;print(json.dumps({p:hashlib.sha256((pathlib.Path('/app')/p).read_bytes()).hexdigest() "
                 "for p in " + repr(SOURCE_FILES) + "}))")
        observed = json.loads(command(["docker", "exec", result[service]["container_id"], "python", "-c", probe]))
        require(observed == hashes, "container_source_mismatch:" + service)
        result[service]["verification_method"] = "compose_source_hashes"
        source_services.append(service)
    result["verification_method"] = "compose_source_hashes" if source_services else "sha_tag"
    if source_services:
        result.update(version=version, source_hashes=hashes, source_services=source_services)
    return result


def cache_inventory():
    # La selezione implicita di Buildx può puntare a un builder diverso da
    # quello del Docker Engine usato dal deploy e dalla pulizia della cache.
    context = command(["docker", "context", "show"])
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", context), "invalid_docker_context")
    endpoint = json.loads(command(["docker", "context", "inspect", context,
                                   "--format", "{{json .Endpoints.docker.Host}}"] ))
    require(endpoint in ("unix:///var/run/docker.sock", "unix:///run/docker.sock"),
            "nonlocal_docker_context")
    # Lo standalone preflight resta copiabile da solo; qui riusiamo il suo parser.
    source = safe_path(Path(__file__).with_name("cleanup_build_cache.py"))
    require(source.is_file(), "cache_parser_unavailable")
    spec = importlib.util.spec_from_file_location("iusentra_cache_inventory", source)
    require(spec is not None and spec.loader is not None, "cache_parser_unavailable")
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    try:
        inventory = helper.cache_inventory(command, ["docker", "--context", context])
    except helper.CleanupError as exc:
        raise CleanupError(str(exc)) from exc
    return {**inventory, "status": "preserved_unattributed" if inventory["count"] else "empty",
            "docker_context": context, "builder": context, "endpoint": "local_unix_socket",
            "attributed_ids": [], "error": None}


def backups(home):
    root = safe_path(home / "backups")
    snapshots = sorted(root.glob("iusentra-structured-*"))
    require(len(snapshots) == 1, "structured_backup_retention_not_one")
    snapshot = safe_path(snapshots[0])
    payload = safe_path(snapshot / "manifest.json").read_bytes()
    manifest = json.loads(payload)
    require(isinstance(manifest, dict) and manifest.get("schema_version") == 1 and manifest.get("source_of_truth") == "sqlite"
            and manifest.get("scope") == "tenant_studio_databases"
            and manifest.get("retention_count") == 1, "backup_manifest_invalid")
    entries = manifest.get("entries", [])
    require(isinstance(entries, list) and len(entries) == manifest.get("database_count")
            and bool(entries), "backup_database_count_invalid")
    tenants, total = set(), 0
    for item in entries:
        require(isinstance(item, dict), "backup_entry_invalid")
        tenant = item.get("tenant_id", "")
        require(isinstance(tenant, str) and tenant not in ("", ".", "..")
                and "/" not in tenant and "\\" not in tenant and tenant not in tenants
                and item.get("destination") == "studio.db" and item.get("quick_check") == "ok"
                and re.fullmatch(r"[0-9a-f]{64}", item.get("sha256", "")), "backup_entry_invalid")
        target = safe_path(snapshot / tenant / "studio.db")
        require(target.is_file() and target.stat().st_size == item.get("backup_bytes"),
                "backup_file_size_mismatch")
        tenants.add(tenant)
        total += target.stat().st_size
    require(total == manifest.get("backup_bytes"), "backup_total_size_mismatch")
    supplemental = manifest.get("supplemental_technical")
    if supplemental:
        require(isinstance(supplemental, dict) and supplemental.get("index") == "supplemental-technical/preservation-index.json",
                "backup_supplemental_index_invalid")
        data = safe_path(snapshot / supplemental["index"]).read_bytes()
        require(hashlib.sha256(data).hexdigest() == supplemental.get("index_sha256"),
                "backup_supplemental_index_mismatch")
        for item in json.loads(data)["files"]:
            relative = Path(item["stored"])
            require(not relative.is_absolute() and ".." not in relative.parts
                    and relative.parts[0] == "supplemental-technical", "backup_supplemental_path_invalid")
            target = safe_path(snapshot / relative)
            require(target.is_file() and target.stat().st_size == item["bytes"],
                    "backup_supplemental_size_mismatch")
    return {"status": "verified_existing_manifest", "snapshot_count": 1, "retention_count": 1,
            "database_count": len(entries), "backup_bytes": total,
            "manifest_sha256": hashlib.sha256(payload).hexdigest(),
            "content_hashes_recomputed": False,
            "legacy_copies_retained": len(list(root.glob("studio-legale-*-studio-*.db*"))),
            "temporary_snapshot": "retained_unverified" if os.path.lexists(home / "tmp-backup-snapshot") else "absent"}


def translation_socket(app_id):
    """Solo il mount del worker noto, coincidente con la directory tecnica dell'app."""
    mounts = json.loads(command(["docker", "inspect", app_id, "--format", "{{json .Mounts}}"] ))
    data_roots = [Path(m["Source"]) for m in mounts if m.get("Type") == "bind" and m.get("Destination") == "/data"]
    ids = command(["docker", "ps", "-aq", "--filter", "label=com.docker.compose.service=translation"]).split()
    if not ids:
        return None
    require(len(ids) == 1 and len(data_roots) == 1, "translation_mount_unverified")
    template = '{"mounts":{{json .Mounts}},"entrypoint":{{json .Config.Entrypoint}},"cmd":{{json .Config.Cmd}}}'
    info = json.loads(command(["docker", "inspect", ids[0], "--format", template]))
    require(info["entrypoint"] == ["python", "/app/deploy/translation/run_verified_worker.py"]
            and not any(arg.startswith("--socket") for arg in (info["cmd"] or [])), "translation_worker_unverified")
    directory = data_roots[0] / "runtime/traduzione"
    require(any(m.get("Type") == "bind" and m.get("Destination") == "/run/translation"
                and Path(m["Source"]) == directory for m in info["mounts"]), "translation_mount_unverified")
    return safe_path(directory / "motore.sock")


def clean_socket(path):
    if path is None:
        return {"status": "not_configured"}
    safe_path(path)
    if not os.path.lexists(path):
        return {"status": "absent"}
    require(stat.S_ISSOCK(path.lstat().st_mode), "translation_path_not_socket")
    try:
        with locked(path.parent / "worker.lock"):
            before = path.lstat()
            require(stat.S_ISSOCK(before.st_mode), "translation_path_changed")
            with socket.socket(socket.AF_UNIX) as probe:
                probe.settimeout(1)
                try:
                    probe.connect(str(path))
                except ConnectionRefusedError:
                    after = path.lstat()
                    require(stat.S_ISSOCK(after.st_mode) and (before.st_dev, before.st_ino)
                            == (after.st_dev, after.st_ino), "translation_socket_changed")
                    path.unlink()
                    return {"status": "removed_orphan"}
                else:
                    return {"status": "active_preserved"}
    except BlockingIOError:
        return {"status": "locked_preserved"}


def snapshot(home):
    try:
        cache = cache_inventory()
    except (CleanupError, ValueError, TypeError, KeyError) as exc:
        cache = {"status": "error", "error": str(exc) if isinstance(exc, CleanupError) else type(exc).__name__,
                 "count": None, "bytes": None, "reclaimable_count": None, "reclaimable_bytes": None}
    images = command(["docker", "images", "--format", "{{.ID}}", "--no-trunc"]).splitlines()
    return {"free_bytes": shutil.disk_usage(home).free, "image_count": len(set(images)),
            "cache": cache}


def cleanup(repo, expected):
    report = {"schema_version": 1, "expected_sha": expected, "ok": False,
              "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "errors": [],
              "cleanup_attempted": False, "cleanup_complete": False, "before": None, "after": None}
    try:
        require(re.fullmatch(r"[0-9a-f]{40}", expected), "invalid_expected_sha")
        repo = safe_path(repo.absolute())
        with locked(repo.parent / "deploy.lock"):
            report["runtime_before"] = runtime(repo, expected)
            with locked(repo.parent / "backups/.iusentra-backup-maintenance.lock"):
                report["backup"] = backups(repo.parent)
                report["before"] = snapshot(repo.parent)
                require(report["before"]["cache"]["error"] is None, "cache_inventory_unavailable")
                path = translation_socket(report["runtime_before"]["app"]["container_id"])
                env = dict(os.environ, EXPECTED_SHA=expected, IUSENTRA_REPO_DIR=str(repo),
                           IUSENTRA_DOCKER_CACHE_IDS="")
                # Nessun ID ereditato prova da solo l'appartenenza di una cache storica.
                env.pop("IUSENTRA_DOCKER_IMAGE_REPOSITORIES", None)
                env.pop("IUSENTRA_DOCKER_ROLLBACK_IMAGE_FILE", None)
                report["cleanup_attempted"] = True
                output = command(["bash", str(repo / "deploy/hetzner/cleanup_docker_images.sh")], env=env)
                counts = re.search(r"rimosse=(\d+), conservate=(\d+)", output)
                require(counts is not None, "image_cleanup_receipt_missing")
                report["images"] = {"removed": int(counts[1]), "preserved": int(counts[2])}
                report["socket"] = clean_socket(path)
                report["after"] = snapshot(repo.parent)
                require(report["after"]["cache"]["error"] is None, "cache_inventory_unavailable_after")
                report["runtime_after"] = runtime(repo, expected)
                report["ok"] = True
                report["cleanup_complete"] = (report["after"]["cache"]["reclaimable_count"] == 0
                                              and report["backup"]["temporary_snapshot"] == "absent"
                                              and report["backup"]["legacy_copies_retained"] == 0)
    except (CleanupError, OSError, ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
        report["errors"].append(str(exc) if isinstance(exc, CleanupError) else type(exc).__name__)
        if report["cleanup_attempted"] and report["after"] is None:
            try:
                report["after"] = snapshot(repo.parent)
            except (CleanupError, OSError, ValueError, TypeError, KeyError):
                report["errors"].append("after_inventory_failed")
    report["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-sha", required=True)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    report = cleanup(args.repo, args.expected_sha)
    temporary = None
    try:
        safe_path(args.report)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=args.report.parent,
                                         prefix=".post-deploy-cleanup-", delete=False) as handle:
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
    return 0 if report["ok"] and report["cleanup_complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
