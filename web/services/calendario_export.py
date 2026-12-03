"""Filtri condivisi dai download autenticati dell’agenda e del calendario."""
from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date
from typing import TypeVar

from flask import abort, g, request

from .clienti_visibilita import cliente_visibile

_T = TypeVar("_T")


def richiedi_export_calendario(*permessi: str) -> None:
    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(permesso) for permesso in permessi):
        abort(403)


def filtra_export_calendario(
    voci: Iterable[_T], data_voce: Callable[[_T], date | None], get_fascicoli: Callable,
) -> list[_T]:
    dal = request.args.get("dal", "").strip()
    al = request.args.get("al", "").strip()
    fascicolo_id = request.args.get("id_fascicolo", "").strip()
    try:
        inizio = date.fromisoformat(dal) if dal else None
        fine = date.fromisoformat(al) if al else None
    except ValueError:
        abort(400, description="Indica le date nel formato AAAA-MM-GG.")
    if inizio and fine and fine < inizio:
        abort(400, description="La data finale deve essere uguale o successiva a quella iniziale.")

    visibili = {"": True}
    gestore = None
    risultati = []
    for voce in voci:
        fid = str(getattr(voce, "id_fascicolo", "") or "")
        if fascicolo_id and fid != fascicolo_id:
            continue
        if inizio or fine:
            giorno = data_voce(voce)
            if giorno is None or (inizio and giorno < inizio) or (fine and giorno > fine):
                continue
        if fid not in visibili:
            if gestore is None:
                gestore = get_fascicoli()
            fascicolo = gestore.get(fid)
            visibili[fid] = bool(
                fascicolo and (not fascicolo.id_cliente or cliente_visibile(fascicolo.id_cliente))
            )
        cliente_id = str(getattr(voce, "id_cliente", "") or "")
        if visibili[fid] and (not cliente_id or cliente_visibile(cliente_id)):
            risultati.append(voce)
    return risultati
