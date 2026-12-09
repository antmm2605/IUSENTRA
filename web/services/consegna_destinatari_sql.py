"""Snapshot SQL dei destinatari e identità stabili della consegna."""
from copy import copy
import hashlib
import json


def identita_destinazione(tenant, fascicolo, presidio, fatto_id):
    parts = [str(value or "").strip() for value in (tenant, fascicolo, presidio, fatto_id)]
    if not all(parts):
        raise ValueError("Identità della destinazione incompleta.")
    raw = json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return "archivio-" + hashlib.sha256(raw).hexdigest()[:32]


def snapshot_destinatario(gestore, presidio, *, fascicolo_id=None):
    """Copia isolata, aggiornata dal proprietario SQL senza mutare cache di altri chiamanti."""
    from pct.calendar_sql_records import appointment_from_row, deadline_from_row

    database = getattr(gestore, "_studio_db", None)
    if database is None or not getattr(gestore, "_sql_only", False):
        raise RuntimeError("Consegna sospesa: il destinatario SQL deve essere preparato.")
    fresco = copy(gestore)
    if presidio == "agenda":
        from pct.agenda_sql_writer import encode_model
        rows = database.fetchall_readonly("SELECT * FROM appuntamenti")
        decode, attribute = appointment_from_row, "_appuntamenti"
    elif presidio == "scadenziario":
        from pct.scadenziario_sql_writer import encode_model
        rows = database.fetchall_readonly(
            "SELECT * FROM scadenze WHERE id_fascicolo=?" if fascicolo_id else "SELECT * FROM scadenze",
            (str(fascicolo_id),) if fascicolo_id else (),
        )
        decode, attribute = deadline_from_row, "_scadenze"
    else:
        raise ValueError("Destinatario non riconosciuto.")
    originals = {}
    models = {}
    for row in rows:
        payload = dict(row)
        value = decode(payload)
        originals[value.id], models[value.id] = payload, value
    setattr(fresco, attribute, models)
    fresco._sql_rows = originals
    fresco._sql_models = {key: encode_model(value) for key, value in models.items()}
    return fresco
