"""API operative per la top bar React."""

from __future__ import annotations

from functools import wraps
from typing import Any

from flask import Blueprint, current_app, g, jsonify, request

from web.services import topbar_operational as core_service
from web.services import topbar_recent as recent_service
from web.services import topbar_timer as timer_service
from web.services.react_dashboard_cache import (
    get_dashboard_payload_cached,
    invalidate_dashboard_payload_cache,
)

topbar = Blueprint("api_topbar", __name__)

# La top bar viene pollata da ogni tab aperto (notifiche 60s/30s, scadenze 120s)
# e i payload caricano interi archivi tenant: la cache breve per utente collassa
# i poll ripetuti e i tab multipli in una sola costruzione per finestra TTL.
_NOTIFICATIONS_TTL_SECONDS = 25.0
_OPERATIONAL_TTL_SECONDS = 60.0


def _topbar_cache_key(section: str, *extra: str) -> str:
    user = g.get("utente_corrente")
    parts = [
        "topbar",
        section,
        core_service._tenant_id(),  # noqa: SLF001 - chiave cache coerente col servizio
        core_service._user_id(user),  # noqa: SLF001
        *[str(item or "") for item in extra],
    ]
    return ":".join(parts)


def _notifications_cache_prefix() -> str:
    user = g.get("utente_corrente")
    return ":".join(["topbar", "notifications", core_service._tenant_id(), core_service._user_id(user)])  # noqa: SLF001


def _json_error(message: str, status: int):
    return jsonify({"ok": False, "error": message}), status


def _public_topbar_error(status: int) -> str:
    if status == 401:
        return "Autenticazione richiesta."
    if status == 403:
        return "Operazione non autorizzata."
    if status == 404:
        return "Elemento non trovato."
    if status < 500:
        return "Richiesta top bar non valida."
    return "Top bar non disponibile."


def _require_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = g.get("utente_corrente")
        if not user:
            return _json_error("Autenticazione richiesta.", 401)
        return fn(*args, **kwargs)

    return wrapper


def _json_payload() -> dict[str, Any]:
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else {}


def _query_limit(default: int = 20) -> int:
    raw = request.args.get("limit", default)
    try:
        return int(raw or default)
    except (TypeError, ValueError) as exc:
        raise core_service.TopbarApiError("Limit non valido.", 400) from exc


def _handle(fn):
    try:
        return jsonify(fn())
    except core_service.TopbarApiError as exc:
        current_app.logger.info("Errore API top bar governato: %s", exc)
        return _json_error(_public_topbar_error(exc.status_code), exc.status_code)
    except Exception:
        current_app.logger.exception("Errore API top bar")
        return _json_error("Errore operativo della top bar.", 500)


@topbar.get("/api/search/global")
@_require_auth
def api_global_search():
    user = g.get("utente_corrente")
    return _handle(
        lambda: core_service.global_search_payload(
            user,
            request.args.get("q", ""),
            _query_limit(),
        )
    )


@topbar.post("/api/dashboard/lex-colloquio")
@_require_auth
def api_studio_lex_colloquio():
    import hmac
    from flask import session
    from web.services.lex_colloquio_fonti import PERMISSIONS, allowed
    from web.services.lex_colloquio_studio import dialogue

    csrf = session.get("_csrf_token")
    supplied = request.headers.get("X-CSRF-Token", "")
    if (not csrf or not supplied.isascii() or not hmac.compare_digest(csrf, supplied)
            or request.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"):
        return _json_error("Sessione non valida.", 403)
    if not any(allowed(p) for p in PERMISSIONS):
        return _json_error("Permesso insufficiente.", 403)
    if not request.content_length or request.content_length > 8192:
        return _json_error("Dimensione della domanda non valida.", 413)
    data = _json_payload()
    question, token, opened = (data.get(key, "") for key in ("question", "context", "opened"))
    interrupted = data.get("interrupted", "")
    if not isinstance(interrupted, str) or len(interrupted) > 300:
        return _json_error("Rettifica non valida.", 400)
    if not all(isinstance(v, str) for v in (question, token, opened)) or not 0 < len(question.strip()) <= 300:
        return _json_error("Domanda non valida.", 400)
    username = str(getattr(g.utente_corrente, "username", "") or "").strip()
    tenant = str(getattr(g.get("tenant"), "slug", "") or "").strip()
    if not username or data.get("username") != username or data.get("tenant") != tenant:
        return _json_error("Sessione cambiata.", 403)
    try:
        if data.get("apertura") is True:
            # Primo turno della chiamata: la segretaria saluta secondo l'ora di Roma (web/services/lex_segretaria.py).
            from web.services.lex_segretaria import apertura

            answer = apertura()
        else:
            answer = dialogue(question, token, opened, interrupted)
    except Exception as exc:
        current_app.logger.warning("Fonte del colloquio non disponibile (%s)", type(exc).__name__)
        answer = {"text": "Non riesco a verificare la fonte in questo momento. Riprova tra poco.",
                  "context": "", "source": "Verifica non riuscita"}
    response = jsonify(ok=True, **answer)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@topbar.post("/api/dashboard/lex-audio")
@_require_auth
def api_studio_lex_audio():
    from web.services.lex_colloquio_audio import audio_response

    from web.services.lex_colloquio_fonti import PERMISSIONS, allowed

    if not any(allowed(p) for p in PERMISSIONS):
        return _json_error("Permesso insufficiente.", 403)
    return audio_response()


@topbar.get("/api/dashboard/today")
@_require_auth
def api_today():
    if request.args.get("voice") == "1":
        user = g.utente_corrente
        check = getattr(user, "ha_permesso", None)
        allowed = {
            "hearing": "agenda.leggi",
            "appointment": "agenda.leggi",
            "deadline": "scadenziario.leggi",
        }
        permissions = sorted({p for p in allowed.values() if callable(check) and check(p)})
        if not permissions:
            return _json_error("Permesso insufficiente.", 403)

        def voice_summary():
            data = core_service.today_payload(user, request.args.get("date"))
            return {
                "ok": data["ok"],
                "date": data["date"],
                "permissions": permissions,
                "username": str(getattr(user, "username", "") or "").strip(),
                "tenant": str(getattr(g.get("tenant"), "slug", "") or "").strip(),
                "items": [
                    {k: item.get(k) for k in ("type", "date", "time", "title")}
                    for item in data["items"]
                    if allowed.get(item["type"]) in permissions
                    and str(item["date"])[:10] == data["date"]
                ],
            }

        response = current_app.make_response(_handle(voice_summary))
        response.headers["Cache-Control"] = "private, no-store"
        return response

    cache_key = _topbar_cache_key("today", request.args.get("date") or "oggi")
    return _handle(
        lambda: get_dashboard_payload_cached(
            cache_key,
            lambda: core_service.today_payload(g.get("utente_corrente"), request.args.get("date")),
            ttl_seconds=_OPERATIONAL_TTL_SECONDS,
        )[0]
    )


@topbar.get("/api/notifications")
@_require_auth
def api_notifications():
    query = str(request.args.get("q") or "").strip()[:200]
    state = str(request.args.get("state") or "all")
    def _run():
        try:
            page = max(1, int(request.args.get("page") or 1))
        except (ValueError, TypeError) as exc:
            raise core_service.TopbarApiError("Pagina non valida.", 400) from exc
        # Il registro SQL è già materializzato: una lettura bounded evita
        # cache locali obsolete dopo una presa visione su un altro worker.
        return core_service.notifications_payload(g.get("utente_corrente"), page=page, state=state, query=query)
    return _handle(
        _run
    )


@topbar.patch("/api/notifications/read-all")
@_require_auth
def api_notifications_read_all():
    def _run():
        result = core_service.mark_all_notifications_read(g.get("utente_corrente"))
        invalidate_dashboard_payload_cache(_notifications_cache_prefix())
        return result

    return _handle(_run)


@topbar.patch("/api/notifications/<path:notification_id>/read")
@_require_auth
def api_notification_read(notification_id: str):
    def _run():
        result = core_service.mark_notification_read(notification_id, g.get("utente_corrente"))
        invalidate_dashboard_payload_cache(_notifications_cache_prefix())
        return result

    return _handle(_run)


@topbar.get("/api/deadlines/quick-summary")
@_require_auth
def api_quick_deadlines():
    cache_key = _topbar_cache_key("deadlines")
    return _handle(
        lambda: get_dashboard_payload_cached(
            cache_key,
            lambda: core_service.quick_deadlines_payload(g.get("utente_corrente")),
            ttl_seconds=_OPERATIONAL_TTL_SECONDS,
        )[0]
    )


@topbar.get("/api/recent")
@_require_auth
def api_recent():
    return _handle(lambda: recent_service.recent_payload(g.get("utente_corrente")))


@topbar.post("/api/recent")
@_require_auth
def api_recent_track():
    payload = _json_payload()
    return _handle(
        lambda: recent_service.track_recent_payload(
            g.get("utente_corrente"),
            str(payload.get("entityType") or payload.get("entity_type") or ""),
            str(payload.get("entityId") or payload.get("entity_id") or ""),
        )
    )


@topbar.post("/api/recent/search")
@_require_auth
def api_recent_search_track():
    payload = _json_payload()
    return _handle(
        lambda: recent_service.track_recent_search_payload(
            g.get("utente_corrente"),
            str(payload.get("query") or ""),
            payload.get("total"),
        )
    )


@topbar.get("/api/time-tracking/active")
@_require_auth
def api_time_tracking_active():
    return _handle(lambda: timer_service.active_timer_payload(g.get("utente_corrente")))


@topbar.post("/api/time-tracking/start")
@_require_auth
def api_time_tracking_start():
    return _handle(lambda: timer_service.start_timer_payload(g.get("utente_corrente"), _json_payload()))


@topbar.patch("/api/time-tracking/<timer_id>/pause")
@_require_auth
def api_time_tracking_pause(timer_id: str):
    return _handle(lambda: timer_service.pause_timer_payload(g.get("utente_corrente"), timer_id))


@topbar.patch("/api/time-tracking/<timer_id>/resume")
@_require_auth
def api_time_tracking_resume(timer_id: str):
    return _handle(lambda: timer_service.resume_timer_payload(g.get("utente_corrente"), timer_id))


@topbar.patch("/api/time-tracking/<timer_id>/stop")
@_require_auth
def api_time_tracking_stop(timer_id: str):
    return _handle(lambda: timer_service.stop_timer_payload(g.get("utente_corrente"), timer_id, _json_payload()))


@topbar.patch("/api/time-tracking/<timer_id>")
@_require_auth
def api_time_tracking_update(timer_id: str):
    return _handle(lambda: timer_service.update_timer_payload(g.get("utente_corrente"), timer_id, _json_payload()))


@topbar.get("/api/time-tracking/links")
@_require_auth
def api_time_tracking_links():
    args = request.args
    return _handle(lambda: timer_service.search_links_payload(
        str(args.get("q") or "")[:80], str(args.get("caseId") or "")[:120], str(args.get("clientId") or "")[:120]))
