"""Controlli di revisione per i depositi telematici."""

import hashlib
import json
from typing import Any


class ClassificazioneDepositoAggiornata(ValueError):
    """La scelta o il documento è cambiato dopo la preparazione."""


def revisione_deposito(fid: str, dati: dict[str, Any] | list[dict[str, Any]]) -> str:
    contenuto = json.dumps([fid, dati], sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(contenuto).hexdigest()
