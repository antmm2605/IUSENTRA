import json
from datetime import date, timedelta
from pathlib import Path

from pct.agenda import Agenda, TipoAppuntamento
from pct.auth import GestioneUtenti, RuoloUtente
from pct.calendar_sync import GestioneCalendarSync
from pct.clienti import GestioneClienti, TipoCliente
from pct.fascicoli import GestioneFascicoli, TipoFascicolo
from pct.fatturazione import GestioneFatturazione, VoceParcella
from pct.pagamenti import GestionePagamenti
from pct.preventivi import GestionePreventivi, VocePreventivo
from pct.scadenziario import GestioneScadenziario, TipoTermine
from pct.telematico_workflow import TelematicoWorkflowRepository
from pct.timesheet import GestioneTimesheet, StatoTimesheet
from web.app import create_app


def _assert_react_shell(html: str) -> None:
    assert 'class="react-shell-document"' in html
    assert 'id="root"' in html
    assert "/static/react/assets/" in html


def _write_studio_config(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "studio": {
                    "nome": "Studio Operativo",
                    "avvocato": "Avv. Operativo",
                    "email": "studio@example.it",
                },
                "pec": {
                    "indirizzo": "studio@pec.example.it",
                    "smtp_host": "smtp.pec.example.it",
                },
                "smtp": {
                    "host": "smtp.office365.com",
                },
                "ai": {
                    "enabled": True,
                    "base_url": "http://127.0.0.1:11434/api",
                    "chat_model": "gemma3:1b",
                    "embed_model": "embeddinggemma:300m",
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def _cfg_web(tmp_path: Path) -> dict:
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
        "CALENDAR_SYNC_DB": str(tmp_path / "calendar_sync.json"),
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
        "GIURISPRUDENZA_DB": str(tmp_path / "giurisprudenza.json"),
        "WORKSPACE_INTELLIGENCE_DB": str(tmp_path / "workspace_intelligence.json"),
        "TEMPLATE_ATTI_DB": str(tmp_path / "template_atti" / "templates.json"),
        "PREVENTIVI_DB": str(tmp_path / "preventivi" / "preventivi.json"),
        "FATTURAZIONE_DB": str(tmp_path / "fatturazione" / "parcelle.json"),
        "PAGAMENTI_DIR": str(tmp_path / "pagamenti"),
        "TIMESHEET_DB": str(tmp_path / "timesheet" / "entries.json"),
        "TENANTS_REGISTRY": str(tmp_path / "tenants.json"),
        "STUDIO_DB": str(tmp_path / "studio.db"),
    }


def _seed_runtime(cfg: dict) -> str:
    utenti = GestioneUtenti(
        db_path=cfg["AUTH_DB"],
        audit_path=cfg["AUDIT_DB"],
        secret_key="test",
    )
    utenti.crea(
        username="admin-operativo",
        password="Admin1234!",
        ruolo=RuoloUtente.AMMINISTRATORE,
        email="admin@example.com",
    )
    utenti.crea(
        username="superadmin-operativo",
        password="Admin1234!",
        ruolo=RuoloUtente.SUPERADMIN,
        email="superadmin@example.com",
    )

    clienti = GestioneClienti(db_path=cfg["CLIENTI_DB"])
    cliente = clienti.nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Anna",
        cognome="Verdi",
        codice_fiscale="VRDNNA80A41H501Z",
        email="anna.verdi@example.com",
    )

    fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        titolo="Opposizione a decreto ingiuntivo",
        tipo=TipoFascicolo.CIVILE,
        id_cliente=cliente.id,
        nome_cliente=cliente.nome_completo,
        tribunale="Tribunale di Milano",
        numero_rg="1234",
        anno_rg=2026,
        oggetto="Opposizione e anatocismo",
    )

    agenda = Agenda(db_path=cfg["AGENDA_DB"])
    agenda.aggiungi(
        titolo="Udienza opposizione",
        tipo=TipoAppuntamento.UDIENZA,
        data_ora=f"{(date.today() + timedelta(days=2)).isoformat()}T09:30:00",
        durata_minuti=45,
        cliente=cliente.nome_completo,
        id_cliente=cliente.id,
        procedimento=fascicolo.numero,
        tribunale="Tribunale di Milano",
    )

    scadenziario = GestioneScadenziario(db_path=cfg["SCADENZIARIO_DB"])
    scadenziario.nuova(
        titolo="Deposita memoria integrativa",
        tipo=TipoTermine.DEPOSITO_MEMORIA,
        data_scadenza=(date.today() + timedelta(days=1)).isoformat(),
        id_fascicolo=fascicolo.id,
        perentorio=True,
    )

    GestioneTimesheet(db_path=cfg["TIMESHEET_DB"]).crea(
        descrizione="Analisi fascicolo e preparazione memoria",
        minuti=90,
        id_cliente=cliente.id,
        id_fascicolo=fascicolo.id,
        username="admin-operativo",
        valore_unitario=120.0,
        fatturabile=True,
        stato=StatoTimesheet.VALIDATO,
        note="Prima lavorazione operativa",
    )

    preventivi = GestionePreventivi(db_path=cfg["PREVENTIVI_DB"])
    preventivo = preventivi.crea_preventivo(
        id_cliente=cliente.id,
        id_fascicolo=fascicolo.id,
        oggetto="Preventivo opposizione a decreto ingiuntivo",
        voci=[VocePreventivo(descrizione="Fase introduttiva", importo=650.0)],
        creato_da="admin-operativo",
    )
    preventivi.crea_conferimento(
        id_cliente=cliente.id,
        id_preventivo=preventivo.id,
        id_fascicolo=fascicolo.id,
        oggetto=preventivo.oggetto,
        avvocato_referente="Avv. Operativo",
        compenso_pattuito=preventivo.totale,
        creato_da="admin-operativo",
    )

    GestioneFatturazione(db_path=cfg["FATTURAZIONE_DB"]).crea(
        id_cliente=cliente.id,
        id_fascicolo=fascicolo.id,
        creato_da="admin-operativo",
        voci=[VoceParcella(descrizione="Attivita' iniziale", quantita=1, prezzo_unitario=480.0)],
        note="Parcella iniziale cliente operativo",
    )
    GestionePagamenti(db_dir=cfg["PAGAMENTI_DIR"]).crea_link(
        id_parcella="demo-parcella",
        id_cliente=cliente.id,
        importo=480.0,
        descrizione="Saldo parcella demo",
    )

    sync = GestioneCalendarSync(db_path=cfg["CALENDAR_SYNC_DB"])
    profile = sync.create_profile(
        nome="Google Studio",
        provider="google",
        source_url="https://example.test/calendar.ics",
    )
    sync.update_profile(
        profile["id"],
        last_status="ok",
        last_sync_at=f"{date.today().isoformat()}T07:15:00",
        last_message="Creati 1, aggiornati 0, saltati 0, conflitti 0.",
    )

    repo = TelematicoWorkflowRepository(cfg["TELEMATICO_DB"])
    try:
        case = repo.upsert_case(
            practice_id=fascicolo.id,
            channel_family="ministero",
            service_code="polisweb_consultazione",
            office_name="Tribunale di Milano",
            register_type="RG",
            register_number="1234",
            register_year=2026,
            subject_name=cliente.nome_completo,
            counsel_name="Avv. Operativo",
            counsel_cf="CFAVVOCATO01",
            internal_status="manual_review_required",
            last_sync_at=f"{date.today().isoformat()}T08:10:00",
        )
        repo.add_event(
            case["id"],
            event_type="warning",
            title="Import incompleto dal portale",
            event_source="import",
            description="Manca il collegamento di due allegati da verificare.",
        )
    finally:
        repo.close()

    return fascicolo.id


def test_lex_operativo_e_control_tower_renderizzano(tmp_path: Path):
    cfg = _cfg_web(tmp_path)
    _write_studio_config(tmp_path / "config" / "studio.json")
    _seed_runtime(cfg)
    app = create_app(cfg)

    with app.test_client() as client:
        login = client.post(
            "/login",
            data={"username": "admin-operativo", "password": "Admin1234!"},
            follow_redirects=True,
        )
        assert login.status_code == 200

        react = client.get("/lex-operativo", headers={"Accept": "text/html"})
        assert "iusentra-react-bootstrap" in react.get_data(as_text=True)
        page = client.get("/lex-operativo?_legacy=1", follow_redirects=True)
        api = client.get("/api/lex-operativo")
        telematico = client.get("/telematico", follow_redirects=True)

    assert page.status_code == 200
    assert "iusentra-react-bootstrap" in page.get_data(as_text=True)
    payload = api.get_json()
    assert payload["ok"] is True
    assert payload["fascicolo"]["label"] == "Lex Fascicolo"
    assert payload["telematico"]["label"] == "Lex Telematico"
    assert "control_tower" in payload
    assert telematico.status_code == 200
    assert "react-shell-document" in telematico.get_data(as_text=True)


def test_superadmin_product_surfaces_renderizzano(tmp_path: Path):
    cfg = _cfg_web(tmp_path)
    _write_studio_config(tmp_path / "config" / "studio.json")
    _seed_runtime(cfg)
    app = create_app(cfg)

    with app.test_client() as client:
        login = client.post(
            "/login",
            data={"username": "superadmin-operativo", "password": "Admin1234!"},
            follow_redirects=True,
        )
        assert login.status_code == 200

        # Le viste classiche sono state tolte: ogni pagina si apre nell'applicazione React
        # di piattaforma e i suoi dati arrivano dal servizio della pagina.
        pagine = {
            "/admin/stato-installazione": "stato-installazione",
            "/admin/assistente-migrazione": "assistente-migrazione",
            "/admin/salute-sistema": "salute-sistema",
            "/admin/lex-scorecard": "lex-scorecard",
            "/admin/osservabilita": "osservabilita",
            "/admin/server-manutenzione": "server-manutenzione",
            "/admin/pianificazioni": "pianificazioni",
            "/admin/crash-test-operativo": "crash-test",
            "/admin/copertura-ai": "copertura-ai",
            "/admin/copertura-ai/review": "copertura-ai-revisione",
            "/admin/aggiornamenti-legali": "aggiornamenti-legali",
            "/admin/aggiornamenti-legali/fonti": "aggiornamenti-fonti",
            "/admin/aggiornamenti-legali/review": "aggiornamenti-revisione",
        }
        shell = {indirizzo: client.get(indirizzo, follow_redirects=True) for indirizzo in pagine}
        dati = {chiave: client.get(f"/api/v1/ui/piattaforma/{chiave}") for chiave in pagine.values()}
        classica = client.get("/admin/salute-sistema?_legacy=1", follow_redirects=True)
        news = client.get("/legal-intelligence/news", follow_redirects=True)

    for indirizzo, risposta in shell.items():
        assert risposta.status_code == 200, indirizzo
        assert 'id="piattaforma-react-root"' in risposta.get_data(as_text=True), indirizzo
    for chiave, risposta in dati.items():
        assert risposta.status_code == 200, chiave
        corpo = risposta.get_json()
        assert corpo["ok"] is True and corpo["page"] == chiave, chiave
        assert corpo["sections"], chiave
    menu = {voce["href"] for voce in dati["salute-sistema"].get_json()["menu"]}
    assert {"/admin/salute-sistema", "/admin/governance", "/admin/server-manutenzione", "/admin/pianificazioni"} <= menu
    # Anche con il vecchio parametro si apre la pagina React.
    assert 'id="piattaforma-react-root"' in classica.get_data(as_text=True)
    assert news.status_code == 200
    _assert_react_shell(news.get_data(as_text=True))


def test_superfici_cliente_fascicolo_e_timesheet_renderizzano_blocchi_operativi(tmp_path: Path):
    cfg = _cfg_web(tmp_path)
    _write_studio_config(tmp_path / "config" / "studio.json")
    fascicolo_id = _seed_runtime(cfg)
    app = create_app(cfg)

    clienti = GestioneClienti(db_path=cfg["CLIENTI_DB"])
    cliente = clienti.tutti()[0]

    with app.test_client() as client:
        login = client.post(
            "/login",
            data={"username": "admin-operativo", "password": "Admin1234!"},
            follow_redirects=True,
        )
        assert login.status_code == 200

        cartella = client.get(f"/clienti/{cliente.id}/cartella", follow_redirects=True)
        dettaglio = client.get(f"/fascicoli/{fascicolo_id}", follow_redirects=True)
        timesheet = client.get("/timesheet", follow_redirects=True)
        dashboard = client.get("/", follow_redirects=True)

    assert cartella.status_code == 200
    html_cartella = cartella.get_data(as_text=True)
    _assert_react_shell(html_cartella)

    assert dettaglio.status_code == 200
    html_fascicolo = dettaglio.get_data(as_text=True)
    _assert_react_shell(html_fascicolo)

    assert timesheet.status_code == 200
    html_timesheet = timesheet.get_data(as_text=True)
    _assert_react_shell(html_timesheet)

    assert dashboard.status_code == 200
    html_dashboard = dashboard.get_data(as_text=True)
    _assert_react_shell(html_dashboard)


def test_lex_osservabilita_rispetta_ambito_e_sezioni_native(monkeypatch):
    from types import SimpleNamespace

    from flask import Flask, g

    from lex.orchestrator_http import _harness_http_payload
    from web.services import react_piattaforma_pagine_sistema as sistema

    snapshot = {
        "summary": {"status_label": "Degrado registrato", "degraded": True, "errors": 1},
        "storage": {"default_mode": "SQLITE", "disk_used_percent": 30},
        "runtime": {"uptime_seconds": 18, "lex": {"first_token": {"avg_ms": 31, "p95_ms": 40}},
                    "http": {"buckets": [{"bucket": "agenda", "count": 6, "avg_ms": 1, "p95_ms": 2, "max_ms": 3}]}},
        "alerts": [{"family": "OCR", "normalized_code": "RALLENTAMENTO", "severity": "danger",
                    "operator_message": "Coda in attesa", "remediation": "Esamina i processi"}],
        "providers": {"local_ai": {"stato": "Disponibile"}},
        "ocr": {"in_coda": 8},
        "product": {"capabilities": [{"label": f"Funzione {n}", "status": "Operativa"} for n in range(10)]},
    }
    accessi = []

    def carica():
        accessi.append(True)
        return snapshot

    monkeypatch.setattr(sistema, "costruisci_osservabilita", carica)
    app = Flask(__name__)

    def lex(domanda):
        return _harness_http_payload(domanda, attachments=[], data={})

    def blocchi(payload):
        return payload["lex_unified_chat"]["renderer_blocks"]

    domanda = "Mostra l’osservabilità della piattaforma"
    with app.test_request_context():
        utente = SimpleNamespace(is_superadmin=False, ha_permesso=lambda _: False)
        g.utente_corrente = utente
        assert "richiede un account amministratore" in lex(domanda)["answer"]
        utente.ha_permesso = lambda p: p == "audit.leggi"
        assert blocchi(lex(domanda))[0]["items"][0]["href"] == "/registro-attivita"
        assert accessi == []
        utente.is_superadmin = True

        prima = lex(domanda)
        assert prima["query_type"] == "osservabilita_piattaforma"
        assert blocchi(prima)[-1]["items"][0]["href"] == "/admin/osservabilita"
        dati_nativi = sistema.osservabilita(snapshot)["sections"][0]["items"]
        assert blocchi(prima)[0]["fields"] == [
            {"label": riga["label"], "value": riga["value"]} for riga in dati_nativi if riga["value"]
        ]
        avvisi = blocchi(lex(domanda + " avvisi"))
        assert "RALLENTAMENTO" in avvisi[0]["title"]
        assert "Coda in attesa" in avvisi[0]["fields"][-1]["value"]
        endpoint = blocchi(lex(domanda + " endpoint"))[0]
        assert endpoint["title"] == "agenda"
        assert {"label": "Campioni", "value": "6"} in endpoint["fields"]
        assert blocchi(lex(domanda + " ai locale"))[0]["fields"][0]["value"] == "Disponibile"
        assert blocchi(lex(domanda + " OCR"))[0]["fields"][0]["value"] == "8"
        funzioni = blocchi(lex(domanda + " funzioni"))
        assert len(funzioni[:-1]) == 8
        prossima = funzioni[-1]["items"][-1]["prompt"]
        assert [riga["title"] for riga in blocchi(lex(prossima))[:-1]] == ["Funzione 8", "Funzione 9"]
        assert "Ultima pagina disponibile 2" in lex(domanda + " funzioni pagina 3")["answer"]

        snapshot["alerts"] = []
        assert blocchi(lex(domanda + " avvisi"))[0]["items"]
        snapshot["runtime"]["http"]["buckets"] = []
        assert "Nessun campione HTTP" in blocchi(lex(domanda + " endpoint"))[0]["items"][0]

        def indisponibile():
            raise ValueError("Origine non disponibile di prova")

        monkeypatch.setattr(sistema, "costruisci_osservabilita", indisponibile)
        assert "non sono disponibili" in lex(domanda)["answer"]
