from __future__ import annotations

from pathlib import Path

from web.app import create_app

from tests.test_legal_updates_pipeline import _cfg_web, _seed_platform_superadmin, _write_studio_config



PANNELLO = "/api/v1/ui/piattaforma/pianificazioni"


def _azione(client, nome: str, params: dict | None = None, values: dict | None = None):
    """Azione della pagina React «Pianificazioni» (la stessa dei moduli storici)."""
    return client.post(f"{PANNELLO}/azioni/{nome}", json={"params": params or {}, "values": values or {}})

def test_superadmin_puo_aprire_console_pianificazioni(tmp_path: Path):
    _write_studio_config(tmp_path / "config" / "studio.json")
    cfg = _cfg_web(tmp_path)
    app = create_app(cfg)
    username, password = _seed_platform_superadmin(app)

    from pct.scheduler_notturno import finestra
    from pct.scheduler_notturno.registro import RegistroNotte
    from pct.scheduler_registry import scheduler_registry_repository

    ora = finestra.adesso()
    sera = finestra.sera_della_notte(ora).isoformat()
    registro = RegistroNotte(scheduler_registry_repository(app.config).db_path)
    registro.apri_notte(sera, 0, "", ora.isoformat())
    registro.scrivi_passo(sera, 0, 1, "mailbox_sync_runtime", "completato",
                          messaggio="Giro eseguito.", avvio=ora.isoformat(), fine=ora.isoformat(), avanza=True,
                          risultato={"totals": {"warnings": 2}})
    registro.scrivi_passo(sera, 1, 1, "pec_audit_pipeline_workers", "rinviato",
                          messaggio="Risorsa occupata. La sincronizzazione resta da eseguire.",
                          avvio=ora.isoformat(), fine=ora.isoformat(), avanza=True, conclusa=True)

    with app.test_client() as client:
        login = client.post("/login", data={"username": username, "password": password}, follow_redirects=False)
        response = client.get(PANNELLO)
        alias = client.get("/admin/cronjob", follow_redirects=False)

    assert login.status_code == 302
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Pianificazioni" in html
    assert "Agenti delegati disponibili" in html
    assert "Agenti fonte legale" in html
    assert "Fonte legale: Gazzetta Ufficiale" in html
    assert "Agente clienti e soggetti" in html
    assert "Agente email PEC" in html
    assert "Sequenza notturna" in html
    assert "Conclusa con verifiche da fare" in html
    assert "Risultati dei passi notturni" in html
    assert "2 avvisi registrati" in html
    assert "Risorsa occupata. La sincronizzazione resta da eseguire." in html
    assert alias.status_code == 302
    assert alias.headers["Location"].endswith("/admin/pianificazioni")


def test_console_distingue_il_passo_in_coda_dal_motore_attivo():
    from web.services.react_piattaforma_pagina_pianificazioni import adatta

    notte = {
        "stato": "In corso", "inizio": "21:30", "fine": "07:30",
        "prossimo": "pec_audit_pipeline_workers", "motore_prossimo": "pec_audit_pipeline_workers",
        "passo_avviato_alle": "2026-11-13T22:03:00+01:00",
    }
    semaforo = {
        "testo": "Lettura in corso", "in_corso": "Lettura del fascicolo", "da_secondi": 60,
        "motore_attivo": "letture del fascicolo", "motori_in_coda": ["pec_audit_pipeline_workers"],
    }
    payload = adatta({"sequenza_notturna": notte, "semaforo_motori": semaforo})
    fatti = next(s["items"] for s in payload["sections"] if s["title"] == "Sequenza notturna")
    assert {"label": "Stato del passo", "value": "In attesa del semaforo"} in fatti


def test_api_pianificazioni_non_espone_traceback(tmp_path: Path, monkeypatch):
    _write_studio_config(tmp_path / "config" / "studio.json")
    cfg = _cfg_web(tmp_path)
    app = create_app(cfg)
    username, password = _seed_platform_superadmin(app)

    from web.blueprints import scheduler_admin as scheduler_admin_module

    monkeypatch.setattr(
        scheduler_admin_module,
        "build_scheduler_admin_surface",
        lambda: {
            "recent_runs": [
                {
                    "status": "failed",
                    "result": {
                        "error": "Traceback (most recent call last):\n  File \"C:\\Users\\studio\\app.py\"",
                        "exception": "RuntimeError: dettagli interni",
                    },
                }
            ],
            "registry_db": "C:\\Users\\studio\\scheduler.db",
        },
    )

    with app.test_client() as client:
        client.post("/login", data={"username": username, "password": password}, follow_redirects=False)
        response = client.get("/admin/pianificazioni/api")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Traceback" not in body
    assert "RuntimeError" not in body
    assert "C:\\Users" not in body
    assert "Dettaglio tecnico registrato nei log server." in body


def test_superadmin_crea_e_modifica_cronjob_agente(tmp_path: Path):
    _write_studio_config(tmp_path / "config" / "studio.json")
    cfg = _cfg_web(tmp_path)
    app = create_app(cfg)
    username, password = _seed_platform_superadmin(app)

    with app.test_client() as client:
        client.post("/login", data={"username": username, "password": password}, follow_redirects=False)
        create = _azione(client, "crea", values={
                "template_key": "agent_clienti_soggetti",
                "name": "Controllo clienti serale",
                "trigger_kind": "cron",
                "hour": "22",
                "minute": "45",
                "interval_minutes": "60",
                "enabled": "1",
            })
        page = create.get_data(as_text=True) + client.get(PANNELLO).get_data(as_text=True)

    assert create.status_code == 200
    assert "Controllo clienti serale" in page
    assert "Ogni giorno alle 22:45" in page
    assert "agente delegato" in page


def test_superadmin_puo_richiedere_esecuzione_cronjob(tmp_path: Path):
    _write_studio_config(tmp_path / "config" / "studio.json")
    cfg = _cfg_web(tmp_path)
    app = create_app(cfg)
    username, password = _seed_platform_superadmin(app)

    with app.test_client() as client:
        client.post("/login", data={"username": username, "password": password}, follow_redirects=False)
        response = _azione(client, "esegui", params={"job_id": "legal_updates_batch"})
        html = response.get_data(as_text=True) + client.get(PANNELLO).get_data(as_text=True)

    assert response.status_code == 200
    assert "Esecuzione richiesta" in html
    assert "Richiesta" in html


def test_superadmin_annulla_fonti_legali_in_corso_senza_toccare_altri_job(tmp_path: Path):
    _write_studio_config(tmp_path / "config" / "studio.json")
    cfg = _cfg_web(tmp_path)
    app = create_app(cfg)
    username, password = _seed_platform_superadmin(app)

    with app.app_context():
        from pct.scheduler_registry import scheduler_registry_repository

        repo = scheduler_registry_repository(app.config)
        repo.upsert_default_jobs(app.config)
        with repo.connect() as conn:
            for run_id, job_id in (
                ("run-legal-source", "legal_source_cassazione_massimario"),
                ("run-legal-batch", "legal_updates_batch"),
                ("run-ai", "local_ai_maintenance"),
            ):
                conn.execute(
                    """
                    INSERT INTO scheduled_job_runs (
                        run_id, job_id, template_key, origin, status, scheduled_at,
                        started_at, finished_at, duration_ms, message, result_json,
                        error_message, requested_by, created_at
                    )
                    VALUES (?, ?, ?, 'scheduler', 'running',
                        '2026-05-17T13:00:00Z', '2026-05-17T13:00:00Z',
                        '', 0, 'Esecuzione in corso.', '{}', '', '', '2026-05-17T13:00:00Z')
                    """,
                    (run_id, job_id, job_id),
                )

    with app.test_client() as client:
        client.post("/login", data={"username": username, "password": password}, follow_redirects=False)
        response = _azione(client, "annulla-fonti")
        html = response.get_data(as_text=True) + client.get(PANNELLO).get_data(as_text=True)

    with app.app_context():
        repo = scheduler_registry_repository(app.config)
        with repo.connect() as conn:
            statuses = {
                row["run_id"]: row["status"]
                for row in conn.execute(
                    "SELECT run_id, status FROM scheduled_job_runs WHERE run_id IN ('run-legal-source', 'run-legal-batch', 'run-ai')"
                ).fetchall()
            }

    assert response.status_code == 200
    assert "Controlli delle fonti legali annullati: 2 esecuzioni aperte chiuse." in html
    assert "Archivio legale verificato" in html
    assert "Annullata" in html
    assert statuses == {
        "run-legal-source": "cancelled",
        "run-legal-batch": "cancelled",
        "run-ai": "running",
    }


def test_console_distingue_accodamento_dall_avvio_confermato():
    from datetime import UTC, datetime

    from web.services.scheduler_admin_surface import _job_status, _surface_run

    run = {"status": "running", "started_at": datetime.now(UTC).isoformat(),
           "result": {"event": "submitted"}}
    surfaced = _surface_run(run)
    assert _job_status({"enabled": True}, surfaced) == {
        "label": "Avvio non confermato", "class": "warning",
    }
    assert _job_status({"enabled": True}, _surface_run({**run, "result": {}}))["label"] == "In corso"


def test_lex_pianificazioni_rispetta_accesso_e_paginazione(tmp_path):
    import json

    from pct.scheduler_registry import scheduler_registry_repository
    from tests.test_legal_updates_pipeline import _seed_tenant_admin_for_updates

    _write_studio_config(tmp_path / "config" / "studio.json")
    app = create_app(_cfg_web(tmp_path))
    username, password = _seed_platform_superadmin(app)
    slug, username_studio, password_studio = _seed_tenant_admin_for_updates(app)
    repo = scheduler_registry_repository(app.config)
    repo.upsert_default_jobs(app.config)
    from pct.scheduler_notturno import finestra
    from pct.scheduler_notturno.registro import RegistroNotte

    ora = finestra.adesso()
    sera = finestra.sera_della_notte(ora).isoformat()
    registro = RegistroNotte(repo.db_path)
    registro.apri_notte(sera, 0, "", ora.isoformat())
    registro.scrivi_passo(
        sera, 0, 1, "mailbox_sync_runtime", "completato", messaggio="Giro sintetico concluso.",
        avvio=ora.isoformat(), fine=ora.isoformat(), avanza=True, conclusa=True,
    )
    job = "aggiorna_scadute"
    for minuto in range(10):
        repo.record_scheduler_event(
            job, status="completed", scheduled_at=f"2026-12-01T10:{minuto:02d}:00Z",
            message="DETTAGLIO_GREZZO_PRIVATO_TEST",
        )
    repo.record_scheduler_event("aggiorna_parcelle_scadute", status="failed", scheduled_at="2026-12-01T11:00:00Z")

    def chiedi(client, domanda):
        response = client.post("/api/assistente/chat", json={"messages": [{"role": "user", "content": domanda}]})
        assert response.status_code == 200
        data = response.get_data(as_text=True)
        return next(json.loads(riga[6:])["payload"] for riga in data.splitlines() if riga.startswith("data: {"))

    with app.test_client() as client:
        client.post("/login", data={"username": username, "password": password})
        singola = chiedi(client, f"Leggi la pianificazione id {job}")
        richiesta = singola["lex_unified_chat"]["renderer_blocks"][0]["actions"][0]["prompt"]
        iniziale = chiedi(client, richiesta)
        navigazione = iniziale["lex_unified_chat"]["renderer_blocks"][-1]["items"]
        avanti = next(voce["prompt"] for voce in navigazione if voce["label"] == "Pagina successiva")
        assert avanti.endswith(f"ID {job} pagina 2")
        payload = chiedi(client, avanti)
        indietro = payload["lex_unified_chat"]["renderer_blocks"][-1]["items"][-1]["prompt"]
        assert indietro.endswith(f"ID {job} pagina 1")
        cards = [b for b in payload["lex_unified_chat"]["renderer_blocks"] if b["type"] == "client_card"]
        assert len(cards) == 2
        campi = [{f["label"]: f["value"] for f in card["fields"]} for card in cards]
        assert [f["Ora prevista"] for f in campi] == ["2026-12-01T10:01:00Z", "2026-12-01T10:00:00Z"]
        assert all(f["ID pianificazione"] == job for f in campi)
        assert "DETTAGLIO_GREZZO_PRIVATO_TEST" not in json.dumps(payload)
        singola = chiedi(client, "Leggi la pianificazione id aggiorna_scadute")
        assert singola["lex_unified_chat"]["renderer_blocks"][0]["title"] == "Scadenze scadute"

        repo.record_scheduler_event(job, status="failed", scheduled_at="2026-12-01T10:12:00Z")
        filtrata = chiedi(client, f"Mostra la cronologia delle pianificazioni ID {job} con stato registrato completed")
        blocchi_filtrati = filtrata["lex_unified_chat"]["renderer_blocks"]
        pagina_due = next(a["prompt"] for a in blocchi_filtrati[-1]["items"] if a["label"] == "Pagina successiva")
        assert pagina_due.endswith("con stato registrato completed pagina 2")
        esecuzioni = [b for b in blocchi_filtrati if b["type"] == "client_card"]
        seconda = chiedi(client, pagina_due)
        esecuzioni.extend(b for b in seconda["lex_unified_chat"]["renderer_blocks"] if b["type"] == "client_card")
        orari = [next(f["value"] for f in b["fields"] if f["label"] == "Ora prevista") for b in esecuzioni]
        assert orari == [f"2026-12-01T10:{n:02d}:00Z" for n in reversed(range(10))]
        fallite = chiedi(client, f"Mostra la cronologia delle pianificazioni ID {job} con stato registrato failed")
        assert sum(b["type"] == "client_card" for b in fallite["lex_unified_chat"]["renderer_blocks"]) == 1

        modelli = chiedi(client, "Mostra i modelli di pianificazione pagina 2")
        modelli_cards = [b for b in modelli["lex_unified_chat"]["renderer_blocks"] if b["type"] == "client_card"]
        assert modelli_cards and len(modelli_cards) <= 8
        singolo_modello = chiedi(client, "Leggi il modello di pianificazione id agent_clienti_soggetti")
        scheda = singolo_modello["lex_unified_chat"]["renderer_blocks"][0]
        assert scheda["title"] == "Agente clienti e soggetti"
        campi_modello = {f["label"]: f["value"] for f in scheda["fields"]}
        assert campi_modello["ID modello"] == "agent_clienti_soggetti"
        assert "Verifica presenza archivi clienti e soggetti." in campi_modello["Criteri"]

        notte = chiedi(client, "Leggi la sequenza notturna")
        notte_blocchi = notte["lex_unified_chat"]["renderer_blocks"]
        assert notte_blocchi[0]["title"] == "Sequenza notturna"
        assert notte["answer"] == "Conclusa"
        assert "Giro sintetico concluso." in json.dumps(notte)
        presidi = chiedi(client, "Mostra lo stato dei presidi delle pianificazioni")
        assert "mailbox_sync_runtime" in json.dumps(presidi["lex_unified_chat"])
        semaforo = chiedi(client, "Mostra il semaforo dei motori")
        assert semaforo["lex_unified_chat"]["renderer_blocks"][0]["title"] == "Semaforo dei motori"
        archivio = chiedi(client, "Leggi lo stato dell’archivio legale")
        assert archivio["lex_unified_chat"]["renderer_blocks"][0]["title"] == "Archivio legale"

    with app.test_client() as client:
        client.post("/login", data={"username": username_studio, "password": password_studio, "studio_slug": slug})
        negato = chiedi(client, "Mostra le pianificazioni")
        assert "amministratore di piattaforma" in negato["answer"]
        assert not negato.get("lex_unified_chat")

        modelli_negati = chiedi(client, "Mostra i modelli di pianificazione")
        assert "amministratore di piattaforma" in modelli_negati["answer"]
        assert not modelli_negati.get("lex_unified_chat")
        notte_negata = chiedi(client, "Leggi la sequenza notturna")
        assert "amministratore di piattaforma" in notte_negata["answer"]
        assert not notte_negata.get("lex_unified_chat")


def test_lex_pianificazioni_usa_il_registro_e_accoda_senza_eseguire(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from flask import g, session

    from lex.http_pianificazioni import (
        crea_pianificazione_http_payload, esecuzione_pianificata_http_payload,
        modifica_pianificazioni_http_payload, modelli_pianificazioni_http_payload,
        pianificazioni_http_payload, stato_operativo_pianificazioni_http_payload,
    )
    from web.services.scheduler_admin_surface import leggi_pianificazioni

    _write_studio_config(tmp_path / "config" / "studio.json")
    app = create_app(_cfg_web(tmp_path))
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: tmp_path / "letture.json")

    def blocchi(payload):
        return payload["lex_unified_chat"]["renderer_blocks"]

    def campi(payload):
        return {riga["label"]: riga["value"] for riga in blocchi(payload)[0]["fields"]}

    def conferma(payload):
        azione = blocchi(payload)[0]["actions"][0]
        assert azione["requires_confirmation"]
        return azione["prompt"]

    with app.test_request_context():
        utente = SimpleNamespace(id="avv", username="prova", is_superadmin=False)
        g.utente_corrente = utente
        session["tenant_slug"] = "studio-prova"
        modello = "agent_clienti_soggetti"
        crea = f'Crea una pianificazione dal modello id {modello} con nome "Controllo di collaudo" alle 22:45 attiva'
        casi = [
            (pianificazioni_http_payload, "Mostra le pianificazioni"),
            (crea_pianificazione_http_payload, crea),
            (modifica_pianificazioni_http_payload, "Sospendi la pianificazione id ignota"),
            (esecuzione_pianificata_http_payload, "Avvia la pianificazione id ignota"),
            (modelli_pianificazioni_http_payload, "Mostra i modelli di pianificazione"),
            (stato_operativo_pianificazioni_http_payload, "Mostra la sequenza notturna"),
        ]
        for handler, domanda in casi:
            assert handler("Apri l’agenda") is None
            assert "amministratore di piattaforma" in handler(domanda)["answer"]

        utente.is_superadmin = True
        assert campi(modelli_pianificazioni_http_payload(f"Mostra il modello di pianificazione id {modello}"))["ID modello"] == modello
        assert "Nessun modello" in modelli_pianificazioni_http_payload("Mostra il modello di pianificazione id ignoto")["answer"]
        assert "Pagina successiva" in str(blocchi(pianificazioni_http_payload("Mostra le pianificazioni"))[-1])
        assert "filtro per stato registrato" in pianificazioni_http_payload(
            "Mostra le pianificazioni con stato registrato requested"
        )["answer"]
        assert "Per lo storico" in pianificazioni_http_payload("Mostra la cronologia delle pianificazioni attive")["answer"]
        assert "orario valido" in crea_pianificazione_http_payload(crea.replace("22:45", "26:45"))["answer"]
        assert "almeno un minuto" in crea_pianificazione_http_payload(crea.replace("alle 22:45", "ogni 0 minuti"))["answer"]
        assert "modello richiesto" in crea_pianificazione_http_payload(crea.replace(modello, "inesistente"))["answer"]
        assert "Non ho trovato" in pianificazioni_http_payload("Mostra la pianificazione id inesistente")["answer"]
        assert "Non ho trovato" in modifica_pianificazioni_http_payload("Sospendi la pianificazione id inesistente")["answer"]
        assert "Non ho trovato" in esecuzione_pianificata_http_payload("Avvia la pianificazione id inesistente")["answer"]
        assert "Nessun risultato" in pianificazioni_http_payload("Mostra le pianificazioni pagina 9999")["answer"]


        proposta = conferma(crea_pianificazione_http_payload(crea))
        assert not any(job["name"] == "Controllo di collaudo" for job in leggi_pianificazioni())
        g.utente_corrente.id = "altro-operatore"
        assert "non è più valida" in crea_pianificazione_http_payload(proposta)["answer"]
        g.utente_corrente.id = "avv"
        creato = campi(crea_pianificazione_http_payload(proposta))
        assert creato["ID modello"] == modello
        assert "non è più valida" in crea_pianificazione_http_payload(proposta)["answer"]
        job_id = creato["ID pianificazione"]
        rif = f"pianificazione id {job_id}"
        assert campi(pianificazioni_http_payload(f"Mostra la {rif}"))["Pianificazione"] == "Ogni giorno alle 22:45"
        assert "orario valido" in modifica_pianificazioni_http_payload(f"Sposta la {rif} alle 25:45")["answer"]
        assert "almeno un minuto" in modifica_pianificazioni_http_payload(f"Sposta la {rif} ogni 0 minuti")["answer"]

        differita = conferma(modifica_pianificazioni_http_payload(f"Sposta la {rif} ogni 30 minuti"))
        pausa = conferma(modifica_pianificazioni_http_payload(f"Sospendi la {rif}"))
        assert "Pianificazione salvata" in modifica_pianificazioni_http_payload(pausa)["answer"]
        assert "cambiata" in modifica_pianificazioni_http_payload(differita)["answer"]
        assert "già in pausa" in modifica_pianificazioni_http_payload(f"Sospendi la {rif}")["answer"]
        assert "disattivata" in esecuzione_pianificata_http_payload(f"Avvia la {rif}")["answer"]
        attiva = conferma(modifica_pianificazioni_http_payload(f"Riattiva la {rif}"))
        assert "Pianificazione salvata" in modifica_pianificazioni_http_payload(attiva)["answer"]

        avvio = conferma(esecuzione_pianificata_http_payload(f"Avvia la {rif}"))
        esito = campi(esecuzione_pianificata_http_payload(avvio))
        run_id = esito["ID esecuzione"]
        assert esito["ID pianificazione"] == job_id
        ripeti = conferma(esecuzione_pianificata_http_payload(f"Avvia la {rif}"))
        duplicato = esecuzione_pianificata_http_payload(ripeti)
        assert "già una richiesta manuale aperta" in duplicato["answer"]
        assert campi(duplicato)["ID esecuzione"] == run_id
        assert campi(esecuzione_pianificata_http_payload(f"Mostra l’esecuzione id {run_id}"))["Stato"] == esito["Stato"]
        cronologia = pianificazioni_http_payload(
            f"Mostra la cronologia delle pianificazioni id {job_id} con stato registrato requested"
        )
        assert campi(cronologia)["ID esecuzione"] == run_id
        assert "Non ho trovato" in esecuzione_pianificata_http_payload("Mostra l’esecuzione id ignota")["answer"]

        for domanda, titolo in [
            ("Mostra la sequenza notturna", "Sequenza notturna"),
            ("Mostra il semaforo dei motori", "Semaforo dei motori"),
            ("Mostra lo stato dei presidi delle pianificazioni", "Stato dei presidi delle pianificazioni"),
            ("Mostra lo stato dell’archivio legale", "Archivio legale"),
        ]:
            assert blocchi(stato_operativo_pianificazioni_http_payload(domanda))[0]["title"] == titolo
