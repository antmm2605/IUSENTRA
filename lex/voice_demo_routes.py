"""Native, opt-in route group for the fictional Lex voice trial only."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
from threading import BoundedSemaphore

from flask import Blueprint, abort, current_app, jsonify, request, send_from_directory, session

from .voice_demo_identity import authenticated_demo_owner
from .voice_demo_host import ENROLLMENT_FILE, WORKER_SOCKET, private_socket_ready, read_enrollment
from .voice_demo_release import DEMO_CASE, load_demo_grant
from .voice_demo_turn import DemoTurnUnavailable, MAX_WAV_BYTES, run_demo_turn

_PREFIX = "/api/assistente/voce-demo"
_ASSETS = Path(__file__).resolve().parents[1] / "experiments" / "lex_voice"
_SOCKET = Path("/run/iusentra-lex-voice/speech.sock")
_TOKEN = re.compile(r"[A-Za-z0-9_-]{36}")
_SEQ = re.compile(r"[1-9][0-9]{0,8}")
# The state contains one opaque view per enrolled browser session, not account IDs.
# An interrupt announces its upcoming sequence; the matching turn can claim it once.
_OPEN = """
redis.call('HSET', KEYS[1], 'v', ARGV[1], 'n', '0', 'c', '0')
redis.call('EXPIRE', KEYS[1], 900)
return 1
"""
_CHANGE = """
if redis.call('HGET', KEYS[1], 'v') ~= ARGV[1] then return 0 end
local incoming = tonumber(ARGV[2])
local current = tonumber(redis.call('HGET', KEYS[1], 'n'))
if not current then return 0 end
if ARGV[3] == 'check' then
    if current == incoming and redis.call('HGET', KEYS[1], 'c') == '1' then return 1 end
    return 0
end
if incoming < current then return 0 end
if incoming > current then
    redis.call('HSET', KEYS[1], 'n', ARGV[2], 'c', '0')
end
if ARGV[3] == 'claim' then
    if redis.call('HGET', KEYS[1], 'c') == '1' then return 0 end
    redis.call('HSET', KEYS[1], 'c', '1')
end
return 1
"""


def register_voice_demo_from_env(app):
    """Opt in via explicit release configuration; default runtime does nothing."""
    if (app.testing or app.config.get("PCT_SCHEDULER_WORKER")
            or os.getenv("IUSENTRA_LEX_PRIVATE_DEMO") != "1" or os.geteuid() <= 0):
        return False
    runtime_uid = os.geteuid()
    transport = os.getenv("IUSENTRA_LEX_PRIVATE_DEMO_TRANSPORT", "overlay")
    if transport not in {"overlay", "portainer-bind"}:
        return False
    managed = transport == "portainer-bind"
    socket_path = WORKER_SOCKET if managed else _SOCKET
    deferred = managed and os.getenv("IUSENTRA_LEX_PRIVATE_DEMO_DEFERRED") == "1"

    def decode_grant(raw):
        try:
            if not raw or len(raw) > 1024:
                return None
            return load_demo_grant(enabled=True, entry=json.loads(raw))
        except ValueError:
            return None

    def managed_grant():
        return decode_grant(read_enrollment(ENROLLMENT_FILE, runtime_uid))

    grant_json = "" if deferred else (read_enrollment(ENROLLMENT_FILE, runtime_uid)
                 if managed else os.getenv("IUSENTRA_LEX_PRIVATE_DEMO_GRANT", ""))
    grant = decode_grant(grant_json)
    redis_url = app.config.get("REDIS_URL")
    if (grant is None and not deferred) or not redis_url:
        return False
    try:
        from redis import Redis
        from experiments.lex_voice.audio_ipc import AudioClient
        from .voice_demo_classifier import classify_voice_intent

        store = Redis.from_url(redis_url, socket_connect_timeout=0.5, socket_timeout=0.5)
    except (ImportError, ValueError, TypeError):
        return False

    return register_voice_demo(
        app, grant=grant, store=store,
        worker=AudioClient(socket_path), classify=classify_voice_intent,
        expected_origin="https://app.iusentra.it",
        worker_ready=lambda: private_socket_ready(socket_path, runtime_uid),
        grant_current=lambda: deferred or not managed or read_enrollment(ENROLLMENT_FILE, runtime_uid) == grant_json,
        grant_provider=managed_grant if deferred else None,
    )


def register_voice_demo(app, *, grant, store, worker, classify, expected_origin, worker_ready,
                        grant_current=lambda: True, grant_provider=None):
    """Register only after explicit enrollment; isolated tests inject local dependencies."""
    if (grant is None and grant_provider is None) or not expected_origin.startswith("https://"):
        return False
    demo = Blueprint("lex_voice_demo", __name__, url_prefix=_PREFIX)
    slots = BoundedSemaphore(1)

    def current_access(required=None):
        if request.host_url.rstrip("/") != expected_origin or not grant_current():
            return None
        active = grant if grant_provider is None else grant_provider()
        if active is None or (required is not None and active != required):
            return None
        owner = authenticated_demo_owner(active)
        return (owner, active) if owner else None

    def admitted():
        identity = current_access()
        if identity is None:
            abort(404)
        return identity

    def authorize():
        (tenant, user_id), active = admitted()
        supplied = request.headers.get("X-CSRF-Token", "")
        csrf = session.get("_csrf_token")
        if (request.headers.get("Origin") != expected_origin or not isinstance(csrf, str)
                or not 16 <= len(csrf) <= 256 or not csrf.isascii() or not supplied.isascii()
                or not hmac.compare_digest(csrf, supplied)):
            abort(403)
        components = [tenant, user_id, csrf]
        if grant_provider is not None:
            components += [active.starts_at.isoformat(), active.expires_at.isoformat()]
        raw = json.dumps(components, separators=(",", ":")).encode()
        return "iusentra:lex:private-demo:v1:" + hashlib.sha256(raw).hexdigest(), active

    @demo.after_request
    def no_cache(response):
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def transition(key, token, number, action):
        try:
            return bool(store.eval(_CHANGE, 1, key, token, str(number), action))
        except Exception:
            return False

    def view_request():
        key, active = authorize()
        token, seq = request.headers.get("X-Lex-View", ""), request.headers.get("X-Voice-Seq", "")
        if not _TOKEN.fullmatch(token) or not _SEQ.fullmatch(seq):
            abort(404)
        return (key, token, int(seq)), active

    @demo.get("/stato")
    def status():
        admitted()
        if request.args.get("case") != DEMO_CASE:
            abort(404)
        try:
            ready = worker_ready() and store.ping()
        except Exception:
            ready = False
        return jsonify(available=bool(ready))

    @demo.get("/assets/<name>")
    def assets(name):
        admitted()
        if name not in {"worklet.mjs", "turns.mjs"}:
            abort(404)
        return send_from_directory(_ASSETS, name, mimetype="text/javascript", conditional=False)

    @demo.post("/vista")
    def open_view():
        key, _active = authorize()
        if request.content_length is None or not 0 < request.content_length <= 256:
            abort(413)
        if request.get_json(silent=True) != {"case": DEMO_CASE}:
            abort(404)
        token = secrets.token_urlsafe(27)
        try:
            opened = worker_ready() and store.eval(_OPEN, 1, key, token)
        except Exception:
            opened = False
        if not opened:
            abort(503)
        return jsonify(view=token), 201

    @demo.post("/annulla")
    def cancel():
        view, _active = view_request()
        if not transition(*view, "cancel"):
            abort(404)
        return "", 204

    @demo.post("/turno")
    def turn():
        view, active = view_request()
        if (request.mimetype != "audio/wav" or request.content_length is None
                or not 44 < request.content_length <= MAX_WAV_BYTES):
            abort(415)
        if not slots.acquire(blocking=False):
            abort(503)
        try:
            if not transition(*view, "claim"):
                abort(409)

            def still_current():
                return current_access(required=active) is not None and transition(*view, "check")

            try:
                text, wav = run_demo_turn(
                    request.get_data(cache=False), fixture=DEMO_CASE, worker=worker,
                    classify=classify, still_current=still_current,
                )
            except DemoTurnUnavailable:
                abort(503)
            return jsonify(text=text, audio=base64.b64encode(wav).decode("ascii"))
        finally:
            slots.release()

    app.register_blueprint(demo)
    app.extensions["lex_voice_demo"] = current_access
    return True


def active_demo_case():
    entry = current_app.extensions.get("lex_voice_demo")
    if not callable(entry):
        return ""
    return DEMO_CASE if entry() is not None else ""
