"""Il calcolatore chiede una data, ma la domanda vuole la regola (banco del 27/12/2026).

«Il licenziamento orale entro quando si impugna?» riceveva «mi manca un dato: indica la data»: risponde l'art. 6
l. 604/1966. Se la domanda contiene già dei numeri il caso è concreto, e il calcolatore dice quale dato manca.
"""
from __future__ import annotations

import pytest

from lex.harness import decisione, http

CHIEDE_LA_DATA = "Per il calcolo «Impugnazione del licenziamento» mi manca un dato: Indica la data della comunicazione."


@pytest.fixture(autouse=True)
def _senza_modello(monkeypatch):
    monkeypatch.setattr(decisione, "decidi", lambda domanda: None)
    monkeypatch.setattr("lex.calcoli_certi.nuovo_calcolo_richiesto", lambda domanda: "impugnazione_licenziamento")


def _payload(domanda, risposta=CHIEDE_LA_DATA):
    return http.payload_harness(domanda, risposta_certa=lambda _d: risposta)


def test_senza_date_risponde_la_regola():
    payload = _payload("Entro quando va impugnato il licenziamento?")
    assert "mi manca un dato" not in payload["answer"]
    assert "604/1966" in payload["answer"]


@pytest.mark.parametrize("domanda, risposta", [
    ("Entro quando va impugnato il licenziamento del 12 novembre?", CHIEDE_LA_DATA),
    ("Entro quando va impugnato il licenziamento?", "Il termine scade il 12/01/2027 (art. 6 l. 604/1966)."),
])
def test_con_i_dati_o_con_il_risultato_risponde_il_calcolatore(domanda, risposta):
    assert risposta in _payload(domanda, risposta)["answer"]
