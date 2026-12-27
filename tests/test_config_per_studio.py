"""Ogni studio vede solo i propri dati professionali, anche dove il codice legge ``app.config``.

Caso reale (27/12/2026): con più studi nella stessa installazione i dati salvati in Impostazioni
finivano nella memoria comune dell'app: il preventivo di uno studio poteva portare la partita IVA
di un altro e, dopo un riavvio, i campi dello studio restavano vuoti.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from flask import g

from pct.config_studio import GestioneConfigStudio
from pct.tenant import GestioneTenant
from web.app import create_app

ROSSI = {"nome": "Studio Rossi", "avvocato": "Avv. Anna Rossi", "piva": "11111111115", "cf": "RSSNNA80A41H501Z",
         "numero_iscrizione_albo": "101", "ordine_avvocati": "Palmi", "indirizzo": "Via Roma 1", "cap": "89015",
         "city": "Palmi", "province": "RC", "iban": "IT60X0542811101000000123456", "banca": "Banca Uno"}
BIANCHI = {"nome": "Studio Bianchi", "avvocato": "Avv. Luca Bianchi", "ordine_avvocati": "Torino"}


def _app(tmp_path: Path):
    registro = tmp_path / "tenants.json"
    registro.write_text(json.dumps({
        chiave: {"slug": slug, "nome": nome, "piano": "PROFESSIONAL", "stato": "ATTIVO", "db_config": "LOCAL"}
        for chiave, slug, nome in (("studio-001", "studio-rossi", "Studio Rossi"), ("studio-002", "studio-bianchi", "Studio Bianchi"))
    }), encoding="utf-8")
    app = create_app({"TESTING": True, "MULTI_TENANT": True, "TENANTS_REGISTRY": str(registro),
                      "AUTH_DB": str(tmp_path / "auth" / "utenti.json"), "AUDIT_DB": str(tmp_path / "auth" / "audit.json"),
                      "CLIENTI_DB": str(tmp_path / "clienti" / "anagrafica.json"),
                      "STUDIO_CONFIG": str(tmp_path / "config" / "studio.json"),
                      "BOOTSTRAP_ADMIN_PASSWORD": "superpass123"})
    tenants = GestioneTenant(str(registro))
    percorsi = {slug: tenants.percorsi_dati(slug) for slug in ("studio-rossi", "studio-bianchi")}
    for slug, dati in (("studio-rossi", ROSSI), ("studio-bianchi", BIANCHI)):
        gestione = GestioneConfigStudio(config_path=percorsi[slug]["CONFIG_STUDIO_DB"])
        cfg = gestione.config
        for campo, valore in dati.items():
            setattr(cfg.studio, campo, valore)
        if slug == "studio-rossi":
            cfg.smtp.host, cfg.smtp.username, cfg.smtp.password = "smtp.rossi.test", "rossi", "segreta-rossi"
            cfg.smtp.from_address = "rossi@pec.test"
        gestione.aggiorna(cfg)
    return app, percorsi, tenants


@pytest.fixture()
def due_studi(tmp_path):
    return _app(tmp_path)


def _entra(app, percorsi, tenants, slug):
    g.tenant, g.data_paths = tenants.get(slug), dict(percorsi[slug])
    return app.config


def test_ogni_studio_legge_i_propri_dati_senza_averli_risalvati(due_studi):
    app, percorsi, tenants = due_studi
    with app.test_request_context("/"):
        config = _entra(app, percorsi, tenants, "studio-rossi")
        assert config.get("STUDIO_PIVA", "") == ROSSI["piva"]
        assert config["STUDIO_AVVOCATO"] == ROSSI["avvocato"]
        assert "89015" in config.get("STUDIO_INDIRIZZO") and "Palmi" in config.get("STUDIO_INDIRIZZO")
        assert config.get("SMTP_HOST") == "smtp.rossi.test"


def test_un_dato_mancante_resta_vuoto_e_non_prende_quello_di_un_altro(due_studi):
    app, percorsi, tenants = due_studi
    app.config["STUDIO_PIVA"] = "99999999990"  # dato rimasto nella memoria comune
    with app.test_request_context("/"):
        config = _entra(app, percorsi, tenants, "studio-bianchi")
        assert config.get("STUDIO_PIVA", "") == ""
        assert config.get("STUDIO_PIVA", "da compilare") == "da compilare"
        assert config["STUDIO_PIVA"] == ""
        assert config.get("STUDIO_AVVOCATO") == BIANCHI["avvocato"]


def test_anche_la_copia_intera_porta_i_dati_dello_studio(due_studi):
    app, percorsi, tenants = due_studi
    app.config["STUDIO_PIVA"] = "99999999990"
    with app.test_request_context("/"):
        config = _entra(app, percorsi, tenants, "studio-rossi")
        assert dict(config)["STUDIO_PIVA"] == ROSSI["piva"]
        assert {**config}["STUDIO_ORDINE_AVVOCATI"] == "Palmi"
        assert dict(config.items())["STUDIO_CF"] == ROSSI["cf"]


def test_salvare_le_impostazioni_non_scrive_nella_memoria_comune(due_studi):
    from web.blueprints.impostazioni import _applica_ad_app

    app, percorsi, tenants = due_studi
    with app.test_request_context("/"):
        _entra(app, percorsi, tenants, "studio-rossi")
        gestione = GestioneConfigStudio(config_path=percorsi["studio-rossi"]["CONFIG_STUDIO_DB"])
        cfg = gestione.config
        cfg.studio.piva = "22222222220"
        cfg.sdi.password = "segreta-sdi"
        assert app.config.get("STUDIO_PIVA") == ROSSI["piva"]
        gestione.aggiorna(cfg)
        _applica_ad_app(cfg)
        assert app.config.get("STUDIO_PIVA") == "22222222220"  # subito, nella stessa richiesta
    comune = {chiave: dict.get(app.config, chiave) for chiave in app.config}
    assert "22222222220" not in comune.values() and "segreta-rossi" not in comune.values()
    assert "segreta-sdi" not in comune.values() and "rossi@pec.test" not in comune.values()


def test_la_posta_dell_installazione_vale_solo_per_chi_non_ha_la_propria(due_studi):
    app, percorsi, tenants = due_studi
    app.config.update(SMTP_HOST="smtp.installazione.test", SMTP_USER="installazione", SMTP_FROM="avvisi@installazione.test")
    with app.test_request_context("/"):
        config = _entra(app, percorsi, tenants, "studio-bianchi")
        assert (config.get("SMTP_HOST"), config.get("SMTP_USER")) == ("smtp.installazione.test", "installazione")
        config = _entra(app, percorsi, tenants, "studio-rossi")
        assert (config.get("SMTP_HOST"), config.get("SMTP_USER"), config.get("SMTP_FROM")) == (
            "smtp.rossi.test", "rossi", "rossi@pec.test")


def test_archivio_illeggibile_non_apre_i_dati_di_altri(due_studi, monkeypatch):
    from web.services import config_per_studio

    app, percorsi, tenants = due_studi
    app.config["STUDIO_PIVA"] = "99999999990"
    monkeypatch.setattr(config_per_studio, "_carica", lambda percorso: (_ for _ in ()).throw(OSError("disco")))
    with app.test_request_context("/"):
        assert _entra(app, percorsi, tenants, "studio-rossi").get("STUDIO_PIVA", "") == ""


def test_fuori_da_uno_studio_vale_la_configurazione_dell_installazione(due_studi):
    app, _percorsi, _tenants = due_studi
    app.config["STUDIO_NOME"] = "Installazione"
    assert app.config.get("STUDIO_NOME") == "Installazione"
    with app.app_context():
        assert app.config["STUDIO_NOME"] == "Installazione"
