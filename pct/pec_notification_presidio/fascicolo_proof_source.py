"""Accesso in sola lettura al fascicolo del proprietario effettivo della pipeline."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from flask import has_app_context, has_request_context


class FonteNotificaNonDisponibile(RuntimeError):
    def __init__(self, codice: str):
        self.codice = codice
        super().__init__(codice)


@contextmanager
def fascicolo_sql(audit, fascicolo_id: str):
    """Nessun mirror, percorso dedotto, schema creato o fallback da PostgreSQL."""
    path = str(getattr(audit, "fascicoli_db_path", "") or "")
    if not path or not fascicolo_id:
        raise FonteNotificaNonDisponibile("proprietario_fascicolo_assente")
    if has_app_context():
        if not has_request_context():
            raise FonteNotificaNonDisponibile("contesto_studio_assente")
        from web.services.notification_presidia_runtime import _tenant_id
        from web.services.studio_readonly import request_studio_reader
        from web.services.tenant_paths import tenant_data_path

        if str(audit.tenant_id) != _tenant_id():
            raise FonteNotificaNonDisponibile("tenant_prova_non_corrente")
        authoritative = tenant_data_path("FASCICOLI_DB", require_tenant=True)
        if not authoritative or Path(path).resolve() != Path(authoritative).resolve():
            raise FonteNotificaNonDisponibile("proprietario_fascicolo_non_corrente")
        with request_studio_reader(authoritative) as backend:
            rows = backend.fetchall_readonly("SELECT * FROM fascicoli WHERE id=?", (fascicolo_id,))
            yield backend.conn, dict(rows[0]) if rows else None
        return
    # Consumatori autonomi: il costruttore deve fornire esplicitamente il DB.
    # Un anchor JSON non autorizza a cercare studio.db nelle cartelle superiori.
    direct = Path(path)
    if direct.suffix.lower() not in {".db", ".sqlite", ".sqlite3"} or not direct.is_file():
        raise FonteNotificaNonDisponibile("proprietario_sql_non_risolto")
    conn = sqlite3.connect(direct.resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    try:
        row = conn.execute("SELECT * FROM fascicoli WHERE id=?", (fascicolo_id,)).fetchone()
        yield conn, dict(row) if row else None
    finally:
        conn.close()


def contenuti_fascicolo(row):
    if row is None:
        return [], []
    result = []
    for column in ("documenti_json", "attivita_json"):
        raw = row.get(column)
        value = raw if isinstance(raw, list) else json.loads(raw or "[]")
        if not isinstance(value, list):
            raise ValueError("Catalogo delle prove di notifica non valido")
        result.append(value)
    return tuple(result)
