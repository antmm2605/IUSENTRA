"""Sigle sentite male dal riconoscimento vocale → la sigla che l'avvocato ha detto.

Prova con audio vero del 27/12/2026: «ricorso al TAR» capito «ricorso al TR», «la NASpI» capita «l'NASP», «l'INPS»
capito «Linz». Si corregge solo quello che in italiano non esiste, oppure che ha accanto la parola che lo spiega
(«ricorso», «mi ha chiesto»): «il DR Rossi» e «vado a Linz» restano come sono.
"""
from __future__ import annotations

import re

_RICORSO = r"(?=.*\b(?:TR|DR|T\.R\.?)\b)(\b(?:ricors[oi]|ricorr\w+|impugn\w+|sentenza|udienza|giudice)\b[^.?!]{0,40}?\b(?:al|dal|del|il) )(?:TR|DR|T\.R\.?)(?![\w.])"
_REGOLE = (
    (re.compile(_RICORSO, re.S), r"\1TAR"),
    (re.compile(r"\b(?:l['’] ?|la )?NASP\b", re.I), "la NASpI"),
    (re.compile(r"\bl['’] ?IMO\b|(?<=chiesto )l['’] ?imo\b|(?<=pagare )l['’] ?imo\b"), "l'IMU"),
    (re.compile(r"\b(?:DURK|durche?|DURCH)\b"), "DURC"),
    (re.compile(r"\bLinz(?= (?:mi|ci|ti|gli|le|ha|vuole|chiede|non|dice|paga)\b)"), "L'INPS"),
    (re.compile(r"(\bricors[oi]\b[^.?!]{0,30}?)\ball['’] ?acc?edo\b", re.I), r"\1alla CEDU"),
)


def sigle_da_parlato(testo: str) -> str:
    """La frase riconosciuta con le sigle dello studio riportate alla loro grafia; il resto non cambia."""
    for regola, giusta in _REGOLE:
        testo = regola.sub(giusta, testo)
    return testo
