"""Periodi civili usati dalle richieste di consultazione dello studio."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

_DATA = r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}"
PERIODO = re.compile(
    rf"(?:^|\s)(?:(?:di\s+)?(oggi|domani|ieri|questa settimana|la prossima settimana)"
    rf"|(?:del|il|per il)\s+({_DATA})|dal\s+({_DATA})\s+al\s+({_DATA}))$",
    re.I,
)
LIMITI_DATE = rf"(?:dal\s+(?:{_DATA})(?:\s+al\s+(?:{_DATA}))?|(?:fino\s+)?al\s+(?:{_DATA}))"


_LIMITE_PERIODO = re.compile(rf"(?:^|\s)(dal|(?:fino\s+)?al)\s+({_DATA})$", re.I)


def _data_civile(valore: str) -> date:
    return datetime.strptime(valore, "%d/%m/%Y").date() if "/" in valore else date.fromisoformat(valore)


def leggi_periodo(periodo: re.Match[str], oggi: date) -> tuple[date, date]:
    relativo, giorno, da, a = periodo.groups()
    if relativo:
        lunedi = oggi - timedelta(days=oggi.weekday())
        inizio, fine = {
            "oggi": (oggi, oggi),
            "ieri": (oggi - timedelta(days=1), oggi - timedelta(days=1)),
            "domani": (oggi + timedelta(days=1), oggi + timedelta(days=1)),
            "questa settimana": (lunedi, lunedi + timedelta(days=6)),
            "la prossima settimana": (lunedi + timedelta(days=7), lunedi + timedelta(days=13)),
        }[relativo.lower()]
    else:
        inizio, fine = (_data_civile(d) for d in (giorno or da, giorno or a))
    return inizio, fine



def estrai_periodo_con_limiti(testo: str, oggi: date) -> tuple[int, date | None, date | None] | None:
    if periodo := PERIODO.search(testo):
        inizio, fine = leggi_periodo(periodo, oggi)
        return periodo.start(), inizio, fine
    if limite := _LIMITE_PERIODO.search(testo):
        valore = _data_civile(limite[2])
        if limite[1].casefold() == "dal":
            return limite.start(), valore, None
        return limite.start(), None, valore
    return None
