"""Vista di sola lettura per agenda e Lex. Gli originali restano consultabili."""
from __future__ import annotations

from copy import copy
from datetime import datetime
from pathlib import Path
import re

from flask import g, has_request_context

from pct.agenda import TipoAppuntamento
from pct.agenda_linguaggio import modalita_legale
from pct.note_127_ter.comunicazione import e_termine_note_127_ter, evento_note_127_ter
from pct.pec_operational_cleanup import is_legacy_pec_agenda_item
from web.services.pec_source_links import latest_pec_profiles, pec_profile_for_item

TITLE = "Deposito di note scritte in sostituzione dell’udienza"


def _value(row, field):
    value = getattr(row, field, "")
    return str(getattr(value, "value", value) or "").strip()


def _active(row):
    return (_value(row, "tipo") == "UDIENZA"
            and _value(row, "stato") in {"", "PROGRAMMATO", "CONFERMATO"}
            and not is_legacy_pec_agenda_item(row))


def _moment(row):
    try:
        dt = getattr(row, "data_ora_dt", None) or datetime.fromisoformat(_value(row, "data_ora"))
        return dt.replace(second=0, microsecond=0)
    except (TypeError, ValueError, AttributeError):
        return None


def _rg(text):
    match = re.fullmatch(r"(?:r\.?\s*g\.?\s*)?(\d{1,8})\s*/\s*(\d{4})", text, re.I)
    return (int(match[1]), match[2]) if match else None


def _key(row):
    when = _moment(row)
    if not when:
        return None
    case = _value(row, "id_fascicolo")
    if case:
        return when, "case", case
    ref = _rg(_value(row, "procedimento"))
    court = _value(row, "tribunale").casefold()
    client = _value(row, "id_cliente")
    return (when, "rg", ref, court, client) if ref and court and client else None


def written_hearing(row):
    title = _value(row, "titolo")
    return (modalita_legale(_value(row, "hearing_mode")) == modalita_legale("note_scritte")
            or e_termine_note_127_ter(title)
            or bool(re.search(r"\b(?:deposito|termine per) note scritte (?:ex )?art\.?\s*127[- ]ter\b", title, re.I)))


def _from_notice(row, profiles):
    profile = pec_profile_for_item(row, profiles) if profiles else {}
    if not evento_note_127_ter(profile):
        return False
    when = _moment(row)
    ref = _rg(_value(row, "procedimento"))
    if not when or not ref or ref != _rg(str(profile.get("numero_rg") or "")):
        return False
    court = _value(row, "tribunale").casefold()
    if court and profile.get("ufficio") and court != str(profile["ufficio"]).strip().casefold():
        return False
    text = str(profile.get("descrizione_evento") or "")
    times = re.findall(r"\b(\d{2}/\d{2}/\d{4})[, ]+(?:alle |ore )?(\d{1,2})[:.](\d\d)\b", text, re.I)
    return len(times) == 1 and times[0][0] == when.strftime("%d/%m/%Y") and (
        int(times[0][1]), int(times[0][2])) == (when.hour, when.minute)


def _profiles(rows):
    if not has_request_context() or not rows:
        return {}
    from web.services.tenant_paths import tenant_data_path

    tenant = (g.get("tenant_context_slug") or g.get("tenant_slug") or g.get("auth_tenant_slug")
              or getattr(g.get("tenant"), "slug", "") or "default")
    path = tenant_data_path("EMAIL_CASELLA_DB", "./email/casella.json", require_tenant=True)
    return latest_pec_profiles(rows, pec_audit_db=str(Path(path).parent / "pec_audit.sqlite"), tenant_id=tenant)


def agenda_readings(items, *, profiles=None, keep_kind=False, aliases=None):
    """Una voce per sostituzione, senza dedurre la revoca dalla sola coincidenza oraria."""
    rows = list(items)
    hearings = [row for row in rows if _active(row)]
    if not hearings:
        return rows
    if profiles is None:
        profiles = _profiles(hearings)
    written = {}
    groups = {}
    for row in hearings:
        key = _key(row) or ("single", id(row))
        groups[id(row)] = key
        if written_hearing(row) or _from_notice(row, profiles):
            if key not in written or written_hearing(row):
                written[key] = row
    if not written:
        return rows
    result = []
    emitted = set()
    for row in rows:
        key = groups.get(id(row))
        if key not in written:
            result.append(row)
            continue
        if aliases is not None and _value(row, "id"):
            aliases[_value(row, "id")] = _value(written[key], "id")
        if key in emitted:
            continue
        emitted.add(key)
        source = written[key]
        item = copy(source)
        item.titolo = TITLE
        item.luogo = "Trattazione scritta"
        item.hearing_mode = "note_scritte"
        if not keep_kind:
            item.tipo = TipoAppuntamento.SCADENZA
        for field in ("detected", "verified", "pdf_required", "url", "mode", "platform",
                      "meeting_id", "passcode", "access_info"):
            setattr(item, "remote_hearing_" + field, False if field in {"detected", "verified", "pdf_required"} else "")
        result.append(item)
    return result
