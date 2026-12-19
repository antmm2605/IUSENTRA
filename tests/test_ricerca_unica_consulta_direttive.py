"""Lettura della domanda: Corte costituzionale abbreviata e direttive europee per estremi.

Difetti trovati con la voce giuridica (18/12/2026): «Corte cost. n. 75/2019» era letta come Costituzione, perché
«cost» è anche la sigla della Carta, e «direttiva 2011/83/UE» come atto n. 2011 del 1983.
"""
from __future__ import annotations

import pytest

from lex.ricerca_unica.domanda import leggi_domanda


@pytest.mark.parametrize("domanda,sentenza", [
    ("Corte cost. n. 75/2019", ("75", "2019")),
    ("Corte cost., sent. n. 238/2014", ("238", "2014")),
    ("C. cost., ord. n. 207/2018", ("207", "2018")),
    ("Corte costituzionale sentenza n. 75/2019", ("75", "2019")),
    ("Corte cost. 49/1990 sospensione feriale", ("49", "1990")),
])
def test_corte_costituzionale_abbreviata_e_una_sentenza_non_la_costituzione(domanda, sentenza):
    letta = leggi_domanda(domanda)
    assert letta.corte == "consulta" and letta.sentenza == sentenza
    assert letta.atto is None and letta.estremi is None
    assert letta.tipi_suggeriti[0] == "sentenze"


def test_la_costituzione_resta_riconosciuta_e_convive_con_la_consulta():
    assert leggi_domanda("art. 24 Cost.").atto.chiave == "cost"
    assert leggi_domanda("art. 111 costituzione").articolo == "111"
    insieme = leggi_domanda("art. 3 Cost. e Corte cost. n. 75/2019")
    assert insieme.atto.chiave == "cost" and insieme.articolo == "3"
    assert insieme.corte == "consulta" and insieme.sentenza == ("75", "2019")
    solo_corte = leggi_domanda("corte costituzionale notifiche pec")
    assert solo_corte.corte == "consulta" and solo_corte.atto is None and solo_corte.parole == ["notifiche", "pec"]


@pytest.mark.parametrize("domanda,estremi,sigla", [
    ("direttiva 2011/83/UE", ("direttiva", "83", "2011"), "Direttiva 2011/83/UE"),
    ("dir. 93/13/CEE", ("direttiva", "13", "1993"), "Direttiva 93/13/CEE"),
    ("direttiva (UE) 2019/771", ("direttiva", "771", "2019"), "Direttiva 2019/771/UE"),
    ("direttiva UE 2015/2302", ("direttiva", "2302", "2015"), "Direttiva 2015/2302/UE"),
    ("direttiva 2008/48 credito al consumo", ("direttiva", "48", "2008"), "Direttiva 2008/48/CE"),
])
def test_direttive_europee_per_estremi(domanda, estremi, sigla):
    letta = leggi_domanda(domanda)
    assert letta.estremi == estremi and letta.sigla_estremi == sigla
    assert letta.atto is None and letta.sentenza is None
    assert letta.tipi_suggeriti[0] == "norme"


def test_articolo_e_parole_accanto_alla_direttiva_e_gli_altri_estremi_invariati():
    letta = leggi_domanda("art. 6 direttiva 2011/83/UE recesso")
    assert letta.articolo == "6" and letta.parole == ["recesso"]
    assert leggi_domanda("reg. UE 2016/679").atto.chiave
    assert leggi_domanda("d.lgs. 165/2001").estremi == ("decreto.legislativo", "165", "2001")
    assert leggi_domanda("Cass. n. 1234/2024").sentenza == ("1234", "2024")
