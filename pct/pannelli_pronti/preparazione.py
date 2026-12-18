"""Preparazione governata dei contatori di revisione: backup verificato, trigger, conferma.

Si esegue fuori dalle richieste (rilascio, ``scripts/pannelli_pronti_prepara.py``). Il backup verificato si fa
solo quando il piano dei trigger cambia (prima installazione, tabella nuova, versione nuova); a piano invariato
non si scrive nulla.
"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Iterable

from pct.pannelli_pronti import revisioni


def tieni_ultimo_backup(destinazione: Path, percorso: str, firma_corrente: str) -> list[str]:
    """Rimuove i soli backup dei piani precedenti della stessa fonte, dopo il commit."""
    destinazione = Path(destinazione)
    nome = f"{Path(percorso).stem}-{firma_corrente[:16]}"
    corrente = destinazione / nome
    if (destinazione.is_symlink() or corrente.is_symlink()
            or (corrente / "manifest.json").is_symlink() or not (corrente / "manifest.json").is_file()):
        return []
    manifest = json.loads((corrente / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("source") != str(Path(percorso).resolve()) or manifest.get("postgres") is not False:
        raise RuntimeError("Fonte del backup dei contatori non riscontrata: retention sospesa.")
    tolte = []
    verificato = False
    for voce in destinazione.iterdir():
        if (voce.name == nome or voce.is_symlink() or not voce.is_dir()
                or not re.fullmatch(re.escape(Path(percorso).stem) + r"-[0-9a-f]{16}", voce.name)):
            continue
        precedente = voce / "manifest.json"
        if not precedente.is_file() or precedente.is_symlink():
            continue
        prova = json.loads(precedente.read_text(encoding="utf-8"))
        if prova.get("source") != manifest["source"] or prova.get("postgres") is not False:
            continue
        if not verificato:
            from deploy.hetzner.backup_structured import _sha256

            snapshot = corrente / "studio.db"
            if (snapshot.is_symlink() or snapshot.stat().st_size != manifest["backup"]["backup_bytes"]
                    or _sha256(snapshot) != manifest["backup"]["sha256"]):
                raise RuntimeError("Backup corrente dei contatori non riscontrato: retention sospesa.")
            verificato = True
        shutil.rmtree(voce)
        tolte.append(voce.name)
    return tolte


def _apri(percorso: str) -> sqlite3.Connection:
    conn = sqlite3.connect(percorso, timeout=60, isolation_level=None)
    conn.execute("PRAGMA busy_timeout=60000")
    return conn


def da_preparare(
    percorso: str, tabelle_senza_fascicolo: Iterable[str] = (), *, sole_tabelle_condivise: bool = False,
) -> bool:
    conn = sqlite3.connect(f"file:{percorso}?mode=ro", uri=True, timeout=30)
    try:
        piano = revisioni.piano_trigger(conn, tabelle_senza_fascicolo, sole_tabelle_condivise=sole_tabelle_condivise)
        firma = revisioni.firma_piano(piano)
        return revisioni.stato_piano(conn) != firma
    finally:
        conn.close()


def prepara_database(percorso: str, *, tabelle_senza_fascicolo: Iterable[str] = (), backup_dir: str | Path | None,
                     applica: bool, sole_tabelle_condivise: bool = False) -> dict[str, object]:
    """Serializza backup, installazione e retention per lo stesso database."""
    from pct.sync import FileLock

    if applica and Path(percorso).is_file():
        with FileLock(str(Path(percorso).resolve()) + ".pannelli-pronti"):
            return _prepara_database(percorso, tabelle_senza_fascicolo=tabelle_senza_fascicolo,
                                     backup_dir=backup_dir, applica=True, sole_tabelle_condivise=sole_tabelle_condivise)
    return _prepara_database(percorso, tabelle_senza_fascicolo=tabelle_senza_fascicolo,
                             backup_dir=backup_dir, applica=applica, sole_tabelle_condivise=sole_tabelle_condivise)


def _prepara_database(percorso: str, *, tabelle_senza_fascicolo: Iterable[str], backup_dir: str | Path | None,
                      applica: bool, sole_tabelle_condivise: bool) -> dict[str, object]:
    tabelle = tuple(tabelle_senza_fascicolo)
    if not Path(percorso).is_file():
        return {"database": percorso, "presente": False, "cambiato": False}
    if not da_preparare(percorso, tabelle, sole_tabelle_condivise=sole_tabelle_condivise):
        tolti = []
        if applica and backup_dir is not None:
            conn = sqlite3.connect(f"file:{percorso}?mode=ro", uri=True, timeout=30)
            try:
                firma = revisioni.stato_piano(conn)
            finally:
                conn.close()
            tolti = tieni_ultimo_backup(Path(backup_dir), percorso, firma)
        return {"database": percorso, "presente": True, "cambiato": False, "backup_tolti": tolti}
    if not applica:
        return {"database": percorso, "presente": True, "cambiato": False, "da_preparare": True}
    if backup_dir is None:
        raise ValueError("Serve una cartella di backup persistente per preparare i contatori.")
    from scripts.query_index_backup import verified_backup

    conn = _apri(percorso)
    try:
        firma = revisioni.firma_piano(revisioni.piano_trigger(conn, tabelle, sole_tabelle_condivise=sole_tabelle_condivise))
        # Un backup per piano: a ogni nuovo piano una copia nuova (il manifest esistente vale solo per il suo piano).
        verified_backup(SimpleNamespace(conn=conn, db_path=percorso, backend_kind="sqlite"),
                        Path(backup_dir) / f"{Path(percorso).stem}-{firma[:16]}")
        conn.execute("BEGIN IMMEDIATE")
        try:
            esito = revisioni.installa(conn, tabelle, sole_tabelle_condivise=sole_tabelle_condivise)
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()
    tolti = tieni_ultimo_backup(Path(backup_dir), percorso, firma)
    return {"database": percorso, "presente": True, **esito, "backup_tolti": tolti}
