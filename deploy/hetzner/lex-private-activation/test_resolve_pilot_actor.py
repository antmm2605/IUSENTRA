import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from resolve_pilot_actor import EnrollmentNotVerified, resolve_participant


class PilotActorTests(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.index = self.root / "tenant_user_directory.json"
        home = self.root / "tenants" / "pilot-a"
        (home / "auth").mkdir(parents=True)
        self.auth = home / "auth" / "utenti.json"
        self.auth.touch()
        self.db = home / "studio.db"
        with sqlite3.connect(self.db) as c:
            c.execute("CREATE TABLE utenti (id, username, ruolo, attivo, tenant_slug, password_hash)")
            c.execute("INSERT INTO utenti VALUES (?, ?, ?, ?, ?, ?)",
                      ("actor-id", "admin", "AMMINISTRATORE", 1, "pilot-a", "not read"))
        self.record = dict(user_id="actor-id", username="admin", ruolo="AMMINISTRATORE",
                           attivo=True, tenant_slug="pilot-a", auth_db=str(self.auth))

    def resolve(self, conflicts=()):
        self.index.write_text(json.dumps({"users": {"admin": self.record}, "conflicts": list(conflicts)}))
        return resolve_participant(root=self.root, index=self.index, username="admin")

    def test_exact_native_identity_bound_to_selected_tenant(self):
        actor = self.resolve()
        self.assertEqual((actor.native_id, actor.tenant_slug), ("actor-id", "pilot-a"))

    def test_duplicate_and_global_role_fail_closed(self):
        with self.assertRaisesRegex(EnrollmentNotVerified, "^ambiguous$"):
            self.resolve([{"key": "admin", "kind": "username"}])
        self.record["ruolo"] = "SUPERADMIN"
        with self.assertRaisesRegex(EnrollmentNotVerified, "^no-eligible-account$"):
            self.resolve()

    def test_index_staleness_and_missing_sql_corroboration_fail_closed(self):
        with sqlite3.connect(self.db) as c:
            c.execute("UPDATE utenti SET attivo = 0")
        with self.assertRaisesRegex(EnrollmentNotVerified, "^authoritative-account-not-matched$"):
            self.resolve()
        self.db.unlink()
        with self.assertRaisesRegex(EnrollmentNotVerified, "^read-only-corroboration-unavailable$"):
            self.resolve()
