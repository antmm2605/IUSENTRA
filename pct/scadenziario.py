"""Motore scadenziario con calcolo legale e operativo."""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from pct.formatting import format_date_it
from pct.ora_italiana import ROME_TZ, oggi_roma
from pct.termini_mesi import scadenza_a_mesi
from pct.termini_processuali import ANNO_INIZIO_FESTA_SAN_FRANCESCO


def _adesso_roma() -> datetime:
    """Ora corrente italiana (Europe/Rome) senza fuso: stesso formato ISO dei dati già salvati."""

    return datetime.now(ROME_TZ).replace(tzinfo=None, microsecond=0)


class TipoTermine(str, Enum):
    UDIENZA = "UDIENZA"
    DEPOSITO_MEMORIA = "DEPOSITO_MEMORIA"
    DEPOSITO_ATTO = "DEPOSITO_ATTO"
    NOTIFICA = "NOTIFICA"
    IMPUGNAZIONE = "IMPUGNAZIONE"
    RISPOSTA_ECCEZIONE = "RISPOSTA_ECCEZIONE"
    PAGAMENTO = "PAGAMENTO"
    PRESCRIZIONE = "PRESCRIZIONE"
    DECADENZA = "DECADENZA"
    ADEMPIMENTO = "ADEMPIMENTO"
    TERMINE_PERENTORIO = "TERMINE_PERENTORIO"
    TERMINE_ORDINATORIO = "TERMINE_ORDINATORIO"
    ALTRO = "ALTRO"


class PrioritaTermine(str, Enum):
    CRITICA = "CRITICA"
    ALTA = "ALTA"
    MEDIA = "MEDIA"
    BASSA = "BASSA"


class StatoTermine(str, Enum):
    # BOZZA: proposta automatica letta da un provvedimento (es. PEC di cancelleria)
    # in attesa di conferma professionale. Esclusa dai conteggi operativi
    # (tutte(solo_aperte=True)) finche' l'avvocato non la conferma.
    BOZZA = "BOZZA"
    APERTO = "APERTO"
    COMPLETATO = "COMPLETATO"
    ANNULLATO = "ANNULLATO"
    SCADUTO = "SCADUTO"


class UnitaTermine(str, Enum):
    ORE = "hours"
    GIORNI = "days"
    MESI = "months"
    ANNI = "years"


class ModalitaOperativa(str, Enum):
    APERTO = "open"
    CHIUSO = "closed"
    SOLO_URGENTI = "urgent_only"
    ORARI_LIMITATI = "limited_hours"


class AmbitoCalendario(str, Enum):
    NAZIONALE = "national"
    UFFICIO = "judicial_office"
    STUDIO = "studio"
    PROCEDURALE = "procedural"


class TipoRegolaCalendario(str, Enum):
    FESTIVITA_FISSA = "fixed_holiday"
    FESTIVITA_MOBILE = "movable_holiday"
    PATRONO = "patron_holiday"
    CHIUSURA_RANGE = "range_closure"
    SOSPENSIONE_PROCEDURALE = "procedural_suspension"
    OSSERVANZA = "observance"


OFFICE_MODE_LABELS: Dict[str, str] = {
    ModalitaOperativa.APERTO.value: "Aperto",
    ModalitaOperativa.CHIUSO.value: "Chiuso",
    ModalitaOperativa.SOLO_URGENTI.value: "Solo atti urgenti",
    ModalitaOperativa.ORARI_LIMITATI.value: "Orari limitati",
}


SOURCE_EVENT_TYPE_LABELS: Dict[str, str] = {
    "evento": "Evento generatore",
    "notifica": "Notifica",
    "deposito": "Deposito",
    "deposito_sentenza": "Deposito della sentenza",
    "udienza": "Udienza",
    "comunicazione": "Comunicazione",
    "documento_fascicolo": "Documento notificato nel fascicolo",
    "legal_notification_presidio": "Presidio notifica",
    "sentenza_da_valutare_per_notifica": "Sentenza da valutare per la notifica",
    "provvedimento_da_esaminare": "Provvedimento giudiziario da esaminare",
    "comunicazione_cancelleria": "Comunicazione di cancelleria",
    "cancelleria_comunicazione": "Comunicazione di cancelleria",
    "pec_da_classificare": "PEC da classificare",
    "ricevuta_accettazione_da_presidiare": "Ricevuta di accettazione PEC",
}


def _calcola_pasqua(anno: int) -> date:
    a = anno % 19
    b = anno // 100
    c = anno % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    weekday_shift = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * weekday_shift) // 451
    mese = (h + weekday_shift - 7 * m + 114) // 31
    giorno = ((h + weekday_shift - 7 * m + 114) % 31) + 1
    return date(anno, mese, giorno)


def festività_italiane(anno: int) -> List[date]:
    pasqua = _calcola_pasqua(anno)
    feste = [
        date(anno, 1, 1),
        date(anno, 1, 6),
        pasqua,
        pasqua + timedelta(days=1),
        date(anno, 4, 25),
        date(anno, 5, 1),
        date(anno, 6, 2),
        date(anno, 8, 15),
        date(anno, 11, 1),
        date(anno, 12, 8),
        date(anno, 12, 25),
        date(anno, 12, 26),
    ]
    if anno >= ANNO_INIZIO_FESTA_SAN_FRANCESCO:
        # 4 ottobre, San Francesco d'Assisi: festività nazionale dal 2026
        # (L. 8 ottobre 2025, n. 151, G.U. n. 236 del 10/10/2025, modifica
        # dell'art. 2 L. 260/1949). Stessa regola di termini_processuali.national_holidays.
        feste.append(date(anno, 10, 4))
    return feste


def _festività_cache(anni: range) -> set[date]:
    feste: set[date] = set()
    for anno in anni:
        feste.update(festività_italiane(anno))
    return feste


def è_giorno_lavorativo(d: date, sospensione_feriale: bool = True) -> bool:
    if d.weekday() >= 5:
        return False
    if d in _festività_cache(range(d.year - 1, d.year + 2)):
        return False
    if sospensione_feriale and d.month == 8:
        return False
    return True


def prossimo_giorno_lavorativo(d: date, sospensione_feriale: bool = True) -> date:
    while not è_giorno_lavorativo(d, sospensione_feriale):
        d += timedelta(days=1)
    return d


def _aggiungi_giorni_processuali(data_inizio: date, giorni: int, sospensione_feriale: bool = True, escludi_inizio: bool = True) -> date:
    if giorni <= 0:
        return data_inizio
    corrente = data_inizio + timedelta(days=1) if escludi_inizio else data_inizio
    contati = 0
    while True:
        if not (sospensione_feriale and corrente.month == 8):
            contati += 1
            if contati == giorni:
                return corrente
        corrente += timedelta(days=1)


def _aggiungi_giorni_lavorativi(data_inizio: date, giorni: int, sospensione_feriale: bool = True, escludi_inizio: bool = True) -> date:
    if giorni <= 0:
        return data_inizio
    corrente = data_inizio + timedelta(days=1) if escludi_inizio else data_inizio
    contati = 0
    while True:
        if è_giorno_lavorativo(corrente, sospensione_feriale):
            contati += 1
            if contati == giorni:
                return corrente
        corrente += timedelta(days=1)


def calcola_termine(data_inizio: date, giorni: int = 0, tipo: str = "continui", sospensione_feriale: bool = True, escludi_inizio: bool = True, mesi: int = 0, anni: int = 0) -> date:
    """Termine in avanti (art. 155 c.p.c.; L. 742/1969).

    ``tipo``: «continui» (default) esclude il giorno iniziale e conta i festivi (artt. 325, 641 c.p.c.);
    «liberi» esclude anche il giorno finale (termine libero: tra evento e atto devono restare N giorni interi);
    «lavorativi» conta solo i giorni non festivi. Termini a mesi o anni: calendario comune dalla decorrenza,
    differita al 31 agosto se l'evento cade nel periodo feriale (art. 1 L. 742/1969, ``pct.termini_mesi``).
    """
    d = data_inizio
    tipo_norm = (tipo or "continui").lower()
    if anni or mesi:
        d = scadenza_a_mesi(d, 12 * anni + mesi, sospensione=sospensione_feriale).scadenza
    if giorni:
        if tipo_norm == "lavorativi":
            d = _aggiungi_giorni_lavorativi(d, giorni, sospensione_feriale=sospensione_feriale, escludi_inizio=escludi_inizio)
        else:
            d = _aggiungi_giorni_processuali(d, giorni, sospensione_feriale=sospensione_feriale, escludi_inizio=escludi_inizio)
            if tipo_norm == "liberi":
                # Termine libero: escluso anche il dies ad quem, saltando i giorni sospesi.
                d = _aggiungi_giorni_processuali(d, 1, sospensione_feriale=sospensione_feriale)
    return prossimo_giorno_lavorativo(d, sospensione_feriale)


@dataclass
class RegolaCalendario:
    scope: str
    kind: str
    label: str
    entity_id: str | None = None
    code: str | None = None
    month_num: int | None = None
    day_num: int | None = None
    start_date: str | None = None
    end_date: str | None = None
    start_time: str | None = None
    end_time: str | None = None
    applies_to_legal_deadlines: bool = False
    applies_to_operational_deadlines: bool = False
    operating_mode: str = ModalitaOperativa.CHIUSO.value
    is_recurring: bool = True
    is_enabled: bool = True
    priority: int = 100
    source_url: str = ""
    verified_at: str = ""
    notes: str = ""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(data: Dict[str, Any]) -> "RegolaCalendario":
        payload = dict(data or {})
        return RegolaCalendario(**{k: v for k, v in payload.items() if k in RegolaCalendario.__dataclass_fields__})


@dataclass
class ProfiloTermine:
    code: str
    label: str
    unit: str
    quantity: int
    exclude_initial_day: bool = True
    extend_if_final_holiday: bool = True
    extend_if_final_saturday: bool = True
    apply_ferial_suspension: bool = True
    notes: str = ""
    # «ritroso»: il termine si conta all'indietro dall'evento (es. memorie art. 171-ter c.p.c., «almeno
    # quaranta giorni prima dell'udienza»); se l'ultimo giorno è sabato o festivo si anticipa (art. 155 c.p.c.).
    direzione: str = "avanti"
    # Termine «libero»: si esclude anche il giorno finale (dies ad quem). Per i termini «almeno N giorni
    # prima dell'udienza» (artt. 166, 171-ter, 473-bis.16 c.p.c.) si adotta la lettura PRUDENZIALE a giorni
    # liberi, la stessa dei modelli del motore termini_processuali: la data risulta anticipata di un giorno
    # e un deposito a quella data non è mai tardivo sotto nessuna delle letture in circolazione.
    termine_libero: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(data: Dict[str, Any]) -> "ProfiloTermine":
        payload = dict(data or {})
        return ProfiloTermine(**{k: v for k, v in payload.items() if k in ProfiloTermine.__dataclass_fields__})


@dataclass
class EsitoCalcoloScadenza:
    raw_due_at: str
    legal_due_at: str
    operational_due_at: str | None
    office_mode_on_legal_due_date: str
    trace: List[str]
    # Solo per i termini a ritroso «almeno N giorni prima»: legal_due_at è la data prudenziale a giorni liberi da
    # rispettare; qui la scadenza di legge secondo la lettura a giorni pieni (decisione dell'avvocato del 29/10/2026).
    scadenza_di_legge: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def nota_scadenza_di_legge(self) -> str:
        """Riga da mostrare all'avvocato accanto alla data prudenziale; vuota se le due letture coincidono."""
        if not self.scadenza_di_legge or self.scadenza_di_legge[:10] == self.legal_due_at[:10]:
            return ""
        prudenziale = date.fromisoformat(self.legal_due_at[:10]).strftime("%d/%m/%Y")
        legge = date.fromisoformat(self.scadenza_di_legge[:10]).strftime("%d/%m/%Y")
        return (f"Depositare entro il {prudenziale} (data prudenziale a giorni liberi). "
                f"Scadenza di legge secondo la lettura a giorni pieni: {legge}.")


PROFILI_TERMINE_BUILTIN: Dict[str, ProfiloTermine] = {
    "TERM_10_DAYS": ProfiloTermine("TERM_10_DAYS", "Termine 10 giorni", UnitaTermine.GIORNI.value, 10),
    "TERM_15_DAYS": ProfiloTermine("TERM_15_DAYS", "Termine 15 giorni", UnitaTermine.GIORNI.value, 15),
    "TERM_20_DAYS": ProfiloTermine("TERM_20_DAYS", "Termine 20 giorni", UnitaTermine.GIORNI.value, 20),
    "TERM_30_DAYS": ProfiloTermine("TERM_30_DAYS", "Termine 30 giorni", UnitaTermine.GIORNI.value, 30),
    "TERM_40_DAYS": ProfiloTermine("TERM_40_DAYS", "Termine 40 giorni", UnitaTermine.GIORNI.value, 40),
    "TERM_60_DAYS": ProfiloTermine("TERM_60_DAYS", "Termine 60 giorni", UnitaTermine.GIORNI.value, 60),
    "TERM_3_HOURS": ProfiloTermine("TERM_3_HOURS", "Termine 3 ore", UnitaTermine.ORE.value, 3, extend_if_final_saturday=False, apply_ferial_suspension=False),
    "TERM_1_MONTH": ProfiloTermine("TERM_1_MONTH", "Termine 1 mese", UnitaTermine.MESI.value, 1, exclude_initial_day=False),
    "TERM_6_MONTHS": ProfiloTermine("TERM_6_MONTHS", "Termine 6 mesi", UnitaTermine.MESI.value, 6, exclude_initial_day=False, apply_ferial_suspension=False),
    "TERM_6_MONTHS_FERIAL": ProfiloTermine("TERM_6_MONTHS_FERIAL", "Termine 6 mesi con sospensione feriale", UnitaTermine.MESI.value, 6, exclude_initial_day=False),
    "TERM_1_YEAR": ProfiloTermine("TERM_1_YEAR", "Termine 1 anno", UnitaTermine.ANNI.value, 1, exclude_initial_day=False, apply_ferial_suspension=False),
    "TERM_5_YEARS": ProfiloTermine("TERM_5_YEARS", "Termine 5 anni", UnitaTermine.ANNI.value, 5, exclude_initial_day=False, apply_ferial_suspension=False),
    "TERM_10_YEARS": ProfiloTermine("TERM_10_YEARS", "Termine 10 anni", UnitaTermine.ANNI.value, 10, exclude_initial_day=False, apply_ferial_suspension=False),
    # Prescrizione (art. 2963 c.c.): termine sostanziale a calendario comune, senza sospensione feriale;
    # se scade in giorno festivo e' prorogato al giorno seguente non festivo (comma 3), ma il sabato non e'
    # festivo: la proroga del sabato vale solo per gli atti processuali (art. 155, comma 5, c.p.c.).
    "PRESCR_5_YEARS": ProfiloTermine("PRESCR_5_YEARS", "Prescrizione 5 anni", UnitaTermine.ANNI.value, 5, exclude_initial_day=False, extend_if_final_saturday=False, apply_ferial_suspension=False),
    "PRESCR_10_YEARS": ProfiloTermine("PRESCR_10_YEARS", "Prescrizione 10 anni", UnitaTermine.ANNI.value, 10, exclude_initial_day=False, extend_if_final_saturday=False, apply_ferial_suspension=False),
    "TERM_30_DAYS_NO_FERIAL": ProfiloTermine("TERM_30_DAYS_NO_FERIAL", "Termine 30 giorni senza sospensione feriale", UnitaTermine.GIORNI.value, 30, apply_ferial_suspension=False),
    "TERM_40_DAYS_BEFORE": ProfiloTermine("TERM_40_DAYS_BEFORE", "Termine 40 giorni prima dell'evento", UnitaTermine.GIORNI.value, 40, direzione="ritroso", termine_libero=True),
    "TERM_20_DAYS_BEFORE": ProfiloTermine("TERM_20_DAYS_BEFORE", "Termine 20 giorni prima dell'evento", UnitaTermine.GIORNI.value, 20, direzione="ritroso", termine_libero=True),
    "TERM_10_DAYS_BEFORE": ProfiloTermine("TERM_10_DAYS_BEFORE", "Termine 10 giorni prima dell'evento", UnitaTermine.GIORNI.value, 10, direzione="ritroso", termine_libero=True),
    # Art. 189, primo comma, nn. 2 e 3, c.p.c. (D.Lgs. 149/2022): comparse conclusionali e memorie di replica
    # «non superiore a trenta / quindici giorni prima dell'udienza» di rimessione; stessa lettura prudenziale.
    "TERM_30_DAYS_BEFORE": ProfiloTermine("TERM_30_DAYS_BEFORE", "Termine 30 giorni prima dell'evento", UnitaTermine.GIORNI.value, 30, direzione="ritroso", termine_libero=True),
    "TERM_15_DAYS_BEFORE": ProfiloTermine("TERM_15_DAYS_BEFORE", "Termine 15 giorni prima dell'evento", UnitaTermine.GIORNI.value, 15, direzione="ritroso", termine_libero=True),
}


def profili_termine_builtin() -> Dict[str, Dict[str, Any]]:
    return {code: profilo.to_dict() for code, profilo in PROFILI_TERMINE_BUILTIN.items()}


def _profilo_custom(code: str, label: str, *, giorni: int = 0, mesi: int = 0, anni: int = 0, ore: int = 0, tipo: str = "continui", sospensione_feriale: bool = True) -> ProfiloTermine:
    # Art. 155 c.p.c.: nei termini a giorni il giorno iniziale si esclude sempre; «liberi» esclude anche il finale.
    if ore:
        return ProfiloTermine(code, label, UnitaTermine.ORE.value, ore, extend_if_final_saturday=False, apply_ferial_suspension=False)
    if mesi:
        return ProfiloTermine(code, label, UnitaTermine.MESI.value, mesi, exclude_initial_day=False, apply_ferial_suspension=sospensione_feriale)
    if anni:
        return ProfiloTermine(code, label, UnitaTermine.ANNI.value, anni, exclude_initial_day=False, apply_ferial_suspension=sospensione_feriale)
    return ProfiloTermine(code, label, UnitaTermine.GIORNI.value, max(giorni, 0), apply_ferial_suspension=sospensione_feriale, termine_libero=tipo == "liberi")


def _same_month_day(d: date, month: int, day: int) -> bool:
    return d.month == month and d.day == day


def _to_datetime(value: str | datetime | date) -> datetime:
    if isinstance(value, datetime):
        return value.replace(microsecond=0)
    if isinstance(value, date):
        return datetime.combine(value, time.min)
    text = str(value or "").strip()
    if not text:
        raise ValueError("Data/ora iniziale obbligatoria")
    if len(text) == 10:
        return datetime.combine(date.fromisoformat(text), time.min)
    return datetime.fromisoformat(text)


def _iso_dt(value: datetime) -> str:
    return value.replace(microsecond=0).isoformat()


def _entro_validita(rule: RegolaCalendario, giorno: date) -> bool:
    """Per le ricorrenze annuali, start_date/end_date (se valorizzate) delimitano gli anni di vigenza."""

    try:
        if rule.start_date and giorno < date.fromisoformat(str(rule.start_date)[:10]):
            return False
        if rule.end_date and giorno > date.fromisoformat(str(rule.end_date)[:10]):
            return False
    except ValueError:
        return True
    return True


def _matches_rule(rule: RegolaCalendario, when: datetime, channel: str) -> bool:
    if not rule.is_enabled:
        return False
    if channel == "legal" and not rule.applies_to_legal_deadlines:
        return False
    if channel == "operational" and not rule.applies_to_operational_deadlines:
        return False
    if rule.kind in {TipoRegolaCalendario.FESTIVITA_FISSA.value, TipoRegolaCalendario.PATRONO.value, TipoRegolaCalendario.OSSERVANZA.value}:
        if not _entro_validita(rule, when.date()):
            return False
        return bool(rule.month_num and rule.day_num and _same_month_day(when.date(), rule.month_num, rule.day_num))
    if rule.kind == TipoRegolaCalendario.FESTIVITA_MOBILE.value:
        return rule.code == "EASTER_MONDAY" and (_calcola_pasqua(when.year) + timedelta(days=1)) == when.date()
    if rule.kind == TipoRegolaCalendario.CHIUSURA_RANGE.value:
        return bool(rule.start_date and rule.end_date and date.fromisoformat(rule.start_date) <= when.date() <= date.fromisoformat(rule.end_date))
    if rule.kind == TipoRegolaCalendario.SOSPENSIONE_PROCEDURALE.value:
        return rule.code == "FERRIAL_AUGUST" and when.month == 8 and 1 <= when.day <= 31
    return False


def _matching_rules(when: datetime, rules: List[RegolaCalendario], channel: str) -> List[RegolaCalendario]:
    return [rule for rule in rules if _matches_rule(rule, when, channel)]


def _dominant_operating_mode(when: datetime, rules: List[RegolaCalendario], channel: str) -> str:
    matches = sorted([rule for rule in _matching_rules(when, rules, channel) if rule.operating_mode != ModalitaOperativa.APERTO.value], key=lambda rule: rule.priority)
    return matches[0].operating_mode if matches else ModalitaOperativa.APERTO.value


def _is_procedural_suspension_day(when: datetime, rules: List[RegolaCalendario]) -> bool:
    return any(rule.kind == TipoRegolaCalendario.SOSPENSIONE_PROCEDURALE.value and _matches_rule(rule, when, "legal") for rule in rules)


def _has_blocking_rule(when: datetime, rules: List[RegolaCalendario], channel: str) -> bool:
    for rule in rules:
        if rule.kind == TipoRegolaCalendario.SOSPENSIONE_PROCEDURALE.value:
            continue
        if _matches_rule(rule, when, channel) and rule.operating_mode != ModalitaOperativa.APERTO.value:
            return True
    return False



def _compute_raw_due(start_at: datetime, profile: ProfiloTermine, procedural_rules: List[RegolaCalendario], trace: List[str]) -> datetime:
    if profile.unit == UnitaTermine.ORE.value:
        cursor = start_at + timedelta(hours=1) if profile.exclude_initial_day else start_at
        if profile.exclude_initial_day:
            trace.append(f"Esclusa l'ora iniziale -> {_iso_dt(cursor)}")
        counted = 0
        while counted < profile.quantity:
            if not (profile.apply_ferial_suspension and _is_procedural_suspension_day(cursor, procedural_rules)):
                counted += 1
                if counted == profile.quantity:
                    trace.append(f"Ora utile n.{counted} -> {_iso_dt(cursor)}")
                    return cursor
            else:
                trace.append(f"Ora sospesa per periodo feriale -> {_iso_dt(cursor)}")
            cursor += timedelta(hours=1)
        return cursor
    if _a_ritroso(profile) and profile.unit != UnitaTermine.GIORNI.value:
        raise ValueError("Il calcolo a ritroso è previsto solo per i termini a giorni")
    if profile.unit == UnitaTermine.GIORNI.value:
        passo = timedelta(days=-1 if _a_ritroso(profile) else 1)
        cursor = start_at + passo if profile.exclude_initial_day else start_at
        if profile.exclude_initial_day:
            trace.append(f"Escluso il giorno iniziale -> {_iso_dt(cursor)}")
        counted = 0
        while counted < profile.quantity:
            if not (profile.apply_ferial_suspension and _is_procedural_suspension_day(cursor, procedural_rules)):
                counted += 1
                if counted == profile.quantity:
                    trace.append(f"Giorno utile n.{counted} -> {_iso_dt(cursor)}")
                    break
            else:
                trace.append(f"Giorno sospeso per periodo feriale -> {cursor.date().isoformat()}")
            cursor += passo
        if getattr(profile, "termine_libero", False):
            # Termine libero: escluso anche il giorno finale, saltando i giorni sospesi (come il motore).
            cursor += passo
            while profile.apply_ferial_suspension and _is_procedural_suspension_day(cursor, procedural_rules):
                cursor += passo
            trace.append(f"Termine libero: escluso anche il giorno finale -> {_iso_dt(cursor)}")
        return cursor
    # Mesi e anni (art. 155 c.p.c.): calendario comune dalla decorrenza; con la sospensione feriale la decorrenza
    # che cade nel periodo sospeso è differita alla sua fine (art. 1 L. 742/1969) e si aggiungono i giorni sospesi
    # attraversati dopo la decorrenza. Regola unica in pct.termini_mesi, qui con le regole di calendario dello studio.
    mesi = profile.quantity * (12 if profile.unit == UnitaTermine.ANNI.value else 1)
    esito = scadenza_a_mesi(
        start_at.date(), mesi, sospensione=profile.apply_ferial_suspension,
        sospeso=lambda giorno: _is_procedural_suspension_day(datetime.combine(giorno, start_at.time()), procedural_rules),
    )
    if esito.differita:
        trace.append(f"Decorrenza nel periodo feriale differita alla sua fine (art. 1 L. 742/1969) -> {esito.decorrenza.isoformat()}")
    trace.append(f"Scadenza base a calendario comune -> {_iso_dt(datetime.combine(esito.base, start_at.time()))}")
    due = datetime.combine(esito.scadenza, start_at.time())
    if esito.giorni_sospesi > 0:
        trace.append(f"Aggiunti {esito.giorni_sospesi} giorni di sospensione feriale -> {_iso_dt(due)}")
    return due


def _a_ritroso(profile: ProfiloTermine) -> bool:
    return str(getattr(profile, "direzione", "avanti") or "avanti") == "ritroso"


def _roll_forward_legal_due(raw_due: datetime, profile: ProfiloTermine, legal_rules: List[RegolaCalendario], trace: List[str]) -> datetime:
    due = raw_due
    if _a_ritroso(profile):
        # Termine a ritroso: lo spostamento non può superare l'evento, quindi si anticipa al giorno utile precedente.
        while True:
            holiday = _has_blocking_rule(due, legal_rules, "legal")
            blocked = (profile.extend_if_final_holiday and (due.weekday() == 6 or holiday)) or (profile.extend_if_final_saturday and due.weekday() == 5)
            if not blocked:
                return due
            trace.append(f"Anticipo dal {due.date().isoformat()} al giorno utile precedente (termine a ritroso)")
            due -= timedelta(days=1)
    while True:
        sunday = due.weekday() == 6
        saturday = due.weekday() == 5
        holiday = _has_blocking_rule(due, legal_rules, "legal")
        must_extend = (profile.extend_if_final_holiday and (sunday or holiday)) or (profile.extend_if_final_saturday and saturday)
        if not must_extend:
            return due
        trace.append(f"Proroga dal {due.date().isoformat()} al primo giorno successivo utile")
        due += timedelta(days=1)


def _is_operational_business_day(when: datetime, rules: List[RegolaCalendario]) -> bool:
    if when.weekday() >= 5:
        return False
    return not _has_blocking_rule(when, rules, "operational")


def _subtract_operational_business_days(from_date: datetime, business_days: int, operational_rules: List[RegolaCalendario], trace: List[str]) -> Optional[datetime]:
    if business_days <= 0:
        return None
    cursor = from_date
    remaining = business_days
    while remaining > 0:
        cursor -= timedelta(days=1)
        if _is_operational_business_day(cursor, operational_rules):
            remaining -= 1
            trace.append(f"Anticipo operativo: trovato giorno utile {cursor.date().isoformat()} ({remaining} residui)")
        else:
            trace.append(f"Anticipo operativo: saltato giorno non utile {cursor.date().isoformat()}")
    return cursor


def regole_calendario_nazionali(include_october_observance_blocking: bool = False) -> List[RegolaCalendario]:
    now_iso = _adesso_roma().isoformat(timespec="seconds")
    return [
        RegolaCalendario(id="nat_0101", scope=AmbitoCalendario.NAZIONALE.value, kind=TipoRegolaCalendario.FESTIVITA_FISSA.value, code="NEW_YEAR", label="Capodanno", month_num=1, day_num=1, applies_to_legal_deadlines=True, applies_to_operational_deadlines=True, operating_mode=ModalitaOperativa.CHIUSO.value, priority=10, verified_at=now_iso),
        RegolaCalendario(id="nat_0106", scope=AmbitoCalendario.NAZIONALE.value, kind=TipoRegolaCalendario.FESTIVITA_FISSA.value, code="EPIPHANY", label="Epifania", month_num=1, day_num=6, applies_to_legal_deadlines=True, applies_to_operational_deadlines=True, operating_mode=ModalitaOperativa.CHIUSO.value, priority=10, verified_at=now_iso),
        RegolaCalendario(id="nat_easter_monday", scope=AmbitoCalendario.NAZIONALE.value, kind=TipoRegolaCalendario.FESTIVITA_MOBILE.value, code="EASTER_MONDAY", label="Lunedi dell'Angelo", applies_to_legal_deadlines=True, applies_to_operational_deadlines=True, operating_mode=ModalitaOperativa.CHIUSO.value, priority=10, verified_at=now_iso),
        RegolaCalendario(id="nat_0425", scope=AmbitoCalendario.NAZIONALE.value, kind=TipoRegolaCalendario.FESTIVITA_FISSA.value, code="LIBERATION_DAY", label="Anniversario della Liberazione", month_num=4, day_num=25, applies_to_legal_deadlines=True, applies_to_operational_deadlines=True, operating_mode=ModalitaOperativa.CHIUSO.value, priority=10, verified_at=now_iso),
        RegolaCalendario(id="nat_0501", scope=AmbitoCalendario.NAZIONALE.value, kind=TipoRegolaCalendario.FESTIVITA_FISSA.value, code="LABOUR_DAY", label="Festa del Lavoro", month_num=5, day_num=1, applies_to_legal_deadlines=True, applies_to_operational_deadlines=True, operating_mode=ModalitaOperativa.CHIUSO.value, priority=10, verified_at=now_iso),
        RegolaCalendario(id="nat_0602", scope=AmbitoCalendario.NAZIONALE.value, kind=TipoRegolaCalendario.FESTIVITA_FISSA.value, code="REPUBLIC_DAY", label="Festa della Repubblica", month_num=6, day_num=2, applies_to_legal_deadlines=True, applies_to_operational_deadlines=True, operating_mode=ModalitaOperativa.CHIUSO.value, priority=10, verified_at=now_iso),
        RegolaCalendario(id="nat_0815", scope=AmbitoCalendario.NAZIONALE.value, kind=TipoRegolaCalendario.FESTIVITA_FISSA.value, code="FERRAGOSTO", label="Ferragosto", month_num=8, day_num=15, applies_to_legal_deadlines=True, applies_to_operational_deadlines=True, operating_mode=ModalitaOperativa.CHIUSO.value, priority=10, verified_at=now_iso),
        RegolaCalendario(id="nat_1101", scope=AmbitoCalendario.NAZIONALE.value, kind=TipoRegolaCalendario.FESTIVITA_FISSA.value, code="ALL_SAINTS", label="Ognissanti", month_num=11, day_num=1, applies_to_legal_deadlines=True, applies_to_operational_deadlines=True, operating_mode=ModalitaOperativa.CHIUSO.value, priority=10, verified_at=now_iso),
        RegolaCalendario(id="nat_1208", scope=AmbitoCalendario.NAZIONALE.value, kind=TipoRegolaCalendario.FESTIVITA_FISSA.value, code="IMMACULATE_CONCEPTION", label="Immacolata Concezione", month_num=12, day_num=8, applies_to_legal_deadlines=True, applies_to_operational_deadlines=True, operating_mode=ModalitaOperativa.CHIUSO.value, priority=10, verified_at=now_iso),
        RegolaCalendario(id="nat_1225", scope=AmbitoCalendario.NAZIONALE.value, kind=TipoRegolaCalendario.FESTIVITA_FISSA.value, code="CHRISTMAS", label="Natale", month_num=12, day_num=25, applies_to_legal_deadlines=True, applies_to_operational_deadlines=True, operating_mode=ModalitaOperativa.CHIUSO.value, priority=10, verified_at=now_iso),
        RegolaCalendario(id="nat_1226", scope=AmbitoCalendario.NAZIONALE.value, kind=TipoRegolaCalendario.FESTIVITA_FISSA.value, code="ST_STEPHEN", label="Santo Stefano", month_num=12, day_num=26, applies_to_legal_deadlines=True, applies_to_operational_deadlines=True, operating_mode=ModalitaOperativa.CHIUSO.value, priority=10, verified_at=now_iso),
        RegolaCalendario(id="proc_ferrial_august", scope=AmbitoCalendario.PROCEDURALE.value, kind=TipoRegolaCalendario.SOSPENSIONE_PROCEDURALE.value, code="FERRIAL_AUGUST", label="Sospensione feriale 1-31 agosto", applies_to_legal_deadlines=True, applies_to_operational_deadlines=False, operating_mode=ModalitaOperativa.CHIUSO.value, priority=5, verified_at=now_iso, notes="Sospensione del decorso dei termini ove applicabile."),
        # Dal 2026 il 4 ottobre (San Francesco d'Assisi) è festività nazionale a tutti gli effetti
        # (L. 8 ottobre 2025, n. 151, G.U. n. 236 del 10/10/2025, che modifica l'art. 2 L. 260/1949):
        # proroga i termini come le altre festività. Fino al 2025 resta la sola osservanza configurabile.
        RegolaCalendario(id="nat_1004", scope=AmbitoCalendario.NAZIONALE.value, kind=TipoRegolaCalendario.FESTIVITA_FISSA.value, code="ST_FRANCIS", label="San Francesco d'Assisi", month_num=10, day_num=4, start_date="2026-01-01", applies_to_legal_deadlines=True, applies_to_operational_deadlines=True, operating_mode=ModalitaOperativa.CHIUSO.value, priority=10, verified_at=now_iso, notes="Festività nazionale dal 2026: L. 8 ottobre 2025, n. 151."),
        RegolaCalendario(id="nat_1004_observance", scope=AmbitoCalendario.NAZIONALE.value, kind=TipoRegolaCalendario.OSSERVANZA.value, code="OCT_4_OBSERVANCE", label="4 ottobre - osservanza configurabile", month_num=10, day_num=4, end_date="2025-12-31", applies_to_legal_deadlines=include_october_observance_blocking, applies_to_operational_deadlines=include_october_observance_blocking, operating_mode=ModalitaOperativa.CHIUSO.value if include_october_observance_blocking else ModalitaOperativa.APERTO.value, priority=50, verified_at=now_iso, notes="Osservanza civile non bloccante di default fino al 2025; dal 2026 festività nazionale (L. 151/2025)."),
    ]


def regola_patrono_studio(studio_id: str, patron_name: str, patron_day: int, patron_month: int, source_url: str = "", verified_at: str = "") -> RegolaCalendario | None:
    if not patron_day or not patron_month:
        return None
    return RegolaCalendario(id=f"studio_patron_{studio_id}", scope=AmbitoCalendario.STUDIO.value, entity_id=studio_id, kind=TipoRegolaCalendario.PATRONO.value, code="STUDIO_PATRON", label=f"Santo patrono studio{f' - {patron_name}' if patron_name else ''}", month_num=patron_month, day_num=patron_day, applies_to_legal_deadlines=False, applies_to_operational_deadlines=True, operating_mode=ModalitaOperativa.CHIUSO.value, priority=20, source_url=source_url, verified_at=verified_at)


def regola_patrono_ufficio(office_id: str, patron_name: str, patron_day: int, patron_month: int, operating_mode: str = ModalitaOperativa.CHIUSO.value, source_url: str = "", verified_at: str = "") -> RegolaCalendario | None:
    if not patron_day or not patron_month:
        return None
    entity_id = str(office_id or "").strip() or "__manual_office__"
    return RegolaCalendario(id=f"office_patron_{entity_id}", scope=AmbitoCalendario.UFFICIO.value, entity_id=entity_id, kind=TipoRegolaCalendario.PATRONO.value, code="OFFICE_PATRON", label=f"Santo patrono ufficio{f' - {patron_name}' if patron_name else ''}", month_num=patron_month, day_num=patron_day, applies_to_legal_deadlines=operating_mode != ModalitaOperativa.APERTO.value, applies_to_operational_deadlines=True, operating_mode=operating_mode, priority=20, source_url=source_url, verified_at=verified_at)


def calcola_scadenza_avanzata(start_at: str | datetime | date, profile: ProfiloTermine, national_rules: Optional[List[RegolaCalendario]] = None, office_rules: Optional[List[RegolaCalendario]] = None, studio_rules: Optional[List[RegolaCalendario]] = None, procedural_rules: Optional[List[RegolaCalendario]] = None, operational_lead_business_days: int = 0) -> EsitoCalcoloScadenza:
    trace: List[str] = []
    start_dt = _to_datetime(start_at)
    national_rules = list(national_rules or [])
    office_rules = list(office_rules or [])
    studio_rules = list(studio_rules or [])
    procedural_rules = list(procedural_rules or [])
    raw_due = _compute_raw_due(start_dt, profile, procedural_rules, trace)
    legal_due = _roll_forward_legal_due(raw_due, profile, national_rules + office_rules, trace)
    scadenza_di_legge = ""
    if _a_ritroso(profile) and getattr(profile, "termine_libero", False):
        pieni = ProfiloTermine.from_dict({**profile.to_dict(), "termine_libero": False})
        legge = _roll_forward_legal_due(_compute_raw_due(start_dt, pieni, procedural_rules, []), pieni, national_rules + office_rules, [])
        scadenza_di_legge = _iso_dt(legge)
        trace.append(f"Scadenza di legge secondo la lettura a giorni pieni -> {_iso_dt(legge)}")
    operational_due = _subtract_operational_business_days(legal_due, operational_lead_business_days, national_rules + studio_rules, trace)
    return EsitoCalcoloScadenza(raw_due_at=_iso_dt(raw_due), legal_due_at=_iso_dt(legal_due), operational_due_at=_iso_dt(operational_due) if operational_due else None, office_mode_on_legal_due_date=_dominant_operating_mode(legal_due, office_rules, "legal"), trace=trace, scadenza_di_legge=scadenza_di_legge)


def riepilogo_operativo_scadenza(*, trace: Optional[List[str]] = None, operational_due_at: str | None = None, operational_lead_business_days: int = 0, october_observance_blocks: bool = False, office_patron_day: int = 0, office_patron_month: int = 0, office_operating_mode: str = ModalitaOperativa.APERTO.value) -> List[str]:
    voci: List[str] = []
    trace_items = [str(item or "").strip() for item in (trace or []) if str(item or "").strip()]
    if any("proroga" in item.lower() for item in trace_items):
        voci.append("La scadenza legale e stata prorogata al primo giorno utile.")
    if operational_due_at:
        if operational_lead_business_days > 0:
            unita = "giorno lavorativo" if operational_lead_business_days == 1 else "giorni lavorativi"
            voci.append(f"Preparazione interna anticipata di {operational_lead_business_days} {unita}.")
        else:
            voci.append("E' presente una scadenza operativa interna distinta da quella legale.")
    non_applicata = [item for item in trace_items if item.lower().startswith("sospensione feriale non applicata")]
    voci.extend(non_applicata)
    if any("feriale" in item.lower() for item in trace_items if item not in non_applicata):
        voci.append("Il calcolo ha intercettato la sospensione feriale dei termini.")
    if october_observance_blocks:
        voci.append("Il 4 ottobre e trattato come osservanza bloccante per questo termine.")
    if office_patron_day and office_patron_month and office_operating_mode and office_operating_mode != ModalitaOperativa.APERTO.value:
        voci.append(
            "Nel giorno del patrono l'ufficio e configurato come: "
            f"{OFFICE_MODE_LABELS.get(office_operating_mode, office_operating_mode).lower()}."
        )
    deduped: List[str] = []
    for voce in voci:
        if voce not in deduped:
            deduped.append(voce)
    return deduped


PRESET_TERMINI: Dict[str, Dict[str, Any]] = {
    "impugnazione_sentenza_civile": {"label": "Impugnazione sentenza civile", "giorni": 30, "tipo": "continui", "sospensione_feriale": True, "descrizione": "Art. 325 c.p.c. - 30 giorni dalla notifica della sentenza, con sospensione feriale se applicabile.", "profile_code": "TERM_30_DAYS", "source_event_type": "notifica", "operational_lead_business_days": 2},
    "appello_breve": {"label": "Appello (termine breve)", "giorni": 30, "tipo": "continui", "sospensione_feriale": True, "descrizione": "Art. 325 c.p.c. - 30 giorni dalla notifica della sentenza.", "profile_code": "TERM_30_DAYS", "source_event_type": "notifica", "operational_lead_business_days": 2},
    "appello_lungo": {"label": "Appello (termine lungo)", "mesi": 6, "tipo": "continui", "sospensione_feriale": True, "descrizione": "Art. 327 c.p.c. - 6 mesi dal deposito della sentenza, computati a mesi di calendario comune, più la sospensione feriale dal 1° al 31 agosto (L. 742/1969).", "profile_code": "TERM_6_MONTHS_FERIAL", "source_event_type": "deposito_sentenza", "operational_lead_business_days": 5},
    "cassazione_breve": {"label": "Ricorso in Cassazione (breve)", "giorni": 60, "tipo": "continui", "sospensione_feriale": True, "descrizione": "Art. 325 c.p.c. - 60 giorni dalla notifica.", "profile_code": "TERM_60_DAYS", "source_event_type": "notifica", "operational_lead_business_days": 3},
    "cassazione_lungo": {"label": "Ricorso in Cassazione (lungo)", "mesi": 6, "tipo": "continui", "sospensione_feriale": True, "descrizione": "Art. 327 c.p.c. - 6 mesi dal deposito, computati a mesi di calendario comune, più la sospensione feriale dal 1° al 31 agosto (L. 742/1969).", "profile_code": "TERM_6_MONTHS_FERIAL", "source_event_type": "deposito_sentenza", "operational_lead_business_days": 5},
    "opposizione_decreto_ingiuntivo": {"label": "Opposizione decreto ingiuntivo", "giorni": 40, "tipo": "continui", "sospensione_feriale": True, "descrizione": "Art. 641 c.p.c. - 40 giorni dalla notifica.", "profile_code": "TERM_40_DAYS", "source_event_type": "notifica", "operational_lead_business_days": 2},
    "memoria_ex_171_ter_n1": {"label": "Memoria art. 171-ter n. 1", "giorni": 40, "tipo": "continui", "sospensione_feriale": True, "descrizione": "Prima memoria del rito ordinario post-Cartabia: 40 giorni prima dell'udienza.", "profile_code": "TERM_40_DAYS_BEFORE", "direzione": "ritroso", "source_event_type": "udienza", "operational_lead_business_days": 2},
    "memoria_ex_171_ter_n2": {"label": "Memoria art. 171-ter n. 2", "giorni": 20, "tipo": "continui", "sospensione_feriale": True, "descrizione": "Seconda memoria del rito ordinario post-Cartabia: 20 giorni prima dell'udienza.", "profile_code": "TERM_20_DAYS_BEFORE", "direzione": "ritroso", "source_event_type": "udienza", "operational_lead_business_days": 2},
    "memoria_ex_171_ter_n3": {"label": "Memoria art. 171-ter n. 3", "giorni": 10, "tipo": "continui", "sospensione_feriale": True, "descrizione": "Terza memoria del rito ordinario post-Cartabia: 10 giorni prima dell'udienza.", "profile_code": "TERM_10_DAYS_BEFORE", "direzione": "ritroso", "source_event_type": "udienza", "operational_lead_business_days": 1},
    "memoria_ex_183_co6_n1": {"label": "Memoria art. 183 co. 6 n. 1 (rito previgente)", "giorni": 30, "tipo": "continui", "sospensione_feriale": True, "descrizione": "Preset legacy per fascicoli con rito previgente: 30 giorni.", "profile_code": "TERM_30_DAYS", "source_event_type": "udienza", "operational_lead_business_days": 2},
    "memoria_ex_183_co6_n2": {"label": "Memoria art. 183 co. 6 n. 2 (rito previgente)", "giorni": 30, "tipo": "continui", "sospensione_feriale": True, "descrizione": "Preset legacy per fascicoli con rito previgente: 30 giorni.", "profile_code": "TERM_30_DAYS", "source_event_type": "udienza", "operational_lead_business_days": 2},
    "memoria_ex_183_co6_n3": {"label": "Memoria art. 183 co. 6 n. 3 (rito previgente)", "giorni": 20, "tipo": "continui", "sospensione_feriale": True, "descrizione": "Preset legacy per fascicoli con rito previgente: 20 giorni.", "profile_code": "TERM_20_DAYS", "source_event_type": "udienza", "operational_lead_business_days": 2},
    # Art. 189 c.p.c. vigente (D.Lgs. 149/2022, procedimenti instaurati dal 28/02/2023): termini a ritroso dall'udienza
    # di rimessione della causa al collegio. L'art. 190 c.p.c. è abrogato e resta per i procedimenti pendenti al
    # 28/02/2023 (art. 35, comma 1, D.Lgs. 149/2022): i preset «rito previgente» contano in avanti come allora.
    "comparsa_conclusionale": {"label": "Comparsa conclusionale", "giorni": 30, "tipo": "continui", "sospensione_feriale": True, "descrizione": "Art. 189, primo comma, n. 2, c.p.c. - entro 30 giorni prima dell'udienza di rimessione al collegio (cause instaurate dal 28/02/2023).", "profile_code": "TERM_30_DAYS_BEFORE", "direzione": "ritroso", "source_event_type": "udienza", "operational_lead_business_days": 3},
    "memoria_replica": {"label": "Memoria di replica", "giorni": 15, "tipo": "continui", "sospensione_feriale": True, "descrizione": "Art. 189, primo comma, n. 3, c.p.c. - entro 15 giorni prima dell'udienza di rimessione al collegio (cause instaurate dal 28/02/2023).", "profile_code": "TERM_15_DAYS_BEFORE", "direzione": "ritroso", "source_event_type": "udienza", "operational_lead_business_days": 1},
    "comparsa_conclusionale_190": {"label": "Comparsa conclusionale (rito previgente)", "giorni": 60, "tipo": "continui", "sospensione_feriale": True, "descrizione": "Art. 190 c.p.c. nel testo anteriore al D.Lgs. 149/2022, abrogato: solo per i procedimenti pendenti al 28/02/2023 - 60 giorni dalla rimessione della causa al collegio.", "profile_code": "TERM_60_DAYS", "source_event_type": "udienza", "operational_lead_business_days": 3},
    "memoria_replica_190": {"label": "Memoria di replica (rito previgente)", "giorni": 20, "tipo": "continui", "sospensione_feriale": True, "descrizione": "Art. 190 c.p.c. nel testo anteriore al D.Lgs. 149/2022, abrogato: solo per i procedimenti pendenti al 28/02/2023 - 20 giorni dalla scadenza del termine per le comparse conclusionali.", "profile_code": "TERM_20_DAYS", "source_event_type": "deposito", "operational_lead_business_days": 1},
    "prescrizione_ordinaria": {"label": "Prescrizione ordinaria", "anni": 10, "tipo": "continui", "sospensione_feriale": False, "descrizione": "Art. 2946 c.c. - 10 anni, computati secondo il calendario comune; proroga solo se l'ultimo giorno è festivo, non di sabato (art. 2963 c.c.).", "profile_code": "PRESCR_10_YEARS", "source_event_type": "evento", "operational_lead_business_days": 30},
    "prescrizione_breve_5anni": {"label": "Prescrizione breve (5 anni)", "anni": 5, "tipo": "continui", "sospensione_feriale": False, "descrizione": "Art. 2948 c.c. - 5 anni, computati secondo il calendario comune; proroga solo se l'ultimo giorno è festivo, non di sabato (art. 2963 c.c.).", "profile_code": "PRESCR_5_YEARS", "source_event_type": "evento", "operational_lead_business_days": 30},
}


def profilo_da_preset(preset_key: str) -> ProfiloTermine:
    preset = PRESET_TERMINI.get(preset_key)
    if not preset:
        raise ValueError(f"Preset '{preset_key}' non trovato")
    code = preset.get("profile_code") or f"PRESET_{preset_key.upper()}"
    if code in PROFILI_TERMINE_BUILTIN:
        return PROFILI_TERMINE_BUILTIN[code]
    if preset.get("direzione") == "ritroso":
        raise ValueError(f"Preset '{preset_key}' a ritroso senza profilo dichiarato")
    return _profilo_custom(code=code, label=preset.get("label", preset_key), giorni=int(preset.get("giorni", 0) or 0), mesi=int(preset.get("mesi", 0) or 0), anni=int(preset.get("anni", 0) or 0), ore=int(preset.get("ore", 0) or 0), tipo=str(preset.get("tipo", "continui")), sospensione_feriale=bool(preset.get("sospensione_feriale", True)))


def _provenienza_da_valore(valore: Any) -> Dict[str, Any]:
    """Provenienza tollerante: dict, JSON testuale o assente (dati storici) -> dict."""

    if isinstance(valore, dict):
        return dict(valore)
    if isinstance(valore, str) and valore.strip():
        try:
            letto = json.loads(valore)
        except ValueError:
            return {}
        return letto if isinstance(letto, dict) else {}
    return {}


@dataclass
class Scadenza:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    id_fascicolo: str = ""
    id_appuntamento: str = ""
    tipo: TipoTermine = TipoTermine.ALTRO
    priorita: PrioritaTermine = PrioritaTermine.MEDIA
    stato: StatoTermine = StatoTermine.APERTO
    titolo: str = ""
    descrizione: str = ""
    data_decorrenza: str = ""
    data_scadenza: str = ""
    giorni_preavviso: List[int] = field(default_factory=lambda: [7, 3, 1])
    avvisi_inviati: List[int] = field(default_factory=list)
    id_utente_responsabile: str = ""
    note: str = ""
    creata_il: str = field(default_factory=lambda: _adesso_roma().isoformat(timespec="seconds"))
    completata_il: str = ""
    perentorio: bool = False
    source_event_type: str = ""
    source_event_at: str = ""
    deadline_profile_code: str = ""
    studio_id: str = "default-studio"
    judicial_office_id: str = ""
    judicial_office_name: str = ""
    judicial_office_type: str = ""
    judicial_office_city: str = ""
    judicial_office_patron_name: str = ""
    judicial_office_patron_day: int = 0
    judicial_office_patron_month: int = 0
    judicial_office_operating_mode: str = ModalitaOperativa.APERTO.value
    judicial_office_source_url: str = ""
    judicial_office_verified_at: str = ""
    raw_due_at: str = ""
    legal_due_at: str = ""
    operational_due_at: str = ""
    office_mode_on_legal_due_date: str = ModalitaOperativa.APERTO.value
    trace_json: str = "[]"
    operational_lead_business_days: int = 0
    october_observance_blocks: bool = False
    hearing_mode: str = ""
    hearing_mode_source: str = ""
    hearing_time: str = ""
    remote_hearing_detected: bool = False
    remote_hearing_mode: str = ""
    remote_hearing_url: str = ""
    remote_hearing_source: str = ""
    remote_hearing_verified: bool = False
    remote_hearing_integrity: str = ""
    remote_hearing_time: str = ""
    remote_hearing_platform: str = ""
    remote_hearing_meeting_id: str = ""
    remote_hearing_passcode: str = ""
    remote_hearing_access_info: str = ""
    remote_hearing_evidence_json: str = "[]"
    remote_hearing_pdf_required: bool = False
    # Evidenza della fonte per le date lette dai provvedimenti in ingresso:
    # il passaggio testuale citato verbatim, la sua etichetta, il documento
    # e il messaggio PEC di provenienza. Compilati dalla pipeline PEC.
    source_snippet: str = ""
    source_snippet_label: str = ""
    source_document_name: str = ""
    source_message_id: str = ""
    source_confidence: float = 0.0
    # Provenienza dei termini proposti dalla PEC (facoltativa, vuota per i dati storici):
    # versione e file del ruleset, parola chiave e passaggio riconosciuti, modello e
    # versione del motore, norma di riferimento, messaggio/documento di origine.
    provenienza: Dict[str, Any] = field(default_factory=dict)

    @property
    def data_scadenza_obj(self) -> Optional[date]:
        if self.data_scadenza:
            return date.fromisoformat(self.data_scadenza[:10])
        if self.legal_due_at:
            return date.fromisoformat(self.legal_due_at[:10])
        return None

    @property
    def e_presidio_notifica(self) -> bool:
        """Indica un'attività ricorrente di presidio, non un termine legale."""

        return self.source_event_type == "legal_notification_presidio"

    @property
    def data_calendario_obj(self) -> Optional[date]:
        """Data da rappresentare nel calendario operativo.

        Un presidio di notifica resta visibile ogni giorno finché è aperto: la
        sua presenza non attesta un termine di legge e non deve trasformarsi in
        una scadenza scaduta al cambio di data.
        """

        due_date = self.data_scadenza_obj
        if self.e_presidio_notifica and self.stato == StatoTermine.APERTO and due_date and due_date < oggi_roma():
            return oggi_roma()
        return due_date

    @property
    def giorni_alla_scadenza(self) -> Optional[int]:
        ds = self.data_calendario_obj
        return (ds - oggi_roma()).days if ds else None

    @property
    def raw_due_at_obj(self) -> Optional[datetime]:
        try:
            return _to_datetime(self.raw_due_at) if self.raw_due_at else None
        except Exception:
            return None

    @property
    def legal_due_at_obj(self) -> Optional[datetime]:
        try:
            return _to_datetime(self.legal_due_at) if self.legal_due_at else None
        except Exception:
            return None

    @property
    def operational_due_at_obj(self) -> Optional[datetime]:
        try:
            return _to_datetime(self.operational_due_at) if self.operational_due_at else None
        except Exception:
            return None

    @property
    def è_scaduta(self) -> bool:
        giorni = self.giorni_alla_scadenza
        return giorni is not None and giorni < 0 and self.stato == StatoTermine.APERTO

    @property
    def è_imminente(self, soglia: int = 7) -> bool:
        giorni = self.giorni_alla_scadenza
        return giorni is not None and 0 <= giorni <= soglia

    @property
    def trace(self) -> List[str]:
        try:
            payload = json.loads(self.trace_json or "[]")
            return payload if isinstance(payload, list) else []
        except Exception:
            return []

    @property
    def ha_calcolo_avanzato(self) -> bool:
        return bool(self.legal_due_at or self.deadline_profile_code or self.trace)

    @property
    def source_event_type_label(self) -> str:
        if not self.source_event_type:
            return "Evento origine"
        return SOURCE_EVENT_TYPE_LABELS.get(
            self.source_event_type,
            self.source_event_type.replace("_", " ").capitalize(),
        )

    @property
    def office_mode_label(self) -> str:
        return OFFICE_MODE_LABELS.get(
            self.office_mode_on_legal_due_date or ModalitaOperativa.APERTO.value,
            self.office_mode_on_legal_due_date or "Aperto",
        )

    @property
    def ha_proroga_finale(self) -> bool:
        return any("proroga" in item.lower() for item in self.trace)

    @property
    def ha_sospensione_feriale(self) -> bool:
        return any("feriale" in item.lower() for item in self.trace)

    @property
    def riepilogo_operativo(self) -> List[str]:
        return riepilogo_operativo_scadenza(
            trace=self.trace,
            operational_due_at=self.operational_due_at,
            operational_lead_business_days=self.operational_lead_business_days,
            october_observance_blocks=self.october_observance_blocks,
            office_patron_day=self.judicial_office_patron_day,
            office_patron_month=self.judicial_office_patron_month,
            office_operating_mode=self.judicial_office_operating_mode,
        )

    def _calcola_priorita(self) -> PrioritaTermine:
        """Priorità della scadenza.

        Un termine perentorio è sempre CRITICO: non si abbrevia né si proroga, nemmeno sull'accordo
        delle parti, e la sua inosservanza produce la decadenza, rimediabile solo con la rimessione in
        termini per causa non imputabile (artt. 152-153 c.p.c.). Fino al 10/11/2026 un termine
        perentorio fra 36 giorni risultava BASSA (collaudo dell'avvocato: note ex art. 127-ter
        c.p.c. «entro il termine perentorio del 16.12.2026», art. 631 c.p.c.). Gli altri termini
        seguono la distanza dalla scadenza.
        """
        giorni = self.giorni_alla_scadenza
        if giorni is None:
            return PrioritaTermine.CRITICA if self.perentorio else PrioritaTermine.BASSA
        if giorni <= 3 or self.perentorio:
            return PrioritaTermine.CRITICA
        if giorni <= 7:
            return PrioritaTermine.ALTA
        if giorni <= 30:
            return PrioritaTermine.MEDIA
        return PrioritaTermine.BASSA

    def aggiorna_priorita(self) -> None:
        self.priorita = self._calcola_priorita()

    def sync_date_fields(self) -> None:
        if self.legal_due_at and not self.data_scadenza:
            self.data_scadenza = self.legal_due_at[:10]
        if self.source_event_at and not self.data_decorrenza:
            self.data_decorrenza = self.source_event_at[:10]

    def to_dict(self) -> Dict[str, Any]:
        self.sync_date_fields()
        payload = asdict(self)
        payload["tipo"] = self.tipo.value
        payload["priorita"] = self.priorita.value
        payload["stato"] = self.stato.value
        return payload

    @staticmethod
    def from_dict(data: Dict[str, Any]) -> "Scadenza":
        payload = dict(data or {})
        # Una rilettura non è una nuova creazione: la data storica assente
        # resta ignota e non modifica la revisione in base all’ora del caricamento.
        payload.setdefault("creata_il", "")
        payload["tipo"] = TipoTermine(payload.get("tipo", TipoTermine.ALTRO.value) if payload.get("tipo") in {e.value for e in TipoTermine} else TipoTermine.ALTRO.value)
        payload["priorita"] = PrioritaTermine(payload.get("priorita", PrioritaTermine.MEDIA.value) if payload.get("priorita") in {e.value for e in PrioritaTermine} else PrioritaTermine.MEDIA.value)
        payload["stato"] = StatoTermine(payload.get("stato", StatoTermine.APERTO.value) if payload.get("stato") in {e.value for e in StatoTermine} else StatoTermine.APERTO.value)
        payload["provenienza"] = _provenienza_da_valore(payload.get("provenienza"))
        allowed = set(Scadenza.__dataclass_fields__.keys())
        scadenza = Scadenza(**{k: v for k, v in payload.items() if k in allowed})
        scadenza.sync_date_fields()
        return scadenza


class GestioneScadenziario:
    def __init__(self, db_path: str = "./scadenziario/scadenze.json", studio_db=None):
        from pct.scadenziario_sql_owner import resolve_owner
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._studio_db, self._sql_only = resolve_owner(self.db_path, studio_db)
        self._scadenze: Dict[str, Scadenza] = {}
        self._sql_rows: Dict[str, Dict[str, Any]] = {}
        self._sql_models: Dict[str, str] = {}
        self._carica()

    def _carica_json_file(self) -> Dict[str, Scadenza]:
        from pct import cache as _cache

        try:
            raw = _cache.load(self.db_path)
        except Exception:
            raw = {}
        if isinstance(raw, list):
            iterable = [(str(item.get("id", "") or ""), item) for item in raw if isinstance(item, dict)]
        elif isinstance(raw, dict):
            iterable = [(str(key), value) for key, value in raw.items()]
        else:
            iterable = []
        scadenze: Dict[str, Scadenza] = {}
        for item_id, value in iterable:
            if not isinstance(value, dict):
                continue
            payload = dict(value)
            if item_id and not str(payload.get("id", "") or "").strip():
                payload["id"] = item_id
            try:
                scadenza = Scadenza.from_dict(payload)
                scadenze[scadenza.id] = scadenza
            except Exception:
                continue
        return scadenze

    def _salva_json_file(self) -> None:
        from pct import cache as _cache
        from pct.prima_nota_transition import prima_nota_source_lock
        from pct.scadenziario_sql_owner import read_owner

        with prima_nota_source_lock(self.db_path):
            if read_owner(self.db_path) is not None:
                raise RuntimeError("Scadenziario adottato in SQL: scrittura JSON storica bloccata.")
            _cache.save(self.db_path, {k: v.to_dict() for k, v in self._scadenze.items()})

    def _carica(self) -> None:
        if self._studio_db is not None:
            from pct.scadenziario_sql_writer import encode_model
            from pct.calendar_sql_records import deadline_from_row
            json_scadenze = {} if self._sql_only else self._carica_json_file()
            try:
                rows = self._studio_db.fetchall_readonly("SELECT * FROM scadenze")
                self._scadenze = {}
                self._sql_rows = {}
                self._sql_models = {}
                for row in rows:
                    payload = dict(row)
                    try:
                        scadenza = deadline_from_row(payload)
                        self._scadenze[scadenza.id] = scadenza
                        self._sql_rows[scadenza.id] = payload
                        self._sql_models[scadenza.id] = encode_model(scadenza)
                    except Exception:
                        raise RuntimeError("Scadenza SQL non leggibile: recupero necessario, nessun mirror usato come sostituzione.") from None
            except Exception:
                raise RuntimeError("Lettura dello scadenziario SQL non riuscita: nessun dato riscritto da JSON.") from None
            if self._sql_only:
                return
            merged = False
            for item_id, scadenza in json_scadenze.items():
                if item_id not in self._scadenze:
                    self._scadenze[item_id] = scadenza
                    merged = True
            deduped = self._deduplica_pec_automatiche()
            if merged or deduped:
                self._salva()
            elif not self.db_path.exists():
                self._salva_json_file()
            return
        self._scadenze = self._carica_json_file()
        deduped = self._deduplica_pec_automatiche()
        if not self.db_path.exists() or deduped:
            self._salva_json_file()

    @staticmethod
    def _is_pec_automatica(scadenza: Scadenza) -> bool:
        note = str(getattr(scadenza, "note", "") or "")
        profile = str(getattr(scadenza, "deadline_profile_code", "") or "")
        title = str(getattr(scadenza, "titolo", "") or "")
        return "PEC_AUDIT:" in note or profile.startswith("PEC_") or " da PEC" in title

    @staticmethod
    def _pec_canonical_key(scadenza: Scadenza) -> str:
        if not GestioneScadenziario._is_pec_automatica(scadenza):
            return ""
        date_key = str(getattr(scadenza, "data_scadenza", "") or "")[:10]
        time_source = next(
            (
                str(value).strip()
                for value in (
                    getattr(scadenza, "remote_hearing_time", ""),
                    getattr(scadenza, "hearing_time", ""),
                    getattr(scadenza, "operational_due_at", ""),
                    getattr(scadenza, "source_event_at", ""),
                    getattr(scadenza, "data_scadenza", ""),
                )
                if str(value or "").strip()
            ),
            "",
        )
        time_match = re.search(r"(?:T|\b)([01]\d|2[0-3])[:.]([0-5]\d)\b", time_source)
        time_key = f"{time_match.group(1)}:{time_match.group(2)}" if time_match else ""
        marker_match = re.search(
            r"(?:^|\s)(PEC_AUDIT:[^\s]+)",
            str(getattr(scadenza, "note", "") or ""),
            flags=re.IGNORECASE,
        )
        if marker_match:
            marker = marker_match.group(1).rstrip(".,;:)]}")
            event_key = "|".join(value for value in (date_key, time_key) if value)
            return f"{marker.lower()}|{event_key}" if event_key else marker.lower()
        source = " ".join(
            str(getattr(scadenza, name, "") or "")
            for name in ("titolo", "descrizione", "note", "id_fascicolo")
        )
        rg_match = re.search(r"\b\d{1,7}/\d{4}(?:/[A-Z]{2,5})?\b", source, flags=re.I)
        rg = rg_match.group(0).upper() if rg_match else ""
        title = re.sub(r"\s+", " ", str(getattr(scadenza, "titolo", "") or "").strip().lower())
        title = re.sub(r"^posta certificata:\s*", "", title)
        fascicolo_key = str(getattr(scadenza, "id_fascicolo", "") or "").strip()
        event_type = str(
            getattr(scadenza, "source_event_type", "")
            or getattr(getattr(scadenza, "tipo", ""), "value", getattr(scadenza, "tipo", ""))
            or ""
        ).strip().lower()
        source_key = re.sub(
            r"\s+",
            " ",
            str(getattr(scadenza, "remote_hearing_source", "") or "").strip().lower(),
        )
        if not date_key or not (rg or title):
            return ""
        return "|".join(
            [date_key, time_key, fascicolo_key, rg, event_type, title, source_key]
        )

    @staticmethod
    def _severity_rank(priority: PrioritaTermine) -> int:
        value = getattr(priority, "value", priority)
        return {
            PrioritaTermine.CRITICA.value: 4,
            PrioritaTermine.ALTA.value: 3,
            PrioritaTermine.MEDIA.value: 2,
            PrioritaTermine.BASSA.value: 1,
        }.get(str(value), 0)

    @staticmethod
    def _merge_note(primary: str, duplicate: str) -> str:
        lines: list[str] = []
        seen: set[str] = set()
        for value in (primary, duplicate):
            for line in str(value or "").splitlines():
                clean = line.strip()
                key = clean.lower()
                if clean and key not in seen:
                    seen.add(key)
                    lines.append(clean)
        return "\n".join(lines)

    @classmethod
    def _merge_pec_duplicate(cls, primary: Scadenza, duplicate: Scadenza) -> None:
        if len(str(duplicate.descrizione or "")) > len(str(primary.descrizione or "")):
            primary.descrizione = duplicate.descrizione
        primary.note = cls._merge_note(primary.note, duplicate.note)
        if not primary.id_appuntamento and duplicate.id_appuntamento:
            primary.id_appuntamento = duplicate.id_appuntamento
        if not primary.id_fascicolo and duplicate.id_fascicolo:
            primary.id_fascicolo = duplicate.id_fascicolo
        if cls._severity_rank(duplicate.priorita) > cls._severity_rank(primary.priorita):
            primary.priorita = duplicate.priorita
        primary.perentorio = bool(primary.perentorio or duplicate.perentorio)
        for key in (
            "source_event_type",
            "source_event_at",
            "operational_due_at",
            "hearing_mode",
            "hearing_mode_source",
            "hearing_time",
            "remote_hearing_mode",
            "remote_hearing_url",
            "remote_hearing_source",
            "remote_hearing_integrity",
            "remote_hearing_time",
            "remote_hearing_platform",
            "remote_hearing_meeting_id",
            "remote_hearing_passcode",
            "remote_hearing_access_info",
            "remote_hearing_evidence_json",
        ):
            if not str(getattr(primary, key, "") or "").strip() and str(getattr(duplicate, key, "") or "").strip():
                setattr(primary, key, getattr(duplicate, key))
        for key in ("remote_hearing_detected", "remote_hearing_verified", "remote_hearing_pdf_required"):
            setattr(primary, key, bool(getattr(primary, key, False) or getattr(duplicate, key, False)))
        if duplicate.tipo == TipoTermine.UDIENZA and primary.tipo != TipoTermine.UDIENZA:
            primary.tipo = TipoTermine.UDIENZA

    def _deduplica_pec_automatiche(self) -> int:
        by_key: Dict[str, Scadenza] = {}
        remove_ids: list[str] = []
        for scadenza in list(self._scadenze.values()):
            if scadenza.stato in {StatoTermine.ANNULLATO, StatoTermine.COMPLETATO}:
                continue
            key = self._pec_canonical_key(scadenza)
            if not key:
                continue
            existing = by_key.get(key)
            if not existing:
                by_key[key] = scadenza
                continue
            self._merge_pec_duplicate(existing, scadenza)
            remove_ids.append(scadenza.id)
        for item_id in remove_ids:
            self._scadenze.pop(item_id, None)
        return len(remove_ids)

    def _salva(self) -> None:
        if self._studio_db is not None:
            from pct.scadenziario_sql_owner import resolve_owner
            self._studio_db, self._sql_only = resolve_owner(self.db_path, self._studio_db)
            from pct.scadenziario_sql_writer import encode_model, save_changes
            try:
                save_changes(self._studio_db, original_rows=self._sql_rows,
                             original_models=self._sql_models, current=self._scadenze)
            except Exception:
                self._scadenze = {key: Scadenza.from_dict(json.loads(value)) for key, value in self._sql_models.items()}
                raise
            # Rilettura soltanto SQL: il mirror include anche le righe degli
            # altri processi, senza importare una seconda fonte durante la scrittura.
            rows = self._studio_db.fetchall_readonly("SELECT * FROM scadenze")
            confirmed = {}
            original_rows = {}
            from pct.calendar_sql_records import deadline_from_row
            for row in rows:
                payload = dict(row)
                value = deadline_from_row(payload)
                confirmed[value.id], original_rows[value.id] = value, payload
            self._scadenze, self._sql_rows = confirmed, original_rows
            self._sql_models = {key: encode_model(value) for key, value in confirmed.items()}
            if not self._sql_only:
                self._salva_json_file()
            return
        self._salva_json_file()

    @staticmethod
    def profili_termine() -> Dict[str, Dict[str, Any]]:
        return profili_termine_builtin()

    @staticmethod
    def regole_nazionali(include_october_observance_blocking: bool = False) -> List[Dict[str, Any]]:
        return [rule.to_dict() for rule in regole_calendario_nazionali(include_october_observance_blocking)]

    @staticmethod
    def calcola_avanzata(*, start_at: str | datetime | date, profile: ProfiloTermine, studio_rule: RegolaCalendario | None = None, office_rule: RegolaCalendario | None = None, include_october_observance_blocking: bool = False, operational_lead_business_days: int = 0) -> EsitoCalcoloScadenza:
        national_rules = regole_calendario_nazionali(include_october_observance_blocking)
        procedural_rules = [rule for rule in national_rules if rule.kind == TipoRegolaCalendario.SOSPENSIONE_PROCEDURALE.value]
        return calcola_scadenza_avanzata(start_at=start_at, profile=profile, national_rules=national_rules, office_rules=[office_rule] if office_rule else [], studio_rules=[studio_rule] if studio_rule else [], procedural_rules=procedural_rules, operational_lead_business_days=operational_lead_business_days)

    def nuova(self, titolo: str, tipo: TipoTermine, data_scadenza: str, id_fascicolo: str = "", descrizione: str = "", data_decorrenza: str = "", giorni_preavviso: Optional[List[int]] = None, id_utente_responsabile: str = "", note: str = "", perentorio: bool = False, **extra: Any) -> Scadenza:
        if not titolo.strip():
            raise ValueError("Titolo obbligatorio")
        scadenza = Scadenza(tipo=tipo, titolo=titolo.strip(), descrizione=descrizione.strip(), data_decorrenza=data_decorrenza, data_scadenza=data_scadenza, id_fascicolo=id_fascicolo, giorni_preavviso=giorni_preavviso if giorni_preavviso is not None else [7, 3, 1], id_utente_responsabile=id_utente_responsabile, note=note, perentorio=perentorio)
        for key, value in extra.items():
            if key in Scadenza.__dataclass_fields__:
                setattr(scadenza, key, value)
        scadenza.sync_date_fields()
        scadenza.aggiorna_priorita()
        self._scadenze[scadenza.id] = scadenza
        self._salva()
        return scadenza

    def nuova_da_preset(self, preset_key: str, titolo: str, data_decorrenza: str, id_fascicolo: str = "", materia_lavoro: bool = False, **kwargs: Any) -> Scadenza:
        """Scadenza da preset; ``materia_lavoro`` toglie la sospensione feriale (art. 3 L. 742/1969)."""
        preset = PRESET_TERMINI.get(preset_key)
        if preset and materia_lavoro:
            preset = {**preset, "sospensione_feriale": False}
        if not preset:
            raise ValueError(f"Preset '{preset_key}' non trovato")
        if not data_decorrenza or not data_decorrenza.strip():
            raise ValueError("Data decorrenza obbligatoria per il calcolo del termine")
        if preset.get("direzione") == "ritroso":
            profilo = profilo_da_preset(preset_key)
            if materia_lavoro:
                profilo = ProfiloTermine.from_dict({**profilo.to_dict(), "apply_ferial_suspension": False})
            esito = self.calcola_avanzata(start_at=date.fromisoformat(data_decorrenza[:10]), profile=profilo)
            descrizione = " ".join(parte for parte in (preset.get("descrizione", ""), esito.nota_scadenza_di_legge()) if parte)
            return self.nuova(titolo=titolo, tipo=TipoTermine.TERMINE_PERENTORIO, data_scadenza=esito.legal_due_at[:10], id_fascicolo=id_fascicolo, descrizione=descrizione, data_decorrenza=data_decorrenza, deadline_profile_code=preset.get("profile_code", ""), source_event_type=preset.get("source_event_type", ""), source_event_at=data_decorrenza, raw_due_at=esito.raw_due_at, legal_due_at=esito.legal_due_at, trace_json=json.dumps(esito.trace, ensure_ascii=False), **kwargs)
        d_scadenza = calcola_termine(date.fromisoformat(data_decorrenza), giorni=preset.get("giorni", 0), tipo=preset.get("tipo", "continui"), sospensione_feriale=preset.get("sospensione_feriale", True), mesi=preset.get("mesi", 0), anni=preset.get("anni", 0))
        return self.nuova(titolo=titolo, tipo=TipoTermine.TERMINE_PERENTORIO, data_scadenza=d_scadenza.isoformat(), id_fascicolo=id_fascicolo, descrizione=preset.get("descrizione", ""), data_decorrenza=data_decorrenza, deadline_profile_code=preset.get("profile_code", ""), source_event_type=preset.get("source_event_type", ""), source_event_at=data_decorrenza, **kwargs)

    def aggiorna(self, id_sc: str, **kwargs: Any) -> Scadenza:
        scadenza = self._get_or_raise(id_sc)
        campi_ok = set(Scadenza.__dataclass_fields__.keys()) - {"id", "creata_il"}
        for key, value in kwargs.items():
            if key not in campi_ok:
                raise ValueError(f"Campo non modificabile: {key}")
            if key == "tipo":
                value = TipoTermine(value)
            if key == "priorita":
                value = PrioritaTermine(value)
            if key == "stato":
                value = StatoTermine(value)
            setattr(scadenza, key, value)
        scadenza.sync_date_fields()
        scadenza.aggiorna_priorita()
        self._salva()
        return scadenza

    @staticmethod
    def _registra_completamento(scadenza: Scadenza, completata_il: str, note: str) -> None:
        scadenza.stato = StatoTermine.COMPLETATO
        scadenza.completata_il = completata_il
        if note:
            scadenza.note = (scadenza.note + "\n" + note).strip()

    def completa(self, id_sc: str, note: str = "") -> Scadenza:
        scadenza = self._get_or_raise(id_sc)
        if scadenza.stato == StatoTermine.ANNULLATO:
            raise ValueError("Una scadenza annullata resta nello storico e non può essere completata.")
        self._registra_completamento(scadenza, _adesso_roma().isoformat(timespec="seconds"), note)
        self._salva()
        return scadenza

    def completa_selezionate(self, ids: list[str], note: str = "") -> None:
        """Registra tutta la selezione con una sola scrittura del repository."""
        selezione = [self._get_or_raise(id_sc) for id_sc in dict.fromkeys(ids)]
        if any(s.stato not in {StatoTermine.APERTO, StatoTermine.SCADUTO} for s in selezione):
            raise ValueError("La selezione contiene una scadenza già chiusa o da approvare.")
        completata_il = _adesso_roma().isoformat(timespec="seconds")
        for scadenza in selezione:
            self._registra_completamento(scadenza, completata_il, note)
        if selezione:
            self._salva()

    def bozze(self) -> List["Scadenza"]:
        """Proposte in attesa di conferma professionale, dalla piu' vicina."""

        proposte = [s for s in self._scadenze.values() if s.stato == StatoTermine.BOZZA]
        return sorted(proposte, key=lambda s: (s.data_scadenza or "9999-12-31", s.creata_il or ""))

    def conferma_bozza(self, id_sc: str, *, attore: str = "") -> Scadenza:
        """Promuove una proposta a scadenza operativa (BOZZA -> APERTO)."""

        scadenza = self._get_or_raise(id_sc)
        if scadenza.stato != StatoTermine.BOZZA:
            raise ValueError("La scadenza non e' una proposta da confermare")
        scadenza.stato = StatoTermine.APERTO
        riga = f"Proposta confermata il {_adesso_roma().strftime('%d/%m/%Y %H:%M')}" + (f" da {attore}" if attore else "")
        scadenza.note = (scadenza.note + "\n" + riga).strip()
        scadenza.aggiorna_priorita()
        self._assorbi_presidio_operativo(scadenza, attore=attore)
        self._salva()
        return scadenza

    def _assorbi_presidio_operativo(self, confermata: "Scadenza", *, attore: str = "") -> None:
        """Il presidio automatico della stessa PEC e dello stesso giorno cede al termine legale confermato.

        Il presidio (profilo ``PEC_AUTO_PRESIDIO``) è solo operativo: confermato il termine con la sua
        norma, perentorietà e orario, resterebbe un doppione. Si chiude con il motivo, mai si cancella.
        """
        sorgente = re.search(r"PEC_TERMINE_PROPOSTO:([\w-]+):", confermata.note or "")
        if not sorgente or not confermata.id_fascicolo:
            return
        for altra in self._scadenze.values():
            if (altra.id != confermata.id and altra.stato == StatoTermine.APERTO
                    and str(getattr(altra, "deadline_profile_code", "") or "").upper() == "PEC_AUTO_PRESIDIO"
                    and altra.id_fascicolo == confermata.id_fascicolo
                    and (altra.data_scadenza or "")[:10] == (confermata.data_scadenza or "")[:10]
                    and f"PEC_AUDIT:{sorgente.group(1)}" in (altra.note or "")):
                altra.stato = StatoTermine.ANNULLATO
                altra.completata_il = _adesso_roma().isoformat(timespec="seconds")
                riga = (f"Assorbita il {_adesso_roma().strftime('%d/%m/%Y %H:%M')} dal termine confermato «{confermata.titolo}»"
                        + (f" da {attore}" if attore else ""))
                altra.note = ((altra.note or "") + "\n" + riga).strip()

    def scarta_bozza(self, id_sc: str, *, motivo: str = "", attore: str = "") -> Scadenza:
        """Chiude una proposta non pertinente (BOZZA -> ANNULLATO), con motivo tracciato."""

        scadenza = self._get_or_raise(id_sc)
        if scadenza.stato != StatoTermine.BOZZA:
            raise ValueError("La scadenza non e' una proposta da scartare")
        scadenza.stato = StatoTermine.ANNULLATO
        scadenza.completata_il = _adesso_roma().isoformat(timespec="seconds")
        riga = f"Proposta scartata il {_adesso_roma().strftime('%d/%m/%Y %H:%M')}" + (f" da {attore}" if attore else "")
        if motivo.strip():
            riga += f" - Motivo: {motivo.strip()}"
        scadenza.note = (scadenza.note + "\n" + riga).strip()
        self._salva()
        return scadenza

    def elimina(self, id_sc: str) -> None:
        if id_sc not in self._scadenze:
            raise ValueError(f"Scadenza {id_sc!r} non trovata")
        del self._scadenze[id_sc]
        self._salva()

    def get(self, id_sc: str) -> Optional[Scadenza]:
        return self._scadenze.get(id_sc)

    def tutte(self, stato: Optional[StatoTermine] = None, tipo: Optional[TipoTermine] = None, priorita: Optional[PrioritaTermine] = None, id_fascicolo: str = "", id_utente: str = "", solo_aperte: bool = True) -> List[Scadenza]:
        risultati = list(self._scadenze.values())
        if solo_aperte:
            risultati = [s for s in risultati if s.stato == StatoTermine.APERTO]
        if stato:
            risultati = [s for s in risultati if s.stato == stato]
        if tipo:
            risultati = [s for s in risultati if s.tipo == tipo]
        if priorita:
            risultati = [s for s in risultati if s.priorita == priorita]
        if id_fascicolo:
            risultati = [s for s in risultati if s.id_fascicolo == id_fascicolo]
        if id_utente:
            risultati = [s for s in risultati if s.id_utente_responsabile == id_utente]
        for s in risultati:
            s.aggiorna_priorita()
        return sorted(risultati, key=lambda s: s.data_scadenza or "9999-12-31")

    def imminenti(self, entro_giorni: int = 7) -> List[Scadenza]:
        limite = (oggi_roma() + timedelta(days=entro_giorni)).isoformat()
        result = [s for s in self._scadenze.values() if s.stato == StatoTermine.APERTO and s.data_scadenza and s.data_scadenza <= limite]
        for s in result:
            s.aggiorna_priorita()
        return sorted(result, key=lambda s: s.data_scadenza)

    def scadute(self) -> List[Scadenza]:
        oggi = oggi_roma().isoformat()
        result = [s for s in self._scadenze.values() if s.stato == StatoTermine.APERTO and s.data_scadenza < oggi]
        for s in result:
            s.stato = StatoTermine.SCADUTO
        if result:
            self._salva()
        return sorted(result, key=lambda s: s.data_scadenza)

    def aggiorna_scadute(self) -> Dict[str, int]:
        """Giro notturno: ricalcola le priorità e conta le voci passate ancora aperte (giorno di Roma).

        Lo stato resta APERTO: un termine passato è «scaduto da chiudere» e un'udienza passata è «esito da
        registrare» (``pct.scadenze_stato``, verifica V28 del 31/10/2026); nessuna voce si chiude da sola, decide
        l'avvocato. Scrivere SCADUTO toglierebbe la voce dagli elenchi delle aperte (``tutte(solo_aperte=True)``).
        """
        from pct.scadenze_stato import ESITO_UDIENZA, SCADUTA, stato_operativo

        oggi = oggi_roma()
        conteggi = {"aperte": 0, "scadute_da_chiudere": 0, "esiti_udienza_da_registrare": 0, "priorita_aggiornate": 0}
        for scadenza in self._scadenze.values():
            if scadenza.stato not in {StatoTermine.APERTO, StatoTermine.SCADUTO}:
                continue
            conteggi["aperte"] += 1
            stato = stato_operativo(scadenza, oggi)
            if stato == SCADUTA:
                conteggi["scadute_da_chiudere"] += 1
            elif stato == ESITO_UDIENZA:
                conteggi["esiti_udienza_da_registrare"] += 1
            prima = scadenza.priorita
            scadenza.aggiorna_priorita()
            if scadenza.priorita != prima:
                conteggi["priorita_aggiornate"] += 1
        if conteggi["priorita_aggiornate"]:
            self._salva()
        return conteggi

    def per_mese(self, anno: int, mese: int) -> List[Scadenza]:
        prefisso = f"{anno:04d}-{mese:02d}"
        return [s for s in self._scadenze.values() if s.data_scadenza.startswith(prefisso)]

    def scadenze_da_notificare(self) -> List[Tuple[Scadenza, int]]:
        oggi = oggi_roma()
        result: List[Tuple[Scadenza, int]] = []
        for s in self._scadenze.values():
            if s.stato != StatoTermine.APERTO or not s.data_scadenza:
                continue
            giorni = (date.fromisoformat(s.data_scadenza) - oggi).days
            for soglia in s.giorni_preavviso:
                if giorni == soglia and soglia not in s.avvisi_inviati:
                    result.append((s, giorni))
                    break
        return result

    def segna_avviso_inviato(self, id_sc: str, giorni: int) -> None:
        scadenza = self._get_or_raise(id_sc)
        if giorni not in scadenza.avvisi_inviati:
            scadenza.avvisi_inviati.append(giorni)
        self._salva()

    def invia_avvisi(self, gm=None, avvocati_email: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
        inviati: List[Dict[str, Any]] = []
        for scadenza, giorni in self.scadenze_da_notificare():
            data_scadenza_label = format_date_it(scadenza.data_scadenza) or scadenza.data_scadenza
            avviso = {"id_scadenza": scadenza.id, "titolo": scadenza.titolo, "data_scadenza": scadenza.data_scadenza, "data_scadenza_label": data_scadenza_label, "giorni": giorni, "priorita": scadenza.priorita.value}
            if gm and avvocati_email:
                email = avvocati_email.get(scadenza.id_utente_responsabile, "")
                if email:
                    try:
                        from .messaggi import CanaleMsggio, TipoAutomazione
                        gm.invia_da_template(tipo=TipoAutomazione.AVVISO_SCADENZA, canali=[CanaleMsggio.EMAIL], destinatario_email=email, variabili={"nome": scadenza.id_utente_responsabile, "scadenza": data_scadenza_label, "tipo_atto": scadenza.titolo, "numero_fascicolo": scadenza.id_fascicolo or "-", "giorni": str(giorni), "priorita": scadenza.priorita.value}, id_fascicolo=scadenza.id_fascicolo)
                        avviso["email_inviata"] = email
                    except Exception as exc:
                        avviso["errore_email"] = str(exc)
            self.segna_avviso_inviato(scadenza.id, giorni)
            inviati.append(avviso)
        return inviati

    def calendario_mese(self, anno: int, mese: int) -> Dict[str, List[Scadenza]]:
        calendario_mese: Dict[str, List[Scadenza]] = {}
        for scadenza in self.per_mese(anno, mese):
            calendario_mese.setdefault(scadenza.data_scadenza, []).append(scadenza)
        return calendario_mese

    def statistiche(self) -> Dict[str, Any]:
        tutte = list(self._scadenze.values())
        aperte = [s for s in tutte if s.stato == StatoTermine.APERTO]
        return {"totale": len(tutte), "aperte": len(aperte), "completate": sum(1 for s in tutte if s.stato == StatoTermine.COMPLETATO), "scadute": sum(1 for s in tutte if s.stato == StatoTermine.SCADUTO), "critiche": sum(1 for s in aperte if s.priorita == PrioritaTermine.CRITICA), "alte": sum(1 for s in aperte if s.priorita == PrioritaTermine.ALTA), "imminenti_7gg": len(self.imminenti(7)), "avanzate": sum(1 for s in tutte if s.ha_calcolo_avanzato), "con_anticipo_operativo": sum(1 for s in tutte if bool(s.operational_due_at)), "per_tipo": {t.value: sum(1 for s in aperte if s.tipo == t) for t in TipoTermine}, "per_priorita": {p.value: sum(1 for s in aperte if s.priorita == p) for p in PrioritaTermine}}

    def _get_or_raise(self, id_sc: str) -> Scadenza:
        scadenza = self._scadenze.get(id_sc)
        if not scadenza:
            raise ValueError(f"Scadenza {id_sc!r} non trovata")
        return scadenza
