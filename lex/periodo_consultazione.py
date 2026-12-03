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
        inizio, fine = (
            datetime.strptime(d, "%d/%m/%Y").date() if "/" in d else date.fromisoformat(d)
            for d in (giorno or da, giorno or a)
        )
    return inizio, fine
