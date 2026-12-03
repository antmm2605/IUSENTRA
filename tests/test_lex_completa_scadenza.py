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
