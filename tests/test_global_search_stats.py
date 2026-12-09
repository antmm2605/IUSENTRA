from __future__ import annotations

import pytest

from tests.test_global_search_api import _cfg_web, _crea_utente
from web.app import create_app


def _login(client):
    return client.post(
        "/login",
        data={"username": "operatore", "password": "Operatore123!"},
        follow_redirects=True,
    )


@pytest.mark.parametrize("endpoint", ["/api/global-search/stats", "/api/v1/ui/global-search"])
def test_global_search_stats_endpoint_non_costruisce_context_completo(tmp_path, monkeypatch, endpoint):
    import web.blueprints.global_search as routes

    app = create_app(_cfg_web(tmp_path))
    _crea_utente(app)
    monkeypatch.setattr(routes, "_context", lambda: (_ for _ in ()).throw(AssertionError("_context non deve essere chiamato")))

    with app.test_client() as client:
        _login(client)
        response = client.get(endpoint)

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["ok"] is True
    assert "stats" in payload


def test_global_search_indice_vuoto_non_reindicizza_sincrono(tmp_path, monkeypatch):
    from pct.global_search.service import GlobalSearchService

    app = create_app(_cfg_web(tmp_path))
    _crea_utente(app)

    def _forbidden_reindex(self, ctx):
        raise AssertionError("reindex sincrono non consentito durante la ricerca")

    monkeypatch.setattr(GlobalSearchService, "reindex", _forbidden_reindex)

    with app.test_client() as client:
        _login(client)
        response = client.get("/api/global-search?q=Rossi")

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["ok"] is True
    assert payload["indexing_required"] is True
    assert payload["results"] == []


def test_global_search_reindex_esplicito_resta_operativo(tmp_path, monkeypatch):
    from pct.global_search.service import GlobalSearchService

    app = create_app(_cfg_web(tmp_path))
    _crea_utente(app)
    called = {"value": False}

    def _fake_reindex(self, ctx):
        called["value"] = True
        return {"tenant_id": ctx["tenant_id"], "total": 0, "by_type": {}, "last_indexed_at": ""}

    monkeypatch.setattr(GlobalSearchService, "reindex", _fake_reindex)

    with app.test_client() as client:
        _login(client)
        response = client.post("/api/global-search/reindex")

    assert response.status_code == 200
    assert called["value"] is True
    assert response.get_json()["ok"] is True


def test_global_search_stats_riservate_a_chi_configura_lo_studio(tmp_path, monkeypatch):
    import web.blueprints.global_search as routes

    app = create_app(_cfg_web(tmp_path))
    _crea_utente(app, permessi={"fascicoli.leggi"})
    chiamate = []

    def vietato(*args, **kwargs):
        chiamate.append(True)
        raise AssertionError("Il lettore non deve aprire le statistiche dello studio.")

    monkeypatch.setattr(routes, "_service", vietato)
    with app.test_client() as client:
        _login(client)
        response = client.get("/api/global-search/stats")
    assert response.status_code == 403
    assert response.get_json()["ok"] is False
    assert "stats" not in response.get_json()
    assert chiamate == []

def test_react_search_bootstrap_does_not_expose_studio_counts(tmp_path):
    app = create_app(_cfg_web(tmp_path))
    _crea_utente(app, permessi={"fascicoli.leggi"})
    with app.test_client() as client:
        _login(client)
        response = client.get("/api/v1/ui/global-search")
    assert response.status_code == 403
    assert response.get_json()["ok"] is False
    assert "stats" not in response.get_json()


def test_react_search_bootstrap_is_read_only_on_existing_index(tmp_path, monkeypatch):
    import web.blueprints.global_search as routes
    from tests.test_global_search_api import _indice_documenti_vivi

    app = create_app(_cfg_web(tmp_path))
    admin = _crea_utente(app)
    _indice_documenti_vivi(app, admin, negati=0, visibili=1)
    original = routes._service
    calls = []

    def readonly(*, read_only=False):
        calls.append(read_only)
        assert read_only, "Il bootstrap non deve creare o migrare l'indice."
        return original(read_only=read_only)

    monkeypatch.setattr(routes, "_service", readonly)
    with app.test_client() as client:
        _login(client)
        response = client.get("/api/v1/ui/global-search")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["ok"] is True and payload["stats"]["total"] > 0
    assert payload["actions"]["search"] == "/api/global-search"
    assert calls == [True]
