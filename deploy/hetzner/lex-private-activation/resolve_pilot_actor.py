"""Resolve one trial participant from verified on-host metadata.

No passwords, email, records, or values are printed. The enrollment writer is
deliberately separate from this read-only resolver.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
import sqlite3

_ID = re.compile(r"[A-Za-z0-9_-]{1,120}")
_ROLES = {"AMMINISTRATORE", "AVVOCATO"}


class EnrollmentNotVerified(ValueError):
    """Contains a constant status only, never a private path or identity."""


@dataclass(frozen=True)
class VerifiedPilotActor:
    tenant_slug: str
    native_id: str


def _identity(value: object) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise EnrollmentNotVerified("invalid-identifier")
    return value


def _bound_path(root: Path, candidate: Path) -> Path:
    base = root.resolve(strict=True)
    real = candidate.resolve(strict=True)
    if real == base or not real.is_relative_to(base):
        raise EnrollmentNotVerified("outside-data-root")
    return real


def resolve_participant(*, root: Path, index: Path, username: str) -> VerifiedPilotActor:
    login = _identity(username.strip().lower())
    try:
        index = _bound_path(root, index)
        if not index.is_file() or index.stat().st_size > 4_000_000:
            raise EnrollmentNotVerified("index-unavailable")
        payload = json.loads(index.read_text(encoding="utf-8"))
        users, conflicts = payload.get("users"), payload.get("conflicts")
        if not isinstance(users, dict) or not isinstance(conflicts, list):
            raise EnrollmentNotVerified("index-malformed")
        if any(isinstance(c, dict) and c.get("key") == login for c in conflicts):
            raise EnrollmentNotVerified("ambiguous")
        member = users.get(login)
        if (not isinstance(member, dict) or member.get("username") != login
                or member.get("attivo") is not True or member.get("ruolo") not in _ROLES):
            raise EnrollmentNotVerified("no-eligible-account")
        tenant, native_id = map(_identity, (member.get("tenant_slug"), member.get("user_id")))
        storage = _identity(member.get("tenant_storage_key") or tenant)
        home = _bound_path(root, root / "tenants" / storage)
        approved_auth = _bound_path(root, home / "auth" / "utenti.json")
        if Path(str(member.get("auth_db") or "")).resolve(strict=True) != approved_auth:
            raise EnrollmentNotVerified("tenant-storage-mismatch")

        # Corroborate the exact active actor against declared tenant storage.
        # Read only metadata columns with SQLite opened in read-only mode.
        db = _bound_path(root, home / "studio.db")
        with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=1) as conn:
            rows = conn.execute(
                "SELECT id, username, ruolo, attivo, tenant_slug FROM utenti "
                "WHERE username = ? COLLATE NOCASE LIMIT 2", (login,)
            ).fetchall()
        if rows != [(native_id, login, member["ruolo"], 1, tenant)]:
            raise EnrollmentNotVerified("authoritative-account-not-matched")
    except EnrollmentNotVerified:
        raise
    except (OSError, sqlite3.Error, TypeError, ValueError, AttributeError):
        raise EnrollmentNotVerified("read-only-corroboration-unavailable") from None
    return VerifiedPilotActor(tenant, native_id)
