"""Prove del protocollo Local Signer sul MIME reale, con SMTP esclusivamente sintetico."""
from __future__ import annotations

import base64
import hashlib
import smtplib
from datetime import datetime
from email import policy
from email.parser import BytesParser

import pytest

from local_signer_mod.pec_bridge import send_pec_local


class SyntheticSMTP:
    instances = []
    refused = {}
    failure = None
    send_message = smtplib.SMTP.send_message

    def __init__(self, *args, **kwargs):
        self.wire = []
        self.instances.append(self)

    def ehlo(self):
        return 250, b"synthetic"

    def ehlo_or_helo_if_needed(self):
        pass

    def login(self, username, password):
        return 235, b"synthetic"

    def sendmail(self, sender, recipients, message, mail_options=(), rcpt_options=()):
        self.wire.append((sender, recipients, message))
        if self.failure:
            raise self.failure
        return self.refused

    def quit(self):
        pass


@pytest.fixture(autouse=True)
def isolated_smtp():
    SyntheticSMTP.instances.clear()
    SyntheticSMTP.refused = {}
    SyntheticSMTP.failure = None


def payload():
    return {
        "smtp_host": "smtp.synthetic.invalid", "smtp_port": 465, "use_ssl": True,
        "username": "studio@example.test", "password": "solo-fixture",
        "from": "studio@example.test", "to": ["prima@example.test", "seconda@example.test"],
        "subject": "Notificazione sintetica", "body": "Prova senza trasmissione di rete.",
        "attachments": [{"filename": "Atto già firmato.pdf.p7m", "mime_type": "application/pkcs7-mime",
                         "content_base64": base64.b64encode(b"firma\x00immutabile\xff").decode(),
                         "sha256": "0" * 64}],
        "iusentraPlan": {"id": "piano-1", "sha256": "a" * 64,
                        "localMessageId": "locale-1", "notificationId": "notifica-1"},
    }


def test_evidence_measures_exact_mime_bytes_and_observed_utc_ack():
    request = payload()
    actual = send_pec_local(request, smtp_ssl_factory=SyntheticSMTP)
    assert actual["ok"] is True and actual["submission_started"] is True
    smtp = SyntheticSMTP.instances[0]
    assert len(smtp.wire) == 1
    sender, recipients, wire = smtp.wire[0]
    parsed = BytesParser(policy=policy.default).parsebytes(wire)
    attachments = list(parsed.iter_attachments())
    assert len(attachments) == 1
    received = attachments[0].get_payload(decode=True)
    assert received == b"firma\x00immutabile\xff"
    evidence = actual["send_evidence"]
    assert evidence["attachments"] == [{
        "filename": attachments[0].get_filename(), "mimeType": attachments[0].get_content_type(),
        "sizeBytes": len(received), "sha256": hashlib.sha256(received).hexdigest(),
    }]
    assert evidence["attachments"][0]["sha256"] != request["attachments"][0]["sha256"]
    assert evidence["recipientPecs"] == recipients
    assert evidence["senderPec"] == sender
    assert evidence["planId"] == "piano-1"
    assert evidence["planSha256"] == "a" * 64
    assert evidence["localMessageId"] == "locale-1"
    assert evidence["notificationId"] == "notifica-1"
    assert actual["message_id"] == str(parsed["Message-ID"]).strip()
    assert evidence["messageId"] == actual["message_id"]
    assert evidence["observedAt"] == actual["sent_at"]
    assert datetime.fromisoformat(actual["sent_at"]).utcoffset().total_seconds() == 0
    assert evidence["timestampSource"] == "local_signer_smtp_ack"
    assert "solo-fixture" not in str(actual)


def test_partial_smtp_refusal_records_only_accepted_recipients_without_retry():
    SyntheticSMTP.refused = {"seconda@example.test": (550, b"rejected synthetic")}
    actual = send_pec_local(payload(), smtp_ssl_factory=SyntheticSMTP)
    assert actual["ok"] is False and actual["partial"] is True
    assert actual["submission_started"] is True
    assert actual["destinatari"] == ["prima@example.test"]
    assert actual["refused_destinatari"] == ["seconda@example.test"]
    assert actual["send_evidence"]["recipientPecs"] == ["prima@example.test"]
    assert actual["message_id"]
    assert len(SyntheticSMTP.instances) == 1
    assert len(SyntheticSMTP.instances[0].wire) == 1


def test_ambiguous_smtp_timeout_has_no_fake_ack_and_never_retries():
    SyntheticSMTP.failure = smtplib.SMTPServerDisconnected("synthetic disconnect")
    actual = send_pec_local(payload(), smtp_ssl_factory=SyntheticSMTP)
    assert actual["ok"] is False and actual["submission_started"] is True
    assert "send_evidence" not in actual and "sent_at" not in actual
    assert len(SyntheticSMTP.instances) == 1
    assert len(SyntheticSMTP.instances[0].wire) == 1


@pytest.mark.parametrize("field,value", [
    ("sha256", "non-un-hash"), ("id", ""), ("localMessageId", ""), ("notificationId", ""),
])
def test_invalid_snapshot_references_block_before_smtp(field, value):
    request = payload()
    request["iusentraPlan"][field] = value
    actual = send_pec_local(request, smtp_ssl_factory=SyntheticSMTP)
    assert actual["ok"] is False
    assert actual["submission_started"] is False
    assert not SyntheticSMTP.instances


def test_legacy_bridge_submission_does_not_invent_snapshot_proof():
    request = payload()
    del request["iusentraPlan"]
    actual = send_pec_local(request, smtp_ssl_factory=SyntheticSMTP)
    assert actual["ok"] is True
    assert "send_evidence" not in actual
    assert len(SyntheticSMTP.instances[0].wire) == 1


def test_full_refusal_has_no_successful_send_evidence():
    SyntheticSMTP.refused = {address: (550, b"rejected") for address in payload()["to"]}
    actual = send_pec_local(payload(), smtp_ssl_factory=SyntheticSMTP)
    assert actual["ok"] is False and actual["partial"] is False
    assert actual["destinatari"] == []
    assert "send_evidence" not in actual and "sent_at" not in actual


@pytest.mark.parametrize("light", [False, True])
@pytest.mark.parametrize("source_path", ["tools/local_signer.py", "tools/dist/local_signer.py"])
def test_ping_advertises_snapshot_protocol_without_accessing_signature_devices(monkeypatch, light, source_path):
    import importlib.util
    from pathlib import Path
    from types import SimpleNamespace
    source = Path(__file__).resolve().parents[1] / source_path
    spec = importlib.util.spec_from_file_location("snapshot_local_signer_test", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "_libreria_del_produttore", lambda *_: None)
    monkeypatch.setattr(module, "_ping_query_preferences", lambda *_: {
        "prefer_issuer": "", "prefer_subject": "", "prefer_cf": "", "auto": False,
    })
    monkeypatch.setattr(module, "_curl_disponibile", lambda: False)
    monkeypatch.setattr(module, "_cleanup_pin_sessions", lambda: 0)
    monkeypatch.setattr(module, "_cleanup_pst_sessions", lambda: 0)
    monkeypatch.setattr(module, "_info_token", lambda *_: pytest.fail("nessun accesso al dispositivo"))
    monkeypatch.setattr(module.sys, "platform", "linux")
    captured = []
    handler = SimpleNamespace(path="/ping?light=1" if light else "/ping",
                              _send_json=lambda response: captured.append(response))
    module._Handler._ping(handler)
    assert captured[0]["ok"] is True
    assert captured[0]["pec_send_evidence_v1"] is True


def test_upgrade_from_140_installs_snapshot_protocol_from_real_download_routes(monkeypatch, tmp_path):
    import importlib.util
    from pathlib import Path
    from urllib.parse import urlsplit

    from tests.test_local_signer import _cfg_web
    from tools import local_signer as signer
    from web.app import create_app

    published_version = signer.VERSION
    assert signer._versione_tuple(published_version) > signer._versione_tuple("1.6.140")
    root = Path(__file__).resolve().parents[1]
    install = tmp_path / "LocalSigner"
    install.mkdir()
    (install / "local_signer.py").write_text('VERSION = "1.6.140"\n', encoding="utf-8")
    restarted = []
    app = create_app(_cfg_web(tmp_path / "app"))
    monkeypatch.setattr(signer, "VERSION", "1.6.140")
    monkeypatch.setattr(signer, "_local_signer_install_dir", lambda: install)
    monkeypatch.setattr(signer, "_programma_riavvio_local_signer", lambda: restarted.append(True))

    with app.test_client() as client:
        def download(url):
            response = client.get(urlsplit(url).path)
            assert response.status_code == 200
            return response.data
        monkeypatch.setattr(signer, "_scarica_sorgente", download)
        result = signer._aggiorna_sorgenti_local_signer("http://127.0.0.1:8080")

    assert result["versione_precedente"] == "1.6.140"
    assert result["versione_destinazione"] == published_version
    assert restarted == [True]
    for name, _ in signer._LOCAL_SIGNER_SOURCE_FILES:
        assert (install / name).read_bytes() == (root / "tools/dist" / name).read_bytes()
    for name in signer._LOCAL_SIGNER_SOURCE_MOD_FILES:
        assert (install / "local_signer_mod" / name).read_bytes() == (
            root / "tools/dist/local_signer_mod" / name
        ).read_bytes()

    spec = importlib.util.spec_from_file_location("installed_snapshot_bridge", install / "local_signer_mod/pec_bridge.py")
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    sent = bridge.send_pec_local(payload(), smtp_ssl_factory=SyntheticSMTP)
    assert sent["ok"] is True
    assert sent["send_evidence"]["attachments"][0]["sha256"] == hashlib.sha256(b"firma\x00immutabile\xff").hexdigest()
    assert len(SyntheticSMTP.instances) == 1
    assert len(SyntheticSMTP.instances[0].wire) == 1


def test_snapshot_envelope_uses_exact_addresses_and_keeps_identity_comments():
    request = payload()
    request["to"] = ("prima@example.test (codice fiscale: PRIMA pubblico elenco: INI-PEC), "
                     "seconda@example.test (codice fiscale: SECONDA pubblico elenco: INAD)")
    actual = send_pec_local(request, smtp_ssl_factory=SyntheticSMTP)
    assert actual["ok"] is True
    sender, recipients, wire = SyntheticSMTP.instances[0].wire[0]
    assert recipients == ["prima@example.test", "seconda@example.test"]
    assert actual["send_evidence"]["recipientPecs"] == recipients
    parsed = BytesParser(policy=policy.default).parsebytes(wire)
    assert b"codice fiscale:" in wire
    assert [address.addr_spec for address in parsed["To"].addresses] == recipients
