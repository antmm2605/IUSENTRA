"""Finestra diurna dello studio: dalle 08:00 alle 20:00 (Europe/Rome) lavorano solo le PEC e ciò che ne consegue.

Regola dell'avvocato del 19/12/2026, uguale sul PC e in produzione: «dalle 08.00 alle 20.00 non ci deve essere
nessuna lettura, solo le PEC e quello che consegue dalla stessa lettura della PEC; tutti gli altri lavori devono
essere notturni». Misura dello stesso giorno sull'8080 (ore 19:20): il processo delle pianificazioni usava il 108%
di CPU e 7,3 GB di RAM per letture, riletture, fonti e precalcoli, e l'avvocato non riusciva a provare nulla.

Come funziona:

* ``LAVORI_AMMESSI_DI_GIORNO`` è l'elenco esplicito dei lavori che partono anche di giorno, ciascuno con il motivo;
* ogni altro lavoro riceve ``SoloFuoriFinestra``: l'orario resta il suo, ma un giro che cadrebbe nella finestra non
  parte. Un lavoro frequente riprende al primo giro utile dopo le 20:00; un lavoro a orario fisso di giorno (per
  esempio le 13:30) si recupera una volta la sera, dalle 20:00, sfasato per non partire insieme agli altri;
* i lavori chiesti a mano dalla console («Esegui», «Riprova errori», «Aggiorna») sono lavori ``manual_…`` con data
  propria: non passano da qui e restano possibili a qualsiasi ora;
* la sequenza notturna (``pct/scheduler_notturno``) chiama le funzioni dei lavori, non i loro orari: resta com'è.

Configurazione (solo variabili, nessuna differenza di codice fra PC e server):

* ``IUSENTRA_FINESTRA_DIURNA=08:00-20:00``; ``off`` spegne la regola;
* ``IUSENTRA_FINESTRA_DIURNA_FINE_SETTIMANA=1`` e ``IUSENTRA_FINESTRA_DIURNA_FESTIVI=1``: la regola vale anche il
  sabato, la domenica e nei festivi (predefinito). Con ``0`` in quei giorni i lavori seguono i loro orari;
* ``IUSENTRA_FINESTRA_DIURNA_AMMESSI_EXTRA=lavoro1,lavoro2``: altri lavori ammessi di giorno, per decisione dell'avvocato.
"""

from __future__ import annotations

import logging
import os
import zlib
from datetime import date, datetime, time, timedelta
from typing import Any

from apscheduler.triggers.base import BaseTrigger

from pct.scheduler_notturno.finestra import ROME_TZ

logger = logging.getLogger(__name__)

PREDEFINITA = "08:00-20:00"
DIURNO, NOTTURNO = "diurno", "notturno"
# Un lavoro che ha un giro entro un'ora dalla fine della finestra riprende da solo: non serve un recupero apposito.
RIPRESA_SPONTANEA = timedelta(hours=1)
# I recuperi serali partono sfasati (minuti dopo la fine della finestra), prima della sequenza notturna delle 21:30.
SFASAMENTO_MASSIMO_MINUTI = 45
TOLLERANZA_RECUPERO_SECONDI = 3600

LAVORI_AMMESSI_DI_GIORNO: dict[str, str] = {
    "battito_scheduler": "Battito del processo delle pianificazioni: senza, il guardiano lo riavvia.",
    "scheduler_registry_reload": "Prende in carico le richieste a mano dell'avvocato e le letture nate da una PEC o da una sua azione.",
    "mailbox_sync_runtime": "Sincronizzazione delle caselle PEC ed email.",
    "poll_pec_cancelleria": "Sincronizzazione delle PEC di cancelleria.",
    "pec_audit_pipeline_workers": "Pipeline delle PEC: classificazione, collegamento al fascicolo, allegati, scadenze e udienze nate dalla PEC.",
    "polling_esiti_deposito": "Esiti dei depositi telematici: arrivano con le ricevute PEC.",
    "legal_notification_relata_presidio": "Notifiche e relate nate dalle PEC dei fascicoli.",
    "pec_audit_digest_daily": "Avviso riassuntivo delle PEC del giorno.",
    "agenda_scadenziario_notifications": "Notifiche e promemoria di agenda e scadenze.",
    "wa_reminder": "Promemoria degli appuntamenti ai clienti.",
    "calendar_sync_hourly": "Sincronizzazione dei calendari.",
    "calendar_sync_engine_polling": "Sincronizzazione dei calendari collegati.",
    "calendar_sync_engine_webcal": "Sincronizzazione dei calendari WebCal.",
    "calendar_sync_engine_retry": "Nuovo tentativo delle sincronizzazioni dei calendari non riuscite.",
    "daily_plan_incremental_refresh": "Di giorno prende solo le richieste «Aggiorna» del piano fatte a mano dall'avvocato; il ricalcolo automatico è notturno.",
    "fascicoli_list_projection": "Elenco dei fascicoli: mostra subito le modifiche dell'avvocato. A evento: lavora solo quando un archivio cambia.",
    "receipt_query_projection": "Elenco delle ricevute PEC e dei depositi. A evento: lavora solo quando un archivio cambia.",
}

_LETTURE = "Lettura o rilettura dei documenti: solo di notte."
_FONTI = "Acquisizione di fonti ufficiali: solo di notte."
_PRECALCOLO = "Precalcolo: solo di notte; di giorno resta il risultato della notte e l'avvio a mano."
_MANUTENZIONE = "Backup, controlli e manutenzione: solo di notte."
_AI = "Lavoro dell'AI locale su indici e catalogo: solo di notte, la scheda video resta a Lex."

MOTIVI_NOTTURNI: dict[str, str] = {
    **dict.fromkeys((
        "archivio_letture_automatico", "letture_recupero_completo", "pec_fascicolo_documenti_recupero",
        "notifiche_pec_storiche_registro", "fascicoli_document_economic_presidio", "lex_sentenza_economia_auto",
        "collaudo_lettore", "collaudo_catena", "guardiano_catena_notturno", "profili_procedurali_riconvalida",
        "conoscenza_schede_riconvalida",
    ), _LETTURE),
    **dict.fromkeys((
        "legal_official_archives_daily", "legal_monitor_daily", "legal_monitor_pst", "notiziario_fonti_ufficiali",
        "gazzetta_ufficiale_sommari", "giustizia_amministrativa_testi", "prassi_agenzia_entrate_inps",
        "legal_sources_daily_check", "legal_updates_batch", "giurisprudenza_alimentazione_continua",
        "cassazione_sentenzeweb_nightly", "corte_costituzionale_opendata_weekly", "mediazione_sources_refresh",
        "sync_tabelle_normative_daily", "sync_uffici", "pst_certificati_cifratura_weekly",
        "patrocinio_adeguamento_bimestrale", "sync_polisweb_registri",
    ), _FONTI),
    **dict.fromkeys((
        "pannelli_pronti_ricalcolo", "bozze_passi_preparazione", "workspace_intelligence_snapshot",
        "studio_daily_operational_plan", "daily_plan_startup_recovery",
        "aggiorna_scadute", "aggiorna_parcelle_scadute", "time_tracking_passivo",
    ), _PRECALCOLO),
    **dict.fromkeys((
        "backup_giornaliero", "backup_pianificato_studi", "operational_backup_nightly", "operational_crash_morning",
        "operational_crash_midday", "operational_crash_evening", "utf8_integrity_nightly",
        "censimento_spazio_notturno", "integrita_documenti_nightly",
    ), _MANUTENZIONE),
    **dict.fromkeys((
        "catalogo_seconda_lettura_lex", "embeddinggemma2_initial_normattiva", "rag_rispezzatura_notturna",
        "local_ai_maintenance", "lex_operational_agents_nightly", "lex_autonomous_learning_nightly",
        "lex_dataset_nightly",
    ), _AI),
    "sequenza_notturna": "Sequenza notturna dei lavori pesanti: parte dalle 21:30.",
}

# Lavori tecnici che non compaiono nel registro delle pianificazioni: la console li elenca a parte.
LAVORI_TECNICI: dict[str, str] = {
    "battito_scheduler": "Battito del processo delle pianificazioni",
    "scheduler_registry_reload": "Richieste a mano e letture nate dalle PEC",
    "fascicoli_list_projection": "Aggiornamento dell'elenco dei fascicoli",
    "receipt_query_projection": "Aggiornamento dell'elenco delle ricevute",
    "catalogo_seconda_lettura_lex": "Seconda lettura del catalogo con Lex",
    "sequenza_notturna": "Sequenza notturna dei lavori pesanti",
    "daily_plan_startup_recovery": "Recupero del piano del giorno dopo un riavvio",
}


def _spento(valore: str) -> bool:
    return valore.strip().lower() in {"0", "off", "no", "false", "spenta", "spento"}


def _vero(nome: str, predefinito: bool = True) -> bool:
    valore = os.getenv(nome)
    if valore is None or not valore.strip():
        return predefinito
    return not _spento(valore)


def orari() -> tuple[time, time] | None:
    """Inizio e fine della finestra; ``None`` se la regola è spenta. Un valore illeggibile vale la finestra predefinita."""
    grezzo = (os.getenv("IUSENTRA_FINESTRA_DIURNA") or PREDEFINITA).strip()
    if _spento(grezzo):
        return None
    for candidato in (grezzo, PREDEFINITA):
        try:
            dalle, alle = candidato.split("-", 1)
            inizio = time(*(int(parte) for parte in dalle.strip().split(":", 1)))
            fine = time(*(int(parte) for parte in alle.strip().split(":", 1)))
        except (TypeError, ValueError):
            logger.warning("[finestra diurna] Valore non leggibile «%s»: uso %s.", candidato, PREDEFINITA)
            continue
        if inizio < fine:
            return inizio, fine
        logger.warning("[finestra diurna] La finestra deve finire dopo l'inizio («%s»): uso %s.", candidato, PREDEFINITA)
    return None


def attiva() -> bool:
    return orari() is not None


def adesso() -> datetime:
    return datetime.now(ROME_TZ)


def _rome(momento: datetime) -> datetime:
    return momento.replace(tzinfo=ROME_TZ) if momento.tzinfo is None else momento.astimezone(ROME_TZ)


def _giorno_con_regola(giorno: date) -> bool:
    if giorno.weekday() >= 5 and not _vero("IUSENTRA_FINESTRA_DIURNA_FINE_SETTIMANA"):
        return False
    if not _vero("IUSENTRA_FINESTRA_DIURNA_FESTIVI"):
        from pct.scadenziario import festività_italiane

        if giorno in festività_italiane(giorno.year):
            return False
    return True


def in_finestra(momento: datetime | None = None) -> bool:
    """Vero dalle 08:00 comprese alle 20:00 escluse, ora di Roma, nei giorni in cui la regola vale."""
    limiti = orari()
    if limiti is None:
        return False
    m = _rome(momento or adesso())
    return limiti[0] <= m.time() < limiti[1] and _giorno_con_regola(m.date())


def fine_della_finestra(momento: datetime) -> datetime:
    """Le 20:00 (ora di Roma) del giorno di ``momento``."""
    limiti = orari() or (time(8, 0), time(20, 0))
    return datetime.combine(_rome(momento).date(), limiti[1], tzinfo=ROME_TZ)


def inizio_della_finestra(momento: datetime) -> datetime:
    limiti = orari() or (time(8, 0), time(20, 0))
    return datetime.combine(_rome(momento).date(), limiti[0], tzinfo=ROME_TZ)


def _ammessi_extra() -> frozenset[str]:
    return frozenset(v.strip() for v in (os.getenv("IUSENTRA_FINESTRA_DIURNA_AMMESSI_EXTRA") or "").split(",") if v.strip())


def _lavoro_base(job_id: str) -> str:
    lavoro = str(job_id or "")
    if lavoro.startswith("manual_"):
        lavoro = lavoro[len("manual_"):].rsplit("_", 1)[0]
    return lavoro


def ammesso_di_giorno(job_id: str) -> bool:
    lavoro = _lavoro_base(job_id)
    return lavoro in LAVORI_AMMESSI_DI_GIORNO or lavoro in _ammessi_extra()


def classifica(job_id: str) -> dict[str, str]:
    """Fascia del lavoro («diurno» o «notturno»), etichetta per la console e motivo."""
    lavoro = _lavoro_base(job_id)
    if lavoro in LAVORI_AMMESSI_DI_GIORNO:
        return {"fascia": DIURNO, "etichetta": "Anche di giorno", "motivo": LAVORI_AMMESSI_DI_GIORNO[lavoro]}
    if lavoro in _ammessi_extra():
        return {"fascia": DIURNO, "etichetta": "Anche di giorno",
                "motivo": "Ammesso di giorno dalla configurazione (IUSENTRA_FINESTRA_DIURNA_AMMESSI_EXTRA)."}
    if lavoro.startswith("legal_source_"):
        motivo = _FONTI
    elif lavoro.startswith("agent_"):
        motivo = "Agente delegato: controlli sugli archivi dello studio, solo di notte."
    else:
        motivo = MOTIVI_NOTTURNI.get(lavoro, "Non è nell'elenco dei lavori ammessi di giorno: parte solo di notte.")
    return {"fascia": NOTTURNO, "etichetta": "Solo di notte", "motivo": motivo}


def sfasamento_recupero(job_id: str) -> timedelta:
    """Minuti dopo la fine della finestra a cui parte il recupero serale del lavoro (sempre gli stessi per lavoro)."""
    return timedelta(minutes=zlib.crc32(str(job_id).encode("utf-8")) % (SFASAMENTO_MASSIMO_MINUTI + 1))


class SoloFuoriFinestra(BaseTrigger):
    """Orario di un lavoro notturno: quello originale, senza i giri che cadono nella finestra diurna."""

    def __init__(self, orario: BaseTrigger, job_id: str) -> None:
        self.orario = orario.orario if isinstance(orario, SoloFuoriFinestra) else orario
        self.job_id = str(job_id)

    def _primo_dopo(self, fine: datetime) -> datetime | None:
        return self.orario.get_next_fire_time(None, fine)

    def recupero_serale(self, giro: datetime) -> bool:
        """Il giro caduto nella finestra va recuperato la sera: dopo le 20:00 il lavoro non ha un giro entro un'ora."""
        fine = fine_della_finestra(giro)
        dopo = self._primo_dopo(fine)
        return dopo is None or dopo - fine > RIPRESA_SPONTANEA or in_finestra(dopo)

    def get_next_fire_time(self, previous_fire_time: datetime | None, now: datetime) -> datetime | None:
        giro = self.orario.get_next_fire_time(previous_fire_time, now)
        if previous_fire_time is None and giro is not None and in_finestra(now):
            # Processo riavviato di giorno: un giro a orario fisso già caduto oggi nella finestra si recupera stasera.
            perso = self.orario.get_next_fire_time(None, inizio_della_finestra(now))
            if perso is not None and perso <= now and self.recupero_serale(perso):
                return fine_della_finestra(now) + sfasamento_recupero(self.job_id)
        for _ in range(8):  # al massimo qualche giorno di seguito, mai un ciclo senza fine
            if giro is None or not in_finestra(giro):
                return giro
            fine = fine_della_finestra(giro)
            if self.recupero_serale(giro):
                return fine + sfasamento_recupero(self.job_id)
            giro = self._primo_dopo(fine)
        return giro

    def __getattr__(self, nome: str) -> Any:
        # Chi legge i campi dell'orario (console, test) trova quelli dell'orario originale.
        if nome in {"orario", "job_id"}:
            raise AttributeError(nome)
        return getattr(self.orario, nome)

    def __str__(self) -> str:
        return str(self.orario)

    def __repr__(self) -> str:
        return f"<SoloFuoriFinestra {self.job_id}: {self.orario!r}>"


def orario_per_lavoro(job_id: str, orario: Any) -> Any:
    """L'orario da dare allo scheduler: invariato per i lavori diurni e a regola spenta, filtrato per i notturni."""
    if orario is None or not attiva() or str(job_id).startswith("manual_") or ammesso_di_giorno(job_id):
        return orario.orario if isinstance(orario, SoloFuoriFinestra) else orario
    from apscheduler.triggers.date import DateTrigger

    if isinstance(orario, (SoloFuoriFinestra, DateTrigger)):
        return orario  # un avvio a data fissa è una richiesta puntuale, non un orario ricorrente
    return SoloFuoriFinestra(orario, job_id)


def installa_finestra_diurna(scheduler: Any) -> dict[str, Any]:
    """Da chiamare dopo aver registrato tutti i lavori: filtra gli orari dei lavori notturni."""
    limiti = orari()
    if limiti is None:
        logger.info("[finestra diurna] Regola spenta (IUSENTRA_FINESTRA_DIURNA=off): i lavori seguono i loro orari.")
        return {"attiva": False, "notturni": [], "diurni": []}
    notturni, diurni = [], []
    riferimento = datetime.combine(adesso().date(), limiti[0], tzinfo=ROME_TZ) + timedelta(hours=1)
    for job in list(scheduler.get_jobs()):
        nuovo = orario_per_lavoro(job.id, job.trigger)
        if not isinstance(nuovo, SoloFuoriFinestra):
            diurni.append(job.id)
            continue
        modifiche: dict[str, Any] = {} if job.trigger is nuovo else {"trigger": nuovo}
        tolleranza = getattr(job, "misfire_grace_time", 300)
        if nuovo.recupero_serale(riferimento) and tolleranza is not None and tolleranza < TOLLERANZA_RECUPERO_SECONDI:
            # Il recupero serale aspetta il proprio turno nella corsia: non va scartato dopo cinque minuti.
            modifiche["misfire_grace_time"] = TOLLERANZA_RECUPERO_SECONDI
        if modifiche:
            scheduler.modify_job(job.id, **modifiche)
        notturni.append(job.id)
    logger.info("[finestra diurna] %s-%s: %d lavori solo di notte, %d anche di giorno (%s).",
                limiti[0].strftime("%H:%M"), limiti[1].strftime("%H:%M"), len(notturni), len(diurni),
                ", ".join(sorted(diurni)))
    return {"attiva": True, "notturni": sorted(notturni), "diurni": sorted(diurni)}


def stato_per_console(momento: datetime | None = None) -> dict[str, Any]:
    limiti = orari()
    ora = _rome(momento or adesso())
    if limiti is None:
        return {"attiva": False, "testo": "Regola spenta: i lavori seguono i loro orari a qualsiasi ora.",
                "tecnici": [{"lavoro": k, "nome": v, **classifica(k)} for k, v in LAVORI_TECNICI.items()]}
    giorni = []
    if not _vero("IUSENTRA_FINESTRA_DIURNA_FINE_SETTIMANA"):
        giorni.append("sabato e domenica")
    if not _vero("IUSENTRA_FINESTRA_DIURNA_FESTIVI"):
        giorni.append("festivi")
    return {
        "attiva": True,
        "inizio": limiti[0].strftime("%H:%M"),
        "fine": limiti[1].strftime("%H:%M"),
        "giorni": "tutti i giorni" if not giorni else "tutti i giorni tranne " + " e ".join(giorni),
        "adesso_diurno": in_finestra(ora),
        "testo": ("Adesso è giorno: lavorano solo le PEC, gli avvisi, i calendari e ciò che l'avvocato chiede a mano."
                  if in_finestra(ora) else "Adesso è notte: i lavori pesanti possono partire."),
        "ammessi_extra": sorted(_ammessi_extra()),
        "tecnici": [{"lavoro": k, "nome": v, **classifica(k)} for k, v in LAVORI_TECNICI.items()],
    }
