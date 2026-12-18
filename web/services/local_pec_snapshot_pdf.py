"""Scheda esportabile dell'invio osservato; nessuna conversione dell'originale."""
from __future__ import annotations

from datetime import datetime
from html import escape
import io
from pathlib import PurePosixPath
from zoneinfo import ZoneInfo

from flask import request, send_file

from pct.pec_notification_presidio.local_send_contract import SnapshotError, require_digest, text
from pct.pec_notification_presidio.local_send_evidence import observed_at
from web.services.local_pec_snapshot_http import (
    _actor, _allowed, _case_id, _check_access, _error, _private_response, _repository,
)
from web.services.local_pec_snapshot_runtime import describe_case_sent_original


def _label(document):
    name = text(document.get("displayName") or document.get("filename")) or "Documento"
    return name if "(originale notificato)" in name.casefold() else name + " (originale notificato)"


def sheet_filename(document):
    name = PurePosixPath(_label(document).replace("\\", "/")).name
    name = "".join(char for char in name if ord(char) >= 32).strip(" .")[:160]
    return (name or "Documento (originale notificato)") + " - scheda invio.pdf"


def _italian_time(value):
    stamp = datetime.fromisoformat(observed_at(value).replace("Z", "+00:00")).astimezone(ZoneInfo("Europe/Rome"))
    offset = stamp.strftime("%z")
    return stamp.strftime("%d/%m/%Y %H:%M:%S") + (
        f" Europe/Rome ({stamp.tzname()}, UTC{offset[:3]}:{offset[3:]})")


def render_submission_sheet(document):
    """PDF separato, da descriptor e risultati SQL; mai byte PDF/P7M/EML."""
    from pct.editor import html_to_pdf

    sent = document.get("sent")
    if (document.get("evidenceType") != "local_signer_smtp_ack"
            or document.get("deliveryCertified") is not False
            or not isinstance(sent, list) or not sent
            or not text(document.get("notificationId")) or not text(document.get("snapshotPlanId"))):
        raise SnapshotError("Metadati dell'invio osservato non completi.")
    fingerprint = require_digest(document.get("sha256"))
    blocks = ["<h1>Scheda dell'invio osservato</h1>"]

    def field(label, value):
        blocks.append("<p><strong>" + escape(label) + ":</strong> " + escape(text(value)) + "</p>")

    field("Originale", _label(document))
    field("Nome del file inviato", document.get("filename"))
    field("ID notifica", document["notificationId"])
    field("ID piano immutabile", document["snapshotPlanId"])
    field("ID allegato", document.get("snapshotAttachmentId"))
    field("SHA-256 dell'originale inviato", fingerprint)
    for number, submission in enumerate(sent, 1):
        if (submission.get("timestampSource") != "local_signer_smtp_ack"
                or not text(submission.get("messageId"))
                or not text(submission.get("senderPec")) or not text(submission.get("recipientPec"))):
            raise SnapshotError("Riferimenti del destinatario accettato non completi.")
        blocks.append(f"<h2>Invio osservato - destinatario {number}</h2>")
        field("Data e ora osservate dal Local Signer", _italian_time(submission.get("sentAt")))
        field("PEC mittente", submission["senderPec"])
        field("Destinatario", submission.get("recipientName") or "Nome non registrato")
        field("PEC destinatario", submission["recipientPec"])
        field("Codice fiscale destinatario", submission.get("fiscalId") or "Non registrato")
        field("Message-ID", submission["messageId"])
        field("ID messaggio locale", submission.get("localMessageId"))
    blocks.extend((
        "<h2>Natura della scheda</h2>",
        "<p>Questa scheda riporta i metadati congelati dell'invio e i soli destinatari "
        "accettati dal server SMTP, secondo l'osservazione del Local Signer. "
        "L'ora osservata non è una data certificata dal gestore PEC.</p>",
        "<p>La scheda non è una ricevuta RAC o RdAC, non attesta la consegna al destinatario "
        "e non dimostra il deposito della prova. Tali riscontri restano nel presidio della notifica.</p>",
        "<p>Il file originale è conservato e scaricabile separatamente con i byte della versione inviata. "
        "Questa scheda non lo modifica e non appone etichette o timbri alle sue firme.</p>",
    ))
    return html_to_pdf("".join(blocks), titolo="Scheda dell'invio osservato",
                       layout={"font_size_pt": 10, "line_height": 1.3, "text_align": "left",
                               "margin_top_mm": 18, "margin_bottom_mm": 18,
                               "margin_left_mm": 18, "margin_right_mm": 18})


@_private_response
def sheet_response(api, plan_id, attachment_id):
    repository = None
    try:
        _actor()
        fascicolo_id = _case_id(request.args)
        _check_access(api, fascicolo_id)
        repository = _repository(api, read_only=True)
        document = describe_case_sent_original(repository, fascicolo_id=fascicolo_id,
            plan_id=plan_id, attachment_id=attachment_id, authorize=lambda fid: _allowed(api, fid))
        content = render_submission_sheet(document)
        return send_file(io.BytesIO(content), as_attachment=True, mimetype="application/pdf",
                         download_name=sheet_filename(document), max_age=0)
    except Exception as exc:
        return _error(exc)
    finally:
        if repository is not None:
            repository.close()
