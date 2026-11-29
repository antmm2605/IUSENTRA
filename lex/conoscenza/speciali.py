"""Nozione o fattispecie dell'istituto letta dalle frasi delle sue norme (sezione «presupposti» della scheda).

La ricerca automatica della disciplina speciale per parole del nome dell'istituto e il calcolo di competenza, rito,
prescrizione e procedibilità dei reati dalla pena sono stati tolti il 29/11/2026: dopo la seconda revisione giuridica
nessuna scheda li usava più (``generatore.py`` registra «ricerca automatica spenta» e una norma di competenza o un termine
entrano solo da una regola di Lex o dalla revisione), e la lettura della pena sbagliava le cornici scritte «da cinque a
dieci anni» (art. 628 c.p., rapina: letta come pena solo pecuniaria). Competenza e procedibilità dei reati restano in
``penale.py`` (artt. 4, 5, 33-bis, 33-ter, 50 e 550 c.p.p.; art. 124 c.p.).
"""
from __future__ import annotations

import re

from lex.harness.modello import Punto, Rif

from .testo_norme import _NOZIONE, ancora, frasi


def nozione(norme: list[str], gia: set[str]) -> Punto | None:
    """La frase che dà la nozione o la fattispecie dell'istituto, fra le frasi delle sue norme non già riportate."""
    for chiave in norme:
        for f in frasi(chiave):
            if f.leggibile in gia:
                continue
            if _NOZIONE.search(f.leggibile[:200]) or re.search(r"\bsi ha\b|\bè (?:il|la) \w+ (?:che|con cui|col quale)",
                                                                  f.leggibile[:200], re.I):
                a = ancora(f)
                if a:
                    return Punto(f.leggibile, [Rif(chiave, a)])
    return None
