"""Letture dello studio corrente. Nessun recupero IMAP o mutamento dello stato di lettura."""

from web.services.agenda_note_sostitutive import agenda_readings
from datetime import datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import g

from lex.fascicolo_accesso import fascicolo_accessibile
from pct.pec_operational_cleanup import is_legacy_pec_agenda_item, is_legacy_pec_deadline
from web import helpers
from web.services.agenda_accesso import appuntamento_visibile
from web.services.clienti_visibilita import cliente_visibile, clienti_condivisi_con_utente
from web.services.email_mailbox_readonly import dashboard_mailbox_reader
from web.services.tenant_paths import tenant_data_path
from web.services.topbar_operational import _deadline_date, _deadline_status

ROME = ZoneInfo("Europe/Rome")
PERMISSIONS = ("agenda.leggi", "scadenziario.leggi", "messaggi.leggi", "clienti.leggi", "fascicoli.leggi")


def allowed(permission):
    checker = getattr(g.get("utente_corrente"), "ha_permesso", None)
    return bool(callable(checker) and checker(permission))


def case_by_id(key):
    if not key or not allowed("fascicoli.leggi"):
        return None
    g.fascicoli_sql_puntuali = True
    item = helpers.get_fascicoli().get(key)
    if item and fascicolo_accessibile(key, carica=lambda _: item):
        return item
    return None


def cases(query="", client_id=""):
    if not allowed("fascicoli.leggi"):
        raise PermissionError
    g.fascicoli_sql_puntuali = True
    repo = helpers.get_fascicoli()
    if client_id:
        if not cliente_visibile(client_id):
            raise PermissionError
        items = repo.cerca(id_cliente=client_id)
    elif getattr(repo, "_studio_db", None) is not None:
        from web.services.fascicoli_list_runtime import build_fascicoli_list_request

        access = None if allowed("clienti.leggi") else clienti_condivisi_con_utente()
        result = build_fascicoli_list_request(pagina_lex=True, query=query, page_size=100, client_keys=access)
        if result["pagination"]["pages"] > 1:
            raise TooMany
        items = [repo.get(row["id"]) for row in result["items"]]
    else:
        items = repo.tutti()
    return [f for f in items if f and (not f.id_cliente or cliente_visibile(f.id_cliente))]


class TooMany(Exception):
    pass


def appointments(start, end, hearing):
    if not allowed("agenda.leggi"):
        raise PermissionError
    g.fascicoli_sql_puntuali = True
    visible = []
    for row in helpers.get_agenda().cerca(da=start, a=end):
        if row.stato in {"ANNULLATO", "RINVIATO", "COMPLETATO"} or is_legacy_pec_agenda_item(row):
            continue
        if (row.tipo == "UDIENZA") == hearing and appuntamento_visibile(row):
            visible.append(row)
    yield from agenda_readings(visible, keep_kind=True)


def deadlines(start, end, case_id, client_id):
    if not allowed("scadenziario.leggi"):
        raise PermissionError
    for item in helpers.get_scadenziario().tutte(id_fascicolo=case_id):
        day = _deadline_date(item)
        if not day or not start <= day <= end or is_legacy_pec_deadline(item):
            continue
        if _deadline_status(item, datetime.now(ROME).date()) in {"completed", "cancelled", "draft", "historical", "hearing_outcome"}:
            continue
        if item.id_fascicolo:
            case = case_by_id(item.id_fascicolo)
            if not case or (client_id and case.id_cliente != client_id):
                continue
        elif client_id:
            continue
        yield day, item


def instant(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.astimezone(ROME).replace(tzinfo=None) if dt.tzinfo else dt
    except ValueError:
        return None


def pec_ricevuta(key):
    """Una PEC ricevuta della casella dello studio, in sola lettura (permesso messaggi.leggi)."""
    if not allowed("messaggi.leggi"):
        raise PermissionError
    path = tenant_data_path("EMAIL_CASELLA_DB", "./email/casella.json", require_tenant=True)
    tenant = getattr(g.get("tenant"), "slug", "") or "single-tenant"
    with dashboard_mailbox_reader(path, expected_tenant=tenant) as reader:
        if reader is not None:
            record = reader.load(update_original=False, message_keys=[key]).get(key)
        else:
            record = json.loads(Path(path).read_text(encoding="utf-8")).get(key)
    if not record or record.get("cartella") != "INBOX" or record.get("origine") in {"INVIATA", "BOZZA"}:
        return None
    return record


def inbox():
    if not allowed("messaggi.leggi"):
        raise PermissionError
    path = tenant_data_path("EMAIL_CASELLA_DB", "./email/casella.json", require_tenant=True)
    tenant = getattr(g.get("tenant"), "slug", "") or "single-tenant"
    with dashboard_mailbox_reader(path, expected_tenant=tenant) as reader:
        if reader is not None:
            from pct.email_mailbox_repository import MailboxQueryIndexNotReady

            try:
                result = reader.query_records(direction="received", folder="INBOX", limit=100)
                rows = result["rows"]
                partial = bool(result["has_more"] or result["unknown_date_count"] or result["unknown_direction_count"])
            except MailboxQueryIndexNotReady:
                rows = [r for r in reader.riepilogo_cartella("INBOX", recenti=100)["recenti"]
                        if r.get("origine") not in {"INVIATA", "BOZZA"}]
                partial = True
        else:
            # Solo nelle installazioni JSON. Non aprire copie locali se SQL è indisponibile.
            contents = json.loads(Path(path).read_text(encoding="utf-8"))
            rows = [e for e in contents.values() if e.get("cartella") == "INBOX"
                    and e.get("origine") not in {"INVIATA", "BOZZA"}]
            partial = False
    ordered = []
    for row in rows:
        when = instant(row.get("data") or row.get("ricevuta_il"))
        if when:
            ordered.append((when, row))
        else:
            partial = True
    ordered.sort(key=lambda pair: pair[0], reverse=True)
    return ordered[:100], partial or len(ordered) > 100


def case_page(offset):
    """Advance a signed cursor through visible cases, rechecking access each turn."""
    if not allowed("fascicoli.leggi"):
        raise PermissionError
    g.fascicoli_sql_puntuali = True
    repo = helpers.get_fascicoli()
    rows = []
    if getattr(repo, "_studio_db", None) is None:
        items = [item for item in repo.tutti() if (not item.id_cliente or cliente_visibile(item.id_cliente))
                 and fascicolo_accessibile(item.id, carica=lambda _, current=item: current)]
        return items[offset:offset+3], offset+3 if len(items) > offset+3 else None
    from web.services.fascicoli_list_runtime import build_fascicoli_list_request

    access = None if allowed("clienti.leggi") else clienti_condivisi_con_utente()
    # Do not materialize an entire large practice archive for each spoken turn.
    for _ in range(4):
        page, index = divmod(offset, 100)
        payload = build_fascicoli_list_request(pagina_lex=True, query="", page=page+1,
                                              page_size=100, client_keys=access)
        for row in payload["items"][index:]:
            item = case_by_id(row["id"])
            if item and (not item.id_cliente or cliente_visibile(item.id_cliente)):
                if len(rows) == 3:
                    return rows, offset
                rows.append(item)
            offset += 1
        if page+1 >= payload["pagination"]["pages"]:
            return rows, None
        offset = (page+1)*100
    return rows, offset
