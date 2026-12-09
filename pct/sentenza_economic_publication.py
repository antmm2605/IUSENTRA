"""Consegne economiche persistenti nelle tabelle esistenti, senza nuove estrazioni."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json

from pct.sync import FileLock

_ACTIVE = ContextVar("economic_publication_connection", default=None)


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def revision(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def publication_key(tenant, kind, source, source_revision):
    return "sea_delivery_" + revision([str(tenant), str(kind), str(source), str(source_revision)])


class SourcePublicationChanged(RuntimeError):
    """L'audit è cambiato prima di completare la consegna."""


class BorrowedConnection:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def __getattr__(self, name):
        if name in {"commit", "rollback", "close"}:
            raise RuntimeError("La transazione appartiene alla pubblicazione economica.")
        return getattr(self.connection, name)


def active_connection(repository):
    current = _ACTIVE.get()
    return BorrowedConnection(current[1]) if current and current[0] is repository else None


@contextmanager
def atomic_publication(repository, tenant, audit=None):
    """Stesse connessioni per audit, eventi e ricevuta; il log firmato resta idempotente."""
    current = _ACTIVE.get()
    if current:
        if current[0] is not repository:
            raise RuntimeError("Pubblicazione economica annidata su un altro repository.")
        yield current[1]
        return
    with repository.connection() as connection:
        if repository.backend_kind != "postgres" and not connection.in_transaction:
            connection.execute("BEGIN IMMEDIATE")
        if audit is not None:
            lock = " FOR UPDATE" if repository.backend_kind == "postgres" else ""
            row = connection.execute(
                "SELECT audit_json,document_hash_sha256,fascicolo_id FROM sentenza_economic_audits "
                "WHERE tenant_id=? AND id=?" + lock, (str(tenant), audit["id"])).fetchone()
            if (not row or str(row["fascicolo_id"]) != str(audit["fascicolo_id"])
                    or str(row["document_hash_sha256"]) != str(audit["document_hash_sha256"])
                    or revision(json.loads(row["audit_json"])) != revision(audit["audit"])):
                raise SourcePublicationChanged("La fonte dell'audit economico non è più corrente.")
        token = _ACTIVE.set((repository, connection))
        try:
            yield connection
        finally:
            _ACTIVE.reset(token)


class EconomicPublicationMixin:
    def publication_receipt(self, tenant, kind, source, source_revision):
        key = publication_key(tenant, kind, source, source_revision)
        row = self._fetchone(
            "SELECT details_json FROM sentenza_economic_audit_events WHERE id=? AND tenant_id=? AND action=?",
            (key, str(tenant), "publication.completed"))
        return json.loads(row["details_json"]) if row else None

    def publication_complete(self, tenant, kind, source, source_revision):
        return self.publication_receipt(tenant, kind, source, source_revision) is not None

    def complete_publication(self, tenant, kind, source, source_revision, *, details=None):
        from pct.sentenza_economic_repository import utc_now
        key = publication_key(tenant, kind, source, source_revision)
        values = (key, str(tenant), "system", "archivio-letture", "publication.completed",
                  str(kind), str(source), utc_now(), canonical({"revision": source_revision, **(details or {})}))
        with self.connection() as connection:
            self._prepare_live_write(connection)
            connection.execute(
                "INSERT INTO sentenza_economic_audit_events "
                "(id,tenant_id,actor_type,actor_id,action,resource_type,resource_id,created_at,details_json) "
                "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING", values)
        return key

    def record_decision_once(self, *, publication_id, tenant_id, actor_id, kind, subject_ref,
                             decision, rationale, evidence=None):
        """Recupera anche un append riuscito prima del mancato commit SQL.

        Il lock aggiuntivo serializza soltanto i produttori idempotenti; l'append
        usa la primitiva firmata già esistente e il suo lock della catena.
        """
        expected = dict(evidence or {})
        with FileLock(str(self._decisions.path) + ".publication"):
            for entry in self.list_decisions(tenant_id=str(tenant_id)):
                if (entry.get("kind") != kind or entry.get("subject_ref") != subject_ref
                        or entry.get("decision") != decision):
                    continue
                observed = dict(entry.get("evidence") or {})
                marker = observed.pop("publication_id", "")
                comparable = dict(expected)
                for value in (observed, comparable):
                    if isinstance(value.get("eventi"), list):
                        value["eventi"] = sorted(value["eventi"])
                if marker == publication_id or (not marker and observed == comparable):
                    return entry
            return self.record_decision(
                tenant_id=tenant_id, actor_id=actor_id, kind=kind, subject_ref=subject_ref,
                decision=decision, rationale=rationale,
                evidence={**expected, "publication_id": publication_id})
