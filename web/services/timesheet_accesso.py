"""Accesso a una registrazione di Ore lavorate."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from flask import g

from lex.fascicolo_accesso import fascicolo_accessibile
from web.services.clienti_visibilita import cliente_visibile


def puo_modificare_stato_timesheet(utente: Any) -> bool:
    return bool(utente and utente.ha_permesso("agenda.leggi") and (
        utente.ha_permesso("agenda.scrivi") or utente.ha_permesso("fatturazione.scrivi")
    ))


def voce_timesheet_visibile(voce: Any, get_fascicoli: Callable | None = None) -> bool:
    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("agenda.leggi"):
        return False
    if voce.id_cliente and not cliente_visibile(voce.id_cliente):
        return False
    if not voce.id_fascicolo:
        return True
    carica = (lambda fid: get_fascicoli().get(fid)) if get_fascicoli is not None else None
    return utente.ha_permesso("fascicoli.leggi") and bool(fascicolo_accessibile(voce.id_fascicolo, carica=carica))


def revisione_voci_parcella(voci: list[Any]) -> str:
    """Impronta delle revisioni rilevanti per la selezione del Timesheet."""
    import hashlib
    import json

    righe = sorted((voce.id, voce.revisione) for voce in voci)
    return hashlib.sha256(json.dumps(righe, separators=(",", ":")).encode("utf-8")).hexdigest()


def proposta_tracking_visibile(fascicolo_id: str, get_fascicoli: Callable | None = None) -> bool:
    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(key) for key in ("agenda.leggi", "fascicoli.leggi")):
        return False
    carica = (lambda fid: get_fascicoli().get(fid)) if get_fascicoli is not None else None
    return bool(fascicolo_accessibile(fascicolo_id, carica=carica))
