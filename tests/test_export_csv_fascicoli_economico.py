"""CSV economico dei fascicoli (/export/fascicoli.csv) dal riepilogo consolidato.

Riverifica visiva 03/11/2026: il preset «CSV economico» di /fascicoli/esporta non rispondeva entro
3 minuti perché rileggeva i documenti di ognuno dei 336 fascicoli. Il CSV usa ora lo stesso
riepilogo consolidato della vista «Economica» (presidio economico pianificato), senza riletture.
"""
from __future__ import annotations

from types import SimpleNamespace

from flask import Flask, g

import web.blueprints.export_csv as modulo


def _voce(etichetta: str) -> dict[str, str]:
    return {"statusLabel": etichetta, "importoLabel": "€ 49,00"}


def test_csv_economico_usa_il_riepilogo_consolidato(monkeypatch):
    fascicolo = SimpleNamespace(id="F1", id_cliente="", numero_rg="1/2026", titolo="Prova c. Ente", tipo=None, stato=None,
                                tribunale="Tribunale di Roma", data_apertura="2026-01-10", data_chiusura="",
                                avvocato_referente="", descrizione="")
    chiamate = []

    def veloce(f, **_):
        chiamate.append(f.id)
        voci = {k: _voce("Da registrare") for k in ("contributo_unificato", "fondo_spese", "liquidazione_giudice", "parcella")}
        return {"items": voci, "totaleRegistratoLabel": "€ 0,00", "updatedAtLabel": "", "updatedBy": ""}

    monkeypatch.setattr(modulo, "payment_summary_for_fascicolo_fast", veloce)
    monkeypatch.setattr(modulo, "get_fascicoli", lambda: SimpleNamespace(tutti=lambda archiviati=True: [fascicolo]))
    monkeypatch.setattr(modulo, "get_clienti", lambda: SimpleNamespace(get=lambda _id: None))
    assert not hasattr(modulo, "payment_summary_for_fascicolo")

    app = Flask(__name__)
    app.register_blueprint(modulo.export_csv)

    @app.before_request
    def _utente():
        g.utente_corrente = SimpleNamespace(username="avvocato")

    risposta = app.test_client().get("/export/fascicoli.csv")
    testo = risposta.get_data(as_text=True)
    assert risposta.status_code == 200
    assert chiamate == ["F1"]
    assert "Contributo unificato - stato" in testo.splitlines()[0]
    assert "Da registrare" in testo


def test_csv_clienti_usa_residenza_e_sede_legale(monkeypatch):
    from csv import DictReader
    from io import StringIO

    from pct.clienti import Cliente, Indirizzo, TipoCliente

    persone = [
        Cliente(id="C1", tipo=TipoCliente.PERSONA_FISICA, nome="Alba", cognome="Collaudo",
                indirizzo_residenza=Indirizzo(via="Via Residenza", civico="5", comune="Roma"),
                indirizzo_domicilio=Indirizzo(via="Via Domicilio", comune="Roma")),
        Cliente(id="C2", tipo=TipoCliente.PERSONA_GIURIDICA, ragione_sociale="Società Collaudo",
                indirizzo_sede_legale=Indirizzo(via="Via Sede", civico="18", comune="Milano")),
        Cliente(id="C3", tipo=TipoCliente.PERSONA_FISICA, nome="Senza", cognome="Indirizzo"),
    ]
    monkeypatch.setattr(modulo, "get_clienti", lambda: SimpleNamespace(tutti=lambda: persone))
    app = Flask(__name__)
    app.register_blueprint(modulo.export_csv)

    @app.before_request
    def _utente():
        g.utente_corrente = SimpleNamespace(username="avvocato")

    risposta = app.test_client().get("/export/clienti.csv")
    assert risposta.status_code == 200
    assert risposta.headers["Content-Disposition"].startswith("attachment;")
    righe = {riga["ID"]: riga for riga in DictReader(StringIO(risposta.data.decode("utf-8-sig")))}
    assert righe["C1"]["Indirizzo"] == "Via Residenza 5, Roma"
    assert righe["C2"]["Indirizzo"] == "Via Sede 18, Milano"
    assert righe["C3"]["Indirizzo"] == ""


def test_lex_esporta_con_le_rotte_native_e_i_permessi_del_profilo(tmp_path, monkeypatch):
    from datetime import date

    from lex.orchestrator_http import _harness_http_payload
    from pct.agenda import Appuntamento, TipoAppuntamento
    from pct.clienti import Cliente, TipoCliente
    from pct.fatturazione import GestioneFatturazione, VoceParcella
    from pct.scadenziario import Scadenza, TipoTermine
    from web.bootstrap.calendar_routes import register_calendar_routes

    app = Flask(__name__)
    clienti = [Cliente(id="visibile", tipo=TipoCliente.PERSONA_FISICA, nome="Alba", cognome="Collaudo"),
               Cliente(id="riservato", tipo=TipoCliente.PERSONA_FISICA, nome="Dati", cognome="Riservati")]
    agenda = [
        Appuntamento(id="a1", titolo="Appuntamento visibile", tipo=TipoAppuntamento.CONSULTAZIONE, durata_minuti=60, luogo="",
                     data_ora="2027-01-20T10:00:00", id_cliente="visibile"),
        Appuntamento(id="a2", titolo="Appuntamento riservato", tipo=TipoAppuntamento.CONSULTAZIONE, durata_minuti=60, luogo="",
                     data_ora="2027-01-21T10:00:00", id_cliente="riservato"),
    ]
    termine = Scadenza(titolo="Scadenza visibile", tipo=TipoTermine.ALTRO, data_scadenza="2027-01-20")
    fatture = GestioneFatturazione(str(tmp_path / "fatture.json"))
    for cliente in clienti:
        fatture.crea(id_cliente=cliente.id, voci=[VoceParcella(descrizione="Prova", prezzo_unitario=100)],
                     data_emissione=date(2027, 1, 20).isoformat())
    monkeypatch.setattr(modulo, "get_clienti", lambda: SimpleNamespace(tutti=lambda **_: clienti))
    monkeypatch.setattr(modulo, "_shared_get_fatturazione", lambda: fatture)
    monkeypatch.setattr("web.helpers.get_clienti", lambda: SimpleNamespace(tutti=lambda **_: clienti))
    monkeypatch.setattr("web.helpers.get_fatturazione", lambda: fatture)
    app.register_blueprint(modulo.export_csv)
    register_calendar_routes(
        app, cfg_data_path=lambda _: str(tmp_path / "agenda.json"),
        get_agenda=lambda: SimpleNamespace(tutti=lambda: agenda),
        get_scadenziario=lambda: SimpleNamespace(tutte=lambda: [termine]), get_calendar_sync=lambda: None,
    )
    app.extensions["core_runtime"] = {
        "get_condivisioni": lambda: SimpleNamespace(ids_clienti_accessibili=lambda _: {"visibile"}),
    }
    permessi = {"agenda.leggi", "scadenziario.leggi", "fatturazione.leggi"}

    @app.before_request
    def _utente():
        g.utente_corrente = SimpleNamespace(id="operatore", ha_permesso=permessi.__contains__)

    def azione(domanda):
        payload = _harness_http_payload(domanda, attachments=[], data={})
        assert payload["query_type"] in {"export_calendario", "elenco_fatture"}
        return payload

    client = app.test_client()
    for domanda, percorso, presente in (
        ("Scarica l’Agenda in iCal", "/agenda/export.ics", "Appuntamento visibile"),
        ("Esporta lo Scadenziario in iCal", "/scadenziario/export.ics", "Scadenza visibile"),
        ("Scarica il calendario completo in iCal", "/calendario/completo/export.ics", "Appuntamento visibile"),
        ("Esporta i documenti di fatturazione in CSV", "/export/fatturazione.csv", "Collaudo Alba"),
    ):
        with app.test_request_context():
            app.preprocess_request()
            [blocco] = azione(domanda)["lex_unified_chat"]["renderer_blocks"]
            [download] = blocco.get("items") or blocco["actions"]
            assert download["href"] == percorso
        risposta = client.get(percorso)
        assert risposta.status_code == 200
        assert risposta.headers["Content-Disposition"].startswith("attachment;")
        testo = risposta.get_data(as_text=True)
        assert presente in testo and "riservat" not in testo.casefold()
        if "completo" in percorso:
            assert "Scadenza visibile" in testo

    with app.test_request_context():
        app.preprocess_request()
        agenda_filtrata = azione("Esporta l’agenda in ICS dal 2027-01-21 al 2027-01-30")
        [blocco] = agenda_filtrata["lex_unified_chat"]["renderer_blocks"]
        [download] = blocco["actions"]
        assert download["href"] == "/agenda/export.ics?dal=2027-01-21&al=2027-01-30"
        assert "data finale" in azione("Esporta l’agenda in ICS dal 2027-01-30 al 2027-01-21")["answer"]
        assert "date valide" in azione("Esporta l’agenda in ICS dal 2027-02-31")["answer"]
        assert "un solo valore" in azione("Esporta l’agenda in ICS dal 2027-01-21 dal 2027-01-22")["answer"]

        csv = azione("Esporta i documenti di fatturazione del cliente id visibile dal 2027-01-20 al 2027-01-30 in CSV")
        indirizzo = csv["lex_unified_chat"]["renderer_blocks"][0]["items"][0]["href"]
        assert "id_cliente=visibile" in indirizzo and "data_da=2027-01-20" in indirizzo and "data_a=2027-01-30" in indirizzo
        assert "un solo cliente visibile" in azione("Esporta i documenti di fatturazione del cliente id riservato in CSV")["answer"]
        assert "data iniziale" in azione("Esporta i documenti di fatturazione dal 2027-01-30 al 2027-01-20 in CSV")["answer"]

    esclusi = client.get(download["href"]).get_data(as_text=True)
    assert "Appuntamento visibile" not in esclusi and "Appuntamento riservato" not in esclusi
    csv_filtrato = client.get(indirizzo).get_data(as_text=True)
    assert "Collaudo Alba" in csv_filtrato and "Dati" not in csv_filtrato

    permessi.remove("scadenziario.leggi")
    with app.test_request_context():
        app.preprocess_request()
        assert "non consente" in azione("Scarica il calendario completo in iCal")["answer"]
    assert client.get("/calendario/completo/export.ics").status_code == 403
