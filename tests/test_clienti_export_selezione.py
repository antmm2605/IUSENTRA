"""«Esporta» e «Esporta selezione» della pagina React dei Clienti scaricano il CSV (difetto del link /clienti/esporta)."""

from __future__ import annotations

from pathlib import Path

from tests.test_strumenti_legali import _cfg_web


def test_export_csv_tutti_e_solo_selezionati(tmp_path):
    from pct.clienti import TipoCliente
    from web.app import create_app
    from web.helpers import get_clienti

    app = create_app(_cfg_web(tmp_path))
    with app.test_client() as client:
        client.post("/login", data={"username": "admin", "password": "admin"}, follow_redirects=True)
        with app.test_request_context("/"):
            from flask import g

            g.utente_corrente = None
            gestione = get_clienti()
            primo = gestione.nuovo(TipoCliente.PERSONA_FISICA, nome="Primo", cognome="Prova")
            gestione.nuovo(TipoCliente.PERSONA_FISICA, nome="Secondo", cognome="Prova")
        tutti = client.get("/clienti/export.csv").get_data(as_text=True)
        scelti = client.get(f"/clienti/export.csv?ids={primo.id}").get_data(as_text=True)
    assert "Primo" in tutti and "Secondo" in tutti
    assert "Primo" in scelti and "Secondo" not in scelti


def test_la_pagina_react_non_usa_il_percorso_inesistente():
    sorgente = Path("frontend/src/components/AnagraficaClientiPage.tsx").read_text(encoding="utf-8")
    assert "/clienti/esporta" not in sorgente
    assert "/clienti/export.csv" in sorgente


def test_collaboratori_del_fascicolo_non_finiscono_nel_dettaglio_react():
    from web.bootstrap.react_route_gate import _excluded

    assert _excluded("/fascicoli/F1/collaboratori") is True
    assert _excluded("/fascicoli/F1") is False


def test_lex_esporta_il_cliente_esatto_tramite_il_download_nativo(tmp_path):
    from tests.test_lex_assistente_context_real_requests import _login, _seed_studio_con_moscato

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(question):
            response = client.post("/api/assistente/context", json={"question": question})
            assert response.status_code == 200
            return response.get_json()

        def download(question):
            scheda = lex(question)["lex_unified_chat"]["renderer_blocks"][0]
            risposta = client.get(scheda["actions"][0]["href"])
            assert risposta.status_code == 200
            return risposta

        csv = download('Esporta i clienti CSV cliente "Moscato"')
        assert "text/csv" in csv.content_type
        assert "Moscato" in csv.get_data(as_text=True)
        assert len(csv.get_data(as_text=True).strip().splitlines()) == 2

        pdf = download('Scarica i clienti PDF cerca "Moscato"')
        assert pdf.content_type == "application/pdf"
        assert pdf.data.startswith(b"%PDF-")

        assert "un solo cliente visibile" in lex('Esporta i clienti CSV cliente "Inesistente"')["answer"]
        assert "un solo valore" in lex('Esporta i clienti CSV cerca "Moscato" cerca "Rossi"')["answer"]
        assert "non è disponibile" in lex('Esporta i clienti PDF cliente "Moscato"')["answer"]
        assert "usa le virgolette" in lex("Esporta i clienti CSV nome Moscato")["answer"].lower()
