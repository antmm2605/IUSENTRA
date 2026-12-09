"""Snapshot immutabili nel database PEC nativo, isolati per tenant e fascicolo."""
from __future__ import annotations

import json
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

from .local_send_contract import SnapshotBusy, SnapshotError, SnapshotNotFound, canonical, digest, sha256, text
from .local_send_evidence import result_fingerprint
from .local_send_schema import require_prepared


def _now():
    return datetime.now(timezone.utc).isoformat()


class LocalSendSnapshotRepository:
    """Avvolge il repository PEC già configurato; non crea né modifica lo schema."""

    def __init__(self, repository):
        self.repository = repository
        self.tenant_id = repository.tenant_id
        self.postgres = repository.backend_kind == "postgresql"

    @contextmanager
    def connection(self, *, write=False):
        if write and getattr(self.repository, "read_only", False):
            raise SnapshotError("Archivio degli originali notificati aperto in sola lettura.")
        with self.repository.connection() as conn:
            require_prepared(conn, postgres=self.postgres)
            if write and not self.postgres:
                conn.execute("BEGIN IMMEDIATE")
            yield conn

    def _plan(self, conn, *, plan_id, fascicolo_id, actor_id=None, lock=False):
        sql = "SELECT * FROM pec_local_send_plans WHERE tenant_id=? AND id=? AND fascicolo_id=?"
        args = [self.tenant_id, text(plan_id), text(fascicolo_id)]
        if actor_id is not None:
            sql += " AND actor_id=?"
            args.append(text(actor_id))
        if lock and self.postgres:
            sql += " FOR UPDATE"
        row = conn.execute(sql, args).fetchone()
        if not row:
            raise SnapshotNotFound("Piano non disponibile per l'utente e il fascicolo correnti.")
        return dict(row)

    def store(self, *, actor_id, context, blobs):
        if not text(actor_id):
            raise SnapshotError("Utente del piano mancante.")
        manifest = context["snapshotManifest"]
        plan_hash = digest(context)
        plan_id = str(uuid.uuid4())
        with self.connection(write=True) as conn:
            conn.execute(
                "INSERT INTO pec_local_send_plans "
                "(tenant_id,id,actor_id,fascicolo_id,notification_id,sha256,context_json,created_at) "
                "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT"
                "(tenant_id,actor_id,fascicolo_id,notification_id,sha256) DO NOTHING",
                (self.tenant_id, plan_id, text(actor_id), manifest["fascicoloId"],
                 manifest["notificationId"], plan_hash, canonical(context), _now()))
            row = conn.execute(
                "SELECT id,sha256 FROM pec_local_send_plans WHERE tenant_id=? AND actor_id=? "
                "AND fascicolo_id=? AND notification_id=? AND sha256=?",
                (self.tenant_id, text(actor_id), manifest["fascicoloId"],
                 manifest["notificationId"], plan_hash)).fetchone()
            for content_hash, content in blobs.items():
                if sha256(content) != content_hash:
                    raise SnapshotError("Byte dello snapshot non coerenti.")
                conn.execute("INSERT INTO pec_local_send_blobs(tenant_id,sha256,content,size_bytes) "
                             "VALUES(?,?,?,?) ON CONFLICT(tenant_id,sha256) DO NOTHING",
                             (self.tenant_id, content_hash, content, len(content)))
        return dict(row)

    def load(self, *, actor_id, fascicolo_id, plan_id, plan_sha256):
        with self.connection() as conn:
            row = self._plan(conn, actor_id=actor_id, fascicolo_id=fascicolo_id, plan_id=plan_id)
        if row["sha256"] != plan_sha256:
            raise SnapshotError("Impronta del piano diversa dalla preparazione.")
        context = json.loads(row["context_json"])
        if digest(context) != row["sha256"]:
            raise SnapshotError("Contenuto del piano non integro.")
        return context

    def claim_publication(self, *, actor_id, fascicolo_id, plan_id, results,
                          lease_seconds=300, now=None):
        instant = time.time() if now is None else float(now)
        if not 30 <= lease_seconds <= 900:
            raise SnapshotError("Durata della pubblicazione non valida.")
        with self.connection(write=True) as conn:
            plan = self._plan(conn, actor_id=actor_id, fascicolo_id=fascicolo_id,
                              plan_id=plan_id, lock=True)
            if plan["publication_token"] and float(plan["lease_until"]) > instant:
                raise SnapshotBusy("Conferma in corso: riprovare soltanto la registrazione.")
            newly_recorded = False
            for result in results:
                local_id, message_id = result["localMessageId"], result["messageId"]
                fingerprint = digest(result)
                current = conn.execute(
                    "SELECT plan_id,local_message_id,result_sha256 FROM pec_local_send_results "
                    "WHERE tenant_id=? AND (message_id=? OR (plan_id=? AND local_message_id=?))",
                    (self.tenant_id, message_id, plan_id, local_id)).fetchall()
                if current and any(row["plan_id"] != plan_id or row["local_message_id"] != local_id
                                   or row["result_sha256"] != fingerprint for row in current):
                    raise SnapshotError("Conferma già acquisita con dati differenti.")
                newly_recorded = newly_recorded or not current
                conn.execute(
                    "INSERT INTO pec_local_send_results "
                    "(tenant_id,plan_id,local_message_id,message_id,result_sha256,result_json,created_at) "
                    "VALUES(?,?,?,?,?,?,?) ON CONFLICT(tenant_id,plan_id,local_message_id) DO NOTHING",
                    (self.tenant_id, plan_id, local_id, message_id, fingerprint,
                     canonical(result), _now()))
            rows = conn.execute(
                "SELECT result_json FROM pec_local_send_results WHERE tenant_id=? AND plan_id=? "
                "ORDER BY local_message_id", (self.tenant_id, plan_id)).fetchall()
            sent = [json.loads(row["result_json"]) for row in rows]
            fingerprint = result_fingerprint(sent)
            if plan["publication_sha256"] == fingerprint and plan["registration_json"]:
                return {"replayed": True, "sent": sent, "newlyRecorded": False,
                        "registration": json.loads(plan["registration_json"])}
            token = str(uuid.uuid4())
            conn.execute("UPDATE pec_local_send_plans SET publication_token=?,lease_until=? "
                         "WHERE tenant_id=? AND id=?",
                         (token, instant + lease_seconds, self.tenant_id, plan_id))
        return {"replayed": False, "sent": sent, "token": token, "fingerprint": fingerprint,
                "newlyRecorded": newly_recorded}

    def finish_publication(self, *, plan_id, token, fingerprint, registration):
        with self.connection(write=True) as conn:
            row = conn.execute(
                "UPDATE pec_local_send_plans SET publication_token='',lease_until=0,"
                "publication_sha256=?,registration_json=?,published_at=? "
                "WHERE tenant_id=? AND id=? AND publication_token=? RETURNING id",
                (fingerprint, canonical(registration), _now(), self.tenant_id, plan_id, token)).fetchone()
            if not row:
                raise SnapshotBusy("Pubblicazione ripresa da un altro processo; verificare la conferma.")

    def release_publication(self, *, plan_id, token, registration=None):
        with self.connection(write=True) as conn:
            if registration is not None:
                conn.execute("UPDATE pec_local_send_plans SET registration_json=? "
                             "WHERE tenant_id=? AND id=? AND publication_token=?",
                             (canonical(registration), self.tenant_id, plan_id, token))
            conn.execute("UPDATE pec_local_send_plans SET publication_token='',lease_until=0 "
                         "WHERE tenant_id=? AND id=? AND publication_token=?",
                         (self.tenant_id, plan_id, token))

    def confirmed_plans(self, *, fascicolo_id, limit=100, offset=0, with_more=False):
        if not 1 <= int(limit) <= 100 or int(offset) < 0:
            raise SnapshotError("Pagina degli originali notificati non valida.")
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT p.id,p.context_json,p.sha256,p.published_at,p.publication_sha256,p.registration_json "
                "FROM pec_local_send_plans p "
                "WHERE p.tenant_id=? AND p.fascicolo_id=? AND EXISTS "
                "(SELECT 1 FROM pec_local_send_results r WHERE r.tenant_id=p.tenant_id AND r.plan_id=p.id) "
                "ORDER BY p.created_at,p.id LIMIT ? OFFSET ?",
                (self.tenant_id, text(fascicolo_id), int(limit) + int(bool(with_more)), int(offset))).fetchall()
            return [self._confirmed(conn, dict(row)) for row in rows]

    def confirmed_plan(self, *, fascicolo_id, plan_id):
        """Metadati confermati di un piano: nessun accesso ai byte degli allegati."""
        with self.connection() as conn:
            plan = self._plan(conn, fascicolo_id=fascicolo_id, plan_id=plan_id)
            return self._confirmed(conn, plan)

    def _confirmed(self, conn, plan):
        context = json.loads(plan["context_json"])
        if digest(context) != plan["sha256"]:
            raise SnapshotError("Contenuto del piano non integro.")
        rows = conn.execute("SELECT result_json FROM pec_local_send_results "
                            "WHERE tenant_id=? AND plan_id=? ORDER BY local_message_id",
                            (self.tenant_id, plan["id"])).fetchall()
        sent = [json.loads(row["result_json"]) for row in rows]
        return {"planId": plan["id"], "context": context, "sent": sent,
                "registration": json.loads(plan["registration_json"]) if plan["registration_json"] else {},
                "publicationPending": result_fingerprint(sent) != plan["publication_sha256"]}

    def document(self, *, fascicolo_id, plan_id, attachment_id):
        with self.connection() as conn:
            plan = self._plan(conn, fascicolo_id=fascicolo_id, plan_id=plan_id)
            confirmed = self._confirmed(conn, plan)
            sent_ids = {row["localMessageId"] for row in confirmed["sent"]}
            matches = [attachment for message in confirmed["context"]["snapshotManifest"]["messages"]
                       if message["localMessageId"] in sent_ids for attachment in message["attachments"]
                       if attachment["id"] == attachment_id]
            if not matches:
                raise SnapshotNotFound("Originale notificato non disponibile.")
            descriptor = matches[0]
            row = conn.execute("SELECT content,size_bytes FROM pec_local_send_blobs "
                               "WHERE tenant_id=? AND sha256=?",
                               (self.tenant_id, descriptor["sha256"])).fetchone()
            if not row:
                raise SnapshotError("Byte dell'originale notificato non disponibili.")
            content = bytes(row["content"])
            if len(content) != descriptor["size_bytes"] or sha256(content) != descriptor["sha256"]:
                raise SnapshotError("Byte dell'originale notificato non integri.")
        return {**descriptor, "content": content}
