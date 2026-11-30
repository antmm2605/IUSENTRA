"""Tratti che chi scrive esclude: escono dal testo prima di riconoscere il calcolatore.

Stesso schema di ``lex/harness/negazioni.py`` (modalità S, ramo ``lex-regole``): contano solo le formule della volontà
o della qualificazione («non voglio», «non mi interessa», «non chiedo», «non è un …», «non si tratta di», «nessun…», «niente…», «non c'è…»), non le negazioni di fatto («non mi ha pagato il TFR» racconta un fatto e non esclude il TFR) né «senza» («senza testamento»
è il fatto della successione legittima). Il tratto
negato va dalla formula alla fine dell'inciso o all'inizio della richiesta vera («…, voglio solo…», «…ma…»).

«Non è un reato»: le parole del reato escono dal testo e non scatta la prescrizione penale. «Non mi interessa se la
mediazione è obbligatoria, quanto costa?»: resta il costo, non la procedibilità.
"""
from __future__ import annotations

import re

# La formula che esclude, seguita dalle parole di raccordo («fare», «un», «il», «più»…) prima dell'istituto.
_FORMULA = (
    r"\bnon (?:(?:e|era|sono|e stato|e stata|sara) (?=(?:un|una|uno|il|la|lo|l|i|gli|le|del|della|di|piu|affatto)\b)|si tratta di|parlo di|"
    r"parliamo di|voglio|vogliamo|vuole|vogliono|vorrei|vorremmo|intendo|intende|intendiamo|intendono|chiedo|chiediamo|"
    r"chiede|chiedono|cerco|cerchiamo|mi interessa|ci interessa|gli interessa|le interessa|interessa|mi interessano|"
    r"ci interessano|mi serve|ci serve|serve|mi servono|ci servono|servono|ho intenzione di|ha intenzione di|"
    r"abbiamo intenzione di|penso a|pensiamo a|e il caso di|e questione di|riguarda|calcolare|calcolarmi)\b"
    # «nessun processo penale», «niente reato», «non c'è un reato», «non ci sono procedimenti»: l'oggetto negato non c'è
    r"|\bnessun[oa]?\b|\bniente\b|\bnon c'e\b|\bnon ci sono\b|\bnon esiste\b|\bnon esistono\b|\bescludo\b|\bescludiamo\b|\bnon mi riferisco a\b"
    # Contrapposizione dopo la richiesta vera: «voglio il costo, non la procedibilità».
    r"|(?<=[,;] )non(?= (?:la|il|lo|l|i|gli|le|un|una|uno)\b)")
_RACCORDO = (r"(?:\s+(?:piu|proprio|affatto|davvero|ancora|assolutamente|fare|proporre|presentare|chiedere|avviare|aprire|"
             r"impugnare|contestare|ricorrere|andare|sapere|se|un|una|uno|il|lo|la|l|i|gli|le|di|del|della|dei|delle|a|al|alla|"
             r"ai|in|per|nel|nella|con|alcun\w*))*")
# Il tratto negato finisce alla fine dell'inciso o dove comincia la richiesta vera.
_FINE = re.compile(r"[,.;:?!\[]|\b(?:ma|pero|bensi|solo|soltanto|invece|anzi|voglio|vogliamo|chiedo|chiediamo|vorrei|"
                   r"dimmi|calcola|quanto|quanti|quale|qual|entro|serve|mi serve|piuttosto)\b")
PAROLE_DEL_TRATTO = 8
_PATTERN = re.compile(_FORMULA + _RACCORDO)


def tratti_negati(t: str) -> list[tuple[int, int]]:
    """Gli intervalli del testo normalizzato (minuscolo, senza accenti) che chi scrive esclude."""
    intervalli: list[tuple[int, int]] = []
    for m in _PATTERN.finditer(t):
        resto = t[m.end():]
        fine = _FINE.search(resto)
        tratto = resto[:fine.start()] if fine else resto
        parole = list(re.finditer(r"\S+", tratto))[:PAROLE_DEL_TRATTO]
        if parole:
            intervalli.append((m.start(), m.end() + parole[-1].end()))
    return intervalli


def senza_negati(t: str) -> str:
    """Il testo con i tratti negati sostituiti da spazi (le posizioni restano le stesse)."""
    for inizio, fine in tratti_negati(t):
        t = t[:inizio] + " " * (fine - inizio) + t[fine:]
    return t


__all__ = ["senza_negati", "tratti_negati"]
