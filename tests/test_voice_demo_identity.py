from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from lex.voice_demo_identity import authenticated_demo_owner
from lex.voice_demo_release import load_demo_grant


class NativeDemoIdentityTests(unittest.TestCase):
    def setUp(self):
        now = datetime.now(timezone.utc)
        self.grant = load_demo_grant(enabled=True, entry={
            "tenant_id": "studio-01", "user_id": "owner-1",
            "starts_at": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "expires_at": (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        })
        self.actor = SimpleNamespace(id="owner-1", tenant_slug="studio-01", username="fake")
        self.allowed = {"ai.usa", "fascicoli.leggi"}

    def scope(self, *, secure=True, multi=True, tenant="studio-01", current=None, has_context=True, valid_tenant=True):
        current = current or self.actor
        resolved = SimpleNamespace(user=current, user_id=str(getattr(current, "id", current.username)),
                                   source="flask", multi_tenant=multi, tenant_context_available=valid_tenant,
                                   tenant_id=tenant, has_permission=self.allowed.__contains__)
        return patch.dict("sys.modules", {
            "flask": SimpleNamespace(g={"utente_corrente": current}, has_request_context=lambda: has_context,
                                     request=SimpleNamespace(is_secure=secure)),
            "lex.operational_knowledge.permission_guard": SimpleNamespace(resolve_query_context=lambda **_: resolved),
        })

    def test_exact_native_identity_over_https_only(self):
        self.assertIsNone(authenticated_demo_owner(None))
        with self.scope():
            self.assertEqual(authenticated_demo_owner(self.grant), ("studio-01", "owner-1"))
        for kwargs in ({"secure": False}, {"multi": False}, {"tenant": "other"},
                       {"has_context": False}, {"valid_tenant": False},
                       {"current": SimpleNamespace(username="owner-1", tenant_slug="studio-01")}):
            with self.scope(**kwargs):
                self.assertIsNone(authenticated_demo_owner(self.grant))

    def test_enrollment_cannot_override_normal_role_permissions(self):
        self.allowed.remove("ai.usa")
        with self.scope():
            self.assertIsNone(authenticated_demo_owner(self.grant))
