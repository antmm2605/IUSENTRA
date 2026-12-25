"""PEC della cancelleria nel fascicolo React (25/12/2026).

Le PEC di cancelleria lette dalla casella dello studio (``pct/email_client.aggiorna_comunicazioni_cancelleria_da_email``,
``pct/polling_depositi.poll_cancelleria_pec``) e le comunicazioni del portale diventano attività
``COMUNICAZIONE_CANCELLERIA``. La cronologia del fascicolo le esclude perché hanno una sezione propria: qui si
preparano per il pannello «Comunicazioni», con data, oggetto, mittente e testo leggibile.

Le ricevute legate a un deposito (``id_deposito_pct``) restano nella riga del loro deposito.
Base normativa: art. 136 c.p.c. e art. 45 disp. att. c.p.c. (comunicazioni di cancelleria);
art. 16 D.L. 179/2012 (comunicazioni e notificazioni per via telematica).
"""

from __future__ import annotations

import html
import re
from datetime import date, datetime
from typing import Any

TIPO = "COMUNICAZIONE_CANCELLERIA"
_DATA_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_BLOCCHI_INVISIBILI = re.compile(r"<(script|style|head)\b[^>]*>.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
_MARCATORE = re.compile(r"<[^>]+>")
_PREFISSO_PEC = re.compile(r"^\s*PEC\s*:\s*", re.IGNORECASE)


def _testo(valore: Any) -> str:
    return str(valore if valore is not None else "").strip()


def _tipo(att: Any) -> str:
    tipo = getattr(att, "tipo", "")
    return _testo(getattr(tipo, "value", tipo)).upper()


def _data_italiana(valore: Any) -> str:
    if isinstance(valore, (date, datetime)):
        return valore.strftime("%d/%m/%Y")
    trovata = _DATA_ISO.match(_testo(valore))
    return f"{trovata.group(3)}/{trovata.group(2)}/{trovata.group(1)}" if trovata else _testo(valore)


def testo_da_html(contenuto: str) -> str:
    """Il testo visibile di un messaggio HTML: niente marcatori, script o stili; spazi uniti."""
    senza_blocchi = _BLOCCHI_INVISIBILI.sub(" ", contenuto or "")
    return re.sub(r"\s+", " ", html.unescape(_MARCATORE.sub(" ", senza_blocchi))).strip()


def _messaggio(att: Any) -> dict[str, str]:
    testo = _testo(getattr(att, "email_testo", "")) or testo_da_html(_testo(getattr(att, "email_html", "")))
    oggetto = _testo(getattr(att, "email_oggetto", "")) or _PREFISSO_PEC.sub("", _testo(getattr(att, "titolo", "")))
    con_dati_pec = bool(testo or _testo(getattr(att, "email_mittente", "")))
    return {
        "id": _testo(getattr(att, "id", "")),
        "date": _data_italiana(getattr(att, "data", "")),
        "subject": oggetto,
        "sender": _testo(getattr(att, "email_mittente", "")),
        "text": testo,
        "description": "" if con_dati_pec else _testo(getattr(att, "descrizione", "")),
        "uid": _testo(getattr(att, "email_uid_imap", "")),
    }


def messaggi_cancelleria(fascicolo: Any) -> list[dict[str, str]]:
    """Le comunicazioni di cancelleria del fascicolo, dalla più recente."""
    attivita = [
        att for att in (getattr(fascicolo, "attivita", None) or [])
        if _tipo(att) == TIPO and not _testo(getattr(att, "id_deposito_pct", ""))
    ]
    attivita.sort(key=lambda att: (_testo(getattr(att, "data", "")), _testo(getattr(att, "creato_il", ""))), reverse=True)
    return [_messaggio(att) for att in attivita]
