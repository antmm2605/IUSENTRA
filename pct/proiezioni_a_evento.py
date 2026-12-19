"""Proiezioni a evento: la consegna parte quando un archivio cambia, non a vuoto ogni tre secondi.

Misura del 19/12/2026 sull'8080: i due giri delle proiezioni (elenco dei fascicoli, ricevute) partivano 300 volte
ciascuno in 15 minuti e ognuno apriva il contesto di ogni studio e i suoi archivi anche quando non c'era nulla da
consegnare (circa 0,3 s di lavoro per giro, il 18% di un processore, tutto il giorno).

Gli eventi delle proiezioni nascono dai trigger SQL degli archivi dello studio, scritti dal processo web: il
processo delle pianificazioni non riceve un segnale. Ma ogni scrittura cambia il file dell'archivio SQLite (o il suo
``-wal``). La sentinella ricorda dimensione e data di modifica degli archivi letti dall'ultimo giro completo e
pulito: se nulla è cambiato il giro costa poche ``stat`` e non apre niente. Così la modifica dell'avvocato compare
nell'elenco entro tre secondi come prima, e a studio fermo il lavoro è quasi nullo.

Il giro completo si fa comunque:

* quando un archivio osservato è cambiato;
* quando l'ultimo giro ha consegnato qualcosa o ha lasciato consegne da recuperare;
* ogni ``IUSENTRA_PROIEZIONI_CONTROLLO_COMPLETO_SECONDI`` (predefinito 60): consegne rimandate, cambio del giorno,
  studi nuovi;
* sempre, se un archivio non è un file SQLite osservabile (PostgreSQL): lì resta il giro di prima.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any, Callable

_GIRO = threading.local()
NON_OSSERVABILE = None


def osserva(percorso: Any) -> None:
    """Chiamata dalle consegne: dichiara l'archivio letto in questo giro (``None`` = archivio non osservabile)."""
    raccolti = getattr(_GIRO, "raccolti", None)
    if raccolti is None:
        return
    raccolti.add(Path(str(percorso)) if percorso else NON_OSSERVABILE)


def _impronta(percorsi: frozenset[Path]) -> tuple[tuple[str, int, int], ...]:
    righe = []
    for percorso in sorted(percorsi):
        for file in (percorso, Path(str(percorso) + "-wal")):
            try:
                stato = os.stat(file)
                righe.append((str(file), stato.st_mtime_ns, stato.st_size))
            except OSError:
                righe.append((str(file), 0, -1))
    return tuple(righe)


def controllo_completo_secondi() -> float:
    try:
        return max(3.0, float(os.getenv("IUSENTRA_PROIEZIONI_CONTROLLO_COMPLETO_SECONDI") or 60))
    except ValueError:
        return 60.0


class Sentinella:
    """Decide se il giro di una proiezione ha qualcosa da fare."""

    def __init__(self, nome: str, *, orologio: Callable[[], float] = time.monotonic) -> None:
        self.nome = nome
        self._orologio = orologio
        self._percorsi: frozenset[Path] | None = None  # None = nessun giro pulito ancora, o archivi non osservabili
        self._impronta: tuple[tuple[str, int, int], ...] = ()
        self._ultimo_completo = 0.0
        self.giri_completi = 0
        self.giri_saltati = 0

    def serve_il_giro(self) -> bool:
        if self._percorsi is None:
            return True
        if self._orologio() - self._ultimo_completo >= controllo_completo_secondi():
            return True
        return _impronta(self._percorsi) != self._impronta

    def esegui(self, consegna: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        """Esegue ``consegna`` solo se serve; l'esito ha ``skipped`` quando gli archivi sono fermi."""
        if not self.serve_il_giro():
            self.giri_saltati += 1
            return {"ok": True, "skipped": True, "reason": "archivi_invariati", "delivered": 0, "failed": 0}
        raccolti: set[Path | None] = set()
        _GIRO.raccolti = raccolti
        try:
            # Prima del giro si fotografano gli archivi già noti: una scrittura arrivata durante il giro cambia
            # l'impronta e fa ripartire il giro successivo.
            prima = _impronta(self._percorsi) if self._percorsi else ()
            esito = consegna()
        except Exception:
            self._percorsi = None
            raise
        finally:
            _GIRO.raccolti = None
        self.giri_completi += 1
        self._ultimo_completo = self._orologio()
        pulito = not int(esito.get("delivered") or 0) and not int(esito.get("failed") or 0)
        if not pulito or NON_OSSERVABILE in raccolti or not raccolti:
            self._percorsi = None
            return esito
        percorsi = frozenset(p for p in raccolti if p is not None)
        # L'impronta valida è quella di prima del giro: se un archivio è cambiato durante il giro (anche per la
        # consegna stessa) il giro successivo riparte. Un insieme di archivi nuovo si conferma al giro successivo.
        self._impronta = prima if percorsi == self._percorsi else ()
        self._percorsi = percorsi
        return esito
