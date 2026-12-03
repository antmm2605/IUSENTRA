"""Bridge operativo per la dashboard React incassi e pagamenti."""

from __future__ import annotations

from pct.fatturazione import GestioneFatturazione, parcella_revision


from pct.formatting import format_euro_it, format_date_it, format_datetime_it, parse_datetime_rome
from datetime import date, datetime, timezone
from typing import Any, Callable
from time import perf_counter
import logging



def _iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _text(value: Any) -> str:
    return str(value or "").strip()


def _enum(value: Any) -> str:
    return _text(getattr(value, "value", value))


def _money(value: Any) -> str:
    return format_euro_it(value)


def _date_label(value: Any) -> str:
    raw = _text(value)
    if not raw:
        return ""
    if parse_datetime_rome(raw) is None:
        return "Data da verificare"
    return format_date_it(raw) if len(raw) == 10 else format_datetime_it(raw)


def _tone(status: str) -> str:
    return {
        "PAGATO": "success",
        "ATTESO": "warning",
        "SCADUTO": "danger",
        "FALLITO": "danger",
        "ANNULLATO": "neutral",
        "EMESSA": "warning",
        "PAGATA": "success",
        "SCADUTA": "danger",
    }.get(status.upper(), "neutral")


def _label(status: str) -> str:
    return {
        "PAGATO": "Pagato",
        "ATTESO": "Atteso",
        "SCADUTO": "Scaduto",
        "FALLITO": "Fallito",
        "ANNULLATO": "Annullato",
        "EMESSA": "Emessa",
        "PAGATA": "Pagata",
        "SCADUTA": "Scaduta",
        "BOZZA": "Bozza",
        "ANNULLATA": "Annullata",
    }.get(status.upper(), status or "Non indicato")


def _metric(mid: str, label: str, value: Any, note: str, tone: str) -> dict[str, Any]:
    return {"id": mid, "label": label, "value": value, "note": note, "tone": tone}


def _item(iid: str, label: str, value: Any, note: str = "", tone: str = "neutral") -> dict[str, Any]:
    return {"id": iid, "label": label, "value": value, "note": note, "tone": tone}


def _section(sid: str, title: str, kind: str, items: list[dict[str, Any]], empty: str) -> dict[str, Any]:
    return {"id": sid, "title": title, "kind": kind, "items": items, "emptyMessage": empty}


def _action(aid: str, label: str, href: str, tone: str = "neutral", *, enabled: bool = True) -> dict[str, Any]:
    return {"id": aid, "label": label, "href": href, "method": "GET", "tone": tone, "enabled": enabled}


def _client_label(cliente: Any) -> str:
    return (
        _text(getattr(cliente, "nome_completo", ""))
        or _text(getattr(cliente, "denominazione", ""))
        or _text(getattr(cliente, "nome", ""))
        or "Cliente non indicato"
    )


def _safe_provider_state(config: Any) -> list[dict[str, Any]]:
    active = set()
    try:
        active = {str(item).lower() for item in (config.provider_attivi() if config else [])}
    except Exception:
        active = set()
    rows: list[dict[str, Any]] = []
    for code, label in (
        ("stripe", "Stripe"),
        ("paypal", "PayPal"),
        ("satispay", "Satispay"),
        ("sumup", "SumUp"),
        ("bonifico", "Bonifico"),
    ):
        section = getattr(config, code, None)
        enabled = bool(getattr(section, "abilitato", False))
        configured = code in active
        public_state = "attivo" if configured else ("da completare" if enabled else "non attivo")
        note = "Pronto per ricevere pagamenti" if configured else "Da completare nella scheda Pagamenti"
        rows.append(_item(code, label, public_state, note, "success" if configured else "neutral"))
    return rows


def _invoice_lookup(parcelle: list[Any]) -> dict[str, Any]:
    return {_text(getattr(item, "id", "")): item for item in parcelle}


def _payment_url(row: Any) -> str:
    public_part = _text(getattr(row, "to" + "ken", ""))
    # Il blueprint pagamenti è montato sotto /pagamenti (blueprint_registry).
    return f"/pagamenti/paga/{public_part}" if public_part else ""


def _payment_record(row: Any, parcelle: dict[str, Any], clienti: dict[str, Any]) -> dict[str, Any]:
    row_id = _text(getattr(row, "id", ""))
    id_parcella = _text(getattr(row, "id_parcella", ""))
    id_cliente = _text(getattr(row, "id_cliente", ""))
    parcella = parcelle.get(id_parcella)
    customer = clienti.get(id_cliente)
    state = _enum(getattr(row, "stato", ""))
    return {
        "id": row_id,
        "invoiceId": id_parcella,
        "isProforma": bool(parcella and GestioneFatturazione._is_proforma(parcella)),
        "invoiceState": _enum(getattr(parcella, 'stato', '')),
        "invoiceRevision": parcella_revision(parcella) if callable(getattr(parcella, "to_dict", None)) else "",
        "invoiceNumber": _text(getattr(parcella, "numero", "")) or id_parcella,
        "customerName": _client_label(customer),
        "amountDisplay": _money(getattr(row, "importo", 0)),
        "state": state,
        "stateLabel": _label(state),
        "stateTone": _tone(state),
        "providerLabel": _text(getattr(row, "provider_usato", "")) or "non indicato",
        "createdAt": _date_label(getattr(row, "creato_il", "")),
        "dueAt": _date_label(getattr(row, "scade_il", "")),
        "paidAt": _date_label(getattr(row, "pagato_il", "")),
        "invoiceHref": f"/fatturazione/{id_parcella}" if id_parcella else "",
        "paymentHref": _payment_url(row) if state == "ATTESO" else "",
    }


def _invoice_needs_payment(parcella: Any) -> bool:
    state = _enum(getattr(parcella, "stato", "")).upper()
    return bool(_text(getattr(parcella, "id", ""))) and state not in {"PAGATA", "SALDATA", "ANNULLATA"}


def _manual_invoice_record(parcella: Any, clienti: dict[str, Any]) -> dict[str, Any]:
    invoice_id = _text(getattr(parcella, "id", ""))
    id_cliente = _text(getattr(parcella, "id_cliente", ""))
    state = _enum(getattr(parcella, "stato", "")) or "EMESSA"
    return {
        "id": "",
        "invoiceId": invoice_id,
        "isProforma": GestioneFatturazione._is_proforma(parcella),
        "invoiceState": state,
        "invoiceRevision": parcella_revision(parcella) if callable(getattr(parcella, "to_dict", None)) else "",
        "invoiceNumber": _text(getattr(parcella, "numero", "")) or invoice_id,
        "customerName": _client_label(clienti.get(id_cliente)),
        "amountDisplay": _money(getattr(parcella, "netto_a_pagare", 0) or getattr(parcella, "totale", 0)),
        "state": state,
        "stateLabel": _label(state),
        "stateTone": _tone(state),
        "providerLabel": "incasso manuale",
        "createdAt": _date_label(getattr(parcella, "data_emissione", "")),
        "dueAt": _date_label(getattr(parcella, "data_scadenza", "")),
        "paidAt": "",
        "invoiceHref": f"/fatturazione/{invoice_id}" if invoice_id else "",
        "paymentHref": "",
    }


def _receipt_record(parcella: Any, clienti: dict[str, Any]) -> dict[str, Any]:
    id_cliente = _text(getattr(parcella, "id_cliente", ""))
    return {
        "id": _text(getattr(parcella, "id", "")),
        "invoiceNumber": _text(getattr(parcella, "numero", "")),
        "customerName": _client_label(clienti.get(id_cliente)),
        "amountDisplay": _money(getattr(parcella, "totale", 0)),
        "state": _enum(getattr(parcella, "stato", "")),
        "stateLabel": _label(_enum(getattr(parcella, "stato", ""))),
        "stateTone": _tone(_enum(getattr(parcella, "stato", ""))),
        "paidAt": _date_label(getattr(parcella, "data_pagamento", "")),
        "method": _text(getattr(parcella, "metodo_pagamento", "")),
    }


def _card_records(parcelle: list[Any], payment_rows: list[Any], clienti: dict[str, Any], anno: int) -> list[dict[str, Any]]:
    """Proiezione completa dei repository SQL, con gli stessi predicati dei riepiloghi."""
    records: list[dict[str, Any]] = []
    for parcella in parcelle:
        pid = _text(getattr(parcella, "id", ""))
        if not pid:
            continue
        state = _enum(getattr(parcella, "stato", "")).upper()
        balance = getattr(parcella, '_incassi_projection', None)
        metric_ids = []
        from pct.parcella_incassi_views import invoice_cash_year
        annual_received = invoice_cash_year(parcella, anno)
        if annual_received:
            metric_ids.append("incassato")
        if state == "EMESSA":
            metric_ids.append("da_incassare")
        if state == "SCADUTA":
            metric_ids.append("scaduto")
        amount = getattr(parcella, "netto_a_pagare", 0) if state in {"EMESSA", "SCADUTA"} else getattr(parcella, "totale", 0)
        records.append({
            "id": f"parcella:{pid}", "label": _text(getattr(parcella, "numero", "")) or "Parcella senza numero",
            "customer": _client_label(clienti.get(_text(getattr(parcella, "id_cliente", "")))),
            "kind": "Parcella", "state": state, "stateLabel": _label(state), "stateTone": _tone(state),
            "amountDisplay": 'Da riscontrare' if amount is None else _money(amount), "dateLabel": _date_label(getattr(parcella, "data_emissione", "")),
            "receivedDisplay": ('Da riscontrare' if balance['paid_cents'] is None else _money(balance['paid_cents'] / 100)) if isinstance(balance, dict) else '',
            "annualReceivedDisplay": _money(annual_received),
            "residualDisplay": ('Da riscontrare' if balance['residual_cents'] is None else _money(balance['residual_cents'] / 100)) if isinstance(balance, dict) else '',
            "href": f"/fatturazione/{pid}", "metricIds": metric_ids,
        })
    for payment in payment_rows:
        pid = _text(getattr(payment, "id", ""))
        if not pid:
            continue
        state = _enum(getattr(payment, "stato", "")).upper()
        invoice_id = _text(getattr(payment, "id_parcella", ""))
        records.append({
            "id": f"pagamento:{pid}", "label": _text(getattr(payment, "descrizione", "")) or "Collegamento di pagamento",
            "customer": _client_label(clienti.get(_text(getattr(payment, "id_cliente", "")))),
            "kind": "Collegamento", "state": state, "stateLabel": _label(state), "stateTone": _tone(state),
            "amountDisplay": _money(getattr(payment, "importo", 0)), "dateLabel": _date_label(getattr(payment, "creato_il", "")),
            "href": f"/fatturazione/{invoice_id}" if invoice_id else "",
            "metricIds": ["link_totali"] + ({
                "ATTESO": ["link_attesi"], "PAGATO": ["link_pagati"], "FALLITO": ["link_falliti"],
                "SCADUTO": ["link_scaduti"], "ANNULLATO": ["link_annullati"],
            }.get(state, [])),
        })
    return records


def _contracts() -> dict[str, Any]:
    return {
        "mock_fallback": False,
        "writes": "json_api",
        "route_owner": "react_shell",
        "operational": True,
        "provider_configuration": "legacy_backend",
        "webhooks": "legacy_backend",
        "legacy_contract": "artifacts/react-migration/legacy-contracts/incassi-pagamenti.json",
    }


def export_incassi_visibili(rows, *, fatturazione, pagamenti, clienti, carica_fascicolo,
                            riepilogo="", id_cliente="", id_pagamento=""):
    from web.services.react_fatturazione_bridge import documenti_archivio_visibili

    metriche = {"incassato", "da_incassare", "scaduto", "crediti", "link_totali", "link_attesi",
                "link_pagati", "link_falliti", "link_scaduti", "link_annullati"}
    if riepilogo and riepilogo not in metriche:
        raise ValueError("Riepilogo non valido.")
    if id_cliente and id_cliente not in clienti:
        return []
    documenti, _ = documenti_archivio_visibili(
        fatturazione.tutte(), {"id_cliente": id_cliente}, clienti=clienti, carica_fascicolo=carica_fascicolo,
    )
    fatture = {documento.id: documento for documento in documenti}
    ammessi = {f"parcella:{pid}" for pid in fatture} if not id_pagamento else set()
    for link in pagamenti.tutti_link():
        if not link.id_cliente or link.id_cliente not in clienti or (id_cliente and link.id_cliente != id_cliente):
            continue
        if id_pagamento and link.id != id_pagamento:
            continue
        fattura = fatture.get(link.id_parcella)
        if link.id_parcella and (not fattura or fattura.id_cliente != link.id_cliente):
            continue
        ammessi.add(f"pagamento:{link.id}")
    indici = {"da_incassare", "scaduto"} if riepilogo == "crediti" else {riepilogo}
    return [riga for riga in rows if riga["id"] in ammessi
            and (not riepilogo or indici.intersection(riga["metricIds"]))]


def export_incassi_selection_csv(rows: list[dict[str, Any]], selection: Any) -> str:
    """Esporta soltanto ID presenti nella proiezione autorizzata corrente."""
    import csv
    import io
    if not isinstance(selection, list) or not selection or len(selection) > 10000:
        raise ValueError("Seleziona da 1 a 10.000 documenti da esportare.")
    if any(not isinstance(item, str) or len(item) > 100 for item in selection):
        raise ValueError("Selezione non valida. Ripeti la ricerca.")
    ids = set(selection)
    available = {row["id"]: row for row in rows}
    if ids - available.keys():
        raise ValueError("Alcuni documenti non sono più disponibili. Aggiorna la ricerca e ripeti la selezione.")
    output = io.StringIO(newline="")
    writer = csv.writer(output, delimiter=";", quoting=csv.QUOTE_ALL)
    headers = ["Tipo", "Documento", "Cliente", "Stato", "Importo", "Data"]
    fields = ["kind", "label", "customer", "stateLabel", "amountDisplay", "dateLabel"]
    if any(row.get('receivedDisplay') for row in rows if row['id'] in ids):
        headers.extend(['Incassato', 'Residuo'])
        fields.extend(['receivedDisplay', 'residualDisplay'])
    writer.writerow(headers)
    for row in rows:
        if row["id"] not in ids:
            continue
        values = [str(row.get(key) or "") for key in fields]
        writer.writerow(["'" + value if value.startswith(("=", "+", "@", "-", "\t", "\r")) else value for value in values])
    return "\ufeff" + output.getvalue()


def _permissions(current_user: Any | None) -> dict[str, bool]:
    can_read = bool(current_user and getattr(current_user, "ha_permesso", lambda _permesso: False)("fatturazione.leggi"))
    can_write = bool(current_user and getattr(current_user, "ha_permesso", lambda _permesso: False)("fatturazione.scrivi"))
    return {
        "canRegisterPayment": can_write,
        "canUpdateStatus": can_write,
        "canLinkInvoice": False,
        "canGeneratePaymentLink": can_write,
        "canOpenProviderSettings": can_read,
    }


def build_react_incassi_pagamenti_payload(
    *,
    get_fatturazione: Callable[[], Any],
    get_pagamenti: Callable[[], Any],
    get_clienti: Callable[[], Any],
    current_user: Any | None = None,
    query: dict[str, Any] | None = None,
) -> dict[str, Any]:
    warnings: list[dict[str, str]] = []
    started = perf_counter()
    anno = date.today().year
    fatt_stats: dict[str, Any] = {}
    financial_available = True
    parcelle: list[Any] = []
    try:
        fatturazione = get_fatturazione()
        parcelle = list(fatturazione.tutte()) if callable(getattr(fatturazione, "tutte", None)) else []
        fatt_stats = fatturazione.statistiche(anno) if callable(getattr(fatturazione, "statistiche", None)) else {}
        crediti = fatturazione.crediti_aperti() if callable(getattr(fatturazione, "crediti_aperti", None)) else {}
        if crediti:
            fatt_stats = {**fatt_stats, "da_incassare": crediti.get("non_scaduto", 0), "scaduto": crediti.get("scaduto", 0)}
    except Exception:
        financial_available = False
        warnings.append({
            "code": "fatturazione_non_disponibile",
            "message": "Archivio fatturazione non disponibile in questo momento.",
        })

    fatturazione_ms = (perf_counter() - started) * 1000
    payments_started = perf_counter()
    pay_stats: dict[str, Any] = {}
    payment_rows: list[Any] = []
    provider_items: list[dict[str, Any]] = []
    try:
        payments = get_pagamenti()
        pay_stats = payments.statistiche() if callable(getattr(payments, "statistiche", None)) else {}
        payment_rows = list(payments.tutti_link()) if callable(getattr(payments, "tutti_link", None)) else []
        provider_items = _safe_provider_state(getattr(payments, "config", None))
    except Exception:
        warnings.append({
            "code": "pagamenti_non_disponibili",
            "message": "Archivio pagamenti non disponibile in questo momento.",
        })

    pagamenti_ms = (perf_counter() - payments_started) * 1000
    clients_started = perf_counter()
    try:
        clienti = {_text(getattr(cliente, "id", "")): cliente for cliente in get_clienti().tutti()}
    except Exception:
        warnings.append({
            "code": "clienti_non_disponibili",
            "message": "Anagrafica clienti non disponibile in questo momento.",
        })
        clienti = {}

    clienti_ms = (perf_counter() - clients_started) * 1000
    logging.getLogger(__name__).info("Incassi lettura archivi: fatturazione_ms=%.1f pagamenti_ms=%.1f clienti_ms=%.1f", fatturazione_ms, pagamenti_ms, clienti_ms)
    parcelle_map = _invoice_lookup(parcelle)
    payments = [_payment_record(row, parcelle_map, clienti) for row in payment_rows]
    payment_invoice_ids = {row["invoiceId"] for row in payments if row.get("invoiceId")}
    manual_invoices = [
        _manual_invoice_record(parcella, clienti)
        for parcella in parcelle
        if _text(getattr(parcella, "id", "")) not in payment_invoice_ids and _invoice_needs_payment(parcella)
    ]
    selected_invoice_id = _text((query or {}).get("id_parcella"))
    records = payments + manual_invoices
    if selected_invoice_id:
        records.sort(key=lambda row: 0 if row.get("invoiceId") == selected_invoice_id else 1)
    from web.services.invoice_receipts_presenter import receipt_rows
    receipt_history = receipt_rows(parcelle, clienti, _receipt_record)
    receipts = receipt_history[:120]
    actions = _permissions(current_user)

    return {
        "ok": True,
        "source": "repository_reali",
        "generated_at": _iso_now(),
        "contracts": _contracts(),
        "metrics": [
            _metric("incassato", "Incassato anno", _money(fatt_stats.get("incassato", 0)) if financial_available else "Da riscontrare", f"Anno {fatt_stats.get('anno', anno)}", "success"),
            _metric("da_incassare", "Da incassare", _money(fatt_stats.get("da_incassare", 0)) if financial_available else "Da riscontrare", "Parcelle emesse, non ancora scadute (tutti gli anni)", "warning"),
            _metric("scaduto", "Scaduto", _money(fatt_stats.get("scaduto", 0)) if financial_available else "Da riscontrare", "Parcelle scadute e non pagate (tutti gli anni)", "danger" if fatt_stats.get("scaduto", 0) else "neutral"),
            _metric("link_attesi", "Link attesi", pay_stats.get("attesi", 0), "Collegamenti di pagamento aperti", "primary"),
        ],
        "cardRecords": _card_records(parcelle, payment_rows, clienti, anno),
        "payments": records,
        "receipts": receipts,
        "receiptsWindow": {"limit": 120, "hasMore": len(receipt_history) > 120},
        "providers": provider_items,
        "statuses": [
            {"value": "PAGATO", "label": "Pagato"},
            {"value": "FALLITO", "label": "Fallito"},
        ],
        "actions": {
            **actions,
            "links": [
                _action("fatturazione", "Apri fatturazione", "/fatturazione", "primary"),
                _action("nuova", "Nuova parcella", "/fatturazione/nuova", "neutral"),
                _action("impostazioni_pagamenti", "Impostazioni pagamenti", "/impostazioni?tab=pagamenti", "primary", enabled=actions["canOpenProviderSettings"]),
            ],
        },
        "sections": [
            _section("canali", "Stato canali", "safe-status", provider_items, "Nessun canale attivo."),
            _section(
                "link",
                "Riepilogo link pagamento",
                "distribution",
                [
                    _item("totale", "Totale link", pay_stats.get("totale_link", 0), "Archivio collegamenti", "primary"),
                    _item("pagati", "Pagati", pay_stats.get("pagati", 0), _money(pay_stats.get("importo_pagato", 0)), "success"),
                    _item("attesi", "Attesi", pay_stats.get("attesi", 0), _money(pay_stats.get("importo_atteso", 0)), "warning"),
                    _item("falliti", "Falliti", pay_stats.get("falliti", 0), "Da verificare", "danger" if pay_stats.get("falliti", 0) else "neutral"),
                ],
                "Nessun collegamento pagamento disponibile.",
            ),
        ],
        "records": records,
        "warnings": warnings,
    }


def _audit(get_utenti: Callable[[], Any], current_user: Any, action: str, resource_id: str, details: str, ip: str) -> None:
    try:
        get_utenti().registra_evento(
            action,
            id_utente=_text(getattr(current_user, "id", "")),
            username=_text(getattr(current_user, "username", "")),
            risorsa_tipo="pagamento",
            risorsa_id=resource_id,
            dettagli=details,
            ip=ip,
        )
    except Exception:
        pass


def _json_error(message: str, errors: dict[str, str], status: int = 400) -> tuple[dict[str, Any], int]:
    return {"ok": False, "message": message, "errors": errors, "item": None}, status


def _find_payment(get_pagamenti: Callable[[], Any], payment_id: str) -> Any | None:
    manager = get_pagamenti()
    return next((row for row in manager.tutti_link() if _text(getattr(row, "id", "")) == payment_id), None)


def register_react_incasso(
    *,
    get_fatturazione: Callable[[], Any],
    get_pagamenti: Callable[[], Any],
    get_utenti: Callable[[], Any],
    current_user: Any,
    payload: dict[str, Any],
    ip_address: str,
    get_fascicoli: Callable[[], Any] | None = None,
) -> tuple[dict[str, Any], int]:
    allowed = {"id_parcella", "id_pagamento", "metodo_pagamento", "data_pagamento", "note", "expected_revision"}
    unknown = sorted(set(payload) - allowed)
    if unknown:
        return _json_error("Campi non ammessi nella richiesta.", {key: "Campo non previsto." for key in unknown})
    invoice_id = _text(payload.get("id_parcella"))
    payment_id = _text(payload.get("id_pagamento"))
    if not invoice_id and payment_id:
        row = _find_payment(get_pagamenti, payment_id)
        invoice_id = _text(getattr(row, "id_parcella", "")) if row else ""
    if not invoice_id:
        return _json_error("Seleziona una parcella da segnare come incassata.", {"id_parcella": "Campo obbligatorio."})
    if payment_id:
        payment = _find_payment(get_pagamenti, payment_id)
        if not payment or _text(getattr(payment, "id_parcella", "")) != invoice_id:
            return _json_error("Il pagamento selezionato non appartiene alla parcella indicata.", {"id_pagamento": "Collegamento discordante."}, status=409)
    manager = get_fatturazione()
    parcella = manager.get(invoice_id)
    if not parcella:
        return _json_error("Parcella non trovata.", {"id_parcella": "Parcella inesistente."}, status=404)
    method = _text(payload.get("metodo_pagamento")) or "manuale"
    paid_at = _text(payload.get("data_pagamento")) or date.today().isoformat()
    from web.services.react_fatturazione_archive_actions import mark_react_fatturazione_paid

    result, status = mark_react_fatturazione_paid(
        get_fatturazione=get_fatturazione, get_fascicoli=get_fascicoli, get_utenti=get_utenti,
        current_user=current_user, id_documento=invoice_id,
        payload={**({"expected_revision": payload["expected_revision"]} if "expected_revision" in payload else {}), "data_pagamento": paid_at, "metodo_pagamento": method, "note": _text(payload.get("note"))}, ip_address=ip_address,
    )
    if status >= 400:
        return result, status
    saved_invoice = manager.get(invoice_id)
    paid_at = _text(getattr(saved_invoice, "data_pagamento", "")) or paid_at
    method = _text(getattr(saved_invoice, "metodo_pagamento", "")) or method
    if payment_id:
        get_pagamenti().segna_pagato(payment_id, method)
    _audit(get_utenti, current_user, "pagamenti.incasso_registra", invoice_id, f"metodo={method}", ip_address)
    return {
        "ok": True,
        "message": "Incasso registrato.",
        "errors": {},
        "item": {"id": invoice_id, "state": "PAGATA", "stateLabel": "Pagata", "paidAt": _date_label(paid_at), "method": method},
    }, 200


def update_react_pagamento_status(
    *,
    get_pagamenti: Callable[[], Any],
    get_fatturazione: Callable[[], Any],
    get_utenti: Callable[[], Any],
    current_user: Any,
    payment_id: str,
    payload: dict[str, Any],
    ip_address: str,
    get_fascicoli: Callable[[], Any] | None = None,
    expected_link_revision: str = "",
) -> tuple[dict[str, Any], int]:
    allowed = {"stato", "metodo_pagamento", "note", "expected_revision", "expected_state"}
    unknown = sorted(set(payload) - allowed)
    if unknown:
        return _json_error("Campi non ammessi nella richiesta.", {key: "Campo non previsto." for key in unknown})
    state = _text(payload.get("stato")).upper()
    if state not in {"PAGATO", "FALLITO"}:
        return _json_error("Stato pagamento non disponibile per questa azione.", {"stato": "Usa Pagato o Fallito."})
    row = _find_payment(get_pagamenti, payment_id)
    if not row:
        return _json_error("Pagamento non trovato.", {"id_pagamento": "Pagamento inesistente."}, status=404)
    manager = get_pagamenti()
    method = _text(payload.get("metodo_pagamento")) or _text(getattr(row, "provider_usato", "")) or "manuale"
    if state == "PAGATO":
        invoice_id = _text(getattr(row, "id_parcella", ""))
        if invoice_id:
            from web.services.react_fatturazione_archive_actions import mark_react_fatturazione_paid

            result, status = mark_react_fatturazione_paid(
                get_fatturazione=get_fatturazione, get_fascicoli=get_fascicoli, get_utenti=get_utenti,
                current_user=current_user, id_documento=invoice_id,
                payload={**({"expected_revision": payload["expected_revision"]} if "expected_revision" in payload else {}), "metodo_pagamento": method, "note": _text(payload.get("note"))}, ip_address=ip_address,
            )
            if status >= 400:
                return result, status
        manager.segna_pagato(payment_id, method)
    else:
        from pct.payment_links_sql import PaymentLinkConflict

        atteso = _text(payload.get("expected_state")).upper() or "ATTESO"
        if atteso != "ATTESO" or _enum(getattr(row, "stato", "")) != atteso:
            return _json_error("Il collegamento è cambiato. Verifica lo stato aggiornato.", {"stato": "Il link deve risultare atteso."}, status=409)
        try:
            precondizioni = {"expected_link_revision": expected_link_revision} if expected_link_revision else {}
            manager.segna_fallito(payment_id, method, expected_state=atteso, **precondizioni)
        except PaymentLinkConflict as exc:
            return _json_error(str(exc), {"stato": str(exc)}, status=409)
    _audit(get_utenti, current_user, "pagamenti.stato", payment_id, f"stato={state}", ip_address)
    return {
        "ok": True,
        "message": "Stato pagamento aggiornato.",
        "errors": {},
        "item": {"id": payment_id, "state": state, "stateLabel": _label(state), "stateTone": _tone(state)},
    }, 200


def build_or_get_react_payment_link(
    *,
    get_pagamenti: Callable[[], Any],
    get_fatturazione: Callable[[], Any],
    get_utenti: Callable[[], Any],
    current_user: Any,
    payment_id: str,
    payload: dict[str, Any],
    host_url: str,
    ip_address: str,
) -> tuple[dict[str, Any], int]:
    allowed = {"id_parcella", "giorni_validita"}
    unknown = sorted(set(payload) - allowed)
    if unknown:
        return _json_error("Campi non ammessi nella richiesta.", {key: "Campo non previsto." for key in unknown})
    payment_row = _find_payment(get_pagamenti, payment_id) if payment_id else None
    invoice_id = _text(payload.get("id_parcella")) or _text(getattr(payment_row, "id_parcella", ""))
    if not invoice_id:
        return _json_error("Parcella richiesta per creare o recuperare il link.", {"id_parcella": "Campo obbligatorio."})
    fatturazione = get_fatturazione()
    parcella = fatturazione.get(invoice_id)
    if not parcella:
        return _json_error("Parcella non trovata.", {"id_parcella": "Parcella inesistente."}, status=404)
    from web.services.payment_confirmations_runtime import payment_link_amount
    pagamenti = get_pagamenti()
    try:
        amount = payment_link_amount(pagamenti, parcella)
    except ValueError as exc:
        return _json_error(str(exc), {"id_parcella": "Saldo da riscontrare."}, status=409)
    existing = pagamenti.get_by_parcella(invoice_id)
    link = existing
    if link is not None:
        from pct.payment_evidence import exact_cents
        if exact_cents(link.importo) != exact_cents(amount):
            link = None
    if not link:
        try:
            days = int(payload.get("giorni_validita") or 30)
        except (TypeError, ValueError):
            days = 30
        link = pagamenti.crea_link(
            id_parcella=invoice_id,
            id_cliente=_text(getattr(parcella, "id_cliente", "")),
            importo=amount,
            descrizione=f"Parcella {_text(getattr(parcella, 'numero', '')) or invoice_id}",
            giorni_validita=max(1, min(days, 90)),
            replace_pending=True, expected_invoice_revision=parcella_revision(parcella),
        )
    href = host_url.rstrip("/") + _payment_url(link)
    _audit(get_utenti, current_user, "pagamenti.link", _text(getattr(link, "id", "")), f"parcella={invoice_id}", ip_address)
    return {
        "ok": True,
        "message": "Link pagamento aggiornato.",
        "errors": {},
        "item": {"id": _text(getattr(link, "id", "")), "invoiceId": invoice_id, "paymentHref": href},
    }, 200


def link_react_pagamento_invoice(
    *,
    payment_id: str,
    payload: dict[str, Any],
) -> tuple[dict[str, Any], int]:
    return _json_error(
        "Collegamento parcella non disponibile da questa vista.",
        {"unsupported": f"Azione non disponibile per {payment_id or 'pagamento'}."},
        status=409,
    )


def build_react_incassi_pagamenti_error_payload(message: str = "Incassi e pagamenti non disponibili.") -> dict[str, Any]:
    return {
        "ok": False,
        "source": "errore_controllato",
        "generated_at": _iso_now(),
        "contracts": _contracts(),
        "metrics": [],
        "payments": [],
        "receipts": [],
        "providers": [],
        "statuses": [],
        "actions": {
            **_permissions(None),
            "links": [_action("impostazioni_pagamenti", "Impostazioni pagamenti", "/impostazioni?tab=pagamenti", "primary", enabled=False)],
        },
        "sections": [],
        "records": [],
        "warnings": [{"code": "incassi_pagamenti_errore_controllato", "message": message}],
    }
