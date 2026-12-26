"""Memoria del pianificatore: dopo i lavori quella già liberata torna al sistema.

Misura del 26/12/2026: in produzione il processo ``pct.scheduler_worker`` occupava 10,7 GB dopo 34 ore (6,4 in memoria e
4,2 nello swap), con lo swap del server esaurito; appena riavviato ne usa 0,2. Ogni corsia lavora in un thread proprio e
la libreria C dà a ogni thread un'area di memoria separata: ciò che un lavoro libera resta nella sua area e non torna al
sistema. ``malloc_trim`` lo restituisce. Il registro dice quali lavori erano finiti quando la memoria è cresciuta, così
una crescita vera (dati tenuti da una cache) si distingue da quella trattenuta.
"""
from __future__ import annotations

import ctypes
import gc
import logging
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

STATO_PROCESSO = Path("/proc/self/status")
#: Al più una restituzione al minuto: la raccolta dei dati non più usati tiene fermi gli altri thread per un attimo.
INTERVALLO_SECONDI = 60.0
#: Sotto questa variazione non si scrive nulla nel registro.
SOGLIA_REGISTRO = 100 * 1024 * 1024
NON_LAVORI = frozenset({"battito_scheduler"})


def memoria_propria(stato: Path = STATO_PROCESSO) -> int:
    """Byte di memoria del processo non legati a file: in uso e finiti nello swap."""
    totale = 0
    for riga in stato.read_text(encoding="utf-8").splitlines():
        if riga.startswith(("RssAnon:", "VmSwap:")):
            totale += int(riga.split()[1]) * 1024
    return totale


def restituisci_al_sistema() -> None:
    """Raccoglie i dati non più usati e restituisce la memoria libera; dove la libreria C non lo prevede non fa nulla."""
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        return


class SorveglianteMemoria:
    """Ascoltatore dei lavori conclusi: restituisce la memoria e annota le variazioni importanti."""

    def __init__(self) -> None:
        self._blocco = threading.Lock()
        self._ultima = time.monotonic()
        self._finiti: list[str] = []
        try:
            self._base = memoria_propria()
        except (OSError, ValueError, IndexError):
            self._base = 0

    def lavoro_finito(self, evento: Any) -> None:
        lavoro = str(getattr(evento, "job_id", "") or "")
        if lavoro in NON_LAVORI:
            return
        with self._blocco:
            if lavoro not in self._finiti:
                self._finiti.append(lavoro)
            adesso = time.monotonic()
            if adesso - self._ultima < INTERVALLO_SECONDI:
                return
            self._ultima = adesso
            finiti, self._finiti = self._finiti, []
            try:
                self._restituisci(finiti)
            except Exception as errore:  # la sorveglianza non deve mai fermare i lavori
                logger.warning("[scheduler] Memoria non misurata: %s", type(errore).__name__)

    def _restituisci(self, finiti: list[str]) -> None:
        prima = memoria_propria()
        restituisci_al_sistema()
        dopo = memoria_propria()
        if prima - dopo >= SOGLIA_REGISTRO or abs(dopo - self._base) >= SOGLIA_REGISTRO:
            logger.info("[scheduler] Memoria: %d MB, restituiti %d MB, variazione %+d MB dopo %s", _mb(dopo),
                        _mb(prima - dopo), _mb(dopo - self._base), ", ".join(finiti))
            self._base = dopo


def _mb(byte: int) -> int:
    return round(byte / (1024 * 1024))


def installa(scheduler: Any) -> SorveglianteMemoria:
    """Collega la sorveglianza della memoria ai lavori conclusi, riusciti o no."""
    from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED

    sorvegliante = SorveglianteMemoria()
    scheduler.add_listener(sorvegliante.lavoro_finito, EVENT_JOB_EXECUTED | EVENT_JOB_ERROR)
    return sorvegliante
