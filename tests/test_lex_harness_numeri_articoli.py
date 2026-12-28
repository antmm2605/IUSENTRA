"""Gli articoli aggiunti oltre il quattordicesimo si citano come nella Gazzetta, non con il nome usato dalla biblioteca.

Normattiva chiama «135-duodevicies» e «135-undevicies» nel testo elettronico gli articoli che il codice del consumo cita
come 135-octiesdecies e 135-noviesdecies: all'avvocato si mostra il nome con cui la norma si cita in un atto.
"""
from __future__ import annotations

import pytest

from lex.harness import norme_materie


@pytest.mark.parametrize(("in_biblioteca", "citato"), [
    ("135-duodevicies", "art. 135-octiesdecies"),
    ("135-undevicies", "art. 135-noviesdecies"),
    ("135-sexdecies", "art. 135-sexiesdecies"),
    ("135-viciessemel", "art. 135-vicies semel"),
    ("98-viciesquater", "art. 98-vicies quater"),
    ("98-septiesdecies", "art. 98-septiesdecies"),
    ("135-quaterdecies", "art. 135-quaterdecies"),
    ("473-bis.12", "art. 473-bis.12"),
    ("2-bis", "art. 2-bis"),
])
def test_numero_citato_come_in_gazzetta(in_biblioteca: str, citato: str) -> None:
    chiave, estremi, citazione, _rubrica, _urn, numero = norme_materie._v("dlgs206", in_biblioteca, "Prova")
    assert estremi.startswith(citato + " ")
    assert citazione.startswith(citato + " ")
    # la chiave e il numero cercato nella biblioteca restano quelli dell'archivio
    assert numero == in_biblioteca.replace("-", "")
    assert chiave == "dlgs206:" + in_biblioteca.replace("-", "").replace(".", "")
