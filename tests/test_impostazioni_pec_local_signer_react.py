from pathlib import Path

from pct.config_studio import GestioneConfigStudio
from tests.test_web_bootstrap import _cfg_web, _write_studio_config
from web.app import create_app


def _app(tmp_path: Path):
    _write_studio_config(tmp_path / "config" / "studio.json")
    app = create_app(_cfg_web(tmp_path))
    app.config["API_KEY"] = "react-test-key"
    return app


def test_react_pec_test_usa_local_signer_ma_composizione_usa_canale_pec_dedicato():
    actions = Path("frontend/src/features/impostazioni/components/SettingsActions.tsx").read_text(encoding="utf-8")
    local_signer = Path("frontend/src/features/impostazioni/localSigner.ts").read_text(encoding="utf-8")
    guard = Path("web/static/js/react-pec-local-signer-guard.js").read_text(encoding="utf-8")
    shell = Path("web/templates/react_shell.html").read_text(encoding="utf-8")
    compose = Path("frontend/src/components/EmailPecPage.tsx").read_text(encoding="utf-8")

    assert "testPecSmtpViaLocalSigner" in actions
    assert "onTest('pec-smtp'" not in actions
    assert 'onTest("pec-smtp"' not in actions
    assert "/pec/smtp/test" in local_signer
    assert "/impostazioni/pec/local-smtp-payload" in local_signer
    assert "username: text(values.username, text(values.indirizzo))" in local_signer
    assert "viene inviata solo al Local Signer" in local_signer
    assert "/api/v1/ui/impostazioni/test/pec-smtp" in guard
    assert "/pec/smtp/test" in guard
    assert "iusentra-local-signer://restart" in guard
    assert "/impostazioni/pec/local-smtp-payload" in guard
    assert "username: text(values.username, values.indirizzo)" in guard
    assert "react-pec-local-signer-guard.js" in shell
    assert "/pec/send" not in compose
    assert "submitPecViaLocalSigner" not in compose
    assert "Invio PEC in corso" in compose
    assert "OfficePecLookupPanel" in compose


def test_api_react_pec_smtp_non_esegue_verifica_sul_server(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()

    response = client.post(
        "/api/v1/ui/impostazioni/test/pec-smtp",
        json={
            "indirizzo": "studio@pec.example.it",
            "password": "segreta",
            "smtp_host": "smtp.pec.example.it",
            "smtp_port": 465,
            "use_ssl": True,
        },
        headers={"X-API-Key": "react-test-key"},
    )

    payload = response.get_json()
    assert response.status_code == 200
    assert payload["ok"] is False
    assert payload["local_signer_required"] is True
    assert "PC in uso" in payload["message"]
    assert "Local Signer" in payload["message"]


def test_api_react_pec_salva_username_smtp_separato(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()

    response = client.post(
        "/api/v1/ui/impostazioni/pec",
        json={
            "indirizzo": "studio@pec.example.it",
            "username": "login-provider-pec",
            "password": "segreta",
            "smtp_host": "smtp.pec.example.it",
            "smtp_port": 465,
            "imap_host": "imap.pec.example.it",
            "imap_port": 993,
            "use_ssl": True,
        },
        headers={"X-API-Key": "react-test-key"},
    )

    assert response.status_code == 200
    assert response.get_json()["ok"] is True
    saved = GestioneConfigStudio(str(tmp_path / "config" / "studio.json")).config
    assert saved.pec.indirizzo == "studio@pec.example.it"
    assert saved.pec.username == "login-provider-pec"


def test_lex_parametri_posta_rispecchiano_configurazione_nativa_e_conferma(tmp_path, monkeypatch):
    from pct.auth import Utente
    from tests.test_applicazioni import _crea_operatore, _login
    from web.services import react_impostazioni_bridge

    app = _app(tmp_path)
    _crea_operatore(app)
    with app.test_client() as client:
        _login(client)
        api = "/api/v1/ui/impostazioni/"
        pec = {
            "indirizzo": "studio@pec.example.test", "username": "profilo-pec", "password": "solo-collaudo-pec",
            "smtp_host": "smtp.example.test", "smtp_port": 465, "imap_host": "imap.example.test", "imap_port": 993,
        }
        risposta = client.post(api + "pec", json=pec, headers={"X-API-Key": "react-test-key"})
        assert risposta.get_json()["ok"] is True

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        def scheda(payload):
            return payload["lex_unified_chat"]["renderer_blocks"][0]

        def conferma(domanda):
            azione = scheda(lex(domanda))["actions"][0]
            assert azione["requires_confirmation"]
            return azione["prompt"]

        lettura = lex("Mostra la configurazione della PEC")
        assert "solo-collaudo-pec" not in repr(lettura)
        assert {"label": "Password", "value": "Salvata"} in scheda(lettura)["fields"]
        assert {"label": "Nome utente", "value": "profilo-pec"} in scheda(lettura)["fields"]
        assert {"label": "Porta IMAP", "value": "993"} in scheda(lettura)["fields"]
        assert scheda(lex("Apri le impostazioni PEC"))["actions"][0]["href"] == "/impostazioni?tab=pec"
        assert "modulo riservato" in lex("Modifica la password della PEC a “solo-valore-di-prova”")["answer"]

        prova = lex("Verifica invio PEC")
        assert {"label": "Esito", "value": "Richiede Local Signer"} in scheda(prova)["fields"]
        assert "ricezione IMAP" in lex("Verifica la connessione PEC")["answer"]
        assert "invio SMTP oppure ricezione IMAP" in lex("Verifica invio PEC IMAP")["answer"]

        chiamate = []

        def test_connessione(operazione, parametri):
            chiamate.append((operazione, parametri))
            return {"ok": operazione == "smtp"}

        monkeypatch.setattr(react_impostazioni_bridge, "run_react_impostazioni_test", test_connessione)
        assert "ha verificato la connessione" in lex("Verifica SMTP")["answer"]
        assert "non è riuscito" in lex("Verifica ricezione PEC")["answer"]
        assert chiamate == [("smtp", {}), ("pec-imap", {})]

        permesso = Utente.ha_permesso
        with monkeypatch.context() as limitato:
            limitato.setattr(Utente, "ha_permesso", lambda utente, chiave: chiave != "admin.configura" and permesso(utente, chiave))
            assert "non consente di configurare o verificare" in lex("Verifica SMTP")["answer"]
            assert "non consente di modificare" in lex("Modifica la porta invio della PEC a “25”")["answer"]
        assert chiamate == [("smtp", {}), ("pec-imap", {})]

        assert "porta intera" in lex("Modifica la porta invio della PEC a “0”")["answer"]
        assert "indirizzo email valido" in lex("Modifica l’indirizzo della PEC a “senza indirizzo”")["answer"]
        assert "nome del server" in lex("Aggiorna il server SMTP della PEC a “https://server.example.test/pagina”")["answer"]
        assert "«sì» o «no»" in lex("Imposta SSL della PEC a “forse”")["answer"]

        comando = "Modifica la porta invio della PEC a “587”"
        superata = conferma(comando)
        cambiata = client.post(api + "pec", json={"smtp_port": 25}, headers={"X-API-Key": "react-test-key"})
        assert cambiata.get_json()["ok"] is True
        assert "cambiati" in lex(superata)["answer"]
        confermata = conferma(comando)
        assert scheda(lex(confermata))["title"] == "Parametri salvati"
        assert "non è più valida" in lex(confermata)["answer"]
        assert {"label": "Porta SMTP", "value": "587"} in scheda(lex("Mostra la configurazione della PEC"))["fields"]
        assert "solo-collaudo-pec" not in repr(lex("Mostra la configurazione della PEC"))
        assert "Email ordinaria" in scheda(lex("Mostra la configurazione della posta elettronica ordinaria"))["title"]
