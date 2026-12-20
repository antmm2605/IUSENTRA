"""Credenziali delle caselle PEC ed email: solo con il permesso dedicato o a chi configura lo studio.

Le rotte ``/impostazioni/pec/local-smtp-payload`` e ``/impostazioni/smtp/local-smtp-payload``
restituiscono la password in chiaro per il Local Signer; le verifiche ``/impostazioni/test/*``
la usano verso un server indicato nella richiesta. Chi non ha ``messaggi.credenziali_caselle``
(profili Avvocato, Collaboratore e Segreteria, revocabile al singolo utente), ``admin.configura``
o ``telematico.configura`` riceve 403 con un messaggio chiaro. Base: art. 32 GDPR, art. 2-quaterdecies D.Lgs. 196/2003.
"""

from __future__ import annotations

import pytest

from pct.auth import PERMESSI, RuoloUtente
from pct.config_studio import ConfigPEC, ConfigSMTP, ConfigStudio, GestioneConfigStudio
from tests.test_topbar_operational_api import _cfg_web, _create_user, _login
from web.app import create_app
from web.services.permessi_route import PERMESSI_CREDENZIALI_CASELLE

JSON = {"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"}

ROTTE_PASSWORD = ("/impostazioni/pec/local-smtp-payload", "/impostazioni/smtp/local-smtp-payload")
ROTTE_VERIFICA = (
    "/impostazioni/test/pec-smtp",
    "/impostazioni/test/pec-imap",
    "/impostazioni/test/smtp",
    "/impostazioni/test/smtp-imap",
    "/impostazioni/test/whatsapp",
    "/api/v1/ui/impostazioni/test/pec-imap",
)


@pytest.fixture()
def studio(tmp_path):
    app = create_app(_cfg_web(tmp_path))
    GestioneConfigStudio(config_path=app.config["STUDIO_CONFIG"]).aggiorna(
        ConfigStudio(
            pec=ConfigPEC(
                indirizzo="studio@pec.example.it", password="segreta-pec",
                smtp_host="smtp.pec.example.it", smtp_port=465, use_ssl=True,
            ),
            smtp=ConfigSMTP(
                host="smtp.example.it", port=587, username="studio@example.it",
                password="segreta-email", from_address="studio@example.it",
            ),
        )
    )
    _create_user(app, "admin2", "Admin12345!")
    _create_user(app, "avvocato", "Avvocato123!", ruolo=RuoloUtente.AVVOCATO)
    _create_user(app, "praticante", "Pratica123!", ruolo=RuoloUtente.PRATICANTE)
    _create_user(app, "contabile", "Contabile123!", ruolo=RuoloUtente.CONTABILE)
    _create_user(app, "segretaria", "Segreta123!", ruolo=RuoloUtente.SEGRETERIA)
    _create_user(app, "segretaria_revocata", "Segreta123!", ruolo=RuoloUtente.SEGRETERIA,
                 permessi_negati=["messaggi.credenziali_caselle"])
    return app


@pytest.mark.parametrize("utente,password", [("praticante", "Pratica123!"), ("contabile", "Contabile123!"),
                                             ("segretaria_revocata", "Segreta123!")])
def test_senza_permesso_le_password_non_escono(studio, utente, password):
    client = studio.test_client()
    _login(client, utente, password)
    for rotta in ROTTE_PASSWORD:
        risposta = client.post(rotta, json={}, headers=JSON)
        assert risposta.status_code == 403, rotta
        corpo = risposta.get_json()
        assert corpo["ok"] is False
        assert "«Usa la password della PEC e della posta dello studio»" in corpo["messaggio"]
        assert "segreta" not in risposta.get_data(as_text=True)


@pytest.mark.parametrize("utente,password", [("praticante", "Pratica123!"), ("contabile", "Contabile123!")])
def test_senza_permesso_le_verifiche_non_usano_le_password(studio, utente, password, monkeypatch):
    import pct.config_studio as config_studio

    chiamate = []
    for nome in ("test_pec_smtp", "test_pec_imap", "test_smtp_email", "test_smtp_imap", "test_whatsapp"):
        monkeypatch.setattr(config_studio, nome, lambda *a, _n=nome, **kw: chiamate.append(_n) or {"ok": True})
    client = studio.test_client()
    _login(client, utente, password)
    for rotta in ROTTE_VERIFICA:
        risposta = client.post(rotta, json={"smtp_host": "smtp.altrove.example", "imap_host": "imap.altrove.example"}, headers=JSON)
        assert risposta.status_code == 403, rotta
        assert "«Usa la password della PEC" in risposta.get_json()["messaggio"]
    assert chiamate == []


@pytest.mark.parametrize("utente,password", [("avvocato", "Avvocato123!"), ("admin2", "Admin12345!"),
                                             ("segretaria", "Segreta123!")])
def test_con_permesso_la_password_arriva_al_local_signer(studio, utente, password):
    client = studio.test_client()
    _login(client, utente, password)
    pec = client.post("/impostazioni/pec/local-smtp-payload", json={}, headers=JSON)
    assert pec.status_code == 200
    assert pec.get_json()["payload"]["password"] == "segreta-pec"
    email = client.post("/impostazioni/smtp/local-smtp-payload", json={}, headers=JSON)
    assert email.status_code == 200
    assert email.get_json()["payload"]["password"] == "segreta-email"


def test_con_permesso_la_verifica_imap_parte(studio, monkeypatch):
    import pct.config_studio as config_studio

    monkeypatch.setattr(config_studio, "test_pec_imap", lambda pec: {"ok": True, "message": "IMAP raggiungibile."})
    client = studio.test_client()
    _login(client, "admin2", "Admin12345!")
    assert client.post("/impostazioni/test/pec-imap", json={}, headers=JSON).get_json()["ok"] is True
    assert client.post("/api/v1/ui/impostazioni/test/pec-imap", json={}, headers=JSON).status_code == 200


def test_profili_predefiniti_deposito_e_scritture_riservate():
    # Il collaboratore prepara il deposito ma non lo invia.
    collaboratore = set(PERMESSI[RuoloUtente.COLLABORATORE])
    assert "telematico.valida" in collaboratore
    assert "telematico.deposita" not in collaboratore
    # Il praticante non modifica modelli dello studio né schede delle sentenze (servono
    # ``fascicoli.scrivi`` o ``admin.configura``, verificato in test_permessi_scritture_studio).
    praticante = set(PERMESSI[RuoloUtente.PRATICANTE])
    assert not praticante & {"fascicoli.scrivi", "admin.configura"}
    # Il praticante e il contabile non ricevono le credenziali delle caselle.
    assert not praticante & set(PERMESSI_CREDENZIALI_CASELLE)
    assert not set(PERMESSI[RuoloUtente.CONTABILE]) & set(PERMESSI_CREDENZIALI_CASELLE)


def _verifiche_imap_finte(monkeypatch) -> list[str]:
    import pct.config_studio as config_studio

    server = []
    monkeypatch.setattr(config_studio, "test_pec_imap", lambda pec: server.append(pec.imap_host) or {"ok": True, "messaggio": "IMAP raggiungibile."})
    return server


ROTTE_IMAP = ("/impostazioni/test/pec-imap", "/api/v1/ui/impostazioni/test/pec-imap")


def test_deposito_con_server_diverso_non_usa_la_password(studio, monkeypatch):
    server = _verifiche_imap_finte(monkeypatch)
    client = studio.test_client()
    _login(client, "avvocato", "Avvocato123!")
    for rotta in ROTTE_IMAP:
        for richiesta in ({"imap_host": "imap.altrove.example"}, {"imap_port": 1993}, {"username": "altro"}, {"use_ssl": False}):
            risposta = client.post(rotta, json=richiesta, headers=JSON)
            assert risposta.status_code == 403, (rotta, richiesta)
            assert "diversi da quelli salvati" in risposta.get_json()["message"]
    # Anche la verifica SMTP ordinaria del modulo classico rifiuta un server diverso.
    smtp = client.post("/impostazioni/test/smtp", json={"host": "smtp.altrove.example"}, headers=JSON)
    assert smtp.status_code == 403
    assert server == []


def test_deposito_con_parametri_salvati_puo_provare(studio, monkeypatch):
    server = _verifiche_imap_finte(monkeypatch)
    salvato = GestioneConfigStudio(config_path=studio.config["STUDIO_CONFIG"]).config.pec
    client = studio.test_client()
    _login(client, "avvocato", "Avvocato123!")
    for rotta in ROTTE_IMAP:
        assert client.post(rotta, json={}, headers=JSON).status_code == 200
        stessi = {"imap_host": salvato.imap_host, "imap_port": str(salvato.imap_port), "use_ssl": salvato.use_ssl}
        assert client.post(rotta, json=stessi, headers=JSON).status_code == 200
    assert server == [salvato.imap_host] * 4


def test_chi_configura_puo_provare_un_server_diverso(studio, monkeypatch):
    server = _verifiche_imap_finte(monkeypatch)
    client = studio.test_client()
    _login(client, "admin2", "Admin12345!")
    for rotta in ROTTE_IMAP:
        risposta = client.post(rotta, json={"imap_host": "imap.nuovo.example"}, headers=JSON)
        assert risposta.status_code == 200
    assert server == ["imap.nuovo.example"] * 2


def test_sicurezza_ambigua_conta_come_cambiata(studio, monkeypatch):
    """SSL salvato acceso: «sì», campo vuoto o testi non riconosciuti non devono passare come «uguale»."""
    server = _verifiche_imap_finte(monkeypatch)
    client = studio.test_client()
    _login(client, "avvocato", "Avvocato123!")
    for rotta in ROTTE_IMAP:
        for valore in ("sì", "", "  ", "forse", 0, None if False else []):
            risposta = client.post(rotta, json={"use_ssl": valore}, headers=JSON)
            assert risposta.status_code == 403, (rotta, valore)
        assert client.post(rotta, json={"use_ssl": "true"}, headers=JSON).status_code == 200
    assert len(server) == 2


def test_confronto_dei_parametri_di_sicurezza():
    from web.services.permessi_route import parametri_connessione_cambiati

    salvati = {"use_ssl": True, "smtp_host": "smtp.pec.example.it"}
    assert parametri_connessione_cambiati({"use_ssl": True, "smtp_host": ""}, salvati) == []
    assert parametri_connessione_cambiati({"use_ssl": "yes"}, salvati) == []
    assert parametri_connessione_cambiati({"use_ssl": "sì"}, salvati) == ["use_ssl"]
    assert parametri_connessione_cambiati({"use_ssl": ""}, salvati) == ["use_ssl"]
    assert parametri_connessione_cambiati({"use_ssl": "off"}, salvati) == ["use_ssl"]


def test_permesso_dedicato_nei_profili_e_revocabile():
    from pct.auth import TUTTI_PERMESSI

    assert "messaggi.credenziali_caselle" in {chiave for _, chiave, _ in TUTTI_PERMESSI}
    for ruolo in (RuoloUtente.AVVOCATO, RuoloUtente.COLLABORATORE, RuoloUtente.SEGRETERIA):
        assert "messaggi.credenziali_caselle" in PERMESSI[ruolo], ruolo
    # Depositare o scrivere messaggi da soli non bastano più: la revoca del permesso dedicato vale.
    assert "telematico.deposita" not in PERMESSI_CREDENZIALI_CASELLE
    assert "messaggi.scrivi" not in PERMESSI_CREDENZIALI_CASELLE
