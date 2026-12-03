"""Archivio delle posizioni di recupero crediti, per studio (file JSON accanto alla configurazione)."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable

from pct.recupero_crediti.modello import Posizione



class ArchivioRecupero:
    def __init__(self, percorso: str | Path):
        self.percorso = Path(percorso)
        self._contesto = threading.local()

    @classmethod
    def accanto_a(cls, percorso_config: str | Path) -> "ArchivioRecupero":
        return cls(Path(percorso_config).with_name("recupero_crediti.json"))

    def _leggi(self) -> dict[str, dict]:
        try:
            dati = json.loads(self.percorso.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return dati.get("posizioni", {}) if isinstance(dati, dict) else {}

    def _scrivi(self, posizioni: dict[str, dict]) -> None:
        self.percorso.parent.mkdir(parents=True, exist_ok=True)
        fd, temporaneo = tempfile.mkstemp(prefix=".recupero.", dir=str(self.percorso.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as uscita:
                json.dump({"versione": 1, "posizioni": posizioni}, uscita, ensure_ascii=False, indent=1)
            os.replace(temporaneo, self.percorso)
        except BaseException:
            Path(temporaneo).unlink(missing_ok=True)
            raise

    def tutte(self) -> list[Posizione]:
        return sorted((Posizione.from_dict(v) for v in self._leggi().values()), key=lambda p: (p.lotto, p.debitore.casefold()))

    def get(self, pid: str) -> Posizione | None:
        dati = self._leggi().get(str(pid))
        return Posizione.from_dict(dati) if dati else None

    @contextmanager
    def operazione(self):
        from pct.sync import FileLock

        if getattr(self._contesto, "bloccato", False):
            yield
            return
        with FileLock(str(self.percorso.resolve())):
            self._contesto.bloccato = True
            try:
                yield
            finally:
                self._contesto.bloccato = False

    def salva(self, posizioni: Iterable[Posizione]) -> None:
        with self.operazione():
            tutte = self._leggi()
            for p in posizioni:
                tutte[p.id] = {k: v for k, v in p.to_dict().items() if k not in {"capitale", "stato_etichetta"}}
            self._scrivi(tutte)


__all__ = ["ArchivioRecupero"]
