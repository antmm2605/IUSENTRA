"""Lex legge un fascicolo solo se l'utente può vederlo (art. 32 GDPR; art. 2-quaterdecies D.Lgs. 196/2003)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from flask import Flask, g

FASC = {"F-ALTRUI": SimpleNamespace(id="F-ALTRUI", id_cliente="C-NON-CONDIVISO"),
        "F-CONDIVISO": SimpleNamespace(id="F-CONDIVISO", id_cliente="C-CONDIVISO"),
        "F-SENZA-CLIENTE": SimpleNamespace(id="F-SENZA-CLIENTE", id_cliente="")}


class _Condivisioni:
    def ids_clienti_accessibili(self, _uid):
        return ["C-CONDIVISO"]


@pytest.fixture
def app():
    a = Flask(__name__)
    a.extensions["core_runtime"] = {"get_condivisioni": lambda: _Condivisioni()}
    return a


def _utente(*permessi):
    return SimpleNamespace(id="u1", ha_permesso=lambda p: p in permessi)


def _accesso(fid):
    from lex.fascicolo_accesso import fascicolo_accessibile

    return fascicolo_accessibile(fid, carica=FASC.get)


def test_senza_clienti_leggi_niente_fascicolo_di_cliente_non_condiviso(app):
    with app.test_request_context("/"):
        g.utente_corrente = _utente("fascicoli.leggi")
        assert _accesso("F-ALTRUI") == ""
        assert _accesso("F-CONDIVISO") == "F-CONDIVISO"
        assert _accesso("F-SENZA-CLIENTE") == "F-SENZA-CLIENTE"
        assert _accesso("F-INESISTENTE") == ""


def test_con_clienti_leggi_fascicolo_visibile(app):
    with app.test_request_context("/"):
        g.utente_corrente = _utente("clienti.leggi")
        assert _accesso("F-ALTRUI") == "F-ALTRUI"


def test_errore_nel_controllo_nega(app):
    from lex.fascicolo_accesso import fascicolo_accessibile

    def guasto(_):
        raise RuntimeError("archivio")

    with app.test_request_context("/"):
        g.utente_corrente = _utente("clienti.leggi")
        assert fascicolo_accessibile("F-ALTRUI", carica=guasto) == ""


def test_orchestratore_toglie_il_fascicolo_negato_e_lo_dichiara(app, monkeypatch):
    import lex.fascicolo_accesso as A
    from lex import orchestrator_http as O

    monkeypatch.setattr(A, "_carica_fascicolo", FASC.get)
    domanda = "Entro quando devo depositare le note scritte in questo fascicolo?"
    with app.test_request_context("/"):
        g.utente_corrente = _utente("fascicoli.leggi")
        negato = O._con_fascicolo_controllato({"fascicolo_id": "F-ALTRUI", "question": domanda})
        assert negato["fascicolo_id"] == "" and negato["_fascicolo_negato"]
        p = O._harness_http_payload(domanda, attachments=[], data=negato)
        assert p is not None and "Fascicolo non accessibile" in p["answer"] and "F-ALTRUI" not in p["answer"]
        ammesso = O._con_fascicolo_controllato({"fascicolo_id": "F-CONDIVISO"})
        assert ammesso["fascicolo_id"] == "F-CONDIVISO" and "_fascicolo_negato" not in ammesso
        g.utente_corrente = _utente("clienti.leggi")
        assert O._con_fascicolo_controllato({"fascicolo_id": "F-ALTRUI"})["fascicolo_id"] == "F-ALTRUI"


@pytest.mark.parametrize(("question", "expected"), [
    ("Quali documenti ci sono nella pratica che sto consultando?", "inventario_documenti"),
    ("Quali sono le ultime attività della pratica che sto consultando?", "cronologia_fascicolo"),
    ("Quali depositi risultano per la pratica che sto consultando?", "depositi_registrati"),
    ("Qual è lo stato telematico della pratica che sto consultando?", "registro_cancelleria"),
])
def test_scheda_lex_agenda_lettori_nativi(app, monkeypatch, question, expected):
    from lex.orchestrator_http import _harness_http_payload
    from pct.fascicoli import Fascicolo, TipoFascicolo

    case = Fascicolo("id-scheda", "123", "Scheda di prova", TipoFascicolo.CIVILE)
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: {case.id: case})
    data = {"active_context": {"linked_case_id": case.id}}
    with app.test_request_context():
        g.utente_corrente = _utente("fascicoli.leggi")
        payload = _harness_http_payload(question, attachments=[], data=data)
        assert payload["question"] == question and payload["query_type"] == expected
        assert "non " in payload["answer"].lower()
        g.utente_corrente = _utente()
        denied = _harness_http_payload(question, attachments=[], data=data)
        assert "profilo" in denied["answer"] and "lex_unified_chat" not in denied


def test_scheda_lex_non_intercetta_altro_riferimento_o_operazione():
    from lex.consultazione_pratica import area_pratica

    for question in ("E i depositi del fascicolo RG di prova?", "Registra un deposito nella causa aperta",
                     "Elimina i documenti della pratica aperta", "Che termine ha assegnato il giudice?"):
        assert area_pratica(question) == ("", False)


def test_scheda_brief_lex_agenda_conto_solo_del_caso_visibile(app, monkeypatch):
    from lex.orchestrator_http import _harness_http_payload
    from web.services import riscontri_processuali_runtime as runtime

    case = SimpleNamespace(id="scheda-test", titolo="Caso di prova", id_cliente="")
    data = {"active_context": {"case_id": case.id, "linked_case_id": case.id}, "fascicolo_id": ""}
    question = "Qual è la situazione economica della pratica che sto consultando?"
    calls = []

    def summary(key, **kwargs):
        calls.append(key)
        return {"ok": True, "righe": [{"etichetta": "Esborsi", "importoLabel": "€ 42,50"}]}

    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: {case.id: case})
    monkeypatch.setattr("web.services.fascicolo_conto_economico_runtime.conto_economico_con_riscontri", summary)
    monkeypatch.setattr(runtime, "lettura_materializzata", lambda _: {})
    with app.test_request_context():
        g.utente_corrente = _utente("fascicoli.leggi")
        payload = _harness_http_payload(question, attachments=[], data=data)
        assert payload["question"] == question
        assert payload["query_type"] == "conto_economico_fascicolo"
        assert payload["lex_unified_chat"]["renderer_blocks"][0]["fields"][0]["value"] == "€ 42,50"
        for extra in ({"fascicolo_id": "altro"}, {"_fascicolo_negato": True},
                      {"active_context": {"case_id": "non-visibile"}}):
            rejected = _harness_http_payload(question, attachments=[], data={**data, **extra})
            assert "lex_unified_chat" not in rejected
        assert calls == [case.id]


def test_scheda_lettore_indisponibile_non_cambia_pratica(app, monkeypatch):
    from lex.orchestrator_http import _harness_http_payload

    calls = []

    def unavailable(prompt, key):
        calls.append(key)
        return None

    monkeypatch.setattr("lex.fascicolo_accesso._carica_fascicolo", FASC.get)
    monkeypatch.setattr("lex.http_depositi.depositi_http_payload", unavailable)
    with app.test_request_context():
        g.utente_corrente = _utente("fascicoli.leggi")
        question = "Quali depositi risultano nella pratica aperta?"
        data = {"active_context": {"case_id": "F-CONDIVISO"}}
        result = _harness_http_payload(question, attachments=[], data=data)
        assert calls == ["F-CONDIVISO"]
        assert "Non riesco a consultare questa sezione" in result["answer"]
        assert "lex_unified_chat" not in result
