"""Bridge dati per le superfici React Fascicoli.

Il modulo normalizza repository, azioni e metadati del dominio Fascicoli:
lettura tramite API React, scritture demandate ai servizi Flask già auditati.
"""

from __future__ import annotations

from web.services.agenda_note_sostitutive import agenda_readings

from copy import deepcopy

import logging as _logging


from pct.formatting import format_euro_it
import json
import os
import re
import hashlib
import time
import threading
from collections import Counter, OrderedDict
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

from flask import current_app, has_app_context

from web.services.deposito_participant_correction import participant_correction_sources
from web.services.react_dashboard_time import oggi_rome
from web.services.archivio_fatti_precaricati import istantanea_dettaglio
from web.services.pec_origine_documento import origine_pec

from pct import __version__ as APP_VERSION
from pct.fascicoli import AvanzamentoPratica, EsitoAttivita, StatoFascicolo, TipoAttivita, TipoDocumento, TipoFascicolo
from pct.fascicolo_workspace import build_fascicolo_workspace
from pct.deposito_telematico_catalogo import build_deposit_catalog_payload
from pct.deposito_simulazione import is_simulated_deposit, next_receipt_phase, receipt_steps
from pct.fascicolo_document_catalog import (
    DocumentCatalogClassification,
    document_ai_texts_for_catalog,
)
from pct.fascicolo_document_presidio import (
    analyze_fascicolo_document_texts,
    duplicate_practice_groups,
    normalise_practice_duplicate_key,
)
from pct.fascicolo_operational_presidio import build_fascicolo_operational_presidio
from pct.notifiche_legali import office_notification_evidence_from_pec
from pct.pec_notification_presidio.historical_policy import HISTORICAL_CUTOFF, STRICT_TRACKING_FROM
from pct.pratiche_collegate_catalog import codice_oggetto_pst_entry, codice_oggetto_pst_payload
from pct.presidio_documentale_state import (
    READ_DOCUMENTS_KEY as PRESIDIO_READ_DOCUMENTS_KEY,
    READ_DOCUMENTS_VERSION_KEY as PRESIDIO_READ_DOCUMENTS_VERSION_KEY,
    build_marker as build_presidio_documentale_marker,
    marker_is_current as presidio_marker_is_current,
    marker_state as presidio_marker_state,
    merge_read_inventory as presidio_merge_read_inventory,
    unread_document_ids as presidio_unread_document_ids,
)
from pct.presidio_processuale_ruleset import is_pagopa_rt_contributo_xml, is_pagopa_rt_xml
from pct.soggetti import soggetto_coincide_con_cliente
from pct.bozze_passi.modello import e_bozza_del_software
from pct.document_signature_state import (
    document_bytes_have_real_digital_signature,
    document_has_real_digital_signature,
    document_has_signed_container,
)
from pct.firma import attributi_cades_bes_mancanti, busta_cades_valida
from web.services.deposito_anagrafica_ministeriale import deposito_ministerial_readiness
from web.services.deposito_pec_runtime import deposito_workflow_state
from web.services.deposito_semantic_helpers import correct_deposito_oggetto_for_context
from web.services.react_practice_engine_bridge import build_react_practice_engine_payload
from web.services.fascicolo_activity_provenance import recorded_portal_acquisition

MONTHS_SHORT = ["gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"]
ROME_TZ = ZoneInfo("Europe/Rome")
NOTIFICATION_HISTORICAL_CUTOFF = HISTORICAL_CUTOFF.astimezone(ROME_TZ).replace(tzinfo=None)
NOTIFICATION_STRICT_TRACKING_FROM = STRICT_TRACKING_FROM.astimezone(ROME_TZ).replace(tzinfo=None)
# Versione della lettura economica dei documenti. Il presidio salta i fascicoli
# il cui marcatore ha questa versione e l'impronta dei documenti invariata: e' il
# meccanismo che impedisce di rileggere all'infinito cio' che e' gia' stato
# letto. Va alzata SOLO quando cambiano le regole di lettura, perche' alzarla
# significa una — e una sola — rilettura di tutto l'arretrato con le regole
# nuove. Qui cambia per le correzioni sul capo spese ("liquida in euro X"), sul
# numero di ruolo col marcatore in coda e sulla sentenza a verbale ex art.
# 127-ter c.p.c.: senza il bump i fascicoli gia' analizzati resterebbero con la
# lettura sbagliata per sempre.
ECONOMIC_DOCUMENT_ANALYSIS_VERSION = "2026-08-03-capo-spese-sentenza-a-verbale-v7"
ECONOMIC_DOCUMENT_UNRESOLVED_CU_REASON = (
    "Presidio documentale eseguito: nei documenti del fascicolo e nei documenti indicizzati in archivio centrale "
    "non risulta una ricevuta, un'autocertificazione di esenzione o un invito al pagamento "
    "del contributo unificato leggibile."
)

_FASCICOLI_LIST_BASE_TTL_SECONDS = max(
    0.0,
    float(os.getenv("IUSENTRA_REACT_FASCICOLI_BASE_TTL_SECONDS") or 90),
)
_FASCICOLI_LIST_BASE_MAX_ENTRIES = max(
    1,
    int(os.getenv("IUSENTRA_REACT_FASCICOLI_BASE_MAX_ENTRIES") or 64),
)
_FASCICOLI_LIST_BASE_CACHE_LOCK = threading.Lock()
# chiave -> (scadenza, json, percorso su disco o None)
_FASCICOLI_LIST_BASE_CACHE: OrderedDict[tuple, tuple[float, str, Path | None]] = OrderedDict()


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


#: Sotto questa soglia una fase non interessa: l'elenco deve far vedere i
#: colpevoli, non seppellirli sotto trenta righe da un millisecondo.
SOGLIA_FASE_LENTA_MS = 50


def _conta_tempo_fase(label: str, millisecondi: int) -> None:
    """Somma il tempo di una fase sulla richiesta in corso.

    Un fascicolo aperto per la prima volta puo' costare decine di secondi
    mentre lo stesso fascicolo riaperto e' immediato: e' una lettura fredda
    da un archivio di dodici gigabyte. Quale fase la paghi non si deduce dal
    totale, e tirare a indovinare su questo ci e' gia' costato troppo.
    """
    try:
        from flask import g, has_request_context

        if not has_request_context():
            return
        tempi = getattr(g, "_tempi_fasi", None)
        if tempi is None:
            tempi = {}
            g._tempi_fasi = tempi
        tempi[label] = tempi.get(label, 0) + int(millisecondi)
    except Exception:
        return


def fasi_lente(soglia_ms: int = SOGLIA_FASE_LENTA_MS) -> dict[str, int]:
    """Le fasi che hanno pesato davvero su questa richiesta, dalla piu' lenta."""
    try:
        from flask import g, has_request_context

        if not has_request_context():
            return {}
        tempi = dict(getattr(g, "_tempi_fasi", None) or {})
    except Exception:
        return {}
    lente = {k: v for k, v in tempi.items() if v >= soglia_ms}
    return dict(sorted(lente.items(), key=lambda kv: kv[1], reverse=True))


def _fase(label: str, func: Callable[[], Any]) -> Any:
    """Esegue una fase e ne somma il tempo sulla richiesta (senza ripiego)."""
    inizio = time.monotonic()
    try:
        return func()
    finally:
        _conta_tempo_fase(label, round(1000 * (time.monotonic() - inizio)))


def _righe_elenco_precaricate(fascicoli: list[Any], costruisci: Callable[[], Any]) -> Any:
    """Le righe dell'elenco con importi ed esenzioni letti dall'archivio in un colpo solo."""
    from web.services.archivio_fatti_precaricati import precaricati

    with precaricati(fascicoli, ("importo", "evento")):
        return costruisci()


def _safe(label: str, func: Callable[[], Any], fallback: Any) -> Any:
    inizio = time.monotonic()
    try:
        return func()
    except Exception as exc:
        from web.services.operational_read_revision import mark_projection_read_failure
        mark_projection_read_failure(label, type(exc).__name__)
        return fallback
    finally:
        _conta_tempo_fase(label, round(1000 * (time.monotonic() - inizio)))


def _current_tenant_id() -> str:
    try:
        from flask import g

        tenant = getattr(g, "tenant", None)
        value = (
            getattr(tenant, "id", "")
            or getattr(tenant, "slug", "")
            or getattr(g, "tenant_context_slug", "")
        )
        return _text(value)
    except Exception:
        return ""


def _current_tenant_runtime_label() -> str:
    try:
        from flask import g

        tenant = getattr(g, "tenant", None)
        return _text(
            getattr(g, "tenant_context_slug", "")
            or getattr(g, "tenant_slug", "")
            or getattr(g, "auth_tenant_slug", "")
            or getattr(tenant, "slug", "")
            or "default"
        )
    except Exception:
        return "default"


def _initial_lettura_fascicolo(fid: str) -> dict[str, Any] | None:
    """Usa lo stesso pannello SQL valido per profilo e fonte che alimenta il Quadro."""
    from web.services.riscontri_processuali_runtime import lettura_materializzata

    return lettura_materializzata(fid) if _text(fid) else None


def _current_cache_scope() -> str:
    tenant_id = _current_tenant_id()
    if tenant_id:
        return tenant_id.lower()
    if has_app_context():
        for key in ("DATA_ROOT", "FASCICOLI_DB", "CLIENTI_DB"):
            value = current_app.config.get(key)
            if value:
                return _text(value).strip().lower()
    return "default"


def clear_react_fascicoli_base_cache() -> None:
    """Svuota la base lista fascicoli usata per paginazione veloce.

    Anche la copia su disco: gli altri worker non devono servire l'elenco di
    prima di una modifica.
    """

    with _FASCICOLI_LIST_BASE_CACHE_LOCK:
        _FASCICOLI_LIST_BASE_CACHE.clear()
    directory = _fascicoli_base_cache_dir()
    if directory is None:
        return
    for voce in directory.glob("*.json"):
        try:
            voce.unlink()
        except OSError:
            continue


def _fascicoli_base_cache_dir() -> Path | None:
    """La base dell'elenco condivisa fra i worker del server.

    Ogni worker gunicorn ha la sua memoria: con la sola cache in memoria la
    pagina 1 scaldava un worker e le pagine 2 e 3, richieste subito dopo,
    finivano su un altro worker che ricalcolava tutto da capo (2,4 s in
    produzione il 24/09/2026). La base serializzata si tiene anche su disco,
    nell'istanza dell'applicazione, con la stessa scadenza.
    """
    if not has_app_context():
        return None
    configurato = _text(current_app.config.get("FASCICOLI_ELENCO_CACHE_DIR")).strip()
    base = Path(configurato) if configurato else Path(current_app.instance_path) / "cache" / "fascicoli-elenco"
    try:
        base.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    return base


def _fascicoli_base_cache_file(key: tuple) -> Path | None:
    directory = _fascicoli_base_cache_dir()
    if directory is None:
        return None
    raw = json.dumps(list(key), ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")
    return directory / f"{hashlib.sha256(raw).hexdigest()}.json"


def _current_user_cache_id() -> str:
    try:
        from flask import g

        user = getattr(g, "utente_corrente", None) or getattr(g, "user", None)
        return _text(
            getattr(user, "id", "")
            or getattr(user, "username", "")
            or getattr(user, "email", "")
            or "api"
        ).lower()
    except Exception:
        return "api"


def _fascicoli_base_cache_key(
    *,
    query: str,
    client_filter: str,
    rg_filter: str,
    type_filter: str,
    status_filter: str,
    court: str,
    sort: str,
    secondary_sort: str,
    group_by: str,
    view: str,
    alerts_only: bool,
    communications_only: bool = False,
    payments_only: bool,
    missing_rg_only: bool,
    duplicates_only: bool,
    payment_filters: dict[str, str] | None,
    field_filters: dict[str, str] | None,
) -> tuple | None:
    from pct.ora_italiana import oggi_roma

    if _FASCICOLI_LIST_BASE_TTL_SECONDS <= 0:
        return None
    filters = tuple(
        sorted(
            (
                _normalise_payment_kind(kind) or _text(kind).lower(),
                _text(value).strip().lower(),
            )
            for kind, value in (payment_filters or {}).items()
        )
    )
    practice_filters = tuple(
        sorted(
            (_text(kind).strip().lower(), _text(value).strip().lower())
            for kind, value in (field_filters or {}).items()
            if _text(value).strip()
        )
    )
    # L'archivio dei fascicoli fa parte dell'identità, come nella cache della risposta (api_v1_react): due
    # applicazioni nello stesso processo o sulla stessa cartella d'istanza (test, installazioni con più radici dati)
    # con lo stesso nome di studio non si scambiano l'elenco. Nei test la base di un altro archivio rendeva
    # instabili, a ogni esecuzione in modo diverso, i test dell'elenco (23/11/2026).
    archivio = _text(current_app.config.get("FASCICOLI_DB") or current_app.config.get("DATA_ROOT")).strip() \
        if has_app_context() else ""
    return (
        "fascicoli-list-base",
        _current_cache_scope(),
        archivio,
        _current_user_cache_id(),
        APP_VERSION,
        oggi_roma().isoformat(),
        _text(query).strip().lower(),
        _text(client_filter).strip().lower(),
        _text(rg_filter).strip().lower(),
        _text(type_filter).strip().lower(),
        _text(status_filter).strip().lower(),
        _text(court).strip().lower(),
        _text(sort, "rg").strip().lower(),
        _text(secondary_sort).strip().lower(),
        _text(group_by).strip().lower(),
        _text(view).strip().lower(),
        bool(alerts_only),
        bool(communications_only),
        bool(payments_only),
        bool(missing_rg_only),
        bool(duplicates_only),
        filters,
        practice_filters,
    )


def _fascicoli_base_cache_get(key: tuple | None) -> dict[str, Any] | None:
    if key is None:
        return None
    now = time.monotonic()
    with _FASCICOLI_LIST_BASE_CACHE_LOCK:
        entry = _FASCICOLI_LIST_BASE_CACHE.get(key)
        # Una modifica su un altro worker cancella la copia su disco: senza
        # la copia anche la memoria di questo worker non vale piu'.
        if entry is not None and (entry[0] < now or (entry[2] is not None and not entry[2].exists())):
            _FASCICOLI_LIST_BASE_CACHE.pop(key, None)
            entry = None
        if entry is not None:
            _FASCICOLI_LIST_BASE_CACHE.move_to_end(key)
    if entry is None:
        entry = _fascicoli_base_cache_da_disco(key, now)
        if entry is None:
            return None
    payload_json = entry[1]
    try:
        payload = json.loads(payload_json)
    except Exception:
        with _FASCICOLI_LIST_BASE_CACHE_LOCK:
            _FASCICOLI_LIST_BASE_CACHE.pop(key, None)
        return None
    return payload if isinstance(payload, dict) else None


def _fascicoli_base_cache_da_disco(key: tuple, now: float) -> tuple[float, str, Path | None] | None:
    """La base calcolata da un altro worker, se non e' scaduta."""
    percorso = _fascicoli_base_cache_file(key)
    if percorso is None:
        return None
    try:
        eta = time.time() - percorso.stat().st_mtime
        if eta < 0 or eta >= _FASCICOLI_LIST_BASE_TTL_SECONDS:
            return None
        payload_json = percorso.read_text(encoding="utf-8")
    except OSError:
        return None
    entry = (now + _FASCICOLI_LIST_BASE_TTL_SECONDS - eta, payload_json, percorso)
    with _FASCICOLI_LIST_BASE_CACHE_LOCK:
        _FASCICOLI_LIST_BASE_CACHE[key] = entry
        _FASCICOLI_LIST_BASE_CACHE.move_to_end(key)
        while len(_FASCICOLI_LIST_BASE_CACHE) > _FASCICOLI_LIST_BASE_MAX_ENTRIES:
            _FASCICOLI_LIST_BASE_CACHE.popitem(last=False)
    return entry


def _fascicoli_base_cache_set(key: tuple | None, payload: dict[str, Any]) -> None:
    if key is None or _FASCICOLI_LIST_BASE_TTL_SECONDS <= 0:
        return
    try:
        payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    except Exception:
        return
    percorso = _fascicoli_base_cache_file(key)
    if percorso is not None:
        try:
            provvisorio = percorso.with_suffix(f".{os.getpid()}.tmp")
            provvisorio.write_text(payload_json, encoding="utf-8")
            os.replace(provvisorio, percorso)
        except OSError:
            percorso = None
    expires_at = time.monotonic() + _FASCICOLI_LIST_BASE_TTL_SECONDS
    with _FASCICOLI_LIST_BASE_CACHE_LOCK:
        _FASCICOLI_LIST_BASE_CACHE[key] = (expires_at, payload_json, percorso)
        _FASCICOLI_LIST_BASE_CACHE.move_to_end(key)
        while len(_FASCICOLI_LIST_BASE_CACHE) > _FASCICOLI_LIST_BASE_MAX_ENTRIES:
            _FASCICOLI_LIST_BASE_CACHE.popitem(last=False)


def _current_tenant_catalog_ids() -> list[str]:
    values: list[str] = []
    try:
        from flask import g

        tenant = getattr(g, "tenant", None)
        for attr in ("slug", "storage_key", "id"):
            value = _text(getattr(tenant, attr, ""))
            if value and value not in values:
                values.append(value)
        for attr in ("tenant_context_slug", "api_tenant_slug"):
            value = _text(getattr(g, attr, ""))
            if value and value not in values:
                values.append(value)
    except Exception:
        pass
    current = _current_tenant_id()
    if current and current not in values:
        values.append(current)
    return values


def _short_hash(value: str) -> str:
    text = _text(value)
    return f"{text[:12]}...{text[-8:]}" if len(text) > 24 else text


def _audit_kind_label(kind: str) -> str:
    labels = {
        "ACT_GENERATED": "Atto generato",
        "PROFILE_APPLIED": "Profilo procedurale confermato",
        "DOCUMENT_SLOT_LINKED": "Documento collegato al requisito",
        "PEC_SENT": "PEC inviata",
        "PEC_RECEIPT_ACQUIRED": "Ricevuta PEC acquisita",
        "DEPOSIT_ATTEMPT": "Tentativo deposito",
        "DEPOSIT_ACCEPTED": "Deposito accettato",
        "DEPOSIT_FAILED": "Deposito non riuscito",
        "DOC_VIEWED": "Documento consultato",
        "DOC_DOWNLOADED": "Documento scaricato",
        "INCIDENT_OPENED": "Incidente aperto",
        "INCIDENT_UPDATED": "Incidente aggiornato",
        "RECEIPT_ISSUED": "Ricevuta cliente emessa",
        "CLIENT_SIGNATURE_ACQUIRED": "Firma del cliente acquisita",
        "AI_OUTPUT_RECORDED": "Uscita AI registrata",
        "AI_OUTPUT_REVIEWED": "Uscita AI rivista dall'avvocato",
    }
    return labels.get(_text(kind).upper(), "Evento tracciato")


def _audit_kind_tone(kind: str) -> str:
    value = _text(kind).upper()
    if value in {"DEPOSIT_FAILED", "INCIDENT_OPENED", "INCIDENT_UPDATED"}:
        return "danger"
    if value in {"DEPOSIT_ACCEPTED", "PEC_RECEIPT_ACQUIRED", "RECEIPT_ISSUED"}:
        return "success"
    if value in {"DEPOSIT_ATTEMPT", "PEC_SENT"}:
        return "warning"
    return "primary"


_AUDIT_SLOT_RE = re.compile(r"\bSlot ([A-Z][A-Z0-9_]+)")
_AUDIT_PROFILE_CODE_RE = re.compile(r"\b(?:del )?profilo [A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+", re.IGNORECASE)


def _operational_audit_text(value: Any) -> str:
    """Il registro operativo resta integro nei dati; all'avvocato le chiavi diventano parole.

    «Slot DOCUMENTI_RETRIBUTIVI collegato…» → «Documento richiesto «Documenti retributivi» collegato…»;
    «Profilo PROC_LAV_RETRIB_001 applicato.» → «Profilo procedurale applicato.» (verifica visiva 02/11/2026).
    """
    text = _text(value)
    if not text:
        return ""
    text = _AUDIT_SLOT_RE.sub(lambda m: "Documento richiesto «" + _readable_source_key(m.group(1)) + "»", text)
    return _AUDIT_PROFILE_CODE_RE.sub(lambda m: ("del " if m.group(0).lower().startswith("del ") else "") + ("Profilo" if m.group(0)[:1] == "P" else "profilo") + " procedurale", text)


def _audit_trail(fid: str) -> dict[str, Any]:
    tenant_id = _current_tenant_id()
    fallback = {
        "enabled": False,
        "available": False,
        "status": "not_configured",
        "message": "Presidio probatorio da configurare: scarico prova non disponibile.",
        "events": [],
        "summary": {
            "total": 0,
            "signed": 0,
            "worm": 0,
            "snapshotted": 0,
            "tsaVerified": 0,
        },
        "actions": {"bundle": ""},
    }
    if not tenant_id:
        return fallback
    try:
        from flask import current_app

        from audit.service import AuditService, audit_config_diagnostics

        diagnostics = audit_config_diagnostics(current_app.config)
        if not diagnostics.get("ready"):
            return {
                **fallback,
                "enabled": bool(diagnostics.get("enabled")),
                "status": "configuration_required",
                "message": "Presidio probatorio da configurare: scarico prova non disponibile finché archiviazione immutabile e firma non sono attive.",
                "configuration": diagnostics,
            }
        service = current_app.extensions.get("legal_audit_service")
        if not isinstance(service, AuditService):
            if not diagnostics.get("enabled"):
                return fallback
            service = AuditService.from_config(current_app.config)
            current_app.extensions["legal_audit_service"] = service
        rows = service.repository.list_events(tenant_id=tenant_id, fascicolo_id=fid, limit=100)
    except Exception:
        return fallback
    events = []
    for row in sorted(rows, key=lambda item: (str(item.get("event_ts_utc") or ""), str(item.get("event_id") or "")), reverse=True):
        event_id = _text(row.get("event_id"))
        event_hash = _text(row.get("event_hash"))
        snapshot_id = _text(row.get("snapshot_id"))
        events.append(
            {
                "eventId": event_id,
                "kind": _text(row.get("kind")),
                "kindLabel": _audit_kind_label(_text(row.get("kind"))),
                "eventTsUtc": _text(row.get("event_ts_utc")),
                "eventHash": event_hash,
                "eventHashShort": _short_hash(event_hash),
                "prevEventHash": _text(row.get("prev_event_hash")),
                "signed": bool(_text(row.get("signature_alg")) and _text(row.get("signer_kid"))),
                "signatureAlg": _text(row.get("signature_alg")),
                "worm": bool(_text(row.get("worm_bucket")) and _text(row.get("worm_key")) and _text(row.get("worm_version_id"))),
                "snapshotId": snapshot_id,
                "inSnapshot": bool(snapshot_id),
                "tsaVerified": False,
                "tone": _audit_kind_tone(_text(row.get("kind"))),
                "proofHref": f"/registro/proof/{event_id}",
            }
        )
    return {
        "enabled": True,
        "available": True,
        "status": "ready",
        "message": "",
        "events": events,
        "summary": _audit_summary(events),
        "actions": {"bundle": f"/registro/bundle/fascicolo/{quote(fid)}"},
    }


def _audit_summary(events: Iterable[dict[str, Any]]) -> dict[str, int]:
    rows = list(events)
    return {
        "total": len(rows),
        "signed": sum(1 for item in rows if item.get("signed")),
        "worm": sum(1 for item in rows if item.get("worm")),
        "snapshotted": sum(1 for item in rows if item.get("inSnapshot")),
        "tsaVerified": sum(1 for item in rows if item.get("tsaVerified")),
    }


def _merge_practice_audit(
    fascicolo_id: str,
    audit_payload: dict[str, Any],
    rows: Iterable[Any],
) -> dict[str, Any]:
    """Aggiunge lo storico SQL operativo senza spacciarlo per prova WORM."""
    operational_events: list[dict[str, Any]] = []
    for row in rows or []:
        event_id = _text(getattr(row, "id", ""))
        kind = _text(getattr(row, "event_type", ""))
        raw_event_payload = getattr(row, "payload", {})
        event_payload = raw_event_payload if isinstance(raw_event_payload, dict) else {}
        document_id = _text(event_payload.get("document_id"))
        document_name = _text(event_payload.get("document_name"))
        source_href = ""
        source_download_href = ""
        if document_id:
            document_base = f"/fascicoli/{quote(fascicolo_id)}/documenti/{quote(document_id)}"
            source_href = f"{document_base}/visualizza?viewer=mobile"
            source_download_href = f"{document_base}/scarica"
        operational_events.append(
            {
                "eventId": f"practice:{event_id}" if event_id else f"practice:{len(operational_events)}",
                "kind": kind,
                "kindLabel": _audit_kind_label(kind),
                "eventTsUtc": _text(getattr(row, "created_at", "")),
                "eventHash": "",
                "eventHashShort": "",
                "prevEventHash": "",
                "signed": False,
                "signatureAlg": "",
                "worm": False,
                "snapshotId": "",
                "inSnapshot": False,
                "tsaVerified": False,
                "tone": _audit_kind_tone(kind),
                "proofHref": "",
                "message": _operational_audit_text(getattr(row, "message", "")),
                "reason": _operational_audit_text(getattr(row, "reason", "")),
                "operational": True,
                "actor": _text(getattr(row, "actor", "")),
                "sourceDocumentId": document_id,
                "sourceDocumentLabel": document_name,
                "sourceDocumentHref": source_href,
                "sourceDocumentDownloadHref": source_download_href,
            }
        )
    if not operational_events:
        return audit_payload
    legal_events = list(audit_payload.get("events") or [])
    events = sorted(
        [*legal_events, *operational_events],
        key=lambda item: (_text(item.get("eventTsUtc")), _text(item.get("eventId"))),
        reverse=True,
    )
    if legal_events:
        legal_summary = _audit_summary(legal_events)
        return {
            **audit_payload,
            "events": events,
            "summary": {
                **legal_summary,
                "total": len(events),
            },
        }
    return {
        **audit_payload,
        "enabled": True,
        "available": True,
        "status": "operational",
        "message": "Registro operativo del fascicolo: le conferme e i collegamenti sono tracciati. Firma, conservazione immutabile e bundle restano separati finché il presidio probatorio non è configurato.",
        "events": events,
        "summary": _audit_summary(events),
        "actions": {"bundle": ""},
    }


def audit_del_fascicolo(fascicolo_id: str, *, get_practice_engine=None) -> dict[str, Any]:
    rows = []
    audit_operativo_disponibile = bool(get_practice_engine)
    if get_practice_engine:
        try:
            rows = list(get_practice_engine().list_audit(fascicolo_id) or [])
        except Exception:
            audit_operativo_disponibile = False
            current_app.logger.exception("Audit operativo del fascicolo non leggibile per %s", fascicolo_id)
    risultato = _merge_practice_audit(fascicolo_id, _audit_trail(fascicolo_id), rows)
    return {**risultato, "operationalAuditAvailable": audit_operativo_disponibile}


def _audit_trail_placeholder() -> dict[str, Any]:
    return {
        "enabled": True,
        "available": True,
        "status": "lazy_non_caricato",
        "message": "Apri la sezione Audit per caricare le evidenze del fascicolo.",
        "events": [],
        "summary": {
            "total": 0,
            "signed": 0,
            "worm": 0,
            "snapshotted": 0,
            "tsaVerified": 0,
        },
        "actions": {"bundle": ""},
    }


def _empty_notification_relata() -> dict[str, Any]:
    return {
        "status": "nessuna_notifica",
        "statusLabel": "Nessuna notifica in lavorazione",
        "tone": "neutral",
        "releaseDetected": False,
        "pendingPortalDocuments": 0,
        "portalDocuments": 0,
        "officeDocuments": 0,
        "relataDocuments": 0,
        "signedRelataDocuments": 0,
        "proofDocuments": 0,
        "acquisitionHref": "/portali/pst/acquisizione?focus=documenti",
        "prepareHref": "/notifiche-legali#notifica",
        "depositHref": "/notifiche-legali#deposito",
        "primaryHref": "/portali/pst/acquisizione?focus=documenti",
        "primaryLabel": "Verifica portale",
        "systemNotification": "Nessuna notifica, relata o prova collegata da completare nel fascicolo.",
        "releasedDocuments": [],
        "documents": [],
        "steps": [],
    }


def _notifiche_legali_operation_href(
    fid: str,
    *,
    phase: str,
    documents: Iterable[Any] | None = None,
    entry_source: str = "",
) -> str:
    anchor = "deposito" if phase == "deposito" else "notifica"
    params: list[str] = []
    if fid:
        params.append(f"id_fascicolo={quote(fid)}")
    params.append(f"fase={quote(phase)}")
    document_ids: list[str] = []
    seen: set[str] = set()
    for document in documents or []:
        if isinstance(document, dict):
            document_id = _text(
                document.get("documentoLocaleId")
                or document.get("documentoId")
                or document.get("id")
            )
        else:
            document_id = _text(getattr(document, "id", ""))
        if not document_id or document_id in seen:
            continue
        seen.add(document_id)
        document_ids.append(document_id)
    if document_ids:
        params.append(f"documenti={quote(','.join(document_ids), safe=',')}")
    if _text(entry_source):
        params.append(f"ingresso={quote(_text(entry_source))}")
    query = f"?{'&'.join(params)}" if params else ""
    return f"/notifiche-legali{query}#{anchor}"


def _signature_settings(get_config_studio: Callable[[], Any] | None) -> dict[str, str]:
    mode = "laterale"
    place = ""
    canale = "auto"
    produttore = ""
    if not callable(get_config_studio):
        return {
            "visibleSignatureMode": mode,
            "visibleSignaturePlace": place,
            "visibleSignatureDatetimeMode": "data_ora",
            "canale": canale,
            "produttoreDispositivo": produttore,
        }
    try:
        from visible_signature import normalize_visible_signature_mode, resolve_visible_signature_place

        from web.services.firma_profilo_runtime import firma_utente_corrente

        gestore = get_config_studio()
        config = gestore.config
        firma_cfg = firma_utente_corrente(gestore)
        studio_cfg = getattr(config, "studio", None)
        mode = normalize_visible_signature_mode(getattr(firma_cfg, "visible_signature_mode", mode))
        canale = str(getattr(firma_cfg, "backend_preferito_normalizzato", "auto") or "auto")
        produttore = str(getattr(firma_cfg, "dispositivo_produttore", "") or "")
        place = resolve_visible_signature_place(
            city=getattr(studio_cfg, "city", "") if studio_cfg else "",
            province=getattr(studio_cfg, "province", "") if studio_cfg else "",
            address=getattr(studio_cfg, "indirizzo", "") if studio_cfg else "",
        )
    except Exception:
        pass
    return {
        "visibleSignatureMode": mode,
        "visibleSignaturePlace": place,
        "visibleSignatureDatetimeMode": "data_ora",
        "canale": canale,
        "produttoreDispositivo": produttore,
    }


def _enum_value(value: Any) -> str:
    return str(getattr(value, "value", value) or "")


def _text(value: Any, default: str = "") -> str:
    text = str(value if value is not None else default).strip()
    return text if text else default


def _fascicolo_lookup_keys(fascicolo: Any) -> set[str]:
    fields = (
        "id",
        "id_pratica",
        "numero",
        "numero_interno",
        "numero_rg",
        "riferimento",
        "reference",
        "codice",
        "codice_fascicolo",
        "source_external_id",
        "import_log_id",
    )
    keys = {_text(getattr(fascicolo, field, "")) for field in fields}
    keys.update({_text(getattr(fascicolo, "id", "")).upper(), _text(getattr(fascicolo, "id", "")).lower()})
    return {key for key in keys if key}


_RG_PREFIXED_RE = re.compile(
    r"\b(?:r\s*\.?\s*g\s*\.?|rg|n\s*\.?\s*causa|numero\s+di\s+ruolo(?:\s+generale)?)"
    r"\s*[:#]?\s*(\d{1,7})\s*[/.-]\s*((?:19|20)\d{2})(?:\s*/\s*[A-Z]{1,8})?\b",
    re.IGNORECASE,
)
_RG_STANDALONE_RE = re.compile(
    r"^\s*(?:r\s*\.?\s*g\s*\.?|rg)?\s*[:#]?\s*(\d{1,7})\s*[/.-]\s*((?:19|20)\d{2})(?:\s*/\s*[A-Z]{1,8})?\s*$",
    re.IGNORECASE,
)


def _identity_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", _text(value).casefold()).strip()


def _canonical_rg_reference(value: Any) -> str:
    raw = _text(value)
    if not raw:
        return ""
    match = _RG_STANDALONE_RE.match(raw) or _RG_PREFIXED_RE.search(raw)
    if not match:
        return ""
    try:
        number = str(int(match.group(1)))
    except (TypeError, ValueError):
        number = match.group(1).lstrip("0") or match.group(1)
    return f"{number}/{match.group(2)}"


def _fascicolo_rg_key(fascicolo: Any) -> str:
    candidates = [
        _rg(fascicolo),
        getattr(fascicolo, "numero_rg", ""),
    ]
    numero = _text(getattr(fascicolo, "numero_rg", ""))
    anno = _text(getattr(fascicolo, "anno_rg", ""))
    if numero and anno:
        candidates.append(f"{numero}/{anno}")
    for candidate in candidates:
        rg = _canonical_rg_reference(candidate)
        if rg:
            return rg
    return ""


def _deadline_text_blob(scadenza: Any) -> str:
    fields = [
        getattr(scadenza, "id_fascicolo", ""),
        getattr(scadenza, "titolo", ""),
        getattr(scadenza, "descrizione", ""),
        getattr(scadenza, "note", ""),
        getattr(scadenza, "judicial_office_name", ""),
        getattr(scadenza, "remote_hearing_source", ""),
        getattr(scadenza, "remote_hearing_access_info", ""),
        getattr(scadenza, "trace_json", ""),
    ]
    return "\n".join(_text(field) for field in fields if _text(field))


def _deadline_rg_candidates(scadenza: Any) -> set[str]:
    values: set[str] = set()
    for field in (
        getattr(scadenza, "id_fascicolo", ""),
        getattr(scadenza, "titolo", ""),
        getattr(scadenza, "descrizione", ""),
        getattr(scadenza, "note", ""),
        getattr(scadenza, "trace_json", ""),
    ):
        raw = _text(field)
        if not raw:
            continue
        direct = _canonical_rg_reference(raw)
        if direct:
            values.add(direct)
        for match in _RG_PREFIXED_RE.finditer(raw):
            values.add(f"{int(match.group(1))}/{match.group(2)}")
    return values


def _fascicolo_party_values(fascicolo: Any) -> set[str]:
    values = [
        getattr(fascicolo, "nome_cliente", ""),
        getattr(fascicolo, "controparte", ""),
        _fascicolo_client_label(fascicolo),
        _fascicolo_party_from_title(fascicolo),
    ]
    snapshot = getattr(fascicolo, "source_snapshot", None)
    if isinstance(snapshot, dict):
        for key in ("parti", "controparti", "assistiti", "clienti"):
            raw = snapshot.get(key)
            if isinstance(raw, list):
                values.extend(_text(item) for item in raw)
            else:
                values.append(_text(raw))
        for key in ("parte", "controparte", "nome_cliente", "cliente"):
            values.append(_text(snapshot.get(key)))
    cleaned: set[str] = set()
    for value in values:
        text = re.sub(r"\s*\([^)]*da collegare[^)]*\)\s*$", "", _text(value), flags=re.IGNORECASE).strip()
        identity = _identity_key(text)
        if len(identity) >= 5 and identity not in {"cliente da collegare", "fascicolo"}:
            cleaned.add(text)
    return cleaned


def _deadline_mentions_fascicolo_party(scadenza: Any, fascicolo: Any) -> bool:
    blob = _identity_key(_deadline_text_blob(scadenza))
    if not blob:
        return False
    return any(_identity_key(value) in blob for value in _fascicolo_party_values(fascicolo))


def _rg_candidates_from_text(value: Any) -> set[str]:
    raw = _text(value)
    values: set[str] = set()
    direct = _canonical_rg_reference(raw)
    if direct:
        values.add(direct)
    for match in _RG_PREFIXED_RE.finditer(raw):
        values.add(f"{int(match.group(1))}/{match.group(2)}")
    return values


def _document_text_matches_fascicolo(fascicolo: Any, text: str) -> bool:
    rg = _fascicolo_rg_key(fascicolo)
    if rg and rg in _rg_candidates_from_text(text):
        return True
    blob = _identity_key(text)
    if not blob:
        return False
    return any(_identity_key(value) in blob for value in _fascicolo_party_values(fascicolo))


def _fascicolo_alias_index(fascicoli: Iterable[Any]) -> tuple[dict[str, set[str]], dict[str, list[Any]], set[str]]:
    aliases: dict[str, set[str]] = {}
    by_rg: dict[str, list[Any]] = {}
    ids: set[str] = set()
    for fascicolo in fascicoli:
        fid = _text(getattr(fascicolo, "id", ""))
        if not fid:
            continue
        ids.add(fid)
        keys = set(_fascicolo_lookup_keys(fascicolo))
        rg = _fascicolo_rg_key(fascicolo)
        if rg:
            keys.update({rg, f"RG {rg}", f"R.G. {rg}"})
            by_rg.setdefault(rg, []).append(fascicolo)
        for key in keys:
            normalized = _identity_key(key)
            if normalized:
                aliases.setdefault(normalized, set()).add(fid)
    return aliases, by_rg, ids


def _resolve_scadenza_fascicolo_ids(
    scadenza: Any,
    *,
    alias_index: dict[str, set[str]],
    by_rg: dict[str, list[Any]],
    known_ids: set[str],
) -> set[str]:
    fid = _text(getattr(scadenza, "id_fascicolo", ""))
    if fid in known_ids:
        return {fid}
    direct_aliases = alias_index.get(_identity_key(fid), set()) if fid else set()
    if len(direct_aliases) == 1:
        return set(direct_aliases)

    matched: set[str] = set()
    for rg in _deadline_rg_candidates(scadenza):
        candidates = by_rg.get(rg, [])
        if len(candidates) == 1:
            matched.add(_text(getattr(candidates[0], "id", "")))
            continue
        party_matches = [
            _text(getattr(fascicolo, "id", ""))
            for fascicolo in candidates
            if _deadline_mentions_fascicolo_party(scadenza, fascicolo)
        ]
        if len(set(party_matches)) == 1:
            matched.add(party_matches[0])
    return {item for item in matched if item}


def _resolve_fascicolo(repo: Any, requested_id: str) -> Any:
    direct = repo.get(requested_id)
    if direct:
        return direct
    wanted = _text(requested_id).casefold()
    if not wanted:
        return None
    for fascicolo in repo.tutti():
        if wanted in {key.casefold() for key in _fascicolo_lookup_keys(fascicolo)}:
            return fascicolo
    return None


def _idrata_fascicoli_collegati(repo: Any, righe: Iterable[Any]) -> list[Any]:
    """Sostituisce le righe dell'indice leggero con i fascicoli per intero.

    Chi legge i collegati ne guarda anche i documenti: una riga anagrafica
    farebbe risultare quei fascicoli senza allegati, e il risultato sarebbe
    sbagliato senza sembrarlo. Se un fascicolo non si lascia rileggere si
    tiene la riga che c'era, che e' comunque meglio di perderlo.
    """
    idratati: list[Any] = []
    for riga in list(righe or []):
        if hasattr(riga, "documenti"):
            idratati.append(riga)
            continue
        fid = _text(getattr(riga, "id", ""))
        intero = None
        if fid:
            try:
                intero = repo.get(fid)
            except Exception:
                intero = None
        idratati.append(intero if intero is not None else riga)
    return idratati


def _looks_like_technical_user_label(value: str) -> bool:
    text = _text(value)
    if not text:
        return False
    if "@" in text:
        return True
    has_separator = any(separator in text for separator in (".", "_", "-"))
    has_space = any(ch.isspace() for ch in text)
    return has_separator and not has_space and text == text.lower()


def _humanize_technical_user_label(value: str) -> str:
    text = _text(value)
    if not _looks_like_technical_user_label(text):
        return text
    return " ".join(part.capitalize() for part in re.split(r"[._-]+", text) if part)


def _lead_lawyer_label(stored_value: Any, studio_avvocato_titolare: str = "") -> str:
    stored = _text(stored_value)
    studio = _text(studio_avvocato_titolare)
    if studio and (not stored or _looks_like_technical_user_label(stored)):
        return studio
    return _humanize_technical_user_label(stored) or studio


def _short(value: Any, limit: int = 120) -> str:
    text = " ".join(_text(value).split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "..."


_ACTIVITY_DOCUMENT_SOURCE_MARKER_RE = re.compile(
    r"\b(?:PEC_DOCUMENT_PRESIDIO|PEC_AUDIT):docpresidio:([^:\s]+):([^:\s]+):[^\s]+",
    re.IGNORECASE,
)


def _activity_labeled_source_value(text: str, label: str, *, limit: int) -> str:
    match = re.search(
        rf"\b{re.escape(label)}\s*:\s*(.*?)(?=\s+(?:Contesto letto|Modalità udienza|Fonte modalità udienza|Orario udienza|Attività per l'avvocato|PEC_DOCUMENT_PRESIDIO|PEC_AUDIT)\s*:|$)",
        text,
        re.IGNORECASE,
    )
    if not match:
        return ""
    value = match.group(1)
    if label == "Contesto letto":
        # Le versioni storiche concatenavano questa istruzione dopo l'estratto
        # senza un'etichetta separatrice. Non è testo della fonte documentale.
        generated_instruction = (
            "Verificare il provvedimento e predisporre l'atto, le note o la "
            "comunicazione richiesta prima della scadenza."
        )
        value = value.split(generated_instruction, 1)[0]
    return _short(value.strip(" -:;."), limit)


def _activity_source_document_payload(fascicolo_id: str, activity: Any) -> dict[str, Any]:
    """Espone la prova documentale di ogni evento derivato dal fascicolo.

    Il marcatore è tecnico e resta nei dati storici/audit; la UI riceve solo
    identificativo, nome, estratto e link del lettore interno tenant-aware.
    """

    raw = "\n".join(
        _text(getattr(activity, field, ""))
        for field in ("descrizione", "note", "remote_hearing_source")
        if _text(getattr(activity, field, ""))
    )
    source_fascicolo_id = ""
    source_document_id = ""
    source_is_derived = False
    for match in _ACTIVITY_DOCUMENT_SOURCE_MARKER_RE.finditer(raw):
        candidate_fascicolo_id = _text(match.group(1))
        candidate_document_id = _text(match.group(2))
        if not candidate_document_id:
            continue
        if candidate_fascicolo_id and fascicolo_id and candidate_fascicolo_id != fascicolo_id:
            continue
        source_fascicolo_id = candidate_fascicolo_id or fascicolo_id
        source_document_id = candidate_document_id
        source_is_derived = True
        break
    if not source_document_id:
        source_document_id = _text(getattr(activity, "id_documento", ""))
        source_fascicolo_id = fascicolo_id
    if not source_fascicolo_id or not source_document_id:
        return {
            "sourceDocumentId": "",
            "sourceDocumentHref": "",
            "sourceDocumentDownloadHref": "",
            "sourceDocumentLabel": "",
            "sourceExcerpt": "",
            "sourceIsDerived": False,
        }
    source_label = (
        _activity_labeled_source_value(raw, "Fonte documentale", limit=160)
        or _activity_labeled_source_value(raw, "Fonte modalità udienza", limit=160)
        or "Documento indicizzato del fascicolo"
    )
    source_excerpt = _activity_labeled_source_value(raw, "Contesto letto", limit=620)
    source_base = (
        f"/fascicoli/{quote(source_fascicolo_id, safe='')}/documenti/"
        f"{quote(source_document_id, safe='')}"
    )
    return {
        "sourceDocumentId": source_document_id,
        "sourceDocumentHref": f"{source_base}/visualizza",
        "sourceDocumentDownloadHref": f"{source_base}/scarica",
        "sourceDocumentLabel": source_label,
        "sourceExcerpt": source_excerpt,
        "sourceIsDerived": source_is_derived,
    }


# Riferimenti interni scritti nelle note storiche (id agenda, id operazione, id dei fatti dell'archivio):
# restano nei dati e nell'audit, l'avvocato vede solo il testo (verifica visiva 02/11/2026).
_ACTIVITY_TECHNICAL_REFERENCE_RE = re.compile(
    r"(?:Scadenza/agenda collegate:\s*[0-9A-Fa-f]{6,}\.?"
    r"|Operazione\s+eventi-unici-[0-9a-f]+\.?"
    r"|\s*Prove:\s*fat_[0-9a-f]+(?:\s*,\s*fat_[0-9a-f]+)*\.?)"
)


def _activity_notes_for_user(value: Any) -> str:
    text = _text(value)
    text = _ACTIVITY_DOCUMENT_SOURCE_MARKER_RE.sub("", text)
    text = _ACTIVITY_TECHNICAL_REFERENCE_RE.sub("", text)
    text = re.sub(r"[ \t]{2,}", " ", text).strip()
    return _short(text, 900)


def _activity_is_identity_document_expiry_observation(activity: Any) -> bool:
    """Esclude dai dati operativi le vecchie false rilevazioni documentali.

    Alcune versioni precedenti hanno registrato come ``termine`` la data di
    validità di una carta d'identità o di una patente citata nel fascicolo.
    Il dato storico non viene cancellato: è escluso dalla timeline processuale
    perché non è un adempimento dell'avvocato. Le nuove analisi lo bloccano già
    nel presidio documentale.
    """

    from pct.fascicolo_document_presidio import is_identity_expiry_observation

    return is_identity_expiry_observation(activity)


def _activity_is_system_observation(activity: Any) -> bool:
    """Riconosce gli eventi storici/importati che non sono attività manuali."""

    title = _clean_key(getattr(activity, "titolo", ""))
    description = _clean_key(getattr(activity, "descrizione", ""))
    return title in {"udienza rilevata", "termine rilevato"} or any(
        marker in description
        for marker in (
            "rilevata dal payload autorizzato",
            "rilevata da pec",
            "documento indicizzato del fascicolo",
            "importata automaticamente da polisweb",
        )
    )


def _technical_filename(value: Any) -> bool:
    name = _text(value)
    return bool(re.fullmatch(r"\d{10,}(?:\.[A-Za-z0-9]{2,8})?", name))


def _clean_document_filename(value: Any) -> str:
    name = _text(value)
    if not name:
        return ""
    name = name.replace("\\", "/").rsplit("/", 1)[-1].strip()
    name = re.sub(r"\s+", " ", name)
    return name


def _is_import_pratiche_marker(value: Any) -> bool:
    text = _text(value).casefold()
    return any(
        marker in text
        for marker in (
            "quickorganizer",
            "import quickorganizer",
            "import pratiche",
            "gestionale precedente",
            "pacchetto pratiche",
        )
    )


def _quickorganizer_name_from_note(note: Any) -> str:
    text = _text(note)
    if not re.match(r"^(?:import\s+quickorganizer|import\s+pratiche)\.", text, flags=re.IGNORECASE):
        return ""
    tail = text.split(".", 1)[1].strip() if "." in text else ""
    candidate = tail.split(" - ", 1)[0].strip()
    candidate = _clean_document_filename(candidate)
    if not candidate or _technical_filename(candidate):
        return ""
    return candidate


def _document_type_label(value: Any) -> str:
    raw = _enum_value(value).upper().replace(" ", "_")
    labels = {
        "ATTO_GIUDIZIARIO": "Atto giudiziario",
        "ATTO": "Atto",
        "RICORSO": "Ricorso",
        "CITAZIONE": "Atto di citazione",
        "COMPARSA": "Comparsa",
        "MEMORIA": "Memoria",
        "ISTANZA": "Istanza",
        "PROCURA": "Procura alle liti",
        "ALLEGATO": "Allegato",
        "SENTENZA": "Provvedimento - sentenza",
        "ORDINANZA": "Provvedimento - ordinanza",
        "DECRETO": "Provvedimento - decreto",
        "VERBALE": "Verbale",
        "COMUNICAZIONE": "Comunicazione",
        "PEC": "Comunicazione PEC",
    }
    if raw in labels:
        return labels[raw]
    return raw.replace("_", " ").title() if raw else "Documento"


def _source_label_for_document(doc: Any) -> str:
    source = _enum_value(getattr(doc, "fonte_documento", ""))
    portal_class = _text(getattr(doc, "classificazione_portale", ""))
    if source == "IMPORT_ESTERNO" and _is_import_pratiche_marker(portal_class):
        return "Importazione fascicolo"
    if source == "TEMPLATE_ATTI_COMPILATORE":
        return "Redazione atti"
    if source == "IMPORT_ESTERNO":
        return "Documento importato"
    if source in {"PORTALE_TELEMATICO", "PST", "POLISWEB"}:
        return "Portale Servizi"
    return _DOCUMENT_SOURCE_LABELS.get(source) or _readable_source_key(source) or "Studio"


# Provenienze registrate in `fonte_documento`: all'avvocato si mostra l'etichetta italiana, mai la chiave.
_DOCUMENT_SOURCE_LABELS = {
    "CARICAMENTO_STUDIO": "Studio",
    "REDAZIONE_STUDIO": "Redazione dello studio",
    "APERTURA_FASCICOLO_VELOCE": "Apertura del fascicolo",
    "COPIA_RUOTATA_DA_LETTORE": "Copia raddrizzata dal lettore",
    "CTU_LIQUIDAZIONE": "Liquidazione CTU",
    "DOCUMENTI_AI_SERVER": "Documenti dello studio",
    "EDITOR_AI_LEX": "Editor con Lex",
    "BOZZA_PASSO": "Bozza da rivedere e firmare",
    "BOZZA_NOTE_127_TER": "Bozza da rivedere e firmare",
    "NOTIFICA_LEGALE": "Notifica legale",
    "PAGOPA_RT_PEC": "Ricevuta PagoPA via PEC",
    "PEC_AUDIT_NOTIFICATION_RECEIPT": "Ricevuta PEC di notifica",
    "PEC_AUDIT_PIPELINE": "PEC dello studio",
    "PEC_CANCELLERIA": "PEC di cancelleria",
}


# Fonte del fascicolo (`fascicolo.source`) e stato di allineamento col portale, in italiano.
_PORTAL_SOURCE_LABELS = {
    "IMPORT_PRATICHE": "Importazione pratiche",
    "PRATICHE": "Importazione pratiche",
    "PST": "Portale Servizi Telematici",
    "POLISWEB": "Portale Servizi Telematici",
    "PDP": "Portale deposito atti penali",
    "PAT": "Processo amministrativo telematico",
    "PTT": "Processo tributario telematico",
    "PEC": "PEC",
    "CARTACEO": "Fascicolo cartaceo",
    "AGENDA": "Agenda dello studio",
}
_PORTAL_SYNC_LABELS = {
    "IMPORTATO": "importato dal portale",
    "SINCRONIZZATO": "allineato al portale",
    "LOCALE": "solo dati dello studio",
}


def _portal_source_label(value: Any) -> str:
    key = _text(getattr(value, "value", value)).strip()
    return _PORTAL_SOURCE_LABELS.get(key.upper()) or (_readable_source_key(key) if key.isupper() or "_" in key else key)


def _portal_sync_label(value: Any) -> str:
    key = _text(getattr(value, "value", value)).strip() or "LOCALE"
    return _PORTAL_SYNC_LABELS.get(key.upper()) or _readable_source_key(key).lower()


def _readable_source_key(source: str) -> str:
    """Una chiave non censita diventa testo leggibile («NUOVA_FONTE» → «Nuova fonte»)."""
    words = _text(source).replace("_", " ").strip().lower()
    return words[:1].upper() + words[1:] if words else ""


def _portal_class_for_document(doc: Any) -> str:
    portal_class = _text(getattr(doc, "classificazione_portale", ""))
    if _is_import_pratiche_marker(portal_class):
        return _document_type_label(getattr(doc, "tipo", ""))
    return portal_class


def _e_pdf(doc: Any) -> bool:
    return str(getattr(doc, "nome", "") or "").lower().endswith(".pdf")


def _versione_pdfa(doc: Any) -> str:
    """La versione PDF/A registrata dalla conversione (etichetta del documento), se c'è."""
    return next((str(t) for t in getattr(doc, "tags", []) or [] if str(t).upper().startswith("PDF/A-")), "")


def _pdfa_convertibile(doc: Any, signed: bool) -> bool:
    portale = str(_enum_value(getattr(doc, "fonte_documento", "")) or "").strip().upper() == "PORTALE_TELEMATICO"
    return _e_pdf(doc) and not signed and not portale and not _versione_pdfa(doc)


def _visible_document_tags(doc: Any, *, display_name: str, technical_name: str) -> list[str]:
    from pct.bozze_passi.modello import etichette_visibili

    out: list[str] = []
    seen: set[str] = set()
    # I marcatori interni delle bozze («bozza-passo:…») diventano «Bozza preparata da IUSENTRA».
    for raw_tag in etichette_visibili(doc):
        tag = _italian_dates_in_text(raw_tag)
        key = tag.casefold().strip()
        if not key:
            continue
        if key.startswith("iusentra:"):
            continue
        if any(token in key for token in ("quickorganizer", "import_esterno", "backend", "frontend", "payload", "runtime", "legacy")):
            continue
        if key in {"email", "mail"}:
            tag = "Email"
        elif key == "pec":
            tag = "PEC"
        elif key in {"pst", "polisweb", "portale"}:
            tag = "Portale Servizi"
        dedupe = tag.casefold()
        if dedupe in seen:
            continue
        seen.add(dedupe)
        out.append(tag)
    if technical_name and technical_name != display_name:
        out.append(f"Nome file originale: {technical_name}")
    return out[:6]


def _notification_document_haystack(doc: Any) -> str:
    return " ".join(
        _text(value).lower()
        for value in (
            getattr(doc, "nome", ""),
            getattr(doc, "nome_originale", ""),
            getattr(doc, "nome_portale", ""),
            getattr(doc, "tipo", ""),
            getattr(doc, "tipo_atto_portale", ""),
            getattr(doc, "classificazione_portale", ""),
            getattr(doc, "note", ""),
            " ".join(str(item) for item in (getattr(doc, "tags", []) or [])),
        )
    )


def _notification_context_present(text: str) -> bool:
    return any(
        token in text
        for token in (
            "notifica",
            "notificaz",
            "originale notificato",
            "legge n. 53",
            "legge 53",
            "l. 53",
            "notifica_id",
            "notificazione ai sensi",
        )
    )


def _notification_proof_kind_for_document(doc: Any) -> str:
    from pct.procedura_fasi.ruolo_dagli_atti import oggetto_messaggio_deposito

    if _text(getattr(doc, "fonte_documento", "")).upper() == "PEC_CANCELLERIA":
        # La provenienza d'ufficio non documenta una notifica in proprio dello studio.
        return ""
    if any(oggetto_messaggio_deposito(getattr(doc, campo, "")) for campo in ("nome", "nome_originale", "nome_portale")):
        return ""
    text = _notification_document_haystack(doc)
    has_context = _notification_context_present(text)
    if _notification_proof_deposit_confirmed(doc):
        return "deposito_prova"
    if "relata" in text and has_context:
        return "relata"
    if "originale notificato" in text and any(
        token in text for token in ("ricorso", "citazione", "comparsa", "memoria", "istanza", "atto", "decreto")
    ):
        return "atto_notificato"
    if has_context and any(token in text for token in ("accettazione", "rac")):
        return "rac"
    if has_context and any(token in text for token in ("consegna", "rdac", "avvenuta consegna")):
        return "rdac"
    if has_context and any(token in text for token in ("pec inviata", "postacert", ".eml", "messaggio pec")):
        return "pec"
    if has_context and "attestazione di conform" in text:
        return "attestazione"
    if bool(getattr(doc, "prova_notifica", False)):
        return "atto_notificato"
    return ""


def _notification_proof_deposit_confirmed(doc: Any) -> bool:
    text = _notification_document_haystack(doc)
    if "deposito telematico" not in text and "data deposito" not in text:
        return False
    has_notification_scope = any(
        token in text
        for token in (
            "originale notificato",
            "relata di notifica",
            "prova notifica",
            "notifica_id",
            "notificazione ai sensi",
        )
    )
    if not has_notification_scope:
        return False
    return any(
        token in text
        for token in (
            "consegna",
            "accettazione",
            "esito",
            "data deposito",
            "copia informatica scaricata dal polisweb",
        )
    )


def _notification_parse_italian_datetime(date_text: Any, time_text: Any = "") -> datetime | None:
    raw_date = _text(date_text).replace("-", "/").strip()
    raw_time = _text(time_text).strip()
    if not raw_date:
        return None
    candidates: list[tuple[str, str]] = []
    if raw_time:
        if len(raw_time.split(":")) == 2:
            candidates.append((f"{raw_date} {raw_time}", "%d/%m/%Y %H:%M"))
        candidates.append((f"{raw_date} {raw_time}", "%d/%m/%Y %H:%M:%S"))
    candidates.append((raw_date, "%d/%m/%Y"))
    for candidate, fmt in candidates:
        try:
            return datetime.strptime(candidate, fmt)
        except ValueError:
            continue
    return None


def _notification_datetime_from_text(text: str) -> datetime | None:
    if not text:
        return None
    date_pattern = r"(\d{1,2}[/-]\d{1,2}[/-]\d{4})"
    time_pattern = r"(?:\s+(?:alle\s+ore|ore|h\.?)\s*(\d{1,2}:\d{2}(?::\d{2})?))?"
    semantic_patterns = (
        rf"\bdata\s+(?:notifica|notificazione|deposito|consegna|accettazione|ricezione|invio)\s*:?\s*{date_pattern}{time_pattern}",
        rf"\b(?:notificat[oa]|depositat[oa]|consegnat[oa]|accettat[oa]|inviat[oa])\s+(?:il|in\s+data)?\s*{date_pattern}{time_pattern}",
        rf"\b(?:rac|rdac|accettazione|consegna|relata|notifica|notificazione|deposito)\b[^\n\r]{{0,80}}?\b{date_pattern}{time_pattern}",
    )
    for pattern in semantic_patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            parsed = _notification_parse_italian_datetime(match.group(1), match.group(2) if match.lastindex and match.lastindex >= 2 else "")
            if parsed:
                return parsed
    compact = re.search(r"\b(20\d{2})(\d{2})(\d{2})(?:\d{6})?\b", text)
    if compact:
        try:
            return datetime(int(compact.group(1)), int(compact.group(2)), int(compact.group(3)))
        except ValueError:
            return None
    return None


def _notification_document_effective_datetime(doc: Any) -> datetime | None:
    for value in (
        getattr(doc, "data_documento", ""),
        getattr(doc, "data_deposito_portale", ""),
        getattr(doc, "data_notifica", ""),
        getattr(doc, "data_comunicazione_cancelleria", ""),
    ):
        parsed = _parse_datetime(value)
        if parsed:
            return parsed
    return _notification_datetime_from_text(_notification_document_haystack(doc))


def _notification_release_effective_datetime(release: dict[str, Any]) -> datetime | None:
    for key in (
        "dataDeposito",
        "data_deposito",
        "dataComunicazione",
        "data_comunicazione",
        "ricevutaIl",
        "ricevuta_il",
        "timestamp",
        "data",
    ):
        parsed = _parse_datetime(release.get(key))
        if parsed:
            return parsed
    return _notification_datetime_from_text(" ".join(_text(release.get(key)) for key in ("nome", "tipo", "riferimentoPortale")))


def _notification_is_historical_import_source(doc: Any) -> bool:
    text = _notification_document_haystack(doc)
    return any(
        token in text
        for token in (
            "quickorganizer",
            "quick organizer",
            "import-pratiche",
            "import_pratiche",
            "importazione pratica",
            "studio telematico",
            "gestionale precedente",
            "legacy",
        )
    )


def _notification_legacy_assessment(
    documents: Iterable[Any],
    notification_kinds: dict[int, str],
    historical_pending_releases: Iterable[dict[str, Any]] = (),
) -> dict[str, Any]:
    legacy_signal_count = 0
    strict_signal_count = 0
    signal_count = 0
    basis: list[str] = []
    latest_legacy: datetime | None = None
    earliest_strict: datetime | None = None
    for doc in documents:
        kind = notification_kinds.get(id(doc)) or ""
        text = _notification_document_haystack(doc)
        if not kind and not _notification_context_present(text):
            continue
        signal_count += 1
        effective = _notification_document_effective_datetime(doc)
        if effective is not None and effective >= NOTIFICATION_STRICT_TRACKING_FROM:
            strict_signal_count += 1
            earliest_strict = min(earliest_strict, effective) if earliest_strict else effective
            basis.append("documento successivo al 19/07/2026")
            continue
        if effective is not None and effective <= NOTIFICATION_HISTORICAL_CUTOFF:
            legacy_signal_count += 1
            latest_legacy = max(latest_legacy, effective) if latest_legacy else effective
            basis.append("data documento/notifica entro 19/07/2026")
            continue
        if _notification_is_historical_import_source(doc):
            legacy_signal_count += 1
            basis.append("documento importato dallo storico")
    for release in historical_pending_releases:
        signal_count += 1
        legacy_signal_count += 1
        effective = _notification_release_effective_datetime(release)
        if effective is not None:
            latest_legacy = max(latest_legacy, effective) if latest_legacy else effective
        basis.append("PEC cancelleria storica entro 19/07/2026")
    return {
        "legacyAssumedHandled": bool(legacy_signal_count and not strict_signal_count),
        "legacySignalCount": legacy_signal_count,
        "strictSignalCount": strict_signal_count,
        "notificationSignalCount": signal_count,
        "legacyEffectiveAt": latest_legacy.isoformat() if latest_legacy else "",
        "strictEffectiveAt": earliest_strict.isoformat() if earliest_strict else "",
        "basis": sorted(set(basis)),
    }


def _notification_kind_label(kind: str) -> str:
    return {
        "documento_ufficio": "Documento d'ufficio",
        "atto_notificato": "Atto notificato",
        "relata": "Relata",
        "pec": "PEC inviata",
        "rac": "RAC",
        "rdac": "RdAC",
        "deposito_prova": "Deposito prova",
        "attestazione": "Attestazione di conformità",
        "prova": "Prova notifica",
    }.get(kind, "Documento")


def _notification_status_label(status: str) -> str:
    return {
        "firmato": "firmato",
        "acquisito": "acquisito",
        "inviato": "inviato",
        "ricevuta_presente": "ricevuta presente",
        "documento_notificato": "notificato",
        "depositato": "depositato",
    }.get(status, status.replace("_", " "))


def _notification_proof_key(doc: Any, kind: str) -> str:
    digest = _text(getattr(doc, "hash_sha256", "")).lower()
    # Il codice di notifica è comune alle consegne di tutti i destinatari.
    # Senza impronta, tieni distinte le ricevute registrate con identità diverse.
    if kind in {"rac", "rdac"}:
        if digest:
            return f"{kind}|sha:{digest}"
        if documento_id := _document_id(doc):
            return f"{kind}|documento:{documento_id}"
    text = _notification_document_haystack(doc)
    match = re.search(r"notifica[_\s-]*id[:_\s-]*([a-z0-9_-]+)", text, flags=re.IGNORECASE)
    if match:
        return f"{kind}|notifica:{match.group(1).casefold()}"
    if digest:
        return f"{kind}|sha:{digest}"
    name = _normalise_office_document_name(
        getattr(doc, "nome", "") or getattr(doc, "nome_originale", "") or getattr(doc, "nome_portale", "")
    )
    return f"{kind}|nome:{name}"


def _notification_communication_documents(fascicolo: Any) -> list[Any]:
    """Documenti di notifica che appartengono alle comunicazioni, non a una nuova relata."""

    documents = list(getattr(fascicolo, "documenti", []) or [])
    communication_kinds = {"atto_notificato", "pec", "rac", "rdac", "attestazione"}
    out: list[Any] = []
    seen: set[str] = set()
    for doc in documents:
        kind = _notification_proof_kind_for_document(doc)
        if kind not in communication_kinds:
            continue
        key = _notification_proof_key(doc, kind)
        if key in seen:
            continue
        seen.add(key)
        out.append(doc)
    return out


def _professional_document_name(doc: Any, counters: Counter[str]) -> str:
    portal_name = _clean_document_filename(getattr(doc, "nome_portale", ""))
    original_name = _clean_document_filename(getattr(doc, "nome_originale", ""))
    stored_name = _clean_document_filename(getattr(doc, "nome", ""))
    path_name = _clean_document_filename(getattr(doc, "percorso", ""))
    note_name = _quickorganizer_name_from_note(getattr(doc, "note", ""))
    tags = {str(tag).casefold().strip() for tag in (getattr(doc, "tags", []) or [])}
    renamed_by_user = "iusentra:nome-personalizzato" in tags
    migrated_user_rename = bool(
        stored_name
        and path_name
        and stored_name.casefold() == path_name.casefold()
        and not _technical_filename(stored_name)
        and any(
            candidate and candidate.casefold() != stored_name.casefold() and _technical_filename(candidate)
            for candidate in (portal_name, original_name)
        )
    )
    if (renamed_by_user or migrated_user_rename) and stored_name:
        return stored_name
    signed_names = [
        candidate
        for candidate in (portal_name, note_name, original_name, stored_name, path_name)
        if candidate and candidate.lower().endswith(".p7m")
    ]
    if signed_names:
        for candidate in signed_names:
            if not _technical_filename(candidate):
                return candidate
        return signed_names[0]
    for candidate in (portal_name, note_name, original_name, stored_name):
        if candidate and not _technical_filename(candidate):
            return candidate
    label = _document_type_label(getattr(doc, "tipo", ""))
    counters[label] += 1
    suffix = f" {counters[label]}" if counters[label] > 1 else ""
    return f"{label}{suffix}"


def _document_name_with_signature_suffix(doc: Any, display_name: str, *candidate_names: Any) -> str:
    name = _clean_document_filename(display_name)
    if not name or name.lower().endswith((".p7m", ".sig", ".pkcs7")):
        return name
    if not document_has_signed_container(doc, name, *candidate_names):
        return name
    return f"{name}.p7m"


def _fascicolo_party_from_title(fascicolo: Any) -> str:
    snapshot = getattr(fascicolo, "source_snapshot", None)
    practice = ""
    if isinstance(snapshot, dict):
        practice = _text(snapshot.get("pratica") or snapshot.get("title") or snapshot.get("titolo"))
    title = practice or _text(getattr(fascicolo, "titolo", ""))
    match = re.split(r"\s+c(?:\.|ontro)?\s+", title, maxsplit=1, flags=re.IGNORECASE)
    candidate = match[0].strip(" -:") if match else title.strip(" -:")
    return candidate if candidate and candidate.casefold() != title.casefold() else candidate


def _fascicolo_client_label(fascicolo: Any) -> str:
    linked = _text(getattr(fascicolo, "nome_cliente", ""))
    if linked:
        return linked
    inferred = _fascicolo_party_from_title(fascicolo)
    if inferred:
        return f"{inferred} (da collegare in anagrafica)"
    return "Cliente da collegare"


def _codice_oggetto_label(fascicolo: Any) -> str:
    code = _text(getattr(fascicolo, "codice_oggetto_pst", ""))
    if code:
        return correct_deposito_oggetto_for_context(code, fascicolo)
    object_text = _text(getattr(fascicolo, "oggetto", ""))
    if re.match(r"^\d{3,}\s*-", object_text):
        return object_text
    snapshot = getattr(fascicolo, "source_snapshot", None)
    if isinstance(snapshot, dict):
        snap_object = _text(snapshot.get("oggetto"))
        if re.match(r"^\d{3,}\s*-", snap_object):
            return snap_object
    return ""


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    else:
        raw = _text(value)
        if not raw:
            return None
        parsed = None
        for sample in (raw.replace("Z", "+00:00"), raw[:19], raw[:10]):
            try:
                parsed = datetime.fromisoformat(sample)
                break
            except ValueError:
                continue
        if parsed is None:
            for sample, fmt in (
                (raw[:19], "%d/%m/%Y %H:%M:%S"),
                (raw[:16], "%d/%m/%Y %H:%M"),
                (raw[:10], "%d/%m/%Y"),
            ):
                try:
                    parsed = datetime.strptime(sample, fmt)
                    break
                except ValueError:
                    continue
        if parsed is None:
            return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(ROME_TZ).replace(tzinfo=None)
    return parsed


def _parse_date(value: Any) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    parsed = _parse_datetime(value)
    if parsed:
        return parsed.date()
    raw = _text(value)
    for sample, fmt in (
        (raw[:10], "%Y-%m-%d"),
        (raw[:10], "%d/%m/%Y"),
        (raw[:10], "%d-%m-%Y"),
        (raw[:10], "%d.%m.%Y"),
    ):
        try:
            return datetime.strptime(sample, fmt).date()
        except ValueError:
            continue
    return None


def _date_label(value: Any) -> str:
    parsed = _parse_date(value)
    if not parsed:
        return _text(value, "n.d.")
    return parsed.strftime("%d/%m/%Y")


def _date_label_optional(value: Any) -> str:
    if not _text(value):
        return ""
    return _date_label(value)


_ISO_DATE_IN_TEXT_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})(?:[T\s]\d{2}:\d{2}(?::\d{2})?)?\b")


def _italian_dates_in_text(value: Any) -> str:
    text = _text(value)
    if not text:
        return ""

    def _replace(match: re.Match[str]) -> str:
        year, month, day = match.group(1), match.group(2), match.group(3)
        try:
            return date(int(year), int(month), int(day)).strftime("%d/%m/%Y")
        except ValueError:
            return match.group(0)

    return _ISO_DATE_IN_TEXT_RE.sub(_replace, text)


def _closure_date_value(fascicolo: Any) -> str:
    direct = _text(getattr(fascicolo, "data_chiusura", ""))
    if direct:
        return direct
    archivio = getattr(fascicolo, "archivio", None)
    archived_at = _text(getattr(archivio, "data_archiviazione", "") if archivio else "")
    if archived_at:
        return archived_at
    closed_states = {StatoFascicolo.DEFINITO.value, StatoFascicolo.ARCHIVIATO.value}
    if _enum_value(getattr(fascicolo, "stato", "")) in closed_states:
        for step in reversed(getattr(fascicolo, "avanzamento", []) or []):
            if _enum_value(getattr(step, "stato_nuovo", "")) in closed_states:
                return _text(getattr(step, "data", ""))
    return ""


def _activity_is_hearing(activity: Any) -> bool:
    raw_type = _enum_value(getattr(activity, "tipo", "")).upper()
    title = _text(getattr(activity, "titolo", "")).upper()
    return "UDIENZA" in raw_type or "UDIENZA" in title


def _hearing_row(fascicolo: Any, apps: Iterable[Any] | None = None) -> tuple[str, str]:
    """Etichetta onesta: «Prossima udienza» solo per una data futura, altrimenti «Ultima udienza»."""
    value = _next_hearing_value(fascicolo, apps)
    parsed = _parse_date(value) if value else None
    if parsed is not None and parsed < datetime.now(ROME_TZ).date():
        return "Ultima udienza", _date_label(value)
    return "Prossima udienza", _date_label(value)


def _next_hearing_value(fascicolo: Any, apps: Iterable[Any] | None = None) -> str:
    # «Oggi» dell'avvocato in Europe/Rome; una data registrata come prossima udienza ma già trascorsa
    # non prevale su un'udienza futura letta dall'agenda o dalle attività.
    today = datetime.now(ROME_TZ).date()
    direct = _text(getattr(fascicolo, "data_prossima_udienza", ""))
    direct_date = _parse_date(direct) if direct else None
    if direct and (direct_date is None or direct_date >= today):
        return direct
    future_dates: list[date] = []
    past_dates: list[date] = [direct_date] if direct_date else []
    for activity in getattr(fascicolo, "attivita", []) or []:
        if not _activity_is_hearing(activity):
            continue
        parsed = _parse_date(getattr(activity, "data", ""))
        if not parsed:
            continue
        (future_dates if parsed >= today else past_dates).append(parsed)
    for app in apps or []:
        label = f"{_text(getattr(app, 'titolo', ''))} {_text(getattr(app, 'tipo', ''))}".upper()
        if "UDIENZA" not in label:
            continue
        parsed = _parse_date(getattr(app, "data_ora", "") or getattr(app, "data", ""))
        if not parsed:
            continue
        (future_dates if parsed >= today else past_dates).append(parsed)
    if future_dates:
        return min(future_dates).isoformat()
    if past_dates:
        return max(past_dates).isoformat()
    return ""


def _ruolo_diverso(procedimento: Any, rg_key: str) -> bool:
    """La voce dichiara un numero di ruolo (numero/anno) diverso da quello del fascicolo."""
    trovato = re.search(r"(\d{1,7})\s*/\s*(\d{4})", _text(procedimento))
    atteso = re.search(r"(\d{1,7})\s*/\s*(\d{4})", _text(rg_key))
    if not trovato or not atteso:
        return False
    return (int(trovato.group(1)), trovato.group(2)) != (int(atteso.group(1)), atteso.group(2))


def _agenda_for_fascicolo(get_agenda: Callable[[], Any], fascicolo: Any, *,
                          candidati: Callable[[str], Iterable[Any]] | None = None) -> list[Any]:
    fid = _text(getattr(fascicolo, "id", ""))
    source_external_id = _text(getattr(fascicolo, "source_external_id", ""))
    rg_key = _fascicolo_rg_key(fascicolo)
    terms = {
        value
        for value in (
            source_external_id,
            rg_key,
            f"RG {rg_key}" if rg_key else "",
        )
        if value
    }
    # Il solo numero di ruolo («538») non identifica il procedimento: compare negli hash delle PEC e nei
    # ruoli di altri anni (verifica del 31/10/2026, V31). Si cercano ruolo completo e identificativi.
    snapshot = getattr(fascicolo, "source_snapshot", None)
    if isinstance(snapshot, dict):
        terms.add(_text(snapshot.get("external_id")))
        numero = _text(snapshot.get("numero"))
        anno = _text(snapshot.get("anno"))
        if numero and anno:
            terms.add(f"{numero}/{anno}")
            terms.add(f"RG {numero}/{anno}")
    normalized_terms = {_identity_key(term) for term in terms if _identity_key(term)}
    profile_id = f"fascicolo:{fid}" if fid else ""
    out: list[Any] = []
    seen: set[str] = set()
    appuntamenti = candidati(fid) if candidati is not None else get_agenda().tutti()
    for app in appuntamenti:
        app_id = _text(getattr(app, "id", ""))
        linked_case_id = _text(getattr(app, "id_fascicolo", ""))
        if linked_case_id and linked_case_id != fid:
            continue
        direct_match = bool(
            linked_case_id and linked_case_id == fid
            or profile_id and _text(getattr(app, "external_profile_id", "")) == profile_id
            or source_external_id and _text(getattr(app, "external_source_url", "")) == source_external_id
        )
        haystack = _identity_key(
            " ".join(
                _text(value)
                for value in (
                    getattr(app, "titolo", ""),
                    getattr(app, "note", ""),
                    getattr(app, "procedimento", ""),
                    getattr(app, "cliente", ""),
                    getattr(app, "tribunale", ""),
                    getattr(app, "external_source_url", ""),
                    getattr(app, "external_profile_id", ""),
                    getattr(app, "external_uid", ""),
                )
                if _text(value)
            )
        )
        if not direct_match and _ruolo_diverso(getattr(app, "procedimento", ""), rg_key):
            continue
        parole = f" {haystack} "
        if direct_match or any(f" {term} " in parole for term in normalized_terms):
            if app_id and app_id in seen:
                continue
            seen.add(app_id)
            out.append(app)
    return sorted(agenda_readings(out), key=lambda item: _text(getattr(item, "data_ora", "")))


def _time_label(value: Any) -> str:
    parsed = _parse_datetime(value)
    if not parsed:
        return ""
    return parsed.strftime("%H:%M")


def _datetime_label(value: Any) -> str:
    parsed = _parse_datetime(value)
    if not parsed:
        return _text(value)
    return parsed.strftime("%d/%m/%Y %H:%M")


def _euro(value: Any) -> str:
    return format_euro_it(value)


PAYMENT_KINDS = (
    "contributo_unificato",
    "spese_esborsi",
    "fondo_spese",
    "liquidazione_giudice",
    "parcella",
)

PAYMENT_KIND_LABELS = {
    "contributo_unificato": "Contributo unificato",
    "spese_esborsi": "Spese/esborsi",
    "fondo_spese": "Fondo spese",
    "liquidazione_giudice": "Liquidazione giudice",
    "parcella": "Parcella",
}

PAYMENT_KIND_ALIASES = {
    "cu": "contributo_unificato",
    "contributo": "contributo_unificato",
    "contributo_unificato": "contributo_unificato",
    "contributo unificato": "contributo_unificato",
    "spese": "spese_esborsi",
    "esborsi": "spese_esborsi",
    "spese_esborsi": "spese_esborsi",
    "spese esborsi": "spese_esborsi",
    "fondo": "fondo_spese",
    "fondo_spese": "fondo_spese",
    "fondo spese": "fondo_spese",
    "anticipazione": "spese_esborsi",
    "anticipazioni": "spese_esborsi",
    "liquidazione": "liquidazione_giudice",
    "liquidazione_giudice": "liquidazione_giudice",
    "liquidazione giudice": "liquidazione_giudice",
    "parcella": "parcella",
    "parcelle": "parcella",
}

PAYMENT_STATUS_LABELS = {
    "esenzione_dichiarata": "Dichiarazione di esenzione presente",
    "non_previsto": "Non previsto",
    "da_registrare": "Da registrare",
    "pagato": "Pagato",
    "parziale": "Parziale",
    "da_emettere": "Da emettere",
    # Riconvalida degli incassi (pct.incasso_provato): credito senza prova di pagamento.
    "da_incassare": "Da incassare",
}

PAYMENT_STATUS_TONES = {
    "esenzione_dichiarata": "info",
    "non_previsto": "neutral",
    "da_registrare": "warning",
    "pagato": "success",
    "parziale": "orange",
    "da_emettere": "warning",
    "da_incassare": "warning",
}

PAYMENT_DEFAULT_STATUS = {
    "contributo_unificato": "da_registrare",
    "spese_esborsi": "non_previsto",
    "fondo_spese": "non_previsto",
    "liquidazione_giudice": "non_previsto",
    "parcella": "da_emettere",
}


def _normalise_payment_kind(value: Any) -> str:
    raw = _text(value).lower().replace("-", "_").replace(".", "_")
    raw = re.sub(r"\s+", " ", raw.replace("_", " ")).strip()
    compact = raw.replace(" ", "_")
    return PAYMENT_KIND_ALIASES.get(compact) or PAYMENT_KIND_ALIASES.get(raw) or ""


def _normalise_payment_status(value: Any, *, default: str = "") -> str:
    raw = _text(value).lower().replace("-", "_").replace(".", "_")
    raw = re.sub(r"\s+", "_", raw).strip("_")
    if raw in {"esenzione_dichiarata", "da_incassare"}:
        return raw
    if raw in {"si", "sì", "yes", "true", "1", "paid", "pagata", "pagato", "saldata", "saldato"}:
        return "pagato"
    if raw in {"no", "false", "0", "non_pagato", "non_pagate", "non_pagata", "da_registrare", "mancante"}:
        return "da_registrare"
    if raw in {"non_previsto", "non_prevista", "non_previste", "escluso", "esclusa"}:
        return "non_previsto"
    if raw in {"parziale", "pagamento_parziale", "acconto"}:
        return "parziale"
    if raw in {"da_emettere", "emettere", "non_emessa", "non_emesso"}:
        return "da_emettere"
    return default


def _payment_amount_value(value: Any) -> float | None:
    if value is None:
        return None
    raw = _text(value)
    if raw == "":
        return None
    cleaned = raw.replace("EUR", "").replace("eur", "").replace("€", "").replace(" ", "").strip()
    if "," in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    try:
        number = float(cleaned)
    except (TypeError, ValueError):
        return None
    return round(number, 2)


def _amount_label(value: float | None) -> str:
    return _euro(value) if value is not None else ""


def _request_cache(name: str) -> dict[str, Any] | None:
    if not has_app_context():
        return None
    try:
        from flask import g

        cache = getattr(g, name, None)
        if not isinstance(cache, dict):
            cache = {}
            setattr(g, name, cache)
        return cache
    except Exception:
        return None


def _current_fascicoli_catalog_paths() -> tuple[Any, Any, Any]:
    fascicoli_db_path: Any = None
    storage_root: Any = None
    structured_db: Any = None
    try:
        from web.services.tenant_paths import tenant_data_path

        fascicoli_db_path = tenant_data_path("FASCICOLI_DB", require_tenant=True)
        storage_root = tenant_data_path("DOCUMENTI_AI_DIR", require_tenant=True)
    except Exception:
        if has_app_context():
            fascicoli_db_path = current_app.config.get("FASCICOLI_DB")
            storage_root = current_app.config.get("DOCUMENTI_AI_DIR")
    try:
        from web.services.storage_runtime import get_request_studio_db

        if fascicoli_db_path:
            structured_db = get_request_studio_db(fascicoli_db_path)
    except Exception:
        structured_db = None
    return fascicoli_db_path, storage_root, structured_db


def _document_id(doc: Any) -> str:
    return _text(getattr(doc, "id", "") or getattr(doc, "document_id", "") or getattr(doc, "documento_id", ""))


def _document_display_name(doc: Any) -> str:
    return _text(
        getattr(doc, "nome_portale", "")
        or getattr(doc, "nome", "")
        or getattr(doc, "nome_originale", "")
        or getattr(doc, "filename", "")
        or getattr(doc, "safe_filename", "")
        or getattr(doc, "original_filename", "")
        or _document_id(doc)
    )


def _document_stable_sha256(doc: Any) -> str:
    return _text(
        getattr(doc, "hash_contenuto_sha256", "")
        or getattr(doc, "hash_sha256", "")
        or getattr(doc, "sha256", "")
    ).casefold()


def _document_identity_keys(doc: Any) -> set[str]:
    keys = {_text(_document_id(doc)).casefold()}
    digest = _document_stable_sha256(doc)
    if digest:
        keys.add(f"sha:{digest}")
    for value in (
        getattr(doc, "nome", ""),
        getattr(doc, "nome_originale", ""),
        getattr(doc, "nome_portale", ""),
        getattr(doc, "filename", ""),
        getattr(doc, "safe_filename", ""),
        getattr(doc, "original_filename", ""),
    ):
        name = Path(_text(value)).name.casefold()
        if name:
            keys.add(f"name:{name}")
    return {key for key in keys if key}


def _server_document_ai_documents_for_fascicolo(fascicolo: Any) -> list[Any]:
    """Documenti già indicizzati sul server, usati solo come fonte del presidio."""

    fid = _text(getattr(fascicolo, "id", ""))
    if not fid or not has_app_context():
        return []
    cache = _request_cache("_react_fascicoli_server_document_ai_docs")
    if cache is not None and fid in cache:
        return list(cache[fid])
    try:
        from web.services.document_intelligence_runtime import (
            build_document_ai_service,
            document_ai_tenant_id,
            document_ai_user_context,
        )

        tenant_id = document_ai_tenant_id()
        service = build_document_ai_service()
        records = service.repository.list_documents(tenant_id, fid, document_ai_user_context())
    except Exception:
        records = []
    seen: set[str] = set()
    for doc in list(getattr(fascicolo, "documenti", []) or []):
        seen.update(_document_identity_keys(doc))
    out: list[Any] = []
    for record in records or []:
        if _text(getattr(record, "status", "")).casefold() != "ready":
            continue
        document_id = _text(getattr(record, "id", ""))
        filename = _text(getattr(record, "original_filename", "") or getattr(record, "safe_filename", "") or document_id)
        if not document_id or not filename:
            continue
        doc = SimpleNamespace(
            id=document_id,
            document_id=document_id,
            documento_id=document_id,
            nome=_text(getattr(record, "safe_filename", "")) or filename,
            nome_originale=filename,
            nome_portale=filename,
            filename=filename,
            safe_filename=_text(getattr(record, "safe_filename", "")) or filename,
            original_filename=filename,
            tipo=TipoDocumento.ALLEGATO,
            classificazione_portale="Document AI server",
            fonte_documento="DOCUMENTI_AI_SERVER",
            hash_sha256=_text(getattr(record, "sha256", "")),
            hash_contenuto_sha256=_text(getattr(record, "sha256", "")),
            dimensione_bytes=int(getattr(record, "size_bytes", 0) or 0),
            data_caricamento="",
            data_documento="",
            percorso="",
            file_type=_text(getattr(record, "file_type", "")),
            mime_type=_text(getattr(record, "mime_type", "")),
            document_ai_status=_text(getattr(record, "status", "")),
            document_ai_record_updated_at=_text(getattr(record, "updated_at", "") or getattr(record, "created_at", "")),
            _iusentra_document_ai_server=True,
        )
        keys = _document_identity_keys(doc)
        if seen.intersection(keys):
            continue
        seen.update(keys)
        out.append(doc)
    if cache is not None:
        cache[fid] = list(out)
    return out


def _economic_analysis_documents_for_fascicolo(fascicolo: Any) -> list[Any]:
    local_documents = list(getattr(fascicolo, "documenti", []) or [])
    server_documents = _server_document_ai_documents_for_fascicolo(fascicolo)
    if not server_documents:
        return local_documents
    seen: set[str] = set()
    out: list[Any] = []
    for doc in [*local_documents, *server_documents]:
        keys = _document_identity_keys(doc)
        if keys and seen.intersection(keys):
            continue
        seen.update(keys)
        out.append(doc)
    return out


def _readable_document_source(value: Any, *, default: str = "Documento indicizzato del fascicolo") -> str:
    source = _text(value)
    if not source:
        return default
    marker = source.casefold()
    source_name = Path(source.replace("\\", "/")).name
    source_stem = Path(source_name).stem.casefold()
    if marker.startswith("sentenza_key:") or ("sentenza" in marker and "|" in marker):
        date_match = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", source)
        if date_match:
            return f"Sentenza del {_date_label(date_match.group(1))}"
        return "Sentenza indicizzata nel fascicolo"
    if re.fullmatch(r"\d{10,}", marker) or re.fullmatch(r"\d{10,}", source_stem):
        return default
    if marker.startswith(("document_id:", "documento_id:", "docai-", "docai_", "doc-", "doc_")):
        return default
    return source


def _document_candidates_for_hints(
    fascicolo: Any,
    matcher: Callable[[str, dict[str, Any]], bool],
    *,
    metadata_matcher: Callable[[dict[str, Any]], bool] | None = None,
    fallback_all: bool = False,
) -> list[Any]:
    documents = list(getattr(fascicolo, "documenti", []) or [])
    if not documents:
        return []
    selected = [
        doc
        for doc in documents
        if (
            metadata_matcher(_document_metadata_for_id(fascicolo, _document_id(doc)))
            if metadata_matcher is not None
            else matcher("", _document_metadata_for_id(fascicolo, _document_id(doc)))
        )
    ]
    if selected:
        return selected
    if fallback_all:
        return documents
    return []


def _document_ai_texts_for_fascicolo(fascicolo: Any, documents: Iterable[Any] | None = None) -> dict[str, str]:
    fid = _text(getattr(fascicolo, "id", ""))
    if not fid:
        return {}
    cache = _request_cache("_react_fascicoli_document_ai_texts")
    all_documents = documents is None
    documents_list = list(getattr(fascicolo, "documenti", []) or []) if all_documents else list(documents or [])
    doc_ids = sorted(_document_id(doc) for doc in documents_list if _document_id(doc))
    cache_key = f"{fid}::__all__" if all_documents else f"{fid}::{'|'.join(doc_ids)}"
    if cache is not None and cache_key in cache:
        return cache[cache_key]
    if not all_documents and cache is not None:
        all_key = f"{fid}::__all__"
        all_cached = cache.get(all_key)
        if isinstance(all_cached, dict):
            wanted = set(doc_ids)
            return {key: value for key, value in all_cached.items() if key in wanted}
    from web.services.archivio_letture_runtime import testi_indice_archivio
    wanted = set(doc_ids)
    result = {key: value for key, value in testi_indice_archivio(fascicolo).items() if key in wanted}
    cleaned = {str(key): str(value) for key, value in (result or {}).items() if str(value or "").strip()}
    if cache is not None:
        cache[cache_key] = cleaned
    return cleaned


def _cache_document_ai_texts_for_fascicolo(
    fascicolo: Any,
    documents: Iterable[Any],
    texts: dict[str, str],
) -> None:
    cache = _request_cache("_react_fascicoli_document_ai_texts")
    if cache is None:
        return
    fid = _text(getattr(fascicolo, "id", ""))
    documents_list = list(documents or [])
    doc_ids = sorted(_document_id(doc) for doc in documents_list if _document_id(doc))
    cleaned = {str(key): str(value) for key, value in (texts or {}).items() if str(value or "").strip()}
    cache[f"{fid}::{'|'.join(doc_ids)}"] = cleaned
    all_key = f"{fid}::__all__"
    all_cached = cache.get(all_key)
    if isinstance(all_cached, dict):
        merged = dict(all_cached)
        merged.update(cleaned)
        cache[all_key] = merged


def _avvia_lettura_archivio_in_sfondo(fascicolo: Any) -> None:
    """Chiede ai motori di leggere quello che manca, fuori dalla richiesta."""
    try:
        from flask import current_app

        from web.services.archivio_letture_runtime import avvia_lettura_in_background
        from web.services.registro_letture_runtime import tenant_corrente

        from flask import g

        avvia_lettura_in_background(
            current_app._get_current_object(),
            _text(getattr(fascicolo, "id", "")),
            paths=dict(getattr(g, "data_paths", {}) or {}),
            tenant_slug=_text(getattr(g, "tenant_context_slug", "")) or tenant_corrente(),
        )
    except Exception:
        return


def _indicizzazione_consentita_qui() -> bool:
    """Se è lecito indicizzare adesso: mai dentro la richiesta dell'avvocato.

    L'indicizzazione e l'OCR sono letture: appartengono ai motori, allo
    scheduler e ai thread di sfondo. Farle dentro una richiesta significa far
    aspettare l'avvocato per un lavoro che il registro delle letture fa una
    volta sola. Fuori da una richiesta HTTP (job, worker, thread di sfondo) la
    stessa funzione continua a lavorare come prima.
    """
    from flask import has_request_context

    try:
        return not has_request_context()
    except Exception:
        return True


def _ensure_economic_document_ai_texts_for_fascicolo(
    fascicolo: Any,
    documents: Iterable[Any],
) -> dict[str, str]:
    """Indicizza in modo mirato i documenti economici non ancora letti da Document AI."""

    fid = _text(getattr(fascicolo, "id", ""))
    documents_list = [doc for doc in list(documents or []) if _document_id(doc)]
    if not fid or not documents_list or not has_app_context():
        return {}
    max_docs = int(os.getenv("IUSENTRA_ECONOMIC_PRESIDIO_MAX_OCR_DOCUMENTS", "6") or 6)
    if max_docs <= 0:
        max_docs = 6
    documents_list = documents_list[:max_docs]
    wanted_ids = {_document_id(doc) for doc in documents_list if _document_id(doc)}
    if not wanted_ids:
        return {}
    try:
        from web.services.document_intelligence_runtime import (
            build_document_ai_service,
            collect_document_ai_sources_for_fascicolo,
            document_ai_tenant_id,
            document_ai_user_context,
        )

        tenant_id = document_ai_tenant_id()
        sources = [
            source
            for source in collect_document_ai_sources_for_fascicolo(fid, tenant_id=tenant_id)
            if _text(getattr(source, "source_id", "")) in wanted_ids
        ]
        if not sources:
            return {}
        if not _indicizzazione_consentita_qui():
            # Nella richiesta si usa solo ciò che è già indicizzato: gli importi
            # mancanti li leggeranno i motori in sfondo, una volta sola.
            _avvia_lettura_archivio_in_sfondo(fascicolo)
            return {}
        from web.services.document_intelligence_runtime import indicizza_e_registra

        service = build_document_ai_service()
        indicizza_e_registra(
            service,
            tenant_id,
            fid,
            sources,
            document_ai_user_context(),
            retry_errors=False,
        )
        fascicoli_db_path, storage_root, structured_db = _current_fascicoli_catalog_paths()
        refreshed = document_ai_texts_for_catalog(
            tenant_ids=_current_tenant_catalog_ids(),
            fascicolo_id=fid,
            documents=documents_list,
            fascicoli_db_path=fascicoli_db_path,
            structured_db=structured_db,
            storage_root=storage_root,
            allow_extracted_files_fallback=True,
        )
    except Exception:
        return {}
    cleaned = {
        str(key): str(value)
        for key, value in (refreshed or {}).items()
        if str(value or "").strip()
    }
    if cleaned:
        _cache_document_ai_texts_for_fascicolo(fascicolo, documents_list, cleaned)
    return cleaned


def _ensure_deadline_document_ai_texts_for_fascicolo(
    fascicolo: Any,
    documents: Iterable[Any],
) -> dict[str, str]:
    """Legge subito solo i documenti con possibili date processuali ancora mancanti."""

    fid = _text(getattr(fascicolo, "id", ""))
    documents_list = [doc for doc in list(documents or []) if _document_id(doc)]
    if not fid or not documents_list:
        return {}
    existing = _document_ai_texts_for_fascicolo(fascicolo, documents=documents_list)
    missing_documents = [
        doc
        for doc in documents_list
        if _document_id(doc) not in existing
    ]
    if not missing_documents or not has_app_context():
        return existing
    selected_documents = _rank_procedural_deadline_documents(fascicolo, missing_documents)
    wanted_ids = {_document_id(doc) for doc in selected_documents if _document_id(doc)}
    wanted_hashes = {
        _text(getattr(doc, "hash_sha256", "") or getattr(doc, "hash_contenuto_sha256", ""))
        for doc in selected_documents
        if _text(getattr(doc, "hash_sha256", "") or getattr(doc, "hash_contenuto_sha256", ""))
    }
    wanted_names = {
        _text(value).casefold()
        for doc in selected_documents
        for value in (
            getattr(doc, "nome", ""),
            getattr(doc, "nome_originale", ""),
            getattr(doc, "nome_portale", ""),
            Path(_text(getattr(doc, "percorso", ""))).name,
        )
        if _text(value)
    }
    if not wanted_ids:
        return existing
    try:
        from web.services.document_intelligence_runtime import (
            build_document_ai_service,
            collect_document_ai_sources_for_fascicolo,
            document_ai_tenant_id,
            document_ai_user_context,
        )

        tenant_id = document_ai_tenant_id()
        sources = [
            source
            for source in collect_document_ai_sources_for_fascicolo(fid, tenant_id=tenant_id)
            if (
                _text(getattr(source, "source_id", "")) in wanted_ids
                or _text(getattr(source, "sha256", "")) in wanted_hashes
                or _text(getattr(source, "filename", "")).casefold() in wanted_names
                or _text(getattr(source, "safe_filename", "")).casefold() in wanted_names
            )
        ]
        if not sources:
            return existing
        if not _indicizzazione_consentita_qui():
            # Nella richiesta si usa solo ciò che è già indicizzato: il resto lo
            # leggono i motori in sfondo e sarà disponibile al giro successivo.
            _avvia_lettura_archivio_in_sfondo(fascicolo)
            return existing
        from web.services.document_intelligence_runtime import indicizza_e_registra

        service = build_document_ai_service()
        indicizza_e_registra(
            service,
            tenant_id,
            fid,
            sources,
            document_ai_user_context(),
            retry_errors=False,
        )
        fascicoli_db_path, storage_root, structured_db = _current_fascicoli_catalog_paths()
        refreshed = document_ai_texts_for_catalog(
            tenant_ids=_current_tenant_catalog_ids(),
            fascicolo_id=fid,
            documents=documents_list,
            fascicoli_db_path=fascicoli_db_path,
            structured_db=structured_db,
            storage_root=storage_root,
            allow_extracted_files_fallback=True,
        )
    except Exception:
        return existing
    cleaned = {
        str(key): str(value)
        for key, value in (refreshed or {}).items()
        if str(value or "").strip()
    }
    if cleaned:
        _cache_document_ai_texts_for_fascicolo(fascicolo, documents_list, cleaned)
        return cleaned
    return existing


def _document_metadata_for_id(fascicolo: Any, document_id: str) -> dict[str, str]:
    wanted = _text(document_id)
    for doc in _economic_analysis_documents_for_fascicolo(fascicolo):
        did = _text(getattr(doc, "id", ""))
        if did != wanted:
            continue
        filename = _document_display_name(doc)
        metadata = {
            "document_id": did,
            "documento_id": did,
            "filename": filename,
            "original_filename": _text(getattr(doc, "nome_originale", "")) or filename,
            "safe_filename": _text(getattr(doc, "nome", "")) or filename,
            "tipo_documento": _enum_value(getattr(doc, "tipo", "")),
            "classification": _text(getattr(doc, "classificazione_portale", "")),
            "sha256": _document_stable_sha256(doc),
            "fascicolo_id": _text(getattr(fascicolo, "id", "")),
            "data_documento": _text(getattr(doc, "data_documento", "")),
            "data_caricamento": _text(getattr(doc, "data_caricamento", "")),
            "data_deposito_portale": _text(getattr(doc, "data_deposito_portale", "")),
            "storage_path": _text(getattr(doc, "percorso", "")),
            "file_type": _text(getattr(doc, "file_type", "")),
            "mime_type": _text(getattr(doc, "mime_type", "")),
            "fonte_documento": _text(getattr(doc, "fonte_documento", "")),
        }
        if getattr(doc, "_iusentra_document_ai_server", False):
            metadata.update(
                {
                    "source_type": "documenti_ai_server",
                    "document_ai_status": _text(getattr(doc, "document_ai_status", "")),
                    "classification": _text(getattr(doc, "classificazione_portale", "Document AI server")),
                }
            )
        return metadata
    return {"document_id": wanted, "documento_id": wanted, "fascicolo_id": _text(getattr(fascicolo, "id", ""))}


def _fascicoli_documents_root() -> Path | None:
    try:
        from web.services.tenant_paths import tenant_data_path

        raw = tenant_data_path("FASCICOLI_DOCS", require_tenant=True)
    except Exception:
        raw = ""
        if has_app_context():
            raw = _text(current_app.config.get("FASCICOLI_DOCS"))
    if not raw:
        return None
    try:
        return Path(raw).resolve()
    except Exception:
        return None


def _resolve_fascicolo_document_path(fascicolo: Any, doc: Any) -> Path | None:
    root = _fascicoli_documents_root()
    raw = _text(getattr(doc, "percorso", ""))
    if not root or not raw:
        return None
    path = Path(raw)
    candidate = path if path.is_absolute() else root / path
    try:
        resolved = candidate.resolve()
    except Exception:
        return None
    try:
        resolved.relative_to(root)
    except ValueError:
        return None
    fid = _text(getattr(fascicolo, "id", ""))
    if fid and fid not in {part for part in resolved.parts}:
        return None
    return resolved


def _extract_native_pdf_text_for_presidio(path: Path) -> str:
    max_pages = int(os.getenv("IUSENTRA_ECONOMIC_PRESIDIO_MAX_PDF_PAGES", "12") or 12)
    if max_pages <= 0:
        max_pages = 12
    try:
        import pdfplumber  # type: ignore

        pages: list[str] = []
        with pdfplumber.open(path) as pdf:
            for page in pdf.pages[:max_pages]:
                pages.append(page.extract_text() or "")
        text = "\n\n".join(part for part in pages if part.strip()).strip()
        if text:
            return text
    except Exception:
        pass
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(path))
        pages = []
        for page in list(reader.pages)[:max_pages]:
            pages.append(page.extract_text() or "")
        return "\n\n".join(part for part in pages if part.strip()).strip()
    except Exception:
        return ""


def _extract_presidio_text_from_physical_document(fascicolo: Any, doc: Any) -> str:
    path = _resolve_fascicolo_document_path(fascicolo, doc)
    if not path or not path.exists() or not path.is_file():
        return ""
    max_bytes = int(os.getenv("IUSENTRA_ECONOMIC_PRESIDIO_MAX_DOCUMENT_BYTES", "8000000") or 8000000)
    try:
        if path.stat().st_size > max_bytes:
            return ""
    except OSError:
        return ""
    suffix = path.suffix.lower().lstrip(".") or Path(_text(getattr(doc, "nome", ""))).suffix.lower().lstrip(".")
    if suffix == "pdf":
        text = _extract_native_pdf_text_for_presidio(path)
    elif suffix in {"txt", "xml", "json", "csv"}:
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            text = ""
    else:
        text = ""
    if len(text) < 40:
        return ""
    return text[:240000]


def _related_duplicate_fascicoli(fascicoli: Iterable[Any], fascicolo: Any) -> list[Any]:
    key = normalise_practice_duplicate_key(fascicolo)
    fid = _text(getattr(fascicolo, "id", ""))
    if not key:
        return []
    return [
        row
        for row in (fascicoli or [])
        if _text(getattr(row, "id", "")) != fid and normalise_practice_duplicate_key(row) == key
    ]


def _analysis_fascicoli_scope(fascicolo: Any, related_fascicoli: Iterable[Any] | None = None) -> list[Any]:
    seen: set[str] = set()
    out: list[Any] = []
    for row in [fascicolo, *(list(related_fascicoli or []))]:
        fid = _text(getattr(row, "id", ""))
        if not fid or fid in seen:
            continue
        seen.add(fid)
        out.append(row)
    return out


def _document_analysis_identity_row(doc: Any, source_id: str) -> dict[str, Any]:
    """Identita' di un documento ai fini dell'analisi: contenuto, non cronologia.

    `data_caricamento` dei documenti indicizzati e' l'`updated_at` del servizio
    Document AI: cambia a ogni reindicizzazione anche quando il PDF e'
    identico. Finche' entrava nell'impronta, il presidio vedeva "nuovo" un
    documento gia' letto e lo rileggeva a ogni giro, per sempre — un core pieno
    e raffiche di lettura da disco ogni quindici minuti. Resta nell'impronta
    solo dove non c'e' un hash del contenuto, perche' li' e' l'unico segnale
    che un file e' stato sostituito.
    """

    sha256 = _text(getattr(doc, "hash_contenuto_sha256", "") or getattr(doc, "hash_sha256", ""))
    server_ai = bool(getattr(doc, "_iusentra_document_ai_server", False))
    return {
        "fascicolo": source_id,
        "id": _document_id(doc),
        "nome": _text(getattr(doc, "nome", "")),
        "nome_originale": _text(getattr(doc, "nome_originale", "")),
        "tipo": _enum_value(getattr(doc, "tipo", "")),
        "sha256": sha256,
        "size": int(getattr(doc, "dimensione_bytes", 0) or 0),
        "loaded": "" if (sha256 or server_ai) else _text(getattr(doc, "data_caricamento", "")),
        "portal": _text(getattr(doc, "id_documento_portale", "")),
        "server_ai": server_ai,
    }


def _economic_archive_fingerprint(fascicolo: Any, related_fascicoli: Iterable[Any] | None = None) -> str:
    """Impronta delle sole prove SQL: nessuna apertura o scansione di documenti."""
    rows = []
    for source in _analysis_fascicoli_scope(fascicolo, related_fascicoli):
        for category in ("importo", "evento"):
            for fact in _fatti_archivio(source, categoria=category, canonico=False):
                if category == "evento" and fact.campo not in {"esenzione_cu_dichiarata", "pagamento_cu_non_verificato", "fondo_spese_da_verificare", "importi_identita_non_verificata"}:
                    continue
                rows.append((_text(getattr(source, "id", "")), fact.id, fact.sha256, fact.campo, fact.valore, fact.verifica, json.dumps(fact.prove, sort_keys=True, ensure_ascii=False)))
    return hashlib.sha256(json.dumps(sorted(rows), ensure_ascii=False).encode("utf-8")).hexdigest()


def _document_analysis_fingerprint(fascicolo: Any, related_fascicoli: Iterable[Any] | None = None) -> str:
    #  Un giro del presidio chiede l'impronta dello stesso fascicolo quattro
    #  volte: per ordinare la coda, per contare i candidati, per decidere se
    #  lavorarlo e per contare quel che resta. I documenti non cambiano nel
    #  frattempo, quindi si calcola una volta sola: su un archivio di qualche
    #  centinaio di fascicoli erano tre passate di hash risparmiate a ogni
    #  quarto d'ora.
    cache_key = ""
    cache = _request_cache("_react_fascicoli_document_analysis_fingerprint")
    if cache is not None:
        fid = _text(getattr(fascicolo, "id", ""))
        if fid:
            correlati = ",".join(
                sorted(_text(getattr(row, "id", "")) for row in (related_fascicoli or []))
            )
            cache_key = f"{fid}|{correlati}"
            if cache_key in cache:
                return cache[cache_key]

    rows: list[dict[str, Any]] = []
    economic_facts = []
    for source in _analysis_fascicoli_scope(fascicolo, related_fascicoli):
        source_id = _text(getattr(source, "id", ""))
        for doc in _economic_analysis_documents_for_fascicolo(source):
            rows.append(_document_analysis_identity_row(doc, source_id))
        for category in ("importo", "evento"):
            for fact in _fatti_archivio(source, categoria=category, canonico=False):
                if category == "evento" and fact.campo not in {"esenzione_cu_dichiarata", "pagamento_cu_non_verificato", "fondo_spese_da_verificare", "importi_identita_non_verificata"}:
                    continue
                economic_facts.append((source_id, fact.id, fact.sha256, fact.campo, fact.valore, fact.verifica, json.dumps(fact.prove, sort_keys=True, ensure_ascii=False)))
    payload = json.dumps(
        {
            "analysis_version": ECONOMIC_DOCUMENT_ANALYSIS_VERSION,
            "documents": sorted(rows, key=lambda item: (item["fascicolo"], item["id"], item["nome"])),
            "economic_facts": sorted(economic_facts),
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    fingerprint = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    if cache is not None and cache_key:
        cache[cache_key] = fingerprint
    return fingerprint


def _document_analysis_unresolved_reason(marker: dict[str, Any], unresolved_kinds: list[str]) -> str:
    if "contributo_unificato" in unresolved_kinds:
        return (
            "Presidio documentale eseguito: nei documenti del fascicolo e nei documenti indicizzati in archivio centrale "
            "non risulta una ricevuta, un'autocertificazione di esenzione o un invito al pagamento "
            "del contributo unificato leggibile."
        )
    return _text(
        marker.get("reason"),
        "Presidio documentale eseguito: alcuni dati non risultano dai documenti del fascicolo o dai documenti indicizzati in archivio centrale.",
    )


def _document_analysis_state(
    fascicolo: Any,
    related_fascicoli: Iterable[Any] | None = None,
    *,
    automatic: bool = False,
) -> dict[str, Any]:
    payments = getattr(fascicolo, "pagamenti", {}) if fascicolo is not None else {}
    marker = dict((payments or {}).get("_presidio_documentale") or {}) if isinstance(payments, dict) else {}
    fingerprint = _document_analysis_fingerprint(fascicolo, related_fascicoli)
    cached_fingerprint = _text(marker.get("fingerprint") or marker.get("documentFingerprint"))
    marker_status = _text(marker.get("status") or marker.get("stato")).casefold()
    related_count = len(_analysis_fascicoli_scope(fascicolo, related_fascicoli)) - 1
    unresolved_kinds = sorted(_presidio_documentale_unresolved_kinds(marker))
    if marker_status == "stale":
        status = "da_rianalizzare"
        label = "Da rianalizzare"
        reason = _text(marker.get("reason"), "Sono entrati nuovi documenti o è cambiato il fascicolo.")
    elif cached_fingerprint and cached_fingerprint == fingerprint and unresolved_kinds:
        status = "aggiornato_con_rilievi"
        label = "Documenti controllati"
        reason = _document_analysis_unresolved_reason(marker, unresolved_kinds)
    elif cached_fingerprint and cached_fingerprint == fingerprint:
        status = "aggiornato"
        label = "Aggiornato"
        reason = _text(marker.get("reason"), "Analisi allineata ai documenti presenti.")
    elif automatic:
        status = "aggiornato_provvisorio"
        label = "Aggiornato in lettura"
        reason = "Evidenze lette dai documenti per questa vista; consolidare dopo la riconciliazione dei dati."
    else:
        status = "da_analizzare"
        label = "Da analizzare"
        reason = "Nessuna impronta di analisi consolidata sui documenti del fascicolo e sui documenti indicizzati in archivio centrale."
    return {
        "status": status,
        "statusLabel": label,
        "tone": "warning" if status in {"da_rianalizzare", "da_analizzare", "aggiornato_con_rilievi"} else "success",
        "reason": reason,
        "fingerprint": fingerprint,
        "lastAnalyzedAt": _text(marker.get("updated_at") or marker.get("updatedAt") or marker.get("lastAnalyzedAt")),
        "relatedDuplicateFascicoli": related_count,
        "unresolvedKinds": unresolved_kinds,
    }


def _document_analysis_marker_state(
    fascicolo: Any,
    related_fascicoli: Iterable[Any] | None = None,
) -> dict[str, Any]:
    payments = getattr(fascicolo, "pagamenti", {}) if fascicolo is not None else {}
    marker = dict((payments or {}).get("_presidio_documentale") or {}) if isinstance(payments, dict) else {}
    cached_fingerprint = _text(marker.get("fingerprint") or marker.get("documentFingerprint"))
    related_count = len(list(related_fascicoli or []))
    # Il confronto usa esclusivamente i fatti SQL già letti. Non apre fonti.
    archive_fingerprint = _economic_archive_fingerprint(fascicolo, related_fascicoli)
    if marker and _text(marker.get("economicFactsFingerprint")) != archive_fingerprint:
        marker["status"] = "stale"
        marker["reason"] = "Nuove prove economiche salvate: consolidamento da aggiornare."
    state = presidio_marker_state(marker, cached_fingerprint, related_count=related_count)
    state["fingerprint"] = f"{cached_fingerprint}:{archive_fingerprint}"
    return state


def _presidio_documentale_marker_is_current(
    fascicolo: Any,
    payments: Any | None = None,
    related_fascicoli: Iterable[Any] | None = None,
) -> bool:
    if payments is None:
        payments = getattr(fascicolo, "pagamenti", {}) if fascicolo is not None else {}
    if not isinstance(payments, dict):
        return False
    marker = payments.get("_presidio_documentale")
    return presidio_marker_is_current(marker if isinstance(marker, dict) else {}, _document_analysis_fingerprint(fascicolo, related_fascicoli))


def _presidio_documentale_marker(payments: Any) -> dict[str, Any]:
    if not isinstance(payments, dict):
        return {}
    marker = payments.get("_presidio_documentale")
    return dict(marker) if isinstance(marker, dict) else {}


def _presidio_documentale_unresolved_kinds(marker: Any) -> set[str]:
    if not isinstance(marker, dict):
        return set()
    raw = marker.get("unresolvedKinds") or marker.get("unresolved_kinds") or marker.get("da_verificare") or []
    values: list[Any]
    if isinstance(raw, str):
        values = [item.strip() for item in re.split(r"[,;\s]+", raw) if item.strip()]
    elif isinstance(raw, (list, tuple, set)):
        values = list(raw)
    else:
        values = []
    return {
        kind
        for kind in (_normalise_payment_kind(value) for value in values)
        if kind in PAYMENT_KINDS
    }


def _presidio_documentale_has_unresolved_kind(marker: Any, kind: str) -> bool:
    normalized_kind = _normalise_payment_kind(kind)
    return bool(normalized_kind and normalized_kind in _presidio_documentale_unresolved_kinds(marker))


def _presidio_documentale_metadata_rows(fascicolo: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for doc in _economic_analysis_documents_for_fascicolo(fascicolo):
        document_id = _document_id(doc)
        if document_id:
            rows.append(_document_metadata_for_id(fascicolo, document_id))
    return rows


def _build_presidio_documentale_marker(
    fascicolo: Any,
    *,
    actor: str,
    automatic_sources: dict[str, dict[str, Any]] | None = None,
    status: str = "aggiornato",
    reason: str = "Analisi documentale completata e salvata nel fascicolo.",
    previous_marker: dict[str, Any] | None = None,
    read_documents: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    marker = build_presidio_documentale_marker(
        fingerprint=_document_analysis_fingerprint(fascicolo),
        actor=actor,
        document_count=len(_economic_analysis_documents_for_fascicolo(fascicolo)),
        metadata_rows=_presidio_documentale_metadata_rows(fascicolo),
        automatic_sources=automatic_sources,
        read_documents=list((read_documents or {}).values()),
        readable_source=_readable_document_source,
        normalise_kind=_normalise_payment_kind,
        normalise_status=lambda value: _normalise_payment_status(value, default=""),
        status=status,
        reason=reason,
    )
    marker["analysisVersion"] = ECONOMIC_DOCUMENT_ANALYSIS_VERSION
    marker["economicFactsFingerprint"] = _economic_archive_fingerprint(fascicolo)
    #  L'inventario delle letture viaggia con il marcatore: e' quello che
    #  permette al giro successivo di fermarsi invece di riaprire gli stessi
    #  documenti. Contiene identita' e provenienza della lettura, mai il testo.
    read_inventory = presidio_merge_read_inventory(
        previous_marker,
        list((read_documents or {}).values()),
        analysis_version=ECONOMIC_DOCUMENT_ANALYSIS_VERSION,
        known_document_ids=_presidio_documenti_correnti(fascicolo).keys(),
    )
    marker[PRESIDIO_READ_DOCUMENTS_KEY] = read_inventory
    marker[PRESIDIO_READ_DOCUMENTS_VERSION_KEY] = ECONOMIC_DOCUMENT_ANALYSIS_VERSION
    marker["readDocumentCount"] = len(read_inventory)
    marker["readDocumentsFingerprint"] = hashlib.sha256(
        json.dumps(read_inventory, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return marker


def _presidio_documenti_correnti(
    fascicolo: Any,
    related_fascicoli: Iterable[Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Documenti attuali del fascicolo, ridotti alla sola identita' di contenuto."""

    out: dict[str, dict[str, Any]] = {}
    for source in _analysis_fascicoli_scope(fascicolo, related_fascicoli):
        source_id = _text(getattr(source, "id", ""))
        for doc in _economic_analysis_documents_for_fascicolo(source):
            riga = _document_analysis_identity_row(doc, source_id)
            if riga["id"]:
                out[riga["id"]] = riga
    return out


def _presidio_documenti_da_leggere(
    fascicolo: Any,
    marker: dict[str, Any] | None,
    related_fascicoli: Iterable[Any] | None = None,
) -> list[str]:
    """Documenti nuovi o cambiati dall'ultima lettura registrata."""

    return presidio_unread_document_ids(
        _presidio_documenti_correnti(fascicolo, related_fascicoli).values(),
        marker if isinstance(marker, dict) else {},
        analysis_version=ECONOMIC_DOCUMENT_ANALYSIS_VERSION,
    )


def _registro_letture_fascicolo(fascicolo: Any, lettore: str) -> dict[str, Any]:
    """Registro delle letture per un lettore: impronta dell'inventario e stato «invariato»."""
    try:
        from pct.registro_letture import impronta_inventario
        from web.services.registro_letture_runtime import inventario_fascicolo, registro_corrente, tenant_corrente

        registro = registro_corrente()
        tenant = tenant_corrente()
        oggetti = inventario_fascicolo(fascicolo, con_pec=False)
        impronta = impronta_inventario(oggetti)
        fid = _text(getattr(fascicolo, "id", ""))
        return {
            "registro": registro, "tenant": tenant, "fascicolo_id": fid, "lettore": lettore, "oggetti": oggetti,
            "impronta": impronta, "invariato": registro.fascicolo_invariato(tenant, fid, lettore, impronta),
        }
    except Exception:
        return {"invariato": False}


def _segna_registro_letture_fascicolo(registro: dict[str, Any], *, esito: dict[str, Any] | None = None, letti: Iterable[str] | None = None) -> None:
    """Segna il fascicolo letto per il lettore del registro (e i singoli documenti, se indicati)."""
    repo = registro.get("registro")
    if repo is None:
        return
    try:
        tenant = str(registro.get("tenant") or "")
        fid = str(registro.get("fascicolo_id") or "")
        lettore = str(registro.get("lettore") or "")
        oggetti = list(registro.get("oggetti") or [])
        if letti is not None:
            ids = {str(v) for v in letti}
            repo.segna_letti(tenant, fid, [o for o in oggetti if o.oggetto_id in ids], lettore)
        repo.segna_fascicolo(tenant, fid, lettore, impronta=str(registro.get("impronta") or ""), oggetti_totali=len(oggetti), oggetti_letti=len(oggetti) if letti is None else len({str(v) for v in letti}), esito=esito)
    except Exception as exc:
        _logging.getLogger(__name__).debug("Registro letture non aggiornato (%s): %s", registro.get("lettore"), exc)


_ECONOMIC_AUTO_SOURCES_CACHE: OrderedDict[str, tuple[float, dict[str, dict[str, Any]]]] = OrderedDict()


def _economic_auto_cache_limits() -> tuple[int, float, float]:
    def _read_int(name: str, default: int) -> int:
        try:
            return int(str(os.getenv(name, default)).strip() or default)
        except Exception:
            return default

    max_entries = max(0, _read_int("IUSENTRA_ECONOMIC_AUTO_CACHE_MAX", 1024))
    ttl_seconds = max(0, _read_int("IUSENTRA_ECONOMIC_AUTO_CACHE_TTL_SECONDS", 1800))
    empty_ttl_seconds = max(0, _read_int("IUSENTRA_ECONOMIC_AUTO_CACHE_EMPTY_TTL_SECONDS", 180))
    return max_entries, float(ttl_seconds), float(empty_ttl_seconds)


def _economic_auto_cache_scope() -> str:
    tenant_id = _current_tenant_id()
    if tenant_id:
        return tenant_id
    if has_app_context():
        for key in ("FASCICOLI_DB", "CLIENTI_DB", "DATA_ROOT"):
            value = current_app.config.get(key)
            if value:
                return _text(value)
    return "default"


def _clone_automatic_sources(value: dict[str, dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    if not isinstance(value, dict):
        return {}
    return {
        _text(kind): dict(source)
        for kind, source in value.items()
        if _text(kind) and isinstance(source, dict)
    }


def _economic_auto_cache_get(cache_key: str) -> dict[str, dict[str, Any]] | None:
    if not cache_key:
        return None
    max_entries, ttl_seconds, empty_ttl_seconds = _economic_auto_cache_limits()
    if max_entries <= 0:
        return None
    cached = _ECONOMIC_AUTO_SOURCES_CACHE.get(cache_key)
    if not cached:
        return None
    cached_at, value = cached
    now = time.monotonic()
    effective_ttl = ttl_seconds if value else empty_ttl_seconds
    if effective_ttl and now - cached_at > effective_ttl:
        _ECONOMIC_AUTO_SOURCES_CACHE.pop(cache_key, None)
        return None
    _ECONOMIC_AUTO_SOURCES_CACHE.move_to_end(cache_key)
    return _clone_automatic_sources(value)


def _economic_auto_cache_set(cache_key: str, value: dict[str, dict[str, Any]]) -> None:
    if not cache_key:
        return
    max_entries, _ttl_seconds, _empty_ttl_seconds = _economic_auto_cache_limits()
    if max_entries <= 0:
        return
    _ECONOMIC_AUTO_SOURCES_CACHE[cache_key] = (time.monotonic(), _clone_automatic_sources(value))
    _ECONOMIC_AUTO_SOURCES_CACHE.move_to_end(cache_key)
    while len(_ECONOMIC_AUTO_SOURCES_CACHE) > max_entries:
        _ECONOMIC_AUTO_SOURCES_CACHE.popitem(last=False)


def _clear_economic_auto_sources_cache_for_tests() -> None:
    _ECONOMIC_AUTO_SOURCES_CACHE.clear()


def _economic_auto_cache_key(
    fascicolo: Any,
    payments: Any,
    related_fascicoli: Iterable[Any] | None = None,
) -> str:
    payment_snapshot: dict[str, Any] = {}
    for kind in PAYMENT_KINDS:
        raw = _payment_source_for_kind(payments, kind)
        if raw:
            payment_snapshot[kind] = raw
    payload = {
        "scope": _economic_auto_cache_scope(),
        "fascicoloId": _text(getattr(fascicolo, "id", "")),
        "numero": _text(getattr(fascicolo, "numero", "")),
        "numeroRg": _text(getattr(fascicolo, "numero_rg", "")),
        "annoRg": _text(getattr(fascicolo, "anno_rg", "")),
        "cliente": _text(getattr(fascicolo, "nome_cliente", "")),
        "documentsFingerprint": _document_analysis_fingerprint(fascicolo, related_fascicoli),
        "payments": payment_snapshot,
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _document_evidence_probe(text: str, metadata: dict[str, Any], *, limit: int = 40000) -> str:
    label = " ".join(
        _text(metadata.get(key))
        for key in ("filename", "original_filename", "safe_filename", "tipo_documento", "classification")
    )
    return f"{label} {str(text or '')[:limit]}".casefold()


def _document_metadata_probe(metadata: dict[str, Any]) -> str:
    return _document_evidence_probe("", metadata, limit=0)


def _document_metadata_is_xml_document(metadata: dict[str, Any]) -> bool:
    probe = " ".join(
        _text(metadata.get(key))
        for key in (
            "filename",
            "original_filename",
            "safe_filename",
            "storage_path",
            "file_type",
            "mime_type",
        )
    ).casefold()
    return bool(
        re.search(r"(^|[\\/])rt_[^\\/]+\.xml\b", probe, flags=re.IGNORECASE)
        or re.search(r"\.xml(?:$|[\s?#])", probe, flags=re.IGNORECASE)
        or "application/xml" in probe
    )


def _document_text_has_pagopa_rt_xml(text: str) -> bool:
    return is_pagopa_rt_xml(text)


def _document_metadata_may_contain_contributo_unificato(metadata: dict[str, Any]) -> bool:
    probe = _document_metadata_probe(metadata)
    if _document_metadata_is_xml_document(metadata):
        return True
    return any(
        token in probe
        for token in (
            "contributo",
            "contrib",
            "0702100ts",
            "rt_",
            "c.u.",
            " cu ",
            "esenzione cu",
            "esenzione contributo",
            "esenzione dal pagamento",
            "autocert",
            "dichiarazione sostitutiva",
            "reddito",
            "reddituale",
            "situazione reddituale",
            "isee",
            "iscrizione a ruolo",
            "spese di giustizia",
            "dpr 115",
            "d.p.r. 115",
            "art. 9",
            "art. 76",
            "pagopa",
            "pago pa",
            "iuv",
            "ricevuta",
            "ricevuta telematica",
            "pagamento",
            "versamento",
            "importototalepagato",
            "singoloimportopagato",
            "datispecificiriscossione",
            "f23",
            "f24",
        )
    )


def _document_metadata_may_contain_sentenza_economica(metadata: dict[str, Any]) -> bool:
    return "sentenza" in _document_metadata_probe(metadata)


def _document_candidate_datetime(doc: Any, metadata: dict[str, Any] | None = None) -> datetime | None:
    for value in (
        getattr(doc, "data_documento", ""),
        getattr(doc, "data_deposito_portale", ""),
        getattr(doc, "data_caricamento", ""),
    ):
        parsed = _parse_datetime(value)
        if parsed:
            return parsed
    probe = " ".join(
        _text(value)
        for value in (
            (metadata or {}).get("filename"),
            (metadata or {}).get("original_filename"),
            getattr(doc, "nome_originale", ""),
            getattr(doc, "nome", ""),
            getattr(doc, "percorso", ""),
        )
    )
    match = re.search(r"\b(20\d{2})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})", probe)
    if match:
        try:
            return datetime(
                int(match.group(1)),
                int(match.group(2)),
                int(match.group(3)),
                int(match.group(4)),
                int(match.group(5)),
                int(match.group(6)),
            )
        except ValueError:
            return None
    return None


def _rank_sentenza_economica_documents(fascicolo: Any, documents: Iterable[Any]) -> list[Any]:
    max_docs = int(os.getenv("IUSENTRA_ECONOMIC_PRESIDIO_MAX_SENTENZA_DOCUMENTS", "4") or 4)
    if max_docs <= 0:
        max_docs = 4

    ranked: list[tuple[tuple[int, int, int, int, str], Any]] = []
    for index, doc in enumerate(documents or []):
        document_id = _document_id(doc)
        metadata = _document_metadata_for_id(fascicolo, document_id)
        probe = _document_metadata_probe(metadata)
        score = 100
        if "sentenza" in probe:
            score -= 60
        if _text(metadata.get("tipo_documento")).casefold() == "sentenza":
            score -= 20
        if "provvedimento" in probe:
            score -= 15
        if "definitiv" in probe or "p.q.m" in probe or "p. q. m" in probe:
            score -= 10
        if bool(getattr(doc, "ocr_estratto", False)):
            score -= 8
        filename = _text(metadata.get("filename") or metadata.get("safe_filename"))
        if filename.casefold().startswith("atto_") and "sentenza" not in probe:
            score += 25
        try:
            size = int(getattr(doc, "dimensione_bytes", 0) or 0)
        except Exception:
            size = 0
        if size > 8_000_000:
            score += 40
        dated = _document_candidate_datetime(doc, metadata)
        timestamp = int(dated.timestamp()) if dated else 0
        ranked.append(((score, -timestamp, size, index, filename.casefold()), doc))
    ranked.sort(key=lambda item: item[0])
    return [doc for _, doc in ranked[:max_docs]]


def _document_metadata_may_contain_procedural_deadline(metadata: dict[str, Any]) -> bool:
    probe = _document_metadata_probe(metadata)
    return any(
        token in probe
        for token in (
            "udienza",
            "termine",
            "scadenza",
            "fissazione",
            "decreto",
            "ordinanza",
            "provvedimento",
            "verbale",
            "comunicazione",
            "biglietto",
            "avviso",
            "rinvio",
            "trattazione",
            "comparizione",
            "calendario",
            "discussione",
            "convocazione",
            "citazione",
            "note scritte",
            "127-ter",
            "171-bis",
        )
    )


def _rank_procedural_deadline_documents(fascicolo: Any, documents: Iterable[Any]) -> list[Any]:
    max_docs = int(os.getenv("IUSENTRA_DEADLINE_PRESIDIO_MAX_OCR_DOCUMENTS", "4") or 4)
    if max_docs <= 0:
        max_docs = 4
    ranked: list[tuple[tuple[int, int, int, str], Any]] = []
    for index, doc in enumerate(documents or []):
        metadata = _document_metadata_for_id(fascicolo, _document_id(doc))
        probe = _document_metadata_probe(metadata)
        score = 100
        if "decreto" in probe or "ordinanza" in probe:
            score -= 60
        if "fissazione" in probe or "udienza" in probe or "termine" in probe:
            score -= 30
        if "verbale" in probe or "provvedimento" in probe or "comunicazione" in probe:
            score -= 15
        try:
            size = int(getattr(doc, "dimensione_bytes", 0) or 0)
        except (TypeError, ValueError):
            size = 0
        if size > 8_000_000:
            score += 30
        dated = _document_candidate_datetime(doc, metadata)
        timestamp = int(dated.timestamp()) if dated else 0
        filename = _text(metadata.get("filename") or metadata.get("safe_filename")).casefold()
        ranked.append(((score, -timestamp, index, filename), doc))
    ranked.sort(key=lambda item: item[0])
    return [doc for _, doc in ranked[:max_docs]]


def _document_may_contain_contributo_unificato(text: str, metadata: dict[str, Any]) -> bool:
    probe = _document_evidence_probe(text, metadata)
    if is_pagopa_rt_contributo_xml(text):
        return True
    if _document_text_has_pagopa_rt_xml(text):
        return any(
            token in probe
            for token in (
                "contribut",
                "contrib",
                "0702100ts",
                "ministero della giustizia",
                "spese di giustizia",
            )
        )
    return any(
        token in probe
        for token in (
            "contributo unificat",
            "contrib",
            "0702100ts",
            "c.u.",
            " c u ",
            " cu ",
            "esenzione cu",
            "esenzione contributo",
            "esenzione dal pagamento",
            "autocert",
            "dichiarazione sostitutiva",
            "reddito",
            "reddituale",
            "situazione reddituale",
            "isee",
            "iscrizione a ruolo",
            "spese di giustizia",
            "dpr 115",
            "d.p.r. 115",
            "art. 9",
            "art. 76",
            "pagopa",
            "pago pa",
            "iuv",
            "ricevuta pagamento",
            "ricevuta telematica",
            "avviso pagamento",
            "esito pagamento",
            "pagamento cu",
            "pagamento c.u",
            "importototalepagato",
            "singoloimportopagato",
            "datispecificiriscossione",
            "f23",
            "f24",
        )
    )


def _document_may_contain_sentenza_economica(text: str, metadata: dict[str, Any]) -> bool:
    probe = _document_evidence_probe(text, metadata)
    has_sentence = any(
        token in probe
        for token in (
            "sentenza",
            "provvedimento",
            "definitivamente pronunciando",
            "in nome del popolo italiano",
            "p.q.m",
            "p. q. m",
        )
    )
    if not has_sentence:
        return False
    return any(
        token in probe
        for token in (
            "liquid",
            "spese",
            "esbors",
            "compens",
            "onorari",
            "rifusione",
            "€",
            "eur",
            "euro",
        )
    )


def _document_may_contain_procedural_deadline(text: str, metadata: dict[str, Any]) -> bool:
    probe = _document_evidence_probe(text, metadata)
    return any(
        token in probe
        for token in (
            "udienza",
            "termine",
            "scadenza",
            "comparizione",
            "trattazione",
            "note scritte",
            "memorie",
            "opposizione",
            "deposito",
            "171-bis",
            "171 bis",
            "127-ter",
            "127 ter",
        )
    )


def _payment_date_from_document_text(text: str) -> str:
    compact = _text(text)
    for pattern in (
        r"<(?:[^>:]+:)?(?:dataEsitoSingoloPagamento|dataOraMessaggioRicevuta|dataPagamento)[^>]*>\s*(\d{4}-\d{2}-\d{2})",
        r"\bData(?:\s+(?:esito|pagamento|ricevuta))?\s*:\s*(\d{1,2}/\d{1,2}/\d{4})",
        r"\bData/ora\s+Messaggio\s+Ricevuta\s*:\s*(\d{1,2}/\d{1,2}/\d{4})",
    ):
        match = re.search(pattern, compact, flags=re.IGNORECASE)
        if not match:
            continue
        parsed = _parse_date(match.group(1))
        if parsed:
            return parsed.isoformat()
    return ""


def _payment_date_from_document_metadata(metadata: dict[str, Any]) -> str:
    for key in ("data_documento", "data_deposito_portale", "data_caricamento"):
        parsed = _parse_date(_text(metadata.get(key)))
        if parsed:
            return parsed.isoformat()
    return ""


def _raw_payment_is_manual(raw: dict[str, Any]) -> bool:
    if not raw:
        return False
    if _payment_source_is_empty_placeholder(raw):
        return False
    automatic_markers = ("import", "automatic", "automatico", "document ai", "lex", "fascicolo", "scheduler", "iusentra", "archivio delle letture")
    history = raw.get("history") or raw.get("storico")
    if isinstance(history, list):
        for entry in history:
            if not isinstance(entry, dict):
                return True
            evidence = " ".join(
                _text(entry.get(key)).casefold()
                for key in ("by", "updated_by", "origine", "origin", "note")
                if _text(entry.get(key))
            )
            if not evidence or not any(marker in evidence for marker in automatic_markers):
                return True
    updated_by = _text(raw.get("updated_by") or raw.get("updatedBy")).casefold()
    origin = _text(raw.get("origine") or raw.get("origin")).casefold()
    if updated_by and not any(marker in updated_by for marker in automatic_markers):
        return True
    if origin and not any(marker in origin for marker in automatic_markers):
        return True
    return False


def _payment_source_is_empty_placeholder(raw: dict[str, Any]) -> bool:
    if not raw:
        return True
    status = _normalise_payment_status(raw.get("status") or raw.get("stato"), default="")
    amount = _payment_amount_value(raw.get("importo") if "importo" in raw else raw.get("amount"))
    if amount is None and status in {"", "non_previsto", "da_registrare", "da_emettere", "parziale"}:
        return True
    if amount is not None and abs(float(amount)) <= 0.01 and status in {"", "da_registrare", "da_emettere", "parziale"}:
        return True
    if amount is not None and abs(float(amount)) <= 0.01 and status == "non_previsto":
        # Lo zero storico senza decisione è un segnaposto, non una rinuncia.
        return raw.get("previsto") is not False and not any(
            raw.get(field) for field in ("updated_by", "updatedBy", "history", "storico", "note", "origine", "origin")
        )
    return False


def _payment_source_evidence_text(raw: dict[str, Any]) -> str:
    if not raw:
        return ""
    return " ".join(
        _text(raw.get(field))
        for field in (
            "documento_fonte",
            "documentoFonte",
            "source",
            "fonte",
            "note",
            "label",
            "natura",
            "origine",
            "origin",
        )
        if _text(raw.get(field))
    )


def _payment_source_document_label(raw: dict[str, Any]) -> str:
    if not raw:
        return ""
    return _text(
        raw.get("documento_fonte")
        or raw.get("documentoFonte")
        or raw.get("source")
        or raw.get("fonte")
        or raw.get("label")
    )


def _merge_auto_payment_source(
    raw: dict[str, Any],
    automatic: dict[str, Any],
    *,
    kind: str,
    replace_automatic: bool = False,
) -> dict[str, Any]:
    if _raw_payment_is_manual(raw):
        return raw
    merged = dict(raw)
    raw_placeholder = _payment_source_is_empty_placeholder(raw)
    status = _normalise_payment_status(raw.get("status") or raw.get("stato"), default="")
    auto_status = _normalise_payment_status(automatic.get("status") or automatic.get("stato"), default="")
    raw_amount = _payment_amount_value(raw.get("importo") if "importo" in raw else raw.get("amount"))
    auto_amount = _payment_amount_value(automatic.get("importo") if "importo" in automatic else automatic.get("amount"))
    preserve_recorded = status in {"pagato", "parziale"} or (
        not raw_placeholder and raw_amount is not None and auto_amount != raw_amount
    )
    if preserve_recorded:
        issues = list(automatic.get("verificheMancanti") or [])
        if auto_amount is not None and raw_amount is not None and abs(auto_amount - raw_amount) > 0.01:
            issues.append(f"Importo registrato {_amount_label(raw_amount)} diverso dalla nuova fonte {_amount_label(auto_amount)}: registrazione conservata.")
        if status in {"pagato", "parziale"} and auto_status != status:
            issues.append("Stato di pagamento registrato conservato; la nuova verifica della fonte non modifica l’incasso.")
        for field in ("fontiVerifica", "importiLetti"):
            if field in automatic:
                merged[field] = automatic[field]
        if issues or "verificheMancanti" in automatic or "verificheMancanti" in raw:
            merged["verificheMancanti"] = list(dict.fromkeys(issues))
        if issues or "richiedeConferma" in automatic or "richiedeConferma" in raw:
            merged["richiedeConferma"] = bool(issues or automatic.get("richiedeConferma"))
        return merged
    for field in ("fontiVerifica", "verificheMancanti", "richiedeConferma", "importiLetti"):
        if field in automatic:
            merged[field] = automatic[field]
    if replace_automatic:
        if auto_status:
            merged["status"] = auto_status
            merged["pagato"] = auto_status == "pagato"
            merged["previsto"] = auto_status != "non_previsto"
        if "importo" in automatic or "amount" in automatic or auto_status == "non_previsto":
            merged["importo"] = auto_amount
        for field in (
            "label",
            "natura",
            "valuta",
            "data_pagamento",
            "note",
            "documento_fonte",
            "origine",
        ):
            if field in automatic and automatic.get(field) is not None:
                merged[field] = automatic.get(field)
        return merged
    should_override_status = (
        not status
        or status in {"non_previsto", "da_registrare", "da_emettere"}
        or (kind == "contributo_unificato" and auto_status == "pagato" and status != "pagato")
    )
    if should_override_status and auto_status:
        merged["status"] = auto_status
        merged["pagato"] = auto_status == "pagato"
        merged["previsto"] = auto_status != "non_previsto"
    if auto_amount is not None and (raw_amount is None or abs(float(raw_amount)) <= 0.01):
        merged["importo"] = auto_amount
    elif raw_placeholder and raw_amount is not None and abs(float(raw_amount)) <= 0.01 and kind == "contributo_unificato":
        merged["importo"] = None
    for field in (
        "label",
        "natura",
        "valuta",
        "data_pagamento",
        "note",
        "documento_fonte",
        "origine",
    ):
        value = automatic.get(field)
        if value not in {None, ""} and (raw_placeholder or merged.get(field) in {None, ""}):
            merged[field] = value
    return merged


def _payment_source_needs_automatic_value(payments: Any, kind: str) -> bool:
    raw = _payment_source_for_kind(payments, kind)
    if raw and not _payment_source_is_empty_placeholder(raw) and _raw_payment_is_manual(raw):
        return False
    status = _normalise_payment_status(raw.get("status") or raw.get("stato"), default="")
    if status == "non_previsto" and raw.get("previsto") is False:
        return False
    amount = _payment_amount_value(raw.get("importo") if "importo" in raw else raw.get("amount"))
    if amount is None:
        return True
    if abs(float(amount)) <= 0.01 and status in {"", "non_previsto", "da_registrare", "da_emettere", "parziale"}:
        return True
    return False


# Le voci economiche del presidio e i campi dell'archivio che le alimentano.
_IMPORTO_ARCHIVIO_PER_VOCE: dict[str, tuple[str, str]] = {
    "contributo_unificato": ("contributo_unificato", "Contributo unificato"),
    "liquidazione_giudice": ("liquidazione_giudice", "Liquidazione del giudice"),
    "spese_esborsi": ("spese_esborsi", "Spese/esborsi"),
    "fondo_spese": ("fondo_spese", "Fondo spese"),
}


def _nome_oggetto_archivio(fascicolo: Any, oggetto_id: str) -> str:
    """Il nome del documento da cui viene un fatto, anche se non e' fra i locali.

    Un documento importato vive a volte solo sul server (Document AI) e non fra
    i documenti del fascicolo: cercarlo solo li' lascia l'avvocato senza sapere
    da quale atto arriva il dato. L'inventario del registro conosce il nome di
    ogni oggetto letto, quindi si chiede a lui quando la ricerca locale non
    trova nulla.
    """
    identificativo = _text(oggetto_id)
    if not identificativo:
        return ""
    locale = next(
        (_text(getattr(doc, "nome", "")) for doc in getattr(fascicolo, "documenti", []) or []
         if _text(getattr(doc, "id", "")) == identificativo),
        "",
    )
    if locale:
        return locale
    from web.services.archivio_fatti_precaricati import nome_documento_precaricato
    precaricato = nome_documento_precaricato(_text(getattr(fascicolo, "id", "")), identificativo)
    if precaricato is not None:
        return precaricato
    try:
        from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

        oggetto = registro_corrente().oggetto(
            tenant_corrente(), _text(getattr(fascicolo, "id", "")), "documento", identificativo,
        )
    except Exception:
        return ""
    return _text(getattr(oggetto, "nome", "")) if oggetto else ""


def _importi_dall_archivio(fascicolo: Any, payments: Any) -> dict[str, dict[str, Any]]:
    """Le voci economiche che l'archivio ha già letto e collaudato, pronte per il presidio.

    Il presidio economico apriva i PDF dal disco a ogni richiesta per ricavare
    contributo unificato, compenso liquidato e spese. Gli stessi importi sono
    letti una volta sola dai due motori e collaudati (`categoria` «importo»):
    qui si consultano, con la loro prova e la norma che li governa.
    """
    try:
        from pct.archivio_letture.presidi import importi_letti
    except Exception:
        return {}
    from pct.archivio_letture.pertinenza_documentale import precedenti_del_fascicolo

    # Gli importi di una sentenza di un'altra causa (precedente prodotto) non sono conti di questo fascicolo.
    precedenti = precedenti_del_fascicolo(
        fascicolo, _fatti_archivio(fascicolo, categoria="evento", campo="natura_documentale", canonico=False))
    fatti_importo = [f for f in _fatti_archivio(fascicolo, categoria="importo") if f.oggetto_id not in precedenti]
    letti = importi_letti(fatti_importo)
    esito: dict[str, dict[str, Any]] = {}
    from pct.archivio_letture.presidio_economico import contributo_verificato
    # Una voce economica unica mantiene tutte le ricevute/prove originarie:
    # la vista canonica può riunire i fatti prima di verificare IUV e IUR.
    contributo = contributo_verificato([
        *_fatti_archivio(fascicolo, categoria="importo", canonico=False),
        *_fatti_archivio(fascicolo, categoria="evento", canonico=False),
    ])
    if contributo:
        documenti = {str(d.id): d for d in getattr(fascicolo, "documenti", []) or []}
        for fonte in contributo["fontiVerifica"]:
            doc_id = _text(fonte.get("documentoId"))
            fonte["nome"] = _nome_oggetto_archivio(fascicolo, doc_id) or "Fonte economica"
            fonte["contesto"] = _italian_dates_in_text(fonte.get("contesto"))
            fonte["previewHref"] = (
                f"/fascicoli/{quote(str(fascicolo.id), safe='')}/documenti/{quote(doc_id, safe='')}/visualizza"
                if doc_id in documenti and fonte.get("tipo") == "documento" else ""
            )
            fonte_errore = ""
            if fonte.get("tipo") == "allegato_pec":
                from web.services.registro_letture_runtime import registro_corrente, tenant_corrente
                oggetto = registro_corrente().oggetto(tenant_corrente(), str(fascicolo.id), "allegato_pec", doc_id)
                if oggetto and oggetto.presente and oggetto.sha256 and oggetto.impronta == fonte.get("sha256") and oggetto.origine and oggetto.nome:
                    fonte["nome"] = oggetto.nome
                    fonte["previewHref"] = f"/api/v1/ui/email/source/{quote(oggetto.origine, safe='')}?name={quote(oggetto.nome, safe='')}&sha256={quote(oggetto.sha256, safe='')}"
                else:
                    fonte_errore = "Allegato PEC non collegato a un originale corrente con la stessa impronta: verifica la fonte nel fascicolo."
            riscontri = []
            for prova in fonte.get("prove", []):
                if prova.get("codice") in {"cliente_economico", "rg_economico", "ricevuta_economica"}:
                    riscontri.append(_text(prova.get("dettaglio")))
                elif prova.get("codice") == "dichiarazione_economica":
                    try:
                        dichiarazione = json.loads(prova.get("dettaglio") or "{}")
                        riscontri.append(_text(dichiarazione.get("motivo")))
                        if dichiarazione.get("anno_reddito"):
                            riscontri.append(f"Anno reddituale dichiarato: {dichiarazione['anno_reddito']}.")
                    except (ValueError, TypeError):
                        riscontri.append("Prova della dichiarazione da aggiornare nel registro delle letture.")
            fonte["riscontri"] = list(dict.fromkeys(r for r in [*riscontri, fonte_errore] if r))
        esito["contributo_unificato"] = {
            **contributo, "kind": "contributo_unificato", "natura": "contributo_da_fonti_verificate",
            "documento_fonte": next((f.get("nome") for f in contributo["fontiVerifica"] if f.get("documentoId") == contributo["documento_id"]), "") or _nome_oggetto_archivio(fascicolo, contributo["documento_id"]),
            "origine": "Archivio delle letture", "updated_by": "IUSENTRA automatico",
        }
    for kind, (campo, etichetta) in _IMPORTO_ARCHIVIO_PER_VOCE.items():
        if kind == "contributo_unificato":
            continue  # Il verificatore comune decide anche su fonti discordanti.
        voce = letti.get(campo)
        discordanze = list(voce.get("discordanze") or []) if voce else []
        copie_concordanti = list(voce.get("copie_concordanti") or []) if voce else []
        resolved = bool(discordanze and _economic_discordance_resolved(fascicolo, kind))
        if not voce:
            continue
        importo = _payment_amount_value(_payment_source_for_kind(payments, kind).get("importo") if resolved else voce.get("importo"))
        if importo is None and not discordanze:
            continue
        da_confermare = not resolved and (bool(discordanze) or _text(voce.get("verifica")) == "plausibile")
        nota = f"Letto dai motori di lettura ({voce.get('verifica_etichetta') or voce.get('verifica')})"
        if voce.get("norma"):
            nota += f", {voce['norma']}"
        # Only the current inventoried object with the same content can be
        # offered as proof of this amount. No PDF/OCR is reread in the request.
        from web.services.registro_letture_runtime import registro_corrente, tenant_corrente
        fatto = next((f for f in fatti_importo if f.id == voce.get("fatto_id")), None)
        tipo_fonte = _text(voce.get("tipo"))
        oggetto = registro_corrente().oggetto(tenant_corrente(), str(fascicolo.id), tipo_fonte, _text(voce.get("documento_id")))
        fonte_corrente = bool(fatto and oggetto and oggetto.presente and fatto.sha256 and oggetto.impronta == fatto.sha256)
        preview = ""
        nome_fonte = _text(getattr(oggetto, "nome", "")) if fonte_corrente else ""
        if fonte_corrente and tipo_fonte == "documento":
            preview = f"/fascicoli/{quote(str(fascicolo.id), safe='')}/documenti/{quote(oggetto.oggetto_id, safe='')}/visualizza"
        elif fonte_corrente and tipo_fonte == "allegato_pec" and oggetto.origine and oggetto.nome:
            preview = f"/api/v1/ui/email/source/{quote(oggetto.origine, safe='')}?name={quote(oggetto.nome, safe='')}&sha256={quote(oggetto.sha256, safe='')}"
        fonti_importo = [{"fattoId": fatto.id, "documentoId": fatto.oggetto_id,
                         "sha256": fatto.sha256 if fonte_corrente else "", "tipo": tipo_fonte,
                         "nome": nome_fonte or "Fonte dell'importo non disponibile",
                         "contesto": _italian_dates_in_text(fatto.contesto), "previewHref": preview,
                         "riscontri": ["Importo letto nel capo economico della fonte.", nota + "."]}] if fatto else []
        # La vista canonica contiene una sola voce, ma tutte le copie provate
        # della sentenza restano apribili dal loro originale corrente.
        for prova in fatto.prove if fatto else []:
            if prova.get("codice") != "fonti_unite":
                continue
            for fonte in prova.get("fonti") or []:
                doc_id = _text(fonte.get("oggetto_id"))
                tipo = _text(fonte.get("tipo"))
                sha = _text(fonte.get("sha256"))
                if any(f.get("documentoId") == doc_id and f.get("tipo", tipo_fonte) == tipo for f in fonti_importo):
                    continue
                originale = registro_corrente().oggetto(tenant_corrente(), str(fascicolo.id), tipo, doc_id)
                href = ""
                if originale and originale.presente and sha and originale.impronta == sha:
                    if tipo == "documento":
                        href = f"/fascicoli/{quote(str(fascicolo.id), safe='')}/documenti/{quote(doc_id, safe='')}/visualizza"
                    elif tipo == "allegato_pec" and originale.origine and originale.nome:
                        href = f"/api/v1/ui/email/source/{quote(originale.origine, safe='')}?name={quote(originale.nome, safe='')}&sha256={quote(sha, safe='')}"
                fonti_importo.append({"fattoId": _text(fonte.get("fatto_id")), "documentoId": doc_id,
                    "tipo": tipo, "sha256": sha, "nome": _text(getattr(originale, "nome", "")) or "Fonte non disponibile",
                    "contesto": _italian_dates_in_text(fonte.get("estratto")), "previewHref": href,
                    "riscontri": ["Copia concordante della stessa fonte economica; importo registrato una sola volta."]})
        for candidata in discordanze or copie_concordanti:
            candidate_fact = next((f for f in fatti_importo if f.id == candidata.get("fatto_id")), None)
            if candidate_fact is None or any(f.get("fattoId") == candidate_fact.id for f in fonti_importo):
                continue
            candidate_object = registro_corrente().oggetto(tenant_corrente(), str(fascicolo.id), candidate_fact.tipo, candidate_fact.oggetto_id)
            candidate_preview = ""
            if candidate_object and candidate_object.presente and candidate_object.impronta == candidate_fact.sha256:
                if candidate_fact.tipo == "documento":
                    candidate_preview = f"/fascicoli/{quote(str(fascicolo.id), safe='')}/documenti/{quote(candidate_fact.oggetto_id, safe='')}/visualizza"
                elif candidate_fact.tipo == "allegato_pec" and candidate_object.origine and candidate_object.nome:
                    candidate_preview = f"/api/v1/ui/email/source/{quote(candidate_object.origine, safe='')}?name={quote(candidate_object.nome, safe='')}&sha256={quote(candidate_object.sha256, safe='')}"
            fonti_importo.append({"fattoId": candidate_fact.id, "documentoId": candidate_fact.oggetto_id,
                "nome": _text(getattr(candidate_object, "nome", "")) or "Fonte non disponibile",
                "sha256": candidate_fact.sha256, "contesto": _italian_dates_in_text(candidate_fact.contesto),
                "previewHref": candidate_preview,
                "riscontri": [(
                    "Stesso dispositivo e importo. La fonte resta consultabile."
                    if copie_concordanti else f"Importo letto: {_euro(candidata.get('importo'))}; natura: {etichetta}."
                )]})
        verification_issues = [] if preview else ["La fonte corrente dell'importo non è disponibile con la stessa impronta; il collegamento verrà riprovato automaticamente."]
        if discordanze and not resolved:
            verification_issues.append("Fonti economiche distinte o discordanti: " + ", ".join(_euro(value) for value in voce.get("importi_letti") or []) + ". Nessuna sostituzione o somma automatica.")
        esito[kind] = {
            "kind": kind,
            "label": etichetta,
            "natura": _text(voce.get("natura")) or "archivio_letture",
            "status": "pagato" if kind == "contributo_unificato" and not da_confermare and voce.get("stato_prova") == "pagato" else "da_registrare",
            "previsto": True,
            "pagato": kind == "contributo_unificato" and not da_confermare and voce.get("stato_prova") == "pagato",
            "importo": importo,
            "valuta": "EUR",
            "data_pagamento": _text(voce.get("data_prova")),
            "documento_fonte": _readable_document_source(nome_fonte or _nome_oggetto_archivio(fascicolo, voce.get("documento_id"))),
            "fontiVerifica": fonti_importo,
            "verificheMancanti": verification_issues,
            "importiLetti": list(voce.get("importi_letti") or []),
            "origine": "Archivio delle letture",
            "updated_by": "IUSENTRA automatico",
            "note": nota + ".",
            "richiedeConferma": da_confermare,
            "fattoId": _text(voce.get("fatto_id")),
        }
        if (kind == "liquidazione_giudice" and not discordanze and preview
                and voce.get("verifica") in {"verificata", "corretta"}):
            esito[kind]["fonteImportoVerificata"] = fonti_importo[0]
    for fact in _fatti_archivio(fascicolo, categoria="evento", canonico=False):
        if fact.campo != "importi_identita_non_verificata":
            continue
        from web.services.registro_letture_runtime import registro_corrente, tenant_corrente
        source = registro_corrente().oggetto(tenant_corrente(), str(fascicolo.id), fact.tipo, fact.oggetto_id)
        href = ""
        if source and source.presente and source.impronta == fact.sha256:
            if fact.tipo == "documento":
                href = f"/fascicoli/{quote(str(fascicolo.id), safe='')}/documenti/{quote(fact.oggetto_id, safe='')}/visualizza"
            elif fact.tipo == "allegato_pec" and source.origine and source.nome:
                href = f"/api/v1/ui/email/source/{quote(source.origine, safe='')}?name={quote(source.nome, safe='')}&sha256={quote(source.sha256, safe='')}"
        item = esito.setdefault("liquidazione_giudice", {"kind": "liquidazione_giudice", "importo": None, "status": "da_registrare"})
        issue = f"Importi non attribuiti da {_text(getattr(source, 'nome', '')) or 'fonte della sentenza'}: {_text(fact.contesto)}"
        item["richiedeConferma"] = True
        item["verificheMancanti"] = list(dict.fromkeys([*item.get("verificheMancanti", []), issue]))
        item.setdefault("fontiVerifica", []).append({"fattoId": fact.id, "documentoId": fact.oggetto_id,
            "sha256": fact.sha256, "nome": _text(getattr(source, "nome", "")) or "Fonte della sentenza",
            "contesto": _italian_dates_in_text(fact.contesto), "previewHref": href,
            "riscontri": ["Identità della parte non dimostrata: nessun importo attribuito."]})
    return esito


def _automatic_payment_sources_for_fascicolo(
    fascicolo: Any,
    payments: Any,
    *,
    related_fascicoli: Iterable[Any] | None = None,
    allow_full_document_scan: bool = True,
    allow_document_extraction: bool = True,
    force_revalidate_auto: bool = False,
    read_collector: dict[str, dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """The two reading motors own extraction; consumers only project current facts.

    Il nome di un'autocertificazione importata non dimostra esenzione né
    giustifica l'azzeramento di altre spese. Si proiettano solo le prove lette.
    """
    # Un nome di file è un indizio, mai la prova dell'esenzione o del pagamento.
    sources = _importi_dall_archivio(fascicolo, payments)
    if read_collector is not None:
        documents = {str(doc.id): doc for doc in getattr(fascicolo, "documenti", []) or []}
        for payment in sources.values():
            for proof in payment.get("fontiVerifica", []):
                document_id = _text(proof.get("documentoId"))
                document = documents.get(document_id)
                digest = _text(proof.get("sha256")).lower()
                if proof.get("tipo") != "documento" or document is None or not digest:
                    continue
                if digest != _text(getattr(document, "hash_sha256", "")).lower():
                    continue
                read_collector[document_id] = {
                    "documentId": document_id, "fascicoloId": str(fascicolo.id),
                    "sha256": digest, "filename": document.nome,
                    "source": "Archivio delle letture", "mode": "text",
                }
    return sources


def _payments_with_automatic_sources(
    fascicolo: Any,
    payments: Any,
    *,
    enabled: bool,
    related_fascicoli: Iterable[Any] | None = None,
) -> dict[str, Any]:
    base = dict(payments) if isinstance(payments, dict) else {}
    # Persisted business entries stay authoritative. Only machine-derived
    # document projections are rebuilt from the current archive.
    for key, value in list(base.items()):
        if not _normalise_payment_kind(key) or not isinstance(value, dict):
            continue
        if "fonteImportoVerificata" in value:
            base[key] = value = {k: v for k, v in value.items() if k != "fonteImportoVerificata"}
        origin = _text(value.get("origine") or value.get("origin")).casefold()
        machine_document = any(marker in origin for marker in ("document ai", "archivio delle letture"))
        human = any(
            isinstance(row, dict) and _text(row.get("by") or row.get("updated_by"))
            and not _text(row.get("by") or row.get("updated_by")).casefold().startswith("iusentra")
            for row in (value.get("history") if isinstance(value.get("history"), list) else [])
        )
        recorded_status = _normalise_payment_status(value.get("status") or value.get("stato"), default="")
        known_amount = _payment_amount_value(value.get("importo"))
        if machine_document and not human and recorded_status not in {"pagato", "parziale"} and (known_amount is None or abs(known_amount) <= 0.01):
            del base[key]
    for kind, automatic in _importi_dall_archivio(fascicolo, base).items():
        raw = _payment_source_for_kind(base, kind)
        if automatic.get("richiedeConferma") and automatic.get("importiLetti"):
            raw = raw or _payment_source_for_kind(payments, kind)
            retained = raw if raw and (not _payment_source_is_empty_placeholder(raw) or _raw_payment_is_manual(raw)) else automatic
            fonti = list(automatic.get("fontiVerifica") or [])
            identificate = {(fonte.get("documentoId"), fonte.get("sha256")) for fonte in fonti}
            for fonte in raw.get("fontiVerifica") or []:
                if not isinstance(fonte, dict):
                    continue
                identita = fonte.get("documentoId"), fonte.get("sha256")
                if all(identita):
                    if identita in identificate:
                        continue
                    identificate.add(identita)
                fonti.append(fonte)
            base[kind] = {**retained, "richiedeConferma": True,
                          "fontiVerifica": fonti,
                          "verificheMancanti": list(dict.fromkeys([*list(raw.get("verificheMancanti") or []), *automatic.get("verificheMancanti", [])])),
                          "importiLetti": automatic["importiLetti"]}
            continue
        if not raw or not _raw_payment_is_manual(raw):
            base[kind] = {**_merge_auto_payment_source(raw, automatic, kind=kind, replace_automatic=True), "history": _payment_source_for_kind(payments, kind).get("history", [])}
        else:
            # Una decisione o un incasso non eliminano la prova del capo del giudice.
            base[kind] = {**raw, "fontiVerifica": automatic.get("fontiVerifica", []),
                          "richiedeConferma": bool(automatic.get("richiedeConferma")),
                          "verificheMancanti": automatic.get("verificheMancanti", []),
                          "importiLetti": automatic.get("importiLetti", [])}
        if (fonte := automatic.get("fonteImportoVerificata")) and (
            _payment_amount_value(base[kind].get("importo")) == automatic.get("importo")
        ):
            base[kind]["fonteImportoVerificata"] = fonte
    return base


def _payment_source_for_kind(payments: Any, kind: str) -> dict[str, Any]:
    if not isinstance(payments, dict):
        return {}
    matches: list[tuple[str, dict[str, Any]]] = []
    for key, value in payments.items():
        if _normalise_payment_kind(key) == kind and isinstance(value, dict):
            matches.append((_text(key), dict(value)))
    if not matches:
        return {}
    preferred = next((item for item in matches if item[0] == kind), matches[0])
    merged = dict(preferred[1])
    for key, value in matches:
        if key == preferred[0]:
            continue
        for field in (
            "status",
            "stato",
            "pagato",
            "previsto",
            "importo",
            "amount",
            "data_pagamento",
            "dataPagamento",
            "date",
            "metodo",
            "method",
            "note",
            "proforma_id",
            "proformaId",
            "documento_fonte",
            "documentSource",
            "origine",
            "origin",
            "updated_at",
            "updatedAt",
            "updated_by",
            "updatedBy",
        ):
            if field not in merged or merged.get(field) in {None, ""}:
                merged[field] = value.get(field)
        history = []
        for raw_history in (value.get("history") or value.get("storico") or [], merged.get("history") or merged.get("storico") or []):
            if isinstance(raw_history, list):
                history.extend(raw_history)
        if history:
            merged["history"] = history[-25:]
    if kind == "spese_esborsi":
        merged["label"] = "Spese/esborsi"
        merged["natura"] = _text(merged.get("natura") or "spese_esborsi")
    return merged


def _payment_history(raw: dict[str, Any]) -> list[dict[str, str]]:
    rows = raw.get("history") or raw.get("storico") or []
    out: list[dict[str, str]] = []
    if not isinstance(rows, list):
        return out
    for entry in rows[-8:]:
        if not isinstance(entry, dict):
            continue
        out.append(
            {
                "at": _text(entry.get("at") or entry.get("quando")),
                "by": _text(entry.get("by") or entry.get("operatore")),
                "fromStatus": _normalise_payment_status(entry.get("fromStatus") or entry.get("stato_precedente"), default=""),
                "toStatus": _normalise_payment_status(entry.get("toStatus") or entry.get("stato_nuovo"), default=""),
                "fromImporto": _amount_label(_payment_amount_value(entry.get("fromImporto") or entry.get("importo_precedente"))),
                "toImporto": _amount_label(_payment_amount_value(entry.get("toImporto") or entry.get("importo_nuovo"))),
                "note": _short(entry.get("note"), 160),
            }
        )
    return out


def _payment_item(kind: str, raw: dict[str, Any], fid: str) -> dict[str, Any]:
    default_status = PAYMENT_DEFAULT_STATUS[kind]
    label = _short(raw.get("label") or raw.get("etichetta"), 80) or PAYMENT_KIND_LABELS[kind]
    natura = _short(raw.get("natura") or raw.get("nature"), 80)
    status = _normalise_payment_status(raw.get("status") or raw.get("stato"), default="")
    if not status:
        if raw.get("previsto") is False or raw.get("prevista") is False:
            status = "non_previsto"
        elif raw.get("pagato") is True or raw.get("pagata") is True:
            status = "pagato"
        else:
            status = default_status
    if kind != "parcella" and status == "da_emettere":
        status = "da_registrare"
    amount = _payment_amount_value(raw.get("importo") if "importo" in raw else raw.get("amount"))
    if (
        amount is not None
        and abs(float(amount)) <= 0.01
        and status in {"non_previsto", "da_registrare", "da_emettere", "parziale"}
        and not _raw_payment_is_manual(raw)
    ):
        amount = None
    payment_date = _text(raw.get("data_pagamento") or raw.get("dataPagamento") or raw.get("date"))
    income_amount = _payment_amount_value(raw.get("incasso_importo"))
    payment_note = _italian_dates_in_text(raw.get("note"))
    if income_amount is not None and raw.get("proforma_id"):
        payment_note = f"Incasso collegato: {_amount_label(income_amount)}. " + payment_note
    source_raw = _text(raw.get("documento_fonte") or raw.get("documentSource") or raw.get("documentoFonte"))
    source_visible = _readable_document_source(source_raw) if source_raw else ""
    if (
        kind == "contributo_unificato"
        and source_visible == "Documento indicizzato del fascicolo"
        and ("pagopa" in f"{label} {natura} {source_raw}".casefold() or "contributo" in f"{label} {natura}".casefold())
    ):
        source_visible = "Ricevuta pagoPA"
    return {
        "kind": kind,
        "label": label,
        "displayLabel": label,
        "natura": natura,
        "status": status,
        "statusLabel": PAYMENT_STATUS_LABELS[status],
        "tone": PAYMENT_STATUS_TONES[status],
        "pagato": status == "pagato",
        "previsto": status != "non_previsto",
        "importo": amount,
        "importoLabel": _amount_label(amount),
        "valuta": _text(raw.get("valuta") or raw.get("currency"), "EUR"),
        "dataPagamento": _date_label(payment_date) if payment_date else "",
        "dataPagamentoIso": (_parse_date(payment_date).isoformat() if _parse_date(payment_date) else ""),
        "metodo": _text(raw.get("metodo") or raw.get("method") or raw.get("metodo_pagamento")),
        "note": payment_note,
        "incassoImporto": income_amount,
        "proformaId": _text(raw.get("proforma_id") or raw.get("proformaId")),
        "proformaNumber": _text(raw.get("proforma_number") or raw.get("proformaNumber")),
        "origine": _text(raw.get("origine") or raw.get("origin")),
        "documentoFonte": source_visible,
        "documentoFonteRaw": source_raw,
        "fontiVerifica": raw.get("fontiVerifica") if isinstance(raw.get("fontiVerifica"), list) else [],
        **({"fonteImportoVerificata": raw["fonteImportoVerificata"]} if raw.get("fonteImportoVerificata") else {}),
        "verificheMancanti": raw.get("verificheMancanti") if isinstance(raw.get("verificheMancanti"), list) else [],
        "importiLetti": [_amount_label(_payment_amount_value(value)) for value in (raw.get("importiLetti") if isinstance(raw.get("importiLetti"), list) else [])],
        "richiedeConferma": bool(raw.get("richiedeConferma")),
        "updatedAt": _text(raw.get("updated_at") or raw.get("updatedAt")),
        "updatedAtLabel": _date_label(raw.get("updated_at") or raw.get("updatedAt")) if _text(raw.get("updated_at") or raw.get("updatedAt")) else "",
        "updatedBy": _text(raw.get("updated_by") or raw.get("updatedBy")),
        "updateAction": f"/api/v1/ui/fascicoli/{quote(fid, safe='')}/pagamenti/{kind}",
        "history": _payment_history(raw),
    }


def _economic_discordance_signature(fascicolo: Any, kind: str) -> str:
    """Impronta delle sole evidenze SQL correnti, mai riletture delle fonti."""
    from pct.fascicolo_sentenza_economica import AUTOMATION_KEY, _discordanza_identity

    # La deduplicazione separa sempre i campi: selezionarli prima conserva
    # le stesse prove senza rileggere e fondere tutti i fatti del fascicolo
    # per ogni singola voce economica dell'elenco.
    fields = (kind, "fondo_spese_da_verificare") if kind == "fondo_spese" else (kind,)
    evidence = [
        (f.campo, f.id, f.oggetto_id, f.sha256, f.valore)
        for field in fields for f in _fatti_archivio(fascicolo, campo=field)
    ]
    payments = getattr(fascicolo, "pagamenti", {}) or {}
    audit = payments.get(AUTOMATION_KEY, {}) if isinstance(payments, dict) else {}
    if isinstance(audit, dict):
        evidence.extend(_discordanza_identity(row) for row in audit.get("discordanze") or []
                        if isinstance(row, dict) and row.get("kind") == kind)
    evidence.sort(key=lambda row: json.dumps(row, sort_keys=True, default=str))
    payload = json.dumps(evidence, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _economic_discordance_resolved(fascicolo: Any, kind: str) -> bool:
    from pct.fascicolo_sentenza_economica import AUTOMATION_KEY

    payments = getattr(fascicolo, "pagamenti", {}) or {}
    audit = payments.get(AUTOMATION_KEY, {}) if isinstance(payments, dict) else {}
    decisions = audit.get("decisioni_importi") or [] if isinstance(audit, dict) else []
    relevant = [row for row in decisions if isinstance(row, dict) and row.get("kind") == kind]
    return bool(relevant and relevant[-1].get("impronta_evidenze") == _economic_discordance_signature(fascicolo, kind))


def _apply_sentenza_discordanze(items: dict[str, dict[str, Any]], fascicolo: Any) -> None:
    """Proietta il confronto senza modificare pagamenti o decisioni salvati."""
    from pct.fascicolo_sentenza_economica import AUTOMATION_KEY

    payments = getattr(fascicolo, "pagamenti", {}) or {}
    audit = payments.get(AUTOMATION_KEY, {}) if isinstance(payments, dict) else {}
    if not isinstance(audit, dict):
        return
    evidences = list(audit.get("discordanze") or [])
    for fact in _fatti_archivio(fascicolo, categoria="evento"):
        if fact.campo == "fondo_spese_da_verificare" and fact.verifica not in {"respinta", "ignorata"} and not _economic_discordance_resolved(fascicolo, "fondo_spese"):
            evidences.append({"kind": "fondo_spese", "motivo": "importo_fondo_non_univoco",
                              "stato": "da_verificare", "contesto": fact.contesto,
                              "documento_fonte": fact.oggetto_id, "sha256": fact.sha256})
    for evidence in evidences:
        if not isinstance(evidence, dict) or evidence.get("stato") != "da_verificare":
            continue
        item = items.get(evidence.get("kind"))
        if item is None:
            continue
        item["richiedeConferma"] = True
        item["tone"] = "warning"
        item["verificheMancanti"] = list(item.get("verificheMancanti") or [])
        if evidence.get("motivo") == "importo_fondo_non_univoco":
            amounts = ", ".join(_euro(value) for value in evidence.get("importi_letti") or [])
            message = "Importo del fondo spese non attribuibile in modo univoco."
            if amounts:
                message += f" Importi letti nella fonte: {amounts}."
        elif evidence.get("motivo") == "possibile_sovrapposizione_contributo_esborsi":
            message = "Contributo ed esborsi hanno lo stesso importo: verifica se sono voci distinte o sovrapposte prima della proforma."
        else:
            message = (
                f"Importo registrato {_euro(evidence.get('importo_registrato'))}; "
                f"nuova lettura {_euro(evidence.get('importo_letto'))}. "
                "La voce salvata e lo stato del pagamento restano conservati."
            )
        if message not in item["verificheMancanti"]:
            item["verificheMancanti"].append(message)
    for kind, item in items.items():
        if item.get("richiedeConferma"):
            item["discordanzaVersione"] = _economic_discordance_signature(fascicolo, kind)
        if item.get("richiedeConferma") or item.get("verificheMancanti"):
            item.pop("fonteImportoVerificata", None)
        elif item.get("fonteImportoVerificata") and item["status"] == "da_registrare":
            item["statusLabel"] = "Importo da provvedimento"


def _apply_document_analysis_to_payment_items(items: dict[str, dict[str, Any]], analysis: dict[str, Any]) -> None:
    unresolved = set(analysis.get("unresolvedKinds") or [])
    if "contributo_unificato" not in unresolved:
        return
    contributo = items.get("contributo_unificato")
    if not isinstance(contributo, dict):
        return
    if contributo.get("importo") is not None or contributo.get("status") != "da_registrare":
        return
    contributo["importoLabel"] = "Non trovato"
    current_note = _text(contributo.get("note"))
    next_note = _text(analysis.get("reason"), ECONOMIC_DOCUMENT_UNRESOLVED_CU_REASON)
    if not current_note or "documenti correnti" in current_note.casefold():
        contributo["note"] = next_note


def _apply_optional_parcella(items: dict[str, dict[str, Any]], fascicolo: Any, parcelle: Iterable[Any] | None) -> None:
    """La sentenza non impone una parcella: conserva quelle già scelte o emesse."""
    raw = _payment_source_for_kind(getattr(fascicolo, "pagamenti", {}) or {}, "parcella")
    if raw or any(_parcella_is_active(voce) for voce in parcelle or []):
        return
    items["parcella"].update(previsto=False, statusLabel="Facoltativa", importoLabel="Su scelta dell’avvocato", tone="neutral",
                             note="La parcella può essere predisposta dall’avvocato; resta distinta dalla liquidazione della sentenza.")


def _totale_pagamenti_registrati(items: dict[str, dict[str, Any]], payments: Any) -> float:
    """Lo stesso incasso collegato a sentenza e parcella conta una sola volta."""
    totale = 0.0
    incassi: set[tuple[str, str, str]] = set()
    for kind, item in items.items():
        if item["status"] not in {"pagato", "parziale"} or item["importo"] is None:
            continue
        raw = _payment_source_for_kind(payments, kind)
        incasso = _payment_amount_value(raw.get("incasso_importo"))
        linked = _text(raw.get("proforma_id") or raw.get("proformaId"))
        if linked and incasso is not None:
            identity = (linked, _text(raw.get("data_pagamento")), _text(raw.get("metodo")).casefold())
            if identity in incassi:
                continue
            incassi.add(identity)
            totale += incasso
        else:
            totale += float(item["importo"])
    return round(totale, 2)


def _apply_stato_contributo(items: dict[str, dict[str, Any]], fascicolo: Any, payments: Any) -> None:
    """Etichetta unica del contributo unificato (card, finestra, conto economico e quadro dicono la stessa cosa)."""
    from web.services.contributo_stato_runtime import applica_stato_contributo

    applica_stato_contributo(items, fascicolo, _payment_source_for_kind(payments, "contributo_unificato"))


def _registro_contributo(fascicolo: Any) -> dict[str, Any]:
    from web.services.contributo_registro_runtime import registro_del_fascicolo

    return registro_del_fascicolo(fascicolo)


def payment_summary_for_fascicolo(
    fascicolo: Any,
    *,
    automatic: bool = False,
    related_fascicoli: Iterable[Any] | None = None,
    parcelle: Iterable[Any] | None = None,
    duplicate_group: dict[str, Any] | None = None,
) -> dict[str, Any]:
    fid = _text(getattr(fascicolo, "id", ""))
    payments = _payments_with_automatic_sources(
        fascicolo,
        getattr(fascicolo, "pagamenti", {}) or {},
        enabled=automatic,
        related_fascicoli=related_fascicoli,
    )
    items = {
        kind: _payment_item(kind, _payment_source_for_kind(payments, kind), fid)
        for kind in PAYMENT_KINDS
    }
    analysis = _document_analysis_state(
        fascicolo,
        related_fascicoli,
        automatic=automatic,
    )
    _apply_document_analysis_to_payment_items(items, analysis)
    _apply_sentenza_discordanze(items, fascicolo)
    parcelle = list(parcelle) if parcelle is not None else None
    _apply_optional_parcella(items, fascicolo, parcelle)
    _apply_stato_contributo(items, fascicolo, payments)
    expected = [item for item in items.values() if item["previsto"] or item["richiedeConferma"]]
    missing = [item for item in expected if item["status"] in {"da_registrare", "da_emettere", "parziale", "da_incassare"} or item["richiedeConferma"]]
    paid = [item for item in expected if item["status"] == "pagato"]
    if not expected:
        state = "non_previsto"
    elif not missing:
        state = "completo"
    elif paid:
        state = "parziale"
    else:
        state = "da_presidiare"
    total_registered = _totale_pagamenti_registrati(items, payments)
    advances_to_recover = sum(
        float(item["importo"] or 0.0)
        for kind, item in items.items()
        if kind in {"contributo_unificato", "spese_esborsi"} and item["status"] in {"da_registrare", "parziale"} and item["importo"] is not None
    )
    latest = max((_text(item["updatedAt"]) for item in items.values()), default="")
    updated_by = ""
    if latest:
        updated_by = next((_text(item["updatedBy"]) for item in items.values() if _text(item["updatedAt"]) == latest), "")
    proforma_presidio = _proforma_presidio_for_fascicolo(
        fascicolo,
        items=items,
        parcelle=parcelle,
        duplicate_group=duplicate_group,
    )
    parcella_da_emettere = 1 if proforma_presidio.get("requiresAction") else 0
    state_labels = {
        "completo": "Completo",
        "parziale": "Parziale",
        "da_presidiare": "Da presidiare",
        "non_previsto": "Non previsto",
    }
    state_tones = {
        "completo": "success",
        "parziale": "orange",
        "da_presidiare": "warning",
        "non_previsto": "neutral",
    }
    return {
        "stato": state,
        "statoLabel": state_labels[state],
        "tone": state_tones[state],
        "totaleRegistrato": round(total_registered, 2),
        "totaleRegistratoLabel": _euro(total_registered),
        "anticipazioniDaRecuperare": round(advances_to_recover, 2),
        "anticipazioniDaRecuperareLabel": _euro(advances_to_recover),
        "parcelleDaEmettere": parcella_da_emettere,
        "mancanti": len(missing),
        "updatedAt": latest,
        "updatedAtLabel": _date_label(latest) if latest else "",
        "updatedBy": updated_by,
        "items": items,
        "proformaPresidio": proforma_presidio,
        "analysis": analysis,
        "registroContributo": _registro_contributo(fascicolo),
    }


def payment_summary_for_fascicolo_fast(
    fascicolo: Any,
    *,
    related_fascicoli: Iterable[Any] | None = None,
    parcelle: Iterable[Any] | None = None,
    duplicate_group: dict[str, Any] | None = None,
) -> dict[str, Any]:
    fid = _text(getattr(fascicolo, "id", ""))
    raw_payments = getattr(fascicolo, "pagamenti", {}) or {}
    payments = _payments_with_automatic_sources(fascicolo, raw_payments, enabled=False, related_fascicoli=related_fascicoli)
    items = {
        kind: _payment_item(kind, _payment_source_for_kind(payments, kind), fid)
        for kind in PAYMENT_KINDS
    }
    analysis = _document_analysis_marker_state(
        fascicolo,
        related_fascicoli,
    )
    _apply_document_analysis_to_payment_items(items, analysis)
    _apply_sentenza_discordanze(items, fascicolo)
    parcelle = list(parcelle) if parcelle is not None else None
    _apply_optional_parcella(items, fascicolo, parcelle)
    _apply_stato_contributo(items, fascicolo, payments)
    expected = [item for item in items.values() if item["previsto"] or item["richiedeConferma"]]
    missing = [item for item in expected if item["status"] in {"da_registrare", "da_emettere", "parziale", "da_incassare"} or item["richiedeConferma"]]
    paid = [item for item in expected if item["status"] == "pagato"]
    if not expected:
        state = "non_previsto"
    elif not missing:
        state = "completo"
    elif paid:
        state = "parziale"
    else:
        state = "da_presidiare"
    total_registered = _totale_pagamenti_registrati(items, payments)
    advances_to_recover = sum(
        float(item["importo"] or 0.0)
        for kind, item in items.items()
        if kind in {"contributo_unificato", "spese_esborsi"} and item["status"] in {"da_registrare", "parziale"} and item["importo"] is not None
    )
    latest = max((_text(item["updatedAt"]) for item in items.values()), default="")
    updated_by = ""
    if latest:
        updated_by = next((_text(item["updatedBy"]) for item in items.values() if _text(item["updatedAt"]) == latest), "")
    proforma_presidio = _proforma_presidio_for_fascicolo(
        fascicolo,
        items=items,
        parcelle=parcelle,
        duplicate_group=duplicate_group,
    )
    parcella_da_emettere = 1 if proforma_presidio.get("requiresAction") else 0
    state_labels = {
        "completo": "Completo",
        "parziale": "Parziale",
        "da_presidiare": "Da presidiare",
        "non_previsto": "Non previsto",
    }
    state_tones = {
        "completo": "success",
        "parziale": "orange",
        "da_presidiare": "warning",
        "non_previsto": "neutral",
    }
    return {
        "stato": state,
        "statoLabel": state_labels[state],
        "tone": state_tones[state],
        "totaleRegistrato": round(total_registered, 2),
        "totaleRegistratoLabel": _euro(total_registered),
        "anticipazioniDaRecuperare": round(advances_to_recover, 2),
        "anticipazioniDaRecuperareLabel": _euro(advances_to_recover),
        "parcelleDaEmettere": parcella_da_emettere,
        "mancanti": len(missing),
        "updatedAt": latest,
        "updatedAtLabel": _date_label(latest) if latest else "",
        "updatedBy": updated_by,
        "items": items,
        "proformaPresidio": proforma_presidio,
        "analysis": analysis,
    }


def _enum_upper(value: Any) -> str:
    return _enum_value(value).upper()


def _fascicolo_is_defined(fascicolo: Any) -> bool:
    return _enum_upper(getattr(fascicolo, "stato", "")) in {"DEFINITO", "CHIUSO", "ARCHIVIATO"}


def _parcella_is_active(parcella: Any) -> bool:
    return _enum_upper(getattr(parcella, "stato", "")) != "ANNULLATA"


_PARCELLA_CASSA_ALIQUOTA_CACHE: dict[tuple[str, int | None], float] = {}


def _parcella_cassa_aliquota(parcella: Any) -> float:
    emitted = _parse_date(getattr(parcella, "data_emissione", ""))
    year = emitted.year if emitted else None
    cache_key = (_current_cache_scope(), year)
    cached = _PARCELLA_CASSA_ALIQUOTA_CACHE.get(cache_key)
    if cached is not None:
        return cached
    try:
        from pct.normative_tables import GestioneTabelleNormative

        value = float(GestioneTabelleNormative().cassa_forense_aliquota_integrativa(year) or 4.0) / 100.0
    except Exception:
        value = 0.04
    _PARCELLA_CASSA_ALIQUOTA_CACHE[cache_key] = value
    return value


def _parcella_amount(parcella: Any) -> float:
    for attr in ("netto_a_pagare_importo", "totale_importo", "importo_totale"):
        try:
            value = float(getattr(parcella, attr, 0.0) or 0.0)
        except (TypeError, ValueError):
            value = 0.0
        if value:
            return value
    competenze = spese_imponibili = anticipazioni = 0.0
    for voce in list(getattr(parcella, "voci", []) or []):
        try:
            amount = float(getattr(voce, "quantita", 1.0) or 0.0) * float(getattr(voce, "prezzo_unitario", 0.0) or 0.0)
        except (TypeError, ValueError):
            amount = 0.0
        tipo = _text(getattr(voce, "tipo", "ONORARIO")).upper() or "ONORARIO"
        if tipo in {"ONORARIO", "ALTRO"}:
            competenze += amount
        elif tipo == "SPESE":
            spese_imponibili += amount
        elif tipo == "ANTICIPO":
            anticipazioni += amount
    spese_generali = 0.0
    try:
        aliquota_spese = max(float(getattr(parcella, "percentuale_spese_generali", 0.0) or 0.0), 0.0)
    except (TypeError, ValueError):
        aliquota_spese = 0.0
    if aliquota_spese > 0:
        spese_generali = round(competenze * (aliquota_spese / 100.0), 2)
    imponibile = round(competenze + spese_imponibili + spese_generali, 2)
    cassa = round(imponibile * _parcella_cassa_aliquota(parcella), 2) if bool(getattr(parcella, "applica_cassa", False)) else 0.0
    regime = _text(getattr(parcella, "regime_fiscale", "")).upper()
    iva_applicabile = bool(getattr(parcella, "applica_iva", False)) and regime not in {"RF19", "RF02"}
    try:
        aliquota_iva = float(getattr(parcella, "aliquota_iva", 22.0) or 22.0)
    except (TypeError, ValueError):
        aliquota_iva = 22.0
    base_iva = round(imponibile + cassa, 2)
    iva = round(base_iva * (aliquota_iva / 100.0), 2) if iva_applicabile else 0.0
    bollo = float(getattr(parcella, "bollo", 2.0 if bool(getattr(parcella, "applica_bollo", False)) else 0.0) or 0.0)
    ritenuta_base = round(competenze + spese_generali, 2)
    ritenuta = round(ritenuta_base * 0.20, 2) if bool(getattr(parcella, "applica_ritenuta", False)) else 0.0
    return round(base_iva + iva + bollo + anticipazioni - ritenuta, 2)


def _parcella_document_label(parcelle: list[Any]) -> str:
    if not parcelle:
        return ""
    first = parcelle[0]
    number = _text(getattr(first, "numero", ""))
    state = _enum_upper(getattr(first, "stato", ""))
    label = number or _text(getattr(first, "id", ""))
    if state:
        label = f"{label} ({state.lower()})" if label else state.lower()
    if len(parcelle) > 1:
        label = f"{label} e altri {len(parcelle) - 1}"
    return label


def _proforma_presidio_for_fascicolo(
    fascicolo: Any,
    *,
    items: dict[str, dict[str, Any]],
    parcelle: Iterable[Any] | None = None,
    duplicate_group: dict[str, Any] | None = None,
) -> dict[str, Any]:
    fid = _text(getattr(fascicolo, "id", ""))
    encoded_fid = quote(fid, safe="")
    all_parcelle = list(parcelle or [])
    active_parcelle = [item for item in all_parcelle if _parcella_is_active(item)]
    existing_count = len(active_parcelle)
    existing_draft_count = sum(1 for item in active_parcelle if _enum_upper(getattr(item, "stato", "")) == "BOZZA")
    total = round(sum(_parcella_amount(item) for item in active_parcelle), 2)
    duplicate_count = int((duplicate_group or {}).get("count") or 0)
    is_defined = _fascicolo_is_defined(fascicolo)
    parcella_item = items.get("parcella") or {}
    liquidazione_item = items.get("liquidazione_giudice") or {}
    parcella_status = _normalise_payment_status(parcella_item.get("status"), default="")
    source = visible_source = ""
    for candidate in (parcella_item, liquidazione_item):
        source = _text(candidate.get("documentoFonte") or candidate.get("documento_fonte") or candidate.get("origine"))
        if source:
            visible_source = _readable_document_source(source)
            break
    recorded_parcella = _payment_source_for_kind(getattr(fascicolo, "pagamenti", {}) or {}, "parcella")
    if not existing_count and recorded_parcella and parcella_status in {"pagato", "non_previsto"}:
        amount = _payment_amount_value(parcella_item.get("incassoImporto"))
        if amount is None:
            amount = _payment_amount_value(parcella_item.get("importo"))
        status_label = "Parcella registrata" if parcella_status == "pagato" else "Parcella non prevista"
        message = (
            f"Voce economica registrata come pagata per {_amount_label(amount)}."
            if parcella_status == "pagato" and amount is not None
            else "Voce economica registrata come pagata."
            if parcella_status == "pagato"
            else "Per questo fascicolo la parcella è stata registrata come non prevista."
        )
        return {
            "status": parcella_status,
            "statusLabel": status_label,
            "tone": "success" if parcella_status == "pagato" else "neutral",
            "message": message,
            "href": f"/fascicoli/{encoded_fid}#economia-incassi",
            "existingCount": 0,
            "existingDraftCount": 0,
            "total": amount or 0.0,
            "totalLabel": _euro(amount or 0.0),
            "evidence": visible_source,
            "requiresAction": False,
        }
    if existing_count:
        if existing_draft_count:
            status_label = "Bozza proforma da visionare"
            tone = "warning"
            message = (
                f"Bozza proforma creata automaticamente: {_parcella_document_label(active_parcelle)}. "
                "L'avvocato deve visionarla e confermarla prima dell'emissione."
            )
        else:
            status_label = "Proforma presente"
            tone = "success"
            message = f"Documento economico già collegato: {_parcella_document_label(active_parcelle)}."
        return {
            "status": "presente",
            "statusLabel": status_label,
            "tone": tone,
            "message": message,
            "href": f"/fatturazione?id_fascicolo={encoded_fid}",
            "existingCount": existing_count,
            "existingDraftCount": existing_draft_count,
            "total": total,
            "totalLabel": _euro(total),
            "evidence": _parcella_document_label(active_parcelle),
            "requiresAction": False,
        }
    if duplicate_count > 1 and is_defined:
        return {
            "status": "doppione_da_riconciliare",
            "statusLabel": "Doppione da verificare",
            "tone": "warning",
            "message": "Fascicolo definito senza proforma: prima riconciliare le pratiche duplicate dello stesso cliente/RG.",
            "href": f"/fascicoli?rg={quote(_text(getattr(fascicolo, 'numero_rg', '')), safe='')}",
            "existingCount": 0,
            "existingDraftCount": 0,
            "total": 0.0,
            "totalLabel": _euro(0.0),
            "evidence": "cliente e RG duplicati",
            "requiresAction": True,
        }
    # La definizione del fascicolo o una voce importata non costituiscono
    # una richiesta dell'avvocato di emettere una parcella. Le prove mancanti
    # restano nei presidi della liquidazione/CU; non diventano obblighi fiscali.
    return {
        "status": "facoltativa", "statusLabel": "Parcella facoltativa", "tone": "neutral",
        "message": "La liquidazione resta quella della sentenza. La parcella è una scelta distinta dell’avvocato; l’incasso si registra con la procedura dedicata.",
        "href": f"/fatturazione/nuova?id_fascicolo={encoded_fid}",
        "existingCount": 0, "existingDraftCount": 0, "total": 0.0,
        "totalLabel": _euro(0.0), "evidence": visible_source, "requiresAction": False,
    }


def _payment_date_iso(value: Any) -> tuple[str, str]:
    raw = _text(value)
    if not raw:
        return "", ""
    parsed = _parse_date(raw)
    if not parsed:
        return "", "Inserisci una data valida."
    return parsed.isoformat(), ""


def update_react_fascicolo_payment(
    *,
    get_fascicoli: Callable[[], Any],
    get_fatturazione: Callable[[], Any] | None = None,
    id_fasc: str,
    kind: str,
    payload: dict[str, Any],
    actor: str = "",
) -> tuple[dict[str, Any], int]:
    normalized_kind = _normalise_payment_kind(kind)
    if normalized_kind not in PAYMENT_KINDS:
        return {"ok": False, "message": "Voce economica non riconosciuta.", "errors": {"kind": "Voce economica non riconosciuta."}}, 400
    repo = get_fascicoli()
    fascicolo = _resolve_fascicolo(repo, id_fasc)
    if not fascicolo:
        return {"ok": False, "message": "Fascicolo non trovato.", "errors": {"fascicolo": "Fascicolo non trovato."}}, 404
    raw_status = _text(payload.get("status") or payload.get("stato"))
    status = _normalise_payment_status(raw_status, default="")
    if not status:
        status = PAYMENT_DEFAULT_STATUS[normalized_kind]
    if normalized_kind != "parcella" and status == "da_emettere":
        status = "da_registrare"
    amount = _payment_amount_value(payload.get("importo") if "importo" in payload else payload.get("amount"))
    if amount is not None and amount < 0:
        return {"ok": False, "message": "L'importo non può essere negativo.", "errors": {"importo": "L'importo non può essere negativo."}}, 400
    payment_nature = _short(payload.get("natura") or payload.get("nature"), 80)
    payment_nature_key = re.sub(r"[^a-z0-9]+", "_", payment_nature.casefold()).strip("_")
    if normalized_kind == "contributo_unificato":
        if any(marker in payment_nature_key for marker in ("esenzione", "non_dovuto", "non_debenza")):
            status = "non_previsto"
            amount = None
            payment_nature = payment_nature or "esenzione_contributo_unificato"
        elif "debito" in payment_nature_key or "prenot" in payment_nature_key:
            status = "pagato"
            payment_nature = payment_nature or "prenotazione_a_debito"
        elif status == "pagato":
            payment_nature = payment_nature or "pagamento_contributo_unificato"
        elif status == "non_previsto":
            payment_nature = payment_nature or "esenzione_contributo_unificato"
    date_iso, date_error = _payment_date_iso(payload.get("dataPagamento") or payload.get("data_pagamento") or payload.get("date"))
    if date_error:
        return {"ok": False, "message": date_error, "errors": {"dataPagamento": date_error}}, 400

    linked_id = _text(payload.get("proforma_id") or payload.get("proformaId"))
    if linked_id and normalized_kind not in {"parcella", "liquidazione_giudice"}:
        return {"ok": False, "message": "Il saldo della parcella non sostituisce contributo unificato, fondo spese o esborsi.", "errors": {"proforma_id": "Voce economica distinta dalla parcella."}}, 400
    if linked_id:
        linked = get_fatturazione().get(linked_id) if callable(get_fatturazione) else None
        if linked is None or _text(getattr(linked, "id_fascicolo", "")) != _text(getattr(fascicolo, "id", id_fasc)):
            return {"ok": False, "message": "La parcella indicata non appartiene a questo fascicolo.", "errors": {"proforma_id": "Collegamento al fascicolo non valido."}}, 409

    payments = dict(getattr(fascicolo, "pagamenti", {}) or {})
    previous_raw = _payment_source_for_kind(payments, normalized_kind)
    if payload.get("confermaDiscordanza") is True:
        current_signature = _economic_discordance_signature(fascicolo, normalized_kind)
        if _text(payload.get("discordanzaVersione")) != current_signature:
            return {"ok": False, "message": "Le fonti sono cambiate: rileggi le evidenze prima di confermare l'importo.", "conflict": True}, 409
        if amount is None and status != "non_previsto":
            return {"ok": False, "message": "Indica l'importo verificato oppure scegli Non previsto.", "errors": {"importo": "Importo verificato richiesto."}}, 400
        from pct.fascicolo_sentenza_economica import AUTOMATION_KEY

        audit = deepcopy(payments.get(AUTOMATION_KEY) or {})
        for evidence in audit.get("discordanze") or []:
            if isinstance(evidence, dict) and evidence.get("kind") == normalized_kind and evidence.get("stato") == "da_verificare":
                evidence.update(stato="risolta", risolta_da=_text(actor, "Operatore"), risolta_il=_now(), importo_scelto=amount)
        audit.setdefault("decisioni_importi", []).append({"kind": normalized_kind, "impronta_evidenze": current_signature,
            "importo_scelto": amount, "stato_scelto": status, "operatore": _text(actor, "Operatore"), "data": _now()})
        payments[AUTOMATION_KEY] = audit
    previous = _payment_item(normalized_kind, previous_raw, _text(getattr(fascicolo, "id", id_fasc)))
    history = list(previous_raw.get("history") or previous_raw.get("storico") or [])
    now = _now()
    operator = _text(actor, "Operatore")
    history.append(
        {
            "at": now,
            "by": operator,
            "fromStatus": previous["status"],
            "toStatus": status,
            "fromImporto": previous.get("importo"),
            "toImporto": amount,
            "note": _short(payload.get("note"), 160),
        }
    )
    next_payment = dict(previous_raw)
    next_payment.update(
        {
            "kind": normalized_kind,
            "label": PAYMENT_KIND_LABELS[normalized_kind],
            "status": status,
            "previsto": status != "non_previsto",
            "pagato": status == "pagato",
            "importo": amount,
            "valuta": "EUR",
            "data_pagamento": date_iso,
            "metodo": _short(payload.get("metodo") or payload.get("method"), 80),
            "note": _short(payload.get("note"), 400),
            "updated_at": now,
            "updated_by": operator,
            "history": history[-25:],
        }
    )
    if payment_nature:
        next_payment["natura"] = payment_nature
    if linked_id:
        next_payment["proforma_id"] = linked_id
        if status == "pagato":
            registered_income = _payment_amount_value(previous_raw.get("incasso_importo"))
            same_receipt = previous_raw.get("status") == "pagato" and _text(previous_raw.get("proforma_id") or previous_raw.get("proformaId")) == linked_id
            next_payment["incasso_importo"] = registered_income if same_receipt and registered_income is not None else round(float(linked.netto_a_pagare), 2)
    if "documento_fonte" in payload or "documentoFonte" in payload or "documentSource" in payload:
        next_payment["documento_fonte"] = _short(
            payload.get("documento_fonte") or payload.get("documentoFonte") or payload.get("documentSource"),
            240,
        )
    if "documento_id" in payload or "documentoId" in payload:
        next_payment["documento_id"] = _short(payload.get("documento_id") or payload.get("documentoId"), 80)
    for existing_key in list(payments.keys()):
        if existing_key != normalized_kind and _normalise_payment_kind(existing_key) == normalized_kind:
            payments.pop(existing_key, None)
    payments[normalized_kind] = next_payment
    linked_proforma = _sync_linked_proforma_payment(
        get_fatturazione=get_fatturazione,
        payment=next_payment,
        status=status,
        date_iso=date_iso,
    )
    fid = _text(getattr(fascicolo, "id", id_fasc))
    if hasattr(repo, "aggiorna"):
        fascicolo = repo.aggiorna(fid, pagamenti=payments)
    else:
        setattr(fascicolo, "pagamenti", payments)
        saver = getattr(repo, "_salva", None)
        if callable(saver):
            saver()
    summary = payment_summary_for_fascicolo(fascicolo)
    return {
        "ok": True,
        "message": f"Voce economica aggiornata: {PAYMENT_KIND_LABELS[normalized_kind]}.",
        "payment": summary["items"][normalized_kind],
        "paymentSummary": summary,
        "fascicolo": {"id": fid},
        "linkedProforma": linked_proforma,
    }, 200


def update_react_fascicolo_deposit_value(
    *,
    get_fascicoli: Callable[[], Any],
    id_fasc: str,
    payload: dict[str, Any],
    actor: str = "",
) -> tuple[dict[str, Any], int]:
    repo = get_fascicoli()
    fascicolo = _resolve_fascicolo(repo, id_fasc)
    if not fascicolo:
        return {"ok": False, "message": "Fascicolo non trovato.", "errors": {"fascicolo": "Fascicolo non trovato."}}, 404
    raw_value = payload.get("valore_causa") if "valore_causa" in payload else payload.get("value")
    value = _payment_amount_value(raw_value)
    raw_clean = _text(raw_value)
    if value is None and raw_clean not in {"0", "0,00", "0.00"}:
        return {
            "ok": False,
            "message": "Inserisci un valore della causa valido.",
            "errors": {"valore_causa": "Valore della causa non valido."},
        }, 400
    value = 0.0 if value is None else value
    fid = _text(getattr(fascicolo, "id", id_fasc))
    if not hasattr(repo, "aggiorna"):
        return {"ok": False, "message": "Aggiornamento del fascicolo non disponibile."}, 409
    repo.aggiorna(fid, valore_causa=value)
    return {
        "ok": True,
        "message": f"Valore della causa aggiornato a {format_euro_it(value)}.",
        "fascicolo": {"id": fid, "valoreCausa": value, "updatedBy": _text(actor, "Operatore")},
    }, 200


def _sync_linked_proforma_payment(
    *,
    get_fatturazione: Callable[[], Any] | None,
    payment: dict[str, Any],
    status: str,
    date_iso: str,
) -> dict[str, Any]:
    proforma_id = _text(payment.get("proforma_id") or payment.get("proformaId"))
    if status != "pagato" or not proforma_id or not callable(get_fatturazione):
        return {}
    try:
        from pct.fatturazione import StatoParcella

        manager = get_fatturazione()
        item = manager.get(proforma_id)
        if not item:
            return {"ok": False, "id": proforma_id, "message": "Proforma collegata non trovata."}
        method = _text(payment.get("metodo") or "Bonifico bancario")
        if (_enum_value(getattr(item, "stato", "")).upper() != "PAGATA"
                or (date_iso and _text(getattr(item, "data_pagamento", "")) != date_iso)
                or _text(getattr(item, "metodo_pagamento", "")) != method):
            manager.cambia_stato(
                proforma_id, StatoParcella.PAGATA, data_pagamento=date_iso or None,
                metodo_pagamento=method,
            )
        updated = manager.get(proforma_id)
        return {
            "ok": True,
            "id": proforma_id,
            "state": _enum_value(getattr(updated, "stato", "")),
            "number": _text(getattr(updated, "numero", "")),
        }
    except Exception:
        return {
            "ok": False,
            "id": proforma_id,
            "message": "Proforma collegata non aggiornata automaticamente.",
        }


def _parcelle_by_fascicolo(get_fatturazione: Callable[[], Any] | None) -> dict[str, list[Any]]:
    if not callable(get_fatturazione):
        return {}
    manager = _safe("fatturazione", get_fatturazione, None)
    if manager is None or not callable(getattr(manager, "tutte", None)):
        return {}
    rows = _safe("fatturazione_tutte", lambda: list(manager.tutte()), [])
    out: dict[str, list[Any]] = {}
    for item in rows:
        fid = _text(getattr(item, "id_fascicolo", ""))
        if fid:
            out.setdefault(fid, []).append(item)
    return out


def _fascicolo_auto_proforma_amount(fascicolo: Any) -> tuple[float | None, str]:
    payments = dict(getattr(fascicolo, "pagamenti", {}) or {})
    for kind, label in (
        ("parcella", "importo Parcella confermato dall’avvocato"),
        ("liquidazione_giudice", "liquidazione del giudice confermata dall’avvocato"),
    ):
        source = _payment_source_for_kind(payments, kind)
        amount = _payment_amount_value(source.get("importo") if isinstance(source, dict) else None)
        if amount is not None and amount > 0:
            return float(amount), label
    for attr, label in (
        ("compenso_pattuito", "compenso pattuito nel fascicolo"),
        ("valore_preventivato", "valore preventivato nel fascicolo"),
    ):
        amount = _payment_amount_value(getattr(fascicolo, attr, None))
        if amount is not None and amount > 0:
            return float(amount), label
    return None, ""


def _requested_proforma_basis(payload: dict[str, Any] | None) -> tuple[dict[str, Any] | None, str]:
    if not isinstance(payload, dict) or "basis" not in payload:
        return None, ""
    raw = payload.get("basis")
    if not isinstance(raw, dict):
        return None, "La base economica indicata non è valida."
    kind = _normalise_payment_kind(raw.get("sourceKind") or raw.get("source_kind") or raw.get("kind"))
    if kind not in {"parcella", "liquidazione_giudice"}:
        return None, "Seleziona Parcella o Liquidazione giudice come fonte dell’importo."
    amount = _payment_amount_value(raw.get("importo") if "importo" in raw else raw.get("amount"))
    if amount is None or amount <= 0:
        return None, "Inserisci un importo maggiore di zero prima di generare la proforma."
    return {
        "kind": kind,
        "status": _normalise_payment_status(raw.get("status") or raw.get("stato"), default=PAYMENT_DEFAULT_STATUS[kind]),
        "importo": amount,
        "dataPagamento": _text(raw.get("dataPagamento") or raw.get("data_pagamento") or raw.get("date")),
        "metodo": _text(raw.get("metodo") or raw.get("method")),
        "note": _text(raw.get("note")),
    }, ""


def _create_review_proforma_from_fascicolo_amount(
    *,
    fascicoli_repository: Any,
    fatturazione_repository: Any,
    fascicolo: Any,
    amount: float,
    amount_source: str,
    actor: str,
) -> dict[str, Any]:
    fid = _text(getattr(fascicolo, "id", ""))
    id_cliente = _text(getattr(fascicolo, "id_cliente", ""))
    if not fid or not id_cliente or amount <= 0:
        return {"created": False, "reason": "Base economica o cliente mancanti."}
    try:
        from pct.fatturazione import VoceParcella
    except Exception as exc:
        return {"created": False, "reason": f"Modulo fatturazione non disponibile: {type(exc).__name__}."}
    oggi = oggi_rome()
    due = oggi + timedelta(days=30)
    title = _text(getattr(fascicolo, "titolo", "")) or _text(getattr(fascicolo, "oggetto", "")) or _rg(fascicolo)
    data = {
        "document": {
            "tipo_documento": "TD01",
            "tipo_documento_label": "Proforma",
            "numero_documento": "",
            "data_documento": oggi.isoformat(),
            "causale_oggetto": f"Bozza proforma da verificare - {title}",
            "documento_operativo": "PROFORMA",
            "fascicolo_label": title,
            "revisione_avvocato_richiesta": True,
        },
        "payment": {
            "modalita_pagamento": "MP05",
            "modalita_pagamento_label": "Bonifico",
            "modalita_pagamento_codice": "MP05",
            "data_decorrenza": due.isoformat(),
            "giorni_termini": "30",
            "importo_pagamento": "",
        },
        "presidio_economico": {
            "origin": "presidio_economico_fascicolo_definito",
            "amount_source": amount_source,
            "created_at": _now(),
            "review_required": True,
            "taxes_to_review": True,
        },
    }
    creator = getattr(fatturazione_repository, "crea", None)
    if not callable(creator):
        return {"created": False, "reason": "Repository fatturazione non scrivibile."}
    proforma = creator(
        id_cliente=id_cliente,
        id_fascicolo=fid,
        voci=[
            VoceParcella(
                descrizione=f"Compenso professionale da verificare ({amount_source})",
                quantita=1.0,
                prezzo_unitario=amount,
                tipo="ONORARIO",
            )
        ],
        creato_da=_text(actor, "IUSENTRA"),
        data_emissione=oggi.isoformat(),
        data_scadenza=due.isoformat(),
        applica_iva=False,
        applica_cassa=False,
        applica_ritenuta=False,
        applica_bollo=None,  # regola di legge (art. 13 Tariffa all. A D.P.R. 642/1972)
        percentuale_spese_generali=0.0,
        note=(
            "Bozza proforma generata automaticamente dal presidio economico; importo totale indicativo "
            "da visionare, completare fiscalmente e confermare dall'avvocato prima dell'emissione."
        ),
        origine="presidio_economico_fascicolo_definito",
        tipo_compenso="Bozza automatica da fascicolo definito",
        tipo_procedimento=_text(getattr(fascicolo, "tipo_procedimento", "")),
        valore_controversia=float(getattr(fascicolo, "valore_causa", 0.0) or 0.0),
        dati_personalizzati=data,
    )
    data["document"]["numero_documento"] = _text(getattr(proforma, "numero", ""))
    updater = getattr(fatturazione_repository, "aggiorna", None)
    if callable(updater):
        proforma = updater(_text(getattr(proforma, "id", "")), dati_personalizzati=data)
    payments = dict(getattr(fascicolo, "pagamenti", {}) or {})
    payments["parcella"] = {
        "kind": "parcella",
        "label": "Parcella",
        "status": "da_emettere",
        "previsto": True,
        "pagato": False,
        "importo": amount,
        "valuta": "EUR",
        "data_pagamento": oggi.isoformat(),
        "documento_fonte": amount_source,
        "origine": "Presidio economico automatico",
        "updated_by": _text(actor, "IUSENTRA"),
        "proforma_id": _text(getattr(proforma, "id", "")),
        "proforma_number": _text(getattr(proforma, "numero", "")),
        "note": "Bozza proforma automatica da visionare prima dell'emissione.",
    }
    if callable(getattr(fascicoli_repository, "aggiorna", None)):
        fascicoli_repository.aggiorna(fid, pagamenti=payments)
    return {
        "created": True,
        "proformaId": _text(getattr(proforma, "id", "")),
        "proformaNumber": _text(getattr(proforma, "numero", "")),
        "amount": amount,
        "amountLabel": _euro(amount),
    }


def _ensure_auto_proforma_for_fascicolo(
    *,
    fascicoli_repository: Any,
    fatturazione_repository: Any,
    fascicolo: Any,
    actor: str = "IUSENTRA",
) -> dict[str, Any]:
    fid = _text(getattr(fascicolo, "id", ""))
    if not fid or not _fascicolo_is_defined(fascicolo):
        return {"status": "skipped", "reason": "Fascicolo non definito."}
    existing = [
        item
        for item in _safe("parcelle_fascicolo", lambda: list(fatturazione_repository.per_fascicolo(fid)), [])
        if _parcella_is_active(item)
    ]
    if existing:
        return {"status": "existing", "count": len(existing)}
    evidence = _importi_dall_archivio(fascicolo, getattr(fascicolo, "pagamenti", {}) or {})
    if any(voce.get("richiedeConferma") for voce in evidence.values()):
        return {"status": "missing_basis", "reason": "Importi discordanti: verifica le fonti prima di preparare la proforma."}
    # Registro delle letture: la proforma automatica rileggeva i PDF dal disco
    # ogni quindici minuti, per sempre. Se l'inventario del fascicolo e' lo
    # stesso dell'ultimo giro non c'e' nulla di nuovo da cui trarre una proforma.
    registro_proforma = _registro_letture_fascicolo(fascicolo, "proforma_automatica")
    if registro_proforma.get("invariato"):
        return {"status": "unchanged", "reason": "Nessun documento nuovo dall'ultima lettura per la proforma.", "readComplete": True}
    try:
        from pct.fascicolo_sentenza_economica import apply_sentenza_tribunale_automation
    except Exception:
        apply_sentenza_tribunale_automation = None
    if callable(apply_sentenza_tribunale_automation):
        payment_documents = _document_candidates_for_hints(
            fascicolo,
            lambda text, metadata: _document_may_contain_sentenza_economica(text, metadata),
            metadata_matcher=lambda metadata: _document_metadata_may_contain_sentenza_economica(metadata),
            fallback_all=False,
        )
        payment_documents = _rank_sentenza_economica_documents(fascicolo, payment_documents)
        texts = _document_ai_texts_for_fascicolo(fascicolo, documents=payment_documents)
        missing_texts = [
            _document_id(doc) for doc in payment_documents
            if _document_id(doc) and not texts.get(_document_id(doc))
        ]
        for document_id, text in texts.items():
            metadata = _document_metadata_for_id(fascicolo, document_id)
            if not _document_may_contain_sentenza_economica(text, metadata):
                continue
            from web.services.proforma_da_sentenza import ricevuta_contributo_verificata

            outcome = apply_sentenza_tribunale_automation(
                fascicoli_repository=fascicoli_repository,
                fatturazione_repository=fatturazione_repository,
                fascicolo_id=fid,
                text=text,
                document_metadata=metadata,
                actor=actor,
                proforma_requested=True,
                regime_fiscale=_regime_fiscale_studio(),
                riscontro_contributo=lambda: ricevuta_contributo_verificata(fascicolo),
            )
            if "ricevuta_contributo_incluso_da_collegare" in outcome.extraction.warnings:
                return {"status": "missing_basis", "reason": "La sentenza include il contributo unificato. Serve la ricevuta corrispondente."}
            if outcome.extraction.discordanze:
                return {"status": "missing_basis", "reason": "La sentenza contiene importi da verificare; nessuna proforma creata."}
            if _text(getattr(outcome, "proforma_id", "")):
                _segna_registro_letture_fascicolo(registro_proforma, esito={"proforma": _text(getattr(outcome, "proforma_id", ""))})
                return {
                    "status": "created",
                    "source": "sentenza",
                    "proformaId": _text(getattr(outcome, "proforma_id", "")),
                    "proformaNumber": _text(getattr(outcome, "proforma_number", "")),
                    "message": _text(getattr(outcome, "message", "")),
                }
    if callable(apply_sentenza_tribunale_automation) and missing_texts:
        # Il motore documentale acquisisce il contenuto. Il consumatore riprova
        # senza registrare come conclusa una lettura ancora assente.
        return {"status": "waiting_for_reading", "reason": "Lettura documentale centrale non ancora disponibile.", "documentIds": missing_texts, "readComplete": False}
    _segna_registro_letture_fascicolo(registro_proforma, esito={"proforma": ""})
    amount, amount_source = _fascicolo_auto_proforma_amount(fascicolo)
    if amount is not None:
        created = _create_review_proforma_from_fascicolo_amount(
            fascicoli_repository=fascicoli_repository,
            fatturazione_repository=fatturazione_repository,
            fascicolo=fascicolo,
            amount=amount,
            amount_source=amount_source,
            actor=actor,
        )
        if created.get("created"):
            return {"status": "created", "source": "fascicolo", **created}
    return {"status": "missing_basis", "reason": "Nessuna sentenza/importo utile per creare una bozza proforma."}


def _spese_lette_dalla_sentenza(fascicolo: Any) -> list[dict[str, Any]]:
    """Le spese regolate dalla sentenza della causa, dall'archivio delle letture (nessuna lettura del PDF)."""
    try:
        from web.services.fascicolo_conto_economico_runtime import sentenze_dall_archivio

        return sentenze_dall_archivio(fascicolo)
    except Exception:
        return []


def generate_react_fascicolo_proforma(
    *,
    get_fascicoli: Callable[[], Any],
    get_fatturazione: Callable[[], Any],
    get_clienti: Callable[[], Any],
    get_utenti: Callable[[], Any],
    get_preventivi: Callable[[], Any] | None,
    current_user: Any,
    id_fasc: str,
    payload: dict[str, Any] | None,
    config: dict[str, Any],
    actor: str = "IUSENTRA",
    ip_address: str = "",
) -> tuple[dict[str, Any], int]:
    """Genera o riapre la proforma collegata usando i dati economici persistiti."""

    fascicoli_repository = get_fascicoli()
    fascicolo = _resolve_fascicolo(fascicoli_repository, id_fasc)
    if fascicolo is None:
        return {
            "ok": False,
            "message": "Fascicolo non trovato.",
            "errors": {"fascicolo": "Il fascicolo non è disponibile nello studio."},
        }, 404
    economic_summary = payment_summary_for_fascicolo(fascicolo)
    from web.services.proforma_da_sentenza import dati_base_dalla_sentenza, voci_che_bloccano

    requested_basis, basis_error = _requested_proforma_basis(payload)
    if basis_error:
        return {"ok": False, "message": basis_error, "errors": {"importo": basis_error}}, 400
    amount, amount_source = _fascicolo_auto_proforma_amount(fascicolo)
    payments = getattr(fascicolo, "pagamenti", {}) or {}
    parcella = _payment_source_for_kind(payments, "parcella")
    liquidazione = _payment_source_for_kind(payments, "liquidazione_giudice")
    parcella_salvata = _payment_amount_value(parcella.get("importo")) or 0
    from pct.fascicolo_sentenza_economica import ORIGIN as ORIGINE_SENTENZA

    base = dati_base_dalla_sentenza(fascicolo) or {}
    sentenza_amount = base.get("importo")
    sentenza_source = base.get("descrizione", "")
    liquidazione_persistita = _payment_amount_value(liquidazione.get("importo"))
    liquidazione_da_sentenza = (
        liquidazione.get("origine") == ORIGINE_SENTENZA
        and liquidazione_persistita == sentenza_amount
    )
    base_da_sentenza = (
        sentenza_amount is not None and parcella_salvata <= 0
        and (liquidazione_da_sentenza or not _raw_payment_is_manual(liquidazione))
        and (requested_basis is None or requested_basis["kind"] == "liquidazione_giudice")
    )
    if base_da_sentenza:
        amount, amount_source = sentenza_amount, sentenza_source
    bloccanti = voci_che_bloccano(economic_summary["items"], base_da_sentenza=base_da_sentenza)
    if bloccanti:
        from web.services.react_fatturazione_bridge import _is_proforma

        existing = next((item for item in get_fatturazione().per_fascicolo(_text(fascicolo.id))
                         if _enum_value(getattr(item, "stato", "")).upper() != "ANNULLATA" and _is_proforma(item)), None)
        if existing is not None:
            return {"ok": True, "message": "Proforma esistente conservata; verifica le discordanze prima di modificarla.",
                    "proformaId": _text(existing.id), "paymentSummary": economic_summary,
                    "redirectHref": f"/fatturazione?id_documento={quote(_text(existing.id), safe='')}"}, 200
        return {"ok": False, "message": (
                    "Apri Economia → Preventivo, conferimento e controlli economici → Apri presidio economico. "
                    "Verifica la fonte o correggi e salva la voce prima di preparare la proforma. "
                    + ". ".join(voce.rstrip(".") for voce in bloccanti) + "."
                ), "errors": {}, "paymentSummary": economic_summary}, 409
    if amount is not None and requested_basis is not None:
        requested_amount = float(requested_basis["importo"])
        if abs(float(amount) - requested_amount) > 0.009:
            return {
                "ok": False,
                "message": "I dati economici sono cambiati mentre il pannello era aperto. Ricarica la pagina e controlla l’importo prima di creare la proforma.",
                "errors": {"importo": "Importo non allineato ai dati salvati del fascicolo."},
            }, 409
    if amount is None and requested_basis is not None:
        saved, saved_status = update_react_fascicolo_payment(
            get_fascicoli=lambda: fascicoli_repository,
            get_fatturazione=get_fatturazione,
            id_fasc=id_fasc,
            kind=_text(requested_basis.get("kind")),
            payload=requested_basis,
            actor=actor,
        )
        if not saved.get("ok"):
            return saved, saved_status
        fascicolo = _resolve_fascicolo(fascicoli_repository, id_fasc)
        amount, amount_source = _fascicolo_auto_proforma_amount(fascicolo)
    if amount is None or amount <= 0:
        return {
            "ok": False,
            "message": "Inserisci l’importo nella voce Parcella e salva per generare la proforma.",
            "errors": {"importo": "Importo Parcella obbligatorio."},
        }, 400

    from web.services.react_fatturazione_bridge import create_react_fascicolo_proforma

    esborsi_inclusi = base.get("esborsi_inclusi") if base_da_sentenza else None
    if esborsi_inclusi and base.get("esborsi_contributo"):
        from web.services.proforma_da_sentenza import ricevuta_contributo_verificata

        if ricevuta_contributo_verificata(fascicolo).get("importo") != esborsi_inclusi:
            return {"ok": False, "message": "La sentenza include il contributo unificato. Collega la ricevuta corrispondente per preparare la proforma.",
                    "errors": {"contributo_unificato": "Ricevuta del contributo unificato da collegare."}}, 409

    result, status = create_react_fascicolo_proforma(
        get_fatturazione=get_fatturazione,
        get_clienti=get_clienti,
        get_fascicoli=get_fascicoli,
        get_utenti=get_utenti,
        get_preventivi=get_preventivi,
        current_user=current_user,
        fascicolo=fascicolo,
        amount=amount,
        amount_source=amount_source,
        **({"esborsi_inclusi": esborsi_inclusi} if esborsi_inclusi else {}),
        config=config,
        ip_address=ip_address,
    )
    if not result.get("ok"):
        return result, status

    item = result.get("item") if isinstance(result.get("item"), dict) else {}
    proforma_id = _text(item.get("id"))
    proforma_number = _text(item.get("number"))
    if not proforma_id:
        return {
            "ok": False,
            "message": "Proforma non verificata nell’archivio fatturazione.",
            "errors": {"persistence": "Identificativo del documento mancante."},
        }, 500

    linked_proforma = next((
        item for item in get_fatturazione().per_fascicolo(id_fasc)
        if _text(getattr(item, "id", "")) == proforma_id
    ), None)
    if linked_proforma is None:
        return {"ok": False, "message": "Documento economico non trovato nel fascicolo: collegamento non confermato."}, 409
    amount = round(float(linked_proforma.netto_a_pagare), 2)
    payments = dict(getattr(fascicolo, "pagamenti", {}) or {})
    previous_raw = _payment_source_for_kind(payments, "parcella")
    previous = _payment_item("parcella", previous_raw, _text(getattr(fascicolo, "id", id_fasc)))
    history = list(previous_raw.get("history") or previous_raw.get("storico") or [])
    history.append({
        "at": _now(),
        "by": _text(actor, "Operatore"),
        "fromStatus": previous.get("status"),
        "toStatus": "da_emettere",
        "fromImporto": previous.get("importo"),
        "toImporto": amount,
        "note": f"Proforma {proforma_number or proforma_id} collegata.",
    })
    next_payment = dict(previous_raw)
    next_payment.update({
        "kind": "parcella",
        "label": "Parcella",
        "status": "da_emettere",
        "previsto": True,
        "pagato": False,
        "importo": amount,
        "valuta": "EUR",
        "documento_fonte": amount_source,
        "origine": "Controllo economico del fascicolo",
        "updated_at": _now(),
        "updated_by": _text(actor, "Operatore"),
        "proforma_id": proforma_id,
        "proforma_number": proforma_number,
        "history": history[-25:],
    })
    payments["parcella"] = next_payment
    try:
        if not callable(getattr(fascicoli_repository, "aggiorna", None)):
            raise RuntimeError("Repository fascicoli non scrivibile.")
        fascicolo = fascicoli_repository.aggiorna(
            _text(getattr(fascicolo, "id", id_fasc)),
            pagamenti=payments,
        )
    except Exception:
        if not result.get("existing"):
            try:
                get_fatturazione().elimina(proforma_id)
            except Exception:
                pass
        return {
            "ok": False,
            "message": "Proforma non collegata al fascicolo; l’operazione è stata annullata.",
            "errors": {"fascicolo": "Salvataggio del collegamento non riuscito."},
        }, 500

    parcelle = _safe(
        "parcelle_fascicolo",
        lambda: list(get_fatturazione().per_fascicolo(_text(getattr(fascicolo, "id", id_fasc)))),
        [],
    )
    summary = payment_summary_for_fascicolo(fascicolo, parcelle=parcelle)
    redirect_href = _text(result.get("redirect_href")) or f"/fatturazione?id_documento={quote(proforma_id, safe='')}"
    return {
        **result,
        "ok": True,
        "proformaId": proforma_id,
        "proformaNumber": proforma_number,
        "redirectHref": redirect_href,
        "paymentSummary": summary,
    }, 200


def _ensure_contributo_unificato_for_fascicolo(
    *,
    fascicoli_repository: Any,
    fascicolo: Any,
    actor: str = "IUSENTRA",
    persist: bool = True,
    force_revalidate: bool = False,
) -> dict[str, Any]:
    fid = _text(getattr(fascicolo, "id", ""))
    if not fid:
        return {"status": "skipped", "reason": "Fascicolo senza ID."}
    payments = dict(getattr(fascicolo, "pagamenti", {}) or {})
    needs_cu_value = _payment_source_needs_automatic_value(payments, "contributo_unificato")
    marker = _presidio_documentale_marker(payments)
    marker_current = _presidio_documentale_marker_is_current(fascicolo, payments)
    force_revalidate_auto = force_revalidate or (
        _text(marker.get("analysisVersion") or marker.get("analysis_version"))
        != ECONOMIC_DOCUMENT_ANALYSIS_VERSION
        or not marker_current
        or _text(marker.get("economicFactsFingerprint")) != _economic_archive_fingerprint(fascicolo)
    )
    if marker_current and not force_revalidate_auto:
        if needs_cu_value and _presidio_documentale_has_unresolved_kind(marker, "contributo_unificato"):
            return {"status": "missing_current", "analysisUpdated": False}
        # Questo marker prova la proiezione economica delle evidenze SQL.
        # Il suo inventario parziale non misura le letture del motore centrale:
        # non dedurre nuovi documenti pendenti da readDocuments del presidio.
        return {"status": "existing", "analysisUpdated": False}
    documenti_da_leggere = _presidio_documenti_da_leggere(fascicolo, marker)
    # Il presidio non legge: proietta l'archivio. Se restano documenti che
    # l'archivio non ha ancora letto, dentro la richiesta dell'avvocato si
    # chiede ai motori di leggerli in sfondo (il clic non resta senza effetto);
    # nel giro periodico non serve: la lettura automatica dello scheduler li
    # prende da sola, una volta sola (registro delle letture).
    #
    # Le voci economiche si proiettano sui pagamenti reali del fascicolo: una
    # voce assente va alimentata dall'archivio (liquidazione e spese lette da
    # una sentenza), una voce «non prevista» decisa dall'avvocato resta tale.
    if needs_cu_value and documenti_da_leggere and not _indicizzazione_consentita_qui():
        _avvia_lettura_archivio_in_sfondo(fascicolo)
    letture: dict[str, dict[str, Any]] = {}
    automatic_sources = _automatic_payment_sources_for_fascicolo(
        fascicolo,
        payments,
        allow_full_document_scan=True,
        allow_document_extraction=False,
        force_revalidate_auto=force_revalidate_auto,
        read_collector=letture,
    )
    automatic = automatic_sources.get("contributo_unificato") if isinstance(automatic_sources, dict) else None
    unresolved_kinds: list[str] = []
    if needs_cu_value and not automatic:
        unresolved_kinds.append("contributo_unificato")
    marker = _build_presidio_documentale_marker(
        fascicolo,
        actor=actor,
        automatic_sources=automatic_sources if isinstance(automatic_sources, dict) else {},
        status="aggiornato",
        reason="Presidio documentale eseguito: lettura, classificazione e dati salvati nel fascicolo.",
        previous_marker=marker,
        read_documents=letture,
    )
    if unresolved_kinds:
        marker["unresolvedKinds"] = unresolved_kinds
        marker["reason"] = (
            "Presidio documentale eseguito: nei documenti del fascicolo e nei documenti indicizzati in archivio centrale "
            "non risulta una ricevuta, un'autocertificazione di esenzione o un invito al pagamento "
            "del contributo unificato leggibile."
        )
    payments["_presidio_documentale"] = marker
    # Lo stesso inventario delle letture finisce nel registro delle letture, dove
    # l'avvocato lo vede insieme a OCR, indice e catalogo.
    _segna_registro_letture_fascicolo(
        _registro_letture_fascicolo(fascicolo, "presidio_economico"),
        esito={"stato": marker.get("status"), "documenti_letti": int(marker.get("readDocumentCount") or 0)},
        letti=list(letture.keys()),
    )
    updater = getattr(fascicoli_repository, "aggiorna", None)
    if persist and not callable(updater):
        return {"status": "error", "reason": "Repository fascicoli non scrivibile.", "analysisUpdated": False}
    if not isinstance(automatic_sources, dict) or not automatic_sources:
        _apply_presidio_payments_to_fascicolo(fascicolo, payments)
        if persist:
            updater(fid, pagamenti=payments)
        return {"status": "missing" if unresolved_kinds else "marked", "analysisUpdated": True}
    updated_kinds: list[str] = []
    updated_payments: dict[str, dict[str, Any]] = {}
    for source_kind, automatic_payment in automatic_sources.items():
        kind = _normalise_payment_kind(source_kind)
        if kind not in PAYMENT_KINDS or not isinstance(automatic_payment, dict):
            continue
        raw_payment = _payment_source_for_kind(payments, kind)
        merged = _merge_auto_payment_source(
            raw_payment,
            automatic_payment,
            kind=kind,
            replace_automatic=force_revalidate_auto,
        )
        if merged == raw_payment:
            continue
        merged.setdefault("kind", kind)
        merged.setdefault("label", PAYMENT_KIND_LABELS.get(kind, kind.replace("_", " ").title()))
        merged["updated_by"] = _text(actor, "IUSENTRA")
        merged["updated_at"] = _now()
        history = list(raw_payment.get("history") or raw_payment.get("storico") or []) if isinstance(raw_payment, dict) else []
        history.append(
            {
                "at": merged["updated_at"],
                "by": _text(actor, "IUSENTRA"),
                "fromStatus": _normalise_payment_status(raw_payment.get("status") or raw_payment.get("stato"), default=""),
                "toStatus": _normalise_payment_status(merged.get("status") or merged.get("stato"), default=""),
                "fromImporto": raw_payment.get("importo") if isinstance(raw_payment, dict) else None,
                "toImporto": merged.get("importo"),
                "note": "Dato economico consolidato automaticamente dai documenti del fascicolo.",
                "origine": _text(merged.get("origine") or "Document AI / fascicolo"),
            }
        )
        merged["history"] = history[-25:]
        payments[kind] = merged
        updated_kinds.append(kind)
        updated_payments[kind] = merged
    if not updated_kinds:
        _apply_presidio_payments_to_fascicolo(fascicolo, payments)
        if persist:
            updater(fid, pagamenti=payments)
        return {"status": "existing", "analysisUpdated": True}
    _apply_presidio_payments_to_fascicolo(fascicolo, payments)
    if persist:
        updater(fid, pagamenti=payments)
    merged_cu = updated_payments.get("contributo_unificato") or _payment_source_for_kind(payments, "contributo_unificato")
    return {
        "status": "updated" if "contributo_unificato" in updated_kinds else "economic_updated",
        "amount": _payment_amount_value(merged_cu.get("importo")),
        "statusValue": _normalise_payment_status(merged_cu.get("status") or merged_cu.get("stato"), default=""),
        "source": _payment_source_document_label(merged_cu),
        "updatedKinds": updated_kinds,
        "analysisUpdated": True,
    }


def _apply_presidio_payments_to_fascicolo(fascicolo: Any, payments: dict[str, Any]) -> None:
    try:
        setattr(fascicolo, "pagamenti", payments)
        if hasattr(fascicolo, "modificato_il"):
            setattr(fascicolo, "modificato_il", datetime.now().isoformat())
    except Exception:
        pass


def _ensure_fascicolo_definito_from_economics(
    *,
    fascicoli_repository: Any,
    fascicolo: Any,
    actor: str = "IUSENTRA",
    persist: bool = True,
) -> dict[str, Any]:
    fid = _text(getattr(fascicolo, "id", ""))
    if not fid:
        return {"updated": False, "reason": "Fascicolo senza ID."}
    current = _enum_upper(getattr(fascicolo, "stato", ""))
    if current not in {"APERTO", "IN_CORSO"}:
        return {"updated": False, "reason": "Stato non modificabile dal presidio economico."}
    payments = dict(getattr(fascicolo, "pagamenti", {}) or {})
    liquidazione = _payment_item("liquidazione_giudice", _payment_source_for_kind(payments, "liquidazione_giudice"), fid)
    parcella = _payment_item("parcella", _payment_source_for_kind(payments, "parcella"), fid)
    if liquidazione.get("status") != "pagato" or parcella.get("status") != "da_emettere":
        return {"updated": False, "reason": "Regola economica non soddisfatta."}
    note = "Definito automaticamente: liquidazione pagata e parcella da emettere."
    if persist and hasattr(fascicoli_repository, "cambia_stato"):
        fascicoli_repository.cambia_stato(
            fid,
            StatoFascicolo.DEFINITO,
            note=note,
            avvocato=_text(actor, "IUSENTRA"),
        )
        return {"updated": True, "status": "definito"}
    previous = _enum_value(getattr(fascicolo, "stato", "")) or current
    try:
        setattr(fascicolo, "stato", StatoFascicolo.DEFINITO)
        if hasattr(fascicolo, "data_chiusura") and not _text(getattr(fascicolo, "data_chiusura", "")):
            setattr(fascicolo, "data_chiusura", date.today().isoformat())
        from pct.avanzamento_storico import transizione_gia_registrata

        if hasattr(fascicolo, "avanzamento") and not transizione_gia_registrata(
            getattr(fascicolo, "avanzamento", []) or [], previous, StatoFascicolo.DEFINITO.value, note
        ):
            avanzamento = list(getattr(fascicolo, "avanzamento", []) or [])
            avanzamento.append(
                AvanzamentoPratica(
                    data=datetime.now().isoformat(),
                    descrizione=f"Stato cambiato da {previous} a {StatoFascicolo.DEFINITO.value}",
                    stato_precedente=previous,
                    stato_nuovo=StatoFascicolo.DEFINITO.value,
                    note=note,
                    avvocato=_text(actor, "IUSENTRA"),
                )
            )
            setattr(fascicolo, "avanzamento", avanzamento)
        if hasattr(fascicolo, "modificato_il"):
            setattr(fascicolo, "modificato_il", datetime.now().isoformat())
    except Exception:
        return {"updated": False, "reason": "Aggiornamento stato non riuscito."}
    return {"updated": True, "status": "definito"}


def run_react_fascicoli_economic_presidio(
    *,
    get_fascicoli: Callable[[], Any],
    get_fatturazione: Callable[[], Any],
    actor: str = "IUSENTRA",
    limit: int = 500,
    prepare_proformas: bool = False,
    fascicolo_ids: list[str] | None = None,
) -> dict[str, Any]:
    fascicoli_repository = get_fascicoli()
    fatturazione_repository = get_fatturazione()
    if fascicolo_ids is None:
        fascicoli = _safe("fascicoli_presidio_economico", lambda: list(fascicoli_repository.tutti(archiviati=True)), [])
    else:
        fascicoli = [fascicoli_repository.get(fid) for fid in dict.fromkeys(fascicolo_ids)]
        if any(item is None for item in fascicoli):
            return {"ok": False, "message": "Uno dei fascicoli richiesti non è disponibile per questo studio."}

    def presidio_priority(item: Any) -> tuple[int, int, str, str]:
        payments = getattr(item, "pagamenti", {}) or {}
        marker = _presidio_documentale_marker(payments)
        marker_status = _text(marker.get("status") or marker.get("stato")).casefold()
        is_current = _presidio_documentale_marker_is_current(item, payments)
        return (
            1 if is_current else 0,
            0 if marker_status == "stale" else 1,
            _text(marker.get("updated_at") or marker.get("updatedAt")),
            _text(getattr(item, "id", "")),
        )

    # Un limite di batch non deve bloccare per sempre i fascicoli in fondo
    # all'elenco: i documenti nuovi o mai analizzati vengono sempre per primi.
    fascicoli = sorted(fascicoli, key=presidio_priority)
    document_analysis_candidates = sum(
        1
        for fascicolo in fascicoli
        if not _presidio_documentale_marker_is_current(
            fascicolo,
            getattr(fascicolo, "pagamenti", {}) or {},
        )
    )
    created: list[dict[str, Any]] = []
    existing = 0
    missing_basis = 0
    skipped = 0
    processed = 0
    contributi_checked = 0
    contributi_updated = 0
    contributi_missing = 0
    document_analysis_updated = 0
    status_defined_updated = 0
    batch_save_payments = callable(getattr(fascicoli_repository, "_salva", None))
    payments_save_pending = False
    # Si salvano solo i fascicoli toccati dal presidio: riscrivere l'intera tabella
    # dalla fotografia iniziale cancellerebbe le modifiche fatte nel frattempo
    # dagli avvocati o dagli altri presìdi.
    da_salvare: dict[str, Any] = {}

    def salva_toccati() -> None:
        salva_parziale = getattr(fascicoli_repository, "_salva_fascicoli_parziale", None)
        if callable(salva_parziale):
            if da_salvare:
                salva_parziale(list(da_salvare.values()), rigenera_mirror=False)
        else:
            getattr(fascicoli_repository, "_salva")()
        da_salvare.clear()

    for fascicolo in fascicoli:
        if limit and contributi_checked >= limit:
            break
        contributi_checked += 1
        cu_result = _ensure_contributo_unificato_for_fascicolo(
            fascicoli_repository=fascicoli_repository,
            fascicolo=fascicolo,
            actor=actor,
            persist=not batch_save_payments,
        )
        cu_status = _text(cu_result.get("status"))
        if cu_status == "updated":
            contributi_updated += 1
        elif cu_status == "missing":
            contributi_missing += 1
        if cu_result.get("analysisUpdated") or cu_status == "updated":
            da_salvare[_text(getattr(fascicolo, "id", ""))] = fascicolo
        if cu_result.get("analysisUpdated"):
            document_analysis_updated += 1
            payments_save_pending = payments_save_pending or batch_save_payments
        status_result = _ensure_fascicolo_definito_from_economics(
            fascicoli_repository=fascicoli_repository,
            fascicolo=fascicolo,
            actor=actor,
            persist=not batch_save_payments,
        )
        if status_result.get("updated"):
            da_salvare[_text(getattr(fascicolo, "id", ""))] = fascicolo
            status_defined_updated += 1
            payments_save_pending = payments_save_pending or batch_save_payments
        if payments_save_pending and batch_save_payments and (
            cu_status == "updated"
            or status_result.get("updated")
            or document_analysis_updated % 25 == 0
        ):
            salva_toccati()
            payments_save_pending = False
        if not _fascicolo_is_defined(fascicolo):
            skipped += 1
            continue
        processed += 1
        if not prepare_proformas:
            skipped += 1
            continue
        result = _ensure_auto_proforma_for_fascicolo(
            fascicoli_repository=fascicoli_repository,
            fatturazione_repository=fatturazione_repository,
            fascicolo=fascicolo,
            actor=actor,
        )
        status = _text(result.get("status"))
        if status == "created":
            created.append({
                "fascicoloId": _text(getattr(fascicolo, "id", "")),
                "ref": _rg(fascicolo),
                "client": _fascicolo_client_label(fascicolo),
                **result,
            })
        elif status == "existing":
            existing += 1
        elif status == "missing_basis":
            missing_basis += 1
        else:
            skipped += 1
    if payments_save_pending and batch_save_payments:
        salva_toccati()
    document_analysis_pending = sum(
        1
        for fascicolo in fascicoli
        if not _presidio_documentale_marker_is_current(
            fascicolo,
            getattr(fascicolo, "pagamenti", {}) or {},
        )
    )
    return {
        "ok": True,
        "source": "repository_reali",
        "generatedAt": _now(),
        "message": (
            f"Presidio economico completato: {len(created)} bozze proforma create, "
            f"{existing} fascicoli già coperti, {missing_basis} da integrare con sentenza/importo, "
            f"{contributi_updated} contributi unificati consolidati, "
            f"{status_defined_updated} fascicoli definiti dal controllo economico."
        ),
        "created": created,
        "createdCount": len(created),
        "existingCount": existing,
        "missingBasisCount": missing_basis,
        "processedDefined": processed,
        "contributiCheckedCount": contributi_checked,
        "contributiUpdatedCount": contributi_updated,
        "contributiMissingCount": contributi_missing,
        "documentAnalysisUpdatedCount": document_analysis_updated,
        "documentAnalysisCandidateCount": document_analysis_candidates,
        "documentAnalysisPendingCount": document_analysis_pending,
        "statusDefinedUpdatedCount": status_defined_updated,
        "skippedCount": skipped,
    }


# Stati modificabili inline dall'elenco fascicoli: chiave = valore frontend
# (lowercase), valore = enum di dominio. "da_archiviare" e' derivato e non
# viene accettato come target diretto.
_INLINE_STATUS_TARGETS = {
    "aperto": StatoFascicolo.APERTO,
    "in_corso": StatoFascicolo.IN_CORSO,
    "sospeso": StatoFascicolo.SOSPESO,
    "definito": StatoFascicolo.DEFINITO,
    "archiviato": StatoFascicolo.ARCHIVIATO,
}

_INLINE_STATUS_LABELS = {
    "aperto": "Aperto",
    "in_corso": "In corso",
    "sospeso": "Sospeso",
    "definito": "Definito",
    "archiviato": "Archiviato",
}


def update_react_fascicolo_status(
    *,
    get_fascicoli: Callable[[], Any],
    id_fasc: str,
    payload: dict[str, Any],
    actor: str = "",
    puo_archiviare: bool,
) -> tuple[dict[str, Any], int]:
    """Cambia lo stato dall'elenco fascicoli.

    ``puo_archiviare`` è il permesso «fascicoli.archivia»: serve sia per archiviare
    sia per riaprire un fascicolo archiviato. Il controllo usa lo stato già
    normalizzato e quello attuale del fascicolo, così nessuna grafia o riapertura
    lo aggira (art. 32 GDPR; conservazione del fascicolo archiviato).
    """
    raw = _text(payload.get("stato") or payload.get("status")).strip().lower().replace(" ", "_")
    target = _INLINE_STATUS_TARGETS.get(raw)
    if target is None:
        return {
            "ok": False,
            "message": "Stato fascicolo non riconosciuto.",
            "errors": {"stato": "Stato fascicolo non riconosciuto."},
        }, 400
    repo = get_fascicoli()
    fascicolo = _resolve_fascicolo(repo, id_fasc)
    if not fascicolo:
        return {"ok": False, "message": "Fascicolo non trovato.", "errors": {"fascicolo": "Fascicolo non trovato."}}, 404
    fid = _text(getattr(fascicolo, "id", id_fasc))
    previous = _status_for_filters(fascicolo)
    archiviato_ora = _enum_value(getattr(fascicolo, "stato", "")).upper() == StatoFascicolo.ARCHIVIATO.value
    if (target == StatoFascicolo.ARCHIVIATO or archiviato_ora) and previous != raw and not puo_archiviare:
        messaggio = (
            "Non hai il permesso per riaprire i fascicoli archiviati."
            if archiviato_ora
            else "Non hai il permesso per archiviare i fascicoli."
        )
        return {"ok": False, "message": messaggio, "errors": {"permission": messaggio}}, 403
    if previous == raw:
        return {
            "ok": True,
            "message": f"Stato già impostato su {_INLINE_STATUS_LABELS[raw]}.",
            "fascicolo": {"id": fid, "status": raw, "tone": _status_tone(target.value)},
        }, 200
    try:
        if target == StatoFascicolo.ARCHIVIATO and hasattr(repo, "archivia"):
            # Archiviare è un atto: crea l'archivio ZIP con documenti e metadati.
            fascicolo = repo.archivia(fid, avvocato=_text(actor, "Operatore"))
        elif target == StatoFascicolo.DEFINITO and hasattr(repo, "definisci"):
            fascicolo = repo.definisci(fid, note="Definito dall'elenco fascicoli", avvocato=_text(actor, "Operatore"))
        elif hasattr(repo, "cambia_stato"):
            fascicolo = repo.cambia_stato(
                fid,
                target,
                note="Aggiornato dall'elenco fascicoli",
                avvocato=_text(actor, "Operatore"),
            )
        else:
            setattr(fascicolo, "stato", target)
            saver = getattr(repo, "_salva", None)
            if callable(saver):
                saver()
    except Exception as exc:  # pragma: no cover - dipende dal repository concreto
        if has_app_context():
            current_app.logger.warning("Cambio stato fascicolo non completato per %s: %s", fid, exc)
        return {
            "ok": False,
            "message": "Cambio stato non riuscito. Controlla il fascicolo e riprova.",
            "errors": {"stato": "Cambio stato non riuscito."},
        }, 400
    return {
        "ok": True,
        "message": f"Stato aggiornato a {_INLINE_STATUS_LABELS[raw]}.",
        "fascicolo": {
            "id": fid,
            "status": _status_for_filters(fascicolo),
            "tone": _status_tone(target.value),
        },
    }, 200


def _bytes_label(value: Any) -> str:
    try:
        size = int(value or 0)
    except (TypeError, ValueError):
        size = 0
    if size <= 0:
        return ""
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{round(size / 1024)} KB"
    return f"{size / (1024 * 1024):.1f} MB".replace(".", ",")


def _status_tone(status: str) -> str:
    status = status.upper()
    if status == StatoFascicolo.IN_CORSO.value:
        return "success"
    if status == StatoFascicolo.DEFINITO.value:
        return "info"
    if status == StatoFascicolo.ARCHIVIATO.value:
        return "neutral"
    if status == StatoFascicolo.SOSPESO.value:
        return "orange"
    return "primary"


def _activity_tone(result: str) -> str:
    result = result.upper()
    if result == EsitoAttivita.FAVOREVOLE.value:
        return "success"
    if result == EsitoAttivita.PARZIALE.value:
        return "warning"
    if result == EsitoAttivita.SFAVOREVOLE.value:
        return "danger"
    if result == EsitoAttivita.RINVIATO.value:
        return "info"
    if result == EsitoAttivita.ANNULLATO.value:
        return "neutral"
    return "primary"


def _deadline_tone(scadenza: Any) -> str:
    priority = _enum_value(getattr(scadenza, "priorita", "")).upper()
    raw_date = _parse_date(getattr(scadenza, "data_scadenza", "") or getattr(scadenza, "data", ""))
    if raw_date and raw_date <= date.today():
        return "danger"
    if "CRITICA" in priority:
        return "danger"
    if "ALTA" in priority:
        return "warning"
    if "BASSA" in priority:
        return "success"
    return "primary"


def _status_for_filters(fascicolo: Any) -> str:
    stato = _enum_value(getattr(fascicolo, "stato", "")).upper()
    if stato == StatoFascicolo.DEFINITO.value and bool(getattr(fascicolo, "archivio_pronto", False)):
        return "da_archiviare"
    return stato.lower()


def _type_for_filters(fascicolo: Any) -> str:
    return _enum_value(getattr(fascicolo, "tipo", "ALTRO")).lower()


# Etichette italiane delle opzioni (mai «Iscrizione A Ruolo» o «Ctu» dal Title Case dell'enum).
_OPTION_LABELS = {
    "ISCRIZIONE_A_RUOLO": "Iscrizione a ruolo",
    "TERMINE_SCADENZA": "Termine o scadenza",
    "ACCESSO_ATTI": "Accesso agli atti",
    "CTU": "CTU",
    "SENTENZA_EMESSA": "Sentenza emessa",
    "COMUNICAZIONE_CANCELLERIA": "Comunicazione di cancelleria",
    "DEPOSITO_ATTI": "Deposito atti",
    "IN_ATTESA": "In attesa",
    "NON_APPLICABILE": "Non applicabile",
    "ATTO_GIUDIZIARIO": "Atto giudiziario",
    "DEPOSITO_PCT": "Deposito PCT",
    "IN_CORSO": "In corso",
}


def _option(value: Any) -> dict[str, str]:
    raw = _enum_value(value)
    label = _OPTION_LABELS.get(raw.upper())
    if not label:
        words = raw.replace("_", " ").lower()
        label = words[:1].upper() + words[1:]
    return {"value": raw, "label": label}


def _options() -> dict[str, list[dict[str, str]]]:
    return {
        "states": [_option(item) for item in StatoFascicolo],
        "documentTypes": [_option(item) for item in TipoDocumento],
        "activityTypes": [_option(item) for item in TipoAttivita],
        "activityResults": [_option(item) for item in EsitoAttivita],
    }


def _select_options(values: Iterable[Any]) -> list[dict[str, str]]:
    return [_option(value) for value in values]


def _rg(fascicolo: Any) -> str:
    return _text(getattr(fascicolo, "rg_completo", "")) or _text(getattr(fascicolo, "numero_rg", "")) or "n.d."


def _rg_missing(fascicolo: Any) -> bool:
    numero = _first_int(getattr(fascicolo, "numero_rg", ""))
    anno = _first_int(getattr(fascicolo, "anno_rg", ""))
    if numero and anno:
        return False
    snapshot = getattr(fascicolo, "source_snapshot", None)
    if isinstance(snapshot, dict) and bool(snapshot.get("rg_missing")):
        return True
    source_external_id = _text(getattr(fascicolo, "source_external_id", ""))
    if source_external_id.startswith("quickorganizer:"):
        return True
    tipo = _type_for_filters(fascicolo)
    return tipo in {"civile", "penale", "amministrativo", "tributario", "lavoro"} and _status_for_filters(fascicolo) != "archiviato"


def _rg_status_label(fascicolo: Any) -> str:
    snapshot = getattr(fascicolo, "source_snapshot", None)
    if isinstance(snapshot, dict):
        action = _text(snapshot.get("rg_action"))
        if action:
            return action
    return "Acquisire il numero di ruolo dal portale o da un provvedimento del fascicolo."


def _rg_source_label(fascicolo: Any) -> str:
    snapshot = getattr(fascicolo, "source_snapshot", None)
    if isinstance(snapshot, dict):
        source = _text(snapshot.get("rg_source"))
        if source.startswith("AGENDA."):
            return "Manca anche nell'agenda importata"
        if source.startswith("PRATICHE."):
            return "Manca nei dati pratica importati"
        if source:
            return "Dato processuale assente"
    return "Dato processuale da completare"


def _ruolo_dall_archivio(fascicolo: Any) -> dict[str, str]:
    """Il numero di ruolo che i motori hanno letto in un provvedimento, se c'è.

    I motori producono fatti `ruolo` leggendo i documenti, ma il fascicolo
    continuava a dire «RG da acquisire» perché nessuno li consultava. Qui si
    propone quello letto, dichiarando che viene da una lettura e non dal
    portale: la registrazione nel fascicolo resta una scelta dell'avvocato.
    """
    try:
        from pct.archivio_letture.presidi import ruoli_letti
    except Exception:
        return {}
    ufficio = (
        _text(getattr(fascicolo, "tribunale", ""))
        or _text(getattr(fascicolo, "ufficio_giudiziario", ""))
    )
    fatti = _fatti_archivio(fascicolo, categoria="ruolo")
    if _text(getattr(getattr(fascicolo, "tipo", None), "value", getattr(fascicolo, "tipo", ""))).upper() == "AMMINISTRATIVO":
        # Nel fascicolo amministrativo vale solo il registro del giudice
        # amministrativo: l'R.G. della sentenza ordinaria da ottemperare no.
        from pct.pat_formweb.letture import ruolo_amministrativo

        fatti, ufficio = [fatto for fatto in fatti if ruolo_amministrativo(fatto)], ""
    for voce in ruoli_letti(fatti, ufficio_giudiziario=ufficio):
        numero, _, anno = _text(voce.get("valore")).partition("/")
        if numero.strip() and anno.strip():
            oggetti = [str(o) for o in (voce.get("oggetti") or []) if str(o or "").strip()]
            return {
                "numero": numero.strip(), "anno": anno.strip(),
                "verifica": _text(voce.get("verifica")), "documento_id": oggetti[0] if oggetti else "",
            }
    return {}


def _rg_meta(fascicolo: Any) -> dict[str, Any]:
    missing = _rg_missing(fascicolo)
    raw = _rg(fascicolo)
    internal = _text(getattr(fascicolo, "numero", ""))
    if missing:
        letto = _ruolo_dall_archivio(fascicolo)
        if letto:
            proposto = f"{letto['numero']}/{letto['anno']}"
            return {
                "ref": f"RG {proposto} (letto)",
                "rg": proposto,
                "rgMissing": True,
                "rgLetto": proposto,
                "rgLettoVerifica": letto.get("verifica", ""),
                "rgLettoDocumentoId": letto.get("documento_id", ""),
                "rgStatusLabel": f"RG {proposto} letto da un documento: da confermare",
                "rgSourceLabel": "archivio delle letture",
            }
        return {
            "ref": "RG da acquisire",
            "rg": "Da acquisire",
            "rgMissing": True,
            "rgStatusLabel": _rg_status_label(fascicolo),
            "rgSourceLabel": _rg_source_label(fascicolo),
        }
    return {
        "ref": raw if raw != "n.d." else (internal or "n.d."),
        "rg": raw,
        "rgMissing": False,
        "rgStatusLabel": "",
        "rgSourceLabel": "",
    }


def _first_int(value: Any) -> int:
    match = re.search(r"\d+", _text(value))
    return int(match.group(0)) if match else 0


def _rg_order_from_fascicolo(fascicolo: Any) -> dict[str, int]:
    numero = _first_int(getattr(fascicolo, "numero_rg", ""))
    anno = _first_int(getattr(fascicolo, "anno_rg", ""))
    if numero and anno:
        return {"rgNumber": numero, "rgYear": anno}
    rg = _rg(fascicolo)
    if not anno:
        year_match = re.search(r"(?:19|20)\d{2}", rg)
        anno = int(year_match.group(0)) if year_match else 0
    if not numero:
        parts = rg.rsplit("/", 1)
        numero = _first_int(parts[0] if parts else rg)
    return {"rgNumber": numero, "rgYear": anno}


def _rg_order_from_item(item: dict[str, Any]) -> tuple[int, int, int, str, str]:
    anno = _first_int(item.get("rgYear") or item.get("annoRg") or item.get("anno_rg"))
    numero = _first_int(item.get("rgNumber") or item.get("numeroRg") or item.get("numero_rg"))
    if not anno or not numero:
        rg = _text(item.get("rg"))
        if not anno:
            year_match = re.search(r"(?:19|20)\d{2}", rg)
            anno = int(year_match.group(0)) if year_match else 0
        if not numero:
            parts = rg.rsplit("/", 1)
            numero = _first_int(parts[0] if parts else rg)
    missing = 0 if anno or numero else 1
    return (missing, -anno, -numero, _text(item.get("rg")).casefold(), _text(item.get("id")))


def _automatic_next_deadline_from_documents(fascicolo: Any) -> Any | None:
    """Prossima data certa già letta dai due motori: nessuna estrazione nella UI."""
    from pct.archivio_letture.presidi import udienze_e_termini
    azioni = [a for a in udienze_e_termini(_fatti_archivio(fascicolo, categoria="data"))
              if not a.get("historical") and not a.get("requiresConfirmation")]
    if not azioni:
        return None
    prima = azioni[0]
    return SimpleNamespace(
        id=f"archivio-{prima['id']}", data_scadenza=prima["dateIso"], data=prima["dateIso"],
        tipo="UDIENZA" if prima["type"] == "udienza_documento" else "ALTRO",
        priorita="MEDIA", stato="APERTO", titolo=prima["description"] or prima["title"],
        descrizione=prima.get("sourceContext", ""),
        note="Data presente nell’archivio delle letture; fonte documentale collegata.",
        id_fascicolo=_text(getattr(fascicolo, "id", "")),
    )


def _documenti_per_identificativo(fascicolo: Any) -> dict[str, Any]:
    """I documenti del fascicolo indicizzati per identificativo.

    `_presidio_documenti_correnti` restituisce righe d'identita' (dizionari),
    utili a capire che cosa e' cambiato; a chi deve leggere servono invece i
    documenti veri.
    """
    return {
        _document_id(documento): documento
        for documento in list(getattr(fascicolo, "documenti", []) or [])
        if _document_id(documento)
    }


def _allinea_azioni_documentali_note(
    presidio: dict[str, Any], fascicolo_id: str, scadenze: list[Any], proiezioni: list[dict[str, Any]],
) -> None:
    """Il decreto apre il termine già in agenda, anche quando la PEC è stata importata dopo."""
    per_id = {voce["id"]: voce for voce in proiezioni}
    sostituiti = {
        (voce["replacesAppointmentId"], voce["dateIso"][:10])
        for voce in proiezioni if voce.get("replacesAppointmentId") and voce.get("writtenHearingTime")
        and not voce.get("representedByDeadlineId")
    }
    documenti: dict[tuple[str, str], set[str]] = {}
    for scadenza in scadenze:
        voce = per_id.get(_text(getattr(scadenza, "id", "")))
        fonte = _text(getattr(scadenza, "source_message_id", "")).split(":")
        if not voce or len(fonte) < 5 or fonte[:2] != ["docpresidio", fascicolo_id] or fonte[3] != "termine":
            continue
        if fonte[4] == voce["dateIso"][:10] and voce.get("representedByDeadlineId"):
            documenti.setdefault((fonte[2], fonte[4]), set()).add(voce["representedByDeadlineId"])

    azioni = []
    for azione in presidio["actions"]:
        giorno = azione.get("dateIso")
        href = azione.get("registeredHref") or ""
        if azione.get("type") == "udienza_documento" and href.startswith("/agenda/"):
            appuntamento = href.split("/", 3)[2]
            if (appuntamento, giorno) in sostituiti:
                continue  # L'originale resta nei documenti, l'adempimento è il deposito delle note.
        if azione.get("type") == "note_127_ter" and not href:
            candidati = documenti.get((azione.get("documentId"), giorno), set())
            if len(candidati) == 1:
                termine = per_id.get(next(iter(candidati)))
                if termine:
                    azione["registeredHref"] = termine["href"]
        azioni.append(azione)
    presidio["actions"] = azioni
    if presidio.get("nextAction") not in azioni:
        presidio["nextAction"] = azioni[0] if azioni else None


def _document_presidio_for_fascicolo(fascicolo: Any, *, ensure_missing: bool = False) -> dict[str, Any]:
    """Proiezione dei fatti SQL correnti. Non rilegge testo, OCR o vecchi indici.

    Con `ensure_missing` — la sezione documenti del fascicolo, cioe' un'azione
    voluta dall'avvocato — chiede ai motori di leggere i documenti che
    l'archivio non ha ancora: dentro la richiesta non indicizza, mette in coda
    la lettura in sfondo. Senza quel flag (la lista, il riepilogo) non chiede
    nulla: si mostra solo cio' che e' gia' stato letto e collaudato.
    """
    if ensure_missing:
        marker = _presidio_documentale_marker(getattr(fascicolo, "pagamenti", {}) or {})
        documenti = _documenti_per_identificativo(fascicolo)
        da_leggere = [documenti[i] for i in _presidio_documenti_da_leggere(fascicolo, marker) if i in documenti]
        if da_leggere:
            _ensure_deadline_document_ai_texts_for_fascicolo(fascicolo, da_leggere)
    fatti = _fatti_archivio(fascicolo, categoria="data")
    metadata = {_document_id(d): {"filename": _document_display_name(d)}
                for d in list(getattr(fascicolo, "documenti", []) or [])}
    presidio = analyze_fascicolo_document_texts(fascicolo, {}, metadata, fatti_archivio=fatti)
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente
    registro, tenant = registro_corrente(), tenant_corrente()
    stato = registro.stato_fascicolo(tenant, str(fascicolo.id), lettori=("motore_documenti", "motore_pec"))
    oggetti = {(o["tipo"], o["oggetto_id"]): o for o in stato.per_oggetto}
    consegne = registro.consegne(tenant, str(fascicolo.id))
    from urllib.parse import quote
    from web.helpers import _studio_db
    from web.services.eventi_unici_runtime import collegamenti_adempimenti_pec, collegamento_scadenza
    from web.services.pec_source_links import pec_source_href

    documenti = _documenti_per_identificativo(fascicolo)
    fonti_pec = {}
    for azione in presidio["actions"]:
        doc_id = azione.get("documentId")
        oggetto = oggetti.get((azione.get("objectType"), doc_id), {})
        if azione.get("objectType") == "allegato_pec":
            fonte = _text(oggetto.get("origine"))
        else:
            fonte = _text(getattr(documenti.get(doc_id), "msg_id_portale", "")).partition("#")[0]
        if fonte.startswith("pec_"):
            fonti_pec[azione["id"]] = fonte
    database = _studio_db("FASCICOLI_DB") if has_app_context() and presidio["actions"] else None
    collegamenti_pec = collegamenti_adempimenti_pec(database, str(fascicolo.id), presidio["actions"], fonti_pec)
    for azione in presidio["actions"]:
        oggetto = oggetti.get((azione.get("objectType"), azione.get("documentId")), {})
        if oggetto.get("nome"):
            azione["source"] = oggetto["nome"]
        if oggetto.get("tipo") == "allegato_pec" and oggetto.get("origine") and oggetto.get("nome"):
            azione["sourceHref"] = pec_source_href(oggetto["origine"], oggetto["nome"])
        consegna = next((c for c in consegne if c.fatto_id == azione.get("fattoId") and c.presidio == "scadenziario" and c.stato == "consegnato" and c.riferimento), None)
        if azione["id"] in collegamenti_pec:
            azione["registeredHref"] = collegamenti_pec[azione["id"]]
        elif consegna:
            azione["registeredHref"] = "/scadenziario?focus=" + quote(consegna.riferimento, safe="")
        else:
            try:
                href = collegamento_scadenza(database, tenant, str(fascicolo.id), azione)
                if href:
                    azione["registeredHref"] = href
            except ValueError as exc:
                azione["requiresConfirmation"] = True
                presidio.setdefault("warnings", []).append(str(exc))
        azione["requiresConfirmation"] = bool(azione.get("requiresConfirmation"))

    mancanti = sum(v.da_leggere for v in stato.lettori)
    errori = sum(v.errori for v in stato.lettori)
    presidio["sourceOfTruth"] = "archivio_letture"
    presidio["readPending"] = mancanti
    presidio["readErrors"] = errori
    if mancanti or errori:
        # Finché un oggetto resta da leggere, il presidio non può dire che
        # termini e udienze non ci sono: direbbe «nessuna scadenza» di un
        # fascicolo che non ha ancora letto. Si dichiara incompleto, e le date
        # già lette restano visibili.
        presidio["status"] = "non_disponibile"
        presidio["tone"] = "warning"
        presidio["summary"] = (
            f"Lettura documentale non completata: {mancanti} oggetti in attesa di lettura, "
            f"{errori} letture da recuperare. Le date mostrate sono quelle già lette e collaudate; "
            "il controllo non può escludere termini o udienze finché la lettura non è conclusa."
        )
        presidio["warnings"] = [
            "Il controllo non può concludere che non esistano termini finché i documenti collegati non sono stati letti."
        ]
    elif not presidio["actions"]:
        presidio.update(status="presidiato", tone="neutral", summary="Lettura conclusa: nessuna data processuale rilevata nell’archivio di questo fascicolo.")
    return presidio


def _fatti_archivio(fascicolo: Any, **filtri: Any) -> list[Any]:
    """Fatti documentali correnti dell’archivio; un errore non equivale ad assenza."""
    from web.services.archivio_letture_runtime import fatti_fascicolo
    return [fatto for fatto in fatti_fascicolo(fascicolo, **filtri) if fatto.tipo in {"documento", "allegato_pec"}]


def _prove_notifica_archivio(fascicolo: Any) -> dict[str, str]:
    """Per ogni documento la prova di notifica letta dai motori nel contenuto (non solo nei metadati)."""
    try:
        from pct.archivio_letture.presidi import prove_notifica_per_oggetto

        from pct.notifica_atto_l53 import e_notificazione_l53

        prove = prove_notifica_per_oggetto(_fatti_archivio(fascicolo, categoria="prova_notifica"))
        nomi = {_document_id(doc): _notification_document_haystack(doc) for doc in getattr(fascicolo, "documenti", []) or []}
        # Anche un allegato PEC è una prova letta: scartarlo perdeva le relate e le
        # ricevute che arrivano dentro un messaggio invece che come documento.
        # Una ricevuta PEC è prova di notifica solo se il messaggio è una notificazione (oggetto «notificazione ai
        # sensi della legge n. 53 del 1994», art. 3-bis, comma 4, L. 53/1994): quella di una diffida non lo è (G-3).
        return {oggetto_id: str(voce.get("kind") or "") for oggetto_id, voce in prove.items()
                if voce.get("tipo") in {"documento", "allegato_pec"}
                and (str(voce.get("kind") or "") not in {"rac", "rdac", "pec"}
                     or e_notificazione_l53(f"{nomi.get(oggetto_id, '')} {voce.get('contesto') or ''}"))}
    except Exception:
        return {}


def _correzioni_letture(fascicolo: Any) -> dict[tuple[str, str, str], str]:
    """Le date corrette o confermate dall'avvocato nel registro delle letture."""
    try:
        from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

        return registro_corrente().correzioni(tenant_corrente(), _text(getattr(fascicolo, "id", "")))
    except Exception:
        return {}


def _registra_anomalie_letture(fascicolo: Any, anomalie: list[dict[str, Any]], *, lettore: str) -> None:
    """Le date dubbie lette dai documenti finiscono nel registro, una volta sola per documento e valore."""
    if not anomalie:
        return
    try:
        from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

        registro = registro_corrente()
        tenant = tenant_corrente()
        fid = _text(getattr(fascicolo, "id", ""))
        per_documento: dict[str, list[dict[str, Any]]] = {}
        for anomalia in anomalie:
            per_documento.setdefault(_text(anomalia.get("documentId")), []).append(anomalia)
        for document_id, voci in per_documento.items():
            oggetto = registro.oggetto(tenant, fid, "documento", document_id)
            if oggetto is None:
                continue
            registro.registra_anomalie(tenant, fid, oggetto, lettore, voci)
    except Exception as exc:
        _logging.getLogger(__name__).debug("Anomalie di lettura non registrate per %s: %s", getattr(fascicolo, "id", ""), exc)


def _next_deadline(
    fascicolo: Any,
    scadenze_by_fasc: dict[str, list[Any]] | None = None,
    *,
    automatic_from_documents: bool = False,
) -> Any | None:
    """Regola unica della «prossima scadenza» dell'elenco (vista operativa, vista economica, esportazione).

    È la data più vicina fra: l'attività processuale futura ancora in attesa del fascicolo, i termini aperti
    dello scadenziario collegati (anche già scaduti: restano da gestire) e, se il fascicolo ha documenti, le date
    certe già lette dai motori nell'archivio delle letture (udienze e termini non trascorsi che non chiedono
    conferma). Prima la vista economica sostituiva la data con quella dell'archivio e la vista operativa la
    ignorava: due regole per lo stesso dato. ``automatic_from_documents`` resta per compatibilità della firma.
    """
    del automatic_from_documents
    candidates: list[Any] = []
    prop = getattr(fascicolo, "prossima_scadenza", None)
    if prop:
        candidates.append(prop)
    if scadenze_by_fasc is not None:
        candidates.extend(scadenze_by_fasc.get(_text(getattr(fascicolo, "id", "")), []))
    if _fast_documents_count(fascicolo) > 0:
        automatic = _automatic_next_deadline_from_documents(fascicolo)
        automatic_day = _parse_date(getattr(automatic, "data_scadenza", "")) if automatic is not None else None
        # Dall'archivio solo date future: una data letta e già trascorsa non è la «prossima» scadenza.
        if automatic_day is not None and automatic_day >= datetime.now(ROME_TZ).date():
            candidates.append(automatic)

    def _day(item: Any) -> date | None:
        return _parse_date(getattr(item, "data_scadenza", "") or getattr(item, "data", ""))

    dated = [item for item in candidates if _day(item)]
    if not dated:
        return None
    # A parità di giorno vale l'ordine delle fonti: attività del fascicolo, scadenziario, archivio.
    return min(enumerate(dated), key=lambda pair: (_day(pair[1]) or date.max, pair[0]))[1]


def _next_deadline_date_value(fascicolo: Any, next_deadline: Any | None) -> str:
    if next_deadline:
        return _text(getattr(next_deadline, "data_scadenza", "") or getattr(next_deadline, "data", ""))
    # Senza termini aperti la colonna «Prossima scadenza» mostra solo un'udienza futura: l'ultima udienza
    # già tenuta (es. 20/04/2023) non è una scadenza prossima (verifica visiva 02/11/2026).
    # Per le pratiche definite o archiviate resta la data dell'ultima udienza/decisione, che è il riferimento atteso.
    hearing = _text(_next_hearing_value(fascicolo))
    closed = _enum_value(getattr(fascicolo, "stato", "")) in {StatoFascicolo.DEFINITO.value, StatoFascicolo.ARCHIVIATO.value}
    parsed = _parse_date(hearing) if hearing else None
    if not closed and parsed is not None and parsed < datetime.now(ROME_TZ).date():
        return ""
    return hearing


def _workspace_counts(fascicolo: Any) -> dict[str, int]:
    data = _safe("workspace_counts", lambda: build_fascicolo_workspace(fascicolo).get("counts", {}), {})
    return data if isinstance(data, dict) else {}


def _fast_documents_count(fascicolo: Any) -> int:
    # Fascicolo letto senza la colonna degli allegati: il conteggio l'ha fatto
    # il database. Contare `documenti` qui darebbe zero, che e' falso.
    if getattr(fascicolo, "documenti_non_caricati", False):
        try:
            return int(getattr(fascicolo, "documenti_conteggio", 0) or 0)
        except (TypeError, ValueError):
            return 0
    # Il numero mostrato all'avvocato è quello dei file presenti nel fascicolo (verifica del 01/11/2026:
    # 78 file contro 90 «documenti» della fotografia del portale). La fotografia vale solo se il fascicolo
    # non ha ancora file, ed è esposta a parte come documenti noti al portale.
    try:
        presenti = len(getattr(fascicolo, "documenti", []) or [])
    except TypeError:
        presenti = 0
    return presenti or _portal_documents_count(fascicolo)


def _portal_documents_count(fascicolo: Any) -> int:
    source_snapshot = getattr(fascicolo, "source_snapshot", {}) or {}
    counts = source_snapshot.get("counts") if isinstance(source_snapshot, dict) else {}
    if isinstance(counts, dict):
        for key in ("documenti_governati", "documenti", "documents", "documenti_portale"):
            try:
                value = int(counts.get(key) or 0)
            except (TypeError, ValueError):
                value = 0
            if value:
                return value
    return 0


def _governed_documents_count(fascicolo: Any) -> int:
    counts = _workspace_counts(fascicolo)
    value = counts.get("documenti_governati")
    if value is None:
        value = counts.get("documenti")
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return len(getattr(fascicolo, "documenti", []) or [])


def _item(
    fascicolo: Any,
    *,
    scadenze_by_fasc: dict[str, list[Any]] | None = None,
    archived: bool | None = None,
    automatic_evidence: bool = False,
) -> dict[str, Any]:
    fid = _text(getattr(fascicolo, "id", ""))
    stato = _enum_value(getattr(fascicolo, "stato", StatoFascicolo.APERTO.value))
    rg_order = _rg_order_from_fascicolo(fascicolo)
    n_scadenza = _next_deadline(fascicolo, scadenze_by_fasc, automatic_from_documents=automatic_evidence)
    n_date = _next_deadline_date_value(fascicolo, n_scadenza)
    docs = _governed_documents_count(fascicolo)
    deposits = getattr(fascicolo, "depositi_pct", []) or []
    unread = sum(1 for dep in deposits if _enum_value(getattr(dep, "stato", "")).upper() in {"WARN_CONTROLLI", "ERRORE_CONTROLLI", "RIFIUTATO_CANCELLERIA", "ERRORE"})
    alerts = unread
    if getattr(fascicolo, "has_conflicts", False):
        alerts += 1
    if n_scadenza and _deadline_tone(n_scadenza) in {"danger", "warning"}:
        alerts += 1
    rg_meta = _rg_meta(fascicolo)
    if rg_meta["rgMissing"]:
        alerts += 1
    archive = getattr(fascicolo, "archivio", None)
    return {
        "id": fid,
        "ref": rg_meta["ref"],
        "internalRef": _text(getattr(fascicolo, "numero", "")),
        "title": _short(getattr(fascicolo, "titolo", "") or getattr(fascicolo, "oggetto", "") or "Fascicolo", 120),
        "subtitle": _short(getattr(fascicolo, "oggetto", ""), 160),
        "type": _type_for_filters(fascicolo),
        "client": _fascicolo_client_label(fascicolo),
        "court": _text(getattr(fascicolo, "tribunale", ""), "Ufficio non impostato"),
        "object": _text(getattr(fascicolo, "oggetto", "")),
        "procedureType": _text(getattr(fascicolo, "tipo_procedimento", "")),
        "register": _text(getattr(fascicolo, "tipo_registro", "")) or _type_for_filters(fascicolo),
        "section": _text(getattr(fascicolo, "sezione", "")),
        "sectionRole": _text(getattr(fascicolo, "ruolo_sezione", "")),
        "judge": _text(getattr(fascicolo, "giudice", "")) or _text(getattr(fascicolo, "istruttore_pm_gip", "")),
        "opposingLawyer": _text(getattr(fascicolo, "avvocato_controparte", "")),
        "holder": _text(getattr(fascicolo, "avvocato_dominus", "")),
        "responsible": _text(getattr(fascicolo, "avvocato_referente", "")),
        "counterparty": _text(getattr(fascicolo, "controparte", "")),
        "claimant": _text(getattr(fascicolo, "attore_principale", "")),
        "clerk": _text(getattr(fascicolo, "cancelliere", "")),
        "ctu": _text(getattr(fascicolo, "ctu", "")),
        "ctp": _text(getattr(fascicolo, "ctp", "")),
        "notes": _text(getattr(fascicolo, "note", "")),
        "operationalStatus": _text(getattr(fascicolo, "stato_pratica_operativa", "")),
        "customText1": _text(getattr(fascicolo, "testo_personalizzabile_1", "")),
        "customText2": _text(getattr(fascicolo, "testo_personalizzabile_2", "")),
        "groupName": _text(getattr(fascicolo, "nome_gruppo", "")),
        "value": float(getattr(fascicolo, "valore_causa", 0) or 0),
        "rg": rg_meta["rg"],
        "rgMissing": rg_meta["rgMissing"],
        "rgStatusLabel": rg_meta["rgStatusLabel"],
        "rgSourceLabel": rg_meta["rgSourceLabel"],
        **rg_order,
        "nextDeadline": _date_label(n_date) if n_date else "n.d.",
        "nextDeadlineIso": n_date,
        "status": "archiviato" if archived is True else _status_for_filters(fascicolo),
        "documents": docs,
        "fascicoloVeloce": bool(getattr(fascicolo, "fascicolo_veloce", False)),
        "documentiInizialiCount": int(getattr(fascicolo, "documenti_iniziali_count", 0) or 0),
        "emailInizialiCount": int(getattr(fascicolo, "email_iniziali_count", 0) or 0),
        "unreadCommunications": unread,
        "alerts": alerts,
        "openedAt": _text(getattr(fascicolo, "data_apertura", "")),
        "closedAt": _text(getattr(fascicolo, "data_chiusura", "")),
        "updatedAt": _text(getattr(fascicolo, "modificato_il", "")),
        "href": f"/fascicoli/{fid}",
        "operationalHref": f"/fascicoli/{fid}",
        "editHref": f"/fascicoli/{fid}/modifica",
        "operationalEditHref": f"/fascicoli/{fid}/modifica",
        "exportPdfHref": f"/fascicoli/{fid}/pdf",
        "deleteHref": f"/fascicoli/{fid}/elimina",
        "archiveZipHref": f"/fascicoli/{fid}/archivio/scarica",
        "restoreAction": f"/fascicoli/{fid}/ripristina",
        "tone": _status_tone(stato),
        "archive": {
            "outcome": _text(getattr(archive, "esito_finale", "")),
            "archivedAt": _text(getattr(archive, "data_archiviazione", "")),
            "reason": _text(getattr(archive, "motivo", "")),
            "notes": _italian_dates_in_text(getattr(archive, "note_archivio", "")),
            "zipAvailable": bool(_text(getattr(archive, "percorso_zip", ""))),
            "zipSize": _bytes_label(getattr(archive, "dimensione_zip", 0)),
            "hash": _text(getattr(archive, "hash_zip", "")),
        } if archive else None,
    }


def _item_light(
    fascicolo: Any,
    *,
    scadenze_by_fasc: dict[str, list[Any]] | None = None,
    archived: bool | None = None,
    office_pec_messages: list[Any] | None = None,
    automatic_evidence: bool = False,
    full_payment_summary: bool = True,
    related_fascicoli: Iterable[Any] | None = None,
    parcelle: Iterable[Any] | None = None,
    duplicate_group: dict[str, Any] | None = None,
    payment_summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    fid = _text(getattr(fascicolo, "id", ""))
    stato = _enum_value(getattr(fascicolo, "stato", StatoFascicolo.APERTO.value))
    rg_order = _rg_order_from_fascicolo(fascicolo)
    n_scadenza = _next_deadline(fascicolo, scadenze_by_fasc, automatic_from_documents=automatic_evidence)
    n_date = _next_deadline_date_value(fascicolo, n_scadenza)
    deposits = getattr(fascicolo, "depositi_pct", []) or []
    unread = sum(1 for dep in deposits if _enum_value(getattr(dep, "stato", "")).upper() in {"WARN_CONTROLLI", "ERRORE_CONTROLLI", "RIFIUTATO_CANCELLERIA", "ERRORE"})
    alerts = unread
    if getattr(fascicolo, "has_conflicts", False):
        alerts += 1
    if n_scadenza and _deadline_tone(n_scadenza) in {"danger", "warning"}:
        alerts += 1
    rg_meta = _rg_meta(fascicolo)
    if rg_meta["rgMissing"]:
        alerts += 1
    if payment_summary is None:
        if full_payment_summary:
            payment_summary = payment_summary_for_fascicolo(
                fascicolo,
                automatic=automatic_evidence,
                related_fascicoli=related_fascicoli,
                parcelle=parcelle,
                duplicate_group=duplicate_group,
            )
        else:
            payment_summary = payment_summary_for_fascicolo_fast(
                fascicolo,
                related_fascicoli=related_fascicoli,
                parcelle=parcelle,
                duplicate_group=duplicate_group,
            )
    relata_summary: dict[str, Any] = {}
    if office_pec_messages is not None:
        fid_for_relata = quote(fid)
        pec_evidence = office_notification_evidence_from_pec(fascicolo, office_pec_messages)
        pending_releases = [item for item in pec_evidence if not item.get("acquisito")]
        acquired_releases = [item for item in pec_evidence if item.get("acquisito")]
        if pending_releases:
            first_release = pending_releases[0]
            relata_summary = {
                "relataStatus": "da_acquisire",
                "relataStatusLabel": "Provvedimento da scaricare dal portale",
                "relataTone": "warning",
                "relataHref": f"/fascicoli/{fid_for_relata}#relata-notifica",
                "relataPrimaryHref": _text(first_release.get("acquisitionHref")) or f"/fascicoli/{fid_for_relata}#relata-notifica",
                "relataPrimaryLabel": "Scarica dal portale",
                "relataReleaseDetected": True,
                "relataCount": len(pending_releases),
            }
        elif acquired_releases:
            acquired_prepare_href = _notifiche_legali_operation_href(
                fid,
                phase="notifica",
                documents=acquired_releases,
                entry_source="presidio",
            )
            relata_summary = {
                "relataStatus": "da_preparare",
                "relataStatusLabel": "Relata da preparare",
                "relataTone": "warning",
                "relataHref": f"/fascicoli/{fid_for_relata}#relata-notifica",
                "relataPrimaryHref": acquired_prepare_href,
                "relataPrimaryLabel": "Prepara relata",
                "relataReleaseDetected": False,
                "relataCount": len(acquired_releases),
            }
    return {
        "id": fid,
        "ref": rg_meta["ref"],
        "internalRef": _text(getattr(fascicolo, "numero", "")),
        "title": _short(getattr(fascicolo, "titolo", "") or getattr(fascicolo, "oggetto", "") or "Fascicolo", 120),
        "subtitle": _short(getattr(fascicolo, "oggetto", ""), 160),
        "type": _type_for_filters(fascicolo),
        "client": _fascicolo_client_label(fascicolo),
        "court": _text(getattr(fascicolo, "tribunale", ""), "Ufficio non impostato"),
        "object": _text(getattr(fascicolo, "oggetto", "")),
        "procedureType": _text(getattr(fascicolo, "tipo_procedimento", "")),
        "register": _text(getattr(fascicolo, "tipo_registro", "")) or _type_for_filters(fascicolo),
        "section": _text(getattr(fascicolo, "sezione", "")),
        "sectionRole": _text(getattr(fascicolo, "ruolo_sezione", "")),
        "judge": _text(getattr(fascicolo, "giudice", "")) or _text(getattr(fascicolo, "istruttore_pm_gip", "")),
        "opposingLawyer": _text(getattr(fascicolo, "avvocato_controparte", "")),
        "holder": _text(getattr(fascicolo, "avvocato_dominus", "")),
        "responsible": _text(getattr(fascicolo, "avvocato_referente", "")),
        "counterparty": _text(getattr(fascicolo, "controparte", "")),
        "claimant": _text(getattr(fascicolo, "attore_principale", "")),
        "clerk": _text(getattr(fascicolo, "cancelliere", "")),
        "ctu": _text(getattr(fascicolo, "ctu", "")),
        "ctp": _text(getattr(fascicolo, "ctp", "")),
        "notes": _text(getattr(fascicolo, "note", "")),
        "operationalStatus": _text(getattr(fascicolo, "stato_pratica_operativa", "")),
        "customText1": _text(getattr(fascicolo, "testo_personalizzabile_1", "")),
        "customText2": _text(getattr(fascicolo, "testo_personalizzabile_2", "")),
        "groupName": _text(getattr(fascicolo, "nome_gruppo", "")),
        "value": float(getattr(fascicolo, "valore_causa", 0) or 0),
        "rg": rg_meta["rg"],
        "rgMissing": rg_meta["rgMissing"],
        "rgStatusLabel": rg_meta["rgStatusLabel"],
        "rgSourceLabel": rg_meta["rgSourceLabel"],
        **rg_order,
        "nextDeadline": _date_label(n_date) if n_date else "n.d.",
        "nextDeadlineIso": n_date,
        "status": "archiviato" if archived is True else _status_for_filters(fascicolo),
        "documents": _fast_documents_count(fascicolo),
        "unreadCommunications": unread,
        "alerts": alerts,
        "paymentSummary": payment_summary,
        "openedAt": _text(getattr(fascicolo, "data_apertura", "")),
        "closedAt": _text(getattr(fascicolo, "data_chiusura", "")),
        "updatedAt": _text(getattr(fascicolo, "modificato_il", "")),
        "href": f"/fascicoli/{fid}",
        "operationalHref": f"/fascicoli/{fid}",
        "editHref": f"/fascicoli/{fid}/modifica",
        "operationalEditHref": f"/fascicoli/{fid}/modifica",
        "exportPdfHref": f"/fascicoli/{fid}/pdf",
        "deleteHref": f"/fascicoli/{fid}/elimina",
        "archiveZipHref": f"/fascicoli/{fid}/archivio/scarica",
        "restoreAction": f"/fascicoli/{fid}/ripristina",
        "tone": _status_tone(stato),
        **relata_summary,
    }


def _annotate_duplicate_items(items: list[dict[str, Any]], groups_by_key: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in items:
        key = normalise_practice_duplicate_key(item)
        group = groups_by_key.get(key) if key else None
        if not group:
            out.append(
                {
                    **item,
                    "duplicateCount": 0,
                    "duplicateIds": [],
                    "duplicateKey": "",
                    "duplicateLabel": "",
                    "duplicateHref": "",
                }
            )
            continue
        ids = [_text(value) for value in group.get("ids") or [] if _text(value)]
        out.append(
            {
                **item,
                "duplicateCount": int(group.get("count") or len(ids) or 0),
                "duplicateIds": ids,
                "duplicateKey": _text(group.get("key")),
                "duplicateLabel": _text(group.get("label")),
                "duplicateHref": f"/fascicoli?rg={quote(_text(item.get('rg')), safe='')}",
            }
        )
    return out


def _duplicate_group_for_fascicolo(fascicoli: Iterable[Any], fascicolo: Any) -> dict[str, Any] | None:
    key = normalise_practice_duplicate_key(fascicolo)
    if not key:
        return None
    groups = {str(item.get("key") or ""): item for item in duplicate_practice_groups(fascicoli)}
    group = groups.get(key)
    if not group:
        return None
    rg = _text(normalise_practice_duplicate_key(fascicolo))
    href_ref = _rg(fascicolo)
    return {
        **group,
        "href": f"/fascicoli?rg={quote(href_ref, safe='')}" if href_ref and href_ref != "n.d." else "/fascicoli",
        "identity": rg,
    }


def _group_scadenze_by_fasc(rows: Iterable[Any], fascicoli: Iterable[Any] | None = None) -> dict[str, list[Any]]:
    grouped: dict[str, list[Any]] = {}
    fascicoli_list = list(fascicoli or [])
    alias_index, by_rg, known_ids = _fascicolo_alias_index(fascicoli_list) if fascicoli_list else ({}, {}, set())
    for item in rows:
        fid = _text(getattr(item, "id_fascicolo", ""))
        if not fascicoli_list:
            if fid:
                grouped.setdefault(fid, []).append(item)
            continue
        target_ids = _resolve_scadenza_fascicolo_ids(
            item,
            alias_index=alias_index,
            by_rg=by_rg,
            known_ids=known_ids,
        )
        if not target_ids and fid:
            target_ids = {fid}
        for target_id in sorted(target_ids):
            if target_id:
                grouped.setdefault(target_id, []).append(item)
    return grouped


def _resolved_scadenze_fascicolo_ids(grouped: dict[str, list[Any]]) -> dict[str, str]:
    resolved: dict[str, str] = {}
    for fid, rows in grouped.items():
        for item in rows:
            sid = _text(getattr(item, "id", ""))
            if sid and fid:
                resolved.setdefault(sid, fid)
    return resolved


def _resolved_scadenza_fascicolo_id(scadenza: Any, resolved_ids: dict[str, str] | None = None) -> str:
    sid = _text(getattr(scadenza, "id", ""))
    if resolved_ids and sid:
        resolved = _text(resolved_ids.get(sid, ""))
        if resolved:
            return resolved
    return _text(getattr(scadenza, "id_fascicolo", ""))


def _open_scadenze(get_scadenziario: Callable[[], Any]) -> list[Any]:
    return list(_safe("scadenziario", lambda: get_scadenziario().tutte(solo_aperte=True), []))


def _all_scadenze_by_fasc(get_scadenziario: Callable[[], Any], fascicoli: Iterable[Any] | None = None) -> dict[str, list[Any]]:
    return _group_scadenze_by_fasc(_open_scadenze(get_scadenziario), fascicoli)


def _summary(
    items: list[dict[str, Any]],
    archived_count: int = 0,
    deadlines30: int = 0,
    deadlines7: int | None = None,
    overdue_deadlines: int | None = None,
    urgent_deadlines: int | None = None,
) -> dict[str, Any]:
    economic_to_review = sum(1 for item in items if (item.get("paymentSummary") or {}).get("stato") in {"da_presidiare", "parziale"})
    economic_analysis_due = sum(
        1
        for item in items
        if ((item.get("paymentSummary") or {}).get("analysis") or {}).get("status") in {"da_analizzare", "da_rianalizzare"}
    )
    invoices_to_issue = sum(int((item.get("paymentSummary") or {}).get("parcelleDaEmettere") or 0) for item in items)
    invoice_drafts_to_review = sum(
        int(((item.get("paymentSummary") or {}).get("proformaPresidio") or {}).get("existingDraftCount") or 0)
        for item in items
    )
    invoices_present = sum(
        int(((item.get("paymentSummary") or {}).get("proformaPresidio") or {}).get("existingCount") or 0)
        for item in items
    )
    registered_amount = round(sum(float((item.get("paymentSummary") or {}).get("totaleRegistrato") or 0.0) for item in items), 2)
    advances_to_recover = round(sum(float((item.get("paymentSummary") or {}).get("anticipazioniDaRecuperare") or 0.0) for item in items), 2)
    duplicate_keys = {_text(item.get("duplicateKey")) for item in items if int(item.get("duplicateCount") or 0) > 1 and _text(item.get("duplicateKey"))}
    today = date.today()
    soon_limit = today + timedelta(days=7)
    fallback_deadline_dates = [
        parsed
        for item in items
        if (parsed := _parse_date(item.get("nextDeadlineIso", "")))
    ]
    fallback_deadlines7 = sum(1 for parsed in fallback_deadline_dates if today <= parsed <= soon_limit)
    fallback_overdue_deadlines = sum(1 for parsed in fallback_deadline_dates if parsed < today)
    resolved_deadlines7 = int(deadlines7) if deadlines7 is not None else fallback_deadlines7
    resolved_overdue_deadlines = (
        int(overdue_deadlines)
        if overdue_deadlines is not None
        else fallback_overdue_deadlines
    )
    resolved_urgent_deadlines = (
        int(urgent_deadlines)
        if urgent_deadlines is not None
        else resolved_deadlines7 + resolved_overdue_deadlines
    )
    return {
        "total": len(items) + archived_count,
        "active": sum(1 for item in items if item["status"] != "archiviato"),
        "inProgress": sum(1 for item in items if item["status"] == "in_corso"),
        "toArchive": sum(1 for item in items if item["status"] in {"definito", "da_archiviare"}),
        "archived": archived_count + sum(1 for item in items if item["status"] == "archiviato"),
        "suspended": sum(1 for item in items if item["status"] == "sospeso"),
        "deadlines7": resolved_deadlines7,
        "deadlines30": deadlines30,
        "overdueDeadlines": resolved_overdue_deadlines,
        "urgentDeadlines": resolved_urgent_deadlines,
        "documents": sum(int(item.get("documents") or 0) for item in items),
        "documentsToClassify": sum(int(item.get("alerts") or 0) for item in items),
        "unreadCommunications": sum(int(item.get("unreadCommunications") or 0) for item in items),
        "missingRg": sum(1 for item in items if item.get("rgMissing")),
        "economicToReview": economic_to_review,
        "economicAnalysisDue": economic_analysis_due,
        "invoicesToIssue": invoices_to_issue,
        "invoiceDraftsToReview": invoice_drafts_to_review,
        "invoicesPresent": invoices_present,
        "invoiceWorkTotal": invoices_to_issue + invoice_drafts_to_review,
        "invoiceMattersToReview": sum(
            1 for item in items
            if _matches_list_filters(item, payment_filters={"parcella": "da_emettere"})
        ),
        "communicationMatters": sum(1 for item in items if int(item.get("unreadCommunications") or 0) > 0),
        "registeredAmount": registered_amount,
        "advancesToRecover": advances_to_recover,
        "duplicatePractices": len(duplicate_keys),
        "duplicatePracticeRows": sum(1 for item in items if int(item.get("duplicateCount") or 0) > 1),
    }


def _facets(items: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    types = Counter(item["type"] for item in items)
    statuses = Counter(item["status"] for item in items)
    defined_count = statuses.get("definito", 0) + statuses.get("da_archiviare", 0)
    type_labels = {
        "civile": "Civile",
        "penale": "Penale",
        "amministrativo": "Amministrativo",
        "tributario": "Tributario",
        "stragiudiziale": "Stragiudiziale",
        "consulenza": "Consulenza",
        "lavoro": "Lavoro",
        "famiglia": "Famiglia",
        "successioni": "Successioni",
        "altro": "Altro",
    }
    status_labels = {
        "aperto": "Aperto",
        "in_corso": "In corso",
        "definito": "Definito",
        "da_archiviare": "Da archiviare",
        "archiviato": "Archiviato",
        "sospeso": "Sospeso",
    }
    return {
        "types": [{"value": "tutti", "label": "Tutti i tipi", "count": len(items)}]
        + [{"value": value, "label": label, "count": types.get(value, 0)} for value, label in type_labels.items()],
        "statuses": [{"value": "tutti", "label": "Tutti gli stati", "count": len(items)}]
        + [
            {
                "value": value,
                "label": label,
                "count": defined_count if value == "definito" else statuses.get(value, 0),
            }
            for value, label in status_labels.items()
        ],
    }


def _deadline_rows_from_scadenze(
    scadenze: Iterable[Any],
    items_by_id: dict[str, dict[str, Any]],
    days: int = 7,
    *,
    resolved_matter_ids: dict[str, str] | None = None,
    include_overdue: bool = True,
    overdue_days: int | None = None,
    escludi_udienze_passate: bool = True,
) -> list[dict[str, Any]]:
    from pct.ora_italiana import oggi_roma
    from pct.scadenze_stato import ESITO_UDIENZA, STORICA, stato_operativo

    today = oggi_roma()
    horizon = today + timedelta(days=days)
    earliest = today - timedelta(days=overdue_days) if overdue_days is not None else None
    out: list[dict[str, Any]] = []
    for scadenza in scadenze:
        due = _parse_date(getattr(scadenza, "data_scadenza", "") or getattr(scadenza, "data", ""))
        if not due or due > horizon or (earliest is not None and due < earliest) or (not include_overdue and due < today):
            continue
        # Un'udienza passata non è una scadenza scaduta ma un esito da registrare (V28; artt. 126 e 127-ter
        # c.p.c.): la pagina Fascicoli contava «9 scadute» dove Scadenziario e Controllo Studio ne contano 3
        # (verifica a vista del 01/11/2026).
        fase = stato_operativo(scadenza, today)
        if fase == STORICA or (escludi_udienze_passate and due < today and fase == ESITO_UDIENZA):
            continue
        fid = _resolved_scadenza_fascicolo_id(scadenza, resolved_matter_ids)
        matter = items_by_id.get(fid, {})
        out.append(
            {
                "id": _text(getattr(scadenza, "id", ""), f"deadline-{len(out)}"),
                "matterId": fid,
                "matterRef": matter.get("ref") or fid,
                "title": _short(getattr(scadenza, "titolo", "") or "Scadenza", 100),
                "date": _date_label(due),
                "dateIso": due.isoformat(),
                "href": f"/scadenziario?id_fascicolo={fid}" if fid else "/scadenziario",
                "tone": _deadline_tone(scadenza),
            }
        )
    return sorted(out, key=lambda item: item["dateIso"])


def _deadline_rows(get_scadenziario: Callable[[], Any], items_by_id: dict[str, dict[str, Any]], days: int = 7) -> list[dict[str, Any]]:
    return _deadline_rows_from_scadenze(_open_scadenze(get_scadenziario), items_by_id, days=days)


def _contracts() -> dict[str, Any]:
    return {"mock_fallback": False, "read_only": True, "writes": "operational_routes"}


def _list_actions() -> dict[str, str]:
    return {
        "list": "/fascicoli",
        "new": "/fascicoli/nuovo",
        "archive": "/fascicoli/archivio",
        "exportCsv": "/fascicoli/export.csv",
    }


def _positive_int(value: Any, default: int, *, minimum: int = 1, maximum: int = 200) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return max(minimum, min(maximum, parsed))


def _matches_list_filters(
    item: dict[str, Any],
    *,
    query: str = "",
    client_filter: str = "",
    rg_filter: str = "",
    type_filter: str = "",
    status_filter: str = "",
    court: str = "",
    alerts_only: bool = False,
    communications_only: bool = False,
    payments_only: bool = False,
    missing_rg_only: bool = False,
    duplicates_only: bool = False,
    payment_filters: dict[str, str] | None = None,
    field_filters: dict[str, str] | None = None,
) -> bool:
    needle = _text(query).lower()
    if needle:
        haystack = " ".join(
            _text(item.get(key)).lower()
            for key in (
                "ref", "internalRef", "title", "subtitle", "client", "court", "rg", "rgStatusLabel",
                "rgSourceLabel", "object", "procedureType", "register", "section", "sectionRole", "judge",
                "opposingLawyer", "holder", "responsible", "counterparty", "claimant", "clerk", "ctu", "ctp",
                "notes", "operationalStatus", "customText1", "customText2", "groupName",
            )
        )
        if needle not in haystack:
            return False
    client_needle = _text(client_filter).lower()
    if client_needle and client_needle not in _text(item.get("client")).lower():
        return False
    rg_needle = _text(rg_filter).lower()
    if rg_needle:
        rg_haystack = " ".join(
            _text(value).lower()
            for value in (item.get("rg"), item.get("ref"), item.get("rgNumber"), item.get("rgYear"), item.get("rgStatusLabel"))
        )
        if rg_needle not in rg_haystack:
            return False
    type_key = _text(type_filter).lower()
    if type_key and type_key != "tutti" and _text(item.get("type")).lower() != type_key:
        return False
    status_key = _text(status_filter).lower()
    if status_key and status_key != "tutti":
        item_status = _text(item.get("status")).lower()
        if status_key == "definito":
            if item_status not in {"definito", "da_archiviare"}:
                return False
        elif item_status != status_key:
            return False
    court_needle = _text(court).lower()
    if court_needle and court_needle not in _text(item.get("court")).lower():
        return False
    if alerts_only and not (int(item.get("alerts") or 0) or int(item.get("unreadCommunications") or 0)):
        return False
    if communications_only and int(item.get("unreadCommunications") or 0) <= 0:
        return False
    if payments_only and (item.get("paymentSummary") or {}).get("stato") not in {"da_presidiare", "parziale"}:
        return False
    if missing_rg_only and not bool(item.get("rgMissing")):
        return False
    if duplicates_only and int(item.get("duplicateCount") or 0) <= 1:
        return False
    if payment_filters:
        payment_summary = item.get("paymentSummary") or {}
        summary_items = payment_summary.get("items") or {}
        for kind, wanted in payment_filters.items():
            wanted_key = _text(wanted).strip().lower()
            if not wanted_key or wanted_key == "tutti":
                continue
            normalized_kind = _normalise_payment_kind(kind) or kind
            if normalized_kind == "parcella" and wanted_key == "da_emettere":
                proforma = payment_summary.get("proformaPresidio") or {}
                if (
                    int(payment_summary.get("parcelleDaEmettere") or 0) <= 0
                    and int(proforma.get("existingDraftCount") or 0) <= 0
                ):
                    return False
                continue
            actual = _text((summary_items.get(normalized_kind) or {}).get("status")).strip().lower()
            if actual != wanted_key:
                return False
    if field_filters:
        values = {
            "register": item.get("register"),
            "value": item.get("value"),
            "holder": item.get("holder"),
            "responsible": item.get("responsible"),
            "object": item.get("object") or item.get("subtitle"),
            "denomination": item.get("title"),
            "internal_ref": item.get("internalRef"),
            "rg_year": item.get("rgYear"),
            "opened_year": _text(item.get("openedAt"))[:4],
            "archived_year": _text(item.get("closedAt"))[:4],
            "court": item.get("court"),
            "rg": item.get("rg"),
            "section": item.get("section"),
            "section_role": item.get("sectionRole"),
            "judge": item.get("judge"),
            "opposing_lawyer": item.get("opposingLawyer"),
            "notes": item.get("notes"),
            "clerk": item.get("clerk"),
            "ctu": item.get("ctu"),
            "ctp": item.get("ctp"),
            "operational_status": item.get("operationalStatus") or item.get("status"),
            "claimant": item.get("claimant"),
            "respondent": item.get("counterparty"),
            "custom_1": item.get("customText1"),
            "custom_2": item.get("customText2"),
            "group": item.get("groupName"),
        }
        for name, wanted in field_filters.items():
            needle_value = _text(wanted).strip().casefold()
            if needle_value and needle_value not in _text(values.get(name)).casefold():
                return False
    return True


def _list_sort_key(item: dict[str, Any], key: str) -> tuple:
    """Chiave nativa condivisa tra ordinamento storico e proiezione SQL."""
    key = _text(key, "rg").strip().lower()
    if key == "rg":
        return _rg_order_from_item(item)
    if key == "cliente":
        return (_text(item.get("client")).casefold(), _text(item.get("title")).casefold(), _text(item.get("id")))
    if key == "scadenza":
        return (_text(item.get("nextDeadlineIso")) or "9999-12-31", _text(item.get("id")))
    if key == "documenti":
        return (-int(item.get("documents") or 0), _text(item.get("title")).casefold(), _text(item.get("id")))
    if key == "titolo":
        return (_text(item.get("title")).casefold(), _text(item.get("id")))
    field = {"ufficio": "court", "stato": "status", "gruppo": "groupName", "responsabile": "responsible"}.get(key)
    if field:
        return (_text(item.get(field)).casefold(), _text(item.get("title")).casefold())
    if key == "apertura":
        return (_text(item.get("openedAt")) or "9999-12-31", _text(item.get("title")).casefold())
    if key == "valore":
        return (-float(item.get("value") or 0), _text(item.get("title")).casefold())
    return (_text(item.get("updatedAt")) or _text(item.get("openedAt")) or "", _text(item.get("id")))


def _list_sort_descending(key: str) -> bool:
    return _text(key, "rg").strip().lower() not in {
        "rg", "cliente", "scadenza", "documenti", "titolo", "ufficio", "apertura", "stato", "gruppo", "responsabile", "valore",
    }


def _sort_list_items(items: list[dict[str, Any]], sort: str, secondary_sort: str = "") -> list[dict[str, Any]]:
    def apply(rows: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
        return sorted(rows, key=lambda item: _list_sort_key(item, key), reverse=_list_sort_descending(key))

    ordered = list(items)
    secondary = _text(secondary_sort).strip().lower()
    primary = _text(sort, "rg").strip().lower()
    if secondary and secondary != primary:
        ordered = apply(ordered, secondary)
    return apply(ordered, primary)


def _group_list_items(items: list[dict[str, Any]], group_by: str) -> list[dict[str, Any]]:
    key = _text(group_by).strip().lower()
    extractors = {
        "gruppo": lambda item: _text(item.get("groupName"), "Senza gruppo"),
        "stato": lambda item: _text(item.get("status"), "Stato non indicato"),
        "tipo": lambda item: _text(item.get("type"), "Tipo non indicato"),
        "ufficio": lambda item: _text(item.get("court"), "Ufficio non impostato"),
        "anno": lambda item: _text(item.get("rgYear"), "Anno RG non indicato"),
        "responsabile": lambda item: _text(item.get("responsible"), "Responsabile non indicato"),
    }
    extractor = extractors.get(key)
    if extractor is None:
        return items
    # Python mantiene stabile l'ordinamento: dentro ogni gruppo resta valido
    # l'ordinamento principale e secondario scelto dall'avvocato.
    return sorted(items, key=lambda item: extractor(item).casefold())


def _pagination(page: int, page_size: int, total: int) -> dict[str, int]:
    pages = (total + page_size - 1) // page_size if total else 0
    current = min(max(1, page), max(1, pages))
    return {"page": current, "pageSize": page_size, "total": total, "pages": pages}


def build_react_fascicoli_payload(
    *,
    get_fascicoli: Callable[[], Any],
    get_scadenziario: Callable[[], Any],
    get_fatturazione: Callable[[], Any] | None = None,
    page: int = 1,
    page_size: int = 5,
    query: str = "",
    client_filter: str = "",
    rg_filter: str = "",
    type_filter: str = "",
    status_filter: str = "",
    court: str = "",
    sort: str = "rg",
    secondary_sort: str = "",
    group_by: str = "",
    view: str = "",
    alerts_only: bool = False,
    communications_only: bool = False,
    payments_only: bool = False,
    missing_rg_only: bool = False,
    duplicates_only: bool = False,
    payment_filters: dict[str, str] | None = None,
    field_filters: dict[str, str] | None = None,
    compact: bool = False,
) -> dict[str, Any]:
    base_cache_key = _fascicoli_base_cache_key(
        query=query,
        client_filter=client_filter,
        rg_filter=rg_filter,
        type_filter=type_filter,
        status_filter=status_filter,
        court=court,
        sort=sort,
        secondary_sort=secondary_sort,
        group_by=group_by,
        view=view,
        alerts_only=alerts_only,
        communications_only=communications_only,
        payments_only=payments_only,
        missing_rg_only=missing_rg_only,
        duplicates_only=duplicates_only,
        payment_filters=payment_filters,
        field_filters=field_filters,
    )
    base = _fascicoli_base_cache_get(base_cache_key)
    if base is None:
        gf = get_fascicoli()
        scadenze_rows = _open_scadenze(get_scadenziario)
        fascicoli = _safe("fascicoli", lambda: gf.tutti(archiviati=False), [])
        scadenze_by_fasc = _group_scadenze_by_fasc(scadenze_rows, fascicoli)
        resolved_scadenze = _resolved_scadenze_fascicolo_ids(scadenze_by_fasc)
        archived = _safe("fascicoli_archivio", lambda: gf.tutti(stato=StatoFascicolo.ARCHIVIATO, archiviati=True), [])
        duplicate_groups = _fase("duplicati", lambda: duplicate_practice_groups(fascicoli))
        duplicate_groups_by_key = {_text(group.get("key")): group for group in duplicate_groups if _text(group.get("key"))}
        parcelle_by_fasc = _parcelle_by_fascicolo(get_fatturazione)
        duplicates_by_key: dict[str, list[Any]] = {}
        for value in fascicoli:
            duplicate_key = normalise_practice_duplicate_key(value)
            if duplicate_key:
                duplicates_by_key.setdefault(duplicate_key, []).append(value)

        light_items = _fase("righe_elenco", lambda: _righe_elenco_precaricate(fascicoli, lambda: _annotate_duplicate_items(
            [
                _item_light(
                    fascicolo,
                    scadenze_by_fasc=scadenze_by_fasc,
                    automatic_evidence=True,
                    full_payment_summary=False,
                    parcelle=parcelle_by_fasc.get(_text(getattr(fascicolo, "id", "")), []),
                    related_fascicoli=_related_duplicate_fascicoli(
                        duplicates_by_key.get(normalise_practice_duplicate_key(fascicolo), []), fascicolo),
                    duplicate_group=duplicate_groups_by_key.get(normalise_practice_duplicate_key(fascicolo)),
                )
                for fascicolo in fascicoli
            ],
            duplicate_groups_by_key,
        )))
        inizio_filtri = time.monotonic()
        filtered = [
            item for item in light_items
            if _matches_list_filters(
                item,
                query=query,
                client_filter=client_filter,
                rg_filter=rg_filter,
                type_filter=type_filter,
                status_filter=status_filter,
                court=court,
                alerts_only=alerts_only,
                communications_only=communications_only,
                payments_only=payments_only,
                missing_rg_only=missing_rg_only,
                duplicates_only=duplicates_only,
                payment_filters=payment_filters,
                field_filters=field_filters,
            )
        ]
        sorted_items = _group_list_items(
            _sort_list_items(filtered, sort, secondary_sort),
            group_by,
        )
        _conta_tempo_fase("filtri_ordinamento", round(1000 * (time.monotonic() - inizio_filtri)))
        inizio_scadenze = time.monotonic()
        items_by_id = {item["id"]: item for item in light_items}
        urgent_deadlines = _deadline_rows_from_scadenze(
            scadenze_rows,
            items_by_id,
            days=7,
            resolved_matter_ids=resolved_scadenze,
            include_overdue=True,
            overdue_days=6,  # sette giorni di calendario, compreso oggi
        )
        upcoming_deadlines7 = _deadline_rows_from_scadenze(
            scadenze_rows,
            items_by_id,
            days=7,
            resolved_matter_ids=resolved_scadenze,
            include_overdue=False,
        )
        upcoming_deadlines30 = _deadline_rows_from_scadenze(
            scadenze_rows,
            items_by_id,
            days=30,
            resolved_matter_ids=resolved_scadenze,
            include_overdue=False,
        )
        _conta_tempo_fase("scadenze_elenco", round(1000 * (time.monotonic() - inizio_scadenze)))
        from pct.ora_italiana import oggi_roma

        today = oggi_roma()
        base = {
            "items": sorted_items,
            "lightItems": light_items,
            "archivedCount": len(archived),
            "deadlines": urgent_deadlines,
            "deadlines30": len(upcoming_deadlines30),
            "deadlines7": upcoming_deadlines7,
            "overdueDeadlines": sum(
                1
                for item in urgent_deadlines
                if (parsed := _parse_date(item.get("dateIso", ""))) and parsed < today
            ),
            "urgentDeadlines": len(urgent_deadlines),
        }
        _fascicoli_base_cache_set(base_cache_key, base)
    sorted_items = list(base.get("items") or [])
    light_items = list(base.get("lightItems") or [])
    # Gli indicatori cambiano categoria, mantenendo la ricerca e i filtri
    # trasversali. Riutilizziamo le righe SQL già caricate, senza nuove letture.
    card_items = [
        item for item in light_items
        if _matches_list_filters(
            item, query=query, client_filter=client_filter, rg_filter=rg_filter,
            type_filter=type_filter, court=court, field_filters=field_filters,
        )
    ]
    page_size = _positive_int(page_size, 5, maximum=100)
    page = _positive_int(page, 1, maximum=100000)
    pagination = _pagination(page, page_size, len(sorted_items))
    start = (pagination["page"] - 1) * page_size
    items = sorted_items[start:start + page_size]
    if compact:
        # Come l'elenco SQL (fascicoli_list_payload): l'elenco operativo non porta le prove contabili di ogni pratica.
        items = [{key: value for key, value in item.items() if key != "paymentSummary"} for item in items]
    # Vista economica e operativa usano le stesse righe: riepilogo e prossima scadenza hanno una sola regola.
    return {
        "source": "repository_reali",
        "generatedAt": _now(),
        "contracts": _contracts(),
        "summary": _summary(
            sorted_items,
            archived_count=int(base.get("archivedCount") or 0),
            deadlines30=int(base.get("deadlines30") or 0),
            deadlines7=len(list(base.get("deadlines7") or [])),
            overdue_deadlines=int(base.get("overdueDeadlines") or 0),
            urgent_deadlines=int(base.get("urgentDeadlines") or 0),
        ),
        "cardSummary": _summary(card_items, archived_count=int(base.get("archivedCount") or 0)),
        "items": items,
        "pagination": pagination,
        "facets": _facets(light_items),
        "deadlines": list(base.get("deadlines") or base.get("deadlines7") or []),
        "actions": _list_actions(),
    }


def filtro_archivio_fascicoli(filtri, visibili):
    from pct.pec_case_identity import case_identity_evidence

    rg = filtri.get("rg", "").strip()
    numero, _, anno = rg.partition("/")
    rg_completo = rg.isascii() and numero.isdecimal() and len(anno) == 4 and anno.isdecimal()
    ufficio = filtri.get("court", "").strip().casefold()
    cliente = filtri.get("client", "").strip().casefold()

    def corrisponde(fascicolo):
        if visibili is not None and fascicolo.id_cliente and fascicolo.id_cliente not in visibili:
            return False
        archivio = getattr(fascicolo, "archivio", None)
        if filtri.get("filtro_archivio") == "zip" and not _text(getattr(archivio, "percorso_zip", "")):
            return False
        if filtri.get("filtro_archivio") == "esiti" and not _text(getattr(archivio, "esito_finale", "")):
            return False
        if cliente not in _fascicolo_client_label(fascicolo).casefold():
            return False
        sede = (fascicolo.tribunale or "").casefold()
        codice = (fascicolo.codice_ufficio_portale or "").strip().casefold()
        if ufficio not in sede and ufficio != codice:
            return False
        if rg_completo:
            return case_identity_evidence({"numero_rg": rg}, fascicolo)["rg_match"]
        return rg.casefold() in (fascicolo.rg_completo or "").casefold()

    return corrisponde


def righe_archivio_fascicoli(
    gf: Any, *, query: str = "", filtro: Callable[[Any], bool] | None = None,
    get_scadenziario: Callable[[], Any] | None = None,
) -> list[dict[str, Any]]:
    if query:
        fascicoli = gf.cerca(testo=query, stato=StatoFascicolo.ARCHIVIATO, archiviati=True)
    else:
        fascicoli = gf.tutti(stato=StatoFascicolo.ARCHIVIATO, archiviati=True)
    if filtro is not None:
        fascicoli = [fascicolo for fascicolo in fascicoli if filtro(fascicolo)]
    scadenze_by_fasc = _all_scadenze_by_fasc(get_scadenziario, fascicoli) if get_scadenziario else None
    return _sort_list_items([_item(fascicolo, scadenze_by_fasc=scadenze_by_fasc, archived=True) for fascicolo in fascicoli], "rg")


def build_react_archivio_payload(*, get_fascicoli: Callable[[], Any], get_scadenziario: Callable[[], Any], query: str = "", filtro: Callable[[Any], bool] | None = None) -> dict[str, Any]:
    items = _safe("archivio", lambda: righe_archivio_fascicoli(
        get_fascicoli(), query=query, filtro=filtro, get_scadenziario=get_scadenziario,
    ), [])
    return {
        "source": "repository_reali",
        "generatedAt": _now(),
        "contracts": _contracts(),
        "summary": _summary(items, archived_count=0, deadlines30=0, deadlines7=0, overdue_deadlines=0, urgent_deadlines=0),
        "cardSummary": _summary(items, archived_count=0, deadlines30=0, deadlines7=0, overdue_deadlines=0, urgent_deadlines=0),
        "items": items,
        "facets": _facets(items),
        "deadlines": [],
        "actions": _list_actions(),
    }


def _client_label(cliente: Any) -> str:
    return _text(getattr(cliente, "nome_completo", "")) or _text(getattr(cliente, "ragione_sociale", "")) or _text(getattr(cliente, "cognome", "")) or "Cliente"


def _client_options(get_clienti: Callable[[], Any]) -> list[dict[str, str]]:
    clienti = _safe("clienti", lambda: get_clienti().tutti(stato=None), [])
    out = []
    for cliente in clienti:
        recapiti = getattr(cliente, "recapiti", None)
        out.append(
            {
                "id": _text(getattr(cliente, "id", "")),
                "label": _client_label(cliente),
                "taxCode": _text(getattr(cliente, "codice_fiscale", "")),
                "vat": _text(getattr(cliente, "partita_iva", "")),
                "email": _text(getattr(recapiti, "email", "") or getattr(cliente, "email", "")),
                "pec": _text(getattr(recapiti, "pec", "") or getattr(cliente, "pec", "")),
                "phone": _text(getattr(recapiti, "telefono", "") or getattr(recapiti, "cellulare", "") or getattr(cliente, "telefono", "")),
                "type": _enum_value(getattr(cliente, "tipo", "")),
                "href": f"/clienti/{_text(getattr(cliente, 'id', ''))}",
            }
        )
    return out


def _soggetto_label(soggetto: Any) -> str:
    return _text(getattr(soggetto, "nome_completo", "")) or "Soggetto"


def _subject_options(
    get_soggetti: Callable[[], Any] | None,
    get_clienti: Callable[[], Any] | None = None,
) -> list[dict[str, str]]:
    if not callable(get_soggetti):
        return []
    soggetti = _safe("soggetti", lambda: get_soggetti().tutti(), [])
    clienti = _safe("clienti", lambda: get_clienti().tutti(), []) if callable(get_clienti) else []
    out: list[dict[str, str]] = []
    for soggetto in soggetti:
        if soggetto_coincide_con_cliente(soggetto, clienti):
            continue
        recapiti = getattr(soggetto, "recapiti", None)
        identificativo = _text(getattr(soggetto, "identificativo", ""))
        out.append(
            {
                "id": _text(getattr(soggetto, "id", "")),
                "label": _soggetto_label(soggetto),
                "taxCode": _text(getattr(soggetto, "codice_fiscale", "")) or identificativo,
                "vat": _text(getattr(soggetto, "partita_iva", "")),
                "email": _text(getattr(recapiti, "email", "")),
                "pec": _text(getattr(recapiti, "pec", "")),
                "phone": _text(getattr(recapiti, "telefono", "") or getattr(recapiti, "cellulare", "")),
                "type": _enum_value(getattr(soggetto, "tipo", "")),
                "qualification": _text(getattr(soggetto, "qualifica", "")),
                "href": f"/soggetti/{_text(getattr(soggetto, 'id', ''))}",
            }
        )
    return sorted((row for row in out if row["id"]), key=lambda row: row["label"].casefold())


def _uffici_cache_path() -> str:
    configured = _text(os.getenv("PCT_UFFICI_DB", ""))
    if configured:
        return configured
    repo_data = Path(__file__).resolve().parents[2] / "data" / "uffici" / "uffici_giudiziari.json"
    if repo_data.exists():
        return str(repo_data)
    return "/data/uffici/uffici_giudiziari.json"


JUDICIAL_OFFICES_SEARCH_HREF = "/api/v1/ui/uffici-giudiziari/opzioni"


def judicial_office_search_options(query: str, *, limit: int = 30) -> list[dict[str, Any]]:
    """Uffici giudiziari che contengono tutte le parole cercate (autocomplete del form).

    FAS-13: il form del fascicolo non scarica piu' l'intero registro
    (oltre 1.300 uffici, ~400 KB); chiede solo le voci che servono mentre
    l'avvocato scrive. Il valore inviato dal form resta il nome dell'ufficio.
    """
    tokens = [token for token in _text(query).casefold().split() if token]
    if not tokens:
        return []
    limit = max(1, min(int(limit or 30), 60))
    out: list[dict[str, Any]] = []
    for option in _judicial_office_options():
        testo = f"{option['label']} {option['code']} {option['ministerialCode']}".casefold()
        if all(token in testo for token in tokens):
            out.append(option)
            if len(out) >= limit:
                break
    return out


def _judicial_office_selected_options(*names: Any) -> list[dict[str, Any]]:
    """Solo l'ufficio gia' indicato nel fascicolo: serve a mostrarne codici e PEC."""
    wanted = {_text(name).casefold() for name in names if _text(name)}
    if not wanted:
        return []
    return [option for option in _judicial_office_options() if option["value"].casefold() in wanted]


def _judicial_office_options() -> list[dict[str, Any]]:
    try:
        from pct.uffici_giudiziari import TIPI_UFFICIO, get_gestore

        uffici = get_gestore(_uffici_cache_path()).carica()
    except Exception:
        return []
    out: list[dict[str, Any]] = []
    for ufficio in uffici:
        nome = _text(ufficio.get("nome"))
        if not nome:
            continue
        tipo = _text(ufficio.get("tipo"))
        tipo_label = _text((TIPI_UFFICIO.get(tipo) or ("", tipo))[1], tipo)
        distretto = _text(ufficio.get("distretto"))
        label_parts = [nome]
        if tipo_label and tipo_label.casefold() not in nome.casefold():
            label_parts.append(tipo_label)
        if distretto and distretto.casefold() not in nome.casefold():
            label_parts.append(distretto)
        out.append(
            {
                "value": nome,
                "label": " - ".join(label_parts),
                "code": _text(ufficio.get("codice")),
                "ministerialCode": _text(ufficio.get("codice_ministero")),
                "district": distretto,
                "pec": _text(ufficio.get("pec") or ufficio.get("pec_ministero")),
                "kind": tipo_label,
                "services": [
                    _text(servizio)
                    for servizio in (ufficio.get("servizi_ministero") or [])
                    if _text(servizio)
                ],
            }
        )
    return sorted(out, key=lambda row: (str(row.get("kind", "")).casefold(), str(row.get("label", "")).casefold()))


def _deposit_office_payload(fascicolo: Any) -> dict[str, Any]:
    office_name = _text(getattr(fascicolo, "tribunale", ""))
    base = {
        "name": office_name,
        "code": "",
        "ministerialCode": "",
        "district": "",
        "pec": "",
        "kind": "",
        "verified": False,
        "message": "IUSENTRA deve risolvere automaticamente PEC e codice ufficio prima del deposito.",
    }
    if not office_name:
        return {
            **base,
            "message": "Ufficio giudiziario non impostato nella pratica: IUSENTRA non può risolvere automaticamente PEC e codice ufficio.",
        }

    profile = getattr(fascicolo, "profilo_deposito", None)
    if not isinstance(profile, dict):
        raw_profile = _text(getattr(fascicolo, "profilo_deposito_json", ""))
        if raw_profile:
            try:
                parsed_profile = json.loads(raw_profile)
                profile = parsed_profile if isinstance(parsed_profile, dict) else {}
            except Exception:
                profile = {}
        else:
            profile = {}

    profile_office = profile.get("ufficio") if isinstance(profile, dict) else {}
    profile_name = office_name
    profile_pec = ""
    profile_code = ""
    profile_ministerial_code = ""
    profile_district = ""
    profile_kind = ""
    profile_verified = False
    if isinstance(profile_office, dict):
        profile_name = _text(profile_office.get("nome"), office_name)
        profile_pec = _text(profile_office.get("pec") or profile.get("pec"))
        profile_code = _text(
            profile_office.get("codice_iusentra")
            or profile_office.get("codice")
            or profile_office.get("codice_ufficio")
        )
        profile_ministerial_code = _text(
            profile_office.get("codice_ministero")
            or profile_office.get("codice_pst")
            or profile_office.get("codice_ministeriale")
        )
        profile_district = _text(profile_office.get("distretto"))
        profile_kind = _text(profile_office.get("tipo"))
        profile_verified = bool(
            profile_pec
            and (profile_code or profile_ministerial_code)
            and (profile_office.get("pec_verificata") is True or profile.get("pec_verificata") is True)
        )
    profile_complete = bool(profile_pec and (profile_code or profile_ministerial_code))

    try:
        from pct.uffici_giudiziari import TIPI_UFFICIO, get_gestore, risolvi_ufficio

        offices = get_gestore(_uffici_cache_path()).carica()
    except Exception:
        if profile_complete:
            return {
                "name": profile_name,
                "code": profile_code,
                "ministerialCode": profile_ministerial_code,
                "district": profile_district,
                "pec": profile_pec,
                "kind": profile_kind,
                "verified": profile_verified,
                "message": (
                    f"PEC e codice ufficio presenti nel profilo deposito per {profile_name}."
                    if profile_verified
                    else f"PEC e codice ufficio presenti nel profilo deposito per {profile_name}: la prova controlla il certificato dell'ufficio."
                ),
            }
        return {
            **base,
            "message": "Catalogo uffici non disponibile: IUSENTRA non ha potuto risolvere automaticamente PEC e codice ufficio.",
        }

    wanted_terms = [
        profile_name,
        office_name,
        profile_code,
        profile_ministerial_code,
        profile_pec,
    ]
    wanted_terms = [_text(term).casefold() for term in wanted_terms if _text(term)]

    def _office_field_values(row: dict[str, Any]) -> tuple[str, ...]:
        return (
            _text(row.get("nome")).casefold(),
            _text(row.get("codice")).casefold(),
            _text(row.get("codice_ministero")).casefold(),
            _text(row.get("pec")).casefold(),
            _text(row.get("pec_ministero")).casefold(),
        )

    office = None
    # TAR, Consiglio di Stato e CGARS scritti a mano («TAR di Reggio Calabria»,
    # «Tribunale amministrativo del Veneto»): la ricerca per somiglianza trovava
    # uffici ordinari (Tribunale di Napoli Nord, Giudice di Pace di Taranto). La
    # sede si ricava da regione e città; «TAR» senza luogo resta da indicare.
    from pct.pat_formweb.letture import codice_ufficio_da_testo, giustizia_amministrativa

    amministrativo = next((t for t in (profile_name, office_name) if _text(t) and giustizia_amministrativa(_text(t))), "")
    if amministrativo:
        codice_amministrativo = codice_ufficio_da_testo(amministrativo)
        office = next((row for row in offices if _text(row.get("codice")) == codice_amministrativo), None) if codice_amministrativo else None
        if office is None and not profile_complete:
            return {
                **base,
                "message": f"«{office_name}» non indica la sede del giudice amministrativo: scrivi regione o città (es. «TAR Calabria - Reggio Calabria»).",
            }
    for term in ([] if amministrativo else wanted_terms):
        try:
            office = risolvi_ufficio(term, cache_path=_uffici_cache_path())
        except Exception:
            office = None
        if office is not None:
            break

    if office is None and not amministrativo:
        office = next(
        (row for row in offices if any(term in _office_field_values(row) for term in wanted_terms)),
        None,
        )
    if office is None and not amministrativo:
        name_terms = [term for term in wanted_terms[:2] if term]
        office = next(
            (
                row
                for row in offices
                if any(term in _text(row.get("nome")).casefold() for term in name_terms)
            ),
            None,
        )
    if office is None and not profile_complete:
        return {
            **base,
            "message": f"IUSENTRA non ha trovato '{office_name}' nel catalogo uffici: aggiorna il catalogo o correggi l'ufficio della pratica.",
        }
    if office is None and profile_complete:
        return {
            "name": profile_name,
            "code": profile_code,
            "ministerialCode": profile_ministerial_code,
            "district": profile_district,
            "pec": profile_pec,
            "kind": profile_kind,
            "verified": profile_verified,
            "message": (
                f"PEC e codice ufficio presenti nel profilo deposito per {profile_name}."
                if profile_verified
                else f"PEC e codice ufficio presenti nel profilo deposito per {profile_name}: la prova controlla il certificato dell'ufficio."
            ),
        }

    office_type = _text(office.get("tipo"))
    kind = _text((TIPI_UFFICIO.get(office_type) or ("", office_type))[1], office_type)
    pec = _text(profile_pec or office.get("pec") or office.get("pec_ministero"))
    catalog_name = _text(office.get("nome"), office_name)
    name = profile_name if profile_name and profile_name.casefold() != office_name.casefold() else catalog_name
    code = _text(profile_code or office.get("codice"))
    ministerial_code = _text(profile_ministerial_code or office.get("codice_ministero"))
    resolved = bool(pec and (code or ministerial_code))
    completed_from_catalog = bool(
        office
        and (
            (not profile_pec and pec)
            or (not profile_code and code)
            or (not profile_ministerial_code and ministerial_code)
        )
    )
    return {
        "name": name,
        "code": code,
        "ministerialCode": ministerial_code,
        "district": profile_district or _text(office.get("distretto")),
        "pec": pec,
        "kind": profile_kind or kind,
        "verified": resolved,
        "message": (
            f"PEC e codice ufficio risolti automaticamente dal catalogo uffici per {name}."
            if completed_from_catalog or resolved
            else f"IUSENTRA non ha risolto automaticamente PEC e codice ufficio per {name}: aggiorna il catalogo uffici o correggi l'ufficio della pratica."
        ),
    }


def _codice_oggetto_from_source(source: Any) -> dict[str, str]:
    codice = _text(getattr(source, "codice_oggetto_pst", ""))
    if not codice or not codice_oggetto_pst_entry(codice):
        return {
            "codiceOggettoPst": "",
            "fonteCodiceOggetto": "",
            "fileFonteCodiceOggetto": "",
        }
    resolved = codice_oggetto_pst_payload(codice)
    return {
        "codiceOggettoPst": resolved["codice_oggetto_pst"],
        "fonteCodiceOggetto": _text(getattr(source, "fonte_codice_oggetto", "")) or resolved["fonte_codice_oggetto"],
        "fileFonteCodiceOggetto": _text(getattr(source, "file_fonte_codice_oggetto", "")) or resolved["file_fonte_codice_oggetto"],
    }


def _query_prefill(query: dict[str, str]) -> dict[str, Any]:
    """Nuovo fascicolo aperto da una comunicazione di cancelleria (agenda): titolo, RG, anno e giudice già letti dalla PEC."""
    valori = {"title": _text(query.get("titolo")), "numeroRg": _text(query.get("numero_rg")),
              "annoRg": _text(query.get("anno_rg")), "judge": _text(query.get("giudice"))}
    if oggetto := _text(query.get("oggetto")) or valori["title"]:
        valori["object"] = oggetto
    return {chiave: valore for chiave, valore in valori.items() if valore}


def _source_practice_prefill(query: dict[str, str], get_preventivi: Callable[[], Any] | None) -> dict[str, Any]:
    if not callable(get_preventivi):
        return {}
    manager = _safe("preventivi_prefill", get_preventivi, None)
    if manager is None:
        return {}
    source: Any | None = None
    preventivo: Any | None = None
    source_kind = ""
    source_preventivo = _text(query.get("source_preventivo"))
    source_conferimento = _text(query.get("source_conferimento"))
    if source_conferimento:
        source = _safe("conferimento_prefill", lambda: manager.get_conferimento(source_conferimento), None)
        source_kind = "conferimento"
        pid = _text(getattr(source, "id_preventivo", "")) if source else ""
        preventivo = _safe("preventivo_conferimento_prefill", lambda: manager.get_preventivo(pid), None) if pid else None
    elif source_preventivo:
        preventivo = _safe("preventivo_prefill", lambda: manager.get_preventivo(source_preventivo), None)
        source = preventivo
        source_kind = "preventivo"
    if source is None:
        return {}
    reference = source
    codice_source = reference if _text(getattr(reference, "codice_oggetto_pst", "")) else preventivo
    codice_payload = _codice_oggetto_from_source(codice_source) if codice_source else _codice_oggetto_from_source(reference)
    amount = getattr(reference, "compenso_pattuito", None)
    if amount in (None, "") and preventivo is not None:
        amount = getattr(preventivo, "totale", "")
    title = _text(getattr(reference, "oggetto", "")) or _text(getattr(preventivo, "oggetto", ""))
    return {
        "title": title,
        "object": title,
        "clientId": _text(getattr(reference, "id_cliente", "")) or _text(getattr(preventivo, "id_cliente", "")),
        "id_cliente": _text(getattr(reference, "id_cliente", "")) or _text(getattr(preventivo, "id_cliente", "")),
        "leadLawyer": _text(getattr(reference, "avvocato_referente", "")),
        "procedureType": _text(getattr(reference, "tipo_procedimento", "")) or _text(getattr(preventivo, "tipo_procedimento", "")),
        "practiceId": _text(getattr(reference, "id_pratica", "")) or _text(getattr(preventivo, "id_pratica", "")),
        "practiceArea": _text(getattr(reference, "area_pratica", "")) or _text(getattr(preventivo, "area_pratica", "")),
        "proceduraOperativaCodice": _text(getattr(reference, "procedura_operativa_codice", "")) or _text(getattr(preventivo, "procedura_operativa_codice", "")),
        "quotedValue": str(getattr(preventivo, "totale", "") or ""),
        "quotedValueRaw": str(getattr(preventivo, "totale", "") or ""),
        "agreedFee": str(amount or ""),
        "agreedFeeRaw": str(amount or ""),
        "sourceKind": source_kind,
        **codice_payload,
    }


def _form_fascicolo_payload(
    fascicolo: Any | None,
    *,
    studio_avvocato_titolare: str = "",
) -> dict[str, Any] | None:
    if not fascicolo:
        return None
    lead_lawyer = _lead_lawyer_label(getattr(fascicolo, "avvocato_referente", ""), studio_avvocato_titolare)
    base = _item(fascicolo)
    base.update(
        {
            "editRevision": _text(getattr(fascicolo, "revisione_modifica", "")),
            "object": _text(getattr(fascicolo, "oggetto", "")),
            "counterparty": _text(getattr(fascicolo, "controparte", "")),
            "counterpartyTaxCode": _text(getattr(fascicolo, "cf_controparte", "")),
            "judge": _text(getattr(fascicolo, "giudice", "")),
            "section": _text(getattr(fascicolo, "sezione", "")),
            "sectionRole": _text(getattr(fascicolo, "ruolo_sezione", "")),
            "opposingLawyer": _text(getattr(fascicolo, "avvocato_controparte", "")),
            "claimantsCount": int(getattr(fascicolo, "numero_attori", 0) or 0),
            "respondentsCount": int(getattr(fascicolo, "numero_convenuti", 0) or 0),
            "holderRole": _text(getattr(fascicolo, "qualifica_giudiziale_titolare", "")),
            "externalFolderLink": _text(getattr(fascicolo, "link_cartella_esterna", "")),
            "groupName": _text(getattr(fascicolo, "nome_gruppo", "")),
            "cciNumber": _text(getattr(fascicolo, "numero_cci", "")),
            "leadLawyer": lead_lawyer,
            "studioLeadLawyer": _text(studio_avvocato_titolare),
            "dominus": _text(getattr(fascicolo, "avvocato_dominus", "")),
            "value": str(getattr(fascicolo, "valore_causa", "") or ""),
            "quotedValue": str(getattr(fascicolo, "valore_preventivato", "") or ""),
            "agreedFee": str(getattr(fascicolo, "compenso_pattuito", "") or ""),
            "procedureType": _text(getattr(fascicolo, "tipo_procedimento", "")),
            "practiceId": _text(getattr(fascicolo, "id_pratica", "")),
            "practiceArea": _text(getattr(fascicolo, "area_pratica", "")),
            "proceduraOperativaCodice": _text(getattr(fascicolo, "procedura_operativa_codice", "")),
            "codiceOggettoPst": _codice_oggetto_label(fascicolo),
            "codiceGuidaPratica": _text(getattr(fascicolo, "codice_guida_pratica", "")),
            "fonteCodiceOggetto": _text(getattr(fascicolo, "fonte_codice_oggetto", "")),
            "fileFonteCodiceOggetto": _text(getattr(fascicolo, "file_fonte_codice_oggetto", "")),
            "riferimentoCartaceo": _text(getattr(fascicolo, "riferimento_cartaceo", "")),
            "attorePrincipale": _text(getattr(fascicolo, "attore_principale", "")),
            "istruttorePmGip": _text(getattr(fascicolo, "istruttore_pm_gip", "")),
            "cancelliere": _text(getattr(fascicolo, "cancelliere", "")),
            "ctu": _text(getattr(fascicolo, "ctu", "")),
            "ctp": _text(getattr(fascicolo, "ctp", "")),
            "statoPraticaOperativa": _text(getattr(fascicolo, "stato_pratica_operativa", "")),
            "customText1": _text(getattr(fascicolo, "testo_personalizzabile_1", "")),
            "customText2": _text(getattr(fascicolo, "testo_personalizzabile_2", "")),
            "personalizzabile": bool(getattr(fascicolo, "personalizzabile", False)),
            "fascicoloVeloce": bool(getattr(fascicolo, "fascicolo_veloce", False)),
            "documentiInizialiCount": int(getattr(fascicolo, "documenti_iniziali_count", 0) or 0),
            "emailInizialiCount": int(getattr(fascicolo, "email_iniziali_count", 0) or 0),
            "dataAperturaIso": _text(getattr(fascicolo, "data_apertura", "")),
            "dataChiusuraIso": _text(getattr(fascicolo, "data_chiusura", "")),
            "firstHearing": _date_label(getattr(fascicolo, "data_prima_udienza", "")),
            "citationNotification": _date_label(getattr(fascicolo, "data_notifica_citazione", "")),
            "nextHearing": _date_label(getattr(fascicolo, "data_prossima_udienza", "")),
            "notes": str(getattr(fascicolo, "note", "") or ""),
            "reservedNotes": _italian_dates_in_text(getattr(fascicolo, "note_riservate", "")),
            "source": _text(getattr(fascicolo, "source", "")),
            "sourceExternalId": _text(getattr(fascicolo, "source_external_id", "")),
            "lastSyncAt": _date_label(getattr(fascicolo, "last_sync_at", "")),
            "syncStatus": _text(getattr(fascicolo, "sync_status", "")),
            "importLogId": _text(getattr(fascicolo, "import_log_id", "")),
            "hasConflicts": bool(getattr(fascicolo, "has_conflicts", False)),
            "documentSyncEnabled": bool(getattr(fascicolo, "document_sync_enabled", False)),
            "eventsSyncEnabled": bool(getattr(fascicolo, "events_sync_enabled", False)),
            "complianceControlsEnabled": bool(getattr(fascicolo, "compliance_controls_enabled", True)),
            "archiveReady": bool(getattr(fascicolo, "archivio_pronto", False)),
            "typeRaw": _enum_value(getattr(fascicolo, "tipo", "")),
            "statusRaw": _enum_value(getattr(fascicolo, "stato", "")),
            "clientId": _text(getattr(fascicolo, "id_cliente", "")),
            "id_cliente": _text(getattr(fascicolo, "id_cliente", "")),
            "tribunale": _text(getattr(fascicolo, "tribunale", "")),
            "numeroRg": _text(getattr(fascicolo, "numero_rg", "")),
            "numero_rg": _text(getattr(fascicolo, "numero_rg", "")),
            "annoRg": str(getattr(fascicolo, "anno_rg", "") or ""),
            "anno_rg": str(getattr(fascicolo, "anno_rg", "") or ""),
            "valueRaw": str(getattr(fascicolo, "valore_causa", "") or ""),
            "quotedValueRaw": str(getattr(fascicolo, "valore_preventivato", "") or ""),
            "agreedFeeRaw": str(getattr(fascicolo, "compenso_pattuito", "") or ""),
            "firstHearingIso": _text(getattr(fascicolo, "data_prima_udienza", "")),
            "citationNotificationIso": _text(getattr(fascicolo, "data_notifica_citazione", "")),
            "nextHearingIso": _text(getattr(fascicolo, "data_prossima_udienza", "")),
        }
    )
    return base


def _deposit_channel_for_type(tipo: str) -> dict[str, str]:
    raw = str(tipo or "").strip().upper()
    if raw == "PENALE":
        return {"channel": "PDP_PENALE", "portal": "PDP", "label": "PDP Penale"}
    if raw == "AMMINISTRATIVO":
        return {"channel": "PAT_AMMINISTRATIVO", "portal": "PAT", "label": "PAT Amministrativo"}
    if raw == "TRIBUTARIO":
        return {"channel": "PTT_TRIBUTARIO", "portal": "PTT", "label": "PTT / SIGIT Tributario"}
    return {"channel": "PCT_TELEMATICO", "portal": "PCT", "label": "PCT / PST Civile"}


def _new_fascicolo_guardrails(query: dict[str, str], fascicolo: Any | None = None) -> dict[str, Any]:
    tipo = query.get("tipo") or _enum_value(getattr(fascicolo, "tipo", "")) or "CIVILE"
    channel = _deposit_channel_for_type(tipo)
    return {
        "available": True,
        "title": "Presidio apertura fascicolo",
        "portal": channel["portal"],
        "channel": channel["channel"],
        "channelLabel": channel["label"],
        "mode": "opening",
        "blocking": [],
        "warnings": [
            {
                "code": "DOCUMENTI_PREDEPOSITO_DOPO_CREAZIONE",
                "message": (
                    "La Guida Pratica resta facoltativa. I dati salvati qui alimentano fascicolo, Lex, documenti "
                    "e controlli quando decidi di usarli."
                ),
                "field": "documenti",
            }
        ],
        "requiredOpeningFields": ["titolo", "tipo", "oggetto", "autorità giudiziaria", "controparte"],
        "nextStep": {
            "label": "Dopo la creazione resta nel fascicolo",
            "href": "",
        },
    }


def build_react_fascicolo_form_payload(
    *,
    get_fascicoli: Callable[[], Any],
    get_clienti: Callable[[], Any],
    get_soggetti: Callable[[], Any] | None = None,
    get_preventivi: Callable[[], Any] | None = None,
    id_fasc: str | None = None,
    query: dict[str, Any] | None = None,
    correction_context: dict[str, Any] | None = None,
    studio_avvocato_titolare: str = "",
) -> dict[str, Any]:
    query = {str(k): _text(v) for k, v in (query or {}).items()}
    fascicolo = _safe("fascicolo", lambda: get_fascicoli().get(id_fasc), None) if id_fasc else None
    source_prefill = {} if fascicolo else {**_query_prefill(query), **_source_practice_prefill(query, get_preventivi)}
    if source_prefill.get("clientId") and not query.get("id_cliente"):
        query["id_cliente"] = _text(source_prefill.get("clientId"))
    mode = "edit" if id_fasc else "new"
    action = f"/fascicoli/{id_fasc}/modifica" if id_fasc else "/fascicoli/nuovo"
    detail = f"/fascicoli/{id_fasc}" if id_fasc else "/fascicoli"
    guardrails = _new_fascicolo_guardrails(query, fascicolo)
    linked_subjects: list[dict[str, str]] = []
    if fascicolo and callable(get_soggetti):
        parti_fascicolo = _safe("soggetti_form_parti", lambda: get_soggetti().parti_fascicolo(_text(id_fasc)), [])
        clienti_form = _safe("clienti_form_parti", lambda: get_clienti().tutti(stato=None), [])
        cliente_form = _safe("cliente_form_parti", lambda: get_clienti().get(getattr(fascicolo, "id_cliente", "")), None)
        linked_subjects = _parties(parti_fascicolo, cliente=cliente_form, clienti=clienti_form)
    workflow = None
    if query.get("source_preventivo") or query.get("source_conferimento"):
        workflow = {
            "title": "Apertura pratica guidata",
            "badges": [value for value in [query.get("source_preventivo"), query.get("source_conferimento"), query.get("from_page")] if value],
            "summary": "Il fascicolo conservera' il collegamento con preventivo e conferimento tramite i campi nascosti storici.",
            "checklist": [
                "Verifica dati cliente, controparte e ufficio giudiziario.",
                "Controlla valore causa, compenso pattuito e tipo procedimento.",
                "Dopo la creazione carica documenti, scadenze e attività iniziali.",
            ],
            "values": [
                {"label": "Preventivo origine", "value": query.get("source_preventivo", "n.d."), "mono": True},
                {"label": "Conferimento origine", "value": query.get("source_conferimento", "n.d."), "mono": True},
            ],
        }
    return {
        "source": "repository_reali",
        "generatedAt": _now(),
        "mode": mode,
        "action": action,
        "backHref": f"/fascicoli/{id_fasc}" if id_fasc else "/fascicoli",
        "detailHref": detail,
        "query": query,
        "clients": _client_options(get_clienti),
        "subjects": _subject_options(get_soggetti, get_clienti),
        "linkedSubjects": linked_subjects,
        "judicialOffices": _judicial_office_selected_options(
            getattr(fascicolo, "tribunale", "") if fascicolo else query.get("tribunale", ""),
        ),
        "judicialOfficesSearch": JUDICIAL_OFFICES_SEARCH_HREF,
        "types": _select_options(TipoFascicolo),
        "states": _select_options(StatoFascicolo),
        "studio": {
            "leadLawyer": _text(studio_avvocato_titolare),
        },
        "fascicolo": _form_fascicolo_payload(
            fascicolo,
            studio_avvocato_titolare=studio_avvocato_titolare,
        ) or {
            "leadLawyer": _text(studio_avvocato_titolare),
            "studioLeadLawyer": _text(studio_avvocato_titolare),
            **source_prefill,
        },
        "workflow": workflow,
        "correction": correction_context or {"active": False, "title": "", "help": "", "highlight": ""},
        "guardrails": guardrails,
    }


def _client_payload(cliente: Any) -> dict[str, Any] | None:
    if not cliente:
        return None
    recapiti = getattr(cliente, "recapiti", None)
    indirizzo = getattr(cliente, "indirizzo", None)
    address = " ".join(
        part
        for part in [
            _text(getattr(indirizzo, "via", "")),
            _text(getattr(indirizzo, "cap", "")),
            _text(getattr(indirizzo, "comune", "")),
            _text(getattr(indirizzo, "provincia", "")),
        ]
        if part
    )
    return {
        "id": _text(getattr(cliente, "id", "")),
        "name": _client_label(cliente),
        "taxCode": _text(getattr(cliente, "codice_fiscale", "")),
        "vat": _text(getattr(cliente, "partita_iva", "")),
        "email": _text(getattr(recapiti, "email", "") or getattr(cliente, "email", "")),
        "pec": _text(getattr(recapiti, "pec", "") or getattr(cliente, "pec", "")),
        "phone": _text(getattr(recapiti, "telefono", "") or getattr(recapiti, "cellulare", "") or getattr(cliente, "telefono", "")),
        "address": address,
        "href": f"/clienti/{_text(getattr(cliente, 'id', ''))}",
    }


def _profile(fascicolo: Any, *, apps: Iterable[Any] | None = None, studio_avvocato_titolare: str = "") -> list[dict[str, Any]]:
    source_snapshot = getattr(fascicolo, "source_snapshot", None)
    source_counts = dict(source_snapshot.get("counts") or {}) if isinstance(source_snapshot, dict) else {}
    source_summary = ""
    if source_counts:
        source_summary = ", ".join(
            f"{label} {int(source_counts.get(key) or 0)}"
            for key, label in (
                ("parti", "parti"),
                ("documenti", "documenti"),
                ("depositi", "depositi"),
                ("eventi", "eventi"),
            )
            if int(source_counts.get(key) or 0)
        )
    rows = [
        ("Cliente", _fascicolo_client_label(fascicolo), False, f"/clienti/{_text(getattr(fascicolo, 'id_cliente', ''))}" if _text(getattr(fascicolo, "id_cliente", "")) else ""),
        ("Controparte", getattr(fascicolo, "controparte", ""), False, ""),
        ("Tribunale", getattr(fascicolo, "tribunale", ""), False, ""),
        ("N. registro", _rg(fascicolo), True, ""),
        ("Rif. interno", getattr(fascicolo, "numero", ""), True, ""),
        ("Sezione", getattr(fascicolo, "sezione", ""), False, ""),
        ("Giudice", getattr(fascicolo, "giudice", ""), False, ""),
        ("Oggetto pratica", getattr(fascicolo, "tipo_procedimento", ""), False, ""),
        ("Codice oggetto", _codice_oggetto_label(fascicolo), True, ""),
        ("Attore principale", getattr(fascicolo, "attore_principale", ""), False, ""),
        ("C.T.U.", getattr(fascicolo, "ctu", ""), False, ""),
        ("C.T.P.", getattr(fascicolo, "ctp", ""), False, ""),
        ("Avv. referente", _lead_lawyer_label(getattr(fascicolo, "avvocato_referente", ""), studio_avvocato_titolare), False, ""),
        ("Avv. dominus", getattr(fascicolo, "avvocato_dominus", ""), False, ""),
        ("Valore causa", _euro(getattr(fascicolo, "valore_causa", 0)), False, ""),
        ("Compenso pattuito", _euro(getattr(fascicolo, "compenso_pattuito", 0)), False, ""),
        ("Apertura", _date_label(getattr(fascicolo, "data_apertura", "")), False, ""),
        ("Prima udienza", _date_label(getattr(fascicolo, "data_prima_udienza", "")), False, ""),
        (*_hearing_row(fascicolo, apps), False, ""),
        ("Chiusura", _date_label(_closure_date_value(fascicolo)), False, ""),
        ("Fonte portale", _portal_source_label(getattr(fascicolo, "source", "")), False, ""),
        ("Dati letti dal portale", source_summary, False, ""),
        ("Ultimo allineamento", _date_label(getattr(fascicolo, "last_sync_at", "")) if _text(getattr(fascicolo, "last_sync_at", "")) else "", False, ""),
    ]
    return [
        {"label": label, "value": _text(value, "n.d."), "mono": mono, "href": href}
        for label, value, mono, href in rows
        if _text(value) and _text(value) not in {"EUR 0,00", "€ 0,00"}
    ]


def _notifica_portal_acquisition_href(fascicolo: Any, release: dict[str, Any] | None = None) -> str:
    release = release or {}
    source_text = _text(release.get("fontePortale") or release.get("servizioPortale")).upper()
    if "PDP" in source_text:
        # Il PDP non ha API: si torna alla sezione «Deposito penale» del fascicolo.
        return f"/fascicoli/{_text(getattr(fascicolo, 'id', ''))}#penale-pdp"
    elif "PAT" in source_text or "SIGA" in source_text:
        base = "/portali/pat/acquisizione"
    elif "PTT" in source_text or "SIGIT" in source_text:
        base = "/portali/ptt/acquisizione"
    else:
        base = "/portali/pst/acquisizione"
    params = [
        ("id_fasc", _text(getattr(fascicolo, "id", ""))),
        ("fascicolo_id", _text(getattr(fascicolo, "id", ""))),
        ("mode", "update_existing"),
        ("focus", "documenti"),
        ("numero", _text(getattr(fascicolo, "numero_rg", ""))),
        ("anno", _text(getattr(fascicolo, "anno_rg", ""))),
        ("ufficio", _text(getattr(fascicolo, "tribunale", ""))),
        ("id_deposito_pct", _text(release.get("depositoId"))),
        ("id_deposito", _text(release.get("idDepositoEsterno"))),
        ("id_documento", _text(release.get("documentoId") or release.get("riferimentoPortale"))),
        ("documento_portale", _text(release.get("nome"))),
        ("single_document", "1"),
        ("pec_id", _text(release.get("pecId"))),
        ("hash", _text(release.get("hashSha256"))),
        ("non_duplicare_documenti", "1"),
        ("fase_successiva", "relata_notifica"),
    ]
    query = "&".join(f"{quote(key)}={quote(value)}" for key, value in params if value)
    return f"{base}?{query}#acquisizione-portale" if query else f"{base}#acquisizione-portale"


def _normalise_office_document_name(value: Any) -> str:
    raw = _text(value).lower()
    if raw.endswith(".pdf.p7m"):
        raw = raw[:-4]
    elif raw.endswith(".p7m") and ".pdf" not in raw:
        raw = raw[:-4]
    return re.sub(r"[^a-z0-9]+", "", raw)


def _office_pec_messages() -> list[Any]:
    try:
        from web.helpers import get_email_pec

        return list(get_email_pec().tutte())[:500]
    except Exception:
        return []


def _notification_relata(fascicolo: Any, office_pec_messages: list[Any] | None = None) -> dict[str, Any]:
    fid = _text(getattr(fascicolo, "id", ""))
    pec_evidence = office_notification_evidence_from_pec(
        fascicolo,
        _office_pec_messages() if office_pec_messages is None else office_pec_messages,
    )
    raw_pending_releases = [item for item in pec_evidence if not item.get("acquisito")]
    historical_pending_releases = [
        item
        for item in raw_pending_releases
        if (effective := _notification_release_effective_datetime(item)) is not None
        and effective <= NOTIFICATION_HISTORICAL_CUTOFF
    ]
    pending_releases = [item for item in raw_pending_releases if item not in historical_pending_releases]
    local_documents = list(getattr(fascicolo, "documenti", []) or [])

    def _doc_haystack(doc: Any) -> str:
        return " ".join(
            _text(value).lower()
            for value in (
                getattr(doc, "nome", ""),
                getattr(doc, "nome_originale", ""),
                getattr(doc, "nome_portale", ""),
                getattr(doc, "tipo_atto_portale", ""),
                getattr(doc, "classificazione_portale", ""),
                getattr(doc, "note", ""),
                " ".join(str(item) for item in (getattr(doc, "tags", []) or [])),
            )
        )

    office_names = {
        _normalise_office_document_name(item.get("nome"))
        for item in pec_evidence
        if item.get("acquisito")
    }
    office_hashes = {
        _text(item.get("hashSha256")).lower()
        for item in pec_evidence
        if item.get("acquisito") and _text(item.get("hashSha256"))
    }

    def _document_hashes(doc: Any) -> set[str]:
        return {
            value
            for value in (
                _text(getattr(doc, "hash_contenuto_sha256", "")).lower(),
                _text(getattr(doc, "hash_sha256", "")).lower(),
            )
            if value
        }

    office_documents = [
        doc
        for doc in local_documents
        if _normalise_office_document_name(getattr(doc, "nome", "") or getattr(doc, "nome_originale", "") or getattr(doc, "nome_portale", "")) in office_names
        or bool(_document_hashes(doc) & office_hashes)
        or "comunicazione_cancelleria" in _doc_haystack(doc)
        or ("notifica" in _doc_haystack(doc) and any(token in _doc_haystack(doc) for token in ("sentenza", "ordinanza", "decreto", "provvedimento")))
    ]
    notification_kinds = {id(doc): _notification_proof_kind_for_document(doc) for doc in local_documents}
    # L'archivio delle letture ha letto il contenuto: una relata, una ricevuta o un
    # atto notificato riconosciuti nel testo valgono anche se il nome del file non lo dice.
    prove_archivio = _prove_notifica_archivio(fascicolo)
    for doc in local_documents:
        if notification_kinds.get(id(doc)):
            continue
        kind = prove_archivio.get(_document_id(doc))
        if kind in {"relata", "rac", "rdac", "atto_notificato", "attestazione", "deposito_prova", "comunicazione_cancelleria"}:
            notification_kinds[id(doc)] = kind
    relata_documents = [doc for doc in local_documents if notification_kinds.get(id(doc)) == "relata"]
    notified_act_documents = [doc for doc in local_documents if notification_kinds.get(id(doc)) == "atto_notificato"]
    signed_relata = [
        doc
        for doc in relata_documents
        if document_has_real_digital_signature(doc)
    ]
    proof_documents = [
        doc
        for doc in local_documents
        if notification_kinds.get(id(doc)) in {"atto_notificato", "pec", "rac", "rdac", "attestazione", "deposito_prova"}
    ]
    proof_deposit_documents = [doc for doc in local_documents if notification_kinds.get(id(doc)) == "deposito_prova"]
    # Le ricevute provano la notifica dell'atto solo se successive all'atto da notificare (G-3, 10/11/2026).
    office_dates = [
        when for doc in office_documents
        if not any(token in _doc_haystack(doc) for token in ("originale notificato", "attestazione"))
        and (when := _notification_document_effective_datetime(doc)) is not None
    ]
    latest_office = max(office_dates).date() if office_dates else None

    def _receipt_after_act(doc: Any) -> bool:
        when = _notification_document_effective_datetime(doc)
        return latest_office is None or when is None or when.date() >= latest_office

    accepted_receipts = [doc for doc in local_documents if notification_kinds.get(id(doc)) == "rac" and _receipt_after_act(doc)]
    delivered_receipts = [doc for doc in local_documents if notification_kinds.get(id(doc)) == "rdac" and _receipt_after_act(doc)]
    last_receipt = max(
        (when for doc in local_documents if notification_kinds.get(id(doc)) in {"rac", "rdac"}
         and (when := _notification_document_effective_datetime(doc)) is not None),
        default=None,
    )
    # Un deposito del ricorso già notificato può appartenere a una fase anteriore.
    # Le ricevute della notifica successiva non dimostrano il deposito della loro prova.
    if last_receipt is not None:
        proof_deposit_documents = [
            doc for doc in proof_deposit_documents
            if (when := _notification_document_effective_datetime(doc)) is not None
            and when.date() >= last_receipt.date()
        ]

    def _open_proof(documents: list[Any]) -> str:
        doc = max(
            (doc for doc in documents if _document_id(doc)),
            key=lambda doc: _notification_document_effective_datetime(doc) or datetime.min,
            default=None,
        )
        doc_id = _document_id(doc)
        return f"/fascicoli/{quote(fid)}/documenti/{quote(doc_id)}/visualizza" if fid and doc_id else ""

    has_rac, has_rdac = bool(accepted_receipts), bool(delivered_receipts)
    notification_already_sent = any(
        notification_kinds.get(id(doc)) in {"pec", "rac", "rdac", "atto_notificato", "deposito_prova"}
        for doc in local_documents
    )
    proof_complete = bool(has_rac and has_rdac)
    proof_deposited = bool(proof_deposit_documents and (proof_complete or notification_already_sent))
    legacy_assessment = _notification_legacy_assessment(
        local_documents,
        notification_kinds,
        historical_pending_releases,
    )
    legacy_assumed_handled = bool(legacy_assessment["legacyAssumedHandled"])
    first_release = pending_releases[0] if pending_releases else {}
    acquisition_href = _notifica_portal_acquisition_href(fascicolo, first_release)
    prepare_href = _notifiche_legali_operation_href(
        fid,
        phase="notifica",
        documents=office_documents,
        entry_source="presidio" if office_documents else "",
    )
    deposit_href = _notifiche_legali_operation_href(fid, phase="deposito")
    if pending_releases:
        status = "da_acquisire"
        status_label = "Provvedimento da scaricare dal portale"
        tone = "warning"
        primary_href = _text(first_release.get("acquisitionHref")) or acquisition_href
        primary_label = "Scarica dal portale"
    elif proof_deposited:
        status = "prova_depositata"
        status_label = "Prova notifica depositata"
        tone = "success"
        primary_href = _open_proof(proof_deposit_documents)
        primary_label = "Apri prova depositata"
    elif proof_complete:
        status = "prova_raccolta"
        status_label = "Ricevute di notifica presenti"
        tone = "warning"
        primary_href = _open_proof(delivered_receipts) or deposit_href
        primary_label = "Controlla prova"
    elif legacy_assumed_handled:
        status = "storico_gestito"
        status_label = "Storico notifiche già gestito"
        tone = "success"
        primary_href = f"/fascicoli/{quote(fid)}#relata-notifica" if fid else "#relata-notifica"
        primary_label = "Controlla storico"
    elif office_documents and not relata_documents:
        status = "da_preparare"
        status_label = "Relata da preparare"
        tone = "warning"
        primary_href = prepare_href
        primary_label = "Prepara relata"
    elif relata_documents and not signed_relata:
        status = "da_firmare"
        status_label = "Relata da firmare"
        tone = "warning"
        primary_href = relata_documents[0].id and f"/fascicoli/{quote(fid)}/documenti/{quote(_text(relata_documents[0].id))}/firma"
        primary_label = "Firma relata"
    elif notification_already_sent and not proof_complete:
        status = "ricevute_da_completare"
        status_label = "Ricevute notifica da completare"
        tone = "warning"
        primary_href = _open_proof(delivered_receipts) or deposit_href
        primary_label = "Controlla prova"
    elif signed_relata and not proof_documents:
        status = "pronta_invio"
        status_label = "Relata pronta per revisione e invio"
        tone = "success"
        primary_href = prepare_href
        primary_label = "Apri notifica"
    else:
        status = "nessuna_notifica"
        status_label = "Nessuna notifica in lavorazione"
        tone = "neutral"
        primary_href = prepare_href
        primary_label = "Apri notifica"
    if not proof_deposited:
        primary_href = primary_href or prepare_href
    release_step_status = "da_acquisire" if pending_releases else "superato" if office_documents or historical_pending_releases else "monitorato"
    release_step_detail = (
        f"{len(pending_releases)} documento/i comunicati via PEC da scaricare dal portale"
        if pending_releases
        else f"{len(historical_pending_releases)} comunicazione/i PEC storiche entro il 19/07/2026 considerate già gestite."
        if historical_pending_releases
        else "Nessuna PEC d'ufficio pendente."
    )
    acquisition_step_status = (
        "da_acquisire" if pending_releases else
        "superato" if office_documents or proof_deposited or legacy_assumed_handled else "da_completare"
    )
    acquisition_step_detail = (
        f"{len(office_documents)} documento/i già nei Documenti e atti."
        if office_documents
        else "Gli atti della notifica risultano nella prova di deposito collegata."
        if proof_deposited and not pending_releases
        else "Storico notifiche chiuso dallo studio fino al 19/07/2026."
        if legacy_assumed_handled
        else "Integra solo il provvedimento indicato dalla PEC senza duplicare gli atti già presenti."
    )
    relata_step_status = "superato" if relata_documents or legacy_assumed_handled else "da_preparare" if office_documents else "in_attesa"
    relata_step_detail = (
        f"{len(relata_documents)} relata/e nel fascicolo."
        if relata_documents
        else "Notifiche storiche già dichiarate eseguite dallo studio."
        if legacy_assumed_handled
        else "La relata sarà generata dai dati della pratica e dai documenti collegati."
    )
    firma_step_status = (
        "superato"
        if signed_relata or notification_already_sent or proof_complete or proof_deposited or legacy_assumed_handled
        else "da_firmare"
        if relata_documents
        else "in_attesa"
    )
    firma_step_detail = (
        "Notifica già eseguita: non viene richiesto di rifirmare la relata."
        if notification_already_sent or proof_complete or proof_deposited or legacy_assumed_handled
        else "Nessun invio automatico senza revisione finale."
    )
    proof_step_status = (
        "superato" if status in {"prova_depositata", "storico_gestito"}
        else "da_completare" if proof_documents or signed_relata or notification_already_sent
        else "in_attesa"
    )
    proof_step_detail = (
        "Deposito della prova registrato. Apri il documento collegato."
        if status == "prova_depositata"
        else "Storico notifiche chiuso dallo studio fino al 19/07/2026."
        if status == "storico_gestito"
        else f"{len(proof_documents)} documenti candidati alla prova. Da riscontrare il collegamento alla notifica e il deposito."
        if proof_documents
        else "Dopo l'invio PEC collega RAC e RdAC originali, senza creare una nuova notifica."
    )
    steps = [
        {
            "id": "rilascio_portale",
            "label": "PEC ufficio",
            "status": release_step_status,
            "detail": release_step_detail,
        },
        {
            "id": "acquisizione",
            "label": "Documento in atti",
            "status": acquisition_step_status,
            "detail": acquisition_step_detail,
        },
        {
            "id": "relata",
            "label": "Relata notifica",
            "status": relata_step_status,
            "detail": relata_step_detail,
        },
        {
            "id": "firma",
            "label": "Firma e revisione avvocato",
            "status": firma_step_status,
            "detail": firma_step_detail,
        },
        {
            "id": "prova",
            "label": "RAC, RdAC e deposito prova",
            "status": proof_step_status,
            "detail": proof_step_detail,
        },
    ]
    monitored_documents = []
    seen_monitored_documents: set[str] = set()
    for doc in (office_documents + notified_act_documents + relata_documents + proof_documents):
        kind = notification_kinds.get(id(doc)) or ("documento_ufficio" if doc in office_documents else "prova")
        key = _notification_proof_key(doc, kind)
        if key in seen_monitored_documents:
            continue
        seen_monitored_documents.add(key)
        if doc in signed_relata:
            doc_status = "firmato"
        elif kind == "atto_notificato":
            doc_status = "documento_notificato"
        elif kind in {"rac", "rdac"}:
            doc_status = "ricevuta_presente"
        elif kind == "deposito_prova":
            doc_status = "depositato"
        elif kind == "pec":
            doc_status = "inviato"
        else:
            doc_status = "acquisito"
        doc_id = _text(getattr(doc, "id", ""))
        monitored_name = _document_name_with_signature_suffix(
            doc,
            _professional_document_name(doc, Counter()),
            getattr(doc, "nome", ""),
            getattr(doc, "nome_originale", ""),
            getattr(doc, "nome_portale", ""),
            getattr(doc, "percorso", ""),
        )
        monitored_documents.append(
            {
                "id": doc_id,
                "name": monitored_name,
                "kind": kind,
                "kindLabel": _notification_kind_label(kind),
                "status": doc_status,
                "statusLabel": _notification_status_label(doc_status),
                "href": f"/fascicoli/{quote(fid)}/documenti/{quote(doc_id)}/visualizza" if fid and doc_id else "",
            }
        )
        if len(monitored_documents) >= 20:
            break
    system_notification = status_label
    if pending_releases:
        system_notification = "PEC dell'ufficio ricevuta: scarica dal portale solo il provvedimento indicato e collegalo ai Documenti e atti prima della relata."
    elif proof_deposited:
        system_notification = "Notifica già eseguita e prova già depositata nel fascicolo: nessuna nuova notifica da preparare."
    elif notification_already_sent and not proof_complete:
        system_notification = "Notifica già inviata: completa RAC e RdAC originali per depositare la prova, senza preparare un nuovo invio."
    elif proof_complete:
        system_notification = ("Sono presenti ricevute PEC. Verifica per ciascun atto che relata, messaggio e consegna "
                               "si riferiscano allo stesso destinatario prima di usare o depositare la prova.")
    if legacy_assumed_handled and status == "storico_gestito":
        system_notification = "Fino al 19/07/2026 lo studio ha dichiarato le notifiche eseguite: nessuna nuova notifica da preparare; il presidio resta attivo solo per eventi dal 20/07/2026."
    return {
        "status": status,
        "statusLabel": status_label,
        "tone": tone,
        "releaseDetected": bool(pending_releases),
        "notificationAlreadySent": notification_already_sent,
        "proofComplete": proof_complete,
        "proofDeposited": proof_deposited,
        "legacyAssumedHandled": legacy_assumed_handled,
        "legacyNotificationSignals": int(legacy_assessment["legacySignalCount"]),
        "strictNotificationSignals": int(legacy_assessment["strictSignalCount"]),
        "historicalCutoff": "19/07/2026",
        "strictTrackingFrom": "20/07/2026",
        "legacyEffectiveAt": _date_label_optional(legacy_assessment["legacyEffectiveAt"]),
        "legacyBasis": legacy_assessment["basis"],
        "pendingPortalDocuments": len(pending_releases),
        "portalDocuments": len(office_documents),
        "officeDocuments": len(office_documents),
        "relataDocuments": len(relata_documents),
        "signedRelataDocuments": len(signed_relata),
        "proofDocuments": len(proof_documents),
        "proofDepositDocuments": len(proof_deposit_documents),
        "acquisitionHref": acquisition_href,
        "prepareHref": prepare_href,
        "depositHref": deposit_href,
        "primaryHref": primary_href,
        "primaryLabel": primary_label,
        "systemNotification": system_notification,
        "releasedDocuments": pending_releases[:20],
        "documents": monitored_documents,
        "steps": steps,
    }


def _saved_document_catalog_by_id(fascicolo: Any) -> dict[str, DocumentCatalogClassification]:
    payments = getattr(fascicolo, "pagamenti", {}) or {}
    marker = _presidio_documentale_marker(payments)
    classifications = marker.get("classifications") if isinstance(marker, dict) else []
    if not isinstance(classifications, list):
        return {}
    by_id: dict[str, DocumentCatalogClassification] = {}
    fallback_by_name: dict[str, DocumentCatalogClassification] = {}

    def _make_catalog(row: dict[str, Any]) -> DocumentCatalogClassification | None:
        code = _text(row.get("code") or row.get("classification")).lower()
        label = _text(row.get("label"))
        evidence = _text(row.get("source"), "Presidio documentale salvato")
        if code in {"contributo_unificato_pagamento", "contributo_unificato"}:
            return DocumentCatalogClassification(
                role="contributo_unificato",
                label=label or "Contributo unificato / pagamento",
                section="pagamenti",
                confidence=96,
                evidence=evidence,
                tipo_documento=TipoDocumento.ALLEGATO,
                deposit_role="contributo_unificato",
                deposit_candidate=True,
            )
        if code in {"sentenza_strutturale", "sentenza"}:
            return DocumentCatalogClassification(
                role="provvedimento",
                label=label or "Sentenza",
                section="provvedimenti",
                confidence=94,
                evidence=evidence,
                tipo_documento=TipoDocumento.SENTENZA,
                deposit_role="allegato",
                deposit_candidate=True,
            )
        if code in {"deposito_pct", "deposito_telematico"}:
            return DocumentCatalogClassification(
                role="comunicazione",
                label=label or "Deposito telematico PCT",
                section="comunicazioni",
                confidence=90,
                evidence=evidence,
                tipo_documento=TipoDocumento.DEPOSITO_PCT,
                deposit_role="allegato",
                deposit_candidate=False,
            )
        return None

    for row in classifications:
        if not isinstance(row, dict):
            continue
        catalog = _make_catalog(row)
        if catalog is None:
            continue
        document_id = _text(row.get("documentId") or row.get("document_id") or row.get("id"))
        if document_id:
            by_id[document_id] = catalog
        source_name = _clean_document_filename(row.get("documentoFonte") or row.get("filename") or row.get("name"))
        if source_name:
            fallback_by_name[source_name.casefold()] = catalog
    if fallback_by_name:
        for doc in getattr(fascicolo, "documenti", []) or []:
            did = _text(getattr(doc, "id", ""))
            if not did or did in by_id:
                continue
            names = {
                _clean_document_filename(getattr(doc, "nome", "")),
                _clean_document_filename(getattr(doc, "nome_originale", "")),
                _clean_document_filename(getattr(doc, "nome_portale", "")),
            }
            for name in names:
                catalog = fallback_by_name.get(name.casefold()) if name else None
                if catalog:
                    by_id[did] = catalog
                    break
    return by_id


def _sql_document_catalog_by_id(fascicolo: Any) -> dict[str, Any]:
    """Legge esclusivamente il catalogo SQL corrente, senza avviare pipeline.

    Il dettaglio React non deve mai far passare un'etichetta ricavata dal nome
    del file come se fosse una lettura. La pipeline è esplicita e la pagina
    visualizza qui solo il suo esito persistito per il tenant proprietario.
    """

    if not has_app_context():
        return {}
    fid = _text(getattr(fascicolo, "id", ""))
    if not fid:
        return {}
    try:
        from web.services.document_intelligence_runtime import (
            build_document_ai_service,
            document_ai_tenant_id,
        )

        assignments = build_document_ai_service().repository.list_catalog_assignments(
            document_ai_tenant_id(),
            fid,
        )
    except Exception:
        return {}
    by_document: dict[str, Any] = {}
    current_hashes = {
        _text(getattr(doc, "id", "")): _text(getattr(doc, "hash_contenuto_sha256", ""))
        for doc in (getattr(fascicolo, "documenti", []) or [])
    }
    for assignment in assignments:
        document_id = _text(getattr(assignment, "document_id", ""))
        if document_id not in current_hashes:
            continue
        current_hash = current_hashes.get(document_id)
        if current_hash and current_hash != _text(getattr(assignment, "document_sha256", "")):
            continue
        if document_id and document_id not in by_document:
            by_document[document_id] = assignment
    return by_document


def _document_catalog_from_saved_type(doc: Any) -> DocumentCatalogClassification:
    try:
        current_type = getattr(doc, "tipo", TipoDocumento.ALTRO)
        tipo = current_type if isinstance(current_type, TipoDocumento) else TipoDocumento(_enum_value(current_type))
    except ValueError:
        tipo = TipoDocumento.ALTRO
    mapping: dict[TipoDocumento, tuple[str, str, str, int, str, bool]] = {
        TipoDocumento.RICORSO: ("atto_principale", "Ricorso - atto principale", "atti", 95, "atto_principale", True),
        TipoDocumento.CITAZIONE: ("atto_principale", "Citazione - atto principale", "atti", 92, "atto_principale", True),
        TipoDocumento.COMPARSA: ("atto_processuale", "Comparsa / memoria difensiva", "atti", 88, "allegato", True),
        TipoDocumento.MEMORIA: ("atto_processuale", "Memoria", "atti", 88, "allegato", True),
        TipoDocumento.SENTENZA: ("provvedimento", "Sentenza", "provvedimenti", 92, "allegato", True),
        TipoDocumento.ORDINANZA: ("provvedimento", "Ordinanza", "provvedimenti", 90, "allegato", True),
        TipoDocumento.DECRETO: ("provvedimento", "Decreto", "provvedimenti", 90, "allegato", True),
        TipoDocumento.VERBALE: ("provvedimento", "Verbale", "provvedimenti", 86, "allegato", True),
        TipoDocumento.PROCURA: ("procura", "Procura alle liti", "procure", 90, "procura", True),
        TipoDocumento.NOTIFICA: ("notifica", "Notifica / prova notifica", "notifiche", 90, "allegato", True),
        TipoDocumento.DEPOSITO_PCT: ("comunicazione", "Deposito telematico PCT", "comunicazioni", 88, "allegato", False),
        TipoDocumento.COMUNICAZIONE: ("comunicazione", "Comunicazione", "comunicazioni", 82, "allegato", False),
        TipoDocumento.CONTRATTO: ("contratto", "Contratto / incarico", "contratti", 84, "allegato", True),
        TipoDocumento.PARCELLA: ("economico", "Parcella / documento economico", "pagamenti", 88, "allegato", False),
        TipoDocumento.ALLEGATO: ("allegato", "Allegato", "allegati", 72, "allegato", True),
    }
    role, label, section, confidence, deposit_role, deposit_candidate = mapping.get(
        tipo,
        ("da_verificare", "Da verificare", "da-verificare", 35, "allegato", False),
    )
    document_tags = {_text(tag).casefold() for tag in (getattr(doc, "tags", []) or [])}
    if tipo == TipoDocumento.COMUNICAZIONE and "email-iniziali" in document_tags:
        label = "Comunicazione / ricevuta"
    return DocumentCatalogClassification(
        role=role,
        label=label,
        section=section,
        confidence=confidence,
        evidence="Tipo documento salvato nel fascicolo",
        tipo_documento=tipo,
        deposit_role=deposit_role,
        deposit_candidate=deposit_candidate,
    )


def _documents(fascicolo: Any, *, gestore_fascicoli: Any | None = None, solo_inventario: bool = False) -> list[dict[str, Any]]:
    fid = _text(getattr(fascicolo, "id", ""))
    out = []
    local_portal_refs: set[tuple[str, str]] = set()
    local_document_hashes: set[str] = set()
    local_document_name_keys: set[str] = set()
    depositi = getattr(fascicolo, "depositi_pct", []) or []
    id_depositi_portale = {
        _text(getattr(deposito, "id", "")): _text(getattr(deposito, "id_deposito_esterno", ""))
        for deposito in depositi if _text(getattr(deposito, "id", ""))
    }

    def _empty_actions() -> dict[str, str]:
        return {
            "preview": "",
            "download": "",
            "acquire": "",
            "edit": "",
            "sign": "",
            "pdfa": "",
            "attest": "",
            "metadata": "",
            "delete": "",
        }

    def _portal_acquisition_href(row: dict[str, Any], dep: Any, source: str) -> str:
        source_text = _text(source).upper()
        if "PDP" in source_text:
            return f"/fascicoli/{fid}#penale-pdp"
        elif "PAT" in source_text or "SIGA" in source_text:
            base = "/portali/pat/acquisizione"
        elif "PTT" in source_text or "SIGIT" in source_text:
            base = "/portali/ptt/acquisizione"
        else:
            base = "/portali/pst/acquisizione"
        id_documento = _text(row.get("id_documento") or row.get("id_documento_portale"))
        params = [
            ("id_fasc", fid),
            ("fascicolo_id", fid),
            ("mode", "update_existing"),
            ("id_deposito_pct", _text(getattr(dep, "id", ""))),
            ("id_deposito", _text(row.get("id_deposito") or getattr(dep, "id_deposito_esterno", ""))),
            ("id_documento", id_documento or _text(row.get("id_cat") or row.get("id_repeatto") or row.get("msg_id"))),
            ("documento_portale", _text(row.get("nome"))),
        ]
        if base == "/portali/pst/acquisizione":
            from pct.pec_case_identity import _case_role
            from pct.polisWeb import chiave_registro_polisweb

            numero, anno = _case_role(fascicolo) or ("", "")
            ufficio = _text(getattr(fascicolo, "tribunale", ""))
            codice_ufficio = _text(getattr(fascicolo, "codice_ufficio_portale", ""))
            params.extend([
                ("numero", numero if numero != "0" else ""),
                ("anno", anno if numero != "0" else ""),
                ("ufficio", ufficio),
                ("ufficio_codice", codice_ufficio),
                ("registro_portale", chiave_registro_polisweb(
                    getattr(fascicolo, "registro_portale", "") or getattr(fascicolo, "tipo_registro", ""),
                )),
                ("id_fascicolo_portale", _text(getattr(fascicolo, "id_fascicolo_portale", ""))),
                ("id_dfa", _text(getattr(fascicolo, "id_dfa", ""))),
                ("sub_procedimento", _text(getattr(fascicolo, "sub_procedimento", ""))),
                ("servizio_pst", _text(getattr(fascicolo, "servizio_pst", ""))),
            ])
            if id_documento and numero and numero != "0" and (ufficio or codice_ufficio):
                params.extend([("single_document", "1"), ("non_duplicare_documenti", "1")])
        query = "&".join(f"{quote(key)}={quote(value)}" for key, value in params if value)
        return f"{base}?{query}#acquisizione-portale" if query else f"{base}#acquisizione-portale"

    def _portal_ref(field: str, value: Any) -> tuple[str, str] | None:
        text = _text(value)
        return (field, text) if text else None

    def _signature_state(doc: Any, *display_names: Any) -> dict[str, Any]:
        fallback_signed = document_has_real_digital_signature(doc) and not document_has_signed_container(
            doc,
            *display_names,
        )
        fallback = {
            "signed": fallback_signed,
            "profile": "verified" if fallback_signed else "",
            "ready": fallback_signed,
            "missing": [],
            "needs_refresh": False,
        }
        if solo_inventario:
            # Il metadato non attesta gli attributi richiesti per il deposito.
            return {**fallback, "ready": False}
        if gestore_fascicoli is None or not fid or not _text(getattr(doc, "id", "")):
            return fallback
        try:
            if hasattr(gestore_fascicoli, "percorso_documento_lettura"):
                path = gestore_fascicoli.percorso_documento_lettura(fid, _text(getattr(doc, "id", "")))
            else:
                path = gestore_fascicoli.percorso_documento(fid, _text(getattr(doc, "id", "")))
        except OSError:
            return fallback
        except Exception:
            return {"signed": False, "profile": "", "ready": False, "missing": [], "needs_refresh": False}
        from web.services.firma_documento_cache import esito_firma

        nomi = tuple(_text(nome) for nome in (*display_names, getattr(doc, "nome", ""), getattr(doc, "nome_originale", ""),
                                               getattr(doc, "nome_portale", ""), fallback_signed))
        # Lo stesso file non modificato non si rilegge né si decifra a ogni apertura della scheda (V21).
        return esito_firma(str(path), nomi, lambda: _signature_state_from_file(doc, path, fallback, display_names))

    def _signature_state_from_file(doc: Any, path: Any, fallback: dict[str, Any], display_names: tuple[Any, ...]) -> dict[str, Any]:
        try:
            raw_data = Path(path).read_bytes()
            from web.services.document_crypto import decrypt_doc

            data = decrypt_doc(raw_data)
        except OSError:
            return fallback
        except Exception:
            return {
                "signed": False,
                "profile": "",
                "ready": False,
                "missing": [],
                "needs_refresh": False,
            }
        signed = document_bytes_have_real_digital_signature(
            data,
            *display_names,
            getattr(doc, "nome", ""),
            getattr(doc, "nome_originale", ""),
            getattr(doc, "nome_portale", ""),
            str(path),
        )
        if busta_cades_valida(data):
            missing = attributi_cades_bes_mancanti(data)
            return {
                "signed": True,
                "profile": "cades_legacy" if missing else "cades_bes",
                "ready": not missing,
                "missing": missing,
                "needs_refresh": bool(missing),
            }
        if signed:
            return {
                "signed": True,
                "profile": "pades" if data.startswith(b"%PDF-") else "verified",
                "ready": True,
                "missing": [],
                "needs_refresh": False,
            }
        return {**fallback, "present": _firma_presente_non_verificata(data, doc, display_names)}

    def _firma_presente_non_verificata(data: bytes, doc: Any, display_names: tuple[Any, ...]) -> bool:
        """Il file contiene una firma (busta CAdES/.p7m o firma PAdES) che la verifica crittografica non conferma."""
        from pct.document_signature_state import is_signed_container_name

        if is_signed_container_name(*display_names, getattr(doc, "nome", ""), getattr(doc, "nome_originale", "")):
            return True
        if data.startswith(b"%PDF-"):
            try:
                from pct.firma import analizza_firma_documento

                return bool(analizza_firma_documento(data, _text(getattr(doc, "nome", ""))))
            except Exception:
                return False
        if data[:1] == b"\x30":
            try:
                from asn1crypto import cms

                return cms.ContentInfo.load(data)["content_type"].native == "signed_data"
            except Exception:
                return False
        return False

    local_documents = list(getattr(fascicolo, "documenti", []) or [])
    saved_catalog = _saved_document_catalog_by_id(fascicolo)
    sql_catalog = _sql_document_catalog_by_id(fascicolo)

    display_name_counters: Counter[str] = Counter()
    for doc in local_documents:
        did = _text(getattr(doc, "id", ""))
        technical_name = _clean_document_filename(getattr(doc, "nome", ""))
        original_name = (
            _clean_document_filename(getattr(doc, "nome_portale", ""))
            or _clean_document_filename(getattr(doc, "nome_originale", ""))
        )
        base_name = _professional_document_name(doc, display_name_counters)
        name = _document_name_with_signature_suffix(
            doc,
            base_name,
            technical_name,
            getattr(doc, "nome_originale", ""),
            getattr(doc, "nome_portale", ""),
            getattr(doc, "percorso", ""),
        )
        signature_state = _signature_state(doc, name, technical_name)
        signed = bool(signature_state["signed"])
        raw_type = _enum_value(getattr(doc, "tipo", "ALTRO")).replace("_", " ")
        operational_catalog = saved_catalog.get(did) or _document_catalog_from_saved_type(doc)
        assignment = sql_catalog.get(did)
        # Il tipo è visibile all'avvocato: non esporre il valore tecnico
        # dell'enum. La catalogazione dal contenuto, quando disponibile,
        # resta riportata separatamente con evidenza e confidenza.
        display_type = _document_type_label(getattr(doc, "tipo", ""))
        catalog_method = "contenuto"
        catalog_status = ""
        catalog_source_state = ""
        if assignment is not None:
            catalog_role = _text(getattr(assignment, "document_nature", "")) or operational_catalog.role
            catalog_label = _text(getattr(assignment, "document_label", ""))
            catalog_section = _text(getattr(assignment, "document_section", "")) or operational_catalog.section
            catalog_confidence = int(getattr(assignment, "confidence", 0) or 0)
            catalog_evidence = _text(getattr(assignment, "reason", ""))
            deposit_role = _text(getattr(assignment, "deposit_role", "")) or operational_catalog.deposit_role
            deposit_candidate = bool(getattr(assignment, "deposit_candidate", False))
            catalog_status = _text(getattr(assignment, "status", ""))
            catalog_source_state = _text(getattr(assignment, "source_state", ""))
            if catalog_source_state == "manual_override":
                catalog_method = "manuale"
        else:
            # Il tipo già salvato serve solo a ordinare il fascicolo: non è una
            # classificazione dal contenuto e non viene mostrato come tale.
            catalog_role = operational_catalog.role
            catalog_label = ""
            catalog_section = operational_catalog.section
            catalog_confidence = 0
            catalog_evidence = "Nessuna classificazione dal contenuto disponibile: indicizza il documento prima di usarlo come esito catalografico."
            deposit_role = operational_catalog.deposit_role
            deposit_candidate = False
            catalog_method = "da_indicizzare"
            catalog_status = "waiting_for_content"
            catalog_source_state = ""
        if _enum_value(getattr(doc, "tipo", "")).upper() == "COMUNICAZIONE" and "email-iniziali" in {
            _text(tag).casefold() for tag in (getattr(doc, "tags", []) or [])
        }:
            display_type = "Comunicazione / ricevuta"
        for value in (
            getattr(doc, "nome", ""),
            getattr(doc, "nome_originale", ""),
            getattr(doc, "nome_portale", ""),
            getattr(doc, "percorso", ""),
        ):
            name_key = _normalise_office_document_name(value)
            if name_key:
                local_document_name_keys.add(name_key)
        for attr in ("hash_contenuto_sha256", "hash_sha256"):
            digest = _text(getattr(doc, attr, "")).lower()
            if digest:
                local_document_hashes.add(digest)
        for ref in (
            _portal_ref("id_documento", getattr(doc, "id_documento_portale", "")),
            _portal_ref("id_cat", getattr(doc, "id_cat_portale", "")),
            _portal_ref("id_repeatto", getattr(doc, "id_repeatto_portale", "")),
            _portal_ref("msg_id", getattr(doc, "msg_id_portale", "")),
        ):
            if ref:
                local_portal_refs.add(ref)
        out.append(
            {
                "_sortAt": _parse_datetime(
                    getattr(doc, "data_caricamento", "")
                    or getattr(doc, "data_deposito_portale", "")
                    or getattr(doc, "data_documento", "")
                ),
                "id": did,
                "name": name,
                "type": display_type,
                "rawType": raw_type,
                "size": _bytes_label(getattr(doc, "dimensione_bytes", 0)),
                "uploadedAt": _date_label_optional(getattr(doc, "data_caricamento", "")),
                "documentDate": _date_label_optional(getattr(doc, "data_documento", "")),
                "notes": _short(_italian_dates_in_text(getattr(doc, "note", "")), 180),
                "tags": _visible_document_tags(doc, display_name=name, technical_name=original_name),
                "signed": signed,
                "pdfa": _versione_pdfa(doc),
                "signatureProfile": signature_state["profile"],
                "signatureReadyForDeposit": signature_state["ready"],
                "signatureMissingAttributes": signature_state["missing"],
                "signatureNeedsRefresh": signature_state["needs_refresh"],
                # Esito della verifica sui byte del file: valida, presente ma non confermata, oppure nessuna firma
                # digitale nel file (copie, PEC, ricevute: è la condizione normale dei documenti ricevuti).
                "signatureCheck": "valida" if signed else ("non_confermata" if signature_state.get("present") else "assente"),
                # Le bozze preparate dal software non sono documenti del fascicolo: il catalogo le mostra a parte.
                "studioDraft": e_bozza_del_software(doc),
                "statusLabel": "Firma CAdES-BES da aggiornare" if signature_state["needs_refresh"] else (
                    "Firmato" if signed else ("Firma non verificata" if solo_inventario else "Da firmare")
                ),
                "statusTone": "warning" if signature_state["needs_refresh"] else ("success" if signed else "warning"),
                "source": _source_label_for_document(doc),
                "portalName": _clean_document_filename(getattr(doc, "nome_portale", "")) or (_clean_document_filename(getattr(doc, "nome_originale", "")) if not _technical_filename(getattr(doc, "nome_originale", "")) else ""),
                "portalClass": _portal_class_for_document(doc),
                "portalSender": _text(getattr(doc, "mittente_portale", "")),
                "portalDate": _date_label_optional(getattr(doc, "data_deposito_portale", "")),
                "hash": _text(getattr(doc, "hash_sha256", "")),
                "portalDocumentId": _text(getattr(doc, "id_documento_portale", "")),
                "portalIdCat": _text(getattr(doc, "id_cat_portale", "")),
                "portalIdRepeatto": _text(getattr(doc, "id_repeatto_portale", "")),
                "portalMessageId": _text(getattr(doc, "msg_id_portale", "")),
                "portalDepositId": _text(getattr(doc, "id_deposito_esterno", ""))
                or id_depositi_portale.get(_text(getattr(doc, "id_deposito_pct", "")), ""),
                "portalParentId": _text(getattr(doc, "id_documento_padre_portale", "")),
                "catalogRole": catalog_role,
                "catalogLabel": catalog_label,
                "catalogSection": catalog_section,
                "catalogConfidence": catalog_confidence,
                "catalogEvidence": catalog_evidence,
                "catalogMethod": catalog_method,
                "catalogStatus": catalog_status,
                "catalogSourceState": catalog_source_state,
                "depositRole": deposit_role,
                "depositCandidate": deposit_candidate,
                "pecOrigin": origine_pec(doc),
                "actions": {
                    "preview": f"/fascicoli/{fid}/documenti/{did}/visualizza",
                    "download": f"/fascicoli/{fid}/documenti/{did}/scarica",
                    "edit": f"/fascicoli/{fid}/documenti/{did}/editor",
                    "sign": f"/fascicoli/{fid}/documenti/{did}/firma",
                    # PDF/A e attestazione solo sui PDF; la conversione non si offre su un documento già
                    # PDF/A, firmato (la firma si romperebbe) o acquisito dal portale (si conserva com'è).
                    "pdfa": f"/fascicoli/{fid}/documenti/{did}/converti-pdfa" if not solo_inventario and _pdfa_convertibile(doc, signed) else "",
                    "attest": f"/fascicoli/{fid}/documenti/{did}/attestazione" if _e_pdf(doc) else "",
                    "metadata": f"/fascicoli/{fid}/documenti/{did}/metadati",
                    "rename": f"/fascicoli/{fid}/documenti/{did}/rinomina",
                    "delete": f"/fascicoli/{fid}/documenti/{did}/elimina",
                    "acquire": "",
                },
            }
        )

    seen_portal_docs: set[tuple[str, str, str]] = set()
    for dep in depositi:
        dep_id = _text(getattr(dep, "id", ""))
        for index, row in enumerate(getattr(dep, "documenti_portale", []) or []):
            if not isinstance(row, dict):
                continue
            ref_candidates = [
                _portal_ref("id_documento", row.get("id_documento") or row.get("id_documento_portale")),
                _portal_ref("id_cat", row.get("id_cat")),
                _portal_ref("id_repeatto", row.get("id_repeatto")),
                _portal_ref("msg_id", row.get("msg_id")),
            ]
            refs = {ref for ref in ref_candidates if ref}
            if refs & local_portal_refs:
                continue
            row_name_key = _normalise_office_document_name(row.get("nome"))
            row_hash = _text(row.get("sha256") or row.get("hash_sha256") or row.get("hash")).lower()
            if row_hash and row_hash in local_document_hashes:
                continue
            # Il nome è un ripiego per i cataloghi storici senza identificativi.
            # Un atto identificato può avere lo stesso nome di un altro già acquisito.
            if not refs and row_name_key and row_name_key in local_document_name_keys:
                continue
            name = _text(row.get("nome"), "Documento ufficiale")
            portal_identifier = _text(row.get("id_documento") or row.get("id_cat") or row.get("id_repeatto") or row.get("msg_id"))
            key = (
                portal_identifier,
                "" if portal_identifier else _text(row.get("id_deposito") or getattr(dep, "id_deposito_esterno", "") or dep_id),
                name.casefold(),
            )
            if key in seen_portal_docs:
                continue
            seen_portal_docs.add(key)
            source = _text(getattr(dep, "fonte_portale", "")) or _text(getattr(dep, "servizio_portale", ""), "Portale")
            actions = _empty_actions()
            actions["acquire"] = _portal_acquisition_href(row, dep, source)
            out.append(
                {
                    "_sortAt": _parse_datetime(row.get("data_deposito") or row.get("data_documento")),
                    "id": f"portale-{dep_id or 'deposito'}-{index}",
                    "name": name,
                    "type": _text(row.get("tipo") or row.get("tipo_atto"), "Documento ufficiale"),
                    "rawType": _text(row.get("tipo") or row.get("tipo_atto"), "Documento ufficiale"),
                    "size": _bytes_label(row.get("dimensione_bytes", 0)),
                    "uploadedAt": "",
                    "documentDate": _date_label_optional(row.get("data_deposito") or row.get("data_documento")),
                    "notes": "Documento censito dal portale ufficiale. Per visualizzarlo va acquisito dal PST con sessione autenticata o Local Signer del PC.",
                    "tags": ["Catalogo portale", source],
                    "signed": False,
                    "statusLabel": "Da acquisire",
                    "statusTone": "info",
                    "source": source,
                    "portalName": name,
                    "portalClass": _text(row.get("tipo_atto") or row.get("tipo")),
                    "portalSender": _text(row.get("mittente")),
                    "portalDate": _date_label_optional(row.get("data_deposito") or row.get("data_documento")),
                    "hash": "",
                    "portalDocumentId": _text(row.get("id_documento") or row.get("id_documento_portale")),
                    "portalIdCat": _text(row.get("id_cat")),
                    "portalIdRepeatto": _text(row.get("id_repeatto")),
                    "portalMessageId": _text(row.get("msg_id")),
                    "portalDepositId": _text(row.get("id_deposito") or getattr(dep, "id_deposito_esterno", "")),
                    "portalParentId": _text(row.get("id_documento_padre") or row.get("parent_id_documento")),
                    "catalogRole": "da_verificare",
                    "catalogLabel": "",
                    "catalogSection": "da-verificare",
                    "catalogConfidence": 0,
                    "catalogEvidence": "Metadati del portale disponibili; il contenuto non è ancora nel fascicolo e non è stato letto.",
                    "catalogMethod": "metadati_portale",
                    "catalogStatus": "waiting_for_acquisition",
                    "catalogSourceState": "",
                    "depositRole": "allegato",
                    "depositCandidate": False,
                    "actions": actions,
                }
            )
    out.sort(key=lambda item: item.get("_sortAt") or datetime.min, reverse=True)
    for item in out:
        item.pop("_sortAt", None)
    return out


_PORTAL_ACTIVITY_TYPES_HIDDEN_FROM_TIMELINE = {
    "DEPOSITO_ATTI",
    "COMUNICAZIONE_CANCELLERIA",
}

_ACTIVITY_TYPES_WITH_DEDICATED_SECTIONS = {
    "COMUNICAZIONE_CANCELLERIA",
}


def _clean_key(value: Any) -> str:
    return re.sub(r"\s+", " ", _text(value).casefold()).strip()


def _activity_is_portal_noise(att: Any) -> bool:
    if not _text(getattr(att, "id_deposito_pct", "")):
        return False
    tipo = _enum_value(getattr(att, "tipo", "")).upper()
    title = _text(getattr(att, "titolo", "")).casefold()
    description = _text(getattr(att, "descrizione", "")).casefold()
    return (
        tipo in _PORTAL_ACTIVITY_TYPES_HIDDEN_FROM_TIMELINE
        or "deposito da portale" in title
        or "documenti censiti da" in description
    )


def _activity_is_technical_acquisition(att: Any) -> bool:
    """Riconosce acquisizioni/sincronizzazioni che non sono atti processuali."""

    tipo = _enum_value(getattr(att, "tipo", "")).upper()
    title = _clean_key(getattr(att, "titolo", ""))
    description = _clean_key(getattr(att, "descrizione", ""))
    technical_markers = (
        "acquisizione file ufficiali",
        "download ufficiale completo via local signer",
        "acquisiti localmente da polisweb / pst",
        "acquisizione guidata da polisweb",
    )
    return tipo in {"CONSULTAZIONE", "SINCRONIZZAZIONE", "IMPORTAZIONE"} and any(
        marker in f"{title} {description}" for marker in technical_markers
    )


def _activity_group_key(att: Any) -> tuple[str, str, str]:
    tipo = _enum_value(getattr(att, "tipo", "")).upper()
    raw_date = _text(getattr(att, "data", ""))
    title = _clean_key(getattr(att, "titolo", ""))
    if tipo == "UDIENZA":
        activity_id = _text(getattr(att, "id", ""))
        if activity_id:
            return (tipo, raw_date, f"activity:{activity_id}")
        hearing_identity = "|".join(
            part
            for part in (
                _text(getattr(att, "id_appuntamento", "")),
                _text(getattr(att, "id_documento", "")),
                title,
                _text(getattr(att, "hearing_time", "")),
                _text(getattr(att, "remote_hearing_url", "")),
                _text(getattr(att, "remote_hearing_meeting_id", "")),
                _clean_key(getattr(att, "luogo", "")),
            )
            if part
        )
        return (tipo, raw_date, hearing_identity or title)
    if tipo == "ISCRIZIONE_A_RUOLO":
        title = tipo
    deposit_id = _text(getattr(att, "id_deposito_pct", ""))
    event_id = (
        deposit_id
        or _text(getattr(att, "id_appuntamento", ""))
        or _text(getattr(att, "id_documento", ""))
        or title
    )
    return (tipo, raw_date, event_id)


def _activity_quality_score(att: Any) -> int:
    title = _text(getattr(att, "titolo", "")).casefold()
    description = _text(getattr(att, "descrizione", "")).casefold()
    source_bonus = 80 if any(token in f"{title} {description}" for token in ("polisweb", "pst", "portale")) else 0
    specificity_bonus = 40 if any(token in f"{title} {description}" for token in ("rg ", "ruolo", "udienza importata")) else 0
    return (
        len(_text(getattr(att, "descrizione", ""))) * 2
        + len(_text(getattr(att, "note", "")))
        + len(_text(getattr(att, "titolo", "")))
        + source_bonus
        + specificity_bonus
    )


def _visible_activity_records(fascicolo: Any) -> list[Any]:
    selected: dict[tuple[str, str, str], Any] = {}
    for att in getattr(fascicolo, "attivita", []) or []:
        tipo = _enum_value(getattr(att, "tipo", "")).upper()
        if tipo in _ACTIVITY_TYPES_WITH_DEDICATED_SECTIONS:
            continue
        if _activity_is_identity_document_expiry_observation(att):
            continue
        if _activity_is_portal_noise(att) or _activity_is_technical_acquisition(att):
            continue
        key = _activity_group_key(att)
        previous = selected.get(key)
        if previous is None or _activity_quality_score(att) > _activity_quality_score(previous):
            selected[key] = att
    return sorted(
        selected.values(),
        key=lambda att: (_text(getattr(att, "data", "")), _text(getattr(att, "creato_il", ""))),
        reverse=True,
    )


def _technical_activity_records(fascicolo: Any) -> list[Any]:
    records = [
        att for att in (getattr(fascicolo, "attivita", []) or [])
        if _activity_is_technical_acquisition(att)
    ]
    acquisition = recorded_portal_acquisition(fascicolo)
    if acquisition is not None and not any(
        _text(getattr(record, "id", "")) == acquisition.id for record in records
    ):
        records.append(acquisition)
    return sorted(
        records,
        key=lambda att: (_text(getattr(att, "data", "")), _text(getattr(att, "creato_il", ""))),
        reverse=True,
    )


_PORTAL_ACT_LABELS = {
    "ATTONONCODIFICATO": "Documento non classificato",
    "DEPOSITONONCODIFICATO": "Deposito non classificato",
    "DEPOSITONOTESCRITTESOSTUDIE": "Deposito note scritte sostitutive udienza",
    "DEPOSITONOTECONCLUSIONALI": "Deposito note conclusionali",
    "PRODUZIONEDOCUMENTIRICHIESTI": "Produzione documenti richiesti",
    "DEPOSITODELLEMEMORIE": "Deposito memorie",
    "DEPOSITODIMEMORIE": "Deposito memorie",
    "DEPOSITODICONTRODEDUZIONI": "Deposito controdeduzioni",
    "DEPOSITODISENTENZA": "Deposito sentenza",
    "DEPOSITOSEMPLICE": "Deposito semplice",
    "ISTANZAGENERICA": "Istanza generica",
    "DOCUMENTO": "Documento",
    "DECRETO": "Decreto",
    "ORDINANZA": "Ordinanza",
    "SENTENZA": "Sentenza",
    "VERBALE": "Verbale",
    "CITAZIONE": "Atto di citazione",
}


def _portal_act_label(value: Any) -> str:
    raw = _text(value)
    if not raw:
        return "Evento portale"
    key = re.sub(r"[^A-Za-z0-9]+", "", raw).upper()
    if key in _PORTAL_ACT_LABELS:
        return _PORTAL_ACT_LABELS[key]
    spaced = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", raw)
    spaced = re.sub(r"[_\-]+", " ", spaced)
    spaced = re.sub(r"\s+", " ", spaced).strip()
    return spaced[:1].upper() + spaced[1:] if spaced else "Evento portale"


def _deposit_display_message(dep: Any, portal_docs: list[dict[str, Any]]) -> str:
    act = _portal_act_label(getattr(dep, "tipo_atto", ""))
    service = _text(getattr(dep, "servizio_portale", "")).casefold()
    text = " ".join(
        [
            service,
            _text(getattr(dep, "tipo_atto", "")).casefold(),
            _text(getattr(dep, "messaggio", "")).casefold(),
            _text(getattr(dep, "note", "")).casefold(),
        ]
    )
    raw_act = _text(getattr(dep, "tipo_atto", "")).casefold()
    if raw_act.startswith("istan") or re.search(r"\bistanza\b", raw_act):
        prefix = "Istanza"
    elif any(token in text for token in ("sentenza", "ordinanza", "decreto", "provved")):
        prefix = "Provvedimento"
    elif any(token in text for token in ("accettaz", "consegna", "rdac", "rac", "esito", "busta")):
        prefix = "Esito deposito"
    elif "deposit" in text:
        prefix = "Deposito"
    elif "istan" in text:
        prefix = "Istanza"
    elif "comunic" in text or "canceller" in text or "notific" in text:
        prefix = "Comunicazione"
    else:
        prefix = "Atto dal portale"
    docs = len(portal_docs)
    suffix = f" - {docs} documento" if docs == 1 else f" - {docs} documenti" if docs else ""
    return f"{prefix}: {act}{suffix}"


def _deposit_dedupe_key(dep: Any, portal_docs: list[dict[str, Any]]) -> tuple[str, ...]:
    doc_names = tuple(sorted(_clean_key(doc.get("name")) for doc in portal_docs if doc.get("name")))
    return (
        _date_label(getattr(dep, "timestamp", "")),
        _clean_key(getattr(dep, "servizio_portale", "")),
        _clean_key(getattr(dep, "tipo_atto", "")),
        _clean_key(getattr(dep, "pec_destinatario", "")),
        _clean_key(getattr(dep, "nome_atto_principale", "")),
        "|".join(doc_names),
    )


def _deposit_receipt_texts(dep: Any) -> list[str]:
    texts: list[str] = []
    for attr in (
        "ricevuta_cancelleria",
        "ricevuta_controlli_automatici",
        "ricevuta_consegna",
        "ricevuta_accettazione",
    ):
        value = _text(getattr(dep, attr, ""))
        if value:
            texts.append(value)
    return texts


def _deposit_receipt_field(dep: Any, label: str, *, source: str = "") -> str:
    pattern = re.compile(rf"(?im)^\s*{re.escape(label)}\s*:\s*(.+?)\s*$")
    texts = [_text(getattr(dep, source, ""))] if source else _deposit_receipt_texts(dep)
    for text in texts:
        match = pattern.search(text)
        if match:
            return _text(match.group(1))
    return ""


def _fascicolo_role_number(fascicolo: Any) -> str:
    numero = _text(getattr(fascicolo, "numero_rg", ""))
    anno = _text(getattr(fascicolo, "anno_rg", ""))
    if numero and anno and "/" not in numero:
        return f"{numero}/{anno}"
    return numero


def _activities(
    fascicolo: Any,
    *,
    records: Iterable[Any] | None = None,
    technical: bool = False,
    appointments: Iterable[Any] | None = None,
) -> list[dict[str, Any]]:
    fid = _text(getattr(fascicolo, "id", ""))
    from pct.agenda_del_fascicolo import udienze_in_agenda

    # Un'udienza già in agenda è un dato confermato: la stessa data rilevata da un documento non è una
    # «rilevazione da verificare» (pct/agenda_del_fascicolo.udienze_in_agenda).
    hearing_days = udienze_in_agenda(appointments or ())
    out = []
    for att in records if records is not None else _visible_activity_records(fascicolo):
        aid = _text(getattr(att, "id", ""))
        source_document = _activity_source_document_payload(fid, att)
        if (source_document["sourceIsDerived"] and _enum_value(getattr(att, "tipo", "")).upper() == "UDIENZA"
                and _text(getattr(att, "data", ""))[:10] in hearing_days
                and _enum_value(getattr(att, "esito", "")).upper() != "ANNULLATO"):
            source_document = {**source_document, "sourceIsDerived": False, "sourceConfirmedInAgenda": True}
        else:
            source_document = {**source_document, "sourceConfirmedInAgenda": False}
        result = _enum_value(getattr(att, "esito", "IN_ATTESA"))
        type_value = _enum_value(getattr(att, "tipo", "ALTRO"))
        portal_imported = type_value.upper() in {"UDIENZA", "ISCRIZIONE_A_RUOLO"} and any(
            marker in _clean_key(f"{getattr(att, 'titolo', '')} {getattr(att, 'descrizione', '')}")
            for marker in ("importata da polisweb", "sincronizzata da polisweb", "importato da pst")
        )
        system_observation = _activity_is_system_observation(att)
        read_only = bool(technical or portal_imported or source_document["sourceIsDerived"] or source_document.get("sourceConfirmedInAgenda")
                         or system_observation)
        if technical or portal_imported:
            result = "REGISTRATO"
        remote_url = _text(getattr(att, "remote_hearing_url", ""))
        remote_verified = bool(getattr(att, "remote_hearing_verified", False))
        if remote_url:
            try:
                from pct.pec_pipeline import _is_remote_hearing_url

                remote_verified = remote_verified and _is_remote_hearing_url(
                    remote_url,
                    context=_text(getattr(att, "remote_hearing_source", ""))
                    or _text(getattr(att, "descrizione", ""))
                    or _text(getattr(att, "note", "")),
                )[0]
            except (ImportError, TypeError, ValueError):
                remote_verified = False
        if not remote_verified:
            remote_url = ""
        out.append(
            {
                "id": aid,
                "type": type_value.replace("_", " "),
                "title": _short(getattr(att, "titolo", ""), 120) or "Attivita",
                "date": _date_label(getattr(att, "data", "")),
                "description": _short(_italian_dates_in_text(getattr(att, "descrizione", "")), 1200),
                "result": result.replace("_", " "),
                "place": _text(getattr(att, "luogo", "")),
                "notes": _italian_dates_in_text(_activity_notes_for_user(getattr(att, "note", ""))),
                "lawyer": _text(getattr(att, "avvocato", "")),
                "documentId": _text(getattr(att, "id_documento", "")),
                "depositId": _text(getattr(att, "id_deposito_pct", "")),
                "hearingTime": _text(getattr(att, "hearing_time", "")),
                "remoteHearingDetected": bool(
                    getattr(att, "remote_hearing_detected", False)
                    or getattr(att, "remote_hearing_mode", "")
                    or remote_url
                ),
                "remoteHearingMode": _text(getattr(att, "remote_hearing_mode", "")),
                "remoteHearingUrl": remote_url,
                "remoteHearingVerified": bool(remote_url and remote_verified),
                "remoteHearingPlatform": _text(getattr(att, "remote_hearing_platform", "")),
                "remoteHearingMeetingId": _text(getattr(att, "remote_hearing_meeting_id", "")),
                "remoteHearingPasscode": _text(getattr(att, "remote_hearing_passcode", "")),
                "remoteHearingAccessInfo": _short(
                    _italian_dates_in_text(getattr(att, "remote_hearing_access_info", "")),
                    900,
                ),
                "remoteHearingSource": _text(getattr(att, "remote_hearing_source", "")),
                **source_document,
                "readOnly": read_only,
                "updateAction": "" if read_only else f"/fascicoli/{fid}/attivita/{aid}/esito",
                "deleteAction": "" if read_only else f"/fascicoli/{fid}/attivita/{aid}/elimina",
                "tone": _activity_tone(result),
            }
        )
    return out


def _deadlines(scadenze: Iterable[Any], *, appuntamenti: Iterable[Any] = (), documenti: Iterable[Any] = ()) -> list[dict[str, Any]]:
    """Scadenze del fascicolo: prima le prossime (dalla più vicina), poi le trascorse (dalla più recente).

    Verifica del 03/11/2026: il riquadro «Udienze e scadenze» del presidio prende la prima voce e mostrava
    come prossima udienza un rinvio già trascorso. Il giorno di riferimento è quello di Roma.
    """
    from pct.agenda_eventi_equivalenti import titolo_note_127_ter
    from pct.procedura_fasi.notifica_ordinata import proposte_notifica_415_equivalenti
    from web.services.pec_source_links import pec_audit_message_ids

    oggi = oggi_rome()
    scadenze = list(scadenze)
    notifiche_equivalenti = proposte_notifica_415_equivalenti(scadenze, documenti)
    appuntamenti = list(appuntamenti)
    giorni_appuntamenti = {
        _text(getattr(appuntamento, "id", "")): _parse_date(getattr(appuntamento, "data_ora", ""))
        for appuntamento in appuntamenti
    }
    appuntamenti_presidio_note = {
        _text(getattr(voce, "id", "")) for voce in appuntamenti
        if _enum_value(getattr(voce, "tipo", "")) == "SCADENZA"
        and titolo_note_127_ter(_text(getattr(voce, "titolo", "")))
    }
    termini_note: dict[str, list[tuple[dict, Any]]] = {}
    presidi_note: dict[str, list[tuple[dict, Any]]] = {}
    out = []
    written: dict[tuple[str, str], list[tuple[str, dict, Any]]] = {}
    trascorse: set[int] = set()
    for item in scadenze:
        sid = _text(getattr(item, "id", ""), f"deadline-{len(out)}")
        raw_date = _text(getattr(item, "data_scadenza", "") or getattr(item, "data", ""))
        giorno = _parse_date(raw_date) if raw_date else None
        if giorno is not None and giorno < oggi:
            trascorse.add(len(out))
        out.append(
            {
                "id": sid,
                "title": _short(getattr(item, "titolo", ""), 120) or "Scadenza",
                "date": _date_label(raw_date),
                "dateIso": raw_date,
                "type": _enum_value(getattr(item, "tipo", "")).replace("_", " "),
                "priority": _enum_value(getattr(item, "priorita", "")).replace("_", " "),
                "status": _enum_value(getattr(item, "stato", "")).replace("_", " "),
                "peremptory": bool(getattr(item, "perentorio", False)),
                "notes": _short(_italian_dates_in_text(getattr(item, "note", "")), 160),
                "href": f"/scadenziario?focus={sid}",
                "tone": _deadline_tone(item),
            }
        )
        profile = _text(getattr(item, "deadline_profile_code", ""))
        if sid in notifiche_equivalenti:
            out[-1]["representedByDeadlineId"] = notifiche_equivalenti[sid]
        if giorno and out[-1]["status"] in {"APERTO", "BOZZA"}:
            if profile == "NOTE_127_TER":
                termini_note.setdefault(giorno.isoformat(), []).append((out[-1], item))
            if profile == "PEC_AUTO_PRESIDIO" and titolo_note_127_ter(out[-1]["title"]):
                presidi_note.setdefault(giorno.isoformat(), []).append((out[-1], item))
        if giorno and profile in {"NOTE_127_TER", "PEC_AUTO_PRESIDIO"} and _text(getattr(item, "hearing_mode", "")) == "note_scritte":
            proiezione = out[-1]
            if profile == "NOTE_127_TER" and proiezione["status"] == "APERTO":
                collegato = _text(getattr(item, "id_appuntamento", ""))
                if collegato and giorni_appuntamenti.get(collegato) == giorno:
                    proiezione["replacesAppointmentId"] = collegato
                operativo = _text(getattr(item, "operational_due_at", ""))
                if operativo.startswith(giorno.isoformat() + "T"):
                    ora_operativa = _time_label(operativo)
                    if re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", ora_operativa):
                        proiezione["writtenHearingTime"] = ora_operativa
            sources = pec_audit_message_ids(item)
            if len(sources) == 1 and proiezione["status"] not in {"ANNULLATO", "ANNULLATA"}:
                written.setdefault((sources[0], giorno.isoformat()), []).append((profile, out[-1], item))

    # The hearing marker and the proposed term can describe the same court order.
    # Keep both stored records and annotate only unambiguous pairs in this view.
    for entries in written.values():
        term = [(row, item) for profile, row, item in entries if profile == "NOTE_127_TER"]
        markers = [(row, item) for profile, row, item in entries if profile == "PEC_AUTO_PRESIDIO"]
        if len(term) != 1 or len(markers) != 1:
            continue
        projected, term_item = term[0]
        marker, marker_item = markers[0]
        appointment_id = _text(getattr(marker_item, "id_appuntamento", ""))
        if not appointment_id:
            continue
        marker["representedByDeadlineId"] = projected["id"]
        projected["replacesAppointmentId"] = appointment_id
        due_at = _text(getattr(term_item, "legal_due_at", "")) or _text(getattr(term_item, "operational_due_at", ""))
        if "writtenHearingTime" not in projected and due_at.startswith(projected["dateIso"][:10] + "T"):
            hearing_time = _time_label(due_at)
            if re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", hearing_time):
                projected["writtenHearingTime"] = hearing_time
    # Le vecchie importazioni possono aver creato il presidio prima della PEC
    # da cui è stata preparata la bozza. Un termine legale univoco riassorbe
    # il presidio automatico compatibile. Un orario esplicito diverso resta visibile.
    for giorno, termini in termini_note.items():
        if len(termini) != 1:
            continue
        termine, origine = termini[0]
        operativo = _text(getattr(origine, "operational_due_at", ""))
        if not operativo.startswith(giorno + "T"):
            continue
        ora = _time_label(operativo)
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", ora):
            continue
        termine["writtenHearingTime"] = ora
        presidi = presidi_note.get(giorno, [])
        if len(presidi) == 1:
            presidio, vecchio = presidi[0]
            operativo_vecchio = _text(getattr(vecchio, "operational_due_at", ""))
            ora_vecchia = _time_label(operativo_vecchio) if operativo_vecchio.startswith(giorno + "T") else ""
            if not ora_vecchia or ora_vecchia == ora:
                presidio["representedByDeadlineId"] = termine["id"]
                appuntamento_presidio = _text(getattr(vecchio, "id_appuntamento", ""))
                if (appuntamento_presidio in appuntamenti_presidio_note
                        and giorni_appuntamenti.get(appuntamento_presidio) == _parse_date(giorno)):
                    presidio["replacesAppointmentId"] = appuntamento_presidio
        collegato = termine.get("replacesAppointmentId")
        if collegato and giorni_appuntamenti.get(collegato) == _parse_date(giorno):
            continue
        termine.pop("replacesAppointmentId", None)
        stesso_evento = [
            _text(getattr(voce, "id", "")) for voce in appuntamenti
            if _enum_value(getattr(voce, "tipo", "")) == "UDIENZA"
            and _enum_value(getattr(voce, "stato", "")) != "ANNULLATO"
            and _text(getattr(voce, "hearing_mode", "")) == "note_scritte"
            and _text(getattr(voce, "data_ora", "")).startswith(giorno + "T" + ora)
        ]
        if len(stesso_evento) == 1 and stesso_evento[0]:
            termine["replacesAppointmentId"] = stesso_evento[0]
    prossime = sorted((voce for i, voce in enumerate(out) if i not in trascorse), key=lambda item: item["dateIso"] or "9999")
    passate = sorted((voce for i, voce in enumerate(out) if i in trascorse), key=lambda item: item["dateIso"], reverse=True)
    return prossime + passate


def _appointments(apps: Iterable[Any]) -> list[dict[str, Any]]:
    """Agenda del fascicolo: prima i prossimi (dal più vicino), poi i passati (dal più recente).

    Verifica del 31/10/2026 (V34): promemoria PEC del 2024-2025 e udienze del 2023 restavano in testa
    all'elenco con il tono «da attenzionare» e la scheda li proponeva come prossimo appuntamento.
    Il giorno di riferimento è quello di Roma.
    """
    oggi = oggi_rome()
    prossimi: list[tuple[date, dict[str, Any]]] = []
    passati: list[tuple[date, dict[str, Any]]] = []
    for app in apps:
        if _enum_value(getattr(app, "stato", "")).upper() in {"ANNULLATO", "RINVIATO"}:
            continue
        aid = _text(getattr(app, "id", ""), f"app-{len(prossimi) + len(passati)}")
        raw = getattr(app, "data_ora", "") or getattr(app, "data_ora_dt", "")
        giorno = _parse_date(raw)
        passato = bool(giorno and giorno < oggi)
        if passato:
            tono = "neutral"
        elif giorno and giorno <= oggi + timedelta(days=1):
            tono = "warning"
        else:
            tono = "primary"
        voce = {
            "id": aid,
            "title": _short(getattr(app, "titolo", ""), 120) or "Appuntamento",
            "date": _date_label(raw),
            "time": _time_label(raw),
            "place": _text(getattr(app, "luogo", "")),
            "court": _text(getattr(app, "tribunale", "")),
            "type": _enum_value(getattr(app, "tipo", "")),
            "href": f"/agenda/{quote(aid, safe='')}",
            "tone": tono,
            "past": passato,
        }
        (passati if passato else prossimi).append((giorno or date.max, voce))
    prossimi.sort(key=lambda coppia: coppia[0])
    passati.sort(key=lambda coppia: coppia[0], reverse=True)
    return [voce for _, voce in prossimi] + [voce for _, voce in passati]


def _deposits(fascicolo: Any) -> list[dict[str, Any]]:
    from pct.ricevute_deposito_pct import data_consegna_deposito
    from web.services.correlazioni_ricevute_archivio import depositi_da_archivio
    out = []
    seen: set[tuple[str, ...]] = set()
    fid = quote(_text(getattr(fascicolo, "id", "")), safe="")
    for dep in depositi_da_archivio(fascicolo):
        did = _text(getattr(dep, "id", ""), f"deposito-{len(out)}")
        encoded_did = quote(did, safe="")
        status = _enum_value(getattr(dep, "stato", ""))
        portal_docs = []
        for doc in getattr(dep, "documenti_portale", []) or []:
            if not isinstance(doc, dict):
                continue
            portal_docs.append(
                {
                    "_sortAt": _parse_datetime(doc.get("data_deposito") or doc.get("data_documento")),
                    "name": _text(doc.get("nome"), "Documento ufficiale"),
                    "type": _text(doc.get("tipo"), "Documento"),
                    "date": _date_label(doc.get("data_deposito") or doc.get("data_documento")),
                    "sender": _text(doc.get("mittente")),
                    "imported": bool(doc.get("gia_importato") or doc.get("local_doc_id")),
                    "available": bool(doc.get("disponibile", True)),
                }
            )
        portal_docs.sort(key=lambda item: item.get("_sortAt") or datetime.min, reverse=True)
        portal_dates = [item.get("_sortAt") for item in portal_docs if item.get("_sortAt")]
        for item in portal_docs:
            item.pop("_sortAt", None)
        dedupe_key = _deposit_dedupe_key(dep, portal_docs)
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        tone = "success" if status in {"ACCETTATO_CANCELLERIA", "CONTROLLI_SUPERATI", "CONSEGNATO", "ACCETTATO_PEC"} else "danger" if "ERRORE" in status or "RIFIUTATO" in status else "warning" if "WARN" in status else "primary"
        message = _deposit_display_message(dep, portal_docs)
        if reinvio := getattr(dep, "reinvio_accettato", None):
            message = f"Rifiuto storico. Reinvio accettato dalla cancelleria · busta {reinvio['nuova_busta']}"
        simulated = is_simulated_deposit(dep)
        next_phase = next_receipt_phase(dep)
        accepted = status == "ACCETTATO_CANCELLERIA"
        accepted_at = _datetime_label(getattr(dep, "data_accettazione", "") or
                                      _deposit_receipt_field(dep, "Data esito", source="ricevuta_cancelleria")) if accepted else ""
        steps = receipt_steps(dep)
        fonti_ricevute = getattr(dep, "fonti_ricevute", {})
        for step in steps:
            if fonte := fonti_ricevute.get(step["id"]):
                step["sourceHref"] = f"/email/?audit_id={quote(fonte, safe='')}"
        role_number = _deposit_receipt_field(dep, "Numero ruolo") or _fascicolo_role_number(fascicolo)
        timestamp = getattr(dep, "timestamp", "")
        if getattr(dep, "fonte_portale", "") == "PEC_PCT":
            consegna = data_consegna_deposito(getattr(dep, "ricevuta_consegna", ""), getattr(dep, "consegne_archivio", ()))
            timestamp = consegna.isoformat() if consegna else (
                getattr(dep, "data_accettazione", "") or
                (_deposit_receipt_field(dep, "Data esito", source="ricevuta_cancelleria") if accepted else "")
            )

        out.append(
            {
                "_sortAt": _parse_datetime(timestamp)
                or _parse_datetime(getattr(dep, "registrato_il", ""))
                or _parse_datetime(_deposit_receipt_field(dep, "Data esito"))
                or (max(portal_dates) if portal_dates else None),
                "id": did,
                "timestamp": _date_label(timestamp),
                "sentAt": _datetime_label(getattr(dep, "timestamp", "")) if getattr(dep, "fonte_portale", "") != "PEC_PCT" else "",
                "acceptedAt": accepted_at,
                "acceptedBy": _deposit_receipt_field(dep, "Mittente PEC", source="ricevuta_cancelleria") if accepted else "",
                "registeredBy": _text(getattr(dep, "registrato_da", "")),
                "registeredAt": _datetime_label(getattr(dep, "registrato_il", "")),
                "roleNumber": role_number,
                "receiptMessageId": _deposit_receipt_field(dep, "Message-ID"),
                "sourceMessageId": _deposit_receipt_field(dep, "Message-ID deposito"),
                "status": status.replace("_", " "),
                "actType": _portal_act_label(getattr(dep, "tipo_atto", "")),
                "pec": _text(getattr(dep, "pec_destinatario", "")),
                "message": _short(_italian_dates_in_text(message), 200),
                "checks": _enum_value(getattr(dep, "esito_controlli", "")),
                "source": _text(getattr(dep, "fonte_portale", "")) or _text(getattr(dep, "servizio_portale", "")),
                "externalId": _text(getattr(dep, "id_deposito_esterno", "")),
                "mainFile": _text(getattr(dep, "nome_atto_principale", "")),
                "documentsCount": len(getattr(dep, "documenti_ids", []) or []) + len(portal_docs),
                "portalDocuments": portal_docs,
                "simulated": simulated,
                "receiptSteps": steps,
                "checkReceiptsAction": f"/api/fascicoli/{fid}/depositi/{encoded_did}/controlla" if fid and encoded_did else "",
                "nextSimulationAction": f"/api/fascicoli/{fid}/depositi/{encoded_did}/simula-ricevuta" if simulated and next_phase != "completo" and fid and encoded_did else "",
                "tone": tone,
            }
        )
    out.sort(key=lambda item: item.get("_sortAt") or datetime.min, reverse=True)
    for item in out:
        item.pop("_sortAt", None)
    return out


def _party_role_label(value: Any) -> str:
    label = _text(getattr(value, "label", ""))
    if label:
        return label
    raw = _enum_value(value)
    return raw.replace("_", " ").title() if raw else ""


def _parties(
    parti: Iterable[Any],
    *,
    fascicolo: Any | None = None,
    cliente: Any | None = None,
    clienti: list[Any] | None = None,
) -> list[dict[str, str]]:
    out = []
    seen_ids: set[str] = set()
    seen_names: set[str] = set()
    clienti_lookup = list(clienti or ([] if cliente is None else [cliente]))

    def is_client_identity(*, name: str, tax_code: str = "", soggetto: Any | None = None) -> bool:
        if not clienti_lookup:
            return False
        probe = soggetto or SimpleNamespace(
            id_cliente="",
            nome="",
            cognome="",
            ragione_sociale=name,
            codice_fiscale=tax_code,
            partita_iva=tax_code,
        )
        return soggetto_coincide_con_cliente(probe, clienti_lookup)

    def add_party(*, sid: str, name: str, role: str, tax_code: str = "", email: str = "", pec: str = "", phone: str = "", href: str = "") -> None:
        clean_name = _text(name)
        if is_client_identity(name=clean_name, tax_code=tax_code):
            return
        if not clean_name or clean_name in {"-", "—"}:
            return
        clean_sid = _text(sid, f"soggetto-{len(out)}")
        name_key = clean_name.casefold()
        if clean_sid in seen_ids or name_key in seen_names:
            return
        seen_ids.add(clean_sid)
        seen_names.add(name_key)
        out.append(
            {
                "id": clean_sid,
                "name": clean_name,
                "role": _text(role, "Soggetto"),
                "taxCode": _text(tax_code),
                "email": _text(email),
                "pec": _text(pec),
                "phone": _text(phone),
                "href": _text(href, "/soggetti"),
            }
        )

    for item in parti:
        parte = None
        soggetto = item
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            parte, soggetto = item[0], item[1]
        sid = _text(getattr(soggetto, "id", ""), getattr(parte, "id_soggetto", "") if parte else f"soggetto-{len(out)}")
        recapiti = getattr(soggetto, "recapiti", None)
        tax_code = _text(getattr(soggetto, "codice_fiscale", "") or getattr(soggetto, "identificativo", "") or getattr(soggetto, "partita_iva", ""))
        if is_client_identity(name=_text(getattr(soggetto, "nome_completo", "")), tax_code=tax_code, soggetto=soggetto):
            continue
        add_party(
            sid=sid,
            name=_text(getattr(soggetto, "nome_completo", "")),
            role=_party_role_label(getattr(parte, "ruolo", "")) if parte else _party_role_label(getattr(soggetto, "ruolo", "")),
            tax_code=tax_code,
            email=_text(getattr(recapiti, "email", "") or getattr(soggetto, "email", "")),
            pec=_text(getattr(recapiti, "pec", "") or getattr(soggetto, "pec", "")),
            phone=_text(getattr(recapiti, "telefono", "") or getattr(soggetto, "telefono", "")),
            href=f"/soggetti/{sid}",
        )

    counterparty = _text(getattr(fascicolo, "controparte", "") if fascicolo is not None else "")
    if counterparty:
        fid = _text(getattr(fascicolo, "id", "") if fascicolo is not None else "")
        add_party(
            sid=f"controparte-{fid}" if fid else "controparte-fascicolo",
            name=counterparty,
            role="Controparte",
            tax_code=_text(getattr(fascicolo, "cf_controparte", "") if fascicolo is not None else ""),
            href=f"/soggetti/nuovo?id_fascicolo={fid}&ruolo=CONTROPARTE" if fid else "/soggetti/nuovo",
        )
    return out


_ETICHETTE_STATO = {"APERTO": "Aperto", "IN_CORSO": "In corso", "SOSPESO": "Sospeso", "DEFINITO": "Definito", "ARCHIVIATO": "Archiviato"}
# Identificativi interni dei documenti (docai-<hash>, doc-<uuid>) non dicono nulla all'avvocato.
_ID_TECNICO_DOCUMENTO_RE = re.compile(r"\s*;?\s*Documento:\s*doc(?:ai)?-[0-9a-f-]{8,}", re.IGNORECASE)


def _etichetta_stato(value: Any) -> str:
    raw = _text(value)
    return _ETICHETTE_STATO.get(raw.upper(), raw.replace("_", " ").capitalize() if raw else "")


def _history(fascicolo: Any) -> list[dict[str, str]]:
    """Avanzamento leggibile: stati in italiano, nessun passaggio fittizio, nessuna voce ripetuta."""
    from pct.avanzamento_storico import voci_ripetute

    out = []
    viste: set[tuple[str, str, str]] = set()
    voci = list(getattr(fascicolo, "avanzamento", []) or [])
    # La stessa transizione con la stessa fonte (es. la sentenza indicizzata due volte) si mostra una volta.
    ripetute = voci_ripetute(voci)
    for indice, item in enumerate(voci):
        if indice in ripetute:
            continue
        precedente = _etichetta_stato(getattr(item, "stato_precedente", ""))
        nuovo = _etichetta_stato(getattr(item, "stato_nuovo", ""))
        if precedente == nuovo:
            precedente = nuovo = ""
        note = _ID_TECNICO_DOCUMENTO_RE.sub("", _text(getattr(item, "note", ""))).strip(" ;")
        voce = {
            "date": _date_label(getattr(item, "data", "")),
            "description": _short(_italian_dates_in_text(getattr(item, "descrizione", "")), 160),
            "from": precedente,
            "to": nuovo,
            "notes": _short(_italian_dates_in_text(note), 180),
            "lawyer": _text(getattr(item, "avvocato", "")),
        }
        chiave = (voce["date"], voce["description"], voce["notes"])
        if chiave in viste:
            continue
        viste.add(chiave)
        out.append(voce)
    return out


def _fatturapa_item(parcelle: list[Any], fascicolo: Any) -> dict[str, Any]:
    fid = quote(_text(getattr(fascicolo, "id", "")), safe="")
    ultima = parcelle[0] if parcelle else None
    if ultima:
        parcella_id = quote(_text(getattr(ultima, "id", "")), safe="")
        numero = _text(getattr(ultima, "numero", ""), "XML")
        return {
            "id": "fatturapa",
            "label": "FatturaPA / SDI",
            "value": numero,
            "note": "XML per invio a SdI / Agenzia Entrate",
            "href": f"/fatturazione/{parcella_id}/xml",
            "tone": "primary",
        }
    return {
        "id": "fatturapa",
        "label": "FatturaPA / SDI",
        "value": "Da creare",
        "note": "genera parcella e XML per Agenzia Entrate",
        "href": f"/fatturazione/nuova?id_fascicolo={fid}",
        "tone": "warning",
    }


def _economics(
    preventivi: list[Any],
    conferimenti: list[Any],
    parcelle: list[Any],
    timesheet_entries: list[Any],
    fascicolo: Any,
    *,
    payment_summary: dict[str, Any],
) -> list[dict[str, Any]]:
    minutes = sum(int(getattr(item, "minuti", 0) or 0) for item in timesheet_entries)
    parcelle_total = sum(float(getattr(item, "totale", 0.0) or getattr(item, "netto_a_pagare", 0.0) or 0.0) for item in parcelle)
    fid = quote(_text(getattr(fascicolo, "id", "")), safe="")
    preventivo = preventivi[0] if preventivi else None
    conferimento = conferimenti[0] if conferimenti else None
    parcella = parcelle[0] if parcelle else None
    preventivo_id = quote(_text(getattr(preventivo, "id", "")), safe="") if preventivo else ""
    conferimento_id = quote(_text(getattr(conferimento, "id", "")), safe="") if conferimento else ""
    parcella_id = quote(_text(getattr(parcella, "id", "")), safe="") if parcella else ""
    preventivo_href = f"/preventivi/p/{preventivo_id}" if preventivo_id else f"/preventivi/nuovo?id_fascicolo={fid}"
    conferimento_href = f"/preventivi/conferimento/{conferimento_id}" if conferimento_id else f"/preventivi/conferimento/nuovo?id_fascicolo={fid}"
    parcelle_href = f"/fatturazione?id_documento={parcella_id}" if parcella_id else f"/fatturazione/nuova?id_fascicolo={fid}"
    return [
        {"id": "valore", "label": "Valore causa", "value": _euro(getattr(fascicolo, "valore_causa", 0)), "note": "dato fascicolo", "href": "#profilo", "tone": "primary"},
        {"id": "compenso", "label": "Compenso pattuito", "value": _euro(getattr(fascicolo, "compenso_pattuito", 0)), "note": f"{len(conferimenti)} conferimenti", "href": conferimento_href, "tone": "purple"},
        {"id": "controllo_pagamenti", "label": "Controllo economico", "value": payment_summary["totaleRegistratoLabel"], "note": payment_summary["statoLabel"], "href": "#economia", "tone": payment_summary["tone"]},
        {"id": "parcelle", "label": "Parcelle", "value": _euro(parcelle_total), "note": f"{len(parcelle)} documenti economici", "href": parcelle_href, "tone": "success"},
        _fatturapa_item(parcelle, fascicolo),
        {"id": "tempo", "label": "Tempo", "value": f"{round(minutes/60, 1)} h".replace(".", ","), "note": f"{len(timesheet_entries)} voci timesheet", "href": f"/timesheet?id_fascicolo={fid}", "tone": "info"},
        {"id": "preventivi", "label": "Preventivi", "value": str(len(preventivi)), "note": "collegati al fascicolo", "href": preventivo_href, "tone": "orange"},
    ]


def _workflow(preventivi: list[Any], conferimenti: list[Any], parcelle: list[Any], timesheet_entries: list[Any], cliente: Any) -> list[dict[str, Any]]:
    return [
        {"label": "Cliente", "value": "OK" if cliente else "Da collegare", "note": "anagrafica fascicolo", "tone": "success" if cliente else "warning", "href": "/clienti"},
        {"label": "Preventivo", "value": str(len(preventivi)), "note": "offerte collegate", "tone": "success" if preventivi else "neutral", "href": "/preventivi/"},
        {"label": "Conferimento", "value": str(len(conferimenti)), "note": "incarichi collegati", "tone": "success" if conferimenti else "warning", "href": "/preventivi/"},
        {"label": "Attività", "value": str(len(timesheet_entries)), "note": "voci valorizzabili", "tone": "primary" if timesheet_entries else "neutral", "href": "/timesheet"},
        {"label": "Parcelle", "value": str(len(parcelle)), "note": "fino all'incasso", "tone": "success" if parcelle else "neutral", "href": "/fatturazione/"},
    ]


def _telematic(fascicolo: Any) -> list[dict[str, Any]]:
    fid = _text(getattr(fascicolo, "id", ""))
    encoded_fid = quote(fid, safe="")
    tipo = _enum_value(getattr(fascicolo, "tipo", ""))
    if tipo == "AMMINISTRATIVO":
        # Processo amministrativo telematico (art. 136 c.p.a.): si deposita dal Formweb del Portale dell'Avvocato,
        # non con la busta PCT né da PolisWeb.
        return [
            {"label": "Deposito telematico", "value": "Formweb PAT", "note": "dati, parti, file e verifica del riepilogo", "href": f"/fascicoli/{encoded_fid}#pat-formweb", "tone": "success"},
            {"label": "PAT", "value": "Portale dell'Avvocato", "note": "fascicoli amministrativi e depositi", "href": "/pat", "tone": "info"},
            {"label": "Modulo PEC", "value": "Canale residuale", "note": "modulo ministeriale XFA per la PEC", "href": "/pat?modulo=pec", "tone": "neutral"},
        ]
    if tipo == "TRIBUTARIO":
        # Processo tributario telematico (art. 16-bis D.Lgs. 546/1992): si deposita dall'area riservata del PTT sul SIGIT.
        return [
            {"label": "Deposito telematico", "value": "PTT / SIGIT", "note": "nota di iscrizione, file, CUT e termini", "href": f"/fascicoli/{encoded_fid}#ptt-sigit", "tone": "success"},
            {"label": "PTT Tributario", "value": "Fascicoli tributari", "note": "termini, depositi e accesso al SIGIT", "href": "/sigit", "tone": "info"},
            {"label": "Telecontenzioso", "value": "Stato del ricorso", "note": "udienze ed esito dal SIGIT", "href": "https://sigit.finanze.it/Sigit/index.do", "tone": "neutral"},
        ]
    if tipo == "PENALE":
        # Processo penale telematico (art. 111-bis c.p.p.; D.M. 217/2023): l'avvocato deposita dal PDP,
        # non con la busta PCT; IUSENTRA prepara, controlla e registra.
        return [
            {"label": "Deposito telematico", "value": "Deposito penale", "note": "prepara, controlla e registra i depositi del PDP", "href": f"/fascicoli/{encoded_fid}#penale-pdp", "tone": "success"},
            {"label": "PDP Penale", "value": "Portale deposito atti penali", "note": "accesso dal browser con CNS/CIE", "href": "/pdp", "tone": "info"},
        ]
    # Civile, lavoro, famiglia, impresa e volontaria giurisdizione: PCT (D.M. 44/2011, art. 196-quater disp. att. c.p.c.).
    # Le schede di PDP, PAT e PTT non riguardano questo fascicolo e non si mostrano.
    return [
        {"label": "Deposito telematico", "value": "Prepara", "note": "busta, firma, PEC e ricevute", "href": f"/fascicoli/{encoded_fid}/deposito/prepara", "tone": "success"},
        {"label": "PolisWeb / PST", "value": "Apri", "note": "consultazione e acquisizione guidata", "href": f"/polisWeb?id_fasc={fid}", "tone": "primary"},
        {"label": "Checklist deposito", "value": "Verifica", "note": "busta, firme, PDF/A", "href": "/deposito/checklist", "tone": "success"},
    ]


def _quality(fascicolo: Any, cliente: Any, scadenze: list[Any], parti: list[Any]) -> list[dict[str, Any]]:
    governed_documents = _fast_documents_count(fascicolo)
    present_documents = len(getattr(fascicolo, "documenti", []) or [])
    portal_documents = _portal_documents_count(fascicolo)
    if present_documents:
        documents_label = f"{present_documents} elementi nel fascicolo"
        if portal_documents and portal_documents != present_documents:
            documents_label += f", {portal_documents} noti al portale"
    else:
        documents_label = f"{portal_documents} elementi noti al portale, nessun file acquisito" if portal_documents else "0 elementi"
    return [
        {"label": "Dati principali", "value": "titolo, tipo, ufficio", "ok": bool(getattr(fascicolo, "titolo", "") and getattr(fascicolo, "tipo", "")), "tone": "success"},
        {"label": "Cliente", "value": _fascicolo_client_label(fascicolo), "ok": bool(cliente), "tone": "success" if cliente else "warning"},
        {"label": "Parti", "value": f"{len(parti)} soggetti", "ok": bool(parti or getattr(fascicolo, "controparte", "")), "tone": "success" if parti else "warning"},
        {"label": "Documenti", "value": documents_label, "ok": bool(governed_documents), "tone": "primary"},
        {"label": "Scadenze", "value": f"{len(scadenze)} termini", "ok": bool(scadenze), "tone": "warning" if scadenze else "neutral"},
        {"label": "Controlli di conformità", "value": "attivi" if getattr(fascicolo, "compliance_controls_enabled", True) else "disattivati", "ok": bool(getattr(fascicolo, "compliance_controls_enabled", True)), "tone": "success" if getattr(fascicolo, "compliance_controls_enabled", True) else "orange"},
        {"label": "Allineamento portale", "value": _portal_sync_label(getattr(fascicolo, "sync_status", "")), "ok": not bool(getattr(fascicolo, "has_conflicts", False)), "tone": "danger" if getattr(fascicolo, "has_conflicts", False) else "success"},
    ]


def _full_fascicolo(
    fascicolo: Any,
    *,
    apps: Iterable[Any] | None = None,
    studio_avvocato_titolare: str = "",
    payment_summary: dict[str, Any],
) -> dict[str, Any]:
    base = _item_light(
        fascicolo,
        automatic_evidence=False,
        payment_summary=payment_summary,
    )
    next_hearing = _next_hearing_value(fascicolo, apps)
    closure_date = _closure_date_value(fascicolo)
    base.update(
        {
            "object": _text(getattr(fascicolo, "oggetto", "")),
            "counterparty": _text(getattr(fascicolo, "controparte", "")),
            "counterpartyTaxCode": _text(getattr(fascicolo, "cf_controparte", "")),
            "judge": _text(getattr(fascicolo, "giudice", "")),
            "section": _text(getattr(fascicolo, "sezione", "")),
            "leadLawyer": _lead_lawyer_label(getattr(fascicolo, "avvocato_referente", ""), studio_avvocato_titolare),
            "studioLeadLawyer": _text(studio_avvocato_titolare),
            "dominus": _text(getattr(fascicolo, "avvocato_dominus", "")),
            "value": _euro(getattr(fascicolo, "valore_causa", 0)),
            "quotedValue": _euro(getattr(fascicolo, "valore_preventivato", 0)),
            "agreedFee": _euro(getattr(fascicolo, "compenso_pattuito", 0)),
            "procedureType": _text(getattr(fascicolo, "tipo_procedimento", "")),
            "practiceId": _text(getattr(fascicolo, "id_pratica", "")),
            "practiceArea": _text(getattr(fascicolo, "area_pratica", "")),
            "proceduraOperativaCodice": _text(getattr(fascicolo, "procedura_operativa_codice", "")),
            "codiceOggettoPst": _codice_oggetto_label(fascicolo),
            "codiceGuidaPratica": _text(getattr(fascicolo, "codice_guida_pratica", "")),
            "fonteCodiceOggetto": _text(getattr(fascicolo, "fonte_codice_oggetto", "")),
            "fileFonteCodiceOggetto": _text(getattr(fascicolo, "file_fonte_codice_oggetto", "")),
            "firstHearing": _date_label(getattr(fascicolo, "data_prima_udienza", "")),
            "citationNotification": _date_label(getattr(fascicolo, "data_notifica_citazione", "")),
            "nextHearing": _date_label(next_hearing),
            "closedAt": _date_label(closure_date),
            "notes": _italian_dates_in_text(getattr(fascicolo, "note", "")),
            "reservedNotes": _italian_dates_in_text(getattr(fascicolo, "note_riservate", "")),
            "source": _text(getattr(fascicolo, "source", "")),
            "sourceExternalId": _text(getattr(fascicolo, "source_external_id", "")),
            "lastSyncAt": _date_label(getattr(fascicolo, "last_sync_at", "")),
            "syncStatus": _text(getattr(fascicolo, "sync_status", "")),
            "importLogId": _text(getattr(fascicolo, "import_log_id", "")),
            "sourceSnapshot": dict(getattr(fascicolo, "source_snapshot", {}) or {}),
            "hasConflicts": bool(getattr(fascicolo, "has_conflicts", False)),
            "documentSyncEnabled": bool(getattr(fascicolo, "document_sync_enabled", False)),
            "eventsSyncEnabled": bool(getattr(fascicolo, "events_sync_enabled", False)),
            "complianceControlsEnabled": bool(getattr(fascicolo, "compliance_controls_enabled", True)),
            "archiveReady": bool(getattr(fascicolo, "archivio_pronto", False)),
            "fascicoloVeloce": bool(getattr(fascicolo, "fascicolo_veloce", False)),
            "documentiInizialiCount": int(getattr(fascicolo, "documenti_iniziali_count", 0) or 0),
            "emailInizialiCount": int(getattr(fascicolo, "email_iniziali_count", 0) or 0),
            "typeRaw": _enum_value(getattr(fascicolo, "tipo", "")),
            "statusRaw": _enum_value(getattr(fascicolo, "stato", "")),
            "clientId": _text(getattr(fascicolo, "id_cliente", "")),
            "numeroRg": _text(getattr(fascicolo, "numero_rg", "")),
            "annoRg": str(getattr(fascicolo, "anno_rg", "") or ""),
            "valueRaw": str(getattr(fascicolo, "valore_causa", "") or ""),
            "quotedValueRaw": str(getattr(fascicolo, "valore_preventivato", "") or ""),
            "agreedFeeRaw": str(getattr(fascicolo, "compenso_pattuito", "") or ""),
            "firstHearingIso": _text(getattr(fascicolo, "data_prima_udienza", "")),
            "citationNotificationIso": _text(getattr(fascicolo, "data_notifica_citazione", "")),
            "nextHearingIso": _text(next_hearing),
            "closedAtIso": _text(closure_date),
        }
    )
    return base


def _sentenze_economiche_from_payment_summary(payment_summary: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(payment_summary, dict):
        return None
    items = payment_summary.get("items") or {}
    if not isinstance(items, dict):
        return None
    worklist: list[dict[str, Any]] = []
    sentence_signal = False
    pending = 0
    liquidazione_totale = 0.0
    for kind in ("liquidazione_giudice", "parcella", "contributo_unificato", "spese_esborsi"):
        item = items.get(kind) or {}
        if not isinstance(item, dict):
            continue
        status = _text(item.get("status"))
        amount = item.get("importo")
        source = _text(item.get("documentoFonte") or item.get("documento_fonte") or item.get("origine"))
        note = _text(item.get("note"))
        source_haystack = " ".join([source, _text(item.get("origine")), _text(item.get("natura")), note]).casefold()
        if "sentenza" in source_haystack or kind in {"liquidazione_giudice", "parcella"} and (amount is not None or source):
            sentence_signal = True
        if amount is None and status in {"", "da_registrare", "da_emettere"} and not source:
            continue
        amount_number: float | None = None
        if amount is not None:
            try:
                amount_number = float(amount or 0.0)
            except (TypeError, ValueError):
                amount_number = None
        if kind == "liquidazione_giudice" and amount_number is not None:
            liquidazione_totale += amount_number
        if status in {"da_registrare", "da_emettere", "parziale"}:
            pending += 1
        readable_source = _readable_document_source(source, default="Documento economico del fascicolo") if source else ""
        hint_parts = [
            _text(item.get("statusLabel") or PAYMENT_STATUS_LABELS.get(status)),
            f"Fonte: {readable_source}" if readable_source else "",
        ]
        if not readable_source and note:
            hint_parts.append(_short(note, 130))
        label = {
            "liquidazione_giudice": "Liquidazione letta",
            "parcella": "Proforma/parcella",
            "contributo_unificato": "Contributo unificato",
            "spese_esborsi": "Spese/esborsi",
        }.get(kind, PAYMENT_KIND_LABELS.get(kind, "Controllo economico"))
        value = _amount_label(amount_number) if amount_number is not None else _text(item.get("importoLabel") or item.get("statusLabel"), "Da verificare")
        worklist.append(
            {
                "label": label,
                "value": value,
                "hint": " - ".join(part for part in hint_parts if part),
                "tone": _text(item.get("tone"), "warning" if status in {"da_registrare", "da_emettere", "parziale"} else "success"),
            }
        )
    if not sentence_signal or not worklist:
        return None
    main_value = _euro(liquidazione_totale) if liquidazione_totale else f"{len(worklist)} evidenze"
    return {
        "totals": {
            "sentenze_lette": 1,
            "sentenze_verificate": 0,
            "da_verificare": pending,
            "crediti_cliente": 0.0,
            "crediti_avvocato_antistatario": 0.0,
            "spese_liquidate_totale": round(liquidazione_totale, 2),
            "contributo_unificato_alert": 1 if (items.get("contributo_unificato") or {}).get("status") in {"da_registrare", "parziale"} else 0,
        },
        "worklist": worklist,
        "kpi": {
            "label": "Evidenze economiche lette",
            "value": main_value,
            "tone": "warning" if pending else "success",
        },
    }


_SENTENZA_SOURCE_KEY_RE = re.compile(r"sentenza_key:[^\s;,)]*")


def _sentenze_worklist_visible(worklist: Any) -> list[dict[str, Any]]:
    visible: list[dict[str, Any]] = []
    for raw in worklist or []:
        if not isinstance(raw, dict):
            continue
        item = dict(raw)
        hint = _text(item.get("hint"))
        if hint:
            item["hint"] = _SENTENZA_SOURCE_KEY_RE.sub(
                lambda match: _readable_document_source(match.group(0), default="Sentenza indicizzata nel fascicolo"),
                hint,
            )
        visible.append(item)
    return visible


def _sentenze_economiche(fid: str, payment_summary: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Contesto economico da sentenza per il fascicolo (credito cliente art. 91,
    credito avvocato antistatario art. 93, alert contributo unificato).

    Riusa il runtime che gestisce già flag + tenant (slug) + repository + riepilogo:
    non aprire il repo con `_current_tenant_id()` (usa g.tenant.id, mentre gli audit
    sono scritti per slug -> liste vuote). Ritorna None se il flag è spento, se manca
    il contesto studio o se non ci sono sentenze analizzate: la sezione UI resta vuota.
    """

    try:
        from web.services.sentenza_economic_runtime import build_sentenza_economic_payload

        payload = build_sentenza_economic_payload(str(fid or ""))
    except Exception:
        payload = {}
    if payload.get("ok"):
        summary = payload.get("summary") or {}
        totals = summary.get("totals") or {}
        if int(totals.get("sentenze_lette") or 0):
            audits = {audit["id"]: audit for audit in payload.get("audits") or []}
            from pct.sentenza_automatica import CREDITI

            crediti_confermati = [
                {"importo": evento.get("amount"), "documento_id": audit.get("documento_id"),
                 "impronta": audit.get("document_hash_sha256")}
                for evento in payload.get("eventi") or []
                if evento.get("status") == "confirmed" and evento.get("event_type") in CREDITI
                and (audit := audits.get(evento.get("source_id"))) is not None
            ]
            return {
                "totals": totals,
                "worklist": _sentenze_worklist_visible(summary.get("worklist") or []),
                "kpi": summary.get("kpi") or {},
                "crediti_confermati": crediti_confermati,
            }
    return _sentenze_economiche_from_payment_summary(payment_summary)


@istantanea_dettaglio
def build_react_fascicolo_detail_payload(
    *,
    get_fascicoli: Callable[[], Any],
    get_clienti: Callable[[], Any],
    get_agenda: Callable[[], Any],
    get_scadenziario: Callable[[], Any],
    get_soggetti: Callable[[], Any],
    get_preventivi: Callable[[], Any],
    get_fatturazione: Callable[[], Any],
    get_timesheet: Callable[[], Any],
    get_practice_engine: Callable[[], Any] | None = None,
    get_config_studio: Callable[[], Any] | None = None,
    id_fasc: str,
    studio_avvocato_titolare: str = "",
    include_sections: Iterable[str] | None = None,
    get_agenda_candidati_fascicolo: Callable[[str], Iterable[Any]] | None = None,
    get_scadenze_del_fascicolo: Callable[[str], list[Any]] | None = None,
) -> dict[str, Any]:
    fascicoli_repo = get_fascicoli()
    fascicolo = _safe("fascicolo", lambda: _resolve_fascicolo(fascicoli_repo, id_fasc), None)
    if not fascicolo:
        return {"source": "repository_reali", "generatedAt": _now(), "contracts": _contracts(), "notFound": True, "fascicolo": {"id": id_fasc}}
    fid = _text(getattr(fascicolo, "id", id_fasc))
    include = {str(section).strip().lower() for section in (include_sections or []) if str(section).strip()}
    include_all = "all" in include or "*" in include
    load_documents = include_all or "documenti" in include or "documents" in include
    load_activities = include_all or "attivita" in include or "activities" in include
    load_deadlines = include_all or "scadenze" in include or "deadlines" in include
    load_deposits = include_all or "depositi" in include or "deposits" in include
    load_regia = include_all or "regia" in include or "practice_engine" in include
    # Il catalogo dei 283 tipi di deposito (circa 2,7 MB) serve solo alla pagina del deposito telematico: il dettaglio
    # del fascicolo non lo usa e lo riceveva a ogni apertura di Comunicazioni o della regia (verifica del 01/11/2026).
    load_deposit_catalog = include_all or "catalogo_depositi" in include
    load_relata = include_all or "relata" in include or "relata_notifica" in include
    load_audit = include_all or "audit" in include
    load_lex = include_all or load_documents or "lex" in include or "lex_indexing" in include
    clienti = _safe("clienti", lambda: get_clienti().tutti(), [])
    cliente = _safe("cliente", lambda: get_clienti().get(getattr(fascicolo, "id_cliente", "")), None) if getattr(fascicolo, "id_cliente", "") else None
    apps = _safe("agenda", lambda: _agenda_for_fascicolo(
        get_agenda, fascicolo, candidati=get_agenda_candidati_fascicolo), [])
    def scadenze_collegate():
        if get_scadenze_del_fascicolo is not None:
            return get_scadenze_del_fascicolo(fid)
        return get_scadenziario().tutte(id_fascicolo=fid, solo_aperte=False)

    scadenze = _safe("scadenziario", scadenze_collegate, [])
    scadenze = [s for s in scadenze if _enum_value(getattr(s, "stato", "")).upper() not in {"ANNULLATO", "COMPLETATO"}]
    apps = [a for a in apps if _enum_value(getattr(a, "stato", "")).upper() != "ANNULLATO"]
    parti = _safe("soggetti", lambda: get_soggetti().parti_fascicolo(fid), [])
    parties = _parties(parti, fascicolo=fascicolo, cliente=cliente, clienti=clienti if isinstance(clienti, list) else [])
    preventivi_repo = _safe("preventivi_repo", lambda: get_preventivi(), None)
    preventivi = _safe("preventivi", lambda: preventivi_repo.preventivi_per_fascicolo(fid), []) if preventivi_repo else []
    conferimenti = _safe("conferimenti", lambda: preventivi_repo.conferimenti_per_fascicolo(fid), []) if preventivi_repo else []
    parcelle = _safe("parcelle", lambda: get_fatturazione().per_fascicolo(fid), [])
    timesheet_entries = _safe("timesheet", lambda: get_timesheet().per_fascicolo(fid), [])
    visible_activity_records = _visible_activity_records(fascicolo)
    technical_activity_records = _technical_activity_records(fascicolo)
    visible_activities = _activities(fascicolo, appointments=apps) if load_activities else []
    activities = visible_activities if load_activities else []
    technical_events = _activities(
        fascicolo,
        records=technical_activity_records,
        technical=True,
    ) if load_activities else []
    visible_requests = [item for item in visible_activities if "ISTAN" in item["type"].upper() or "ISTAN" in item["title"].upper()]
    requests = visible_requests if load_activities else []
    visible_deposits = _deposits(fascicolo)
    notification_communication_ids = [_document_id(doc) for doc in _notification_communication_documents(fascicolo)]
    notification_relata = _notification_relata(fascicolo) if load_relata else _notification_relata(fascicolo, [])
    relata_count = max(
        int(notification_relata.get("pendingPortalDocuments") or 0),
        int(notification_relata.get("relataDocuments") or 0),
        int(notification_relata.get("signedRelataDocuments") or 0),
        int(notification_relata.get("proofDocuments") or 0),
        1 if _text(notification_relata.get("status")) not in {"monitoraggio", "nessuna_notifica"} else 0,
    )
    from pct.practice_engine.fase_deposito import fase_deposito

    fase_deposito_corrente = fase_deposito(fascicolo)
    quick_counts = {
        "profilo": len(_profile(fascicolo, apps=apps, studio_avvocato_titolare=studio_avvocato_titolare)),
        "documenti": len(getattr(fascicolo, "documenti", []) or []),
        "attivita": len(visible_activity_records),
        "eventi_tecnici": len(technical_activity_records),
        "udienze_scadenze": len(scadenze) + len(apps),
        "comunicazioni": len(visible_deposits) + len(notification_communication_ids),
        "istanze": len(visible_requests),
        "relata_notifica": relata_count,
    }
    audit_trail = audit_del_fascicolo(fid, get_practice_engine=get_practice_engine) if load_audit else _audit_trail_placeholder()
    audit_bundle_action = _text((audit_trail.get("actions") or {}).get("bundle"))
    quick_counts["audit"] = int((audit_trail.get("summary") or {}).get("total") or 0)
    lex_indexing = _safe(
        "lex_indexing",
        lambda: _lex_indexing_summary(fid),
        {
            "total_documents": 0,
            "ready": 0,
            "queued": 0,
            "indexing": 0,
            "errors": 0,
            "stale": 0,
            "last_indexed_at": None,
            "status": "ready",
        },
    ) if load_lex else {
        "total_documents": _fast_documents_count(fascicolo),
        "ready": 0,
        "queued": 0,
        "indexing": 0,
        "errors": 0,
        "stale": 0,
        "not_indexed": 0,
        "archived": 0,
        "last_indexed_at": None,
        "status": "ready",
        "warnings": [],
    }
    known_document_count = _fast_documents_count(fascicolo)
    if known_document_count and int(lex_indexing.get("total_documents") or 0) == 0:
        lex_indexing = {**lex_indexing, "total_documents": known_document_count}
    load_document_presidio = include_all or load_deadlines or load_documents or not include
    document_presidio = (
        _document_presidio_for_fascicolo(
            fascicolo,
            # La consultazione non è un evento della fonte: accodare da una
            # GET produce GET -> revisione SQL -> refresh -> nuova GET.
            # Nuove fonti e comandi POST usano già la coda persistente nativa.
            ensure_missing=False,
        )
        if load_document_presidio
        else {
            "status": "lazy_non_caricato",
            "tone": "neutral",
            "summary": "Apri udienze, scadenze o documenti per leggere decreti e termini dal fascicolo.",
            "nextAction": None,
            "actions": [],
            "warnings": [],
            "sources": [],
        }
    )
    scadenze_proiettate = _deadlines(scadenze, appuntamenti=apps,
                                   documenti=getattr(fascicolo, "documenti", ()) or ()) if load_deadlines or not include else []
    if document_presidio.get("actions") and scadenze_proiettate:
        _allinea_azioni_documentali_note(document_presidio, fid, scadenze, scadenze_proiettate)
    quick_counts["presidio_documenti"] = len(document_presidio.get("actions") or [])
    fascicoli_scope: list[Any] = []
    duplicate_check_reason = ""
    duplicate_key = normalise_practice_duplicate_key(fascicolo)
    if duplicate_key:
        try:
            indice = getattr(fascicoli_repo, "identita_per_confronto_fascicoli", None)
            if not callable(indice):
                indice = getattr(fascicoli_repo, "indice_leggero", None)
            fascicoli_scope = list(indice()) if callable(indice) else list(fascicoli_repo.tutti())
        except Exception:
            duplicate_check_reason = "L'archivio fascicoli non è stato letto: riprova il controllo prima di attestare l'assenza di doppioni."
    else:
        duplicate_check_reason = "Cliente e numero R.G. devono essere completi per confrontare il fascicolo con l'archivio dello studio."
    if not duplicate_check_reason and not fascicoli_scope:
        duplicate_check_reason = "L'archivio fascicoli non ha restituito pratiche confrontabili: aggiorna l'archivio e ripeti il controllo."
    duplicate_check_ready = not duplicate_check_reason
    duplicate_group = None
    related_duplicate_rows: list[Any] = []
    if duplicate_check_ready:
        try:
            duplicate_group = _duplicate_group_for_fascicolo(fascicoli_scope, fascicolo)
            related_duplicate_rows = _related_duplicate_fascicoli(fascicoli_scope, fascicolo)
            # Le righe dell'indice sono anagrafiche: senza documenti il
            # presidio documentale vedrebbe zero allegati sui collegati e
            # scriverebbe un'impronta falsa. Qui si idratano per intero, e
            # sono pochi per definizione (stesso cliente, stesso ruolo).
            related_duplicate_rows = _idrata_fascicoli_collegati(
                fascicoli_repo, related_duplicate_rows
            )
        except Exception:
            duplicate_check_ready = False
            duplicate_check_reason = "Il confronto con l'archivio fascicoli non è terminato: riprova il controllo prima di attestare l'assenza di doppioni."
    payment_summary_detail = payment_summary_for_fascicolo_fast(
        fascicolo,
        related_fascicoli=related_duplicate_rows,
        parcelle=parcelle,
        duplicate_group=duplicate_group,
    )
    deposit_readiness = _safe(
        "deposit_readiness",
        lambda: deposito_ministerial_readiness(
            fascicolo=fascicolo,
            get_clienti=get_clienti,
            get_soggetti=get_soggetti,
            get_config_studio=get_config_studio if callable(get_config_studio) else (lambda: None),
            operatore=studio_avvocato_titolare,
        ),
        {
            "contributoUnificato": {"ready": False, "mode": "da_definire", "label": "Da definire", "amount": None, "amountLabel": "", "source": "", "message": "Definisci il contributo unificato."},
            "anagraficaProcedimento": {"ready": False, "label": "Da completare", "missing": [], "message": "Controlla i dati del procedimento."},
            "valoreCausa": {"ready": False, "value": None, "valueLabel": "", "derivedFromExemption": False, "message": "Inserisci il valore della causa."},
        },
    )
    profile_payload = getattr(fascicolo, "profilo_deposito", {}) or {}
    preparation_raw = profile_payload.get("preparazione_busta") if isinstance(profile_payload, dict) else {}
    preparation_raw = preparation_raw if isinstance(preparation_raw, dict) else {}
    preparation_documents = preparation_raw.get("documents") if isinstance(preparation_raw.get("documents"), list) else []
    preparation_workflow = deposito_workflow_state(preparation_raw)
    preparation_datiatto_extra = preparation_raw.get("datiatto_extra")
    preparation_datiatto_extra = preparation_datiatto_extra if isinstance(preparation_datiatto_extra, dict) else {}
    citation_date = _text(getattr(fascicolo, "data_notifica_citazione", ""))
    if citation_date and not _text(preparation_datiatto_extra.get("data_notifica_citazione")):
        preparation_datiatto_extra = {
            **preparation_datiatto_extra,
            "data_notifica_citazione": citation_date,
        }
    if not _text(preparation_datiatto_extra.get("professionista_ruolo")) and callable(get_config_studio):
        try:
            saved_role = _text(getattr(get_config_studio().config.studio, "deposito_telematico_role", ""))
        except Exception:
            saved_role = ""
        if saved_role:
            preparation_datiatto_extra = {
                **preparation_datiatto_extra,
                "professionista_ruolo": saved_role,
            }
    if not isinstance(preparation_datiatto_extra.get("terzi"), list) and isinstance(preparation_datiatto_extra.get("terzo"), dict):
        preparation_datiatto_extra = {**preparation_datiatto_extra, "terzi": [preparation_datiatto_extra["terzo"]]}
    deposit_preparation = {
        "saved": bool(preparation_documents or preparation_datiatto_extra or preparation_raw.get("updated_at")),
        "typeKey": _text(preparation_raw.get("tipo_deposito_telematico_key")),
        "typeLabel": _text(preparation_raw.get("tipo_deposito_telematico_label")),
        "policy": _text(preparation_raw.get("tipo_deposito_telematico_policy")),
        "updatedAt": _text(preparation_raw.get("updated_at")),
        "updatedBy": _text(preparation_raw.get("updated_by")),
        "workflowFingerprint": _text(preparation_workflow.get("fingerprint")),
        "pecBody": _text(preparation_raw.get("corpo_pec")),
        "proofCompleted": bool(preparation_workflow["proof"]["ok"]),
        "proofCompletedAt": _text(preparation_workflow["proof"].get("completed_at")),
        "simulationCompleted": bool(preparation_workflow["simulation"]["ok"]),
        "simulationCompletedAt": _text(preparation_workflow["simulation"].get("completed_at")),
        "sendCompleted": bool(preparation_workflow["send"]["ok"]),
        "sendCompletedAt": _text(preparation_workflow["send"].get("completed_at")),
        "datiattoExtra": preparation_datiatto_extra,
        "documents": [
            {
                "documentId": _text(row.get("documentId") or row.get("document_id")),
                "selected": bool(row.get("selected")),
                "role": _text(row.get("role")),
                "studioDocumentType": _text(row.get("studioDocumentType") or row.get("studio_document_type")),
                "alreadySigned": bool(row.get("alreadySigned") or row.get("already_signed")),
                "requiresSignature": bool(row.get("requiresSignature") or row.get("requires_signature")),
                "additionalSignature": bool(row.get("additionalSignature") or row.get("additional_signature")),
            }
            for row in preparation_documents
            if isinstance(row, dict) and _text(row.get("documentId") or row.get("document_id"))
        ],
    }
    sentenze_economiche = _sentenze_economiche(fid, payment_summary=payment_summary_detail)
    operational_presidio = build_fascicolo_operational_presidio(
        fascicolo=fascicolo,
        document_presidio=document_presidio,
        notification_relata=notification_relata,
        payment_summary=payment_summary_detail,
        deposits=visible_deposits if load_deposits or include_all or not include else [],
        duplicate_group=duplicate_group,
        duplicate_scope_count=len(fascicoli_scope),
        duplicate_check_ready=duplicate_check_ready,
        duplicate_check_reason=duplicate_check_reason,
        sentenze_economiche=sentenze_economiche,
        spese_sentenza=_spese_lette_dalla_sentenza(fascicolo),
    )
    quick_counts["presidio_operativo"] = len(operational_presidio.get("actions") or [])
    regia_payload = (
        build_react_practice_engine_payload(
            fascicolo_id=fid,
            get_fascicoli=get_fascicoli,
            get_clienti=get_clienti,
            get_preventivi=get_preventivi,
            get_fatturazione=get_fatturazione,
            get_practice_engine=get_practice_engine,
        )
        if callable(get_practice_engine) and load_regia
        else {
            "source": "repository reale",
            "mock_fallback": False,
            "page_state": "lazy_non_caricata" if callable(get_practice_engine) else "runtime_non_configurato",
            "header": {
                "title": _text(getattr(fascicolo, "titolo", "")),
                "practiceType": _enum_value(getattr(fascicolo, "tipo", "")),
                "area": _text(getattr(fascicolo, "area_pratica", "")),
                "channel": "",
                "registry": "",
                "workflow": "",
                "operationalState": "Da caricare",
                "completion": 0,
                "nextAction": "Apri la sezione Regia Operativa per caricare i controlli.",
            },
            "profile": {},
            "economics": {},
            "checklist": [],
            "documentSlots": [],
            "validation": {"status": "lazy_non_caricata", "ready": False, "lastCheck": "", "blockers": [], "warnings": [], "results": []},
            "deposit": {},
            "timeline": [],
            "evidencePack": {},
            "actions": {},
        }
    )
    deposit_catalog = (
        _safe(
            "deposit_catalog",
            # Il browser deve poter scegliere la qualifica prima del tipo di deposito.
            # Il POST applica comunque il filtro fail-closed sul ruolo selezionato.
            lambda: build_deposit_catalog_payload(include_entries=True),
            {},
        )
        if load_deposit_catalog
        else {}
    )
    # Il dettaglio salvato non incorpora la Lettura: viene aggiunta al
    # momento della risposta dal pannello già pronto e valido per il profilo.
    from web.services.pannelli_pronti_runtime import calcolo_in_corso

    initial_lettura = (
        _safe("initial_lettura", lambda: _initial_lettura_fascicolo(fid), None)
        if (include_all or "lettura" in include) and not calcolo_in_corso()
        else None
    )
    return {
        "source": "repository_reali",
        "generatedAt": _now(),
        # Quali fasi hanno pesato su questa apertura. Serve al fascicolo
        # aperto per la prima volta, che puo' costare decine di secondi
        # mentre la riapertura e' immediata: senza questo elenco il totale
        # non dice dove sono finiti.
        "tempiMs": fasi_lente(),
        "contracts": _contracts(),
        "fascicolo": _full_fascicolo(
            fascicolo,
            apps=apps,
            studio_avvocato_titolare=studio_avvocato_titolare,
            payment_summary=payment_summary_detail,
        ),
        "quickCounts": quick_counts,
        "notificationCommunicationIds": notification_communication_ids,
        "depositPhaseSummary": {"codice": fase_deposito_corrente.codice},
        "lex_indexing": lex_indexing,
        "profile": _profile(fascicolo, apps=apps, studio_avvocato_titolare=studio_avvocato_titolare),
        "documents": _documents(fascicolo, gestore_fascicoli=fascicoli_repo) if load_documents else [],
        "activities": activities,
        "technicalEvents": technical_events,
        "agendaLoaded": load_deadlines or not include,
        "deadlines": scadenze_proiettate,
        "appointments": _appointments(apps) if load_deadlines or not include else [],
        "documentPresidio": document_presidio,
        "operationalPresidio": operational_presidio,
        "deposits": visible_deposits if load_deposits else [],
        "requests": requests,
        "participantCorrections": participant_correction_sources(parti, fid) if load_deposits else [],
        "parties": parties,
        "history": _history(fascicolo),
        "client": _client_payload(cliente),
        "economics": _economics(
            preventivi, conferimenti, parcelle, timesheet_entries, fascicolo, payment_summary=payment_summary_detail,
        ),
        "sentenzeEconomiche": sentenze_economiche,
        "workflow": _workflow(preventivi, conferimenti, parcelle, timesheet_entries, cliente),
        "regia": regia_payload,
        "telematic": _telematic(fascicolo),
        "notificationRelata": notification_relata,
        "quality": _quality(fascicolo, cliente, scadenze, parties),
        "depositOffice": _deposit_office_payload(fascicolo),
        "depositCatalog": deposit_catalog,
        "depositReadiness": deposit_readiness,
        "depositPreparation": deposit_preparation,
        "initialLettura": initial_lettura,
        "signature": _signature_settings(get_config_studio),
        "auditTrail": audit_trail,
        "actions": {
            "changeState": f"/fascicoli/{fid}/stato",
            "define": f"/fascicoli/{fid}/definisci",
            "archive": f"/fascicoli/{fid}/archivia",
            "restore": f"/fascicoli/{fid}/ripristina",
            "delete": f"/fascicoli/{fid}/elimina",
            "uploadDocument": f"/fascicoli/{fid}/documenti/carica",
            "importPortal": f"/fascicoli/{fid}/documenti/importa-portale",
            "addActivity": f"/fascicoli/{fid}/attivita/aggiungi",
            "complianceOn": f"/fascicoli/{fid}/conformita/controlli?enabled=1",
            "complianceOff": f"/fascicoli/{fid}/conformita/controlli?enabled=0",
            "exportPdf": f"/fascicoli/{fid}/pdf",
            "archiveZip": f"/fascicoli/{fid}/archivio/scarica",
            "auditBundle": audit_bundle_action,
            "refreshLexIndex": f"/api/v1/ui/fascicoli/{fid}/lex-indexing/aggiorna",
            "retryLexIndexErrors": f"/api/v1/ui/fascicoli/{fid}/lex-indexing/riprova-errori",
        },
        "options": _options(),
    }


def build_react_fascicolo_document_inventory(get_fascicoli: Callable[[], Any], id_fasc: str) -> dict[str, Any]:
    """Serve l'inventario senza aprire gli allegati, riusando anche gli esiti correnti se disponibili."""
    from web.services.riscontri_processuali_runtime import risultato_materializzato

    salvato = risultato_materializzato(id_fasc, "documenti")
    if salvato and (salvato.get("fascicolo") or {}).get("id") == id_fasc and isinstance(salvato.get("documents"), list):
        return {
            "fascicolo": {"id": id_fasc},
            "quickCounts": {"documenti": (salvato.get("quickCounts") or {}).get("documenti", 0)},
            "documents": salvato["documents"],
        }
    fascicolo = get_fascicoli().get(id_fasc)
    if fascicolo is None:
        return {"notFound": True, "errore": "Fascicolo non trovato."}
    return {
        "fascicolo": {"id": fascicolo.id},
        "quickCounts": {"documenti": len(fascicolo.documenti or [])},
        "documents": _documents(fascicolo, solo_inventario=True),
    }


def _lex_indexing_summary(fid: str) -> dict[str, Any]:
    from web.services.document_intelligence_runtime import build_lex_indexing_summary_payload

    return build_lex_indexing_summary_payload(fid, process=False, apply_automations=False)


def build_react_fascicoli_export_payload(*, get_fascicoli: Callable[[], Any], get_scadenziario: Callable[[], Any]) -> dict[str, Any]:
    page = build_react_fascicoli_payload(get_fascicoli=get_fascicoli, get_scadenziario=get_scadenziario)
    recent = page["items"][:12]
    return {
        "source": "repository_reali",
        "generatedAt": _now(),
        "summary": page["summary"],
        "formats": [
            {"id": "pdf", "label": "PDF lista", "description": "Elenco fascicoli filtrato", "href": "/fascicoli/export.pdf", "tone": "danger"},
            {"id": "csv", "label": "CSV", "description": "Dati strutturati per analisi", "href": "/fascicoli/export.csv", "tone": "success"},
            {"id": "single_pdf", "label": "PDF singolo", "description": "Scheda completa del fascicolo", "href": "/fascicoli/<id>/pdf", "tone": "primary"},
            {"id": "zip", "label": "ZIP archivio", "description": "Archivio documentale dei fascicoli chiusi", "href": "/fascicoli/<id>/archivio/scarica", "tone": "neutral"},
        ],
        "fields": [
            # Solo le colonne che l'export CSV/PDF contiene davvero (web/bootstrap/export_routes.py).
            {"key": "numero", "label": "Numero interno", "checked": True},
            {"key": "rg", "label": "N. causa / RG", "checked": True},
            {"key": "titolo", "label": "Titolo", "checked": True},
            {"key": "tipo", "label": "Tipo fascicolo", "checked": True},
            {"key": "stato", "label": "Stato", "checked": True},
            {"key": "cliente", "label": "Cliente", "checked": True},
            {"key": "controparte", "label": "Controparte", "checked": True},
            {"key": "tribunale", "label": "Ufficio giudiziario", "checked": True},
            {"key": "date", "label": "Date apertura/chiusura", "checked": True},
            {"key": "avvocato", "label": "Avvocato referente", "checked": True},
        ],
        "presets": [
            {"label": "Attivi", "description": "Tutti i fascicoli non archiviati", "href": "/fascicoli/export.pdf", "tone": "primary"},
            {"label": "Da archiviare", "description": "Fascicoli definiti pronti per conservazione", "href": "/fascicoli/export.pdf?stato=DEFINITO", "tone": "warning"},
            {"label": "CSV completo", "description": "Tutti i fascicoli con i campi indicati", "href": "/fascicoli/export.csv", "tone": "success"},
            {"label": "CSV economico", "description": "Tutti i fascicoli con contributo unificato, spese, liquidazione, parcella e totale registrato", "href": "/export/fascicoli.csv", "tone": "purple"},
            {"label": "Archivio", "description": "Controllo fascicoli chiusi", "href": "/fascicoli/archivio", "tone": "neutral"},
        ],
        "recent": recent,
        "facets": page["facets"],
    }


def _regime_fiscale_studio() -> str:
    """Regime fiscale dello studio per le proforma automatiche (pct.fatturazione_regime)."""
    try:
        from web.helpers import regime_fiscale_studio

        return regime_fiscale_studio()
    except Exception:
        return ""
