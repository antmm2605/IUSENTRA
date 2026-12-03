"""Accesso di Lex al fascicolo indicato nella richiesta: solo se l'utente può vederlo.

Il ``fascicolo_id`` arriva dal client e non prova nulla. Prima che Lex legga fatti, termini o documenti del
fascicolo si applica la regola dello studio (``web/services/clienti_visibilita.cliente_visibile``, la stessa di
``mediazione_fascicolo_routes``): il fascicolo è visibile se non ha cliente, oppure se il suo cliente è visibile
all'utente (permesso ``clienti.leggi`` o cartella condivisa). Fail-closed: un errore nega l'accesso.

Base: art. 32 GDPR e art. 2-quaterdecies D.Lgs. 196/2003 (accesso limitato alle persone autorizzate),
art. 13 L. 247/2012 (segreto professionale).
"""
from __future__ import annotations

import logging
import re
from typing import Any, Callable

_log = logging.getLogger(__name__)

NEGATO = ("**Fascicolo non accessibile**\n- Il fascicolo indicato non è visibile con il tuo profilo (cliente non "
          "condiviso o fascicolo inesistente): non leggo né riporto alcun suo dato. Chiedi al titolare dello studio "
          "la condivisione della cartella del cliente.")


def _carica_fascicolo(fascicolo_id: str) -> Any:
    from web.helpers import get_fascicoli

    return get_fascicoli().get(fascicolo_id)


def _cliente_visibile(id_cliente: str) -> bool:
    from web.services.clienti_visibilita import cliente_visibile

    return cliente_visibile(id_cliente)


def fascicolo_accessibile(fascicolo_id: Any, *, carica: Callable[[str], Any] | None = None,
                          visibile: Callable[[str], bool] | None = None) -> str:
    """L'identificativo se l'utente corrente può vedere il fascicolo, altrimenti stringa vuota."""
    fid = " ".join(str(fascicolo_id or "").split())
    if not fid:
        return ""
    try:
        fascicolo = (carica or _carica_fascicolo)(fid)
        if fascicolo is None:
            return ""
        id_cliente = str(getattr(fascicolo, "id_cliente", "") or "")
        if id_cliente and not (visibile or _cliente_visibile)(id_cliente):
            return ""
        return fid
    except Exception:
        _log.exception("Lex: controllo di accesso al fascicolo non riuscito, accesso negato")
        return ""


def fascicoli_per_riferimento(
    gestore: Any, riferimento: str, fascicolo_id: str = "", *, visibilita: Callable[[Any], bool] | None = None,
) -> list[Any]:
    """Restituisce solo corrispondenze esatte e visibili nello studio corrente."""
    from pct.template_atti_lex_service import fascicolo_nominato_corrisponde, normalize_text
    from web.services.clienti_visibilita import cliente_visibile

    chiave = normalize_text(riferimento)
    id_esplicito = re.fullmatch(r"id\s+([a-z0-9_-]+)", riferimento.strip(), re.I)
    if id_esplicito:
        richiesto = id_esplicito[1].casefold()
        candidati = [voce for voce in gestore.tutti(archiviati=True) if str(voce.id).casefold() == richiesto]
    elif chiave.startswith(("rg ", "r g ")):
        candidati = [
            voce for voce in gestore.tutti(archiviati=True) if fascicolo_nominato_corrisponde(voce, chiave)
        ]
    elif chiave:
        candidati = [
            voce for voce in gestore.tutti(archiviati=True)
            if chiave in {normalize_text(v) for v in (voce.id, voce.numero, voce.titolo, voce.rg_completo)}
        ]
    else:
        voce = gestore.get(fascicolo_id) if fascicolo_id else None
        candidati = [voce] if voce else []
    if visibilita is not None:
        return [voce for voce in candidati if visibilita(voce)]
    return [voce for voce in candidati if not voce.id_cliente or cliente_visibile(voce.id_cliente)]


def agenda_visibile_del_fascicolo(fascicolo: Any, utente: Any) -> list[Any] | None:
    """Appuntamenti utilizzabili nei riepiloghi, se l'Agenda è accessibile."""
    if not utente.ha_permesso("agenda.leggi"):
        return None

    from flask import current_app
    from web.helpers import get_agenda
    from web.services.react_fascicoli_bridge import _agenda_for_fascicolo, _enum_value

    try:
        runtime = current_app.extensions.get("core_runtime") or {}
        candidati = runtime.get("get_agenda_candidati_fascicolo")
        risultati = []
        visibilita_clienti = {}
        for voce in _agenda_for_fascicolo(get_agenda, fascicolo, candidati=candidati):
            if _enum_value(getattr(voce, "stato", "")).upper() == "ANNULLATO":
                continue
            cliente = str(getattr(voce, "id_cliente", "") or "")
            if cliente and cliente != fascicolo.id_cliente:
                if cliente not in visibilita_clienti:
                    visibilita_clienti[cliente] = _cliente_visibile(cliente)
                if not visibilita_clienti[cliente]:
                    continue
            risultati.append(voce)
        return risultati
    except Exception:
        _log.exception("Agenda non disponibile per il riepilogo del fascicolo in Lex")
        return None
