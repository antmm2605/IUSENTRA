"""Bridge JSON reale per la superficie React Timesheet."""

from __future__ import annotations


from datetime import date
from typing import Any, Callable

from pct.formatting import format_euro_it
from pct.economic_pipeline import build_timesheet_billing_summary
from pct.timesheet import StatoTimesheet
from web.services.ui_localization import format_date, parse_temporal_value


# Provenienza della voce in italiano: le chiavi tecniche non arrivano all'avvocato.
ORIGIN_LABELS = {
    "manuale-ui": "Inserimento manuale",
    "timer-topbar": "Timer della barra in alto",
    "tracking_passivo": "Rilevazione automatica del tempo",
    "timesheet": "Timesheet",
}


def _origin_label(value: Any) -> str:
    origine = _safe_text(value)
    if not origine:
        return ""
    return ORIGIN_LABELS.get(origine, origine.replace("_", " ").replace("-", " ").capitalize())


STATUS_LABELS = {
    StatoTimesheet.APERTO.value: "Aperta",
    StatoTimesheet.VALIDATO.value: "Validata",
    StatoTimesheet.FATTURATO.value: "Fatturata",
    StatoTimesheet.ANNULLATO.value: "Annullata",
}

STATUS_TONES = {
    StatoTimesheet.APERTO.value: "warning",
    StatoTimesheet.VALIDATO.value: "success",
    StatoTimesheet.FATTURATO.value: "primary",
    StatoTimesheet.ANNULLATO.value: "neutral",
}


def _safe_text(value: Any, fallback: str = "") -> str:
    text = str(value or "").strip()
    return text or fallback


def _enum_value(value: Any) -> str:
    return str(getattr(value, "value", value) or "").strip()


def _money(value: Any) -> str:
    return format_euro_it(value)


def _hours_label(minutes: Any) -> str:
    total = int(minutes or 0)
    hours, mins = divmod(total, 60)
    if hours and mins:
        return f"{hours} h {mins} min"
    if hours:
        return f"{hours} h"
    return f"{mins} min"


def _date_in_range(value: Any, start: str, end: str) -> bool:
    parsed = parse_temporal_value(value)
    if not parsed:
        return not start and not end
    if start:
        start_parsed = parse_temporal_value(start)
        if start_parsed and parsed.date_value < start_parsed.date_value:
            return False
    if end:
        end_parsed = parse_temporal_value(end)
        if end_parsed and parsed.date_value > end_parsed.date_value:
            return False
    return True


def _cliente_label(cliente: Any | None, fallback: str = "") -> str:
    return _safe_text(getattr(cliente, "nome_completo", ""), fallback)


def _fascicolo_label(fascicolo: Any | None, fallback: str = "") -> str:
    if not fascicolo:
        return fallback
    numero = _safe_text(getattr(fascicolo, "numero", ""))
    titolo = _safe_text(getattr(fascicolo, "titolo", ""))
    return " - ".join(part for part in [numero, titolo] if part) or fallback


def _options_clienti(clienti_manager: Any) -> list[dict[str, str]]:
    try:
        clienti = clienti_manager.tutti(stato=None)
    except TypeError:
        clienti = clienti_manager.tutti()
    return [
        {
            "id": _safe_text(getattr(cliente, "id", "")),
            "label": _cliente_label(cliente, "Cliente senza nome"),
            "href": f"/clienti/{getattr(cliente, 'id', '')}",
        }
        for cliente in clienti
        if _safe_text(getattr(cliente, "id", ""))
    ]


def _options_fascicoli(fascicoli_manager: Any) -> list[dict[str, str]]:
    try:
        fascicoli = fascicoli_manager.tutti(stato=None)
    except TypeError:
        fascicoli = fascicoli_manager.tutti()
    return [
        {
            "id": _safe_text(getattr(fascicolo, "id", "")),
            "label": _fascicolo_label(fascicolo, "Fascicolo senza titolo"),
            "idCliente": _safe_text(getattr(fascicolo, "id_cliente", "")),
            "href": f"/fascicoli/{getattr(fascicolo, 'id', '')}",
        }
        for fascicolo in fascicoli
        if _safe_text(getattr(fascicolo, "id", ""))
    ]


def _entry_payload(entry: Any, clienti_by_id: dict[str, Any], fascicoli_by_id: dict[str, Any]) -> dict[str, Any]:
    entry_id = _safe_text(getattr(entry, "id", ""))
    id_cliente = _safe_text(getattr(entry, "id_cliente", ""))
    id_fascicolo = _safe_text(getattr(entry, "id_fascicolo", ""))
    cliente = clienti_by_id.get(id_cliente)
    fascicolo = fascicoli_by_id.get(id_fascicolo)
    status = _enum_value(getattr(entry, "stato", StatoTimesheet.APERTO.value)) or StatoTimesheet.APERTO.value
    data = _safe_text(getattr(entry, "data_attivita", ""))
    minuti = int(getattr(entry, "minuti", 0) or 0)
    valore_unitario = float(getattr(entry, "valore_unitario", 0.0) or 0.0)
    valore_totale = float(getattr(entry, "valore_totale", 0.0) or 0.0)
    dati_json = getattr(entry, "dati_json", {}) if isinstance(getattr(entry, "dati_json", {}), dict) else {}
    return {
        "id": entry_id,
        "revision": str(getattr(entry, "revisione", "")),
        "date": data,
        "dateLabel": format_date(data),
        "description": _safe_text(getattr(entry, "descrizione", ""), "Attivita senza descrizione"),
        "idCliente": id_cliente,
        "clientName": _cliente_label(cliente, "Cliente non collegato" if not id_cliente else id_cliente),
        "clientHref": f"/clienti/{id_cliente}" if id_cliente else "",
        "idFascicolo": id_fascicolo,
        "fascicoloLabel": _fascicolo_label(fascicolo, "Fascicolo non collegato" if not id_fascicolo else id_fascicolo),
        "fascicoloHref": f"/fascicoli/{id_fascicolo}" if id_fascicolo else "",
        "user": _safe_text(getattr(entry, "username", "") or getattr(entry, "id_utente", ""), "Operatore"),
        "minutes": minuti,
        "hours": float(getattr(entry, "ore", 0.0) or round(minuti / 60.0, 2)),
        "hoursLabel": _hours_label(minuti),
        "hourlyRate": valore_unitario,
        "hourlyRateLabel": _money(valore_unitario),
        "totalValue": valore_totale,
        "totalValueLabel": _money(valore_totale),
        "billable": bool(getattr(entry, "fatturabile", False)),
        "billableLabel": "Fatturabile" if getattr(entry, "fatturabile", False) else "Interna",
        "status": status,
        "statusLabel": STATUS_LABELS.get(status, status),
        "statusTone": STATUS_TONES.get(status, "neutral"),
        "origin": _origin_label(getattr(entry, "origine", "")),
        "notes": _safe_text(getattr(entry, "note", "")),
        "context": _safe_text(dati_json.get("contesto", "")),
        "stateAction": f"/timesheet/{entry_id}/stato",
        "eligibleForInvoice": bool(getattr(entry, "fatturabile", False)) and status == StatoTimesheet.VALIDATO.value,
    }


def _filter_entries(entries: list[Any], filters: dict[str, str]) -> list[Any]:
    query = filters["q"].lower()
    filtered: list[Any] = []
    for entry in entries:
        if filters["id_cliente"] and _safe_text(getattr(entry, "id_cliente", "")) != filters["id_cliente"]:
            continue
        if filters["id_fascicolo"] and _safe_text(getattr(entry, "id_fascicolo", "")) != filters["id_fascicolo"]:
            continue
        if filters["stato"] and _enum_value(getattr(entry, "stato", "")) != filters["stato"]:
            continue
        billable_filter = filters.get("fatturabile", "")
        if billable_filter in {"0", "1"} and bool(getattr(entry, "fatturabile", False)) != (billable_filter == "1"):
            continue
        if filters["utente"]:
            user = _safe_text(getattr(entry, "username", "") or getattr(entry, "id_utente", ""))
            if user != filters["utente"]:
                continue
        if not _date_in_range(getattr(entry, "data_attivita", ""), filters["data_da"], filters["data_a"]):
            continue
        if query:
            haystack = " ".join(
                [
                    _safe_text(getattr(entry, "descrizione", "")),
                    _safe_text(getattr(entry, "note", "")),
                    _safe_text(getattr(entry, "origine", "")),
                    _safe_text(getattr(entry, "username", "")),
                    _safe_text(getattr(entry, "id_cliente", "")),
                    _safe_text(getattr(entry, "id_fascicolo", "")),
                ]
            ).lower()
            if query not in haystack:
                continue
        filtered.append(entry)
    return filtered


def tracking_proposals_payload(
    timesheet: Any,
    fascicoli_by_id: dict[str, Any],
    fascicoli_manager: Any,
    current_user: Any = None,
    *,
    proposta_id: str = "",
    filtro_fascicolo: str = "",
    tutte: bool = False,
) -> list[dict[str, Any]]:
    """Coda delle proposte del time tracking passivo nel perimetro del profilo."""

    from pathlib import Path
    from pct.time_tracking_passivo import GestioneTrackingPassivo
    from web.services.timesheet_accesso import proposta_tracking_visibile

    database = getattr(timesheet, "_studio_db", None)
    if database is None:
        raise RuntimeError("Repository SQL delle proposte Timesheet non disponibile.")
    if not getattr(current_user, "id", None):
        raise PermissionError("Utente delle proposte Timesheet non identificato.")
    base = Path(str(getattr(timesheet, "db_path", "./timesheet/entries.json")))
    tracking = GestioneTrackingPassivo(db_path=str(base.parent / "tracking_passivo.json"), studio_db=database)
    bozze = []
    if proposta_id:
        proposta = tracking.get(proposta_id)
        if proposta and proposta["stato"] == "BOZZA":
            bozze = [proposta]
    else:
        offset = 0
        while True:
            batch = tracking.bozze(fascicolo_id=filtro_fascicolo, limit=50, offset=offset)
            bozze.extend(batch)
            if len(batch) < 50 or not tutte:
                break
            offset += len(batch)
    rows: list[dict[str, Any]] = []
    visibilita: dict[str, bool] = {}
    for proposta in bozze:
        fascicolo_id = _safe_text(proposta.get("fascicolo_id"))
        if fascicolo_id not in visibilita:
            visibilita[fascicolo_id] = proposta_tracking_visibile(fascicolo_id, lambda: fascicoli_manager)
        if not visibilita[fascicolo_id]:
            continue
        fascicolo = fascicoli_by_id.get(fascicolo_id)
        if fascicolo is None and fascicolo_id:
            try:
                fascicolo = fascicoli_manager.get(fascicolo_id)
            except Exception:
                fascicolo = None
        rows.append(
            {
                "id": _safe_text(proposta.get("id")),
                "fascicoloId": fascicolo_id,
                "fascicoloLabel": _safe_text(
                    getattr(fascicolo, "titolo", "") or getattr(fascicolo, "numero", "") or fascicolo_id
                ),
                "username": _safe_text(proposta.get("username")),
                "data": _safe_text(proposta.get("inizio"))[:10],
                "oraInizio": _safe_text(proposta.get("inizio"))[11:16],
                "oraFine": _safe_text(proposta.get("fine"))[11:16],
                "minuti": int(proposta.get("minuti") or 0),
                "eventi": int(proposta.get("eventi") or 0),
                "descrizione": _safe_text(proposta.get("descrizione")),
                "confirmHref": f"/timesheet/proposte/{proposta.get('id')}/conferma",
                "dismissHref": f"/timesheet/proposte/{proposta.get('id')}/scarta",
            }
        )
    return rows


def _ordina_voci(entries: list[Any], criterio: str) -> None:
    if criterio == "tempo":
        entries.sort(key=lambda entry: int(getattr(entry, "minuti", 0) or 0), reverse=True)
    elif criterio == "valore":
        entries.sort(key=lambda entry: float(getattr(entry, "valore_totale", 0) or 0), reverse=True)


def build_react_timesheet_payload(
    *,
    get_timesheet: Callable[[], Any],
    get_clienti: Callable[[], Any],
    get_fascicoli: Callable[[], Any],
    query: dict[str, Any] | None = None,
    current_user: Any = None,
) -> dict[str, Any]:
    params = query or {}
    filters = {
        "id_cliente": _safe_text(params.get("id_cliente")),
        "id_fascicolo": _safe_text(params.get("id_fascicolo")),
        "stato": _safe_text(params.get("stato")),
        "utente": _safe_text(params.get("utente")),
        "q": _safe_text(params.get("q") or params.get("ricerca")),
        "data_da": _safe_text(params.get("data_da") or params.get("dal")),
        "data_a": _safe_text(params.get("data_a") or params.get("al")),
        "fatturabile": _safe_text(params.get("fatturabile")) if _safe_text(params.get("fatturabile")) in {"0", "1"} else "",
        "ordina": _safe_text(params.get("ordina")) if _safe_text(params.get("ordina")) in {"tempo", "valore"} else "",
    }
    timesheet = get_timesheet()
    clienti_manager = get_clienti()
    fascicoli_manager = get_fascicoli()
    id_voce = _safe_text(params.get("id_voce"))
    id_voci = _safe_text(params.get("id_voci")) if params.get("lex_parcella") else ""
    if id_voce or id_voci:
        ids = [id_voce] if id_voce else list(dict.fromkeys(id_voci.split(",")))
        all_entries = [voce for fid in ids[:100] if fid and (voce := timesheet.get(fid)) is not None]
    else:
        all_entries = list(timesheet.tutte())
    if id_voce or id_voci or params.get("lex_parcella"):
        from web.services.timesheet_accesso import voce_timesheet_visibile

        all_entries = [voce for voce in all_entries if voce_timesheet_visibile(voce, get_fascicoli)]
    entries = _filter_entries(all_entries, filters)
    _ordina_voci(entries, filters["ordina"])

    clienti_options = _options_clienti(clienti_manager)
    fascicoli_options = _options_fascicoli(fascicoli_manager)
    clienti_by_id = {item["id"]: clienti_manager.get(item["id"]) for item in clienti_options}
    fascicoli_by_id = {item["id"]: fascicoli_manager.get(item["id"]) for item in fascicoli_options}
    users = sorted(
        {
            _safe_text(getattr(entry, "username", "") or getattr(entry, "id_utente", ""))
            for entry in all_entries
            if _safe_text(getattr(entry, "username", "") or getattr(entry, "id_utente", ""))
        }
    )
    billing_summary = build_timesheet_billing_summary(entries)
    revisione_parcella = ""
    if params.get("lex_parcella"):
        from web.services.timesheet_accesso import revisione_voci_parcella

        eleggibili = set(billing_summary["entry_ids"])
        revisione_parcella = revisione_voci_parcella([voce for voce in entries if voce.id in eleggibili])
    stats = timesheet.statistiche(entries)
    return {
        "source": "repository_reali",
        "generatedAt": date.today().isoformat(),
        "contracts": {
            "mock_fallback": False,
            "writes": "operational_routes",
            "route_owner": "react_shell",
        },
        "filters": filters,
        "summary": {
            "totalEntries": int(stats.get("totale_voci") or 0),
            "totalMinutes": int(stats.get("totale_minuti") or 0),
            "totalHours": float(stats.get("totale_ore") or 0.0),
            "totalHoursLabel": _hours_label(stats.get("totale_minuti") or 0),
            "totalValue": float(stats.get("valore_totale") or 0.0),
            "totalValueLabel": _money(stats.get("valore_totale") or 0.0),
            "open": int(stats.get("aperte") or 0),
            "validated": int(stats.get("validate") or 0),
            "invoiced": int(stats.get("fatturate") or 0),
            "billable": int(stats.get("fatturabili") or 0),
            "notBillable": int(stats.get("non_fatturabili") or 0),
        },
        "entries": [_entry_payload(entry, clienti_by_id, fascicoli_by_id) for entry in entries],
        "trackingProposals": tracking_proposals_payload(
            timesheet, fascicoli_by_id, fascicoli_manager, current_user,
            proposta_id=_safe_text(params.get("id_proposta")),
        ),
        "options": {
            "clients": clienti_options,
            "matters": fascicoli_options,
            "statuses": [
                {
                    "value": status.value,
                    "label": STATUS_LABELS.get(status.value, status.value),
                    "tone": STATUS_TONES.get(status.value, "neutral"),
                }
                for status in StatoTimesheet
            ],
            "users": [{"value": user, "label": user} for user in users],
        },
        "billing": {
            "revision": revisione_parcella,
            "ready": bool(billing_summary.get("ready")),
            "issues": list(billing_summary.get("issues") or []),
            "count": int(billing_summary.get("count") or 0),
            "hours": float(billing_summary.get("ore_totali") or 0.0),
            "hoursLabel": _hours_label(round(float(billing_summary.get("ore_totali") or 0.0) * 60)),
            "value": float(billing_summary.get("valore_totale") or 0.0),
            "valueLabel": _money(billing_summary.get("valore_totale") or 0.0),
            "entryIds": list(billing_summary.get("entry_ids") or []),
            "idCliente": _safe_text(billing_summary.get("id_cliente")),
            "idFascicolo": _safe_text(billing_summary.get("id_fascicolo")),
            "nextAction": _safe_text(billing_summary.get("next_action")),
            "action": "/timesheet/genera-parcella",
        },
        "actions": {
            "create": "/timesheet/nuovo",
            "billing": "/fatturazione/",
            "statistics": "/statistiche/?view=produttivita",
            "agenda": "/agenda",
            "clients": "/clienti",
            "matters": "/fascicoli",
            "lex": "#lex",
        },
        "emptyStates": {
            "noEntries": not all_entries,
            "noFilteredEntries": bool(all_entries) and not entries,
            "noValidableEntries": not any(_enum_value(getattr(entry, "stato", "")) == StatoTimesheet.APERTO.value for entry in entries),
            "noBillableEntries": not billing_summary.get("ready"),
        },
    }
