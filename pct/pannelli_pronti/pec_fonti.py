"""Trigger PEC circoscritti ai collegamenti e alle candidature native.

Una PEC ancora da classificare resta nel presidio dello studio. Il linker
pubblica i fascicoli candidati: solo allora quei presìdi hanno una nuova fonte.
Conserva le corrispondenze precedenti quando una relazione viene cambiata.
"""
from __future__ import annotations


def piano_pec(conn, tabella):
    from .revisioni import _COLONNE_TECNICHE_PEC, _colonne, _nome_sicuro
    columns = _colonne(conn, tabella)
    message_columns = _colonne(conn, "pec_messages")
    link_columns = _colonne(conn, "pec_fascicolo_links")
    event_columns = _colonne(conn, "pec_legal_events")
    order = "created_at DESC,rowid DESC" if "created_at" in link_columns else "rowid DESC"

    def candidates(expression):
        value = "COALESCE(json_extract(j.value,'$.id'),json_extract(j.value,'$.fascicolo_id'))"
        return (f"SELECT CASE WHEN j.type='text' THEN j.value WHEN j.type='object' THEN {value} END AS fid "
                f"FROM json_each(CASE WHEN json_valid({expression}) THEN "
                f"CASE WHEN json_type({expression})='array' THEN {expression} ELSE '[]' END ELSE '[]' END) j")

    def ids(row, *, previous=False):
        parts = []
        for field in ("fascicolo_id", "linked_fascicolo_id"):
            if field in columns:
                parts.append(f"SELECT {row}.{field} AS fid")
        if tabella == "pec_messages":
            message = f"{row}.id"
        elif "message_id" in columns:
            message = f"{row}.message_id"
        elif "legal_event_id" in columns and {"id", "message_id"} <= event_columns:
            message = f"(SELECT message_id FROM pec_legal_events WHERE id={row}.legal_event_id)"
        else:
            message = ""
        if tabella == "pec_fascicolo_links" and "candidates_json" in columns:
            parts.append(candidates(f"{row}.candidates_json"))
        if message and {"id", "linked_fascicolo_id"} <= message_columns:
            parts.append(f"SELECT linked_fascicolo_id AS fid FROM pec_messages WHERE id={message}")
        if message and {"message_id", "candidates_json"} <= link_columns:
            exclusion = f" AND id<>{row}.id" if previous and "id" in link_columns else ""
            expression = f"(SELECT candidates_json FROM pec_fascicolo_links WHERE message_id={message}{exclusion} ORDER BY {order} LIMIT 1)"
            parts.append(candidates(expression))
        return parts

    monitored = sorted(columns - _COLONNE_TECNICHE_PEC)
    variation = " OR ".join(f"NEW.{_nome_sicuro(c)} IS NOT OLD.{c}" for c in monitored)
    plan = {}
    for suffix, action in (("ti", "INSERT"), ("tu", "UPDATE"), ("td", "DELETE")):
        sources = []
        if action != "DELETE":
            sources.extend(ids("NEW", previous=tabella == "pec_fascicolo_links" and action == "INSERT"))
        if action != "INSERT":
            sources.extend(ids("OLD"))
        if not sources:
            continue
        condition = f" WHEN {variation}" if action == "UPDATE" and variation else ""
        if tabella == "pec_fascicolo_links" and action == "INSERT" and {"id", "message_id"} <= columns:
            semantic = sorted(columns - {"id", "message_id", "created_at", "updated_at", "parsed_version_id"})
            if semantic:
                previous = f" FROM pec_fascicolo_links WHERE message_id=NEW.message_id AND id<>NEW.id ORDER BY {order} LIMIT 1"
                changed = " OR ".join(f"NEW.{field} IS NOT (SELECT {field}{previous})" for field in semantic)
                condition = f" WHEN NOT EXISTS(SELECT 1{previous}) OR ({changed})"
        name = f"pannelli_rev_{_nome_sicuro(tabella)}_{suffix}"
        selected = " UNION ALL ".join(sources)
        body = ("INSERT INTO pannelli_revisioni(fascicolo_id,revisione) "
                f"SELECT DISTINCT TRIM(CAST(fid AS TEXT)),1 FROM ({selected}) "
                "WHERE fid IS NOT NULL AND TRIM(CAST(fid AS TEXT))<>'' "
                "ON CONFLICT(fascicolo_id) DO UPDATE SET revisione=revisione+1;")
        plan[name] = f"CREATE TRIGGER {name} AFTER {action} ON {tabella}{condition} BEGIN {body} END"
    return plan
