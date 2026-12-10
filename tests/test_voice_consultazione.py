"""Synthetic Flask request with the real Lex appointment/access functions."""
from datetime import date, datetime
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch, Mock
from zoneinfo import ZoneInfo

from flask import Flask, g
from lex.voice_consultazione import consulta_trascrizione_voce, consulta_voce


def module(name, **values):
    value = ModuleType(name)
    for k, v in values.items():
        setattr(value, k, v)
    return value


class VoiceConsultazioneTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(LEX_VOICE_READONLY_PILOT=True, LEX_VOICE_SYNTHETIC_TENANTS=("demo-a", "demo-b"), MULTI_TENANT=True)
        self.permissions = {"ai.usa", "fascicoli.leggi", "agenda.leggi", "messaggi.leggi"}
        self.case = SimpleNamespace(id="A17", id_cliente="client-a")
        self.hidden = SimpleNamespace(id="H1", id_cliente="not-shared")
        self.data = {"demo-a": {"A17": self.case, "H1": self.hidden}, "demo-b": {"B24": SimpleNamespace(id="B24", id_cliente="client-b")}}
        self.alfa = Mock(side_effect=lambda: self.data[g.tenant.slug])
        self.repo_factory = Mock(side_effect=lambda **kw: SimpleNamespace(
            tenant_id=g.tenant.slug, get_presidio=lambda i: self.presidia.get(i)))
        self.presidia = {"n-good": {"fascicolo_id": "A17", "channel": "pec"}, "n-other": {"fascicolo_id": "B24", "channel": "pec"}}
        self.rows = [{"required":True, "sent_message_id":"s1", "rac_status":"received", "rac_message_id":"a1"}]
        self.details = Mock(side_effect=lambda repo, nid: (self.presidia[nid], [], self.rows))
        self.serialized = [
            {"id":"p","dateIso":"2027-01-17","title":"Udienza passata","type":"UDIENZA","time":"10:45"},
            {"id":"f2","dateIso":"2027-01-18","title":"Udienza successiva","type":"UDIENZA","time":"11:45"},
            {"id":"f1","dateIso":"2027-01-18","title":"Udienza anteriore","type":"UDIENZA","time":"10:30"},
        ]
        self.visibility = Mock(side_effect=lambda id_: id_ != "not-shared")
        self.modules = {
            "web.helpers": module("web.helpers", get_fascicoli=self.alfa, get_agenda=lambda:None),
            "web.services.clienti_visibilita": module("web.services.clienti_visibilita", cliente_visibile=self.visibility),
            "web.services.notification_presidia_runtime": module("web.services.notification_presidia_runtime", build_notification_presidio_repository=self.repo_factory),
            "web.services.notification_presidia_payloads": module("web.services.notification_presidia_payloads", _detail_rows=self.details),
            "web.services.react_fascicoli_bridge": module("web.services.react_fascicoli_bridge",
                _appointments=lambda apps:self.serialized,
                _agenda_for_fascicolo=lambda *a, **k:[],
                _enum_value=lambda v:v),
            "pct.ora_italiana": module("pct.ora_italiana", oggi_roma=lambda:date(2027,1,18)),
        }
        self.scope_patch = patch.dict("sys.modules", self.modules)
        self.scope_patch.start()
        self.addCleanup(self.scope_patch.stop)
        self.clock = patch("lex.voice_consultazione._now_rome", return_value=datetime(2027,1,18,8,tzinfo=ZoneInfo("Europe/Rome")))
        self.now = self.clock.start()
        self.addCleanup(self.clock.stop)

    def call(self, kind, case="A17", notice="n-good", tenant="demo-a", login=True):
        with self.app.test_request_context("/synthetic"):
            g.tenant = SimpleNamespace(slug=tenant)
            if login:
                g.utente_corrente = SimpleNamespace(id="u1", ha_permesso=self.permissions.__contains__)
            return consulta_voce(intent=kind, selected_case=case, selected_presidio=notice)

    def test_voice_commands_never_choose_case_or_dispatch_writes(self):
        with self.app.test_request_context("/synthetic"):
            g.tenant = SimpleNamespace(slug="demo-a")
            g.utente_corrente = SimpleNamespace(id="u1", ha_permesso=self.permissions.__contains__)
            def turn(phrase):
                return consulta_trascrizione_voce(phrase, selected_case="A17", selected_presidio="n-good")
            self.assertEqual(turn("Invia la PEC.").status, "unsupported")
            self.assertEqual(turn("Quando ho la prossima udienza del fascicolo B24?").status, "unsupported")
            self.alfa.assert_not_called()
            self.assertIn("alle 10:30",turn("Quando ho la prossima udienza?").text)
            self.assertIn("non posso confermare",turn("La PEC è stata consegnata?").text.casefold())

    def test_spoken_correction_stays_within_the_two_read_only_intents(self):
        with self.app.test_request_context("/synthetic"):
            g.tenant = SimpleNamespace(slug="demo-a")
            g.utente_corrente = SimpleNamespace(id="u1", ha_permesso=self.permissions.__contains__)
            def turn(phrase):
                return consulta_trascrizione_voce(phrase, selected_case="A17", selected_presidio="n-good")
            for phrase in (
                "No, aspetti… invia la PEC.",
                "Senti, se non è stata consegnata la PEC, inviala.",
                "No, aspetti… per la PEC, è stata consegnata nel fascicolo B24?",
                "No, la PEC non è stata consegnata.",
                "Quando ho la prossima udienza? Invia la PEC.",
            ):
                with self.subTest(phrase=phrase):
                    self.assertEqual(turn(phrase).status, "unsupported")
            for phrase in ("Senti, e la PEC?", "No, aspetti… e l’udienza?", "È stata consegnata?"):
                with self.subTest(phrase=phrase):
                    self.assertEqual(turn(phrase).status, "clarify")
            self.alfa.assert_not_called()
            self.repo_factory.assert_not_called()
            canonical = turn("La PEC è stata consegnata?")
            self.assertEqual(canonical.status, "unverified")
            for phrase in (
                "No, aspetti… per la PEC, è stata consegnata?",
                "Senti, invece è stata consegnata la PEC?",
                "La piaccia è stata consegnata",
                "No, aspetti. Per la pecca, è stata consegnata?",
                "La P.E.C. è stata consegnata?",
                "No aspetti, per la pieci è stata consegnata",
                "La posta elettronica certificata è stata consennata.",
            ):
                with self.subTest(phrase=phrase):
                    self.assertEqual(turn(phrase), canonical)
            self.assertIn("alle 10:30", turn("Scusi, invece quando c’è la prossima udienza?").text)
            self.assertIn("alle 10:30", turn("Quando là, prossima udienza.").text)
            self.assertEqual(turn("Quando là prossima udienza, invia la PEC.").status, "unsupported")

    def test_audio_bridge_rejects_case_switch_before_synthesis_or_delivery(self):
        from lex.voice_audio_pilot import audio_to_lex, PilotUnavailable, Superseded
        selection = ["A17", "n-good"]
        worker = Mock()
        worker.transcribe.return_value = "No, aspetti… per la PEC, è stata consegnata?"
        worker.synthesize.return_value = b"fixture-wav"
        earlier = True
        def call():
            return audio_to_lex(wav=b"x" * 100, worker=worker,
                                selection=lambda:tuple(selection), current=lambda:earlier)
        with self.app.test_request_context("/synthetic"):
            g.tenant = SimpleNamespace(slug="demo-a")
            with self.assertRaises(PilotUnavailable):
                call()
            worker.transcribe.assert_not_called()
            g.utente_corrente = SimpleNamespace(id="u1", ha_permesso=self.permissions.__contains__)
            reply = call()
            self.assertIn("non posso confermare", reply.answer.text.casefold())
            self.assertEqual(reply.wave, b"fixture-wav")
            self.assertGreaterEqual(reply.elapsed_ms["total"], 0)

            def switched_before_answer(audio):
                selection[0] = "B24"
                return worker.transcribe.return_value

            worker.synthesize.reset_mock()
            worker.transcribe.side_effect = switched_before_answer
            self.alfa.reset_mock()
            with self.assertRaises(Superseded):
                call()
            self.alfa.assert_not_called()
            worker.synthesize.assert_not_called()

            selection[0] = "A17"
            worker.transcribe.side_effect = None
            def switched_after_synthesis(text):
                selection[0] = "B24"
                return b"stale-wav"
            worker.synthesize.side_effect = switched_after_synthesis
            with self.assertRaises(Superseded):
                call()

            earlier = False
            worker.transcribe.reset_mock()
            with self.assertRaises(Superseded):
                call()
            worker.transcribe.assert_not_called()

    def test_private_http_turn_uses_session_and_ignores_submitted_record(self):
        # Test-only route: never registered in the product. Exercise Flask's
        # signed session + request dispatch before touching the speech worker.
        from flask import jsonify, request, session
        from lex.voice_audio_pilot import audio_to_lex, PilotUnavailable

        self.app.secret_key = "synthetic-tests-only-not-deployable"
        worker = Mock()
        worker.transcribe.return_value = "Quando ho la prossima udienza?"
        worker.synthesize.return_value = b"fixture-wav"

        @self.app.before_request
        def principal():
            if session.get("studio") in ("demo-a", "demo-b"):
                g.tenant = SimpleNamespace(slug=session["studio"])
                g.utente_corrente = SimpleNamespace(id="u1", ha_permesso=self.permissions.__contains__)

        @self.app.post("/internal-test/turn")
        def route():
            try:
                reply = audio_to_lex(
                    wav=request.get_data(), worker=worker,
                    selection=lambda:(session.get("case", ""), ""),
                    current=lambda:True,
                )
            except PilotUnavailable:
                return "", 403
            return jsonify(text=reply.answer.text)

        with self.app.test_client() as client:
            def post(record):
                return client.post("/internal-test/turn", data=b"x" * 100,
                                   content_type="audio/wav", headers={"X-Case":record})
            self.assertEqual(post("A17").status_code, 403)
            worker.transcribe.assert_not_called()
            with client.session_transaction() as f:
                f.update(studio="demo-a", case="A17")
            self.assertIn("alle 10:30", post("B24").json["text"])
            with client.session_transaction() as f:
                f["case"] = "B24"
            foreign = post("A17").json
            with client.session_transaction() as f:
                f["case"] = "MISSING"
            self.assertEqual(post("A17").json, foreign)

    def test_offline_audio_smoke_when_enabled(self):
        import io
        import os
        from pathlib import Path
        import subprocess
        import tempfile
        from threading import Thread
        import wave

        if os.environ.get("REQUIRE_REAL_LEX_VOICE") != "1":
            self.skipTest("Offline model smoke runs only in the isolated model container")
        from audio_ipc import AudioClient, AudioServer
        from lex.voice_audio_pilot import audio_to_lex
        from server import Speech

        speech = Speech()
        speakers = [
            ("Quando ho la prossima udienza?", "A17", "alle 10:30"),
            ("La PEC è stata consegnata?", "A17", "non posso confermare"),
            ("No, aspetti. Per la PEC, è stata consegnata?", "A17", "non posso confermare"),
            ("La posta elettronica certificata è stata consegnata?", "A17", "non posso confermare"),
            ("Quando ho la prossima udienza?", "B24", "Non trovo un fascicolo consultabile"),
            ("Quando ho la prossima udienza?", "MISSING", "Non trovo un fascicolo consultabile"),
        ]
        # Produce fixture WAVs first: the timed worker only handles test turns.
        fixtures = []
        for spoken, case, expected in speakers:
            raw = subprocess.check_output(
                ["ffmpeg", "-v", "error", "-i", "pipe:0", "-ac", "1",
                 "-ar", "16000", "-f", "s16le", "pipe:1"],
                input=speech.synth(spoken, fixture=True),
            )
            buf = io.BytesIO()
            with wave.open(buf, "wb") as file:
                file.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                file.writeframes(raw)
            fixtures.append((buf.getvalue(), spoken, case, expected))

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "audio.sock"
            with AudioServer(path, speech) as service:
                thread = Thread(target=service.serve_forever)
                thread.start()
                class Probe(AudioClient):
                    def transcribe(self, audio):
                        self.last = super().transcribe(audio)
                        return self.last
                worker = Probe(path)
                try:
                    denied = []
                    for audio, spoken, case, expected in fixtures:
                        with self.subTest(question=spoken, case=case), self.app.test_request_context("/synthetic"):
                            g.tenant = SimpleNamespace(slug="demo-a")
                            g.utente_corrente = SimpleNamespace(id="u1", ha_permesso=self.permissions.__contains__)
                            reply = audio_to_lex(wav=audio, worker=worker,
                                      selection=lambda:(case, "n-good"), current=lambda:True)
                            beam = speech.beam_size
                            print(f"synthetic beam={beam} {case} {spoken!r}: {reply.elapsed_ms}; transcript={worker.last!r}", flush=True)
                            self.assertIn(expected.casefold(), reply.answer.text.casefold())
                            self.assertTrue(reply.wave.startswith(b"RIFF"))
                            if case != "A17":
                                denied.append(reply.answer)
                    self.assertEqual(len(denied), 2)
                    self.assertEqual(*denied)
                finally:
                    service.shutdown()
                    thread.join(3)

    def test_product_voice_gateway_off_unless_private_explicit_mode(self):
        from lex.voice_routes import register_voice_pilot_routes

        self.assertFalse(register_voice_pilot_routes(self.app, worker=Mock()))
        self.assertEqual(self.app.test_client().get("/api/assistente/voce/stato").status_code, 404)
        other = Flask("not-private-single-worker")
        other.config.update(LEX_VOICE_READONLY_PILOT=True, LEX_VOICE_PRIVATE_UAT=True, LEX_VOICE_UAT_WORKERS=2)
        self.assertFalse(register_voice_pilot_routes(other, worker=Mock()))

    def test_private_product_gateway_checks_permissions_csrf_and_navigation(self):
        from flask import session
        from lex.voice_routes import register_voice_pilot_routes

        self.app.secret_key = "isolated-gateway-acceptance"
        self.app.config.update(LEX_VOICE_PRIVATE_UAT=True, LEX_VOICE_UAT_WORKERS=1)
        worker = Mock()
        worker.transcribe.return_value = "Quando ho la prossima udienza?"
        worker.synthesize.return_value = b"fixture-wav"

        @self.app.before_request
        def principal():
            tenant = session.get("synthetic-studio")
            if tenant:
                g.tenant = SimpleNamespace(slug=tenant)
                g.utente_corrente = SimpleNamespace(id="u1", ha_permesso=self.permissions.__contains__)

        self.assertTrue(register_voice_pilot_routes(self.app, worker=worker))
        with self.app.test_client() as client:
            def post(path, *, token=None, seq="1", csrf="synthetic-csrf", origin="http://localhost", **kwargs):
                return client.post("/api/assistente/voce/" + path,
                                  headers={"Origin":origin,"X-CSRF-Token":csrf,"X-Lex-View":token or "",
                                           "X-Voice-Seq":seq,"X-Voice-Case":"B24"}, **kwargs)

            self.assertEqual(post("vista", json={"case":"A17"}).status_code, 404)
            with client.session_transaction() as f:
                f.update({"synthetic-studio":"demo-a", "_csrf_token":"synthetic-csrf"})
            self.assertEqual(post("vista", json={"case":"A17"}, csrf="wrong").status_code, 403)
            self.assertEqual(post("vista", json={"case":"A17"}, origin="https://outside.invalid").status_code, 403)
            token = post("vista", json={"case":"A17","notice":"n-good"}).json["view"]
            self.assertEqual(post("annulla", token=token, seq="3").status_code, 204)
            self.assertEqual(post("turno", token=token, seq="2", data=b"x"*100, content_type="audio/wav").status_code, 409)
            worker.transcribe.assert_not_called()
            self.assertIn("alle 10:30", post("turno", token=token, seq="3", data=b"x"*100,
                                           content_type="audio/wav").json["text"])
            self.assertEqual(post("vista", token=token, json={"case":"B24"}).status_code,
                             post("vista", json={"case":"MISSING"}).status_code)
            self.assertEqual(post("turno", token=token, seq="4", data=b"x"*100, content_type="audio/wav").status_code, 404)
            token = post("vista", json={"case":"A17"}).json["view"]
            with client.session_transaction() as f:
                f["synthetic-studio"] = "demo-b"
            self.assertEqual(post("turno", token=token, seq="1", data=b"x"*100, content_type="audio/wav").status_code, 404)
            self.assertEqual(worker.transcribe.call_count, 1)

    def test_denies_before_any_lookup(self):
        self.assertEqual(self.call("prossima_udienza",login=False).status,"disabled")
        self.assertEqual(self.call("prossima_udienza",tenant="real-looking-tenant").status,"disabled")
        self.permissions.remove("agenda.leggi")
        self.assertEqual(self.call("prossima_udienza").status,"denied")
        self.assertEqual(self.call("invia_pec").status,"unsupported")
        self.alfa.assert_not_called()
        self.repo_factory.assert_not_called()

    def test_foreign_hidden_and_missing_are_indistinguishable(self):
        answers = [self.call("prossima_udienza", case=f) for f in ("B24","MISSING","H1")]
        self.assertEqual(answers[0],answers[1])
        self.assertEqual(answers[0],answers[2])
        self.assertIsNone(answers[0].source_path)

    def test_hearing_read_only_source(self):
        result = self.call("prossima_udienza")
        self.assertIn("18 gennaio 2027 alle 10:30", result.text)
        self.assertEqual(result.source_path, "/fascicoli/A17#udienze")
        self.assertNotIn("10:45", result.text)

    def test_already_passed_hearing_today_is_not_next(self):
        self.now.return_value = datetime(2027,1,18,11,tzinfo=ZoneInfo("Europe/Rome"))
        self.assertIn("alle 11:45", self.call("prossima_udienza").text)

    def test_acceptance_is_not_delivery_and_reject_wrong_case_notice(self):
        result = self.call("consegna_pec")
        self.repo_factory.assert_called_once_with(read_only=True)
        self.assertIn("non una ricevuta di consegna", result.text)
        self.assertEqual("unverified",result.status)
        self.details.reset_mock()
        self.assertEqual(self.call("consegna_pec",notice="n-other"),self.call("consegna_pec",notice="n-missing"))
        self.details.assert_not_called()

    def test_partial_or_discordant_recipient_proofs(self):
        self.rows.append({"required":True, "sent_message_id":"s1","delivery_status":"delivered","rdac_message_id":"d1"})
        result = self.call("consegna_pec")
        self.assertEqual(result.status,"partial")
        self.assertIn("1 di 2", result.text)
        self.rows[0]["failure_reason"] = "ricevute_discordanti:fixture"
        self.assertEqual(self.call("consegna_pec").status,"unverified")

    def test_repo_tenant_mismatch(self):
        self.repo_factory.side_effect = None
        self.repo_factory.return_value = SimpleNamespace(tenant_id="demo-b")
        self.assertEqual(self.call("consegna_pec").status,"unverified")
        self.details.assert_not_called()


if __name__ == "__main__":
    unittest.main()
