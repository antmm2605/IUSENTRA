from __future__ import annotations

from tests.mailbox_test_support import sql_mailbox

import json
import sqlite3
import zipfile
from datetime import date, timedelta
from io import BytesIO
import os
import time
from email import policy
from email.message import EmailMessage
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

import pytest
from flask import Flask, g

from lex.operational_knowledge.permission_guard import resolve_query_context
from lex.operational_knowledge.tools import OperationalKnowledgeTools
from pct.agenda import Agenda
from pct.calendar_sync_engine import CalendarSyncEngine, PRIVACY_REDUCED
from pct.email_client import EmailRicevuta, GestioneEmailRicevute, StatoEmail
from pct.pec_pipeline import (
    AttachmentPayload,
    DOCUMENT_PRESIDIO_PARSER_VERSION,
    PecAuditRepository,
    _document_presidio_activity_label,
    _document_presidio_candidate_is_actionable,
    _extract_remote_hearing_links,
    _document_presidio_checked_resource_id,
    _document_presidio_candidate_discriminator,
    _document_presidio_message_id,
    _document_presidio_legacy_checked_needs_retry,
    _document_presidio_priority_rank_for_text,
    _document_presidio_warning_source,
    _remote_hearing_deadline_extra,
    _remote_hearing_for_procedural_candidate,
    _merge_legal_hearing_understanding,
    _remote_hearing_note_lines,
    _remote_hearing_updates_for_existing,
    build_remote_hearing_profile,
    build_pec_procedural_profile,
    build_deadline_proposal,
    build_pct_deposit_correlation,
    build_pct_deposit_lifecycle,
    build_validation_report,
    detect_pec_legal_context,
    detect_pct_deposit_stage,
    extract_procedural_dates,
    extract_text_with_coverage,
    ingest_synthetic_dataset,
    parse_italian_date,
    parse_pec_message,
    synthetic_pec_messages,
    verify_signature,
)
from pct.pec_notification_presidio import NotificationPresidioRepository, NotificationPresidioService
from pct.scadenziario import GestioneScadenziario, StatoTermine, TipoTermine


def test_presidio_warning_source_preserva_i_due_punti_del_nome_documento():
    source = SimpleNamespace(filename="DEPOSITO TELEMATICO: Ricorso principale.eml")
    sources = {source.filename.casefold(): source}

    matched = _document_presidio_warning_source(
        "DEPOSITO TELEMATICO: Ricorso principale.eml: File superiore al limite configurato per i documenti AI.",
        sources,
    )

    assert matched is source


def test_pec_audit_schema_crea_indice_validation_reports_message(tmp_path: Path) -> None:
    db_path = tmp_path / "pec_audit.sqlite"
    PecAuditRepository(db_path, tenant_id="tenant-test")

    with sqlite3.connect(str(db_path)) as conn:
        indexes = {
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='pec_validation_reports'"
            ).fetchall()
        }

    assert "idx_pec_validation_reports_message" in indexes


def test_parse_pec_message_rdac_preferisce_destinatario_consegna_postacert() -> None:
    msg = EmailMessage()
    msg["From"] = "Posta Certificata Legalmail <posta-certificata@legalmail.it>"
    msg["To"] = "studio@example.pec.it"
    msg["Subject"] = "CONSEGNA: Notificazione ai sensi della legge n. 53/1994 [Notifica_ID:RIOEFC9W]"
    msg["Message-ID"] = "<rdac-test@legalmail.it>"
    msg["X-Riferimento-Message-ID"] = "<originale@pcmarco>"
    msg.set_content("Ricevuta di avvenuta consegna per usprc@postacert.istruzione.it")
    msg.add_attachment(
        (
            "<?xml version='1.0' encoding='UTF-8'?>"
            "<postacert tipo='avvenuta-consegna' errore='nessuno'>"
            "<intestazione>"
            "<destinatari tipo='certificato'>ads.rc@mailcert.avvocaturastato.it</destinatari>"
            "<destinatari tipo='certificato'>usprc@postacert.istruzione.it</destinatari>"
            "</intestazione>"
            "<dati>"
            "<msgid>&lt;originale@pcmarco&gt;</msgid>"
            "<consegna>usprc@postacert.istruzione.it</consegna>"
            "</dati>"
            "</postacert>"
        ).encode("utf-8"),
        maintype="application",
        subtype="xml",
        filename="daticert.xml",
    )

    parsed = parse_pec_message(msg.as_bytes(policy=policy.SMTP))

    assert parsed["pec_receipt"]["original_message_id"] == "originale@pcmarco"
    assert parsed["pec_receipt"]["recipient_address"] == "usprc@postacert.istruzione.it"


def test_presidio_documentale_esclude_ricorso_e_data_contrattuale_da_adempimenti():
    actionable, reason = _document_presidio_candidate_is_actionable(
        {
            "date": "2026-08-31",
            "label": "termine",
            "source": "Ricorso Zagari (originale notificato).pdf",
            "context": (
                "La ricorrente è in servizio in virtù del contratto dal "
                "04/09/2025 al 31/08/2026 presso l'istituto scolastico."
            ),
        },
        kind="termine",
        document_name="Ricorso Zagari (originale notificato).pdf",
    )

    assert actionable is False
    assert reason == "atto_di_parte_non_genera_adempimento_automatico"


def test_presidio_documentale_ammette_termine_ordinato_da_decreto():
    actionable, reason = _document_presidio_candidate_is_actionable(
        {
            "date": "2026-10-06",
            "label": "termine",
            "source": "Decreto fissazione udienza.pdf",
            "context": (
                "Il Giudice assegna termine fino al 06/10/2026 per il deposito "
                "delle note scritte."
            ),
        },
        kind="termine",
        document_name="Decreto fissazione udienza.pdf",
    )

    assert actionable is True
    assert reason == ""


def test_presidio_documentale_file_ricorso_e_decreto_ammette_ordine_del_giudice():
    actionable, reason = _document_presidio_candidate_is_actionable(
        {
            "date": "2026-10-20",
            "label": "udienza",
            "source": "Ricorso e decreto di fissazione udienza.pdf",
            "context": "Il Giudice fissa l'udienza del 20/10/2026 alle ore 09:30.",
        },
        kind="udienza",
        document_name="Ricorso e decreto di fissazione udienza.pdf",
        document_text=(
            "Ricorso introduttivo della parte. Segue decreto di fissazione udienza. "
            "Il Giudice fissa l'udienza del 20/10/2026 alle ore 09:30."
        ),
    )

    assert actionable is True
    assert reason == ""


def test_presidio_documentale_esclude_termine_pregresso_da_sentenza_decisoria():
    actionable, reason = _document_presidio_candidate_is_actionable(
        {
            "date": "2026-07-16",
            "label": "termine",
            "source": "Sentenza a verbale.pdf",
            "context": "Udienza sostituita da note scritte ex art. 127-ter c.p.c.",
        },
        kind="termine",
        document_name="Sentenza a verbale.pdf",
        document_text=(
            "Il Giudice decide la causa con sentenza. P.Q.M. definitivamente decidendo "
            "accoglie il ricorso e definisce il giudizio."
        ),
    )

    assert actionable is False
    assert reason == "provvedimento_decisorio_prevale_su_termine_o_udienza_pregressa"


def test_presidio_documentale_conserva_nuova_udienza_espressamente_fissata():
    actionable, reason = _document_presidio_candidate_is_actionable(
        {
            "date": "2026-10-20",
            "label": "udienza",
            "source": "Decreto successivo.pdf",
            "context": "Il Giudice fissa udienza per il 20/10/2026 alle ore 09:30.",
        },
        kind="udienza",
        document_name="Decreto successivo.pdf",
        document_text="Richiamata la sentenza precedente, il Giudice fissa udienza per la verifica dell'adempimento.",
    )

    assert actionable is True
    assert reason == ""


def test_presidio_documentale_chiude_solo_residui_precedenti_a_sentenza(tmp_path: Path):
    audit_db = tmp_path / "email" / "pec_audit.sqlite"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    notification_repo = NotificationPresidioRepository(audit_db, tenant_id="tenant-test")
    try:
        NotificationPresidioService(notification_repo).create_candidate(
            {
                "fascicolo_id": "FASC-001",
                "source_message_id": "pec-sentenza",
                "source_parsed_version_id": "parsed-sentenza",
                "legal_event_id": "event-sentenza",
                "source_effective_at": "2026-07-17T13:46:00+02:00",
                "pec_official_delivery_at": "2026-07-17T13:46:00+02:00",
                "event_or_order_at": "2026-07-17T13:46:00+02:00",
                "live_pec_operational_event": True,
                "trigger_type": "STRATEGIC_NOTIFICATION_REVIEW",
                "notification_case": "judgment_to_notify_review",
                "channel": "pec",
                "priority": "P1",
                "confidence": 0.9,
                "human_review_required": True,
                "detection_reason": "Sentenza da valutare per la notifica.",
                "rulepack_version": "pytest",
                "documents": [{"original_filename": "sentenza.pdf", "authoritative": True}],
                "recipients": [{"name": "Controparte", "role": "controparte", "required": True}],
            }
        )
    finally:
        notification_repo.close()

    scadenziario = GestioneScadenziario(db_path=str(scadenziario_db))
    automatico = scadenziario.nuova(
        titolo="Deposito note scritte",
        tipo=TipoTermine.ADEMPIMENTO,
        data_scadenza="2026-07-16",
        id_fascicolo="FASC-001",
        note="PEC_AUDIT:docpresidio:FASC-001:doc-1:termine:2026-07-16",
    )
    manuale = scadenziario.nuova(
        titolo="Promemoria manuale",
        tipo=TipoTermine.ADEMPIMENTO,
        data_scadenza="2026-07-16",
        id_fascicolo="FASC-001",
        note="Creato manualmente dallo studio.",
    )
    successivo = scadenziario.nuova(
        titolo="Udienza successiva",
        tipo=TipoTermine.UDIENZA,
        data_scadenza="2026-09-10",
        id_fascicolo="FASC-001",
        note="PEC_AUDIT:docpresidio:FASC-001:doc-2:udienza:2026-09-10",
    )
    repository = PecAuditRepository(
        audit_db,
        tenant_id="tenant-test",
        scadenziario_db_path=scadenziario_db,
    )

    report = repository.reconcile_document_presidia_closed_by_decision(actor="pytest")

    refreshed = GestioneScadenziario(db_path=str(scadenziario_db))
    assert report["decisions"] == 1
    assert report["completed"] == 1
    assert refreshed.get(automatico.id).stato == StatoTermine.COMPLETATO
    assert "provvedimento decisorio successivo" in refreshed.get(automatico.id).note
    assert refreshed.get(manuale.id).stato == StatoTermine.APERTO
    assert refreshed.get(successivo.id).stato == StatoTermine.APERTO


class _User:
    id = "user-pec"
    username = "avvocato"
    tenant_slug = "default"

    @property
    def permessi_effettivi(self):
        return ["ai.usa", "messaggi.leggi", "fascicoli.leggi", "telematico.leggi"]

    def ha_permesso(self, permission: str) -> bool:
        return permission in self.permessi_effettivi


def _zip_pdf_with_link(link: str) -> bytes:
    from reportlab.pdfgen import canvas

    pdf_buffer = BytesIO()
    pdf = canvas.Canvas(pdf_buffer)
    pdf.drawString(72, 760, "Udienza audiovisiva ore 09:15")
    pdf.drawString(72, 740, f"Collegamento: {link}")
    pdf.save()
    zip_buffer = BytesIO()
    with zipfile.ZipFile(zip_buffer, "w") as archive:
        archive.writestr("13744017s.pdf", pdf_buffer.getvalue())
    return zip_buffer.getvalue()


def _zip_pdf_with_clickable_room_link(link: str) -> bytes:
    from reportlab.pdfgen import canvas

    pdf_buffer = BytesIO()
    pdf = canvas.Canvas(pdf_buffer)
    pdf.drawString(72, 760, "Udienza con strumenti audiovisivi ore 11:00")
    pdf.drawString(72, 740, "Collegamento alla stanza virtuale: STANZA VIRTUALE DOTT. NICOLA TRITTA")
    pdf.linkURL(link, (72, 734, 410, 752), relative=0)
    pdf.save()
    zip_buffer = BytesIO()
    with zipfile.ZipFile(zip_buffer, "w") as archive:
        archive.writestr("20200029s.pdf", pdf_buffer.getvalue())
    return zip_buffer.getvalue()


def _pdf_with_clickable_room_link(link: str) -> bytes:
    from reportlab.pdfgen import canvas

    pdf_buffer = BytesIO()
    pdf = canvas.Canvas(pdf_buffer)
    pdf.drawString(72, 760, "Udienza con strumenti audiovisivi ore 11:00")
    pdf.drawString(72, 740, "Collegamento alla stanza virtuale")
    pdf.linkURL(link, (72, 734, 410, 752), relative=0)
    pdf.save()
    return pdf_buffer.getvalue()


def _zip_pdf_with_link_acquisition_instruction() -> bytes:
    from reportlab.pdfgen import canvas

    pdf_buffer = BytesIO()
    pdf = canvas.Canvas(pdf_buffer)
    pdf.drawString(72, 760, "TRIBUNALE DI PALMI - Ufficio del Giudice tutelare")
    pdf.drawString(72, 740, "fissa per il giuramento l'udienza del 23 Novembre 2026, ore 15:00;")
    pdf.drawString(72, 720, "dispone che tale udienza si svolga mediante collegamenti audiovisivi a distanza;")
    pdf.drawString(72, 700, "che il tutore legale depositi nel fascicolo telematico, entro il 5 Novembre 2026,")
    pdf.drawString(72, 680, "una nota contenente:")
    pdf.drawString(72, 660, "- un indirizzo e-mail presso cui intenda ricevere il link per partecipare all'udienza;")
    pdf.drawString(72, 640, "- un numero di telefono mobile al quale possa essere chiamato ove insorgessero difficolta di collegamento;")
    pdf.save()
    zip_buffer = BytesIO()
    with zipfile.ZipFile(zip_buffer, "w") as archive:
        archive.writestr("2141414s.pdf", pdf_buffer.getvalue())
    return zip_buffer.getvalue()


def _pct_esito_mime(
    subject: str,
    xml_text: str,
    *,
    message_id: str,
    when: str,
    original_message_id: str = "",
    sender: str = "cancelleria@giustiziapec.it",
) -> bytes:
    msg = EmailMessage(policy=policy.SMTP)
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = "studio@example.pec.it"
    msg["Date"] = when
    msg["Message-ID"] = message_id
    if original_message_id:
        msg["X-Riferimento-Message-ID"] = f"<{original_message_id.strip('<> ')}>"
    msg.set_content(
        "\n".join(
            [
                subject,
                "Cliente: Mario Rossi",
                "Parte processuale: Mario Rossi",
                "Ufficio: Tribunale di Palmi",
                "RG: 1733/2026",
            ]
        )
    )
    msg.add_attachment(xml_text.encode("utf-8"), maintype="application", subtype="xml", filename="EsitoAtto.xml")
    msg.add_attachment(b"<postacert><tipo>avvenuta-consegna</tipo></postacert>", maintype="application", subtype="xml", filename="daticert.xml")
    return msg.as_bytes(policy=policy.SMTP)


def _gdp_hearing_message(*, hearing_date: str = "09/10/2026", hearing_time: str = "09:15", event: str = "FISSAZIONE UDIENZA") -> bytes:
    msg = EmailMessage()
    msg["From"] = "Giudice di Pace <gdp.palmi@civile.ptel.giustiziacert.it>"
    msg["To"] = "studio@example.test"
    msg["Subject"] = "POSTA CERTIFICATA: GIUDICE DI PACE Notificazione ai sensi del D.L. 179/2012"
    msg["Date"] = "Mon, 1 Jun 2026 12:00:00 +0200"
    msg["Message-ID"] = f"<gdp-hearing-{hearing_date.replace('/', '')}@iusentra.test>"
    msg.set_content(
        "Messaggio di posta certificata. I dati di cancelleria sono associati a: "
        f"Data Evento: 25/02/2026 Tipo Evento: EVENTI DI RINVIO Oggetto: {event} "
        f"Descrizione: UDIENZA RINVIATA AL {hearing_date} {hearing_time}."
    )
    xml = f"""
    <Comunicazione>
      <NumeroRuolo>777/2026</NumeroRuolo>
      <Oggetto>{event}</Oggetto>
      <Contenuto><![CDATA[
      Ufficio: GIUDICE DI PACE DI PALMI
      Numero di Ruolo generale: 777/2026
      Giudice: ROSSI MARIA
      Oggetto: {event}
      Descrizione: UDIENZA RINVIATA AL {hearing_date} {hearing_time}
      ]]></Contenuto>
    </Comunicazione>
    """.encode("utf-8")
    msg.add_attachment(xml, maintype="application", subtype="xml", filename="Comunicazione.xml")
    return msg.as_bytes(policy=policy.SMTP)


def test_pec_pipeline_ingests_synthetic_dataset_with_audit_grade_storage(tmp_path):
    repo = PecAuditRepository(tmp_path / "pec_audit.sqlite", tenant_id="default")

    result = ingest_synthetic_dataset(repo)

    assert result["workers"]["failed"] == 0
    assert result["digest"]["new_messages"] == 5
    rows = repo.list_messages(limit=20)
    assert len(rows) == 5
    assert all(row["mime_sha256"] for row in rows)
    assert all(repo.get_message_detail(row["id"])["parsed_version"]["parsed_sha256"] for row in rows)
    with sqlite3.connect(repo.db_path) as conn:
        conn.row_factory = sqlite3.Row
        audit_rows = conn.execute("SELECT prev_hash, entry_hash FROM pec_audit_log ORDER BY rowid").fetchall()
    assert audit_rows
    assert audit_rows[0]["prev_hash"] == ""
    assert all(row["entry_hash"] for row in audit_rows)


def test_pec_list_messages_non_carica_mime_originale_pesante(tmp_path):
    repo = PecAuditRepository(tmp_path / "pec_audit.sqlite", tenant_id="default")
    _label, raw_mime = synthetic_pec_messages()[0]
    result = repo.ingest_mime(raw_mime, account_email="studio@example.test", folder="INBOX", imap_uid="1")
    heavy_mime = b"x" * (2 * 1024 * 1024)
    with repo.connect() as conn:
        conn.execute(
            "UPDATE pec_messages SET original_mime=? WHERE tenant_id=? AND id=?",
            (heavy_mime, repo.tenant_id, result["id"]),
        )

    row = repo.list_messages(limit=1, include_details=False)[0]
    assert "original_mime" not in row
    assert row["id"] == result["id"]
    raw, _meta = repo.original_mime(result["id"])
    assert raw == heavy_mime


def test_pec_pipeline_deduplicates_by_message_id_and_mime_hash(tmp_path):
    repo = PecAuditRepository(tmp_path / "pec_audit.sqlite", tenant_id="default")
    _label, raw_mime = synthetic_pec_messages()[0]

    first = repo.ingest_mime(raw_mime, account_email="studio@example.test", folder="INBOX", imap_uid="1")
    duplicate = repo.ingest_mime(raw_mime, account_email="studio@example.test", folder="INBOX", imap_uid="2")

    assert first["duplicate"] is False
    assert duplicate["duplicate"] is True
    assert repo.list_messages(limit=10)[0]["id"] == first["id"]


def test_pec_operational_matrix_rebuild_cleans_stale_queued_jobs(tmp_path):
    repo = PecAuditRepository(tmp_path / "pec_audit.sqlite", tenant_id="default")
    _label, raw_mime = synthetic_pec_messages()[0]
    first = repo.ingest_mime(raw_mime, account_email="studio@example.test", folder="INBOX", imap_uid="1")

    first_run = repo.run_pending_jobs(limit=10, actor="pytest")
    assert first_run["failed"] == 0
    assert first_run["processed"] >= 5

    with repo.connect() as conn:
        repo.enqueue_job(conn, "classify", message_id=first["id"], priority=25, actor="pytest")
        repo.enqueue_job(conn, "ocr", message_id=first["id"], priority=30, actor="pytest")
        queued_before = conn.execute(
            "SELECT COUNT(*) FROM pec_jobs WHERE message_id=? AND status='queued'",
            (first["id"],),
        ).fetchone()[0]
    assert queued_before >= 2

    result = repo.enqueue_operational_matrix_rebuild(actor="pytest")

    assert result["queued"] == 1
    with repo.connect() as conn:
        rows = conn.execute(
            "SELECT job_type, status FROM pec_jobs WHERE message_id=? AND status='queued' ORDER BY priority",
            (first["id"],),
        ).fetchall()
    assert [(row["job_type"], row["status"]) for row in rows] == [("parse", "queued")]

    second_run = repo.run_pending_jobs(limit=10, actor="pytest")
    assert second_run["failed"] == 0
    with repo.connect() as conn:
        legal_event_versions = conn.execute(
            "SELECT COUNT(*), COUNT(DISTINCT id) FROM pec_legal_events WHERE message_id=?",
            (first["id"],),
        ).fetchone()
    assert tuple(legal_event_versions) == (2, 2)
    assert [item["job_type"] for item in second_run["jobs"]] == ["parse", "classify", "ocr", "signcheck", "validate", "link"]


def test_pec_pipeline_prunes_stale_running_duplicate_without_requeueing(tmp_path):
    repo = PecAuditRepository(tmp_path / "pec_audit.sqlite", tenant_id="default")
    _label, raw_mime = synthetic_pec_messages()[0]
    message = repo.ingest_mime(raw_mime, account_email="studio@example.test", folder="INBOX", imap_uid="stale-job")
    with repo.connect() as conn:
        queued = conn.execute(
            "SELECT id FROM pec_jobs WHERE tenant_id=? AND message_id=? AND job_type='parse' AND status='queued'",
            ("default", message["id"]),
        ).fetchone()
        assert queued is not None
        conn.execute(
            "UPDATE pec_jobs SET status='running', attempts=max_attempts, updated_at='2026-01-01T00:00:00Z' WHERE id=?",
            (queued["id"],),
        )
        repo.enqueue_job(conn, "parse", message_id=message["id"], priority=20, actor="pytest")
        terminal = conn.execute(
            "SELECT id FROM pec_jobs WHERE tenant_id=? AND message_id=? AND job_type='parse' AND status='queued'",
            ("default", message["id"]),
        ).fetchone()
        assert terminal is not None
        conn.execute("UPDATE pec_jobs SET status='failed' WHERE id=?", (terminal["id"],))
    result = repo.recover_stale_jobs(older_than_seconds=3600, actor="pytest")
    assert result == {"recovered": 0, "pruned": 1, "total": 1}
    with repo.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM pec_jobs WHERE status='running'").fetchone()[0] == 0


def test_pec_pipeline_non_riassegna_record_default_ad_altro_tenant(tmp_path):
    db_path = tmp_path / "pec_audit.sqlite"
    _label, raw_mime = synthetic_pec_messages()[0]
    repo_default = PecAuditRepository(db_path, tenant_id="default")
    first = repo_default.ingest_mime(raw_mime, account_email="studio@example.test", folder="INBOX", imap_uid="1")

    repo_studio = PecAuditRepository(db_path, tenant_id="studio-legale-giuseppe-montagnese")
    second = repo_studio.ingest_mime(raw_mime, account_email="studio@example.test", folder="INBOX", imap_uid="2")

    assert second["duplicate"] is False
    assert second["id"] != first["id"]
    with sqlite3.connect(db_path) as conn:
        owners = dict(conn.execute("SELECT id, tenant_id FROM pec_messages").fetchall())
    assert owners == {
        first["id"]: "default",
        second["id"]: "studio-legale-giuseppe-montagnese",
    }
    with repo_studio.connect() as conn:
        with pytest.raises(KeyError, match="PEC non trovata"):
            repo_studio.get_message_row(conn, first["id"])
        assert repo_studio.get_message_row(conn, second["id"])["id"] == second["id"]


def test_pec_pipeline_processa_solo_job_del_tenant_proprietario(tmp_path):
    db_path = tmp_path / "pec_audit.sqlite"
    _label, raw_mime = synthetic_pec_messages()[0]
    repo_default = PecAuditRepository(db_path, tenant_id="default")
    first = repo_default.ingest_mime(raw_mime, account_email="studio@example.test", folder="INBOX", imap_uid="1")
    repo_studio = PecAuditRepository(db_path, tenant_id="studio-legale-giuseppe-montagnese")
    second = repo_studio.ingest_mime(raw_mime, account_email="studio@example.test", folder="INBOX", imap_uid="2")

    result = repo_studio.run_pending_jobs(limit=5, actor="pytest")

    assert result["processed"] >= 1
    assert result["failed"] == 0
    assert all(item["message_id"] == second["id"] for item in result["jobs"])
    with sqlite3.connect(db_path) as conn:
        owners = dict(conn.execute("SELECT id, tenant_id FROM pec_messages").fetchall())
        default_jobs = conn.execute(
            "SELECT COUNT(*) FROM pec_jobs WHERE tenant_id='default' AND message_id=? AND status='queued'",
            (first["id"],),
        ).fetchone()[0]
    assert owners[first["id"]] == "default"
    assert owners[second["id"]] == "studio-legale-giuseppe-montagnese"
    assert default_jobs == 1


def test_pec_operational_audit_counts_latest_local_presidio_with_stale_message_tenant(tmp_path):
    from pct.email_client import CartellaEmail
    from scripts.audit_pec_operational_chain import audit_studio

    paths = {
        "EMAIL_CASELLA_DB": str(tmp_path / "email" / "casella.json"),
        "CLIENTI_DB": str(tmp_path / "clienti" / "anagrafica.json"),
        "FASCICOLI_DB": str(tmp_path / "fascicoli" / "fascicoli.json"),
        "FASCICOLI_DOCS": str(tmp_path / "fascicoli" / "documenti"),
        "SCADENZIARIO_DB": str(tmp_path / "scadenziario" / "scadenze.json"),
        "AGENDA_DB": str(tmp_path / "agenda" / "appuntamenti.json"),
        "NOTIFICATIONS_DB": str(tmp_path / "notifications" / "notifications.db"),
    }
    for value in paths.values():
        Path(value).parent.mkdir(parents=True, exist_ok=True)
    GestioneEmailRicevute(paths["EMAIL_CASELLA_DB"]).aggiungi(
        EmailRicevuta(
            id="MAIL-STORICA",
            cartella=CartellaEmail.INBOX,
            stato=StatoEmail.NON_LETTA,
            mittente="cancelleria@example.test",
            destinatari="studio@example.pec.it",
            oggetto="POSTA CERTIFICATA: comunicazione di cancelleria",
            corpo_testo="Messaggio di posta certificata con comunicazione di cancelleria.",
            message_id="<mail-storica@example.test>",
            origine="PEC",
        )
    )
    repo = PecAuditRepository(tmp_path / "email" / "pec_audit.sqlite", tenant_id="studio-legale-giuseppe-montagnese")
    run = repo.start_local_acquire_run(total_emails=1, batch_size=1, actor="pytest")
    repo.record_local_acquire_item(
        str(run["id"]),
        email_id="MAIL-STORICA",
        message_id="pec_storica",
        subject="POSTA CERTIFICATA: comunicazione di cancelleria",
        status="ingested",
    )
    with sqlite3.connect(repo.db_path) as conn:
        conn.execute(
            """
            INSERT INTO pec_messages
            (id, tenant_id, account_email, folder, imap_uid, message_id_header, mime_sha256, mime_size,
             original_mime, received_at, ingested_at, retention_until, metadata_json)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                "pec_storica",
                "default",
                "studio@example.pec.it",
                "INBOX",
                "1",
                "<mail-storica@example.test>",
                "0" * 64,
                1,
                sqlite3.Binary(b"x"),
                "2026-06-01T10:00:00Z",
                "2026-06-01T10:00:00Z",
                "2036-06-01",
                "{}",
            ),
        )

    audit = audit_studio(paths)

    assert audit["ok"] is True
    assert audit["pec_control"]["latest_local_status"]["by_email"]["ingested"] == 1


def test_pec_audit_header_summaries_support_lightweight_mode(tmp_path, monkeypatch):
    repo = PecAuditRepository(tmp_path / "pec_audit.sqlite", tenant_id="default")
    ingest_synthetic_dataset(repo)
    header = str(repo.list_messages(limit=1)[0]["message_id_header"])

    def _unexpected_detail_lookup(*_args, **_kwargs):
        raise AssertionError("La lista PEC massiva non deve caricare dettagli completi.")

    monkeypatch.setattr(repo, "latest_parsed_row", _unexpected_detail_lookup)
    monkeypatch.setattr(repo, "latest_report", _unexpected_detail_lookup)
    monkeypatch.setattr(repo, "latest_link", _unexpected_detail_lookup)
    monkeypatch.setattr(repo, "attachment_rows", _unexpected_detail_lookup)

    summaries = repo.summaries_by_header_message_ids([header, header], include_details=False)

    assert list(summaries) == [header]
    assert summaries[header]["message_id_header"] == header
    assert summaries[header]["received_at"]
    assert summaries[header]["validation_report"] == {}
    assert summaries[header]["fascicolo_link"] == {}
    assert summaries[header]["attachments"] == []


def test_pec_source_detail_usa_testo_html_quando_body_text_vuoto(tmp_path):
    repo = PecAuditRepository(tmp_path / "pec_audit.sqlite", tenant_id="default")
    parsed_json = {
        "body": {
            "text": "",
            "html_text": "Messaggio di posta certificata. Comunicazione 393/2026/VG con udienza fissata.",
        },
        "attachments": [],
    }
    with sqlite3.connect(repo.db_path) as conn:
        conn.execute(
            """
            INSERT INTO pec_messages
            (id, tenant_id, account_email, folder, imap_uid, message_id_header, mime_sha256, mime_size,
             original_mime, received_at, ingested_at, retention_until, metadata_json)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                "pec_html_only",
                "default",
                "studio@example.pec.it",
                "INBOX",
                "INBOX:UID:393",
                "<pec-html-only@example.test>",
                "1" * 64,
                1,
                sqlite3.Binary(b"x"),
                "2026-07-16T06:27:34Z",
                "2026-07-16T06:27:35Z",
                "2036-07-16",
                json.dumps({"headers": {"subject": "POSTA CERTIFICATA: COMUNICAZIONE 393/2026/VG"}}),
            ),
        )
        conn.execute(
            """
            INSERT INTO pec_parsed_versions
            (id, message_id, version, parser_version, parsed_json, parsed_sha256, created_at, created_by)
            VALUES (?,?,?,?,?,?,?,?)
            """,
            (
                "parsed-html-only",
                "pec_html_only",
                1,
                "pytest",
                json.dumps(parsed_json),
                "2" * 64,
                "2026-07-16T06:27:36Z",
                "pytest",
            ),
        )

    detail = repo.get_message_source_detail("pec_html_only")

    assert detail["parsed"]["body_text"].startswith("Messaggio di posta certificata")
    assert "udienza fissata" in detail["parsed"]["body_text"]
    assert detail["parsed"]["body"]["html_text"].startswith("Messaggio di posta certificata")


def test_pec_source_detail_isola_il_tenant_e_resta_sola_lettura(tmp_path, monkeypatch):
    db_path = tmp_path / "pec_audit.sqlite"
    proprietario = PecAuditRepository(db_path, tenant_id="studio-proprietario")
    _label, raw_mime = synthetic_pec_messages()[0]
    message = proprietario.ingest_mime(
        raw_mime,
        account_email="studio@example.test",
        folder="INBOX",
        imap_uid="tenant-owner",
    )
    altro_studio = PecAuditRepository(db_path, tenant_id="studio-estraneo")

    with sqlite3.connect(db_path) as conn:
        tenant_prima = conn.execute(
            "SELECT tenant_id FROM pec_messages WHERE id=?",
            (message["id"],),
        ).fetchone()[0]
        audit_prima = conn.execute("SELECT COUNT(*) FROM pec_audit_log").fetchone()[0]

    def _connect_sola_lettura():
        conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        return conn

    monkeypatch.setattr(altro_studio, "connect", _connect_sola_lettura)
    try:
        altro_studio.get_message_source_detail(message["id"])
    except KeyError as exc:
        assert message["id"] in str(exc)
    else:
        raise AssertionError("Una fonte PEC di un altro tenant non deve essere leggibile.")

    with sqlite3.connect(db_path) as conn:
        tenant_dopo = conn.execute(
            "SELECT tenant_id FROM pec_messages WHERE id=?",
            (message["id"],),
        ).fetchone()[0]
        audit_dopo = conn.execute("SELECT COUNT(*) FROM pec_audit_log").fetchone()[0]

    assert tenant_prima == tenant_dopo == "studio-proprietario"
    assert audit_dopo == audit_prima


def test_semantic_context_matrix_covers_main_legal_pec_domains():
    samples = {
        "notifica_l53": "Notificazione ai sensi della legge n. 53 del 1994 con relata di notifica e attestazione di conformita",
        "pat_notifica_o_deposito": "Processo amministrativo telematico PAT SIGA TAR notifica del ricorso DPCM 40/2016",
        "ptt_notifica_o_deposito": "Processo tributario telematico PTT SIGIT Corte di giustizia tributaria decreto 163/2013",
        "penale_snt": "Sistema Notificazioni Telematiche SNT Procura della Repubblica art. 151 c.p.p.",
        "pct_deposito": "Deposito telematico busta telematica DatiAtto.xml esito controlli automatici RG 1234/2026",
        "notifica_giudice_pace": "GIUDICE DI PACE Notificazione ai sensi del D.L. 179/2012",
    }

    for expected, text in samples.items():
        context = detect_pec_legal_context(text)
        assert context["event_hint"] == expected
        assert context["normative_references"]
        assert context["agent_questions"]
        assert context["agent_policy"]["stance"] == "presidio_non_bloccante"
        assert any("scadenze operative" in item for item in context["agent_policy"]["must_do"])

    assert detect_pec_legal_context("Comunicazione compatibile con documenti tardivi generici") == {}


def test_pec_procedural_profile_reads_inline_comunicazione_xml_audiovisiva():
    xml_text = """
    <Comunicazione>
      <NumeroRuolo>1263/2026/LAV</NumeroRuolo>
      <Oggetto>FISSAZIONE UDIENZA DI DISCUSSIONE</Oggetto>
      <Contenuto><![CDATA[
      -- Comunicazione di cancelleria Sez/Coll.: LA Tipo procedimento: Diritto del Lavoro
      Numero di Ruolo generale: 1263/2026 Giudice: ANGELI ISABELLA
      Ricorr. principale: MARRA VALENTINA Resist. principale: MINISTERO DELL'ISTRUZIONE E DEL MERITO
      Oggetto: FISSAZIONE UDIENZA DI DISCUSSIONE
      Descrizione: FISSATA UDIENZA DI DISCUSSIONE IL 29/10/2026 09:15 con strumenti audiovisivi
      Note: Notificato alla PEC / in cancelleria il 26/05/2026 15:09
      Registrato da BOMBARDIERI GIULIA -- ]]></Contenuto>
      <CodiceUG>0170290098</CodiceUG>
      <CodiceFiscaleDestinatario>MNTGPP94L01G791A</CodiceFiscaleDestinatario>
    </Comunicazione>
    """

    profile = build_pec_procedural_profile(
        subject="FISSAZIONE UDIENZA DI DISCUSSIONE",
        body_text="",
        xml_texts={"Comunicazione.xml": xml_text},
        rg_candidates=[],
        sent_date="2026-05-26T15:09:00+02:00",
        delivery_date="2026-05-26T15:09:00+02:00",
        event_type="comunicazione_cancelleria",
        semantic_context={"office_hint": "Tribunale"},
    )

    assert profile["numero_rg"] == "1263/2026"
    assert profile["ufficio"] == "Tribunale di Brescia"
    assert profile["giudice"] == "ANGELI ISABELLA"
    assert profile["cliente"] == "MARRA VALENTINA"
    assert profile["cliente_da_verificare"] is True
    assert profile["parte_processuale"] == "MARRA VALENTINA"
    assert profile["ruolo_parte"] == "Ricorrente principale"
    assert profile["attore_principale"] == "MARRA VALENTINA"
    assert profile["convenuto_principale"] == "MINISTERO DELL'ISTRUZIONE E DEL MERITO"
    assert profile["parti_processuali"] == ["MARRA VALENTINA", "MINISTERO DELL'ISTRUZIONE E DEL MERITO"]
    assert profile["soggetti_parti"][0]["ruolo"] == "Ricorrente principale"
    assert profile["soggetti_parti"][1]["ruolo"] == "Resistente principale"
    assert profile["udienza_data_ora"] == "29/10/2026 09:15"
    assert profile["modalita_udienza"] == "strumenti audiovisivi"
    assert any("PDF" in item for item in profile["checklist_avvocato"])
    assert any("strumenti audiovisivi" in item for item in profile["domande_lex"])


def test_comunicazione_xml_separa_ricorrente_e_convenuto_sulla_stessa_riga():
    xml_text = """
    <Comunicazione>
      <NumeroRuolo>274/2026/CC</NumeroRuolo>
      <Oggetto>FISSAZIONE UDIENZA</Oggetto>
      <Contenuto><![CDATA[
      -- Comunicazione di cancelleria
      Numero di Ruolo generale: 274/2026
      Giudice: RUSCIO EMANUELA
      Ricorr. principale: LOPRETE DOMENICO Conv. principale: LAZZARO FILIPPO
      Oggetto: FISSAZIONE UDIENZA
      Descrizione: FISSATA UDIENZA IL 09/07/2026 09:30
      -- ]]></Contenuto>
      <CodiceUG>0800570092</CodiceUG>
    </Comunicazione>
    """

    profile = build_pec_procedural_profile(
        subject="POSTA CERTIFICATA: COMUNICAZIONE 274/2026/CC",
        body_text="",
        xml_texts={"Comunicazione.xml": xml_text},
        rg_candidates=[],
        sent_date="2026-05-08T14:22:04+02:00",
        delivery_date="2026-05-08T14:22:04+02:00",
        event_type="comunicazione_cancelleria",
        semantic_context={"office_hint": "Tribunale di Palmi"},
    )

    assert profile["cliente"] == "LOPRETE DOMENICO"
    assert profile["parte_processuale"] == "LOPRETE DOMENICO"
    assert profile["attore_principale"] == "LOPRETE DOMENICO"
    assert profile["convenuto_principale"] == "LAZZARO FILIPPO"
    assert profile["parti_processuali"] == ["LOPRETE DOMENICO", "LAZZARO FILIPPO"]
    assert profile["soggetti_parti"] == [
        {
            "ruolo": "Ricorrente principale",
            "nome": "LOPRETE DOMENICO",
            "valore": "LOPRETE DOMENICO",
            "fonte": "Comunicazione.xml: Ricorr. principale",
            "origine": "Comunicazione.xml: Ricorr. principale",
        },
        {
            "ruolo": "Convenuto principale",
            "nome": "LAZZARO FILIPPO",
            "valore": "LAZZARO FILIPPO",
            "fonte": "Comunicazione.xml: Conv. principale",
            "origine": "Comunicazione.xml: Conv. principale",
        },
    ]


def test_deadline_proposal_crea_udienza_da_profilo_processuale_se_manca_procedural_dates():
    hearing_day = date.today() + timedelta(days=20)
    hearing_text = hearing_day.strftime("%d/%m/%Y") + " 09:30"
    parsed = {
        "headers": {"subject": "POSTA CERTIFICATA: COMUNICAZIONE 274/2026/CC"},
        "fields": {"data_invio": {"value": date.today().isoformat()}},
        "body": {"text": "Comunicazione di cancelleria con udienza futura."},
        "procedural_dates": [],
        "procedural_profile": {
            "fase_pratica": "udienza o rinvio da calendarizzare",
            "ufficio": "Tribunale di Palmi",
            "giudice": "RUSCIO EMANUELA",
            "numero_rg": "274/2026",
            "cliente": "LOPRETE DOMENICO",
            "parte_processuale": "LOPRETE DOMENICO",
            "ruolo_parte": "Ricorrente principale",
            "oggetto_evento": "FISSAZIONE UDIENZA",
            "udienza_data_ora": hearing_text,
            "messaggio_operativo": (
                "udienza o rinvio da calendarizzare\n"
                "Ufficio: Tribunale di Palmi\n"
                "Giudice: RUSCIO EMANUELA\n"
                "RG: 274/2026\n"
                "Cliente: LOPRETE DOMENICO\n"
                "Parte/soggetto: LOPRETE DOMENICO (Ricorrente principale)\n"
                f"Udienza: {hearing_text}"
            ),
        },
    }

    proposal = build_deadline_proposal(
        parsed,
        event_type="ricevuta_pec",
        issues=[],
        deposit_lifecycle={},
    )

    assert proposal["auto_create"] is True
    assert proposal["deadline_kind"] == "udienza"
    assert proposal["calendar_scope"] == "agenda_and_scadenziario"
    assert proposal["due_date"] == hearing_day.isoformat()
    assert proposal["event_time"] == "09:30"
    assert "Cliente: LOPRETE DOMENICO" in proposal["reason"]


def test_comunicazione_xml_sentenza_espone_cliente_parti_e_ufficio_reale():
    xml_text = """
    <Comunicazione>
      <NumeroRuolo>1754/2026/LAV</NumeroRuolo>
      <Oggetto>SENTENZA EX ART. 429, I comma CPC</Oggetto>
      <Contenuto><![CDATA[
      --
      Comunicazione di cancelleria
      Sez/Coll.: LA
      Tipo procedimento: Diritto del Lavoro
      Numero di Ruolo generale: 1754/2026
      Giudice: TOSONI CLAUDIA
      Ricorr. principale: VINCI ROSA MARIA
      Resist. principale: MIM - MINISTERO ISTRUZIONE E DEL MERITO
      Oggetto: SENTENZA EX ART. 429, I comma CPC
      Descrizione: SENTENZA EX ART. 429, I comma CPC NUMERO 3271/2026 (Accoglimento totale)
      Note:
      Notificato alla PEC / in cancelleria il 19/06/2026 10:51
      Registrato da CAMPILONGO ALESSANDRO (SEZ LAVORO)
      --
      ]]></Contenuto>
      <CodiceUG>0151460094</CodiceUG>
      <CodiceFiscaleDestinatario>MNTGPP94L01G791A</CodiceFiscaleDestinatario>
    </Comunicazione>
    """

    profile = build_pec_procedural_profile(
        subject="POSTA CERTIFICATA: COMUNICAZIONE DI CANCELLERIA",
        body_text="",
        xml_texts={"Comunicazione.xml": xml_text},
        rg_candidates=[],
        sent_date="2026-06-19T10:51:00+02:00",
        delivery_date="2026-06-19T10:51:00+02:00",
        event_type="comunicazione_cancelleria",
        semantic_context={"office_hint": "Ufficio giudiziario civile"},
    )

    assert profile["fase_pratica"] == "provvedimento/sentenza da leggere e notificare o presidiare"
    assert profile["numero_rg"] == "1754/2026"
    assert profile["ufficio"] == "Tribunale di Milano"
    assert profile["ufficio_risolto_da_codice"] is True
    assert profile["giudice"] == "TOSONI CLAUDIA"
    assert profile["cliente"] == "VINCI ROSA MARIA"
    assert profile["cliente_da_verificare"] is True
    assert profile["parte_processuale"] == "VINCI ROSA MARIA"
    assert profile["ruolo_parte"] == "Ricorrente principale"
    assert profile["parti_processuali"] == ["VINCI ROSA MARIA", "MIM - MINISTERO ISTRUZIONE E DEL MERITO"]
    assert profile["soggetti_parti"] == [
        {
            "ruolo": "Ricorrente principale",
            "nome": "VINCI ROSA MARIA",
            "valore": "VINCI ROSA MARIA",
            "fonte": "Comunicazione.xml: Ricorr. principale",
            "origine": "Comunicazione.xml: Ricorr. principale",
        },
        {
            "ruolo": "Resistente principale",
            "nome": "MIM - MINISTERO ISTRUZIONE E DEL MERITO",
            "valore": "MIM - MINISTERO ISTRUZIONE E DEL MERITO",
            "fonte": "Comunicazione.xml: Resist. principale",
            "origine": "Comunicazione.xml: Resist. principale",
        },
    ]
    assert "Cliente: VINCI ROSA MARIA" in profile["messaggio_operativo"]
    assert "Parte/soggetto: VINCI ROSA MARIA (Ricorrente principale)" in profile["messaggio_operativo"]
    assert any("Leggere la sentenza o il provvedimento" in item for item in profile["checklist_avvocato"])


def test_legacy_pec_scadenze_e_agenda_filtrate_senza_rimuovere_nuova_matrice():
    from pct.pec_operational_cleanup import is_legacy_pec_agenda_item, is_legacy_pec_deadline

    old_deadline = SimpleNamespace(
        titolo="Ricevuta protocollo",
        descrizione="Sono presenti anomalie non bloccanti: il software registra un promemoria operativo per chiuderle.",
        note="PEC_AUDIT: msg-1\nEvento: Ricevuta Pec",
        deadline_profile_code="PEC_AUTO_PRESIDIO",
        source_event_type="pct_deposito",
    )
    old_agenda = SimpleNamespace(
        titolo="Udienza da PEC: fissazione udienza - RG 3001/2025",
        note="Udienza rilevata da PEC. Fascicolo RG 3001/2025. Verificare provvedimento, fascicolo e attività collegate.",
        external_uid="PEC_AUDIT:msg-2:hearing",
        external_provider="pec_audit",
    )
    new_deadline = SimpleNamespace(
        titolo="VINCI ROSA MARIA - SENTENZA EX ART. 429, I comma CPC - RG 1754/2026",
        descrizione=(
            "Cliente: VINCI ROSA MARIA\n"
            "Parte/soggetto: Ricorrente principale: VINCI ROSA MARIA\n"
            "Ufficio: Tribunale di Milano\n"
            "Giudice: TOSONI CLAUDIA\n"
            "Operatività: leggere la sentenza e valutare notifica, impugnazione o comunicazione al cliente."
        ),
        note="PEC_AUDIT: msg-3\npresidio documentale Lex",
        deadline_profile_code="PEC_PROVVEDIMENTO",
        source_event_type="comunicazione_cancelleria",
    )
    new_agenda = SimpleNamespace(
        titolo="Udienza VINCI ROSA MARIA - RG 1754/2026",
        note="Cliente: VINCI ROSA MARIA\nParte/soggetto: Ricorrente principale: VINCI ROSA MARIA\nLink udienza audiovisiva: da acquisire dal PDF allegato.",
        external_uid="PEC_AUDIT:msg-4:hearing",
        external_provider="pec_audit",
    )

    assert is_legacy_pec_deadline(old_deadline) is True
    assert is_legacy_pec_agenda_item(old_agenda) is True
    assert is_legacy_pec_deadline(new_deadline) is False
    assert is_legacy_pec_agenda_item(new_agenda) is False


def test_remote_hearing_report_uses_pdf_ocr_link_and_persists_lawyer_actions():
    profile = build_pec_procedural_profile(
        subject="Fissazione udienza di discussione",
        body_text="Descrizione: FISSATA UDIENZA DI DISCUSSIONE IL 29/10/2026 09:15 con strumenti audiovisivi",
        xml_texts={},
        rg_candidates=["1263/2026"],
        event_type="comunicazione_cancelleria",
        semantic_context={"event_hint": "comunicazione_cancelleria"},
    )
    parsed = {
        "headers": {"subject": "Fissazione udienza di discussione"},
        "body": {"text": "Udienza con strumenti audiovisivi. Il link è nell'allegato PDF."},
        "fields": {},
        "semantic_context": {"event_hint": "comunicazione_cancelleria", "agent_questions": [], "recommended_actions": []},
        "procedural_profile": profile,
    }
    attachments = [
        {
            "filename": "13744017s.pdf.zip",
            "content_type": "application/zip",
            "classification": "atto",
            "ocr_text": "Istruzioni udienza audiovisiva ore 09:15. Collegamento: https://teams.microsoft.com/l/meetup-join/abc?context=%7B%22Tid%22%3A%22123%22%7D&anon=true",
            "ocr_coverage": 0.91,
            "signature_status": "non_applicabile",
        }
    ]

    report = build_validation_report(parsed, attachments)
    remote = report["procedural_profile"]["remote_hearing"]

    assert remote["detected"] is True
    assert remote["mode"] == "audiovisiva"
    expected_link = "https://teams.microsoft.com/l/meetup-join/abc?context=%7B%22Tid%22%3A%22123%22%7D&anon=true"
    assert remote["links"][0]["url"] == expected_link
    assert remote["links"][0]["raw_url"] == expected_link
    assert remote["links"][0]["exact_match"] is True
    assert remote["links"][0]["integrity"] == "exact"
    assert remote["links"][0]["source"] == "13744017s.pdf.zip"
    assert any(issue["code"] == "remote_hearing_link_detected" for issue in report["issues"])
    assert any("agenda" in item.lower() and "link" in item.lower() for item in report["recommended_actions"])
    assert any("link dell'udienza audiovisiva" in item for item in report["agent_questions"])


def test_remote_hearing_report_excludes_technical_pst_dtd_ocsp_links():
    text = """
    Udienza da remoto con strumenti audiovisivi.
    http://pst.giustizia.it/
    http://schemi.processotelematico.giustizia.it/Schemi/Comunicazione.dtd
    http://ca1.agid.gov.it/OCSP0
    Collegamento udienza: https://teams.microsoft.com/l/meetup-join/vera-stanza
    """

    links = _extract_remote_hearing_links(text)

    urls = [item["url"] for item in links]
    assert urls == ["https://teams.microsoft.com/l/meetup-join/vera-stanza"]
    assert "pst.giustizia.it" not in " ".join(urls)
    assert "Comunicazione.dtd" not in " ".join(urls)
    assert "OCSP0" not in " ".join(urls)


def test_remote_hearing_extracts_full_teams_launcher_url_without_truncation():
    launcher_link = (
        "https://teams.microsoft.com/dl/launcher/launcher.html?"
        "url=%2F_%23%2Fl%2Fmeetup-join%2F19%3Ameeting_TEST%40thread.v2%2F0"
        "%3Fcontext%3D%257b%2522Tid%2522%253a%252211111111-1111-1111-1111-111111111111"
        "%2522%252c%2522Oid%2522%253a%252222222222-2222-2222-2222-222222222222%2522%257d"
        "%26anon%3Dtrue&type=meetup-join&deeplinkId=33333333-3333-3333-3333-333333333333"
        "&directDl=true&msLaunch=true&enableMobilePage=true&suppressPrompt=true"
    )
    text = f"Udienza audiovisiva. Collegamento per la connessione: {launcher_link}"

    links = _extract_remote_hearing_links(text)

    assert [item["url"] for item in links] == [launcher_link]
    assert links[0]["integrity"] == "exact"


def test_remote_hearing_rebuilds_teams_meet_parameter_split_by_pdf_line_break():
    expected_link = "https://teams.microsoft.com/meet/38858779158973?p=Js9ShyCOEg7O19oPeQ"
    text = (
        "Collegamento alla stanza virtuale cliccando sul seguente collegamento ipertestuale\n"
        "https://teams.microsoft.com/meet/38858779158973?p=Js9ShyCOEg7O19o\n"
        "PeQ [...];\n"
        "la parte convenuta ha l'onere di costituirsi."
    )

    links = _extract_remote_hearing_links(text)

    assert [item["url"] for item in links] == [expected_link]
    assert links[0]["integrity"] == "ricostruito_da_controllare"


def test_extract_procedural_dates_reads_fissa_udienza_in_data_formula():
    text = (
        "DECRETO PER LO SVOLGIMENTO DI UDIENZA MEDIANTE COLLEGAMENTO DA REMOTO\n"
        "N. R.G. 1754/2026\n"
        "FISSA\n"
        "l'udienza in data 20/05/2026, alle ore 10:00,\n"
        "Collegamento ipertestuale: https://teams.microsoft.com/meet/38858779158973?p=Js9ShyCOEg7O19oPeQ"
    )

    candidates = extract_procedural_dates({"Decreto fissazione udienza.pdf": text})

    assert [(item["label"].lower(), item["date"]) for item in candidates] == [("udienza", "2026-05-20")]


def test_extract_procedural_dates_reads_real_deposito_note_nel_giorno_formula():
    text = (
        "Causa n. 901/2026 RG Lav.\n"
        "visto l'art. 127 ter c.p.c.;\n"
        "FISSA il termine per il deposito delle note in sostituzione dell'udienza "
        "nel giorno 06/10/2026, alle ore 14.00."
    )

    candidates = extract_procedural_dates({"Decreto fissazione udienza.PDF": text})
    matching = [item for item in candidates if item["date"] == "2026-10-06"]

    assert matching
    assert any(item["label"].lower() == "termine" for item in matching)
    assert _document_presidio_activity_label(matching[0], kind="termine") == (
        "Deposito note scritte ex art. 127-ter c.p.c."
    )


def test_extract_procedural_dates_reads_dot_separators_and_del_giorno_formula():
    text = (
        "Il Giudice del Lavoro letto il ricorso FISSA l'udienza di discussione "
        "per il giorno 9.9.2026, ore di rito."
    )

    candidates = extract_procedural_dates({"Decreto fissazione udienza.PDF": text})

    assert any(item["date"] == "2026-09-09" and item["label"].lower() == "udienza" for item in candidates)
    assert parse_italian_date("9.9.2026") == "2026-09-09"


def test_extract_procedural_dates_reads_alli_and_remote_hearing_formula():
    text = (
        "Fissa udienza di discussione davanti a sé alli 13/01/2027 ore 11:00, "
        "disponendo che l'udienza si terrà mediante collegamento alla stanza virtuale."
    )

    candidates = extract_procedural_dates({"Decreto fissazione udienza.PDF": text})

    assert any(item["date"] == "2027-01-13" and item["label"].lower() == "udienza" for item in candidates)


def test_extract_procedural_dates_reads_italian_month_and_weekday_formula():
    text = (
        "Il Giudice fissa l'udienza di mercoledì 15 maggio 2024, ore 9:30, "
        "per la comparizione personale delle parti."
    )

    candidates = extract_procedural_dates({"Decreto fissazione udienza.PDF": text})

    assert any(item["date"] == "2024-05-15" and item["label"].lower() == "udienza" for item in candidates)
    assert parse_italian_date("15 maggio 2024") == "2024-05-15"


def test_extract_procedural_dates_reads_anticipazione_al_giorno_formula():
    text = (
        "DECRETO ANTICIPAZIONE UDIENZA. ANTICIPA la data dell'udienza già fissata "
        "al giorno 15/12/2026, ore 09:30, stessi adempimenti."
    )

    candidates = extract_procedural_dates({"Decreto anticipazione udienza.PDF": text})

    assert any(item["date"] == "2026-12-15" and item["label"].lower() == "udienza" for item in candidates)


def test_extract_procedural_dates_usa_data_completa_nel_nome_documento():
    candidates = extract_procedural_dates({"Decreto nuova udienza 03.03.26.pdf": "PDF cifrato senza testo"})

    assert [(item["label"].lower(), item["date"]) for item in candidates] == [("udienza", "2026-03-03")]


def test_remote_hearing_rebuilds_teams_url_split_by_pdf_ocr_spaces():
    expected_link = (
        "https://teams.microsoft.com/l/meetup-join/"
        "19%3ameeting_ZmFiOGJmMzgtNDI1OS00YTI0LTkzZmEtNDhjZTZhNTc0NzNi%40thread.v2/0"
        "?context=%7b%22Tid%22%3a%22792bc8b1-9088-4858-b830-2aad443e9f3f%22"
        "%2c%22Oid%22%3a%228df10bb4-001b-4015-9737-15476113e02a%22%7d"
    )
    text = (
        "udienza in modalità da remoto mediante collegamento delle parti al link: "
        "https://teams.microsoft.com/l/meetup- join/"
        "19%3ameeting_ZmFiOGJmMzgtNDI1OS00YTI0LTkzZmEtNDhjZTZhNTc0NzNi%40thr "
        "ead.v2/0?context=%7b%22Tid%22%3a%22792bc8b1-9088-4858-b830- "
        "2aad443e9f3f%22%2c%22Oid%22%3a%228df10bb4-001b-4015-9737- "
        "15476113e02a%22%7d. Manda al ricorrente di notificare ricorso."
    )

    links = _extract_remote_hearing_links(text)

    assert [item["url"] for item in links] == [expected_link]
    assert links[0]["exact"] is False
    assert links[0]["integrity"] == "ricostruito_da_controllare"
    assert "rimossi spazi OCR interni al link" in links[0]["normalization_note"]
    assert "rimossa punteggiatura finale" in links[0]["normalization_note"]


def test_remote_hearing_profile_reads_pdf_zip_even_if_misclassified_as_daticert():
    text = (
        "Udienza fissata in modalita da remoto mediante collegamento delle parti al link: "
        "https://teams.microsoft.com/l/meetup- join/"
        "19%3ameeting_ZmFiOGJmMzgtNDI1OS00YTI0LTkzZmEtNDhjZTZhNTc0NzNi%40thr "
        "ead.v2/0?context=%7b%22Tid%22%3a%22792bc8b1-9088-4858-b830- "
        "2aad443e9f3f%22%2c%22Oid%22%3a%228df10bb4-001b-4015-9737- "
        "15476113e02a%22%7d."
    )
    report = build_validation_report(
        {
            "headers": {"subject": "POSTA CERTIFICATA: COMUNICAZIONE 1263/2026/LAV"},
            "body": {"text": "FISSATA UDIENZA DI DISCUSSIONE IL 29/10/2026 09:15 con strumenti audiovisivi"},
        },
        [
            {
                "filename": "13744017s.pdf.zip",
                "content_type": "application/zip",
                "classification": "daticert",
                "ocr_text": text,
            }
        ],
    )

    remote = report["procedural_profile"]["remote_hearing"]

    assert remote["pdf_required"] is False
    assert remote["links"][0]["source"] == "13744017s.pdf.zip"
    assert remote["links"][0]["url"].startswith("https://teams.microsoft.com/l/meetup-join/")
    assert remote["links"][0]["exact_match"] is False


def test_remote_hearing_report_excludes_technical_signature_and_invoice_urls():
    text = """
    Udienza da remoto con strumenti audiovisivi.
    http://ivaservizi.agenziaentrate.gov.it/docs/xsd/fattura/messaggi/v1.0
    http://www.w3.org/2000/09/xmldsig#
    http://uri.etsi.org/01903/v1.3.2#
    http://cacert.actalis.it/certs/actalis-autroot01
    Collegamento udienza: https://teams.microsoft.com/l/meetup-join/vera-stanza
    """

    links = _extract_remote_hearing_links(text)

    assert [item["url"] for item in links] == ["https://teams.microsoft.com/l/meetup-join/vera-stanza"]


def test_sentenza_a_verbale_127_ter_non_diventa_udienza_audiovisiva():
    parsed = {
        "headers": {"subject": "POSTA CERTIFICATA: COMUNICAZIONE 1821/2024/LAV"},
        "body": {"text": "Comunicazione di cancelleria con sentenza allegata."},
        "fields": {},
        "semantic_context": {"event_hint": "comunicazione_cancelleria", "agent_questions": [], "recommended_actions": []},
        "procedural_profile": {
            "numero_rg": "1821/2024",
            "oggetto_evento": "SENTENZA A VERBALE (art. 127 ter cpc)",
            "descrizione_evento": "SENTENZA A VERBALE (art. 127 ter cpc) CON NUMERO 922/2026",
            "giudice": "SICARI FRANCESCA PATRIZIA",
        },
    }
    attachments = [
        {
            "filename": "1300478s.pdf.zip",
            "content_type": "application/zip",
            "classification": "atto",
            "ocr_text": (
                "TRIBUNALE DI REGGIO CALABRIA SENTENZA. "
                "Note scritte ai sensi dell'art. 127-ter cpc depositate in sostituzione dell'udienza del 4.6.2026."
            ),
            "ocr_coverage": 0.91,
            "signature_status": "non_applicabile",
        },
        {
            "filename": "smime.p7s",
            "content_type": "application/pkcs7-signature",
            "classification": "firma",
            "ocr_text": "http://ca1.agid.gov.it/OCSP0 http://www.w3.org/2000/09/xmldsig#",
            "ocr_coverage": 0.2,
            "signature_status": "valida",
        },
    ]

    report = build_validation_report(parsed, attachments)

    assert report["remote_hearing"] == {}
    assert "remote_hearing" not in report["procedural_profile"]
    assert not any(issue["code"].startswith("remote_hearing") for issue in report["issues"])


def test_remote_hearing_report_warns_when_pdf_link_is_not_yet_ocr_read():
    profile = build_pec_procedural_profile(
        subject="Fissazione udienza",
        body_text="FISSATA UDIENZA DI DISCUSSIONE IL 29/10/2026 09:15 con strumenti audiovisivi",
        xml_texts={},
        rg_candidates=["1263/2026"],
        event_type="comunicazione_cancelleria",
        semantic_context={"event_hint": "comunicazione_cancelleria"},
    )
    parsed = {
        "headers": {"subject": "Fissazione udienza"},
        "body": {"text": "Il link per la connessione è nell'allegato PDF."},
        "fields": {},
        "semantic_context": {"event_hint": "comunicazione_cancelleria", "agent_questions": [], "recommended_actions": []},
        "procedural_profile": profile,
    }
    attachments = [
        {
            "filename": "13744017s.pdf.zip",
            "content_type": "application/zip",
            "classification": "atto",
            "ocr_text": "",
            "ocr_coverage": 0,
            "signature_status": "non_applicabile",
        }
    ]

    report = build_validation_report(parsed, attachments)
    remote = report["procedural_profile"]["remote_hearing"]

    assert remote["pdf_required"] is True
    assert "13744017s.pdf.zip" in remote["pdf_pending"]
    assert any(issue["code"] == "remote_hearing_pdf_link_required" for issue in report["issues"])
    assert any("OCR" in item or "PDF" in item for item in report["recommended_actions"])


def test_sentenza_corrente_non_diventa_udienza_per_un_allegato_storico():
    parsed = {
        "headers": {"subject": "Tribunale di Locri Notificazione ai sensi del D.L. 179/2012"},
        "body": {"text": "Notificazione di cancelleria relativa al provvedimento corrente."},
        "fields": {},
        "semantic_context": {
            "event_hint": "comunicazione_cancelleria",
            "agent_questions": [],
            "recommended_actions": [],
        },
        "procedural_profile": {
            "numero_rg": "3571/2025",
            "ufficio": "Tribunale di Locri",
            "tipo_evento": "EVENTI FASE DECISORIA",
            "oggetto_evento": "SENTENZA A VERBALE",
            "descrizione_evento": "SENTENZA A VERBALE CON NUMERO 873/2026 (Accoglimento totale)",
        },
    }
    attachments = [
        {
            "filename": "21295227s.pdf.zip",
            "content_type": "application/zip",
            "classification": "atto",
            "ocr_text": (
                "Istruzioni relative a una precedente udienza in trattazione scritta. "
                "Collegamento https://teams.microsoft.com/l/meetup-join/19%3ameeting_storico/0"
            ),
            "ocr_coverage": 0.95,
            "signature_status": "non_applicabile",
        }
    ]

    report = build_validation_report(parsed, attachments)

    assert report["event_type"] == "comunicazione_cancelleria"
    assert report["remote_hearing"] == {}
    assert "remote_hearing" not in report["procedural_profile"]
    assert not any(issue["code"].startswith("remote_hearing") for issue in report["issues"])


def test_extract_text_with_coverage_reads_pdf_inside_zip():
    exact_link = "https://teams.microsoft.com/l/meetup-join/abc?context=%7B%22Tid%22%3A%22123%22%7D&anon=true"

    text, coverage = extract_text_with_coverage(
        AttachmentPayload(
            index=1,
            filename="13744017s.pdf.zip",
            content_type="application/zip",
            data=_zip_pdf_with_link(exact_link),
        )
    )

    assert coverage > 0
    assert "13744017s.pdf" in text
    assert "Udienza audiovisiva" in text
    assert exact_link in text


def test_extract_text_with_coverage_reads_clickable_pdf_link_inside_zip():
    exact_link = "https://teams.microsoft.com/l/meetup-join/torino-3950?context=%7B%22Tid%22%3A%22abc%22%7D"

    text, coverage = extract_text_with_coverage(
        AttachmentPayload(
            index=1,
            filename="20200029s.pdf.zip",
            content_type="application/zip",
            data=_zip_pdf_with_clickable_room_link(exact_link),
        )
    )

    assert coverage > 0
    assert "20200029s.pdf" in text
    assert "STANZA VIRTUALE DOTT. NICOLA TRITTA" in text
    assert exact_link in text


def test_extract_text_with_coverage_reads_clickable_pdf_link_when_ocr_is_empty(monkeypatch):
    exact_link = "https://teams.microsoft.com/l/meetup-join/palmi-393?context=%7B%22Tid%22%3A%22abc%22%7D"
    monkeypatch.setattr("pct.ocr.estrai_testo", lambda *_args, **_kwargs: "")

    text, coverage = extract_text_with_coverage(
        AttachmentPayload(
            index=1,
            filename="decreto-udienza.pdf",
            content_type="application/pdf",
            data=_pdf_with_clickable_room_link(exact_link),
        )
    )

    assert coverage > 0
    assert f"Link PDF cliccabile: {exact_link}" in text


def test_extract_text_with_coverage_skips_pcten_mislabeled_pdf():
    text, coverage = extract_text_with_coverage(
        AttachmentPayload(
            index=1,
            filename="Atto.pdf",
            content_type="application/pdf",
            data=b"PCTENCRYPTED-PAYLOAD-NOT-A-PDF" + (b"\x00" * 200),
        )
    )

    assert text == ""
    assert coverage == 0.0


def test_extract_text_with_coverage_pdf_usa_adapter_ocr_pipeline(monkeypatch):
    calls: list[tuple[bytes, str]] = []

    def fake_estrai_testo(data: bytes, nome_file: str, lang: str = "ita") -> str:
        calls.append((bytes(data), nome_file))
        return "Testo letto dalla pipeline OCR DocumentAI."

    monkeypatch.setattr("pct.ocr.estrai_testo", fake_estrai_testo)

    text, coverage = extract_text_with_coverage(
        AttachmentPayload(
            index=1,
            filename="Atto.pdf",
            content_type="application/pdf",
            data=b"%PDF-1.7\nfake-pdf-for-ocr-adapter\n%%EOF",
        )
    )

    assert calls == [(b"%PDF-1.7\nfake-pdf-for-ocr-adapter\n%%EOF", "Atto.pdf")]
    assert "pipeline OCR DocumentAI" in text
    assert coverage > 0


def test_verify_signature_skips_pcten_mislabeled_pdf():
    status, details = verify_signature(
        AttachmentPayload(
            index=1,
            filename="Atto.pdf",
            content_type="application/pdf",
            data=b"PCTENCRYPTED-PAYLOAD-NOT-A-PDF",
        )
    )

    assert status == "non_applicabile"
    assert details["checks"][0]["detail"] == "contenuto non PDF"


def test_verify_signature_skips_non_cades_pdf_p7m_without_pdf_probe():
    status, details = verify_signature(
        AttachmentPayload(
            index=1,
            filename="Atto.pdf.p7m",
            content_type="application/pkcs7-mime",
            data=b"PCTENCRYPTED-PAYLOAD-NOT-A-CADES",
        )
    )

    assert status == "non_applicabile"
    assert details["checks"][0]["name"] == "CAdES"
    assert details["checks"][0]["detail"] == "contenuto non CAdES/PKCS#7"


def test_validation_report_deduplica_testi_operativi_ripetuti():
    parsed = {
        "semantic_context": {
            "agent_questions": ["Verificare ricevute e fascicolo", "Verificare ricevute e fascicolo"],
            "recommended_actions": ["Aggiornare il fascicolo", "Aggiornare il fascicolo"],
        },
        "procedural_profile": {
            "domande_lex": ["Verificare ricevute e fascicolo"],
            "checklist_avvocato": ["Aggiornare il fascicolo"],
        },
    }

    report = build_validation_report(parsed, [])

    assert report["agent_questions"].count("Verificare ricevute e fascicolo") == 1
    assert report["recommended_actions"].count("Aggiornare il fascicolo") == 1


def test_pec_repository_persists_remote_hearing_pdf_zip_ocr_and_exact_link(tmp_path):
    exact_link = "https://teams.microsoft.com/l/meetup-join/abc?context=%7B%22Tid%22%3A%22123%22%7D&anon=true"
    xml_text = """
    <Comunicazione>
      <NumeroRuolo>1263/2026/LAV</NumeroRuolo>
      <Oggetto>FISSAZIONE UDIENZA DI DISCUSSIONE</Oggetto>
      <Contenuto><![CDATA[
      -- Comunicazione di cancelleria Sez/Coll.: LA Tipo procedimento: Diritto del Lavoro
      Numero di Ruolo generale: 1263/2026 Giudice: ANGELI ISABELLA
      Ricorr. principale: MARRA VALENTINA Resist. principale: MINISTERO DELL'ISTRUZIONE E DEL MERITO
      Oggetto: FISSAZIONE UDIENZA DI DISCUSSIONE
      Descrizione: FISSATA UDIENZA DI DISCUSSIONE IL 29/10/2026 09:15 con strumenti audiovisivi
      Note: Notificato alla PEC / in cancelleria il 26/05/2026 15:09
      Registrato da BOMBARDIERI GIULIA -- ]]></Contenuto>
      <CodiceUG>0170290098</CodiceUG>
      <CodiceFiscaleDestinatario>MNTGPP94L01G791A</CodiceFiscaleDestinatario>
    </Comunicazione>
    """
    msg = EmailMessage()
    msg["Subject"] = "FISSAZIONE UDIENZA DI DISCUSSIONE"
    msg["From"] = "Cancelleria <cancelleria@civile.ptel.giustiziacert.it>"
    msg["To"] = "studio@example.test"
    msg["Date"] = "Tue, 26 May 2026 15:09:00 +0200"
    msg["Message-ID"] = "<udienza-audiovisiva-1263@example.test>"
    msg.set_content("Comunicazione di cancelleria: udienza con strumenti audiovisivi. Il link è nel PDF allegato.")
    msg.add_attachment(xml_text.encode("utf-8"), maintype="application", subtype="xml", filename="Comunicazione.xml")
    msg.add_attachment(_zip_pdf_with_link(exact_link), maintype="application", subtype="zip", filename="13744017s.pdf.zip")
    repo = PecAuditRepository(tmp_path / "pec_audit.sqlite", tenant_id="default")

    ingest = repo.ingest_mime(msg.as_bytes(policy=policy.SMTP), account_email="studio@example.test", folder="INBOX", imap_uid="uid-1263")
    worker = repo.run_pending_jobs(limit=30, actor="pytest")
    detail = repo.get_message_detail(ingest["id"])
    report = detail["validation_report"]
    remote = report["procedural_profile"]["remote_hearing"]

    assert worker["failed"] == 0
    assert detail["message"]["status"] in {"validated", "link_candidates", "linked"}
    assert remote["links"][0]["url"] == exact_link
    assert remote["links"][0]["raw_url"] == exact_link
    assert remote["links"][0]["exact_match"] is True
    assert remote["links"][0]["source"] == "13744017s.pdf.zip"
    parsed_link = urlsplit(remote["links"][0]["url"])
    assert parsed_link.scheme == "https"
    assert parsed_link.netloc == "teams.microsoft.com"
    assert any(
        item["filename"] == "13744017s.pdf.zip" and "meetup-join" in item["ocr_text"]
        for item in detail["attachments"]
    )


def test_refresh_validation_reports_repairs_stale_binary_zip_ocr_for_remote_hearing(tmp_path):
    exact_link = "https://teams.microsoft.com/l/meetup-join/udienza-1263?context=%7B%22Tid%22%3A%22123%22%7D&anon=true"
    repo = PecAuditRepository(tmp_path / "pec_audit.sqlite", tenant_id="default")
    msg = EmailMessage()
    msg["Subject"] = "FISSAZIONE UDIENZA DI DISCUSSIONE"
    msg["From"] = "Cancelleria <cancelleria@civile.ptel.giustiziacert.it>"
    msg["To"] = "studio@example.test"
    msg["Date"] = "Tue, 26 May 2026 15:09:00 +0200"
    msg["Message-ID"] = "<udienza-stale-zip-ocr@example.test>"
    msg.set_content("Comunicazione di cancelleria: udienza con strumenti audiovisivi. Il link è nel PDF allegato.")
    msg.add_attachment(_zip_pdf_with_link(exact_link), maintype="application", subtype="zip", filename="13744017s.pdf.zip")
    ingest = repo.ingest_mime(msg.as_bytes(policy=policy.SMTP), account_email="studio@example.test", folder="INBOX", imap_uid="uid-stale-zip")
    repo.run_pending_jobs(limit=30, actor="pytest")

    with repo.connect() as conn:
        parsed_row = repo.latest_parsed_row(conn, ingest["id"])
        assert parsed_row is not None
        conn.execute(
            """
            UPDATE pec_attachments
            SET ocr_text=?, ocr_coverage=?
            WHERE message_id=? AND filename=?
            """,
            ("PK\x03\x04 testo binario zip 13744017s.pdf non leggibile " * 20, 0.92, ingest["id"], "13744017s.pdf.zip"),
        )
        assert len(repo._stale_zip_ocr_rows(conn, ingest["id"], str(parsed_row["id"]))) == 1

    queued = repo.enqueue_missing_operational_jobs(ingest["id"], actor="pytest")
    refreshed = repo.refresh_validation_reports(actor="pytest")
    detail = repo.get_message_detail(ingest["id"])
    remote = detail["validation_report"]["procedural_profile"]["remote_hearing"]
    zip_row = next(item for item in detail["attachments"] if item["filename"] == "13744017s.pdf.zip")

    assert queued["stage"] == "ocr_stale_zip"
    assert refreshed["ok"] is True
    assert remote["links"][0]["url"] == exact_link
    assert remote["links"][0]["source"] == "13744017s.pdf.zip"
    assert remote["links"][0]["exact_match"] is True
    assert not zip_row["ocr_text"].startswith("PK")
    assert exact_link in zip_row["ocr_text"]


def test_refresh_validation_reports_reclassifies_without_ocr_when_requested(tmp_path, monkeypatch):
    """Una revisione di regole non deve bloccare il tenant con OCR massivo."""

    repo = PecAuditRepository(tmp_path / "pec_audit.sqlite", tenant_id="default")
    ingest_synthetic_dataset(repo)
    monkeypatch.setattr(repo, "_stale_zip_ocr_rows", lambda *_args, **_kwargs: [object()])

    def _unexpected_ocr(*_args, **_kwargs):
        raise AssertionError("L'OCR non deve partire durante una sola riclassificazione giuridica.")

    monkeypatch.setattr(repo, "_refresh_ocr_for_message_on_connection", _unexpected_ocr)

    refreshed = repo.refresh_validation_reports(actor="pytest", limit=1, refresh_ocr=False, batch_size=1)

    assert refreshed["ok"] is True
    assert refreshed["updated"] == 1


def test_scheduler_repairs_stale_zip_once_per_extraction_version(tmp_path):
    exact_link = "https://teams.microsoft.com/l/meetup-join/udienza-automatic-repair"
    repo = PecAuditRepository(tmp_path / "pec_audit.sqlite", tenant_id="default")
    msg = EmailMessage()
    msg["Subject"] = "FISSAZIONE UDIENZA DA REMOTO"
    msg["From"] = "Cancelleria <cancelleria@civile.ptel.giustiziacert.it>"
    msg["To"] = "studio@example.test"
    msg["Date"] = "Tue, 26 May 2026 15:09:00 +0200"
    msg["Message-ID"] = "<udienza-scheduler-stale-zip@example.test>"
    msg.set_content("Udienza con strumenti audiovisivi. Il collegamento è nel PDF allegato.")
    msg.add_attachment(
        _zip_pdf_with_link(exact_link),
        maintype="application",
        subtype="zip",
        filename="21866865s.pdf.zip",
    )
    ingest = repo.ingest_mime(
        msg.as_bytes(policy=policy.SMTP),
        account_email="studio@example.test",
        folder="INBOX",
        imap_uid="uid-scheduler-stale-zip",
    )
    repo.run_pending_jobs(limit=30, actor="pytest")

    with repo.connect() as conn:
        conn.execute(
            """
            UPDATE pec_attachments
            SET ocr_text=?, ocr_coverage=?
            WHERE message_id=? AND filename=?
            """,
            ("PK\x03\x04 contenuto ZIP non decodificato " * 20, 0.9, ingest["id"], "21866865s.pdf.zip"),
        )

    first = repo.enqueue_stale_attachment_repairs(limit=20, actor="scheduler")
    worker = repo.run_pending_jobs(limit=10, actor="scheduler")
    second = repo.enqueue_stale_attachment_repairs(limit=20, actor="scheduler")
    detail = repo.get_message_detail(ingest["id"])
    zip_row = next(item for item in detail["attachments"] if item["filename"] == "21866865s.pdf.zip")

    assert first["queued"] == 1
    assert worker["failed"] == 0
    assert second["queued"] == 0
    assert not zip_row["ocr_text"].startswith("PK")
    assert exact_link in zip_row["ocr_text"]
    assert detail["validation_report"]["procedural_profile"]["remote_hearing"]["links"][0]["url"] == exact_link


@pytest.mark.parametrize("days_offset", [-1, 30])
def test_pec_remote_hearing_link_arrives_in_scadenziario_and_agenda(tmp_path, days_offset):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    hearing_day = datetime.now(ZoneInfo("Europe/Rome")).date() + timedelta(days=days_offset)
    from pct.agenda import Agenda
    from pct.scadenziario import GestioneScadenziario, TipoTermine

    exact_link = "https://teams.microsoft.com/l/meetup-join/udienza-1263?context=%7B%22Tid%22%3A%22123%22%7D"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )
    msg = EmailMessage()
    msg["Subject"] = "FISSAZIONE UDIENZA DI DISCUSSIONE"
    msg["From"] = "Cancelleria <cancelleria@civile.ptel.giustiziacert.it>"
    msg["To"] = "studio@example.test"
    msg["Date"] = "Tue, 26 May 2026 15:09:00 +0200"
    msg["Message-ID"] = "<udienza-audiovisiva-scadenziario@example.test>"
    msg.set_content("Comunicazione di cancelleria: udienza con strumenti audiovisivi. Il link è nel PDF allegato.")
    msg.add_attachment(
        f"""
        <Comunicazione>
          <NumeroRuolo>1263/2026/LAV</NumeroRuolo>
          <Oggetto>FISSAZIONE UDIENZA DI DISCUSSIONE</Oggetto>
          <Contenuto><![CDATA[
          Descrizione: FISSATA UDIENZA DI DISCUSSIONE IL {hearing_day.strftime('%d/%m/%Y')} 09:15 con strumenti audiovisivi
          ]]></Contenuto>
        </Comunicazione>
        """.encode("utf-8"),
        maintype="application",
        subtype="xml",
        filename="Comunicazione.xml",
    )
    msg.add_attachment(_zip_pdf_with_link(exact_link), maintype="application", subtype="zip", filename="13744017s.pdf.zip")

    ingest = repo.ingest_mime(msg.as_bytes(policy=policy.SMTP), account_email="studio@example.test", folder="INBOX", imap_uid="uid-link")
    repo.run_pending_jobs(limit=30, actor="pytest")
    scheduled = repo.schedule_deadline(ingest["id"], actor="pytest")

    if days_offset < 0:
        assert scheduled["ok"] is False
        assert GestioneScadenziario(str(scadenziario_db)).tutte(solo_aperte=False) == []
        assert [item for item in Agenda(str(agenda_db)).tutti()
                if not item.external_uid.startswith("PEC_RICEZIONE:")] == []
        return

    assert scheduled["ok"] is True
    tutte = GestioneScadenziario(str(scadenziario_db)).tutte(solo_aperte=False)
    # Rito del lavoro (RG …/LAV): accanto all'udienza nasce la bozza della costituzione del convenuto (art. 416 c.p.c.).
    bozze = [s for s in tutte if s.stato.value == "BOZZA"]
    assert all("art. 416" in s.note or "416" in s.note for s in bozze)
    scadenze = [s for s in tutte if s.stato.value != "BOZZA"]
    assert len(scadenze) == 1
    assert scadenze[0].tipo == TipoTermine.UDIENZA
    assert scadenze[0].titolo.startswith("Fissazione udienza di discussione")
    assert scadenze[0].data_scadenza[:10] == hearing_day.isoformat()
    assert scadenze[0].remote_hearing_url == exact_link
    assert scadenze[0].remote_hearing_source == "13744017s.pdf.zip"
    assert scadenze[0].remote_hearing_verified is True
    assert "Link udienza audiovisiva" in scadenze[0].note
    agenda = Agenda(str(agenda_db))
    agenda_items = [item for item in agenda.tutti() if not item.external_uid.startswith("PEC_RICEZIONE:")]
    assert len(agenda_items) == 1
    assert exact_link in agenda_items[0].note
    assert agenda_items[0].luogo == "Udienza da remoto"


def test_pec_remote_hearing_link_acquisition_instruction_arrives_in_scadenziario_and_agenda(tmp_path):
    from pct.agenda import Agenda
    from pct.scadenziario import GestioneScadenziario, TipoTermine
    # Udienza sempre futura: con una data fissa il test scadeva il giorno dopo l'udienza (23/11/2026).
    hearing_day = date.today() + timedelta(days=30)

    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )
    msg = EmailMessage()
    msg["Subject"] = "POSTA CERTIFICATA: COMUNICAZIONE 393/2026/VG"
    msg["From"] = "Cancelleria <cancelleria@civile.ptel.giustiziacert.it>"
    msg["To"] = "studio@example.test"
    msg["Date"] = "Mon, 6 Jul 2026 09:02:48 +0200"
    msg["Message-ID"] = "<udienza-link-da-acquisire@example.test>"
    msg.set_content("Comunicazione di cancelleria: udienza con strumenti audiovisivi. Istruzioni nel PDF allegato.")
    msg.add_attachment(
        f"""
        <Comunicazione>
          <NumeroRuolo>393/2026/VG</NumeroRuolo>
          <Oggetto>NOMINA TUTORE DEFINITIVO FISSAZIONE UDIENZA DI GIURAMENTO</Oggetto>
          <Contenuto><![CDATA[
          Descrizione: NOMINATO TUTORE DEFINITIVO E FISSATA UDIENZA IL {hearing_day:%d/%m/%Y} 15:00 con strumenti audiovisivi
          ]]></Contenuto>
        </Comunicazione>
        """.encode("utf-8"),
        maintype="application",
        subtype="xml",
        filename="Comunicazione.xml",
    )
    msg.add_attachment(
        _zip_pdf_with_link_acquisition_instruction(),
        maintype="application",
        subtype="zip",
        filename="2141414s.pdf.zip",
    )

    ingest = repo.ingest_mime(msg.as_bytes(policy=policy.SMTP), account_email="studio@example.test", folder="INBOX", imap_uid="uid-link-da-acquisire")
    repo.run_pending_jobs(limit=30, actor="pytest")
    detail = repo.get_message_detail(ingest["id"])
    remote = detail["validation_report"]["procedural_profile"]["remote_hearing"]
    scheduled = repo.schedule_deadline(ingest["id"], actor="pytest")

    assert remote["link_acquisition_required"] is True
    assert remote["pdf_required"] is True
    assert remote.get("links", []) == []
    assert "05/11/2026" in remote["access_info"][0]
    assert "indirizzo e-mail" in remote["access_info"][0]
    assert "numero di telefono mobile" in remote["access_info"][0]
    assert scheduled["ok"] is True
    assert "Istruzioni per acquisire il link udienza" in scheduled["remote_hearing"]["remote_hearing_access_info"]
    assert scheduled["remote_hearing"]["remote_hearing_platform"] == ""
    scadenze = GestioneScadenziario(str(scadenziario_db)).tutte(solo_aperte=False)
    assert len(scadenze) == 1
    assert scadenze[0].tipo == TipoTermine.UDIENZA
    assert scadenze[0].remote_hearing_url == ""
    assert scadenze[0].remote_hearing_pdf_required is True
    assert "Istruzioni per acquisire il link udienza" in scadenze[0].remote_hearing_access_info
    assert "Istruzioni accesso udienza: Istruzioni per acquisire il link udienza" in scadenze[0].note
    agenda_items = Agenda(str(agenda_db)).tutti()
    receipts = [item for item in agenda_items if item.external_uid == f"PEC_RICEZIONE:{ingest['id']}"]
    hearings = [item for item in agenda_items if item.tipo.value == "UDIENZA"]
    assert len(agenda_items) == 2
    assert len(receipts) == len(hearings) == 1
    assert receipts[0].data_ora == "2026-07-06T09:02:00"
    assert hearings[0].data_ora.startswith(f"{hearing_day.isoformat()}T15:00")
    assert hearings[0].remote_hearing_pdf_required is True
    assert "Istruzioni per acquisire il link udienza" in hearings[0].remote_hearing_access_info
    assert hearings[0].remote_hearing_platform == ""

    generic_report = {
        "event_type": "fissazione_udienza",
        "procedural_profile": {
            "numero_rg": "393/2026",
            "ufficio": "Tribunale di Palmi",
        },
        "remote_hearing": {
            "detected": True,
            "mode": "audiovisiva",
            "mode_unified": "remoto",
            "platform": "altra",
            "times": ["23/11/2026 ore 15:00"],
            "pdf_required": True,
            "pdf_sources": ["4548015s.pdf.zip"],
            "access_info": ["Piattaforma: altra"],
            "links": [],
        },
    }
    generic_agenda = repo._sync_pec_deadline_to_agenda(
        message_id="pec_generica_stessa_udienza",
        title=scadenze[0].titolo,
        target_date=scadenze[0].data_scadenza,
        proposal=scheduled["proposal"],
        report=generic_report,
        deadline_id=scadenze[0].id,
        actor="pytest",
    )

    assert generic_agenda["ok"] is True
    agenda_items = Agenda(str(agenda_db)).tutti()
    assert len(agenda_items) == 2
    generic_item = next(item for item in agenda_items if item.id == generic_agenda["agenda_id"])
    assert generic_item.id == hearings[0].id
    assert generic_item.remote_hearing_pdf_required is True
    assert "Istruzioni per acquisire il link udienza" in generic_item.remote_hearing_access_info
    assert "Piattaforma: altra" not in generic_item.remote_hearing_access_info
    assert generic_item.remote_hearing_platform == ""


def test_remote_hearing_merge_preserva_istruzione_pdf_su_piattaforma_generica():
    access_info = (
        "Istruzioni per acquisire il link udienza: depositare o comunicare una nota "
        "nel fascicolo telematico entro il 05/11/2026 con indirizzo e-mail per ricevere "
        "il link e numero di telefono mobile per eventuali difficoltà di collegamento."
    )

    merged = _merge_legal_hearing_understanding(
        {
            "remote_hearing": {
                "detected": True,
                "mode": "audiovisiva",
                "pdf_required": True,
                "access_info": [access_info],
            },
            "deadline_proposal": {
                "auto_create": True,
                "due_date": "2026-11-23",
                "deadline_kind": "udienza",
            },
        },
        {
            "hearings": [
                {
                    "date": "2026-11-23",
                    "time": "15:00",
                    "mode": "mista",
                    "platform": "altra",
                }
            ]
        },
    )

    assert merged["remote_hearing"]["access_info"] == [access_info]
    assert merged["deadline_proposal"]["remote_hearing"]["access_info"] == [access_info]
    assert merged["hearing_proposals"][0]["remote_hearing"]["access_info"] == [access_info]


def test_stessa_pec_materializza_tutte_le_udienze_in_scadenziario_e_agenda(tmp_path):
    from pct.scadenziario import GestioneScadenziario

    first_day = date.today() + timedelta(days=40)
    second_day = date.today() + timedelta(days=41)
    first_it = first_day.strftime("%d/%m/%Y")
    second_it = second_day.strftime("%d/%m/%Y")
    first_link = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_mattina/0"
    second_link = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_pomeriggio/0"
    first_context = f"Udienza del {first_it} ore 09:15 da remoto. Collegamento {first_link}"
    second_context = f"Udienza del {second_it} ore 14:30 da remoto. Collegamento {second_link}"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )
    parsed = {
        "headers": {"subject": "Decreto di fissazione di due udienze"},
        "body": {"text": f"{first_context}\n{second_context}", "href_urls": []},
        "procedural_profile": {"numero_rg": "1394/2026", "ufficio": "Tribunale"},
        "procedural_dates": [
            {
                "date": first_day.isoformat(),
                "time": "09:15",
                "label": "Udienza",
                "source": "decreto.pdf",
                "context": first_context,
            },
            {
                "date": second_day.isoformat(),
                "time": "14:30",
                "label": "Udienza",
                "source": "decreto.pdf",
                "context": second_context,
            },
        ],
    }
    report = {
        "event_type": "fissazione_udienza",
        "deadline_proposal": {
            "auto_create": True,
            "due_date": first_day.isoformat(),
            "deadline_kind": "udienza",
            "title": "Fissazione udienza",
            "source_event_type": "fissazione_udienza",
        },
    }

    result = repo.schedule_deadline_from_payload(
        "pec-due-udienze",
        parsed=parsed,
        report=report,
        message={"linked_fascicolo_id": "FASCICOLO-1"},
        actor="pytest",
    )

    assert result["ok"] is True
    assert result["hearing_count"] == 2
    assert result["hearing_scheduled"] == 2
    scadenze = GestioneScadenziario(str(scadenziario_db)).tutte(solo_aperte=False)
    assert {(row.data_scadenza, row.hearing_time) for row in scadenze} == {
        (first_day.isoformat(), "09:15"),
        (second_day.isoformat(), "14:30"),
    }
    assert {row.remote_hearing_url for row in scadenze} == {first_link, second_link}
    agenda_items = Agenda(str(agenda_db)).tutti()
    assert len(agenda_items) == 2
    assert {row.remote_hearing_url for row in agenda_items} == {first_link, second_link}


def test_schedule_deadline_persistito_materializza_tutte_le_udienze(tmp_path):
    from pct.agenda import Agenda
    from pct.scadenziario import GestioneScadenziario

    first_day = date.today() + timedelta(days=45)
    second_day = date.today() + timedelta(days=55)
    first_link = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_persistita_mattina/0"
    second_link = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_persistita_pomeriggio/0"
    msg = EmailMessage()
    msg["Subject"] = "Comunicazione di cancelleria: due udienze"
    msg["From"] = "cancelleria@civile.ptel.giustiziacert.it"
    msg["To"] = "studio@example.test"
    msg["Message-ID"] = "<due-udienze-persistite@iusentra.test>"
    msg.set_content(
        f"Udienza del {first_day.strftime('%d/%m/%Y')} ore 09:15 da remoto. Collegamento {first_link}\n"
        f"Udienza del {second_day.strftime('%d/%m/%Y')} ore 14:30 da remoto. Collegamento {second_link}"
    )
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )
    ingest = repo.ingest_mime(
        msg.as_bytes(policy=policy.SMTP),
        account_email="studio@example.test",
        folder="INBOX",
        imap_uid="uid-due-udienze-persistite",
    )
    repo.run_pending_jobs(limit=30, actor="pytest")

    result = repo.schedule_deadline(ingest["id"], actor="pytest")

    assert result["ok"] is True
    assert result["hearing_count"] == 2
    assert len(GestioneScadenziario(str(scadenziario_db)).tutte(solo_aperte=False)) == 2
    assert len([item for item in Agenda(str(agenda_db)).tutti() if not item.external_uid.startswith("PEC_RICEZIONE:")]) == 2


def test_multi_udienza_riordinata_e_arricchita_aggiorna_senza_duplicare(tmp_path):
    from pct.agenda import Agenda
    from pct.scadenziario import GestioneScadenziario

    first_day = date.today() + timedelta(days=65)
    second_day = date.today() + timedelta(days=75)
    first_link = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_stabile_mattina/0"
    second_link = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_stabile_pomeriggio/0"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )

    def parsed(with_links: bool, *, reverse: bool) -> dict[str, Any]:
        rows = [
            {
                "date": first_day.isoformat(),
                "raw_date": first_day.strftime("%d/%m/%Y"),
                "time": "09:15",
                "label": "Udienza",
                "source": "decreto.pdf",
                "context": (
                    f"Udienza del {first_day.strftime('%d/%m/%Y')} ore 09:15 da remoto"
                    f". Collegamento {first_link}" if with_links else
                    f"Udienza del {first_day.strftime('%d/%m/%Y')} ore 09:15 da remoto"
                ),
            },
            {
                "date": second_day.isoformat(),
                "raw_date": second_day.strftime("%d/%m/%Y"),
                "time": "14:30",
                "label": "Udienza",
                "source": "decreto.pdf",
                "context": (
                    f"Udienza del {second_day.strftime('%d/%m/%Y')} ore 14:30 da remoto"
                    f". Collegamento {second_link}" if with_links else
                    f"Udienza del {second_day.strftime('%d/%m/%Y')} ore 14:30 da remoto"
                ),
            },
        ]
        if reverse:
            rows.reverse()
        body = "\n".join(str(item["context"]) for item in rows)
        return {
            "headers": {"subject": "Due udienze da remoto"},
            "body": {"text": body},
            "procedural_dates": rows,
            "procedural_profile": {"numero_rg": "100/2026", "ufficio": "Tribunale"},
        }

    report = {
        "event_type": "fissazione_udienza",
        "deadline_proposal": {
            "auto_create": True,
            "due_date": first_day.isoformat(),
            "deadline_kind": "udienza",
            "title": "Fissazione udienza",
            "source_event_type": "fissazione_udienza",
        },
    }
    first = repo.schedule_deadline_from_payload(
        "pec-identita-stabile",
        parsed=parsed(False, reverse=False),
        report=report,
        message={"linked_fascicolo_id": "FASC-1"},
        actor="pytest",
    )
    first_ids = {item["deadline_id"] for item in first["hearing_results"]}

    second = repo.schedule_deadline_from_payload(
        "pec-identita-stabile",
        parsed=parsed(True, reverse=True),
        report=report,
        message={"linked_fascicolo_id": "FASC-1"},
        actor="pytest",
    )

    rows = GestioneScadenziario(str(scadenziario_db)).tutte(solo_aperte=False)
    assert len(rows) == 2
    assert {item.id for item in rows} == first_ids
    assert {item.remote_hearing_url for item in rows} == {first_link, second_link}
    agenda_rows = Agenda(str(agenda_db)).tutti()
    assert len(agenda_rows) == 2
    assert {item.remote_hearing_url for item in agenda_rows} == {first_link, second_link}
    assert all(item.get("already_exists") for item in second["hearing_results"])


def test_ricalcolo_senza_link_non_degrada_collegamento_agenda_verificato(tmp_path):
    from pct.agenda import Agenda

    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        agenda_db_path=agenda_db,
    )
    hearing_day = date.today() + timedelta(days=85)
    link = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_agenda_verificata/0"
    base_proposal = {
        "due_date": hearing_day.isoformat(),
        "event_time": "10:30",
        "deadline_kind": "udienza",
        "title": "Fissazione udienza",
        "source_event_type": "fissazione_udienza",
    }
    verified_remote = {
        "detected": True,
        "mode": "da remoto",
        "mode_unified": "remoto",
        "links": [{"url": link, "source": "decreto.pdf", "exact_match": True}],
        "times": ["10:30"],
    }
    first = repo._sync_pec_deadline_to_agenda(
        message_id="pec-agenda-preserva-link",
        title="Fissazione udienza",
        target_date=hearing_day.isoformat(),
        proposal={**base_proposal, "remote_hearing": verified_remote},
        report={"remote_hearing": verified_remote},
        linked_fascicolo_id="FASCICOLO-1",
        deadline_id="SCAD-1",
        actor="pytest",
    )
    assert first["ok"] is True

    missing_remote = {
        "detected": True,
        "mode": "da remoto",
        "mode_unified": "remoto",
        "pdf_required": True,
        "times": ["10:30"],
    }
    second = repo._sync_pec_deadline_to_agenda(
        message_id="pec-agenda-preserva-link",
        title="Fissazione udienza",
        target_date=hearing_day.isoformat(),
        proposal={**base_proposal, "remote_hearing": missing_remote},
        report={"remote_hearing": missing_remote},
        linked_fascicolo_id="FASCICOLO-DIVERSO",
        deadline_id="SCAD-1",
        actor="pytest",
    )

    assert second["agenda_id"] == first["agenda_id"]
    item = Agenda(str(agenda_db)).get(first["agenda_id"])
    assert item is not None
    assert item.id_fascicolo == "FASCICOLO-1"
    assert item.remote_hearing_url == link
    assert item.remote_hearing_verified is True


def test_pec_remote_hearing_clickable_pdf_link_arrives_in_scadenziario_and_agenda(tmp_path):
    from pct.agenda import Agenda, TipoAppuntamento
    from pct.scadenziario import GestioneScadenziario

    exact_link = "https://teams.microsoft.com/l/meetup-join/torino-3950?context=%7B%22Tid%22%3A%22abc%22%7D"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )
    msg = EmailMessage()
    msg["Subject"] = "POSTA CERTIFICATA: COMUNICAZIONE 3950/2026/LAV"
    msg["From"] = "Cancelleria <cancelleria@civile.ptel.giustiziacert.it>"
    msg["To"] = "studio@example.test"
    msg["Date"] = "Wed, 27 May 2026 12:01:37 +0200"
    msg["Message-ID"] = "<udienza-audiovisiva-clickable-scadenziario@example.test>"
    msg.set_content("Comunicazione di cancelleria: udienza con strumenti audiovisivi. Il link è nel PDF allegato.")
    msg.add_attachment(
        """
        <Comunicazione>
          <NumeroRuolo>3950/2026/LAV</NumeroRuolo>
          <Oggetto>FISSAZIONE UDIENZA DI DISCUSSIONE</Oggetto>
          <Contenuto><![CDATA[
          Descrizione: FISSATA UDIENZA DI DISCUSSIONE IL 13/01/2027 11:00 con strumenti audiovisivi
          ]]></Contenuto>
        </Comunicazione>
        """.encode("utf-8"),
        maintype="application",
        subtype="xml",
        filename="Comunicazione.xml",
    )
    msg.add_attachment(_zip_pdf_with_clickable_room_link(exact_link), maintype="application", subtype="zip", filename="20200029s.pdf.zip")

    ingest = repo.ingest_mime(msg.as_bytes(policy=policy.SMTP), account_email="studio@example.test", folder="INBOX", imap_uid="uid-clickable-link")
    repo.run_pending_jobs(limit=30, actor="pytest")
    scheduled = repo.schedule_deadline(ingest["id"], actor="pytest")

    assert scheduled["ok"] is True
    scadenze = GestioneScadenziario(str(scadenziario_db)).tutte(solo_aperte=False)
    assert sorted(row.deadline_profile_code for row in scadenze) == ["LAV_416_COSTITUZIONE", "PEC_AUTO_PRESIDIO"]
    udienza = next(row for row in scadenze if row.deadline_profile_code == "PEC_AUTO_PRESIDIO")
    costituzione = next(row for row in scadenze if row.deadline_profile_code == "LAV_416_COSTITUZIONE")
    assert costituzione.stato.value == "BOZZA"
    assert udienza.remote_hearing_url == exact_link
    assert udienza.remote_hearing_pdf_required is False
    assert "Link udienza audiovisiva: da acquisire" not in udienza.note
    assert exact_link in udienza.note
    agenda = Agenda(str(agenda_db))
    receipt_items = [item for item in agenda.tutti() if item.external_uid.startswith("PEC_RICEZIONE:")]
    assert len(receipt_items) == 1
    assert receipt_items[0].data_ora[:10] == "2026-05-27"
    agenda_items = [item for item in agenda.tutti() if item.tipo == TipoAppuntamento.UDIENZA]
    assert len(agenda_items) == 1
    assert exact_link in agenda_items[0].note
    assert agenda_items[0].luogo == "Udienza da remoto"

    agenda.aggiungi(
        titolo=f"Presidio PEC - {udienza.titolo}",
        tipo=TipoAppuntamento.SCADENZA,
        data_ora="2027-01-13T09:00:00",
        durata_minuti=30,
        luogo="Agenda studio",
        allow_overlap=True,
        note=f"PEC_AUDIT:{ingest['id']}\nLink udienza audiovisiva: da acquisire dal PDF allegato.",
        external_source_url=f"/api/pec/messages/{ingest['id']}",
    )

    enriched = repo.enrich_deadlines_with_remote_hearing_links(actor="pytest")

    assert enriched["agenda_updated"] >= 1
    synced_items = [item for item in Agenda(str(agenda_db)).tutti() if ingest["id"] in item.note or item.external_source_url.endswith(ingest["id"])]
    synced_items = [item for item in synced_items if not item.external_uid.startswith("PEC_RICEZIONE:")]
    assert len(synced_items) == 1
    assert all(exact_link in item.note for item in synced_items)
    assert all("da acquisire" not in item.note.lower() for item in synced_items)
    assert all(item.luogo == "Udienza da remoto" for item in synced_items)


def test_remote_hearing_existing_deadline_note_replaces_pdf_pending_marker():
    exact_link = "https://teams.microsoft.com/l/meetup-join/torino-3950?context=%7B%22Tid%22%3A%22abc%22%7D"
    report = build_validation_report(
        {
            "headers": {"subject": "POSTA CERTIFICATA: COMUNICAZIONE 3950/2026/LAV"},
            "body": {"text": "FISSATA UDIENZA DI DISCUSSIONE IL 13/01/2027 11:00 con strumenti audiovisivi"},
        },
        [
            {
                "filename": "20200029s.pdf.zip",
                "content_type": "application/zip",
                "classification": "daticert",
                "ocr_text": f"Link PDF cliccabile: {exact_link}",
            }
        ],
    )
    proposal = report["deadline_proposal"]
    existing = SimpleNamespace(
        note=(
            "PEC_AUDIT:pec_d7fae2948d6434cc67254b37\n"
            "Udienza da remoto: audiovisiva\n"
            "Orario collegamento: 13/01/2027 ore 11:00\n"
            "Link udienza audiovisiva: da acquisire dal PDF allegato.\n"
            "Fonte: pipeline PEC audit-grade."
        ),
        remote_hearing_pdf_required=True,
        remote_hearing_url="",
        remote_hearing_source="",
        remote_hearing_verified=False,
        remote_hearing_integrity="",
        tipo="ADEMPIMENTO",
    )

    updates = _remote_hearing_updates_for_existing(
        existing,
        _remote_hearing_deadline_extra(report, proposal),
        _remote_hearing_note_lines(report, proposal),
    )

    assert updates["remote_hearing_url"] == exact_link
    assert updates["remote_hearing_pdf_required"] is False
    assert exact_link in updates["note"]
    assert "da acquisire" not in updates["note"].lower()
    assert updates["note"].count("Link udienza audiovisiva:") == 1


def test_remote_hearing_existing_deadline_acquisisce_istruzioni_link_senza_url():
    access_info = (
        "Istruzioni per acquisire il link udienza: depositare o comunicare una nota "
        "nel fascicolo telematico entro il 05/11/2026 con indirizzo e-mail per "
        "ricevere il link e numero di telefono mobile per eventuali difficoltà di collegamento."
    )
    existing = SimpleNamespace(
        note=(
            "PEC_AUDIT:pec_8b3a89aa0c4773af14b01fac\n"
            "Modalità udienza: Da remoto\n"
            "Link udienza audiovisiva: da acquisire dal PDF allegato.\n"
            "Istruzioni accesso udienza: Piattaforma: altra\n"
            "Fonte: pipeline PEC audit-grade."
        ),
        tipo="ADEMPIMENTO",
        hearing_mode="remoto",
        hearing_mode_source="Decreto fissazione udienza.pdf",
        hearing_time="15:00",
        remote_hearing_detected=True,
        remote_hearing_mode="audiovisiva",
        remote_hearing_url="",
        remote_hearing_source="",
        remote_hearing_verified=False,
        remote_hearing_integrity="",
        remote_hearing_time="23/11/2026 ore 15:00",
        remote_hearing_platform="altra",
        remote_hearing_meeting_id="",
        remote_hearing_passcode="",
        remote_hearing_access_info="Piattaforma: altra",
        remote_hearing_evidence_json="[]",
        remote_hearing_pdf_required=False,
    )
    extra = {
        "hearing_mode": "remoto",
        "hearing_mode_source": "Decreto fissazione udienza.pdf",
        "hearing_time": "15:00",
        "remote_hearing_detected": True,
        "remote_hearing_mode": "audiovisiva",
        "remote_hearing_url": "",
        "remote_hearing_source": "",
        "remote_hearing_verified": False,
        "remote_hearing_integrity": "",
        "remote_hearing_time": "23/11/2026 ore 15:00",
        "remote_hearing_platform": "altra",
        "remote_hearing_meeting_id": "",
        "remote_hearing_passcode": "",
        "remote_hearing_access_info": access_info,
        "remote_hearing_evidence_json": '[{"source":"2141414s.pdf.zip"}]',
        "remote_hearing_pdf_required": True,
    }
    note_lines = [
        "Modalità udienza: Da remoto",
        "Fonte modalità udienza: Decreto fissazione udienza.pdf",
        "Udienza da remoto: audiovisiva",
        "Orario collegamento: 15:00",
        "Link udienza audiovisiva: da acquisire dal PDF allegato.",
        f"Istruzioni accesso udienza: {access_info}",
    ]

    updates = _remote_hearing_updates_for_existing(existing, extra, note_lines)

    assert updates.get("remote_hearing_access_info", access_info) == access_info
    assert updates["remote_hearing_pdf_required"] is True
    assert "Istruzioni per acquisire il link udienza" in updates["note"]
    assert "Piattaforma: altra" not in updates["note"]


def test_remote_hearing_existing_deadline_pulisce_piattaforma_generica_gia_arricchita():
    access_info = (
        "Istruzioni per acquisire il link udienza: depositare o comunicare una nota "
        "nel fascicolo telematico entro il 05/11/2026 con indirizzo e-mail per "
        "ricevere il link e numero di telefono mobile per eventuali difficoltà di collegamento."
    )
    existing = SimpleNamespace(
        note=(
            "PEC_AUDIT:pec_8b3a89aa0c4773af14b01fac\n"
            "Modalità udienza: Mista: in presenza e da remoto\n"
            "Link udienza audiovisiva: da acquisire dal PDF allegato.\n"
            f"Istruzioni accesso udienza: {access_info}\n"
            "Istruzioni accesso udienza: Piattaforma: altra"
        ),
        tipo="UDIENZA",
        hearing_mode="mista",
        hearing_mode_source="Corpo PEC",
        hearing_time="15:00",
        remote_hearing_detected=True,
        remote_hearing_mode="mista",
        remote_hearing_url="",
        remote_hearing_source="",
        remote_hearing_verified=False,
        remote_hearing_integrity="",
        remote_hearing_time="15:00",
        remote_hearing_platform="altra",
        remote_hearing_meeting_id="",
        remote_hearing_passcode="",
        remote_hearing_access_info=access_info,
        remote_hearing_evidence_json="[]",
        remote_hearing_pdf_required=True,
    )
    extra = {
        "hearing_mode": "mista",
        "remote_hearing_detected": True,
        "remote_hearing_mode": "mista",
        "remote_hearing_time": "15:00",
        "remote_hearing_platform": "altra",
        "remote_hearing_access_info": "Piattaforma: altra",
        "remote_hearing_pdf_required": True,
    }
    note_lines = [
        "Modalità udienza: Mista: in presenza e da remoto",
        "Udienza da remoto: mista",
        "Orario collegamento: 15:00",
        "Link udienza audiovisiva: da acquisire dal PDF allegato.",
        "Istruzioni accesso udienza: Piattaforma: altra",
    ]

    updates = _remote_hearing_updates_for_existing(existing, extra, note_lines)

    assert updates["remote_hearing_platform"] == ""
    assert updates.get("remote_hearing_access_info", access_info) == access_info
    assert "Istruzioni per acquisire il link udienza" in updates["note"]
    assert "Piattaforma: altra" not in updates["note"]


def test_udienza_in_presenza_persistita_senza_campi_remoti_fittizi():
    report = {
        "remote_hearing": {
            "detected": False,
            "hearing_detected": True,
            "mode": "in presenza",
            "mode_unified": "presenza",
            "times": ["20/10/2026 ore 09:30"],
            "hearing_sources": ["Decreto fissazione udienza.pdf"],
        }
    }
    proposal = {"event_time": "09:30"}

    extra = _remote_hearing_deadline_extra(report, proposal)
    note_lines = _remote_hearing_note_lines(report, proposal)

    assert extra["hearing_mode"] == "presenza"
    assert extra["hearing_mode_source"] == "Decreto fissazione udienza.pdf"
    assert extra["hearing_time"] == "09:30"
    assert extra["remote_hearing_detected"] is False
    assert "Modalità udienza: In presenza" in note_lines
    assert "Orario udienza: 09:30" in note_lines
    assert not any(line.startswith("Udienza da remoto:") for line in note_lines)

    existing = SimpleNamespace(
        note="PEC_AUDIT:presenza",
        tipo="ADEMPIMENTO",
        hearing_mode="",
        hearing_mode_source="",
        hearing_time="",
        remote_hearing_detected=False,
        remote_hearing_mode="",
        remote_hearing_url="",
        remote_hearing_source="",
        remote_hearing_verified=False,
        remote_hearing_integrity="",
        remote_hearing_time="",
        remote_hearing_access_info="",
        remote_hearing_pdf_required=False,
    )
    updates = _remote_hearing_updates_for_existing(existing, extra, note_lines)

    assert updates["hearing_mode"] == "presenza"
    assert updates["hearing_mode_source"] == "Decreto fissazione udienza.pdf"
    assert updates["hearing_time"] == "09:30"
    assert updates["tipo"] == "UDIENZA"
    assert "Modalità udienza: In presenza" in updates["note"]


def test_presidio_arricchisce_scadenza_esistente_con_modalita_in_presenza(tmp_path):
    from pct.agenda import Agenda
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.scadenziario import GestioneScadenziario, TipoTermine
    from pct.storage import StudioDB

    hearing_day = date.today() + timedelta(days=35)
    hearing_it = hearing_day.strftime("%d/%m/%Y")
    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    fascicolo = fascicoli.nuovo(
        "Udienza in presenza",
        TipoFascicolo.CIVILE,
        numero_rg="1777",
        anno_rg=2026,
    )
    fascicoli.aggiungi_documento(
        fascicolo.id,
        "Decreto fissazione udienza.txt",
        TipoDocumento.DECRETO,
        f"Il giudice fissa l'udienza in presenza per il {hearing_it} alle ore 09:30 in aula 3.".encode("utf-8"),
    )
    existing = GestioneScadenziario(str(scadenziario_db), studio_db=studio_db).nuova(
        "Udienza già registrata",
        TipoTermine.UDIENZA,
        hearing_day.isoformat(),
        id_fascicolo=fascicolo.id,
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )

    report = repo.recover_missing_hearings_from_fascicolo_documents(limit=5, actor="scheduler")

    assert report["already_presided"] == 1
    assert report["scheduled"] == 0
    enriched = GestioneScadenziario(str(scadenziario_db), studio_db=studio_db).get(existing.id)
    assert enriched.hearing_mode == "presenza"
    assert enriched.hearing_time == "09:30"
    assert "Modalità udienza: In presenza" in enriched.note
    agenda_items = Agenda(str(agenda_db), studio_db=studio_db).tutti()
    assert len(agenda_items) == 1
    assert agenda_items[0].luogo == "Udienza in presenza"


def test_arricchimento_udienza_non_cancella_modalita_e_non_alterna_la_fonte():
    from types import SimpleNamespace

    existing = SimpleNamespace(
        tipo="UDIENZA",
        hearing_mode="note_scritte",
        hearing_mode_source="Decreto A.pdf",
        hearing_time="09:30",
        note="Modalità udienza: Trattazione scritta\nFonte modalità udienza: Decreto A.pdf\nOrario udienza: 09:30",
        remote_hearing_detected=False,
        remote_hearing_mode="",
        remote_hearing_url="",
        remote_hearing_source="",
        remote_hearing_verified=False,
        remote_hearing_integrity="",
        remote_hearing_time="",
        remote_hearing_access_info="",
        remote_hearing_pdf_required=False,
    )
    no_hearing_evidence = {
        "hearing_mode": "",
        "hearing_mode_source": "",
        "hearing_time": "",
        "remote_hearing_detected": False,
    }

    assert _remote_hearing_updates_for_existing(existing, no_hearing_evidence, []) == {}

    same_hearing_from_duplicate = {
        **no_hearing_evidence,
        "hearing_mode": "note_scritte",
        "hearing_mode_source": "Decreto B.pdf",
        "hearing_time": "",
    }
    duplicate_note_lines = [
        "Modalità udienza: Trattazione scritta",
        "Fonte modalità udienza: Decreto B.pdf",
    ]

    assert _remote_hearing_updates_for_existing(existing, same_hearing_from_duplicate, duplicate_note_lines) == {}

    remote_url = "https://teams.microsoft.com/meet/123456789"
    remote_existing = SimpleNamespace(
        tipo="UDIENZA",
        hearing_mode="mista",
        hearing_mode_source="Oggetto PEC",
        hearing_time="10:15",
        note=(
            "Modalità udienza: Mista: in presenza e da remoto\n"
            "Fonte modalità udienza: Oggetto PEC\n"
            "Udienza da remoto: audiovisiva\n"
            "Orario collegamento: 10:15\n"
            f"Link udienza audiovisiva: {remote_url}\n"
            "Fonte link udienza: Decreto originale.pdf\n"
            "Verifica link udienza: identico alla fonte letta."
        ),
        remote_hearing_detected=True,
        remote_hearing_mode="audiovisiva",
        remote_hearing_url=remote_url,
        remote_hearing_source="Decreto originale.pdf",
        remote_hearing_verified=True,
        remote_hearing_integrity="exact",
        remote_hearing_time="17/06/2027 ore 10:15",
        remote_hearing_access_info="",
        remote_hearing_pdf_required=False,
    )
    duplicate_remote = {
        "hearing_mode": "mista",
        "hearing_mode_source": "Oggetto PEC",
        "hearing_time": "10:15",
        "remote_hearing_detected": True,
        "remote_hearing_mode": "audiovisiva",
        "remote_hearing_url": remote_url,
        "remote_hearing_source": "Decreto duplicato.pdf",
        "remote_hearing_verified": True,
        "remote_hearing_integrity": "exact",
        "remote_hearing_time": "17/06/2027 ore 10:15",
        "remote_hearing_access_info": "",
        "remote_hearing_pdf_required": False,
    }
    duplicate_remote_lines = [
        "Modalità udienza: Mista: in presenza e da remoto",
        "Fonte modalità udienza: Oggetto PEC",
        "Udienza da remoto: audiovisiva",
        "Orario collegamento: 10:15",
        f"Link udienza audiovisiva: {remote_url}",
        "Fonte link udienza: Decreto duplicato.pdf",
        "Verifica link udienza: identico alla fonte letta.",
    ]

    assert _remote_hearing_updates_for_existing(remote_existing, duplicate_remote, duplicate_remote_lines) == {}


def test_arricchimento_udienza_sostituisce_atomicamente_un_link_verificato_piu_recente():
    old_url = "https://teams.microsoft.com/meet/old-room"
    new_url = "https://teams.microsoft.com/meet/new-room"
    existing = SimpleNamespace(
        tipo="UDIENZA",
        hearing_mode="remoto",
        hearing_mode_source="Decreto precedente.pdf",
        hearing_time="09:00",
        note=(
            "Modalità udienza: Da remoto\n"
            f"Link udienza audiovisiva: {old_url}\n"
            "Fonte link udienza: Decreto precedente.pdf\n"
            "Verifica link udienza: identico alla fonte letta."
        ),
        remote_hearing_detected=True,
        remote_hearing_mode="audiovisiva",
        remote_hearing_url=old_url,
        remote_hearing_source="Decreto precedente.pdf",
        remote_hearing_verified=True,
        remote_hearing_integrity="exact",
        remote_hearing_time="09:00",
        remote_hearing_platform="Microsoft Teams",
        remote_hearing_meeting_id="old-id",
        remote_hearing_passcode="old-code",
        remote_hearing_access_info="Vecchie istruzioni",
        remote_hearing_evidence_json="[]",
        remote_hearing_pdf_required=False,
    )
    extra = {
        "hearing_mode": "remoto",
        "hearing_mode_source": "Decreto aggiornato.pdf",
        "hearing_time": "10:30",
        "remote_hearing_detected": True,
        "remote_hearing_mode": "audiovisiva",
        "remote_hearing_url": new_url,
        "remote_hearing_source": "Decreto aggiornato.pdf",
        "remote_hearing_verified": True,
        "remote_hearing_integrity": "exact",
        "remote_hearing_time": "10:30",
        "remote_hearing_platform": "Microsoft Teams",
        "remote_hearing_meeting_id": "new-id",
        "remote_hearing_passcode": "new-code",
        "remote_hearing_access_info": "Collegarsi dieci minuti prima.",
        "remote_hearing_evidence_json": '[{"source":"Decreto aggiornato.pdf"}]',
        "remote_hearing_pdf_required": False,
    }
    note_lines = [
        "Modalità udienza: Da remoto",
        "Orario collegamento: 10:30",
        f"Link udienza audiovisiva: {new_url}",
        "Fonte link udienza: Decreto aggiornato.pdf",
        "Verifica link udienza: identico alla fonte letta.",
        "Istruzioni accesso udienza: Collegarsi dieci minuti prima.",
    ]

    updates = _remote_hearing_updates_for_existing(existing, extra, note_lines)

    assert updates["remote_hearing_url"] == new_url
    assert updates["remote_hearing_source"] == "Decreto aggiornato.pdf"
    assert updates["remote_hearing_meeting_id"] == "new-id"
    assert updates["remote_hearing_passcode"] == "new-code"
    assert old_url not in updates["note"]
    assert new_url in updates["note"]


def test_identita_presidio_documentale_distingue_due_udienze_nello_stesso_giorno():
    first = {
        "date": "2027-02-10",
        "label": "udienza",
        "source": "decreto.pdf",
        "context": "Udienza del 10/02/2027 alle ore 09:00.",
        "time": "09:00",
    }
    second = {
        **first,
        "context": "Udienza del 10/02/2027 alle ore 11:30.",
        "time": "11:30",
    }
    first_discriminator = _document_presidio_candidate_discriminator(first)
    second_discriminator = _document_presidio_candidate_discriminator(second)

    assert first_discriminator != second_discriminator
    assert _document_presidio_message_id(
        fascicolo_id="FASC-1",
        document_id="DOC-1",
        kind="udienza",
        date_value="2027-02-10",
        discriminator=first_discriminator,
    ) != _document_presidio_message_id(
        fascicolo_id="FASC-1",
        document_id="DOC-1",
        kind="udienza",
        date_value="2027-02-10",
        discriminator=second_discriminator,
    )


def test_identita_presidio_documentale_non_cambia_con_ocr_contesto_o_confidenza():
    first = {
        "date": "2027-02-10",
        "label": "udienza",
        "source": "decreto.pdf",
        "context": "Udienza del 10/02/2027 alle ore 09:00.",
        "time": "09:00",
        "confidence": 0.74,
    }
    enriched = {
        **first,
        "source": "OCR migliorato: decreto.pdf",
        "context": "Il Giudice fissa l'udienza del 10/02/2027 alle ore 09:00 in presenza.",
        "confidence": 0.98,
    }

    assert _document_presidio_candidate_discriminator(first) == _document_presidio_candidate_discriminator(enriched)


def test_estrazione_preserva_due_udienze_nello_stesso_giorno_con_orari_diversi():
    candidates = extract_procedural_dates(
        {
            "decreto.pdf": (
                "Udienza fissata per il 10/02/2027 alle ore 09:00.\n"
                "Udienza di discussione fissata per il 10/02/2027 alle ore 11:30."
            )
        }
    )
    hearings = [
        item
        for item in candidates
        if str(item.get("label") or "").casefold() == "udienza"
        and item.get("date") == "2027-02-10"
    ]

    assert {item["time"] for item in hearings} == {"09:00", "11:30"}


def test_nome_documento_non_duplica_la_stessa_udienza_letta_nel_testo():
    candidates = extract_procedural_dates(
        {
            "Decreto udienza 10.02.2027.pdf": (
                "Il giudice fissa l'udienza per il 10/02/2027 alle ore 09:00."
            )
        }
    )

    hearings = [
        item
        for item in candidates
        if item.get("date") == "2027-02-10"
        and str(item.get("label") or "").casefold() == "udienza"
    ]

    assert len(hearings) == 1
    assert hearings[0]["time"] == "09:00"


def test_due_udienze_nello_stesso_documento_non_si_scambiano_i_link():
    first_link = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_mattina/0"
    second_link = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_pomeriggio/0"
    text = (
        f"Udienza del 10/02/2027 ore 09:00. Collegamento {first_link}\n"
        f"Udienza del 10/02/2027 ore 11:30. Collegamento {second_link}"
    )
    remote = build_remote_hearing_profile(
        {
            "headers": {"subject": "Due udienze da remoto"},
            "body": {"text": text},
            "procedural_profile": {},
        },
        [],
    )
    first = _remote_hearing_for_procedural_candidate(
        remote,
        {
            "date": "2027-02-10",
            "raw_date": "10/02/2027",
            "time": "09:00",
            "source": "decreto.pdf",
        },
        kind="udienza",
        document_text=text,
        group_size=2,
    )
    second = _remote_hearing_for_procedural_candidate(
        remote,
        {
            "date": "2027-02-10",
            "raw_date": "10/02/2027",
            "time": "11:30",
            "source": "decreto.pdf",
        },
        kind="udienza",
        document_text=text,
        group_size=2,
    )

    assert [item["url"] for item in first["links"]] == [first_link]
    assert [item["url"] for item in second["links"]] == [second_link]


def test_due_udienze_con_date_diverse_nello_stesso_documento_non_si_scambiano_i_link():
    first_link = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_prima_data/0"
    second_link = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_seconda_data/0"
    text = (
        f"Udienza del 10/02/2027 ore 09:00. Collegamento {first_link}\n"
        f"Udienza del 18/03/2027 ore 11:30. Collegamento {second_link}"
    )
    remote = build_remote_hearing_profile(
        {"headers": {"subject": "Due udienze"}, "body": {"text": text}, "procedural_profile": {}},
        [],
    )
    first = _remote_hearing_for_procedural_candidate(
        remote,
        {"date": "2027-02-10", "raw_date": "10/02/2027", "time": "09:00", "source": "decreto.pdf"},
        kind="udienza",
        document_text=text,
        group_size=2,
    )
    second = _remote_hearing_for_procedural_candidate(
        remote,
        {"date": "2027-03-18", "raw_date": "18/03/2027", "time": "11:30", "source": "decreto.pdf"},
        kind="udienza",
        document_text=text,
        group_size=2,
    )

    assert [item["url"] for item in first["links"]] == [first_link]
    assert [item["url"] for item in second["links"]] == [second_link]


def test_presidio_documentale_migra_identita_legacy_senza_creare_duplicati(tmp_path):
    from pct.scadenziario import GestioneScadenziario, TipoTermine

    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    manager = GestioneScadenziario(str(scadenziario_db))
    legacy_id = _document_presidio_message_id(
        fascicolo_id="FASC-1",
        document_id="DOC-1",
        kind="udienza",
        date_value="2027-02-10",
    )
    current_id = _document_presidio_message_id(
        fascicolo_id="FASC-1",
        document_id="DOC-1",
        kind="udienza",
        date_value="2027-02-10",
        discriminator="1234567890abcdef",
    )
    manager.nuova(
        titolo="Fissazione udienza",
        tipo=TipoTermine.UDIENZA,
        data_scadenza="2027-02-10",
        id_fascicolo="FASC-1",
        note=f"PEC_AUDIT:{legacy_id}",
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        scadenziario_db_path=scadenziario_db,
    )

    existing = repo._document_presidio_existing_deadline(
        fascicolo_id="FASC-1",
        target_date="2027-02-10",
        kind="udienza",
        message_id=current_id,
        legacy_message_id=legacy_id,
        allow_date_fallback=False,
    )
    repo._document_presidio_enrich_existing_deadline(
        existing_deadline=existing,
        message_id=current_id,
        fascicolo_id="FASC-1",
        proposal={
            "due_date": "2027-02-10",
            "event_time": "09:00",
            "deadline_kind": "udienza",
            "title": "Fissazione udienza",
        },
        report_payload={},
        actor="pytest",
    )

    rows = GestioneScadenziario(str(scadenziario_db)).tutte(solo_aperte=False)
    assert len(rows) == 1
    assert f"PEC_AUDIT:{legacy_id}" in rows[0].note.splitlines()
    assert f"PEC_AUDIT:{current_id}" in rows[0].note.splitlines()


def test_presidio_documentale_riusa_scadenza_equivalente_anche_con_marker_diverso(tmp_path):
    from pct.scadenziario import GestioneScadenziario, TipoTermine

    due_day = (date.today() + timedelta(days=40)).isoformat()
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    manager = GestioneScadenziario(str(scadenziario_db))
    old_id = _document_presidio_message_id(
        fascicolo_id="FASC-1",
        document_id="DOC-OLD",
        kind="termine",
        date_value=due_day,
        discriminator="aaaaaaaaaaaaaaaa",
    )
    manager.nuova(
        titolo=f"Deposito note scritte 127-ter - {due_day}",
        tipo=TipoTermine.ADEMPIMENTO,
        data_scadenza=due_day,
        id_fascicolo="FASC-1",
        note=f"PEC_AUDIT:{old_id}\nFonte: documento fascicolo indicizzato da Lex AI.",
        source_event_type="fascicolo_documenti_audit",
    )
    new_id = _document_presidio_message_id(
        fascicolo_id="FASC-1",
        document_id="DOC-NEW",
        kind="termine",
        date_value=due_day,
        discriminator="bbbbbbbbbbbbbbbb",
    )
    proposal = {
        "due_date": due_day,
        "deadline_kind": "termine",
        "title": f"Deposito note scritte 127-ter - {due_day}",
        "reason": "Attività per l'avvocato: deposito note scritte ex art. 127-ter.",
        "source_event_type": "fascicolo_documenti_audit",
    }
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        scadenziario_db_path=scadenziario_db,
    )

    existing = repo._document_presidio_existing_deadline(
        fascicolo_id="FASC-1",
        target_date=due_day,
        kind="termine",
        message_id=new_id,
        title=proposal["title"],
        proposal=proposal,
        report_payload={"event_type": "fascicolo_documenti_audit"},
    )
    repo._document_presidio_enrich_existing_deadline(
        existing_deadline=existing,
        message_id=new_id,
        fascicolo_id="FASC-1",
        proposal=proposal,
        report_payload={"event_type": "fascicolo_documenti_audit"},
        actor="pytest",
    )

    rows = GestioneScadenziario(str(scadenziario_db)).tutte(solo_aperte=False)
    assert len(rows) == 1
    assert existing["matched_identity"] == "operational"
    assert f"PEC_AUDIT:{old_id}" in rows[0].note.splitlines()
    assert f"PEC_AUDIT:{new_id}" in rows[0].note.splitlines()


def test_presidio_documentale_annulla_solo_derivato_escluso_con_audit(tmp_path):
    from pct.scadenziario import GestioneScadenziario, StatoTermine, TipoTermine

    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    manager = GestioneScadenziario(str(scadenziario_db))
    marker_id = _document_presidio_message_id(
        fascicolo_id="FASC-1",
        document_id="RICORSO-1",
        kind="termine",
        date_value="2026-08-31",
    )
    created = manager.nuova(
        titolo="Attività processuale da presidiare",
        tipo=TipoTermine.ADEMPIMENTO,
        data_scadenza="2026-08-31",
        id_fascicolo="FASC-1",
        note=f"PEC_AUDIT:{marker_id}",
    )
    unrelated = manager.nuova(
        titolo="Deposito memoria",
        tipo=TipoTermine.DEPOSITO_MEMORIA,
        data_scadenza="2026-08-31",
        id_fascicolo="FASC-1",
        note="Inserimento manuale studio",
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        scadenziario_db_path=scadenziario_db,
    )

    result = repo._reconcile_document_presidio_deadlines(
        fascicolo_id="FASC-1",
        document_id="RICORSO-1",
        message_ids={marker_id},
        actor="pytest",
        reason="atto_di_parte_non_genera_adempimento_automatico",
    )

    rows = {item.id: item for item in GestioneScadenziario(str(scadenziario_db)).tutte(solo_aperte=False)}
    assert result["cancelled"] == 1
    assert rows[created.id].stato == StatoTermine.ANNULLATO
    assert "atto_di_parte_non_genera_adempimento_automatico" in rows[created.id].note
    assert rows[unrelated.id].stato == StatoTermine.APERTO
    with repo.connect() as conn:
        audit = conn.execute(
            "SELECT payload_json FROM pec_audit_log WHERE action='pec.document_presidio.reconciled'"
        ).fetchone()
    assert audit is not None


def test_refresh_validation_reports_repairs_clickable_pdf_link_for_existing_remote_hearing(tmp_path):
    exact_link = "https://teams.microsoft.com/l/meetup-join/torino-3950?context=%7B%22Tid%22%3A%22abc%22%7D"
    repo = PecAuditRepository(tmp_path / "pec_audit.sqlite", tenant_id="default")
    msg = EmailMessage()
    msg["Subject"] = "POSTA CERTIFICATA: COMUNICAZIONE 3950/2026/LAV"
    msg["From"] = "Cancelleria <cancelleria@civile.ptel.giustiziacert.it>"
    msg["To"] = "studio@example.test"
    msg["Date"] = "Wed, 27 May 2026 12:01:37 +0200"
    msg["Message-ID"] = "<udienza-audiovisiva-clickable-refresh@example.test>"
    msg.set_content("Comunicazione di cancelleria: udienza con strumenti audiovisivi. Il link è nel PDF allegato.")
    msg.add_attachment(
        """
        <Comunicazione>
          <NumeroRuolo>3950/2026/LAV</NumeroRuolo>
          <Oggetto>FISSAZIONE UDIENZA DI DISCUSSIONE</Oggetto>
          <Contenuto><![CDATA[
          Descrizione: FISSATA UDIENZA DI DISCUSSIONE IL 13/01/2027 11:00 con strumenti audiovisivi
          ]]></Contenuto>
        </Comunicazione>
        """.encode("utf-8"),
        maintype="application",
        subtype="xml",
        filename="Comunicazione.xml",
    )
    msg.add_attachment(_zip_pdf_with_clickable_room_link(exact_link), maintype="application", subtype="zip", filename="20200029s.pdf.zip")
    ingest = repo.ingest_mime(msg.as_bytes(policy=policy.SMTP), account_email="studio@example.test", folder="INBOX", imap_uid="uid-clickable-refresh")
    repo.run_pending_jobs(limit=30, actor="pytest")

    with repo.connect() as conn:
        parsed_row = repo.latest_parsed_row(conn, ingest["id"])
        assert parsed_row is not None
        conn.execute(
            """
            UPDATE pec_attachments
            SET ocr_text=?, ocr_coverage=?
            WHERE message_id=? AND filename=?
            """,
            (
                "RGL n. 3950/2026. Udienza con strumenti audiovisivi. "
                "Collegamento alla stanza virtuale: STANZA VIRTUALE DOTT. NICOLA TRITTA.",
                0.5,
                ingest["id"],
                "20200029s.pdf.zip",
            ),
        )
        stale_report = {
            "event_type": "comunicazione_cancelleria",
            "severity": "warning",
            "procedural_profile": {
                "remote_hearing": {
                    "detected": True,
                    "mode": "audiovisiva",
                    "pdf_required": True,
                    "pdf_sources": ["20200029s.pdf.zip"],
                }
            },
            "remote_hearing": {
                "detected": True,
                "mode": "audiovisiva",
                "pdf_required": True,
                "pdf_sources": ["20200029s.pdf.zip"],
            },
            "deadline_proposal": {
                "auto_create": True,
                "due_date": "2027-01-13",
                "title": "Fissazione udienza di discussione - 13/01/2027 - RG 3950/2026",
                "remote_hearing": {
                    "detected": True,
                    "mode": "audiovisiva",
                    "pdf_required": True,
                    "pdf_sources": ["20200029s.pdf.zip"],
                },
            },
        }
        repo._insert_validation_report(
            conn,
            message_id=ingest["id"],
            parsed_version_id=str(parsed_row["id"]),
            report=stale_report,
            actor="pytest",
        )
        assert repo.latest_report(conn, ingest["id"])["remote_hearing"]["pdf_required"] is True

    refreshed = repo.refresh_validation_reports(actor="pytest")

    assert refreshed["ok"] is True
    detail = repo.get_message_detail(ingest["id"])
    remote = detail["validation_report"]["procedural_profile"]["remote_hearing"]
    assert remote["pdf_required"] is False
    assert remote["links"][0]["url"] == exact_link
    zip_row = next(item for item in detail["attachments"] if item["filename"] == "20200029s.pdf.zip")
    assert exact_link in zip_row["ocr_text"]


def test_refresh_validation_reports_rewrites_stale_remote_hearing_report(tmp_path):
    exact_link = "https://teams.microsoft.com/l/meetup-join/udienza-1263"
    repo = PecAuditRepository(tmp_path / "pec_audit.sqlite", tenant_id="default")
    msg = EmailMessage()
    msg["Subject"] = "FISSAZIONE UDIENZA DI DISCUSSIONE"
    msg["From"] = "Cancelleria <cancelleria@civile.ptel.giustiziacert.it>"
    msg["To"] = "studio@example.test"
    msg["Date"] = "Tue, 26 May 2026 15:09:00 +0200"
    msg["Message-ID"] = "<udienza-refresh@example.test>"
    msg.set_content("Udienza con strumenti audiovisivi. Link nel PDF.")
    msg.add_attachment(_zip_pdf_with_link(exact_link), maintype="application", subtype="zip", filename="13744017s.pdf.zip")
    ingest = repo.ingest_mime(msg.as_bytes(policy=policy.SMTP), account_email="studio@example.test", folder="INBOX", imap_uid="uid-refresh")
    repo.run_pending_jobs(limit=30, actor="pytest")

    with repo.connect() as conn:
        parsed_row = repo.latest_parsed_row(conn, ingest["id"])
        assert parsed_row is not None
        stale = {
            "event_type": "comunicazione_cancelleria",
            "severity": "warning",
            "issues": [],
            "procedural_profile": {
                "remote_hearing": {
                    "detected": True,
                    "links": [{"url": "http://pst.giustizia.it/", "source": "Corpo PEC", "exact_match": True}],
                }
            },
            "remote_hearing": {
                "detected": True,
                "links": [{"url": "http://pst.giustizia.it/", "source": "Corpo PEC", "exact_match": True}],
            },
            "deadline_proposal": {"auto_create": False, "remote_hearing": {}},
        }
        repo._insert_validation_report(
            conn,
            message_id=ingest["id"],
            parsed_version_id=str(parsed_row["id"]),
            report=stale,
            actor="pytest",
        )
        assert repo.latest_report(conn, ingest["id"])["remote_hearing"]["links"][0]["url"] == "http://pst.giustizia.it/"

    refreshed = repo.refresh_validation_reports(actor="pytest")

    assert refreshed["ok"] is True
    assert refreshed["updated"] == 1
    detail = repo.get_message_detail(ingest["id"])
    refreshed_remote = detail["validation_report"]["procedural_profile"]["remote_hearing"]
    assert refreshed_remote["links"][0]["url"] == exact_link
    assert all("pst.giustizia.it" not in item["url"] for item in refreshed_remote["links"])


def test_giudice_di_pace_hearing_creates_real_hearing_not_generic_notice(tmp_path):
    from pct.agenda import Agenda
    from pct.scadenziario import GestioneScadenziario, TipoTermine

    hearing_day = date.today() + timedelta(days=120)
    hearing_date = hearing_day.strftime("%d/%m/%Y")
    scadenziario_db = tmp_path / "scadenze.json"
    agenda_db = tmp_path / "agenda.json"
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )

    ingest = repo.ingest_mime(_gdp_hearing_message(hearing_date=hearing_date), account_email="studio@example.test", folder="INBOX", imap_uid="gdp-hearing")
    repo.run_pending_jobs(limit=30, actor="codex-test")
    scheduled = repo.schedule_deadline(ingest["id"], actor="codex-test")

    assert scheduled["ok"] is True, scheduled
    assert scheduled["due_date"] == hearing_day.isoformat()
    assert scheduled["proposal"]["deadline_kind"] == "udienza"
    scadenze = GestioneScadenziario(str(scadenziario_db)).tutte(solo_aperte=False)
    assert len(scadenze) == 1
    assert scadenze[0].tipo == TipoTermine.UDIENZA
    assert scadenze[0].data_scadenza == hearing_day.isoformat()
    assert "RG 777/2026" in scadenze[0].titolo
    assert scadenze[0].titolo.startswith("Rinvio udienza")
    assert hearing_date in scadenze[0].titolo
    assert "Valuta termini da notifica PEC" not in scadenze[0].titolo
    assert "Evento:" in scadenze[0].descrizione
    assert scadenze[0].id_utente_responsabile == ""
    all_agenda_items = Agenda(str(agenda_db)).tutti()
    agenda_items = [item for item in all_agenda_items if not item.external_uid.startswith("PEC_RICEZIONE:")]
    assert len(agenda_items) == 1
    assert agenda_items[0].external_organizer == ""
    # «UDIENZA RINVIATA»: la ricezione della PEC compare alla data e ora di consegna.
    receipts = [item for item in all_agenda_items if item.external_uid.startswith("PEC_RICEZIONE:")]
    assert [item.data_ora for item in receipts] == ["2026-06-01T12:00:00"]


def test_pec_repair_removes_generic_gdp_notice_2030_deadline_and_agenda(tmp_path):
    from pct.agenda import Agenda, TipoAppuntamento
    from pct.scadenziario import GestioneScadenziario, TipoTermine

    scadenziario_db = tmp_path / "scadenze.json"
    agenda_db = tmp_path / "agenda.json"
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )
    raw = next(raw for label, raw in synthetic_pec_messages() if label == "mittente_ambiguo")
    ingest = repo.ingest_mime(raw, account_email="studio@example.test", folder="INBOX", imap_uid="generic-gdp")
    repo.run_pending_jobs(limit=30, actor="pec-demo")

    agenda = Agenda(str(agenda_db))
    app = agenda.aggiungi(
        "Presidio PEC - Valuta termini da notifica PEC",
        TipoAppuntamento.SCADENZA,
        "2030-01-15T09:00:00",
        allow_overlap=True,
        external_uid=f"PEC_AUDIT:{ingest['id']}:deadline",
        external_provider="pec_audit",
        external_profile_id="pec_scadenziario",
        external_organizer="codex-test",
    )
    manager = GestioneScadenziario(str(scadenziario_db))
    manager.nuova(
        titolo="Valuta termini da notifica PEC: GIUDICE DI PACE - Notificazione ai sensi del D.L. 179/2012",
        tipo=TipoTermine.ADEMPIMENTO,
        data_scadenza="2030-01-15",
        note=f"PEC_AUDIT:{ingest['id']}\nTermine legale conclusivo: no",
        id_utente_responsabile="codex-test",
        id_appuntamento=app.id,
        deadline_profile_code="PEC_AUTO_PRESIDIO",
    )

    repaired = repo.repair_pec_deadlines(actor="codex-test")

    assert repaired["deleted"] == 1
    assert GestioneScadenziario(str(scadenziario_db)).tutte(solo_aperte=False) == []
    assert Agenda(str(agenda_db)).tutti() == []


def test_schedule_reconciles_superseded_127ter_deadline_when_sentence_has_no_automatic_term(tmp_path):
    """Una lettura successiva della stessa PEC deve annullare il falso 127-ter.

    Regressione dei casi Alfano/Romeo: la parola ``127-ter`` presente nella
    sentenza a verbale non basta per creare una opposizione. Il derivato
    automatico resta auditabile ma non deve piu' apparire come attivita' aperta.
    """

    from pct.agenda import Agenda, StatoAppuntamento, TipoAppuntamento
    from pct.scadenziario import GestioneScadenziario, StatoTermine, TipoTermine

    scadenziario_db = tmp_path / "scadenze.json"
    agenda_db = tmp_path / "agenda.json"
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )
    message_id = "pec_sentenza_127ter"
    agenda = Agenda(str(agenda_db))
    appointment = agenda.aggiungi(
        "Opposizione alla trattazione scritta ex art. 127-ter c.p.c.",
        TipoAppuntamento.SCADENZA,
        "2030-07-22T13:46:00",
        allow_overlap=True,
        external_uid=f"PEC_AUDIT:{message_id}:deadline",
        external_provider="pec_audit",
        external_profile_id="pec_scadenziario",
    )
    manager = GestioneScadenziario(str(scadenziario_db))
    manager.nuova(
        titolo="Opposizione alla trattazione scritta ex art. 127-ter c.p.c. (5 giorni dalla comunicazione)",
        tipo=TipoTermine.TERMINE_PERENTORIO,
        data_scadenza="2030-07-22",
        id_fascicolo="FASCICOLO-SENTENZA",
        note=f"PEC_AUDIT:{message_id}\nTermine legale proposto (Art. 127-ter c.p.c.)",
        id_appuntamento=appointment.id,
        deadline_profile_code="CIV_OPPOSIZIONE_127_TER",
        perentorio=True,
    )

    scheduled = repo.schedule_deadline_from_payload(
        message_id,
        parsed={},
        report={
            "deadline_proposal": {
                "status": "review_required",
                "auto_create": False,
                "due_date": "",
                "source_event_type": "deposito_sentenza",
                "reason": "Sentenza a verbale: nessun termine breve automatico; valutare la notifica.",
            }
        },
        message={"linked_fascicolo_id": "FASCICOLO-SENTENZA"},
        actor="pytest",
    )

    assert scheduled["ok"] is False
    assert scheduled["reconciliation"]["cancelled"] == 1
    assert scheduled["reconciliation"]["agenda_cancelled"] == 1
    deadline = GestioneScadenziario(str(scadenziario_db)).tutte(solo_aperte=False)[0]
    assert deadline.stato == StatoTermine.ANNULLATO
    assert "elaborazione PEC piu' recente" in deadline.note
    assert Agenda(str(agenda_db)).tutti()[0].stato == StatoAppuntamento.ANNULLATO


def test_schedule_preserves_legal_notification_presidio_when_sentence_excludes_127ter(tmp_path):
    """La bonifica PEC non può chiudere il presidio vero di notifica sentenza."""

    from pct.scadenziario import GestioneScadenziario, StatoTermine, TipoTermine

    scadenziario_db = tmp_path / "scadenze.json"
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        scadenziario_db_path=scadenziario_db,
    )
    message_id = "pec_sentenza_notifica_reale"
    manager = GestioneScadenziario(str(scadenziario_db))
    deadline = manager.nuova(
        titolo="Sentenza da valutare per la notifica - Cliente esempio",
        tipo=TipoTermine.NOTIFICA,
        data_scadenza="2030-07-22",
        note=(
            f"PEC_AUDIT:{message_id}\n"
            "IUSENTRA_LEGAL_NOTIFICATION:legal-notification-presidio:presidio-esempio:da_preparare"
        ),
        deadline_profile_code="PEC_AUTO_PRESIDIO",
    )

    scheduled = repo.schedule_deadline_from_payload(
        message_id,
        parsed={},
        report={
            "deadline_proposal": {
                "status": "review_required",
                "auto_create": False,
                "due_date": "",
                "source_event_type": "deposito_sentenza",
                "reason": "Sentenza a verbale: valutare la notifica.",
            }
        },
        message={"linked_fascicolo_id": "FASCICOLO-SENTENZA"},
        actor="pytest",
    )

    assert scheduled["ok"] is False
    assert scheduled["reconciliation"]["cancelled"] == 0
    assert GestioneScadenziario(str(scadenziario_db)).get(deadline.id).stato == StatoTermine.APERTO


def test_pec_repair_reconciles_old_127ter_deadline_when_decision_is_reclassified(tmp_path, monkeypatch):
    """Il job ricorrente deve applicare la riconciliazione, non solo l'ingest iniziale."""

    import pct.pec_pipeline as pec_pipeline_module
    from pct.agenda import Agenda, StatoAppuntamento, TipoAppuntamento
    from pct.scadenziario import GestioneScadenziario, StatoTermine, TipoTermine

    scadenziario_db = tmp_path / "scadenze.json"
    agenda_db = tmp_path / "agenda.json"
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )
    message_id = "pec_sentenza_riletta"
    agenda = Agenda(str(agenda_db))
    appointment = agenda.aggiungi(
        "Opposizione alla trattazione scritta ex art. 127-ter c.p.c.",
        TipoAppuntamento.SCADENZA,
        "2030-07-22T13:46:00",
        allow_overlap=True,
        external_uid=f"PEC_AUDIT:{message_id}:deadline",
        external_provider="pec_audit",
        external_profile_id="pec_scadenziario",
    )
    manager = GestioneScadenziario(str(scadenziario_db))
    deadline = manager.nuova(
        titolo="Opposizione alla trattazione scritta ex art. 127-ter c.p.c. (5 giorni dalla comunicazione)",
        tipo=TipoTermine.TERMINE_PERENTORIO,
        data_scadenza="2030-07-22",
        id_fascicolo="FASCICOLO-SENTENZA",
        note=f"PEC_AUDIT:{message_id}\nTermine legale proposto (Art. 127-ter c.p.c.)",
        id_appuntamento=appointment.id,
        deadline_profile_code="CIV_OPPOSIZIONE_127_TER",
        perentorio=True,
    )
    report = {
        "deadline_proposal": {
            "status": "review_required",
            "auto_create": False,
            "due_date": "",
            "source_event_type": "deposito_sentenza",
            "reason": "Sentenza a verbale: nessun termine breve automatico; valutare la notifica.",
        }
    }
    monkeypatch.setattr(
        repo,
        "_detail_for_deadline_note",
        lambda _note: (message_id, {"parsed": {}, "attachments": []}),
    )
    monkeypatch.setattr(pec_pipeline_module, "build_validation_report", lambda _parsed, _attachments: report)

    repaired = repo.repair_pec_deadlines(actor="pytest")

    assert repaired["ok"] is True
    assert repaired["updated"] >= 1
    assert GestioneScadenziario(str(scadenziario_db)).get(deadline.id).stato == StatoTermine.ANNULLATO
    assert Agenda(str(agenda_db)).get(appointment.id).stato == StatoAppuntamento.ANNULLATO


def test_pec_repair_and_backfill_report_missing_reference_without_unbound_local(tmp_path):
    from pct.scadenziario import GestioneScadenziario, TipoTermine

    scadenziario_db = tmp_path / "scadenze.json"
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        scadenziario_db_path=scadenziario_db,
    )
    GestioneScadenziario(str(scadenziario_db)).nuova(
        titolo="Scadenza PEC con riferimento mancante",
        tipo=TipoTermine.ADEMPIMENTO,
        data_scadenza="2026-10-01",
        note="PEC_AUDIT:pec_mancante\nTermine legale conclusivo: no",
        deadline_profile_code="PEC_AUTO_PRESIDIO",
    )

    repaired = repo.repair_pec_deadlines(actor="pytest")
    backfilled = repo.enrich_deadlines_with_remote_hearing_links(actor="pytest")

    assert repaired["ok"] is False
    assert backfilled["ok"] is False
    combined = "\n".join([*repaired["errors"], *backfilled["errors"]])
    assert "cannot access local variable" not in combined
    assert "pec_mancante" in combined


def test_pec_repair_and_backfill_skip_email_only_audit_reference(tmp_path):
    from pct.scadenziario import GestioneScadenziario, TipoTermine

    scadenziario_db = tmp_path / "scadenze.json"
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        scadenziario_db_path=scadenziario_db,
    )
    GestioneScadenziario(str(scadenziario_db)).nuova(
        titolo="Scadenza con riferimento email legacy",
        tipo=TipoTermine.ADEMPIMENTO,
        data_scadenza="2026-10-01",
        note="PEC_AUDIT:email:03c7d9aef123\nTermine legale conclusivo: no",
        deadline_profile_code="PEC_AUTO_PRESIDIO",
    )

    repaired = repo.repair_pec_deadlines(actor="pytest")
    backfilled = repo.enrich_deadlines_with_remote_hearing_links(actor="pytest")

    assert repaired["ok"] is True
    assert backfilled["ok"] is True
    assert repaired["skipped"] == 1
    assert backfilled["skipped"] == 1
    assert repaired["errors"] == []
    assert backfilled["errors"] == []


def test_pec_repair_upgrades_old_gdp_hearing_deadline_and_clears_codex_actor(tmp_path):
    from pct.agenda import Agenda
    from pct.scadenziario import GestioneScadenziario, TipoTermine

    hearing_day = date.today() + timedelta(days=120)
    hearing_date = hearing_day.strftime("%d/%m/%Y")
    scadenziario_db = tmp_path / "scadenze.json"
    agenda_db = tmp_path / "agenda.json"
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )
    ingest = repo.ingest_mime(_gdp_hearing_message(hearing_date=hearing_date), account_email="studio@example.test", folder="INBOX", imap_uid="old-gdp-hearing")
    repo.run_pending_jobs(limit=30, actor="pec-demo")
    manager = GestioneScadenziario(str(scadenziario_db))
    manager.nuova(
        titolo="Udienza da PEC: POSTA CERTIFICATA: GIUDICE DI PACE Notificazione ai sensi del D.L. 179/2012",
        tipo=TipoTermine.ADEMPIMENTO,
        data_scadenza=hearing_day.isoformat(),
        note=f"PEC_AUDIT:{ingest['id']}\nTermine legale conclusivo: no",
        id_utente_responsabile="codex-test",
        deadline_profile_code="PEC_AUTO_PRESIDIO",
    )

    repaired = repo.repair_pec_deadlines(actor="codex-test")

    assert repaired["updated"] >= 1
    scadenze = GestioneScadenziario(str(scadenziario_db)).tutte(solo_aperte=False)
    assert len(scadenze) == 1
    assert scadenze[0].tipo == TipoTermine.UDIENZA
    assert scadenze[0].id_utente_responsabile == ""
    assert scadenze[0].titolo.startswith("Rinvio udienza")
    assert hearing_date in scadenze[0].titolo
    assert "RG 777/2026" in scadenze[0].titolo
    assert Agenda(str(agenda_db)).tutti()[0].external_organizer == ""


def test_giudice_di_pace_notice_generates_non_blocking_validation_and_agent_questions(tmp_path):
    repo = PecAuditRepository(tmp_path / "pec_audit.sqlite", tenant_id="default")
    ingest_synthetic_dataset(repo)

    notice = next(row for row in repo.list_messages(limit=20) if "GIUDICE DI PACE" in row["metadata"]["headers"]["subject"])
    report = notice["validation_report"]

    assert report["event_type"] == "notifica_giudice_pace"
    assert report["blocking"] is False
    assert any(issue["code"] == "legal_notice_review_required" for issue in report["issues"])
    assert any("D.L. 179/2012" in ref["label"] for ref in report["normative_references"])
    assert any("termini" in question.lower() for question in report["agent_questions"])
    assert report["deadline_proposal"]["auto_create"] is False
    assert report["deadline_proposal"]["status"] == "review_required"
    assert report["deadline_proposal"]["due_date"] == ""
    assert report["deadline_proposal"]["source_event_type"] == "notifica_giudice_pace"


def test_tribunale_locri_non_viene_classificato_come_giudice_di_pace():
    msg = EmailMessage()
    msg["From"] = "Tribunale di Locri <tribunale.locri@civile.ptel.giustiziacert.it>"
    msg["To"] = "studio@example.test"
    msg["Subject"] = "POSTA CERTIFICATA: Tribunale di Locri Notificazione ai sensi del D.L. 179/2012"
    msg["Date"] = "Mon, 13 Jul 2026 09:47:31 +0200"
    msg["Message-ID"] = "<tribunale-locri-notifica@iusentra.test>"
    msg.set_content("Messaggio di posta certificata del Ministero della giustizia.")
    msg.add_attachment(
        b"<Comunicazione><Ufficio>Tribunale di Locri</Ufficio><NumeroRuolo>3571/2025</NumeroRuolo></Comunicazione>",
        maintype="application",
        subtype="xml",
        filename="Comunicazione.xml",
    )

    parsed = parse_pec_message(msg.as_bytes(policy=policy.SMTP))
    report = build_validation_report(parsed, [{"classification": "comunicazione", "filename": "Comunicazione.xml"}])

    assert parsed["procedural_profile"]["ufficio"] == "Tribunale di Locri"
    assert parsed["semantic_context"].get("event_hint") != "notifica_giudice_pace"
    assert report["event_type"] == "comunicazione_cancelleria"


@pytest.mark.parametrize("tipo, secondo", [("accettazione", "40"), ("avvenuta-consegna", "42")])
def test_pct_deposit_uses_provider_receipt_date_with_offset(tipo, secondo):
    msg = EmailMessage()
    msg["Subject"] = "DEPOSITO TELEMATICO: Note RG: 2208/2025"
    msg["Date"] = "Fri, 13 Nov 2026 19:59:00 +0100"
    msg.set_content("Deposito telematico.")
    daticert = (
        f'<postacert tipo="{tipo}"><dati><data zona="+0100">'
        f'<giorno>13/11/2026</giorno><ora>19:16:{secondo}</ora>'
        '</data></dati></postacert>'
    )
    msg.add_attachment(daticert.encode(), maintype="application", subtype="xml", filename="daticert.xml")
    parsed = parse_pec_message(msg.as_bytes(policy=policy.SMTP))
    assert parsed["pct_deposit_receipt"]["occurred_at"] == f"2026-11-13T19:16:{secondo}+01:00"


def test_pct_deposit_lifecycle_explains_expected_pec_sequence(tmp_path):
    repo = PecAuditRepository(tmp_path / "pec_audit.sqlite", tenant_id="default")
    ingest_synthetic_dataset(repo)

    deposit = next(row for row in repo.list_messages(limit=20) if "Deposito telematico RG 1234/2026" in row["metadata"]["headers"]["subject"])
    report = deposit["validation_report"]
    lifecycle = report["deposit_lifecycle"]

    assert report["event_type"] == "pct_deposito"
    assert lifecycle["current_stage"]["id"] == "consegna_pec"
    assert [item["id"] for item in lifecycle["expected_sequence"]] == [
        "accettazione_pec",
        "consegna_pec",
        "esito_controlli_deposito",
        "accettazione_o_rifiuto_deposito",
    ]
    assert any(issue["code"] == "pct_deposit_followup_expected" for issue in report["issues"])
    assert any("quattro PEC" in question for question in report["agent_questions"])
    assert "stato intermedio" in lifecycle["communication"]
    assert report["deadline_proposal"]["auto_create"] is False
    assert report["deadline_proposal"]["status"] == "not_needed"
    assert report["deadline_proposal"]["calendar_scope"] == "fascicolo_deposito"
    assert report["deadline_proposal"]["source_event_type"] == "pct_deposito"


def test_pct_deposit_controls_non_compliant_but_waiting_acceptance_is_warning():
    parsed = {
        "headers": {
            "subject": "POSTA CERTIFICATA: ESITO CONTROLLI AUTOMATICI DEPOSITO TELEMATICO: Ricorso RG: 1733/2026 [JQ332-L01] [RefID_001_test]"
        },
        "body": {
            "text": (
                "Codice esito: -1.\n"
                "IDBUSTA: 35508878\n"
                "NOME FILE: DatiAtto.xml.p7m\n"
                "Atto non conforme alle specifiche. In attesa di conferma da parte della cancelleria: "
                "l'atto verra comunque accettato non e necessario effettuare nuovamente il deposito."
            )
        },
        "fields": {"tipo_ricevuta": {"value": "breve"}},
    }

    stage = detect_pct_deposit_stage(parsed)
    lifecycle = build_pct_deposit_lifecycle(parsed, [{"classification": "daticert"}], "pct_deposito")

    assert stage["id"] == "esito_controlli_deposito"
    assert stage["status"] == "warning"
    assert "non richiede nuovo deposito" in stage["reason"]
    assert lifecycle["current_stage"]["status"] == "warning"
    assert "stato intermedio" in lifecycle["communication"]


def test_pct_deposit_manual_acceptance_is_final_ok():
    parsed = {
        "headers": {
            "subject": "POSTA CERTIFICATA: ACCETTAZIONE DEPOSITO TELEMATICO: Ricorso RG: 1733/2026 [JQ332-L01] [RefID_001_test]"
        },
        "body": {
            "text": (
                "Codice esito: 2.\n"
                "IDBUSTA: 35508878\n"
                "Accettazione manuale avvenuta con successo."
            )
        },
    }

    stage = detect_pct_deposit_stage(parsed)
    lifecycle = build_pct_deposit_lifecycle(parsed, [{"classification": "daticert"}], "pct_deposito")

    assert stage["id"] == "accettazione_deposito"
    assert stage["status"] == "ok"
    assert lifecycle["expected_next"] == []
    assert "accettato" in lifecycle["communication"].lower()
    assert lifecycle["final_state"] == "accepted_manually"
    assert lifecycle["requires_new_deposit"] is False


def test_pct_esito_atto_fixtures_extract_strong_correlation_and_receipt_profile():
    fixtures = Path("tests/fixtures/pec")
    controls_xml = (fixtures / "esito_atto_attesa_conferma.xml").read_text(encoding="utf-8")
    acceptance_xml = (fixtures / "esito_atto_accettazione_manuale.xml").read_text(encoding="utf-8")

    controls = parse_pec_message(
        _pct_esito_mime(
            "POSTA CERTIFICATA: ESITO CONTROLLI AUTOMATICI DEPOSITO TELEMATICO: Ricorso Punturiero RG: 1733/2026",
            controls_xml,
            message_id="<controls-35508878@example.test>",
            when="Mon, 15 Jun 2026 16:09:20 +0200",
        )
    )
    acceptance = parse_pec_message(
        _pct_esito_mime(
            "POSTA CERTIFICATA: ACCETTAZIONE DEPOSITO TELEMATICO: Ricorso Punturiero RG: 1733/2026",
            acceptance_xml,
            message_id="<accepted-35508878@example.test>",
            when="Tue, 16 Jun 2026 07:36:00 +0200",
        )
    )

    correlation = build_pct_deposit_correlation(controls)
    controls_report = build_validation_report(controls, [{"classification": "daticert", "filename": "daticert.xml"}])
    acceptance_report = build_validation_report(acceptance, [{"classification": "daticert", "filename": "daticert.xml"}])

    assert correlation["strategy"] == "idbusta"
    assert correlation["idbusta"] == "35508878"
    assert correlation["ref_id"] == "RefID_001_saAMJE8yxr"
    assert correlation["practice_code"] == "JQ332-L01"
    assert correlation["rg"] == "1733/2026"
    assert correlation["document_name"] == "Ricorso Punturiero (originale notificato).pdf"
    assert controls_report["event_type"] == "pct_deposito"
    assert controls_report["deposit_lifecycle"]["final_state"] == "awaiting_clerk_confirmation"
    assert controls_report["deposit_lifecycle"]["requires_new_deposit"] is False
    assert controls_report["deposit_lifecycle"]["receipt"]["outcome_code"] == -1
    assert acceptance_report["event_type"] == "pct_deposito"
    assert acceptance_report["deposit_lifecycle"]["final_state"] == "accepted_manually"
    assert acceptance_report["deposit_lifecycle"]["receipt"]["outcome_code"] == 2


def test_pct_deposit_receipts_upsert_one_fascicolo_card_and_no_duplicate_history(tmp_path):
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo

    fixtures = Path("tests/fixtures/pec")
    controls_xml = (fixtures / "esito_atto_attesa_conferma.xml").read_text(encoding="utf-8")
    acceptance_xml = (fixtures / "esito_atto_accettazione_manuale.xml").read_text(encoding="utf-8")
    fascicoli_db = tmp_path / "fascicoli.json"
    fascicoli_docs = tmp_path / "documenti"
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs))
    fascicolo = fascicoli.nuovo(
        "Ricorso Punturiero",
        TipoFascicolo.CIVILE,
        nome_cliente="Mario Rossi",
        tribunale="Tribunale di Palmi",
        numero_rg="1733",
        anno_rg=2026,
        controparte="Mario Rossi",
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
    )
    first = repo.ingest_mime(
        _pct_esito_mime(
            "POSTA CERTIFICATA: ESITO CONTROLLI AUTOMATICI DEPOSITO TELEMATICO: Ricorso Punturiero RG: 1733/2026",
            controls_xml,
            message_id="<controls-upsert-35508878@example.test>",
            when="Mon, 15 Jun 2026 16:09:20 +0200",
        )
    )
    repo.run_pending_jobs(limit=20, actor="codex-test")
    second = repo.ingest_mime(
        _pct_esito_mime(
            "POSTA CERTIFICATA: ACCETTAZIONE DEPOSITO TELEMATICO: Ricorso Punturiero RG: 1733/2026",
            acceptance_xml,
            message_id="<accepted-upsert-35508878@example.test>",
            when="Tue, 16 Jun 2026 07:36:00 +0200",
        )
    )
    repo.run_pending_jobs(limit=20, actor="codex-test")
    repo.ingest_mime(
        _pct_esito_mime(
            "POSTA CERTIFICATA: ACCETTAZIONE DEPOSITO TELEMATICO: Ricorso Punturiero RG: 1733/2026",
            acceptance_xml,
            message_id="<accepted-upsert-35508878@example.test>",
            when="Tue, 16 Jun 2026 07:36:00 +0200",
        )
    )
    repo.run_pending_jobs(limit=20, actor="codex-test")

    saved = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs)).get(fascicolo.id)
    assert saved is not None
    assert len(saved.depositi_pct) == 1
    deposito = saved.depositi_pct[0]
    assert deposito.id_deposito_esterno == "35508878"
    assert deposito.stato == "ACCETTATO_CANCELLERIA"
    assert deposito.nome_atto_principale == "Ricorso Punturiero (originale notificato).pdf"
    assert deposito.ricevuta_controlli_automatici
    assert deposito.ricevuta_cancelleria
    assert deposito.note.count("PEC_DEPOSIT_EVENT:") == 2
    assert first["duplicate"] is False
    assert second["duplicate"] is False


def test_pct_esito_finale_certificato_acquisisce_altra_busta_nello_stesso_fascicolo(tmp_path):
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo

    path = tmp_path / "fascicoli.json"
    manager = GestioneFascicoli(str(path))
    fascicolo = manager.nuovo("Fascicolo lavoro", TipoFascicolo.CIVILE, nome_cliente="Mario Rossi",
                              tribunale="Tribunale di Palmi", numero_rg="1733", anno_rg=2026)
    note = manager.aggiungi_esito_deposito(fascicolo.id, "NOTE", "", stato="ACCETTATO_CANCELLERIA")
    note.id_deposito_esterno = "35500001"
    manager._salva()
    repo = PecAuditRepository(tmp_path / "pec_audit.sqlite", fascicoli_db_path=path)
    xml = Path("tests/fixtures/pec/esito_atto_accettazione_manuale.xml").read_text(encoding="utf-8")
    ricezione = repo.ingest_mime(_pct_esito_mime(
        "POSTA CERTIFICATA: ACCETTAZIONE DEPOSITO TELEMATICO: Ricorso Punturiero RG: 1733/2026",
        xml, message_id="<altra-busta@example.test>", when="Tue, 16 Jun 2026 07:36:00 +0200",
        sender="tribunale.palmi@civile.ptel.giustiziacert.it",
    ))
    assert repo.run_pending_jobs(limit=25, actor="test")["failed"] == 0
    collegamento = repo.link_fascicolo(ricezione["id"], actor="test")
    assert collegamento["fascicolo_id"] == fascicolo.id, collegamento
    assert collegamento["deposit_upsert"]["ok"], collegamento["deposit_upsert"]
    depositi = GestioneFascicoli(str(path)).get(fascicolo.id).depositi_pct
    assert {d.id_deposito_esterno for d in depositi} == {"35500001", "35508878"}
    acquisito = next(d for d in depositi if d.id_deposito_esterno == "35508878")
    assert acquisito.stato == "ACCETTATO_CANCELLERIA"
    with repo.connect() as conn:
        riga = repo.get_message_row(conn, ricezione["id"])
        assert riga["linked_fascicolo_id"] == fascicolo.id
        assert json.loads(riga["metadata_json"])["archive_receipt_reference"]["deposito_id"] == acquisito.id
    repo.link_fascicolo(ricezione["id"], actor="test")
    assert len(GestioneFascicoli(str(path)).get(fascicolo.id).depositi_pct) == 2


def test_pct_receipts_bridge_refid_to_idbusta_without_merging_conflicts(tmp_path):
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo

    path = tmp_path / "fascicoli.json"
    manager = GestioneFascicoli(str(path))
    fid = manager.nuovo("Note scritte", TipoFascicolo.CIVILE).id
    repo = PecAuditRepository(tmp_path / "pec_audit.sqlite", fascicoli_db_path=path)
    ref = "RefID_001_test"

    def apply(stage, idbusta=""):
        key = f"idbusta:{idbusta}" if idbusta else f"refid:{ref}"
        report = {"event_type": "pct_deposito", "deposit_lifecycle": {
            "current_stage": {"id": stage, "status": "ok"},
            "correlation": {"key": key, "ref_id": ref, "idbusta": idbusta},
        }}
        return repo._upsert_pct_deposit_from_report(
            f"{stage}-{idbusta}", parsed={}, report=report, attachments=[],
            fascicolo_id=fid, actor="test",
        )

    first = apply("accettazione_pec")
    final = apply("accettazione_deposito", "157189641")
    late = apply("consegna_pec")
    assert first["ok"] and final["ok"] and late["ok"]
    assert first["deposito_id"] == final["deposito_id"] == late["deposito_id"]
    conflict = apply("accettazione_deposito", "157189642")
    assert not conflict["ok"]
    deposits = GestioneFascicoli(str(path)).get(fid).depositi_pct
    assert len(deposits) == 1
    assert deposits[0].id_deposito_esterno == "157189641"
    assert deposits[0].ricevuta_cancelleria


def test_pct_receipt_reference_aggiorna_deposito_esistente_senza_duplicarlo(tmp_path):
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo

    fascicoli_db = tmp_path / "fascicoli.json"
    fascicoli_docs = tmp_path / "documenti"
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs))
    fascicolo = fascicoli.nuovo(
        "Di Mauro Maryam",
        TipoFascicolo.CIVILE,
        nome_cliente="Di Mauro Maryam",
        tribunale="Tribunale di Vicenza",
    )
    original_message_id = "179018056167.20200.6167084769917992854@xn--gi-3ja"
    deposito = fascicoli.aggiungi_esito_deposito(
        fascicolo.id,
        tipo_atto="RICORSO",
        pec_destinatario="tribunale.vicenza@civile.ptel.giustiziacert.it",
        stato="INVIATO",
        messaggio=f"Deposito reale inviato dal PC locale\nMessage-ID: <{original_message_id}>",
        registrato_da="avvocato",
        nome_atto_principale="Ricorso.pdf",
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
    )
    repo.ensure_schema()
    metadata = {
        "archive_receipt_reference": {
            "deposito_id": deposito.id,
            "original_message_id": original_message_id,
            "provider_message_id": "provider-155701307",
        }
    }
    with repo.connect() as conn:
        conn.execute(
            "INSERT INTO pec_messages "
            "(id, tenant_id, account_email, folder, mime_sha256, mime_size, original_mime, "
            "received_at, ingested_at, status, quality_status, signature_status, linked_fascicolo_id, metadata_json) "
            "VALUES ('receipt-controls', 'default', 'studio@pec.it', 'INBOX', 'sha-controls', 10, X'00', "
            "'2026-09-23T18:24:29+02:00', '2026-09-23T18:24:30+02:00', 'link_candidates', "
            "'verde', 'valida', '', ?)",
            (json.dumps(metadata),),
        )
        conn.commit()
    parsed = {
        "headers": {"subject": "ESITO CONTROLLI AUTOMATICI DEPOSITO TELEMATICO"},
        "body": {"text": "Codice esito: 1. Controlli terminati con successo."},
        "pec_receipt": {"original_message_id": f"<{original_message_id}>"},
    }
    report = {
        "event_type": "pct_deposito",
        "deposit_lifecycle": {
            "current_stage": {
                "id": "esito_controlli_deposito",
                "label": "Esito controlli automatici",
                "status": "ok",
            },
            "correlation": {
                "key": "",
                "idbusta": "155701307",
                "manual_review": True,
                "document_name": "Ricorso.pdf",
            },
            "receipt": {
                "outcome_code": 1,
                "original_message_id": f"<{original_message_id}>",
            },
            "final_state": "automatic_checks_passed",
        },
    }

    result = repo._upsert_pct_deposit_from_report(
        "receipt-controls",
        parsed=parsed,
        report=report,
        attachments=[],
        fascicolo_id=fascicolo.id,
        actor="archivio-letture",
    )

    saved = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs)).get(fascicolo.id)
    assert result["ok"] is True
    assert result["created"] is False
    assert result["deposito_id"] == deposito.id
    assert saved is not None
    assert len(saved.depositi_pct) == 1
    assert saved.depositi_pct[0].id == deposito.id
    assert saved.depositi_pct[0].stato == "CONTROLLI_SUPERATI"
    assert original_message_id in saved.depositi_pct[0].messaggio
    assert saved.depositi_pct[0].id_deposito_esterno == "155701307"
    assert saved.depositi_pct[0].ricevuta_controlli_automatici

def test_pct_receipts_exact_message_id_then_final_idbusta_update_one_real_deposit(tmp_path):
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo

    fascicoli_db = tmp_path / "fascicoli.json"
    fascicoli_docs = tmp_path / "documenti"
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs))
    fascicolo = fascicoli.nuovo(
        "Di Mauro Maryam",
        TipoFascicolo.CIVILE,
        nome_cliente="Di Mauro Maryam",
        tribunale="Tribunale di Vicenza",
    )
    original_message_id = "deposito-6542D021@xn--gi-3ja"
    deposito = fascicoli.aggiungi_esito_deposito(
        fascicolo.id,
        tipo_atto="RICORSO",
        pec_destinatario="tribunale.vicenza@civile.ptel.giustiziacert.it",
        stato="INVIATO",
        messaggio=f"Deposito reale inviato dal PC locale\\nMessage-ID: <{original_message_id}>",
        registrato_da="avvocato",
        nome_atto_principale="Ricorso.pdf",
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
    )
    controls_xml = """<?xml version="1.0"?>
    <EsitoAtto>
      <IdMsgMitt>DEPOSITO TELEMATICO: Ricorso.pdf RG: 4593/2022</IdMsgMitt>
      <DatiEsito><MsgEsito>
        <NumeroRuolo>4593/2022</NumeroRuolo>
        <CodiceEsito>1</CodiceEsito>
        <DescrizioneEsito>IDBUSTA: 155701307 Controlli terminati con successo</DescrizioneEsito>
      </MsgEsito><Tempo><Data>2026-09-23</Data><Ora zoneDesignator="+0200">18:24:29</Ora></Tempo></DatiEsito>
    </EsitoAtto>"""
    controls = repo.ingest_mime(
        _pct_esito_mime(
            "POSTA CERTIFICATA: ESITO CONTROLLI AUTOMATICI DEPOSITO TELEMATICO",
            controls_xml,
            message_id="<controls-155701307@example.test>",
            original_message_id=original_message_id,
            when="Wed, 23 Sep 2026 18:24:29 +0200",
        )
    )
    worker = repo.run_pending_jobs(limit=30, actor="codex-test")
    assert worker["failed"] == 0

    saved = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs)).get(fascicolo.id)
    assert saved is not None
    assert len(saved.depositi_pct) == 1
    assert saved.depositi_pct[0].id == deposito.id
    assert saved.depositi_pct[0].stato == "CONTROLLI_SUPERATI"
    assert saved.depositi_pct[0].id_deposito_esterno == "155701307"
    assert saved.depositi_pct[0].messaggio.endswith(f"<{original_message_id}>")
    assert saved.numero_rg == ""
    assert saved.anno_rg == 0

    with repo.connect() as conn:
        controls_row = conn.execute(
            "SELECT metadata_json, linked_fascicolo_id FROM pec_messages WHERE id=?",
            (controls["id"],),
        ).fetchone()
    controls_metadata = json.loads(controls_row["metadata_json"])
    assert controls_row["linked_fascicolo_id"] == fascicolo.id
    assert controls_metadata["archive_receipt_reference"]["deposito_id"] == deposito.id
    assert controls_metadata["archive_receipt_reference"]["strategy"] == "original_message_id"

    final_xml = """<?xml version="1.0"?>
    <EsitoAtto>
      <IdMsgMitt>DEPOSITO TELEMATICO: Ricorso.pdf</IdMsgMitt>
      <DatiEsito><MsgEsito>
        <NumeroRuolo>987/2026</NumeroRuolo>
        <CodiceEsito>2</CodiceEsito>
        <DescrizioneEsito>IDBUSTA: 155701307 Accettazione manuale avvenuta con successo</DescrizioneEsito>
      </MsgEsito><Tempo><Data>2026-09-24</Data><Ora zoneDesignator="+0200">09:15:00</Ora></Tempo></DatiEsito>
    </EsitoAtto>"""
    final = repo.ingest_mime(
        _pct_esito_mime(
            "POSTA CERTIFICATA: ACCETTAZIONE DEPOSITO TELEMATICO",
            final_xml,
            message_id="<accepted-155701307@example.test>",
            when="Thu, 24 Sep 2026 09:15:00 +0200",
        )
    )
    worker = repo.run_pending_jobs(limit=30, actor="codex-test")
    assert worker["failed"] == 0

    saved = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs)).get(fascicolo.id)
    assert saved is not None
    assert len(saved.depositi_pct) == 1
    assert saved.depositi_pct[0].id == deposito.id
    assert saved.depositi_pct[0].stato == "ACCETTATO_CANCELLERIA"
    assert saved.depositi_pct[0].id_deposito_esterno == "155701307"
    assert saved.depositi_pct[0].messaggio.endswith(f"<{original_message_id}>")
    assert saved.numero_rg == "987"
    assert saved.anno_rg == 2026
    with repo.connect() as conn:
        final_row = conn.execute(
            "SELECT metadata_json, linked_fascicolo_id FROM pec_messages WHERE id=?",
            (final["id"],),
        ).fetchone()
    final_metadata = json.loads(final_row["metadata_json"])
    assert final_row["linked_fascicolo_id"] == fascicolo.id
    assert final_metadata["archive_receipt_reference"]["deposito_id"] == deposito.id
    assert final_metadata["archive_receipt_reference"]["strategy"] == "idbusta_finale"


def test_pct_controls_follow_certified_delivery_transport_message_id(tmp_path):
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo

    fascicoli_db = tmp_path / "fascicoli.json"
    fascicoli_docs = tmp_path / "documenti"
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs))
    fascicolo = fascicoli.nuovo(
        "Di Mauro Maryam",
        TipoFascicolo.CIVILE,
        nome_cliente="Di Mauro Maryam",
        tribunale="Tribunale di Vicenza",
    )
    original_message_id = "179018056167.20200.6167084769917992854@xn--gi-3ja"
    transport_message_id = "jpec13219.20260923182325.82661.4006.1.1@pec.aruba.it"
    deposito = fascicoli.aggiungi_esito_deposito(
        fascicolo.id,
        tipo_atto="RICORSO",
        pec_destinatario="tribunale.vicenza@civile.ptel.giustiziacert.it",
        stato="INVIATO",
        messaggio=f"Deposito reale inviato dal PC locale\nMessage-ID: <{original_message_id}>",
        registrato_da="avvocato",
        nome_atto_principale="Ricorso.pdf",
    )
    fascicoli.modifica_esito_deposito(
        fascicolo.id,
        deposito.id,
        tipo_atto=deposito.tipo_atto,
        pec_destinatario=deposito.pec_destinatario,
        stato="CONSEGNATO",
        messaggio=deposito.messaggio,
        ricevuta_consegna=(
            "Ricevuta di avvenuta consegna. "
            f"Message-ID deposito: {transport_message_id}"
        ),
        modificato_da="codex-test",
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
    )
    controls_xml = f"""<?xml version="1.0"?>
    <EsitoAtto>
      <IdMsgMitt>DEPOSITO TELEMATICO - RICORSO - Tribunale di Vicenza</IdMsgMitt>
      <IdMsg>&lt;{transport_message_id}&gt;</IdMsg>
      <DatiEsito><MsgEsito>
        <CodiceEsito>1</CodiceEsito>
        <DescrizioneEsito>IDBUSTA: 155701307 Controlli terminati con successo</DescrizioneEsito>
      </MsgEsito><Tempo><Data>2026-09-23</Data><Ora zoneDesignator="+0200">18:24:28</Ora></Tempo></DatiEsito>
    </EsitoAtto>"""
    msg = EmailMessage(policy=policy.SMTP)
    msg["Subject"] = "POSTA CERTIFICATA: ESITO CONTROLLI AUTOMATICI DEPOSITO TELEMATICO - RICORSO - Tribunale di Vicenza"
    msg["From"] = '"Per conto di: tribunale.vicenza@civile.ptel.giustiziacert.it" <posta-certificata@legalmail.it>'
    msg["To"] = "giuseppe.montagnese94@pec.it"
    msg["Date"] = "Wed, 23 Sep 2026 18:24:29 +0200"
    msg["Message-ID"] = "<144180E1.01344800.CF153837.C4805BEE.posta-certificata@legalmail.it>"
    msg["X-Riferimento-Message-ID"] = "<2132109252.7637.1790180668712.JavaMail.jboss@veglpecw01.giustizia.it>"
    msg.set_content("IDBUSTA: 155701307 Controlli terminati con successo. Busta in attesa di accettazione")
    msg.add_attachment(controls_xml.encode("utf-8"), maintype="application", subtype="octet-stream", filename="EsitoAtto.xml")
    msg.add_attachment(
        b"<postacert><tipo>accettazione</tipo><destinatari><destinatario tipo='certificato'>giuseppe.montagnese94@pec.it</destinatario></destinatari><msgid>&lt;2132109252.7637.1790180668712.JavaMail.jboss@veglpecw01.giustizia.it&gt;</msgid></postacert>",
        maintype="application",
        subtype="xml",
        filename="daticert.xml",
    )
    controls = repo.ingest_mime(msg.as_bytes(policy=policy.SMTP))
    worker = repo.run_pending_jobs(limit=30, actor="codex-test")
    assert worker["failed"] == 0

    saved = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs)).get(fascicolo.id)
    assert saved is not None
    assert len(saved.depositi_pct) == 1
    assert saved.depositi_pct[0].id == deposito.id
    assert saved.depositi_pct[0].stato == "CONTROLLI_SUPERATI"
    assert saved.depositi_pct[0].id_deposito_esterno == "155701307"
    assert saved.depositi_pct[0].ricevuta_controlli_automatici

    with repo.connect() as conn:
        row = conn.execute(
            "SELECT metadata_json, linked_fascicolo_id FROM pec_messages WHERE id=?",
            (controls["id"],),
        ).fetchone()
    metadata = json.loads(row["metadata_json"])
    reference = metadata["archive_receipt_reference"]
    assert row["linked_fascicolo_id"] == fascicolo.id
    assert reference["deposito_id"] == deposito.id
    assert reference["strategy"] == "certified_receipt_chain"
    assert reference["source_message_id"] == transport_message_id
    assert reference["matched_by"] == ["certified_receipt_chain"]


def test_pct_deposit_da_ricondurre_non_crea_deposito_in_corso(tmp_path):
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo

    fascicoli_db = tmp_path / "fascicoli.json"
    fascicoli_docs = tmp_path / "documenti"
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs))
    fascicolo = fascicoli.nuovo(
        "Alessi II ricorso c. MIM",
        TipoFascicolo.CIVILE,
        nome_cliente="Alessi Giovanna",
        tribunale="Tribunale di Messina",
        numero_rg="2539",
        anno_rg=2025,
        controparte="Ministero dell'Istruzione",
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
    )
    parsed = {
        "headers": {"subject": "POSTA CERTIFICATA: FISSAZIONE TERMINE PER NOTE IN SOSTITUZIONE UDIENZA"},
        "body": {"text": "Comunicazione di cancelleria da ricondurre alla pratica RG 2539/2025."},
    }
    report = {
        "event_type": "pct_deposito",
        "deposit_lifecycle": {
            "current_stage": {"id": "deposito_da_ricondurre", "label": "Deposito da ricondurre", "status": "warning"},
            "correlation": {
                "key": "message-id:fissazione-termine-note",
                "rg": "2539/2025",
                "document_name": "FISSAZIONE TERMINE PER NOTE IN SOSTITUZIONE UDIENZA",
            },
            "receipt": {},
            "history_event": {"stage": "deposito_da_ricondurre", "requires_redeposit": False},
            "final_state": "deposito_da_ricondurre",
            "requires_new_deposit": False,
        },
    }

    result = repo._upsert_pct_deposit_from_report(
        "fissazione-termine-note@example.test",
        parsed=parsed,
        report=report,
        attachments=[],
        fascicolo_id=fascicolo.id,
        actor="codex-test",
    )

    saved = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs)).get(fascicolo.id)
    assert result["skipped"] is True
    assert result["reason"] == "deposito_da_ricondurre_senza_nuovo_deposito"
    assert saved is not None
    assert saved.depositi_pct == []


def test_pct_acceptance_updates_fascicolo_rg_and_react_deposit_facts(tmp_path):
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo
    from tests.test_web_bootstrap import _cfg_web, _write_studio_config
    from web.app import create_app
    from web.services.react_fascicoli_bridge import _deposits
    from web.services.registro_letture_runtime import registro_consultivo, registro_corrente, tenant_corrente

    _write_studio_config(tmp_path / "config" / "studio.json")
    app = create_app({
        **_cfg_web(tmp_path),
        "MULTI_TENANT": False,
        "REGISTRO_LETTURE_DB": str(tmp_path / "intelligence" / "registro_letture.db"),
        "SENTENZA_ECONOMIC_DB": str(tmp_path / "economico" / "sentenza_economic.db"),
    })

    fixtures = Path("tests/fixtures/pec")
    acceptance_xml = (fixtures / "esito_atto_accettazione_manuale.xml").read_text(encoding="utf-8")
    raw_mime = _pct_esito_mime(
        "POSTA CERTIFICATA: ACCETTAZIONE DEPOSITO TELEMATICO: Ricorso Punturiero RG: 1733/2026",
        acceptance_xml,
        message_id="<accepted-direct-upsert-35508878@example.test>",
        when="Tue, 16 Jun 2026 07:36:00 +0200",
    )
    parsed = parse_pec_message(raw_mime)
    report = build_validation_report(parsed, [{"classification": "daticert", "filename": "daticert.xml"}])
    fascicoli_db = Path(app.config["FASCICOLI_DB"])
    fascicoli_docs = Path(app.config["FASCICOLI_DOCS"])
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs))
    fascicolo = fascicoli.nuovo(
        "Ricorso Punturiero",
        TipoFascicolo.CIVILE,
        nome_cliente="Mario Rossi",
        tribunale="Tribunale di Palmi",
        numero_rg="",
        anno_rg=0,
        controparte="Mario Rossi",
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="single-studio",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
    )

    result = repo._upsert_pct_deposit_from_report(
        "accepted-direct-upsert-35508878@example.test",
        parsed=parsed,
        report=report,
        attachments=[{"classification": "daticert", "filename": "daticert.xml"}],
        fascicolo_id=fascicolo.id,
        actor="codex-test",
    )

    assert result["ok"] is True
    saved = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs)).get(fascicolo.id)
    assert saved is not None
    assert saved.numero_rg == "1733"
    assert saved.anno_rg == 2026
    assert len(saved.depositi_pct) == 1
    deposito = saved.depositi_pct[0]
    assert deposito.stato == "ACCETTATO_CANCELLERIA"
    assert "Numero ruolo: 1733/2026" in deposito.ricevuta_cancelleria
    assert "Message-ID deposito: <jpec1329.20260615160803.99187.407.1.1@pec.aruba.it>" in deposito.ricevuta_cancelleria
    assert "RG fascicolo aggiornato da EsitoAtto.xml: 1733/2026" in deposito.note

    # La vista consulta il registro dello stesso studio, già preparato dal writer.
    with app.app_context():
        registro = registro_corrente()
        try:
            assert tenant_corrente() == repo.tenant_id == "single-studio"
            assert registro.fatti(tenant_corrente(), saved.id) == []
        finally:
            registro.close()
    with app.test_request_context(), registro_consultivo():
        rows = _deposits(saved)
    assert rows[0]["roleNumber"] == "1733/2026"
    assert rows[0]["acceptedAt"] == "16/06/2026 07:35"
    assert rows[0]["acceptedBy"] == "cancelleria@giustiziapec.it"
    assert rows[0]["registeredBy"] == "codex-test"
    assert rows[0]["externalId"] == "35508878"
    assert rows[0]["sourceMessageId"] == "<jpec1329.20260615160803.99187.407.1.1@pec.aruba.it>"


def test_scadenziario_ignora_ricevute_generiche_senza_azione_operativa():
    parsed = {
        "headers": {"subject": "Ricevuta protocollo"},
        "fields": {"tipo_ricevuta": {"value": "breve"}},
        "body": {"text": "Ricevuta PEC senza udienza, termine, provvedimento o attività concreta da svolgere."},
        "procedural_dates": [],
    }

    report = build_validation_report(parsed, [{"classification": "da confermare", "filename": "daticert.xml"}])
    proposal = report["deadline_proposal"]

    assert proposal["auto_create"] is False
    assert proposal["calendar_scope"] == "presidio_pec"
    assert proposal["title"] == ""
    assert "non indica una data o un'attività giuridica certa" in proposal["reason"]


def test_topbar_sopprime_ricevute_tecniche_deposito_grezze():
    from web.services.topbar_operational import _is_raw_pct_deposit_receipt_email

    technical = EmailRicevuta(
        id="PEC-TECNICA",
        oggetto="POSTA CERTIFICATA: ESITO CONTROLLI AUTOMATICI DEPOSITO TELEMATICO: Ricorso RG 1733/2026",
        corpo_testo="IDBUSTA: 35508878\nCodice esito: -1",
        stato_pct="WARN_CONTROLLI",
    )
    ordinary = EmailRicevuta(
        id="PEC-ORDINARIA",
        oggetto="Comunicazione cancelleria fissazione udienza",
        corpo_testo="RG 1754/2026. Udienza da remoto da verificare.",
        stato_pct="WARN_CONTROLLI",
    )

    assert _is_raw_pct_deposit_receipt_email(technical) is True
    assert _is_raw_pct_deposit_receipt_email(ordinary) is False


def test_presidio_documentale_lex_recupera_udienza_termine_e_metadati_rag(tmp_path):
    from pct.fascicoli import GestioneFascicoli, TipoAttivita, TipoDocumento, TipoFascicolo
    from pct.scadenziario import GestioneScadenziario, TipoTermine
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    term_day = date.today() + timedelta(days=25)
    hearing_day = date.today() + timedelta(days=35)
    term_it = term_day.strftime("%d/%m/%Y")
    hearing_it = hearing_day.strftime("%d/%m/%Y")
    link = "https://teams.microsoft.com/l/meetup-join/19%3alex-presidio"

    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    fascicolo = fascicoli.nuovo(
        "Ricorso lavoro Punturiero",
        TipoFascicolo.LAVORO,
        nome_cliente="Mario Rossi",
        tribunale="Tribunale di Palmi",
        giudice="TOSONI CLAUDIA",
        numero_rg="1754",
        anno_rg=2026,
        controparte="INPS",
        oggetto="Ricorso ex art. 429 c.p.c.",
    )
    doc = fascicoli.aggiungi_documento(
        fascicolo.id,
        "Decreto fissazione udienza.txt",
        TipoDocumento.DECRETO,
        (
            "TRIBUNALE DI PALMI\n"
            "FISSA per la discussione della causa, ai sensi dell'art. 127-ter c.p.c. in sostituzione dell'udienza, "
            f"termine del {term_it} per il deposito di note scritte.\n"
            "Fissa inoltre udienza da remoto del "
            f"{hearing_it} ore 09:30 con collegamento audiovisivo.\n"
            f"Link stanza virtuale: {link}\n"
        ).encode("utf-8"),
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )

    report = repo.recover_missing_hearings_from_fascicolo_documents(actor="codex-test")

    assert report["provider"] == "fascicolo_documenti_audit"
    assert report["checked_fascicoli"] == 1
    assert report["new_or_changed_documents"] == 1
    assert report["processed_new_documents"] == 1
    assert report["skipped_prefixed_deadline"] == 0
    assert report["already_checked"] == 0
    assert report["indexed_documents"] == 1
    assert report["candidate_dates"] == 2
    assert report["scheduled"] == 2
    assert {item["retrieval_metadata"]["tenant_id"] for item in report["items"]} == {"default"}
    assert {item["retrieval_metadata"]["fascicolo_id"] for item in report["items"]} == {fascicolo.id}
    assert {item["retrieval_metadata"]["document_id"] for item in report["items"]} == {doc.id}
    assert {item["retrieval_metadata"]["documento"] for item in report["items"]} == {"Decreto fissazione udienza.txt"}
    assert {item["retrieval_metadata"]["sha256"] for item in report["items"]} == {doc.hash_sha256}
    assert {item["retrieval_metadata"]["numero_rg"] for item in report["items"]} == {"1754/2026"}
    assert {item["retrieval_metadata"]["ufficio"] for item in report["items"]} == {"Tribunale di Palmi"}
    scadenze = GestioneScadenziario(str(scadenziario_db), studio_db=studio_db).tutte(solo_aperte=False)
    assert len(scadenze) == 2
    assert {item.source_event_type for item in scadenze} == {"fascicolo_documenti_audit"}
    titles = "\n".join(item.titolo for item in scadenze)
    descriptions = "\n".join(item.descrizione for item in scadenze)
    assert "Deposito note scritte ex art. 127-ter c.p.c." in titles
    assert "udienza" in titles.lower()
    assert "Cliente: Mario Rossi" in descriptions
    assert "Parte/soggetto: INPS" in descriptions
    assert "Ufficio: Tribunale di Palmi" in descriptions
    assert "Contesto letto:" in descriptions
    assert "Link stanza virtuale: [link indicato nel campo udienza da remoto]" in descriptions
    assert f"Link udienza audiovisiva: {link}" in descriptions
    assert f"Link stanza virtuale: {link}" not in descriptions
    assert any(item.tipo == TipoTermine.UDIENZA and item.remote_hearing_url == link for item in scadenze)
    assert not any(item.tipo == TipoTermine.UDIENZA and item.remote_hearing_source == "Corpo PEC" for item in scadenze)
    assert any(item.tipo == TipoTermine.ADEMPIMENTO and item.remote_hearing_url == "" for item in scadenze)
    agenda_items = Agenda(str(agenda_db), studio_db=studio_db).tutti()
    assert len(agenda_items) == 2
    assert {item.cliente for item in agenda_items} == {"Mario Rossi"}
    assert {item.tribunale for item in agenda_items} == {"Tribunale di Palmi"}
    assert {item.procedimento for item in agenda_items} == {"RG 1754/2026"}

    saved = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db).get(fascicolo.id)
    assert saved is not None
    assert saved.data_prossima_udienza == hearing_day.isoformat()
    assert any(att.tipo == TipoAttivita.UDIENZA and att.id_documento == doc.id for att in saved.attivita)
    assert any(att.tipo == TipoAttivita.TERMINE_SCADENZA and att.id_documento == doc.id for att in saved.attivita)

    second = repo.recover_missing_hearings_from_fascicolo_documents(actor="codex-test")
    assert second["scheduled"] == 0
    assert second["candidate_dates"] == 0
    assert second["already_presided"] == 0
    assert second["already_checked"] == 0
    assert second["new_or_changed_documents"] == 0
    assert second["skipped_prefixed_deadline"] == 0
    assert second["skipped_unchanged_fascicoli"] == 1
    assert second["skipped_unchanged_documents"] == 1
    assert len(GestioneScadenziario(str(scadenziario_db), studio_db=studio_db).tutte(solo_aperte=False)) == 2
    assert len(Agenda(str(agenda_db), studio_db=studio_db).tutti()) == 2


def test_presidio_documentale_memorizza_in_db_e_non_rilegge_fascicolo_invariato(tmp_path, monkeypatch):
    from pct.document_intelligence.service import DocumentAIService
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    fascicolo = fascicoli.nuovo(
        "Pratica incrementale",
        TipoFascicolo.CIVILE,
        nome_cliente="Mario Rossi",
    )
    fascicoli.aggiungi_documento(
        fascicolo.id,
        "Memoria iniziale.txt",
        TipoDocumento.MEMORIA,
        b"Documento acquisito una sola volta dal presidio automatico.",
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )

    first = repo.recover_missing_hearings_from_fascicolo_documents(actor="scheduler")

    assert first["processed_new_documents"] == 1
    assert first["persisted_fascicolo_states"] == 1
    with repo.connect() as conn:
        state = conn.execute(
            """
            SELECT payload_json
            FROM pec_audit_log
            WHERE action='pec.document_presidio.checked'
              AND resource_type='fascicolo'
              AND resource_id=?
            ORDER BY occurred_at DESC, rowid DESC
            LIMIT 1
            """,
            (f"docpresidio-fascicolo:{fascicolo.id}",),
        ).fetchone()
    assert state is not None
    state_payload = json.loads(state["payload_json"])
    assert state_payload["status"] == "complete"
    assert state_payload["document_count"] == 1
    assert len(state_payload["fascicolo_fingerprint"]) == 64

    import pct.document_intelligence.sources as source_module
    import pct.pec_pipeline as pec_pipeline_module

    with monkeypatch.context() as context:
        context.setattr(
            pec_pipeline_module,
            "_document_presidio_ai_priority_by_fascicolo",
            lambda **kwargs: (_ for _ in ()).throw(AssertionError("I testi invariati non devono essere riletti")),
        )
        context.setattr(
            source_module,
            "collect_fascicolo_document_sources",
            lambda **kwargs: (_ for _ in ()).throw(AssertionError("Il fascicolo invariato non deve essere riletto")),
        )
        second = repo.recover_missing_hearings_from_fascicolo_documents(actor="scheduler")

    assert second["checked_fascicoli"] == 0
    assert second["checked_documents"] == 0
    assert second["skipped_unchanged_fascicoli"] == 1
    assert second["skipped_unchanged_documents"] == 1
    assert second["processed_new_documents"] == 0
    assert second["errors"] == []

    fascicoli.aggiungi_documento(
        fascicolo.id,
        "Nuovo allegato.txt",
        TipoDocumento.ALLEGATO,
        b"Solo questo nuovo documento deve essere acquisito dal job successivo.",
    )
    original_get_text = DocumentAIService.get_fascicolo_document_text
    read_document_ids: list[str] = []

    def counted_get_text(self, tenant_id, fascicolo_id, document_id, user_context):
        read_document_ids.append(document_id)
        return original_get_text(self, tenant_id, fascicolo_id, document_id, user_context)

    with monkeypatch.context() as context:
        context.setattr(DocumentAIService, "get_fascicolo_document_text", counted_get_text)
        changed = repo.recover_missing_hearings_from_fascicolo_documents(actor="scheduler")

    assert changed["checked_fascicoli"] == 1
    assert changed["already_checked"] == 1
    assert changed["new_or_changed_documents"] == 1
    assert changed["processed_new_documents"] == 1
    assert changed["persisted_fascicolo_states"] == 1
    assert len(read_document_ids) == 1

    with monkeypatch.context() as context:
        context.setattr(
            source_module,
            "collect_fascicolo_document_sources",
            lambda **kwargs: (_ for _ in ()).throw(AssertionError("Il nuovo stato completo deve essere riusato")),
        )
        final = repo.recover_missing_hearings_from_fascicolo_documents(actor="scheduler")

    assert final["skipped_unchanged_fascicoli"] == 1
    assert final["skipped_unchanged_documents"] == 2
    assert final["processed_new_documents"] == 0


def test_presidio_documentale_riconosce_scheda_post_deposito_e_la_processa_una_sola_volta(tmp_path, monkeypatch):
    from pct.document_intelligence.service import DocumentAIService
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    fascicolo = fascicoli.nuovo(
        "Mandaglio c. MIM",
        TipoFascicolo.LAVORO,
        numero_rg="771",
        anno_rg=2025,
    )
    document = fascicoli.aggiungi_documento(
        fascicolo.id,
        "Documento_30446614.txt",
        TipoDocumento.ALLEGATO,
        (
            "TRIBUNALE ORDINARIO DI PALMI\n"
            "771/2025\n"
            "Ruolo Generale N. Iscritto il : 07/03/2025\n"
            "Ruolo Sezionale N. 00000772\n"
            "OGGETTO\n"
            "CONTROVERSIE IN MATERIA DI LAVORO, PREV., ASSIST. OBBLIG.\n"
            "Pubblico impiego\n"
            "retribuzione\n"
            "Num. R.G. : del Sezione : Giudice :771/202507/03/2025 01 GABUTTI CARLO\n"
            "Attori/Ricorrenti/Appellanti :\n"
            "MANDAGLIO DANIELA\n"
            "Avv.MONTAGNESE GIUSEPPE\n"
            "Resistenti/Ingiunti/Appellati :\n"
            "AVVOCATURA DISTRETTUALE DI STATO DI REGGIO CALABRIA\n"
            "MINISTERO DELL'ISTRUZIONE E DEL MERITO\n"
            "Contributo Unificato:Esente\n"
            "Udienze : Prima discussione : ALLEGATI14/07/2026\n"
        ).encode("utf-8"),
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=tmp_path / "scadenziario" / "scadenze.json",
        agenda_db_path=tmp_path / "agenda" / "appuntamenti.json",
    )

    first = repo.recover_missing_hearings_from_fascicolo_documents(actor="scheduler")
    saved = GestioneFascicoli(
        str(fascicoli_db),
        documents_dir=str(fascicoli_docs),
        studio_db=studio_db,
    ).get(fascicolo.id)

    assert first["registry_documents"] == 1
    assert first["registry_updates"] == 1
    assert first["processed_new_documents"] == 1
    assert saved.nome_cliente == "Mandaglio Daniela"
    assert saved.giudice == "Gabutti Carlo"
    assert saved.tribunale == "Tribunale di Palmi"
    assert saved.pagamenti["contributo_unificato"]["natura"] == "esenzione_contributo_unificato"
    assert "scheda_iscrizione_ruolo" in next(item for item in saved.documenti if item.id == document.id).tags

    with monkeypatch.context() as context:
        context.setattr(
            DocumentAIService,
            "get_fascicolo_document_text",
            lambda *args, **kwargs: (_ for _ in ()).throw(
                AssertionError("La scheda invariata non deve essere riletta")
            ),
        )
        second = repo.recover_missing_hearings_from_fascicolo_documents(actor="scheduler")

    assert second["registry_documents"] == 0
    assert second["registry_updates"] == 0
    assert second["processed_new_documents"] == 0
    assert second["skipped_unchanged_documents"] == 1


def test_presidio_arretrato_generico_legge_una_volta_classifica_e_non_rilegge(tmp_path):
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    fascicolo = fascicoli.nuovo("Arretrato storico", TipoFascicolo.CIVILE)
    fascicoli.aggiungi_documento(
        fascicolo.id,
        "Contratto storico generico.txt",
        TipoDocumento.CONTRATTO,
        b"Documento storico privo di segnali processuali o economici.",
    )
    saved = fascicoli.get(fascicolo.id)
    saved.pagamenti = {}
    fascicoli._salva()

    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=tmp_path / "scadenziario" / "scadenze.json",
        agenda_db_path=tmp_path / "agenda" / "appuntamenti.json",
    )

    first = repo.recover_missing_hearings_from_fascicolo_documents(limit=10, actor="scheduler")
    second = repo.recover_missing_hearings_from_fascicolo_documents(limit=10, actor="scheduler")

    assert first["inventory_classified_documents"] == 1
    assert first["processed_new_documents"] == 1
    assert first["indexed_documents"] == 1
    assert first["errors"] == []
    assert second["inventory_classified_documents"] == 0
    assert second["skipped_unchanged_fascicoli"] == 1
    assert second["skipped_unchanged_documents"] == 1


def test_vecchio_inventario_senza_testo_viene_rimesso_in_coda_una_sola_volta():
    assert _document_presidio_legacy_checked_needs_retry(
        {
            "status": "inventory_only",
            "parser_version": "2026-07-12-date-punti-mesi-incrementale",
        }
    ) is True
    assert _document_presidio_legacy_checked_needs_retry(
        {
            "status": "inventory_only",
            "parser_version": DOCUMENT_PRESIDIO_PARSER_VERSION,
        }
    ) is False
    assert _document_presidio_legacy_checked_needs_retry(
        {
            "status": "checked",
            "candidates": 1,
            "parser_version": "2026-07-12-date-punti-mesi-incrementale",
        }
    ) is True
    assert _document_presidio_legacy_checked_needs_retry(
        {
            "status": "checked",
            "candidates": 1,
            "parser_version": DOCUMENT_PRESIDIO_PARSER_VERSION,
        }
    ) is False


def test_presidio_documentale_legge_decreto_in_zip_pec_e_non_rilegge(tmp_path):
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.scadenziario import GestioneScadenziario
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    hearing_day = date.today() + timedelta(days=40)
    hearing_it = hearing_day.strftime("%d/%m/%Y")
    archive = BytesIO()
    with zipfile.ZipFile(archive, "w") as payload:
        payload.writestr(
            "Decreto fissazione udienza.txt",
            f"Il giudice fissa l'udienza per il giorno {hearing_it} alle ore 10:00.",
        )

    fascicoli = GestioneFascicoli(
        str(fascicoli_db),
        documents_dir=str(fascicoli_docs),
        studio_db=studio_db,
    )
    fascicolo = fascicoli.nuovo(
        "Fascicolo ZIP da PEC",
        TipoFascicolo.LAVORO,
        numero_rg="1900",
        anno_rg=2026,
    )
    fascicoli.aggiungi_documento(
        fascicolo.id,
        "Comunicazione udienza PEC.zip",
        TipoDocumento.ALLEGATO,
        archive.getvalue(),
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )

    first = repo.recover_missing_hearings_from_fascicolo_documents(limit=5, actor="codex-test")
    second = repo.recover_missing_hearings_from_fascicolo_documents(limit=5, actor="codex-test")

    assert first["indexed_documents"] == 1
    assert first["scheduled"] == 1
    assert any(
        item.data_scadenza == hearing_day.isoformat()
        for item in GestioneScadenziario(str(scadenziario_db), studio_db=studio_db).tutte(solo_aperte=False)
    )
    assert second["processed_new_documents"] == 0
    assert second["skipped_unchanged_fascicoli"] == 1


def test_presidio_documentale_riprende_inventario_parziale_fino_a_completamento(tmp_path):
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    fascicolo = fascicoli.nuovo("Inventario progressivo", TipoFascicolo.CIVILE)
    for index in range(2):
        fascicoli.aggiungi_documento(
            fascicolo.id,
            f"Allegato progressivo {index + 1}.txt",
            TipoDocumento.ALLEGATO,
            f"Documento numero {index + 1} senza date processuali.".encode("utf-8"),
        )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )

    first = repo.recover_missing_hearings_from_fascicolo_documents(limit=1, actor="codex-test")
    second = repo.recover_missing_hearings_from_fascicolo_documents(limit=1, actor="codex-test")
    third = repo.recover_missing_hearings_from_fascicolo_documents(limit=1, actor="codex-test")

    assert first["processed_new_documents"] == 1
    assert first["partial_fascicoli"] == 1
    assert second["processed_new_documents"] == 1
    assert second["resumed_partial_fascicoli"] == 1
    assert second["partial_fascicoli"] == 0
    assert third["processed_new_documents"] == 0
    assert third["skipped_unchanged_fascicoli"] == 1
    with repo.connect() as conn:
        state = conn.execute(
            """
            SELECT payload_json
            FROM pec_audit_log
            WHERE action='pec.document_presidio.checked'
              AND resource_type='fascicolo'
              AND resource_id=?
            ORDER BY occurred_at DESC, rowid DESC
            LIMIT 1
            """,
            (f"docpresidio-fascicolo:{fascicolo.id}",),
        ).fetchone()
    assert state is not None
    assert json.loads(state["payload_json"])["status"] == "complete"


def test_presidio_documentale_registra_udienza_remota_passata_senza_scadenza_futura(tmp_path):
    from pct.fascicoli import GestioneFascicoli, TipoAttivita, TipoDocumento, TipoFascicolo
    from pct.scadenziario import GestioneScadenziario
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    hearing_day = date.today() - timedelta(days=44)
    hearing_it = hearing_day.strftime("%d/%m/%Y")
    link = "https://teams.microsoft.com/meet/38858779158973?p=Js9ShyCOEg7O19o"

    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    fascicolo = fascicoli.nuovo(
        "Vinci Rosa Maria c. MIM",
        TipoFascicolo.LAVORO,
        nome_cliente="Vinci Rosa Maria",
        tribunale="Tribunale di Milano",
        numero_rg="1754",
        anno_rg=2026,
        controparte="MIM",
    )
    fascicoli.aggiungi_documento(
        fascicolo.id,
        "Appunti strategici causa.txt",
        TipoDocumento.ALTRO,
        b"Documento interno senza fissazione udienza.",
    )
    doc = fascicoli.aggiungi_documento(
        fascicolo.id,
        "Decreto fissazione udienza.txt",
        TipoDocumento.DECRETO,
        (
            "TRIBUNALE DI MILANO\n"
            "N. R.G. 1754/2026\n"
            f"Fissa udienza da remoto del {hearing_it} ore 10:00 con collegamento audiovisivo.\n"
            f"Link stanza virtuale: {link}\n"
        ).encode("utf-8"),
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )

    report = repo.recover_missing_hearings_from_fascicolo_documents(limit=1, actor="codex-test")

    assert report["new_or_changed_documents"] == 1
    assert report["pending_new_or_changed_documents"] == 1
    assert report["candidate_dates"] == 1
    assert report["scheduled"] == 0
    assert report["past_remote_hearings_recorded"] == 1
    assert report["errors"] == []
    assert report["items"][0]["status"] == "past_remote_hearing_recorded"
    assert report["items"][0]["document"] == "Decreto fissazione udienza.txt"
    assert GestioneScadenziario(str(scadenziario_db), studio_db=studio_db).tutte(solo_aperte=False) == []
    assert Agenda(str(agenda_db), studio_db=studio_db).tutti() == []

    saved = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db).get(fascicolo.id)
    assert saved is not None
    assert saved.data_prossima_udienza == ""
    activities = [att for att in saved.attivita if att.tipo == TipoAttivita.UDIENZA]
    assert len(activities) == 1
    assert activities[0].data == hearing_day.isoformat()
    assert activities[0].id_documento == doc.id
    assert f"Link udienza audiovisiva: {link}" in activities[0].descrizione
    assert "Fonte: documento fascicolo indicizzato da Lex AI." in activities[0].note

    second = repo.recover_missing_hearings_from_fascicolo_documents(limit=1, actor="codex-test")
    assert second["new_or_changed_documents"] == 1
    assert second["past_remote_hearings_recorded"] == 0
    saved_second = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db).get(fascicolo.id)
    assert saved_second is not None
    assert len([att for att in saved_second.attivita if att.tipo == TipoAttivita.UDIENZA]) == 1

    third = repo.recover_missing_hearings_from_fascicolo_documents(limit=1, actor="codex-test")
    assert third["new_or_changed_documents"] == 0


def test_presidio_documentale_rilegge_checked_senza_candidati_con_parser_vecchio(tmp_path):
    from pct.fascicoli import GestioneFascicoli, TipoAttivita, TipoDocumento, TipoFascicolo
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    hearing_day = date.today() - timedelta(days=44)
    hearing_it = hearing_day.strftime("%d/%m/%Y")
    link = "https://teams.microsoft.com/meet/38858779158973?p=Js9ShyCOEg7O19oPeQ"

    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    fascicolo = fascicoli.nuovo(
        "Vinci Rosa Maria c. MIM",
        TipoFascicolo.LAVORO,
        nome_cliente="Vinci Rosa Maria",
        tribunale="Tribunale di Milano",
        numero_rg="1754",
        anno_rg=2026,
        controparte="MIM",
    )
    doc = fascicoli.aggiungi_documento(
        fascicolo.id,
        "Decreto fissazione udienza.PDF",
        TipoDocumento.DECRETO,
        (
            "Tribunale di Milano\n"
            "DECRETO PER LO SVOLGIMENTO DI UDIENZA MEDIANTE COLLEGAMENTO DA REMOTO\n"
            "N. R.G. 1754/2026\n"
            "FISSA\n"
            f"l'udienza in data {hearing_it}, alle ore 10:00,\n"
            "seguente collegamento ipertestuale\n"
            "https://teams.microsoft.com/meet/38858779158973?p=Js9ShyCOEg7O19o\n"
            "PeQ [...];\n"
        ).encode("utf-8"),
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )
    resource_id = _document_presidio_checked_resource_id(
        fascicolo_id=fascicolo.id,
        document_id=doc.id,
        sha256=doc.hash_sha256,
    )
    with repo.connect() as conn:
        repo.append_audit(
            conn,
            action="pec.document_presidio.checked",
            resource_type="fascicolo_documento",
            resource_id=resource_id,
            payload={
                "fascicolo_id": fascicolo.id,
                "document_id": doc.id,
                "document_ai_id": "docai-old",
                "filename": doc.nome,
                "sha256": doc.hash_sha256,
                "candidates": 0,
                "status": "checked",
                "scan_mode": "incremental_new_or_changed_only",
            },
            actor="old-worker",
        )

    report = repo.recover_missing_hearings_from_fascicolo_documents(limit=1, actor="codex-test")

    assert report["new_or_changed_documents"] == 1
    assert report["past_remote_hearings_recorded"] == 1
    saved = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db).get(fascicolo.id)
    assert saved is not None
    activities = [att for att in saved.attivita if att.tipo == TipoAttivita.UDIENZA]
    assert len(activities) == 1
    assert f"Link udienza audiovisiva: {link}" in activities[0].descrizione

    with repo.connect() as conn:
        payloads = [
            row["payload_json"]
            for row in conn.execute(
                """
                SELECT payload_json
                FROM pec_audit_log
                WHERE action='pec.document_presidio.checked'
                  AND resource_id=?
                ORDER BY occurred_at, id
                """,
                (resource_id,),
            ).fetchall()
        ]
    assert len(payloads) == 2
    assert any(
        '"candidates":1' in payload and f'"parser_version":"{DOCUMENT_PRESIDIO_PARSER_VERSION}"' in payload
        for payload in payloads
    )
    assert repo.recover_missing_hearings_from_fascicolo_documents(limit=1, actor="codex-test")["new_or_changed_documents"] == 0


def test_presidio_documentale_non_duplica_report_con_record_ai_stesso_hash(tmp_path, monkeypatch):
    from pct.fascicoli import GestioneFascicoli, TipoAttivita, TipoDocumento, TipoFascicolo
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    hearing_day = date.today() - timedelta(days=44)
    hearing_it = hearing_day.strftime("%d/%m/%Y")

    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    fascicolo = fascicoli.nuovo(
        "Vinci Rosa Maria c. MIM",
        TipoFascicolo.LAVORO,
        nome_cliente="Vinci Rosa Maria",
        tribunale="Tribunale di Milano",
        numero_rg="1754",
        anno_rg=2026,
        controparte="MIM",
    )
    doc = fascicoli.aggiungi_documento(
        fascicolo.id,
        "Decreto fissazione udienza (originale notificato).txt",
        TipoDocumento.DECRETO,
        b"Documento gia indicizzato da Lex.",
    )
    text = (
        "DECRETO PER LO SVOLGIMENTO DI UDIENZA MEDIANTE COLLEGAMENTO DA REMOTO. "
        "N. R.G. 1754/2026. "
        f"FISSA l'udienza in data {hearing_it}, alle ore 10:00. "
        "Collegamento ipertestuale: https://teams.microsoft.com/meet/38858779158973?p=abcDEF123"
    )

    class DuplicateDocumentService:
        def process_lex_indexing_sources(self, tenant_id, fascicolo_id, sources, user_context, *, retry_errors):
            return SimpleNamespace(indexed=0, skipped=len(sources), errors=[])

        def list_fascicolo_documents(self, tenant_id, fascicolo_id, user_context):
            return [
                SimpleNamespace(id="docai-1", status="ready", sha256=doc.hash_sha256, original_filename=doc.nome),
                SimpleNamespace(id="docai-2", status="ready", sha256=doc.hash_sha256, original_filename=doc.nome),
            ]

        def get_fascicolo_document_text(self, tenant_id, fascicolo_id, document_id, user_context):
            return SimpleNamespace(text="" if document_id == "docai-1" else text)

    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )
    monkeypatch.setattr(repo, "_document_ai_service_for_fascicoli", lambda manager: DuplicateDocumentService())

    report = repo.recover_missing_hearings_from_fascicolo_documents(limit=1, actor="codex-test")

    assert report["candidate_dates"] == 1
    assert report["past_remote_hearings_recorded"] == 1
    assert report["errors"] == []
    assert len([item for item in report["items"] if item["fascicolo_id"] == fascicolo.id]) == 1
    saved = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db).get(fascicolo.id)
    assert saved is not None
    assert len([att for att in saved.attivita if att.tipo == TipoAttivita.UDIENZA]) == 1


def test_presidio_documentale_limita_fascicoli_visitati_per_tick(tmp_path, monkeypatch):
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    for index in range(3):
        fascicolo = fascicoli.nuovo(
            f"Fascicolo {index}",
            TipoFascicolo.CIVILE,
            nome_cliente=f"Cliente {index}",
            tribunale="Tribunale di Vicenza",
            numero_rg=str(1700 + index),
            anno_rg=2026,
            controparte="MIM",
        )
        fascicoli.aggiungi_documento(
            fascicolo.id,
            f"Documento {index}.txt",
            TipoDocumento.ALTRO,
            b"Documento ordinario senza udienza.",
        )

    class NoopDocumentService:
        def process_lex_indexing_sources(self, tenant_id, fascicolo_id, sources, user_context, *, retry_errors):
            return SimpleNamespace(indexed=0, skipped=len(sources), errors=[])

        def list_fascicolo_documents(self, tenant_id, fascicolo_id, user_context):
            return []

    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )
    monkeypatch.setattr(repo, "_document_ai_service_for_fascicoli", lambda manager: NoopDocumentService())

    report = repo.recover_missing_hearings_from_fascicolo_documents(limit=1, actor="codex-test")

    assert report["fascicolo_budget"] == 1
    assert report["checked_fascicoli"] == 1
    assert report["pending_fascicoli"] >= 1


def test_priorita_documentale_esclude_buste_tecniche_anche_se_contengono_udienza():
    assert _document_presidio_priority_rank_for_text(
        "CONSEGNA: Notificazione ai sensi della legge n. 53 - 1994"
    ) == 2
    assert _document_presidio_priority_rank_for_text(
        "CONSEGNA: decreto di fissazione udienza del 20/10/2026"
    ) == 2
    assert _document_presidio_priority_rank_for_text(
        "DEPOSITO TELEMATICO: Note scritte in sostituzione udienza RG 100/2026"
    ) == 2
    assert _document_presidio_priority_rank_for_text(
        "COPIA NON CRITTOGRAFATA DEPOSITO TELEMATICO: Sentenza RG 100/2026"
    ) == 2
    assert _document_presidio_priority_rank_for_text("Sentenza Tribunale n. 230/2026") == 0
    assert _document_presidio_priority_rank_for_text("Ricevuta PagoPA contributo unificato") == 0
    assert _document_presidio_priority_rank_for_text("rt_64E000GLRC2KBLVE.xml") == 1
    assert _document_presidio_priority_rank_for_text("Contratto.pdf IMPORT_ESTERNO") == 2
    assert _document_presidio_priority_rank_for_text("Relata di notifica.pdf") == 2
    assert _document_presidio_priority_rank_for_text("Ricevuta generica.pdf") == 2
    assert _document_presidio_priority_rank_for_text("Pagamento CU.pdf") == 0
    assert _document_presidio_priority_rank_for_text("Decreto.pdf IMPORT_ESTERNO") == 1
    assert _document_presidio_priority_rank_for_text("Lettera diffida.pdf IMPORT_ESTERNO") == 2


def test_presidio_documentale_prioritizza_fascicoli_con_decreto_udienza_anche_con_lotto_piccolo(tmp_path):
    from pct.fascicoli import GestioneFascicoli, TipoAttivita, TipoDocumento, TipoFascicolo
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    hearing_day = date.today() - timedelta(days=44)
    hearing_it = hearing_day.strftime("%d/%m/%Y")
    link = "https://teams.microsoft.com/meet/38858779158973?p=Js9ShyCOEg7O19o"

    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    target = fascicoli.nuovo(
        "Vinci Rosa Maria c. MIM",
        TipoFascicolo.LAVORO,
        nome_cliente="Vinci Rosa Maria",
        tribunale="Tribunale di Milano",
        numero_rg="1754",
        anno_rg=2026,
        controparte="MIM",
    )
    doc = fascicoli.aggiungi_documento(
        target.id,
        "Decreto fissazione udienza (originale notificato).txt",
        TipoDocumento.DECRETO,
        (
            "TRIBUNALE DI MILANO\n"
            "N. R.G. 1754/2026\n"
            f"Fissa udienza da remoto del {hearing_it} ore 10:00 con collegamento audiovisivo.\n"
            f"Link stanza virtuale: {link}\n"
        ).encode("utf-8"),
    )
    generic = fascicoli.nuovo(
        "Fascicolo deposito generico",
        TipoFascicolo.LAVORO,
        nome_cliente="Cliente Generico",
        tribunale="Tribunale di Vicenza",
        numero_rg="999",
        anno_rg=2026,
        controparte="MIM",
    )
    fascicoli.aggiungi_documento(
        generic.id,
        "Deposito telematico generico.txt",
        TipoDocumento.ALTRO,
        b"Documento senza udienza o collegamento.",
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )

    report = repo.recover_missing_hearings_from_fascicolo_documents(limit=1, actor="codex-test")

    assert report["new_or_changed_documents"] == 1
    assert report["past_remote_hearings_recorded"] == 1
    assert report["items"][0]["fascicolo_id"] == target.id
    assert report["items"][0]["document"] == "Decreto fissazione udienza (originale notificato).txt"
    saved = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db).get(target.id)
    assert saved is not None
    activities = [att for att in saved.attivita if att.tipo == TipoAttivita.UDIENZA]
    assert len(activities) == 1
    assert activities[0].id_documento == doc.id
    assert f"Link udienza audiovisiva: {link}" in activities[0].descrizione


def test_presidio_documentale_un_fascicolo_grande_non_monopolizza_il_lotto(tmp_path, monkeypatch):
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    grande = fascicoli.nuovo(
        "Fascicolo con molti decreti",
        TipoFascicolo.LAVORO,
        nome_cliente="Cliente Grande",
        tribunale="Tribunale di Vicenza",
        numero_rg="1000",
        anno_rg=2026,
        controparte="MIM",
    )
    for index in range(8):
        fascicoli.aggiungi_documento(
            grande.id,
            f"Decreto udienza storico {index}.txt",
            TipoDocumento.DECRETO,
            b"Documento storico senza candidato operativo.",
        )
    target = fascicoli.nuovo(
        "Vinci Rosa Maria c. MIM",
        TipoFascicolo.LAVORO,
        nome_cliente="Vinci Rosa Maria",
        tribunale="Tribunale di Vicenza",
        numero_rg="1754",
        anno_rg=2026,
        controparte="MIM",
    )
    fascicoli.aggiungi_documento(
        target.id,
        "Decreto fissazione udienza.txt",
        TipoDocumento.DECRETO,
        b"Fissa udienza da remoto del 20/05/2026 ore 10:00.",
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )

    class CountingDocumentService:
        def __init__(self):
            self.calls_by_fascicolo = {}

        def process_lex_indexing_sources(self, tenant_id, fascicolo_id, sources, user_context, *, retry_errors):
            self.calls_by_fascicolo[fascicolo_id] = self.calls_by_fascicolo.get(fascicolo_id, 0) + len(sources)
            return SimpleNamespace(indexed=len(sources), skipped=0, errors=[])

        def list_fascicolo_documents(self, tenant_id, fascicolo_id, user_context):
            return []

    service = CountingDocumentService()
    monkeypatch.setattr(repo, "_document_ai_service_for_fascicoli", lambda manager: service)

    report = repo.recover_missing_hearings_from_fascicolo_documents(limit=4, actor="codex-test")

    assert report["max_documents_per_fascicolo"] == 3
    assert report["processed_new_documents"] == 4
    assert report["pending_new_or_changed_documents"] == 5
    assert service.calls_by_fascicolo[grande.id] == 3
    assert service.calls_by_fascicolo[target.id] == 1


def test_presidio_documentale_fissazione_udienza_precede_decreto_generico(tmp_path, monkeypatch):
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    generic = fascicoli.nuovo(
        "Fascicolo con decreto generico",
        TipoFascicolo.LAVORO,
        nome_cliente="Cliente Decreto",
        tribunale="Tribunale di Vicenza",
        numero_rg="100",
        anno_rg=2026,
        controparte="MIM",
    )
    fascicoli.aggiungi_documento(
        generic.id,
        "Decreto generico.txt",
        TipoDocumento.DECRETO,
        b"Provvedimento generico senza fissazione di udienza.",
    )
    target = fascicoli.nuovo(
        "Fascicolo con udienza da leggere",
        TipoFascicolo.LAVORO,
        nome_cliente="Cliente Udienza",
        tribunale="Tribunale di Vicenza",
        numero_rg="101",
        anno_rg=2026,
        controparte="MIM",
    )
    fascicoli.aggiungi_documento(
        target.id,
        "Decreto fissazione udienza.txt",
        TipoDocumento.DECRETO,
        b"Fissa udienza da remoto del 20/05/2026 ore 10:00.",
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )

    class CountingDocumentService:
        def __init__(self):
            self.calls_order = []

        def process_lex_indexing_sources(self, tenant_id, fascicolo_id, sources, user_context, *, retry_errors):
            self.calls_order.append(fascicolo_id)
            return SimpleNamespace(indexed=len(sources), skipped=0, errors=[])

        def list_fascicolo_documents(self, tenant_id, fascicolo_id, user_context):
            return []

    service = CountingDocumentService()
    monkeypatch.setattr(repo, "_document_ai_service_for_fascicoli", lambda manager: service)

    report = repo.recover_missing_hearings_from_fascicolo_documents(limit=1, actor="codex-test")

    assert report["processed_new_documents"] == 1
    assert service.calls_order == [target.id]


def test_presidio_documentale_testo_ai_con_link_remoto_precede_decreti_generici(tmp_path, monkeypatch):
    from pct.document_intelligence.repository import DocumentAIRepository
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db_path = tmp_path / "studio.db"
    studio_db = StudioDB.get(str(studio_db_path))
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    generic = fascicoli.nuovo(
        "Fascicolo con decreto generico",
        TipoFascicolo.LAVORO,
        nome_cliente="Cliente Decreto",
        tribunale="Tribunale di Vicenza",
        numero_rg="001",
        anno_rg=2026,
        controparte="MIM",
    )
    fascicoli.aggiungi_documento(
        generic.id,
        "Decreto fissazione udienza generico.txt",
        TipoDocumento.DECRETO,
        b"Fissa udienza senza collegamento da remoto.",
    )
    target = fascicoli.nuovo(
        "Vinci Rosa Maria c. MIM",
        TipoFascicolo.LAVORO,
        nome_cliente="Vinci Rosa Maria",
        tribunale="Tribunale di Milano",
        numero_rg="1754",
        anno_rg=2026,
        controparte="MIM",
    )
    target_doc = fascicoli.aggiungi_documento(
        target.id,
        "Decreto fissazione udienza (originale notificato).txt",
        TipoDocumento.DECRETO,
        b"Documento gia indicizzato da Lex.",
    )
    DocumentAIRepository.from_sqlite_db(studio_db_path, storage_root=tmp_path / "documenti_ai")
    with sqlite3.connect(studio_db_path) as conn:
        conn.execute(
            """
            INSERT INTO fascicolo_documenti_ai
            (id, tenant_id, fascicolo_id, original_filename, safe_filename, file_type, mime_type,
             size_bytes, sha256, status, current_version_id, page_count, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "docai-target-remoto",
                "default",
                target.id,
                target_doc.nome,
                "Decreto-fissazione-udienza-originale-notificato.txt",
                "txt",
                "text/plain",
                target_doc.dimensione_bytes,
                target_doc.hash_sha256,
                "ready",
                "docaiver-target-remoto",
                1,
                "scheduler",
                "2026-07-03T09:00:00+00:00",
                "2026-07-03T09:00:00+00:00",
            ),
        )
        conn.execute(
            """
            INSERT INTO fascicolo_documenti_ai_testi
            (tenant_id, fascicolo_id, document_id, version_id, extraction_engine, text, pages_json, warnings_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "default",
                target.id,
                "docai-target-remoto",
                "docaiver-target-remoto",
                "test",
                "DECRETO PER LO SVOLGIMENTO DI UDIENZA MEDIANTE COLLEGAMENTO DA REMOTO. "
                "N. R.G. 1754/2026. FISSA l'udienza in data 20/05/2026, alle ore 10:00. "
                "Collegamento ipertestuale: https://teams.microsoft.com/meet/38858779158973",
                "[]",
                "[]",
                "2026-07-03T09:00:00+00:00",
            ),
        )

    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )

    class CountingDocumentService:
        def __init__(self):
            self.calls_order = []

        def process_lex_indexing_sources(self, tenant_id, fascicolo_id, sources, user_context, *, retry_errors):
            self.calls_order.append(fascicolo_id)
            return SimpleNamespace(indexed=len(sources), skipped=0, errors=[])

        def list_fascicolo_documents(self, tenant_id, fascicolo_id, user_context):
            return []

    service = CountingDocumentService()
    monkeypatch.setattr(repo, "_document_ai_service_for_fascicoli", lambda manager: service)

    report = repo.recover_missing_hearings_from_fascicolo_documents(limit=1, actor="codex-test")

    assert report["ai_priority_fascicoli"] == 1
    assert report["processed_new_documents"] == 1
    assert service.calls_order == [target.id]


def test_presidio_documentale_ruota_dopo_fascicolo_gia_toccato(tmp_path, monkeypatch):
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    grande = fascicoli.nuovo(
        "Fascicolo grande gia toccato",
        TipoFascicolo.LAVORO,
        nome_cliente="Cliente Grande",
        tribunale="Tribunale di Vicenza",
        numero_rg="100",
        anno_rg=2026,
        controparte="MIM",
    )
    first_doc = None
    for index in range(5):
        created = fascicoli.aggiungi_documento(
            grande.id,
            f"Decreto fissazione udienza storico {index}.txt",
            TipoDocumento.DECRETO,
            b"Fissa udienza remota gia presidiata o da verificare.",
        )
        first_doc = first_doc or created
    target = fascicoli.nuovo(
        "Fascicolo mai toccato",
        TipoFascicolo.LAVORO,
        nome_cliente="Cliente Nuovo",
        tribunale="Tribunale di Vicenza",
        numero_rg="101",
        anno_rg=2026,
        controparte="MIM",
    )
    fascicoli.aggiungi_documento(
        target.id,
        "Decreto fissazione udienza nuovo.txt",
        TipoDocumento.DECRETO,
        b"Fissa udienza da remoto del 20/05/2026 ore 10:00.",
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )
    assert first_doc is not None
    repo._append_document_presidio_checked(
        resource_id=_document_presidio_checked_resource_id(
            fascicolo_id=grande.id,
            document_id=first_doc.id,
            sha256=first_doc.hash_sha256,
        ),
        fascicolo_id=grande.id,
        document_id=first_doc.id,
        document_ai_id="",
        filename=first_doc.nome,
        sha256=first_doc.hash_sha256,
        candidates=0,
        actor="old-scheduler",
    )

    class CountingDocumentService:
        def __init__(self):
            self.calls_order = []

        def process_lex_indexing_sources(self, tenant_id, fascicolo_id, sources, user_context, *, retry_errors):
            self.calls_order.append(fascicolo_id)
            return SimpleNamespace(indexed=len(sources), skipped=0, errors=[])

        def list_fascicolo_documents(self, tenant_id, fascicolo_id, user_context):
            return []

    service = CountingDocumentService()
    monkeypatch.setattr(repo, "_document_ai_service_for_fascicoli", lambda manager: service)

    report = repo.recover_missing_hearings_from_fascicolo_documents(limit=2, actor="codex-test")

    assert report["processed_new_documents"] == 2
    assert service.calls_order[0] == target.id
    assert grande.id in service.calls_order


def test_presidio_documentale_nuovo_decreto_precede_ripresa_parziale_generica(tmp_path, monkeypatch):
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.pec_pipeline import _document_presidio_fascicolo_fingerprint
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    parziale = fascicoli.nuovo("Inventario parziale", TipoFascicolo.CIVILE)
    fascicoli.aggiungi_documento(
        parziale.id,
        "Allegato generico ancora da leggere.txt",
        TipoDocumento.ALLEGATO,
        b"Allegato senza data processuale.",
    )
    nuovo = fascicoli.nuovo("Nuovo decreto", TipoFascicolo.CIVILE)
    fascicoli.aggiungi_documento(
        nuovo.id,
        "Decreto fissazione udienza appena acquisito.txt",
        TipoDocumento.DECRETO,
        b"Fissa il termine per il deposito delle note nel giorno 06/10/2099.",
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )
    repo._append_document_presidio_fascicolo_visited(
        fascicolo_id=parziale.id,
        fascicolo_fingerprint=_document_presidio_fascicolo_fingerprint(parziale),
        document_count=1,
        actor="old-scheduler",
        status="partial",
        reason="documenti_incrementali_da_completare",
    )

    class CountingDocumentService:
        def __init__(self):
            self.calls_order = []

        def process_lex_indexing_sources(self, tenant_id, fascicolo_id, sources, user_context, *, retry_errors):
            self.calls_order.append(fascicolo_id)
            return SimpleNamespace(indexed=len(sources), skipped=0, errors=[])

        def list_fascicolo_documents(self, tenant_id, fascicolo_id, user_context):
            return []

    service = CountingDocumentService()
    monkeypatch.setattr(repo, "_document_ai_service_for_fascicoli", lambda manager: service)

    report = repo.recover_missing_hearings_from_fascicolo_documents(limit=1, actor="codex-test")

    assert report["processed_new_documents"] == 1
    assert service.calls_order == [nuovo.id]


def test_presidio_documentale_riprende_vecchio_checked_senza_status_su_decreto_udienza(tmp_path):
    from pct.fascicoli import GestioneFascicoli, TipoAttivita, TipoDocumento, TipoFascicolo
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    hearing_day = date.today() - timedelta(days=44)
    hearing_it = hearing_day.strftime("%d/%m/%Y")
    link = "https://teams.microsoft.com/meet/38858779158973?p=Js9ShyCOEg7O19o"

    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    fascicolo = fascicoli.nuovo(
        "Vinci Rosa Maria c. MIM",
        TipoFascicolo.LAVORO,
        nome_cliente="Vinci Rosa Maria",
        tribunale="Tribunale di Milano",
        numero_rg="1754",
        anno_rg=2026,
        controparte="MIM",
    )
    doc = fascicoli.aggiungi_documento(
        fascicolo.id,
        "Decreto fissazione udienza (originale notificato).txt",
        TipoDocumento.DECRETO,
        (
            "TRIBUNALE DI MILANO\n"
            "N. R.G. 1754/2026\n"
            f"Fissa udienza da remoto del {hearing_it} ore 10:00 con collegamento audiovisivo.\n"
            f"Link stanza virtuale: {link}\n"
        ).encode("utf-8"),
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )
    resource_id = _document_presidio_checked_resource_id(
        fascicolo_id=fascicolo.id,
        document_id=doc.id,
        sha256=doc.hash_sha256,
    )
    with repo.connect() as conn:
        repo.append_audit(
            conn,
            action="pec.document_presidio.checked",
            resource_type="fascicolo_documento",
            resource_id=resource_id,
            payload={
                "fascicolo_id": fascicolo.id,
                "document_id": doc.id,
                "filename": doc.nome,
                "sha256": doc.hash_sha256,
                "candidates": 0,
                "scan_mode": "incremental_new_or_changed_only",
            },
            actor="old-scheduler",
        )

    report = repo.recover_missing_hearings_from_fascicolo_documents(limit=2, actor="codex-test")

    assert report["already_checked"] == 0
    assert report["new_or_changed_documents"] == 1
    assert report["past_remote_hearings_recorded"] == 1
    saved = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db).get(fascicolo.id)
    assert saved is not None
    activities = [att for att in saved.attivita if att.tipo == TipoAttivita.UDIENZA]
    assert len(activities) == 1
    assert f"Link udienza audiovisiva: {link}" in activities[0].descrizione
    with repo.connect() as conn:
        rows = conn.execute(
            """
            SELECT payload_json
            FROM pec_audit_log
            WHERE action='pec.document_presidio.checked'
              AND resource_id=?
            ORDER BY occurred_at DESC
            """,
            (resource_id,),
        ).fetchall()
    assert len(rows) == 2
    assert any('"status":"checked"' in row[0] for row in rows)

    second = repo.recover_missing_hearings_from_fascicolo_documents(limit=1, actor="codex-test")
    assert second["new_or_changed_documents"] == 0


def test_presidio_documentale_file_non_indicizzabile_non_fallisce_job_e_viene_marcato(tmp_path, monkeypatch):
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    fascicolo = fascicoli.nuovo(
        "Ricorso lavoro con deposito grande",
        TipoFascicolo.LAVORO,
        nome_cliente="Cliente Documento Grande",
        tribunale="Tribunale di Vicenza",
        numero_rg="888",
        anno_rg=2026,
        controparte="MIM",
    )
    fascicoli.aggiungi_documento(
        fascicolo.id,
        "DEPOSITO TELEMATICO: Ricorso principale grande.eml",
        TipoDocumento.ALTRO,
        b"Messaggio PEC con allegati oltre limite.",
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )

    class OversizedDocumentService:
        calls = 0

        def process_lex_indexing_sources(self, tenant_id, fascicolo_id, sources, user_context, *, retry_errors):
            self.calls += len(sources)
            return SimpleNamespace(
                indexed=0,
                skipped=0,
                errors=[f"{sources[0].filename}: File superiore al limite configurato per i documenti AI."],
            )

        def list_fascicolo_documents(self, tenant_id, fascicolo_id, user_context):
            return []

    service = OversizedDocumentService()
    monkeypatch.setattr(repo, "_document_ai_service_for_fascicoli", lambda manager: service)

    report = repo.recover_missing_hearings_from_fascicolo_documents(actor="codex-test")

    assert report["new_or_changed_documents"] == 1
    assert report["processed_new_documents"] == 1
    assert report["errors"] == []
    assert report["skipped_non_blocking_documents"] == 1
    assert report["items"][0]["status"] == "skipped_non_blocking_document"
    with repo.connect() as conn:
        checked = conn.execute(
            "SELECT payload_json FROM pec_audit_log WHERE action='pec.document_presidio.checked'"
        ).fetchone()
    assert checked is not None
    assert '"status":"skipped_non_blocking"' in checked[0]
    assert '"reason":"file_superiore_limite_documenti_ai"' in checked[0]

    second = repo.recover_missing_hearings_from_fascicolo_documents(actor="codex-test")
    assert second["new_or_changed_documents"] == 0
    assert service.calls == 1


def test_presidio_documentale_file_sorgente_mancante_non_blocca_worker_e_viene_marcato(tmp_path, monkeypatch):
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    fascicolo = fascicoli.nuovo(
        "Ricorso lavoro con decreto udienza",
        TipoFascicolo.LAVORO,
        nome_cliente="Cliente Documento Mancante",
        tribunale="Tribunale di Vicenza",
        numero_rg="1754",
        anno_rg=2026,
        controparte="MIM",
    )
    fascicoli.aggiungi_documento(
        fascicolo.id,
        "Decreto fissazione udienza.pdf.p7m",
        TipoDocumento.DECRETO,
        b"Documento remoto da indicizzare.",
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )

    class MissingSourceService:
        calls = 0

        def process_lex_indexing_sources(self, tenant_id, fascicolo_id, sources, user_context, *, retry_errors):
            self.calls += len(sources)
            return SimpleNamespace(
                indexed=0,
                skipped=0,
                errors=[
                    f"{sources[0].filename}: [Errno 2] No such file or directory: "
                    f"'/data/tenants/studio/fascicoli/documenti/{fascicolo_id}/{sources[0].filename}'"
                ],
            )

        def list_fascicolo_documents(self, tenant_id, fascicolo_id, user_context):
            return []

    service = MissingSourceService()
    monkeypatch.setattr(repo, "_document_ai_service_for_fascicoli", lambda manager: service)

    report = repo.recover_missing_hearings_from_fascicolo_documents(actor="codex-test")

    assert report["new_or_changed_documents"] == 1
    assert report["processed_new_documents"] == 1
    assert report["errors"] == []
    assert report["skipped_non_blocking_documents"] == 1
    assert report["items"][0]["status"] == "skipped_non_blocking_document"
    assert report["items"][0]["reason"] == "file_documento_sorgente_non_trovato"
    with repo.connect() as conn:
        checked = conn.execute(
            "SELECT payload_json FROM pec_audit_log WHERE action='pec.document_presidio.checked'"
        ).fetchone()
    assert checked is not None
    assert '"status":"skipped_non_blocking"' in checked[0]
    assert '"reason":"file_documento_sorgente_non_trovato"' in checked[0]

    second = repo.recover_missing_hearings_from_fascicolo_documents(actor="codex-test")
    assert second["new_or_changed_documents"] == 0
    assert service.calls == 1


def test_presidio_documentale_indicizzato_senza_record_lex_compatibile_non_rilegge(tmp_path, monkeypatch):
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    fascicolo = fascicoli.nuovo(
        "Ricorso lavoro con record Lex non riconciliato",
        TipoFascicolo.LAVORO,
        nome_cliente="Cliente Record Lex",
        tribunale="Tribunale di Vicenza",
        numero_rg="31344",
        anno_rg=2026,
        controparte="MIM",
    )
    doc = fascicoli.aggiungi_documento(
        fascicolo.id,
        "Provvedimento acquisito senza match.txt",
        TipoDocumento.ORDINANZA,
        b"Documento letto da Lex ma restituito con identificativi non riconciliabili.",
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )

    class IndexedWithoutMatchingRecordService:
        calls = 0

        def process_lex_indexing_sources(self, tenant_id, fascicolo_id, sources, user_context, *, retry_errors):
            self.calls += len(sources)
            return SimpleNamespace(indexed=1, skipped=0, errors=[])

        def list_fascicolo_documents(self, tenant_id, fascicolo_id, user_context):
            return [
                SimpleNamespace(
                    id="docai-non-compatibile",
                    status="ready",
                    sha256="sha256-non-corrispondente",
                    original_filename="Altro documento.txt",
                    safe_filename="Altro documento.txt",
                )
            ]

        def get_fascicolo_document_text(self, tenant_id, fascicolo_id, document_id, user_context):
            raise AssertionError("Un record non riconciliato non deve essere letto come fonte del documento")

    service = IndexedWithoutMatchingRecordService()
    monkeypatch.setattr(repo, "_document_ai_service_for_fascicoli", lambda manager: service)

    report = repo.recover_missing_hearings_from_fascicolo_documents(actor="codex-test")

    assert report["new_or_changed_documents"] == 1
    assert report["indexed_documents"] == 1
    assert report["indexed_without_matching_record"] == 1
    assert report["partial_fascicoli"] == 0
    assert report["pending_fascicoli"] == 0
    assert report["items"][0]["status"] == "indexed_without_matching_record"
    resource_id = _document_presidio_checked_resource_id(
        fascicolo_id=fascicolo.id,
        document_id=doc.id,
        sha256=doc.hash_sha256,
    )
    with repo.connect() as conn:
        checked = conn.execute(
            """
            SELECT payload_json
            FROM pec_audit_log
            WHERE action='pec.document_presidio.checked'
              AND resource_type='fascicolo_documento'
              AND resource_id=?
            """,
            (resource_id,),
        ).fetchone()
        fascicolo_state = conn.execute(
            """
            SELECT payload_json
            FROM pec_audit_log
            WHERE action='pec.document_presidio.checked'
              AND resource_type='fascicolo'
            ORDER BY occurred_at DESC, rowid DESC
            LIMIT 1
            """
        ).fetchone()
    assert checked is not None
    checked_payload = json.loads(checked["payload_json"])
    assert checked_payload["status"] == "indexed_without_matching_record"
    assert checked_payload["reason"] == "record_lex_non_riconciliato"
    assert fascicolo_state is not None
    assert json.loads(fascicolo_state["payload_json"])["status"] == "complete"

    second = repo.recover_missing_hearings_from_fascicolo_documents(actor="codex-test")
    assert second["new_or_changed_documents"] == 0
    assert second["skipped_unchanged_fascicoli"] == 1
    assert service.calls == 1


def test_presidio_documentale_lock_sqlite_rinvia_senza_marcare_letto(tmp_path, monkeypatch):
    from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    fascicolo = fascicoli.nuovo(
        "Ricorso lavoro con documento da riprendere",
        TipoFascicolo.LAVORO,
        nome_cliente="Cliente Lock",
        tribunale="Tribunale di Vicenza",
        numero_rg="697",
        anno_rg=2025,
        controparte="MIM",
    )
    fascicoli.aggiungi_documento(
        fascicolo.id,
        "Ordinanza udienza.txt",
        TipoDocumento.ORDINANZA,
        b"Fissa udienza da remoto del 23/09/2026 ore 09:30.",
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )

    class LockedDocumentService:
        calls = 0

        def process_lex_indexing_sources(self, tenant_id, fascicolo_id, sources, user_context, *, retry_errors):
            self.calls += len(sources)
            return SimpleNamespace(
                indexed=0,
                skipped=0,
                errors=["Ordinanza udienza.txt: indicizzazione non completata (database is locked)"],
            )

        def list_fascicolo_documents(self, tenant_id, fascicolo_id, user_context):
            return []

    locked_service = LockedDocumentService()
    monkeypatch.setattr(repo, "_document_ai_service_for_fascicoli", lambda manager: locked_service)

    report = repo.recover_missing_hearings_from_fascicolo_documents(actor="codex-test")

    assert report["new_or_changed_documents"] == 1
    assert report["processed_new_documents"] == 1
    assert report["retry_locked_documents"] == 1
    assert report["transient_errors"]
    assert report["errors"] == []
    with repo.connect() as conn:
        checked_documents = conn.execute(
            """
            SELECT COUNT(*)
            FROM pec_audit_log
            WHERE action='pec.document_presidio.checked'
              AND resource_type='fascicolo_documento'
            """
        ).fetchone()[0]
        pending_state = conn.execute(
            """
            SELECT payload_json
            FROM pec_audit_log
            WHERE action='pec.document_presidio.checked'
              AND resource_type='fascicolo'
            ORDER BY occurred_at DESC, rowid DESC
            LIMIT 1
            """
        ).fetchone()
    assert checked_documents == 0
    assert pending_state is not None
    assert json.loads(pending_state["payload_json"])["status"] == "partial"

    second = repo.recover_missing_hearings_from_fascicolo_documents(actor="codex-test")
    assert second["new_or_changed_documents"] == 1
    assert locked_service.calls == 2


def test_presidio_documentale_legge_documenti_nuovi_anche_con_scadenza_gia_presente(tmp_path, monkeypatch):
    from pct.fascicoli import GestioneFascicoli, TipoAttivita, TipoDocumento, TipoFascicolo
    from pct.scadenziario import GestioneScadenziario, TipoTermine
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_docs = tmp_path / "fascicoli" / "documenti"
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    agenda_db = tmp_path / "agenda" / "appuntamenti.json"
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    prefixed_day = date.today() + timedelta(days=15)
    hearing_day = date.today() + timedelta(days=32)
    hearing_it = hearing_day.strftime("%d/%m/%Y")
    link = "https://meet.google.com/abc-defg-hij"

    fascicoli = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db)
    target = fascicoli.nuovo(
        "Ricorso lavoro da presidiare",
        TipoFascicolo.LAVORO,
        nome_cliente="Cliente Da Presidiare",
        tribunale="Tribunale di Vicenza",
        numero_rg="101",
        anno_rg=2026,
        controparte="MIM",
    )
    target_doc = fascicoli.aggiungi_documento(
        target.id,
        "Ordinanza fissazione udienza.txt",
        TipoDocumento.ORDINANZA,
        (
            f"Il giudice fissa udienza da remoto del {hearing_it} ore 11:15 "
            f"con collegamento audiovisivo al link {link}."
        ).encode("utf-8"),
    )

    prefixed = fascicoli.nuovo(
        "Ricorso lavoro gia presidiato",
        TipoFascicolo.LAVORO,
        nome_cliente="Cliente Gia Presidiato",
        tribunale="Tribunale di Vicenza",
        numero_rg="100",
        anno_rg=2026,
        controparte="MIM",
    )
    fascicoli.aggiungi_documento(
        prefixed.id,
        "Verbale gia presidiato.txt",
        TipoDocumento.VERBALE,
        f"Si fissa udienza da remoto del {hearing_it} ore 10:00. Collegamento: {link}".encode("utf-8"),
    )
    fascicoli.aggiungi_attivita(
        prefixed.id,
        TipoAttivita.UDIENZA,
        prefixed_day.isoformat(),
        "Udienza gia presente da presidio PEC",
    )
    GestioneScadenziario(str(scadenziario_db), studio_db=studio_db).nuova(
        titolo="Udienza gia presente da presidio PEC",
        tipo=TipoTermine.UDIENZA,
        data_scadenza=prefixed_day.isoformat(),
        id_fascicolo=prefixed.id,
        source_event_type="pec_audit",
    )

    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=fascicoli_docs,
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
    )

    report = repo.recover_missing_hearings_from_fascicolo_documents(limit=2, actor="codex-test")

    assert report["checked_fascicoli"] == 2
    assert report["skipped_prefixed_deadline"] == 0
    assert report["new_or_changed_documents"] == 2
    assert report["processed_new_documents"] == 2
    assert report["pending_new_or_changed_documents"] == 0
    assert report["scheduled"] == 2
    assert report["partial_fascicoli"] == 0
    with repo.connect() as conn:
        prefixed_state = conn.execute(
            """
            SELECT payload_json
            FROM pec_audit_log
            WHERE action='pec.document_presidio.checked'
              AND resource_type='fascicolo'
              AND resource_id=?
            ORDER BY occurred_at DESC, rowid DESC
            LIMIT 1
            """,
            (f"docpresidio-fascicolo:{prefixed.id}",),
        ).fetchone()
    assert prefixed_state is not None
    prefixed_payload = json.loads(prefixed_state["payload_json"])
    assert prefixed_payload["status"] == "complete"
    assert prefixed_payload["resume_after"] == ""

    import pct.document_intelligence.sources as source_module
    import pct.pec_pipeline as pec_pipeline_module

    with monkeypatch.context() as context:
        context.setattr(
            pec_pipeline_module,
            "_document_presidio_ai_priority_by_fascicolo",
            lambda **kwargs: (_ for _ in ()).throw(AssertionError("Nessun testo invariato deve essere riletto")),
        )
        context.setattr(
            source_module,
            "collect_fascicolo_document_sources",
            lambda **kwargs: (_ for _ in ()).throw(AssertionError("Nessun fascicolo invariato deve essere riletto")),
        )
        second = repo.recover_missing_hearings_from_fascicolo_documents(limit=2, actor="codex-test")

    assert second["checked_fascicoli"] == 0
    assert second["skipped_unchanged_fascicoli"] == 2
    assert second["skipped_deferred_fascicoli"] == 0

    scadenze = GestioneScadenziario(str(scadenziario_db), studio_db=studio_db).tutte(solo_aperte=False)
    created = [item for item in scadenze if item.id_fascicolo == target.id]
    assert len(created) == 1
    scadenza = created[0]
    assert scadenza.id_fascicolo == target.id
    assert scadenza.tipo == TipoTermine.UDIENZA
    assert scadenza.remote_hearing_url == link
    assert scadenza.source_event_type == "fascicolo_documenti_audit"
    prefixed_created = [
        item
        for item in scadenze
        if item.id_fascicolo == prefixed.id and item.data_scadenza == hearing_day.isoformat()
    ]
    assert len(prefixed_created) == 1

    agenda_items = Agenda(str(agenda_db), studio_db=studio_db).tutti()
    assert len(agenda_items) == 2
    target_agenda = next(item for item in agenda_items if item.id == scadenza.id_appuntamento)
    assert target_agenda.cliente == "Cliente Da Presidiare"
    assert target_agenda.procedimento == "RG 101/2026"

    saved = GestioneFascicoli(str(fascicoli_db), documents_dir=str(fascicoli_docs), studio_db=studio_db).get(target.id)
    assert saved is not None
    assert saved.data_prossima_udienza == hearing_day.isoformat()
    assert any(att.tipo == TipoAttivita.UDIENZA and att.id_documento == target_doc.id for att in saved.attivita)


def test_presidio_documentale_worker_usa_sqlite_documenti_ai_se_studio_db_sola_lettura(tmp_path):
    from pct.storage import StudioDB

    fascicoli_db = tmp_path / "fascicoli" / "fascicoli.json"
    fascicoli_db.parent.mkdir(parents=True, exist_ok=True)
    fascicoli_db.write_text("[]", encoding="utf-8")
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    studio_db.conn.execute("PRAGMA query_only=ON")
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        fascicoli_db_path=fascicoli_db,
        fascicoli_docs_path=tmp_path / "fascicoli" / "documenti",
    )

    service = repo._document_ai_service_for_fascicoli(SimpleNamespace())

    assert service.repository.backend_kind == "sqlite"
    assert Path(service.repository.structured_db.db_path) == tmp_path / "fascicoli" / "documenti_ai" / "documenti_ai.sqlite"
    assert service.repository.storage_root == tmp_path / "fascicoli" / "documenti_ai"


def test_lex_operational_tools_expose_pec_audit_control_context(tmp_path):
    repo = PecAuditRepository(tmp_path / "pec_audit.sqlite", tenant_id="default")
    ingest_synthetic_dataset(repo)
    context = resolve_query_context(user=_User(), studio=SimpleNamespace(slug="default"))
    tools = OperationalKnowledgeTools(repositories={"pec_audit": repo})

    result = tools.list_pec_audit_messages(context, query="GIUDICE", limit=5)

    assert result.ok
    assert result.data
    record = result.data[0]
    assert record["event_type"] == "notifica_giudice_pace"
    assert record["agent_questions"]
    assert record["normative_references"]
    assert any(source.source_id == "pec_audit" for source in result.sources)

    dettaglio = tools.get_pec_audit_message(record["id"], context)
    assert dettaglio.ok and dettaglio.data[0]["id"] == record["id"]
    assert dettaglio.data[0]["confidence"]
    assert not tools.get_pec_audit_message("inesistente", context).ok

    casella = sql_mailbox(str(tmp_path / "email" / "casella.json"))
    intestazione = repo.get_message_detail(record["id"])["message"]["message_id_header"]
    casella.aggiungi(EmailRicevuta(id="PEC-COLLEGATA", oggetto="Riscontro locale", message_id=intestazione))
    casella.aggiungi(EmailRicevuta(id="PEC-ESTRANEA", oggetto="Messaggio senza analisi", message_id="<estranea@example.test>"))
    tools.repositories["email_pec"] = casella
    collegato = tools.get_pec_audit_for_email("PEC-COLLEGATA", context)
    assert collegato.ok and collegato.data[0]["id"] == record["id"]
    non_collegato = tools.get_pec_audit_for_email("PEC-ESTRANEA", context)
    assert not non_collegato.ok and not non_collegato.data
    assert "non ha ancora un controllo" in non_collegato.coverage_gaps[0]

    altro_studio = PecAuditRepository(tmp_path / "pec_audit.sqlite", tenant_id="altro-studio")
    strumenti_altro_studio = OperationalKnowledgeTools(repositories={"pec_audit": altro_studio, "email_pec": casella})
    assert not strumenti_altro_studio.get_pec_audit_for_email("PEC-COLLEGATA", context).ok


def test_pec_api_demo_digest_mime_and_quick_action(tmp_path, monkeypatch):
    from web.blueprints.pec_pipeline_api import pec_pipeline_api

    paths = {
        "EMAIL_CASELLA_DB": tmp_path / "email" / "casella.json",
        "PEC_AUDIT_DB": tmp_path / "email" / "pec_audit.sqlite",
        "CLIENTI_DB": tmp_path / "clienti" / "anagrafica.json",
        "FASCICOLI_DB": tmp_path / "fascicoli" / "fascicoli.json",
        "FASCICOLI_DOCS": tmp_path / "fascicoli" / "documenti",
        "SCADENZIARIO_DB": tmp_path / "scadenziario" / "scadenze.json",
        "AGENDA_DB": tmp_path / "agenda" / "appuntamenti.json",
        "NOTIFICATIONS_DB": tmp_path / "notifications" / "notifications.db",
    }

    def fake_tenant_data_path(key, default, *aliases, require_tenant=True):
        value = paths.get(key)
        if not value:
            raise AssertionError(f"Path tenant non atteso: {key}")
        value.parent.mkdir(parents=True, exist_ok=True)
        return str(value)

    app = Flask(__name__)
    app.secret_key = "test"
    app.register_blueprint(pec_pipeline_api, url_prefix="/api/pec")
    monkeypatch.setattr("web.blueprints.pec_pipeline_api.tenant_data_path", fake_tenant_data_path)

    from pct.clienti import GestioneClienti, TipoCliente
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo

    cliente = GestioneClienti(str(paths["CLIENTI_DB"])).nuovo(TipoCliente.PERSONA_FISICA, nome="Mario", cognome="Rossi")
    fascicoli = GestioneFascicoli(str(paths["FASCICOLI_DB"]), documents_dir=str(paths["FASCICOLI_DOCS"]))
    fascicolo = fascicoli.nuovo("Ricorso Rossi", TipoFascicolo.CIVILE, id_cliente=cliente.id, nome_cliente=cliente.nome_completo)

    @app.before_request
    def _inject_user():
        g.utente_corrente = _User()
        g.tenant_slug = "default"
        g.data_paths = {
            "PEC_AUDIT_DB": str(paths["PEC_AUDIT_DB"]),
            "NOTIFICATIONS_DB": str(paths["NOTIFICATIONS_DB"]),
        }

    client = app.test_client()
    demo = client.post("/api/pec/demo/ingest")
    assert demo.status_code == 200
    assert demo.get_json()["data"]["digest"]["new_messages"] == 5

    listing = client.get("/api/pec/messages")
    assert listing.status_code == 200
    rows = listing.get_json()["data"]
    assert len(rows) == 5
    notice_id = next(row["id"] for row in rows if row["validation_report"]["event_type"] == "notifica_giudice_pace")

    refreshed = client.post(f"/api/pec/messages/{notice_id}/riesegui-controllo")
    assert refreshed.status_code == 200
    refreshed_payload = refreshed.get_json()
    assert refreshed_payload["ok"] is True
    assert refreshed_payload["message_id"] == notice_id
    assert [step["step"] for step in refreshed_payload["steps"]] == [
        "parse",
        "classify",
        "ocr",
        "signcheck",
        "validate",
        "link",
    ]
    assert refreshed_payload["message"] == "Controllo PEC aggiornato sul messaggio e sugli allegati originali."

    mime = client.get(f"/api/pec/messages/{notice_id}/mime")
    assert mime.status_code == 200
    assert mime.headers["X-IUSENTRA-MIME-SHA256"]
    assert b"GIUDICE DI PACE" in mime.data

    request_missing = client.post(f"/api/pec/messages/{notice_id}/richiedi-allegato-mancante")
    assert request_missing.status_code == 200
    assert request_missing.get_json()["ok"] is True
    from pct.scadenziario import GestioneScadenziario
    from pct.agenda import Agenda, TipoAppuntamento

    past_schedule = client.post(f"/api/pec/messages/{notice_id}/schedula-scadenza", json={"data_scadenza": "2000-01-15"})
    assert past_schedule.status_code == 409
    past_payload = past_schedule.get_json()
    assert past_payload["expired"] is True
    assert past_payload["message"] == "Termine già superato: non riportato in scadenziario o agenda."
    assert GestioneScadenziario(str(paths["SCADENZIARIO_DB"])).tutte(solo_aperte=False) == []

    schedule = client.post(f"/api/pec/messages/{notice_id}/schedula-scadenza", json={"data_scadenza": "2030-01-15"})
    assert schedule.status_code == 200
    schedule_payload = schedule.get_json()
    assert schedule_payload["ok"] is True
    assert schedule_payload["due_date"]
    assert schedule_payload["agenda"]["ok"] is True
    assert schedule_payload["agenda"]["agenda_id"]
    assert schedule_payload["notification"]["created"] is True
    assert schedule_payload["notification"]["pushConfigured"] is False

    scadenze = GestioneScadenziario(str(paths["SCADENZIARIO_DB"])).tutte(solo_aperte=False)
    marker = f"PEC_AUDIT:{notice_id}"
    notice_deadlines = [item for item in scadenze if marker in item.note]
    assert len(notice_deadlines) == 1
    assert notice_deadlines[0].id_appuntamento == schedule_payload["agenda"]["agenda_id"]
    assert notice_deadlines[0].deadline_profile_code == "PEC_AUTO_PRESIDIO"
    assert notice_deadlines[0].operational_due_at.startswith("2030-01-15")
    assert notice_deadlines[0].legal_due_at == ""
    agenda_items = [item for item in Agenda(str(paths["AGENDA_DB"])).tutti() if not item.external_uid.startswith("PEC_RICEZIONE:")]
    assert len(agenda_items) == 1
    assert agenda_items[0].tipo == TipoAppuntamento.SCADENZA
    assert agenda_items[0].external_uid == f"PEC_AUDIT:{notice_id}:deadline"
    assert agenda_items[0].external_provider == "pec_audit"
    with sqlite3.connect(paths["NOTIFICATIONS_DB"]) as conn:
        row = conn.execute(
            "SELECT title, href, source_type, source_id FROM notifications WHERE dedupe_key=?",
            (f"PEC_AUDIT:{notice_id}:deadline",),
        ).fetchone()
    assert row is not None
    assert row[0] == "Scadenza PEC registrata"
    assert row[1] == f"/agenda/{schedule_payload['agenda']['agenda_id']}"
    assert row[2] == "pec_deadline"
    assert row[3] == notice_id

    schedule_again = client.post(f"/api/pec/messages/{notice_id}/schedula-scadenza", json={"data_scadenza": "2030-01-15"})
    assert schedule_again.status_code == 200
    assert schedule_again.get_json()["already_exists"] is True
    assert schedule_again.get_json()["notification"]["created"] is False
    assert len([item for item in Agenda(str(paths["AGENDA_DB"])).tutti() if not item.external_uid.startswith("PEC_RICEZIONE:")]) == 1

    prepare_save = client.post(
        f"/api/pec/messages/{notice_id}/salva-fascicolo",
        json={"prepara": True, "nome": "Mario", "cognome": "Rossi"},
    )
    assert prepare_save.status_code == 200
    prepare_payload = prepare_save.get_json()
    assert prepare_payload["requires_confirmation"] is True
    assert prepare_payload["candidates"][0]["id"] == fascicolo.id

    direct_fascicolo = fascicoli.nuovo("Ricorso Bianchi", TipoFascicolo.CIVILE, id_cliente="", nome_cliente="Bianchi Luisa")
    prepare_direct = client.post(
        f"/api/pec/messages/{notice_id}/salva-fascicolo",
        json={"prepara": True, "nome": "Luisa Bianchi", "cognome": ""},
    )
    assert prepare_direct.status_code == 200
    direct_payload = prepare_direct.get_json()
    assert direct_payload["requires_confirmation"] is True
    assert direct_payload["candidates"][0]["id"] == direct_fascicolo.id

    confirm_save = client.post(f"/api/pec/messages/{notice_id}/salva-fascicolo", json={"fascicolo_id": fascicolo.id})
    assert confirm_save.status_code == 200
    confirm_payload = confirm_save.get_json()
    assert confirm_payload["ok"] is True
    assert confirm_payload["message"] == "MIME PEC salvato nel fascicolo."

    saved = GestioneFascicoli(str(paths["FASCICOLI_DB"]), documents_dir=str(paths["FASCICOLI_DOCS"])).get(fascicolo.id)
    assert saved is not None
    assert any(doc.msg_id_portale == notice_id and doc.fonte_documento == "PEC_AUDIT_PIPELINE" for doc in saved.documenti)

    digest = client.get("/api/pec/digest")
    assert digest.status_code == 200
    assert digest.get_json()["data"]["new_messages"] == 5


def test_pec_api_usa_tenant_autenticato_per_audit_multi_studio(tmp_path):
    from pct.tenant import GestioneTenant
    from tests.test_web_bootstrap import _cfg_web, _write_studio_config
    from web.app import create_app
    from web.services.tenant_legacy_bootstrap import bootstrap_legacy_tenant_runtime_data

    _write_studio_config(tmp_path / "config" / "studio.json")
    app = create_app({**_cfg_web(tmp_path), "MULTI_TENANT": True})
    manager = GestioneTenant(app.config["TENANTS_REGISTRY"])
    studio_a = manager.crea("Studio PEC A", "studio-pec-a")
    studio_b = manager.crea("Studio PEC B", "studio-pec-b")
    manager.aggiorna(studio_a.slug, api_key="pec-a-key")
    manager.aggiorna(studio_b.slug, api_key="pec-b-key")
    bootstrap_legacy_tenant_runtime_data(app, tenant_slug=studio_a.slug)
    bootstrap_legacy_tenant_runtime_data(app, tenant_slug=studio_b.slug)

    headers_a = {"X-API-Key": "pec-a-key", "X-Tenant-Slug": studio_a.slug}
    headers_b = {"X-API-Key": "pec-b-key", "X-Tenant-Slug": studio_b.slug}

    with app.test_client() as client:
        ingest_a = client.post("/api/pec/demo/ingest", headers=headers_a)
        ingest_b = client.post("/api/pec/demo/ingest", headers=headers_b)
        listing_a = client.get("/api/pec/messages", headers=headers_a)
        listing_b = client.get("/api/pec/messages", headers=headers_b)

    assert ingest_a.status_code == 200
    assert ingest_b.status_code == 200
    assert listing_a.status_code == 200
    assert listing_b.status_code == 200
    assert len(listing_a.get_json()["data"]) == 5
    assert len(listing_b.get_json()["data"]) == 5

    paths_a = manager.percorsi_dati(studio_a.slug, reconcile_aliases=False)
    paths_b = manager.percorsi_dati(studio_b.slug, reconcile_aliases=False)
    audit_db_a = paths_a.get("PEC_AUDIT_DB") or Path(paths_a["EMAIL_CASELLA_DB"]).parent / "pec_audit.sqlite"
    audit_db_b = paths_b.get("PEC_AUDIT_DB") or Path(paths_b["EMAIL_CASELLA_DB"]).parent / "pec_audit.sqlite"
    for db_path, expected_slug in ((audit_db_a, studio_a.slug), (audit_db_b, studio_b.slug)):
        with sqlite3.connect(db_path) as conn:
            tenant_ids = {row[0] for row in conn.execute("SELECT DISTINCT tenant_id FROM pec_messages")}
        assert tenant_ids == {expected_slug}


def test_pec_api_acquisisce_mime_locale_da_casella_storica(tmp_path, monkeypatch):
    from email.message import EmailMessage

    from pct.email_client import CartellaEmail
    from web.blueprints.pec_pipeline_api import pec_pipeline_api

    paths = {
        "EMAIL_CASELLA_DB": tmp_path / "email" / "casella.json",
        "PEC_AUDIT_DB": tmp_path / "email" / "pec_audit.sqlite",
        "CLIENTI_DB": tmp_path / "clienti" / "anagrafica.json",
        "FASCICOLI_DB": tmp_path / "fascicoli" / "fascicoli.json",
        "FASCICOLI_DOCS": tmp_path / "fascicoli" / "documenti",
        "SCADENZIARIO_DB": tmp_path / "scadenziario" / "scadenze.json",
        "AGENDA_DB": tmp_path / "agenda" / "appuntamenti.json",
        "NOTIFICATIONS_DB": tmp_path / "notifications" / "notifications.db",
    }

    def fake_tenant_data_path(key, default, *aliases, require_tenant=True):
        value = paths.get(key)
        if not value:
            raise AssertionError(f"Path tenant non atteso: {key}")
        value.parent.mkdir(parents=True, exist_ok=True)
        return str(value)

    msg = EmailMessage()
    msg["From"] = "posta-certificata@legalmail.it"
    msg["To"] = "studio@example.pec.it"
    msg["Subject"] = "POSTA CERTIFICATA: ACCETTAZIONE DEPOSITO TELEMATICO RG: 98/2026"
    msg["Message-ID"] = "<legacy-pec-98-2026@example.test>"
    msg.set_content("Messaggio di posta certificata. ACCETTAZIONE DEPOSITO TELEMATICO RG: 98/2026.")
    msg.add_attachment(b"<EsitoAtto><Stato>ACCETTATO</Stato></EsitoAtto>", maintype="application", subtype="xml", filename="EsitoAtto.xml")
    msg.add_attachment(b"<daticert><msgid>legacy-pec-98</msgid></daticert>", maintype="application", subtype="xml", filename="daticert.xml")
    raw_mime = msg.as_bytes()

    gestore = sql_mailbox(str(paths["EMAIL_CASELLA_DB"]))
    eml_info = gestore._salva_eml_originale("MAIL-LEGACY-PEC", raw_mime)
    gestore.aggiungi(
        EmailRicevuta(
            id="MAIL-LEGACY-PEC",
            cartella=CartellaEmail.INBOX,
            stato=StatoEmail.NON_LETTA,
            mittente="Per conto di: tribunale.palmi@civile.ptel.giustiziacert.it",
            destinatari="studio@example.pec.it",
            oggetto="POSTA CERTIFICATA: ACCETTAZIONE DEPOSITO TELEMATICO RG: 98/2026",
            corpo_testo="Messaggio di posta certificata. ACCETTAZIONE DEPOSITO TELEMATICO RG: 98/2026.",
            allegati=[
                {"nome": "EsitoAtto.xml", "mime": "application/xml", "size": 49},
                {"nome": "daticert.xml", "mime": "application/xml", "size": 48},
            ],
            eml_file=eml_info["eml_file"],
            eml_sha256=eml_info["eml_sha256"],
        )
    )

    app = Flask(__name__)
    app.config["STORAGE_MODE_DEFAULT"] = "SQLITE"
    app.secret_key = "test"
    app.register_blueprint(pec_pipeline_api, url_prefix="/api/pec")
    monkeypatch.setattr("web.blueprints.pec_pipeline_api.tenant_data_path", fake_tenant_data_path)

    @app.before_request
    def _inject_user():
        g.utente_corrente = _User()
        g.tenant_slug = "default"
        g.data_paths = {
            "PEC_AUDIT_DB": str(paths["PEC_AUDIT_DB"]),
            "NOTIFICATIONS_DB": str(paths["NOTIFICATIONS_DB"]),
        }

    client = app.test_client()
    single = client.post("/api/pec/email/MAIL-LEGACY-PEC/acquisisci")
    assert single.status_code == 200
    single_payload = single.get_json()
    assert single_payload["ok"] is True
    assert single_payload["pec_message_id"]

    repo = PecAuditRepository(paths["PEC_AUDIT_DB"], tenant_id="default")
    rows = repo.list_messages(limit=20)
    assert len(rows) == 1
    assert rows[0]["validation_report"]["event_type"] == "pct_deposito"

    massivo = client.post("/api/pec/email/acquisisci-locali?limit=20")
    assert massivo.status_code == 200
    massivo_payload = massivo.get_json()
    assert massivo_payload["ok"] is True
    assert massivo_payload["acquired"] == 0
    assert massivo_payload["duplicates"] == 0
    assert massivo_payload["skipped_already_presided"] == 1
    assert massivo_payload["deadline_report"]["created"] + massivo_payload["deadline_report"]["already_exists"] == 0
    assert massivo_payload["deadline_report"]["agenda_linked"] == 0
    assert massivo_payload["has_more"] is False
    assert massivo_payload["status"] == "completed"
    assert massivo_payload["local_acquire"]["items"] == []
    assert massivo_payload["workers"]["processed"] == 0
    assert "Nessuna nuova PEC da presidiare" in massivo_payload["messaggio"]
    from web.services.react_email_bridge import build_react_email_payload

    react_payload = build_react_email_payload(db_path=str(paths["EMAIL_CASELLA_DB"]), tenant_id="default")
    assert react_payload["summary"]["warnings"] == 0
    assert react_payload["items"][0]["pecPresidiata"] is True
    from pct.scadenziario import GestioneScadenziario
    from pct.agenda import Agenda

    scadenze = GestioneScadenziario(str(paths["SCADENZIARIO_DB"])).tutte(solo_aperte=False)
    assert len(scadenze) == 0
    assert len(Agenda(str(paths["AGENDA_DB"])).tutti()) == 0


def test_pec_api_acquisisci_locali_prosegue_a_blocchi_e_azzera_presidio(tmp_path, monkeypatch):
    from pct.email_client import CartellaEmail
    from web.blueprints.pec_pipeline_api import pec_pipeline_api
    from web.services.react_email_bridge import build_react_email_payload

    paths = {
        "EMAIL_CASELLA_DB": tmp_path / "email" / "casella.json",
        "PEC_AUDIT_DB": tmp_path / "email" / "pec_audit.sqlite",
        "CLIENTI_DB": tmp_path / "clienti" / "anagrafica.json",
        "FASCICOLI_DB": tmp_path / "fascicoli" / "fascicoli.json",
        "FASCICOLI_DOCS": tmp_path / "fascicoli" / "documenti",
        "SCADENZIARIO_DB": tmp_path / "scadenziario" / "scadenze.json",
        "AGENDA_DB": tmp_path / "agenda" / "appuntamenti.json",
    }

    def fake_tenant_data_path(key, default, *aliases, require_tenant=True):
        value = paths.get(key)
        if not value:
            raise AssertionError(f"Path tenant non atteso: {key}")
        value.parent.mkdir(parents=True, exist_ok=True)
        return str(value)

    gestore = sql_mailbox(str(paths["EMAIL_CASELLA_DB"]))
    for index in range(3):
        gestore.aggiungi(
            EmailRicevuta(
                id=f"MAIL-PRESIDIO-{index}",
                cartella=CartellaEmail.INBOX,
                stato=StatoEmail.NON_LETTA,
                mittente="cancelleria@giustiziacert.it",
                destinatari="studio@example.pec.it",
                oggetto=f"POSTA CERTIFICATA: comunicazione cancelleria {index}",
                data=f"2026-06-0{index + 1}T09:00:00",
                corpo_testo="Messaggio di posta certificata con daticert.xml da controllare.",
                allegati=[{"nome": "daticert.xml", "mime": "application/xml", "size": 20}],
                message_id=f"<presidio-{index}@pec.test>",
                stato_pct="WARN_CONTROLLI",
            )
        )

    app = Flask(__name__)
    app.config["STORAGE_MODE_DEFAULT"] = "SQLITE"
    app.secret_key = "test"
    app.register_blueprint(pec_pipeline_api, url_prefix="/api/pec")
    monkeypatch.setattr("web.blueprints.pec_pipeline_api.tenant_data_path", fake_tenant_data_path)

    @app.before_request
    def _inject_user():
        g.utente_corrente = _User()
        g.tenant_slug = "default"
        g.data_paths = {"PEC_AUDIT_DB": str(paths["PEC_AUDIT_DB"])}

    client = app.test_client()
    first = client.post("/api/pec/email/acquisisci-locali?limit=20&batch_size=1")
    assert first.status_code == 200
    first_payload = first.get_json()
    assert first_payload["has_more"] is True
    assert first_payload["cursor_index"] < first_payload["total_emails"]
    run_id = first_payload["run_id"]

    payload = first_payload
    for _ in range(5):
        if not payload["has_more"]:
            break
        response = client.post(f"/api/pec/email/acquisisci-locali?limit=20&batch_size=1&run_id={run_id}")
        assert response.status_code == 200
        payload = response.get_json()

    assert payload["has_more"] is False
    assert payload["status"] == "completed"
    assert payload["skipped_missing_mime"] == 0

    repo = PecAuditRepository(paths["PEC_AUDIT_DB"], tenant_id="default")
    report = repo.local_acquire_run_report(run_id)
    assert report["status"] == "completed"
    assert len(report["items"]) == 3
    assert {item["status"] for item in report["items"]} == {"ingested"}

    react_payload = build_react_email_payload(db_path=str(paths["EMAIL_CASELLA_DB"]), tenant_id="default")
    assert react_payload["summary"]["warnings"] == 0
    assert all(item["pecPresidiata"] for item in react_payload["items"])


def test_pec_api_presidia_avvisi_warn_storici_senza_lasciare_arretrato(tmp_path, monkeypatch):
    from pct.email_client import CartellaEmail
    from web.blueprints.pec_pipeline_api import pec_pipeline_api
    from web.services.react_email_bridge import build_react_email_payload

    paths = {
        "EMAIL_CASELLA_DB": tmp_path / "email" / "casella.json",
        "PEC_AUDIT_DB": tmp_path / "email" / "pec_audit.sqlite",
        "CLIENTI_DB": tmp_path / "clienti" / "anagrafica.json",
        "FASCICOLI_DB": tmp_path / "fascicoli" / "fascicoli.json",
        "FASCICOLI_DOCS": tmp_path / "fascicoli" / "documenti",
        "SCADENZIARIO_DB": tmp_path / "scadenziario" / "scadenze.json",
        "AGENDA_DB": tmp_path / "agenda" / "appuntamenti.json",
    }

    def fake_tenant_data_path(key, default, *aliases, require_tenant=True):
        value = paths.get(key)
        if not value:
            raise AssertionError(f"Path tenant non atteso: {key}")
        value.parent.mkdir(parents=True, exist_ok=True)
        return str(value)

    gestore = sql_mailbox(str(paths["EMAIL_CASELLA_DB"]))
    for index in range(3):
        gestore.aggiungi(
            EmailRicevuta(
                id=f"MAIL-WARN-STORICA-{index}",
                cartella=CartellaEmail.INBOX,
                stato=StatoEmail.NON_LETTA,
                mittente="ufficio@example.it",
                destinatari="studio@example.pec.it",
                oggetto=f"Comunicazione da controllare {index}",
                data=f"2026-06-0{index + 1}T09:00:00",
                corpo_testo="Scheda storica importata senza MIME locale disponibile.",
                allegati=[],
                message_id=f"<warn-storica-{index}@pec.test>",
                stato_pct="WARN_CONTROLLI",
            )
        )

    before = build_react_email_payload(db_path=str(paths["EMAIL_CASELLA_DB"]), tenant_id="default")
    assert before["summary"]["warnings"] == 3

    app = Flask(__name__)
    app.config["STORAGE_MODE_DEFAULT"] = "SQLITE"
    app.secret_key = "test"
    app.register_blueprint(pec_pipeline_api, url_prefix="/api/pec")
    monkeypatch.setattr("web.blueprints.pec_pipeline_api.tenant_data_path", fake_tenant_data_path)

    @app.before_request
    def _inject_user():
        g.utente_corrente = _User()
        g.tenant_slug = "default"
        g.data_paths = {"PEC_AUDIT_DB": str(paths["PEC_AUDIT_DB"])}

    client = app.test_client()
    payload = client.post("/api/pec/email/acquisisci-locali?limit=20&batch_size=1").get_json()
    run_id = payload["run_id"]
    while payload["has_more"]:
        response = client.post(f"/api/pec/email/acquisisci-locali?limit=20&batch_size=1&run_id={run_id}")
        assert response.status_code == 200
        payload = response.get_json()

    assert payload["status"] == "completed"
    assert payload["local_acquire"]["skipped_missing_mime"] == 0
    assert "non alimentano" in payload["messaggio"]

    after = build_react_email_payload(db_path=str(paths["EMAIL_CASELLA_DB"]), tenant_id="default")
    assert after["summary"]["warnings"] == 0
    assert all(item["pecPresidiata"] for item in after["items"])


def test_pec_api_schedula_duplicato_audit_senza_report_da_mime_locale(tmp_path, monkeypatch):
    from email.message import EmailMessage

    from pct.email_client import CartellaEmail
    from web.blueprints.pec_pipeline_api import pec_pipeline_api

    paths = {
        "EMAIL_CASELLA_DB": tmp_path / "email" / "casella.json",
        "PEC_AUDIT_DB": tmp_path / "email" / "pec_audit.sqlite",
        "CLIENTI_DB": tmp_path / "clienti" / "anagrafica.json",
        "FASCICOLI_DB": tmp_path / "fascicoli" / "fascicoli.json",
        "FASCICOLI_DOCS": tmp_path / "fascicoli" / "documenti",
        "SCADENZIARIO_DB": tmp_path / "scadenziario" / "scadenze.json",
        "AGENDA_DB": tmp_path / "agenda" / "appuntamenti.json",
        "NOTIFICATIONS_DB": tmp_path / "notifications" / "notifications.db",
    }

    def fake_tenant_data_path(key, default, *aliases, require_tenant=True):
        value = paths.get(key)
        if not value:
            raise AssertionError(f"Path tenant non atteso: {key}")
        value.parent.mkdir(parents=True, exist_ok=True)
        return str(value)

    msg = EmailMessage()
    # Busta del gestore: l'ufficio vero sta nel «Per conto di:» (come nella casella dello studio).
    msg["From"] = '"Per conto di: tribunale.santamariacapuavetere@civile.ptel.giustiziacert.it" <posta-certificata@legalmail.it>'
    msg["To"] = "studio@example.pec.it"
    msg["Subject"] = "POSTA CERTIFICATA: COMUNICAZIONE 3001/2025/LAV"
    msg["Message-ID"] = "<duplicato-audit-senza-report@example.test>"
    msg["Date"] = "Thu, 01 Jan 2026 12:00:00 +0100"
    msg.set_content(
        "Messaggio di posta certificata. Il messaggio COMUNICAZIONE 3001/2025/LAV "
        "è stato inviato dal Tribunale. UDIENZA DEL 09/07/2030."
    )
    msg.add_attachment(
        (
            b"<Comunicazione><Numero>3001</Numero><Anno>2025</Anno><Materia>LAV</Materia>"
            b"<Contenuto>NRG: 3001/2025 UDIENZA DEL 09/07/2030 PARTI: Rossi</Contenuto>"
            b"</Comunicazione>"
        ),
        maintype="application",
        subtype="xml",
        filename="Comunicazione.xml",
    )
    msg.add_attachment(
        b"<daticert><msgid>duplicato-audit-senza-report</msgid></daticert>",
        maintype="application",
        subtype="xml",
        filename="daticert.xml",
    )
    raw_mime = msg.as_bytes()

    gestore = GestioneEmailRicevute(str(paths["EMAIL_CASELLA_DB"]))
    eml_info = gestore._salva_eml_originale("MAIL-DUPLICATA-SENZA-REPORT", raw_mime)
    gestore.aggiungi(
        EmailRicevuta(
            id="MAIL-DUPLICATA-SENZA-REPORT",
            cartella=CartellaEmail.INBOX,
            stato=StatoEmail.NON_LETTA,
            mittente="Per conto di: tribunale.santamariacapuavetere@civile.ptel.giustiziacert.it",
            destinatari="studio@example.pec.it",
            oggetto="POSTA CERTIFICATA: COMUNICAZIONE 3001/2025/LAV",
            corpo_testo="Messaggio di posta certificata. COMUNICAZIONE 3001/2025/LAV.",
            allegati=[
                {"nome": "Comunicazione.xml", "mime": "application/xml", "size": 86},
                {"nome": "daticert.xml", "mime": "application/xml", "size": 63},
            ],
            message_id="<duplicato-audit-senza-report@example.test>",
            eml_file=eml_info["eml_file"],
            eml_sha256=eml_info["eml_sha256"],
        )
    )
    pre_repo = PecAuditRepository(paths["PEC_AUDIT_DB"], tenant_id="default")
    ingest = pre_repo.ingest_mime(
        raw_mime,
        account_email="studio@example.pec.it",
        folder="INBOX",
        imap_uid="legacy:MAIL-DUPLICATA-SENZA-REPORT",
        actor="test",
    )
    assert ingest["duplicate"] is False
    with sqlite3.connect(paths["PEC_AUDIT_DB"]) as conn:
        assert conn.execute("SELECT COUNT(*) FROM pec_validation_reports").fetchone()[0] == 0

    app = Flask(__name__)
    app.secret_key = "test"
    app.register_blueprint(pec_pipeline_api, url_prefix="/api/pec")
    monkeypatch.setattr("web.blueprints.pec_pipeline_api.tenant_data_path", fake_tenant_data_path)

    @app.before_request
    def _inject_user():
        g.utente_corrente = _User()
        g.tenant_slug = "default"
        g.data_paths = {
            "PEC_AUDIT_DB": str(paths["PEC_AUDIT_DB"]),
            "NOTIFICATIONS_DB": str(paths["NOTIFICATIONS_DB"]),
        }

    client = app.test_client()
    massivo = client.post("/api/pec/email/acquisisci-locali?limit=20&worker_limit=0&queue_repairs=1")
    assert massivo.status_code == 200
    payload = massivo.get_json()
    assert payload["ok"] is True
    assert payload["duplicates"] == 1
    assert payload["deadline_report"]["created"] == 1
    assert payload["deadline_report"]["agenda_linked"] == 0

    from pct.scadenziario import GestioneScadenziario
    from pct.agenda import Agenda

    scadenze = GestioneScadenziario(str(paths["SCADENZIARIO_DB"])).tutte(solo_aperte=False)
    assert len(scadenze) == 1
    assert f"PEC_AUDIT:{ingest['id']}" in scadenze[0].note
    assert scadenze[0].data_scadenza == "2030-07-09"
    assert "09/07/2030" in scadenze[0].titolo
    assert "comunicazione 3001/2025" in scadenze[0].titolo.lower()
    assert not scadenze[0].id_appuntamento
    assert len(Agenda(str(paths["AGENDA_DB"])).tutti()) == 0
    with sqlite3.connect(paths["NOTIFICATIONS_DB"]) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE source_type='pec_deadline' AND source_id=?",
            (ingest["id"],),
        ).fetchone()[0] == 1


def test_pec_deadline_without_time_pushes_to_calendar_engine_as_all_day(tmp_path):
    agenda_db = tmp_path / "agenda.json"
    scadenziario_db = tmp_path / "scadenze.json"
    calendar_sync_db = tmp_path / "calendar_sync.json"
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        scadenziario_db_path=scadenziario_db,
        agenda_db_path=agenda_db,
        calendar_sync_db_path=calendar_sync_db,
    )
    engine = CalendarSyncEngine.from_paths(
        agenda_db=str(agenda_db),
        scadenziario_db=str(scadenziario_db),
        sync_db=str(calendar_sync_db),
        tenant_id="default",
    )
    account = engine.repository.upsert_account(
        {
            "tenant_id": "default",
            "provider": "demo",
            "display_name": "Google Calendar",
            "email": "studio@example.test",
            "auth_type": "demo",
            "encrypted_credentials": engine.credentials.encrypt({"mode": "test"}),
            "status": "active",
        }
    )
    calendar = engine.repository.upsert_calendar(
        {
            "tenant_id": "default",
            "account_id": account["id"],
            "provider": "demo",
            "provider_calendar_id": "demo-primary",
            "name": "Calendario Google",
            "role": "completo",
            "direction": "bidirectional",
            "enabled": True,
            "privacy_level": PRIVACY_REDUCED,
        }
    )
    due_day = date.today() + timedelta(days=30)
    proposal = {
        "auto_create": True,
        "deadline_kind": "adempimento",
        "due_date": due_day.isoformat(),
        "title": "Valuta termini da notifica PEC",
        "reason": "Adempimento: valutare opposizione entro il termine.",
        "source_event_type": "notifica_pec",
        "source_event_at": date.today().isoformat(),
    }

    result = repo.schedule_deadline_from_payload(
        "pec_calendar_no_time",
        parsed={"headers": {"subject": "POSTA CERTIFICATA: notifica"}},
        report={"event_type": "notifica_pec", "deadline_proposal": proposal},
        message={"linked_fascicolo_id": "RG 12/2026"},
    )
    remote_events = [
        item
        for item in engine.providers["demo"]._load()["events"].values()
        if item.get("calendar_id") == calendar["provider_calendar_id"]
    ]

    assert result["ok"] is True
    assert result["agenda"]["agenda_skipped"] is True
    assert result["calendar_sync"]["pushed"] == 1
    assert Agenda(str(agenda_db)).tutti() == []
    assert len(remote_events) == 1
    remote = remote_events[0]
    assert remote["all_day"] is True
    assert remote["start"] == due_day.isoformat()
    assert remote["end"] == (due_day + timedelta(days=1)).isoformat()
    visible = f"{remote['title']} {remote['description']}"
    assert "Scadenza: Valuta termini da notifica PEC" in visible
    assert "Dettagli riservati in IUSENTRA." in visible
    assert "09:00" not in visible
    for token in ("Presidio PEC", "PEC_AUDIT", "pipeline", "audit-grade", "payload", "runtime", "backend"):
        assert token not in visible


def test_schedule_deadline_fonde_pec_diverse_sullo_stesso_presidio_operativo(tmp_path):
    from pct.scadenziario import GestioneScadenziario

    due_day = (date.today() + timedelta(days=35)).isoformat()
    scadenziario_db = tmp_path / "scadenziario" / "scadenze.json"
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="default",
        scadenziario_db_path=scadenziario_db,
    )
    proposal = {
        "auto_create": True,
        "deadline_kind": "adempimento",
        "due_date": due_day,
        "title": "Opposizione alla trattazione scritta ex art. 127-ter c.p.c. (5 giorni dalla comunicazione)",
        "reason": "Verificare eventuale opposizione alla trattazione scritta ex art. 127-ter c.p.c.",
        "source_event_type": "comunicazione_cancelleria",
        "source_event_at": date.today().isoformat(),
    }
    first = repo.schedule_deadline_from_payload(
        "pec-prima-fonte",
        parsed={"headers": {"subject": "POSTA CERTIFICATA: comunicazione 127-ter"}},
        report={"event_type": "comunicazione_cancelleria", "deadline_proposal": proposal},
        message={"linked_fascicolo_id": "FASC-127TER"},
        actor="pytest",
    )
    second = repo.schedule_deadline_from_payload(
        "pec-seconda-fonte",
        parsed={"headers": {"subject": "POSTA CERTIFICATA: comunicazione 127-ter"}},
        report={"event_type": "comunicazione_cancelleria", "deadline_proposal": proposal},
        message={"linked_fascicolo_id": "FASC-127TER"},
        actor="pytest",
    )

    rows = GestioneScadenziario(str(scadenziario_db)).tutte(solo_aperte=False)
    assert first["ok"] is True
    assert second["ok"] is True
    assert second["already_exists"] is True
    assert len(rows) == 1
    assert "PEC_AUDIT:pec-prima-fonte" in rows[0].note.splitlines()
    assert "PEC_AUDIT:pec-seconda-fonte" in rows[0].note.splitlines()


def test_presidio_cli_ricostruisce_pec_locale_e_alimenta_catena_operativa(tmp_path):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    hearing_day = datetime.now(ZoneInfo("Europe/Rome")).date() + timedelta(days=30)
    from pct.agenda import Agenda
    from pct.email_client import CartellaEmail
    from pct.scadenziario import GestioneScadenziario
    from scripts.audit_pec_operational_chain import audit_studio
    from scripts.presidia_pec_local_archive import presidia_studio

    paths = {
        "EMAIL_CASELLA_DB": str(tmp_path / "email" / "casella.json"),
        "CLIENTI_DB": str(tmp_path / "clienti" / "anagrafica.json"),
        "FASCICOLI_DB": str(tmp_path / "fascicoli" / "fascicoli.json"),
        "FASCICOLI_DOCS": str(tmp_path / "fascicoli" / "documenti"),
        "SCADENZIARIO_DB": str(tmp_path / "scadenziario" / "scadenze.json"),
        "AGENDA_DB": str(tmp_path / "agenda" / "appuntamenti.json"),
        "NOTIFICATIONS_DB": str(tmp_path / "notifications" / "notifications.db"),
        "AUTH_DB": str(tmp_path / "auth" / "utenti.json"),
        "AUDIT_DB": str(tmp_path / "auth" / "audit.json"),
    }
    for value in paths.values():
        Path(value).parent.mkdir(parents=True, exist_ok=True)
    from pct.auth import GestioneUtenti, RuoloUtente

    user = GestioneUtenti(
        db_path=paths["AUTH_DB"],
        audit_path=paths["AUDIT_DB"],
        secret_key="test",
        crea_admin_se_vuoto=False,
    ).crea(
        username="avvocato",
        password="Avvocato123!",
        ruolo=RuoloUtente.AVVOCATO,
        email="avvocato@example.test",
        nome_completo="Avv. Test",
        must_change_password=False,
    )
    gestore = sql_mailbox(paths["EMAIL_CASELLA_DB"])
    gestore.aggiungi(
        EmailRicevuta(
            id="MAIL-PEC-RICOSTRUITA",
            cartella=CartellaEmail.INBOX,
            stato=StatoEmail.NON_LETTA,
            mittente="Per conto di: tribunale.palmi@civile.ptel.giustiziacert.it",
            destinatari="studio@example.pec.it",
            oggetto="POSTA CERTIFICATA: COMUNICAZIONE 555/2026/LAV",
            data="2026-06-01T12:00:00",
            corpo_testo=(
                "Messaggio di posta certificata. Comunicazione di cancelleria. "
                "Numero di Ruolo generale: 555/2026. "
                "Oggetto: FISSAZIONE UDIENZA DI DISCUSSIONE. "
                f"Descrizione: FISSATA UDIENZA DI DISCUSSIONE IL {hearing_day:%d/%m/%Y} 09:15."
            ),
            allegati=[{"nome": "Comunicazione.xml", "mime": "application/xml", "size": 140}],
            message_id="<mail-pec-ricostruita@example.test>",
            origine="PEC",
        )
    )

    result = presidia_studio(
        studio_slug="default",
        paths=paths,
        actor="pytest",
        worker_limit=80,
    )

    assert result["ok"] is True
    assert result["pec_relevant"] == 1
    assert result["reconstructed"] == 1
    assert result["missing_mime"] == 0
    assert result["deadline_created"] + result["deadline_already_exists"] == 1
    assert result["agenda_linked"] == 1
    assert result["notifications_created"] >= 1
    assert user.id in result["local_acquire"]["payload"]["notification_users"]
    scadenze = GestioneScadenziario(paths["SCADENZIARIO_DB"]).tutte(solo_aperte=False)
    pec_scadenze = [item for item in scadenze if "PEC_AUDIT:" in item.note]
    assert len(pec_scadenze) == 1
    assert pec_scadenze[0].data_scadenza == hearing_day.isoformat()
    assert pec_scadenze[0].id_appuntamento
    appuntamenti_pec = [item for item in Agenda(paths["AGENDA_DB"]).tutti() if str(item.external_uid).startswith("PEC_AUDIT:")]
    assert len(appuntamenti_pec) == 1
    audit = audit_studio(paths)
    assert audit["ok"] is True
    assert audit["email_archive"]["pec_relevant"] == 1
    assert audit["pec_control"]["latest_local_status"]["missing_mime_latest"] == 0
    with sqlite3.connect(paths["NOTIFICATIONS_DB"]) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE user_id=? AND source_type='pec_deadline'",
            (user.id,),
        ).fetchone()[0] == 1


def test_pec_repository_quarantines_stale_sqlite_journal(tmp_path):
    db_path = tmp_path / "pec_audit.sqlite"
    db_path.write_bytes(b"interrupted sqlite data")
    journal_path = tmp_path / "pec_audit.sqlite-journal"
    journal_path.write_bytes(b"x" * (1024 * 1024 + 1))
    old_time = time.time() - 300
    os.utime(db_path, (old_time, old_time))
    os.utime(journal_path, (old_time, old_time))

    repo = PecAuditRepository(db_path)

    assert repo.db_path.exists()
    assert list(tmp_path.glob("pec_audit.sqlite.interrotto-*"))
    assert list(tmp_path.glob("pec_audit.sqlite-journal.interrotto-*"))
    with repo.connect() as conn:
        assert conn.execute("SELECT name FROM sqlite_master WHERE name='pec_messages'").fetchone()


def test_pec_repository_recovers_valid_database_before_quarantining_stale_journal(tmp_path):
    db_path = tmp_path / "pec_audit.sqlite"
    PecAuditRepository(db_path)
    journal_path = tmp_path / "pec_audit.sqlite-journal"
    journal_path.write_bytes(b"x" * (1024 * 1024 + 1))
    old_time = time.time() - 300
    os.utime(journal_path, (old_time, old_time))

    repo = PecAuditRepository(db_path)

    assert repo.db_path.exists()
    assert not list(tmp_path.glob("pec_audit.sqlite.interrotto-*"))
    assert not list(tmp_path.glob("pec_audit.sqlite-journal.interrotto-*"))
    with repo.connect() as conn:
        assert conn.execute("SELECT name FROM sqlite_master WHERE name='pec_messages'").fetchone()


def test_pec_repository_non_adotta_automaticamente_righe_legacy_default(tmp_path):
    db_path = tmp_path / "pec_audit.sqlite"
    legacy = PecAuditRepository(db_path, tenant_id="default")
    ingest_synthetic_dataset(legacy)

    tenant_repo = PecAuditRepository(db_path, tenant_id="studio-legale-esempio")

    assert tenant_repo.list_messages(limit=20, include_details=False) == []
    with tenant_repo.connect() as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM pec_messages WHERE tenant_id='default'"
        ).fetchone()[0] == 5
        assert conn.execute(
            "SELECT COUNT(*) FROM pec_messages WHERE tenant_id=?",
            ("studio-legale-esempio",),
        ).fetchone()[0] == 0


def test_email_search_normalizza_plurali_accenti_e_allegati(tmp_path):
    from pct.email_client import CartellaEmail

    gestore = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    gestore.aggiungi(
        EmailRicevuta(
            id="MAIL-COMUNICAZIONE",
            cartella=CartellaEmail.INBOX,
            stato=StatoEmail.NON_LETTA,
            mittente="cancelleria@example.test",
            destinatari="studio@example.pec.it",
            oggetto="Comunicazione di cancelleria",
            corpo_testo="Deposito provvedimento.",
            allegati=[{"nome": "Comunicazione.xml", "mime": "application/xml", "size": 10}],
        )
    )

    assert [item.id for item in gestore.tutte(q="comunicazioni")] == ["MAIL-COMUNICAZIONE"]
    assert [item.id for item in gestore.tutte(q="cancellerìa comunicazioni")] == ["MAIL-COMUNICAZIONE"]


@pytest.mark.parametrize('reverse_order', [False, True])
def test_react_email_bridge_lists_audit_only_pec_messages(tmp_path, reverse_order):
    from web.services.react_email_bridge import build_react_email_payload

    email_db = tmp_path / "email" / "casella.json"
    sql_mailbox(email_db)
    repo = PecAuditRepository(email_db.parent / "pec_audit.sqlite", tenant_id="default")
    ingest_synthetic_dataset(repo)

    payload = build_react_email_payload(db_path=str(email_db), tenant_id="default")
    if reverse_order:
        payload['items'].reverse()

    assert payload["summary"]["total"] == 5
    assert payload["summary"]["filtered"] == 5
    assert payload["summary"]["pst"] == 5
    assert all(item["auditOnly"] for item in payload["items"])
    assert any(item["pecAudit"]["eventType"] == "notifica_giudice_pace" for item in payload["items"]), [(item["id"], item["pecAudit"]["eventType"]) for item in payload["items"]]
    notice = next(item for item in payload["items"] if item["pecAudit"]["eventType"] == "notifica_giudice_pace")
    assert notice["detailHref"].startswith("/api/pec/messages/")
    assert notice["pecAudit"]["quickActions"]["openMime"].endswith("/mime")
    assert notice["pecAudit"]["quickActions"]["runAudit"].endswith("/riesegui-controllo")
    # Le tre fixture di deposito hanno stati diversi e la stessa data: il loro
    # ordine non identifica la ricevuta di consegna che vogliamo verificare.
    deposit = next(item for item in payload["items"]
                   if item['subject'] == 'Deposito telematico RG 1234/2026 - avvenuta consegna')
    assert deposit['pecAudit']['eventType'] == 'pct_deposito'
    assert deposit["pecAudit"]["depositLifecycle"]["current_stage"]["id"] == 'consegna_pec'


def test_react_email_bridge_limita_payload_iniziale_senza_perdere_totali(tmp_path):
    from pct.email_client import CartellaEmail
    from web.services.react_email_bridge import build_react_email_payload

    email_db = tmp_path / "email" / "casella.json"
    gestore = sql_mailbox(str(email_db))
    for index in range(120):
        gestore.aggiungi(
            EmailRicevuta(
                id=f"MAIL-PAGE-{index:03d}",
                cartella=CartellaEmail.INBOX,
                stato=StatoEmail.NON_LETTA,
                mittente="cancelleria@example.test",
                oggetto=f"Comunicazione veloce {index:03d}",
                data=f"2026-05-{(index % 28) + 1:02d}T09:00:00",
            )
        )

    first = build_react_email_payload(db_path=str(email_db), tenant_id="default")
    assert first["summary"]["total"] == 120
    assert first["summary"]["filtered"] == 120
    assert len(first["items"]) == 80

    second = build_react_email_payload(db_path=str(email_db), tenant_id="default", limit=25, offset=80)
    assert second["summary"]["total"] == 120
    assert second["summary"]["filtered"] == 120
    assert len(second["items"]) == 25
    assert second["items"][0]["id"] not in {item["id"] for item in first["items"]}


def test_react_email_bridge_normalizza_evento_storico_del_tribunale():
    from web.services.react_email_bridge import _pec_audit_payload

    payload = _pec_audit_payload(
        {
            "id": "pec-storica-locri",
            "validation_report": {
                "event_type": "notifica_giudice_pace",
                "procedural_profile": {
                    "ufficio": "Tribunale di Locri",
                    "numero_rg": "3571/2025",
                },
            },
        }
    )

    assert payload is not None
    assert payload["eventType"] == "comunicazione_cancelleria"


def test_react_email_bridge_mostra_il_rifiuto_xml_anche_con_oggetto_accettazione():
    from pct.pec_pipeline import _solo_profilo_processuale
    from web.services.react_email_bridge import _pec_audit_payload

    ricevuta = {
        "description": "Indicare l'ultima dichiarazione dei redditi.",
        "esito_ministeriale": {"codice_esito": -1, "idbusta": "321",
                              "numero_ruolo": "2848/2026", "source_message_id": "<originale@test.example>"},
    }
    profilo = {"fonte_certa": "giustizia", "oggetto_evento": "ACCETTAZIONE DEPOSITO TELEMATICO"}
    ciclo = {"current_stage": {"id": "rifiuto_deposito"}, "receipt": ricevuta,
             "correlation": {"idbusta": "321", "source_message_id": "originale@test.example"}}
    report = {"event_type": "pct_deposito", "procedural_profile": profilo, "deposit_lifecycle": ciclo}
    payload = _pec_audit_payload({"id": "pec-rifiuto", "validation_report": report})
    assert payload["proceduralProfile"]["tipo_evento"] == "Deposito rifiutato dalla cancelleria"
    assert payload["proceduralProfile"]["fonte_evento"] == "EsitoAtto.xml"
    assert payload["proceduralProfile"]["descrizione_evento"] == ricevuta["description"]
    assert payload["proceduralProfile"]["oggetto_evento"] == profilo["oggetto_evento"]
    assert _solo_profilo_processuale(report)["procedural_profile"]["tipo_evento"] == payload["proceduralProfile"]["tipo_evento"]
    ciclo["correlation"]["idbusta"] = "322"
    payload = _pec_audit_payload({"id": "pec-rifiuto", "validation_report": report})
    assert "fonte_evento" not in payload["proceduralProfile"]


def test_react_email_bridge_preserva_evento_reale_del_giudice_di_pace():
    from web.services.react_email_bridge import _pec_audit_payload

    payload = _pec_audit_payload(
        {
            "id": "pec-gdp-palmi",
            "validation_report": {
                "event_type": "notifica_giudice_pace",
                "procedural_profile": {"ufficio": "Giudice di Pace di Palmi"},
            },
        }
    )

    assert payload is not None
    assert payload["eventType"] == "notifica_giudice_pace"


def test_react_email_bridge_exposes_provisional_audit_for_legacy_pec(tmp_path):
    from web.services.react_email_bridge import build_react_email_detail_payload, build_react_email_payload

    email_db = tmp_path / "email" / "casella.json"
    gestore = sql_mailbox(str(email_db))
    gestore.aggiungi(
        EmailRicevuta(
            id="MAIL-GDP-1",
            cartella="INBOX",
            stato=StatoEmail.NON_LETTA,
            mittente="Per conto di: gdp.palmi@civile.ptel.giustiziacert.it",
            destinatari="roberto.montagnese@coapalmi.legalmail.it",
            oggetto="POSTA CERTIFICATA: GIUDICE DI PACE Notificazione ai sensi del D.L. 179/2012",
            data="2026-05-14T10:47:11",
            corpo_testo=(
                "Messaggio di posta certificata. GIUDICE DI PACE Notificazione ai sensi del D.L. 179/2012. "
                "L'allegato daticert.xml contiene informazioni di servizio sulla trasmissione."
            ),
            allegati=[
                {"nome": "postacert.eml", "mime": "message/rfc822", "size": 170100},
                {"nome": "daticert.xml", "mime": "application/xml", "size": 928},
                {"nome": "atto.pdf", "mime": "application/pdf", "size": 42000},
            ],
            message_id="FC338A4C.025A7971.25AB1E0C.FABBBFE3.posta-certificata@legalmail.it",
            origine="IMAP",
        )
    )

    payload = build_react_email_payload(db_path=str(email_db), tenant_id="default")
    row = payload["items"][0]
    audit = row["pecAudit"]

    assert payload["summary"]["pst"] == 1
    assert row["isPst"] is True
    assert audit["persisted"] is False
    assert audit["storageLabel"] == "MIME da acquisire automaticamente"
    assert audit["quickActions"]["runAudit"] == "/api/pec/fetch?limit=50"
    assert audit["quickActions"]["openMime"] == ""
    assert audit["eventType"] == "notifica_giudice_pace"
    assert audit["confidence"]["contesto_legale"]["confidence"] >= 0.7
    assert any("Giudice di Pace" in item["label"] or "D.L. 179" in item["label"] for item in audit["normativeReferences"])
    assert any(issue["code"] == "audit_storage_pending" for issue in audit["validationIssues"])

    detail = build_react_email_detail_payload(db_path=str(email_db), id_email="MAIL-GDP-1", tenant_id="default")
    assert detail is not None
    assert detail["pecAudit"]["persisted"] is False
    assert detail["pecAudit"]["quickActions"]["runAudit"] == "/api/pec/fetch?limit=50"


def test_react_email_bridge_provisional_pec_usa_mime_locale_quando_presente(tmp_path):
    from email.message import EmailMessage

    from web.services.react_email_bridge import build_react_email_detail_payload, build_react_email_payload

    email_db = tmp_path / "email" / "casella.json"
    gestore = sql_mailbox(str(email_db))
    msg = EmailMessage()
    msg["From"] = "posta-certificata@legalmail.it"
    msg["To"] = "studio@example.pec.it"
    msg["Subject"] = "POSTA CERTIFICATA: ACCETTAZIONE DEPOSITO TELEMATICO RG: 98/2026"
    msg.set_content("Messaggio di posta certificata. ACCETTAZIONE DEPOSITO TELEMATICO RG: 98/2026.")
    raw_mime = msg.as_bytes()
    eml_info = gestore._salva_eml_originale("MAIL-GDP-EML", raw_mime)
    gestore.aggiungi(
        EmailRicevuta(
            id="MAIL-GDP-EML",
            cartella="INBOX",
            stato=StatoEmail.NON_LETTA,
            mittente="Per conto di: tribunale.palmi@civile.ptel.giustiziacert.it",
            destinatari="studio@example.pec.it",
            oggetto="POSTA CERTIFICATA: ACCETTAZIONE DEPOSITO TELEMATICO RG: 98/2026",
            corpo_testo="Messaggio di posta certificata. ACCETTAZIONE DEPOSITO TELEMATICO RG: 98/2026.",
            allegati=[{"nome": "daticert.xml", "mime": "application/xml", "size": 928}],
            eml_file=eml_info["eml_file"],
            eml_sha256=eml_info["eml_sha256"],
        )
    )

    payload = build_react_email_payload(db_path=str(email_db), tenant_id="default")
    assert payload["actions"]["pecLocalAcquire"] == "/api/pec/email/acquisisci-locali?limit=5000&batch_size=50"
    audit = payload["items"][0]["pecAudit"]
    assert audit["persisted"] is False
    assert audit["storageLabel"] == "MIME pronto da acquisire"
    assert audit["quickActions"]["runAudit"] == "/api/pec/email/MAIL-GDP-EML/acquisisci"

    detail = build_react_email_detail_payload(db_path=str(email_db), id_email="MAIL-GDP-EML", tenant_id="default")
    assert detail is not None
    assert detail["pecAudit"]["quickActions"]["runAudit"] == "/api/pec/email/MAIL-GDP-EML/acquisisci"


def test_sync_agenda_pec_non_elimina_appuntamento_omonimo_non_correlato(tmp_path):
    from pct.agenda import Agenda, TipoAppuntamento

    agenda = Agenda(str(tmp_path / "agenda.json"))
    unrelated = agenda.aggiungi(
        "Fissazione udienza",
        TipoAppuntamento.UDIENZA,
        "2026-10-29T09:15:00",
        allow_overlap=True,
        external_uid="CALENDAR:unrelated",
        external_source_url="/api/pec/messages/other-message",
        note="Appuntamento autonomo dello studio.",
    )
    repository = PecAuditRepository.__new__(PecAuditRepository)

    removed = repository._sync_related_pec_agenda_entries(
        agenda,
        primary_id="agenda-primary",
        message_id="msg-primary",
        event_uid="PEC_AUDIT:msg-primary:deadline",
        source_url="/api/pec/messages/msg-primary",
        deadline_id="deadline-primary",
        title="Fissazione udienza",
        data_ora="2026-10-29T14:30:00",
        durata_minuti=60,
        luogo="Udienza da remoto",
        note="PEC_AUDIT:msg-primary",
        linked_fascicolo_id="FASCICOLO-1",
    )

    assert removed == 0
    assert agenda.get(unrelated.id) is not None


def test_il_corpo_della_pec_non_deve_classificare_gli_allegati():
    """Regressione: in una PEC del PCT ogni allegato finiva classificato daticert.

    Il corpo di una comunicazione di cancelleria cita quasi sempre daticert.xml
    e postacert.eml. Le regole tecniche leggevano anche quel testo, quindi il
    provvedimento allegato veniva etichettato "daticert" e da lì escluso
    dall'OCR e dai documenti da acquisire (`classification NOT IN
    ('daticert','eml')`): il presidio non segnalava più il documento da
    scaricare dal portale.
    """

    from pct.pec_pipeline import AttachmentPayload, classify_attachment

    corpo_pec_pct = (
        "Messaggio di posta certificata. Il giorno 03/08/2026 alle ore 15:20:35 "
        "il messaggio è stato consegnato. Allegati: daticert.xml, postacert.eml, "
        "IndiceBusta.xml, Comunicazione.xml. Documento allegato alla comunicazione."
    )

    provvedimento = AttachmentPayload(
        index=0, filename="23343018s.pdf.zip", content_type="application/zip", data=b"x" * 4096
    )
    indice = AttachmentPayload(
        index=1, filename="IndiceBusta.xml", content_type="text/xml", data=b"<indice/>" * 80
    )
    daticert = AttachmentPayload(
        index=2, filename="daticert.xml", content_type="application/xml", data=b"<postacert/>" * 80
    )
    firma = AttachmentPayload(
        index=3, filename="smime.p7s", content_type="application/pkcs7-signature", data=b"\x30" * 4096
    )

    assert classify_attachment(provvedimento, corpo_pec_pct)[0] not in {"daticert", "eml"}
    assert classify_attachment(indice, corpo_pec_pct)[0] == "tecnico"
    assert classify_attachment(daticert, corpo_pec_pct)[0] == "daticert"
    assert classify_attachment(firma, corpo_pec_pct)[0] == "firma"


def test_le_regole_di_contenuto_restano_attive_sul_corpo():
    """Il nome non basta sempre: procura e atto si riconoscono anche dal testo."""

    from pct.pec_pipeline import AttachmentPayload, classify_attachment

    allegato = AttachmentPayload(
        index=0, filename="all-01.pdf", content_type="application/pdf", data=b"%PDF-1.7" + b"x" * 4096
    )

    assert classify_attachment(allegato, "Si trasmette la procura alle liti del cliente.")[0] == "procura"
    assert classify_attachment(allegato, "In allegato il ricorso depositato in cancelleria.")[0] == "atto"
    assert classify_attachment(allegato, "Testo privo di segnali utili.")[0] == "da confermare"


def _comunicazione_pct_mime(numero_ruolo: str = "523/2026/LAV") -> bytes:
    """PEC di comunicazione di cancelleria con il numero di ruolo certificato."""

    messaggio = EmailMessage()
    messaggio["Subject"] = f"POSTA CERTIFICATA: COMUNICAZIONE {numero_ruolo}"
    messaggio["From"] = "posta-certificata@legalmail.it"
    messaggio["To"] = "studio@pec.it"
    messaggio["Message-ID"] = "<comunicazione-test@giustizia.it>"
    messaggio["Date"] = "Mon, 03 Aug 2026 15:20:35 +0200"
    messaggio.set_content(
        "Messaggio di posta certificata. Allegati: daticert.xml, postacert.eml. "
        "La cancelleria comunica il deposito della sentenza resa ai sensi dell'art. 127-ter c.p.c. "
        "nel procedimento iscritto al n. 523/2026 R.G. LAV del Tribunale di Vicenza. "
        "Parte ricorrente: Barilaro Francesco. "
        "Si invita il difensore a provvedere alla notificazione della sentenza alla controparte."
    )
    comunicazione = (
        "<?xml version='1.0' encoding='UTF-8'?>"
        "<Comunicazione>"
        f"<NumeroRuolo>{numero_ruolo}</NumeroRuolo>"
        "<Oggetto>SENTENZA A VERBALE (art. 127 ter cpc)</Oggetto>"
        "<Ufficio>Tribunale di Vicenza</Ufficio>"
        "<Contenuto>Cliente: Barilaro Francesco\nUfficio: Tribunale di Vicenza</Contenuto>"
        "</Comunicazione>"
    ).encode("utf-8")
    messaggio.add_attachment(
        comunicazione, maintype="text", subtype="xml", filename="Comunicazione.xml"
    )
    messaggio.add_attachment(
        b"<postacert><mittente>tribunale.vicenza@civile.ptel.giustiziacert.it</mittente></postacert>",
        maintype="application",
        subtype="xml",
        filename="daticert.xml",
    )
    return messaggio.as_bytes()


def test_rg_equivalenti_ignora_registro_e_formattazione():
    from pct.pec_pipeline import _rg_equivalenti

    assert _rg_equivalenti("523/2026/LAV", "523/2026")
    assert _rg_equivalenti("0523/2026", "523/2026")
    assert _rg_equivalenti("523/26", "523/2026")
    assert not _rg_equivalenti("524/2026", "523/2026")
    assert not _rg_equivalenti("", "523/2026")


def _repo_con_fascicolo(tmp_path: Path):
    from pct.fascicoli import GestioneFascicoli, TipoFascicolo

    gestione = GestioneFascicoli(
        db_path=str(tmp_path / "fascicoli.json"), documents_dir=str(tmp_path / "docs")
    )
    fascicolo = gestione.nuovo(
        titolo="Barilaro / Ministero",
        tipo=TipoFascicolo.LAVORO,
        nome_cliente="Barilaro Francesco",
        tribunale="Tribunale di Vicenza",
        numero_rg="523",
        anno_rg="2026",
    )
    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="test",
        fascicoli_db_path=str(tmp_path / "fascicoli.json"),
        fascicoli_docs_path=str(tmp_path / "docs"),
        scadenziario_db_path=str(tmp_path / "scadenze.json"),
        agenda_db_path=str(tmp_path / "agenda.json"),
    )
    return repo, fascicolo


def test_il_numero_di_ruolo_certificato_collega_il_fascicolo(tmp_path):
    """Ruolo, cliente e ufficio concordanti consentono il collegamento."""

    repo, fascicolo = _repo_con_fascicolo(tmp_path)
    repo.ingest_mime(
        _comunicazione_pct_mime(),
        account_email="studio@pec.it",
        folder="INBOX",
        imap_uid="INBOX:UID:1",
        actor="pytest",
    )

    report = repo.run_pending_jobs(limit=40)
    link = next(job["result"] for job in report["jobs"] if job["job_type"] == "link")

    # Ruolo con anno, cliente e ufficio coincidenti con un solo fascicolo: collegamento certo
    # (pct/pec_collegamento_certo, regola del 02/11/2026), non più solo «automatico».
    assert link["status"] == "ruolo_cliente_ufficio_verificati"
    assert link["fascicolo_id"] == fascicolo.id
    reasons = link["candidates"][0]["reasons"]
    assert "RG certificato dall'XML ministeriale" in reasons


def test_il_presidio_viene_rimaterializzato_dopo_il_collegamento(tmp_path):
    """Regressione: il presidio nasceva prima del link e restava a mani vuote.

    Il job `validate` materializza i presidi, ma gira PRIMA di `link`: al suo
    passaggio il fascicolo non era ancora collegato e la voce veniva scartata
    con "fascicolo non collegato, presidio non creato". Nessun giro successivo
    la recuperava — la coda dei job resta vuota — quindi in agenda,
    scadenziario, notifiche e relata non arrivava nulla pur avendo la PEC
    lavorata correttamente.
    """

    repo, fascicolo = _repo_con_fascicolo(tmp_path)
    ingest = repo.ingest_mime(
        _comunicazione_pct_mime(),
        account_email="studio@pec.it",
        folder="INBOX",
        imap_uid="INBOX:UID:1",
        actor="pytest",
    )
    message_id = str(ingest["id"])

    chiamate: list[str] = []
    originale = repo.materialize_legal_notification_candidates

    def _traccia(*args, **kwargs):
        chiamate.append(str(kwargs.get("message_id") or ""))
        return originale(*args, **kwargs)

    repo.materialize_legal_notification_candidates = _traccia  # type: ignore[method-assign]
    report = repo.run_pending_jobs(limit=40)
    link = next(job["result"] for job in report["jobs"] if job["job_type"] == "link")

    assert link["fascicolo_id"] == fascicolo.id
    # Una volta in validate (fascicolo ancora assente) e una dopo il link.
    assert chiamate.count(message_id) >= 2, "il presidio deve essere rifatto dopo il collegamento"
    assert "notification_presidia" in link


def test_il_presidio_non_viene_rifatto_se_il_fascicolo_non_si_collega(tmp_path):
    """Senza collegamento non si ripete lavoro inutile: l'esito resta vuoto."""

    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="test",
        fascicoli_db_path=str(tmp_path / "fascicoli.json"),
        fascicoli_docs_path=str(tmp_path / "docs"),
        scadenziario_db_path=str(tmp_path / "scadenze.json"),
        agenda_db_path=str(tmp_path / "agenda.json"),
    )
    repo.ingest_mime(
        _comunicazione_pct_mime(),
        account_email="studio@pec.it",
        folder="INBOX",
        imap_uid="INBOX:UID:1",
        actor="pytest",
    )

    report = repo.run_pending_jobs(limit=40)
    link = next(job["result"] for job in report["jobs"] if job["job_type"] == "link")

    assert link["fascicolo_id"] == ""
    assert link["notification_presidia"] == {}


def test_gli_indirizzi_di_trasporto_non_sono_parti_processuali(tmp_path):
    repo, _ = _repo_con_fascicolo(tmp_path)
    repo.ingest_mime(
        _comunicazione_pct_mime(),
        account_email="studio@pec.it",
        folder="INBOX",
        imap_uid="INBOX:UID:1",
        actor="pytest",
    )

    report = repo.run_pending_jobs(limit=40)
    link = next(job["result"] for job in report["jobs"] if job["job_type"] == "link")

    parti = " ".join(link["seeds"]["parties"]).lower()
    for rumore in ("posta-certificata@", "giustiziacert.it", "legalmail.it", "per conto di:"):
        assert rumore not in parti


def test_la_pec_senza_fascicolo_resta_visibile_allo_studio(tmp_path):
    """Senza fascicolo il presidio non crea nulla: la PEC deve emergere lo stesso."""

    from web.services.notifications_runtime import _unlinked_pec_items

    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="test",
        fascicoli_db_path=str(tmp_path / "fascicoli.json"),
        fascicoli_docs_path=str(tmp_path / "docs"),
        scadenziario_db_path=str(tmp_path / "scadenze.json"),
        agenda_db_path=str(tmp_path / "agenda.json"),
    )
    repo.ingest_mime(
        _comunicazione_pct_mime(),
        account_email="studio@pec.it",
        folder="INBOX",
        imap_uid="INBOX:UID:1",
        actor="pytest",
    )
    repo.run_pending_jobs(limit=40)

    voci = _unlinked_pec_items({"PEC_AUDIT_DB": str(tmp_path / "pec_audit.sqlite")})

    assert len(voci) == 1
    voce = voci[0]
    assert voce["title"] == "PEC da assegnare a un fascicolo"
    assert voce["href"] == "/email/?embed=source&audit_id=" + voce["id"].split(":", 1)[1]
    assert "523/2026" in voce["message"]
    # Ogni riga mostrata dichiara da dove viene il dato.
    assert "Fonte:" in voce["message"]
    assert voce["priority"] == "important"


def test_la_pec_collegata_non_compare_fra_quelle_da_assegnare(tmp_path):
    from web.services.notifications_runtime import _unlinked_pec_items

    repo, fascicolo = _repo_con_fascicolo(tmp_path)
    repo.ingest_mime(
        _comunicazione_pct_mime(),
        account_email="studio@pec.it",
        folder="INBOX",
        imap_uid="INBOX:UID:1",
        actor="pytest",
    )
    report = repo.run_pending_jobs(limit=40)
    link = next(job["result"] for job in report["jobs"] if job["job_type"] == "link")
    assert link["fascicolo_id"] == fascicolo.id

    assert _unlinked_pec_items({"PEC_AUDIT_DB": str(tmp_path / "pec_audit.sqlite")}) == []


def test_la_voce_da_assegnare_non_viene_scartata_dal_filtro_legacy(tmp_path):
    """Il filtro che ripulisce le vecchie voci PEC non deve mangiarsi questa."""

    from pct.pec_operational_cleanup import is_legacy_pec_notification_item
    from web.services.notifications_runtime import _unlinked_pec_items

    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="test",
        fascicoli_db_path=str(tmp_path / "fascicoli.json"),
        fascicoli_docs_path=str(tmp_path / "docs"),
        scadenziario_db_path=str(tmp_path / "scadenze.json"),
        agenda_db_path=str(tmp_path / "agenda.json"),
    )
    repo.ingest_mime(
        _comunicazione_pct_mime(),
        account_email="studio@pec.it",
        folder="INBOX",
        imap_uid="INBOX:UID:1",
        actor="pytest",
    )
    repo.run_pending_jobs(limit=40)

    voci = _unlinked_pec_items({"PEC_AUDIT_DB": str(tmp_path / "pec_audit.sqlite")})

    assert voci
    assert not any(is_legacy_pec_notification_item(voce) for voce in voci)


def _decreto_lavoro_con_ordine_di_notifica_mime() -> bytes:
    """Comunicazione di fissazione udienza (rito lavoro) con l'ordine al difensore nel testo della PEC."""

    messaggio = EmailMessage()
    messaggio["Subject"] = "POSTA CERTIFICATA: COMUNICAZIONE 523/2026/LAV"
    messaggio["From"] = "cancelleria.tribunale.vicenza@giustiziacert.it"
    messaggio["To"] = "studio@pec.it"
    messaggio["Message-ID"] = "<decreto-notifica-test@giustizia.it>"
    from datetime import datetime
    from email.utils import format_datetime
    from zoneinfo import ZoneInfo

    messaggio["Date"] = format_datetime(datetime.now(ZoneInfo("Europe/Rome")).replace(microsecond=0))
    messaggio.set_content(
        "Comunicazione di cancelleria nel procedimento iscritto al n. 523/2026 R.G. LAV del Tribunale di Vicenza. "
        "Parte ricorrente: Barilaro Francesco. Il giudice, letto il ricorso, FISSA per la discussione l’udienza "
        "del 23.12.2026; Manda al ricorrente di notificare ricorso e pedissequo decreto alla controparte entro e "
        "non oltre il termine di legge."
    )
    comunicazione = (
        "<?xml version='1.0' encoding='UTF-8'?><Comunicazione><NumeroRuolo>523/2026/LAV</NumeroRuolo>"
        "<Oggetto>FISSAZIONE UDIENZA DI DISCUSSIONE</Oggetto><Ufficio>Tribunale di Vicenza</Ufficio>"
        "<Contenuto>Cliente: Barilaro Francesco\nNote: Notificato alla PEC / in cancelleria</Contenuto></Comunicazione>"
    ).encode("utf-8")
    messaggio.add_attachment(comunicazione, maintype="text", subtype="xml", filename="Comunicazione.xml")
    return messaggio.as_bytes()


def _fascicoli_dei_presidi(tmp_path: Path) -> list[str]:
    with sqlite3.connect(tmp_path / "pec_audit.sqlite") as conn:
        try:
            righe = conn.execute("SELECT fascicolo_id FROM pec_legal_notification_presidia").fetchall()
        except sqlite3.OperationalError:
            return []
    return [str(riga[0]) for riga in righe]


def _proposte_notifica(repo: PecAuditRepository):
    from pct.presidio_notifica_senza_fascicolo import MARCATORE

    return [
        voce
        for voce in repo._scadenziario_manager().tutte(solo_aperte=False)
        if MARCATORE in str(voce.note or "")
    ]


def test_ordine_di_notifica_senza_fascicolo_diventa_proposta_e_il_collegamento_apre_il_presidio(tmp_path):
    """Regressione 09/11/2026: senza fascicolo l'ordine di notifica veniva scartato in silenzio.

    Nessun presidio orfano: nasce una proposta in BOZZA «crea o collega il fascicolo RG …» nello
    scadenziario; al collegamento il presidio si rimaterializza e la proposta si chiude con il motivo.
    """

    from pct.scadenziario import StatoTermine

    repo = PecAuditRepository(
        tmp_path / "pec_audit.sqlite",
        tenant_id="test",
        fascicoli_db_path=str(tmp_path / "fascicoli.json"),
        fascicoli_docs_path=str(tmp_path / "docs"),
        scadenziario_db_path=str(tmp_path / "scadenze.json"),
        agenda_db_path=str(tmp_path / "agenda.json"),
    )
    ingest = repo.ingest_mime(
        _decreto_lavoro_con_ordine_di_notifica_mime(),
        account_email="studio@pec.it",
        folder="INBOX",
        imap_uid="INBOX:UID:7",
        actor="pytest",
    )
    message_id = str(ingest["id"])
    lavori = []
    for _ in range(3):
        lavori.extend(repo.run_pending_jobs(limit=40)["jobs"])
    validate = next(job["result"] for job in lavori if job["job_type"] == "validate")

    assert validate["notification_presidia"]["created"] == 0
    assert validate["notification_presidia"]["link_proposals"] == 1
    assert _fascicoli_dei_presidi(tmp_path) == []
    proposte = _proposte_notifica(repo)
    assert len(proposte) == 1
    proposta = proposte[0]
    assert proposta.stato == StatoTermine.BOZZA
    assert proposta.id_fascicolo == ""
    assert proposta.titolo.startswith("PEC con ordine di notifica: crea o collega il fascicolo RG 523/2026")
    assert proposta.source_message_id == message_id
    assert "revisione dell'avvocato obbligatoria" in proposta.note

    # Idempotente: un nuovo giro del presidio non duplica la proposta.
    repo.materialize_legal_notification_candidates(message_id=message_id, actor="pytest")
    assert len(_proposte_notifica(repo)) == 1

    from pct.fascicoli import GestioneFascicoli, TipoFascicolo

    fascicolo = GestioneFascicoli(db_path=str(tmp_path / "fascicoli.json"), documents_dir=str(tmp_path / "docs")).nuovo(
        titolo="Barilaro / Ministero",
        tipo=TipoFascicolo.LAVORO,
        nome_cliente="Barilaro Francesco",
        tribunale="Tribunale di Vicenza",
        numero_rg="523",
        anno_rg="2026",
    )
    link = repo.link_fascicolo(message_id, actor="pytest")

    assert link["fascicolo_id"] == fascicolo.id
    assert link["notification_presidia"]["created"] >= 1
    assert link["notification_presidia"]["link_proposals_closed"] == 1
    assert fascicolo.id in _fascicoli_dei_presidi(tmp_path)
    chiusa = _proposte_notifica(repo)[0]
    assert chiusa.stato == StatoTermine.ANNULLATO
    assert chiusa.id_fascicolo == fascicolo.id
    assert "presidio della notifica aperto" in chiusa.note

    from pct.agenda import Agenda

    eventi = [
        evento for evento in Agenda(str(tmp_path / "agenda.json")).tutti()
        if message_id in (evento.external_uid or "") or message_id in (evento.external_source_url or "")
    ]
    assert eventi, link["change_receipt"]


def test_proposta_notifica_senza_fascicolo_non_nasce_se_la_verifica_e_gia_decorsa():
    from pct.presidio_notifica_senza_fascicolo import campi_proposta

    candidato = {"rule_id": "notif.detect.explicit_order.v1", "text_excerpt": "Manda al ricorrente di notificare"}
    assert campi_proposta(
        message_id="pec_x", understanding={}, candidate=candidato, received_at="2026-08-01T10:00:00Z",
        oggi=date(2026, 11, 9),
    ) is None
    campi = campi_proposta(
        message_id="pec_x", understanding={"procedimento": {"rg_numero": "77", "rg_anno": "2026"}},
        candidate=candidato, received_at="2026-11-09T13:54:02Z", oggi=date(2026, 11, 9),
    )
    assert campi["data_scadenza"] == "2026-11-19"
    assert "RG 77/2026" in campi["titolo"]
    assert "non il termine di legge" in campi["descrizione"]


def test_pec_senza_fascicolo_prioritaria_precede_quella_piu_recente(tmp_path):
    from web.services.notifications_runtime import _unlinked_pec_items

    db = tmp_path / "pec_audit.sqlite"
    repo = PecAuditRepository(
        db, tenant_id="test", fascicoli_db_path=str(tmp_path / "fascicoli.json"),
        agenda_db_path=str(tmp_path / "agenda.json"),
    )
    originale = _comunicazione_pct_mime()
    prima = repo.ingest_mime(originale, account_email="studio@pec.it", folder="INBOX", imap_uid="91", actor="pytest")
    seconda = repo.ingest_mime(
        originale.replace(b"<comunicazione-test@giustizia.it>", b"<seconda-comunicazione-test@giustizia.it>", 1),
        account_email="studio@pec.it", folder="INBOX", imap_uid="92", actor="pytest",
    )
    assert prima["id"] != seconda["id"]
    repo.run_pending_jobs(limit=60)
    with repo.connect() as conn:
        conn.execute("UPDATE pec_legal_events SET priority='P0' WHERE message_id=?", (prima["id"],))
        conn.execute("UPDATE pec_legal_events SET priority='P2' WHERE message_id=?", (seconda["id"],))
        conn.execute("UPDATE pec_messages SET received_at='2026-01-01T00:00:00Z' WHERE id=?", (prima["id"],))
        conn.execute("UPDATE pec_messages SET received_at='2026-01-02T00:00:00Z' WHERE id=?", (seconda["id"],))
    prima_visibile, = _unlinked_pec_items({"PEC_AUDIT_DB": str(db)}, limit=1)
    assert prima_visibile["id"].endswith(prima["id"])
    assert prima_visibile["priority"] == "urgent"


def test_worker_riprova_la_consegna_al_presidio_se_il_link_ha_un_sottoerrore(tmp_path, monkeypatch):
    repo = PecAuditRepository(tmp_path / "pec_audit.sqlite", tenant_id="test")
    ingresso = repo.ingest_mime(
        _comunicazione_pct_mime(), account_email="studio@pec.it", folder="INBOX", imap_uid="93", actor="pytest",
    )
    with repo.connect() as conn:
        conn.execute("DELETE FROM pec_jobs WHERE tenant_id=?", (repo.tenant_id,))
        job_id = repo.enqueue_job(conn, "link", message_id=ingresso["id"], actor="pytest")
    monkeypatch.setattr(repo, "link_fascicolo", lambda *a, **kw: {"notification_presidia": {"ok": False, "errors": ["archivio indisponibile"]}})
    result = repo.run_pending_jobs(limit=1)
    assert result["failed"] == 1 and result["processed"] == 0
    with repo.connect() as conn:
        job = conn.execute("SELECT status, error FROM pec_jobs WHERE id=?", (job_id,)).fetchone()
    assert job["status"] == "queued" and "archivio indisponibile" in job["error"]


def test_protocollo_ente_con_busta_pec_non_e_ricevuta_o_pst():
    from pct.pec_pipeline import build_validation_report, parse_pec_message
    from web.services.react_email_bridge import _pec_audit_virtual_row

    message = EmailMessage()
    message["Subject"] = "POSTA CERTIFICATA: Protocollo nr: 123 - del 10/11/2026 - AOO - Sentenza - richiesta documentazione"
    message["From"] = "posta-certificata@example.test"
    message["To"] = "studio@example.test"
    message.set_content("Richiesta documentazione per esecuzione della sentenza del Tribunale.")
    message.add_attachment(
        b'<postacert tipo="posta-certificata" errore="nessuno"/>',
        maintype="application", subtype="xml", filename="daticert.xml",
    )
    parsed = parse_pec_message(message.as_bytes())
    report = build_validation_report(parsed, [])
    assert report["event_type"] == "comunicazione_ente_protocollata"
    assert report["procedural_profile"]["fase_pratica"] == "Comunicazione protocollata di un ente pubblico"
    assert not report["deadline_proposal"].get("auto_create")
    row = _pec_audit_virtual_row({"id": "pec-test", "validation_report": report})
    assert row["isPst"] is False
    assert not row["pctStatus"]
