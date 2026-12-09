#!/usr/bin/env python3
"""Collaudo browser della ricerca: dati sintetici, Flask locale, bundle pubblicato."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]


def _fingerprints(root: Path, index: Path, docs: Path) -> dict[str, str]:
    paths = [index, *sorted(docs.rglob("*"))]
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in paths if path.is_file()
    }


def _browser(fixture: Path) -> int:
    process = subprocess.Popen(
        ["node", str(ROOT / "tools/testing/search_access_browser.mjs"), str(fixture)],
        cwd=ROOT / "frontend", start_new_session=True,
    )
    try:
        return process.wait(timeout=110)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=10)
        return 124


def _phase(root: Path, output: Path, phase: str) -> dict:
    from werkzeug.serving import make_server
    from tests.test_global_search_api import _cfg_web, _crea_utente, _indice_documenti_vivi
    from pct.global_search.repository import GlobalSearchRepository
    from pct.global_search.service import default_global_search_db_path
    from web.app import create_app

    root.mkdir(parents=True)
    config = _cfg_web(root)
    config.update(
        SERVER_NAME=None, SESSION_COOKIE_SECURE=False, SESSION_COOKIE_DOMAIN=None,
        PREFERRED_URL_SCHEME="http", MULTI_TENANT=False,
    )
    app = create_app(config)
    reader = _crea_utente(app, username="lettore-browser", permessi={"fascicoli.leggi"})
    admin = _crea_utente(app, username="admin-browser")
    if phase == "populated":
        data = _indice_documenti_vivi(app, reader, negati=2, visibili=3)
        index, allowed = data.path, sorted(data.ammessi)
    else:
        index = default_global_search_db_path(app.config["SEARCH_INDEX"])
        app.config["GLOBAL_SEARCH_INDEX"] = str(index)
        GlobalSearchRepository(index).close()
        allowed = []
    docs = Path(app.config["FASCICOLI_DOCS"])
    before = _fingerprints(root, index, docs)
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    fixture = root / "browser-fixture.json"
    fixture.write_text(json.dumps({
        "base_url": f"http://127.0.0.1:{server.server_port}", "phase": phase,
        "output_dir": str(output), "allowed": allowed, "password": "Operatore123!",
        "users": {"reader": reader.username, "admin": admin.username},
    }), encoding="utf-8")
    thread.start()
    try:
        code = _browser(fixture)
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
    after = _fingerprints(root, index, docs)
    receipt_path = output / f"{phase}-browser.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8")) if receipt_path.is_file() else {}
    return {
        "phase": phase, "browser_exit": code, "browser": receipt,
        "synthetic_inputs_unchanged": before == after,
        "synthetic_files_checked": len(before),
        "passed": code == 0 and receipt.get("passed") is True and before == after,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "artifacts/search-access")
    args = parser.parse_args()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT))
    report = {"schema_version": 1, "synthetic_only": True, "server": "127.0.0.1",
              "github_sha": os.environ.get("GITHUB_SHA", ""), "passed": False, "phases": []}
    try:
        manifest = ROOT / "web/static/react/.vite/manifest.json"
        report["react_manifest_sha256"] = hashlib.sha256(manifest.read_bytes()).hexdigest()
        with tempfile.TemporaryDirectory(prefix="iusentra-search-browser-") as folder:
            temporary = Path(folder)
            os.environ["PCT_DATA_ROOT"] = str(temporary)
            os.environ["PCT_TENANTS_REGISTRY"] = str(temporary / "tenants.json")
            for phase in ("populated", "empty"):
                report["phases"].append(_phase(temporary / phase, output, phase))
        report["passed"] = all(item["passed"] for item in report["phases"])
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
    (output / "receipt.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("SEARCH_BROWSER_RECEIPT=" + json.dumps(report, sort_keys=True), flush=True)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
