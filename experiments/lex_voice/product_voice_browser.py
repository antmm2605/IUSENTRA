"""Private acceptance of the actual React component and IUSENTRA gateway."""
from __future__ import annotations

import base64
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace

from flask import abort, g, Response, session, send_file
from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server

from audio_ipc import AudioClient, AudioServer
from lex.voice_routes import register_voice_pilot_routes
from preview_browser import Silent
from server import Speech

MIC = """
(() => {
  let context, destination;
  navigator.mediaDevices.getUserMedia = async () => {
    context = new AudioContext({sampleRate:16000});
    await context.resume();
    destination = context.createMediaStreamDestination();
    return destination.stream;
  };
  window.uatMicTrackStates = () => destination?.stream.getAudioTracks().map(t => t.readyState) ?? [];
  window.hideSyntheticDocument = () => {
    Object.defineProperty(document, 'visibilityState', { configurable:true, value:'hidden' });
    document.dispatchEvent(new Event('visibilitychange'));
    delete document.visibilityState;
  };
  window.supplyMicrophoneAudio = async b64 => {
    const bytes = Uint8Array.from(atob(b64), x => x.charCodeAt(0));
    const input = context.createBufferSource();
    input.buffer = await context.decodeAudioData(bytes.buffer);
    input.connect(destination);
    input.start();
  };
})();
"""


def app_routes(app, fixture, worker, bundle):
    secret = secrets.token_urlsafe(27)
    csrf = secrets.token_urlsafe(27)
    app.secret_key = secrets.token_bytes(32)
    app.config.update(LEX_VOICE_PRIVATE_UAT=True, LEX_VOICE_UAT_WORKERS=1,
                      SESSION_COOKIE_SAMESITE="Strict", SESSION_COOKIE_HTTPONLY=True)

    @app.before_request
    def load_identity():
        if request_remote() != "127.0.0.1" or session.get("viewer") != secret:
            abort(403)
        g.tenant = SimpleNamespace(slug="demo-a")
        g.utente_corrente = SimpleNamespace(id="u1", ha_permesso=fixture.permissions.__contains__)

    @app.after_request
    def strict(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = "default-src 'none'; script-src 'self'; connect-src 'self'; media-src blob:; frame-ancestors 'none'"
        return response

    @app.get("/")
    def root():
        return Response(
            '<!doctype html><meta charset="utf-8"><meta name="csrf-token" content="' + csrf +
            '"><meta name="iusentra-lex-voice-uat" content="1"><div id="voice-uat-root"></div>'
            '<script type="module" src="/uat.js"></script>', content_type="text/html; charset=utf-8")

    @app.get("/uat.js")
    def js():
        return send_file(bundle, mimetype="text/javascript")

    assert register_voice_pilot_routes(app, worker=worker)
    return app.session_interface.get_signing_serializer(app).dumps({"viewer":secret, "_csrf_token":csrf})


def request_remote():
    from flask import request
    return request.remote_addr


def verify(url, cookie, waves):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium",
            args=["--no-sandbox", "--disable-dev-shm-usage"])
        browser_ctx = browser.new_context()
        assert browser_ctx.request.get(url).status == 403
        browser_ctx.add_cookies([{"name":"session","value":cookie,"url":url,"sameSite":"Strict","httpOnly":True}])
        browser_ctx.add_init_script(MIC)
        page = browser_ctx.new_page()
        page.on("pageerror", lambda exc: print("PRODUCT_UAT_BROWSER_ERROR", exc, flush=True))
        page.on("requestfailed", lambda req: print("PRODUCT_UAT_REQUEST_FAILED", req.url.split("/")[-1], req.failure, flush=True))
        page.goto(url)
        assert browser_ctx.request.get(url + "/uat.js").status == 200
        region = page.get_by_role("region", name="Colloquio vocale di prova")
        status = region.get_by_role("status")
        def speak(name):
            page.evaluate("q => window.supplyMicrophoneAudio(q)", waves[name])
        region.get_by_role("button", name="Parla con Lex").click()
        expect(status).to_have_text("Ti ascolto…")
        speak("hearing")
        expect(region.get_by_text("alle 10:30", exact=False)).to_be_visible(timeout=25000)
        expect(status).to_contain_text("Lex sta parlando")
        # In addition to quieting playback, the actual browser must tell the
        # IUSENTRA gateway to supersede the prior voice turn.
        with page.expect_response(
            lambda reply: reply.url.endswith("/api/assistente/voce/annulla")
            and reply.request.headers.get("x-voice-seq") == "2",
            timeout=4000,
        ) as interruption:
            speak("pec")
            expect(status).to_have_text("Ti ascolto…", timeout=1400)
        assert interruption.value.status == 204
        expect(region.get_by_text("Non posso confermare", exact=False)).to_be_visible(timeout=25000)
        assert page.evaluate("window.uatMicTrackStates()") == ["live"]
        page.evaluate("window.hideSyntheticDocument()")
        expect(status).to_have_text("Microfono spento")
        assert region.get_by_text("Non posso confermare", exact=False).count() == 0
        assert page.evaluate("window.uatMicTrackStates()") == ["ended"]
        # Returning to the document must not start recording again.
        expect(region.get_by_role("button", name="Parla con Lex")).to_be_visible()
        region.get_by_role("button", name="Parla con Lex").click()
        expect(status).to_have_text("Ti ascolto…")
        page.get_by_role("button", name="Fascicolo non consultabile").click()
        expect(status).to_have_text("Microfono spento")
        assert region.get_by_text("Non posso confermare", exact=False).count() == 0
        region.get_by_role("button", name="Parla con Lex").click()
        expect(status).to_have_text("Colloquio di prova non disponibile.")
        assert region.get_by_text("alle 10:30", exact=False).count() == 0
        print("PRODUCT_UAT React panel + authorized gateway: hearing, voice interrupt (gateway 204), PEC, hidden-tab release, navigation, denial", flush=True)
        browser.close()


def main():
    from test_voice_consultazione import VoiceConsultazioneTests

    fixture = VoiceConsultazioneTests()
    fixture.setUp()
    try:
        # Keep all fixture state on invented records; there is no real login
        # or account bootstrap in this harness.
        fixture.repo_factory.side_effect = lambda **kwargs: SimpleNamespace(
            tenant_id=g.tenant.slug, get_presidio=lambda i:fixture.presidia.get(i),
            list_presidia=lambda **kw:SimpleNamespace(
                items=(SimpleNamespace(id="n-good"),), next_cursor=None,
            ),
        )
        speech = Speech()
        waves = {k:base64.b64encode(speech.synth(v, fixture=True)).decode("ascii") for k,v in (
            ("hearing", "Quando ho la prossima udienza?"),
            ("pec", "No, aspetti. Per la PEC, è stata consegnata?"),
        )}
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "audio.sock"
            with AudioServer(path, speech) as daemon:
                audio_thread = Thread(target=daemon.serve_forever)
                audio_thread.start()
                try:
                    cookie = app_routes(fixture.app, fixture, AudioClient(path),
                                        Path(os.environ["LEX_VOICE_UAT_BUNDLE"]).resolve())
                    web = make_server("127.0.0.1", 0, fixture.app, threaded=True, request_handler=Silent)
                    web_thread = Thread(target=web.serve_forever)
                    web_thread.start()
                    try:
                        verify(f"http://127.0.0.1:{web.server_port}", cookie, waves)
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
