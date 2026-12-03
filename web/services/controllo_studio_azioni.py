"""Azioni condivise dalla pagina Priorità dello studio e da Lex."""
from __future__ import annotations


def marca_pec_letta(eid, gestore, *, audit=None):
    if not any(str(e.id) == eid for e in gestore.tutte(cartella="INBOX")):
        raise KeyError(eid)
    gestore.marca_letta(eid)
    if audit:
        audit("pec.letta", "email", eid, dettagli="dal Controllo Studio")
