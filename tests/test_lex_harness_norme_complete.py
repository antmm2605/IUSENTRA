"""Nessun articolo salvato nel motore di Lex può restare senza una lettera del suo elenco (28/12/2026)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from lex.harness import norme as motore

_spec = importlib.util.spec_from_file_location(
    "norme_complete", Path(__file__).resolve().parents[1] / "scripts" / "lex_harness_norme_complete.py")
strumento = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(strumento)

SALVATO = "Art. 9. (Avvisi) 1. L'ente segnala: a) il primo caso; b) il secondo caso; d) il quarto caso."
INTERO = "Art. 9. (Avvisi) 1. L'ente segnala: a) il primo caso; b) il secondo caso; ((c) il terzo caso, quando il debito supera la soglia prevista dal comma 2;)) d) il quarto caso."


@pytest.mark.parametrize("chiave,parole", [
    ("ccii:25novies", "relativo all'imposta sul valore aggiunto"),
    ("ccii:270", "nomina il liquidatore"),
    ("cpp:546", "la concisa esposizione dei motivi di fatto e di diritto"),
    ("cpp:417", "l'enunciazione, in forma chiara e precisa, del fatto"),
    ("cpp:620", "rideterminare la pena"),
    ("tub:123", "incoraggia"),
    ("privacy:2undecies", "alla riservatezza dell'identità della persona che segnala"),
])
def test_il_testo_salvato_ha_tutte_le_lettere(chiave: str, parole: str) -> None:
    assert motore.contiene(chiave, parole)


def test_lettera_persa_si_riconosce() -> None:
    assert strumento.manca_una_voce(SALVATO, strumento.pulito(INTERO))
    assert "((" not in strumento.pulito(INTERO)


def test_un_articolo_completo_non_cambia() -> None:
    intero = strumento.pulito(INTERO)
    assert not strumento.manca_una_voce(intero, intero)


def test_un_testo_diverso_non_si_tocca() -> None:
    """Il testo salvato ha parole che la biblioteca non ha: è un'altra edizione, non una lettera persa."""
    assert not strumento.manca_una_voce(SALVATO.replace("quarto", "nuovo"), strumento.pulito(INTERO))


def test_il_titolo_del_capo_in_coda_non_e_una_lettera() -> None:
    assert not strumento.manca_una_voce(SALVATO, SALVATO + " Capo II Segnalazioni")
