"""Write one expiring pilot enrollment to a pre-verified private directory.

This prepares enrollment only. It never sets the app flag, restarts or speaks.
The operator must resolve the account and verify runtime identity separately.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import stat

_NAME = "enrollment.json"
_TOKEN = re.compile(r"[A-Za-z0-9_-]{1,120}")


class GrantRefused(ValueError):
    """Only coarse operator errors; never print identities or file contents."""


@dataclass(frozen=True)
class VerifiedActor:
    tenant_slug: str
    native_id: str


def prepare_enrollment(control: Path, actor: VerifiedActor, uid: int, gid: int, *, hours: int = 72,
                       now: datetime | None = None) -> datetime:
    if uid <= 0 or gid <= 0 or not 1 <= hours <= 72:
        raise GrantRefused("invalid-runtime-identity-or-ttl")
    if not all(_TOKEN.fullmatch(value) for value in (actor.tenant_slug, actor.native_id)):
        raise GrantRefused("invalid-account-metadata")
    start = now if now is not None else datetime.now(timezone.utc)
    if start.tzinfo is None or start.utcoffset() is None:
        raise GrantRefused("timezone-required")
    start = start.astimezone(timezone.utc).replace(microsecond=0)
    end = start + timedelta(hours=hours)
    payload = json.dumps({
        "tenant_id": actor.tenant_slug, "user_id": actor.native_id,
        "starts_at": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expires_at": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }, separators=(",", ":")).encode("ascii") + b"\n"

    folder = os.open(control, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(folder)
        if info.st_uid != uid or info.st_gid != gid or stat.S_IMODE(info.st_mode) != 0o700:
            raise GrantRefused("control-directory-not-verified")
        try:
            fd = os.open(_NAME, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
        except FileExistsError:
            raise GrantRefused("existing-enrollment-unchanged") from None
        identity = os.fstat(fd)
        try:
            if (identity.st_uid, identity.st_gid) != (uid, gid):
                os.fchown(fd, uid, gid)
            os.fchmod(fd, 0o600)
            if os.write(fd, payload) != len(payload):
                raise GrantRefused("incomplete-enrollment-write")
            os.fsync(fd)
            os.fsync(folder)
        except BaseException:
            after = os.stat(_NAME, dir_fd=folder, follow_symlinks=False)
            if (after.st_dev, after.st_ino) == (identity.st_dev, identity.st_ino):
                os.unlink(_NAME, dir_fd=folder)
            raise
        finally:
            os.close(fd)
    finally:
        os.close(folder)
    return end
