from types import SimpleNamespace
from unittest.mock import Mock

from flask import Flask, g

from lex.http_completa_scadenza import completa_scadenza_http_payload
from web.bootstrap.scadenziario_routes import register_scadenziario_routes


def test_completamento_nativo_e_lex_rispettano_permessi_e_fascicolo(monkeypatch):
    from web import helpers

    scadenza = SimpleNamespace(id="sc-1", titolo="Titolo riservato", id_fascicolo="fascicolo-riservato")
    scadenziario = Mock()
    scadenziario.get.return_value = scadenza
    scadenziario.tutte.return_value = [scadenza]
    monkeypatch.setattr(helpers, "get_scadenziario", lambda: scadenziario)

    app = Flask(__name__)
    permessi = {"scadenziario.leggi"}

    @app.before_request
    def profilo():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso in permessi)

    register_scadenziario_routes(
        app, get_agenda=Mock(), get_scadenziario=lambda: scadenziario,
        get_fascicoli=Mock(), get_utenti=Mock(), get_config_studio=Mock(),
        _studio_patron_rule_from_config=Mock(), _resolve_judicial_office_by_code=Mock(),
        audit=Mock(), sync_pubblica=Mock(),
    )
    client = app.test_client()
    assert client.post("/scadenziario/sc-1/completa").status_code == 403
    permessi.add("scadenziario.scrivi")
    assert client.post("/scadenziario/sc-1/completa").status_code == 404
    scadenziario.completa.assert_not_called()
    with app.test_request_context():
        app.preprocess_request()
        risposta = completa_scadenza_http_payload("Completa la scadenza id sc-1")
    assert "Non ho trovato una scadenza visibile" in str(risposta)


def test_revisione_data_manuale_cambia_con_il_record_ed_esclude_il_calcolo():
    from pct.scadenziario import Scadenza, StatoTermine, TipoTermine
    from web.services.scadenza_data_manuale import revisione_data_manuale

    scadenza = Scadenza(titolo="Scadenza manuale", tipo=TipoTermine.ALTRO, data_scadenza="2027-01-21")
    revisione = revisione_data_manuale(scadenza)
    assert revisione
    scadenza.note = "Nota più recente"
    assert revisione_data_manuale(scadenza) != revisione
    scadenza.legal_due_at = "2027-01-21T23:59:59+01:00"
    assert not revisione_data_manuale(scadenza)
    scadenza.legal_due_at = ""
    scadenza.stato = StatoTermine.COMPLETATO
    assert not revisione_data_manuale(scadenza)


def test_lex_scadenziario_sql_conferme_tenant_revisione_e_operazioni(tmp_path, monkeypatch):
    from flask import session

    from pct.scadenziario import GestioneScadenziario, StatoTermine, TipoTermine
    from pct.storage import StudioDB

    db = StudioDB(str(tmp_path / "studio.db"))
    app = Flask(__name__)
    app.secret_key = "solo-collaudo"
    audit, sync = Mock(), Mock()
    app.extensions["core_runtime"] = {"audit": audit, "sync_pubblica": sync}
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: tmp_path / "registro.json")

    def gestore():
        return GestioneScadenziario(str(tmp_path / "scadenze.json"), studio_db=db)

    monkeypatch.setattr("web.helpers.get_scadenziario", gestore)

    def risposta(domanda):
        return completa_scadenza_http_payload(domanda)["answer"]

    def proposta(domanda):
        esito = completa_scadenza_http_payload(domanda)
        scheda, azioni = esito["lex_unified_chat"]["renderer_blocks"]
        native, conferma = azioni["items"]
        assert conferma["requires_confirmation"] is True
        return scheda["fields"], native["href"], conferma["prompt"]

    try:
        archivio = gestore()
        scadenza = archivio.nuova("Deposito documenti", TipoTermine.ALTRO, "2027-01-21", note="Nota precedente")
        omonima = archivio.nuova("Deposito documenti", TipoTermine.ALTRO, "2027-02-21")
        riferimento = f"scadenza id {scadenza.id}"

        with app.test_request_context():
            permessi = {"scadenziario.leggi", "scadenziario.scrivi"}
            g.utente_corrente = SimpleNamespace(id="operatore", ha_permesso=permessi.__contains__)
            session["tenant_slug"] = "studio-prova"
            assert completa_scadenza_http_payload("Apri lo scadenziario") is None
            assert "Più scadenze" in risposta("Completa la scadenza Deposito documenti")
            assert "data valida" in risposta(f"Sposta la {riferimento} al 31/02/2027")
            assert "già registrata" in risposta(f"Sposta la {riferimento} al 2027-01-21")

            campi, apertura, sposta = proposta(f"Sposta la {riferimento} al 25/01/2027")
            assert {"label": "Data proposta", "value": "25/01/2027"} in campi
            assert apertura.startswith(f"/scadenziario/{scadenza.id}/modifica?lex_nuova_data=2027-01-25")
            assert gestore().get(scadenza.id).data_scadenza == "2027-01-21"

            session["tenant_slug"] = "altro-studio"
            assert "non è più valida" in risposta(sposta)
            session["tenant_slug"] = "studio-prova"
            g.utente_corrente.id = "altro-operatore"
            assert "non è più valida" in risposta(sposta)
            g.utente_corrente.id = "operatore"
            permessi.remove("scadenziario.scrivi")
            assert "non consente" in risposta(sposta)
            permessi.add("scadenziario.scrivi")
            assert "Data della scadenza aggiornata" in risposta(sposta)
            assert "non è più valida" in risposta(sposta)

            assert "una sola volta" in risposta(f"Modifica la {riferimento}; titolo Nuovo titolo; titolo Altro titolo")
            assert "da 4 a 200" in risposta(f"Modifica la {riferimento}; titolo Tre")
            assert "tipo indicato non è disponibile" in risposta(f"Modifica la {riferimento}; tipo inesistente")
            assert "indica «sì» o «no»" in risposta(f"Modifica la {riferimento}; perentoria forse")
            assert "già registrati" in risposta(f"Modifica la {riferimento}; titolo Deposito documenti")

            campi, _, modifica = proposta(f"Modifica la {riferimento}; titolo Termine documentale; perentoria sì")
            assert {"label": "Titolo dopo", "value": "Termine documentale"} in campi
            assert {"label": "Perentoria dopo", "value": "Sì"} in campi
            assert "Dati della scadenza aggiornati" in risposta(modifica)
            aggiornata = gestore().get(scadenza.id)
            assert (aggiornata.titolo, aggiornata.perentorio, aggiornata.data_scadenza) == (
                "Termine documentale", True, "2027-01-25",
            )

            campi, _, completa = proposta(f"Completa la {riferimento}; nota “Depositata copia”")
            assert {"label": "Nota di completamento", "value": "Depositata copia"} in campi
            assert aggiornata.stato is StatoTermine.APERTO
            gestore().aggiorna(scadenza.id, note="Nuova nota registrata")
            assert "La scadenza è cambiata" in risposta(completa)
            assert gestore().get(scadenza.id).stato is StatoTermine.APERTO
            _, _, completa = proposta(f"Completa la {riferimento}; nota “Depositata copia”")
            assert "segnata come completata" in risposta(completa)
            aggiornata = gestore().get(scadenza.id)
            assert aggiornata.stato is StatoTermine.COMPLETATO
            assert aggiornata.note == "Nuova nota registrata\nDepositata copia"
            assert "già completata" in risposta(f"Completa la {riferimento}")

            _, _, elimina = proposta(f"Elimina la {riferimento}")
            assert gestore().get(scadenza.id) is not None
            assert "Scadenza eliminata" in risposta(elimina)
            assert gestore().get(scadenza.id) is None
            assert gestore().get(omonima.id).titolo == "Deposito documenti"

        assert [evento.args[0] for evento in audit.call_args_list] == [
            "scadenziario.modifica", "scadenziario.modifica", "scadenziario.completa", "scadenziario.elimina",
        ]
        assert [evento.args for evento in sync.call_args_list] == [
            ("modifica", "scadenze", scadenza.id),
            ("modifica", "scadenze", scadenza.id),
            ("modifica", "scadenze", scadenza.id),
            ("elimina", "scadenze", scadenza.id),
        ]
        origine = SimpleNamespace(
            id="origine", titolo="Origine", id_cliente="cliente1", rg_completo="11/2026",
            tribunale="Tribunale di prova", codice_ufficio_portale="0001",
        )
        destinazione = SimpleNamespace(
            id="destinazione", titolo="Destinazione", id_cliente="cliente2", rg_completo="22/2026",
            tribunale="Altro tribunale di prova", codice_ufficio_portale="0002",
        )
        fascicoli = {voce.id: voce for voce in (origine, destinazione)}
        responsabile = SimpleNamespace(id="ada", nome_completo="Ada Rossi", username="ada", attivo=True)
        condivisi = {"cliente1", "cliente2"}
        app.extensions["core_runtime"]["get_condivisioni"] = lambda: SimpleNamespace(
            ids_clienti_accessibili=lambda _: condivisi,
        )
        monkeypatch.setattr("web.helpers.get_fascicoli", lambda: SimpleNamespace(
            get=fascicoli.get, tutti=lambda **_: list(fascicoli.values()),
        ))
        monkeypatch.setattr("web.helpers.get_utenti", lambda: {responsabile.id: responsabile})
        collegata = gestore().nuova("Termine collegato", TipoTermine.ALTRO, "2027-03-01", id_fascicolo=origine.id)
        riferimento = f"scadenza id {collegata.id}"
        comando = f"Modifica la {riferimento}; fascicolo id destinazione; responsabile id ada"

        with app.test_request_context():
            permessi.add("fascicoli.leggi")
            g.utente_corrente = SimpleNamespace(id="operatore", ha_permesso=permessi.__contains__)
            session["tenant_slug"] = "studio-prova"
            permessi.remove("fascicoli.leggi")
            assert "non consente di consultare il fascicolo" in risposta(
                f"Completa la {riferimento} del fascicolo id origine"
            )
            permessi.add("fascicoli.leggi")
            assert "un solo fascicolo visibile" in risposta(f"Completa la {riferimento} del fascicolo id inesistente")
            assert "fascicolo di destinazione visibile" in risposta(f"Modifica la {riferimento}; fascicolo id inesistente")
            assert "Per ricalcolare indica" in risposta(f"Modifica la {riferimento}; ricalcola no")

            assert "un solo responsabile attivo" in risposta(f"Modifica la {riferimento}; responsabile id ignoto")
            campi, _, modifica = proposta(comando)
            assert {"label": "R.G.", "value": "11/2026"} in campi
            assert {"label": "Responsabile dopo", "value": "Ada Rossi"} in campi

            origine.tribunale = "Ufficio aggiornato"
            assert "dati del fascicolo sono cambiati" in risposta(modifica)
            _, _, modifica = proposta(comando)
            responsabile.attivo = False
            assert "responsabile è cambiato" in risposta(modifica)
            responsabile.attivo = True

            _, _, modifica = proposta(comando)
            condivisi.remove("cliente2")
            assert "destinazione non è più accessibile" in risposta(modifica)
            condivisi.add("cliente2")

            _, _, modifica = proposta(comando)
            destinazione.tribunale = "Destinazione aggiornata"
            assert "fascicolo di destinazione è cambiato" in risposta(modifica)
            assert gestore().get(collegata.id).id_fascicolo == origine.id

            _, _, modifica = proposta(comando)
            assert "Dati della scadenza aggiornati" in risposta(modifica)
            aggiornata = gestore().get(collegata.id)
            assert (aggiornata.id_fascicolo, aggiornata.id_utente_responsabile) == (destinazione.id, responsabile.id)

            gestore().aggiorna(collegata.id, legal_due_at="2027-03-01T23:59:59+01:00")
            assert "ha un calcolo associato" in risposta(f"Sposta la {riferimento} al 2027-03-02")
            assert "ricalcola sì" in risposta(f"Modifica la {riferimento}; fascicolo id origine")
            _, _, elimina = proposta(f"Elimina la {riferimento}")
            condivisi.remove("cliente2")
            assert "non è più accessibile" in risposta(elimina)
            assert gestore().get(collegata.id) is not None
    finally:
        db.chiudi()


def test_lex_crea_e_calcola_scadenze_con_motore_nativo(tmp_path, monkeypatch):
    from flask import session

    from lex.http_crea_scadenza import calcola_scadenza_http_payload, crea_scadenza_http_payload
    from pct.scadenziario import GestioneScadenziario
    from pct.storage import StudioDB

    app = Flask(__name__)
    app.secret_key = "solo-collaudo"
    audit, sync = Mock(), Mock()
    fascicolo = SimpleNamespace(
        id="origine", titolo="Origine", id_cliente="", rg_completo="11/2026",
        tribunale="Tribunale di prova", codice_ufficio_portale="", materia="Civile",
    )
    responsabile = SimpleNamespace(id="ada", nome_completo="Ada Rossi", username="ada", attivo=True)
    fascicoli = SimpleNamespace(get={fascicolo.id: fascicolo}.get, tutti=lambda **_: [fascicolo])
    db = StudioDB(str(tmp_path / "studio.db"))

    def gestore():
        return GestioneScadenziario(str(tmp_path / "scadenze.json"), studio_db=db)

    app.extensions["core_runtime"] = {"audit": audit, "sync_pubblica": sync, "judicial_offices": lambda: []}
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: tmp_path / "registro.json")
    monkeypatch.setattr("web.helpers.get_scadenziario", gestore)
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: fascicoli)
    monkeypatch.setattr("web.helpers.get_utenti", lambda: {responsabile.id: responsabile})
    register_scadenziario_routes(
        app, get_agenda=Mock(), get_scadenziario=gestore,
        get_fascicoli=lambda: fascicoli, get_utenti=Mock(), get_config_studio=Mock(),
        _studio_patron_rule_from_config=lambda: None, _resolve_judicial_office_by_code=lambda _: {},
        audit=audit, sync_pubblica=sync,
    )

    def crea(domanda):
        return crea_scadenza_http_payload(domanda)

    def campi(payload):
        return {riga["label"]: riga["value"] for riga in payload["lex_unified_chat"]["renderer_blocks"][0]["fields"]}

    def conferma(payload):
        azione = payload["lex_unified_chat"]["renderer_blocks"][1]["items"][0]
        assert azione["requires_confirmation"]
        return azione["prompt"]

    try:
        with app.test_request_context():
            permessi = {"scadenziario.leggi", "scadenziario.scrivi", "fascicoli.leggi"}
            g.utente_corrente = SimpleNamespace(id="operatore", ha_permesso=permessi.__contains__)
            session["tenant_slug"] = "studio-prova"
            comando = (
                "Crea una scadenza “Verifica documenti” per il 20/01/2027; fascicolo id origine; "
                "responsabile id ada; descrizione Controllare allegati; nota Test"
            )
            bozza = crea(comando)
            assert campi(bozza)["R.G."] == "11/2026"
            assert campi(bozza)["Responsabile"] == "Ada Rossi"
            assert gestore().tutte() == []
            primo = conferma(bozza)
            responsabile.attivo = False
            assert "responsabile è cambiato" in crea(primo)["answer"]
            responsabile.attivo = True

            secondo = conferma(crea(comando))
            fascicolo.rg_completo = "12/2026"
            assert "fascicolo è cambiato" in crea(secondo)["answer"]
            terzo = conferma(crea(comando))
            session["tenant_slug"] = "studio-diverso"
            assert "non è più valida" in crea(terzo)["answer"]
            session["tenant_slug"] = "studio-prova"
            assert "Scadenza creata" in crea(terzo)["answer"]
            assert "non è più valida" in crea(terzo)["answer"]
            [record] = gestore().tutte()
            assert (record.data_scadenza, record.id_fascicolo, record.id_utente_responsabile, record.note) == (
                "2027-01-20", fascicolo.id, responsabile.id, "Test",
            )

            for richiesta, messaggio in [
                ("Crea una scadenza incompleta", "titolo tra virgolette"),
                ("Crea una scadenza “X” il 2027-01-01", "titolo da 4"),
                ("Crea una scadenza “Test data” il 31/02/2027", "data valida"),
                ("Crea una scadenza “Test data” il 2027-02-01 10:30", "evento origine"),
                ("Crea una scadenza “Test tipo” il 2027-02-01; tipo inesistente", "tipo indicato"),
                ("Crea una scadenza “Test note” il 2027-02-01; nota Uno; nota Due", "una sola volta"),
                ("Crea una scadenza “Test calcolo” dal 2027-02-01", "un solo preset o profilo"),
                ("Crea una scadenza “Test calcolo” dal 2027-02-01; profilo ignoto", "codice esatto"),
                ("Crea una scadenza “Test calcolo” dal 2027-02-01; profilo TERM_30_DAYS; anticipo operativo -1", "numero intero"),
            ]:
                assert messaggio in crea(richiesta)["answer"]

            calcolo = "Calcola il termine dal 2027-01-20T10:00; profilo TERM_30_DAYS; anticipo operativo 2"
            anteprima = campi(calcola_scadenza_http_payload(calcolo))
            assert anteprima["Termine calcolato"].startswith("2027-02-19")
            assert anteprima["Termine operativo"].startswith("2027-02-17")
            assert "TERM_30_DAYS" in campi(calcola_scadenza_http_payload("Mostra i profili dei termini"))
            semplice = calcola_scadenza_http_payload(
                "Calcola il termine dal 2027-01-20; giorni 5; computo lavorativi; sospensione feriale no"
            )
            assert campi(semplice)["Termine calcolato"] == "2027-01-27"
            assert crea("Apri l’agenda") is None
            assert calcola_scadenza_http_payload("Apri l’agenda") is None
            for richiesta, messaggio in [
                ("Calcola il termine dal 2027-13-20", "data valida"),
                ("Calcola il termine dal 2027-01-20; giorni 5; giorni 6", "una sola volta"),
                ("Calcola il termine dal 2027-01-20; giorni 0", "durata positiva"),
                ("Calcola il termine dal 2027-01-20; giorni 5; computo ignoto", "continui, lavorativi e liberi"),
                ("Calcola il termine dal 2027-01-20; giorni 5; fascicolo id origine", "Per il calcolo semplice"),
                ("Calcola il termine dal 2027-01-20; profilo TERM_30_DAYS; fascicolo id ignoto", "un solo fascicolo"),
            ]:
                assert messaggio in calcola_scadenza_http_payload(richiesta)["answer"]
            assert campi(calcola_scadenza_http_payload(calcolo + "; fascicolo id origine"))["R.G."] == "12/2026"


            bozza = crea(
                "Crea una scadenza “Termine di prova” dal 2027-01-20T10:00; profilo TERM_30_DAYS; anticipo operativo 2"
            )
            assert campi(bozza)["Termine calcolato"] == anteprima["Termine calcolato"]
            assert len(gestore().tutte()) == 1
            assert "Scadenza creata" in crea(conferma(bozza))["answer"]
            calcolata = next(voce for voce in gestore().tutte() if voce.titolo == "Termine di prova")
            assert calcolata.legal_due_at == anteprima["Termine calcolato"]
            assert calcolata.operational_due_at == anteprima["Termine operativo"]

            repertorio = [{"codice": "0001", "nome": "Tribunale di prova"}]
            app.extensions["core_runtime"]["judicial_offices"] = lambda: repertorio
            riferimento = f"Modifica la scadenza id {calcolata.id}"
            ricalcolo = riferimento + "; ricalcola sì; ufficio codice 0001; osservanza ottobre sì"
            assert "univoco" in completa_scadenza_http_payload(
                ricalcolo.replace("0001", "0002"),
            )["answer"]
            esito = completa_scadenza_http_payload(ricalcolo)
            assert campi(esito)["Termine legale dopo"] == calcolata.legal_due_at
            azione = next(
                voce for voce in esito["lex_unified_chat"]["renderer_blocks"][-1]["items"]
                if voce.get("requires_confirmation")
            )
            assert gestore().get(calcolata.id).judicial_office_id == ""
            assert "Dati della scadenza aggiornati" in completa_scadenza_http_payload(azione["prompt"])["answer"]
            aggiornata = gestore().get(calcolata.id)
            assert aggiornata.judicial_office_id == "0001" and aggiornata.october_observance_blocks
            assert aggiornata.source_event_at == calcolata.source_event_at
            assert aggiornata.legal_due_at == anteprima["Termine calcolato"]
            assert aggiornata.operational_due_at == anteprima["Termine operativo"]

            permessi.remove("scadenziario.scrivi")
            assert "non consente di creare" in crea(comando)["answer"]
            permessi.remove("scadenziario.leggi")
            assert "non consente di consultare" in calcola_scadenza_http_payload(calcolo)["answer"]
        assert audit.call_count == sync.call_count == 3
    finally:
        db.chiudi()


def test_responsabile_scadenza_distinguere_omonimi_e_profili_inattivi():
    from lex.scadenza_responsabile import nome_responsabile, riferimento_responsabile

    omonimi = [
        SimpleNamespace(id="u1", username="ada.1", nome_completo="Ada Rossi", attivo=True),
        SimpleNamespace(id="u2", username="ada.2", nome_completo="Ada Rossi", attivo=True),
    ]
    inattivo = SimpleNamespace(id="u3", username="ada.3", nome_completo="", attivo=False)
    persone = {voce.id: voce for voce in (*omonimi, inattivo)}
    gestore = SimpleNamespace(get=persone.get, tutti=lambda *, solo_attivi: omonimi if solo_attivi else persone.values())
    assert riferimento_responsabile(gestore, "Ada Rossi") is None
    assert riferimento_responsabile(gestore, "«ada.2»") is omonimi[1]
    assert riferimento_responsabile(gestore, "ID u1") is omonimi[0]
    assert riferimento_responsabile(gestore, "ID u3") is None
    assert riferimento_responsabile(gestore, '“”') is None
    assert nome_responsabile(inattivo) == "ada.3"


def test_regole_ufficio_richiedono_un_repertorio_coerente_e_una_data_valida():
    import pytest
    from lex.scadenza_ufficio import dati_ufficio_calcolo

    uffici = [
        {"codice": "0001", "nome": "Tribunale di Palmi"},
        {"codice": "0002", "nome": "Tribunale di Milano"},
    ]
    fascicolo = SimpleNamespace(tribunale="Tribunale di Palmi", codice_ufficio_portale="0001")
    impostazioni = dati_ufficio_calcolo({
        "ufficio": "codice 0001", "patrono": "Ricorrenza di collaudo", "data patrono": "18/05",
        "modalità ufficio": "chiuso", "fonte ufficio": "https://ufficio.example.test/calendario",
        "ultima verifica": "2026-12-01", "osservanza ottobre": "sì",
    }, fascicolo, uffici)
    assert impostazioni == {
        "judicial_office_id": "0001", "office_patron_name": "Ricorrenza di collaudo",
        "office_patron_day": 18, "office_patron_month": 5, "office_operating_mode": "closed",
        "office_source_url": "https://ufficio.example.test/calendario", "office_verified_at": "2026-12-01",
        "october_observance_blocks": True,
    }

    for opzioni, messaggio in [
        ({"ufficio": "codice 0002"}, "non corrisponde"),
        ({"data patrono": "31/02"}, "non è valida"),
        ({"data patrono": "18 maggio"}, "giorno/mese"),
        ({"modalità ufficio": "indeterminata"}, "modalità ufficio"),
        ({"patrono": "Ricorrenza"}, "giorno e il mese"),
        ({"fonte ufficio": "file:///prova"}, "HTTP o HTTPS"),
        ({"ultima verifica": "31/11/2026"}, "AAAA-MM-GG"),
        ({"osservanza ottobre": "forse"}, "osservanza di ottobre"),
    ]:
        with pytest.raises(ValueError, match=messaggio):
            dati_ufficio_calcolo(opzioni, fascicolo, uffici)

    fascicolo.codice_ufficio_portale = "0002"
    with pytest.raises(ValueError, match="non coincidono"):
        dati_ufficio_calcolo({}, fascicolo, uffici)


def test_ricalcolo_non_trasferisce_provenienza_tra_fascicoli():
    import pytest
    from flask import Flask

    from lex.scadenza_ricalcolo import ricalcola_scadenza
    from pct.scadenziario import Scadenza, StatoTermine

    app = Flask(__name__)
    origine = SimpleNamespace(id="F1", tribunale="Tribunale di Palmi")
    destinazione = SimpleNamespace(id="F2", tribunale="Tribunale di Reggio Calabria")
    scadenza = Scadenza(stato=StatoTermine.COMPLETATO)
    with app.app_context():
        with pytest.raises(ValueError, match="aperte o scadute"):
            ricalcola_scadenza(scadenza, origine, destinazione, {})
        scadenza.stato = StatoTermine.APERTO
        with pytest.raises(ValueError, match="evento origine e profilo"):
            ricalcola_scadenza(scadenza, origine, destinazione, {})
        scadenza.source_event_at = "2026-12-01"
        scadenza.deadline_profile_code = "TERM_30_DAYS"
        with pytest.raises(ValueError, match="fascicolo di destinazione"):
            ricalcola_scadenza(scadenza, origine, None, {})
        for campo in ("id_appuntamento", "source_message_id", "source_document_name", "source_snippet"):
            setattr(scadenza, campo, "fonte-registrata")
            with pytest.raises(ValueError, match="legato a un evento o a un documento"):
                ricalcola_scadenza(scadenza, origine, destinazione, {})
            setattr(scadenza, campo, "")
