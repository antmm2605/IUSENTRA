"""Credenziali delle caselle PEC ed email: solo a chi deposita, notifica o configura lo studio.

Le rotte ``/impostazioni/pec/local-smtp-payload`` e ``/impostazioni/smtp/local-smtp-payload``
restituiscono la password in chiaro per il Local Signer; le verifiche ``/impostazioni/test/*``
la usano verso un server indicato nella richiesta. Chi non ha ``telematico.deposita``,
``messaggi.scrivi``, ``admin.configura`` o ``telematico.configura`` riceve 403 con un
messaggio chiaro. Base: art. 32 GDPR, art. 2-quaterdecies D.Lgs. 196/2003.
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
    return app


@pytest.mark.parametrize("utente,password", [("praticante", "Pratica123!"), ("contabile", "Contabile123!")])
def test_senza_permesso_le_password_non_escono(studio, utente, password):
    client = studio.test_client()
    _login(client, utente, password)
    for rotta in ROTTE_PASSWORD:
        risposta = client.post(rotta, json={}, headers=JSON)
        assert risposta.status_code == 403, rotta
        corpo = risposta.get_json()
        assert corpo["ok"] is False
        assert "riservate a chi deposita, invia notifiche o configura lo studio" in corpo["messaggio"]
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
        assert "riservate a chi deposita" in risposta.get_json()["messaggio"]
    assert chiamate == []


@pytest.mark.parametrize("utente,password", [("avvocato", "Avvocato123!"), ("admin2", "Admin12345!")])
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
