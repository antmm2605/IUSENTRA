import importlib
import json
import os
from dataclasses import replace

import pytest

from pct.agenda import Appuntamento, TipoAppuntamento
from pct.calendar_sql_records import appointment_from_row, deadline_from_row
from pct.scadenziario import Scadenza
from pct.storage import StudioDB


@pytest.fixture
def calendar_database(tmp_path):
    factory = None
    if os.environ.get('OFFLINE_RECEIVE_TEST_POSTGRES') == '1':
        from psycopg2.extensions import make_dsn
        from pct.storage_postgres import PostgresStudioDB
        from tests.test_condivisioni_sql_repository import SQLFactory
        factory = SQLFactory('postgresql')
        db = PostgresStudioDB(make_dsn(**factory.pg_parameters,
            options=f'-c search_path={factory.schema}'))
    else:
        db = StudioDB(str(tmp_path / 'controlled-calendar.db'))
    try:
        yield db
    finally:
        db.chiudi()
        if factory is not None:
            factory.close()


def transaction(db):
    return getattr(db, 'raw_conn', None) or db.conn


@pytest.mark.parametrize('module,table,reader,model', [
    ('pct.agenda_sql_writer', 'appuntamenti', appointment_from_row,
     Appuntamento('controlled-calendar', 'Collaudo', TipoAppuntamento.ALTRO, '2026-12-01T10:00:00', 30, 'Studio')),
    ('pct.scadenziario_sql_writer', 'scadenze', deadline_from_row,
     Scadenza(id='controlled-deadline', titolo='Collaudo', data_scadenza='2026-12-01')),
])
def test_native_edit_preserves_historical_json_extensions_and_stale_snapshot_guard(calendar_database, module, table, reader, model):
    db = calendar_database
    writer = importlib.import_module(module)
    writer.save_changes(db, original_rows={}, original_models={}, current={model.id: model})
    original = json.loads(db.conn.execute(f'SELECT dati_json FROM {table} WHERE id=?', (model.id,)).fetchone()[0])
    extension = {'source': 'controlled-import', 'history': [{'id': 'source-one', 'revision': 7}], 'flags': {'retained': True}}
    original['controlled_legacy_extension'] = extension
    db.conn.execute(f'UPDATE {table} SET dati_json=? WHERE id=?', (json.dumps(original), model.id))
    transaction(db).commit()
    row = dict(db.conn.execute(f'SELECT * FROM {table} WHERE id=?', (model.id,)).fetchone())
    projected = reader(row)
    transaction(db).rollback()
    changed = replace(projected, note='Nota aggiornata dal motore nativo')
    writer.save_changes(db, original_rows={model.id: row},
        original_models={model.id: writer.encode_model(projected)}, current={model.id: changed})
    stored = json.loads(db.conn.execute(f'SELECT dati_json FROM {table} WHERE id=?', (model.id,)).fetchone()[0])
    assert stored['controlled_legacy_extension'] == extension
    assert stored['note'] == changed.note
    transaction(db).rollback()
    with pytest.raises(RuntimeError, match='altro processo'):
        writer.save_changes(db, original_rows={model.id: row},
            original_models={model.id: writer.encode_model(projected)},
            current={model.id: replace(projected, note='Bozza superata')})
    stored = json.loads(db.conn.execute(f'SELECT dati_json FROM {table} WHERE id=?', (model.id,)).fetchone()[0])
    assert stored['note'] == changed.note and stored['controlled_legacy_extension'] == extension


def test_lex_agenda_sposta_modifica_e_aggiorna_solo_l_appuntamento_confermato(calendar_database, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from flask import Flask, g, session

    from lex.http_sposta_appuntamento import gestisci_appuntamento_http_payload
    from pct.agenda import Agenda

    agenda = Agenda(str(tmp_path / "agenda.json"), studio_db=calendar_database)
    appuntamento = agenda.aggiungi("Colloquio controllato", TipoAppuntamento.ALTRO, "2027-01-18T10:00:00", 30, "Studio")
    secondo = agenda.aggiungi("Colloquio controllato", TipoAppuntamento.ALTRO, "2027-01-19T10:00:00", 30, "Studio")
    monkeypatch.setattr("web.helpers.get_agenda", lambda: agenda)
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: tmp_path / "letture.json")
    app = Flask(__name__)
    app.secret_key = "solo-collaudo-agenda"
    audit, sincronizzate, allineate = [], [], []
    app.extensions["core_runtime"] = {
        "audit": lambda *args: audit.append(args),
        "sync_pubblica": lambda *args: sincronizzate.append(args),
    }
    app.extensions["allinea_agenda_scadenze"] = {
        "spostamento": lambda *args: allineate.append(("spostamento", *args)),
        "eliminazione": lambda *args, **kwargs: allineate.append(("eliminazione", *args)),
    }

    def conferma(payload):
        return next(a["prompt"] for a in payload["lex_unified_chat"]["renderer_blocks"][-1]["items"]
                    if a.get("requires_confirmation"))

    with app.test_request_context():
        assert gestisci_appuntamento_http_payload("Mostra l’Agenda") is None
        session["tenant_slug"] = "studio"
        permessi = {"agenda.leggi"}
        g.utente_corrente = SimpleNamespace(id="op", ha_permesso=permessi.__contains__)
        id_voce = f"l’appuntamento ID {appuntamento.id}"
        sposta = f"Sposta {id_voce} al"
        assert "non consente di modificare" in gestisci_appuntamento_http_payload(sposta + " 20/01/2027")["answer"]
        permessi.add("agenda.scrivi")
        assert "Più appuntamenti corrispondono" in gestisci_appuntamento_http_payload(
            "Sposta l’appuntamento Colloquio controllato al 20/01/2027"
        )["answer"]
        assert "data e un orario validi" in gestisci_appuntamento_http_payload(sposta + " 31/02/2027")["answer"]
        conflitto = gestisci_appuntamento_http_payload(sposta + " 19/01/2027 alle 10:00")
        assert "si sovrappone" in conflitto["answer"]
        assert all(not a.get("requires_confirmation") for a in conflitto["lex_unified_chat"]["renderer_blocks"][-1]["items"])

        prima = agenda.get(appuntamento.id).data_ora
        token = conferma(gestisci_appuntamento_http_payload(sposta + " 20/01/2027 alle 11:00"))
        assert agenda.get(appuntamento.id).data_ora == prima and not sincronizzate
        assert "Appuntamento spostato" in gestisci_appuntamento_http_payload(token)["answer"]
        assert agenda.get(appuntamento.id).data_ora == "2027-01-20T11:00:00"
        assert agenda.get(secondo.id).data_ora == "2027-01-19T10:00:00"
        assert allineate == [("spostamento", appuntamento.id, prima, "2027-01-20T11:00:00")]
        assert "conferma non è più valida" in gestisci_appuntamento_http_payload(token)["answer"]

        modifica = f"Modifica {id_voce}; "
        assert "da 4 a 200" in gestisci_appuntamento_http_payload(modifica + "titolo no")["answer"]
        assert "una sola volta" in gestisci_appuntamento_http_payload(modifica + "luogo Studio; luogo Altro")["answer"]
        assert "come numero di minuti" in gestisci_appuntamento_http_payload(modifica + "durata molte")["answer"]
        modifica_valida = modifica + "titolo Revisione atti; durata 45; luogo svuota; note Verifica conclusa"
        token = conferma(gestisci_appuntamento_http_payload(modifica_valida))
        obsoleta = conferma(gestisci_appuntamento_http_payload(modifica + "titolo Titolo obsoleto"))
        assert "Dati dell’appuntamento aggiornati" in gestisci_appuntamento_http_payload(token)["answer"]
        letta = agenda.get(appuntamento.id)
        assert (letta.titolo, letta.durata_minuti, letta.luogo, letta.note) == ("Revisione atti", 45, "", "Verifica conclusa")
        assert "L’appuntamento è cambiato" in gestisci_appuntamento_http_payload(obsoleta)["answer"]
        assert agenda.get(appuntamento.id).titolo == "Revisione atti"

        token = conferma(gestisci_appuntamento_http_payload(f"Annulla {id_voce}"))
        assert "aggiornato a annullato" in gestisci_appuntamento_http_payload(token)["answer"]
        assert agenda.get(appuntamento.id).stato.value == "ANNULLATO"
        assert "già nello stato" in gestisci_appuntamento_http_payload(f"Annulla {id_voce}")["answer"]
        assert "non consente lo spostamento" in gestisci_appuntamento_http_payload(sposta + " 21/01/2027")["answer"]

        assert "non consente di modificare" in gestisci_appuntamento_http_payload(f"Elimina {id_voce}")["answer"]
        permessi.add("agenda.elimina")
        token = conferma(gestisci_appuntamento_http_payload(f"Elimina {id_voce}"))
        assert "Appuntamento eliminato" in gestisci_appuntamento_http_payload(token)["answer"]
        assert agenda.get(appuntamento.id) is None and agenda.get(secondo.id) is not None
        assert [evento[0] for evento in audit] == ["agenda.sposta", "agenda.modifica", "agenda.stato", "agenda.elimina"]
        assert [voce[0] for voce in sincronizzate] == ["modifica", "modifica", "modifica", "elimina"]


def test_lex_agenda_verifica_cliente_e_fascicolo_prima_di_riassegnare(calendar_database, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from flask import Flask, g, session

    from lex.http_crea_appuntamento import crea_appuntamento_http_payload as crea
    from lex.http_sposta_appuntamento import gestisci_appuntamento_http_payload
    from pct.agenda import Agenda
    from pct.clienti import GestioneClienti, TipoCliente
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo

    agenda = Agenda(str(tmp_path / "agenda.json"), studio_db=calendar_database)
    clienti = GestioneClienti(str(tmp_path / "clienti.json"), studio_db=calendar_database)
    fascicoli = GestioneFascicoli(str(tmp_path / "fascicoli.json"), str(tmp_path / "documenti"), studio_db=calendar_database)
    cliente = clienti.nuovo(TipoCliente.PERSONA_FISICA, nome="Alba", cognome="Collaudo")
    altro = clienti.nuovo(TipoCliente.PERSONA_FISICA, nome="Bruno", cognome="Collaudo")
    fascicolo = fascicoli.nuovo("Fascicolo agenda", TipoFascicolo.CIVILE, id_cliente=cliente.id, tribunale="Tribunale di Palmi",
                               numero_rg="95", anno_rg=2026)
    appuntamento = agenda.aggiungi("Colloquio da collegare", TipoAppuntamento.ALTRO, "2027-01-18T10:00:00")
    monkeypatch.setattr("web.helpers.get_agenda", lambda: agenda)
    monkeypatch.setattr("web.helpers.get_clienti", lambda: clienti)
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: fascicoli)
    monkeypatch.setattr("web.helpers.get_scadenziario", lambda: SimpleNamespace(tutte=lambda **_: []))
    monkeypatch.setattr("web.helpers.get_wizard_pro", lambda: SimpleNamespace(lista=lambda: []))
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: tmp_path / "letture.json")
    app = Flask(__name__)
    app.secret_key = "solo-collaudo-collegamenti"
    app.extensions["core_runtime"] = {"audit": lambda *args: None, "sync_pubblica": lambda *args: None}
    app.extensions["allinea_agenda_scadenze"] = {}

    with app.test_request_context():
        session["tenant_slug"] = "studio"
        permessi = {"agenda.leggi", "agenda.scrivi", "fascicoli.leggi", "clienti.leggi"}
        g.utente_corrente = SimpleNamespace(id="op", ha_permesso=permessi.__contains__)
        comando = f"Modifica l’appuntamento ID {appuntamento.id}; fascicolo ID {fascicolo.id}"
        assert "un solo fascicolo di destinazione" in gestisci_appuntamento_http_payload(
            comando.replace(fascicolo.id, "inesistente")
        )["answer"]
        assert "un solo cliente visibile" in gestisci_appuntamento_http_payload(comando + "; cliente ID inesistente")["answer"]
        assert "non coincide" in gestisci_appuntamento_http_payload(comando + f"; cliente ID {altro.id}")["answer"]
        proposta = gestisci_appuntamento_http_payload(comando)
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][-1]["prompt"]
        assert agenda.get(appuntamento.id).id_fascicolo == ""
        permessi.remove("fascicoli.leggi")
        assert "destinazione non è più visibile" in gestisci_appuntamento_http_payload(conferma)["answer"]
        assert agenda.get(appuntamento.id).id_fascicolo == ""
        permessi.add("fascicoli.leggi")

        proposta = gestisci_appuntamento_http_payload(comando)
        conferma = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][-1]["prompt"]
        assert "Dati dell’appuntamento aggiornati" in gestisci_appuntamento_http_payload(conferma)["answer"]
        collegato = agenda.get(appuntamento.id)
        assert collegato.id_fascicolo == fascicolo.id and collegato.id_cliente == cliente.id
        assert collegato.tribunale == "Tribunale di Palmi"
        invariata = gestisci_appuntamento_http_payload(comando, fascicolo.id)
        assert "già registrati" in invariata["answer"]

        stacca = f"Modifica l’appuntamento ID {appuntamento.id}; fascicolo nessuno"
        scadenza = SimpleNamespace(id_appuntamento=appuntamento.id)
        with monkeypatch.context() as dipendenza:
            dipendenza.setattr("web.helpers.get_scadenziario", lambda: SimpleNamespace(tutte=lambda **_: [scadenza]))
            assert "collegato a una scadenza" in gestisci_appuntamento_http_payload(stacca)["answer"]
        preparazione = SimpleNamespace(id_appuntamento="altro-evento", id_appuntamento_rinvio=appuntamento.id)
        with monkeypatch.context() as dipendenza:
            dipendenza.setattr("web.helpers.get_wizard_pro", lambda: SimpleNamespace(lista=lambda: [preparazione]))
            assert "collegato a una preparazione d’udienza" in gestisci_appuntamento_http_payload(stacca)["answer"]
        assert agenda.get(appuntamento.id).id_fascicolo == fascicolo.id

        nuovo = "Crea un appuntamento “Colloquio cliente” il 2027-01-19 alle 10:30 per 45 minuti"
        domanda = f"{nuovo}; fascicolo ID {fascicolo.id}; luogo Studio; promemoria 30; note Verificare allegati"

        def conferma_nuovo():
            scheda, azioni = crea(domanda)["lex_unified_chat"]["renderer_blocks"]
            assert {"label": "Cliente", "value": cliente.nome_completo} in scheda["fields"]
            assert {"label": "R.G.", "value": fascicolo.rg_completo} in scheda["fields"]
            return azioni["items"][0]["prompt"]

        assert crea("Apri l’agenda") is None
        for comando_errato, messaggio in (
            ("Crea un appuntamento", "titolo tra virgolette"),
            (nuovo.replace("Colloquio cliente", "X"), "titolo da 4"),
            (nuovo.replace("10:30", "26:30"), "data e un’ora valide"),
            (nuovo + "; luogo Uno; luogo Due", "una sola volta"),
            (nuovo + "; durata 30", "una sola durata"),
            (nuovo.replace("45 minuti", "0 minuti"), "durata in minuti"),
            (nuovo + "; promemoria ieri", "numero di minuti"),
            (nuovo + "; tipo ignoto", "tipo indicato"),
            (nuovo + "; cliente id ignoto", "un solo cliente visibile"),
            (nuovo + "; fascicolo id ignoto", "un solo fascicolo visibile"),
            (domanda + f"; cliente ID {altro.id}", "non coincide"),
        ):
            assert messaggio in crea(comando_errato)["answer"]

        prima = conferma_nuovo()
        assert len(agenda.tutti()) == 1
        session["tenant_slug"] = "altro-studio"
        assert "non è più valida" in crea(prima)["answer"]
        session["tenant_slug"] = "studio"
        permessi.remove("agenda.scrivi")
        assert "non consente di creare" in crea(prima)["answer"]
        permessi.add("agenda.scrivi")
        permessi.remove("fascicoli.leggi")
        assert "fascicolo non è più accessibile" in crea(prima)["answer"]
        permessi.add("fascicoli.leggi")

        seconda = conferma_nuovo()
        clienti.aggiorna(cliente.id, codice_fiscale="CLLLBA80A41H501Q")
        assert "anagrafica del cliente è cambiata" in crea(seconda)["answer"]
        terza = conferma_nuovo()
        ostacolo = agenda.aggiungi("Altro impegno", TipoAppuntamento.ALTRO, "2027-01-19T10:45:00")
        # L'impegno comparso dopo la proposta si nomina e la conferma non crea nulla.
        assert "ha già «Altro impegno» (dalle 10:45)" in crea(terza)["answer"]
        assert len(agenda.tutti()) == 2
        # Una nuova proposta sull'orario occupato dice con quale impegno e chiede se fissarlo comunque.
        assert "ha già «Altro impegno» (dalle 10:45). Vuole che lo fissi comunque" in crea(domanda)["answer"]
        agenda.elimina(ostacolo.id)
        quarta = conferma_nuovo()
        esito = crea(quarta)
        assert "aggiunto all’Agenda" in esito["answer"]
        href = esito["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
        salvato = Agenda(str(tmp_path / "agenda.json"), studio_db=calendar_database).get(href.rsplit("/", 1)[-1])
        assert (salvato.id_fascicolo, salvato.id_cliente, salvato.data_ora, salvato.durata_minuti) == (
            fascicolo.id, cliente.id, "2027-01-19T10:30:00", 45,
        )
        assert (salvato.tribunale, salvato.reminder_minuti, salvato.note) == ("Tribunale di Palmi", 30, "Verificare allegati")
        assert "non è più valida" in crea(quarta)["answer"]
