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
    clienti.append(Cliente(id="altro", tipo=TipoCliente.PERSONA_FISICA, nome="Piero", cognome="Esempio"))
    agenda = [
        Appuntamento(id="a3", titolo="Appuntamento altro cliente", tipo=TipoAppuntamento.CONSULTAZIONE, durata_minuti=60, luogo="",
                     data_ora="2027-01-20T11:00:00", id_cliente="altro"),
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
    monkeypatch.setattr(modulo, "get_agenda", lambda: SimpleNamespace(tutti=lambda: agenda))
    archivio_clienti = SimpleNamespace(tutti=lambda **_: clienti, get={voce.id: voce for voce in clienti}.get)
    monkeypatch.setattr(modulo, "get_clienti", lambda: archivio_clienti)
    monkeypatch.setattr(modulo, "_shared_get_fatturazione", lambda: fatture)
    monkeypatch.setattr("web.helpers.get_clienti", lambda: archivio_clienti)
    monkeypatch.setattr("web.helpers.get_fatturazione", lambda: fatture)
    pratiche = {}
    archivio_pratiche = SimpleNamespace(get=pratiche.get, tutti=lambda **_: list(pratiche.values()))
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: archivio_pratiche)
    monkeypatch.setattr(modulo, "get_fascicoli", lambda: archivio_pratiche)
    app.register_blueprint(modulo.export_csv)
    app.add_url_rule("/agenda", "agenda_view", lambda: "Agenda")
    register_calendar_routes(
        app, cfg_data_path=lambda _: str(tmp_path / "agenda.json"),
        get_agenda=lambda: SimpleNamespace(tutti=lambda: agenda),
        get_scadenziario=lambda: SimpleNamespace(tutte=lambda: [termine]), get_calendar_sync=lambda: None,
    )
    app.extensions["core_runtime"] = {
        "get_condivisioni": lambda: SimpleNamespace(ids_clienti_accessibili=lambda _: {"visibile", "altro"}),
    }
    permessi = {"agenda.leggi", "scadenziario.leggi", "fatturazione.leggi"}

    @app.before_request
    def _utente():
        g.utente_corrente = SimpleNamespace(id="operatore", ha_permesso=permessi.__contains__)

    def azione(domanda):
        payload = _harness_http_payload(domanda, attachments=[], data={})
        assert payload["query_type"] in {"export_calendario", "elenco_fatture", "stampa_agenda"}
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

    for formato, mime in (("ICS", "text/calendar"), ("CSV", "text/csv")):
        with app.test_request_context():
            app.preprocess_request()
            payload = azione(f'Esporta l’agenda in {formato} cliente "Collaudo Alba" dal 2027-01-20')
            [scheda] = payload["lex_unified_chat"]["renderer_blocks"]
            href = scheda["actions"][0]["href"]
            assert "id_cliente=visibile" in href and "dal=2027-01-20" in href
            assert "un solo cliente visibile" in azione(f"Esporta l’agenda in {formato} cliente riservato")["answer"]
        esportato = client.get(href)
        assert esportato.status_code == 200 and esportato.mimetype == mime
        dati = esportato.get_data(as_text=True)
        assert "Appuntamento visibile" in dati and "Appuntamento altro cliente" not in dati and "Appuntamento riservato" not in dati
    assert "Appuntamento riservato" not in client.get("/agenda/export.ics?id_cliente=riservato").get_data(as_text=True)

    from pct.agenda import StatoAppuntamento

    agenda[1].stato = StatoAppuntamento.ANNULLATO
    with app.test_request_context():
        app.preprocess_request()
        payload = azione('Esporta l’agenda in CSV stato annullato cliente "Collaudo Alba"')
        [scheda] = payload["lex_unified_chat"]["renderer_blocks"]
        href = scheda["actions"][0]["href"]
        assert "stato=ANNULLATO" in href and "id_cliente=visibile" in href
        assert "stato valido" in azione("Esporta l’agenda in CSV stato errato")["answer"]
    storico = client.get(href).get_data(as_text=True)
    assert "Appuntamento visibile" in storico and "ANNULLATO" in storico
    assert "Appuntamento altro cliente" not in storico and "Appuntamento riservato" not in storico
    with app.test_request_context():
        app.preprocess_request()
        payload = azione('Esporta l’agenda in ICS stato annullato cliente "Collaudo Alba"')
        [scheda] = payload["lex_unified_chat"]["renderer_blocks"]
        href = scheda["actions"][0]["href"]
        assert "stato=ANNULLATO" in href and "id_cliente=visibile" in href
    storico_ics = client.get(href).get_data(as_text=True)
    assert storico_ics.count("BEGIN:VEVENT") == 1
    assert "Appuntamento visibile" in storico_ics and "STATUS:CANCELLED" in storico_ics
    assert "BEGIN:VALARM" not in storico_ics
    assert "TRANSP:TRANSPARENT" in storico_ics
    completo_ics = client.get("/calendario/completo/export.ics").get_data(as_text=True)
    annullato = next(evento for evento in completo_ics.split("BEGIN:VEVENT") if "UID:a1@pct-agenda" in evento)
    operativo = next(evento for evento in completo_ics.split("BEGIN:VEVENT") if "UID:a3@pct-agenda" in evento)
    assert "STATUS:CANCELLED" in annullato and "BEGIN:VALARM" not in annullato
    assert "STATUS:CONFIRMED" in operativo and "BEGIN:VALARM" in operativo

    assert client.get("/agenda/export.ics?stato=errato").status_code == 400
    agenda[1].stato = StatoAppuntamento.COMPLETATO
    completato_ics = client.get("/agenda/export.ics?stato=COMPLETATO").get_data(as_text=True)
    assert "Stato: completato" in completato_ics and "BEGIN:VALARM" not in completato_ics
    agenda[1].stato = StatoAppuntamento.ANNULLATO
    assert client.get("/export/agenda.csv?stato=errato").status_code == 400
    assert "Appuntamento visibile" not in client.get("/export/agenda.csv?stato=COMPLETATO").get_data(as_text=True)

    esclusi = client.get(download["href"]).get_data(as_text=True)
    assert "Appuntamento visibile" not in esclusi and "Appuntamento riservato" not in esclusi
    csv_filtrato = client.get(indirizzo).get_data(as_text=True)
    assert "Collaudo Alba" in csv_filtrato and "Dati" not in csv_filtrato

    permessi.remove("scadenziario.leggi")
    with app.test_request_context():
        app.preprocess_request()
        assert "non consente" in azione("Scarica il calendario completo in iCal")["answer"]
    assert client.get("/calendario/completo/export.ics").status_code == 403

    pratica = SimpleNamespace(
        id="f1", numero="2027/001", titolo="Pratica fatturazione", rg_completo="",
        id_cliente="visibile",
    )
    pratiche[pratica.id] = pratica
    documenti = {
        fatture.crea(
            id_cliente="visibile", id_fascicolo=pratica.id, data_emissione="2027-01-21",
            voci=[VoceParcella(descrizione=f"Voce {numero}", prezzo_unitario=100)],
        ).id
        for numero in range(9)
    }
    fatture.crea(
        id_cliente="visibile", data_emissione="2027-01-21",
        voci=[VoceParcella(descrizione="Proforma", prezzo_unitario=100)],
        dati_personalizzati={"document": {"documento_operativo": "PROFORMA"}},
    )

    with app.test_request_context():
        app.preprocess_request()
        assert "non consente di consultare i fascicoli" in azione(
            "Elenca le fatture del fascicolo id f1"
        )["answer"]
        permessi.add("fascicoli.leggi")
        filtri = {"fascicolo_id": pratica.id}
        elenco = _harness_http_payload("Elenca le fatture in bozza del 2027", attachments=[], data=filtri)
        assert "visibili 9" in elenco["answer"]
        schede = elenco["lex_unified_chat"]["renderer_blocks"]
        assert len(schede[:-1]) == 8
        prossimo = next(voce["prompt"] for voce in schede[-1]["items"] if voce["label"] == "Pagina successiva")
        assert "del fascicolo ID f1" in prossimo
        seconda = azione(prossimo)["lex_unified_chat"]["renderer_blocks"]
        assert len(seconda[:-1]) == 1
        assert {voce["actions"][0]["prompt"].split()[-1] for voce in [*schede[:-1], seconda[0]]} == documenti
        assert "disponibili in 2 pagine" in azione(prossimo.replace("pagina 2", "pagina 3"))["answer"]
        assert "Non risultano documenti" in azione("Elenca le fatture emesse del fascicolo id f1")["answer"]
        assert "un solo fascicolo visibile" in azione("Elenca le fatture del fascicolo id ignoto")["answer"]
        assert "Scegli le bozze" in azione("Elenca le bozze di fatturazione emesse")["answer"]
        assert "date valide" in azione("Elenca le fatture dal 31/02/2027 al 2027-03-01")["answer"]
        assert "visibili 1" in azione("Elenca le proforma")["answer"]
        filtrato = azione("Esporta l’agenda in ICS fascicolo f1")
        download = filtrato["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["href"]
        assert download == "/agenda/export.ics?id_fascicolo=f1"
        assert "un solo fascicolo visibile" in azione("Esporta l’agenda in ICS fascicolo ignoto")["answer"]
        assert "Usa i filtri" in azione("Esporta l’agenda in ICS domani")["answer"]
        assert "Scegli ICS" in azione("Esporta il calendario completo in CSV")["answer"]
        stampa = azione("Stampa l’agenda mensile del 2027-01-21 con ricerca “Colloqui”")
        stampa_href = stampa["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["href"]
        assert stampa_href == "/agenda?vista=month&stampa=1&data=2027-01-21&q=Colloqui"
        assert "data valida" in azione("Stampa l’agenda mensile del 2027-02-31")["answer"]
        assert "testo da cercare" in azione("Stampa l’agenda con ricerca “ ”")["answer"]
        stampa = azione('Stampa l’agenda cliente "Collaudo Alba" fascicolo f1 stato annullato dal 2027-01-20 al 2027-01-30')
        href = stampa["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["href"]
        from urllib.parse import parse_qs, urlsplit

        assert parse_qs(urlsplit(href).query) == {
            "vista": ["timeline"], "stampa": ["1"], "data": ["2027-01-20"],
            "id_cliente": ["visibile"], "fascicolo": ["f1"], "stato": ["stato:ANNULLATO"],
            "dal": ["2027-01-20"], "al": ["2027-01-30"],
        }
        assert "un solo cliente visibile" in azione("Stampa l’agenda cliente riservato")["answer"]
        assert "data finale" in azione("Stampa l’agenda dal 2027-01-31 al 2027-01-20")["answer"]

        agenda.append(Appuntamento(
            id="collegato", titolo="Appuntamento del fascicolo", tipo=TipoAppuntamento.CONSULTAZIONE,
            durata_minuti=60, luogo="", data_ora="2027-01-21T10:00:00", id_fascicolo=pratica.id,
        ))
        esportazione = azione("Esporta l’agenda in ICS cliente visibile fascicolo f1 fino al 2027-01-21")
        href = esportazione["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["href"]
        assert href == "/agenda/export.ics?id_cliente=visibile&id_fascicolo=f1&al=2027-01-21"
        contenuto = client.get(href).get_data(as_text=True)
        assert "Appuntamento del fascicolo" in contenuto and "Appuntamento altro cliente" not in contenuto
        permessi.remove("agenda.leggi")
        assert "non consente di consultare" in azione("Stampa l’agenda")["answer"]

        permessi.remove("fatturazione.leggi")
        assert "non consente di consultare" in azione("Elenca le fatture")["answer"]
