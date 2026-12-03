"""Registro persistente degli invii WhatsApp manuali e pianificati."""
from __future__ import annotations

import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from pct.sync import FileLock


def leggi_registro_whatsapp(path: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    if not isinstance(data, list):
        raise ValueError("Il registro delle notifiche non contiene un elenco valido.")
    return data


def aggiungi_al_registro_whatsapp(path: Path, voci: list[dict[str, Any]]) -> None:
    if not voci:
        return
    path = path.resolve()
    with FileLock(str(path)):
        righe = [*reversed(voci), *leggi_registro_whatsapp(path)]
        temporaneo = None
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}-", delete=False,
            ) as file:
                temporaneo = Path(file.name)
                json.dump(righe[:200], file, ensure_ascii=False, indent=2)
            temporaneo.replace(path)
        finally:
            if temporaneo is not None:
                temporaneo.unlink(missing_ok=True)
