"""Timer operativo per la top bar e salvataggio finale nel timesheet."""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ACTIVITY_TYPES = {
    "call",
    "drafting",
    "research",
    "hearing",
    "meeting",
    "email",
    "filing",
    "other",
}
ACTIVE_STATUSES = {"running", "paused"}
_COLONNE_TIMER = (
    "id", "user_id", "username", "id_fascicolo", "id_cliente", "activity_type", "description",
    "started_at", "paused_at", "ended_at", "elapsed_seconds", "status", "timesheet_entry_id",
    "created_at", "updated_at", "dati_json",
)


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso(value: str) -> datetime:
    text = str(value or "").strip()
    if not text:
        return datetime.now(UTC)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


@dataclass
class TimeTrackingTimer:
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    user_id: str = ""
    username: str = ""
    case_id: str = ""
    client_id: str = ""
    activity_type: str = "other"
    description: str = ""
    started_at: str = field(default_factory=utc_now_iso)
    paused_at: str = ""
    ended_at: str = ""
    elapsed_seconds: int = 0
    status: str = "running"
    timesheet_entry_id: str = ""
    discarded: bool = False
    saving: bool = False
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> TimeTrackingTimer:
        data = dict(payload or {})
        data["elapsed_seconds"] = int(data.get("elapsed_seconds", 0) or 0)
        data["activity_type"] = str(data.get("activity_type") or "other")
        if data["activity_type"] not in ACTIVITY_TYPES:
            data["activity_type"] = "other"
        data["status"] = str(data.get("status") or "running")
        if data["status"] not in {"running", "paused", "stopped"}:
            data["status"] = "stopped"
        fields = set(cls.__dataclass_fields__)
        return cls(**{key: value for key, value in data.items() if key in fields})

    def current_elapsed(self, now: datetime | None = None) -> int:
        base = max(0, int(self.elapsed_seconds or 0))
        if self.status != "running":
            return base
        current = now or datetime.now(UTC)
        started = parse_iso(self.started_at)
        delta = int((current - started).total_seconds())
        return max(0, base + delta)


class GestioneTimeTracking:
    """Repository JSON/SQLite per il timer attivo della top bar."""

    def __init__(self, db_path: str = "./timesheet/time_tracking.json", studio_db=None):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._studio_db = studio_db
        self._timers: dict[str, TimeTrackingTimer] = {}
        self._carica()

    def _carica(self, *, rigoroso=False) -> None:
        if self._studio_db is not None:
            rows = self._studio_db.fetchall_readonly("SELECT * FROM time_tracking_timers", ())
            self._timers = {}
            for row in rows:
                try:
                    timer = self._timer_sql(row)
                except (TypeError, ValueError, AttributeError):
                    continue
                self._timers[timer.id] = timer
            return

        if not self.db_path.exists():
            self._timers = {}
            return
        try:
            raw = json.loads(self.db_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            if rigoroso:
                raise
            raw = {}
        values = raw.values() if isinstance(raw, dict) else raw if isinstance(raw, list) else []
        self._timers = {}
        for item in values:
            if not isinstance(item, dict):
                continue
            timer = TimeTrackingTimer.from_dict(item)
            self._timers[timer.id] = timer

    @staticmethod
    def _timer_sql(row):
        colonne = dict(row)
        dati = json.loads(colonne.pop("dati_json") or "{}")
        collegamento_storico = dati.get("timesheet_entry_id") or ""
        dati.update(colonne, case_id=colonne["id_fascicolo"] or "", client_id=colonne["id_cliente"] or "")
        for chiave in ("user_id", "username", "description", "paused_at", "ended_at", "created_at", "updated_at"):
            dati[chiave] = dati[chiave] or ""
        dati["timesheet_entry_id"] = colonne["timesheet_entry_id"] or collegamento_storico
        return TimeTrackingTimer.from_dict(dati)

    def _leggi_timer_sql(self, conn, timer_id):
        lock = " FOR UPDATE" if getattr(self._studio_db, "raw_conn", None) is not None else ""
        row = conn.execute("SELECT * FROM time_tracking_timers WHERE id=?" + lock, (timer_id,)).fetchone()
        return self._timer_sql(row) if row is not None else None

    @staticmethod
    def _scrivi_timer_sql(conn, timer, *, nuovo=False):
        valori = (
            timer.id, timer.user_id or None, timer.username, timer.case_id or None, timer.client_id or None,
            timer.activity_type, timer.description, timer.started_at, timer.paused_at or None, timer.ended_at or None,
            timer.elapsed_seconds, timer.status, timer.timesheet_entry_id or None, timer.created_at, timer.updated_at,
            json.dumps(timer.to_dict(), ensure_ascii=False),
        )
        if nuovo:
            inserito = conn.execute(
                f"INSERT INTO time_tracking_timers ({','.join(_COLONNE_TIMER)}) "
                f"VALUES ({','.join('?' for _ in valori)}) ON CONFLICT DO NOTHING RETURNING id", valori,
            ).fetchone()
            if inserito is None:
                raise RuntimeError("timer_concorrente")
        else:
            campi = ",".join(f"{campo}=?" for campo in _COLONNE_TIMER[1:])
            conn.execute(f"UPDATE time_tracking_timers SET {campi} WHERE id=?", valori[1:] + (timer.id,))

    def _salva(self, timer, precedente=None) -> None:
        if self._studio_db is not None:
            def scrivi(conn, _):
                if precedente is not None and self._leggi_timer_sql(conn, timer.id) != precedente:
                    raise RuntimeError("Timer modificato da un’altra operazione. Riapri il timer.")
                self._scrivi_timer_sql(conn, timer, nuovo=precedente is None)

            try:
                self._studio_db.salva_tabella("time_tracking_timers", [timer.id], scrivi, delete_all=False)
            except Exception:
                self._carica()
                raise
            return
        from pct import cache as _cache
        from pct.sync import FileLock

        with FileLock(str(self.db_path.resolve())):
            self._carica(rigoroso=True)
            if precedente is None:
                if timer.id in self._timers or self.active_for_user(timer.user_id):
                    raise RuntimeError("timer_concorrente")
            elif self.get(timer.id) != precedente:
                raise RuntimeError("Timer modificato da un’altra operazione. Riapri il timer.")
            dati = {key: value.to_dict() for key, value in self._timers.items()}
            dati[timer.id] = timer.to_dict()
            _cache.save(self.db_path, dati)
            self._timers[timer.id] = timer

    def chiudi_con_timesheet(self, timer_id, user_id, timesheet, crea_voce, *, scarta=False, descrizione=None):
        """Memorizza arresto e voce in un unico commit del database dello studio."""
        database = self._studio_db
        if database is None or timesheet._studio_db is not database:
            raise ValueError("Timer e timesheet devono usare lo stesso database dello studio.")
        risultato = None

        def scrivi(conn, _):
            nonlocal risultato
            bind(database, conn)
            timer = self._leggi_timer_sql(conn, timer_id)
            if timer is None:
                raise KeyError("timer_non_trovato")
            if timer.user_id != str(user_id):
                raise PermissionError("timer_non_autorizzato")
            if timer.discarded:
                if not scarta:
                    raise RuntimeError("Il timer è già stato scartato.")
                risultato = (timer, None)
                return

            if timer.timesheet_entry_id:
                if scarta:
                    raise RuntimeError("Il tempo del timer è già stato registrato.")
                voce = timesheet.get(timer.timesheet_entry_id)
                if voce is None:
                    raise RuntimeError("Voce del timer già collegata ma non disponibile.")
                risultato = (timer, voce)
                return

            voce = None
            if timer.status == "stopped":
                # Prima della scrittura atomica poteva restare una voce già
                # creata ma ancora priva di collegamento al timer.
                orfane = []
                for row in conn.execute(
                    "SELECT id,dati_json FROM timesheet_entries WHERE id_utente=? AND origine=?",
                    (timer.user_id, "timer-topbar"),
                ).fetchall():
                    extra = json.loads(row["dati_json"] or "{}")
                    if (extra.get("dati_json") or {}).get("timer_id") == timer.id:
                        orfane.append(row["id"])
                if len(orfane) > 1 or (orfane and scarta):
                    raise RuntimeError("Controlla le voci già registrate per questo timer.")
                if orfane:
                    voce = timesheet.get(orfane[0])
            else:
                if descrizione is not None:
                    timer.description = descrizione
                self._ferma_timer(timer)
            timer.discarded = scarta
            timer.saving = False
            if not scarta:
                voce = voce or crea_voce(timer)
                timer.timesheet_entry_id = voce.id
            self._scrivi_timer_sql(conn, timer)
            risultato = (timer, voce)

        with timesheet.transazione_condivisa() as bind:
            database.salva_tabella("time_tracking_timers", [timer_id], scrivi, delete_all=False)
        self._timers[timer_id] = risultato[0]
        return risultato

    @staticmethod
    def _normalize_activity(activity_type: str) -> str:
        candidate = str(activity_type or "other").strip().lower()
        return candidate if candidate in ACTIVITY_TYPES else "other"

    def active_for_user(self, user_id: str) -> TimeTrackingTimer | None:
        user = str(user_id or "").strip()
        candidates = [
            timer
            for timer in self._timers.values()
            if timer.user_id == user and timer.status in ACTIVE_STATUSES
        ]
        candidates.sort(key=lambda item: item.updated_at or item.started_at, reverse=True)
        return candidates[0] if candidates else None

    def da_registrare_per_utente(self, user_id: str) -> list[TimeTrackingTimer]:
        return [timer for timer in self._timers.values() if timer.user_id == user_id and timer.saving
                and timer.status == "stopped" and not timer.timesheet_entry_id and not timer.discarded]

    def get(self, timer_id: str) -> TimeTrackingTimer | None:
        return self._timers.get(str(timer_id or "").strip())

    def start(
        self,
        *,
        user_id: str,
        username: str = "",
        case_id: str = "",
        client_id: str = "",
        activity_type: str = "other",
        description: str = "",
    ) -> TimeTrackingTimer:
        if self.active_for_user(user_id):
            raise RuntimeError("timer_concorrente")
        now = utc_now_iso()
        timer = TimeTrackingTimer(
            user_id=str(user_id or "").strip(),
            username=str(username or "").strip(),
            case_id=str(case_id or "").strip(),
            client_id=str(client_id or "").strip(),
            activity_type=self._normalize_activity(activity_type),
            description=str(description or "").strip()[:500],
            started_at=now,
            created_at=now,
            updated_at=now,
        )
        self._timers[timer.id] = timer
        self._salva(timer)
        return timer

    def pause(self, timer_id: str, user_id: str) -> TimeTrackingTimer:
        timer = self._owned_timer(timer_id, user_id)
        if timer.status != "running":
            return timer
        precedente = TimeTrackingTimer.from_dict(timer.to_dict())
        now_dt = datetime.now(UTC)
        timer.elapsed_seconds = timer.current_elapsed(now_dt)
        timer.paused_at = now_dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")
        timer.status = "paused"
        timer.updated_at = timer.paused_at
        self._salva(timer, precedente)
        return timer

    def resume(self, timer_id: str, user_id: str) -> TimeTrackingTimer:
        timer = self._owned_timer(timer_id, user_id)
        if timer.status != "paused":
            return timer
        precedente = TimeTrackingTimer.from_dict(timer.to_dict())
        now = utc_now_iso()
        timer.started_at = now
        timer.paused_at = ""
        timer.status = "running"
        timer.updated_at = now
        self._salva(timer, precedente)
        return timer

    def stop(self, timer_id: str, user_id: str) -> TimeTrackingTimer:
        timer = self._owned_timer(timer_id, user_id)
        if timer.status == "stopped":
            return timer
        precedente = TimeTrackingTimer.from_dict(timer.to_dict())
        self._ferma_timer(timer)
        self._salva(timer, precedente)
        return timer

    def ferma_per_registrazione(self, timer_id, user_id, *, scarta=False, descrizione=None):
        timer = self._owned_timer(timer_id, user_id)
        if timer.status == "stopped":
            if timer.discarded != scarta and (timer.discarded or scarta):
                raise RuntimeError("Il timer è già stato chiuso con una decisione diversa.")
            return timer
        precedente = TimeTrackingTimer.from_dict(timer.to_dict())
        if descrizione is not None:
            timer.description = descrizione
        self._ferma_timer(timer)
        timer.discarded = scarta
        timer.saving = not scarta
        self._salva(timer, precedente)
        return timer

    @staticmethod
    def _ferma_timer(timer):
        now_dt = datetime.now(UTC)
        timer.elapsed_seconds = timer.current_elapsed(now_dt)
        timer.ended_at = now_dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")
        timer.paused_at = ""
        timer.status = "stopped"
        timer.updated_at = timer.ended_at

    def aggiorna(
        self,
        timer_id: str,
        user_id: str,
        *,
        description: str | None = None,
        case_id: str | None = None,
        client_id: str | None = None,
        activity_type: str | None = None,
    ) -> TimeTrackingTimer:
        """Corregge descrizione, collegamenti o tipo di un timer non ancora fermato."""

        timer = self._owned_timer(timer_id, user_id)
        if timer.status == "stopped":
            return timer
        precedente = TimeTrackingTimer.from_dict(timer.to_dict())
        if description is not None:
            timer.description = str(description or "").strip()[:500]
        if case_id is not None:
            timer.case_id = str(case_id or "").strip()
        if client_id is not None:
            timer.client_id = str(client_id or "").strip()
        if activity_type is not None:
            timer.activity_type = self._normalize_activity(activity_type)
        timer.updated_at = utc_now_iso()
        self._salva(timer, precedente)
        return timer

    def collega_timesheet(self, timer_id: str, user_id: str, entry_id: str) -> TimeTrackingTimer:
        timer = self._owned_timer(timer_id, user_id)
        precedente = TimeTrackingTimer.from_dict(timer.to_dict())
        timer.timesheet_entry_id = str(entry_id or "").strip()
        timer.saving = False
        timer.updated_at = utc_now_iso()
        self._salva(timer, precedente)
        return timer

    def _owned_timer(self, timer_id: str, user_id: str) -> TimeTrackingTimer:
        timer = self.get(timer_id)
        if timer is None:
            raise KeyError("timer_non_trovato")
        if timer.user_id != str(user_id or "").strip():
            raise PermissionError("timer_non_autorizzato")
        return timer
