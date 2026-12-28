"""Regole della telefonata con Lex: risposte certe subito, attese brevi, «non ho capito» detto con franchezza.

Prova a voce del 27/12/2026: una frase sentita male partiva per una ricerca di oltre 60 secondi, il modello grande
restava al lavoro in sfondo e rallentava anche le domande dopo. A voce valgono tre regole:
- ``scade``/``secondi_rimasti``: il modello che scrive ha un tempo massimo e allo scadere si ferma davvero;
- ``non_capita``: una frase senza argomento riconosciuto, detta fuori da una pratica, si chiede di ripeterla;
- ``significati``: la lettura del significato non aspetta oltre il tempo di una pausa naturale.
"""
from __future__ import annotations

import os
import re
import time

SECONDI = 25.0        # oltre, a voce, è una telefonata caduta
SECONDI_SIGNIFICATO = 3.0
NON_CAPITA = "Scusi, non ho capito bene. Può ripetermelo con altre parole?"
# Il modello non ha finito in tempo: a voce non si leggono dati presi a caso né «entro 300 secondi» (prova del 27/12/2026).
TROPPO_TEMPO = "Per rispondere a questo mi serve più tempo di una telefonata. Me lo dica in modo più semplice, oppure me lo scriva nella chat."
# Lavori veri per Lex AI anche quando nessun argomento risponde da solo: ricerche, sintesi, strategie, documenti.
_LAVORO = re.compile(r"\b(?:riassum|spieg|illustr|approfond|confront|differenz|aiut|prepar|scriv|redig|cerca|trova|sentenz|"
                     r"giurisprudenz|orientament|riform|novita|strateg|difes|debol|parer|analizz|elenc|document|procedur|"
                     r"contratt|pratic|fascicol|caus|client|legge|legal|norm|articol|codic|tribunal|giudic|avvocat|decret)")


def _g():
    from flask import g, has_app_context

    return g if has_app_context() else None


def in_corso() -> bool:
    contesto = _g()
    return bool(contesto is not None and contesto.get("lex_voce"))


def limite() -> float:
    try:
        return max(5.0, float(os.environ.get("PCT_LEX_VOCE_SECONDI", "") or SECONDI))
    except ValueError:
        return SECONDI


def scade() -> None:
    """Fissa quando scade la risposta di questo turno; lo legge chi chiama il modello che scrive."""
    contesto = _g()
    if contesto is not None:
        contesto.lex_voce_scade = time.monotonic() + limite()


def secondi_rimasti(massimo: float) -> float:
    """Il tempo concesso al modello: quello ordinario, a voce non oltre la scadenza del turno."""
    contesto = _g()
    fine = contesto.get("lex_voce_scade") if contesto is not None and contesto.get("lex_voce") else None
    return massimo if fine is None else min(massimo, max(1.0, fine - time.monotonic() - 1.0))


def significati(massimo: float) -> float:
    return min(massimo, SECONDI_SIGNIFICATO) if in_corso() else massimo


def non_capita(domanda: str, *, fascicolo: str = "") -> bool:
    """La frase, sentita al telefono, non ha un argomento riconosciuto e non chiede un lavoro di ricerca o di scrittura."""
    from . import decisione
    from .norme import piano

    if not in_corso() or fascicolo or _LAVORO.search(piano(domanda)):
        return False
    presa = decisione.decidi(domanda)
    if presa is None:
        return False
    # Una battuta di conversazione che nessuna risposta pronta ha riconosciuto («Quali cosa immagina io?») è una frase
    # sentita male: cercarla fra norme e dati dello studio porta solo un'attesa.
    return presa.regola == "_conversazione" or presa.certezza < decisione.CHIEDE and presa.regola != "_studio"


def payload_non_capita(domanda: str, *, fascicolo: str = "") -> dict | None:
    """La risposta franca, pronta per la chat; None se la domanda va avanti per la sua strada."""
    if not non_capita(domanda, fascicolo=fascicolo):
        return None
    from .http import _payload

    return _payload(domanda, NON_CAPITA, 0.0, "La frase sentita non ha un argomento riconoscibile.", [], "non_capita")


__all__ = ["NON_CAPITA", "TROPPO_TEMPO", "payload_non_capita", "in_corso", "limite", "non_capita", "scade", "secondi_rimasti", "significati"]
