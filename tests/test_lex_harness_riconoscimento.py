"""Interfaccia delle varianti di riconoscimento dello strumento (lex/harness/riconoscimento.py)."""
from __future__ import annotations

import pytest

from lex.harness.comprensione import comprendi
from lex.harness.fatti import leggi_fatti
from lex.harness.fattispecie import scegli, scegli_scelta
from lex.harness.riconoscimento import VARIANTI, variante_attiva

CAPARRA = ("Abbiamo versato 20.000 euro di caparra confirmatoria per una casa e il venditore non si presenta al rogito: "
           "cosa possiamo fare?")


def test_predefinite_le_regole(monkeypatch):
    monkeypatch.delenv("LEX_RICONOSCIMENTO", raising=False)
    assert variante_attiva() == "R"


def test_la_modalita_sicura_senza_indice_torna_alle_sole_regole(monkeypatch):
    from lex.harness import vicini

    monkeypatch.setenv("LEX_RICONOSCIMENTO", "S")
    monkeypatch.setenv("LEX_VICINI_INDICE", "")         # indice non disponibile: la predefinita S torna a R
    vicini.azzera()
    c, f = comprendi(CAPARRA), leggi_fatti(CAPARRA)
    assert variante_attiva() == "S"
    s = scegli_scelta(c, f)
    assert s.fonte == "regole" and s.regola[0] == "caparra_confirmatoria" and not s.precisazione
    assert scegli(c, f)[0] == scegli(c, f, variante="R")[0] == "caparra_confirmatoria"


def test_variante_dalla_variabile_e_sconosciuta(monkeypatch):
    monkeypatch.setenv("LEX_RICONOSCIMENTO", "r")
    assert variante_attiva() == "R"
    with pytest.raises(ValueError):
        variante_attiva("ZZ")
    monkeypatch.setenv("LEX_RICONOSCIMENTO", "ZZ")      # variabile sbagliata: le sole regole, mai un errore
    assert variante_attiva() == "R"
    assert "R" in VARIANTI and "S" in VARIANTI
