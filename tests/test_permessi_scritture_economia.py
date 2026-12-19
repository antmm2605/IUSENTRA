"""Scritture dell'area economica: parcelle, preventivi, conferimenti e pagamenti (difetto n. 37).

Chi ha solo la lettura (praticante) riceve 403 e i dati restano come erano; chi ha
``fatturazione.scrivi`` (contabile) riesce. Le impostazioni dei pagamenti richiedono
``admin.configura``. Base: art. 32 GDPR, art. 2-quaterdecies D.Lgs. 196/2003.
"""

from __future__ import annotations

from pathlib import Path

from pct.auth import RuoloUtente
from pct.clienti import GestioneClienti, TipoCliente
from pct.fatturazione import GestioneFatturazione, StatoParcella, VoceParcella
from pct.pagamenti import GestionePagamenti
from pct.preventivi import GestionePreventivi, StatoConferimento, StatoPreventivo, VocePreventivo
from tests.test_topbar_operational_api import _cfg_web, _create_user, _login
from web.app import create_app

JSON = {"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"}


def _parcelle(app) -> GestioneFatturazione:
    return GestioneFatturazione(db_path=app.config["FATTURAZIONE_DB"])


def _preventivi(app) -> GestionePreventivi:
    return GestionePreventivi(db_path=app.config["PREVENTIVI_DB"])


def _app(tmp_path: Path):
    app = create_app(_cfg_web(tmp_path))
    _create_user(app, "praticante", "Pratica123!", ruolo=RuoloUtente.PRATICANTE)
    _create_user(app, "contabile", "Contabile123!", ruolo=RuoloUtente.CONTABILE)
    _create_user(app, "admin2", "Admin12345!")
    cliente = GestioneClienti(app.config["CLIENTI_DB"]).nuovo(TipoCliente.PERSONA_FISICA, nome="Maria", cognome="Verdi")
    parcella = _parcelle(app).crea(cliente.id, [VoceParcella("Onorario", 1, 100.0)], creato_da="test")
    gp = _preventivi(app)
    preventivo = gp.crea_preventivo(cliente.id, "Recupero credito", [VocePreventivo("Onorario", 500.0)], creato_da="test")
    conferimento = gp.crea_conferimento(cliente.id, "Recupero credito", "Avv. Rossi", creato_da="test")
    return app, {"cliente": cliente.id, "parcella": parcella.id, "preventivo": preventivo.id, "conferimento": conferimento.id}


def _richieste(ids: dict) -> list[tuple[str, dict]]:
    voce_parcella = {"id_cliente": ids["cliente"], "voce_descr[]": "Onorario", "voce_qty[]": "1", "voce_prezzo[]": "100"}
    voce_preventivo = {"id_cliente": ids["cliente"], "oggetto": "Nuovo", "voce_descr[]": "Onorario",
                       "voce_importo[]": "100", "voce_tipo[]": "ONORARIO"}
    return [
        ("/fatturazione/nuova", voce_parcella),
        (f"/fatturazione/nuova/{ids['cliente']}", voce_parcella),
        (f"/fatturazione/{ids['parcella']}/stato", {"stato": "ANNULLATA"}),
        (f"/fatturazione/{ids['parcella']}/elimina", {}),
        ("/preventivi/nuovo", voce_preventivo),
        (f"/preventivi/nuovo/{ids['cliente']}", voce_preventivo),
        (f"/preventivi/p/{ids['preventivo']}/stato", {"stato": "RIFIUTATO"}),
        (f"/preventivi/p/{ids['preventivo']}/workflow/invia", {}),
        (f"/preventivi/p/{ids['preventivo']}/workflow/accetta-studio", {}),
        (f"/preventivi/p/{ids['preventivo']}/elimina", {}),
        ("/preventivi/conferimento/nuovo", {"id_cliente": ids["cliente"], "oggetto": "Nuovo", "avvocato_referente": "Avv. Rossi"}),
        (f"/preventivi/conferimento/nuovo/{ids['cliente']}", {"id_cliente": ids["cliente"], "oggetto": "Nuovo", "avvocato_referente": "Avv. Rossi"}),
        (f"/preventivi/conferimento/{ids['conferimento']}/stato", {"stato": "REVOCATO"}),
        (f"/preventivi/conferimento/{ids['conferimento']}/elimina", {}),
        ("/preventivi/wizard/genera", {"id_cliente": ids["cliente"], "oggetto": "Nuovo"}),
        ("/preventivi/ajax/cliente-rapido", {"cliente_rapido_nome": "Luca", "cliente_rapido_cognome": "Neri"}),
        (f"/pagamenti/fatturazione/{ids['parcella']}/link-pagamento", {}),
        ("/pagamenti/impostazioni/pagamenti", {"bonifico_abilitato": "1", "bonifico_iban": "IT00X0000000000000000000000"}),
    ]


def test_sola_lettura_riceve_403_e_i_dati_restano(tmp_path):
    app, ids = _app(tmp_path)
    with app.test_client() as client:
        _login(client, "praticante", "Pratica123!")
        for percorso, dati in _richieste(ids):
            risposta = client.post(percorso, data=dati, headers=JSON)
            assert risposta.status_code == 403, (percorso, risposta.status_code)
            assert "permesso" in risposta.get_json()["message"]
        # Dal modulo classico (senza JSON) il rifiuto è un rimando: nessuna scrittura.
        assert client.post(f"/fatturazione/{ids['parcella']}/elimina").status_code == 302
    parcelle = _parcelle(app)
    assert [p.id for p in parcelle.tutte()] == [ids["parcella"]]
    assert parcelle.get(ids["parcella"]).stato == StatoParcella.BOZZA
    gp = _preventivi(app)
    assert [p.id for p in gp.tutti_preventivi()] == [ids["preventivo"]]
    assert gp.get_preventivo(ids["preventivo"]).stato != StatoPreventivo.RIFIUTATO
    assert [c.id for c in gp.tutti_conferimenti()] == [ids["conferimento"]]
    assert gp.get_conferimento(ids["conferimento"]).stato == StatoConferimento.ATTIVO
    assert len(GestioneClienti(app.config["CLIENTI_DB"]).tutti()) == 1
    pagamenti = GestionePagamenti(db_dir=app.config["PAGAMENTI_DIR"])
    assert pagamenti.config.bonifico.iban == ""


def test_contabile_scrive_parcelle_e_conferimenti(tmp_path):
    app, ids = _app(tmp_path)
    with app.test_client() as client:
        _login(client, "contabile", "Contabile123!")
        assert client.post(f"/fatturazione/{ids['parcella']}/stato", data={"stato": "EMESSA"}).status_code == 302
        assert client.post(f"/preventivi/conferimento/{ids['conferimento']}/stato", data={"stato": "DEFINITO"}).status_code == 302
        assert client.post(f"/preventivi/p/{ids['preventivo']}/stato", data={"stato": "RIFIUTATO"}).status_code == 302
        nuovo = client.post("/preventivi/nuovo", data={
            "id_cliente": ids["cliente"], "oggetto": "Diffida", "voce_descr[]": "Onorario",
            "voce_importo[]": "100", "voce_tipo[]": "ONORARIO"})
        assert nuovo.status_code == 302
        assert client.post(f"/preventivi/conferimento/{ids['conferimento']}/elimina").status_code == 302
        # Le chiavi dei pagamenti restano riservate a chi configura lo studio.
        impostazioni = client.post("/pagamenti/impostazioni/pagamenti", data={"bonifico_abilitato": "1"}, headers=JSON)
        assert impostazioni.status_code == 403
        assert client.post(f"/fatturazione/{ids['parcella']}/elimina").status_code == 302
    assert _parcelle(app).tutte() == []
    gp = _preventivi(app)
    assert gp.get_preventivo(ids["preventivo"]).stato == StatoPreventivo.RIFIUTATO
    assert gp.tutti_conferimenti() == []


def test_amministratore_salva_le_impostazioni_dei_pagamenti(tmp_path):
    app, _ = _app(tmp_path)
    with app.test_client() as client:
        _login(client, "admin2", "Admin12345!")
        risposta = client.post("/pagamenti/impostazioni/pagamenti", data={
            "bonifico_abilitato": "1", "bonifico_iban": "IT00X0000000000000000000000"})
        assert risposta.status_code == 302
    assert GestionePagamenti(db_dir=app.config["PAGAMENTI_DIR"]).config.bonifico.iban == "IT00X0000000000000000000000"


def test_cliente_non_condiviso_non_si_tocca_nemmeno_con_il_permesso(tmp_path):
    """Senza ``clienti.leggi`` e senza cartella condivisa la parcella del cliente non è disponibile."""
    app, ids = _app(tmp_path)
    _create_user(app, "esterno", "Esterno123!", ruolo=RuoloUtente.CONTABILE, permessi_negati=["clienti.leggi"])
    with app.test_client() as client:
        _login(client, "esterno", "Esterno123!")
        assert client.post(f"/fatturazione/{ids['parcella']}/elimina", headers=JSON).status_code == 404
        assert client.post(f"/preventivi/conferimento/{ids['conferimento']}/elimina", headers=JSON).status_code == 404
    assert len(_parcelle(app).tutte()) == 1
    assert len(_preventivi(app).tutti_conferimenti()) == 1
