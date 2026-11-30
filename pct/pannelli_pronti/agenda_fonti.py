"""Invalidazione puntuale delle fonti Agenda, nella transazione del writer nativo.

Le voci storiche possono riferirsi alla pratica per RG o cliente. Riusa il
matcher della Lettura, senza associare o modificare il dato giuridico.
Nessuna scansione o scrittura viene aggiunta alle richieste di consultazione.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from types import SimpleNamespace

TABELLA = "pannelli_revisioni_scritture"
TECNICI = frozenset({"modificato_il", "external_last_sync"})


def _modello(value):
    return value.to_dict() if value is not None else {}


def _fascicoli(conn):
    from pct.agenda_del_fascicolo import chiavi_fascicolo, ruoli_dei_fascicoli
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(fascicoli)")}
    if "id" not in columns:
        return [], frozenset()
    fields = ("id", "numero", "numero_rg", "anno_rg", "id_cliente")
    selected = [field if field in columns else "'' AS " + field for field in fields]
    rows = conn.execute("SELECT " + ",".join(selected) + " FROM fascicoli").fetchall()
    cases = [SimpleNamespace(**(dict(row) if hasattr(row, "keys") else dict(zip(fields, row, strict=True)))) for row in rows]
    return [(case.id, chiavi_fascicolo(case)) for case in cases], ruoli_dei_fascicoli(cases)


@contextmanager
def scrittura_agenda(conn, *, prima, dopo):
    """Il fallback SQL resta attivo per writer precedenti o scritture esterne.

    Il writer nativo sospende quel solo fallback nella propria transazione e
    invalida i fascicoli trovati dallo stesso matcher usato dalla Lettura.
    Un errore non lascia un marcatore attivo né una scrittura parziale.
    """
    if not isinstance(conn, sqlite3.Connection) or not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (TABELLA,)).fetchone():
        yield
        return
    if conn.isolation_level is None and not conn.in_transaction:
        yield  # chiamante fuori dal contratto transazionale: resta il fallback SQL conservativo
        return
    before, after = _modello(prima), _modello(dopo)
    semantic = lambda data: {key: value for key, value in data.items() if key not in TECNICI}
    inferred = set()
    direct = {str(data.get("id_fascicolo") or "") for data in (before, after)} - {""}
    if semantic(before) != semantic(after) and any(data and not data.get("id_fascicolo") for data in (before, after)):
        from pct.agenda_del_fascicolo import appuntamento_del_fascicolo
        cases, roles = _fascicoli(conn)
        for data in (before, after):
            if not data or data.get("id_fascicolo"):
                continue
            appointment = SimpleNamespace(**data)
            inferred.update(fid for fid, keys in cases if appuntamento_del_fascicolo(
                appointment, keys, ruoli_dello_studio=roles))
    previous = conn.execute(f"SELECT 1 FROM {TABELLA} WHERE dominio='agenda'").fetchone()
    if not previous:
        conn.execute(f"INSERT INTO {TABELLA}(dominio) VALUES ('agenda')")
    try:
        yield
        for fid in sorted(inferred - direct):
            conn.execute("INSERT INTO pannelli_revisioni(fascicolo_id,revisione) VALUES (?,1) "
                         "ON CONFLICT(fascicolo_id) DO UPDATE SET revisione=revisione+1", (fid,))
    finally:
        if not previous:
            conn.execute(f"DELETE FROM {TABELLA} WHERE dominio='agenda'")
