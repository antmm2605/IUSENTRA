"""Domande di vita quotidiana nella chiamata con Lex (scelta dell'avvocato del 25/12/2026: «risposta onesta»).

Lex è la segretaria dello studio. Alle domande che non riguardano lo studio né il diritto («domani vado al lavaggio,
a piedi o in macchina?») non risponde a caso e non fa aspettare un minuto di ricerche: dice subito che su questo non
saprebbe aiutare e, se la domanda nomina un giorno, aggiunge che cosa c'è in agenda quel giorno, letto dai dati dello
studio. Le frasi sono fisse: il modello non scrive niente di ciò che Lex dice qui.

Chi riconosce la domanda: le regole di ``lex/ambito_domande.py`` (senza modello) oppure il modello locale, che
risponde «FUORI» (``lex_colloquio_naturale.capisci``). Lex risponde così solo quando nessun gestore dello studio ha
riconosciuto la frase: «domani ho tempo per andare dal meccanico?» resta una domanda di agenda.
"""
from __future__ import annotations

from lex.ambito_domande import piano

# Il giorno detto nella frase, come lo legge il colloquio («impegni di domani», «impegni di lunedì»).
_GIORNI = {"oggi": "oggi", "stamattina": "oggi", "stamani": "oggi", "stasera": "oggi", "stanotte": "oggi",
           "domani": "domani", "dopodomani": "dopodomani", "lunedi": "lunedì", "martedi": "martedì",
           "mercoledi": "mercoledì", "giovedi": "giovedì", "venerdi": "venerdì", "sabato": "sabato",
           "domenica": "domenica"}
# Fonti delle risposte d'agenda: solo queste si aggiungono alla frase onesta.
_FONTI_AGENDA = ("Agenda e scadenziario", "Agenda", "Scadenziario")


def _titolo() -> str:
    from web.services.lex_segretaria import titolo

    return titolo()


def giorno_detto(domanda: str) -> str:
    """Il primo giorno nominato («domani», «lunedì»), oppure "" se la frase non ne nomina (o nomina solo ieri)."""
    return next((_GIORNI[parola] for parola in piano(domanda).split() if parola in _GIORNI), "")


def premessa() -> str:
    return f"Su questo non saprei aiutarla{_titolo()}."


def risposta() -> str:
    """La frase onesta, quando non c'è un giorno da guardare in agenda."""
    return f"Su questo non saprei aiutarla{_titolo()}: io seguo l'agenda, le pratiche e la posta dello studio."


def con_agenda(inizio: str, detto: str, fonte: str) -> str:
    """La frase onesta seguita da ciò che dice l'agenda del giorno; senza una risposta d'agenda, la sola frase onesta."""
    detto = str(detto or "").strip()
    if (fonte or "") not in _FONTI_AGENDA or not detto:
        return risposta()
    if piano(detto.split(" ", 1)[0]) in _GIORNI:  # «Domani è libero…», «Lunedì 28 scade…»
        return f"{inizio} Le posso dire però che {detto[:1].lower()}{detto[1:]}"
    return f"{inizio} Per l'agenda: {detto}"
