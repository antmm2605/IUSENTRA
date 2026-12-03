"""Blueprint Ricerca Studio."""

from __future__ import annotations

import threading
import time
from functools import wraps
from pathlib import Path
from typing import Any

from flask import Blueprint, current_app, g, jsonify, redirect, request, url_for

from pct.global_search.repository import GlobalSearchRepository
from pct.global_search.service import GlobalSearchService
from web.helpers import (
    get_agenda,
    get_clienti,
    get_email_ordinaria,
    get_email_pec,
    get_fascicoli,
    get_fatturazione,
    get_legal_intelligence,
    get_messaggi,
    get_pagamenti,
    get_preventivi,
    get_scadenziario,
    get_soggetti,
    tenant_corrente,
    _cfg,
)
from web.blueprints.react_shell import render_react_shell_response
from web.services.global_search_context import costruisci_contesto_ricerca, percorso_indice_ricerca_studio

global_search = Blueprint("global_search", __name__)


def _richiedi_login(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not g.get("utente_corrente"):
            return redirect(url_for("login"))
        return fn(*args, **kwargs)

    return wrapper


def _tenant_id() -> str:
    tenant = tenant_corrente()
    return str(getattr(tenant, "id", "") or getattr(tenant, "slug", "") or "default")


def _db_path() -> Path:
    return percorso_indice_ricerca_studio()


def _service() -> GlobalSearchService:
    return GlobalSearchService(GlobalSearchRepository(_db_path()))


def _context() -> dict[str, Any]:
    """Contesto della ricerca, con l'elenco unico delle sorgenti."""

    return costruisci_contesto_ricerca(
        tenant_id=_tenant_id(),
        search_index_path=str(_cfg("SEARCH_INDEX")),
        factories={
            "fascicoli": get_fascicoli,
            "clienti": get_clienti,
            "soggetti": get_soggetti,
            "scadenziario": get_scadenziario,
            "agenda": get_agenda,
            "preventivi": get_preventivi,
            "fatturazione": get_fatturazione,
            "pagamenti": get_pagamenti,
            "legal_intelligence": get_legal_intelligence,
            "messaggi": get_messaggi,
            "email_pec": get_email_pec,
            "email_ordinaria": get_email_ordinaria,
        },
        on_error=lambda nome, exc: current_app.logger.info(
            "Ricerca Studio: modulo %s non disponibile: %s", nome, exc
        ),
    )


def tipi_ricerca(raw: str) -> list[str] | None:
    values = [item.strip() for item in raw.replace(",", " ").split() if item.strip()]
    if not values or "tutto" in values or "all" in values:
        return None
    mapping = {
        "fascicoli": "fascicolo",
        "clienti": "cliente",
        "scadenze": "scadenza",
        "documenti": "documento",
        "economia": "fattura",
        "telematico": "deposito",
    }
    expanded: list[str] = []
    for value in values:
        if value == "economia":
            expanded.extend(["preventivo", "conferimento", "fattura", "pagamento"])
        elif value == "telematico":
            expanded.extend(["deposito", "documento"])
        elif value == "agenda":
            expanded.extend(["appuntamento", "udienza"])
        elif value == "comunicazioni":
            expanded.extend(["comunicazione", "pec", "email"])
        else:
            expanded.append(mapping.get(value, value))
    return expanded


@global_search.get("/global-search")
@_richiedi_login
def index():
    return render_react_shell_response("ricerca-studio")


@global_search.get("/api/global-search")
@_richiedi_login
def api_search():
    q = request.args.get("q", "").strip()
    limit = min(max(int(request.args.get("limit", 20)), 1), 100)
    fascicolo_id = request.args.get("fascicolo", "").strip()
    if fascicolo_id:
        from lex.fascicolo_accesso import fascicolo_accessibile

        utente = g.get("utente_corrente")
        if not utente.ha_permesso("fascicoli.leggi") or not fascicolo_accessibile(fascicolo_id):
            return jsonify({"ok": False, "error": "Fascicolo non disponibile.", "results": []}), 404
    service = _service()
    try:
        ctx = {"tenant_id": _tenant_id()}
        stats = service.stats(ctx)
        if q and stats.get("total", 0) == 0:
            return jsonify({
                "ok": True,
                "query": q,
                "tenant_id": ctx["tenant_id"],
                "took_ms": 0,
                "total": 0,
                "results": [],
                "stats": stats,
                "indexing_required": True,
            })
        payload = service.search(
            ctx,
            q,
            entity_types=tipi_ricerca(request.args.get("type") or request.args.get("tipo") or ""),
            fascicolo_id=fascicolo_id,
            limit=limit,
            user=g.get("utente_corrente"),
        )
        payload["stats"] = stats
        return jsonify(payload)
    except Exception as exc:
        current_app.logger.exception("Errore Ricerca Studio API: %s", exc)
        return jsonify({"ok": False, "error": "Ricerca Studio non disponibile.", "results": []}), 200
    finally:
        service.repository.close()


@global_search.get("/api/global-search/stats")
@_richiedi_login
def api_stats():
    service = _service()
    try:
        return jsonify({"ok": True, "stats": service.stats({"tenant_id": _tenant_id()})})
    finally:
        service.repository.close()


@global_search.get("/api/global-search/suggest")
@_richiedi_login
def api_suggest():
    q = request.args.get("q", "").strip()
    service = _service()
    try:
        return jsonify(service.suggest(_context(), q, limit=int(request.args.get("limit", 8))))
    finally:
        service.repository.close()


_REINDEX_ATTESA_SECONDI = 120
_reindex_lock = threading.Lock()
_reindex_ultimo: dict[str, float] = {}


def _reindex_da_rimandare(tenant_id: str) -> int:
    """Secondi da attendere prima di un nuovo aggiornamento completo dell'indice (0 = si può)."""
    ultimo = _reindex_ultimo.get(tenant_id)
    if ultimo is None:
        return 0
    return max(0, int(_REINDEX_ATTESA_SECONDI - (time.monotonic() - ultimo)))


def aggiorna_indice_studio() -> tuple[dict[str, Any], int]:
    """Ricostruzione condivisa da pagina e chat per lo studio corrente."""
    tenant_id = _tenant_id()
    if not _reindex_lock.acquire(blocking=False):
        return {"ok": False, "message": "Aggiornamento dell’indice in corso. Riprova tra poco.", "retry_after": 30}, 429
    try:
        attesa = _reindex_da_rimandare(tenant_id)
        if attesa:
            return {"ok": False, "message": "L’indice è stato appena aggiornato: riprova tra qualche istante.", "retry_after": attesa}, 429
        service = _service()
        try:
            payload = service.reindex(_context())
        finally:
            service.repository.close()
        _reindex_ultimo[tenant_id] = time.monotonic()
        risposta = dict(payload)
        risposta.setdefault("ok", True)
        risposta.setdefault("stats", payload)
        return risposta, 200
    finally:
        _reindex_lock.release()


@global_search.post("/api/global-search/reindex")
@_richiedi_login
def api_reindex():
    payload, status = aggiorna_indice_studio()
    return jsonify(payload), status


@global_search.post("/api/global-search/reindex/entity")
@_richiedi_login
def api_reindex_entity():
    data = request.get_json(silent=True) or request.form
    entity_type = str(data.get("entity_type") or "").strip()
    entity_id = str(data.get("entity_id") or "").strip()
    if not entity_type or not entity_id:
        return jsonify({"ok": False, "error": "entity_type e entity_id sono obbligatori"}), 400
    payload, status = aggiorna_voce_indice_studio(entity_type, entity_id)
    return jsonify(payload), status


def aggiorna_voce_indice_studio(entity_type: str, entity_id: str) -> tuple[dict[str, Any], int]:
    if not _reindex_lock.acquire(blocking=False):
        return {"ok": False, "message": "Aggiornamento dell’indice in corso. Riprova tra poco."}, 429
    try:
        service = _service()
        try:
            return service.reindex_entity(_context(), entity_type, entity_id), 200
        finally:
            service.repository.close()
    finally:
        _reindex_lock.release()
