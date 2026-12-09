from __future__ import annotations

from typing import Any, Mapping

from .identity import normalize_pec
from .models import ReceiptKind, canonical_json, canonical_timestamp, json_load, normalize_failure_attribution, required_text, utc_now_iso
from .recipient_attempt import next_event, saved_event


class NotificationPresidioReceiptMixin:

    def find_recipient_for_receipt(
        self, *, original_message_id: str, pec_address: str = "", fiscal_id: str = "", presidio_id: str = ""
    ) -> dict[str, Any] | None:
        message_id = required_text(original_message_id, "original_message_id")
        stripped_message_id = message_id.strip("<> ")
        variants = {
            message_id,
            stripped_message_id,
            f"<{stripped_message_id}>" if stripped_message_id else "",
        }
        variants = {item for item in variants if item}
        normalized_pec = normalize_pec(pec_address)
        sql = """
            SELECT * FROM pec_legal_notification_recipients
            WHERE tenant_id=? AND sent_message_id IN ({placeholders})
        """
        sql = sql.format(placeholders=",".join("?" for _ in variants))
        params: list[Any] = [self.tenant_id, *sorted(variants)]
        if normalized_pec:
            sql += " AND pec_address=?"
            params.append(normalized_pec)
        if fiscal_id:
            sql += " AND UPPER(REPLACE(fiscal_id, ' ', ''))=?"
            params.append("".join(str(fiscal_id).split()).upper())
        if presidio_id:
            sql += " AND presidio_id=?"
            params.append(presidio_id)
        sql += " ORDER BY updated_at DESC, id DESC LIMIT 2"
        with self.connection() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
            return self._row(rows[0]) if len(rows) == 1 else None


    def recipients_for_acceptance(self, *, original_message_id: str, presidio_id: str = ""):
        message = required_text(original_message_id, "original_message_id").strip("<> ")
        sql = ("SELECT * FROM pec_legal_notification_recipients "
               "WHERE tenant_id=? AND sent_message_id IN (?,?)")
        params = [self.tenant_id, message, f"<{message}>"]
        if presidio_id:
            sql += " AND presidio_id=?"
            params.append(presidio_id)
        with self.connection() as conn:
            rows = [self._row(row) for row in conn.execute(sql + " ORDER BY id LIMIT 1001", tuple(params)).fetchall()]
        if len(rows) > 1000:
            raise ValueError("Troppi destinatari per la correlazione della RAC")
        return rows if len({r["presidio_id"] for r in rows}) == 1 else []

    def _locked_recipient(self, conn, recipient_id):
        sql = "SELECT * FROM pec_legal_notification_recipients WHERE tenant_id=? AND id=?"
        if self.backend_kind == "postgresql":
            sql += " FOR UPDATE"
        row = conn.execute(sql, (self.tenant_id, required_text(recipient_id, "recipient_id"))).fetchone()
        if row is None:
            raise KeyError("Destinatario non trovato per il tenant corrente")
        return self._row(row)

    def _save_recipient_state(self, conn, current, values, when):
        changed = any((canonical_json(json_load(current.get(key), default={})) if key == "evidence_json"
                       else current.get(key)) != value for key, value in values.items())
        if changed:
            columns = ", ".join(f"{key}=?" for key in values)
            conn.execute(
                f"UPDATE pec_legal_notification_recipients SET {columns}, updated_at=? WHERE tenant_id=? AND id=?",
                (*values.values(), when, self.tenant_id, current["id"]))
            if values.get("delivery_status") == "failed":
                conflict = str(values.get("failure_reason") or "").startswith("ricevute_discordanti:")
                conn.execute(
                    "UPDATE pec_legal_notification_presidia SET priority='P0', "
                    "human_review_required=CASE WHEN ? THEN TRUE ELSE human_review_required END, updated_at=? "
                    "WHERE tenant_id=? AND id=?",
                    (conflict or values.get("failure_attribution") == "uncertain", when,
                     self.tenant_id, current["presidio_id"]))
        updated = conn.execute(
            "SELECT * FROM pec_legal_notification_recipients WHERE tenant_id=? AND id=?",
            (self.tenant_id, current["id"])).fetchone()
        return {**self._row(updated), "changed": changed}

    def mark_recipient_event(
        self, recipient_id: str, *, kind: ReceiptKind | str, message_id: str,
        original_message_id: str = "", failure_reason: str = "", failure_attribution: str = "",
        evidence: Mapping[str, Any] | None = None, occurred_at: str = "",
    ) -> dict[str, Any]:
        receipt_kind = ReceiptKind(str(kind))
        event_message_id = required_text(message_id, "message_id")
        when = canonical_timestamp(occurred_at or utc_now_iso())
        with self.atomic() as conn:
            current = self._locked_recipient(conn, recipient_id)
            values = next_event(
                current, kind=receipt_kind, message_id=event_message_id,
                original_message_id=original_message_id, failure_reason=failure_reason,
                failure_attribution=normalize_failure_attribution(failure_attribution),
                evidence=evidence, occurred_at=when)
            return self._save_recipient_state(conn, current, values, when)

    def apply_saved_recipient_proof(self, event: Mapping[str, Any]) -> dict[str, Any]:
        """DTO interno già verificato; gli ID RFC mancanti non vengono inventati."""
        when = canonical_timestamp(event["rac"].get("data") or utc_now_iso())
        with self.atomic() as conn:
            current = self._locked_recipient(conn, str(event["recipient_id"]))
            values = saved_event(current, event)
            return self._save_recipient_state(conn, current, values, when)
