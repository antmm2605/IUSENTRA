"""Use native IUSENTRA authentication, React and SQLite; never production."""
from __future__ import annotations

import base64
import os
import hashlib
import ipaddress
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import secrets
from tempfile import TemporaryDirectory
from threading import Thread
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server

from audio_ipc import AudioClient, AudioServer
from preview_browser import Silent
from product_voice_browser import MIC
from server import Speech

VIEW_PATH = "/api/assistente/voce/vista"
MARKER = 'meta[name="iusentra-lex-voice-uat"]'
HEARING_QUESTION = "Quando ho la prossima udienza?"
PEC_QUESTION = "No, aspetti. Per la PEC, è stata consegnata?"


def make_fixtures(root, worker):
    from pct.agenda import Agenda, TipoAppuntamento
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from pct.storage import StudioDB
    from pct.tenant import GestioneTenant
    from tests.test_web_bootstrap import _cfg_web, _seed_tenant_admin
    from web.app import create_app

    # No app paths, roles, data, or session credentials from outside this fixture.
    cfg = _cfg_web(root)
    cfg.update(SECRET_KEY=secrets.token_hex(32), MULTI_TENANT=True,
               LEX_VOICE_PRIVATE_UAT=True, LEX_VOICE_UAT_WORKERS=1,
               LEX_VOICE_SYNTHETIC_TENANTS=("voce-demo-a", "voce-demo-b"),
               LEX_VOICE_UAT_WORKER=worker, BOOTSTRAP_ADMIN_PASSWORD=secrets.token_urlsafe(34))
    app = create_app(cfg)
    assert app.extensions.get("lex_voice_private_uat") is True
    manager = GestioneTenant(app.config["TENANTS_REGISTRY"])

    def tenant(studio, username, title, hour):
        password = secrets.token_urlsafe(28) + "aZ9!"
        record, user = _seed_tenant_admin(
            app, studio_slug=studio, studio_nome="UAT " + studio,
            username=username, password=password,
        )
        paths = manager.percorsi_dati(record.slug)
        db = StudioDB.get(paths["STUDIO_DB"])
        cases = GestioneFascicoli(db_path=paths["FASCICOLI_DB"], documents_dir=paths["FASCICOLI_DOCS"],
                                 archive_dir=paths["FASCICOLI_ARCH"], studio_db=db)
        case = cases.nuovo(title, TipoFascicolo.CIVILE, nome_cliente="Persona fittizia")
        future = (datetime.now(ZoneInfo("Europe/Rome")) + timedelta(days=14)).replace(
            hour=hour, minute=30, second=0, microsecond=0, tzinfo=None)
        # The real Agenda owner uses the tenant SQLite DB and associated path.
        agenda_path = paths.get("AGENDA_DB")
        assert agenda_path
        agenda = Agenda(db_path=agenda_path, studio_db=db)
        agenda.aggiungi("Udienza di prova", TipoAppuntamento.UDIENZA, future.isoformat(),
                       id_fascicolo=case.id)
        return {"case":case.id, "title":title, "username":user.username, "password":password,
                "studio_slug":record.slug, "user_id":str(user.id)}

    first = tenant("voce-demo-a", "avvocato-uat-a", "Fascicolo dimostrativo Lex", 10)
    second = tenant("voce-demo-b", "avvocato-uat-b", "Fascicolo di un altro studio", 12)
    app.config.update(LEX_VOICE_REQUIRE_DEMO_CASES=True,
                     LEX_VOICE_DEMO_CASES={(first["studio_slug"], first["user_id"]): first["case"]})
    return app, first, second


def login_case(context, page, url, record, *, enrolled=True):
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
    response = page.goto(url + "/fascicoli/" + record["case"], wait_until="domcontentloaded")
    assert response and response.ok
    if url.startswith("https:"):
        assert response.security_details(), "No TLS connection metadata"
        assert "microphone=(self)" in response.headers.get("permissions-policy", "")
    if enrolled:
        expect(page.locator(MARKER)).to_have_attribute("content", "1", timeout=25000)
    else:
        expect(page.locator(MARKER)).to_have_count(0)
    assert page.evaluate("window.isSecureContext && Boolean(navigator.mediaDevices?.getUserMedia)")


def verify(url, first, second, waves):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium",
            args=["--no-sandbox", "--disable-dev-shm-usage"])
        context = browser.new_context(viewport={"width":390, "height":844}, is_mobile=True, has_touch=True)
        assert not context.request.get(url + "/api/assistente/voce/stato", max_redirects=0).ok
        context.add_init_script(MIC)
        page = context.new_page()
        page.on("pageerror", lambda exc: print("AUTH_UAT_BROWSER_ERROR", exc, flush=True))
        login_case(context, page, url, first)
        for module in ("turns.mjs", "worklet.mjs"):
            asset = context.request.get(url + "/api/assistente/voce/assets/" + module, max_redirects=0)
            assert asset.status == 200 and "javascript" in asset.headers.get("content-type", ""), module
        csrf = page.locator('meta[name="csrf-token"]').get_attribute("content")
        assert csrf
        for forbidden in (second["case"], "FASCICOLO-UAT-INESISTENTE"):
            result = context.request.post(url + VIEW_PATH, data={"case":forbidden},
                headers={"X-CSRF-Token":csrf, "Origin":url}, max_redirects=0)
            assert result.status == 404, result.status
        region = page.get_by_role("region", name="Colloquio vocale di prova")
        button = region.get_by_role("button", name="Parla con Lex")
        expect(button).to_be_visible(timeout=25000)
        button.click()
        status = region.get_by_role("status")
        expect(status).to_have_text("Ti ascolto…")
        page.evaluate("q => window.supplyMicrophoneAudio(q)", waves["hearing"])
        expect(region.get_by_text("alle 10:30", exact=False)).to_be_visible(timeout=25000)
        expect(status).to_contain_text("Lex sta parlando")
        with page.expect_response(lambda r:r.url.endswith("/annulla")
                                  and r.request.headers.get("x-voice-seq") == "2",
                                  timeout=4000) as cancel:
            page.evaluate("q => window.supplyMicrophoneAudio(q)", waves["pec"])
            expect(status).to_have_text("Ti ascolto…", timeout=1500)
        assert cancel.value.status == 204
        expect(region.get_by_text("seleziona il presidio", exact=False)).to_be_visible(timeout=25000)
        # No delivery receipt is seeded in this SQLite fixture. The app must not
        # invent a confirmed delivery; prior component UAT covers acceptance.
        for unrelated in (second["case"], "FASCICOLO-UAT-INESISTENTE"):
            result = context.request.get(url + "/api/assistente/voce/stato", params={"case":unrelated})
            assert result.status == 404
        # Do not keep two Chromium process trees active under the UAT PID cap.
        browser.close()
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium",
            args=["--no-sandbox", "--disable-dev-shm-usage"])
        # Release the active AudioWorklet, renderer and polling requests before
        # starting the negative account check in the bounded CI container.
        region.get_by_role("button", name="Termina colloquio").click()
        expect(status).to_have_text("Microfono spento")
        context.close()
        other = browser.new_context()
        other_page = other.new_page()
        login_case(other, other_page, url, second, enrolled=False)
        for endpoint in ("/api/assistente/voce/stato?case=" + second["case"],
                         "/api/assistente/voce/assets/turns.mjs"):
            assert other.request.get(url + endpoint, max_redirects=0).status == 404
        # The second real login still reaches the case, but is not in this audience.
        # Wait for the real React case to mount. The voice shell marker alone
        # is not an entitlement and the app continuously polls revisions.
        expect(other_page.get_by_text(second["title"], exact=True).first).to_be_visible(timeout=25000)
        expect(other_page.get_by_role("button", name="Parla con Lex")).to_have_count(0)
        print("AUTH_VOICE_UAT native login, case, hearing, interruption, PEC clarification, foreign denial; enrolled account only", flush=True)
        browser.close()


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


def verify_native_capture(url, first, fixture_file, tls_pin):
    """Use Chromium's actual getUserMedia over TLS with fake capture hardware."""
    with sync_playwright() as pw:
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
        login_case(context, page, url, first)
        assert page.evaluate("async () => (await navigator.permissions.query({name:'microphone'})).state") == "granted"
        region = page.get_by_role("region", name="Colloquio vocale di prova")
        region.get_by_role("button", name="Parla con Lex").click()
        expect(region.get_by_role("status")).to_have_text("Ti ascolto…")
        expect(region.get_by_text("alle 10:30", exact=False)).to_be_visible(timeout=25000)
        region.get_by_role("button", name="Termina colloquio").click()
        expect(region.get_by_role("status")).to_have_text("Microfono spento")
        assert page.evaluate("""() => window.uatNativeMicTracks.length > 0 &&
          window.uatNativeMicTracks.every(track => track.readyState === 'ended')""")
        print("AUTH_VOICE_CAPTURE Chromium HTTPS, synthetic device, playback, all native tracks ended", flush=True)
        browser.close()


def main():
    with TemporaryDirectory(prefix="iusentra-voice-private-") as tmp:
        os.environ["PCT_DATA_ROOT"] = tmp
        os.environ["IUSENTRA_DATA_DIR"] = tmp
        # Some legacy domains still use relative defaults. Keep relative writes
        # inside this ephemeral filesystem too; Flask resolves Python, assets
        # and templates from the actual application module, not this cwd.
        os.chdir(tmp)
        speech = Speech()
        waves = {k:base64.b64encode(speech.synth(v, fixture=True)).decode("ascii") for k,v in (
            ("hearing", HEARING_QUESTION), ("pec", PEC_QUESTION))}
        root = Path(tmp)
        device_wav = root / "virtual-device-speech.wav"
        subprocess.run(["ffmpeg","-v","error","-i","pipe:0","-af","adelay=350,apad=pad_dur=1",
                        "-ac","1","-ar","48000","-acodec","pcm_s16le",str(device_wav)],
                       input=base64.b64decode(waves["hearing"]),check=True)
        with AudioServer(root / "speech.sock", speech) as daemon:
            worker = Thread(target=daemon.serve_forever)
            worker.start()
            web = None
            tls_web = None
            try:
                app, first, second = make_fixtures(root, AudioClient(root / "speech.sock"))
                web = make_server("127.0.0.1", 0, app, threaded=True, request_handler=Silent)
                web_thread = Thread(target=web.serve_forever)
                web_thread.start()
                origin = f"http://127.0.0.1:{web.server_port}"
                verify(origin, first, second, waves)
                web.shutdown()
                web.server_close()
                web_thread.join(3)
                web = None
                tls, pin = create_test_tls(root)
                tls_web = make_server("127.0.0.1", 0, app, threaded=True,
                                      request_handler=Silent, ssl_context=tls)
                tls_thread = Thread(target=tls_web.serve_forever)
                tls_thread.start()
                verify_native_capture(f"https://127.0.0.1:{tls_web.server_port}", first, device_wav, pin)
            finally:
                if tls_web is not None:
                    tls_web.shutdown()
                    tls_web.server_close()
                    tls_thread.join(3)
                if web is not None:
                    web.shutdown()
                    web.server_close()
                    web_thread.join(3)
                daemon.shutdown()
                worker.join(3)

if __name__ == "__main__":
    main()

