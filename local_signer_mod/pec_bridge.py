from __future__ import annotations

import base64
import hashlib
import mimetypes
import re
import smtplib
import socket
import ssl
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formatdate, getaddresses, make_msgid
from typing import Any


DEFAULT_TIMEOUT_SECONDS = 25
SMTP_SEND_TIMEOUT_SECONDS = 180
MAX_ATTACHMENT_BYTES = 100 * 1024 * 1024
CMS_ENVELOPED_DATA_OID = b"\x06\x09*\x86H\x86\xf7\r\x01\x07\x03"
DEPOSITO_SUBJECT_RE = re.compile(r"^DEPOSITO\s+\S", re.IGNORECASE)


class PecBridgeValidationError(ValueError):
    """Errore di validazione del payload PEC locale."""


def _text(value: Any) -> str:
    return str(value or "").strip()


def _password(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def _deposito_subject_ok(subject: str) -> bool:
    return bool(DEPOSITO_SUBJECT_RE.match(" ".join(str(subject or "").strip().split())))


def _validate_deposito_pec_contract(subject: str, attachments: list[Any]) -> None:
    names = [
        _text(item.get("filename") or item.get("nome") or item.get("name"))
        for item in attachments
        if isinstance(item, dict)
    ]
    has_atto_enc = any(name.lower() == "atto.enc" for name in names)
    if not has_atto_enc:
        return
    if not _deposito_subject_ok(subject):
        raise PecBridgeValidationError(
            "Oggetto PEC non conforme: deve iniziare con 'DEPOSITO', contenere uno spazio "
            "e avere testo libero non vuoto dopo lo spazio."
        )


def _is_cms_enveloped_data(content: bytes) -> bool:
    if len(content) <= 128 or content[:1] != b"\x30":
        return False
    try:
        from asn1crypto import cms

        content_info = cms.ContentInfo.load(content)
        if content_info["content_type"].native != "enveloped_data":
            return False
        encrypted_info = content_info["content"]["encrypted_content_info"]
        return encrypted_info["content_type"].native == "data"
    except Exception:
        return CMS_ENVELOPED_DATA_OID in content[:512]


def _coerce_bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on", "si"}


def _coerce_int(value: Any, default: int, *, minimum: int = 1, maximum: int = 65535) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return max(min(parsed, maximum), minimum)


def _payload_config(payload: dict[str, Any]) -> dict[str, Any]:
    host = _text(payload.get("smtp_host") or payload.get("host"))
    port = _coerce_int(payload.get("smtp_port") or payload.get("port"), 465)
    use_ssl = _coerce_bool(payload.get("use_ssl"), port == 465)
    username = _text(payload.get("username") or payload.get("indirizzo") or payload.get("from"))
    sender = _text(payload.get("from") or payload.get("mittente") or username)
    password = _password(payload.get("password"))
    timeout = _coerce_int(
        payload.get("timeout") or payload.get("timeout_seconds"),
        DEFAULT_TIMEOUT_SECONDS,
        minimum=5,
        maximum=120,
    )
    if not host:
        raise PecBridgeValidationError("Host SMTP PEC mancante.")
    if not username:
        raise PecBridgeValidationError("Indirizzo o username PEC mancante.")
    if not sender:
        raise PecBridgeValidationError("Mittente PEC mancante.")
    if not password.strip():
        raise PecBridgeValidationError(
            "Password PEC mancante. Inseriscila nel campo password: resta sul PC e non viene salvata dal server."
        )
    return {
        "host": host,
        "port": port,
        "use_ssl": use_ssl,
        "use_tls": _coerce_bool(payload.get("use_tls"), not use_ssl),
        "username": username,
        "password": password,
        "sender": sender,
        "timeout": timeout,
    }


def _smtp_login_utf8(client: Any, username: str, password: str) -> Any:
    """Preserva login ASCII; AUTH PLAIN/LOGIN usa UTF-8 (RFC 4616/4954)."""
    if username.isascii() and password.isascii():
        return client.login(username, password)
    if "\x00" in username or "\x00" in password:
        raise PecBridgeValidationError("Le credenziali PEC contengono un carattere nullo non ammesso.")
    client.ehlo_or_helo_if_needed()
    methods = str(client.esmtp_features.get("auth", "")).upper().split()
    if "PLAIN" in methods:
        response = base64.b64encode(("\0" + username + "\0" + password).encode("utf-8")).decode("ascii")
        code, message = client.docmd("AUTH", "PLAIN " + response)
        if code == 334:
            code, message = client.docmd(response)
    elif "LOGIN" in methods:
        code, message = client.docmd("AUTH", "LOGIN")
        if code == 334:
            code, message = client.docmd(base64.b64encode(username.encode("utf-8")).decode("ascii"))
        if code == 334:
            code, message = client.docmd(base64.b64encode(password.encode("utf-8")).decode("ascii"))
    else:
        raise smtplib.SMTPNotSupportedError("Il server PEC non propone PLAIN o LOGIN per l'autenticazione UTF-8.")
    if code not in (235, 503):
        raise smtplib.SMTPAuthenticationError(code, message)
    return code, message


def _connect_and_login(
    config: dict[str, Any],
    *,
    smtp_factory: Any = smtplib.SMTP,
    smtp_ssl_factory: Any = smtplib.SMTP_SSL,
) -> Any:
    context = ssl.create_default_context()
    if config["host"].strip().lower().rstrip(".") == "smtp.tiscali.it":
        # Tiscali advertises DHE parameters rejected by OpenSSL at its default
        # security level. Exclude DHE; retain certificate/hostname verification.
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.set_ciphers("DEFAULT:!DHE:!aNULL:!eNULL")
    hostname_options: dict[str, str] = {}
    hostname = socket.getfqdn()
    if not hostname.isascii():
        hostname_options["local_hostname"] = hostname.encode("idna").decode("ascii")
    if config["use_ssl"]:
        client = smtp_ssl_factory(
            config["host"],
            config["port"],
            timeout=config["timeout"],
            context=context,
            **hostname_options,
        )
    else:
        client = smtp_factory(config["host"], config["port"], timeout=config["timeout"], **hostname_options)
    try:
        client.ehlo()
        if not config["use_ssl"] and config["use_tls"]:
            client.starttls(context=context)
            client.ehlo()
        _smtp_login_utf8(client, config["username"], config["password"])
        return client
    except Exception:
        _close_smtp(client)
        raise


def _close_smtp(client: Any) -> None:
    try:
        client.quit()
    except Exception:
        try:
            client.close()
        except Exception:
            pass


def _set_smtp_send_timeout(client: Any, config: dict[str, Any]) -> None:
    sock = getattr(client, "sock", None)
    if sock is not None and hasattr(sock, "settimeout"):
        sock.settimeout(max(int(config["timeout"]), SMTP_SEND_TIMEOUT_SECONDS))


def _human_error(
    error: Exception, *, host: str = "", port: int | None = None, verification: bool = False
) -> str:
    endpoint = f" verso {host}:{port}" if host and port else ""
    if isinstance(error, PecBridgeValidationError):
        return str(error)
    if isinstance(error, smtplib.SMTPAuthenticationError):
        return (
            "Autenticazione SMTP PEC locale non riuscita"
            f"{endpoint}. Verifica username PEC, password e indirizzo mittente: "
            "l'invio parte dal PC in uso tramite Local Signer."
        )
    if isinstance(error, (socket.timeout, TimeoutError)):
        return (
            "Timeout SMTP PEC locale"
            f"{endpoint}: il provider non ha risposto entro il tempo limite da questo PC."
        )
    if isinstance(error, socket.gaierror):
        return f"Host SMTP PEC non risolto{endpoint}. Verifica il nome del server."
    if isinstance(error, ConnectionRefusedError):
        return f"Connessione SMTP PEC rifiutata{endpoint}. Verifica porta e SSL/TLS."
    if isinstance(error, ssl.SSLError):
        return f"Errore TLS/SSL SMTP PEC{endpoint}. Verifica porta, SSL/TLS e certificati del provider."
    if isinstance(error, smtplib.SMTPServerDisconnected):
        if verification:
            return (
                f"Connessione SMTP PEC locale interrotta{endpoint} durante la verifica. "
                "Nessuna email è stata inviata. Verifica porta e modalità SSL/TLS."
            )
        return (
            "Connessione SMTP PEC locale interrotta"
            f"{endpoint}. Il provider ha chiuso la connessione durante la trasmissione. "
            "Nessun nuovo tentativo automatico è stato eseguito per evitare un invio duplicato: "
            "verifica le ricevute PEC prima di riprovare."
        )
    if isinstance(error, smtplib.SMTPException):
        return f"Errore SMTP PEC locale{endpoint}: {error}"
    if isinstance(error, OSError):
        return f"Errore di rete SMTP PEC locale{endpoint}: {error}"
    return f"Errore SMTP PEC locale{endpoint}: {error}"


def test_pec_smtp_local(
    payload: dict[str, Any],
    *,
    smtp_factory: Any = smtplib.SMTP,
    smtp_ssl_factory: Any = smtplib.SMTP_SSL,
) -> dict[str, Any]:
    config: dict[str, Any] = {}
    client = None
    try:
        config = _payload_config(payload)
        client = _connect_and_login(
            config,
            smtp_factory=smtp_factory,
            smtp_ssl_factory=smtp_ssl_factory,
        )
        return {
            "ok": True,
            "canale": "locale",
            "messaggio": "Connessione SMTP PEC riuscita.",
            "endpoint": f"{config['host']}:{config['port']}",
        }
    except Exception as exc:
        return {
            "ok": False,
            "canale": "locale",
            "messaggio": _human_error(
                exc,
                host=str(config.get("host") or ""),
                port=config.get("port"),
                verification=True,
            ),
        }
    finally:
        if client is not None:
            _close_smtp(client)


def _recipients(value: Any) -> list[str]:
    if isinstance(value, str):
        return [chunk.strip() for chunk in value.replace(";", ",").split(",") if chunk.strip()]
    if isinstance(value, (list, tuple, set)):
        return [_text(item) for item in value if _text(item)]
    return []


def _attachment_parts(item: dict[str, Any]) -> tuple[str, bytes, str]:
    filename = _text(item.get("filename") or item.get("nome") or item.get("name"))
    encoded = _text(item.get("content_base64") or item.get("base64") or item.get("contenuto_base64"))
    if not filename:
        raise PecBridgeValidationError("Nome allegato mancante.")
    if not encoded:
        raise PecBridgeValidationError(f"Contenuto base64 mancante per l'allegato {filename}.")
    try:
        content = base64.b64decode(encoded, validate=True)
    except Exception as exc:
        raise PecBridgeValidationError(f"Allegato {filename} non e' base64 valido.") from exc
    if filename.lower() == "atto.enc" and not _is_cms_enveloped_data(content):
        raise PecBridgeValidationError(
            "Allegato Atto.enc non conforme: il file non e' un CMS EnvelopedData ministeriale valido."
        )
    mime_type = _text(item.get("mime_type") or item.get("content_type")) or (
        mimetypes.guess_type(filename)[0] or "application/octet-stream"
    )
    return filename, content, mime_type


def _build_message(payload: dict[str, Any], config: dict[str, Any]) -> tuple[EmailMessage, list[str]]:
    to_recipients = _recipients(payload.get("to") or payload.get("destinatari") or payload.get("destinatario"))
    cc_recipients = _recipients(payload.get("cc"))
    bcc_recipients = _recipients(payload.get("bcc"))
    if not to_recipients and not cc_recipients and not bcc_recipients:
        raise PecBridgeValidationError("Destinatario PEC mancante.")

    subject = _text(payload.get("subject") or payload.get("oggetto")) or "Messaggio PEC IUSENTRA"
    body = _text(payload.get("body") or payload.get("corpo")) or "Invio generato da IUSENTRA."

    raw_attachments = payload.get("attachments") or payload.get("allegati") or []
    if not isinstance(raw_attachments, list):
        raise PecBridgeValidationError("Formato allegati non valido.")
    _validate_deposito_pec_contract(subject, raw_attachments)

    msg = EmailMessage()
    msg["From"] = config["sender"]
    if to_recipients:
        msg["To"] = ", ".join(to_recipients)
    if cc_recipients:
        msg["Cc"] = ", ".join(cc_recipients)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    # Message-ID must stay ASCII even when the Windows PC name contains accents.
    msg["Message-ID"] = make_msgid(domain=socket.getfqdn().encode("idna").decode("ascii"))
    msg.set_content(body)

    total_attachment_bytes = 0
    for item in raw_attachments:
        if not isinstance(item, dict):
            raise PecBridgeValidationError("Formato allegato non valido.")
        filename, content, mime_type = _attachment_parts(item)
        total_attachment_bytes += len(content)
        if total_attachment_bytes > MAX_ATTACHMENT_BYTES:
            raise PecBridgeValidationError("Allegati troppo grandi per il ponte PEC locale.")
        maintype, _, subtype = mime_type.partition("/")
        if not maintype or not subtype:
            maintype, subtype = "application", "octet-stream"
        msg.add_attachment(content, maintype=maintype, subtype=subtype, filename=filename)

    return msg, [*to_recipients, *cc_recipients, *bcc_recipients]


_EVIDENCE_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _evidence_address(value):
    raw = str(value or "").strip()
    parsed = getaddresses([raw])
    if len(parsed) != 1 or "\r" in raw or "\n" in raw:
        raise ValueError("Indirizzo del piano PEC non valido.")
    address = parsed[0][1]
    if address.count("@") != 1 or any(c.isspace() for c in address):
        raise ValueError("Indirizzo del piano PEC non valido.")
    return address.casefold()


def _prepare_send_evidence(payload, message, recipients, sender):
    """Valida prima di SMTP e misura i byte effettivi delle parti MIME."""
    plan = payload.get("iusentraPlan")
    if plan is None:
        return None
    if not isinstance(plan, dict):
        raise ValueError("Piano immutabile PEC non valido.")
    fields = {key: str(plan.get(key) or "").strip()
              for key in ("id", "sha256", "localMessageId", "notificationId")}
    if not all(fields.values()) or not _EVIDENCE_SHA256.fullmatch(fields["sha256"]):
        raise ValueError("Riferimenti del piano immutabile PEC mancanti.")
    attachments = []
    for part in message.iter_attachments():
        content = part.get_payload(decode=True)
        if not isinstance(content, bytes) or not part.get_filename():
            raise ValueError("Byte MIME dell'allegato non disponibili.")
        attachments.append({"filename": part.get_filename(),
                            "sha256": hashlib.sha256(content).hexdigest(),
                            "sizeBytes": len(content), "mimeType": part.get_content_type()})
    if not attachments:
        raise ValueError("Il piano immutabile PEC richiede gli allegati preparati.")
    addresses = [_evidence_address(address)
                 for _, address in getaddresses([", ".join(recipients)])]
    if len(addresses) != len(set(addresses)):
        raise ValueError("Destinatari duplicati nel piano immutabile PEC.")
    return {"schemaVersion": 1, "messageId": str(message["Message-ID"]).strip(),
            "planId": fields["id"], "planSha256": fields["sha256"],
            "localMessageId": fields["localMessageId"], "notificationId": fields["notificationId"],
            "senderPec": _evidence_address(sender), "recipientPecs": addresses, "attachments": attachments,
            "timestampSource": "local_signer_smtp_ack"}


def _smtp_observation(prepared, accepted):
    observed = datetime.now(timezone.utc).isoformat()
    if prepared is None or not accepted:
        return {"sent_at": observed} if accepted else {}
    return {"sent_at": observed,
            "send_evidence": {**prepared, "recipientPecs": [_evidence_address(a) for a in accepted],
                              "observedAt": observed}}


def send_pec_local(
    payload: dict[str, Any],
    *,
    smtp_factory: Any = smtplib.SMTP,
    smtp_ssl_factory: Any = smtplib.SMTP_SSL,
) -> dict[str, Any]:
    config: dict[str, Any] = {}
    client = None
    submission_started = False
    try:
        config = _payload_config(payload)
        message, recipients = _build_message(payload, config)
        prepared_evidence = _prepare_send_evidence(payload, message, recipients, config["sender"])
        sender = config["sender"]
        if prepared_evidence is not None:
            recipients = prepared_evidence["recipientPecs"]
            sender = prepared_evidence["senderPec"]
        client = _connect_and_login(
            config,
            smtp_factory=smtp_factory,
            smtp_ssl_factory=smtp_ssl_factory,
        )
        _set_smtp_send_timeout(client, config)
        submission_started = True
        refused = client.send_message(message, from_addr=sender, to_addrs=recipients)
        refused_addresses = {str(address).strip().casefold() for address in (refused or {})}
        accepted = [address for address in recipients if address.strip().casefold() not in refused_addresses]
        observation = _smtp_observation(prepared_evidence, accepted)
        if refused:
            return {
                "ok": False, "inviato": False, "canale": "locale", "submission_started": True,
                "partial": bool(accepted), "message_id": message["Message-ID"],
                "destinatari": accepted,
                "refused_destinatari": [address for address in recipients
                                       if address.strip().casefold() in refused_addresses],
                **observation,
                "messaggio": "Il provider ha rifiutato alcuni destinatari. Non ripetere "
                             "automaticamente l'invio: acquisire gli invii accettati e verificare le ricevute.",
            }
        return {
            "ok": True,
            "inviato": True,
            "submission_started": True,
            "canale": "locale",
            "message_id": message["Message-ID"],
            "destinatari": recipients,
            **observation,
            "messaggio": "PEC inviata dal PC locale tramite Local Signer.",
        }
    except Exception as exc:
        return {
            "ok": False,
            "inviato": False,
            "submission_started": submission_started,
            "canale": "locale",
            "messaggio": _human_error(
                exc,
                host=str(config.get("host") or ""),
                port=config.get("port"),
            ),
        }
    finally:
        if client is not None:
            _close_smtp(client)
