from datetime import datetime, timezone
import unittest

from lex.voice_demo_release import DEMO_CASE, answer_demo_intent, load_demo_grant

START = datetime(2026, 12, 11, 6, tzinfo=timezone.utc)
END = datetime(2026, 12, 12, 6, tzinfo=timezone.utc)
ENROLLMENT = {"tenant_id": "studio-01", "user_id": "owner-1",
              "starts_at": "2026-12-11T06:00:00Z", "expires_at": "2026-12-12T06:00:00Z"}

class DemoReleaseTests(unittest.TestCase):
    def test_requires_explicit_boolean_and_one_exact_entry(self):
        for value in (False, None, "true", 1):
            self.assertIsNone(load_demo_grant(enabled=value, entry=ENROLLMENT))
        for value in (None, {}, [ENROLLMENT], {**ENROLLMENT, "case": "real-case"},
                      {**ENROLLMENT, "user_id": "*"}, {**ENROLLMENT, "tenant_id": "studio×"}):
            self.assertIsNone(load_demo_grant(enabled=True, entry=value))

    def test_expires_and_malformed_windows_fail_closed(self):
        for end in ("2026-12-11T06:00:00Z", "2026-12-15T06:00:00Z", "2026-12-12T06:00:00+01:00",
                    "2026-02-31T06:00:00Z", "2026-12-12"):
            self.assertIsNone(load_demo_grant(enabled=True, entry={**ENROLLMENT, "expires_at": end}))
        grant = load_demo_grant(enabled=True, entry=ENROLLMENT)
        self.assertTrue(grant.permits(session_tenant="studio-01", session_user="owner-1", now=START))
        self.assertFalse(grant.permits(session_tenant="studio-01", session_user="owner-1", now=END))
        self.assertFalse(grant.permits(session_tenant="studio-01", session_user="owner-1", now=START.replace(hour=5)))
        self.assertFalse(grant.permits(session_tenant="studio-01", session_user="owner-1", now=START.replace(tzinfo=None)))

    def test_other_accounts_and_other_tenants_are_not_enrolled(self):
        grant = load_demo_grant(enabled=True, entry=ENROLLMENT)
        for tenant, user in (("", ""), ("studio-01", "owner-2"), ("studio-02", "owner-1"),
                             ("studio-01", "OWNER-1"), ("studio-01", "owner-1×")):
            self.assertFalse(grant.permits(session_tenant=tenant, session_user=user, now=START))

    def test_fixture_only_never_synthesizes_user_supplied_text_or_invents_receipt(self):
        class Worker:
            sent = []
            def synthesize(self, text):
                self.sent.append(text)
                return b"fixture audio"
        w = Worker()
        self.assertIsNone(answer_demo_intent(fixture="real-case", intent="consegna_pec", worker=w))
        self.assertEqual(w.sent, [])
        text, audio = answer_demo_intent(fixture=DEMO_CASE, intent="consegna_pec", worker=w)
        self.assertIn("non una ricevuta di consegna", text)
        self.assertEqual(audio, b"fixture audio")
        request = "Invia l'atto all'indirizzo privato"
        text, _ = answer_demo_intent(fixture=DEMO_CASE, intent=request, worker=w)
        self.assertNotIn(request, text)
        self.assertEqual(w.sent[-1], text)
