from tests.test_applicazioni import _cfg_web
from web.app import create_app


def test_calendar_demo_api_connect_sync_and_hide_credentials(tmp_path):
    app = create_app(_cfg_web(tmp_path))
    app.config["API_KEY"] = "react-test-key"
    headers = {"X-API-Key": "react-test-key"}

    with app.test_client() as client:
        connected = client.post("/api/v1/ui/calendari/demo/connect", json={}, headers=headers)
        assert connected.status_code == 200
        connected_payload = connected.get_json()
        assert connected_payload["ok"] is True
        account_id = connected_payload["accounts"][0]["id"]

        listed = client.get("/api/v1/ui/calendari/accounts", headers=headers)
        assert listed.status_code == 200
        listed_payload = listed.get_json()
        raw = listed.get_data(as_text=True)
        assert listed_payload["accounts"][0]["id"] == account_id
        assert "encrypted_credentials" not in raw
        assert "access_token" not in raw
        assert "refresh_token" not in raw

        synced = client.post(f"/api/v1/ui/calendari/accounts/{account_id}/sync", json={}, headers=headers)
        assert synced.status_code == 200
        assert synced.get_json()["ok"] is True


def test_lex_collega_e_sincronizza_calendario_di_prova(tmp_path):
    from tests.test_applicazioni import _crea_operatore, _login

    app = create_app(_cfg_web(tmp_path))
    _crea_operatore(app)
    with app.test_client() as client:
        _login(client)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        proposta = lex("Collega il calendario di prova")["lex_unified_chat"]["renderer_blocks"][0]
        assert not client.get("/api/v1/ui/calendari/accounts").get_json()["accounts"]
        conferma = proposta["actions"][0]["prompt"]
        collegato = lex(conferma)
        assert "Calendario di prova locale collegato" in collegato["answer"]
        scheda = collegato["lex_unified_chat"]["renderer_blocks"][0]
        account = client.get("/api/v1/ui/calendari/accounts").get_json()["accounts"][0]
        assert {"label": "ID account", "value": account["id"]} in scheda["fields"]
        assert "non è più valida" in lex(conferma)["answer"]

        proposta_sync = lex(scheda["actions"][-1]["prompt"])["lex_unified_chat"]["renderer_blocks"][0]
        sync = lex(proposta_sync["actions"][0]["prompt"])
        assert "ricevuti" in repr(sync["lex_unified_chat"]["renderer_blocks"]).lower()
        assert "encrypted_credentials" not in repr(collegato) and "access_token" not in repr(sync)
        cronologia = lex("Mostra la cronologia delle sincronizzazioni del calendario")
        assert "pagina" in cronologia["answer"].lower()


def test_lex_avvio_oauth_valida_studio_sessione_e_fornitore(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from urllib.parse import parse_qs, urlsplit

    from tests.test_applicazioni import _crea_operatore, _login
    from web.services import react_impostazioni_calendar as calendario

    monkeypatch.setenv("GOOGLE_CALENDAR_CLIENT_ID", "client-google-prova")
    monkeypatch.setenv("GOOGLE_CALENDAR_CLIENT_SECRET", "segreto-google-prova")
    monkeypatch.setenv("MICROSOFT_CALENDAR_CLIENT_ID", "client-microsoft-prova")
    monkeypatch.setenv("MICROSOFT_CALENDAR_CLIENT_SECRET", "segreto-microsoft-prova")
    chiamate = []

    def scambio_simulato(url, *, data, timeout):
        chiamate.append((url, data["code"]))
        return SimpleNamespace(status_code=200, json=lambda: {
            "access_token": "accesso-simulato", "refresh_token": "rinnovo-simulato", "email": "calendario@example.test",
        })

    monkeypatch.setattr(calendario.requests, "post", scambio_simulato)
    app = create_app(_cfg_web(tmp_path))
    _crea_operatore(app)

    for domanda, provider, dominio in (
        ("Collega Google Calendar", "google", "accounts.google.com"),
        ("Collega Outlook", "microsoft", "login.microsoftonline.com"),
    ):
        with app.test_client() as client:
            _login(client)
            risposta = client.post("/api/assistente/context", json={"question": domanda}).get_json()
            azione = risposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]
            assert azione["href"].endswith(f"/calendari/{provider}/avvia-collegamento")
            avvio = client.get(azione["href"])
            assert avvio.status_code == 302 and avvio.headers["Cache-Control"] == "no-store"
            destinazione = urlsplit(avvio.location)
            assert destinazione.hostname == dominio
            stato = parse_qs(destinazione.query)["state"][0]
            callback = f"/api/v1/ui/calendari/{provider}/callback"
            prova = {"code": f"codice-{provider}", "state": stato}
            conteggio = len(chiamate)
            assert client.get(callback, query_string={**prova, "state": "a" * 24}).status_code == 400
            altro_provider = "microsoft" if provider == "google" else "google"
            assert client.get(f"/api/v1/ui/calendari/{altro_provider}/callback", query_string=prova).status_code == 400
            with app.test_client() as altra_sessione:
                _login(altra_sessione)
                assert altra_sessione.get(callback, query_string=prova).status_code == 400
            assert len(chiamate) == conteggio
            esito = client.get(callback, query_string=prova)
            assert esito.status_code == 302
            assert "impostazioni" in esito.location
            assert len(chiamate) == conteggio + 1
            assert client.get(callback, query_string=prova).status_code == 400
            assert len(chiamate) == conteggio + 1
            account = client.get("/api/v1/ui/calendari/accounts").get_json()["accounts"]
            assert any(row["provider"] == provider and row["status"] == "active" for row in account)


def test_lex_collega_webcal_in_sola_lettura_dopo_conferma(tmp_path, monkeypatch):
    from pct.calendar_sync import GestioneCalendarSync
    from tests.test_applicazioni import _crea_operatore, _login

    sorgente = "https://calendar.example.test/pubblico.ics?prova=1"
    chiamate = []

    def carica_ics_simulato(self, source_url, *, request_get=None):
        chiamate.append(source_url)
        testo = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n"
        return {"url": source_url, "raw": testo.encode(), "text": testo, "content_type": "text/calendar"}

    monkeypatch.setattr(GestioneCalendarSync, "_fetch_remote_ics", carica_ics_simulato)
    app = create_app(_cfg_web(tmp_path))
    _crea_operatore(app)
    with app.test_client() as client:
        _login(client)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        rifiuto = lex('Collega WebCal "Calendario locale" con link http://localhost/prova.ics')
        assert "non è valido" in rifiuto["answer"] and not chiamate
        comando = f'Collega WebCal "Udienza di prova" con link {sorgente}'
        proposta = lex(comando)["lex_unified_chat"]["renderer_blocks"][0]
        assert proposta["title"] == "Udienza di prova" and sorgente not in repr(proposta)
        conferma = proposta["actions"][0]["prompt"]
        assert not chiamate
        collegato = lex(conferma)
        assert collegato["answer"] == "Calendario esterno collegato."
        assert chiamate == [sorgente]
        dati = client.get("/api/v1/ui/calendari/accounts").get_json()
        webcal = next(account for account in dati["accounts"] if account["provider"] == "webcal")
        assert webcal["calendars"][0]["direction"] == "inbound"
        assert "non è più valida" in lex(conferma)["answer"]
        nuovo = lex(comando)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        assert "già collegata" in lex(nuovo)["answer"]
        assert chiamate == [sorgente]
