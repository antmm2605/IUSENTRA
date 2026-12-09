"""Adapter HTTP dello snapshot PEC: permessi nativi prima del database e dei byte."""
from __future__ import annotations

import io
from functools import wraps
from pathlib import Path

from flask import current_app, g, jsonify, make_response, request, send_file

from pct.pec_notification_presidio.local_send_contract import SnapshotBusy, SnapshotError, SnapshotNotFound, text
from pct.pec_notification_presidio.local_send_schema import SnapshotSchemaNotPrepared
from pct.pec_notification_presidio.local_send_snapshots import LocalSendSnapshotRepository
from web.services.local_pec_snapshot_runtime import (
    case_sent_originals_page, confirm_local_pec_snapshot, prepare_local_pec_snapshot,
    read_case_sent_original,
)



def _private_response(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        response = make_response(function(*args, **kwargs))
        response.headers["Cache-Control"] = "private, no-store"
        return response
    return wrapped


def _case_id(payload):
    values = {text(payload.get(key)) for key in (
        "fascicoloId", "fascicolo_id", "practiceId", "practice_id", "id_fascicolo")
        if text(payload.get(key))}
    if len(values) != 1:
        raise SnapshotError("Indicare un solo fascicolo per il piano PEC.")
    return values.pop()


def _actor():
    user = g.get("utente_corrente")
    value = text(getattr(user, "id", "") or getattr(user, "username", ""))
    if not value:
        raise PermissionError("Utente corrente non disponibile.")
    return value


def _allowed(api, fascicolo_id):
    from lex.fascicolo_accesso import fascicolo_accessibile
    user = g.get("utente_corrente")
    if user is None or not callable(getattr(user, "ha_permesso", None)):
        return False
    if not user.ha_permesso("fascicoli.leggi"):
        return False
    return bool(fascicolo_accessibile(fascicolo_id, carica=api["get_fascicoli"]().get))


def _check_access(api, fascicolo_id):
    if not _allowed(api, fascicolo_id):
        raise PermissionError("Fascicolo non accessibile con il profilo corrente.")


def _repository(api, *, read_only):
    from pct.pec_notification_presidio.repository import NotificationPresidioRepository
    from web.services.tenant_isolation_runtime import assert_tenant_data_path

    paths = api["_notifiche_runtime_paths_for_presidio"]()
    _, tenant = api["_notifiche_tenant_ids_for_presidio"]()
    path = Path(str(paths.get("PEC_AUDIT_DB") or api["_pec_audit_db_path_for_request"]()))
    if current_app.config.get("MULTI_TENANT") or getattr(g, "multi_tenant_enabled", False):
        path = Path(assert_tenant_data_path(str(path), key="PEC_AUDIT_DB"))
    # Il verticale PEC resta quello nativo, anche quando il database core è PostgreSQL.
    probe = NotificationPresidioRepository(path, tenant_id=tenant, read_only=True)
    try:
        with LocalSendSnapshotRepository(probe).connection():
            pass
    except Exception:
        probe.close()
        raise
    if read_only:
        return probe
    probe.close()
    return NotificationPresidioRepository(path, tenant_id=tenant)


def _error(exc):
    if isinstance(exc, PermissionError):
        status, code = 403, "snapshot_access_denied"
    elif isinstance(exc, SnapshotBusy):
        status, code = 409, "snapshot_confirmation_in_progress"
    elif isinstance(exc, SnapshotNotFound):
        status, code = 404, "snapshot_not_found"
    elif isinstance(exc, SnapshotError):
        status, code = 400, "snapshot_evidence_required"
    elif isinstance(exc, SnapshotSchemaNotPrepared):
        status, code = 503, "snapshot_schema_not_prepared"
    else:
        current_app.logger.error("Registrazione snapshot PEC non disponibile: %s", type(exc).__name__)
        status, code = 503, "snapshot_publication_pending"
    message = (str(exc) if status in (400, 403, 404, 409) else
               "Registrazione degli originali notificati non disponibile. Riprovare soltanto la conferma.")
    return jsonify({"ok": False, "code": code, "message": message,
                    "blockers": [message], "warnings": [], "retryConfirmationOnly": True}), status


@_private_response
def prepare_response(api):
    payload, error = api["_json_payload_or_error"]()
    if error is not None:
        return error
    repository = None
    try:
        actor = _actor()
        fascicolo_id = _case_id(payload)
        _check_access(api, fascicolo_id)
        repository = _repository(api, read_only=False)
        context = api["_notifiche_prepare_local_pec_context"](
            {**payload, "fascicolo_id": fascicolo_id}, include_content=True)
        if text(context.get("fascicoloId")) != fascicolo_id:
            raise SnapshotError("Il piano preparato appartiene a un altro fascicolo.")
        context = prepare_local_pec_snapshot(repository, context=context, actor_id=actor)
        result = context["resultPayload"]
        api["_audit_event"]("notifiche_legali.invio_pec_locale.preparato", "notifica_legale",
                            result.get("notificationId") or "",
                            "Piano PEC e originali immutabili preparati per l'invio locale.")
        return jsonify(result), 200
    except api["_NotificheLocalPecError"] as exc:
        return api["_notifiche_error_response"](exc)
    except Exception as exc:
        return _error(exc)
    finally:
        if repository is not None:
            repository.close()


@_private_response
def confirmation_response(api):
    payload, error = api["_json_payload_or_error"]()
    if error is not None:
        return error
    repository = None
    try:
        actor = _actor()
        fascicolo_id = _case_id(payload)
        _check_access(api, fascicolo_id)
        repository = _repository(api, read_only=False)
        outcome = confirm_local_pec_snapshot(
            repository, actor_id=actor, fascicolo_id=fascicolo_id,
            plan_id=text(payload.get("snapshotPlanId")),
            plan_sha256=text(payload.get("snapshotPlanSha256")),
            notification_id=text(payload.get("notificationId")), results=payload.get("results"),
            register=api["_notifiche_create_presidio_from_confirmation"])
        registration, sent = outcome["registration"], outcome["sent"]
        notification_id = outcome["context"]["snapshotManifest"]["notificationId"]
        publication = registration.get("publication") or {}
        manifest = outcome["context"]["snapshotManifest"]
        expected = sum(len(m["recipientPecs"]) for m in manifest["messages"])
        accepted = sum(len(row["acceptedRecipientPecs"]) for row in sent)
        partial = accepted < expected
        warnings = []
        if partial:
            warnings.append("Acquisiti soltanto i destinatari accettati dal provider. Verificare separatamente gli altri.")
        if outcome["publicationPending"]:
            warnings.append("Invio acquisito; aggiornamento dei pannelli ancora da completare. Riprovare soltanto la conferma.")
        if outcome["newlyRecorded"]:
            api["_audit_event"]("notifiche_legali.invio_pec_locale.confermato", "notifica_legale",
                notification_id, f"Acquisite {len(sent)} osservazioni SMTP locali per {accepted} destinatari.")
        if not outcome["replayed"]:
            api["_sync_event"]("update", "notifiche_legali", notification_id)
        label = "destinatario" if accepted == 1 else "destinatari"
        message = (f"Acquisito l'invio locale a {accepted} {label} con gli originali immutabili. "
                   "Le ricevute PEC di accettazione e consegna restano distinte dall'osservazione SMTP.")
        return jsonify({
            "ok": True, "message": message, "blockers": [], "warnings": warnings,
            "notificationId": notification_id, "presidioId": registration.get("presidioId"),
            "status": registration.get("status"), "sent": sent, "publication": publication,
            "partial": partial, "replayed": outcome["replayed"],
            "publicationPending": outcome["publicationPending"],
            "retryConfirmationOnly": outcome["publicationPending"],
            "snapshotPlanId": payload.get("snapshotPlanId"),
            "snapshotPlanSha256": payload.get("snapshotPlanSha256"),
            "outputPlan": {"deliveryPlan": {**outcome["context"]["deliveryPlan"],
                "confirmedMessageIds": [row["messageId"] for row in sent],
                "presidioId": registration.get("presidioId"), "presidioStatus": registration.get("status")},
                "presidio": registration},
        }), 200
    except api["_NotificheLocalPecError"] as exc:
        return api["_notifiche_error_response"](exc)
    except Exception as exc:
        return _error(exc)
    finally:
        if repository is not None:
            repository.close()


def _originals_page(api, fascicolo_id, *, limit=25, offset=0):
    _actor()
    _check_access(api, fascicolo_id)
    repository = _repository(api, read_only=True)
    try:
        return case_sent_originals_page(repository, fascicolo_id=fascicolo_id,
            authorize=lambda fid: _allowed(api, fid), limit=limit, offset=offset)
    finally:
        repository.close()


def lista_originali_fascicolo(fascicolo_id, *, limit=25, offset=0):
    """DTO per UI e Lex: guard nativo, sole SELECT e nessun byte documentale."""
    from web.blueprints import api_v1_react
    return _originals_page(vars(api_v1_react), text(fascicolo_id), limit=limit, offset=offset)


@_private_response
def originals_response(api):
    try:
        fascicolo_id = _case_id(request.args)
        try:
            limit, offset = int(request.args.get("limit", 25)), int(request.args.get("offset", 0))
        except (TypeError, ValueError) as exc:
            raise SnapshotError("Pagina degli originali notificati non valida.") from exc
        page = _originals_page(api, fascicolo_id, limit=limit, offset=offset)
        return jsonify({"ok": True, "fascicoloId": fascicolo_id, **page}), 200
    except Exception as exc:
        return _error(exc)

@_private_response
def original_response(api, plan_id, attachment_id):
    repository = None
    try:
        _actor()
        fascicolo_id = _case_id(request.args)
        _check_access(api, fascicolo_id)
        repository = _repository(api, read_only=True)
        document = read_case_sent_original(repository, fascicolo_id=fascicolo_id,
            plan_id=plan_id, attachment_id=attachment_id, authorize=lambda fid: _allowed(api, fid))
        response = send_file(io.BytesIO(document["content"]), as_attachment=True,
            download_name=document["filename"], mimetype=document["mime_type"], conditional=True,
            etag=document["sha256"], max_age=0)
        response.headers["Cache-Control"] = "private, no-store"
        return response
    except Exception as exc:
        return _error(exc)
    finally:
        if repository is not None:
            repository.close()
