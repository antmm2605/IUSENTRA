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
            ):
                with self.subTest(phrase=phrase):
                    self.assertEqual(turn(phrase), canonical)
            self.assertIn("alle 10:30", turn("Scusi, invece quando c’è la prossima udienza?").text)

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
