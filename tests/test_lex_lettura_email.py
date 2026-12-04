from types import SimpleNamespace

from flask import Flask, g

from lex.http_lettura_email import lettura_email_http_payload


def test_lettura_email_esige_un_riferimento_esplicito():
    assert lettura_email_http_payload("Mostrami la PEC ricevuta") is None
    assert lettura_email_http_payload("Mostrami le PEC del fascicolo RG 123/2026") is None


def test_lettura_email_rifiuta_utente_senza_permesso():
    app = Flask(__name__)
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda _: False)
        result = lettura_email_http_payload("Leggi /email/messaggio/pec-riservata")
    assert "non consente di leggere le comunicazioni" in str(result)
    assert "lex_unified_chat" not in result


def test_lettura_email_non_usa_config_globale_in_app_multi_studio(monkeypatch):
    from web.services import react_email_bridge

    def lettura_inattesa(**kwargs):
        raise AssertionError("Il lettore non deve accedere alla casella globale")

    monkeypatch.setattr(react_email_bridge, "build_react_email_detail_payload", lettura_inattesa)
    app = Flask(__name__)
    app.config.update(MULTI_TENANT=True, EMAIL_ORDINARIA_DB="/data/email/ordinaria.json")
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda key: key == "messaggi.leggi")
        result = lettura_email_http_payload("Leggi l’email ordinaria id riservata")
    assert "casella dello studio attivo non è disponibile" in str(result)


def test_paginazione_lettura_conserva_casella_e_messaggio(monkeypatch):
    from lex.http_lettura_email import _CARATTERI_PER_PAGINA

    monkeypatch.setattr("web.services.tenant_paths.tenant_data_path", lambda key, **_: key)

    def dettaglio(**opzioni):
        assert opzioni["db_path"] == "EMAIL_ORDINARIA_DB"
        assert opzioni["id_email"] == "condiviso"
        return {
            "item": {"subject": "Titolo", "detailHref": "/email-ordinaria/messaggio/condiviso"},
            "attachments": [], "bodyText": "a" * _CARATTERI_PER_PAGINA + "Ultima pagina",
            "bodyCompletenessLabel": "Completo",
        }

    monkeypatch.setattr("web.services.react_email_bridge.build_react_email_detail_payload", dettaglio)
    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda key: key == "messaggi.leggi")
        prima = lettura_email_http_payload("Leggi l’email ordinaria ID condiviso")
        azioni = prima["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        seconda = lettura_email_http_payload(azioni[-1]["prompt"])
        assert seconda["lex_unified_chat"]["renderer_blocks"][1]["text"] == "Ultima pagina"
        assert seconda["lex_unified_chat"]["renderer_blocks"][-1]["items"][-1]["label"] == "Pagina precedente"


def test_prompt_fonte_di_audit_usa_solo_riferimenti_locali_univoci():
    from lex.http_lettura_email import prompt_fonti_pec_audit

    assert prompt_fonti_pec_audit("/email/?audit_id=email%3A123") == "Leggi la PEC da audit ID email:123"
    assert prompt_fonti_pec_audit("/api/v1/ui/email/source/email%3A123?name=ricevuta.eml") == (
        "Leggi la PEC da audit ID email:123"
    )
    assert not prompt_fonti_pec_audit("//example.test/email/?audit_id=pec_123")
    assert not prompt_fonti_pec_audit("/email/?audit_id=pec_123&pec_audit=pec_456")
    assert not prompt_fonti_pec_audit("/api/v1/ui/email/source/pec_123%2Faltro")


def test_lex_legge_mailbox_sql_nativa_con_lo_stesso_id_nei_due_canali(tmp_path):
    import json
    from email.message import EmailMessage
    from hashlib import sha256

    from pct.pec_pipeline import PecAuditRepository

    from pct.storage import StudioDB
    from pct.tenant import StudioLegale
    from web.blueprints.api_v1_react import api_v1_react
    from web.blueprints.pec_pipeline_api import pec_pipeline_api
    from web.services.email_storage_runtime import create_email_mailbox

    studio = StudioLegale(slug="mailbox-controllata", db_config={"mode": "SQLITE"})
    base = tmp_path / "tenants" / studio.slug
    base.mkdir(parents=True)
    registro = tmp_path / "tenants.json"
    registro.write_text(json.dumps({studio.slug: studio.to_dict()}), encoding="utf-8")
    percorso_database = str(base / "studio.db")
    StudioDB.get(percorso_database)
    directory = base / "email"
    ordinaria, pec = directory / "ordinaria.json", directory / "casella.json"
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="solo-test", MULTI_TENANT=True, TENANTS_REGISTRY=str(registro))
    app.register_blueprint(api_v1_react)
    app.register_blueprint(pec_pipeline_api)

    @app.before_request
    def imposta_studio_controllato():
        g.tenant = studio
        g.utente_corrente = SimpleNamespace(id="qa", tenant_slug=studio.slug, ha_permesso=lambda permesso: permesso == "messaggi.leggi")
        g.data_paths = {
            "EMAIL_ORDINARIA_DB": str(ordinaria), "EMAIL_CASELLA_DB": str(pec),
            "CLIENTI_DB": str(base / "clienti" / "anagrafica.json"),
            "FASCICOLI_DB": str(base / "fascicoli" / "fascicoli.json"),
            "FASCICOLI_DOCS": str(base / "fascicoli" / "documenti"),
            "SCADENZIARIO_DB": str(base / "scadenze" / "scadenze.json"),
            "AGENDA_DB": str(base / "agenda" / "appuntamenti.json"),
        }

    @app.post("/lettura-collaudo")
    def leggi():
        from flask import request

        return lettura_email_http_payload(request.get_json()["question"])

    testo = "Contenuto ordinario verificato. " * 480 + "Fine della comunicazione."
    originale = b"Allegato esatto della posta ordinaria."
    try:
        with app.test_request_context():
            imposta_studio_controllato()
            for percorso, titolo, corpo in ((ordinaria, "Contenuto ordinario", testo),
                                            (pec, "Contenuto riservato PEC", "Testo del canale certificato.")):
                mailbox = create_email_mailbox(percorso)
                mailbox.repository.load()
                allegati = []
                if percorso == ordinaria:
                    mailbox.attachments_dir.mkdir(parents=True, exist_ok=True)
                    (mailbox.attachments_dir / "documento.txt").write_bytes(originale)
                    allegati = [{"nome": "documento.txt", "percorso_rel": "documento.txt"}, {"nome": "assente.txt"}]
                mailbox.repository.save({"stesso-id": {
                    "id": "stesso-id", "cartella": "INBOX", "stato": "NON_LETTA", "oggetto": titolo,
                    "mittente": "segreteria@example.test", "corpo_testo": corpo, "allegati": allegati,
                    "data": "2026-11-19T10:00:00+00:00",
                }}, actor_key="qa")
                if percorso == ordinaria:
                    assert mailbox.leggi_allegato(mailbox.get_readonly("stesso-id"), 0) == originale

        audit_db = directory / "pec_audit.sqlite"
        audit = PecAuditRepository(audit_db, tenant_id=studio.slug)
        email = EmailMessage()
        email["From"], email["To"] = "mittente@example.test", "studio@example.test"
        email["Subject"] = "Registro PEC di collaudo"
        email.set_content("Testo ricostruito dal MIME di collaudo.")
        duplicati = [b"Prima versione allegata", b"Seconda versione allegata"]
        for contenuto in duplicati:
            email.add_attachment(contenuto, maintype="application", subtype="octet-stream", filename="omonimo.dat")
        raw = email.as_bytes()
        audit_id = audit.ingest_mime(raw, account_email="studio@example.test", folder="INBOX", imap_uid="qa-1")["id"]
        audit.run_pending_jobs(limit=8, actor="qa")

        with app.test_client() as client:
            def lex(comando):
                esito = client.post("/lettura-collaudo", json={"question": comando})
                assert esito.status_code == 200
                return esito.get_json()

            def blocchi(esito):
                return esito["lex_unified_chat"]["renderer_blocks"]

            comando = "  Leggi l’email\tordinaria  ID stesso-id ?  "
            prima = lex(comando)
            scheda, pagina, azioni = blocchi(prima)
            nativa = client.get("/api/v1/ui/email-ordinaria/messaggio/stesso-id")
            assert nativa.status_code == 200
            nativa = nativa.get_json()
            assert scheda["title"] == nativa["item"]["subject"]
            assert {"label": "Allegato da recuperare", "value": "assente.txt"} in scheda["fields"]
            assert azioni["items"][1]["href"] == nativa["attachments"][0]["viewHref"]
            assert azioni["items"][1]["href"].startswith("/email-ordinaria/messaggio/stesso-id/")
            segue = next(azione["prompt"] for azione in azioni["items"] if azione["label"] == "Pagina successiva")
            _, ultima, _ = blocchi(lex(segue))
            assert pagina["text"] + ultima["text"] == nativa["bodyText"]
            assert "Fine della comunicazione." in nativa["bodyText"]
            assert nativa["bodyText"].endswith(originale.decode("utf-8"))
            assert "non ho trovato" in lex("Leggi l’email ordinaria ID inesistente")["answer"].casefold()
            certificata = blocchi(lex("Leggi la PEC ID stesso-id"))
            assert certificata[0]["title"] == "Contenuto riservato PEC"
            assert certificata[1]["text"] == "Testo del canale certificato."
            assert "Testo del canale certificato" not in repr(prima)

            audit_scheda, audit_pagina, audit_azioni = blocchi(lex(f"Leggi la PEC da audit ID {audit_id}"))
            assert audit_scheda["title"] == email["Subject"]
            assert "Testo ricostruito dal MIME di collaudo" in audit_pagina["text"]
            assert "non trovata" in lex("Leggi la PEC da audit ID pec-inesistente")["answer"]
            link_mime = next(azione["href"] for azione in audit_azioni["items"] if "MIME originale" in azione["label"])
            originale_mime = client.get(link_mime)
            assert originale_mime.data == raw
            assert originale_mime.headers["X-IUSENTRA-MIME-SHA256"] == sha256(raw).hexdigest()
            collegamenti = [azione["href"] for azione in audit_azioni["items"] if "omonimo.dat" in azione["label"]]
            assert [client.get(url).data for url in collegamenti] == duplicati
            assert all(client.get(url.split("?", 1)[0] + "?impronta=" + "0" * 64).status_code == 404 for url in collegamenti)
    finally:
        StudioDB.invalidate(percorso_database)
