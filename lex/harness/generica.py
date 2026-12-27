"""La richiesta d'aiuto che non dice ancora niente: «ho un problema con un contratto», «mi serve un consiglio legale urgente».

Il modello di decisione legge le parole che trova («contratto», «urgente») e ne sarebbe anche certo, ma non c'è un fatto da
valutare: Lex non risponde con una voce, chiede di che cosa si tratta. Prove del 27/12/2026: tre domande vaghe su quattro
ricevevano una risposta pronta (risoluzione del contratto, appello, provvedimento d'urgenza).
"""
from __future__ import annotations

import re

from .norme import piano

_RICHIESTA = (r"(?:ciao|salve|buongiorno|buonasera|senta|scusi|avvocato|lex)?\W*(?:(?:io )?(?:avrei|ho|abbiamo|avremmo|c e|vorrei|"
              r"mi serve|mi servirebbe|ci serve)(?: bisogno di| bisogno)?) (?:un |una |un altro |qualche |dei |delle |solo )*"
              r"(?:grosso |grande |piccol[oa] |brutt[oa] )?(?:problem[ai]|question[ei]|consigli[oa]?|aiuto|dubbi[o]?|domand[ae]|"
              r"informazion[ei]|chiariment[oi]|parere)(?: legal[ei]| giuridic\w+| urgent[ei]| serio| seria| important[ei])*")
_CHE_FARE = (r"(?:\W*(?:e )?(?:(?:che )?cosa|che|come) (?:posso|devo|dovrei|potrei|possiamo|dobbiamo|mi conviene|conviene)? ?"
             r"(?:fare|faccio|facciamo|muovermi|comportarmi))?")
_OGGETTO = (r" (?:con|su|per|di|riguardo a|circa|sul|sulla|sullo|sull|col|del|della|dell) ?(?:un|una|uno|il|la|lo|l|i|le|mio|mia|"
            r"nostro|nostra)? ?(?:mio |mia |nostro |nostra )?\w+")
_DATA_DI_OGGI = re.compile(r"\W*\boggi (?:e|siamo) .{0,30}$", re.S)  # la data che la chat aggiunge in fondo alla domanda
_SENZA_OGGETTO = re.compile(rf"^{_RICHIESTA}{_CHE_FARE}\W*$")
_GENERICA = re.compile(rf"^{_RICHIESTA}(?:{_OGGETTO})?{_CHE_FARE}\W*$")


def _pulita(domanda: str) -> str:
    return _DATA_DI_OGGI.sub("", piano(domanda)).strip()


def generica(domanda: str) -> bool:
    """Chiede aiuto e al più nomina una cosa sola («un contratto», «una sentenza», «il vicino»), senza dire che cosa è successo."""
    return bool(_GENERICA.match(_pulita(domanda)))


def senza_oggetto(domanda: str) -> bool:
    """Chiede aiuto e basta: non c'è nemmeno una parola da cui proporre delle voci."""
    return bool(_SENZA_OGGETTO.match(_pulita(domanda)))
