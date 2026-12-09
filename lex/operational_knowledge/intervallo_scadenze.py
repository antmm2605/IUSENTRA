"""Intervallo di giorni chiesto dall'avvocato per scadenze e agenda.

«Quali scadenze ho nei prossimi 15 giorni?», «questa settimana», «oggi»,
«entro il 22/12/2026», «questo mese»: il periodo si ricava solo dalle parole
della domanda e dal giorno civile di Roma (il chiamante passa ``today`` già
calcolato in Europe/Rome). Senza indicazioni si usano i prossimi 14 giorni.

Nessun termine già passato entra in un intervallo futuro: l'inizio non è mai
prima di oggi, salvo che la domanda chieda espressamente i termini scaduti.
Base: art. 155 c.p.c. (computo dei termini a giorni) per il calcolo dei giorni
di calendario; l'elenco è una consultazione, non un calcolo di termine.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta

from lex.risposte_certe import analizza_date_domanda

GIORNI_PREDEFINITI = 14

_NUMERI = {
    "un": 1, "uno": 1, "una": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "sei": 6,
    "sette": 7, "otto": 8, "nove": 9, "dieci": 10, "undici": 11, "dodici": 12,
    "quindici": 15, "venti": 20, "trenta": 30, "sessanta": 60, "novanta": 90,
}


@dataclass(frozen=True)
class IntervalloScadenze:
    inizio: date
    fine: date
    etichetta: str
    scadute: bool = False

    def contiene(self, valore: str) -> bool:
        giorno = str(valore or "")[:10]
        if len(giorno) != 10:
            return False
        return self.inizio.isoformat() <= giorno <= self.fine.isoformat()


def _it(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def _numero(token: str) -> int | None:
    token = token.strip().casefold()
    if token.isdigit():
        return int(token)
    return _NUMERI.get(token)


def intervallo_dalla_domanda(domanda: str, *, today: date) -> IntervalloScadenze:
    testo = " ".join(str(domanda or "").casefold().replace("’", "'").split())

    if re.search(r"\b(?:scadut[eio]|già passat[eio]|gia passat[eio]|non rispettat[eio]|in ritardo)\b", testo):
        inizio = today - timedelta(days=365)
        fine = today - timedelta(days=1)
        return IntervalloScadenze(inizio, fine, f"termini aperti già scaduti fino al {_it(fine)}", scadute=True)

    m = re.search(r"\bprossim[ie]\s+(\d{1,3}|[a-z]+)\s+(giorni|gg|settimane|mesi)\b", testo)
    if m and (n := _numero(m.group(1))):
        unita = m.group(2)
        giorni = n * 7 if unita == "settimane" else n * 30 if unita == "mesi" else n
        fine = today + timedelta(days=giorni)
        return IntervalloScadenze(today, fine, f"prossimi {giorni} giorni, dal {_it(today)} al {_it(fine)}")
    m = re.search(r"\b(?:entro|nei|fra|tra)\s+(\d{1,3}|[a-z]+)\s+(giorni|gg)\b", testo)
    if m and (n := _numero(m.group(1))):
        fine = today + timedelta(days=n)
        return IntervalloScadenze(today, fine, f"prossimi {n} giorni, dal {_it(today)} al {_it(fine)}")

    if re.search(r"\b(?:oggi|odiern[ae])\b", testo) and not re.search(r"\b(?:da oggi|dal)\b", testo):
        return IntervalloScadenze(today, today, f"oggi, {_it(today)}")
    if re.search(r"\bdopodomani\b", testo):
        giorno = today + timedelta(days=2)
        return IntervalloScadenze(giorno, giorno, f"dopodomani, {_it(giorno)}")
    if re.search(r"\bdomani\b", testo):
        giorno = today + timedelta(days=1)
        return IntervalloScadenze(giorno, giorno, f"domani, {_it(giorno)}")

    if re.search(r"\b(?:prossima settimana|settimana prossima)\b", testo):
        inizio = today - timedelta(days=today.weekday()) + timedelta(days=7)
        fine = inizio + timedelta(days=6)
        return IntervalloScadenze(inizio, fine, f"settimana prossima, dal {_it(inizio)} al {_it(fine)}")
    if re.search(r"\b(?:questa settimana|settimana corrente|in settimana|entro (?:la|fine) settimana)\b", testo):
        fine = today - timedelta(days=today.weekday()) + timedelta(days=6)
        return IntervalloScadenze(today, fine, f"questa settimana, dal {_it(today)} al {_it(fine)}")
    if re.search(r"\b(?:prossimo mese|mese prossimo)\b", testo):
        anno, mese = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
        inizio = date(anno, mese, 1)
        fine = date(anno, mese, calendar.monthrange(anno, mese)[1])
        return IntervalloScadenze(inizio, fine, f"mese prossimo, dal {_it(inizio)} al {_it(fine)}")
    if re.search(r"\b(?:questo mese|mese corrente|entro (?:il )?fine mese|entro la fine del mese)\b", testo):
        fine = date(today.year, today.month, calendar.monthrange(today.year, today.month)[1])
        return IntervalloScadenze(today, fine, f"questo mese, dal {_it(today)} al {_it(fine)}")

    date_trovate, _errori = analizza_date_domanda(testo)
    if re.search(r"\b(?:dal|dalla)\b", testo) and re.search(r"\b(?:al|alla)\b", testo) and len(date_trovate) == 2:
        inizio, fine = sorted(date_trovate)
        inizio = max(inizio, today)
        return IntervalloScadenze(inizio, fine, f"dal {_it(inizio)} al {_it(fine)}")
    if re.search(r"\b(?:entro|fino al|fino a)\b", testo) and len(date_trovate) == 1 and date_trovate[0] >= today:
        fine = date_trovate[0]
        return IntervalloScadenze(today, fine, f"dal {_it(today)} al {_it(fine)}")
    if len(date_trovate) == 1 and date_trovate[0] >= today:
        giorno = date_trovate[0]
        return IntervalloScadenze(giorno, giorno, f"il {_it(giorno)}")

    fine = today + timedelta(days=GIORNI_PREDEFINITI)
    return IntervalloScadenze(today, fine, f"prossimi {GIORNI_PREDEFINITI} giorni, dal {_it(today)} al {_it(fine)}")
