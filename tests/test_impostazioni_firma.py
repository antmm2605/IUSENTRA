from pathlib import Path

from pct.auth import GestioneUtenti, RuoloUtente
from pct.config_studio import ConfigFirma, GestioneConfigStudio
from web.app import create_app


def _cfg_web(tmp_path: Path) -> dict:
    return {
        "TESTING": True,
        "SECRET_KEY": "test",
        "MULTI_TENANT": False,
        "BOOTSTRAP_ADMIN_PASSWORD": "admin",
        "AUTH_DB": str(tmp_path / "auth" / "utenti.json"),
        "AUDIT_DB": str(tmp_path / "auth" / "audit.json"),
        "CLIENTI_DB": str(tmp_path / "clienti.json"),
        "CONDIVISIONI_DB": str(tmp_path / "condivisioni.json"),
        "FASCICOLI_DB": str(tmp_path / "fascicoli.json"),
        "FASCICOLI_DOCS": str(tmp_path / "docs"),
        "FASCICOLI_ARCH": str(tmp_path / "arch"),
        "AGENDA_DB": str(tmp_path / "agenda.json"),
        "SCADENZIARIO_DB": str(tmp_path / "scadenze.json"),
        "MESSAGGI_DB": str(tmp_path / "messaggi.json"),
        "SEARCH_INDEX": str(tmp_path / "search.db"),
        "SOGGETTI_DB": str(tmp_path / "soggetti.json"),
        "SOGGETTI_PARTI_DB": str(tmp_path / "parti.json"),
        "PST_IMPORT_DIR": str(tmp_path / "pst_import"),
        "STUDIO_CONFIG": str(tmp_path / "config" / "studio.json"),
    }


def _crea_avvocato(cfg: dict, *, username: str = "avvocato", ruolo: RuoloUtente = RuoloUtente.AVVOCATO) -> None:
    utenti = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    utenti.crea(
        username=username,
        password="Avv12345!",
        ruolo=ruolo,
        email=f"{username}@example.com",
    )


def test_config_firma_pkcs11_locale_resta_canale_operativo():
    cfg = ConfigFirma(backend_preferito="pkcs11")

    assert cfg.backend_firma_effettivo_safe == "nessuno"
    assert cfg.pkcs11_canale_locale is True
    assert cfg.backend_firma_operativo_safe == "pkcs11"


def test_impostazioni_firma_pkcs11_non_mostra_falso_errore_server(tmp_path: Path):
    cfg = _cfg_web(tmp_path)
    studio_cfg = Path(cfg["STUDIO_CONFIG"])
    gs = GestioneConfigStudio(str(studio_cfg))
    studio = gs.config
    studio.firma.backend_preferito = "pkcs11"
    studio.firma.cf_avvocato = "MNTRRT64L01063H"
    gs.aggiorna(studio)
    _crea_avvocato(cfg)

    app = create_app({**cfg, "STUDIO_CONFIG": str(studio_cfg)})
    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "avvocato", "password": "Avv12345!"},
            follow_redirects=True,
        )
        response = client.get("/api/v1/ui/impostazioni")

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["ok"]
    assert payload["firma"]["backend_preferito"] == "pkcs11"
    assert payload["firma"]["backend_operativo"] == "pkcs11"
    assert payload["firma"]["pkcs11_canale_locale"] is True
    assert payload["local_signer"]["downloads"]["windows"]


def _salva_firma(app, username: str):
    with app.test_client() as client:
        client.post("/login", data={"username": username, "password": "Avv12345!"}, follow_redirects=True)
        return client.post(
            "/impostazioni",
            data={
                "_tab": "firma",
                "firma_formato": "pkcs11",
                "firma_cf_avvocato": "MNTRRT64L01063H",
                "firma_visible_signature_mode": "basso_sinistra",
            },
        )


def test_impostazioni_firma_salva_posizione_firma_visibile(tmp_path: Path):
    # La firma dello studio è una configurazione dello studio: la salva chi ha «Configura studio»
    # (admin.configura, difetto 37 del 19/12/2026); ogni avvocato regola la propria da «Firma personale».
    cfg = _cfg_web(tmp_path)
    _crea_avvocato(cfg)
    _crea_avvocato(cfg, username="titolare", ruolo=RuoloUtente.AMMINISTRATORE)
    app = create_app(cfg)

    _salva_firma(app, "avvocato")
    assert GestioneConfigStudio(cfg["STUDIO_CONFIG"]).config.firma.visible_signature_mode == "laterale"

    response = _salva_firma(app, "titolare")
    assert response.status_code == 302 and "/impostazioni" in response.headers["Location"]
    salvata = GestioneConfigStudio(cfg["STUDIO_CONFIG"]).config
    assert salvata.firma.visible_signature_mode == "basso_sinistra"


def test_script_impostazioni_firma_verifica_local_signer_sul_pc_locale():
    root = Path(__file__).resolve().parents[1]
    script = (root / "web/static/js/impostazioni-firma.js").read_text(encoding="utf-8")

    assert "const LOCAL_SIGNER_BASE = 'http://127.0.0.1:27272';" in script
    assert "LOCAL_SIGNER_BASE + '/ping'" in script
    assert "/api/firma/pkcs11/status" not in script


def test_lex_firma_aggiorna_le_impostazioni_native_e_gestisce_conferme_superate(tmp_path):
    from flask import g

    from lex.http_configurazione_firma import (
        configurazione_firma_http_payload,
        modifica_configurazione_firma_http_payload,
        modifica_firma_personale_http_payload,
    )
    from web.services.firma_profilo_runtime import payload_personale
    from web.services.react_impostazioni_bridge import leggi_configurazione_firma_studio

    app = create_app(_cfg_web(tmp_path))
    with app.test_client() as client:
        assert client.post("/login", data={"username": "admin", "password": "admin"}).status_code == 302
        client.get("/api/v1/ui/impostazioni")
        assert g.utente_corrente.ha_permesso("admin.configura")

        def proponi(handler, domanda):
            scheda, = handler(domanda)["lex_unified_chat"]["renderer_blocks"]
            azione, = scheda["actions"]
            assert azione["requires_confirmation"]
            return azione["prompt"]

        modifica = modifica_configurazione_firma_http_payload
        assert "tra 1 e 365" in modifica('Imposta il preavviso del certificato a "0"')["answer"]
        assert "valori disponibili" in modifica('Imposta il canale di firma in "non valido"')["answer"]
        vecchia = proponi(modifica, 'Imposta il preavviso del certificato a "67"')
        nuova = proponi(modifica, 'Imposta il preavviso del certificato a "68"')
        assert leggi_configurazione_firma_studio()["certificato_giorni_preavviso"] != 68
        assert "lex_unified_chat" in modifica(nuova)
        assert leggi_configurazione_firma_studio()["certificato_giorni_preavviso"] == 68
        assert "lex_unified_chat" not in modifica(vecchia)
        assert leggi_configurazione_firma_studio()["certificato_giorni_preavviso"] == 68
        assert "68" in str(configurazione_firma_http_payload("Mostra la configurazione della firma"))
        assert "tab=firma" in str(configurazione_firma_http_payload("Apri le impostazioni della firma"))

        posizione = proponi(modifica, 'Imposta la posizione della firma visibile in "In basso a sinistra"')
        assert "lex_unified_chat" in modifica(posizione)
        assert leggi_configurazione_firma_studio()["visible_signature_mode"] == "basso_sinistra"
        assert "non è più valida" in modifica(posizione)["answer"]

        personale = modifica_firma_personale_http_payload
        assert "Firma dello studio, Dispositivo o Firma remota" in personale(
            'Imposta la mia firma in "altro"')["answer"]
        comando = proponi(personale, 'Imposta la mia firma in "Dispositivo"')
        assert payload_personale()["valori"]["canale"] == "studio"
        assert "lex_unified_chat" in personale(comando)
        assert payload_personale()["valori"]["canale"] == "pkcs11"
        assert "Profilo personale" in str(configurazione_firma_http_payload("Mostra la mia firma"))
        assert "già impostato" in personale('Imposta la mia firma in "Dispositivo"')["answer"]
        assert "lex_unified_chat" in personale(proponi(personale, "Ripristina la firma dello studio per me"))
        assert payload_personale()["valori"]["canale"] == "studio"
        assert "non è più valida" in personale(comando)["answer"]
