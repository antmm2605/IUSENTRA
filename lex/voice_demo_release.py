"""Release policy for the opt-in Lex demo. No routes, accounts or archive I/O."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hmac import compare_digest
import re
from typing import Protocol

DEMO_CASE = "demo-lex-voce"
MAX_GRANT = timedelta(hours=72)
_ID = re.compile(r"[A-Za-z0-9_-]{1,120}", re.ASCII)
_UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", re.ASCII)
_STARTED = "La prova riguarda solo un fascicolo dimostrativo. Puoi chiedermi dell'udienza o della PEC."
_FIXTURE_RESPONSES = {
    "prossima_udienza": "Nel fascicolo dimostrativo l'udienza è il 18 gennaio 2027 alle dieci e trenta.",
    "consegna_pec": "Nel fascicolo dimostrativo risulta l'accettazione della PEC, ma non una ricevuta di consegna.",
}
_REQUIRED = frozenset({"tenant_id", "user_id", "starts_at", "expires_at"})


@dataclass(frozen=True)
class DemoGrant:
    tenant_id: str
    user_id: str
    starts_at: datetime
    expires_at: datetime

    def permits(self, *, session_tenant: str, session_user: str, now: datetime) -> bool:
        """Only native authenticated context goes here, never request-body identity."""
        if (not _valid_id(session_tenant) or not _valid_id(session_user)
                or not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None):
            return False
        return (
            self.starts_at <= now < self.expires_at
            and compare_digest(self.tenant_id, session_tenant)
            and compare_digest(self.user_id, session_user)
        )


def _valid_id(value: object) -> bool:
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _parse_utc(value: object) -> datetime | None:
    if not isinstance(value, str) or not _UTC.fullmatch(value):
        return None
    try:
        return datetime.fromisoformat(value[:-1]).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def load_demo_grant(*, enabled: object, entry: object) -> DemoGrant | None:
    """Load precisely one bounded enrollment from trusted deployment configuration."""
    if enabled is not True or not isinstance(entry, dict) or entry.keys() != _REQUIRED:
        return None
    tenant_id, user_id = entry["tenant_id"], entry["user_id"]
    start, end = _parse_utc(entry["starts_at"]), _parse_utc(entry["expires_at"])
    if (not _valid_id(tenant_id) or not _valid_id(user_id)
            or start is None or end is None or not timedelta(0) < end - start <= MAX_GRANT):
        return None
    return DemoGrant(tenant_id, user_id, start, end)


class _SynthesisWorker(Protocol):
    def synthesize(self, text: str) -> bytes: ...


def answer_demo_intent(*, fixture: str, intent: str, worker: _SynthesisWorker) -> tuple[str, bytes] | None:
    """Never look up a case or speak caller-supplied text. Input intent is classified locally."""
    if fixture != DEMO_CASE:
        return None
    answer = _FIXTURE_RESPONSES.get(intent, _STARTED)
    return answer, worker.synthesize(answer)
