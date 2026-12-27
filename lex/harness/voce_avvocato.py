"""La domanda posta dall'avvocato sul caso di un cliente: risponde lo strumento completo, non la scheda breve.

«Il mio datore non mi paga» è il problema detto da una persona: la scheda di base dà subito la risposta. «La mia assistita
non riceve lo stipendio: che azione abbiamo?» è la domanda dell'avvocato: servono rimedio, giudice, termini, documenti e
bozza, cioè lo strumento. Misura del 27/12/2026 sulle 890 frasi delle prove in cui scheda e strumento sono riconosciuti
tutti e due e non sono la stessa voce: con questi modi di dire lo strumento è quello atteso 78 volte, la scheda 11.
"""
from __future__ import annotations

import re

from .norme import piano

_AVVOCATO = re.compile(
    r"\b(?:client\w+|assistit\w+|assisto|rappresento|difendo|\w{3,}iamo|ricorrente|resistente|convenut\w+|mutuatari\w+|locator\w+|conduttor\w+|"
    r"creditor\w+|debitor\w+|lavorator\w+)\b")
# «Quale azione propongo?», «davanti a quale giudice?»: chiede il rimedio, non che cosa dice la legge.
_RIMEDIO = re.compile(r"\b(?:(?:quale|che|quali) (?:azion[ei]|rimedi[oi]|domanda|eccezion[ei]) \w+|(?:quale|che) giudice|propongo|proporre|"
                      r"(?:quale|che) atto (?:devo|dobbiamo|si))\b")
# «Possiamo separarci senza giudice?», «ci sposiamo»: parla una coppia, non lo studio.
_COPPIA = re.compile(r"\b(?:ci spos\w+|separarci|divorziare|sposarci|lasciarci|siamo (?:sposat|separat|divorziat)\w+)\b|"
                     r"\bio e (?:il|la|mi[oa])\b")


def chiede_il_rimedio(domanda: str) -> bool:
    return bool(_RIMEDIO.search(piano(domanda)))


def parla(domanda: str) -> bool:
    testo = piano(domanda)
    return bool(_AVVOCATO.search(testo) or _RIMEDIO.search(testo)) and not _COPPIA.search(testo)


def strumento(domanda: str, comprensione, scheda: str, oggi=None) -> str | None:
    """Lo strumento riconosciuto dalle regole nella domanda dell'avvocato; None se non c'è, è in dubbio o è la scheda."""
    if not parla(domanda):
        return None
    from .fatti import leggi_fatti
    from .fattispecie import scegli_scelta
    from .normalizzazione import normalizza_richiesta

    scelta = scegli_scelta(comprensione, leggi_fatti(normalizza_richiesta(domanda), oggi=oggi), "R")
    return scelta.regola[0] if scelta.regola is not None and scelta.regola[0] != scheda else None
