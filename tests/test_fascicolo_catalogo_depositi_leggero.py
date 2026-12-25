"""Il catalogo dei tipi di deposito arriva solo alla pagina del deposito (verifica del 01/11/2026: 2,7 MB a ogni apertura)."""

from __future__ import annotations

from tests.test_strumenti_legali import _cfg_web

HEADERS = {"Accept": "application/json"}


def test_sezione_depositi_senza_catalogo_e_pagina_deposito_con_catalogo(tmp_path):
    from pct.fascicoli import TipoFascicolo
    from web.app import create_app
    from web.helpers import get_fascicoli

    app = create_app(_cfg_web(tmp_path))
    with app.test_client() as client:
        client.post("/login", data={"username": "admin", "password": "admin"}, follow_redirects=True)
        with app.test_request_context("/"):
            from flask import g

            g.utente_corrente = None
            fascicolo = get_fascicoli().nuovo("Rossi c. Bianchi", TipoFascicolo.CIVILE)
        sezione = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/depositi", headers=HEADERS).get_json()
        assert not (sezione.get("depositCatalog") or {}).get("entries")
        pagina = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}?include=depositi,catalogo_depositi", headers=HEADERS).get_json()
        assert len(pagina["depositCatalog"]["entries"]) > 100


def test_le_sezioni_non_rispediscono_la_lettura_iniziale(tmp_path, monkeypatch):
    """La Lettura viaggia nel dettaglio solo se chiesta (include=lettura o all).

    Dal 18/11/2026 nemmeno la prima apertura la incorpora (fino a 215 KB su 280 KB):
    il pannello della Lettura la chiede quando l'avvocato lo apre.
    """
    from pct.fascicoli import TipoFascicolo
    from web.app import create_app
    from web.helpers import get_fascicoli
    from web.services import react_fascicoli_bridge

    lettura = {"intestazione": {"fonte_valore_causa": {}}, "cronologia": ["prova"]}
    monkeypatch.setattr(react_fascicoli_bridge, "_initial_lettura_fascicolo", lambda _fid: dict(lettura))
    app = create_app(_cfg_web(tmp_path))
    with app.test_client() as client:
        client.post("/login", data={"username": "admin", "password": "admin"}, follow_redirects=True)
        with app.test_request_context("/"):
            from flask import g

            g.utente_corrente = None
            fascicolo = get_fascicoli().nuovo("Rossi c. Bianchi", TipoFascicolo.CIVILE)
        base = f"/api/v1/ui/fascicoli/{fascicolo.id}"
        for richiesta in (f"{base}?include=depositi", f"{base}?include=depositi,catalogo_depositi", base):
            assert client.get(richiesta, headers=HEADERS).get_json().get("initialLettura") is None, richiesta
        assert client.get(f"{base}?include=lettura", headers=HEADERS).get_json()["initialLettura"] == lettura
