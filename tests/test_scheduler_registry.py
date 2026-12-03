from __future__ import annotations

from pathlib import Path
import threading
import sqlite3

import pytest

from pct.scheduler_registry import (
    SchedulerRegistryRepository,
    _run_existing_scheduler_job,
    apply_scheduler_registry,
    default_scheduler_templates,
    delegated_operational_agent_specs,
    dispatch_requested_manual_runs,
    legal_source_scheduler_templates,
    run_delegated_agent_template,
    schedule_label,
)


@pytest.fixture(autouse=True)
def _rapporti_agenti_nella_cartella_del_test(tmp_path, monkeypatch):
    """I micro-agenti delegati registrano il rapporto in ``lex_operational_agents.sqlite``. Senza un percorso
    esplicito ``_db_path`` ripiega su ``/data/intelligence`` se ``/data`` esiste (sul PC è dell'utente root, in sola
    lettura: «attempt to write a readonly database» → «agente non completato») o su ``./intelligence`` nella
    cartella corrente: i test non devono scrivere in nessuno dei due."""
    monkeypatch.setenv("IUSENTRA_LEX_OPERATIONAL_AGENTS_DB", str(tmp_path / "lex_operational_agents.sqlite"))


def test_scheduler_consegna_audit_non_riscrive_funzione_come_fallita(tmp_path, monkeypatch):
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    repo.upsert_default_jobs({})
    request = repo.request_manual_run("calendar_sync_engine_retry")
    calls = []
    deliveries = []

    def operation():
        calls.append(True)
        return {"ok": True, "added": 6}

    def locked(_self, _run_id, **kwargs):
        deliveries.append(kwargs)
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(SchedulerRegistryRepository, "mark_run_finished", locked)
    with pytest.raises(sqlite3.OperationalError, match="locked"):
        _run_existing_scheduler_job(operation, [], {}, repo.db_path, request["run_id"])
    assert calls == [True]
    assert len(deliveries) == 1
    assert deliveries[0]["status"] == "completed"
    assert deliveries[0]["result"] == {"ok": True, "added": 6}


def test_scheduler_scrittura_audit_prenota_transazione_e_attesa_limitata(tmp_path, monkeypatch):
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    repo.upsert_default_jobs({})
    request = repo.request_manual_run("calendar_sync_engine_retry")
    statements = []
    original = repo.connect

    def traced(*, audit_write=False):
        conn = original(audit_write=audit_write)
        statements.append(("timeout", conn.execute("PRAGMA busy_timeout").fetchone()[0]))
        conn.set_trace_callback(statements.append)
        return conn

    monkeypatch.setattr(repo, "connect", traced)
    repo.mark_run_finished(request["run_id"], status="completed", result={"ok": True})
    assert statements[0] == ("timeout", 30000)
    begin = statements.index("BEGIN IMMEDIATE")
    read = next(i for i, statement in enumerate(statements) if isinstance(statement, str) and "SELECT started_at" in statement)
    assert begin < read
    with original() as conn:
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000


def test_scheduler_registry_crea_agenti_da_template_autorizzato(tmp_path: Path):
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    repo.upsert_default_jobs({"BACKUP_ORA": "03:10"})

    created = repo.create_job_from_template(
        "agent_clienti_soggetti",
        name="Controllo clienti",
        hour="22",
        minute="45",
        created_by="superadmin",
    )

    assert created["job_id"].startswith("agent_clienti_soggetti_")
    assert created["name"] == "Controllo clienti"
    assert created["schedule_label"] == "Ogni giorno alle 22:45"
    assert created["enabled"] is True


def test_scheduler_registry_blocca_template_non_autorizzati(tmp_path: Path):
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")

    with pytest.raises(ValueError, match="Template non autorizzato"):
        repo.create_job_from_template("comando_libero_shell")

    with pytest.raises(ValueError, match="Template non autorizzato"):
        repo.create_job_from_template("legal_source_scan__evil_shell")


def test_scheduler_registry_crea_agenti_fonte_legale_da_catalogo(tmp_path: Path):
    cfg = {"LEGAL_INTELLIGENCE_DB": str(tmp_path / "intelligence" / "motori.json")}
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")

    repo.upsert_default_jobs(cfg)

    templates = legal_source_scheduler_templates(cfg)
    assert any(tpl.key == "legal_source_scan__gazzetta_ufficiale" for tpl in templates)
    job = repo.get_job("legal_source_gazzetta_ufficiale")
    assert job is not None
    assert job["family"] == "Agenti fonte legale"
    assert job["trigger_kind"] == "manual"
    assert job["args"]["kind"] == "legal_update_source_scan"
    assert job["args"]["source_code"] == "gazzetta_ufficiale"
    assert job["enabled"] is True
    cassazione_step1 = repo.get_job("legal_source_cassazione_ultime_sent_ord_questioni")
    assert cassazione_step1 is not None
    assert cassazione_step1["enabled"] is True
    anac_job = repo.get_job("legal_source_anac_documenti")
    assert anac_job is not None
    assert anac_job["enabled"] is True
    ga_job = repo.get_job("legal_source_giustizia_amministrativa")
    assert ga_job is not None
    assert ga_job["enabled"] is False


def test_scheduler_registry_non_accoda_pianificazioni_disattivate(tmp_path: Path):
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    repo.upsert_default_jobs({})
    repo.save_job("legal_updates_batch", {"enabled": False}, updated_by="system")

    request = repo.request_manual_run("legal_updates_batch", requested_by="superadmin")

    assert request["status"] == "completed"
    assert "disattivata" in request["message"]
    assert repo.list_requested_runs(limit=5) == []
    recent = repo.list_recent_runs(limit=1)[0]
    assert recent["run_id"] == request["run_id"]
    assert recent["status"] == "completed"
    assert recent["message"] == "Pianificazione disattivata: esecuzione non avviata."
    assert recent["result"]["status"] == "skipped_disabled"
    assert recent["status_label"] == "Non avviata"


def test_scheduler_registry_non_accoda_manutenzioni_pesanti_in_parallelo(tmp_path: Path):
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    repo.upsert_default_jobs({})

    first = repo.request_manual_run("utf8_integrity_nightly", requested_by="superadmin")
    second = repo.request_manual_run("operational_backup_nightly", requested_by="superadmin")

    requested = repo.list_requested_runs(limit=10)
    recent = repo.list_recent_runs(limit=2)

    assert first["status"] == "requested"
    assert second["status"] == "completed"
    assert second["message"] == "Pianificazione disattivata: esecuzione non avviata."
    assert [run["job_id"] for run in requested] == ["utf8_integrity_nightly"]
    assert recent[0]["job_id"] == "operational_backup_nightly"
    assert recent[0]["status"] == "completed"
    assert recent[0]["result"]["details"][0]["status"] == "disattivata"


def test_scheduler_registry_blocca_backup_se_richiesto_da_solo(tmp_path: Path):
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    repo.upsert_default_jobs({})

    request = repo.request_manual_run("operational_backup_nightly", requested_by="superadmin")

    assert request["status"] == "completed"
    assert request["message"] == "Pianificazione disattivata: esecuzione non avviata."
    assert repo.list_requested_runs(limit=10) == []


def test_scheduler_registry_disattiva_backup_esistente_con_politica_fail_closed(tmp_path: Path):
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    templates = {template.key: template for template in default_scheduler_templates({})}

    assert templates["backup_giornaliero"].enabled is False
    assert templates["operational_backup_nightly"].enabled is False

    repo.upsert_default_jobs({"IUSENTRA_DISABLE_BACKUP_JOBS": "0"})
    repo.save_job("backup_giornaliero", {"enabled": True}, updated_by="superadmin")
    repo.save_job("operational_backup_nightly", {"enabled": True}, updated_by="superadmin")

    repo.upsert_default_jobs({})

    for job_id in ("backup_giornaliero", "operational_backup_nightly"):
        job = repo.get_job(job_id)
        assert job is not None
        assert job["enabled"] is False
        assert job["updated_by"] == "policy:backup-disabled"


def test_scheduler_registry_rinvia_crash_test_dentro_avvio_massivo(tmp_path: Path):
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    repo.upsert_default_jobs({})

    repo.request_manual_run("legal_monitor_daily", requested_by="superadmin")
    second = repo.request_manual_run("operational_crash_morning", requested_by="superadmin")

    requested = repo.list_requested_runs(limit=10)
    recent = repo.list_recent_runs(limit=2)

    assert second["status"] == "cancelled"
    assert "Manutenzione pesante non avviata" in second["message"]
    assert [run["job_id"] for run in requested] == ["legal_monitor_daily"]
    assert recent[0]["status"] == "cancelled"
    assert recent[0]["job_id"] == "operational_crash_morning"
    assert recent[0]["result"]["status"] == "manutenzione_massiva_rinviata"


def test_scheduler_registry_chiude_manuale_running_da_worker_precedente(tmp_path: Path):
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    repo.upsert_default_jobs({})

    with repo.connect() as conn:
        conn.execute(
            """
            INSERT INTO scheduled_job_runs (
                run_id, job_id, template_key, origin, status, scheduled_at,
                started_at, finished_at, duration_ms, message, result_json,
                error_message, requested_by, created_at
            )
            VALUES ('old-run', 'legal_source_corte_conti', 'legal_source_scan__corte_conti',
                'manuale', 'running', '2026-06-08T10:18:37Z',
                '2026-06-08T10:19:04Z', '', 0, 'Esecuzione in corso.',
                '{}', '', 'codex', '2026-06-08T10:18:37Z')
            """
        )

    result = repo.cancel_manual_runs_started_before(
        "2026-06-08T10:30:00Z",
        reason="Esecuzione interrotta dal riavvio del worker; rilanciare dalla console.",
    )
    recent = repo.list_recent_runs(limit=1)[0]

    assert result == {"cancelled": 1}
    assert recent["run_id"] == "old-run"
    assert recent["status"] == "cancelled"
    assert "riavvio del worker" in recent["message"]


def test_scheduler_registry_chiude_scheduler_running_da_worker_precedente(tmp_path: Path):
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    repo.upsert_default_jobs({})

    with repo.connect() as conn:
        conn.execute(
            """
            INSERT INTO scheduled_job_runs (
                run_id, job_id, template_key, origin, status, scheduled_at,
                started_at, finished_at, duration_ms, message, result_json,
                error_message, requested_by, created_at
            )
            VALUES ('old-scheduler-run', 'wa_reminder', 'wa_reminder',
                'scheduler', 'running', '2026-06-25T18:00:00Z',
                '2026-06-25T18:00:00Z', '', 0, 'Esecuzione avviata dal worker.',
                '{}', '', '', '2026-06-25T18:00:00Z')
            """
        )

    result = repo.cancel_scheduler_runs_started_before(
        "2026-06-26T20:27:00Z",
        reason="Esecuzione scheduler interrotta dal riavvio del worker.",
    )
    recent = repo.list_recent_runs(limit=1)[0]

    assert result == {"cancelled": 1}
    assert recent["run_id"] == "old-scheduler-run"
    assert recent["status"] == "cancelled"
    assert recent["result"]["status"] == "interrotta_riavvio_worker"


def test_scheduler_registry_chiude_evento_scheduler_senza_running_residui(tmp_path: Path):
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    repo.upsert_default_jobs({})
    scheduled_at = "2026-07-03 09:10:00+02:00"

    repo.record_scheduler_event(
        "pec_audit_pipeline_workers",
        status="running",
        scheduled_at=scheduled_at,
        message="Esecuzione avviata dal worker.",
        result={"ok": True, "event": "submitted"},
    )
    repo.record_scheduler_event(
        "pec_audit_pipeline_workers",
        status="completed",
        scheduled_at=scheduled_at,
        message="Esecuzione completata dal worker.",
        result={"ok": True, "job": "pec_audit_pipeline_workers"},
    )

    runs = repo.list_recent_runs(limit=5)
    pec_runs = [run for run in runs if run["job_id"] == "pec_audit_pipeline_workers"]
    assert len(pec_runs) == 1
    assert pec_runs[0]["status"] == "completed"
    assert pec_runs[0]["result"]["job"] == "pec_audit_pipeline_workers"
    assert repo.latest_runs_by_job()["pec_audit_pipeline_workers"]["status"] == "completed"


def test_scheduler_registry_ignora_running_arrivato_dopo_esito_terminale(tmp_path: Path):
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    repo.upsert_default_jobs({})
    scheduled_at = "2026-07-03 09:10:00+02:00"

    repo.record_scheduler_event(
        "pec_audit_pipeline_workers",
        status="completed",
        scheduled_at=scheduled_at,
        result={"ok": True},
    )
    repo.record_scheduler_event(
        "pec_audit_pipeline_workers",
        status="running",
        scheduled_at=scheduled_at,
    )

    runs = [
        run for run in repo.list_recent_runs(limit=5)
        if run["job_id"] == "pec_audit_pipeline_workers"
    ]
    assert len(runs) == 1
    assert runs[0]["status"] == "completed"


def test_scheduler_registry_indicizza_la_riconciliazione_degli_eventi(tmp_path: Path):
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    with repo.connect() as conn:
        indexes = {
            str(row["name"])
            for row in conn.execute("PRAGMA index_list('scheduled_job_runs')").fetchall()
        }

    assert {
        "idx_scheduled_job_runs_reconciliation_running",
        "idx_scheduled_job_runs_reconciliation_terminal",
    } <= indexes

def test_scheduler_registry_migra_0530_solo_se_orario_di_sistema(tmp_path: Path):
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    repo.upsert_default_jobs({})
    with repo.connect() as conn:
        conn.execute(
            "UPDATE scheduled_jobs SET hour='7', minute='30', updated_by='system' "
            "WHERE job_id='studio_daily_operational_plan'"
        )
    repo.upsert_default_jobs({})
    assert repo.get_job("studio_daily_operational_plan")["hour"] == "5"

    with repo.connect() as conn:
        conn.execute(
            "UPDATE scheduled_jobs SET hour='8', minute='15', updated_by='avvocato' "
            "WHERE job_id='studio_daily_operational_plan'"
        )
    repo.upsert_default_jobs({})
    job = repo.get_job("studio_daily_operational_plan")
    assert job["hour"] == "8"
    assert job["minute"] == "15"


def test_agente_fonte_in_osservazione_propone_alternativa_ufficiale(tmp_path: Path):
    class App:
        config = {"LEGAL_INTELLIGENCE_DB": str(tmp_path / "intelligence" / "motori.json")}

    result = run_delegated_agent_template(
        "legal_source_scan__giustizia_amministrativa",
        App(),
        {"source_code": "giustizia_amministrativa"},
    )

    assert result["ok"] is False
    assert "Da verificare" in result["self_check"]
    assert "OpenGA ufficiale" in result["supervisor_check"]
    assert result["details"][0]["status"] == "in_osservazione"


def test_agente_fonte_fuori_step_progressivo_completa_presidio_rinviato(tmp_path: Path):
    class App:
        config = {"LEGAL_INTELLIGENCE_DB": str(tmp_path / "intelligence" / "motori.json")}

    result = run_delegated_agent_template(
        "legal_source_scan__inps_sentenze",
        App(),
        {"source_code": "inps_sentenze"},
    )

    assert result["ok"] is True
    assert "presidio rinviato" in result["summary"]
    assert "fase 9 progressiva" in result["summary"]
    assert result["details"][0]["status"] == "fuori_step_progressivo"
    assert "osservazione" in result["details"][0]["reason"]


def test_agente_fonte_processata_senza_pubblicazione_non_diventa_failure(monkeypatch, tmp_path: Path):
    class App:
        config = {"LEGAL_INTELLIGENCE_DB": str(tmp_path / "intelligence" / "motori.json")}

    def fake_batch(*args, **kwargs):
        return {
            "ok": False,
            "reports": [
                {
                    "ok": False,
                    "payload": {
                        "report": {
                            "reports": [
                                {
                                    "documents_found": 10,
                                    "processed": 10,
                                    "skipped_unchanged": 0,
                                }
                            ]
                        }
                    },
                    "timeout": False,
                }
            ],
            "timeouts": 0,
            "autopublished": {"count": 0, "reports": []},
        }

    monkeypatch.setattr("pct.legal_update_batch_runner.run_legal_update_batch_with_timeouts", fake_batch)

    result = run_delegated_agent_template(
        "legal_source_scan__corte_conti",
        App(),
        {"source_code": "corte_conti"},
    )

    assert result["ok"] is True
    assert "10 documenti trovati" in result["summary"]
    assert result["details"][0]["errors"] == []


def test_delegated_agent_autoverifica_percorso_mancante(tmp_path: Path):
    class App:
        config = {"CLIENTI_DB": str(tmp_path / "clienti.json")}

    result = run_delegated_agent_template("agent_clienti_soggetti", App())

    assert result["ok"] is False
    assert "SOGGETTI_DB" in result["missing_keys"]
    assert "Da verificare" in result["self_check"]


def test_scheduler_registry_include_agenti_lex_notturni_e_perimetro_operativo():
    templates = {tpl.key: tpl for tpl in default_scheduler_templates({})}
    specs = {spec["agent_id"] for spec in delegated_operational_agent_specs({})}

    assert "lex_operational_agents_nightly" in templates
    assert "lex_dataset_nightly" in templates
    assert "lex_sentenza_economia_auto" in templates
    assert "pst_certificati_cifratura_weekly" in templates
    assert templates["pst_certificati_cifratura_weekly"].family == "Depositi telematici"
    assert ".cer" in templates["pst_certificati_cifratura_weekly"].description
    assert templates["pst_certificati_cifratura_weekly"].day_of_week == "sun"
    assert templates["lex_dataset_nightly"].family == "Lex AI"
    assert templates["lex_dataset_nightly"].hour == "1"
    assert templates["lex_dataset_nightly"].minute == "45"
    assert "senza avviare addestramento automatico" in templates["lex_dataset_nightly"].description
    assert templates["lex_sentenza_economia_auto"].family == "Lex AI"
    # Dalla 2.334.0 gira una volta a notte: il lavoro parte all'arrivo dei
    # documenti, non a orario.
    assert templates["lex_sentenza_economia_auto"].hour == "3"
    assert templates["lex_sentenza_economia_auto"].minute == "25"
    assert "RG e cliente coincidenti" in templates["lex_sentenza_economia_auto"].description
    assert {
        "cliente_soggetti",
        "fascicoli_documenti_timeline",
        "redazione_atti_editor",
        "giurisprudenza_cassazione",
        "ai_locale_rag_runtime",
        "integrazioni_native",
    }.issubset(specs)


def test_scheduler_registry_certificati_pst_mantiene_giorno_settimanale():
    templates = {
        tpl.key: tpl
        for tpl in default_scheduler_templates(
            {
                "PST_CERTIFICATI_CIFRATURA_SYNC_ORA": "04:20",
                "PST_CERTIFICATI_CIFRATURA_SYNC_GIORNO": "wed",
            }
        )
    }

    cert_job = templates["pst_certificati_cifratura_weekly"]

    assert cert_job.hour == "04"
    assert cert_job.minute == "20"
    assert cert_job.day_of_week == "wed"


def test_scheduler_registry_applica_agenti_e_richieste_manuali(monkeypatch, tmp_path: Path):
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    created = repo.create_job_from_template(
        "agent_clienti_soggetti",
        name="Controllo clienti",
        trigger_kind="manual",
        created_by="superadmin",
    )
    request = repo.request_manual_run(created["job_id"], requested_by="superadmin")

    calls: list[dict] = []

    class Scheduler:
        def __init__(self) -> None:
            self.jobs: dict[str, object] = {}

        def get_job(self, job_id: str):
            return self.jobs.get(job_id)

        def add_job(self, func, **kwargs):
            calls.append(kwargs)
            self.jobs[str(kwargs["id"])] = func

        def remove_job(self, job_id: str):
            self.jobs.pop(job_id, None)

        def pause_job(self, job_id: str):
            self.jobs[f"paused:{job_id}"] = True

        def resume_job(self, job_id: str):
            self.jobs[f"resumed:{job_id}"] = True

        def reschedule_job(self, job_id: str, trigger):
            self.jobs[f"rescheduled:{job_id}"] = trigger

    class App:
        config = {
            "CLIENTI_DB": str(tmp_path / "clienti.json"),
            "SOGGETTI_DB": str(tmp_path / "soggetti.json"),
            "SOGGETTI_PARTI_DB": str(tmp_path / "parti.json"),
        }

        def app_context(self):
            class Ctx:
                def __enter__(self_inner):
                    return None

                def __exit__(self_inner, exc_type, exc, tb):
                    return False

            return Ctx()

    scheduler = Scheduler()
    apply_scheduler_registry(scheduler, App(), repo)
    dispatch_requested_manual_runs(scheduler, App(), repo)

    assert any(str(call["id"]).startswith("manual_") for call in calls)
    recent = repo.list_recent_runs(limit=1)[0]
    assert recent["run_id"] == request["run_id"]
    assert recent["status"] == "dispatched"

    manual_job_id = next(str(call["id"]) for call in calls if str(call["id"]).startswith("manual_"))
    scheduler.jobs[manual_job_id]()
    finished = repo.list_recent_runs(limit=1)[0]
    assert finished["run_id"] == request["run_id"]
    assert finished["status"] == "failed"
    assert "punti da verificare" in finished["message"]


def test_scheduler_registry_manuale_builtin_conserva_payload_reale(tmp_path: Path):
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    repo.upsert_default_jobs({})
    request = repo.request_manual_run("pst_certificati_cifratura_weekly", requested_by="superadmin")

    def fake_builtin_job():
        return {
            "ok": True,
            "totale": 1,
            "scaricati_o_validi": 1,
            "errori": 0,
            "fallback_cache_validi": 1,
        }

    _run_existing_scheduler_job(fake_builtin_job, [], {}, repo.db_path, request["run_id"])

    finished = repo.list_recent_runs(limit=1)[0]
    assert finished["run_id"] == request["run_id"]
    assert finished["status"] == "completed"
    assert finished["result"]["scaricati_o_validi"] == 1
    assert finished["result"]["fallback_cache_validi"] == 1


def test_scheduler_registry_manuale_builtin_fallisce_se_payload_ok_false(tmp_path: Path):
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    repo.upsert_default_jobs({})
    request = repo.request_manual_run("pst_certificati_cifratura_weekly", requested_by="superadmin")

    def fake_builtin_job():
        return {"ok": False, "error": "PST non raggiungibile"}

    _run_existing_scheduler_job(fake_builtin_job, [], {}, repo.db_path, request["run_id"])

    finished = repo.list_recent_runs(limit=1)[0]
    assert finished["run_id"] == request["run_id"]
    assert finished["status"] == "failed"
    assert finished["error_message"] == "PST non raggiungibile"


def test_scheduler_registry_serializza_callback_concorrenziali_e_ordine_inverso(tmp_path: Path):
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    repo.upsert_default_jobs({})
    scheduled_at = "2026-07-03 09:10:00+02:00"
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def callback(status: str) -> None:
        try:
            barrier.wait(timeout=5)
            repo.record_scheduler_event(
                "pec_audit_pipeline_workers",
                status=status,
                scheduled_at=scheduled_at,
                result={"ok": True},
            )
        except BaseException as exc:  # pragma: no cover - diagnostica del test
            errors.append(exc)

    threads = [threading.Thread(target=callback, args=(status,)) for status in ("running", "completed")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert not errors
    runs = [
        run
        for run in repo.list_recent_runs(limit=5)
        if run["job_id"] == "pec_audit_pipeline_workers"
    ]
    assert len(runs) == 1
    assert runs[0]["status"] == "completed"

    inverse = SchedulerRegistryRepository(tmp_path / "inverse.sqlite")
    inverse.upsert_default_jobs({})
    inverse.record_scheduler_event(
        "pec_audit_pipeline_workers", status="completed", scheduled_at=scheduled_at
    )
    inverse.record_scheduler_event(
        "pec_audit_pipeline_workers", status="running", scheduled_at=scheduled_at
    )
    inverse_runs = [
        run
        for run in inverse.list_recent_runs(limit=5)
        if run["job_id"] == "pec_audit_pipeline_workers"
    ]
    assert len(inverse_runs) == 1
    assert inverse_runs[0]["status"] == "completed"


def test_scheduler_registry_schedule_label_non_interpreta_cron_e_preserva_vincoli():
    assert schedule_label({"trigger_kind": "cron", "hour": "", "minute": "*/30"}) == (
        "Regola cron: ogni ora; ogni 30 minuti"
    )
    assert schedule_label({"trigger_kind": "cron", "hour": "", "minute": "3-58/10"}) == (
        "Regola cron: ogni ora; ogni 10 minuti dal minuto 03 al minuto 58"
    )
    assert schedule_label({"trigger_kind": "cron", "hour": "7-20", "minute": "*/30"}) == (
        "Regola cron: nelle ore 7-20; ogni 30 minuti"
    )
    assert schedule_label({"trigger_kind": "cron", "hour": "7", "minute": "30", "day_of_week": "mon-fri"}) == (
        "Regola cron: alle ore 07; al minuto 30; nei giorni mon-fri"
    )


def test_scheduler_registry_normalizza_disponibilita_manuale_e_run_non_avviata(tmp_path: Path):
    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    repo.upsert_default_jobs({})
    with repo.connect() as conn:
        conn.execute(
            """
            INSERT INTO scheduled_jobs (
                job_id, name, family, description, template_key, trigger_kind, hour, minute,
                interval_minutes, day_of_week, enabled, built_in, editable, args_json,
                last_applied_signature, created_at, updated_at, updated_by
            ) VALUES ('manual-only-test', 'Test manuale', 'Test', 'Test', 'test', 'manual', '', '0',
                0, '', 1, 0, 1, '{}', '', '2026-07-03T09:00:00Z', '2026-07-03T09:00:00Z', 'test')
            """
        )
    job = repo.get_job("manual-only-test")
    assert job["manual_only"] is True
    assert job["availability_label"] == "Disponibile su richiesta"
    normalized = repo._normalize_run({
        "status": "completed",
        "duration_ms": 0,
        "result_json": '{"ok": true, "status": "skipped_disabled"}',
    })
    assert normalized["not_started"] is True
    assert normalized["status_label"] == "Non avviata"


def test_richiesta_manuale_accodata_una_sola_volta_e_ripresa_dopo_riavvio(tmp_path):
    from types import SimpleNamespace

    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    repo.upsert_default_jobs({})
    request = repo.request_manual_run("studio_daily_operational_plan", requested_by="collaudo")
    chiamate = []
    registrazioni = []
    esecuzione = SimpleNamespace(func=lambda: chiamate.append(1) or {"ok": True}, args=(), kwargs={})
    scheduler = SimpleNamespace(
        get_job=lambda job_id: esecuzione,
        add_job=lambda fn, **kwargs: registrazioni.append((fn, kwargs["args"])),
    )
    app = SimpleNamespace(config={})

    assert dispatch_requested_manual_runs(scheduler, app, repo)["dispatched"] == 1
    assert dispatch_requested_manual_runs(scheduler, app, repo)["dispatched"] == 0
    assert repo.list_recent_runs(limit=1)[0]["status"] == "dispatched"

    assert repo.requeue_dispatched_manual_runs() == 1
    assert dispatch_requested_manual_runs(scheduler, app, repo)["dispatched"] == 1
    for runner, args in registrazioni:
        runner(*args)
    assert chiamate == [1]
    assert repo.list_recent_runs(limit=1)[0]["run_id"] == request["run_id"]


def test_agente_fonte_attende_semaforo_e_registra_il_rinvio(tmp_path, monkeypatch):
    from flask import Flask
    from pct import scheduler_registry
    from pct.scheduler_notturno import guardia

    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    repo.upsert_default_jobs({})
    job = repo.get_job("legal_source_corte_conti")
    seen = []

    def custodisci(nome, funzione):
        seen.append(nome)
        return lambda *a, **kw: {
            "ok": True, "skipped": True, "reason": guardia.SEMAFORO_OCCUPATO,
            "message": "In attesa del semaforo",
        }

    monkeypatch.setattr(guardia, "custodisci", custodisci)
    scheduler_registry._run_dynamic_job(Flask(__name__), repo, job)
    run = repo.list_recent_runs(limit=1)[0]
    assert seen == ["legal_source_corte_conti"]
    assert run["status"] == "cancelled"
    assert run["message"] == "In attesa del semaforo"


def test_pianificazione_integrata_solo_manuale_sospende_il_cron(tmp_path):
    from types import SimpleNamespace

    import pytest
    from apscheduler.schedulers.background import BackgroundScheduler
    from apscheduler.triggers.cron import CronTrigger

    from pct.scheduler_registry import revisione_pianificazione

    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    repo.upsert_default_jobs({})
    job_id = "aggiorna_scadute"
    prima = revisione_pianificazione(repo.get_job(job_id))
    repo.save_job(job_id, {"hour": "4", "minute": "10"}, updated_by="console")
    with pytest.raises(ValueError, match="Riapri la proposta"):
        repo.save_job(job_id, {"enabled": False}, revisione_attesa=prima)
    assert repo.get_job(job_id)["enabled"] is True

    scheduler = BackgroundScheduler(timezone="Europe/Rome")
    scheduler.add_job(lambda: None, CronTrigger(timezone="Europe/Rome", hour=4, minute=10), id=job_id)
    scheduler.start(paused=True)
    try:
        job = repo.save_job(job_id, {"trigger_kind": "manual"}, updated_by="superadmin")
        assert job["enabled"] is True
        apply_scheduler_registry(scheduler, SimpleNamespace(config={}), repo)
        assert scheduler.get_job(job_id).next_run_time is None

        repo.save_job(job_id, {"trigger_kind": "cron"}, updated_by="superadmin")
        apply_scheduler_registry(scheduler, SimpleNamespace(config={}), repo)
        assert scheduler.get_job(job_id).next_run_time is not None
    finally:
        scheduler.shutdown(wait=False)


def test_richieste_manuali_concorrenti_condividono_una_sola_esecuzione(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    repo = SchedulerRegistryRepository(tmp_path / "scheduler.sqlite")
    repo.upsert_default_jobs({})
    job_id = "aggiorna_scadute"

    def richiedi(indice):
        return repo.request_manual_run(job_id, requested_by=f"operatore-{indice}", dedupe_open=True)

    with ThreadPoolExecutor(max_workers=4) as executor:
        richieste = list(executor.map(richiedi, range(4)))

    ids = {run["run_id"] for run in richieste}
    assert len(ids) == 1
    assert sum(not run.get("replayed") for run in richieste) == 1
    assert repo.leggi_esecuzione(ids.pop())["status"] == "requested"
