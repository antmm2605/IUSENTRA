from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from pct.clienti import TipoCliente
from pct.fascicoli import TipoFascicolo
from pct.timesheet import StatoTimesheet
from tests.test_applicazioni import _crea_operatore, _login
from tests.test_react_shell import _app
from web.helpers import get_clienti, get_fascicoli, get_timesheet


def _seed_cliente_fascicolo(app):
    with app.app_context():
        clienti = get_clienti()
        cliente = clienti.nuovo(TipoCliente.PERSONA_FISICA, nome="Laura", cognome="Bianchi")
        fascicolo = get_fascicoli().nuovo(
            "Recupero credito",
            TipoFascicolo.CIVILE,
            id_cliente=cliente.id,
            nome_cliente=cliente.nome_completo,
            tribunale="Tribunale di Milano",
        )
        return cliente, fascicolo


def test_timesheet_react_shell_api_e_post_operativi(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    cliente, fascicolo = _seed_cliente_fascicolo(app)
    with app.app_context():
        timesheet = get_timesheet()
        voce = timesheet.crea(
        descrizione="Studio documenti udienza",
        minuti=90,
        id_fascicolo=fascicolo.id,
        id_cliente=cliente.id,
        username="operatore",
        data_attivita=date.today().isoformat(),
        valore_unitario=120.0,
            fatturabile=True,
        )

    with app.test_client() as client:
        _login(client)
        response = client.get("/timesheet")
        classic = client.get("/timesheet?_legacy=1")
        api = client.get("/api/v1/ui/timesheet")
        create = client.post(
            "/timesheet/nuovo",
            data={
                "descrizione": "Telefonata cliente",
                "minuti": "25",
                "id_fascicolo": fascicolo.id,
                "id_cliente": cliente.id,
                "data_attivita": date.today().isoformat(),
                "valore_unitario": "80",
                "fatturabile": "1",
                "note": "Aggiornamento operativo",
                "contesto": "telefono",
            },
        )
        status = client.post(
            f"/timesheet/{voce.id}/stato",
            data={"stato": StatoTimesheet.VALIDATO.value, "revision": voce.revisione, "id_cliente": cliente.id, "id_fascicolo": fascicolo.id},
        )
        invoice = client.post(
            "/timesheet/genera-parcella",
            data={
                "entry_ids": [voce.id],
                "id_cliente": cliente.id,
                "id_fascicolo": fascicolo.id,
                "data_scadenza": (date.today() + timedelta(days=30)).isoformat(),
            },
        )

    assert response.status_code == 200
    assert '<html lang="it" class="react-shell-document">' in response.get_data(as_text=True)
    assert classic.status_code == 200
    assert 'id="root"' in classic.get_data(as_text=True)  # vista Jinja tolta: anche il vecchio parametro apre React
    assert api.status_code == 200
    payload = api.get_json()
    assert payload["contracts"]["mock_fallback"] is False
    assert payload["contracts"]["writes"] == "operational_routes"
    assert payload["contracts"]["route_owner"] == "react_shell"
    assert payload["summary"]["totalEntries"] >= 1
    assert any(item["id"] == voce.id for item in payload["entries"])
    assert create.status_code in {302, 303}
    assert status.status_code in {302, 303}
    assert invoice.status_code in {302, 303}


def test_proposte_sql_da_generazione_a_api_conferma_e_riapertura(tmp_path):
    from types import SimpleNamespace
    from pct.time_tracking_passivo import GestioneTrackingPassivo
    app = _app(tmp_path)
    _crea_operatore(app)
    cliente, fascicolo = _seed_cliente_fascicolo(app)
    with app.test_client() as client:
        _login(client)
        with client.session_transaction() as session:
            actor_id = session['user_id']
        with app.app_context():
            from web.helpers import get_utenti
            worker_id = next(user.id for user in get_utenti().tutti() if user.id != actor_id)
            manager = get_timesheet()
            tracking_path = Path(manager.db_path).parent / 'tracking_passivo.json'
            tracking = GestioneTrackingPassivo(str(tracking_path), studio_db=manager._studio_db)
            events = [SimpleNamespace(timestamp=f'2026-10-17T10:{minute}:00', azione='fascicoli.apri',
                risorsa_tipo='fascicolo', risorsa_id=fascicolo.id, id_utente=worker_id, username='operatore fonte', esito='OK')
                for minute in ('00', '10')]
            proposal = tracking.genera_da_eventi(events)[0]
            assert not tracking_path.exists()
        response = client.get('/api/v1/ui/timesheet')
        assert response.status_code == 200
        assert any(row['id'] == proposal['id'] for row in response.get_json()['trackingProposals'])
        first = client.post(f"/timesheet/proposte/{proposal['id']}/conferma", json={})
        repeated = client.post(f"/timesheet/proposte/{proposal['id']}/conferma", json={})
        assert first.status_code == repeated.status_code == 200
        entry_id = first.get_json()['proposta']['voce_timesheet_id']
        assert repeated.get_json()['proposta']['voce_timesheet_id'] == entry_id
        assert first.get_json()['proposta']['definito_da'] == actor_id
        after = client.get('/api/v1/ui/timesheet').get_json()
        assert not any(row['id'] == proposal['id'] for row in after['trackingProposals'])
    with app.app_context():
        saved = get_timesheet()
        entry = saved.get(entry_id)
        assert entry.id_cliente == cliente.id
        assert entry.id_fascicolo == fascicolo.id
        assert entry.id_utente == worker_id
        assert len([row for row in saved.tutte() if row.origine == 'tracking_passivo']) == 1
        assert not tracking_path.exists()


def test_lex_esamina_conferma_e_scarta_proposte_sql_dal_timesheet(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from urllib.parse import parse_qs, urlsplit

    from pct.time_tracking_passivo import GestioneTrackingPassivo

    app = _app(tmp_path)
    _crea_operatore(app)
    cliente, fascicolo = _seed_cliente_fascicolo(app)
    with app.test_client() as client:
        _login(client)
        with client.session_transaction() as session:
            actor_id = session["user_id"]
        with app.app_context():
            from web.helpers import get_utenti

            worker_id = next(user.id for user in get_utenti().tutti() if user.id != actor_id)
            manager = get_timesheet()
            tracking_path = Path(manager.db_path).parent / "tracking_passivo.json"
            tracking = GestioneTrackingPassivo(str(tracking_path), studio_db=manager._studio_db)
            eventi = [
                SimpleNamespace(
                    timestamp=f"2026-10-{giorno}T10:{minuto}:00", azione="fascicoli.apri",
                    risorsa_tipo="fascicolo", risorsa_id=fascicolo.id, id_utente=worker_id, username="operatore fonte", esito="OK",
                )
                for giorno in ("17", "18") for minuto in ("00", "10")
            ]
            una, due = tracking.genera_da_eventi(eventi)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        def blocchi(payload):
            return payload["lex_unified_chat"]["renderer_blocks"]

        def azione(domanda):
            return blocchi(lex(domanda))[-1]["items"][0]

        native = client.get("/api/v1/ui/timesheet").get_json()["trackingProposals"]
        assert {voce["id"] for voce in native} == {una["id"], due["id"]}
        elenco = f"Mostra le proposte del Timesheet del fascicolo id {fascicolo.id}"
        assert {riga["title"] for riga in blocchi(lex(elenco))[:-1]} == {riga["descrizione"] for riga in native}
        assert "disponibili in 1 pagine" in lex(elenco + " pagina 2")["answer"]
        assert "Nessuna" not in lex(elenco)["answer"]
        assert "un solo fascicolo visibile" in lex(elenco.replace(fascicolo.id, "inesistente"))["answer"]
        assert len({voce["descrizione"] for voce in native}) == 1
        assert "Più proposte corrispondono" in lex(f"Esamina la proposta Timesheet «{native[0]['descrizione']}»")["answer"]
        assert "Non risultano proposte visibili" in lex("Esamina la proposta Timesheet ID ignoto")["answer"]
        esamina = azione(f"Esamina la proposta Timesheet ID {una['id'].lower()}")
        assert parse_qs(urlsplit(esamina["href"]).query) == {"id_proposta": [una["id"]]}
        assert "minuti positivi" in lex(f"Conferma la proposta Timesheet ID {una['id']} con 0 minuti")["answer"]

        comando = f"Conferma la proposta Timesheet ID {una['id']} con 35 minuti descrizione “Esame degli allegati”"
        anteprima = lex(comando)
        righe = blocchi(anteprima)
        assert {"label": "Minuti confermati", "value": "35"} in righe[0]["fields"]
        assert {"label": "Descrizione confermata", "value": "Esame degli allegati"} in righe[0]["fields"]
        conferma = righe[-1]["items"][0]["prompt"]
        assert not client.get("/api/v1/ui/timesheet").get_json()["entries"]

        from pct.auth import Utente

        permesso = Utente.ha_permesso
        with monkeypatch.context() as profilo:
            profilo.setattr(Utente, "ha_permesso", lambda utente, scope: scope != "fatturazione.scrivi" and permesso(utente, scope))
            assert "non consente di definire" in lex(comando)["answer"]
            assert "non consente di definire" in lex(conferma)["answer"]
            assert not client.get("/api/v1/ui/timesheet").get_json()["entries"]
        esito = lex(conferma)
        assert "Voce timesheet registrata: 35 minuti" in esito["answer"]
        href = blocchi(esito)[0]["items"][0]["href"]
        entry_id = parse_qs(urlsplit(href).query)["id_voce"][0]
        assert "non è più valida" in lex(conferma)["answer"]

        scarto = azione(f"Scarta la proposta Timesheet ID {due['id']} motivo “Sessione già rendicontata”")
        assert scarto["requires_confirmation"]
        assert "Proposta scartata" in lex(scarto["prompt"])["answer"]
        assert "Non risultano proposte visibili" in lex(elenco)["answer"]
        assert not client.get("/api/v1/ui/timesheet").get_json()["trackingProposals"]

    with app.app_context():
        [entry] = get_timesheet().tutte()
        assert entry.id == entry_id
        assert entry.id_cliente == cliente.id and entry.id_fascicolo == fascicolo.id and entry.id_utente == worker_id
        assert entry.minuti == 35 and entry.descrizione == "Esame degli allegati"


def test_lex_genera_parcella_timesheet_solo_dopo_conferma_e_revisione(tmp_path):
    from web.helpers import get_fatturazione

    app = _app(tmp_path)
    _crea_operatore(app)
    cliente, fascicolo = _seed_cliente_fascicolo(app)
    with app.app_context():
        timesheet = get_timesheet()
        voci = [timesheet.crea(
            descrizione=descrizione, minuti=60, valore_unitario=100, data_attivita="2026-11-25",
            id_fascicolo=fascicolo.id, id_cliente=cliente.id, stato=StatoTimesheet.VALIDATO,
        ) for descrizione in ("Studio atti", "Riunione", "Attività esclusa")]

    with app.test_client() as client:
        _login(client)

        def chat(testo):
            risposta = client.post("/api/assistente/context", json={"question": testo})
            assert risposta.status_code == 200
            return risposta.get_json()

        ids = f"{voci[0].id},{voci[1].id}"
        comando = f"Genera una parcella dal timesheet delle voci ID {ids}; scadenza 12/01/2027"

        def proponi():
            proposta = chat(comando)
            scheda, azioni = proposta["lex_unified_chat"]["renderer_blocks"]
            campi = {riga["label"]: riga["value"] for riga in scheda["fields"]}
            assert campi["Voci validate fatturabili"] == "2"
            assert campi["Data di scadenza"] == "2027-01-12"
            anteprima = next(voce for voce in azioni["items"] if voce.get("requires_confirmation"))
            return anteprima["prompt"]

        cliente_base = f"Prepara la parcella dal timesheet del cliente «{cliente.nome_completo}»"
        fascicolo_base = f"Prepara la parcella dal timesheet del fascicolo ID {fascicolo.id}"
        for domanda in (cliente_base, fascicolo_base):
            proposta = chat(domanda + " dal 25/11/2026 al 25/11/2026")
            scheda, _ = proposta["lex_unified_chat"]["renderer_blocks"]
            assert {"label": "Voci validate fatturabili", "value": "3"} in scheda["fields"]
            assert "date valide" in chat(domanda + " dal 31/11/2026 al 01/12/2026")["answer"]
            assert "data iniziale" in chat(domanda + " dal 27/11/2026 al 26/11/2026")["answer"]
        assert "data di scadenza valida" in chat(fascicolo_base + "; scadenza 31/02/2027")["answer"]
        assert "un solo cliente visibile" in chat("Prepara la parcella dal timesheet del cliente Inesistente")["answer"]
        assert "un solo fascicolo visibile" in chat(fascicolo_base.replace(fascicolo.id, "inesistente"))["answer"]
        assert "una sola volta" in chat(comando.replace(voci[1].id, voci[0].id))["answer"]
        assert "non sono disponibili" in chat(comando.replace(voci[1].id, "inesistente"))["answer"]
        assert "da 2 a 100 ID" in chat(comando.replace("," + voci[1].id, ""))["answer"]
        assert "non è più valida" in chat("Conferma parcella timesheet " + "0" * 24)["answer"]

        superata = proponi()
        with app.app_context():
            assert get_fatturazione().tutte() == []
            get_timesheet().aggiorna(voci[1].id, note="Nuova annotazione")
        assert "Le voci selezionate sono cambiate" in chat(superata)["answer"]
        with app.app_context():
            assert get_fatturazione().tutte() == []
            assert get_timesheet().get(voci[0].id).stato is StatoTimesheet.VALIDATO

        corrente = proponi()
        esito = chat(corrente)
        assert "generata da 2 voci timesheet validate" in esito["answer"]
        scheda, = esito["lex_unified_chat"]["renderer_blocks"]
        assert client.get(scheda["items"][0]["href"], follow_redirects=True).status_code == 200
        assert "non è più valida" in chat(corrente)["answer"]

        assert "già fatturata" in chat(f"Riapri la voce del timesheet ID {voci[0].id}")["answer"]
        assert "un solo fascicolo visibile" in chat(
            f"Annulla la voce del timesheet ID {voci[2].id} del fascicolo ID inesistente",
        )["answer"]
        assert "Non ho trovato una voce" in chat("Annulla la voce del timesheet «Inesistente»")["answer"]

        def cambia_stato(azione):
            proposta = chat(f'{azione} la voce del timesheet «Attività esclusa» del fascicolo ID {fascicolo.id}')
            scheda, azioni = proposta["lex_unified_chat"]["renderer_blocks"]
            assert {"label": "Fascicolo", "value": fascicolo.titolo} in scheda["fields"]
            conferma = next(voce["prompt"] for voce in azioni["items"] if voce.get("requires_confirmation"))
            assert "Stato registrato" in chat(conferma)["answer"]

        cambia_stato("Annulla")
        assert "già nello stato" in chat(f"Annulla la voce del timesheet ID {voci[2].id}")["answer"]
        cambia_stato("Riapri")
        cambia_stato("Valida")

    with app.app_context():
        parcella, = get_fatturazione().tutte()
        assert parcella.id_cliente == cliente.id and parcella.id_fascicolo == fascicolo.id
        assert parcella.data_scadenza == "2027-01-12"
        assert set(parcella.dati_personalizzati["timesheet_entry_ids"]) == {voce.id for voce in voci[:2]}
        assert {voce.descrizione for voce in parcella.voci} == {"2026-11-25 - Studio atti", "2026-11-25 - Riunione"}
        assert [get_timesheet().get(voce.id).stato for voce in voci] == [
            StatoTimesheet.FATTURATO, StatoTimesheet.FATTURATO, StatoTimesheet.VALIDATO,
        ]
