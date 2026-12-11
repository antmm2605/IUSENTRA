from io import BytesIO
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
                            expected_origin=ORIGIN, worker_ready=lambda: self.ready)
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
