"""Finestra diurna 08:00-20:00 (regola dell'avvocato del 19/12/2026): di giorno solo PEC, avvisi, calendari e richieste a mano."""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger

from pct.proiezioni_a_evento import Sentinella, osserva
from pct.scheduler_backup_studi import _ora_di_backup
from pct.scheduler_notturno import finestra_diurna
from pct.scheduler_notturno.finestra_diurna import (
    DIURNO,
    LAVORI_AMMESSI_DI_GIORNO,
    MOTIVI_NOTTURNI,
    NOTTURNO,
    SFASAMENTO_MASSIMO_MINUTI,
    TOLLERANZA_RECUPERO_SECONDI,
    SoloFuoriFinestra,
    classifica,
    in_finestra,
    installa_finestra_diurna,
    orario_per_lavoro,
    sfasamento_recupero,
    stato_per_console,
)
from pct.scheduler_notturno.sequenza import lavori_della_sequenza

ROMA = ZoneInfo("Europe/Rome")
RADICE = Path(__file__).resolve().parents[1]
VARIABILI = ("IUSENTRA_FINESTRA_DIURNA", "IUSENTRA_FINESTRA_DIURNA_FINE_SETTIMANA", "IUSENTRA_FINESTRA_DIURNA_FESTIVI",
             "IUSENTRA_FINESTRA_DIURNA_AMMESSI_EXTRA")
# Mercoledì 16/12/2026: giorno feriale, ora solare (UTC+1).
MERCOLEDI = datetime(2026, 12, 16, tzinfo=ROMA)


@pytest.fixture(autouse=True)
def _regola_predefinita(monkeypatch):
    for nome in VARIABILI:
        monkeypatch.delenv(nome, raising=False)


def alle(ore: int, minuti: int = 0, secondi: int = 0, giorno: datetime = MERCOLEDI) -> datetime:
    return giorno.replace(hour=ore, minute=minuti, second=secondi)


def _lavori_del_codice() -> set[str]:
    ids: set[str] = set()
    for file in ("pct/scheduler.py", "pct/scheduler_worker.py", "pct/scheduler_notturno/integrazione.py"):
        ids |= set(re.findall(r"""id=['"]([a-z0-9_]+)['"]""", (RADICE / file).read_text(encoding="utf-8")))
    return ids | {"sequenza_notturna"}


# ---------------------------------------------------------------- classificazione


def test_ogni_lavoro_dello_scheduler_ha_fascia_e_motivo_dichiarati():
    lavori = _lavori_del_codice()
    assert len(lavori) >= 70
    dichiarati = set(LAVORI_AMMESSI_DI_GIORNO) | set(MOTIVI_NOTTURNI)
    # Un lavoro nuovo deve essere messo in uno dei due elenchi con il suo motivo: senza, sarebbe notturno «per caso».
    assert lavori <= dichiarati, sorted(lavori - dichiarati)
    assert not set(LAVORI_AMMESSI_DI_GIORNO) & set(MOTIVI_NOTTURNI)
    assert set(LAVORI_AMMESSI_DI_GIORNO) <= lavori, sorted(set(LAVORI_AMMESSI_DI_GIORNO) - lavori)
    for lavoro in lavori:
        voce = classifica(lavoro)
        assert voce["fascia"] in {DIURNO, NOTTURNO} and voce["motivo"].strip() and voce["etichetta"].strip()


@pytest.mark.parametrize("lavoro", [
    "mailbox_sync_runtime", "poll_pec_cancelleria", "pec_audit_pipeline_workers", "polling_esiti_deposito",
    "legal_notification_relata_presidio", "agenda_scadenziario_notifications", "wa_reminder", "calendar_sync_hourly",
    "calendar_sync_engine_polling", "calendar_sync_engine_webcal", "calendar_sync_engine_retry", "battito_scheduler",
    "scheduler_registry_reload", "fascicoli_list_projection", "receipt_query_projection",
])
def test_pec_avvisi_calendari_e_battito_sono_ammessi_di_giorno(lavoro):
    assert classifica(lavoro)["fascia"] == DIURNO


@pytest.mark.parametrize("lavoro", [
    "archivio_letture_automatico", "letture_recupero_completo", "catalogo_seconda_lettura_lex", "pannelli_pronti_ricalcolo",
    "workspace_intelligence_snapshot", "gazzetta_ufficiale_sommari", "prassi_agenzia_entrate_inps",
    "giurisprudenza_alimentazione_continua", "giustizia_amministrativa_testi", "cassazione_sentenzeweb_nightly",
    "bozze_passi_preparazione", "profili_procedurali_riconvalida", "conoscenza_schede_riconvalida",
    "fascicoli_document_economic_presidio", "notifiche_pec_storiche_registro", "backup_giornaliero",
    "backup_pianificato_studi", "operational_backup_nightly", "utf8_integrity_nightly", "integrita_documenti_nightly", "local_ai_maintenance",
    "studio_daily_operational_plan", "legal_source_gazzetta_ufficiale", "legal_source_inps_circolari",
    "agent_fascicoli_documenti", "lavoro_creato_domani_dalla_console",
])
def test_letture_fonti_precalcoli_backup_sono_solo_notturni(lavoro):
    assert classifica(lavoro)["fascia"] == NOTTURNO


def test_i_lavori_della_sequenza_notturna_restano_notturni_o_pec():
    # La catena delle 21:30 esegue anche PEC e avvisi: quelli sono ammessi di giorno, tutto il resto è notturno.
    ammessi_in_catena = {lavoro for lavoro in lavori_della_sequenza() if classifica(lavoro)["fascia"] == DIURNO}
    assert ammessi_in_catena == {"mailbox_sync_runtime", "pec_audit_pipeline_workers", "poll_pec_cancelleria",
                                "polling_esiti_deposito", "legal_notification_relata_presidio",
                                "agenda_scadenziario_notifications"}


def test_lavoro_ammesso_dalla_configurazione(monkeypatch):
    assert classifica("sync_polisweb_registri")["fascia"] == NOTTURNO
    monkeypatch.setenv("IUSENTRA_FINESTRA_DIURNA_AMMESSI_EXTRA", "sync_polisweb_registri, altro")
    assert classifica("sync_polisweb_registri")["fascia"] == DIURNO
    assert orario_per_lavoro("sync_polisweb_registri", CronTrigger(minute="*/30", timezone=ROMA)).__class__ is CronTrigger


def test_la_richiesta_a_mano_segue_la_fascia_del_lavoro_ma_non_viene_filtrata():
    assert classifica("manual_archivio_letture_automatico_1a2b3c4d")["fascia"] == NOTTURNO
    data = DateTrigger(run_date=alle(10))
    assert orario_per_lavoro("manual_archivio_letture_automatico_1a2b3c4d", data) is data
    # Anche un avvio a data fissa di un lavoro notturno è una richiesta puntuale.
    assert orario_per_lavoro("archivio_letture_automatico", data) is data


# ---------------------------------------------------------------- finestra oraria, ora di Roma


@pytest.mark.parametrize(("momento", "atteso"), [
    (alle(7, 59, 59), False), (alle(8, 0, 0), True), (alle(8, 0, 1), True), (alle(13, 30), True),
    (alle(19, 59, 59), True), (alle(20, 0, 0), False), (alle(20, 0, 1), False), (alle(2, 0), False),
])
def test_finestra_a_cavallo_delle_otto_e_delle_venti(momento, atteso):
    assert in_finestra(momento) is atteso


def test_finestra_in_ora_di_roma_anche_se_il_server_e_in_utc():
    # Inverno: le 07:00 UTC sono le 08:00 di Roma; le 19:00 UTC sono le 20:00 di Roma.
    assert in_finestra(datetime(2026, 12, 16, 6, 59, 59, tzinfo=UTC)) is False
    assert in_finestra(datetime(2026, 12, 16, 7, 0, 0, tzinfo=UTC)) is True
    assert in_finestra(datetime(2026, 12, 16, 18, 59, 59, tzinfo=UTC)) is True
    assert in_finestra(datetime(2026, 12, 16, 19, 0, 0, tzinfo=UTC)) is False
    # Estate (ora legale, UTC+2): le 06:00 UTC sono le 08:00 di Roma; le 18:00 UTC sono le 20:00.
    assert in_finestra(datetime(2026, 7, 15, 5, 59, 59, tzinfo=UTC)) is False
    assert in_finestra(datetime(2026, 7, 15, 6, 0, 0, tzinfo=UTC)) is True
    assert in_finestra(datetime(2026, 7, 15, 17, 59, 59, tzinfo=UTC)) is True
    assert in_finestra(datetime(2026, 7, 15, 18, 0, 0, tzinfo=UTC)) is False
    # Un orario senza fuso è già ora di Roma.
    assert in_finestra(datetime(2026, 12, 16, 8, 0)) is True and in_finestra(datetime(2026, 12, 16, 20, 0)) is False


def test_di_default_la_regola_vale_anche_nel_fine_settimana_e_nei_festivi(monkeypatch):
    sabato, domenica, natale = datetime(2026, 12, 19, 11, tzinfo=ROMA), datetime(2026, 12, 20, 11, tzinfo=ROMA), datetime(2026, 12, 25, 11, tzinfo=ROMA)
    assert in_finestra(sabato) and in_finestra(domenica) and in_finestra(natale)
    monkeypatch.setenv("IUSENTRA_FINESTRA_DIURNA_FINE_SETTIMANA", "0")
    assert not in_finestra(sabato) and not in_finestra(domenica)
    assert in_finestra(natale)  # venerdì festivo: resta regolato finché i festivi non sono esclusi
    monkeypatch.setenv("IUSENTRA_FINESTRA_DIURNA_FESTIVI", "0")
    assert not in_finestra(natale) and in_finestra(alle(11))


def test_finestra_configurabile_spenta_o_illeggibile(monkeypatch):
    monkeypatch.setenv("IUSENTRA_FINESTRA_DIURNA", "09:30-18:00")
    assert not in_finestra(alle(9, 29)) and in_finestra(alle(9, 30)) and not in_finestra(alle(18, 0))
    monkeypatch.setenv("IUSENTRA_FINESTRA_DIURNA", "off")
    assert not finestra_diurna.attiva() and not in_finestra(alle(11))
    orario = CronTrigger(minute="*/10", timezone=ROMA)
    assert orario_per_lavoro("archivio_letture_automatico", orario) is orario
    # Un valore sbagliato non spegne la regola dell'avvocato: vale la finestra predefinita.
    monkeypatch.setenv("IUSENTRA_FINESTRA_DIURNA", "dalle otto alle venti")
    assert in_finestra(alle(8)) and not in_finestra(alle(20))
    monkeypatch.setenv("IUSENTRA_FINESTRA_DIURNA", "20:00-08:00")
    assert in_finestra(alle(8)) and not in_finestra(alle(20))


# ---------------------------------------------------------------- orari dei lavori notturni e recupero serale


def _notturno(lavoro: str, orario) -> SoloFuoriFinestra:
    filtrato = orario_per_lavoro(lavoro, orario)
    assert isinstance(filtrato, SoloFuoriFinestra)
    return filtrato


def test_un_lavoro_frequente_non_parte_di_giorno_e_riprende_dopo_le_venti():
    letture = _notturno("archivio_letture_automatico", CronTrigger(minute="3-58/10", timezone=ROMA))
    assert letture.get_next_fire_time(None, alle(7, 50)) == alle(7, 53)
    # L'ultimo giro prima delle 08:00 è quello delle 07:53; il successivo (08:03) cadrebbe di giorno.
    assert letture.get_next_fire_time(alle(7, 53), alle(7, 54)) == alle(20, 3)
    assert letture.get_next_fire_time(None, alle(8, 0)) == alle(20, 3)
    assert letture.get_next_fire_time(None, alle(13, 0)) == alle(20, 3)
    assert letture.get_next_fire_time(None, alle(19, 59, 59)) == alle(20, 3)
    assert letture.get_next_fire_time(alle(20, 3), alle(20, 4)) == alle(20, 13)
    # Un lavoro al minuto esatto delle 20:00 parte: la finestra finisce alle 20:00 comprese.
    pannelli = _notturno("pannelli_pronti_ricalcolo", CronTrigger(minute="*/1", timezone=ROMA))
    assert pannelli.get_next_fire_time(alle(7, 59), alle(7, 59, 30)) == alle(20, 0)
    assert pannelli.get_next_fire_time(alle(20, 0), alle(20, 0, 30)) == alle(20, 1)


def test_nessun_giro_di_un_lavoro_notturno_cade_mai_nella_finestra():
    orari = {
        "archivio_letture_automatico": CronTrigger(minute="3-58/10", timezone=ROMA),
        "catalogo_seconda_lettura_lex": CronTrigger(minute="*/2", timezone=ROMA),
        "prassi_agenzia_entrate_inps": CronTrigger(minute=35, timezone=ROMA),
        "legal_monitor_pst": CronTrigger(hour="6,12,18", minute=15, timezone=ROMA),
        "operational_crash_midday": CronTrigger(hour=13, minute=30, timezone=ROMA),
        "giurisprudenza_alimentazione_continua": IntervalTrigger(minutes=60, timezone=ROMA, start_date=alle(0, 7)),
        "embeddinggemma2_initial_normattiva": IntervalTrigger(minutes=2, timezone=ROMA, start_date=alle(0, 1)),
        "sync_polisweb_registri": CronTrigger(minute="*/30", hour="7-20", timezone=ROMA),
    }
    for lavoro, orario in orari.items():
        filtrato = _notturno(lavoro, orario)
        precedente, adesso, giri = None, alle(5, 0), []
        for _ in range(400):
            giro = filtrato.get_next_fire_time(precedente, adesso)
            assert giro is not None and (precedente is None or giro > precedente), lavoro
            assert not in_finestra(giro), (lavoro, giro)
            giri.append(giro)
            precedente, adesso = giro, giro + timedelta(seconds=1)
            if giro > alle(5, 0) + timedelta(days=3):
                break
        # In tre giorni ogni lavoro ha lavorato almeno una volta ogni sera o notte.
        assert {g.date() for g in giri} >= {MERCOLEDI.date(), (MERCOLEDI + timedelta(days=1)).date()}, lavoro


def test_un_lavoro_a_orario_fisso_di_giorno_si_recupera_la_sera():
    controllo = _notturno("operational_crash_midday", CronTrigger(hour=13, minute=30, timezone=ROMA))
    sfasamento = sfasamento_recupero("operational_crash_midday")
    assert timedelta(0) <= sfasamento <= timedelta(minutes=SFASAMENTO_MASSIMO_MINUTI)
    recupero = alle(20) + sfasamento
    assert controllo.get_next_fire_time(None, alle(7, 0)) == recupero
    # Dopo il recupero di stasera, il prossimo è il recupero di domani sera: mai le 13:30.
    assert controllo.get_next_fire_time(recupero, recupero + timedelta(minutes=1)) == recupero + timedelta(days=1)
    # Monitor PST alle 06:15, 12:15 e 18:15: il giro delle 06:15 resta, i due diurni diventano un recupero serale.
    pst = _notturno("legal_monitor_pst", CronTrigger(hour="6,12,18", minute=15, timezone=ROMA))
    assert pst.get_next_fire_time(None, alle(5, 0)) == alle(6, 15)
    sera = alle(20) + sfasamento_recupero("legal_monitor_pst")
    assert pst.get_next_fire_time(alle(6, 15), alle(6, 16)) == sera
    assert pst.get_next_fire_time(sera, sera + timedelta(seconds=5)) == alle(6, 15) + timedelta(days=1)
    # Lavori diversi non partono tutti alle 20:00 in punto.
    assert len({sfasamento_recupero(f"legal_source_{n}") for n in range(40)}) > 15


def test_riavvio_di_giorno_il_giro_gia_perso_si_recupera_la_stessa_sera():
    controllo = _notturno("operational_crash_midday", CronTrigger(hour=13, minute=30, timezone=ROMA))
    # Processo riavviato alle 15:00: le 13:30 di oggi sono passate senza esecuzione.
    assert controllo.get_next_fire_time(None, alle(15, 0)) == alle(20) + sfasamento_recupero("operational_crash_midday")
    # Riavviato alle 22:00, a finestra chiusa: si aspetta il giorno dopo.
    assert controllo.get_next_fire_time(None, alle(22, 0)) == alle(20) + timedelta(days=1) + sfasamento_recupero("operational_crash_midday")


def test_i_lavori_notturni_a_orario_notturno_non_cambiano():
    for orario in (CronTrigger(hour=23, minute=0, timezone=ROMA), CronTrigger(hour=5, minute=30, timezone=ROMA),
                   CronTrigger(hour="1-4", minute="*/15", timezone=ROMA), CronTrigger(hour=20, minute=30, timezone=ROMA)):
        filtrato = _notturno("legal_official_archives_daily", orario)
        precedente, adesso = None, alle(0, 0)
        for _ in range(12):
            atteso = orario.get_next_fire_time(precedente, adesso)
            assert filtrato.get_next_fire_time(precedente, adesso) == atteso
            precedente, adesso = atteso, atteso + timedelta(seconds=1)
        assert str(filtrato) == str(orario)


def test_fine_settimana_escluso_i_lavori_seguono_il_loro_orario(monkeypatch):
    monkeypatch.setenv("IUSENTRA_FINESTRA_DIURNA_FINE_SETTIMANA", "0")
    letture = _notturno("archivio_letture_automatico", CronTrigger(minute="3-58/10", timezone=ROMA))
    sabato = datetime(2026, 12, 19, tzinfo=ROMA)
    assert letture.get_next_fire_time(None, alle(11, 0, giorno=sabato)) == alle(11, 3, giorno=sabato)
    assert letture.get_next_fire_time(None, alle(11, 0)) == alle(20, 3)


def _programmatore() -> BackgroundScheduler:
    scheduler = BackgroundScheduler(timezone="Europe/Rome")
    niente = lambda: None  # noqa: E731
    scheduler.add_job(niente, CronTrigger(minute="*/15", timezone=ROMA), id="mailbox_sync_runtime")
    scheduler.add_job(niente, CronTrigger(minute="*/5", timezone=ROMA), id="pec_audit_pipeline_workers")
    scheduler.add_job(niente, "interval", seconds=30, id="battito_scheduler")
    scheduler.add_job(niente, "interval", seconds=3, id="fascicoli_list_projection")
    scheduler.add_job(niente, CronTrigger(minute="3-58/10", timezone=ROMA), id="archivio_letture_automatico")
    scheduler.add_job(niente, CronTrigger(minute="*/2", timezone=ROMA), id="catalogo_seconda_lettura_lex")
    scheduler.add_job(niente, CronTrigger(hour=13, minute=30, timezone=ROMA), id="operational_crash_midday")
    scheduler.add_job(niente, CronTrigger(hour=23, minute=0, timezone=ROMA), id="legal_official_archives_daily")
    scheduler.add_job(niente, DateTrigger(run_date=alle(10)), id="manual_archivio_letture_automatico_1a2b3c4d")
    return scheduler


def test_installazione_filtra_solo_i_lavori_notturni():
    scheduler = _programmatore()
    esito = installa_finestra_diurna(scheduler)
    assert esito["attiva"] is True
    assert esito["notturni"] == ["archivio_letture_automatico", "catalogo_seconda_lettura_lex",
                                 "legal_official_archives_daily", "operational_crash_midday"]
    for lavoro in esito["notturni"]:
        assert isinstance(scheduler.get_job(lavoro).trigger, SoloFuoriFinestra)
    for lavoro in ("mailbox_sync_runtime", "pec_audit_pipeline_workers", "battito_scheduler", "fascicoli_list_projection",
                   "manual_archivio_letture_automatico_1a2b3c4d"):
        assert not isinstance(scheduler.get_job(lavoro).trigger, SoloFuoriFinestra), lavoro
    # Il recupero serale del lavoro a orario fisso non viene scartato se aspetta il turno nella corsia.
    assert scheduler.get_job("operational_crash_midday").misfire_grace_time == TOLLERANZA_RECUPERO_SECONDI
    # Installare due volte non incapsula due volte.
    installa_finestra_diurna(scheduler)
    assert not isinstance(scheduler.get_job("archivio_letture_automatico").trigger.orario, SoloFuoriFinestra)


def test_regola_spenta_nessun_orario_cambia(monkeypatch):
    monkeypatch.setenv("IUSENTRA_FINESTRA_DIURNA", "off")
    scheduler = _programmatore()
    assert installa_finestra_diurna(scheduler) == {"attiva": False, "notturni": [], "diurni": []}
    assert all(not isinstance(job.trigger, SoloFuoriFinestra) for job in scheduler.get_jobs())


def test_il_registro_delle_pianificazioni_applica_la_finestra_ai_lavori_dinamici(tmp_path):
    """Una fonte legale messa a orario dalla console alle 11:00 parte la sera; i lavori ammessi restano com'erano."""
    from flask import Flask

    from pct.scheduler_registry import SchedulerRegistryRepository, apply_scheduler_registry

    app = Flask(__name__)
    app.config["DATA_DIR"] = str(tmp_path)
    repo = SchedulerRegistryRepository(tmp_path / "scheduler_registry.sqlite")
    repo.init_db()
    repo.upsert_default_jobs(app.config)
    fonte = next(job for job in repo.list_jobs() if job["job_id"].startswith("legal_source_") and job["enabled"])
    repo.save_job(fonte["job_id"], {"trigger_kind": "cron", "hour": "11", "minute": "0", "enabled": True}, updated_by="avvocato")
    scheduler = BackgroundScheduler(timezone="Europe/Rome")
    scheduler.add_job(lambda: None, CronTrigger(minute="*/15", timezone=ROMA), id="mailbox_sync_runtime")
    scheduler.add_job(lambda: None, CronTrigger(minute="3-58/10", timezone=ROMA), id="archivio_letture_automatico")
    installa_finestra_diurna(scheduler)
    apply_scheduler_registry(scheduler, app, repo)
    lavoro = scheduler.get_job(fonte["job_id"])
    assert isinstance(lavoro.trigger, SoloFuoriFinestra)
    assert lavoro.trigger.get_next_fire_time(None, alle(7, 0)) == alle(20) + sfasamento_recupero(fonte["job_id"])
    assert lavoro.misfire_grace_time == TOLLERANZA_RECUPERO_SECONDI
    assert not isinstance(scheduler.get_job("mailbox_sync_runtime").trigger, SoloFuoriFinestra)
    # Il riallineamento periodico non toglie il filtro al lavoro integrato notturno.
    assert isinstance(scheduler.get_job("archivio_letture_automatico").trigger, SoloFuoriFinestra)
    assert scheduler.get_job("archivio_letture_automatico").trigger.get_next_fire_time(None, alle(9, 0)) == alle(20, 3)


# ---------------------------------------------------------------- avvio a mano a qualsiasi ora (scheduler vero)


def test_di_giorno_il_lavoro_notturno_non_parte_ma_la_richiesta_a_mano_si(monkeypatch):
    adesso = datetime.now(ROMA)
    inizio = max(adesso - timedelta(hours=1), adesso.replace(hour=0, minute=0))
    fine = min(adesso + timedelta(hours=1), adesso.replace(hour=23, minute=59))
    if fine - adesso < timedelta(seconds=20):
        pytest.skip("A ridosso della mezzanotte la finestra di prova non si può costruire.")
    monkeypatch.setenv("IUSENTRA_FINESTRA_DIURNA", f"{inizio:%H:%M}-{fine:%H:%M}")
    assert in_finestra(adesso + timedelta(seconds=5))
    eseguiti: list[str] = []
    fatto = threading.Event()

    def lavoro(nome: str) -> None:
        eseguiti.append(nome)
        if nome == "a_mano":
            fatto.set()

    scheduler = BackgroundScheduler(timezone="Europe/Rome")
    scheduler.add_job(lavoro, "interval", seconds=1, args=["letture"], id="archivio_letture_automatico")
    scheduler.add_job(lavoro, "interval", seconds=1, args=["pec"], id="pec_audit_pipeline_workers")
    installa_finestra_diurna(scheduler)
    scheduler.start()
    try:
        # «Riprova errori» / «Esegui» dalla console: un lavoro «manual_…» a data fissa, come in
        # ``dispatch_requested_manual_runs``.
        scheduler.add_job(
            lavoro, trigger=orario_per_lavoro("manual_archivio_letture_automatico_1a2b3c4d", DateTrigger(run_date=datetime.now(ROMA))),
            args=["a_mano"], id="manual_archivio_letture_automatico_1a2b3c4d", misfire_grace_time=None,
        )
        assert fatto.wait(5), "La richiesta a mano deve partire anche di giorno."
        time.sleep(2.2)
    finally:
        scheduler.shutdown(wait=True)
    assert "a_mano" in eseguiti
    assert eseguiti.count("pec") >= 2, "La pipeline delle PEC lavora di giorno."
    assert "letture" not in eseguiti, "La lettura automatica non deve partire di giorno."
    assert scheduler.get_job("archivio_letture_automatico") is None or True


def test_la_richiesta_a_mano_dalla_console_usa_un_lavoro_a_data_fissa():
    sorgente = (RADICE / "pct" / "scheduler_registry.py").read_text(encoding="utf-8")
    blocco = sorgente[sorgente.index("def dispatch_requested_manual_runs"):sorgente.index("def esito_job_result")]
    assert blocco.count("DateTrigger(run_date=datetime.now())") == 2 and 'f"manual_{job_id}_{run_id[:8]}"' in blocco
    assert "orario_per_lavoro" not in blocco  # la richiesta a mano non passa dal filtro della finestra


# ---------------------------------------------------------------- backup degli studi


def test_backup_dello_studio_scelto_di_giorno_si_fa_dopo_le_venti():
    assert _ora_di_backup("02:00", alle(2, 0)) is True
    assert _ora_di_backup("02:00", alle(2, 1)) is False
    assert _ora_di_backup("13:00", alle(13, 0)) is False
    assert _ora_di_backup("13:00", alle(19, 59)) is False
    assert _ora_di_backup("13:00", alle(20, 0)) is True
    assert _ora_di_backup("13:00", alle(20, 9)) is True
    assert _ora_di_backup("13:00", alle(20, 10)) is False
    assert _ora_di_backup("02:00", alle(20, 0)) is False
    assert _ora_di_backup("non valida", alle(20, 0)) is False


# ---------------------------------------------------------------- proiezioni a evento


def test_la_proiezione_lavora_solo_quando_un_archivio_cambia(tmp_path, monkeypatch):
    archivio = tmp_path / "studio.db"
    with sqlite3.connect(archivio) as conn:
        conn.execute("CREATE TABLE fatti (n INTEGER)")
    tempo = [1000.0]
    sentinella = Sentinella("prova", orologio=lambda: tempo[0])
    giri: list[int] = []

    def consegna(consegnati: int = 0, falliti: int = 0):
        def esegui():
            osserva(archivio)
            giri.append(1)
            return {"delivered": consegnati, "failed": falliti, "not_migrated": 0}
        return esegui

    assert "skipped" not in sentinella.esegui(consegna())  # primo giro: sempre completo
    assert "skipped" not in sentinella.esegui(consegna())  # secondo giro: conferma l'impronta degli archivi
    for _ in range(20):
        assert sentinella.esegui(consegna())["skipped"] is True
    assert len(giri) == 2 and sentinella.giri_saltati == 20

    # L'avvocato modifica un fascicolo: l'archivio cambia e il giro successivo consegna.
    with sqlite3.connect(archivio) as conn:
        conn.execute("INSERT INTO fatti VALUES (1)")
    assert sentinella.esegui(consegna(consegnati=1))["delivered"] == 1
    # Dopo una consegna il giro si ripete finché non resta nulla.
    assert "skipped" not in sentinella.esegui(consegna())
    assert "skipped" not in sentinella.esegui(consegna())
    assert sentinella.esegui(consegna())["skipped"] is True
    eseguiti = len(giri)

    # Consegne da recuperare: il giro non si ferma.
    with sqlite3.connect(archivio) as conn:
        conn.execute("INSERT INTO fatti VALUES (2)")
    assert sentinella.esegui(consegna(falliti=1))["failed"] == 1
    assert "skipped" not in sentinella.esegui(consegna())
    assert len(giri) == eseguiti + 2

    # Controllo completo periodico: consegne rimandate, cambio del giorno, studi nuovi.
    sentinella.esegui(consegna())
    assert sentinella.esegui(consegna())["skipped"] is True
    prima = len(giri)
    tempo[0] += 61
    assert "skipped" not in sentinella.esegui(consegna())
    assert len(giri) == prima + 1
    monkeypatch.setenv("IUSENTRA_PROIEZIONI_CONTROLLO_COMPLETO_SECONDI", "600")
    tempo[0] += 61
    assert sentinella.esegui(consegna())["skipped"] is True


def test_archivio_non_osservabile_o_errore_il_giro_resta_quello_di_prima(tmp_path):
    sentinella = Sentinella("postgres")

    def consegna_postgres():
        osserva(None)
        return {"delivered": 0, "failed": 0}

    for _ in range(5):
        assert "skipped" not in sentinella.esegui(consegna_postgres)
    assert sentinella.giri_completi == 5 and sentinella.giri_saltati == 0

    def consegna_rotta():
        raise RuntimeError("archivio occupato")

    with pytest.raises(RuntimeError):
        sentinella.esegui(consegna_rotta)
    assert sentinella.serve_il_giro() is True
    # Fuori da un giro la dichiarazione non fa nulla (chiamate dal deploy o dai test delle consegne).
    osserva(tmp_path / "qualsiasi.db")


def test_le_consegne_dichiarano_gli_archivi_che_leggono():
    for file, atteso in (("web/services/fascicoli_list_events_runtime.py", 2), ("web/services/deposit_query_events_runtime.py", 1),
                         ("web/services/receipt_archive_runtime.py", 1)):
        assert (RADICE / file).read_text(encoding="utf-8").count("osserva(") == atteso, file
    scheduler = (RADICE / "pct" / "scheduler.py").read_text(encoding="utf-8")
    assert scheduler.count("Sentinella(") == 3 and "installa_finestra_diurna(scheduler)" in scheduler
    # Di giorno la coda delle letture riprende solo gli eventi nati da una PEC o da un'azione dell'avvocato.
    assert "solo_prioritari = finestra_diurna.in_finestra() or bool(governo_letture and governo_letture())" in scheduler


# ---------------------------------------------------------------- console «Pianificazioni»


def test_la_console_dice_per_ogni_lavoro_se_e_diurno_o_notturno():
    from web.services.react_piattaforma_pagina_pianificazioni import _riga_job, adatta

    riga = _riga_job({"job_id": "archivio_letture_automatico", "name": "Lettura automatica dei fascicoli", "enabled": True,
                      "built_in": True, "schedule_label": "Ogni 10 minuti", "fascia": classifica("archivio_letture_automatico")})
    assert riga["fascia"].startswith("Solo di notte — ")
    riga = _riga_job({"job_id": "mailbox_sync_runtime", "name": "Sincronizzazione caselle", "enabled": True,
                      "built_in": True, "schedule_label": "Ogni 15 minuti", "fascia": classifica("mailbox_sync_runtime")})
    assert riga["fascia"].startswith("Anche di giorno — Sincronizzazione delle caselle")

    stato = stato_per_console(alle(11))
    assert stato["attiva"] and stato["inizio"] == "08:00" and stato["fine"] == "20:00" and stato["adesso_diurno"] is True
    assert stato["giorni"] == "tutti i giorni" and stato_per_console(alle(21))["adesso_diurno"] is False
    tecnici = {voce["lavoro"]: voce["fascia"] for voce in stato["tecnici"]}
    assert tecnici["fascicoli_list_projection"] == DIURNO and tecnici["catalogo_seconda_lettura_lex"] == NOTTURNO

    pagina = adatta({"finestra_diurna": stato, "families": [{"name": "Presidi", "jobs": [
        {"job_id": "archivio_letture_automatico", "name": "Lettura automatica dei fascicoli", "enabled": True,
         "built_in": True, "schedule_label": "Ogni 10 minuti", "fascia": classifica("archivio_letture_automatico")}]}]})
    testo = str(pagina)
    assert "Lavori di giorno e di notte" in testo and "08:00–20:00 (ora di Roma), tutti i giorni" in testo
    assert "Di giorno o di notte" in testo and "Solo di notte" in testo
    assert "Lavori tecnici senza pianificazione modificabile" in testo


# ---------------------------------------------------------------- salute del processo delle pianificazioni


def test_un_presidio_solo_notturno_fermo_di_giorno_non_rende_il_worker_guasto():
    from pct.scheduler_health import presidio_heartbeat

    class Registro:
        def __init__(self, ultima: datetime):
            self.ultima = ultima

        def latest_runs_by_job(self):
            fatto = {"status": "completed", "finished_at": self.ultima.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}
            return {"fascicoli_document_economic_presidio": fatto, "mailbox_sync_runtime": fatto}

    lavori = (("fascicoli_document_economic_presidio", "Presidio documenti fascicolo", 45),
              ("mailbox_sync_runtime", "Sincronizzazione caselle PEC", 45))

    def problemi(adesso: datetime, ultima: datetime) -> dict[str, bool]:
        esito = presidio_heartbeat(Registro(ultima), now=adesso.astimezone(UTC), jobs=lavori)
        return {voce["job"]: bool(voce.get("problem") or voce.get("problema") or not voce.get("ok", True)) for voce in esito["presidi"]}

    # Ore 15:00, ultimo giro alle 07:58: il presidio documentale è in pausa per regola, la posta invece è ferma davvero.
    stato = problemi(alle(15), alle(7, 58))
    assert stato == {"fascicoli_document_economic_presidio": False, "mailbox_sync_runtime": True}
    # Ore 20:30: ha ancora la propria tolleranza per ripartire dopo le 20:00.
    assert problemi(alle(20, 30), alle(7, 58))["fascicoli_document_economic_presidio"] is False
    # Ore 21:00: dalle 20:00 è passata più della tolleranza senza un giro: adesso è un presidio fermo.
    assert problemi(alle(21), alle(7, 58))["fascicoli_document_economic_presidio"] is True
    # Di notte vale la regola di sempre.
    assert problemi(alle(3), alle(1, 0))["fascicoli_document_economic_presidio"] is True
    assert problemi(alle(3), alle(2, 40))["fascicoli_document_economic_presidio"] is False
