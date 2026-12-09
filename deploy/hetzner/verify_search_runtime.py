"""Riscontro della ricerca installata: soli SQLite temporanei e richieste anonime.

Non importa create_app, non apre gli archivi dello studio e non crea sessioni.
Il manifest proviene dal checkout dello SHA verificato dal runner.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile
import time
from types import SimpleNamespace
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

SOURCE_FILES = (
    "pct/global_search/repository.py", "pct/global_search/service.py",
    "pct/global_search/permissions.py", "pct/global_search/models.py",
    "pct/global_search/normalizer.py", "pct/global_search/ranking.py",
    "pct/global_search/schema.py", "pct/global_search/snippets.py",
    "web/services/global_search_access.py", "lex/http_ricerca_studio.py",
    "web/blueprints/global_search.py", "web/blueprints/topbar.py",
    "web/bootstrap/fascicoli_document_view_routes.py",
    "deploy/hetzner/verify_search_runtime.py",
)
HTTP_PATHS = {
    "search": "/api/global-search?q=iusentra_probe_sintetico",
    "suggest": "/api/global-search/suggest?q=iusentra_probe_sintetico",
    "stats": "/api/global-search/stats",
    "topbar": "/api/search/global?q=iusentra_probe_sintetico",
    "document": "/fascicoli/__iusentra_probe_missing__/documenti/__iusentra_probe_missing__/visualizza",
}
SHA = re.compile(r"[0-9a-f]{40}")


class ProbeError(RuntimeError):
    pass


def _require(condition, code):
    if not condition:
        raise ProbeError(code)


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def build_manifest(root, expected_sha):
    _require(SHA.fullmatch(expected_sha), "invalid_expected_sha")
    return {"schema_version": 1, "commit": expected_sha,
            "files": {name: _sha256(Path(root) / name) for name in SOURCE_FILES}}


def verify_sources(root, manifest, expected_sha):
    _require(SHA.fullmatch(expected_sha), "invalid_expected_sha")
    _require(isinstance(manifest, dict) and manifest.get("schema_version") == 1,
             "invalid_source_manifest")
    _require(manifest.get("commit") == expected_sha, "source_manifest_commit_mismatch")
    files = manifest.get("files")
    _require(isinstance(files, dict) and set(files) == set(SOURCE_FILES), "source_manifest_scope_mismatch")
    observed = {}
    for name in SOURCE_FILES:
        value = files[name]
        _require(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value),
                 "invalid_source_fingerprint")
        observed[name] = _sha256(Path(root) / name)
        _require(observed[name] == value, "installed_source_mismatch:" + name)
    return {"ok": True, "count": len(observed), "sha256": observed}


def _lex_page_size(root):
    tree = ast.parse((Path(root) / "lex/http_ricerca_studio.py").read_text(encoding="utf-8"))
    values = [n.value.value for n in tree.body if isinstance(n, ast.Assign)
              and any(isinstance(t, ast.Name) and t.id == "_PER_PAGINA" for t in n.targets)
              and isinstance(n.value, ast.Constant)]
    _require(len(values) == 1 and isinstance(values[0], int) and 1 <= values[0] <= 100,
             "lex_pagination_contract_missing")
    return values[0]


def synthetic_search(root):
    """Esegue il repository installato su un indice nuovo, chiuso prima delle letture."""
    from pct.global_search.models import GlobalSearchDocument
    from pct.global_search.repository import GlobalSearchRepository

    started = time.monotonic()
    page_size = _lex_page_size(root)
    with tempfile.TemporaryDirectory(prefix="iusentra-search-probe-", dir="/tmp") as directory:
        database = Path(directory) / "synthetic.sqlite"
        writer = GlobalSearchRepository(database)
        def add(entity_id, *, query="Campione", tenant="probe-a", private=False, owner="other",
                client="allowed", date="2026-12-01"):
            writer.upsert_document(GlobalSearchDocument(
                tenant_id=tenant, entity_type="documento", entity_id=entity_id,
                title=f"{query} indicizzato", source_url=f"/fascicoli/synthetic/{entity_id}",
                fascicolo_id="synthetic-case", client_id=client, updated_at=date,
                visibility="privato" if private else "studio",
                metadata={"owner_id": owner} if private else {}))
        try:
            _require(writer.fts_enabled, "sqlite_fts5_unavailable")
            for number in range(300):
                add(f"private-{number}", private=True)
            add("visible", date="2026-11-30")
            add("foreign", tenant="probe-b")
            for number in range(330):
                add(f"denied-{number}", query="Paginazione", client="denied")
            for number in range(17):
                add(f"allowed-{number:02}", query="Paginazione", date="2026-11-30")
            add("owned", query="Proprietario", private=True, owner="viewer")
            add("empty-owner", query="Proprietario", private=True, owner="")
        finally:
            writer.close()
        fingerprint = _sha256(database)
        engines = {}
        for engine in ("fts", "like"):
            repository = GlobalSearchRepository(database, read_only=True)
            try:
                _require(repository.fts_enabled, "synthetic_index_not_fts")
                repository.fts_enabled = engine == "fts"
                viewer = SimpleNamespace(id="viewer")
                original_like = repository._search_like
                if engine == "fts":
                    def forbid_fallback(*args, **kwargs):
                        raise ProbeError("fts_probe_used_like_fallback")
                    repository._search_like = forbid_fallback
                try:
                    results = repository.search(tenant_id="probe-a", query="Campione", limit=100, user=viewer)
                finally:
                    repository._search_like = original_like
                _require([r.entity_id for r in results] == ["visible"], "private_results_consume_quota")
                foreign = repository.search(tenant_id="probe-b", query="Campione", limit=100, user=viewer)
                _require([r.entity_id for r in foreign] == ["foreign"], "tenant_isolation_failed")
                owned = repository.search(tenant_id="probe-a", query="Proprietario", limit=100, user=viewer)
                _require([r.entity_id for r in owned] == ["owned"], "private_owner_visibility_failed")
                anonymous = repository.search(tenant_id="probe-a", query="Proprietario", limit=100)
                _require(anonymous == [], "anonymous_private_visibility_failed")
                permitted = lambda row: row["client_id"] == "allowed"
                rows = repository.search(tenant_id="probe-a", query="Paginazione", limit=100,
                                         user=viewer, result_filter=permitted)
                ids = [row.entity_id for row in rows]
                _require(set(ids) == {f"allowed-{n:02}" for n in range(17)} and len(ids) == 17,
                         "domain_filter_consumes_quota")
                repeated = repository.search(tenant_id="probe-a", query="Paginazione", limit=100,
                                             user=viewer, result_filter=permitted)
                _require(ids == [row.entity_id for row in repeated], "unstable_visible_order")
                pages = [ids[offset:offset + page_size] for offset in range(0, len(ids), page_size)]
                _require(sum(pages, []) == ids and len(set(sum(pages, []))) == 17,
                         "visible_pagination_duplicate")
                suggestions = repository.suggest(tenant_id="probe-a", query="Paginazione", limit=8,
                                                user=viewer, result_filter=permitted)
                _require(len(suggestions) == 8 and all("/allowed-" in row["url"] for row in suggestions),
                         "suggest_domain_filter_failed")
                engines[engine] = {"ok": True, "private_before_visible": 300,
                                   "visible_after_private": len(results), "domain_excluded": 330,
                                   "visible_pages": [len(page) for page in pages],
                                   "page_size": page_size, "suggestions": len(suggestions)}
            finally:
                repository.close()
        _require(_sha256(database) == fingerprint, "synthetic_reads_modified_index")
    return {"ok": True, "engines": engines, "sqlite_read_only": True,
            "pagination_scope": "visible_repository_results_with_installed_lex_page_size",
            "elapsed_ms": round((time.monotonic() - started) * 1000)}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def anonymous_http(base_url):
    parsed = urlsplit(base_url)
    _require(parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost"}
             and not parsed.username and not parsed.password and not parsed.query
             and not parsed.fragment and parsed.path in {"", "/"}, "invalid_loopback_base_url")
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    results = {}
    for name, path in HTTP_PATHS.items():
        request = Request(base_url.rstrip("/") + path,
                          headers={"Accept": "application/json", "User-Agent": "IUSENTRA-readonly-probe/1"})
        try:
            response = opener.open(request, timeout=10)
        except HTTPError as error:
            response = error
        except (URLError, TimeoutError, OSError):
            raise ProbeError("anonymous_http_unavailable") from None
        with response:
            status = response.code
            location = response.headers.get("Location", "")
        allowed = status in {401, 403}
        if status in {302, 303}:
            redirect = urlsplit(location)
            allowed = (not redirect.netloc or redirect.netloc == parsed.netloc) and (
                redirect.path == "/login" or redirect.path.startswith("/auth/"))
        results[name] = {"status": status, "access_denied": bool(allowed)}
        _require(allowed, "anonymous_access_barrier_failed:" + name)
    return {"ok": True, "endpoints": results, "authenticated_journey": "not_executed"}


def run_probe(root, manifest, expected_sha, base_url):
    report = {"schema_version": 1, "expected_sha": expected_sha, "ok": False,
              "data_scope": "synthetic_sqlite_and_anonymous_requests", "errors": []}
    try:
        report["sources"] = verify_sources(root, manifest, expected_sha)
        report["search"] = synthetic_search(root)
        report["http"] = anonymous_http(base_url)
        report["ok"] = True
    except ProbeError as error:
        report["errors"].append(str(error))
    except (OSError, ValueError, TypeError):
        report["errors"].append("runtime_probe_input_or_files_unavailable")
    except Exception:
        report["errors"].append("runtime_probe_failed")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-sha", required=True)
    parser.add_argument("--manifest", default="-")
    parser.add_argument("--build-manifest", action="store_true")
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    if args.build_manifest:
        print(json.dumps(build_manifest(root, args.expected_sha), sort_keys=True))
        return 0
    try:
        payload = sys.stdin.read(65537) if args.manifest == "-" else Path(args.manifest).read_text()
        _require(len(payload) <= 65536, "source_manifest_too_large")
        manifest = json.loads(payload)
    except (OSError, ValueError, ProbeError):
        report = {"schema_version": 1, "expected_sha": args.expected_sha, "ok": False,
                  "errors": ["invalid_source_manifest"]}
    else:
        report = run_probe(root, manifest, args.expected_sha, args.base_url)
    print(json.dumps(report, sort_keys=True))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
