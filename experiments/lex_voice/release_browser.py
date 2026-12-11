"""Candidate smoke from native IUSENTRA login, with fictional accounts and audio only."""
from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import ipaddress
import os
from pathlib import Path
import secrets
import socket
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread

from fakeredis import FakeRedis
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import WSGIRequestHandler, make_server

from audio_ipc import AudioClient, AudioServer
from speech_engine import Speech

MARKER = 'meta[name="iusentra-lex-voice-demo"]'
API = "/api/assistente/voce-demo"
DEMO = "demo-lex-voce"


class Quiet(WSGIRequestHandler):
    def log(self, *args):
        pass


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


def login_lex(context, page, url, record, *, enrolled=True):
    page.goto(url + "/login")
    expect(page.locator(MARKER)).to_have_count(0)
    csrf = page.locator('meta[name="csrf-token"]').get_attribute("content")
    assert csrf
    # The supported app login API runs actual credentials/tenant logic and
    # sets its own session cookie. No identity injection or forged cookie.
    credentials = {k:record[k] for k in ("username","password","studio_slug")}
    result = page.evaluate("""async ({credentials, csrf}) => {
        const response = await fetch('/api/v1/pubblico/accesso/login', {
            method: 'POST',
            headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf},
            body: JSON.stringify(credentials),
            cache: 'no-store'
        });
        return {status: response.status, esito: response.ok ? (await response.json()).esito : null};
    }""", {"credentials": credentials, "csrf": csrf})
    assert result["esito"] == "accesso", f"Native login failed: {result['status']}"
    response = page.goto(url + "/lex-operativo", wait_until="domcontentloaded")
    assert response and response.ok
    if url.startswith("https:"):
        assert response.security_details(), "No TLS connection metadata"
        assert "microphone=(self)" in response.headers.get("permissions-policy", "")
    if enrolled:
        expect(page.locator(MARKER)).to_have_attribute("content", "1", timeout=25000)
    else:
        expect(page.locator(MARKER)).to_have_count(0)
    assert page.evaluate("window.isSecureContext && Boolean(navigator.mediaDevices?.getUserMedia)")


def create_test_tls(root):
    """Ephemeral cert trusted by Chromium by exact public-key hash, not globally."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    cert, key = root / "lex-uat.crt", root / "lex-uat.key"
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = private.public_key()
    address = ipaddress.IPv4Address("127.0.0.1")
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, str(address))])
    now = datetime.now(timezone.utc)
    certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
        .public_key(public).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(hours=1))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(address)]), critical=False)
        .sign(private, hashes.SHA256()))
    cert.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    with open(key, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as stream:
        stream.write(private.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    der = public.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    pin = base64.b64encode(hashlib.sha256(der).digest()).decode("ascii")
    return (str(cert), str(key)), pin


def fixture_app(root, worker, origin):
    from lex.voice_demo_classifier import classify_voice_intent
    from lex.voice_demo_release import load_demo_grant
    from lex.voice_demo_routes import register_voice_demo
    from tests.test_web_bootstrap import _cfg_web, _seed_tenant_admin
    from web.app import create_app

    cfg = _cfg_web(root)
    cfg.update(SECRET_KEY=secrets.token_hex(32), MULTI_TENANT=True,
               BOOTSTRAP_ADMIN_PASSWORD=secrets.token_urlsafe(34))
    app = create_app(cfg)

    def login(name):
        pw = secrets.token_urlsafe(28) + "aZ9!"
        tenant, user = _seed_tenant_admin(app, studio_slug=name,
                                         studio_nome="Prova " + name, username=name, password=pw)
        return dict(studio_slug=tenant.slug, username=user.username, user_id=str(user.id), password=pw)

    first, second = login("voce-demo-a"), login("voce-demo-b")
    now = datetime.now(timezone.utc)
    grant = load_demo_grant(enabled=True, entry={
        "tenant_id": first["studio_slug"],
        "user_id": first["user_id"],
        "starts_at": (now - timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expires_at": (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    })
    assert register_voice_demo(app, grant=grant, store=FakeRedis(), worker=worker,
                               classify=classify_voice_intent, worker_ready=lambda: True,
                               expected_origin=origin)
    return app, first, second


def browser_check(origin, first, second, pin, waveforms):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium", args=[
            "--no-sandbox", "--disable-dev-shm-usage", f"--ignore-certificate-errors-spki-list={pin}",
        ])
        # Authenticated denied browser first, then close it before audio.
        denied = browser.new_context()
        page = denied.new_page()
        login_lex(denied, page, origin, second, enrolled=False)
        assert page.evaluate("url => fetch(url, {cache: 'no-store'}).then(r => r.status)", API + "/stato?case=" + DEMO) == 404
        expect(page.get_by_role("button", name="Parla con Lex")).to_have_count(0)
        denied.close()
        context = browser.new_context(viewport={"width":390, "height":844}, is_mobile=True, has_touch=True)
        context.add_init_script(MIC)
        page = context.new_page()
        login_lex(context, page, origin, first)
        assert page.evaluate("url => fetch(url, {cache: 'no-store'}).then(r => r.status)", API + "/stato?case=real-case") == 404
        region = page.get_by_role("region", name="Colloquio vocale di prova")
        region.get_by_role("button", name="Parla con Lex").click()
        status = region.get_by_role("status")
        expect(status).to_have_text("Ti ascolto…")
        page.evaluate("q => window.supplyMicrophoneAudio(q)", waveforms["hearing"])
        expect(region.get_by_text("18 gennaio 2027", exact=False)).to_be_visible(timeout=25000)
        expect(status).to_contain_text("Lex sta parlando")
        with page.expect_response(lambda r: r.url.endswith("/annulla")
                                  and r.request.headers.get("x-voice-seq") == "2", timeout=4000) as cancelled:
            page.evaluate("q => window.supplyMicrophoneAudio(q)", waveforms["pec"])
            expect(status).to_have_text("Ti ascolto…", timeout=1800)
        assert cancelled.value.status == 204
        expect(region.get_by_text("non una ricevuta di consegna", exact=False)).to_be_visible(timeout=25000)
        region.get_by_role("button", name="Termina colloquio").click()
        expect(status).to_have_text("Microfono spento")
        assert page.evaluate("window.uatMicTrackStates().length > 0 && window.uatMicTrackStates().every(s => s === \'ended\')")
        context.close()
        browser.close()


def verify_native_capture(url, first, fixture_file, tls_pin):
    """Use Chromium's actual getUserMedia over TLS with fake capture hardware."""
    with sync_playwright() as pw:
        # The reduced headless shell does not implement native microphone grants.
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium", args=[
            "--no-sandbox", "--disable-dev-shm-usage", "--use-fake-device-for-media-stream",
            f"--use-file-for-fake-audio-capture={fixture_file}%noloop",
            f"--ignore-certificate-errors-spki-list={tls_pin}",
        ])
        context = browser.new_context()
        context.grant_permissions(["microphone"], origin=url)
        context.add_init_script("""
          window.uatNativeMicTracks = [];
          const capture = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
          navigator.mediaDevices.getUserMedia = async (...args) => {
            const stream = await capture(...args);
            window.uatNativeMicTracks.push(...stream.getAudioTracks());
            return stream;
          };
        """)
        page = context.new_page()
        login_lex(context, page, url, first)
        assert page.evaluate("async () => (await navigator.permissions.query({name:'microphone'})).state") == "granted"
        region = page.get_by_role("region", name="Colloquio vocale di prova")
        region.get_by_role("button", name="Parla con Lex").click()
        expect(region.get_by_role("status")).to_have_text("Ti ascolto…")
        expect(region.get_by_text("18 gennaio 2027", exact=False)).to_be_visible(timeout=25000)
        region.get_by_role("button", name="Termina colloquio").click()
        expect(region.get_by_role("status")).to_have_text("Microfono spento")
        assert page.evaluate("""() => window.uatNativeMicTracks.length > 0 &&
          window.uatNativeMicTracks.every(track => track.readyState === 'ended')""")
        print("RELEASE_DEMO_NATIVE_MIC Chromium HTTPS, simulated device, playback, all audio tracks ended", flush=True)
        browser.close()


def main(mode):
    with TemporaryDirectory(prefix="iusentra-private-release-") as tmp:
        root = Path(tmp)
        os.environ["PCT_DATA_ROOT"] = tmp
        os.environ["IUSENTRA_DATA_DIR"] = tmp
        os.chdir(root)
        cert, pin = create_test_tls(root)
        speech = Speech()
        waveforms = {k: base64.b64encode(speech.synth(q, fixture=True)).decode("ascii")
                    for k, q in (("hearing", "Quando ho la prossima udienza?"),
                                 ("pec", "No, aspetti. Per la PEC, è stata consegnata?"))}
        with AudioServer(root / "speech.sock", speech) as audio, socket.socket() as bound:
            audio_thread = Thread(target=audio.serve_forever)
            audio_thread.start()
            web = None
            try:
                bound.bind(("127.0.0.1", 0))
                bound.listen()
                port = bound.getsockname()[1]
                origin = f"https://127.0.0.1:{port}"
                app, first, second = fixture_app(root, AudioClient(root / "speech.sock"), origin)
                web = make_server("127.0.0.1", port, app, threaded=True, ssl_context=cert,
                                  request_handler=Quiet, fd=bound.fileno())
                thread = Thread(target=web.serve_forever)
                thread.start()
                if mode == "dialogue":
                    browser_check(origin, first, second, pin, waveforms)
                else:
                    device = root / "microphone.wav"
                    subprocess.run(["ffmpeg", "-v", "error", "-i", "pipe:0", "-af", "adelay=350,apad=pad_dur=1",
                                    "-ac", "1", "-ar", "48000", "-acodec", "pcm_s16le", str(device)],
                                   input=base64.b64decode(waveforms["hearing"]), check=True)
                    verify_native_capture(origin, first, device, pin)
            finally:
                if web is not None:
                    web.shutdown()
                    web.server_close()
                    thread.join(3)
                audio.shutdown()
                audio_thread.join(3)
    print(f"RELEASE_DEMO_AUTH_HTTPS: {mode} passed", flush=True)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("dialogue", "mic"))
    main(parser.parse_args().mode)
