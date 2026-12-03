"""
pct/cal_token.py — Gestione token segreto per subscription WebCal.

Il token è un UUID casuale (secrets.token_urlsafe) che funge da
"chiave" nell'URL del feed iCal:

    /cal/<token>/agenda.ics
    /cal/<token>/scadenze.ics
    /cal/<token>/completo.ics

Rigenerare il token revoca tutti i link precedentemente condivisi.
"""
from __future__ import annotations

import json
import os
import secrets
from hashlib import sha256
from datetime import datetime
from pathlib import Path

from pct.prima_nota_transition import prima_nota_source_lock


def _path(token_dir: str) -> Path:
    return Path(token_dir) / "cal_token.json"


def revisione_token(token_dir: str) -> str:
    """Identifica la versione del file senza inizializzare il token."""
    try:
        return sha256(_path(token_dir).read_bytes()).hexdigest()
    except FileNotFoundError:
        return "assente"


def get_token(token_dir: str) -> dict:
    """Restituisce il token esistente; ne crea uno nuovo se assente."""
    p = _path(token_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    with prima_nota_source_lock(p):
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (FileNotFoundError, UnicodeDecodeError, json.JSONDecodeError):
            return _genera(token_dir)


def rigenera_token(token_dir: str, *, revisione_attesa: str | None = None) -> dict | None:
    """Genera un nuovo token (revoca il precedente)."""
    p = _path(token_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    with prima_nota_source_lock(p):
        if revisione_attesa is not None and revisione_token(token_dir) != revisione_attesa:
            return None
        return _genera(token_dir)


def _genera(token_dir: str) -> dict:
    data = {
        "token": secrets.token_urlsafe(32),
        "creato_il": datetime.now().isoformat(),
    }
    p = _path(token_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data
