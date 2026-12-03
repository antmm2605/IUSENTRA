"""Pipeline audit-grade per ingestione e controllo automatico PEC.

Il modulo affianca il client email storico senza sostituirlo: conserva il MIME
originale, versiona il JSON estratto, calcola hash per ogni passaggio e usa una
coda persistente per parser, allegati, OCR, firme, validazione e fascicolo.
"""

from __future__ import annotations

import base64
import binascii
import email
import hashlib
import logging
import html
import io
import imaplib
import json
import mimetypes
import re
import sqlite3
import subprocess
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass, replace
from contextlib import nullcontext
from datetime import date, datetime, timedelta, timezone
from email import policy
from email.header import decode_header
from email.message import EmailMessage, Message
from email.utils import getaddresses, parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pct.pec_case_identity import case_identity_evidence, client_tax_code_from_documents
from pct.pec_collegamento_certo import STATO_CERTO as LINK_STATO_RUOLO_CLIENTE_UFFICIO
from pct.pec_collegamento_certo import applica_collegamento_certo, cerca_collegamento_certo
from pct.email_client import cartelle_imap_standard
from pct.pec_legal_deadline_proposer import propose_from_parsed
from pct.scadenze_titolo_avvocato import conserva_scelta_titolo, titolo_scelto_da_avvocato
from pct.scadenze_proposte_pec import (
    bozza_marker,
    bozza_scadenza_fields,
    select_draft_candidates,
)
from pct.notifiche_ricevute_pec import proposta_notifica_ricevuta
from pct.note_127_ter.comunicazione import (
    CODICE_OPPOSIZIONE_127_TER,
    apre_opposizione as apre_opposizione_127_ter,
    evento_note_127_ter,
    proposta_opposizione as proposta_opposizione_127_ter,
)
from pct.note_127_ter.proposta import CODICE_NOTE_127_TER, TITOLO_NOTE_127_TER
from pct.agenda_eventi_equivalenti import ORA_DA_CONFERMARE, riunisci_fonte, titolo_note_127_ter, udienza_equivalente
from pct.pec_legal_event_understanding import RULEPACK_VERSION, build_legal_event_understanding
from pct.pec_legal_workflow import classifica_pec_legale
from pct.pec_oggetti_ufficiali import (
    RICEVUTE_NEGATIVE,
    classifica_ricevuta_pec,
    istante_daticert,
    normalizza_tipo_ricevuta,
    tipo_daticert,
    tipo_ricevuta_da_oggetto,
)
from pct import pec_profilo_ufficio
from pct.pec_change_receipt import (
    PREVIOUS_DATE_LINE as CHANGE_RECEIPT_PREVIOUS_DATE_LINE,
    RECEIPT_AT_LINE as CHANGE_RECEIPT_AT_LINE,
    RECEIPT_KIND_LINE as CHANGE_RECEIPT_KIND_LINE,
    RECEIPT_PROFILE_ID as CHANGE_RECEIPT_PROFILE_ID,
    NEW_DATE_LINE as CHANGE_RECEIPT_NEW_DATE_LINE,
    change_summary as schedule_change_summary,
    classify_court_communication,
    communication_activity,
    communication_receipt_title,
    communication_summary,
    date_it as change_date_it,
    new_date_label as schedule_change_new_date_label,
    normalize_rg as change_normalize_rg,
    receipt_datetime_rome,
    receipt_uid as schedule_change_receipt_uid,
    reschedule_marker,
    reschedule_markers,
    select_rescheduled_appointments,
)
from pct.pec_provvedimento_terms import is_labour_matter, propose_terms as propose_provvedimento_terms
from pct.pec_term_modification import (
    COMMUNICATION_LINE_PREFIX as TERM_MODIFICATION_COMMUNICATION_PREFIX,
    HUMAN_LINE_PREFIX as TERM_MODIFICATION_HUMAN_PREFIX,
    MODIFICATION_LINE_PREFIX as TERM_MODIFICATION_LINE_PREFIX,
    activity_family,
    date_label_it as term_date_label_it,
    detect_term_modification,
    find_deadline_to_modify,
    find_superseding_modification,
    modification_lines,
    title_with_new_date,
)
from pct.pec_notification_presidio import (
    DocumentRole,
    NotificationPresidioRepository,
    NotificationPresidioService,
    NotificationReceiptEnvelope,
    PecNotificationReconciler,
    ReceiptKind,
)
from pct.fascicolo_registry_document import apply_fascicolo_registry_automation

SCHEMA_VERSION = "2026-06-06.pec-audit-pipeline.v4"
DEADLINE_POLICY_VERSION = "2026-06-03.procedural-dates-v1"
_PEC_AUDIT_SCHEMA_LOCKS_GUARD = threading.Lock()
_PEC_AUDIT_SCHEMA_LOCKS: dict[str, threading.Lock] = {}
_PEC_AUDIT_SCHEMA_READY: set[tuple[str, str, str]] = set()


def _pec_audit_schema_lock(path: Path) -> threading.Lock:
    key = str(path.resolve())
    with _PEC_AUDIT_SCHEMA_LOCKS_GUARD:
        lock = _PEC_AUDIT_SCHEMA_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _PEC_AUDIT_SCHEMA_LOCKS[key] = lock
        return lock


def _sqlite_is_busy(exc: BaseException) -> bool:
    return isinstance(exc, sqlite3.OperationalError) and "locked" in str(exc).lower()


DEFAULT_TENANT_ID = "default"
ROME_TZ = ZoneInfo("Europe/Rome")
_JSON_DIGEST_ITERATIONS = 20_000
ATTACHMENT_CLASSES = {
    "atto",
    "procura",
    "ricevute",
    "tecnico",
    "istruttorio",
    "daticert",
    "eml",
    "altro",
    "da confermare",
}
JOB_SEQUENCE = ("parse", "classify", "ocr", "signcheck", "validate", "link")

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS pec_schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL,
    sha256 TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pec_retention_policies (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    original_mime_days INTEGER NOT NULL,
    parsed_json_days INTEGER NOT NULL,
    legal_hold INTEGER NOT NULL DEFAULT 1,
    action TEXT NOT NULL DEFAULT 'review',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pec_messages (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    account_email TEXT NOT NULL,
    folder TEXT NOT NULL,
    imap_uid TEXT NOT NULL DEFAULT '',
    message_id_header TEXT NOT NULL DEFAULT '',
    mime_sha256 TEXT NOT NULL,
    mime_size INTEGER NOT NULL,
    original_mime BLOB NOT NULL,
    received_at TEXT NOT NULL,
    ingested_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ingested',
    quality_status TEXT NOT NULL DEFAULT 'da_controllare',
    signature_status TEXT NOT NULL DEFAULT 'non_verificata',
    linked_fascicolo_id TEXT NOT NULL DEFAULT '',
    linked_fascicolo_score REAL NOT NULL DEFAULT 0,
    retention_policy_id TEXT NOT NULL DEFAULT 'pec_audit_default',
    retention_until TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE (tenant_id, account_email, message_id_header, mime_sha256),
    UNIQUE (tenant_id, mime_sha256)
);

CREATE TABLE IF NOT EXISTS pec_source_revisions (
    tenant_id TEXT PRIMARY KEY,
    messages_revision INTEGER NOT NULL DEFAULT 0,
    initialized INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS pec_messages_revision_insert
AFTER INSERT ON pec_messages
BEGIN
    INSERT INTO pec_source_revisions (tenant_id, messages_revision, initialized, updated_at)
    VALUES (NEW.tenant_id, 1, 1, COALESCE(NEW.ingested_at, CURRENT_TIMESTAMP))
    ON CONFLICT(tenant_id) DO UPDATE SET
        messages_revision = pec_source_revisions.messages_revision + 1,
        updated_at = excluded.updated_at;
END;

CREATE TRIGGER IF NOT EXISTS pec_messages_revision_update
AFTER UPDATE OF tenant_id, linked_fascicolo_id, ingested_at ON pec_messages
WHEN OLD.tenant_id IS NOT NEW.tenant_id
   OR OLD.linked_fascicolo_id IS NOT NEW.linked_fascicolo_id
   OR OLD.ingested_at IS NOT NEW.ingested_at
BEGIN
    INSERT INTO pec_source_revisions (tenant_id, messages_revision, initialized, updated_at)
    VALUES (NEW.tenant_id, 1, 1, COALESCE(NEW.ingested_at, CURRENT_TIMESTAMP))
    ON CONFLICT(tenant_id) DO UPDATE SET
        messages_revision = pec_source_revisions.messages_revision + 1,
        updated_at = excluded.updated_at;
    INSERT INTO pec_source_revisions (tenant_id, messages_revision, initialized, updated_at)
    SELECT OLD.tenant_id, 1, 1, CURRENT_TIMESTAMP
    WHERE OLD.tenant_id IS NOT NEW.tenant_id
    ON CONFLICT(tenant_id) DO UPDATE SET
        messages_revision = pec_source_revisions.messages_revision + 1,
        updated_at = excluded.updated_at;
END;

CREATE TRIGGER IF NOT EXISTS pec_messages_revision_delete
AFTER DELETE ON pec_messages
BEGIN
    INSERT INTO pec_source_revisions (tenant_id, messages_revision, initialized, updated_at)
    VALUES (OLD.tenant_id, 1, 1, CURRENT_TIMESTAMP)
    ON CONFLICT(tenant_id) DO UPDATE SET
        messages_revision = pec_source_revisions.messages_revision + 1,
        updated_at = excluded.updated_at;
END;

CREATE TABLE IF NOT EXISTS pec_parsed_versions (
    id TEXT PRIMARY KEY,
    message_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    parser_version TEXT NOT NULL,
    parsed_json TEXT NOT NULL,
    parsed_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL DEFAULT 'pec-pipeline',
    FOREIGN KEY(message_id) REFERENCES pec_messages(id),
    UNIQUE (message_id, version)
);

CREATE TABLE IF NOT EXISTS pec_attachments (
    id TEXT PRIMARY KEY,
    message_id TEXT NOT NULL,
    parsed_version_id TEXT NOT NULL,
    attachment_index INTEGER NOT NULL,
    filename TEXT NOT NULL,
    content_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    classification TEXT NOT NULL,
    classification_score REAL NOT NULL,
    classification_reason TEXT NOT NULL,
    ocr_text TEXT NOT NULL DEFAULT '',
    ocr_coverage REAL NOT NULL DEFAULT 0,
    signature_status TEXT NOT NULL DEFAULT 'non_verificata',
    signature_details_json TEXT NOT NULL DEFAULT '{}',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY(message_id) REFERENCES pec_messages(id),
    FOREIGN KEY(parsed_version_id) REFERENCES pec_parsed_versions(id),
    UNIQUE (message_id, parsed_version_id, attachment_index)
);

CREATE TABLE IF NOT EXISTS pec_validation_reports (
    id TEXT PRIMARY KEY,
    message_id TEXT NOT NULL,
    parsed_version_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    report_json TEXT NOT NULL,
    report_sha256 TEXT NOT NULL,
    severity TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(message_id) REFERENCES pec_messages(id),
    FOREIGN KEY(parsed_version_id) REFERENCES pec_parsed_versions(id)
);

CREATE TABLE IF NOT EXISTS pec_fascicolo_links (
    id TEXT PRIMARY KEY,
    message_id TEXT NOT NULL,
    parsed_version_id TEXT NOT NULL,
    fascicolo_id TEXT NOT NULL DEFAULT '',
    score REAL NOT NULL,
    status TEXT NOT NULL,
    seeds_json TEXT NOT NULL,
    candidates_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(message_id) REFERENCES pec_messages(id),
    FOREIGN KEY(parsed_version_id) REFERENCES pec_parsed_versions(id)
);

CREATE TABLE IF NOT EXISTS pec_legal_events (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    message_id TEXT NOT NULL,
    parsed_version_id TEXT NOT NULL,
    rulepack_version TEXT NOT NULL,
    family TEXT NOT NULL,
    primary_event TEXT NOT NULL,
    priority TEXT NOT NULL,
    confidence REAL NOT NULL,
    human_review_required INTEGER NOT NULL,
    event_json TEXT NOT NULL,
    event_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(message_id) REFERENCES pec_messages(id),
    FOREIGN KEY(parsed_version_id) REFERENCES pec_parsed_versions(id),
    UNIQUE (tenant_id, message_id, parsed_version_id, event_sha256)
);

CREATE TABLE IF NOT EXISTS pec_legal_deadlines (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    legal_event_id TEXT NOT NULL,
    deadline_type TEXT NOT NULL,
    norm_ref TEXT NOT NULL,
    dies_a_quo_type TEXT NOT NULL,
    dies_a_quo_date TEXT NOT NULL DEFAULT '',
    duration_value INTEGER,
    duration_unit TEXT NOT NULL DEFAULT '',
    direction TEXT NOT NULL DEFAULT 'forward',
    peremptory INTEGER,
    deterministic_status TEXT NOT NULL,
    scadenziario_id TEXT NOT NULL DEFAULT '',
    human_review_required INTEGER NOT NULL,
    evidence_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(legal_event_id) REFERENCES pec_legal_events(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS pec_legal_hearings (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    legal_event_id TEXT NOT NULL,
    hearing_date TEXT NOT NULL DEFAULT '',
    hearing_time TEXT NOT NULL DEFAULT '',
    mode TEXT NOT NULL,
    platform TEXT NOT NULL DEFAULT '',
    link TEXT NOT NULL DEFAULT '',
    link_verified INTEGER NOT NULL DEFAULT 0,
    meeting_id TEXT NOT NULL DEFAULT '',
    passcode TEXT NOT NULL DEFAULT '',
    judge TEXT NOT NULL DEFAULT '',
    aula TEXT NOT NULL DEFAULT '',
    piano TEXT NOT NULL DEFAULT '',
    indirizzo TEXT NOT NULL DEFAULT '',
    agenda_id TEXT NOT NULL DEFAULT '',
    human_review_required INTEGER NOT NULL,
    evidence_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(legal_event_id) REFERENCES pec_legal_events(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS pec_legal_payments (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    legal_event_id TEXT NOT NULL,
    payment_event_type TEXT NOT NULL,
    beneficiary_type TEXT NOT NULL,
    payer TEXT NOT NULL DEFAULT '',
    lawyer_direct_credit INTEGER NOT NULL DEFAULT 0,
    amounts_json TEXT NOT NULL,
    workflow_status TEXT NOT NULL DEFAULT 'to_review',
    incasso_id TEXT NOT NULL DEFAULT '',
    human_review_required INTEGER NOT NULL,
    evidence_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(legal_event_id) REFERENCES pec_legal_events(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS pec_jobs (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    message_id TEXT NOT NULL DEFAULT '',
    job_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    priority INTEGER NOT NULL DEFAULT 50,
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    available_at TEXT NOT NULL,
    started_at TEXT NOT NULL DEFAULT '',
    finished_at TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (tenant_id, message_id, job_type, status)
);

CREATE TABLE IF NOT EXISTS pec_digest_runs (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    digest_date TEXT NOT NULL,
    run_at TEXT NOT NULL,
    digest_json TEXT NOT NULL,
    digest_sha256 TEXT NOT NULL,
    status TEXT NOT NULL,
    UNIQUE (tenant_id, digest_date)
);

CREATE TABLE IF NOT EXISTS pec_local_acquire_runs (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    started_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    finished_at TEXT NOT NULL DEFAULT '',
    cursor_index INTEGER NOT NULL DEFAULT 0,
    total_emails INTEGER NOT NULL DEFAULT 0,
    batch_size INTEGER NOT NULL DEFAULT 50,
    acquired INTEGER NOT NULL DEFAULT 0,
    duplicates INTEGER NOT NULL DEFAULT 0,
    skipped_missing_mime INTEGER NOT NULL DEFAULT 0,
    skipped_not_pec INTEGER NOT NULL DEFAULT 0,
    queued_repairs INTEGER NOT NULL DEFAULT 0,
    deadline_created INTEGER NOT NULL DEFAULT 0,
    deadline_already_exists INTEGER NOT NULL DEFAULT 0,
    deadline_expired INTEGER NOT NULL DEFAULT 0,
    deadline_not_ready INTEGER NOT NULL DEFAULT 0,
    deadline_errors INTEGER NOT NULL DEFAULT 0,
    agenda_linked INTEGER NOT NULL DEFAULT 0,
    errors INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS pec_local_acquire_items (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    email_id TEXT NOT NULL DEFAULT '',
    message_id TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    deadline_status TEXT NOT NULL DEFAULT '',
    due_date TEXT NOT NULL DEFAULT '',
    deadline_id TEXT NOT NULL DEFAULT '',
    agenda_id TEXT NOT NULL DEFAULT '',
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(run_id) REFERENCES pec_local_acquire_runs(id),
    UNIQUE (tenant_id, run_id, email_id)
);

CREATE TABLE IF NOT EXISTS pec_audit_log (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS pec_audit_log_no_update
BEFORE UPDATE ON pec_audit_log
BEGIN
    SELECT RAISE(ABORT, 'pec_audit_log is append-only');
END;

CREATE TRIGGER IF NOT EXISTS pec_audit_log_no_delete
BEFORE DELETE ON pec_audit_log
BEGIN
    SELECT RAISE(ABORT, 'pec_audit_log is append-only');
END;

CREATE INDEX IF NOT EXISTS idx_pec_messages_received ON pec_messages(tenant_id, received_at DESC);
-- Il presidio consulta i metadati senza leggere le pagine degli allegati MIME.
CREATE INDEX IF NOT EXISTS idx_pec_messages_presidio_cover ON pec_messages(
    tenant_id, received_at DESC, id, mime_sha256, status, quality_status,
    signature_status, linked_fascicolo_id, metadata_json
);
CREATE INDEX IF NOT EXISTS idx_pec_messages_header ON pec_messages(tenant_id, message_id_header);
-- La casella legge il riepilogo senza attraversare le righe che contengono MIME.
CREATE INDEX IF NOT EXISTS idx_pec_messages_header_summary ON pec_messages(
    tenant_id, received_at DESC, message_id_header, id, quality_status,
    signature_status, linked_fascicolo_id, linked_fascicolo_score
);
CREATE INDEX IF NOT EXISTS idx_pec_messages_list_summary ON pec_messages(
    tenant_id, received_at DESC, id DESC, account_email, folder, imap_uid,
    message_id_header, mime_sha256, mime_size, ingested_at, status,
    quality_status, signature_status, linked_fascicolo_id, linked_fascicolo_score,
    retention_policy_id, retention_until, metadata_json
);
CREATE INDEX IF NOT EXISTS idx_pec_messages_fascicolo_received ON pec_messages(tenant_id, linked_fascicolo_id, received_at DESC);
CREATE INDEX IF NOT EXISTS idx_pec_messages_quality ON pec_messages(tenant_id, quality_status);
CREATE INDEX IF NOT EXISTS idx_pec_validation_reports_message ON pec_validation_reports(message_id);
CREATE INDEX IF NOT EXISTS idx_pec_fascicolo_links_chronology ON pec_fascicolo_links(message_id, created_at);
CREATE INDEX IF NOT EXISTS idx_pec_messages_unlinked_queue
ON pec_messages(received_at, id, tenant_id, linked_fascicolo_id)
WHERE TRIM(COALESCE(linked_fascicolo_id, '')) = '';
CREATE INDEX IF NOT EXISTS idx_pec_legal_events_message ON pec_legal_events(tenant_id, message_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_pec_legal_events_deposito_sentenza
ON pec_legal_events(tenant_id, message_id) WHERE primary_event = 'deposito_sentenza';
CREATE INDEX IF NOT EXISTS idx_pec_legal_events_priority ON pec_legal_events(tenant_id, priority, human_review_required);
CREATE INDEX IF NOT EXISTS idx_pec_legal_deadlines_event ON pec_legal_deadlines(tenant_id, legal_event_id);
CREATE INDEX IF NOT EXISTS idx_pec_legal_hearings_event ON pec_legal_hearings(tenant_id, legal_event_id, hearing_date);
CREATE INDEX IF NOT EXISTS idx_pec_legal_payments_event ON pec_legal_payments(tenant_id, legal_event_id);
CREATE INDEX IF NOT EXISTS idx_pec_jobs_due ON pec_jobs(status, available_at, priority);
CREATE INDEX IF NOT EXISTS idx_pec_local_runs_status ON pec_local_acquire_runs(tenant_id, status, updated_at);
CREATE INDEX IF NOT EXISTS idx_pec_local_items_run ON pec_local_acquire_items(tenant_id, run_id, status);
CREATE INDEX IF NOT EXISTS idx_pec_local_items_recent ON pec_local_acquire_items(tenant_id, updated_at);
CREATE INDEX IF NOT EXISTS idx_pec_local_items_email ON pec_local_acquire_items(tenant_id, email_id, updated_at);
CREATE INDEX IF NOT EXISTS idx_pec_local_items_message ON pec_local_acquire_items(tenant_id, message_id, updated_at);
CREATE INDEX IF NOT EXISTS idx_pec_local_items_deadline ON pec_local_acquire_items(tenant_id, deadline_status, due_date);
CREATE INDEX IF NOT EXISTS idx_pec_audit_resource ON pec_audit_log(resource_type, resource_id);
CREATE INDEX IF NOT EXISTS idx_pec_audit_action_resource ON pec_audit_log(tenant_id, action, resource_type, resource_id);
CREATE INDEX IF NOT EXISTS idx_pec_audit_tenant_chronology ON pec_audit_log(tenant_id, occurred_at);
"""


class ManagedConnection(sqlite3.Connection):
    """Connessione SQLite che chiude il file al termine del context manager."""

    def __exit__(self, exc_type: Any, exc_value: Any, traceback: Any) -> bool:
        try:
            result = super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()
        return bool(result)


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso_now() -> str:
    return utc_now().isoformat().replace("+00:00", "Z")


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def redact_sensitive_digest_value(value: Any) -> Any:
    """Rimuove segreti operativi dai JSON usati solo per impronte audit."""
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            if key_text.lower() in {"password", "passcode", "codice_accesso", "smtp_password", "pec_password"}:
                redacted[key_text] = "[redacted]"
            else:
                redacted[key_text] = redact_sensitive_digest_value(item)
        return redacted
    if isinstance(value, list):
        return [redact_sensitive_digest_value(item) for item in value]
    return value


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _tenant_scoped_message_id(tenant_id: str, mime_sha256: str) -> str:
    """Deriva un ID deterministico che non collide tra tenant.

    I record legacy mantengono il proprio ID: l'ingestione li ritrova tramite
    ``tenant_id`` e impronta MIME. Solo i nuovi messaggi usano questa
    derivazione, senza incorporare lo slug del tenant in chiaro.
    """

    tenant = clean_text(tenant_id, 160)
    digest = clean_text(mime_sha256, 80).casefold()
    if not tenant or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Tenant o impronta MIME PEC non validi.")
    scoped_digest = sha256_bytes(f"iusentra-pec\x00{tenant}\x00{digest}".encode("utf-8"))
    return f"pec_{scoped_digest}"


def sha256_json(value: Any) -> str:
    data = canonical_json(redact_sensitive_digest_value(value)).encode("utf-8")
    return hashlib.pbkdf2_hmac("sha256", data, b"iusentra-pec-json-digest-v1", _JSON_DIGEST_ITERATIONS).hex()


def decode_header_value(value: Any) -> str:
    if not value:
        return ""
    decoded: list[str] = []
    for chunk, charset in decode_header(str(value)):
        if isinstance(chunk, bytes):
            for candidate in (charset, "utf-8", "windows-1252", "iso-8859-1"):
                if not candidate:
                    continue
                try:
                    decoded.append(chunk.decode(candidate, errors="replace"))
                    break
                except LookupError:
                    continue
        else:
            decoded.append(str(chunk))
    return " ".join(part.strip() for part in decoded if part).strip()


def clean_text(value: Any, limit: int = 0) -> str:
    text = " ".join(str(value or "").replace("\x00", " ").split())
    if limit and len(text) > limit:
        return text[: limit - 1].rstrip() + "…"
    return text


def parsedate_iso(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        return parsedate_to_datetime(raw).astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    except Exception:
        pass
    for sample in (raw.replace("Z", "+00:00"), raw[:19], raw[:10]):
        try:
            parsed = datetime.fromisoformat(sample)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        except ValueError:
            continue
    return ""


def parse_italian_date(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    normalized = re.sub(r"\s*[/\\.\-]\s*", "/", raw)
    for fmt in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(normalized, fmt).date().isoformat()
        except ValueError:
            continue
    month_aliases = {
        "gen": 1,
        "gennaio": 1,
        "feb": 2,
        "febbraio": 2,
        "mar": 3,
        "marzo": 3,
        "apr": 4,
        "aprile": 4,
        "mag": 5,
        "maggio": 5,
        "giu": 6,
        "giugno": 6,
        "lug": 7,
        "luglio": 7,
        "ago": 8,
        "agosto": 8,
        "set": 9,
        "sett": 9,
        "settembre": 9,
        "ott": 10,
        "ottobre": 10,
        "nov": 11,
        "novembre": 11,
        "dic": 12,
        "dicembre": 12,
    }
    textual = re.fullmatch(
        r"\s*(\d{1,2})\s+([a-zà-ù]+)\.?\s+(\d{4})\s*",
        raw.casefold(),
        flags=re.I,
    )
    if textual:
        month = month_aliases.get(textual.group(2).rstrip("."))
        if month:
            try:
                return date(int(textual.group(3)), month, int(textual.group(1))).isoformat()
            except ValueError:
                return ""
    return ""


def field_result(value: Any, confidence: float, motivation: str, features: Iterable[str]) -> dict[str, Any]:
    return {
        "value": value,
        "confidence": round(max(0.0, min(1.0, float(confidence))), 3),
        "motivation": motivation,
        "features": [str(item) for item in features if str(item or "").strip()],
    }


def message_from_bytes(raw_mime: bytes) -> Message:
    return email.message_from_bytes(raw_mime, policy=policy.default)


def extract_addresses(value: Any) -> list[dict[str, str]]:
    decoded = decode_header_value(value)
    return [
        {"name": clean_text(name), "email": clean_text(addr).lower()}
        for name, addr in getaddresses([decoded])
        if clean_text(name) or clean_text(addr)
    ]


def part_payload(part: Message) -> bytes:
    payload = part.get_payload(decode=True)
    if isinstance(payload, bytes):
        return payload
    if part.get_content_type() == "message/rfc822":
        nested = part.get_payload()
        if isinstance(nested, list):
            chunks = []
            for item in nested:
                if hasattr(item, "as_bytes"):
                    chunks.append(item.as_bytes(policy=policy.default))
                elif item is not None:
                    chunks.append(str(item).encode("utf-8", errors="replace"))
            return b"\r\n".join(chunks)
        if isinstance(nested, str):
            return nested.encode("utf-8", errors="replace")
    if isinstance(payload, str):
        return payload.encode("utf-8", errors="replace")
    return b""


def decode_part_text(part: Message) -> str:
    payload = part_payload(part)
    if not payload:
        return ""
    charset = part.get_content_charset() or "utf-8"
    for candidate in (charset, "utf-8", "windows-1252", "iso-8859-1"):
        try:
            return payload.decode(candidate, errors="replace")
        except LookupError:
            continue
    return payload.decode("utf-8", errors="replace")


@dataclass
class AttachmentPayload:
    index: int
    filename: str
    content_type: str
    data: bytes
    nested_message_id: str = ""


def extract_message_parts(msg: Message) -> tuple[str, str, list[AttachmentPayload]]:
    text_parts: list[str] = []
    html_parts: list[str] = []
    attachments: list[AttachmentPayload] = []
    index = 0
    parts = msg.walk() if msg.is_multipart() else [msg]
    for part in parts:
        if part.is_multipart():
            continue
        content_type = str(part.get_content_type() or "application/octet-stream")
        filename = decode_header_value(part.get_filename() or "")
        disposition = str(part.get("Content-Disposition", "") or "").lower()
        is_attachment = "attachment" in disposition or bool(filename and content_type not in {"text/plain", "text/html"})
        if content_type == "message/rfc822":
            is_attachment = True
        if is_attachment:
            data = part_payload(part)
            nested_id = ""
            if content_type == "message/rfc822" and data:
                try:
                    nested_id = str(message_from_bytes(data).get("Message-ID", "") or "").strip()
                except Exception:
                    nested_id = ""
            attachments.append(
                AttachmentPayload(
                    index=index,
                    filename=filename or f"allegato-{index + 1}{mimetypes.guess_extension(content_type) or '.bin'}",
                    content_type=content_type,
                    data=data,
                    nested_message_id=nested_id,
                )
            )
            index += 1
            continue
        if content_type == "text/plain":
            text_parts.append(decode_part_text(part))
        elif content_type == "text/html":
            html_parts.append(decode_part_text(part))
    return "\n".join(part.strip() for part in text_parts if part.strip()), "\n".join(part.strip() for part in html_parts if part.strip()), attachments


from html.parser import HTMLParser as _HTMLParser

_HTML_VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"})
_HTML_NASCOSTI = frozenset({"script", "style", "head", "template", "noscript", "title"})
_STILE_NASCOSTO = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?:\.0+)?(?:px|pt|em|%)?\s*(?:;|$)|opacity\s*:\s*0(?:\.0+)?\s*(?:;|$)|max-height\s*:\s*0", re.I)
_HTML_A_CAPO = frozenset({"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section", "article"})


class _TestoVisibile(_HTMLParser):
    """Solo il testo che l'avvocato vede: fuori commenti, script e blocchi nascosti.

    Un blocco con `display:none` o `hidden` non compare nella PEC aperta, ma
    toglierne solo i tag lo farebbe leggere alle regole: è la via più semplice
    per far arrivare a un lettore automatico un numero di ruolo o un'udienza
    che nessuno vede (iniezione indiretta).
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.pila: list[tuple[str, bool]] = []
        self.parti: list[str] = []

    def _nascosto(self) -> bool:
        return any(nascosto for _, nascosto in self.pila)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in _HTML_A_CAPO and not self._nascosto():
            self.parti.append("\n")
        if tag in _HTML_VOID:
            return
        attributi = {str(k or "").lower(): str(v or "") for k, v in attrs}
        nascosto = (
            tag in _HTML_NASCOSTI
            or "hidden" in attributi
            or bool(_STILE_NASCOSTO.search(attributi.get("style", "")))
        )
        self.pila.append((tag, nascosto))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in _HTML_A_CAPO and not self._nascosto():
            self.parti.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        for indice in range(len(self.pila) - 1, -1, -1):
            if self.pila[indice][0] == tag:
                del self.pila[indice:]
                break
        if tag in _HTML_A_CAPO and not self._nascosto():
            self.parti.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._nascosto():
            self.parti.append(data)


def html_visibile(html_body: str) -> str:
    """Il testo visibile di una parte HTML (senza commenti né blocchi nascosti)."""
    if not str(html_body or "").strip():
        return ""
    lettore = _TestoVisibile()
    try:
        lettore.feed(str(html_body))
        lettore.close()
    except Exception:
        return clean_text(re.sub(r"<[^>]+>", " ", re.sub(r"<!--.*?-->", " ", str(html_body), flags=re.S)))
    righe = (" ".join(riga.split()) for riga in "".join(lettore.parti).splitlines())
    return "\n".join(riga for riga in righe if riga)


_HTML_HREF_RE = re.compile(r'href\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE)


def extract_html_hrefs(html_body: str) -> list[str]:
    """URL http(s) dagli attributi href dell'HTML.

    I link di udienza (Teams/Zoom) vivono spesso SOLO nell'href: il corpo HTML
    tag-stripped ne conserva solo il testo dell'ancora ("Partecipa alla riunione"),
    perdendo l'URL. Qui li recuperiamo, deduplicati preservando l'ordine.
    """

    out: list[str] = []
    seen: set[str] = set()
    for match in _HTML_HREF_RE.finditer(html_body or ""):
        url = str(match.group(1) or "").strip()
        if not url.lower().startswith(("http://", "https://")):
            continue
        if url not in seen:
            seen.add(url)
            out.append(url)
    return out


def extract_ics_texts(attachments: list[AttachmentPayload]) -> str:
    """Testo leggibile dagli allegati `.ics` (invito calendario): titolo, luogo,
    descrizione (dove spesso vive il link Teams) e data/ora dei VEVENT.

    Riusa il parser RFC 5545 esistente (`pct.ical_import.parse_ics`), finora non
    agganciato alla pipeline PEC. Fail-soft: un `.ics` illeggibile non blocca il parse.
    """

    from pct.ical_import import parse_ics

    parts: list[str] = []
    for item in attachments:
        name = str(item.filename or "").lower()
        if not (name.endswith(".ics") or item.content_type in {"text/calendar", "application/ics"}):
            continue
        try:
            testo = item.data.decode("utf-8", errors="replace")
            for evento in parse_ics(testo):
                parts.append(
                    " ".join(
                        str(value)
                        for value in (evento.titolo, evento.luogo, evento.descrizione, evento.data_ora, evento.organizzatore)
                        if value
                    )
                )
        except Exception:
            continue
    return "\n".join(part for part in parts if part.strip())


def extract_xml_texts(attachments: list[AttachmentPayload]) -> dict[str, str]:
    texts: dict[str, str] = {}
    for item in attachments:
        name = item.filename.lower()
        if item.content_type in {"application/xml", "text/xml"} or name.endswith(".xml"):
            try:
                texts[item.filename] = item.data.decode("utf-8", errors="replace")
            except Exception:
                texts[item.filename] = ""
            continue
        if name.endswith(".zip") or item.content_type in {"application/zip", "application/x-zip-compressed"}:
            try:
                with zipfile.ZipFile(io.BytesIO(item.data)) as archive:
                    for member in archive.namelist()[:50]:
                        member_lower = member.lower()
                        if not member_lower.endswith(".xml"):
                            continue
                        info = archive.getinfo(member)
                        if info.file_size > 2 * 1024 * 1024:
                            continue
                        with archive.open(member) as handle:
                            texts[f"{item.filename}:{member}"] = handle.read().decode("utf-8", errors="replace")
            except Exception:
                continue
    return texts


def xml_tag_value(xml_text: str, names: Iterable[str]) -> str:
    for name in names:
        pattern = re.compile(rf"<(?:\w+:)?{re.escape(name)}(?:\s[^>]*)?>(.*?)</(?:\w+:)?{re.escape(name)}>", re.I | re.S)
        match = pattern.search(xml_text or "")
        if match:
            content = str(match.group(1) or "").replace("<![CDATA[", " ").replace("]]>", " ")
            return clean_text(re.sub(r"<[^>]+>", " ", content))
    return ""


def _canonical_message_id_value(value: Any) -> str:
    return html.unescape(clean_text(value, 320)).strip("<> ")


def _normalised_message_id_value(value: Any) -> str:
    """Canonical Message-ID preserving the local part and folding only its domain."""

    canonical = _canonical_message_id_value(value)
    local, separator, domain = canonical.rpartition("@")
    return f"{local}@{domain.casefold()}" if separator else canonical


def _normalised_email_address(value: Any) -> str:
    addresses = getaddresses([str(value or "")])
    return clean_text(addresses[0][1] if addresses else "", 320).casefold()


def _deposit_original_message_id(deposito: Any) -> str:
    """Read the immutable Message-ID recorded by the local PEC sender."""

    match = re.search(
        r"Message-ID:\s*<?([^\s<>]+@[^\s<>]+)>?",
        str(getattr(deposito, "messaggio", "") or ""),
        re.I,
    )
    return _canonical_message_id_value(match.group(1) if match else "")


def _deposit_receipt_message_ids(deposito: Any) -> set[str]:
    """Message-ID certificati già archiviati nelle ricevute dello stesso deposito."""

    values: set[str] = set()
    pattern = re.compile(
        r"(?:Message-ID(?: deposito)?|Message ID|Identificativo(?: del)? messaggio)\s*:\s*<?([^<>\s]+@[^<>\s]+)>?",
        re.I,
    )
    for field_name in (
        "ricevuta_accettazione",
        "ricevuta_consegna",
        "ricevuta_controlli_automatici",
        "ricevuta_cancelleria",
    ):
        for match in pattern.finditer(str(getattr(deposito, field_name, "") or "")):
            value = _normalised_message_id_value(match.group(1))
            if value:
                values.add(value)
    return values


def _receipt_original_message_id(msg: Message, xml_text: str) -> str:
    for header in (
        "X-Riferimento-Message-ID",
        "X-Riferimento-Message-Id",
        "X-Riferimento-MessageID",
        "X-PEC-Riferimento-Message-ID",
        "In-Reply-To",
        "References",
    ):
        value = _canonical_message_id_value(msg.get(header, ""))
        if value:
            return value
    value = xml_tag_value(
        xml_text,
        (
            "msgid",
            "msgId",
            "messageId",
            "messageID",
            "message-id",
            "idMessaggio",
            "idmessaggio",
            "identificativoMessaggio",
            "identificativo",
            "riferimentoMessageId",
            "riferimentoMessageID",
        ),
    )
    return _canonical_message_id_value(value)


def _receipt_recipient_address(xml_text: str, fallback_text: str = "") -> str:
    delivered_to = xml_tag_value(xml_text, ("consegna", "consegnata"))
    selected = xml_tag_value(
        xml_text,
        (
            "destinatario",
            "destinatari",
            "ricevente",
            "destinatarioOriginale",
        ),
    )
    # Nelle RdAC il postacert contiene sia l'intestazione del messaggio
    # originario sia il destinatario effettivamente consegnato: per la prova
    # della singola consegna deve prevalere <consegna>.
    haystack = " ".join(part for part in (delivered_to, selected, fallback_text) if part)
    match = re.search(r"\b[a-z0-9._%+\-']+@[a-z0-9.\-]+\.[a-z]{2,}\b", haystack, flags=re.I)
    return clean_text(match.group(0).lower() if match else "", 240)


def _pct_token(value: Any, limit: int = 180) -> str:
    text = clean_text(value, limit).strip(" <>[](){}.;,")
    return text


def _first_pct_regex(text: str, patterns: Iterable[str], *, limit: int = 180) -> str:
    for pattern in patterns:
        match = re.search(pattern, text or "", flags=re.I | re.S)
        if match:
            value = next((group for group in match.groups() if group), "")
            if value:
                return _pct_token(value, limit)
    return ""


#: I domini di posta certificata con cui gli uffici giudiziari scrivono.
#: Sono assegnati dal Ministero: un privato non spedisce da qui.
DOMINI_UFFICIO_GIUDIZIARIO = (
    "giustiziacert.it",
    "giustizia.it",
)

#: Le parole con cui un ufficio si nomina nell'indirizzo che il Ministero gli assegna.
UFFICI_GIUDIZIARI = ("tribunale", "corte", "giudicedipace", "giudice_di_pace", "procura", "cancelleria")


def _solo_lettere(valore: Any) -> str:
    """«TRIBUNALE DI SANTA MARIA CAPUA VETERE» e «tribunale.santamariacapuavetere»
    sono lo stesso ufficio scritto in due modi: si confrontano senza il resto."""
    return re.sub(r"[^a-z]", "", clean_text(valore).lower())


def _indirizzi_del_messaggio(parsed: dict[str, Any]) -> list[str]:
    """Tutti i punti in cui puo' comparire chi ha spedito davvero.

    Nella PEC l'ufficio non e' il mittente di trasporto: la busta arriva da
    `posta-certificata@` del gestore e l'ufficio vero sta nel «Per conto di:».
    """
    headers = parsed.get("headers") or {}
    fields = parsed.get("fields") or {}
    mittente = (fields.get("mittente") or {}).get("value") or {}
    voci = [
        headers.get("from"),
        headers.get("From"),
        headers.get("reply-to"),
        headers.get("Reply-To"),
        headers.get("x-riferimento-message-id"),
    ]
    if isinstance(mittente, dict):
        voci.extend([mittente.get("email"), mittente.get("name")])
    elif mittente:
        voci.append(mittente)
    return [clean_text(voce, 300) for voce in voci if clean_text(voce)]


def ufficio_giudiziario_mittente(parsed: dict[str, Any]) -> str:
    """L'ufficio giudiziario che ha spedito, letto dal suo indirizzo certificato.

    Restituisce il nome dell'ufficio ridotto alle sole lettere — pronto per il
    confronto con il tribunale del fascicolo — oppure stringa vuota quando chi
    scrive non e' un ufficio su un dominio ministeriale.
    """
    for indirizzo in _indirizzi_del_messaggio(parsed):
        basso = indirizzo.lower()
        if not any(dominio in basso for dominio in DOMINI_UFFICIO_GIUDIZIARIO):
            continue
        schema = r"([A-Za-z0-9._%%+-]+)@[A-Za-z0-9.-]*(?:%s)(?![A-Za-z0-9.-])" % "|".join(
            dominio.replace(".", r"\.") for dominio in DOMINI_UFFICIO_GIUDIZIARIO
        )
        for locale in re.findall(schema, indirizzo):
            compatto = locale.lower().replace("_", "").replace("-", "")
            if not any(ufficio.replace("_", "") in compatto for ufficio in UFFICI_GIUDIZIARI):
                continue
            nome = re.sub(r"^(?:tribunale|corte|giudicedipace|procura|cancelleria)[._-]*", "", locale.lower())
            return _solo_lettere(nome) or _solo_lettere(locale)
    return ""


#: Sopra questo punteggio il candidato migliore vale un collegamento.
SOGLIA_COLLEGAMENTO = 0.78


def decidi_collegamento(candidates: list[dict[str, Any]], *, threshold: float = SOGLIA_COLLEGAMENTO) -> dict[str, Any]:
    """Da quali candidati nasce un collegamento, e con che esito.

    Sta qui, e non dentro link_fascicolo, perche' la manutenzione che
    ricalcola i messaggi arretrati deve poter dire quanti si collegherebbero
    senza scrivere niente. Se la previsione e l'azione usassero due copie
    della stessa regola, prima o poi direbbero cose diverse.
    """
    conflicts = [candidate for candidate in candidates if candidate.get("exact_receipt_reference_conflict")]
    if conflicts:
        return {
            "fascicolo_id": "",
            "status": "ricevuta_destinatario_non_coincidente",
            "score": 1.0,
            "reasons": ["Il destinatario certificato non coincide con quello del deposito"],
            "rg_only": False,
            "receipt_reference": {},
        }

    exact = [candidate for candidate in candidates if candidate.get("exact_receipt_reference")]
    if exact:
        exact_keys = {
            (str(candidate.get("id") or ""), str(candidate.get("deposito_id") or ""))
            for candidate in exact
        }
        if len(exact_keys) != 1:
            return {
                "fascicolo_id": "",
                "status": "ricevuta_identificativi_ambigui",
                "score": 1.0,
                "reasons": ["Pi\u00f9 depositi coincidono con gli identificativi certificati della ricevuta"],
                "rg_only": False,
                "receipt_reference": {},
            }
        best = exact[0]
        matched_by = list(best.get("matched_by") or [])
        if "message_id" in matched_by:
            reference_strategy = "original_message_id"
        elif "idbusta_finale" in matched_by:
            reference_strategy = "idbusta_finale"
        else:
            reference_strategy = "certified_receipt_chain"
        return {
            "fascicolo_id": str(best.get("id") or ""),
            "status": "ricevuta_identificativi_verificati",
            "score": 1.0,
            "reasons": sorted({str(item or "") for item in list(best.get("reasons") or [])}),
            "rg_only": False,
            "receipt_reference": {
                "fascicolo_id": str(best.get("id") or ""),
                "deposito_id": str(best.get("deposito_id") or ""),
                "original_message_id": str(best.get("original_message_id") or ""),
                "provider_message_id": str(best.get("provider_message_id") or ""),
                "source_message_id": str(best.get("source_message_id") or ""),
                "idbusta": str(best.get("idbusta") or ""),
                "recipient": str(best.get("recipient") or ""),
                "strategy": reference_strategy,
                "matched_by": matched_by,
            },
        }

    eligible = [candidate for candidate in candidates if not candidate.get("identity_conflicts")]
    ricevute_ministeriali = [candidate for candidate in eligible if candidate.get("esito_ministeriale_identifica_fascicolo")]
    if ricevute_ministeriali:
        ids = {str(candidate["id"]) for candidate in ricevute_ministeriali}
        return {
            "fascicolo_id": next(iter(ids)) if len(ids) == 1 else "",
            "status": "ruolo_certificato_ufficio" if len(ids) == 1 else "identita_ambigua",
            "score": 1.0,
            "reasons": ["R.G. e ufficio coincidenti con l'esito finale di EsitoAtto.xml"],
            "rg_only": False,
            "receipt_reference": {},
        }
    verified = [candidate for candidate in eligible if all(
        (candidate.get("identity_evidence") or {}).get(key)
        for key in ("rg_match", "client_name_match", "office_match")
    )]
    best = verified[0] if verified else eligible[0] if eligible else {}
    score = float(best.get("score") or 0.0)
    reasons = {str(item or "") for item in list(best.get("reasons") or [])}
    # Il solo RG dedotto dal testo resta insufficiente; il solo RG certificato
    # dall'ufficio no: e' l'identificativo del procedimento.
    rg_only = bool(best) and reasons == {"RG coincidente"}
    fascicolo_id = str(best.get("id") or "") if verified and score >= threshold and not rg_only else ""
    tied = [candidate for candidate in verified if float(candidate.get("score") or 0.0) >= threshold and abs(float(candidate.get("score") or 0.0) - score) < 0.001]
    if fascicolo_id and len({str(candidate.get("id") or "") for candidate in tied}) > 1:
        fascicolo_id = ""
        status = "identita_ambigua"
    elif fascicolo_id:
        status = "automatico"
    elif not eligible and candidates:
        status = "identita_discordante"
    elif eligible and not verified:
        status = "identita_incompleta"
    elif rg_only:
        status = "rg_non_sufficiente"
    elif candidates:
        status = "proposte"
    else:
        status = "nessun_candidato"
    return {
        "fascicolo_id": fascicolo_id,
        "status": status,
        "score": score,
        "reasons": sorted(reasons),
        "rg_only": rg_only,
        "receipt_reference": {},
    }


def profilo_processuale_presente(parsed: dict[str, Any]) -> bool:
    """Il messaggio porta un atto del procedimento, non solo una ricevuta.

    Stessa sostanza del controllo che la lettura del fascicolo fa gia' in
    `pct/fascicolo_lettura/pec.py`: senza un evento o un oggetto processuale
    riconosciuto, l'RG nel testo resta un indizio.
    """
    profilo = parsed.get("procedural_profile") if isinstance(parsed.get("procedural_profile"), dict) else {}
    if not profilo:
        return False
    if list(profilo.get("eventi") or profilo.get("events") or []):
        return True
    return any(
        clean_text(profilo.get(chiave))
        for chiave in ("oggetto_evento", "descrizione_evento", "giudice", "cancelleria", "tipo_atto")
    )


def _profile_party_values(profile: dict[str, Any]) -> list[str]:
    values: list[str] = []
    for key in (
        "cliente",
        "parte_processuale",
        "soggetto_processuale",
        "attore_principale",
        "convenuto_principale",
        "parti_processuali",
        "soggetti_processuali",
    ):
        value = profile.get(key)
        if isinstance(value, list):
            values.extend(str(item or "") for item in value)
        else:
            values.append(str(value or ""))
    out: list[str] = []
    seen: set[str] = set()
    for value in values:
        clean = clean_text(value, 220).strip(" ;,")
        key = clean.casefold()
        if clean and key not in seen:
            seen.add(key)
            out.append(clean)
    return out


def _profile_party_label(label: str) -> str:
    raw = clean_text(label, 80).strip(" .;:-").lower()
    mapping = {
        "ricorr. principale": "Ricorrente principale",
        "ricorrente principale": "Ricorrente principale",
        "attore principale": "Attore principale",
        "resist. principale": "Resistente principale",
        "resistente principale": "Resistente principale",
        "conv. principale": "Convenuto principale",
        "conven. principale": "Convenuto principale",
        "convenuto principale": "Convenuto principale",
        "convenuta principale": "Convenuto principale",
        "parte": "Parte",
        "soggetto processuale": "Soggetto processuale",
    }
    return mapping.get(raw, clean_text(label, 80).strip(" .;:-") or "Parte processuale")


def _append_profile_party(
    values: list[str],
    structured: list[dict[str, str]],
    *,
    role: str,
    value: Any,
    source: str,
) -> str:
    name = _trim_profile_label_value(
        clean_text(value, 240).strip(" ;,"),
        ("Ufficio", "RG", "Numero Ruolo", "DEPOSITO TELEMATICO", "IdMsg", "Impronta"),
    )
    if not name:
        return ""
    key = name.casefold()
    if all(existing.casefold() != key for existing in values):
        values.append(name)
    role_label = _profile_party_label(role)
    if all(
        item.get("nome", "").casefold() != key or item.get("ruolo", "").casefold() != role_label.casefold()
        for item in structured
    ):
        structured.append({"ruolo": role_label, "nome": name, "valore": name, "fonte": source, "origine": source})
    return name


def _resolve_profile_office_from_code(codice_ufficio: str, fallback: str = "") -> tuple[str, dict[str, str]]:
    code = clean_text(codice_ufficio, 80).strip()
    if not code:
        return clean_text(fallback, 180), {}
    try:
        from pct.uffici_giudiziari import risolvi_ufficio

        row = risolvi_ufficio(code)
    except Exception:
        row = None
    if not isinstance(row, dict):
        return clean_text(fallback, 180), {"codice_ufficio": code}
    office_name = clean_text(
        row.get("nome")
        or row.get("descrizione_ministero")
        or row.get("comune_ministero")
        or fallback,
        180,
    )
    return office_name, {
        "codice_ufficio": code,
        "codice_iusentra": clean_text(row.get("codice") or "", 80),
        "codice_ministero": clean_text(row.get("codice_ministero") or code, 80),
        "nome": office_name,
    }


def _trim_profile_label_value(value: Any, stop_labels: Iterable[str]) -> str:
    text = clean_text(value, 260)
    if not text:
        return ""
    pattern = r"\b(?:" + "|".join(re.escape(label) for label in stop_labels) + r")\s*:"
    parts = re.split(pattern, text, maxsplit=1, flags=re.I)
    # La formula della cancelleria segue il nome senza etichetta: «… REGGIO CALABRIA Si da' atto che …».
    parts = re.split(r"\bSi\s+d[aàá]\s*['’]?\s*atto\b", parts[0], maxsplit=1, flags=re.I)
    return clean_text(parts[0], 240).strip(" .;:-")


def build_pct_deposit_correlation(
    parsed: dict[str, Any],
    *,
    xml_texts: dict[str, str] | None = None,
    mime_sha256: str = "",
) -> dict[str, Any]:
    """Costruisce la chiave di correlazione PCT senza usare mai il solo RG."""

    existing = parsed.get("pct_deposit_correlation") if isinstance(parsed.get("pct_deposit_correlation"), dict) else {}
    if existing and not xml_texts and not mime_sha256:
        return existing
    headers = parsed.get("headers") if isinstance(parsed.get("headers"), dict) else {}
    body = parsed.get("body") if isinstance(parsed.get("body"), dict) else {}
    fields = parsed.get("fields") if isinstance(parsed.get("fields"), dict) else {}
    profile = parsed.get("procedural_profile") if isinstance(parsed.get("procedural_profile"), dict) else {}
    sources = xml_texts or {}
    xml_joined = "\n".join(str(value or "") for value in sources.values())
    text = "\n".join(
        [
            str(headers.get("subject") or ""),
            str(body.get("text") or ""),
            str(body.get("html_text") or ""),
            xml_joined,
        ]
    )
    text_for_tags = text.replace("<![CDATA[", " ").replace("]]>", " ")
    readable = clean_text(re.sub(r"<[^>]+>", " ", text_for_tags), 30000)
    rg_values = list(parsed.get("rg_candidates") or extract_rg_candidates(readable))
    id_msg_mitt = xml_tag_value(xml_joined, ("IdMsgMitt", "idMsgMitt"))
    source_message_id = xml_tag_value(xml_joined, ("IdMsg", "IDMSG", "idMsg"))
    message_id = _pct_token(headers.get("message_id") or source_message_id or "", 240)
    idbusta = (
        xml_tag_value(xml_joined, ("IDBUSTA", "IdBusta", "idBusta", "id_busta"))
        or _first_pct_regex(
            readable,
            (
                r"\bID\s*BUSTA\s*[:=]\s*([A-Za-z0-9._/-]{4,64})",
                r"\bIDBUSTA\s*[:=]\s*([A-Za-z0-9._/-]{4,64})",
                r"\bIdBusta\s*[:=]\s*([A-Za-z0-9._/-]{4,64})",
            ),
        )
    )
    ref_id = (
        xml_tag_value(xml_joined, ("RefId", "RefID", "refId", "RiferimentoId"))
        or _first_pct_regex(
            f"{readable}\n{id_msg_mitt}",
            (
                r"\[(RefID[_-][A-Za-z0-9._-]{3,120})\]",
                r"\bRefID\s*[:=_-]\s*([A-Za-z0-9._-]{3,120})",
                r"\bRiferimento\s+ID\s*[:=_-]\s*([A-Za-z0-9._-]{3,120})",
            ),
        )
    )
    practice_code = _first_pct_regex(
        id_msg_mitt,
        (
            r"\[([A-Z]{1,6}\d{2,}-[A-Za-z0-9._-]{2,80})\]",
            r"\b([A-Z]{1,6}\d{2,}-[A-Za-z0-9._-]{2,80})\b",
        ),
    )
    impronta = (
        xml_tag_value(xml_joined, ("Impronta", "Hash", "DigestValue"))
        or _first_pct_regex(
            readable,
            (
                r"\b(?:impronta|sha-?256|sha-?1|hash)\b[^A-Za-z0-9+/=]{0,24}([A-Za-z0-9+/=_-]{20,128})",
            ),
        )
    )
    document_name = _first_pct_regex(
        id_msg_mitt,
        (r"\bDEPOSITO\s+TELEMATICO\s*:\s*(.+?)\s+RG\s*:",),
        limit=260,
    )
    atto = (
        document_name
        or xml_tag_value(xml_joined, ("NomeFile", "NOMEFILE", "NomeAtto", "Atto"))
        or _first_pct_regex(readable, (r"\bNOME\s+FILE\s*[:=]\s*([^\r\n]+)",), limit=260)
        or clean_text(profile.get("oggetto_evento") or profile.get("tipo_evento") or "", 260)
    )
    technical_filename = (
        xml_tag_value(xml_joined, ("NomeFile", "NOMEFILE", "NomeAtto", "Atto"))
        or _first_pct_regex(readable, (r"\bNOME\s+FILE\s*[:=]\s*([^\r\n]+)",), limit=260)
    )
    ufficio = clean_text(profile.get("ufficio") or "", 220)
    if not ufficio:
        ufficio = _first_pct_regex(
            readable,
            (
                r"\b((?:Tribunale|Corte d['’]Appello|Giudice di Pace|Corte di Cassazione|TAR|Consiglio di Stato)\s+di\s+[A-Za-zÀ-ÿ' ]{3,60})",
                r"\bUfficio(?:\s+giudiziario)?\s*[:=-]\s*([^\r\n]+)",
            ),
            limit=220,
        )
    parties = _profile_party_values(profile)
    if not parties:
        sender = (fields.get("mittente") or {}).get("value") if isinstance(fields.get("mittente"), dict) else {}
        if isinstance(sender, dict):
            parties = [clean_text(sender.get("name") or sender.get("email") or "", 220)]
    strategy = "manual_review"
    key = ""
    manual_review = False
    if idbusta:
        strategy = "idbusta"
        key = f"idbusta:{idbusta}"
    elif ref_id:
        strategy = "ref_id"
        key = f"refid:{ref_id}"
    elif message_id:
        strategy = "message_id"
        key = f"message-id:{message_id}"
    elif impronta:
        strategy = "impronta"
        key = f"impronta:{impronta}"
    elif rg_values and ufficio and atto and parties:
        strategy = "controlled_compound"
        compound = {
            "rg": rg_values[0],
            "ufficio": ufficio.casefold(),
            "atto": atto.casefold(),
            "parti": [item.casefold() for item in parties[:4]],
        }
        key = f"compound:{sha256_json(compound)[:24]}"
    else:
        manual_review = True
    warnings: list[str] = []
    if rg_values and not key:
        warnings.append("Il numero RG da solo non è sufficiente per collegare il deposito.")
    if key and strategy == "controlled_compound":
        warnings.append("Correlazione composta: richiede RG, ufficio, atto e parte coerenti; non usare se un elemento è ambiguo.")
    return {
        "strategy": strategy,
        "key": key,
        "idbusta": idbusta,
        "ref_id": ref_id,
        "practice_code": practice_code,
        "message_id": message_id,
        "source_message_id": _pct_token(source_message_id, 240),
        "impronta": impronta,
        "mime_sha256": _pct_token(mime_sha256, 80),
        "rg": rg_values[0] if rg_values else "",
        "rg_candidates": rg_values,
        "ufficio": ufficio,
        "atto": atto,
        "document_name": document_name,
        "technical_filename": technical_filename,
        "parties": parties,
        "manual_review": manual_review,
        "warnings": warnings,
    }


def build_pct_deposit_receipt_profile(
    parsed: dict[str, Any],
    *,
    xml_texts: dict[str, str] | None = None,
) -> dict[str, Any]:
    headers = parsed.get("headers") if isinstance(parsed.get("headers"), dict) else {}
    body = parsed.get("body") if isinstance(parsed.get("body"), dict) else {}
    sources = xml_texts or {}
    daticert = [value for name, value in sources.items() if name.casefold() == "daticert.xml"]
    xml_joined = "\n".join(
        str(value or "") for name, value in sources.items()
        if name.casefold() != "daticert.xml"
    )
    raw_text = "\n".join(
            [
                str(headers.get("subject") or ""),
                str(body.get("text") or ""),
                str(body.get("html_text") or ""),
                re.sub(r"<[^>]+>", " ", xml_joined),
            ]
    )
    raw_text = raw_text.replace("<![CDATA[", " ").replace("]]>", " ")
    readable = clean_text(
        re.sub(r"<[^>]+>", " ", raw_text),
        30000,
    )
    description = xml_tag_value(xml_joined, ("DescrizioneEsito", "descrizioneEsito")) or _first_pct_regex(
        readable,
        (r"\bDescrizione\s+esito\s*[:=]\s*(.+)",),
        limit=1200,
    )
    outcome_raw = xml_tag_value(xml_joined, ("CodiceEsito", "codiceEsito")) or _first_pct_regex(
        readable,
        (r"\bCodice\s+esito\s*[:=]?\s*(-?\d+)",),
        limit=20,
    )
    data = xml_tag_value(xml_joined, ("Data", "data"))
    ora = xml_tag_value(xml_joined, ("Ora", "ora"))
    zone_match = re.search(r"<(?:\w+:)?Ora\b[^>]*\bzoneDesignator=[\"']([^\"']+)[\"']", xml_joined or "", flags=re.I)
    zone = _pct_token(zone_match.group(1) if zone_match else "", 20)
    provider_time = istante_daticert(daticert[0]) if len(daticert) == 1 else None
    occurred_at = provider_time.isoformat() if provider_time else ""
    if data and ora:
        clean_time = ora.replace(".", ":")
        clean_zone = zone
        if re.match(r"^[+-]\d{4}$", clean_zone):
            clean_zone = f"{clean_zone[:3]}:{clean_zone[3:]}"
        occurred_at = f"{data}T{clean_time}{clean_zone}" if clean_zone else f"{data}T{clean_time}"
    id_msg_mitt = xml_tag_value(xml_joined, ("IdMsgMitt", "idMsgMitt"))
    document_name = _first_pct_regex(id_msg_mitt, (r"\bDEPOSITO\s+TELEMATICO\s*:\s*(.+?)\s+RG\s*:",), limit=260)
    status = ""
    try:
        outcome_code = int(outcome_raw)
    except (TypeError, ValueError):
        outcome_code = None
    lower_description = description.casefold()
    if outcome_code == 2 or "accettazione manuale avvenuta con successo" in lower_description:
        status = "accepted_manually"
    elif outcome_code == -1 and _pct_controls_non_blocking_acceptance(lower_description):
        status = "awaiting_clerk_confirmation"
    elif outcome_code is not None and outcome_code < 0:
        status = "technical_error"
    elif outcome_code is not None:
        status = "technical_check"
    esiti_atto = [
        testo for nome, testo in sources.items()
        if nome.rsplit(":", 1)[-1].replace("\\", "/").rsplit("/", 1)[-1].casefold() == "esitoatto.xml"
    ]
    esito_ministeriale = {}
    if len(esiti_atto) == 1:
        [xml_esito] = esiti_atto
        correlazione_xml = build_pct_deposit_correlation({}, xml_texts={"EsitoAtto.xml": xml_esito})
        codice_xml = xml_tag_value(xml_esito, ("CodiceEsito",))
        ruolo_xml = xml_tag_value(xml_esito, ("NumeroRuolo",))
        if (codice_xml and codice_xml == outcome_raw and ruolo_xml
                and correlazione_xml.get("idbusta") and correlazione_xml.get("source_message_id")):
            esito_ministeriale = {
                "idbusta": correlazione_xml["idbusta"],
                "source_message_id": correlazione_xml["source_message_id"],
                "numero_ruolo": ruolo_xml, "codice_esito": outcome_code,
            }
    return {
        "outcome_code": outcome_code,
        "outcome_code_raw": str(outcome_raw or ""),
        "description": description,
        "occurred_at": occurred_at,
        "numero_ruolo": xml_tag_value(xml_joined, ("NumeroRuolo", "numeroRuolo")) or (parsed.get("rg_candidates") or [""])[0],
        "numero_ruolo_certificato": xml_tag_value(xml_joined, ("NumeroRuolo", "numeroRuolo")),
        "document_name": document_name,
        "status": status,
        "requires_redeposit": bool(outcome_code is not None and outcome_code < 0 and not _pct_controls_non_blocking_acceptance(lower_description)),
        **({"esito_ministeriale": esito_ministeriale} if esito_ministeriale else {}),
    }


def esito_finale_xml_pec(profilo: dict[str, Any], ricevuta: dict[str, Any], stage: str,
                        correlation: dict[str, Any]) -> dict[str, Any]:
    xml = ricevuta.get("esito_ministeriale") or {}
    codice = xml.get("codice_esito")
    finale = ((stage in {"accettazione_deposito", "intervento_cancelleria"} and codice == 2)
              or (stage == "rifiuto_deposito" and codice == -1))
    fonte = _normalised_message_id_value(xml.get("source_message_id"))
    if (profilo.get("fonte_certa") == "giustizia" and finale and xml.get("numero_ruolo")
            and xml.get("idbusta") and xml["idbusta"] == correlation.get("idbusta")
            and fonte and fonte == _normalised_message_id_value(correlation.get("source_message_id"))):
        return xml
    return {}


#: Dopo la data: «l'udienza del 10/12/2026 è revocata», «… del 10/12/2026 è rinviata al …».
#: Quella data non è più un appuntamento: non si propone e non si presidia.
_DATA_SUPERATA = re.compile(
    r"^\s*(?:(?:ore|h\.?)\s*)?(?:\d{1,2}[:.]\d{2}\s*)?[,)]?\s*"
    r"(?:(?:e['’`]|è|é|viene|verr[aà]|sar[aà]|risulta|resta|deve\s+intendersi|stat[ao])\s+)*"
    r"(?:revocat|annullat|sostituit|superat|rinviat|differit|spostat|anticipat|posticipat|cancellat|non\s+si\s+terr)",
    re.IGNORECASE,
)


def data_superata(seguito: str) -> bool:
    """Il testo che segue una data dice che quella data è stata revocata o spostata."""
    return bool(_DATA_SUPERATA.match(str(seguito or "")))


def extract_procedural_dates(sources: dict[str, str], plain_text: str = "") -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str, str]] = set()
    numeric_date_pattern = r"\d{1,2}\s*[./-]\s*\d{1,2}\s*[./-]\s*\d{2,4}"
    textual_date_pattern = (
        r"\d{1,2}\s+(?:gen(?:naio)?|feb(?:braio)?|mar(?:zo)?|apr(?:ile)?|mag(?:gio)?|"
        r"giu(?:gno)?|lug(?:lio)?|ago(?:sto)?|sett?(?:embre)?|ott(?:obre)?|"
        r"nov(?:embre)?|dic(?:embre)?)\.?\s+\d{4}"
    )
    date_pattern = rf"(?:{numeric_date_pattern}|{textual_date_pattern})"
    weekday_pattern = (
        r"(?:(?:luned[iì]|marted[iì]|mercoled[iì]|gioved[iì]|venerd[iì]|sabato|domenica)\s*,?\s*)?"
    )
    connector_pattern = (
        r"(?:per il giorno del|per il giorno|nel giorno|del giorno|al giorno|"
        r"alla data del|la data del|alla data|in data|fissata per|fissato per|"
        r"entro il|entro|alli|all['’]|alla|del|per il|per|al|il|di)"
    )
    hearing_labels = r"udienza|pubblica udienza|camera di consiglio|comparizione|rinvio|discussione"
    deadline_labels = r"termine|scadenza|deposito|costituzione"

    def contextual_patterns(*, include_deposit_labels: bool = True) -> tuple[str, ...]:
        patterns = [
            rf"\b(?P<label>{hearing_labels})\b[^\n]{{0,180}}?\b{connector_pattern}\s+{weekday_pattern}(?P<date>{date_pattern})",
        ]
        if include_deposit_labels:
            patterns.append(
                rf"\b(?P<label>{deadline_labels})\b[^\n]{{0,180}}?\b{connector_pattern}\s+{weekday_pattern}(?P<date>{date_pattern})"
            )
        else:
            patterns.append(
                rf"\b(?P<label>termine|scadenza)\b[^\n]{{0,180}}?\b{connector_pattern}\s+{weekday_pattern}(?P<date>{date_pattern})"
            )
        return tuple(patterns)

    def add_candidate(
        *,
        source: str,
        label: str,
        raw_date: str,
        context: str,
        confidence: float,
        event_time: str = "",
        seguito: str = "",
    ) -> None:
        if data_superata(seguito):
            return
        iso_date = parse_italian_date(raw_date)
        if not iso_date:
            return
        clean_label = clean_text(label or "Data processuale", 80)
        clean_context = clean_text(context, 260)
        from pct.fascicolo_document_presidio import _is_identity_document_expiry

        if _is_identity_document_expiry(clean_context):
            return
        if not event_time and not clean_context.casefold().startswith("nome documento:"):
            time_match = re.search(r"(?<![\d./])\b(?:ore|h\.?)?\s*((?:[01]?\d|2[0-3])[:.][0-5]\d)(?!\d|[./]\d)\b", clean_context, flags=re.I)
            event_time = time_match.group(1) if time_match else ""
        event_time = clean_text(event_time, 10).replace(".", ":")
        url_match = re.search(r"https?://[^\s<>\"']+", clean_context, flags=re.I)
        rg_match = re.search(r"\bRG\s*(\d{1,8}\s*/\s*\d{4})\b", clean_context, flags=re.I)
        semantic_hint = clean_text(
            url_match.group(0).rstrip("),.;")
            if url_match
            else rg_match.group(1).replace(" ", "")
            if rg_match
            else "",
            260,
        ).casefold()
        key = (iso_date, clean_label.lower(), clean_text(source, 120), event_time, semantic_hint)
        if key in seen:
            return
        seen.add(key)
        candidates.append(
            {
                "date": iso_date,
                "raw_date": raw_date,
                "label": clean_label,
                "source": clean_text(source, 180),
                "context": clean_context,
                "time": event_time,
                "confidence": round(max(0.0, min(1.0, confidence)), 3),
            }
        )

    def event_time_after_match(searchable: str, match: re.Match[str]) -> str:
        line_end = searchable.find("\n", match.end())
        if line_end < 0:
            line_end = len(searchable)
        trailing_context = searchable[match.end() : min(line_end, match.end() + 80)]
        trailing_context = re.split(r"[.;\n]", trailing_context, maxsplit=1)[0]
        local_context = f"{match.group(0)} {trailing_context}"
        time_match = re.search(r"(?<![\d./])\b(?:ore|h\.?)?\s*((?:[01]?\d|2[0-3])[:.][0-5]\d)(?!\d|[./]\d)\b", local_context, flags=re.I)
        return time_match.group(1) if time_match else ""

    def searchable_text(value: str) -> str:
        without_tags = re.sub(r"<[^>]+>", " ", str(value or "")).replace("\r\n", "\n").replace("\r", "\n")
        lines = [re.sub(r"[^\S\n]+", " ", line).strip() for line in without_tags.split("\n")]
        return "\n".join(line for line in lines if line)[:20000]

    tag_labels = {
        "DataUdienza": "Udienza",
        "DataScadenza": "Scadenza",
        "DataTermine": "Termine",
        "DataComparizione": "Comparizione",
        "DataCameraConsiglio": "Camera di consiglio",
    }
    for source, text in sources.items():
        source_probe = clean_text(source, 260).casefold()
        if any(marker in source_probe for marker in ("udienza", "termine", "scadenza")):
            source_label = "termine" if any(marker in source_probe for marker in ("termine", "scadenza")) else "udienza"
            for source_date in re.finditer(date_pattern, source_probe, flags=re.I):
                add_candidate(
                    source=source,
                    label=source_label,
                    raw_date=source_date.group(0),
                    context=f"Nome documento: {source}",
                    confidence=0.72,
                )
        for tag, label in tag_labels.items():
            value = xml_tag_value(text, (tag,))
            if value:
                add_candidate(source=source, label=label, raw_date=value, context=f"{tag}: {value}", confidence=0.94)
        searchable = searchable_text(text)
        for pattern in contextual_patterns():
            for match in re.finditer(pattern, searchable, flags=re.I):
                start = max(0, match.start() - 90)
                end = min(len(searchable), match.end() + 120)
                label = match.group("label")
                snippet = match.group(0).lower()
                if label.lower() == "deposito" and re.search(
                    r"[.;]\s*(?:fiss\w*\s+(?:inoltre\s+)?)?(?:udienza|comparizione|discussione|rinvio)\b",
                    snippet,
                    flags=re.I,
                ):
                    continue
                if "termine" in snippet and label.lower() in {
                    "udienza",
                    "pubblica udienza",
                    "camera di consiglio",
                    "comparizione",
                    "rinvio",
                    "discussione",
                }:
                    label = "termine"
                add_candidate(
                    source=source,
                    label=label,
                    raw_date=match.group("date"),
                    context=searchable[start:end],
                    confidence=0.88,
                    event_time=event_time_after_match(searchable, match),
                    seguito=searchable[match.end("date"):match.end("date") + 80],
                )
    if plain_text:
        searchable = searchable_text(plain_text)
        for pattern in contextual_patterns(include_deposit_labels=False):
            for match in re.finditer(pattern, searchable, flags=re.I):
                start = max(0, match.start() - 90)
                end = min(len(searchable), match.end() + 120)
                label = match.group("label")
                if "termine" in match.group(0).lower() and label.lower() in {
                    "udienza",
                    "pubblica udienza",
                    "camera di consiglio",
                }:
                    label = "termine"
                add_candidate(
                    source="corpo PEC",
                    label=label,
                    raw_date=match.group("date"),
                    context=searchable[start:end],
                    confidence=0.74,
                    event_time=event_time_after_match(searchable, match),
                    seguito=searchable[match.end("date"):match.end("date") + 80],
                )
    timed_keys = {
        (
            clean_text(item.get("date") or "", 20),
            _procedural_date_kind(item),
            clean_text(item.get("source") or "", 180).casefold(),
        )
        for item in candidates
        if clean_text(item.get("time") or "", 10)
    }
    normalized = [
        item
        for item in candidates
        if not (
            not clean_text(item.get("time") or "", 10)
            and clean_text(item.get("context") or "", 260).casefold().startswith("nome documento:")
            and (
                clean_text(item.get("date") or "", 20),
                _procedural_date_kind(item),
                clean_text(item.get("source") or "", 180).casefold(),
            )
            in timed_keys
        )
    ]
    return sorted(
        normalized,
        key=lambda item: (
            str(item.get("date") or ""),
            str(item.get("time") or ""),
            str(item.get("source") or ""),
            str(item.get("context") or ""),
        ),
    )


def receipt_type_from_text(text: str) -> tuple[str, list[str]]:
    """Tipo di ricevuta PEC dal solo testo (fallback quando mancano daticert e X-Ricevuta).

    La prima riga e' l'oggetto: conta solo il suo prefisso fisso («CONSEGNA:», «AVVISO DI NON
    ACCETTAZIONE:»…), non l'oggetto originale che lo segue; il resto e' letto solo per le frasi
    standard dei gestori, tipi negativi prima dei positivi (d.P.R. 68/2005; d.m. 2/11/2005).
    """
    value = str(text or "")
    subject = value.partition("\n")[0]
    label, source = classifica_ricevuta_pec(subject, value)
    return (label, [source]) if label else ("", [])


def extract_rg_candidates(text: str) -> list[str]:
    patterns = [
        re.compile(r"\bR\.?\s*G\.?\s*(?:n\.?|numero)?\s*[:\-]?\s*(\d{1,7})\s*/\s*(\d{4})\b", re.I),
        re.compile(r"\bRegistro\s+Generale\s*(?:n\.?|numero)?\s*[:\-]?\s*(\d{1,7})\s*/\s*(\d{4})\b", re.I),
        re.compile(r"\bRG\s*(\d{1,7})-(\d{4})\b", re.I),
    ]
    values: list[str] = []
    seen: set[str] = set()
    for pattern in patterns:
        for match in pattern.finditer(text or ""):
            value = f"{match.group(1)}/{match.group(2)}"
            if value not in seen:
                seen.add(value)
                values.append(value)
    return values


def _first_profile_value(text: str, patterns: Iterable[str], *, limit: int = 180) -> str:
    for pattern in patterns:
        match = re.search(pattern, text or "", flags=re.I | re.M)
        if match:
            value = match.group(1) if match.groups() else match.group(0)
            return clean_text(value, limit).strip(" .;:-")
    return ""


def _profile_lines_value(text: str, label: str, *, limit: int = 180) -> str:
    return _first_profile_value(text, (rf"^[ \t]*{re.escape(label)}[ \t]*:[ \t]*(.+?)[ \t]*$",), limit=limit)


PROFILE_INLINE_LABELS = (
    "Sez/Coll.",
    "Tipo procedimento",
    "Numero di Ruolo generale",
    "Numero Ruolo",
    "Giudice",
    "Attore Principale",
    "Convenuto Principale",
    "Convenuta Principale",
    "Conv. principale",
    "Conven. principale",
    "Ricorr. principale",
    "Ricorrente principale",
    "Resist. principale",
    "Resistente principale",
    "Cliente",
    "Assistito",
    "Parte assistita",
    "Parte processuale",
    "Soggetto processuale",
    "Oggetto",
    "Descrizione",
    "Note",
    "Registrato da",
    "Data Evento",
    "Tipo Evento",
    "CodiceUG",
    "CodiceFiscaleDestinatario",
)


def _profile_value(text: str, labels: str | Iterable[str], *, limit: int = 180) -> str:
    label_values = (labels,) if isinstance(labels, str) else tuple(labels)
    for label in label_values:
        lookahead = "|".join(re.escape(item) for item in PROFILE_INLINE_LABELS if item != label)
        match = re.search(
            rf"\b{re.escape(label)}\s*:(?!\s*(?:{lookahead})\s*:)\s*(.+?)"
            rf"(?=\s+(?:{lookahead})\s*:|\s+Notificato\s+alla\s+PEC|\s+--|$)",
            text or "",
            flags=re.I | re.S,
        )
        if match:
            return clean_text(match.group(1), limit).strip(" .;:-")
        line_value = _profile_lines_value(text, label, limit=limit)
        if line_value:
            return line_value
    return ""


def _hearing_datetime_from_text(text: str) -> str:
    patterns = (
        r"\bFISSAT[AO]?\s+UDIENZA[^\n]{0,160}?\bIL\s+(\d{1,2}/\d{1,2}/\d{4}\s+\d{1,2}[:.]\d{2})",
        r"\bUDIENZA[^\n]{0,160}?\bIL\s+(\d{1,2}/\d{1,2}/\d{4}\s+\d{1,2}[:.]\d{2})",
        r"\bUDIENZA[^\n]{0,160}?\b(\d{1,2}/\d{1,2}/\d{4})\s+(?:ore\s+)?(\d{1,2}[:.]\d{2})",
    )
    for pattern in patterns:
        match = re.search(pattern, text or "", flags=re.I)
        if match:
            if len(match.groups()) == 2:
                return clean_text(f"{match.group(1)} {match.group(2).replace('.', ':')}", 80)
            return clean_text(match.group(1).replace(".", ":"), 80)
    return ""


def build_pec_procedural_profile(
    *,
    subject: str = "",
    body_text: str = "",
    xml_texts: dict[str, str] | None = None,
    rg_candidates: list[str] | None = None,
    sent_date: str = "",
    delivery_date: str = "",
    event_type: str = "",
    semantic_context: dict[str, Any] | None = None,
    fonte_certa: str | None = None,
) -> dict[str, Any]:
    """Estrae una scheda operativa da EML/XML per ragionamento da studio legale.

    `fonte_certa` è la fonte ufficiale del mittente (vedi
    `pec_profilo_ufficio.fonte_certa`): stringa vuota quando chi scrive non è
    un ufficio. In quel caso un Comunicazione.xml allegato, un avviso della
    Giustizia amministrativa copiato nel testo o l'indirizzo di una cancelleria
    citato nel corpo non valgono come dati certificati. `None` (chiamanti che
    non conoscono il mittente) conserva il comportamento precedente.
    """
    mittente_incerto = fonte_certa is not None and not fonte_certa

    sources = xml_texts or {}
    xml_joined = "\n".join(str(value or "") for value in sources.values())
    haystack = "\n".join([subject or "", body_text or "", xml_joined])
    haystack = haystack.replace("<![CDATA[", " ").replace("]]>", " ")
    readable = re.sub(r"<[^>]+>", " ", haystack)
    rg_values = list(rg_candidates or extract_rg_candidates(readable))
    office = _first_profile_value(
        readable,
        (
            r"^\s*((?:GIUDICE DI PACE|TRIBUNALE|CORTE D['’]APPELLO|CORTE DI CASSAZIONE|PROCURA|TAR|CONSIGLIO DI STATO)\s+(?:di|DI)\s+[^\n.]+)\.?\s*$",
            r"\bUfficio(?:\s+giudiziario)?\s*[:\-]\s*([^\n]+)",
            r"\bCancelleria\s+(?:del|della|di)\s+([^\n]+)",
        ),
    )
    avviso_ga = (
        {} if mittente_incerto or (fonte_certa and fonte_certa != "giustizia_amministrativa")
        else pec_profilo_ufficio.avviso_giustizia_amministrativa(readable)
    )
    if not office:
        # Fonti certe prima dell'etichetta della regola: PEC della cancelleria,
        # oggetto ministeriale del deposito, avviso della Giustizia amministrativa.
        office = (
            ("" if mittente_incerto else pec_profilo_ufficio.ufficio_da_pec(readable))
            or pec_profilo_ufficio.ufficio_da_oggetto(subject)
            or avviso_ga.get("ufficio", "")
        )
    if not office:
        context = semantic_context or {}
        hint = clean_text(context.get("office_hint") or "", 160)
        office = "" if pec_profilo_ufficio.ufficio_generico(hint) else hint

    codice_ufficio_value = xml_tag_value(xml_joined, ("CodiceUG", "codiceUG", "Ufficio"))
    resolved_office, office_registry = _resolve_profile_office_from_code(codice_ufficio_value, office)
    if resolved_office:
        office = resolved_office

    oggetto_xml = ""
    comunicazione_ministeriale = {}
    if not mittente_incerto:
        # La cancelleria può indicare l'evento solo nel tag, senza ripeterlo
        # come riga «Oggetto:» nel corpo. Il subject della busta è generico.
        comunicazioni = [
            testo for nome, testo in sources.items()
            if nome.rsplit(":", 1)[-1].replace("\\", "/").rsplit("/", 1)[-1].casefold() == "comunicazione.xml"
        ]
        for testo in comunicazioni:
            oggetto_xml = clean_text(xml_tag_value(testo, ("Oggetto",)), 280)
            if oggetto_xml:
                break
        if fonte_certa == "giustizia" and len(comunicazioni) == 1 and oggetto_xml:
            [comunicazione] = comunicazioni
            ruolo_xml = xml_tag_value(comunicazione, ("NumeroRuolo",))
            ufficio_xml = xml_tag_value(comunicazione, ("CodiceUG",))
            contenuto_xml = xml_tag_value(comunicazione, ("Contenuto",))
            if ruolo_xml and ufficio_xml and contenuto_xml:
                comunicazione_ministeriale = {
                    "oggetto": oggetto_xml, "contenuto": contenuto_xml,
                    "numero_ruolo": ruolo_xml, "codice_ufficio": ufficio_xml,
                }

    profile = {
        "ufficio": office,
        "cancelleria": _first_profile_value(
            readable,
            (
                r"\bcancelliere\s+([A-ZÀ-Ü][A-ZÀ-Ü'’.\s-]{2,})\s+ha\s+provveduto",
                r"\bRegistrato\s+da\s+([A-ZÀ-Ü][A-ZÀ-Ü'’.\s-]{2,})",
            ),
        ),
        "registrato_da": _profile_value(readable, "Registrato da"),
        "sezione": _profile_value(readable, ("Sezione", "Sez/Coll.")),
        "tipo_procedimento": _profile_value(readable, "Tipo procedimento", limit=240),
        "numero_rg": _profile_value(readable, ("Numero di Ruolo generale", "Numero Ruolo")) or (rg_values[0] if rg_values else ""),
        # Numero di ruolo letto dai tag ministeriali di Comunicazione.xml /
        # EsitoAtto.xml: e' un dato certificato dall'ufficio, non un'inferenza
        # sul testo, e come tale vale come prova nel collegamento al fascicolo.
        # Un Comunicazione.xml allegato da chi non è un ufficio non certifica nulla.
        "numero_ruolo_certificato": "" if mittente_incerto else xml_tag_value(xml_joined, ("NumeroRuolo", "numeroRuolo")),
        "numero_ruolo_fonte": "xml_ministeriale" if not mittente_incerto and xml_tag_value(xml_joined, ("NumeroRuolo", "numeroRuolo")) else "testo",
        "giudice": _profile_value(readable, "Giudice"),
        "cliente": _profile_value(
            readable,
            (
                "Cliente",
                "Assistito",
                "Parte assistita",
                "Nominativo cliente",
                "Nome cliente",
                "Denominazione cliente",
            ),
            limit=240,
        ),
        "parte_processuale": _profile_value(
            readable,
            (
                "Parte",
                "Soggetto processuale",
                "Parte processuale",
                "Nominativo parte",
                "Soggetto",
            ),
            limit=240,
        ),
        "ruolo_parte": _profile_value(readable, ("Ruolo parte", "Ruolo soggetto", "Qualifica parte"), limit=120),
        "attore_principale": _profile_value(readable, ("Attore Principale", "Ricorr. principale", "Ricorrente principale"), limit=240),
        "convenuto_principale": _profile_value(
            readable,
            (
                "Convenuto Principale",
                "Convenuta Principale",
                "Conv. principale",
                "Conven. principale",
                "Resist. principale",
                "Resistente principale",
            ),
            limit=240,
        ),
        "data_evento": _profile_value(readable, "Data Evento"),
        "tipo_evento": _profile_value(readable, "Tipo Evento", limit=240),
        "oggetto_evento": _profile_value(readable, "Oggetto", limit=280) or oggetto_xml or subject,
        "descrizione_evento": _profile_value(readable, "Descrizione", limit=320),
        "notificato_il": _first_profile_value(
            readable,
            (
                r"Notificato\s+alla\s+PEC\s*/\s*in\s+cancelleria\s+il\s+(.+?)(?:\s+Registrato\s+da|\s+--|\n|$)",
                r"\bin\s+data\s+(\d{1,2}/\d{1,2}/\d{4}\s+alle\s+ore\s+\d{1,2}:\d{2})",
            ),
            limit=120,
        ),
        "codice_ufficio": codice_ufficio_value,
        "codice_fiscale_destinatario": xml_tag_value(xml_joined, ("CodiceFiscaleDestinatario", "codiceFiscaleDestinatario")),
        "data_invio": sent_date,
        "data_consegna": delivery_date,
        "evento_pec": event_type,
        "documenti_letti": sorted(str(name) for name in sources.keys() if str(name or "").strip()),
    }
    if not profile["numero_rg"]:
        profile["numero_rg"] = pec_profilo_ufficio.numero_ruolo(profile.get("numero_ruolo_certificato")) or avviso_ga.get("numero_rg", "")
    if avviso_ga.get("nrg"):
        profile["nrg_amministrativo"] = avviso_ga["nrg"]
        if re.search(r"fissazione\s+udienza", subject or "", flags=re.I) and not profile.get("tipo_evento"):
            profile["tipo_evento"] = "Avviso di fissazione udienza (Giustizia amministrativa)"
    profile["cliente"] = _trim_profile_label_value(
        profile.get("cliente"),
        ("Parte processuale", "Soggetto processuale", "Ufficio", "RG", "Numero Ruolo", "DEPOSITO TELEMATICO"),
    )
    profile["parte_processuale"] = _trim_profile_label_value(
        profile.get("parte_processuale"),
        ("Ufficio", "RG", "Numero Ruolo", "DEPOSITO TELEMATICO", "IdMsg", "Impronta"),
    )
    profile["attore_principale"] = _trim_profile_label_value(
        profile.get("attore_principale"),
        (
            "Conv. principale",
            "Conven. principale",
            "Convenuto principale",
            "Convenuta principale",
            "Resist. principale",
            "Resistente principale",
            "Oggetto",
            "Descrizione",
            "Note",
            "Ufficio",
            "RG",
        ),
    )
    profile["convenuto_principale"] = _trim_profile_label_value(
        profile.get("convenuto_principale"),
        ("Oggetto", "Descrizione", "Note", "Ufficio", "RG", "Notificato alla PEC"),
    )
    parti_processuali: list[str] = []
    soggetti_parti: list[dict[str, str]] = []
    explicit_party = _append_profile_party(
        parti_processuali,
        soggetti_parti,
        role=profile.get("ruolo_parte") or "Parte processuale",
        value=profile.get("parte_processuale"),
        source="Comunicazione.xml: Parte/Soggetto",
    )
    ricorrente = _append_profile_party(
        parti_processuali,
        soggetti_parti,
        role="Ricorr. principale",
        value=profile.get("attore_principale"),
        source="Comunicazione.xml: Ricorr. principale",
    )
    convenuto_role = "Resist. principale"
    for label in ("Conv. principale", "Conven. principale", "Convenuto principale", "Convenuta principale"):
        if re.search(rf"\b{re.escape(label)}\s*:", readable, flags=re.I):
            convenuto_role = label
            break
    resistente = _append_profile_party(
        parti_processuali,
        soggetti_parti,
        role=convenuto_role,
        value=profile.get("convenuto_principale"),
        source=f"Comunicazione.xml: {convenuto_role}",
    )
    if not profile.get("cliente") and not ricorrente:
        dalla_relata = pec_profilo_ufficio.cliente_da_relata(readable)
        assistito, avversario = pec_profilo_ufficio.parti_da_oggetto(subject)
        if dalla_relata:
            profile["cliente"] = dalla_relata
            profile["cliente_origine"] = "relata di notifica: difensore per mandato di"
            profile["cliente_da_verificare"] = True
        elif assistito:
            profile["cliente"] = assistito
            profile["cliente_origine"] = "oggetto della PEC: «… c/ …»"
            profile["cliente_da_verificare"] = True
            if avversario and not profile.get("convenuto_principale"):
                profile["convenuto_principale"] = avversario
    if not profile.get("cliente") and ricorrente:
        profile["cliente"] = ricorrente
        profile["cliente_origine"] = "Comunicazione.xml: Ricorr. principale"
        profile["cliente_da_verificare"] = True
    elif profile.get("cliente"):
        profile["cliente_origine"] = "Comunicazione.xml: Cliente/Assistito"
    if not profile.get("parte_processuale"):
        selected_party = explicit_party or ricorrente or resistente
        if selected_party:
            profile["parte_processuale"] = selected_party
            if not profile.get("ruolo_parte"):
                profile["ruolo_parte"] = "Ricorrente principale" if selected_party == ricorrente else "Resistente principale" if selected_party == resistente else "Parte processuale"
    if parti_processuali:
        profile["parti_processuali"] = list(dict.fromkeys(parti_processuali))
    if soggetti_parti:
        profile["soggetti_parti"] = soggetti_parti
    if office_registry:
        profile["ufficio_registry"] = office_registry
        profile["ufficio_risolto_da_codice"] = bool(office_registry.get("nome"))
    lower = readable.lower()
    hearing_datetime = _hearing_datetime_from_text(readable)
    if hearing_datetime:
        profile["udienza_data_ora"] = hearing_datetime
    if "audiovisiv" in lower or "strumenti audiovisivi" in lower:
        profile["modalita_udienza"] = "strumenti audiovisivi"
    elif any(needle in lower for needle in ("udienza da remoto", "videoconferenza", "aula virtuale", "stanza virtuale")):
        profile["modalita_udienza"] = "da remoto"
    amministrativa = event_type == "comunicazione_ente_protocollata"
    practice_phase = ""
    oggetto_lower = (subject or "").lower()
    if amministrativa:
        practice_phase = "Comunicazione protocollata di un ente pubblico"
    elif pec_profilo_ufficio.e_ricevuta_di_deposito(subject):
        # Accettazione, consegna o esito del nostro deposito: i nomi dei file
        # depositati («Sentenza_Tribunale_….PDF») non sono un provvedimento arrivato.
        practice_phase = "deposito telematico da completare o monitorare"
    elif avviso_ga or "fissazione udienza" in oggetto_lower or "avviso di udienza" in oggetto_lower:
        practice_phase = "udienza o rinvio da calendarizzare"
    elif "sentenza" in lower:
        practice_phase = "provvedimento/sentenza da leggere e notificare o presidiare"
    elif "deposito" in lower:
        practice_phase = "deposito telematico da completare o monitorare"
    elif "notificazione" in lower or "notifica" in lower:
        practice_phase = "notifica/comunicazione che può generare termini"
    elif "udienza" in lower:
        practice_phase = "udienza o rinvio da calendarizzare"
    profile["fase_pratica"] = practice_phase

    essentials = []
    if profile["ufficio"]:
        essentials.append(f"Ufficio: {profile['ufficio']}")
    if profile["giudice"]:
        essentials.append(f"Giudice: {profile['giudice']}")
    if profile.get("cliente"):
        essentials.append(f"Cliente: {profile['cliente']}")
    if profile.get("parte_processuale"):
        role = f" ({profile['ruolo_parte']})" if profile.get("ruolo_parte") else ""
        essentials.append(f"Parte processuale: {profile['parte_processuale']}{role}")
    if profile["numero_rg"]:
        essentials.append(f"RG: {profile['numero_rg']}")
    if profile["tipo_evento"] or profile["oggetto_evento"]:
        essentials.append(f"Evento: {profile['tipo_evento'] or profile['oggetto_evento']}")
    if profile.get("udienza_data_ora"):
        essentials.append(f"Udienza: {profile['udienza_data_ora']}")
    if profile.get("modalita_udienza"):
        essentials.append(f"Modalità udienza: {profile['modalita_udienza']}")
    if profile["notificato_il"] or delivery_date or sent_date:
        essentials.append(f"Ora da presidiare: {profile['notificato_il'] or delivery_date or sent_date}")
    profile["sintesi_operativa"] = essentials

    checklist = [
        "Collegare la PEC al fascicolo corretto usando RG, ufficio, parti e oggetto.",
        "Leggere gli allegati indicati nel messaggio originale prima di calcolare termini o inviare comunicazioni.",
        "Verificare se l'evento fa decorrere un termine processuale e registrarlo come bozza da confermare.",
        "Controllare se serve produrre un atto, una notifica, un deposito o una comunicazione al cliente.",
        "Conservare MIME, daticert/postacert, allegati e hash come prova della comunicazione.",
    ]
    if "sentenza" in lower and not amministrativa:
        checklist.extend(
            [
                "Leggere la sentenza o il provvedimento allegato e annotare esito, motivazione decisiva e termini successivi.",
                "Verificare attestazione di conformità, notifica della sentenza e prova completa se lo studio decide di notificare.",
            ]
        )
    if "procura" in lower:
        checklist.append("Verificare procura alle liti e coerenza con l'atto depositato o notificato.")
    if profile.get("udienza_data_ora") or profile.get("modalita_udienza"):
        checklist.extend(
            [
                "Registrare l'udienza in agenda con data, ora, giudice, fascicolo, parti e modalità di partecipazione.",
                "Se l'udienza è con strumenti audiovisivi, leggere l'allegato PDF per recuperare link, ID riunione e istruzioni di accesso.",
            ]
        )
    profile["checklist_avvocato"] = list(dict.fromkeys(checklist))

    questions = [
        "Quale atto o provvedimento è arrivato e quale allegato devo leggere per primo?",
        "Questa PEC apre un termine processuale, un adempimento di cancelleria o solo un presidio informativo?",
        "A quale fascicolo va collegata la comunicazione e con quale confidenza?",
        "Quali documenti mancano per chiudere prova, deposito o notifica?",
        "Quale azione devo fare adesso: agenda, scadenza, task, notifica, deposito, comunicazione cliente o nulla?",
    ]
    if profile["giudice"]:
        questions.append("Il giudice indicato incide su udienza, fase decisoria o strategia del fascicolo?")
    if not profile.get("cliente") or not _profile_party_values(profile):
        questions.append("Cliente e parte processuale sono presenti in Comunicazione.xml o vanno verificati manualmente?")
    if "sentenza" in lower and not amministrativa:
        questions.append("Quali termini decorrono dalla sentenza e cosa devo preparare per eventuale notifica o impugnazione?")
    if profile.get("udienza_data_ora") or profile.get("modalita_udienza"):
        questions.append("L'udienza va svolta in presenza o con strumenti audiovisivi, e dove si trova il link di collegamento?")
    profile["domande_lex"] = list(dict.fromkeys(questions))
    profile["messaggio_operativo"] = _procedural_operational_message(profile)

    esito = {key: value for key, value in profile.items() if value not in ("", [], {})}
    if comunicazione_ministeriale:
        esito["comunicazione_ministeriale"] = comunicazione_ministeriale
    if fonte_certa is not None:
        # Anche vuota: dice che il mittente è stato valutato e non è un ufficio.
        esito["fonte_certa"] = fonte_certa
    return esito


REMOTE_HEARING_KEYWORDS = (
    "audiovisiv",
    "strumenti audiovisivi",
    "udienza da remoto",
    "udienza audiovisiva",
    "udienza telematica",
    "trattazione da remoto",
    "videoconferenza",
    "aula virtuale",
    "stanza virtuale",
    "collegamento audiovisivo",
    "collegamento da remoto",
    "collegarsi",
    "link per la connessione",
    "link di collegamento",
    "microsoft teams",
    "teams.microsoft",
    "zoom.us",
    "webex",
    "meet.google",
    "meeting id",
    "id riunione",
    "codice accesso",
)

REMOTE_HEARING_BLOCKED_DOMAINS = (
    "pst.giustizia.it",
    "servizipst.giustizia.it",
    "schemi.processotelematico.giustizia.it",
    "processotelematico.giustizia.it",
    "ca1.agid.gov.it",
    "agid.gov.it",
    "actalis.it",
    "cacert.actalis.it",
    "ocsp07.actalis.it",
    "w3.org",
    "uri.etsi.org",
    "fatturapa.gov.it",
    "agenziaentrate.gov.it",
    "ivaservizi.agenziaentrate.gov.it",
    "normattiva.it",
    "gazzettaufficiale.it",
)

REMOTE_HEARING_BLOCKED_PATH_PARTS = (
    "/ocsp",
    "ocsp",
    "/crl",
    ".crl",
    ".dtd",
    ".xsd",
    ".xml",
    ".p7s",
    ".cer",
    ".crt",
    "schema",
    "schemi",
    "download",
    "xmldsig",
    "signedproperties",
    "xmlenc",
    "certificat",
    "fattura",
    "messaggi/v",
)

REMOTE_HEARING_ALLOWED_DOMAINS = (
    "teams.microsoft.com",
    "zoom.us",
    "webex.com",
    "meet.google.com",
    "meet.jit.si",
    "gotomeeting.com",
    "global.gotomeeting.com",
    "bluejeans.com",
    "whereby.com",
    "lifesizecloud.com",
)

REMOTE_HEARING_ALLOWED_HOST_KEYWORDS = (
    "teams",
    "zoom",
    "webex",
    "gotomeeting",
    "bluejeans",
    "whereby",
    "lifesize",
    "videoconf",
    "videoconferenza",
    "conference",
)

REMOTE_HEARING_ALLOWED_PATH_PARTS = (
    "meetup-join",
    "/j/",
    "/wc/",
    "/meet/",
    "join",
    "meeting",
    "riunione",
    "stanza",
    "aula",
    "videoconf",
    "conference",
)

REMOTE_HEARING_LINK_CONTEXT_KEYWORDS = (
    "udienza",
    "audiovisiv",
    "collegamento",
    "connessione",
    "riunione",
    "meeting",
    "stanza virtuale",
    "aula virtuale",
    "videoconferenza",
    "partecipare",
    "collegarsi",
    "teams",
    "zoom",
    "webex",
)

REMOTE_HEARING_NEGATIVE_CONTEXT_KEYWORDS = (
    "sentenza a verbale",
    "art. 127 ter",
    "art. 127-ter",
    "127 ter cpc",
    "127-ter cpc",
    "note scritte",
    "trattazione scritta",
    "sostituzione dell'udienza",
    "sostituzione udienza",
    "depositate in sostituzione",
    "fattura elettronica",
    "fatturapa",
    "xml signature",
    "xmldsig",
    "signedproperties",
    "ocsp",
    "crl",
)


def _attachment_name(item: dict[str, Any]) -> str:
    return clean_text(item.get("filename") or item.get("name") or "", 240)


def _attachment_content_type(item: dict[str, Any]) -> str:
    return clean_text(item.get("content_type") or item.get("mime") or "", 160).lower()


def _is_pdf_attachment(item: dict[str, Any]) -> bool:
    name = _attachment_name(item).lower()
    content_type = _attachment_content_type(item)
    return (
        content_type.startswith("application/pdf")
        or name.endswith((".pdf", ".pdf.p7m", ".pdf.zip"))
    )


# Testo di un allegato: una sentenza o un'ordinanza lunga supera spesso i 20.000 caratteri e il dispositivo («P.Q.M.»),
# le spese liquidate e la data in calce stanno alla fine; tagliare a 20.000 li perdeva (sentenza Alessi, Trib. Velletri,
# 06/11/2026: 35.000 caratteri). Il limite resta come difesa da allegati anomali.
TESTO_ALLEGATO_MAX = 400_000
_VECCHIO_LIMITE_TESTO = 20_000


def tagliato_dal_vecchio_limite(testo: str) -> bool:
    """Testo salvato con il vecchio limite: 20.000 caratteri terminati da «…»."""
    return len(testo) == _VECCHIO_LIMITE_TESTO and testo.endswith("…")


def _attachment_ocr_text(item: dict[str, Any]) -> str:
    return clean_text(item.get("ocr_text") or item.get("text") or "", TESTO_ALLEGATO_MAX)


def _ruolo_diverso_in_allegato_cancelleria(
    report: dict[str, Any], attachments: Iterable[dict[str, Any]]
) -> tuple[str, str] | None:
    """Una sola copia giudiziale con intestazione di altro ruolo non genera termini."""
    from pct.atto_della_causa import ruoli_in_intestazione

    profile = report.get("procedural_profile")
    if not isinstance(profile, dict):
        return None
    expected = change_normalize_rg(profile.get("numero_rg"))
    if report.get("event_type") != "comunicazione_cancelleria" or not expected:
        return None
    pdfs = [item for item in attachments if _is_pdf_attachment(item)]
    if len(pdfs) != 1:
        return None
    front = re.sub(r"^\[[^\]]{1,240}\]\s*", "", _attachment_ocr_text(pdfs[0]))[:300]
    if not re.search(r"\b(?:tribunale|corte\s+(?:di|d['’]))\b", front, flags=re.I):
        return None
    if not re.search(r"\b(?:decreto|ordinanza|sentenza)\b", front, flags=re.I):
        return None
    roles = ruoli_in_intestazione(front)
    if len(roles) != 1:
        return None
    found = "/".join(roles[0])
    return (expected, found) if "X" not in found and found != expected else None


def _is_remote_hearing_technical_attachment(item: dict[str, Any]) -> bool:
    name = _attachment_name(item).lower()
    content_type = _attachment_content_type(item)
    classification = clean_text(item.get("classification") or "", 80).lower()
    if _is_pdf_attachment(item):
        return False
    if classification in {"firma", "daticert", "postacert", "ricevute"}:
        return True
    if name.endswith((".p7s", ".cer", ".crt", ".crl")):
        return True
    if content_type in {
        "application/pkcs7-signature",
        "application/pkcs7-mime",
        "application/x-pkcs7-signature",
    } and not name.endswith((".pdf.p7m", ".pdf")):
        return True
    return False


def _remote_hearing_negative_context(text: str) -> bool:
    lower = clean_text(text, 12000).lower()
    if not lower:
        return False
    return any(keyword in lower for keyword in REMOTE_HEARING_NEGATIVE_CONTEXT_KEYWORDS)


def _remote_hearing_positive_context(text: str) -> bool:
    lower = clean_text(text, 12000).lower()
    if not lower:
        return False
    if _remote_hearing_negative_context(lower) and not any(
        keyword in lower
        for keyword in (
            "strumenti audiovisivi",
            "udienza da remoto",
            "udienza audiovisiva",
            "videoconferenza",
            "stanza virtuale",
            "aula virtuale",
            "teams.microsoft",
            "zoom.us",
            "webex",
        )
    ):
        return False
    return any(keyword in lower for keyword in REMOTE_HEARING_KEYWORDS)


def _preserved_url_value(value: Any) -> str:
    text = str(value or "").replace("\x00", "").strip()
    return re.sub(r"[\r\n\t ]+", "", text)


def _normalise_extracted_url(raw_url: str) -> tuple[str, bool, str]:
    raw_value = str(raw_url or "").strip()
    url = _preserved_url_value(raw_url)
    whitespace_compacted = re.sub(r"[\r\n\t ]+", "", raw_value)
    exact = url == raw_value
    note = ""
    if bool(raw_value) and whitespace_compacted == url and url != raw_value:
        note = "rimossi spazi OCR interni al link"
    if url.startswith("www."):
        url = f"https://{url}"
        exact = False
        note = "aggiunto schema https a URL iniziato con www"
    for trailing in (".", ",", ";"):
        if url.endswith(trailing):
            url = url[:-1]
            punctuation_note = "rimossa punteggiatura finale non parte del link"
            note = f"{note}; {punctuation_note}" if note else punctuation_note
    pairs = (("(", ")"), ("[", "]"), ("{", "}"))
    changed = True
    while changed and url:
        changed = False
        for opening, closing in pairs:
            if url.endswith(closing) and url.count(closing) > url.count(opening):
                url = url[:-1]
                parenthesis_note = "rimossa parentesi finale esterna al link"
                note = f"{note}; {parenthesis_note}" if note else parenthesis_note
                changed = True
    return url, exact, note


_URL_MATCH_RE = re.compile(r"\b(?:https?://|www\.)[^\s<>'\"]+", flags=re.I)
_URL_OCR_CONTINUATION_RE = re.compile(r"[A-Za-z0-9%_~:/?#@!$&()*+,;=.-]+")


def _url_candidate_host(value: str) -> str:
    candidate = value if re.match(r"^[a-z][a-z0-9+.-]*://", value, flags=re.I) else f"https://{value}"
    try:
        return (urlsplit(candidate).hostname or "").lower().lstrip(".")
    except Exception:
        return ""


def _is_remote_hearing_platform_host(host: str) -> bool:
    return any(_url_host_matches(host, domain) for domain in REMOTE_HEARING_ALLOWED_DOMAINS)


def _should_join_ocr_url_chunk(current_url: str, next_chunk: str) -> bool:
    current = _preserved_url_value(current_url)
    chunk = str(next_chunk or "").strip()
    if not current or not chunk:
        return False
    host = _url_candidate_host(current)
    if not _is_remote_hearing_platform_host(host):
        return False
    if current.endswith((".", ",", ";")):
        return False
    lower_chunk = chunk.lower()
    if current.endswith(("-", "/", "=", "%", "?", "&", "_", ":", ".")):
        return True
    lower_current = current.lower()
    if (
        "teams.microsoft.com/meet/" in lower_current
        and re.search(r"[?&]p=[A-Za-z0-9_-]{6,}$", current)
        and re.fullmatch(r"[A-Za-z0-9_-]{3,32}", chunk)
        and any(char.islower() for char in chunk)
        and any(char.isupper() for char in chunk)
    ):
        return True
    if lower_chunk.startswith(
        (
            "join/",
            "ead.",
            "thread",
            "v2",
            "context",
            "type=",
            "deeplinkid=",
            "directdl=",
            "mslaunch=",
            "enablemobilepage=",
            "suppressprompt=",
            "anon=",
            "%2f",
            "19%3a",
        )
    ):
        return True
    if any(token in lower_chunk for token in ("/", "=", "%", "&", "?", ".v2")):
        return True
    if re.fullmatch(r"[0-9a-f]{4,}(?:-[0-9a-f]{2,})*", lower_chunk, flags=re.I):
        return True
    return False


def _iter_url_candidates(text: str):
    source = str(text or "")
    for match in _URL_MATCH_RE.finditer(source):
        raw_url = match.group(0)
        end = match.end()
        cursor = end
        while cursor < len(source):
            whitespace = re.match(r"[\s\r\n]+", source[cursor:])
            if not whitespace:
                break
            chunk_start = cursor + len(whitespace.group(0))
            chunk_match = _URL_OCR_CONTINUATION_RE.match(source[chunk_start:])
            if not chunk_match:
                break
            chunk = chunk_match.group(0)
            if not _should_join_ocr_url_chunk(raw_url, chunk):
                break
            cursor = chunk_start + len(chunk)
            raw_url = source[match.start() : cursor]
        yield match.start(), cursor, raw_url


def _url_host_matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith(f".{domain}")


def _remote_hearing_url_context(text: str, start: int, end: int, radius: int = 180) -> str:
    source = str(text or "")
    line_start = source.rfind("\n", 0, start) + 1
    line_end = source.find("\n", end)
    if line_end < 0:
        line_end = len(source)
    left = max(0, min(line_start, start - radius))
    right = min(len(source), max(line_end, end + radius))
    return clean_text(source[left:right], 600)


def _is_remote_hearing_url(url: str, *, context: str = "") -> tuple[bool, str]:
    value = _preserved_url_value(url)
    if not value:
        return False, "url_vuoto"
    if not re.match(r"^https://", value, flags=re.I):
        return False, "schema_https_obbligatorio"
    candidate = value
    try:
        parsed = urlsplit(candidate)
    except Exception:
        return False, "url_non_valido"
    host = (parsed.hostname or "").lower().lstrip(".")
    path = f"{parsed.path or ''}?{parsed.query or ''}".lower()
    if not host:
        return False, "host_assente"
    if host.startswith(("ocsp", "crl")) or ".ocsp" in host or ".crl" in host:
        return False, "servizio_certificati_non_link_udienza"
    if any(_url_host_matches(host, domain) for domain in REMOTE_HEARING_BLOCKED_DOMAINS):
        return False, "fonte_tecnica_o_istituzionale_non_link_udienza"
    if any(part in host or part in path for part in REMOTE_HEARING_BLOCKED_PATH_PARTS):
        return False, "risorsa_tecnica_non_link_udienza"
    if any(_url_host_matches(host, domain) for domain in REMOTE_HEARING_ALLOWED_DOMAINS):
        return True, "piattaforma_udienza_riconosciuta"
    return False, "dominio_non_riconosciuto_per_udienza_remota"


def _extract_remote_hearing_links(text: str) -> list[dict[str, Any]]:
    values: list[dict[str, Any]] = []
    seen: set[str] = set()
    for start, end, raw_url in _iter_url_candidates(text or ""):
        value, exact, note = _normalise_extracted_url(raw_url)
        context = _remote_hearing_url_context(str(text or ""), start, end)
        accepted, classification_reason = _is_remote_hearing_url(value, context=context)
        if not accepted:
            continue
        normalised = value.lower()
        if value and normalised not in seen:
            seen.add(normalised)
            values.append(
                {
                    "url": value,
                    "raw_url": raw_url,
                    "exact": exact,
                    "integrity": "exact" if exact else "ricostruito_da_controllare",
                    "normalization_note": note,
                    "classification_reason": classification_reason,
                }
            )
    return values[:8]


def _extract_remote_hearing_times(text: str) -> list[str]:
    values: list[str] = []
    seen: set[str] = set()
    patterns = (
        r"\b(?:udienza|discussione|collegamento|connessione|videoconferenza|audiovisiv)[^.\n]{0,180}?\b(?:il\s+)?(\d{1,2}[/-]\d{1,2}[/-]\d{4})\s+(\d{1,2}[:.]\d{2})",
        r"\b(?:udienza|collegamento|connessione|videoconferenza)[^.\n]{0,140}?\b(?:il\s+)?(\d{1,2}[/-]\d{1,2}[/-]\d{4})[^.\n]{0,100}?\b(?:ore|h\.?)\s*(\d{1,2}[:.]\d{2})",
        r"\b(?:udienza|collegamento|connessione|videoconferenza)[^.\n]{0,140}?\b(?:ore|h\.?)\s*(\d{1,2}[:.]\d{2})",
        r"\b(?:ore|h\.?)\s*(\d{1,2}[:.]\d{2})[^.\n]{0,100}?\b(?:udienza|collegamento|connessione|videoconferenza)",
    )
    for pattern in patterns:
        for match in re.finditer(pattern, text or "", flags=re.I):
            groups = [part.replace(".", ":") for part in match.groups() if part]
            value = " ore ".join(groups) if len(groups) == 2 else groups[0] if groups else ""
            value = clean_text(value, 80)
            normalised = value.lower()
            if value and normalised not in seen:
                seen.add(normalised)
                values.append(value)
    return values[:5]


def _remote_hearing_link_acquisition_instructions(text: str) -> list[str]:
    compact = clean_text(text, 12000)
    lower = compact.casefold()
    if "link" not in lower:
        return []
    if not any(token in lower for token in ("e-mail", "email", "telefono", "cellulare")):
        return []
    if not re.search(
        r"\b(?:deposit\w+|comunic\w+|invi\w+|trasmett\w+)[^.]{0,420}\b(?:e-?mail|email|telefono|cellulare)[^.]{0,360}\blink",
        compact,
        flags=re.I,
    ) and not re.search(
        r"\b(?:ricevere|ottenere|acquisire)[^.]{0,140}\blink[^.]{0,320}\b(?:e-?mail|email|telefono|cellulare)",
        compact,
        flags=re.I,
    ):
        return []

    date_label = ""
    date_pattern = (
        r"\bentro\s+(?:il\s+)?("
        r"\d{1,2}\s+(?:gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|settembre|ottobre|novembre|dicembre)\s+\d{4}"
        r"|\d{1,2}[./-]\d{1,2}[./-]\d{2,4}"
        r")"
    )
    date_match = re.search(date_pattern, compact, flags=re.I)
    if date_match:
        parsed = parse_italian_date(date_match.group(1))
        date_label = _date_label_it(parsed) if parsed else clean_text(date_match.group(1), 40)

    required: list[str] = []
    if re.search(r"\be-?mail\b|posta\s+elettronica|indirizzo\s+email", lower, flags=re.I):
        required.append("indirizzo e-mail per ricevere il link")
    if re.search(r"\btelefono\b|cellulare|numero\s+mobile", lower, flags=re.I):
        required.append("numero di telefono mobile per eventuali difficoltà di collegamento")

    details = " e ".join(required) if required else "recapiti richiesti dal provvedimento"
    due = f" entro il {date_label}" if date_label else ""
    return [
        clean_text(
            "Istruzioni per acquisire il link udienza: depositare o comunicare una nota "
            f"nel fascicolo telematico{due} con {details}.",
            240,
        )
    ]


def _extract_remote_hearing_access_lines(text: str) -> list[str]:
    values: list[str] = []
    seen: set[str] = set()
    for instruction in _remote_hearing_link_acquisition_instructions(text):
        normalised = instruction.lower()
        if normalised not in seen:
            seen.add(normalised)
            values.append(instruction)
    for raw_line in re.split(r"[\r\n]+", text or ""):
        line = clean_text(raw_line, 240)
        if not line:
            continue
        lower = line.lower()
        if any(
            needle in lower
            for needle in (
                "id riunione",
                "meeting id",
                "id meeting",
                "codice accesso",
                "passcode",
                "password",
                "stanza virtuale",
                "aula virtuale",
                "link",
                "teams",
                "zoom",
                "webex",
            )
        ):
            urls = [match.group(0) for match in re.finditer(r"\b(?:https?://|www\.)[^\s<>'\"]+", line, flags=re.I)]
            if urls and not any(_is_remote_hearing_url(url, context=line)[0] for url in urls):
                continue
            normalised = lower
            if normalised not in seen:
                seen.add(normalised)
                values.append(line)
    return values[:8]


_HEARING_PLACE_KEYWORDS = (
    "aula", "piano", "in presenza", "presso il tribunale", "presso la corte",
    "comparizione personale", "stanza n", "sezione",
)
_HEARING_MIXED_KEYWORDS = (
    "udienza mista", "aula mvc", "parte in presenza e parte da remoto",
    "presenza per chi ne ha fatto richiesta", "modalita mista", "modalità mista",
)


def _unified_hearing_mode(all_text_lower: str, *, remote_detected: bool) -> str:
    """Tassonomia unica della modalità udienza: {presenza, remoto, mista, note_scritte, incerta}.

    Consolida i segnali oggi incoerenti. note-scritte e mista sono classi POSITIVE
    (127-ter sostituisce l'udienza; mista = presenza + remoto insieme).
    """

    text = all_text_lower or ""
    is_note = any(str(k).lower() in text for k in REMOTE_HEARING_NEGATIVE_CONTEXT_KEYWORDS)
    if is_note and "sentenza a verbale" not in text:
        # Le premesse che richiamano l'art. 127-ter non fanno della prossima udienza una trattazione scritta.
        from pct.provvedimenti.termine_scritto import dispone_note_scritte

        is_note = dispone_note_scritte(text)
    is_place = any(k in text for k in _HEARING_PLACE_KEYWORDS)
    is_mixed = any(k in text for k in _HEARING_MIXED_KEYWORDS)
    if is_mixed or (remote_detected and is_place):
        return "mista"
    if remote_detected:
        return "remoto"
    if is_note:
        return "note_scritte"
    if is_place:
        return "presenza"
    if "udienza" in text:
        return "incerta"
    return ""


def _authoritative_event_excludes_hearing(parsed_profile: dict[str, Any]) -> bool:
    """Evita che un allegato storico trasformi un provvedimento corrente in udienza."""

    ministeriale = parsed_profile.get("comunicazione_ministeriale") or {}
    if ministeriale.get("oggetto", "").casefold() in {"iscrizione ruolo generale", "iscrizione a ruolo generale"}:
        return True
    event_text = clean_text(
        " ".join(
            str(parsed_profile.get(key) or "")
            for key in ("oggetto_evento", "descrizione_evento")
        ),
        4000,
    ).casefold()
    if not event_text:
        return False
    if "udienza" in event_text or re.search(
        r"\b(?:fissa|fissazione|rinvia|rinvio|anticipa|differisce|comparizione|trattazione)\b",
        event_text,
        flags=re.I,
    ):
        return False
    return bool(
        re.search(
            r"\b(?:sentenza|dispositivo|decreto\s+ingiuntivo|liquidazione|estinzione|archiviazione)\b",
            event_text,
            flags=re.I,
        )
    )


def build_remote_hearing_profile(parsed: dict[str, Any], attachments: list[dict[str, Any]]) -> dict[str, Any]:
    """Individua udienze remote/audiovisive e link contenuti anche nei PDF letti via OCR."""

    headers = parsed.get("headers") if isinstance(parsed.get("headers"), dict) else {}
    body = parsed.get("body") if isinstance(parsed.get("body"), dict) else {}
    parsed_profile = parsed.get("procedural_profile") if isinstance(parsed.get("procedural_profile"), dict) else {}
    if _authoritative_event_excludes_hearing(parsed_profile):
        return {}
    sources: list[dict[str, Any]] = [
        {"name": "Oggetto PEC", "type": "oggetto", "text": clean_text(headers.get("subject") or "", 2000)},
        {"name": "Corpo PEC", "type": "corpo", "text": clean_text(body.get("text") or "", 20000)},
        {"name": "Link HTML (href)", "type": "html_href", "text": " ".join(str(u) for u in (body.get("href_urls") or []) if u)},
        {"name": "Invito calendario (.ics)", "type": "ics", "text": clean_text(body.get("ics_text") or "", 8000)},
        {
            "name": "Profilo Comunicazione.xml",
            "type": "profilo",
            "text": clean_text(
                " ".join(
                    str(parsed_profile.get(key) or "")
                    for key in (
                        "oggetto_evento",
                        "descrizione_evento",
                        "udienza_data_ora",
                        "modalita_udienza",
                        "notificato_il",
                    )
                ),
                4000,
            ),
        },
    ]
    for item in attachments:
        if _is_remote_hearing_technical_attachment(item):
            continue
        name = _attachment_name(item) or "Allegato"
        text = _attachment_ocr_text(item)
        if text:
            sources.append({"name": name, "type": "pdf" if _is_pdf_attachment(item) else "allegato", "text": text})

    all_text = "\n".join(str(source.get("text") or "") for source in sources)
    lower_all = all_text.lower()
    remote_detected = _remote_hearing_positive_context(all_text)
    link_sources: list[dict[str, str]] = []
    seen_links: set[str] = set()
    times: list[str] = []
    access_lines: list[str] = []
    source_names: list[str] = []
    hearing_source_names: list[str] = []
    for source in sources:
        source_text = str(source.get("text") or "")
        source_lower = source_text.casefold()
        if "udienza" in source_lower and (
            _unified_hearing_mode(source_lower, remote_detected=_remote_hearing_positive_context(source_text))
            or re.search(r"\b(?:fissa|rinvia|anticipa|differisce)\b", source_text, flags=re.I)
        ):
            hearing_source_name = str(source.get("name") or "")
            if hearing_source_name and hearing_source_name not in hearing_source_names:
                hearing_source_names.append(hearing_source_name)
        if _remote_hearing_positive_context(source_text):
            source_name = str(source.get("name") or "")
            if source_name and source_name not in source_names:
                source_names.append(source_name)
        for link in _extract_remote_hearing_links(source_text):
            link_record = dict(link)
            url = str(link_record.get("url") or "")
            key = url.lower()
            if key not in seen_links:
                seen_links.add(key)
                link_record["source"] = str(source.get("name") or "testo PEC")
                link_record["exact_match"] = bool(link_record.get("exact"))
                link_sources.append(link_record)
        for value in _extract_remote_hearing_times(source_text):
            if value not in times:
                times.append(value)
        for line in _extract_remote_hearing_access_lines(source_text):
            if line not in access_lines:
                access_lines.append(line)

    pdf_attachments = [item for item in attachments if _is_pdf_attachment(item)]
    pdf_without_text = [
        _attachment_name(item) or "PDF allegato"
        for item in pdf_attachments
        if not _attachment_ocr_text(item)
    ]
    pdf_with_text = [
        _attachment_name(item) or "PDF allegato"
        for item in pdf_attachments
        if _attachment_ocr_text(item)
    ]
    body_says_link_in_attachment = bool(
        re.search(
            r"\b(?:link|collegamento|connessione|stanza|aula|riunione)\b[^\n]{0,140}\b(?:allegat[oaie]|pdf|documento)",
            all_text,
            flags=re.I,
        )
    )
    pdf_required = bool((remote_detected or (body_says_link_in_attachment and "udienza" in lower_all)) and pdf_attachments and not link_sources)
    link_acquisition_required = bool(
        access_lines
        and any("istruzioni per acquisire il link udienza:" in line.casefold() for line in access_lines)
        and not link_sources
    )
    mode = ""
    if "audiovisiv" in lower_all:
        mode = "audiovisiva"
    elif "videoconferenza" in lower_all or "teams" in lower_all or "zoom" in lower_all or "webex" in lower_all:
        mode = "videoconferenza"
    elif remote_detected:
        mode = "da remoto"
    checklist: list[str] = []
    questions: list[str] = []
    warnings: list[str] = []
    if remote_detected or pdf_required or link_sources:
        checklist.extend(
            [
                (
                    "Presidiare l'acquisizione del link secondo le istruzioni estratte dal PDF dell'udienza."
                    if link_acquisition_required
                    else "Leggere il PDF dell'udienza e verificare link, ora, stanza virtuale, ID riunione e codice di accesso."
                ),
                "Inserire in agenda l'udienza con link di collegamento, orario in ora italiana e promemoria operativo.",
                "Avvisare avvocato e cliente sulle modalità di collegamento e conservare il PDF come prova organizzativa.",
            ]
        )
        questions.extend(
            [
                "Il link dell'udienza audiovisiva è nel corpo PEC o in un PDF allegato?",
                "Qual è l'orario esatto dell'udienza in ora italiana e quale piattaforma va usata?",
                "Chi deve partecipare e quali documenti o istruzioni vanno preparati prima del collegamento?",
            ]
        )
    if pdf_required:
        if link_acquisition_required:
            warnings.append("Il PDF non espone un collegamento audiovisivo già utilizzabile: presidiare l'acquisizione del link secondo le istruzioni estratte.")
        else:
            warnings.append("Il messaggio richiama un'udienza remota o un collegamento, ma il link non è ancora stato estratto: leggere/OCR il PDF allegato.")
            checklist.insert(0, "Aprire o acquisire con OCR il PDF allegato perché può contenere il link di collegamento all'udienza.")
    if link_sources:
        checklist.append("Verificare il link estratto prima di comunicarlo o usarlo per l'accesso all'udienza.")
    unified_mode = _unified_hearing_mode(lower_all, remote_detected=bool(remote_detected or link_sources))
    if not (remote_detected or pdf_required or link_sources or unified_mode):
        return {}
    if not mode:
        mode = {
            "presenza": "in presenza",
            "mista": "mista",
            "note_scritte": "trattazione scritta",
            "incerta": "da verificare",
        }.get(unified_mode, "")
    profile = {
        "detected": bool(remote_detected or link_sources),
        "hearing_detected": bool(unified_mode),
        "mode": mode,
        "mode_unified": unified_mode,
        "links": link_sources,
        "times": times,
        "access_info": access_lines,
        "sources": source_names,
        "hearing_sources": hearing_source_names,
        "pdf_sources": pdf_with_text,
        "pdf_pending": pdf_without_text,
        "pdf_required": pdf_required,
        "link_acquisition_required": link_acquisition_required,
        "warnings": warnings,
        "checklist": list(dict.fromkeys(checklist)),
        "questions": list(dict.fromkeys(questions)),
        "numero_rg": parsed_profile.get("numero_rg") or "",
        "giudice": parsed_profile.get("giudice") or "",
        "ufficio": parsed_profile.get("ufficio") or "",
    }
    return {key: value for key, value in profile.items() if value not in ("", [], {})}


def _remote_hearing_from_report(report: dict[str, Any], proposal: dict[str, Any] | None = None) -> dict[str, Any]:
    proposal = proposal if isinstance(proposal, dict) else {}
    for candidate in (
        proposal.get("remote_hearing"),
        report.get("remote_hearing"),
        (report.get("procedural_profile") or {}).get("remote_hearing") if isinstance(report.get("procedural_profile"), dict) else {},
    ):
        if isinstance(candidate, dict):
            return candidate
    return {}


def _remote_hearing_link_records(remote_hearing: dict[str, Any]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in list(remote_hearing.get("links") or []):
        if not isinstance(item, dict):
            continue
        url = clean_text(item.get("url") or "")
        source = clean_text(item.get("source") or "fonte PEC/allegato", 160)
        accepted, reason = _is_remote_hearing_url(url, context=source)
        if not accepted:
            continue
        key = url.lower()
        if key in seen:
            continue
        seen.add(key)
        row = dict(item)
        row["url"] = url
        row["source"] = source
        row["classification_reason"] = clean_text(row.get("classification_reason") or reason, 120)
        records.append(row)
    return records


def _allegati_della_causa(parsed: dict[str, Any], attachments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Il provvedimento collettivo allegato si legge per il ruolo della comunicazione.

    Regola in ``pct/provvedimenti/collettivi`` (il provvedimento vale per le cause per cui dispone,
    art. 175 c.p.c.; art. 484 c.p.c.): «792/25 … udienza del 2.11.2026 in presenza» non eredita la
    trattazione scritta e il termine del 4.11.2026 disposti per l'altro gruppo di cause.
    """
    from pct.provvedimenti.collettivi import allegati_per_il_ruolo

    profilo = parsed.get("procedural_profile") if isinstance(parsed.get("procedural_profile"), dict) else {}
    return allegati_per_il_ruolo(list(attachments or []), str(profilo.get("numero_rg") or ""))


def _remote_hearing_deadline_extra(report: dict[str, Any], proposal: dict[str, Any] | None = None) -> dict[str, Any]:
    if (proposal or {}).get("note_127_ter"):
        # Note scritte in sostituzione dell'udienza (art. 127-ter c.p.c.): nessun collegamento da remoto.
        return {"hearing_mode": "note_scritte", "hearing_mode_source": "comunicazione di cancelleria (art. 127-ter c.p.c.)"}
    remote = _remote_hearing_from_report(report, proposal)
    links = _remote_hearing_link_records(remote)
    first = links[0] if links else {}
    times = [clean_text(item, 80) for item in list(remote.get("times") or []) if clean_text(item, 80)]
    access_info = [
        clean_text(item, 600)
        for item in list(remote.get("access_info") or [])
        if clean_text(item, 600)
    ]
    unified_mode = clean_text(remote.get("mode_unified") or "", 40)
    mode = clean_text(remote.get("mode") or ("da remoto" if remote.get("detected") else ""), 80)
    hearing_sources = [
        clean_text(item, 240)
        for item in list(remote.get("hearing_sources") or remote.get("sources") or remote.get("pdf_sources") or [])
        if clean_text(item, 240)
    ]
    hearing_time = clean_text((proposal or {}).get("event_time") or (times[0] if times else ""), 80)
    trusted_link = clean_text(first.get("url") or "", 1000)
    trusted_link_ok = bool(trusted_link and _is_remote_hearing_url(trusted_link, context=first.get("source") or "")[0])
    link_verified = bool(
        first.get("verified")
        or first.get("link_verified")
        or first.get("exact_match")
        or first.get("exact")
    )
    return {
        "hearing_mode": unified_mode,
        "hearing_mode_source": hearing_sources[0] if hearing_sources else "",
        "hearing_time": hearing_time,
        "remote_hearing_detected": bool(remote.get("detected") or links or remote.get("pdf_required")),
        "remote_hearing_mode": mode,
        "remote_hearing_url": trusted_link if trusted_link_ok else "",
        "remote_hearing_source": clean_text(first.get("source") or "", 240),
        "remote_hearing_verified": bool(trusted_link_ok and link_verified),
        "remote_hearing_integrity": clean_text(first.get("integrity") or "", 80),
        "remote_hearing_time": times[0] if times else "",
        "remote_hearing_platform": clean_text(remote.get("platform") or first.get("platform") or "", 120),
        "remote_hearing_meeting_id": clean_text(remote.get("meeting_id") or "", 160),
        "remote_hearing_passcode": clean_text(remote.get("passcode") or "", 160),
        "remote_hearing_access_info": "\n".join(access_info[:20]),
        "remote_hearing_evidence_json": canonical_json(
            remote.get("evidence") or first.get("evidence") or []
        ),
        "remote_hearing_pdf_required": bool(remote.get("pdf_required") and not links),
    }


def _merge_legal_hearing_understanding(
    report: dict[str, Any],
    understanding: dict[str, Any] | None,
) -> dict[str, Any]:
    """Porta l'udienza V2 nel flusso operativo senza creare una seconda verità."""

    merged_report = dict(report or {})
    hearings = [
        dict(item)
        for item in list((understanding or {}).get("hearings") or [])
        if isinstance(item, dict)
    ]
    if not hearings:
        return merged_report
    if isinstance(merged_report.get("deadline_proposal"), dict) and merged_report["deadline_proposal"].get("fonte_non_certa"):
        # Mittente che non è un ufficio: le udienze lette restano proposte in
        # bozza (create_draft_date_proposals), nessuna entra da sola in agenda.
        merged_report["understood_hearings"] = hearings
        return merged_report
    hearing = hearings[0]
    mode = clean_text(hearing.get("mode") or "", 40)
    source = ""
    evidence = hearing.get("evidence") if isinstance(hearing.get("evidence"), list) else []
    if evidence and isinstance(evidence[0], dict):
        source = clean_text(evidence[0].get("source") or "", 240)
    link = clean_text(hearing.get("link") or "", 1200)
    trusted_link = bool(link and _is_remote_hearing_url(link, context=source)[0])
    verified_link = bool(trusted_link and hearing.get("link_verified"))

    remote = (
        dict(merged_report.get("remote_hearing"))
        if isinstance(merged_report.get("remote_hearing"), dict)
        else {}
    )
    existing_access_info = [
        clean_text(value, 260)
        for value in list(remote.get("access_info") or [])
        if clean_text(value, 260)
    ]
    understanding_access_info = [
        value
        for value in (
            f"Piattaforma: {clean_text(hearing.get('platform') or '', 120)}"
            if hearing.get("platform")
            else "",
            f"ID riunione: {clean_text(hearing.get('meeting_id') or '', 160)}"
            if hearing.get("meeting_id")
            else "",
            f"Codice di accesso: {clean_text(hearing.get('passcode') or '', 160)}"
            if hearing.get("passcode")
            else "",
        )
        if value
    ]
    if any("istruzioni per acquisire il link udienza:" in line.casefold() for line in existing_access_info):
        understanding_access_info = [
            line
            for line in understanding_access_info
            if line.casefold().strip() not in {"piattaforma: altra", "piattaforma: da verificare"}
        ]
    access_info = list(dict.fromkeys([*existing_access_info, *understanding_access_info]))
    remote.update(
        {
            key: value
            for key, value in {
                "detected": mode in {"remoto", "mista"} or bool(link),
                "mode_unified": mode,
                "mode": {
                    "remoto": "da remoto",
                    "mista": "mista",
                    "presenza": "in presenza",
                    "note_scritte": "trattazione scritta",
                    "incerta": "da verificare",
                }.get(mode, mode),
                "platform": clean_text(hearing.get("platform") or "", 120),
                "meeting_id": clean_text(hearing.get("meeting_id") or "", 160),
                "passcode": clean_text(hearing.get("passcode") or "", 160),
                "evidence": evidence,
                "hearing_sources": [source] if source else [],
                "times": [clean_text(hearing.get("time") or "", 40)] if hearing.get("time") else [],
                "access_info": access_info,
                "links": [
                    {
                        "url": link,
                        "source": source or "documento dell'udienza",
                        "platform": clean_text(hearing.get("platform") or "", 120),
                        "verified": verified_link,
                        "exact": verified_link,
                    }
                ]
                if trusted_link
                else [],
                "pdf_required": mode in {"remoto", "mista"} and not trusted_link,
            }.items()
            if value not in ("", [], {}, None)
        }
    )
    merged_report["remote_hearing"] = remote

    proposal = (
        dict(merged_report.get("deadline_proposal"))
        if isinstance(merged_report.get("deadline_proposal"), dict)
        else {}
    )
    hearing_date = clean_text(hearing.get("date") or "", 40)
    if hearing_date and not clean_text(proposal.get("due_date") or "", 40):
        proposal.update(
            {
                "auto_create": True,
                "due_date": hearing_date[:10],
                "deadline_kind": "udienza",
                "title": clean_text(proposal.get("title") or "Fissazione udienza", 120),
                "reason": clean_text(
                    proposal.get("reason")
                    or "Udienza individuata nel provvedimento o nella comunicazione di cancelleria.",
                    360,
                ),
                "source_event_type": clean_text(
                    proposal.get("source_event_type") or "fissazione_udienza",
                    80,
                ),
            }
        )
    if hearing.get("time") and not proposal.get("event_time"):
        proposal["event_time"] = clean_text(hearing.get("time"), 40)
    proposal["remote_hearing"] = remote
    merged_report["deadline_proposal"] = proposal
    hearing_proposals: list[dict[str, Any]] = []
    for candidate in hearings:
        candidate_date = clean_text(candidate.get("date") or "", 40)
        if not candidate_date:
            continue
        candidate_evidence = (
            candidate.get("evidence")
            if isinstance(candidate.get("evidence"), list)
            else []
        )
        candidate_source = ""
        if candidate_evidence and isinstance(candidate_evidence[0], dict):
            candidate_source = clean_text(candidate_evidence[0].get("source") or "", 240)
        candidate_link = clean_text(candidate.get("link") or "", 1200)
        candidate_link_trusted = bool(
            candidate_link
            and _is_remote_hearing_url(candidate_link, context=candidate_source)[0]
        )
        candidate_link_verified = bool(
            candidate_link_trusted and candidate.get("link_verified")
        )
        candidate_mode = clean_text(candidate.get("mode") or "", 40)
        candidate_remote = {
            key: value
            for key, value in {
                "detected": candidate_mode in {"remoto", "mista"} or bool(candidate_link),
                "mode_unified": candidate_mode,
                "mode": {
                    "remoto": "da remoto",
                    "mista": "mista",
                    "presenza": "in presenza",
                    "note_scritte": "trattazione scritta",
                    "incerta": "da verificare",
                }.get(candidate_mode, candidate_mode),
                "platform": clean_text(candidate.get("platform") or "", 120),
                "meeting_id": clean_text(candidate.get("meeting_id") or "", 160),
                "passcode": clean_text(candidate.get("passcode") or "", 160),
                "evidence": candidate_evidence,
                "hearing_sources": [candidate_source] if candidate_source else [],
                "times": [clean_text(candidate.get("time") or "", 40)]
                if candidate.get("time")
                else [],
                "access_info": access_info,
                "link_acquisition_required": remote.get("link_acquisition_required"),
                "links": [
                    {
                        "url": candidate_link,
                        "source": candidate_source or "documento dell'udienza",
                        "platform": clean_text(candidate.get("platform") or "", 120),
                        "verified": candidate_link_verified,
                        "exact": candidate_link_verified,
                    }
                ]
                if candidate_link_trusted
                else [],
                "pdf_required": candidate_mode in {"remoto", "mista"}
                and not candidate_link_trusted,
            }.items()
            if value not in ("", [], {}, None)
        }
        candidate_proposal = dict(proposal)
        candidate_proposal.update(
            {
                "auto_create": True,
                "due_date": candidate_date[:10],
                "deadline_kind": "udienza",
                "title": clean_text(candidate_proposal.get("title") or "Fissazione udienza", 120),
                "source_event_type": clean_text(
                    candidate_proposal.get("source_event_type") or "fissazione_udienza",
                    80,
                ),
                "hearing_identity_source": clean_text(candidate.get("source") or candidate_source, 240),
                "remote_hearing": candidate_remote,
            }
        )
        if candidate.get("time"):
            candidate_proposal["event_time"] = clean_text(candidate.get("time"), 40)
        else:
            candidate_proposal.pop("event_time", None)
        hearing_proposals.append(candidate_proposal)
    if hearing_proposals:
        merged_report["hearing_proposals"] = hearing_proposals
    merged_report["understood_hearings"] = hearings
    return merged_report


_GENERIC_REMOTE_HEARING_PLATFORMS = {"altra", "da verificare", "incerta", "sconosciuta"}


def _remote_hearing_access_info_rank(value: Any) -> tuple[int, int]:
    text = clean_text(value or "", 1600)
    if not text:
        return (0, 0)
    lower = text.casefold().strip()
    if "istruzioni per acquisire il link udienza" in lower:
        return (5, len(text))
    if "ricevere il link" in lower and (
        "deposit" in lower
        or "nota" in lower
        or "e-mail" in lower
        or "email" in lower
        or "telefono" in lower
    ):
        return (4, len(text))
    if "link udienza" in lower and "da acquisire" in lower:
        return (3, len(text))
    if lower.startswith("piattaforma:"):
        generic_platforms = tuple(f"piattaforma: {platform}" for platform in _GENERIC_REMOTE_HEARING_PLATFORMS)
        if lower in generic_platforms or (len(text) <= 80 and any(label in lower for label in ("altra", "verificare", "incerta", "sconosciuta"))):
            return (0, len(text))
        return (1, len(text))
    return (2, len(text))


def _remote_hearing_access_info_is_better(incoming: Any, current: Any) -> bool:
    incoming_rank = _remote_hearing_access_info_rank(incoming)
    if incoming_rank[0] <= 0:
        return False
    return incoming_rank > _remote_hearing_access_info_rank(current)


def _remote_hearing_access_info_is_actionable(value: Any) -> bool:
    return _remote_hearing_access_info_rank(value)[0] > 0


_REMOTE_HEARING_PERSISTED_KEYS = (
    "hearing_mode",
    "hearing_mode_source",
    "hearing_time",
    "remote_hearing_detected",
    "remote_hearing_mode",
    "remote_hearing_url",
    "remote_hearing_source",
    "remote_hearing_verified",
    "remote_hearing_integrity",
    "remote_hearing_time",
    "remote_hearing_platform",
    "remote_hearing_meeting_id",
    "remote_hearing_passcode",
    "remote_hearing_access_info",
    "remote_hearing_evidence_json",
    "remote_hearing_pdf_required",
)
_REMOTE_HEARING_BOOL_KEYS = {
    "remote_hearing_detected",
    "remote_hearing_verified",
    "remote_hearing_pdf_required",
}
_REMOTE_HEARING_LIMITS = {
    "remote_hearing_url": 1200,
    "remote_hearing_source": 500,
    "remote_hearing_access_info": 1600,
    "remote_hearing_evidence_json": 4000,
}


def _remote_hearing_extra_from_persisted_item(
    item: Any,
    fallback: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = dict(fallback or {})
    for key in _REMOTE_HEARING_PERSISTED_KEYS:
        value = getattr(item, key, None)
        if key in _REMOTE_HEARING_BOOL_KEYS:
            payload[key] = bool(value)
            continue
        limit = _REMOTE_HEARING_LIMITS.get(key, 240)
        payload[key] = clean_text(value or "", limit)
    if not payload.get("remote_hearing_evidence_json"):
        payload["remote_hearing_evidence_json"] = "[]"
    return payload


def _remote_hearing_note_lines(
    report: dict[str, Any],
    proposal: dict[str, Any] | None = None,
    *,
    extra: dict[str, Any] | None = None,
) -> list[str]:
    if (proposal or {}).get("note_127_ter"):
        return ["Modalità: note scritte in sostituzione dell'udienza (art. 127-ter c.p.c.)"]
    extra = dict(extra) if isinstance(extra, dict) else _remote_hearing_deadline_extra(report, proposal)
    hearing_mode = clean_text(extra.get("hearing_mode") or "", 40)
    if not extra.get("remote_hearing_detected") and not hearing_mode:
        return []
    mode_label = {
        "presenza": "In presenza",
        "remoto": "Da remoto",
        "mista": "Mista: in presenza e da remoto",
        "note_scritte": "Trattazione scritta",
        "incerta": "Da verificare",
    }.get(hearing_mode, clean_text(extra.get("remote_hearing_mode") or hearing_mode, 80))
    lines = [f"Modalità udienza: {mode_label}"] if mode_label else []
    if extra.get("hearing_mode_source"):
        lines.append(f"Fonte modalità udienza: {extra['hearing_mode_source']}")
    if extra.get("remote_hearing_detected"):
        lines.append(f"Udienza da remoto: {extra.get('remote_hearing_mode') or 'da remoto'}")
    if extra.get("hearing_time"):
        lines.append(
            f"Orario collegamento: {extra['hearing_time']}"
            if extra.get("remote_hearing_detected")
            else f"Orario udienza: {extra['hearing_time']}"
        )
    if extra.get("remote_hearing_url"):
        lines.append(f"Link udienza audiovisiva: {extra['remote_hearing_url']}")
        if extra.get("remote_hearing_source"):
            lines.append(f"Fonte link udienza: {extra['remote_hearing_source']}")
        lines.append(
            "Verifica link udienza: identico alla fonte letta."
            if extra.get("remote_hearing_verified")
            else "Verifica link udienza: link ricostruito da controllare sull'allegato."
        )
    elif extra.get("remote_hearing_pdf_required"):
        lines.append("Link udienza audiovisiva: da acquisire dal PDF allegato.")
    if extra.get("remote_hearing_access_info") and _remote_hearing_access_info_is_actionable(extra["remote_hearing_access_info"]):
        lines.append(f"Istruzioni accesso udienza: {clean_text(extra['remote_hearing_access_info'], 400)}")
    return lines


def _solo_profilo_processuale(report: dict[str, Any]) -> dict[str, Any]:
    profilo = profilo_processuale_per_vista(report)
    return {"procedural_profile": profilo} if profilo else {}


def profilo_processuale_per_vista(
    report: dict[str, Any], *, profilo: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Espone l'esito attestato lasciando consultabile l'oggetto originale."""
    if profilo is None:
        salvato = report.get("procedural_profile")
        profilo = salvato if isinstance(salvato, dict) else {}
    ciclo = report.get("deposit_lifecycle")
    if report.get("event_type") != "pct_deposito" or not isinstance(ciclo, dict):
        return profilo
    ricevuta, fase, correlazione = (ciclo.get(chiave) for chiave in ("receipt", "current_stage", "correlation"))
    if not all(isinstance(item, dict) for item in (ricevuta, fase, correlazione)):
        return profilo
    esito_xml = esito_finale_xml_pec(profilo, ricevuta, str(fase.get("id") or ""), correlazione)
    if not esito_xml:
        return profilo
    return {
        **profilo,
        "tipo_evento": ("Deposito rifiutato dalla cancelleria" if esito_xml["codice_esito"] == -1
                         else "Deposito accettato dalla cancelleria"),
        "descrizione_evento": clean_text(ricevuta.get("description") or ""),
        "fonte_evento": "EsitoAtto.xml",
    }


def _legal_deadline_scadenza_fields(proposal: dict[str, Any] | None) -> dict[str, Any]:
    """Deriva i campi scadenza dal termine LEGALE proposto (Incremento B).

    Fonte certa: quando `build_validation_report` aggancia un termine calcolato dal
    motore deterministico `termini_processuali` (`proposal["legal_deadline_proposal"]`),
    la scadenza creata porta anche i campi legali (perentorietà, date grezza/legale,
    trace di calcolo, template) oltre al presidio operativo storico.

    Fail-closed: se non c'è termine legale riconosciuto, `present=False` e i default
    preservano esattamente il comportamento del presidio operativo automatico
    (`PEC_AUTO_PRESIDIO`, nessun campo legale, nota invariata). Mai fonte unica:
    ogni termine legale resta `human_review_required=True` a monte.
    """

    proposal = proposal if isinstance(proposal, dict) else {}
    legal_dl = proposal.get("legal_deadline_proposal") if isinstance(proposal.get("legal_deadline_proposal"), dict) else {}
    present = bool(legal_dl.get("ok") and legal_dl.get("deadline"))
    if proposal.get("note_127_ter"):
        return _note_127_ter_scadenza_fields(proposal, legal_dl if present else {})
    if not present:
        return {
            "present": False,
            "perentorio": False,
            "due_date": "",
            "title": "",
            "note_line": "Termine legale conclusivo: no, presidio operativo automatico da verificare professionalmente.",
            "profile_code": "PEC_AUTO_PRESIDIO",
            "source_event_type": "",
            "source_event_at": "",
            "extra": {},
        }
    return {
        "present": True,
        "perentorio": str(legal_dl.get("tipo") or "") == "perentorio",
        "due_date": str(legal_dl.get("deadline") or ""),
        "title": clean_text(legal_dl.get("azione") or "", 120),
        "note_line": (
            f"Termine legale proposto ({legal_dl.get('norma') or 'norma'} · {legal_dl.get('template_code') or ''}): "
            f"{legal_dl.get('deadline')} — revisione professionale obbligatoria, non definitivo."
        ),
        "profile_code": str(legal_dl.get("template_code") or "") or "PEC_AUTO_PRESIDIO",
        "source_event_type": str(legal_dl.get("dies_a_quo_type") or ""),
        "source_event_at": str(legal_dl.get("dies_a_quo_date") or ""),
        "extra": {
            "legal_due_at": str(legal_dl.get("deadline") or ""),
            "raw_due_at": str(legal_dl.get("raw_deadline") or legal_dl.get("deadline") or ""),
            "trace_json": json.dumps(legal_dl.get("steps") or [], ensure_ascii=False),
            "provenienza": _legal_deadline_provenienza(proposal, legal_dl),
        },
    }


def _pec_deadline_tipo(proposal: dict[str, Any], remote_extra: dict[str, Any], title: str) -> str:
    """Tipo della scadenza automatica: il termine per le note ex art. 127-ter è perentorio, non un'udienza.

    La «trattazione scritta» non è un'udienza da remoto: il suo link o la sua modalità non fanno
    diventare udienza il termine per il deposito delle note (art. 127-ter, comma 1, c.p.c.).
    """
    if proposal.get("note_127_ter"):
        return "TERMINE_PERENTORIO"
    if (
        remote_extra.get("remote_hearing_detected")
        or str(proposal.get("deadline_kind") or "") == "udienza"
        or "udienza" in str(title or "").lower()
    ):
        return "UDIENZA"
    return "ADEMPIMENTO"


def _note_127_ter_scadenza_fields(proposal: dict[str, Any], legal_dl: dict[str, Any]) -> dict[str, Any]:
    """Campi della scadenza per il termine delle note ex art. 127-ter c.p.c.

    Il termine per le note è perentorio per legge (art. 127-ter, comma 1, c.p.c.). L'eventuale
    opposizione delle parti costituite (comma 2, cinque giorni dalla comunicazione) è un termine
    distinto, proposto in bozza dalla ricezione della comunicazione: qui resta solo nella nota.
    """
    righe = [
        "Termine perentorio per il deposito delle note scritte in sostituzione dell'udienza "
        "(art. 127-ter, comma 1, c.p.c.): revisione professionale obbligatoria."
    ]
    if str(legal_dl.get("template_code") or "") == "CIV_OPPOSIZIONE_127_TER" and legal_dl.get("deadline"):
        righe.append(
            f"Eventuale opposizione alla trattazione scritta entro il {_date_label_it(str(legal_dl.get('deadline'))[:10])} "
            "(cinque giorni dalla comunicazione, art. 127-ter, comma 2, c.p.c.)."
        )
    return {
        "present": True,
        "perentorio": True,
        "due_date": str(proposal.get("due_date") or ""),
        "title": clean_text(proposal.get("title") or "", 120),
        "note_line": " ".join(righe),
        "profile_code": CODICE_NOTE_127_TER,
        "source_event_type": "comunicazione",
        "source_event_at": str(proposal.get("source_event_at") or ""),
        "extra": {"legal_due_at": str(proposal.get("due_date") or "")},
    }


def _legal_deadline_provenienza(proposal: dict[str, Any], legal_dl: dict[str, Any]) -> dict[str, Any]:
    """Provenienza del termine legale proposto, da persistere nella Scadenza.

    Riporta quanto già presente negli input (proposta del proponente e report):
    ruleset, parola chiave e passaggio, modello, norma; messaggio, impronta del
    documento e daticert solo se già disponibili, senza nuove letture.
    """

    provenienza = dict(legal_dl.get("provenienza") or {}) if isinstance(legal_dl.get("provenienza"), dict) else {}
    for key in ("template_code", "template_version", "ruleset_version", "rule_file", "reference_law"):
        if key not in provenienza and legal_dl.get(key) not in (None, ""):
            provenienza[key] = legal_dl.get(key)
    for key in ("source_message_id", "message_id", "document_sha256", "sha256", "daticert_id"):
        value = proposal.get(key) or legal_dl.get(key)
        if value:
            provenienza.setdefault("source_message_id" if key == "message_id" else "document_sha256" if key == "sha256" else key, str(value))
    candidate = proposal.get("detected_procedural_date")
    if isinstance(candidate, dict) and candidate.get("source"):
        provenienza.setdefault("source_document_name", clean_text(candidate.get("source") or "", 160))
    return provenienza


def _source_evidence_fields(proposal: dict[str, Any] | None, *, message_id: str) -> dict[str, Any]:
    """Evidenza-fonte strutturata per la scadenza: passaggio citato, documento, PEC.

    Riporta sul modello Scadenza il candidato usato dalla matrice
    (``detected_procedural_date``) cosi' che la UI possa mostrare il testo
    da cui la data e' stata letta, senza dipendere dalla prosa troncata
    della descrizione.
    """

    candidate = (proposal or {}).get("detected_procedural_date")
    if not isinstance(candidate, dict):
        return {"source_message_id": message_id}
    return {
        "source_snippet": clean_text(candidate.get("context") or "", 520),
        "source_snippet_label": clean_text(candidate.get("label") or "", 80),
        "source_document_name": clean_text(candidate.get("source") or "", 160),
        "source_message_id": message_id,
        "source_confidence": float(candidate.get("confidence") or 0.0),
    }


def _report_has_legal_deadline(proposal: dict[str, Any] | None) -> bool:
    """True se il report porta un termine legale calcolato (Incremento B).

    Usato per estendere l'auto-creazione scadenza ai termini legali riconosciuti,
    senza toccare il presidio operativo storico. Un termine perentorio (es. 127-ter,
    669-terdecies) non deve restare solo in vista: va portato nello scadenziario con
    nota di revisione professionale obbligatoria.
    """

    proposal = proposal if isinstance(proposal, dict) else {}
    legal = proposal.get("legal_deadline_proposal")
    return bool(isinstance(legal, dict) and legal.get("ok") and legal.get("deadline"))


def _remote_hearing_needs_pdf_link_refresh(report: dict[str, Any]) -> bool:
    remote = _remote_hearing_from_report(report)
    if not remote:
        return False
    if _remote_hearing_link_records(remote):
        return False
    return bool(remote.get("pdf_required") or remote.get("pdf_pending") or remote.get("pdf_sources"))


def _remote_hearing_updates_for_existing(existing: Any, extra: dict[str, Any], note_lines: list[str]) -> dict[str, Any]:
    updates: dict[str, Any] = {}
    extra = dict(extra)
    note_lines = list(note_lines)
    current_url = str(getattr(existing, "remote_hearing_url", "") or "").strip()
    current_source = str(getattr(existing, "remote_hearing_source", "") or "").strip()
    current_mode = str(getattr(existing, "hearing_mode", "") or "").strip()
    current_mode_source = str(getattr(existing, "hearing_mode_source", "") or "").strip()
    current_hearing_time = str(getattr(existing, "hearing_time", "") or "").strip()
    current_note = str(getattr(existing, "note", "") or "")
    current_access_info = clean_text(getattr(existing, "remote_hearing_access_info", "") or "", 1600)

    # L'assenza di evidenza nel candidato corrente non deve cancellare una
    # modalita' gia' consolidata da un altro passaggio dello stesso documento.
    if not extra.get("remote_hearing_detected") and not clean_text(extra.get("hearing_mode") or "", 40):
        return updates

    incoming_mode = clean_text(extra.get("hearing_mode") or "", 40)

    def _replace_note_line(prefixes: tuple[str, ...], replacement: str) -> None:
        replaced = False
        merged: list[str] = []
        for line in note_lines:
            if line.startswith(prefixes):
                if not replaced and replacement:
                    merged.append(replacement)
                    replaced = True
                continue
            merged.append(line)
        if replacement and not replaced:
            merged.append(replacement)
        note_lines[:] = merged

    if current_mode and incoming_mode == current_mode:
        if current_mode_source:
            extra["hearing_mode_source"] = current_mode_source
            _replace_note_line(
                ("Fonte modalità udienza:",),
                f"Fonte modalità udienza: {current_mode_source}",
            )
        if current_hearing_time and not clean_text(extra.get("hearing_time") or "", 80):
            extra["hearing_time"] = current_hearing_time
            time_prefix = "Orario collegamento:" if extra.get("remote_hearing_detected") else "Orario udienza:"
            _replace_note_line(
                ("Orario udienza:", "Orario collegamento:"),
                f"{time_prefix} {current_hearing_time}",
            )
    if current_source and current_url and clean_text(extra.get("remote_hearing_url") or "", 1000) == current_url:
        extra["remote_hearing_source"] = current_source
        _replace_note_line(
            ("Fonte link udienza:",),
            f"Fonte link udienza: {current_source}",
        )

    def _strip_remote_note_lines(note: str) -> str:
        cleaned: list[str] = []
        for line in str(note or "").splitlines():
            marker = line.strip()
            if marker.startswith(
                (
                    "Udienza da remoto:",
                    "Modalità udienza:",
                    "Fonte modalità udienza:",
                    "Orario udienza:",
                    "Orario collegamento:",
                    "Link udienza audiovisiva:",
                    "Fonte link udienza:",
                    "Verifica link udienza:",
                    "Istruzioni accesso udienza:",
                )
            ):
                continue
            cleaned.append(line)
        return "\n".join(cleaned).strip()

    for key in ("hearing_mode", "hearing_time"):
        value = extra.get(key)
        if value not in ("", None) and str(getattr(existing, key, "") or "") != str(value):
            updates[key] = value
    if extra.get("hearing_mode_source") and not current_mode_source:
        updates["hearing_mode_source"] = extra["hearing_mode_source"]

    if not extra.get("remote_hearing_detected"):
        stale_keys = {
            "remote_hearing_detected": False,
            "remote_hearing_mode": "",
            "remote_hearing_url": "",
            "remote_hearing_source": "",
            "remote_hearing_verified": False,
            "remote_hearing_integrity": "",
            "remote_hearing_time": "",
            "remote_hearing_platform": "",
            "remote_hearing_meeting_id": "",
            "remote_hearing_passcode": "",
            "remote_hearing_access_info": "",
            "remote_hearing_evidence_json": "[]",
            "remote_hearing_pdf_required": False,
        }
        for key, value in stale_keys.items():
            current_value = getattr(existing, key, False if isinstance(value, bool) else "")
            if current_value != value and str(current_value or "").strip():
                updates[key] = value
        cleaned_note = _strip_remote_note_lines(current_note)
        rebuilt_note = "\n".join(part for part in (cleaned_note, *note_lines) if part).strip()
        if rebuilt_note != current_note.strip():
            updates["note"] = rebuilt_note
        if extra.get("hearing_mode") and _enum_text(getattr(existing, "tipo", "")) != "UDIENZA":
            updates["tipo"] = "UDIENZA"
        return updates

    current_url_valid = bool(current_url and _is_remote_hearing_url(current_url, context=current_source)[0])
    incoming_url = clean_text(extra.get("remote_hearing_url") or "", 1000)
    incoming_url_valid = bool(
        incoming_url
        and _is_remote_hearing_url(
            incoming_url,
            context=clean_text(extra.get("remote_hearing_source") or "", 240),
        )[0]
    )
    incoming_url_verified = bool(extra.get("remote_hearing_verified"))
    incoming_access_info = clean_text(extra.get("remote_hearing_access_info") or "", 1600)
    stale_generic_access_note = bool(
        current_access_info
        and _remote_hearing_access_info_is_actionable(current_access_info)
        and re.search(
            r"Istruzioni accesso udienza:\s*Piattaforma:\s*(?:altra|da verificare|incerta|sconosciuta)\b",
            current_note,
            flags=re.I,
        )
    )
    if incoming_access_info and not _remote_hearing_access_info_is_actionable(incoming_access_info):
        incoming_access_info = ""
        extra["remote_hearing_access_info"] = (
            current_access_info
            if _remote_hearing_access_info_is_actionable(current_access_info)
            else ""
        )
        note_lines[:] = [line for line in note_lines if not line.startswith("Istruzioni accesso udienza:")]
        if extra["remote_hearing_access_info"]:
            note_lines.append(
                f"Istruzioni accesso udienza: {clean_text(extra['remote_hearing_access_info'], 400)}"
            )
    elif incoming_access_info and current_access_info and not _remote_hearing_access_info_is_better(
        incoming_access_info,
        current_access_info,
    ):
        extra["remote_hearing_access_info"] = current_access_info
        _replace_note_line(
            ("Istruzioni accesso udienza:",),
            f"Istruzioni accesso udienza: {clean_text(current_access_info, 400)}",
        )
        incoming_access_info = ""
    adopt_incoming_link = bool(
        incoming_url_valid
        and (
            not current_url_valid
            or (incoming_url != current_url and incoming_url_verified)
        )
    )
    remote_link_keys = (
        "remote_hearing_detected",
        "remote_hearing_mode",
        "remote_hearing_url",
        "remote_hearing_source",
        "remote_hearing_verified",
        "remote_hearing_integrity",
        "remote_hearing_time",
        "remote_hearing_platform",
        "remote_hearing_meeting_id",
        "remote_hearing_passcode",
        "remote_hearing_access_info",
        "remote_hearing_evidence_json",
        "remote_hearing_pdf_required",
    )
    if adopt_incoming_link:
        incoming_link_values = {
            "remote_hearing_detected": bool(extra.get("remote_hearing_detected") or incoming_url),
            "remote_hearing_mode": clean_text(extra.get("remote_hearing_mode") or "", 80),
            "remote_hearing_url": incoming_url,
            "remote_hearing_source": clean_text(extra.get("remote_hearing_source") or "", 240),
            "remote_hearing_verified": incoming_url_verified,
            "remote_hearing_integrity": clean_text(extra.get("remote_hearing_integrity") or "", 80),
            "remote_hearing_time": clean_text(extra.get("remote_hearing_time") or "", 80),
            "remote_hearing_platform": clean_text(extra.get("remote_hearing_platform") or "", 120),
            "remote_hearing_meeting_id": clean_text(extra.get("remote_hearing_meeting_id") or "", 160),
            "remote_hearing_passcode": clean_text(extra.get("remote_hearing_passcode") or "", 160),
            "remote_hearing_access_info": clean_text(extra.get("remote_hearing_access_info") or "", 1600),
            "remote_hearing_evidence_json": extra.get("remote_hearing_evidence_json") or "[]",
            "remote_hearing_pdf_required": False,
        }
        for key, value in incoming_link_values.items():
            if getattr(existing, key, None) != value:
                updates[key] = value
    elif current_url and not current_url_valid:
        updates.update(
            {
                "remote_hearing_url": "",
                "remote_hearing_source": "",
                "remote_hearing_verified": False,
                "remote_hearing_integrity": "",
            }
        )
    elif not current_url_valid:
        incoming_platform = clean_text(extra.get("remote_hearing_platform") or "", 120)
        if (
            _remote_hearing_access_info_is_actionable(extra.get("remote_hearing_access_info"))
            and incoming_platform.casefold() in _GENERIC_REMOTE_HEARING_PLATFORMS
        ):
            incoming_platform = ""
        incoming_remote_values = {
            "remote_hearing_detected": bool(extra.get("remote_hearing_detected")),
            "remote_hearing_mode": clean_text(extra.get("remote_hearing_mode") or "", 80),
            "remote_hearing_time": clean_text(extra.get("remote_hearing_time") or "", 80),
            "remote_hearing_platform": incoming_platform,
            "remote_hearing_meeting_id": clean_text(extra.get("remote_hearing_meeting_id") or "", 160),
            "remote_hearing_passcode": clean_text(extra.get("remote_hearing_passcode") or "", 160),
            "remote_hearing_evidence_json": extra.get("remote_hearing_evidence_json") or "[]",
            "remote_hearing_pdf_required": bool(extra.get("remote_hearing_pdf_required")),
        }
        for key, value in incoming_remote_values.items():
            current_value = getattr(existing, key, False if isinstance(value, bool) else "")
            if isinstance(value, bool):
                if value and not bool(current_value):
                    updates[key] = value
                continue
            if value in ("", "[]"):
                continue
            if not str(current_value or "").strip() or str(current_value) != str(value):
                updates[key] = value
        if (
            not incoming_platform
            and _remote_hearing_access_info_is_actionable(extra.get("remote_hearing_access_info"))
            and str(getattr(existing, "remote_hearing_platform", "") or "").strip().casefold()
            in _GENERIC_REMOTE_HEARING_PLATFORMS
        ):
            updates["remote_hearing_platform"] = ""
    if incoming_access_info and _remote_hearing_access_info_is_better(incoming_access_info, current_access_info):
        updates["remote_hearing_access_info"] = incoming_access_info
    for key, value in extra.items():
        if key in remote_link_keys:
            continue
        if value in ("", [], {}, None):
            continue
        if isinstance(value, bool):
            if value and not bool(getattr(existing, key, False)):
                updates[key] = value
            continue
        if not str(getattr(existing, key, "") or "").strip():
            updates[key] = value
    if extra.get("remote_hearing_url") and bool(getattr(existing, "remote_hearing_pdf_required", False)):
        updates["remote_hearing_pdf_required"] = False
    if current_url and "Link udienza audiovisiva:" in current_note and not _is_remote_hearing_url(current_url, context=current_source)[0]:
        cleaned_lines: list[str] = []
        skip_link_meta = False
        for line in current_note.splitlines():
            if "Link udienza audiovisiva:" in line and current_url in line:
                skip_link_meta = True
                continue
            if skip_link_meta and (
                line.startswith("Fonte link udienza:")
                or line.startswith("Verifica link udienza:")
            ):
                continue
            skip_link_meta = False
            cleaned_lines.append(line)
        current_note = "\n".join(cleaned_lines).strip()
        updates["note"] = current_note
    rebuild_no_link_note = bool(
        not extra.get("remote_hearing_url")
        and (
            (
                incoming_access_info
                and _remote_hearing_access_info_is_better(incoming_access_info, current_access_info)
            )
            or stale_generic_access_note
        )
    )
    if extra.get("remote_hearing_url") or rebuild_no_link_note:
        cleaned_note = _strip_remote_note_lines(current_note)
        rebuilt_note = "\n".join(part for part in (cleaned_note, *note_lines) if part).strip()
        if rebuilt_note != current_note.strip():
            updates["note"] = rebuilt_note
            current_note = rebuilt_note
    else:
        missing_lines = [line for line in note_lines if line and line not in current_note]
        if missing_lines:
            updates["note"] = "\n".join(part for part in (current_note.strip(), *missing_lines) if part)
    if (extra.get("remote_hearing_detected") or extra.get("hearing_mode")) and _enum_text(getattr(existing, "tipo", "")) != "UDIENZA":
        updates["tipo"] = "UDIENZA"
    return updates


def _enum_text(value: Any) -> str:
    return str(getattr(value, "value", value) or "")


LEGAL_CONTEXT_RULES: tuple[dict[str, Any], ...] = (
    {
        "id": "pct_comunicazione_cancelleria",
        "event_hint": "comunicazione_cancelleria",
        "label": "Comunicazione o notificazione di cancelleria PCT",
        "office_hint": "Ufficio giudiziario civile",
        "keywords": ("comunicazione di cancelleria", "biglietto di cancelleria", "notificazione di cancelleria", "cancelleria", "pst", "processo civile telematico"),
        "regex": (r"\bd\.?\s*l\.?\s*179\s*/\s*2012\b", r"\bart\.?\s*16\b.*\b179\s*/\s*2012\b"),
        "min_features": 2,
        "base_confidence": 0.72,
        "norms": (
            ("D.L. 179/2012, art. 16", "Comunicazioni e notificazioni telematiche degli uffici giudiziari"),
            ("D.M. Giustizia 44/2011", "Regole tecniche del processo telematico civile e penale"),
            ("Provvedimento DGSIA 7 agosto 2024 (in vigore dal 30/09/2024)", "Specifiche tecniche PCT/PPT ex art. 34 D.M. 44/2011"),
        ),
        "questions": (
            "Quale provvedimento o atto di cancelleria e' comunicato?",
            "La comunicazione fa decorrere termini processuali o solo conoscenza dell'atto?",
            "Data e ora di consegna PEC sono certe e leggibili nei dati di certificazione?",
        ),
    },
    {
        "id": "pct_deposito_telematico",
        "event_hint": "pct_deposito",
        "label": "Deposito telematico civile",
        "office_hint": "Ufficio giudiziario civile",
        "required_keywords": (
            "deposito telematico",
            "busta telematica",
            "atto.enc",
            "datiatto.xml",
            "indicebusta",
            "esito controlli automatici",
            "esito intervento cancelleria",
            "accettazione deposito",
            "rifiuto deposito",
            "idbusta",
        ),
        "keywords": ("deposito telematico", "busta telematica", "atto.enc", "datiatto.xml", "indicebusta", "esito controlli automatici", "esito intervento cancelleria", "accettazione deposito", "rifiuto deposito"),
        "regex": (r"\br\.?\s*g\.?\s*(?:n\.?)?\s*\d{1,7}\s*/\s*\d{4}\b", r"\bd\.?\s*l\.?\s*179\s*/\s*2012\b"),
        "min_features": 1,
        "base_confidence": 0.78,
        "norms": (
            ("D.L. 179/2012, art. 16-bis", "Deposito telematico degli atti processuali"),
            ("D.M. Giustizia 44/2011", "Regole tecniche del processo telematico"),
            ("Provvedimento DGSIA 7 agosto 2024 (in vigore dal 30/09/2024)", "Specifiche tecniche busta telematica e controlli"),
        ),
        "questions": (
            "Sono presenti atto principale, procura se necessaria, ricevute e eventuali esiti successivi?",
            "L'esito e' accettazione, controlli automatici, intervento cancelleria o rifiuto?",
            "Il deposito e' collegato al fascicolo corretto tramite RG, ufficio e parti?",
        ),
    },
    {
        "id": "notifica_avvocato_l53",
        "event_hint": "notifica_l53",
        "label": "Notifica in proprio dell'avvocato via PEC",
        "office_hint": "",
        "keywords": ("notificazione ai sensi della legge n. 53 del 1994", "legge 53/1994", "l. 53/1994", "art. 3-bis", "relata di notifica", "notifica in proprio", "attestazione di conformita"),
        "regex": (r"\blegge\s+n\.?\s*53\s+del\s+1994\b", r"\bl\.?\s*53\s*/\s*1994\b", r"\bart\.?\s*3[- ]?bis\b"),
        "min_features": 1,
        "base_confidence": 0.86,
        "norms": (
            ("L. 53/1994, art. 3-bis", "Notificazioni telematiche eseguite dagli avvocati"),
            ("D.L. 179/2012, artt. 16-ter e 16-undecies", "Pubblici elenchi e attestazioni di conformita"),
            ("D.P.R. 68/2005", "Prova di invio e consegna PEC"),
        ),
        "questions": (
            "L'oggetto riporta la formula di legge della notifica in proprio?",
            "Sono presenti atto notificato, relata, procura o attestazione di conformita se necessarie?",
            "Il destinatario risulta tratto da pubblico elenco valido?",
        ),
    },
    {
        "id": "notifica_giudice_pace",
        "event_hint": "notifica_giudice_pace",
        "label": "Notifica o comunicazione Giudice di Pace",
        "office_hint": "Giudice di Pace",
        "required_keywords": ("giudice di pace", "g.d.p.", "gdp"),
        "keywords": ("giudice di pace", "g.d.p.", "gdp", "notificazione", "convocazione", "decreto ingiuntivo", "opposizione a sanzione"),
        "regex": (r"\bd\.?\s*l\.?\s*179\s*/\s*2012\b", r"\bart\.?\s*16\b.*\b179\s*/\s*2012\b"),
        "min_features": 2,
        "base_confidence": 0.82,
        "norms": (
            ("D.L. 179/2012, art. 16", "Comunicazioni e notificazioni telematiche"),
            ("D.M. Giustizia 44/2011", "Regole tecniche del processo telematico"),
            ("D.P.R. 68/2005", "Ricevute PEC e dati di certificazione"),
        ),
        "questions": (
            "L'atto notificato proviene dal Giudice di Pace o da controparte?",
            "L'atto apre termine per opposizione, comparizione o pagamento?",
            "RG, ufficio e parti permettono il collegamento automatico a un fascicolo?",
        ),
    },
    {
        "id": "unep_notifica",
        "event_hint": "notifica_unep",
        "label": "Notifica UNEP o richiesta di notificazione",
        "office_hint": "UNEP",
        "keywords": ("unep", "ufficio notificazioni", "ufficiale giudiziario", "richiesta di notifica", "notifica a mezzo pec", "art. 149-bis"),
        "regex": (r"\bart\.?\s*149[- ]?bis\b",),
        "min_features": 1,
        "base_confidence": 0.78,
        "norms": (
            ("c.p.c., art. 149-bis", "Notificazione a mezzo posta elettronica"),
            ("Provvedimento DGSIA 7 agosto 2024 (in vigore dal 30/09/2024)", "Flussi telematici verso UNEP anche via PEC"),
            ("D.P.R. 68/2005", "Ricevute PEC"),
        ),
        "questions": (
            "Si tratta di richiesta all'UNEP o di notifica ricevuta dall'UNEP?",
            "Sono disponibili relazione, atto notificato e ricevute PEC?",
            "Il destinatario e l'indirizzo PEC risultano verificabili?",
        ),
    },
    {
        "id": "pat_amministrativo",
        "event_hint": "pat_notifica_o_deposito",
        "label": "Processo amministrativo telematico",
        "office_hint": "TAR o Consiglio di Stato",
        "keywords": ("processo amministrativo telematico", "pat", "siga", "tar", "consiglio di stato", "segreteria tar", "notifica del ricorso", "d.p.c.m. 40/2016", "dpcm 40/2016"),
        "regex": (r"\bd\.?\s*p\.?\s*c\.?\s*m\.?\s*40\s*/\s*2016\b", r"\bart\.?\s*14\b.*\bd\.?\s*p\.?\s*c\.?\s*m\.?\s*40\b"),
        "min_features": 1,
        "base_confidence": 0.78,
        "norms": (
            ("D.P.C.M. 40/2016", "Regole tecnico-operative del processo amministrativo telematico"),
            ("c.p.a., art. 136 e allegato 2", "Comunicazioni e depositi telematici nel processo amministrativo"),
            ("Reg. UE 910/2014 eIDAS", "Firme elettroniche e servizi fiduciari"),
        ),
        "questions": (
            "La PEC documenta notifica del ricorso, deposito PAT o comunicazione di segreteria?",
            "La prova della notifica contiene messaggio completo, atto e ricevuta di avvenuta consegna?",
            "Formato firma e file allegati sono coerenti con PAT e specifiche applicabili?",
        ),
    },
    {
        "id": "ptt_tributario",
        "event_hint": "ptt_notifica_o_deposito",
        "label": "Processo tributario telematico",
        "office_hint": "Corte di giustizia tributaria",
        "keywords": ("processo tributario telematico", "ptt", "sigit", "s.i.gi.t", "corte di giustizia tributaria", "commissione tributaria", "ricorso tributario", "controdeduzioni telematiche", "decreto 163/2013"),
        "regex": (r"\bd\.?\s*m\.?\s*163\s*/\s*2013\b", r"\bart\.?\s*16[- ]?bis\b.*\bd\.?\s*lgs\.?\s*546\s*/\s*1992\b"),
        "min_features": 1,
        "base_confidence": 0.78,
        "norms": (
            ("D.M. MEF 163/2013", "Regole del processo tributario telematico"),
            ("D.Lgs. 546/1992, art. 16-bis", "Comunicazioni, notificazioni e depositi telematici tributari"),
            ("D.P.R. 68/2005", "PEC e ricevute"),
        ),
        "questions": (
            "La PEC riguarda notifica del ricorso, deposito PTT o comunicazione della Corte tributaria?",
            "Sono presenti ricevute PEC, atto e allegati fiscali richiamati?",
            "Il termine fiscale/processuale va calcolato da consegna PEC, deposito o provvedimento?",
        ),
    },
    {
        "id": "penale_snt",
        "event_hint": "penale_snt",
        "label": "Notificazione o comunicazione penale SNT",
        "office_hint": "Ufficio penale",
        "keywords": ("sistema notificazioni telematiche", "snt", "notificazioni telematiche penali", "procura della repubblica", "tribunale penale", "atti del pubblico ministero", "art. 151 c.p.p", "art. 148 c.p.p"),
        "regex": (r"\bart\.?\s*151\b.*\bc\.?\s*p\.?\s*p\.?\b", r"\bart\.?\s*148\b.*\bc\.?\s*p\.?\s*p\.?\b"),
        "min_features": 1,
        "base_confidence": 0.78,
        "norms": (
            ("D.L. 179/2012, art. 16", "Notificazioni e comunicazioni telematiche in ambito giustizia"),
            ("Circolare Ministero Giustizia 11 dicembre 2014", "Avvio SNT penale"),
            ("c.p.p., artt. 148 e 151", "Notificazioni e atti del pubblico ministero"),
        ),
        "questions": (
            "La PEC e' diretta al difensore, alla parte o ad altro soggetto abilitato?",
            "L'atto penale notificato contiene termine di impugnazione, deposito o comparizione?",
            "Il canale SNT e le ricevute sono completi e riferibili all'atto allegato?",
        ),
    },
    {
        "id": "penale_pdp",
        "event_hint": "penale_deposito_portale",
        "label": "Deposito atti penali o portale penale",
        "office_hint": "Portale processo penale telematico",
        "keywords": ("portale deposito atti penali", "pdp", "deposito atti penali", "portale processo penale telematico", "nomina difensore", "deposito querela", "atti penali telematici"),
        "regex": (r"\bp\.?\s*d\.?\s*p\.?\b",),
        "min_features": 1,
        "base_confidence": 0.7,
        "norms": (
            ("D.M. Giustizia 44/2011", "Regole tecniche anche per tecnologie nel processo penale"),
            ("Provvedimento DGSIA 7 agosto 2024 (in vigore dal 30/09/2024)", "Specifiche tecniche processo civile e penale"),
            ("Normativa PPT vigente", "Depositi e portale penale da verificare sul tipo atto"),
        ),
        "questions": (
            "La PEC conferma deposito o contiene richiesta/errore del portale penale?",
            "Tipo di atto, registro e ufficio sono riconoscibili?",
            "Esistono esiti successivi o ricevute da attendere?",
        ),
    },
    {
        "id": "pec_ricevuta_certificata",
        "event_hint": "ricevuta_pec",
        "label": "Ricevuta PEC certificata",
        "office_hint": "",
        "keywords": ("ricevuta di accettazione", "ricevuta di avvenuta consegna", "avvenuta consegna", "mancata consegna", "anomalia messaggio", "daticert.xml", "postacert.eml"),
        "regex": (r"\brd?ac\b", r"\brac\b", r"\bpostacert\b"),
        "min_features": 1,
        "base_confidence": 0.74,
        "norms": (
            ("D.P.R. 68/2005, art. 6", "Ricevuta di accettazione e avvenuta consegna"),
            ("CAD, art. 48", "Trasmissione telematica con ricevute opponibili se conforme"),
            ("Reg. UE 910/2014 eIDAS", "Servizi elettronici di recapito certificato"),
        ),
        "questions": (
            "La ricevuta e' accettazione, consegna, mancata consegna o anomalia?",
            "La ricevuta contiene dati di certificazione e riferimento al messaggio originario?",
            "Per una notifica, la ricevuta contiene messaggio completo e allegati?",
        ),
    },
    {
        "id": "domicilio_digitale_pubblici_elenchi",
        "event_hint": "domicilio_digitale",
        "label": "Domicilio digitale e pubblici elenchi",
        "office_hint": "",
        "keywords": ("reginde", "ini-pec", "inipec", "inad", "registro ppaa", "pubblici elenchi", "domicilio digitale", "art. 16-ter", "art. 16-sexies"),
        "regex": (r"\bart\.?\s*16[- ]?ter\b", r"\bart\.?\s*16[- ]?sexies\b"),
        "min_features": 1,
        "base_confidence": 0.68,
        "norms": (
            ("D.L. 179/2012, artt. 16-ter e 16-sexies", "Pubblici elenchi e domicilio digitale"),
            ("CAD, artt. 6-bis, 6-quater e 62", "Indici e domicili digitali"),
            ("RegistroPPAA PST", "Pubblico elenco per notificazioni e comunicazioni"),
        ),
        "questions": (
            "Da quale pubblico elenco e' tratto l'indirizzo PEC?",
            "Il destinatario corrisponde al soggetto processuale o amministrativo?",
            "Serve attestare la provenienza dell'indirizzo per la prova della notifica?",
        ),
    },
)


def _keyword_matches(keyword: Any, lower_text: str) -> bool:
    needle = str(keyword or "").lower()
    if not needle:
        return False
    if len(needle) <= 5 and re.fullmatch(r"[a-z0-9]+", needle):
        return bool(re.search(rf"\b{re.escape(needle)}\b", lower_text, re.I))
    return needle in lower_text


def _rule_matches(rule: dict[str, Any], lower_text: str) -> list[str]:
    required_keywords = tuple(rule.get("required_keywords") or ())
    if required_keywords and not any(_keyword_matches(keyword, lower_text) for keyword in required_keywords):
        return []
    features: list[str] = []
    for keyword in rule.get("keywords") or ():
        if _keyword_matches(keyword, lower_text):
            features.append(f"keyword:{keyword}")
    for pattern in rule.get("regex") or ():
        if re.search(str(pattern), lower_text, re.I | re.S):
            features.append(f"pattern:{pattern}")
    return features


def _dedupe_dicts(items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in items:
        label = clean_text(item.get("label"))
        reason = clean_text(item.get("reason"))
        key = (label.lower(), reason.lower())
        if not label or key in seen:
            continue
        seen.add(key)
        result.append({"label": label, "reason": reason})
    return result


def _dedupe_texts(items: Iterable[Any]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        text = clean_text(item)
        key = text.lower()
        if not text or key in seen:
            continue
        seen.add(key)
        result.append(text)
    return result


def detect_pec_legal_context(text: str) -> dict[str, Any]:
    """Riconosce contesti processuali che richiedono presidio dell'avvocato."""

    raw = clean_text(text)
    lower = raw.lower()
    matches: list[dict[str, Any]] = []
    for rule in LEGAL_CONTEXT_RULES:
        features = _rule_matches(rule, lower)
        if len(features) < int(rule.get("min_features") or 1):
            continue
        confidence = float(rule.get("base_confidence") or 0.55) + min(0.18, len(set(features)) * 0.035)
        matches.append(
            {
                "id": rule["id"],
                "label": rule["label"],
                "event_hint": rule["event_hint"],
                "office_hint": rule.get("office_hint") or "",
                "confidence": round(min(confidence, 0.98), 3),
                "features": features,
                "normative_references": [
                    {"label": label, "reason": reason}
                    for label, reason in list(rule.get("norms") or ())
                ],
                "agent_questions": list(rule.get("questions") or ()),
            }
        )
    if not matches:
        return {}
    matches.sort(key=lambda item: float(item.get("confidence") or 0.0), reverse=True)
    primary = matches[0]
    normative_refs = _dedupe_dicts(ref for match in matches for ref in list(match.get("normative_references") or []))
    questions = _dedupe_texts(
        [
            "Quale atto risulta notificato, depositato o comunicato negli allegati?",
            "Quale ufficio, numero RG/protocollo, parti e destinatari emergono da testo e allegati?",
            "Quale data di consegna/perfezionamento risulta dai dati di certificazione PEC?",
            "La comunicazione apre termini per opposizione, comparizione, impugnazione o adempimenti?",
            "Esiste un fascicolo gia' aperto o va proposto un nuovo collegamento?",
            *(question for match in matches for question in list(match.get("agent_questions") or [])),
        ]
    )
    recommended_actions = [
        "Segnalare subito il contesto telematico/processuale riconosciuto.",
        "Aprire atto e ricevute prima di assumere una scadenza.",
        "Verificare provenienza, pubblico elenco o ufficio mittente quando rilevante.",
        "Proporre collegamento al fascicolo tramite RG, parti, ufficio e parole chiave.",
        "Registrare automaticamente il presidio operativo e preparare eventuale richiesta di integrazione da validare prima dell'invio.",
    ]
    all_features = _dedupe_texts(feature for match in matches for feature in list(match.get("features") or []))
    return {
        "event_hint": primary["event_hint"],
        "office_hint": primary.get("office_hint") or "",
        "label": primary.get("label") or "",
        "confidence": primary["confidence"],
        "features": all_features,
        "matched_contexts": matches[:6],
        "normative_references": normative_refs,
        "agent_questions": questions,
        "recommended_actions": recommended_actions,
        "agent_policy": {
            "stance": "presidio_non_bloccante",
            "must_do": [
                "distinguere dato certo da MIME/ricevute, dato estratto con confidence e inferenza normativa",
                "segnalare il possibile termine senza calcolarlo come definitivo se mancano atto, data o base giuridica certa",
                "registrare automaticamente presidi e scadenze operative; non inviare, depositare o assumere termini legali conclusivi senza validazione dell'avvocato",
                "citare il contesto normativo come riferimento operativo, non come parere conclusivo",
            ],
        },
    }


# Identita' di un termine generato da PEC, per riconoscere la stessa comunicazione arrivata con un
# altro Message-ID quando il fascicolo non e' collegato (reinvio della cancelleria, doppio indirizzo).
# Fail-safe: si accorpa solo con RG, ufficio, codice del termine e data tutti presenti e identici;
# nel dubbio la seconda scadenza resta e viene marcata come possibile doppione, mai eliminata.
PEC_DEADLINE_IDENTITY_PREFIX = "PEC_IDENTITA_TERMINE"
PEC_DEADLINE_DUPLICATE_OF_PREFIX = "PEC_DOPPIONE_DI"
PEC_DEADLINE_POSSIBLE_DUPLICATE_PREFIX = "PEC_POSSIBILE_DOPPIONE"
_GENERIC_DEADLINE_PROFILE_CODES = frozenset({"", "PEC_AUTO_PRESIDIO"})


def _deadline_identity_line(*, rg: Any, ufficio: Any, profile_code: Any, due_date: Any) -> str:
    rg_match = re.search(r"\b(\d{1,7})\s*/\s*(\d{4})\b", str(rg or ""))
    rg_value = f"{int(rg_match.group(1))}/{rg_match.group(2)}" if rg_match else ""
    office = " ".join(re.sub(r"[^0-9a-zà-ù]+", " ", str(ufficio or "").casefold()).split())
    code = clean_text(profile_code or "", 120).upper()
    day = str(due_date or "")[:10]
    return f"{PEC_DEADLINE_IDENTITY_PREFIX}:{rg_value}|{office}|{code}|{day}"


def _deadline_identity_office_sender(parsed: dict[str, Any]) -> str:
    """Indirizzo PEC dell'ufficio giudiziario mittente, quando l'ufficio non e' nel profilo.

    Solo domini del circuito giustizia (comunicazioni di cancelleria, art. 16 d.l. 179/2012):
    un mittente qualsiasi non identifica l'ufficio e lascia l'identita' incompleta (fail-safe)."""
    headers = parsed.get("headers") if isinstance(parsed.get("headers"), dict) else {}
    for item in headers.get("from") or []:
        email = str((item or {}).get("email") if isinstance(item, dict) else item or "").strip().casefold()
        domain = email.rpartition("@")[2]
        if domain and (domain.endswith("giustiziacert.it") or domain.endswith("ga-cert.it")):
            return email
    return ""


def _deadline_identity_parts(line: str) -> tuple[str, str, str, str]:
    raw = str(line or "").split(":", 1)[1] if ":" in str(line or "") else ""
    parts = (raw.split("|") + ["", "", "", ""])[:4]
    return parts[0], parts[1], parts[2], parts[3]


def _unlinked_deadline_duplicate(
    existing_items: Iterable[Any],
    *,
    identity_line: str,
    title: str,
    source_message_id: str,
    marker: str,
) -> tuple[Any | None, Any | None]:
    """(stesso termine certo, possibile doppione) tra le scadenze PEC automatiche ancora attive."""
    rg, office, code, day = _deadline_identity_parts(identity_line)
    generic = code in _GENERIC_DEADLINE_PROFILE_CODES
    certain: Any | None = None
    doubtful: Any | None = None
    for item in existing_items:
        status = str(getattr(getattr(item, "stato", ""), "value", getattr(item, "stato", "")) or "")
        if status == "ANNULLATO":
            continue
        note = str(getattr(item, "note", "") or "")
        lines = [line.strip() for line in note.splitlines() if line.strip()]
        if ("PEC_AUDIT:" not in note and "PEC_TERMINE_PROPOSTO:" not in note) or marker in lines:
            continue
        item_source = clean_text(getattr(item, "source_message_id", "") or "", 320)
        if source_message_id and item_source == source_message_id:
            continue
        if str(getattr(item, "data_scadenza", "") or "")[:10] != day:
            continue
        item_code = clean_text(getattr(item, "deadline_profile_code", "") or "", 120).upper()
        if item_code != code:
            continue
        same_title = clean_text(getattr(item, "titolo", "") or "", 120).casefold() == clean_text(title, 120).casefold()
        identity = next((line for line in lines if line.startswith(f"{PEC_DEADLINE_IDENTITY_PREFIX}:")), "")
        if identity:
            item_rg, item_office, _item_code, _item_day = _deadline_identity_parts(identity)
            if rg and office and item_rg == rg and item_office == office and (not generic or same_title):
                certain = certain or item
                continue
            if (rg and item_rg and rg != item_rg) or (office and item_office and office != item_office):
                continue
            if (rg or office) and (item_rg or item_office) and (not generic or same_title):
                doubtful = doubtful or item
            continue
        if same_title and not generic:
            doubtful = doubtful or item
    return certain, doubtful


_ATTACHMENT_ACT_TOKENS = frozenset({
    "atto", "atti", "ricorso", "citazione", "memoria", "memorie", "comparsa", "istanza", "decreto",
    # Provvedimenti del giudice: in ATTACHMENT_CLASSES non esiste una classe dedicata, restano "atto".
    "sentenza", "ordinanza", "verbale", "provvedimento",
})
_ATTACHMENT_RECEIPT_TOKENS = frozenset({"ricevuta", "ricevute", "accettazione", "consegna", "esito", "rdac", "rac"})
# Documenti che contengono parole da ricevuta ma non sono ricevute PEC/PCT.
_ATTACHMENT_NOT_RECEIPT_TOKENS = frozenset({"raccomandata", "fattura", "fatture", "parcella", "bonifico", "pagamento"})
_ATTACHMENT_NOT_PROXY_TOKENS = frozenset({"pagamento", "pagamenti", "sepa", "bonifico", "rid"})


def _attachment_name_tokens(name: str) -> set[str]:
    """Parole del nome file: separatori e CamelCase («EsitoAtto.xml» → esito, atto, xml)."""
    spaced = re.sub(r"(?<=[a-zà-ù])(?=[A-Z])", " ", str(name or ""))
    return {token for token in re.split(r"[^0-9a-zà-ù]+", spaced.casefold()) if token}


def _has_word(text: str, words: Iterable[str]) -> bool:
    return any(re.search(rf"(?<![0-9a-zà-ù]){re.escape(word)}(?![0-9a-zà-ù])", text) for word in words)


def classify_attachment(item: AttachmentPayload, message_context: str = "") -> tuple[str, float, str]:
    name = item.filename.lower()
    mime = item.content_type.lower()
    context = f"{name} {mime} {message_context[:3000].lower()}"
    tokens = _attachment_name_tokens(item.filename)
    # 1. Nomi tecnici della busta PEC e messaggi annidati.
    if any(needle in name for needle in ("daticert.xml", "postacert.eml", "postacert.xml")):
        return "daticert", 0.96, "nome tecnico PEC riconosciuto"
    if name.endswith(".eml") or "message/rfc822" in mime:
        return "eml", 0.95, "messaggio EML allegato o annidato"
    # 2. Firma staccata e certificati: non sono documenti (.p7m resta l'atto firmato).
    if name.endswith((".p7s", ".cer", ".crl")) or "pkcs7-signature" in mime:
        return "firma", 0.94, "firma staccata o certificato"
    # 3. File tecnici del deposito (DatiAtto.xml, EsitoAtto.xml, IndiceBusta.xml, Comunicazione.xml…):
    #    prima delle regole sul nome, perche' «Atto» nel nome non ne fa un atto processuale.
    if name.endswith((".xml", ".xsd")) or tokens & {"segnatura", "indicebusta", "busta"}:
        return "tecnico", 0.76, "file tecnico del deposito"
    # 4. Regole sul solo nome, a parola intera (contratto_locazione non e' un «atto»).
    if "procura" in tokens or ("mandato" in tokens and not tokens & _ATTACHMENT_NOT_PROXY_TOKENS):
        return "procura", 0.91, "nome riconducibile a procura"
    if tokens & _ATTACHMENT_RECEIPT_TOKENS and not tokens & _ATTACHMENT_NOT_RECEIPT_TOKENS:
        return "ricevute", 0.88, "nome riconducibile a ricevuta PEC/PCT"
    if tokens & _ATTACHMENT_ACT_TOKENS:
        return "atto", 0.86, "nome riconducibile ad atto processuale"
    # Le regole di contenuto guardano anche il corpo del messaggio, ma solo dopo
    # quelle tecniche: il corpo di una PEC del PCT cita sempre daticert.xml e
    # postacert.eml e farebbe classificare "daticert" anche il provvedimento.
    content_rules: tuple[tuple[str, float, tuple[str, ...], str], ...] = (
        ("procura", 0.91, ("mandato alle liti", "procura alle liti"), "nome o testo riconducibile a procura"),
        ("atto", 0.84, ("atto", "ricorso", "citazione", "memoria", "comparsa", "istanza", "decreto"), "atto processuale riconosciuto"),
        ("istruttorio", 0.78, ("documento", "doc.", "allegato", "prova", "verbale", "relazione", "ctu"), "allegato istruttorio probabile"),
    )
    for label, score, needles, reason in content_rules:
        if _has_word(context, needles):
            return label, score, reason
    if (mime.startswith("application/pdf") or name.endswith((".pdf", ".pdf.p7m"))) and any(
        needle in context for needle in ("giudice di pace", "notificazione", "d.l. 179/2012")
    ):
        return "atto", 0.72, "PDF probabile di notifica giudiziaria"
    if item.data and len(item.data) < 512:
        return "da confermare", 0.46, "file troppo piccolo per classificazione affidabile"
    if mime.startswith("application/pdf") or name.endswith(".pdf"):
        return "da confermare", 0.52, "PDF senza segnali sufficienti"
    return "altro", 0.62, "classificazione residuale per formato non specifico"


_ZIP_ATTACHMENT_TYPES = {"application/zip", "application/x-zip-compressed"}
PEC_ATTACHMENT_EXTRACTION_VERSION = "2026-08-04-pdf-links-and-acquisition-v2"


def _is_zip_attachment(filename: str, content_type: str = "") -> bool:
    return str(filename or "").lower().endswith(".zip") or str(content_type or "").lower() in _ZIP_ATTACHMENT_TYPES


def _looks_like_raw_zip_text(text: str) -> bool:
    sample = str(text or "").lstrip("\ufeff \t\r\n")
    if not sample.startswith("PK"):
        return False
    head = sample[:1200]
    return len(sample) > 200 or any(marker in head for marker in ("\x00", "\x03", "\x04", "\x14", ".pdf", "[Content_Types]"))


def _is_stale_zip_ocr_text(filename: str, content_type: str, ocr_text: str) -> bool:
    return _is_zip_attachment(filename, content_type) and _looks_like_raw_zip_text(ocr_text)


def _unique_preserving_order(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(text)
    return result


def _unique_issue_entries(values: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str, str]] = set()
    result: list[dict[str, Any]] = []
    for item in values:
        if not isinstance(item, dict):
            continue
        key = (
            clean_text(item.get("code")),
            clean_text(item.get("title")),
            clean_text(item.get("detail")),
        )
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def _pdf_uri_links(data: bytes) -> list[str]:
    """Estrae i link cliccabili del PDF, anche quando il testo visibile e' solo una label."""

    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(io.BytesIO(data))
    except Exception:
        return []
    links: list[str] = []
    for page in getattr(reader, "pages", []) or []:
        try:
            annotations = page.get("/Annots") or []
        except Exception:
            annotations = []
        for annotation in annotations:
            try:
                obj = annotation.get_object() if hasattr(annotation, "get_object") else annotation
                action = obj.get("/A") or {}
                if hasattr(action, "get_object"):
                    action = action.get_object()
                uri = action.get("/URI") if hasattr(action, "get") else ""
                if uri:
                    links.append(str(uri))
            except Exception:
                continue
    return _unique_preserving_order(links)


def _append_pdf_uri_links(text: str, data: bytes) -> str:
    links = _pdf_uri_links(data)
    if not links:
        return text
    link_text = "\n".join(f"Link PDF cliccabile: {url}" for url in links)
    return "\n".join(part for part in (text, link_text) if str(part or "").strip())


def _looks_like_pdf_bytes(data: bytes) -> bool:
    return bytes(data or b"").lstrip()[:5] == b"%PDF-"


# Profondità massima degli zip dentro gli zip: le comunicazioni di cancelleria ne usano al più due livelli.
_PROFONDITA_ZIP = 2


def _contenuto_p7m(data: bytes) -> bytes | None:
    """Il documento dentro la busta CAdES (art. 24 CAD; D.M. 44/2011 art. 12), anche in base64."""
    from pct.firma import estrai_contenuto_cades

    contenuto = estrai_contenuto_cades(data)
    if contenuto is None and data[:2] in (b"MI", b"--"):
        try:
            grezzo = re.sub(rb"-----[^-]+-----|\s", b"", data)
            contenuto = estrai_contenuto_cades(base64.b64decode(grezzo, validate=True))
        except (binascii.Error, ValueError):
            contenuto = None
    return contenuto


def extract_text_with_coverage(item: AttachmentPayload, _profondita: int = 0) -> tuple[str, float]:
    name = item.filename
    lower = name.lower()
    if lower.endswith(".p7m"):
        # Provvedimento firmato: si legge il documento firmato, mai i byte della busta.
        contenuto = _contenuto_p7m(item.data)
        if not contenuto:
            return "", 0.0
        interno = AttachmentPayload(index=item.index, filename=name[:-4], content_type="", data=contenuto)
        return extract_text_with_coverage(interno, _profondita)
    text = ""
    allow_binary_fallback = True
    is_zip = _is_zip_attachment(name, item.content_type)
    if item.content_type.startswith("text/") or lower.endswith((".txt", ".xml", ".csv")):
        text = item.data.decode("utf-8", errors="replace")
    elif lower.endswith(".eml") or item.content_type == "message/rfc822":
        try:
            nested = message_from_bytes(item.data)
            plain, html, _attachments = extract_message_parts(nested)
            text = plain or clean_text(re.sub(r"<[^>]+>", " ", html))
        except Exception:
            text = item.data.decode("utf-8", errors="replace")
    elif lower.endswith((".pdf", ".png", ".jpg", ".jpeg", ".jfif", ".webp", ".tif", ".tiff", ".bmp")):
        if lower.endswith(".pdf") and not _looks_like_pdf_bytes(item.data):
            allow_binary_fallback = False
            text = ""
        else:
            try:
                from pct.ocr import estrai_testo

                text = estrai_testo(item.data, name)
            except Exception:
                text = ""
        if lower.endswith(".pdf"):
            text = _append_pdf_uri_links(text, item.data)
    elif is_zip:
        allow_binary_fallback = False
        parts: list[str] = []
        if _profondita < _PROFONDITA_ZIP:
            try:
                with zipfile.ZipFile(io.BytesIO(item.data)) as archive:
                    for entry in archive.infolist()[:30]:
                        if entry.is_dir() or entry.file_size > 12_000_000:
                            continue
                        if not entry.filename.lower().endswith((".pdf", ".txt", ".xml", ".csv", ".eml", ".p7m", ".zip")):
                            continue
                        interno = AttachmentPayload(index=item.index, filename=entry.filename, content_type="", data=archive.read(entry))
                        entry_text, _copertura = extract_text_with_coverage(interno, _profondita + 1)
                        if entry_text:
                            parts.append(f"[{entry.filename}]\n{entry_text}")
            except Exception:
                parts = []
        text = "\n\n".join(parts)
    if not text and allow_binary_fallback:
        decoded = item.data.decode("utf-8", errors="ignore")
        printable = sum(1 for char in decoded if char.isprintable() or char.isspace())
        if decoded and printable / max(len(decoded), 1) > 0.65:
            text = decoded
    cleaned = clean_text(text, TESTO_ALLEGATO_MAX)
    if not item.data:
        return cleaned, 0.0
    if not cleaned:
        return "", 0.0
    ratio = min(1.0, len(cleaned.encode("utf-8", errors="ignore")) / max(len(item.data), 1))
    if item.content_type.startswith("text/") or lower.endswith((".txt", ".xml", ".eml")):
        ratio = max(ratio, 0.9)
    return cleaned, round(ratio, 3)


def verify_signature(item: AttachmentPayload) -> tuple[str, dict[str, Any]]:
    name = item.filename.lower()
    details: dict[str, Any] = {"filename": item.filename, "content_type": item.content_type, "checks": []}
    if b"IUSENTRA_INVALID_SIGNATURE" in item.data or "firma_invalida" in name or "invalid" in name:
        details["checks"].append({"name": "contenuto", "status": "invalid", "detail": "marcatore di firma non valida nel dataset di controllo"})
        return "non_valida", details
    if name.endswith(".p7m"):
        try:
            from pct.firma import busta_cades_valida

            is_cades = busta_cades_valida(item.data)
        except Exception:
            is_cades = False
        if not is_cades:
            details["checks"].append(
                {
                    "name": "CAdES",
                    "status": "not_applicable",
                    "detail": "contenuto non CAdES/PKCS#7",
                }
            )
            return "non_applicabile", details
    if name.endswith(".pdf") and not _looks_like_pdf_bytes(item.data):
        details["checks"].append({"name": "PDF", "status": "not_applicable", "detail": "contenuto non PDF"})
        return "non_applicabile", details
    if not (name.endswith((".p7m", ".pdf")) or item.data.startswith(b"%PDF")):
        return "non_applicabile", details
    try:
        from pct.firma import analizza_firma_documento, busta_cades_valida

        signatures = analizza_firma_documento(item.data, item.filename)
        details["signatures"] = signatures
        if name.endswith(".p7m"):
            valid_cades = busta_cades_valida(item.data)
            details["checks"].append({"name": "CAdES", "status": "valid" if valid_cades else "invalid"})
            return ("valida" if valid_cades else "non_valida"), details
        if signatures:
            expired = any(bool(sig.get("scaduto")) for sig in signatures if isinstance(sig, dict))
            return ("scaduta" if expired else "valida"), details
        details["checks"].append({"name": "PAdES", "status": "missing", "detail": "nessuna firma PDF rilevata"})
        return "assente", details
    except Exception as exc:
        details["checks"].append({"name": "verifica", "status": "error", "detail": str(exc)})
        return "errore", details


def parse_pec_message(raw_mime: bytes) -> dict[str, Any]:
    msg = message_from_bytes(raw_mime)
    text_body, html_body, attachments = extract_message_parts(msg)
    xml_texts = extract_xml_texts(attachments)
    xml_joined = "\n".join(xml_texts.values())
    subject = decode_header_value(msg.get("Subject", ""))
    message_id = str(msg.get("Message-ID", "") or "").strip()
    from_addresses = extract_addresses(msg.get("From", ""))
    to_addresses = extract_addresses(msg.get("To", ""))
    cc_addresses = extract_addresses(msg.get("Cc", ""))
    sender = from_addresses[0]["email"] if from_addresses else ""
    sender_name = from_addresses[0]["name"] if from_addresses else ""
    html_href_urls = extract_html_hrefs(html_body)
    ics_readable = extract_ics_texts(attachments)
    html_leggibile = html_visibile(html_body)
    body_all = "\n".join([subject, text_body, clean_text(html_leggibile), " ".join(html_href_urls), ics_readable, xml_joined])
    # Chi scrive davvero: un ufficio (dominio ministeriale o della giustizia
    # amministrativa/tributaria, anche nel «Per conto di:» della busta) o no.
    fonte_certa = pec_profilo_ufficio.fonte_certa(sender, sender_name) or pec_profilo_ufficio.fonte_dalla_busta(
        sender, {name: text for name, text in xml_texts.items() if "daticert" in name.casefold()}
    )
    procedural_dates = extract_procedural_dates(xml_texts, plain_text=body_all)
    # Tipo della ricevuta: nel daticert.xml reale e' l'ATTRIBUTO tipo di <postacert>
    # (d.m. 2/11/2005, allegato § 2.1.1), non un elemento <tipo>; poi X-Ricevuta, il prefisso
    # fisso dell'oggetto e solo infine le frasi standard del corpo (classificatore unico condiviso
    # con control tower e workflow legale).
    daticert_type = next(
        (
            found
            for name, text in xml_texts.items()
            if "daticert" in name.casefold() or "postacert" in name.casefold()
            for found in [tipo_daticert(text) or xml_tag_value(text, ("tipo",))]
            if found
        ),
        "",
    ) or tipo_daticert(xml_joined)
    if not daticert_type:
        legacy_type = xml_tag_value(xml_joined, ("tipoRicevuta",))
        daticert_type = legacy_type if normalizza_tipo_ricevuta(legacy_type) else ""
    receipt_type, receipt_source = classifica_ricevuta_pec(
        subject,
        "\n".join([text_body, clean_text(html_leggibile)]),
        x_ricevuta=decode_header_value(msg.get("X-Ricevuta", "")),
        daticert_tipo=daticert_type,
        x_trasporto=decode_header_value(msg.get("X-Trasporto", "")),
        # Il Sistema di Interscambio scrive «mancata consegna» della fattura: non e' una ricevuta PEC.
        usa_corpo=not sender.casefold().endswith("fatturapa.it"),
    )
    receipt_xml_type = daticert_type if receipt_type and receipt_source == "daticert" else ""
    receipt_features = [receipt_source] if receipt_type else []
    receipt_original_message_id = _receipt_original_message_id(msg, xml_joined)
    receipt_recipient = _receipt_recipient_address(xml_joined, body_all)
    daticert = [text for name, text in xml_texts.items() if name.casefold() == "daticert.xml"]
    verified_delivery_recipient = ""
    if len(daticert) == 1 and normalizza_tipo_ricevuta(tipo_daticert(daticert[0])) == "avvenuta_consegna":
        verified_delivery_recipient = _normalised_email_address(xml_tag_value(daticert[0], ("consegna",)))

    rg_values = extract_rg_candidates(body_all)
    delivery_date = (
        parsedate_iso(xml_tag_value(xml_joined, ("data", "dataOraConsegna", "dataConsegna")))
        or parsedate_iso(xml_tag_value(xml_joined, ("giorno",)))
    )
    sent_date = parsedate_iso(msg.get("Date", ""))
    certified_features = []
    lower_all = body_all.lower()
    if "postacert" in lower_all or any("daticert" in name.lower() for name in xml_texts):
        certified_features.append("metadati postacert/daticert")
    if receipt_type:
        certified_features.append("tipo ricevuta PEC rilevato")
    if "pec" in sender or "postacert" in sender:
        certified_features.append("mittente PEC o postacert")
    protocol_features = []
    if rg_values:
        protocol_features.append("riferimento RG nel testo o nell'oggetto")
    if re.search(r"\bprot(?:ocollo)?\.?\s*[:\-]?\s*[\w./-]+", body_all, re.I):
        protocol_features.append("riferimento protocollo testuale")
    protocol = rg_values[0] if rg_values else ""
    if not protocol:
        match = re.search(r"\bprot(?:ocollo)?\.?\s*[:\-]?\s*([\w./-]+)", body_all, re.I)
        if match:
            protocol = match.group(1)
    legal_context = detect_pec_legal_context(body_all)
    from pct.fatturazione_sdi_receipts import parse_sdi_receipt
    fiscal_receipts = [
        {**receipt, "attachment_id": str(item.index), "attachment_name": item.filename}
        for item in attachments
        if (receipt := parse_sdi_receipt(item.data)) is not None
    ]
    legal_workflow = classifica_pec_legale(
        subject=subject,
        body=body_all,
        sender=sender,
        recipients=[item.get("email", "") for item in [*to_addresses, *cc_addresses] if isinstance(item, dict)],
        attachments=[
            {
                "filename": item.filename,
                "content_type": item.content_type,
                "size_bytes": len(item.data),
                "sha256": sha256_bytes(item.data),
            }
            for item in attachments
        ],
        message_id=message_id,
        receipt_type=receipt_type,
        receipt_type_known=True,
    )
    if legal_workflow.get("event_type") == "comunicazione_ente_protocollata":
        legal_context = {"event_hint": legal_workflow["event_type"]}
    procedural_profile = build_pec_procedural_profile(
        subject=subject,
        body_text=body_all,
        xml_texts=xml_texts,
        rg_candidates=rg_values,
        sent_date=sent_date,
        delivery_date=delivery_date,
        event_type=str(legal_context.get("event_hint") or legal_workflow.get("event_type") or ""),
        semantic_context=legal_context,
        fonte_certa=fonte_certa,
    )
    if fiscal_receipts:
        # Il tracciato fiscale identifica il dominio; l'autenticità viene
        # provata separatamente sulla busta PEC prima di aggiornare la fattura.
        legal_context = {"event_hint": "ricevuta_sdi", "confidence": 1.0,
            "recommended_actions": ["Acquisire l'esito SdI nella fatturazione, verificando busta PEC e documento trasmesso."],
            "agent_questions": ["Quale fattura e quale trasmissione identifica la ricevuta SdI?"],
            "features": ["XML ricevuta SdI con namespace ufficiale"]}
        procedural_profile = {"tipo_evento": "Ricevuta SdI", "fase_pratica": "Fatturazione elettronica",
            "ricevute_sdi": fiscal_receipts,
            "checklist_avvocato": legal_context["recommended_actions"],
            "domande_lex": legal_context["agent_questions"]}
    office_value = procedural_profile.get("ufficio") or ""
    judge_value = procedural_profile.get("giudice") or ""
    event_value = procedural_profile.get("tipo_evento") or procedural_profile.get("oggetto_evento") or ""
    client_value = procedural_profile.get("cliente") or ""
    party_value = procedural_profile.get("parte_processuale") or ""
    parties_value = procedural_profile.get("parti_processuali") or []
    party_records_value = procedural_profile.get("soggetti_parti") or []
    office_code_value = procedural_profile.get("codice_ufficio") or ""
    notice_time_value = procedural_profile.get("notificato_il") or delivery_date or sent_date
    hearing_time_value = procedural_profile.get("udienza_data_ora") or ""
    hearing_mode_value = procedural_profile.get("modalita_udienza") or ""
    fields = {
        "mittente": field_result(
            {"name": sender_name, "email": sender},
            0.94 if sender else 0.22,
            "Header From decodificato" if sender else "Mittente non presente negli header",
            ["header:From"] if sender else [],
        ),
        "data_invio": field_result(
            sent_date,
            0.9 if sent_date else 0.18,
            "Header Date normalizzato" if sent_date else "Data invio non leggibile",
            ["header:Date"] if sent_date else [],
        ),
        "data_consegna": field_result(
            delivery_date,
            0.92 if delivery_date and xml_joined else 0.58 if delivery_date else 0.2,
            "Data da metadati PEC" if delivery_date and xml_joined else "Data consegna non presente nei metadati",
            ["daticert.xml"] if delivery_date and xml_joined else [],
        ),
        "tipo_ricevuta": field_result(
            receipt_type,
            0.93 if receipt_xml_type else 0.78 if receipt_type else 0.24,
            "Tipo ricevuta da XML PEC" if receipt_xml_type else "Tipo ricevuta da oggetto/testo" if receipt_type else "Tipo ricevuta non riconosciuto",
            ["xml:tipo"] if receipt_xml_type else receipt_features,
        ),
        "protocollo": field_result(
            protocol,
            0.86 if rg_values else 0.64 if protocol else 0.2,
            "Riferimento RG riconosciuto" if rg_values else "Protocollo testuale riconosciuto" if protocol else "Nessun riferimento processuale forte",
            protocol_features,
        ),
        "pec_certificata": field_result(
            bool(certified_features),
            0.95 if len(certified_features) >= 2 else 0.7 if certified_features else 0.25,
            "Indicatori PEC certificata presenti" if certified_features else "Indicatori PEC certificata non sufficienti",
            certified_features,
        ),
        "contesto_legale": field_result(
            legal_context,
            float(legal_context.get("confidence") or 0.0) if legal_context else 0.18,
            "Contesto processuale rilevato nel testo PEC" if legal_context else "Nessun contesto processuale forte rilevato",
            legal_context.get("features") or [] if legal_context else [],
        ),
        "ufficio_giudiziario": field_result(
            office_value,
            0.86 if office_value else 0.2,
            "Ufficio/cancelleria estratto da testo o XML della comunicazione" if office_value else "Ufficio non riconosciuto nei dati disponibili",
            ["profilo_processuale", "eml/xml"] if office_value else [],
        ),
        "codice_ufficio": field_result(
            office_code_value,
            0.9 if office_code_value else 0.2,
            "CodiceUG letto dalla Comunicazione.xml e usato per risolvere l'ufficio reale." if office_code_value else "Codice ufficio non presente nella comunicazione.",
            ["Comunicazione.xml:CodiceUG"] if office_code_value else [],
        ),
        "giudice": field_result(
            judge_value,
            0.86 if judge_value else 0.2,
            "Giudice estratto dalla comunicazione di cancelleria" if judge_value else "Giudice non indicato o non riconosciuto",
            ["profilo_processuale", "comunicazione.xml"] if judge_value else [],
        ),
        "cliente": field_result(
            client_value,
            0.86 if client_value and not procedural_profile.get("cliente_da_verificare") else 0.72 if client_value else 0.2,
            "Cliente letto dalla Comunicazione.xml." if client_value and not procedural_profile.get("cliente_da_verificare") else "Cliente ricavato dalla parte principale indicata in Comunicazione.xml: verificare il fascicolo collegato." if client_value else "Cliente non riconosciuto nei dati disponibili.",
            [str(procedural_profile.get("cliente_origine") or "profilo_processuale")] if client_value else [],
        ),
        "parte_processuale": field_result(
            party_value,
            0.86 if party_value else 0.2,
            "Parte o soggetto processuale letto dalla Comunicazione.xml." if party_value else "Parte/soggetto processuale non riconosciuto.",
            ["profilo_processuale", "comunicazione.xml"] if party_value else [],
        ),
        "parti_processuali": field_result(
            parties_value,
            0.88 if parties_value else 0.2,
            "Elenco parti ricostruito da Ricorrente/Resistente o dai campi parte della Comunicazione.xml." if parties_value else "Elenco parti non riconosciuto.",
            ["profilo_processuale", "comunicazione.xml"] if parties_value else [],
        ),
        "soggetti_parti": field_result(
            party_records_value,
            0.9 if party_records_value else 0.2,
            "Parti processuali conservate con ruolo e fonte XML." if party_records_value else "Ruoli delle parti non riconosciuti.",
            ["Comunicazione.xml:Contenuto"] if party_records_value else [],
        ),
        "evento_processuale": field_result(
            event_value,
            0.84 if event_value else 0.2,
            "Evento processuale estratto dal messaggio o dalla Comunicazione.xml" if event_value else "Evento processuale non riconosciuto",
            ["profilo_processuale", "xml:Oggetto/Tipo Evento"] if event_value else [],
        ),
        "orario_notifica": field_result(
            notice_time_value,
            0.86 if notice_time_value else 0.2,
            "Orario da presidiare letto da notifica/certificazione PEC" if notice_time_value else "Orario non riconosciuto",
            ["profilo_processuale", "daticert/header"] if notice_time_value else [],
        ),
        "orario_udienza": field_result(
            hearing_time_value,
            0.9 if hearing_time_value else 0.2,
            "Data e ora udienza estratte dalla comunicazione di cancelleria" if hearing_time_value else "Data e ora udienza non riconosciute",
            ["profilo_processuale", "comunicazione.xml"] if hearing_time_value else [],
        ),
        "modalita_udienza": field_result(
            hearing_mode_value,
            0.9 if hearing_mode_value else 0.2,
            "Modalità dell'udienza riconosciuta dalla comunicazione" if hearing_mode_value else "Modalità udienza non riconosciuta",
            ["profilo_processuale", "comunicazione.xml"] if hearing_mode_value else [],
        ),
    }
    parsed_for_deposit = {
        "headers": {
            "message_id": message_id,
            "subject": subject,
            "date": sent_date,
        },
        "fields": fields,
        "procedural_profile": procedural_profile,
        "rg_candidates": rg_values,
        "body": {
            "text": clean_text(text_body, 20000),
            "html_text": clean_text(html_leggibile, 20000),
        },
    }
    pct_deposit_correlation = build_pct_deposit_correlation(parsed_for_deposit, xml_texts=xml_texts)
    pct_deposit_receipt = build_pct_deposit_receipt_profile(parsed_for_deposit, xml_texts=xml_texts)
    return {
        "schema": "iusentra.pec.parsed.v2",
        "parser_version": SCHEMA_VERSION,
        "headers": {
            "message_id": message_id,
            "subject": subject,
            "from": from_addresses,
            "to": to_addresses,
            "cc": cc_addresses,
            "date": sent_date,
        },
        "fields": fields,
        "semantic_context": legal_context,
        "legal_workflow": legal_workflow,
        "procedural_profile": procedural_profile,
        "pct_deposit_correlation": pct_deposit_correlation,
        "sdi_receipts": fiscal_receipts,
        "pct_deposit_receipt": pct_deposit_receipt,
        "pec_receipt": {
            "type": receipt_type,
            "original_message_id": receipt_original_message_id,
            "recipient_address": receipt_recipient,
            "daticert_delivery_recipient": verified_delivery_recipient,
            "daticert_message_id": _canonical_message_id_value(xml_tag_value(daticert[0], ("identificativo",))) if len(daticert) == 1 else "",
            "source": "daticert/postacert" if xml_joined else "headers/body",
        },
        "rg_candidates": rg_values,
        "body": {
            "text": clean_text(text_body, 20000),
            "html_text": clean_text(html_leggibile, 20000),
            "href_urls": html_href_urls,
            "ics_text": clean_text(ics_readable, 8000),
        },
        "xml_documents": [{"filename": name, "sha256": sha256_bytes(text.encode("utf-8", errors="replace"))} for name, text in xml_texts.items()],
        "procedural_dates": procedural_dates,
        "attachments": [
            {
                "index": item.index,
                "filename": item.filename,
                "content_type": item.content_type,
                "size_bytes": len(item.data),
                "sha256": sha256_bytes(item.data),
                "nested_message_id": item.nested_message_id,
            }
            for item in attachments
        ],
        "extracted_at": iso_now(),
    }


def event_type_from_parsed(parsed: dict[str, Any], classes: Iterable[str]) -> str:
    if parsed.get("sdi_receipts"):
        return "ricevuta_sdi"
    subject = str((parsed.get("headers") or {}).get("subject") or "")
    body = str(((parsed.get("body") or {}).get("text") or ""))
    receipt = str((((parsed.get("fields") or {}).get("tipo_ricevuta") or {}).get("value") or ""))
    text = f"{subject} {body} {receipt}".lower()
    # Fa fede l'involucro della ricevuta: le notifiche elencate dentro la busta
    # sono documenti depositati, non il tipo del messaggio ricevuto.
    if re.match(r"^(?:POSTA CERTIFICATA:\s*)?(?:ACCETTAZIONE|CONSEGNA|MANCATA CONSEGNA|NON ACCETTAZIONE)"
                r":\s*DEPOSITO TELEMATICO\b", subject.strip(), re.IGNORECASE):
        return "pct_deposito"
    legal_workflow = parsed.get("legal_workflow") if isinstance(parsed.get("legal_workflow"), dict) else {}
    legal_event = str(legal_workflow.get("event_type") or "")
    if legal_event == "comunicazione_ente_protocollata" and not receipt:
        return legal_event
    class_set = set(classes)
    semantic_context = parsed.get("semantic_context") if isinstance(parsed.get("semantic_context"), dict) else {}
    event_hint = str(semantic_context.get("event_hint") or "")
    procedural_profile = parsed.get("procedural_profile") if isinstance(parsed.get("procedural_profile"), dict) else {}
    office = clean_text(procedural_profile.get("ufficio") or "", 220).casefold()
    explicit_gdp_office = "giudice di pace" in office
    explicit_other_court = bool(office) and any(
        marker in office
        for marker in ("tribunale", "corte d'appello", "corte di cassazione", "procura", "tar ", "consiglio di stato")
    )
    if event_hint == "notifica_giudice_pace" and explicit_other_court and not explicit_gdp_office:
        event_hint = ""
    if event_hint in {
        "pct_deposito",
        "comunicazione_cancelleria",
        "notifica_l53",
        "notifica_giudice_pace",
        "notifica_telematica",
        "notifica_unep",
        "pat_notifica_o_deposito",
        "ptt_notifica_o_deposito",
        "penale_snt",
        "penale_deposito_portale",
        "ricevuta_pec",
        "domicilio_digitale",
    }:
        return event_hint
    if explicit_other_court and _contains_any(
        text,
        (
            "notifica",
            "notificazione",
            "comunicazione",
            "d.l. 179/2012",
            "dl 179/2012",
        ),
    ):
        return "comunicazione_cancelleria"
    if _contains_any(
        text,
        (
            "accettazione deposito telematico",
            "esito controlli automatici deposito telematico",
            "esito controlli deposito",
            "deposito telematico",
            "idbusta",
        ),
    ):
        return "pct_deposito"
    if legal_event and legal_event != "pec_non_riconosciuta":
        return legal_event
    if _contains_any(
        text,
        (
            "accettazione deposito telematico",
            "esito controlli automatici deposito telematico",
            "esito controlli deposito",
            "deposito telematico",
            "idbusta",
        ),
    ):
        return "pct_deposito"
    if "deposito" in text or {"atto", "procura"} & class_set:
        return "deposito"
    if "notifica" in text:
        return "notifica"
    if "cancelleria" in text or "comunicazione" in text:
        return "comunicazione"
    if receipt:
        return "ricevuta"
    return "messaggio"


PCT_DEPOSIT_EXPECTED_SEQUENCE: tuple[dict[str, Any], ...] = (
    {
        "id": "accettazione_pec",
        "order": 1,
        "label": "Accettazione PEC",
        "expected": "Ricevuta di accettazione del messaggio inviato dal professionista.",
        "checks": (
            "Message-ID e hash MIME presenti",
            "data e ora di accettazione leggibili",
            "nessuna anomalia di invio o indirizzo destinatario",
        ),
    },
    {
        "id": "consegna_pec",
        "order": 2,
        "label": "Consegna PEC",
        "expected": "Ricevuta di avvenuta consegna al dominio giustizia; la data/ora va presidiata per i termini.",
        "checks": (
            "daticert.xml o ricevuta completa presenti",
            "destinatario ufficio coerente",
            "RG/ufficio/parti ricavabili o da collegare al fascicolo",
        ),
    },
    {
        "id": "esito_controlli_deposito",
        "order": 3,
        "label": "Esito controlli deposito",
        "expected": "PEC con esito dei controlli automatici formali su messaggio e busta telematica.",
        "checks": (
            "assenza di errore fatale o rifiuto tecnico",
            "eventuali warning da leggere e comunicare",
            "atto, DatiAtto.xml, firma e allegati coerenti",
        ),
    },
    {
        "id": "accettazione_o_rifiuto_deposito",
        "order": 4,
        "label": "Accettazione o rifiuto deposito",
        "expected": "PEC finale di accettazione deposito, automatica/manuale, oppure rifiuto/intervento cancelleria.",
        "checks": (
            "accettazione deposito confermata o rifiuto esplicito",
            "data di accettazione e fascicolo corretti",
            "in caso di rifiuto preparare comunicazione e nuova attività",
        ),
    },
)


def _contains_any(text: str, needles: Iterable[str]) -> bool:
    return any(needle in text for needle in needles)


def _pct_controls_non_blocking_acceptance(text: str) -> bool:
    """Riconosce l'esito -1 che richiede presidio, ma non nuovo deposito."""
    return _contains_any(
        text,
        (
            "verra comunque accettato",
            "verra' comunque accettato",
            "verrà comunque accettato",
            "verrà comunque accettato",
            "comunque accettato",
            "non e necessario effettuare nuovamente il deposito",
            "non è necessario effettuare nuovamente il deposito",
            "non è necessario effettuare nuovamente il deposito",
            "in attesa di conferma da parte della cancelleria",
            "in attesa di conferma cancelleria",
        ),
    )


_PCT_DEPOSIT_NEGATION_RE = re.compile(
    r"\bnon\s+(?:[eè]|e['’])\s+stat[oa]\s+accettat\w*|\bnon\s+accettat\w*|"
    r"\bmancata\s+accettazione\s+(?:del\s+)?deposito\b|\bnon\s+accettazione\s+(?:del\s+)?deposito\b|"
    r"\brifiut(?:o|ato|ata|ati)\b(?![^.;\n]{0,40}\bnotific)",
    re.I,
)


def detect_pct_deposit_stage(parsed: dict[str, Any]) -> dict[str, Any]:
    subject = str((parsed.get("headers") or {}).get("subject") or "")
    body = str(((parsed.get("body") or {}).get("text") or ""))
    receipt = str((((parsed.get("fields") or {}).get("tipo_ricevuta") or {}).get("value") or ""))
    text = f"{subject} {body} {receipt}".lower()
    receipt_label = normalizza_tipo_ricevuta(receipt) or tipo_ricevuta_da_oggetto(subject, consenti_inoltro=True)
    if receipt_label in RICEVUTE_NEGATIVE:
        # Avviso di non accettazione / mancata consegna del messaggio di deposito: il deposito non
        # e' arrivato all'ufficio (d.m. 44/2011 art. 13; d.P.R. 68/2005). Mai fase di accettazione.
        return {
            "id": "mancata_consegna_pec",
            "order": 1,
            "label": "Non accettazione o mancata consegna PEC",
            "status": "danger",
            "confidence": 0.92,
            "reason": f"ricevuta PEC negativa ({receipt_label}): il messaggio di deposito non risulta consegnato",
        }
    if _contains_any(text, ("rifiuto deposito", "deposito rifiutato", "rifiutato dalla cancelleria", "rifiuto dell'atto")) or (
        # Negazioni prima delle frasi di accettazione: «il deposito non e' stato accettato»
        # contiene «accettato» ma e' un rifiuto.
        _contains_any(text, ("deposito", "cancelleria"))
        and _PCT_DEPOSIT_NEGATION_RE.search(text)
    ):
        return {
            "id": "rifiuto_deposito",
            "order": 4,
            "label": "Rifiuto deposito",
            "status": "danger",
            "confidence": 0.9,
            "reason": "il testo richiama rifiuto del deposito o rifiuto della cancelleria",
        }
    if _contains_any(text, ("accettazione deposito", "deposito accettato", "accettato dalla cancelleria")):
        return {
            "id": "accettazione_deposito",
            "order": 4,
            "label": "Accettazione deposito",
            "status": "ok",
            "confidence": 0.9,
            "reason": "il testo richiama accettazione del deposito",
        }
    if _contains_any(text, ("esito intervento cancelleria", "intervento cancelleria", "intervento manuale")):
        return {
            "id": "intervento_cancelleria",
            "order": 4,
            "label": "Esito intervento cancelleria",
            "status": "warning",
            "confidence": 0.82,
            "reason": "il testo richiama intervento della cancelleria",
        }
    if _contains_any(text, ("esito controlli automatici", "esito controlli deposito", "controlli automatici")):
        status = "warning" if _contains_any(text, ("warning", "anomalia", "errore")) else "ok"
        if _contains_any(text, ("errore fatale", "fatal", "atto non conforme", "rifiuto tecnico")):
            status = "danger"
        non_blocking_acceptance = _pct_controls_non_blocking_acceptance(text)
        if status == "danger" and non_blocking_acceptance:
            status = "warning"
        return {
            "id": "esito_controlli_deposito",
            "order": 3,
            "label": "Esito controlli deposito",
            "status": status,
            "confidence": 0.88,
            "reason": "il testo richiama l'esito dei controlli automatici del deposito"
            if not non_blocking_acceptance
            else "controlli automatici con anomalia da presidiare: il testo indica attesa conferma cancelleria e non richiede nuovo deposito",
        }
    if _contains_any(text, ("avvenuta consegna", "ricevuta di consegna", "consegna pec", "rdac")):
        return {
            "id": "consegna_pec",
            "order": 2,
            "label": "Consegna PEC",
            "status": "ok",
            "confidence": 0.86,
            "reason": "il testo richiama avvenuta consegna PEC",
        }
    if _contains_any(text, ("ricevuta di accettazione", "accettazione pec", "accettazione del messaggio")):
        return {
            "id": "accettazione_pec",
            "order": 1,
            "label": "Accettazione PEC",
            "status": "ok",
            "confidence": 0.84,
            "reason": "il testo richiama accettazione PEC",
        }
    return {
        "id": "deposito_da_ricondurre",
        "order": 0,
        "label": "Deposito da ricondurre",
        "status": "warning",
        "confidence": 0.45,
        "reason": "il testo indica un deposito, ma la fase della sequenza non è certa",
    }


def build_pct_deposit_lifecycle(parsed: dict[str, Any], attachments: list[dict[str, Any]], event_type: str) -> dict[str, Any]:
    subject = str((parsed.get("headers") or {}).get("subject") or "")
    body = str(((parsed.get("body") or {}).get("text") or ""))
    text = f"{subject} {body}".lower()
    if event_type not in {"deposito", "pct_deposito"} and "deposito" not in text:
        return {}
    stage = detect_pct_deposit_stage(parsed)
    correlation = parsed.get("pct_deposit_correlation") if isinstance(parsed.get("pct_deposit_correlation"), dict) else {}
    if not correlation:
        correlation = build_pct_deposit_correlation(parsed)
    receipt_profile = parsed.get("pct_deposit_receipt") if isinstance(parsed.get("pct_deposit_receipt"), dict) else {}
    if not receipt_profile:
        receipt_profile = build_pct_deposit_receipt_profile(parsed)
    attachment_classes = {str(item.get("classification") or "") for item in attachments}
    stage_status = str(stage.get("status") or "warning")
    expected_next = [
        item
        for item in PCT_DEPOSIT_EXPECTED_SEQUENCE
        if int(item["order"]) > int(stage.get("order") or 0)
    ][:2]
    checks = [
        "Verificare che siano arrivate almeno accettazione PEC, consegna PEC, esito controlli deposito e accettazione/rifiuto deposito.",
        "Non comunicare il deposito come definitivamente accettato finché manca la PEC finale di accettazione deposito o esito cancelleria.",
        "Se l'esito controlli contiene errore fatale o rifiuto tecnico, aprire subito anomalia e preparare comunicazione all'avvocato.",
        "Se l'esito controlli contiene atto non conforme ma indica conferma cancelleria e nessun nuovo deposito, trattarlo come presidio intermedio.",
        "Se manca la consegna PEC, presidiare termini e prova di deposito prima di assumere la data come certa.",
    ]
    if "daticert" not in attachment_classes and "ricevute" not in attachment_classes:
        checks.append("Recuperare o verificare i dati di certificazione PEC collegati al deposito.")
    if "procura" not in attachment_classes:
        checks.append("Verificare se la procura era dovuta per questo deposito e se risulta nella busta o nel fascicolo.")
    if stage_status == "ok" and stage.get("id") == "accettazione_deposito":
        communication = "Deposito verosimilmente accettato: comunicare l'esito solo dopo controllo di fascicolo, RG, atto e allegati."
    elif stage_status == "danger":
        communication = "Deposito con rifiuto o errore critico: segnalare subito e preparare attività correttiva."
    else:
        communication = "Deposito da presidiare: comunicare lo stato intermedio e indicare quali PEC/esiti mancano ancora."
    final_state = str(receipt_profile.get("status") or "")
    if not final_state:
        if str(stage.get("id") or "") == "accettazione_deposito":
            final_state = "accepted_manually" if "manual" in text or "intervento" in text else "accepted"
        elif str(stage.get("id") or "") == "rifiuto_deposito":
            final_state = "rejected"
        elif str(stage.get("id") or "") == "esito_controlli_deposito" and _pct_controls_non_blocking_acceptance(text):
            final_state = "awaiting_clerk_confirmation"
        else:
            final_state = str(stage.get("id") or "pending")
    requires_new_deposit = bool(receipt_profile.get("requires_redeposit"))
    if not receipt_profile and stage_status == "danger":
        requires_new_deposit = not _pct_controls_non_blocking_acceptance(text)
    history_event = {
        "correlation_key": correlation.get("key") or "",
        "stage": stage.get("id") or "",
        "status": final_state,
        "outcome_code": receipt_profile.get("outcome_code"),
        "occurred_at": receipt_profile.get("occurred_at") or "",
        "requires_redeposit": requires_new_deposit,
        "description": clean_text(receipt_profile.get("description") or stage.get("reason") or "", 1200),
    }
    return {
        "kind": "pct_deposit_lifecycle",
        "current_stage": stage,
        "correlation": correlation,
        "receipt": receipt_profile,
        "history_event": history_event,
        "final_state": final_state,
        "requires_new_deposit": requires_new_deposit,
        "technical_notification_suppressed": str(stage.get("id") or "") in {
            "accettazione_pec",
            "consegna_pec",
            "esito_controlli_deposito",
            "accettazione_deposito",
        },
        "expected_sequence": [dict(item) for item in PCT_DEPOSIT_EXPECTED_SEQUENCE],
        "expected_next": [dict(item) for item in expected_next],
        "checks": checks,
        "communication": communication,
        "official_reference": {
            "label": "PST Giustizia - deposito telematico di un atto",
            "url": "https://servizipst.giustizia.it/PST/it/pst_1_0.wp?contentId=SPR376&previousPage=pst_1_2",
        },
    }


def _field_date_value(parsed: dict[str, Any], *keys: str) -> str:
    fields = parsed.get("fields") if isinstance(parsed.get("fields"), dict) else {}
    for key in keys:
        payload = fields.get(key) if isinstance(fields.get(key), dict) else {}
        value = parsedate_iso(payload.get("value"))
        if value:
            return value
    headers = parsed.get("headers") if isinstance(parsed.get("headers"), dict) else {}
    return parsedate_iso(headers.get("date"))


def _date_only(value: str) -> date | None:
    parsed = parsedate_iso(value)
    if not parsed:
        return None
    try:
        return datetime.fromisoformat(parsed.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _operational_due_date(source_date: date | None, *, lead_days: int) -> str:
    base = source_date or datetime.now(ROME_TZ).date()
    candidate = base + timedelta(days=max(0, lead_days))
    return candidate.isoformat()


def _procedural_date_kind(candidate: dict[str, Any]) -> str:
    label = clean_text(candidate.get("label"), 120).lower()
    context = clean_text(candidate.get("context"), 420).lower()
    haystack = f"{label} {context}"
    raw_date = clean_text(candidate.get("raw_date") or candidate.get("date") or "", 40)
    date_pattern = re.escape(raw_date) if raw_date else r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}"
    term_near_date = bool(
        re.search(
            rf"\b(?:termine|scadenza)\b[^.\n]{{0,80}}\b(?:del|entro il|entro|al|il)?\s*{date_pattern}",
            context,
            flags=re.I,
        )
        or re.search(
            rf"{date_pattern}[^.\n]{{0,100}}\b(?:per\s+il\s+deposito|deposito\s+di|note\s+scritte|memorie|costituzion)",
            context,
            flags=re.I,
        )
    )
    if term_near_date or (
        any(needle in label for needle in ("termine", "scadenza", "costituzione"))
        and any(needle in context for needle in ("entro", "termine", "scadenza", "depositare", "deposito", "costituir", "note scritte"))
    ):
        return "termine"
    if any(
        needle in haystack
        for needle in (
            "udienza",
            "fissazione udienza",
            "fissata udienza",
            "udienza fissata",
            "differimento udienza",
            "rinvio udienza",
            "udienza rinviata",
            "pubblica udienza",
            "camera di consiglio",
            "discussione",
            "comparizione",
            "strumenti audiovisivi",
            "videoconferenza",
            "aula virtuale",
        )
    ):
        return "udienza"
    return ""


def _date_label_it(value: str) -> str:
    try:
        parsed = date.fromisoformat(str(value or ""))
    except ValueError:
        return clean_text(value, 20)
    return parsed.strftime("%d/%m/%Y")


def _extract_inline_field(text: str, label: str, *, limit: int = 160) -> str:
    match = re.search(
        rf"\b{re.escape(label)}\s*:\s*(.+?)(?=\s+(?:Data\s+Evento|Tipo\s+Evento|Oggetto|Descrizione|Note|Registrato\s+da|Notificato\s+alla\s+PEC)\s*:|\s+--|$)",
        text or "",
        flags=re.I | re.S,
    )
    return clean_text(match.group(1), limit).strip(" .;:-") if match else ""


def _normalise_event_phrase(value: str) -> str:
    text = clean_text(value, 120).strip(" .;:-")
    text = re.sub(r"\bCPC\b", "c.p.c.", text, flags=re.I)
    text = re.sub(r"\bART\.?\s*", "art. ", text, flags=re.I)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return ""
    return text[:1].upper() + text[1:].lower()


_PAROLE_RINVIO = frozenset({"rinvio", "rinviata", "rinviato", "di", "del", "dell", "della", "d", "udienza", "l", "la"})


def _dettaglio_rinvio(oggetto: str) -> str:
    """Parte dell'oggetto che aggiunge qualcosa a «Rinvio udienza» (vuota se è solo una ripetizione)."""
    parole = re.findall(r"[0-9A-Za-zÀ-ÿ.\-]+", oggetto.lower())
    return " ".join(parola for parola in parole if parola not in _PAROLE_RINVIO)


def _hearing_event_summary(parsed: dict[str, Any], candidate: dict[str, Any]) -> str:
    profile = parsed.get("procedural_profile") if isinstance(parsed.get("procedural_profile"), dict) else {}
    context = clean_text(candidate.get("context") or "", 520)
    object_value = (
        _extract_inline_field(context, "Oggetto", limit=180)
        or clean_text(profile.get("oggetto_evento") or "", 180)
        or clean_text(candidate.get("label") or "", 80)
    )
    description_value = _extract_inline_field(context, "Descrizione", limit=220) or clean_text(profile.get("descrizione_evento") or "", 220)
    event_type = _extract_inline_field(context, "Tipo Evento", limit=120) or clean_text(profile.get("tipo_evento") or "", 120)
    haystack = f"{event_type} {object_value} {description_value} {context}".lower()
    object_norm = _normalise_event_phrase(object_value)
    description_norm = _normalise_event_phrase(description_value)
    if "mancata comparizione" in haystack and "309" in haystack:
        return "Rinvio udienza - mancata comparizione parti ex art. 309 c.p.c."
    if "differimento udienza" in haystack:
        return "Differimento udienza"
    oggetto_evento = f"{event_type} {object_value} {description_value}".lower()
    if re.search(r"\bfissa(?:zione|ta)\s+(?:dell['’]\s*)?udienza\b", oggetto_evento) and not re.search(r"\brinvi\w*\b", oggetto_evento):
        # L'oggetto del registro dice «fissazione»: una parola «rinvio» altrove nel testo non la trasforma in un rinvio.
        return "Fissazione udienza di discussione" if "discussione" in oggetto_evento else "Fissazione udienza"
    if "rinvio" in haystack or "rinviata" in haystack or "rinviato" in haystack:
        # L'oggetto del registro ripete spesso l'evento («Rinvio di udienza»): si aggiunge
        # solo se porta un'informazione in più, per non generare «Rinvio udienza - Rinvio di udienza».
        if object_norm and "rinvio" in object_norm.lower() and _dettaglio_rinvio(object_norm):
            resto = re.sub(r"^rinvio\s+(?:di\s+|dell['’]\s*|della\s+)?udienza\b[\s:\-]*", "", object_norm, flags=re.I)
            if resto != object_norm:
                return f"Rinvio udienza {resto}"
            return f"Rinvio udienza - {object_norm}"
        return "Rinvio udienza"
    if "fissazione udienza" in haystack or "fissata udienza" in haystack:
        if "discussione" in haystack:
            return "Fissazione udienza di discussione"
        return "Fissazione udienza"
    if "discussione" in haystack:
        return "Udienza di discussione"
    if object_norm and object_norm.lower() not in {"udienza", "data processuale"}:
        return object_norm
    if description_norm:
        return description_norm
    return "Udienza"


def _deadline_title_for_procedural_date(parsed: dict[str, Any], candidate: dict[str, Any], *, kind: str, subject: str) -> str:
    profile = parsed.get("procedural_profile") if isinstance(parsed.get("procedural_profile"), dict) else {}
    rg = clean_text(profile.get("numero_rg") or "", 40)
    office = clean_text(profile.get("ufficio") or "", 70)
    date_label = _date_label_it(str(candidate.get("date") or ""))
    if kind == "udienza":
        event = _hearing_event_summary(parsed, candidate)
        details = [event, date_label]
        if rg:
            details.append(f"RG {rg}")
        elif office:
            details.append(office)
        return clean_text(" - ".join(part for part in details if part), 150)
    event = clean_text(profile.get("oggetto_evento") or candidate.get("label") or "", 80)
    prefix = "Termine da PEC"
    details = []
    if rg:
        details.append(f"RG {rg}")
    if event and event.lower() not in subject.lower():
        details.append(event)
    if office and not rg:
        details.append(office)
    middle = f" - {' - '.join(details)}" if details else ""
    return clean_text(f"{prefix}{middle}: {subject}", 150)


def _deadline_description_for_procedural_date(candidate: dict[str, Any], *, kind: str, source: str) -> str:
    context = clean_text(candidate.get("context") or "", 420)
    if kind == "udienza":
        object_value = _extract_inline_field(context, "Oggetto", limit=180)
        description_value = _extract_inline_field(context, "Descrizione", limit=220)
        event_date = _extract_inline_field(context, "Data Evento", limit=80)
        parts = []
        if object_value:
            parts.append(f"Evento: {_normalise_event_phrase(object_value)}")
        if description_value:
            parts.append(f"Dettaglio: {_normalise_event_phrase(description_value)}")
        if event_date:
            parts.append(f"Data evento cancelleria: {event_date}")
        parts.append(f"Fonte: {source}")
        return clean_text(". ".join(parts), 280)
    return clean_text(f"Data processuale futura letta da {source}: {context}", 280)


def _time_label_from_text(value: str) -> str:
    text = clean_text(value, 240)
    if not text:
        return ""
    # Un giorno scritto 07.10.2026 nel titolo o nel nome dell'allegato
    # contiene due cifre valide come ore e minuti, ma non indica un orario.
    text = re.sub(r"\b\d{1,2}\s*\.\s*\d{1,2}\s*\.\s*\d{2,4}\b", " ", text)
    patterns = (
        r"\b(?:alle\s+)?ore\s+(\d{1,2})[:.](\d{2})\b",
        r"\bh\.?\s*(\d{1,2})[:.](\d{2})\b",
        r"\b(\d{1,2})[:.](\d{2})\b",
    )
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.I)
        if not match:
            continue
        hour = int(match.group(1))
        minute = int(match.group(2))
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return f"{hour:02d}:{minute:02d}"
    return ""


def _hearing_time_for_procedural_date(parsed: dict[str, Any], candidate: dict[str, Any]) -> str:
    context = clean_text(candidate.get("context") or "", 520)
    direct = _time_label_from_text(context)
    if direct:
        return direct
    profile = parsed.get("procedural_profile") if isinstance(parsed.get("procedural_profile"), dict) else {}
    for value in (
        profile.get("udienza_data_ora"),
        profile.get("data_evento"),
        profile.get("descrizione_evento"),
        profile.get("oggetto_evento"),
    ):
        result = _time_label_from_text(str(value or ""))
        if result:
            return result
    return ""


def _document_hearing_candidate_segment(document_text: str, candidate: dict[str, Any]) -> str:
    text = str(document_text or "")
    if not text:
        return ""
    target_date = _date_from_iso_or_it(clean_text(candidate.get("date") or "", 20))
    raw_date = clean_text(candidate.get("raw_date") or "", 40)
    probes = [raw_date]
    if target_date:
        probes.extend(
            (
                target_date.strftime("%d/%m/%Y"),
                target_date.strftime("%d.%m.%Y"),
                target_date.strftime("%d-%m-%Y"),
            )
        )
    positions: list[int] = []
    lower = text.casefold()
    for probe in dict.fromkeys(value for value in probes if value):
        start = 0
        needle = probe.casefold()
        while True:
            found = lower.find(needle, start)
            if found < 0:
                break
            positions.append(found)
            start = found + max(1, len(needle))
    if not positions:
        return ""
    target_time = clean_text(candidate.get("time") or "", 10).replace(".", ":")
    position = min(positions)
    if target_time:
        def _time_distance(value: int) -> tuple[int, int]:
            window_start = max(0, value - 120)
            window = text[window_start : value + 700].replace(".", ":")
            found = window.find(target_time)
            return (0, abs((window_start + found) - value)) if found >= 0 else (1, 9999)

        position = min(positions, key=_time_distance)
    all_date_matches = list(
        re.finditer(r"\b\d{1,2}\s*[./-]\s*\d{1,2}\s*[./-]\s*\d{2,4}\b", text)
    )
    all_date_positions = [match.start() for match in all_date_matches]
    segment_start = max(0, position - 320)
    previous_positions = [value for value in all_date_positions if value < position]
    if previous_positions:
        previous = max(previous_positions)
        previous_line_end = text.find("\n", previous, position)
        segment_start = (
            previous_line_end + 1
            if previous_line_end >= 0
            else max(segment_start, (previous + position) // 2)
        )
    segment_end = min(len(text), position + 2400)
    next_positions = [value for value in all_date_positions if value > position]
    if next_positions:
        segment_end = min(segment_end, min(next_positions))
    return text[segment_start:segment_end]


def _remote_hearing_for_procedural_candidate(
    remote_hearing: dict[str, Any],
    candidate: dict[str, Any],
    *,
    kind: str,
    document_text: str = "",
    group_size: int = 1,
) -> dict[str, Any]:
    if kind != "udienza" or not isinstance(remote_hearing, dict) or not remote_hearing:
        return {}
    result = dict(remote_hearing)
    target_iso = clean_text(candidate.get("date") or "", 20)
    target_it = _date_label_it(target_iso)
    raw_date = clean_text(candidate.get("raw_date") or "", 40)
    date_tokens = {value for value in (target_iso, target_it, raw_date) if value}
    target_time = clean_text(candidate.get("time") or "", 10).replace(".", ":")
    times = [
        clean_text(value, 80)
        for value in list(remote_hearing.get("times") or [])
        if clean_text(value, 80)
    ]
    if times:
        matching = [
            value
            for value in times
            if (not date_tokens or any(token in value for token in date_tokens))
            and (not target_time or target_time in value.replace(".", ":"))
        ]
        if matching:
            result["times"] = matching
        elif target_time:
            result["times"] = [f"{target_it or target_iso} ore {target_time}".strip()]

    segment = _document_hearing_candidate_segment(document_text, candidate)
    local_links = _extract_remote_hearing_links(segment) if segment else []
    if local_links:
        source = clean_text(candidate.get("source") or "documento dell'udienza", 180)
        for item in local_links:
            item["source"] = source
            item["exact_match"] = bool(item.get("exact"))
        result["links"] = local_links
        result["pdf_required"] = False
    elif group_size > 1:
        result["links"] = []
        if result.get("detected"):
            result["pdf_required"] = True
    if segment:
        access_info = _extract_remote_hearing_access_lines(segment)
        if access_info:
            result["access_info"] = [
                re.sub(
                    r"\b(?:https?://|www\.)\S+",
                    "[link indicato nel campo udienza da remoto]",
                    line,
                )
                for line in access_info
            ]
        meeting_match = re.search(
            r"\b(?:ID\s+(?:riunione|meeting)|meeting\s+ID)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\s-]{3,80})",
            segment,
            flags=re.I,
        )
        passcode_match = re.search(
            r"\b(?:passcode|password|codice\s+(?:di\s+)?accesso)\s*([:\-]?)\s*([A-Z0-9][A-Z0-9._-]{2,80})",
            segment,
            flags=re.I,
        )
        # Un codice vero ha una cifra o segue i due punti; «CodiceFiscaleDestinatario» di Comunicazione.xml non lo è.
        if passcode_match and (
            not (passcode_match.group(1) or re.search(r"\d", passcode_match.group(2)))
            or re.search(r"fiscale|destinatario|mittente", passcode_match.group(2), re.I)
        ):
            passcode_match = None
        if meeting_match:
            # «ID riunione: 123 456 789 Passcode: …»: l'ID finisce dove riprendono le parole.
            result["meeting_id"] = clean_text(re.sub(r"\s+[^\d\s].*$", "", meeting_match.group(1)), 160)
        if passcode_match:
            result["passcode"] = clean_text(passcode_match.group(2), 160)
    return {key: value for key, value in result.items() if value not in ("", [], {})}


def _deadline_responsible_actor(actor: str) -> str:
    value = clean_text(actor, 80)
    technical = value.lower()
    if not value or technical in {
        "pec-api",
        "pec-worker",
        "pec-linker",
        "pec-demo",
        "pec-maintenance",
        "pytest",
        "codex-test",
    }:
        return ""
    if technical.startswith(("codex", "pec-")):
        return ""
    return value


def _date_from_iso_or_it(value: str) -> date | None:
    text = clean_text(value, 80)
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        pass
    match = re.search(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b", text)
    if not match:
        return None
    day, month, year = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _agenda_datetime_from_text(value: str, *, fallback_date: date | None = None) -> str:
    text = clean_text(value, 160)
    if not text:
        return ""
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(ROME_TZ).replace(tzinfo=None)
        if parsed.hour or parsed.minute or parsed.second:
            return parsed.replace(second=0, microsecond=0).isoformat(timespec="seconds")
    except Exception:
        pass
    day = _date_from_iso_or_it(text) or fallback_date
    time_label = _time_label_from_text(text)
    if day and time_label:
        hour, minute = [int(part) for part in time_label.split(":", 1)]
        return datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute).isoformat(timespec="seconds")
    return ""


def _agenda_datetime_for_pec_proposal(
    target_date: str,
    proposal: dict[str, Any],
    report: dict[str, Any],
    remote_extra: dict[str, Any],
) -> str:
    deadline_kind = str(proposal.get("deadline_kind") or "")
    remote_hearing = bool(remote_extra.get("remote_hearing_detected") or remote_extra.get("remote_hearing_url"))
    if deadline_kind != "udienza" and not remote_hearing:
        if not proposal.get("force_agenda_without_time"):
            return ""
        explicit_time = _time_label_from_text(str(proposal.get("event_time") or ""))
        return _agenda_datetime_from_text(f"{target_date[:10]}T{explicit_time}") if explicit_time else ""
    fallback_day = _date_from_iso_or_it(target_date) or _date_from_iso_or_it(str(proposal.get("due_date") or ""))
    profile = report.get("procedural_profile") if isinstance(report.get("procedural_profile"), dict) else {}
    detected = proposal.get("detected_procedural_date") if isinstance(proposal.get("detected_procedural_date"), dict) else {}
    for value in (
        proposal.get("source_event_at"),
        f"{proposal.get('due_date') or target_date} {proposal.get('event_time') or ''}",
        profile.get("udienza_data_ora"),
        remote_extra.get("remote_hearing_time"),
        detected.get("context"),
        target_date,
    ):
        parsed = _agenda_datetime_from_text(str(value or ""), fallback_date=fallback_day)
        if parsed:
            return parsed
    return ""


def _agenda_title_for_pec_deadline(title: str) -> str:
    clean = clean_text(title, 140).strip(" -:")
    clean = re.sub(r"^\s*Presidio\s+PEC\s*-\s*", "", clean, flags=re.I).strip(" -:")
    clean = re.sub(r"^\s*Presidio\s+anomalie\s+PEC\s*:?\s*", "", clean, flags=re.I).strip(" -:")
    return clean_text(clean or title or "Udienza da PEC", 120)


def _deadline_updates_for_existing(existing: Any, proposal: dict[str, Any], *, title: str, actor: str = "") -> dict[str, Any]:
    updates: dict[str, Any] = {}
    current_title = clean_text(getattr(existing, "titolo", "") or "", 160)
    generated_from_pec = "PEC_AUDIT:" in str(getattr(existing, "note", "") or "")
    if title and current_title != title and not titolo_scelto_da_avvocato(existing) and (
        generated_from_pec
        or current_title.startswith(("Udienza da PEC", "Termine da PEC", "Valuta termini da notifica PEC", "Data processuale"))
    ):
        updates["titolo"] = title
    if clean_text(proposal.get("reason")):
        current_desc = clean_text(getattr(existing, "descrizione", "") or "", 260)
        desired_desc = clean_text(proposal.get("reason"), 260)
        if current_desc != desired_desc:
            updates["descrizione"] = desired_desc
    tipo_value = str(getattr(getattr(existing, "tipo", ""), "value", getattr(existing, "tipo", "")) or "").upper()
    if proposal.get("note_127_ter"):
        # Voce nata «UDIENZA» da una comunicazione di termine per note (art. 127-ter c.p.c.): si corregge.
        if tipo_value != "TERMINE_PERENTORIO":
            updates["tipo"] = "TERMINE_PERENTORIO"
    elif str(proposal.get("deadline_kind") or "") == "udienza":
        if tipo_value != "UDIENZA":
            updates["tipo"] = "UDIENZA"
    desired_actor = _deadline_responsible_actor(actor)
    current_actor = clean_text(getattr(existing, "id_utente_responsabile", "") or "", 80)
    if current_actor and not _deadline_responsible_actor(current_actor):
        updates["id_utente_responsabile"] = desired_actor
    if desired_actor and current_actor != desired_actor:
        updates["id_utente_responsabile"] = desired_actor
    if clean_text(proposal.get("source_event_type")) and clean_text(getattr(existing, "source_event_type", "") or "") != clean_text(proposal.get("source_event_type")):
        updates["source_event_type"] = clean_text(proposal.get("source_event_type"))
    if clean_text(proposal.get("source_event_at")) and clean_text(getattr(existing, "source_event_at", "") or "") != clean_text(proposal.get("source_event_at")):
        updates["source_event_at"] = clean_text(proposal.get("source_event_at"))
    return updates


def _operational_presidio_fold(value: Any) -> str:
    return _normalise_lookup(value).replace("-", " ")


def _operational_presidio_family(*texts: Any) -> str:
    folded = _operational_presidio_fold(" ".join(str(item or "") for item in texts))
    compact = folded.replace(" ", "")
    if "opposizion" in folded and ("127ter" in compact or "trattazione scritta" in folded):
        return "opposizione_127_ter"
    if "note" in folded and ("127ter" in compact or "sostituzione" in folded or "trattazione scritta" in folded):
        return "note_scritte_127_ter"
    if "decreto" in folded and "127ter" in compact and "trattazione scritta" in folded:
        return "trattazione_scritta_127_ter"
    return activity_family(*texts)


def _operational_presidio_time_key(*values: Any) -> str:
    for value in values:
        parsed = _time_label_from_text(str(value or ""))
        if parsed:
            return parsed
    return ""


def _operational_presidio_kind_from_item(item: Any, *, fallback: str = "") -> str:
    raw_type = getattr(getattr(item, "tipo", ""), "value", getattr(item, "tipo", ""))
    title_text = _operational_presidio_fold(
        " ".join(
            str(value or "")
            for value in (
                raw_type,
                getattr(item, "titolo", ""),
                getattr(item, "source_event_type", ""),
            )
        )
    )
    if (
        str(raw_type).upper() == "UDIENZA"
        or "udienza" in title_text
        or bool(getattr(item, "remote_hearing_detected", False))
        or bool(clean_text(getattr(item, "remote_hearing_url", "") or "", 300))
    ):
        return "udienza"
    return clean_text(fallback or "termine", 40)


def _operational_presidio_kind_from_proposal(proposal: dict[str, Any], title: str, remote_extra: dict[str, Any] | None = None) -> str:
    remote_extra = remote_extra or {}
    if (
        str(proposal.get("deadline_kind") or "") == "udienza"
        or remote_extra.get("remote_hearing_detected")
        or remote_extra.get("remote_hearing_url")
        or "udienza" in _operational_presidio_fold(title)
    ):
        return "udienza"
    return "termine"


def _operational_presidio_is_automatic_deadline(item: Any) -> bool:
    note = str(getattr(item, "note", "") or "")
    source_event_type = clean_text(getattr(item, "source_event_type", "") or "", 120)
    if "PEC_RICEZIONE:" in note or "IUSENTRA_LEGAL_NOTIFICATION:" in note:
        return False
    if source_event_type in {DOCUMENT_PRESIDIO_EVENT_TYPE, "legal_notification_presidio"}:
        return source_event_type == DOCUMENT_PRESIDIO_EVENT_TYPE
    if "PEC_AUDIT:" not in note:
        return False
    return True


def _operational_presidio_status(item: Any) -> str:
    raw_status = getattr(item, "stato", "")
    return clean_text(getattr(raw_status, "value", raw_status) or "", 40).upper()


def _operational_presidio_deadline_key(
    *,
    fascicolo_id: str,
    target_date: str,
    kind: str,
    title: str,
    description: str = "",
    note: str = "",
    source_event_type: str = "",
    time_key: str = "",
) -> str:
    case_key = clean_text(fascicolo_id or "", 120)
    date_key = clean_text(target_date or "", 30)[:10]
    if not case_key or not date_key:
        return ""
    family = _operational_presidio_family(title, description, note, source_event_type)
    if not family or family == "generico":
        return ""
    effective_kind = "udienza" if kind == "udienza" else "termine"
    clock = clean_text(time_key or "", 20) if effective_kind == "udienza" else ""
    return "|".join((case_key, date_key, effective_kind, clock, family))


def _operational_presidio_key_for_existing_deadline(item: Any) -> str:
    if not _operational_presidio_is_automatic_deadline(item):
        return ""
    if _operational_presidio_status(item) in {"ANNULLATO", "COMPLETATO"}:
        return ""
    kind = _operational_presidio_kind_from_item(item)
    return _operational_presidio_deadline_key(
        fascicolo_id=clean_text(getattr(item, "id_fascicolo", "") or "", 120),
        target_date=clean_text(getattr(item, "operational_due_at", "") or getattr(item, "data_scadenza", "") or "", 30),
        kind=kind,
        title=clean_text(getattr(item, "titolo", "") or "", 200),
        description=clean_text(getattr(item, "descrizione", "") or "", 2000),
        note=clean_text(getattr(item, "note", "") or "", 4000),
        source_event_type=clean_text(getattr(item, "source_event_type", "") or "", 120),
        time_key=_operational_presidio_time_key(
            getattr(item, "remote_hearing_time", ""),
            getattr(item, "hearing_time", ""),
            getattr(item, "operational_due_at", ""),
            getattr(item, "source_event_at", ""),
        ),
    )


def _operational_presidio_key_for_proposal(
    *,
    fascicolo_id: str,
    target_date: str,
    title: str,
    proposal: dict[str, Any],
    report: dict[str, Any],
    remote_extra: dict[str, Any] | None = None,
) -> str:
    remote_extra = remote_extra or {}
    kind = _operational_presidio_kind_from_proposal(proposal, title, remote_extra)
    return _operational_presidio_deadline_key(
        fascicolo_id=fascicolo_id,
        target_date=target_date,
        kind=kind,
        title=title,
        description=clean_text(proposal.get("reason") or "", 2000),
        note=clean_text((report or {}).get("event_type") or "", 120),
        source_event_type=clean_text(proposal.get("source_event_type") or (report or {}).get("event_type") or "", 120),
        time_key=_operational_presidio_time_key(
            proposal.get("event_time"),
            proposal.get("source_event_at"),
            target_date,
        ),
    )


def _notifica_documento_aggiunto(fascicolo_id: str, documento: Any) -> None:
    """Nuovo documento nel fascicolo: inventario delle letture e lettura in sfondo (se c'è l'app)."""
    try:
        from flask import has_app_context

        if not has_app_context():
            return
        from web.services.registro_letture_runtime import documento_aggiornato

        documento_aggiornato(fascicolo_id, documento)
    except Exception as exc:  # l'evento non blocca l'archiviazione, ma non si perde in silenzio
        _registra_evento_letture_fallito("documento_aggiornato", fascicolo_id, exc)


def _notifica_pec_collegata(fascicolo_id: str) -> None:
    try:
        from flask import has_app_context

        if not has_app_context():
            return
        from web.services.registro_letture_runtime import pec_collegata

        pec_collegata(fascicolo_id)
    except Exception as exc:  # l'evento non blocca il collegamento, ma non si perde in silenzio
        _registra_evento_letture_fallito("pec_collegata", fascicolo_id, exc)


#: ultimi eventi del registro delle letture non riusciti (evento, fascicolo, errore), per diagnosi e controlli
EVENTI_LETTURE_FALLITI: list[dict[str, str]] = []


def _registra_evento_letture_fallito(evento: str, fascicolo_id: str, exc: Exception) -> None:
    """Registro delle letture non allineato: si scrive nel log e si conserva per la diagnosi.

    Senza l'evento l'inventario del fascicolo non sa del documento o della PEC nuovi (CLAUDE.md, «Registro
    delle letture»): l'avviso dice quale evento è mancato e per quale fascicolo, così il giro della lettura
    automatica o un controllo possono rimediare.
    """
    logging.getLogger(__name__).warning(
        "Registro delle letture: evento %s non registrato per il fascicolo %s: %s", evento, fascicolo_id, exc,
        exc_info=True,
    )
    EVENTI_LETTURE_FALLITI.append({
        "evento": evento, "fascicolo_id": clean_text(fascicolo_id, 80), "errore": clean_text(exc, 240),
        "quando": datetime.now(ROME_TZ).isoformat(timespec="seconds"),
    })
    del EVENTI_LETTURE_FALLITI[:-50]


def fonte_incerta(parsed: dict[str, Any]) -> bool:
    """La PEC non viene da un ufficio: le date del testo sono proposte, non azioni.

    Vale solo per le PEC lette con la regola del mittente (chiave `fonte_certa`
    nel profilo); le PEC lette prima conservano il comportamento di allora.
    """
    profile = parsed.get("procedural_profile") if isinstance(parsed.get("procedural_profile"), dict) else {}
    return "fonte_certa" in profile and not profile.get("fonte_certa")


def build_deadline_proposal(
    parsed: dict[str, Any],
    *,
    event_type: str,
    issues: list[dict[str, Any]],
    deposit_lifecycle: dict[str, Any],
) -> dict[str, Any]:
    """Produce una scadenza operativa automatica, distinta dal calcolo legale conclusivo.

    Un'udienza o un termine letti nel testo diventano da soli una voce di
    agenda e scadenziario solo se la PEC viene da un ufficio (cancelleria,
    Giustizia amministrativa o tributaria). Da qualunque altro mittente — un
    collega, un privato, un indirizzo che imita una cancelleria — le stesse date
    restano proposte in bozza da confermare: un testo che chiunque può scrivere
    non decide l'agenda dello studio (le rassegne del 25-26/09/2026, prova sulle
    PEC ostili). Il termine legale calcolato dalla norma e dalla data di
    consegna certificata resta invariato.
    """
    if not fonte_incerta(parsed):
        return _build_deadline_proposal_core(parsed, event_type=event_type, issues=issues, deposit_lifecycle=deposit_lifecycle)
    senza_date = dict(parsed)
    senza_date["procedural_dates"] = []
    profilo = dict(parsed.get("procedural_profile") or {})
    date_lette = sorted({
        str(item.get("date") or "")[:10]
        for item in list(parsed.get("procedural_dates") or [])
        if isinstance(item, dict) and str(item.get("date") or "")[:10]
    } | ({_date_from_iso_or_it(clean_text(profilo.get("udienza_data_ora") or "", 120)).isoformat()} if _date_from_iso_or_it(clean_text(profilo.get("udienza_data_ora") or "", 120)) else set()))
    profilo["udienza_data_ora"] = ""
    senza_date["procedural_profile"] = profilo
    proposal = _build_deadline_proposal_core(senza_date, event_type=event_type, issues=issues, deposit_lifecycle=deposit_lifecycle)
    proposal = dict(proposal)
    proposal["fonte_non_certa"] = True
    proposal["date_da_confermare"] = date_lette
    if date_lette:
        proposal["reason"] = clean_text(
            "\n".join(part for part in (
                str(proposal.get("reason") or ""),
                "Il mittente non è un ufficio giudiziario: le date lette nel messaggio restano proposte in bozza da confermare.",
            ) if part),
            1600,
        )
    return proposal


def _note_127_ter_proposal(
    parsed: dict[str, Any],
    candidate: dict[str, Any],
    *,
    due_date: str,
    event_type: str,
    reason: str,
    source_date_iso: str,
    hearing_day: str = "",
) -> dict[str, Any]:
    """Il termine perentorio per le note in sostituzione dell'udienza (art. 127-ter c.p.c.).

    Voce di scadenziario, non udienza: perentoria, con il codice ``NOTE_127_TER`` e scadenza a fine
    giornata (art. 196-sexies disp. att. c.p.c.); l'ora del registro è lo slot dell'udienza sostituita.
    """
    profile = parsed.get("procedural_profile") if isinstance(parsed.get("procedural_profile"), dict) else {}
    rg = clean_text(profile.get("numero_rg") or "", 40)
    title = clean_text(
        " - ".join(part for part in (TITOLO_NOTE_127_TER, _date_label_it(due_date), f"RG {rg}" if rg else "") if part),
        150,
    )
    norma = (
        "Termine perentorio per il deposito delle note scritte assegnato dal giudice in sostituzione "
        "dell'udienza (art. 127-ter, comma 1, c.p.c.): il giorno di scadenza vale come data di udienza; "
        "deposito telematico entro la fine del giorno (art. 196-sexies disp. att. c.p.c.)."
    )
    return {
        "status": "ready",
        "auto_create": True,
        "title": title,
        "due_date": due_date,
        "source_event_at": source_date_iso or due_date,
        "source_event_type": event_type,
        "priority": "alta",
        "legal_deadline": False,
        "deadline_kind": "termine",
        "note_127_ter": True,
        "perentorio": True,
        "deadline_profile_code": CODICE_NOTE_127_TER,
        # l'udienza sostituita dalle note (data del registro), che si chiude nello scadenziario
        "udienza_sostituita": hearing_day or due_date,
        "calendar_scope": "scadenziario",
        "event_time": "",
        "reason": clean_text("\n".join(part for part in (reason, norma) if part), 1600),
        "detected_procedural_date": candidate,
    }


def _build_deadline_proposal_core(
    parsed: dict[str, Any],
    *,
    event_type: str,
    issues: list[dict[str, Any]],
    deposit_lifecycle: dict[str, Any],
) -> dict[str, Any]:
    source_date_iso = _field_date_value(parsed, "data_consegna", "data_invio")
    source_date = _date_only(source_date_iso)
    subject = clean_text(((parsed.get("headers") or {}).get("subject") or "PEC"), 90)
    procedural_dates = [item for item in list(parsed.get("procedural_dates") or []) if isinstance(item, dict)]
    today = datetime.now(ROME_TZ).date()
    future_dates: list[dict[str, Any]] = []
    for item in procedural_dates:
        try:
            item_day = date.fromisoformat(str(item.get("date") or ""))
        except ValueError:
            continue
        kind = _procedural_date_kind(item)
        if item_day >= today and kind:
            enriched = dict(item)
            enriched["deadline_kind"] = kind
            future_dates.append(enriched)
    profile_for_hearing = parsed.get("procedural_profile") if isinstance(parsed.get("procedural_profile"), dict) else {}
    profile_hearing_text = clean_text(profile_for_hearing.get("udienza_data_ora") or "", 120)
    profile_hearing_day = _date_from_iso_or_it(profile_hearing_text)
    # «FISSATO TERMINE PER NOTE IN SOST. UDIENZA il …»: la data del registro è il termine perentorio
    # per le note (art. 127-ter, comma 1, c.p.c.), non un'udienza da presenziare.
    note_127_ter_day = (
        profile_hearing_day
        if event_type != "pct_deposito" and profile_hearing_day and evento_note_127_ter(profile_for_hearing)
        else None
    )
    if note_127_ter_day is not None:
        for item in future_dates:
            if str(item.get("date") or "") == note_127_ter_day.isoformat():
                item["deadline_kind"] = "termine"
    profile_kind = "termine" if note_127_ter_day is not None else "udienza"
    if event_type != "pct_deposito" and profile_hearing_day and profile_hearing_day >= today:
        hearing_key = profile_hearing_day.isoformat()
        if not any(str(item.get("date") or "") == hearing_key and str(item.get("deadline_kind") or "") == profile_kind for item in future_dates):
            future_dates.append(
                {
                    "date": hearing_key,
                    "raw_date": profile_hearing_text,
                    "label": TITOLO_NOTE_127_TER if note_127_ter_day is not None else "Udienza",
                    "source": "Comunicazione.xml: profilo processuale",
                    "context": "\n".join(
                        part
                        for part in (
                            profile_for_hearing.get("messaggio_operativo"),
                            profile_for_hearing.get("descrizione_evento"),
                            profile_for_hearing.get("oggetto_evento"),
                        )
                        if str(part or "").strip()
                    ),
                    "confidence": 0.9,
                    "deadline_kind": profile_kind,
                }
            )
    if future_dates:
        candidate = sorted(
            future_dates,
            key=lambda item: (
                0 if str(item.get("deadline_kind") or "") == "udienza" else 1,
                str(item.get("date") or ""),
                -float(item.get("confidence") or 0.0),
            ),
        )[0]
        label = clean_text(candidate.get("label") or "Data processuale", 80)
        source = clean_text(candidate.get("source") or "allegato PEC", 160)
        deadline_kind = str(candidate.get("deadline_kind") or "")
        title = _deadline_title_for_procedural_date(parsed, candidate, kind=deadline_kind, subject=subject)
        description = _deadline_description_for_procedural_date(candidate, kind=deadline_kind, source=source)
        profile = parsed.get("procedural_profile") if isinstance(parsed.get("procedural_profile"), dict) else {}
        operational_message = _procedural_operational_message(profile)
        reason = "\n".join(part for part in (operational_message, description) if str(part or "").strip())
        hearing_time = _hearing_time_for_procedural_date(parsed, candidate) if deadline_kind == "udienza" else ""
        due_date = str(candidate.get("date") or "")
        if note_127_ter_day is not None and deadline_kind == "termine":
            # Il termine perentorio scritto nell'annotazione («entro il termine perentorio del 16.12.2026»)
            # precede la data dell'udienza sostituita: vale il primo termine, non l'udienza cartolare.
            return _note_127_ter_proposal(
                parsed, candidate, due_date=due_date, event_type=event_type, reason=reason or description,
                source_date_iso=source_date_iso, hearing_day=note_127_ter_day.isoformat(),
            )
        return {
            "status": "ready",
            "auto_create": True,
            "title": title,
            "due_date": due_date,
            "source_event_at": f"{due_date}T{hearing_time}:00" if due_date and hearing_time else str(candidate.get("date") or source_date_iso),
            "source_event_type": event_type,
            "priority": "alta" if deadline_kind == "udienza" or "udienza" in label.lower() else "media",
            "legal_deadline": False,
            "deadline_kind": deadline_kind,
            "calendar_scope": "agenda_and_scadenziario" if deadline_kind == "udienza" and hearing_time else "scadenziario",
            "event_time": hearing_time,
            "reason": clean_text(reason or description, 1600),
            "detected_procedural_date": candidate,
        }
    notice_events = {
        "notifica_giudice_pace",
        "notifica_telematica",
        "notifica_l53",
        "notifica_unep",
        "pat_notifica_o_deposito",
        "ptt_notifica_o_deposito",
        "penale_snt",
        "penale_deposito_portale",
    }
    if event_type == "pct_deposito":
        return {
            "status": "not_needed",
            "auto_create": False,
            "title": "",
            "due_date": "",
            "source_event_at": source_date_iso,
            "source_event_type": event_type,
            "priority": "normale",
            "legal_deadline": False,
            "calendar_scope": "fascicolo_deposito",
            "reason": "Ricevute, accettazione, consegna ed esiti del deposito telematico restano nel fascicolo e nel pannello deposito: non alimentano agenda o scadenziario.",
        }
    critical = any(str(item.get("severity") or "") == "danger" for item in issues)
    if critical:
        return {
            "status": "ready",
            "auto_create": True,
            "title": f"Presidio urgente PEC: {subject}",
            "due_date": _operational_due_date(source_date, lead_days=0),
            "source_event_at": source_date_iso,
            "source_event_type": event_type,
            "priority": "alta",
            "legal_deadline": False,
            "calendar_scope": "scadenziario",
            "reason": "Esito PEC critico: il software registra un presidio operativo immediato nello scadenziario e segnala verifica dell'avvocato.",
        }
    if event_type in {"comunicazione", "comunicazione_cancelleria"}:
        profile = parsed.get("procedural_profile") if isinstance(parsed.get("procedural_profile"), dict) else {}
        operational_message = _procedural_operational_message(profile)
        return {
            "status": "review_required",
            "auto_create": False,
            "title": f"Valuta comunicazione di cancelleria PEC: {subject}",
            "due_date": "",
            "source_event_at": source_date_iso,
            "source_event_type": event_type,
            "priority": "media",
            "legal_deadline": False,
            "calendar_scope": "revisione_professionale",
            "reason": clean_text(
                "\n".join(
                    part
                    for part in (
                        operational_message,
                        "Comunicazione di cancelleria rilevata senza udienza o termine certo: resta nel presidio PEC/fascicolo e non crea voci generiche in agenda o scadenziario.",
                    )
                    if part
                ),
                1600,
            ),
        }
    if event_type in notice_events:
        profile = parsed.get("procedural_profile") if isinstance(parsed.get("procedural_profile"), dict) else {}
        operational_message = _procedural_operational_message(profile)
        return {
            "status": "review_required",
            "auto_create": False,
            "title": f"Valuta termini da notifica PEC: {subject}",
            "due_date": "",
            "source_event_at": source_date_iso,
            "source_event_type": event_type,
            "priority": "alta",
            "legal_deadline": False,
            "calendar_scope": "revisione_professionale",
            "reason": clean_text(
                "\n".join(
                    part
                    for part in (
                        operational_message,
                        "Notifica giudiziaria rilevata senza termine certo: il software registra l'evento PEC, ma non crea una scadenza finché non viene letto un termine o un'udienza concreta.",
                    )
                    if part
                ),
                1600,
            ),
        }
    if issues:
        return {
            "status": "review_required",
            "auto_create": False,
            "title": "",
            "due_date": "",
            "source_event_at": source_date_iso,
            "source_event_type": event_type,
            "priority": "media",
            "legal_deadline": False,
            "calendar_scope": "presidio_pec",
            "reason": "La PEC contiene avvisi non bloccanti ma non indica una data o un'attività giuridica certa da inserire nello scadenziario. Resta nel presidio PEC/fascicolo finché l'avvocato non conferma un'azione concreta.",
        }
    return {
        "status": "not_needed",
        "auto_create": False,
        "title": "",
        "due_date": "",
        "source_event_at": source_date_iso,
        "source_event_type": event_type,
        "priority": "normale",
        "legal_deadline": False,
        "calendar_scope": "nessuno",
        "reason": "Nessuna scadenza operativa automatica richiesta dalla matrice PEC.",
    }


def build_validation_report(parsed: dict[str, Any], attachments: list[dict[str, Any]]) -> dict[str, Any]:
    classes = [str(item.get("classification") or "") for item in attachments]
    event_type = event_type_from_parsed(parsed, classes)
    if event_type == "ricevuta_sdi":
        from pct.fatturazione_sdi_receipts import build_sdi_validation_report as _build_sdi_validation_report
        return _build_sdi_validation_report(parsed, attachments)
    present = {item for item in classes if item}
    required_by_event = {
        "deposito": ["atto", "procura", "ricevute"],
        "pct_deposito": ["atto", "procura", "ricevute"],
        "notifica": ["atto", "ricevute"],
        "notifica_telematica": ["atto", "ricevute"],
        "notifica_giudice_pace": ["atto", "ricevute"],
        "notifica_l53": ["atto", "ricevute"],
        "notifica_unep": ["atto", "ricevute"],
        "pat_notifica_o_deposito": ["atto", "ricevute"],
        "ptt_notifica_o_deposito": ["atto", "ricevute"],
        "penale_snt": ["atto", "ricevute"],
        "penale_deposito_portale": ["atto"],
        "domicilio_digitale": [],
        "ricevuta_pec": ["ricevute"],
        "ricevuta": ["ricevute"],
        "comunicazione": [],
        "comunicazione_cancelleria": [],
        "messaggio": [],
    }
    required = required_by_event.get(event_type, [])
    issues: list[dict[str, Any]] = []
    deposit_lifecycle = build_pct_deposit_lifecycle(parsed, attachments, event_type)
    for class_name in required:
        if class_name not in present and not (class_name == "ricevute" and "daticert" in present):
            issues.append(
                {
                    "code": f"missing_{class_name}",
                    "severity": "warning",
                    "blocking": False,
                    "title": f"Allegato {class_name} non confermato",
                    "detail": "Il controllo automatico segnala l'assenza o la bassa confidenza della classe richiesta.",
                }
            )
    if deposit_lifecycle:
        stage = deposit_lifecycle.get("current_stage") if isinstance(deposit_lifecycle.get("current_stage"), dict) else {}
        stage_status = str(stage.get("status") or "")
        if stage_status == "danger":
            issues.append(
                {
                    "code": "pct_deposit_critical_outcome",
                    "severity": "danger",
                    "blocking": False,
                    "title": "Deposito con esito critico",
                    "detail": deposit_lifecycle.get("communication") or "Rifiuto o errore critico da comunicare subito.",
                }
            )
        elif str(stage.get("id") or "") != "accettazione_deposito":
            next_labels = ", ".join(str(item.get("label") or "") for item in list(deposit_lifecycle.get("expected_next") or []))
            issues.append(
                {
                    "code": "pct_deposit_followup_expected",
                    "severity": "warning",
                    "blocking": False,
                    "title": "Deposito da presidiare",
                    "detail": f"Fase riconosciuta: {stage.get('label') or 'non certa'}. Attendere o cercare: {next_labels or 'PEC finale di accettazione/rifiuto deposito'}.",
                }
            )
    semantic_context = parsed.get("semantic_context") if isinstance(parsed.get("semantic_context"), dict) else {}
    legal_workflow = parsed.get("legal_workflow") if isinstance(parsed.get("legal_workflow"), dict) else {}
    if legal_workflow:
        action = str(legal_workflow.get("azione_proposta") or "")
        priority = str(legal_workflow.get("priority") or "media")
        if action:
            issues.append(
                {
                    "code": f"legal_workflow_{legal_workflow.get('event_type') or 'evento'}",
                    "severity": "danger" if priority == "rossa" else "warning" if priority == "alta" else "info",
                    "blocking": False,
                    "title": str(legal_workflow.get("event_label") or "Evento PEC"),
                    "detail": action,
                }
            )
        if legal_workflow.get("event_type") == "ricevuta_accettazione_pec":
            issues.append(
                {
                    "code": "pec_acceptance_does_not_close_deposit",
                    "severity": "warning",
                    "blocking": False,
                    "title": "Ricevuta PEC non conclusiva",
                    "detail": "La sola accettazione PEC non chiude il deposito se mancano consegna ed esito cancelleria.",
                }
            )
    notice_events = {
        "notifica_giudice_pace",
        "notifica_telematica",
        "notifica_l53",
        "notifica_unep",
        "pat_notifica_o_deposito",
        "ptt_notifica_o_deposito",
        "penale_snt",
        "penale_deposito_portale",
    }
    if event_type in notice_events:
        office = str(semantic_context.get("office_hint") or "ufficio giudiziario")
        issues.append(
            {
                "code": "legal_notice_review_required",
                "severity": "warning",
                "blocking": False,
                "title": "Possibile notifica giudiziaria",
                "detail": f"Il testo richiama {office} e richiede presidio su atto, ricevute, termini e fascicolo.",
            }
        )
        protocol_value = str((((parsed.get("fields") or {}).get("protocollo") or {}).get("value") or ""))
        if not protocol_value:
            issues.append(
                {
                    "code": "legal_notice_rg_missing",
                    "severity": "info",
                    "blocking": False,
                    "title": "RG o protocollo non riconosciuto",
                    "detail": "L'agente deve proporre candidati fascicolo ma lasciare il collegamento da confermare.",
                }
            )
    if event_type == "notifica_l53" and "ricevute" not in present and "daticert" not in present:
        issues.append(
            {
                "code": "l53_receipt_proof_missing",
                "severity": "warning",
                "blocking": False,
                "title": "Prova PEC della notifica da completare",
                "detail": "Per una notifica in proprio vanno verificate ricevute e allegati effettivamente notificati.",
            }
        )
    if event_type == "penale_snt":
        issues.append(
            {
                "code": "penal_recipient_scope_review",
                "severity": "info",
                "blocking": False,
                "title": "Destinatario penale da controllare",
                "detail": "Nel penale l'agente deve verificare ruolo del destinatario e atto notificato prima di proporre termini.",
            }
        )
        delivery_date = str((((parsed.get("fields") or {}).get("data_consegna") or {}).get("value") or ""))
        if not delivery_date:
            issues.append(
                {
                    "code": "legal_notice_delivery_date_missing",
                    "severity": "warning",
                    "blocking": False,
                    "title": "Data di consegna da verificare",
                    "detail": "Per eventuali termini serve controllare ricevuta e metadati PEC; il software registra solo un presidio operativo automatico.",
                }
            )
    for item in attachments:
        if item.get("classification") == "da confermare":
            issues.append(
                {
                    "code": "attachment_to_confirm",
                    "severity": "info",
                    "blocking": False,
                    "title": "Allegato da confermare",
                    "detail": f"{item.get('filename')}: classificazione sotto soglia.",
                }
            )
        if item.get("signature_status") in {"non_valida", "errore", "scaduta"}:
            issues.append(
                {
                    "code": "signature_attention",
                    "severity": "warning",
                    "blocking": False,
                    "title": "Firma da verificare",
                    "detail": f"{item.get('filename')}: esito {item.get('signature_status')}.",
                }
            )
    procedural_profile = parsed.get("procedural_profile") if isinstance(parsed.get("procedural_profile"), dict) else {}
    if event_type == "pct_deposito":
        procedural_profile = {key: value for key, value in procedural_profile.items()
                              if key not in {"remote_hearing", "modalita_udienza", "udienza_data_ora"}}
    remote_hearing = {} if event_type == "pct_deposito" else build_remote_hearing_profile(parsed, attachments)
    if remote_hearing:
        procedural_profile = dict(procedural_profile)
        procedural_profile["remote_hearing"] = remote_hearing
        checklist = [str(item) for item in list(procedural_profile.get("checklist_avvocato") or []) if str(item or "").strip()]
        questions = [str(item) for item in list(procedural_profile.get("domande_lex") or []) if str(item or "").strip()]
        remote_checklist = [str(item) for item in list(remote_hearing.get("checklist") or []) if str(item or "").strip()]
        remote_questions = [str(item) for item in list(remote_hearing.get("questions") or []) if str(item or "").strip()]
        procedural_profile["checklist_avvocato"] = list(dict.fromkeys([*remote_checklist, *checklist]))
        procedural_profile["domande_lex"] = list(dict.fromkeys([*remote_questions, *questions]))
        if remote_hearing.get("detected") or remote_hearing.get("pdf_required"):
            sintesi = [str(item) for item in list(procedural_profile.get("sintesi_operativa") or []) if str(item or "").strip()]
            mode = str(remote_hearing.get("mode") or "da remoto")
            links = remote_hearing.get("links") if isinstance(remote_hearing.get("links"), list) else []
            times = remote_hearing.get("times") if isinstance(remote_hearing.get("times"), list) else []
            if links:
                first_link = links[0] if isinstance(links[0], dict) else {}
                sintesi.append(f"Udienza {mode}: link rilevato in {first_link.get('source') or 'allegato/testo PEC'}.")
            elif remote_hearing.get("pdf_required"):
                pending = ", ".join(str(item) for item in list(remote_hearing.get("pdf_pending") or remote_hearing.get("pdf_sources") or [])[:3])
                sintesi.append(f"Udienza {mode}: leggere il PDF per recuperare il link di collegamento{f' ({pending})' if pending else ''}.")
            if times:
                sintesi.append(f"Orario udienza/collegamento: {times[0]}.")
            procedural_profile["sintesi_operativa"] = list(dict.fromkeys(sintesi))
        if remote_hearing.get("pdf_required"):
            issues.append(
                {
                    "code": "remote_hearing_pdf_link_required",
                    "severity": "warning",
                    "blocking": False,
                    "title": "Link udienza da leggere nel PDF",
                    "detail": "La PEC richiama un'udienza da remoto/audiovisiva, ma il link non è ancora stato estratto: acquisire o leggere il PDF allegato prima di chiudere il presidio.",
                }
            )
        elif remote_hearing.get("detected") and not remote_hearing.get("links"):
            # Regola P0: udienza da remoto/mista rilevata ma nessun link (corpo, href,
            # PDF, ICS) e nessun PDF da leggere -> collegamento mancante senza traccia.
            issues.append(
                {
                    "code": "remote_hearing_link_missing",
                    "severity": "danger",
                    "blocking": False,
                    "priority": "P0",
                    "title": "Udienza da remoto senza link",
                    "detail": "La PEC indica un'udienza da remoto/audiovisiva ma non e' stato trovato alcun link (corpo, href, PDF o ICS): controllare gli allegati, il fascicolo telematico, il sito dell'ufficio o contattare la cancelleria.",
                }
            )
        elif remote_hearing.get("links"):
            first = remote_hearing["links"][0] if isinstance(remote_hearing["links"][0], dict) else {}
            issues.append(
                {
                    "code": "remote_hearing_link_detected",
                    "severity": "info",
                    "blocking": False,
                    "title": "Udienza da remoto riconosciuta",
                    "detail": f"Link o istruzioni di collegamento rilevati in {first.get('source') or 'testo PEC/allegato'}: verificare e riportare in agenda.",
                }
            )
    issues = _unique_issue_entries(issues)
    procedural_profile["messaggio_operativo"] = _procedural_operational_message(procedural_profile, remote_hearing)
    severity = "ok"
    if any(item["severity"] == "warning" for item in issues):
        severity = "warning"
    if any(item["severity"] == "danger" for item in issues):
        severity = "danger"
    deadline_proposal = build_deadline_proposal(
        parsed,
        event_type=event_type,
        issues=issues,
        deposit_lifecycle=deposit_lifecycle,
    )
    if remote_hearing:
        deadline_proposal = dict(deadline_proposal)
        deadline_proposal["remote_hearing"] = remote_hearing
    # Proponente-termini LEGALI (deterministico): aggancia il motore
    # `termini_processuali` alla PEC. Additivo e fail-closed: se la norma non è
    # riconosciuta o il dies a quo manca, non produce nulla e il presidio
    # operativo resta invariato. Mai fonte unica: `human_review_required=True`.
    try:
        _comm_iso = _field_date_value(parsed, "data_consegna", "data_invio")
        _hearing_raw = clean_text(procedural_profile.get("udienza_data_ora") or "", 80)
        _hearing_iso = parse_italian_date(_hearing_raw.split()[0]) if _hearing_raw else ""
        # Notifica L. 53 ricevuta dalla controparte: il termine decorre dal perfezionamento per il destinatario
        # (art. 147 c.p.c.) secondo l'atto notificato, non dalle regole delle comunicazioni di cancelleria.
        legal_deadline = proposta_notifica_ricevuta(
            parsed, attachment_names=[str(item.get("filename") or "") for item in attachments],
            consegna_iso=_comm_iso,
        ) or propose_from_parsed(
            parsed,
            event_type=event_type,
            comunicazione_date=_comm_iso,
            udienza_date=_hearing_iso,
            # La sentenza allegata alla comunicazione porta il timbro di pubblicazione (art. 133 c.p.c.).
            testo_documenti="\n".join(_attachment_ocr_text(item) for item in attachments if isinstance(item, dict)),
        )
        if isinstance(legal_deadline, dict):
            deadline_proposal = dict(deadline_proposal)
            deadline_proposal["legal_deadline_proposal"] = legal_deadline
    except Exception:
        pass
    lawyer_checklist = [str(item) for item in list(procedural_profile.get("checklist_avvocato") or []) if str(item or "").strip()]
    procedural_questions = [str(item) for item in list(procedural_profile.get("domande_lex") or []) if str(item or "").strip()]
    agent_questions = _unique_preserving_order(
        [
            *procedural_questions,
            *(semantic_context.get("agent_questions") or []),
            *(
                [
                    "Sono arrivate tutte le quattro PEC/esiti del deposito o manca ancora accettazione/rifiuto finale?",
                    "L'esito controlli automatici contiene warning, errore fatale o atto non conforme?",
                    "Posso comunicare deposito accettato oppure devo comunicare solo uno stato intermedio?",
                ]
                if deposit_lifecycle
                else []
            ),
        ]
    )
    recommended_actions = _unique_preserving_order(
        [
            *lawyer_checklist[:5],
            *(semantic_context.get("recommended_actions") or []),
            *([legal_workflow.get("azione_proposta")] if legal_workflow.get("azione_proposta") else []),
            *(
                [deadline_proposal.get("reason")]
                if deadline_proposal.get("auto_create") and deadline_proposal.get("reason")
                else []
            ),
            *(
                [
                    "Mostrare la fase attuale del deposito e le PEC ancora attese.",
                    "Preparare comunicazione all'avvocato con esito, anomalie e prossimi controlli.",
                    "Registrare automaticamente il follow-up se manca l'esito finale di accettazione o rifiuto deposito.",
                ]
                if deposit_lifecycle
                else []
            ),
        ]
    )
    return {
        "event_type": event_type,
        "required": required,
        "present": sorted(present),
        "issues": issues,
        "deposit_lifecycle": deposit_lifecycle,
        "deposit_correlation": deposit_lifecycle.get("correlation") if isinstance(deposit_lifecycle, dict) else {},
        "semantic_context": semantic_context,
        "legal_workflow": legal_workflow,
        "procedural_profile": procedural_profile,
        "remote_hearing": remote_hearing,
        "lawyer_checklist": lawyer_checklist,
        "normative_references": semantic_context.get("normative_references") or [],
        "agent_questions": agent_questions,
        "recommended_actions": recommended_actions,
        "deadline_proposal": deadline_proposal,
        "blocking": False,
        "severity": severity,
        "generated_at": iso_now(),
    }


# Stati di collegamento PEC→fascicolo che il linker automatico non deve sovrascrivere.
# «ruolo_cliente_ufficio_verificati»: ruolo con anno, nome e cognome del cliente e ufficio coincidenti con un
# solo fascicolo (pct/pec_collegamento_certo.py, regola dell'avvocato del 02/11/2026).
LINK_STATI_CERTIFICATI = frozenset({
    "ruolo_certificato_ufficio", "ricevuta_identificativi_verificati", "manuale", LINK_STATO_RUOLO_CLIENTE_UFFICIO,
    "notifica_l53_verificata",  # pct/notifiche_l53_collegamento: .eml/Notifica_ID/stesso invio/relata (decisione 03/11/2026)
})


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any]:
    return dict(row) if row is not None else {}


def _json_loads(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(str(value or "{}"))
    except Exception:
        return {}


def _local_acquire_item_from_row(row: sqlite3.Row) -> dict[str, Any]:
    payload = dict(row)
    payload["detail"] = _json_loads(payload.pop("detail_json", "{}"))
    return payload


def _lookup_text(obj: Any, *names: str) -> str:
    for name in names:
        value = obj.get(name, "") if isinstance(obj, dict) else getattr(obj, name, "")
        if value is None:
            continue
        if hasattr(value, "value"):
            value = value.value
        text = clean_text(value)
        if text:
            return text
    return ""


def _normalise_lookup(value: Any) -> str:
    text = clean_text(value).lower()
    text = re.sub(r"[\W_]+", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def _lookup_tokens(value: Any) -> tuple[str, ...]:
    normalised = _normalise_lookup(value)
    return tuple(part for part in normalised.split() if part)


def _lookup_name_score(query: Any, candidate: Any) -> float:
    """Confronta nomi cliente in modo indipendente dall'ordine dei token."""

    query_tokens = set(_lookup_tokens(query))
    candidate_tokens = set(_lookup_tokens(candidate))
    if not query_tokens or not candidate_tokens:
        return 0.0
    if query_tokens == candidate_tokens:
        return 1.0
    overlap = len(query_tokens & candidate_tokens)
    if not overlap:
        return 0.0
    score = overlap / max(len(query_tokens), len(candidate_tokens))
    if min(len(query_tokens), len(candidate_tokens)) >= 2 and (
        query_tokens.issubset(candidate_tokens) or candidate_tokens.issubset(query_tokens)
    ):
        score = max(score, 0.86)
    return score


def _client_lookup_variants(cliente: Any) -> list[str]:
    nome = _lookup_text(cliente, "nome")
    cognome = _lookup_text(cliente, "cognome")
    variants = [
        _lookup_text(cliente, "id"),
        _lookup_text(cliente, "nome_completo", "ragione_sociale", "denominazione"),
        " ".join(part for part in (nome, cognome) if part),
        " ".join(part for part in (cognome, nome) if part),
    ]
    seen: set[str] = set()
    out: list[str] = []
    for value in variants:
        cleaned = clean_text(value)
        key = _normalise_lookup(cleaned)
        if cleaned and key not in seen:
            seen.add(key)
            out.append(cleaned)
    return out


_PCT_DEPOSIT_STATE_RANK = {
    "": 0,
    "PROVA_SENZA_INVIO": 1,
    "INVIATO": 2,
    "ACCETTATO_PEC": 3,
    "CONSEGNATO": 4,
    "WARN_CONTROLLI": 5,
    "CONTROLLI_SUPERATI": 6,
    "ERRORE_CONTROLLI": 7,
    "ACCETTATO_CANCELLERIA": 8,
    "RIFIUTATO_CANCELLERIA": 9,
    "ERRORE": 10,
}


def pct_deposit_clerk_accepted(stage_id: str, final_state: str) -> bool:
    """Riconosce l'esito positivo della cancelleria nel ciclo già accertato."""
    return stage_id in {"accettazione_deposito", "intervento_cancelleria"} and final_state in {
        "accepted", "accepted_manually",
    }


def _pct_deposit_state_from_lifecycle(lifecycle: dict[str, Any]) -> tuple[str, str]:
    stage = lifecycle.get("current_stage") if isinstance(lifecycle.get("current_stage"), dict) else {}
    stage_id = str(stage.get("id") or "")
    stage_status = str(stage.get("status") or "")
    if stage_id == "accettazione_pec":
        return "ACCETTATO_PEC", ""
    if stage_id == "consegna_pec":
        return "CONSEGNATO", ""
    if stage_id == "esito_controlli_deposito":
        receipt = lifecycle.get("receipt") if isinstance(lifecycle.get("receipt"), dict) else {}
        outcome_code = receipt.get("outcome_code")
        if outcome_code == 1:
            return "CONTROLLI_SUPERATI", "OK"
        if stage_status == "danger" or (isinstance(outcome_code, int) and outcome_code < 0):
            return "ERRORE_CONTROLLI", "ERROR"
        return "WARN_CONTROLLI", "WARN"
    if pct_deposit_clerk_accepted(stage_id, lifecycle.get("final_state") or ""):
        return "ACCETTATO_CANCELLERIA", "OK"
    if stage_id == "rifiuto_deposito":
        return "RIFIUTATO_CANCELLERIA", "ERROR"
    return "INVIATO", ""


def _merge_text_once(existing: str, incoming: str, *, separator: str = "\n\n--- Ricevuta PEC correlata ---\n") -> str:
    current = str(existing or "").strip()
    value = str(incoming or "").strip()
    if not value:
        return current
    if value in current:
        return current
    if not current:
        return value
    return f"{current}{separator}{value}"


def _append_note_once(note: str, lines: Iterable[str]) -> str:
    current = str(note or "").strip()
    parts = [current] if current else []
    haystack = f"\n{current}\n"
    for line in lines:
        clean = clean_text(line, 600)
        if not clean or f"\n{clean}\n" in haystack:
            continue
        parts.append(clean)
        haystack += f"{clean}\n"
    return "\n".join(parts).strip()


def _pct_display_token(value: Any, limit: int = 240) -> str:
    return clean_text(html.unescape(str(value or "")), limit).strip(" ;,")


def _pct_address_display(value: Any, limit: int = 240) -> str:
    if isinstance(value, list):
        for item in value:
            rendered = _pct_address_display(item, limit=limit)
            if rendered:
                return rendered
        return ""
    if isinstance(value, dict):
        name = _pct_display_token(value.get("name"), limit)
        email_value = _pct_display_token(value.get("email"), limit)
        if name and email_value and email_value not in name:
            return clean_text(f"{name} <{email_value}>", limit)
        return name or email_value
    return _pct_display_token(value, limit)


def _pct_split_numero_ruolo(value: Any) -> tuple[str, str]:
    text = _pct_display_token(value, 80)
    match = re.search(r"\b(\d{1,8})\s*/\s*(\d{4})\b", text)
    if not match:
        return "", ""
    return match.group(1), match.group(2)


def _pct_datetime_display(value: Any) -> str:
    raw = _pct_display_token(value, 80)
    if not raw:
        return ""
    parsed: datetime | None = None
    try:
        parsed = parsedate_to_datetime(raw)
    except Exception:
        parsed = None
    if parsed is None:
        for sample in (raw.replace("Z", "+00:00"), raw[:19], raw[:10]):
            try:
                parsed = datetime.fromisoformat(sample)
                break
            except ValueError:
                continue
    if parsed is None:
        return raw
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ROME_TZ)
    else:
        parsed = parsed.astimezone(ROME_TZ)
    return parsed.strftime("%d/%m/%Y %H:%M")


def _render_pct_deposit_receipt_text(parsed: dict[str, Any], lifecycle: dict[str, Any], attachments: list[dict[str, Any]]) -> str:
    headers = parsed.get("headers") if isinstance(parsed.get("headers"), dict) else {}
    fields = parsed.get("fields") if isinstance(parsed.get("fields"), dict) else {}
    body = parsed.get("body") if isinstance(parsed.get("body"), dict) else {}
    receipt = lifecycle.get("receipt") if isinstance(lifecycle.get("receipt"), dict) else {}
    correlation = lifecycle.get("correlation") if isinstance(lifecycle.get("correlation"), dict) else {}
    lines = []
    if headers.get("subject"):
        lines.append(f"Oggetto: {headers.get('subject')}")
    if headers.get("message_id"):
        lines.append(f"Message-ID: {_pct_display_token(headers.get('message_id'), 240)}")
    sender_field = fields.get("mittente") if isinstance(fields.get("mittente"), dict) else {}
    sender = _pct_address_display(sender_field.get("value") if isinstance(sender_field, dict) else "") or _pct_address_display(headers.get("from"))
    recipient = _pct_address_display(headers.get("to"))
    if sender:
        lines.append(f"Mittente PEC: {sender}")
    if recipient:
        lines.append(f"Destinatario PEC: {recipient}")
    if headers.get("date"):
        lines.append(f"Data PEC: {_pct_datetime_display(headers.get('date'))}")
    if receipt.get("occurred_at"):
        lines.append(f"Data esito: {_pct_datetime_display(receipt.get('occurred_at'))}")
    numero_ruolo = _pct_display_token(receipt.get("numero_ruolo") or correlation.get("rg"), 80)
    if numero_ruolo:
        lines.append(f"Numero ruolo: {numero_ruolo}")
    if correlation.get("idbusta"):
        lines.append(f"IDBUSTA: {correlation.get('idbusta')}")
    source_message_id = _pct_display_token(correlation.get("source_message_id"), 240)
    if source_message_id:
        lines.append(f"Message-ID deposito: {source_message_id}")
    pec_receipt = parsed.get("pec_receipt") or {}
    provider_message_id = _pct_display_token(pec_receipt.get("daticert_message_id"), 240)
    if provider_message_id:
        lines.append(f"Identificativo messaggio: {provider_message_id}")
    if receipt.get("outcome_code") is not None:
        lines.append(f"Codice esito: {receipt.get('outcome_code')}")
    if receipt.get("description"):
        lines.extend(["", str(receipt.get("description") or "").strip()])
    else:
        text = clean_text(body.get("text") or "", 4000)
        if text:
            lines.extend(["", text])
    names = [clean_text(item.get("filename") or "", 180) for item in attachments if clean_text(item.get("filename") or "", 180)]
    if names:
        lines.extend(["", "Allegati conservati: " + ", ".join(list(dict.fromkeys(names))[:12])])
    return "\n".join(str(line) for line in lines if str(line or "").strip()).strip()


def _procedural_operational_message(profile: dict[str, Any], remote_hearing: dict[str, Any] | None = None) -> str:
    parts: list[str] = []
    if profile.get("fase_pratica"):
        parts.append(str(profile["fase_pratica"]))
    if profile.get("ufficio"):
        parts.append(f"Ufficio: {profile['ufficio']}")
    if profile.get("giudice"):
        parts.append(f"Giudice: {profile['giudice']}")
    if profile.get("numero_rg"):
        parts.append(f"RG: {profile['numero_rg']}")
    if profile.get("cliente"):
        parts.append(f"Cliente: {profile['cliente']}")
    parti = profile.get("parti_processuali")
    if isinstance(parti, list):
        party = profile.get("parte_processuale") or next((str(item or "") for item in parti if str(item or "").strip()), "")
    else:
        party = profile.get("parte_processuale") or str(parti or "")
    if party:
        role = f" ({profile.get('ruolo_parte')})" if profile.get("ruolo_parte") else ""
        parts.append(f"Parte/soggetto: {party}{role}")
    event = profile.get("tipo_evento") or profile.get("oggetto_evento")
    if event:
        parts.append(f"Evento: {event}")
    if profile.get("udienza_data_ora"):
        parts.append(f"Udienza: {profile['udienza_data_ora']}")
    if profile.get("modalita_udienza"):
        parts.append(f"Modalità: {profile['modalita_udienza']}")
    remote = remote_hearing or profile.get("remote_hearing") if isinstance(profile.get("remote_hearing"), dict) else remote_hearing
    if isinstance(remote, dict) and remote.get("links"):
        first = remote["links"][0] if isinstance(remote["links"][0], dict) else {}
        parts.append(f"Collegamento remoto: {first.get('url') or first.get('text') or 'link rilevato'}")
    elif isinstance(remote, dict) and remote.get("pdf_required"):
        pending = ", ".join(str(item) for item in list(remote.get("pdf_pending") or remote.get("pdf_sources") or [])[:3])
        parts.append(f"Link udienza da verificare nel PDF/allegato{f': {pending}' if pending else ''}.")
    return "\n".join(clean_text(part, 400) for part in parts if str(part or "").strip())


def _fascicolo_rg_display(fascicolo: Any) -> str:
    numero_rg = clean_text(getattr(fascicolo, "numero_rg", "") or "", 40)
    anno_rg = clean_text(getattr(fascicolo, "anno_rg", "") or "", 10)
    if numero_rg and anno_rg and "/" not in numero_rg:
        return f"{numero_rg}/{anno_rg}"
    return numero_rg


def _fascicolo_parties_for_profile(fascicolo: Any) -> list[str]:
    values = [
        clean_text(getattr(fascicolo, "attore_principale", "") or "", 180),
        clean_text(getattr(fascicolo, "nome_cliente", "") or "", 180),
        clean_text(getattr(fascicolo, "controparte", "") or "", 180),
    ]
    return list(dict.fromkeys(value for value in values if value))


def _document_presidio_candidate_discriminator(candidate: dict[str, Any]) -> str:
    candidate = candidate if isinstance(candidate, dict) else {"value": str(candidate or "")}
    payload = canonical_json(
        {
            "kind": _procedural_date_kind(candidate),
            "date": clean_text(candidate.get("date") or "", 20),
            "time": clean_text(candidate.get("time") or "", 10).replace(".", ":"),
            "occurrence": max(0, int(candidate.get("_presidio_ordinal") or 0)),
        }
    )
    return hashlib.sha256(payload.encode("utf-8", errors="replace")).hexdigest()[:16]


def _hearing_proposal_discriminator(proposal: dict[str, Any], *, occurrence: int = 0) -> str:
    payload = canonical_json(
        {
            "date": clean_text(proposal.get("due_date") or "", 20),
            "time": clean_text(proposal.get("event_time") or "", 10).replace(".", ":"),
            "event": clean_text(proposal.get("source_event_type") or "fissazione_udienza", 80).casefold(),
            "source": clean_text(proposal.get("hearing_identity_source") or "", 240).casefold(),
            "occurrence": max(0, int(occurrence or 0)),
        }
    )
    return hashlib.sha256(payload.encode("utf-8", errors="replace")).hexdigest()[:16]


def _document_presidio_message_id(
    *,
    fascicolo_id: str,
    document_id: str,
    kind: str,
    date_value: str,
    discriminator: str = "",
) -> str:
    suffix = f":{discriminator}" if discriminator else ""
    raw = f"docpresidio:{fascicolo_id}:{document_id}:{kind}:{date_value}{suffix}"
    return re.sub(r"[^A-Za-z0-9_.:-]+", "_", raw)[:180]


def _document_presidio_checked_resource_id(*, fascicolo_id: str, document_id: str, sha256: str) -> str:
    fingerprint = sha256 or document_id
    raw = f"{fascicolo_id}|{document_id}|{fingerprint}".encode("utf-8", errors="replace")
    return f"docpresidio:{hashlib.sha256(raw).hexdigest()[:32]}"


def _document_presidio_fascicolo_fingerprint(fascicolo: Any) -> str:
    """Impronta dell'inventario documentale senza aprire i file del fascicolo."""

    documents: list[dict[str, Any]] = []
    for document in list(getattr(fascicolo, "documenti", []) or []):
        document_type = getattr(document, "tipo", "")
        document_type = getattr(document_type, "value", document_type)
        versions: list[dict[str, Any]] = []
        for version in list(getattr(document, "versioni", []) or []):
            if isinstance(version, dict):
                version_value = version
            else:
                version_value = {
                    "hash_sha256": getattr(version, "hash_sha256", ""),
                    "percorso": getattr(version, "percorso", ""),
                    "dimensione_bytes": getattr(version, "dimensione_bytes", 0),
                    "sostituito_il": getattr(version, "sostituito_il", ""),
                }
            versions.append(
                {
                    "hash_sha256": str(version_value.get("hash_sha256") or ""),
                    "percorso": str(version_value.get("percorso") or ""),
                    "dimensione_bytes": int(version_value.get("dimensione_bytes") or 0),
                    "sostituito_il": str(version_value.get("sostituito_il") or ""),
                }
            )
        documents.append(
            {
                "id": str(getattr(document, "id", "") or ""),
                "nome": str(getattr(document, "nome", "") or ""),
                "tipo": str(document_type or ""),
                "percorso": str(getattr(document, "percorso", "") or ""),
                "dimensione_bytes": int(getattr(document, "dimensione_bytes", 0) or 0),
                "hash_sha256": str(getattr(document, "hash_sha256", "") or ""),
                "hash_contenuto_sha256": str(getattr(document, "hash_contenuto_sha256", "") or ""),
                "data_caricamento": str(getattr(document, "data_caricamento", "") or ""),
                "data_documento": str(getattr(document, "data_documento", "") or ""),
                "versioni": sorted(
                    versions,
                    key=lambda item: (
                        item["sostituito_il"],
                        item["hash_sha256"],
                        item["percorso"],
                    ),
                ),
            }
        )
    documents.sort(key=lambda item: (item["id"], item["percorso"], item["nome"]))
    payload = {
        "fascicolo_id": str(getattr(fascicolo, "id", "") or ""),
        "documenti": documents,
    }
    serialized = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8", errors="strict")).hexdigest()


def _document_presidio_activity_label(candidate: dict[str, Any], *, kind: str) -> str:
    context = clean_text(candidate.get("context") or "", 520).lower()
    label = clean_text(candidate.get("label") or "", 120).lower()
    if kind == "udienza":
        if "127 ter" in context or "127-ter" in context:
            return "Trattazione scritta ex art. 127-ter c.p.c."
        if "discussione" in context:
            return "Udienza di discussione"
        if "camera di consiglio" in context:
            return "Camera di consiglio"
        return "Udienza"
    if (
        "note scritte" in context
        or "deposito delle note" in context
        or "deposito di note" in context
        or "deposito note" in context
        or "127 ter" in context
        or "127-ter" in context
    ):
        return "Deposito note scritte ex art. 127-ter c.p.c."
    if "memoria" in context or "memorie" in context:
        return "Deposito memoria"
    if "costituzione" in context or "costituir" in context:
        return "Costituzione in giudizio"
    if "notific" in context:
        return "Verifica o attività di notifica"
    if "deposito" in label or "deposit" in context:
        return "Deposito atto o documento"
    return "Attività processuale da presidiare"


_DOCUMENT_PRESIDIO_PARTY_DOCUMENT_MARKERS = (
    "ricorso",
    "atto di citazione",
    "comparsa",
    "memoria difensiva",
    "procura",
    "relata di notifica",
    "notificazione ai sensi",
    "deposito telematico",
)
_DOCUMENT_PRESIDIO_OFFICIAL_DOCUMENT_MARKERS = (
    "decreto",
    "ordinanza",
    "verbale",
    "provvedimento",
    "comunicazione di cancelleria",
    "avviso di cancelleria",
    "fissazione udienza",
)
_DOCUMENT_PRESIDIO_AUTHORITY_CONTEXT_RE = re.compile(
    r"\b(?:il giudice|la corte|il tribunale|la cancelleria)\b.{0,180}"
    r"\b(?:fissa|dispone|assegna|comunica|rinvia|differisce|ordina)\b",
    re.IGNORECASE | re.DOTALL,
)
_DOCUMENT_PRESIDIO_TERM_ACTION_RE = re.compile(
    r"\b(?:entro|termine\s+(?:per|di)|assegna(?:to|re)?\s+termine|"
    r"deposit(?:are|o)|note\s+scritte|memori(?:a|e)|costituirsi|"
    r"impugnare|opposizione)\b",
    re.IGNORECASE,
)
_DOCUMENT_PRESIDIO_DESCRIPTIVE_PERIOD_RE = re.compile(
    r"\b(?:contratto|rapporto(?:\s+di\s+lavoro)?|servizio|incarico)\b"
    r".{0,160}\b(?:dal|da)\s*\d{1,2}[./-]\d{1,2}[./-]\d{2,4}"
    r"\s*(?:al|a)\s*\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b",
    re.IGNORECASE | re.DOTALL,
)
_DOCUMENT_PRESIDIO_DECISORY_CONTEXT_RE = re.compile(
    r"\b(?:definitivamente\s+decidendo|p\.?\s*q\.?\s*m\.?|"
    r"decide\s+la\s+causa\s+con\s+sentenza|sentenza\s+a\s+verbale|"
    r"sentenza\s+resa\s+ex\s+art\.?\s*429)\b",
    re.IGNORECASE,
)


def _document_presidio_candidate_is_actionable(
    candidate: dict[str, Any],
    *,
    kind: str,
    document_name: str,
    document_text: str = "",
) -> tuple[bool, str]:
    """Ammette soltanto ordini processuali leggibili in fonti dell'ufficio.

    Un atto di parte puo' contenere date, riferimenti a notifiche gia' eseguite
    o periodi contrattuali: nessuno di tali dati crea da solo un adempimento.
    La funzione e' intenzionalmente conservativa, per evitare falsi positivi
    nel calendario e nello scadenziario.
    """

    source = clean_text(
        " ".join(
            part
            for part in (
                document_name,
                str(candidate.get("source") or ""),
                str(candidate.get("label") or ""),
            )
            if part
        ),
        520,
    ).casefold()
    context = clean_text(candidate.get("context") or "", 1600)
    document_context = clean_text(document_text, 12000)
    party_source = any(marker in source for marker in _DOCUMENT_PRESIDIO_PARTY_DOCUMENT_MARKERS)
    official_source = any(marker in source for marker in _DOCUMENT_PRESIDIO_OFFICIAL_DOCUMENT_MARKERS)
    authority_context = bool(_DOCUMENT_PRESIDIO_AUTHORITY_CONTEXT_RE.search(context))
    # Alcune buste contengono un unico PDF composto, per esempio "Ricorso e
    # decreto di fissazione udienza". Il nome resta misto, ma il segmento locale
    # con l'ordine espresso del giudice è una fonte ufficiale azionabile. Un
    # ricorso puro, anche se cita genericamente un decreto, resta invece escluso.
    combined_official_segment = party_source and official_source and authority_context
    if party_source and not combined_official_segment:
        return False, "atto_di_parte_non_genera_adempimento_automatico"
    if _DOCUMENT_PRESIDIO_DESCRIPTIVE_PERIOD_RE.search(context):
        return False, "periodo_descrittivo_o_contrattuale_non_e_termino_processuale"

    if not official_source and not authority_context:
        return False, "fonte_non_qualificata_come_provvedimento_o_comunicazione_ufficio"
    # Un provvedimento decisorio può riportare la precedente trattazione scritta
    # o la fissazione dell'udienza. Quelle date non restano un'attività da svolgere
    # dopo la decisione. Rimane invece ammessa una nuova udienza ordinata in modo
    # esplicito nel contesto locale della singola data.
    if _DOCUMENT_PRESIDIO_DECISORY_CONTEXT_RE.search(document_context):
        local_new_hearing_order = bool(
            authority_context
            and re.search(r"\b(?:fissa|rinvia|differisce|convoca)\b", context, re.IGNORECASE)
        )
        if kind == "termine" or not local_new_hearing_order:
            return False, "provvedimento_decisorio_prevale_su_termine_o_udienza_pregressa"
    if kind == "termine" and not _DOCUMENT_PRESIDIO_TERM_ACTION_RE.search(context):
        return False, "data_senza_ordine_processuale_esplicito"
    return True, ""


def _document_presidio_context_snippet(candidate: dict[str, Any]) -> str:
    context = clean_text(candidate.get("context") or "", 620)
    if not context:
        return ""
    context = re.sub(r"\b(?:https?://|www\.)\S+", "[link indicato nel campo udienza da remoto]", context)
    return clean_text(context, 520)


def _is_transient_sqlite_busy(exc: Any) -> bool:
    text = str(exc or "").lower()
    return any(
        marker in text
        for marker in (
            "database is locked",
            "database table is locked",
            "database is busy",
            "sqlite_busy",
            "locked database",
        )
    )


def _document_presidio_transient_warnings(indexing: Any) -> tuple[list[str], list[str]]:
    transient: list[str] = []
    hard: list[str] = []
    for warning in list(getattr(indexing, "errors", []) or []):
        text = clean_text(warning, 500)
        if not text:
            continue
        if _is_transient_sqlite_busy(text):
            transient.append(text)
        else:
            hard.append(text)
    return transient, hard


def _document_presidio_non_blocking_warning(value: Any) -> str:
    text = clean_text(value, 500)
    lower = text.lower()
    if "file superiore al limite configurato per i documenti ai" in lower:
        return "file_superiore_limite_documenti_ai"
    if "formato non supportato per indicizzazione lex" in lower:
        return "formato_non_supportato_documenti_ai"
    if any(
        marker in lower
        for marker in (
            "no such file or directory",
            "file not found",
            "cannot find the file specified",
            "impossibile trovare il file",
            "impossibile trovare il percorso",
        )
    ):
        return "file_documento_sorgente_non_trovato"
    return ""


def _document_presidio_warning_source(warning: str, sources_by_name: dict[str, Any]) -> Any | None:
    warning_key = clean_text(warning, 700).casefold()
    if not warning_key:
        return None
    for name in sorted(sources_by_name, key=len, reverse=True):
        if warning_key == name or warning_key.startswith(f"{name}:"):
            return sources_by_name[name]
    name = clean_text(str(warning or "").rsplit(": ", 1)[0], 260).casefold()
    return sources_by_name.get(name)


DOCUMENT_PRESIDIO_STRONG_PRIORITY_MARKERS = (
    "udienza",
    "fissazione",
    "rinvio",
    "collegamento",
    "audiovisiv",
    "trattazione",
    "127-ter",
    "127 ter",
    "teams.microsoft",
    "zoom.us",
    "meet.google",
    "webex",
    "stanza virtuale",
    "note scritte",
    "sostituzione dell'udienza",
    "contributo unificato",
    "pagopa",
    "pagamento cu",
    "modello f23",
    "modello f24",
    "codice tributo 941t",
    "ricevuta telematica",
    "liquidaz",
    "sentenza",
)

DOCUMENT_PRESIDIO_GENERIC_PRIORITY_MARKERS = ("comunicazione",)

DOCUMENT_PRESIDIO_SECONDARY_PRIORITY_MARKERS = (
    "provvedimento",
    "decreto",
    "ordinanza",
    "verbale",
)

DOCUMENT_PRESIDIO_STRICT_INVENTORY_ONLY_MARKERS = (
    "accettazione:",
    "consegna:",
    "ricevuta di accettazione",
    "ricevuta avvenuta consegna",
    "esito controlli",
    "daticert",
    "indicebusta",
    "datiatto",
    "atto.enc",
    "copia non crittografata deposito telematico",
    "deposito telematico:",
    "notificazione ai sensi della legge n. 53",
)

DOCUMENT_PRESIDIO_INVENTORY_ONLY_MARKERS = (
    "accettazione:",
    "consegna:",
    "ricevuta di accettazione",
    "ricevuta avvenuta consegna",
    "esito controlli",
    "daticert",
    "indicebusta",
    "datiatto",
    "atto.enc",
    "copia non crittografata deposito telematico",
    "deposito telematico:",
    "notificazione ai sensi della legge n. 53",
    "import_esterno",
    "caricamento_studio",
)


def _document_presidio_priority_text(*values: Any) -> str:
    return " ".join(clean_text(value, 260) for value in values if value).casefold()


def _document_presidio_priority_rank_for_text(text: str) -> int:
    """0 = udienza/link reale, 1 = provvedimento generico, 2 = resto."""

    text = str(text or "").casefold()
    if not text:
        return 2
    if any(marker in text for marker in DOCUMENT_PRESIDIO_STRICT_INVENTORY_ONLY_MARKERS):
        return 2
    if any(marker in text for marker in DOCUMENT_PRESIDIO_STRONG_PRIORITY_MARKERS):
        return 0
    if any(marker in text for marker in DOCUMENT_PRESIDIO_SECONDARY_PRIORITY_MARKERS):
        return 1
    if any(marker in text for marker in DOCUMENT_PRESIDIO_INVENTORY_ONLY_MARKERS):
        return 2
    if re.search(r"(?:^|[\s/\\])rt_[a-z0-9]", text, flags=re.I):
        return 1
    if "udienza" in text and any(marker in text for marker in DOCUMENT_PRESIDIO_GENERIC_PRIORITY_MARKERS):
        return 0
    if any(marker in text for marker in DOCUMENT_PRESIDIO_GENERIC_PRIORITY_MARKERS):
        return 1
    return 2


def _document_presidio_priority_rank(*values: Any) -> int:
    return _document_presidio_priority_rank_for_text(_document_presidio_priority_text(*values))


def _document_presidio_has_priority_marker(*values: Any) -> bool:
    return _document_presidio_priority_rank(*values) < 2


def _document_presidio_source_priority(source: Any) -> tuple[int, str, str]:
    text = " ".join(
        clean_text(value, 260)
        for value in (
            getattr(source, "filename", "") or "",
            getattr(source, "safe_filename", "") or "",
            getattr(source, "source_type", "") or "",
            " ".join(str(v) for v in dict(getattr(source, "metadata", {}) or {}).values() if v),
        )
        if value
    ).casefold()
    return (
        _document_presidio_priority_rank(text),
        clean_text(getattr(source, "updated_at", "") or "", 80),
        clean_text(getattr(source, "filename", "") or "", 260),
    )


def _document_presidio_pending_document_priority(
    fascicolo: Any,
    *,
    checked_resource_ids: set[str],
    ever_checked_resource_ids: set[str],
) -> tuple[int, int, int]:
    """Prioritizza documenti mai letti, poi revisioni parser, senza aprire file."""

    priorities: list[tuple[int, int, int]] = []
    fascicolo_id = clean_text(getattr(fascicolo, "id", "") or "", 80)
    for document in list(getattr(fascicolo, "documenti", []) or []):
        document_id = clean_text(getattr(document, "id", "") or "", 120)
        sha256 = clean_text(
            getattr(document, "hash_sha256", "")
            or getattr(document, "hash_contenuto_sha256", "")
            or "",
            80,
        )
        if not fascicolo_id or not document_id:
            continue
        resource_id = _document_presidio_checked_resource_id(
            fascicolo_id=fascicolo_id,
            document_id=document_id,
            sha256=sha256,
        )
        if resource_id in checked_resource_ids:
            continue
        document_type = getattr(document, "tipo", "")
        document_type = getattr(document_type, "value", document_type)
        priority_rank = _document_presidio_priority_rank(
            getattr(document, "nome", "") or "",
            getattr(document, "nome_originale", "") or "",
            getattr(document, "nome_portale", "") or "",
            document_type,
            getattr(document, "note", "") or "",
            " ".join(str(tag) for tag in (getattr(document, "tags", []) or []) if tag),
        )
        parsed_day = _date_from_iso_or_it(
            clean_text(
                getattr(document, "data_caricamento", "")
                or getattr(document, "data_documento", "")
                or "",
                40,
            )
        )
        recency = -int(parsed_day.strftime("%Y%m%d")) if parsed_day else 0
        priorities.append((int(resource_id in ever_checked_resource_ids), priority_rank, recency))
    return min(priorities) if priorities else (2, 9, 0)


def _document_presidio_fascicolo_priority(fascicolo: Any, *, today: date) -> tuple[int, str, str]:
    """Mette prima i fascicoli senza scadenza visibile e con documenti udienza/decreto."""

    direct_dates = [
        getattr(fascicolo, "data_prossima_udienza", "") or "",
        getattr(fascicolo, "data_prima_udienza", "") or "",
    ]
    try:
        prossima = getattr(fascicolo, "prossima_scadenza", None)
    except Exception:
        prossima = None
    if prossima is not None:
        direct_dates.append(getattr(prossima, "data", "") or "")
    has_future_direct_deadline = any(
        parsed and parsed >= today
        for parsed in (_date_from_iso_or_it(str(value or "")) for value in direct_dates)
    )
    document_values: list[Any] = [
        getattr(fascicolo, "titolo", "") or "",
        getattr(fascicolo, "oggetto", "") or "",
    ]
    for document in getattr(fascicolo, "documenti", []) or []:
        document_values.extend(
            (
                getattr(document, "nome", "") or "",
                getattr(document, "nome_originale", "") or "",
                getattr(document, "nome_portale", "") or "",
                getattr(document, "tipo", "") or "",
                getattr(document, "note", "") or "",
                " ".join(str(tag) for tag in (getattr(document, "tags", []) or []) if tag),
            )
        )
    priority_rank = _document_presidio_priority_rank(*document_values)
    if has_future_direct_deadline:
        bucket = 2
    else:
        bucket = priority_rank
    return (
        bucket,
        clean_text(getattr(fascicolo, "numero", "") or "", 80),
        clean_text(getattr(fascicolo, "id", "") or "", 80),
    )


def _document_presidio_studio_db_path(fascicoli_db_path: Path | None) -> Path | None:
    if not fascicoli_db_path:
        return None
    path = Path(fascicoli_db_path)
    candidates = [
        path.parent.parent / "studio.db",
        path.parent / "studio.db",
        path.with_name("studio.db"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def _document_presidio_ai_signal_rank(filename: str, text: str) -> int:
    combined = f"{clean_text(filename, 260)} {clean_text(text, 5000)}".casefold()
    if not combined.strip():
        return 9
    remote_markers = (
        "teams.microsoft",
        "zoom.us",
        "meet.google",
        "webex",
        "collegamento da remoto",
        "collegamento alla stanza virtuale",
        "collegamento ipertestuale",
        "stanza virtuale",
        "audiovisiv",
    )
    if "udienza" in combined and any(marker in combined for marker in remote_markers):
        return 0
    priority = _document_presidio_priority_rank_for_text(combined)
    if priority == 0:
        return 1
    if priority == 1:
        return 2
    return 9


def _document_presidio_ai_priority_by_fascicolo(
    *,
    fascicoli_db_path: Path | None,
    tenant_id: str,
    fascicolo_ids: Iterable[str] | None = None,
    limit: int = 1500,
) -> dict[str, int]:
    """Usa il testo Lex gia' estratto per ordinare prima udienze remote reali."""

    target_ids = sorted(
        {
            clean_text(fascicolo_id, 80)
            for fascicolo_id in (fascicolo_ids or [])
            if clean_text(fascicolo_id, 80)
        }
    )
    if fascicolo_ids is not None and not target_ids:
        return {}
    db_path = _document_presidio_studio_db_path(fascicoli_db_path)
    if db_path is None:
        return {}
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            tables = {
                str(row["name"])
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if not {"fascicolo_documenti_ai", "fascicolo_documenti_ai_testi"}.issubset(tables):
                return {}
            query = """
                SELECT d.fascicolo_id, d.original_filename, COALESCE(t.text, '') AS text
                FROM fascicolo_documenti_ai d
                LEFT JOIN fascicolo_documenti_ai_testi t
                  ON t.tenant_id = d.tenant_id
                 AND t.fascicolo_id = d.fascicolo_id
                 AND t.document_id = d.id
                 AND (d.current_version_id IS NULL OR t.version_id = d.current_version_id)
                WHERE d.status = 'ready'
                  AND d.tenant_id IN (?, 'default', '')
            """
            params: list[Any] = [clean_text(tenant_id, 120)]
            if target_ids:
                placeholders = ",".join("?" for _ in target_ids)
                query += f" AND d.fascicolo_id IN ({placeholders})"
                params.extend(target_ids)
            query += """
                  AND (
                    lower(COALESCE(d.original_filename, '')) LIKE '%fissazione%'
                    OR lower(COALESCE(d.original_filename, '')) LIKE '%udienza%'
                    OR lower(COALESCE(d.original_filename, '')) LIKE '%collegamento%'
                    OR lower(COALESCE(d.original_filename, '')) LIKE '%audiovisiv%'
                    OR lower(COALESCE(d.original_filename, '')) LIKE '%decreto%'
                    OR lower(COALESCE(d.original_filename, '')) LIKE '%ordinanza%'
                    OR lower(COALESCE(d.original_filename, '')) LIKE '%verbale%'
                    OR lower(COALESCE(d.original_filename, '')) LIKE '%note scritte%'
                  )
                ORDER BY COALESCE(d.updated_at, d.created_at, '') DESC
                LIMIT ?
            """
            params.append(int(limit or 1500))
            rows = conn.execute(query, tuple(params)).fetchall()
        finally:
            conn.close()
    except Exception:
        return {}
    priorities: dict[str, int] = {}
    for row in rows:
        fascicolo_id = clean_text(row["fascicolo_id"] or "", 80)
        if not fascicolo_id:
            continue
        rank = _document_presidio_ai_signal_rank(row["original_filename"] or "", row["text"] or "")
        if rank >= 9:
            continue
        current = priorities.get(fascicolo_id)
        if current is None or rank < current:
            priorities[fascicolo_id] = rank
    return priorities


def _document_presidio_legacy_checked_needs_retry(payload: Any) -> bool:
    """Vecchi checked senza status possono aver saltato udienze remote passate."""

    if not isinstance(payload, dict):
        return False
    status = clean_text(payload.get("status") or "", 80)
    parser_version = clean_text(payload.get("parser_version") or "", 120)
    if status in {"inventory_only", "checked"} and parser_version != DOCUMENT_PRESIDIO_PARSER_VERSION:
        return True
    if status and status != "checked":
        return False
    if parser_version == DOCUMENT_PRESIDIO_PARSER_VERSION:
        return False
    try:
        candidates = int(payload.get("candidates") or 0)
    except Exception:
        candidates = 0
    if candidates > 0:
        return False
    return _document_presidio_has_priority_marker(
        payload.get("filename") or "",
        payload.get("document_id") or "",
        payload.get("document_ai_id") or "",
        payload.get("reason") or "",
    )


def _document_presidio_profile(fascicolo: Any, *, document_name: str, candidate: dict[str, Any]) -> dict[str, Any]:
    parties = _fascicolo_parties_for_profile(fascicolo)
    cliente = clean_text(getattr(fascicolo, "nome_cliente", "") or "", 180)
    cliente_key = _normalise_lookup(cliente)
    parte_processuale = next(
        (value for value in parties if _normalise_lookup(value) and _normalise_lookup(value) != cliente_key),
        parties[0] if parties else "",
    )
    return {
        "fase_pratica": "Presidio documentale Lex AI: verificare il provvedimento e predisporre l'attività processuale rilevata.",
        "ufficio": clean_text(getattr(fascicolo, "tribunale", "") or "", 180),
        "giudice": clean_text(getattr(fascicolo, "giudice", "") or "", 120),
        "numero_rg": _fascicolo_rg_display(fascicolo),
        "cliente": cliente,
        "parte_processuale": parte_processuale,
        "parti_processuali": parties,
        "oggetto_evento": _document_presidio_activity_label(candidate, kind=_procedural_date_kind(candidate) or "termine"),
        "descrizione_evento": _document_presidio_context_snippet(candidate),
        "tipo_evento": clean_text(Path(document_name).stem or document_name, 160),
    }


DOCUMENT_PRESIDIO_EVENT_TYPE = "fascicolo_documenti_audit"
DOCUMENT_PRESIDIO_PARSER_VERSION = "2026-07-21-authoritative-source-gate-v4"


def _document_presidio_deadline_proposal(
    parsed: dict[str, Any],
    candidate: dict[str, Any],
    *,
    kind: str,
    document_name: str,
    document_id: str,
) -> dict[str, Any]:
    target_date = clean_text(candidate.get("date") or "", 20)
    profile = parsed.get("procedural_profile") if isinstance(parsed.get("procedural_profile"), dict) else {}
    rg = clean_text(profile.get("numero_rg") or "", 40)
    office = clean_text(profile.get("ufficio") or "", 100)
    date_label = _date_label_it(target_date)
    activity = _document_presidio_activity_label(candidate, kind=kind)
    if kind == "udienza":
        title = _deadline_title_for_procedural_date(parsed, candidate, kind=kind, subject=document_name)
    else:
        title_parts = [activity, date_label]
        if rg:
            title_parts.append(f"RG {rg}")
        elif office:
            title_parts.append(office)
        title = clean_text(" - ".join(part for part in title_parts if part), 150)
    context = _document_presidio_context_snippet(candidate)
    reason = clean_text(
        "\n".join(
            part
            for part in (
                f"Attività per l'avvocato: {activity}.",
                f"Data letta dal documento indicizzato Lex: {date_label}.",
                f"Fonte documentale: {document_name}.",
                f"Contesto letto: {context}" if context else "",
                "Verificare il provvedimento e predisporre l'atto, le note o la comunicazione richiesta prima della scadenza.",
            )
            if part
        ),
        1400,
    )
    return {
        "status": "auto_create",
        "auto_create": True,
        "calendar_scope": "documento_fascicolo_operativo",
        "title": title or activity,
        "due_date": target_date,
        "reason": reason,
        "source_event_type": DOCUMENT_PRESIDIO_EVENT_TYPE,
        "source_event_at": target_date,
        "deadline_kind": kind,
        "event_time": _hearing_time_for_procedural_date(parsed, candidate) if kind == "udienza" else "",
        "detected_procedural_date": dict(candidate),
        "document_name": document_name,
        "document_id": document_id,
        "force_agenda_without_time": True,
    }


def _document_presidio_activity_description(proposal: dict[str, Any], report_payload: dict[str, Any]) -> str:
    return clean_text(
        "\n".join(
            part
            for part in (
                clean_text(proposal.get("reason") or "", 1400),
                *_remote_hearing_note_lines(report_payload, proposal),
            )
            if part
        ),
        2200,
    )


def _rg_equivalenti(primo: str, secondo: str) -> bool:
    """Confronta due numeri di ruolo ignorando registro e formattazione.

    Il numero certificato dagli XML ministeriali arriva spesso con il suffisso
    del registro (``523/2026/LAV``) mentre il fascicolo conserva numero e anno
    separati (``523`` + ``2026``). Un confronto testuale li considererebbe
    diversi proprio nel caso in cui la corrispondenza e' certa.
    """

    def _parti(valore: str) -> tuple[str, str]:
        token = re.findall(r"\d+", str(valore or ""))
        if len(token) < 2:
            return ("", "")
        numero, anno = token[0], token[1]
        if len(anno) == 2:
            anno = f"20{anno}"
        return (numero.lstrip("0") or "0", anno)

    primo_parti = _parti(primo)
    secondo_parti = _parti(secondo)
    return bool(primo_parti[0]) and primo_parti == secondo_parti


_PEC_MESSAGE_METADATA_COLUMNS = """
            id, tenant_id, account_email, folder, imap_uid, message_id_header,
            mime_sha256, mime_size, received_at, ingested_at, status,
            quality_status, signature_status, linked_fascicolo_id,
            linked_fascicolo_score, retention_policy_id, retention_until,
            metadata_json
        """


class PecAuditRepository:
    """Repository SQLite per PEC audit-grade e coda worker automatizzata."""

    def __init__(
        self,
        db_path: str | Path,
        *,
        tenant_id: str = DEFAULT_TENANT_ID,
        clienti_db_path: str | Path | None = None,
        fascicoli_db_path: str | Path | None = None,
        fascicoli_docs_path: str | Path | None = None,
        scadenziario_db_path: str | Path | None = None,
        agenda_db_path: str | Path | None = None,
        calendar_sync_db_path: str | Path | None = None,
        #  Orologio iniettabile. Se un termine sia superato dipende da "oggi":
        #  senza questo punto un test che verifica la data legale esatta
        #  smette di funzionare appena quella data passa.
        now_provider: Callable[[], datetime] | None = None,
        read_only: bool = False,
    ):
        self._now_provider = now_provider or (lambda: datetime.now(ROME_TZ))
        self.db_path = Path(db_path)
        self.tenant_id = str(tenant_id or DEFAULT_TENANT_ID)
        self.clienti_db_path = Path(clienti_db_path) if clienti_db_path else None
        self.fascicoli_db_path = Path(fascicoli_db_path) if fascicoli_db_path else None
        self.fascicoli_docs_path = Path(fascicoli_docs_path) if fascicoli_docs_path else None
        self.scadenziario_db_path = Path(scadenziario_db_path) if scadenziario_db_path else None
        self.agenda_db_path = Path(agenda_db_path) if agenda_db_path else None
        self.calendar_sync_db_path = Path(calendar_sync_db_path) if calendar_sync_db_path else None
        self.read_only = read_only
        if read_only:
            if not self.db_path.is_file():
                raise FileNotFoundError(self.db_path)
            return
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._quarantine_stale_journal()
        self.ensure_schema()

    def _quarantine_stale_journal(self) -> None:
        journal = self.db_path.with_name(f"{self.db_path.name}-journal")
        if not self.db_path.exists() or not journal.exists():
            return
        try:
            db_stat = self.db_path.stat()
            journal_stat = journal.stat()
        except OSError:
            return
        newest_mtime = max(db_stat.st_mtime, journal_stat.st_mtime)
        age_seconds = datetime.now().timestamp() - newest_mtime
        if journal_stat.st_size < 1024 * 1024 or age_seconds < 120:
            return

        # Un journal di rollback può essere perfettamente recuperabile: SQLite
        # deve avere la prima possibilità di riaprirlo e completare il rollback.
        # Spostare subito entrambi i file farebbe invece perdere il collegamento
        # tra il database e il journal e trasformerebbe un arresto del worker in
        # una falsa inizializzazione dell'archivio PEC. La quarantena è quindi
        # riservata al solo caso in cui l'apertura/controllo SQLite non riesca.
        try:
            with self.db_path.open("rb") as database_file:
                is_sqlite_database = database_file.read(16) == b"SQLite format 3\x00"
            if is_sqlite_database:
                with sqlite3.connect(self.db_path, timeout=5.0) as recovery_conn:
                    row = recovery_conn.execute("PRAGMA quick_check").fetchone()
                    if row and str(row[0] or "").strip().lower() == "ok":
                        return
        except (OSError, sqlite3.Error):
            pass

        stamp = datetime.now(ROME_TZ).strftime("%Y%m%d-%H%M%S")
        for path in (self.db_path, journal):
            if not path.exists():
                continue
            target = path.with_name(f"{path.name}.interrotto-{stamp}")
            counter = 1
            while target.exists():
                target = path.with_name(f"{path.name}.interrotto-{stamp}-{counter}")
                counter += 1
            try:
                path.replace(target)
            except OSError:
                return

    def connect(self) -> sqlite3.Connection:
        path = self.db_path.resolve().as_uri() + "?mode=ro" if self.read_only else self.db_path
        conn = sqlite3.connect(path, uri=self.read_only, timeout=5.0, factory=ManagedConnection)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def ensure_schema(self) -> None:
        ready_key = (str(self.db_path.resolve()), self.tenant_id, SCHEMA_VERSION)
        if ready_key in _PEC_AUDIT_SCHEMA_READY:
            return
        lock = _pec_audit_schema_lock(self.db_path)
        with lock:
            if ready_key in _PEC_AUDIT_SCHEMA_READY:
                return
            from pct.storage import configura_journal_mode_governato

            # Enable the shared SQLite policy before checking the migration
            # receipt, so existing archives are covered alongside new ones.
            with self.connect() as journal_conn:
                configura_journal_mode_governato(journal_conn, self.db_path)
            migration_sha = sha256_bytes(SQLITE_SCHEMA.encode("utf-8"))
            schema_receipt = f"{SCHEMA_VERSION}:schema:{migration_sha}"
            # Un altro processo può avere già installato questa stessa impronta.
            # La conferma persistente evita DDL e commit nelle letture concorrenti;
            # un nuovo schema o tenant percorre invece l'installazione completa.
            try:
                with self.connect() as conn:
                    receipt = conn.execute(
                        "SELECT sha256 FROM pec_schema_migrations WHERE version=?", (schema_receipt,),
                    ).fetchone()
                    tenant_ready = conn.execute(
                        "SELECT 1 FROM pec_source_revisions WHERE tenant_id=?", (self.tenant_id,),
                    ).fetchone()
                if receipt and receipt["sha256"] == migration_sha and tenant_ready:
                    _PEC_AUDIT_SCHEMA_READY.add(ready_key)
                    return
            except sqlite3.OperationalError as exc:
                if "no such table" not in str(exc).lower():
                    raise
            last_busy: sqlite3.OperationalError | None = None
            for delay in (0.0, 0.2, 0.5, 1.0):
                if delay:
                    time.sleep(delay)
                try:
                    with self.connect() as conn:
                        conn.executescript(SQLITE_SCHEMA)
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO pec_source_revisions
                            (tenant_id, messages_revision, initialized, updated_at)
                            VALUES (
                                ?,
                                0,
                                CASE WHEN EXISTS (SELECT 1 FROM pec_messages LIMIT 1) THEN 0 ELSE 1 END,
                                ?
                            )
                            """,
                            (self.tenant_id, iso_now()),
                        )
                        hearing_columns = {
                            str(row["name"] or "")
                            for row in conn.execute("PRAGMA table_info(pec_legal_hearings)").fetchall()
                        }
                        for column, declaration in (
                            ("meeting_id", "TEXT NOT NULL DEFAULT ''"),
                            ("passcode", "TEXT NOT NULL DEFAULT ''"),
                            ("judge", "TEXT NOT NULL DEFAULT ''"),
                        ):
                            if column not in hearing_columns:
                                conn.execute(f"ALTER TABLE pec_legal_hearings ADD COLUMN {column} {declaration}")
                        migration_sha = sha256_bytes(SQLITE_SCHEMA.encode("utf-8"))
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO pec_schema_migrations(version, applied_at, sha256)
                            VALUES (?, ?, ?)
                            """,
                            (SCHEMA_VERSION, iso_now(), migration_sha),
                        )
                        conn.execute(
                            "INSERT OR IGNORE INTO pec_schema_migrations(version, applied_at, sha256) VALUES (?, ?, ?)",
                            (schema_receipt, iso_now(), migration_sha),
                        )
                        now = iso_now()
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO pec_retention_policies
                            (id, name, original_mime_days, parsed_json_days, legal_hold, action, created_at, updated_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            ("pec_audit_default", "Conservazione PEC audit-grade", 3650, 3650, 1, "review", now, now),
                        )
                    _PEC_AUDIT_SCHEMA_READY.add(ready_key)
                    return
                except sqlite3.OperationalError as exc:
                    if not _sqlite_is_busy(exc):
                        raise
                    last_busy = exc
            if last_busy is not None:
                raise last_busy

    def append_audit(
        self,
        conn: sqlite3.Connection,
        *,
        action: str,
        resource_type: str,
        resource_id: str,
        payload: dict[str, Any] | None = None,
        actor: str = "pec-pipeline",
    ) -> str:
        prev_row = conn.execute(
            "SELECT entry_hash FROM pec_audit_log WHERE tenant_id=? ORDER BY occurred_at DESC, rowid DESC LIMIT 1",
            (self.tenant_id,),
        ).fetchone()
        prev_hash = str(prev_row["entry_hash"] if prev_row else "")
        entry_id = uuid.uuid4().hex
        occurred_at = iso_now()
        payload_json = canonical_json(payload or {})
        entry_hash = sha256_json(
            {
                "id": entry_id,
                "tenant_id": self.tenant_id,
                "occurred_at": occurred_at,
                "actor": actor,
                "action": action,
                "resource_type": resource_type,
                "resource_id": resource_id,
                "payload_json": payload_json,
                "prev_hash": prev_hash,
            }
        )
        conn.execute(
            """
            INSERT INTO pec_audit_log
            (id, tenant_id, occurred_at, actor, action, resource_type, resource_id, payload_json, prev_hash, entry_hash)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (entry_id, self.tenant_id, occurred_at, actor, action, resource_type, resource_id, payload_json, prev_hash, entry_hash),
        )
        return entry_hash

    def enqueue_job(
        self,
        conn: sqlite3.Connection,
        job_type: str,
        *,
        message_id: str = "",
        payload: dict[str, Any] | None = None,
        priority: int = 50,
        actor: str = "pec-pipeline",
    ) -> str:
        now = iso_now()
        job_id = uuid.uuid4().hex
        conn.execute(
            """
            INSERT OR IGNORE INTO pec_jobs
            (id, tenant_id, message_id, job_type, status, priority, attempts, max_attempts, available_at,
             payload_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'queued', ?, 0, 3, ?, ?, ?, ?)
            """,
            (
                job_id,
                self.tenant_id,
                message_id,
                job_type,
                int(priority),
                now,
                canonical_json(payload or {}),
                now,
                now,
            ),
        )
        self.append_audit(
            conn,
            action=f"pec.job.{job_type}.queued",
            resource_type="pec_job",
            resource_id=message_id or job_id,
            payload={"job_type": job_type, "message_id": message_id},
            actor=actor,
        )
        return job_id

    def ingest_mime(
        self,
        raw_mime: bytes,
        *,
        account_email: str = "",
        folder: str = "INBOX",
        imap_uid: str = "",
        actor: str = "pec-ingest",
        enqueue: bool = True,
    ) -> dict[str, Any]:
        if not raw_mime:
            raise ValueError("MIME PEC vuoto.")
        mime_hash = sha256_bytes(raw_mime)
        msg = message_from_bytes(raw_mime)
        message_id_header = str(msg.get("Message-ID", "") or "").strip()
        received_at = parsedate_iso(msg.get("Date", "")) or iso_now()
        message_pk = _tenant_scoped_message_id(self.tenant_id, mime_hash)
        retention_until = (date.today() + timedelta(days=3650)).isoformat()
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                """
                SELECT id FROM pec_messages
                WHERE tenant_id=? AND (mime_sha256=? OR (message_id_header<>'' AND message_id_header=? AND account_email=?))
                LIMIT 1
                """,
                (self.tenant_id, mime_hash, message_id_header, account_email),
            ).fetchone()
            if existing:
                existing_id = str(existing["id"])
                self.append_audit(
                    conn,
                    action="pec.mime.duplicate",
                    resource_type="pec_message",
                    resource_id=existing_id,
                    payload={"mime_sha256": mime_hash, "message_id_header": message_id_header, "folder": folder},
                    actor=actor,
                )
                return {"id": existing_id, "duplicate": True, "mime_sha256": mime_hash}
            metadata = {
                "headers": {
                    "subject": decode_header_value(msg.get("Subject", "")),
                    "from": decode_header_value(msg.get("From", "")),
                    "to": decode_header_value(msg.get("To", "")),
                }
            }
            conn.execute(
                """
                INSERT INTO pec_messages
                (id, tenant_id, account_email, folder, imap_uid, message_id_header, mime_sha256, mime_size,
                 original_mime, received_at, ingested_at, retention_until, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    message_pk,
                    self.tenant_id,
                    clean_text(account_email).lower(),
                    clean_text(folder) or "INBOX",
                    clean_text(imap_uid),
                    message_id_header,
                    mime_hash,
                    len(raw_mime),
                    sqlite3.Binary(raw_mime),
                    received_at,
                    iso_now(),
                    retention_until,
                    canonical_json(metadata),
                ),
            )
            self.append_audit(
                conn,
                action="pec.mime.ingested",
                resource_type="pec_message",
                resource_id=message_pk,
                payload={"mime_sha256": mime_hash, "message_id_header": message_id_header, "mime_size": len(raw_mime)},
                actor=actor,
            )
            if enqueue:
                self.enqueue_job(conn, "parse", message_id=message_pk, priority=20, actor=actor)
        return {"id": message_pk, "duplicate": False, "mime_sha256": mime_hash}

    def fetch_imap(
        self,
        *,
        imap_host: str,
        imap_port: int,
        username: str,
        password: str,
        use_ssl: bool = True,
        folders: list[str] | None = None,
        limit: int = 50,
        actor: str = "pec-imap",
    ) -> dict[str, Any]:
        folders = folders or cartelle_imap_standard()
        report = {"fetched": 0, "ingested": 0, "duplicates": 0, "errors": 0, "folders": []}
        client: imaplib.IMAP4
        client = imaplib.IMAP4_SSL(imap_host, imap_port) if use_ssl else imaplib.IMAP4(imap_host, imap_port)
        try:
            if not use_ssl:
                client.starttls()
            client.login(username, password)
            for folder in folders:
                try:
                    status, _data = client.select(folder, readonly=True)
                    if status != "OK":
                        continue
                    status, data = client.search(None, "ALL")
                    if status != "OK" or not data or not data[0]:
                        continue
                    uids = data[0].split()
                    selected = uids[-max(1, int(limit or 50)) :]
                    folder_report = {"folder": folder, "seen": len(selected), "ingested": 0, "duplicates": 0}
                    for uid in reversed(selected):
                        try:
                            status, msg_data = client.fetch(uid, "(RFC822)")
                            if status != "OK" or not msg_data or not msg_data[0]:
                                continue
                            raw = msg_data[0][1]
                            if not isinstance(raw, bytes):
                                continue
                            result = self.ingest_mime(
                                raw,
                                account_email=username,
                                folder=str(folder),
                                imap_uid=uid.decode("ascii", errors="ignore"),
                                actor=actor,
                            )
                            report["fetched"] += 1
                            if result.get("duplicate"):
                                report["duplicates"] += 1
                                folder_report["duplicates"] += 1
                            else:
                                report["ingested"] += 1
                                folder_report["ingested"] += 1
                        except Exception:
                            report["errors"] += 1
                    report["folders"].append(folder_report)
                except Exception:
                    report["errors"] += 1
        finally:
            try:
                client.logout()
            except Exception:
                pass
        with self.connect() as conn:
            self.append_audit(conn, action="pec.imap.fetch", resource_type="pec_mailbox", resource_id=username, payload=report, actor=actor)
        return report

    def get_message_row(
        self, conn: sqlite3.Connection, message_id: str, *, include_mime: bool = True,
    ) -> sqlite3.Row:
        clean_id = clean_text(message_id)
        columns = "*" if include_mime else _PEC_MESSAGE_METADATA_COLUMNS
        row = conn.execute(
            f"SELECT {columns} FROM pec_messages WHERE tenant_id=? AND id=?",
            (self.tenant_id, clean_id),
        ).fetchone()
        if row is None:
            raise KeyError(f"PEC non trovata: {clean_id}")
        return row

    def latest_parsed_row(self, conn: sqlite3.Connection, message_id: str) -> sqlite3.Row | None:
        return conn.execute(
            """
            SELECT * FROM pec_parsed_versions
            WHERE message_id=?
            ORDER BY version DESC
            LIMIT 1
            """,
            (message_id,),
        ).fetchone()

    def _insert_validation_report(
        self,
        conn: sqlite3.Connection,
        *,
        message_id: str,
        parsed_version_id: str,
        report: dict[str, Any],
        actor: str,
        action: str = "pec.validation.reported",
    ) -> dict[str, Any]:
        report_id = uuid.uuid4().hex
        report_hash = sha256_json(report)
        conn.execute(
            """
            INSERT INTO pec_validation_reports
            (id, message_id, parsed_version_id, event_type, report_json, report_sha256, severity, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                report_id,
                message_id,
                parsed_version_id,
                report["event_type"],
                canonical_json(report),
                report_hash,
                report["severity"],
                iso_now(),
            ),
        )
        quality = "verde" if report["severity"] == "ok" else "giallo" if report["severity"] == "warning" else "rosso"
        conn.execute("UPDATE pec_messages SET quality_status=?, status=? WHERE id=?", (quality, "validated", message_id))
        self.append_audit(
            conn,
            action=action,
            resource_type="pec_validation_report",
            resource_id=report_id,
            payload={"message_id": message_id, "report_sha256": report_hash, "severity": report["severity"]},
            actor=actor,
        )
        return {"message_id": message_id, "report_id": report_id, "severity": report["severity"], "report_sha256": report_hash}

    def _persist_legal_event_understanding(
        self,
        conn: sqlite3.Connection,
        *,
        message_id: str,
        parsed_version_id: str,
        parsed: dict[str, Any],
        report: dict[str, Any],
        actor: str,
        attachments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Materializza lo schema V2 in tabelle dedicate del DB audit PEC.

        La riga principale resta derivata da `parsed_json` + `report_json`: viene
        rigenerata idempotentemente a ogni validazione, senza usare `pec_messages`
        come contenitore generico. Gli allegati (con testo OCR) permettono la
        classificazione economica dei documenti allegati (es. ricevute PagoPA
        e autocertificazioni di esenzione dal contributo unificato).
        """

        understanding = build_legal_event_understanding(
            parsed,
            report,
            dies_a_quo_date=_field_date_value(parsed, "data_consegna", "data_invio"),
            attachments=attachments,
        )
        event_hash = str(understanding.get("event_sha256") or sha256_json(understanding))
        event_identity = {
            "tenant_id": self.tenant_id,
            "message_id": message_id,
            "parsed_version_id": parsed_version_id,
            "event_sha256": event_hash,
        }
        event_id = f"ple_{sha256_json(event_identity)[:28]}"
        created_at = iso_now()
        classification = understanding.get("classification") if isinstance(understanding.get("classification"), dict) else {}

        scope_args = (self.tenant_id, message_id, parsed_version_id)
        conn.execute(
            """
            DELETE FROM pec_legal_deadlines
            WHERE legal_event_id IN (
                SELECT id FROM pec_legal_events
                WHERE tenant_id=? AND message_id=? AND parsed_version_id=?
            )
            """,
            scope_args,
        )
        conn.execute(
            """
            DELETE FROM pec_legal_hearings
            WHERE legal_event_id IN (
                SELECT id FROM pec_legal_events
                WHERE tenant_id=? AND message_id=? AND parsed_version_id=?
            )
            """,
            scope_args,
        )
        conn.execute(
            """
            DELETE FROM pec_legal_payments
            WHERE legal_event_id IN (
                SELECT id FROM pec_legal_events
                WHERE tenant_id=? AND message_id=? AND parsed_version_id=?
            )
            """,
            scope_args,
        )
        conn.execute(
            """
            DELETE FROM pec_legal_events
            WHERE tenant_id=? AND message_id=? AND parsed_version_id=?
            """,
            scope_args,
        )

        conn.execute(
            """
            INSERT INTO pec_legal_events
            (id, tenant_id, message_id, parsed_version_id, rulepack_version, family, primary_event,
             priority, confidence, human_review_required, event_json, event_sha256, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                self.tenant_id,
                message_id,
                parsed_version_id,
                str((understanding.get("audit") or {}).get("rulepack_version") or RULEPACK_VERSION),
                str(classification.get("family") or ""),
                str(classification.get("primary_event") or ""),
                str(understanding.get("priority") or "P2"),
                float(classification.get("confidence") or 0.0),
                1 if understanding.get("human_review_required") else 0,
                canonical_json(understanding),
                event_hash,
                created_at,
            ),
        )

        for index, deadline in enumerate(list(understanding.get("deadlines") or [])):
            if not isinstance(deadline, dict):
                continue
            conn.execute(
                """
                INSERT INTO pec_legal_deadlines
                (id, tenant_id, legal_event_id, deadline_type, norm_ref, dies_a_quo_type, dies_a_quo_date,
                 duration_value, duration_unit, direction, peremptory, deterministic_status, scadenziario_id,
                 human_review_required, evidence_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"{event_id}_dl_{index}",
                    self.tenant_id,
                    event_id,
                    clean_text(deadline.get("deadline_type"), 240),
                    clean_text(deadline.get("norma"), 120),
                    clean_text(deadline.get("dies_a_quo_type"), 80),
                    clean_text(deadline.get("dies_a_quo_date"), 40),
                    deadline.get("duration_value") if isinstance(deadline.get("duration_value"), int) else None,
                    clean_text(deadline.get("duration_unit"), 40),
                    clean_text(deadline.get("direction") or "forward", 40),
                    None if deadline.get("peremptory") is None else 1 if deadline.get("peremptory") else 0,
                    "ready" if deadline.get("create_in_scadenziario") else "review",
                    clean_text(deadline.get("scadenziario_id"), 120),
                    1 if deadline.get("human_review_required") else 0,
                    canonical_json(deadline.get("evidence") or []),
                    created_at,
                ),
            )

        for index, hearing in enumerate(list(understanding.get("hearings") or [])):
            if not isinstance(hearing, dict):
                continue
            conn.execute(
                """
                INSERT INTO pec_legal_hearings
                (id, tenant_id, legal_event_id, hearing_date, hearing_time, mode, platform, link,
                 link_verified, meeting_id, passcode, judge, aula, piano, indirizzo, agenda_id,
                 human_review_required, evidence_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"{event_id}_hr_{index}",
                    self.tenant_id,
                    event_id,
                    clean_text(hearing.get("date"), 40),
                    clean_text(hearing.get("time"), 40),
                    clean_text(hearing.get("mode"), 40),
                    clean_text(hearing.get("platform"), 120),
                    clean_text(hearing.get("link"), 1200),
                    1 if hearing.get("link_verified") else 0,
                    clean_text(hearing.get("meeting_id"), 160),
                    clean_text(hearing.get("passcode"), 160),
                    clean_text(hearing.get("judge"), 160),
                    clean_text(hearing.get("aula"), 80),
                    clean_text(hearing.get("piano"), 80),
                    clean_text(hearing.get("indirizzo"), 240),
                    clean_text(hearing.get("agenda_id"), 120),
                    1 if hearing.get("human_review_required") else 0,
                    canonical_json(hearing.get("evidence") or []),
                    created_at,
                ),
            )

        for index, payment in enumerate(list(understanding.get("payments") or [])):
            if not isinstance(payment, dict):
                continue
            conn.execute(
                """
                INSERT INTO pec_legal_payments
                (id, tenant_id, legal_event_id, payment_event_type, beneficiary_type, payer,
                 lawyer_direct_credit, amounts_json, workflow_status, incasso_id, human_review_required,
                 evidence_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"{event_id}_pay_{index}",
                    self.tenant_id,
                    event_id,
                    clean_text(payment.get("payment_event_type"), 80),
                    clean_text(payment.get("beneficiary"), 80),
                    clean_text(payment.get("payer"), 160),
                    1 if payment.get("lawyer_direct_credit") else 0,
                    canonical_json(payment.get("amounts") or {}),
                    "to_review" if payment.get("human_review_required") else "ready",
                    clean_text(payment.get("incasso_id"), 120),
                    1 if payment.get("human_review_required") else 0,
                    canonical_json(payment.get("evidence") or []),
                    created_at,
                ),
            )

        self.append_audit(
            conn,
            action="pec.legal_event_understood",
            resource_type="pec_legal_event",
            resource_id=event_id,
            payload={
                "message_id": message_id,
                "parsed_version_id": parsed_version_id,
                "event_sha256": event_hash,
                "priority": understanding.get("priority"),
                "deadlines": len(list(understanding.get("deadlines") or [])),
                "hearings": len(list(understanding.get("hearings") or [])),
                "payments": len(list(understanding.get("payments") or [])),
            },
            actor=actor,
        )
        return {"ok": True, "id": event_id, "event_sha256": event_hash, "understanding": understanding}

    def _notification_candidate_documents(
        self,
        candidate: dict[str, Any],
        attachments: list[dict[str, Any]],
        *,
        source_message_id: str,
    ) -> list[dict[str, Any]]:
        evidence_rows = [
            item
            for item in list(candidate.get("evidence") or [])
            if isinstance(item, dict)
        ]
        wanted_sources = {
            clean_text(item.get("source_file") or item.get("source_id") or "", 260).casefold()
            for item in evidence_rows
            if clean_text(item.get("source_file") or item.get("source_id") or "", 260)
        }

        def _professional_attachment(row: dict[str, Any]) -> bool:
            filename = clean_text(row.get("filename") or row.get("original_filename"), 260).casefold()
            if not filename:
                return False
            if filename.endswith(("comunicazione.xml", "daticert.xml", "postacert.eml")):
                return False
            return filename.endswith((".pdf", ".zip", ".p7m", ".pdf.p7m", ".doc", ".docx", ".odt"))

        selected: list[dict[str, Any]] = []
        for row in attachments:
            if not isinstance(row, dict) or not _professional_attachment(row):
                continue
            filename = clean_text(row.get("filename"), 260)
            filename_key = filename.casefold()
            if wanted_sources and not any(
                source == filename_key
                or source in filename_key
                or filename_key in source
                for source in wanted_sources
            ):
                continue
            selected.append(row)
        if not selected:
            selected = [row for row in attachments if isinstance(row, dict) and _professional_attachment(row)][:1]
        documents: list[dict[str, Any]] = []
        for row in selected[:6]:
            filename = clean_text(row.get("filename"), 260)
            documents.append(
                {
                    "source_message_id": source_message_id,
                    "document_role": "office_pec_copy",
                    "document_version": "1",
                    "outer_sha256": clean_text(row.get("sha256"), 80),
                    "content_sha256": clean_text(row.get("sha256"), 80),
                    "original_filename": filename or "Documento PEC",
                    "authoritative": True,
                }
            )
        if not documents:
            source_file = clean_text(candidate.get("source_file") or "Documento PEC", 260)
            documents.append(
                {
                    "source_message_id": source_message_id,
                    "document_role": "office_pec_copy",
                    "document_version": "1",
                    "original_filename": source_file,
                    "authoritative": False,
                }
            )
        return documents

    def _notification_candidate_recipients(
        self,
        understanding: dict[str, Any],
        candidate: dict[str, Any],
    ) -> list[dict[str, Any]]:
        def _recipient_name(value: Any) -> str:
            name = clean_text(value, 220)
            lowered = name.casefold()
            cut_points = [
                lowered.find(marker)
                for marker in (
                    " si da' atto",
                    " si dà atto",
                    " si da atto",
                    " il cancelliere",
                    " la cancelliere",
                    " ha provveduto",
                    " al gestore dei servizi telematici",
                )
                if lowered.find(marker) > 0
            ]
            if cut_points:
                name = name[: min(cut_points)].strip(" -;,.:")
            return clean_text(name, 180)

        raw_recipients = candidate.get("recipients")
        if isinstance(raw_recipients, list) and raw_recipients:
            cleaned: list[dict[str, Any]] = []
            for item in raw_recipients:
                if not isinstance(item, dict):
                    continue
                row = dict(item)
                row["name"] = _recipient_name(row.get("name") or row.get("nome"))
                if row["name"]:
                    cleaned.append(row)
            return cleaned or [
                {"name": "Destinatario da verificare", "role": "controparte", "required": True}
            ]
        recipients: list[dict[str, Any]] = []
        procedimento = understanding.get("procedimento") if isinstance(understanding.get("procedimento"), dict) else {}
        for item in list(procedimento.get("parti") or []):
            name = ""
            role = ""
            if isinstance(item, dict):
                name = clean_text(item.get("name") or item.get("nome") or item.get("denominazione") or item.get("label"), 180)
                role = clean_text(item.get("role") or item.get("ruolo") or item.get("qualifica"), 80)
            else:
                text = clean_text(item, 220)
                role = "parte"
                name = text
            name = _recipient_name(name)
            role_key = role.casefold()
            name_key = name.casefold()
            if not name:
                continue
            if any(token in role_key for token in ("resistente", "convenuto", "controparte", "debitore", "ingiunto")) or any(
                token in name_key for token in ("ministero", "m.i.m", "mim", "avvocatura")
            ):
                recipients.append({"name": name, "role": role or "controparte", "required": True})
        if not recipients:
            recipients.append({"name": "Destinatario da verificare", "role": "controparte", "required": True})
        return recipients[:12]

    def _notification_candidate_case(self, candidate: dict[str, Any]) -> str:
        notification_case = clean_text(candidate.get("notification_case"), 120)
        if notification_case == "judgment_to_notify":
            return "judgment_to_notify_review"
        return notification_case or "legal_notification_review"

    def _notification_complete_proof_from_fascicolo(
        self,
        *,
        fascicolo_id: str,
        source_effective_at: Any,
        source_message_id: str,
        candidate_documents: Iterable[dict[str, Any]] = (),
        candidate_recipients: Iterable[dict[str, Any]] = (),
        require_deposit: bool = False,
    ) -> dict[str, Any]:
        if not self.fascicoli_db_path or not fascicolo_id:
            return {}
        db_path = Path(self.fascicoli_db_path)
        if not db_path.exists() or db_path.suffix.lower() != ".db":
            return {}
        source_day = clean_text(source_effective_at, 40)[:10]
        try:
            with sqlite3.connect(str(db_path), timeout=10) as conn:
                conn.row_factory = sqlite3.Row
                row = conn.execute(
                    "SELECT documenti_json, attivita_json FROM fascicoli WHERE id=?",
                    (fascicolo_id,),
                ).fetchone()
        except sqlite3.Error:
            return {}
        if row is None:
            return {}
        try:
            documents = json.loads(str(row["documenti_json"] or "[]"))
        except Exception:
            documents = []
        try:
            activities = json.loads(str(row["attivita_json"] or "[]"))
        except Exception:
            activities = []

        def _eligible_day(value: Any) -> bool:
            day = clean_text(value, 40)[:10]
            return bool(day and source_day and day >= source_day)

        nested_containers = ("notification", "notifica", "correlation", "receipt", "evidence")

        def _marker_payload(item: dict[str, Any]) -> dict[str, Any]:
            raw = "\n".join(
                clean_text(item.get(key), 1200)
                for key in ("note", "descrizione", "titolo", "email_oggetto", "nome", "nome_originale")
                if item.get(key)
            )
            if not raw:
                return {}
            payload: dict[str, Any] = {}
            marker_map = {
                "notification_id": (
                    r"\bnotification_id\s*:\s*([^\r\n]+)",
                    r"\bnotifica_id\s*:\s*([^\r\n]+)",
                    r"\[Notifica_ID:([^\]]+)\]",
                ),
                "sent_message_id": (
                    r"\bsent_message_id\s*:\s*([^\r\n]+)",
                    r"\bmessage_id_originario\s*:\s*([^\r\n]+)",
                    r"\boriginal_message_id\s*:\s*([^\r\n]+)",
                ),
                "recipient_pec": (
                    r"\brecipient_pec\s*:\s*([^\r\n]+)",
                    r"\bdestinatario_pec\s*:\s*([^\r\n]+)",
                ),
                "receipt_kind": (
                    r"\breceipt_kind\s*:\s*([^\r\n]+)",
                    r"\btipo_ricevuta\s*:\s*([^\r\n]+)",
                ),
            }
            for key, patterns in marker_map.items():
                for pattern in patterns:
                    match = re.search(pattern, raw, flags=re.I)
                    if match:
                        payload[key] = clean_text(match.group(1), 240)
                        break
            lowered = raw.casefold()
            if any(
                token in lowered
                for token in ("avviso di mancata consegna:", "mancata_consegna", "avviso di non accettazione:",
                              "non_accettazione", "non-accettazione", "errore-consegna", "errore_consegna")
            ):
                payload.setdefault("receipt_kind", "MANCATA_CONSEGNA")
            elif "consegna:" in lowered or "rdac" in lowered or "ricevuta completa di avvenuta consegna" in lowered:
                payload.setdefault("receipt_kind", "RdAC")
            elif "accettazione:" in lowered or "rac" in lowered or "ricevuta di accettazione" in lowered:
                payload.setdefault("receipt_kind", "RAC")
            if "legge 53/1994" in lowered or "l. 53/1994" in lowered:
                payload.setdefault("legal_basis", "Legge 53/1994")
            return {key: value for key, value in payload.items() if value}

        def _values(item: dict[str, Any], *keys: str) -> list[Any]:
            containers = [item]
            containers.extend(
                nested
                for key in nested_containers
                for nested in [item.get(key)]
                if isinstance(nested, dict)
            )
            marker_payload = _marker_payload(item)
            if marker_payload:
                containers.append(marker_payload)
            return [
                value
                for container in containers
                for key in keys
                for value in [container.get(key)]
                if value not in (None, "")
            ]

        def _token(value: Any, *, message_id: bool = False) -> str:
            token = clean_text(value, 320).casefold()
            return token.strip("<> ") if message_id else token

        def _first_token(item: dict[str, Any], *keys: str, message_id: bool = False) -> str:
            return next(
                (
                    token
                    for value in _values(item, *keys)
                    for token in [_token(value, message_id=message_id)]
                    if token
                ),
                "",
            )

        def _stage(item: dict[str, Any]) -> str:
            raw = " ".join(
                _token(value)
                for value in _values(
                    item,
                    "notification_stage",
                    "stage",
                    "evidence_role",
                    "document_role",
                    "receipt_kind",
                    "event_type",
                    "kind",
                    "type",
                    "tipo",
                    "categoria",
                )
            )
            if any(
                marker in raw
                for marker in ("mancata_consegna", "delivery_failure", "negative_delivery", "failed", "non_accettazione",
                               "non-accettazione", "errore_consegna", "errore-consegna", "rilevazione_virus")
            ):
                return "failure"
            deposit_status = {_token(value) for value in _values(item, "status", "stato", "outcome", "esito")}
            if "proof_deposit_receipt" in raw or "notification_proof_deposited" in raw or (
                "deposito_prova" in raw and deposit_status.intersection({"depositato", "accettato", "esito positivo"})
            ):
                return "proof_deposit"
            if any(marker in raw for marker in ("rdac", "avvenuta_consegna", "delivered_receipt", "delivery_receipt")):
                return "rdac"
            if any(marker in raw for marker in ("rac", "accettazione", "acceptance_receipt")):
                return "rac"
            if any(marker in raw for marker in ("relata", "service_report")):
                return "relata"
            if any(marker in raw for marker in ("notified_act", "atto_notificato", "notification_act")):
                return "act"
            if any(marker in raw for marker in ("sent_notification", "notification_sent", "pec_inviata", "invio_notifica")):
                return "sent"
            return ""

        def _correlation_id(item: dict[str, Any]) -> str:
            return _first_token(
                item,
                "notification_id",
                "notifica_id",
                "id_notifica",
                "notification_instance_id",
                "notification_instance_key",
            )

        def _sent_message_id(item: dict[str, Any], stage: str) -> str:
            linked = _first_token(
                item,
                "sent_message_id",
                "notification_message_id",
                "original_message_id",
                "linked_message_id",
                "source_sent_message_id",
                message_id=True,
            )
            if linked:
                return linked
            if stage == "sent":
                return _first_token(item, "message_id", "pec_message_id", message_id=True)
            return ""

        def _recipient_identity(item: dict[str, Any]) -> str:
            explicit = _first_token(item, "recipient_identity_key", "destinatario_identity_key")
            if explicit:
                return f"identity:{explicit}"
            address = _first_token(
                item,
                "recipient_pec",
                "destinatario_pec",
                "pec_destinatario",
                "pec_address",
                "recipient_address",
                "address",
            )
            if "@" in address:
                return f"pec:{address}"
            fiscal_id = re.sub(
                r"[^a-z0-9]",
                "",
                _first_token(
                    item,
                    "recipient_fiscal_id",
                    "destinatario_cf",
                    "codice_fiscale_destinatario",
                    "fiscal_id",
                    "codice_fiscale",
                ),
            )
            return f"cf:{fiscal_id}" if fiscal_id else ""

        def _act_bindings(item: dict[str, Any]) -> set[str]:
            bindings = {
                f"msg:{token}"
                for value in _values(
                    item,
                    "notified_source_message_id",
                    "source_act_message_id",
                    "legal_event_message_id",
                    "act_source_message_id",
                )
                for token in [_token(value, message_id=True)]
                if token
            }
            bindings.update(
                f"sha256:{token}"
                for value in _values(
                    item,
                    "notified_document_sha256",
                    "act_sha256",
                    "document_sha256",
                    "content_sha256",
                )
                for token in [re.sub(r"[^a-f0-9]", "", _token(value))]
                if len(token) == 64
            )
            return bindings

        def _has_l53_basis(item: dict[str, Any]) -> bool:
            selected = " ".join(
                _token(value)
                for value in _values(item, "notification_law", "legal_basis", "norma", "legal_regime")
            )
            compact = re.sub(r"\s+", "", selected)
            return bool("l53" in compact or "53/1994" in compact or "legge53" in compact)

        source_binding = _token(source_message_id, message_id=True)
        candidate_bindings = {f"msg:{source_binding}"} if source_binding else set()
        for document in candidate_documents:
            if isinstance(document, dict):
                candidate_bindings.update(_act_bindings(document))

        candidate_recipient_rows = [
            recipient
            for recipient in candidate_recipients
            if isinstance(recipient, dict) and recipient.get("required", True) is not False
        ]
        expected_recipients = {
            identity
            for recipient in candidate_recipient_rows
            for identity in [_recipient_identity(recipient)]
            if identity
        }
        if len(candidate_recipient_rows) > 1 and any(
            not _recipient_identity(recipient)
            for recipient in candidate_recipient_rows
        ):
            return {}
        groups: dict[str, list[tuple[str, dict[str, Any], str]]] = {}
        for source_kind, items in (("documento", documents), ("attività", activities)):
            for item in items if isinstance(items, list) else []:
                if not isinstance(item, dict):
                    continue
                day_value = (
                    item.get("data_documento")
                    or item.get("data_notifica")
                    or item.get("data")
                    or item.get("data_inizio")
                    or item.get("created_at")
                    or item.get("creato_il")
                )
                if not _eligible_day(day_value):
                    continue
                correlation_id = _correlation_id(item)
                stage = _stage(item)
                if correlation_id and stage:
                    groups.setdefault(correlation_id, []).append((stage, item, source_kind))

        required_stages = {"act", "relata", "sent", "rac", "rdac"}
        for correlation_id, records in groups.items():
            stages = {stage for stage, _, _ in records}
            if not required_stages.issubset(stages) or "failure" in stages:
                continue

            def _sent_ids(stage_name: str) -> set[str]:
                return {
                    sent_id
                    for stage, item, _ in records
                    if stage == stage_name
                    for sent_id in [_sent_message_id(item, stage)]
                    if sent_id
                }

            sent_pairs = {
                (sent_id, identity)
                for stage, item, _ in records
                if stage == "sent"
                for sent_id in [_sent_message_id(item, stage)]
                for identity in [_recipient_identity(item)]
                if sent_id and identity
            }
            lawful_sent_pairs = {
                (sent_id, identity)
                for stage, item, _ in records
                if stage == "sent" and _has_l53_basis(item)
                for sent_id in [_sent_message_id(item, stage)]
                for identity in [_recipient_identity(item)]
                if sent_id and identity
            }
            rdac_pairs = {
                (sent_id, identity)
                for stage, item, _ in records
                if stage == "rdac"
                for sent_id in [_sent_message_id(item, stage)]
                for identity in [_recipient_identity(item)]
                if sent_id and identity
            }
            rac_sent_ids = _sent_ids("rac")
            covered_pairs = {
                pair
                for pair in lawful_sent_pairs.intersection(rdac_pairs)
                if pair[0] in rac_sent_ids
            }
            sent_recipients = {identity for _, identity in sent_pairs}
            required_recipients = expected_recipients.union(sent_recipients)
            covered_recipients = {identity for _, identity in covered_pairs}
            if not required_recipients or not required_recipients.issubset(covered_recipients):
                continue
            covered_sent_ids = {
                sent_id
                for sent_id, identity in covered_pairs
                if identity in required_recipients
            }

            act_bindings = set().union(
                *(_act_bindings(item) for stage, item, _ in records if stage == "act")
            )
            relata_bindings = set().union(
                *(_act_bindings(item) for stage, item, _ in records if stage == "relata")
            )
            common_act_bindings = act_bindings.intersection(relata_bindings, candidate_bindings)
            if not common_act_bindings:
                continue
            proof_deposit_ids = sorted({
                str(item["id"]) for stage, item, source in records
                if stage == "proof_deposit" and source == "documento" and item.get("id")
            })
            if require_deposit and not proof_deposit_ids:
                continue
            evidence = [
                f"{source_kind}:{stage}:{correlation_id}"
                for stage, _, source_kind in records
                if stage in required_stages
            ]
            return {
                "complete_proof": True,
                "proof_deposit_ids": proof_deposit_ids,
                "reason": (
                    "Prova completa della stessa notifica presente nel fascicolo: "
                    "atto e relata correlati, invio L. 53/1994, RAC e RdAC dello stesso "
                    "Message-ID per tutti i destinatari attesi e correlati."
                ),
                "notification_id": correlation_id,
                "sent_message_id": sorted(covered_sent_ids)[0],
                "sent_message_ids": sorted(covered_sent_ids),
                "recipient_identity": sorted(required_recipients)[0],
                "recipient_identities": sorted(required_recipients),
                "act_binding": sorted(common_act_bindings)[0],
                "evidence": evidence[:8],
            }
        return {}

    def _mark_presidio_not_required_for_existing_proof(
        self,
        repo: NotificationPresidioRepository,
        presidio_id: str,
        *,
        proof: dict[str, Any],
        actor: str,
    ) -> None:
        try:
            repo.transition(
                presidio_id,
                "NOT_REQUIRED",
                actor=actor,
                reason=clean_text(proof.get("reason"), 500) or "Prova di notifica già presente nel fascicolo.",
                evidence={"source": "fascicolo", "complete_proof": True, "items": list(proof.get("evidence") or [])[:8]},
                idempotency_key=f"proof-already-present:{presidio_id}",
            )
        except Exception:
            pass

    def materialize_legal_notification_candidates(
        self,
        *,
        message_id: str = "",
        legal_event_id: str = "",
        actor: str = "pec-validator",
        limit: int = 0,
    ) -> dict[str, Any]:
        """Trasforma i candidati `notifications` del JSON V2 in presidi operativi.

        È un passaggio fuori dal percorso GET/UI: legge eventi già persistiti,
        allegati già estratti e scrive righe idempotenti nel repository presidi.
        """

        candidate_marker = '%"creates_notification_candidate":true%'
        filters = ["e.tenant_id=?", "e.event_json LIKE ?"]
        params: list[Any] = [self.tenant_id, candidate_marker]
        if message_id:
            filters.append("e.message_id=?")
            params.append(clean_text(message_id, 120))
        if legal_event_id:
            filters.append("e.id=?")
            params.append(clean_text(legal_event_id, 120))
        else:
            filters.append(
                """
                e.id=(
                    SELECT newer.id
                    FROM pec_legal_events newer
                    WHERE newer.tenant_id=e.tenant_id
                      AND newer.message_id=e.message_id
                      AND newer.event_json LIKE ?
                    ORDER BY newer.created_at DESC, newer.id DESC
                    LIMIT 1
                )
                """
            )
            params.append(candidate_marker)
        sql = f"""
            SELECT e.*, m.received_at, m.ingested_at, m.linked_fascicolo_id
            FROM pec_legal_events e
            JOIN pec_messages m ON m.tenant_id=e.tenant_id AND m.id=e.message_id
            WHERE {' AND '.join(filters)}
            ORDER BY e.created_at DESC, e.id DESC
        """
        if limit and int(limit) > 0:
            sql += " LIMIT ?"
            params.append(int(limit))
        with self.connect() as conn:
            rows = [dict(row) for row in conn.execute(sql, tuple(params)).fetchall()]

        repo = NotificationPresidioRepository(self.db_path, tenant_id=self.tenant_id)
        service = NotificationPresidioService(repo)
        checked = 0
        created = 0
        existing = 0
        skipped = 0
        link_proposals = 0
        errors: list[str] = []
        warnings: list[str] = []
        duplicate_reconciliation: dict[str, Any] = {
            "checked_groups": 0,
            "cancelled": 0,
            "cancelled_presidio_ids": [],
            "skipped": 0,
            "errors": [],
        }
        decision_reconciliation: dict[str, Any] = {
            "decisions": 0,
            "checked": 0,
            "completed": 0,
            "agenda_completed": 0,
            "errors": [],
        }
        try:
            for row in rows:
                checked += 1
                try:
                    understanding = json.loads(str(row.get("event_json") or "{}"))
                    notifications = [
                        item
                        for item in list(understanding.get("notifications") or [])
                        if isinstance(item, dict) and item.get("creates_notification_candidate")
                    ]
                    if not notifications:
                        skipped += 1
                        continue
                    fascicolo_id = clean_text(row.get("linked_fascicolo_id"), 120)
                    if not fascicolo_id:
                        # Nessun presidio orfano, ma l'ordine non resta muto: proposta in BOZZA
                        # nello scadenziario «crea o collega il fascicolo» (presidio_notifica_senza_fascicolo).
                        skipped += 1
                        ordine = next(
                            (item for item in notifications if item.get("notification_case") == "explicit_order"),
                            None,
                        )
                        proposta = (
                            self._proponi_collegamento_per_notifica(row, understanding, ordine, actor)
                            if ordine
                            else {"created": False, "motivo": "nessun ordine di notifica al difensore"}
                        )
                        if proposta.get("created"):
                            link_proposals += 1
                        warnings.append(
                            f"{row.get('id')}: fascicolo non collegato, presidio non creato; {proposta.get('motivo')}."
                        )
                        continue
                    with self.connect() as conn:
                        attachments = self.attachment_rows(conn, str(row["message_id"]), str(row["parsed_version_id"]))
                    seen_notification_cases: set[str] = set()
                    for candidate in notifications:
                        notification_case = self._notification_candidate_case(candidate)
                        if notification_case in seen_notification_cases:
                            skipped += 1
                            continue
                        seen_notification_cases.add(notification_case)
                        payload = {
                            "fascicolo_id": fascicolo_id,
                            "legal_event_id": row["id"],
                            "source_order_or_event_id": row["message_id"],
                            "source_message_id": row["message_id"],
                            "notification_instance_document_key": sha256_json(
                                {
                                    "kind": "pec-notification-case",
                                    "message_id": row["message_id"],
                                    "fascicolo_id": fascicolo_id,
                                    "notification_case": notification_case,
                                }
                            ),
                            "source_parsed_version_id": row["parsed_version_id"],
                            "source_effective_at": row.get("received_at") or row.get("created_at"),
                            "pec_official_delivery_at": row.get("received_at") or "",
                            "event_or_order_at": row.get("created_at") or "",
                            "live_pec_operational_event": True,
                            "trigger_type": candidate.get("event_type") or "STRATEGIC_NOTIFICATION_REVIEW",
                            "notification_case": notification_case,
                            "channel": "pec",
                            "rulepack_version": candidate.get("rulepack_version") or RULEPACK_VERSION,
                            "priority": candidate.get("priority") or row.get("priority") or "P1",
                            "confidence": candidate.get("confidence") or row.get("confidence") or 0.0,
                            "human_review_required": True,
                            "detection_reason": candidate.get("reason") or candidate.get("proposed_action") or "Candidato notifica rilevato dalla PEC.",
                            "legal_basis": [{"id": source_id} for source_id in list(candidate.get("legal_sources") or [])],
                            "evidence_summary": {
                                "source": "pec_legal_event_understanding",
                                "legal_event_id": row["id"],
                                "message_id": row["message_id"],
                                "rule_id": candidate.get("rule_id"),
                                "excerpt": candidate.get("text_excerpt") or "",
                            },
                            "documents": self._notification_candidate_documents(
                                candidate,
                                attachments,
                                source_message_id=str(row["message_id"]),
                            ),
                            "recipients": self._notification_candidate_recipients(understanding, candidate),
                            "actor": actor,
                        }
                        proof = self._notification_complete_proof_from_fascicolo(
                            fascicolo_id=fascicolo_id,
                            source_effective_at=payload["source_effective_at"],
                            source_message_id=str(row["message_id"]),
                            candidate_documents=list(payload.get("documents") or []),
                            candidate_recipients=list(payload.get("recipients") or []),
                        )
                        if proof.get("complete_proof"):
                            payload["complete_proof"] = True
                            payload["resolution_code"] = "proof_already_present"
                            payload["resolution_reason"] = proof["reason"]
                            payload["detection_reason"] = (
                                f"{payload['detection_reason']} {proof['reason']}"
                            ).strip()
                            payload["evidence_summary"] = {
                                **dict(payload.get("evidence_summary") or {}),
                                "complete_proof": True,
                                "proof_evidence": list(proof.get("evidence") or [])[:8],
                            }
                        result = service.create_candidate(payload)
                        if result.get("created"):
                            created += 1
                        else:
                            existing += 1
                            if proof.get("complete_proof"):
                                self._mark_presidio_not_required_for_existing_proof(
                                    repo,
                                    str(result.get("id") or ""),
                                    proof=proof,
                                    actor=actor,
                                )
                except Exception as exc:
                    errors.append(f"{row.get('id')}: {clean_text(exc, 300)}")
            duplicate_reconciliation = self.reconcile_duplicate_notification_presidia(
                message_id=message_id,
                actor=actor,
            )
            decision_reconciliation = self.reconcile_document_presidia_closed_by_decision(
                actor=actor,
            )
        finally:
            repo.close()
        return {
            "ok": not errors,
            "checked": checked,
            "created": created,
            "existing": existing,
            "skipped": skipped,
            "link_proposals": link_proposals,
            "warnings": warnings[:20],
            "errors": errors[:20],
            "duplicate_reconciliation": duplicate_reconciliation,
            "decision_reconciliation": decision_reconciliation,
        }

    def _proponi_collegamento_per_notifica(
        self,
        row: dict[str, Any],
        understanding: dict[str, Any],
        candidate: dict[str, Any],
        actor: str,
    ) -> dict[str, Any]:
        """Proposta in BOZZA «PEC con ordine di notifica: crea o collega il fascicolo» (mai un presidio orfano)."""

        if not self.scadenziario_db_path:
            return {"created": False, "motivo": "scadenziario non configurato"}
        from pct.presidio_notifica_senza_fascicolo import proponi_collegamento

        try:
            return proponi_collegamento(
                self._scadenziario_manager(),
                message_id=str(row.get("message_id") or ""),
                understanding=understanding,
                candidate=candidate,
                received_at=str(row.get("received_at") or row.get("created_at") or ""),
                responsabile=_deadline_responsible_actor(actor),
            )
        except Exception as exc:  # la proposta non deve fermare il presidio delle altre PEC
            return {"created": False, "motivo": f"proposta non registrata: {clean_text(exc, 160)}"}

    def _chiudi_proposta_collegamento_notifica(self, message_id: str, fascicolo_id: str, actor: str) -> int:
        if not self.scadenziario_db_path or not fascicolo_id:
            return 0
        from pct.presidio_notifica_senza_fascicolo import chiudi_dopo_collegamento

        try:
            return chiudi_dopo_collegamento(
                self._scadenziario_manager(), message_id=message_id, fascicolo_id=fascicolo_id, attore=actor,
            )
        except Exception:  # pragma: no cover - il collegamento resta valido
            logging.getLogger(__name__).warning("Proposta di collegamento non chiusa per la PEC %s", message_id)
            return 0

    def reconcile_duplicate_notification_presidia(
        self,
        *,
        message_id: str = "",
        actor: str = "pec-maintenance",
    ) -> dict[str, Any]:
        """Mantiene un solo presidio operativo per la stessa PEC e decisione.

        La deduplicazione richiede la coincidenza esatta del fascicolo, della
        PEC sorgente, del caso di notifica, del canale e dell'insieme dei
        documenti. Non accorpa quindi decisioni diverse contenute nella stessa
        PEC. Le righe duplicate restano nell'audit come ``CANCELLED``.
        """

        source_message_id = clean_text(message_id, 120)
        filters = ["p.tenant_id=?"]
        params: list[Any] = [self.tenant_id]
        if source_message_id:
            filters.append("p.source_message_id=?")
            params.append(source_message_id)
        sql = f"""
            SELECT p.*, d.identity_key
            FROM pec_legal_notification_presidia p
            LEFT JOIN pec_legal_notification_documents d
              ON d.tenant_id=p.tenant_id AND d.presidio_id=p.id
            WHERE {' AND '.join(filters)}
            ORDER BY p.updated_at DESC, p.id DESC, d.identity_key ASC
        """
        with self.connect() as conn:
            rows = [dict(row) for row in conn.execute(sql, tuple(params)).fetchall()]
        by_id: dict[str, dict[str, Any]] = {}
        document_keys: dict[str, set[str]] = {}
        for row in rows:
            presidio_id = clean_text(row.get("id"), 120)
            if not presidio_id:
                continue
            by_id.setdefault(presidio_id, {key: value for key, value in row.items() if key != "identity_key"})
            identity_key = clean_text(row.get("identity_key"), 300)
            if identity_key:
                document_keys.setdefault(presidio_id, set()).add(identity_key)
        groups: dict[tuple[str, str, str, str, tuple[str, ...]], list[dict[str, Any]]] = {}
        skipped = 0
        for presidio_id, row in by_id.items():
            identities = tuple(sorted(document_keys.get(presidio_id, set())))
            if not identities:
                skipped += 1
                continue
            key = (
                clean_text(row.get("fascicolo_id"), 120),
                clean_text(row.get("source_message_id"), 120),
                clean_text(row.get("notification_case"), 120),
                clean_text(row.get("channel"), 40),
                identities,
            )
            groups.setdefault(key, []).append(row)
        status_rank = {
            "CLOSED": 100,
            "NOT_REQUIRED": 95,
            "PROOF_DEPOSITED": 90,
            "PROOF_TO_DEPOSIT": 85,
            "DELIVERY_COMPLETE": 80,
            "PARTIAL_DELIVERY": 75,
            "DELIVERY_FAILED": 75,
            "RAC_RECEIVED": 70,
            "SENT_WAITING_RAC": 65,
            "READY_TO_SEND": 60,
            "RELATA_SIGNED": 55,
            "RELATA_DRAFTED": 50,
            "READY_FOR_RELATA": 45,
            "RECIPIENTS_TO_VERIFY": 40,
            "NOTIFICATION_CONFIRMED": 38,
            "ORIGINAL_ACQUIRED": 35,
            "ORIGINAL_TO_ACQUIRE": 32,
            "NEEDS_REVIEW": 30,
            "DETECTED": 25,
            "LEGACY_REVIEW_REQUIRED": 20,
            "LEGACY_ASSUMED_HANDLED": 15,
            "CANCELLED": 0,
        }
        repo = NotificationPresidioRepository(self.db_path, tenant_id=self.tenant_id)
        checked_groups = 0
        cancelled = 0
        cancelled_presidio_ids: list[str] = []
        errors: list[str] = []
        try:
            for members in groups.values():
                if len(members) < 2:
                    continue
                checked_groups += 1
                survivor = max(
                    members,
                    key=lambda row: (
                        status_rank.get(clean_text(row.get("status")).upper(), -1),
                        clean_text(row.get("updated_at"), 80),
                        clean_text(row.get("id"), 120),
                    ),
                )
                survivor_id = clean_text(survivor.get("id"), 120)
                for duplicate in members:
                    duplicate_id = clean_text(duplicate.get("id"), 120)
                    status = clean_text(duplicate.get("status")).upper()
                    if not duplicate_id or duplicate_id == survivor_id or status == "CANCELLED":
                        continue
                    if status in {
                        "CLOSED",
                        "NOT_REQUIRED",
                        "PROOF_DEPOSITED",
                        "LEGACY_ASSUMED_HANDLED",
                    }:
                        skipped += 1
                        continue
                    try:
                        transition = repo.transition(
                            duplicate_id,
                            "CANCELLED",
                            actor=actor,
                            reason=(
                                "Duplicato della stessa decisione PEC: resta attivo il presidio "
                                f"{survivor_id}."
                            ),
                            evidence={
                                "reason": "same_pec_message_same_document",
                                "survivor_id": survivor_id,
                                "source_message_id": clean_text(duplicate.get("source_message_id"), 120),
                            },
                            idempotency_key=f"deduplicate:{survivor_id}:{duplicate_id}",
                        )
                        if transition.inserted:
                            cancelled += 1
                            cancelled_presidio_ids.append(duplicate_id)
                    except Exception as exc:
                        errors.append(f"{duplicate_id}: {clean_text(exc, 300)}")
        finally:
            repo.close()
        if checked_groups or cancelled or errors:
            with self.connect() as conn:
                self.append_audit(
                    conn,
                    action="pec.notification_presidio.duplicates_reconciled",
                    resource_type="pec_message",
                    resource_id=source_message_id or "all",
                    payload={
                        "checked_groups": checked_groups,
                        "cancelled": cancelled,
                        "cancelled_presidio_ids": cancelled_presidio_ids,
                        "skipped": skipped,
                        "errors": errors[:20],
                    },
                    actor=actor,
                )
        return {
            "checked_groups": checked_groups,
            "cancelled": cancelled,
            "cancelled_presidio_ids": cancelled_presidio_ids,
            "skipped": skipped,
            "errors": errors[:20],
        }

    def parse_and_store(self, message_id: str, *, actor: str = "pec-parser") -> dict[str, Any]:
        with self.connect() as conn:
            row = self.get_message_row(conn, message_id)
            raw_mime = bytes(row["original_mime"])
            parsed = parse_pec_message(raw_mime)
            # La casella che ha ricevuto il messaggio distingue la notifica L. 53 inviata da quella ricevuta.
            parsed["casella"] = {"account_email": str(row["account_email"] or ""), "folder": str(row["folder"] or "")}
            previous = self.latest_parsed_row(conn, message_id)
            version = int(previous["version"] if previous else 0) + 1
            parsed_hash = sha256_json(parsed)
            parsed_id = uuid.uuid4().hex
            conn.execute(
                """
                INSERT INTO pec_parsed_versions
                (id, message_id, version, parser_version, parsed_json, parsed_sha256, created_at, created_by)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (parsed_id, message_id, version, SCHEMA_VERSION, canonical_json(parsed), parsed_hash, iso_now(), actor),
            )
            conn.execute(
                "UPDATE pec_messages SET status=?, quality_status=? WHERE id=?",
                ("parsed", "da_controllare", message_id),
            )
            self.append_audit(
                conn,
                action="pec.parsed.version_created",
                resource_type="pec_parsed_version",
                resource_id=parsed_id,
                payload={"message_id": message_id, "version": version, "parsed_sha256": parsed_hash},
                actor=actor,
            )
            self.enqueue_job(conn, "classify", message_id=message_id, priority=25, actor=actor)
        return {"message_id": message_id, "parsed_version_id": parsed_id, "version": version, "parsed_sha256": parsed_hash}

    def _attachment_payloads_for_message(self, conn: sqlite3.Connection, message_id: str) -> tuple[dict[str, Any], list[AttachmentPayload]]:
        row = self.get_message_row(conn, message_id)
        parsed_row = self.latest_parsed_row(conn, message_id)
        if parsed_row is None:
            raise KeyError("JSON PEC non ancora disponibile.")
        parsed = json.loads(parsed_row["parsed_json"])
        _text, _html, attachments = extract_message_parts(message_from_bytes(bytes(row["original_mime"])))
        return {"row": row, "parsed_row": parsed_row, "parsed": parsed}, attachments

    def classify_attachments(self, message_id: str, *, actor: str = "pec-classifier") -> dict[str, Any]:
        with self.connect() as conn:
            ctx, payloads = self._attachment_payloads_for_message(conn, message_id)
            parsed_row = ctx["parsed_row"]
            parsed = ctx["parsed"]
            message_context = " ".join(
                [
                    str((parsed.get("headers") or {}).get("subject") or ""),
                    str(((parsed.get("body") or {}).get("text") or "")),
                    str(((parsed.get("body") or {}).get("html_text") or "")),
                ]
            )
            created: list[dict[str, Any]] = []
            for item in payloads:
                classification, score, reason = classify_attachment(item, message_context)
                if score < 0.65 and classification != "da confermare":
                    classification = "da confermare"
                    reason = "confidenza sotto soglia"
                attachment_id = uuid.uuid4().hex
                metadata = {"nested_message_id": item.nested_message_id}
                conn.execute(
                    """
                    INSERT OR REPLACE INTO pec_attachments
                    (id, message_id, parsed_version_id, attachment_index, filename, content_type, size_bytes,
                     sha256, classification, classification_score, classification_reason, metadata_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        attachment_id,
                        message_id,
                        parsed_row["id"],
                        item.index,
                        item.filename,
                        item.content_type,
                        len(item.data),
                        sha256_bytes(item.data),
                        classification,
                        score,
                        reason,
                        canonical_json(metadata),
                        iso_now(),
                    ),
                )
                created.append({"filename": item.filename, "classification": classification, "score": score})
            self.append_audit(
                conn,
                action="pec.attachments.classified",
                resource_type="pec_message",
                resource_id=message_id,
                payload={"attachments": created},
                actor=actor,
            )
            self.enqueue_job(conn, "ocr", message_id=message_id, priority=30, actor=actor)
        return {"message_id": message_id, "attachments": created}

    def _stale_zip_ocr_rows(self, conn: sqlite3.Connection, message_id: str, parsed_version_id: str) -> list[sqlite3.Row]:
        rows = conn.execute(
            """
            SELECT attachment_index, filename, content_type, ocr_text
            FROM pec_attachments
            WHERE message_id=? AND parsed_version_id=?
              AND COALESCE(ocr_text, '')<>''
            """,
            (message_id, parsed_version_id),
        ).fetchall()
        return [
            row
            for row in rows
            if _is_stale_zip_ocr_text(str(row["filename"] or ""), str(row["content_type"] or ""), str(row["ocr_text"] or ""))
        ]

    def _refresh_ocr_for_message_on_connection(
        self,
        conn: sqlite3.Connection,
        message_id: str,
        *,
        actor: str,
        action: str = "pec.attachments.ocr",
    ) -> list[dict[str, Any]]:
        _ctx, payloads = self._attachment_payloads_for_message(conn, message_id)
        processed: list[dict[str, Any]] = []
        for item in payloads:
            # Registro delle letture: un allegato con la stessa impronta gia'
            # letto in questo studio (stesso decreto inoltrato due volte, stessa
            # ricevuta) riusa il testo invece di rifare l'OCR.
            riuso = self._ocr_gia_letto_per_impronta(conn, message_id, item)
            if riuso is not None:
                text, coverage = riuso
            else:
                text, coverage = extract_text_with_coverage(item)
            conn.execute(
                """
                UPDATE pec_attachments
                SET ocr_text=?, ocr_coverage=?
                WHERE message_id=? AND attachment_index=?
                """,
                (text, coverage, message_id, item.index),
            )
            processed.append({"filename": item.filename, "coverage": coverage, "chars": len(text), "riuso": riuso is not None})
        self.append_audit(
            conn,
            action=action,
            resource_type="pec_message",
            resource_id=message_id,
            payload={"attachments": processed},
            actor=actor,
        )
        return processed

    def _ocr_gia_letto_per_impronta(self, conn: sqlite3.Connection, message_id: str, item: AttachmentPayload) -> tuple[str, float] | None:
        """Testo e copertura di un allegato identico gia' letto nello studio; None se va letto."""
        try:
            digest = sha256_bytes(bytes(item.data or b""))
        except Exception:
            return None
        if not digest or not item.data:
            return None
        row = conn.execute(
            """
            SELECT a.ocr_text, a.ocr_coverage
            FROM pec_attachments a
            JOIN pec_messages m ON m.id = a.message_id
            WHERE m.tenant_id = ? AND a.sha256 = ? AND a.message_id <> ?
              AND a.ocr_text <> '' AND a.ocr_coverage > 0
            ORDER BY a.created_at DESC
            LIMIT 1
            """,
            (self.tenant_id, digest, message_id),
        ).fetchone()
        if row is None:
            return None
        text = str(row["ocr_text"] or "")
        if _is_stale_zip_ocr_text(item.filename, item.content_type, text) or tagliato_dal_vecchio_limite(text):
            return None
        return text, float(row["ocr_coverage"] or 0.0)

    def rileggi_allegati_tagliati(self, *, actor: str = "pec-maintenance", limit: int = 0, prova: bool = False) -> dict[str, Any]:
        """Rilegge gli allegati il cui testo fu tagliato al vecchio limite di 20.000 caratteri (dispositivo perso).

        Solo quelli: un testo integro non si rilegge. Le buste cifrate (Atto.enc) non hanno testo da leggere. Dopo la
        rilettura il ripasso delle PEC (``record_pec_schedule_change_receipts``) esamina di nuovo i provvedimenti.
        """
        with self.connect() as conn:
            righe = conn.execute(
                "SELECT DISTINCT a.message_id FROM pec_attachments a JOIN pec_messages m ON m.id = a.message_id "
                "WHERE m.tenant_id = ? AND length(a.ocr_text) = ? AND substr(a.ocr_text, -1) = '…' "
                "AND lower(a.filename) NOT LIKE '%.enc' ORDER BY m.received_at",
                (self.tenant_id, _VECCHIO_LIMITE_TESTO),
            ).fetchall()
            ids = [str(riga["message_id"]) for riga in righe][: limit or None]
            esito: dict[str, Any] = {"messaggi": len(ids), "riletti": 0, "ancora_tagliati": 0, "errori": []}
            if prova:
                return esito
            for message_id in ids:
                try:
                    letti = self._refresh_ocr_for_message_on_connection(conn, message_id, actor=actor,
                                                                        action="pec.attachments.ocr.rilettura_testo_tagliato")
                    conn.commit()
                    esito["riletti"] += 1
                    esito["ancora_tagliati"] += sum(1 for voce in letti if int(voce.get("chars") or 0) >= TESTO_ALLEGATO_MAX)
                except Exception as exc:  # una PEC non leggibile non ferma le altre
                    conn.rollback()
                    esito["errori"].append(f"{message_id}: {type(exc).__name__}: {exc}"[:200])
            return esito

    def ocr_attachments(self, message_id: str, *, actor: str = "pec-ocr") -> dict[str, Any]:
        with self.connect() as conn:
            processed = self._refresh_ocr_for_message_on_connection(conn, message_id, actor=actor)
            self.enqueue_job(conn, "signcheck", message_id=message_id, priority=35, actor=actor)
        return {"message_id": message_id, "attachments": processed}

    def verify_signatures(self, message_id: str, *, actor: str = "pec-signcheck") -> dict[str, Any]:
        with self.connect() as conn:
            _ctx, payloads = self._attachment_payloads_for_message(conn, message_id)
            statuses: list[dict[str, Any]] = []
            aggregate = "non_applicabile"
            priority = {"non_valida": 5, "errore": 4, "scaduta": 3, "valida": 2, "assente": 1, "non_applicabile": 0}
            for item in payloads:
                status, details = verify_signature(item)
                conn.execute(
                    """
                    UPDATE pec_attachments
                    SET signature_status=?, signature_details_json=?
                    WHERE message_id=? AND attachment_index=?
                    """,
                    (status, canonical_json(details), message_id, item.index),
                )
                statuses.append({"filename": item.filename, "status": status})
                if priority.get(status, 0) > priority.get(aggregate, 0):
                    aggregate = status
            conn.execute("UPDATE pec_messages SET signature_status=? WHERE id=?", (aggregate, message_id))
            self.append_audit(conn, action="pec.signatures.checked", resource_type="pec_message", resource_id=message_id, payload={"status": aggregate, "attachments": statuses}, actor=actor)
            self.enqueue_job(conn, "validate", message_id=message_id, priority=40, actor=actor)
        return {"message_id": message_id, "signature_status": aggregate, "attachments": statuses}

    def attachment_rows(self, conn: sqlite3.Connection, message_id: str, parsed_version_id: str = "") -> list[dict[str, Any]]:
        params: tuple[Any, ...]
        if parsed_version_id:
            query = "SELECT * FROM pec_attachments WHERE message_id=? AND parsed_version_id=? ORDER BY attachment_index"
            params = (message_id, parsed_version_id)
        else:
            query = "SELECT * FROM pec_attachments WHERE message_id=? ORDER BY attachment_index"
            params = (message_id,)
        rows = []
        for row in conn.execute(query, params).fetchall():
            item = _row_to_dict(row)
            item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
            item["signature_details"] = json.loads(item.pop("signature_details_json") or "{}")
            rows.append(item)
        return rows

    @staticmethod
    def _notification_receipt_profile(parsed: dict[str, Any], report: dict[str, Any]) -> dict[str, Any]:
        if parsed.get("sdi_receipts") or report.get("event_type") == "ricevuta_sdi":
            return {"skipped": True, "reason": "ricevuta_fiscale_sdi"}
        headers = parsed.get("headers") if isinstance(parsed.get("headers"), dict) else {}
        fields = parsed.get("fields") if isinstance(parsed.get("fields"), dict) else {}
        legal_workflow = parsed.get("legal_workflow") if isinstance(parsed.get("legal_workflow"), dict) else {}
        receipt = parsed.get("pec_receipt") if isinstance(parsed.get("pec_receipt"), dict) else {}
        subject = clean_text(headers.get("subject") or "", 500)
        receipt_type = clean_text(
            receipt.get("type")
            or (((fields.get("tipo_ricevuta") or {}).get("value")) if isinstance(fields.get("tipo_ricevuta"), dict) else ""),
            120,
        ).casefold()
        event_type = clean_text(report.get("event_type") or legal_workflow.get("event_type") or "", 120).casefold()
        # Il tipo viene dal daticert/X-Ricevuta (valori «non-accettazione», «errore-consegna» normalizzati
        # con '_'), poi dal SOLO prefisso fisso dell'oggetto: l'oggetto originale citato dopo «CONSEGNA:» o
        # «ACCETTAZIONE:» (es. «mancata consegna merce», «non accettazione eredità») non decide nulla.
        receipt_label = normalizza_tipo_ricevuta(receipt_type) or tipo_ricevuta_da_oggetto(subject, consenti_inoltro=True)
        if not receipt_label:
            receipt_label = {
                "mancata_consegna_pec": "mancata_consegna",
                "ricevuta_consegna_pec": "avvenuta_consegna",
                "ricevuta_accettazione_pec": "accettazione",
            }.get(event_type, "")
        kind: ReceiptKind | None = None
        if receipt_label in RICEVUTE_NEGATIVE:
            kind = ReceiptKind.FAILURE
        elif receipt_label == "avvenuta_consegna":
            kind = ReceiptKind.RDAC
        elif receipt_label == "accettazione":
            kind = ReceiptKind.RAC
        if kind is None:
            return {"skipped": True, "reason": "messaggio_non_ricevuta_notifica"}

        notification_match = re.search(r"\[Notifica_ID:([^\]]+)\]", subject, flags=re.I)
        notification_id = clean_text(notification_match.group(1) if notification_match else "", 120)
        original_message_id = _canonical_message_id_value(receipt.get("original_message_id"))
        recipient_address = clean_text(receipt.get("recipient_address") or "", 240)
        date_field = "data_consegna" if kind in {ReceiptKind.RDAC, ReceiptKind.FAILURE} else "data_invio"
        occurred_at = ""
        field_row = fields.get(date_field)
        if isinstance(field_row, dict):
            occurred_at = clean_text(field_row.get("value"), 80)
        if not occurred_at:
            for key in ("data_consegna", "data_invio"):
                field_row = fields.get(key)
                if isinstance(field_row, dict) and clean_text(field_row.get("value"), 80):
                    occurred_at = clean_text(field_row.get("value"), 80)
                    break
        if not occurred_at:
            occurred_at = parsedate_iso(headers.get("date")) or iso_now()
        return {
            "skipped": False,
            "kind": kind,
            "subject": subject,
            "notification_id": notification_id,
            "original_message_id": original_message_id,
            "recipient_address": recipient_address,
            "occurred_at": occurred_at,
            "message_id_header": clean_text(headers.get("message_id") or "", 320),
            "receipt_type": receipt_type,
            "event_type": event_type,
        }

    @staticmethod
    def _safe_eml_archive_name(value: str) -> str:
        base = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", clean_text(value, 220)).strip(" ._")
        if not base:
            base = "ricevuta-notifica"
        if base.casefold().endswith(".eml"):
            base = base[:-4].strip(" ._")
        return f"{base[:236]}.eml"

    @staticmethod
    def _notification_receipt_display_subject(profile: dict[str, Any]) -> str:
        subject = clean_text(profile.get("subject"), 500)
        if subject:
            return subject
        labels = {
            ReceiptKind.RAC: "ACCETTAZIONE",
            ReceiptKind.RDAC: "CONSEGNA",
            ReceiptKind.FAILURE: "AVVISO DI MANCATA CONSEGNA",
        }
        kind = profile.get("kind")
        label = labels.get(kind, "RICEVUTA")
        notification_id = clean_text(profile.get("notification_id"), 120)
        suffix = f" [Notifica_ID:{notification_id}]" if notification_id else ""
        return f"{label}: Notificazione ai sensi della legge n. 53 - 1994 e succ. mod.{suffix}"

    def _propaga_fascicolo_alle_voci(self, message_id: str, fascicolo_id: str) -> dict[str, int]:
        """Agenda e scadenziario: le voci di questa PEC senza fascicolo ricevono quello appena collegato.

        Verifica del 31/10/2026 (V31): la ricezione della comunicazione creava la voce prima del
        collegamento; la voce restava senza fascicolo e la scheda di un altro fascicolo dello stesso
        cliente la mostrava. Si completano solo le voci senza fascicolo: mai uno spostamento.
        """
        esito = {"agenda": 0, "scadenze": 0}
        chiave = clean_text(message_id, 180)
        if not chiave or not fascicolo_id:
            return esito
        try:
            if self.agenda_db_path:
                agenda = self._agenda_manager()
                for voce in list(agenda.tutti()):
                    traccia = f"{getattr(voce, 'external_uid', '') or ''} {getattr(voce, 'note', '') or ''}"
                    if chiave in traccia and not clean_text(getattr(voce, "id_fascicolo", ""), 120):
                        agenda.modifica(str(getattr(voce, "id", "")), id_fascicolo=fascicolo_id)
                        esito["agenda"] += 1
            if self.scadenziario_db_path:
                scadenziario = self._scadenziario_manager()
                for voce in list(scadenziario.tutte(solo_aperte=False)):
                    traccia = f"{getattr(voce, 'source_message_id', '') or ''} {getattr(voce, 'note', '') or ''}"
                    if chiave in traccia and not clean_text(getattr(voce, "id_fascicolo", ""), 120):
                        scadenziario.aggiorna(str(getattr(voce, "id", "")), id_fascicolo=fascicolo_id)
                        esito["scadenze"] += 1
        except Exception as exc:  # il completamento non deve fermare il collegamento della PEC
            logging.getLogger(__name__).warning("Fascicolo non propagato alle voci della PEC %s: %s", chiave, exc)
        return esito

    def _save_court_provvedimento_to_fascicolo(
        self, *, message_id: str, fascicolo_id: str, kind: str, event: str, received_day: str, actor: str,
    ) -> dict[str, Any]:
        """Archivia nel fascicolo i PDF del giudice allegati alla comunicazione di cancelleria (idempotente)."""
        if not self.fascicoli_db_path or not fascicolo_id:
            return {"ok": True, "skipped": "fascicolo_non_collegato", "archiviati": 0}
        try:
            from pct.fascicoli import GestioneFascicoli
            from pct.pec_provvedimento_fascicolo import provvedimenti_allegati, tipo_documento

            raw, _row = self.original_mime(message_id)
            provvedimenti = provvedimenti_allegati(raw)
            if not provvedimenti:
                return {"ok": True, "skipped": "nessun_provvedimento", "archiviati": 0}
            manager = GestioneFascicoli(
                db_path=str(self.fascicoli_db_path),
                documents_dir=str(self.fascicoli_docs_path or self.fascicoli_db_path.parent / "documenti"),
                studio_db=self._studio_db_for_data_path(self.fascicoli_db_path),
                carica_tutto=False,
            )
            fascicolo = manager.get(fascicolo_id)
            if fascicolo is None:
                return {"ok": True, "skipped": "fascicolo_non_trovato", "archiviati": 0}
            presenti = {
                clean_text(getattr(doc, "hash_contenuto_sha256", "") or getattr(doc, "hash_sha256", ""), 80).lower()
                for doc in list(getattr(fascicolo, "documenti", []) or [])
            }
            archiviati = 0
            for nome, contenuto in provvedimenti:
                impronta = hashlib.sha256(contenuto).hexdigest()
                if impronta in presenti:
                    continue
                documento = manager.aggiungi_documento(
                    fascicolo_id, nome, tipo_documento(kind, event), contenuto,
                    note=(f"IUSENTRA_PROVVEDIMENTO_CANCELLERIA:{message_id}\n"
                          f"Copia informativa del provvedimento allegata alla comunicazione di cancelleria ricevuta il "
                          f"{received_day} ({clean_text(event, 160)}). Fonte: PEC di cancelleria, impronta SHA-256 "
                          f"{impronta}.\nNon è la copia da notificare: per la notifica e l'attestazione di conformità "
                          "serve la copia informatica scaricata dal Portale dei Servizi Telematici, che riporta i dati "
                          "del deposito."),
                    tags=["pec-cancelleria", "provvedimento", "copia-informativa"], data_documento=received_day, caricato_da=actor,
                    fonte_documento="PEC_CANCELLERIA", nome_originale=nome, hash_contenuto_sha256=impronta,
                    # Chiave per allegato: con il solo Message-ID il secondo provvedimento della stessa PEC
                    # veniva assorbito dal primo come «stesso documento del portale».
                    msg_id_portale=f"{message_id}#{impronta[:16]}",
                    salvataggio_mirato=True,
                )
                presenti.add(impronta)
                archiviati += 1
                _notifica_documento_aggiunto(fascicolo_id, documento)
            return {"ok": True, "archiviati": archiviati}
        except Exception as exc:  # l'archiviazione non deve fermare la registrazione della comunicazione
            logging.getLogger(__name__).warning("Provvedimento della PEC %s non archiviato nel fascicolo %s: %s", message_id, fascicolo_id, exc)
            return {"ok": False, "errore": type(exc).__name__, "archiviati": 0}

    def _save_notification_receipt_to_fascicolo(
        self,
        *,
        message_id: str,
        presidio: dict[str, Any],
        profile: dict[str, Any],
        actor: str,
    ) -> dict[str, Any]:
        fascicolo_id = clean_text(presidio.get("fascicolo_id"), 120)
        if not self.fascicoli_db_path or not fascicolo_id:
            return {"ok": False, "skipped": True, "reason": "fascicolo_non_collegato"}
        raw, row = self.original_mime(message_id)
        try:
            from pct.fascicoli import EsitoAttivita, GestioneFascicoli, TipoAttivita, TipoDocumento

            manager = GestioneFascicoli(
                db_path=str(self.fascicoli_db_path),
                documents_dir=str(self.fascicoli_docs_path or self.fascicoli_db_path.parent / "documenti"),
                studio_db=self._studio_db_for_data_path(self.fascicoli_db_path),
                carica_tutto=False,
            )
            fascicolo = manager.get(fascicolo_id)
        except Exception as exc:
            return {"ok": False, "skipped": True, "reason": f"fascicoli_non_disponibili: {exc}"}
        if not fascicolo:
            return {"ok": False, "skipped": True, "reason": "fascicolo_non_trovato"}

        marker = f"IUSENTRA_LEGAL_NOTIFICATION_RECEIPT:{message_id}"
        kind = profile["kind"]
        kind_label = {
            ReceiptKind.RAC: "RAC",
            ReceiptKind.RDAC: "RdAC",
            ReceiptKind.FAILURE: "MANCATA_CONSEGNA",
        }.get(kind, str(kind.value))
        notification_id = clean_text(profile.get("notification_id"), 120)
        original_message_id = _canonical_message_id_value(profile.get("original_message_id"))
        recipient_pec = clean_text(profile.get("recipient_address"), 240)
        subject = self._notification_receipt_display_subject(profile)
        note_lines = [
            marker,
            "Fonte: presidio PEC audit-grade IUSENTRA.",
            f"receipt_kind: {kind_label}",
            f"notification_id: {notification_id}",
            f"sent_message_id: {original_message_id}",
            f"recipient_pec: {recipient_pec}",
            f"pec_audit_message_id: {message_id}",
        ]
        note = "\n".join(line for line in note_lines if line and not line.endswith(": "))
        existing_doc = next(
            (
                doc
                for doc in list(getattr(fascicolo, "documenti", []) or [])
                if marker in str(getattr(doc, "note", "") or "")
                or clean_text(getattr(doc, "msg_id_portale", ""), 240) == clean_text(message_id, 240)
            ),
            None,
        )
        if existing_doc is None:
            document = manager.aggiungi_documento(
                fascicolo_id,
                f"{subject}.eml" if not subject.casefold().endswith(".eml") else subject,
                TipoDocumento.NOTIFICA,
                raw,
                note=note,
                tags=[
                    tag
                    for tag in [
                        "notifica-legale",
                        "pec",
                        kind_label.casefold(),
                        f"notifica-id:{notification_id}" if notification_id else "",
                    ]
                    if tag
                ],
                data_documento=clean_text(profile.get("occurred_at"), 40)[:10] or date.today().isoformat(),
                caricato_da=actor,
                fonte_documento="PEC_AUDIT_NOTIFICATION_RECEIPT",
                nome_originale=f"{subject}.eml" if not subject.casefold().endswith(".eml") else subject,
                nome_archivio=self._safe_eml_archive_name(subject),
                hash_contenuto_sha256=clean_text(row.get("mime_sha256"), 80),
                msg_id_portale=message_id,
                salvataggio_mirato=True,
            )
        else:
            document = existing_doc

        document_id = clean_text(getattr(document, "id", ""), 80)
        activity_exists = any(marker in str(getattr(activity, "note", "") or "") for activity in list(getattr(fascicolo, "attivita", []) or []))
        if not activity_exists:
            title = {
                ReceiptKind.RAC: "Ricevuta di accettazione notifica L. 53/1994",
                ReceiptKind.RDAC: "Ricevuta completa di avvenuta consegna notifica L. 53/1994",
                ReceiptKind.FAILURE: "Mancata consegna notifica L. 53/1994",
            }.get(kind, "Ricevuta notifica L. 53/1994")
            manager.aggiungi_attivita(
                fascicolo_id,
                TipoAttivita.NOTIFICA,
                clean_text(profile.get("occurred_at"), 40)[:10] or date.today().isoformat(),
                title,
                descrizione=subject,
                note=note,
                email_oggetto=subject,
                id_documento=document_id,
                esito=EsitoAttivita.SFAVOREVOLE if kind == ReceiptKind.FAILURE else EsitoAttivita.FAVOREVOLE,
                avvocato=actor,
            )
        return {
            "ok": True,
            "fascicolo_id": fascicolo_id,
            "document_id": document_id,
            "document_name": clean_text(getattr(document, "nome", ""), 500),
            "activity_created": not activity_exists,
        }

    def reconcile_legal_notification_receipt(
        self,
        message_id: str,
        *,
        actor: str = "pec-notification-receipt",
        expected_presidio_id: str | None = None,
    ) -> dict[str, Any]:
        try:
            with self.connect() as conn:
                row = self.get_message_row(conn, message_id)
                parsed_row = self.latest_parsed_row(conn, message_id)
                report = self.latest_report(conn, message_id)
            if parsed_row is None or not report:
                return {"ok": True, "skipped": True, "reason": "report_non_disponibile"}
            parsed = json.loads(str(parsed_row["parsed_json"] or "{}"))
            profile = self._notification_receipt_profile(parsed, report)
            if profile.get("skipped"):
                return {"ok": True, "skipped": True, "reason": profile.get("reason") or "ricevuta_non_notifica"}
            if not profile.get("original_message_id"):
                return {"ok": False, "skipped": True, "reason": "message_id_originario_ricevuta_mancante", "profile": profile}

            repo = NotificationPresidioRepository(self.db_path, tenant_id=self.tenant_id)
            try:
                reconciler = PecNotificationReconciler(repo)
                envelope = NotificationReceiptEnvelope(
                    kind=profile["kind"],
                    message_id=profile.get("message_id_header") or message_id,
                    original_message_id=profile["original_message_id"],
                    recipient_address=profile.get("recipient_address") or "",
                    occurred_at=profile.get("occurred_at") or iso_now(),
                    eml_sha256=clean_text(row["mime_sha256"], 80),
                    source_id=message_id,
                    source_locator=f"PEC_AUDIT:{message_id}",
                    failure_reason=profile.get("subject") or "",
                    metadata={
                        "notification_id": profile.get("notification_id") or "",
                        "subject": profile.get("subject") or "",
                        "receipt_type": profile.get("receipt_type") or "",
                        "event_type": profile.get("event_type") or "",
                    },
                )
                reconciliation = reconciler.process(envelope, actor=actor, expected_presidio_id=expected_presidio_id)
                if not reconciliation.get("matched"):
                    return {"ok": True, "matched": False, "reconciliation": reconciliation, "profile": profile}
                presidio = repo.get_presidio(str(reconciliation.get("presidioId") or ""))
                fascicolo_result = self._save_notification_receipt_to_fascicolo(
                    message_id=message_id,
                    presidio=presidio,
                    profile=profile,
                    actor=actor,
                )
                document_role = {
                    ReceiptKind.RAC: DocumentRole.RAC,
                    ReceiptKind.RDAC: DocumentRole.RDAC,
                    ReceiptKind.FAILURE: DocumentRole.DELIVERY_FAILURE,
                }.get(profile["kind"], DocumentRole.RAC)
                if fascicolo_result.get("document_id"):
                    repo.upsert_document(
                        str(reconciliation.get("presidioId") or ""),
                        {
                            "document_role": document_role.value,
                            "fascicolo_document_id": fascicolo_result["document_id"],
                            "content_sha256": clean_text(row["mime_sha256"], 80),
                            "outer_sha256": clean_text(row["mime_sha256"], 80),
                            "original_filename": self._notification_receipt_display_subject(profile) + ".eml",
                            "authoritative": True,
                        },
                    )
                with self.connect() as audit_conn:
                    self.append_audit(
                        audit_conn,
                        action="pec.notification_receipt.reconciled",
                        resource_type="pec_message",
                        resource_id=message_id,
                        payload={
                            "presidio_id": reconciliation.get("presidioId"),
                            "recipient_id": reconciliation.get("recipientId"),
                            "kind": profile["kind"].value,
                            "notification_id": profile.get("notification_id") or "",
                            "fascicolo": fascicolo_result,
                        },
                        actor=actor,
                    )
                return {
                    "ok": True,
                    "matched": True,
                    "reconciliation": reconciliation,
                    "fascicolo": fascicolo_result,
                    "profile": {
                        key: (value.value if isinstance(value, ReceiptKind) else value)
                        for key, value in profile.items()
                    },
                }
            finally:
                repo.close()
        except Exception as exc:
            return {"ok": False, "skipped": False, "reason": clean_text(exc, 500)}

    def validate_message(self, message_id: str, *, actor: str = "pec-validator") -> dict[str, Any]:
        with self.connect() as conn:
            parsed_row = self.latest_parsed_row(conn, message_id)
            if parsed_row is None:
                raise KeyError("JSON PEC non ancora disponibile.")
            parsed = json.loads(parsed_row["parsed_json"])
            attachments = _allegati_della_causa(parsed, self.attachment_rows(conn, message_id, parsed_row["id"]))
            report = build_validation_report(parsed, attachments)
            result = self._insert_validation_report(
                conn,
                message_id=message_id,
                parsed_version_id=str(parsed_row["id"]),
                report=report,
                actor=actor,
            )
            if parsed.get("sdi_receipts"):
                self.enqueue_job(conn, "sdi_receipt", message_id=message_id, priority=44, actor=actor)
                return {**result, "sdi_receipt_acquisition": "queued"}
            self._persist_legal_event_understanding(
                conn,
                message_id=message_id,
                parsed_version_id=str(parsed_row["id"]),
                parsed=parsed,
                report=report,
                actor=actor,
                attachments=attachments,
            )
            self.enqueue_job(conn, "link", message_id=message_id, priority=45, actor=actor)
        result["notification_presidia"] = self.materialize_legal_notification_candidates(
            message_id=message_id,
            actor=actor,
        )
        result["notification_receipt_automation"] = self.reconcile_legal_notification_receipt(
            message_id,
            actor=actor,
        )
        result["pagopa_receipt_automation"] = self.reconcile_pagopa_payment_receipt(
            message_id,
            actor=actor,
        )
        return result

    _PAGOPA_RT_MAX_BYTES = 2 * 1024 * 1024
    _PAGOPA_RG_PATTERN = re.compile(r"(?:R\.?\s?G\.?[A-Z\.]*\s*(?:n\.?\s*)?)?(\d{1,7})\s*/\s*(20\d{2})")

    def _pagopa_match_fascicolo_da_causale(self, manager: Any, causale: str) -> str:
        """Match del fascicolo dal numero di ruolo nella causale della RT.

        La causale dei pagamenti PST contiene di norma il riferimento RG
        (es. "Contributo unificato RG 1234/2024"): match esatto su
        numero_rg/anno_rg, e solo se unico (fail-closed: ambiguo → nessun
        aggancio automatico).
        """

        candidati: set[str] = set()
        for numero, anno in self._PAGOPA_RG_PATTERN.findall(causale or ""):
            try:
                fascicoli = [
                    f for f in manager.tutti()
                    if str(getattr(f, "numero_rg", "") or "").strip() == numero
                    and str(getattr(f, "anno_rg", "") or "").strip() == anno
                ]
            except Exception:
                return ""
            candidati.update(str(getattr(f, "id", "") or "") for f in fascicoli)
        candidati.discard("")
        return next(iter(candidati)) if len(candidati) == 1 else ""

    def _pagopa_match_fascicolo_da_iuv(self, manager: Any, iuv_list: list[str]) -> str:
        from pct.pagamenti_giustizia_registro import fascicolo_dell_avviso

        try:
            fascicoli = list(manager.tutti())
        except Exception:
            return ""
        trovati = {fascicolo_dell_avviso(fascicoli, iuv) for iuv in iuv_list if iuv}
        trovati.discard("")
        return next(iter(trovati)) if len(trovati) == 1 else ""

    def reconcile_pagopa_payment_receipt(
        self,
        message_id: str,
        *,
        actor: str = "pec-pagopa-rt",
    ) -> dict[str, Any]:
        """Archivia nel fascicolo le Ricevute Telematiche pagoPA arrivate via posta.

        Percorso conforme alle regole PST: nessun download autonomo dal portale;
        se la RT.xml (schema ministeriale PagamentiTelematiciGiustizia) arriva
        come allegato di un messaggio gia' acquisito dal presidio, viene
        verificata e archiviata nel fascicolo collegato (o agganciato per RG
        dalla causale, solo se il match e' univoco). Idempotente per hash.
        """

        try:
            from pct.pagamenti_giustizia import parse_rt

            with self.connect() as conn:
                try:
                    _ctx, payloads = self._attachment_payloads_for_message(conn, message_id)
                except Exception:
                    return {"ok": True, "skipped": True, "reason": "messaggio_non_disponibile"}
                link = self.latest_link(conn, message_id)

            ricevute: list[tuple[AttachmentPayload, Any]] = []
            for item in payloads:
                nome = str(item.filename or "").casefold()
                if not nome.endswith((".xml", ".xml.p7m")):
                    continue
                if not item.data or len(item.data) > self._PAGOPA_RT_MAX_BYTES:
                    continue
                try:
                    rt = parse_rt(item.data)
                except Exception:
                    rt = None
                if rt is not None:
                    ricevute.append((item, rt))
            if not ricevute:
                return {"ok": True, "skipped": True, "reason": "nessuna_rt_pagopa"}

            if not self.fascicoli_db_path:
                return {"ok": True, "skipped": True, "reason": "fascicoli_non_configurati"}
            from pct.fascicoli import GestioneFascicoli, TipoDocumento

            manager = GestioneFascicoli(
                db_path=str(self.fascicoli_db_path),
                documents_dir=str(self.fascicoli_docs_path or self.fascicoli_db_path.parent / "documenti"),
                studio_db=self._studio_db_for_data_path(self.fascicoli_db_path),
            )
            fascicolo_id = clean_text((link or {}).get("fascicolo_id"), 120)
            if not fascicolo_id:
                fascicolo_id = self._pagopa_match_fascicolo_da_causale(
                    manager,
                    " ".join(rt.causale for _item, rt in ricevute),
                )
            if not fascicolo_id:
                # Ricevuta pagata prima dell'iscrizione a ruolo: la causale non ha ancora l'RG,
                # ma lo IUV è quello dell'avviso generato nel fascicolo (match univoco o nessuno).
                fascicolo_id = self._pagopa_match_fascicolo_da_iuv(manager, [rt.iuv for _item, rt in ricevute])
            if not fascicolo_id:
                return {
                    "ok": True,
                    "skipped": True,
                    "reason": "fascicolo_non_determinabile",
                    "ricevute": len(ricevute),
                }
            fascicolo = manager.get(fascicolo_id)
            if fascicolo is None:
                return {"ok": True, "skipped": True, "reason": "fascicolo_non_trovato"}

            note_esistenti = " \n ".join(
                str(getattr(doc, "note", "") or "")
                for doc in list(getattr(fascicolo, "documenti", []) or [])
            )
            archiviate: list[dict[str, Any]] = []
            gia_presenti = 0
            for item, rt in ricevute:
                digest = sha256_bytes(item.data)
                marker = f"IUSENTRA_PAGOPA_RT:{digest[:16]}"
                if marker in note_esistenti:
                    gia_presenti += 1
                    continue
                nota = "\n".join(
                    [
                        marker,
                        "Fonte: presidio PEC audit-grade IUSENTRA (ricevuta pagoPA in ingresso).",
                        f"esito: {rt.esito_label}",
                        f"importo: {rt.importo_totale:.2f} EUR",
                        f"iuv: {rt.iuv or 'n.d.'}",
                        f"data_ricevuta: {rt.data_ricevuta or 'n.d.'}",
                        f"pec_audit_message_id: {message_id}",
                    ]
                )
                try:
                    documento = manager.aggiungi_documento(
                        fascicolo_id,
                        str(item.filename or "RT.xml"),
                        TipoDocumento.ALLEGATO,
                        item.data,
                        note=nota,
                        tags=["pagopa", "ricevuta-pagamento", "pagamenti-giustizia"],
                        data_documento=clean_text(rt.data_ricevuta, 10) or date.today().isoformat(),
                        caricato_da=actor,
                        fonte_documento="PAGOPA_RT_PEC",
                        hash_contenuto_sha256=digest,
                        msg_id_portale=message_id,
                    )
                except Exception as exc:
                    archiviate.append({"filename": item.filename, "ok": False, "error": clean_text(exc, 200)})
                    continue
                archiviate.append(
                    {
                        "filename": item.filename,
                        "ok": True,
                        "document_id": clean_text(getattr(documento, "id", ""), 80),
                        "esito": rt.esito_label,
                        "importo": round(rt.importo_totale, 2),
                        "iuv": rt.iuv,
                        "pagamento_eseguito": rt.pagamento_eseguito,
                    }
                )
            if archiviate:
                with self.connect() as audit_conn:
                    self.append_audit(
                        audit_conn,
                        action="pec.pagopa_rt.archived",
                        resource_type="pec_message",
                        resource_id=message_id,
                        payload={"fascicolo_id": fascicolo_id, "ricevute": archiviate},
                        actor=actor,
                    )
            return {
                "ok": True,
                "skipped": False,
                "fascicolo_id": fascicolo_id,
                "archiviate": archiviate,
                "gia_presenti": gia_presenti,
            }
        except Exception as exc:
            return {"ok": False, "skipped": False, "reason": clean_text(exc, 500)}

    def refresh_validation_reports(
        self,
        *,
        actor: str = "pec-maintenance",
        limit: int = 0,
        refresh_ocr: bool = True,
        batch_size: int = 25,
    ) -> dict[str, Any]:
        """Rigenera i report PEC già acquisiti con le regole correnti.

        Serve quando cambiano classificazione giuridica, estrazione OCR o filtri
        dei link: la UI e Lex devono leggere l'ultimo report corretto, non un
        JSON storico ormai superato.
        """

        checked = 0
        updated = 0
        errors: list[str] = []
        materialize_message_ids: list[str] = []
        batch_limit = max(1, min(int(batch_size or 25), 100))
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id FROM pec_messages
                WHERE tenant_id=?
                ORDER BY received_at DESC, ingested_at DESC
                """,
                (self.tenant_id,),
            ).fetchall()
            for row in rows:
                if limit and checked >= int(limit):
                    break
                message_id = str(row["id"] or "")
                checked += 1
                try:
                    parsed_row = self.latest_parsed_row(conn, message_id)
                    if parsed_row is None:
                        errors.append(f"{message_id}: JSON PEC non ancora disponibile.")
                        continue
                    parsed = json.loads(parsed_row["parsed_json"])
                    parsed_id = str(parsed_row["id"])
                    latest_report = self.latest_report(conn, message_id)
                    needs_remote_hearing_pdf_refresh = _remote_hearing_needs_pdf_link_refresh(latest_report)
                    # Una nuova regola giuridica deve poter rileggere i dati
                    # già estratti senza riaprire migliaia di ZIP/PDF e senza
                    # trattenere il lock SQLite durante OCR. Il recupero OCR
                    # resta esplicito per i casi in cui si sta davvero
                    # riparando estrazione o collegamenti audiovisivi.
                    if refresh_ocr and (
                        self._stale_zip_ocr_rows(conn, message_id, parsed_id)
                        or needs_remote_hearing_pdf_refresh
                    ):
                        self._refresh_ocr_for_message_on_connection(
                            conn,
                            message_id,
                            actor=actor,
                            action=(
                                "pec.attachments.remote_hearing_pdf_links_repaired"
                                if needs_remote_hearing_pdf_refresh
                                else "pec.attachments.ocr_repaired"
                            ),
                        )
                    attachments = _allegati_della_causa(parsed, self.attachment_rows(conn, message_id, parsed_id))
                    report = build_validation_report(parsed, attachments)
                    self._insert_validation_report(
                        conn,
                        message_id=message_id,
                        parsed_version_id=parsed_id,
                        report=report,
                        actor=actor,
                        action="pec.validation.refreshed",
                    )
                    self._persist_legal_event_understanding(
                        conn,
                        message_id=message_id,
                        parsed_version_id=parsed_id,
                        parsed=parsed,
                        report=report,
                        actor=actor,
                        attachments=attachments,
                    )
                    materialize_message_ids.append(message_id)
                    updated += 1
                except Exception as exc:
                    errors.append(f"{message_id}: {exc}")
                if checked % batch_limit == 0:
                    # Rilascia periodicamente il lock di scrittura: la
                    # riclassificazione giuridica dell'archivio non deve
                    # rallentare PEC, Agenda o notifiche mentre prosegue.
                    conn.commit()
        presidia = {"checked": 0, "created": 0, "existing": 0, "skipped": 0, "warnings": [], "errors": []}
        for item_message_id in materialize_message_ids:
            report = self.materialize_legal_notification_candidates(
                message_id=item_message_id,
                actor=actor,
            )
            for key in ("checked", "created", "existing", "skipped"):
                presidia[key] += int(report.get(key) or 0)
            if report.get("warnings"):
                presidia["warnings"].extend(list(report.get("warnings") or []))
            if report.get("errors"):
                presidia["errors"].extend(list(report.get("errors") or []))
        errors.extend(str(item) for item in presidia["errors"][:20])
        return {"ok": not errors, "checked": checked, "updated": updated, "notification_presidia": presidia, "errors": errors[:20]}

    def _fascicoli_candidates(self, parsed: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        if not self.fascicoli_db_path:
            return {"rg": [], "parties": [], "office": "", "keywords": []}, []
        try:
            from pct.fascicoli import GestioneFascicoli

            manager = GestioneFascicoli(
                db_path=str(self.fascicoli_db_path),
                documents_dir=str(self.fascicoli_docs_path or self.fascicoli_db_path.parent / "documenti"),
                studio_db=self._studio_db_for_data_path(self.fascicoli_db_path),
                carica_tutto=False,
            )
            lookup = getattr(manager, "dati_collegamento_pec", None)
            fascicoli = lookup() if lookup else manager.tutti(archiviati=True)
        except Exception:
            return {"rg": [], "parties": [], "office": "", "keywords": []}, []
        clients_by_id: dict[str, dict[str, Any]] = {}
        if getattr(manager, "_studio_db", None) is not None:
            client_rows = manager._studio_db.fetchall_readonly("SELECT id, codice_fiscale FROM clienti")
            clients_by_id = {str(row["id"]): dict(row) for row in client_rows}
        headers = parsed.get("headers") or {}
        fields = parsed.get("fields") or {}
        body = parsed.get("body") or {}
        profile = parsed.get("procedural_profile") if isinstance(parsed.get("procedural_profile"), dict) else {}
        if profile.get("cliente"):
            attachment_hashes = list(dict.fromkeys(str(item.get("sha256") or "") for item in parsed.get("attachments", []) if isinstance(item, dict) and item.get("sha256")))[:20]
            if attachment_hashes:
                placeholders = ",".join("?" for _ in attachment_hashes)
                with self.connect() as identity_conn:
                    document_rows = identity_conn.execute(
                        f"SELECT DISTINCT a.filename, a.sha256, substr(a.ocr_text, 1, 24000) AS text FROM pec_attachments a JOIN pec_messages m ON m.id=a.message_id WHERE m.tenant_id=? AND a.sha256 IN ({placeholders}) AND a.ocr_text IS NOT NULL LIMIT 20",
                        (self.tenant_id, *attachment_hashes),
                    ).fetchall()
                profile = client_tax_code_from_documents(profile, [dict(row) for row in document_rows])
        rg = list(parsed.get("rg_candidates") or [])
        for value in (
            profile.get("numero_rg"),
            profile.get("rg"),
            profile.get("numero_ruolo"),
        ):
            value_text = clean_text(value, 80)
            if value_text and value_text not in rg:
                rg.append(value_text)
        rg_certificato = clean_text(profile.get("numero_ruolo_certificato"), 80)
        if rg_certificato and rg_certificato not in rg:
            rg.insert(0, rg_certificato)
        sender_field = (fields.get("mittente") or {}).get("value") or {}
        parties = [
            clean_text(sender_field.get("name") if isinstance(sender_field, dict) else ""),
            clean_text(sender_field.get("email") if isinstance(sender_field, dict) else ""),
        ]
        parties.extend(_profile_party_values(profile))
        # Gli indirizzi di trasporto della PEC non sono parti processuali: se
        # restano nei seed sporcano il punteggio e le motivazioni.
        parties = [
            party
            for party in parties
            if not any(
                marker in party.lower()
                for marker in ("posta-certificata@", "postacert", "giustiziacert.it", "per conto di:", "legalmail.it")
            )
        ]
        text = " ".join([str(headers.get("subject") or ""), str(body.get("text") or ""), str(body.get("html_text") or "")])
        office_match = re.search(r"\b(?:tribunale|corte|giudice di pace)\s+di\s+([A-Za-zÀ-ÿ' ]{3,40})", text, re.I)
        office = clean_text(profile.get("ufficio") or (office_match.group(0) if office_match else ""))
        keywords = [item.lower() for item in re.findall(r"\b[A-Za-zÀ-ÿ]{5,}\b", text)[:40]]
        parties = list(dict.fromkeys(item for item in parties if item))
        # Chi scrive e' un ufficio giudiziario su dominio ministeriale, e porta
        # un atto del procedimento? Allora il numero di ruolo che cita non e'
        # un indizio raccolto da un testo qualunque.
        ufficio_mittente = ufficio_giudiziario_mittente(parsed)
        atto_processuale = profilo_processuale_presente(parsed)
        pec_receipt = parsed.get("pec_receipt") if isinstance(parsed.get("pec_receipt"), dict) else {}
        receipt_original_message_id = _canonical_message_id_value(pec_receipt.get("original_message_id"))
        receipt_original_key = _normalised_message_id_value(receipt_original_message_id)
        correlation = build_pct_deposit_correlation(parsed)
        receipt_idbusta = clean_text(correlation.get("idbusta") or "", 180)
        receipt_source_message_id = _canonical_message_id_value(
            correlation.get("source_message_id") or ""
        )
        receipt_stage = detect_pct_deposit_stage(parsed).get("id")
        esito_finale_xml = esito_finale_xml_pec(
            parsed.get("procedural_profile") or {}, parsed.get("pct_deposit_receipt") or {}, receipt_stage, correlation,
        )
        if not receipt_source_message_id and receipt_stage == "accettazione_pec":
            receipt_source_message_id = _canonical_message_id_value(pec_receipt.get("daticert_message_id"))
        receipt_source_key = _normalised_message_id_value(receipt_source_message_id)
        provider_message_id = _canonical_message_id_value(headers.get("message_id"))
        receipt_recipient = _normalised_email_address(pec_receipt.get("recipient_address"))
        idbusta_match_allowed = receipt_stage in {
            "accettazione_deposito",
            "intervento_cancelleria",
            "rifiuto_deposito",
        }
        seeds = {
            "rg": rg,
            "parties": parties,
            "office": office,
            "client_tax_code_state": profile.get("codice_fiscale_cliente_stato") or "non_presente_nella_fonte",
            "client_tax_code_evidence": profile.get("codice_fiscale_cliente_evidenze") or [],
            "keywords": keywords[:12],
            "ufficio_mittente": ufficio_mittente,
            "atto_processuale": atto_processuale,
            "receipt_original_message_id": receipt_original_message_id,
            "receipt_idbusta": receipt_idbusta,
            "receipt_recipient": receipt_recipient,
            "receipt_stage": receipt_stage,
        }
        candidates: list[dict[str, Any]] = []
        for fascicolo in fascicoli:
            exact_for_fascicolo: list[dict[str, Any]] = []
            for deposito in list(getattr(fascicolo, "depositi_pct", []) or []):
                sent_message_id = _deposit_original_message_id(deposito)
                sent_message_key = _normalised_message_id_value(sent_message_id)
                deposito_idbusta = clean_text(
                    getattr(deposito, "id_deposito_esterno", "") or "",
                    180,
                )
                matched_by: list[str] = []
                reasons: list[str] = []
                if receipt_original_key and sent_message_key and receipt_original_key == sent_message_key:
                    matched_by.append("message_id")
                    reasons.append("Message-ID del deposito coincidente")
                if (
                    idbusta_match_allowed
                    and receipt_idbusta
                    and deposito_idbusta
                    and receipt_idbusta == deposito_idbusta
                ):
                    matched_by.append("idbusta_finale")
                    reasons.append("IDBUSTA finale del deposito coincidente")
                certified_receipt_chain = bool(
                    receipt_stage
                    in {
                        "accettazione_pec",
                        "esito_controlli_deposito",
                        "accettazione_deposito",
                        "intervento_cancelleria",
                        "rifiuto_deposito",
                    }
                    and receipt_source_key
                    and receipt_source_key in _deposit_receipt_message_ids(deposito)
                )
                if certified_receipt_chain:
                    matched_by.append("certified_receipt_chain")
                    reasons.append("Message-ID certificato richiamato dalla ricevuta precedente")
                if matched_by:
                    deposit_recipient = _normalised_email_address(
                        getattr(deposito, "pec_destinatario", "") or ""
                    )
                    recipient_conflict = bool(
                        not certified_receipt_chain
                        and receipt_recipient
                        and deposit_recipient
                        and receipt_recipient != deposit_recipient
                    )
                    exact_for_fascicolo.append(
                        {
                            "id": str(getattr(fascicolo, "id", "")),
                            "title": clean_text(getattr(fascicolo, "titolo", ""), 120),
                            "number": clean_text(getattr(fascicolo, "numero", "")),
                            "rg": _fascicolo_rg_display(fascicolo),
                            "score": 1.0,
                            "reasons": reasons,
                            "exact_receipt_reference": not recipient_conflict,
                            "exact_receipt_reference_conflict": recipient_conflict,
                            "deposito_id": clean_text(getattr(deposito, "id", "") or "", 120),
                            "original_message_id": sent_message_id,
                            "provider_message_id": provider_message_id,
                            "source_message_id": receipt_source_message_id,
                            "idbusta": receipt_idbusta or deposito_idbusta,
                            "recipient": receipt_recipient,
                            "matched_by": matched_by,
                        }
                    )
            if exact_for_fascicolo:
                candidates.extend(exact_for_fascicolo)
                continue
            profilo_identita = {**profile, "numero_ruolo_certificato": esito_finale_xml["numero_ruolo"]} if esito_finale_xml else profile
            identity = case_identity_evidence(profilo_identita, fascicolo, clients_by_id.get(str(getattr(fascicolo, "id_cliente", ""))))
            esito_identifica = bool(esito_finale_xml and identity["rg_match"] and identity["office_match"]
                                   and not identity["conflicts"])
            score = 0.0
            reasons: list[str] = []
            fasc_rg = ""
            numero_rg = clean_text(getattr(fascicolo, "numero_rg", ""))
            anno_rg = clean_text(getattr(fascicolo, "anno_rg", ""))
            if numero_rg and anno_rg:
                fasc_rg = f"{numero_rg}/{anno_rg}"
            elif numero_rg:
                fasc_rg = numero_rg
            if fasc_rg and rg_certificato and _rg_equivalenti(rg_certificato, fasc_rg) and identity["office_match"] and not identity["conflicts"]:
                # Corrispondenza con il numero di ruolo certificato dall'ufficio:
                # Il ruolo identifica il procedimento soltanto nello stesso ufficio.
                score += 0.82
                reasons.append("RG certificato dall'XML ministeriale")
            elif fasc_rg and any(_rg_equivalenti(candidate, fasc_rg) for candidate in rg):
                ufficio_fascicolo = _solo_lettere(getattr(fascicolo, "tribunale", ""))
                ufficio_coincide = bool(
                    ufficio_mittente
                    and ufficio_fascicolo
                    and (ufficio_mittente in ufficio_fascicolo or ufficio_fascicolo in ufficio_mittente)
                )
                if ufficio_coincide and atto_processuale:
                    # Il numero di ruolo citato dall'ufficio che tiene quel
                    # procedimento, su dominio ministeriale e dentro un atto:
                    # e' l'identificativo del procedimento, non un indizio.
                    # Tre prove indipendenti — RG, ufficio, atto — e nessuna
                    # delle tre da sola basta.
                    score += 0.82
                    reasons.append("RG citato dall'ufficio giudiziario del fascicolo")
                else:
                    score += 0.58
                    reasons.append("RG coincidente")
            party_text = " ".join(
                clean_text(getattr(fascicolo, attr, ""))
                for attr in ("nome_cliente", "controparte", "attore_principale", "oggetto", "titolo")
            ).lower()
            party_hits = [party for party in parties if party and party.lower() in party_text]
            if party_hits:
                score += min(0.24, 0.12 * len(party_hits))
                reasons.append("parte o mittente compatibile")
            office_text = clean_text(getattr(fascicolo, "tribunale", "")).lower()
            if office and office_text and (office.lower() in office_text or office_text in office.lower()):
                score += 0.1
                reasons.append("ufficio compatibile")
            keyword_hits = sorted({kw for kw in keywords if len(kw) >= 6 and kw in party_text})
            if keyword_hits:
                score += min(0.12, 0.03 * len(keyword_hits))
                reasons.append("parole chiave comuni")
            if score or esito_identifica:
                candidates.append(
                    {
                        "id": str(getattr(fascicolo, "id", "")),
                        "title": clean_text(getattr(fascicolo, "titolo", ""), 120),
                        "number": clean_text(getattr(fascicolo, "numero", "")),
                        "rg": fasc_rg,
                        "identity_evidence": identity,
                        "identity_conflicts": identity["conflicts"],
                        "score": 1.0 if esito_identifica else round(min(score, 1.0), 3),
                        "esito_ministeriale_identifica_fascicolo": esito_identifica,
                        "reasons": reasons,
                    }
                )
        candidates.sort(
            key=lambda item: (bool(item.get("exact_receipt_reference")), bool(item.get("esito_ministeriale_identifica_fascicolo")),
                              not bool(item.get("identity_conflicts")), float(item["score"])),
            reverse=True,
        )
        # Ruolo, cliente e ufficio su tutti i fascicoli (non solo i primi cinque candidati): l'unicità si
        # verifica sull'intero archivio. L'esito resta nei seeds del collegamento, come prova.
        try:
            seeds["collegamento_certo"] = cerca_collegamento_certo(parsed, fascicoli, profilo=profile, clienti=clients_by_id)
        except Exception as exc:  # fail-closed: senza verifica resta la decisione ordinaria
            seeds["collegamento_certo"] = {"fascicolo_id": "", "motivo": "verifica_non_eseguita", "errore": type(exc).__name__}
        return seeds, candidates[:5]

    def _upsert_pct_deposit_from_report(
        self,
        message_id: str,
        *,
        parsed: dict[str, Any],
        report: dict[str, Any],
        attachments: list[dict[str, Any]],
        fascicolo_id: str,
        actor: str,
    ) -> dict[str, Any]:
        if not self.fascicoli_db_path or not fascicolo_id:
            return {"ok": False, "skipped": True, "reason": "fascicolo_non_collegato"}
        if str(report.get("event_type") or "") != "pct_deposito":
            return {"ok": False, "skipped": True, "reason": "evento_non_deposito_pct"}
        lifecycle = report.get("deposit_lifecycle") if isinstance(report.get("deposit_lifecycle"), dict) else {}
        if not lifecycle:
            return {"ok": False, "skipped": True, "reason": "lifecycle_assente"}
        archive_reference: dict[str, Any] = {}
        try:
            with self.connect() as conn:
                message_row = conn.execute(
                    "SELECT metadata_json FROM pec_messages WHERE tenant_id=? AND id=?",
                    (self.tenant_id, message_id),
                ).fetchone()
            message_metadata = json.loads(message_row["metadata_json"] or "{}") if message_row else {}
            candidate_reference = message_metadata.get("archive_receipt_reference")
            if isinstance(candidate_reference, dict):
                archive_reference = dict(candidate_reference)
        except (sqlite3.Error, TypeError, ValueError):
            archive_reference = {}
        reference_deposito_id = clean_text(archive_reference.get("deposito_id") or "", 120)
        correlation = lifecycle.get("correlation") if isinstance(lifecycle.get("correlation"), dict) else {}
        if not correlation:
            correlation = build_pct_deposit_correlation(parsed)
        if (correlation.get("manual_review") or not correlation.get("key")) and not reference_deposito_id:
            return {"ok": False, "skipped": True, "reason": "correlazione_ambigua", "correlation": correlation}
        try:
            from pct.fascicoli import GestioneFascicoli

            manager = GestioneFascicoli(
                db_path=str(self.fascicoli_db_path),
                documents_dir=str(self.fascicoli_docs_path or self.fascicoli_db_path.parent / "documenti"),
                studio_db=self._studio_db_for_data_path(self.fascicoli_db_path),
            )
            fascicolo = manager.get(fascicolo_id)
        except Exception as exc:
            return {"ok": False, "skipped": True, "reason": f"fascicoli_non_disponibili: {exc}"}
        if not fascicolo:
            return {"ok": False, "skipped": True, "reason": "fascicolo_non_trovato"}

        state, esito_controlli = _pct_deposit_state_from_lifecycle(lifecycle)
        receipt_text = _render_pct_deposit_receipt_text(parsed, lifecycle, attachments)
        stage = lifecycle.get("current_stage") if isinstance(lifecycle.get("current_stage"), dict) else {}
        stage_id = str(stage.get("id") or "")
        receipt = lifecycle.get("receipt") if isinstance(lifecycle.get("receipt"), dict) else {}
        esito_finale_xml = esito_finale_xml_pec(
            parsed.get("procedural_profile") or {}, parsed.get("pct_deposit_receipt") or {}, stage_id, correlation,
        )
        official_rg_number, official_rg_year = _pct_split_numero_ruolo(
            receipt.get("numero_ruolo_certificato") or ""
        )
        idbusta = clean_text(correlation.get("idbusta") or "", 180)
        ref_id = clean_text(correlation.get("ref_id") or "", 180)
        external_id = idbusta or ref_id
        correlation_key = clean_text(correlation.get("key") or reference_deposito_id, 180)
        marker = f"PEC_DEPOSIT_CORRELATION:{correlation_key}"
        event_marker = f"PEC_DEPOSIT_EVENT:{message_id}:{stage_id}:{receipt.get('outcome_code') if receipt.get('outcome_code') is not None else ''}"
        deposito = None
        if reference_deposito_id:
            deposito = next(
                (
                    dep
                    for dep in (getattr(fascicolo, "depositi_pct", []) or [])
                    if clean_text(getattr(dep, "id", "") or "", 120) == reference_deposito_id
                ),
                None,
            )
            if deposito is None:
                return {
                    "ok": False,
                    "skipped": True,
                    "reason": "riferimento_deposito_fuori_fascicolo",
                    "deposito_id": reference_deposito_id,
                }
            reference_strategy = clean_text(archive_reference.get("strategy") or "", 80)
            reference_matches = {
                clean_text(item, 80)
                for item in list(archive_reference.get("matched_by") or [])
                if clean_text(item, 80)
            }
            if reference_strategy == "idbusta_finale" or "idbusta_finale" in reference_matches:
                reference_idbusta = clean_text(archive_reference.get("idbusta") or "", 180)
                deposito_idbusta = clean_text(
                    getattr(deposito, "id_deposito_esterno", "") or "",
                    180,
                )
                if not reference_idbusta or reference_idbusta != deposito_idbusta:
                    return {
                        "ok": False,
                        "skipped": True,
                        "reason": "riferimento_idbusta_non_coincidente",
                        "deposito_id": reference_deposito_id,
                    }
            elif reference_strategy == "certified_receipt_chain":
                source_key = _normalised_message_id_value(archive_reference.get("source_message_id"))
                if not source_key or source_key not in _deposit_receipt_message_ids(deposito):
                    return {
                        "ok": False,
                        "skipped": True,
                        "reason": "riferimento_catena_ricevute_non_coincidente",
                        "deposito_id": reference_deposito_id,
                    }
            else:
                reference_original = _normalised_message_id_value(
                    archive_reference.get("original_message_id") or ""
                )
                sent_original = _normalised_message_id_value(
                    _deposit_original_message_id(deposito)
                )
                if not reference_original or not sent_original or reference_original != sent_original:
                    return {
                        "ok": False,
                        "skipped": True,
                        "reason": "riferimento_message_id_non_coincidente",
                        "deposito_id": reference_deposito_id,
                    }
        if deposito is None:
            corrispondenze = []
            for dep in getattr(fascicolo, "depositi_pct", []) or []:
                esterno = clean_text(getattr(dep, "id_deposito_esterno", "") or "", 180)
                marcatori = set(str(getattr(dep, "note", "") or "").splitlines())
                stessa_busta = bool(idbusta and (idbusta == esterno or marker in marcatori))
                stesso_riferimento = bool(ref_id and (
                    ref_id == esterno or f"PEC_DEPOSIT_CORRELATION:refid:{ref_id}" in marcatori
                ))
                if stessa_busta or (stesso_riferimento and (not idbusta or esterno in {"", ref_id, idbusta})):
                    corrispondenze.append(dep)
                elif not idbusta and marker in marcatori:
                    corrispondenze.append(dep)
            if len(corrispondenze) > 1:
                return {"ok": False, "skipped": True, "reason": "piu_depositi_con_stesso_riferimento",
                        "fascicolo_id": fascicolo_id, "correlation": correlation}
            if corrispondenze:
                deposito = corrispondenze[0]
        if (
            deposito is None
            and list(getattr(fascicolo, "depositi_pct", []) or [])
            and stage_id != "deposito_da_ricondurre"
        ):
            profilo = parsed.get("procedural_profile") or {}
            identita = case_identity_evidence({**profilo, "numero_ruolo_certificato": esito_finale_xml.get("numero_ruolo")}, fascicolo)
            distinta = (
                esito_finale_xml and identita["rg_match"] and identita["office_match"] and not identita["conflicts"]
                and all(
                    dep.id_deposito_esterno and (not ref_id or ref_id != dep.id_deposito_esterno
                    and f"PEC_DEPOSIT_CORRELATION:refid:{ref_id}" not in dep.note.splitlines())
                    for dep in fascicolo.depositi_pct
                )
            )
            if not distinta:
                return {
                    "ok": False,
                    "skipped": True,
                    "reason": "ricevuta_senza_deposito_correlato",
                    "fascicolo_id": fascicolo_id,
                    "correlation": correlation,
                }
        if deposito is None and stage_id == "deposito_da_ricondurre" and lifecycle.get("requires_new_deposit") is False:
            try:
                with self.connect() as conn:
                    self.append_audit(
                        conn,
                        action="pec.deposit.not_created",
                        resource_type="pec_message",
                        resource_id=message_id,
                        payload={
                            "fascicolo_id": fascicolo_id,
                            "reason": "deposito_da_ricondurre_senza_nuovo_deposito",
                            "correlation": correlation,
                            "history_event": lifecycle.get("history_event") or {},
                        },
                        actor=actor,
                    )
            except Exception:
                pass
            return {
                "ok": True,
                "skipped": True,
                "reason": "deposito_da_ricondurre_senza_nuovo_deposito",
                "created": False,
                "fascicolo_id": fascicolo_id,
                "deposito_id": "",
                "state": state,
                "correlation": correlation,
            }

        data_accettazione = ""
        if stage_id == "accettazione_pec":
            from pct.pec_ricevute_archivio import verifica_ricevuta_storica

            try:
                with self.connect() as conn:
                    raw = self.get_message_row(conn, message_id)["original_mime"]
                ricevuta_firmata = verifica_ricevuta_storica(raw)
                if ricevuta_firmata.tipo == "accettazione":
                    data_accettazione = ricevuta_firmata.data.astimezone(ROME_TZ).isoformat()
            except (KeyError, ValueError, OSError, subprocess.SubprocessError):
                logging.getLogger(__name__).debug("Data di accettazione PEC non verificabile per %s", message_id)

        document_name = clean_text(
            correlation.get("document_name") or correlation.get("atto") or receipt.get("document_name") or "Deposito telematico PEC",
            260,
        )
        created = False
        if deposito is None:
            deposito = manager.aggiungi_esito_deposito(
                fascicolo_id,
                tipo_atto="DEPOSITO_PCT",
                pec_destinatario="",
                stato=state,
                messaggio=f"Deposito telematico: {document_name}",
                note=marker,
                registrato_da=actor,
                nome_atto_principale=document_name,
            )
            deposito.id_deposito_esterno = external_id
            deposito.fonte_portale = "PEC_PCT"
            deposito.servizio_portale = "PEC ricevute deposito"
            if esito_finale_xml:
                # Le ricevute finali attestano l'esito. Il timestamp dell'invio
                # si compila quando viene collegata l'accettazione del gestore.
                deposito.timestamp = ""
            created = True

        rg_note_lines: list[str] = []
        if (
            stage_id in {"accettazione_deposito", "intervento_cancelleria"}
            and official_rg_number
            and official_rg_year
        ):
            current_rg_display = _fascicolo_rg_display(fascicolo)
            current_rg_number, current_rg_year = _pct_split_numero_ruolo(current_rg_display)
            official_display = f"{official_rg_number}/{official_rg_year}"
            if (current_rg_number, current_rg_year) != (official_rg_number, official_rg_year):
                previous_display = current_rg_display or "non indicato"
                fascicolo.numero_rg = official_rg_number
                try:
                    fascicolo.anno_rg = int(official_rg_year)
                except ValueError:
                    fascicolo.anno_rg = 0
                rg_note_lines.append(
                    f"RG fascicolo aggiornato da EsitoAtto.xml: {official_display} (precedente: {previous_display})."
                )

        if _PCT_DEPOSIT_STATE_RANK.get(state, 0) >= _PCT_DEPOSIT_STATE_RANK.get(str(getattr(deposito, "stato", "") or ""), 0):
            deposito.stato = state
        deposito.tipo_atto = getattr(deposito, "tipo_atto", "") or "DEPOSITO_PCT"
        deposito.nome_atto_principale = getattr(deposito, "nome_atto_principale", "") or document_name
        deposito.messaggio = (
            getattr(deposito, "messaggio", "")
            or f"Deposito telematico: {document_name}"
        )
        if idbusta:
            deposito.id_deposito_esterno = idbusta
        elif not getattr(deposito, "id_deposito_esterno", "") and ref_id:
            deposito.id_deposito_esterno = ref_id
        if stage_id == "accettazione_pec":
            deposito.ricevuta_accettazione = _merge_text_once(getattr(deposito, "ricevuta_accettazione", ""), receipt_text)
        elif stage_id == "consegna_pec":
            deposito.ricevuta_consegna = _merge_text_once(getattr(deposito, "ricevuta_consegna", ""), receipt_text)
        elif stage_id == "esito_controlli_deposito":
            deposito.ricevuta_controlli_automatici = _merge_text_once(getattr(deposito, "ricevuta_controlli_automatici", ""), receipt_text)
            deposito.esito_controlli = esito_controlli or getattr(deposito, "esito_controlli", "")
        elif stage_id in {"accettazione_deposito", "intervento_cancelleria", "rifiuto_deposito"}:
            deposito.ricevuta_cancelleria = _merge_text_once(getattr(deposito, "ricevuta_cancelleria", ""), receipt_text)
            deposito.esito_controlli = esito_controlli or getattr(deposito, "esito_controlli", "")
        note_lines = [
            marker,
            event_marker,
            f"Evento PEC deposito: {receipt.get('occurred_at') or iso_now()} - {stage.get('label') or stage_id} - {lifecycle.get('final_state')}",
        ]
        if idbusta and ref_id:
            note_lines.append(f"PEC_DEPOSIT_CORRELATION:refid:{ref_id}")
        if lifecycle.get("requires_new_deposit") is False:
            note_lines.append("Nuovo deposito richiesto: no.")
        note_lines.extend(rg_note_lines)
        if data_accettazione and deposito.fonte_portale == "PEC_PCT":
            deposito.timestamp = data_accettazione
            note_lines.append(f"Accettazione del gestore PEC (daticert.xml): {data_accettazione}")
        deposito.note = _append_note_once(getattr(deposito, "note", ""), note_lines)
        from pct.fascicoli import EsitoAttivita

        for attivita in fascicolo.attivita:
            if attivita.id_deposito_pct != deposito.id:
                continue
            if data_accettazione and deposito.fonte_portale == "PEC_PCT":
                attivita.data = data_accettazione[:10]
            elif created and not deposito.timestamp and receipt.get("occurred_at"):
                attivita.data = str(receipt["occurred_at"])[:10]
            if deposito.stato == "ACCETTATO_CANCELLERIA" and attivita.esito == EsitoAttivita.IN_ATTESA:
                attivita.esito = EsitoAttivita.FAVOREVOLE
                attivita.descrizione = f"Atto: {deposito.nome_atto_principale}. Deposito accettato dalla cancelleria."
        try:
            fascicolo.modificato_il = datetime.now().isoformat()
            manager._salva()
        except Exception as exc:
            return {"ok": False, "skipped": False, "reason": f"salvataggio_fascicolo_fallito: {exc}"}
        try:
            with self.connect() as conn:
                if created and esito_finale_xml:
                    riga = conn.execute(
                        "SELECT metadata_json FROM pec_messages WHERE tenant_id=? AND id=? AND linked_fascicolo_id=?",
                        (self.tenant_id, message_id, fascicolo_id),
                    ).fetchone()
                    metadati = _json_loads(riga["metadata_json"]) if riga else None
                    if isinstance(metadati, dict):
                        metadati["archive_receipt_reference"] = {
                            "fascicolo_id": fascicolo_id, "deposito_id": deposito.id,
                            "idbusta": idbusta, "source_message_id": correlation.get("source_message_id"),
                            "strategy": "idbusta_finale", "matched_by": ["idbusta_finale"],
                        }
                        conn.execute(
                            "UPDATE pec_messages SET metadata_json=? WHERE tenant_id=? AND id=? AND linked_fascicolo_id=?",
                            (canonical_json(metadati), self.tenant_id, message_id, fascicolo_id),
                        )
                self.append_audit(
                    conn,
                    action="pec.deposit.upserted",
                    resource_type="pec_message",
                    resource_id=message_id,
                    payload={
                        "fascicolo_id": fascicolo_id,
                        "deposito_id": getattr(deposito, "id", ""),
                        "created": created,
                        "state": getattr(deposito, "stato", ""),
                        "correlation": correlation,
                        "history_event": lifecycle.get("history_event") or {},
                    },
                    actor=actor,
                )
        except Exception:
            pass
        return {
            "ok": True,
            "created": created,
            "fascicolo_id": fascicolo_id,
            "deposito_id": getattr(deposito, "id", ""),
            "state": getattr(deposito, "stato", ""),
            "correlation": correlation,
        }

    def link_fascicolo(self, message_id: str, *, threshold: float = 0.78, actor: str = "pec-linker") -> dict[str, Any]:
        with self.connect() as conn:
            parsed_row = self.latest_parsed_row(conn, message_id)
            if parsed_row is None:
                raise KeyError("JSON PEC non ancora disponibile.")
            parsed = json.loads(parsed_row["parsed_json"])
            seeds, candidates = self._fascicoli_candidates(parsed)
            # «RG citato dall'ufficio giudiziario del fascicolo» non e' il caso
            # dell'RG nudo: vale solo quando il mittente e' l'ufficio di quel
            # procedimento su dominio ministeriale e il messaggio porta un atto.
            decisione = decidi_collegamento(candidates, threshold=threshold)
            # Ruolo, cliente e ufficio coincidenti con un solo fascicolo: collegamento certo (pct/pec_collegamento_certo).
            decisione = applica_collegamento_certo(decisione, seeds.get("collegamento_certo"))
            score = decisione["score"]
            fascicolo_id = decisione["fascicolo_id"]
            status = decisione["status"]
            receipt_reference = dict(decisione.get("receipt_reference") or {})
            # Un collegamento certificato (numero di ruolo citato da un ufficio
            # giudiziario, stabilito dalla lettura del fascicolo) non viene
            # sovrascritto dal ricalcolo automatico dei candidati.
            esistente = self.latest_link(conn, message_id)
            if str(esistente.get("status") or "") in LINK_STATI_CERTIFICATI and str(esistente.get("fascicolo_id") or ""):
                fascicolo_id = str(esistente["fascicolo_id"])
                status = str(esistente["status"])
                score = max(score, float(esistente.get("score") or 1.0))
            if receipt_reference and fascicolo_id == str(decisione.get("fascicolo_id") or ""):
                message_row = conn.execute(
                    "SELECT metadata_json FROM pec_messages WHERE tenant_id=? AND id=?",
                    (self.tenant_id, message_id),
                ).fetchone()
                metadata = _json_loads(message_row["metadata_json"] if message_row else "{}")
                if not isinstance(metadata, dict):
                    metadata = {}
                metadata["archive_receipt_reference"] = receipt_reference
                conn.execute(
                    "UPDATE pec_messages SET metadata_json=? WHERE tenant_id=? AND id=?",
                    (canonical_json(metadata), self.tenant_id, message_id),
                )
            link_id = uuid.uuid4().hex
            conn.execute(
                """
                INSERT INTO pec_fascicolo_links
                (id, message_id, parsed_version_id, fascicolo_id, score, status, seeds_json, candidates_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (link_id, message_id, parsed_row["id"], fascicolo_id, score, status, canonical_json(seeds), canonical_json(candidates), iso_now()),
            )
            conn.execute(
                "UPDATE pec_messages SET linked_fascicolo_id=?, linked_fascicolo_score=?, status=? WHERE id=?",
                (fascicolo_id, score, "linked" if fascicolo_id else "link_candidates", message_id),
            )
            self.append_audit(conn, action="pec.fascicolo.reconciled", resource_type="pec_message", resource_id=message_id, payload={"status": status, "score": score, "candidates": candidates}, actor=actor)
        auto_deadline: dict[str, Any] = {}
        deposit_upsert: dict[str, Any] = {}
        presidia_dopo_collegamento: dict[str, Any] = {}
        if fascicolo_id:
            # Il registro delle letture deve sapere subito che il fascicolo ha una
            # PEC nuova: senza l'evento la lettura aspettava fino a 24 ore.
            _notifica_pec_collegata(fascicolo_id)
            # Voci d'agenda e scadenze nate dalla PEC prima del collegamento ricevono il fascicolo (V31).
            self._propaga_fascicolo_alle_voci(message_id, fascicolo_id)
        if fascicolo_id:
            # Il presidio viene materializzato dal job "validate", che gira PRIMA
            # di questo: al suo passaggio il fascicolo non era ancora collegato e
            # la voce veniva scartata con "fascicolo non collegato, presidio non
            # creato". Nessun giro successivo la recuperava, perche' la coda dei
            # job resta vuota: la PEC risultava lavorata e non arrivava nulla in
            # agenda, scadenziario, notifiche e relata. Ora che il fascicolo c'e'
            # il presidio si rimaterializza qui, in modo idempotente.
            try:
                presidia_dopo_collegamento = self.materialize_legal_notification_candidates(
                    message_id=message_id,
                    actor=actor,
                )
            except Exception as exc:  # pragma: no cover - il collegamento resta valido
                presidia_dopo_collegamento = {"ok": False, "errors": [str(exc)[:180]]}
            if presidia_dopo_collegamento.get("created") or presidia_dopo_collegamento.get("existing"):
                # Il presidio ora c'e': la proposta «crea o collega il fascicolo» ha esaurito lo scopo.
                presidia_dopo_collegamento["link_proposals_closed"] = self._chiudi_proposta_collegamento_notifica(
                    message_id, fascicolo_id, actor,
                )
        try:
            detail = self.get_message_detail(message_id)
            report = detail.get("validation_report") or {}
            if fascicolo_id:
                deposit_upsert = self._upsert_pct_deposit_from_report(
                    message_id,
                    parsed=detail.get("parsed") or parsed,
                    report=report,
                    attachments=list(detail.get("attachments") or []),
                    fascicolo_id=fascicolo_id,
                    actor=actor,
                )
            proposal = report.get("deadline_proposal") if isinstance(report.get("deadline_proposal"), dict) else {}
            if fascicolo_id or proposal.get("auto_create") or _report_has_legal_deadline(proposal):
                auto_deadline = self.schedule_deadline(message_id, actor=actor)
        except Exception as exc:
            auto_deadline = {"ok": False, "message": f"Scadenza automatica non registrata: {exc}"}
        change_receipt: dict[str, Any] = dict(auto_deadline.get("change_receipt") or {}) if isinstance(auto_deadline, dict) else {}
        if not change_receipt and self.agenda_db_path:
            # Ogni comunicazione di cancelleria (anche senza scadenza: sentenza, estinzione,
            # designazione del giudice) entra in agenda alla data e ora di ricezione.
            try:
                change_receipt = self.record_pec_schedule_change_receipt(message_id, actor=actor)
            except Exception as exc:  # pragma: no cover - il collegamento resta valido
                change_receipt = {"ok": False, "message": clean_text(exc, 180)}
        try:
            # Le date lette ma non promosse dalla matrice diventano proposte in
            # BOZZA da confermare: nessuna data va perduta, nessun automatismo
            # conclusivo senza revisione professionale.
            draft_proposals = self.create_draft_date_proposals(message_id, actor=actor)
        except Exception as exc:  # pragma: no cover - il collegamento resta valido
            draft_proposals = {"ok": False, "created": 0, "message": str(exc)[:180]}
        # Ultimo passo: con il collegamento certo, provvedimenti, atti ed .eml di prova entrano nei documenti
        # del fascicolo (pct/pec_fascicolo_documenti); un collegamento solo proposto resta in attesa di conferma.
        fascicolo_documents = self._documenti_pec_nel_fascicolo(message_id, actor=actor)
        return {
            "message_id": message_id,
            "status": status,
            "fascicolo_id": fascicolo_id,
            "score": score,
            "candidates": candidates,
            "seeds": seeds,
            "deposit_upsert": deposit_upsert,
            "auto_deadline": auto_deadline,
            "change_receipt": change_receipt,
            "draft_proposals": draft_proposals,
            "notification_presidia": presidia_dopo_collegamento,
            "fascicolo_documents": fascicolo_documents,
        }

    def _documenti_pec_nel_fascicolo(self, message_id: str, *, actor: str, fascicolo_id: str = "") -> dict[str, Any]:
        """PEC → documenti del fascicolo; un errore non tocca il collegamento né il presidio."""
        if not self.fascicoli_db_path:
            return {"ok": True, "stato": "fascicoli_non_configurati"}
        try:
            from pct.pec_fascicolo_documenti import conferma_collegamento, processa_messaggio

            if fascicolo_id:
                return conferma_collegamento(self, message_id, fascicolo_id, actor=actor)
            return processa_messaggio(self, message_id, actor=actor)
        except Exception as exc:  # pragma: no cover - difesa: il flusso registra già i propri errori
            return {"ok": False, "stato": "errore", "errore": type(exc).__name__}

    def recover_stale_jobs(self, *, older_than_seconds: int = 21600, actor: str = "pec-worker") -> dict[str, int]:
        """Chiude i job rimasti `running` dopo un arresto senza rieseguirli alla cieca.

        Un job interrotto può lasciare lo stato `running`; se esiste già un esito
        terminale equivalente, la riga bloccata viene rimossa. Altrimenti viene
        registrato un fallimento esplicito, senza riaccodare OCR o operazioni
        potenzialmente onerose. La soglia di sei ore evita di toccare lavori vivi.
        """

        seconds = max(3600, int(older_than_seconds or 21600))
        cutoff = (utc_now() - timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")
        now = iso_now()
        recovered = 0
        pruned = 0
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, message_id, job_type, attempts, max_attempts, started_at, updated_at
                FROM pec_jobs
                WHERE tenant_id=? AND status='running' AND updated_at<>'' AND updated_at<=?
                ORDER BY updated_at ASC
                """,
                (self.tenant_id, cutoff),
            ).fetchall()
            for row in rows:
                job_id = str(row["id"] or "")
                message_id = str(row["message_id"] or "")
                job_type = str(row["job_type"] or "")
                terminal = conn.execute(
                    """
                    SELECT id, status FROM pec_jobs
                    WHERE tenant_id=? AND message_id=? AND job_type=?
                      AND status IN ('done', 'failed') AND id<>?
                    ORDER BY updated_at DESC, rowid DESC
                    LIMIT 1
                    """,
                    (self.tenant_id, message_id, job_type, job_id),
                ).fetchone()
                payload = {
                    "message_id": message_id,
                    "job_type": job_type,
                    "started_at": str(row["started_at"] or ""),
                    "updated_at": str(row["updated_at"] or ""),
                    "cutoff": cutoff,
                }
                if terminal is not None:
                    conn.execute("DELETE FROM pec_jobs WHERE id=? AND tenant_id=? AND status='running'", (job_id, self.tenant_id))
                    self.append_audit(
                        conn,
                        action="pec.job.stale_duplicate_pruned",
                        resource_type="pec_job",
                        resource_id=job_id,
                        payload={**payload, "terminal_job_id": str(terminal["id"] or ""), "terminal_status": str(terminal["status"] or "")},
                        actor=actor,
                    )
                    pruned += 1
                    continue
                conn.execute(
                    """
                    UPDATE pec_jobs
                    SET status='failed', finished_at=?, updated_at=?,
                        error=CASE WHEN error='' THEN 'Job interrotto: recuperato come fallito dopo soglia di sicurezza.' ELSE error END
                    WHERE id=? AND tenant_id=? AND status='running'
                    """,
                    (now, now, job_id, self.tenant_id),
                )
                self.append_audit(
                    conn,
                    action="pec.job.stale_marked_failed",
                    resource_type="pec_job",
                    resource_id=job_id,
                    payload=payload,
                    actor=actor,
                )
                recovered += 1
        return {"recovered": recovered, "pruned": pruned, "total": recovered + pruned}

    def run_pending_jobs(self, *, limit: int = 100, actor: str = "pec-worker") -> dict[str, Any]:
        stale_jobs = self.recover_stale_jobs(actor=actor)
        processed = 0
        failed = 0
        done: list[dict[str, Any]] = []
        for _ in range(max(1, int(limit or 100))):
            with self.connect() as conn:
                row = conn.execute(
                    """
                    SELECT * FROM pec_jobs
                    WHERE tenant_id=? AND status='queued' AND available_at<=?
                    ORDER BY priority ASC, created_at ASC
                    LIMIT 1
                    """,
                    (self.tenant_id, iso_now()),
                ).fetchone()
                if row is None:
                    break
                # Il job si prende solo se è ancora in coda: lo scheduler e un
                # avvio manuale possono cercare nello stesso istante.
                preso = conn.execute(
                    "UPDATE pec_jobs SET status='running', attempts=attempts+1, started_at=?, updated_at=? WHERE id=? AND status='queued'",
                    (iso_now(), iso_now(), row["id"]),
                )
                if getattr(preso, "rowcount", 1) == 0:
                    continue
            try:
                job_type = str(row["job_type"])
                message_id = str(row["message_id"] or "")
                job_payload = json.loads(row["payload_json"] or "{}")
                if job_type == "parse":
                    result = self.parse_and_store(message_id, actor=actor)
                elif job_type == "classify":
                    result = self.classify_attachments(message_id, actor=actor)
                elif job_type == "ocr":
                    result = self.ocr_attachments(message_id, actor=actor)
                elif job_type == "signcheck":
                    result = self.verify_signatures(message_id, actor=actor)
                elif job_type == "validate":
                    result = self.validate_message(message_id, actor=actor)
                elif job_type == "sdi_receipt":
                    from flask import current_app, has_app_context
                    from web.services.sdi_receipt_job_runtime import acquire_sdi_receipts_for_repository
                    if not has_app_context():
                        raise RuntimeError("Contesto applicativo richiesto per acquisire l'esito SdI.")
                    result = acquire_sdi_receipts_for_repository(current_app._get_current_object(), self, message_id)
                elif job_type == "link":
                    result = self.link_fascicolo(message_id, actor=actor)
                elif job_type == "digest":
                    payload = json.loads(row["payload_json"] or "{}")
                    result = self.build_daily_digest(digest_date=str(payload.get("digest_date") or date.today().isoformat()), actor=actor)
                else:
                    raise ValueError(f"Job PEC non riconosciuto: {job_type}")
                presidia = result.get("notification_presidia") if isinstance(result, dict) else None
                if job_type in {"link", "validate"} and isinstance(presidia, dict) and presidia.get("ok") is False:
                    raise RuntimeError("Presidio notifiche non allineato: " + "; ".join(
                        str(errore) for errore in (presidia.get("errors") or [])[:3]
                    ))
                with self.connect() as conn:
                    conn.execute(
                        """
                        DELETE FROM pec_jobs
                        WHERE tenant_id=? AND message_id=? AND job_type=? AND status='done' AND id<>?
                        """,
                        (self.tenant_id, message_id, job_type, row["id"]),
                    )
                    conn.execute(
                        "UPDATE pec_jobs SET status='done', finished_at=?, error='', updated_at=? WHERE id=?",
                        (iso_now(), iso_now(), row["id"]),
                    )
                    self.append_audit(conn, action=f"pec.job.{job_type}.done", resource_type="pec_job", resource_id=str(row["id"]), payload={"result": result}, actor=actor)
                    maintenance_version = clean_text(job_payload.get("maintenance_extraction_version") or "", 120)
                    if job_type == "ocr" and maintenance_version:
                        self.append_audit(
                            conn,
                            action="pec.attachments.maintenance.completed",
                            resource_type="pec_message",
                            resource_id=message_id,
                            payload={
                                "extraction_version": maintenance_version,
                                "reason": clean_text(job_payload.get("maintenance_reason") or "", 160),
                                "attachments": list((result or {}).get("attachments") or []),
                            },
                            actor=actor,
                        )
                processed += 1
                done.append({"job_type": job_type, "message_id": message_id, "result": result})
            except Exception as exc:
                with self.connect() as conn:
                    status = "failed"
                    available_at = (utc_now() + timedelta(minutes=5)).isoformat().replace("+00:00", "Z")
                    attempts = int(row["attempts"] or 0) + 1
                    if attempts < int(row["max_attempts"] or 3):
                        status = "queued"
                    if status == "queued":
                        conn.execute(
                            """
                            DELETE FROM pec_jobs
                            WHERE tenant_id=? AND message_id=? AND job_type=? AND status='queued' AND id<>?
                            """,
                            (self.tenant_id, str(row["message_id"] or ""), str(row["job_type"] or ""), row["id"]),
                        )
                    conn.execute(
                        "UPDATE pec_jobs SET status=?, error=?, available_at=?, updated_at=? WHERE id=?",
                        (status, str(exc), available_at, iso_now(), row["id"]),
                    )
                    self.append_audit(conn, action=f"pec.job.{row['job_type']}.failed", resource_type="pec_job", resource_id=str(row["id"]), payload={"error": str(exc)}, actor=actor)
                failed += 1
        return {"processed": processed, "failed": failed, "jobs": done, "stale_jobs": stale_jobs}

    def enqueue_stale_attachment_repairs(
        self,
        *,
        limit: int = 20,
        actor: str = "pec-maintenance",
    ) -> dict[str, Any]:
        """Accoda una sola volta gli ZIP elaborati con una versione precedente.

        Il controllo legge soltanto metadati, OCR e report già persistiti. Il MIME
        originale viene riaperto dal worker esclusivamente per i messaggi che
        risultano obsoleti e non sono già stati riparati con la versione corrente.
        """

        budget = max(1, min(int(limit or 20), 100))
        scanned = 0
        queued = 0
        already_current = 0
        unresolved = 0
        items: list[dict[str, Any]] = []
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT m.id, m.received_at, m.ingested_at
                FROM pec_messages m
                JOIN pec_parsed_versions pv ON pv.message_id=m.id
                JOIN pec_attachments a
                  ON a.message_id=m.id AND a.parsed_version_id=pv.id
                WHERE m.tenant_id=?
                  AND pv.version=(
                    SELECT MAX(pv2.version)
                    FROM pec_parsed_versions pv2
                    WHERE pv2.message_id=m.id
                  )
                  AND (
                    LOWER(a.filename) LIKE '%.zip'
                    OR LOWER(a.content_type) IN ('application/zip', 'application/x-zip-compressed')
                  )
                ORDER BY m.received_at DESC, m.ingested_at DESC
                """,
                (self.tenant_id,),
            ).fetchall()
            for row in rows:
                message_id = str(row["id"] or "")
                if not message_id:
                    continue
                parsed_row = self.latest_parsed_row(conn, message_id)
                if parsed_row is None:
                    continue
                parsed_id = str(parsed_row["id"] or "")
                latest_report = self.latest_report(conn, message_id)
                stale_zip_rows = self._stale_zip_ocr_rows(conn, message_id, parsed_id)
                needs_pdf_refresh = _remote_hearing_needs_pdf_link_refresh(latest_report)
                if not stale_zip_rows and not needs_pdf_refresh:
                    continue
                scanned += 1
                completed = conn.execute(
                    """
                    SELECT 1
                    FROM pec_audit_log
                    WHERE tenant_id=? AND action='pec.attachments.maintenance.completed'
                      AND resource_id=? AND payload_json LIKE ?
                    LIMIT 1
                    """,
                    (self.tenant_id, message_id, f'%"extraction_version":"{PEC_ATTACHMENT_EXTRACTION_VERSION}"%'),
                ).fetchone()
                if completed is not None:
                    already_current += 1
                    if stale_zip_rows or needs_pdf_refresh:
                        unresolved += 1
                    continue
                active = conn.execute(
                    """
                    SELECT 1 FROM pec_jobs
                    WHERE tenant_id=? AND message_id=? AND job_type='ocr'
                      AND status IN ('queued', 'running')
                    LIMIT 1
                    """,
                    (self.tenant_id, message_id),
                ).fetchone()
                if active is not None:
                    continue
                failed = conn.execute(
                    """
                    SELECT attempts, max_attempts FROM pec_jobs
                    WHERE tenant_id=? AND message_id=? AND job_type='ocr' AND status='failed'
                      AND payload_json LIKE ?
                    ORDER BY updated_at DESC
                    LIMIT 1
                    """,
                    (self.tenant_id, message_id, f'%"maintenance_extraction_version":"{PEC_ATTACHMENT_EXTRACTION_VERSION}"%'),
                ).fetchone()
                if failed is not None and int(failed["attempts"] or 0) >= int(failed["max_attempts"] or 3):
                    unresolved += 1
                    continue
                reason = "zip_ocr_obsoleto" if stale_zip_rows else "collegamento_pdf_da_estrarre"
                job_id = self.enqueue_job(
                    conn,
                    "ocr",
                    message_id=message_id,
                    payload={
                        "maintenance_extraction_version": PEC_ATTACHMENT_EXTRACTION_VERSION,
                        "maintenance_reason": reason,
                    },
                    priority=29,
                    actor=actor,
                )
                queued += 1
                items.append({"message_id": message_id, "job_id": job_id, "reason": reason})
                if queued >= budget:
                    break
        return {
            "ok": unresolved == 0,
            "extraction_version": PEC_ATTACHMENT_EXTRACTION_VERSION,
            "scanned": scanned,
            "queued": queued,
            "already_current": already_current,
            "unresolved": unresolved,
            "items": items,
        }

    def _fascicoli_manager(self):
        if not self.fascicoli_db_path:
            raise RuntimeError("Archivio fascicoli non configurato.")
        from pct.fascicoli import GestioneFascicoli

        return GestioneFascicoli(
            db_path=str(self.fascicoli_db_path),
            documents_dir=str(self.fascicoli_docs_path or self.fascicoli_db_path.parent / "documenti"),
            studio_db=self._studio_db_for_data_path(self.fascicoli_db_path),
        )

    def _document_ai_service_for_fascicoli(self, fascicoli_manager: Any):
        from pct.document_intelligence.repository import DocumentAIRepository
        from pct.document_intelligence.service import DocumentAIService

        structured_db = self._studio_db_for_data_path(self.fascicoli_db_path) if self.fascicoli_db_path else None
        backend_kind = str(getattr(structured_db, "backend_kind", "") or "").lower()
        if backend_kind == "postgresql" or self._structured_document_ai_backend_writable(structured_db):
            repository = DocumentAIRepository.from_fascicoli_db(
                str(self.fascicoli_db_path),
                structured_db=structured_db,
            )
        else:
            base = Path(self.fascicoli_db_path).resolve().parent / "documenti_ai"
            repository = DocumentAIRepository.from_sqlite_db(
                base / "documenti_ai.sqlite",
                storage_root=base,
            )
        return DocumentAIService(repository, fascicoli_manager)

    def _structured_document_ai_backend_writable(self, structured_db: Any) -> bool:
        if structured_db is None:
            return False
        try:
            conn = getattr(structured_db, "conn", None)
            if conn is None:
                return False
            query_only = conn.execute("PRAGMA query_only").fetchone()
            if query_only and int(query_only[0] or 0):
                return False
            conn.execute("CREATE TEMP TABLE IF NOT EXISTS document_ai_write_probe (id INTEGER PRIMARY KEY)")
            conn.execute("DELETE FROM document_ai_write_probe WHERE id < 0")
            conn.commit()
            return True
        except Exception:
            return False

    def _document_presidio_checked_resource_ids(self) -> set[str]:
        """Documenti fascicolo gia' analizzati dal presidio Lex automatico."""

        try:
            with self.connect() as conn:
                rows = conn.execute(
                    """
                    SELECT resource_id, payload_json
                    FROM pec_audit_log
                    WHERE tenant_id=?
                      AND action='pec.document_presidio.checked'
                      AND resource_type IN ('fascicolo_documento', 'fascicolo')
                    """,
                    (self.tenant_id,),
                ).fetchall()
        except Exception:
            return set()
        checked: set[str] = set()
        for row in rows:
            resource_id = clean_text(row["resource_id"], 180)
            if not resource_id:
                continue
            payload: Any = {}
            try:
                payload = json.loads(row["payload_json"] or "{}")
            except Exception:
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            if _document_presidio_legacy_checked_needs_retry(payload):
                continue
            checked.add(resource_id)
        return checked

    def _document_presidio_ever_checked_resource_ids(self) -> set[str]:
        """Impronte già lette almeno una volta, incluse quelle da riesaminare."""

        try:
            with self.connect() as conn:
                rows = conn.execute(
                    """
                    SELECT DISTINCT resource_id
                    FROM pec_audit_log
                    WHERE tenant_id=?
                      AND action='pec.document_presidio.checked'
                      AND resource_type='fascicolo_documento'
                      AND COALESCE(resource_id, '')<>''
                    """,
                    (self.tenant_id,),
                ).fetchall()
        except Exception:
            return set()
        return {clean_text(row["resource_id"], 180) for row in rows if clean_text(row["resource_id"], 180)}

    def _document_presidio_checked_fascicolo_ids(self) -> set[str]:
        """Fascicoli gia' toccati dal presidio documentale, per rotazione dei lotti."""

        try:
            with self.connect() as conn:
                rows = conn.execute(
                    """
                    SELECT payload_json
                    FROM pec_audit_log
                    WHERE tenant_id=?
                      AND action='pec.document_presidio.checked'
                      AND resource_type='fascicolo_documento'
                    """,
                    (self.tenant_id,),
                ).fetchall()
        except Exception:
            return set()
        checked: set[str] = set()
        for row in rows:
            try:
                payload = json.loads(row["payload_json"] or "{}")
            except Exception:
                payload = {}
            if _document_presidio_legacy_checked_needs_retry(payload):
                continue
            fascicolo_id = clean_text(payload.get("fascicolo_id") or "", 80)
            if fascicolo_id:
                checked.add(fascicolo_id)
        return checked

    def _document_presidio_latest_fascicolo_states(self) -> dict[str, dict[str, Any]]:
        """Ultimo stato persistito per ogni inventario documentale di fascicolo."""

        try:
            with self.connect() as conn:
                rows = conn.execute(
                    """
                    SELECT payload_json
                    FROM pec_audit_log
                    WHERE tenant_id=?
                      AND action='pec.document_presidio.checked'
                      AND resource_type='fascicolo'
                    ORDER BY occurred_at DESC, rowid DESC
                    """,
                    (self.tenant_id,),
                ).fetchall()
        except Exception:
            return {}
        states: dict[str, dict[str, Any]] = {}
        for row in rows:
            try:
                payload = json.loads(row["payload_json"] or "{}")
            except Exception:
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            fascicolo_id = clean_text(payload.get("fascicolo_id") or "", 80)
            if not fascicolo_id or fascicolo_id in states:
                continue
            states[fascicolo_id] = payload
        return states

    def _document_presidio_completed_fascicolo_fingerprints(self) -> dict[str, str]:
        """Ultima impronta completata per i fascicoli che non devono essere riletti."""

        fingerprints: dict[str, str] = {}
        for fascicolo_id, payload in self._document_presidio_latest_fascicolo_states().items():
            if clean_text(payload.get("status") or "", 80) != "complete":
                continue
            if clean_text(payload.get("parser_version") or "", 120) != DOCUMENT_PRESIDIO_PARSER_VERSION:
                continue
            fingerprint = clean_text(payload.get("fascicolo_fingerprint") or "", 80)
            if fingerprint:
                fingerprints[fascicolo_id] = fingerprint
        return fingerprints

    def _append_document_presidio_checked(
        self,
        *,
        resource_id: str,
        fascicolo_id: str,
        document_id: str,
        document_ai_id: str,
        filename: str,
        sha256: str,
        candidates: int,
        actor: str,
        status: str = "checked",
        reason: str = "",
    ) -> None:
        self._append_document_presidio_checked_batch(
            rows=[
                {
                    "resource_id": resource_id,
                    "fascicolo_id": fascicolo_id,
                    "document_id": document_id,
                    "document_ai_id": document_ai_id,
                    "filename": filename,
                    "sha256": sha256,
                    "candidates": int(candidates or 0),
                    "status": status,
                    "reason": reason,
                }
            ],
            actor=actor,
        )

    def _append_document_presidio_checked_batch(
        self,
        *,
        rows: list[dict[str, Any]],
        actor: str,
    ) -> int:
        """Registra gli esiti operativi in una sola transazione audit."""

        pending = [row for row in rows if clean_text(row.get("resource_id") or "", 180)]
        if not pending:
            return 0
        inserted = 0
        try:
            with self.connect() as conn:
                for row in pending:
                    resource_id = clean_text(row.get("resource_id") or "", 180)
                    existing = conn.execute(
                        """
                        SELECT payload_json
                        FROM pec_audit_log
                        WHERE tenant_id=?
                          AND action='pec.document_presidio.checked'
                          AND resource_type='fascicolo_documento'
                          AND resource_id=?
                        ORDER BY occurred_at DESC, rowid DESC
                        LIMIT 1
                        """,
                        (self.tenant_id, resource_id),
                    ).fetchone()
                    if existing:
                        try:
                            existing_payload = json.loads(existing["payload_json"] or "{}")
                        except Exception:
                            existing_payload = {}
                        if isinstance(existing_payload, dict) and not _document_presidio_legacy_checked_needs_retry(
                            existing_payload
                        ):
                            continue
                    self.append_audit(
                        conn,
                        action="pec.document_presidio.checked",
                        resource_type="fascicolo_documento",
                        resource_id=resource_id,
                        payload={
                            "fascicolo_id": clean_text(row.get("fascicolo_id") or "", 80),
                            "document_id": clean_text(row.get("document_id") or "", 120),
                            "document_ai_id": clean_text(row.get("document_ai_id") or "", 120),
                            "filename": clean_text(row.get("filename") or "", 260),
                            "sha256": clean_text(row.get("sha256") or "", 80),
                            "candidates": int(row.get("candidates") or 0),
                            "status": clean_text(row.get("status") or "checked", 80),
                            "reason": clean_text(row.get("reason") or "", 220),
                            "parser_version": DOCUMENT_PRESIDIO_PARSER_VERSION,
                            "scan_mode": "incremental_new_or_changed_only",
                        },
                        actor=actor,
                    )
                    inserted += 1
        except Exception:
            return 0
        return inserted

    def _append_document_presidio_inventory_batch(
        self,
        *,
        rows: list[dict[str, str]],
        actor: str,
    ) -> int:
        """Registra in un'unica transazione i documenti inventariati senza OCR."""

        pending = [row for row in rows if clean_text(row.get("resource_id") or "", 180)]
        if not pending:
            return 0
        inserted = 0
        try:
            with self.connect() as conn:
                for row in pending:
                    resource_id = clean_text(row.get("resource_id") or "", 180)
                    existing = conn.execute(
                        """
                        SELECT payload_json
                        FROM pec_audit_log
                        WHERE tenant_id=?
                          AND action='pec.document_presidio.checked'
                          AND resource_type='fascicolo_documento'
                          AND resource_id=?
                        ORDER BY occurred_at DESC, rowid DESC
                        LIMIT 1
                        """,
                        (self.tenant_id, resource_id),
                    ).fetchone()
                    if existing:
                        try:
                            existing_payload = json.loads(existing["payload_json"] or "{}")
                        except Exception:
                            existing_payload = {}
                        if isinstance(existing_payload, dict) and not _document_presidio_legacy_checked_needs_retry(
                            existing_payload
                        ):
                            continue
                    self.append_audit(
                        conn,
                        action="pec.document_presidio.checked",
                        resource_type="fascicolo_documento",
                        resource_id=resource_id,
                        payload={
                            "fascicolo_id": clean_text(row.get("fascicolo_id") or "", 80),
                            "document_id": clean_text(row.get("document_id") or "", 120),
                            "document_ai_id": "",
                            "filename": clean_text(row.get("filename") or "", 260),
                            "sha256": clean_text(row.get("sha256") or "", 80),
                            "candidates": 0,
                            "status": "inventory_only",
                            "reason": "metadati_senza_segnali_operativi",
                            "parser_version": DOCUMENT_PRESIDIO_PARSER_VERSION,
                            "scan_mode": "incremental_inventory_without_ocr",
                        },
                        actor=actor,
                    )
                    inserted += 1
        except Exception:
            return 0
        return inserted

    def _append_document_presidio_fascicolo_visited(
        self,
        *,
        fascicolo_id: str,
        fascicolo_fingerprint: str,
        document_count: int,
        actor: str,
        status: str = "complete",
        reason: str = "",
        resume_after: str = "",
    ) -> bool:
        clean_fascicolo_id = clean_text(fascicolo_id, 80)
        clean_fingerprint = clean_text(fascicolo_fingerprint, 80)
        clean_status = clean_text(status or "complete", 80)
        clean_reason = clean_text(reason or "", 220)
        clean_resume_after = clean_text(resume_after or "", 20)
        if not clean_fascicolo_id or not clean_fingerprint:
            return False
        resource_id = f"docpresidio-fascicolo:{clean_fascicolo_id}"
        try:
            with self.connect() as conn:
                existing = conn.execute(
                    """
                    SELECT payload_json
                    FROM pec_audit_log
                    WHERE tenant_id=?
                      AND action='pec.document_presidio.checked'
                      AND resource_type='fascicolo'
                      AND resource_id=?
                    ORDER BY occurred_at DESC, rowid DESC
                    LIMIT 1
                    """,
                    (self.tenant_id, resource_id),
                ).fetchone()
                if existing:
                    try:
                        existing_payload = json.loads(existing["payload_json"] or "{}")
                    except Exception:
                        existing_payload = {}
                    if not isinstance(existing_payload, dict):
                        existing_payload = {}
                    if (
                        clean_text(existing_payload.get("status") or "", 80) == clean_status
                        and clean_text(existing_payload.get("reason") or "", 220) == clean_reason
                        and clean_text(existing_payload.get("parser_version") or "", 120)
                        == DOCUMENT_PRESIDIO_PARSER_VERSION
                        and clean_text(existing_payload.get("fascicolo_fingerprint") or "", 80)
                        == clean_fingerprint
                        and clean_text(existing_payload.get("resume_after") or "", 20)
                        == clean_resume_after
                    ):
                        return False
                self.append_audit(
                    conn,
                    action="pec.document_presidio.checked",
                    resource_type="fascicolo",
                    resource_id=resource_id,
                    payload={
                        "fascicolo_id": clean_fascicolo_id,
                        "fascicolo_fingerprint": clean_fingerprint,
                        "document_count": max(0, int(document_count or 0)),
                        "status": clean_status,
                        "reason": clean_reason,
                        "resume_after": clean_resume_after,
                        "parser_version": DOCUMENT_PRESIDIO_PARSER_VERSION,
                        "scan_mode": "incremental_fascicolo_fingerprint",
                    },
                    actor=actor,
                )
                return True
        except Exception:
            return False

    def _document_presidio_existing_deadline(
        self,
        *,
        fascicolo_id: str,
        target_date: str,
        kind: str,
        message_id: str,
        legacy_message_id: str = "",
        allow_date_fallback: bool = True,
        title: str = "",
        proposal: dict[str, Any] | None = None,
        report_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not self.scadenziario_db_path:
            return {}
        try:
            from pct.scadenziario import TipoTermine

            expected = TipoTermine.UDIENZA if kind == "udienza" else TipoTermine.ADEMPIMENTO
            manager = self._scadenziario_manager()
            marker = f"PEC_AUDIT:{message_id}"
            legacy_marker = f"PEC_AUDIT:{legacy_message_id}" if legacy_message_id else ""
            proposal_payload = proposal if isinstance(proposal, dict) else {}
            incoming_key = _operational_presidio_key_for_proposal(
                fascicolo_id=fascicolo_id,
                target_date=target_date,
                title=title or clean_text(proposal_payload.get("title") or "", 200),
                proposal=proposal_payload,
                report=report_payload if isinstance(report_payload, dict) else {},
            )
            fallback: dict[str, Any] = {}
            for item in manager.tutte(solo_aperte=False):
                if str(getattr(item, "id_fascicolo", "") or "") != fascicolo_id:
                    continue
                tipo = getattr(item, "tipo", "")
                if tipo != expected and kind != "termine":
                    continue
                payload = {
                    "deadline_id": str(getattr(item, "id", "") or ""),
                    "title": str(getattr(item, "titolo", "") or ""),
                    "due_date": str(getattr(item, "data_scadenza", "") or ""),
                    "agenda_id": str(getattr(item, "id_appuntamento", "") or ""),
                }
                note_lines = {
                    line.strip()
                    for line in str(getattr(item, "note", "") or "").splitlines()
                    if line.strip()
                }
                if marker in note_lines:
                    payload["matched_identity"] = "current"
                    return payload
                if legacy_marker and legacy_marker in note_lines:
                    payload["matched_identity"] = "legacy"
                    return payload
                if (
                    allow_date_fallback
                    and incoming_key
                    and _operational_presidio_key_for_existing_deadline(item) == incoming_key
                ):
                    payload["matched_identity"] = "operational"
                    return payload
                if (
                    allow_date_fallback
                    and not incoming_key
                    and not fallback
                    and str(getattr(item, "data_scadenza", "") or "")[:10] == target_date[:10]
                ):
                    fallback = payload
            return fallback
        except Exception:
            return {}

    def _record_unlinked_duplicate_deadline(
        self,
        *,
        manager: Any,
        existing: Any,
        message_id: str,
        source_message_id: str,
        target_date: str,
        proposal: dict[str, Any],
        reconciliation: dict[str, Any],
        actor: str,
    ) -> dict[str, Any]:
        """Stessa comunicazione arrivata con un altro Message-ID: niente seconda scadenza.

        La scadenza esistente resta l'unica e annota la PEC doppia con una riga dedicata, non con il
        marcatore PEC_AUDIT: cosi' la riconciliazione di ciascuna PEC non tocca il termine dell'altra
        e la rielaborazione della seconda PEC non crea un secondo appuntamento in agenda."""
        existing_id = str(getattr(existing, "id", "") or "")
        duplicate_line = f"{PEC_DEADLINE_DUPLICATE_OF_PREFIX}:{source_message_id or message_id}"
        note = str(getattr(existing, "note", "") or "")
        if duplicate_line not in {line.strip() for line in note.splitlines()}:
            try:
                existing = manager.aggiorna(
                    existing_id,
                    note="\n".join(
                        part
                        for part in (
                            note.rstrip(),
                            duplicate_line,
                            "Stessa comunicazione ricevuta con un altro Message-ID: termine non duplicato.",
                        )
                        if part
                    ),
                ) or existing
            except Exception:
                pass
            try:
                with self.connect() as conn:
                    self.append_audit(
                        conn,
                        action="pec.deadline.duplicate_unlinked",
                        resource_type="pec_message",
                        resource_id=message_id,
                        payload={"due_date": target_date, "deadline_id": existing_id},
                        actor=actor,
                    )
            except Exception:
                pass
        return {
            "ok": True,
            "message": "Scadenza già presente: stessa comunicazione ricevuta con un altro Message-ID.",
            "deadline_id": existing_id,
            "due_date": getattr(existing, "data_scadenza", target_date),
            "agenda": {
                "ok": True,
                "agenda_id": clean_text(getattr(existing, "id_appuntamento", "") or "", 120),
                "agenda_outcome": "skipped_duplicate_communication",
            },
            "calendar_sync": {"ok": True, "skipped": True},
            "already_exists": True,
            "duplicate_communication": True,
            "proposal": proposal,
            "reconciliation": reconciliation,
            "scheduled_message_id": message_id,
            "source_message_id": source_message_id or message_id,
        }

    def _find_equivalent_automatic_deadline(
        self,
        existing_items: Iterable[Any],
        *,
        fascicolo_id: str,
        target_date: str,
        title: str,
        proposal: dict[str, Any],
        report: dict[str, Any],
        remote_extra: dict[str, Any] | None = None,
    ) -> Any | None:
        incoming_key = _operational_presidio_key_for_proposal(
            fascicolo_id=fascicolo_id,
            target_date=target_date,
            title=title,
            proposal=proposal,
            report=report,
            remote_extra=remote_extra,
        )
        if not incoming_key:
            return None
        candidates: list[Any] = []
        for item in existing_items:
            if _operational_presidio_key_for_existing_deadline(item) == incoming_key:
                candidates.append(item)
        if not candidates:
            return None
        candidates.sort(
            key=lambda item: (
                0 if _operational_presidio_status(item) == "APERTO" else 1,
                clean_text(getattr(item, "creata_il", "") or "", 40),
                clean_text(getattr(item, "id", "") or "", 80),
            )
        )
        return candidates[0]

    def _riusa_scadenza_correlata(self, marker, message, proposal, message_id, _source_message_id):
        database = self._studio_db_for_data_path(self.scadenziario_db_path)
        if database is not None:
            from pct.eventi_unici_repository import EventiUniciRepository
            from pct.scadenziario import Scadenza

            event_day = str(proposal.get("due_date") or "")[:10]
            event_time = str(proposal.get("event_time") or "").strip().replace(".", ":")
            joined = EventiUniciRepository(database, self.tenant_id).risolvi_evento_documentale(
                "scadenze", marker, fascicolo_id=str(message.get("linked_fascicolo_id") or ""),
                data_ora=event_day + "T" + event_time if event_day and event_time else "",
            )
            if joined is not None:
                binding, canonical = joined
                existing = Scadenza.from_dict(canonical)
                verified_proposal = dict(proposal)
                verified_proposal["event_time"] = existing.hearing_time
                return {
                    "ok": True,
                    "message": "Fonte già collegata alla scadenza verificata; conservati dati e fonti.",
                    "deadline_id": existing.id,
                    "due_date": existing.data_scadenza,
                    "agenda": {"ok": True, "agenda_id": existing.id_appuntamento, "agenda_outcome": "verified_correlation_unchanged"},
                    "calendar_sync": {"ok": True, "skipped": True, "reason": "verified_correlation_unchanged"},
                    "already_exists": True,
                    "proposal": verified_proposal,
                    "remote_hearing": _remote_hearing_extra_from_persisted_item(existing, {}),
                    "correlation_operation_id": binding["operazione_id"],
                    "scheduled_message_id": message_id,
                    "source_message_id": _source_message_id or message_id,
                }
        return None

    def _evento_riunito_verificato(self, manager, area, identificativo):
        database = getattr(manager, "_studio_db", None)
        if database is None:
            return False
        from pct.eventi_unici_repository import EventiUniciRepository

        return EventiUniciRepository(database, self.tenant_id).destinazione_verificata(area, identificativo)

    def _reconcile_document_presidio_deadlines(
        self,
        *,
        fascicolo_id: str,
        document_id: str,
        message_ids: set[str],
        actor: str,
        reason: str,
    ) -> dict[str, Any]:
        """Annulla soltanto derivati automatici che il nuovo filtro esclude.

        Le righe rimangono nello storico con motivazione e audit. Non vengono
        mai toccate scadenze senza l'identita' tecnica del documento sorgente.
        """

        if not self.scadenziario_db_path:
            return {"checked": 0, "cancelled": 0, "agenda_cancelled": 0, "errors": []}
        cleaned_ids = {clean_text(value, 220) for value in message_ids if clean_text(value, 220)}
        if not fascicolo_id or not document_id or not cleaned_ids:
            return {"checked": 0, "cancelled": 0, "agenda_cancelled": 0, "errors": []}

        from pct.agenda import StatoAppuntamento
        from pct.scadenziario import StatoTermine

        markers = {f"PEC_AUDIT:{value}" for value in cleaned_ids}
        manager = self._scadenziario_manager()
        agenda = self._agenda_manager() if self.agenda_db_path else None
        checked = 0
        cancelled = 0
        agenda_cancelled = 0
        cancelled_deadline_ids: list[str] = []
        cancelled_agenda_ids: set[str] = set()
        errors: list[str] = []
        try:
            for deadline in list(manager.tutte(solo_aperte=False)):
                if clean_text(getattr(deadline, "id_fascicolo", ""), 120) != fascicolo_id:
                    continue
                note = str(getattr(deadline, "note", "") or "")
                note_lines = {line.strip() for line in note.splitlines() if line.strip()}
                if not markers.intersection(note_lines):
                    continue
                checked += 1
                deadline_id = clean_text(getattr(deadline, "id", ""), 120)
                if not deadline_id:
                    continue
                if self._evento_riunito_verificato(manager, "scadenze", deadline_id):
                    continue
                if getattr(deadline, "stato", None) != StatoTermine.ANNULLATO:
                    audit_note = (
                        "Presidio documentale automatico annullato: la fonte non contiene "
                        f"un adempimento dell'ufficio. Motivo: {clean_text(reason, 320)}"
                    )
                    manager.aggiorna(
                        deadline_id,
                        stato=StatoTermine.ANNULLATO,
                        completata_il=datetime.now(ROME_TZ).isoformat(timespec="seconds"),
                        note="\n".join(part for part in (note.rstrip(), audit_note) if part),
                    )
                    cancelled += 1
                    cancelled_deadline_ids.append(deadline_id)
                agenda_id = clean_text(getattr(deadline, "id_appuntamento", ""), 120)
                if agenda_id:
                    cancelled_agenda_ids.add(agenda_id)
            if agenda is not None:
                for agenda_id in sorted(cancelled_agenda_ids):
                    try:
                        appointment = agenda.get(agenda_id)
                        if getattr(appointment, "stato", None) != StatoAppuntamento.ANNULLATO:
                            agenda.cambia_stato(agenda_id, StatoAppuntamento.ANNULLATO)
                            agenda_cancelled += 1
                    except Exception as exc:
                        errors.append(clean_text(exc, 300))
        except Exception as exc:
            errors.append(clean_text(exc, 300))

        if cancelled or agenda_cancelled:
            try:
                with self.connect() as conn:
                    self.append_audit(
                        conn,
                        action="pec.document_presidio.reconciled",
                        resource_type="fascicolo_documento",
                        resource_id=_document_presidio_checked_resource_id(
                            fascicolo_id=fascicolo_id,
                            document_id=document_id,
                            sha256="",
                        ),
                        payload={
                            "fascicolo_id": fascicolo_id,
                            "document_id": document_id,
                            "markers": sorted(markers),
                            "cancelled_deadline_ids": cancelled_deadline_ids,
                            "cancelled_agenda_ids": sorted(cancelled_agenda_ids),
                            "reason": clean_text(reason, 500),
                            "parser_version": DOCUMENT_PRESIDIO_PARSER_VERSION,
                        },
                        actor=actor,
                    )
            except Exception as exc:
                errors.append(clean_text(exc, 300))
        return {
            "checked": checked,
            "cancelled": cancelled,
            "agenda_cancelled": agenda_cancelled,
            "errors": errors[:10],
        }

    def reconcile_document_presidia_closed_by_decision(
        self,
        *,
        actor: str = "pec-maintenance",
    ) -> dict[str, Any]:
        """Chiude soltanto residui automatici di una fase ormai decisa.

        Il documento che fissa l'udienza o assegna note può restare nel fascicolo
        anche dopo una sentenza a verbale. Se il controllo PEC ha già qualificato
        una decisione per lo stesso fascicolo, gli appuntamenti e i termini
        documentali precedenti alla decisione non devono rimanere aperti. La
        riconciliazione non tocca attività manuali, date successive alla decisione
        né presìdi di notifica: conserva sempre fonte e storico.
        """

        if not self.scadenziario_db_path:
            return {"decisions": 0, "checked": 0, "completed": 0, "agenda_completed": 0, "errors": []}

        terminal_statuses = (
            "CANCELLED",
            "CLOSED",
            "NOT_REQUIRED",
            "PROOF_DEPOSITED",
        )
        placeholders = ",".join("?" for _ in terminal_statuses)
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT id, fascicolo_id, source_effective_at, notification_case
                FROM pec_legal_notification_presidia
                WHERE tenant_id=?
                  AND status NOT IN ({placeholders})
                  AND (
                    LOWER(notification_case) LIKE '%judgment%'
                    OR LOWER(notification_case) LIKE '%sentenza%'
                  )
                  AND TRIM(fascicolo_id)<>''
                ORDER BY source_effective_at DESC, id DESC
                """,
                (self.tenant_id, *terminal_statuses),
            ).fetchall()

        decision_days: dict[str, str] = {}
        decision_ids: dict[str, list[str]] = {}
        for row in rows:
            fascicolo_id = clean_text(row["fascicolo_id"], 120)
            decision_day = clean_text(row["source_effective_at"], 40)[:10]
            presidio_id = clean_text(row["id"], 120)
            if not fascicolo_id or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", decision_day):
                continue
            # La prima riga è la decisione più recente: una fase precedente si
            # considera definita fino a quella data, mai oltre.
            decision_days.setdefault(fascicolo_id, decision_day)
            if presidio_id:
                decision_ids.setdefault(fascicolo_id, []).append(presidio_id)

        if not decision_days:
            return {"decisions": 0, "checked": 0, "completed": 0, "agenda_completed": 0, "errors": []}

        from pct.agenda import StatoAppuntamento
        from pct.scadenziario import StatoTermine

        manager = self._scadenziario_manager()
        agenda = self._agenda_manager() if self.agenda_db_path else None
        checked = 0
        completed = 0
        agenda_completed = 0
        completed_deadline_ids: list[str] = []
        completed_agenda_ids: set[str] = set()
        errors: list[str] = []
        for deadline in list(manager.tutte(solo_aperte=False)):
            fascicolo_id = clean_text(getattr(deadline, "id_fascicolo", ""), 120)
            decision_day = decision_days.get(fascicolo_id, "")
            if not decision_day or getattr(deadline, "stato", None) != StatoTermine.APERTO:
                continue
            due_day = clean_text(getattr(deadline, "data_scadenza", ""), 20)[:10]
            note = str(getattr(deadline, "note", "") or "")
            if due_day > decision_day or "PEC_AUDIT:docpresidio:" not in note:
                continue
            checked += 1
            deadline_id = clean_text(getattr(deadline, "id", ""), 120)
            if not deadline_id:
                continue
            note_line = (
                "Presidio documentale automatico completato: il provvedimento "
                "decisorio successivo ha definito la fase processuale."
            )
            try:
                manager.aggiorna(
                    deadline_id,
                    stato=StatoTermine.COMPLETATO,
                    completata_il=datetime.now(ROME_TZ).isoformat(timespec="seconds"),
                    note="\n".join(part for part in (note.rstrip(), note_line) if part),
                )
                completed += 1
                completed_deadline_ids.append(deadline_id)
                agenda_id = clean_text(getattr(deadline, "id_appuntamento", ""), 120)
                if agenda_id:
                    completed_agenda_ids.add(agenda_id)
            except Exception as exc:
                errors.append(clean_text(exc, 300))

        if agenda is not None:
            for agenda_id in sorted(completed_agenda_ids):
                try:
                    appointment = agenda.get(agenda_id)
                    if getattr(appointment, "stato", None) != StatoAppuntamento.COMPLETATO:
                        agenda.cambia_stato(agenda_id, StatoAppuntamento.COMPLETATO)
                        agenda_completed += 1
                except KeyError:
                    # La scadenza conserva lo storico anche quando il relativo
                    # appuntamento era già stato rimosso dal calendario.
                    continue
                except Exception as exc:
                    errors.append(clean_text(exc, 300))

        if completed or agenda_completed:
            try:
                with self.connect() as conn:
                    self.append_audit(
                        conn,
                        action="pec.document_presidio.closed_by_decision",
                        resource_type="agenda_scadenziario",
                        resource_id="document_presidia",
                        payload={
                            "decision_days": decision_days,
                            "decision_presidio_ids": decision_ids,
                            "completed_deadline_ids": completed_deadline_ids,
                            "completed_agenda_ids": sorted(completed_agenda_ids),
                            "parser_version": DOCUMENT_PRESIDIO_PARSER_VERSION,
                        },
                        actor=actor,
                    )
            except Exception as exc:
                errors.append(clean_text(exc, 300))
        return {
            "decisions": len(decision_days),
            "checked": checked,
            "completed": completed,
            "agenda_completed": agenda_completed,
            "errors": errors[:10],
        }

    def _document_presidio_enrich_existing_deadline(
        self,
        *,
        existing_deadline: dict[str, Any],
        message_id: str,
        fascicolo_id: str,
        proposal: dict[str, Any],
        report_payload: dict[str, Any],
        actor: str,
    ) -> dict[str, Any]:
        deadline_id = clean_text(existing_deadline.get("id") or existing_deadline.get("deadline_id") or "", 120)
        if not deadline_id:
            return dict(existing_deadline)
        try:
            manager = self._scadenziario_manager()
            item = manager.get(deadline_id)
        except Exception:
            item = None
        if item is None:
            return dict(existing_deadline)
        remote_extra = _remote_hearing_deadline_extra(report_payload, proposal)
        remote_note_lines = _remote_hearing_note_lines(report_payload, proposal)
        updates = _remote_hearing_updates_for_existing(item, remote_extra, remote_note_lines)
        marker = f"PEC_AUDIT:{message_id}"
        current_note = str(updates.get("note") or getattr(item, "note", "") or "")
        note_lines = {line.strip() for line in current_note.splitlines() if line.strip()}
        if marker not in note_lines:
            updates["note"] = "\n".join(part for part in (current_note.strip(), marker) if part)
        if updates:
            try:
                item = manager.aggiorna(deadline_id, **updates)
            except Exception:
                pass
        agenda = self._sync_pec_deadline_to_agenda(
            message_id=message_id,
            title=str(getattr(item, "titolo", "") or proposal.get("title") or "Udienza"),
            target_date=str(
                getattr(item, "operational_due_at", "")
                or getattr(item, "data_scadenza", "")
                or proposal.get("due_date")
                or ""
            ),
            proposal=proposal,
            report=report_payload,
            linked_fascicolo_id=fascicolo_id,
            deadline_id=deadline_id,
            actor=actor,
        )
        agenda_id = clean_text((agenda or {}).get("agenda_id") or "", 120)
        if agenda_id and agenda_id != clean_text(getattr(item, "id_appuntamento", "") or "", 120):
            try:
                item = manager.aggiorna(deadline_id, id_appuntamento=agenda_id)
            except Exception:
                pass
        enriched = dict(existing_deadline)
        enriched.update(
            {
                "id": deadline_id,
                "deadline_id": deadline_id,
                "agenda_id": agenda_id or clean_text(getattr(item, "id_appuntamento", "") or "", 120),
                "hearing_mode": clean_text(getattr(item, "hearing_mode", "") or "", 80),
                "hearing_time": clean_text(getattr(item, "hearing_time", "") or "", 80),
                "enriched": bool(updates),
            }
        )
        return enriched

    def _document_presidio_prefixed_deadline(self, fascicolo: Any, *, today: date) -> dict[str, str]:
        """Rileva una scadenza futura gia' presidiata prima di leggere i documenti."""

        fascicolo_id = clean_text(getattr(fascicolo, "id", "") or "", 80)
        for field, label in (
            ("data_prossima_udienza", "fascicolo.data_prossima_udienza"),
            ("data_prima_udienza", "fascicolo.data_prima_udienza"),
        ):
            parsed = _date_from_iso_or_it(str(getattr(fascicolo, field, "") or ""))
            if parsed and parsed >= today:
                return {"source": label, "due_date": parsed.isoformat(), "fascicolo_id": fascicolo_id}

        try:
            prossima = getattr(fascicolo, "prossima_scadenza", None)
        except Exception:
            prossima = None
        if prossima is not None:
            parsed = _date_from_iso_or_it(str(getattr(prossima, "data", "") or ""))
            if parsed and parsed >= today:
                return {
                    "source": "fascicolo.attivita",
                    "due_date": parsed.isoformat(),
                    "fascicolo_id": fascicolo_id,
                    "activity_id": clean_text(getattr(prossima, "id", "") or "", 80),
                    "title": clean_text(getattr(prossima, "titolo", "") or "", 160),
                }

        if not self.scadenziario_db_path or not fascicolo_id:
            return {}
        try:
            manager = self._scadenziario_manager()
            for item in manager.tutte(solo_aperte=False):
                if str(getattr(item, "id_fascicolo", "") or "") != fascicolo_id:
                    continue
                parsed = _date_from_iso_or_it(str(getattr(item, "data_scadenza", "") or ""))
                if not parsed or parsed < today:
                    continue
                raw_status = getattr(item, "stato", "")
                status = clean_text(getattr(raw_status, "value", raw_status) or "", 80).upper()
                if status in {"COMPLETATO", "ANNULLATO"}:
                    continue
                return {
                    "source": "scadenziario",
                    "due_date": parsed.isoformat(),
                    "fascicolo_id": fascicolo_id,
                    "deadline_id": clean_text(getattr(item, "id", "") or "", 80),
                    "title": clean_text(getattr(item, "titolo", "") or "", 160),
                }
        except Exception:
            return {}
        return {}

    def _upsert_document_presidio_activity(
        self,
        fascicoli_manager: Any,
        *,
        fascicolo_id: str,
        document_id: str,
        message_id: str,
        legacy_message_id: str = "",
        kind: str,
        target_date: str,
        title: str,
        description: str,
        agenda_id: str,
        allow_date_fallback: bool = True,
        deferred_save_ids: set[str] | None = None,
    ) -> dict[str, Any]:
        try:
            from pct.fascicoli import TipoAttivita
        except Exception as exc:
            return {"ok": False, "message": f"Attività fascicolo non aggiornata: {exc}"}
        activity_type = TipoAttivita.UDIENZA if kind == "udienza" else TipoAttivita.TERMINE_SCADENZA
        marker = f"PEC_DOCUMENT_PRESIDIO:{message_id}"
        legacy_marker = f"PEC_DOCUMENT_PRESIDIO:{legacy_message_id}" if legacy_message_id else ""
        fascicolo = fascicoli_manager.get(fascicolo_id)
        if not fascicolo:
            return {"ok": False, "message": "Fascicolo non trovato per presidio documentale."}
        for existing in list(getattr(fascicolo, "attivita", []) or []):
            existing_note = str(getattr(existing, "note", "") or "")
            note_lines = {line.strip() for line in existing_note.splitlines() if line.strip()}
            same_marker = marker in note_lines or bool(legacy_marker and legacy_marker in note_lines)
            same_date = str(getattr(existing, "data", "") or "")[:10] == target_date[:10]
            same_type = getattr(existing, "tipo", None) == activity_type
            if same_marker or (
                allow_date_fallback
                and same_date
                and same_type
                and clean_text(getattr(existing, "titolo", "") or "") == clean_text(title)
            ):
                updates: dict[str, Any] = {}
                if agenda_id and agenda_id != str(getattr(existing, "id_appuntamento", "") or ""):
                    updates["id_appuntamento"] = agenda_id
                if document_id and not str(getattr(existing, "id_documento", "") or ""):
                    updates["id_documento"] = document_id
                if description and clean_text(getattr(existing, "descrizione", "") or "", 1600) != clean_text(description, 1600):
                    updates["descrizione"] = description
                current_note = str(getattr(existing, "note", "") or "")
                note_parts = [
                    current_note,
                    marker if marker not in current_note else "",
                    "Fonte: documento fascicolo indicizzato da Lex AI."
                    if "Fonte: documento fascicolo indicizzato da Lex AI." not in current_note
                    else "",
                    f"Scadenza/agenda collegate: {agenda_id}"
                    if agenda_id and f"Scadenza/agenda collegate: {agenda_id}" not in current_note
                    else "",
                ]
                updated_note = "\n".join(part for part in note_parts if part).strip()
                if updated_note != current_note.strip():
                    updates["note"] = updated_note
                if updates:
                    try:
                        fascicoli_manager.aggiorna_attivita(
                            fascicolo_id,
                            str(getattr(existing, "id", "")),
                            persist=deferred_save_ids is None,
                            **updates,
                        )
                        if deferred_save_ids is not None:
                            deferred_save_ids.add(fascicolo_id)
                    except Exception:
                        pass
                return {"ok": True, "already_exists": True, "activity_id": str(getattr(existing, "id", "") or "")}
        try:
            created = fascicoli_manager.aggiungi_attivita(
                fascicolo_id,
                activity_type,
                target_date[:10],
                title,
                persist=deferred_save_ids is None,
            )
            note = "\n".join(
                part
                for part in (
                    marker,
                    "Fonte: documento fascicolo indicizzato da Lex AI.",
                    f"Scadenza/agenda collegate: {agenda_id}" if agenda_id else "",
                )
                if part
            )
            fascicoli_manager.aggiorna_attivita(
                fascicolo_id,
                str(getattr(created, "id", "") or ""),
                persist=deferred_save_ids is None,
                descrizione=description,
                note=note,
                id_documento=document_id,
                id_appuntamento=agenda_id,
            )
            if deferred_save_ids is not None:
                deferred_save_ids.add(fascicolo_id)
            return {"ok": True, "created": True, "activity_id": str(getattr(created, "id", "") or "")}
        except Exception as exc:
            return {"ok": False, "message": f"Attività fascicolo non registrata: {exc}"}

    def recover_missing_hearings_from_fascicolo_documents(
        self,
        *,
        limit: int = 50,
        actor: str = "scheduler",
        regenerate_mirror: bool = True,
        progress_callback: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Recupera da Lex AI udienze, termini e attività operative presenti nei documenti del fascicolo."""

        report: dict[str, Any] = {
            "provider": DOCUMENT_PRESIDIO_EVENT_TYPE,
            "checked_fascicoli": 0,
            "checked_documents": 0,
            "skipped_unchanged_fascicoli": 0,
            "skipped_unchanged_documents": 0,
            "inventory_classified_documents": 0,
            "registry_documents": 0,
            "registry_updates": 0,
            "skipped_deferred_fascicoli": 0,
            "skipped_deferred_documents": 0,
            "persisted_fascicolo_states": 0,
            "partial_fascicoli": 0,
            "resumed_partial_fascicoli": 0,
            "document_budget": max(1, int(limit or 50)),
            "fascicolo_budget": max(1, int(limit or 50)),
            "processed_new_documents": 0,
            "pending_fascicoli": 0,
            "pending_new_or_changed_documents": 0,
            "new_or_changed_documents": 0,
            "already_checked": 0,
            "indexed_documents": 0,
            "indexing_skipped": 0,
            "indexed_without_matching_record": 0,
            "candidate_dates": 0,
            "skipped_non_actionable_candidates": 0,
            "reconciled_non_actionable_deadlines": 0,
            "reconciled_non_actionable_agenda": 0,
            "scheduled": 0,
            "already_presided": 0,
            "past_remote_hearings_recorded": 0,
            "skipped_prefixed_deadline": 0,
            "skipped_non_blocking_documents": 0,
            "skipped": 0,
            "retry_locked_documents": 0,
            "transient_errors": [],
            "errors": [],
            "items": [],
            "notification_jobs": [],
        }
        if not self.fascicoli_db_path:
            return {**report, "skipped_service": True, "reason": "archivio_fascicoli_non_configurato"}
        if not self.scadenziario_db_path and not self.agenda_db_path:
            return {**report, "skipped_service": True, "reason": "agenda_scadenziario_non_configurati"}
        try:
            from pct.document_intelligence.sources import collect_fascicolo_document_sources

            fascicoli_manager = self._fascicoli_manager()
            service = self._document_ai_service_for_fascicoli(fascicoli_manager)
            fascicoli = fascicoli_manager.tutti(archiviati=False)
        except Exception as exc:
            return {**report, "skipped_service": True, "reason": f"runtime_lex_non_disponibile: {exc}"}

        user_context = {"user_id": actor, "skip_permission_check": True}
        today = datetime.now(ROME_TZ).date()
        checked_resource_ids = self._document_presidio_checked_resource_ids()
        ever_checked_resource_ids = self._document_presidio_ever_checked_resource_ids()
        checked_fascicolo_ids = self._document_presidio_checked_fascicolo_ids()
        latest_fascicolo_states = self._document_presidio_latest_fascicolo_states()
        completed_fascicolo_fingerprints: dict[str, str] = {}
        deferred_fascicolo_fingerprints: dict[str, str] = {}
        partial_fascicolo_fingerprints: dict[str, str] = {}
        for fascicolo_id, payload in latest_fascicolo_states.items():
            if clean_text(payload.get("parser_version") or "", 120) != DOCUMENT_PRESIDIO_PARSER_VERSION:
                continue
            fingerprint = clean_text(payload.get("fascicolo_fingerprint") or "", 80)
            if not fingerprint:
                continue
            status = clean_text(payload.get("status") or "", 80)
            if status == "complete":
                completed_fascicolo_fingerprints[fascicolo_id] = fingerprint
                continue
            if status == "partial":
                partial_fascicolo_fingerprints[fascicolo_id] = fingerprint
                continue
            resume_after = _date_from_iso_or_it(clean_text(payload.get("resume_after") or "", 20))
            if status == "deferred" and resume_after and resume_after >= today:
                deferred_fascicolo_fingerprints[fascicolo_id] = fingerprint
        reusable_fascicolo_fingerprints = {
            **completed_fascicolo_fingerprints,
            **deferred_fascicolo_fingerprints,
        }
        fascicolo_fingerprints = {
            str(getattr(fascicolo, "id", "") or ""): _document_presidio_fascicolo_fingerprint(fascicolo)
            for fascicolo in fascicoli
            if str(getattr(fascicolo, "id", "") or "")
        }
        changed_fascicolo_ids = {
            fascicolo_id
            for fascicolo_id, fingerprint in fascicolo_fingerprints.items()
            if reusable_fascicolo_fingerprints.get(fascicolo_id) != fingerprint
        }
        ai_priority_by_fascicolo = (
            _document_presidio_ai_priority_by_fascicolo(
                fascicoli_db_path=self.fascicoli_db_path,
                tenant_id=self.tenant_id,
                fascicolo_ids=changed_fascicolo_ids,
            )
            if changed_fascicolo_ids
            else {}
        )
        report["ai_priority_fascicoli"] = len(ai_priority_by_fascicolo)
        document_budget = int(report["document_budget"])
        fascicolo_budget = max(1, int(report["fascicolo_budget"]))
        if document_budget <= 3:
            max_documents_per_fascicolo = document_budget
        else:
            max_documents_per_fascicolo = min(10, max(3, document_budget // 3))
        report["max_documents_per_fascicolo"] = max_documents_per_fascicolo
        processed_new_documents = 0
        visited_fascicoli = 0
        activity_fascicolo_ids: set[str] = set()
        pending_fascicolo_ids = set(changed_fascicolo_ids)

        def fascicolo_presidio_sort_key(item: Any) -> tuple[int, int, int, int, int, int, int, str, str]:
            priority = _document_presidio_fascicolo_priority(item, today=today)
            fascicolo_id = clean_text(getattr(item, "id", "") or "", 80)
            ai_priority = ai_priority_by_fascicolo.get(fascicolo_id, 9)
            touched = 1 if fascicolo_id in checked_fascicolo_ids else 0
            current_fingerprint = fascicolo_fingerprints.get(fascicolo_id, "")
            unchanged = int(
                bool(current_fingerprint)
                and reusable_fascicolo_fingerprints.get(fascicolo_id) == current_fingerprint
            )
            pending_partial = int(
                not current_fingerprint
                or partial_fascicolo_fingerprints.get(fascicolo_id) != current_fingerprint
            )
            pending_document = _document_presidio_pending_document_priority(
                item,
                checked_resource_ids=checked_resource_ids,
                ever_checked_resource_ids=ever_checked_resource_ids,
            )
            return (
                unchanged,
                pending_document[0],
                pending_document[1],
                pending_document[2],
                ai_priority,
                pending_partial,
                touched,
                priority[1],
                priority[2],
            )

        fascicoli = sorted(
            fascicoli,
            key=fascicolo_presidio_sort_key,
        )
        for index, fascicolo in enumerate(fascicoli):
            fascicolo_id = str(getattr(fascicolo, "id", "") or "")
            if not fascicolo_id:
                continue
            fascicolo_fingerprint = fascicolo_fingerprints[fascicolo_id]
            document_count = len(list(getattr(fascicolo, "documenti", []) or []))
            if completed_fascicolo_fingerprints.get(fascicolo_id) == fascicolo_fingerprint:
                report["skipped_unchanged_fascicoli"] += 1
                report["skipped_unchanged_documents"] += document_count
                continue
            if deferred_fascicolo_fingerprints.get(fascicolo_id) == fascicolo_fingerprint:
                report["skipped_deferred_fascicoli"] += 1
                report["skipped_deferred_documents"] += document_count
                continue
            if processed_new_documents >= document_budget:
                report["pending_fascicoli"] += max(0, len(fascicoli) - index)
                break
            if visited_fascicoli >= fascicolo_budget:
                report["pending_fascicoli"] += max(0, len(fascicoli) - index)
                break
            report["checked_fascicoli"] += 1
            visited_fascicoli += 1
            if partial_fascicolo_fingerprints.get(fascicolo_id) == fascicolo_fingerprint:
                report["resumed_partial_fascicoli"] += 1

            def mark_fascicolo_complete(reason: str) -> None:
                persisted = self._append_document_presidio_fascicolo_visited(
                    fascicolo_id=fascicolo_id,
                    fascicolo_fingerprint=fascicolo_fingerprint,
                    document_count=document_count,
                    actor=actor,
                    status="complete",
                    reason=reason,
                )
                completed_fascicolo_fingerprints[fascicolo_id] = fascicolo_fingerprint
                pending_fascicolo_ids.discard(fascicolo_id)
                if persisted:
                    report["persisted_fascicolo_states"] += 1

            def mark_fascicolo_partial(reason: str) -> None:
                persisted = self._append_document_presidio_fascicolo_visited(
                    fascicolo_id=fascicolo_id,
                    fascicolo_fingerprint=fascicolo_fingerprint,
                    document_count=document_count,
                    actor=actor,
                    status="partial",
                    reason=reason,
                )
                partial_fascicolo_fingerprints[fascicolo_id] = fascicolo_fingerprint
                report["partial_fascicoli"] += 1
                if persisted:
                    report["persisted_fascicolo_states"] += 1

            try:
                sources = collect_fascicolo_document_sources(
                    tenant_id=self.tenant_id,
                    fascicolo_id=fascicolo_id,
                    fascicolo=fascicolo,
                    documents_root=str(self.fascicoli_docs_path or self.fascicoli_db_path.parent / "documenti"),
                )
                report["checked_documents"] += len(sources)
                if not sources:
                    mark_fascicolo_complete("nessun_documento_da_analizzare")
                    continue
                source_resource_ids = {
                    id(source): _document_presidio_checked_resource_id(
                        fascicolo_id=fascicolo_id,
                        document_id=source.source_id or source.filename,
                        sha256=source.sha256,
                    )
                    for source in sources
                }
                unchecked_sources_all = [
                    source
                    for source in sources
                    if source_resource_ids.get(id(source)) not in checked_resource_ids
                ]
                payments = getattr(fascicolo, "pagamenti", {}) or {}
                pending_marker = payments.get("_presidio_documentale") if isinstance(payments, dict) else {}
                pending_marker = pending_marker if isinstance(pending_marker, dict) else {}
                explicit_document_ids = {
                    clean_text(value, 120)
                    for value in list(pending_marker.get("document_ids") or [])
                    if clean_text(value, 120)
                }
                marker_document_id = clean_text(pending_marker.get("document_id") or "", 120)
                if marker_document_id:
                    explicit_document_ids.add(marker_document_id)
                unchecked_sources_all = sorted(
                    unchecked_sources_all,
                    key=lambda source: (
                        0 if clean_text(source.source_id or "", 120) in explicit_document_ids else 1,
                        *_document_presidio_source_priority(source),
                    ),
                )
                already_checked = len(sources) - len(unchecked_sources_all)
                report["already_checked"] += already_checked
                if not unchecked_sources_all:
                    mark_fascicolo_complete("documenti_gia_acquisiti")
                    continue
                remaining_budget = document_budget - processed_new_documents
                if remaining_budget <= 0:
                    report["pending_new_or_changed_documents"] += len(unchecked_sources_all)
                    break
                per_fascicolo_budget = min(remaining_budget, max_documents_per_fascicolo)
                unchecked_sources = unchecked_sources_all[:per_fascicolo_budget]
                if len(unchecked_sources_all) > per_fascicolo_budget:
                    report["pending_new_or_changed_documents"] += len(unchecked_sources_all) - per_fascicolo_budget
                report["new_or_changed_documents"] += len(unchecked_sources)
                processed_new_documents += len(unchecked_sources)
                report["processed_new_documents"] = processed_new_documents
                unchecked_source_by_warning_name = {
                    source.filename.casefold(): source
                    for source in unchecked_sources
                    if source.filename
                }
                unchecked_source_by_warning_name.update(
                    {
                        source.safe_filename.casefold(): source
                        for source in unchecked_sources
                        if source.safe_filename
                    }
                )
                if progress_callback is not None:
                    try:
                        progress_callback(
                            {
                                "phase": "document_indexing",
                                "fascicolo_id": fascicolo_id,
                                "documents": [
                                    {
                                        "document_id": clean_text(source.source_id or "", 120),
                                        "filename": clean_text(source.filename or source.safe_filename or "", 260),
                                        "sha256": clean_text(source.sha256 or "", 80),
                                    }
                                    for source in unchecked_sources
                                ],
                                "started_at": iso_now(),
                            }
                        )
                    except Exception:
                        pass
                indexing = service.process_lex_indexing_sources(
                    self.tenant_id,
                    fascicolo_id,
                    unchecked_sources,
                    user_context,
                    retry_errors=True,
                )
                report["indexed_documents"] += int(getattr(indexing, "indexed", 0) or 0)
                report["indexing_skipped"] += int(getattr(indexing, "skipped", 0) or 0)
                transient_warnings, hard_warnings = _document_presidio_transient_warnings(indexing)
                if transient_warnings:
                    report["retry_locked_documents"] += len(transient_warnings)
                    for warning in transient_warnings[:5]:
                        report["transient_errors"].append(f"{fascicolo_id}: {warning}")
                hard_error_count = 0
                non_blocking_checked_rows: list[dict[str, Any]] = []
                for warning in hard_warnings:
                    non_blocking_reason = _document_presidio_non_blocking_warning(warning)
                    if not non_blocking_reason:
                        if hard_error_count < 5:
                            report["errors"].append(f"{fascicolo_id}: {warning}")
                        hard_error_count += 1
                        continue
                    report["skipped_non_blocking_documents"] += 1
                    source = _document_presidio_warning_source(warning, unchecked_source_by_warning_name)
                    if source is not None:
                        checked_resource = source_resource_ids.get(id(source), "")
                        non_blocking_checked_rows.append(
                            {
                                "resource_id": checked_resource,
                                "fascicolo_id": fascicolo_id,
                                "document_id": source.source_id,
                                "document_ai_id": "",
                                "filename": source.filename,
                                "sha256": source.sha256,
                                "candidates": 0,
                                "status": "skipped_non_blocking",
                                "reason": non_blocking_reason,
                            }
                        )
                    if len(report["items"]) < 30:
                        report["items"].append(
                            {
                                "status": "skipped_non_blocking_document",
                                "fascicolo_id": fascicolo_id,
                                "document": clean_text(getattr(source, "filename", "") if source is not None else str(warning).split(":", 1)[0], 260),
                                "reason": non_blocking_reason,
                            }
                        )
                if non_blocking_checked_rows:
                    self._append_document_presidio_checked_batch(
                        rows=non_blocking_checked_rows,
                        actor=actor,
                    )
                    checked_resource_ids.update(
                        clean_text(row.get("resource_id") or "", 180)
                        for row in non_blocking_checked_rows
                        if clean_text(row.get("resource_id") or "", 180)
                    )
                try:
                    records = service.list_fascicolo_documents(self.tenant_id, fascicolo_id, user_context)
                except Exception as exc:
                    if _is_transient_sqlite_busy(exc):
                        report["retry_locked_documents"] += len(unchecked_sources)
                        report["transient_errors"].append(
                            f"{fascicolo_id}: elenco documenti Lex rinviato ({exc})"
                        )
                    else:
                        report["errors"].append(f"{fascicolo_id}: elenco documenti Lex non leggibile ({exc})")
                    mark_fascicolo_partial("lettura_documenti_da_riprendere")
                    continue
                source_by_sha = {source.sha256: source for source in unchecked_sources if source.sha256}
                source_by_name = {source.filename.casefold(): source for source in unchecked_sources if source.filename}
                source_by_name.update({source.safe_filename.casefold(): source for source in unchecked_sources if source.safe_filename})
                seen_document_candidates: set[tuple[str, str, str, str]] = set()
                processed_source_keys: set[int] = set()
                processed_checked_rows: list[dict[str, Any]] = []
                for record in records:
                    if str(getattr(record, "status", "") or "") != "ready":
                        continue
                    source = source_by_sha.get(str(getattr(record, "sha256", "") or "")) or source_by_name.get(
                        str(getattr(record, "original_filename", "") or "").casefold()
                    )
                    if source is None:
                        continue
                    source_key = id(source)
                    if source_key in processed_source_keys:
                        continue
                    processed_source_keys.add(source_key)
                    matching_records = []
                    for candidate_record in records:
                        if str(getattr(candidate_record, "status", "") or "") != "ready":
                            continue
                        candidate_source = source_by_sha.get(
                            str(getattr(candidate_record, "sha256", "") or "")
                        ) or source_by_name.get(
                            str(getattr(candidate_record, "original_filename", "") or "").casefold()
                        )
                        if candidate_source is source:
                            matching_records.append(candidate_record)
                    text = ""
                    selected_record = record
                    read_errors: list[Exception] = []
                    for candidate_record in matching_records:
                        try:
                            candidate_extracted = service.get_fascicolo_document_text(
                                self.tenant_id,
                                fascicolo_id,
                                str(getattr(candidate_record, "id", "") or ""),
                                user_context,
                            )
                        except Exception as exc:
                            read_errors.append(exc)
                            continue
                        candidate_text = clean_text(getattr(candidate_extracted, "text", "") or "", 50000)
                        if not candidate_text:
                            continue
                        selected_record = candidate_record
                        text = candidate_text
                        break
                    record = selected_record
                    if not text:
                        transient_error = next((exc for exc in read_errors if _is_transient_sqlite_busy(exc)), None)
                        if transient_error is not None:
                            report["retry_locked_documents"] += 1
                            report["transient_errors"].append(
                                f"{fascicolo_id}/{source.filename}: testo Lex rinviato ({transient_error})"
                            )
                            continue
                        if read_errors:
                            report["errors"].append(
                                f"{fascicolo_id}/{source.filename}: testo Lex non leggibile ({read_errors[0]})"
                            )
                            continue
                        report["errors"].append(
                            f"{fascicolo_id}/{source.filename}: documento indicizzato senza testo estraibile"
                        )
                        continue
                    document_name = clean_text(source.filename or getattr(record, "original_filename", "") or "Documento fascicolo", 240)
                    registry_outcome = apply_fascicolo_registry_automation(
                        fascicoli_repository=fascicoli_manager,
                        fascicolo_id=fascicolo_id,
                        text=text,
                        document_metadata={
                            "documento_id": source.source_id,
                            "document_id": str(getattr(record, "id", "") or ""),
                            "filename": document_name,
                            "sha256": str(getattr(record, "sha256", "") or source.sha256 or ""),
                        },
                        actor=actor,
                        persist=False,
                    )
                    if registry_outcome.found:
                        report["registry_documents"] += 1
                        if registry_outcome.applied:
                            report["registry_updates"] += 1
                            activity_fascicolo_ids.add(fascicolo_id)
                    document_candidate_count = 0
                    source_priority = _document_presidio_source_priority(source)[0]
                    ai_signal_rank = _document_presidio_ai_signal_rank(document_name, text)
                    analyze_procedural_dates = source_priority < 2 or ai_signal_rank < 9
                    if not analyze_procedural_dates:
                        report["inventory_classified_documents"] += 1
                    procedural_candidates = (
                        extract_procedural_dates({document_name: text}, plain_text="")
                        if analyze_procedural_dates
                        else []
                    )
                    occurrence_counts: dict[tuple[str, str, str], int] = {}
                    stable_candidates: list[dict[str, Any]] = []
                    for raw_candidate in procedural_candidates:
                        candidate = dict(raw_candidate)
                        occurrence_key = (
                            _procedural_date_kind(candidate),
                            clean_text(candidate.get("date") or "", 20),
                            clean_text(candidate.get("time") or "", 10).replace(".", ":"),
                        )
                        occurrence = occurrence_counts.get(occurrence_key, 0)
                        occurrence_counts[occurrence_key] = occurrence + 1
                        candidate["_presidio_ordinal"] = occurrence
                        stable_candidates.append(candidate)
                    procedural_candidates = stable_candidates
                    candidate_groups: dict[tuple[str, str, str], set[str]] = {}
                    source_identity = source.source_id or str(getattr(record, "id", "") or "")
                    for candidate in procedural_candidates:
                        candidate_kind = _procedural_date_kind(candidate)
                        candidate_date = clean_text(candidate.get("date") or "", 20)
                        if candidate_kind not in {"udienza", "termine"} or not candidate_date:
                            continue
                        base_key = (source_identity, candidate_kind, candidate_date)
                        candidate_groups.setdefault(base_key, set()).add(
                            _document_presidio_candidate_discriminator(candidate)
                        )
                    claimed_legacy_groups: set[tuple[str, str, str]] = set()
                    document_hearing_count = sum(
                        1 for candidate in procedural_candidates if _procedural_date_kind(candidate) == "udienza"
                    )
                    for candidate in procedural_candidates:
                        kind = _procedural_date_kind(candidate)
                        if kind not in {"udienza", "termine"}:
                            continue
                        target_date = clean_text(candidate.get("date") or "", 20)
                        discriminator = _document_presidio_candidate_discriminator(candidate)
                        base_key = (source_identity, kind, target_date)
                        dedupe_key = (*base_key, discriminator)
                        if dedupe_key in seen_document_candidates:
                            continue
                        seen_document_candidates.add(dedupe_key)
                        allow_date_fallback = len(candidate_groups.get(base_key, set())) <= 1
                        parsed_day = _date_from_iso_or_it(target_date)
                        if not parsed_day:
                            report["skipped"] += 1
                            continue
                        legacy_message_id = _document_presidio_message_id(
                            fascicolo_id=fascicolo_id,
                            document_id=source.source_id or str(getattr(record, "id", "") or ""),
                            kind=kind,
                            date_value=target_date,
                        )
                        message_id = _document_presidio_message_id(
                            fascicolo_id=fascicolo_id,
                            document_id=source.source_id or str(getattr(record, "id", "") or ""),
                            kind=kind,
                            date_value=target_date,
                            discriminator=discriminator,
                        )
                        actionable, exclusion_reason = _document_presidio_candidate_is_actionable(
                            candidate,
                            kind=kind,
                            document_name=document_name,
                            document_text=text,
                        )
                        if not actionable:
                            reconciliation = self._reconcile_document_presidio_deadlines(
                                fascicolo_id=fascicolo_id,
                                document_id=source.source_id or str(getattr(record, "id", "") or ""),
                                message_ids={message_id, legacy_message_id},
                                actor=actor,
                                reason=exclusion_reason,
                            )
                            report["skipped_non_actionable_candidates"] += 1
                            report["reconciled_non_actionable_deadlines"] += int(reconciliation.get("cancelled") or 0)
                            report["reconciled_non_actionable_agenda"] += int(reconciliation.get("agenda_cancelled") or 0)
                            report["errors"].extend(list(reconciliation.get("errors") or [])[:3])
                            if len(report["items"]) < 30:
                                report["items"].append(
                                    {
                                        "status": "skipped_non_actionable_candidate",
                                        "fascicolo_id": fascicolo_id,
                                        "document": document_name,
                                        "due_date": target_date,
                                        "kind": kind,
                                        "reason": exclusion_reason,
                                        "reconciliation": reconciliation,
                                    }
                                )
                            continue
                        profile = _document_presidio_profile(fascicolo, document_name=document_name, candidate=candidate)
                        attachment = {
                            "filename": document_name,
                            "content_type": source.mime_type or "",
                            "classification": "atto",
                            "ocr_text": text,
                        }
                        parsed = {
                            "headers": {"subject": document_name, "date": iso_now()},
                            "body": {"text": "", "html": ""},
                            "fields": {},
                            "rg_candidates": [_fascicolo_rg_display(fascicolo)] if _fascicolo_rg_display(fascicolo) else [],
                            "procedural_dates": [candidate],
                            "procedural_profile": profile,
                            "attachments": [attachment],
                        }
                        remote_hearing_parsed = dict(parsed)
                        remote_hearing_parsed["procedural_profile"] = {}
                        remote_hearing = build_remote_hearing_profile(remote_hearing_parsed, [attachment])
                        active_remote_hearing = _remote_hearing_for_procedural_candidate(
                            remote_hearing,
                            candidate,
                            kind=kind,
                            document_text=text,
                            group_size=document_hearing_count,
                        )
                        if active_remote_hearing:
                            profile["remote_hearing"] = active_remote_hearing
                        proposal = _document_presidio_deadline_proposal(
                            parsed,
                            candidate,
                            kind=kind,
                            document_name=document_name,
                            document_id=source.source_id or str(getattr(record, "id", "") or ""),
                        )
                        report_payload = {
                            "event_type": DOCUMENT_PRESIDIO_EVENT_TYPE,
                            "blocking": False,
                            "issues": [],
                            "procedural_profile": profile,
                            "remote_hearing": active_remote_hearing,
                            "deadline_proposal": proposal,
                            "document_presidio": {
                                "source": "lex_document_intelligence",
                                "document_id": source.source_id,
                                "document_ai_id": str(getattr(record, "id", "") or ""),
                                "filename": document_name,
                                "sha256": str(getattr(record, "sha256", "") or source.sha256 or ""),
                                "retrieval_metadata": dict(source.metadata),
                                "remote_hearing_evidence": remote_hearing,
                            },
                        }
                        activity_description = _document_presidio_activity_description(proposal, report_payload)
                        if parsed_day < today:
                            if kind == "udienza" and active_remote_hearing:
                                report["candidate_dates"] += 1
                                report["past_remote_hearings_recorded"] += 1
                                document_candidate_count += 1
                                activity = self._upsert_document_presidio_activity(
                                    fascicoli_manager,
                                    fascicolo_id=fascicolo_id,
                                    document_id=source.source_id,
                                    message_id=message_id,
                                    legacy_message_id=legacy_message_id,
                                    kind=kind,
                                    target_date=target_date,
                                    title=proposal["title"],
                                    description=activity_description,
                                    agenda_id="",
                                    allow_date_fallback=allow_date_fallback,
                                    deferred_save_ids=activity_fascicolo_ids,
                                )
                                report["items"].append(
                                    {
                                        "status": "past_remote_hearing_recorded" if activity.get("ok") else "past_remote_hearing_not_recorded",
                                        "fascicolo_id": fascicolo_id,
                                        "message_id": message_id,
                                        "document": document_name,
                                        "due_date": target_date,
                                        "kind": kind,
                                        "retrieval_metadata": dict(source.metadata),
                                        "activity": activity,
                                    }
                                )
                            else:
                                report["skipped"] += 1
                            continue
                        report["candidate_dates"] += 1
                        document_candidate_count += 1
                        existing_deadline = self._document_presidio_existing_deadline(
                            fascicolo_id=fascicolo_id,
                            target_date=target_date,
                            kind=kind,
                            message_id=message_id,
                            legacy_message_id=legacy_message_id
                            if base_key not in claimed_legacy_groups
                            else "",
                            allow_date_fallback=allow_date_fallback,
                            title=proposal["title"],
                            proposal=proposal,
                            report_payload=report_payload,
                        )
                        if existing_deadline:
                            claimed_legacy_groups.add(base_key)
                            report["already_presided"] += 1
                            existing_deadline = self._document_presidio_enrich_existing_deadline(
                                existing_deadline=existing_deadline,
                                message_id=message_id,
                                fascicolo_id=fascicolo_id,
                                proposal=proposal,
                                report_payload=report_payload,
                                actor=actor,
                            )
                            activity = self._upsert_document_presidio_activity(
                                fascicoli_manager,
                                fascicolo_id=fascicolo_id,
                                document_id=source.source_id,
                                message_id=message_id,
                                legacy_message_id=legacy_message_id,
                                kind=kind,
                                target_date=target_date,
                                title=proposal["title"],
                                description=activity_description,
                                agenda_id=existing_deadline.get("agenda_id", ""),
                                allow_date_fallback=allow_date_fallback,
                                deferred_save_ids=activity_fascicolo_ids,
                            )
                            report["items"].append(
                                {
                                    "status": "already_presided",
                                    "fascicolo_id": fascicolo_id,
                                    "message_id": message_id,
                                    "document": document_name,
                                    "due_date": target_date,
                                    "kind": kind,
                                    "retrieval_metadata": dict(source.metadata),
                                    "deadline": existing_deadline,
                                    "activity": activity,
                                }
                            )
                            continue
                        deadline = self.schedule_deadline_from_payload(
                            message_id,
                            parsed=parsed,
                            report=report_payload,
                            message={"linked_fascicolo_id": fascicolo_id},
                            actor=actor,
                            due_date=target_date,
                            # Il presidio documentale ha già separato e
                            # classificato il singolo candidato. Rieseguire qui
                            # l'understanding globale dell'intero documento
                            # farebbe ereditare al termine 127-ter il link della
                            # distinta udienza da remoto presente nello stesso
                            # provvedimento.
                            _schedule_all_hearings=False,
                        )
                        agenda = deadline.get("agenda") if isinstance(deadline.get("agenda"), dict) else {}
                        agenda_id = clean_text(agenda.get("agenda_id") or "")
                        activity = self._upsert_document_presidio_activity(
                            fascicoli_manager,
                            fascicolo_id=fascicolo_id,
                            document_id=source.source_id,
                            message_id=message_id,
                            legacy_message_id=legacy_message_id,
                            kind=kind,
                            target_date=target_date,
                            title=proposal["title"],
                            description=activity_description,
                            agenda_id=agenda_id,
                            allow_date_fallback=allow_date_fallback,
                            deferred_save_ids=activity_fascicolo_ids,
                        )
                        item = {
                            "status": "scheduled" if deadline.get("ok") else "not_scheduled",
                            "fascicolo_id": fascicolo_id,
                            "message_id": message_id,
                            "document": document_name,
                            "due_date": target_date,
                            "kind": kind,
                            "retrieval_metadata": dict(source.metadata),
                            "deadline": deadline,
                            "activity": activity,
                        }
                        report["items"].append(item)
                        if deadline.get("ok"):
                            report["scheduled"] += 1
                            report["notification_jobs"].append(
                                {
                                    "job_type": "document_presidio",
                                    "message_id": message_id,
                                    "result": {"auto_deadline": deadline},
                                }
                            )
                            try:
                                with self.connect() as conn:
                                    self.append_audit(
                                        conn,
                                        action="pec.document_presidio.scheduled",
                                        resource_type="fascicolo",
                                        resource_id=fascicolo_id,
                                        payload={
                                            "message_id": message_id,
                                            "document": document_name,
                                            "due_date": target_date,
                                            "kind": kind,
                                            "deadline": deadline,
                                            "activity": activity,
                                        },
                                        actor=actor,
                                    )
                            except Exception:
                                pass
                        else:
                            report["skipped"] += 1
                    processed_checked_rows.append(
                        {
                            "resource_id": source_resource_ids.get(id(source), ""),
                            "fascicolo_id": fascicolo_id,
                            "document_id": source.source_id,
                            "document_ai_id": str(getattr(record, "id", "") or ""),
                            "filename": document_name,
                            "sha256": str(getattr(record, "sha256", "") or source.sha256 or ""),
                            "candidates": document_candidate_count,
                            "status": "checked",
                            "reason": "",
                        }
                    )
                    checked_resource = source_resource_ids.get(id(source), "")
                    if checked_resource:
                        checked_resource_ids.add(checked_resource)
                if processed_checked_rows:
                    self._append_document_presidio_checked_batch(
                        rows=processed_checked_rows,
                        actor=actor,
                    )
                if (
                    len(unchecked_sources) == 1
                    and int(getattr(indexing, "indexed", 0) or 0) >= 1
                    and not transient_warnings
                    and hard_error_count == 0
                ):
                    source = unchecked_sources[0]
                    checked_resource = source_resource_ids.get(id(source), "")
                    if (
                        id(source) not in processed_source_keys
                        and checked_resource
                        and checked_resource not in checked_resource_ids
                    ):
                        self._append_document_presidio_checked_batch(
                            rows=[
                                {
                                    "resource_id": checked_resource,
                                    "fascicolo_id": fascicolo_id,
                                    "document_id": source.source_id,
                                    "document_ai_id": "",
                                    "filename": source.filename,
                                    "sha256": source.sha256,
                                    "candidates": 0,
                                    "status": "indexed_without_matching_record",
                                    "reason": "record_lex_non_riconciliato",
                                }
                            ],
                            actor=actor,
                        )
                        checked_resource_ids.add(checked_resource)
                        report["indexed_without_matching_record"] += 1
                        if len(report["items"]) < 30:
                            report["items"].append(
                                {
                                    "status": "indexed_without_matching_record",
                                    "fascicolo_id": fascicolo_id,
                                    "document": clean_text(source.filename or source.safe_filename or "", 260),
                                    "reason": "record_lex_non_riconciliato",
                                }
                            )
                if all(resource_id in checked_resource_ids for resource_id in source_resource_ids.values()):
                    mark_fascicolo_complete("inventario_documentale_acquisito")
                else:
                    mark_fascicolo_partial("documenti_incrementali_da_completare")
            except Exception as exc:
                if _is_transient_sqlite_busy(exc):
                    report["retry_locked_documents"] += 1
                    report["transient_errors"].append(f"{fascicolo_id}: controllo documentale rinviato ({exc})")
                else:
                    report["errors"].append(f"{fascicolo_id}: {exc}")
                mark_fascicolo_partial("controllo_documentale_da_riprendere")
        if activity_fascicolo_ids:
            touched_fascicoli = [
                fascicolo
                for activity_fascicolo_id in sorted(activity_fascicolo_ids)
                if (fascicolo := fascicoli_manager.get(activity_fascicolo_id)) is not None
            ]
            try:
                fascicoli_manager._salva_fascicoli_parziale(
                    touched_fascicoli,
                    rigenera_mirror=regenerate_mirror,
                )
                report["persisted_activity_fascicoli"] = len(touched_fascicoli)
            except Exception as exc:
                report["errors"].append(f"Salvataggio attività documentali non completato: {exc}")
        report["transient_errors"] = list(report["transient_errors"])[:30]
        report["errors"] = list(report["errors"])[:30]
        report["pending_fascicoli"] = len(pending_fascicolo_ids)
        return report

    def enqueue_missing_operational_jobs(self, message_id: str, *, actor: str = "pec-presidio") -> dict[str, Any]:
        """Rimette in coda solo il prossimo passaggio mancante per una PEC già acquisita.

        Il presidio massivo lavora spesso su MIME già presenti: senza questa
        riparazione un messaggio duplicato può restare fermo a uno stato
        intermedio e non arrivare mai a scadenziario/agenda.
        """

        with self.connect() as conn:
            self.get_message_row(conn, message_id)
            parsed_row = self.latest_parsed_row(conn, message_id)
            if parsed_row is None:
                job_id = self.enqueue_job(conn, "parse", message_id=message_id, priority=20, actor=actor)
                return {"message_id": message_id, "queued": ["parse"], "job_id": job_id, "stage": "parse_missing"}

            parsed_id = str(parsed_row["id"])
            attachment_count = int(
                conn.execute(
                    "SELECT COUNT(*) FROM pec_attachments WHERE message_id=? AND parsed_version_id=?",
                    (message_id, parsed_id),
                ).fetchone()[0]
                or 0
            )
            if attachment_count == 0:
                job_id = self.enqueue_job(conn, "classify", message_id=message_id, priority=25, actor=actor)
                return {"message_id": message_id, "queued": ["classify"], "job_id": job_id, "stage": "attachments_missing"}

            ocr_missing = int(
                conn.execute(
                    """
                    SELECT COUNT(*) FROM pec_attachments
                    WHERE message_id=? AND parsed_version_id=?
                      AND classification NOT IN ('daticert', 'eml')
                      AND COALESCE(ocr_text, '')=''
                    """,
                    (message_id, parsed_id),
                ).fetchone()[0]
                or 0
            )
            stale_zip_ocr = len(self._stale_zip_ocr_rows(conn, message_id, parsed_id))
            if ocr_missing or stale_zip_ocr:
                job_id = self.enqueue_job(conn, "ocr", message_id=message_id, priority=30, actor=actor)
                return {
                    "message_id": message_id,
                    "queued": ["ocr"],
                    "job_id": job_id,
                    "stage": "ocr_stale_zip" if stale_zip_ocr else "ocr_missing",
                    "ocr_missing": ocr_missing,
                    "stale_zip_ocr": stale_zip_ocr,
                }

            signatures_missing = int(
                conn.execute(
                    """
                    SELECT COUNT(*) FROM pec_attachments
                    WHERE message_id=? AND parsed_version_id=?
                      AND COALESCE(signature_status, '') IN ('', 'non_verificata')
                    """,
                    (message_id, parsed_id),
                ).fetchone()[0]
                or 0
            )
            if signatures_missing:
                job_id = self.enqueue_job(conn, "signcheck", message_id=message_id, priority=35, actor=actor)
                return {"message_id": message_id, "queued": ["signcheck"], "job_id": job_id, "stage": "signature_missing"}

            if not self.latest_report(conn, message_id):
                job_id = self.enqueue_job(conn, "validate", message_id=message_id, priority=40, actor=actor)
                return {"message_id": message_id, "queued": ["validate"], "job_id": job_id, "stage": "validation_missing"}

            if not self.latest_link(conn, message_id):
                job_id = self.enqueue_job(conn, "link", message_id=message_id, priority=45, actor=actor)
                return {"message_id": message_id, "queued": ["link"], "job_id": job_id, "stage": "link_missing"}

        return {"message_id": message_id, "queued": [], "stage": "complete"}

    def latest_report(self, conn: sqlite3.Connection, message_id: str) -> dict[str, Any]:
        row = conn.execute(
            """
            SELECT * FROM pec_validation_reports
            WHERE message_id=?
            ORDER BY created_at DESC, rowid DESC
            LIMIT 1
            """,
            (message_id,),
        ).fetchone()
        return json.loads(row["report_json"]) if row else {}

    def latest_legal_event_understanding(
        self,
        conn: sqlite3.Connection,
        message_id: str,
        parsed_version_id: str = "",
    ) -> dict[str, Any]:
        query = """
            SELECT event_json FROM pec_legal_events
            WHERE tenant_id=? AND message_id=?
        """
        params: list[Any] = [self.tenant_id, message_id]
        if parsed_version_id:
            query += " AND parsed_version_id=?"
            params.append(parsed_version_id)
        query += " ORDER BY created_at DESC, rowid DESC LIMIT 1"
        row = conn.execute(query, tuple(params)).fetchone()
        if not row and parsed_version_id:
            row = conn.execute(
                """
                SELECT event_json FROM pec_legal_events
                WHERE tenant_id=? AND message_id=?
                ORDER BY created_at DESC, rowid DESC LIMIT 1
                """,
                (self.tenant_id, message_id),
            ).fetchone()
        if not row:
            return {}
        try:
            payload = json.loads(row["event_json"] or "{}")
        except (TypeError, ValueError, json.JSONDecodeError):
            return {}
        return payload if isinstance(payload, dict) else {}

    def latest_link(self, conn: sqlite3.Connection, message_id: str) -> dict[str, Any]:
        row = conn.execute(
            """
            SELECT * FROM pec_fascicolo_links
            WHERE message_id=?
            ORDER BY created_at DESC, rowid DESC
            LIMIT 1
            """,
            (message_id,),
        ).fetchone()
        if not row:
            return {}
        payload = _row_to_dict(row)
        payload["seeds"] = json.loads(payload.pop("seeds_json") or "{}")
        payload["candidates"] = json.loads(payload.pop("candidates_json") or "[]")
        return payload

    def list_messages(
        self,
        *,
        limit: int = 100,
        folder: str = "",
        q: str = "",
        numero_rg: str = "",
        include_details: bool = True,
        fascicolo_id: str = "",
        offset: int = 0,
        connection: sqlite3.Connection | None = None,
    ) -> list[dict[str, Any]]:
        query = f"SELECT {_PEC_MESSAGE_METADATA_COLUMNS} FROM pec_messages WHERE tenant_id=?"
        params: list[Any] = [self.tenant_id]
        if fascicolo_id:
            query += " AND linked_fascicolo_id=?"
            params.append(fascicolo_id)
        if folder:
            query += " AND folder=?"
            params.append(folder)
        if q:
            query += " AND metadata_json LIKE ?"
            params.append(f"%{q}%")
        if numero_rg:
            query += """
                AND EXISTS (
                    SELECT 1 FROM pec_parsed_versions v
                    WHERE v.message_id=pec_messages.id AND v.version=(
                        SELECT MAX(ultima.version) FROM pec_parsed_versions ultima
                        WHERE ultima.message_id=pec_messages.id
                    ) AND (
                        json_extract(v.parsed_json,'$.procedural_profile.numero_rg')=?
                        OR json_extract(v.parsed_json,'$.pct_deposit_receipt.numero_ruolo_certificato')=?
                    )
                )
            """
            params.extend((numero_rg, numero_rg))
        query += " ORDER BY received_at DESC, id DESC LIMIT ? OFFSET ?"
        params.append(int(limit or 100))
        params.append(max(0, int(offset)))
        rows: list[dict[str, Any]] = []
        with (nullcontext(connection) if connection is not None else self.connect()) as conn:
            for row in conn.execute(query, tuple(params)).fetchall():
                item = _row_to_dict(row)
                item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
                if include_details:
                    item["validation_report"] = self.latest_report(conn, item["id"])
                    item["fascicolo_link"] = self.latest_link(conn, item["id"])
                else:
                    item["validation_report"] = {}
                    item["fascicolo_link"] = {}
                rows.append(item)
        return rows

    def get_message_detail(self, message_id: str) -> dict[str, Any]:
        with self.connect() as conn:
            row = self.get_message_row(conn, message_id, include_mime=False)
            item = _row_to_dict(row)
            item["original_mime"] = None
            item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
            parsed_row = self.latest_parsed_row(conn, message_id)
            parsed = json.loads(parsed_row["parsed_json"]) if parsed_row else {}
            parsed_meta = _row_to_dict(parsed_row) if parsed_row else {}
            if parsed_meta:
                parsed_meta.pop("parsed_json", None)
            validation_report = self.latest_report(conn, message_id)
            attachment_items = self.attachment_rows(conn, message_id, str(parsed_meta.get("id") or ""))
            # GET read-only: l'analisi costosa viene materializzata dal worker validate/refresh.
            legal_event_understanding = self.latest_legal_event_understanding(
                conn, message_id, str(parsed_meta.get("id") or "")
            )
            validation_report = _merge_legal_hearing_understanding(
                validation_report,
                legal_event_understanding,
            )
            if profilo := profilo_processuale_per_vista(validation_report):
                validation_report = {**validation_report, "procedural_profile": profilo}
            return {
                "message": item,
                "parsed": parsed,
                "parsed_version": parsed_meta,
                "attachments": attachment_items,
                "validation_report": validation_report,
                "fascicolo_link": self.latest_link(conn, message_id),
                "legal_event_understanding": legal_event_understanding,
            }

    def get_message_source_detail(self, message_id: str) -> dict[str, Any]:
        """Dettaglio leggero per il lettore fonte PEC.

        La vista Agenda/Scadenziario deve aprire rapidamente la PEC specifica
        che ha generato l'attività. Qui evitiamo di leggere il BLOB MIME e di
        caricare la matrice giuridica completa: servono solo intestazioni,
        testo ricostruito e lista allegati apribili nel nostro lettore.
        """

        clean_id = clean_text(message_id)
        with self.connect() as conn:
            row = self.get_message_row(conn, clean_id, include_mime=False)
            item = _row_to_dict(row)
            item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
            parsed_row = self.latest_parsed_row(conn, clean_id)
            parsed: dict[str, Any] = {}
            parsed_meta: dict[str, Any] = {}
            if parsed_row:
                raw_parsed = json.loads(parsed_row["parsed_json"] or "{}")
                body = raw_parsed.get("body") if isinstance(raw_parsed.get("body"), dict) else {}
                body_text = clean_text(
                    raw_parsed.get("body_text")
                    or body.get("text")
                    or body.get("html_text")
                    or ""
                )
                parsed = {
                    "body_text": body_text,
                    "body": {
                        "text": clean_text(body.get("text") or ""),
                        "html_text": clean_text(body.get("html_text") or ""),
                    },
                }
                if raw_parsed.get("body_html"):
                    parsed["body_html"] = str(raw_parsed.get("body_html") or "")
                parsed_meta = _row_to_dict(parsed_row)
                parsed_meta.pop("parsed_json", None)
            attachments = self.attachment_rows(conn, clean_id, str(parsed_meta.get("id") or ""))
            return {
                "message": item,
                "parsed": parsed,
                "parsed_version": parsed_meta,
                "attachments": attachments,
                # Versione leggera: del rapporto basta il profilo processuale (ufficio, RG, parti, giudice, evento),
                # che la finestra della PEC di cancelleria mostra come «Dati della comunicazione».
                "validation_report": _solo_profilo_processuale(self.latest_report(conn, clean_id)),
                "fascicolo_link": self.latest_link(conn, clean_id),
                "legal_event_understanding": {},
                "source_mode": "lightweight",
            }

    def find_by_header_message_id(self, message_id_header: str) -> dict[str, Any] | None:
        if not message_id_header:
            return None
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT id FROM pec_messages
                WHERE tenant_id=? AND message_id_header=?
                ORDER BY ingested_at DESC
                LIMIT 1
                """,
                (self.tenant_id, message_id_header),
            ).fetchone()
            if not row:
                return None
        return self.get_message_detail(str(row["id"]))

    def fascicoli_confermati_per_message_id(self, headers: Iterable[str]) -> dict[str, str]:
        """Legge i collegamenti certificati univoci senza riaprire i MIME."""
        values = sorted({str(header).strip() for header in headers if str(header or "").strip()})
        if not values:
            return {}
        candidati: dict[str, set[str]] = {}
        certi: set[str] = set()
        with self.connect() as conn:
            for start in range(0, len(values), 900):
                chunk = values[start:start + 900]
                placeholders = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"""
                    SELECT m.message_id_header, m.linked_fascicolo_id,
                           (SELECT l.status FROM pec_fascicolo_links l
                            WHERE l.message_id=m.id AND l.fascicolo_id=m.linked_fascicolo_id
                            ORDER BY l.created_at DESC, l.rowid DESC LIMIT 1) AS link_status
                    FROM pec_messages m
                    WHERE m.tenant_id=? AND m.message_id_header IN ({placeholders})
                      AND COALESCE(m.linked_fascicolo_id, '')<>''
                    """,
                    (self.tenant_id, *chunk),
                )
                for row in rows:
                    header = str(row["message_id_header"])
                    candidati.setdefault(header, set()).add(str(row["linked_fascicolo_id"]))
                    if row["link_status"] in LINK_STATI_CERTIFICATI:
                        certi.add(header)
        return {
            header: next(iter(ids))
            for header, ids in candidati.items()
            if header in certi and len(ids) == 1
        }

    def summaries_by_header_message_ids(
        self,
        headers: Iterable[str],
        *,
        include_details: bool = True,
    ) -> dict[str, dict[str, Any]]:
        seen_values: set[str] = set()
        values: list[str] = []
        for item in headers:
            value = str(item or "").strip()
            if value and value not in seen_values:
                seen_values.add(value)
                values.append(value)
        if not values:
            return {}
        result: dict[str, dict[str, Any]] = {}
        with self.connect() as conn:
            for offset in range(0, len(values), 900):
                chunk = values[offset : offset + 900]
                placeholders = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"""
                    SELECT id, message_id_header, quality_status, signature_status, linked_fascicolo_id,
                           linked_fascicolo_score, received_at
                    FROM pec_messages
                    WHERE tenant_id=? AND message_id_header IN ({placeholders})
                    ORDER BY received_at DESC
                    """,
                    (self.tenant_id, *chunk),
                ).fetchall()
                for row in rows:
                    header = str(row["message_id_header"] or "")
                    if header in result:
                        continue
                    summary = {
                        "id": row["id"],
                        "message_id_header": header,
                        "quality_status": row["quality_status"],
                        "signature_status": row["signature_status"],
                        "linked_fascicolo_id": row["linked_fascicolo_id"],
                        "linked_fascicolo_score": row["linked_fascicolo_score"],
                        "received_at": row["received_at"],
                        "fields": {},
                        "validation_report": {},
                        "fascicolo_link": {},
                        "attachments": [],
                    }
                    if include_details:
                        parsed_row = self.latest_parsed_row(conn, str(row["id"]))
                        parsed = json.loads(parsed_row["parsed_json"]) if parsed_row else {}
                        summary["fields"] = parsed.get("fields") or {}
                        summary["validation_report"] = self.latest_report(conn, str(row["id"]))
                        summary["fascicolo_link"] = self.latest_link(conn, str(row["id"]))
                        summary["attachments"] = self.attachment_rows(
                            conn,
                            str(row["id"]),
                            str(parsed_row["id"] if parsed_row else ""),
                        )
                    result[header] = summary
        return result

    # ------------------------------------------------------------------
    # Letture per il piano del giorno (Lex Oggi) — sola lettura, nessun
    # contenuto grezzo PEC: solo campi classificati già materializzati.
    # ------------------------------------------------------------------

    def list_legal_deadlines_since(self, since: str = "", *, limit: int = 500) -> list[dict[str, Any]]:
        """Termini candidati estratti dalle PEC, con collegamento fascicolo."""
        query = """
            SELECT d.id, d.legal_event_id, d.deadline_type, d.norm_ref,
                   d.dies_a_quo_type, d.dies_a_quo_date, d.duration_value,
                   d.duration_unit, d.peremptory, d.deterministic_status,
                   d.scadenziario_id, d.human_review_required, d.created_at,
                   e.family, e.primary_event, e.priority AS event_priority,
                   e.confidence AS event_confidence, e.message_id,
                   m.received_at, m.linked_fascicolo_id, m.linked_fascicolo_score
            FROM pec_legal_deadlines d
            JOIN pec_legal_events e ON e.id = d.legal_event_id AND e.tenant_id = d.tenant_id
            JOIN pec_messages m ON m.id = e.message_id AND m.tenant_id = e.tenant_id
            WHERE d.tenant_id=?
        """
        params: list[Any] = [self.tenant_id]
        if since:
            query += " AND d.created_at > ?"
            params.append(since)
        query += " ORDER BY d.created_at LIMIT ?"
        params.append(max(int(limit or 500), 1))
        with self.connect() as conn:
            return [_row_to_dict(row) for row in conn.execute(query, tuple(params)).fetchall()]

    def list_legal_hearings_since(self, since: str = "", *, limit: int = 500) -> list[dict[str, Any]]:
        """Udienze estratte dalle PEC (data, modalità, link, aggancio agenda)."""
        query = """
            SELECT h.id, h.legal_event_id, h.hearing_date, h.hearing_time, h.mode,
                   h.platform, h.link, h.link_verified, h.meeting_id, h.passcode,
                   h.judge, h.aula, h.piano, h.indirizzo, h.evidence_json,
                   h.agenda_id, h.human_review_required, h.created_at,
                   e.family, e.primary_event, e.confidence AS event_confidence,
                   e.message_id, m.received_at, m.linked_fascicolo_id,
                   m.linked_fascicolo_score
            FROM pec_legal_hearings h
            JOIN pec_legal_events e ON e.id = h.legal_event_id AND e.tenant_id = h.tenant_id
            JOIN pec_messages m ON m.id = e.message_id AND m.tenant_id = e.tenant_id
            WHERE h.tenant_id=?
        """
        params: list[Any] = [self.tenant_id]
        if since:
            query += " AND h.created_at > ?"
            params.append(since)
        query += " ORDER BY h.created_at LIMIT ?"
        params.append(max(int(limit or 500), 1))
        with self.connect() as conn:
            rows = [_row_to_dict(row) for row in conn.execute(query, tuple(params)).fetchall()]
        for row in rows:
            row["evidence"] = _json_loads(row.pop("evidence_json", "[]"))
        return rows

    def list_legal_payments_since(self, since: str = "", *, limit: int = 500) -> list[dict[str, Any]]:
        """Eventi economici estratti dalle PEC ancora da revisionare."""
        query = """
            SELECT p.id, p.legal_event_id, p.payment_event_type, p.beneficiary_type,
                   p.workflow_status, p.human_review_required, p.created_at,
                   e.family, e.primary_event, e.confidence AS event_confidence,
                   e.message_id, m.received_at, m.linked_fascicolo_id,
                   m.linked_fascicolo_score
            FROM pec_legal_payments p
            JOIN pec_legal_events e ON e.id = p.legal_event_id AND e.tenant_id = p.tenant_id
            JOIN pec_messages m ON m.id = e.message_id AND m.tenant_id = e.tenant_id
            WHERE p.tenant_id=?
        """
        params: list[Any] = [self.tenant_id]
        if since:
            query += " AND p.created_at > ?"
            params.append(since)
        query += " ORDER BY p.created_at LIMIT ?"
        params.append(max(int(limit or 500), 1))
        with self.connect() as conn:
            return [_row_to_dict(row) for row in conn.execute(query, tuple(params)).fetchall()]

    def list_messages_to_presidiate(self, since: str = "", *, limit: int = 300) -> list[dict[str, Any]]:
        """Messaggi che richiedono presidio: qualità rossa/gialla, firma con
        anomalie, oppure senza fascicolo collegato. Nessun contenuto grezzo."""
        query = """
            SELECT m.id, m.received_at, m.ingested_at, m.status, m.quality_status,
                   m.signature_status, m.linked_fascicolo_id, m.linked_fascicolo_score,
                   e.family, e.primary_event, e.priority AS event_priority,
                   e.confidence AS event_confidence,
                   e.human_review_required AS event_review_required
            FROM pec_messages m
            LEFT JOIN pec_legal_events e ON e.message_id = m.id AND e.tenant_id = m.tenant_id
            WHERE m.tenant_id=?
              AND (
                  m.quality_status IN ('rosso', 'giallo', 'da_controllare')
                  OR m.signature_status IN ('non_valida', 'invalida', 'errore')
                  OR m.linked_fascicolo_id = ''
                  OR e.human_review_required = 1
              )
        """
        params: list[Any] = [self.tenant_id]
        if since:
            query += " AND m.ingested_at > ?"
            params.append(since)
        query += " ORDER BY m.received_at DESC LIMIT ?"
        params.append(max(int(limit or 300), 1))
        with self.connect() as conn:
            return [_row_to_dict(row) for row in conn.execute(query, tuple(params)).fetchall()]

    def daily_plan_watermark(self) -> str:
        """Cursore massimo utile per il refresh incrementale del piano."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT MAX(ingested_at) AS wm FROM pec_messages WHERE tenant_id=?",
                (self.tenant_id,),
            ).fetchone()
        return str(row["wm"] or "") if row else ""

    def ids_by_header_message_ids(self, headers: Iterable[str]) -> dict[str, str]:
        seen_values: set[str] = set()
        values: list[str] = []
        for item in headers:
            value = str(item or "").strip()
            if value and value not in seen_values:
                seen_values.add(value)
                values.append(value)
        if not values:
            return {}
        result: dict[str, str] = {}
        with self.connect() as conn:
            for offset in range(0, len(values), 900):
                chunk = values[offset : offset + 900]
                placeholders = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"""
                    SELECT id, message_id_header
                    FROM pec_messages
                    WHERE tenant_id=? AND message_id_header IN ({placeholders})
                    ORDER BY ingested_at DESC
                    """,
                    (self.tenant_id, *chunk),
                ).fetchall()
                for row in rows:
                    header = str(row["message_id_header"] or "")
                    if header and header not in result:
                        result[header] = str(row["id"] or "")
        return result

    def presided_email_ids(
        self,
        email_ids: Iterable[str],
        *,
        statuses: Iterable[str] = ("duplicate", "ingested", "processed", "already_presided", "missing_mime"),
    ) -> set[str]:
        """Email locali già presidiate (ultimo stato per email in `statuses`).

        Serve al presidio automatico per non riacquisire a ogni giro le email
        senza Message-ID header: l'ultimo esito registrato per email vince.
        """

        seen_values: set[str] = set()
        values: list[str] = []
        for item in email_ids:
            value = str(item or "").strip()
            if value and value not in seen_values:
                seen_values.add(value)
                values.append(value)
        if not values:
            return set()
        wanted = {str(status or "").strip() for status in statuses if str(status or "").strip()}
        presided: set[str] = set()
        resolved: set[str] = set()
        with self.connect() as conn:
            for offset in range(0, len(values), 900):
                chunk = values[offset : offset + 900]
                placeholders = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"""
                    SELECT email_id, status,
                           CASE WHEN json_valid(detail_json) THEN json_extract(detail_json,'$.errore') END AS errore
                    FROM pec_local_acquire_items
                    WHERE tenant_id=? AND email_id IN ({placeholders})
                    ORDER BY updated_at DESC, rowid DESC
                    """,
                    (self.tenant_id, *chunk),
                ).fetchall()
                for row in rows:
                    email_id = str(row["email_id"] or "")
                    if not email_id or email_id in resolved:
                        continue
                    resolved.add(email_id)
                    stato = str(row["status"] or "")
                    if stato == "processed" and row["errore"]:
                        continue
                    if stato in wanted:
                        presided.add(email_id)
                legacy_uids = [f"legacy:{item}" for item in chunk]
                uid_placeholders = ",".join("?" for _ in legacy_uids)
                rows = conn.execute(
                    f"""
                    SELECT imap_uid
                    FROM pec_messages
                    WHERE tenant_id=? AND imap_uid IN ({uid_placeholders})
                    """,
                    (self.tenant_id, *legacy_uids),
                ).fetchall()
                for row in rows:
                    imap_uid = str(row["imap_uid"] or "")
                    if imap_uid.startswith("legacy:"):
                        presided.add(imap_uid.removeprefix("legacy:"))
        return presided

    def latest_local_acquire_cursor(self, *, origin: str = "auto", limit: int = 50) -> dict[str, Any]:
        """Ultimo cursore completato dell'acquisizione locale automatica."""

        wanted_origin = clean_text(origin) or "auto"
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT payload_json
                FROM pec_local_acquire_runs
                WHERE tenant_id=? AND status='completed'
                ORDER BY updated_at DESC, rowid DESC
                LIMIT ?
                """,
                (self.tenant_id, max(1, int(limit or 50))),
            ).fetchall()
        for row in rows:
            payload = _json_loads(str(row["payload_json"] or "{}"))
            if clean_text(payload.get("origin")) != wanted_origin:
                continue
            if bool(payload.get("batch_exhausted")):
                continue
            cursor = payload.get("cursor")
            if isinstance(cursor, dict) and clean_text(cursor.get("sort_key")):
                return dict(cursor)
        return {}

    def record_local_acquire_cursor(
        self,
        cursor: dict[str, Any],
        *,
        payload: dict[str, Any] | None = None,
        actor: str = "scheduler",
    ) -> dict[str, Any]:
        """Registra un giro senza candidati ma con cursore avanzato.

        Serve al worker automatico: se una finestra e' gia' completata, il giro
        successivo non deve ripartire da capo.
        """

        run = self.start_local_acquire_run(total_emails=0, batch_size=0, actor=actor)
        run_id = clean_text(run.get("id"))
        data = {"origin": "auto", **(payload or {}), "cursor": dict(cursor or {})}
        return self.update_local_acquire_run(
            run_id,
            cursor_index=0,
            total_emails=0,
            batch_size=0,
            deltas={},
            status="completed",
            payload=data,
            actor=actor,
        )

    def original_mime(self, message_id: str) -> tuple[bytes, dict[str, Any]]:
        with self.connect() as conn:
            row = self.get_message_row(conn, message_id)
            self.append_audit(conn, action="pec.mime.opened", resource_type="pec_message", resource_id=message_id, payload={"mime_sha256": row["mime_sha256"]}, actor="pec-api")
            return bytes(row["original_mime"]), _row_to_dict(row)

    def build_daily_digest(self, *, digest_date: str | None = None, actor: str = "pec-digest") -> dict[str, Any]:
        digest_day = digest_date or date.today().isoformat()
        start = f"{digest_day}T00:00:00Z"
        end = f"{digest_day}T23:59:59Z"
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, received_at, quality_status, signature_status, linked_fascicolo_id, metadata_json
                FROM pec_messages
                WHERE tenant_id=? AND received_at BETWEEN ? AND ?
                ORDER BY received_at DESC
                """,
                (self.tenant_id, start, end),
            ).fetchall()
            items = []
            anomalies = []
            fascicoli = set()
            for row in rows:
                metadata = json.loads(row["metadata_json"] or "{}")
                subject = clean_text(((metadata.get("headers") or {}).get("subject") or ""), 140)
                item = {
                    "id": row["id"],
                    "subject": subject,
                    "received_at": row["received_at"],
                    "quality_status": row["quality_status"],
                    "signature_status": row["signature_status"],
                    "href": f"/email/?pec_audit={row['id']}",
                }
                items.append(item)
                if row["linked_fascicolo_id"]:
                    fascicoli.add(row["linked_fascicolo_id"])
                if row["quality_status"] != "verde" or row["signature_status"] in {"non_valida", "errore", "scaduta"}:
                    anomalies.append(item)
            digest = {
                "date": digest_day,
                "generated_at": iso_now(),
                "new_messages": len(items),
                "touched_fascicoli": sorted(fascicoli),
                "anomalies": anomalies,
                "items": items,
                "direct_links": {
                    "pec": "/email/",
                    "digest": "/api/pec/digest",
                },
            }
            digest_hash = sha256_json(digest)
            digest_id = f"{self.tenant_id}:{digest_day}"
            conn.execute(
                """
                INSERT INTO pec_digest_runs
                (id, tenant_id, digest_date, run_at, digest_json, digest_sha256, status)
                VALUES (?, ?, ?, ?, ?, ?, 'done')
                ON CONFLICT(tenant_id, digest_date) DO UPDATE SET
                    run_at=excluded.run_at,
                    digest_json=excluded.digest_json,
                    digest_sha256=excluded.digest_sha256,
                    status=excluded.status
                """,
                (digest_id, self.tenant_id, digest_day, iso_now(), canonical_json(digest), digest_hash),
            )
            self.append_audit(conn, action="pec.digest.created", resource_type="pec_digest", resource_id=digest_id, payload={"digest_sha256": digest_hash, "new_messages": len(items)}, actor=actor)
        return digest

    def latest_digest(self) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT digest_json FROM pec_digest_runs
                WHERE tenant_id=?
                ORDER BY digest_date DESC, run_at DESC
                LIMIT 1
                """,
                (self.tenant_id,),
            ).fetchone()
            if not row:
                return self.build_daily_digest()
            return json.loads(row["digest_json"])

    def apply_retention_policy(self, *, dry_run: bool = True, actor: str = "pec-retention") -> dict[str, Any]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, retention_until, retention_policy_id
                FROM pec_messages
                WHERE tenant_id=? AND retention_until<>'' AND retention_until<?
                ORDER BY retention_until ASC
                """,
                (self.tenant_id, date.today().isoformat()),
            ).fetchall()
            report = {
                "dry_run": dry_run,
                "expired": [{"id": row["id"], "retention_until": row["retention_until"], "policy": row["retention_policy_id"]} for row in rows],
                "action": "review",
            }
            self.append_audit(conn, action="pec.retention.reviewed", resource_type="pec_retention", resource_id=self.tenant_id, payload=report, actor=actor)
        return report

    def _fascicolo_card(self, fascicolo: Any, *, confidence: float, reason: str) -> dict[str, Any]:
        fascicolo_id = _lookup_text(fascicolo, "id")
        numero = _lookup_text(fascicolo, "numero")
        titolo = _lookup_text(fascicolo, "titolo")
        cliente = _lookup_text(fascicolo, "nome_cliente")
        stato = _lookup_text(fascicolo, "stato")
        return {
            "id": fascicolo_id,
            "numero": numero,
            "titolo": titolo,
            "nome_cliente": cliente,
            "stato": stato,
            "label": " - ".join(part for part in (numero, titolo) if part) or fascicolo_id,
            "confidence": round(max(0.0, min(1.0, confidence)), 2),
            "reason": reason,
            "href": f"/fascicoli/{fascicolo_id}" if fascicolo_id else "/fascicoli",
        }

    def fascicolo_client_for_message(self, message_id: str) -> dict[str, Any]:
        """Cliente del fascicolo collegato alla PEC (regole in ``pct.pec_fascicolo_cliente``)."""

        detail = self.get_message_detail(message_id)
        empty = {"ok": False, "stato": "non_disponibile", "motivazioni": [], "fascicolo": {}, "cliente": {}}
        if not self.fascicoli_db_path:
            return {**empty, "messaggio": "Archivio fascicoli non configurato per questa azione."}
        try:
            from pct.clienti import GestioneClienti
            from pct.fascicoli import GestioneFascicoli
            from pct.pec_fascicolo_cliente import resolve_pec_fascicolo_cliente

            fascicoli = GestioneFascicoli(
                db_path=str(self.fascicoli_db_path),
                documents_dir=str(self.fascicoli_docs_path or self.fascicoli_db_path.parent / "documenti"),
                studio_db=self._studio_db_for_data_path(self.fascicoli_db_path),
            )
            clienti = GestioneClienti(db_path=str(self.clienti_db_path)) if self.clienti_db_path else None
            return resolve_pec_fascicolo_cliente(detail, fascicoli=fascicoli, clienti=clienti)
        except Exception:
            return {**empty, "messaggio": "Cliente del fascicolo non disponibile in questo momento."}

    def prepare_save_to_fascicolo(
        self,
        message_id: str,
        *,
        nome: str = "",
        cognome: str = "",
        cliente_id: str = "",
        actor: str = "pec-api",
    ) -> dict[str, Any]:
        self.get_message_detail(message_id)
        if not self.clienti_db_path:
            return {"ok": False, "message": "Archivio clienti non configurato per questa azione.", "requires_confirmation": False, "candidates": []}
        if not self.fascicoli_db_path:
            return {"ok": False, "message": "Archivio fascicoli non configurato per questa azione.", "requires_confirmation": False, "candidates": []}

        nome = clean_text(nome, 80)
        cognome = clean_text(cognome, 80)
        cliente_id = clean_text(cliente_id, 80)
        query = " ".join(part for part in (nome, cognome) if part).strip()
        # Fascicolo gia' ricondotto alla PEC per numero di ruolo e ufficio: resta
        # il primo candidato proposto, sempre soggetto a conferma dell'avvocato.
        pec_resolution = self.fascicolo_client_for_message(message_id)
        pec_fascicolo = pec_resolution.get("fascicolo") if isinstance(pec_resolution.get("fascicolo"), dict) else {}
        pec_fascicolo_id = clean_text(pec_fascicolo.get("id"), 80) if pec_fascicolo.get("aperto") else ""
        if not cliente_id and not query and not pec_fascicolo_id:
            return {"ok": False, "message": "Indica nome e cognome del cliente prima di cercare il fascicolo aperto.", "requires_confirmation": False, "candidates": []}

        try:
            from pct.clienti import GestioneClienti, StatoCliente
            from pct.fascicoli import GestioneFascicoli, StatoFascicolo

            clienti = GestioneClienti(db_path=str(self.clienti_db_path))
            fascicoli = GestioneFascicoli(
                db_path=str(self.fascicoli_db_path),
                documents_dir=str(self.fascicoli_docs_path or self.fascicoli_db_path.parent / "documenti"),
                studio_db=self._studio_db_for_data_path(self.fascicoli_db_path),
            )
        except Exception:
            return {"ok": False, "message": "Ricerca fascicolo non disponibile in questo momento.", "requires_confirmation": False, "candidates": []}

        matched_clienti: list[Any] = []
        if cliente_id:
            cliente = clienti.get(cliente_id)
            if cliente:
                matched_clienti.append(cliente)
        if query:
            haystack_terms = {part for part in (_normalise_lookup(nome), _normalise_lookup(cognome), _normalise_lookup(query)) if part}
            for cliente in clienti.tutti():
                if getattr(cliente, "stato", None) == StatoCliente.ARCHIVIATO:
                    continue
                variants = _client_lookup_variants(cliente)
                normalised_variants = [_normalise_lookup(value) for value in variants]
                score = max((_lookup_name_score(query, value) for value in variants), default=0.0)
                if score >= 0.72 or any(
                    term
                    and any(term in variant or variant in term for variant in normalised_variants if variant)
                    for term in haystack_terms
                ):
                    if all(getattr(existing, "id", "") != getattr(cliente, "id", "") for existing in matched_clienti):
                        matched_clienti.append(cliente)

        matched_ids = {clean_text(getattr(cliente, "id", "")) for cliente in matched_clienti if clean_text(getattr(cliente, "id", ""))}
        query_norm = _normalise_lookup(query)
        matched_names = [
            value
            for cliente in matched_clienti
            for value in _client_lookup_variants(cliente)
            if _lookup_tokens(value)
        ]
        candidates_by_id: dict[str, dict[str, Any]] = {}
        for fascicolo in fascicoli.tutti(archiviati=False):
            if getattr(fascicolo, "stato", None) in {StatoFascicolo.DEFINITO, StatoFascicolo.ARCHIVIATO}:
                continue
            fascicolo_id = _lookup_text(fascicolo, "id")
            fascicolo_cliente_id = _lookup_text(fascicolo, "id_cliente", "cliente_id", "idCliente")
            fascicolo_cliente_raw = _lookup_text(fascicolo, "nome_cliente", "cliente", "assistito", "intestatario")
            fascicolo_cliente = _normalise_lookup(fascicolo_cliente_raw)
            if matched_ids and fascicolo_cliente_id in matched_ids:
                candidates_by_id[fascicolo_id] = self._fascicolo_card(fascicolo, confidence=1.0, reason="Cliente collegato all'anagrafica del fascicolo.")
                continue
            score = _lookup_name_score(query, fascicolo_cliente_raw)
            if matched_names:
                score = max(score, *(_lookup_name_score(name, fascicolo_cliente_raw) for name in matched_names))
            if score >= 0.72 or (query_norm and fascicolo_cliente and (query_norm in fascicolo_cliente or fascicolo_cliente in query_norm)):
                candidates_by_id[fascicolo_id] = self._fascicolo_card(
                    fascicolo,
                    confidence=max(0.82, min(0.96, score or 0.82)),
                    reason="Nome cliente coerente con il fascicolo aperto.",
                )

        if pec_fascicolo_id:
            resolved = fascicoli.get(pec_fascicolo_id)
            if resolved is not None:
                reason = (
                    "Fascicolo collegato alla PEC."
                    if pec_resolution.get("stato") == "collegato"
                    else "Fascicolo proposto per numero di ruolo e ufficio della PEC."
                )
                card = self._fascicolo_card(resolved, confidence=1.0, reason=reason)
                card["pec_match"] = True
                candidates_by_id[pec_fascicolo_id] = card

        candidates = sorted(
            candidates_by_id.values(),
            key=lambda item: (not item.get("pec_match"), -float(item.get("confidence") or 0), str(item.get("label") or "")),
        )
        cliente_card = {}
        if matched_clienti:
            cliente = matched_clienti[0]
            cliente_card = {
                "id": _lookup_text(cliente, "id"),
                "nome": _lookup_text(cliente, "nome"),
                "cognome": _lookup_text(cliente, "cognome"),
                "nome_completo": _lookup_text(cliente, "nome_completo", "ragione_sociale"),
            }
        elif isinstance(pec_resolution.get("cliente"), dict) and pec_resolution["cliente"]:
            pec_cliente = pec_resolution["cliente"]
            cliente_card = {
                "id": clean_text(pec_cliente.get("id"), 80),
                "nome": clean_text(pec_cliente.get("nome"), 80),
                "cognome": clean_text(pec_cliente.get("cognome"), 80),
                "nome_completo": clean_text(pec_cliente.get("nome_completo"), 160),
            }
        with self.connect() as conn:
            self.append_audit(
                conn,
                action="pec.fascicolo.prepare_save",
                resource_type="pec_message",
                resource_id=message_id,
                payload={"query": query, "cliente_id": cliente_id, "candidates": [item.get("id") for item in candidates[:10]]},
                actor=actor,
            )
        if not candidates:
            return {
                "ok": False,
                "message": "Nessun fascicolo aperto trovato per il cliente indicato.",
                "requires_confirmation": False,
                "cliente": cliente_card,
                "candidates": [],
            }
        return {
            "ok": True,
            "message": "Conferma il fascicolo aperto in cui salvare il MIME della PEC.",
            "requires_confirmation": True,
            "cliente": cliente_card,
            "candidates": candidates,
        }

    def save_to_fascicolo(
        self, message_id: str, *, fascicolo_id: str = "", actor: str = "pec-api",
        expected_mime_sha256: str | None = None,
    ) -> dict[str, Any]:
        detail = self.get_message_detail(message_id)
        target_id = fascicolo_id or str((detail.get("message") or {}).get("linked_fascicolo_id") or "")
        if not target_id:
            return {"ok": False, "message": "Nessun fascicolo collegato automaticamente.", "candidates": (detail.get("fascicolo_link") or {}).get("candidates") or []}
        if not self.fascicoli_db_path:
            return {"ok": False, "message": "Archivio fascicoli non configurato per questa azione."}
        raw, row = self.original_mime(message_id)
        if expected_mime_sha256 is not None and hashlib.sha256(raw).hexdigest() != expected_mime_sha256:
            return {"ok": False, "message": "Il MIME originale è cambiato dopo la proposta."}
        try:
            from pct.fascicoli import GestioneFascicoli, TipoDocumento

            manager = GestioneFascicoli(
                db_path=str(self.fascicoli_db_path),
                documents_dir=str(self.fascicoli_docs_path or self.fascicoli_db_path.parent / "documenti"),
                studio_db=self._studio_db_for_data_path(self.fascicoli_db_path),
                carica_tutto=False,
            )
            if manager.get(target_id) is None:
                raise LookupError("Fascicolo non trovato.")
            subject = clean_text(((json.loads(row["metadata_json"] or "{}").get("headers") or {}).get("subject") or "PEC"), 80)
            doc = manager.aggiungi_documento(
                target_id,
                f"PEC - {subject}.eml",
                TipoDocumento.COMUNICAZIONE,
                raw,
                note="MIME originale PEC conservato dalla pipeline audit-grade.",
                tags=["PEC", "audit"],
                caricato_da=actor,
                fonte_documento="PEC_AUDIT_PIPELINE",
                msg_id_portale=message_id,
                salvataggio_mirato=True,
            )
        except Exception as exc:
            return {"ok": False, "message": f"Salvataggio nel fascicolo non completato: {exc}"}
        with self.connect() as conn:
            self.append_audit(conn, action="pec.fascicolo.saved", resource_type="pec_message", resource_id=message_id, payload={"fascicolo_id": target_id, "document_id": getattr(doc, "id", "")}, actor=actor)
        document_id = getattr(doc, "id", "")
        # Il salvataggio dell'avvocato conferma il fascicolo della PEC: anche gli atti allegati entrano nei documenti.
        documenti_fascicolo = self._documenti_pec_nel_fascicolo(message_id, actor=actor, fascicolo_id=target_id)
        return {
            "ok": True,
            "message": "MIME PEC salvato nel fascicolo.",
            "documenti_fascicolo": documenti_fascicolo,
            "fascicolo_id": target_id,
            "document_id": document_id,
            "fascicolo_href": f"/fascicoli/{target_id}",
            "document_href": f"/fascicoli/{target_id}#documento-{document_id}" if document_id else f"/fascicoli/{target_id}",
        }

    def request_missing_attachment(self, message_id: str, *, actor: str = "pec-api") -> dict[str, Any]:
        detail = self.get_message_detail(message_id)
        issues = (detail.get("validation_report") or {}).get("issues") or []
        missing = [item for item in issues if str(item.get("code") or "").startswith("missing_")]
        with self.connect() as conn:
            self.append_audit(conn, action="pec.missing_attachment.requested", resource_type="pec_message", resource_id=message_id, payload={"missing": missing}, actor=actor)
        if missing:
            labels = ", ".join(str(item.get("title") or "allegato") for item in missing)
            return {"ok": True, "message": f"Richiesta preparata per: {labels}.", "missing": missing}
        return {"ok": True, "message": "Non risultano allegati obbligatori mancanti dal controllo automatico.", "missing": []}

    def _agenda_datetime_candidates(self, target_date: str) -> list[str]:
        text = clean_text(target_date)
        if not text:
            return []
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except Exception:
            parsed = datetime.combine(date.fromisoformat(text[:10]), datetime.min.time())
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(ROME_TZ).replace(tzinfo=None)
        base_day = parsed.date()
        candidates: list[datetime] = []
        if parsed.hour or parsed.minute or parsed.second:
            candidates.append(parsed.replace(second=0, microsecond=0))
        for hour, minute in ((9, 0), (8, 30), (10, 0), (11, 30), (15, 0), (16, 30), (18, 0)):
            candidate = datetime.combine(base_day, datetime.min.time()).replace(hour=hour, minute=minute)
            if candidate not in candidates:
                candidates.append(candidate)
        return [candidate.isoformat(timespec="seconds") for candidate in candidates]

    def _deadline_date_in_rome(self, target_date: str) -> date | None:
        text = clean_text(target_date)
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except Exception:
            try:
                return date.fromisoformat(text[:10])
            except Exception:
                return None
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(ROME_TZ)
        return parsed.date()

    def _now_in_rome(self) -> datetime:
        adesso = self._now_provider()
        return adesso.astimezone(ROME_TZ) if adesso.tzinfo else adesso.replace(tzinfo=ROME_TZ)

    def _is_expired_deadline_date(self, target_date: str) -> bool:
        deadline_day = self._deadline_date_in_rome(target_date)
        if deadline_day is None:
            return False
        return deadline_day < self._now_in_rome().date()

    def _studio_db_for_data_path(self, path: Path | str):
        try:
            from pct.storage import StudioDB

            p = Path(path)
            tenant_child_dirs = {
                "agenda",
                "auth",
                "backup",
                "clienti",
                "comunicazioni",
                "config",
                "email",
                "fascicoli",
                "fatturazione",
                "intelligence",
                "notifiche",
                "privacy",
                "scadenziario",
                "soggetti",
                "studio",
                "template_atti",
                "telematico",
                "timesheet",
            }
            if p.suffix:
                root = p.parent.parent if p.parent.name.lower() in tenant_child_dirs else p.parent
            else:
                root = p.parent if p.name.lower() in tenant_child_dirs else p
            studio_db_path = root / "studio.db"
            if not studio_db_path.exists():
                return None
            return StudioDB.get(str(studio_db_path))
        except Exception:
            return None

    def _scadenziario_manager(self):
        from pct.scadenziario import GestioneScadenziario

        return GestioneScadenziario(
            db_path=str(self.scadenziario_db_path),
            studio_db=self._studio_db_for_data_path(self.scadenziario_db_path),
        )

    def _agenda_manager(self):
        from pct.agenda import Agenda

        return Agenda(
            db_path=str(self.agenda_db_path),
            studio_db=self._studio_db_for_data_path(self.agenda_db_path),
        )

    def cleanup_legacy_pec_operational_items(self, *, actor: str = "pec-worker") -> dict[str, int]:
        from pct.pec_operational_cleanup import cleanup_legacy_pec_operational_items

        report = cleanup_legacy_pec_operational_items(
            scadenziario=self._scadenziario_manager() if self.scadenziario_db_path else None,
            agenda=self._agenda_manager() if self.agenda_db_path else None,
        )
        if report.get("scadenziario_removed") or report.get("agenda_removed"):
            try:
                with self.connect() as conn:
                    self.append_audit(
                        conn,
                        action="pec.legacy_operational_items.cleaned",
                        resource_type="pec_operational_matrix",
                        resource_id="agenda_scadenziario",
                        payload=report,
                        actor=actor,
                    )
            except Exception:
                pass
        return report

    def _delete_queued_jobs_for_message(self, message_id: str, *, actor: str, reason: str) -> int:
        clean_id = clean_text(message_id, 160)
        if not clean_id:
            return 0
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, job_type
                FROM pec_jobs
                WHERE tenant_id=? AND message_id=? AND status='queued'
                """,
                (self.tenant_id, clean_id),
            ).fetchall()
            if not rows:
                return 0
            conn.execute(
                "DELETE FROM pec_jobs WHERE tenant_id=? AND message_id=? AND status='queued'",
                (self.tenant_id, clean_id),
            )
            self.append_audit(
                conn,
                action="pec.jobs.queued_deleted",
                resource_type="pec_message",
                resource_id=clean_id,
                payload={
                    "reason": reason,
                    "deleted": len(rows),
                    "job_types": [str(row["job_type"] or "") for row in rows],
                },
                actor=actor,
            )
            return len(rows)

    def refresh_message_analysis(self, message_id: str, *, actor: str = "pec-maintenance") -> dict[str, Any]:
        """Ricalcola subito una PEC gia' acquisita con le regole correnti.

        Il MIME resta unico; vengono create nuove versioni di parsing/report e
        il link/scadenza esistente viene aggiornato in modo idempotente.
        """

        clean_id = clean_text(message_id, 160)
        if not clean_id:
            return {"ok": False, "message_id": "", "steps": [], "errors": ["message_id mancante"]}
        steps: list[dict[str, Any]] = []
        errors: list[str] = []
        try:
            self._delete_queued_jobs_for_message(clean_id, actor=actor, reason="refresh_sincrono_pre")
            steps.append({"step": "parse", "result": self.parse_and_store(clean_id, actor=actor)})
            self._delete_queued_jobs_for_message(clean_id, actor=actor, reason="refresh_sincrono_parse")
            steps.append({"step": "classify", "result": self.classify_attachments(clean_id, actor=actor)})
            self._delete_queued_jobs_for_message(clean_id, actor=actor, reason="refresh_sincrono_classify")
            steps.append({"step": "ocr", "result": self.ocr_attachments(clean_id, actor=actor)})
            self._delete_queued_jobs_for_message(clean_id, actor=actor, reason="refresh_sincrono_ocr")
            steps.append({"step": "signcheck", "result": self.verify_signatures(clean_id, actor=actor)})
            self._delete_queued_jobs_for_message(clean_id, actor=actor, reason="refresh_sincrono_signcheck")
            steps.append({"step": "validate", "result": self.validate_message(clean_id, actor=actor)})
            if steps[-1]["result"].get("sdi_receipt_acquisition") == "queued":
                from flask import current_app, has_app_context
                from web.services.sdi_receipt_job_runtime import acquire_sdi_receipts_for_repository
                if not has_app_context():
                    raise RuntimeError("Contesto applicativo richiesto per acquisire l'esito SdI.")
                fiscal = acquire_sdi_receipts_for_repository(current_app._get_current_object(), self, clean_id)
                steps.append({"step": "sdi_receipt", "result": fiscal})
                # Eliminare la coda soltanto dopo la consegna persistente.
                # Un errore conserva l'evento per il retry del worker.
                self._delete_queued_jobs_for_message(clean_id, actor=actor, reason="refresh_sincrono_sdi_delivered")
            else:
                self._delete_queued_jobs_for_message(clean_id, actor=actor, reason="refresh_sincrono_validate")
                steps.append({"step": "link", "result": self.link_fascicolo(clean_id, actor=actor)})
                self._delete_queued_jobs_for_message(clean_id, actor=actor, reason="refresh_sincrono_link")
        except Exception as exc:
            errors.append(str(exc)[:500])
            try:
                with self.connect() as conn:
                    self.append_audit(
                        conn,
                        action="pec.analysis.refresh_failed",
                        resource_type="pec_message",
                        resource_id=clean_id,
                        payload={"steps": steps, "errors": errors},
                        actor=actor,
                    )
            except Exception:
                pass
            return {"ok": False, "message_id": clean_id, "steps": steps, "errors": errors}
        try:
            with self.connect() as conn:
                self.append_audit(
                    conn,
                    action="pec.analysis.refreshed",
                    resource_type="pec_message",
                    resource_id=clean_id,
                    payload={"steps": [item["step"] for item in steps]},
                    actor=actor,
                )
        except Exception:
            pass
        return {"ok": True, "message_id": clean_id, "steps": steps, "errors": []}

    def enqueue_operational_matrix_rebuild(self, *, limit: int = 0, actor: str = "pec-rebuild") -> dict[str, Any]:
        max_items = max(0, int(limit or 0))
        with self.connect() as conn:
            query = """
                SELECT id
                FROM pec_messages
                WHERE tenant_id=?
                ORDER BY received_at DESC, ingested_at DESC
            """
            rows = conn.execute(query, (self.tenant_id,)).fetchall()
            queued = 0
            for row in rows:
                if max_items and queued >= max_items:
                    break
                message_id = str(row["id"] or "")
                if not message_id:
                    continue
                conn.execute(
                    "DELETE FROM pec_jobs WHERE tenant_id=? AND message_id=? AND status='queued'",
                    (self.tenant_id, message_id),
                )
                self.enqueue_job(conn, "parse", message_id=message_id, priority=20, actor=actor)
                queued += 1
            self.append_audit(
                conn,
                action="pec.operational_matrix.rebuild_queued",
                resource_type="pec_operational_matrix",
                resource_id=self.tenant_id,
                payload={"queued": queued, "limit": max_items},
                actor=actor,
            )
        return {"ok": True, "queued": queued, "limit": max_items, "tenant_id": self.tenant_id}

    def _push_local_calendar_item(self, local_type: str, local_id: str) -> dict[str, Any]:
        if not self.calendar_sync_db_path or not self.agenda_db_path or not self.scadenziario_db_path:
            return {"ok": True, "skipped": True, "reason": "motore_calendario_non_configurato"}
        try:
            from pct.calendar_sync_engine import CalendarSyncEngine

            engine = CalendarSyncEngine.from_paths(
                agenda_db=str(self.agenda_db_path),
                scadenziario_db=str(self.scadenziario_db_path),
                sync_db=str(self.calendar_sync_db_path),
                tenant_id=self.tenant_id,
                studio_db=self._studio_db_for_data_path(self.scadenziario_db_path),
            )
            return engine.push_local_to_linked_calendars(local_type, local_id)
        except Exception as exc:
            return {"ok": False, "message": f"Calendario collegato non aggiornato: {exc}"}

    def _sync_pec_deadline_to_agenda(
        self,
        *,
        message_id: str,
        source_message_id: str = "",
        title: str,
        target_date: str,
        proposal: dict[str, Any],
        report: dict[str, Any],
        linked_fascicolo_id: str = "",
        deadline_id: str = "",
        actor: str = "pec-api",
    ) -> dict[str, Any]:
        if not self.agenda_db_path:
            return {"ok": False, "message": "Agenda non configurata per questa azione."}
        try:
            from pct.agenda import TipoAppuntamento
            from pct.ical_import import EventoImportato

            agenda = self._agenda_manager()
            event_uid = f"PEC_AUDIT:{message_id}:deadline"
            if getattr(agenda, "_studio_db", None) is not None:
                from pct.eventi_unici_repository import EventiUniciRepository

                event_time = str(proposal.get("event_time") or "").strip().replace(".", ":")
                event_date_time = str(target_date or "")
                if "T" not in event_date_time and event_time:
                    event_date_time = event_date_time[:10] + "T" + event_time
                joined = EventiUniciRepository(agenda._studio_db, self.tenant_id).risolvi_evento_documentale(
                    "agenda", event_uid, fascicolo_id=linked_fascicolo_id,
                    data_ora=event_date_time,
                )
                if joined is not None:
                    binding, canonical = joined
                    return {
                        "ok": True,
                        "message": "Fonte già collegata all'udienza verificata; conservati orario e fonti.",
                        "agenda_id": canonical["id"],
                        "agenda_outcome": "verified_correlation_unchanged",
                        "correlation_operation_id": binding["operazione_id"],
                    }
            source_url = f"/api/pec/messages/{source_message_id or message_id}"
            current_appointment = agenda.trova_per_uid_esterno(
                event_uid,
                provider="pec_audit",
                profile_id="pec_scadenziario",
            )
            if current_appointment is not None and any(
                row["message_id"] not in {message_id, source_message_id}
                for row in reschedule_markers(getattr(current_appointment, "note", ""))
            ):
                # Udienza già rinviata da una comunicazione di cancelleria successiva:
                # rileggere la fonte precedente non la riporta «programmata».
                return {
                    "ok": True,
                    "message": "Agenda non modificata: l'udienza è stata rinviata da una comunicazione successiva.",
                    "agenda_id": clean_text(getattr(current_appointment, "id", "") or "", 120),
                    "agenda_outcome": "skipped_rescheduled",
                }
            remote_extra = _remote_hearing_deadline_extra(report, proposal)
            if deadline_id and self.scadenziario_db_path:
                try:
                    linked_deadline = self._scadenziario_manager().get(deadline_id)
                except Exception:
                    linked_deadline = None
                if linked_deadline is not None:
                    deadline_url = clean_text(getattr(linked_deadline, "remote_hearing_url", "") or "", 1000)
                    deadline_url_verified = bool(getattr(linked_deadline, "remote_hearing_verified", False))
                    incoming_url = clean_text(remote_extra.get("remote_hearing_url") or "", 1000)
                    incoming_url_verified = bool(remote_extra.get("remote_hearing_verified"))
                    if deadline_url and deadline_url_verified and (not incoming_url or not incoming_url_verified):
                        remote_extra.update(
                            {
                                "remote_hearing_detected": True,
                                "remote_hearing_mode": clean_text(getattr(linked_deadline, "remote_hearing_mode", "") or "", 80),
                                "remote_hearing_url": deadline_url,
                                "remote_hearing_source": clean_text(getattr(linked_deadline, "remote_hearing_source", "") or "", 240),
                                "remote_hearing_verified": True,
                                "remote_hearing_integrity": clean_text(getattr(linked_deadline, "remote_hearing_integrity", "") or "", 80),
                                "remote_hearing_time": clean_text(getattr(linked_deadline, "remote_hearing_time", "") or "", 80),
                                "remote_hearing_platform": clean_text(getattr(linked_deadline, "remote_hearing_platform", "") or "", 120),
                                "remote_hearing_meeting_id": clean_text(getattr(linked_deadline, "remote_hearing_meeting_id", "") or "", 160),
                                "remote_hearing_passcode": clean_text(getattr(linked_deadline, "remote_hearing_passcode", "") or "", 160),
                                "remote_hearing_access_info": clean_text(getattr(linked_deadline, "remote_hearing_access_info", "") or "", 1600),
                                "remote_hearing_evidence_json": getattr(linked_deadline, "remote_hearing_evidence_json", "") or "[]",
                                "remote_hearing_pdf_required": False,
                            }
                        )
                    deadline_access_info = clean_text(getattr(linked_deadline, "remote_hearing_access_info", "") or "", 1600)
                    incoming_access_info = clean_text(remote_extra.get("remote_hearing_access_info") or "", 1600)
                    if deadline_access_info and _remote_hearing_access_info_is_better(deadline_access_info, incoming_access_info):
                        remote_extra["remote_hearing_access_info"] = deadline_access_info
                        remote_extra["remote_hearing_pdf_required"] = bool(
                            getattr(linked_deadline, "remote_hearing_pdf_required", remote_extra.get("remote_hearing_pdf_required"))
                        )
                        if getattr(linked_deadline, "remote_hearing_detected", False):
                            remote_extra["remote_hearing_detected"] = True
                        for key in ("hearing_mode", "hearing_mode_source", "hearing_time"):
                            linked_value = clean_text(getattr(linked_deadline, key, "") or "", 240)
                            if linked_value:
                                remote_extra[key] = linked_value
                        for key in (
                            "remote_hearing_mode",
                            "remote_hearing_time",
                            "remote_hearing_platform",
                            "remote_hearing_meeting_id",
                            "remote_hearing_passcode",
                            "remote_hearing_evidence_json",
                        ):
                            linked_value = getattr(linked_deadline, key, "") or ""
                            if linked_value not in ("", "[]", None):
                                remote_extra[key] = linked_value
            modification_note_lines: list[str] = []
            if deadline_id and self.scadenziario_db_path:
                try:
                    modified_deadline = self._scadenziario_manager().get(deadline_id)
                except Exception:
                    modified_deadline = None
                modifications = modification_lines(modified_deadline) if modified_deadline is not None else []
                if modifications and modifications[-1]["message_id"] != message_id:
                    # Il termine è stato spostato da una comunicazione di cancelleria
                    # successiva: una rilettura della fonte precedente non deve
                    # riportare in agenda la data superata.
                    return {
                        "ok": True,
                        "message": "Agenda non modificata: il termine è stato modificato da una comunicazione successiva.",
                        "agenda_id": clean_text(getattr(modified_deadline, "id_appuntamento", "") or "", 120),
                        "agenda_outcome": "skipped_term_modified",
                    }
                if modifications:
                    modification_note_lines = [
                        line.strip()
                        for line in str(getattr(modified_deadline, "note", "") or "").splitlines()
                        if line.strip().startswith((TERM_MODIFICATION_HUMAN_PREFIX, TERM_MODIFICATION_COMMUNICATION_PREFIX))
                    ]
            remote_lines = _remote_hearing_note_lines(report, proposal, extra=remote_extra)
            profile = report.get("procedural_profile") if isinstance(report.get("procedural_profile"), dict) else {}
            remote_hearing_payload = report.get("remote_hearing") if isinstance(report.get("remote_hearing"), dict) else {}
            operational_message = _procedural_operational_message(profile, remote_hearing_payload)
            data_ora = _agenda_datetime_for_pec_proposal(target_date, proposal, report, remote_extra)
            ora_segnaposto = False
            if not data_ora:
                fallback_day = _date_from_iso_or_it(target_date) if proposal.get("force_agenda_without_time") else None
                if fallback_day:
                    data_ora = datetime.combine(fallback_day, datetime.min.time()).replace(hour=9).isoformat(timespec="seconds")
                    ora_segnaposto = True
                else:
                    return {
                        "ok": False,
                        "agenda_skipped": True,
                        "message": "Agenda non aggiornata: la PEC non contiene un'udienza o un impegno con orario certo.",
                        "agenda_outcome": "skipped_no_certain_time",
                    }
            agenda_title = _agenda_title_for_pec_deadline(title)
            remote_hearing = bool(remote_extra.get("remote_hearing_detected") or remote_extra.get("remote_hearing_url"))
            is_hearing = remote_hearing or str(proposal.get("deadline_kind") or "") == "udienza" or "udienza" in agenda_title.lower()
            location = {
                "presenza": "Udienza in presenza",
                "remoto": "Udienza da remoto",
                "mista": "Udienza mista: in presenza e da remoto",
                "note_scritte": "Trattazione scritta",
                "incerta": "Modalità udienza da verificare",
            }.get(clean_text(remote_extra.get("hearing_mode") or "", 40), "")
            if remote_extra.get("remote_hearing_url"):
                location = "Udienza da remoto"
            duration = 60 if is_hearing else 45
            agenda_cliente = clean_text(profile.get("cliente") or "", 160)
            agenda_tribunale = clean_text(profile.get("ufficio") or "", 180)
            agenda_procedimento = clean_text(profile.get("numero_rg") or "", 60)
            if agenda_procedimento and not agenda_procedimento.upper().startswith("RG"):
                agenda_procedimento = f"RG {agenda_procedimento}"
            if not agenda_procedimento:
                agenda_procedimento = linked_fascicolo_id
            description = "\n".join(
                part
                for part in (
                    f"PEC_AUDIT:{message_id}",
                    *modification_note_lines,
                    operational_message,
                    clean_text(proposal.get("reason")) or "Presidio operativo generato dalla PEC.",
                    *remote_lines,
                    f"Fascicolo: {linked_fascicolo_id}" if linked_fascicolo_id else "",
                    f"Scadenza: {deadline_id}" if deadline_id else "",
                    f"Tipo evento: {proposal.get('source_event_type') or report.get('event_type') or '-'}",
                    f"Decorrenza letta: {proposal.get('source_event_at') or '-'}",
                    "Fonte: pipeline PEC audit-grade.",
                    ORA_DA_CONFERMARE if ora_segnaposto else "",
                )
                if part
            )
            last_report: dict[str, Any] = {}
            for agenda_data_ora in [data_ora]:
                event = EventoImportato(
                    uid=event_uid,
                    titolo=agenda_title[:120],
                    data_ora=agenda_data_ora,
                    durata_minuti=duration,
                    tutto_giorno=False,
                    luogo=location,
                    descrizione=description,
                    stato_ical="CONFIRMED",
                    organizzatore=_deadline_responsible_actor(actor),
                )
                # La stessa udienza già in agenda da un'altra fonte (altra PEC, documenti, portale, calendario):
                # la PEC diventa una prova in più della voce esistente, non una seconda voce.
                esistente = agenda.trova_per_uid_esterno(event_uid, provider="pec_audit", profile_id="pec_scadenziario")
                from pct.esito_udienza import MARCATORE as MARCATORE_ESITO_UDIENZA

                if (esistente and str(getattr(esistente.stato, "value", esistente.stato)) == "COMPLETATO"
                        and f"Scadenza: {deadline_id}" in esistente.note.splitlines()
                        and any(riga.startswith(f"{MARCATORE_ESITO_UDIENZA}:decisa:") for riga in esistente.note.splitlines())
                        and esistente.data_ora == agenda_data_ora):
                    last_report = {"outcome": "skipped", "appuntamento": esistente,
                                   "message": "Esito della trattazione già registrato dalla sentenza."}
                    continue
                equivalente = None
                # Art. 127-ter c.p.c.: il termine per le note vale come udienza, quindi stessa regola di equivalenza.
                if (is_hearing or titolo_note_127_ter(agenda_title)) and esistente is None:
                    equivalente = udienza_equivalente(
                        agenda.tutti(), id_fascicolo=linked_fascicolo_id, procedimento=agenda_procedimento,
                        data_ora=agenda_data_ora, ora_certa=not ora_segnaposto,
                    )
                if equivalente is not None:
                    last_report = {
                        "outcome": "merged_existing",
                        "appuntamento": riunisci_fonte(agenda, equivalente, fonte=f"PEC_AUDIT:{message_id}",
                                                       data_ora=agenda_data_ora, ora_certa=not ora_segnaposto),
                        "message": "Udienza già in agenda: la PEC è stata aggiunta come fonte.",
                    }
                else:
                    last_report = agenda.upsert_da_evento_importato(
                        event,
                        provider="pec_audit",
                        source_url=source_url,
                        profile_id="pec_scadenziario",
                        default_tipo=TipoAppuntamento.UDIENZA if is_hearing else TipoAppuntamento.SCADENZA,
                        reminder_minuti=1440,
                        allow_overlap=True,
                        id_fascicolo=linked_fascicolo_id,
                    )
                if last_report.get("outcome") != "conflict":
                    appuntamento = last_report.get("appuntamento")
                    agenda_id = str(getattr(appuntamento, "id", "") or "")
                    agenda_updates = {
                        key: value
                        for key, value in {
                            "procedimento": agenda_procedimento,
                            "cliente": agenda_cliente,
                            "tribunale": agenda_tribunale,
                            "hearing_mode": remote_extra.get("hearing_mode"),
                            "hearing_time": remote_extra.get("hearing_time"),
                            "remote_hearing_detected": remote_extra.get("remote_hearing_detected"),
                            "remote_hearing_mode": remote_extra.get("remote_hearing_mode"),
                            "remote_hearing_url": remote_extra.get("remote_hearing_url"),
                            "remote_hearing_source": remote_extra.get("remote_hearing_source"),
                            "remote_hearing_verified": remote_extra.get("remote_hearing_verified"),
                            "remote_hearing_platform": remote_extra.get("remote_hearing_platform"),
                            "remote_hearing_meeting_id": remote_extra.get("remote_hearing_meeting_id"),
                            "remote_hearing_passcode": remote_extra.get("remote_hearing_passcode"),
                            "remote_hearing_access_info": remote_extra.get("remote_hearing_access_info"),
                            "remote_hearing_pdf_required": remote_extra.get("remote_hearing_pdf_required"),
                        }.items()
                        if value not in ("", None)
                    }
                    if linked_fascicolo_id and not getattr(appuntamento, "id_fascicolo", ""):
                        agenda_updates["id_fascicolo"] = linked_fascicolo_id
                    current_remote_url = clean_text(
                        getattr(appuntamento, "remote_hearing_url", "") or "",
                        1200,
                    )
                    current_remote_verified = bool(
                        getattr(appuntamento, "remote_hearing_verified", False)
                    )
                    incoming_remote_url = clean_text(
                        agenda_updates.get("remote_hearing_url") or "",
                        1200,
                    )
                    incoming_remote_verified = bool(
                        agenda_updates.get("remote_hearing_verified", False)
                    )
                    if current_remote_url and current_remote_verified and (
                        not incoming_remote_url or not incoming_remote_verified
                    ):
                        for key in tuple(agenda_updates):
                            if key.startswith("remote_hearing_"):
                                agenda_updates.pop(key, None)
                    current_access_info = clean_text(
                        getattr(appuntamento, "remote_hearing_access_info", "") or "",
                        1600,
                    )
                    incoming_access_info = clean_text(
                        agenda_updates.get("remote_hearing_access_info") or "",
                        1600,
                    )
                    if incoming_access_info:
                        if not _remote_hearing_access_info_is_actionable(incoming_access_info) or (
                            current_access_info
                            and not _remote_hearing_access_info_is_better(incoming_access_info, current_access_info)
                        ):
                            agenda_updates.pop("remote_hearing_access_info", None)
                    effective_access_info = clean_text(
                        agenda_updates.get("remote_hearing_access_info") or current_access_info,
                        1600,
                    )
                    if _remote_hearing_access_info_is_actionable(effective_access_info):
                        incoming_platform = clean_text(
                            agenda_updates.get("remote_hearing_platform") or "",
                            120,
                        )
                        current_platform = clean_text(
                            getattr(appuntamento, "remote_hearing_platform", "") or "",
                            120,
                        )
                        if incoming_platform.casefold() in _GENERIC_REMOTE_HEARING_PLATFORMS:
                            agenda_updates.pop("remote_hearing_platform", None)
                        if current_platform.casefold() in _GENERIC_REMOTE_HEARING_PLATFORMS:
                            agenda_updates["remote_hearing_platform"] = ""
                    if agenda_id and agenda_updates:
                        try:
                            appuntamento = agenda.modifica(agenda_id, **agenda_updates)
                        except Exception:
                            pass
                    related_updated = self._sync_related_pec_agenda_entries(
                        agenda,
                        primary_id=agenda_id,
                        message_id=message_id,
                        event_uid=event_uid,
                        source_url=source_url,
                        deadline_id=deadline_id,
                        title=agenda_title[:120],
                        data_ora=agenda_data_ora,
                        durata_minuti=duration,
                        luogo=location,
                        note=agenda._note_da_evento_importato(event, provider="pec_audit", source_url=source_url),
                        linked_fascicolo_id=linked_fascicolo_id,
                    )
                    return {
                        "ok": True,
                        "message": "Presidio operativo collegato all'agenda.",
                        "agenda_id": agenda_id,
                        "agenda_outcome": str(last_report.get("outcome") or ""),
                        "agenda_href": f"/agenda/{agenda_id}" if agenda_id else "/agenda",
                        "related_agenda_updated": related_updated,
                    }
            return {
                "ok": False,
                "message": "Scadenza creata, ma l'agenda aveva già impegni sovrapposti negli orari di presidio.",
                "agenda_outcome": str(last_report.get("outcome") or "conflict"),
            }
        except Exception as exc:
            return {"ok": False, "message": f"Agenda non aggiornata: {exc}"}

    def _sync_related_pec_agenda_entries(
        self,
        agenda: Any,
        *,
        primary_id: str,
        message_id: str,
        event_uid: str,
        source_url: str,
        deadline_id: str,
        title: str,
        data_ora: str,
        durata_minuti: int,
        luogo: str,
        note: str,
        linked_fascicolo_id: str,
    ) -> int:
        marker = f"PEC_AUDIT:{message_id}"
        updated = 0
        for app in agenda.tutti():
            app_id = str(getattr(app, "id", "") or "")
            if app_id and app_id == primary_id:
                continue
            app_note = str(getattr(app, "note", "") or "")
            app_source = str(getattr(app, "external_source_url", "") or "")
            app_uid = str(getattr(app, "external_uid", "") or "")
            note_lines = {line.strip() for line in app_note.splitlines() if line.strip()}
            if any(line.startswith(f"{TERM_MODIFICATION_LINE_PREFIX}|") for line in note_lines):
                # Promemoria della data superata con il testo della modifica: resta in agenda.
                continue
            same_marker = marker in note_lines or f"UID esterno: {event_uid}" in note_lines
            same_deadline = bool(deadline_id and f"Scadenza: {deadline_id}" in note_lines)
            same_source = bool(
                source_url
                and app_source == source_url
                and (same_marker or app_uid == event_uid)
            )
            same_pec = (
                app_uid == event_uid
                or same_marker
                or same_deadline
                or same_source
            )
            if not same_pec:
                continue
            if primary_id and app_id:
                try:
                    agenda.elimina(app_id)
                    updated += 1
                except Exception:
                    continue
        return updated

    def _validation_report_from_parsed(self, parsed: dict[str, Any]) -> dict[str, Any]:
        attachments: list[dict[str, Any]] = []
        for item in list(parsed.get("attachments") or []):
            if not isinstance(item, dict):
                continue
            filename = clean_text(item.get("filename"), 240)
            content_type = clean_text(item.get("content_type"), 120)
            probe = AttachmentPayload(
                index=int(item.get("index") or len(attachments)),
                filename=filename or f"allegato-{len(attachments) + 1}.bin",
                content_type=content_type or "application/octet-stream",
                data=b"",
            )
            classification, score, reason = classify_attachment(probe, json.dumps(parsed, ensure_ascii=False)[:3000])
            attachments.append(
                {
                    "filename": filename,
                    "content_type": content_type,
                    "classification": classification,
                    "classification_score": score,
                    "classification_reason": reason,
                    "signature_status": "non_verificata",
                }
            )
        return build_validation_report(parsed, attachments)

    def existing_deadlines_by_message_id(self, message_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        wanted = {clean_text(item) for item in message_ids if clean_text(item)}
        if not wanted or not self.scadenziario_db_path:
            return {}
        try:
            manager = self._scadenziario_manager()
            result: dict[str, dict[str, Any]] = {}
            pattern = re.compile(r"\bPEC_AUDIT:([A-Za-z0-9_.:-]+)")
            for existing in manager.tutte(solo_aperte=False):
                notes = str(getattr(existing, "note", "") or "")
                for match in pattern.finditer(notes):
                    message_id = clean_text(match.group(1))
                    if message_id in wanted and message_id not in result:
                        result[message_id] = {
                            "deadline_id": str(getattr(existing, "id", "") or ""),
                            "due_date": str(getattr(existing, "data_scadenza", "") or ""),
                            "agenda_id": str(getattr(existing, "id_appuntamento", "") or ""),
                            "title": str(getattr(existing, "titolo", "") or ""),
                        }
                        break
            return result
        except Exception:
            return {}

    def skipped_deadlines_by_message_id(self, message_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        values: list[str] = []
        seen: set[str] = set()
        for item in message_ids:
            value = clean_text(item)
            if value and value not in seen:
                seen.add(value)
                values.append(value)
        if not values:
            return {}
        result: dict[str, dict[str, Any]] = {}
        try:
            with self.connect() as conn:
                for offset in range(0, len(values), 900):
                    chunk = values[offset : offset + 900]
                    placeholders = ",".join("?" for _ in chunk)
                    rows = conn.execute(
                        f"""
                        SELECT resource_id, payload_json, occurred_at
                        FROM pec_audit_log
                        WHERE tenant_id=?
                          AND action='pec.deadline.skipped_expired'
                          AND resource_type='pec_message'
                          AND resource_id IN ({placeholders})
                        ORDER BY occurred_at DESC
                        """,
                        (self.tenant_id, *chunk),
                    ).fetchall()
                    for row in rows:
                        message_id = clean_text(row["resource_id"])
                        if not message_id or message_id in result:
                            continue
                        try:
                            payload = json.loads(row["payload_json"] or "{}")
                        except Exception:
                            payload = {}
                        if str(payload.get("deadline_policy_version") or "") != DEADLINE_POLICY_VERSION:
                            continue
                        result[message_id] = {
                            "message_id": message_id,
                            "due_date": clean_text(payload.get("due_date")),
                            "expired": True,
                            "message": "Termine già superato: già verificato con la politica scadenze PEC corrente.",
                            "occurred_at": clean_text(row["occurred_at"]),
                        }
        except Exception:
            return {}
        return result

    @staticmethod
    def _message_id_from_deadline_note(note: str) -> str:
        values = PecAuditRepository._message_ids_from_deadline_note(note)
        return values[0] if values else ""

    @staticmethod
    def _message_ids_from_deadline_note(note: str) -> list[str]:
        values: list[str] = []
        seen: set[str] = set()
        for match in re.finditer(r"\bPEC_AUDIT:([^\s\r\n]+)", str(note or "")):
            value = match.group(1).strip().strip(".,;")
            canonical = PecAuditRepository._canonical_pec_source_message_id(value)
            if not canonical:
                continue
            if canonical not in seen:
                seen.add(canonical)
                values.append(canonical)
        return values

    @staticmethod
    def _canonical_pec_source_message_id(value: Any) -> str:
        """Restituisce il messaggio PEC sorgente anche per marker multi-udienza.

        Le righe Agenda/Scadenziario possono usare marker del tipo
        ``PEC_AUDIT:pec_x:hearing:...``. Il MIME e il report restano pero'
        associati al solo ``pec_x``: usare il marker completo per rileggere la
        PEC impediva il recupero della versione piu' recente.
        """

        text = clean_text(value, 220).strip().strip(".,;")
        if not text.startswith("pec_"):
            return ""
        return clean_text(text.split(":", 1)[0], 160)

    def record_pec_schedule_change_receipt(
        self,
        message_id: str,
        *,
        parsed: dict[str, Any] | None = None,
        report: dict[str, Any] | None = None,
        message: dict[str, Any] | None = None,
        actor: str = "pec-api",
    ) -> dict[str, Any]:
        """Riporta in agenda la ricezione di ogni comunicazione di cancelleria.

        L'impegno «PEC ricevuta: …» è collocato nel giorno e all'ora di consegna della PEC
        (ora italiana): rinvii e modifiche di data, sentenze, estinzioni, designazioni del
        giudice, costituzioni, fissazioni e altri provvedimenti. Per i cambi di data le udienze
        superate dello stesso fascicolo passano a «rinviato»; per sentenze ed estinzioni i
        termini aperti dal provvedimento sono proposti in bozza nello scadenziario.
        Idempotente per messaggio; un impegno già completato dall'avvocato non viene riaperto.
        """

        from pct.agenda import StatoAppuntamento, TipoAppuntamento
        from pct.ical_import import EventoImportato

        if not self.agenda_db_path:
            return {"ok": False, "skipped": "agenda_non_configurata"}
        clean_id = clean_text(message_id, 180)
        try:
            detail = self.get_message_detail(clean_id)
        except Exception:
            return {"ok": True, "skipped": "messaggio_non_trovato"}
        stored_message = detail.get("message") if isinstance(detail.get("message"), dict) else {}
        if not clean_text(stored_message.get("received_at") or ""):
            return {"ok": True, "skipped": "messaggio_non_trovato"}
        parsed = parsed if isinstance(parsed, dict) and parsed else (detail.get("parsed") or {})
        if not (isinstance(report, dict) and isinstance(report.get("procedural_profile"), dict) and report.get("procedural_profile")):
            report = detail.get("validation_report") if isinstance(detail.get("validation_report"), dict) else {}
        profile = report.get("procedural_profile") if isinstance(report.get("procedural_profile"), dict) else {}
        proposal = report.get("deadline_proposal") if isinstance(report.get("deadline_proposal"), dict) else {}
        body = parsed.get("body") if isinstance(parsed.get("body"), dict) else {}
        comm = classify_court_communication(
            profile,
            body_text=str(body.get("text") or body.get("html_text") or ""),
            fallback_date=clean_text(proposal.get("due_date") or "", 20),
            fallback_time=clean_text(proposal.get("event_time") or "", 10).replace(".", ":"),
        )
        event_type = clean_text(report.get("event_type") or profile.get("evento_pec") or "", 80)
        ministerial_xml = any(
            str(name or "").strip().lower().endswith("comunicazione.xml")
            for name in list(profile.get("documenti_letti") or [])
        )
        if comm is None or (comm.change is None and event_type != "comunicazione_cancelleria" and not ministerial_xml):
            return {"ok": True, "skipped": "nessun_cambio"}
        if mismatch := _ruolo_diverso_in_allegato_cancelleria(report, detail.get("attachments") or ()):
            return {"ok": True, "skipped": "provvedimento_altro_ruolo", "expected_rg": mismatch[0], "document_rg": mismatch[1]}
        change = comm.change
        received = receipt_datetime_rome(
            _field_date_value(parsed, "data_consegna"),
            stored_message.get("received_at"),
        )
        if received is None:
            return {"ok": False, "skipped": "data_ricezione_assente", "message": "Data di consegna della PEC non leggibile."}
        received = received.replace(second=0)
        message = message if isinstance(message, dict) else {}
        fascicolo_id = clean_text(message.get("linked_fascicolo_id") or stored_message.get("linked_fascicolo_id") or "", 120)
        # Il provvedimento allegato alla comunicazione entra nel fascicolo: da lì partono le letture.
        self._save_court_provvedimento_to_fascicolo(
            message_id=clean_id, fascicolo_id=fascicolo_id, kind=comm.kind, event=comm.event,
            received_day=received.date().isoformat(), actor=actor,
        )
        rg = change_normalize_rg(profile.get("numero_rg"))
        agenda = self._agenda_manager()
        appointments = list(agenda.tutti())
        already_rescheduled = [
            item
            for item in appointments
            if any(row["message_id"] == clean_id for row in reschedule_markers(getattr(item, "note", "")))
        ]
        selected: list[Any] = []
        reason = ""
        if change is not None:
            selected, reason = select_rescheduled_appointments(
                appointments,
                fascicolo_id=fascicolo_id,
                rg=rg,
                change=change,
                received_on=received.date(),
                message_id=clean_id,
            )
            if change.kind == "udienza_revocata":
                # La revoca può sostituire l'udienza con note allo stesso giorno.
                same_day = [
                    item
                    for item in appointments
                    if item not in selected
                    and str(getattr(item, "data_ora", "") or "")[:10] == change.new_date
                    and str(getattr(getattr(item, "stato", ""), "value", getattr(item, "stato", ""))) in {"PROGRAMMATO", "CONFERMATO"}
                    and "udienza" in str(getattr(item, "titolo", "") or "").lower()
                    and "note" not in str(getattr(item, "titolo", "") or "").lower()
                    and f"PEC_AUDIT:{clean_id}" not in str(getattr(item, "note", "") or "")
                    and not str(getattr(item, "external_uid", "") or "").startswith("PEC_RICEZIONE:")
                    and (
                        (fascicolo_id and f"Fascicolo: {fascicolo_id}" in str(getattr(item, "note", "") or ""))
                        or (rg and change_normalize_rg(getattr(item, "procedimento", "")) == rg)
                    )
                ]
                selected = [*selected, *same_day]
        previous_items = [*already_rescheduled, *[item for item in selected if item not in already_rescheduled]]
        previous_days = sorted({str(getattr(item, "data_ora", "") or "")[:10] for item in previous_items if getattr(item, "data_ora", "")})
        previous_line = ""
        if change is not None:
            if previous_days:
                previous_line = (
                    f"{CHANGE_RECEIPT_PREVIOUS_DATE_LINE} {', '.join(change_date_it(day) for day in previous_days)} "
                    "(impegno segnato come rinviato in agenda)"
                )
            else:
                previous_line = f"{CHANGE_RECEIPT_PREVIOUS_DATE_LINE} da verificare: {reason}"

        # Termini aperti dal provvedimento (sentenze, estinzioni): proposte in bozza.
        term_proposals: list[Any] = []
        labour = is_labour_matter(
            profile.get("numero_rg"),
            profile.get("ufficio"),
            profile.get("sezione"),
            (parsed.get("headers") or {}).get("subject") if isinstance(parsed.get("headers"), dict) else "",
        )
        if not labour and fascicolo_id and self.fascicoli_db_path:
            try:
                fascicolo = self._fascicoli_manager().get(fascicolo_id)
                labour = str(getattr(getattr(fascicolo, "tipo", ""), "value", getattr(fascicolo, "tipo", "")) or "").upper() == "LAVORO"
            except Exception:
                pass
        dies_day = None
        # Sentenze ed estinzioni: il termine lungo (art. 327 c.p.c.) decorre dal deposito,
        # mai dalla comunicazione di cancelleria (art. 133 c.p.c.). Valgono la data
        # dell'evento nel registro o la data di deposito letta nel testo; senza di esse
        # nessuna data inventata (resta il promemoria del proponente).
        decisorio = comm.kind in {"sentenza", "estinzione"}
        candidates: tuple[Any, ...] = (comm.event_date,) if decisorio else (comm.event_date, received.date().isoformat())
        for candidate_day in candidates:
            try:
                dies_day = date.fromisoformat(str(candidate_day or "")[:10])
                break
            except ValueError:
                continue
        if dies_day is None and decisorio:
            # Poi il testo della comunicazione e la sentenza allegata alla PEC, che porta il
            # timbro di pubblicazione: di solito la cancelleria la allega (art. 133 c.p.c.).
            # Nei documenti vale solo il timbro della sentenza con lo stesso numero della
            # comunicazione: le sentenze citate come precedenti hanno un altro numero.
            from pct.termine_lungo_sentenza import (
                data_deposito_dal_portale,
                data_pubblicazione,
                data_pubblicazione_della_sentenza,
                numero_della_comunicazione,
            )

            if fascicolo_id and self.fascicoli_db_path:
                # La sentenza depositata nel fascicolo telematico (PST) porta la data certa del deposito.
                try:
                    documenti_fascicolo = list(getattr(self._fascicoli_manager().get(fascicolo_id), "documenti", None) or [])
                except Exception:
                    documenti_fascicolo = []
                dies_day = data_deposito_dal_portale(documenti_fascicolo, comunicazione=received.date())
            body_parts = parsed.get("body") if isinstance(parsed.get("body"), dict) else {}
            if dies_day is None:
                dies_day = data_pubblicazione(str(body_parts.get("text") or body_parts.get("html_text") or ""))
            if dies_day is None:
                allegati = [item for item in list(detail.get("attachments") or []) if isinstance(item, dict)]
                dies_day = data_pubblicazione_della_sentenza(
                    "\n".join(_attachment_ocr_text(item) for item in allegati),
                    numero_della_comunicazione(f"{comm.event} {comm.description}"),
                )
        verifiche_termini: list[str] = []
        if change is None and decisorio:
            testo_provvedimento = "\n".join(_attachment_ocr_text(item) for item in (detail.get("attachments") or []) if isinstance(item, dict))
            term_proposals = propose_provvedimento_terms(
                comm, dies_a_quo=dies_day, labour=labour,
                comunicata_il=received.date(), testo_provvedimento=testo_provvedimento,
            )
            if comm.kind == "estinzione" and not term_proposals:
                verifiche_termini.append("Estinzione: verificare sull'originale il rimedio e l'evento da cui decorre il termine.")
        if change is None and comm.kind != "sentenza":
            # Decreto del giudice del lavoro che ordina la notifica «nei termini di legge»: art. 415 c.p.c.
            try:
                from pct.notifica_ricorso_lavoro import ordine_di_notifica_nei_termini_di_legge, proposte_art_415

                allegati_415 = [item for item in list(detail.get("attachments") or []) if isinstance(item, dict)]
                udienza_415 = None
                try:
                    udienza_415 = date.fromisoformat(str(comm.date or "")[:10]) if comm.date else None
                except ValueError:
                    udienza_415 = None
                testo_415 = "\n".join(_attachment_ocr_text(item) for item in allegati_415)
                term_proposals = list(term_proposals) + proposte_art_415(testo_415, udienza=udienza_415)
                if ordine_di_notifica_nei_termini_di_legge(testo_415):
                    verifiche_termini.append(
                        "Notifica di ricorso e decreto (art. 415 c.p.c.): verificare l'udienza e se la notifica "
                        "avviene in Italia o all'estero prima di confermare il termine a difesa."
                    )
            except Exception as exc:  # la proposta non deve fermare la registrazione della comunicazione
                logging.getLogger(__name__).warning("Termini dell'art. 415 non proposti: %s", exc)
        note_127_ter = None
        provvedimento = None
        if change is None and comm.kind not in {"sentenza", "estinzione"}:
            # Il provvedimento del giudice allegato alla comunicazione (pct/provvedimenti): udienze e modalità,
            # termini scritti dal giudice o fissati dalla legge, adempimenti e domande all'avvocato. Il decreto
            # ex art. 127-ter c.p.c. senza data è un suo caso (pct/note_127_ter). Le bozze passano dal
            # meccanismo dei termini proposti qui sotto, senza doppioni con gli altri percorsi della PEC.
            try:
                provvedimento, proposte_provvedimento = self._esamina_provvedimento_giudice(
                    detail, parsed, profile, report, fascicolo_id=fascicolo_id, rg=rg, appuntamenti=appointments,
                    comunicata_il=received.date(), gia_proposti=[item.code for item in term_proposals],
                )
                note_127_ter = provvedimento.note_127_ter if provvedimento is not None else None
                term_proposals = list(term_proposals) + list(proposte_provvedimento)
                if comm.kind == "provvedimento" and provvedimento is not None and note_127_ter is None:
                    termini_note = [
                        voce for voce in provvedimento.voci
                        if voce.regola_id == "127ter.termine_note" and voce.giorno and voce.prova
                    ]
                    if len(termini_note) == 1:
                        termine_note = termini_note[0]
                        comm = replace(comm, kind="fissazione_termine", date=termine_note.giorno.isoformat(), time=termine_note.ora)
            except Exception as exc:  # la proposta non deve fermare la registrazione della comunicazione
                logging.getLogger(__name__).warning("Provvedimento del giudice non esaminato: %s", exc)
        if (event_type == "comunicazione_cancelleria" or ministerial_xml) and apre_opposizione_127_ter(profile) and not any(
            str(getattr(item, "code", "") or "") == CODICE_OPPOSIZIONE_127_TER for item in term_proposals
        ):
            # «FISSATO TERMINE PER NOTE IN SOST. UDIENZA»: dalla comunicazione decorrono i cinque giorni per
            # l'eventuale opposizione (art. 127-ter, comma 2, c.p.c.), proposti in bozza come termine a sé.
            try:
                opposizione = proposta_opposizione_127_ter(received.date(), lavoro=labour, oggi=datetime.now(ROME_TZ).date())
                if opposizione is not None:
                    term_proposals = [*term_proposals, opposizione]
            except Exception as exc:  # la proposta non deve fermare la registrazione della comunicazione
                logging.getLogger(__name__).warning("Opposizione ex art. 127-ter non proposta: %s", exc)
        if change is None and comm.kind == "sentenza" and fascicolo_id and self.scadenziario_db_path:
            # Scadenze procedurali già passate alla sentenza: avviso all'avvocato, mai chiusura automatica.
            try:
                from pct.scadenze_superate_sentenza import segnala_scadenze_superate

                segnala_scadenze_superate(
                    self._scadenziario_manager(), fascicolo_id=fascicolo_id,
                    giorno_sentenza=(dies_day or received.date()).isoformat(),
                    origine=f"PEC di cancelleria del {received:%d/%m/%Y}",
                )
            except Exception as exc:  # l'avviso non deve fermare la registrazione della comunicazione
                logging.getLogger(__name__).warning("Scadenze superate dalla sentenza non segnalate: %s", exc)

        new_label = ""
        if change is not None:
            new_label = schedule_change_new_date_label(change)
        elif comm.date:
            new_label = f"{change_date_it(comm.date)} ore {comm.time}" if comm.time else change_date_it(comm.date)
        uid = schedule_change_receipt_uid(clean_id)
        cliente = clean_text(profile.get("cliente") or profile.get("attore_principale") or "", 160)
        ufficio = clean_text(profile.get("ufficio") or "", 180)
        today_rome = datetime.now(ROME_TZ).date().isoformat()
        description = "\n".join(
            part
            for part in (
                uid,
                f"{CHANGE_RECEIPT_KIND_LINE} {comm.label}",
                f"{CHANGE_RECEIPT_AT_LINE} {received:%d/%m/%Y} alle {received:%H:%M} (ora italiana)",
                (f"{CHANGE_RECEIPT_NEW_DATE_LINE} {new_label}" if change is not None else f"Data letta: {new_label}") if new_label else "",
                previous_line,
                f"Ufficio: {ufficio}" if ufficio else "",
                f"RG: {rg}" if rg else "",
                f"Cliente: {cliente}" if cliente else "",
                f"Giudice: {clean_text(profile.get('giudice') or '', 120)}" if clean_text(profile.get("giudice") or "") else "",
                f"Evento: {comm.event}" if comm.event else "",
                f"Descrizione evento: {comm.description}" if comm.description else "",
                *(
                    f"Termine proposto (bozza da confermare nello scadenziario): {item.summary()}"
                    for item in term_proposals
                    if item.due_date >= today_rome
                ),
                *verifiche_termini,
                *(provvedimento.righe_descrizione() if provvedimento is not None else ()),
                f"Attività per l'avvocato: {communication_activity(comm)}",
                f"Fascicolo: {fascicolo_id}" if fascicolo_id else "",
                "Fonte: comunicazione di cancelleria ricevuta via PEC.",
            )
            if part
        )
        existing = agenda.trova_per_uid_esterno(uid, provider="pec_audit", profile_id=CHANGE_RECEIPT_PROFILE_ID)
        outcome = "skipped_closed"
        receipt_id = clean_text(getattr(existing, "id", "") or "", 120)
        existing_status = str(getattr(getattr(existing, "stato", ""), "value", getattr(existing, "stato", "")) or "")
        if existing is None or existing_status == "PROGRAMMATO":
            event = EventoImportato(
                uid=uid,
                titolo=communication_receipt_title(comm, rg=rg, ufficio=ufficio)[:120],
                data_ora=received.isoformat(timespec="seconds"),
                durata_minuti=15,
                tutto_giorno=False,
                luogo="",
                descrizione=description,
                stato_ical="CONFIRMED",
                organizzatore=_deadline_responsible_actor(actor),
            )
            upsert = agenda.upsert_da_evento_importato(
                event,
                provider="pec_audit",
                source_url=f"/api/pec/messages/{clean_id}",
                profile_id=CHANGE_RECEIPT_PROFILE_ID,
                default_tipo=TipoAppuntamento.ALTRO,
                reminder_minuti=0,
                allow_overlap=True,
            )
            outcome = str(upsert.get("outcome") or "")
            appointment = upsert.get("appuntamento")
            receipt_id = clean_text(getattr(appointment, "id", "") or "", 120)
            if appointment is not None:
                extra = {
                    key: value
                    for key, value in {
                        "procedimento": f"RG {rg}" if rg else "",
                        "cliente": cliente,
                        "tribunale": ufficio,
                        "id_fascicolo": fascicolo_id if not getattr(appointment, "id_fascicolo", "") else "",
                    }.items()
                    if value and getattr(appointment, key, "") != value
                }
                if extra:
                    agenda.modifica(receipt_id, **extra)
        rescheduled_ids: list[str] = []
        closed_deadline_ids: list[str] = []
        if change is not None:
            human = (
                f"{change.label}: nuova data {new_label} "
                f"(PEC ricevuta il {received:%d/%m/%Y} alle {received:%H:%M})."
            )
            for item in selected:
                item_id = clean_text(getattr(item, "id", "") or "", 120)
                if not item_id or item in already_rescheduled:
                    continue
                agenda.modifica(
                    item_id,
                    stato=StatoAppuntamento.RINVIATO,
                    note="\n".join(
                        part
                        for part in (
                            reschedule_marker(clean_id, change.new_date),
                            human,
                            "",
                            str(getattr(item, "note", "") or "").strip(),
                        )
                        if part is not None
                    ).strip(),
                )
                rescheduled_ids.append(item_id)
                if self.scadenziario_db_path:
                    try:
                        from pct.scadenziario import StatoTermine

                        manager = self._scadenziario_manager()
                        for deadline in list(manager.tutte(solo_aperte=False)):
                            if clean_text(getattr(deadline, "id_appuntamento", "") or "", 120) != item_id:
                                continue
                            if getattr(deadline, "stato", None) not in {StatoTermine.APERTO, StatoTermine.SCADUTO}:
                                continue
                            if modification_lines(deadline):
                                continue
                            manager.aggiorna(
                                str(getattr(deadline, "id", "") or ""),
                                stato=StatoTermine.ANNULLATO,
                                completata_il=datetime.now(ROME_TZ).isoformat(timespec="seconds"),
                                note="\n".join(
                                    part
                                    for part in (
                                        str(getattr(deadline, "note", "") or "").rstrip(),
                                        reschedule_marker(clean_id, change.new_date),
                                        human,
                                    )
                                    if part
                                ),
                            )
                            closed_deadline_ids.append(str(getattr(deadline, "id", "") or ""))
                    except Exception:
                        pass
                self._push_local_calendar_item("agenda", item_id)
        proposed_deadlines: list[dict[str, str]] = []
        if term_proposals and self.scadenziario_db_path:
            try:
                from pct.scadenziario import StatoTermine, TipoTermine
                from pct.scadenziario_sql_writer import ScadenziarioConflict

                manager = self._scadenziario_manager()
                all_deadlines = list(manager.tutte(solo_aperte=False))
                existing_notes = "\n".join(str(getattr(item, "note", "") or "") for item in all_deadlines)
                markers = set(existing_notes.splitlines())
                from pct.notifica_ricorso_lavoro import unifica_notifica_art_415

                proposte_da_salvare = unifica_notifica_art_415(term_proposals, oggi=today_rome) if fascicolo_id else term_proposals
                termini_note = [voce for voce in proposte_da_salvare if voce.code == CODICE_NOTE_127_TER]
                if fascicolo_id and len(termini_note) == 1:
                    termine_note = termini_note[0]
                    marcatore_note = termine_note.marker(clean_id)
                    gia_registrati = [
                        voce for voce in all_deadlines
                        if voce.id_fascicolo == fascicolo_id and voce.source_message_id == clean_id
                        and voce.deadline_profile_code == CODICE_NOTE_127_TER
                        and voce.stato == StatoTermine.APERTO and f"PEC_AUDIT:{clean_id}" in voce.note.splitlines()
                        and "Proposta confermata" not in voce.note
                    ]
                    campi = getattr(termine_note, "campi_scadenza", None) or {}
                    if (len(gia_registrati) == 1 and marcatore_note not in markers
                            and termine_note.due_date >= today_rome and campi.get("operational_due_at")
                            and getattr(termine_note, "regola_id", "") == "127ter.termine_note"):
                        scadenza = gia_registrati[0]
                        riconosciuta = str(scadenza.operational_due_at or "") in {"", scadenza.data_scadenza}
                        if riconosciuta:
                            riferimenti = _deadline_identity_line(rg=rg, ufficio=ufficio or _deadline_identity_office_sender(parsed),
                                                                   profile_code=termine_note.code, due_date=termine_note.due_date)
                            note = [riga for riga in scadenza.note.splitlines()
                                    if not riga.startswith(f"{PEC_DEADLINE_IDENTITY_PREFIX}:")]
                            manager.aggiorna(
                                scadenza.id, data_scadenza=termine_note.due_date, legal_due_at=termine_note.due_date,
                                operational_due_at=campi["operational_due_at"],
                                titolo=clean_text(f"{termine_note.title} - RG {rg}" if rg else termine_note.title, 180),
                                descrizione=termine_note.note,
                                note="\n".join((*note, marcatore_note, f"Termine da decreto: {termine_note.summary()}", riferimenti)),
                            )
                            markers.add(marcatore_note)
                            proposed_deadlines.append({
                                "deadline_id": scadenza.id, "code": termine_note.code,
                                "due_date": termine_note.due_date, "outcome": "allineato_decreto",
                            })
                for item in proposte_da_salvare:
                    marker = item.marker(clean_id)
                    altri_marker = [f"PEC_TERMINE_PROPOSTO:{clean_id}:{codice}" for codice in getattr(item, "altri_codici", ())]
                    chiave_proposta = f"PEC_TERMINE_PROPOSTO:{clean_id}:LAV_415_NOTIFICA" if altri_marker else marker
                    if item.due_date < today_rome or any(voce in markers for voce in (marker, *altri_marker)):
                        continue
                    term_title = clean_text(f"{item.title} - RG {rg}" if rg else item.title, 180)
                    identity_line = _deadline_identity_line(
                        rg=rg,
                        ufficio=ufficio or _deadline_identity_office_sender(parsed),
                        profile_code=item.code,
                        due_date=item.due_date,
                    )
                    same_term, possible_duplicate = _unlinked_deadline_duplicate(
                        all_deadlines,
                        identity_line=identity_line,
                        title=term_title,
                        source_message_id=clean_id,
                        marker=item.marker(clean_id),
                    )
                    if same_term is not None:
                        # Stessa comunicazione arrivata con un altro Message-ID: la proposta esiste gia'.
                        duplicate_line = f"{PEC_DEADLINE_DUPLICATE_OF_PREFIX}:{clean_id}"
                        same_note = str(getattr(same_term, "note", "") or "")
                        if duplicate_line not in same_note:
                            manager.aggiorna(
                                str(getattr(same_term, "id", "") or ""),
                                note="\n".join((same_note.rstrip(), duplicate_line)),
                            )
                        continue
                    try:
                        campi_scadenza = dict(getattr(item, "campi_scadenza", None) or {})
                        if campi_scadenza.get("source_snippet"):
                            allegati = [a for a in detail.get("attachments") or () if _is_pdf_attachment(a)]
                            if len(allegati) == 1:
                                campi_scadenza.setdefault("source_document_name", _attachment_name(allegati[0]))
                        scadenza = manager.nuova(
                            titolo=clean_text(f"{item.title} - RG {rg}" if rg else item.title, 180),
                            tipo=(
                                TipoTermine(item.tipo_termine) if getattr(item, "tipo_termine", "")
                                else TipoTermine.NOTIFICA if str(item.code).startswith("LAV_415_") else TipoTermine.IMPUGNAZIONE
                            ),
                            data_scadenza=item.due_date,
                            id_fascicolo=fascicolo_id,
                            descrizione=clean_text(
                                f"{communication_summary(comm).capitalize()} comunicata via PEC il {received:%d/%m/%Y}. {item.note}",
                                1600,
                            ),
                            data_decorrenza=item.dies_a_quo,
                            note="\n".join(
                                part
                                for part in (
                                    marker,
                                    *altri_marker,
                                    f"Termine proposto: {item.summary()}",
                                    "Proposta in bozza: revisione professionale obbligatoria prima della conferma.",
                                    identity_line,
                                    (
                                        f"{PEC_DEADLINE_POSSIBLE_DUPLICATE_PREFIX}:{getattr(possible_duplicate, 'id', '')} "
                                        "Possibile doppione di una proposta gia' generata da un'altra PEC: verificare."
                                    )
                                    if possible_duplicate is not None
                                    else "",
                                )
                                if part
                            ),
                            id_utente_responsabile=_deadline_responsible_actor(actor),
                            perentorio=item.perentorio,
                            stato=StatoTermine.BOZZA,
                            id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"iusentra:scadenziario:proposta:{chiave_proposta}")),
                            deadline_profile_code=item.code,
                            source_event_type="comunicazione_cancelleria",
                            source_event_at=item.dies_a_quo,
                            source_message_id=clean_id,
                            # Orario operativo, modalità d'udienza e udienza collegata (note ex art. 127-ter c.p.c.).
                            **campi_scadenza,
                        )
                    except ScadenziarioConflict:
                        # La chiave già inserita da un worker concorrente tutela la stessa proposta.
                        # Gli altri adempimenti della PEC sono elaborati separatamente.
                        continue
                    markers.update((marker, *altri_marker))
                    all_deadlines.append(scadenza)
                    proposed_deadlines.append(
                        {"deadline_id": str(getattr(scadenza, "id", "") or ""), "code": item.code, "due_date": item.due_date}
                    )
            except Exception:
                pass
        if receipt_id and outcome in {"created", "updated"}:
            self._push_local_calendar_item("agenda", receipt_id)
        payload = {
            "agenda_id": receipt_id,
            "agenda_outcome": outcome,
            "received_at": received.isoformat(timespec="minutes"),
            "communication": {
                "kind": comm.kind,
                "label": comm.label,
                "summary": communication_summary(comm),
                "date": comm.date,
                "time": comm.time,
                "event_date": comm.event_date,
            },
            "change": (
                {
                    "kind": change.kind,
                    "label": change.label,
                    "summary": schedule_change_summary(change),
                    "new_date": change.new_date,
                    "new_time": change.new_time,
                    "event_date": change.event_date,
                }
                if change is not None
                else {}
            ),
            "rescheduled_agenda_ids": rescheduled_ids,
            "closed_deadline_ids": closed_deadline_ids,
            "previous_dates": previous_days,
            "proposed_deadlines": proposed_deadlines,
            "note_127_ter": note_127_ter.come_dizionario() if note_127_ter is not None else {},
            "provvedimento": provvedimento.come_dizionario(fascicolo_id) if provvedimento is not None else {},
            "labour_matter": labour,
            "reason": reason,
        }
        if outcome in {"created", "updated"} or rescheduled_ids or proposed_deadlines:
            try:
                with self.connect() as conn:
                    self.append_audit(
                        conn,
                        action="pec.agenda.change_receipt",
                        resource_type="pec_message",
                        resource_id=clean_id,
                        payload=payload,
                        actor=actor,
                    )
            except Exception:
                pass
        return {"ok": True, "recorded": outcome, **payload}

    def _esamina_provvedimento_giudice(
        self,
        detail: dict[str, Any],
        parsed: dict[str, Any],
        profile: dict[str, Any],
        report: dict[str, Any],
        *,
        fascicolo_id: str,
        rg: str,
        appuntamenti: list[Any],
        comunicata_il: date | None = None,
        gia_proposti: list[str] | None = None,
    ) -> tuple[Any, list[Any]]:
        """Il provvedimento comunicato via PEC letto con ``pct.provvedimenti``: esito e bozze da proporre.

        Solo lettura: le bozze le crea il chiamante con il meccanismo dei termini proposti. Sono esclusi i
        codici già proposti dagli altri percorsi della stessa PEC e le scadenze equivalenti già nel fascicolo.
        """
        from pct.provvedimenti import esamina_provvedimento, proposte_scadenziario
        from pct.provvedimenti.parte_assistita import notifica_uscente_dello_studio, ruolo_cliente, ruolo_da_relata

        body = parsed.get("body") if isinstance(parsed.get("body"), dict) else {}
        allegati = [item for item in list(detail.get("attachments") or []) if isinstance(item, dict)]
        testo = "\n".join([str(body.get("text") or body.get("html_text") or ""), *(_attachment_ocr_text(item) for item in allegati)])
        fascicolo = None
        if fascicolo_id and self.fascicoli_db_path:
            try:
                fascicolo = self._fascicoli_manager().get(fascicolo_id)
            except Exception:
                fascicolo = None
        scadenze = list(self._scadenziario_manager().tutte(solo_aperte=False)) if self.scadenziario_db_path else []
        proposta = report.get("deadline_proposal") if isinstance(report.get("deadline_proposal"), dict) else {}
        legale = proposta.get("legal_deadline_proposal") if isinstance(proposta.get("legal_deadline_proposal"), dict) else {}
        opposizione = legale.get("template_code") == "CIV_OPPOSIZIONE_127_TER" or any(
            str(getattr(item, "deadline_profile_code", "") or "") == "CIV_OPPOSIZIONE_127_TER"
            and str(getattr(item, "id_fascicolo", "") or "") == fascicolo_id
            for item in scadenze
        )
        oggi = datetime.now(ROME_TZ).date()
        collegato = fascicolo_id if fascicolo is not None else ""
        esito = esamina_provvedimento(
            testo,
            oggi=oggi,
            comunicata_il=comunicata_il,
            fascicolo_id=collegato,
            rg=rg,
            ufficio=clean_text(profile.get("ufficio") or getattr(fascicolo, "tribunale", "") or "", 180),
            giudice=clean_text(profile.get("giudice") or getattr(fascicolo, "giudice", "") or "", 120),
            materia=str(getattr(getattr(fascicolo, "tipo", ""), "value", getattr(fascicolo, "tipo", "")) or ""),
            prossima_udienza=getattr(fascicolo, "data_prossima_udienza", "") if fascicolo is not None else "",
            appuntamenti=appuntamenti,
            scadenze=scadenze,
            opposizione_proposta=opposizione,
            # Parti scritte dalla cancelleria (Comunicazione.xml) confrontate col cliente del fascicolo; in loro
            # assenza, la relata con cui il difensore del cliente notifica l'atto introduttivo (art. 415, c. 4, c.p.c.),
            # solo se la PEC è verificabilmente partita dalla casella dello studio. Altrimenti il ruolo resta incerto
            # e il termine si propone con il dubbio dichiarato, mai filtrato.
            ruolo_cliente=ruolo_cliente(
                getattr(fascicolo, "nome_cliente", "") if fascicolo is not None else "",
                attore=profile.get("attore_principale"),
                convenuto=profile.get("convenuto_principale"),
                controparte=getattr(fascicolo, "controparte", "") if fascicolo is not None else "",
            ) or (
                ruolo_da_relata(testo, getattr(fascicolo, "nome_cliente", "") if fascicolo is not None else "")
                if notifica_uscente_dello_studio(
                    casella=((parsed.get("casella") or {}) if isinstance(parsed.get("casella"), dict) else {}).get("account_email"),
                    cartella=((parsed.get("casella") or {}) if isinstance(parsed.get("casella"), dict) else {}).get("folder"),
                )
                else ""
            ),
        )
        # Il proponente dei termini legali della PEC ha già il suo percorso (es. opposizione ex art. 127-ter).
        codici = [*(gia_proposti or []), str(legale.get("template_code") or "")]
        bozze = proposte_scadenziario(esito, oggi=oggi, fascicolo_id=collegato, scadenze=scadenze, codici_gia_proposti=codici)
        return esito, bozze

    def record_pec_schedule_change_receipts(
        self,
        *,
        since: str = "",
        days: int = 180,
        limit: int = 0,
        actor: str = "pec-maintenance",
    ) -> dict[str, Any]:
        """Riallinea l'agenda per le PEC di cancelleria già ricevute (manutenzione idempotente)."""

        cutoff = clean_text(since or "", 40) or (utc_now() - timedelta(days=max(int(days or 180), 1))).isoformat().replace("+00:00", "Z")
        query = "SELECT id FROM pec_messages WHERE tenant_id=? AND received_at>=? ORDER BY received_at ASC"
        params: list[Any] = [self.tenant_id, cutoff]
        if limit:
            query += " LIMIT ?"
            params.append(int(limit))
        with self.connect() as conn:
            ids = [str(row["id"]) for row in conn.execute(query, tuple(params)).fetchall()]
        summary: dict[str, Any] = {"ok": True, "checked": 0, "recorded": 0, "rescheduled": 0, "errors": [], "items": []}
        for message_id in ids:
            summary["checked"] += 1
            try:
                result = self.record_pec_schedule_change_receipt(message_id, actor=actor)
            except Exception as exc:
                summary["errors"].append({"message_id": message_id, "error": clean_text(exc, 200)})
                continue
            if result.get("skipped"):
                continue
            if result.get("recorded") in {"created", "updated"}:
                summary["recorded"] += 1
            summary["rescheduled"] += len(result.get("rescheduled_agenda_ids") or [])
            summary["items"].append(
                {
                    "message_id": message_id,
                    "agenda_id": result.get("agenda_id"),
                    "received_at": result.get("received_at"),
                    "change": (result.get("change") or {}).get("summary"),
                    "rescheduled": result.get("rescheduled_agenda_ids") or [],
                    "reason": result.get("reason"),
                }
            )
        summary["ok"] = not summary["errors"]
        return summary

    def _apply_pec_term_modification(
        self,
        *,
        manager: Any,
        previous: Any,
        modification: Any,
        message_id: str,
        source_message_id: str,
        proposal: dict[str, Any],
        report: dict[str, Any],
        linked_fascicolo_id: str,
        actor: str,
        reconciliation: dict[str, Any],
    ) -> dict[str, Any]:
        """Sposta il termine già presidiato alla data comunicata dalla cancelleria.

        La scadenza resta una sola (stesso id, stesso storico): cambiano data,
        titolo e descrizione e le note conservano data precedente e testo della
        comunicazione. In agenda la data superata diventa un promemoria «rinviato»
        con il messaggio della modifica e il termine compare alla nuova data.
        """

        from pct.agenda import StatoAppuntamento

        deadline_id = clean_text(getattr(previous, "id", "") or "", 120)
        old_date = str(getattr(previous, "data_scadenza", "") or "")[:10]
        new_date = modification.new_date
        new_label = term_date_label_it(new_date)
        marker = f"PEC_AUDIT:{message_id}"
        audit_line = modification.audit_line(old_date=old_date, message_id=message_id)
        human = f"{TERM_MODIFICATION_HUMAN_PREFIX} {modification.human_summary(old_date)}"
        communication = (
            f"{TERM_MODIFICATION_COMMUNICATION_PREFIX} {modification.communication}" if modification.communication else ""
        )
        new_title = clean_text(
            title_with_new_date(
                str(getattr(previous, "titolo", "") or ""),
                old_date=old_date,
                new_date=new_date,
                family_label=modification.family_label,
            ),
            120,
        )
        previous_note = str(getattr(previous, "note", "") or "").rstrip()
        if titolo_scelto_da_avvocato(previous):
            new_title = str(getattr(previous, "titolo", "") or new_title)
        updates: dict[str, Any] = {
            "data_scadenza": new_date,
            "operational_due_at": f"{new_date}T{modification.new_time}" if modification.new_time else new_date,
            "titolo": new_title,
            "descrizione": clean_text(
                " ".join(part for part in (human, str(getattr(previous, "descrizione", "") or "")) if part),
                1600,
            ),
            "note": "\n".join(part for part in (previous_note, marker, audit_line, human, communication) if part),
            "stato": "APERTO",
            "completata_il": "",
        }
        if clean_text(getattr(previous, "legal_due_at", "") or ""):
            updates["legal_due_at"] = new_date
        if clean_text(getattr(previous, "raw_due_at", "") or ""):
            updates["raw_due_at"] = new_date
        try:
            item = manager.aggiorna(deadline_id, **updates)
        except Exception as exc:
            return {"ok": False, "message": f"Modifica del termine non registrata: {exc}", "reconciliation": reconciliation}

        old_agenda_id = clean_text(getattr(previous, "id_appuntamento", "") or "", 120)
        previous_agenda: dict[str, Any] = {"agenda_id": old_agenda_id, "updated": False}
        if old_agenda_id and self.agenda_db_path:
            try:
                agenda = self._agenda_manager()
                old_appointment = agenda.get(old_agenda_id)
                if old_appointment is not None:
                    agenda.modifica(
                        old_agenda_id,
                        titolo=clean_text(f"Termine modificato al {new_label} - {modification.family_label}", 120),
                        stato=StatoAppuntamento.RINVIATO,
                        note="\n".join(
                            part
                            for part in (
                                audit_line,
                                human,
                                communication,
                                f"Il termine è ora in agenda al {new_label}.",
                                "",
                                str(getattr(old_appointment, "note", "") or "").strip(),
                            )
                            if part is not None
                        ).strip(),
                    )
                    previous_agenda["updated"] = True
            except Exception as exc:
                previous_agenda["error"] = clean_text(exc, 300)

        agenda_result = self._sync_pec_deadline_to_agenda(
            message_id=message_id,
            source_message_id=source_message_id,
            title=new_title,
            target_date=new_date,
            proposal={
                **proposal,
                "deadline_kind": "termine",
                "event_time": modification.new_time,
                "force_agenda_without_time": True,
                "reason": human,
            },
            report=report,
            linked_fascicolo_id=linked_fascicolo_id,
            deadline_id=deadline_id,
            actor=actor,
        )
        new_agenda_id = clean_text((agenda_result or {}).get("agenda_id") or "", 120)
        if new_agenda_id and new_agenda_id != old_agenda_id:
            try:
                item = manager.aggiorna(deadline_id, id_appuntamento=new_agenda_id)
            except Exception:
                pass
        calendar_sync: dict[str, Any] = {"deadline": self._push_local_calendar_item("scadenza", deadline_id)}
        if previous_agenda.get("updated"):
            calendar_sync["previous_agenda"] = self._push_local_calendar_item("agenda", old_agenda_id)
        if new_agenda_id:
            calendar_sync["agenda"] = self._push_local_calendar_item("agenda", new_agenda_id)
        calendar_sync["ok"] = all(bool(value.get("ok", True)) for value in calendar_sync.values() if isinstance(value, dict))
        term_modification = {
            "deadline_id": deadline_id,
            "old_date": old_date,
            "new_date": new_date,
            "family": modification.family,
            "family_label": modification.family_label,
            "event_date": modification.event_date,
            "phrase": modification.phrase,
            "previous_agenda_id": old_agenda_id,
            "agenda_id": new_agenda_id,
            "summary": human,
        }
        try:
            with self.connect() as conn:
                self.append_audit(
                    conn,
                    action="pec.deadline.term_modified",
                    resource_type="pec_message",
                    resource_id=message_id,
                    payload={**term_modification, "proposal": proposal},
                    actor=actor,
                )
        except Exception:
            pass
        return {
            "ok": True,
            "message": f"Termine modificato dalla cancelleria: dal {term_date_label_it(old_date)} al {new_label}.",
            "deadline_id": deadline_id,
            "due_date": new_date,
            "agenda": agenda_result,
            "previous_agenda": previous_agenda,
            "calendar_sync": calendar_sync,
            "already_exists": False,
            "term_modification": term_modification,
            "proposal": proposal,
            "remote_hearing": {},
            "reconciliation": reconciliation,
            "scheduled_message_id": message_id,
            "source_message_id": source_message_id,
        }

    def _reconcile_automatic_pec_deadlines(
        self,
        *,
        source_message_id: str,
        desired_markers: set[str],
        actor: str,
        reason: str,
    ) -> dict[str, Any]:
        """Annulla i soli derivati automatici superati dalla PEC corrente.

        La riconciliazione e' intenzionalmente fuori dalla UI e usa il marker
        persistito ``PEC_AUDIT`` come chiave di proprieta'. Non tocca mai
        scadenze senza marker; per quelle generate dal motore conserva invece
        la riga e l'appuntamento in stato annullato, con audit ripetibile.
        """

        source_id = self._canonical_pec_source_message_id(source_message_id)
        if not source_id or not self.scadenziario_db_path:
            return {"checked": 0, "cancelled": 0, "agenda_cancelled": 0, "errors": []}

        from pct.agenda import StatoAppuntamento
        from pct.scadenziario import StatoTermine

        marker_prefix = f"PEC_AUDIT:{source_id}"
        manager = self._scadenziario_manager()
        agenda = self._agenda_manager() if self.agenda_db_path else None
        checked = 0
        cancelled = 0
        agenda_cancelled = 0
        errors: list[str] = []
        cancelled_deadline_ids: list[str] = []
        cancelled_agenda_ids: set[str] = set()
        desired = {clean_text(marker, 260) for marker in desired_markers if clean_text(marker, 260)}

        try:
            for deadline in list(manager.tutte(solo_aperte=False)):
                note = str(getattr(deadline, "note", "") or "")
                markers = {
                    line.strip()
                    for line in note.splitlines()
                    if line.strip().startswith(marker_prefix)
                    and (line.strip() == marker_prefix or line.strip().startswith(f"{marker_prefix}:"))
                }
                if not markers:
                    continue
                # Le scadenze del presidio notifiche sono un prodotto distinto
                # della valutazione giuridica post-sentenza: condividono la
                # fonte PEC per tracciabilità, ma non sono il vecchio termine
                # PEC automatico da riconciliare. Non cancellarle quando una
                # sentenza a verbale esclude l'opposizione ex art. 127-ter.
                if "IUSENTRA_LEGAL_NOTIFICATION:" in note:
                    continue
                checked += 1
                if markers & desired:
                    continue
                deadline_id = clean_text(getattr(deadline, "id", ""), 120)
                if not deadline_id:
                    continue
                if self._evento_riunito_verificato(manager, "scadenze", deadline_id):
                    continue
                if getattr(deadline, "stato", None) != StatoTermine.ANNULLATO:
                    audit_note = (
                        "Presidio automatico annullato: l'elaborazione PEC piu' recente "
                        f"non conferma l'attivita' derivata. Motivo: {clean_text(reason, 320)}"
                    )
                    manager.aggiorna(
                        deadline_id,
                        stato=StatoTermine.ANNULLATO,
                        completata_il=datetime.now(ROME_TZ).isoformat(timespec="seconds"),
                        note="\n".join(part for part in (note.rstrip(), audit_note) if part),
                    )
                    cancelled += 1
                    cancelled_deadline_ids.append(deadline_id)
                agenda_id = clean_text(getattr(deadline, "id_appuntamento", ""), 120)
                if agenda_id:
                    cancelled_agenda_ids.add(agenda_id)
        except Exception as exc:
            errors.append(clean_text(exc, 300))

        if agenda is not None:
            try:
                for appointment in agenda.tutti():
                    appointment_id = clean_text(getattr(appointment, "id", ""), 120)
                    external_uid = clean_text(getattr(appointment, "external_uid", ""), 260)
                    appointment_note = str(getattr(appointment, "note", "") or "")
                    desired_appointment = any(
                        marker
                        and (
                            external_uid.startswith(f"{marker}:")
                            or marker in appointment_note
                        )
                        for marker in desired
                    )
                    source_owned = bool(
                        external_uid.startswith(f"{marker_prefix}:")
                        or marker_prefix in appointment_note
                        or appointment_id in cancelled_agenda_ids
                    )
                    if not source_owned or desired_appointment:
                        continue
                    if "IUSENTRA_LEGAL_NOTIFICATION:" in appointment_note:
                        continue
                    if self._evento_riunito_verificato(agenda, "agenda", appointment_id):
                        continue
                    if getattr(appointment, "stato", None) == StatoAppuntamento.ANNULLATO:
                        continue
                    agenda.cambia_stato(appointment_id, StatoAppuntamento.ANNULLATO)
                    agenda_cancelled += 1
                    cancelled_agenda_ids.add(appointment_id)
            except Exception as exc:
                errors.append(clean_text(exc, 300))

        if cancelled or agenda_cancelled:
            try:
                with self.connect() as conn:
                    self.append_audit(
                        conn,
                        action="pec.deadline.derived_reconciled",
                        resource_type="pec_message",
                        resource_id=source_id,
                        payload={
                            "desired_markers": sorted(desired),
                            "cancelled_deadline_ids": cancelled_deadline_ids,
                            "cancelled_agenda_ids": sorted(cancelled_agenda_ids),
                            "reason": clean_text(reason, 500),
                            "deadline_policy_version": DEADLINE_POLICY_VERSION,
                        },
                        actor=actor,
                    )
            except Exception as exc:
                errors.append(clean_text(exc, 300))
        return {
            "checked": checked,
            "cancelled": cancelled,
            "agenda_cancelled": agenda_cancelled,
            "errors": errors[:10],
        }

    def _detail_for_deadline_note(self, note: str) -> tuple[str, dict[str, Any]]:
        missing: list[str] = []
        for message_id in self._message_ids_from_deadline_note(note):
            try:
                return message_id, self.get_message_detail(message_id)
            except KeyError:
                missing.append(message_id)
        if missing:
            raise KeyError(f"PEC non trovate: {', '.join(missing[:5])}")
        raise KeyError("Nessun riferimento PEC nella scadenza.")

    def enrich_deadlines_with_remote_hearing_links(self, *, actor: str = "pec-maintenance", limit: int = 0) -> dict[str, Any]:
        if not self.scadenziario_db_path:
            return {"ok": False, "message": "Scadenziario non configurato.", "updated": 0, "checked": 0}
        manager = self._scadenziario_manager()
        checked = 0
        updated = 0
        agenda_updated = 0
        skipped = 0
        errors: list[str] = []
        for scadenza in manager.tutte(solo_aperte=False):
            if limit and checked >= int(limit):
                break
            message_id = ""
            note = str(getattr(scadenza, "note", "") or "")
            if "PEC_AUDIT:" not in note:
                continue
            message_id = self._message_id_from_deadline_note(note)
            checked += 1
            if not message_id:
                skipped += 1
                continue
            try:
                message_id, detail = self._detail_for_deadline_note(note)
                report = detail.get("validation_report") if isinstance(detail.get("validation_report"), dict) else {}
                proposal = report.get("deadline_proposal") if isinstance(report.get("deadline_proposal"), dict) else {}
                remote_extra = _remote_hearing_deadline_extra(report, proposal)
                remote_note_lines = _remote_hearing_note_lines(report, proposal)
                updates = _remote_hearing_updates_for_existing(scadenza, remote_extra, remote_note_lines)
                if not updates:
                    if remote_extra.get("remote_hearing_detected") or remote_extra.get("remote_hearing_url"):
                        agenda_result = self._sync_pec_deadline_to_agenda(
                            message_id=message_id,
                            title=str(getattr(scadenza, "titolo", "") or "PEC"),
                            target_date=str(getattr(scadenza, "operational_due_at", "") or getattr(scadenza, "data_scadenza", "") or ""),
                            proposal=proposal,
                            report=report,
                            linked_fascicolo_id=str(getattr(scadenza, "id_fascicolo", "") or ""),
                            deadline_id=str(getattr(scadenza, "id", "") or ""),
                            actor=actor,
                        )
                        agenda_updated += int(agenda_result.get("related_agenda_updated") or 0)
                    skipped += 1
                    continue
                scadenza = manager.aggiorna(str(getattr(scadenza, "id", "")), **updates)
                updated += 1
                agenda_result = self._sync_pec_deadline_to_agenda(
                    message_id=message_id,
                    title=str(getattr(scadenza, "titolo", "") or "PEC"),
                    target_date=str(getattr(scadenza, "operational_due_at", "") or getattr(scadenza, "data_scadenza", "") or ""),
                    proposal=proposal,
                    report=report,
                    linked_fascicolo_id=str(getattr(scadenza, "id_fascicolo", "") or ""),
                    deadline_id=str(getattr(scadenza, "id", "") or ""),
                    actor=actor,
                )
                agenda_updated += int(agenda_result.get("related_agenda_updated") or 0)
            except Exception as exc:
                errors.append(f"{message_id or getattr(scadenza, 'id', '') or 'scadenza'}: {exc}")
        return {
            "ok": not errors,
            "checked": checked,
            "updated": updated,
            "agenda_updated": agenda_updated,
            "skipped": skipped,
            "errors": errors[:20],
        }

    @staticmethod
    def _legacy_control_tower_dt(value: Any) -> datetime | None:
        text = clean_text(value, 80)
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    @staticmethod
    def _event_has_judgment_notification(event_json: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
        notifications = event_json.get("notifications") if isinstance(event_json.get("notifications"), list) else []
        for item in notifications:
            if not isinstance(item, dict):
                continue
            text = canonical_json(item).casefold()
            if (
                str(item.get("notification_case") or "") == "judgment_to_notify"
                or "judgment_to_notify" in text
                or "sentenza da valutare" in text
                or "sentenza a verbale" in text
            ):
                return True, item
        return False, {}

    @staticmethod
    def _legacy_preferred_attachment(
        conn: sqlite3.Connection,
        *,
        message_id: str,
        preferred: Any = "",
    ) -> str:
        preferred_name = clean_text(preferred, 180).strip(" -:;.,")
        if re.search(r"\.(?:pdf\.zip|zip|pdf|p7m)\b", preferred_name, flags=re.I):
            return preferred_name
        rows = conn.execute(
            """
            SELECT filename
            FROM pec_attachments
            WHERE message_id=?
            ORDER BY
              CASE
                WHEN lower(filename) LIKE '%.pdf.zip' THEN 0
                WHEN lower(filename) LIKE '%.zip' THEN 1
                WHEN lower(filename) LIKE '%.pdf' THEN 2
                ELSE 9
              END,
              attachment_index ASC
            LIMIT 1
            """,
            (message_id,),
        ).fetchall()
        return clean_text(rows[0]["filename"], 180) if rows else ""

    def _judgment_notification_candidate_for_message(self, message_id: str) -> dict[str, Any]:
        """Legge l'evento PEC audit-grade che qualifica una sentenza da notificare.

        Il report dei termini può non produrre una scadenza legale calcolabile:
        una sentenza ricevuta da cancelleria richiede comunque un presidio
        operativo di valutazione/preparazione notifica.  La fonte autorevole per
        questa decisione è ``pec_legal_events``, non il titolo storico della riga
        scadenziario né il solo calcolatore termini.
        """

        clean_message_id = clean_text(message_id, 160)
        if not clean_message_id:
            return {}
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT e.message_id, e.primary_event, e.event_json, e.event_sha256,
                       m.received_at, m.linked_fascicolo_id
                FROM pec_legal_events e
                JOIN pec_messages m ON m.id=e.message_id
                WHERE e.tenant_id=?
                  AND e.message_id=?
                  AND (
                    e.primary_event IN ('sentenza_a_verbale', 'sentenza_a_verbale_429', 'deposito_sentenza')
                    OR e.event_json LIKE '%judgment_to_notify%'
                    OR e.event_json LIKE '%sentenza_a_verbale%'
                    OR e.event_json LIKE '%sentenza da valutare%'
                  )
                ORDER BY e.created_at DESC, e.rowid DESC
                LIMIT 5
                """,
                (self.tenant_id, clean_message_id),
            ).fetchall()
            for row in rows:
                event_json = _json_loads(row["event_json"])
                event_json = event_json if isinstance(event_json, dict) else {}
                has_judgment, notification = self._event_has_judgment_notification(event_json)
                primary_event = clean_text(row["primary_event"], 80)
                if primary_event not in {"sentenza_a_verbale", "sentenza_a_verbale_429", "deposito_sentenza"} and not has_judgment:
                    continue
                source_file = clean_text(notification.get("source_file") or "", 180) if isinstance(notification, dict) else ""
                source_name = self._legacy_preferred_attachment(conn, message_id=clean_message_id, preferred=source_file)
                reason = clean_text(
                    (notification.get("reason") if isinstance(notification, dict) else "")
                    or "Sentenza o provvedimento decisorio ricevuto: valutare/preparare la notifica.",
                    700,
                )
                return {
                    "message_id": clean_message_id,
                    "received_at": clean_text(row["received_at"], 80),
                    "linked_fascicolo_id": clean_text(row["linked_fascicolo_id"], 120),
                    "source_name": source_name,
                    "reason": reason,
                    "primary_event": primary_event,
                    "event_sha256": clean_text(row["event_sha256"], 120),
                }
        return {}

    def _repair_pec_judgment_notification_deadline(
        self,
        manager: Any,
        scadenza: Any,
        *,
        message_id: str,
        actor: str,
    ) -> dict[str, Any]:
        candidate = self._judgment_notification_candidate_for_message(message_id)
        if not candidate:
            return {"checked": False, "updated": False}
        deadline_id = clean_text(getattr(scadenza, "id", ""), 120)
        if not deadline_id:
            return {"checked": True, "updated": False}

        old_note = str(getattr(scadenza, "note", "") or "")
        preserved_markers = [
            line.strip()
            for line in old_note.splitlines()
            if line.strip().startswith("IUSENTRA_LEGAL_NOTIFICATION:")
        ]
        source_name = clean_text(candidate.get("source_name"), 180)
        source_line = f"Fonte documentale: {source_name}" if source_name else ""
        reason = clean_text(candidate.get("reason"), 700)
        note_lines = [
            *preserved_markers,
            f"PEC_AUDIT:{message_id}",
            "Tipo evento: sentenza_da_valutare_per_notifica",
            f"Decorrenza letta: {candidate.get('received_at') or getattr(scadenza, 'source_event_at', '')}",
            source_line,
            reason,
            (
                "Attività per l'avvocato: esaminare la sentenza e valutare/preparare "
                "notifica, relata e prova. La comunicazione di cancelleria non prova "
                "la notifica dell'avvocato e non fa decorrere da sola il termine breve."
            ),
        ]
        updates: dict[str, Any] = {
            "titolo": "Sentenza da valutare per la notifica",
            "descrizione": (
                "Sentenza o sentenza a verbale ricevuta: esaminare il provvedimento, "
                "valutare la notifica e presidiare relata/prova."
            ),
            "note": "\n".join(line for line in note_lines if line),
            "source_event_type": "sentenza_da_valutare_per_notifica",
            "source_event_at": clean_text(candidate.get("received_at") or getattr(scadenza, "source_event_at", ""), 80),
        }
        linked_fascicolo_id = clean_text(candidate.get("linked_fascicolo_id"), 120)
        if linked_fascicolo_id and not clean_text(getattr(scadenza, "id_fascicolo", ""), 120):
            updates["id_fascicolo"] = linked_fascicolo_id
        manager.aggiorna(deadline_id, **updates)
        try:
            with self.connect() as conn:
                self.append_audit(
                    conn,
                    action="pec.deadline.judgment_notification_preserved",
                    resource_type="pec_message",
                    resource_id=message_id,
                    payload={
                        "deadline_id": deadline_id,
                        "source_name": source_name,
                        "linked_fascicolo_id": linked_fascicolo_id,
                        "status_preserved": clean_text(
                            getattr(getattr(scadenza, "stato", ""), "value", getattr(scadenza, "stato", "")),
                            40,
                        ),
                        "reason": "Presidio sentenza mantenuto anche senza termine automatico calcolabile.",
                        "deadline_policy_version": DEADLINE_POLICY_VERSION,
                    },
                    actor=actor,
                )
        except Exception:
            pass
        return {"checked": True, "updated": True, "message_id": message_id, "deadline_id": deadline_id}

    def _legacy_control_tower_sentence_candidate(self, scadenza: Any) -> dict[str, Any]:
        """Recupera la PEC audit-grade per vecchie righe Control Tower povere.

        Le vecchie scadenze ``Verifica comunicazione di cancelleria e termini``
        non contenevano il marker ``PEC_AUDIT`` pur essendo nate da una PEC.
        L'aggancio è ammesso con una fonte PEC deterministica (id messaggio o
        hash evento); per il solo storico privo di fonte serve invece un
        fascicolo certo e un solo messaggio compatibile nella finestra temporale.
        """

        status = clean_text(getattr(getattr(scadenza, "stato", ""), "value", getattr(scadenza, "stato", "")), 40).upper()
        if status in {"ANNULLATO", "COMPLETATO"}:
            return {}
        note = str(getattr(scadenza, "note", "") or "")
        if "PEC_AUDIT:" in note or "IUSENTRA_LEGAL_NOTIFICATION:" in note:
            return {}
        source_event_type = clean_text(getattr(scadenza, "source_event_type", ""), 100).casefold()
        title = clean_text(getattr(scadenza, "titolo", ""), 220).casefold()
        if source_event_type not in {"provvedimento_da_esaminare", "sentenza_da_valutare_per_notifica"} and not (
            title.startswith("verifica comunicazione di cancelleria")
            or title.startswith("termine giuridico")
        ):
            return {}
        fascicolo_id = clean_text(getattr(scadenza, "id_fascicolo", ""), 120)
        binding_text = "\n".join(
            str(value or "")
            for value in (
                note,
                getattr(scadenza, "descrizione", ""),
                getattr(scadenza, "trace_json", ""),
                getattr(scadenza, "source_url", ""),
            )
        )
        raw_source_message = clean_text(
            getattr(scadenza, "source_message_id", "")
            or getattr(scadenza, "pec_message_id", ""),
            320,
        )
        explicit_message_id = self._canonical_pec_source_message_id(raw_source_message)
        explicit_message_header = clean_text(
            getattr(scadenza, "source_message_id_header", "")
            or getattr(scadenza, "message_id_header", ""),
            320,
        ).strip("<> ").casefold()
        if not explicit_message_id and not explicit_message_header and "@" in raw_source_message:
            explicit_message_header = raw_source_message.strip("<> ").casefold()
        if not explicit_message_id:
            source_match = re.search(
                r"(?:PEC_SOURCE|PEC_MESSAGE_ID|audit_id=|/api/pec/messages/)[\s:=/]*(pec_[A-Za-z0-9_-]+)",
                binding_text,
                flags=re.I,
            )
            explicit_message_id = self._canonical_pec_source_message_id(
                source_match.group(1) if source_match else ""
            )
        if not explicit_message_header:
            header_match = re.search(
                r"(?:PEC_MESSAGE_ID_HEADER|MESSAGE_ID_HEADER|Message-ID)\s*:\s*<?([^>\s]+)>?",
                binding_text,
                flags=re.I,
            )
            explicit_message_header = clean_text(
                header_match.group(1) if header_match else "",
                320,
            ).strip("<> ").casefold()
        explicit_event_hash = clean_text(
            getattr(scadenza, "source_event_sha256", "")
            or getattr(scadenza, "event_sha256", ""),
            120,
        ).casefold()
        if not re.fullmatch(r"[a-f0-9]{64}", explicit_event_hash):
            hash_match = re.search(
                r"(?:PEC_EVENT_SHA256|EVENT_SHA256|SOURCE_SHA256)\s*:\s*([a-fA-F0-9]{64})\b",
                binding_text,
                flags=re.I,
            )
            explicit_event_hash = hash_match.group(1).casefold() if hash_match else ""
        deterministic_binding = bool(explicit_message_id or explicit_message_header or explicit_event_hash)
        source_dt = self._legacy_control_tower_dt(getattr(scadenza, "source_event_at", ""))
        if not deterministic_binding and (not fascicolo_id or source_dt is None):
            return {}

        filters = ["e.tenant_id=?"]
        params: list[Any] = [self.tenant_id]
        if explicit_message_id:
            filters.append("e.message_id=?")
            params.append(explicit_message_id)
        if explicit_message_header:
            filters.append("lower(trim(m.message_id_header, '<> '))=?")
            params.append(explicit_message_header)
        if explicit_event_hash:
            filters.append("lower(e.event_sha256)=?")
            params.append(explicit_event_hash)
        if not deterministic_binding:
            filters.append("m.linked_fascicolo_id=?")
            params.append(fascicolo_id)
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT e.message_id, e.primary_event, e.event_json, m.received_at, m.linked_fascicolo_id
                FROM pec_legal_events e
                JOIN pec_messages m ON m.id=e.message_id
                WHERE {' AND '.join(filters)}
                  AND (
                    e.primary_event IN ('sentenza_a_verbale', 'sentenza_a_verbale_429', 'deposito_sentenza')
                    OR e.event_json LIKE '%judgment_to_notify%'
                    OR e.event_json LIKE '%sentenza_a_verbale%'
                  )
                ORDER BY e.created_at DESC, e.rowid DESC
                """,
                tuple(params),
            ).fetchall()
            candidates: dict[str, tuple[sqlite3.Row, dict[str, Any], dict[str, Any]]] = {}
            for row in rows:
                received_dt = self._legacy_control_tower_dt(row["received_at"])
                if not deterministic_binding and (
                    received_dt is None
                    or source_dt is None
                    or abs((received_dt - source_dt).total_seconds()) > 180
                ):
                    continue
                event_json = _json_loads(row["event_json"])
                event_json = event_json if isinstance(event_json, dict) else {}
                has_judgment, notification = self._event_has_judgment_notification(event_json)
                primary_event = clean_text(row["primary_event"], 80)
                if primary_event not in {"sentenza_a_verbale", "sentenza_a_verbale_429", "deposito_sentenza"} and not has_judgment:
                    continue
                linked_fascicolo_id = clean_text(row["linked_fascicolo_id"], 120)
                if fascicolo_id and linked_fascicolo_id and linked_fascicolo_id != fascicolo_id:
                    continue
                message_id = clean_text(row["message_id"], 160)
                if message_id and message_id not in candidates:
                    candidates[message_id] = (row, event_json, notification)
            if len(candidates) != 1:
                return {}
            row, event_json, notification = next(iter(candidates.values()))
            message_id = clean_text(row["message_id"], 160)
            source_file = clean_text(notification.get("source_file") or "", 180) if isinstance(notification, dict) else ""
            source_name = self._legacy_preferred_attachment(conn, message_id=message_id, preferred=source_file)
            reason = clean_text(
                (notification.get("reason") if isinstance(notification, dict) else "")
                or "Sentenza o provvedimento decisorio ricevuto: valutare/preparare la notifica.",
                700,
            )
            return {
                "message_id": message_id,
                "received_at": clean_text(row["received_at"], 80),
                "linked_fascicolo_id": clean_text(row["linked_fascicolo_id"], 120),
                "source_name": source_name,
                "reason": reason,
                "primary_event": clean_text(row["primary_event"], 80),
                "event_sha256": clean_text(event_json.get("audit", {}).get("event_sha256") if isinstance(event_json.get("audit"), dict) else "", 120),
            }

    def _repair_legacy_control_tower_sentence_deadline(self, manager: Any, scadenza: Any, *, actor: str) -> dict[str, Any]:
        candidate = self._legacy_control_tower_sentence_candidate(scadenza)
        if not candidate:
            return {"checked": False, "updated": False}
        deadline_id = clean_text(getattr(scadenza, "id", ""), 120)
        if not deadline_id:
            return {"checked": True, "updated": False}
        message_id = clean_text(candidate.get("message_id"), 160)
        source_name = clean_text(candidate.get("source_name"), 180)
        source_line = f"Fonte documentale: {source_name}" if source_name else ""
        reason = clean_text(candidate.get("reason"), 700)
        note_lines = [
            f"PEC_AUDIT:{message_id}",
            "Tipo evento: sentenza_da_valutare_per_notifica",
            f"Decorrenza letta: {candidate.get('received_at') or getattr(scadenza, 'source_event_at', '')}",
            source_line,
            reason,
            "Termine legale conclusivo: no, presidio operativo automatico da verificare professionalmente.",
        ]
        updates: dict[str, Any] = {
            "titolo": "Sentenza da valutare per la notifica",
            "descrizione": (
                "Sentenza o sentenza a verbale ricevuta: la comunicazione di cancelleria "
                "non prova la notifica dell'avvocato e non fa decorrere da sola il termine breve; "
                "serve valutare/preparare notifica e prova."
            ),
            "note": "\n".join(line for line in note_lines if line),
            "source_event_type": "sentenza_da_valutare_per_notifica",
            "source_event_at": clean_text(candidate.get("received_at") or getattr(scadenza, "source_event_at", ""), 80),
        }
        linked_fascicolo_id = clean_text(candidate.get("linked_fascicolo_id"), 120)
        if linked_fascicolo_id and not clean_text(getattr(scadenza, "id_fascicolo", ""), 120):
            updates["id_fascicolo"] = linked_fascicolo_id
        manager.aggiorna(deadline_id, **updates)
        try:
            with self.connect() as conn:
                self.append_audit(
                    conn,
                    action="pec.deadline.legacy_control_tower_promoted",
                    resource_type="pec_message",
                    resource_id=message_id,
                    payload={
                        "deadline_id": deadline_id,
                        "source_name": source_name,
                        "linked_fascicolo_id": linked_fascicolo_id,
                        "reason": "Vecchia riga Control Tower arricchita con classificazione PEC audit-grade di sentenza.",
                        "deadline_policy_version": DEADLINE_POLICY_VERSION,
                    },
                    actor=actor,
                )
        except Exception:
            pass
        return {"checked": True, "updated": True, "message_id": message_id, "deadline_id": deadline_id}

    def repair_pec_deadlines(self, *, actor: str = "pec-maintenance", limit: int = 0) -> dict[str, Any]:
        if not self.scadenziario_db_path:
            return {"ok": False, "message": "Scadenziario non configurato.", "checked": 0, "updated": 0, "deleted": 0}
        manager = self._scadenziario_manager()
        agenda = self._agenda_manager() if self.agenda_db_path else None
        checked = 0
        updated = 0
        deleted = 0
        skipped = 0
        errors: list[str] = []
        handled_deadline_ids: set[str] = set()
        removed_deadline_ids: set[str] = set()
        for scadenza in list(manager.tutte(solo_aperte=False)):
            if limit and checked >= int(limit):
                break
            snapshot_deadline_id = clean_text(getattr(scadenza, "id", ""), 120)
            if snapshot_deadline_id in handled_deadline_ids or snapshot_deadline_id in removed_deadline_ids:
                continue
            message_id = ""
            note = str(getattr(scadenza, "note", "") or "")
            if "PEC_AUDIT:" not in note:
                legacy = self._repair_legacy_control_tower_sentence_deadline(manager, scadenza, actor=actor)
                if legacy.get("checked"):
                    checked += 1
                    if legacy.get("updated"):
                        updated += 1
                    else:
                        skipped += 1
                    continue
            if "PEC_AUDIT:" not in note:
                continue
            message_id = self._message_id_from_deadline_note(note)
            checked += 1
            if not message_id:
                skipped += 1
                continue
            try:
                message_id, detail = self._detail_for_deadline_note(note)
                parsed = detail.get("parsed") if isinstance(detail.get("parsed"), dict) else {}
                attachments = detail.get("attachments") if isinstance(detail.get("attachments"), list) else []
                report = build_validation_report(parsed, attachments)
                proposal = report.get("deadline_proposal") if isinstance(report.get("deadline_proposal"), dict) else {}
                source_marker = f"PEC_AUDIT:{message_id}"
                exact_duplicates = []
                for candidate in manager.tutte(solo_aperte=False):
                    candidate_note = str(getattr(candidate, "note", "") or "")
                    if "IUSENTRA_LEGAL_NOTIFICATION:" in candidate_note:
                        continue
                    candidate_lines = {
                        line.strip()
                        for line in candidate_note.splitlines()
                        if line.strip()
                    }
                    has_distinct_hearing_marker = any(
                        line.startswith(f"{source_marker}:hearing:")
                        for line in candidate_lines
                    )
                    if source_marker in candidate_lines and not has_distinct_hearing_marker:
                        exact_duplicates.append(candidate)
                if len(exact_duplicates) > 1:
                    expected_date = clean_text(proposal.get("due_date") or "", 20)[:10]
                    expected_kind = "UDIENZA" if clean_text(proposal.get("deadline_kind") or "", 40) == "udienza" else ""
                    expected_source_type = clean_text(proposal.get("source_event_type") or "", 80)
                    expected_title = clean_text(proposal.get("title") or "", 180)

                    def duplicate_rank(candidate: Any) -> tuple[int, int, int, int, int, int, int]:
                        candidate_state = str(
                            getattr(
                                getattr(candidate, "stato", None),
                                "value",
                                getattr(candidate, "stato", ""),
                            )
                            or ""
                        ).upper()
                        candidate_kind = str(
                            getattr(
                                getattr(candidate, "tipo", None),
                                "value",
                                getattr(candidate, "tipo", ""),
                            )
                            or ""
                        ).upper()
                        candidate_actor = clean_text(getattr(candidate, "id_utente_responsabile", "") or "", 80)
                        return (
                            int(candidate_state != "ANNULLATO"),
                            int(bool(expected_date) and str(getattr(candidate, "data_scadenza", "") or "")[:10] == expected_date),
                            int(bool(expected_kind) and candidate_kind == expected_kind),
                            int(
                                bool(expected_source_type)
                                and clean_text(getattr(candidate, "source_event_type", "") or "", 80) == expected_source_type
                            ),
                            int(bool(expected_title) and clean_text(getattr(candidate, "titolo", "") or "", 180) == expected_title),
                            int(bool(clean_text(getattr(candidate, "id_appuntamento", "") or "", 120))),
                            int(not candidate_actor or _deadline_responsible_actor(candidate_actor) == candidate_actor),
                        )

                    keeper = max(exact_duplicates, key=duplicate_rank)
                    keeper_id = clean_text(getattr(keeper, "id", ""), 120)
                    keeper_agenda_id = clean_text(getattr(keeper, "id_appuntamento", "") or "", 120)
                    for duplicate in exact_duplicates:
                        duplicate_id = clean_text(getattr(duplicate, "id", ""), 120)
                        if not duplicate_id or duplicate_id == keeper_id:
                            continue
                        duplicate_agenda_id = clean_text(getattr(duplicate, "id_appuntamento", "") or "", 120)
                        if agenda is not None and duplicate_agenda_id and duplicate_agenda_id != keeper_agenda_id:
                            try:
                                agenda.elimina(duplicate_agenda_id)
                            except Exception:
                                pass
                        manager.elimina(duplicate_id)
                        removed_deadline_ids.add(duplicate_id)
                        deleted += 1
                        try:
                            with self.connect() as conn:
                                self.append_audit(
                                    conn,
                                    action="pec.deadline.duplicate_deleted",
                                    resource_type="pec_message",
                                    resource_id=message_id,
                                    payload={
                                        "kept_deadline_id": keeper_id,
                                        "deleted_deadline_id": duplicate_id,
                                        "deleted_agenda_id": duplicate_agenda_id,
                                        "reason": "Rimossa proiezione automatica duplicata con lo stesso marker PEC_AUDIT.",
                                        "deadline_policy_version": DEADLINE_POLICY_VERSION,
                                    },
                                    actor=actor,
                                )
                        except Exception:
                            pass
                    scadenza = keeper
                handled_deadline_ids.add(clean_text(getattr(scadenza, "id", ""), 120))
                current_title = clean_text(getattr(scadenza, "titolo", "") or "", 180)
                judgment_presidio = self._repair_pec_judgment_notification_deadline(
                    manager,
                    scadenza,
                    message_id=message_id,
                    actor=actor,
                )
                if judgment_presidio.get("checked"):
                    if judgment_presidio.get("updated"):
                        updated += 1
                    else:
                        skipped += 1
                    continue
                is_generic_notice = current_title.startswith("Valuta termini da notifica PEC")
                if is_generic_notice and not proposal.get("auto_create") and not _report_has_legal_deadline(proposal):
                    scadenza_id = str(getattr(scadenza, "id", "") or "")
                    agenda_id = str(getattr(scadenza, "id_appuntamento", "") or "")
                    if agenda is not None:
                        if not agenda_id:
                            app = agenda.trova_per_uid_esterno(
                                f"PEC_AUDIT:{message_id}:deadline",
                                provider="pec_audit",
                                profile_id="pec_scadenziario",
                            )
                            agenda_id = str(getattr(app, "id", "") or "") if app else ""
                        if agenda_id:
                            try:
                                agenda.elimina(agenda_id)
                            except Exception:
                                pass
                    manager.elimina(scadenza_id)
                    deleted += 1
                    with self.connect() as conn:
                        self.append_audit(
                            conn,
                            action="pec.deadline.cleanup_deleted",
                            resource_type="pec_message",
                            resource_id=message_id,
                            payload={
                                "deadline_id": scadenza_id,
                                "agenda_id": agenda_id,
                                "reason": "Rimossa scadenza generica da notifica PEC senza termine o udienza concreta.",
                                "deadline_policy_version": DEADLINE_POLICY_VERSION,
                            },
                            actor=actor,
                    )
                    continue

                # La manutenzione deve rieseguire lo stesso percorso unico usato
                # dall'acquisizione PEC.  In particolare una sentenza a verbale
                # può contenere il riferimento storico all'art. 127-ter senza
                # contenere un'opposizione o un'udienza ancora da svolgere:
                # lasciare la vecchia riga aperta renderebbe Agenda, topbar e
                # notifiche incoerenti.  schedule_deadline_from_payload
                # riconcilia esclusivamente i derivati con marker PEC_AUDIT e
                # conserva sia fonte sia audit; non tocca mai scadenze manuali.
                has_hearing_proposal = any(
                    isinstance(item, dict) and clean_text(item.get("due_date") or "", 40)
                    for item in list(report.get("hearing_proposals") or [])
                )
                if proposal.get("fonte_non_certa") and not _report_has_legal_deadline(proposal):
                    # Mittente non ufficiale: la rilettura non crea e non cancella
                    # voci automatiche; quelle esistenti restano all'avvocato.
                    skipped += 1
                    continue
                if not proposal.get("auto_create") and not _report_has_legal_deadline(proposal) and not has_hearing_proposal:
                    # Nessuna azione automatica confermata: riconciliare
                    # esplicitamente prima di qualsiasi arricchimento.  Non
                    # affidiamo questa parte alla UI né a un titolo storico.
                    reconciled = {
                        "ok": False,
                        "reconciliation": self._reconcile_automatic_pec_deadlines(
                            source_message_id=message_id,
                            desired_markers=set(),
                            actor=actor,
                            reason="La rilettura della PEC non conferma un termine o un'udienza automatica.",
                        ),
                    }
                else:
                    reconciled = self.schedule_deadline_from_payload(
                        message_id,
                        parsed=parsed,
                        report=report,
                        message={"linked_fascicolo_id": str(getattr(scadenza, "id_fascicolo", "") or "")},
                        actor=actor,
                        _source_message_id=message_id,
                )
                reconciliation = reconciled.get("reconciliation") if isinstance(reconciled.get("reconciliation"), dict) else {}
                if int(reconciliation.get("cancelled") or 0):
                    # GestioneScadenziario mantiene una piccola cache per
                    # istanza. La riconciliazione usa intenzionalmente una
                    # istanza separata per non condividere stato UI: non
                    # riapplicare quindi gli aggiornamenti alla copia ancora
                    # aperta, altrimenti la riga appena annullata verrebbe
                    # riaperta. Il marker PEC_AUDIT rende sicuro il salto.
                    updated += int(reconciliation.get("cancelled") or 0)
                    continue
                refreshed = None
                try:
                    refreshed = manager.get(str(getattr(scadenza, "id", "") or ""))
                except Exception:
                    refreshed = None
                current_state = getattr(getattr(refreshed, "stato", None), "value", getattr(refreshed, "stato", ""))
                if str(current_state).upper() == "ANNULLATO":
                    updated += max(1, int(reconciliation.get("cancelled") or 0))
                    continue
                if reconciled.get("ok") or reconciled.get("expired"):
                    # Il percorso unico ha già aggiornato la riga e l'eventuale
                    # proiezione Agenda; evitare un secondo aggiornamento con
                    # campi ricostruiti da una logica differente.
                    updated += 1 if reconciled.get("ok") else 0
                    skipped += 0 if reconciled.get("ok") else 1
                    continue
                proposal_title = clean_text(proposal.get("title") or current_title, 120)
                remote_extra = _remote_hearing_deadline_extra(report, proposal)
                remote_note_lines = _remote_hearing_note_lines(report, proposal)
                updates = {
                    **_deadline_updates_for_existing(scadenza, proposal, title=proposal_title, actor=actor),
                    **_remote_hearing_updates_for_existing(scadenza, remote_extra, remote_note_lines),
                }
                if not updates:
                    skipped += 1
                    continue
                scadenza = manager.aggiorna(str(getattr(scadenza, "id", "")), **updates)
                updated += 1
                if proposal.get("auto_create"):
                    self._sync_pec_deadline_to_agenda(
                        message_id=message_id,
                        title=str(getattr(scadenza, "titolo", "") or proposal_title or "PEC"),
                        target_date=str(getattr(scadenza, "operational_due_at", "") or getattr(scadenza, "data_scadenza", "") or ""),
                        proposal=proposal,
                        report=report,
                        linked_fascicolo_id=str(getattr(scadenza, "id_fascicolo", "") or ""),
                        deadline_id=str(getattr(scadenza, "id", "") or ""),
                        actor=actor,
                    )
            except Exception as exc:
                errors.append(f"{message_id or getattr(scadenza, 'id', '') or 'scadenza'}: {exc}")
        return {
            "ok": not errors,
            "checked": checked,
            "updated": updated,
            "deleted": deleted,
            "skipped": skipped,
            "errors": errors[:20],
        }

    def get_local_acquire_run(self, run_id: str) -> dict[str, Any]:
        clean_id = clean_text(run_id)
        if not clean_id:
            return {}
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM pec_local_acquire_runs WHERE tenant_id=? AND id=?",
                (self.tenant_id, clean_id),
            ).fetchone()
        return _row_to_dict(row)

    def start_local_acquire_run(self, *, total_emails: int, batch_size: int, actor: str = "pec-api") -> dict[str, Any]:
        run_id = f"plar_{uuid.uuid4().hex[:24]}"
        now = iso_now()
        batch_value = int(batch_size if batch_size is not None else 50)
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO pec_local_acquire_runs
                (id, tenant_id, status, started_at, updated_at, cursor_index, total_emails, batch_size)
                VALUES (?,?,?,?,?,?,?,?)
                """,
                (run_id, self.tenant_id, "running", now, now, 0, int(total_emails or 0), batch_value),
            )
            self.append_audit(
                conn,
                action="pec.local_acquire.started",
                resource_type="pec_local_acquire_run",
                resource_id=run_id,
                payload={"total_emails": int(total_emails or 0), "batch_size": batch_value},
                actor=actor,
            )
        return self.get_local_acquire_run(run_id)

    def update_local_acquire_run(
        self,
        run_id: str,
        *,
        cursor_index: int,
        total_emails: int,
        batch_size: int,
        deltas: dict[str, int] | None = None,
        status: str = "running",
        payload: dict[str, Any] | None = None,
        actor: str = "pec-api",
    ) -> dict[str, Any]:
        allowed = {
            "acquired",
            "duplicates",
            "skipped_missing_mime",
            "skipped_not_pec",
            "queued_repairs",
            "deadline_created",
            "deadline_already_exists",
            "deadline_expired",
            "deadline_not_ready",
            "deadline_errors",
            "agenda_linked",
            "errors",
        }
        clean_id = clean_text(run_id)
        now = iso_now()
        status = clean_text(status) or "running"
        finished_at = now if status in {"completed", "failed", "cancelled"} else ""
        batch_value = int(batch_size if batch_size is not None else 50)
        payload_json = canonical_json(payload or {})
        with self.connect() as conn:
            row = conn.execute(
                "SELECT id FROM pec_local_acquire_runs WHERE tenant_id=? AND id=?",
                (self.tenant_id, clean_id),
            ).fetchone()
            if row is None:
                conn.execute(
                    """
                    INSERT INTO pec_local_acquire_runs
                    (id, tenant_id, status, started_at, updated_at, cursor_index, total_emails, batch_size, payload_json)
                    VALUES (?,?,?,?,?,?,?,?,?)
                    """,
                    (clean_id, self.tenant_id, "running", now, now, 0, int(total_emails or 0), batch_value, "{}"),
                )
            assignments = [
                "status=?",
                "updated_at=?",
                "finished_at=CASE WHEN ?<>'' THEN ? ELSE finished_at END",
                "cursor_index=?",
                "total_emails=?",
                "batch_size=?",
                "payload_json=?",
            ]
            args: list[Any] = [status, now, finished_at, finished_at, int(cursor_index or 0), int(total_emails or 0), batch_value, payload_json]
            for key, value in (deltas or {}).items():
                if key not in allowed:
                    continue
                assignments.append(f"{key}={key}+?")
                args.append(int(value or 0))
            args.extend([self.tenant_id, clean_id])
            conn.execute(
                f"UPDATE pec_local_acquire_runs SET {', '.join(assignments)} WHERE tenant_id=? AND id=?",
                args,
            )
            self.append_audit(
                conn,
                action="pec.local_acquire.updated" if status == "running" else f"pec.local_acquire.{status}",
                resource_type="pec_local_acquire_run",
                resource_id=clean_id,
                payload={"cursor_index": cursor_index, "total_emails": total_emails, "deltas": deltas or {}, "status": status},
                actor=actor,
            )
        return self.get_local_acquire_run(clean_id)

    def record_local_acquire_item(
        self,
        run_id: str,
        *,
        email_id: str,
        message_id: str = "",
        subject: str = "",
        status: str,
        deadline_status: str = "",
        due_date: str = "",
        deadline_id: str = "",
        agenda_id: str = "",
        detail: dict[str, Any] | None = None,
    ) -> None:
        now = iso_now()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO pec_local_acquire_items
                (id, tenant_id, run_id, email_id, message_id, subject, status, deadline_status,
                 due_date, deadline_id, agenda_id, detail_json, created_at, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(tenant_id, run_id, email_id) DO UPDATE SET
                    message_id=excluded.message_id,
                    subject=excluded.subject,
                    status=excluded.status,
                    deadline_status=excluded.deadline_status,
                    due_date=excluded.due_date,
                    deadline_id=excluded.deadline_id,
                    agenda_id=excluded.agenda_id,
                    detail_json=excluded.detail_json,
                    updated_at=excluded.updated_at
                """,
                (
                    f"plai_{uuid.uuid4().hex[:24]}",
                    self.tenant_id,
                    clean_text(run_id),
                    clean_text(email_id),
                    clean_text(message_id),
                    clean_text(subject, 240),
                    clean_text(status) or "processed",
                    clean_text(deadline_status),
                    clean_text(due_date),
                    clean_text(deadline_id),
                    clean_text(agenda_id),
                    canonical_json(detail or {}),
                    now,
                    now,
                ),
            )

    def local_acquire_presidio_index(self, *, limit: int = 10000) -> dict[str, dict[str, dict[str, Any]]]:
        terminal_statuses = {
            "processed",
            "ingested",
            "duplicate",
            "missing_mime",
            "deadline_created",
            "deadline_already_exists",
            "deadline_expired",
            "deadline_not_ready",
            "already_presided",
        }
        by_email_id: dict[str, dict[str, Any]] = {}
        by_message_id: dict[str, dict[str, Any]] = {}
        with self.connect() as conn:
            rows = conn.execute(
                """
                WITH recent AS MATERIALIZED (
                    SELECT rowid AS item_rowid, updated_at
                    FROM pec_local_acquire_items
                    WHERE tenant_id=?
                    ORDER BY updated_at DESC, rowid DESC
                    LIMIT ?
                )
                SELECT item.*
                FROM recent
                CROSS JOIN pec_local_acquire_items AS item ON item.rowid=recent.item_rowid
                ORDER BY recent.updated_at DESC, recent.item_rowid DESC
                """,
                (self.tenant_id, max(1, int(limit or 10000))),
            ).fetchall()
        for row in rows:
            item = _local_acquire_item_from_row(row)
            status = clean_text(item.get("status"))
            deadline_status = clean_text(item.get("deadline_status"))
            if status not in terminal_statuses and not deadline_status:
                continue
            email_id = clean_text(item.get("email_id"))
            message_id = clean_text(item.get("message_id"))
            if email_id and email_id not in by_email_id:
                by_email_id[email_id] = item
            if message_id and message_id not in by_message_id:
                by_message_id[message_id] = item
        return {"by_email_id": by_email_id, "by_message_id": by_message_id}

    def local_acquire_run_report(self, run_id: str, *, limit: int = 100) -> dict[str, Any]:
        run = self.get_local_acquire_run(run_id)
        if not run:
            return {}
        with self.connect() as conn:
            items = [
                _local_acquire_item_from_row(row)
                for row in conn.execute(
                    """
                    SELECT * FROM pec_local_acquire_items
                    WHERE tenant_id=? AND run_id=?
                    ORDER BY updated_at DESC LIMIT ?
                    """,
                    (self.tenant_id, clean_text(run_id), max(1, int(limit or 100))),
                ).fetchall()
            ]
        payload = dict(run)
        payload["payload"] = _json_loads(payload.pop("payload_json", "{}"))
        payload["items"] = items
        return payload

    def schedule_deadline_from_payload(
        self,
        message_id: str,
        *,
        parsed: dict[str, Any],
        report: dict[str, Any] | None = None,
        message: dict[str, Any] | None = None,
        actor: str = "pec-api",
        due_date: str = "",
        _schedule_all_hearings: bool = True,
        _source_message_id: str = "",
        _reconcile_derived: bool = True,
    ) -> dict[str, Any]:
        result = self._schedule_deadline_from_payload_core(
            message_id,
            parsed=parsed,
            report=report,
            message=message,
            actor=actor,
            due_date=due_date,
            _schedule_all_hearings=_schedule_all_hearings,
            _source_message_id=_source_message_id,
            _reconcile_derived=_reconcile_derived,
        )
        if _source_message_id or not self.agenda_db_path or result.get("skipped") == "provvedimento_altro_ruolo":
            return result
        # Dopo il presidio della nuova data: la comunicazione che cambia udienza o
        # termine entra in agenda nel giorno e all'ora di consegna della PEC.
        try:
            receipt = self.record_pec_schedule_change_receipt(
                message_id,
                parsed=parsed,
                report=report,
                message=message,
                actor=actor,
            )
        except Exception as exc:  # pragma: no cover - il presidio principale resta valido
            receipt = {"ok": False, "message": f"Ricezione in agenda non registrata: {clean_text(exc, 200)}"}
        if isinstance(result, dict) and receipt.get("skipped") not in {"nessun_cambio", "messaggio_non_trovato"}:
            result["change_receipt"] = receipt
        return result

    def _schedule_deadline_from_payload_core(
        self,
        message_id: str,
        *,
        parsed: dict[str, Any],
        report: dict[str, Any] | None = None,
        message: dict[str, Any] | None = None,
        actor: str = "pec-api",
        due_date: str = "",
        _schedule_all_hearings: bool = True,
        _source_message_id: str = "",
        _reconcile_derived: bool = True,
    ) -> dict[str, Any]:
        if not self.scadenziario_db_path:
            return {"ok": False, "message": "Scadenziario non configurato per questa azione."}
        report = dict(report or {})
        message = dict(message or {})
        if not report or not isinstance(report.get("deadline_proposal"), dict):
            report = self._validation_report_from_parsed(parsed)
        if not _source_message_id and report.get("event_type") == "comunicazione_cancelleria":
            with self.connect() as conn:
                record = self.latest_parsed_row(conn, message_id)
                attachments = self.attachment_rows(conn, message_id, record["id"]) if record is not None else ()
            if mismatch := _ruolo_diverso_in_allegato_cancelleria(report, attachments):
                return {
                    "ok": False, "skipped": "provvedimento_altro_ruolo",
                    "message": f"L'allegato indica il R.G. {mismatch[1]}, mentre la comunicazione indica il R.G. {mismatch[0]}.",
                }
        understanding: dict[str, Any] = {}
        if _schedule_all_hearings:
            try:
                understanding = build_legal_event_understanding(
                    parsed,
                    report,
                    dies_a_quo_date=_field_date_value(parsed, "data_consegna", "data_invio"),
                )
            except Exception:
                understanding = {}
            report = _merge_legal_hearing_understanding(report, understanding)
        hearing_proposals = [
            dict(item)
            for item in list(report.get("hearing_proposals") or [])
            if isinstance(item, dict) and clean_text(item.get("due_date") or "", 40)
        ]
        if _schedule_all_hearings and len(hearing_proposals) > 1 and not due_date:
            source_message_id = _source_message_id or message_id
            results: list[dict[str, Any]] = []
            hearing_proposals.sort(
                key=lambda item: (
                    clean_text(item.get("due_date") or "", 20),
                    clean_text(item.get("event_time") or "", 10).replace(".", ":"),
                    clean_text(item.get("source_event_type") or "", 80).casefold(),
                    clean_text(item.get("hearing_identity_source") or "", 240).casefold(),
                )
            )
            occurrences: dict[tuple[str, str, str, str], int] = {}
            desired_markers: set[str] = set()
            for hearing_proposal in hearing_proposals:
                semantic_key = (
                    clean_text(hearing_proposal.get("due_date") or "", 20),
                    clean_text(hearing_proposal.get("event_time") or "", 10).replace(".", ":"),
                    clean_text(hearing_proposal.get("source_event_type") or "", 80).casefold(),
                    clean_text(hearing_proposal.get("hearing_identity_source") or "", 240).casefold(),
                )
                occurrence = occurrences.get(semantic_key, 0)
                occurrences[semantic_key] = occurrence + 1
                identity = _hearing_proposal_discriminator(hearing_proposal, occurrence=occurrence)
                desired_markers.add(f"PEC_AUDIT:{source_message_id}:hearing:{identity}")
            reconciliation = self._reconcile_automatic_pec_deadlines(
                source_message_id=source_message_id,
                desired_markers=desired_markers,
                actor=actor,
                reason="La versione PEC piu' recente ha aggiornato gli eventi udienza riconosciuti.",
            )
            occurrences = {}
            for hearing_proposal in hearing_proposals:
                semantic_key = (
                    clean_text(hearing_proposal.get("due_date") or "", 20),
                    clean_text(hearing_proposal.get("event_time") or "", 10).replace(".", ":"),
                    clean_text(hearing_proposal.get("source_event_type") or "", 80).casefold(),
                    clean_text(hearing_proposal.get("hearing_identity_source") or "", 240).casefold(),
                )
                occurrence = occurrences.get(semantic_key, 0)
                occurrences[semantic_key] = occurrence + 1
                identity = _hearing_proposal_discriminator(hearing_proposal, occurrence=occurrence)
                hearing_message_id = f"{source_message_id}:hearing:{identity}"
                hearing_report = dict(report)
                hearing_report["deadline_proposal"] = hearing_proposal
                hearing_report["hearing_proposals"] = []
                result = self.schedule_deadline_from_payload(
                    hearing_message_id,
                    parsed=parsed,
                    report=hearing_report,
                    message=message,
                    actor=actor,
                    due_date=clean_text(hearing_proposal.get("due_date") or "", 40),
                    _schedule_all_hearings=False,
                    _source_message_id=source_message_id,
                    _reconcile_derived=False,
                )
                result["scheduled_message_id"] = hearing_message_id
                result["source_message_id"] = source_message_id
                results.append(result)
            successful = [item for item in results if item.get("ok")]
            summary = dict(successful[0] if successful else results[0])
            summary.update(
                {
                    "ok": bool(successful),
                    "message": (
                        f"Presidiate {len(successful)} udienze individuate nella PEC."
                        if successful
                        else "Nessuna udienza individuata nella PEC e' stata registrata."
                    ),
                    "hearing_results": results,
                    "hearing_count": len(hearing_proposals),
                    "hearing_scheduled": len(successful),
                    "reconciliation": reconciliation,
                }
            )
            return summary
        proposal = report.get("deadline_proposal") if isinstance(report.get("deadline_proposal"), dict) else {}
        if proposal.get("fonte_non_certa") and not due_date and not _report_has_legal_deadline(proposal):
            # Nessuna voce automatica e nessuna riconciliazione: le date del
            # messaggio sono già proposte in bozza, e le voci create prima di
            # questa regola restano all'avvocato (non si cancellano da sole).
            return {
                "ok": False,
                "fonte_non_certa": True,
                "message": "Il mittente non è un ufficio giudiziario: le date lette restano proposte da confermare.",
                "proposal": proposal,
            }
        if due_date:
            proposal = dict(proposal)
            proposal["force_agenda_without_time"] = True
            report["deadline_proposal"] = proposal
        legal_fields = _legal_deadline_scadenza_fields(proposal)
        target_date = due_date or clean_text(proposal.get("due_date")) or legal_fields["due_date"]
        source_message_id = self._canonical_pec_source_message_id(_source_message_id or message_id)
        marker = f"PEC_AUDIT:{message_id}"
        try:
            reused = self._riusa_scadenza_correlata(marker, message, proposal, message_id, _source_message_id)
        except Exception as exc:
            return {"ok": False, "message": f"Evento riunito da verificare: {exc}", "requires_review": True}
        if reused is not None:
            return reused
        reconciliation = self._reconcile_automatic_pec_deadlines(
            source_message_id=source_message_id,
            desired_markers={marker} if target_date else set(),
            actor=actor,
            reason=(
                "La versione PEC piu' recente non propone una scadenza automatica."
                if not target_date
                else "La versione PEC piu' recente ha aggiornato il presidio automatico."
            ),
        ) if _reconcile_derived else {"checked": 0, "cancelled": 0, "agenda_cancelled": 0, "errors": []}
        if not target_date:
            return {
                "ok": False,
                "message": "Nessuna scadenza automatica calcolabile per questa PEC.",
                "proposal": proposal,
                "reconciliation": reconciliation,
            }
        if self._is_expired_deadline_date(target_date):
            try:
                with self.connect() as conn:
                    self.append_audit(
                        conn,
                        action="pec.deadline.skipped_expired",
                        resource_type="pec_message",
                        resource_id=message_id,
                        payload={"due_date": target_date, "proposal": proposal, "deadline_policy_version": DEADLINE_POLICY_VERSION},
                        actor=actor,
                    )
            except Exception:
                pass
            return {
                "ok": False,
                "message": "Termine già superato: non riportato in scadenziario o agenda.",
                "due_date": target_date,
                "expired": True,
                "proposal": proposal,
            }
        legal_title = legal_fields["title"]
        if legal_title and legal_fields["due_date"][:10] and legal_fields["due_date"][:10] != target_date[:10] and clean_text(proposal.get("title")):
            # La data presidiata è l'udienza o il termine della comunicazione, non il
            # termine legale proposto (es. opposizione ex art. 127-ter entro 5 giorni):
            # il titolo resta quello dell'evento, il termine legale resta nella nota.
            legal_title = ""
        title = clean_text(legal_title or proposal.get("title") or (parsed.get("headers") or {}).get("subject") or "Verifica PEC", 120)
        remote_extra = _remote_hearing_deadline_extra(report, proposal)
        remote_note_lines = _remote_hearing_note_lines(report, proposal)
        profile = report.get("procedural_profile") if isinstance(report.get("procedural_profile"), dict) else {}
        remote_hearing_payload = report.get("remote_hearing") if isinstance(report.get("remote_hearing"), dict) else {}
        deadline_description = clean_text(
            "\n".join(
                part
                for part in (
                    _procedural_operational_message(profile, remote_hearing_payload),
                    clean_text(proposal.get("reason")),
                    *remote_note_lines,
                )
                if part
            ),
            1600,
        ) or "Scadenza generata automaticamente dalla pipeline PEC audit-grade."
        try:
            from pct.scadenziario import TipoTermine

            manager = self._scadenziario_manager()
            existing_items = list(manager.tutte(solo_aperte=False))
            existing = next(
                (
                    item
                    for item in existing_items
                    if marker
                    in {
                        line.strip()
                        for line in str(getattr(item, "note", "") or "").splitlines()
                        if line.strip()
                    }
                ),
                None,
            )
            if existing is None and _source_message_id:
                origin_prefix = f"PEC_AUDIT:{_source_message_id}"
                candidate_time = clean_text(
                    remote_extra.get("hearing_time") or proposal.get("event_time") or "",
                    10,
                ).replace(".", ":")
                candidate_url = clean_text(remote_extra.get("remote_hearing_url") or "", 1200)
                migration_candidates: list[tuple[int, Any]] = []
                for item in existing_items:
                    if str(getattr(item, "data_scadenza", "") or "")[:10] != target_date[:10]:
                        continue
                    note_lines = {
                        line.strip()
                        for line in str(getattr(item, "note", "") or "").splitlines()
                        if line.strip()
                    }
                    if not any(line == origin_prefix or line.startswith(f"{origin_prefix}:hearing:") for line in note_lines):
                        continue
                    stable_markers = {
                        line for line in note_lines if line.startswith(f"{origin_prefix}:hearing:")
                    }
                    item_time = clean_text(
                        getattr(item, "hearing_time", "")
                        or getattr(item, "remote_hearing_time", "")
                        or "",
                        10,
                    ).replace(".", ":")
                    item_url = clean_text(getattr(item, "remote_hearing_url", "") or "", 1200)
                    url_match = bool(candidate_url and item_url and candidate_url == item_url)
                    time_match = bool(candidate_time and item_time and candidate_time == item_time)
                    if stable_markers and marker not in stable_markers and not url_match:
                        continue
                    if candidate_time and item_time and not time_match and not url_match:
                        continue
                    migration_candidates.append((3 if url_match else 2 if time_match else 1, item))
                if migration_candidates:
                    migration_candidates.sort(key=lambda entry: entry[0], reverse=True)
                    existing = migration_candidates[0][1]
            linked_fascicolo_id = str(message.get("linked_fascicolo_id") or "")
            term_modification = None
            if existing is None and linked_fascicolo_id and not due_date:
                term_modification = detect_term_modification(parsed, report)
                if term_modification is not None and term_modification.new_date != target_date[:10]:
                    term_modification = None
                if term_modification is not None:
                    previous = find_deadline_to_modify(
                        existing_items,
                        fascicolo_id=linked_fascicolo_id,
                        modification=term_modification,
                        message_id=message_id,
                    )
                    if previous is not None:
                        return self._apply_pec_term_modification(
                            manager=manager,
                            previous=previous,
                            modification=term_modification,
                            message_id=message_id,
                            source_message_id=_source_message_id or message_id,
                            proposal=proposal,
                            report=report,
                            linked_fascicolo_id=linked_fascicolo_id,
                            actor=actor,
                            reconciliation=reconciliation,
                        )
                    # Termine precedente non individuabile con certezza: si crea il
                    # nuovo termine dichiarandone l'origine, senza titolo generico.
                    rg_match = re.search(r"\b\d{1,7}\s*/\s*\d{4}\b", str(profile.get("numero_rg") or ""))
                    profile_rg = re.sub(r"\s+", "", rg_match.group(0)) if rg_match else ""
                    title = clean_text(
                        " - ".join(
                            part
                            for part in (
                                term_modification.family_label,
                                term_date_label_it(term_modification.new_date),
                                f"RG {profile_rg}" if profile_rg else "",
                                "termine modificato",
                            )
                            if part
                        ),
                        120,
                    )
                    human = f"{TERM_MODIFICATION_HUMAN_PREFIX} {term_modification.human_summary()}"
                    communication = (
                        f"{TERM_MODIFICATION_COMMUNICATION_PREFIX} {term_modification.communication}"
                        if term_modification.communication
                        else ""
                    )
                    proposal = {
                        **proposal,
                        "deadline_kind": "termine",
                        "event_time": term_modification.new_time,
                        "force_agenda_without_time": True,
                        "reason": clean_text(" ".join(part for part in (human, communication) if part), 1200),
                    }
                    report["deadline_proposal"] = proposal
                    remote_note_lines = [
                        term_modification.audit_line(old_date="", message_id=message_id),
                        human,
                        *([communication] if communication else []),
                    ]
                    deadline_description = clean_text(f"{human}\n{deadline_description}", 1600)
            if existing is None and linked_fascicolo_id and term_modification is None:
                equivalent = self._find_equivalent_automatic_deadline(
                    existing_items,
                    fascicolo_id=linked_fascicolo_id,
                    target_date=target_date,
                    title=title,
                    proposal=proposal,
                    report=report,
                    remote_extra=remote_extra,
                )
                if equivalent is not None:
                    existing = equivalent
            identity_line = _deadline_identity_line(
                rg=profile.get("numero_rg") or next(iter(parsed.get("rg_candidates") or []), ""),
                ufficio=profile.get("ufficio") or _deadline_identity_office_sender(parsed),
                profile_code=legal_fields["profile_code"],
                due_date=target_date,
            )
            possible_duplicate = None
            if existing is None and not linked_fascicolo_id and term_modification is None:
                same_deadline, possible_duplicate = _unlinked_deadline_duplicate(
                    existing_items,
                    identity_line=identity_line,
                    title=title,
                    source_message_id=_source_message_id or message_id,
                    marker=marker,
                )
                if same_deadline is not None:
                    return self._record_unlinked_duplicate_deadline(
                        manager=manager,
                        existing=same_deadline,
                        message_id=message_id,
                        source_message_id=_source_message_id or message_id,
                        target_date=target_date,
                        proposal=proposal,
                        reconciliation=reconciliation,
                        actor=actor,
                    )
            if existing is None and linked_fascicolo_id and term_modification is None:
                superseded = find_superseding_modification(
                    existing_items,
                    fascicolo_id=linked_fascicolo_id,
                    target_date=target_date,
                    family=activity_family(title, proposal.get("reason")),
                )
                if superseded:
                    try:
                        with self.connect() as conn:
                            self.append_audit(
                                conn,
                                action="pec.deadline.skipped_modified_term",
                                resource_type="pec_message",
                                resource_id=message_id,
                                payload={"due_date": target_date, "superseded_by": superseded},
                                actor=actor,
                            )
                    except Exception:
                        pass
                    return {
                        "ok": False,
                        "message": (
                            "Termine non ricreato: la cancelleria lo ha modificato dal "
                            f"{term_date_label_it(superseded['old_date'])} al {term_date_label_it(superseded['new_date'])}."
                        ),
                        "due_date": target_date,
                        "superseded_by_modification": superseded,
                        "deadline_id": "",
                        "proposal": proposal,
                        "reconciliation": reconciliation,
                    }
            if existing is not None and linked_fascicolo_id and not due_date and not modification_lines(existing):
                # PEC di modifica già elaborata prima di questa regola: il presidio
                # aveva creato un secondo termine alla nuova data lasciando aperto
                # quello superato. Alla rielaborazione il doppione viene annullato
                # (senza più il marker della PEC) e la modifica si applica al termine
                # originario, che resta l'unico.
                late_modification = detect_term_modification(parsed, report)
                if (
                    late_modification is not None
                    and late_modification.new_date == target_date[:10]
                    and str(getattr(existing, "data_scadenza", "") or "")[:10] == late_modification.new_date
                ):
                    previous = find_deadline_to_modify(
                        existing_items,
                        fascicolo_id=linked_fascicolo_id,
                        modification=late_modification,
                        message_id=message_id,
                    )
                    if previous is not None and str(getattr(previous, "id", "")) != str(getattr(existing, "id", "")):
                        duplicate_id = str(getattr(existing, "id", "") or "")
                        duplicate_note = "\n".join(
                            f"PEC_AUDIT_SOSTITUITO:{message_id}" if line.strip() == marker else line
                            for line in str(getattr(existing, "note", "") or "").splitlines()
                        )
                        try:
                            manager.aggiorna(
                                duplicate_id,
                                stato="ANNULLATO",
                                completata_il=datetime.now(ROME_TZ).isoformat(timespec="seconds"),
                                id_appuntamento="",
                                note="\n".join(
                                    part
                                    for part in (
                                        duplicate_note.rstrip(),
                                        "Doppione annullato: la modifica comunicata dalla cancelleria è stata applicata "
                                        f"al termine già presidiato «{clean_text(getattr(previous, 'titolo', ''), 120)}».",
                                    )
                                    if part
                                ),
                            )
                            self._push_local_calendar_item("scadenza", duplicate_id)
                        except Exception:
                            pass
                        applied = self._apply_pec_term_modification(
                            manager=manager,
                            previous=previous,
                            modification=late_modification,
                            message_id=message_id,
                            source_message_id=_source_message_id or message_id,
                            proposal=proposal,
                            report=report,
                            linked_fascicolo_id=linked_fascicolo_id,
                            actor=actor,
                            reconciliation=reconciliation,
                        )
                        applied["duplicate_cancelled"] = duplicate_id
                        return applied
            if existing is not None:
                later_reschedules = [
                    row
                    for row in reschedule_markers(getattr(existing, "note", ""))
                    if row["message_id"] not in {message_id, _source_message_id}
                ]
                if later_reschedules:
                    return {
                        "ok": True,
                        "message": (
                            "Udienza già rinviata da una comunicazione di cancelleria successiva "
                            f"al {term_date_label_it(later_reschedules[-1]['new_date'])}."
                        ),
                        "deadline_id": getattr(existing, "id", ""),
                        "due_date": getattr(existing, "data_scadenza", target_date),
                        "agenda": {
                            "ok": True,
                            "agenda_id": clean_text(getattr(existing, "id_appuntamento", "") or "", 120),
                            "agenda_outcome": "skipped_rescheduled",
                        },
                        "calendar_sync": {"ok": True, "skipped": True},
                        "already_exists": True,
                        "rescheduled_later": True,
                        "proposal": proposal,
                        "reconciliation": reconciliation,
                        "scheduled_message_id": message_id,
                        "source_message_id": _source_message_id or message_id,
                    }
                existing_modifications = modification_lines(existing)
                if existing_modifications and existing_modifications[-1]["message_id"] != message_id:
                    return {
                        "ok": True,
                        "message": (
                            "Termine già modificato da una comunicazione di cancelleria successiva: "
                            f"resta al {term_date_label_it(str(getattr(existing, 'data_scadenza', '') or ''))}."
                        ),
                        "deadline_id": getattr(existing, "id", ""),
                        "due_date": getattr(existing, "data_scadenza", target_date),
                        "agenda": {
                            "ok": True,
                            "agenda_id": clean_text(getattr(existing, "id_appuntamento", "") or "", 120),
                            "agenda_outcome": "skipped_term_modified",
                        },
                        "calendar_sync": {"ok": True, "skipped": True},
                        "already_exists": True,
                        "term_modified_later": True,
                        "proposal": proposal,
                        "reconciliation": reconciliation,
                        "scheduled_message_id": message_id,
                        "source_message_id": _source_message_id or message_id,
                    }
                if existing_modifications:
                    rerun_modification = detect_term_modification(parsed, report)
                    human_lines = [
                        line.strip()
                        for line in str(getattr(existing, "note", "") or "").splitlines()
                        if line.strip().startswith(TERM_MODIFICATION_HUMAN_PREFIX)
                    ]
                    proposal = {
                        **proposal,
                        "deadline_kind": "termine",
                        "event_time": rerun_modification.new_time if rerun_modification else "",
                        "force_agenda_without_time": True,
                        "reason": human_lines[-1] if human_lines else clean_text(proposal.get("reason")),
                    }
                updates = {
                    **_deadline_updates_for_existing(existing, proposal, title=title, actor=actor),
                    **_remote_hearing_updates_for_existing(existing, remote_extra, remote_note_lines),
                }
                if existing_modifications:
                    # Il termine spostato conserva attività, tipo e titolo originari:
                    # la comunicazione di modifica non è un'udienza da remoto.
                    updates = {
                        key: value
                        for key, value in updates.items()
                        if key not in {"titolo", "tipo", "note"}
                        and not key.startswith(("hearing_", "remote_hearing_"))
                    }
                if "PEC_AUDIT:" in str(getattr(existing, "note", "") or ""):
                    authoritative_updates = {
                        "titolo": str(getattr(existing, "titolo", "") or title) if existing_modifications else title,
                        "data_scadenza": target_date[:10],
                        "operational_due_at": (
                            f"{target_date[:10]}T{rerun_modification.new_time}"
                            if existing_modifications and rerun_modification and rerun_modification.new_time else target_date
                        ),
                        "perentorio": bool(legal_fields["perentorio"]),
                        "deadline_profile_code": legal_fields["profile_code"],
                        **legal_fields["extra"],
                    }
                    current_status = getattr(getattr(existing, "stato", None), "value", getattr(existing, "stato", ""))
                    if str(current_status) == "ANNULLATO" and "UDIENZA_SUPERATA:" not in str(getattr(existing, "note", "") or ""):
                        # Un'udienza chiusa perché superata da un provvedimento successivo
                        # (pct.udienze_superate) non si riapre rileggendo la fonte precedente.
                        authoritative_updates["stato"] = "APERTO"
                        authoritative_updates["completata_il"] = ""
                    for field, value in authoritative_updates.items():
                        if getattr(existing, field, None) != value:
                            updates[field] = value
                # Titolo cambiato dall'avvocato (pct.scadenze_titolo_avvocato): la manutenzione
                # PEC riallinea date e profilo, mai il titolo, e conserva la traccia della scelta.
                updates = conserva_scelta_titolo(updates, existing)
                current_note = str(updates.get("note") or getattr(existing, "note", "") or "")
                current_note_lines = {line.strip() for line in current_note.splitlines() if line.strip()}
                if marker not in current_note_lines:
                    updates["note"] = "\n".join(part for part in (current_note.strip(), marker) if part)
                if updates:
                    try:
                        existing = manager.aggiorna(str(getattr(existing, "id", "")), **updates)
                    except Exception:
                        pass
                agenda = self._sync_pec_deadline_to_agenda(
                    message_id=message_id,
                    source_message_id=_source_message_id or message_id,
                    title=str(getattr(existing, "titolo", "") or title),
                    target_date=str(getattr(existing, "operational_due_at", "") or getattr(existing, "data_scadenza", "") or target_date),
                    proposal=proposal,
                    report=report,
                    linked_fascicolo_id=str(message.get("linked_fascicolo_id") or getattr(existing, "id_fascicolo", "") or ""),
                    deadline_id=str(getattr(existing, "id", "") or ""),
                    actor=actor,
                )
                agenda_id = str(agenda.get("agenda_id") or "")
                if agenda_id and agenda_id != str(getattr(existing, "id_appuntamento", "") or ""):
                    try:
                        existing = manager.aggiorna(
                            str(getattr(existing, "id", "")),
                            id_appuntamento=agenda_id,
                        )
                    except Exception:
                        pass
                calendar_sync = self._push_local_calendar_item("scadenza", str(getattr(existing, "id", "") or ""))
                if agenda_id:
                    agenda_calendar_sync = self._push_local_calendar_item("agenda", agenda_id)
                    calendar_sync = {
                        "ok": bool(calendar_sync.get("ok", True)) and bool(agenda_calendar_sync.get("ok", True)),
                        "deadline": calendar_sync,
                        "agenda": agenda_calendar_sync,
                    }
                # Rilettura: la voce corretta (es. udienza diventata termine per note) supera le altre.
                superseded = self._close_superseded_hearings(
                    new_deadline=existing,
                    proposal=proposal,
                    report=report,
                    title=str(getattr(existing, "titolo", "") or title),
                    fascicolo_id=str(message.get("linked_fascicolo_id") or getattr(existing, "id_fascicolo", "") or ""),
                    origin=_source_message_id or message_id,
                    actor=actor,
                )
                return {
                    "ok": True,
                    "message": "Scadenza automatica già presente nello scadenziario.",
                    "deadline_id": getattr(existing, "id", ""),
                    "due_date": getattr(existing, "data_scadenza", target_date),
                    "agenda": agenda,
                    "calendar_sync": calendar_sync,
                    "already_exists": True,
                    "superseded_hearings": superseded,
                    "proposal": proposal,
                    "remote_hearing": _remote_hearing_extra_from_persisted_item(existing, remote_extra),
                    "reconciliation": reconciliation,
                    "scheduled_message_id": message_id,
                    "source_message_id": _source_message_id or message_id,
                }
            scadenza = manager.nuova(
                titolo=title,
                tipo=TipoTermine(_pec_deadline_tipo(proposal, remote_extra, title)),
                data_scadenza=target_date,
                id_fascicolo=str(message.get("linked_fascicolo_id") or ""),
                descrizione=deadline_description,
                note="\n".join(
                    part
                    for part in (
                        marker,
                        f"Tipo evento: {proposal.get('source_event_type') or report.get('event_type') or '-'}",
                        f"Decorrenza letta: {proposal.get('source_event_at') or '-'}",
                        *remote_note_lines,
                        legal_fields["note_line"],
                        identity_line,
                        (
                            f"{PEC_DEADLINE_POSSIBLE_DUPLICATE_PREFIX}:{getattr(possible_duplicate, 'id', '')} "
                            "Possibile doppione di una scadenza gia' generata da un'altra PEC: verificare e annullare "
                            "manualmente quella superflua."
                        )
                        if possible_duplicate is not None
                        else "",
                    )
                    if part
                ),
                id_utente_responsabile=_deadline_responsible_actor(actor),
                perentorio=bool(legal_fields["perentorio"]),
                source_event_type=str(legal_fields["source_event_type"] or proposal.get("source_event_type") or report.get("event_type") or ""),
                source_event_at=str(legal_fields["source_event_at"] or proposal.get("source_event_at") or ""),
                operational_due_at=(
                    f"{target_date[:10]}T{term_modification.new_time}"
                    if term_modification and term_modification.new_time else target_date
                ),
                deadline_profile_code=legal_fields["profile_code"],
                **_source_evidence_fields(proposal, message_id=_source_message_id or message_id),
                **remote_extra,
                **legal_fields["extra"],
            )
        except Exception as exc:
            return {"ok": False, "message": f"Scadenza non creata: {exc}"}
        agenda = self._sync_pec_deadline_to_agenda(
            message_id=message_id,
            source_message_id=_source_message_id or message_id,
            title=title,
            target_date=target_date,
            proposal=proposal,
            report=report,
            linked_fascicolo_id=str(message.get("linked_fascicolo_id") or ""),
            deadline_id=str(getattr(scadenza, "id", "") or ""),
            actor=actor,
        )
        agenda_id = str(agenda.get("agenda_id") or "")
        if agenda_id:
            try:
                manager.aggiorna(str(getattr(scadenza, "id", "")), id_appuntamento=agenda_id)
                scadenza.id_appuntamento = agenda_id
            except Exception:
                pass
        calendar_sync = self._push_local_calendar_item("scadenza", str(getattr(scadenza, "id", "") or ""))
        if agenda_id:
            agenda_calendar_sync = self._push_local_calendar_item("agenda", agenda_id)
            calendar_sync = {
                "ok": bool(calendar_sync.get("ok", True)) and bool(agenda_calendar_sync.get("ok", True)),
                "deadline": calendar_sync,
                "agenda": agenda_calendar_sync,
            }
        superseded = self._close_superseded_hearings(
            new_deadline=scadenza,
            proposal=proposal,
            report=report,
            title=title,
            fascicolo_id=str(message.get("linked_fascicolo_id") or ""),
            origin=_source_message_id or message_id,
            actor=actor,
        )
        try:
            with self.connect() as conn:
                self.append_audit(
                    conn,
                    action="pec.deadline.scheduled",
                    resource_type="pec_message",
                    resource_id=message_id,
                    payload={
                        "deadline_id": getattr(scadenza, "id", ""),
                        "due_date": target_date,
                        "proposal": proposal,
                        "agenda": agenda,
                        "calendar_sync": calendar_sync,
                        "superseded_hearings": superseded,
                        "deadline_policy_version": DEADLINE_POLICY_VERSION,
                    },
                    actor=actor,
                )
        except Exception:
            pass
        return {
            "ok": True,
            "message": "Scadenza automatica creata nello scadenziario.",
            "deadline_id": getattr(scadenza, "id", ""),
            "due_date": target_date,
            "agenda": agenda,
            "calendar_sync": calendar_sync,
            "proposal": proposal,
            "remote_hearing": _remote_hearing_extra_from_persisted_item(scadenza, remote_extra),
            "reconciliation": reconciliation,
            "superseded_hearings": superseded,
            "scheduled_message_id": message_id,
            "source_message_id": _source_message_id or message_id,
        }

    def _close_superseded_hearings(
        self,
        *,
        new_deadline: Any,
        proposal: dict[str, Any],
        report: dict[str, Any],
        title: str,
        fascicolo_id: str,
        origin: str,
        actor: str,
    ) -> dict[str, Any]:
        """Chiude con traccia le udienze automatiche superate dalla nuova voce (``pct.udienze_superate``).

        Anticipazione, rinvio o revoca letti nel provvedimento, oppure note in sostituzione dell'udienza
        (art. 127-ter c.p.c.). Solo voci automatiche dello stesso fascicolo; l'impegno d'agenda collegato
        passa a «rinviato» salvo che l'udienza resti come data delle note. Mai bloccante, mai silenzioso.

        Chiude da sola solo se il cambio è scritto dalla cancelleria nell'evento certificato (Comunicazione.xml:
        oggetto e descrizione dell'evento) di una PEC da un ufficio giudiziario. Da un mittente non certificato,
        o se il cambio si legge solo nel titolo o nel testo libero (documenti del fascicolo, corpo del
        messaggio), le voci che sarebbero superate restano aperte e si propongono all'avvocato
        (``candidate_ids`` e riga ``UDIENZA_DA_VERIFICARE`` nella nuova voce): un testo che chiunque può
        scrivere non annulla udienze (stessa regola di ``build_deadline_proposal``).
        """
        from pct.udienze_superate import ETICHETTE as ETICHETTE_CAMBIO
        from pct.udienze_superate import NOTE_127_TER, cambio_da_testo, riga_traccia, udienze_superate

        result: dict[str, Any] = {"closed_deadline_ids": [], "rescheduled_agenda_ids": [], "candidate_ids": [], "reason": ""}
        if not fascicolo_id or not self.scadenziario_db_path:
            return result
        new_id = clean_text(getattr(new_deadline, "id", "") or "", 120)
        tipo = str(getattr(getattr(new_deadline, "tipo", ""), "value", getattr(new_deadline, "tipo", "")) or "").upper()
        profile = report.get("procedural_profile") if isinstance(report.get("procedural_profile"), dict) else {}
        candidate = proposal.get("detected_procedural_date") if isinstance(proposal.get("detected_procedural_date"), dict) else {}
        # Mittente certificato: un ufficio giudiziario (pct.pec_profilo_ufficio, chiave «fonte_certa» del profilo).
        mittente_non_certo = bool(proposal.get("fonte_non_certa")) or ("fonte_certa" in profile and not profile.get("fonte_certa"))
        evento_certificato = cambio_da_testo(profile.get("oggetto_evento"), profile.get("descrizione_evento"))
        if proposal.get("note_127_ter"):
            cambio = NOTE_127_TER
            certo = evento_note_127_ter(profile)
            new_day = _date_from_iso_or_it(str(proposal.get("udienza_sostituita") or proposal.get("due_date") or ""))
        elif tipo == "UDIENZA":
            cambio = evento_certificato or cambio_da_testo(title, candidate.get("context"))
            certo = bool(evento_certificato)
            new_day = _date_from_iso_or_it(str(getattr(new_deadline, "data_scadenza", "") or ""))
        else:
            return result
        if not cambio or new_day is None:
            return result
        try:
            from pct.scadenziario import StatoTermine

            manager = self._scadenziario_manager()
            esito = udienze_superate(
                manager.tutte(solo_aperte=False), fascicolo_id=fascicolo_id, nuova_data=new_day, cambio=cambio,
                oggi=datetime.now(ROME_TZ).date(), escludi={new_id},
            )
            result["reason"] = esito.motivo
            if mittente_non_certo or not certo:
                # Proposta, non chiusura: le voci restano aperte e la nuova voce dice quali verificare.
                result["candidate_ids"] = [str(getattr(voce, "id", "") or "") for voce in esito.voci]
                result["reason"] = (
                    "Mittente non certificato: le udienze superate vanno confermate dall'avvocato."
                    if mittente_non_certo
                    else "Cambio d'udienza letto solo nel titolo o nel testo libero: le udienze superate vanno confermate dall'avvocato."
                ) + (f" ({esito.motivo})" if esito.motivo else "")
                if result["candidate_ids"] and new_id:
                    riga = (
                        f"UDIENZA_DA_VERIFICARE:{origin} Possibile udienza superata ({ETICHETTE_CAMBIO.get(cambio, cambio)}): "
                        f"voci {', '.join(result['candidate_ids'])}. {result['reason']}"
                    )
                    nota = str(getattr(new_deadline, "note", "") or "")
                    if riga not in nota:
                        manager.aggiorna(new_id, note="\n".join(part for part in (nota.rstrip(), riga) if part))
                return result
            line = riga_traccia(origine=origin, cambio=cambio, nuova_data=new_day, nuova_voce=new_id)
            agenda = self._agenda_manager() if self.agenda_db_path and cambio != NOTE_127_TER else None
            for voce in esito.voci:
                voce_id = str(getattr(voce, "id", "") or "")
                manager.aggiorna(
                    voce_id,
                    stato=StatoTermine.ANNULLATO,
                    completata_il=datetime.now(ROME_TZ).isoformat(timespec="seconds"),
                    note="\n".join(part for part in (str(getattr(voce, "note", "") or "").rstrip(), line) if part),
                )
                result["closed_deadline_ids"].append(voce_id)
                appointment_id = clean_text(getattr(voce, "id_appuntamento", "") or "", 120)
                linked_to_new = appointment_id and appointment_id == clean_text(getattr(new_deadline, "id_appuntamento", "") or "", 120)
                if agenda is None or not appointment_id or linked_to_new:
                    continue
                from pct.agenda import StatoAppuntamento

                appointment = agenda.get(appointment_id)
                stato = str(getattr(getattr(appointment, "stato", ""), "value", getattr(appointment, "stato", "")) or "")
                if appointment is None or stato not in {"PROGRAMMATO", "CONFERMATO"}:
                    continue
                agenda.modifica(
                    appointment_id,
                    stato=StatoAppuntamento.RINVIATO,
                    note="\n".join(part for part in (str(getattr(appointment, "note", "") or "").rstrip(), line) if part),
                )
                result["rescheduled_agenda_ids"].append(appointment_id)
                self._push_local_calendar_item("agenda", appointment_id)
        except Exception as exc:  # la nuova voce resta valida: la chiusura mancata si registra e si mostra
            logging.getLogger(__name__).warning("Udienze superate non chiuse per il fascicolo %s: %s", fascicolo_id, exc)
            result["error"] = clean_text(f"Udienze superate non chiuse: {exc}", 240)
        return result

    def _schedule_deadline_legacy(self, message_id: str, *, actor: str = "pec-api", due_date: str = "") -> dict[str, Any]:
        if not self.scadenziario_db_path:
            return {"ok": False, "message": "Scadenziario non configurato per questa azione."}
        detail = self.get_message_detail(message_id)
        message = detail.get("message") or {}
        parsed = detail.get("parsed") or {}
        report = detail.get("validation_report") if isinstance(detail.get("validation_report"), dict) else {}
        proposal = report.get("deadline_proposal") if isinstance(report.get("deadline_proposal"), dict) else {}
        legal_fields = _legal_deadline_scadenza_fields(proposal)
        target_date = due_date or clean_text(proposal.get("due_date")) or legal_fields["due_date"]
        if due_date:
            proposal = dict(proposal)
            proposal["force_agenda_without_time"] = True
        if not target_date:
            return {"ok": False, "message": "Nessuna scadenza automatica calcolabile per questa PEC.", "proposal": proposal}
        if self._is_expired_deadline_date(target_date):
            with self.connect() as conn:
                self.append_audit(
                    conn,
                    action="pec.deadline.skipped_expired",
                    resource_type="pec_message",
                    resource_id=message_id,
                    payload={"due_date": target_date, "proposal": proposal, "deadline_policy_version": DEADLINE_POLICY_VERSION},
                    actor=actor,
                )
            return {
                "ok": False,
                "message": "Termine già superato: non riportato in scadenziario o agenda.",
                "due_date": target_date,
                "expired": True,
                "proposal": proposal,
            }
        title = clean_text(legal_fields["title"] or proposal.get("title") or (parsed.get("headers") or {}).get("subject") or "Verifica PEC", 120)
        marker = f"PEC_AUDIT:{message_id}"
        remote_extra = _remote_hearing_deadline_extra(report, proposal)
        remote_note_lines = _remote_hearing_note_lines(report, proposal)
        profile = report.get("procedural_profile") if isinstance(report.get("procedural_profile"), dict) else {}
        remote_hearing_payload = report.get("remote_hearing") if isinstance(report.get("remote_hearing"), dict) else {}
        deadline_description = clean_text(
            "\n".join(
                part
                for part in (
                    _procedural_operational_message(profile, remote_hearing_payload),
                    clean_text(proposal.get("reason")),
                    *remote_note_lines,
                )
                if part
            ),
            1600,
        ) or "Scadenza generata automaticamente dalla pipeline PEC audit-grade."
        try:
            from pct.scadenziario import TipoTermine

            manager = self._scadenziario_manager()
            for existing in manager.tutte(solo_aperte=False):
                if marker in str(getattr(existing, "note", "") or ""):
                    updates = {
                        **_deadline_updates_for_existing(existing, proposal, title=title, actor=actor),
                        **_remote_hearing_updates_for_existing(existing, remote_extra, remote_note_lines),
                    }
                    if updates:
                        try:
                            existing = manager.aggiorna(str(getattr(existing, "id", "")), **updates)
                        except Exception:
                            pass
                    agenda = self._sync_pec_deadline_to_agenda(
                        message_id=message_id,
                        title=str(getattr(existing, "titolo", "") or title),
                        target_date=str(getattr(existing, "operational_due_at", "") or getattr(existing, "data_scadenza", "") or target_date),
                        proposal=proposal,
                        report=report,
                        linked_fascicolo_id=str(message.get("linked_fascicolo_id") or getattr(existing, "id_fascicolo", "") or ""),
                        deadline_id=str(getattr(existing, "id", "") or ""),
                        actor=actor,
                    )
                    agenda_id = str(agenda.get("agenda_id") or "")
                    if agenda_id and not str(getattr(existing, "id_appuntamento", "") or ""):
                        try:
                            manager.aggiorna(str(getattr(existing, "id", "")), id_appuntamento=agenda_id)
                        except Exception:
                            pass
                    calendar_sync = self._push_local_calendar_item("scadenza", str(getattr(existing, "id", "") or ""))
                    if agenda_id:
                        agenda_calendar_sync = self._push_local_calendar_item("agenda", agenda_id)
                        calendar_sync = {
                            "ok": bool(calendar_sync.get("ok", True)) and bool(agenda_calendar_sync.get("ok", True)),
                            "deadline": calendar_sync,
                            "agenda": agenda_calendar_sync,
                        }
                    return {
                        "ok": True,
                        "message": "Scadenza automatica già presente nello scadenziario.",
                        "deadline_id": getattr(existing, "id", ""),
                        "due_date": getattr(existing, "data_scadenza", target_date),
                        "agenda": agenda,
                        "calendar_sync": calendar_sync,
                        "already_exists": True,
                        "proposal": proposal,
                        "remote_hearing": remote_extra,
                    }
            scadenza = manager.nuova(
                titolo=title,
                tipo=TipoTermine(_pec_deadline_tipo(proposal, remote_extra, title)),
                data_scadenza=target_date,
                id_fascicolo=str(message.get("linked_fascicolo_id") or ""),
                descrizione=deadline_description,
                note="\n".join(
                    part
                    for part in (
                        marker,
                        f"Tipo evento: {proposal.get('source_event_type') or report.get('event_type') or '-'}",
                        f"Decorrenza letta: {proposal.get('source_event_at') or '-'}",
                        *remote_note_lines,
                        legal_fields["note_line"],
                    )
                    if part
                ),
                id_utente_responsabile=_deadline_responsible_actor(actor),
                perentorio=bool(legal_fields["perentorio"]),
                source_event_type=str(legal_fields["source_event_type"] or proposal.get("source_event_type") or report.get("event_type") or ""),
                source_event_at=str(legal_fields["source_event_at"] or proposal.get("source_event_at") or ""),
                operational_due_at=target_date,
                deadline_profile_code=legal_fields["profile_code"],
                **_source_evidence_fields(proposal, message_id=message_id),
                **remote_extra,
                **legal_fields["extra"],
            )
        except Exception as exc:
            return {"ok": False, "message": f"Scadenza non creata: {exc}"}
        agenda = self._sync_pec_deadline_to_agenda(
            message_id=message_id,
            title=title,
            target_date=target_date,
            proposal=proposal,
            report=report,
            linked_fascicolo_id=str(message.get("linked_fascicolo_id") or ""),
            deadline_id=str(getattr(scadenza, "id", "") or ""),
            actor=actor,
        )
        agenda_id = str(agenda.get("agenda_id") or "")
        if agenda_id:
            try:
                manager.aggiorna(str(getattr(scadenza, "id", "")), id_appuntamento=agenda_id)
                scadenza.id_appuntamento = agenda_id
            except Exception:
                pass
        calendar_sync = self._push_local_calendar_item("scadenza", str(getattr(scadenza, "id", "") or ""))
        if agenda_id:
            agenda_calendar_sync = self._push_local_calendar_item("agenda", agenda_id)
            calendar_sync = {
                "ok": bool(calendar_sync.get("ok", True)) and bool(agenda_calendar_sync.get("ok", True)),
                "deadline": calendar_sync,
                "agenda": agenda_calendar_sync,
            }
        with self.connect() as conn:
            self.append_audit(
                conn,
                action="pec.deadline.scheduled",
                resource_type="pec_message",
                resource_id=message_id,
                payload={
                    "deadline_id": getattr(scadenza, "id", ""),
                    "due_date": target_date,
                    "proposal": proposal,
                    "agenda": agenda,
                    "calendar_sync": calendar_sync,
                    "deadline_policy_version": DEADLINE_POLICY_VERSION,
                },
                actor=actor,
            )
        return {
            "ok": True,
            "message": "Scadenza automatica creata nello scadenziario.",
            "deadline_id": getattr(scadenza, "id", ""),
            "due_date": target_date,
            "agenda": agenda,
            "calendar_sync": calendar_sync,
            "proposal": proposal,
            "remote_hearing": remote_extra,
        }

    def schedule_deadline(self, message_id: str, *, actor: str = "pec-api", due_date: str = "") -> dict[str, Any]:
        """Schedula sempre attraverso il percorso unico, inclusi tutti gli eventi UDIENZA."""

        detail = self.get_message_detail(message_id)
        return self.schedule_deadline_from_payload(
            message_id,
            parsed=detail.get("parsed") or {},
            report=detail.get("validation_report")
            if isinstance(detail.get("validation_report"), dict)
            else {},
            message=detail.get("message") if isinstance(detail.get("message"), dict) else {},
            actor=actor,
            due_date=due_date,
        )

    def create_draft_date_proposals(self, message_id: str, *, actor: str = "pec-api") -> dict[str, Any]:
        """Crea proposte in BOZZA per le date future lette ma non promosse dalla matrice.

        Fail-closed: la bozza non tocca agenda, notifiche o calendari e resta
        fuori dai conteggi operativi finche' l'avvocato non la conferma dalla
        coda del scadenziario. Idempotente per (messaggio, data) tramite
        marcatore nelle note, anche dopo conferma o scarto.
        """

        from pct.scadenziario import StatoTermine, TipoTermine

        if not self.scadenziario_db_path:
            return {"ok": False, "created": 0, "message": "Scadenziario non configurato."}
        detail = self.get_message_detail(message_id)
        parsed = detail.get("parsed") or {}
        report = detail.get("validation_report") if isinstance(detail.get("validation_report"), dict) else {}
        message = detail.get("message") if isinstance(detail.get("message"), dict) else {}
        proposal = report.get("deadline_proposal") if isinstance(report.get("deadline_proposal"), dict) else {}
        exclude_dates = {
            str(proposal.get("due_date") or "")[:10],
            *(
                str(item.get("due_date") or "")[:10]
                for item in list(report.get("hearing_proposals") or [])
                if isinstance(item, dict)
            ),
        }
        exclude_dates.discard("")
        candidates = select_draft_candidates(
            list(parsed.get("procedural_dates") or []),
            today=datetime.now(ROME_TZ).date(),
            classify=_procedural_date_kind,
            exclude_dates=exclude_dates,
        )
        if not candidates:
            return {"ok": True, "created": 0, "message": "Nessuna data da proporre in bozza."}
        manager = self._scadenziario_manager()
        existing_notes = " \n ".join(
            str(getattr(item, "note", "") or "")
            for item in manager.tutte(solo_aperte=False)
        )
        subject = clean_text(((parsed.get("headers") or {}).get("subject") or "PEC"), 90)
        event_type = str(proposal.get("source_event_type") or report.get("event_type") or "")
        source_event_at = str(proposal.get("source_event_at") or _field_date_value(parsed, "data_consegna", "data_invio") or "")
        fascicolo_id = str(message.get("linked_fascicolo_id") or "")
        created: list[dict[str, str]] = []
        for candidate in candidates:
            due_date = str(candidate.get("date") or "")
            if bozza_marker(message_id, due_date) in existing_notes:
                continue
            fields = bozza_scadenza_fields(
                candidate,
                subject=subject,
                event_type=event_type,
                message_id=message_id,
                source_event_at=source_event_at,
                fascicolo_id=fascicolo_id,
            )
            try:
                scadenza = manager.nuova(
                    titolo=fields.pop("titolo"),
                    tipo=TipoTermine.ADEMPIMENTO,
                    data_scadenza=fields.pop("data_scadenza"),
                    id_fascicolo=fields.pop("id_fascicolo"),
                    descrizione=fields.pop("descrizione"),
                    note=fields.pop("note"),
                    id_utente_responsabile=_deadline_responsible_actor(actor),
                    stato=StatoTermine.BOZZA,
                    **fields,
                )
            except Exception:
                continue
            created.append({"deadline_id": str(getattr(scadenza, "id", "")), "due_date": due_date})
        if created:
            with self.connect() as conn:
                self.append_audit(
                    conn,
                    action="pec.deadline.draft_proposed",
                    resource_type="pec_message",
                    resource_id=message_id,
                    payload={"proposte": created},
                    actor=actor,
                )
        return {
            "ok": True,
            "created": len(created),
            "proposals": created,
            "message": (
                f"{len(created)} proposte di scadenza in bozza da confermare."
                if created
                else "Proposte gia' registrate per questo messaggio."
            ),
        }


def synthetic_pec_messages() -> list[tuple[str, bytes]]:
    """Dataset sintetico pubblico: nessun dato privato o reale di studio."""

    def build(
        index: int,
        subject: str,
        sender: str,
        body: str,
        attachments: list[tuple[str, str, bytes]],
        *,
        date_header: str = "Wed, 20 May 2026 09:00:00 +0200",
    ) -> bytes:
        msg = EmailMessage()
        msg["From"] = sender
        msg["To"] = "studio@example.test"
        msg["Subject"] = subject
        msg["Date"] = date_header
        msg["Message-ID"] = f"<synthetic-pec-{index}@iusentra.test>"
        msg.set_content(body)
        for filename, content_type, data in attachments:
            maintype, subtype = content_type.split("/", 1) if "/" in content_type else ("application", "octet-stream")
            msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=filename)
        return msg.as_bytes(policy=policy.SMTP)

    daticert = b"""<?xml version="1.0" encoding="UTF-8"?>
<postacert><tipo>avvenuta_consegna</tipo><data>2026-05-20T09:03:00+02:00</data></postacert>"""
    nested = EmailMessage()
    nested["From"] = "cancelleria@example.test"
    nested["To"] = "studio@example.test"
    nested["Subject"] = "Comunicazione annidata RG 882/2026"
    nested["Message-ID"] = "<nested-pec@iusentra.test>"
    nested.set_content("Comunicazione contenuta in EML annidata.")
    return [
        (
            "deposito_completo",
            build(
                1,
                "Deposito telematico RG 1234/2026 - avvenuta consegna",
                "Cancelleria PEC <cancelleria@pec.example.test>",
                "Ricevuta di avvenuta consegna per deposito RG 1234/2026 presso Tribunale di Milano.",
                [
                    ("atto_ricorso.pdf", "application/pdf", b"%PDF-1.4\nAtto ricorso RG 1234/2026\n%%EOF"),
                    ("procura_liti.pdf", "application/pdf", b"%PDF-1.4\nProcura alle liti\n%%EOF"),
                    ("daticert.xml", "application/xml", daticert),
                ],
            ),
        ),
        (
            "firma_invalida",
            build(
                2,
                "Deposito RG 4321/2026 - accettazione con firma da verificare",
                "PST <pst@pec.example.test>",
                "Ricevuta di accettazione deposito RG 4321/2026.",
                [
                    ("atto_memoria.pdf.p7m", "application/pkcs7-mime", b"IUSENTRA_INVALID_SIGNATURE"),
                    ("daticert.xml", "application/xml", daticert.replace(b"avvenuta_consegna", b"accettazione")),
                ],
            ),
        ),
        (
            "allegati_mancanti",
            build(
                3,
                "Deposito telematico RG 765/2026 - ricevuta",
                "Cancelleria <cancelleria@pec.example.test>",
                "Deposito telematico RG 765/2026 senza procura allegata.",
                [("atto_principale.pdf", "application/pdf", b"%PDF-1.4\nAtto principale\n%%EOF")],
            ),
        ),
        (
            "eml_annidata",
            build(
                4,
                "Comunicazione cancelleria RG 882/2026 con messaggio allegato",
                "Cancelleria <cancelleria@pec.example.test>",
                "Comunicazione di cancelleria con EML annidata per RG 882/2026.",
                [("messaggio_originale.eml", "message/rfc822", nested.as_bytes(policy=policy.SMTP))],
            ),
        ),
        (
            "mittente_ambiguo",
            build(
                5,
                "GIUDICE DI PACE - Notificazione ai sensi del D.L. 179/2012",
                "Ufficio notifiche <info@example.test>",
                "Notificazione telematica da presidiare. Il testo richiama il Giudice di Pace e il D.L. 179/2012 ma non espone RG chiaro.",
                [("daticert.xml", "application/xml", daticert)],
            ),
        ),
    ]


def ingest_synthetic_dataset(repository: PecAuditRepository, *, run_workers: bool = True) -> dict[str, Any]:
    results = []
    for label, raw in synthetic_pec_messages():
        result = repository.ingest_mime(raw, account_email="studio@example.test", folder="INBOX", imap_uid=label, actor="pec-demo")
        result["label"] = label
        results.append(result)
    worker_report = repository.run_pending_jobs(limit=200, actor="pec-demo") if run_workers else {"processed": 0, "failed": 0}
    digest = repository.build_daily_digest(digest_date="2026-05-20", actor="pec-demo")
    return {"ingested": results, "workers": worker_report, "digest": digest}
