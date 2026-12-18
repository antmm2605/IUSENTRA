"""Contratto HTTP su SQL reale controllato; non accettazione dell'interfaccia."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from flask import Flask, g

from pct import agenda_sql_writer
from pct.agenda import Appuntamento
from pct.fascicoli import GestioneFascicoli
from pct.udienze.delivery import _AgendaSnapshot, _FascicoloSnapshot, _ScadenzeSnapshot, _rows
from tests.test_preparazioni_outcome_delivery import context as context
from tests.test_preparazioni_sql_repository import database as database
from web.bootstrap.preparazione_udienza_routes import register_preparazione_udienza_routes
from web.services.preparazione_udienza_sql_runtime import GestionePreparazioniSql


@pytest.fixture
def http(context, monkeypatch, tmp_path):
    from web import helpers
    db, repo, item = context
    db.conn.execute("UPDATE fascicoli SET documenti_json='[]'")
    db.conn.commit()
    manager = GestionePreparazioniSql(repo)
    def cases():
        return _FascicoloSnapshot(GestioneFascicoli._row_to_fascicolo(dict(db.conn.execute("SELECT * FROM fascicoli WHERE id='F1'").fetchone())))
    def agenda():
        return _AgendaSnapshot(_rows(db.conn, "appuntamenti", agenda_sql_writer, "1=1", (), Appuntamento)[2])
    monkeypatch.setattr(helpers, "get_wizard_pro", lambda: manager)
    monkeypatch.setattr(helpers, "get_fascicoli", cases)
    monkeypatch.setattr(helpers, "get_agenda", agenda)
    monkeypatch.setattr(helpers, "get_scadenziario", lambda: _ScadenzeSnapshot({}))
    app = Flask(__name__)
    app.config["REGISTRO_LETTURE_DB"] = str(tmp_path / "intelligence" / "registro_letture.db")
    permissions = {"agenda.leggi", "agenda.scrivi", "scadenziario.scrivi", "fascicoli.scrivi"}
    @app.before_request
    def user():
        g.utente_corrente = SimpleNamespace(id="avvocato", username="avvocato", nome_completo="Avvocato controllato",
                                           ha_permesso=lambda permission: permission in permissions)
    register_preparazione_udienza_routes(app, {"audit": lambda *args, **kwargs: pytest.fail("Audit esterno al comando SQL")})
    with app.test_client() as client:
        yield client, db, repo, item, permissions, manager


def test_http_preconditions_and_exact_replay(http):
    client, db, repo, item, _, manager = http
    url = f'/api/v1/ui/preparazione-udienza/{item["id"]}/passo'
    assert client.post(url, json={"passo": 1}).status_code == 428
    assert repo.get(item["id"])["revision"] == 0
    body = {"commandKey": str(uuid4()), "expectedRevision": 0, "passo": 1, "campi": {"step1_note": "Nota confermata"}}
    first = client.post(url, json=body)
    assert first.status_code == 200
    payload = first.get_json()
    assert payload["dati"]["campi"]["step1_note"] == "Nota confermata"
    assert payload["confirmedCommand"] == {"scope": manager.write_protocol["scope"], "sessionId": item["id"],
        "commandKey": body["commandKey"], "committedRevision": 1}
    assert client.post(url, json=body).get_json()["confirmedCommand"] == payload["confirmedCommand"]
    assert db.conn.execute("SELECT count(*) FROM preparazioni_commands").fetchone()[0] == 1


def test_historical_missing_reference_blocks_real_detail_and_writes(http):
    client, db, repo, item, _, _ = http
    reason = "Documento storico assente: fonte da recuperare."
    repo._audit(db.conn, "__adoption", "adozione", 0, {},
                {"unresolved_references": {item["id"]: reason}}, "2026-10-11T10:00:00+02:00",
                command_key=str(uuid4()))
    db.conn.commit()
    repo._reference_issues = None
    before = repo.get(item["id"])
    url = f'/api/v1/ui/preparazione-udienza/{item["id"]}'
    detail = client.get(url)
    assert detail.status_code == 409
    assert detail.get_json()["href"] == "/wizard-pro/"
    assert reason in detail.get_json()["message"] and "campi" not in detail.get_json()
    command = {"commandKey": str(uuid4()), "expectedRevision": 0, "passo": 1,
               "campi": {"step1_note": "Non deve essere scritto"}}
    refused = client.post(url + "/passo", json=command)
    assert refused.status_code == 400
    assert client.post(url + "/passo", json=command).get_json() == refused.get_json()
    assert repo.get(item["id"]) == before


def test_http_conflict_persistent_and_permission_no_write(http):
    client, _, repo, item, permissions, manager = http
    url = f'/api/v1/ui/preparazione-udienza/{item["id"]}/passo'
    body = {"commandKey": str(uuid4()), "expectedRevision": 0, "passo": 1, "campi": {"step1_note": "Prima"}}
    assert client.post(url, json=body).status_code == 200
    body = {**body, "commandKey": str(uuid4()), "campi": {"step1_note": "Bozza vecchia"}}
    rejected = client.post(url, json=body)
    assert rejected.status_code == 409
    assert rejected.get_json()["rejectedCommand"]["scope"] == manager.write_protocol["scope"]
    assert rejected.get_json()["rejectedCommand"]["commandKey"] == body["commandKey"]
    assert client.post(url, json=body).get_json() == rejected.get_json()
    assert repo.get(item["id"])["record"]["step1_note"] == "Prima"
    permissions.remove("agenda.scrivi")
    assert client.post(url, json={**body, "commandKey": str(uuid4())}).status_code == 403
    assert repo.get(item["id"])["revision"] == 1


def test_http_esito_missing_second_permission_no_side_effect(http):
    client, db, repo, item, permissions, _ = http
    permissions.remove("scadenziario.scrivi")
    from tests.test_preparazioni_outcome_delivery import intent
    result = client.post(f'/api/v1/ui/preparazione-udienza/{item["id"]}/esito', json={**intent(),
        "commandKey": str(uuid4()), "expectedRevision": 0})
    assert result.status_code == 403
    assert repo.get(item["id"])["revision"] == 0
    assert db.conn.execute("SELECT count(*) FROM scadenze").fetchone()[0] == 0

def test_esito_requires_fascicolo_write_permission(http):
    client, _, repo, item, permissions, _ = http
    permissions.remove("fascicoli.scrivi")
    response = client.post(f'/api/v1/ui/preparazione-udienza/{item["id"]}/esito', json={"commandKey": str(uuid4()), "expectedRevision": 0})
    assert response.status_code == 403 and repo.get(item["id"])["revision"] == 0


def test_lex_esito_confermato_consegna_agenda_scadenza_e_attivita(http, monkeypatch, tmp_path):
    from lex.http_esito_udienza import esito_udienza_http_payload
    from lex.http_passi_udienza import passi_udienza_http_payload
    from web import helpers
    from web.services import registro_letture_runtime

    client, db, repo, item, permissions, _ = http
    permissions.add("fascicoli.leggi")
    get_cases = helpers.get_fascicoli

    def cases():
        manager = get_cases()
        manager.tutti = lambda **kwargs: [manager.get("F1")]
        return manager

    monkeypatch.setattr(helpers, "get_fascicoli", cases)
    monkeypatch.setattr(registro_letture_runtime, "percorso_registro", lambda: tmp_path / "letture.json")

    def lex(domanda):
        with client.application.test_request_context():
            client.application.preprocess_request()
            return esito_udienza_http_payload(domanda) or passi_udienza_http_payload(domanda)

    richiesta = (f"Registra esito udienza ID {item['id']} del fascicolo ID F1; esito rinvio; "
                 "rinvio 2099-12-16 15:00; note Testo del verbale; termine «Note assegnate» al 2099-12-10 perentorio")
    for diversa, messaggio in (
        (richiesta.replace("ID F1", "ID inesistente"), "non è visibile"),
        (richiesta.replace("2099-12-16", "2000-12-16"), "data di rinvio deve essere futura"),
        (richiesta + "; rinvio il 17/12/2099", "una sola data di rinvio"),
        (richiesta.replace("esito rinvio", "esito riserva"), "richiede l’esito «rinvio»"),
        (richiesta.replace("esito rinvio", "esito sconosciuto"), "Indica un esito"),
        (richiesta + "; note altra nota", "separati da punto e virgola"),
        (richiesta + "; termine «Note assegnate» al 10/12/2099", "compare due volte"),
        (richiesta.replace("15:00", "30:00"), "Orario del rinvio non valido"),
    ):
        assert messaggio in lex(diversa)["answer"]
    assert db.conn.execute("SELECT count(*) FROM appuntamenti").fetchone()[0] == 1
    assert repo.get(item["id"])["revision"] == 0
    anteprima = lex(richiesta)
    conferma = anteprima["lex_unified_chat"]["renderer_blocks"][-1]["items"][-1]["prompt"]
    assert repo.get(item["id"])["revision"] == 0
    assert "Esito dell’udienza registrato" in str(lex(conferma))
    assert repo.get(item["id"])["revision"] == 1
    assert db.conn.execute("SELECT stato FROM appuntamenti WHERE id='A1'").fetchone()[0] == "COMPLETATO"
    assert db.conn.execute("SELECT count(*) FROM appuntamenti").fetchone()[0] == 2
    assert db.conn.execute("SELECT count(*) FROM scadenze WHERE id_fascicolo='F1'").fetchone()[0] == 1
    assert "Testo del verbale" in str(lex(f"Mostra esito udienza ID {item['id']}"))
    assert "conferma non è più valida" in str(lex(conferma))
    assert repo.get(item["id"])["revision"] == 1
    for comando, esito in (("Archivia", "archiviata"), ("Elimina", "eliminata")):
        proposta = lex(f"{comando} preparazione udienza ID {item['id']}")
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][-1]["prompt"]
        assert f"Preparazione dell’udienza {esito}" in str(lex(conferma))
    assert repo.get(item["id"]) is None
    assert db.conn.execute("SELECT count(*) FROM appuntamenti").fetchone()[0] == 2
    assert db.conn.execute("SELECT count(*) FROM scadenze WHERE id_fascicolo='F1'").fetchone()[0] == 1


def test_lex_passi_aggiornano_la_preparazione_nativa_con_revisioni(http, monkeypatch):
    from lex.http_passi_udienza import passi_udienza_http_payload
    from web import helpers

    client, _, repo, item, permissions, gestione = http
    permissions.add("fascicoli.leggi")
    get_cases = helpers.get_fascicoli

    def cases():
        manager = get_cases()
        manager.tutti = lambda **kwargs: [manager.get("F1")]
        return manager

    monkeypatch.setattr(helpers, "get_fascicoli", cases)

    def lex(domanda):
        with client.application.test_request_context():
            client.application.preprocess_request()
            return passi_udienza_http_payload(domanda)

    def proponi(comando):
        proposta = lex(f"Aggiorna preparazione udienza ID {item['id']}; {comando}")
        return proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][-1]["prompt"]

    dettaglio = f"Mostra preparazione udienza ID {item['id']}"
    assert "Passi della preparazione" in str(lex(dettaglio))
    assert "non è visibile" in str(lex(f"{dettaglio} del fascicolo ID F2"))
    nota = proponi("passo 1; nota quadro Nota di verifica")
    documento = proponi("aggiungi documento Ricevuta da controllare")
    assert repo.get(item["id"])["revision"] == 0
    assert "Preparazione dell’udienza aggiornata" in str(lex(nota))
    assert "Nota di verifica" in str(lex(dettaglio))
    assert "è cambiato" in str(lex(documento))

    documento = proponi("aggiungi documento Ricevuta da controllare")
    assert "Preparazione dell’udienza aggiornata" in str(lex(documento))
    elenco = gestione.carica(item["id"]).checklist_documenti
    indice = next(i for i, d in enumerate(elenco, 1) if d["label"] == "Ricevuta da controllare")
    assert "Preparazione dell’udienza aggiornata" in str(lex(proponi(f"documento {indice} pronto")))
    assert "Ricevuta da controllare · Pronto" in str(lex(dettaglio))
    assert "un solo documento" in str(lex(f"Aggiorna preparazione udienza ID {item['id']}; documento 999 pronto"))
    base = f"Aggiorna preparazione udienza ID {item['id']}; "
    for comando, messaggio in [
        ("passo 7", "passo da 1 a 4"),
        ("passo 1", "Indica un campo"),
        ("passo 1; tipo sconosciuto", "Tipo di udienza non riconosciuto"),
        ("passo 1; nota quadro Uno; nota quadro Due", "una sola volta"),
        ("verifica testimoni forse", "«sì» o «no»"),
        ("verifica testimoni sì; verifica originali sì", "una sola verifica"),
    ]:
        assert messaggio in lex(base + comando)["answer"]
    assert repo.get(item["id"])["revision"] == 3
    for comando in ("passo 1; tipo istruttoria", "verifica testimoni sì", "passo 4; firma pronta sì"):
        conferma = proponi(comando)
        assert "Preparazione dell’udienza aggiornata" in lex(conferma)["answer"]
        assert "non è più valida" in lex(conferma)["answer"]
    scheda = gestione.carica(item["id"])
    assert scheda.tipo_udienza == "istruttoria" and scheda.verifiche_tipo == {"testimoni": True}
    assert scheda.precheck_firma_ok is True

    permissions.remove("agenda.scrivi")
    assert "non consente" in str(lex(base + "passo 1; nota quadro Seconda"))
    assert repo.get(item["id"])["revision"] == 6


def test_lex_elenca_preparazioni_per_fascicolo_e_stato(http, monkeypatch):
    from lex.http_passi_udienza import elenco_preparazioni_udienza_http_payload
    from web import helpers

    client, _, _, item, permissions, _ = http
    permissions.add("fascicoli.leggi")
    get_cases = helpers.get_fascicoli

    def cases():
        manager = get_cases()
        manager.tutti = lambda **kwargs: [manager.get("F1")]
        return manager

    monkeypatch.setattr(helpers, "get_fascicoli", cases)

    def lex(domanda):
        with client.application.test_request_context():
            client.application.preprocess_request()
            return elenco_preparazioni_udienza_http_payload(domanda)

    assert lex("Apri l’agenda") is None
    elenco = lex("Elenca le preparazioni d’udienza del fascicolo ID F1")
    scheda, = elenco["lex_unified_chat"]["renderer_blocks"]
    assert item["id"] in scheda["url"]
    assert "1 preparazione visibile" in str(elenco)
    assert "una sola pagina" in str(lex("Elenca le preparazioni d’udienza pagina 2"))
    assert "Non risultano preparazioni" in str(lex("Elenca le preparazioni d’udienza archiviate"))
    assert "un solo fascicolo visibile" in str(lex("Elenca le preparazioni d’udienza del fascicolo ID F2"))
    permissions.remove("fascicoli.leggi")
    assert "non consente" in str(lex("Elenca le preparazioni d’udienza"))


def test_lex_avvia_la_preparazione_nativa_solo_per_l_udienza_confermata(http, monkeypatch):
    from lex.http_avvia_udienza import avvia_udienza_http_payload
    from pct.agenda import TipoAppuntamento
    from pct.agenda_sql_writer import COLUMNS, row_values
    from web import helpers

    client, db, repo, item, permissions, manager = http
    permissions.add("fascicoli.leggi")
    get_cases = helpers.get_fascicoli

    def cases():
        fascicoli = get_cases()
        fascicoli.tutti = lambda **kwargs: [fascicoli.get("F1")]
        return fascicoli

    monkeypatch.setattr(helpers, "get_fascicoli", cases)

    def lex(domanda):
        with client.application.test_request_context():
            client.application.preprocess_request()
            return avvia_udienza_http_payload(domanda)

    def aggiungi(evento_id, orario):
        evento = Appuntamento(id=evento_id, titolo="Seconda udienza controllata", tipo=TipoAppuntamento.UDIENZA,
                              id_fascicolo="F1", data_ora=orario, durata_minuti=60, luogo="Aula controllata")
        colonne = ",".join(COLUMNS)
        segnaposti = ",".join("?" for _ in COLUMNS)
        db.conn.execute(f"INSERT INTO appuntamenti ({colonne}) VALUES ({segnaposti})", row_values(evento))
        db.conn.commit()

    aggiungi("A2", "2026-10-10T09:00:00")
    aggiungi("A3", "2026-10-10T10:00:00")
    assert lex("Apri l’agenda") is None
    assert "data e un’ora valide" in lex("Prepara l’udienza del 2026-10-10 26:00 del fascicolo ID F1")["answer"]
    assert "Indica il fascicolo" in lex("Prepara l’udienza ID A2")["answer"]
    assert "un solo fascicolo visibile" in lex("Prepara l’udienza ID A2 del fascicolo ID F2")["answer"]
    assert "una sola udienza" in lex("Prepara l’udienza del 2026-10-10 del fascicolo ID F1")["answer"]
    comando = "Prepara l’udienza del 2026-10-10 09:00 del fascicolo ID F1"
    proposta = lex(comando)
    campi = proposta["lex_unified_chat"]["renderer_blocks"][0]["fields"]
    assert {"label": "ID appuntamento", "value": "A2"} in campi
    assert [preparazione.id for preparazione in manager.lista()] == [item["id"]]
    conferma = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
    permissions.remove("agenda.scrivi")
    assert "non consente" in lex(conferma)["answer"]
    assert [preparazione.id for preparazione in manager.lista()] == [item["id"]]
    permissions.add("agenda.scrivi")

    creata = lex(conferma)
    assert "Preparazione dell’udienza avviata" in creata["answer"]
    record, = [preparazione for preparazione in manager.lista() if preparazione.id != item["id"]]
    nativa = client.get(f"/api/v1/ui/preparazione-udienza/{record.id}")
    assert nativa.status_code == 200 and nativa.get_json()["ok"]
    assert repo.get(record.id)["record"]["id_appuntamento"] == "A2"
    assert repo.get(record.id)["record"]["id_fascicolo"] == "F1"
    assert "già disponibile" in lex(comando)["answer"]
    assert "non è più valida" in lex(conferma)["answer"]
    assert len(manager.lista()) == 2
