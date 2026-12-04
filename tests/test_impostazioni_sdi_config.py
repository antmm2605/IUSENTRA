from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from pct.config_studio import ConfigSDI, ConfigStudio
from pct.impostazioni_config_repository import (
    VISIBLE_SETTINGS_SECTIONS,
    save_settings_config_snapshot,
    settings_config_rows_from_config,
)
from pct.storage import StudioDB
from tests.test_web_bootstrap import _cfg_web, _write_studio_config
from web.app import create_app


def _app(tmp_path: Path):
    _write_studio_config(tmp_path / "config" / "studio.json")
    # This fixture is a standalone synthetic studio, with no tenant registry
    # or session. Do not inherit the execution host's multi-tenant setting.
    app = create_app({**_cfg_web(tmp_path), "MULTI_TENANT": False})
    app.config["API_KEY"] = "react-test-key"
    return app


def test_config_studio_sdi_roundtrip_e_snapshot_sql():
    cfg = ConfigStudio()
    cfg.sdi = ConfigSDI(
        abilitato=True,
        modalita="canale_accreditato",
        nome_intermediario="Servizio accreditato",
        codice_canale="ABC1234",
        endpoint_trasmissione="https://sdi.example.test/trasmissione",
        username="studio",
        password="segreta",
        pec_notifiche="sdi@pec.example.it",
        auto_invio_abilitato=True,
        note="Configurazione verificata dallo studio.",
    )

    rows = settings_config_rows_from_config(cfg)
    by_section = {row["section"]: row for row in rows}

    assert "sdi" in by_section
    assert by_section["sdi"]["dati"]["modalita"] == "canale_accreditato"
    assert by_section["sdi"]["dati"]["codice_canale"] == "ABC1234"
    assert "password" in by_section["sdi"]["secret_fields"]
    assert by_section["_manifest"]["dati"]["visible_sections"] == list(VISIBLE_SETTINGS_SECTIONS)


def test_settings_config_sqlite_scrive_tutte_le_sezioni_impostazioni(tmp_path: Path):
    db_path = tmp_path / "studio.db"
    studio_db = StudioDB.get(str(db_path))
    cfg = ConfigStudio()
    cfg.sdi = ConfigSDI(abilitato=True, modalita="intermediario", nome_intermediario="Intermediario test")

    written = save_settings_config_snapshot(
        studio_db,
        cfg,
        extra_sections={
            "pagamenti": {"canali": ["bonifico"]},
            "notifiche": {"clienti_con_numero": 2},
            "backup": {"status": {"completed": True}},
            "calendari": {"profile_count": 1},
        },
    )

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM settings_config ORDER BY section").fetchall()
    sections = {row["section"] for row in rows}

    assert written >= 14
    assert {"studio", "pec", "firma", "smtp", "whatsapp", "scheduler", "ai", "sdi", "pagamenti", "notifiche", "backup", "calendari", "_manifest"} <= sections
    sdi = conn.execute("SELECT secret_fields_json, dati_json FROM settings_config WHERE section='sdi'").fetchone()
    assert "password" in json.loads(sdi["secret_fields_json"])
    assert json.loads(sdi["dati_json"])["nome_intermediario"] == "Intermediario test"


def test_react_impostazioni_sdi_payload_e_salvataggio_api(tmp_path: Path):
    app = _app(tmp_path)
    client = app.test_client()

    response = client.get("/api/v1/ui/impostazioni", headers={"X-API-Key": "react-test-key"})
    payload = response.get_json()
    assert response.status_code == 200
    assert payload["ok"] is True
    assert "sdi" in payload
    assert any(section["label"] == "Canali SdI" for section in payload["sections"])
    assert payload["sdi"]["password"]["present"] is False

    saved = client.post(
        "/api/v1/ui/impostazioni/sdi",
        json={
            "abilitato": True,
            "modalita": "intermediario",
            "nome_intermediario": "Intermediario FatturaPA",
            "codice_canale": "ABC1234",
            "indirizzo_servizio": "https://sdi.example.test/trasmissione",
            "username": "studio",
            "password": "segreta",
            "pec_notifiche": "sdi@pec.example.it",
            "auto_invio_abilitato": True,
            "note": "Configurazione da fonte accreditata.",
        },
        headers={"X-API-Key": "react-test-key"},
    )

    saved_payload = saved.get_json()
    assert saved.status_code == 200
    assert saved_payload["ok"] is True
    assert saved_payload["updated_section"] == "sdi"
    assert saved_payload["sdi"]["modalita"] == "intermediario"
    assert saved_payload["sdi"]["canale_configurato"] is True
    assert saved_payload["sdi"]["password"]["present"] is True
    assert any(source["id"] == "fatturapa_specifiche_formato" for source in saved_payload["sdi"]["fonti"])


def test_schema_settings_config_presente_per_sqlite_postgresql_e_frontend():
    sqlite_schema = Path("pct/sql/20260602_impostazioni_config.sql").read_text(encoding="utf-8")
    postgres_schema = Path("pct/sql/20260602_impostazioni_config_postgres.sql").read_text(encoding="utf-8")
    frontend_constants = Path("frontend/src/features/impostazioni/constants.ts").read_text(encoding="utf-8")
    frontend_types = Path("frontend/src/features/impostazioni/types.ts").read_text(encoding="utf-8")
    bridge = Path("web/services/react_impostazioni_bridge.py").read_text(encoding="utf-8")

    for schema in (sqlite_schema, postgres_schema):
        assert "CREATE TABLE IF NOT EXISTS settings_config" in schema
        assert "secret_fields_json" in schema
        assert "idx_settings_config_updated" in schema
    assert "{ id: 'sdi', label: 'Canali SdI'" in frontend_constants
    assert "| 'sdi'" in frontend_types
    assert '"sdi"' in bridge
    assert "ConfigSDI" in bridge


def test_lex_consulta_stato_sdi_e_pagamenti_senza_credenziali(tmp_path):
    from tests.test_lex_assistente_context_real_requests import _login, _seed_studio_con_moscato

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)
        sdi = client.post("/api/v1/ui/impostazioni/sdi", json={
            "abilitato": True, "modalita": "canale_accreditato", "nome_intermediario": "Intermediario prova",
            "password": "credenziale-test-da-non-mostrare", "endpoint_trasmissione": "https://sdi.example.test/api",
            "auto_invio_abilitato": True, "codice_canale": "ABC1234", "username": "utente-prova",
        })
        assert sdi.get_json()["ok"], sdi.get_json()
        pag = client.post("/api/v1/ui/impostazioni/pagamenti", json={
            "stripe_abilitato": True, "stripe_modo": "test", "stripe_sk_test": "chiave-riservata-di-prova",
            "bonifico_abilitato": True, "bonifico_iban": "IT60X0542811101000000123456",
        })
        assert pag.get_json()["ok"], pag.get_json()

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()["lex_unified_chat"]["renderer_blocks"]

        blocchi_sdi = lex("Mostra lo stato del canale SdI")
        assert {"label": "Canale configurato", "value": "Sì"} in blocchi_sdi[0]["fields"]
        assert {"label": "Modalità", "value": "Canale accreditato"} in blocchi_sdi[0]["fields"]
        assert "credenziale-test-da-non-mostrare" not in repr(blocchi_sdi)
        blocchi_pagamenti = lex("Mostra i canali di pagamento dello studio")
        stripe = next(b for b in blocchi_pagamenti if b["title"] == "Stripe")
        assert {"label": "Stato", "value": "Configurato e attivo"} in stripe["fields"]
        assert {"label": "Modalità", "value": "test"} in stripe["fields"]
        assert "chiave-riservata-di-prova" not in repr(blocchi_pagamenti)

        def domanda(testo):
            response = client.post("/api/assistente/context", json={"question": testo})
            assert response.status_code == 200
            return response.get_json()

        def prepara(testo):
            return domanda(testo)["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]

        conferma = prepara("Disabilita l’invio automatico SdI")
        assert client.get("/api/v1/ui/impostazioni").get_json()["sdi"]["auto_invio_abilitato"]
        assert "salvat" in domanda(conferma)["answer"].lower()
        sdi_salvato = client.get("/api/v1/ui/impostazioni").get_json()["sdi"]
        assert not sdi_salvato["auto_invio_abilitato"]
        assert sdi_salvato["username"] == "utente-prova" and sdi_salvato["password"]["present"]
        assert sdi_salvato["codice_canale"] == "ABC1234"

        datato = prepara("Disabilita Stripe")
        assert "salvat" in domanda(prepara("Disabilita il bonifico"))["answer"].lower()
        assert "sono cambiate" in domanda(datato)["answer"]
        nuovo = prepara("Disabilita Stripe")
        assert "salvat" in domanda(nuovo)["answer"].lower()
        configurazione = client.get("/api/v1/ui/impostazioni").get_json()["pagamenti"]
        assert not configurazione["stripe_abilitato"] and configurazione["stripe_sk_test"]["present"]
        assert configurazione["bonifico_iban"] == "IT60X0542811101000000123456"
        assert "non è più valida" in domanda(nuovo)["answer"]

        prima_della_modifica = client.get("/api/v1/ui/impostazioni").get_json()
        assert "Modalità disponibili per Stripe" in domanda("Imposta Stripe in modalità sandbox")["answer"]
        assert "indirizzo PEC valido" in domanda("Imposta la PEC notifiche SdI a indirizzo-incompleto")["answer"]
        assert "trattini bassi" in domanda("Imposta il codice canale SdI a codice con spazi")["answer"]
        assert "già registrata" in domanda("Imposta Stripe in modalità test")["answer"]
        dopo_le_richieste = client.get("/api/v1/ui/impostazioni").get_json()
        assert prima_della_modifica["sdi"] == dopo_le_richieste["sdi"]
        assert prima_della_modifica["pagamenti"] == dopo_le_richieste["pagamenti"]


def test_lex_notifiche_legge_promemoria_e_registro_con_dettagli_del_profilo(tmp_path, monkeypatch):
    from datetime import date, timedelta

    from pct.agenda import Agenda, TipoAppuntamento
    from pct.clienti import GestioneClienti, Recapiti
    from pct.tenant import GestioneTenant
    from tests.test_lex_assistente_context_real_requests import _login, _seed_studio_con_moscato

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    clienti = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db)
    moscato = next(iter(clienti.tutti()))
    numero = "+393331234567"
    clienti.aggiorna(moscato.id, recapiti=Recapiti(cellulare=numero))
    domani = date.today() + timedelta(days=1)
    Agenda(db_path=paths["AGENDA_DB"], studio_db=db).aggiungi(
        "Incontro di prova domani", TipoAppuntamento.UDIENZA, f"{domani.isoformat()}T10:30:00",
        id_cliente=moscato.id, cliente=moscato.nome_completo,
    )
    log = Path(paths["NOTIFICHE_LOG"])
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(json.dumps([{"cliente": "Moscato Marco", "numero": numero, "tipo": "promemoria", "esito": {"ok": True}}]))

    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()["lex_unified_chat"]["renderer_blocks"]

        stato = lex("Mostra le impostazioni delle notifiche")
        azioni = {voce["label"]: voce["prompt"] for voce in stato[-1]["items"] if "prompt" in voce}
        promemoria = lex(azioni["Mostra i promemoria di domani"])
        assert promemoria[0]["title"] == "Incontro di prova domani"
        assert {"label": "Promemoria", "value": "Numero disponibile"} in promemoria[0]["fields"]
        registro = lex(azioni["Mostra registro WhatsApp"])
        assert registro[0]["title"] == "promemoria"
        assert {"label": "Esito", "value": "inviata"} in registro[0]["fields"]
        assert numero not in repr(stato + promemoria)
        assert {"label": "Numero", "value": numero} in registro[0]["fields"]

        from pct import notifiche_wa

        chiamate = []

        def invia_simulato(destinatario, messaggio, config):
            chiamate.append((destinatario, messaggio))
            return {"ok": True}

        monkeypatch.setattr(notifiche_wa, "invia_messaggio", invia_simulato)
        azione = next(voce for voce in promemoria[-1]["items"] if voce["label"] == "Prepara i promemoria WhatsApp")
        proposta = lex(azione["prompt"])
        conferma = proposta[-1]["actions"][0]["prompt"]
        assert chiamate == []
        assert any(campo["label"] == "Messaggio" and "Incontro di prova domani" in campo["value"]
                   for campo in proposta[0]["fields"])
        clienti.aggiorna(moscato.id, recapiti=Recapiti(cellulare="+393332223334"))

        def esegui(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()["answer"]

        assert "sono cambiati" in esegui(conferma)
        assert not chiamate
        conferma = lex(azione["prompt"])[-1]["actions"][0]["prompt"]
        assert esegui(conferma) == "Promemoria inviati: 1."
        assert len(chiamate) == 1 and chiamate[0][0] == "+393332223334"
        assert "non è più valida" in esegui(conferma)
        assert len(chiamate) == 1


def test_lex_programma_promemoria_e_scheduler_usa_orario_e_canale_salvati(tmp_path, monkeypatch):
    from datetime import datetime

    from pct import notifiche_wa
    from pct import scheduler_promemoria_wa as scheduler
    from pct.agenda import Agenda, TipoAppuntamento
    from pct.clienti import GestioneClienti, Recapiti
    from pct.tenant import GestioneTenant
    from tests.test_lex_assistente_context_real_requests import _login, _seed_studio_con_moscato

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    clienti = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db)
    moscato = next(iter(clienti.tutti()))
    numero = "+393332223334"
    clienti.aggiorna(moscato.id, recapiti=Recapiti(cellulare=numero))
    evento = Agenda(db_path=paths["AGENDA_DB"], studio_db=db).aggiungi(
        "Promemoria pianificato", TipoAppuntamento.UDIENZA, "2026-12-04T10:30:00",
        id_cliente=moscato.id, cliente=moscato.nome_completo,
    )
    chiamate = []

    def invio_simulato(destinatario, messaggio, config):
        chiamate.append((destinatario, messaggio, config.ha_twilio))
        return {"ok": True}

    monkeypatch.setattr(notifiche_wa, "invia_messaggio", invio_simulato)
    with app.test_client() as client:
        _login(client, studio, admin)
        assert client.post("/api/v1/ui/impostazioni/whatsapp", json={
            "twilio_sid": "SID-di-prova", "twilio_token": "TOKEN-di-prova", "twilio_numero": "+393331234567",
        }).get_json()["ok"]

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        stato = lex("Mostra le impostazioni delle notifiche")["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Canale per l’invio programmato", "value": "Configurato"} in stato[0]["fields"]
        comando = next(a["prompt"] for a in stato[-1]["items"] if a["label"] == "Abilita i promemoria automatici")
        for richiesta in ("Imposta i promemoria WhatsApp alle 17:45", comando):
            proposta = lex(richiesta)["lex_unified_chat"]["renderer_blocks"][0]
            assert "Preferenza salvata" in lex(proposta["actions"][0]["prompt"])["answer"]
        nativo = client.get("/api/v1/ui/impostazioni").get_json()
        assert nativo["scheduler"]["wa_reminder_ora"] == "17:45"
        assert nativo["scheduler"]["wa_reminder_abilitato"]

    def esegui(ora):
        return scheduler.esegui_promemoria_studio(
            paths, ora, backend=lambda: StudioDB.get(paths["STUDIO_DB"]), mirror=lambda dati, chiave, _: dati[chiave],
        )

    giorno = datetime(2026, 12, 3, 17, 45)
    assert esegui(giorno.replace(minute=44)) is None
    assert chiamate == []
    assert esegui(giorno) == {"inviati": 1, "errori": 0}
    assert esegui(giorno) is None
    [(destinatario, messaggio, twilio)] = chiamate
    assert destinatario == numero and evento.titolo in messaggio and twilio
    [registrata] = json.loads(Path(paths["NOTIFICHE_LOG"]).read_text())
    assert registrata["id_appuntamento"] == evento.id and registrata["origine"] == "scheduler"


def test_lex_fatturazione_condivide_valori_e_revisione_con_impostazioni_native(tmp_path):
    from tests.test_lex_assistente_context_real_requests import _login, _seed_studio_con_moscato

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(question):
            response = client.post("/api/assistente/context", json={"question": question})
            assert response.status_code == 200
            return response.get_json()

        def dati_nativi():
            return client.get("/api/v1/ui/impostazioni").get_json()["fatturazione"]

        def imposta(testo):
            proposta = lex(testo)
            return proposta["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]

        salvato = client.post("/api/v1/ui/impostazioni/fatturazione", json={
            "regime_fiscale": "RF01", "giorni_scadenza": 45, "metodo_pagamento": "Bonifico",
            "applica_iva": True, "aliquota_iva": 22,
        })
        assert salvato.get_json()["ok"], salvato.get_json()
        campi = lex("Mostra i valori predefiniti di fatturazione")["lex_unified_chat"]["renderer_blocks"][0]["fields"]
        assert {"label": "Scadenza predefinita", "value": "45 giorni"} in campi
        assert {"label": "Aliquota IVA", "value": "22%"} in campi
        assert lex("Mostra le proforme aggiornabili")["lex_unified_chat"]["renderer_blocks"][0]["title"] == "Proforme esistenti"

        conferma = imposta('Imposta il metodo di pagamento di fatturazione a "carta di credito"')
        assert dati_nativi()["metodo_pagamento"] == "Bonifico"
        lex(conferma)
        assert dati_nativi()["metodo_pagamento"] == "Carta di credito"

        obsoleta = imposta('Imposta la scadenza predefinita di fatturazione a "30"')
        salvato = client.post("/api/v1/ui/impostazioni/fatturazione", json={"giorni_scadenza": 60})
        assert salvato.get_json()["ok"], salvato.get_json()
        lex(obsoleta)
        assert dati_nativi()["giorni_scadenza"] == 60

        lex(imposta('Imposta il regime fiscale di fatturazione a "forfettario"'))
        assert dati_nativi()["regime_fiscale"] == "RF19"
        risposta = lex('Imposta l’IVA di fatturazione a "sì"')
        assert "disattiva l’IVA per il regime attuale" in repr(risposta)
        assert dati_nativi()["applica_iva"] is False

        assert "non è più valida" in lex(conferma)["answer"]
        assert "Indica «sì» o «no»" in lex('Imposta il bollo di fatturazione a "forse"')["answer"]
        assert "da uno a 60 caratteri" in lex('Imposta il bollo di fatturazione a "  "')["answer"]
        lex(imposta('Imposta le spese generali di fatturazione a "12%"'))
        singolo = lex("Mostra il regime fiscale")["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Regime fiscale", "value": "Forfettario (RF19)"} in singolo["fields"]
        assert dati_nativi()["percentuale_spese_generali"] == 12


def test_lex_dati_studio_legge_sezioni_native_e_salva_solo_la_revisione_attesa(tmp_path):
    from tests.test_lex_assistente_context_real_requests import _login, _seed_studio_con_moscato

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    with app.test_client() as client:
        _login(client, studio, admin)
        endpoint = "/api/v1/ui/impostazioni"

        def lex(question):
            response = client.post("/api/assistente/context", json={"question": question})
            assert response.status_code == 200
            return response.get_json()

        def dati_nativi():
            return client.get(endpoint).get_json()

        def salva(campi):
            esito = client.post(endpoint + "/studio", json=campi).get_json()
            assert esito["ok"], esito

        def prepara(comando):
            scheda, = lex(comando)["lex_unified_chat"]["renderer_blocks"]
            return scheda["actions"][0]["prompt"]

        sezioni = dati_nativi()["sections"]
        schede = lex("Mostra le impostazioni dello studio")["lex_unified_chat"]["renderer_blocks"]
        assert [scheda["title"] for scheda in schede] == [voce["label"] for voce in sezioni]
        incomplete = lex("Mostra le impostazioni dello studio da completare").get("lex_unified_chat", {})
        assert [voce["title"] for voce in incomplete.get("renderer_blocks", [])] == [
            voce["label"] for voce in sezioni if voce["status"] == "da completare"
        ]

        salva({"telefono": "0966111100", "iban": "IT60X0542811101000000123456", "patron_day": 9})
        scheda = lex("Mostra i recapiti dello studio")["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Telefono", "value": "0966111100"} in scheda["fields"]
        assert "IT60X0542811101000000123456" not in repr(scheda)
        coordinate = lex("Mostra l’IBAN dello studio")["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "IBAN", "value": "IT60X0542811101000000123456"} in coordinate["fields"]
        assert "presente in Dati Studio" in lex('Modifica il campo inesistente dello studio a "prova"')["answer"]
        assert "da uno a 400" in lex('Modifica il telefono dello studio a "  "')["answer"]
        assert "numero tra 0 e 31" in lex('Modifica il giorno patrono dello studio a "32"')["answer"]

        superata = prepara('Modifica il telefono dello studio a "0966222200"')
        salva({"telefono": "0966333300", "iban": "IT60X0542811101000000123456", "patron_day": 9})
        lex(superata)
        assert dati_nativi()["studio"]["telefono"] == "0966333300"
        conferma = prepara('Modifica il giorno patrono dello studio a "14"')
        assert dati_nativi()["studio"]["patron_day"] == 9
        lex(conferma)
        salvato = dati_nativi()["studio"]
        assert salvato["patron_day"] == 14
        assert salvato["telefono"] == "0966333300"
        assert salvato["iban"] == "IT60X0542811101000000123456"
        assert "non è più valida" in lex(conferma)["answer"]


def test_lex_notifiche_verifica_i_permessi_prima_di_caricare_dati_riservati():
    from types import SimpleNamespace

    from flask import Flask, g
    from lex.http_notifiche_studio import notifiche_studio_http_payload

    registro = "Mostra il registro delle notifiche WhatsApp"
    promemoria = "Mostra i promemoria WhatsApp di domani"
    with Flask(__name__).test_request_context():
        assert "Accedi allo studio" in notifiche_studio_http_payload(registro)["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda scope: scope == "agenda.leggi")
        risposta_registro = notifiche_studio_http_payload(registro)
        risposta_promemoria = notifiche_studio_http_payload(promemoria)
        assert "non consente" in risposta_registro["answer"]
        assert "Agenda e Comunicazioni" in risposta_promemoria["answer"]
        assert all("lex_unified_chat" not in risposta for risposta in (risposta_registro, risposta_promemoria))


def test_lex_riallinea_proforme_con_i_valori_nativi_e_blocca_revisioni_superate(tmp_path):
    from pct.clienti import GestioneClienti
    from pct.fatturazione import GestioneFatturazione, VoceParcella
    from pct.tenant import GestioneTenant
    from tests.test_lex_assistente_context_real_requests import _login, _seed_studio_con_moscato

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(paths["STUDIO_DB"])
    cliente, = GestioneClienti(db_path=paths["CLIENTI_DB"], studio_db=db).tutti()
    def archivio():
        return GestioneFatturazione(db_path=paths["FATTURAZIONE_DB"], studio_db=db)

    comando = "Riallinea tutte le proforme alle impostazioni di fatturazione"

    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(testo):
            esito = client.post("/api/assistente/context", json={"question": testo})
            assert esito.status_code == 200
            return esito.get_json()

        assert "IBAN dello studio mancante" in chat(comando)["answer"]
        studio_config = client.post("/api/v1/ui/impostazioni/studio", json={
            "iban": "IT60X0542811101000000123456", "banca": "Banca di collaudo",
        })
        assert studio_config.get_json()["ok"]
        assert "Nessuna proforma da aggiornare" in chat(comando)["answer"]
        nativo = client.post("/api/v1/ui/impostazioni/fatturazione", json={
            "regime_fiscale": "RF01", "applica_iva": True, "aliquota_iva": 10,
        })
        assert nativo.get_json()["ok"]
        parcella = archivio().crea(
            id_cliente=cliente.id, data_scadenza="2027-01-21",
            voci=[VoceParcella(descrizione="Compenso di prova", prezzo_unitario=100.0)],
            dati_personalizzati={"document": {"documento_operativo": "PROFORMA", "aliquota_iva": "22"}},
        )

        def proponi():
            scheda, = chat(comando)["lex_unified_chat"]["renderer_blocks"]
            assert {voce["label"]: str(voce["value"]) for voce in scheda["fields"]}["Aggiornabili"] == "1"
            azione, = scheda["actions"]
            assert azione["requires_confirmation"]
            return azione["prompt"]

        superata = proponi()
        archivio().aggiorna(parcella.id, note="Modifica concorrente")
        assert "cambiat" in chat(superata)["answer"].lower()
        assert archivio().get(parcella.id).aliquota_iva == 22
        conferma = proponi()
        salvate, = chat(conferma)["lex_unified_chat"]["renderer_blocks"]
        assert {voce["label"]: str(voce["value"]) for voce in salvate["fields"]}["Aggiornate"] == "1"
        aggiornata = archivio().get(parcella.id)
        assert aggiornata.aliquota_iva == 10 and aggiornata.iva == 11.96
        assert aggiornata.data_scadenza == "2027-01-21" and aggiornata.note == "Modifica concorrente"
        assert "non è più valida" in chat(conferma)["answer"]


def test_lex_rigenera_link_calendario_con_la_revisione_nativa(tmp_path, monkeypatch):
    from pct.cal_token import get_token, revisione_token
    from pct.tenant import GestioneTenant
    from tests.test_lex_assistente_context_real_requests import _login, _seed_studio_con_moscato

    app, studio, admin = _seed_studio_con_moscato(tmp_path)
    paths = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    directory = str(Path(paths["AGENDA_DB"]).parent)
    token_originale = get_token(directory)["token"]
    revisione_originale = revisione_token(directory)
    with app.test_client() as client:
        _login(client, studio, admin)

        def chat(testo):
            risposta = client.post("/api/assistente/context", json={"question": testo})
            assert risposta.status_code == 200
            return risposta.get_json()

        comando = "Rigenera i link del calendario dello studio"

        def proponi():
            proposta = chat(comando)
            assert "revoca i link già condivisi" in proposta["answer"]
            assert token_originale not in repr(proposta)
            scheda, = proposta["lex_unified_chat"]["renderer_blocks"]
            azione, = scheda["actions"]
            assert azione["requires_confirmation"]
            return azione["prompt"]

        superata = proponi()
        assert revisione_token(directory) == revisione_originale
        assert client.post("/api/v1/ui/impostazioni/calendari/rigenera-link").get_json()["ok"]
        revisione_nativa = revisione_token(directory)
        token_nativo = get_token(directory)["token"]
        assert revisione_nativa != revisione_originale
        assert "I link sono cambiati" in chat(superata)["answer"]
        assert revisione_token(directory) == revisione_nativa

        conferma = proponi()
        metodo = type(admin).ha_permesso
        with monkeypatch.context() as limitato:
            limitato.setattr(type(admin), "ha_permesso", lambda utente, scope: scope != "admin.configura" and metodo(utente, scope))
            assert "non consente" in chat(conferma)["answer"]
            assert revisione_token(directory) == revisione_nativa

        aggiornata = chat(conferma)
        assert "Link calendario aggiornati" in aggiornata["answer"]
        token_aggiornato = get_token(directory)["token"]
        assert token_aggiornato not in repr(aggiornata)
        ultima_revisione = revisione_token(directory)
        assert ultima_revisione != revisione_nativa
        assert "non è più valida" in chat(conferma)["answer"]
        assert revisione_token(directory) == ultima_revisione
        for nome in ("agenda", "scadenze", "completo"):
            assert client.get(f"/cal/{token_nativo}/{nome}.ics").status_code == 403
            corrente = client.get(f"/cal/{token_aggiornato}/{nome}.ics")
            assert corrente.status_code == 200 and corrente.mimetype == "text/calendar"
