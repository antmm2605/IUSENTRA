"""Libri, titoli e capi dei codici, con i numeri romani (richiesta dell'avvocato del 27/12/2026)."""
from __future__ import annotations

import pytest

from lex.harness import partizioni, rispondi


@pytest.mark.parametrize("domanda, attesi", [
    ("Che cosa prevede il titolo terzo del libro quarto del codice civile?", ["Il titolo III, «Dei singoli contratti»", "nel libro quarto", "articoli da 1470 a 1986", "capo VI, «Della locazione»"]),
    ("Che cosa prevede il titolo terzo del libro o quarto del codice civile?", ["Il titolo III, «Dei singoli contratti»"]),
    ("Di che cosa parla il libro VI c.c.?", ["Il libro sesto, «Della tutela dei diritti»", "articoli da 2643 a 2969"]),
    ("Cosa regola il titolo 4 bis del libro 2 del codice di procedura civile?", ["Il titolo IV-bis", "minorenni e famiglie", "473-bis"]),
    ("Che cosa contiene il titolo I del codice penale?", ["ce n'è più d'uno", "Della legge penale", "Mi dica quale le interessa"]),
    ("In quale libro si trova l'articolo 2043 del codice civile?", ["nel libro quarto, «Delle obbligazioni», nel titolo IX, «Dei fatti illeciti»"]),
])
def test_struttura_dei_codici(domanda, attesi):
    r = rispondi(domanda)
    assert r.regola == "partizione_codice" and r.fonti[0]["url"].startswith("https://www.normattiva.it/")
    for atteso in attesi:
        assert atteso in r.testo, r.testo


@pytest.mark.parametrize("domanda", [
    "Che cosa dice l'articolo 1571 del codice civile?",
    "Ho un titolo esecutivo, che cosa prevede il codice civile?",
    "Il mio capo mi ha licenziato: che cosa dice il codice civile?",
    "Che cosa prevede il titolo novantesimo del codice civile?",
    "Ho comprato un libro usato, vale il codice del consumo?",
])
def test_le_altre_domande_passano_oltre(domanda):
    assert partizioni.rispondi(domanda) is None
