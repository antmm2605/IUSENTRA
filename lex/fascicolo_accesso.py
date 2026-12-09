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


_PIU_RECENTE = re.compile(
    r"^(?:il |l |la )?(?:(?:fascicolo|pratica|causa) )?(?:piu recente|piu nuov[oa]|ultim[oa](?: (?:fascicolo|pratica|causa))?"
    r"(?: (?:aperto|aperta|creato|creata|inserito|inserita|arrivato|arrivata))?|(?:aperto|aperta|creato|creata) per ultim[oa])"
    r"(?: (?:fascicolo|pratica|causa))?(?: (?:dello|del|in) studio| (?:aperto|aperta|creato|creata))?$")


def e_il_piu_recente(chiave: str) -> bool:
    """Il riferimento indica il fascicolo più recente invece di un titolo, un numero o un RG."""
    return bool(chiave) and _PIU_RECENTE.fullmatch(" ".join(str(chiave).split())) is not None


_CHIEDE_PIU_RECENTE = re.compile(r"\b(?:fascicol\w*|pratic\w*|caus\w*)\b[^.?]{0,20}\b(?:piu recente|piu nuov[oa]|"
                                 r"aperto per ultimo|aperta per ultima|creato per ultimo)\b|\bultim[oa] "
                                 r"(?:fascicolo|pratica|causa)\b")


def chiede_il_piu_recente(domanda: str) -> bool:
    """La domanda chiede il fascicolo più recente («cerca il fascicolo più recente dello studio»)."""
    from pct.template_atti_lex_service import normalize_text

    t = normalize_text(domanda or "")
    return _CHIEDE_PIU_RECENTE.search(t) is not None or e_il_piu_recente(t)


def piu_recenti(fascicoli: list[Any]) -> list[Any]:
    """Fascicoli dal più recente: data di apertura, poi data di inserimento nel software."""
    return sorted(fascicoli, key=lambda f: (str(getattr(f, "data_apertura", "") or "")[:10],
                                            str(getattr(f, "creato_il", "") or "")), reverse=True)


def fascicoli_per_riferimento(
    gestore: Any, riferimento: str, fascicolo_id: str = "", *, visibilita: Callable[[Any], bool] | None = None,
) -> list[Any]:
    """Restituisce solo corrispondenze esatte e visibili nello studio corrente."""
    from pct.template_atti_lex_service import fascicolo_nominato_corrisponde, normalize_text
    from web.services.clienti_visibilita import cliente_visibile

    chiave = normalize_text(riferimento)
    id_esplicito = re.fullmatch(r"id\s+([a-z0-9_-]+)", riferimento.strip(), re.I)
    if e_il_piu_recente(chiave):
        # «Il fascicolo più recente», «l'ultimo fascicolo»: quello aperto per ultimo fra i visibili (collaudo 07/12).
        visibili = [voce for voce in gestore.tutti()
                    if (visibilita(voce) if visibilita is not None
                        else not voce.id_cliente or cliente_visibile(voce.id_cliente))]
        return piu_recenti(visibili)[:1]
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
