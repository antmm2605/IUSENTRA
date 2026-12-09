"""Prepare the reviewed bootstrap delegation without rewriting unrelated code."""
from __future__ import annotations

import hashlib
from pathlib import Path

PATH = Path("web/blueprints/api_v1_react.py")
EXPECTED_BLOB = "e7192a1fe54350051ac5a571005d27c3098b83f6"
OLD = """def global_search_react_bootstrap():
    from web.blueprints.global_search import _service as global_search_service, _tenant_id as global_search_tenant_id

    service = global_search_service()
    try:
        stats = service.stats({"tenant_id": global_search_tenant_id()})
        return jsonify(
            {
                "ok": True,
                "source": "repository_reali",
                "generated_at": _iso_now(),
                "stats": stats,
                "actions": {
                    "search": "/api/global-search",
                    "stats": "/api/global-search/stats",
                    "reindex": "/api/global-search/reindex",
                },
            }
        )
    finally:
        service.repository.close()
"""
NEW = """def global_search_react_bootstrap():
    from web.services.global_search_bootstrap import risposta_bootstrap_ricerca

    return risposta_bootstrap_ricerca()
"""


def main() -> None:
    original = PATH.read_bytes()
    identity = hashlib.sha1(b"blob " + str(len(original)).encode() + b"\0" + original).hexdigest()
    if identity != EXPECTED_BLOB:
        raise SystemExit("Bootstrap source changed: review the exact function before applying.")
    source = original.decode("utf-8")
    if source.count(OLD) != 1:
        raise SystemExit("Bootstrap function is not unique.")
    PATH.write_text(source.replace(OLD, NEW, 1), encoding="utf-8", newline="")
    print("Reviewed global-search bootstrap delegation applied.")


if __name__ == "__main__":
    main()
