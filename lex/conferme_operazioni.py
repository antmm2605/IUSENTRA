"""Conferme temporanee delle operazioni esplicite di Lex."""
from __future__ import annotations

import json
import re
from pathlib import Path

TTL = 900


def percorso_conferma(ambito: str, nonce: str) -> Path:
    from web.services.registro_letture_runtime import percorso_registro

    return Path(percorso_registro()).resolve().parent / f"conferme_{ambito}" / nonce


def crea_conferma(ambito: str, nonce: str, proposta: dict) -> None:
    percorso = percorso_conferma(ambito, nonce)
    percorso.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    for precedente in percorso.parent.iterdir():
        if not re.fullmatch(r"[a-f0-9]{24}", precedente.name):
            continue
        try:
            if proposta["creato"] - precedente.stat().st_mtime > TTL:
                precedente.unlink(missing_ok=True)
        except FileNotFoundError:
            continue
    percorso.touch(mode=0o600, exist_ok=False)
    percorso.write_text(json.dumps(proposta), encoding="utf-8")
