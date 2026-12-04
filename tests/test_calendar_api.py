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


def test_lex_collega_e_sincronizza_calendario_di_prova(tmp_path, monkeypatch):
    from pct.auth import Utente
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


        def prepara(domanda):
            [scheda] = lex(domanda)["lex_unified_chat"]["renderer_blocks"]
            return scheda["actions"][0]["prompt"]

        def calendari():
            return client.get("/api/v1/ui/calendari/accounts").get_json()

        [demo] = calendari()["connected_calendars"]
        sincronizza = f"Sincronizza il calendario ID {demo['id']}"
        assert "non è presente" in lex("Sincronizza il calendario ID inesistente")["answer"]
        conferma_sync = prepara(sincronizza)
        permesso = Utente.ha_permesso
        with monkeypatch.context() as limitato:
            limitato.setattr(Utente, "ha_permesso", lambda utente, chiave:
                             chiave != "admin.configura" and permesso(utente, chiave))
            assert "non consente di sincronizzare" in lex(conferma_sync)["answer"]
        pausa = f"Metti in pausa il calendario ID {demo['id']}"
        assert "non è presente" in lex("Metti in pausa il calendario ID inesistente")["answer"]
        conferma_pausa = prepara(pausa)
        assert calendari()["connected_calendars"][0]["enabled"]
        assert "In pausa" in lex(conferma_pausa)["answer"]
        assert not calendari()["connected_calendars"][0]["enabled"]
        assert "in pausa" in lex(sincronizza)["answer"]
        obsoleta = lex(conferma_sync)
        assert "cambiato" in obsoleta["answer"]
        assert "lex_unified_chat" not in obsoleta
        assert "non è più valida" in lex(conferma_sync)["answer"]
        assert "già nello stato" in lex(pausa)["answer"]
        assert "non è più valida" in lex(conferma_pausa)["answer"]
        assert "Stato: Attivo" in lex(prepara(f"Riattiva il calendario ID {demo['id']}"))["answer"]
        assert calendari()["connected_calendars"][0]["enabled"]

        scollega = f"Scollega l’account calendario ID {account['id']}"
        assert "Nessun account calendario" in lex("Scollega l’account calendario ID inesistente")["answer"]
        conferma_disconnessione = prepara(scollega)
        assert calendari()["accounts"][0]["id"] == account["id"]
        assert "scollegato" in lex(conferma_disconnessione)["answer"].lower()
        assert calendari()["accounts"] == []
        assert not calendari()["connected_calendars"][0]["enabled"]
        assert "non è più valida" in lex(conferma_disconnessione)["answer"]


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


def test_lex_modifica_e_rimuove_solo_il_profilo_webcal_confermato(tmp_path):
    from tests.test_applicazioni import _crea_operatore, _login
    from web.helpers import get_calendar_sync

    app = create_app(_cfg_web(tmp_path))
    _crea_operatore(app)
    nome = "Calendario udienze"
    with app.app_context():
        configurazione = get_calendar_sync()
        primo = configurazione.create_profile(nome=nome, provider="webcal", source_url="https://example.test/primo.ics")
        secondo = configurazione.create_profile(nome=nome, provider="webcal", source_url="https://example.test/secondo.ics")

    with app.test_client() as client:
        _login(client)

        def lex(domanda):
            risposta = client.post("/api/assistente/context", json={"question": domanda})
            assert risposta.status_code == 200
            return risposta.get_json()

        def prepara(domanda):
            risposta = lex(domanda)
            assert "example.test" not in repr(risposta)
            [scheda] = risposta["lex_unified_chat"]["renderer_blocks"]
            return scheda["actions"][0]["prompt"]

        def profili():
            with app.app_context():
                return {profilo["id"]: profilo for profilo in get_calendar_sync().list_profiles()}

        assert "Più calendari" in lex(f'Mostra i calendari collegati "{nome}"')["answer"]
        assert "non è presente" in lex("Mostra i calendari collegati ID inesistente")["answer"]
        assert "si applica a conflitti e sincronizzazioni" in lex("Mostra i calendari collegati stato completate")["answer"]
        assert "Più calendari" in lex(f'Metti in pausa il profilo calendario "{nome}"')["answer"]
        assert "Indica l’ID" in lex(f'Rimuovi il profilo calendario "{nome}"')["answer"]
        pausa = f"Metti in pausa il profilo calendario ID {primo['id']}"
        assert profili()[primo["id"]]["enabled"]
        assert "In pausa" in lex(prepara(pausa))["answer"]
        assert not profili()[primo["id"]]["enabled"] and profili()[secondo["id"]]["enabled"]
        stato = lex(f"Mostra i calendari collegati ID {primo['id']}")
        scheda, _ = stato["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Attivazione", "value": "In pausa"} in scheda["fields"]
        assert {"label": "ID profilo", "value": primo["id"]} in scheda["fields"]
        assert secondo["id"] not in repr(stato) and "example.test" not in repr(stato)

        elimina = f"Rimuovi il profilo calendario ID {primo['id']}"
        conferma_precedente = prepara(elimina)
        nativo = client.post(f"/api/v1/ui/impostazioni/calendari/profili/{primo['id']}/stato")
        assert nativo.status_code == 200 and nativo.get_json()["profile"]["enabled"]
        assert "cambiato" in lex(conferma_precedente)["answer"]
        assert set(profili()) == {primo["id"], secondo["id"]}
        conferma = prepara(elimina)
        assert "eliminato" in lex(conferma)["answer"].lower()
        assert set(profili()) == {secondo["id"]} and profili()[secondo["id"]]["enabled"]


def test_lex_risoluzione_conflitto_calendario_verifica_la_voce_corrente(tmp_path):
    from pct.agenda import TipoAppuntamento
    from tests.test_applicazioni import _crea_operatore, _login
    from web.services.react_impostazioni_calendar import _engine

    app = create_app(_cfg_web(tmp_path))
    _crea_operatore(app)
    with app.app_context():
        engine = _engine()
        locale = engine.agenda.aggiungi("Udienze dello studio", TipoAppuntamento.UDIENZA, "2027-01-15T10:00:00")
        altra = engine.agenda.aggiungi("Riunione distinta", TipoAppuntamento.RIUNIONE, "2027-02-15T10:00:00")

        def crea_conflitto(voce, remoto):
            return engine.conflicts.create_conflict(
                tenant_id=engine.tenant_id, local_type="agenda", local_id=voce.id, provider="demo",
                conflict_type="modifica_concorrente", local_snapshot=voce.to_dict(), remote_snapshot=remoto,
            )["id"]

        esatto = crea_conflitto(locale, {
            "title": "Udienza dal calendario", "start": "2027-01-15T12:00:00+01:00", "end": "2027-01-15T13:00:00+01:00",
        })
        da_ignorare = crea_conflitto(altra, {"title": "Udienze diverse", "deleted": True})

    with app.test_client() as client:
        _login(client)

        def lex(domanda):
            risposta = client.post("/api/assistente/context", json={"question": domanda})
            assert risposta.status_code == 200
            return risposta.get_json()

        def prepara(comando):
            [scheda] = lex(comando)["lex_unified_chat"]["renderer_blocks"]
            return scheda["actions"][0]["prompt"]

        elenco = lex("Mostra i conflitti del calendario stato aperti")
        assert esatto in repr(elenco) and da_ignorare in repr(elenco)
        assert "stato aperti, risolti o ignorati" in lex("Mostra i conflitti del calendario stato completate")["answer"]
        assert "specifico indica il suo ID" in lex('Mostra i conflitti del calendario "Udienza"')["answer"]
        richiesta = f"Risolvi il conflitto calendario ID {esatto}"
        [riepilogo] = lex(richiesta)["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Voce in IUSENTRA", "value": locale.titolo} in riepilogo["fields"]
        assert {"label": "Voce sul calendario", "value": "Udienza dal calendario"} in riepilogo["fields"]
        remoto = next(azione["prompt"] for azione in riepilogo["actions"] if azione["label"] == "Usa calendario esterno")
        conferma_precedente = prepara(remoto)
        with app.app_context():
            _engine().agenda.modifica(locale.id, titolo="Udienza riesaminata in studio")
        assert "Il conflitto è cambiato" in lex(conferma_precedente)["answer"]

        conferma = prepara(remoto)
        assert "Stato: Risolto" in lex(conferma)["answer"]
        assert "non è più valida" in lex(conferma)["answer"]
        assert "non è aperto" in lex(richiesta)["answer"]
        richiesta_ignora = f"Risolvi il conflitto calendario ID {da_ignorare}"
        [ignora] = lex(richiesta_ignora)["lex_unified_chat"]["renderer_blocks"]
        assert "Usa calendario esterno" not in {azione["label"] for azione in ignora["actions"]}
        assert "non contiene una voce con data" in lex(richiesta_ignora + " usa il calendario esterno")["answer"]
        assert "Stato: Ignorato" in lex(prepara(richiesta_ignora + " ignora"))["answer"]
        assert "Nessuna voce disponibile" in lex("Mostra i conflitti del calendario")["answer"]
        chiuso, _ = lex(
            f"Mostra la cronologia dei conflitti del calendario ID {esatto} stato risolti"
        )["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Decisione registrata", "value": "Usa calendario esterno"} in chiuso["fields"]
        ignorati = lex("Mostra la cronologia dei conflitti del calendario stato ignorati")
        assert da_ignorare in repr(ignorati) and esatto not in repr(ignorati)

    with app.app_context():
        engine = _engine()
        assert engine.agenda.get(locale.id).titolo == "Udienza dal calendario"
        assert engine.agenda.get(altra.id).titolo == altra.titolo
        assert engine.conflicts.get(esatto, engine.tenant_id)["status"] == "resolved"
        assert engine.conflicts.get(da_ignorare, engine.tenant_id)["status"] == "ignored"


def test_lex_pagina_le_sincronizzazioni_del_calendario_con_account_e_filtro(tmp_path):
    from tests.test_applicazioni import _crea_operatore, _login
    from web.services.react_impostazioni_calendar import _engine, cronologia_sincronizzazioni_calendario

    app = create_app(_cfg_web(tmp_path))
    _crea_operatore(app)
    nome = "Calendario di collaudo"
    dettaglio_riservato = "Dettaglio interno del fornitore di collaudo"
    with app.app_context():
        engine = _engine()
        repo = engine.repository
        tenant = engine.tenant_id
        primo = repo.upsert_account({"tenant_id": tenant, "display_name": nome})
        secondo = repo.upsert_account({"tenant_id": tenant, "display_name": nome})
        repo.create_job(tenant_id=tenant, account_id=secondo["id"], action="sync", status="failed")
        for _ in range(10):
            repo.create_job(
                tenant_id=tenant, account_id=primo["id"], action="sync", status="failed", error=dettaglio_riservato,
            )
        completato = repo.create_job(tenant_id=tenant, account_id=primo["id"], action="sync", status="success")
        storico, _ = cronologia_sincronizzazioni_calendario()
        nativi = [job for job in storico if job["account_id"] == primo["id"] and job["status"] == "failed"]

    with app.test_client() as client:
        _login(client)

        def chat(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        assert "Più account" in chat(f'Mostra le sincronizzazioni del calendario "{nome}"')["answer"]
        comando = f"Mostra la cronologia delle sincronizzazioni del calendario ID {primo['id']} per stato non riuscite"
        prima = chat(comando)
        assert prima["query_type"] == "profili_calendario" and "Pagina 1 di 2" in prima["answer"]
        *pagina_uno, azioni = prima["lex_unified_chat"]["renderer_blocks"]
        avanti = azioni["items"][-1]
        assert avanti["prompt"] == comando + " pagina 2"
        seconda = chat(avanti["prompt"])
        *pagina_due, azioni = seconda["lex_unified_chat"]["renderer_blocks"]
        assert azioni["items"][-1]["prompt"] == comando + " pagina 1"
        schede = [*pagina_uno, *pagina_due]
        assert [next(campo["value"] for campo in scheda["fields"] if campo["label"] == "ID sincronizzazione")
                for scheda in schede] == [job["id"] for job in nativi]
        assert dettaglio_riservato not in repr(schede)
        assert {"label": "Errore", "value": "Errore registrato nelle impostazioni"} in schede[0]["fields"]
        assert "disponibile in 2 pagine" in chat(comando + " pagina 3")["answer"]
        assert "indica lo stato" in chat(comando.replace("non riuscite", "ignorati"))["answer"]
        successo = chat(f"Mostra le sincronizzazioni del calendario ID {completato['id']} stato completate")
        assert "Completato" in repr(successo) and completato["id"] in repr(successo)


def test_lex_guida_i_fornitori_e_collega_una_sola_volta_il_calendario_demo(tmp_path):
    from tests.test_applicazioni import _crea_operatore, _login

    app = create_app(_cfg_web(tmp_path))
    _crea_operatore(app)
    with app.test_client() as client:
        _login(client)

        def chat(testo):
            risposta = client.post("/api/assistente/context", json={"question": testo})
            assert risposta.status_code == 200
            return risposta.get_json()

        def scheda(testo):
            blocco, = chat(testo)["lex_unified_chat"]["renderer_blocks"]
            return blocco

        for nome, fornitore in (("Google Calendar", "google"), ("Microsoft 365", "microsoft")):
            azioni = scheda(f"Collega {nome}")["actions"]
            assert azioni[0]["href"] == f"/api/v1/ui/calendari/{fornitore}/avvia-collegamento"
            assert azioni[1]["href"] == f"/impostazioni/calendario#collega-calendario-{fornitore}"
        assert scheda("Collega Apple iCloud")["actions"][0]["href"].endswith("#collega-calendario-apple")
        riservati = scheda("Mostra i link calendario per Google Calendar")["actions"]
        assert {voce["href"].rsplit("-", 1)[-1] for voce in riservati} == {"agenda", "scadenze", "completo", "google"}

        comando = "Collega il calendario di prova"
        anteprima = scheda(comando)["actions"][0]
        assert anteprima["requires_confirmation"]
        indirizzo = "/api/v1/ui/calendari/accounts"
        assert not any(voce["provider"] == "demo" for voce in client.get(indirizzo).get_json()["accounts"])
        confermato = scheda(anteprima["prompt"])
        demo, = [voce for voce in client.get(indirizzo).get_json()["accounts"] if voce["provider"] == "demo"]
        assert {voce["label"]: voce["value"] for voce in confermato["fields"]}["ID account"] == demo["id"]
        assert "non è più valida" in chat(anteprima["prompt"])["answer"]
        ripetuto = scheda(comando)["actions"][0]["prompt"]
        assert "già collegato" in chat(ripetuto)["answer"]
        assert [voce["id"] for voce in client.get(indirizzo).get_json()["accounts"] if voce["provider"] == "demo"] == [demo["id"]]
