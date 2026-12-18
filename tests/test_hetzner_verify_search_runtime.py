"""Riscontro installato: FTS reale, fallback LIKE e HTTP anonimo senza archivi reali."""
from __future__ import annotations

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading

import pytest

from deploy.hetzner import verify_search_runtime as probe

ROOT = Path(__file__).resolve().parents[1]
COMMIT = "a" * 40


@contextmanager
def anonymous_server(status=401, location=""):
    observed = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            observed.append({"path": self.path, "cookie": self.headers.get("Cookie"),
                             "authorization": self.headers.get("Authorization")})
            self.send_response(status)
            if location:
                self.send_header("Location", location)
            self.end_headers()
            self.wfile.write(b"synthetic body not included in the receipt")
        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", observed
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_installed_native_fts_like_acl_and_page_contract():
    report = probe.synthetic_search(ROOT)
    assert report["ok"] and report["sqlite_read_only"]
    for engine in ("fts", "like"):
        result = report["engines"][engine]
        assert result["private_before_visible"] == 300
        assert result["visible_after_private"] == 1
        assert result["domain_excluded"] == 330
        assert result["visible_pages"] == [8, 8, 1]
        assert result["suggestions"] == 8


def test_full_probe_hashes_installed_source_and_uses_only_anonymous_gets():
    manifest = probe.build_manifest(ROOT, COMMIT)
    with anonymous_server() as (url, requests):
        report = probe.run_probe(ROOT, manifest, COMMIT, url)
    assert report["ok"] and report["errors"] == []
    assert report["sources"]["count"] == len(probe.SOURCE_FILES)
    assert len(requests) == len(probe.HTTP_PATHS)
    assert all(item["cookie"] is None and item["authorization"] is None for item in requests)
    assert {item["path"] for item in requests} == set(probe.HTTP_PATHS.values())
    assert report["http"]["authenticated_journey"] == "not_executed"
    assert "synthetic body" not in json.dumps(report)


@pytest.mark.parametrize("change", ["hash", "commit", "scope"])
def test_source_disagreement_stops_before_any_search_or_http(change, monkeypatch):
    manifest = probe.build_manifest(ROOT, COMMIT)
    if change == "hash":
        manifest["files"][probe.SOURCE_FILES[0]] = "0" * 64
    elif change == "commit":
        manifest["commit"] = "b" * 40
    else:
        manifest["files"]["../outside"] = "0" * 64
    monkeypatch.setattr(probe, "synthetic_search", lambda root: pytest.fail("motore avviato prima del confronto fonti"))
    monkeypatch.setattr(probe, "anonymous_http", lambda url: pytest.fail("HTTP prima del confronto fonti"))
    report = probe.run_probe(ROOT, manifest, COMMIT, "http://127.0.0.1:8080")
    assert not report["ok"] and len(report["errors"]) == 1


@pytest.mark.parametrize("status,location", [(401, ""), (403, ""), (302, "/login?next=%2F")])
def test_anonymous_status_only_accepts_authentication_barriers(status, location):
    with anonymous_server(status, location) as (url, observed):
        report = probe.anonymous_http(url)
    assert report["ok"] and len(observed) == len(probe.HTTP_PATHS)
    assert all(item["access_denied"] for item in report["endpoints"].values())


@pytest.mark.parametrize("status,location", [(200, ""), (404, ""), (500, ""), (302, "https://other.example/login")])
def test_success_missing_route_or_external_redirect_is_not_claimed_as_acl(status, location):
    with anonymous_server(status, location) as (url, observed):
        with pytest.raises(probe.ProbeError, match="anonymous_access_barrier_failed"):
            probe.anonymous_http(url)
    assert len(observed) == 1  # Redirect mai seguito, risposta business mai consultata.


@pytest.mark.parametrize("url", ["https://127.0.0.1", "http://external.example", "http://user:secret@127.0.0.1",
                                 "http://127.0.0.1/private", "http://127.0.0.1?token=secret"])
def test_probe_rejects_non_loopback_or_credentialled_targets(url):
    with pytest.raises(probe.ProbeError, match="invalid_loopback_base_url"):
        probe.anonymous_http(url)


def test_source_manifest_requires_full_commit():
    with pytest.raises(probe.ProbeError, match="invalid_expected_sha"):
        probe.build_manifest(ROOT, "abcdef0")
