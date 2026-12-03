"""Test API /api/v1/ui/daily-plan* (lettura snapshot, ETag, azioni, refresh)."""

from datetime import datetime
from pathlib import Path

from pct.daily_plan.clock import Clock
from pct.daily_plan.models import DailyWorkItem, SignalEvidence
from pct.scheduler_registry import scheduler_registry_repository
from tests.test_web_bootstrap import _cfg_web, _write_studio_config
from web.app import create_app
from web.services.daily_plan_runtime import repository_from_paths

CLOCK = Clock(fixed_now=datetime(2026, 7, 11, 9, 0))
DATE = "2026-07-11"
HEADERS = {"X-API-Key": "daily-plan-test-key"}


def _app(tmp_path: Path, *, enabled: bool = True, write_proposals: bool = False):
    _write_studio_config(tmp_path / "config" / "studio.json")
    cfg = _cfg_web(tmp_path)
    cfg["FEATURE_FLAGS"] = {
        "lex.dailyPlan.enabled": enabled,
        "lex.dailyPlan.scheduledRuns": False,
        "lex.dailyPlan.writeProposals": write_proposals,
        "lex.workflowAgents.enabled": True,
        "routes.appV2.dailyPlan.home": True,
    }
    cfg["SCHEDULER_REGISTRY_DB"] = str(tmp_path / "intelligence" / "scheduler_registry.sqlite3")
    app = create_app(cfg)
    app.config["API_KEY"] = "daily-plan-test-key"
    return app


def _item(key, **overrides):
    base = dict(
        id="",
        tenant_id="default",
        target_date=DATE,
        title=f"Attivita {key}",
        action_kind="deadline_fulfill",
        dedupe_key=key,
        priority="P0",
        item_rank=1,
        assigned_user_id="u1",
        reason="Termine perentorio scaduto e ancora aperto.",
        priority_reason="Termine perentorio scaduto e ancora aperto: intervento immediato.",
        priority_rule="R1",
        fascicolo_id="fasc-1",
        fascicolo_label="2026/10",
        due_at=DATE,
        peremptory=True,
        evidence=[SignalEvidence(source_type="scadenziario", source_id="sc-1", label="Scadenza")],
        available_actions=["accept", "complete", "snooze", "reject", "delegate", "create_task", "create_deadline"],
    )
    base.update(overrides)
    return DailyWorkItem(**base)


def _seed_plan(app, items=None, *, user_id="u1"):
    with app.app_context():
        repo = repository_from_paths(app.config, tenant_label="default", clock=CLOCK)
        rows = items if items is not None else [_item("k1")]
        repo.replace_items_for_date(DATE, rows, plan_version="v1")
        repo.save_snapshot(
            target_date=DATE,
            user_id=user_id,
            plan_version="v1",
            generation_mode="full",
            freshness={},
            coverage={"agenda": {"source_type": "agenda", "status": "complete"}},
            summary={"totale": len(rows), "per_priorita": {"P0": 1}},
            fixed_agenda=[],
            warnings=[],
        )
        return repo


def test_get_daily_plan_flag_spento(tmp_path):
    app = _app(tmp_path, enabled=False)
    with app.test_client() as client:
        response = client.get("/api/v1/ui/daily-plan", headers=HEADERS)
    assert response.status_code == 403
    assert response.get_json()["code"] == "feature_disabled"


def test_get_daily_plan_richiede_autenticazione(tmp_path):
    app = _app(tmp_path)
    with app.test_client() as client:
        response = client.get("/api/v1/ui/daily-plan")
    assert response.status_code == 401


def test_get_daily_plan_snapshot_ed_etag_304(tmp_path):
    app = _app(tmp_path)
    _seed_plan(app)
    with app.test_client() as client:
        risposta = client.get(f"/api/v1/ui/daily-plan?user=u1&date={DATE}", headers=HEADERS)
        assert risposta.status_code == 200
        payload = risposta.get_json()
        assert payload["stato"] == "pronto"
        assert payload["versione_piano"] == "v1"
        assert payload["sezioni"]["da_fare_ora"]
        riga = payload["sezioni"]["da_fare_ora"][0]
        assert riga["priorita"] == "P0"
        assert riga["evidenze"] == 1  # solo conteggio nel payload iniziale
        assert "evidenze_dettaglio" not in riga
        etag = risposta.headers.get("ETag")
        assert etag and "v1" in etag

        # secondo giro: payload invariato → 304 senza corpo
        secondo = client.get(
            f"/api/v1/ui/daily-plan?user=u1&date={DATE}",
            headers={**HEADERS, "If-None-Match": etag},
        )
        assert secondo.status_code == 304


def test_get_daily_plan_non_generato(tmp_path):
    app = _app(tmp_path)
    with app.test_client() as client:
        risposta = client.get(f"/api/v1/ui/daily-plan?user=u1&date={DATE}", headers=HEADERS)
    assert risposta.status_code == 200
    payload = risposta.get_json()
    assert payload["stato"] == "non_generato"
    assert payload["avvisi"]
    assert "05:30" in payload["avvisi"][0]


def test_get_item_detail_lazy(tmp_path):
    app = _app(tmp_path)
    repo = _seed_plan(app)
    with app.app_context():
        item = repo.list_items(DATE)[0]
    with app.test_client() as client:
        risposta = client.get(f"/api/v1/ui/daily-plan/items/{item.id}", headers=HEADERS)
        assert risposta.status_code == 200
        dettaglio = risposta.get_json()["attivita"]
        assert dettaglio["evidenze_dettaglio"]
        assert dettaglio["spiegazione_priorita"].startswith("Termine perentorio")
        assert dettaglio["regola_priorita"] == "R1"

        mancante = client.get("/api/v1/ui/daily-plan/items/inesistente", headers=HEADERS)
        assert mancante.status_code == 404


def test_fonti_attivita_aprono_il_documento_e_non_il_fascicolo(tmp_path):
    app = _app(tmp_path)
    href = "/fascicoli/fasc-1/documenti/doc-decreto/visualizza"
    repo = _seed_plan(
        app,
        [
            _item(
                "k-doc",
                action_kind="document_review",
                href="/fascicoli/fasc-1#udienze",
                evidence=[
                    SignalEvidence(
                        source_type="case_presidio",
                        source_id="fasc-1:documenti-note_127_ter-0",
                        label="Decreto 127-ter.pdf",
                        href=href,
                    )
                ],
            )
        ],
    )
    with app.app_context():
        item = repo.list_items(DATE)[0]
    with app.test_client() as client:
        anonimo = client.get(f"/api/v1/ui/daily-plan/items/{item.id}/fonti")
        assert anonimo.status_code == 401

        risposta = client.get(f"/api/v1/ui/daily-plan/items/{item.id}/fonti", headers=HEADERS)
        assert risposta.status_code == 200
        assert risposta.headers["Cache-Control"] == "private, no-store"
        payload = risposta.get_json()
        assert payload["ok"] is True
        assert payload["fonti"][0]["tipo"] == "documento"
        assert payload["fonti"][0]["href"] == href
        assert payload["fonti"][0]["etichetta"] == "Decreto 127-ter.pdf"
        assert payload["fascicolo_href"] == "/fascicoli/fasc-1"

        riga = client.get(f"/api/v1/ui/daily-plan?user=u1&date={DATE}", headers=HEADERS).get_json()
        assert riga["sezioni"]["da_fare_ora"][0]["fonte_label"] == "Decreto 127-ter.pdf"

        mancante = client.get("/api/v1/ui/daily-plan/items/inesistente/fonti", headers=HEADERS)
        assert mancante.status_code == 404


def test_backlog_paginato_con_metadata(tmp_path):
    app = _app(tmp_path)
    items = [
        _item(f"k{i}", priority="P2", item_rank=i, in_backlog=True) for i in range(5)
    ]
    _seed_plan(app, items)
    with app.test_client() as client:
        risposta = client.get(
            f"/api/v1/ui/daily-plan/backlog?user=u1&date={DATE}&limit=2", headers=HEADERS
        )
    payload = risposta.get_json()
    assert len(payload["items"]) == 2
    assert payload["total_matching"] == 5
    assert payload["truncated"] is True
    assert payload["next_cursor"]


def test_refresh_accoda_202_idempotente_senza_perdere_un_job_distinto(tmp_path):
    app = _app(tmp_path)
    with app.test_client() as client:
        primo = client.post(
            "/api/v1/ui/daily-plan/refresh",
            json={"mode": "incremental"},
            headers={**HEADERS, "Idempotency-Key": "r1"},
        )
        assert primo.status_code == 202
        assert primo.get_json()["accettato"] is True
        assert primo.get_json()["avvio_immediato_richiesto"] is True
        assert primo.get_json()["run_id"]
        assert primo.get_json()["stato_scheduler"] in {"requested", "running"}

        stato_in_coda = client.get(
            f"/api/v1/ui/daily-plan/jobs/{primo.get_json()['job_id']}",
            headers=HEADERS,
        )
        assert stato_in_coda.status_code == 200
        assert stato_in_coda.get_json()["stato"] == "queued"
        assert stato_in_coda.get_json()["data"] == primo.get_json()["data"]
        assert "coda" in stato_in_coda.get_json()["messaggio"].lower()
        assert stato_in_coda.headers["Cache-Control"] == "no-store"

        with app.app_context():
            runs = scheduler_registry_repository(app.config).list_requested_runs()
        assert [run["job_id"] for run in runs] == ["daily_plan_incremental_refresh"]

        replay = client.post(
            "/api/v1/ui/daily-plan/refresh",
            json={"mode": "incremental"},
            headers={**HEADERS, "Idempotency-Key": "r1"},
        )
        assert replay.status_code == 202
        assert replay.get_json()["gia_in_coda"] is True
        assert replay.get_json()["job_id"] == primo.get_json()["job_id"]
        with app.app_context():
            replay_runs = scheduler_registry_repository(app.config).list_requested_runs()
        assert len(replay_runs) == 1

        # Il consumer può avere concluso il job dati mentre la run scheduler
        # risulta ancora aperta: un nuovo click deve ottenere una nuova run.
        with app.app_context():
            repo = repository_from_paths(app.config, tenant_label="default", clock=CLOCK)
            repo.finish_job(primo.get_json()["job_id"], status="done")
        concluso = client.get(
            f"/api/v1/ui/daily-plan/jobs/{primo.get_json()['job_id']}",
            headers=HEADERS,
        )
        assert concluso.status_code == 200
        assert concluso.get_json()["stato"] == "done"
        assert "pronto" in concluso.get_json()["messaggio"].lower()
        distinto = client.post(
            "/api/v1/ui/daily-plan/refresh",
            json={"mode": "incremental"},
            headers={**HEADERS, "Idempotency-Key": "r2"},
        )
        assert distinto.status_code == 202
        assert distinto.get_json()["gia_in_coda"] is False
        assert distinto.get_json()["job_id"] != primo.get_json()["job_id"]
        with app.app_context():
            distinct_runs = scheduler_registry_repository(app.config).list_requested_runs()
        assert len(distinct_runs) == 2


def test_refresh_status_non_espone_report_tecnico(tmp_path):
    app = _app(tmp_path)
    with app.app_context():
        repo = repository_from_paths(app.config, tenant_label="default", clock=CLOCK)
        job = repo.enqueue_job(
            "incremental_refresh",
            payload={"target_date": DATE},
        )
        repo.finish_job(job["job_id"], status="failed", report={"error": "/opt/segreto"})
    with app.test_client() as client:
        risposta = client.get(
            f"/api/v1/ui/daily-plan/jobs/{job['job_id']}", headers=HEADERS
        )
        assente = client.get("/api/v1/ui/daily-plan/jobs/dpj-altrui", headers=HEADERS)

    assert risposta.status_code == 200
    assert risposta.get_json()["stato"] == "failed"
    assert "/opt" not in str(risposta.get_json()["report"])
    assert assente.status_code == 404


def test_refresh_chiude_subito_se_pianificazione_incrementale_disattivata(tmp_path):
    app = _app(tmp_path)
    with app.app_context():
        registry = scheduler_registry_repository(app.config)
        registry.upsert_default_jobs(app.config)
        with registry.connect() as conn:
            conn.execute(
                "UPDATE scheduled_jobs SET enabled = 0, updated_by = 'avvocato' "
                "WHERE job_id = 'daily_plan_incremental_refresh'"
            )
            conn.commit()

    with app.test_client() as client:
        richiesta = client.post(
            "/api/v1/ui/daily-plan/refresh",
            json={"mode": "incremental"},
            headers={**HEADERS, "Idempotency-Key": "scheduler-disabled"},
        )
        payload = richiesta.get_json()
        stato = client.get(
            f"/api/v1/ui/daily-plan/jobs/{payload['job_id']}", headers=HEADERS
        )

    assert richiesta.status_code == 202
    assert payload["stato"] == "failed"
    assert payload["avvio_immediato_richiesto"] is False
    assert "disattivata" in payload["messaggio"].lower()
    assert stato.status_code == 200
    assert stato.get_json()["stato"] == "failed"
    assert "disattivata" in stato.get_json()["messaggio"].lower()


def test_refresh_trasporta_la_data_scelta_e_rifiuta_date_passate(tmp_path):
    app = _app(tmp_path)
    with app.test_client() as client:
        futuro = client.post(
            "/api/v1/ui/daily-plan/refresh",
            json={"mode": "incremental", "date": "2099-01-02"},
            headers={**HEADERS, "Idempotency-Key": "future-date"},
        )
        assert futuro.status_code == 202
        assert futuro.get_json()["data"] == "2099-01-02"

        with app.app_context():
            repo = repository_from_paths(app.config, tenant_label="default", clock=CLOCK)
            job = repo.claim_next_job("incremental_refresh")
        assert job is not None
        assert job["payload"]["target_date"] == "2099-01-02"

        passata = client.post(
            "/api/v1/ui/daily-plan/refresh",
            json={"mode": "incremental", "date": "2000-01-01"},
            headers={**HEADERS, "Idempotency-Key": "past-date"},
        )
        assert passata.status_code == 400
        assert "precedente a oggi" in passata.get_json()["detail"]

        non_valida = client.post(
            "/api/v1/ui/daily-plan/refresh",
            json={"mode": "incremental", "date": "02/01/2099"},
            headers={**HEADERS, "Idempotency-Key": "invalid-date"},
        )
        assert non_valida.status_code == 400


def test_azione_stato_accept_e_replay_idempotente(tmp_path):
    app = _app(tmp_path)
    repo = _seed_plan(app)
    with app.app_context():
        item = repo.list_items(DATE)[0]
    with app.test_client() as client:
        risposta = client.post(
            f"/api/v1/ui/daily-plan/items/{item.id}/action",
            json={"action": "accept"},
            headers={**HEADERS, "Idempotency-Key": "a1"},
        )
        assert risposta.status_code == 200
        assert risposta.get_json()["attivita"]["stato"] == "accepted"

        replay = client.post(
            f"/api/v1/ui/daily-plan/items/{item.id}/action",
            json={"action": "accept"},
            headers={**HEADERS, "Idempotency-Key": "a1"},
        )
        assert replay.status_code == 200
        assert replay.get_json().get("replayed") is True


def test_transizione_non_ammessa_409(tmp_path):
    app = _app(tmp_path)
    repo = _seed_plan(app)
    with app.app_context():
        item = repo.list_items(DATE)[0]
        repo.update_item_status(item.id, "completed", actor="test")
    with app.test_client() as client:
        risposta = client.post(
            f"/api/v1/ui/daily-plan/items/{item.id}/action",
            json={"action": "accept"},
            headers=HEADERS,
        )
    assert risposta.status_code == 409
    assert risposta.get_json()["code"] == "invalid_transition"


def test_azione_dominio_bloccata_senza_flag(tmp_path):
    """Caso obbligatorio 13: nessuna scrittura senza approvazione/flag."""
    app = _app(tmp_path, write_proposals=False)
    repo = _seed_plan(app)
    with app.app_context():
        item = repo.list_items(DATE)[0]
    with app.test_client() as client:
        risposta = client.post(
            f"/api/v1/ui/daily-plan/items/{item.id}/action",
            json={"action": "create_deadline"},
            headers=HEADERS,
        )
    assert risposta.status_code == 403
    assert risposta.get_json()["code"] == "feature_disabled"


def test_azione_dominio_crea_proposta_approvabile(tmp_path):
    app = _app(tmp_path, write_proposals=True)
    repo = _seed_plan(app)
    with app.app_context():
        item = repo.list_items(DATE)[0]
    with app.test_client() as client:
        risposta = client.post(
            f"/api/v1/ui/daily-plan/items/{item.id}/action",
            json={"action": "create_deadline", "params": {"titolo": "Verifica termine"}},
            headers=HEADERS,
        )
        assert risposta.status_code == 200
        payload = risposta.get_json()
        assert payload["proposta_creata"] is True
        assert payload["proposal_id"]

        # la proposta compare nella coda approvazioni Workflow Agents
        approvals = client.get("/api/v1/ui/workflow-agents/approvals", headers=HEADERS)
        assert approvals.status_code == 200
        rows = approvals.get_json()["approvals"]
        assert any(r["id"] == payload["proposal_id"] for r in rows)

        # e NESSUNA scadenza è stata creata nel dominio (solo proposta)
        dettaglio = client.get(
            f"/api/v1/ui/workflow-agents/runs/{payload['run_id']}", headers=HEADERS
        )
        assert dettaglio.status_code == 200
        run = dettaglio.get_json()["run"]
        assert run["status"] == "needs_approval"
        assert all(p["status"] == "pending" for p in run["proposals"])


def test_azione_sconosciuta_400(tmp_path):
    app = _app(tmp_path)
    repo = _seed_plan(app)
    with app.app_context():
        item = repo.list_items(DATE)[0]
    with app.test_client() as client:
        risposta = client.post(
            f"/api/v1/ui/daily-plan/items/{item.id}/action",
            json={"action": "invia_pec"},
            headers=HEADERS,
        )
    assert risposta.status_code == 400
    assert risposta.get_json()["code"] == "unknown_action"


def test_coverage_endpoint(tmp_path):
    app = _app(tmp_path)
    with app.app_context():
        repo = repository_from_paths(app.config, tenant_label="default", clock=CLOCK)
        repo.set_watermark("pec", watermark="2026-07-11T07:00:00", status="ok")
    with app.test_client() as client:
        risposta = client.get("/api/v1/ui/daily-plan/coverage", headers=HEADERS)
    assert risposta.status_code == 200
    fonti = risposta.get_json()["fonti"]
    assert fonti["pec"]["stato"] == "ok"


def test_anteprima_su_richiesta_non_salva_il_piano(tmp_path):
    """STU-19: Domani/Dopodomani senza snapshot → anteprima solo con ?anteprima=1."""
    from datetime import timedelta

    from pct.ora_italiana import oggi_roma

    domani = (oggi_roma() + timedelta(days=1)).isoformat()
    lontano = (oggi_roma() + timedelta(days=30)).isoformat()
    app = _app(tmp_path)
    with app.test_client() as client:
        anteprima = client.get(f"/api/v1/ui/daily-plan?user=u1&date={domani}&anteprima=1", headers=HEADERS)
        dopo = client.get(f"/api/v1/ui/daily-plan?user=u1&date={domani}", headers=HEADERS)
        oltre = client.get(f"/api/v1/ui/daily-plan?user=u1&date={lontano}&anteprima=1", headers=HEADERS)
    assert anteprima.status_code == 200
    payload = anteprima.get_json()
    assert payload["stato"] == "anteprima"
    assert payload["modalita_generazione"] == "anteprima"
    assert "ETag" not in anteprima.headers
    assert any("Anteprima" in avviso for avviso in payload["avvisi"])
    assert dopo.get_json()["stato"] == "non_generato"  # nulla salvato come piano definitivo
    assert oltre.get_json()["stato"] == "non_generato"


def test_lex_piano_oggi_usa_snapshot_e_permessi_del_gestionale(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from flask import g

    from lex.http_piano_giorno import piano_giorno_http_payload
    from web.services.react_daily_plan_bridge import DAILY_PLAN_READ_PERMISSIONS

    app = _app(tmp_path)
    _seed_plan(app, [
        _item("ammessa", title="Controlla il fascicolo ammesso", fascicolo_id="F1"),
        _item("riservata", title="Controlla il fascicolo riservato", fascicolo_id="F2"),
    ])
    monkeypatch.setattr("pct.daily_plan.clock.system_clock", lambda: CLOCK)
    monkeypatch.setattr("web.services.clienti_visibilita.clienti_condivisi_con_utente", lambda: {"C1"})
    fascicoli = {"F1": SimpleNamespace(id_cliente="C1"), "F2": SimpleNamespace(id_cliente="C2")}
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: fascicoli)
    domanda = "Mostra il piano di oggi"
    with app.test_request_context():
        permessi = set(DAILY_PLAN_READ_PERMISSIONS) | {"fascicoli.leggi"}
        g.utente_corrente = SimpleNamespace(id="u1", ha_permesso=permessi.__contains__)
        risultato = piano_giorno_http_payload(domanda)
        assert "Piano del" in risultato["answer"], risultato["answer"]
        schede = risultato["lex_unified_chat"]["renderer_blocks"]
        assert [riga["title"] for riga in schede if riga["type"] == "client_card"] == ["Controlla il fascicolo ammesso"]
        assert any("Dettaglio e fonti" == voce["label"] for voce in schede[0]["actions"])
        assert "/oggi" in [voce.get("href") for voce in schede[-1]["items"]]

        fonti = piano_giorno_http_payload("Mostra la copertura delle fonti di oggi")
        assert any(riga.get("title") == "Agenda" for riga in fonti["lex_unified_chat"]["renderer_blocks"])
        domani = piano_giorno_http_payload("Mostra il piano di domani")
        anteprima = domani["lex_unified_chat"]["renderer_blocks"][0]["items"][0]
        assert anteprima["prompt"] == "Mostra l’anteprima del piano del 2026-07-12"
        assert "data valida" in piano_giorno_http_payload("Mostra il piano del 31/02/2026")["answer"]


def test_lex_piano_oggi_rinvia_solo_l_attivita_confermata(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from flask import g, session

    from lex.http_piano_giorno import azione_piano_giorno_http_payload
    from web.blueprints.api_v1_daily_plan import WRITE_PERMISSIONS

    app = _app(tmp_path)
    repo = _seed_plan(app, [
        _item("mia", fascicolo_id="", assigned_user_id="u1"),
        _item("altra", fascicolo_id="", assigned_user_id="u2"),
    ])
    ids = {voce.dedupe_key: voce.id for voce in repo.list_items(DATE)}
    monkeypatch.setattr("pct.daily_plan.clock.system_clock", lambda: CLOCK)
    monkeypatch.setattr("web.helpers.get_utenti", lambda: {})
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: tmp_path / "letture.json")
    with app.test_request_context():
        session["tenant_slug"] = "studio"
        permessi = set()
        g.utente_corrente = SimpleNamespace(id="u1", username="collaudo", ha_permesso=permessi.__contains__)
        comando = f"Rinvia l’attività di oggi ID {ids['mia']}"
        assert "non consente di aggiornare" in azione_piano_giorno_http_payload(comando)["answer"]
        permessi.update(WRITE_PERMISSIONS)
        assert "Indica la data" in azione_piano_giorno_http_payload(comando)["answer"]
        assert "data futura" in azione_piano_giorno_http_payload(comando + f" fino al {DATE}")["answer"]
        assert "data valida" in azione_piano_giorno_http_payload(comando + " fino al 2026-02-31")["answer"]
        assert "non è attivo nello studio" in azione_piano_giorno_http_payload(
            f"Delega l’attività di oggi ID {ids['mia']} all’utente ID non-attivo"
        )["answer"]
        assert "piano visibile" in azione_piano_giorno_http_payload(
            f"Rinvia l’attività di oggi ID {ids['altra']} fino al 2026-07-12"
        )["answer"]
        pre = repo.get_item(ids["mia"]).status
        proposta = azione_piano_giorno_http_payload(comando + " fino al 2026-07-12")
        azione = proposta["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]
        assert azione["requires_confirmation"]
        conferma = azione["prompt"]
        seconda = azione_piano_giorno_http_payload(comando + " fino al 2026-07-14")
        conferma_obsoleta = seconda["lex_unified_chat"]["renderer_blocks"][-1]["items"][0]["prompt"]
        assert repo.get_item(ids["mia"]).status == pre

        session["tenant_slug"] = "altro-studio"
        assert "non è più valida" in azione_piano_giorno_http_payload(conferma)["answer"]
        assert repo.get_item(ids["mia"]).status == pre
        session["tenant_slug"] = "studio"
        assert "Stato registrato" in azione_piano_giorno_http_payload(conferma)["answer"]
        rinviata = repo.get_item(ids["mia"])
        assert rinviata.status == "snoozed" and rinviata.snoozed_until == "2026-07-12"
        assert "L’attività è cambiata" in azione_piano_giorno_http_payload(conferma_obsoleta)["answer"]
        assert repo.get_item(ids["mia"]).snoozed_until == "2026-07-12"
        assert repo.get_item(ids["altra"]).snoozed_until == ""
        assert "non è più valida" in azione_piano_giorno_http_payload(conferma)["answer"]


def test_lex_piano_oggi_elenca_arretrato_e_fonti_dello_stesso_operatore(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from flask import g

    from lex.http_piano_giorno import arretrato_piano_giorno_http_payload, dettaglio_piano_giorno_http_payload
    from web.services.react_daily_plan_bridge import DAILY_PLAN_READ_PERMISSIONS

    app = _app(tmp_path)
    repo = _seed_plan(app, [
        *[_item(f"arretrata-{n}", item_rank=n, in_backlog=True, fascicolo_id="") for n in range(9)],
        _item("altro-operatore", assigned_user_id="u2", in_backlog=True, fascicolo_id=""),
    ])
    ids = {voce.dedupe_key: voce.id for voce in repo.list_items(DATE, include_backlog=True)}
    monkeypatch.setattr("pct.daily_plan.clock.system_clock", lambda: CLOCK)
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="u1", ha_permesso=lambda p: p in DAILY_PLAN_READ_PERMISSIONS)
        arretrato = "Mostra le attività arretrate di oggi"
        assert "data valida" in arretrato_piano_giorno_http_payload(arretrato + " del 2026-02-31")["answer"]
        prima = arretrato_piano_giorno_http_payload(arretrato)
        schede = prima["lex_unified_chat"]["renderer_blocks"]
        assert len([b for b in schede if b["type"] == "client_card"]) == 8
        altra_pagina = schede[-1]["items"][0]["prompt"]
        ultima = arretrato_piano_giorno_http_payload(altra_pagina)
        schede_ultima = ultima["lex_unified_chat"]["renderer_blocks"]
        assert len([b for b in schede_ultima if b["type"] == "client_card"]) == 1
        assert "altro-operatore" not in str(prima) and "altro-operatore" not in str(ultima)

        dettaglio = dettaglio_piano_giorno_http_payload(schede[0]["actions"][0]["prompt"])
        assert dettaglio["lex_unified_chat"]["renderer_blocks"][0]["title"] == schede[0]["title"]
        non_assegnata = dettaglio_piano_giorno_http_payload(
            f"Mostra le fonti dell’attività di oggi ID {ids['altro-operatore']}"
        )
        assert "non fa parte del tuo piano visibile" in non_assegnata["answer"]


def test_lex_piano_oggi_aggiorna_la_data_richiesta_e_mostra_lo_stato(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from flask import g

    from lex.http_piano_giorno import aggiornamento_piano_giorno_http_payload
    from web.blueprints.api_v1_daily_plan import WRITE_PERMISSIONS

    app = _app(tmp_path)
    monkeypatch.setattr("pct.daily_plan.clock.system_clock", lambda: CLOCK)
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="u1", username="collaudo", ha_permesso=lambda p: p in WRITE_PERMISSIONS)
        assert "richiede un profilo di amministrazione" in aggiornamento_piano_giorno_http_payload(
            "Ricostruisci il piano di oggi"
        )["answer"]
        assert "non può essere precedente a oggi" in aggiornamento_piano_giorno_http_payload(
            "Aggiorna il piano del giorno del 2026-07-10"
        )["answer"]
        assert "data valida" in aggiornamento_piano_giorno_http_payload(
            "Aggiorna il piano del giorno del 2026-02-31"
        )["answer"]

        avvio = aggiornamento_piano_giorno_http_payload("Aggiorna il piano di oggi domani")
        scheda, azioni = avvio["lex_unified_chat"]["renderer_blocks"]
        campi = {f["label"]: f["value"] for f in scheda["fields"]}
        assert campi["Data del piano"] == "12/07/2026"
        stato = next(a["prompt"] for a in azioni["items"] if "prompt" in a)
        assert campi["ID aggiornamento"] in stato
        letto = aggiornamento_piano_giorno_http_payload(stato)
        assert letto["lex_unified_chat"]["renderer_blocks"][0]["fields"] == scheda["fields"]


def test_lex_piano_oggi_apre_pdf_della_fonte_verificata_e_ancora_visibile(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from flask import g

    from lex.http_piano_giorno import dettaglio_piano_giorno_http_payload
    from web.services.react_daily_plan_bridge import DAILY_PLAN_READ_PERMISSIONS

    app = _app(tmp_path)
    repo = _seed_plan(app, [_item("fonte", fascicolo_id="F1")])
    item, = repo.list_items(DATE)
    originale = SimpleNamespace(id="D1", nome="Sentenza collaudo.pdf", eliminato_il=None)
    fascicolo = SimpleNamespace(id_cliente="C1", documenti=[originale])
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: {"F1": fascicolo})
    monkeypatch.setattr("web.services.clienti_visibilita.clienti_condivisi_con_utente", lambda: {"C1"})
    href = "/fascicoli/F1/documenti/D1/visualizza"
    fonti = [{
        "href": href, "apri_href": "/fascicoli/F1", "etichetta": "Sentenza archiviata",
        "verificata": True, "nota": "Documento presente nell’archivio",
        "dettagli": [{"etichetta": "Ufficio", "valore": "Tribunale di Palmi"}],
    }, {"href": "https://example.test/esterno", "etichetta": "Fonte esterna"}]
    monkeypatch.setattr("web.services.react_daily_plan_bridge.daily_plan_item_sources_payload", lambda _: {"fonti": fonti})
    domanda = f"Mostra le fonti dell’attività di oggi ID {item.id}"

    with app.test_request_context():
        permessi = set(DAILY_PLAN_READ_PERMISSIONS) | {"fascicoli.leggi"}
        g.utente_corrente = SimpleNamespace(id="u1", ha_permesso=permessi.__contains__)
        risultato = dettaglio_piano_giorno_http_payload(domanda)
        schede = risultato["lex_unified_chat"]["renderer_blocks"]
        assert [b["type"] for b in schede] == ["client_card", "client_card", "sentenza_pdf"]
        assert schede[-1]["href"] == href
        assert schede[1]["actions"][1]["href"] == "/fascicoli/F1"
        assert "https://example.test" not in str(schede)

        originale.eliminato_il = "2026-07-11"
        eliminato = dettaglio_piano_giorno_http_payload(domanda)
        assert not any(b["type"] == "sentenza_pdf" for b in eliminato["lex_unified_chat"]["renderer_blocks"])
        permessi.remove("fascicoli.leggi")
        assert "non fa parte del tuo piano visibile" in dettaglio_piano_giorno_http_payload(domanda)["answer"]


def test_lex_piano_oggi_propone_scadenza_in_coda_senza_crearla(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from flask import g

    from lex.http_piano_giorno import azione_piano_giorno_http_payload
    from web.blueprints.api_v1_daily_plan import WRITE_PERMISSIONS

    app = _app(tmp_path, write_proposals=True)
    repo = _seed_plan(app, [_item("proposta", fascicolo_id="")])
    item, = repo.list_items(DATE)
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: tmp_path / "letture.json")
    scadenza = f"Proponi una scadenza per l’attività di oggi ID {item.id}"
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="u1", username="collaudo", ha_permesso=lambda p: p in WRITE_PERMISSIONS)
        assert "Per la scadenza indica la data" in azione_piano_giorno_http_payload(
            scadenza + " il 2026-07-12 alle 09:00"
        )["answer"]
        assert "data e un orario validi" in azione_piano_giorno_http_payload(scadenza + " il 2026-02-31")["answer"]
        calendario = azione_piano_giorno_http_payload(f"Proponi un appuntamento per l’attività di oggi ID {item.id}")
        assert "Indica data e ora dell’appuntamento" in calendario["answer"]
        calendario = azione_piano_giorno_http_payload(
            f"Proponi un appuntamento per l’attività di oggi ID {item.id} il 2026-07-12 alle 09:00"
        )
        campi_agenda = {f["label"]: f["value"] for f in calendario["lex_unified_chat"]["renderer_blocks"][0]["fields"]}
        assert campi_agenda["Data e ora"] == "2026-07-12T09:00:00"

        proposta = azione_piano_giorno_http_payload(scadenza + " il 2026-07-12 titolo “Controllo” descrizione “Atti”")
        scheda, azioni = proposta["lex_unified_chat"]["renderer_blocks"]
        campi = {f["label"]: f["value"] for f in scheda["fields"]}
        assert campi["Data scadenza"] == "2026-07-12"
        assert campi["Titolo della proposta"] == "Controllo"
        azione, = azioni["items"]
        assert azione["requires_confirmation"]
        conferma = azione_piano_giorno_http_payload(azione["prompt"])
        assert "in attesa di approvazione" in conferma["answer"]
        identificativo = conferma["lex_unified_chat"]["renderer_blocks"][0]["fields"][0]["value"]

    with app.test_client() as client:
        risposta = client.get("/api/v1/ui/workflow-agents/approvals", headers=HEADERS)
        assert risposta.status_code == 200
        assert any(voce["id"] == identificativo for voce in risposta.get_json()["approvals"])
    assert repo.get_item(item.id).status == item.status


def test_lex_piano_oggi_anteprima_nasconde_i_comandi_di_modifica(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from flask import g

    from lex.http_piano_giorno import piano_giorno_http_payload
    from web.services.react_daily_plan_bridge import DAILY_PLAN_READ_PERMISSIONS

    app = _app(tmp_path)
    monkeypatch.setattr("pct.daily_plan.clock.system_clock", lambda: CLOCK)
    letture = []

    def carica(*, target_date, user_id, anteprima):
        letture.append((target_date, user_id, anteprima))
        return {
            "stato": "anteprima", "data_label": "12/07/2026",
            "copertura_completa": True,
            "agenda_oggi": [
                {"id": "A1", "titolo": "Appuntamento visibile", "id_cliente": "C1", "luogo": "Studio"},
                {"id": "A2", "titolo": "Appuntamento riservato", "id_cliente": "C2"},
                {"id": "A3", "titolo": "Appuntamento rimosso", "id_cliente": "C1"},
            ],
            "sezioni": {"da_fare_ora": [{
                "id": "provvisoria", "titolo": "Attività prevista", "settore": "scadenziario",
                "fonte_tipo": "scadenziario", "fascicolo_id": "", "apri": "",
                "priorita": "P0", "stato": "proposed", "motivo": "Termine imminente",
                "scadenza_label": "12/07/2026", "fonte_label": "Scadenziario", "fascicolo": "",
            }]},
        }

    monkeypatch.setattr("web.services.react_daily_plan_bridge.build_react_daily_plan_payload", carica)
    monkeypatch.setattr("web.services.clienti_visibilita.clienti_condivisi_con_utente", lambda: {"C1"})
    appuntamento = SimpleNamespace(id_cliente="C1", id_fascicolo="")
    monkeypatch.setattr("web.helpers.get_agenda", lambda: {"A1": appuntamento})
    with app.test_request_context():
        assert piano_giorno_http_payload("Mostra i fascicoli archiviati") is None
        assert "non consente di consultare" in piano_giorno_http_payload("Mostra il piano di oggi")["answer"]
        g.utente_corrente = SimpleNamespace(id="u1", ha_permesso=lambda p: p in DAILY_PLAN_READ_PERMISSIONS)
        app.config["FEATURE_FLAGS"]["lex.dailyPlan.enabled"] = False
        assert "non è attivo" in piano_giorno_http_payload("Mostra il piano di oggi")["answer"]
        app.config["FEATURE_FLAGS"]["lex.dailyPlan.enabled"] = True
        assert "giorni avanti" in piano_giorno_http_payload("Mostra l’anteprima del piano del 2030-01-01")["answer"]
        assert letture == []
        anteprima = piano_giorno_http_payload("Mostra l’anteprima del piano di domani")
        assert "non salvata" in anteprima["answer"]
        assert letture == [("2026-07-12", "u1", True)]
        attivita, agenda, fonte = anteprima["lex_unified_chat"]["renderer_blocks"]
        assert agenda["title"] == "Appuntamento visibile" and agenda["url"] == "/agenda/A1"
        assert attivita["actions"] == []
        assert "ID attività" not in {f["label"] for f in attivita["fields"]}
        assert fonte["items"][0]["href"] == "/oggi?date=2026-07-12"
        assert "disponibile in 1 pagine" in piano_giorno_http_payload(
            "Mostra l’anteprima del piano di domani pagina 2"
        )["answer"]

        def indisponibile(**_):
            raise LookupError("Archivio del collaudo non disponibile")

        monkeypatch.setattr("web.services.react_daily_plan_bridge.build_react_daily_plan_payload", indisponibile)
        indisponibilita = piano_giorno_http_payload("Mostra il piano di oggi")
        assert "non ha restituito il piano" in indisponibilita["answer"]
        assert [b["type"] for b in indisponibilita["lex_unified_chat"]["renderer_blocks"]] == ["actions"]
