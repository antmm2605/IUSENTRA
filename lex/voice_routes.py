"""Optional IUSENTRA voice gateway. Only for explicit, synthetic UAT configuration."""
from collections import OrderedDict
from dataclasses import dataclass
import base64
import hmac
import re
from pathlib import Path
import secrets
from threading import BoundedSemaphore, Lock
from time import monotonic

from flask import abort, jsonify, request, send_from_directory, session

from .fascicolo_accesso import fascicolo_accessibile
from .voice_audio_pilot import audio_to_lex, PilotUnavailable, Superseded
from .voice_consultazione import _scope

_TOKEN = re.compile(r"[A-Za-z0-9_-]{30,48}")
_KEY = re.compile(r"[A-Za-z0-9_-]{1,120}")
_SEQ = re.compile(r"[1-9][0-9]{0,8}")


@dataclass
class _View:
    owner: tuple[str, str, str]
    case: str
    notice: str
    expires: float
    sequence: int = 0


def voice_pilot_participant(app):
    """Return the single enrolled actor and demo case, or None."""
    if not app.extensions.get("lex_voice_private_uat"):
        return None
    user, tenant = _scope()
    if user is None:
        return None
    grants = app.config.get("LEX_VOICE_DEMO_CASES")
    if grants is None and not app.config.get("LEX_VOICE_REQUIRE_DEMO_CASES"):
        return user, tenant, None   # isolated legacy fixture only
    selected = grants.get((tenant, str(user.id))) if isinstance(grants, dict) else None
    if not isinstance(selected, str) or not _KEY.fullmatch(selected):
        return None
    return user, tenant, selected


def register_voice_pilot_routes(app, *, worker=None):
    """Treat missing configuration as off; do not allow a production toggle.

    The isolated bootstrap injects a private audio worker and synthetic tenants.
    This in-memory preview requires one Flask worker and is not a multiworker rollout.
    """
    if (app.config.get("LEX_VOICE_READONLY_PILOT") is not True
            or app.config.get("LEX_VOICE_PRIVATE_UAT") is not True
            or app.config.get("LEX_VOICE_UAT_WORKERS") != 1
            or worker is None):
        return False

    app.extensions['lex_voice_private_uat'] = True
    views = OrderedDict()
    lock = Lock()
    slots = BoundedSemaphore(2)

    def participant():
        granted = voice_pilot_participant(app)
        if granted is None:
            abort(404)
        return granted

    def authorize():
        user, tenant, allowed_case = participant()
        supplied = request.headers.get("X-CSRF-Token", "")
        expected = session.get("_csrf_token")
        if (not isinstance(expected, str) or not expected or not supplied.isascii()
                or not hmac.compare_digest(supplied.encode(), expected.encode())
                or request.headers.get("Origin") != request.host_url.rstrip("/")):
            abort(403)
        return (tenant, str(user.id), expected), allowed_case

    def safe(data, status=200):
        return jsonify(data), status, {"Cache-Control":"no-store", "X-Content-Type-Options":"nosniff"}

    @app.get("/api/assistente/voce/stato")
    def lex_voice_pilot_status():
        _, _, allowed_case = participant()
        if allowed_case is not None and request.args.get("case") != allowed_case:
            abort(404)
        return safe({"available":True})

    @app.get("/api/assistente/voce/assets/<name>")
    def lex_voice_pilot_asset(name):
        participant()
        if name not in {"turns.mjs", "worklet.mjs"}:
            abort(404)
        root = Path(__file__).resolve().parents[1] / "experiments" / "lex_voice"
        response = send_from_directory(root, name, mimetype="text/javascript", max_age=0)
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.post("/api/assistente/voce/vista")
    def lex_voice_pilot_view():
        owner, allowed_case = authorize()
        if request.content_length is None or request.content_length > 2048:
            abort(413)
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            abort(400)
        case, notice = body.get("case", ""), body.get("notice", "")
        if (not isinstance(case, str) or not _KEY.fullmatch(case)
                or allowed_case is not None and case != allowed_case):
            abort(404)
        if not isinstance(notice, str) or (notice and not _KEY.fullmatch(notice)):
            abort(400)
        previous = request.headers.get("X-Lex-View", "")
        with lock:
            if previous in views and views[previous].owner == owner:
                del views[previous]
        from web.helpers import get_fascicoli
        if not fascicolo_accessibile(case, carica=lambda candidate:get_fascicoli().get(candidate)):
            abort(404)
        # Select a PEC automatically only when the authorized case has one
        # and only one suitable dispatch; otherwise ask instead of guessing.
        if not notice:
            user, tenant = _scope()
            if user is not None and user.ha_permesso("messaggi.leggi"):
                try:
                    from web.services.notification_presidia_runtime import build_notification_presidio_repository

                    repo = build_notification_presidio_repository(read_only=True)
                    if repo.tenant_id == tenant:
                        page = repo.list_presidia(fascicolo_id=case, channel="pec", limit=2)
                        items = page.items
                        if len(items) == 1 and not page.next_cursor and _KEY.fullmatch(items[0].id):
                            notice = items[0].id
                except (AttributeError, ImportError, OSError, RuntimeError, TypeError):
                    pass
        with lock:
            token = secrets.token_urlsafe(27)
            views[token] = _View(owner, case, notice, monotonic() + 900)
            while len(views) > 128:
                views.popitem(last=False)
        return safe({"view":token}, 201)

    def identify(authorization):
        owner, allowed_case = authorization
        token = request.headers.get("X-Lex-View", "")
        sequence = request.headers.get("X-Voice-Seq", "")
        if not _TOKEN.fullmatch(token) or not _SEQ.fullmatch(sequence):
            abort(404)
        with lock:
            view = views.get(token)
            if (view is None or view.owner != owner or view.expires <= monotonic()
                    or allowed_case is not None and view.case != allowed_case):
                abort(404)
            return token, view, int(sequence)

    @app.post("/api/assistente/voce/annulla")
    def lex_voice_pilot_cancel():
        token, view, number = identify(authorize())
        with lock:
            if views.get(token) is not view:
                abort(404)
            view.sequence = max(view.sequence, number)
        return "", 204, {"Cache-Control":"no-store"}

    @app.post("/api/assistente/voce/turno")
    def lex_voice_pilot_turn():
        token, view, number = identify(authorize())
        if (request.mimetype != "audio/wav" or request.content_length is None
                or not 44 < request.content_length <= 1_800_000):
            abort(415)
        if not slots.acquire(blocking=False):
            return safe({"error":"temporaneamente_non_disponibile"}, 503)
        try:
            with lock:
                if views.get(token) is not view or number < view.sequence:
                    abort(409)
                view.sequence = number

            def current():
                with lock:
                    return (views.get(token) is view and view.sequence == number
                            and view.expires > monotonic())

            try:
                reply = audio_to_lex(wav=request.get_data(cache=False), worker=worker,
                                     selection=lambda:(view.case, view.notice), current=current)
            except Superseded:
                abort(409)
            except PilotUnavailable:
                abort(404)
            except Exception:
                # Do not log request content or utterances from the audio engine.
                return safe({"error":"temporaneamente_non_disponibile"}, 503)
            if not current():
                abort(409)
            return safe({"text":reply.answer.text, "answer_status":reply.answer.status,
                         "audio":base64.b64encode(reply.wave).decode("ascii"),
                         "server_ms":reply.elapsed_ms["total"]})
        finally:
            slots.release()

    return True
