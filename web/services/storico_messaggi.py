"""Lettura dello storico degli invii nello studio corrente."""
from __future__ import annotations

from collections.abc import Callable

from pct.messaggi import ConfigMessaggistica, GestioneMessaggi, Messaggio
from web.services.tenant_paths import tenant_data_path


def leggi_storico_messaggi(get_messaggi: Callable[[], GestioneMessaggi] | None = None) -> list[Messaggio]:
    """Riunisce gli invii del gestore operativo e quelli registrati nel file PEC locale."""
    if get_messaggi is None:
        from web.helpers import get_messaggi

    percorso = tenant_data_path("MESSAGGI_DB", require_tenant=True)
    gestore = get_messaggi()
    messaggi = {messaggio.id: messaggio for messaggio in gestore.tutti()}
    if percorso and gestore._studio_db is not None:
        # Il Local Signer registra nel file dello stesso studio. Il record operativo
        # prevale in caso di ID duplicato dopo una migrazione.
        archivio = GestioneMessaggi(ConfigMessaggistica(), db_path=percorso)
        for messaggio in archivio.tutti():
            messaggi.setdefault(messaggio.id, messaggio)
    return sorted(messaggi.values(), key=lambda messaggio: messaggio.creato_il, reverse=True)


def messaggi_visibili(messaggi: list[Messaggio]) -> list[Messaggio]:
    """Applica la visibilità di cliente e fascicolo ai messaggi collegati."""
    from flask import g
    from lex.fascicolo_accesso import fascicolo_accessibile
    from web.services.clienti_visibilita import cliente_visibile

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("messaggi.leggi"):
        return []
    puo_leggere_fascicoli = utente.ha_permesso("fascicoli.leggi")
    clienti = {}
    fascicoli = {}
    visibili = []
    for messaggio in messaggi:
        if cliente_id := messaggio.id_cliente:
            if cliente_id not in clienti:
                clienti[cliente_id] = cliente_visibile(cliente_id)
            if not clienti[cliente_id]:
                continue
        if fascicolo_id := messaggio.id_fascicolo:
            if not puo_leggere_fascicoli:
                continue
            if fascicolo_id not in fascicoli:
                fascicoli[fascicolo_id] = bool(fascicolo_accessibile(fascicolo_id))
            if not fascicoli[fascicolo_id]:
                continue
        visibili.append(messaggio)
    return visibili


def leggi_storico_messaggi_visibili(get_messaggi: Callable[[], GestioneMessaggi] | None = None) -> list[Messaggio]:
    return messaggi_visibili(leggi_storico_messaggi(get_messaggi))
