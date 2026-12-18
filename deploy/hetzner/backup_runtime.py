"""Budget e progressi del backup: nessun nome di studio, percorso o dato nei log."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import math
import signal
import sys
import time

_CURRENT = ContextVar("iusentra_backup_progress", default=None)


class BackupInterrupted(RuntimeError):
    pass


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def estimate_budget(source_bytes, technical_bytes):
    # 09/12/2026: 29,5 GB materializzati hanno superato il vecchio tetto di 290 s.
    # 32 MiB/s includono copia, verifica e hash; non si elimina alcun controllo.
    seconds = max(600, 120 + math.ceil((source_bytes + technical_bytes) / (32 * 1024 * 1024)))
    if seconds > 3600:
        raise RuntimeError("backup_cost_exceeds_one_hour_budget")
    return seconds


def configure_budget(source_bytes, technical_bytes):
    seconds = estimate_budget(source_bytes, technical_bytes)
    state = _CURRENT.get()
    if state is not None:
        state["deadline"] = min(time.monotonic() + seconds, state["started"] + 3600)
        state["budget_seconds"] = seconds
    progress("inventory", source_bytes=source_bytes, technical_bytes=technical_bytes,
             budget_seconds=seconds)


def progress(phase, *, force=True, **counts):
    state = _CURRENT.get()
    if state is None:
        return
    now = time.monotonic()
    state["phase"] = phase
    if now >= state["deadline"]:
        state["abort_code"] = "backup_budget_exhausted"
        raise BackupInterrupted("backup_budget_exhausted")
    if not force and now - state["last_report"] < 10:
        return
    state["last_report"] = now
    allowed = {key: value for key, value in counts.items()
               if isinstance(value, (int, float, bool)) and not isinstance(value, str)}
    report = {"phase": phase, "elapsed_seconds": round(now - state["started"], 3),
              "budget_seconds": state["budget_seconds"], **allowed}
    print("IUSENTRA_BACKUP_PROGRESS_JSON=" + json.dumps(report, sort_keys=True),
          file=sys.stderr, flush=True)


def checkpoint():
    state = _CURRENT.get()
    if state is not None:
        progress(state["phase"], force=False)


def sqlite_progress(status, remaining, total):
    progress("sqlite_copy", force=False, remaining_pages=remaining,
             total_pages=total, sqlite_status=status)


@contextmanager
def operation():
    started = time.monotonic()
    state = {"started": started, "deadline": started + 3600, "last_report": 0,
             "budget_seconds": 3600, "phase": "start"}
    token = _CURRENT.set(state)
    previous = {}
    def interrupted(signum, frame):
        state["abort_code"] = "backup_terminated"
        raise BackupInterrupted("backup_terminated")
    try:
        for signum in (signal.SIGTERM, signal.SIGINT):
            previous[signum] = signal.signal(signum, interrupted)
        progress("start")
        yield state
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
        _CURRENT.reset(token)
