from __future__ import annotations

import threading
from pathlib import Path

import pytest

from pct.config_studio import ConfigPEC, ConfigSMTP, ConfigStudio, GestioneConfigStudio
from pct.email_client import GestioneEmailRicevute
from tests.mailbox_test_support import sql_mailbox
from tests.test_email_client import _autentica_admin_session, _cfg_web
from web.app import create_app
from web.services import mailbox_sync_runtime as runtime
from web.services.tenant_paths import TenantDataPathError


def _paths(tmp_path: Path) -> dict[str, str]:
    return {
        "EMAIL_CASELLA_DB": str(tmp_path / "email" / "casella.json"),
        "EMAIL_ORDINARIA_DB": str(tmp_path / "email" / "ordinaria.json"),
        "STUDIO_CONFIG": str(tmp_path / "config" / "studio.json"),
        "FASCICOLI_DB": str(tmp_path / "fascicoli" / "fascicoli.json"),
        "FASCICOLI_DOCS": str(tmp_path / "fascicoli" / "documenti"),
        "FASCICOLI_ARCH": str(tmp_path / "fascicoli" / "archivio"),
        "AUTH_DB": str(tmp_path / "auth" / "utenti.json"),
        "AUDIT_DB": str(tmp_path / "auth" / "audit.json"),
        "MESSAGGI_DB": str(tmp_path / "messaggi" / "storico.json"),
        "STUDIO_DB": str(tmp_path / "studio.db"),
    }


def test_mailbox_sync_runtime_salti_ravvicinati_per_cooldown(tmp_path, monkeypatch):
    runtime.clear_mailbox_sync_runtime_state()
    calls: list[str] = []

    def _fake_pec(ctx, **_kwargs):
        calls.append(f"pec:{ctx.tenant_label}")
        return {"ok": True, "nuove": 1}

    def _fake_ordinary(ctx, **_kwargs):
        calls.append(f"ordinary:{ctx.tenant_label}")
        return {"ok": True, "nuove": 2}

    monkeypatch.setattr(runtime, "run_pec_mailbox_sync", _fake_pec)
    monkeypatch.setattr(runtime, "run_ordinary_mailbox_sync", _fake_ordinary)

    first = runtime.sync_mailboxes_for_paths(_paths(tmp_path), tenant_label="studio-a", cooldown_seconds=180)
    second = runtime.sync_mailboxes_for_paths(_paths(tmp_path), tenant_label="studio-a", cooldown_seconds=180)

    assert first["pec"]["skipped"] is False
    assert first["ordinary"]["skipped"] is False
    assert second["pec"]["skipped"] is True
    assert second["pec"]["reason"] == "cooldown"
    assert second["ordinary"]["skipped"] is True
    assert calls == ["pec:studio-a", "ordinary:studio-a"]


def test_mailbox_sync_runtime_applica_limite_automatico(tmp_path, monkeypatch):
    runtime.clear_mailbox_sync_runtime_state()
    observed: list[tuple[str, int, bool]] = []

    def _fake_pec(ctx, *, limite: int, incremental_only: bool):
        observed.append(("pec", limite, incremental_only))
        return {"ok": True, "nuove": 1}

    def _fake_ordinary(ctx, *, limite: int, incremental_only: bool):
        observed.append(("ordinary", limite, incremental_only))
        return {"ok": True, "nuove": 2}

    monkeypatch.setattr(runtime, "run_pec_mailbox_sync", _fake_pec)
    monkeypatch.setattr(runtime, "run_ordinary_mailbox_sync", _fake_ordinary)

    report = runtime.sync_mailboxes_for_paths(
        _paths(tmp_path),
        tenant_label="studio-a",
        cooldown_seconds=0,
        limite=25,
    )

    assert report["pec"]["skipped"] is False
    assert report["ordinary"]["skipped"] is False
    assert observed == [("pec", 25, True), ("ordinary", 25, True)]


def test_mailbox_sync_runtime_incrementale_per_pec_e_ordinaria(tmp_path, monkeypatch):
    runtime.clear_mailbox_sync_runtime_state()
    observed: list[tuple[str, int, bool]] = []

    def _fake_pec(ctx, *, limite: int, incremental_only: bool):
        observed.append(("pec", limite, incremental_only))
        return {"ok": True, "nuove": 1}

    def _fake_ordinary(ctx, *, limite: int, incremental_only: bool):
        observed.append(("ordinary", limite, incremental_only))
        return {"ok": True, "nuove": 2}

    monkeypatch.setattr(runtime, "run_pec_mailbox_sync", _fake_pec)
    monkeypatch.setattr(runtime, "run_ordinary_mailbox_sync", _fake_ordinary)

    report = runtime.sync_mailboxes_for_paths(
        _paths(tmp_path),
        tenant_label="studio-a",
        cooldown_seconds=0,
        limite=25,
        incremental_only=True,
    )

    assert report["pec"]["skipped"] is False
    assert report["ordinary"]["skipped"] is False
    assert observed == [("pec", 25, True), ("ordinary", 25, True)]


def test_mailbox_sync_runtime_lock_concorrente_salti_already_running(tmp_path, monkeypatch):
    runtime.clear_mailbox_sync_runtime_state()
    entered = threading.Event()
    release = threading.Event()

    def _blocking_pec(ctx, **_kwargs):
        entered.set()
        release.wait(timeout=5)
        return {"ok": True}

    monkeypatch.setattr(runtime, "run_pec_mailbox_sync", _blocking_pec)
    monkeypatch.setattr(runtime, "run_ordinary_mailbox_sync", lambda ctx, **_kwargs: {"ok": True})
    paths = _paths(tmp_path)
    result_holder: dict[str, object] = {}

    thread = threading.Thread(
        target=lambda: result_holder.setdefault("first", runtime.sync_mailboxes_for_paths(paths, tenant_label="studio-a", cooldown_seconds=0)),
        daemon=True,
    )
    thread.start()
    assert entered.wait(timeout=5)

    second = runtime.sync_mailboxes_for_paths(paths, tenant_label="studio-a", cooldown_seconds=0)
    release.set()
    thread.join(timeout=5)

    assert second["pec"]["skipped"] is True
    assert second["pec"]["reason"] == "already_running"
    assert result_holder["first"]["pec"]["skipped"] is False


def test_dashboard_sync_mailboxes_endpoint_invalida_cache(tmp_path, monkeypatch):
    runtime.clear_mailbox_sync_runtime_state()
    cfg = _cfg_web(tmp_path)
    cfg["MULTI_TENANT"] = False
    app = create_app(cfg)
    app.config["API_KEY"] = "react-test-key"
    headers = {"X-API-Key": "react-test-key"}

    monkeypatch.setattr(runtime, "run_pec_mailbox_sync", lambda ctx, **_kwargs: {"ok": True, "nuove": 0})
    monkeypatch.setattr(runtime, "run_ordinary_mailbox_sync", lambda ctx, **_kwargs: {"ok": True, "nuove": 0})

    with app.test_client() as client:
        first = client.get("/api/v1/ui/dashboard", headers=headers)
        second = client.get("/api/v1/ui/dashboard", headers=headers)
        sync = client.post("/api/v1/ui/dashboard/sync-mailboxes", headers=headers)
        after_sync = client.get("/api/v1/ui/dashboard", headers=headers)

    assert first.status_code == 200
    assert second.headers["X-IUSENTRA-Cache"] == "HIT"
    assert sync.status_code == 200
    assert sync.get_json()["pec"]["skipped"] is False
    assert after_sync.headers["X-IUSENTRA-Cache"] == "MISS"
    assert after_sync.get_json()["cache"]["ttl_seconds"] == 60


def test_route_manuali_sincronizzazione_restano_compatibili(tmp_path, monkeypatch):
    cfg = _cfg_web(tmp_path)
    cfg["MULTI_TENANT"] = False
    app = create_app(cfg)

    import web.blueprints.email_client as email_client_routes
    import web.blueprints.email_ordinaria as email_ordinaria_routes

    monkeypatch.setattr(email_client_routes, "run_pec_mailbox_sync", lambda: {"ok": True, "messaggio": "PEC ok"})
    monkeypatch.setattr(email_ordinaria_routes, "run_ordinary_mailbox_sync", lambda: {"ok": True, "messaggio": "SMTP ok"})

    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)
        pec = client.post("/email/sincronizza")
        ordinary = client.post("/email-ordinaria/sincronizza")

    assert pec.status_code == 200
    assert pec.get_json()["messaggio"] == "Sincronizzazione PEC completata."
    assert ordinary.status_code == 200
    assert ordinary.get_json()["messaggio"] == "Sincronizzazione email ordinaria completata."


def test_sync_pec_e_ordinaria_usano_database_separati(tmp_path, monkeypatch):
    runtime.clear_mailbox_sync_runtime_state()
    paths = _paths(tmp_path)
    GestioneConfigStudio(paths["STUDIO_CONFIG"]).aggiorna(
        ConfigStudio(
            smtp=ConfigSMTP(
                host="smtp.example.it",
                port=587,
                username="studio@example.it",
                password="segreta",
                imap_host="imap.example.it",
                imap_port=993,
                imap_use_ssl=True,
            )
        )
    )
    # Le caselle sono SQL: il test le crea vuote in modo esplicito, mai da mirror.
    sql_mailbox(paths["EMAIL_CASELLA_DB"])
    sql_mailbox(paths["EMAIL_ORDINARIA_DB"])
    ctx = runtime.mailbox_context_from_paths(paths, tenant_label="studio-a")
    observed: list[str] = []

    def _fake_sync(self, **kwargs):
        observed.append(str(self.db_path))
        return {"nuove": 0, "allegati_salvati": 0, "errore": ""}

    monkeypatch.setattr(GestioneEmailRicevute, "sincronizza_imap", _fake_sync)

    assert runtime.run_pec_mailbox_sync(ctx)["ok"] is True
    assert runtime.run_ordinary_mailbox_sync(ctx)["ok"] is True
    assert observed == [paths["EMAIL_CASELLA_DB"], paths["EMAIL_ORDINARIA_DB"]]


def test_sync_pec_automatico_aggiorna_depositi_e_cancelleria(tmp_path, monkeypatch):
    runtime.clear_mailbox_sync_runtime_state()
    paths = _paths(tmp_path)
    GestioneConfigStudio(paths["STUDIO_CONFIG"]).aggiorna(
        ConfigStudio(
            pec=ConfigPEC(
                indirizzo="studio@example.invalid",
                password="segreta",
                smtp_host="smtp.example.invalid",
                smtp_port=465,
                imap_host="imap.example.invalid",
                imap_port=993,
                use_ssl=True,
            )
        )
    )
    sql_mailbox(paths["EMAIL_CASELLA_DB"])
    ctx = runtime.mailbox_context_from_paths(paths, tenant_label="studio-a")
    observed: dict[str, str] = {}

    def _fake_workflow(gestione_email, gestione_fascicoli, config_pec, **kwargs):
        observed["email_db"] = str(gestione_email.db_path)
        observed["fascicoli_db"] = str(gestione_fascicoli.db_path)
        assert gestione_fascicoli._studio_db is gestione_email.repository.db
        observed["state_path"] = str(kwargs.get("state_path", ""))
        observed["incremental_only"] = str(bool(kwargs.get("incremental_only")))
        observed["pec"] = config_pec.indirizzo
        return {
            "sync": {"nuove": 1, "pst_trovate": 1, "allegati_salvati": 0, "errore": ""},
            "auto_esiti": ["Fascicolo RG 1/2026: deposito aggiornato"],
            "poll": {"trovati": 1, "associati": 1, "duplicati": 0, "errori": 0},
        }

    monkeypatch.setattr("pct.email_client.sincronizza_pec_e_fascicoli", _fake_workflow)

    result = runtime.run_pec_mailbox_sync(ctx, limite=25)

    assert result["ok"] is True
    assert result["nuove"] == 1
    assert result["pst_trovate"] == 1
    assert result["esiti_aggiornati"] == 1
    assert result["comunicazioni_cancelleria"] == 1
    assert observed["email_db"] == paths["EMAIL_CASELLA_DB"]
    assert observed["fascicoli_db"] == paths["FASCICOLI_DB"]
    assert observed["pec"] == "studio@example.invalid"
    assert observed["incremental_only"] == "True"
    assert observed["state_path"].endswith("pec_cancelleria_state.json")


def test_mailbox_sync_multi_tenant_blocca_path_email_globali(tmp_path):
    app = create_app({**_cfg_web(tmp_path / "root"), "MULTI_TENANT": True})
    tenant_root = tmp_path / "tenants" / "studio-a"
    paths = _paths(tenant_root)
    paths["EMAIL_CASELLA_DB"] = str(tmp_path / "email" / "casella.json")

    with app.app_context(), pytest.raises(TenantDataPathError):
        ctx = runtime.mailbox_context_from_paths(paths, tenant_label="studio-a")
        runtime.run_pec_mailbox_sync(ctx)


def test_lex_sincronizza_solo_la_casella_confermata(tmp_path, monkeypatch):
    import json
    import web.blueprints.email_client as email_client_routes
    import web.blueprints.email_ordinaria as email_ordinaria_routes

    cfg = _cfg_web(tmp_path)
    cfg["MULTI_TENANT"] = False
    app = create_app(cfg)
    chiamate = []

    def sincronizza(canale, esito):
        chiamate.append(canale)
        return esito

    monkeypatch.setattr(email_client_routes, "run_pec_mailbox_sync", lambda: sincronizza(
        "pec", {"ok": True, "nuove": 4, "totale": 25, "pst_trovate": 2, "esiti_aggiornati": 1},
    ))
    monkeypatch.setattr(email_ordinaria_routes, "run_ordinary_mailbox_sync", lambda: sincronizza(
        "ordinaria", {"ok": True, "errore": "Errore IMAP riservato"},
    ))

    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        def chiedi(domanda):
            response = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": domanda}]})
            riga = next(r for r in response.get_data(as_text=True).splitlines() if r.startswith("data: {"))
            return json.loads(riga[6:])["payload"]

        def conferma(payload):
            return payload["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]

        comando = conferma(chiedi("Sincronizza la casella PEC"))
        assert not chiamate
        esito = chiedi(comando)
        assert esito["answer"] == "Sincronizzazione PEC completata."
        campi = esito["lex_unified_chat"]["renderer_blocks"][0]["fields"]
        assert {"label": "Nuovi messaggi", "value": "4"} in campi
        assert {"label": "Esiti aggiornati", "value": "1"} in campi
        assert "non è più disponibile" in chiedi(comando)["answer"]
        comando = conferma(chiedi("Sincronizza la posta ordinaria"))
        esito = chiedi(comando)
        assert "non completata" in esito["answer"] and "Errore IMAP riservato" not in str(esito)
        assert chiamate == ["pec", "ordinaria"]
        from types import SimpleNamespace
        import pct.email_client as motore_esiti

        monkeypatch.setattr(email_client_routes, "_get_gestore", lambda: SimpleNamespace())
        monkeypatch.setattr(email_client_routes, "_auto_esiti", lambda _: chiamate.append("esiti") or [])
        monkeypatch.setattr(email_client_routes, "_riassunto_auto_esiti_route", lambda *_: {
            "aggiornati": 3, "non_abbinati": 2, "pst_in_attesa": 2, "errori": 0,
        })
        monkeypatch.setattr(email_client_routes, "_get_fascicoli", lambda: None)

        def cancelleria_interrotta(*_):
            raise RuntimeError("dettaglio tecnico riservato")

        monkeypatch.setattr(motore_esiti, "aggiorna_comunicazioni_cancelleria_da_email", cancelleria_interrotta)
        comando = conferma(chiedi("Aggiorna gli esiti dei depositi dalle PEC già ricevute"))
        assert chiamate == ["pec", "ordinaria"]
        esito = chiedi(comando)
        assert "3 esiti deposito aggiornati" in esito["answer"]
        assert "non sono state elaborate completamente" in esito["answer"]
        assert "dettaglio tecnico riservato" not in str(esito)
        assert chiamate == ["pec", "ordinaria", "esiti"]


def test_lex_cestino_posta_conferma_selezione_e_isola_le_caselle(tmp_path, monkeypatch):
    import json
    from pct.auth import Utente
    from pct.email_client import CartellaEmail, EmailRicevuta

    cfg = _cfg_web(tmp_path)
    cfg["MULTI_TENANT"] = False
    app = create_app(cfg)
    pec_path = cfg["EMAIL_CASELLA_DB"]
    ordinaria_path = cfg.get("EMAIL_ORDINARIA_DB") or str(Path(pec_path).with_name("ordinaria.json"))
    sql_mailbox(pec_path).aggiungi(EmailRicevuta(id="PEC-A", oggetto="Pec nel cestino", cartella=CartellaEmail.CESTINO))
    sql_mailbox(pec_path).aggiungi(EmailRicevuta(id="PEC-INBOX", oggetto="Pec ricevuta", cartella=CartellaEmail.INBOX))
    sql_mailbox(ordinaria_path).aggiungi(EmailRicevuta(id="ORD-A", oggetto="Ordinaria", cartella=CartellaEmail.CESTINO))

    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        def chiedi(domanda):
            response = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": domanda}]})
            riga = next(r for r in response.get_data(as_text=True).splitlines() if r.startswith("data: {"))
            return json.loads(riga[6:])["payload"]

        def conferma(payload):
            return payload["lex_unified_chat"]["renderer_blocks"][-1]["items"][-1]["prompt"]

        domanda = "Svuota il cestino della PEC"
        proposta = chiedi(domanda)
        assert "eliminazione definitiva di 1 messaggio" in proposta["answer"]
        assert sql_mailbox(pec_path).ids_nel_cestino() == ["PEC-A"]
        sql_mailbox(pec_path).aggiungi(EmailRicevuta(id="PEC-B", oggetto="Aggiunta dopo l’anteprima", cartella=CartellaEmail.CESTINO))
        assert "Il cestino è cambiato" in chiedi(conferma(proposta))["answer"]
        assert sql_mailbox(pec_path).ids_nel_cestino() == ["PEC-A", "PEC-B"]
        comando = conferma(chiedi(domanda))
        permesso = Utente.ha_permesso
        with monkeypatch.context() as limitato:
            limitato.setattr(Utente, "ha_permesso", lambda utente, chiave: chiave != "admin.configura" and permesso(utente, chiave))
            assert "non consente di svuotare" in chiedi(comando)["answer"]
            assert sql_mailbox(pec_path).ids_nel_cestino() == ["PEC-A", "PEC-B"]
        assert "Messaggi eliminati: 2" in chiedi(comando)["answer"]
        assert "non è più disponibile" in chiedi(comando)["answer"]
        assert "è vuoto" in chiedi(domanda)["answer"]
        assert sql_mailbox(pec_path).ids_nel_cestino() == []
        assert sql_mailbox(pec_path).get_readonly("PEC-INBOX") is not None
        assert sql_mailbox(ordinaria_path).ids_nel_cestino() == ["ORD-A"]


def test_lex_operazioni_multiple_posta_passano_dal_servizio_nativo(tmp_path):
    import json
    from pct.email_client import CartellaEmail, EmailRicevuta

    cfg = _cfg_web(tmp_path)
    cfg["MULTI_TENANT"] = False
    app = create_app(cfg)
    pec_path = cfg["EMAIL_CASELLA_DB"]
    ordinaria_path = cfg.get("EMAIL_ORDINARIA_DB") or str(Path(pec_path).with_name("ordinaria.json"))
    for ident in ("A1", "A2", "A3"):
        sql_mailbox(pec_path).aggiungi(EmailRicevuta(id=ident, oggetto=f"PEC {ident}", cartella=CartellaEmail.INBOX))
    sql_mailbox(ordinaria_path).aggiungi(EmailRicevuta(id="A1", oggetto="Email omonima", mittente="Persona di prova <fonte@example.test>", data="2026-03-08T10:00:00", cartella=CartellaEmail.INBOX))

    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        def chiedi(domanda):
            response = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": domanda}]})
            riga = next(r for r in response.get_data(as_text=True).splitlines() if r.startswith("data: {"))
            return json.loads(riga[6:])["payload"]

        def azione(domanda):
            proposta = chiedi(domanda)
            return proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]

        assert "non è disponibile nella casella" in chiedi("Segna come letti i messaggi PEC id A1, inesistente")["answer"]
        assert "Indica un solo ID" in chiedi("Segna come non letti i messaggi PEC id A1, A2")["answer"]
        filtro = 'Segna come letti tutti i messaggi PEC con oggetto "PEC A"'
        proposta = chiedi(filtro)
        scheda = proposta["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Messaggi selezionati", "value": "3"} in scheda["fields"]
        assert sql_mailbox(pec_path).get_readonly("A1").stato == "NON_LETTA"
        conferma_filtro = azione(filtro)
        sql_mailbox(pec_path).aggiungi(EmailRicevuta(id="A4", oggetto="PEC A4", cartella=CartellaEmail.INBOX))
        assert "selezione è cambiata" in chiedi(conferma_filtro)["answer"]
        assert sql_mailbox(pec_path).get_readonly("A4").stato == "NON_LETTA"
        sql_mailbox(pec_path).sposta_cestino("A4")
        assert "non è più disponibile" in chiedi(conferma_filtro)["answer"]
        gestore_ordinaria = sql_mailbox(ordinaria_path)
        ids_ordinaria = ["A1", *(f"M{i:02}" for i in range(52))]
        for identificativo in ids_ordinaria[1:]:
            gestore_ordinaria.aggiungi(EmailRicevuta(
                id=identificativo, oggetto=f"Email {identificativo}",
                mittente="Persona di prova <fonte@example.test>", data="2026-03-08T10:00:00", cartella=CartellaEmail.INBOX,
            ))
        gestore_ordinaria.aggiungi(EmailRicevuta(
            id="FUORI_DATA", oggetto="Email precedente", mittente="Persona di prova <fonte@example.test>",
            data="1999-12-31T23:59:59", cartella=CartellaEmail.INBOX,
        ))
        ordinaria = ('Segna come lette tutte le email ordinarie con mittente "fonte@example.test" '
                     'non lette dal 2000-01-01 al 2099-12-31')
        assert "date valide" in chiedi(ordinaria.replace("2099-12-31", "2099-02-31"))["answer"]
        assert "almeno un criterio" in chiedi("Segna come lette tutte le email ordinarie")["answer"]
        assert "senza indicare una pagina" in chiedi(ordinaria + " pagina 2")["answer"]
        assert "virgolette" in chiedi(ordinaria.replace('"fonte@example.test"', 'fonte@example.test'))["answer"]
        assert "posta in arrivo" in chiedi(ordinaria.replace("non lette", "non lette cartella cestino"))["answer"]
        blocchi = chiedi(ordinaria)["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Messaggi selezionati", "value": "53"} in blocchi[0]["fields"]
        assert len(blocchi) == 10  # Riepilogo, otto messaggi e azioni.
        conferma_ordinaria = blocchi[-1]["items"][0]["prompt"]
        assert "53" in chiedi(conferma_ordinaria)["answer"]
        assert all(gestore_ordinaria.get_readonly(identificativo).stato == "LETTA" for identificativo in ids_ordinaria)
        assert gestore_ordinaria.get_readonly("FUORI_DATA").stato == "NON_LETTA"
        gestore_ordinaria.aggiungi(EmailRicevuta(
            id="INVIATO", oggetto="Email inviata", cartella=CartellaEmail.INVIATI,
        ))
        tutta_la_posta = "Segna come lette tutte le email ordinarie nella posta in arrivo"
        blocchi_tutta_la_posta = chiedi(tutta_la_posta)["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Cartella", "value": "Posta in arrivo"} in blocchi_tutta_la_posta[0]["fields"]
        assert {"label": "Messaggi selezionati", "value": "54"} in blocchi_tutta_la_posta[0]["fields"]
        assert gestore_ordinaria.get_readonly("FUORI_DATA").stato == "NON_LETTA"
        conferma_tutto = blocchi_tutta_la_posta[-1]["items"][0]["prompt"]
        assert "1 messaggio" in chiedi(conferma_tutto)["answer"]
        assert gestore_ordinaria.get_readonly("FUORI_DATA").stato == "LETTA"
        assert gestore_ordinaria.get_readonly("INVIATO").stato == "NON_LETTA"
        assert sql_mailbox(pec_path).get_readonly("A1").stato == "NON_LETTA"
        comando = azione("Segna come letti i messaggi PEC id A1, A2")
        assert sql_mailbox(pec_path).get_readonly("A1").stato == "NON_LETTA"
        esito = chiedi(comando)
        assert sql_mailbox(pec_path).get_readonly("A1").stato == "LETTA", esito
        assert sql_mailbox(pec_path).get_readonly("A2").stato == "LETTA"
        assert sql_mailbox(pec_path).get_readonly("A3").stato == "NON_LETTA"
        assert "fuori dalla cartella" in chiedi("Elimina definitivamente i messaggi PEC id A1, A2")["answer"]
        comando = azione("Sposta nel cestino i messaggi PEC id A1, A2")
        assert "spostati nel cestino" in chiedi(comando)["answer"]
        assert sql_mailbox(pec_path).ids_nel_cestino() == ["A1", "A2", "A4"]
        assert "già nel cestino" in chiedi("Sposta nel cestino i messaggi PEC id A1, A3")["answer"]
        assert sql_mailbox(pec_path).get_readonly("A3").cartella == CartellaEmail.INBOX
        comando = azione("Elimina definitivamente i messaggi PEC id A1, A2")
        sql_mailbox(pec_path).ripristina("A2")
        assert "selezione è cambiata" in chiedi(comando)["answer"]
        comando = azione("Elimina definitivamente il messaggio PEC id A1")
        assert "eliminato definitivamente" in chiedi(comando)["answer"]
        assert sql_mailbox(pec_path).get_readonly("A1") is None
        assert sql_mailbox(pec_path).get_readonly("A2").cartella == CartellaEmail.INBOX
        assert sql_mailbox(ordinaria_path).get_readonly("A1").cartella == CartellaEmail.INBOX

        comando = azione("Segna come non letto il messaggio PEC id A2")
        assert sql_mailbox(pec_path).get_readonly("A2").stato == "LETTA"
        assert "segnato come non letto" in chiedi(comando)["answer"]
        assert sql_mailbox(pec_path).get_readonly("A2").stato == "NON_LETTA"
        sql_mailbox(ordinaria_path).sposta_cestino("A1")
        comando = azione("Ripristina dal cestino il messaggio email ordinaria id A1")
        assert sql_mailbox(ordinaria_path).ids_nel_cestino() == ["A1"]
        assert "ripristinato dal cestino" in chiedi(comando)["answer"]
        assert sql_mailbox(ordinaria_path).get_readonly("A1").cartella == CartellaEmail.INBOX
        assert sql_mailbox(pec_path).get_readonly("A1") is None

        from urllib.parse import parse_qs, urlsplit

        risposta = chiedi('Rispondi all’email ordinaria id A1 con testo "Ho ricevuto il messaggio."')
        assert "Risposta preparata per il mittente" in risposta["answer"]
        azioni = risposta["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        bozza = urlsplit(azioni[0]["href"])
        parametri = parse_qs(bozza.fragment.split("?", 1)[1])
        assert bozza.path == "/email-ordinaria/scrivi"
        assert parametri == {
            "a": ["fonte@example.test"], "oggetto": ["Re: Email omonima"], "corpo": ["Ho ricevuto il messaggio."],
        }
        originale = urlsplit(azioni[1]["href"])
        assert originale.path == "/email-ordinaria/" and parse_qs(originale.query)["id"] == ["A1"]


def test_lex_legge_corpo_allegati_e_omonimi_dalla_casella_sql(tmp_path, monkeypatch):
    from hashlib import sha256

    import fitz

    from pct.auth import Utente
    from pct.email_client import CartellaEmail, EmailRicevuta
    from pct.email_sql_client import GestioneEmailSQL
    from web.services.document_ocr_documento import MAX_DOCUMENTO_BYTES

    cfg = _cfg_web(tmp_path)
    cfg["MULTI_TENANT"] = False
    app = create_app(cfg)
    pec_path = cfg["EMAIL_CASELLA_DB"]
    ordinaria_path = cfg.get("EMAIL_ORDINARIA_DB") or str(Path(pec_path).with_name("ordinaria.json"))
    casella = sql_mailbox(ordinaria_path)
    sql_mailbox(pec_path).aggiungi(EmailRicevuta(
        id="uguale", oggetto="Riscontro PEC", mittente="pec@example.test", corpo_testo="Testo dall’altra casella.",
    ))
    with fitz.open() as pdf:
        pdf.new_page().insert_text(
            (50, 50),
            "TRIBUNALE DI PROVA\nIl giudice accoglie la domanda di collaudo.\n"
            "La decisione riguarda i documenti acquisiti e le richieste illustrate dalle parti.",
        )
        documento = pdf.tobytes()
    file = {"nome": "Decisione.pdf", "size": len(documento), "mime": "application/pdf",
            **casella._salva_allegato("uguale", "Decisione.pdf", documento)}
    casella.aggiungi(EmailRicevuta(
        id="uguale", oggetto="Riscontro ordinario", mittente="Fonte <fonte@example.test>",
        destinatari="studio@example.test", data="2026-03-08T10:00:00+01:00",
        corpo_testo="Corpo controllato. " * 251 + "Ultima parte del corpo.", allegati=[file, file],
    ))
    casella.aggiungi(EmailRicevuta(id="seconda", oggetto="Riscontro ordinario", mittente="altro@example.test"))
    omonimi = {f"riscontro-{i:02}": f"Corpo preciso del messaggio {i}." for i in range(10)}
    for ident, corpo in omonimi.items():
        casella.aggiungi(EmailRicevuta(id=ident, oggetto="Riscontro ordinario", data="2026-03-10T12:00:00", corpo_testo=corpo))
    sql_mailbox(pec_path).aggiungi(EmailRicevuta(id="pec-estranea", oggetto="Riscontro ordinario"))
    casella.aggiungi(EmailRicevuta(id="cestino", oggetto="Messaggio cestinato", cartella=CartellaEmail.CESTINO))
    invalido = b"Allegato senza struttura PDF"
    corrotto = casella._salva_allegato("allegati-da-verificare", "Corrotto.pdf", invalido)
    casella.aggiungi(EmailRicevuta(
        id="allegati-da-verificare", oggetto="Formati da verificare", allegati=[
            {"nome": "Grande.pdf", "size": MAX_DOCUMENTO_BYTES + 1, "mime": "application/pdf"},
            {"nome": "Assente.pdf", "mime": "application/pdf"},
            {**corrotto, "nome": "Corrotto.pdf", "size": len(invalido), "mime": "application/pdf"},
        ],
    ))

    with app.test_client() as client:
        _autentica_admin_session(app, client, cfg)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        def blocchi(payload):
            return payload["lex_unified_chat"]["renderer_blocks"]

        domanda = "Leggi il corpo dell’email ordinaria con id uguale"
        ricerca = "Leggi l’email ordinaria con oggetto “Riscontro ordinario”"
        elenco = lex(ricerca)
        assert "stesso oggetto" in elenco["answer"] and "Pagina 1" in elenco["answer"]
        azioni = blocchi(elenco)[0]["items"]
        avanti = azioni[-1]
        assert avanti == {"label": "Pagina successiva", "prompt": ricerca + " corrispondenze pagina 2"}
        successiva = lex(avanti["prompt"])
        assert "Pagina 2" in successiva["answer"]
        azioni_seconda = blocchi(successiva)[0]["items"]
        assert azioni_seconda[-1] == {"label": "Pagina precedente", "prompt": ricerca + " corrispondenze pagina 1"}
        prima_pagina = {voce["href"].rsplit("/", 1)[-1] for voce in azioni[:-1]}
        seconda_pagina = {voce["href"].rsplit("/", 1)[-1] for voce in azioni_seconda[:-1]}
        assert len(prima_pagina) == 8 and len(seconda_pagina) == 4 and not prima_pagina & seconda_pagina
        assert prima_pagina | seconda_pagina == {*omonimi, "uguale", "seconda"}
        ident = next(ident for ident in seconda_pagina if ident in omonimi)
        assert omonimi[ident] in blocchi(lex(f"Leggi l’email ordinaria con ID {ident}"))[1]["text"]
        assert "Pagina delle corrispondenze non disponibile" in lex(ricerca + " corrispondenze pagina 3")["answer"]
        assert "Non ho trovato un messaggio" in lex("Leggi l’email ordinaria con oggetto “Assente”")["answer"]
        assert "Non ho trovato il messaggio" in lex("Leggi l’email ordinaria con id inesistente")["answer"]
        prima = lex(domanda)
        assert "parte 2" in prima["answer"]
        assert blocchi(prima)[0]["title"] == "Riscontro ordinario"
        assert "Ultima parte del corpo" in blocchi(lex(domanda + " parte 2"))[1]["text"]
        assert "suddiviso in 2 parti" in lex(domanda + " parte 3")["answer"]
        assert "Testo dall’altra casella" in blocchi(lex("Leggi il corpo della PEC con id uguale"))[1]["text"]
        assert casella.get_readonly("uguale").stato == "NON_LETTA"

        allegato = next(scheda for scheda in blocchi(prima) if scheda.get("title") == "Decisione.pdf")
        leggi, sintetizza, scarica = allegato["actions"]
        lettura = blocchi(lex(leggi["prompt"]))
        assert "accoglie" in str(lettura)
        originale, download = lettura[-1]["items"]
        impronta = sha256(documento).hexdigest()
        assert originale["href"].endswith(f"?impronta={impronta}")
        assert download["href"] == originale["href"] + "&download=1"
        assert client.get(download["href"]).data == documento
        assert client.get(download["href"].replace(impronta, "0" * 64)).status_code == 409
        mobile = client.get(originale["href"] + "&viewer=mobile")
        assert mobile.status_code == 200 and mobile.mimetype == "text/html"
        assert mobile.get_data(as_text=True).count(f"impronta={impronta}") >= 2
        pagina = client.get(originale["href"] + "&viewer=mobile&page=1")
        assert pagina.status_code == 200 and pagina.mimetype == "image/png"
        assert "accoglie" in str(blocchi(lex(sintetizza["prompt"])))
        assert client.get(scarica["href"]).data == documento
        assert "Più allegati" in lex("Leggi l’allegato “Decisione.pdf” dell’email ordinaria con id uguale")["answer"]
        assert "Non ho trovato il messaggio" in lex(
            "Leggi l’allegato indice 0 dell’email ordinaria con id inesistente",
        )["answer"]
        assert "Non ho trovato l’allegato" in lex("Leggi l’allegato indice 2 dell’email ordinaria con id uguale")["answer"]
        assert "Ripristina il messaggio" in lex("Rispondi all’email ordinaria id cestino")["answer"]

        casi = "dell’email ordinaria con id allegati-da-verificare"
        assert "supera il limite" in lex(f"Leggi l’allegato “Grande.pdf” {casi}")["answer"]
        assert "contenuto dell’allegato non è disponibile" in lex(f"Leggi l’allegato “Assente.pdf” {casi}")["answer"]
        assert "lettore non ha restituito il testo" in lex(f"Leggi l’allegato “Corrotto.pdf” {casi}")["answer"]

        with monkeypatch.context() as in_transito:
            in_transito.setattr(GestioneEmailSQL, "percorso_allegato", lambda *_: tmp_path / "allegato-spostato.pdf")
            assert "accoglie" in str(blocchi(lex(leggi["prompt"])))

        permesso = Utente.ha_permesso
        with monkeypatch.context() as limitato:
            limitato.setattr(Utente, "ha_permesso", lambda utente, chiave:
                             chiave != "messaggi.scrivi" and permesso(utente, chiave))
            assert "non consente di comporre risposte" in lex("Rispondi all’email ordinaria id uguale")["answer"]
            assert "Corpo controllato" in str(blocchi(lex(domanda)))


def test_lex_pagina_i_messaggi_omonimi_nella_casella_json_senza_riscriverla(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from lex.http_messaggio_casella import _messaggi_con_oggetto
    from pct.email_client import EmailRicevuta, GestioneEmailRicevute
    from web.services import email_storage_runtime, storage_runtime

    path = tmp_path / "email" / "casella.json"
    archivio = GestioneEmailRicevute(str(path))
    for n in range(10, -1, -1):
        archivio.aggiungi(EmailRicevuta(
            id=f"test-{n:02}", oggetto="Riscontro storico", data="2026-03-10T12:00:00",
        ))
    archivio.aggiungi(EmailRicevuta(id="estraneo", oggetto="Altro riscontro"))
    precedente = path.read_bytes()
    profilo = SimpleNamespace(effective_mode="JSON", selected_mode="JSON")
    monkeypatch.setattr(email_storage_runtime, "_context_for_path", lambda _: (None, tmp_path))
    monkeypatch.setattr(email_storage_runtime, "resolve_storage_runtime", lambda **_: profilo)
    monkeypatch.setattr(storage_runtime, "get_request_storage_runtime", lambda _: profilo)

    prima = _messaggi_con_oggetto(str(path), "single-tenant", "RISCONTRO STORICO", 1)
    seconda = _messaggi_con_oggetto(str(path), "single-tenant", "RISCONTRO STORICO", 2)
    assert [voce["id"] for voce in prima[:8] + seconda] == [f"test-{n:02}" for n in range(11)]
    assert len(prima) == 9
    assert path.read_bytes() == precedente


def test_lex_sentenza_da_casella_json_esclude_le_ricevute_e_i_messaggi_inviati(tmp_path, monkeypatch):
    from hashlib import sha256
    from types import SimpleNamespace

    import fitz

    from lex.sentenza_pec import iter_sentenze_pec_verificate
    from pct.email_client import CartellaEmail, EmailRicevuta, GestioneEmailRicevute
    from pct.fascicoli import Fascicolo, TipoFascicolo
    from web.services import email_storage_runtime, storage_runtime, tenant_paths
    from web.services.document_ocr_documento import MAX_DOCUMENTO_BYTES

    path = tmp_path / "email" / "casella.json"
    archivio = GestioneEmailRicevute(str(path))
    with fitz.open() as pdf:
        pdf.new_page().insert_text((60, 60), "TRIBUNALE DI PALMI\nRG 23/2026\nSENTENZA\n"
                                  "TRA Marco Moscato e la controparte.\n"
                                  "P.Q.M.\nIl giudice accoglie la domanda di collaudo.")
        originale = pdf.tobytes()
    for ident, titolo, cartella in (
        ("ricevuta", "Accettazione deposito RG 23/2026", CartellaEmail.INBOX),
        ("inviata", "Atto inviato RG 23/2026", CartellaEmail.INVIATI),
        ("archiviata", "Provvedimento depositato RG 23/2026", "ARCHIVIO"),
    ):
        nome = "atto.pdf"
        allegato = archivio._salva_allegato(ident, nome, originale)
        archivio.aggiungi(EmailRicevuta(
            id=ident, oggetto=titolo, mittente="cancelleria@giustiziacert.test", cartella=cartella,
            allegati=[
                {"nome": "oltre-limite.pdf", "size": MAX_DOCUMENTO_BYTES + 1},
                {**allegato, "nome": nome, "size": len(originale), "mime": "application/pdf"},
            ],
        ))
    profilo = SimpleNamespace(effective_mode="JSON", selected_mode="JSON")
    monkeypatch.setattr(tenant_paths, "tenant_data_path", lambda *_, **__: str(path))
    monkeypatch.setattr(email_storage_runtime, "_context_for_path", lambda _: (None, tmp_path))
    monkeypatch.setattr(email_storage_runtime, "resolve_storage_runtime", lambda **_: profilo)
    monkeypatch.setattr(storage_runtime, "get_request_storage_runtime", lambda _: profilo)
    fascicolo = Fascicolo(
        id="F1", numero="2026/1", titolo="Esempio", tipo=TipoFascicolo.CIVILE, numero_rg="23", anno_rg=2026,
        tribunale="Tribunale di Palmi", nome_cliente="Marco Moscato",
    )
    impronta = sha256(originale).hexdigest()
    [sentenza] = iter_sentenze_pec_verificate(fascicolo, 2026, impronta_scelta=impronta)
    assert sentenza.href == f"/email/messaggio/archiviata/allegato/1?impronta={impronta}"
    assert sentenza.dati == originale
