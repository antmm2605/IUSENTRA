"""Ogni argomento che il modello sa riconoscere, una volta scelto, dà la sua risposta con le norme verificate (27/12/2026)."""
from __future__ import annotations

import pytest

from lex.harness import decisione, rispondi, voci_vicine
from lex.harness.controllo import citazioni
from lex.harness.norme import NORME

PARTI = 8


def _argomenti() -> list[str]:
    return [r for r in decisione._modello()[1] if r not in decisione.FUORI]


@pytest.mark.parametrize("parte", range(PARTI))
def test_la_voce_scelta_risponde_con_norme_verificate(parte, monkeypatch):
    monkeypatch.setenv("LEX_EMBED_URL", "http://127.0.0.1:9")
    errori = []
    for regola in _argomenti()[parte::PARTI]:
        scelta = voci_vicine._scelta("Vorrei sapere una cosa.", regola)
        esito = rispondi(scelta["domanda"]) if scelta else None
        uguali = decisione.gemelli().get(regola, (regola,))
        if esito is None or esito.regola not in uguali:
            errori.append(f"{regola}: risponde {esito and esito.regola}")
        elif not esito.norme_verificate or esito.affermazioni_tolte or esito.citazioni_non_verificate:
            errori.append(f"{regola}: {esito.affermazioni_tolte} {esito.citazioni_non_verificate}")
    assert not errori, errori


@pytest.mark.parametrize("citazione, chiave", [
    ("art. 2 d.lgs. 23/2015", "dlgs23_2015:2"),      # lo stesso atto ha due sigle nel catalogo
    ("art. 64 l. 218/1995", "l218_1995:64"),
    ("art. 2-bis l. 89/2001", "l89_2001:2bis"),
    ("art. 414 c.p.c.", "cpc:414"),
])
def test_la_citazione_trova_la_norma_con_qualunque_sigla(citazione, chiave):
    assert citazioni(citazione) == [(citazione, chiave)] and chiave in NORME
