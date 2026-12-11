"""Release wiring and fail-closed paths, without Redis or live studio data."""
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import wave
from tempfile import TemporaryDirectory
import unittest
from flask import Flask

import lex.voice_demo_routes as routes
import lex.voice_demo_host as host
from lex.voice_demo_classifier import classify_voice_intent
from lex.voice_demo_release import DEMO_CASE

GRANT = json.dumps({"tenant_id": "fake-studio", "user_id": "fake-owner",
                    "starts_at": "2026-12-11T06:00:00Z", "expires_at": "2026-12-12T06:00:00Z"})
ORIGIN = "https://app.iusentra.it"
PREFIX = "/api/assistente/voce-demo"
CSRF = "non-production-fixture"


class CriticalVoiceTests(unittest.TestCase):
    def patch_attr(self, obj, key, value):
        change = patch.object(obj, key, value)
        change.start()
        self.addCleanup(change.stop)

    def set_env(self, key, value):
        change = patch.dict(os.environ, {key: value})
        change.start()
        self.addCleanup(change.stop)

    def test_classifier(self):
        for speech, intent in (
            (None, "voice_incomplete"), ("a" * 481, "voice_incomplete"),
            ("Quando là prossima udienza?", "prossima_udienza"),
            ("No, aspetti… per la PEC, è stata consegnata?", "consegna_pec"),
            ("La PEC", "voice_incomplete"),
            ("Invia la PEC, è stata consegnata", "voice_unsupported"),
        ):
            with self.subTest(speech=speech):
                self.assertEqual(classify_voice_intent(speech), intent)

    def test_private_host_errors_and_socket_metadata(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        tmp_path = Path(temp.name)
        uid = os.geteuid()
        f = tmp_path / "enrollment.json"
        if uid:
            tmp_path.chmod(0o700)
            f.write_bytes(b"\xff")
            f.chmod(0o600)
            assert host.read_enrollment(f, uid) == ""
            f.write_text("fixture")
            assert host.read_enrollment(f, uid) == "fixture"
            f.chmod(0o644)
            assert host.read_enrollment(f, uid) == ""
            f.chmod(0o600)
            tmp_path.chmod(0o750)
            assert host.read_enrollment(f, uid) == ""
        assert not host.private_socket_ready(tmp_path / "missing.sock", 100)
        assert not host.private_socket_ready(f, 0)
        # The actual AF_UNIX bind is tested separately; this asserts the stat contract on runners
        # where creating a socket is blocked.
        import stat
        for mode, owner, ready in ((0o600, 100, True), (0o660, 100, False), (0o600, 101, False)):
            with patch.object(host, "_private_directory", return_value=True):
                with patch.object(Path, "lstat", return_value=SimpleNamespace(st_mode=stat.S_IFSOCK | mode,
                                                                              st_uid=owner)):
                    assert host.private_socket_ready(f, 100) is ready


    def test_native_registration_environment(self):
        app = Flask(__name__)
        self.patch_attr(routes.os, "geteuid", lambda: 100)
        self.set_env("IUSENTRA_LEX_PRIVATE_DEMO", "1")
        self.set_env("IUSENTRA_LEX_PRIVATE_DEMO_TRANSPORT", "other")
        assert not routes.register_voice_demo_from_env(app)
        self.set_env("IUSENTRA_LEX_PRIVATE_DEMO_TRANSPORT", "overlay")
        self.set_env("IUSENTRA_LEX_PRIVATE_DEMO_GRANT", "{")
        assert not routes.register_voice_demo_from_env(app)
        self.set_env("IUSENTRA_LEX_PRIVATE_DEMO_GRANT", GRANT)
        assert not routes.register_voice_demo_from_env(app)
        app.config["REDIS_URL"] = "not-redis"
        assert not routes.register_voice_demo_from_env(app)
        app.config["REDIS_URL"] = "redis://localhost:6379"
        self.set_env("IUSENTRA_LEX_PRIVATE_DEMO_TRANSPORT", "portainer-bind")
        read = Mock(return_value=GRANT)
        ready = Mock(return_value=True)
        self.patch_attr(routes, "read_enrollment", read)
        self.patch_attr(routes, "private_socket_ready", ready)
        store = Mock()
        redis_mock = patch("redis.Redis.from_url", Mock(return_value=store))
        redis_mock.start()
        self.addCleanup(redis_mock.stop)
        registration = Mock(return_value=True)
        self.patch_attr(routes, "register_voice_demo", registration)
        assert routes.register_voice_demo_from_env(app)
        passed = registration.call_args.kwargs
        assert passed["store"] is store
        assert passed["expected_origin"] == ORIGIN
        assert passed["worker_ready"]()
        ready.assert_called_once_with(routes.WORKER_SOCKET, 100)
        assert passed["grant_current"]()
        read.return_value = ""
        assert not passed["grant_current"]()


    def test_route_contract_errors_and_health_without_network(self):
        app = Flask(__name__)
        app.secret_key = "synthetic-tests-only"
        store = Mock()
        worker = Mock()
        self.patch_attr(routes, "authenticated_demo_owner", lambda grant: ("t", "u"))
        assert not routes.register_voice_demo(app, grant=None, store=store, worker=worker,
                                              classify=classify_voice_intent, expected_origin=ORIGIN,
                                              worker_ready=lambda: True)
        assert routes.register_voice_demo(app, grant=object(), store=store, worker=worker,
                                          classify=classify_voice_intent, expected_origin=ORIGIN,
                                          worker_ready=lambda: True)
        with app.test_request_context(base_url=ORIGIN):
            assert routes.active_demo_case() == DEMO_CASE
            del app.extensions["lex_voice_demo"]
            assert routes.active_demo_case() == ""
        with app.test_request_context(base_url="https://else.invalid"):
            app.extensions["lex_voice_demo"] = (object(), ORIGIN, lambda: True)
            assert routes.active_demo_case() == ""
        client = app.test_client()
        with client.session_transaction(base_url=ORIGIN) as sess:
            sess["_csrf_token"] = CSRF
        headers = {"Origin": ORIGIN, "X-CSRF-Token": CSRF}
        store.ping.side_effect = OSError("synthetic backend outage")
        assert client.get(PREFIX + "/stato", query_string={"case": DEMO_CASE}, base_url=ORIGIN).json == {
            "available": False}
        assert client.get(PREFIX + "/assets/invalid", base_url=ORIGIN).status_code == 404
        with client.get(PREFIX + "/assets/worklet.mjs", base_url=ORIGIN) as response:
            assert response.status_code == 200
        assert client.post(PREFIX + "/vista", data="x" * 257, headers=headers,
                           base_url=ORIGIN).status_code == 413
        store.eval.side_effect = OSError("synthetic Redis outage")
        assert client.post(PREFIX + "/vista", json={"case": DEMO_CASE}, headers=headers,
                           base_url=ORIGIN).status_code == 503
        assert client.post(PREFIX + "/annulla", headers=headers, base_url=ORIGIN).status_code == 404
        headers.update({"X-Lex-View": "A" * 36, "X-Voice-Seq": "1"})
        assert client.post(PREFIX + "/annulla", headers=headers, base_url=ORIGIN).status_code == 404
        assert client.post(PREFIX + "/turno", headers=headers, base_url=ORIGIN).status_code == 415
        store.eval.side_effect = None
        store.eval.return_value = True
        worker.transcribe.return_value = "Prossima udienza"
        worker.synthesize.return_value = b"demo playback"
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            w.writeframes(bytes(48))
        payload = buf.getvalue()
        response = client.post(PREFIX + "/turno", headers=headers, base_url=ORIGIN, data=payload,
                               content_type="audio/wav")
        assert response.status_code == 200, response.data
        worker.transcribe.assert_called_once_with(payload)

        assert client.post(PREFIX + "/annulla", headers=headers, base_url=ORIGIN).status_code == 204
        assert client.post(PREFIX + "/vista", json={"case": "other"}, headers=headers,
                           base_url=ORIGIN).status_code == 404
        assert client.post(PREFIX + "/vista", json={"case": DEMO_CASE}, headers=headers,
                           base_url=ORIGIN).status_code == 201
        assert client.post(PREFIX + "/vista", json={"case": DEMO_CASE},
                           headers={**headers, "X-CSRF-Token": "bad"}, base_url=ORIGIN).status_code == 403
        store.eval.return_value = False
        assert client.post(PREFIX + "/turno", headers=headers, base_url=ORIGIN, data=payload,
                           content_type="audio/wav").status_code == 409
        store.eval.side_effect = [True, False]
        assert client.post(PREFIX + "/turno", headers=headers, base_url=ORIGIN, data=payload,
                           content_type="audio/wav").status_code == 503
