from datetime import datetime, timezone
import json
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest

from prepare_enrollment import GrantRefused, VerifiedActor, prepare_enrollment


@unittest.skipIf(os.geteuid() == 0 or os.getegid() == 0, "tests run with synthetic unprivileged owner")
class EnrollmentWriterTests(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.control = Path(d.name)
        self.uid, self.gid = os.geteuid(), os.getegid()
        self.actor = VerifiedActor("fictional-tenant", "fixture-actor")

    def test_exact_identity_ownership_mode_and_ttl(self):
        now = datetime(2026, 12, 11, 8, tzinfo=timezone.utc)
        self.assertEqual(prepare_enrollment(self.control, self.actor, self.uid, self.gid, now=now).day, 14)
        target = self.control / "enrollment.json"
        report = json.loads(target.read_text())
        self.assertEqual(report["user_id"], "fixture-actor")
        self.assertEqual(report["expires_at"], "2026-12-14T08:00:00Z")
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)

    def test_existing_grant_is_not_rewritten(self):
        target = self.control / "enrollment.json"
        target.write_text("unchanged")
        with self.assertRaisesRegex(GrantRefused, "^existing-enrollment-unchanged$"):
            prepare_enrollment(self.control, self.actor, self.uid, self.gid)
        self.assertEqual(target.read_text(), "unchanged")

    def test_wrong_directory_mode_and_unbounded_ttl_refused(self):
        self.control.chmod(0o750)
        with self.assertRaisesRegex(GrantRefused, "^control-directory-not-verified$"):
            prepare_enrollment(self.control, self.actor, self.uid, self.gid)
        with self.assertRaisesRegex(GrantRefused, "^invalid-runtime-identity-or-ttl$"):
            prepare_enrollment(self.control, self.actor, self.uid, self.gid, hours=73)
