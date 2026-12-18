"""Date di attività nel fuso dello studio, senza modificare lo storico."""
from datetime import datetime
from zoneinfo import ZoneInfo

ROME = ZoneInfo("Europe/Rome")


def estremi(attivita, oggi=None):
    oggi = oggi or datetime.now(ROME).date()
    ultima = futura = None
    for row in attivita:
        try:
            when = datetime.fromisoformat(str(row.data))
            if when.tzinfo:
                when = when.astimezone(ROME).replace(tzinfo=None)
        except (ValueError, OverflowError):
            continue
        if when.date() <= oggi:
            if ultima is None or when > ultima[0]:
                ultima = when, row
        elif futura is None or when < futura[0]:
            futura = when, row
    return ultima, futura
