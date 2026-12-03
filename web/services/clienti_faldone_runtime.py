"""Lettura e aggiornamento delle note nel faldone del cliente."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from pct.cache import save
from pct.ora_italiana import oggi_roma
from pct.sync import FileLock
from web.services.tenant_paths import tenant_data_path


class NoteFaldoneConcorrenti(ValueError):
    """Le note sono cambiate dopo la lettura."""


def percorso_note_faldone() -> str:
    return tenant_data_path("NOTE_FALDONE_DB", require_tenant=True)


def _carica(percorso: Path) -> dict[str, Any]:
    try:
        archivio = json.loads(percorso.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(archivio, dict):
        raise ValueError("Archivio note del faldone illeggibile.")
    return archivio


def _note_cliente(archivio: dict[str, Any], id_cliente: str) -> dict[str, Any]:
    note = archivio.get(id_cliente, {})
    if not isinstance(note, dict):
        raise ValueError("Note del faldone cliente illeggibili.")
    return note


def carica_note_faldone(note_db_path: str, id_cliente: str) -> dict[str, Any]:
    return _note_cliente(_carica(Path(note_db_path)), id_cliente)


def revisione_note_faldone(note: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(note, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def aggiorna_nota_faldone(
    note_db_path: str, id_cliente: str, sezione: str, testo: str, utente: str, *, revisione: str | None = None,
) -> None:
    if not isinstance(sezione, str) or not sezione.strip() or sezione.startswith("_") or not isinstance(testo, str):
        raise ValueError("Indica una sezione valida e il testo della nota.")
    percorso = Path(note_db_path).resolve()
    with FileLock(str(percorso)):
        archivio = _carica(percorso)
        note = _note_cliente(archivio, id_cliente)
        if revisione is not None and revisione_note_faldone(note) != revisione:
            raise NoteFaldoneConcorrenti("Le note del faldone sono cambiate. Riapri la proposta.")
        archivio[id_cliente] = {
            **note, sezione: testo, "_modificato_il": oggi_roma().isoformat(), "_modificato_da": utente,
        }
        save(percorso, archivio)
