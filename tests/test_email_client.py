from __future__ import annotations

from tests.mailbox_test_support import sql_mailbox
from pct.email_sql_client import GestioneEmailSQL

import email
import json
import os
import sys
import zipfile
from datetime import datetime
from email.message import EmailMessage
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

from flask import g

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pct.config_studio import ConfigPEC, ConfigSMTP, ConfigStudio, GestioneConfigStudio
from pct.auth import GestioneUtenti
from pct.email_client import (
    CartellaEmail,
    EmailRicevuta,
    GestioneEmailRicevute,
    StatoEmail,
    _trova_fascicolo_da_email,
    aggiorna_comunicazioni_cancelleria_da_email,
    aggiorna_esiti_da_email,
    cartelle_imap_standard,
    sincronizza_pec_e_fascicoli,
)
from pct.fascicoli import GestioneFascicoli, TipoAttivita, TipoFascicolo
from pct.runtime_resilience import clear_runtime_circuit_breakers


def test_bootstrap_carica_env_locale_prima_della_configurazione(tmp_path, monkeypatch):
    from web.services.local_env_runtime import load_local_env_file

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PCT_SECRET_KEY", raising=False)
    (tmp_path / ".env").write_text(
        "PCT_SECRET_KEY=chiave-stabile-per-decrittare-config-pec\n",
        encoding="utf-8",
    )

    load_local_env_file()

    assert os.environ["PCT_SECRET_KEY"] == "chiave-stabile-per-decrittare-config-pec"


def _cfg_web(tmp_path: Path) -> dict:
    os.makedirs(str(tmp_path / "backup"), exist_ok=True)
    return {
        "TESTING": True,
        "SECRET_KEY": "test",
        "AUTH_DB": str(tmp_path / "utenti.json"),
        "AUDIT_DB": str(tmp_path / "audit.json"),
        "CLIENTI_DB": str(tmp_path / "clienti.json"),
        "CONDIVISIONI_DB": str(tmp_path / "condivisioni.json"),
        "FASCICOLI_DB": str(tmp_path / "fascicoli.json"),
        "FASCICOLI_DOCS": str(tmp_path / "docs"),
        "FASCICOLI_ARCH": str(tmp_path / "arch"),
        "AGENDA_DB": str(tmp_path / "agenda.json"),
        "SCADENZIARIO_DB": str(tmp_path / "scadenze.json"),
        "MESSAGGI_DB": str(tmp_path / "messaggi.json"),
        "BACKUP_DIR": str(tmp_path / "backup"),
        "SEARCH_INDEX": str(tmp_path / "search.db"),
        "SOGGETTI_DB": str(tmp_path / "soggetti.json"),
        "SOGGETTI_PARTI_DB": str(tmp_path / "parti.json"),
        "EMAIL_CASELLA_DB": str(tmp_path / "email" / "casella.json"),
        "EMAIL_ORDINARIA_DB": str(tmp_path / "email" / "ordinaria.json"),
        "STUDIO_CONFIG": str(tmp_path / "config" / "studio.json"),
    }


def _autentica_admin_session(app, client, cfg: dict) -> None:
    utenti = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key=app.secret_key,
    )
    admin = utenti.get_by_username("admin")
    assert admin is not None
    with client.session_transaction() as session_data:
        session_data["user_id"] = admin.id
        session_data["tenant_slug"] = ""
        session_data["auth_scope"] = "platform"
        session_data["auth_tenant_slug"] = ""
        session_data["last_activity"] = datetime.now().isoformat()


def _signed_payload_p7m(payload: bytes) -> bytes:
    from asn1crypto import algos, cms

    signed = cms.SignedData(
        {
            "version": "v1",
            "digest_algorithms": [algos.DigestAlgorithm({"algorithm": "sha256"})],
            "encap_content_info": {"content_type": "data", "content": payload},
            "signer_infos": [],
        }
    )
    return cms.ContentInfo({"content_type": "signed_data", "content": signed}).dump()


def _signed_pdf_p7m(pdf_bytes: bytes | None = None) -> bytes:
    payload = pdf_bytes or b"%PDF-1.4\n% allegato firmato\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
    return _signed_payload_p7m(payload)


def _textual_attachment_samples() -> list[tuple[str, str, bytes, list[str]]]:
    xml = b'<?xml version="1.0" encoding="UTF-8"?><DatiAtto><Oggetto>Deposito prova</Oggetto></DatiAtto>'
    eml = (
        b"Subject: Prova PEC\r\n"
        b"From: cancelleria@example.test\r\n"
        b"To: studio@example.test\r\n"
        b"\r\n"
        b"Corpo messaggio EML"
    )
    txt = "Promemoria operativo leggibile".encode("utf-8")
    return [
        ("DatiAtto.xml", "application/xml", xml, ["Documento XML", "DatiAtto", "Deposito prova"]),
        (
            "DatiAtto.xml.p7m",
            "application/pkcs7-mime",
            _signed_payload_p7m(xml),
            ["Documento XML firmato", "DatiAtto", "Deposito prova"],
        ),
        ("messaggio.eml", "message/rfc822", eml, ["Email PEC / EML", "Prova PEC", "Corpo messaggio EML"]),
        ("nota.txt", "text/plain", txt, ["Documento di testo", "Promemoria operativo leggibile"]),
    ]


def test_email_blueprint_usa_storage_tenant_per_sincronizzazione(tmp_path):
    from web.app import create_app
    import web.blueprints.email_client as email_routes

    cfg = _cfg_web(tmp_path / "root")
    tenant_root = tmp_path / "tenant"
    tenant_email_db = tenant_root / "email" / "casella.json"
    tenant_config = tenant_root / "config" / "studio.json"
    root_email_db = Path(cfg["EMAIL_CASELLA_DB"])
    root_config = Path(cfg["STUDIO_CONFIG"])
    GestioneConfigStudio(str(root_config)).aggiorna(ConfigStudio(pec=ConfigPEC(indirizzo="root@example.it")))
    GestioneConfigStudio(str(tenant_config)).aggiorna(ConfigStudio(pec=ConfigPEC(indirizzo="tenant@example.it")))

    sql_mailbox(tenant_email_db)
    app = create_app(cfg)
    with app.test_request_context("/email/sincronizza", method="POST"):
        g.data_paths = {
            "EMAIL_CASELLA_DB": str(tenant_email_db),
            "STUDIO_CONFIG": str(tenant_config),
        }
        gestore = email_routes._get_gestore()
        pec = email_routes._get_config_pec()

    assert gestore.db_path == tenant_email_db
    assert pec is not None
    assert pec.indirizzo == "tenant@example.it"
    assert gestore.db_path != root_email_db


def test_impostazioni_payload_smtp_locale_usa_password_pec_salvata_del_tenant(tmp_path):
    from web.app import create_app
    import web.blueprints.impostazioni as impostazioni_routes

    cfg = _cfg_web(tmp_path / "root")
    tenant_config = tmp_path / "tenant" / "config" / "studio.json"
    GestioneConfigStudio(str(tenant_config)).aggiorna(
        ConfigStudio(
            pec=ConfigPEC(
                indirizzo="studio@pec.example.it",
                username="login-salvato",
                password="segreta",
                smtp_host="smtp.pec.example.it",
                smtp_port=465,
                use_ssl=True,
                use_tls=False,
            )
        )
    )

    app = create_app(cfg)
    with app.test_request_context(
        "/impostazioni/pec/local-smtp-payload",
        method="POST",
        json={
            "indirizzo": "payload@pec.example.it",
            "username": "login-payload",
            "smtp_host": "smtp.override.example.it",
            "smtp_port": 587,
            "use_ssl": False,
            "use_tls": True,
        },
    ):
        g.utente_corrente = SimpleNamespace(id="u1", ha_permesso=lambda permesso: permesso == "messaggi.credenziali_caselle")
        g.data_paths = {"STUDIO_CONFIG": str(tenant_config)}
        response = impostazioni_routes.pec_local_smtp_payload()

    payload = response.get_json()
    assert payload["ok"] is True
    assert payload["payload"]["indirizzo"] == "studio@pec.example.it"
    assert payload["payload"]["username"] == "login-salvato"
    assert payload["payload"]["password"] == "segreta"
    assert payload["payload"]["smtp_host"] == "smtp.pec.example.it"
    assert payload["payload"]["smtp_port"] == 465
    assert payload["payload"]["use_ssl"] is True
    assert payload["payload"]["use_tls"] is False


def test_email_pec_scrivi_invia_dal_canale_pec_dedicato_senza_local_signer(tmp_path, monkeypatch):
    from pct.messaggi import GestioneMessaggi, StatoMessaggio
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    GestioneConfigStudio(cfg["STUDIO_CONFIG"]).aggiorna(
        ConfigStudio(
            pec=ConfigPEC(
                indirizzo="studio@example.pec.it",
                password="segreta",
                smtp_host="smtp.pec.example.it",
                smtp_port=465,
                use_ssl=True,
            )
        )
    )

    def _inviato(self, **kwargs):
        return SimpleNamespace(
            id="pec-1",
            stato=StatoMessaggio.INVIATO,
            errore="",
            email_destinatario=kwargs["destinatario"],
            oggetto=kwargs["oggetto"],
            corpo=kwargs["corpo_testo"],
            corpo_html="",
            sid_esterno="<pec-1@example.test>",
            creato_il="2026-05-26T10:00:00",
            inviato_il="2026-05-26T10:00:01",
        )

    monkeypatch.setattr(GestioneMessaggi, "invia_email", _inviato)
    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)
        response = client.post(
            "/email/scrivi",
            data={"a": "cliente@example.pec.it", "oggetto": "PEC test", "corpo": "Test"},
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
        )

    payload = response.get_json()
    assert response.status_code == 200
    assert payload["ok"] is True
    assert payload["redirect"].endswith("/email/?cartella=INVIATI")
    sent = sql_mailbox(cfg["EMAIL_CASELLA_DB"]).tutte(cartella=CartellaEmail.INVIATI)
    assert len(sent) == 1
    assert sent[0].destinatari == "cliente@example.pec.it"
    assert sent[0].message_id == "<pec-1@example.test>"


def test_email_pec_scrivi_usa_smtp_backend_server_reale(tmp_path, monkeypatch):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    GestioneConfigStudio(cfg["STUDIO_CONFIG"]).aggiorna(
        ConfigStudio(
            pec=ConfigPEC(
                indirizzo="studio@example.pec.it",
                password="segreta",
                smtp_host="smtp.pec.example.it",
                smtp_port=465,
                use_ssl=True,
            )
        )
    )
    calls: dict[str, object] = {}

    class DummySMTP:
        def __init__(self, host, port, *, context=None, timeout=None):
            calls["host"] = host
            calls["port"] = port
            calls["timeout"] = timeout
            calls["context"] = context

        def login(self, username, password):
            calls["login"] = (username, password)

        def send_message(self, mime, *, from_addr=None, to_addrs=None):
            calls["from_addr"] = from_addr
            calls["to_addrs"] = list(to_addrs or [])
            calls["subject"] = mime["Subject"]
            calls["message_id"] = mime["Message-ID"]

        def quit(self):
            calls["quit"] = True

    monkeypatch.setattr("pct.messaggi._SMTP_SSLv4", DummySMTP)
    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)
        response = client.post(
            "/email/scrivi",
            data={
                "a": "cliente@example.pec.it, secondo@example.pec.it",
                "oggetto": "PEC backend",
                "corpo": "Test server",
            },
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
        )

    payload = response.get_json()
    assert response.status_code == 200
    assert payload["ok"] is True
    assert "server dello studio" in payload["message"]
    assert calls["host"] == "smtp.pec.example.it"
    assert calls["port"] == 465
    assert calls["timeout"] == 30
    assert calls["login"] == ("studio@example.pec.it", "segreta")
    assert calls["from_addr"] == "studio@example.pec.it"
    assert calls["to_addrs"] == ["cliente@example.pec.it", "secondo@example.pec.it"]
    assert calls["subject"] == "PEC backend"
    assert calls["quit"] is True
    sent = sql_mailbox(cfg["EMAIL_CASELLA_DB"]).tutte(cartella=CartellaEmail.INVIATI)
    assert len(sent) == 1
    assert sent[0].destinatari == "cliente@example.pec.it, secondo@example.pec.it"
    assert sent[0].message_id == calls["message_id"]


def test_email_pec_scrivi_invia_allegato_via_smtp_backend(tmp_path, monkeypatch):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    GestioneConfigStudio(cfg["STUDIO_CONFIG"]).aggiorna(
        ConfigStudio(
            pec=ConfigPEC(
                indirizzo="studio@example.pec.it",
                password="segreta",
                smtp_host="smtp.pec.example.it",
                smtp_port=465,
                use_ssl=True,
            )
        )
    )
    calls: dict[str, object] = {}

    class DummySMTP:
        def __init__(self, host, port, *, context=None, timeout=None):
            calls["host"] = host
            calls["port"] = port

        def login(self, username, password):
            calls["login"] = (username, password)

        def send_message(self, mime, *, from_addr=None, to_addrs=None):
            calls["from_addr"] = from_addr
            calls["to_addrs"] = list(to_addrs or [])
            calls["subject"] = mime["Subject"]
            calls["message_id"] = mime["Message-ID"]
            calls["attachments"] = [
                part.get_filename()
                for part in mime.walk()
                if part.get_content_disposition() == "attachment"
            ]

        def quit(self):
            calls["quit"] = True

    monkeypatch.setattr("pct.messaggi._SMTP_SSLv4", DummySMTP)
    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)
        response = client.post(
            "/email/scrivi",
            data={
                "a": "cliente@example.pec.it",
                "oggetto": "PEC backend allegato",
                "corpo": "Test server con allegato",
                "allegati": (BytesIO(b"contenuto allegato"), "verifica-pec.txt"),
            },
            content_type="multipart/form-data",
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
        )

    payload = response.get_json()
    assert response.status_code == 200
    assert payload["ok"] is True
    assert calls["login"] == ("studio@example.pec.it", "segreta")
    assert calls["attachments"] == ["verifica-pec.txt"]
    sent = sql_mailbox(cfg["EMAIL_CASELLA_DB"]).tutte(cartella=CartellaEmail.INVIATI)
    assert len(sent) == 1
    assert sent[0].oggetto == "PEC backend allegato"
    assert sent[0].message_id == calls["message_id"]


def test_email_pec_scrivi_server_fallito_non_viene_segnato_inviato(tmp_path, monkeypatch):
    from pct.messaggi import GestioneMessaggi, StatoMessaggio
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    GestioneConfigStudio(cfg["STUDIO_CONFIG"]).aggiorna(
        ConfigStudio(
            pec=ConfigPEC(
                indirizzo="studio@example.pec.it",
                password="segreta",
                smtp_host="smtp.pec.example.it",
                smtp_port=465,
                use_ssl=True,
            )
        )
    )

    def _fallito(self, **kwargs):
        return SimpleNamespace(stato=StatoMessaggio.FALLITO, errore="SMTP KO")

    monkeypatch.setenv("PEC_SEND_ENABLED", "1")
    monkeypatch.setattr(GestioneMessaggi, "invia_email", _fallito)

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)
        response = client.post(
            "/email/scrivi",
            data={"a": "cliente@example.pec.it", "oggetto": "PEC test", "corpo": "Test"},
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
        )

    assert response.status_code == 400
    assert response.get_json()["ok"] is False
    assert GestioneEmailRicevute(cfg["EMAIL_CASELLA_DB"]).statistiche()["inviati"] == 0


def test_email_pec_conferma_locale_registra_inviati_solo_dopo_message_id(tmp_path):
    from pct.messaggi import CanaleMsggio, GestioneMessaggi, StatoMessaggio
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)
        missing = client.post(
            "/email/scrivi/conferma-locale",
            data={"a": "cliente@example.pec.it", "oggetto": "PEC test", "corpo": "Test"},
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
        )
        notifica = client.post(
            "/email/scrivi/conferma-locale",
            data={
                "a": "controparte@example.pec.it",
                "oggetto": "Notificazione ai sensi della legge n. 53 del 1994",
                "corpo": "Test",
                "message_id": "<local-pec-notifica@example.test>",
            },
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
        )
        response = client.post(
            "/email/scrivi/conferma-locale",
            data={
                "a": "cliente@example.pec.it",
                "oggetto": "PEC test",
                "corpo": "Test",
                "message_id": "<local-pec@example.test>",
            },
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
        )

    assert missing.status_code == 400
    assert notifica.status_code == 400
    assert "Notifica ex L. 53/1994" in notifica.get_json()["message"]
    payload = response.get_json()
    assert response.status_code == 200
    assert payload["ok"] is True
    sent = sql_mailbox(cfg["EMAIL_CASELLA_DB"]).tutte(cartella=CartellaEmail.INVIATI)
    assert len(sent) == 1
    assert sent[0].message_id == "<local-pec@example.test>"
    storico = GestioneMessaggi(config=None, db_path=cfg["MESSAGGI_DB"]).tutti(canale=CanaleMsggio.EMAIL)
    assert storico[0].stato == StatoMessaggio.INVIATO
    assert storico[0].sid_esterno == "<local-pec@example.test>"


def test_base_template_non_renderizza_vecchio_lex_duplicato():
    template = Path("web/templates/base.html").read_text(encoding="utf-8")
    react_shell = Path("web/templates/react_shell.html").read_text(encoding="utf-8")
    email_data = Path("frontend/src/emailData.ts").read_text(encoding="utf-8")
    email_page = Path("frontend/src/components/EmailPecPage.tsx").read_text(encoding="utf-8")
    pec_api = Path("web/blueprints/pec_pipeline_api.py").read_text(encoding="utf-8")
    assert "__legacy_lex_disabled__" not in template
    assert "false and g.utente_corrente" not in template
    assert template.count('include "components/pct_ai_widget.html"') == 1
    assert "iusentra_embedded_source_view = request.args.get('embed') == 'source'" in template
    assert "{% if not iusentra_embedded_source_view %}" in template
    assert react_shell.count('id="lex-widget-root"') == 1  # widget Lex React (LexWidget)
    assert 'include "components/pct_ai_widget.html"' not in react_shell
    assert "iusentra_embedded_source_view = request.args.get('embed') == 'source'" in react_shell
    assert "{% if not iusentra_embedded_source_view %}" in react_shell
    assert '@pec_pipeline_api.get("/messages/<message_id>/source")' in pec_api
    assert "pec_archive_busy" in pec_api
    assert '"Retry-After"' in pec_api
    assert "response.status_code = 503" in pec_api
    assert "Archivio PEC in aggiornamento. Riprovo tra pochi secondi." in pec_api
    assert "embeddedSourceDetail" in Path("web/blueprints/react_shell.py").read_text(encoding="utf-8")
    assert "/api/pec/messages/${encodeURIComponent(pecId)}/source" in email_data
    detail_request = Path("frontend/src/emailDetailRequest.ts").read_text(encoding="utf-8")
    assert "fetchMailboxDetailJson" in email_data
    assert "sourceRetryStatuses = new Set([423, 429, 500, 503])" in detail_request
    assert "sourceRetry ? 3 : 1" in detail_request
    assert "sourceRetryStatuses.has(response.status)" in detail_request
    assert "450 + attempt * 550" in detail_request
    assert "encodeURIComponent(pecId)}/source`, true)" in email_data
    assert "getEmailPecEmbeddedSourceDetail" in email_data
    assert "getEmailPecSourceDetail" in email_page
    assert "getEmailPecEmbeddedSourceDetail(sourceId)" in email_page
    assert "const loader = mode === 'ordinaria' ? getEmailOrdinariaDetail : getEmailPecSourceDetail" in email_page


def test_email_casella_filtri_avanzati_e_flag_letto(tmp_path):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    ge = sql_mailbox(cfg["EMAIL_CASELLA_DB"])
    ge.aggiungi(
        EmailRicevuta(
            id="MAIL-1",
            cartella="INBOX",
            stato=StatoEmail.LETTA,
            mittente="cancelleria@giustiziapec.it",
            mittente_nome="Cancelleria",
            destinatari="studio@example.pec.it",
            oggetto="ACCETTAZIONE DEPOSITO TELEMATICO RG 1025/2024",
            data="2026-04-08T09:00:00",
            corpo_testo="Ricevuta PEC di accettazione",
            allegati=[{"nome": "ricevuta.eml", "size": 1024, "mime": "message/rfc822"}],
            stato_pct="ACCETTATO_PEC",
            origine="IMAP",
        )
    )
    ge.aggiungi(
        EmailRicevuta(
            id="MAIL-2",
            cartella="INBOX",
            stato=StatoEmail.NON_LETTA,
            mittente="operatore@example.com",
            oggetto="Memo interno",
            data="2026-04-08T10:00:00",
            corpo_testo="Promemoria",
            origine="IMAP",
        )
    )

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        response = client.get(
            "/api/v1/ui/email?cartella=INBOX&stato=LETTA&pst=1&con_allegati=1&stato_pct=ACCETTATO_PEC&data_da=2026-04-01&data_a=2026-04-30"
        )

        assert response.status_code == 200, response.get_data(as_text=True)
        assert [item["subject"] for item in response.get_json()["items"]] == [
            "ACCETTAZIONE DEPOSITO TELEMATICO RG 1025/2024"
        ]

        post = client.post("/email/MAIL-1/segna-non-letta", data={"cartella": "INBOX"}, follow_redirects=True)
        assert post.status_code == 200

    ge_reload = sql_mailbox(cfg["EMAIL_CASELLA_DB"])
    assert ge_reload.get("MAIL-1").stato == StatoEmail.NON_LETTA


def test_email_azioni_ignorano_next_esterno(tmp_path):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    sql_mailbox(cfg["EMAIL_CASELLA_DB"]).aggiungi(
        EmailRicevuta(id="PEC-1", cartella=CartellaEmail.INBOX, stato=StatoEmail.NON_LETTA, oggetto="PEC")
    )
    sql_mailbox(cfg["EMAIL_ORDINARIA_DB"]).aggiungi(
        EmailRicevuta(id="ORD-1", cartella=CartellaEmail.INBOX, stato=StatoEmail.NON_LETTA, oggetto="Email")
    )

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        pec = client.post(
            "/email/PEC-1/segna-letta",
            data={"cartella": "INBOX", "next": "https://evil.example/phish"},
            follow_redirects=False,
        )
        ordinaria = client.post(
            "/email-ordinaria/ORD-1/segna-letta",
            data={"cartella": "INBOX", "next": "https://evil.example/phish"},
            follow_redirects=False,
        )

    assert pec.status_code == 302
    assert pec.headers["Location"].endswith("/email/?cartella=INBOX")
    assert "evil.example" not in pec.headers["Location"]
    assert ordinaria.status_code == 302
    assert ordinaria.headers["Location"].endswith("/email-ordinaria/?cartella=INBOX")
    assert "evil.example" not in ordinaria.headers["Location"]


def test_email_route_ufficiale_serve_react_e_api_distingue_inviati_cestino(tmp_path):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    ge = sql_mailbox(cfg["EMAIL_CASELLA_DB"])
    ge.aggiungi(
        EmailRicevuta(
            id="MAIL-IN",
            cartella=CartellaEmail.INBOX,
            stato=StatoEmail.NON_LETTA,
            mittente="cancelleria@giustiziapec.it",
            oggetto="Comunicazione in arrivo",
            data="2026-04-08T09:00:00",
            corpo_testo="Arrivo",
            stato_pct="ACCETTATO_PEC",
        )
    )
    ge.aggiungi(
        EmailRicevuta(
            id="MAIL-SENT",
            cartella=CartellaEmail.INVIATI,
            stato=StatoEmail.LETTA,
            destinatari="cliente@example.it",
            oggetto="PEC inviata",
            data="2026-04-08T10:00:00",
            corpo_testo="Invio",
            origine="INVIATA",
        )
    )
    ge.aggiungi(
        EmailRicevuta(
            id="MAIL-TRASH",
            cartella=CartellaEmail.CESTINO,
            stato=StatoEmail.CESTINO,
            mittente="archivio@example.it",
            oggetto="PEC cestinata",
            data="2026-04-08T11:00:00",
            corpo_testo="Cestino",
        )
    )

    app = create_app(cfg)
    app.config["API_KEY"] = "react-test-key"
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        react = client.get("/email/")
        inbox_api = client.get("/api/v1/ui/email", query_string={"cartella": "INBOX"}, headers={"X-API-Key": "react-test-key"})
        sent_api = client.get("/api/v1/ui/email", query_string={"cartella": "INVIATI"}, headers={"X-API-Key": "react-test-key"})
        trash_api = client.get("/api/v1/ui/email", query_string={"cartella": "CESTINO"}, headers={"X-API-Key": "react-test-key"})

    sent_payload = sent_api.get_json()
    trash_payload = trash_api.get_json()

    assert react.status_code == 200
    assert '<html lang="it" class="react-shell-document">' in react.get_data(as_text=True)
    assert inbox_api.status_code == 200
    assert [item["folder"] for item in inbox_api.get_json()["items"]] == [CartellaEmail.INBOX]
    assert sent_api.status_code == 200
    assert trash_api.status_code == 200
    assert sent_payload["source"] == "repository_reali"
    assert sent_payload["summary"]["sent"] == 1
    assert sent_payload["items"][0]["folder"] == CartellaEmail.INVIATI
    assert trash_payload["summary"]["trash"] == 1
    assert trash_payload["items"][0]["folder"] == CartellaEmail.CESTINO


def test_email_react_payload_casella_grande_non_calcola_audit_dettagliato(tmp_path, monkeypatch):
    import web.services.react_email_bridge as bridge

    cfg = _cfg_web(tmp_path)
    ge = sql_mailbox(cfg["EMAIL_CASELLA_DB"])
    for index in range(81):
        ge.aggiungi(
            EmailRicevuta(
                id=f"PEC-LARGE-{index:03d}",
                cartella=CartellaEmail.INBOX,
                stato=StatoEmail.NON_LETTA,
                mittente="tribunale.palmi@civile.ptel.giustiziacert.it",
                oggetto=f"POSTA CERTIFICATA: COMUNICAZIONE RG {index}/2026",
                data=f"2026-04-08T10:{index % 60:02d}:00+02:00",
                corpo_testo="Comunicazione ministeriale " + ("testo " * 700),
                allegati=[{"nome": "Comunicazione.xml", "size": 2048, "mime": "application/xml"}],
                message_id=f"<pec-large-{index}@giustiziacert.it>",
                stato_pct="COMUNICAZIONE_CANCELLERIA",
            )
        )

    detail_flags: list[bool] = []

    def fake_summaries(*_args, include_details=True, **_kwargs):
        detail_flags.append(include_details)
        if include_details:
            raise AssertionError("La lista PEC grande non deve caricare audit dettagliato.")
        return {}

    def fake_all_summaries(*_args, include_details=True, **_kwargs):
        if include_details:
            raise AssertionError("La lista PEC grande non deve caricare audit-only dettagliati.")
        return []

    def fail_provisional(*_args, **_kwargs):
        raise AssertionError("La lista PEC grande non deve ricostruire il profilo PEC provvisorio.")

    monkeypatch.setattr(bridge, "_pec_audit_summaries", fake_summaries)
    monkeypatch.setattr(bridge, "_pec_audit_all_summaries", fake_all_summaries)
    monkeypatch.setattr(bridge, "_provisional_pec_audit_summary", fail_provisional)

    payload = bridge.build_react_email_payload(
        db_path=cfg["EMAIL_CASELLA_DB"],
        messaggi_db=cfg["MESSAGGI_DB"],
        limit=80,
    )

    encoded = json.dumps(payload, ensure_ascii=False)
    assert detail_flags == [False]
    assert payload["summary"]["filtered"] == 81
    assert len(payload["items"]) == 80
    assert all("pecAudit" not in item for item in payload["items"])
    assert len(encoded.encode("utf-8")) < 160_000


def test_email_ordinaria_route_react_api_e_repository_separato_da_pec(tmp_path):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    pec = sql_mailbox(cfg["EMAIL_CASELLA_DB"])
    ordinaria = sql_mailbox(cfg["EMAIL_ORDINARIA_DB"])
    pec.aggiungi(
        EmailRicevuta(
            id="PEC-1",
            cartella=CartellaEmail.INBOX,
            stato=StatoEmail.NON_LETTA,
            mittente="cancelleria@giustiziapec.it",
            oggetto="PEC da non mostrare nella posta ordinaria",
            data="2026-04-08T09:00:00",
            stato_pct="ACCETTATO_PEC",
        )
    )
    ordinaria.aggiungi(
        EmailRicevuta(
            id="MAIL-ORD-1",
            cartella=CartellaEmail.INBOX,
            stato=StatoEmail.NON_LETTA,
            mittente="cliente@example.it",
            mittente_nome="Cliente Ordinario",
            oggetto="Email ordinaria da lavorare",
            data="2026-04-08T10:00:00",
            corpo_testo="Richiesta informazioni pratica.",
        )
    )

    app = create_app(cfg)
    app.config["API_KEY"] = "react-test-key"
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)
        react = client.get("/email-ordinaria/")
        payload_response = client.get(
            "/api/v1/ui/email-ordinaria",
            headers={"X-API-Key": "react-test-key"},
        )
        pec_payload_response = client.get(
            "/api/v1/ui/email",
            headers={"X-API-Key": "react-test-key"},
        )

    payload = payload_response.get_json()
    pec_payload = pec_payload_response.get_json()
    assert react.status_code == 200
    assert '<html lang="it" class="react-shell-document">' in react.get_data(as_text=True)
    assert payload_response.status_code == 200
    assert payload["actions"]["compose"] == "/email-ordinaria/scrivi"
    assert payload["actions"]["sync"] == "/email-ordinaria/sincronizza"
    assert payload["actions"]["bulkAction"] == "/api/v1/ui/email-ordinaria/bulk-action"
    assert payload["actions"]["settings"] == "/impostazioni?tab=smtp"
    assert pec_payload["actions"]["compose"] == "/email/scrivi"
    assert pec_payload["actions"]["sync"] == "/email/sincronizza"
    assert pec_payload["actions"]["bulkAction"] == "/api/v1/ui/email/bulk-action"
    assert payload["actions"]["compose"] != pec_payload["actions"]["compose"]
    assert payload["actions"]["sync"] != pec_payload["actions"]["sync"]
    assert payload["summary"]["pst"] == 0
    assert payload["summary"]["autoLinked"] == 0
    assert payload["items"][0]["id"] == "MAIL-ORD-1"
    assert payload["items"][0]["isPst"] is False
    assert payload["items"][0]["pctStatus"] == ""
    assert pec_payload["items"][0]["id"] == "PEC-1"


def test_email_ordinaria_react_api_non_legge_fallback_globale_senza_tenant(tmp_path):
    from web.app import create_app

    cfg = {
        **_cfg_web(tmp_path),
        "MULTI_TENANT": True,
        "TENANTS_REGISTRY": str(tmp_path / "tenants.json"),
    }
    GestioneEmailRicevute(cfg["EMAIL_ORDINARIA_DB"]).aggiungi(
        EmailRicevuta(
            id="MAIL-ROOT-1",
            cartella=CartellaEmail.INBOX,
            stato=StatoEmail.NON_LETTA,
            mittente="altro-studio@example.it",
            oggetto="Messaggio che non deve essere esposto",
            data="2026-05-10T10:00:00",
        )
    )

    app = create_app(cfg)
    app.config["API_KEY"] = "react-test-key"
    with app.test_client() as client:
        response = client.get(
            "/api/v1/ui/email-ordinaria",
            headers={"X-API-Key": "react-test-key"},
        )

    payload = response.get_json()
    assert response.status_code == 409
    assert payload["codice"] == "tenant_context_required"
    assert "cross-studio" in payload["errore"]


def test_email_ordinaria_bulk_action_non_cancella_fallback_globale_senza_tenant(tmp_path):
    from web.app import create_app

    cfg = {
        **_cfg_web(tmp_path),
        "MULTI_TENANT": True,
        "TENANTS_REGISTRY": str(tmp_path / "tenants.json"),
    }
    root_mail = GestioneEmailRicevute(cfg["EMAIL_ORDINARIA_DB"])
    root_mail.aggiungi(
        EmailRicevuta(
            id="MAIL-ROOT-TRASH",
            cartella=CartellaEmail.CESTINO,
            stato=StatoEmail.CESTINO,
            mittente="altro-studio@example.it",
            oggetto="Non cancellare dal tenant sbagliato",
            data="2026-05-10T10:00:00",
        )
    )

    app = create_app(cfg)
    app.config["API_KEY"] = "react-test-key"
    with app.test_client() as client:
        response = client.post(
            "/api/v1/ui/email-ordinaria/bulk-action",
            headers={"X-API-Key": "react-test-key"},
            json={"ids": ["MAIL-ROOT-TRASH"], "action": "delete"},
        )

    payload = response.get_json()
    assert response.status_code == 409
    assert payload["codice"] == "tenant_context_required"
    assert GestioneEmailRicevute(cfg["EMAIL_ORDINARIA_DB"]).get("MAIL-ROOT-TRASH") is not None


def test_email_pec_react_api_non_legge_fallback_globale_senza_tenant(tmp_path):
    from web.app import create_app

    cfg = {
        **_cfg_web(tmp_path),
        "MULTI_TENANT": True,
        "TENANTS_REGISTRY": str(tmp_path / "tenants.json"),
    }
    GestioneEmailRicevute(cfg["EMAIL_CASELLA_DB"]).aggiungi(
        EmailRicevuta(
            id="PEC-ROOT-1",
            cartella=CartellaEmail.INBOX,
            stato=StatoEmail.NON_LETTA,
            mittente="altro-studio@pec.example.it",
            oggetto="PEC che non deve essere esposta",
            data="2026-05-10T10:00:00",
        )
    )

    app = create_app(cfg)
    app.config["API_KEY"] = "react-test-key"
    with app.test_client() as client:
        response = client.get(
            "/api/v1/ui/email",
            headers={"X-API-Key": "react-test-key"},
        )

    payload = response.get_json()
    assert response.status_code == 409
    assert payload["codice"] == "tenant_context_required"
    assert "cross-studio" in payload["errore"]


def test_email_react_bulk_action_sposta_selezione_nel_cestino(tmp_path):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    pec = sql_mailbox(cfg["EMAIL_CASELLA_DB"])
    pec.aggiungi(
        EmailRicevuta(
            id="PEC-A",
            cartella=CartellaEmail.INBOX,
            stato=StatoEmail.NON_LETTA,
            mittente="a@example.it",
            oggetto="PEC A",
            data="2026-04-08T09:00:00",
        )
    )
    pec.aggiungi(
        EmailRicevuta(
            id="PEC-B",
            cartella=CartellaEmail.INBOX,
            stato=StatoEmail.LETTA,
            mittente="b@example.it",
            oggetto="PEC B",
            data="2026-04-08T10:00:00",
        )
    )

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)
        response = client.post(
            "/api/v1/ui/email/bulk-action",
            json={"ids": ["PEC-A", "PEC-B"], "action": "trash"},
        )

    payload = response.get_json()
    pec_reload = sql_mailbox(cfg["EMAIL_CASELLA_DB"])
    assert response.status_code == 200
    assert payload["ok"] is True
    assert payload["updated"] == ["PEC-A", "PEC-B"]
    assert pec_reload.get("PEC-A").cartella == CartellaEmail.CESTINO
    assert pec_reload.get("PEC-B").cartella == CartellaEmail.CESTINO


def test_email_ordinaria_react_bulk_action_elimina_selezione_da_cestino(tmp_path):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    ordinaria = sql_mailbox(cfg["EMAIL_ORDINARIA_DB"])
    ordinaria.aggiungi(
        EmailRicevuta(
            id="ORD-TRASH-1",
            cartella=CartellaEmail.CESTINO,
            stato=StatoEmail.CESTINO,
            mittente="cliente@example.it",
            oggetto="Da eliminare 1",
            data="2026-04-08T09:00:00",
        )
    )
    ordinaria.aggiungi(
        EmailRicevuta(
            id="ORD-TRASH-2",
            cartella=CartellaEmail.CESTINO,
            stato=StatoEmail.CESTINO,
            mittente="cliente2@example.it",
            oggetto="Da eliminare 2",
            data="2026-04-08T10:00:00",
        )
    )

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)
        response = client.post(
            "/api/v1/ui/email-ordinaria/bulk-action",
            json={"ids": ["ORD-TRASH-1", "ORD-TRASH-2"], "action": "delete"},
        )

    payload = response.get_json()
    ordinaria_reload = sql_mailbox(cfg["EMAIL_ORDINARIA_DB"])
    assert response.status_code == 200
    assert payload["ok"] is True
    assert payload["updated"] == ["ORD-TRASH-1", "ORD-TRASH-2"]
    assert ordinaria_reload.get("ORD-TRASH-1") is None
    assert ordinaria_reload.get("ORD-TRASH-2") is None


def test_email_ordinaria_react_bulk_action_sposta_cestino_salva_una_volta(tmp_path, monkeypatch):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    ordinaria = sql_mailbox(cfg["EMAIL_ORDINARIA_DB"])
    ids = [f"ORD-BULK-INBOX-{idx}" for idx in range(40)]
    for email_id in ids:
        ordinaria.aggiungi(
            EmailRicevuta(
                id=email_id,
                cartella=CartellaEmail.INBOX,
                stato=StatoEmail.NON_LETTA,
                mittente="cliente@example.it",
                oggetto=f"Da cestinare {email_id}",
                data="2026-04-08T09:00:00",
            )
        )

    saves: list[str] = []
    original_save = GestioneEmailSQL._salva

    def _counted_save(self):
        saves.append(str(self.db_path))
        return original_save(self)

    monkeypatch.setattr(GestioneEmailSQL, "_salva", _counted_save)

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)
        response = client.post(
            "/api/v1/ui/email-ordinaria/bulk-action",
            json={"ids": ids, "action": "trash"},
        )

    payload = response.get_json()
    ordinaria_reload = sql_mailbox(cfg["EMAIL_ORDINARIA_DB"])
    assert response.status_code == 200
    assert payload["ok"] is True
    assert payload["updated"] == ids
    assert saves.count(cfg["EMAIL_ORDINARIA_DB"]) == 1
    assert all(ordinaria_reload.get(email_id).cartella == CartellaEmail.CESTINO for email_id in ids)


def test_email_ordinaria_react_bulk_action_elimina_selezione_salva_una_volta(tmp_path, monkeypatch):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    ordinaria = sql_mailbox(cfg["EMAIL_ORDINARIA_DB"])
    ids = [f"ORD-BULK-TRASH-{idx}" for idx in range(40)]
    for email_id in ids:
        ordinaria.aggiungi(
            EmailRicevuta(
                id=email_id,
                cartella=CartellaEmail.CESTINO,
                stato=StatoEmail.CESTINO,
                mittente="cliente@example.it",
                oggetto=f"Da eliminare {email_id}",
                data="2026-04-08T09:00:00",
            )
        )

    saves: list[str] = []
    original_save = GestioneEmailSQL._salva

    def _counted_save(self):
        saves.append(str(self.db_path))
        return original_save(self)

    monkeypatch.setattr(GestioneEmailSQL, "_salva", _counted_save)

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)
        response = client.post(
            "/api/v1/ui/email-ordinaria/bulk-action",
            json={"ids": ids, "action": "delete"},
        )

    payload = response.get_json()
    ordinaria_reload = sql_mailbox(cfg["EMAIL_ORDINARIA_DB"])
    assert response.status_code == 200
    assert payload["ok"] is True
    assert payload["updated"] == ids
    assert saves.count(cfg["EMAIL_ORDINARIA_DB"]) == 1
    assert all(ordinaria_reload.get(email_id) is None for email_id in ids)


def test_email_ordinaria_scrivi_restera_separata_da_email_pec(tmp_path, monkeypatch):
    from web.app import create_app
    from pct.messaggi import GestioneMessaggi, StatoMessaggio

    cfg = _cfg_web(tmp_path)
    GestioneConfigStudio(cfg["STUDIO_CONFIG"]).aggiorna(
        ConfigStudio(
            smtp=ConfigSMTP(
                host="smtp.gmail.com",
                port=587,
                username="studio@example.it",
                password="segreta",
                from_address="studio@example.it",
                from_name="Studio",
                use_tls=True,
            )
        )
    )
    inviati = {}

    def _fake_invia_email(self, **kwargs):
        inviati.update(kwargs)
        return SimpleNamespace(stato=StatoMessaggio.INVIATO, errore="")

    monkeypatch.setattr(GestioneMessaggi, "invia_email", _fake_invia_email)

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)
        form = client.get("/email-ordinaria/scrivi")
        invalid = client.post(
            "/email-ordinaria/scrivi",
            data={"a": "", "oggetto": ""},
            follow_redirects=False,
        )
        sent = client.post(
            "/email-ordinaria/scrivi",
            data={"a": "cliente@example.it", "oggetto": "Prova", "corpo": "Testo"},
            follow_redirects=False,
        )

    body = form.get_data(as_text=True)
    assert form.status_code == 200
    assert '<html lang="it" class="react-shell-document">' in body
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    compose_source = Path("frontend/src/components/EmailPecPage.tsx").read_text(encoding="utf-8")
    email_data_source = Path("frontend/src/emailData.ts").read_text(encoding="utf-8")
    assert "isEmailOrdinariaComposePage?<EmailComposePage mode=\"ordinaria\"/>" in app_source
    assert "const action = isOrdinary ? '/email-ordinaria/scrivi' : '/email/scrivi'" in compose_source
    assert "const backHref = isOrdinary ? '/email-ordinaria/?cartella=INBOX' : '/email/?cartella=INBOX'" in compose_source
    assert "compose: '/email-ordinaria/scrivi'" in email_data_source
    assert "sync: '/email-ordinaria/sincronizza'" in email_data_source
    assert "`${fallbackBasePath}/scrivi?oggetto=" in email_data_source
    assert "/email/scrivi?oggetto=" not in email_data_source
    assert invalid.status_code == 302
    assert "/email-ordinaria/scrivi" in invalid.headers["Location"]
    assert sent.status_code == 302
    assert "/email-ordinaria/?cartella=INVIATI" in sent.headers["Location"]
    assert inviati["destinatario"] == "cliente@example.it"


def test_email_ordinaria_sincronizza_usa_imap_smtp_dalle_impostazioni(tmp_path, monkeypatch):
    from web.app import create_app
    import pct.email_client as email_runtime

    cfg = _cfg_web(tmp_path)
    GestioneConfigStudio(cfg["STUDIO_CONFIG"]).aggiorna(
        ConfigStudio(
            smtp=ConfigSMTP(
                host="smtp.example.it",
                port=587,
                imap_host="imap.ordinaria.example.it",
                imap_port=993,
                imap_use_ssl=True,
                username="studio@example.it",
                password="segreta",
                from_address="studio@example.it",
                from_name="Studio",
                use_tls=True,
            )
        )
    )
    osservato = {}

    def _fake_sync(self, **kwargs):
        osservato.update(kwargs)
        return {"nuove": 1, "allegati_salvati": 0, "errore": ""}

    monkeypatch.setattr(email_runtime.GestioneEmailRicevute, "sincronizza_imap", _fake_sync)

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)
        response = client.post("/email-ordinaria/sincronizza")

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["messaggio"] == "Sincronizzazione email ordinaria completata."
    assert osservato["imap_host"] == "imap.ordinaria.example.it"
    assert osservato["imap_port"] == 993
    assert osservato["username"] == "studio@example.it"
    assert osservato["password"] == "segreta"
    assert osservato["use_ssl"] is True


def test_impostazioni_smtp_espone_imap_ordinario_e_pec_non_mostra_diagnostica_server(tmp_path):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)
        settings = client.get("/api/v1/ui/impostazioni?include_ai_dataset=0")

    assert settings.status_code == 200
    payload = settings.get_json()
    assert payload["ok"]
    assert {"imap_host", "imap_port"} <= payload["smtp"].keys()
    assert payload["permissions"]["can_test_connections"]
    assert "Diagnostica server (non invio reale)" not in str(payload["pec"])
    assert "L'invio PEC reale deve passare dal PC locale tramite Local Signer" not in str(payload["pec"])
    assert payload["ai"]["base_url"] == "http://127.0.0.1:11434/api/version"


def test_dashboard_ultime_pec_usa_inbox_completa_e_invalida_cache(tmp_path):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    ge = sql_mailbox(cfg["EMAIL_CASELLA_DB"])
    ge.aggiungi(
        EmailRicevuta(
            id="PEC-OLD",
            cartella=CartellaEmail.INBOX,
            stato=StatoEmail.NON_LETTA,
            mittente="protocollo@pec.cittametropolitana.rc.it",
            oggetto="Verbale precedente",
            data="2026-04-09T10:00:00",
            corpo_testo="Messaggio PEC gia presente.",
        )
    )

    app = create_app(cfg)
    app.config["API_KEY"] = "react-test-key"
    headers = {"X-API-Key": "react-test-key"}

    with app.test_client() as client:
        first = client.get("/api/v1/ui/dashboard", headers=headers)
        assert first.status_code == 200
        assert first.get_json()["pec"][0]["id"] == "PEC-OLD"

        ge.aggiungi(
            EmailRicevuta(
                id="PEC-GIUSTIZIACERT-NEW",
                cartella=CartellaEmail.INBOX,
                stato=StatoEmail.NON_LETTA,
                mittente="tribunale.palmi@civile.ptel.giustiziacert.it",
                oggetto="Notifica ai sensi del D.L. 179/2012",
                data="2026-04-30T11:42:10+02:00",
                corpo_testo="Messaggio PEC ministeriale piu recente.",
            )
        )
        second = client.get("/api/v1/ui/dashboard", headers=headers)
        #  Dalla 2.284.0 la Panoramica mostra subito l'ultimo quadro valido
        #  quando le caselle sono cambiate, e il client lo riallinea con
        #  ?stale=0: la PEC nuova arriva al secondo giro, non al primo.
        realigned = client.get("/api/v1/ui/dashboard?stale=0", headers=headers)

    stale_payload = second.get_json()
    assert second.status_code == 200
    assert second.headers["Cache-Control"] == "no-store, max-age=0"
    assert second.headers["X-IUSENTRA-Cache"] == "STALE"
    #  Il quadro in attesa deve dichiararsi tale, altrimenti la UI non puo'
    #  avvisare l'utente che sta guardando dati non aggiornati.
    assert stale_payload["cache"]["stale"] is True

    payload = realigned.get_json()
    assert realigned.status_code == 200
    assert realigned.headers["Cache-Control"] == "no-store, max-age=0"
    assert realigned.headers["X-IUSENTRA-Cache"] == "MISS"
    assert payload["cache"]["stale"] is False
    assert payload["pec"][0]["id"] == "PEC-GIUSTIZIACERT-NEW"
    assert payload["stats"]["pecUnread"] == 2
    assert payload["emails"] == []


def test_email_dettaglio_visualizza_e_scarica_allegato_salvato(tmp_path, monkeypatch):
    from web.app import create_app
    import web.blueprints.email_client as pec_blueprint

    cfg = _cfg_web(tmp_path)
    ge = sql_mailbox(cfg["EMAIL_CASELLA_DB"])
    em = EmailRicevuta(
        id="MAIL-ATT-1",
        cartella="INBOX",
        stato=StatoEmail.LETTA,
        mittente="cancelleria@giustiziapec.it",
        oggetto="PEC con allegato RG 1025/2024",
        data="2026-04-09T10:00:00",
        corpo_testo="Contiene una ricevuta allegata.",
        allegati=[{
            "nome": "ricevuta.pdf",
            "mime": "application/octet-stream",
            "size": 18,
            "percorso_rel": "MAIL-ATT-1/ricevuta.pdf",
            "nome_file": "ricevuta.pdf",
        }],
    )
    ge.aggiungi(em)
    allegato_dir = Path(cfg["EMAIL_CASELLA_DB"]).parent / "allegati" / "MAIL-ATT-1"
    allegato_dir.mkdir(parents=True, exist_ok=True)
    contenuto = b"%PDF-1.4 allegato\n"
    (allegato_dir / "ricevuta.pdf").write_bytes(contenuto)

    app = create_app(cfg)
    monkeypatch.setattr(pec_blueprint, "pdf_page_count", lambda data: 2)
    monkeypatch.setattr(
        pec_blueprint,
        "render_pdf_page_png",
        lambda data, page_number: f"PNG-PEC-{page_number}".encode(),
    )
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        dettaglio = client.get("/email/messaggio/MAIL-ATT-1", follow_redirects=True)
        body = dettaglio.get_data(as_text=True)
        assert '<html lang="it" class="react-shell-document">' in body
        assert 'id="root"' in body

        dettaglio_json = client.get("/api/v1/ui/email/messaggio/MAIL-ATT-1")
        assert dettaglio_json.status_code == 200
        payload = dettaglio_json.get_json()
        assert payload["item"]["subject"] == "PEC con allegato RG 1025/2024"
        assert payload["bodyText"] == "Contiene una ricevuta allegata."
        assert payload["bodyCompleteness"] == "testo_disponibile"
        assert "MIME originale" in payload["bodyCompletenessLabel"]
        assert payload["attachments"][0]["viewHref"] == "/email/messaggio/MAIL-ATT-1/allegato/0"
        assert payload["attachments"][0]["previewHref"] == "/email/messaggio/MAIL-ATT-1/allegato/0"
        assert payload["attachments"][0]["downloadHref"] == "/email/messaggio/MAIL-ATT-1/allegato/0?download=1"

        inline = client.get("/email/messaggio/MAIL-ATT-1/allegato/0")
        assert inline.status_code == 200
        assert inline.data == contenuto
        assert inline.headers.get("Content-Type", "").lower().startswith("application/pdf")

        viewer = client.get("/email/messaggio/MAIL-ATT-1/allegato/0?viewer=mobile")
        viewer_html = viewer.get_data(as_text=True)
        assert viewer.status_code == 200
        assert viewer.headers.get("Content-Type", "").startswith("text/html")
        assert "ricevuta.pdf" in viewer_html
        assert "viewer=mobile&amp;page=1" in viewer_html
        assert "/email/messaggio/MAIL-ATT-1/allegato/0?download=1" in viewer_html

        page = client.get("/email/messaggio/MAIL-ATT-1/allegato/0?viewer=mobile&page=1")
        assert page.status_code == 200
        assert page.headers.get("Content-Type", "").startswith("image/png")
        assert page.data == b"PNG-PEC-1"

        download = client.get("/email/messaggio/MAIL-ATT-1/allegato/0?download=1")
        assert download.status_code == 200
        assert "attachment" in download.headers.get("Content-Disposition", "").lower()


def test_email_pec_visualizza_pdf_interno_da_allegato_pdf_p7m(tmp_path):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    ge = sql_mailbox(cfg["EMAIL_CASELLA_DB"])
    p7m_bytes = _signed_pdf_p7m()
    em = EmailRicevuta(
        id="MAIL-P7M-PEC",
        cartella="INBOX",
        stato=StatoEmail.LETTA,
        mittente="cancelleria@giustiziapec.it",
        oggetto="PEC con PDF firmato",
        data="2026-06-16T10:00:00",
        corpo_testo="Contiene un allegato firmato.",
        allegati=[{
            "nome": "ricorso.pdf.p7m",
            "mime": "application/pkcs7-mime",
            "size": len(p7m_bytes),
            "percorso_rel": "MAIL-P7M-PEC/ricorso.pdf.p7m",
            "nome_file": "ricorso.pdf.p7m",
        }],
    )
    ge.aggiungi(em)
    allegato_dir = Path(cfg["EMAIL_CASELLA_DB"]).parent / "allegati" / "MAIL-P7M-PEC"
    allegato_dir.mkdir(parents=True, exist_ok=True)
    (allegato_dir / "ricorso.pdf.p7m").write_bytes(p7m_bytes)

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        inline = client.get("/email/messaggio/MAIL-P7M-PEC/allegato/0")
        assert inline.status_code == 200
        assert inline.mimetype == "application/pdf"
        assert inline.data.startswith(b"%PDF-")
        assert "ricorso.pdf" in inline.headers.get("Content-Disposition", "")

        download = client.get("/email/messaggio/MAIL-P7M-PEC/allegato/0?download=1")
        assert download.status_code == 200
        assert download.data == p7m_bytes
        assert "attachment" in download.headers.get("Content-Disposition", "").lower()
        assert "ricorso.pdf.p7m" in download.headers.get("Content-Disposition", "")


def test_email_pec_visualizza_pdf_interno_da_zip_e_conserva_originale(tmp_path, monkeypatch):
    from web.app import create_app
    import web.blueprints.api_v1_react as react_api_module

    cfg = _cfg_web(tmp_path)
    archive_buffer = BytesIO()
    with zipfile.ZipFile(archive_buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("documenti/istruzioni.txt", "Consultare il decreto allegato.")
        archive.writestr("documenti/Decreto fissazione udienza.pdf", b"%PDF-1.4 decreto udienza\n")
    zip_bytes = archive_buffer.getvalue()

    ge = sql_mailbox(cfg["EMAIL_CASELLA_DB"])
    em = EmailRicevuta(
        id="MAIL-ZIP-PEC",
        message_id="msg-zip-pec",
        cartella="INBOX",
        stato=StatoEmail.LETTA,
        mittente="cancelleria@giustiziapec.it",
        oggetto="PEC con decreto in archivio ZIP",
        data="2026-07-17T10:00:00+02:00",
        allegati=[{
            "nome": "21866865s.pdf.zip",
            "mime": "application/zip",
            "size": len(zip_bytes),
            "percorso_rel": "MAIL-ZIP-PEC/21866865s.pdf.zip",
            "nome_file": "21866865s.pdf.zip",
        }],
    )
    ge.aggiungi(em)
    allegato_dir = Path(cfg["EMAIL_CASELLA_DB"]).parent / "allegati" / "MAIL-ZIP-PEC"
    allegato_dir.mkdir(parents=True, exist_ok=True)
    (allegato_dir / "21866865s.pdf.zip").write_bytes(zip_bytes)

    app = create_app(cfg)
    monkeypatch.setattr(react_api_module, "pdf_page_count", lambda data: 2)
    monkeypatch.setattr(react_api_module, "render_pdf_page_png", lambda data, page_number: b"\x89PNG\r\n\x1a\npagina")
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        inline = client.get("/email/messaggio/MAIL-ZIP-PEC/allegato/0")
        assert inline.status_code == 200
        assert inline.mimetype == "application/pdf"
        assert inline.data == b"%PDF-1.4 decreto udienza\n"
        assert "Decreto fissazione udienza.pdf" in inline.headers.get("Content-Disposition", "")

        source = client.get(
            "/api/v1/ui/email/source/msg-zip-pec",
            query_string={"name": "21866865s.pdf.zip"},
        )
        assert source.status_code == 200
        assert source.mimetype == "application/pdf"
        assert source.data == b"%PDF-1.4 decreto udienza\n"

        viewer = client.get(
            "/api/v1/ui/email/source/msg-zip-pec",
            query_string={"name": "21866865s.pdf.zip", "viewer": "mobile"},
        )
        assert viewer.status_code == 200
        assert viewer.mimetype == "text/html"
        viewer_html = viewer.get_data(as_text=True)
        assert "Decreto fissazione udienza.pdf" in viewer_html
        assert "viewer=mobile&amp;page=1" in viewer_html
        assert "Scarica" in viewer_html

        page = client.get(
            "/api/v1/ui/email/source/msg-zip-pec",
            query_string={"name": "21866865s.pdf.zip", "viewer": "mobile", "page": "1"},
        )
        assert page.status_code == 200
        assert page.mimetype == "image/png"
        assert page.data.startswith(b"\x89PNG")

        download = client.get(
            "/api/v1/ui/email/source/msg-zip-pec",
            query_string={"name": "21866865s.pdf.zip", "download": "1"},
        )
        assert download.status_code == 200
        assert download.data == zip_bytes
        assert "attachment" in download.headers.get("Content-Disposition", "").lower()
        assert "21866865s.pdf.zip" in download.headers.get("Content-Disposition", "")


def test_email_pec_visualizza_zip_dal_presidio_audit_anche_se_non_e_in_casella(tmp_path, monkeypatch):
    from pct.pec_pipeline import PecAuditRepository
    from web.app import create_app
    import web.blueprints.api_v1_react as react_api_module

    cfg = _cfg_web(tmp_path)
    archive_buffer = BytesIO()
    with zipfile.ZipFile(archive_buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("allegati/istruzioni udienza.pdf", b"%PDF-1.4 collegamento audiovisivo\n")
    zip_bytes = archive_buffer.getvalue()

    message = EmailMessage()
    message["From"] = "tribunale.palmi@example.test"
    message["To"] = "studio@example.test"
    message["Date"] = "Fri, 17 Jul 2026 10:00:00 +0200"
    message["Message-ID"] = "<monea-21866865@example.test>"
    message["Subject"] = "Comunicazione RG 1394/2026"
    message.set_content("Udienza con istruzioni contenute nell'allegato.")
    message.add_attachment(zip_bytes, maintype="application", subtype="zip", filename="21866865s.pdf.zip")

    repository = PecAuditRepository(Path(cfg["EMAIL_CASELLA_DB"]).parent / "pec_audit.sqlite", tenant_id="default")
    ingested = repository.ingest_mime(message.as_bytes(), account_email="studio@example.test", enqueue=False)

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        source = client.get(
            f"/api/v1/ui/email/source/{ingested['id']}",
            query_string={"name": "21866865s.pdf.zip"},
        )
        assert source.status_code == 200
        assert source.mimetype == "application/pdf"
        assert source.data == b"%PDF-1.4 collegamento audiovisivo\n"

        download = client.get(
            f"/api/v1/ui/email/source/{ingested['id']}",
            query_string={"name": "21866865s.pdf.zip", "download": "1"},
        )
        assert download.status_code == 200
        assert download.data == zip_bytes
        assert "attachment" in download.headers.get("Content-Disposition", "").lower()

        def _blob_non_deve_essere_riletto(_message_id: str):
            raise AssertionError("Il cache hit non deve rileggere il BLOB MIME PEC.")

        monkeypatch.setattr(react_api_module, "_read_pec_source_message_blob", _blob_non_deve_essere_riletto)
        cached = client.get(
            f"/api/v1/ui/email/source/{ingested['id']}",
            query_string={"name": "21866865s.pdf.zip"},
        )
        assert cached.status_code == 200
        assert cached.data == b"%PDF-1.4 collegamento audiovisivo\n"
        assert cached.headers["X-IUSENTRA-Source-Preview-Cache"] == "hit"

        monkeypatch.setattr(react_api_module, "render_pdf_page_png", lambda data, page_number: b"\x89PNG\r\n\x1a\ncache")
        cached_page = client.get(
            f"/api/v1/ui/email/source/{ingested['id']}",
            query_string={"name": "21866865s.pdf.zip", "viewer": "mobile", "page": "1"},
        )
        assert cached_page.status_code == 200
        assert cached_page.mimetype == "image/png"
        assert cached_page.headers["X-IUSENTRA-Source-Preview-Cache"] == "hit"


def test_cache_anteprime_fonti_pec_resta_limitata(tmp_path, monkeypatch):
    import web.blueprints.api_v1_react as react_api_module

    cache_dir = tmp_path / "preview-cache"
    cache_dir.mkdir()
    monkeypatch.setattr(react_api_module, "_email_source_preview_cache_dir", lambda: cache_dir)
    monkeypatch.setattr(react_api_module, "_EMAIL_SOURCE_PREVIEW_CACHE_MAX_ENTRIES", 2)
    monkeypatch.setattr(react_api_module, "_EMAIL_SOURCE_PREVIEW_CACHE_MAX_BYTES", 1024)
    monkeypatch.setattr(react_api_module, "_EMAIL_SOURCE_PREVIEW_CACHE_CLEANUP_INTERVAL_SECONDS", 0)
    react_api_module._EMAIL_SOURCE_PREVIEW_CACHE_LAST_CLEANUP.clear()

    for index in range(4):
        react_api_module._write_email_source_preview_cache(
            f"cache-{index}",
            data=(f"preview-{index}".encode("utf-8")),
            mimetype="application/pdf",
            download_name=f"documento-{index}.pdf",
            original_name=f"fonte-{index}.pdf.zip",
        )

    assert len(list(cache_dir.glob("*.bin"))) <= 2
    assert len(list(cache_dir.glob("*.json"))) <= 2
    assert not list(cache_dir.glob(".*.tmp"))
    assert sum(path.stat().st_size for path in cache_dir.iterdir()) <= 1024

    monkeypatch.setattr(react_api_module, "_EMAIL_SOURCE_PREVIEW_CACHE_MAX_ENTRY_BYTES", 8)
    react_api_module._write_email_source_preview_cache(
        "troppo-grande",
        data=b"123456789",
        mimetype="application/pdf",
        download_name="documento.pdf",
        original_name="documento.pdf.zip",
    )
    assert not (cache_dir / "troppo-grande.bin").exists()
    assert not (cache_dir / "troppo-grande.json").exists()

    (cache_dir / "esterna.bin").write_bytes(b"123456789")
    (cache_dir / "esterna.json").write_text(
        json.dumps(
            {
                "mimetype": "application/pdf",
                "download_name": "documento.pdf",
                "original_name": "documento.pdf.zip",
            }
        ),
        encoding="utf-8",
    )
    assert react_api_module._read_email_source_preview_cache("esterna") is None
    assert not (cache_dir / "esterna.bin").exists()
    assert not (cache_dir / "esterna.json").exists()


def test_email_ordinaria_visualizza_pdf_interno_da_allegato_pdf_p7m(tmp_path):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    ge = sql_mailbox(cfg["EMAIL_ORDINARIA_DB"])
    p7m_bytes = _signed_pdf_p7m()
    em = EmailRicevuta(
        id="MAIL-P7M-ORD",
        cartella="INBOX",
        stato=StatoEmail.LETTA,
        mittente="cliente@example.com",
        oggetto="Email con PDF firmato",
        data="2026-06-16T10:20:00",
        corpo_testo="Contiene un documento firmato.",
        allegati=[{
            "nome": "contratto.pdf.p7m",
            "mime": "application/pkcs7-mime",
            "size": len(p7m_bytes),
            "percorso_rel": "MAIL-P7M-ORD/contratto.pdf.p7m",
            "nome_file": "contratto.pdf.p7m",
        }],
    )
    ge.aggiungi(em)
    allegato_dir = Path(cfg["EMAIL_ORDINARIA_DB"]).parent / "allegati" / "MAIL-P7M-ORD"
    allegato_dir.mkdir(parents=True, exist_ok=True)
    (allegato_dir / "contratto.pdf.p7m").write_bytes(p7m_bytes)

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        inline = client.get("/email-ordinaria/messaggio/MAIL-P7M-ORD/allegato/0")
        assert inline.status_code == 200
        assert inline.mimetype == "application/pdf"
        assert inline.data.startswith(b"%PDF-")
        assert "contratto.pdf" in inline.headers.get("Content-Disposition", "")

        download = client.get("/email-ordinaria/messaggio/MAIL-P7M-ORD/allegato/0?download=1")
        assert download.status_code == 200
        assert download.data == p7m_bytes
        assert "attachment" in download.headers.get("Content-Disposition", "").lower()
        assert "contratto.pdf.p7m" in download.headers.get("Content-Disposition", "")


def test_email_pec_visualizza_xml_eml_txt_e_xml_p7m_senza_perdere_originale(tmp_path):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    message_id = "MAIL-FORMATI-PEC"
    samples = _textual_attachment_samples()
    ge = sql_mailbox(cfg["EMAIL_CASELLA_DB"])
    ge.aggiungi(
        EmailRicevuta(
            id=message_id,
            cartella="INBOX",
            stato=StatoEmail.LETTA,
            mittente="cancelleria@giustiziapec.it",
            oggetto="PEC con formati leggibili",
            data="2026-06-16T11:00:00",
            corpo_testo="Contiene formati tecnici da visualizzare.",
            allegati=[
                {
                    "nome": name,
                    "mime": mime,
                    "size": len(data),
                    "percorso_rel": f"{message_id}/{name}",
                    "nome_file": name,
                }
                for name, mime, data, _markers in samples
            ],
        )
    )
    allegato_dir = Path(cfg["EMAIL_CASELLA_DB"]).parent / "allegati" / message_id
    allegato_dir.mkdir(parents=True, exist_ok=True)
    for name, _mime, data, _markers in samples:
        (allegato_dir / name).write_bytes(data)

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        for index, (name, _mime, original, markers) in enumerate(samples):
            inline = client.get(f"/email/messaggio/{message_id}/allegato/{index}")
            assert inline.status_code == 200
            assert inline.mimetype == "text/html"
            html = inline.get_data(as_text=True)
            assert name.removesuffix(".p7m") in html
            for marker in markers:
                assert marker in html

            download = client.get(f"/email/messaggio/{message_id}/allegato/{index}?download=1")
            assert download.status_code == 200
            assert download.data == original
            assert "attachment" in download.headers.get("Content-Disposition", "").lower()
            assert name in download.headers.get("Content-Disposition", "")


def test_email_ordinaria_visualizza_xml_eml_txt_e_xml_p7m_senza_perdere_originale(tmp_path):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    message_id = "MAIL-FORMATI-ORD"
    samples = _textual_attachment_samples()
    ge = sql_mailbox(cfg["EMAIL_ORDINARIA_DB"])
    ge.aggiungi(
        EmailRicevuta(
            id=message_id,
            cartella="INBOX",
            stato=StatoEmail.LETTA,
            mittente="cliente@example.com",
            oggetto="Email con formati leggibili",
            data="2026-06-16T11:20:00",
            corpo_testo="Contiene allegati tecnici da leggere.",
            allegati=[
                {
                    "nome": name,
                    "mime": mime,
                    "size": len(data),
                    "percorso_rel": f"{message_id}/{name}",
                    "nome_file": name,
                }
                for name, mime, data, _markers in samples
            ],
        )
    )
    allegato_dir = Path(cfg["EMAIL_ORDINARIA_DB"]).parent / "allegati" / message_id
    allegato_dir.mkdir(parents=True, exist_ok=True)
    for name, _mime, data, _markers in samples:
        (allegato_dir / name).write_bytes(data)

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        for index, (name, _mime, original, markers) in enumerate(samples):
            inline = client.get(f"/email-ordinaria/messaggio/{message_id}/allegato/{index}")
            assert inline.status_code == 200
            assert inline.mimetype == "text/html"
            html = inline.get_data(as_text=True)
            assert name.removesuffix(".p7m") in html
            for marker in markers:
                assert marker in html

            download = client.get(f"/email-ordinaria/messaggio/{message_id}/allegato/{index}?download=1")
            assert download.status_code == 200
            assert download.data == original
            assert "attachment" in download.headers.get("Content-Disposition", "").lower()
            assert name in download.headers.get("Content-Disposition", "")


def test_email_dettaglio_scarica_allegato_da_archivio_zip(tmp_path, monkeypatch):
    from web.app import create_app

    monkeypatch.setenv("IUSENTRA_EMAIL_ATTACHMENT_STORAGE", "archive")
    cfg = _cfg_web(tmp_path)
    ge = sql_mailbox(cfg["EMAIL_CASELLA_DB"])
    contenuto = b"%PDF-1.4 allegato compresso\n"
    meta = ge._salva_allegato("MAIL-ATT-ZIP", "ricevuta.pdf", contenuto)
    assert "archivio_rel" in meta
    assert "percorso_rel" not in meta
    em = EmailRicevuta(
        id="MAIL-ATT-ZIP",
        cartella="INBOX",
        stato=StatoEmail.LETTA,
        mittente="cancelleria@giustiziapec.it",
        oggetto="PEC con allegato compresso",
        data="2026-05-16T20:00:00",
        corpo_testo="Contiene allegato archiviato.",
        allegati=[{"nome": "ricevuta.pdf", "mime": "application/octet-stream", **meta}],
    )
    ge.aggiungi(em)
    assert ge.percorso_allegato(em, 0) is None
    assert ge.allegato_disponibile(em, 0) is True
    assert ge.leggi_allegato(em, 0) == contenuto

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        dettaglio_json = client.get("/api/v1/ui/email/messaggio/MAIL-ATT-ZIP")
        assert dettaglio_json.status_code == 200
        payload = dettaglio_json.get_json()
        assert payload["attachments"][0]["available"] is True
        assert payload["attachments"][0]["viewHref"] == "/email/messaggio/MAIL-ATT-ZIP/allegato/0"

        inline = client.get("/email/messaggio/MAIL-ATT-ZIP/allegato/0")
        assert inline.status_code == 200
        assert inline.data == contenuto
        assert inline.headers.get("Content-Type", "").lower().startswith("application/pdf")


def test_email_dettaglio_recupera_allegati_da_eml_originale(tmp_path):
    from pct.email_attachments import content_sha256
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    ge = sql_mailbox(cfg["EMAIL_CASELLA_DB"])

    inner = EmailMessage()
    inner["From"] = "tribunale.palmi@civile.ptel.giustiziacert.it"
    inner["To"] = "studio@example.pec.it"
    inner["Subject"] = "Comunicazione originale RG 98/2026"
    broken_notice = "L'esito è positivo ai sensi dell’art. 16.".encode("utf-8").decode("latin-1")
    inner.set_content(f"Comunicazione di cancelleria con esito telematico. {broken_notice}")
    # multipart/alternative rappresenta lo stesso messaggio: la variante
    # HTML preferita contiene anche l'esito, senza concatenare copie diverse.
    inner.add_alternative(
        "<p>Comunicazione di cancelleria con esito telematico. "
        "L'esito &egrave; positivo ai sensi dell’art. 16.</p>"
        "<p>La comunicazione &egrave; inclusa negli allegati.</p>",
        subtype="html",
    )

    xml_bytes = b"<EsitoAtto><Stato>ACCETTATO</Stato></EsitoAtto>"
    outer = EmailMessage()
    outer["From"] = "posta-certificata@legalmail.it"
    outer["To"] = "studio@example.pec.it"
    outer["Subject"] = "POSTA CERTIFICATA: ACCETTAZIONE DEPOSITO TELEMATICO RG: 98/2026"
    outer.set_content("Messaggio di posta certificata con allegati originali.")
    outer.make_mixed()
    original_part = EmailMessage()
    original_part.set_type("message/rfc822")
    original_part.set_param("name", "postacert.eml")
    original_part.set_payload([inner])
    outer.attach(original_part)
    outer.add_attachment(xml_bytes, maintype="application", subtype="xml", filename="EsitoAtto.xml")
    raw_eml = outer.as_bytes()

    eml_info = ge._salva_eml_originale("MAIL-ATT-EML", raw_eml)
    em = EmailRicevuta(
        id="MAIL-ATT-EML",
        cartella="INBOX",
        stato=StatoEmail.LETTA,
        mittente="posta-certificata@legalmail.it",
        oggetto="POSTA CERTIFICATA: ACCETTAZIONE DEPOSITO TELEMATICO RG: 98/2026",
        data="2026-06-01T12:24:11+02:00",
        corpo_testo="Messaggio PEC con allegati conservati solo nel MIME originale.",
        allegati=[
            {"nome": "postacert.eml", "mime": "message/rfc822", "size": 0},
            {"nome": "EsitoAtto.xml", "mime": "application/xml", "size": len(xml_bytes), "sha256": content_sha256(xml_bytes)},
        ],
        eml_file=eml_info["eml_file"],
        eml_sha256=eml_info["eml_sha256"],
    )
    ge.aggiungi(em)

    assert ge.percorso_allegato(em, 0) is None
    assert ge.allegato_disponibile(em, 0) is True
    assert ge.allegato_disponibile(em, 1) is True
    assert b"Comunicazione originale RG 98/2026" in (ge.leggi_allegato(em, 0) or b"")
    assert ge.leggi_allegato(em, 1) == xml_bytes

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        dettaglio_json = client.get("/api/v1/ui/email/messaggio/MAIL-ATT-EML")
        assert dettaglio_json.status_code == 200
        payload = dettaglio_json.get_json()
        assert [item["available"] for item in payload["attachments"]] == [True, True]
        assert payload["attachments"][0]["viewHref"] == "/email/messaggio/MAIL-ATT-EML/allegato/0"
        assert payload["attachments"][1]["downloadHref"] == "/email/messaggio/MAIL-ATT-EML/allegato/1?download=1"
        assert payload["bodyCompleteness"] == "originale_acquisito"
        assert "EML originale acquisito" in payload["bodyCompletenessLabel"]
        assert "Email ricevuta originale" in payload["bodyText"]
        assert "POSTA CERTIFICATA: ACCETTAZIONE DEPOSITO TELEMATICO RG: 98/2026" in payload["bodyText"]
        assert "Messaggio allegato: postacert.eml" in payload["bodyText"]
        assert "Comunicazione originale RG 98/2026" in payload["bodyText"]
        assert "L'esito è positivo ai sensi dell’art. 16." in payload["bodyText"]
        assert "La comunicazione è inclusa negli allegati." in payload["bodyText"]
        assert "&egrave;" not in payload["bodyText"]
        assert "Allegato testuale: EsitoAtto.xml" in payload["bodyText"]
        assert "<EsitoAtto><Stato>ACCETTATO</Stato></EsitoAtto>" in payload["bodyText"]

        postacert = client.get("/email/messaggio/MAIL-ATT-EML/allegato/0")
        assert postacert.status_code == 200
        assert b"Comunicazione originale RG 98/2026" in postacert.data

        esito = client.get("/email/messaggio/MAIL-ATT-EML/allegato/1")
        assert esito.status_code == 200
        assert esito.mimetype == "text/html"
        assert "EsitoAtto" in esito.get_data(as_text=True)
        esito_download = client.get("/email/messaggio/MAIL-ATT-EML/allegato/1?download=1")
        assert esito_download.status_code == 200
        assert esito_download.data == xml_bytes


def test_email_dettaglio_pec_non_duplica_busta_e_postacert(tmp_path):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    ge = sql_mailbox(cfg["EMAIL_CASELLA_DB"])

    inner = EmailMessage()
    inner["From"] = "mtspa@pec.notificatributi.it"
    inner["To"] = "studio@example.pec.it"
    inner["Subject"] = "DOCUMENTO CONTABILE RIFIUTI SOLIDI URBANI N. 67012"
    inner.set_content("Avviso Tari Rende da leggere una volta.")

    pec_plain = (
        "MESSAGGIO DI POSTA CERTIFICATA\n\n"
        "Il giorno 06/07/2026 alle ore 17:37:22 (+0200) il messaggio "
        '"DOCUMENTO CONTABILE RIFIUTI SOLIDI URBANI N. 67012" è stato inviato.\n\n'
        "CERTIFIED EMAIL MESSAGE\n\n"
        "On 06/07/2026 at 17:37:22 (+0200) the message was sent."
    )
    pec_html = (
        "<p>MESSAGGIO DI POSTA CERTIFICATA</p>"
        "<p>Il giorno 06/07/2026 alle ore 17:37:22 (+0200) il messaggio "
        "&quot;DOCUMENTO CONTABILE RIFIUTI SOLIDI URBANI N. 67012&quot; è stato inviato.</p>"
        "<p>CERTIFIED EMAIL MESSAGE</p>"
        "<p>On 06/07/2026 at 17:37:22 (+0200) the message was sent.</p>"
    )

    outer = EmailMessage()
    outer["From"] = "posta-certificata@sicurezzapostale.it"
    outer["To"] = "studio@example.pec.it"
    outer["Subject"] = "POSTA CERTIFICATA: DOCUMENTO CONTABILE RIFIUTI SOLIDI URBANI N. 67012"
    outer.set_content(pec_plain)
    outer.add_alternative(pec_html, subtype="html")
    outer.make_mixed()
    original_part = EmailMessage()
    original_part.set_type("message/rfc822")
    original_part.set_param("name", "postacert.eml")
    original_part.set_payload([inner])
    outer.attach(original_part)

    raw_eml = outer.as_bytes()
    eml_info = ge._salva_eml_originale("MAIL-PEC-DUP", raw_eml)
    em = EmailRicevuta(
        id="MAIL-PEC-DUP",
        cartella="INBOX",
        stato=StatoEmail.LETTA,
        mittente="posta-certificata@sicurezzapostale.it",
        oggetto="POSTA CERTIFICATA: DOCUMENTO CONTABILE RIFIUTI SOLIDI URBANI N. 67012",
        data="2026-07-06T17:37:22+02:00",
        corpo_testo="Messaggio PEC da MIME originale.",
        allegati=[{"nome": "postacert.eml", "mime": "message/rfc822", "size": 0}],
        eml_file=eml_info["eml_file"],
        eml_sha256=eml_info["eml_sha256"],
    )
    ge.aggiungi(em)

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)
        dettaglio_json = client.get("/api/v1/ui/email/messaggio/MAIL-PEC-DUP")

    assert dettaglio_json.status_code == 200
    payload = dettaglio_json.get_json()
    body = payload["bodyText"]
    assert payload["bodyCompleteness"] == "originale_acquisito"
    assert "Email ricevuta originale" in body
    assert "Messaggio allegato: postacert.eml" in body
    assert body.count("MESSAGGIO DI POSTA CERTIFICATA") == 1
    assert body.count("CERTIFIED EMAIL MESSAGE") == 1
    assert body.count("Avviso Tari Rende da leggere una volta.") == 1


def test_email_dettaglio_non_propone_link_per_allegato_non_recuperato(tmp_path):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    ge = sql_mailbox(cfg["EMAIL_CASELLA_DB"])
    em = EmailRicevuta(
        id="MAIL-ATT-MISSING-0",
        cartella="INBOX",
        stato=StatoEmail.LETTA,
        mittente="cancelleria@giustiziapec.it",
        oggetto="PEC con allegato EML da recuperare",
        data="2026-05-12T12:29:34+02:00",
        corpo_testo="Messaggio PEC con un allegato storico non ancora salvato.",
        allegati=[
            {"nome": "postacert.eml", "mime": "message/rfc822", "size": 0},
            {
                "nome": "EsitoAtto.xml",
                "mime": "application/octet-stream",
                "size": 24,
                "percorso_rel": "MAIL-ATT-MISSING-0/EsitoAtto.xml",
                "nome_file": "EsitoAtto.xml",
            },
        ],
    )
    ge.aggiungi(em)
    allegato_dir = Path(cfg["EMAIL_CASELLA_DB"]).parent / "allegati" / "MAIL-ATT-MISSING-0"
    allegato_dir.mkdir(parents=True, exist_ok=True)
    contenuto = b"<EsitoAtto>ok</EsitoAtto>"
    (allegato_dir / "EsitoAtto.xml").write_bytes(contenuto)

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        dettaglio_json = client.get("/api/v1/ui/email/messaggio/MAIL-ATT-MISSING-0")
        assert dettaglio_json.status_code == 200
        payload = dettaglio_json.get_json()
        assert payload["attachments"][0]["name"] == "postacert.eml"
        assert payload["attachments"][0]["available"] is False
        assert payload["attachments"][0]["viewHref"] == ""
        assert payload["attachments"][0]["downloadHref"] == ""
        assert "sincronizzazione" in payload["attachments"][0]["statusLabel"].lower()
        assert payload["attachments"][1]["available"] is True
        assert payload["attachments"][1]["viewHref"] == "/email/messaggio/MAIL-ATT-MISSING-0/allegato/1"

        missing = client.get("/email/messaggio/MAIL-ATT-MISSING-0/allegato/0")
        assert missing.status_code == 409
        assert "Sincronizza PEC" in missing.get_data(as_text=True)

        inline = client.get("/email/messaggio/MAIL-ATT-MISSING-0/allegato/1")
        assert inline.status_code == 200
        assert inline.mimetype == "text/html"
        assert "EsitoAtto" in inline.get_data(as_text=True)
        download = client.get("/email/messaggio/MAIL-ATT-MISSING-0/allegato/1?download=1")
        assert download.status_code == 200
        assert download.data == contenuto


def test_email_ordinaria_dettaglio_usa_repository_smtp_e_allegati_ordinari(tmp_path, monkeypatch):
    from web.app import create_app
    import web.blueprints.email_ordinaria as ordinary_blueprint

    cfg = _cfg_web(tmp_path)
    ge = sql_mailbox(cfg["EMAIL_ORDINARIA_DB"])
    em = EmailRicevuta(
        id="MAIL-ORD-ATT-1",
        cartella="INBOX",
        stato=StatoEmail.NON_LETTA,
        mittente="cliente@example.it",
        oggetto="Email ordinaria con allegato",
        data="2026-04-10T09:30:00",
        corpo_testo="Messaggio ordinario con documento.",
        allegati=[{
            "nome": "documento.pdf",
            "mime": "application/octet-stream",
            "size": 18,
            "percorso_rel": "MAIL-ORD-ATT-1/documento.pdf",
            "nome_file": "documento.pdf",
        }],
    )
    ge.aggiungi(em)
    allegato_dir = Path(cfg["EMAIL_ORDINARIA_DB"]).parent / "allegati" / "MAIL-ORD-ATT-1"
    allegato_dir.mkdir(parents=True, exist_ok=True)
    contenuto = b"%PDF-1.4 ordinaria\n"
    (allegato_dir / "documento.pdf").write_bytes(contenuto)

    app = create_app(cfg)
    monkeypatch.setattr(ordinary_blueprint, "pdf_page_count", lambda data: 1)
    monkeypatch.setattr(
        ordinary_blueprint,
        "render_pdf_page_png",
        lambda data, page_number: f"PNG-ORD-{page_number}".encode(),
    )
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        dettaglio = client.get("/email-ordinaria/messaggio/MAIL-ORD-ATT-1", follow_redirects=True)
        body = dettaglio.get_data(as_text=True)
        assert dettaglio.status_code == 200
        assert '<html lang="it" class="react-shell-document">' in body
        assert 'id="root"' in body

        dettaglio_json = client.get("/api/v1/ui/email-ordinaria/messaggio/MAIL-ORD-ATT-1")
        assert dettaglio_json.status_code == 200
        payload = dettaglio_json.get_json()
        assert payload["item"]["subject"] == "Email ordinaria con allegato"
        assert payload["bodyText"] == "Messaggio ordinario con documento."
        assert payload["attachments"][0]["viewHref"] == "/email-ordinaria/messaggio/MAIL-ORD-ATT-1/allegato/0"
        assert payload["attachments"][0]["previewHref"] == "/email-ordinaria/messaggio/MAIL-ORD-ATT-1/allegato/0"
        assert payload["attachments"][0]["viewHref"] != "/email/messaggio/MAIL-ORD-ATT-1/allegato/0"

        inline = client.get("/email-ordinaria/messaggio/MAIL-ORD-ATT-1/allegato/0")
        assert inline.status_code == 200
        assert inline.data == contenuto
        assert inline.headers.get("Content-Type", "").lower().startswith("application/pdf")

        viewer = client.get("/email-ordinaria/messaggio/MAIL-ORD-ATT-1/allegato/0?viewer=mobile")
        viewer_html = viewer.get_data(as_text=True)
        assert viewer.status_code == 200
        assert viewer.headers.get("Content-Type", "").startswith("text/html")
        assert "documento.pdf" in viewer_html
        assert "viewer=mobile&amp;page=1" in viewer_html
        assert "/email-ordinaria/messaggio/MAIL-ORD-ATT-1/allegato/0?download=1" in viewer_html

        page = client.get(
            "/email-ordinaria/messaggio/MAIL-ORD-ATT-1/allegato/0?viewer=mobile&page=1"
        )
        assert page.status_code == 200
        assert page.headers.get("Content-Type", "").startswith("image/png")
        assert page.data == b"PNG-ORD-1"


def test_parse_message_salva_allegato_message_rfc822(tmp_path):
    inner = EmailMessage()
    inner["Subject"] = "Messaggio originale"
    inner["From"] = "tribunale@example.test"
    inner["To"] = "studio@example.pec.it"
    inner.set_content("Corpo del messaggio originale.")

    outer = EmailMessage()
    outer["Subject"] = "POSTA CERTIFICATA: ESITO CONTROLLI"
    outer["From"] = "posta-certificata@example.test"
    outer["To"] = "studio@example.pec.it"
    outer["Date"] = "Tue, 12 May 2026 12:29:34 +0200"
    outer.set_content("Messaggio di posta certificata.")
    outer.make_mixed()

    part = EmailMessage()
    part.set_type("message/rfc822")
    part.set_param("name", "postacert.eml")
    part.set_payload([inner])
    outer.attach(part)

    ge = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    parsed = email.message_from_bytes(outer.as_bytes())
    em = ge._parse_message(parsed, "INBOX:UID:7", "INBOX", email_id="MAIL-RFC822")  # noqa: SLF001

    assert em is not None
    assert part.get("Content-Disposition") is None
    assert em.allegati[0]["nome"] == "postacert.eml"
    assert em.allegati[0]["size"] > 0
    path = ge.percorso_allegato(em, 0)
    assert path is not None
    assert b"Subject: Messaggio originale" in path.read_bytes()


def test_parse_message_recupera_accenti_con_charset_errato(tmp_path):
    raw = (
        b"Subject: =?utf-8?Q?massima_sulla_possibilit=E0?=\r\n"
        b"From: Giuseppe Montagnese <studio@example.it>\r\n"
        b"To: cliente@example.it\r\n"
        b"Date: Wed, 13 May 2026 10:17:00 +0200\r\n"
        b"Message-ID: <accenti@example.test>\r\n"
        b"MIME-Version: 1.0\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n"
        b"Content-Transfer-Encoding: quoted-printable\r\n"
        b"\r\n"
        b"adesso si =E8 resa massima sulla possibilit=E0.\r\n"
    )

    ge = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    parsed = email.message_from_bytes(raw)
    em = ge._parse_message(parsed, "INBOX:UID:8", "INBOX", email_id="MAIL-ACCENTI")  # noqa: SLF001

    assert em is not None
    assert em.oggetto == "massima sulla possibilità"
    assert "si è resa" in em.corpo_testo
    assert "possibilità" in em.corpo_testo
    assert "\ufffd" not in em.oggetto
    assert "\ufffd" not in em.corpo_testo


def test_sincronizza_imap_ripara_testo_salvato_con_accenti_rotti(tmp_path, monkeypatch):
    import pct.email_client as email_runtime

    raw = (
        b"Subject: =?utf-8?Q?massima_sulla_possibilit=E0?=\r\n"
        b"From: Giuseppe Montagnese <studio@example.it>\r\n"
        b"To: cliente@example.it\r\n"
        b"Date: Wed, 13 May 2026 10:17:00 +0200\r\n"
        b"Message-ID: <accenti@example.test>\r\n"
        b"MIME-Version: 1.0\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n"
        b"Content-Transfer-Encoding: quoted-printable\r\n"
        b"\r\n"
        b"adesso si =E8 resa massima sulla possibilit=E0.\r\n"
    )

    ge = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    ge.aggiungi(
        EmailRicevuta(
            id="MAIL-ACCENTI-STORICA",
            cartella=CartellaEmail.INBOX,
            stato=StatoEmail.LETTA,
            mittente="studio@example.it",
            oggetto="massima sulla possibilit\ufffd",
            data="2026-05-13T10:17:00+02:00",
            corpo_testo="adesso si \ufffd resa massima sulla possibilit\ufffd.",
            uid_imap="INBOX:UID:9",
            message_id="<accenti@example.test>",
        )
    )

    class _FakeIMAP:
        def login(self, username, password):
            return "OK", []

        def select(self, mailbox, readonly=True):
            return "OK", [b"1"]

        def uid(self, command, *args):
            if command == "SEARCH":
                return "OK", [b"9"]
            if command == "FETCH":
                assert args[0] == "9"
                return "OK", [(b"9 (RFC822)", raw)]
            return "NO", []

        def search(self, charset, criteria):
            return "OK", [b"9"]

        def fetch(self, uid, query):
            return "OK", [(b"9 (RFC822)", raw)]

        def logout(self):
            return "OK", []

    monkeypatch.setattr(email_runtime.imaplib, "IMAP4_SSL", lambda *a, **k: _FakeIMAP())

    report = ge.sincronizza_imap(
        imap_host="imap.example.it",
        imap_port=993,
        username="studio@example.it",
        password="segreta",
        use_ssl=True,
        cartelle_imap=["INBOX"],
        limite=1,
    )

    repaired = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json")).get("MAIL-ACCENTI-STORICA")

    assert report["nuove"] == 0
    assert report["testi_corretti"] == 1
    assert repaired is not None
    assert repaired.oggetto == "massima sulla possibilità"
    assert "si è resa" in repaired.corpo_testo
    assert "possibilità" in repaired.corpo_testo
    assert "\ufffd" not in repaired.corpo_testo


def test_sincronizza_imap_ripara_allegati_storici_senza_file(tmp_path, monkeypatch):
    import pct.email_client as email_runtime

    ge = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    ge.aggiungi(
        EmailRicevuta(
            id="MAIL-STORICA-PEC",
            cartella="INBOX",
            stato=StatoEmail.LETTA,
            mittente="posta-certificata@pec.aruba.it",
            mittente_nome="Per conto di: protocollo@pec.cittametropolitana.rc.it",
            destinatari="studio@example.pec.it",
            oggetto="POSTA CERTIFICATA: [0030458-2026] Verbale di contestazione",
            data="2026-04-09T17:51:00+02:00",
            corpo_testo="PEC importata prima del salvataggio fisico allegati.",
            uid_imap="INBOX:42",
            allegati=[
                {"nome": "30458.pdf", "mime": "application/octet-stream", "size": 356352},
                {"nome": "Segnatura.xml", "mime": "application/octet-stream", "size": 3072},
                {"nome": "smime.p7s", "mime": "application/pkcs7-signature", "size": 7168},
            ],
        )
    )
    for seq in ("100", "101"):
        ge.aggiungi(
            EmailRicevuta(
                id=f"MAIL-RECENTE-{seq}",
                cartella="INBOX",
                stato=StatoEmail.LETTA,
                mittente="ufficio@example.test",
                oggetto=f"Email gia salvata {seq}",
                data="2026-04-24T09:00:00",
                corpo_testo="Messaggio recente gia completo.",
                uid_imap=f"INBOX:{seq}",
            )
        )

    msg = EmailMessage()
    msg["Subject"] = "POSTA CERTIFICATA: [0030458-2026] Verbale di contestazione"
    msg["From"] = "Per conto di: protocollo@pec.cittametropolitana.rc.it <posta-certificata@pec.aruba.it>"
    msg["To"] = "studio@example.pec.it"
    msg["Date"] = "Thu, 09 Apr 2026 17:51:00 +0200"
    msg["Message-ID"] = "<pec-30458@example.test>"
    msg.set_content("Comunicazione PEC con tre allegati.")
    msg.add_attachment(b"%PDF-1.4\nverbale\n", maintype="application", subtype="octet-stream", filename="30458.pdf")
    msg.add_attachment(b"<Segnatura>ok</Segnatura>", maintype="application", subtype="octet-stream", filename="Segnatura.xml")
    msg.add_attachment(b"firma", maintype="application", subtype="pkcs7-signature", filename="smime.p7s")
    raw_message = msg.as_bytes()

    class _FakeIMAP:
        def login(self, username, password):
            return "OK", []

        def select(self, mailbox, readonly=True):
            assert mailbox == "INBOX"
            return "OK", [b"1"]

        def search(self, charset, criteria):
            return "OK", [b"1 2 42 100 101"]

        def fetch(self, uid, query):
            assert uid == "42"
            return "OK", [(b"42 (RFC822)", raw_message)]

        def logout(self):
            return "OK", []

    monkeypatch.setattr(email_runtime.imaplib, "IMAP4_SSL", lambda *a, **k: _FakeIMAP())

    report = ge.sincronizza_imap(
        imap_host="imaps.pec.aruba.it",
        imap_port=993,
        username="studio@example.pec.it",
        password="segreta",
        use_ssl=True,
        cartelle_imap=["INBOX"],
        limite=2,
    )

    assert report["nuove"] == 0
    assert report["allegati_salvati"] == 3

    ge_reload = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    em = ge_reload.get("MAIL-STORICA-PEC")
    assert em is not None
    assert [a["nome"] for a in em.allegati] == ["30458.pdf", "Segnatura.xml", "smime.p7s"]
    for idx in range(3):
        assert ge_reload.percorso_allegato(em, idx) is not None
    assert ge_reload.percorso_allegato(em, 0).read_bytes().startswith(b"%PDF")


def test_sincronizza_imap_incrementale_non_espande_limite_a_500(tmp_path, monkeypatch):
    import pct.email_client as email_runtime

    fetched: list[str] = []
    uid_blob = " ".join(str(i) for i in range(1, 601)).encode()

    def _raw_message(uid: str) -> bytes:
        msg = EmailMessage()
        msg["Subject"] = f"Nuova email {uid}"
        msg["From"] = "ufficio@example.it"
        msg["To"] = "studio@example.it"
        msg["Date"] = "Fri, 26 Jun 2026 10:15:00 +0200"
        msg["Message-ID"] = f"<ordinary-{uid}@example.test>"
        msg.set_content(f"Messaggio {uid}")
        return msg.as_bytes()

    class _FakeIMAP:
        def login(self, username, password):
            return "OK", []

        def select(self, mailbox, readonly=True):
            return "OK", [b"600"]

        def uid(self, command, *args):
            if command == "SEARCH":
                return "OK", [uid_blob]
            if command == "FETCH":
                uid = str(args[0])
                fetched.append(uid)
                return "OK", [(f"{uid} (RFC822)".encode(), _raw_message(uid))]
            return "NO", []

        def search(self, charset, criteria):
            raise AssertionError("Il sync incrementale deve usare UID SEARCH quando disponibile")

        def fetch(self, uid, query):
            raise AssertionError("Il sync incrementale deve usare UID FETCH quando disponibile")

        def logout(self):
            return "OK", []

    monkeypatch.setattr(email_runtime.imaplib, "IMAP4_SSL", lambda *a, **k: _FakeIMAP())

    ge = GestioneEmailRicevute(str(tmp_path / "email" / "ordinaria.json"))
    report = ge.sincronizza_imap(
        imap_host="imap.example.it",
        imap_port=993,
        username="studio@example.it",
        password="segreta",
        use_ssl=True,
        cartelle_imap=["INBOX"],
        limite=25,
        incremental_only=True,
    )

    assert report["scan_mode"] == "incremental_new_only"
    assert report["nuove"] == 25
    assert len(fetched) == 25
    assert fetched[0] == "600"
    assert fetched[-1] == "576"


def test_sincronizza_pec_e_fascicoli_default_incrementale(monkeypatch):
    observed: dict[str, object] = {}

    class FakeGestoreEmail:
        def sincronizza_imap(self, **kwargs):
            observed.update(kwargs)
            return {"nuove": 0, "pst_trovate": 0, "allegati_salvati": 0, "errore": ""}

    config = SimpleNamespace(
        imap_host="imap.example.invalid",
        imap_port=993,
        indirizzo="studio@example.invalid",
        password="segreta",
        use_ssl=True,
    )
    monkeypatch.setattr("pct.email_client.aggiorna_esiti_da_email", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(
        "pct.email_client.aggiorna_comunicazioni_cancelleria_da_email",
        lambda *_args, **_kwargs: {"trovati": 0, "associati": 0, "duplicati": 0, "errori": 0},
    )
    monkeypatch.setattr(
        "pct.polling_depositi.poll_cancelleria_pec",
        lambda **_kwargs: {"trovati": 0, "associati": 0, "duplicati": 0, "errori": 0},
    )

    result = sincronizza_pec_e_fascicoli(
        gestione_email=FakeGestoreEmail(),
        gestione_fascicoli=SimpleNamespace(),
        config_pec=config,
        limite=25,
    )

    assert result["sync"]["errore"] == ""
    assert observed["limite"] == 25
    assert observed["incremental_only"] is True


def test_sincronizza_imap_mappa_inviati_e_cestino_da_cartelle_reali(tmp_path, monkeypatch):
    import pct.email_client as email_runtime

    def _raw_message(subject: str, sender: str, recipient: str) -> bytes:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = sender
        msg["To"] = recipient
        msg["Date"] = "Thu, 09 Apr 2026 17:51:00 +0200"
        msg["Message-ID"] = f"<{subject.replace(' ', '-').lower()}@example.test>"
        msg.set_content(subject)
        return msg.as_bytes()

    messages = {
        "INBOX": _raw_message("PEC in arrivo", "ufficio@example.it", "studio@example.pec.it"),
        "Sent": _raw_message("PEC inviata reale", "studio@example.pec.it", "cliente@example.it"),
        "Trash": _raw_message("PEC cestinata reale", "ufficio@example.it", "studio@example.pec.it"),
    }

    class _FakeIMAP:
        selected = "INBOX"

        def login(self, username, password):
            return "OK", []

        def select(self, mailbox, readonly=True):
            self.selected = mailbox
            if mailbox in messages:
                return "OK", [b"1"]
            return "NO", []

        def search(self, charset, criteria):
            return "OK", [b"1"]

        def fetch(self, uid, query):
            return "OK", [(b"1 (RFC822)", messages[self.selected])]

        def logout(self):
            return "OK", []

    monkeypatch.setattr(email_runtime.imaplib, "IMAP4_SSL", lambda *a, **k: _FakeIMAP())

    ge = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    report = ge.sincronizza_imap(
        imap_host="imaps.pec.aruba.it",
        imap_port=993,
        username="studio@example.pec.it",
        password="segreta",
        use_ssl=True,
        cartelle_imap=["INBOX", "Sent", "Trash"],
        limite=10,
    )
    rows = {email.oggetto: email for email in GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))._carica().values()}

    assert report["nuove"] == 3
    assert rows["PEC in arrivo"].cartella == CartellaEmail.INBOX
    assert rows["PEC in arrivo"].stato == StatoEmail.NON_LETTA
    assert rows["PEC inviata reale"].cartella == CartellaEmail.INVIATI
    assert rows["PEC inviata reale"].stato == StatoEmail.LETTA
    assert rows["PEC cestinata reale"].cartella == CartellaEmail.CESTINO
    assert rows["PEC cestinata reale"].stato == StatoEmail.CESTINO
    assert {
        "INBOX",
        "Sent",
        "Sent Items",
        "Posta inviata",
        "INBOX/Spedite",
        "Trash",
        "Deleted Items",
        "Posta eliminata",
        "INBOX/Trash",
        "INBOX/Draft",
        "INBOX/Posta Indesiderata",
    }.issubset(set(cartelle_imap_standard()))


def test_sincronizza_imap_scopre_cartelle_legalmail_e_corregge_spedite(tmp_path, monkeypatch):
    import pct.email_client as email_runtime

    ge = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    ge.aggiungi(
        EmailRicevuta(
            id="MAIL-SPEDITE-35",
            cartella=CartellaEmail.INBOX,
            stato=StatoEmail.NON_LETTA,
            mittente="studio@example.pec.it",
            destinatari="cliente@example.it",
            oggetto="PEC inviata gia importata male",
            data="2026-04-15T10:00:00+02:00",
            uid_imap="INBOX/Spedite:UID:35",
            message_id="<sent-35@example.test>",
        )
    )

    def _raw_message(subject: str, sender: str, recipient: str, message_id: str) -> bytes:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = sender
        msg["To"] = recipient
        msg["Date"] = "Thu, 30 Apr 2026 10:12:00 +0200"
        msg["Message-ID"] = message_id
        msg.set_content(subject)
        return msg.as_bytes()

    messages = {
        "INBOX": {
            "1": _raw_message("PEC in arrivo", "ufficio@example.it", "studio@example.pec.it", "<inbox-1@example.test>"),
        },
        "INBOX/Spedite": {
            "35": _raw_message("PEC inviata gia importata male", "studio@example.pec.it", "cliente@example.it", "<sent-35@example.test>"),
        },
        "160925 SPEDITE": {
            "10": _raw_message("PEC inviata archivio Legalmail", "studio@example.pec.it", "cliente@example.it", "<sent-10@example.test>"),
        },
        "INBOX/Trash": {
            "3": _raw_message("PEC cestinata Legalmail", "ufficio@example.it", "studio@example.pec.it", "<trash-3@example.test>"),
        },
    }

    class _FakeIMAP:
        selected = "INBOX"
        selected_raw = []

        def login(self, username, password):
            return "OK", []

        def list(self):
            return "OK", [
                b'(\\HasNoChildren) "/" "INBOX"',
                b'(\\HasNoChildren) "/" "INBOX/Spedite"',
                b'(\\HasNoChildren) "/" "160925 SPEDITE"',
                b'(\\HasNoChildren) "/" "INBOX/Trash"',
            ]

        def select(self, mailbox, readonly=True):
            self.selected_raw.append(mailbox)
            normalized = str(mailbox or "").strip().strip('"').replace(r"\"", '"').replace(r"\\", "\\")
            self.selected = normalized
            if normalized in messages:
                return "OK", [str(len(messages[normalized])).encode()]
            return "NO", []

        def uid(self, command, *args):
            if command == "SEARCH":
                return "OK", [" ".join(messages[self.selected]).encode()]
            if command == "FETCH":
                uid = str(args[0])
                return "OK", [(f"{uid} (RFC822)".encode(), messages[self.selected][uid])]
            return "NO", []

        def logout(self):
            return "OK", []

    monkeypatch.setattr(email_runtime.imaplib, "IMAP4_SSL", lambda *a, **k: _FakeIMAP())

    report = ge.sincronizza_imap(
        imap_host="mbox.cert.legalmail.it",
        imap_port=993,
        username="studio@example.pec.it",
        password="segreta",
        use_ssl=True,
        cartelle_imap=["INBOX"],
        limite=10,
    )

    rows = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))._carica()
    by_subject = {email.oggetto: email for email in rows.values()}

    assert report["nuove"] == 3
    assert report["cartelle_corrette"] == 1
    assert '"160925 SPEDITE"' in _FakeIMAP.selected_raw
    assert by_subject["PEC in arrivo"].cartella == CartellaEmail.INBOX
    assert by_subject["PEC inviata gia importata male"].cartella == CartellaEmail.INVIATI
    assert by_subject["PEC inviata gia importata male"].stato == StatoEmail.LETTA
    assert by_subject["PEC inviata archivio Legalmail"].cartella == CartellaEmail.INVIATI
    assert by_subject["PEC cestinata Legalmail"].cartella == CartellaEmail.CESTINO


def test_cartelle_imap_effettive_non_scopre_archivi_equivalenti():
    class _FakeIMAP:
        def list(self):
            return "OK", [
                b'(\\HasNoChildren) "/" "INBOX"',
                b'(\\HasNoChildren) "/" "[Gmail]/Tutti i messaggi"',
                b'(\\HasNoChildren) "/" "Archivio"',
                b'(\\HasNoChildren) "/" "Clienti"',
                b'(\\HasNoChildren) "/" "Sent"',
                b'(\\HasNoChildren) "/" "Trash"',
            ]

    folders = GestioneEmailRicevute._cartelle_imap_effettive(_FakeIMAP(), ["INBOX"])  # noqa: SLF001

    assert "INBOX" in folders
    assert "Sent" in folders
    assert "Trash" in folders
    assert "[Gmail]/Tutti i messaggi" not in folders
    assert "Archivio" not in folders
    assert "Clienti" not in folders


def test_imap_mailbox_list_parser_legge_cartelle_legalmail_non_quotate():
    assert GestioneEmailRicevute._imap_mailbox_from_list_line(  # noqa: SLF001
        b'(\\HasNoChildren \\UnMarked \\Trash) "." INBOX.Cestino'
    ) == "INBOX.Cestino"
    assert GestioneEmailRicevute._imap_mailbox_from_list_line(  # noqa: SLF001
        b'(\\HasNoChildren \\UnMarked \\Sent) "." INBOX.Inviata'
    ) == "INBOX.Inviata"


def test_sincronizza_imap_usa_uid_stabili_e_non_salta_pec_recenti(tmp_path, monkeypatch):
    import pct.email_client as email_runtime

    ge = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    ge.aggiungi(
        EmailRicevuta(
            id="MAIL-LEGACY-200",
            cartella="INBOX",
            stato=StatoEmail.LETTA,
            mittente="vecchia@example.test",
            oggetto="Vecchia PEC con sequenza non stabile",
            data="2026-04-10T09:00:00",
            corpo_testo="Gia salvata con numero di sequenza IMAP legacy.",
            uid_imap="INBOX:200",
            message_id="<legacy-200@example.test>",
        )
    )

    def _raw_message(uid: str, subject: str, message_id: str) -> bytes:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = "posta-certificata@pec.aruba.it"
        msg["To"] = "studio@example.pec.it"
        msg["Date"] = f"Thu, 30 Apr 2026 1{uid[-1]}:15:00 +0200"
        msg["Message-ID"] = message_id
        msg.set_content(f"PEC recente UID {uid}")
        return msg.as_bytes()

    messages = {
        "150": _raw_message("150", "PEC ricevuta oggi UID 150", "<today-150@example.test>"),
        "200": _raw_message("200", "PEC ricevuta oggi UID 200", "<today-200@example.test>"),
        "8": _raw_message("8", "PEC vecchia UID 8", "<old-8@example.test>"),
    }

    class _FakeIMAP:
        def login(self, username, password):
            return "OK", []

        def select(self, mailbox, readonly=True):
            return "OK", [b"3"]

        def uid(self, command, *args):
            if command == "SEARCH":
                return "OK", [b"8 200 150"]
            if command == "FETCH":
                uid = str(args[0])
                return "OK", [(f"{uid} (RFC822)".encode(), messages[uid])]
            return "NO", []

        def search(self, charset, criteria):
            raise AssertionError("Il sync deve usare UID SEARCH quando disponibile")

        def fetch(self, uid, query):
            raise AssertionError("Il sync deve usare UID FETCH quando disponibile")

        def logout(self):
            return "OK", []

    monkeypatch.setattr(email_runtime.imaplib, "IMAP4_SSL", lambda *a, **k: _FakeIMAP())

    report = ge.sincronizza_imap(
        imap_host="imaps.pec.aruba.it",
        imap_port=993,
        username="studio@example.pec.it",
        password="segreta",
        use_ssl=True,
        cartelle_imap=["INBOX"],
        limite=2,
    )

    rows = {email.oggetto: email for email in GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))._carica().values()}
    assert report["nuove"] == 3
    assert "PEC ricevuta oggi UID 150" in rows
    assert "PEC ricevuta oggi UID 200" in rows
    assert "PEC vecchia UID 8" in rows
    assert rows["PEC ricevuta oggi UID 200"].uid_imap == "INBOX:UID:200"
    assert rows["Vecchia PEC con sequenza non stabile"].uid_imap == "INBOX:200"


def test_sincronizza_imap_migra_riferimenti_legacy_tramite_message_id(tmp_path, monkeypatch):
    import pct.email_client as email_runtime

    ge = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    ge.aggiungi(
        EmailRicevuta(
            id="MAIL-LEGACY-42",
            cartella="INBOX",
            stato=StatoEmail.LETTA,
            mittente="posta-certificata@pec.aruba.it",
            oggetto="PEC gia presente",
            data="2026-04-09T17:51:00+02:00",
            corpo_testo="Messaggio gia importato.",
            uid_imap="INBOX:42",
            message_id="<same-message@example.test>",
        )
    )

    msg = EmailMessage()
    msg["Subject"] = "PEC gia presente"
    msg["From"] = "posta-certificata@pec.aruba.it"
    msg["To"] = "studio@example.pec.it"
    msg["Date"] = "Thu, 09 Apr 2026 17:51:00 +0200"
    msg["Message-ID"] = "<same-message@example.test>"
    msg.set_content("Messaggio gia importato.")
    raw_message = msg.as_bytes()

    class _FakeIMAP:
        def login(self, username, password):
            return "OK", []

        def select(self, mailbox, readonly=True):
            return "OK", [b"1"]

        def uid(self, command, *args):
            if command == "SEARCH":
                return "OK", [b"142"]
            if command == "FETCH":
                return "OK", [(b"142 (RFC822)", raw_message)]
            return "NO", []

        def logout(self):
            return "OK", []

    monkeypatch.setattr(email_runtime.imaplib, "IMAP4_SSL", lambda *a, **k: _FakeIMAP())

    report = ge.sincronizza_imap(
        imap_host="imaps.pec.aruba.it",
        imap_port=993,
        username="studio@example.pec.it",
        password="segreta",
        use_ssl=True,
        cartelle_imap=["INBOX"],
        limite=1,
    )

    rows = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))._carica()
    assert report["nuove"] == 0
    assert len(rows) == 1
    assert rows["MAIL-LEGACY-42"].uid_imap == "INBOX:UID:142"


def test_sincronizza_imap_non_fonde_uid_stabili_con_stesso_message_id(tmp_path, monkeypatch):
    import pct.email_client as email_runtime

    ge = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    ge.aggiungi(
        EmailRicevuta(
            id="MAIL-UID-10",
            cartella=CartellaEmail.INBOX,
            stato=StatoEmail.NON_LETTA,
            mittente="posta-certificata@pec.legalmail.it",
            oggetto="CONSEGNA: primo duplicato Legalmail",
            data="2026-04-29T10:00:00+02:00",
            corpo_testo="Primo messaggio gia importato.",
            uid_imap="INBOX:UID:10",
            message_id="<legalmail-same-id@example.test>",
        )
    )

    def _raw_message(uid: str, subject: str) -> bytes:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = "posta-certificata@pec.legalmail.it"
        msg["To"] = "studio@example.pec.it"
        msg["Date"] = f"Thu, 30 Apr 2026 10:{int(uid):02d}:00 +0200"
        msg["Message-ID"] = "<legalmail-same-id@example.test>"
        msg.set_content(f"Messaggio Legalmail con UID stabile {uid}.")
        return msg.as_bytes()

    messages = {
        "10": _raw_message("10", "CONSEGNA: primo duplicato Legalmail"),
        "11": _raw_message("11", "CONSEGNA: secondo duplicato Legalmail"),
    }

    class _FakeIMAP:
        def login(self, username, password):
            return "OK", []

        def select(self, mailbox, readonly=True):
            return "OK", [b"2"]

        def uid(self, command, *args):
            if command == "SEARCH":
                return "OK", [b"10 11"]
            if command == "FETCH":
                uid = str(args[0])
                return "OK", [(f"{uid} (RFC822)".encode(), messages[uid])]
            return "NO", []

        def search(self, charset, criteria):
            raise AssertionError("Il sync deve usare UID SEARCH quando disponibile")

        def fetch(self, uid, query):
            raise AssertionError("Il sync deve usare UID FETCH quando disponibile")

        def logout(self):
            return "OK", []

    monkeypatch.setattr(email_runtime.imaplib, "IMAP4_SSL", lambda *a, **k: _FakeIMAP())

    report = ge.sincronizza_imap(
        imap_host="mbox.cert.legalmail.it",
        imap_port=993,
        username="studio@example.pec.it",
        password="segreta",
        use_ssl=True,
        cartelle_imap=["INBOX"],
        limite=10,
    )

    rows = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))._carica()
    uids = {email.uid_imap for email in rows.values()}
    subjects = {email.oggetto for email in rows.values()}

    assert report["nuove"] == 1
    assert len(rows) == 2
    assert {"INBOX:UID:10", "INBOX:UID:11"} == uids
    assert "CONSEGNA: secondo duplicato Legalmail" in subjects


def test_sincronizza_imap_recupera_timeout_socket_durante_fetch(tmp_path, monkeypatch):
    import pct.email_client as email_runtime

    msg = EmailMessage()
    msg["Subject"] = "Email recuperata dopo timeout"
    msg["From"] = "cliente@example.it"
    msg["To"] = "studio@example.it"
    msg["Date"] = "Thu, 14 May 2026 12:10:00 +0200"
    msg["Message-ID"] = "<timeout-retry@example.test>"
    msg.set_content("Messaggio importato dopo riconnessione IMAP.")
    raw_message = msg.as_bytes()
    created: list["_FakeIMAP"] = []

    class _FakeIMAP:
        def __init__(self):
            self.index = len(created)
            created.append(self)

        def login(self, username, password):
            return "OK", []

        def list(self):
            return "OK", [b'(\\HasNoChildren) "/" "INBOX"']

        def select(self, mailbox, readonly=True):
            return "OK", [b"1"]

        def uid(self, command, *args):
            if command == "SEARCH":
                return "OK", [b"7"]
            if command == "FETCH":
                if self.index == 0:
                    raise OSError("cannot read from timed out object")
                return "OK", [(b"7 (RFC822)", raw_message)]
            return "NO", []

        def logout(self):
            if self.index == 0:
                raise OSError("cannot read from timed out object")
            return "OK", []

    monkeypatch.setattr(email_runtime.imaplib, "IMAP4_SSL", lambda *a, **k: _FakeIMAP())

    ge = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    report = ge.sincronizza_imap(
        imap_host="imap.example.it",
        imap_port=993,
        username="studio@example.it",
        password="segreta",
        use_ssl=True,
        cartelle_imap=["INBOX"],
        limite=10,
    )
    rows = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))._carica()

    assert report["errore"] == ""
    assert report["errori"] == 0
    assert report["riconnessioni_imap"] == 1
    assert report["nuove"] == 1
    assert len(created) == 2
    assert any(email.oggetto == "Email recuperata dopo timeout" for email in rows.values())


def test_email_ordinaria_deduplica_triplicati_da_cartelle_imap_equivalenti(tmp_path):
    ge = GestioneEmailRicevute(str(tmp_path / "email" / "ordinaria.json"))
    for index, uid in enumerate(
        (
            "INBOX:UID:10",
            "[Gmail]/Tutti i messaggi:UID:77",
            "Archivio:UID:88",
        ),
        start=1,
    ):
        ge.aggiungi(
            EmailRicevuta(
                id=f"MAIL-DUP-{index}",
                cartella=CartellaEmail.INBOX,
                stato=StatoEmail.NON_LETTA if index == 2 else StatoEmail.LETTA,
                mittente="Corsi di Laurea AG Universita <prenotazioni@example.it>",
                mittente_nome="Corsi di Laurea AG Universita",
                destinatari="studio@example.it",
                oggetto="APERTURA PRENOTAZIONI SESTA SESSIONE 2026",
                data="2026-05-14T07:32:15+02:00",
                corpo_testo="Gentilissimi, si comunica che le date degli appelli della sesta sessione sono disponibili.",
                uid_imap=uid,
                origine="IMAP",
            )
        )

    inbox = ge.tutte(cartella=CartellaEmail.INBOX)
    stats = ge.statistiche()
    rows = GestioneEmailRicevute(str(tmp_path / "email" / "ordinaria.json"))._carica()

    assert len(inbox) == 1
    assert stats["totale"] == 1
    assert stats["inbox"] == 1
    assert stats["non_lette"] == 1
    assert list(rows) == ["MAIL-DUP-1"]
    assert rows["MAIL-DUP-1"].stato == StatoEmail.NON_LETTA


def test_sincronizza_inviati_rimuove_doppione_quando_esiste_gia_copia_imap_inviata(tmp_path):
    ge = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    ge.aggiungi(
        EmailRicevuta(
            id="MAIL-IMAP-SENT-1",
            cartella=CartellaEmail.INVIATI,
            stato=StatoEmail.LETTA,
            mittente="studio@example.it",
            destinatari="cliente@example.it",
            oggetto="Parere inviato al cliente",
            data="2026-05-10T09:30:00",
            corpo_testo="Testo invio ordinario.",
            uid_imap="Sent Items:UID:44",
            message_id="<sent-sync-44@example.test>",
            origine="IMAP",
        )
    )
    ge.aggiungi(
        EmailRicevuta(
            id="INVIATA:MSG-44",
            cartella=CartellaEmail.INVIATI,
            stato=StatoEmail.LETTA,
            destinatari="cliente@example.it",
            oggetto="Parere inviato al cliente",
            data="2026-05-10T09:30:00",
            corpo_testo="Testo invio ordinario.",
            message_id="<sent-sync-44@example.test>",
            origine="INVIATA",
        )
    )

    msg = SimpleNamespace(
        id="MSG-44",
        email_destinatario="cliente@example.it",
        oggetto="Parere inviato al cliente",
        corpo="Testo invio ordinario.",
        corpo_html="",
        inviato_il="2026-05-10T09:30:00",
        creato_il="2026-05-10T09:29:59",
        sid_esterno="<sent-sync-44@example.test>",
    )

    aggiunti = ge.sincronizza_inviati([msg])
    rows = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))._carica()

    assert aggiunti == 0
    assert len(rows) == 1
    assert "MAIL-IMAP-SENT-1" in rows
    assert "INVIATA:MSG-44" not in rows
    assert rows["MAIL-IMAP-SENT-1"].uid_imap == "Sent Items:UID:44"


def test_sincronizza_inviati_rimuove_doppione_con_orario_server_diverso(tmp_path):
    ge = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    ge.aggiungi(
        EmailRicevuta(
            id="MAIL-IMAP-SENT-DRIFT",
            cartella=CartellaEmail.INVIATI,
            stato=StatoEmail.LETTA,
            mittente="Giuseppe Montagnese <studio@example.it>",
            destinatari='"antonella_santoro.as" <cliente@example.it>',
            oggetto="Re: Ricorso Carta docente",
            data="2026-05-13T10:17:03",
            corpo_testo="Buongiorno prof.ssa Santoro, faccio seguito alla mia comunicazione.",
            uid_imap="Sent Items:UID:77",
            message_id="",
            origine="IMAP",
        )
    )

    msg = SimpleNamespace(
        id="MSG-DRIFT",
        email_destinatario="cliente@example.it",
        oggetto="Re: Ricorso Carta docente",
        corpo="Buongiorno prof.ssa Santoro, faccio seguito alla mia comunicazione.",
        corpo_html="",
        inviato_il="2026-05-13T10:16:28",
        creato_il="2026-05-13T10:16:10",
        sid_esterno="",
    )

    aggiunti = ge.sincronizza_inviati([msg])
    rows = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))._carica()

    assert aggiunti == 0
    assert len(rows) == 1
    assert "MAIL-IMAP-SENT-DRIFT" in rows
    assert "INVIATA:MSG-DRIFT" not in rows
    assert rows["MAIL-IMAP-SENT-DRIFT"].uid_imap == "Sent Items:UID:77"


def test_sincronizza_inviati_non_fonde_due_invii_locali_simili_senza_message_id(tmp_path):
    ge = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    ge.aggiungi(
        EmailRicevuta(
            id="INVIATA:MSG-OLD",
            cartella=CartellaEmail.INVIATI,
            stato=StatoEmail.LETTA,
            destinatari="cliente@example.it",
            oggetto="Promemoria udienza",
            data="2026-05-13T10:00:00",
            corpo_testo="Ricordo l'udienza di domani.",
            message_id="",
            origine="INVIATA",
        )
    )

    msg = SimpleNamespace(
        id="MSG-NEW",
        email_destinatario="cliente@example.it",
        oggetto="Promemoria udienza",
        corpo="Ricordo l'udienza di domani.",
        corpo_html="",
        inviato_il="2026-05-13T10:01:00",
        creato_il="2026-05-13T10:00:59",
        sid_esterno="",
    )

    aggiunti = ge.sincronizza_inviati([msg])
    rows = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))._carica()

    assert aggiunti == 1
    assert set(rows) == {"INVIATA:MSG-OLD", "INVIATA:MSG-NEW"}


def test_email_dettaglio_visualizza_anche_xml_ed_eml(tmp_path):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    ge = sql_mailbox(cfg["EMAIL_CASELLA_DB"])
    em = EmailRicevuta(
        id="MAIL-ATT-XML",
        cartella="INBOX",
        stato=StatoEmail.LETTA,
        mittente="cancelleria@giustiziapec.it",
        oggetto="PEC con allegati tecnici",
        data="2026-04-09T10:10:00",
        corpo_testo="Contiene daticert.xml e ricevuta.eml.",
        allegati=[
            {
                "nome": "daticert.xml",
                "mime": "application/xml",
                "size": 24,
                "percorso_rel": "MAIL-ATT-XML/daticert.xml",
                "nome_file": "daticert.xml",
            },
            {
                "nome": "ricevuta.eml",
                "mime": "message/rfc822",
                "size": 32,
                "percorso_rel": "MAIL-ATT-XML/ricevuta.eml",
                "nome_file": "ricevuta.eml",
            },
        ],
    )
    ge.aggiungi(em)
    allegato_dir = Path(cfg["EMAIL_CASELLA_DB"]).parent / "allegati" / "MAIL-ATT-XML"
    allegato_dir.mkdir(parents=True, exist_ok=True)
    (allegato_dir / "daticert.xml").write_text("<root>ok</root>\n", encoding="utf-8")
    (allegato_dir / "ricevuta.eml").write_text("Subject: Test\n\nCorpo PEC\n", encoding="utf-8")

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        dettaglio = client.get("/api/v1/ui/email/messaggio/MAIL-ATT-XML")
        assert dettaglio.status_code == 200
        allegati = dettaglio.get_json()["attachments"]
        assert [(a["name"], a["viewHref"]) for a in allegati] == [
            ("daticert.xml", "/email/messaggio/MAIL-ATT-XML/allegato/0"),
            ("ricevuta.eml", "/email/messaggio/MAIL-ATT-XML/allegato/1"),
        ]

        xml_inline = client.get("/email/messaggio/MAIL-ATT-XML/allegato/0")
        assert xml_inline.status_code == 200
        assert xml_inline.mimetype == "text/html"
        assert "daticert.xml" in xml_inline.get_data(as_text=True)
        xml_download = client.get("/email/messaggio/MAIL-ATT-XML/allegato/0?download=1")
        assert xml_download.status_code == 200
        assert xml_download.data.replace(b"\r\n", b"\n") == b"<root>ok</root>\n"

        eml_inline = client.get("/email/messaggio/MAIL-ATT-XML/allegato/1")
        assert eml_inline.status_code == 200
        assert eml_inline.mimetype == "text/html"
        assert "Corpo PEC" in eml_inline.get_data(as_text=True)
        eml_download = client.get("/email/messaggio/MAIL-ATT-XML/allegato/1?download=1")
        assert eml_download.status_code == 200
        assert eml_download.data.replace(b"\r\n", b"\n") == b"Subject: Test\n\nCorpo PEC\n"


def test_aggiorna_comunicazioni_cancelleria_da_email_associa_per_rg_senza_duplicare(tmp_path):
    gf = GestioneFascicoli(
        db_path=str(tmp_path / "fascicoli.json"),
        documents_dir=str(tmp_path / "docs"),
        archive_dir=str(tmp_path / "arch"),
    )
    fasc = gf.nuovo(
        titolo="RG 1025/2024",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
        oggetto="Vendita di cose immobili",
    )

    ge = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    ge.aggiungi(
        EmailRicevuta(
            id="PEC-COMM-1",
            cartella="INBOX",
            stato=StatoEmail.NON_LETTA,
            mittente="posta-certificata@legalmail.it",
            mittente_nome="Legalmail PEC",
            oggetto="ACCETTAZIONE DEPOSITO TELEMATICO RG 1025/2024",
            data="2026-04-09T10:15:00",
            corpo_testo="Ricevuta di accettazione del deposito telematico.",
            uid_imap="INBOX:100",
            message_id="<msg-100@example>",
            allegati=[{"nome": "ricevuta.eml"}],
            stato_pct="ACCETTATO_PEC",
        )
    )

    report = aggiorna_comunicazioni_cancelleria_da_email(ge, gf)
    assert report["associati"] == 1
    assert report["duplicati"] == 0

    fasc_reload = gf.get(fasc.id)
    comunicazioni = [
        att for att in fasc_reload.attivita
        if att.tipo == TipoAttivita.COMUNICAZIONE_CANCELLERIA
    ]
    assert len(comunicazioni) == 1
    assert comunicazioni[0].email_uid_imap == "INBOX:100"
    assert "ACCETTAZIONE DEPOSITO TELEMATICO RG 1025/2024" in comunicazioni[0].email_oggetto
    assert "ricevuta.eml" in (comunicazioni[0].note or "")

    report_dup = aggiorna_comunicazioni_cancelleria_da_email(ge, gf)
    assert report_dup["duplicati"] == 1


def test_aggiorna_comunicazioni_cancelleria_da_email_riconosce_notifiche_giustiziacert(tmp_path):
    gf = GestioneFascicoli(
        db_path=str(tmp_path / "fascicoli.json"),
        documents_dir=str(tmp_path / "docs"),
        archive_dir=str(tmp_path / "arch"),
    )
    fasc = gf.nuovo(
        titolo="RG 1025/2024 Giovannella Maria Elena",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
        nome_cliente="Giovannella Maria Elena",
        oggetto="Vendita immobili",
    )

    ge = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    ge.aggiungi(
        EmailRicevuta(
            id="PEC-GIUSTIZIA-1",
            cartella="INBOX",
            stato=StatoEmail.NON_LETTA,
            mittente="tribunale.palmi@civile.ptel.giustiziacert.it",
            mittente_nome="Tribunale di Palmi",
            oggetto="POSTA CERTIFICATA: Tribunale di Palmi Notificazione ai sensi del D.L. 179/2012",
            data="2026-04-10T11:42:10",
            corpo_testo="Procedimento RG 1025/2024 relativo a Giovannella Maria Elena.",
            uid_imap="INBOX:200",
        )
    )

    report = aggiorna_comunicazioni_cancelleria_da_email(ge, gf)

    assert report["associati"] == 1
    fasc_reload = gf.get(fasc.id)
    comunicazioni = [
        att for att in fasc_reload.attivita
        if att.tipo == TipoAttivita.COMUNICAZIONE_CANCELLERIA
    ]
    assert len(comunicazioni) == 1
    assert "Notificazione ai sensi del D.L. 179/2012" in comunicazioni[0].titolo


def test_comunicazioni_sql_usano_solo_il_fascicolo_confermato_dal_presidio(tmp_path):
    from pct.pec_fascicolo_documenti import conferma_collegamento
    from pct.pec_pipeline import PecAuditRepository

    email_path = tmp_path / "email" / "casella.json"
    mailbox = sql_mailbox(email_path)
    paths = dict(
        db_path=tmp_path / "fascicoli" / "fascicoli.json",
        documents_dir=tmp_path / "fascicoli" / "documenti",
    )
    fascicoli = GestioneFascicoli(**paths, studio_db=mailbox.repository.db)
    palmi = fascicoli.nuovo(
        "Palmi", TipoFascicolo.CIVILE, tribunale="Tribunale di Palmi",
        numero_rg="42", anno_rg=2026,
    )
    vicenza = fascicoli.nuovo(
        "Vicenza", TipoFascicolo.CIVILE, tribunale="Tribunale di Vicenza",
        numero_rg="42", anno_rg=2026,
    )
    repo = PecAuditRepository(
        email_path.with_name("pec_audit.sqlite"),
        fascicoli_db_path=paths["db_path"], fascicoli_docs_path=paths["documents_dir"],
    )
    for suffix in ("confermata", "aperta"):
        message_id = f"<{suffix}@giustiziacert.test>"
        sender = "tribunale.palmi@civile.ptel.giustiziacert.it"
        subject = f"Comunicazione di cancelleria RG 42/2026 {suffix}"
        mailbox.aggiungi(EmailRicevuta(
            id=suffix, cartella="INBOX", stato=StatoEmail.NON_LETTA,
            mittente=sender, oggetto=subject, corpo_testo="Comunicazione di cancelleria.",
            message_id=message_id, uid_imap=f"INBOX:{suffix}",
        ))
        if suffix == "confermata":
            mime = EmailMessage()
            mime["From"], mime["Subject"], mime["Message-ID"] = sender, subject, message_id
            mime.set_content("Comunicazione di cancelleria.")
            message = repo.ingest_mime(mime.as_bytes(), enqueue=False)
            repo.parse_and_store(message["id"])
            assert conferma_collegamento(repo, message["id"], palmi.id)["ok"]

    fascicoli = GestioneFascicoli(**paths, studio_db=mailbox.repository.db)
    assert aggiorna_comunicazioni_cancelleria_da_email(mailbox, fascicoli)["associati"] == 1
    assert [a.email_uid_imap for a in fascicoli.get(palmi.id).attivita] == ["INBOX:confermata"]
    assert fascicoli.get(vicenza.id).attivita == []
    assert aggiorna_comunicazioni_cancelleria_da_email(mailbox, fascicoli)["duplicati"] == 1


def test_trova_fascicolo_da_email_pesa_rg_e_nome_cliente(tmp_path):
    gf = GestioneFascicoli(
        db_path=str(tmp_path / "fascicoli.json"),
        documents_dir=str(tmp_path / "docs"),
        archive_dir=str(tmp_path / "arch"),
    )
    fasc_match = gf.nuovo(
        titolo="RG 1025/2024 Giovannella Maria Elena",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
        nome_cliente="Giovannella Maria Elena",
        oggetto="Vendita immobili",
    )
    gf.nuovo(
        titolo="RG 1025/2024 altro fascicolo",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
        nome_cliente="Mario Rossi",
        oggetto="Opposizione",
    )

    em = EmailRicevuta(
        id="PEC-MATCH-1",
        cartella="INBOX",
        stato=StatoEmail.NON_LETTA,
        mittente="cancelleria@giustiziapec.it",
        oggetto="Esito deposito RG 1025/2024 - Giovannella Maria Elena",
        data="2026-04-20T09:15:00",
        corpo_testo="Tribunale di Palmi - procedimento RG 1025/2024 relativo a Giovannella Maria Elena.",
    )

    trovato = _trova_fascicolo_da_email(gf.tutti(), em)

    assert trovato is not None
    assert trovato.id == fasc_match.id


def test_aggiorna_esiti_da_email_popola_fasi_deposito_tramite_rg(tmp_path):
    gf = GestioneFascicoli(
        db_path=str(tmp_path / "fascicoli.json"),
        documents_dir=str(tmp_path / "docs"),
        archive_dir=str(tmp_path / "arch"),
    )
    fasc = gf.nuovo(
        titolo="RG 1025/2024",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
        oggetto="Vendita di cose immobili",
    )
    dep = gf.aggiungi_esito_deposito(
        fasc.id,
        tipo_atto="CITAZIONE",
        pec_destinatario="tribunale.palmi@giustiziapec.it",
        stato="INVIATO",
        nome_atto_principale="citazione.pdf.p7m",
    )

    ge = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    ge.aggiungi(
        EmailRicevuta(
            id="E1",
            cartella="INBOX",
            stato=StatoEmail.NON_LETTA,
            mittente="cancelleria@giustiziapec.it",
            oggetto="ACCETTAZIONE DEPOSITO TELEMATICO RG 1025/2024",
            data="2026-04-08T09:00:00",
            corpo_testo="Accettazione PEC",
            stato_pct="ACCETTATO_PEC",
        )
    )
    ge.aggiungi(
        EmailRicevuta(
            id="E2",
            cartella="INBOX",
            stato=StatoEmail.NON_LETTA,
            mittente="cancelleria@giustiziapec.it",
            oggetto="CONSEGNA DEPOSITO TELEMATICO RG 1025/2024",
            data="2026-04-08T09:05:00",
            corpo_testo="Consegna PEC",
            stato_pct="CONSEGNATO",
        )
    )
    ge.aggiungi(
        EmailRicevuta(
            id="E3",
            cartella="INBOX",
            stato=StatoEmail.NON_LETTA,
            mittente="cancelleria@giustiziapec.it",
            oggetto="WARN CONTROLLI DEPOSITO TELEMATICO RG 1025/2024",
            data="2026-04-08T09:10:00",
            corpo_testo="Anomalia controlli automatici",
            stato_pct="WARN_CONTROLLI",
        )
    )
    ge.aggiungi(
        EmailRicevuta(
            id="E4",
            cartella="INBOX",
            stato=StatoEmail.NON_LETTA,
            mittente="cancelleria@giustiziapec.it",
            oggetto="AVVISO CANCELLERIA RG 1025/2024",
            data="2026-04-08T09:20:00",
            corpo_testo="Deposito accettato dalla cancelleria",
            stato_pct="ACCETTATO_CANCELLERIA",
        )
    )

    log = aggiorna_esiti_da_email(ge, gf)
    assert log

    gf_reload = GestioneFascicoli(
        db_path=str(tmp_path / "fascicoli.json"),
        documents_dir=str(tmp_path / "docs"),
        archive_dir=str(tmp_path / "arch"),
    )
    fasc_reload = gf_reload.get(fasc.id)
    dep_reload = next(d for d in fasc_reload.depositi_pct if d.id == dep.id)
    assert dep_reload.stato == "ACCETTATO_CANCELLERIA"
    assert dep_reload.ricevuta_accettazione
    assert dep_reload.ricevuta_consegna
    assert dep_reload.ricevuta_controlli_automatici
    assert dep_reload.esito_controlli == "WARN"
    assert dep_reload.ricevuta_cancelleria


def test_aggiorna_esiti_da_email_non_marca_come_processata_email_non_abbinata(tmp_path):
    gf = GestioneFascicoli(
        db_path=str(tmp_path / "fascicoli.json"),
        documents_dir=str(tmp_path / "docs"),
        archive_dir=str(tmp_path / "arch"),
    )
    ge = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    ge.aggiungi(
        EmailRicevuta(
            id="E-NO-MATCH",
            cartella="INBOX",
            stato=StatoEmail.NON_LETTA,
            mittente="cancelleria@giustiziapec.it",
            oggetto="ACCETTAZIONE DEPOSITO TELEMATICO RG 1025/2024",
            data="2026-04-08T09:00:00",
            corpo_testo="Accettazione PEC",
            stato_pct="ACCETTATO_PEC",
        )
    )

    log = aggiorna_esiti_da_email(ge, gf)
    assert any("Nessun deposito abbinato" in row for row in log)
    assert ge.get("E-NO-MATCH").auto_registrata is False

    fasc = gf.nuovo(
        titolo="RG 1025/2024",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
        oggetto="Vendita di cose immobili",
    )
    dep = gf.aggiungi_esito_deposito(
        fasc.id,
        tipo_atto="CITAZIONE",
        pec_destinatario="tribunale.palmi@giustiziapec.it",
        stato="INVIATO",
        nome_atto_principale="citazione.pdf.p7m",
    )

    log_retry = aggiorna_esiti_da_email(ge, gf)
    assert any(dep.id in row for row in log_retry)
    assert ge.get("E-NO-MATCH").auto_registrata is True


def test_api_pec_poll_cancelleria_usa_workflow_condiviso(tmp_path, monkeypatch):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    studio_cfg = Path(cfg["STUDIO_CONFIG"])
    studio_cfg.parent.mkdir(parents=True, exist_ok=True)

    gf = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    gf.nuovo(
        titolo="RG 1025/2024",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
    )

    gs = GestioneConfigStudio(str(studio_cfg))
    config = gs.config
    config.pec = ConfigPEC(
        indirizzo="studio@example.pec.it",
        password="segreta",
        smtp_host="smtp.pec.aruba.it",
        smtp_port=465,
        imap_host="imaps.pec.aruba.it",
        imap_port=993,
        use_ssl=True,
    )
    gs.aggiorna(config)

    osservato = {}

    def _fake_sync_workflow(gestione_email, gestione_fascicoli, config_pec, **kwargs):
        osservato["indirizzo"] = config_pec.indirizzo
        osservato["state_path"] = kwargs.get("state_path", "")
        osservato["fascicolo_id"] = kwargs.get("fascicolo_id", "")
        return {
            "sync": {"nuove": 2, "pst_trovate": 2, "errore": ""},
            "auto_esiti": ["ok-1", "ok-2"],
            "poll": {"trovati": 2, "associati": 1, "duplicati": 0, "errori": 0},
        }

    monkeypatch.setattr("pct.email_client.sincronizza_pec_e_fascicoli", _fake_sync_workflow)

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        response = client.post("/api/pec/poll-cancelleria", json={"id_fascicolo": gf.tutti()[0].id}, follow_redirects=True)

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["nuove"] == 2
    assert data["esiti_aggiornati"] == 2
    assert data["report"]["associati"] == 1
    assert osservato["indirizzo"] == "studio@example.pec.it"
    assert osservato["state_path"].endswith("pec_cancelleria_state.json")
    assert osservato["fascicolo_id"] == gf.tutti()[0].id


def test_api_pec_poll_cancelleria_espone_duplicati_e_warning_sync_pubblico(tmp_path, monkeypatch):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    studio_cfg = Path(cfg["STUDIO_CONFIG"])
    studio_cfg.parent.mkdir(parents=True, exist_ok=True)

    gs = GestioneConfigStudio(str(studio_cfg))
    config = gs.config
    config.pec = ConfigPEC(
        indirizzo="studio@example.pec.it",
        password="segreta",
        smtp_host="smtp.pec.aruba.it",
        smtp_port=465,
        imap_host="imaps.pec.aruba.it",
        imap_port=993,
        use_ssl=True,
    )
    gs.aggiorna(config)

    def _fake_sync_workflow(gestione_email, gestione_fascicoli, config_pec, **kwargs):
        return {
            "sync": {"nuove": 0, "pst_trovate": 0, "errore": "Credenziali IMAP non valide"},
            "auto_esiti": [],
            "poll": {
                "trovati": 1,
                "associati": 0,
                "duplicati": 1,
                "errori": 0,
                "da_email": {"trovati": 1, "associati": 0, "duplicati": 1, "errori": 0},
                "poll_imap": {"trovati": 0, "associati": 0, "duplicati": 0, "errori": 0},
            },
        }

    monkeypatch.setattr("pct.email_client.sincronizza_pec_e_fascicoli", _fake_sync_workflow)

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        response = client.post("/api/pec/poll-cancelleria", json={}, follow_redirects=True)

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["warning"] is True
    assert data["sync_errore"] == "Sincronizzazione IMAP non completata."
    assert data["report"]["duplicati"] == 1
    assert data["messaggio"] == "Sincronizzazione PEC non completata. Verifica la configurazione e riprova."


def test_email_stats_route_restituisce_statistiche_json(tmp_path):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    ge = sql_mailbox(cfg["EMAIL_CASELLA_DB"])
    ge.aggiungi(
        EmailRicevuta(
            id="MAIL-STATS-1",
            cartella="INBOX",
            stato=StatoEmail.NON_LETTA,
            mittente="cancelleria@giustiziapec.it",
            oggetto="Comunicazione di prova",
            data="2026-04-20T09:30:00",
            corpo_testo="Test statistica.",
            stato_pct="ACCETTATO_PEC",
        )
    )

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)
        response = client.get("/email/api/stats")

    data = response.get_json()
    assert response.status_code == 200
    assert data["totale"] == 1
    assert data["non_lette"] == 1
    assert data["pst"] == 1


def test_email_sync_route_espone_warning_e_sync_errore(tmp_path, monkeypatch):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    pec_cfg = ConfigPEC(
        imap_host="imaps.pec.aruba.it",
        imap_port=993,
        indirizzo="studio@example.pec.it",
        password="segreta",
        use_ssl=True,
    )
    osservato = {}
    GestioneConfigStudio(cfg["STUDIO_CONFIG"]).aggiorna(ConfigStudio(pec=pec_cfg))

    def _fake_sync_workflow(gestione_email, gestione_fascicoli, config_pec, **kwargs):
        osservato["db_path"] = str(gestione_fascicoli.db_path)
        osservato["documents_dir"] = str(gestione_fascicoli.documents_dir)
        osservato["archive_dir"] = str(gestione_fascicoli.archive_dir)
        return {
            "sync": {
                "nuove": 0,
                "pst_trovate": 0,
                "errore": "Connessione IMAP non completata entro 15 secondi. Verifica server PEC o rete e riprova.",
            },
            "auto_esiti": [],
            "poll": {"trovati": 0, "associati": 0, "duplicati": 0, "errori": 0},
        }

    monkeypatch.setattr("pct.email_client.sincronizza_pec_e_fascicoli", _fake_sync_workflow)

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)
        response = client.post("/email/sincronizza", follow_redirects=True)

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["warning"] is True
    assert data["messaggio"] == "Sincronizzazione PEC non completata. Verifica la configurazione e riprova."
    assert data["sync_errore"] == "Sincronizzazione PEC non completata. Verifica la configurazione e riprova."
    assert "Connessione IMAP non completata entro 15 secondi" not in response.get_data(as_text=True)
    assert osservato["db_path"] == cfg["FASCICOLI_DB"]
    assert osservato["documents_dir"] == cfg["FASCICOLI_DOCS"]
    assert osservato["archive_dir"] == cfg["FASCICOLI_ARCH"]


def test_email_auto_esiti_route_usa_runtime_fascicoli_e_non_genera_warning_spurio(tmp_path, monkeypatch):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    osservato = {}

    def _fake_aggiorna_esiti(gestione_email, gestione_fascicoli):
        osservato["db_path"] = str(gestione_fascicoli.db_path)
        osservato["documents_dir"] = str(gestione_fascicoli.documents_dir)
        osservato["archive_dir"] = str(gestione_fascicoli.archive_dir)
        return []

    def _fake_aggiorna_comunicazioni(gestione_email, gestione_fascicoli):
        osservato["comm_documents_dir"] = str(gestione_fascicoli.documents_dir)
        osservato["comm_archive_dir"] = str(gestione_fascicoli.archive_dir)
        return {"trovati": 0, "associati": 0, "duplicati": 0, "errori": 0}

    monkeypatch.setattr("pct.email_client.aggiorna_esiti_da_email", _fake_aggiorna_esiti)
    monkeypatch.setattr(
        "pct.email_client.aggiorna_comunicazioni_cancelleria_da_email",
        _fake_aggiorna_comunicazioni,
    )

    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)
        response = client.post("/email/auto-esiti", follow_redirects=True)

    data = response.get_json()
    assert response.status_code == 200
    assert data["ok"] is True
    assert data["warning"] is False
    assert "Alcune comunicazioni non sono state elaborate completamente." not in data["messaggio"]
    assert osservato["db_path"] == cfg["FASCICOLI_DB"]
    assert osservato["documents_dir"] == cfg["FASCICOLI_DOCS"]
    assert osservato["archive_dir"] == cfg["FASCICOLI_ARCH"]
    assert osservato["comm_documents_dir"] == cfg["FASCICOLI_DOCS"]
    assert osservato["comm_archive_dir"] == cfg["FASCICOLI_ARCH"]


def test_sincronizza_imap_usa_timeout_e_restituisce_errore_chiaro(tmp_path, monkeypatch):
    import pct.email_client as email_runtime

    osservato = {}

    def _fake_imap_ssl(host, port, timeout=None):
        osservato["host"] = host
        osservato["port"] = port
        osservato["timeout"] = timeout
        raise TimeoutError("timed out")

    monkeypatch.setattr(email_runtime.imaplib, "IMAP4_SSL", _fake_imap_ssl)

    ge = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    report = ge.sincronizza_imap(
        imap_host="imaps.pec.aruba.it",
        imap_port=993,
        username="studio@example.pec.it",
        password="segreta",
        use_ssl=True,
        cartelle_imap=["INBOX"],
        limite=10,
    )

    assert osservato["timeout"] == 15
    assert report["nuove"] == 0
    assert "Connessione IMAP non completata entro 15 secondi" in report["errore"]


def test_sincronizza_imap_apre_circuit_breaker_dopo_errori_ripetuti(tmp_path, monkeypatch):
    import pct.email_client as email_runtime

    clear_runtime_circuit_breakers("pec_imap")
    monkeypatch.setenv("PCT_IMAP_CIRCUIT_FAILURE_THRESHOLD", "2")
    monkeypatch.setenv("PCT_IMAP_CIRCUIT_TIMEOUT", "120")

    osservato = {"chiamate": 0}

    def _fake_imap_ssl(host, port, timeout=None):
        osservato["chiamate"] += 1
        raise TimeoutError("timed out")

    monkeypatch.setattr(email_runtime.imaplib, "IMAP4_SSL", _fake_imap_ssl)

    ge = GestioneEmailRicevute(str(tmp_path / "email" / "casella.json"))
    for _ in range(2):
        report = ge.sincronizza_imap(
            imap_host="imaps.pec.aruba.it",
            imap_port=993,
            username="studio@example.pec.it",
            password="segreta",
            use_ssl=True,
            cartelle_imap=["INBOX"],
            limite=10,
        )
        assert "Connessione IMAP non completata entro 15 secondi" in report["errore"]

    third = ge.sincronizza_imap(
        imap_host="imaps.pec.aruba.it",
        imap_port=993,
        username="studio@example.pec.it",
        password="segreta",
        use_ssl=True,
        cartelle_imap=["INBOX"],
        limite=10,
    )

    assert osservato["chiamate"] == 2
    assert "temporaneamente sospesa" in third["errore"]


def test_poll_cancelleria_pec_usa_timeout_imap(tmp_path, monkeypatch):
    import pct.polling_depositi as polling_runtime

    clear_runtime_circuit_breakers("pec_imap")
    gf = GestioneFascicoli(
        db_path=str(tmp_path / "fascicoli.json"),
        documents_dir=str(tmp_path / "docs"),
        archive_dir=str(tmp_path / "arch"),
    )
    gf.nuovo(
        titolo="RG 1025/2024",
        tipo=TipoFascicolo.CIVILE,
        tribunale="Tribunale di Palmi",
        numero_rg="1025",
        anno_rg=2024,
        oggetto="Vendita immobili",
    )

    osservato = {}

    def _fake_imap_ssl(host, port, timeout=None):
        osservato["timeout"] = timeout
        raise TimeoutError("timed out")

    monkeypatch.setattr(polling_runtime.imaplib, "IMAP4_SSL", _fake_imap_ssl)

    report = polling_runtime.poll_cancelleria_pec(
        gf=gf,
        config_pec=SimpleNamespace(
            imap_host="imaps.pec.aruba.it",
            imap_port=993,
            indirizzo="studio@example.pec.it",
            password="segreta",
        ),
        state_path=str(tmp_path / "pec_cancelleria_state.json"),
    )

    assert osservato["timeout"] == 15
    assert report == {"trovati": 0, "associati": 0, "duplicati": 0, "errori": 1}


def test_poll_cancelleria_pec_apre_la_casella_in_sola_lettura(tmp_path, monkeypatch):
    """Il FETCH (RFC822) su casella aperta in scrittura segnerebbe come lette le PEC dello studio sul server."""
    import pct.polling_depositi as polling_runtime

    clear_runtime_circuit_breakers("pec_imap")
    gf = GestioneFascicoli(
        db_path=str(tmp_path / "fascicoli.json"),
        documents_dir=str(tmp_path / "docs"),
        archive_dir=str(tmp_path / "arch"),
    )
    gf.nuovo(titolo="RG 1025/2024", tipo=TipoFascicolo.CIVILE, tribunale="Tribunale di Palmi", numero_rg="1025",
             anno_rg=2024, oggetto="Vendita immobili")
    aperture = []

    class _Casella:
        def __init__(self, *_args, **_kwargs):
            pass

        def login(self, *_args):
            return "OK", []

        def select(self, mailbox, readonly=False):
            aperture.append((mailbox, readonly))
            return "OK", [b"0"]

        def uid(self, *_args):
            return "OK", [b""]

        def logout(self):
            return "BYE", []

    monkeypatch.setattr(polling_runtime.imaplib, "IMAP4_SSL", _Casella)
    polling_runtime.poll_cancelleria_pec(
        gf=gf,
        config_pec=SimpleNamespace(imap_host="imaps.pec.aruba.it", imap_port=993, indirizzo="studio@example.pec.it",
                                   password="segreta"),
        state_path=str(tmp_path / "pec_cancelleria_state.json"),
    )
    assert aperture == [("INBOX", True)]


def test_giro_senza_posta_nuova_non_riscrive_la_casella(tmp_path, monkeypatch):
    """8080, 23/11/2026: la posta ordinaria (3.795 messaggi, 99 MB) superava i 240 s del giro perché ogni giro
    confrontava e riscriveva tutto il catalogo anche senza posta nuova. Si leggono e si salvano solo i nuovi."""
    import pct.email_client as email_runtime

    msg = EmailMessage()
    msg["From"] = "cliente@example.it"
    msg["To"] = "studio@example.it"
    msg["Subject"] = "Documenti per la causa"
    msg["Message-ID"] = "<nuovo@example.test>"
    msg["Date"] = "Mon, 23 Nov 2026 10:00:00 +0100"
    msg.set_content("Le invio i documenti richiesti.")
    raw = msg.as_bytes()
    ge = GestioneEmailRicevute(str(tmp_path / "email" / "ordinaria.json"))
    ge.aggiungi(EmailRicevuta(id="MAIL-STORICA", cartella=CartellaEmail.INBOX, stato=StatoEmail.LETTA,
                              mittente="altro@example.it", oggetto="Storica", data="2026-11-01T10:00:00+01:00",
                              corpo_testo="Testo.", uid_imap="INBOX:UID:7", message_id="<storica@example.test>"))
    server = {"uid": [b"7"], "fetch": []}

    class _FakeIMAP:
        def login(self, username, password):
            return "OK", []

        def select(self, mailbox, readonly=True):
            return "OK", [b"1"]

        def uid(self, command, *args):
            if command == "SEARCH":
                return "OK", [b" ".join(server["uid"])]
            if command == "FETCH":
                server["fetch"].append(args[0])
                return "OK", [(args[0].encode() + b" (RFC822)", raw)]
            return "NO", []

        def logout(self):
            return "OK", []

    monkeypatch.setattr(email_runtime.imaplib, "IMAP4_SSL", lambda *a, **k: _FakeIMAP())
    salvataggi = []
    originale = ge._salva
    monkeypatch.setattr(ge, "_salva", lambda: salvataggi.append(1) or originale())

    def giro():
        return ge.sincronizza_imap(imap_host="imap.example.it", imap_port=993, username="studio@example.it",
                                   password="x", cartelle_imap=["INBOX"], limite=25, incremental_only=True)

    vuoto = giro()
    assert vuoto["nuove"] == 0 and server["fetch"] == [] and salvataggi == [] and vuoto["salvato"] is False
    server["uid"].append(b"8")
    nuovo = giro()
    assert nuovo["nuove"] == 1 and server["fetch"] == ["8"] and salvataggi == [1] and nuovo["salvato"] is True
    # Il giro dopo: nulla di nuovo, nessuna lettura e nessun salvataggio.
    di_nuovo = giro()
    assert di_nuovo["nuove"] == 0 and server["fetch"] == ["8"] and salvataggi == [1]


def test_pulizia_dei_circuiti_imap_comprende_quelli_delle_caselle():
    """Il circuito di una casella aperto da un test precedente (due errori, 60 s) bloccava il collegamento del test
    dopo, secondo l'ordine e i tempi: «pec_imap» pulisce anche «pec_imap:<casella>»."""
    from pct.imap_runtime import get_imap_circuit_breaker, run_imap_runtime_operation
    from pct.runtime_resilience import clear_runtime_circuit_breakers, runtime_circuit_breaker_snapshots

    account = ("imaps.example.test", 993, "studio@example.test")
    for _ in range(3):
        try:
            run_imap_runtime_operation(lambda: (_ for _ in ()).throw(OSError("rete")), account=account)
        except Exception:
            pass
    assert get_imap_circuit_breaker(account=account).snapshot()["open"] is True
    clear_runtime_circuit_breakers("pec_imap")
    assert not [k for k in runtime_circuit_breaker_snapshots() if k.startswith("pec_imap:")]
    assert get_imap_circuit_breaker(account=account).snapshot()["open"] is False


def test_lex_ricerca_pec_per_testo_cartella_allegati_e_periodo(tmp_path):
    import json
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    pec = sql_mailbox(cfg["EMAIL_CASELLA_DB"])
    allegati = [{"nome": "atto.pdf", "size": 20, "mime": "application/pdf"}]
    for ident, titolo, cartella, data, files in (
        ("OK", "Atto corrispondente", CartellaEmail.INBOX, "2026-12-03T09:00:00", allegati),
        ("FUORI", "Atto fuori periodo", CartellaEmail.INBOX, "2026-11-03T09:00:00", allegati),
        ("INVIATI", "Atto in altra cartella", CartellaEmail.INVIATI, "2026-12-03T09:00:00", allegati),
        ("NESSUNO", "Atto senza allegati", CartellaEmail.INBOX, "2026-12-03T09:00:00", []),
    ):
        pec.aggiungi(EmailRicevuta(
            id=ident, oggetto=titolo, cartella=cartella, data=data,
            allegati=files, corpo_testo="Documento depositato", stato=StatoEmail.NON_LETTA,
        ))

    pec.aggiungi(EmailRicevuta(
        id="LETTA", oggetto="Atto già letto", cartella=CartellaEmail.INBOX, data="2026-12-03T10:00:00",
        allegati=allegati, corpo_testo="Documento depositato", stato=StatoEmail.LETTA,
    ))
    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)
        risposta = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": (
            'Cerca PEC per testo “Documento depositato” non lette cartella ricevute con allegati dal 2026-12-01 al 2026-12-03'
        )}]})
        assert risposta.status_code == 200
        evento = next(riga for riga in risposta.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
        payload = json.loads(evento[6:])["payload"]
        assert payload["query_type"] == "ricerca_email"
        assert "Messaggi trovati nella casella PEC 1" in payload["answer"]
        schede = payload["lex_unified_chat"]["renderer_blocks"]
        assert [scheda["title"] for scheda in schede if scheda["type"] == "client_card"] == ["Atto corrispondente"]
        assert pec.get("OK").stato == StatoEmail.NON_LETTA
        proposta = client.post("/api/assistente/chat", json={"messages": [
            {"role": "user", "content": schede[0]["actions"][0]["prompt"]},
        ]})
        evento = next(riga for riga in proposta.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
        conferma = json.loads(evento[6:])["payload"]["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        assert pec.get("OK").stato == StatoEmail.NON_LETTA
        esito = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": conferma}]})
        assert esito.status_code == 200
        evento = next(riga for riga in esito.get_data(as_text=True).splitlines() if riga.startswith("data: {"))
        assert json.loads(evento[6:])["payload"]["query_type"] == "operazioni_multiple_posta"
        pec = sql_mailbox(cfg["EMAIL_CASELLA_DB"])
        assert pec.get("OK").stato == StatoEmail.LETTA
        assert pec.get("NESSUNO").stato == StatoEmail.NON_LETTA


def test_pec_download_nome_mime_su_due_righe(tmp_path):
    from web.app import create_app

    cfg = _cfg_web(tmp_path)
    ge = sql_mailbox(cfg["EMAIL_CASELLA_DB"])
    ge.aggiungi(EmailRicevuta(
        id="MAIL-FOLD", cartella="INBOX", stato=StatoEmail.LETTA,
        mittente="tribunale@example.test", oggetto="Allegato PEC", data="2026-12-12T13:38:00",
        allegati=[{"nome": "Comparsa\r\n\tconclusionale.pdf.p7m.zip",
                   "mime": "application/zip", "percorso_rel": "MAIL-FOLD/atto.zip",
                   "nome_file": "atto.zip"}],
    ))
    path = Path(cfg["EMAIL_CASELLA_DB"]).parent / "allegati" / "MAIL-FOLD" / "atto.zip"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"PK\x03\x04contenuto")
    app = create_app(cfg)
    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)
        response = client.get("/email/messaggio/MAIL-FOLD/allegato/0?download=1")
        assert response.status_code == 200
        assert response.data == path.read_bytes()
        assert response.headers["Content-Disposition"] == 'attachment; filename="Comparsa conclusionale.pdf.p7m.zip"'
