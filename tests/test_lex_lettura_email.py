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
