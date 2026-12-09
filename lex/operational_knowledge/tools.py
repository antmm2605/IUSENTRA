"""Deterministic tools over IUSENTRA operational repositories."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import re
import sqlite3
from typing import Any

from pct.formatting import DISPLAY_TIMEZONE

from .models import (
    OperationalObjectReference,
    OperationalQueryContext,
    OperationalSourceReference,
    OperationalToolResult,
)
from .permission_guard import OperationalPermissionGuard
from .serializers import (
    clean_spaces,
    serialize_cliente,
    serialize_documento,
    serialize_email_attachment,
    serialize_email_message,
    serialize_fascicolo,
    serialize_generic,
    serialize_parte_processuale,
    serialize_soggetto,
)
from .source_registry import OperationalSourceRegistry, build_default_registry
from .tools_archivi import ArchiviToolsMixin


class OperationalKnowledgeTools(ArchiviToolsMixin):
    def __init__(
        self,
        *,
        registry: OperationalSourceRegistry | None = None,
        guard: OperationalPermissionGuard | None = None,
        repositories: dict[str, Any] | None = None,
    ) -> None:
        self.registry = registry or build_default_registry()
        self.guard = guard or OperationalPermissionGuard()
        self.repositories = repositories or {}

    # ------------------------------------------------------------------
    # Public deterministic tool surface
    # ------------------------------------------------------------------

    def search_clienti(self, query: str, context: OperationalQueryContext, *, limit: int = 12) -> OperationalToolResult:
        return self._search(
            "clienti",
            context,
            query=query,
            limit=limit,
            manager_factory=lambda: self._manager("clienti", "get_clienti", context),
            search_method="cerca",
            all_method="tutti",
            serializer=serialize_cliente,
            object_type="cliente",
        )

    def get_cliente_by_id(self, cliente_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        return self._get(
            "clienti",
            context,
            identifier=cliente_id,
            manager_factory=lambda: self._manager("clienti", "get_clienti", context),
            serializer=serialize_cliente,
            object_type="cliente",
        )

    def search_soggetti(self, query: str, context: OperationalQueryContext, *, limit: int = 12) -> OperationalToolResult:
        return self._search(
            "soggetti",
            context,
            query=query,
            limit=limit,
            manager_factory=lambda: self._manager("soggetti", "get_soggetti", context),
            search_method="cerca",
            all_method="tutti",
            serializer=serialize_soggetto,
            object_type="soggetto",
        )

    def get_soggetto(self, soggetto_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        return self._get(
            "soggetti",
            context,
            identifier=soggetto_id,
            manager_factory=lambda: self._manager("soggetti", "get_soggetti", context),
            serializer=serialize_soggetto,
            object_type="soggetto",
        )

    def parti_by_fascicolo(self, fascicolo_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        decision = self._decision("soggetti", context)
        if not decision.allowed:
            return self._blocked("soggetti", decision)
        manager = self._safe_manager("soggetti", lambda: self._manager("soggetti", "get_soggetti", context))
        if manager is None:
            return self._unavailable("soggetti", "Repository soggetti e parti non disponibile.")
        try:
            rows = list(_call(manager, "parti_fascicolo", fascicolo_id) or [])
        except Exception as exc:
            return self._unavailable("soggetti", f"Parti del fascicolo non interrogabili: {exc}")
        payload = [
            serialize_parte_processuale({"id_fascicolo": fascicolo_id, "parte": row[0], "soggetto": row[1]})
            for row in rows
            if self._party_belongs_to_tenant(context, row)
        ]
        result = self._plain_result("soggetti", context, payload, "parte")
        result.permission = decision
        if len(payload) < len(rows):
            result.coverage_gaps.append("Alcune parti sono state escluse per tenant diverso.")
        if not payload:
            result.coverage_gaps.append("Nessuna parte processuale reale collegata al fascicolo.")
        return result

    def parti_by_soggetto(self, soggetto_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        decision = self._decision("soggetti", context)
        if not decision.allowed:
            return self._blocked("soggetti", decision)
        manager = self._safe_manager("soggetti", lambda: self._manager("soggetti", "get_soggetti", context))
        if manager is None:
            return self._unavailable("soggetti", "Repository soggetti e parti non disponibile.")
        try:
            fascicolo_ids = list(_call(manager, "fascicoli_con_soggetto", soggetto_id) or [])
            rows: list[dict[str, Any]] = []
            for fascicolo_id in fascicolo_ids:
                for parte, soggetto in list(_call(manager, "parti_fascicolo", fascicolo_id) or []):
                    current_id = clean_spaces(getattr(soggetto, "id", "") or _dict_get(soggetto, "id"))
                    if current_id == clean_spaces(soggetto_id):
                        rows.append({"id_fascicolo": fascicolo_id, "parte": parte, "soggetto": soggetto})
        except Exception as exc:
            return self._unavailable("soggetti", f"Ruoli del soggetto non interrogabili: {exc}")
        payload = [serialize_parte_processuale(row) for row in rows if self._party_belongs_to_tenant(context, (row.get("parte"), row.get("soggetto")))]
        result = self._plain_result("soggetti", context, payload, "parte")
        result.permission = decision
        if not payload:
            result.coverage_gaps.append("Nessun ruolo processuale reale collegato al soggetto.")
        return result

    def search_fascicoli(self, query: str, context: OperationalQueryContext, *, limit: int = 12) -> OperationalToolResult:
        source_id = "fascicoli"
        decision = self._decision(source_id, context)
        if not decision.allowed:
            return self._blocked(source_id, decision)
        manager = self._safe_manager(source_id, lambda: self._manager("fascicoli", "get_fascicoli", context))
        if manager is None:
            return self._unavailable(source_id, "Repository fascicoli non disponibile.")
        try:
            from lex.fascicolo_accesso import chiede_il_piu_recente, piu_recenti

            if chiede_il_piu_recente(query) and hasattr(manager, "tutti"):
                # «Il fascicolo più recente dello studio»: quello aperto per ultimo, non una ricerca per parole.
                rows = piu_recenti(list(manager.tutti()))[:1]
            elif clean_spaces(query) and hasattr(manager, "cerca"):
                rows = list(manager.cerca(query))
                if not rows:
                    try:
                        candidate_rows = list(manager.tutti(archiviati=True))
                    except TypeError:
                        candidate_rows = list(manager.tutti())
                    rows = [row for row in candidate_rows if _row_matches(serialize_fascicolo(row), query)]
            elif hasattr(manager, "tutti"):
                try:
                    rows = list(manager.tutti(archiviati=True))
                except TypeError:
                    rows = list(manager.tutti())
            else:
                rows = []
        except Exception as exc:
            return self._unavailable(source_id, f"Fascicoli non interrogabili: {exc}")
        return self._rows_result(source_id, context, rows[:limit], serialize_fascicolo, "fascicolo", decision)

    def get_fascicolo(self, fascicolo_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        return self._get(
            "fascicoli",
            context,
            identifier=fascicolo_id,
            manager_factory=lambda: self._manager("fascicoli", "get_fascicoli", context),
            serializer=serialize_fascicolo,
            object_type="fascicolo",
        )

    def get_scadenze_by_fascicolo(self, fascicolo_id: str, context: OperationalQueryContext, *, solo_aperte: bool = True) -> OperationalToolResult:
        decision = self._decision("scadenziario", context)
        if not decision.allowed:
            return self._blocked("scadenziario", decision)
        manager = self._safe_manager("scadenziario", lambda: self._manager("scadenziario", "get_scadenziario", context))
        if manager is None:
            return self._unavailable("scadenziario", "Scadenziario non disponibile.")
        try:
            rows = list(manager.tutte(id_fascicolo=fascicolo_id, solo_aperte=solo_aperte))
        except Exception as exc:
            return self._unavailable("scadenziario", f"Scadenziario non interrogabile: {exc}")
        return self._rows_result("scadenziario", context, rows, serialize_generic, "scadenza", decision)

    def get_scadenze_by_cliente(self, cliente_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        fascicoli = self.fascicoli_by_cliente(cliente_id, context)
        if not fascicoli.ok:
            return fascicoli
        all_rows: list[Any] = []
        gaps = list(fascicoli.coverage_gaps)
        for fascicolo in list(fascicoli.data or []):
            result = self.get_scadenze_by_fascicolo(str(fascicolo.get("id") or ""), context)
            if result.ok:
                all_rows.extend(result.data or [])
            gaps.extend(result.coverage_gaps)
        result = self._plain_result("scadenziario", context, all_rows, "scadenza")
        result.coverage_gaps.extend(gaps)
        return result

    def get_agenda_range(
        self,
        context: OperationalQueryContext,
        *,
        start: date | None = None,
        end: date | None = None,
        cliente_id: str = "",
        limit: int = 30,
    ) -> OperationalToolResult:
        decision = self._decision("agenda", context)
        if not decision.allowed:
            return self._blocked("agenda", decision)
        manager = self._safe_manager("agenda", lambda: self._manager("agenda", "get_agenda", context))
        if manager is None:
            return self._unavailable("agenda", "Agenda non disponibile.")
        try:
            if cliente_id and hasattr(manager, "per_cliente"):
                rows = list(manager.per_cliente(cliente_id))
            elif start and end:
                rows = [row for row in list(manager.tutti()) if _date_in_range(_row_date(row), start, end)]
            else:
                rows = list(manager.tutti())
        except Exception as exc:
            return self._unavailable("agenda", f"Agenda non interrogabile: {exc}")
        rows = sorted(rows, key=lambda row: _row_date(row) or date.max)[:limit]
        return self._rows_result("agenda", context, rows, serialize_generic, "appuntamento", decision)

    def search_agenda(
        self,
        query: str,
        context: OperationalQueryContext,
        *,
        limit: int = 30,
        latest: bool = False,
    ) -> OperationalToolResult:
        decision = self._decision("agenda", context)
        if not decision.allowed:
            return self._blocked("agenda", decision)
        manager = self._safe_manager("agenda", lambda: self._manager("agenda", "get_agenda", context))
        if manager is None:
            return self._unavailable("agenda", "Agenda non disponibile.")
        try:
            rows = list(manager.tutti())
        except Exception as exc:
            return self._unavailable("agenda", f"Agenda non interrogabile: {exc}")

        text = clean_spaces(query).lower()
        wants_udienze = "udienz" in text
        filtered = []
        for row in rows:
            payload = serialize_generic(row)
            row_type = clean_spaces(payload.get("tipo")).lower()
            haystack = clean_spaces(" ".join(str(value) for value in payload.values())).lower()
            if wants_udienze and ("udienz" in row_type or "udienz" in haystack):
                filtered.append(row)
                continue
            if not wants_udienze and _row_matches(payload, query):
                filtered.append(row)
        filtered.sort(key=lambda row: _row_date(row) or date.min, reverse=latest)
        return self._rows_result("agenda", context, filtered[:limit], serialize_generic, "appuntamento", decision)

    def search_preventivi(self, query: str, context: OperationalQueryContext, *, limit: int = 12) -> OperationalToolResult:
        decision = self._decision("preventivi", context)
        if not decision.allowed:
            return self._blocked("preventivi", decision)
        manager = self._safe_manager("preventivi", lambda: self._manager("preventivi", "get_preventivi", context))
        if manager is None:
            return self._unavailable("preventivi", "Repository preventivi non disponibile.")
        rows = list(_call(manager, "tutti_preventivi") or [])
        return self._filter_text_rows("preventivi", context, rows, query, limit, decision, "preventivo")

    def get_preventivo(self, preventivo_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        return self._get(
            "preventivi",
            context,
            identifier=preventivo_id,
            manager_factory=lambda: self._manager("preventivi", "get_preventivi", context),
            get_method="get_preventivo",
            serializer=serialize_generic,
            object_type="preventivo",
        )

    def search_conferimenti(self, query: str, context: OperationalQueryContext, *, limit: int = 12) -> OperationalToolResult:
        decision = self._decision("conferimenti", context)
        if not decision.allowed:
            return self._blocked("conferimenti", decision)
        manager = self._safe_manager("conferimenti", lambda: self._manager("preventivi", "get_preventivi", context))
        if manager is None:
            return self._unavailable("conferimenti", "Repository conferimenti non disponibile.")
        rows = list(_call(manager, "tutti_conferimenti") or [])
        return self._filter_text_rows("conferimenti", context, rows, query, limit, decision, "conferimento")

    def get_conferimento(self, conferimento_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        return self._get(
            "conferimenti",
            context,
            identifier=conferimento_id,
            manager_factory=lambda: self._manager("preventivi", "get_preventivi", context),
            get_method="get_conferimento",
            serializer=serialize_generic,
            object_type="conferimento",
        )

    def get_tariffario_result(self, context: OperationalQueryContext, **filters: Any) -> OperationalToolResult:
        decision = self._decision("tariffario", context)
        if not decision.allowed:
            return self._blocked("tariffario", decision)
        if filters.get("overview"):
            return OperationalToolResult(
                True,
                "tariffario",
                data={"titolo": "Tariffario forense", "action_url": "/tariffario"},
                sources=[self._source_ref("tariffario", context, object_type="tariffario", title="Tariffario forense", confidence=0.82)],
                permission=decision,
            )
        materia = clean_spaces(filters.get("materia"))
        grado = clean_spaces(filters.get("grado"))
        valore = filters.get("valore")
        if not (materia and grado and valore):
            return OperationalToolResult(
                False,
                "tariffario",
                data={"required_fields": ["materia", "grado", "valore"]},
                sources=[self._source_ref("tariffario", context, object_type="tariffario", title="Tariffario forense", confidence=0.74)],
                coverage_gaps=["Per calcolare il compenso servono almeno materia, grado e valore/scaglione."],
                permission=decision,
            )
        try:
            from pct.tariffario import calcola_compenso

            result = calcola_compenso(materia=materia, grado=grado, valore=valore, fasi=filters.get("fasi") or None)
            payload = result.to_dict() if hasattr(result, "to_dict") else serialize_generic(result)
            return OperationalToolResult(
                True,
                "tariffario",
                data=payload,
                sources=[self._source_ref("tariffario", context, object_type="tariffario", title="Calcolo tariffario forense", confidence=0.82)],
                permission=decision,
            )
        except Exception as exc:
            return self._unavailable("tariffario", f"Calcolo tariffario non disponibile: {exc}")

    def get_parcelle_by_cliente(self, cliente_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        return self._list_by_method("fatturazione", context, "get_fatturazione", "per_cliente", cliente_id, "parcella")

    def get_parcelle_by_fascicolo(self, fascicolo_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        return self._list_by_method("fatturazione", context, "get_fatturazione", "per_fascicolo", fascicolo_id, "parcella")

    def get_pagamenti_status(
        self,
        context: OperationalQueryContext,
        *,
        cliente_id: str = "",
        parcella_id: str = "",
        limit: int = 20,
    ) -> OperationalToolResult:
        decision = self._decision("pagamenti", context)
        if not decision.allowed:
            return self._blocked("pagamenti", decision)
        manager = self._safe_manager("pagamenti", lambda: self._manager("pagamenti", "get_pagamenti", context))
        if manager is None:
            return self._unavailable("pagamenti", "Repository pagamenti non disponibile.")
        try:
            if cliente_id and hasattr(manager, "link_per_cliente"):
                rows = list(manager.link_per_cliente(cliente_id))
            elif parcella_id and hasattr(manager, "link_per_parcella"):
                rows = list(manager.link_per_parcella(parcella_id))
            elif hasattr(manager, "tutti_link"):
                rows = list(manager.tutti_link())
            else:
                rows = []
        except Exception as exc:
            return self._unavailable("pagamenti", f"Pagamenti non interrogabili: {exc}")
        return self._rows_result("pagamenti", context, rows[: max(1, int(limit or 20))], serialize_generic, "pagamento", decision)

    def get_attivita_by_cliente(self, cliente_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        return self._list_by_method("timesheet", context, "get_timesheet", "per_cliente", cliente_id, "attivita")

    def get_attivita_by_fascicolo(self, fascicolo_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        return self._list_by_method("timesheet", context, "get_timesheet", "per_fascicolo", fascicolo_id, "attivita")

    def fascicoli_by_cliente(self, cliente_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        decision = self._decision("fascicoli", context)
        if not decision.allowed:
            return self._blocked("fascicoli", decision)
        manager = self._safe_manager("fascicoli", lambda: self._manager("fascicoli", "get_fascicoli", context))
        if manager is None:
            return self._unavailable("fascicoli", "Repository fascicoli non disponibile.")
        try:
            try:
                rows = list(manager.tutti(archiviati=True))
            except TypeError:
                rows = list(manager.tutti())
            rows = [row for row in rows if clean_spaces(getattr(row, "id_cliente", "") or _dict_get(row, "id_cliente")) == clean_spaces(cliente_id)]
        except Exception as exc:
            return self._unavailable("fascicoli", f"Fascicoli non interrogabili: {exc}")
        return self._rows_result("fascicoli", context, rows, serialize_fascicolo, "fascicolo", decision)

    def get_documenti_fascicolo(self, fascicolo_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        decision = self._decision("documenti_fascicolo", context)
        if not decision.allowed:
            return self._blocked("documenti_fascicolo", decision)
        fascicolo_result = self.get_fascicolo(fascicolo_id, context)
        if not fascicolo_result.ok or not fascicolo_result.data:
            return OperationalToolResult(
                False,
                "documenti_fascicolo",
                coverage_gaps=["Fascicolo non trovato o non accessibile."],
                permission=decision,
            )
        manager = self._safe_manager("fascicoli", lambda: self._manager("fascicoli", "get_fascicoli", context))
        fascicolo = getattr(manager, "get", lambda _id: None)(fascicolo_id) if manager is not None else None
        docs = list(getattr(fascicolo, "documenti", []) or [])
        rows = [serialize_documento(item) for item in docs]
        for index, row in enumerate(rows[:12]):
            if _document_ai_excerpt(row.get("anteprima") or row.get("summary") or row.get("content") or row.get("text")):
                continue
            extracted = self._document_file_row(manager, fascicolo_id, docs[index])
            if extracted:
                row.update(extracted)
        rows.extend(self._document_ai_rows(fascicolo_id, context))
        for row in rows:
            row.setdefault("id_fascicolo", fascicolo_id)
        result = self._plain_result("documenti_fascicolo", context, rows, "documento")
        if not rows:
            result.coverage_gaps.append("Nessun documento collegato o indicizzato per il fascicolo.")
        return result

    def search_documenti_fascicolo(
        self,
        fascicolo_id: str,
        query: str,
        context: OperationalQueryContext,
        *,
        limit: int = 12,
    ) -> OperationalToolResult:
        docs = self.get_documenti_fascicolo(fascicolo_id, context)
        if not docs.ok:
            return docs
        terms = _terms(query)
        rows = []
        for row in list(docs.data or []):
            haystack = clean_spaces(" ".join(str(value) for value in dict(row).values())).lower()
            if not terms or all(term in haystack for term in terms):
                rows.append(row)
        docs.data = rows[:limit]
        if not rows:
            docs.coverage_gaps.append("Nessun documento citabile contiene i termini richiesti.")
        return docs

    def get_messaggi_by_cliente(self, cliente_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        return self._list_by_method("messaggi", context, "get_messaggi", "per_cliente", cliente_id, "messaggio")

    def get_messaggi_by_fascicolo(self, fascicolo_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        return self._list_by_method("messaggi", context, "get_messaggi", "per_fascicolo", fascicolo_id, "messaggio")

    def list_pec_messages(
        self,
        context: OperationalQueryContext,
        *,
        query: str = "",
        folder: str = "",
        con_allegati: bool = False,
        limit: int = 20,
    ) -> OperationalToolResult:
        return self._list_email_messages(
            "email_pec",
            context,
            query=query,
            folder=folder,
            con_allegati=con_allegati,
            limit=limit,
        )

    def query_pec_page(self, context: OperationalQueryContext, *, selection, limit=20, cursor=None) -> OperationalToolResult:
        """Consulta la sola pagina SQL richiesta, senza costruire il gestore PEC."""
        decision = self._decision("email_pec", context)
        if not decision.allowed:
            return self._blocked("email_pec", decision)
        if selection.domain != "pec" or selection.error or selection.dates.error:
            return OperationalToolResult(
                False, "email_pec", permission=decision,
                blocked_reason="invalid_query_selection",
                coverage_gaps=[selection.error or selection.dates.error or "Selezione PEC non valida."],
            )
        try:
            from flask import current_app
            from web.services.tenant_paths import tenant_data_path
            from web.services.email_mailbox_readonly import mailbox_reader

            path = tenant_data_path("EMAIL_CASELLA_DB", current_app.config.get("EMAIL_CASELLA_DB", ""), require_tenant=True)
            with mailbox_reader(path, expected_tenant=context.tenant_id) as repository:
                page = repository.query_records(
                    ranges=selection.dates.ranges, direction=selection.direction,
                    folder="CESTINO" if selection.folder == "trash" else "",
                    limit=limit, cursor=cursor,
                )
        except Exception as exc:
            return self._unavailable("email_pec", f"Consultazione PEC non disponibile: {exc}")
        if any(not self.guard.record_belongs_to_tenant(context, row) for row in page["rows"]):
            return self._unavailable("email_pec", "Identità dello studio discordante nei messaggi: consultazione sospesa.")
        messages = []
        for row in page["rows"]:
            message = serialize_email_message(row)
            try:
                datetime.fromisoformat(str(row.get('data') or '').replace('Z', '+00:00'))
            except ValueError:
                message['data'] = ''
            messages.append(message)
        result = self._plain_result("email_pec", context, messages, "email")
        # Esito della consultazione, distinto dall'esistenza di messaggi.
        result.ok = True
        result.permission = decision
        result.query_metadata = {
            "executed": True,
            "has_more": page["has_more"], "cursor": page["cursor"],
            "unknown_date_count": page["unknown_date_count"],
            "unknown_direction_count": page.get('unknown_direction_count', 0),
            "date_axis": selection.date_axis,
            "ranges": [[start.isoformat(), end.isoformat()] for start, end in selection.dates.ranges],
            "direction": selection.direction, "folder": selection.folder,
        }
        if page["has_more"]:
            result.warnings.append("È visualizzata una pagina dei risultati; sono presenti altri messaggi.")
        if page["unknown_date_count"]:
            count = page['unknown_date_count']
            result.warnings.append('1 messaggio con questi filtri non ha una data originale valida e non è attribuibile a un giorno.' if count == 1 else
                                   f'{count} messaggi con questi filtri non hanno una data originale valida e non sono attribuibili a un giorno.')
        count = page.get('unknown_direction_count', 0)
        if count:
            result.warnings.append('1 messaggio nel periodo richiesto non ha una direzione verificata: non è conteggiato come ricevuto o inviato.' if count == 1 else
                                   f'{count} messaggi nel periodo richiesto non hanno una direzione verificata: non sono conteggiati come ricevuti o inviati.')
        return result

    def query_archived_receipts_page(self, context: OperationalQueryContext, *, selection, limit=20, cursor=None) -> OperationalToolResult:
        source = 'archived_receipts'
        decision = self._decision(source, context)
        if not decision.allowed:
            return self._blocked(source, decision)
        if selection.domain != 'archived_receipts' or selection.error or selection.dates.error or len(selection.states) != 1:
            return OperationalToolResult(False, source, permission=decision, blocked_reason='invalid_query_selection',
                coverage_gaps=[selection.error or selection.dates.error or 'Indica ricevute di accettazione oppure di consegna.'])
        try:
            from web.services.receipt_archive_payload import archived_receipt_page

            page = archived_receipt_page(tenant=context.tenant_id, ranges=selection.dates.ranges,
                                        kind=selection.states[0], limit=limit, cursor=cursor)
        except Exception:
            return self._unavailable(source, 'Consultazione delle prove archiviate non confermata: catalogo non disponibile o in aggiornamento.')
        result = self._plain_result(source, context, page['rows'], 'ricevuta_archiviata')
        result.ok, result.permission = True, decision
        result.query_metadata = dict(domain='archived_receipts', executed=True, has_more=page['has_more'], cursor=page['cursor'],
            states=list(selection.states), date_axis=selection.date_axis, unknown_date_count=page['unknown_date_count'],
            ranges=[[start.isoformat(), end.isoformat()] for start, end in selection.dates.ranges])
        if page['unknown_date_count']:
            result.warnings.append(f"Prove archiviate senza data dell’evento confermata: {page['unknown_date_count']}.")
        return result

    def query_deposit_receipts_page(self, context: OperationalQueryContext, *, selection, limit=20, cursor=None) -> OperationalToolResult:
        """Solo la pagina SQL degli esiti; nessuna pipeline o decisione legale."""
        source = 'deposit_receipts'
        decision = self._decision(source, context)
        if not decision.allowed:
            return self._blocked(source, decision)
        state = selection.states[0] if len(selection.states) == 1 else ''
        if selection.domain != 'deposits' or selection.error or selection.dates.error or state not in {'ACCETTATO_PEC', 'ACCETTATO_CANCELLERIA'}:
            return OperationalToolResult(False, source, permission=decision, blocked_reason='invalid_query_selection',
                coverage_gaps=[selection.error or selection.dates.error or
                               'Indica depositi accettati dalla cancelleria oppure accettati dal gestore PEC.'])
        try:
            from pct.pec_deposit_query_repository import PecDepositQueryRepository
            from web.services.pec_audit_query_connection import pec_audit_query_connection
            from web.services.pec_source_links import pec_source_href

            with pec_audit_query_connection(tenant=context.tenant_id) as conn:
                page = PecDepositQueryRepository(conn, context.tenant_id).list_page(
                    state=state, ranges=selection.dates.ranges, limit=limit, cursor=cursor)
            label = 'Accettato dal gestore PEC' if state == 'ACCETTATO_PEC' else 'Accettato dalla cancelleria'
            rows = [dict(id=row['message_id'], tenant_id=context.tenant_id, titolo=row['title'],
                         stato=label, data=row['event_at'], id_fascicolo=row['case_id'],
                         action_url=pec_source_href(row['message_id'], ''),
                         source_revision=row['source_revision'], source_issue=row['issue']) for row in page['rows']]
        except Exception:
            return self._unavailable(source, 'Consultazione delle ricevute non confermata: archivio o proiezione non disponibili.')
        result = self._plain_result(source, context, rows, 'ricevuta_deposito')
        result.ok, result.permission = True, decision
        result.query_metadata = dict(domain='deposits', executed=True, has_more=page['has_more'], cursor=page['cursor'],
            states=list(selection.states), date_axis=selection.date_axis,
            unknown_date_count=page['unknown_date_count'], unconfirmed_source_count=page['unconfirmed_source_count'],
            ranges=[[start.isoformat(), end.isoformat()] for start, end in selection.dates.ranges])
        try:
            from web.services.receipt_archive_payload import archived_receipt_page
            archive = archived_receipt_page(tenant=context.tenant_id, ranges=selection.dates.ranges,
                                           kind='deposito_prova', limit=limit)
            result.query_metadata.update(archive_executed=True, archive_evidence=archive['rows'],
                                         archive_has_more=archive['has_more'])
        except Exception:
            result.warnings.append('La consultazione delle prove nei fascicoli non è confermata: il risultato PEC non dimostra la copertura dell’archivio documenti.')
            result.query_metadata['archive_executed'] = False
        if page['unknown_date_count']:
            result.warnings.append(f"Ricevute senza data probatoria disponibile: {page['unknown_date_count']}.")
        if page['unconfirmed_source_count']:
            result.warnings.append(f"Analisi di ricevute non confermate, escluse dagli esiti certi: {page['unconfirmed_source_count']}.")
        return result

    def query_legal_notifications_page(self, context: OperationalQueryContext, *, selection, limit=20, cursor=None) -> OperationalToolResult:
        """Consulta esclusivamente i presìdi già persistiti, senza riconciliare PEC."""
        decision = self._decision('legal_notifications', context)
        if not decision.allowed:
            return self._blocked('legal_notifications', decision)
        mode = {'rac_received': 'accepted', 'pending': 'pending'}.get(
            selection.states[0] if len(selection.states) == 1 else '')
        if selection.domain != 'legal_notifications' or selection.error or selection.dates.error or not mode:
            return OperationalToolResult(False, 'legal_notifications', permission=decision,
                blocked_reason='invalid_query_selection', coverage_gaps=[selection.error or selection.dates.error or
                'Indica notificazioni accettate oppure con attività da completare.'])
        repo = None
        try:
            from web.services.notification_presidia_runtime import build_notification_presidio_repository
            from web.services.notification_presidia_payloads import STATUS_LABELS
            from urllib.parse import urlencode

            repo = build_notification_presidio_repository(read_only=True)
            if repo.tenant_id != context.tenant_id:
                raise ValueError('Identità dello studio discordante: consultazione sospesa.')
            page = repo.list_operational_page(mode=mode, ranges=selection.dates.ranges, limit=limit, cursor=cursor)
            rows = [dict(row, titolo='Notificazione legale', stato=STATUS_LABELS.get(row['status'], row['status']),
                         data=row['event_at'], action_url='/notifiche-legali?' + urlencode({'section': 'presidi', 'presidio': row['id']}))
                    for row in page['rows']]
        except Exception as exc:
            return self._unavailable('legal_notifications', f'Consultazione notificazioni non disponibile: {exc}')
        finally:
            if repo is not None:
                repo.close()
        result = self._plain_result('legal_notifications', context, rows, 'notificazione')
        result.ok = True
        result.permission = decision
        result.query_metadata = dict(domain='legal_notifications', executed=True, has_more=page['has_more'], cursor=page['cursor'],
            unknown_date_count=page['unknown_date_count'], date_axis=selection.date_axis,
            ranges=[[start.isoformat(), end.isoformat()] for start, end in selection.dates.ranges])
        if page['unknown_date_count']:
            count = page['unknown_date_count']
            result.warnings.append(f"{count} {'notificazione' if count == 1 else 'notificazioni'} senza data probatoria disponibile per il filtro richiesto.")
        if mode == 'accepted':
            try:
                from web.services.receipt_archive_payload import archived_receipt_page
                archive = archived_receipt_page(tenant=context.tenant_id, ranges=selection.dates.ranges,
                                               kind='rac', limit=limit)
                result.query_metadata.update(archive_executed=True, archive_evidence=archive['rows'],
                                             archive_has_more=archive['has_more'])
            except Exception:
                result.query_metadata['archive_executed'] = False
                result.warnings.append('Le ricevute nei fascicoli non sono state confermate: consultazione documentale da recuperare.')
        return result

    def query_calendar_page(self, context: OperationalQueryContext, *, selection, limit=20, cursor=None) -> OperationalToolResult:
        domain = selection.domain
        source_id = 'agenda' if domain == 'agenda' else 'scadenziario'
        decision = self._decision(source_id, context)
        if not decision.allowed:
            return self._blocked(source_id, decision)
        if domain not in {'agenda', 'deadlines'} or selection.error or selection.dates.error:
            return OperationalToolResult(False, source_id, permission=decision, blocked_reason='invalid_query_selection',
                coverage_gaps=[selection.error or selection.dates.error or 'Selezione calendario non valida.'])
        try:
            from flask import current_app
            from urllib.parse import quote
            from web.services.tenant_paths import tenant_data_path
            from web.services.studio_readonly import request_studio_reader
            from pct.calendar_query_repository import CalendarQueryRepository
            from pct.calendar_sql_records import appointment_from_row, deadline_from_row

            key = 'AGENDA_DB' if domain == 'agenda' else 'SCADENZIARIO_DB'
            anchor = tenant_data_path(key, current_app.config.get(key, ''), require_tenant=True)
            with request_studio_reader(anchor) as database:
                page = CalendarQueryRepository(database, context.tenant_id).list_page(
                    domain=domain, ranges=selection.dates.ranges, states=selection.states, kinds=selection.kinds, limit=limit, cursor=cursor)
            reader = appointment_from_row if domain == 'agenda' else deadline_from_row
            prefix = '/agenda/' if domain == 'agenda' else '/scadenziario/'
            rows = [dict(reader(row).to_dict(), action_url=prefix + quote(str(row['id']), safe='')) for row in page['rows']]
        except Exception as exc:
            return self._unavailable(source_id, f'Consultazione calendario non disponibile: {exc}')
        result = self._plain_result(source_id, context, rows, 'appuntamento' if domain == 'agenda' else 'scadenza')
        result.ok, result.permission = True, decision
        result.query_metadata = dict(domain=domain, executed=True, has_more=page['has_more'], cursor=page['cursor'],
            unknown_date_count=page['unknown_date_count'], unreadable_count=page['unreadable_count'],
            date_axis=selection.date_axis, states=list(selection.states), kinds=list(selection.kinds),
            ranges=[[start.isoformat(), end.isoformat()] for start, end in selection.dates.ranges])
        if page['unknown_date_count']:
            count = page['unknown_date_count']
            result.warnings.append('1 voce senza data disponibile: non attribuibile al periodo richiesto.' if count == 1 else
                                   f'{count} voci senza data disponibile: non attribuibili al periodo richiesto.')
        if page['unreadable_count']:
            count = page['unreadable_count']
            result.warnings.append('1 voce calendario non ricostruibile: il risultato non dimostra la sua assenza.' if count == 1 else
                                   f'{count} voci calendario non ricostruibili: il risultato non dimostra la loro assenza.')
        return result

    def get_pec_message(self, email_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        return self._get_email_message("email_pec", email_id, context)

    def list_pec_attachments(self, email_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        return self._list_email_attachments("email_pec", email_id, context)

    def list_pec_audit_messages(self, context: OperationalQueryContext, *, query: str = "", limit: int = 20) -> OperationalToolResult:
        decision = self._decision("pec_audit", context)
        if not decision.allowed:
            return self._blocked("pec_audit", decision)
        repo = self._pec_audit_repository(context)
        if repo is None:
            return self._unavailable("pec_audit", "Controlli automatici PEC non ancora disponibili.")
        try:
            rows = [_serialize_pec_audit_detail(row) for row in repo.list_messages(limit=limit, q=query)]
        except Exception as exc:
            return self._unavailable("pec_audit", f"Controlli PEC non interrogabili: {exc}")
        result = self._plain_result("pec_audit", context, rows, "pec_audit")
        result.permission = decision
        if not rows:
            result.coverage_gaps.append("Nessun controllo PEC audit-grade disponibile.")
        return result

    def get_pec_audit_message(self, message_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        decision = self._decision("pec_audit", context)
        if not decision.allowed:
            return self._blocked("pec_audit", decision)
        repo = self._pec_audit_repository(context)
        if repo is None:
            return self._unavailable("pec_audit", "Controlli automatici PEC non ancora disponibili.")
        try:
            row = _serialize_pec_audit_detail(repo.get_message_detail(message_id), include_fields=True)
        except Exception as exc:
            return self._unavailable("pec_audit", f"Controllo PEC non disponibile: {exc}")
        result = self._plain_result("pec_audit", context, [row], "pec_audit")
        result.permission = decision
        return result

    def get_pec_audit_for_email(self, email_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        decision = self._decision("pec_audit", context)
        if not decision.allowed:
            return self._blocked("pec_audit", decision)
        repo = self._pec_audit_repository(context)
        if repo is None:
            return self._unavailable("pec_audit", "Controlli automatici PEC non ancora disponibili.")
        manager = self._safe_manager("email_pec", lambda: self._email_manager("email_pec", context))
        if manager is None:
            return self._unavailable("pec_audit", "Casella PEC non disponibile per collegare il controllo.")
        try:
            email_row = getattr(manager, "get", lambda _id: None)(email_id)
            message_id_header = clean_spaces(getattr(email_row, "message_id", "") if email_row is not None else "")
            detail = repo.find_by_header_message_id(message_id_header) if message_id_header else None
        except Exception as exc:
            return self._unavailable("pec_audit", f"Controllo PEC non collegabile: {exc}")
        if not detail:
            return OperationalToolResult(
                False,
                "pec_audit",
                coverage_gaps=["La PEC esiste in casella, ma non ha ancora un controllo audit-grade collegato."],
                permission=decision,
            )
        row = _serialize_pec_audit_detail(detail, include_fields=True)
        result = self._plain_result("pec_audit", context, [row], "pec_audit")
        result.permission = decision
        return result

    def answer_pec_control_question(
        self,
        question: str,
        context: OperationalQueryContext,
        *,
        limit: int = 20,
    ) -> OperationalToolResult:
        decision = self._decision("pec_control_tower", context)
        if not decision.allowed:
            return self._blocked("pec_control_tower", decision)
        repo = self._pec_control_tower_repository(context)
        if repo is None:
            return self._unavailable("pec_control_tower", "PEC Control Tower non ancora disponibile per questo studio.")
        try:
            payload = repo.answer_question(question, limit=limit)
            if not list(payload.get("items") or []):
                backfill = self._backfill_pec_control_tower(context, repo)
                if backfill:
                    if int(backfill.get("processed") or 0) or int(backfill.get("ingested") or 0):
                        payload = repo.answer_question(question, limit=limit)
                    payload["runtime_backfill"] = backfill
                    if not list(payload.get("items") or []):
                        gaps = list(payload.get("coverage_gaps") or [])
                        gaps.append(
                            "Archivio PEC reale controllato prima della risposta: "
                            f"{backfill.get('relevant', 0)} elementi PEC pertinenti, "
                            f"{backfill.get('processed', 0)} MIME letti, "
                            f"{backfill.get('skipped_missing_mime', 0)} senza MIME leggibile."
                        )
                        payload["coverage_gaps"] = list(dict.fromkeys(str(item) for item in gaps if str(item or "").strip()))
        except Exception as exc:
            return self._unavailable("pec_control_tower", f"PEC Control Tower non interrogabile: {exc}")
        result = self._plain_result("pec_control_tower", context, [payload], "pec_control_answer")
        result.permission = decision
        if not list(payload.get("items") or []):
            result.coverage_gaps.extend(str(item) for item in list(payload.get("coverage_gaps") or []) if str(item or "").strip())
        return result

    def list_pec_control_events(
        self,
        context: OperationalQueryContext,
        *,
        query: str = "",
        limit: int = 20,
    ) -> OperationalToolResult:
        decision = self._decision("pec_control_tower", context)
        if not decision.allowed:
            return self._blocked("pec_control_tower", decision)
        repo = self._pec_control_tower_repository(context)
        if repo is None:
            return self._unavailable("pec_control_tower", "PEC Control Tower non ancora disponibile per questo studio.")
        try:
            rows = repo.list_communications(query=query, limit=limit)
        except Exception as exc:
            return self._unavailable("pec_control_tower", f"Eventi PEC non interrogabili: {exc}")
        result = self._plain_result("pec_control_tower", context, rows, "evento_pec")
        result.permission = decision
        if not rows:
            result.coverage_gaps.append("Nessun evento giuridico PEC tracciato nella Control Tower.")
        return result

    def list_ordinary_email_messages(
        self,
        context: OperationalQueryContext,
        *,
        query: str = "",
        folder: str = "",
        con_allegati: bool = False,
        limit: int = 20,
    ) -> OperationalToolResult:
        return self._list_email_messages(
            "email_ordinaria",
            context,
            query=query,
            folder=folder,
            con_allegati=con_allegati,
            limit=limit,
        )

    def get_ordinary_email_message(self, email_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        return self._get_email_message("email_ordinaria", email_id, context)

    def list_ordinary_email_attachments(self, email_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        return self._list_email_attachments("email_ordinaria", email_id, context)

    def get_notifiche_utente(self, context: OperationalQueryContext, *, limit: int = 20) -> OperationalToolResult:
        decision = self._decision("notifiche", context)
        if not decision.allowed:
            return self._blocked("notifiche", decision)
        try:
            from web.services.notifications_runtime import build_notification_repository

            repo = self.repositories.get("notifiche") or build_notification_repository()
            rows = repo.list_notifications(context.tenant_id or "default", context.user_id, limit=limit)
        except Exception as exc:
            return self._unavailable("notifiche", f"Notifiche non disponibili: {exc}")
        return self._rows_result("notifiche", context, rows, serialize_generic, "notifica", decision)

    def search_template_atti(self, query: str, context: OperationalQueryContext, *, limit: int = 12) -> OperationalToolResult:
        decision = self._decision("template_atti", context)
        if not decision.allowed:
            return self._blocked("template_atti", decision)
        manager = self._safe_manager("template_atti", self._template_manager)
        if manager is None:
            return self._unavailable("template_atti", "Repository template atti non disponibile.")
        try:
            rows = list(_call(manager, "select_best_templates", query, limit=limit) or [])
            if not rows:
                rows = list(_call(manager, "tutti") or [])
        except Exception as exc:
            return self._unavailable("template_atti", f"Template atti non interrogabili: {exc}")
        return self._filter_text_rows("template_atti", context, rows, query, limit, decision, "template_atto")

    def search_compilable_templates(
        self, query: str, context: OperationalQueryContext, *, limit: int = 12,
    ) -> OperationalToolResult:
        decision = self._decision("template_atti", context)
        if not decision.allowed:
            return self._blocked("template_atti", decision)
        try:
            from pct.template_atti_lex_service import normalize_text, search_template_models

            codice = query.strip().upper()
            ricerca_per_codice = bool(re.fullmatch(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*_\d+", codice))
            matches = search_template_models(query, limit=limit, model_code=codice if ricerca_per_codice else "")
            if ricerca_per_codice:
                matches = [match for match in matches if match.model_code == codice]
            else:
                exact = [match for match in matches if normalize_text(match.name) == normalize_text(query)]
                matches = exact or matches
            rows = [
                {
                    "id": match.model_code,
                    "title": f"{match.name} ({match.model_code})",
                    "area": match.area,
                    "action_url": match.metadata.get("catalog_url", ""),
                }
                for match in matches
                if match.found and match.score >= 0.35
            ]
        except Exception as exc:
            return self._unavailable("template_atti", f"Catalogo dei modelli non interrogabile: {exc}")
        result = self._rows_result("template_atti", context, rows, serialize_generic, "template_atto", decision)
        if not rows:
            result.ok = True
            result.coverage_gaps.clear()
        return result

    def search_template_atti_sources(self, query: str, context: OperationalQueryContext, *, limit: int = 12) -> OperationalToolResult:
        decision = self._decision("template_atti_fonti_ufficiali", context)
        if not decision.allowed:
            return self._blocked("template_atti_fonti_ufficiali", decision)
        try:
            from pct.template_atti_legal_sources import template_atti_sources_for_model
            from pct.template_atti_unified_catalog import iter_all_templates

            terms = _terms(query)
            scored_rows: list[tuple[int, dict[str, Any]]] = []
            for item in iter_all_templates(refresh=False):
                payload = {
                    "codice": clean_spaces(item.get("codice")),
                    "titolo": clean_spaces(item.get("titolo") or item.get("name")),
                    "area": " ".join(
                        clean_spaces(item.get(key))
                        for key in ("area", "materia", "macro_area", "canale_deposito", "processo_area", "cartabia_profile")
                        if clean_spaces(item.get(key))
                    ),
                }
                for source in template_atti_sources_for_model(
                    model_code=payload["codice"],
                    model_name=payload["titolo"],
                    area=payload["area"],
                ):
                    haystack = " ".join(
                        clean_spaces(value)
                        for value in (
                            payload["codice"],
                            payload["titolo"],
                            payload["area"],
                            source.get("id"),
                            source.get("title"),
                            source.get("source_title"),
                            source.get("article"),
                            source.get("reason_for_application"),
                            source.get("coverage_role"),
                            source.get("source_type"),
                        )
                    ).casefold()
                    exact_code = payload["codice"].casefold() == clean_spaces(query).casefold()
                    score = 100 if exact_code else sum(1 for term in terms if term in haystack)
                    if terms and score <= 0:
                        continue
                    scored_rows.append(
                        (
                            score,
                            {
                                "id": f"{payload['codice']}::{source.get('id')}",
                                "template_code": payload["codice"],
                                "template_title": payload["titolo"],
                                "title": source.get("title"),
                                "source_title": source.get("source_title"),
                                "article": source.get("article"),
                                "official_url": source.get("official_url"),
                                "coverage_role": source.get("coverage_role"),
                                "source_type": source.get("source_type"),
                                "scope": source.get("scope"),
                                "reason": source.get("reason_for_application"),
                                "last_verified_at": source.get("last_verified_at"),
                                "verification_status": source.get("verification_status"),
                                "deprecated": bool(source.get("deprecated")),
                                "score": score,
                                "action_url": f"/template-atti/compila/{payload['codice']}",
                            },
                        )
                    )
            scored_rows.sort(key=lambda item: (-item[0], str(item[1].get("template_code") or ""), str(item[1].get("id") or "")))
            rows = []
            seen: set[str] = set()
            for _, row in scored_rows:
                key = clean_spaces(row.get("id")).casefold()
                if key and key in seen:
                    continue
                seen.add(key)
                rows.append(row)
            result = self._plain_result("template_atti_fonti_ufficiali", context, rows[: max(1, int(limit or 1)) * 12], "fonte_template")
            result.permission = decision
            if not rows:
                result.coverage_gaps.append("Nessuna fonte ufficiale Template Atti trovata per la domanda.")
            return result
        except Exception as exc:
            return self._unavailable("template_atti_fonti_ufficiali", f"Fonti Template Atti non interrogabili: {exc}")

    def search_legal_practice_matrix(self, query: str, context: OperationalQueryContext, *, limit: int = 12) -> OperationalToolResult:
        decision = self._decision("matrice_pratica_legale", context)
        if not decision.allowed:
            return self._blocked("matrice_pratica_legale", decision)
        try:
            rows = _legal_practice_matrix_rows_for_query(query, limit=limit)
        except Exception as exc:
            return self._unavailable("matrice_pratica_legale", f"Matrice pratica legale non interrogabile: {exc}")
        result = self._plain_result("matrice_pratica_legale", context, rows, "matrice_pratica")
        result.permission = decision
        if not rows:
            result.coverage_gaps.append("Nessuna scheda pratica legale trovata per la domanda.")
        return result

    def get_editor_ai_status(self, context: OperationalQueryContext) -> OperationalToolResult:
        decision = self._decision("editor_ai", context)
        if not decision.allowed:
            return self._blocked("editor_ai", decision)
        row = {
            "id": "editor_ai",
            "titolo": "Editor normale e professionale con Lex",
            "stato": "attivo",
            "capabilities": [
                "bootstrap contestuale sul fascicolo",
                "selezione template reali",
                "generazione bozza nell'editor professionale",
                "rilettura documento editor",
                "proposte di modifica pending",
                "export governato",
            ],
            "tools": [
                "list_template_atti",
                "read_template_atto",
                "collect_fascicolo_context",
                "generate_editor_draft",
                "read_editor_document",
                "propose_editor_edits",
                "export_editor_document",
            ],
            "warnings": [
                "Lex non deve presentare la bozza come conforme automaticamente.",
                "Le modifiche restano in attesa finche' l'utente non le accetta o rifiuta.",
            ],
        }
        return self._plain_result("editor_ai", context, [row], "editor_ai")

    def _legal_intelligence_normative_items(self, manager: Any, query: str, *, limit: int = 12) -> list[dict[str, Any]]:
        normative_tables = getattr(manager, "normative_tables", None)
        if normative_tables is None:
            return []
        rows_fn = getattr(normative_tables, "rows", None)
        snapshot_fn = getattr(normative_tables, "snapshot", None)
        catalog_fn = getattr(normative_tables, "catalogo_riferimenti_normativi", None)
        try:
            snapshot = snapshot_fn() if callable(snapshot_fn) else {}
        except Exception:
            snapshot = {}
        items: list[dict[str, Any]] = []
        for table in list((snapshot if isinstance(snapshot, dict) else {}).get("tabelle") or []):
            if not isinstance(table, dict):
                continue
            table_id = clean_spaces(table.get("id"))
            sample_rows: list[dict[str, Any]] = []
            if callable(rows_fn) and table_id:
                try:
                    sample_rows = [serialize_generic(row) for row in list(rows_fn(table_id) or [])[:3]]
                except Exception:
                    sample_rows = []
            sources = list(table.get("sources") or [])
            item = {
                "kind": "tabella_normativa",
                "id": table_id,
                "titolo": clean_spaces(table.get("title") or table_id),
                "categoria": clean_spaces(table.get("category")),
                "descrizione": clean_spaces(table.get("description")),
                "stato": clean_spaces(table.get("sync_status")),
                "ultimo_aggiornamento": clean_spaces(table.get("last_synced_at")),
                "avviso": clean_spaces(table.get("last_warning")),
                "fonti": [
                    {
                        "codice": clean_spaces(source.get("code")),
                        "titolo": clean_spaces(source.get("title")),
                        "url": clean_spaces(source.get("url")),
                    }
                    for source in sources
                    if isinstance(source, dict)
                ],
                "righe_campione": sample_rows,
                "uso_operativo": _normative_operational_use(table),
                "controlli_lex": _normative_lex_checks(table),
            }
            if _row_matches(item, query):
                items.append(item)
        try:
            references = list(catalog_fn() or []) if callable(catalog_fn) else list((snapshot if isinstance(snapshot, dict) else {}).get("riferimenti_normativi") or [])
        except Exception:
            references = list((snapshot if isinstance(snapshot, dict) else {}).get("riferimenti_normativi") or [])
        for ref in references:
            if not isinstance(ref, dict):
                continue
            item = {
                "kind": "riferimento_normativo",
                "id": clean_spaces(ref.get("reference_code") or ref.get("id")),
                "titolo": clean_spaces(ref.get("title")),
                "articolo": clean_spaces(ref.get("article")),
                "descrizione": clean_spaces(ref.get("description")),
                "url": clean_spaces(ref.get("url")),
                "aree": list(ref.get("areas") or []),
                "tipologie": list(ref.get("tipologie_labels") or []),
                "motori": list(ref.get("motori") or []),
                "redattori": list(ref.get("redattori") or []),
                "uso_operativo": "collegare norma, modello, motore di calcolo, scadenziario e strategia del fascicolo",
                "controlli_lex": [
                    "verificare testo vigente e fonte prima di citare in atto",
                    "controllare se il riferimento genera scadenze, costi, prove o modelli da produrre",
                ],
            }
            if _row_matches(item, query):
                items.append(item)
        return items[: max(1, int(limit or 1))]

    def get_legal_intelligence_items(self, query: str, context: OperationalQueryContext, *, limit: int = 12) -> OperationalToolResult:
        decision = self._decision("legal_intelligence", context)
        if not decision.allowed:
            return self._blocked("legal_intelligence", decision)
        try:
            manager = self._manager("legal_intelligence", "get_legal_intelligence", context)
            alerts = list(_call(manager, "recent_alerts", limit=limit) or [])
            fonti = list(_call(manager, "catalogo_fonti") or [])[:limit]
            rows = [{"kind": "alert", **serialize_generic(item)} for item in alerts]
            rows.extend({"kind": "fonte", **serialize_generic(item)} for item in fonti)
            rows.extend(self._legal_intelligence_normative_items(manager, query, limit=limit))
        except Exception as exc:
            return self._unavailable("legal_intelligence", f"Legal intelligence non disponibile: {exc}")
        return self._plain_result("legal_intelligence", context, rows[:limit], "legal_intelligence")

    def get_update_intelligence_items(self, query: str, context: OperationalQueryContext, *, limit: int = 12) -> OperationalToolResult:
        decision = self._decision("update_intelligence", context)
        if not decision.allowed:
            return self._blocked("update_intelligence", decision)
        try:
            from web.helpers import get_legal_update_pipeline

            pipeline = self.repositories.get("update_intelligence") or get_legal_update_pipeline()
            repo = getattr(pipeline, "repo", None) or getattr(pipeline, "repository", None)
            if not query and repo is not None and hasattr(repo, "list_published_normative"):
                rows = list(repo.list_published_normative(limit=limit))
            elif repo is not None and hasattr(repo, "search_lex_sources"):
                rows = list(repo.search_lex_sources(query, limit=limit))
                rows = _filter_official_lookup_rows(query, rows)
            else:
                snapshot = _call(pipeline, "dashboard_snapshot") or {}
                rows = list((snapshot if isinstance(snapshot, dict) else {}).get("recent_news") or [])[:limit]
        except Exception as exc:
            return self._unavailable("update_intelligence", f"Update intelligence non disponibile: {exc}")
        return self._plain_result("update_intelligence", context, [serialize_generic(item) for item in rows], "update_intelligence")

    def search_legal_sources(self, query: str, context: OperationalQueryContext, *, limit: int = 12) -> OperationalToolResult:
        decision = self._decision("fonti_ufficiali", context)
        if not decision.allowed:
            return self._blocked("fonti_ufficiali", decision)
        try:
            from lex.legal_sources.tools import search_legal_sources

            payload = search_legal_sources(query, limit=limit)
            rows = list(((payload.get("data") or {}).get("passages")) or [])
            rows = _filter_specific_official_source_passages(query, rows)
        except Exception as exc:
            rows = []
            engine_error = clean_spaces(str(exc))
        else:
            engine_error = ""
        source_delivery_rows: list[dict[str, Any]] = []
        if not rows:
            source_delivery_rows = _source_delivery_rows_for_query(query, limit=limit)
            rows = source_delivery_rows
        elif _query_needs_source_delivery_profile(query):
            source_delivery_rows = _source_delivery_rows_for_query(query, limit=limit)
            if source_delivery_rows:
                rows = [*source_delivery_rows, *rows]
        result = self._plain_result("fonti_ufficiali", context, rows, "fonte_ufficiale")
        if not rows:
            result.coverage_gaps.append("Nessuna fonte ufficiale citabile trovata nell'indice locale configurato.")
        elif engine_error:
            result.coverage_gaps.append(
                "Indice locale fonti ufficiali non disponibile; ho usato il catalogo operativo delle fonti già censite."
            )
        if rows and any(clean_spaces(row.get("kind")) == "centro_fonti_operativo" for row in rows):
            result.coverage_gaps.append(
                "Alcune fonti sono catalogate o governate ma possono richiedere acquisizione del documento prima della citazione in atto."
            )
        return result

    def search_free_public_web(self, query: str, context: OperationalQueryContext, *, limit: int = 4) -> OperationalToolResult:
        decision = self._decision("web_libero", context)
        if not decision.allowed:
            return self._blocked("web_libero", decision)
        try:
            helper = self.repositories.get("web_libero")
            if helper is not None and hasattr(helper, "search_free_public_web"):
                rows = list(helper.search_free_public_web(query, limit=limit))
            else:
                from lex.retrieval.official_web import search_free_public_web

                rows = list(search_free_public_web(query, limit_results=limit))
        except Exception as exc:
            return self._unavailable("web_libero", f"Ricerca web libera non disponibile: {exc}")
        data = [serialize_generic(item) for item in rows[: max(1, int(limit or 1))]]
        result = self._plain_result("web_libero", context, data, "ricerca_web")
        result.permission = decision
        if not data:
            result.coverage_gaps.append("Ricerca web libera eseguita senza risultati utili per integrare gli articoli.")
        return result

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _decision(self, source_id: str, context: OperationalQueryContext):
        source = self.registry.get(source_id)
        if source is None:
            from .models import PermissionDecision

            return PermissionDecision(False, source_id, reason="source_not_registered")
        return self.guard.check_source(context, source)

    def _blocked(self, source_id: str, decision) -> OperationalToolResult:
        return OperationalToolResult(
            False,
            source_id,
            coverage_gaps=[f"Accesso a {source_id} non consentito."],
            permission=decision,
            blocked_reason=decision.reason,
        )

    def _unavailable(self, source_id: str, message: str) -> OperationalToolResult:
        return OperationalToolResult(False, source_id, coverage_gaps=[message], blocked_reason="source_unavailable")

    def _manager(self, source_id: str, helper_name: str, context: OperationalQueryContext | None = None) -> Any:
        if source_id in self.repositories:
            return self.repositories[source_id]
        tenant_manager = self._tenant_manager(source_id, context)
        if tenant_manager is not None:
            return tenant_manager
        if helper_name == "get_messaggi":
            from pct.messaggi import GestioneMessaggi
            paths = self._tenant_paths(context)
            if paths.get("MESSAGGI_DB"):
                return GestioneMessaggi(config=None, db_path=paths["MESSAGGI_DB"])
            from flask import current_app

            from web.services.tenant_paths import tenant_data_path

            db_path = tenant_data_path("MESSAGGI_DB", current_app.config.get("MESSAGGI_DB", ""), require_tenant=True)
            return GestioneMessaggi(config=None, db_path=db_path)
        if helper_name == "get_email_pec":
            return self._email_manager("email_pec", context)
        if helper_name == "get_email_ordinaria":
            return self._email_manager("email_ordinaria", context)
        from web import helpers

        helper = getattr(helpers, helper_name)
        return helper()

    def _tenant_paths(self, context: OperationalQueryContext | None) -> dict[str, str]:
        tenant_id = clean_spaces(getattr(context, "tenant_id", "") if context is not None else "")
        if not tenant_id:
            return {}
        try:
            from flask import current_app, has_app_context

            if not has_app_context():
                return {}
            from pct.tenant import GestioneTenant

            registry = current_app.config.get("TENANTS_REGISTRY", "")
            if not registry:
                return {}
            manager = GestioneTenant(registry_path=registry)
            if not manager.get(tenant_id):
                return {}
            return manager.percorsi_dati(tenant_id, reconcile_aliases=False)
        except Exception:
            return {}

    def _tenant_aliases(self, context: OperationalQueryContext | None) -> list[str]:
        aliases: list[str] = []

        def add(value: Any) -> None:
            clean = clean_spaces(value)
            if clean and clean not in aliases:
                aliases.append(clean)

        add(getattr(context, "tenant_id", "") if context is not None else "")
        user = getattr(context, "user", None) if context is not None else None
        for attr in ("tenant_slug", "tenant_id", "tenant_storage_key"):
            add(getattr(user, attr, ""))
        data_roots: list[Path] = []
        try:
            from flask import current_app, g, has_app_context

            if has_app_context():
                for attr in ("tenant_slug", "auth_tenant_slug", "tenant_id", "tenant_storage_key"):
                    add(getattr(g, attr, ""))
                data_paths = getattr(g, "data_paths", {}) or {}
                for path_value in list(data_paths.values()):
                    path_text = clean_spaces(path_value)
                    if not path_text:
                        continue
                    path = Path(path_text)
                    parts = list(path.parts)
                    for index, part in enumerate(parts):
                        if part == "tenants" and index + 1 < len(parts):
                            add(parts[index + 1])
                            data_roots.append(Path(*parts[:index]) if index else Path("."))
                            break
                for key in ("DATA_DIR", "RUNTIME_DATA_DIR"):
                    configured = clean_spaces(current_app.config.get(key))
                    if configured:
                        data_roots.append(Path(configured))
                registry = clean_spaces(current_app.config.get("TENANTS_REGISTRY"))
                if registry:
                    registry_path = Path(registry)
                    data_roots.append(registry_path.parent)
        except Exception:
            pass
        data_roots.append(Path("data"))

        known = set(aliases)
        for root in data_roots:
            directory_path = root / "tenant_user_directory.json"
            if not directory_path.exists():
                continue
            try:
                payload = json.loads(directory_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            rows: list[dict[str, Any]] = []
            for section in ("users", "emails"):
                section_payload = payload.get(section) if isinstance(payload, dict) else {}
                if isinstance(section_payload, dict):
                    rows.extend(row for row in section_payload.values() if isinstance(row, dict))
            for row in rows:
                row_aliases = {
                    clean_spaces(row.get("tenant_id")),
                    clean_spaces(row.get("tenant_slug")),
                    clean_spaces(row.get("tenant_storage_key")),
                }
                row_aliases.discard("")
                if row_aliases and row_aliases.intersection(known):
                    for alias in row_aliases:
                        add(alias)
                    known.update(row_aliases)
        return aliases

    def _resolve_sqlite_tenant_id(self, db_path: Path, preferred: str, aliases: list[str]) -> str:
        accepted = [alias for alias in aliases if alias]
        if preferred and preferred not in accepted:
            accepted.insert(0, preferred)
        if not db_path.exists() or not accepted:
            return preferred or (accepted[0] if accepted else "default")
        try:
            with sqlite3.connect(db_path) as con:
                rows = [
                    str(row[0] or "")
                    for row in con.execute("SELECT DISTINCT tenant_id FROM legal_communications").fetchall()
                    if str(row[0] or "").strip()
                ]
                available = [alias for alias in accepted if alias in rows]
                if not available:
                    return preferred or accepted[0]
                scores: dict[str, int] = {alias: 0 for alias in available}
                for table, weight in (
                    ("legal_communications", 1),
                    ("legal_events", 2),
                    ("pec_receipt_events", 4),
                    ("notification_jobs", 3),
                    ("legal_deadlines", 3),
                    ("agenda_events", 2),
                ):
                    try:
                        table_rows = con.execute(
                            f"SELECT tenant_id, COUNT(*) FROM {table} WHERE tenant_id IN ({','.join('?' for _ in available)}) GROUP BY tenant_id",
                            available,
                        ).fetchall()
                    except Exception:
                        continue
                    for tenant_value, count in table_rows:
                        tenant_key = str(tenant_value or "")
                        if tenant_key in scores:
                            scores[tenant_key] += int(count or 0) * weight
        except Exception:
            return preferred or accepted[0]
        best = max(available, key=lambda alias: (scores.get(alias, 0), 1 if alias == preferred else 0))
        if scores.get(best, 0) > 0:
            return best
        if preferred and preferred in available:
            return preferred
        for alias in available:
            return alias
        return preferred or accepted[0]

    def _tenant_manager(self, source_id: str, context: OperationalQueryContext | None) -> Any | None:
        paths = self._tenant_paths(context)
        if not paths:
            return None
        try:
            from pct.storage import StudioDB

            studio_db = StudioDB.get(paths["STUDIO_DB"])
            if source_id == "clienti":
                from pct.clienti import GestioneClienti

                return GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=studio_db)
            if source_id == "soggetti":
                from pct.soggetti import GestioneSoggetti

                return GestioneSoggetti(paths["SOGGETTI_DB"], paths["SOGGETTI_PARTI_DB"], studio_db=studio_db)
            if source_id == "fascicoli":
                from pct.fascicoli import GestioneFascicoli

                return GestioneFascicoli(
                    db_path=paths["FASCICOLI_DB"],
                    documents_dir=paths["FASCICOLI_DOCS"],
                    archive_dir=paths["FASCICOLI_ARCH"],
                    studio_db=studio_db,
                )
            if source_id == "agenda":
                from pct.agenda import Agenda

                return Agenda(db_path=paths["AGENDA_DB"], studio_db=studio_db)
            if source_id == "scadenziario":
                from pct.scadenziario import GestioneScadenziario

                return GestioneScadenziario(db_path=paths["SCADENZIARIO_DB"], studio_db=studio_db)
            if source_id in {"preventivi", "conferimenti"}:
                from pct.preventivi import GestionePreventivi

                return GestionePreventivi(db_path=paths["PREVENTIVI_DB"], studio_db=studio_db)
            if source_id == "fatturazione":
                from pct.fatturazione import GestioneFatturazione

                return GestioneFatturazione(db_path=paths["FATTURAZIONE_DB"], studio_db=studio_db)
            if source_id == "timesheet":
                from pct.timesheet import GestioneTimesheet

                return GestioneTimesheet(db_path=paths["TIMESHEET_DB"], studio_db=studio_db)
            if source_id == "pagamenti":
                from pct.pagamenti import GestionePagamenti

                return GestionePagamenti(db_dir=paths["PAGAMENTI_DIR"], studio_db=studio_db)
        except Exception:
            return None
        return None

    def _safe_manager(self, source_id: str, factory: Callable[[], Any]) -> Any | None:
        if source_id in self.repositories:
            return self.repositories[source_id]
        try:
            return factory()
        except Exception:
            return None

    def _template_manager(self) -> Any:
        if "template_atti" in self.repositories:
            return self.repositories["template_atti"]
        try:
            from flask import current_app

            from pct.template_atti import GestioneTemplateAtti
            from web.services.tenant_paths import tenant_data_path

            db_path = tenant_data_path("TEMPLATE_ATTI_DB", current_app.config.get("TEMPLATE_ATTI_DB", ""), require_tenant=True)
            return GestioneTemplateAtti(db_path=db_path)
        except Exception:
            return None

    def _list_by_method(
        self,
        source_id: str,
        context: OperationalQueryContext,
        helper_name: str,
        method_name: str,
        identifier: str,
        object_type: str,
    ) -> OperationalToolResult:
        decision = self._decision(source_id, context)
        if not decision.allowed:
            return self._blocked(source_id, decision)
        manager = self._safe_manager(source_id, lambda: self._manager(source_id, helper_name, context))
        if manager is None:
            return self._unavailable(source_id, f"Repository {source_id} non disponibile.")
        try:
            rows = list(_call(manager, method_name, identifier) or [])
        except Exception as exc:
            return self._unavailable(source_id, f"Sorgente {source_id} non interrogabile: {exc}")
        return self._rows_result(source_id, context, rows, serialize_generic, object_type, decision)

    def _email_manager(self, source_id: str, context: OperationalQueryContext | None = None) -> Any:
        if source_id in self.repositories:
            return self.repositories[source_id]
        paths = self._tenant_paths(context)
        if paths:
            from pct.email_client import GestioneEmailRicevute

            key = "EMAIL_CASELLA_DB" if source_id == "email_pec" else "EMAIL_ORDINARIA_DB"
            db_path = paths.get(key, "")
            if db_path:
                return GestioneEmailRicevute(db_path=db_path)
        from flask import current_app

        from pct.email_client import GestioneEmailRicevute
        from web.services.tenant_paths import tenant_data_path

        key = "EMAIL_CASELLA_DB" if source_id == "email_pec" else "EMAIL_ORDINARIA_DB"
        db_path = tenant_data_path(key, current_app.config.get(key, ""), require_tenant=True)
        return GestioneEmailRicevute(db_path=db_path)

    def _pec_audit_repository(self, context: OperationalQueryContext | None = None) -> Any | None:
        if "pec_audit" in self.repositories:
            return self.repositories["pec_audit"]
        try:
            from pathlib import Path

            from flask import current_app, g

            from pct.pec_pipeline import PecAuditRepository
            from web.services.tenant_paths import tenant_data_path

            email_db = Path(tenant_data_path("EMAIL_CASELLA_DB", current_app.config.get("EMAIL_CASELLA_DB", ""), require_tenant=True))
            data_paths = getattr(g, "data_paths", {}) or {}
            db_path = Path(str(data_paths.get("PEC_AUDIT_DB") or email_db.parent / "pec_audit.sqlite"))
            if not db_path.exists():
                return None
            preferred_tenant_id = clean_spaces(
                getattr(g, "tenant_slug", "")
                or getattr(g, "auth_tenant_slug", "")
                or getattr(context, "tenant_id", "")
            ) or "default"
            tenant_id = self._resolve_sqlite_tenant_id(db_path, preferred_tenant_id, self._tenant_aliases(context))
            return PecAuditRepository(
                db_path,
                tenant_id=tenant_id,
                fascicoli_db_path=tenant_data_path("FASCICOLI_DB", current_app.config.get("FASCICOLI_DB", ""), require_tenant=True),
                fascicoli_docs_path=tenant_data_path("FASCICOLI_DOCS", current_app.config.get("FASCICOLI_DOCS", ""), require_tenant=True),
                scadenziario_db_path=tenant_data_path("SCADENZIARIO_DB", current_app.config.get("SCADENZIARIO_DB", ""), require_tenant=True),
            )
        except Exception:
            return None

    def _pec_control_tower_repository(self, context: OperationalQueryContext | None = None) -> Any | None:
        if "pec_control_tower" in self.repositories:
            return self.repositories["pec_control_tower"]
        try:
            from pathlib import Path

            from flask import current_app, g

            from pct.pec_control_tower import PecControlTowerRepository
            from web.services.tenant_paths import tenant_data_path

            email_db = Path(tenant_data_path("EMAIL_CASELLA_DB", current_app.config.get("EMAIL_CASELLA_DB", ""), require_tenant=True))
            data_paths = getattr(g, "data_paths", {}) or {}
            db_path = Path(str(data_paths.get("PEC_CONTROL_TOWER_DB") or email_db.parent / "pec_control_tower.sqlite"))
            tenant_id = clean_spaces(
                getattr(g, "tenant_slug", "")
                or getattr(g, "auth_tenant_slug", "")
                or getattr(context, "tenant_id", "")
            ) or "default"
            tenant_id = self._resolve_sqlite_tenant_id(db_path, tenant_id, self._tenant_aliases(context))
            return PecControlTowerRepository(
                db_path,
                tenant_id=tenant_id,
                fascicoli_db_path=tenant_data_path("FASCICOLI_DB", current_app.config.get("FASCICOLI_DB", ""), require_tenant=True),
                fascicoli_docs_path=tenant_data_path("FASCICOLI_DOCS", current_app.config.get("FASCICOLI_DOCS", ""), require_tenant=True),
                scadenziario_db_path=tenant_data_path("SCADENZIARIO_DB", current_app.config.get("SCADENZIARIO_DB", ""), require_tenant=True),
                agenda_db_path=tenant_data_path("AGENDA_DB", current_app.config.get("AGENDA_DB", ""), require_tenant=True),
            )
        except Exception:
            return None

    def _backfill_pec_control_tower(self, context: OperationalQueryContext, repo: Any) -> dict[str, Any]:
        enabled = str(os.getenv("IUSENTRA_PEC_CONTROL_AUTO_BACKFILL", "1") or "1").strip().lower()
        if enabled in {"0", "false", "no", "off"}:
            return {}
        backfill = getattr(repo, "backfill_from_email_archive", None)
        if not callable(backfill):
            return {}
        try:
            limit = max(1, min(int(os.getenv("IUSENTRA_PEC_CONTROL_AUTO_BACKFILL_LIMIT", "250") or "250"), 5000))
        except ValueError:
            limit = 250
        try:
            max_seconds = max(1.0, min(float(os.getenv("IUSENTRA_PEC_CONTROL_AUTO_BACKFILL_SECONDS", "6") or "6"), 30.0))
        except ValueError:
            max_seconds = 6.0
        manager = self._safe_manager("email_pec", lambda: self._email_manager("email_pec", context))
        if manager is None:
            return {"ok": False, "errors": [{"email_id": "email_pec", "errore": "Casella PEC locale non disponibile."}]}
        try:
            return dict(backfill(manager, limit=limit, actor="lex-ai", max_seconds=max_seconds))
        except Exception as exc:
            return {"ok": False, "errors": [{"email_id": "pec-control-tower", "errore": str(exc)[:180]}]}

    def _list_email_messages(
        self,
        source_id: str,
        context: OperationalQueryContext,
        *,
        query: str = "",
        folder: str = "",
        con_allegati: bool = False,
        limit: int = 20,
    ) -> OperationalToolResult:
        decision = self._decision(source_id, context)
        if not decision.allowed:
            return self._blocked(source_id, decision)
        manager = self._safe_manager(source_id, lambda: self._email_manager(source_id, context))
        if manager is None:
            return self._unavailable(source_id, f"Casella {source_id} non disponibile.")
        try:
            rows = list(
                manager.tutte(
                    cartella=folder or None,
                    q=query,
                    con_allegati=con_allegati,
                )
            )
            rows = sorted(rows, key=_email_sort_key, reverse=True)[: max(1, int(limit or 20))]
        except Exception as exc:
            return self._unavailable(source_id, f"Casella {source_id} non interrogabile: {exc}")
        return self._rows_result(source_id, context, rows, serialize_email_message, "email", decision)

    def _get_email_message(self, source_id: str, email_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        decision = self._decision(source_id, context)
        if not decision.allowed:
            return self._blocked(source_id, decision)
        manager = self._safe_manager(source_id, lambda: self._email_manager(source_id, context))
        if manager is None:
            return self._unavailable(source_id, f"Casella {source_id} non disponibile.")
        try:
            row = getattr(manager, "get", lambda _id: None)(email_id)
            if row is None:
                for candidate in list(manager.tutte()):
                    if clean_spaces(getattr(candidate, "id", "") or _dict_get(candidate, "id")) == clean_spaces(email_id):
                        row = candidate
                        break
        except Exception as exc:
            return self._unavailable(source_id, f"Casella {source_id} non interrogabile: {exc}")
        if row is None:
            return OperationalToolResult(False, source_id, coverage_gaps=["Email non trovata nella casella autorizzata."], permission=decision)
        return self._rows_result(
            source_id,
            context,
            [row],
            lambda item: serialize_email_message(item, include_body=True),
            "email",
            decision,
        )

    def _list_email_attachments(self, source_id: str, email_id: str, context: OperationalQueryContext) -> OperationalToolResult:
        decision = self._decision(source_id, context)
        if not decision.allowed:
            return self._blocked(source_id, decision)
        manager = self._safe_manager(source_id, lambda: self._email_manager(source_id, context))
        if manager is None:
            return self._unavailable(source_id, f"Casella {source_id} non disponibile.")
        try:
            row = getattr(manager, "get", lambda _id: None)(email_id)
            if row is None:
                for candidate in list(manager.tutte()):
                    if clean_spaces(getattr(candidate, "id", "") or _dict_get(candidate, "id")) == clean_spaces(email_id):
                        row = candidate
                        break
            if row is None:
                return OperationalToolResult(False, source_id, coverage_gaps=["Email non trovata nella casella autorizzata."], permission=decision)
            attachments = []
            for index, attachment in enumerate(list(getattr(row, "allegati", []) or [])):
                available = bool(getattr(manager, "allegato_disponibile", lambda *_args: False)(row, index))
                attachments.append(serialize_email_attachment(attachment, index=index, available=available))
        except Exception as exc:
            return self._unavailable(source_id, f"Allegati {source_id} non interrogabili: {exc}")
        result = self._plain_result(source_id, context, attachments, "allegato_email")
        result.permission = decision
        if not attachments:
            result.coverage_gaps.append("Nessun allegato disponibile per questa email.")
        return result

    def _search(
        self,
        source_id: str,
        context: OperationalQueryContext,
        *,
        query: str,
        limit: int,
        manager_factory: Callable[[], Any],
        search_method: str,
        all_method: str,
        serializer: Callable[[Any], dict[str, Any]],
        object_type: str,
    ) -> OperationalToolResult:
        decision = self._decision(source_id, context)
        if not decision.allowed:
            return self._blocked(source_id, decision)
        manager = self._safe_manager(source_id, manager_factory)
        if manager is None:
            return self._unavailable(source_id, f"Repository {source_id} non disponibile.")
        try:
            if clean_spaces(query) and hasattr(manager, search_method):
                rows = list(getattr(manager, search_method)(query))
                if not rows and hasattr(manager, all_method):
                    rows = [
                        row
                        for row in list(getattr(manager, all_method)())
                        if _row_matches(serializer(row), query)
                    ]
            else:
                rows = list(getattr(manager, all_method)())
        except Exception as exc:
            return self._unavailable(source_id, f"Sorgente {source_id} non interrogabile: {exc}")
        return self._rows_result(source_id, context, rows[:limit], serializer, object_type, decision)

    def _get(
        self,
        source_id: str,
        context: OperationalQueryContext,
        *,
        identifier: str,
        manager_factory: Callable[[], Any],
        serializer: Callable[[Any], dict[str, Any]],
        object_type: str,
        get_method: str = "get",
    ) -> OperationalToolResult:
        decision = self._decision(source_id, context)
        if not decision.allowed:
            return self._blocked(source_id, decision)
        manager = self._safe_manager(source_id, manager_factory)
        if manager is None:
            return self._unavailable(source_id, f"Repository {source_id} non disponibile.")
        try:
            row = getattr(manager, get_method)(identifier)
        except Exception as exc:
            return self._unavailable(source_id, f"Sorgente {source_id} non interrogabile: {exc}")
        if row is None:
            return OperationalToolResult(
                False,
                source_id,
                data=None,
                coverage_gaps=[f"Nessun {object_type} trovato per l'identificativo indicato."],
                permission=decision,
            )
        return self._rows_result(source_id, context, [row], serializer, object_type, decision)

    def _rows_result(
        self,
        source_id: str,
        context: OperationalQueryContext,
        rows: list[Any],
        serializer: Callable[[Any], dict[str, Any]],
        object_type: str,
        decision,
    ) -> OperationalToolResult:
        allowed_rows = [row for row in rows if self.guard.record_belongs_to_tenant(context, row)]
        data = [serializer(row) for row in allowed_rows]
        result = self._plain_result(source_id, context, data, object_type)
        result.permission = decision
        if len(allowed_rows) < len(rows):
            result.coverage_gaps.append("Alcuni risultati sono stati esclusi per tenant diverso.")
        if not data:
            result.coverage_gaps.append(f"Nessun dato reale disponibile dalla sorgente {source_id}.")
        return result

    def _plain_result(self, source_id: str, context: OperationalQueryContext, data: list[dict[str, Any]], object_type: str) -> OperationalToolResult:
        data = [_with_action_links(source_id, object_type, dict(row)) for row in data]
        sources = [
            self._source_ref(
                source_id,
                context,
                object_type=object_type,
                object_id=clean_spaces(row.get("id") or row.get("numero") or row.get("number") or row.get("source_id") or ""),
                title=clean_spaces(
                    row.get("nome_completo")
                    or row.get("titolo")
                    or row.get("title")
                    or row.get("oggetto")
                    or row.get("numero")
                    or row.get("number")
                    or row.get("nome")
                    or row.get("name")
                    or ""
                ),
                confidence=0.82 if data else 0.35,
                action_url=clean_spaces(row.get("action_url")),
                record=_card_record(row),
            )
            for row in data[:20]
        ]
        objects = [
            OperationalObjectReference(
                object_type=object_type,
                object_id=clean_spaces(row.get("id") or row.get("numero") or row.get("number") or row.get("source_id") or ""),
                label=clean_spaces(
                    row.get("nome_completo")
                    or row.get("titolo")
                    or row.get("title")
                    or row.get("oggetto")
                    or row.get("numero")
                    or row.get("number")
                    or row.get("nome")
                    or row.get("name")
                    or ""
                ),
                source_id=source_id,
                action_url=clean_spaces(row.get("action_url")),
            )
            for row in data[:20]
        ]
        objects.extend(_email_attachment_objects(source_id, data[:20]))
        return OperationalToolResult(bool(data), source_id, data=data, sources=sources, objects=objects)

    def _filter_text_rows(
        self,
        source_id: str,
        context: OperationalQueryContext,
        rows: list[Any],
        query: str,
        limit: int,
        decision,
        object_type: str,
    ) -> OperationalToolResult:
        terms = _terms(query)
        filtered = []
        for row in rows:
            payload = serialize_generic(row)
            if not terms or _row_matches(payload, query):
                filtered.append(row)
        return self._rows_result(source_id, context, filtered[:limit], serialize_generic, object_type, decision)

    def _source_ref(
        self,
        source_id: str,
        context: OperationalQueryContext,
        *,
        object_type: str,
        object_id: str = "",
        title: str = "",
        confidence: float = 0.0,
        action_url: str = "",
        record: dict[str, Any] | None = None,
    ) -> OperationalSourceReference:
        source = self.registry.get(source_id)
        permission = ""
        if source and source.required_permissions:
            permission = ", ".join(source.required_permissions)
        return OperationalSourceReference(
            source_id=source_id,
            source_name=source.display_name if source else source_id,
            source_type=source.source_type if source else source_id,
            object_type=object_type,
            object_id=object_id,
            title=title,
            confidence=confidence,
            internal=bool(source.internal if source else True),
            permission_applied=permission or "ai.usa",
            metadata={"tenant_id": context.tenant_id, "action_url": clean_spaces(action_url), "record": _card_record(record or {})},
        )

    def _document_ai_rows(self, fascicolo_id: str, context: OperationalQueryContext) -> list[dict[str, Any]]:
        try:
            from pct.document_intelligence.repository import DocumentAIRepository
            from pct.document_intelligence.service import DocumentAIService
            paths = self._tenant_paths(context)
            if paths:
                fascicoli_db = paths["FASCICOLI_DB"]
                fascicoli_manager = self._tenant_manager("fascicoli", context)
            else:
                from flask import current_app
                from web.helpers import get_fascicoli
                from web.services.tenant_paths import tenant_data_path

                fascicoli_db = tenant_data_path("FASCICOLI_DB", current_app.config.get("FASCICOLI_DB", ""), require_tenant=True)
                fascicoli_manager = get_fascicoli()
            repository = self.repositories.get("documenti_ai") or DocumentAIRepository.from_fascicoli_db(fascicoli_db)
            service = DocumentAIService(repository, fascicoli_manager)
            rows = service.list_fascicolo_documents(context.tenant_id or "default", fascicolo_id, context.user)
            payload: list[dict[str, Any]] = []
            for row in rows:
                serialized = serialize_documento(row)
                if serialized.get("status") == "ready" and serialized.get("current_version_id"):
                    try:
                        extracted = service.get_fascicolo_document_text(
                            context.tenant_id or "default",
                            fascicolo_id,
                            str(serialized.get("id") or ""),
                            context.user,
                        )
                        excerpt = _document_ai_excerpt(getattr(extracted, "text", "") or "")
                        if excerpt:
                            serialized["anteprima"] = excerpt
                            serialized["summary"] = excerpt
                            serialized["content"] = excerpt
                            serialized["extraction_engine"] = getattr(extracted, "extraction_engine", "")
                            serialized["text_available"] = True
                    except Exception as exc:
                        serialized["text_available"] = False
                        serialized["text_read_warning"] = clean_spaces(str(exc))[:220]
                payload.append(serialized)
            return payload
        except Exception:
            return []

    def _document_file_row(self, manager: Any, fascicolo_id: str, document: Any) -> dict[str, Any]:
        if manager is None or document is None:
            return {}
        document_id = clean_spaces(getattr(document, "id", "") or _dict_get(document, "id"))
        if not document_id:
            return {}
        try:
            resolver = getattr(manager, "percorso_documento_lettura", None)
            if callable(resolver):
                path = resolver(fascicolo_id, document_id)
            else:
                from pathlib import Path

                root_raw = clean_spaces(str(getattr(manager, "documents_dir", "") or ""))
                relative = clean_spaces(getattr(document, "percorso", "") or _dict_get(document, "percorso")).replace("\\", "/")
                if not root_raw or not relative:
                    return {}
                root = Path(root_raw).resolve()
                rel_path = Path(relative)
                if rel_path.is_absolute():
                    return {}
                path = (root / rel_path).resolve()
                try:
                    path.relative_to(root)
                except ValueError:
                    return {}
            from pathlib import Path

            path = Path(path)
            if not path.exists() or not path.is_file():
                return {"text_available": False, "text_read_warning": "File del documento non trovato nel fascicolo."}
            from lex.tools._doc_extractor import extract_text_from_file

            text = extract_text_from_file(path)
            if text.startswith("[Impossibile leggere"):
                return {"text_available": False, "text_read_warning": _document_ai_excerpt(text, limit=220)}
            excerpt = _document_ai_excerpt(text)
            if not excerpt:
                return {"text_available": False, "text_read_warning": "Documento presente, ma senza testo estraibile in lettura rapida."}
            return {
                "anteprima": excerpt,
                "summary": excerpt,
                "content": excerpt,
                "text_available": True,
                "extraction_engine": "fascicolo_file",
            }
        except Exception as exc:
            return {"text_available": False, "text_read_warning": clean_spaces(str(exc))[:220]}

    def _party_belongs_to_tenant(self, context: OperationalQueryContext, row: Any) -> bool:
        if isinstance(row, (tuple, list)):
            return all(self.guard.record_belongs_to_tenant(context, item) for item in row[:2] if item is not None)
        if isinstance(row, dict) and ("parte" in row or "soggetto" in row):
            return all(
                self.guard.record_belongs_to_tenant(context, item)
                for item in (row.get("parte"), row.get("soggetto"))
                if item is not None
            )
        return self.guard.record_belongs_to_tenant(context, row)


def _with_action_links(source_id: str, object_type: str, row: dict[str, Any]) -> dict[str, Any]:
    action_url = clean_spaces(row.get("action_url")) or _action_url(source_id, object_type, row)
    if action_url:
        row["action_url"] = action_url
    if source_id == "pec_audit":
        message_id = clean_spaces(row.get("id"))
        if message_id:
            row.setdefault("mime_url", f"/api/pec/messages/{message_id}/mime")
    if source_id == "pec_control_tower":
        object_id = clean_spaces(row.get("id"))
        if object_id:
            row.setdefault("action_url", f"/email/?pec_control_tower={object_id}")
    if source_id in {"email_pec", "email_ordinaria"}:
        message_url = _action_url(source_id, "email", row)
        if message_url:
            row["action_url"] = message_url
        attachments = []
        for attachment in list(row.get("allegati") or [])[:20]:
            if not isinstance(attachment, dict):
                continue
            enriched = dict(attachment)
            index = _int(enriched.get("index"))
            base = "/email/messaggio" if source_id == "email_pec" else "/email-ordinaria/messaggio"
            email_id = clean_spaces(row.get("id"))
            if email_id:
                enriched["view_url"] = f"{base}/{email_id}/allegato/{index}"
                enriched["download_url"] = f"{base}/{email_id}/allegato/{index}?download=1"
            attachments.append(enriched)
        row["allegati"] = attachments
    return row


def _document_ai_excerpt(value: Any, *, limit: int = 1200) -> str:
    text = clean_spaces(value)
    if not text:
        return ""
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def _action_url(source_id: str, object_type: str, row: dict[str, Any]) -> str:
    object_id = clean_spaces(row.get("id") or row.get("numero") or row.get("number") or row.get("source_id"))
    if not object_id:
        return ""
    if source_id == "clienti" or object_type == "cliente":
        return f"/clienti/{object_id}/cartella"
    if source_id == "soggetti" and object_type in {"soggetto", "parte"}:
        if object_type == "parte" and clean_spaces(row.get("id_fascicolo")):
            return f"/fascicoli/{clean_spaces(row.get('id_fascicolo'))}"
        return f"/soggetti/{object_id}"
    if source_id == "fascicoli" or object_type == "fascicolo":
        return f"/fascicoli/{object_id}"
    if source_id == "documenti_fascicolo" or object_type == "documento":
        fascicolo_id = clean_spaces(row.get("id_fascicolo") or row.get("fascicolo_id"))
        if fascicolo_id:
            return f"/fascicoli/{fascicolo_id}/documenti/{object_id}/editor"
    if source_id == "email_pec":
        return f"/email/messaggio/{object_id}"
    if source_id == "email_ordinaria":
        return f"/email-ordinaria/messaggio/{object_id}"
    if source_id == "pec_audit":
        return f"/email/?pec_audit={object_id}"
    if source_id == "pec_control_tower":
        return f"/email/?pec_control_tower={object_id}"
    if source_id == "agenda":
        return "/agenda"
    if source_id == "scadenziario":
        return "/scadenziario"
    if source_id == "preventivi":
        return f"/preventivi/p/{object_id}"
    if source_id == "conferimenti":
        return f"/preventivi/conferimento/{object_id}"
    if source_id == "pagamenti":
        return "/incassi-pagamenti"
    return ""


def _card_record(row: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(row, dict):
        return {}
    allowed = (
        "id",
        "numero",
        "number",
        "nome",
        "name",
        "nome_completo",
        "titolo",
        "title",
        "oggetto",
        "mittente",
        "destinatari",
        "data",
        "data_scadenza",
        "creato_il",
        "scade_il",
        "pagato_il",
        "stato",
        "stato_pct",
        "cartella",
        "origine",
        "allegati_count",
        "allegati",
        "id_cliente",
        "id_fascicolo",
        "id_parcella",
        "importo",
        "valuta",
        "descrizione",
        "action_url",
        "mime_url",
        "quality_status",
        "quality_label",
        "signature_status",
        "signature_label",
        "validation_severity",
        "event_type",
        "linked_fascicolo_id",
        "linked_fascicolo_score",
        "issues_count",
        "normative_references",
        "agent_questions",
        "recommended_actions",
        "answer_kind",
        "summary",
        "items",
        "coverage_gaps",
        "legal_category",
        "legal_event_type",
        "technical_type",
        "risk_level",
        "fascicolo_id",
    )
    payload = {key: row.get(key) for key in allowed if key in row and row.get(key) not in ("", None, [], {})}
    if "allegati" in payload and isinstance(payload["allegati"], list):
        payload["allegati"] = [dict(item) for item in payload["allegati"][:12] if isinstance(item, dict)]
    return payload


def _field_payload(raw: dict[str, Any], key: str) -> dict[str, Any]:
    fields = raw.get("fields") if isinstance(raw.get("fields"), dict) else {}
    value = fields.get(key)
    return dict(value) if isinstance(value, dict) else {}


def _field_value(raw: dict[str, Any], key: str) -> Any:
    payload = _field_payload(raw, key)
    return payload.get("value") if payload else ""


def _serialize_pec_audit_detail(raw: dict[str, Any], *, include_fields: bool = False) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    message = dict(raw.get("message") or raw)
    metadata = message.get("metadata") if isinstance(message.get("metadata"), dict) else {}
    headers = metadata.get("headers") if isinstance(metadata.get("headers"), dict) else {}
    parsed = raw.get("parsed") if isinstance(raw.get("parsed"), dict) else {}
    parsed_headers = parsed.get("headers") if isinstance(parsed.get("headers"), dict) else {}
    report = raw.get("validation_report") if isinstance(raw.get("validation_report"), dict) else message.get("validation_report")
    report = dict(report) if isinstance(report, dict) else {}
    link = raw.get("fascicolo_link") if isinstance(raw.get("fascicolo_link"), dict) else message.get("fascicolo_link")
    link = dict(link) if isinstance(link, dict) else {}
    attachments = raw.get("attachments") if isinstance(raw.get("attachments"), list) else message.get("attachments")
    attachments = [dict(item) for item in list(attachments or []) if isinstance(item, dict)]
    fields = parsed.get("fields") if isinstance(parsed.get("fields"), dict) else raw.get("fields")
    fields = dict(fields) if isinstance(fields, dict) else {}
    semantic_context = report.get("semantic_context") if isinstance(report.get("semantic_context"), dict) else parsed.get("semantic_context")
    semantic_context = dict(semantic_context) if isinstance(semantic_context, dict) else {}
    issues = [dict(item) for item in list(report.get("issues") or []) if isinstance(item, dict)]
    subject = clean_spaces(headers.get("subject") or parsed_headers.get("subject") or message.get("subject") or "")
    sender_payload = _field_value({"fields": fields}, "mittente")
    sender = ""
    if isinstance(sender_payload, dict):
        sender = clean_spaces(sender_payload.get("email") or sender_payload.get("name"))
    elif sender_payload:
        sender = clean_spaces(sender_payload)
    if not sender:
        sender = clean_spaces(message.get("sender") or "")
    data = clean_spaces(_field_value({"fields": fields}, "data_consegna") or _field_value({"fields": fields}, "data_invio") or message.get("received_at"))
    quality_status = clean_spaces(message.get("quality_status"))
    signature_status = clean_spaces(message.get("signature_status"))
    row = {
        "id": clean_spaces(message.get("id")),
        "titolo": subject or "Controllo PEC",
        "oggetto": subject,
        "mittente": sender,
        "data": data,
        "quality_status": quality_status,
        "quality_label": _pec_quality_label(quality_status),
        "signature_status": signature_status,
        "signature_label": _pec_signature_label(signature_status),
        "validation_severity": clean_spaces(report.get("severity")),
        "event_type": clean_spaces(report.get("event_type")),
        "linked_fascicolo_id": clean_spaces(message.get("linked_fascicolo_id") or link.get("fascicolo_id")),
        "linked_fascicolo_score": message.get("linked_fascicolo_score") or link.get("score") or 0,
        "issues_count": len(issues),
        "issues": issues[:12],
        "allegati": attachments[:12],
        "deposit_lifecycle": report.get("deposit_lifecycle") if isinstance(report.get("deposit_lifecycle"), dict) else {},
        "deadline_proposal": report.get("deadline_proposal") if isinstance(report.get("deadline_proposal"), dict) else {},
        "normative_references": report.get("normative_references") or semantic_context.get("normative_references") or [],
        "agent_questions": report.get("agent_questions") or semantic_context.get("agent_questions") or [],
        "recommended_actions": report.get("recommended_actions") or semantic_context.get("recommended_actions") or [],
    }
    if include_fields:
        row["confidence"] = {
            key: {
                "value": payload.get("value"),
                "confidence": payload.get("confidence"),
                "motivation": payload.get("motivation"),
                "features": payload.get("features") or [],
            }
            for key, payload in fields.items()
            if isinstance(payload, dict)
        }
        row["candidates"] = list(link.get("candidates") or [])
        row["agent_policy"] = semantic_context.get("agent_policy") or {
            "stance": "presidio_non_bloccante",
            "must_do": [
                "segnalare anomalie e confidence",
                "preparare prossime azioni da confermare",
                "non sostituire la decisione dell'avvocato",
            ],
        }
    return {key: value for key, value in row.items() if value not in ("", None, [], {})}


def _pec_quality_label(value: str) -> str:
    raw = clean_spaces(value).lower()
    if raw == "verde":
        return "Qualita' verde"
    if raw == "giallo":
        return "Qualita' da presidiare"
    if raw == "rosso":
        return "Qualita' critica"
    return "Qualita' non disponibile"


def _pec_signature_label(value: str) -> str:
    raw = clean_spaces(value).lower()
    if raw == "valida":
        return "Firme valide"
    if raw == "assente":
        return "Firme assenti"
    if raw in {"non_valida", "errore", "scaduta"}:
        return "Firme da verificare"
    return "Firme non controllate"


def _email_attachment_objects(source_id: str, rows: list[dict[str, Any]]) -> list[OperationalObjectReference]:
    objects: list[OperationalObjectReference] = []
    if source_id not in {"email_pec", "email_ordinaria"}:
        return objects
    for row in rows:
        email_id = clean_spaces(row.get("id"))
        if not email_id:
            continue
        for attachment in list(row.get("allegati") or [])[:20]:
            if not isinstance(attachment, dict):
                continue
            index = _int(attachment.get("index"))
            label = clean_spaces(attachment.get("nome")) or f"Allegato {index + 1}"
            objects.append(
                OperationalObjectReference(
                    object_type="allegato_email",
                    object_id=f"{email_id}#{index}",
                    label=label,
                    source_id=source_id,
                    action_url=clean_spaces(attachment.get("view_url")),
                )
            )
    return objects


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return default


def _call(obj: Any, method_name: str, *args: Any, **kwargs: Any) -> Any:
    method = getattr(obj, method_name, None)
    if not callable(method):
        return None
    return method(*args, **kwargs)


def _dict_get(row: Any, key: str) -> Any:
    if isinstance(row, dict):
        return row.get(key)
    return ""


LEGAL_QUERY_STOPWORDS = {
    "alla",
    "allo",
    "alle",
    "agli",
    "dalla",
    "dalle",
    "dello",
    "della",
    "degli",
    "dei",
    "del",
    "per",
    "con",
    "che",
    "una",
    "uno",
    "fonte",
    "fonti",
    "collegata",
    "collegato",
    "collegate",
    "collegati",
    "controllare",
    "verificare",
}


def _terms(query: str) -> list[str]:
    normalized = clean_spaces(query).lower().replace("-", " ")
    return [
        term
        for term in normalized.split()
        if len(term) >= 2 and term not in LEGAL_QUERY_STOPWORDS
    ][:12]


def _row_matches(payload: dict[str, Any], query: str) -> bool:
    terms = _terms(query)
    haystack = clean_spaces(" ".join(str(value) for value in payload.values())).lower()
    return not terms or all(term in haystack for term in terms)


def _source_delivery_rows_for_query(query: str, *, limit: int = 12) -> list[dict[str, Any]]:
    try:
        from scripts.audit_legal_source_delivery import build_audit
    except Exception:
        return []
    try:
        audit = build_audit()
    except Exception:
        return []
    terms = _terms(query)
    query_text = clean_spaces(query).lower()
    scored: list[tuple[int, dict[str, Any]]] = []
    for row in list(audit.get("sources") or []):
        if not isinstance(row, dict):
            continue
        payload = {
            "kind": "centro_fonti_operativo",
            "id": f"centro_fonti::{clean_spaces(row.get('registry'))}::{clean_spaces(row.get('source_id'))}",
            "title": clean_spaces(row.get("title") or row.get("source_id")),
            "source_id": clean_spaces(row.get("source_id")),
            "registry": clean_spaces(row.get("registry")),
            "authority": clean_spaces(row.get("authority")),
            "official_url": clean_spaces(row.get("url")),
            "delivery_status": clean_spaces(row.get("delivery_status")),
            "state": _source_delivery_status_label(row.get("delivery_status")),
            "lawyer_use": clean_spaces(row.get("lawyer_use")),
            "practice_phase": clean_spaces(row.get("practice_phase")),
            "expected_output": clean_spaces(row.get("expected_output")),
            "professional_context": clean_spaces(row.get("professional_context")),
            "activation_action": clean_spaces(row.get("activation_action")),
            "lex_test_question": clean_spaces(row.get("lex_test_question")),
            "gap_reason": clean_spaces(row.get("gap_reason")),
            "destinations": list(row.get("destinations") or []),
            "topics": list(row.get("topics") or []),
            "legal_materials": list(row.get("legal_materials") or []),
            "articles_and_codes": list(row.get("articles_and_codes") or []),
            "decrees_and_rules": list(row.get("decrees_and_rules") or []),
            "case_law_and_hearings": list(row.get("case_law_and_hearings") or []),
            "research_steps": list(row.get("research_steps") or []),
            "action_url": "/ricerca-legale",
        }
        haystack = clean_spaces(" ".join(str(value) for value in payload.values())).lower()
        score = 0
        if not terms:
            score = 1
        else:
            score = sum(3 if term in clean_spaces(payload.get("title")).lower() else 1 for term in terms if term in haystack)
        if score <= 0:
            continue
        if payload["delivery_status"] == "operativa_controllabile":
            score += 4
        elif payload["delivery_status"] == "da_attivare_controllabile":
            score += 2
        if "fonti ufficiali" in query_text and payload["delivery_status"] == "contesto_non_ufficiale":
            score -= 60
        score += _source_delivery_specific_boost(query_text, payload)
        scored.append((score, payload))
    scored.sort(key=lambda item: (-item[0], str(item[1].get("title") or "")))
    return [row for _, row in scored[: max(1, int(limit or 1))]]


def _legal_practice_matrix_rows_for_query(query: str, *, limit: int = 12) -> list[dict[str, Any]]:
    try:
        from pct.legal_practice_research_matrix import (
            LEGAL_NOMINAL_REFERENCE_LIBRARY,
            LEGAL_PRACTICE_RESEARCH_MATRIX,
        )
    except Exception:
        return []

    practice_titles = {
        clean_spaces(item.get("id")): clean_spaces(item.get("title"))
        for item in LEGAL_PRACTICE_RESEARCH_MATRIX
        if isinstance(item, dict)
    }
    terms = _terms(query)
    rows: list[tuple[int, dict[str, Any]]] = []
    for item in LEGAL_PRACTICE_RESEARCH_MATRIX:
        if not isinstance(item, dict):
            continue
        payload = {
            "kind": "scheda_pratica_legale",
            "id": clean_spaces(item.get("id")),
            "title": clean_spaces(item.get("title")),
            "area": clean_spaces(item.get("area")),
            "scope": clean_spaces(item.get("scope")),
            "official_sources": list(item.get("official_sources") or []),
            "articles_and_codes": list(item.get("articles_and_codes") or []),
            "decrees_and_rules": list(item.get("decrees_and_rules") or []),
            "case_law_and_hearings": list(item.get("case_law_and_hearings") or []),
            "acts_to_prepare": list(item.get("acts_to_prepare") or []),
            "deadlines_tasks": list(item.get("deadlines_tasks") or []),
            "lex_questions": list(item.get("lex_questions") or []),
            "research_queries": list(item.get("research_queries") or []),
            "action_url": "/ricerca-legale",
        }
        score = _practice_query_score(payload, terms)
        if score > 0:
            rows.append((score + 6, payload))
    for item in LEGAL_NOMINAL_REFERENCE_LIBRARY:
        if not isinstance(item, dict):
            continue
        linked_practices = [
            practice_titles.get(clean_spaces(practice_id), clean_spaces(practice_id))
            for practice_id in list(item.get("practice_ids") or [])
        ]
        payload = {
            "kind": "riferimento_nominale_legale",
            "id": clean_spaces(item.get("id")),
            "title": clean_spaces(item.get("label")),
            "authority": clean_spaces(item.get("authority")),
            "source_type": clean_spaces(item.get("kind")),
            "official_url": clean_spaces(item.get("url")),
            "articles": clean_spaces(item.get("articles")),
            "use": clean_spaces(item.get("use")),
            "verified_on": clean_spaces(item.get("verified_on")),
            "web_search_query": clean_spaces(item.get("web_search_query")),
            "practice_steps": list(item.get("practice_steps") or []),
            "lex_questions": list(item.get("lex_questions") or []),
            "linked_practices": [item for item in linked_practices if item],
            "action_url": "/ricerca-legale",
        }
        score = _practice_query_score(payload, terms)
        if score > 0:
            rows.append((score + 3, payload))
    rows.sort(key=lambda item: (-item[0], str(item[1].get("title") or "")))
    output: list[dict[str, Any]] = []
    seen: set[str] = set()
    for _, row in rows:
        key = f"{row.get('kind')}::{row.get('id')}"
        if key in seen:
            continue
        seen.add(key)
        output.append(row)
        if len(output) >= max(1, int(limit or 1)):
            break
    return output


def _practice_query_score(payload: dict[str, Any], terms: list[str]) -> int:
    def field_text(*names: str) -> str:
        return clean_spaces(" ".join(str(payload.get(name) or "") for name in names)).lower()

    title = field_text("title", "titolo")
    articles = field_text("articles", "articoli", "norme_articoli")
    use = field_text("use", "uso_operativo", "scope", "perimetro")
    practice_links = field_text("linked_practices", "pratiche_collegate")
    operative = field_text(
        "decrees_and_rules",
        "decreti_regole",
        "case_law_and_hearings",
        "sentenze_udienze_provvedimenti",
        "acts_to_prepare",
        "atti_da_produrre",
        "deadlines_tasks",
        "scadenze_task",
        "lex_questions",
        "domande_lex",
        "research_queries",
        "ricerche_tracciate",
    )
    haystack = clean_spaces(
        " ".join(str(value) for value in payload.values())
    ).lower()
    if not terms:
        return 1
    score = 0
    for term in terms:
        if term in title:
            score += 8
        if term in articles:
            score += 6
        if term in use:
            score += 5
        if term in practice_links:
            score += 5
        if term in operative:
            score += 3
        if term in haystack:
            score += 1
    kind = clean_spaces(payload.get("kind") or payload.get("tipo")).lower()
    if "riferimento_nominale_legale" in kind and score > 0:
        score += 8
    identity = field_text("id", "title", "titolo", "articles", "articoli", "use", "uso_operativo")
    query = " ".join(terms)
    boosts = (
        (("cartabia", "correttivo", "riforma", "rito", "decorrenze", "adr"), ("dlgs_164_2024_correttivo_civile", "dlgs_149_2022_riforma_civile", "dlgs_216_2024_correttivo_adr")),
        (("licenziamento",), ("legge_300_1970_statuto_lavoratori", "legge_604_1966_licenziamenti", "dlgs_23_2015_tutele_crescenti")),
        (("pei", "sostegno", "graduatoria", "mim", "docente"), ("dlgs_66_2017_inclusione_scolastica", "dlgs_297_1994_testo_unico_scuola", "mim_atti_normativa_graduatorie", "web_mim_di_182_2020_pei_linee_guida", "web_mim_dm_153_2023_pei_modelli")),
        (("tar", "udienze", "decreti", "sentenze"), ("openga_calendario_udienze", "openga_decreti_ordinanze_sentenze", "web_openga_calendario_udienze_categoria", "web_openga_cds_sentenze_dataset")),
        (("foia", "accesso", "riesame"), ("dlgs_33_2013_accesso_civico", "anac_accesso_civico")),
        (("cartella", "esattoriale", "riscossione"), ("dpr_602_1973_riscossione", "agenzia_entrate_riscossione")),
        (("processo", "penale", "pdp", "ppt"), ("web_dm_206_2025_modifiche_dm217_ppt", "web_gu_2026_process_penale_telematico_transitorio", "dm_217_2023_telematico", "pdp_penale_pst")),
        (("tributario", "ptt", "sigit"), ("web_dlgs_220_2023_riforma_contenzioso_tributario", "web_mef_regole_tecniche_ptt_2017", "dlgs_546_1992_contenzioso_tributario", "dm_163_2013_ptt")),
        (("deontologico", "equo", "compenso", "cnf"), ("web_gu_cnf_modifiche_cdf_2025_titolo_iv", "web_gu_cnf_art25bis_2026_equo_compenso", "cnf_codice_deontologico_2026", "legge_49_2023_equo_compenso")),
    )
    for query_terms, reference_ids in boosts:
        if any(term in query for term in query_terms) and any(ref_id in identity for ref_id in reference_ids):
            score += 14
    return score


def _source_delivery_specific_boost(query_text: str, payload: dict[str, Any]) -> int:
    source_id = clean_spaces(payload.get("source_id")).lower()
    registry = clean_spaces(payload.get("registry")).lower()
    title = clean_spaces(payload.get("title")).lower()
    identity = f"{source_id} {registry} {title}"
    boost = 0
    exact_sources = (
        ("codice civile", ("codice_civile",)),
        ("codice penale", ("codice_penale",)),
        ("procedura civile", ("codice_procedura_civile", "cpc")),
        ("procedura penale", ("codice_procedura_penale", "cpp")),
        ("codice amministrativo", ("codice_processo_amministrativo", "cpa")),
        ("processo amministrativo", ("codice_processo_amministrativo", "cpa")),
    )
    for phrase, source_tokens in exact_sources:
        if phrase in query_text and any(token in source_id for token in source_tokens):
            boost += 90
    if "fonti ufficiali" in query_text and "civile" in query_text:
        if source_id in {"codice_civile", "normattiva_codice_civile"}:
            boost += 90
        elif source_id in {"codice_procedura_civile", "normattiva_cpc"}:
            boost += 45
    if "fonti ufficiali" in query_text and "penale" in query_text:
        if source_id in {"codice_penale", "normattiva_codice_penale"}:
            boost += 90
        elif source_id in {"codice_procedura_penale", "normattiva_cpp"}:
            boost += 45
    if any(token in query_text for token in ("decreto legislativo", "decreti legislativi", "d.lgs", "legge", "leggi")):
        if any(token in identity for token in ("normattiva", "gazzetta", "codice_", "codice ")):
            boost += 14
    if any(token in query_text for token in ("cartabia", "correttivo", "riforma civile", "riforma processo civile")):
        if any(
            token in identity
            for token in (
                "normattiva_d_lgs_164_2024_correttivo_cartabia_civile",
                "dlgs_164_2024_correttivo_civile",
                "correttivo cartabia civile",
                "correttivo processo civile",
            )
        ):
            boost += 140
        elif any(
            token in identity
            for token in (
                "normattiva_d_lgs_149_2022_cartabia_civile",
                "dlgs_149_2022_riforma_civile",
                "riforma civile cartabia",
                "riforma processo civile",
            )
        ):
            boost += 90
        elif "normattiva_d_lgs_216_2024_correttivo_adr" in identity or "correttivo adr" in identity:
            boost += 45 if "adr" in query_text else 20
    if any(token in query_text for token in ("decreto", "decreti", "ordinanza", "ordinanze")):
        if any(token in identity for token in ("decreti", "ordinanze", "cassazione", "openga")):
            boost += 18
    if any(token in query_text for token in ("sentenza", "sentenze", "giurisprudenza")):
        if any(token in identity for token in ("sentenze", "cassazione", "giurisprudenza", "openga", "corte")):
            boost += 22
    if any(token in query_text for token in ("udienza", "udienze", "calendario")):
        if any(token in identity for token in ("udienze", "calendario", "openga")):
            boost += 22
    if source_id in {"fonti_ufficiali", "template_atti_fonti_ufficiali"}:
        boost -= 18
    return boost


def _query_needs_source_delivery_profile(query: str) -> bool:
    text = clean_spaces(query).lower()
    return any(
        token in text
        for token in (
            "fonti ufficiali",
            "centro fonti",
            "articoli",
            "articolo",
            "codice",
            "codici",
            "codice civile",
            "codice penale",
            "procedura civile",
            "procedura penale",
            "codice amministrativo",
            "processo amministrativo",
            "decreto legislativo",
            "decreti legislativi",
            "d.lgs",
            "decreto ministeriale",
            "decreti ministeriali",
            "decreti",
            "sentenza",
            "sentenze",
            "ordinanza",
            "ordinanze",
            "udienza",
            "udienze",
            "giurisprudenza",
            "provvedimenti",
            "regole tecniche",
        )
    )


def _source_delivery_status_label(status: Any) -> str:
    value = clean_spaces(status)
    return {
        "operativa_controllabile": "operativa e controllabile",
        "da_attivare_controllabile": "da attivare",
        "gap": "buco reale da chiudere",
        "contesto_non_ufficiale": "contesto non ufficiale",
    }.get(value, value.replace("_", " ") or "da verificare")


def _normative_operational_use(row: dict[str, Any]) -> str:
    haystack = clean_spaces(
        " ".join(str(row.get(key) or "") for key in ("id", "title", "category", "description"))
    ).lower()
    if "contributo_unificato" in haystack:
        return "calcolare contributo unificato, anticipazioni, valore causa, esenzioni e prova pagamento"
    if "tariffario" in haystack or "compensi" in haystack:
        return "preparare preventivo, incarico, compenso, fasi, liquidazione e controllo deontologico/equo compenso"
    if "interesse" in haystack or "mora" in haystack or "tasso" in haystack or "istat" in haystack:
        return "calcolare interessi, mora, usura, rivalutazioni, domanda economica e decorrenza"
    if "pignoramento" in haystack or "assegno_sociale" in haystack:
        return "valutare esecuzione presso terzi, quota pignorabile, minimo vitale e prova del credito"
    if "mediazione" in haystack:
        return "verificare condizione di procedibilità, organismo, costi, inviti, verbale ed effetti sui termini"
    if "appalti" in haystack or "anac" in haystack:
        return "controllare soglie, rito, autorità competente, atti di gara e documenti da produrre"
    return "supportare strategia, modello, fonte, costo, prova o scadenza della pratica"


def _normative_lex_checks(row: dict[str, Any]) -> list[str]:
    haystack = clean_spaces(
        " ".join(str(row.get(key) or "") for key in ("id", "title", "category", "description"))
    ).lower()
    checks = [
        "identificare fonte primaria o autorità competente prima dell'uso in atto",
        "collegare il dato a fascicolo, modello, scadenziario, prova e prossima azione",
    ]
    if "verifica_richiesta" in clean_spaces(row.get("sync_status")).lower():
        checks.append("segnalare all'avvocato che la tabella richiede verifica fonte prima dell'uso definitivo")
    if "tariffario" in haystack or "compensi" in haystack:
        checks.append("controllare mandato, preventivo, fasi svolte, valore e presidio deontologico")
    if "interesse" in haystack or "mora" in haystack or "tasso" in haystack:
        checks.append("controllare capitale, periodo, decorrenza, domanda e documenti di prova")
    if "pignoramento" in haystack:
        checks.append("controllare natura credito, art. 545 c.p.c., conto di accredito e limiti speciali")
    if "mediazione" in haystack:
        checks.append("controllare materia obbligatoria, invito, termine, organismo e verbale")
    return checks[:6]


_OFFICIAL_LOOKUP_RE = re.compile(
    r"\b(?:r\.?\s*g\.?|rg)?\s*(?P<number>\d{2,7})\s*/\s*(?P<year>(?:19|20)\d{2})\b",
    re.IGNORECASE,
)


def _reference_pairs(value: Any) -> list[str]:
    refs: list[str] = []
    for match in _OFFICIAL_LOOKUP_RE.finditer(clean_spaces(value)):
        ref = f"{match.group('number')}/{match.group('year')}"
        if ref not in refs:
            refs.append(ref)
    return refs


def _specific_official_lookup_identifiers(query: str) -> list[str]:
    text = clean_spaces(query)
    identifiers = list(_reference_pairs(text))
    for match in re.finditer(r"\bqsp\s*[-_/]?\s*\d+\b", text, re.IGNORECASE):
        value = clean_spaces(match.group(0)).lower().replace(" ", "")
        if value not in identifiers:
            identifiers.append(value)
    for match in re.finditer(r"\bcontentid\s*=\s*([a-z0-9_-]+)", text, re.IGNORECASE):
        value = match.group(1).lower()
        if value not in identifiers:
            identifiers.append(value)
    return identifiers


def _looks_like_official_lookup(query: str) -> bool:
    text = clean_spaces(query).lower()
    if _reference_pairs(text):
        return True
    return any(
        token in text
        for token in (
            "allegato ufficiale",
            "questione penale",
            "questione civile",
            "ordinanza di rimessione",
            "fonte ufficiale",
            "fonti ufficiali",
            "cassazione",
            "qsp",
            "contentid=",
        )
    )


def _row_lookup_text(row: dict[str, Any]) -> str:
    return clean_spaces(
        " ".join(
            str(row.get(key) or "")
            for key in (
                "title",
                "titolo",
                "excerpt",
                "summary",
                "content",
                "text",
                "query",
                "official_url",
                "source_url",
                "url",
                "attachment_url",
                "url_allegato",
                "source_name",
                "authority",
                "source_code",
                "origin",
                "attachment_type",
            )
        )
    )


def _row_score(row: dict[str, Any]) -> float:
    try:
        return float(row.get("score") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _filter_official_lookup_rows(query: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(rows) <= 2 or not _looks_like_official_lookup(query):
        return rows
    refs = _reference_pairs(query)
    top_score = max((_row_score(row) for row in rows), default=0.0)
    score_threshold = max(1.25, top_score - 0.60) if top_score else 0.0
    filtered: list[dict[str, Any]] = []
    for row in rows:
        text = _row_lookup_text(row)
        normalized = text.lower()
        score = _row_score(row)
        has_exact_ref = any(ref in text for ref in refs)
        has_attachment = bool(clean_spaces(row.get("attachment_url") or row.get("url_allegato")))
        is_official_attachment = has_attachment and any(
            token in normalized
            for token in (
                "ordinanza",
                "rimessione",
                "allegato",
                "pdf",
                "cassazione",
                "corte suprema",
            )
        )
        if refs:
            keep = has_exact_ref or is_official_attachment
        else:
            keep = bool((score_threshold and score >= score_threshold) or is_official_attachment)
        if keep:
            filtered.append(row)
    deduped: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for row in filtered:
        key = (
            clean_spaces(row.get("title") or row.get("titolo")).lower(),
            clean_spaces(row.get("official_url") or row.get("source_url") or row.get("url")).lower(),
            clean_spaces(row.get("attachment_url") or row.get("url_allegato")).lower(),
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)
    return deduped or rows[:2]


def _filter_specific_official_source_passages(query: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    identifiers = _specific_official_lookup_identifiers(query)
    if not identifiers:
        return rows
    filtered = []
    for row in rows:
        text = _row_lookup_text(row).lower().replace(" ", "")
        if any(identifier.lower().replace(" ", "") in text for identifier in identifiers):
            filtered.append(row)
    return filtered


def _email_sort_key(row: Any) -> tuple[int, float | str]:
    for key in ("timestamp", "data", "ricevuta_il", "inviato_il", "creato_il"):
        value = getattr(row, key, "") if not isinstance(row, dict) else row.get(key)
        text = clean_spaces(value)
        if not text:
            continue
        parsed = _parse_datetime(text)
        if parsed is not None:
            return (1, parsed.timestamp())
        return (0, text)
    return (0, "")


def _parse_datetime(text: str) -> datetime | None:
    normalized = clean_spaces(text).replace("Z", "+00:00")
    if not normalized:
        return None
    try:
        return datetime.fromisoformat(normalized)
    except Exception:
        pass
    for pattern, length in (
        ("%Y-%m-%d %H:%M:%S", 19),
        ("%Y-%m-%d", 10),
        ("%d/%m/%Y %H:%M", 16),
        ("%d/%m/%Y", 10),
    ):
        try:
            return datetime.strptime(normalized[:length], pattern)
        except Exception:
            continue
    return None


def _row_date(row: Any) -> date | None:
    for key in ("data_ora", "inizio", "quando", "data", "data_scadenza", "scadenza"):
        value = getattr(row, key, "") if not isinstance(row, dict) else row.get(key)
        text = clean_spaces(value)
        if not text:
            continue
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if parsed.tzinfo is not None:
                parsed = parsed.astimezone(DISPLAY_TIMEZONE)
            return parsed.date()
        except Exception:
            pass
        for pattern in ("%Y-%m-%d", "%d/%m/%Y"):
            try:
                return datetime.strptime(text[:10], pattern).date()
            except Exception:
                continue
    return None


def _date_in_range(value: date | None, start: date, end: date) -> bool:
    if value is None:
        return False
    return start <= value <= end


def current_week_range() -> tuple[date, date]:
    today = _reference_today()
    start = today - timedelta(days=today.weekday())
    return start, start + timedelta(days=6)


def current_reference_date() -> date:
    return _reference_today()


def _reference_today() -> date:
    value = clean_spaces(os.getenv("IUSENTRA_LEX_REFERENCE_DATE"))
    if value:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            pass
    return datetime.now(DISPLAY_TIMEZONE).date()
