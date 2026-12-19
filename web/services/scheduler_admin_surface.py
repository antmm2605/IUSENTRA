"""Payload e azioni per la console superadmin delle pianificazioni."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from flask import current_app

from pct.scheduler_registry import (
    DELEGATED_AGENT_TEMPLATES,
    SchedulerRegistryRepository,
    apply_scheduler_registry,
    dispatch_requested_manual_runs,
    scheduler_registry_repository,
    template_catalog,
)
from web.services.security_redaction import redact_exception_details


class SchedulerConsoleError(ValueError):
    """Errore di governance da mostrare così com'è nella console pianificazioni."""


def _repository() -> SchedulerRegistryRepository:
    return scheduler_registry_repository(current_app.config)


def _status_class(status: str) -> str:
    key = str(status or "").strip().lower()
    if key == "completed":
        return "success"
    if key in {"failed", "error", "missed"}:
        return "danger"
    if key == "running":
        return "primary"
    if key == "requested":
        return "warning"
    if key == "cancelled":
        return "secondary"
    return "secondary"


def _parse_datetime(value: Any) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(raw, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _int_value(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _payload_error_messages(value: Any) -> list[str]:
    messages: list[str] = []
    if isinstance(value, dict):
        if value.get("ok") is False:
            messages.append("Controllo interno non riuscito.")
        for key in ("error", "error_message"):
            message = str(redact_exception_details(value.get(key)) or "").strip()
            if message:
                messages.append(message)
        inner_errors = value.get("inner_errors")
        if isinstance(inner_errors, list):
            messages.extend(
                str(redact_exception_details(item)).strip()
                for item in inner_errors
                if str(redact_exception_details(item) or "").strip()
            )
        for nested in value.values():
            messages.extend(_payload_error_messages(nested))
    elif isinstance(value, list):
        for item in value:
            messages.extend(_payload_error_messages(item))
    return list(dict.fromkeys(messages))


def _sum_metric(value: Any, metric_name: str) -> int:
    if isinstance(value, dict):
        total = _int_value(value.get(metric_name))
        for nested in value.values():
            total += _sum_metric(nested, metric_name)
        return total
    if isinstance(value, list):
        return sum(_sum_metric(item, metric_name) for item in value)
    return 0


def _published_count(value: Any) -> int:
    if isinstance(value, dict):
        total = 0
        for key in ("published_count", "autopublished_count"):
            total += _int_value(value.get(key))
        autopublished = value.get("autopublished")
        if isinstance(autopublished, dict):
            total += _int_value(autopublished.get("count"))
        for nested in value.values():
            if nested is not autopublished:
                total += _published_count(nested)
        return total
    if isinstance(value, list):
        return sum(_published_count(item) for item in value)
    return 0


def _is_legal_update_run(run: dict[str, Any]) -> bool:
    text = " ".join(
        str(run.get(key) or "")
        for key in ("job_id", "template_key", "job_name", "job_family")
    ).lower()
    return "legal_" in text or "aggiornamenti legali" in text or "fonte legale" in text


def _is_stale_running(run: dict[str, Any]) -> bool:
    if str(run.get("status") or "").strip().lower() != "running":
        return False
    started = _parse_datetime(run.get("started_at") or run.get("created_at"))
    if started is None:
        return True
    return datetime.now(UTC) - started > timedelta(hours=2)


def _legal_update_message(run: dict[str, Any]) -> str:
    result = run.get("result") if isinstance(run.get("result"), dict) else {}
    documents_read = _sum_metric(result, "documents_found")
    analyzed = _sum_metric(result, "processed")
    discarded = _sum_metric(result, "skipped_unchanged")
    published = _published_count(result)
    verification_attempts = _sum_metric(result, "web_verification_attempts")
    evidence_saved = _sum_metric(result, "verification_evidence_saved")
    attachments_saved = _sum_metric(result, "verification_attachments_saved")
    discarded_label = f", {discarded} invariati o scartati" if discarded else ""
    evidence_label = (
        f", {evidence_saved} evidenze web salvate"
        f"{f' e {attachments_saved} allegati' if attachments_saved else ''}"
        if evidence_saved
        else ""
    )
    if published > 0:
        return (
            f"{documents_read} documenti letti, {analyzed} analizzati, "
            f"{published} schede pubblicate{evidence_label}{discarded_label}."
        )
    if verification_attempts > 0:
        return (
            f"Controllo completato senza schede pubblicate: {documents_read} documenti letti, "
            f"{analyzed} analizzati, {verification_attempts} verifiche web tentate"
            f"{evidence_label}{discarded_label}."
        )
    return (
        f"Controllo completato, nessuna scheda pubblicata: "
        f"{documents_read} documenti letti, {analyzed} analizzati{discarded_label}."
    )


_GENERIC_RUN_MESSAGES = (
    "esecuzione completata dal worker",
    "esecuzione completata in",
    "esecuzione agente in corso",
)


def _is_generic_run_message(message: str) -> bool:
    lowered = str(message or "").strip().lower()
    return not lowered or any(lowered.startswith(prefix) for prefix in _GENERIC_RUN_MESSAGES)


def _surface_run(run: dict[str, Any]) -> dict[str, Any]:
    row = dict(run)
    status = str(row.get("status") or "").strip().lower()
    result = row.get("result") if isinstance(row.get("result"), dict) else {}
    errors = _payload_error_messages(result)
    if status == "completed" and errors:
        # Esecuzione conclusa ma con avvisi annidati nel payload: non è un
        # fallimento (il lavoro fatto resta valido) e non deve marcare rosso
        # l'intera pianificazione.
        row["status_label"] = "Completata con avvisi"
        row["status_class"] = "warning"
        base_message = str(row.get("message") or "").strip()
        notice = "; ".join(errors[:2])
        row["message"] = f"{base_message} Avvisi: {notice}" if base_message and not _is_generic_run_message(base_message) else f"Avvisi: {notice}"
        return row
    if _is_stale_running(row):
        row["status"] = "failed"
        row["status_label"] = "Interrotto, da verificare"
        row["status_class"] = "danger"
        row["message"] = "Esecuzione rimasta in corso oltre il tempo atteso."
        return row
    row["status_class"] = _status_class(status)
    if status == "running" and result.get("event") == "submitted":
        row["status_label"] = "Avvio non confermato"
        row["status_class"] = "warning"
    if status == "completed" and _is_legal_update_run(row):
        row["status_label"] = "Controllo completato"
        # Il riepilogo dell'agente ("presidio rinviato, fonte fuori dalla fase 9",
        # "N documenti trovati, N lavorati…") è più utile del conteggio sintetico:
        # si riscrive il messaggio solo quando è quello generico del worker.
        if _is_generic_run_message(str(row.get("message") or "")):
            row["message"] = _legal_update_message(row)
    return row


def _job_status(job: dict[str, Any], latest_run: dict[str, Any] | None) -> dict[str, str]:
    if not job.get("enabled"):
        return {"label": "Pausata", "class": "secondary"}
    if latest_run:
        status = str(latest_run.get("status") or "")
        if status in {"failed", "error", "missed"}:
            return {"label": str(latest_run.get("status_label") or "Da verificare"), "class": "danger"}
        if status == "cancelled":
            return {"label": "Annullata", "class": "secondary"}
        if status in {"requested", "dispatched"}:
            return {"label": "Richiesta", "class": "warning"}
        if status == "running":
            return {"label": str(latest_run.get("status_label") or "In corso"),
                    "class": str(latest_run.get("status_class") or "primary")}
    return {"label": "Attiva", "class": "success"}


def leggi_stato_archivio_legale() -> dict[str, Any]:
    try:
        from web.services.legal_update_surface import build_legal_update_pipeline_runtime

        pipeline = build_legal_update_pipeline_runtime(current_app._get_current_object())
        headline = dict((pipeline.dashboard_snapshot() or {}).get("headline") or {})
    except Exception as exc:
        current_app.logger.exception("Stato archivio legale non leggibile: %s", exc)
        return {
            "available": False,
            "status_label": "Archivio non verificabile",
            "status_class": "danger",
            "message": "Stato archivio non letto. Dettaglio tecnico registrato nei log server.",
            "raw_documents": 0,
            "analyses": 0,
            "published_cards": 0,
            "pending_reviews": 0,
            "approved_reviews": 0,
            "web_evidence": 0,
            "web_evidence_attachments": 0,
            "documents_with_attachments": 0,
        }
    published_cards = sum(
        _int_value(headline.get(key))
        for key in ("published_news", "published_normative", "published_jurisprudence", "published_prassi")
    )
    raw_documents = _int_value(headline.get("raw_documents"))
    analyses = _int_value(headline.get("analyses"))
    pending_reviews = _int_value(headline.get("review_pending"))
    approved_reviews = _int_value(headline.get("review_approved"))
    web_evidence = _int_value(headline.get("web_evidence"))
    web_attachments = _int_value(headline.get("web_evidence_attachments"))
    documents_with_attachments = _int_value(headline.get("documents_with_attachments"))
    if raw_documents and not web_evidence:
        status_label = "Riferimenti letti, evidenze web mancanti"
        status_class = "danger"
        message = "Il database contiene riferimenti e analisi, ma non risultano evidenze web salvate."
    elif web_evidence and not published_cards:
        status_label = "Evidenze salvate, archivio da pubblicare"
        status_class = "warning"
        message = "Sono presenti verifiche web, ma mancano schede pubblicate consultabili."
    elif published_cards:
        status_label = "Archivio consultabile"
        status_class = "success" if web_evidence else "warning"
        message = "Le query possono interrogare schede pubblicate; le evidenze web indicano quanto è stato completato."
    else:
        status_label = "Archivio vuoto"
        status_class = "secondary"
        message = "Non risultano ancora documenti letti né schede pubblicate."
    return {
        "available": True,
        "status_label": status_label,
        "status_class": status_class,
        "message": message,
        "raw_documents": raw_documents,
        "analyses": analyses,
        "published_cards": published_cards,
        "pending_reviews": pending_reviews,
        "approved_reviews": approved_reviews,
        "web_evidence": web_evidence,
        "web_evidence_attachments": web_attachments,
        "documents_with_attachments": documents_with_attachments,
    }


def leggi_pianificazioni() -> list[dict[str, Any]]:
    from pct.scheduler_notturno.finestra_diurna import classifica

    repo = _repository()
    repo.upsert_default_jobs(current_app.config)
    latest = repo.latest_runs_by_job()
    jobs = []
    for job in repo.list_jobs():
        run = latest.get(job["job_id"])
        ultimo = _surface_run(run) if run is not None else None
        jobs.append({**job, "latest_run": ultimo, "status": _job_status(job, ultimo),
                     # Fascia oraria: di giorno (08:00-20:00) partono solo i lavori ammessi (regola del 19/12/2026).
                     "fascia": classifica(job["job_id"])})
    return jobs


def leggi_esecuzioni_pianificate(
    *, job_id: str = "", limite: int, offset: int, stato_registrato: str = "",
) -> list[dict[str, Any]]:
    righe = _repository().list_recent_runs(limite, job_id=job_id, offset=offset, status=stato_registrato)
    return [_surface_run(run) for run in righe]



def leggi_modelli_pianificazioni() -> list[dict[str, Any]]:
    return [
        {
            "key": tpl.key,
            "name": tpl.name,
            "family": tpl.family,
            "description": tpl.description,
            "criteria": list(tpl.criteria),
        }
        for tpl in DELEGATED_AGENT_TEMPLATES
    ]


def build_scheduler_admin_surface() -> dict[str, Any]:
    jobs = leggi_pianificazioni()
    repo = _repository()
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for job in jobs:
        grouped[str(job.get("family") or "Altro")].append(job)
    recent_runs = leggi_esecuzioni_pianificate(limite=40, offset=0)
    return {
        "studi_esclusi_posta": _studi_esclusi_posta(),
        "totals": repo.totals(),
        # Battito dei presidi: dice in console quali stanno lavorando davvero e
        # da quale riga di registro proviene ciascuna riga mostrata.
        "presidio_heartbeat": leggi_stato_presidi(repo),
        "jobs": jobs,
        "families": [
            {"name": family, "jobs": sorted(items, key=lambda row: str(row.get("name") or ""))}
            for family, items in sorted(grouped.items(), key=lambda item: item[0])
        ],
        "recent_runs": recent_runs,
        "legal_archive": leggi_stato_archivio_legale(),
        "agent_templates": leggi_modelli_pianificazioni(),
        "template_catalog": [
            {
                "key": tpl.key,
                "name": tpl.name,
                "family": tpl.family,
                "built_in": tpl.built_in,
                "description": tpl.description,
            }
            for tpl in template_catalog(current_app.config)
        ],
        "registry_db": str(repo.db_path),
        "sequenza_notturna": leggi_sequenza_notturna(repo.db_path),
        "finestra_diurna": leggi_finestra_diurna(),
        "semaforo_motori": leggi_semaforo_motori({str(j.get("job_id")): str(j.get("name") or "") for j in jobs}),
    }


def _studi_esclusi_posta() -> list[dict[str, str]]:
    """Studi di prova che i giri automatici della posta non toccano (decisione del 19/11/2026)."""
    if not current_app.config.get("MULTI_TENANT"):
        return []
    try:
        from pct.tenant import MOTIVO_ESCLUSO_POSTA, GestioneTenant, StatoTenant, escluso_dalla_posta_automatica

        manager = GestioneTenant(registry_path=current_app.config["TENANTS_REGISTRY"])
        return [{"slug": str(studio.slug), "nome": str(studio.nome or studio.slug), "motivo": MOTIVO_ESCLUSO_POSTA}
                for studio in manager.lista()
                if studio.stato != StatoTenant.SOSPESO and escluso_dalla_posta_automatica(studio)]
    except Exception:
        return []


def leggi_stato_presidi(repo: SchedulerRegistryRepository | None = None) -> dict[str, Any]:
    from pct.scheduler_health import presidio_heartbeat

    if repo is None:
        repo = _repository()
        repo.upsert_default_jobs(current_app.config)
    return presidio_heartbeat(repo)


def leggi_semaforo_motori(nomi: dict[str, str] | None = None) -> dict[str, Any]:
    """«In corso: X; in coda: Y, Z» con i nomi italiani delle pianificazioni."""
    try:
        from pct.semaforo_motori import semaforo_predefinito

        semaforo = semaforo_predefinito()
        if semaforo is None:
            return {"testo": "Semaforo dei motori non attivo in questo ambiente."}
        if nomi is None:
            nomi = {job["job_id"]: job["name"] for job in _repository().list_jobs()}
        stato = semaforo.stato()
        in_corso = nomi.get(stato["in_corso"], stato["in_corso"])
        in_coda = [nomi.get(m, m) for m in stato["in_coda"]]
        testo = f"In corso: {in_corso or 'nessun motore'}; in coda: {', '.join(in_coda) if in_coda else 'nessuno'}."
        return {
            **stato,
            "motore_attivo": stato["in_corso"], "motori_in_coda": stato["in_coda"],
            "in_corso": in_corso, "in_coda": in_coda, "testo": testo,
        }
    except Exception as exc:
        return {"testo": f"Semaforo dei motori non leggibile: {type(exc).__name__}"}


def leggi_finestra_diurna() -> dict[str, Any]:
    """Finestra diurna dichiarata (08:00-20:00) e fascia dei lavori tecnici che non hanno una pianificazione."""
    try:
        from pct.scheduler_notturno.finestra_diurna import stato_per_console

        return stato_per_console()
    except Exception as exc:  # la console resta leggibile anche se la configurazione non lo è
        return {"errore": f"Finestra diurna non leggibile: {exc}"}


def leggi_sequenza_notturna(db_path: Any = None) -> dict[str, Any]:
    """Avanzamento della notte (fasi, passi, esiti in italiano); mai un errore per la console."""
    try:
        from pct.scheduler_notturno.console import stato_sequenza_notturna

        return stato_sequenza_notturna(db_path or _repository().db_path)
    except Exception as exc:
        return {"errore": f"Sequenza notturna non leggibile: {type(exc).__name__}"}


def stato_passo_notturno(notte: dict[str, Any], semaforo: dict[str, Any]) -> str:
    motore = notte.get("motore_prossimo")
    if motore and motore in (semaforo.get("motori_in_coda") or []):
        return "In attesa del semaforo"
    if motore and motore == semaforo.get("motore_attivo"):
        return "Turno del motore acquisito"
    if notte.get("passo_avviato_alle"):
        return "Passo avviato, esito ancora da registrare"
    return "Da avviare" if notte.get("prossimo") else ""


def save_scheduler_job_from_payload(
    job_id: str, payload: dict[str, Any], *, username: str = "", revisione_attesa: str | None = None,
) -> dict[str, Any]:
    job_key = str(job_id or "")
    wants_enabled = str(payload.get("enabled") or "").strip().lower() in {"1", "true", "on", "yes", "si"}
    if job_key.startswith("legal_source_") and wants_enabled:
        from pct.legal_update_autofetch import is_legal_update_progressive_step1_source

        source_code = job_key[len("legal_source_"):]
        if not is_legal_update_progressive_step1_source(source_code):
            # Prima il salvataggio accettava l'attivazione e il template della
            # fase 9 la riazzerava in silenzio al giro successivo: il blocco
            # esplicito spiega all'utente perché la fonte non è attivabile.
            raise SchedulerConsoleError(
                "Fonte fuori dal gruppo verde della fase 9: non attivabile dalla console. "
                "Il presidio resta sul canale ufficiale alternativo o sull'avvio manuale; "
                "entra nel ciclo automatico solo dopo il canary verde dedicato."
            )
    repo = _repository()
    repo.upsert_default_jobs(current_app.config)
    updated = repo.save_job(
        job_id,
        {
            "name": payload.get("name"),
            "description": payload.get("description"),
            "trigger_kind": payload.get("trigger_kind"),
            "hour": payload.get("hour"),
            "minute": payload.get("minute"),
            "interval_minutes": payload.get("interval_minutes"),
            "day_of_week": payload.get("day_of_week"),
            "enabled": payload.get("enabled"),
        },
        updated_by=username,
        revisione_attesa=revisione_attesa,
    )
    _apply_now(repo)
    return updated


def create_scheduler_job_from_payload(payload: dict[str, Any], *, username: str = "") -> dict[str, Any]:
    repo = _repository()
    repo.upsert_default_jobs(current_app.config)
    created = repo.create_job_from_template(
        str(payload.get("template_key") or ""),
        name=str(payload.get("name") or ""),
        trigger_kind=str(payload.get("trigger_kind") or "cron"),
        hour=str(payload.get("hour") or ""),
        minute=str(payload.get("minute") or "0"),
        interval_minutes=int(payload.get("interval_minutes") or 0),
        enabled=str(payload.get("enabled") or "").lower() in {"1", "true", "on", "yes"},
        created_by=username,
    )
    _apply_now(repo)
    return created


def request_scheduler_run(
    job_id: str, *, username: str = "", dedupe_open: bool = False, revisione_attesa: str | None = None,
) -> dict[str, Any]:
    repo = _repository()
    repo.upsert_default_jobs(current_app.config)
    request = repo.request_manual_run(
        job_id, requested_by=username, dedupe_open=dedupe_open, revisione_attesa=revisione_attesa
    )
    _apply_now(repo)
    return request


def leggi_esecuzione_pianificata(run_id: str) -> dict[str, Any] | None:
    run = _repository().leggi_esecuzione(run_id)
    return _surface_run(run) if run is not None else None


def cancel_legal_source_runs(*, username: str = "") -> dict[str, int]:
    repo = _repository()
    repo.upsert_default_jobs(current_app.config)
    return repo.cancel_open_runs(
        job_prefixes=("legal_source_",),
        job_ids=(
            "legal_updates_batch",
            "legal_updates_gazzetta",
            "legal_official_archives_daily",
            "legal_monitor_pst",
            "sync_tabelle_normative_daily",
        ),
        cancelled_by=username,
        reason="Esecuzione annullata: nessun riscontro utile dal worker entro il tempo atteso.",
    )


def _apply_now(repo: SchedulerRegistryRepository) -> None:
    scheduler = current_app.config.get("PCT_SCHEDULER")
    if scheduler is None:
        return
    apply_scheduler_registry(scheduler, current_app._get_current_object(), repo)
    dispatch_requested_manual_runs(scheduler, current_app._get_current_object(), repo)
