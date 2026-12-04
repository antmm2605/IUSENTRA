import sqlite3
from pathlib import Path

from pct.auth import GestioneUtenti, RuoloUtente
from pct.clienti import GestioneClienti, TipoCliente
from pct.fascicoli import GestioneFascicoli, TipoFascicolo
from pct.telematico_workflow import TelematicoWorkflowRepository
from web.app import create_app


def _cfg_web(tmp_path: Path) -> dict:
    return {
        "TESTING": True,
        "MULTI_TENANT": False,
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
        "EMAIL_CASELLA_DB": str(tmp_path / "email" / "casella.json"),
        "SEARCH_INDEX": str(tmp_path / "search.db"),
        "SOGGETTI_DB": str(tmp_path / "soggetti.json"),
        "SOGGETTI_PARTI_DB": str(tmp_path / "parti.json"),
        "PST_IMPORT_DIR": str(tmp_path / "pst_import"),
        "VALIDATION_RUNS_DB": str(tmp_path / "validation_runs.json"),
        "STUDIO_CONFIG": str(tmp_path / "config" / "studio.json"),
        "PDP_PENALE_DB": str(tmp_path / "penale" / "pdp_penale.db"),
        "TELEMATICO_DB": str(tmp_path / "telematico" / "workflow.db"),
    }


def _seed_pat_fascicolo(cfg: dict) -> str:
    gu = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    gu.crea(
        username="admin-telematico",
        password="Admin1234!",
        ruolo=RuoloUtente.AMMINISTRATORE,
        email="admin@example.com",
    )

    clienti = GestioneClienti(db_path=cfg["CLIENTI_DB"])
    cliente = clienti.nuovo(
        TipoCliente.PERSONA_GIURIDICA,
        ragione_sociale="Alfa S.r.l.",
        partita_iva="12345678901",
        email="info@alfa.example",
    )

    fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        titolo="Ricorso amministrativo demo",
        tipo=TipoFascicolo.AMMINISTRATIVO,
        id_cliente=cliente.id,
        nome_cliente=cliente.nome_completo,
        tribunale="TAR Lazio",
        numero_rg="876",
        anno_rg=2026,
        sezione="I",
        giudice="Cons. Demo",
        oggetto="Appalto servizi",
        avvocato_referente="Avv. Demo",
        tipo_procedimento="RICORSO",
    )
    fascicoli.aggiorna(
        fascicolo.id,
        source="PAT",
        source_external_id="TAR-LAZIO:876:2026:RICORSO",
        last_sync_at="2026-04-12T11:58:00",
        sync_status="SINCRONIZZATO",
        document_sync_enabled=False,
    )
    fascicoli.sincronizza_deposito_portale(
        fascicolo.id,
        fonte="PAT",
        id_deposito_esterno="PAT-DEP-001",
        tipo_atto="Ricorso",
        data_deposito="2026-04-10",
        mittente="Avv. Demo",
        documenti_portale=[
            {
                "id_documento": "PAT-DOC-001",
                "nome": "ricorso_introduttivo.pdf.p7m",
                "tipo": "RICORSO",
                "data_deposito": "2026-04-10",
                "mittente": "Avv. Demo",
                "dimensione_bytes": 12000,
                "disponibile": True,
                "id_deposito": "PAT-DEP-001",
                "tipo_atto": "Ricorso",
            }
        ],
        registrato_da="admin-telematico",
        stato="IMPORTATO_DA_PORTALE",
        servizio_portale="DocumentiFascicolo",
    )
    return fascicolo.id


def test_dashboard_telematico_renderizza_canali_e_backfill(tmp_path: Path):
    cfg = _cfg_web(tmp_path)
    fasc_id = _seed_pat_fascicolo(cfg)
    app = create_app(cfg)

    with app.test_client() as client:
        login = client.post(
            "/login",
            data={"username": "admin-telematico", "password": "Admin1234!"},
            follow_redirects=True,
        )
        assert login.status_code == 200

        page = client.get("/telematico", follow_redirects=True)
        html = page.get_data(as_text=True)
        api_response = client.get("/api/v1/ui/telematico")
        payload = api_response.get_json()

    assert page.status_code == 200
    assert "<title>IUSENTRA</title>" in html  # il titolo della pagina lo scrive l'interfaccia React
    assert 'id="root"' in html
    assert api_response.status_code == 200
    assert {row["label"] for row in payload["channels"]} == {
        "PST / PolisWeb",
        "PDP Penale",
        "PAT / SIGA",
        "PTT / SIGIT",
    }

    repo = TelematicoWorkflowRepository(cfg["TELEMATICO_DB"])
    try:
        cases = repo.list_cases(practice_id=fasc_id)
        assert len(cases) == 1
        assert cases[0]["service_code"] == "pat_siga"
        assert cases[0]["documents_count"] == 1
    finally:
        repo.close()


def test_api_telematico_connection_status_restituisce_quattro_canali(tmp_path: Path):
    cfg = _cfg_web(tmp_path)
    _seed_pat_fascicolo(cfg)
    app = create_app(cfg)

    with app.test_client() as client:
        login = client.post(
            "/login",
            data={"username": "admin-telematico", "password": "Admin1234!"},
            follow_redirects=True,
        )
        assert login.status_code == 200

        response = client.get("/api/telematico/connection-status")
        payload = response.get_json()

    assert response.status_code == 200
    assert payload["ok"] is True
    assert len(payload["cards"]) == 4
    labels = {row["label"] for row in payload["cards"]}
    assert {"PST / PolisWeb", "PDP Penale", "PAT / SIGA", "PTT / SIGIT"} == labels


def test_api_portali_acquisizione_status_risponde_per_tutti_i_canali(tmp_path: Path):
    cfg = _cfg_web(tmp_path)
    _seed_pat_fascicolo(cfg)
    app = create_app(cfg)

    with app.test_client() as client:
        login = client.post(
            "/login",
            data={"username": "admin-telematico", "password": "Admin1234!"},
            follow_redirects=True,
        )
        assert login.status_code == 200

        for portale in ("pst", "pdp", "pat", "ptt"):
            response = client.get(f"/api/portali/{portale}/acquisizione/status")
            payload = response.get_json()

            assert response.status_code == 200
            assert payload["ok"] is True
            assert payload["status"]["portale"] == portale
            assert payload["status"]["spec"]["id"] == portale


def test_api_telematico_esclude_collegamenti_a_fascicoli_eliminati(tmp_path: Path):
    cfg = _cfg_web(tmp_path)
    fasc_id = _seed_pat_fascicolo(cfg)
    repo = TelematicoWorkflowRepository(cfg["TELEMATICO_DB"])
    try:
        for practice_id, register_number in ((fasc_id, "876"), ("FASC-ORFANO", "877")):
            repo.upsert_case(
                practice_id=practice_id,
                channel_family="amministrativo",
                service_code="pat_siga",
                office_name="TAR Lazio",
                register_type="RICORSO",
                register_number=register_number,
                register_year=2026,
                subject_name="Alfa S.r.l.",
                counsel_name="Avv. Demo",
                counsel_cf="DMEAVV00A00H501Z",
                portal_case_ref=f"PAT:{register_number}:2026",
                internal_status="import_completed",
            )
    finally:
        repo.close()
    app = create_app(cfg)

    with app.test_client() as client:
        client.post(
            "/login",
            data={"username": "admin-telematico", "password": "Admin1234!"},
            follow_redirects=True,
        )
        response = client.get("/api/v1/ui/telematico")
        payload = response.get_json()

    assert response.status_code == 200
    assert payload["summary"]["total"] == 1
    assert {row["practiceId"] for row in payload["recentCases"]} == {fasc_id}


def test_dashboard_telematico_resta_disponibile_se_sqlite_segnala_spazio_pieno(tmp_path: Path, monkeypatch):
    cfg = _cfg_web(tmp_path)
    _seed_pat_fascicolo(cfg)
    app = create_app(cfg)

    def broken_case_stats(self, **filtri):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(TelematicoWorkflowRepository, "case_stats", broken_case_stats)

    with app.test_client() as client:
        login = client.post(
            "/login",
            data={"username": "admin-telematico", "password": "Admin1234!"},
            follow_redirects=True,
        )
        assert login.status_code == 200

        page = client.get("/telematico", follow_redirects=True)
        html = page.get_data(as_text=True)
        api_response = client.get("/api/v1/ui/telematico")
        payload = api_response.get_json()

    assert page.status_code == 200
    assert "<title>IUSENTRA</title>" in html  # il titolo della pagina lo scrive l'interfaccia React
    assert 'id="root"' in html
    assert api_response.status_code == 200
    assert payload["contracts"]["route_owner"] == "react_shell"
    assert payload["summary"]["total"] == 0
    assert any(
        notice["title"] == "Archivio telematico temporaneamente non disponibile"
        for notice in payload["notices"]
    )


def test_dashboard_telematico_resta_disponibile_se_backfill_fallisce(tmp_path: Path, monkeypatch):
    cfg = _cfg_web(tmp_path)
    _seed_pat_fascicolo(cfg)
    app = create_app(cfg)

    def broken_upsert_case(self, **fields):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(TelematicoWorkflowRepository, "upsert_case", broken_upsert_case)

    with app.test_client() as client:
        login = client.post(
            "/login",
            data={"username": "admin-telematico", "password": "Admin1234!"},
            follow_redirects=True,
        )
        assert login.status_code == 200

        page = client.get("/telematico", follow_redirects=True)
        html = page.get_data(as_text=True)
        api_response = client.get("/api/v1/ui/telematico")
        payload = api_response.get_json()

    assert page.status_code == 200
    assert "<title>IUSENTRA</title>" in html  # il titolo della pagina lo scrive l'interfaccia React
    assert 'id="root"' in html
    assert api_response.status_code == 200
    assert payload["contracts"]["route_owner"] == "react_shell"
    assert any(notice["title"] == "Allineamento parziale" for notice in payload["notices"])


def test_lex_guida_firma_digitale_usa_i_passaggi_del_gestionale(monkeypatch):
    from flask import Flask, g

    from lex.http_configurazione_firma import configurazione_firma_http_payload
    from web.services import react_telematico_bridge

    monkeypatch.setattr(react_telematico_bridge, "_local_signer_release_payload",
                        lambda: {"latestVersion": "1.2.3"})
    with Flask(__name__).test_request_context():
        domanda = "Mostra la guida alla firma digitale"
        assert "Accedi allo studio" in configurazione_firma_http_payload(domanda)["answer"]
        g.utente_corrente = object()
        esito = configurazione_firma_http_payload(domanda)
    guida, *passaggi = esito["lex_unified_chat"]["renderer_blocks"]
    assert guida["title"] == "Guida firma digitale"
    assert guida["fields"][0]["value"] == "1.2.3"
    assert {blocco["title"] for blocco in passaggi} >= {"Certificato e token", "Verifica Local Signer"}
    assert {
        azione["href"] for blocco in passaggi for azione in blocco.get("actions", [])
    } >= {f"/polisWeb/local-signer/setup/{sistema}" for sistema in ("windows", "macos", "linux")}


def test_lex_checklist_seleziona_il_canale_dal_nome_del_rito():
    from types import SimpleNamespace
    from flask import Flask, g

    from lex.http_checklist_deposito import checklist_deposito_http_payload

    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso == "telematico.leggi")
        generale = checklist_deposito_http_payload("Mostra i controlli prima del deposito")
        azioni = generale["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        assert len(azioni) == 4
        for istruzione in azioni:
            assert checklist_deposito_http_payload(istruzione["prompt"])["answer"].endswith(
                f" · {istruzione['prompt'].split()[-1]}."
            )
        amministrativo = checklist_deposito_http_payload("Mostrami i controlli prima del deposito per il TAR.")
        titoli = [blocco["title"] for blocco in amministrativo["lex_unified_chat"]["renderer_blocks"]]
        assert "Formweb e Portale Avvocato" in titoli
        tributario = checklist_deposito_http_payload("Consulta la checklist di deposito per il tributario")
        assert "Passaggi tributari" in [blocco["title"] for blocco in tributario["lex_unified_chat"]["renderer_blocks"]]


def test_lex_moduli_pat_filtra_il_catalogo_nativo():
    from types import SimpleNamespace
    from flask import Flask, g

    from lex.http_panoramica_pat_ptt import panoramica_pat_ptt_http_payload
    from pct.pat_moduli import PAT_MODULES

    modulo = PAT_MODULES[0]
    with Flask(__name__).test_request_context():
        richiesta = f"Mostra i moduli compilabili PAT cerca {modulo.id}"
        assert "non consente" in panoramica_pat_ptt_http_payload(richiesta)["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso == "telematico.leggi")
        risultato = panoramica_pat_ptt_http_payload(richiesta)["lex_unified_chat"]["renderer_blocks"]
        scheda, collegamento = risultato
        assert scheda["title"] == modulo.title
        assert scheda["actions"][0]["href"] == modulo.url
        assert collegamento["items"][0]["href"] == "/pat#moduli-pat"
        assert "Nessun modulo" in panoramica_pat_ptt_http_payload("Mostra i moduli PAT cerca inesistente999")["answer"]


def test_lex_catalogo_formweb_legge_sedi_codici_e_pagine():
    from types import SimpleNamespace
    from flask import Flask, g

    from lex.http_panoramica_pat_ptt import panoramica_pat_ptt_http_payload
    from pct.pat_formweb.catalogo import catalogo

    with Flask(__name__).test_request_context():
        richiesta = "Mostra il catalogo Formweb sedi cerca latina"
        assert "non consente" in panoramica_pat_ptt_http_payload(richiesta)["answer"]
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso == "telematico.leggi")
        [sede] = panoramica_pat_ptt_http_payload(richiesta)["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Codice", "value": "tar_lt"} in sede["fields"]
        prima = panoramica_pat_ptt_http_payload("Mostra il catalogo Formweb sedi")
        *righe, azioni = prima["lex_unified_chat"]["renderer_blocks"]
        seconda = panoramica_pat_ptt_http_payload(azioni["items"][0]["prompt"])
        assert righe[0]["title"] == catalogo()["sedi"][0]["descrizione"]
        assert seconda["lex_unified_chat"]["renderer_blocks"][0]["title"] == catalogo()["sedi"][8]["descrizione"]
        tributi = panoramica_pat_ptt_http_payload("Mostra il catalogo Formweb codici tributo cerca GA01")
        assert {"label": "Codice", "value": "GA01"} in tributi["lex_unified_chat"]["renderer_blocks"][0]["fields"]


def test_lex_catalogo_sigit_mostra_le_corti_e_le_voci_tributarie():
    from types import SimpleNamespace
    from flask import Flask, g

    from lex.http_panoramica_pat_ptt import panoramica_pat_ptt_http_payload
    from pct.ptt_sigit.catalogo import sede

    with Flask(__name__).test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=lambda permesso: permesso == "telematico.leggi")
        risultato = panoramica_pat_ptt_http_payload("Mostra il catalogo SIGIT corti cerca PBA")
        corte, = risultato["lex_unified_chat"]["renderer_blocks"]
        assert corte["title"] == sede("PBA")["nome"]
        assert {"label": "Codice", "value": "PBA"} in corte["fields"]
        assert corte["actions"][0]["href"] == sede("PBA")["fonte"]
        allegati = panoramica_pat_ptt_http_payload("Mostra il catalogo PTT allegati cerca atto impugnato")
        assert any(riga.get("title") == "ATTO IMPUGNATO" for riga in allegati["lex_unified_chat"]["renderer_blocks"])


def test_lex_centro_telematico_e_catalogo_pat_usano_i_dati_nativi(tmp_path, monkeypatch):
    import csv
    from io import StringIO

    from pct.clienti import GestioneClienti
    from pct.storage import StudioDB
    from pct.tenant import GestioneTenant
    from tests.test_lex_assistente_context_real_requests import _login, _seed_studio_con_moscato

    app, studio, admin = _seed_studio_con_moscato(tmp_path, multi_tenant=True)
    percorsi = GestioneTenant(app.config["TENANTS_REGISTRY"]).percorsi_dati(studio.slug, reconcile_aliases=False)
    db = StudioDB.get(percorsi["STUDIO_DB"])
    cliente, = GestioneClienti(db_path=percorsi["CLIENTI_DB"], studio_db=db).tutti()
    fascicoli = GestioneFascicoli(db_path=percorsi["FASCICOLI_DB"], documents_dir=percorsi["FASCICOLI_DOCS"], studio_db=db)
    pratica = fascicoli.nuovo("Ricorso amministrativo demo", TipoFascicolo.AMMINISTRATIVO, id_cliente=cliente.id,
                              tribunale="TAR Lazio", numero_rg="876", anno_rg=2026)
    fascicolo_id = pratica.id
    fascicoli.aggiorna(fascicolo_id, source="PAT", source_external_id="TAR-LAZIO:876:2026:RICORSO")

    with app.test_client() as client:
        _login(client, studio, admin)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        nativo = client.get("/api/v1/ui/telematico").get_json()
        centro = lex("Mostra il Centro Servizi Telematici")
        assert centro["query_type"] == "centro_telematico"
        schede = centro["lex_unified_chat"]["renderer_blocks"]
        assert {voce["label"] for voce in nativo["channels"]} <= {scheda["title"] for scheda in schede}
        pat = lex("Mostra la cabina telematica PAT")
        assert "PAT / SIGA" in str(pat["lex_unified_chat"]["renderer_blocks"])
        assert "PDP Penale" not in str(pat["lex_unified_chat"]["renderer_blocks"])
        assert lex("Mostra la cabina telematica PAT import incompleti")["query_type"] == "centro_telematico"

        cerca = "archivio telematico PAT cerca Ricorso amministrativo"
        filtrato = lex(f"Mostra l’{cerca}")
        assert filtrato["query_type"] == "catalogo_telematico"
        intestazione, pratica = filtrato["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Risultati", "value": "1"} in intestazione["fields"]
        assert fascicolo_id in pratica["actions"][0]["href"]
        assert "Nessun risultato" in lex("Mostra l’archivio telematico PAT cerca nome inesistente")["answer"]

        esportato = lex(f"Esporta l’{cerca}")
        assert "CSV pronto con 1" in esportato["answer"]
        scheda, = esportato["lex_unified_chat"]["renderer_blocks"]
        url = next(azione["href"] for azione in scheda["actions"] if azione["label"].startswith("Scarica CSV"))
        download = client.get(url)
        assert download.status_code == 200
        righe = list(csv.reader(StringIO(download.data.decode("utf-8-sig")), delimiter=";"))
        assert len(righe) == 2 and righe[1][:3] == [pratica["title"], "TAR Lazio · RG 876/2026", "PAT / SIGA"]

        permesso = type(admin).ha_permesso
        with monkeypatch.context() as limitato:
            limitato.setattr(type(admin), "ha_permesso", lambda utente, chiave: chiave != "clienti.leggi" and permesso(utente, chiave))
            riservata = lex(f"Mostra l’{cerca}")
            assert "Nessun risultato" in riservata["answer"] and fascicolo_id not in repr(riservata)
            centro_filtrato = lex("Mostra il Centro Servizi Telematici")
            assert "non consente" not in centro_filtrato["answer"] and fascicolo_id not in repr(centro_filtrato)
        with monkeypatch.context() as limitato:
            limitato.setattr(type(admin), "ha_permesso", lambda utente, chiave: chiave != "fascicoli.leggi" and permesso(utente, chiave))
            for domanda in ("Mostra il Centro Servizi Telematici", f"Mostra l’{cerca}", f"Esporta l’{cerca}"):
                risposta = lex(domanda)
                assert "non consente" in risposta["answer"]
                assert fascicolo_id not in repr(risposta) and "downloadUrl" not in repr(risposta)
