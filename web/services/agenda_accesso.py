"""Visibilità degli appuntamenti collegati a clienti e fascicoli."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from flask import g

from lex.fascicolo_accesso import fascicolo_accessibile
from web.services.clienti_visibilita import cliente_visibile


def appuntamento_visibile(appuntamento: Any, get_fascicoli: Callable | None = None) -> bool:
    utente = g.get("utente_corrente")
    if utente is None or (appuntamento.id_cliente and not cliente_visibile(appuntamento.id_cliente)):
        return False
    if not appuntamento.id_fascicolo:
        return True
    carica = (lambda fid: get_fascicoli().get(fid)) if get_fascicoli is not None else None
    return utente.ha_permesso("fascicoli.leggi") and bool(fascicolo_accessibile(
        appuntamento.id_fascicolo, carica=carica,
    ))
