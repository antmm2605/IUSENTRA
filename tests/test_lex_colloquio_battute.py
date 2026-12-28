"""Le battute di una telefonata: risposta immediata, senza ricerche (prova a voce del 27/12/2026)."""
from __future__ import annotations

import time

import pytest

from web.services import lex_colloquio_battute as battute

DETTA = {"voce": "Il licenziamento va comunicato per iscritto.", "fonte": "Lex AI"}


def _dice(frase, *, ultima=DETTA, resto=False):
    return battute.risposta(frase, ultima=ultima, resto=resto)


@pytest.mark.parametrize("frase", ["ho capito", "va bene allora ci penso", "tutto chiaro", "ok ci rifletto", "ne parlo con mia moglie",
                                   "non lo sapevo", "va bene cosi", "perfetto me lo segno"])
def test_una_presa_d_atto_si_chiude_con_una_parola(frase):
    assert _dice(frase) == (battute.DACCORDO, "")


@pytest.mark.parametrize("frase", ["e quindi", "lei che cosa ne pensa", "che cosa mi consiglia", "e allora", "in pratica", "in che senso",
                                   "lei cosa farebbe", "mi spieghi meglio", "e quindi lei che cosa mi consiglia"])
def test_e_quindi_porta_al_seguito_della_risposta(frase):
    assert _dice(frase, resto=True) == ("", battute.IL_RESTO)
    assert _dice(frase) == (battute.DETTO_TUTTO, "")
    assert _dice(frase, ultima={}) == (battute.SENZA_ARGOMENTO, "")


def test_che_cosa_devo_fare_e_un_seguito_solo_dopo_una_risposta_di_legge():
    assert _dice("che cosa devo fare", resto=True) == ("", battute.IL_RESTO)
    assert _dice("come mi muovo", resto=True) == ("", battute.IL_RESTO)
    assert _dice("che cosa devo fare") == ("", "")          # senza un seguito offerto può chiedere gli impegni
    assert _dice("che cosa devo fare domani", resto=True) == ("", "")


@pytest.mark.parametrize("frase, inizio", [
    ("puo parlare piu piano", battute.LENTA), ("parli piu lentamente per favore", battute.LENTA), ("va troppo veloce", battute.LENTA), ("puo giocare piu piano", battute.LENTA),
    ("puo parlare piu forte", battute.VOLUME), ("la sento male", battute.VOLUME), ("non la sento", battute.VOLUME)])
def test_ritmo_e_volume_dicono_la_verita_e_ripetono(frase, inizio):
    assert _dice(frase) == (f"{inizio} Le ripeto: {DETTA['voce']}", "")
    assert _dice(frase, ultima={}) == (f"{inizio} {battute.SOLO_ASCOLTO}", "")


def test_le_chiacchiere_ricevono_una_risposta_da_persona():
    assert _dice("che bella giornata")[0] == battute.GIORNATA
    assert _dice("sono stanco")[0] == battute.STANCHEZZA


@pytest.mark.parametrize("frase", [
    "", "quali udienze ho a gennaio", "il mio capo mi ha licenziato", "ho capito che il contratto e nullo", "e quindi quanto tempo ho",
    "ho pagato troppo forte", "vediamo gli impegni di domani", "e allora il termine per l appello", "va troppo veloce in macchina mio figlio",
    "sono stanco di mio marito e voglio separarmi", "ci penso io alla casa o mio fratello", "piu piano di sopra fanno rumore"])
def test_una_domanda_vera_va_avanti(frase):
    assert _dice(frase, resto=True) == ("", "")


def test_frasi_costruite_per_rallentare():
    inizio = time.perf_counter()
    for pezzo in ("allora ", "ok ", "e ", "un po ", "bene "):
        _dice((pezzo * 12).strip() + "x")
        for forma in (battute._RITMO, battute._VOLUME, battute._PRESA_D_ATTO, battute._SEGUITO, battute._PASSI, battute._TEMPO, battute._FATICA):
            forma.fullmatch(pezzo * 20_000 + "!")
    assert time.perf_counter() - inizio < 2
