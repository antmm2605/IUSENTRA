"""Colloquio vocale di Lex: versione parlata delle risposte e ponte verso il motore completo di Lex AI."""
from __future__ import annotations

import json
from datetime import date

import pytest
from flask import Flask, Response, g

from web.services import lex_colloquio_ponte as ponte
from web.services.lex_voce_naturale import colloquio_parlato, date_parlate, lex_parlato

OGGI = date(2026, 12, 17)  # giovedì


@pytest.mark.parametrize("scritto, parlato", [
    ("Non trovo riscontri per questa richiesta. Udienze in agenda il 17/12/2026, escluse le trattazioni scritte.",
     "Oggi non ha udienze in agenda, esclusi i procedimenti a trattazione scritta."),
    ("Non trovo riscontri per questa richiesta. Udienze in agenda il 18/12/2026, escluse le trattazioni scritte.",
     "Domani non ha udienze in agenda, esclusi i procedimenti a trattazione scritta."),
    ("Non trovo riscontri per questa richiesta. Udienze in agenda il 24/12/2026, escluse le trattazioni scritte.",
     "Giovedì 24 dicembre non ha udienze in agenda, esclusi i procedimenti a trattazione scritta."),
    ("Non trovo riscontri per questa richiesta. Appuntamenti in agenda dal 21/12/2026 al 27/12/2026.",
     "Da lunedì 21 a domenica 27 dicembre non ha appuntamenti in agenda."),
    ("Non trovo riscontri per questa richiesta. Scadenze aperte fino al 16/12/2026.",
     "Non ha scadenze scadute ancora aperte."),
    ("La prossima udienza in agenda, escluse le trattazioni scritte, è 18/12/2026 alle 10:00. RG 5/2025.",
     "La prossima udienza, esclusi i procedimenti a trattazione scritta, è domani alle 10. RG 5/2025."),
])
def test_risposte_del_colloquio_dette_come_al_telefono(scritto, parlato):
    assert colloquio_parlato(scritto, OGGI) == parlato


def test_elenco_udienze_parlato_con_conteggio_e_orari():
    scritto = ("Udienze in agenda dal 14/12/2026 al 20/12/2026, escluse le trattazioni scritte: 2. "
               "15/12/2026 alle 09:30, RG 123/2024, Tribunale di Bari. 17/12/2026 alle 11:00, Rossi c. Bianchi. "
               "Di’ “continua” per proseguire.")
    assert colloquio_parlato(scritto, OGGI) == (
        "Da lunedì 14 a domenica 20 dicembre ha due udienze in agenda, esclusi i procedimenti a trattazione scritta. "
        "Martedì 15 dicembre alle 9 e 30, RG 123/2024, Tribunale di Bari. Oggi alle 11, Rossi c. Bianchi. "
        "Se vuole, dica «continua» e proseguo.")


def test_date_di_altri_anni_e_date_non_valide():
    assert date_parlate("il 05/01/2027", OGGI) == "il martedì 5 gennaio 2027"
    assert date_parlate("31/02/2026", OGGI) == "31/02/2026"


def test_risposta_di_lex_ai_detta_senza_sezioni_tecniche():
    risposta = ("**Sintesi operativa**\nIl contributo unificato per questo valore è di 518 euro. "
                "Va versato al momento dell’iscrizione a ruolo.\n\n**Quadro verificato**\n- Fonti: D.P.R. 115/2002")
    assert lex_parlato(risposta, OGGI) == (
        "Il contributo unificato per questo valore è di 518 euro. Va versato al momento dell’iscrizione a ruolo. "
        "Il dettaglio completo glielo lascio scritto qui sotto.")


def test_lettura_della_risposta_della_chat_in_flusso_e_json():
    flusso = "".join(f"data: {json.dumps(d)}\n\n" for d in ({"token": "Buon"}, {"token": "giorno."})) + "data: [DONE]\n\n"
    assert ponte.leggi_risposta(flusso) == "Buongiorno."
    finale = f"data: {json.dumps({'payload': {'answer': 'Risposta finale.'}})}\n\n"
    assert ponte.leggi_risposta(finale) == "Risposta finale."
    assert ponte.leggi_risposta(json.dumps({"answer": "In JSON."})) == "In JSON."


def test_storia_del_colloquio_limitata_e_breve():
    stato: dict = {}
    for i in range(5):
        ponte.aggiorna_storia(stato, f"domanda {i} " + "x" * 400, "risposta")
    assert len(stato["storia"]) == ponte.STORIA_TURNI
    assert all(len(q) <= ponte.STORIA_CARATTERI for q, _ in stato["storia"])
    assert stato["storia"][-1][0].startswith("domanda 4")


@pytest.fixture
def app():
    app = Flask(__name__)
    app.testing = True
    app.secret_key = "x" * 48
    return app


def test_ponte_spento_nei_test_e_acceso_dalla_configurazione(app):
    with app.test_request_context():
        assert ponte.attivo() is False
        app.config["LEX_COLLOQUIO_PONTE_LEX_AI"] = True
        assert ponte.attivo() is True


def test_domanda_fuori_dal_colloquio_passa_a_lex_ai_con_la_cronologia(app, monkeypatch):
    ricevuto = {}

    class LexFinto:
        def chat(self, *, user, studio, data):
            ricevuto.update(data)
            corpo = f"data: {json.dumps({'token': '**Sintesi operativa**' + chr(10) + 'Sì, il preventivo è pronto.'})}\n\n"
            return Response(corpo, mimetype="text/event-stream")

    monkeypatch.setattr(ponte, "_lex", lambda: LexFinto())
    with app.test_request_context():
        g.utente_corrente = type("U", (), {"id": "u1"})()
        scritto, parlato, fonte = ponte.chiedi_a_lex(
            "il preventivo del cliente Rossi è pronto?", {"storia": [["udienze di oggi?", "Oggi non ha udienze."]]})
    assert fonte == "Lex AI"
    assert scritto == "Sintesi operativa\nSì, il preventivo è pronto."
    assert parlato == "Sì, il preventivo è pronto."
    assert ricevuto["messages"][0] == {"role": "user", "content": "udienze di oggi?"}
    assert ricevuto["messages"][-1] == {"role": "user", "content": "il preventivo del cliente Rossi è pronto?"}


def test_dialogo_usa_lex_ai_solo_per_argomenti_fuori_dal_colloquio(app, monkeypatch):
    from web.services import lex_colloquio_studio as studio

    app.config["LEX_COLLOQUIO_PONTE_LEX_AI"] = True
    monkeypatch.setattr(ponte, "chiedi_a_lex", lambda q, s, o: ("Scritto.", "Parlato.", "Lex AI"))
    with app.test_request_context():
        assert studio._domanda_per_lex_ai(studio.Clarify("Può precisare?", repair="topic"), "calcola il contributo", {}, "")
        assert studio._domanda_per_lex_ai(studio.Clarify(studio._OPERAZIONE + ". Non ho modificato nulla."),
                                          "crea un appuntamento", {}, "")
        # Dentro la lettura di un atto la richiesta di chiarimento resta del colloquio.
        assert studio._domanda_per_lex_ai(studio.Clarify("Quale passaggio?", repair="topic"), "x", {"atto": "a1"}, "") is None
        assert studio._domanda_per_lex_ai(studio.Clarify("Quale passaggio?", repair="document"), "x", {}, "") is None


def test_numeri_con_il_punto_non_spezzano_la_frase_parlata():
    assert lex_parlato("Mi servono il valore (es. 42.350 euro) e il rito.", OGGI) == (
        "Mi servono il valore (es. 42.350 euro) e il rito.")


def test_seguiti_di_lex_ai_restano_a_lex_ai(app):
    from web.services import lex_colloquio_studio as studio

    app.config["LEX_COLLOQUIO_PONTE_LEX_AI"] = True
    with app.test_request_context():
        assert studio._materia_per_lex_ai("quanto è il contributo unificato per 10.000 euro?", {})
        assert studio._materia_per_lex_ai("e se il valore fosse 50.000 euro?", {"via_lex": True})
        assert not studio._materia_per_lex_ai("e se il valore fosse 50.000 euro?", {})
        # Un argomento del colloquio torna al colloquio anche dopo un turno di Lex AI.
        assert not studio._materia_per_lex_ai("che udienze ho domani?", {"via_lex": True})


def test_importi_e_sigle_detti_bene():
    risposta = ("Contributo unificato per decreto ingiuntivo, valore € 10.000,00: € 118,50. "
                "Si aggiunge l'anticipazione forfettaria di € 27,00 (art. 30 D.P.R. 115/2002).")
    assert lex_parlato(risposta, OGGI) == (
        "Contributo unificato per decreto ingiuntivo, valore 10.000 euro: 118 euro e 50 centesimi. "
        "Si aggiunge l'anticipazione forfettaria di 27 euro (art. 30 D.P.R. 115/2002).")


def test_astensione_di_lex_ai_detta_in_breve():
    assert lex_parlato("Le fonti disponibili non bastano per rispondere. Cosa manca: fonti di classe A.", OGGI) == (
        "Su questo non ho fonti abbastanza sicure per risponderle a voce. Le ho lasciato scritto che cosa manca.")


def test_cosa_puoi_fare_presenta_anche_le_funzioni_di_lex_ai():
    parlato = colloquio_parlato("Posso consultare le pratiche e i dati a cui ha accesso, controllare agenda e posta "
                                "elettronica certificata o cercare un articolo nell’archivio normativo. Da dove partiamo?", OGGI)
    assert "contributo unificato" in parlato and parlato.endswith("Da dove partiamo?")
