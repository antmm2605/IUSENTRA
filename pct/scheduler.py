"""
pct/scheduler.py - Scheduler background per task automatici.

Usa APScheduler (gia' in requirements.txt) per:
  - Backup automatico giornaliero (ora configurabile)
  - Promemoria WhatsApp appuntamenti di domani (ogni giorno alle 18:00)
  - Aggiornamento scadenze SCADUTE (ogni notte)
  - Invio email di report settimanale (opzionale)

Avviato da un worker dedicato tramite pct.scheduler_worker.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock

from pct.daily_plan.clock import ROME_TZ
from pct.legal_update_autofetch import (
    LEGAL_UPDATE_PROGRESSIVE_CASSAZIONE_MAX_ITEMS,
    LEGAL_UPDATE_PROGRESSIVE_ITEM_TIMEOUT_SECONDS,
    LEGAL_UPDATE_PROGRESSIVE_PUBLISH_MAX_ITEMS,
    LEGAL_UPDATE_PROGRESSIVE_SOURCE_BUDGET,
    LEGAL_UPDATE_PROGRESSIVE_STEP1_SOURCE_CODES,
)
from pct.runtime_env import is_managed_cloud_runtime

logger = logging.getLogger("pct.scheduler")

_DAILY_PLAN_AUTOMATIC_HOUR = "5"
_DAILY_PLAN_AUTOMATIC_MINUTE = "30"
_DAILY_PLAN_RECOVERY_START = (6, 0)


def _flag_enabled(value: object) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _backup_jobs_disabled(app) -> bool:
    """Fail closed: gli archivi automatici richiedono un opt-in esplicito."""
    from pct.backup import backup_operations_disabled

    return backup_operations_disabled(app.config)


def _scheduler_bootstrap_allowed(app) -> bool:
    return bool(app.config.get("PCT_SCHEDULER_WORKER")) or _flag_enabled(
        app.config.get("ALLOW_INLINE_SCHEDULER")
    ) or _flag_enabled(os.environ.get("PCT_ALLOW_INLINE_SCHEDULER"))


def _parse_hhmm(value: object, default: str) -> tuple[int, int]:
    raw = str(value or default).strip()
    try:
        hour, minute = map(int, raw.split(":", 1))
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute
    except (TypeError, ValueError):
        pass
    default_hour, default_minute = map(int, default.split(":", 1))
    return default_hour, default_minute


def _parse_positive_int(value: object, default: int) -> int:
    try:
        parsed = int(str(value or "").strip())
        return parsed if parsed > 0 else default
    except (TypeError, ValueError):
        return default


def _as_int(value: object, default: int = 0) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return default


def _runtime_path(app, key: str, env_key: str, default: str) -> str:
    return str(app.config.get(key) or os.getenv(env_key) or default)


def _scheduler_rome_now(app) -> datetime:
    """Ora del worker; il valore fissato serve solo ai test isolati."""
    fixed = app.config.get("PCT_SCHEDULER_NOW_FOR_TESTS")
    if isinstance(fixed, datetime):
        if fixed.tzinfo is None:
            return fixed.replace(tzinfo=ROME_TZ)
        return fixed.astimezone(ROME_TZ)
    return datetime.now(ROME_TZ)


def daily_plan_startup_recovery_allowed(
    now: datetime, registry_job: dict[str, object] | None
) -> bool:
    """Decide il recupero post-avvio senza sovrapporsi al cron delle 05:30.

    Dalle 05:30 alle 05:59 APScheduler puo' ancora eseguire il cron mancato
    grazie al relativo ``misfire_grace_time``. Il recovery separato parte
    quindi solo dalle 06:00 e rispetta un'eventuale scelta umana fatta nella
    console Pianificazioni.
    """
    current = now.replace(tzinfo=ROME_TZ) if now.tzinfo is None else now.astimezone(ROME_TZ)
    if (current.hour, current.minute) < _DAILY_PLAN_RECOVERY_START:
        return False
    if registry_job is None:
        # Se il registro non e' leggibile, il cron nativo resta il presidio
        # primario; il recupero mantiene la garanzia di non lasciare vuota la
        # giornata quando il worker e' ripartito tardi.
        return True

    enabled = registry_job.get("enabled", True)
    if str(enabled).strip().lower() in {"0", "false", "off", "no", ""}:
        return False
    if str(registry_job.get("updated_by") or "system") == "system":
        return True

    # Una persona puo' mantenere il job attivo ma spostarlo o convertirlo in
    # manuale: in quel caso il suo orario prevale anche sul self-heal.
    return (
        str(registry_job.get("trigger_kind") or "cron") == "cron"
        and str(registry_job.get("hour") or "") == _DAILY_PLAN_AUTOMATIC_HOUR
        and str(registry_job.get("minute") or "") == _DAILY_PLAN_AUTOMATIC_MINUTE
    )


def comando_aggiornamento_vettori_normattiva(db: str, cartella_vettori: str) -> list[str]:
    """Aggiornamento notturno dell'indice vettoriale Normattiva (solo chunk nuovi o modificati).

    Il modello viene da ``LEX_EMBED_MODEL`` (default embeddinggemma:300m). Se Ollama non risponde,
    se l'indice non esiste o e' di un altro modello il passaggio termina senza errori: la ricerca resta
    lessicale (FTS). ``LEX_VETTORI_NOTTURNO_MASSIMO`` limita i chunk per notte (default 20.000).
    """

    massimo = _parse_positive_int(os.getenv("LEX_VETTORI_NOTTURNO_MASSIMO"), 20000)
    return [
        sys.executable,
        "-m",
        "lex.ricerca_giuridica.indice_vettoriale",
        "aggiorna",
        "--db",
        db,
        "--out",
        cartella_vettori,
        "--massimo",
        str(massimo),
        "--se-disponibile",
        "--solo-esistente",
    ]


def _run_scheduler_command(label: str, command: list[str], *, timeout_seconds: int) -> dict[str, object]:
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=max(1, int(timeout_seconds or 1)),
            env=os.environ.copy(),
        )
    except subprocess.TimeoutExpired as exc:
        logger.error("[scheduler] %s timeout dopo %ss", label, timeout_seconds)
        return {"ok": False, "timeout": True, "label": label, "stderr": str(exc)}

    if completed.returncode != 0:
        logger.error(
            "[scheduler] %s fallito rc=%s: %s",
            label,
            completed.returncode,
            (completed.stderr or completed.stdout or "")[-1200:],
        )
        return {
            "ok": False,
            "timeout": False,
            "label": label,
            "returncode": completed.returncode,
            "stderr": (completed.stderr or "")[-4000:],
            "stdout": (completed.stdout or "")[-4000:],
        }
    output = (completed.stdout or "").strip()
    riscontro = {}
    for separatore in (output.rfind("\n{"), 0):
        try:
            candidato = json.loads(output[separatore:].strip())
        except ValueError:
            continue
        if isinstance(candidato, dict):
            riscontro = candidato
            break
    saltato = riscontro.get("status") == "saltato"
    parziale = riscontro.get("status") == "parziale" or riscontro.get("interrotto_al_massimo") is True
    logger.info("[scheduler] %s %s: %s", label, "saltato" if saltato else "parziale" if parziale else "completato",
                (completed.stdout or "").strip()[-800:])
    return {
        "ok": True, "skipped": saltato, "partial": parziale, "reason": riscontro.get("reason", ""),
        "totals": {key: value for key, value in riscontro.items() if isinstance(value, (int, float))},
        "timeout": False,
        "label": label,
        "returncode": completed.returncode,
        "stdout": (completed.stdout or "")[-4000:],
    }


ESCLUSI_SOLO_PROVA = "solo studi di prova"


def _esito_canale_posta(channel_report: object) -> dict[str, object]:
    """Esito di una casella (PEC o posta ordinaria) in un giro di ``mailbox_sync_runtime``.

    Lo stesso errore della casella si segnala una volta sola (decisione del 19/11/2026). Una casella lenta, la cui
    sincronizzazione prosegue in sfondo oltre il tempo del giro, non è un guasto: 23/11/2026, lo scheduler dell'8080
    risultava «unhealthy» dopo giri che avevano letto la PEC mentre la posta ordinaria finiva in sfondo. Diventa un
    avviso dal terzo giro di fila.
    """
    channel = channel_report if isinstance(channel_report, dict) else {}
    result = channel.get("result") if isinstance(channel.get("result"), dict) else {}
    errore = str(result.get("errore") or result.get("sync_errore") or "").strip()
    gia_segnalato = bool(result.get("gia_segnalato"))
    in_sfondo = bool(result.get("in_sfondo")) and int(result.get("tentativi") or 1) < 3
    warning = (bool(result.get("warning")) or bool(errore)) and not gia_segnalato and not in_sfondo
    reason = str(channel.get("reason") or "")
    return {
        "ok": channel.get("ok"),
        "skipped": bool(channel.get("skipped")),
        "reason": reason,
        "nuove": _as_int(result.get("nuove")),
        "pst_trovate": _as_int(result.get("pst_trovate")),
        "allegati_salvati": _as_int(result.get("allegati_salvati")),
        "warning": warning,
        "errore": errore,
        "in_sfondo": in_sfondo,
        "gia_segnalato": gia_segnalato,
        "errore_del_giro": bool(channel.get("ok") is False and not gia_segnalato and not in_sfondo and not reason.strip()
                                and "non configurato" not in errore.lower()),
    }


def _esito_canale_nel_log(canale: object) -> str:
    """«ok» solo se la casella è stata letta: un errore o una lettura proseguita in sfondo si scrivono nel log."""
    canale = canale if isinstance(canale, dict) else {}
    if canale.get("reason"):
        return str(canale["reason"])
    risultato = canale.get("result") if isinstance(canale.get("result"), dict) else {}
    if risultato.get("in_sfondo"):
        return "in_sfondo"
    if risultato.get("errore") or risultato.get("sync_errore") or canale.get("ok") is False:
        return "errore"
    return "ok"


def start_scheduler(app):
    """
    Avvia lo scheduler APScheduler in background.
    Chiamare una sola volta dal worker dedicato.
    Sicuro in modalita' multi-worker grazie al lock ambientale.
    """
    if _flag_enabled(os.environ.get("PCT_DISABLE_SCHEDULER")) or _flag_enabled(
        app.config.get("DISABLE_SCHEDULER")
    ):
        logger.info("[scheduler] Avvio disabilitato da configurazione.")
        return None
    if not _scheduler_bootstrap_allowed(app):
        logger.info(
            "[scheduler] Avvio ignorato: consentito solo su worker dedicato o con override esplicito."
        )
        return None
    # Evita di avviare lo scheduler in Flask debug reloader (processo duplicato)
    if os.environ.get("WERKZEUG_RUN_MAIN") == "true" and app.debug:
        return
    # Evita doppioni in ambienti multi-worker (usa solo il master process)
    if os.environ.get("PCT_SCHEDULER_RUNNING"):
        return
    os.environ["PCT_SCHEDULER_RUNNING"] = "1"

    try:
        from apscheduler.schedulers.background import BackgroundScheduler
        from apscheduler.triggers.cron import CronTrigger
    except ImportError:
        logger.warning("APScheduler non disponibile - task automatici disabilitati.")
        return

    # misfire_grace_time di APScheduler vale 1 secondo per default: su un worker
    # occupato (OCR della pipeline PEC, aggiornamenti legali) il giro successivo
    # dei presidi veniva semplicemente saltato e registrato come "missed",
    # lasciando lo studio senza PEC lavorate senza che nulla sembrasse rotto.
    # Cinque minuti di tolleranza fanno recuperare il giro; max_instances=1 e
    # coalesce evitano che i giri arretrati si accumulino e saturino la CPU.
    # Un lavoro alla volta per corsia (pct/scheduler_corsie.py): prima erano dieci thread condivisi.
    from pct.scheduler_corsie import esecutori

    scheduler = BackgroundScheduler(
        timezone="Europe/Rome",
        executors=esecutori(),
        job_defaults={"misfire_grace_time": 300, "coalesce": True, "max_instances": 1},
    )
    # Il cron mattutino, il recupero post-avvio e il primo giro incrementale
    # condividono il mutex: anche in caso di misfire o restart non possono
    # materializzare due volte lo stesso piano nello stesso processo.
    daily_plan_full_lock = Lock()
    registry_repo = None

    # ---- Backup giornaliero ----
    ora_backup = app.config.get("BACKUP_ORA", os.getenv("PCT_BACKUP_ORA", "02:00"))
    h, m = _parse_hhmm(ora_backup, "02:00")

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour=h, minute=m), id="backup_giornaliero")
    def _backup():
        with app.app_context():
            if _backup_jobs_disabled(app):
                logger.info("[scheduler] Backup giornaliero non eseguito: archivi automatici disattivati.")
                return {"ok": True, "skipped": True, "reason": "backup_jobs_disabled"}
            try:
                # La copia entra nel registro dei backup dello studio (cartella
                # BACKUP_DIR, cifratura e conservazione della configurazione
                # backup): prima finiva in chiaro in /tmp, fuori dal registro e
                # persa alla ricreazione del container (art. 32 par. 1 lett. c GDPR).
                from pct.backup import GestioneBackup, StatoBackup, TipoBackup
                percorsi = {
                    nome: str(app.config.get(chiave) or "")
                    for nome, chiave in (
                        ("agenda", "AGENDA_DB"),
                        ("clienti", "CLIENTI_DB"),
                        ("fascicoli", "FASCICOLI_DB"),
                        ("messaggi", "MESSAGGI_DB"),
                        ("documenti", "FASCICOLI_DOCS"),
                    )
                    if app.config.get(chiave)
                }
                gestore = GestioneBackup(
                    directory_backup=str(app.config.get("BACKUP_DIR") or "./backup"),
                    percorsi_dati=percorsi,
                )
                record = gestore.esegui_backup(tipo=TipoBackup.COMPLETO, nota="Backup giornaliero automatico")
                if record.stato != StatoBackup.OK:
                    logger.error("[scheduler] Backup fallito: %s", record.errore)
                    return {"ok": False, "error": str(record.errore or "")[:300]}
                logger.info("[scheduler] Backup completato nel registro: %s", record.id)
                return {"ok": True, "backup_id": record.id, "cifrato": bool(record.cifrato)}
            except Exception as e:
                logger.error(f"[scheduler] Backup fallito: {e}")
                return {"ok": False, "error": str(e)[:300]}

    if app.config.get("MULTI_TENANT"):
        from pct.scheduler_backup_studi import esegui_backup_studi

        scheduler.add_job(
            esegui_backup_studi, CronTrigger(timezone="Europe/Rome", minute="*"),
            id="backup_pianificato_studi", args=[app],
        )

    # ---- Aggiornamento scadenze scadute (ogni notte alle 00:05) ----
    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour=0, minute=5), id="aggiorna_scadute")
    def _aggiorna_scadute():
        with app.app_context():
            try:
                from pct.scadenziario import GestioneScadenziario
                targets, motivo = _mailbox_sync_plan()
                if not targets:
                    return _presidio_senza_target("aggiorna_scadute", motivo)
                conteggi = {}
                for _label, paths in targets:
                    gs = GestioneScadenziario(
                        db_path=_mirror_scheduler(paths, "SCADENZIARIO_DB", "scadenziario/scadenze.json"),
                        studio_db=_backend_scheduler(paths),
                    )
                    for chiave, valore in gs.aggiorna_scadute().items():
                        conteggi[chiave] = conteggi.get(chiave, 0) + valore
            except Exception as e:
                # Esito veritiero per la console Pianificazioni: un errore non risulta «eseguito».
                logger.error(f"[scheduler] Aggiorna scadute fallito: {e}")
                return {"ok": False, "error": str(e)[:300]}
            sintesi = (f"Priorità ricalcolate su {conteggi['aperte']} scadenze aperte: "
                       f"{conteggi['scadute_da_chiudere']} scadute da chiudere, "
                       f"{conteggi['esiti_udienza_da_registrare']} udienze con esito da registrare.")
            logger.info(f"[scheduler] {sintesi}")
            return {"ok": True, "message": sintesi, "studi": len(targets), **conteggi}

    # ---- Promemoria WhatsApp agli orari dei singoli studi ----
    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", minute="*"), id="wa_reminder")
    def _wa_reminder():
        from pct.scheduler_promemoria_wa import esegui_promemoria_studio

        with app.app_context():
            ora = _scheduler_rome_now(app)
            targets, motivo = _mailbox_sync_plan(posta=True)
            if not targets:
                return _presidio_senza_target("wa_reminder", motivo)
            job = registry_repo.get_job("wa_reminder") if registry_repo is not None else None
            if job and not job["enabled"]:
                return {"ok": True, "skipped": True, "reason": "pianificazione_whatsapp_disattivata"}
            orario_di_studio = not job or (
                job["trigger_kind"] == "cron" and job["hour"] in {"", "*"}
                and job["minute"] in {"*", "*/1"} and not job.get("day_of_week")
            )
            riepilogo = {"studi": 0, "inviati": 0, "errori": 0}
            for etichetta, paths in targets:
                try:
                    esito = esegui_promemoria_studio(
                        paths, ora, backend=lambda: _backend_scheduler(paths), mirror=_mirror_scheduler,
                        usa_orario_studio=orario_di_studio,
                    )
                    if esito is None:
                        continue
                    riepilogo["studi"] += 1
                    riepilogo["inviati"] += esito["inviati"]
                    riepilogo["errori"] += esito["errori"]
                except Exception:
                    logger.exception("[scheduler] Promemoria WhatsApp non completati per %s", etichetta)
                    riepilogo["errori"] += 1
            if not riepilogo["studi"] and not riepilogo["errori"]:
                return {"ok": True, "skipped": True, "reason": "nessun_promemoria_previsto"}
            return {"ok": not riepilogo["errori"], **riepilogo}

    # ---- Aggiorna parcelle scadute (ogni giorno alle 01:00) ----
    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour=1, minute=0), id="aggiorna_parcelle_scadute")
    def _parcelle_scadute():
        with app.app_context():
            try:
                from pct.fatturazione import GestioneFatturazione

                targets, motivo = _mailbox_sync_plan()
                if not targets:
                    return _presidio_senza_target("aggiorna_parcelle_scadute", motivo)
                aggiornate = 0
                for _label, paths in targets:
                    gf = GestioneFatturazione(
                        db_path=_mirror_scheduler(paths, "FATTURAZIONE_DB", "fatturazione/parcelle.json"),
                        studio_db=_backend_scheduler(paths),
                    )
                    aggiornate += gf.aggiorna_scadute()
                logger.info("[scheduler] Parcelle scadute aggiornate: %d.", aggiornate)
                return {"ok": True, "aggiornate": aggiornate, "studi": len(targets)}
            except Exception as e:
                logger.error(f"[scheduler] Parcelle scadute fallito: {e}")
                return {"ok": False, "error": str(e)}

    # ---- Sync uffici giudiziari da fonti ufficiali (ogni giorno alle 03:30) ----
    # Fonti: PST MinGiust, giustizia-amministrativa.it, giustiziatributaria.gov.it, IPA PEC
    sync_uffici_ora = app.config.get("UFFICI_SYNC_ORA", os.getenv("PCT_UFFICI_SYNC_ORA", "03:30"))
    uh, um = _parse_hhmm(sync_uffici_ora, "03:30")

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour=uh, minute=um), id="sync_uffici")
    def _sync_uffici():
        with app.app_context():
            try:
                from pct.sync_uffici import esegui_sync_completo
                cache_path = (
                    app.config.get("UFFICI_GIUDIZIARI_DB")
                    or os.getenv("PCT_UFFICI_DB", "/data/uffici/uffici_giudiziari.json")
                )
                report = esegui_sync_completo(cache_path)
                if report.get("ok"):
                    logger.info(
                        "[scheduler] Sync uffici completato: %d totali, +%d nuovi, %d PEC aggiornate, resolver PST=%s, report=%s",
                        report.get("n_totale_post", 0),
                        report.get("n_nuovi", 0),
                        report.get("n_pec_aggiornate", 0),
                        "ok" if (report.get("resolver_pst") or {}).get("ok") else "da_verificare",
                        report.get("report_markdown_path") or "n.d.",
                    )
                    # Log warning per ogni fonte fallita
                    for fonte, stato in report.get("fonti", {}).items():
                        if not stato.get("ok"):
                            logger.warning(
                                "[scheduler] Sync uffici: fonte '%s' non disponibile (%s)",
                                fonte, stato.get("motivo", "errore"),
                            )
                else:
                    logger.error("[scheduler] Sync uffici fallito: %s", report.get("errore"))
                mancanti = [fonte for fonte, stato in report.get("fonti", {}).items() if not stato.get("ok")]
                return {**report, "fonti_non_disponibili": len(mancanti),
                        "status": "parziale" if report.get("ok") and mancanti else "",
                        "message": report.get("errore") or ", ".join(mancanti)}
            except Exception as e:
                logger.error(f"[scheduler] Sync uffici fallito: {e}")
                return {"ok": False, "error": str(e)}

    # ---- Certificati pubblici PST di cifratura Atto.enc (settimanale) ----
    cert_sync_ora = app.config.get(
        "PST_CERTIFICATI_CIFRATURA_SYNC_ORA",
        os.getenv("PCT_PST_CERTIFICATI_CIFRATURA_SYNC_ORA", "03:45"),
    )
    cert_h, cert_m = _parse_hhmm(cert_sync_ora, "03:45")
    cert_day = str(
        app.config.get(
            "PST_CERTIFICATI_CIFRATURA_SYNC_GIORNO",
            os.getenv("PCT_PST_CERTIFICATI_CIFRATURA_SYNC_GIORNO", "sun"),
        )
        or "sun"
    ).strip() or "sun"

    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", day_of_week=cert_day, hour=cert_h, minute=cert_m),
        id="pst_certificati_cifratura_weekly",
    )
    def _sync_certificati_cifratura_pst():
        with app.app_context():
            try:
                from pct.pst_cifratura import (
                    esegui_controllo_settimanale_certificati_cifratura,
                )

                force_refresh = _flag_enabled(
                    app.config.get("PCT_PST_CERTIFICATI_CIFRATURA_FORCE_REFRESH")
                    or os.getenv("PCT_PST_CERTIFICATI_CIFRATURA_FORCE_REFRESH")
                )
                report = esegui_controllo_settimanale_certificati_cifratura(
                    force_refresh=force_refresh,
                    max_workers=_parse_positive_int(
                        app.config.get("PST_CERTIFICATI_CIFRATURA_WORKERS")
                        or os.getenv("PCT_PST_CERTIFICATI_CIFRATURA_WORKERS"),
                        6,
                    ),
                )
                if report.get("ok"):
                    logger.info(
                        "[scheduler] Certificati PST cifratura aggiornati: %d/%d, report=%s",
                        report.get("scaricati_o_validi", 0),
                        report.get("totale", 0),
                        report.get("report_path", "n.d."),
                    )
                else:
                    logger.warning(
                        "[scheduler] Certificati PST cifratura: %d ok, %d errori, report=%s",
                        report.get("scaricati_o_validi", 0),
                        report.get("errori", 0),
                        report.get("report_path", "n.d."),
                    )
                return report
            except Exception as e:
                logger.error("[scheduler] Certificati PST cifratura falliti: %s", e)
                return {"ok": False, "error": str(e), "job": "pst_certificati_cifratura_weekly"}

    # ---- Corte costituzionale open data (settimanale) ----
    # Riscarica P_json2001_oggi.zip e CC_OpenMassime_2001_oggi.zip dal sito ufficiale e importa nel
    # corpus giurisprudenziale (globale e di ogni studio) solo l'anno corrente e il precedente: le righe
    # invariate si saltano. L'archivio storico completo lo carica il deploy una tantum (passo 7c).
    cortecost_h, cortecost_m = _parse_hhmm(os.getenv("PCT_CORTECOST_SYNC_ORA", "04:20"), "04:20")
    cortecost_day = str(os.getenv("PCT_CORTECOST_SYNC_GIORNO", "sat") or "sat").strip() or "sat"

    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", day_of_week=cortecost_day, hour=cortecost_h, minute=cortecost_m),
        id="corte_costituzionale_opendata_weekly",
    )
    def _corte_costituzionale_opendata_weekly():
        with app.app_context():
            cartella = _runtime_path(
                app,
                "CORTECOST_OPENDATA_DIR",
                "PCT_CORTECOST_OPENDATA_DIR",
                "/data/fonti_ufficiali/cortecost",
            )
            comando = [
                sys.executable,
                "tools/cortecost_importa.py",
                "--cartella",
                cartella,
                "--scarica",
                "--periodi",
                "2001_oggi",
                "--anni-recenti",
                "2",
                "--tutti-i-tenant",
                "--registry",
                str(app.config.get("TENANTS_REGISTRY") or os.getenv("PCT_TENANTS_REGISTRY") or "/data/tenants.json"),
                "--json",
            ]
            return _run_scheduler_command(
                "corte costituzionale open data",
                comando,
                timeout_seconds=_parse_positive_int(os.getenv("PCT_CORTECOST_SYNC_TIMEOUT_SECONDS"), 3600),
            )

    def _run_legal_monitor(source_ids, label):
        with app.app_context():
            try:
                from pct.legal_intelligence import GestioneLegalIntelligence

                gestore = GestioneLegalIntelligence(
                    db_path=app.config.get("LEGAL_INTELLIGENCE_DB", "./intelligence/legal_intelligence.json"),
                    normative_db_path=app.config.get("NORMATIVE_TABLES_DB", "./intelligence/tabelle_normative.json"),
                )
                report = gestore.run_monitor_cycle(source_ids=source_ids, sync_tables=(label != "daily"))
                if report.get("ok"):
                    logger.info(
                        "[scheduler] Legal intelligence %s: %d fonti aggiornate, %d tabelle sincronizzate",
                        label,
                        report.get("successful", 0),
                        report.get("normative_sync", {}).get("processed_tables", 0),
                    )
                else:
                    logger.warning(
                        "[scheduler] Legal intelligence %s: %d ok / %d fallite / %d tabelle in sync",
                        label,
                        report.get("successful", 0),
                        report.get("failed", 0),
                        report.get("normative_sync", {}).get("processed_tables", 0),
                    )
                if report.get("limited"):
                    report["message"] = "Contenuto non verificato: " + ", ".join(report["limited"])
                return report
            except Exception as e:
                logger.error("[scheduler] Legal intelligence %s fallito: %s", label, e)
                return {"ok": False, "error": str(e)}

    def _run_legal_updates(source_ids, label, *, auto_publish=True):
        with app.app_context():
            try:
                from pct.legal_update_autofetch import LegalAutoFetchConfig, run_legal_update_autofetch_tick
                from pct.legal_update_batch_runner import LegalUpdateJobConfig

                timeout_seconds = _parse_positive_int(
                    app.config.get("LEGAL_UPDATES_ITEM_TIMEOUT_SECONDS")
                    or os.getenv("LEGAL_UPDATES_ITEM_TIMEOUT_SECONDS")
                    or os.getenv("IUSENTRA_LEGAL_UPDATES_ITEM_TIMEOUT_SECONDS"),
                    LEGAL_UPDATE_PROGRESSIVE_ITEM_TIMEOUT_SECONDS,
                )
                publish_max_items = _parse_positive_int(
                    app.config.get("LEGAL_UPDATES_PUBLISH_MAX_ITEMS")
                    or os.getenv("LEGAL_UPDATES_PUBLISH_MAX_ITEMS")
                    or os.getenv("IUSENTRA_LEGAL_UPDATES_PUBLISH_MAX_ITEMS"),
                    LEGAL_UPDATE_PROGRESSIVE_PUBLISH_MAX_ITEMS,
                )
                source_budget = _parse_positive_int(
                    app.config.get("LEGAL_AUTOFETCH_SOURCE_BUDGET")
                    or os.getenv("LEGAL_AUTOFETCH_SOURCE_BUDGET")
                    or os.getenv("IUSENTRA_LEGAL_AUTOFETCH_SOURCE_BUDGET"),
                    min(max(1, len(source_ids or [])), LEGAL_UPDATE_PROGRESSIVE_SOURCE_BUDGET),
                )
                os.environ.setdefault(
                    "IUSENTRA_CASSAZIONE_LATEST_MAX_ITEMS",
                    str(LEGAL_UPDATE_PROGRESSIVE_CASSAZIONE_MAX_ITEMS),
                )
                job_config = LegalUpdateJobConfig(
                    intelligence_db=str(
                        app.config.get("LEGAL_INTELLIGENCE_DB")
                        or "./intelligence/legal_intelligence.json"
                    ),
                    giurisprudenza_db=str(
                        app.config.get("GIURISPRUDENZA_DB")
                        or "./intelligence/giurisprudenza.json"
                    ),
                    ai_base_url=str(
                        app.config.get("LOCAL_AI_BASE_URL", "")
                        or app.config.get("PCT_LOCAL_AI_BASE_URL", "")
                    ),
                    ai_model=str(
                        app.config.get("LOCAL_AI_CHAT_MODEL", "")
                        or app.config.get("OLLAMA_MODEL", "mistral")
                    ),
                    export_json_enabled=_flag_enabled(app.config.get("LEGAL_UPDATES_EXPORT_JSON_ENABLED")),
                    mirror_giurisprudenza_json_enabled=_flag_enabled(
                        app.config.get("LEGAL_UPDATES_MIRROR_GIURISPRUDENZA_JSON_ENABLED")
                    ),
                )
                config = LegalAutoFetchConfig.from_job_config(
                    job_config,
                    source_budget=source_budget,
                    item_timeout_seconds=timeout_seconds,
                    publish_max_items=publish_max_items,
                    execute_due_sources=auto_publish,
                )
                report = run_legal_update_autofetch_tick(config, source_codes=source_ids)
                plan = report.get("plan") or {}
                execution = report.get("execution_report") or {}
                logger.info(
                    "[scheduler] Legal updates %s: %d fonti pianificate, %d job accodati, %d news autopubblicate, %d timeout per elemento",
                    label,
                    int(plan.get("selected_count") or 0),
                    len(report.get("enqueued_jobs") or []),
                    int((execution.get("autopublished") or {}).get("count") or 0),
                    int(execution.get("timeouts") or 0),
                )
                fonti = execution.get("reports") or []
                errori_fonti = [str(row.get("label") or "fonte") for row in fonti if not row.get("ok")]
                report["totals"] = {
                    "fonti_pianificate": int(plan.get("selected_count") or 0),
                    "fonti_eseguite": len(fonti),
                    "fonti_fallite": len(errori_fonti),
                    "timeout": int(execution.get("timeouts") or 0),
                    "news_pubblicate": int((execution.get("autopublished") or {}).get("count") or 0),
                    "verifiche_pubblicazione_rinviate": int((execution.get("autopublished") or {}).get("verification_deferred") or 0),
                }
                if report.get("status") == "parziale":
                    report["message"] = "Verifica di pubblicazione da riprendere al prossimo giro. Le proposte restano nella coda di revisione."
                if not report.get("ok"):
                    report["error"] = "Fonti o pubblicazioni da riprendere: " + (
                        ", ".join(errori_fonti) or "pubblicazione incompleta"
                    )
                return report
            except Exception as e:
                logger.error("[scheduler] Legal updates %s fallito: %s", label, e)
                return {"ok": False, "error": str(e), "label": label}

    def _run_official_archives_sync(label: str):
        with app.app_context():
            official_db = _runtime_path(
                app,
                "LEX_OFFICIAL_DB",
                "PCT_LEX_OFFICIAL_DB",
                "/data/fonti_ufficiali/lex_sources.sqlite",
            )
            official_raw = _runtime_path(
                app,
                "LEX_OFFICIAL_RAW_DIR",
                "PCT_LEX_OFFICIAL_RAW_DIR",
                "/data/fonti_ufficiali/raw",
            )
            official_text = _runtime_path(
                app,
                "LEX_OFFICIAL_TEXT_DIR",
                "PCT_LEX_OFFICIAL_TEXT_DIR",
                "/data/fonti_ufficiali/text",
            )
            official_jsonl = _runtime_path(
                app,
                "LEX_OFFICIAL_JSONL",
                "PCT_LEX_OFFICIAL_JSONL",
                "/data/fonti_ufficiali/index/lex_sources_chunks.jsonl",
            )
            normativa_raw = _runtime_path(
                app,
                "NORMATTIVA_RAW_DIR",
                "PCT_NORMATTIVA_RAW_DIR",
                "/data/normativa/raw",
            )
            from lex.retrieval.normativa_catalog import library_path
            from lex.ricerca_giuridica.ibrida import cartella_vettori_predefinita

            normativa_db = _runtime_path(
                app,
                "NORMATTIVA_DB",
                "PCT_NORMATTIVA_DB",
                "/data/normativa/normattiva.sqlite",
            )
            normativa_report = _runtime_path(
                app,
                "NORMATTIVA_IMPORT_REPORT",
                "PCT_NORMATTIVA_IMPORT_REPORT",
                "/data/normativa/reports/normattiva_import_report.json",
            )
            normativa_manifest = _runtime_path(
                app,
                "NORMATTIVA_DOWNLOAD_MANIFEST",
                "PCT_NORMATTIVA_DOWNLOAD_MANIFEST",
                "/data/normativa/manifests/normattiva_download_manifest.json",
            )
            normativa_vettori = _runtime_path(
                app,
                "LEX_NORMATTIVA_VETTORI_DIR",
                "LEX_NORMATTIVA_VETTORI_DIR",
                str(cartella_vettori_predefinita(normativa_db)),
            )
            # stessa vigenza del pacchetto caricato dal PC (testo in vigore); ORIGINALE solo se richiesto
            vigenza_normattiva = str(os.getenv("IUSENTRA_NORMATTIVA_VIGENZA", "VIGENTE") or "VIGENTE").strip().upper()
            if vigenza_normattiva not in {"VIGENTE", "ORIGINALE"}:
                vigenza_normattiva = "VIGENTE"
            max_issues = _parse_positive_int(
                app.config.get("LEGAL_UPDATES_GAZZETTA_MAX_ISSUES")
                or os.getenv("IUSENTRA_GAZZETTA_MAX_ISSUES"),
                12,
            )
            timeout_seconds = _parse_positive_int(
                app.config.get("LEGAL_OFFICIAL_ARCHIVES_TIMEOUT_SECONDS")
                or os.getenv("IUSENTRA_LEGAL_OFFICIAL_ARCHIVES_TIMEOUT_SECONDS"),
                7200,
            )
            commands = [
                (
                    "gazzetta ufficiale",
                    [
                        sys.executable,
                        "tools/gazzetta_ufficiale_sync.py",
                        "--db",
                        official_db,
                        "--raw-dir",
                        official_raw,
                        "--text-dir",
                        official_text,
                        "--jsonl",
                        official_jsonl,
                        "--max-issues",
                        str(max_issues),
                        "--init-db",
                        "--export-jsonl",
                    ],
                ),
                (
                    "normattiva download core",
                    [
                        sys.executable,
                        "tools/normattiva_multi_sync.py",
                        "--download-core",
                        "--replace-existing",
                        "--out",
                        normativa_raw,
                        "--manifest",
                        normativa_manifest,
                        "--vigenza",
                        vigenza_normattiva,
                        "--sleep",
                        str(os.getenv("IUSENTRA_NORMATTIVA_DOWNLOAD_SLEEP_SECONDS", "1.0")),
                    ],
                ),
                (
                    "normattiva import lex",
                    [
                        sys.executable,
                        "tools/normattiva_import.py",
                        "--raw-dir",
                        normativa_raw,
                        "--db",
                        normativa_db,
                        "--solo-sql",
                        "--report",
                        normativa_report,
                        "--solo-vigenza",
                        vigenza_normattiva,
                    ],
                ),
                (
                    # Articoli divisi male dalla vecchia regola testuale (c.p.a., 669-terdecies dentro 669, art. 2317
                    # c.c. troncato...): riallineamento idempotente, tocca solo i documenti con difetti.
                    "normattiva riallineamento articoli",
                    [
                        sys.executable,
                        "tools/normattiva_riallinea.py",
                        "--db",
                        normativa_db,
                    ],
                ),
                (
                    # Leggi ordinarie essenziali (Costituzione, l. 241/1990, l. 53/1994, l. 742/1969...): Open Data
                    # non le distribuisce; si integrano dal file del repository (idempotente, solo archivio VIGENTE).
                    "normattiva integrazione leggi essenziali",
                    [
                        sys.executable,
                        "tools/normattiva_integra_leggi.py",
                        "--db",
                        normativa_db,
                        "--vigenza",
                        vigenza_normattiva,
                    ],
                ),
                (
                    # Norme delle schede dei modelli d'atto: acquisizione delle fonti mancanti dalle fonti ufficiali,
                    # verifica di presenza, abrogazione e impronta, proposte di revisione per l'avvocato.
                    "schede atti: fonti e verifica norme",
                    [
                        sys.executable,
                        "tools/schede_fonti.py",
                        "notturno",
                        "--db",
                        str(library_path(Path(normativa_db))),
                    ],
                ),
                (
                    "normattiva vettori lex",
                    comando_aggiornamento_vettori_normattiva(normativa_db, normativa_vettori),
                ),
                (
                    "biblioteca vettori lex",
                    comando_aggiornamento_vettori_normattiva(
                        str(library_path(Path(normativa_db))),
                        str(cartella_vettori_predefinita(library_path(Path(normativa_db)))),
                    ),
                ),
            ]
            results = [
                _run_scheduler_command(f"{label}: {step_label}", command, timeout_seconds=timeout_seconds)
                for step_label, command in commands
            ]
            logger.info(
                "[scheduler] Archivi ufficiali %s: %d/%d passaggi completati",
                label,
                sum(1 for row in results if row.get("ok") and not (row.get("skipped") or row.get("partial"))),
                len(results),
            )
            return results

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour=23, minute=0), id="legal_official_archives_daily")
    def _legal_official_archives_daily():
        risultati = _run_official_archives_sync("daily")
        errori = [r for r in risultati if not r.get("ok")]
        incompleti = [r for r in risultati if r.get("ok") and (r.get("skipped") or r.get("partial"))]
        return {
            "ok": not errori,
            "status": "parziale" if incompleti else "",
            "completati": len(risultati) - len(errori) - len(incompleti),
            "incompleti": len(incompleti),
            "errori": len(errori),
            "message": ". ".join(
                f"{r.get('label')}: {str(r.get('reason') or 'passaggio incompleto').replace('_', ' ')}"
                for r in [*errori, *incompleti]
            ),
        }

    @scheduler.scheduled_job("interval", minutes=2, id="embeddinggemma2_initial_normattiva")
    def _embeddinggemma2_initial_normattiva():
        from pct.embeddinggemma2_migration_job import run_registered_batch
        from pct.scheduler_registry import scheduler_registry_repository

        with app.app_context():
            return run_registered_batch(app.config, scheduler_registry_repository(app.config))

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour=5, minute=45), id="legal_monitor_daily")
    def _legal_monitor_daily():
        return _run_legal_monitor(
            [
                "normattiva",
                "gazzetta_ufficiale",
                "cnf",
                "cassazione",
                "corte_costituzionale",
                "giustizia_amministrativa",
                "eur_lex",
                "bancaditalia",
                "istat",
                "cassa_forense",
                "corte_conti",
                "ministero_lavoro",
                "anac",
                "cedu",
            ],
            "daily",
        )

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour="6,12,18", minute=15), id="legal_monitor_pst")
    def _legal_monitor_pst():
        from pct.legal_intelligence import official_telematic_source_ids
        _run_legal_monitor(list(official_telematic_source_ids()), "telematico")

    # misfire_grace_time ampio: il lavoro sta nella corsia lunga e, se la corsia è occupata, deve aspettare
    # il suo turno invece di essere «saltato» dopo 5 minuti.
    @scheduler.scheduled_job(
        "interval", minutes=30, id="notiziario_fonti_ufficiali", max_instances=1, coalesce=True, misfire_grace_time=1500,
    )
    def _notiziario_fonti_ufficiali():
        # Notizie utili: solo le fonti scadute secondo la loro frequenza (pct/notiziario/fonti.py).
        from pct.notiziario.pianificazione import esegui_da_pianificazione

        with app.app_context():
            try:
                esito = esegui_da_pianificazione(app.config)
                logger.info(
                    "[scheduler] Notizie utili: %d fonti interrogate, %d notizie nuove, %d non raggiungibili",
                    int(esito.get("fonti_interrogate") or 0),
                    int(esito.get("notizie_nuove") or 0),
                    len(esito.get("fonti_non_raggiungibili") or []),
                )
                return esito
            except Exception as e:
                logger.error("[scheduler] Notizie utili non aggiornate: %s", e)
                return {"ok": False, "status": "errore", "error": str(e)}

    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", minute=25), id="gazzetta_ufficiale_sommari", max_instances=1, coalesce=True,
        misfire_grace_time=3000,
    )
    def _gazzetta_ufficiale_sommari():
        # Gazzetta Ufficiale: sommari ufficiali dei fascicoli nuovi delle sei serie (pct/gazzetta/).
        from pct.gazzetta.pianificazione import esegui_da_pianificazione

        with app.app_context():
            try:
                esito = esegui_da_pianificazione(app.config, con_storico=True)
                logger.info(
                    "[scheduler] Gazzetta Ufficiale: %d fascicoli nuovi, %d atti, serie non raggiungibili: %s",
                    int(esito.get("fascicoli_nuovi") or 0),
                    int(esito.get("atti_nuovi") or 0),
                    ", ".join(esito.get("serie_non_raggiungibili") or []) or "nessuna",
                )
                return esito
            except Exception as e:
                logger.error("[scheduler] Gazzetta Ufficiale non aggiornata: %s", e)
                return {"ok": False, "status": "errore", "error": str(e)}

    # Testi della Giustizia amministrativa e prassi AdE/INPS: l'app è l'unico scrittore dei due archivi (come per la
    # Gazzetta). Ogni giro dura al più PCT_GA_TEMPO_GIRO / PCT_PRASSI_TEMPO_GIRO secondi e riprende la coda.
    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", minute=5), id="giustizia_amministrativa_testi", max_instances=1, coalesce=True,
        misfire_grace_time=3000,
    )
    def _giustizia_amministrativa_testi():
        from pct.fonti_in_sfondo import giro_testi_ga

        with app.app_context():
            try:
                esito = giro_testi_ga(app.config)
                logger.info("[scheduler] Testi Giustizia amministrativa: %d letti, %d non letti, in coda %d",
                            int(esito.get("letti") or 0), int(esito.get("errori") or 0),
                            int((esito.get("stati") or {}).get("da_leggere") or 0))
                return esito
            except Exception as e:
                logger.error("[scheduler] Testi Giustizia amministrativa non aggiornati: %s", e)
                return {"ok": False, "status": "errore", "error": str(e)}

    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", minute=35), id="prassi_agenzia_entrate_inps", max_instances=1, coalesce=True,
        misfire_grace_time=3000,
    )
    def _prassi_agenzia_entrate_inps():
        from pct.fonti_in_sfondo import giro_prassi

        with app.app_context():
            try:
                esito = giro_prassi(app.config)
                logger.info("[scheduler] Prassi Agenzia delle Entrate e INPS: %d testi nuovi", int(esito.get("testi_nuovi") or 0))
                return esito
            except Exception as e:
                logger.error("[scheduler] Prassi Agenzia delle Entrate e INPS non aggiornata: %s", e)
                return {"ok": False, "status": "errore", "error": str(e)}

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour=6, minute=5), id="legal_sources_daily_check", max_instances=1, coalesce=True)
    def _legal_sources_daily_check():
        # «Controllo giornaliero delle fonti ufficiali» della Ricerca legale: stesso motore del pulsante della
        # pagina (impronta e diff delle fonti registrate in legal_intelligence/sources.py). Senza questo job il
        # cruscotto restava «ultimo controllo mai eseguito» (LEX-28, 03/11/2026).
        with app.app_context():
            try:
                from legal_intelligence.engine import LegalIntelligenceDailyEngine
                from legal_intelligence.fetcher import OfficialSourceFetcher
                from web.blueprints.legal_intelligence import _daily_db_path
                from web.services.fascicoli_presidi_runtime import _active_tenants, _attach_tenant_context

                studi = _active_tenants(app)
                if app.config.get("MULTI_TENANT") and not studi:
                    return {"ok": False, "error": "Registro degli studi attivi non disponibile."}

                fetcher = OfficialSourceFetcher()
                risposte = {}

                def fonte_condivisa(fonte, _headers):
                    # La fonte è pubblica. La stessa risposta completa alimenta cronologia e diff dei singoli studi.
                    if fonte.id not in risposte:
                        risposte[fonte.id] = fetcher.fetch(fonte)
                    return risposte[fonte.id]

                resoconti = []
                if studi:
                    from pct.tenant import GestioneTenant

                    manager = GestioneTenant(registry_path=app.config["TENANTS_REGISTRY"])
                    for studio in studi:
                        with app.app_context(), app.test_request_context("/__notte/fonti-ufficiali"):
                            _attach_tenant_context(manager, studio)
                            summary = LegalIntelligenceDailyEngine(_daily_db_path(), fetcher=fonte_condivisa).run_daily_sync()
                        resoconti.append({"studio": studio.slug, **summary})
                else:
                    resoconti.append(LegalIntelligenceDailyEngine(_daily_db_path()).run_daily_sync())
                totali = {
                    "studi": len(resoconti),
                    "sources_checked": len(risposte) if studi else int(resoconti[0]["sources_checked"]),
                    "updates_detected": sum(int(r["updates_detected"]) for r in resoconti),
                    "errors_count": sum(int(r["errors_count"]) for r in resoconti),
                }
                logger.info("[scheduler] Controllo fonti ufficiali: %s", totali)
                return {"ok": True, "totals": totali, "studi": resoconti,
                        "status": "parziale" if totali["errors_count"] else ""}
            except Exception as e:
                logger.error("[scheduler] Controllo giornaliero fonti ufficiali fallito: %s", e)
                return {"ok": False, "error": str(e)}

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour=23, minute=15), id="legal_updates_batch")
    def _legal_updates_batch():
        # I sommari ufficiali e il notiziario hanno già i propri canali
        # dedicati alla Gazzetta; il lotto automatico non la scarica di nuovo.
        from pct.legal_update_source_parsers import GAZZETTA_SOURCE_CODE

        source_ids = [code for code in LEGAL_UPDATE_PROGRESSIVE_STEP1_SOURCE_CODES if code != GAZZETTA_SOURCE_CODE]
        return _run_legal_updates(source_ids, "fase9_fonti_verdi")

    @scheduler.scheduled_job("interval", minutes=60, id="giurisprudenza_alimentazione_continua", max_instances=1, coalesce=True)
    def _giurisprudenza_alimentazione_continua():
        from pct.giurisprudenza_alimentazione import attiva, esegui_giro
        from pct.giurisprudenza_corpus import derive_corpus_db_path
        with app.app_context():
            if not attiva(app.config):
                return {"ok": True, "status": "spenta"}
            archivi = [derive_corpus_db_path(str(app.config.get("GIURISPRUDENZA_DB") or "./intelligence/giurisprudenza.json"))]
            try:
                from pct.tenant import GestioneTenant, StatoTenant
                tm = GestioneTenant(registry_path=app.config["TENANTS_REGISTRY"])
                for studio in tm.lista():
                    if studio.stato != StatoTenant.SOSPESO:
                        archivi.append(derive_corpus_db_path(tm.percorsi_dati(studio.slug, reconcile_aliases=False)["GIURISPRUDENZA_DB"]))
            except Exception as e:  # senza registro degli studi resta l'archivio globale
                logger.warning("[scheduler] Alimentazione giurisprudenza: studi non letti: %s", e)
            result = esegui_giro(app.config, archivi_studi=list(dict.fromkeys(archivi)))
            logger.info("[scheduler] Alimentazione giurisprudenza: %s", result.get("status"))
            return result

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour=23, minute=35), id="cassazione_sentenzeweb_nightly", max_instances=1, coalesce=True)
    def _cassazione_sentenzeweb_nightly():
        from pct.sentenzeweb_nightly import run_nightly
        with app.app_context():
            result = run_nightly(app.config)
            logger.info("[scheduler] SentenzeWeb: %s", result.get("status"))
            return result

    # Le fonti degli organismi si ricontrollano quando qualcuno apre la
    # mediazione: la coda ha una scadenza per organismo, e girare ogni dieci
    # minuti significava rileggere quasi cinquecento righe per scoprire che
    # non era scaduto niente. A orario resta la sola rete di sicurezza.
    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour=4, minute=40), id="mediazione_sources_refresh", max_instances=1, coalesce=True)
    def _mediazione_sources_refresh():
        from web.services.mediazione_source_runtime import refresh_mediazione_sources
        with app.app_context():
            return refresh_mediazione_sources(app.config)

    # ---- Censimento notturno dello spazio su disco (00:40) ----
    # Misurare backup, cartelle escluse, snapshot, normativa globale, log e
    # cache dei servizi su un disco da centinaia di gigabyte sono minuti: la
    # console non poteva farlo dentro una richiesta chiusa a 120 secondi, e
    # infatti il bottone non tornava. Qui il tempo c'e'. Il risultato viene
    # scritto e il pannello lo legge gia' pronto. Non cancella niente.
    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", hour=0, minute=40),
        id="censimento_spazio_notturno",
        max_instances=1,
        coalesce=True,
    )
    def _censimento_spazio_notturno():
        from web.services.censimento_spazio import esegui_censimento
        with app.app_context():
            try:
                voce = esegui_censimento(dict(app.config))
                risultato = voce.get("risultato") or {}
                logger.info(
                    "[scheduler] Censimento spazio: recuperabile %s",
                    risultato.get("bytes_reclaimable_label"),
                )
                errore_scrittura = voce.get("errore_scrittura")
                errori = len(risultato.get("errors") or [])
                messaggio = f"Censimento salvato con {errori} controlli incompleti." if errori else "Censimento salvato per il pannello Manutenzione."
                return {
                    **voce,
                    "ok": not errore_scrittura,
                    "status": "parziale" if errori else "",
                    "message": messaggio if not errore_scrittura else "",
                    "error": f"Censimento non salvato per il pannello Manutenzione. {errore_scrittura}" if errore_scrittura else "",
                    "totals": {"controlli_incompleti": errori, "salvato": not errore_scrittura},
                }
            except Exception as e:
                logger.error("[scheduler] Censimento spazio fallito: %s", e)
                return {"ok": False, "error": str(e)}

    # ---- Rispezzatura notturna dei chunk RAG (01:00-04:45, ogni quarto d'ora) ----
    # I chunk lasciati dallo splitter vecchio sono migliaia e rifarli costa ore:
    # nessuna richiesta HTTP le regge, e il bottone del pannello si ferma a 75
    # secondi per non farsi troncare. Qui invece si lavora per davvero, di notte,
    # dodici minuti per giro; il giro dopo riprende da dove si era fermato.
    # Quando non resta niente da rifare la passata torna subito e non costa nulla.
    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", hour="1-4", minute="*/15"),
        id="rag_rispezzatura_notturna",
        max_instances=1,
        coalesce=True,
    )
    def _rag_rispezzatura_notturna():
        from web.services.chunk_rag_runtime import rispezzatura_notturna
        with app.app_context():
            try:
                esito = rispezzatura_notturna(app)
                logger.info(
                    "[scheduler] Rispezzatura chunk RAG: %s rifatti, %s all'OCR, %s restanti",
                    esito.get("documenti_rifatti"),
                    esito.get("documenti_verso_ocr"),
                    esito.get("documenti_restanti"),
                )
                return esito
            except Exception as e:
                logger.error("[scheduler] Rispezzatura chunk RAG fallita: %s", e)
                return {"ok": False, "error": str(e)}

    # ---- Profili procedurali dei fascicoli (corsia lunga, 02:55, a lotti per studio) ----
    # I fascicoli rimasti senza profilo si ripassano con il resolver corrente: con dati certi
    # concordi il rito si imposta da solo (fonte nell'audit), gli altri restano da confermare.
    # Un profilo già salvato non si tocca: il giro è idempotente e a regime non fa nulla.
    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", hour=2, minute=55),
        id="profili_procedurali_riconvalida",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=1800,
    )
    def _profili_procedurali_riconvalida():
        with app.app_context():
            try:
                from web.services.profilo_procedurale_runtime import riconvalida_profili_notturna

                esito = riconvalida_profili_notturna(app)
                totali = esito.get("totals") or {}
                logger.info(
                    "[scheduler] Profili procedurali: %d impostati, %d da confermare, %d restano, %d errori",
                    int(totali.get("impostati") or 0), int(totali.get("da_confermare") or 0),
                    int(totali.get("restano") or 0), int(totali.get("errori") or 0),
                )
                return esito
            except Exception as e:
                logger.error("[scheduler] Riconvalida profili procedurali fallita: %s", e)
                return {"ok": False, "job": "profili_procedurali_riconvalida", "error": str(e)}

    # ---- Riconvalida delle schede di istituto (lex/conoscenza), dopo gli archivi ufficiali ----
    # Confronta la versione di ogni fonte delle schede con quella letta oggi e rigenera solo le schede con una fonte
    # cambiata o non più leggibile; poi il controllo della wiki. Tutto nel registro della conoscenza, nella cartella
    # dei dati (il codice installato non si scrive).
    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", hour=4, minute=50),
        id="conoscenza_schede_riconvalida",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    def _conoscenza_schede_riconvalida():
        with app.app_context():
            try:
                from lex.conoscenza.notturno import riconvalida_notturna

                esito = riconvalida_notturna()
                logger.info("[scheduler] Schede di istituto: %d rigenerate su %d, lint %s",
                            len(esito.get("rigenerate") or []), int(esito.get("schede") or 0), esito.get("lint"))
                return esito
            except Exception as e:
                logger.error("[scheduler] Riconvalida delle schede di istituto fallita: %s", e)
                return {"ok": False, "job": "conoscenza_schede_riconvalida", "error": str(e)}

    # ---- Guardiano della catena dei fascicoli (pct/catena) ----
    # Di giorno il guardiano gira dopo ogni Lettura ricalcolata; di notte ripassa tutti i fascicoli non archiviati.
    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", hour=3, minute=25),
        id="guardiano_catena_notturno",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    def _guardiano_catena_notturno():
        with app.app_context():
            try:
                from web.services.catena_guardiano_runtime import giro

                return {"ok": True, "job": "guardiano_catena_notturno", "totals": giro(app, origine="notte")}
            except Exception as e:
                logger.error("[scheduler] Guardiano della catena fallito: %s", e)
                return {"ok": False, "job": "guardiano_catena_notturno", "error": str(e)}

    # Collaudo della catena (modello della causa → Lettura → guardiano) con il codice installato, prima del giro.
    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", hour=3, minute=20),
        id="collaudo_catena",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    def _collaudo_catena():
        with app.app_context():
            try:
                from pct.catena.collaudo import esegui_collaudo

                esito = esegui_collaudo()
                if not esito["superato"]:
                    logger.error("[scheduler] Collaudo della catena NON superato: %s",
                                 [c for c in esito["casi"] if not c["superato"]])
                return {"ok": bool(esito["superato"]), "job": "collaudo_catena", **{k: v for k, v in esito.items() if k != "casi"},
                        "casi_non_superati": [c for c in esito["casi"] if not c["superato"]]}
            except Exception as e:
                logger.error("[scheduler] Collaudo della catena fallito: %s", e)
                return {"ok": False, "job": "collaudo_catena", "error": str(e)}

    # ---- Adeguamento della soglia del patrocinio (art. 77 D.P.R. 115/2002) ----
    # Il decreto e' biennale, ma la data di pubblicazione non e' prevedibile:
    # si guarda la Gazzetta ogni due mesi. Non si riscrive la soglia — si
    # prepara la riga e la conferma un avvocato, sull'atto.
    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", month="1,3,5,7,9,11", day=1, hour=5, minute=10),
        id="patrocinio_adeguamento_bimestrale",
    )
    def _patrocinio_adeguamento():
        with app.app_context():
            try:
                from web.services.patrocinio_adeguamento_runtime import (
                    controlla_adeguamento_patrocinio,
                )

                esito = controlla_adeguamento_patrocinio(app.config)
                logger.info("[scheduler] Soglia patrocinio: %s", esito.get("messaggio"))
                return {**esito, "ok": not esito.get("errore"), "message": esito.get("messaggio")}
            except Exception as e:
                logger.error("[scheduler] Controllo soglia patrocinio fallito: %s", e)
                return {"ok": False, "error": str(e)}

    # ---- Sync tabelle normative giornaliero (ogni giorno alle 04:30) ----
    # Sincronizza tutte le tabelle (tassi, indici ISTAT, Cassa Forense, soglie appalti, ecc.)
    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour=4, minute=30), id="sync_tabelle_normative_daily")
    def _sync_tabelle_normative():
        with app.app_context():
            report = {}
            problemi = []
            try:
                from pct.legal_intelligence import GestioneLegalIntelligence

                gestore = GestioneLegalIntelligence(
                    db_path=app.config.get("LEGAL_INTELLIGENCE_DB", "./intelligence/legal_intelligence.json"),
                    normative_db_path=app.config.get("NORMATIVE_TABLES_DB", "./intelligence/tabelle_normative.json"),
                )
                report = gestore.sync_normative_tables()
                updated = report.get("updated", 0)
                review = report.get("review_required", 0)
                errors = report.get("errors", 0)
                logger.info(
                    "[scheduler] Sync tabelle normative: %d aggiornate, %d da verificare, %d errori",
                    updated,
                    review,
                    errors,
                )
                if review:
                    logger.warning(
                        "[scheduler] %d tabelle normative richiedono verifica manuale "
                        "(la fonte e cambiata - accedere a /legal-intelligence per dettagli)",
                        review,
                    )
            except Exception as e:
                logger.error("[scheduler] Sync tabelle normative fallito: %s", e)
                problemi.append(str(e))
            # Indici FOI dal servizio ufficiale ISTAT: solo se manca un mese già pubblicato.
            try:
                from pct.istat_aggiornamento import aggiorna_foi, scarica_https, serve_aggiornare
                from pct.normative_tables import GestioneTabelleNormative
                from pct.ora_italiana import oggi_roma

                norme = GestioneTabelleNormative(app.config.get("NORMATIVE_TABLES_DB", "./intelligence/tabelle_normative.json"))
                if serve_aggiornare(norme.rows("istat_foi"), oggi_roma()):
                    esito_istat = aggiorna_foi(norme, scarica_https, oggi=oggi_roma())
                    logger.info("[scheduler] Indici FOI ISTAT: %s", esito_istat)
                    report["foi_istat"] = esito_istat.get("esito")
                    if esito_istat.get("esito") not in {"aggiornata", "gia_aggiornata"}:
                        problemi.append(f"FOI ISTAT: {report['foi_istat']}")
            except Exception as e:
                logger.error("[scheduler] Aggiornamento indici FOI ISTAT fallito: %s", e)
                problemi.append(str(e))
            fonti_non_raggiungibili = sum(
                tabella.get("sync_status") == "fonte_non_raggiungibile"
                for tabella in report.get("tables", ())
            )
            in_verifica = _as_int(report.get("review_required"))
            totale = _as_int(report.get("processed_tables"))
            parziale = bool(report.get("errors") or fonti_non_raggiungibili or in_verifica)
            dettagli = [
                f"Tabelle controllate: {totale}; fonti non raggiungibili per {fonti_non_raggiungibili} tabelle; "
                f"tabelle da verificare: {in_verifica}."
            ]
            return {
                **report, "ok": not problemi, "status": "parziale" if parziale else "",
                "message": " ".join(dettagli + problemi),
                "totals": {"tabelle_controllate": totale, "tabelle_fonti_non_raggiungibili": fonti_non_raggiungibili,
                           "tabelle_da_verificare": in_verifica},
            }

    def _calendar_sync_targets():
        if app.config.get("MULTI_TENANT"):
            try:
                from pct.tenant import GestioneTenant, StatoTenant

                tm = GestioneTenant(registry_path=app.config["TENANTS_REGISTRY"])
                found = False
                for studio in tm.lista():
                    if studio.stato == StatoTenant.SOSPESO:
                        continue
                    paths = tm.percorsi_dati(studio.slug, reconcile_aliases=False)
                    found = True
                    yield studio.slug, paths["AGENDA_DB"], paths["CALENDAR_SYNC_DB"]
                if found:
                    return
            except Exception as e:
                logger.warning("[scheduler] Calendar sync multi-tenant non disponibile: %s", e)
        yield "default", app.config["AGENDA_DB"], app.config.get("CALENDAR_SYNC_DB", "./agenda/calendar_sync.json")

    def _calendar_engine_targets():
        if app.config.get("MULTI_TENANT"):
            try:
                from pct.tenant import GestioneTenant, StatoTenant

                tm = GestioneTenant(registry_path=app.config["TENANTS_REGISTRY"])
                found = False
                for studio in tm.lista():
                    if studio.stato == StatoTenant.SOSPESO:
                        continue
                    paths = tm.percorsi_dati(studio.slug, reconcile_aliases=False)
                    found = True
                    yield {
                        "label": studio.slug,
                        "tenant_id": studio.slug,
                        "agenda_db": paths["AGENDA_DB"],
                        "scadenziario_db": paths["SCADENZIARIO_DB"],
                        "calendar_sync_db": paths["CALENDAR_SYNC_DB"],
                    }
                if found:
                    return
            except Exception as e:
                logger.warning("[scheduler] Calendar engine multi-tenant non disponibile: %s", e)
        yield {
            "label": "default",
            "tenant_id": "default",
            "agenda_db": app.config["AGENDA_DB"],
            "scadenziario_db": app.config["SCADENZIARIO_DB"],
            "calendar_sync_db": app.config.get("CALENDAR_SYNC_DB", "./agenda/calendar_sync.json"),
        }

    def _registro_letture_per_target(target: dict):
        """Registro delle letture dello studio del target (stesso identificativo dell'indice documentale)."""
        def _risolvi():
            try:
                from pct.registro_letture import RegistroLetture

                fascicoli_db = Path(str(target.get("fascicoli_db") or "")).resolve()
                percorso = fascicoli_db.parent.parent / "intelligence" / "registro_letture.db"
                etichetta = str(target.get("label") or "")
                tenant = etichetta if etichetta and etichetta != "default" else "single-studio"
                return RegistroLetture(percorso), tenant
            except Exception:
                return None
        return _risolvi

    def _workspace_intelligence_targets():
        if app.config.get("MULTI_TENANT"):
            try:
                from pct.tenant import GestioneTenant, StatoTenant

                tm = GestioneTenant(registry_path=app.config["TENANTS_REGISTRY"])
                found = False
                for studio in tm.lista():
                    if studio.stato == StatoTenant.SOSPESO:
                        continue
                    paths = tm.percorsi_dati(studio.slug, reconcile_aliases=False)
                    found = True
                    yield {
                        "label": studio.slug,
                        "database": studio.database,
                        "paths": paths,
                        "agenda_db": paths["AGENDA_DB"],
                        "calendar_sync_db": paths["CALENDAR_SYNC_DB"],
                        "fascicoli_db": paths["FASCICOLI_DB"],
                        "fascicoli_docs": paths["FASCICOLI_DOCS"],
                        "fascicoli_arch": paths["FASCICOLI_ARCH"],
                        "scadenziario_db": paths["SCADENZIARIO_DB"],
                        "giurisprudenza_db": paths["GIURISPRUDENZA_DB"],
                        "studio_config_db": paths.get("CONFIG_STUDIO_DB", ""),
                        "snapshot_db": paths.get(
                            "WORKSPACE_INTELLIGENCE_DB",
                            str(Path(paths["GIURISPRUDENZA_DB"]).with_name("workspace_intelligence.json")),
                        ),
                        "local_ai_db": paths.get(
                            "LOCAL_AI_DB",
                            str(Path(paths["GIURISPRUDENZA_DB"]).with_name("local_ai.db")),
                        ),
                        "local_ai_models_dir": paths.get(
                            "LOCAL_AI_MODELS_DIR",
                            str(Path(paths["GIURISPRUDENZA_DB"]).with_name("models")),
                        ),
                    }
                if found:
                    return
            except Exception as e:
                logger.warning("[scheduler] Workspace intelligence multi-tenant non disponibile: %s", e)
        yield {
            "label": "default",
            "agenda_db": app.config["AGENDA_DB"],
            "calendar_sync_db": app.config.get("CALENDAR_SYNC_DB", "./agenda/calendar_sync.json"),
            "fascicoli_db": app.config["FASCICOLI_DB"],
            "fascicoli_docs": app.config["FASCICOLI_DOCS"],
            "fascicoli_arch": app.config["FASCICOLI_ARCH"],
            "scadenziario_db": app.config["SCADENZIARIO_DB"],
            "giurisprudenza_db": app.config.get("GIURISPRUDENZA_DB", "./intelligence/giurisprudenza.json"),
            "studio_config_db": app.config.get("STUDIO_CONFIG") or app.config.get("CONFIG_STUDIO_DB", ""),
            "snapshot_db": app.config.get("WORKSPACE_INTELLIGENCE_DB", "./intelligence/workspace_intelligence.json"),
            "local_ai_db": app.config.get("LOCAL_AI_DB", "./intelligence/local_ai.db"),
            "local_ai_models_dir": app.config.get("LOCAL_AI_MODELS_DIR", "./intelligence/models"),
        }

    def _mailbox_sync_plan(*, posta: bool = False) -> tuple[list[tuple[str, dict]], str]:
        """Target dei presidi e motivo dell'eventuale assenza.

        I presidi PEC, relata, fascicoli, agenda e notifiche lavorano tutti su
        questa lista. Finche' era una sola generator muta, ogni suo fallimento
        (registro studi illeggibile, nessuno studio attivo) faceva girare i job
        a vuoto con esito «ok»: il guasto restava invisibile in console
        Pianificazioni. Qui il motivo viene restituito al chiamante, che lo
        trasforma in un esito fallito e quindi in una riga rossa tracciabile.
        """

        try:
            targets = list(_mailbox_sync_targets(posta=posta))
        except Exception as exc:  # pragma: no cover - difesa, la generator gia' cattura
            return [], f"target dei presidi non calcolabili: {exc}"
        if targets:
            return targets, ""
        if posta and _studi_esclusi_dalla_posta():
            return [], ESCLUSI_SOLO_PROVA
        if app.config.get("MULTI_TENANT"):
            return [], (
                "nessuno studio attivo o registro studi non leggibile: i presidi non hanno "
                "alcun archivio su cui lavorare"
            )
        return [], "nessun percorso dati disponibile per i presidi"

    def _studi_esclusi_dalla_posta() -> list[str]:
        """Studi di prova (``pct.tenant.escluso_dalla_posta_automatica``) che i giri della posta non toccano."""
        if not app.config.get("MULTI_TENANT"):
            return []
        try:
            from pct.tenant import GestioneTenant, StatoTenant, escluso_dalla_posta_automatica

            tm = GestioneTenant(registry_path=app.config["TENANTS_REGISTRY"])
            return [str(studio.slug) for studio in tm.lista()
                    if studio.stato != StatoTenant.SOSPESO and escluso_dalla_posta_automatica(studio)]
        except Exception:
            return []

    def _nota_esclusi_posta(risultato: dict) -> dict:
        esclusi = _studi_esclusi_dalla_posta()
        if esclusi and isinstance(risultato, dict):
            from pct.tenant import MOTIVO_ESCLUSO_POSTA

            nota = f"{', '.join(esclusi)}: {MOTIVO_ESCLUSO_POSTA}."
            risultato["studi_esclusi_posta"] = esclusi
            risultato["message"] = " ".join(x for x in (str(risultato.get("message") or "").strip(), nota) if x)
        return risultato

    def _presidio_senza_target(job_id: str, reason: str) -> dict:
        if reason == ESCLUSI_SOLO_PROVA:
            return {"ok": True, "job": job_id, "skipped": True, "reason": "solo_studi_di_prova",
                    "message": "Solo studi di prova: esclusi dalla posta automatica.", "targets": 0}
        logger.error("[scheduler] %s non eseguito: %s", job_id, reason)
        return {
            "ok": False,
            "job": job_id,
            "error": reason,
            "targets": 0,
            "source_of_truth": "registro studi e percorsi dati del worker scheduler",
        }

    def _backend_scheduler(paths: dict):
        from web.services.notifications_runtime import _core_backend_for_paths, _database_mode_value

        database = paths.get("_TENANT_DATABASE_CONFIG")
        backend = _core_backend_for_paths(paths, database)
        if backend is None and _database_mode_value(database) in {"SQLITE", "POSTGRESQL"}:
            raise RuntimeError("Archivio SQL dello studio non disponibile.")
        return backend

    def _mirror_scheduler(paths: dict, key: str, default: str) -> str:
        from web.services.notifications_runtime import _tenant_json_mirror_path

        return _tenant_json_mirror_path(paths, key, default)

    def _mailbox_sync_targets(*, ensure_baseline=None, posta: bool = False):
        if app.config.get("MULTI_TENANT"):
            try:
                from pct.tenant import GestioneTenant, StatoTenant, escluso_dalla_posta_automatica

                tm = GestioneTenant(registry_path=app.config["TENANTS_REGISTRY"])
                found = False
                for studio in tm.lista():
                    if studio.stato == StatoTenant.SOSPESO:
                        continue
                    if posta and escluso_dalla_posta_automatica(studio):
                        continue
                    path_options = {"reconcile_aliases": False}
                    if ensure_baseline is not None:
                        path_options["ensure_baseline"] = ensure_baseline
                    paths = dict(tm.percorsi_dati(studio.slug, **path_options))
                    paths["_TENANT_DATABASE_CONFIG"] = studio.database
                    paths["_TENANT_PRESIDIO_ID"] = str(
                        getattr(studio, "slug", "")
                        or getattr(studio, "storage_key", "")
                        or getattr(studio, "id", "")
                        or "tenant"
                    )
                    paths["_TENANT_NOTIFICATION_ID"] = str(
                        getattr(studio, "id", "") or studio.slug or "tenant"
                    )
                    found = True
                    yield str(studio.slug or "tenant"), paths
                if found:
                    return
                logger.info("[scheduler] Mailbox sync multi-tenant: nessuno studio attivo, sync globale non eseguita.")
                return
            except Exception as e:
                logger.warning("[scheduler] Mailbox sync multi-tenant non disponibile: %s", e)
                return
        yield "default", {
            "EMAIL_CASELLA_DB": app.config.get("EMAIL_CASELLA_DB", "./email/casella.json"),
            "EMAIL_ORDINARIA_DB": app.config.get("EMAIL_ORDINARIA_DB", "./email/ordinaria.json"),
            "STUDIO_CONFIG": app.config.get("STUDIO_CONFIG") or app.config.get("CONFIG_STUDIO_DB", "./config/studio.json"),
            "CONFIG_STUDIO_DB": app.config.get("CONFIG_STUDIO_DB", app.config.get("STUDIO_CONFIG", "./config/studio.json")),
            "FASCICOLI_DB": app.config.get("FASCICOLI_DB", "./fascicoli/fascicoli.json"),
            "FASCICOLI_DOCS": app.config.get("FASCICOLI_DOCS", "./fascicoli/documenti"),
            "FASCICOLI_ARCH": app.config.get("FASCICOLI_ARCH", "./fascicoli/archivio"),
            "AUTH_DB": app.config.get("AUTH_DB", "./auth/utenti.json"),
            "AUDIT_DB": app.config.get("AUDIT_DB", "./audit/audit.json"),
            "NOTIFICHE_LOG": app.config.get("NOTIFICHE_LOG", "./notifiche/log.json"),
            "MESSAGGI_DB": app.config.get("MESSAGGI_DB", "./messaggi/messaggi.json"),
            "AGENDA_DB": app.config.get("AGENDA_DB", "./agenda/appuntamenti.json"),
            "SCADENZIARIO_DB": app.config.get("SCADENZIARIO_DB", "./scadenziario/scadenze.json"),
            "FATTURAZIONE_DB": app.config.get("FATTURAZIONE_DB", "./fatturazione/parcelle.json"),
            "NOTIFICATIONS_DB": app.config.get("NOTIFICATIONS_DB", "./notifications/notifications.db"),
            "STUDIO_DB": app.config.get("STUDIO_DB", "./studio.db"),
            "_TENANT_DATABASE_CONFIG": app.config.get("TENANT_DATABASE_CONFIG"),
            "_TENANT_PRESIDIO_ID": "default",
            "_TENANT_NOTIFICATION_ID": "default",
        }

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", minute=12), id="calendar_sync_hourly")
    def _calendar_sync_hourly():
        with app.app_context():
            try:
                from pct.agenda import Agenda
                from pct.calendar_sync import GestioneCalendarSync

                processed_targets = 0
                synced_profiles = 0
                failed_profiles = 0
                for label, agenda_db, sync_db in _calendar_sync_targets():
                    gestore = GestioneCalendarSync(db_path=sync_db)
                    if not gestore.list_profiles():
                        continue
                    report = gestore.sync_enabled_profiles(agenda=Agenda(db_path=agenda_db))
                    processed_targets += 1
                    synced_profiles += report.get("successful", 0)
                    failed_profiles += report.get("failed", 0)
                    logger.info(
                        "[scheduler] Calendar sync %s: %d ok / %d fallite",
                        label,
                        report.get("successful", 0),
                        report.get("failed", 0),
                    )
                if processed_targets:
                    logger.info(
                        "[scheduler] Calendar sync completato: %d profili ok / %d falliti",
                        synced_profiles,
                        failed_profiles,
                    )
            except Exception as e:
                logger.error("[scheduler] Calendar sync fallito: %s", e)
                return {"ok": False, "error": str(e)[:300]}

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", minute="*/10"), id="calendar_sync_engine_polling")
    def _calendar_sync_engine_polling():
        with app.app_context():
            try:
                from pct.calendar_sync_engine import CalendarSyncEngine

                processed_targets = 0
                processed_accounts = 0
                for target in _calendar_engine_targets():
                    engine = CalendarSyncEngine.from_paths(
                        agenda_db=target["agenda_db"],
                        scadenziario_db=target["scadenziario_db"],
                        sync_db=target["calendar_sync_db"],
                        tenant_id=target["tenant_id"],
                    )
                    accounts = engine.repository.list_accounts(target["tenant_id"])
                    if not accounts:
                        continue
                    processed_targets += 1
                    for account in accounts:
                        provider = str(account.get("provider") or "")
                        if provider in {"webcal", "ics"}:
                            continue
                        try:
                            report = engine.sync_account(str(account.get("id") or ""))
                            processed_accounts += 1
                            logger.info(
                                "[scheduler] Calendar engine %s/%s: pull=%d push=%d conflitti=%d",
                                target["label"],
                                provider,
                                report.get("pulled", 0),
                                report.get("pushed", 0),
                                report.get("conflicts", 0),
                            )
                        except Exception as account_error:
                            logger.warning(
                                "[scheduler] Calendar engine %s/%s non completato: %s",
                                target["label"],
                                provider,
                                account_error,
                            )
                if processed_targets:
                    logger.info("[scheduler] Calendar engine completato per %d account", processed_accounts)
            except Exception as e:
                logger.error("[scheduler] Calendar engine fallito: %s", e)
                return {"ok": False, "error": str(e)[:300]}

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", minute=42), id="calendar_sync_engine_webcal")
    def _calendar_sync_engine_webcal():
        with app.app_context():
            try:
                from pct.calendar_sync_engine import CalendarSyncEngine

                processed_accounts = 0
                for target in _calendar_engine_targets():
                    engine = CalendarSyncEngine.from_paths(
                        agenda_db=target["agenda_db"],
                        scadenziario_db=target["scadenziario_db"],
                        sync_db=target["calendar_sync_db"],
                        tenant_id=target["tenant_id"],
                    )
                    for account in engine.repository.list_accounts(target["tenant_id"]):
                        if str(account.get("provider") or "") not in {"webcal", "ics"}:
                            continue
                        try:
                            engine.sync_account(str(account.get("id") or ""))
                            processed_accounts += 1
                        except Exception as account_error:
                            logger.warning("[scheduler] Calendar WebCal %s non completato: %s", target["label"], account_error)
                if processed_accounts:
                    logger.info("[scheduler] Calendar WebCal engine completato per %d account", processed_accounts)
            except Exception as e:
                logger.error("[scheduler] Calendar WebCal engine fallito: %s", e)
                return {"ok": False, "error": str(e)[:300]}

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", minute="*/5"), id="calendar_sync_engine_retry")
    def _calendar_sync_engine_retry():
        with app.app_context():
            try:
                from pct.calendar_sync_engine import CalendarSyncEngine

                processed = 0
                targets = 0
                target_reports: list[dict[str, object]] = []
                for target in _calendar_engine_targets():
                    engine = CalendarSyncEngine.from_paths(
                        agenda_db=target["agenda_db"],
                        scadenziario_db=target["scadenziario_db"],
                        sync_db=target["calendar_sync_db"],
                        tenant_id=target["tenant_id"],
                    )
                    report = engine.sync_due_jobs()
                    processed += _as_int(report.get("processed"))
                    targets += 1
                    target_reports.append(
                        {
                            "tenant": str(target.get("label") or target.get("tenant_id") or ""),
                            "processed": _as_int(report.get("processed")),
                            "failed": _as_int(report.get("failed")),
                            "report": report,
                        }
                    )
                if processed:
                    logger.info("[scheduler] Calendar retry completato: %d job", processed)
                failed = sum(_as_int(item.get("failed")) for item in target_reports)
                return {
                    "ok": failed == 0,
                    "job": "calendar_sync_engine_retry",
                    "scan_mode": "pending_jobs_only",
                    "source_of_truth": "calendar_sync_engine repository",
                    "targets": targets,
                    "totals": {"targets": targets, "processed": processed, "failed": failed, "errors": failed},
                    "tenants": target_reports,
                }
            except Exception as e:
                logger.error("[scheduler] Calendar retry fallito: %s", e)
                return {"ok": False, "job": "calendar_sync_engine_retry", "error": str(e)}

    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", minute="*/15"),
        id="mailbox_sync_runtime",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=600,
    )
    def _mailbox_sync_runtime():
        with app.app_context():
            try:
                from web.services.mailbox_sync_runtime import sync_mailboxes_for_paths

                automatic_limit = min(
                    _parse_positive_int(
                        app.config.get("IUSENTRA_MAILBOX_SYNC_AUTOMATIC_LIMIT")
                        or os.getenv("IUSENTRA_MAILBOX_SYNC_AUTOMATIC_LIMIT"),
                        25,
                    ),
                    100,
                )
                targets, no_target_reason = _mailbox_sync_plan(posta=True)
                if not targets:
                    return _presidio_senza_target("mailbox_sync_runtime", no_target_reason)
                processed_targets = 0
                tenant_reports: list[dict[str, object]] = []
                connessioni_incomplete: list[str] = []
                totals = {
                    "targets": 0,
                    "channels": 0,
                    "skipped": 0,
                    "nuove": 0,
                    "pst_trovate": 0,
                    "allegati_salvati": 0,
                    "warnings": 0,
                    "errors": 0,
                    "in_sfondo": 0,
                }
                for label, paths in targets:
                    report = sync_mailboxes_for_paths(
                        paths,
                        tenant_label=label,
                        cooldown_seconds=180.0,
                        limite=automatic_limit,
                        incremental_only=True,
                    )
                    processed_targets += 1
                    totals["targets"] += 1
                    pec = report.get("pec") or {}
                    ordinary = report.get("ordinary") or {}
                    tenant_item: dict[str, object] = {"tenant": label, "channels": {}}
                    for channel_name, channel_report in (("pec", pec), ("ordinary", ordinary)):
                        channel_payload = _esito_canale_posta(channel_report)
                        warning, in_sfondo = channel_payload["warning"], channel_payload["in_sfondo"]
                        tenant_item["channels"][channel_name] = channel_payload
                        totals["channels"] += 1
                        totals["nuove"] += int(channel_payload["nuove"])
                        totals["pst_trovate"] += int(channel_payload["pst_trovate"])
                        totals["allegati_salvati"] += int(channel_payload["allegati_salvati"])
                        if channel_payload["skipped"]:
                            totals["skipped"] += 1
                        if warning:
                            totals["warnings"] += 1
                            canale = "PEC" if channel_name == "pec" else "posta ordinaria"
                            connessioni_incomplete.append(f"{label} ({canale})")
                        if in_sfondo:
                            totals["in_sfondo"] += 1
                        if channel_payload["errore_del_giro"]:
                            totals["errors"] += 1
                    tenant_reports.append(tenant_item)
                    logger.info(
                        "[scheduler] Mailbox sync %s: pec=%s/%s ordinary=%s/%s",
                        label,
                        "skipped" if pec.get("skipped") else "run",
                        _esito_canale_nel_log(pec),
                        "skipped" if ordinary.get("skipped") else "run",
                        _esito_canale_nel_log(ordinary),
                    )
                if processed_targets:
                    logger.info("[scheduler] Mailbox sync completata per %d target", processed_targets)
                return _nota_esclusi_posta({
                    "ok": totals["errors"] == 0,
                    "job": "mailbox_sync_runtime",
                    "status": "parziale" if connessioni_incomplete else "ok",
                    "message": (
                        "Verificare la sincronizzazione delle caselle con avvisi: " + ", ".join(connessioni_incomplete) + "."
                        if connessioni_incomplete else ""
                    ),
                    "scan_mode": "incremental_runtime_guard",
                    "source_of_truth": "mailbox UID/Message-ID tenant-aware",
                    "automatic_limit": automatic_limit,
                    "incremental_only": True,
                    "targets": processed_targets,
                    "totals": totals,
                    "tenants": tenant_reports,
                })
            except Exception as e:
                logger.error("[scheduler] Mailbox sync fallita: %s", e)
                return {"ok": False, "job": "mailbox_sync_runtime", "error": str(e)}

    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", minute="*/5"),
        id="pec_audit_pipeline_workers",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=240,
    )
    def _pec_audit_pipeline_workers():
        with app.app_context():
            try:
                from web.services.pec_pipeline_runtime import (
                    acquire_local_pec_for_paths,
                    run_workers_for_paths,
                )

                try:
                    auto_batch = int(os.environ.get("IUSENTRA_PEC_AUTO_ACQUIRE_BATCH", "5") or 5)
                except (TypeError, ValueError):
                    auto_batch = 5
                try:
                    worker_jobs = int(os.environ.get("IUSENTRA_PEC_WORKER_JOBS_PER_TICK", "20") or 20)
                except (TypeError, ValueError):
                    worker_jobs = 20
                try:
                    document_presidio_limit = int(os.environ.get("IUSENTRA_PEC_DOCUMENT_PRESIDIO_LIMIT", "10") or 10)
                except (TypeError, ValueError):
                    document_presidio_limit = 10
                targets, no_target_reason = _mailbox_sync_plan(posta=True)
                if not targets:
                    return _presidio_senza_target("pec_audit_pipeline_workers", no_target_reason)
                processed_targets = 0
                processed_jobs = 0
                tenant_reports: list[dict[str, object]] = []
                totals = {
                    "targets": 0,
                    "archive_seen": 0,
                    "scanned": 0,
                    "relevant": 0,
                    "ingested": 0,
                    "duplicates": 0,
                    "skipped_presided": 0,
                    "missing_mime": 0,
                    "acquire_errors": 0,
                    "processed_jobs": 0,
                    "failed_jobs": 0,
                    "interrupted_jobs": 0,
                    "studio_errors": 0,
                    "document_errors": 0,
                    "notification_errors": 0,
                    "notification_presidio_errors": 0,
                    "errors": 0,
                }
                scan_modes: set[str] = set()
                acquisizioni_non_avviate: list[str] = []
                for label, paths in targets:
                    try:
                        # Prima l'acquisizione automatica delle PEC archiviate non ancora
                        # presidiate (a budget, 0 = disattivata), poi i worker che lavorano
                        # classificazione, scadenze automatiche e collegamento fascicoli.
                        # Budget prudenti: l'OCR degli allegati gira in questo processo e
                        # un arretrato grande deve scalare in più giri senza saturare RAM.
                        acquired: dict[str, object] = {
                            "scan_mode": "disabled",
                            "skipped": True,
                            "reason": "acquisizione automatica disattivata",
                        }
                        if auto_batch > 0:
                            logger.info("[scheduler] Presidio PEC %s: acquisizione batch=%d", label, auto_batch)
                            acquired = acquire_local_pec_for_paths(paths, tenant_label=label, batch_size=auto_batch)
                            scan_mode = str(acquired.get("scan_mode") or "unknown")
                            scan_modes.add(scan_mode)
                            if scan_mode in {"not_started", "unknown"}:
                                motivo = str(acquired.get("reason") or "motivo non disponibile")
                                acquisizioni_non_avviate.append(f"{label} ({motivo})")
                            totals["archive_seen"] += _as_int(acquired.get("archive_seen"))
                            totals["scanned"] += _as_int(acquired.get("scanned"))
                            totals["relevant"] += _as_int(acquired.get("relevant"))
                            totals["ingested"] += _as_int(acquired.get("ingested"))
                            totals["duplicates"] += _as_int(acquired.get("duplicates"))
                            totals["skipped_presided"] += _as_int(acquired.get("skipped_presided"))
                            totals["missing_mime"] += _as_int(acquired.get("missing_mime"))
                            totals["acquire_errors"] += _as_int(acquired.get("errors"))
                            if acquired.get("ingested") or acquired.get("missing_mime") or acquired.get("errors"):
                                logger.info(
                                    "[scheduler] Presidio PEC %s: %d acquisite, %d duplicate, %d senza MIME, %d errori",
                                    label,
                                    acquired.get("ingested", 0),
                                    acquired.get("duplicates", 0),
                                    acquired.get("missing_mime", 0),
                                    acquired.get("errors", 0),
                                )
                        logger.info(
                            "[scheduler] Presidio PEC %s: worker limit=%d, documenti Lex limit=%d",
                            label,
                            max(1, worker_jobs),
                            max(0, document_presidio_limit),
                        )
                        report = run_workers_for_paths(
                            paths,
                            tenant_label=label,
                            limit=max(1, worker_jobs),
                            document_presidio_limit=max(0, document_presidio_limit),
                        )
                        processed_targets += 1
                        processed_jobs += int(report.get("processed") or 0)
                        totals["targets"] += 1
                        totals["processed_jobs"] += _as_int(report.get("processed"))
                        totals["failed_jobs"] += _as_int(report.get("failed"))
                        stale_jobs = report.get("stale_jobs") or {}
                        totals["interrupted_jobs"] += _as_int(stale_jobs.get("recovered"))
                        document_presidio = report.get("document_presidio") if isinstance(report.get("document_presidio"), dict) else {}
                        document_errors = _as_int(document_presidio.get("errors"))
                        if isinstance(document_presidio.get("errors"), list):
                            document_errors = len(document_presidio.get("errors") or [])
                        document_retries = _as_int(document_presidio.get("retry_locked_documents"))
                        if isinstance(document_presidio.get("transient_errors"), list):
                            document_retries = max(document_retries, len(document_presidio.get("transient_errors") or []))
                        totals["document_errors"] += document_errors
                        notifications = report.get("auto_deadline_notifications") if isinstance(report.get("auto_deadline_notifications"), dict) else {}
                        processed_count = _as_int(report.get("processed"))
                        failed_count = _as_int(report.get("failed"))
                        checked_documents = _as_int(document_presidio.get("checked_documents"))
                        checked_fascicoli = _as_int(document_presidio.get("checked_fascicoli"))
                        notification_created = _as_int(notifications.get("created"))
                        notification_failed = _as_int(notifications.get("errors"))
                        totals["notification_errors"] += _as_int(notifications.get("errors"))
                        receipt_jobs = report.get("notification_presidio_jobs") or {}
                        totals["notification_presidio_errors"] += _as_int(receipt_jobs.get("failed"))
                        tenant_reports.append(
                            {
                                "tenant": label,
                                "acquired": acquired,
                                "workers": {
                                    "processed": processed_count,
                                    "failed": failed_count,
                                    "stale_jobs": stale_jobs,
                                    "document_presidio": document_presidio,
                                    "auto_deadline_notifications": notifications,
                                    "notification_presidio_jobs": receipt_jobs,
                                },
                            }
                        )
                        logger.info(
                            "[scheduler] Pipeline PEC %s: %d job completati, %d errori, documenti=%s/%s, rinviati=%d, errori documenti=%d, notifiche=%s/%s",
                            label,
                            processed_count,
                            failed_count,
                            checked_documents,
                            checked_fascicoli,
                            document_retries,
                            document_errors,
                            notification_created,
                            notification_failed,
                        )
                    except Exception as exc:  # una casella o uno studio guasto non ferma gli altri
                        logger.exception("[scheduler] Presidio PEC %s non riuscito: %s", label, exc)
                        totals["studio_errors"] += 1
                        tenant_reports.append({"tenant": label, "error": f"{type(exc).__name__}: {exc}"[:300]})
                if processed_targets:
                    logger.info("[scheduler] Pipeline PEC controllata per %d target; job=%d", processed_targets, processed_jobs)
                totals["errors"] = (
                    int(totals["acquire_errors"])
                    + int(totals["failed_jobs"])
                    + int(totals["document_errors"])
                    + int(totals["notification_errors"])
                    + int(totals["notification_presidio_errors"])
                    + int(totals["interrupted_jobs"])
                    + int(totals["studio_errors"])
                )
                ordered_modes = sorted(mode for mode in scan_modes if mode)
                return {
                    "ok": totals["errors"] == 0,
                    "status": "parziale" if acquisizioni_non_avviate else "ok",
                    "message": (
                        f"Pipeline PEC da verificare: {totals['errors']} errori o lavori interrotti, "
                        f"{totals['studio_errors']} studi con errore. Verificare il dettaglio per studio."
                        if totals["errors"] else (
                            "Verificare l’acquisizione PEC non avviata per " + ", ".join(acquisizioni_non_avviate) + "."
                            if acquisizioni_non_avviate else ""
                        )
                    ),
                    "job": "pec_audit_pipeline_workers",
                    "scan_mode": ordered_modes[0] if len(ordered_modes) == 1 else ("mixed:" + ",".join(ordered_modes) if ordered_modes else "workers_only"),
                    "source_of_truth": "pec_audit.sqlite + email tenant-aware",
                    "batch_size": max(0, auto_batch),
                    "worker_limit": max(1, worker_jobs),
                    "document_presidio_limit": max(0, document_presidio_limit),
                    "targets": processed_targets,
                    "processed_jobs": processed_jobs,
                    "totals": totals,
                    "tenants": tenant_reports,
                }
            except Exception as e:
                logger.exception("[scheduler] Pipeline PEC fallita: %s", e)
                return {"ok": False, "job": "pec_audit_pipeline_workers", "error": str(e)}

    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", minute="2-57/5"),
        id="agenda_scadenziario_notifications",
        max_instances=1,
        coalesce=True,
    )
    def _agenda_scadenziario_notifications():
        with app.app_context():
            try:
                from web.services.notifications_runtime import (
                    materialize_agenda_scadenziario_notifications_for_paths,
                )

                targets, no_target_reason = _mailbox_sync_plan()
                if not targets:
                    return _presidio_senza_target("agenda_scadenziario_notifications", no_target_reason)
                tenant_reports: list[dict[str, object]] = []
                errors = 0
                recipients = 0
                items = 0
                for label, paths in targets:
                    report = materialize_agenda_scadenziario_notifications_for_paths(
                        paths,
                        tenant_label=label,
                        tenant_id=str(paths.get("_TENANT_NOTIFICATION_ID") or label),
                        database=paths.get("_TENANT_DATABASE_CONFIG"),
                    )
                    tenant_reports.append(report)
                    errors += _as_int(report.get("errors"))
                    recipients += _as_int(report.get("recipients"))
                    items += _as_int(report.get("items"))
                return {
                    "ok": errors == 0,
                    "job": "agenda_scadenziario_notifications",
                    "source_of_truth": "agenda/scadenziario e notification repository tenant-aware",
                    "recipients": recipients,
                    "items": items,
                    "errors": errors,
                    "tenants": tenant_reports,
                }
            except Exception as exc:
                logger.error("[scheduler] Materializzazione notifiche Agenda/Scadenziario fallita: %s", exc)
                return {
                    "ok": False,
                    "job": "agenda_scadenziario_notifications",
                    "error": str(exc),
                }

    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", minute="4-59/15"),
        id="legal_notification_relata_presidio",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=60,
    )
    def _legal_notification_relata_presidio():
        with app.app_context():
            try:
                from web.services.notifications_runtime import (
                    materialize_notification_relata_presidio_for_paths,
                )

                targets, no_target_reason = _mailbox_sync_plan()
                if not targets:
                    return _presidio_senza_target("legal_notification_relata_presidio", no_target_reason)
                tenant_reports: list[dict[str, object]] = []
                errors = 0
                recipients = 0
                items = 0
                to_notify = 0
                scanned = 0
                for label, paths in targets:
                    report = materialize_notification_relata_presidio_for_paths(
                        paths,
                        tenant_label=label,
                        tenant_id=str(paths.get("_TENANT_NOTIFICATION_ID") or label),
                        presidio_tenant_id=str(paths.get("_TENANT_PRESIDIO_ID") or label),
                        database=paths.get("_TENANT_DATABASE_CONFIG"),
                        # Il giro schedulato si ferma da solo quando nessuna
                        # PEC di notifica e nessun fascicolo e' cambiato.
                        salta_se_invariato=True,
                    )
                    tenant_reports.append(report)
                    errors += _as_int(report.get("errors"))
                    recipients += _as_int(report.get("recipients"))
                    items += _as_int(report.get("items"))
                    to_notify += _as_int(report.get("to_notify"))
                    scanned += _as_int(report.get("scanned"))
                return {
                    "ok": errors == 0,
                    "job": "legal_notification_relata_presidio",
                    "source_of_truth": "studio.db fascicoli.documenti_json e notification repository tenant-aware",
                    "scanned": scanned,
                    "items": items,
                    "to_notify": to_notify,
                    "recipients": recipients,
                    "errors": errors,
                    "tenants": tenant_reports,
                }
            except Exception as exc:
                logger.error("[scheduler] Presidio relata/notifiche fascicoli fallito: %s", exc)
                return {
                    "ok": False,
                    "job": "legal_notification_relata_presidio",
                    "error": str(exc),
                }

    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", minute="13-58/15"),
        id="fascicoli_document_economic_presidio",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=600,
    )
    def _fascicoli_document_economic_presidio():
        with app.app_context():
            try:
                from web.services.fascicoli_presidi_runtime import (
                    run_fascicoli_document_economic_presidio_for_all_tenants,
                )

                limit = _parse_positive_int(
                    app.config.get("IUSENTRA_FASCICOLI_PRESIDIO_LIMIT")
                    or os.getenv("IUSENTRA_FASCICOLI_PRESIDIO_LIMIT"),
                    25,
                )
                report = run_fascicoli_document_economic_presidio_for_all_tenants(
                    app,
                    limit_per_tenant=limit,
                    actor="IUSENTRA scheduler",
                )
                totals = report.get("totals") or {}
                logger.info(
                    "[scheduler] Presidio fascicoli/economia: %d contributi controllati, "
                    "%d contributi consolidati, %d analisi documentali, %d stati definiti, %d proforme create",
                    int(totals.get("contributiCheckedCount") or 0),
                    int(totals.get("contributiUpdatedCount") or 0),
                    int(totals.get("documentAnalysisUpdatedCount") or 0),
                    int(totals.get("statusDefinedUpdatedCount") or 0),
                    int(totals.get("createdCount") or 0),
                )
                return report
            except Exception as e:
                logger.error("[scheduler] Presidio fascicoli/economia fallito: %s", e)
                return {"ok": False, "job": "fascicoli_document_economic_presidio", "error": str(e)}

    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", minute="*/1"),
        id="pannelli_pronti_ricalcolo",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=60,
    )
    def _pannelli_pronti_ricalcolo():
        # Controllo leggero (impronta delle fonti); il calcolo vero gira in un processo a bassa priorità.
        with app.app_context():
            try:
                from web.services.pannelli_pronti_calcolatore import avvia_se_serve

                return {"job": "pannelli_pronti_ricalcolo", **avvia_se_serve(app)}
            except Exception as e:
                logger.error("[scheduler] Controllo dei pannelli pronti fallito: %s", e)
                return {"ok": False, "job": "pannelli_pronti_ricalcolo", "error": str(e)}

    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", minute="6-56/10"),
        id="bozze_passi_preparazione",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
    )
    def _bozze_passi_preparazione():
        # Bozze dei prossimi passi dalle Letture già salvate: nessuna lettura di documenti, nessun invio.
        with app.app_context():
            try:
                from web.services.bozze_passi_runtime import giro

                return {"ok": True, "job": "bozze_passi_preparazione", **giro(app)}
            except Exception as e:
                logger.error("[scheduler] Preparazione delle bozze dei passi fallita: %s", e)
                return {"ok": False, "job": "bozze_passi_preparazione", "error": str(e)}

    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", minute="9-49/20"),
        id="notifiche_pec_storiche_registro",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=600,
    )
    def _notifiche_pec_storiche_registro():
        # Ricevute PEC storiche verificate (firma del gestore, daticert, relata): le notifiche provate entrano nel
        # registro delle notifiche. Corsia lunga, piccoli lotti, solo fascicoli cambiati; nessun invio.
        with app.app_context():
            try:
                from web.services.notifiche_pec_storiche_runtime import giro

                return {"ok": True, "job": "notifiche_pec_storiche_registro", **giro(app)}
            except Exception as e:
                logger.error("[scheduler] Verifica delle ricevute PEC storiche fallita: %s", e)
                return {"ok": False, "job": "notifiche_pec_storiche_registro", "error": str(e)}

    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", day_of_week="sun", hour=0, minute=17),
        id="letture_recupero_completo",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    def _letture_recupero_completo():
        # Si avvia a mano dalla console «Pianificazioni» quando le letture sono rimaste indietro; da solo gira la
        # domenica notte. Mette in coda i fascicoli da aggiornare: li legge il giro ogni 10 minuti.
        with app.app_context():
            try:
                from web.services.archivio_letture_runtime import accoda_recupero_completo

                esito = accoda_recupero_completo(app)
                logger.info("[scheduler] Recupero completo delle letture: %d fascicoli messi in coda", int(esito.get("accodati") or 0))
                return {"ok": True, "job": "letture_recupero_completo", **esito}
            except Exception as e:
                logger.error("[scheduler] Recupero completo delle letture fallito: %s", e)
                return {"ok": False, "job": "letture_recupero_completo", "error": str(e)}

    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", minute="3-58/10"),
        id="archivio_letture_automatico",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=120,
    )
    def _archivio_letture_automatico():
        with app.app_context():
            try:
                from web.services.archivio_letture_runtime import lettura_automatica_per_tutti

                limite = _parse_positive_int(
                    app.config.get("IUSENTRA_ARCHIVIO_LETTURE_LIMITE")
                    or os.getenv("IUSENTRA_ARCHIVIO_LETTURE_LIMITE"),
                    150,
                )
                report = lettura_automatica_per_tutti(app, limite_oggetti=limite, usa_marker_scheduler=True)
                totali = report.get("totals") or {}
                logger.info(
                    "[scheduler] Lettura automatica dei fascicoli: %d fascicoli esaminati, %d saltati perché fermi, %d documenti e %d PEC letti, %d fatti (%d verificati), %d in attesa",
                    int(totali.get("esaminati") or 0), int(totali.get("saltati") or 0),
                    int(totali.get("documenti_letti") or 0), int(totali.get("pec_lette") or 0),
                    int(totali.get("fatti") or 0), int(totali.get("verificati") or 0),
                    int(totali.get("restano") or 0),
                )
                return report
            except Exception as e:
                logger.error("[scheduler] Lettura automatica dei fascicoli fallita: %s", e)
                return {"ok": False, "job": "archivio_letture_automatico", "error": str(e)}

    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", hour=4, minute=10),
        id="collaudo_lettore",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=600,
    )
    def _collaudo_lettore():
        with app.app_context():
            try:
                from legal_ocr.collaudo import esegui_collaudo, salva_esito
                from web.services.archivio_letture_runtime import percorso_collaudo

                esito = esegui_collaudo()
                salva_esito(percorso_collaudo(), esito)
                logger.info("[scheduler] Collaudo del lettore: %s (%d/%d casi corretti)", "superato" if esito.get("superato") else "NON superato", int(esito.get("corretti") or 0), int(esito.get("totali") or 0))
                return {"ok": bool(esito.get("superato")), "job": "collaudo_lettore", **{k: v for k, v in esito.items() if k != "casi"}}
            except Exception as e:
                logger.error("[scheduler] Collaudo del lettore fallito: %s", e)
                return {"ok": False, "job": "collaudo_lettore", "error": str(e)}

    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", hour="0-5", minute=50),
        id="pec_fascicolo_documenti_recupero",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=1800,
    )
    def _pec_fascicolo_documenti_recupero():
        # Corsia lunga, di notte: le PEC già collegate con certezza portano nel fascicolo provvedimenti, atti ed
        # .eml di prova, a lotti limitati e riprendibili (pct/pec_fascicolo_documenti). Le PEC nuove passano dal
        # linker del presidio; qui solo l'arretrato e i collegamenti certificati da altre vie.
        with app.app_context():
            try:
                from web.services.pec_fascicolo_documenti_runtime import limite_recupero, recupero_per_studi

                targets, no_target_reason = _mailbox_sync_plan(posta=True)
                if not targets:
                    return _presidio_senza_target("pec_fascicolo_documenti_recupero", no_target_reason)
                report = recupero_per_studi(targets, limite=limite_recupero(app.config))
                totali = report.get("totals") or {}
                logger.info(
                    "[scheduler] PEC nei fascicoli: %d PEC esaminate, %d documenti e %d .eml salvati, %d in attesa di conferma, %d errori, %d restano",
                    int(totali.get("esaminati") or 0), int(totali.get("salvati") or 0), int(totali.get("eml_salvati") or 0),
                    int(totali.get("in_attesa_conferma") or 0), int(totali.get("errori") or 0), int(totali.get("restano") or 0),
                )
                return report
            except Exception as e:
                logger.error("[scheduler] PEC nei fascicoli fallito: %s", e)
                return {"ok": False, "job": "pec_fascicolo_documenti_recupero", "error": str(e)}

    def _daily_plan_enabled() -> bool:
        try:
            from web.services.feature_flags import is_feature_enabled

            return bool(is_feature_enabled("lex.dailyPlan.enabled", app.config))
        except Exception:
            return False

    def _daily_plan_scheduled_runs_enabled() -> bool:
        try:
            from web.services.feature_flags import is_feature_enabled

            return bool(is_feature_enabled("lex.dailyPlan.scheduledRuns", app.config))
        except Exception:
            return False

    def _daily_plan_regular_recovery_due(now: datetime | None = None) -> bool:
        current = now or _scheduler_rome_now(app)
        return (current.hour, current.minute) >= _DAILY_PLAN_RECOVERY_START

    def _daily_plan_registry_enabled() -> bool:
        try:
            job = registry_repo.get_job("studio_daily_operational_plan") if registry_repo else None
        except Exception:
            job = None
        if job is None:
            return True
        return str(job.get("enabled", True)).strip().lower() not in {
            "0", "false", "off", "no", ""
        }

    def _daily_plan_recovery_first_attempt_today() -> bool:
        """Al massimo un recupero post-avvio al giorno (pct/scheduler_recupero_piano.py)."""
        if registry_repo is None:
            return True
        from pct.scheduler_recupero_piano import annota_tentativo, recupero_gia_tentato

        cartella = Path(registry_repo.db_path).parent
        oggi = _scheduler_rome_now(app).date()
        if recupero_gia_tentato(cartella, oggi):
            logger.warning(
                "[scheduler] Piano del giorno: recupero dopo il riavvio già tentato oggi, non si ripete."
            )
            return False
        return annota_tentativo(cartella, oggi)

    def _daily_plan_registry_recovery_enabled() -> bool:
        try:
            job = registry_repo.get_job("studio_daily_operational_plan") if registry_repo else None
        except Exception:
            job = None
        return daily_plan_startup_recovery_allowed(_scheduler_rome_now(app), job)

    def _daily_plan_startup_recovery():
        with app.app_context():
            if not (
                _daily_plan_enabled()
                and _daily_plan_scheduled_runs_enabled()
                and _daily_plan_registry_recovery_enabled()
            ):
                return {
                    "ok": True,
                    "job": "daily_plan_startup_recovery",
                    "skipped": "automatic_generation_not_enabled",
                }
            if not daily_plan_full_lock.acquire(blocking=False):
                return {
                    "ok": True,
                    "job": "daily_plan_startup_recovery",
                    "skipped": "daily_plan_generation_in_progress",
                }
            try:
                from web.services.daily_plan_runtime import run_daily_plan_for_all_tenants

                return run_daily_plan_for_all_tenants(
                    app,
                    mode="incremental",
                    include_dirty=True,
                    ensure_today_snapshots=True,
                )
            except Exception as exc:
                logger.error("[scheduler] Recupero automatico piano del giorno fallito: %s", exc)
                return {"ok": False, "job": "daily_plan_startup_recovery", "error": str(exc)}
            finally:
                daily_plan_full_lock.release()

    @scheduler.scheduled_job(
        CronTrigger(hour=5, minute=30, timezone="Europe/Rome"),
        id="studio_daily_operational_plan",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    def _studio_daily_operational_plan():
        """Piano del giorno (Lex Oggi): riconciliazione completa mattutina.

        Un piano per ogni utente attivo di ogni studio. Nessuna scrittura
        applicativa automatica: produce solo la proiezione materializzata.
        """
        with app.app_context():
            if not (
                _daily_plan_enabled()
                and _daily_plan_scheduled_runs_enabled()
                and _daily_plan_registry_enabled()
            ):
                return {"ok": True, "job": "studio_daily_operational_plan", "skipped": "feature_flag_disattivo"}
            if not daily_plan_full_lock.acquire(blocking=False):
                return {
                    "ok": True,
                    "job": "studio_daily_operational_plan",
                    "skipped": "daily_plan_generation_in_progress",
                }
            try:
                from web.services.daily_plan_runtime import run_daily_plan_for_all_tenants

                report = run_daily_plan_for_all_tenants(
                    app,
                    mode="full",
                    scheduled_daily=True,
                )
                totals = report.get("totals") or {}
                logger.info(
                    "[scheduler] Piano del giorno completo: %d studi elaborati, %d attività, %d errori",
                    int(totals.get("tenants") or 0),
                    int(totals.get("items_written") or 0),
                    int(totals.get("errors") or 0),
                )
                return report
            except Exception as e:
                logger.error("[scheduler] Piano del giorno completo fallito: %s", e)
                return {"ok": False, "job": "studio_daily_operational_plan", "error": str(e)}
            finally:
                daily_plan_full_lock.release()

    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", minute="7-59/15"),
        id="daily_plan_incremental_refresh",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    def _daily_plan_incremental_refresh():
        """Consuma le richieste manuali e, se abilitato, le entita' cambiate."""
        with app.app_context():
            if not _daily_plan_enabled():
                return {"ok": True, "job": "daily_plan_incremental_refresh", "skipped": "feature_flag_disattivo"}
            try:
                from web.services.daily_plan_runtime import run_daily_plan_for_all_tenants

                from pct.scheduler_notturno import finestra_diurna

                # Di giorno (08:00-20:00) il giro prende solo le richieste «Aggiorna» fatte a mano dall'avvocato: il
                # ricalcolo automatico delle entità cambiate e il recupero dei piani mancanti sono notturni.
                scheduled_runs_enabled = _daily_plan_scheduled_runs_enabled() and not finestra_diurna.in_finestra(
                    _scheduler_rome_now(app)
                )
                ensure_today_snapshots = (
                    scheduled_runs_enabled
                    and _daily_plan_regular_recovery_due()
                    and _daily_plan_registry_recovery_enabled()
                )
                if ensure_today_snapshots and not daily_plan_full_lock.acquire(blocking=False):
                    return {
                        "ok": True,
                        "job": "daily_plan_incremental_refresh",
                        "skipped": "daily_plan_generation_in_progress",
                    }
                try:
                    report = run_daily_plan_for_all_tenants(
                        app,
                        mode="incremental",
                        include_dirty=scheduled_runs_enabled,
                        ensure_today_snapshots=ensure_today_snapshots,
                    )
                finally:
                    if ensure_today_snapshots:
                        daily_plan_full_lock.release()
                totals = report.get("totals") or {}
                if int(totals.get("tenants") or 0) or int(totals.get("errors") or 0):
                    logger.info(
                        "[scheduler] Piano del giorno incrementale: %d studi, %d saltati, %d errori",
                        int(totals.get("tenants") or 0),
                        int(totals.get("skipped") or 0),
                        int(totals.get("errors") or 0),
                    )
                return report
            except Exception as e:
                logger.error("[scheduler] Piano del giorno incrementale fallito: %s", e)
                return {"ok": False, "job": "daily_plan_incremental_refresh", "error": str(e)}

    @scheduler.scheduled_job(CronTrigger(hour=8, minute=0, timezone="Europe/Rome"), id="pec_audit_digest_daily")
    def _pec_audit_digest_daily():
        with app.app_context():
            try:
                from web.services.pec_pipeline_runtime import build_digest_for_paths

                processed_targets = 0
                for label, paths in _mailbox_sync_targets(posta=True):
                    digest = build_digest_for_paths(paths, tenant_label=label)
                    processed_targets += 1
                    logger.info(
                        "[scheduler] Digest PEC %s: %d nuovi, %d anomalie",
                        label,
                        digest.get("new_messages", 0),
                        len(digest.get("anomalies") or []),
                    )
                if processed_targets:
                    logger.info("[scheduler] Digest PEC creato per %d target", processed_targets)
            except Exception as e:
                logger.error("[scheduler] Digest PEC fallito: %s", e)
                return {"ok": False, "error": str(e)[:300]}

    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", minute="*/20"),
        id="workspace_intelligence_snapshot",
        misfire_grace_time=600,
    )
    def _workspace_intelligence_snapshot():
        with app.app_context():
            try:
                from pct.agenda import Agenda
                from pct.calendar_sync import GestioneCalendarSync
                from pct.config_studio import GestioneConfigStudio
                from pct.fascicoli import GestioneFascicoli
                from pct.giurisprudenza import GestioneGiurisprudenza
                from pct.postgres_runtime_support import database_config_to_dsn
                from pct.scadenziario import GestioneScadenziario, regola_patrono_studio
                from pct.workspace_intelligente import WorkspaceIntelligenteService

                processed_targets = 0
                for target in _workspace_intelligence_targets():
                    paths = dict(target.get("paths") or app.config)
                    paths["_TENANT_DATABASE_CONFIG"] = target.get("database") or paths.get("TENANT_DATABASE_CONFIG")
                    backend = _backend_scheduler(paths)
                    if backend is None and not os.path.exists(target["fascicoli_db"]):
                        continue
                    service = WorkspaceIntelligenteService(
                        agenda=Agenda(db_path=_mirror_scheduler(paths, "AGENDA_DB", "agenda/appuntamenti.json"), studio_db=backend),
                        scadenziario=GestioneScadenziario(
                            db_path=_mirror_scheduler(paths, "SCADENZIARIO_DB", "scadenziario/scadenze.json"), studio_db=backend,
                        ),
                        fascicoli=GestioneFascicoli(
                            db_path=_mirror_scheduler(paths, "FASCICOLI_DB", "fascicoli/fascicoli.json"),
                            studio_db=backend,
                            documents_dir=target["fascicoli_docs"],
                            archive_dir=target["fascicoli_arch"],
                        ),
                        calendar_sync=GestioneCalendarSync(db_path=target["calendar_sync_db"]),
                        giurisprudenza=GestioneGiurisprudenza(db_path=target["giurisprudenza_db"]),
                        snapshot_path=target["snapshot_db"],
                        postgres_dsn=database_config_to_dsn(target.get("database")) if target.get("paths") else None,
                    )

                    try:
                        config_path = target.get("studio_config_db") or app.config.get("STUDIO_CONFIG") or app.config.get("CONFIG_STUDIO_DB", "")
                        if config_path and os.path.exists(config_path):
                            studio_cfg = GestioneConfigStudio(config_path=config_path).config.studio
                            service.studio_patron_rule = regola_patrono_studio(
                                "default-studio",
                                str(getattr(studio_cfg, "patron_name", "") or "").strip(),
                                int(getattr(studio_cfg, "patron_day", 0) or 0),
                                int(getattr(studio_cfg, "patron_month", 0) or 0),
                            )
                    except Exception as config_error:
                        logger.debug(
                            "[scheduler] Workspace intelligence %s: patrono studio non disponibile (%s)",
                            target["label"],
                            config_error,
                        )

                    service.save_snapshot(target["snapshot_db"])
                    processed_targets += 1
                    logger.info(
                        "[scheduler] Workspace intelligence %s: snapshot aggiornato con conteggi redatti",
                        target["label"],
                    )
                if processed_targets:
                    logger.info("[scheduler] Workspace intelligence aggiornato per %d target", processed_targets)
                return {"ok": bool(processed_targets), "snapshot_scritti": processed_targets,
                        "message": "Nessun archivio disponibile per lo snapshot." if not processed_targets else ""}
            except Exception as e:
                logger.error("[scheduler] Workspace intelligence fallito: %s", e)
                return {"ok": False, "error": str(e)}

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", minute="*/30"), id="local_ai_maintenance")
    def _local_ai_maintenance():
        with app.app_context():
            try:
                if is_managed_cloud_runtime():
                    logger.info(
                        "[scheduler] Local AI maintenance disabilitata su runtime cloud-hosted: AI delegata al companion locale del cliente."
                    )
                    return {
                        "ok": True,
                        "job": "local_ai_maintenance",
                        "status": "disabled_cloud_hosted",
                        "skipped": True,
                        "message": "Manutenzione eseguita dal companion del cliente.",
                        "scan_mode": "not_applicable",
                        "totals": {"targets": 0, "indexed": 0, "embedded": 0, "errors": 0},
                    }
                maintenance_enabled = _flag_enabled(
                    app.config.get("IUSENTRA_LOCAL_AI_MAINTENANCE_ENABLED")
                    or app.config.get("PCT_LOCAL_AI_MAINTENANCE_ENABLED")
                    or os.getenv("IUSENTRA_LOCAL_AI_MAINTENANCE_ENABLED")
                    or os.getenv("PCT_LOCAL_AI_MAINTENANCE_ENABLED")
                )
                if not maintenance_enabled:
                    logger.info(
                        "[scheduler] Local AI maintenance automatica disabilitata: impostare IUSENTRA_LOCAL_AI_MAINTENANCE_ENABLED=1 per eseguirla sul server."
                    )
                    return {
                        "ok": True,
                        "job": "local_ai_maintenance",
                        "status": "disabled_by_default",
                        "skipped": True,
                        "message": "Manutenzione AI locale disattivata nella configurazione.",
                        "scan_mode": "manual_or_explicit_opt_in",
                        "totals": {"targets": 0, "indexed": 0, "embedded": 0, "errors": 0},
                    }

                from pct.fascicoli import GestioneFascicoli
                from pct.local_ai import LocalAIService

                processed_targets = 0
                tenant_reports: list[dict[str, object]] = []
                totals = {"targets": 0, "indexed": 0, "embedded": 0, "in_attesa": 0, "errors": 0}
                for target in _workspace_intelligence_targets():
                    service = LocalAIService(
                        db_path=target["local_ai_db"],
                        policy_path=app.config.get("LOCAL_AI_POLICY", "./config/ai-policy.json"),
                        config_path=target.get("studio_config_db") or app.config.get("STUDIO_CONFIG", "./config/studio.json"),
                        app_root=str(Path(__file__).resolve().parents[1]),
                        models_path=target["local_ai_models_dir"],
                    )
                    service.registro_letture = _registro_letture_per_target(target)
                    fascicoli = None
                    if os.path.exists(target["fascicoli_db"]):
                        fascicoli = GestioneFascicoli(
                            db_path=target["fascicoli_db"],
                            documents_dir=target["fascicoli_docs"],
                            archive_dir=target["fascicoli_arch"],
                        )
                    report = service.scheduled_maintenance(fascicoli, target["fascicoli_docs"])
                    processed_targets += 1
                    embeddings = report.get("embeddings") if isinstance(report.get("embeddings"), dict) else {}
                    embed_status = embeddings.get("status")
                    embedded = _as_int(embeddings.get("embedded_total", embeddings.get("embedded")))
                    target_errors = (
                        _as_int(report.get("errors")) + _as_int(report.get("index_errors"))
                        + _as_int(embeddings.get("errors"))
                        + int(report.get("status") not in {"ready", "pending"} or (
                            bool(embeddings) and embed_status not in {"ready", "pending"}
                        ))
                    )
                    totals["targets"] += 1
                    totals["indexed"] += _as_int(report.get("indexed"))
                    totals["embedded"] += embedded
                    totals["in_attesa"] += _as_int(embeddings.get("pending_remaining"))
                    totals["errors"] += target_errors
                    tenant_reports.append(
                        {
                            "tenant": str(target.get("label") or target.get("tenant_id") or ""),
                            "status": str(report.get("status") or ""),
                            "indexed": _as_int(report.get("indexed")),
                            "embedded": embedded,
                            "errors": target_errors,
                        }
                    )
                    logger.info(
                        "[scheduler] Local AI %s: stato=%s, indexed=%s, embed=%s",
                        target["label"],
                        embed_status or report.get("status"),
                        report.get("indexed", 0),
                        embedded,
                    )
                if processed_targets:
                    logger.info("[scheduler] Local AI maintenance completata per %d target", processed_targets)
                return {
                    "ok": totals["errors"] == 0,
                    "job": "local_ai_maintenance",
                    "status": "errore" if totals["errors"] else ("parziale" if totals["in_attesa"] else "completato"),
                    "message": (
                        f"Vettori salvati: {totals['embedded']}; in attesa: {totals['in_attesa']}; "
                        f"errori: {totals['errors']}."
                    ),
                    "scan_mode": "maintenance_incremental",
                    "source_of_truth": "local_ai.db tenant-aware",
                    "targets": processed_targets,
                    "totals": totals,
                    "tenants": tenant_reports,
                }
            except Exception as e:
                from pct.local_ai import ai_locale_non_disponibile

                if ai_locale_non_disponibile(e):
                    # Ollama spento, occupato o troppo lento: il lavoro si rinvia, non è un guasto dei dati.
                    logger.warning("[scheduler] Local AI maintenance rinviata, servizio locale non disponibile: %s", e)
                    return {"ok": True, "job": "local_ai_maintenance", "skipped": True, "rinviato": True,
                            "reason": "ai_locale_non_disponibile",
                            "message": f"AI locale non disponibile: manutenzione rinviata al prossimo giro ({str(e)[:160]})."}
                logger.error("[scheduler] Local AI maintenance fallita: %s", e)
                return {"ok": False, "job": "local_ai_maintenance", "error": str(e)}

    # Questo giro non serve piu' a reagire: ci pensa il motore letture, che
    # chiede l'esecuzione appena ha letto un documento o una PEC nuova
    # (`_sveglia_lettura_sentenze`), e il worker la prende entro un minuto.
    # Qui resta una passata notturna come rete di sicurezza: se un evento si
    # perde — motore riavviato, documento arrivato per un'altra strada,
    # ripristino da backup — la sentenza verrebbe vista comunque. Girava ogni
    # dieci minuti e per concludere che non c'era nulla da fare elencava
    # 37.000 file: 144 ricognizioni al giorno per reagire a qualcosa che
    # succede qualche volta a settimana.
    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour=3, minute=25), id="lex_sentenza_economia_auto")
    def _lex_sentenza_economia_auto():
        with app.app_context():
            try:
                if _flag_enabled(
                    app.config.get("IUSENTRA_DISABLE_SENTENZA_LEX_AUTO")
                    or os.getenv("IUSENTRA_DISABLE_SENTENZA_LEX_AUTO")
                ):
                    return {"ok": True, "status": "disabled", "skipped": True, "job": "lex_sentenza_economia_auto",
                            "message": "Lettura automatica sentenze ed economia disattivata nelle impostazioni."}

                from pct.scheduler_registry import scheduler_registry_repository
                from scripts.backfill_sentenza_lex_economics import run_backfill

                registry = Path(
                    app.config.get("TENANTS_REGISTRY")
                    or os.getenv("PCT_TENANTS_REGISTRY")
                    or "/data/tenants.json"
                ).expanduser()
                data_root = Path(
                    app.config.get("PCT_DATA_ROOT")
                    or app.config.get("DATA_ROOT")
                    or os.getenv("PCT_DATA_ROOT")
                    or registry.parent
                ).expanduser()
                repo_root = Path(__file__).resolve().parents[1]
                skip_lex = _flag_enabled(
                    app.config.get("IUSENTRA_SENTENZA_LEX_SKIP_VECTOR")
                    or os.getenv("IUSENTRA_SENTENZA_LEX_SKIP_VECTOR")
                )
                force_full_scan = _flag_enabled(
                    app.config.get("IUSENTRA_SENTENZA_LEX_FULL_SCAN")
                    or os.getenv("IUSENTRA_SENTENZA_LEX_FULL_SCAN")
                )
                # Il segnaposto sta accanto all'archivio del tenant, non
                # dentro l'esito dell'ultima esecuzione riuscita: un giro con
                # errori non fa piu' ripartire la scansione integrale ogni
                # dieci minuti. La lettura dall'esito resta solo come ponte
                # per il primo giro dopo l'aggiornamento.
                usa_cursore_persistente = not force_full_scan
                modified_after_ns = 0
                if not force_full_scan:
                    try:
                        last_run = scheduler_registry_repository(app.config).latest_completed_run(
                            "lex_sentenza_economia_auto"
                        )
                        incremental = (last_run.get("result") or {}).get("incremental")
                        if isinstance(incremental, dict):
                            modified_after_ns = int(incremental.get("newest_mtime_ns") or 0)
                    except Exception:
                        modified_after_ns = 0
                report = run_backfill(
                    data_root=data_root,
                    registry=registry,
                    repo_root=repo_root,
                    apply=True,
                    skip_lex=skip_lex,
                    limit=_parse_positive_int(
                        app.config.get("IUSENTRA_SENTENZA_LEX_AUTO_LIMIT")
                        or os.getenv("IUSENTRA_SENTENZA_LEX_AUTO_LIMIT"),
                        0,
                    ),
                    modified_after_ns=max(0, modified_after_ns),
                    usa_cursore_persistente=usa_cursore_persistente,
                    budget_inventario_secondi=_parse_positive_int(
                        app.config.get("IUSENTRA_SENTENZA_LEX_INVENTORY_BUDGET_SECONDS")
                        or os.getenv("IUSENTRA_SENTENZA_LEX_INVENTORY_BUDGET_SECONDS"),
                        120,
                    ) if not force_full_scan else 0,
                    lex_embed_batch_size=_parse_positive_int(
                        app.config.get("IUSENTRA_SENTENZA_LEX_EMBED_BATCH_SIZE")
                        or os.getenv("IUSENTRA_SENTENZA_LEX_EMBED_BATCH_SIZE"),
                        64,
                    ),
                    lex_embed_max_batches=_parse_positive_int(
                        app.config.get("IUSENTRA_SENTENZA_LEX_EMBED_MAX_BATCHES")
                        or os.getenv("IUSENTRA_SENTENZA_LEX_EMBED_MAX_BATCHES"),
                        3,
                    ),
                )
                totals = report.get("totals") or {}
                logger.info(
                    "[scheduler] Sentenze Lex/economia: %d documenti, %d sentenze confermate, "
                    "%d fascicoli confermati, %d applicati, %d indicizzati, %d indici già presenti, "
                    "%d embedding pronti, %d salti contesto RG/cliente",
                    int(totals.get("documents_seen") or 0),
                    int(totals.get("sentenze_found") or 0),
                    int(totals.get("unique_fascicoli_confirmed") or 0),
                    int(totals.get("applied") or 0),
                    int(totals.get("vector_indexed") or 0),
                    int(totals.get("vector_reused") or 0),
                    int(totals.get("vector_embeddings_ready") or 0),
                    int(totals.get("context_mismatch_skipped") or 0),
                )
                cursore = report.get("cursore_persistente") or {}
                cursori_non_salvati = sum(1 for studio in cursore.get("tenants") or [] if studio.get("scritto") is False)
                sospesi = int(cursore.get("sospesi") or 0)
                errori_indice = int(totals.get("vector_index_errors") or 0) + int(totals.get("vector_embedding_errors") or 0)
                avvisi = [str(report["message"])] if report.get("message") else []
                if cursori_non_salvati:
                    avvisi.append(f"Ripresa del lavoro non salvata per {cursori_non_salvati} studi.")
                if sospesi:
                    avvisi.append(f"{sospesi} documenti sospesi dopo i tentativi di lettura. Consulta il dettaglio del job.")
                if errori_indice:
                    avvisi.append(f"{errori_indice} errori nell’indice Lex delle sentenze.")
                return {
                    "ok": bool(report.get("ok")) and not cursori_non_salvati,
                    "status": "parziale" if avvisi else "",
                    "message": " ".join(avvisi),
                    "job": "lex_sentenza_economia_auto",
                    "file_esaminati_recupero": int(totals.get("documents_seen") or 0),
                    "source_of_truth": report.get("source_of_truth"),
                    "scan_mode": report.get("scan_mode"),
                    "incremental": report.get("incremental"),
                    "cursore_persistente": report.get("cursore_persistente"),
                    "force_full_scan": force_full_scan,
                    "totals": {**totals, "cursori_non_salvati": cursori_non_salvati, "documenti_sospesi": sospesi},
                    "skip_lex": skip_lex,
                }
            except Exception as e:
                logger.error("[scheduler] Sentenze Lex/economia automatiche fallite: %s", e)
                return {"ok": False, "job": "lex_sentenza_economia_auto", "error": str(e)}

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour=1, minute=20), id="lex_operational_agents_nightly")
    def _lex_operational_agents_nightly():
        with app.app_context():
            try:
                from lex.operational_knowledge.nightly_agents import run_operational_micro_agents
                from pct.scheduler_registry import delegated_operational_agent_specs

                report = run_operational_micro_agents(
                    app=app,
                    agents=delegated_operational_agent_specs(app.config),
                )
                results = list(report.get("results") or [])
                ok_count = sum(1 for row in results if row.get("ok"))
                verify_count = len(results) - ok_count
                logger.info(
                    "[scheduler] Agenti Lex notturni: %d ok, %d da verificare",
                    ok_count,
                    verify_count,
                )
                return {"ok": bool(report.get("ok")), "agenti_ok": ok_count, "agenti_da_verificare": verify_count,
                        "message": f"{verify_count} agenti da verificare" if verify_count else ""}
            except Exception as e:
                logger.error("[scheduler] Agenti Lex notturni falliti: %s", e)
                return {"ok": False, "error": str(e)}

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour=2, minute=40), id="lex_autonomous_learning_nightly")
    def _lex_autonomous_learning_nightly():
        # Default OFF: il template di registro nasce enabled=False, quindi
        # apply_scheduler_registry mette il job in pausa all'avvio; si attiva
        # solo dalla console Pianificazioni. Il runner ricontrolla comunque il
        # registro (cintura contro la finestra di avvio).
        with app.app_context():
            try:
                from lex.autonomy.nightly import run_lex_autonomous_learning_nightly

                report = run_lex_autonomous_learning_nightly(app=app)
                if report.get("skipped"):
                    logger.info("[scheduler] Apprendimento autonomo Lex: saltato (%s)", report.get("reason"))
                elif report.get("ok"):
                    logger.info(
                        "[scheduler] Apprendimento autonomo Lex: %d letture, %d citazioni nuove, %d proposte, stop=%s",
                        int(report.get("letture") or 0),
                        int(report.get("nuove_citazioni") or 0),
                        int(report.get("proposte") or 0),
                        report.get("stop_reason"),
                    )
                else:
                    logger.warning("[scheduler] Apprendimento autonomo Lex non riuscito: %s", report.get("error"))
                return report
            except Exception as e:
                logger.error("[scheduler] Apprendimento autonomo Lex fallito: %s", e)
                return {"ok": False, "error": str(e)}

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour=1, minute=45), id="lex_dataset_nightly")
    def _lex_dataset_nightly():
        with app.app_context():
            try:
                from lex.dataset.nightly import run_lex_dataset_nightly

                report = run_lex_dataset_nightly(app=app)
                logger.info(
                    "[scheduler] Dataset Lex notturno: %d tenant, %d documenti, %d blocchi, %d domande candidate",
                    int(report.get("tenants_processed") or 0),
                    int(report.get("documents_count") or 0),
                    int(report.get("chunks_count") or 0),
                    int(report.get("qa_pairs_count") or 0),
                )
                return report
            except Exception as e:
                logger.error("[scheduler] Dataset Lex notturno fallito: %s", e)
                raise

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour=0, minute=35), id="utf8_integrity_nightly")
    def _utf8_integrity_nightly():
        with app.app_context():
            try:
                from pct.utf8_integrity import run_utf8_integrity_service

                # Il perimetro include EML, XML e documenti originali.
                # Il giro verifica e segnala: una riscrittura potrebbe alterare una prova.
                # Tempo massimo e ripresa dal punto raggiunto (verifica del 19/11/2026: passo fermo dalle 03:06).
                report = run_utf8_integrity_service(app.config, repair=False, notturno=True)
                da_verificare = int(report.get("files_with_artifacts") or 0)
                errori = int(report.get("error_files") or 0)
                letti = int(report.get("checked_files") or 0)
                completo = bool(report.get("completed", True))
                logger.info(
                    "[scheduler] Integrità UTF-8: %d file controllati, %d da verificare, %d errori%s",
                    letti, da_verificare, errori, "" if completo else "; si riprende al prossimo giro",
                )
                ripresa = "" if completo else " Controllo interrotto allo scadere del tempo: riprende al prossimo giro."
                return {
                    **{k: v for k, v in report.items() if k != "files"}, "ok": errori == 0,
                    "status": "parziale" if da_verificare or not completo else "",
                    "message": f"File controllati: {letti}. Da verificare: {da_verificare}. Errori: {errori}.{ripresa}",
                    "totals": {"controllati": letti, "da_verificare": da_verificare, "errori": errori},
                }
            except Exception as e:
                logger.error("[scheduler] Integrità UTF-8 fallita: %s", e)
                return {"ok": False, "error": str(e)}

    # Il software ha creato o lasciato un documento difettoso? Ogni notte, in sola lettura sui documenti:
    # leggibilità dall'app, cifratura, impronta dell'inventario. I difetti nuovi si vedono il giorno dopo nel
    # pannello «Letture e verifiche» con data e causa probabile (art. 20 CAD, art. 3 D.M. 44/2011).
    @scheduler.scheduled_job(
        CronTrigger(timezone="Europe/Rome", hour=0, minute=50),
        id="integrita_documenti_nightly",
        max_instances=1,
        coalesce=True,
    )
    def _integrita_documenti_nightly():
        from web.services.integrita_documenti_runtime import esegui_controllo_notturno

        try:
            esito = esegui_controllo_notturno(app)
            logger.info("[scheduler] Integrità documenti: %s", esito.get("message"))
            return esito
        except Exception as e:
            logger.error("[scheduler] Integrità documenti fallita: %s", e)
            return {"ok": False, "error": str(e)}

    def _operational_resilience_targets():
        if app.config.get("MULTI_TENANT"):
            try:
                from pct.tenant import GestioneTenant, StatoTenant

                manager = GestioneTenant(registry_path=app.config["TENANTS_REGISTRY"])
                found = False
                for studio in manager.lista():
                    if studio.stato == StatoTenant.SOSPESO:
                        continue
                    found = True
                    yield str(studio.slug or "").strip().lower() or "", str(studio.nome or "").strip() or "tenant"
                if found:
                    return
            except Exception as exc:
                logger.warning("[scheduler] Crash test operativo multi-tenant non disponibile: %s", exc)
        yield "", "single-studio"

    def _run_operational_crash(schedule_code: str):
        with app.app_context():
            try:
                from web.services.operational_resilience_surface import execute_operational_crash_surface

                for slug, label in _operational_resilience_targets():
                    report = execute_operational_crash_surface(
                        selected_slug=slug,
                        trigger_source="scheduler",
                        schedule_code=schedule_code,
                        auto_repair=True,
                        max_attempts=3,
                    )
                    logger.info(
                        "[scheduler] Crash test operativo %s %s: %s (%d/%d fasi passate)",
                        schedule_code,
                        label,
                        "OK" if report.get("overall_ok") else "CRITICO",
                        int((report.get("summary") or {}).get("passed_phases") or 0),
                        int((report.get("summary") or {}).get("phase_total") or 0),
                    )
            except Exception as exc:
                logger.error("[scheduler] Crash test operativo %s fallito: %s", schedule_code, exc)

    def _run_operational_backup(schedule_code: str):
        with app.app_context():
            if _backup_jobs_disabled(app):
                logger.info(
                    "[scheduler] Backup blindato %s non eseguito: archivi automatici disattivati.",
                    schedule_code,
                )
                return {"ok": True, "skipped": True, "reason": "backup_jobs_disabled"}
            try:
                from web.services.operational_resilience_surface import execute_operational_backup_surface

                reports = []
                for slug, label in _operational_resilience_targets():
                    report = execute_operational_backup_surface(
                        selected_slug=slug,
                        trigger_source="scheduler",
                        schedule_code=schedule_code,
                    )
                    reports.append(report)
                    logger.info(
                        "[scheduler] Backup blindato %s %s: %s",
                        schedule_code,
                        label,
                        "OK" if report.get("success") else "CRITICO",
                    )
                riusciti = sum(1 for report in reports if report.get("success"))
                return {"ok": bool(reports) and riusciti == len(reports), "studi": len(reports),
                        "backup_riusciti": riusciti, "backup_falliti": len(reports) - riusciti}
            except Exception as exc:
                logger.error("[scheduler] Backup blindato %s fallito: %s", schedule_code, exc)
                return {"ok": False, "error": str(exc)}

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour=7, minute=0), id="operational_crash_morning")
    def _operational_crash_morning():
        _run_operational_crash("morning")

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour=13, minute=30), id="operational_crash_midday")
    def _operational_crash_midday():
        _run_operational_crash("midday")

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour=19, minute=30), id="operational_crash_evening")
    def _operational_crash_evening():
        _run_operational_crash("evening")

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour=23, minute=50), id="operational_backup_nightly")
    def _operational_backup_nightly():
        return _run_operational_backup("nightly")

    # ---- Polling automatico esiti depositi telematici (ogni 15 minuti) ----
    # Aggiorna EsitoDepositoPCT in stati pendenti (INVIATO -> ACCETTATO_PEC -> CONSEGNATO)
    # per OGNI studio, con fascicoli, casella e archivio PEC dello studio
    # (web/services/polling_depositi_runtime.py, difetto 27 del 09/11/2026).
    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", minute="*/15"), id="polling_esiti_deposito")
    def _polling_esiti_deposito():
        with app.app_context():
            try:
                from web.services.polling_depositi_runtime import run_polling_esiti_deposito

                return run_polling_esiti_deposito(
                    app,
                    giorni=min(
                        _parse_positive_int(
                            app.config.get("IUSENTRA_DEPOSIT_POLL_DAYS")
                            or os.getenv("IUSENTRA_DEPOSIT_POLL_DAYS"),
                            3,
                        ),
                        7,
                    ),
                )
            except Exception as e:
                logger.error("[scheduler] Polling esiti deposito fallito: %s", e)
                return {"ok": False, "job": "polling_esiti_deposito", "error": str(e)}

    # Compatibilità con il controllo IMAP delle installazioni a studio unico.
    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", minute="*/30"), id="poll_pec_cancelleria")
    def _poll_pec_cancelleria():
        with app.app_context():
            job = "poll_pec_cancelleria"
            if app.config.get("MULTI_TENANT"):
                # Il Presidio PEC acquisisce e collega le comunicazioni dal MIME con il contratto tenant-aware.
                return {"ok": True, "job": job, "skipped": True, "reason": "presidio_pec",
                        "message": "Le comunicazioni di cancelleria sono lavorate dal Presidio PEC dei singoli studi."}
            try:
                from pct.config_studio import GestioneConfigStudio
                from pct.fascicoli import GestioneFascicoli
                from pct.polling_depositi import poll_cancelleria_pec

                fascicoli_db = app.config.get("FASCICOLI_DB", "./fascicoli/fascicoli.json")
                if not os.path.exists(fascicoli_db):
                    return {"ok": False, "job": job, "error": "Archivio fascicoli non disponibile."}

                config_pec = None
                try:
                    config_studio_db = (
                        app.config.get("STUDIO_CONFIG")
                        or app.config.get("CONFIG_STUDIO_DB", "./config/studio.json")
                    )
                    cfg_studio = GestioneConfigStudio(config_path=config_studio_db)
                    config_pec = getattr(cfg_studio.config, "pec", None)
                    if config_pec and (
                        not getattr(config_pec, "imap_host", "")
                        or not getattr(config_pec, "indirizzo", "")
                    ):
                        config_pec = None
                except Exception as e:
                    logger.debug("[scheduler] Config PEC cancelleria non disponibile: %s", e)

                if not config_pec or not getattr(config_pec, "password", ""):
                    return {"ok": True, "job": job, "skipped": True, "reason": "pec_non_configurata",
                            "message": "Casella PEC dello studio priva di configurazione IMAP."}

                gf = GestioneFascicoli(
                    db_path=fascicoli_db,
                    documents_dir=app.config.get("FASCICOLI_DOCS", "./fascicoli/documenti"),
                    archive_dir=app.config.get("FASCICOLI_ARCH", "./fascicoli/archivio"),
                )
                state_path = os.path.join(
                    os.path.dirname(os.path.abspath(fascicoli_db)),
                    "pec_cancelleria_state.json",
                )
                report = poll_cancelleria_pec(
                    gf=gf,
                    config_pec=config_pec,
                    state_path=state_path,
                    giorni_indietro=min(
                        _parse_positive_int(
                            app.config.get("IUSENTRA_PEC_CANCELLERIA_POLL_DAYS")
                            or os.getenv("IUSENTRA_PEC_CANCELLERIA_POLL_DAYS"),
                            2,
                        ),
                        7,
                    ),
                )
                if report["trovati"] or report["associati"]:
                    logger.info(
                        "[scheduler] Poll PEC cancelleria: %d trovati, %d associati, "
                        "%d duplicati, %d errori",
                        report["trovati"],
                        report["associati"],
                        report.get("duplicati", 0),
                        report["errori"],
                    )
                return {"ok": not report.get("errori"), "job": job, "totals": report,
                        "error": "Controllo IMAP della cancelleria incompleto." if report.get("errori") else ""}
            except Exception as e:
                logger.error("[scheduler] Poll PEC cancelleria fallito: %s", e)
                return {"ok": False, "job": job, "error": str(e)}

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", hour="20", minute="30"), id="time_tracking_passivo")
    def _time_tracking_passivo():
        """Proposte SQL per lo studio proprietario, mai voci fatturabili automatiche."""
        with app.app_context():
            from datetime import timedelta as _td
            from pct.core_storage_backend import build_core_storage_backend
            from pct.tenant import DatabaseConfig
            from pct.time_tracking_passivo import GestioneTrackingPassivo
            from pct.tracking_passivo_sql import TrackingPassivoSQL

            da = (datetime.now() - _td(days=1)).isoformat()
            for slug, paths in _mailbox_sync_targets(ensure_baseline=False):
                database = None
                try:
                    database = build_core_storage_backend(
                        paths.get("_TENANT_DATABASE_CONFIG") or DatabaseConfig(mode="SQLITE"),
                        studio_db_path=paths["STUDIO_DB"], initialize_schema=False)
                    if database is None:
                        raise RuntimeError("Repository SQL dello studio non disponibile.")
                    eventi = TrackingPassivoSQL(database).recent_events(da, datetime.now().isoformat())
                    source = Path(paths.get("TIMESHEET_DB") or Path(paths["STUDIO_DB"]).parent / "timesheet" / "entries.json")
                    tracking = GestioneTrackingPassivo(str(source.parent / "tracking_passivo.json"), studio_db=database)
                    nuove = tracking.genera_da_eventi(eventi)
                    logger.info("[scheduler] Tracking passivo studio %s: %d proposte SQL", slug, len(nuove))
                except Exception:
                    logger.exception("[scheduler] Tracking passivo studio %s non riuscito", slug)
                finally:
                    if database is not None:
                        database.chiudi()

    @scheduler.scheduled_job(CronTrigger(timezone="Europe/Rome", minute="*/30", hour="7-20"), id="sync_polisweb_registri")
    def _sync_polisweb_registri():
        with app.app_context():
            try:
                from pct.config_studio import GestioneConfigStudio
                from pct.fascicoli import GestioneFascicoli
                from pct.polisweb_sync_job import esegui_sync_polisweb

                fascicoli_db = app.config.get("FASCICOLI_DB", "./fascicoli/fascicoli.json")
                if not os.path.exists(fascicoli_db):
                    return
                config_studio_db = (
                    app.config.get("STUDIO_CONFIG")
                    or app.config.get("CONFIG_STUDIO_DB", "./config/studio.json")
                )
                cfg_studio = GestioneConfigStudio(config_path=config_studio_db)

                def _get_fascicoli():
                    return GestioneFascicoli(
                        db_path=fascicoli_db,
                        documents_dir=app.config.get("FASCICOLI_DOCS", "./fascicoli/documenti"),
                        archive_dir=app.config.get("FASCICOLI_ARCH", "./fascicoli/archivio"),
                    )

                from pct.clienti import GestioneClienti
                from pct.scadenziario import GestioneScadenziario

                state_path = os.path.join(
                    os.path.dirname(os.path.abspath(fascicoli_db)),
                    "polisweb_sync_state.json",
                )
                report = esegui_sync_polisweb(
                    config_studio=cfg_studio,
                    get_fascicoli=_get_fascicoli,
                    get_clienti=lambda: GestioneClienti(db_path=app.config.get("CLIENTI_DB", "./clienti/anagrafica.json")),
                    get_scadenziario=lambda: GestioneScadenziario(db_path=app.config.get("SCADENZIARIO_DB", "./scadenziario/scadenze.json")),
                    state_path=state_path,
                )
                if not report.get("skipped") and (report.get("sincronizzati") or report.get("proposte")):
                    logger.info(
                        "[scheduler] Sync Polisweb: %d fascicoli, %d proposte",
                        report.get("sincronizzati", 0),
                        report.get("proposte", 0),
                    )
            except Exception as e:
                logger.error("[scheduler] Sync Polisweb registri fallito: %s", e)
                return {"ok": False, "error": str(e)[:300]}

    try:
        from apscheduler.events import (
            EVENT_JOB_ERROR,
            EVENT_JOB_EXECUTED,
            EVENT_JOB_MAX_INSTANCES,
            EVENT_JOB_MISSED,
            EVENT_JOB_SUBMITTED,
        )

        from pct.scheduler_registry import (
            apply_scheduler_registry,
            dispatch_requested_manual_runs,
            esito_job_result,
            scheduler_registry_repository,
        )

        registry_repo = scheduler_registry_repository(app.config)
        registry_repo.upsert_default_jobs(app.config)
        startup_cutoff = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        registry_repo.requeue_dispatched_manual_runs()
        recovered = registry_repo.cancel_manual_runs_started_before(
            startup_cutoff,
            reason="Esecuzione interrotta dal riavvio del worker; rilanciare dalla console.",
        )
        if recovered.get("cancelled"):
            logger.warning(
                "[scheduler] Richieste manuali rimaste aperte dal worker precedente chiuse: %d",
                int(recovered.get("cancelled") or 0),
            )
        recovered_scheduler = registry_repo.cancel_scheduler_runs_started_before(
            startup_cutoff,
            reason=(
                "Esecuzione scheduler interrotta dal riavvio del worker; "
                "sarà ripresa alla prossima finestra utile."
            ),
        )
        if recovered_scheduler.get("cancelled"):
            logger.warning(
                "[scheduler] Run scheduler rimasti aperti dal worker precedente chiusi: %d",
                int(recovered_scheduler.get("cancelled") or 0),
            )

        # Le richieste manuali vanno prese entro un minuto; l'apply completo
        # (upsert dei template, incluse le ~50 fonti legali, e re-schedule)
        # costa CPU/I-O a ogni giro e basta ogni 5 minuti: le modifiche di
        # orario dalla console diventano effettive entro quella finestra.
        registry_tick_state = {"count": 0}

        def _scheduler_registry_tick():
            with app.app_context():
                # Le richieste già confermate entrano in corsia anche se la
                # ripresa degli indici o delle letture impiega più di un giro.
                dispatch_requested_manual_runs(scheduler, app, registry_repo)
                if registry_tick_state["count"] % 5 == 0:
                    apply_scheduler_registry(scheduler, app, registry_repo)
                registry_tick_state["count"] += 1
                try:
                    from web.services.archivio_letture_runtime import riprendi_eventi_lettura

                    from pct.scheduler_notturno import finestra_diurna

                    governo_letture = app.extensions.get("notte_solo_letture_prioritarie")
                    # Di giorno (08:00-20:00) si riprendono solo le letture nate da una PEC collegata o da un'azione
                    # dell'avvocato: riletture, verifiche periodiche, storico delle proposte ed esperienza sono notturni.
                    solo_prioritari = finestra_diurna.in_finestra() or bool(governo_letture and governo_letture())
                    ripresi = riprendi_eventi_lettura(
                        app, **({"solo_prioritari": True} if solo_prioritari else {}),
                    )
                    if int(ripresi.get("avviati") or 0):
                        logger.info(
                            "[scheduler] Coda letture: ripresi %d eventi puntuali su %d.",
                            int(ripresi.get("avviati") or 0),
                            int(ripresi.get("trovati") or 0),
                        )
                except Exception as exc:
                    logger.error("[scheduler] Ripresa coda letture non riuscita: %s", exc)
                try:
                    from web.services.prima_nota_runtime import riprendi_audit_prima_nota

                    audit_result = riprendi_audit_prima_nota(app)
                    if audit_result['failed']:
                        logger.error('[scheduler] Audit e incassi Prima nota: %d consegne da recuperare.', audit_result['failed'])
                except Exception as exc:
                    logger.error('[scheduler] Ripresa audit e incassi Prima nota non riuscita: %s', exc)
                try:
                    from web.services.mailbox_query_events_runtime import resume_mailbox_query_events

                    query_result = resume_mailbox_query_events(app)
                    if query_result['failed']:
                        logger.error('[scheduler] Indice posta: %d consegne da recuperare.', query_result['failed'])
                except Exception as exc:
                    logger.error('[scheduler] Ripresa indice posta non riuscita: %s', exc)
                try:
                    from web.services.calendar_query_events_runtime import resume_calendar_query_events

                    calendar_result = resume_calendar_query_events(app)
                    if calendar_result['failed']:
                        logger.error('[scheduler] Indice calendario: %d consegne da recuperare.', calendar_result['failed'])
                except Exception as exc:
                    logger.error('[scheduler] Ripresa indice calendario non riuscita: %s', exc)

        scheduler.add_job(
            _scheduler_registry_tick,
            CronTrigger(timezone="Europe/Rome", minute="*/1"),
            id="scheduler_registry_reload",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

        # Proiezioni a evento (pct/proiezioni_a_evento.py): il giro resta ogni 3 secondi, ma apre gli archivi degli
        # studi solo quando uno di essi è cambiato; a studio fermo costa poche stat.
        from pct.proiezioni_a_evento import Sentinella

        sentinella_elenco = Sentinella("fascicoli_list_projection")
        sentinella_depositi = Sentinella("deposit_query_projection")
        sentinella_ricevute = Sentinella("receipt_archive_projection")

        def _fascicoli_list_projection_tick():
            def consegna():
                with app.app_context():
                    from web.services.fascicoli_list_events_runtime import resume_fascicoli_list_events

                    return resume_fascicoli_list_events(app)

            result = sentinella_elenco.esegui(consegna)
            if result['failed']:
                logger.error('[scheduler] Catalogo fascicoli: %d consegne da recuperare.', result['failed'])

        scheduler.add_job(
            _fascicoli_list_projection_tick,
            'interval', seconds=3,
            id='fascicoli_list_projection', replace_existing=True,
            max_instances=1, coalesce=True,
        )

        def _receipt_query_projection_tick():
            from web.services.deposit_query_events_runtime import resume_deposit_query_events
            from web.services.receipt_archive_runtime import resume_receipt_archive_events

            def consegna(resume):
                with app.app_context():
                    return resume(app)

            for sentinella, resume in ((sentinella_depositi, resume_deposit_query_events),
                                       (sentinella_ricevute, resume_receipt_archive_events)):
                result = sentinella.esegui(lambda resume=resume: consegna(resume))
                if result['failed']:
                    logger.error('[scheduler] Ricevute: %d consegne da recuperare.', result['failed'])

        scheduler.add_job(_receipt_query_projection_tick, 'interval', seconds=3,
                          id='receipt_query_projection', replace_existing=True,
                          max_instances=1, coalesce=True)

        # Seconda lettura di Lex sulla catalogazione: un documento per giro,
        # nel worker e non nelle richieste web, con il modello locale.
        def _catalogo_seconda_lettura():
            with app.app_context():
                try:
                    from web.services.catalogo_lex_runtime import seconda_lettura_catalogo

                    esito = seconda_lettura_catalogo(app)
                    if esito.get("attiva") is False:
                        return {**esito, "ok": True, "skipped": True,
                                "message": "Seconda lettura Lex disattivata nella configurazione locale."}
                    if esito.get("errori"):
                        return {**esito, "ok": False, "error": "Errori durante la seconda lettura del catalogo."}
                    if int(esito.get("lette") or 0):
                        logger.info(
                            "[scheduler] Catalogo, seconda lettura Lex: %d lette, %d scelte, %d cambiate.",
                            int(esito.get("lette") or 0),
                            int(esito.get("scelte") or 0),
                            int(esito.get("cambiate") or 0),
                        )
                    # La catena notturna ripete il passo finché ci sono documenti letti (fino a 45 minuti):
                    # senza l'esito si fermava dopo un solo giro (due documenti a notte).
                    return esito
                except Exception as exc:
                    logger.error("[scheduler] Seconda lettura del catalogo non riuscita: %s", exc)
                    return {"ok": False, "job": "catalogo_seconda_lettura_lex", "error": str(exc)}

        scheduler.add_job(
            _catalogo_seconda_lettura,
            CronTrigger(timezone="Europe/Rome", minute="*/2"),
            id="catalogo_seconda_lettura_lex",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

        def _record_scheduler_event(event):
            job_id = str(getattr(event, "job_id", "") or "")
            if not job_id or job_id in {"scheduler_registry_reload", "catalogo_seconda_lettura_lex", "sequenza_notturna"} or job_id.startswith("manual_"):
                return
            try:
                job_row = registry_repo.get_job(job_id)
                if not job_row or not job_row.get("built_in"):
                    return
                scheduled_at = str(getattr(event, "scheduled_run_time", "") or "")
                if not scheduled_at:
                    scheduled_times = list(getattr(event, "scheduled_run_times", None) or [])
                    scheduled_at = str(scheduled_times[-1] if scheduled_times else "")
                event_code = getattr(event, "code", None)
                if job_id == "backup_pianificato_studi":
                    result = getattr(event, "retval", None) or {}
                    if event_code not in {EVENT_JOB_EXECUTED, EVENT_JOB_ERROR}:
                        return
                    if event_code == EVENT_JOB_EXECUTED and not (result.get("backups") or result.get("errori")):
                        return
                if event_code in {EVENT_JOB_MISSED, EVENT_JOB_MAX_INSTANCES}:
                    from pct.scheduler_notturno.guardia import motivo_per_saltare

                    momento = datetime.fromisoformat(scheduled_at) if scheduled_at else None
                    motivo = motivo_per_saltare(job_id, momento)
                    if motivo:
                        registry_repo.record_scheduler_event(
                            job_id, status="cancelled", scheduled_at=scheduled_at, message=motivo,
                            result={"ok": True, "skipped": True, "reason": "sequenza_notturna"},
                        )
                        return
                if event_code == EVENT_JOB_SUBMITTED:
                    registry_repo.record_scheduler_event(
                        job_id,
                        status="running",
                        scheduled_at=scheduled_at,
                        message="Accodata al worker: in attesa del turno o in corso.",
                        result={"ok": True, "event": "submitted"},
                    )
                elif event_code == EVENT_JOB_MAX_INSTANCES:
                    registry_repo.record_scheduler_event(
                        job_id,
                        status="missed",
                        scheduled_at=scheduled_at,
                        message="Esecuzione non avviata: istanza precedente ancora in corso.",
                    )
                elif getattr(event, "exception", None):
                    registry_repo.record_scheduler_event(
                        job_id,
                        status="failed",
                        scheduled_at=scheduled_at,
                        message="Esecuzione non completata.",
                        error_message=str(getattr(event, "exception", "")),
                    )
                elif getattr(event, "code", None) == EVENT_JOB_MISSED:
                    registry_repo.record_scheduler_event(
                        job_id,
                        status="missed",
                        scheduled_at=scheduled_at,
                        message="Esecuzione saltata dal worker.",
                    )
                else:
                    result = getattr(event, "retval", None)
                    result_payload = result if isinstance(result, dict) else {}
                    stato, dettaglio = esito_job_result(result_payload)
                    registry_repo.record_scheduler_event(
                        job_id,
                        status=stato,
                        scheduled_at=scheduled_at,
                        message=dettaglio or "Esecuzione completata dal worker.",
                        result=result_payload,
                        error_message=dettaglio if stato == "failed" else "",
                    )
            except Exception as exc:  # pragma: no cover - audit best effort
                logger.warning("[scheduler] Esito non registrato per %s: %s", job_id, exc)

        scheduler.add_listener(
            _record_scheduler_event,
            EVENT_JOB_SUBMITTED
            | EVENT_JOB_EXECUTED
            | EVENT_JOB_ERROR
            | EVENT_JOB_MISSED
            | EVENT_JOB_MAX_INSTANCES,
        )
        apply_scheduler_registry(scheduler, app, registry_repo)
    except Exception as exc:
        logger.warning("[scheduler] Registro pianificazioni non disponibile: %s", exc)

    try:
        # Lavori pesanti uno alla volta, dalle 21:30, in ordine di dipendenza (pct/scheduler_notturno/).
        from pct.scheduler_notturno import installa_sequenza_notturna

        installa_sequenza_notturna(scheduler, app, registry_repo)
    except Exception as exc:
        logger.error("[scheduler] Sequenza notturna non installata: %s", exc)

    try:
        # Dalle 08:00 alle 20:00 partono solo PEC, avvisi, calendari e richieste a mano (regola del 19/12/2026).
        from pct.scheduler_notturno.finestra_diurna import installa_finestra_diurna

        app.extensions["finestra_diurna"] = installa_finestra_diurna(scheduler)
    except Exception as exc:
        logger.error("[scheduler] Finestra diurna non installata: %s", exc)

    try:
        if registry_repo is not None:
            dispatch_requested_manual_runs(scheduler, app, registry_repo)
        from pct.scheduler_corsie import assegna_corsie

        logger.info("[scheduler] Corsie dei lavori: %s", assegna_corsie(scheduler))
    except Exception as exc:
        logger.error("[scheduler] Corsie dei lavori non assegnate: %s", exc)
    scheduler.start()
    # Salva il riferimento nell'app per consentire il reschedule dinamico
    app.config["PCT_SCHEDULER"] = scheduler
    from pct.scheduler_notturno import finestra_diurna as _finestra_diurna

    # Il recupero del piano dopo un riavvio è un precalcolo: di giorno parte solo se l'avvocato lo ha ammesso
    # (IUSENTRA_FINESTRA_DIURNA_AMMESSI_EXTRA=daily_plan_startup_recovery) o lo chiede a mano dalla console.
    _recupero_piano_consentito = (
        not _finestra_diurna.in_finestra(_scheduler_rome_now(app))
        or _finestra_diurna.ammesso_di_giorno("daily_plan_startup_recovery")
    )
    if (
        _recupero_piano_consentito
        and _daily_plan_regular_recovery_due()
        and _daily_plan_enabled()
        and _daily_plan_scheduled_runs_enabled()
        and _daily_plan_registry_recovery_enabled()
        and _daily_plan_recovery_first_attempt_today()
    ):
        try:
            scheduler.add_job(
                _daily_plan_startup_recovery,
                trigger="date",
                run_date=_scheduler_rome_now(app),
                id="daily_plan_startup_recovery",
                replace_existing=True,
                max_instances=1,
            )
        except Exception as exc:
            logger.warning(
                "[scheduler] Recupero automatico piano del giorno non pianificato: %s",
                exc,
            )
    logger.info("[scheduler] Avviato - backup alle %s, promemoria WhatsApp agli orari degli studi.", ora_backup)
    return scheduler
