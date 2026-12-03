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
