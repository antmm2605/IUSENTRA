"""Comandi detti al telefono e storpiati dal riconoscimento: si corregge il comando, mai una parola vera.

Frasi di sinistra: trascrizioni reali della prova con audio del 19/12/2026 (riconoscitore locale).
"""
import pytest

from lex.voce_giuridica import domanda_da_parlato
from lex.voce_giuridica.comandi_detti import comandi_da_parlato


@pytest.mark.parametrize("sentito,detto", [
    ("Segnani una scadenza per il deposito delle note il 15 gennaio 2027",
     "Segnami una scadenza per il deposito delle note il 15 gennaio 2027"),
    ("Senami una scadenza", "Segnami una scadenza"),
    ("Fisami un appuntamento con Sara Spagnolo il 12 gennaio alle 16",
     "Fissami un appuntamento con Sara Spagnolo il 12 gennaio alle 16"),
    ("Triassumilo", "Riassumilo"),
    ("annula", "Annulla"),
    ("Annolla!", "Annulla"),
    ("No, a nulla", "No, annulla"),
    ("Leggi 1000 articolo 2043 del codice civile", "Leggimi l'articolo 2043 del codice civile"),
])
def test_comando_storpiato_torna_quello_detto(sentito, detto):
    assert comandi_da_parlato(sentito) == detto


@pytest.mark.parametrize("frase", [
    "Segnali stradali e responsabilità del Comune",
    "Fissati i termini, cosa devo fare?",
    "Preparati per l'udienza di domani",
    "Termine per l'appello",
    "Legge 104 del 1992",
    "Annullare la delibera è possibile?",
    "A nulla vale la clausola?",
    "Leggimi il ricorso",
    "Leggi il ricorso",
    "Sì, confermo",
    "Confermi?",
    "Quali udienze ho questa settimana?",
    "",
])
def test_parole_vere_e_frasi_giuste_non_si_toccano(frase):
    assert comandi_da_parlato(frase) == frase


def test_nessuna_conferma_nasce_da_una_parola_simile():
    for sentito in ("confermi", "conferme", "si", "sii", "confermò", "con fermo"):
        assert comandi_da_parlato(sentito) == sentito


def test_la_domanda_riconosciuta_usa_la_correzione_prima_della_grafia_giuridica():
    assert domanda_da_parlato("Leggi 1000 articolo 2043 del codice civile") == "Leggimi l'art. 2043 c.c."
    assert domanda_da_parlato("annula") == "Annulla"
