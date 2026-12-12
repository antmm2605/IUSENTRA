from io import BytesIO
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from lex.voice_demo_host import private_socket_ready, read_enrollment
import unittest
from unittest.mock import patch
import wave

from flask import Flask, g, request, session

try:
    import fakeredis
    import lupa  # noqa: F401 - fakeredis executes the production Lua transitions.
except ImportError:
    fakeredis = None

from lex.voice_demo_release import DEMO_CASE
from lex.voice_demo_routes import register_voice_demo, register_voice_demo_from_env

ORIGIN = "https://demo.invalid"
PREFIX = "/api/assistente/voce-demo"
CSRF = "fixture-csrf-token-never-real"


class Audio:
    def __init__(self):
        self.recognitions, self.answers = [], []
        self.before_answer = lambda: None

    def transcribe(self, wav):
        self.recognitions.append(wav)
        self.before_answer()
        return "È stata consegnata la PEC?"

    def synthesize(self, answer):
        self.answers.append(answer)
        return b"test output audio"


def _sample():
    f = BytesIO()
    with wave.open(f, "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        w.writeframes(bytes(48))
    return f.getvalue()


@unittest.skipUnless(fakeredis, "requires fakeredis[lua] for shared state")
class DemoRouteTests(unittest.TestCase):
    def setUp(self):
        self.db = fakeredis.FakeRedis()
        self.audio = Audio()
        self.ready = True
        self.granted = True
        gate = patch("lex.voice_demo_routes.authenticated_demo_owner", self._actor)
        gate.start()
        self.addCleanup(gate.stop)
        self.client_a, self.client_b = self._app().test_client(), self._app().test_client()

    def _actor(self, grant):
        return ("tenant", "owner") if request.is_secure and g.get("actor") == "owner" else None

    def _app(self):
        app = Flask(__name__)
        app.secret_key = "synthetic route test only"

        @app.before_request
        def fake_login_context():
            g.actor = request.headers.get("X-Fixture-Actor")
            session["_csrf_token"] = CSRF

        register_voice_demo(app, grant=object(), store=self.db, worker=self.audio,
                            classify=lambda _: "consegna_pec",
                            expected_origin=ORIGIN, worker_ready=lambda: self.ready, grant_current=lambda: self.granted)
        return app

    def request(self, client, method, path, *, actor="owner", base=ORIGIN, origin=ORIGIN,
                token=None, seq=1, csrf=CSRF, **kwargs):
        headers = {"Origin": origin, "X-Fixture-Actor": actor, "X-CSRF-Token": csrf}
        if token:
            headers.update({"X-Lex-View": token, "X-Voice-Seq": str(seq)})
        return client.open(PREFIX + path, method=method, base_url=base, headers=headers, **kwargs)

    def open(self):
        r = self.request(self.client_a, "POST", "/vista", json={"case": DEMO_CASE})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.headers["Cache-Control"], "private, no-store")
        return r.json["view"]

    def turn(self, token, seq):
        return self.request(self.client_b, "POST", "/turno", token=token, seq=seq,
                            data=_sample(), content_type="audio/wav")

    def test_disabled_not_routed(self):
        app = Flask(__name__)
        with patch.dict("os.environ", {"IUSENTRA_LEX_PRIVATE_DEMO": "0"}):
            self.assertFalse(register_voice_demo_from_env(app))
        self.assertEqual(app.test_client().get(PREFIX + "/stato").status_code, 404)

    def test_scope_fixture_and_origin(self):
        path = "/stato?case=" + DEMO_CASE
        self.assertTrue(self.request(self.client_a, "GET", path).json["available"])
        for kwargs in ({"actor": "other"}, {"base": "http://demo.invalid"},
                       {"base": "https://wrong.invalid"}):
            self.assertEqual(self.request(self.client_a, "GET", path, **kwargs).status_code, 404)
        self.assertEqual(self.request(self.client_a, "GET", "/stato?case=real").status_code, 404)
        self.assertEqual(self.request(self.client_a, "POST", "/vista", json={"case": "real"}).status_code, 404)
        for kwargs in ({"origin": "https://wrong.invalid"}, {"csrf": "bad"}):
            self.assertEqual(self.request(self.client_a, "POST", "/vista", json={"case": DEMO_CASE},
                                          **kwargs).status_code, 403)
        self.ready = False
        self.assertFalse(self.request(self.client_a, "GET", path).json["available"])

    def test_cancel_and_turn_across_workers_duplicate_is_rejected(self):
        view = self.open()
        self.assertEqual(self.request(self.client_a, "POST", "/annulla", token=view, seq=2).status_code, 204)
        self.assertEqual(self.turn(view, 1).status_code, 409)
        answer = self.turn(view, 2)
        self.assertEqual(answer.status_code, 200, answer.data)
        self.assertIn("non una ricevuta di consegna", answer.json["text"])
        self.assertEqual(self.turn(view, 2).status_code, 409)
        replacement = self.open()
        self.assertNotEqual(view, replacement)
        self.assertEqual(self.turn(view, 3).status_code, 409)

    def test_interruption_while_speech_recognition_is_in_progress(self):
        view = self.open()
        self.audio.before_answer = lambda: self.request(self.client_a, "POST", "/annulla", token=view, seq=2)
        self.assertEqual(self.turn(view, 1).status_code, 503)
        self.assertEqual(self.audio.answers, [])

    def test_control_revocation_cancels_pending_audio(self):
        view = self.open()
        self.audio.before_answer = lambda: setattr(self, "granted", False)
        self.assertEqual(self.turn(view, 1).status_code, 503)
        self.assertEqual(self.audio.answers, [])
        self.assertEqual(self.request(self.client_a, "GET", "/stato?case=" + DEMO_CASE).status_code, 404)


@unittest.skipIf(os.geteuid() == 0, "positive owner test requires unprivileged runtime")
class HostEnrollmentTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.uid = os.geteuid()
        self.control = self.root / "control"
        self.control.mkdir(mode=0o700)
        self.grant = self.control / "enrollment.json"
        self.grant.write_text('{"user":"fixture"}')
        self.grant.chmod(0o600)

    def test_owner_only_regular_file_and_immediate_removal(self):
        ok = '{"user":"fixture"}'
        self.assertEqual(read_enrollment(self.grant, self.uid), ok)
        self.assertEqual(read_enrollment(self.grant, 0), "")
        self.assertEqual(read_enrollment(self.grant, self.uid + 1), "")
        self.grant.unlink()
        self.assertEqual(read_enrollment(self.grant, self.uid), "")

    def test_symlink_hardlink_and_overbroad_modes_rejected(self):
        link = self.control / "link"
        link.symlink_to(self.grant)
        self.assertEqual(read_enrollment(link, self.uid), "")
        link.unlink()
        os.link(self.grant, link)
        self.assertEqual(read_enrollment(self.grant, self.uid), "")
        link.unlink()
        self.grant.chmod(0o640)
        self.assertEqual(read_enrollment(self.grant, self.uid), "")
        self.grant.chmod(0o600)
        self.control.chmod(0o750)
        self.assertEqual(read_enrollment(self.grant, self.uid), "")

    def test_socket_must_be_private_and_have_expected_type(self):
        link = self.root / "speech.sock"
        try:
            candidate = socket.socket(socket.AF_UNIX)
        except PermissionError:
            self.skipTest("local sandbox does not allow Unix socket creation")
        with candidate as sock:
            sock.bind(str(link))
            link.chmod(0o600)
            self.assertTrue(private_socket_ready(link, self.uid))
            self.assertFalse(private_socket_ready(link, 0))
            link.chmod(0o660)
            self.assertFalse(private_socket_ready(link, self.uid))
        self.assertFalse(private_socket_ready(self.grant, self.uid))


def test_deferred_enrollment_binds_new_views_and_denies_removed_existing_sessions():
    from datetime import datetime, timedelta, timezone
    from flask import request, session
    from lex.voice_demo_release import DemoGrant
    from lex.voice_demo_routes import active_demo_case

    app = Flask(__name__)
    app.secret_key = "isolated unit fixture, not a deployed key"
    origin = "https://demo.invalid"
    csrf = "isolated-unit-test-csrf-token"
    prefix = "/api/assistente/voce-demo"
    result = {"grant": None}
    keys = []

    class Store:
        def eval(self, _command, _count, key, *args):
            keys.append(key)
            return True

        def ping(self):
            return True

    @app.before_request
    def fixture_session():
        session["_csrf_token"] = csrf

    @app.get("/fixture")
    def fixture():
        return active_demo_case()

    def synthetic_authenticated_owner(grant):
        tenant, user = request.headers.get("X-Test-Tenant"), request.headers.get("X-Test-User")
        now = datetime.now(timezone.utc)
        if grant.permits(session_tenant=tenant, session_user=user, now=now):
            return tenant, user
        return None

    assert register_voice_demo(app, grant=None, grant_provider=lambda: result["grant"], store=Store(),
        worker=object(), classify=lambda _: "prossima_udienza", expected_origin=origin,
        worker_ready=lambda: True)
    client = app.test_client()
    headers = {"X-Test-Tenant":"test-tenant", "X-Test-User":"test-owner",
               "Origin":origin, "X-CSRF-Token":csrf}

    def get(path, owner=headers, host=origin):
        return client.get(path, headers=owner, base_url=host)

    def open_view():
        return client.post(prefix+"/vista", base_url=origin, headers=headers,
                           json={"case":DEMO_CASE})

    status = prefix + "/stato?case=" + DEMO_CASE
    now = datetime.now(timezone.utc)
    first = DemoGrant("test-tenant","test-owner",now-timedelta(minutes=2),now+timedelta(days=1))
    other = {**headers,"X-Test-Tenant":"other-tenant"}
    with patch("lex.voice_demo_routes.authenticated_demo_owner", synthetic_authenticated_owner):
        assert get(status).status_code == 404 and get("/fixture").data == b""
        result["grant"] = first
        assert get(status).json == {"available":True}
        assert get("/fixture").data == DEMO_CASE.encode()
        assert get(status,other).status_code == 404
        assert get(status,host="https://other.invalid").status_code == 404
        assert open_view().status_code == 201
        key_first = keys[-1]
        result["grant"] = None
        assert get(status).status_code == 404 and get("/fixture").data == b""
        assert open_view().status_code == 404
        result["grant"] = DemoGrant(first.tenant_id,first.user_id,first.starts_at,first.expires_at+timedelta(minutes=1))
        assert open_view().status_code == 201 and keys[-1] != key_first
        result["grant"] = DemoGrant(first.tenant_id,first.user_id,first.starts_at,now-timedelta(seconds=1))
        assert get(status).status_code == 404


def test_managed_deferred_requires_explicit_opt_in_and_does_not_read_grant_at_boot(monkeypatch):
    from unittest.mock import Mock
    from lex import voice_demo_routes as routes

    monkeypatch.setattr(routes.os, "geteuid", lambda: 100)
    monkeypatch.setenv("IUSENTRA_LEX_PRIVATE_DEMO", "1")
    monkeypatch.setenv("IUSENTRA_LEX_PRIVATE_DEMO_TRANSPORT", "portainer-bind")
    read = Mock(return_value="")
    monkeypatch.setattr(routes, "read_enrollment", read)

    def app():
        result = Flask(__name__)
        result.config["REDIS_URL"] = "redis://test.invalid:6379"
        return result

    monkeypatch.delenv("IUSENTRA_LEX_PRIVATE_DEMO_DEFERRED", raising=False)
    assert not routes.register_voice_demo_from_env(app())
    read.assert_called_once_with(routes.ENROLLMENT_FILE, 100)
    read.reset_mock()
    monkeypatch.setenv("IUSENTRA_LEX_PRIVATE_DEMO_DEFERRED", "1")
    monkeypatch.setenv("IUSENTRA_LEX_PRIVATE_DEMO_TRANSPORT", "overlay")
    monkeypatch.delenv("IUSENTRA_LEX_PRIVATE_DEMO_GRANT", raising=False)
    assert not routes.register_voice_demo_from_env(app())
    read.assert_not_called()
    monkeypatch.setenv("IUSENTRA_LEX_PRIVATE_DEMO_TRANSPORT", "portainer-bind")
    monkeypatch.setenv("IUSENTRA_LEX_PRIVATE_DEMO", "0")
    assert not routes.register_voice_demo_from_env(app())
    monkeypatch.setenv("IUSENTRA_LEX_PRIVATE_DEMO", "1")
    with patch("redis.Redis.from_url", return_value=Mock()):
        armed = app()
        assert routes.register_voice_demo_from_env(armed)
        read.assert_not_called()
        response = armed.test_client().get("/api/assistente/voce-demo/stato?case="+DEMO_CASE,
                                           base_url="https://app.iusentra.it")
        assert response.status_code == 404
        read.assert_called_once_with(routes.ENROLLMENT_FILE, 100)
