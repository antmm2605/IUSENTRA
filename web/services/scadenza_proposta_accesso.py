"""Visibilità delle proposte di scadenza collegate a un fascicolo."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from flask import g

from lex.fascicolo_accesso import fascicolo_accessibile


def proposta_scadenza_visibile(proposta: Any, get_fascicoli: Callable | None = None) -> bool:
    utente = g.get("utente_corrente")
    if utente is None or not utente.ha_permesso("scadenziario.leggi"):
        return False
    fid = getattr(proposta, "id_fascicolo", "")
    if not fid:
        return True
    carica = (lambda ident: get_fascicoli().get(ident)) if get_fascicoli is not None else None
    return utente.ha_permesso("fascicoli.leggi") and bool(fascicolo_accessibile(fid, carica=carica))
