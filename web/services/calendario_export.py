"""Filtri condivisi dai download autenticati dell’agenda e del calendario."""
from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date
from typing import TypeVar

from flask import abort, g, request

from pct.agenda import Appuntamento, StatoAppuntamento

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
    cliente_filtro = request.args.get("id_cliente", "").strip()
    try:
        inizio = date.fromisoformat(dal) if dal else None
        fine = date.fromisoformat(al) if al else None
    except ValueError:
        abort(400, description="Indica le date nel formato AAAA-MM-GG.")
    if inizio and fine and fine < inizio:
        abort(400, description="La data finale deve essere uguale o successiva a quella iniziale.")

    if cliente_filtro and not cliente_visibile(cliente_filtro):
        return []

    clienti_fascicoli: dict[str, str | None] = {"": ""}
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
        if fid not in clienti_fascicoli:
            if gestore is None:
                gestore = get_fascicoli()
            fascicolo = gestore.get(fid)
            cliente_fascicolo = str(fascicolo.id_cliente or "") if fascicolo else ""
            clienti_fascicoli[fid] = (
                cliente_fascicolo if fascicolo and (not cliente_fascicolo or cliente_visibile(cliente_fascicolo)) else None
            )
        cliente_fascicolo = clienti_fascicoli[fid]
        if cliente_fascicolo is None:
            continue
        cliente_id = str(getattr(voce, "id_cliente", "") or "")
        if cliente_id and not cliente_visibile(cliente_id):
            continue
        if not cliente_filtro or cliente_filtro == (cliente_id or cliente_fascicolo):
            risultati.append(voce)
    return risultati


def filtra_export_appuntamenti(
    appuntamenti: Iterable[Appuntamento], get_fascicoli: Callable,
) -> list[Appuntamento]:
    filtro = request.args.get("stato", "").strip().upper()
    try:
        stato = StatoAppuntamento(filtro) if filtro else None
    except ValueError:
        abort(400, description="Indica uno stato valido dell’appuntamento.")
    selezionati = (a for a in appuntamenti if stato is None or a.stato == stato)
    return filtra_export_calendario(selezionati, lambda voce: voce.data_ora_dt.date(), get_fascicoli)
