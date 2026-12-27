"""Parole in comune con uno strumento che parla d'altro (banco di domande da avvocato mai viste, 27/12/2026)."""
from __future__ import annotations

import pytest

from lex.harness import decisione, rispondi


@pytest.fixture(autouse=True)
def _senza_modello(monkeypatch):
    monkeypatch.setattr(decisione, "decidi", lambda domanda: None)


@pytest.mark.parametrize("domanda, non_risponde", [
    ("Il dirigente licenziato senza motivo può chiedere di essere reintegrato?", "pos_reintegrazione"),
    ("Il venditore risponde per evizione se il bene comprato è di un terzo e ha dei vizi?", "garanzia_conformita"),
    ("Il debitore ha donato la casa dopo la nostra diffida: quale azione possiamo fare?", "diffida_messa_mora"),
])
def test_lo_strumento_che_parla_d_altro_non_risponde(domanda, non_risponde):
    r = rispondi(domanda)
    assert r is None or r.regola != non_risponde


@pytest.mark.parametrize("domanda, regola", [
    ("Hanno cambiato la serratura del magazzino il 3 novembre e non posso più entrare: cosa posso fare?", "pos_reintegrazione"),
    ("Assisto il consumatore che ha comprato un'auto dal concessionario il 10/03/2026 e il cambio è difettoso: quali rimedi ha verso il venditore?", "garanzia_conformita"),
    ("Scrivi una diffida al debitore per 4.000 euro di fatture non pagate", "diffida_messa_mora"),
])
def test_lo_strumento_resta_per_il_suo_caso(domanda, regola):
    assert rispondi(domanda).regola == regola
