"""Visibilità delle proposte di scadenza collegate a un fascicolo."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from flask import g

from lex.fascicolo_accesso import fascicolo_accessibile


def _fascicolo_puntuale(fascicolo_id: str) -> Any:
    """Legge il solo fascicolo richiesto (chiave primaria), una volta per richiesta.

    Il controllo chiamava ``get_fascicoli()`` per ogni proposta e ogni chiamata ricaricava l'intero archivio:
    con 61 proposte e 348 fascicoli lo Scadenziario impiegava 60-90 secondi (misura del 19/12/2026). La regola
    non cambia: stesso fascicolo, stesso cliente, stessa ``cliente_visibile``; cambia solo quanto si legge.
    Il gestore puntuale resta in ``g`` per la richiesta, quindi un fascicolo già letto non si rilegge.
    """
    from web.helpers import get_fascicoli

    precedente = g.get("fascicoli_sql_puntuali", False)
    g.fascicoli_sql_puntuali = True
    try:
        return get_fascicoli().get(fascicolo_id)
    finally:
        g.fascicoli_sql_puntuali = precedente


def proposta_scadenza_visibile(proposta: Any, get_fascicoli: Callable | None = None) -> bool:
    """La proposta è visibile se l'utente legge lo scadenziario e, quando c'è un fascicolo, può vederlo.

    ``get_fascicoli`` serve a chi ha già in mano l'archivio della richiesta (lo si passa così com'è, senza
    ricaricarlo); senza argomento si legge il solo fascicolo della proposta.
    """
    utente = g.get("utente_corrente")
    if utente is None or not utente.ha_permesso("scadenziario.leggi"):
        return False
    fid = getattr(proposta, "id_fascicolo", "")
    if not fid:
        return True
    carica = (lambda ident: get_fascicoli().get(ident)) if get_fascicoli is not None else _fascicolo_puntuale
    return utente.ha_permesso("fascicoli.leggi") and bool(fascicolo_accessibile(fid, carica=carica))
