"""Private Chromium acceptance with signed synthetic Flask session and offline speech.

No registration in IUSENTRA, public listener, real credential or data mount.
"""
from __future__ import annotations

import base64
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from threading import Lock, Thread

from flask import abort, g, jsonify, request, Response, session
from types import SimpleNamespace
from werkzeug.serving import make_server, WSGIRequestHandler

from audio_ipc import AudioClient, AudioServer, AudioWorkerError
from lex.voice_audio_pilot import audio_to_lex, PilotUnavailable, Superseded
from server import Speech

HERE = Path(__file__).parent
FILES = {"client.mjs", "turns.mjs", "worklet.mjs"}
VIEWS = {"a": ("A17", "n-good"), "b": ("B24", ""), "empty": ("MISSING", "")}


class Silent(WSGIRequestHandler):
    def log(self, *args):
        pass


def private_routes(app, worker, fixture):
    app.secret_key = secrets.token_bytes(32)
    app.config.update(MAX_CONTENT_LENGTH=1_800_000, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict")
    state = {"view": "a", "seq": 0}
    lock = Lock()
    view_nonce = secrets.token_urlsafe(24)

    @app.before_request
    def load_private_user():
        if request.remote_addr != "127.0.0.1" or session.get("viewer") != view_nonce:
            abort(403)
        if request.method == "POST" and request.headers.get("Origin") != request.host_url.rstrip("/"):
            abort(403)
        g.tenant = SimpleNamespace(slug="demo-a")
        g.utente_corrente = SimpleNamespace(id="u1", ha_permesso=fixture.permissions.__contains__)

    @app.after_request
    def safe_headers(response):
        response.headers.update({
            "Cache-Control":"no-store", "X-Content-Type-Options":"nosniff",
            "Content-Security-Policy":"default-src 'none'; script-src 'self'; connect-src 'self'; media-src blob:; frame-ancestors 'none'",
            "Permissions-Policy":"microphone=(self)",
        })
        return response

    @app.get("/")
    def page():
        html = (HERE / "index.html").read_text()
        with lock:
            selected = state["view"]
        options = "".join(
            f'<option value="{value}"{" selected" if value == selected else ""}>{name}</option>'
            for value, name in (("a", "Fascicolo Alfa"), ("b", "Riferimento non consultabile"),
                                ("empty", "Riferimento inesistente"))
        )
        view = f'<label for="voice-view">Fascicolo di prova</label><select id="voice-view" disabled>{options}</select>'
        html = html.replace('<p id="status"', view + '<p id="status"')
        html = html.replace('Quando ho l’udienza del fascicolo Alfa diciassette?', 'Quando ho la prossima udienza?')
        return Response(html, content_type="text/html; charset=utf-8")

    @app.get("/<filename>")
    def scripts(filename):
        if filename not in FILES:
            abort(404)
        return Response((HERE / filename).read_bytes(), content_type="text/javascript; charset=utf-8")

    def wanted_seq():
        value = request.headers.get("X-Voice-Seq", "")
        if not value.isascii() or not value.isdecimal() or not 1 <= len(value) <= 8:
            abort(400)
        return int(value)

    @app.post("/api/view")
    def change_view():
        seq = wanted_seq()
        body = request.get_json()
        value = body.get("view") if isinstance(body, dict) else None
        if not isinstance(value, str) or value not in VIEWS:
            abort(400)
        with lock:
            if seq < state["seq"]:
                abort(409)
            state.update(view=value, seq=seq)
        return "", 204

    @app.post("/api/cancel")
    def cancel():
        seq = wanted_seq()
        with lock:
            state["seq"] = max(seq, state["seq"])
        return "", 204

    @app.post("/api/turn")
    def turn():
        seq = wanted_seq()
        if request.mimetype != "audio/wav":
            abort(415)
        with lock:
            if seq < state["seq"]:
                abort(409)
            state["seq"] = seq
            initial = state["view"]

        def selection():
            with lock:
                return VIEWS[state["view"]]

        def current():
            with lock:
                return seq == state["seq"] and state["view"] == initial

        try:
            reply = audio_to_lex(wav=request.get_data(), worker=worker,
                                 selection=selection, current=current)
        except Superseded:
            abort(409)
        except PilotUnavailable:
            abort(403)
        except AudioWorkerError:
            abort(503)
        return jsonify(text=reply.answer.text, audio=base64.b64encode(reply.wave).decode("ascii"),
                       server_ms=reply.elapsed_ms["total"])

    return app.session_interface.get_signing_serializer(app).dumps({"viewer":view_nonce})

VIRTUAL_MIC = """
(() => {
  let context, destination, input;
  window.pilotAnswers = [];
  document.addEventListener('DOMContentLoaded', () => {
    const answer = document.querySelector('#answer'), status = document.querySelector('#status');
    if (!answer || !status) return;
    new MutationObserver(() => {
      if (answer.textContent) window.pilotAnswers.push(answer.textContent);
    }).observe(answer, {childList:true});
    new MutationObserver(() => {
      if (status.textContent === 'Ti ascolto…' && window.pilotMicStart !== undefined) {
        window.pilotWaitStop = Math.round(performance.now()-window.pilotMicStart);
      }
    }).observe(status, {childList:true});
  });
  navigator.mediaDevices.getUserMedia = async () => {
    context = new AudioContext({sampleRate:16000});
    await context.resume();
    destination = context.createMediaStreamDestination();
    return destination.stream;
  };
  window.supplyMicrophoneAudio = async b64 => {
    const bytes = Uint8Array.from(atob(b64), x => x.charCodeAt(0));
    const buffer = await context.decodeAudioData(bytes.buffer);
    input = context.createBufferSource();
    input.buffer = buffer;
    input.connect(destination);
    window.pilotMicStart = performance.now();
    window.pilotWaitStop = undefined;
    input.start();
  };
})();
"""


def walk_browser(origin, cookie, waves):
    from playwright.sync_api import sync_playwright, expect
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium",
            args=["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = browser.new_context()
        assert ctx.request.get(origin + "/").status == 403
        ctx.add_cookies([{"name":"session", "url":origin, "value":cookie, "httpOnly":True, "sameSite":"Strict"}])
        ctx.add_init_script(VIRTUAL_MIC)
        page = ctx.new_page()
        page.goto(origin)
        page.get_by_role("button", name="Inizia colloquio").click()
        status, answer = page.locator("#status"), page.locator("#answer")
        expect(status).to_have_text("Ti ascolto…")
        def speak(name):
            page.evaluate("q => window.supplyMicrophoneAudio(q)", waves[name])
        speak("hearing")
        expect(status).to_contain_text("Lex sta parlando", timeout=25000)
        expect(answer).to_contain_text("alle 10:30")
        print("hearing:", page.locator("#metrics").text_content(), flush=True)

        # No control interaction here: speech alone must stop the reply.
        speak("correction")
        expect(status).to_have_text("Ti ascolto…", timeout=1300)
        stopped = page.evaluate("window.pilotWaitStop")
        assert 0 < stopped < 800, stopped
        expect(answer).to_contain_text("Non posso confermare", timeout=25000)
        print(f"virtual barge-in: {stopped} ms; correction:", page.locator("#metrics").text_content(), flush=True)
        expect(status).to_have_text("Ti ascolto…", timeout=25000)

        # Switch during a pending turn, not after its text/audio already arrived.
        page.evaluate("window.pilotAnswers.length = 0")
        with page.expect_request(lambda r:r.url.endswith("/api/turn"), timeout=12000):
            speak("hearing")
        page.locator("#voice-view").select_option("b")
        expect(status).to_have_text("Ti ascolto…")
        expect(answer).to_have_text("")
        speak("hearing")
        expect(answer).to_have_text("Non trovo un fascicolo consultabile con questo riferimento.", timeout=25000)
        denied = answer.inner_text()
        assert all("10:30" not in text for text in page.evaluate("window.pilotAnswers"))

        page.locator("#voice-view").select_option("empty")
        expect(status).to_have_text("Ti ascolto…")
        speak("hearing")
        expect(answer).to_have_text(denied, timeout=25000)
        print("signed session; forbidden and missing references indistinguishable; old answer not played", flush=True)
        page.get_by_role("button", name="Termina colloquio").click()
        expect(status).to_have_text("Microfono spento")
        browser.close()


def main():
    from test_voice_consultazione import VoiceConsultazioneTests

    fixture = VoiceConsultazioneTests()
    fixture.setUp()
    try:
        speech = Speech()
        waves = {
            k:base64.b64encode(speech.synth(v, fixture=True)).decode("ascii")
            for k, v in (("hearing", "Quando ho la prossima udienza?"),
                         ("correction", "No, aspetti. Per la PEC, è stata consegnata?"))
        }
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "audio.sock"
            with AudioServer(path, speech) as daemon:
                audio_thread = Thread(target=daemon.serve_forever)
                audio_thread.start()
                try:
                    cookie = private_routes(fixture.app, AudioClient(path), fixture)
                    web = make_server("127.0.0.1", 0, fixture.app, threaded=True, request_handler=Silent)
                    web_thread = Thread(target=web.serve_forever)
                    web_thread.start()
                    try:
                        walk_browser(f"http://127.0.0.1:{web.server_port}", cookie, waves)
                    finally:
                        web.shutdown()
                        web.server_close()
                        web_thread.join(3)
                finally:
                    daemon.shutdown()
                    audio_thread.join(3)
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    main()
