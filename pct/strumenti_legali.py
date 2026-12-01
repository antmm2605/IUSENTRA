from __future__ import annotations


from pct.formatting import format_euro_it
import html
import math
from calendar import monthrange
from datetime import date, timedelta
from textwrap import dedent
from typing import Any, Dict, List, Mapping, Optional

from pct.calcolatori._base import messaggio_indice_istat_mancante as _messaggio_indice_istat_mancante
from pct.calcolatori._base import messaggio_periodo_scaduto as _messaggio_periodo_scaduto
from pct.calcolatori._base import giorni_interesse as _giorni_interesse
from pct.calcolatori._base import tratto_interessi as _tratto_interessi
from pct.calcolatori._computo_termini import con_stato_di_oggi
from pct.calcolatori import (
    assegno_mantenimento as calc_assegno_mantenimento,
    catastale as calc_catastale,
    competenza_valore as calc_competenza_valore,
    compenso_a_tempo_calc as calc_compenso_a_tempo,
    compravendita_imposte as calc_compravendita,
    crediti_lavoro as calc_crediti_lavoro,
    danno_biologico as calc_danno_biologico,
    danno_parentale as calc_danno_parentale,
    danno_premorienza as calc_danno_premorienza,
    capitalizzazione_rendita as calc_capitalizzazione,
    cassa_forense as calc_cassa_forense,
    consenso_informato as calc_consenso_informato,
    danno_terminale as calc_danno_terminale,
    diffamazione as calc_diffamazione,
    lite_temeraria as calc_lite_temeraria,
    fiscale_detrazioni as calc_fiscale_detrazioni,
    fiscale_irpef as calc_fiscale_irpef,
    fiscale_regimi as calc_fiscale_regimi,
    grado_parentela as calc_grado_parentela,
    garanzia_vizi as calc_garanzia_vizi,
    impugnazione_licenziamento as calc_impugnazione_licenziamento,
    impugnazioni as calc_impugnazioni,
    indennita_occupazione as calc_indennita_occupazione,
    interessi_acconti as calc_interessi_acconti,
    maggior_danno as calc_maggior_danno,
    patrocinio_spese_stato as calc_patrocinio_spese_stato,
    pena_riti_alternativi as calc_pena_riti_alternativi,
    perfezionamento_notifica as calc_perfezionamento_notifica,
    procedibilita_adr as calc_procedibilita_adr,
    quote_riserva as calc_quote_riserva,
    ravvedimento_operoso as calc_ravvedimento,
    revoca_dimissioni as calc_revoca_dimissioni,
    revocatoria as calc_revocatoria,
    reversibilita as calc_reversibilita,
    riparto_spese as calc_riparto_spese,
    rivalutazione_media as calc_rivalutazione_media,
    successione_imposte as calc_successione_imposte,
    surroga as calc_surroga,
    taeg as calc_taeg,
    termini_cassazione as calc_termini_cassazione,
    termini_scadenza as calc_termini_scadenza,
    titoli_rendimenti as calc_titoli_rendimenti,
    usufrutto as calc_usufrutto,
    valore_causa as calc_valore_causa,
)
from pct.normative_tables import (
    FONTI_OPERATIVE,
    GestioneTabelleNormative,
    InterestPeriod,
    _normalize_usura_category,
)
from pct.tariffario import (
    Fase,
    Grado,
    Materia,
    calcola_compenso,
    etichetta_fase,
    tutte_le_complessita,
    tutte_le_fasi,
    tutte_le_materie,
    tutti_i_gradi,
)
from pct.ora_italiana import oggi_roma
from pct.uffici_competenti import ricerca_uffici_competenti as ricerca_uffici_competenti_ministero


def _today() -> date:
    # Giorno italiano (Europe/Rome): il server gira in UTC e fra mezzanotte e le 2 sbaglierebbe giorno.
    return oggi_roma()


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value in (None, ""):
            return default
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return default


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        if value in (None, ""):
            return default
        return int(float(str(value).replace(",", ".")))
    except (TypeError, ValueError):
        return default


def _parse_date(value: Any) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def _fmt_percent(value: float) -> str:
    return f"{round(value, 2):.2f}".replace(".", ",")


def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def _safe_bool(value: Any, default: bool = False) -> bool:
    if value in (None, ""):
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "on", "si", "sì", "s", "yes"}


def _getlist(payload: Mapping[str, Any], key: str) -> List[str]:
    if hasattr(payload, "getlist"):
        try:
            return [_clean_text(v) for v in payload.getlist(key) if _clean_text(v)]
        except TypeError:
            pass
    raw = payload.get(key)
    if raw is None:
        return []
    if isinstance(raw, (list, tuple, set)):
        return [_clean_text(v) for v in raw if _clean_text(v)]
    value = _clean_text(raw)
    return [value] if value else []


def _days_inclusive(start: date, end: date) -> int:
    return (end - start).days + 1


def _year_denominator(day: date) -> int:
    year = day.year
    return 366 if (year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)) else 365


def _fmt_date_it(value: Any) -> str:
    if isinstance(value, date):
        day = value
    else:
        day = _parse_date(value)
    return day.strftime("%d/%m/%Y") if day else "n/d"


def _add_months(day: date, months: int) -> date:
    total_month = (day.month - 1) + int(months)
    year = day.year + total_month // 12
    month = total_month % 12 + 1
    month_day = min(day.day, monthrange(year, month)[1])
    return date(year, month, month_day)


# Il codice fiscale e' costruito con le regole del D.M. 23 dicembre 1976
# (Sistema di codificazione dei soggetti da iscrivere all'anagrafe tributaria):
# l'algoritmo e' deterministico ma non risolve le omocodie, che l'Agenzia delle
# Entrate assegna caso per caso. Per questo il risultato va sempre riscontrato.
_NOTE_CODICE_FISCALE: tuple[str, ...] = (
    "Algoritmo del D.M. 23 dicembre 1976 sul sistema di codificazione dei soggetti da iscrivere "
    "all'anagrafe tributaria.",
    "Il codice calcolato non tiene conto delle omocodie: in caso di omonimia l'Agenzia delle "
    "Entrate attribuisce un codice diverso da quello ricavabile dall'algoritmo.",
    "Prima di inserirlo in un atto va riscontrato sul tesserino o sul servizio di verifica "
    "dell'Agenzia delle Entrate.",
)


# D.Lgs. 231/2002, art. 11 (contratti dall'8/8/2002) e D.Lgs. 192/2012, art. 3 (8 punti dal 1/1/2013).
_MORA_231_DAL = date(2002, 8, 8)
_MORA_8_PUNTI_DAL = date(2013, 1, 1)

class GestioneStrumentiLegali:
    def __init__(self, normative_db_path: str = "./intelligence/tabelle_normative.json"):
        self.norme = GestioneTabelleNormative(db_path=normative_db_path)

    def _source(self, code: str) -> Dict[str, str]:
        return FONTI_OPERATIVE[code].to_dict()

    def _sources_for_codes(self, *codes: str) -> List[Dict[str, str]]:
        unique: Dict[str, Dict[str, str]] = {}
        for code in codes:
            if code and code in FONTI_OPERATIVE:
                source = FONTI_OPERATIVE[code].to_dict()
                unique[source["url"]] = source
        return list(unique.values())

    @staticmethod
    def catalogo_moduli() -> List[Dict[str, str]]:
        return [
            {"id": "uffici_competenti", "title": "Uffici competenti per Comune", "subtitle": "Ricerca ministeriale per Tribunale, Giudice di Pace, Procura, UNEP e Corte d'Appello.", "icon": "bi-geo-alt", "categoria": "Competenza"},
            {"id": "contributo_unificato", "title": "Contributo unificato", "subtitle": "Civile, amministrativo e tributario con basi ufficiali e note operative.", "icon": "bi-bank", "categoria": "Fiscale"},
            {"id": "interessi", "title": "Interessi legali e moratori", "subtitle": "Art. 1284 c.c. e D.Lgs. 231/2002 con segmentazione per periodo.", "icon": "bi-percent", "categoria": "Credito"},
            {"id": "nota_credito", "title": "Nota di precisazione del credito", "subtitle": "Bozza professionale con capitale, interessi, spese, CPA, IVA e residuo.", "icon": "bi-file-earmark-ruled", "categoria": "Credito"},
            {"id": "pignoramento", "title": "Simulatore pignoramento stipendio / pensione", "subtitle": "Ordinario, esattoriale e alimentare con soglia pensione 2026 aggiornata.", "icon": "bi-cash-stack", "categoria": "Esecuzione"},
            {"id": "ctu", "title": "CTU, vacazioni e compensi ausiliari", "subtitle": "Vacazioni vigenti, spese documentate e accessori professionali.", "icon": "bi-journal-medical", "categoria": "Processo"},
            {"id": "rivalutazione_istat", "title": "Rivalutazione monetaria ISTAT", "subtitle": "Calcolo FOI / NIC per danni, assegni divorzili, liquidazioni e adeguamenti.", "icon": "bi-graph-up-arrow", "categoria": "Danni"},
            {"id": "canone_locazione", "title": "Adeguamento canone di locazione", "subtitle": "Aggiornamento annuale con indice ISTAT FOI (art. 32 L. 392/1978 e patto contrattuale).", "icon": "bi-house-lock", "categoria": "Locazioni"},
            {"id": "usura", "title": "Verifica soglia usura", "subtitle": "Confronta il tasso con TEGM e soglia antiusura per categoria (L. 108/1996).", "icon": "bi-shield-exclamation", "categoria": "Credito"},
            {"id": "contributi_cassa_forense", "title": "Contributi Cassa Forense", "subtitle": "Soggettivo, integrativo e maternità secondo il Regolamento unico della previdenza forense (dal 2025).", "icon": "bi-person-badge", "categoria": "Previdenza"},
            {"id": "prescrizione", "title": "Prescrizione civile", "subtitle": "Termini ordinari, brevi e gestione dell'eventuale atto interruttivo.", "icon": "bi-hourglass-bottom", "categoria": "Processo"},
            {"id": "danno_biologico", "title": "Danno biologico", "subtitle": "Artt. 138 e 139 cod. ass. (tabella unica nazionale D.P.R. 12/2025 per le macrolesioni), tabelle milanesi 2024.", "icon": "bi-heart-pulse", "categoria": "Danni"},
            {"id": "imposta_registro", "title": "Imposta di registro", "subtitle": "Atti giudiziari con minimo fisso, aliquota e quota per parte.", "icon": "bi-receipt", "categoria": "Fiscale"},
            {"id": "tfr", "title": "TFR", "subtitle": "Quota maturata, rivalutazione annuale e residuo operativo del trattamento di fine rapporto.", "icon": "bi-wallet2", "categoria": "Lavoro"},
            {"id": "onorari_forensi", "title": "Onorari forensi", "subtitle": "Parametri DM 55/2014 e DM 147/2022 con fasi, complessità e bonus telematico.", "icon": "bi-briefcase", "categoria": "Professione"},
            {"id": "custodia_cautelare", "title": "Custodia cautelare", "subtitle": "Monitor di interrogatorio, riesame, decisione e deposito motivazione.", "icon": "bi-shield-lock", "categoria": "Penale"},
            {"id": "prescrizione_penale", "title": "Prescrizione penale", "subtitle": "Art. 157-161 c.p. a calendario, sospensioni della L. 103/2017 e blocco dopo il primo grado (art. 161-bis).", "icon": "bi-hourglass-split", "categoria": "Penale"},
            {"id": "termini_penali", "title": "Impugnazioni e opposizioni penali", "subtitle": "Artt. 585, 461, 309-311, 324, 408 e 415-bis c.p.p. con motivazione ex art. 544, assenza e sospensione feriale.", "icon": "bi-calendar-check", "categoria": "Penale"},
            {"id": "indagini_preliminari", "title": "Durata delle indagini preliminari", "subtitle": "Artt. 405, 406, 407 e 407-bis c.p.p. dopo la riforma Cartabia.", "icon": "bi-search", "categoria": "Penale"},
            {"id": "custodia_durata", "title": "Durata massima della custodia cautelare", "subtitle": "Termini di fase e complessivi dell'art. 303 c.p.p.", "icon": "bi-shield-lock", "categoria": "Penale"},
            {"id": "improcedibilita_penale", "title": "Improcedibilità in appello e cassazione", "subtitle": "Art. 344-bis c.p.p. con la disciplina transitoria della L. 134/2021.", "icon": "bi-stopwatch", "categoria": "Penale"},
            {"id": "successione_legittima", "title": "Successione legittima", "subtitle": "Riparto quote tra coniuge, figli, ascendenti e fratelli sull'asse ereditario.", "icon": "bi-diagram-3", "categoria": "Patrimonio"},
            {"id": "cedolare_secca", "title": "Cedolare secca", "subtitle": "Imposta annua, costo pluriennale e confronto operativo con il registro ordinario.", "icon": "bi-house-check", "categoria": "Fiscale"},
            {"id": "indennita_licenziamento", "title": "Indennità di licenziamento", "subtitle": "Tutele crescenti, piccole imprese e stima delle mensilità riconoscibili.", "icon": "bi-person-x", "categoria": "Lavoro"},
            {"id": "piano_ammortamento", "title": "Piano di ammortamento", "subtitle": "Metodo francese o italiano, rata, interessi e sviluppo rateale completo.", "icon": "bi-table", "categoria": "Finanza"},
            {"id": "interessi_acconti", "title": "Interessi con acconti", "subtitle": "Imputazione degli acconti prima a interessi e poi a capitale ex art. 1194 c.c.", "icon": "bi-cash-coin", "categoria": "Credito"},
            {"id": "maggior_danno", "title": "Rivalutazione e interessi sui crediti di valore", "subtitle": "Cass. SS.UU. 1712/1995: capitale rivalutato ISTAT e interessi legali compensativi anno per anno.", "icon": "bi-graph-down-arrow", "categoria": "Credito"},
            {"id": "crediti_lavoro", "title": "Crediti di lavoro: rivalutazione e interessi", "subtitle": "Art. 429 co. 3 c.p.c. con divieto di cumulo per il pubblico impiego (art. 22 co. 36 L. 724/1994).", "icon": "bi-briefcase-fill", "categoria": "Lavoro"},
            {"id": "danno_parentale", "title": "Danno da perdita parentale", "subtitle": "Tabelle integrate a punti Milano 2024, con i cinque parametri di Cass. 10579/2021.", "icon": "bi-people", "categoria": "Danni"},
            {"id": "danno_premorienza", "title": "Danno da premorienza", "subtitle": "Menomazione permanente e morte per causa diversa prima della liquidazione (Milano 2024).", "icon": "bi-hourglass", "categoria": "Danni"},
            {"id": "lite_temeraria", "title": "Lite temeraria — art. 96 c.p.c.", "subtitle": "Stima motivata: scenari del comma 3 (Osservatorio Milano 2024), prospetto danni dei commi 1-2 e comma 4 a parte.", "icon": "bi-exclamation-diamond", "categoria": "Processo"},
            {"id": "consenso_informato", "title": "Consenso informato", "subtitle": "Danno al diritto di autodeterminazione: quattro fasce Milano 2024 (Cass. 28985/2019).", "icon": "bi-clipboard-heart", "categoria": "Danni"},
            {"id": "diffamazione", "title": "Diffamazione a mezzo stampa", "subtitle": "Cinque fasce Milano 2024 e riparazione pecuniaria ex art. 12 L. 47/1948.", "icon": "bi-newspaper", "categoria": "Danni"},
            {"id": "capitalizzazione_rendita", "title": "Capitalizzazione di una rendita", "subtitle": "Attualizzazione del reddito perduto con i coefficienti Milano 2024 (Cass. 9002/2022).", "icon": "bi-graph-up", "categoria": "Danni"},
            {"id": "danno_terminale", "title": "Danno terminale", "subtitle": "Sofferenza fra lesioni e decesso, tabella Milano 2024 (Cass. S.U. 15350/2015).", "icon": "bi-heartbreak", "categoria": "Danni"},
            {"id": "usufrutto", "title": "Usufrutto e nuda proprietà", "subtitle": "Valore fiscale con le fasce d'età del D.P.R. 131/1986 e il tasso legale corrente.", "icon": "bi-house-heart", "categoria": "Patrimonio"},
            {"id": "quote_riserva", "title": "Quote di riserva legittimari", "subtitle": "Riserva di coniuge, figli e ascendenti con riunione fittizia ex art. 556 c.c.", "icon": "bi-shield-check", "categoria": "Patrimonio"},
            {"id": "indennita_mediazione", "title": "Indennità di mediazione", "subtitle": "Spese di avvio, primo incontro e indennità per scaglione con riduzione obbligatoria e maggiorazioni (D.M. 150/2023).", "icon": "bi-people-fill", "categoria": "ADR"},
            {"id": "pena_riti_alternativi", "title": "Pena, attenuanti e riti alternativi", "subtitle": "Continuazione, abbreviato e patteggiamento con soglie di sospensione condizionale e pene sostitutive.", "icon": "bi-calculator", "categoria": "Penale"},
            {"id": "assegno_mantenimento", "title": "Mantenimento: figli, coniuge separato, assegno divorzile", "subtitle": "Stima motivata in tre percorsi: conti sui dati e sulle ipotesi dichiarate, presupposti e valutazioni dell'avvocato.", "icon": "bi-house-down", "categoria": "Famiglia"},
            {"id": "patrocinio_spese_stato", "title": "Patrocinio a spese dello Stato", "subtitle": "Limiti di reddito ex art. 76 D.P.R. 115/2002, con cumulo dei conviventi ed elevazione penale (art. 92).", "icon": "bi-people-fill", "categoria": "Processo"},
            {"id": "competenza_valore", "title": "Competenza per valore", "subtitle": "Giudice di pace o tribunale secondo l'art. 7 c.p.c., con le soglie elevate dalla riforma Cartabia.", "icon": "bi-signpost-split", "categoria": "Competenza"},
            {"id": "impronta_documenti", "title": "Confronta impronte dei documenti", "subtitle": "SHA-256 e confronto byte per byte: controlla se due copie sono identiche. I documenti restano sul dispositivo.", "icon": "bi-fingerprint", "categoria": "Utilità", "componente": "impronta-documenti"},
            {"id": "confronta_testi", "title": "Confronta versioni di un testo", "subtitle": "Righe aggiunte e rimosse tra due versioni, con accenti, punteggiatura e spazi. Elaborazione sul dispositivo.", "icon": "bi-file-diff", "categoria": "Utilità", "componente": "confronta-testi"},
            {"id": "ocr_documento_word", "title": "Da scansione a Word o PDF (riconoscimento del testo)", "subtitle": "Immagini e PDF letti dal motore OCR dello studio: testo con la sua forma, revisione a fianco della pagina, salvataggio sul computer o nel fascicolo del cliente.", "icon": "bi-file-earmark-text", "categoria": "Utility", "componente": "ocr-documento"},
            {"id": "termini_processuali", "title": "Termini processuali e sospensione feriale", "subtitle": "Scadenza dei termini con computo ex art. 155 c.p.c. e sospensione dal 1 al 31 agosto (L. 742/1969).", "icon": "bi-calendar-check", "categoria": "Processo"},
            {"id": "impugnazioni", "title": "Termini di impugnazione", "subtitle": "Termine breve (art. 325 c.p.c.) e termine lungo (art. 327 c.p.c.) a confronto, con sospensione feriale.", "icon": "bi-arrow-up-right-square", "categoria": "Processo"},
            {"id": "ravvedimento_operoso", "title": "Ravvedimento operoso", "subtitle": "Sanzione ridotta e interessi legali, con i due regimi prima e dal 1 settembre 2024 (D.Lgs. 87/2024).", "icon": "bi-cash-coin", "categoria": "Fiscale"},
            {"id": "compenso_a_tempo", "title": "Compenso a tempo", "subtitle": "Tariffa oraria e ore fatturabili secondo l'art. 22-bis D.M. 55/2014, con spese generali.", "icon": "bi-stopwatch", "categoria": "Professione"},
            {"id": "conta_giorni", "title": "Conta giorni tra date", "subtitle": "Giorni, settimane, mesi e prossima ricorrenza tra due date di calendario.", "icon": "bi-calendar-range", "categoria": "Utilita"},
            {"id": "scorporo_iva", "title": "Scorporo e aggiunta IVA", "subtitle": "Imponibile e imposta con le aliquote vigenti 4, 5, 10 e 22% (D.P.R. 633/1972).", "icon": "bi-percent", "categoria": "Fiscale"},
            {"id": "percentuali", "title": "Calcolo percentuali", "subtitle": "Quota, incidenza e variazione percentuale per riparti e transazioni.", "icon": "bi-pie-chart", "categoria": "Utilita"},
            {"id": "codice_fiscale", "title": "Codice fiscale", "subtitle": "Calcolo e decodifica del codice fiscale ex D.M. 23/12/1976, con verifica finale a carico dell'operatore.", "icon": "bi-person-vcard", "categoria": "Utilita"},
            {"id": "tabella_istat", "title": "Tabella indici ISTAT", "subtitle": "Indici FOI e NIC per anno e mese con variazione annua, dal dataset versionato interno.", "icon": "bi-table", "categoria": "Danni"},
            {"id": "tabella_tassi", "title": "Tabella tassi di interesse", "subtitle": "Storico tassi legali (art. 1284 c.c.) e moratori (D.Lgs. 231/2002) con fonti ufficiali.", "icon": "bi-graph-up", "categoria": "Credito"},
            {"id": "taeg", "title": "TAEG di verifica", "subtitle": "Tasso effettivo globale con spese iniziali e ricorrenti (art. 121 T.U.B., Disposizioni Banca d'Italia).", "icon": "bi-calculator", "categoria": "Finanza"},
            {"id": "surroga", "title": "Surroga del mutuo", "subtitle": "Confronto rata e interessi tra piano attuale e offerta di portabilità (art. 120-quater T.U.B.).", "icon": "bi-arrow-left-right", "categoria": "Finanza"},
            {"id": "rivalutazione_media", "title": "Rivalutazione su media annua", "subtitle": "Coefficiente da medie annue degli indici ISTAT FOI/NIC versionati.", "icon": "bi-graph-up-arrow", "categoria": "Danni"},
            {"id": "rendimento_bot", "title": "Rendimento BOT", "subtitle": "Rendimento netto annualizzato dallo scarto di emissione, ritenuta 12,5% (D.Lgs. 239/1996).", "icon": "bi-bank2", "categoria": "Finanza"},
            {"id": "pronti_contro_termine", "title": "Pronti contro termine", "subtitle": "Rendimento del PcT dai prezzi contrattuali, ritenuta 26% (art. 3 D.L. 66/2014).", "icon": "bi-arrow-repeat", "categoria": "Finanza"},
            {"id": "grado_parentela", "title": "Grado di parentela", "subtitle": "Computo civilistico dei gradi (artt. 74-78 c.c.) con relazioni tipiche e rilevanza successoria.", "icon": "bi-diagram-2", "categoria": "Famiglia"},
            {"id": "reversibilita", "title": "Pensione di reversibilità", "subtitle": "Aliquote Tabella F L. 335/1995 e riduzioni per cumulo redditi con limite Corte Cost. 162/2022.", "icon": "bi-person-hearts", "categoria": "Previdenza"},
            {"id": "imposte_successione", "title": "Imposte di successione", "subtitle": "Aliquote e franchigie per beneficiario (D.L. 262/2006) con ipotecaria e catastale sugli immobili.", "icon": "bi-file-earmark-text", "categoria": "Patrimonio"},
            {"id": "valore_catastale", "title": "Valore catastale", "subtitle": "Rendita rivalutata e moltiplicatori per registro e successioni (D.P.R. 131/1986).", "icon": "bi-house", "categoria": "Immobili"},
            {"id": "imu", "title": "Calcolo IMU", "subtitle": "Base imponibile e imposta annua con moltiplicatori L. 160/2019, esenzione abitazione principale.", "icon": "bi-house-gear", "categoria": "Immobili"},
            {"id": "imposte_compravendita", "title": "Imposte compravendita", "subtitle": "Registro, ipocatastali e IVA su acquisto abitazioni, con prezzo-valore e prima casa.", "icon": "bi-house-add", "categoria": "Immobili"},
            {"id": "riparto_spese", "title": "Riparto spese e utenze", "subtitle": "Ripartizione per millesimi (art. 1123 c.c.), persone o giorni con quadratura al centesimo.", "icon": "bi-people", "categoria": "Immobili"},
            {"id": "categorie_catastali", "title": "Categorie catastali", "subtitle": "Catalogo delle categorie A-F con le descrizioni ufficiali dell'Agenzia delle Entrate.", "icon": "bi-card-list", "categoria": "Immobili"},
            {"id": "irpef", "title": "IRPEF lorda a scaglioni", "subtitle": "Scaglioni versionati per anno d'imposta (art. 11 TUIR) con aliquota media e marginale.", "icon": "bi-cash-stack", "categoria": "Fiscale"},
            {"id": "acconto_imposte", "title": "Acconto IRPEF e cedolare", "subtitle": "Metodo storico con soglie 51,65/257,52 e rate 40-60 o 50-50 per soggetti ISA.", "icon": "bi-calendar2-check", "categoria": "Fiscale"},
            {"id": "rateazione_imposte", "title": "Rateazione imposte", "subtitle": "Piano rate mensili ex art. 20 D.Lgs. 241/1997 con interessi 0,33% mensile.", "icon": "bi-list-ol", "categoria": "Fiscale"},
            {"id": "detrazioni_familiari", "title": "Detrazioni familiari a carico", "subtitle": "Coniuge, figli 21-30 anni e ascendenti conviventi (art. 12 TUIR, post assegno unico).", "icon": "bi-people", "categoria": "Fiscale"},
            {"id": "detrazioni_reddito", "title": "Detrazioni per tipo di reddito", "subtitle": "Lavoro dipendente, pensione, assegno dal coniuge e altri redditi (art. 13 TUIR, misure cuneo L. 207/2024).", "icon": "bi-person-badge", "categoria": "Fiscale"},
            {"id": "detrazione_canone", "title": "Detrazione canoni di locazione", "subtitle": "Abitazione principale: ordinario, concordato, giovani e trasferiti (art. 16 TUIR).", "icon": "bi-house-check", "categoria": "Fiscale"},
            {"id": "regime_forfettario", "title": "Regime forfettario", "subtitle": "Coefficienti di redditività allegato 4 L. 190/2014, imposta sostitutiva 15% o 5%.", "icon": "bi-percent", "categoria": "Fiscale"},
            {"id": "fattura_agente", "title": "Fattura agente con Enasarco", "subtitle": "Ritenuta sul 50% o 20% delle provvigioni (art. 25-bis D.P.R. 600/1973) e quota Enasarco 8,5%.", "icon": "bi-receipt-cutoff", "categoria": "Professione"},
            {"id": "perfezionamento_notifica", "title": "Perfezionamento della notifica", "subtitle": "Quando si perfeziona per notificante e destinatario e da quando decorre il termine (artt. 140, 143, 147 e 149 c.p.c., art. 8 L. 890/1982).", "icon": "bi-envelope-check", "categoria": "Processo"},
            {"id": "valore_causa", "title": "Valore della causa", "subtitle": "Determinazione ai fini della competenza secondo gli artt. 10-17 c.p.c., con le addizioni dell'art. 10 comma 2.", "icon": "bi-rulers", "categoria": "Competenza"},
            {"id": "procedibilita_adr", "title": "Condizione di procedibilità: mediazione o negoziazione", "subtitle": "Materie dell'art. 5 D.Lgs. 28/2010 ed art. 3 D.L. 132/2014, con esclusioni e termini.", "icon": "bi-signpost-2", "categoria": "ADR"},
            {"id": "impugnazione_licenziamento", "title": "Impugnazione del licenziamento", "subtitle": "Sessanta giorni per impugnare, centottanta per il ricorso o la conciliazione (art. 6 L. 604/1966), anche con il lavoratore incapace.", "icon": "bi-person-x", "categoria": "Lavoro"},
            {"id": "revoca_dimissioni", "title": "Revoca delle dimissioni telematiche", "subtitle": "Sette giorni dalla trasmissione del modulo per revocare dimissioni o risoluzione consensuale (art. 26 D.Lgs. 151/2015).", "icon": "bi-arrow-counterclockwise", "categoria": "Lavoro"},
            {"id": "deposito_ricorso_cassazione", "title": "Deposito del ricorso per cassazione", "subtitle": "Venti giorni dall'ultima notificazione, a pena d'improcedibilità (art. 369 c.p.c.), con sospensione feriale.", "icon": "bi-box-arrow-in-down", "categoria": "Processo"},
            {"id": "controricorso_cassazione", "title": "Controricorso in cassazione", "subtitle": "Quaranta giorni dalla notificazione del ricorso per depositare il controricorso (art. 370 c.p.c.).", "icon": "bi-reply", "categoria": "Processo"},
            {"id": "garanzia_vizi_vendita", "title": "Garanzia per i vizi nella vendita", "subtitle": "Denuncia e prescrizione dell'art. 1495 c.c. o garanzia legale del consumatore (artt. 128 ss. codice del consumo).", "icon": "bi-box-seam", "categoria": "Contratti"},
            {"id": "indennita_occupazione", "title": "Indennità di occupazione dopo la locazione", "subtitle": "Corrispettivo dovuto dal conduttore in mora fino alla riconsegna dell'immobile (art. 1591 c.c.).", "icon": "bi-door-closed", "categoria": "Locazioni"},
            {"id": "revocatoria_ordinaria", "title": "Azione revocatoria ordinaria", "subtitle": "Prescrizione quinquennale dalla trascrizione dell'atto (art. 2903 c.c.) ed esecuzione diretta entro un anno (art. 2929-bis c.c.).", "icon": "bi-arrow-return-left", "categoria": "Credito"},
            {"id": "prestazione_occasionale", "title": "Ricevuta prestazione occasionale", "subtitle": "Ritenuta 20%, bollo oltre € 77,47 e netto percepito, con avvisi su abitualità.", "icon": "bi-file-earmark-check", "categoria": "Professione"},
        ]

    def ricerca_uffici_competenti(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return ricerca_uffici_competenti_ministero(
            _clean_text(payload.get("comune")),
            includi_speciali=_safe_bool(payload.get("includi_speciali")),
        )

    def build_prefill(
        self,
        fascicolo: Any = None,
        cliente: Any = None,
        studio: Optional[Mapping[str, Any]] = None,
        utente: Any = None,
    ) -> Dict[str, str]:
        studio = dict(studio or {})
        lawyer = ""
        if utente is not None:
            lawyer = _clean_text(getattr(utente, "nome_completo", "") or getattr(utente, "username", ""))
        if not lawyer:
            lawyer = _clean_text(studio.get("avvocato", ""))
        if fascicolo is not None and not lawyer:
            lawyer = _clean_text(getattr(fascicolo, "avvocato_referente", ""))

        court = _clean_text(getattr(fascicolo, "tribunale", "")) if fascicolo is not None else ""
        rg = ""
        if fascicolo is not None:
            numero_rg = _clean_text(getattr(fascicolo, "numero_rg", ""))
            anno_rg = getattr(fascicolo, "anno_rg", 0) or ""
            if numero_rg and anno_rg:
                rg = f"{numero_rg}/{anno_rg}"
            elif numero_rg:
                rg = numero_rg

        cliente_nome = ""
        cliente_cf = ""
        cliente_indirizzo = ""
        if cliente is not None:
            cliente_nome = _clean_text(getattr(cliente, "nome_completo", ""))
            cliente_cf = _clean_text(getattr(cliente, "identificativo_fiscale", ""))
            if getattr(cliente, "tipo", None) and getattr(cliente.tipo, "value", "") == "PERSONA_GIURIDICA":
                cliente_indirizzo = _clean_text(str(getattr(cliente, "indirizzo_sede_legale", "")))
            else:
                cliente_indirizzo = _clean_text(str(getattr(cliente, "indirizzo_residenza", "")))

        debtor = _clean_text(getattr(fascicolo, "controparte", "")) if fascicolo is not None else ""
        case_value = _safe_float(getattr(fascicolo, "valore_causa", 0.0)) if fascicolo is not None else 0.0
        subject = _clean_text(getattr(fascicolo, "oggetto", "") or getattr(fascicolo, "titolo", "")) if fascicolo is not None else ""

        return {
            "creditore": cliente_nome or _clean_text(getattr(fascicolo, "nome_cliente", "")),
            "creditore_cf": cliente_cf,
            "creditore_indirizzo": cliente_indirizzo,
            "debitore": debtor,
            "tribunale": court,
            "rg": rg,
            "valore_causa": f"{case_value:.2f}" if case_value else "",
            "oggetto": subject,
            "avvocato": lawyer,
            "studio_nome": _clean_text(studio.get("nome", "")),
            "studio_indirizzo": _clean_text(studio.get("indirizzo", "")),
            "studio_cf": _clean_text(studio.get("cf", "")),
            "studio_piva": _clean_text(studio.get("piva", "")),
            "studio_pec": _clean_text(studio.get("pec", "")),
            "studio_fax": _clean_text(studio.get("fax", "")),
            "luogo": _clean_text(studio.get("luogo", "")),
        }

    @staticmethod
    def build_form_state(prefill: Mapping[str, str], posted: Optional[Mapping[str, Any]] = None) -> Dict[str, str]:
        today = _today().isoformat()
        defaults = {
            "comune": "",
            "includi_speciali": "1",
            "med_valore": prefill.get("valore_causa", ""),
            "med_valore_tipo": "determinato",
            "med_regime": "volontaria",
            "med_esito": "primo_incontro_senza_accordo",
            "med_art31": "0",
            "pena_anni": "",
            "pena_mesi": "",
            "pena_giorni": "",
            "pena_tipo_reato": "delitto",
            "pena_rito": "ordinario",
            "pena_frazione_patteggiamento": "un_terzo",
            "pena_attenuanti_generiche": "0",
            "pena_reati_satellite": "0",
            "pena_aumento_per_reato_giorni": "",
            "pena_recidiva_reiterata": "0",
            "pena_mancata_impugnazione": "0",
            "pena_eta_imputato": "",
            "cu_categoria": "civile_ordinario",
            "cu_grado": "primo_grado",
            "cu_valore_tipo": "determinato" if prefill.get("valore_causa") else "indeterminabile",
            "cu_valore": prefill.get("valore_causa", ""),
            "cu_anticipazione_forfettaria": "1",
            "cu_sezione_specializzata_impresa": "0",
            "cu_dati_obbligatori_mancanti": "0",
            "cu_numero_parti_ricorrenti": "1",
            "int_tipo": "legali",
            "int_capitale": prefill.get("valore_causa", ""),
            "int_data_inizio": today,
            "int_data_fine": today,
            "int_data_contratto": "",
            "int_data_domanda": "",
            "int_tasso": "",
            "note_tribunale": prefill.get("tribunale", ""),
            "note_rg": prefill.get("rg", ""),
            "note_creditore": prefill.get("creditore", ""),
            "note_debitore": prefill.get("debitore", ""),
            "note_titolo": prefill.get("oggetto", "") or "Credito professionale",
            "note_capitale": prefill.get("valore_causa", ""),
            "note_interessi_tipo": "legali",
            "note_data_inizio": today,
            "note_data_fine": today,
            "note_interessi_manual": "",
            "note_spese_vive": "",
            "note_compensi": "",
            "note_spese_generali_perc": "15",
            "note_cpa_perc": "4",
            "note_iva_perc": "22",
            "note_acconti": "",
            "note_luogo": prefill.get("luogo", ""),
            "note_data": today,
            "note_avvocato": prefill.get("avvocato", ""),
            "pig_tipo_reddito": "stipendio",
            "pig_tipo_credito": "ordinario",
            "pig_importo_netto": "",
            "pig_aliquota_alimentare": "33.33",
            "ctu_modalita": "vacazioni",
            "ctu_ore": "",
            "ctu_vacazioni": "",
            "ctu_onorario": "",
            "ctu_spese": "",
            "ctu_cpa_perc": "4",
            "ctu_iva_perc": "22",
            # Rivalutazione ISTAT
            "riv_importo": prefill.get("valore_causa", ""),
            "riv_tipo": "foi",
            "riv_anno_base": "",
            "riv_mese_base": "",
            "riv_anno_fine": "",
            "riv_mese_fine": "",
            # Adeguamento canone locazione
            "loc_canone": "",
            "loc_perc_adeguamento": "75",
            "loc_anno_base": "",
            "loc_mese_base": "",
            "loc_anno_fine": "",
            "loc_mese_fine": "",
            # Verifica usura
            "usura_tasso": "",
            "usura_categoria": "credito_personale",
            "usura_data": today,
            # Contributi Cassa Forense
            "cf_anno": str(_today().year),
            "cf_reddito": "",
            "cf_compensi": "",
            "cf_posizione": "ordinaria",
            # Prescrizione civile
            "presc_tipo": "ordinaria_10",
            "presc_data_decorrenza": today,
            "presc_atto_interruttivo": "",
            "presc_descrizione": prefill.get("oggetto", ""),
            # Danno da perdita del rapporto parentale
            # Consenso informato
            "ci_fascia": "media",
            "ci_posizione": "50",
            "ci_importo_eccezionale": "",
            "ci_trattamento_estetico": "0",
            # Diffamazione
            "df_fascia": "media",
            "df_posizione": "50",
            "df_importo_eccezionale": "",
            "df_riparazione": "0",
            # Capitalizzazione di una rendita
            "cr_sesso": "maschi",
            "cr_eta": "",
            "cr_reddito": "",
            "cr_eta_finale": "",
            "cr_anni": "",
            "cr_quota_perc": "100",
            # Somma equitativa art. 96 comma 3 c.p.c.
            "lt_presupposti": "da_verificare",
            "lt_data_instaurazione": "",
            "lt_metodo": "osservatorio_milano_2024",
            "lt_compenso": "",
            "lt_compenso_origine": "liquidato",
            "lt_parti": "1",
            "lt_valore_elevato": "0",
            "lt_processo_lungo": "0",
            "lt_piu_parti": "0",
            "lt_dolo": "0",
            "lt_affaticamento": "0",
            "lt_scenario": "",
            "lt_danni": "",
            "lt_validata": "0",
            "lt_motivazione": "",
            # Danno da premorienza
            "pm_perc_ip": "",
            "pm_data_lesione": "",
            "pm_data_decesso": "",
            "pm_anni": "",
            "pm_personalizzazione": "0",
            # Danno terminale
            "dt_data_lesione": "",
            "dt_data_decesso": "",
            "dt_giorni": "",
            "dt_importo_primi_tre": "",
            "dt_personalizzazione": "0",
            # Danno biologico
            "db_ambito": "circolazione",
            "db_data_sinistro": "",
            "db_data_liquidazione": today,
            "db_eta": "",
            "db_perc_ip": "",
            "db_giorni_itt": "",
            "db_giorni_itp": "",
            "db_perc_itp": "50",
            "db_morale_livello": "medio",
            "db_personalizzazione": "0",
            # Imposta di registro
            "reg_tipo_atto": "sentenza_condanna",
            "reg_valore": prefill.get("valore_causa", ""),
            "reg_parti": "2",
            # TFR
            "tfr_retribuzione_annua": "",
            "tfr_anni_servizio": "",
            "tfr_mesi_servizio": "",
            "tfr_montante_pregresso": "",
            "tfr_inflazione_perc": "",
            "tfr_data_assunzione": "",
            "tfr_data_cessazione": "",
            "tfr_trattenuta_050": "1",
            "tfr_anticipazioni": "",
            # Onorari forensi
            "onorari_materia": "CIVILE_COGN",
            "onorari_grado": "TRIBUNALE",
            "onorari_valore": prefill.get("valore_causa", ""),
            "onorari_complessita": "media",
            "onorari_bonus_telematico": "0",
            "onorari_includi_spese_generali": "1",
            "onorari_cliente_qualificato": "0",
            "onorari_convenzione_predisposta_avvocato": "0",
            "onorari_equo_compenso_verificato": "0",
            "onorari_informativa_scritta": "0",
            # Custodia cautelare
            "custodia_tipo_misura": "carcere",
            "custodia_data_esecuzione": today,
            "custodia_data_istanza_riesame": "",
            "custodia_data_decisione_riesame": "",
            # Prescrizione penale
            "presc_data_fatto": today,
            "presc_ergastolo": "0",
            "presc_massimo_edittale_anni": "6",
            "presc_massimo_edittale_mesi": "0",
            "presc_contravvenzione": "0",
            "presc_raddoppio": "0",
            "presc_coeff_interruzione": "1.25",
            "presc_interruzione": "quarto",
            "presc_giorni_sospensione": "0",
            "presc_data_sentenza_primo_grado": "",
            "presc_scadenza_motivazione_primo": "",
            "presc_dispositivo_appello": "",
            "presc_scadenza_motivazione_appello": "",
            "presc_dispositivo_cassazione": "",
            # Termini penali (pct.termini_penali)
            "tp_atto": "impugnazione_sentenza",
            "tp_data_evento": today,
            "tp_motivazione": "quindici_giorni",
            "tp_giorni_deposito": "",
            "tp_data_avviso_deposito": "",
            "tp_assente": "0",
            "tp_violenza_persona": "0",
            "tp_detenuto_rinuncia": "0",
            "tp_criminalita_organizzata": "0",
            "tp_urgenza": "0",
            "ind_data_iscrizione": today,
            "ind_tipo": "delitto",
            "ind_proroga": "0",
            "ind_data_avviso_415bis": "",
            "cus_fase": "indagini",
            "cus_data_inizio_fase": today,
            "cus_data_inizio_esecuzione": "",
            "cus_pena_massima_anni": "",
            "cus_pena_massima_mesi": "0",
            "cus_ergastolo": "0",
            "cus_delitto_407": "0",
            "cus_condanna_anni": "",
            "cus_condanna_mesi": "0",
            "cus_condanna_ergastolo": "0",
            "imp_data_fatto": "",
            "imp_grado": "appello",
            "imp_data_pronuncia": "",
            "imp_giorni_motivazione": "15",
            "imp_data_impugnazione": "",
            "imp_atti_pervenuti_prima": "0",
            "imp_proroghe_mesi": "0",
            "imp_giorni_sospensione": "0",
            # Perfezionamento della notifica
            "not_canale": "pec",
            "not_data_invio": today,
            "not_ora_invio": "",
            "not_data_consegna": today,
            "not_ora_consegna": "",
            "not_esito_posta": "consegnato",
            "not_data_avviso": "",
            "not_data_ritiro": "",
            "not_termine_durata": "",
            "not_termine_unita": "giorni",
            "not_sospensione_feriale": "applica",
            # Valore della causa
            "val_criterio": "somma_mobili",
            "val_importo": prefill.get("valore_causa", ""),
            "val_annualita": "",
            "val_diritto": "proprieta",
            "val_altre_domande": "",
            "val_interessi_scaduti": "",
            "val_spese_danni": "",
            # Condizione di procedibilita' (mediazione o negoziazione assistita)
            "adr_materia": "condominio",
            "adr_procedimento": "ordinario",
            "adr_valore": prefill.get("valore_causa", ""),
            "adr_consumatore": "0",
            "adr_data_avvio": "",
            # Successione legittima
            "successione_asse": "",
            "successione_coniuge": "0",
            "successione_figli": "0",
            "successione_ascendenti": "0",
            "successione_fratelli": "0",
            # Cedolare secca
            "cedolare_canone_annuo": "",
            "cedolare_aliquota": "21",
            "cedolare_annualita": "1",
            # Indennita licenziamento
            "lic_retribuzione_mensile": "",
            "lic_anni_servizio": "",
            "lic_mesi_servizio": "",
            "lic_regime": "jobs_act",
            "lic_mensilita_preavviso": "0",
            # Piano di ammortamento
            "amm_capitale": "",
            "amm_tasso_annuo": "",
            "amm_durata_anni": "10",
            "amm_rate_anno": "12",
            "amm_tipo": "francese",
            "amm_data_prima_rata": today,
            # Interessi con acconti
            "acc_tipo": "legali",
            "acc_capitale": prefill.get("valore_causa", ""),
            "acc_data_inizio": today,
            "acc_data_fine": today,
            "acc_acconti": "",
            # Rivalutazione e interessi sui crediti di valore
            "md_importo": prefill.get("valore_causa", ""),
            "md_tipo_indice": "foi",
            "md_base_interessi": "rivalutato_annuale",
            "md_anno_base": "",
            "md_mese_base": "",
            "md_anno_fine": "",
            "md_mese_fine": "",
            # Crediti di lavoro (art. 429, comma 3, c.p.c.)
            "lav_importo": prefill.get("valore_causa", ""),
            "lav_data_maturazione": "",
            "lav_data_liquidazione": today,
            "lav_regime": "privato",
            "lav_tipo_indice": "foi",
            "lav_base_interessi": "rivalutato_progressivo",
            # Danno parentale
            "dp_categoria": "nucleo_primario",
            "dp_eta_vittima": "",
            "dp_eta_congiunto": "",
            "dp_convivenza": "convivenza",
            "dp_superstiti": "0",
            "dp_qualita_relazione": "ordinaria",
            # Usufrutto e nuda proprieta
            "usu_valore_piena": "",
            "usu_eta": "",
            "usu_quota_perc": "100",
            # Quote di riserva
            "ris_patrimonio": "",
            "ris_debiti": "",
            "ris_donazioni": "",
            "ris_coniuge": "1",
            "ris_figli": "0",
            "ris_ascendenti": "0",
            # Assegno di mantenimento
            "man_percorso": "figli",
            "mf_reddito_a": "",
            "mf_reddito_b": "",
            "mf_voci": "",
            "mf_assegno_unico": "",
            "mf_assegno_unico_percettore": "",
            "mf_patrimonio": "",
            "mf_val_permanenza": "",
            "mf_val_abitazione": "",
            "mf_val_cura": "",
            "mf_val_esigenze": "",
            "mf_val_tenore": "",
            "mf_validata": "0",
            "mf_motivazione": "",
            "mc_addebito": "da_accertare",
            "mc_fabbisogno": "",
            "mc_risorse_richiedente": "",
            "mc_reddito_altro": "",
            "mc_val_tenore": "",
            "mc_val_capacita": "",
            "mc_val_circostanze": "",
            "mc_durata_matrimonio": "",
            "mc_val_condizioni": "",
            "mc_val_contributo": "",
            "mc_val_prospettive": "",
            "mc_val_ragioni": "",
            "mc_compensative": "",
            "mc_validata": "0",
            "mc_motivazione": "",
            # Patrocinio a spese dello Stato
            "pat_processo": "civile",
            "pat_reddito_richiedente": "",
            "pat_redditi_conviventi": "",
            "pat_familiari_conviventi": "0",
            "pat_solo_reddito_personale": "0",
            "pat_data_riferimento": today,
            # Competenza per valore
            "comp_materia": "beni_mobili",
            "comp_valore": prefill.get("valore_causa", ""),
            "comp_data_introduzione": today,
            # Termini processuali
            "term_modello": "CIV_APPELLO_BREVE",
            "term_data_evento": today,
            "term_urgente": "0",
            "term_materia_lavoro": "0",
            "term_valore_personalizzato": "",
            "term_riferimento": prefill.get("rg", ""),
            # Termini di impugnazione
            "imp_mezzo": "appello",
            "imp_data_pubblicazione": today,
            "imp_data_notificazione": "",
            "imp_sospensione_feriale": "applica",
            "imp_riferimento": prefill.get("rg", ""),
            # Ravvedimento operoso
            "rav_tipo_violazione": "omesso_versamento",
            "rav_imposta": "",
            "rav_sanzione_minima": "",
            "rav_data_scadenza": "",
            "rav_data_versamento": today,
            "rav_evento": "nessuno",
            # Compenso a tempo
            "cat_tariffa_oraria": "",
            "cat_ore": "",
            "cat_minuti": "0",
            "cat_criterio": "ora_frazione_oltre_30",
            "cat_massimale_ore": "",
            "cat_soglia_ore": "",
            "cat_spese_generali_percent": "15",
            # Interessi convenzionali (tool interessi, modalita' aggiuntiva)
            "int_tasso": "",
            # Conta giorni
            "giorni_data_inizio": today,
            "giorni_data_fine": today,
            # Scorporo IVA
            "iva_importo": "",
            "iva_aliquota": "22",
            "iva_verso": "scorporo",
            # Percentuali
            "perc_base": "",
            "perc_percento": "",
            "perc_parte": "",
            # Codice fiscale
            "cf_codice": "",
            "cf_cognome": "",
            "cf_nome": "",
            "cf_sesso": "M",
            "cf_data_nascita": "",
            "cf_luogo": "",
            "cf_provincia": "",
            # Tabella ISTAT
            "istat_tipo": "FOI",
            "istat_anni": "5",
            "istat_anno_fine": "",
            # Tabella tassi
            "tassi_vista": "entrambe",
            # TAEG
            "taeg_capitale": "",
            "taeg_tan": "",
            "taeg_durata_anni": "",
            "taeg_rate_anno": "12",
            "taeg_spese_iniziali": "0",
            "taeg_spese_rata": "0",
            "taeg_spese_annue": "0",
            # Surroga
            "sur_debito_residuo": "",
            "sur_tan_attuale": "",
            "sur_anni_residui": "",
            "sur_tan_nuovo": "",
            "sur_anni_nuovi": "",
            "sur_rate_anno": "12",
            # Rivalutazione media annua
            "rivm_importo": "",
            "rivm_anno_base": "",
            "rivm_anno_target": "",
            "rivm_tipo": "FOI",
            # Rendimento BOT
            "bot_prezzo": "",
            "bot_giorni": "",
            "bot_nominale": "100",
            "bot_commissioni": "0",
            # Pronti contro termine
            "pct_prezzo_pronti": "",
            "pct_prezzo_termine": "",
            "pct_giorni": "",
            # Grado di parentela
            "par_relazione": "fratelli",
            "par_linea": "collaterale",
            "par_generazioni_su": "",
            "par_generazioni_giu": "",
            "par_affinita": "0",
            # Reversibilita'
            "rev_pensione_annua": "",
            "rev_coniuge": "1",
            "rev_figli": "0",
            "rev_genitori": "0",
            "rev_fratelli": "0",
            "rev_reddito_beneficiario": "0",
            "rev_trattamento_minimo": "",
            "rev_figli_tutelati": "0",
            # Imposte di successione
            "succ_quota": "",
            "succ_rapporto": "coniuge_linea_retta",
            "succ_handicap": "0",
            "succ_valore_immobili": "0",
            "succ_prima_casa": "0",
            # Valore catastale
            "cat_rendita": "",
            "cat_gruppo": "abitazione_altri",
            "cat_ambito": "registro",
            # IMU
            "imu_rendita": "",
            "imu_gruppo": "a_non_a10",
            "imu_aliquota": "0.86",
            "imu_abitazione_principale": "0",
            "imu_lusso": "0",
            "imu_mesi": "12",
            "imu_quota": "100",
            "imu_residenti": "1",
            # Imposte compravendita
            "comp_regime": "privato",
            "comp_prezzo": "",
            "comp_valore_catastale": "0",
            "comp_prima_casa": "0",
            "comp_lusso": "0",
            # Riparto spese
            "rip_importo": "",
            "rip_criterio": "millesimi",
            "rip_quote": "",
            # Categorie catastali
            "catcat_gruppo": "TUTTI",
            # IRPEF
            "irpef_reddito": "",
            "irpef_anno": "2026",
            # Acconto imposte
            "acc_rigo_differenza": "",
            "acc_imposta": "irpef",
            "acc_isa": "0",
            # Rateazione
            "rate_importo": "",
            "rate_numero": "6",
            # Detrazioni familiari
            "detfam_reddito": "",
            "detfam_coniuge": "0",
            "detfam_figli": "0",
            "detfam_figli_totali": "",
            "detfam_altri": "0",
            # Detrazioni per tipo di reddito
            "detred_reddito": "",
            "detred_tipo": "dipendente",
            "detred_determinato": "0",
            "detred_reddito_dipendente": "",
            # Detrazione canone
            "detcan_reddito": "",
            "detcan_tipo": "ordinario",
            "detcan_canone": "",
            # Regime forfettario
            "forf_ricavi": "",
            "forf_gruppo": "professionali",
            "forf_contributi": "0",
            "forf_startup": "0",
            # Fattura agente
            "age_provvigioni": "",
            "age_collaboratori": "0",
            # Prestazione occasionale
            "occ_compenso": "",
            "occ_rimborsi": "0",
            "occ_anticipazioni": "0",
            "occ_sostituto": "1",
            # Calcolatori del 30/11/2026 (decadenze, cassazione, vizi, occupazione, revocatoria)
            "lic_imp_data_comunicazione": "",
            "lic_imp_data_motivi": "",
            "lic_imp_data_impugnazione": "",
            "lic_imp_data_rifiuto": "",
            "lic_imp_incapacita": "0",
            "lic_imp_riferimento": prefill.get("rg", ""),
            "dim_atto": "dimissioni",
            "dim_data_trasmissione": "",
            "dim_esclusione": "nessuna",
            "cass_dep_notifica_1": "",
            "cass_dep_notifica_2": "",
            "cass_dep_notifica_3": "",
            "cass_dep_sospensione_feriale": "applica",
            "cass_contr_notifica": "",
            "cass_contr_sospensione_feriale": "applica",
            "gv_regime": "codice_civile",
            "gv_data_consegna": "",
            "gv_data_scoperta": "",
            "gv_giorni_denuncia_pattuiti": "",
            "gv_data_contratto": "",
            "gv_riparazione": "0",
            "gv_bene_usato": "0",
            "gv_mesi_responsabilita_pattuiti": "",
            "gv_mesi_prescrizione_pattuiti": "",
            "locc_canone_mensile": "",
            "locc_data_inizio_mora": "",
            "locc_data_riconsegna": "",
            "locc_importi_versati": "0",
            "rev_data_atto": "",
            "rev_data_trascrizione": "",
            "rev_data_notifica_domanda": "",
            "rev_atto_gratuito_registrato": "0",
        }
        if posted:
            for key in defaults:
                if key in posted:
                    defaults[key] = str(posted.get(key, defaults[key]) or "")
        return defaults

    @staticmethod
    def opzioni_onorari_forensi() -> Dict[str, List[Dict[str, str]]]:
        return {
            "materie": [{"value": item.name, "label": item.value} for item in tutte_le_materie()],
            "gradi": [{"value": item.name, "label": item.value} for item in tutti_i_gradi()],
            "complessita": [{"value": item.value, "label": item.value.capitalize()} for item in tutte_le_complessita()],
            "fasi": [{"value": item.name, "label": item.value} for item in tutte_le_fasi()],
        }

    @staticmethod
    def opzioni_contributo_unificato() -> List[Dict[str, Any]]:
        return [
            {"value": "civile_ordinario", "label": "Civile ordinario", "needs_value": True},
            {"value": "decreto_ingiuntivo", "label": "Ricorso per decreto ingiuntivo", "needs_value": True},
            {"value": "lavoro", "label": "Lavoro / pubblico impiego", "needs_value": True},
            {"value": "processo_speciale_libro_iv", "label": "Procedimento speciale civile", "needs_value": True},
            {"value": "volontaria_giurisdizione", "label": "Volontaria giurisdizione", "needs_value": False},
            {"value": "separazione_consensuale", "label": "Separazione / divorzio congiunto", "needs_value": False},
            {"value": "famiglia_473bis47", "label": "Separazione / divorzio giudiziale (art. 473-bis.47 c.p.c.)", "needs_value": False},
            {"value": "ricerca_beni_492bis", "label": "Ricerca beni ex art. 492-bis c.p.c.", "needs_value": False},
            {"value": "cittadinanza_italiana", "label": "Accertamento cittadinanza italiana", "needs_value": False},
            {"value": "esecuzione_immobiliare", "label": "Esecuzione immobiliare", "needs_value": False},
            {"value": "altri_processi_esecutivi", "label": "Altra esecuzione", "needs_value": False},
            {"value": "esecuzione_mobiliare_sotto_2500", "label": "Esecuzione mobiliare sotto € 2.500,00", "needs_value": False},
            {"value": "opposizione_atti_esecutivi", "label": "Opposizione agli atti esecutivi", "needs_value": False},
            {"value": "procedura_fallimentare", "label": "Procedura fallimentare", "needs_value": False},
            {"value": "tributario", "label": "Ricorso tributario", "needs_value": True},
            {"value": "amministrativo_accesso_soggiorno_cittadinanza", "label": "Accesso, soggiorno, cittadinanza e ottemperanza", "needs_value": False},
            {"value": "amministrativo_ordinario", "label": "Ricorso amministrativo ordinario", "needs_value": False},
            {"value": "amministrativo_rito_abbreviato", "label": "Rito abbreviato amministrativo", "needs_value": False},
            {"value": "amministrativo_appalti", "label": "Appalti pubblici (art. 119 c.p.a.)", "needs_value": True},
            {"value": "amministrativo_ottemperanza", "label": "Ottemperanza con contestuale risarcitoria", "needs_value": False},
        ]

    @staticmethod
    def opzioni_valore_contributo_unificato() -> List[Dict[str, str]]:
        return [
            {"value": "determinato", "label": "Valore determinato"},
            {"value": "indeterminabile", "label": "Valore indeterminabile"},
            {"value": "non_indicato", "label": "Valore non indicato"},
        ]

    def calcola_contributo_unificato(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        categoria = _clean_text(payload.get("cu_categoria")) or "civile_ordinario"
        grado = _clean_text(payload.get("cu_grado")) or "primo_grado"
        valore = _safe_float(payload.get("cu_valore"))
        valore_tipo = self._normalize_cu_value_mode(payload, categoria=categoria, valore=valore)
        anticipazione_forfettaria = str(payload.get("cu_anticipazione_forfettaria", "")).lower() in {"1", "true", "on", "si"}
        sezione_impresa = _safe_bool(payload.get("cu_sezione_specializzata_impresa"))
        dati_obbligatori_mancanti = _safe_bool(payload.get("cu_dati_obbligatori_mancanti"))
        numero_parti_ricorrenti = max(1, _safe_int(payload.get("cu_numero_parti_ricorrenti"), 1))
        giudice_pace = _safe_bool(payload.get("cu_giudice_pace")) or _clean_text(payload.get("cu_ufficio")).lower() == "giudice_pace"

        base = 0.0
        warnings: List[str] = []
        notes: List[str] = []
        regole_applicate: List[Dict[str, Any]] = []
        sources = self._sources_for_codes("dpr_115_2002")
        categoria_label = next((row["label"] for row in self.opzioni_contributo_unificato() if row["value"] == categoria), categoria)
        grado_label = {
            "primo_grado": "Primo grado",
            "appello": "Appello",
            "cassazione": "Cassazione",
        }.get(grado, "Primo grado")
        valore_tipo_label = next(
            (row["label"] for row in self.opzioni_valore_contributo_unificato() if row["value"] == valore_tipo),
            valore_tipo,
        )

        if categoria == "civile_ordinario":
            base = self._contributo_civile(valore, valore_tipo=valore_tipo, giudice_pace=giudice_pace)
            sources.extend(self._sources_for_codes("cu_viterbo"))
            if valore_tipo == "indeterminabile" and giudice_pace:
                notes.append("Applicato il contributo per causa di valore indeterminabile di competenza esclusiva del giudice di pace (art. 13, comma 1, lett. c).")
            elif valore_tipo == "indeterminabile":
                notes.append("Applicato il contributo previsto per causa di valore indeterminabile.")
            elif valore_tipo == "non_indicato":
                notes.append("Applicato il contributo previsto per causa con valore non indicato.")
        elif categoria == "decreto_ingiuntivo":
            base = round(self._contributo_civile(valore, valore_tipo=valore_tipo, giudice_pace=giudice_pace) / 2.0, 2)
            sources.extend(self._sources_for_codes("cu_viterbo"))
            notes.append("Per il decreto ingiuntivo e il giudizio di opposizione il contributo è ridotto alla metà (art. 13, comma 3).")
            regole_applicate.append({"code": "riduzione_meta", "label": "Riduzione alla metà", "factor": 0.5})
        elif categoria == "lavoro":
            base = round(self._contributo_civile(valore, valore_tipo=valore_tipo, giudice_pace=giudice_pace) / 2.0, 2)
            sources.extend(self._sources_for_codes("cu_viterbo"))
            notes.append("Per le controversie individuali di lavoro o pubblico impiego il contributo è ridotto alla metà, salve esenzioni reddituali o processuali.")
            regole_applicate.append({"code": "riduzione_meta_lavoro", "label": "Riduzione lavoro alla metà", "factor": 0.5})
        elif categoria == "processo_speciale_libro_iv":
            base = round(self._contributo_civile(valore, valore_tipo=valore_tipo, giudice_pace=giudice_pace) / 2.0, 2)
            sources.extend(self._sources_for_codes("cu_viterbo"))
            notes.append("Per i processi speciali del libro IV, titolo I, c.p.c. il contributo è ridotto alla metà.")
            regole_applicate.append({"code": "riduzione_meta_speciale", "label": "Riduzione procedimento speciale alla metà", "factor": 0.5})
        elif categoria == "volontaria_giurisdizione":
            base = self.norme.contributo_speciale("volontaria_giurisdizione", valore)
            notes.append("Importo fisso per volontaria giurisdizione, salvo ipotesi speciali o esenzioni.")
        elif categoria == "separazione_consensuale":
            base = self.norme.contributo_speciale("separazione_consensuale", valore)
            notes.append("Importo fisso per separazione consensuale o scioglimento congiunto, salvo casi esenti.")
        elif categoria == "famiglia_473bis47":
            base = self._CU_FAMIGLIA_473BIS47
            notes.append("Importo fisso per i procedimenti contenziosi dell'art. 473-bis.47 c.p.c. (art. 13, comma 1, lett. b), salvo esenzioni.")
        elif categoria == "ricerca_beni_492bis":
            base = self.norme.contributo_speciale("ricerca_beni_492bis", valore)
            notes.append("Importo fisso per istanza ex art. 492-bis c.p.c.; l'art. 13 esclude l'anticipazione forfettaria.")
        elif categoria == "cittadinanza_italiana":
            quota = self.norme.contributo_speciale("cittadinanza_italiana", valore)
            base = round(quota * numero_parti_ricorrenti, 2)
            notes.append("Importo dovuto per ciascuna parte ricorrente nelle controversie di accertamento della cittadinanza italiana.")
        elif categoria == "esecuzione_immobiliare":
            base = self.norme.contributo_speciale("esecuzione_immobiliare", valore)
            notes.append("Importo fisso per processo di esecuzione immobiliare.")
        elif categoria == "altri_processi_esecutivi":
            base = self.norme.contributo_speciale("altri_processi_esecutivi", valore)
            notes.append("Per gli altri processi esecutivi l'importo dell'esecuzione immobiliare è ridotto alla metà.")
            regole_applicate.append({"code": "riduzione_meta_esecuzioni", "label": "Altre esecuzioni ridotte alla metà", "factor": 0.5})
        elif categoria == "esecuzione_mobiliare_sotto_2500":
            base = self.norme.contributo_speciale("esecuzione_mobiliare_sotto_2500", valore)
            notes.append("Importo fisso per esecuzione mobiliare di valore inferiore a € 2.500,00.")
        elif categoria == "opposizione_atti_esecutivi":
            base = self.norme.contributo_speciale("opposizione_atti_esecutivi", valore)
            notes.append("Importo fisso per opposizione agli atti esecutivi.")
        elif categoria == "procedura_fallimentare":
            base = self.norme.contributo_speciale("procedura_fallimentare", valore)
            notes.append("Importo fisso per procedura fallimentare dalla sentenza dichiarativa alla chiusura.")
        elif categoria == "tributario":
            base = self._contributo_tributario(valore, valore_tipo=valore_tipo)
            notes.append("Importo determinato per scaglione di valore del ricorso tributario.")
            if valore_tipo == "indeterminabile":
                notes.append("Applicato il contributo previsto per controversia tributaria di valore indeterminabile.")
            elif valore_tipo == "non_indicato":
                notes.append("Applicato il contributo previsto per controversia tributaria con valore non indicato.")
        elif categoria == "amministrativo_accesso_soggiorno_cittadinanza":
            base = self.norme.contributo_speciale("amministrativo_accesso_soggiorno_cittadinanza", valore)
            sources.extend(self._sources_for_codes("cu_admin"))
            notes.append("Importo fisso per i ricorsi amministrativi indicati dall'art. 13, comma 6-bis, lettera a).")
        elif categoria == "amministrativo_ordinario":
            base = self.norme.contributo_speciale("amministrativo_ordinario", valore)
            sources.extend(self._sources_for_codes("cu_admin"))
            notes.append("Ricorso amministrativo ordinario e risarcitorio per equivalente.")
        elif categoria == "amministrativo_rito_abbreviato":
            base = self.norme.contributo_speciale("amministrativo_rito_abbreviato", valore)
            sources.extend(self._sources_for_codes("cu_admin"))
        elif categoria == "amministrativo_appalti":
            sources.extend(self._sources_for_codes("cu_admin"))
            if valore_tipo == "non_indicato":
                base = 6000.0
                notes.append("Applicato il contributo previsto per ricorso amministrativo di valore non indicato.")
            else:
                base = self.norme.contributo_speciale("amministrativo_appalti", valore)
        elif categoria == "amministrativo_ottemperanza":
            base = self.norme.contributo_speciale("amministrativo_ottemperanza", valore)
            sources.extend(self._sources_for_codes("cu_admin"))
        else:
            raise ValueError("Tipologia di contributo unificato non riconosciuta.")

        if sezione_impresa and categoria == "civile_ordinario":
            base = round(base * 2.0, 2)
            notes.append("Applicato il raddoppio per processo di competenza della sezione specializzata in materia di impresa.")
            regole_applicate.append({"code": "sezione_impresa_x2", "label": "Sezione specializzata impresa", "factor": 2.0})
        elif sezione_impresa:
            warnings.append("Il raddoppio per sezione specializzata in materia di impresa è applicato automaticamente solo al civile ordinario: verificare la tipologia concreta prima del deposito.")

        if grado == "appello" and categoria in {
            "civile_ordinario",
            "famiglia_473bis47",
            "decreto_ingiuntivo",
            "lavoro",
            "processo_speciale_libro_iv",
            "volontaria_giurisdizione",
            "separazione_consensuale",
            "amministrativo_ordinario",
            "amministrativo_accesso_soggiorno_cittadinanza",
            "amministrativo_rito_abbreviato",
            "amministrativo_appalti",
            "amministrativo_ottemperanza",
        }:
            base = round(base * 1.5, 2)
            notes.append("Applicata la maggiorazione del 50% prevista per l'impugnazione.")
            regole_applicate.append({"code": "impugnazione_50", "label": "Impugnazione +50%", "factor": 1.5})
        elif grado == "cassazione" and categoria in {
            "civile_ordinario",
            "famiglia_473bis47",
            "decreto_ingiuntivo",
            "lavoro",
            "processo_speciale_libro_iv",
            "volontaria_giurisdizione",
            "separazione_consensuale",
        }:
            base = round(base * 2.0, 2)
            notes.append("Applicato l'aumento del doppio previsto per il giudizio di legittimità.")
            regole_applicate.append({"code": "cassazione_x2", "label": "Cassazione x2", "factor": 2.0})
        elif grado == "cassazione" and categoria == "tributario":
            base = self._contributo_civile(valore, valore_tipo=valore_tipo)
            base = round(base * 2.0, 2)
            notes.append("Per la Cassazione tributaria applicata la misura prevista per il processo civile.")
            regole_applicate.append({"code": "cassazione_tributaria_civile_x2", "label": "Cassazione tributaria x2 su misura civile", "factor": 2.0})
        elif grado == "cassazione" and categoria in {
            "amministrativo_accesso_soggiorno_cittadinanza",
            "amministrativo_ordinario",
            "amministrativo_rito_abbreviato",
            "amministrativo_appalti",
            "amministrativo_ottemperanza",
        }:
            base = round(base * 2.0, 2)
            notes.append("Applicato l'aumento del doppio previsto per il giudizio di terzo grado amministrativo.")
            regole_applicate.append({"code": "cassazione_amministrativa_x2", "label": "Terzo grado amministrativo x2", "factor": 2.0})
        elif grado == "cassazione":
            warnings.append("Per questa tipologia il calcolo automatico della Cassazione richiede una verifica puntuale dell'atto da iscrivere.")

        if dati_obbligatori_mancanti:
            base = round(base * 1.5, 2)
            notes.append("Applicata la maggiorazione del 50% per omessa indicazione dei dati obbligatori richiamati dall'art. 13 DPR 115/2002.")
            warnings.append("Prima del deposito verificare PEC, recapito fax ove richiesto, codice fiscale della parte e dichiarazioni di valore: la maggiorazione segnala una criticità formale da sanare quando possibile.")
            regole_applicate.append({"code": "dati_obbligatori_mancanti_50", "label": "Dati obbligatori mancanti +50%", "factor": 1.5})

        anticipazione = 27.0 if anticipazione_forfettaria and categoria in {
            "civile_ordinario",
            "decreto_ingiuntivo",
            "volontaria_giurisdizione",
            "separazione_consensuale",
        } else 0.0
        totale = round(base + anticipazione, 2)

        if categoria == "tributario":
            warnings.append("Verificare eventuali esenzioni o riduzioni processuali specifiche del caso tributario.")
        if categoria.startswith("amministrativo"):
            warnings.append("Nei ricorsi amministrativi speciali o nei riti super-speciali sono possibili importi diversi da quelli standard.")

        return {
            "categoria": categoria,
            "categoria_label": categoria_label,
            "grado": grado,
            "grado_label": grado_label,
            "valore_tipo": valore_tipo,
            "valore_tipo_label": valore_tipo_label,
            "valore": valore,
            "numero_parti_ricorrenti": numero_parti_ricorrenti,
            "base": round(base, 2),
            "anticipazione_forfettaria": anticipazione,
            "totale": totale,
            "sezione_specializzata_impresa": sezione_impresa,
            "dati_obbligatori_mancanti": dati_obbligatori_mancanti,
            "regole_applicate": regole_applicate,
            "notes": notes,
            "warnings": warnings,
            "sources": list({source["url"]: source for source in sources}.values()),
        }

    def calcola_interessi(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        mode = _clean_text(payload.get("int_tipo") or payload.get("note_interessi_tipo")) or "legali"
        capitale = _safe_float(payload.get("int_capitale") or payload.get("note_capitale"))
        data_inizio = _parse_date(payload.get("int_data_inizio") or payload.get("note_data_inizio"))
        data_fine = _parse_date(payload.get("int_data_fine") or payload.get("note_data_fine"))

        if capitale <= 0:
            raise ValueError("Inserisci un capitale positivo.")
        if not data_inizio or not data_fine:
            raise ValueError("Inserisci una data iniziale e finale valide.")
        if data_fine < data_inizio:
            raise ValueError("La data finale deve essere successiva o uguale alla data iniziale.")

        if mode == "legali_1284_4":
            return self._interessi_1284_comma_4(payload, capitale, data_inizio, data_fine)

        if mode == "convenzionale":
            # Tasso fisso pattuito (art. 1284 c.3 c.c.: oltre il tasso legale la
            # pattuizione richiede forma scritta). Nessuna tabella: il tasso lo
            # indica l'avvocato; la verifica antiusura (L. 108/1996) resta sua.
            tasso = _safe_float(payload.get("int_tasso"))
            if tasso <= 0:
                raise ValueError("Indica il tasso convenzionale annuo pattuito (percentuale positiva).")
            if tasso > 100:
                raise ValueError("Tasso convenzionale non plausibile: verifica il valore inserito.")
            # Il giorno iniziale non si computa (art. 2963 c.c.); ogni anno civile
            # ha il suo divisore 365/366.
            giorni = _giorni_interesse(data_inizio, data_fine)
            interesse = 0.0
            anno = data_inizio.year
            while anno <= data_fine.year:
                tratto = _tratto_interessi(data_inizio, data_fine, date(anno, 1, 1), date(anno, 12, 31))
                if tratto:
                    interesse += capitale * (tasso / 100.0) * (tratto[2] / _year_denominator(tratto[0]))
                anno += 1
            interesse = round(interesse, 2)
            return {
                "mode": mode,
                "label": f"Interessi convenzionali al {tasso:g}% annuo (art. 1284 c.c.)",
                "capital": round(capitale, 2),
                "start_date": data_inizio.isoformat(),
                "end_date": data_fine.isoformat(),
                "days": giorni,
                "covered_days": giorni,
                "segments": [
                    {
                        "label": f"Tasso convenzionale {tasso:g}%",
                        "from": data_inizio.isoformat(),
                        "to": data_fine.isoformat(),
                        "days": giorni,
                        "rate": tasso,
                        "interest": interesse,
                        "reference_rate": "",
                        "source": {"label": "Pattuizione tra le parti (art. 1284 c.c.)", "url": ""},
                    }
                ],
                "total_interest": interesse,
                "total_amount": round(capitale + interesse, 2),
                "notes": ["Calcolo pro-rata die su giorni effettivi con denominatore 365/366; il giorno iniziale non si computa (art. 2963 c.c.), quello finale sì."],
                "warnings": [
                    "Interessi superiori al tasso legale: la pattuizione richiede forma scritta (art. 1284 c.3 c.c.).",
                    "La verifica del rispetto delle soglie antiusura (L. 108/1996) spetta al professionista sul caso concreto.",
                ],
                "sources": [],
            }

        periods: List[InterestPeriod] = self.norme.interest_periods(mode)
        label = "Interessi legali ex art. 1284 c.c." if mode == "legali" else "Interessi moratori ex D.Lgs. 231/2002"
        data_contratto = _parse_date(payload.get("int_data_contratto")) if mode == "mora_commerciale" else None
        if data_contratto and data_contratto < _MORA_231_DAL:
            # art. 11, c. 1, D.Lgs. 231/2002: il decreto non si applica ai contratti anteriori all'8 agosto 2002.
            raise ValueError(
                "Il D.Lgs. 231/2002 non si applica ai contratti conclusi prima dell'08/08/2002 (art. 11): "
                "usa gli interessi legali."
            )
        # art. 3 D.Lgs. 192/2012: gli 8 punti valgono per i contratti conclusi dal 01/01/2013;
        # per quelli anteriori la maggiorazione resta di 7 punti anche nei semestri successivi.
        sette_punti = bool(data_contratto and data_contratto < _MORA_8_PUNTI_DAL)

        segments: List[Dict[str, Any]] = []
        warnings: List[str] = []
        sources: List[Dict[str, str]] = []
        total_interest = 0.0
        covered_days = 0

        for period in periods:
            tratto = _tratto_interessi(data_inizio, data_fine, period.start, period.end)
            if not tratto:
                continue
            overlap_start, overlap_end, days = tratto
            denominator = _year_denominator(overlap_start)
            rate = period.rate
            if sette_punti and period.start >= _MORA_8_PUNTI_DAL and period.reference_rate is not None:
                rate = round(period.reference_rate + 7.0, 2)
            interest = round(capitale * (rate / 100.0) * (days / denominator), 2)
            total_interest += interest
            covered_days += days
            segments.append(
                {
                    "label": period.label,
                    "from": overlap_start.isoformat(),
                    "to": overlap_end.isoformat(),
                    "days": days,
                    "rate": rate,
                    "interest": interest,
                    "reference_rate": period.reference_rate,
                    "source": period.source.to_dict(),
                }
            )
            sources.append(period.source.to_dict())

        total_days = _giorni_interesse(data_inizio, data_fine)
        if total_days == 0:
            warnings.append(
                "Data iniziale e finale coincidono: il giorno iniziale non si computa (art. 2963 c.c.), "
                "quindi non matura alcun interesse."
            )
        elif covered_days == 0:
            raise ValueError("Il periodo richiesto non è coperto dalle basi ufficiali attualmente indicate nel modulo.")
        if covered_days < total_days:
            warnings.append("Il periodo indicato e coperto solo parzialmente dalle tabelle ufficiali caricate: il risultato riguarda i giorni effettivamente mappati.")

        if mode == "mora_commerciale":
            warnings.append(
                "Tasso moratorio: tasso BCE di riferimento maggiorato di 7 punti per i semestri fino al 2012 "
                "e di 8 punti dal 2013 (D.Lgs. 231/2002, art. 5; D.Lgs. 192/2012), salvo diverse pattuizioni "
                "valide nei limiti di legge."
            )
            if sette_punti and data_fine >= _MORA_8_PUNTI_DAL:
                warnings.append(
                    f"Contratto del {data_contratto.strftime('%d/%m/%Y')}, anteriore al 01/01/2013: nei semestri "
                    "dal 2013 la maggiorazione applicata è di 7 punti (art. 3 D.Lgs. 192/2012)."
                )
            elif not data_contratto and data_fine >= _MORA_8_PUNTI_DAL:
                warnings.append(
                    "Data del contratto non indicata: dal 2013 sono applicati 8 punti, che valgono per i contratti "
                    "conclusi dal 01/01/2013 (art. 3 D.Lgs. 192/2012). Per un contratto anteriore indica la data: "
                    "la maggiorazione resta di 7 punti."
                )

        tabella_tassi = "mora_commerciale" if mode == "mora_commerciale" else "interesse_legale"
        copertura = self.norme.periodo_coperto(tabella_tassi, data_fine)
        if not copertura.get("coperto"):
            warnings.append(
                _messaggio_periodo_scaduto(
                    copertura,
                    "Tasso moratorio commerciale" if mode == "mora_commerciale" else "Saggio degli interessi legali",
                    "ogni semestre con comunicato del Ministero dell'economia"
                    if mode == "mora_commerciale"
                    else "ogni anno con decreto del Ministero dell'economia",
                )
            )

        return {
            "mode": mode,
            "label": label,
            "capital": round(capitale, 2),
            "start_date": data_inizio.isoformat(),
            "end_date": data_fine.isoformat(),
            "days": total_days,
            "covered_days": covered_days,
            "segments": segments,
            "total_interest": round(total_interest, 2),
            "total_amount": round(capitale + total_interest, 2),
            "notes": ["Calcolo pro-rata die su giorni effettivi con denominatore 365/366; il giorno iniziale non si computa (art. 2963 c.c.), quello finale sì."],
            "warnings": warnings,
            "sources": list({source["url"]: source for source in sources}.values()),
        }

    def _interessi_1284_comma_4(
        self, payload: Mapping[str, Any], capitale: float, data_inizio: date, data_fine: date
    ) -> Dict[str, Any]:
        """Art. 1284, comma 4, c.c.: dalla domanda giudiziale il saggio delle transazioni commerciali.

        Se le parti non ne hanno determinato la misura, dal momento in cui e' proposta
        la domanda giudiziale il saggio degli interessi legali e' quello della
        legislazione speciale sui ritardi di pagamento (D.Lgs. 231/2002: tasso BCE
        maggiorato di 8 punti). Fino alla domanda restano gli interessi legali. Il
        comma e' stato aggiunto dall'art. 17 D.L. 132/2014 e vale per i procedimenti
        iniziati dall'11/12/2014 (art. 17, comma 2).
        """
        data_domanda = _parse_date(payload.get("int_data_domanda"))
        if not data_domanda:
            raise ValueError(
                "Indica la data della domanda giudiziale (notifica della citazione o deposito del ricorso): "
                "da quel giorno si applica il saggio del D.Lgs. 231/2002 (art. 1284, comma 4, c.c.)."
            )
        base = {"int_capitale": capitale, "int_data_fine": data_fine.isoformat()}
        parti: List[Dict[str, Any]] = []
        if data_domanda > data_inizio:
            fino = min(data_domanda, data_fine)
            parti.append(self.calcola_interessi({**base, "int_tipo": "legali",
                                                 "int_data_inizio": data_inizio.isoformat(),
                                                 "int_data_fine": fino.isoformat()}))
        if data_fine > data_domanda:
            dal = max(data_domanda, data_inizio)
            parti.append(self.calcola_interessi({**base, "int_tipo": "mora_commerciale",
                                                 "int_data_inizio": dal.isoformat(),
                                                 "int_data_contratto": _MORA_8_PUNTI_DAL.isoformat()}))
        segments = [segmento for parte in parti for segmento in parte["segments"]]
        totale = round(sum(parte["total_interest"] for parte in parti), 2)
        warnings: List[str] = [
            avviso for parte in parti for avviso in parte["warnings"]
            if "data del contratto" not in avviso.lower() and "contratto del" not in avviso.lower()
        ]
        warnings.append(
            "Il saggio del D.Lgs. 231/2002 si applica dalla domanda giudiziale solo se le parti non hanno "
            "pattuito la misura degli interessi (art. 1284, comma 4, c.c.)."
        )
        if data_domanda < date(2014, 12, 11):
            warnings.append(
                "Domanda anteriore all'11/12/2014: il comma 4 dell'art. 1284 c.c. (art. 17 D.L. 132/2014) vale "
                "solo per i procedimenti iniziati da quella data; per questo giudizio restano gli interessi legali."
            )
        fonti = {f["url"]: f for parte in parti for f in parte.get("sources", [])}
        giorni = _giorni_interesse(data_inizio, data_fine)
        return {
            "mode": "legali_1284_4",
            "label": "Interessi legali e, dalla domanda giudiziale, saggio D.Lgs. 231/2002 (art. 1284, comma 4, c.c.)",
            "capital": round(capitale, 2),
            "start_date": data_inizio.isoformat(),
            "end_date": data_fine.isoformat(),
            "data_domanda": data_domanda.isoformat(),
            "days": giorni,
            "covered_days": sum(segmento["days"] for segmento in segments),
            "segments": segments,
            "total_interest": totale,
            "total_amount": round(capitale + totale, 2),
            "notes": [
                "Fino alla domanda giudiziale: saggio legale annuo (art. 1284, comma 1, c.c.); dal giorno successivo: "
                "tasso BCE di riferimento maggiorato di 8 punti (art. 5 D.Lgs. 231/2002).",
                "Calcolo pro-rata die con denominatore 365/366; il giorno iniziale non si computa (art. 2963 c.c.).",
            ],
            "warnings": warnings,
            "sources": list(fonti.values()),
        }

    def calcola_conta_giorni(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Giorni tra due date e ricorrenze. Aritmetica di calendario.

        NON e' il calcolo dei termini processuali: per quelli (sospensione
        feriale, giorni festivi, art. 155 c.p.c.) esiste il tool dedicato.
        """

        data_inizio = _parse_date(payload.get("giorni_data_inizio"))
        data_fine = _parse_date(payload.get("giorni_data_fine"))
        if not data_inizio or not data_fine:
            raise ValueError("Inserisci le due date da confrontare.")
        if data_fine < data_inizio:
            data_inizio, data_fine = data_fine, data_inizio
        delta = (data_fine - data_inizio).days
        anni = data_fine.year - data_inizio.year
        mesi = anni * 12 + (data_fine.month - data_inizio.month)
        if data_fine.day < data_inizio.day:
            mesi -= 1
        try:
            ricorrenza_annuale = data_inizio.replace(year=data_fine.year + (1 if (data_fine.month, data_fine.day) >= (data_inizio.month, data_inizio.day) else 0))
        except ValueError:  # 29 febbraio
            ricorrenza_annuale = data_inizio.replace(year=data_fine.year + 1, day=28)
        return {
            "start_date": data_inizio.isoformat(),
            "end_date": data_fine.isoformat(),
            "days": delta,
            "days_inclusive": delta + 1,
            "weeks": delta // 7,
            "weeks_remainder_days": delta % 7,
            "months_full": max(mesi, 0),
            "years_full": max(mesi // 12, 0),
            "next_anniversary": ricorrenza_annuale.isoformat(),
            "warnings": [
                "Conteggio di calendario: per i termini processuali (sospensione feriale, "
                "festivi, art. 155 c.p.c.) usare il modulo Termini processuali."
            ],
        }

    def calcola_scorporo_iva(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Scorporo IVA da importo lordo o aggiunta IVA al netto (D.P.R. 633/1972)."""

        importo = _safe_float(payload.get("iva_importo"))
        aliquota = _safe_float(payload.get("iva_aliquota"), 22.0)
        verso = _clean_text(payload.get("iva_verso")) or "scorporo"
        if importo <= 0:
            raise ValueError("Inserisci un importo positivo.")
        if aliquota not in (4.0, 5.0, 10.0, 22.0):
            raise ValueError("Aliquota non prevista: le aliquote vigenti sono 4%, 5%, 10% e 22% (D.P.R. 633/1972).")
        if verso == "scorporo":
            imponibile = round(importo / (1 + aliquota / 100.0), 2)
            iva = round(importo - imponibile, 2)
            lordo = round(importo, 2)
        else:
            imponibile = round(importo, 2)
            iva = round(importo * aliquota / 100.0, 2)
            lordo = round(imponibile + iva, 2)
        return {
            "verso": verso,
            "aliquota": aliquota,
            "imponibile": imponibile,
            "iva": iva,
            "lordo": lordo,
            "notes": [f"Aliquota {aliquota:g}% ex D.P.R. 633/1972."],
        }

    def calcola_percentuali(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Percentuali e quote: X% di Y, incidenza, variazione percentuale."""

        base = _safe_float(payload.get("perc_base"))
        percento = _safe_float(payload.get("perc_percento"))
        parte = _safe_float(payload.get("perc_parte"))
        risultato: Dict[str, Any] = {"inputs": {"base": base, "percento": percento, "parte": parte}}
        if base > 0 and percento > 0:
            risultato["quota"] = round(base * percento / 100.0, 2)
        if base > 0 and parte > 0:
            risultato["incidenza"] = round(parte / base * 100.0, 4)
            risultato["variazione"] = round((parte - base) / base * 100.0, 4)
        if "quota" not in risultato and "incidenza" not in risultato:
            raise ValueError(
                "Inserisci base e percentuale (per la quota) oppure base e parte (per incidenza e variazione)."
            )
        risultato["notes"] = [
            "La quota è arrotondata ai centesimi; incidenza e variazione a quattro decimali, "
            "per non perdere precisione nei riparti su molte voci.",
            "La variazione è calcolata sulla base indicata: un valore negativo segnala una "
            "diminuzione rispetto alla base.",
        ]
        return risultato

    def calcola_codice_fiscale(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Calcolo e decodifica del codice fiscale (D.M. 23/12/1976).

        Riusa ``pct/codice_fiscale.py``: calcolo ordinario senza omocodie, con
        avvertenza a verificare sempre col documento fiscale ufficiale.
        """

        from pct import codice_fiscale as cf_mod

        cf_input = _clean_text(payload.get("cf_codice")).upper()
        if cf_input:
            # Carattere di controllo (D.M. 23/12/1976, art. 7 e allegato): un codice con
            # il sedicesimo carattere sbagliato non è un codice fiscale valido.
            if len(cf_input) == 16 and cf_input[:15].isalnum():
                atteso = cf_mod._checksum(cf_input[:15])
                if atteso != cf_input[15]:
                    raise ValueError(
                        f"Codice fiscale non valido: il carattere di controllo è «{cf_input[15]}», "
                        f"ma per i primi quindici caratteri dovrebbe essere «{atteso}» (D.M. 23/12/1976)."
                    )
            esito = cf_mod.decodifica(cf_input)
            if not esito:
                raise ValueError("Codice fiscale non valido o malformato (16 caratteri attesi).")
            return {
                "operazione": "decodifica",
                "codice_fiscale": cf_input,
                **esito,
                "notes": list(_NOTE_CODICE_FISCALE),
                "sources": self._sources_for_codes("normattiva_portale"),
            }
        esito = cf_mod.calcola(
            cognome=_clean_text(payload.get("cf_cognome")),
            nome=_clean_text(payload.get("cf_nome")),
            sesso=_clean_text(payload.get("cf_sesso")),
            data_nascita=_clean_text(payload.get("cf_data_nascita")),
            luogo_nascita=_clean_text(payload.get("cf_luogo")),
            provincia_nascita=_clean_text(payload.get("cf_provincia")),
        )
        if not esito:
            raise ValueError(
                "Dati insufficienti o Comune non riconosciuto: servono cognome, nome, sesso, "
                "data e luogo di nascita presenti nei codici catastali."
            )
        return {
            "operazione": "calcolo",
            **esito,
            "notes": list(_NOTE_CODICE_FISCALE),
            "sources": self._sources_for_codes("normattiva_portale"),
        }

    def tabella_variazioni_istat(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Vista tabellare degli indici FOI/NIC e variazioni % (dati versionati)."""

        tipo = (_clean_text(payload.get("istat_tipo")) or "FOI").lower()
        anni_richiesti = int(_safe_float(payload.get("istat_anni"), 5.0))
        anni_richiesti = min(max(anni_richiesti, 1), 15)
        ultimo = self.norme.istat_last_available(tipo)
        if not ultimo:
            raise ValueError("Indici ISTAT non disponibili nel modulo normativo.")
        anno_fine = int(ultimo.get("year", 0))
        mese_fine = int(ultimo.get("month", 0))
        if not anno_fine:
            raise ValueError("Indici ISTAT non disponibili nel modulo normativo.")
        richiesto = int(_safe_float(payload.get("istat_anno_fine"), 0.0))
        if richiesto:
            if richiesto > anno_fine:
                raise ValueError(f"Gli indici ISTAT pubblicati arrivano a {mese_fine:02d}/{anno_fine}.")
            if richiesto < anno_fine:
                anno_fine, mese_fine = richiesto, 12
        righe: List[Dict[str, Any]] = []
        for anno in range(anno_fine - anni_richiesti + 1, anno_fine + 1):
            mesi: List[Dict[str, Any]] = []
            for mese in range(1, 13):
                indice = self.norme.istat_index(tipo, anno, mese)
                if indice is None:
                    continue
                # Si mostra l'indice come pubblicato, con la sua base (dal 2026 base 2025=100):
                # l'indice riportato alla base 2015 serve solo ai confronti interni.
                pubblicato = self.norme.istat_index_pubblicato(tipo, anno, mese) or {}
                ufficiale = self.norme.istat_variation_yoy(tipo, anno, mese)
                anno_prec = self.norme.istat_index(tipo, anno - 1, mese)
                variazione = (
                    float(ufficiale) if ufficiale is not None
                    else (round((indice / anno_prec - 1) * 100.0, 1) if anno_prec else None)
                )
                mesi.append({
                    "mese": mese,
                    "indice": pubblicato.get("index", indice),
                    "base": pubblicato.get("base"),
                    "variazione_annua": variazione,
                })
            if mesi:
                righe.append({"anno": anno, "mesi": mesi})
        righe_piatte = [
            {
                "anno": blocco["anno"],
                "mese": voce["mese"],
                "indice": voce["indice"],
                "base": voce["base"],
                "variazione_annua": voce["variazione_annua"],
            }
            for blocco in righe
            for voce in blocco["mesi"]
        ]
        return {
            "tipo": tipo,
            "ultimo_disponibile": {"anno": anno_fine, "mese": mese_fine},
            "anni": righe,
            "righe": righe_piatte,
            "notes": [
                "Indici ISTAT come pubblicati, con la base di riferimento (da gennaio 2026 base "
                "2025=100); la variazione annua è quella pubblicata dall'ISTAT sullo stesso mese "
                "dell'anno precedente, anche a cavallo del cambio di base."
            ],
        }

    def tabella_tassi_interesse(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Tabella dei tassi legali (art. 1284 c.c.) e moratori (D.Lgs. 231/2002)."""

        vista = _clean_text(payload.get("tassi_vista")) or "entrambe"
        risultato: Dict[str, Any] = {"vista": vista}
        for mode, chiave in (("legali", "tassi_legali"), ("mora_commerciale", "tassi_moratori")):
            if vista == "legali" and chiave == "tassi_moratori":
                risultato[chiave] = []
                continue
            if vista == "moratori" and chiave == "tassi_legali":
                risultato[chiave] = []
                continue
            righe = []
            for period in self.norme.interest_periods(mode):
                righe.append(
                    {
                        "label": period.label,
                        "dal": period.start.isoformat(),
                        "al": period.end.isoformat(),
                        "tasso": period.rate,
                        "riferimento": period.reference_rate,
                        "fonte": period.source.to_dict(),
                    }
                )
            risultato[chiave] = righe
        if not risultato.get("tassi_legali") and not risultato.get("tassi_moratori"):
            raise ValueError("Tabelle tassi non disponibili nel modulo normativo.")
        fonti_uniche: Dict[str, Dict[str, Any]] = {}
        for righe in (risultato["tassi_legali"], risultato["tassi_moratori"]):
            for riga in righe:
                fonte = riga.get("fonte") or {}
                if fonte.get("url"):
                    fonti_uniche.setdefault(fonte.get("code") or fonte["url"], fonte)
        risultato["sources"] = list(fonti_uniche.values())
        risultato["notes"] = [
            "Tassi versionati nel modulo normativo interno con fonte ufficiale per periodo; "
            "per la mora commerciale il tasso e' BCE di riferimento + 7 punti fino al 2012 e + 8 punti dal 2013 "
            "(D.Lgs. 231/2002; D.Lgs. 192/2012)."
        ]
        return risultato

    def genera_nota_precisazione_credito(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        creditore = _clean_text(payload.get("note_creditore"))
        debitore = _clean_text(payload.get("note_debitore"))
        tribunale = _clean_text(payload.get("note_tribunale"))
        rg = _clean_text(payload.get("note_rg"))
        titolo = _clean_text(payload.get("note_titolo"))
        capitale = _safe_float(payload.get("note_capitale"))
        spese_vive = _safe_float(payload.get("note_spese_vive"))
        compensi = _safe_float(payload.get("note_compensi"))
        cpa_perc = _safe_float(payload.get("note_cpa_perc"), 4.0)
        iva_perc = _safe_float(payload.get("note_iva_perc"), 22.0)
        # Art. 2, comma 2, D.M. 55/2014: rimborso forfettario delle spese generali, di regola
        # il 15% del compenso; entra nella base della CPA (art. 11 L. 576/1980) e dell'IVA.
        sg_grezzo = _clean_text(payload.get("note_spese_generali_perc"))
        spese_generali_perc = _safe_float(sg_grezzo) if sg_grezzo else 15.0
        acconti = _safe_float(payload.get("note_acconti"))
        luogo = _clean_text(payload.get("note_luogo"))
        data_doc = _parse_date(payload.get("note_data")) or _today()
        avvocato = _clean_text(payload.get("note_avvocato"))
        tipo_interessi = _clean_text(payload.get("note_interessi_tipo")) or "manuale"
        interessi_manual = _safe_float(payload.get("note_interessi_manual"))

        if not creditore or not debitore:
            raise ValueError("Indica creditore e debitore per generare la nota.")
        if capitale <= 0:
            raise ValueError("Indica un capitale positivo.")

        interest_result = None
        interest_amount = interessi_manual
        sources: List[Dict[str, str]] = []
        warnings: List[str] = []
        if tipo_interessi in {"legali", "mora_commerciale"}:
            interest_result = self.calcola_interessi(
                {
                    "int_tipo": tipo_interessi,
                    "int_capitale": capitale,
                    "int_data_inizio": payload.get("note_data_inizio"),
                    "int_data_fine": payload.get("note_data_fine"),
                }
            )
            interest_amount = interest_result["total_interest"]
            sources.extend(interest_result["sources"])
            warnings.extend(interest_result["warnings"])
        elif interessi_manual < 0:
            raise ValueError("Gli interessi manuali non possono essere negativi.")

        spese_generali = round(compensi * (spese_generali_perc / 100.0), 2)
        cpa = round((compensi + spese_generali) * (cpa_perc / 100.0), 2)
        iva = round((compensi + spese_generali + cpa) * (iva_perc / 100.0), 2)
        totale_lordo = round(capitale + interest_amount + spese_vive + compensi + spese_generali + cpa + iva, 2)
        residuo = round(totale_lordo - acconti, 2)

        breakdown = [
            ("Capitale", capitale),
            ("Interessi", interest_amount),
            ("Spese vive documentate", spese_vive),
            ("Compensi professionali", compensi),
            (f"Spese generali {_fmt_percent(spese_generali_perc)}% (art. 2, c. 2, D.M. 55/2014)", spese_generali),
            (f"CPA {_fmt_percent(cpa_perc)}%", cpa),
            (f"IVA {_fmt_percent(iva_perc)}%", iva),
            ("Totale maturato", totale_lordo),
            ("Acconti / pagamenti imputati", -acconti),
            ("Residuo richiesto", residuo),
        ]

        intro = "interessi legali ex art. 1284 c.c."
        if tipo_interessi == "mora_commerciale":
            intro = "interessi moratori ex D.Lgs. 231/2002"
        elif tipo_interessi == "manuale":
            intro = "interessi indicati manualmente"

        rendered_text = dedent(
            f"""
            {tribunale or 'TRIBUNALE COMPETENTE'}
            {f'R.G. n. {rg}' if rg else ''}
            NOTA DI PRECISAZIONE DEL CREDITO

            Per: {creditore}
            Contro: {debitore}

            Il sottoscritto difensore precisa il credito maturato in relazione a: {titolo or 'rapporto obbligatorio / credito azionato'}.

            1) Capitale: {format_euro_it(capitale)}
            2) Interessi ({intro}): {format_euro_it(interest_amount)}
            3) Spese vive documentate: {format_euro_it(spese_vive)}
            4) Compensi professionali: {format_euro_it(compensi)}
            5) Spese generali {_fmt_percent(spese_generali_perc)}% (art. 2, comma 2, D.M. 55/2014): {format_euro_it(spese_generali)}
            6) CPA {_fmt_percent(cpa_perc)}%: {format_euro_it(cpa)}
            7) IVA {_fmt_percent(iva_perc)}%: {format_euro_it(iva)}
               Totale maturato: {format_euro_it(totale_lordo)}
               Acconti / pagamenti imputati: {format_euro_it(acconti)}
               Residuo richiesto: {format_euro_it(residuo)}

            Si chiede che il credito venga ammesso / liquidato nella misura sopra precisata, oltre agli ulteriori accessori di legge maturandi sino al soddisfo.

            {luogo or 'Luogo'}, {data_doc.strftime('%d/%m/%Y')}
            {avvocato or 'Avv. ____________________'}
            """
        ).strip()

        def _line_html(label: str, amount: float, strong: bool = False) -> str:
            amount_html = html.escape(format_euro_it(amount))
            label_html = html.escape(label)
            tag = "strong" if strong else "span"
            return f"<div class='d-flex justify-content-between gap-3'><span>{label_html}</span><{tag}>{amount_html}</{tag}></div>"

        rendered_html = (
            "<div class='document-prose'>"
            f"<p class='text-uppercase fw-semibold mb-1'>{html.escape(tribunale or 'Tribunale competente')}</p>"
            + (f"<p class='small text-muted mb-3'>R.G. n. {html.escape(rg)}</p>" if rg else "")
            + "<h3 class='h5 text-uppercase mb-3'>Nota di precisazione del credito</h3>"
            + f"<p><strong>Per:</strong> {html.escape(creditore)}<br><strong>Contro:</strong> {html.escape(debitore)}</p>"
            + f"<p>Il sottoscritto difensore precisa il credito maturato in relazione a <strong>{html.escape(titolo or 'rapporto obbligatorio / credito azionato')}</strong>.</p>"
            + "<div class='border rounded-4 p-3 bg-light-subtle'>"
            + _line_html("Capitale", capitale)
            + _line_html("Interessi", interest_amount)
            + _line_html("Spese vive documentate", spese_vive)
            + _line_html("Compensi professionali", compensi)
            + _line_html(f"Spese generali {_fmt_percent(spese_generali_perc)}%", spese_generali)
            + _line_html(f"CPA {_fmt_percent(cpa_perc)}%", cpa)
            + _line_html(f"IVA {_fmt_percent(iva_perc)}%", iva)
            + "<hr class='my-2'>"
            + _line_html("Totale maturato", totale_lordo, strong=True)
            + _line_html("Acconti / pagamenti imputati", -acconti)
            + _line_html("Residuo richiesto", residuo, strong=True)
            + "</div>"
            + "<p class='mt-3 mb-0'>Si chiede che il credito venga ammesso / liquidato nella misura sopra precisata, oltre agli ulteriori accessori di legge maturandi sino al soddisfo.</p>"
            + f"<p class='mt-4'>{html.escape(luogo or 'Luogo')}, {data_doc.strftime('%d/%m/%Y')}<br>{html.escape(avvocato or 'Avv. ____________________')}</p>"
            + "</div>"
        )

        return {
            "creditore": creditore,
            "debitore": debitore,
            "tribunale": tribunale,
            "rg": rg,
            "titolo": titolo,
            "breakdown": [{"label": label, "amount": amount} for label, amount in breakdown],
            "interest_mode": tipo_interessi,
            "interest_result": interest_result,
            "totale_lordo": totale_lordo,
            "acconti": acconti,
            "residuo": residuo,
            "warnings": warnings,
            "sources": list({source["url"]: source for source in sources}.values()),
            "rendered_text": rendered_text,
            "rendered_html": rendered_html,
        }

    def simula_pignoramento(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        tipo_reddito = _clean_text(payload.get("pig_tipo_reddito")) or "stipendio"
        tipo_credito = _clean_text(payload.get("pig_tipo_credito")) or "ordinario"
        importo = _safe_float(payload.get("pig_importo_netto"))
        aliquota_alimentare = _safe_float(payload.get("pig_aliquota_alimentare"), 33.33)

        if importo <= 0:
            raise ValueError("Indica un importo netto mensile positivo.")

        warnings: List[str] = []
        rules = self.norme.pignoramento_rules()
        assegno_sociale = self.norme.assegno_sociale(2026)
        sources = self._sources_for_codes("art_545_cpc", "assegno_sociale_2026")
        base_pignorabile = importo
        minimo_protetto = 0.0

        if tipo_reddito == "pensione":
            # Art. 545, c. 7, c.p.c. (art. 21-bis D.L. 115/2022): il doppio dell'assegno sociale,
            # con un minimo di 1.000 euro (collaudo normativo del 31/10/2026).
            minimo_protetto = round(max(
                assegno_sociale * float(rules["pensione_minimo_multiplier"]["value"]),
                float(rules.get("pensione_minimo_assoluto", {}).get("value", 1000.0)),
            ), 2)
            base_pignorabile = max(0.0, importo - minimo_protetto)
            if base_pignorabile == 0:
                warnings.append("L'importo indicato e interamente assorbito dal minimo vitale pensionistico 2026.")

        if tipo_credito == "ordinario":
            aliquota = float(rules["ordinario_quota"]["value"])
        elif tipo_credito == "esattoriale":
            sources.extend(self._sources_for_codes("dpr_602_1973"))
            if importo <= 2500:
                aliquota = float(rules["esattoriale_fino_2500"]["value"])
            elif importo <= 5000:
                aliquota = float(rules["esattoriale_fino_5000"]["value"])
            else:
                aliquota = float(rules["esattoriale_oltre_5000"]["value"])
        elif tipo_credito == "alimentare":
            aliquota = aliquota_alimentare or float(rules["alimentare_default"]["value"])
            warnings.append("Per i crediti alimentari la misura concreta resta rimessa al provvedimento del giudice.")
        else:
            raise ValueError("Tipologia di credito non riconosciuta.")

        quota = round(base_pignorabile * (aliquota / 100.0), 2)
        residuo = round(importo - quota, 2)
        warnings.append("Il simulatore non considera cessioni del quinto, delegazioni di pagamento o pignoramenti concorrenti gia esistenti.")

        return {
            "tipo_reddito": tipo_reddito,
            "tipo_reddito_label": "Pensione" if tipo_reddito == "pensione" else "Stipendio",
            "tipo_credito": tipo_credito,
            "tipo_credito_label": {
                "ordinario": "Credito ordinario",
                "esattoriale": "Credito esattoriale",
                "alimentare": "Credito alimentare",
            }.get(tipo_credito, tipo_credito),
            "importo": round(importo, 2),
            "minimo_protetto": minimo_protetto,
            "base_pignorabile": round(base_pignorabile, 2),
            "aliquota": round(aliquota, 4),
            "quota_massima": quota,
            "residuo": residuo,
            "warnings": warnings,
            "sources": sources,
        }

    def calcola_ctu(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        modalita = _clean_text(payload.get("ctu_modalita")) or "vacazioni"
        ore = _safe_float(payload.get("ctu_ore"))
        vacazioni_input = _safe_int(payload.get("ctu_vacazioni"))
        onorario_manuale = _safe_float(payload.get("ctu_onorario"))
        spese = _safe_float(payload.get("ctu_spese"))
        cpa_perc = _safe_float(payload.get("ctu_cpa_perc"), 4.0)
        iva_perc = _safe_float(payload.get("ctu_iva_perc"), 22.0)

        warnings: List[str] = []
        sources = self._sources_for_codes("l_319_1980", "dm_30_05_2002")
        vacazioni_cfg = self.norme.ctu_vacazioni()

        vacazioni = vacazioni_input
        onorario_base = onorario_manuale
        notes: List[str] = []
        if modalita == "vacazioni":
            if vacazioni <= 0 and ore > 0:
                # Art. 4 L. 319/1980 (collaudo normativo del 31/10/2026): vacazione di due ore;
                # l'onorario della vacazione si divide solo per metà e, trascorsa un'ora e un
                # quarto, è dovuto interamente.
                intere, resto = divmod(ore, 2.0)
                if resto <= 0:
                    frazione = 0.0
                elif resto <= 1.25:
                    frazione = 0.5
                else:
                    frazione = 1.0
                vacazioni = intere + frazione
                if float(vacazioni).is_integer():
                    vacazioni = int(vacazioni)
                notes.append("Numero vacazioni ricavato dalle ore: vacazione di due ore, mezza vacazione fino a "
                             "un'ora e un quarto, intera oltre (art. 4 L. 319/1980).")
            if vacazioni <= 0:
                raise ValueError("Indica le ore o il numero di vacazioni da liquidare.")
            # Corte cost. 16/2025: le vacazioni successive non possono valere meno della prima.
            successiva = max(vacazioni_cfg["successiva"], vacazioni_cfg["prima"])
            onorario_base = vacazioni_cfg["prima"] * min(vacazioni, 1) + max(vacazioni - 1, 0) * successiva
            onorario_base = round(onorario_base, 2)
            if successiva > vacazioni_cfg["successiva"]:
                notes.append("Ogni vacazione vale quanto la prima: Corte cost. 16/2025 ha dichiarato illegittimo l'art. 4 "
                             "c. 2 L. 319/1980 nella parte in cui liquida le successive con un importo inferiore.")
            warnings.append("Molti incarichi CTU seguono criteri tabellari specifici del D.P.R. 115/2002: qui e automatizzata la sola logica a vacazione / liquidazione manuale.")
        elif modalita == "manuale":
            if onorario_base <= 0:
                raise ValueError("Indica un onorario base per il calcolo manuale.")
            warnings.append("Compenso manuale: verifica sempre il criterio di liquidazione fissato dal giudice o dalla norma speciale.")
        else:
            raise ValueError("Modalità CTU non riconosciuta.")

        cpa = round(onorario_base * (cpa_perc / 100.0), 2)
        iva = round((onorario_base + cpa) * (iva_perc / 100.0), 2)
        totale = round(onorario_base + spese + cpa + iva, 2)

        return {
            "modalita": modalita,
            "modalita_label": "Liquidazione a vacazioni" if modalita == "vacazioni" else "Liquidazione manuale",
            "ore": ore,
            "vacazioni": vacazioni,
            "onorario_base": round(onorario_base, 2),
            "spese": round(spese, 2),
            "cpa": cpa,
            "iva": iva,
            "totale": totale,
            "notes": notes,
            "warnings": warnings,
            "sources": sources,
        }

    # ── Calcolatori modulari (pct/calcolatori/) ──────────────────────────────

    def calcola_interessi_acconti(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_interessi_acconti.calcola(payload, self.norme)

    def calcola_maggior_danno(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_maggior_danno.calcola(payload, self.norme)

    def calcola_crediti_lavoro(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_crediti_lavoro.calcola(payload, self.norme)

    def calcola_danno_parentale(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_danno_parentale.calcola(payload)

    def calcola_danno_premorienza(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_danno_premorienza.calcola(payload)

    def calcola_danno_terminale(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_danno_terminale.calcola(payload)

    def calcola_lite_temeraria(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_lite_temeraria.calcola(payload)

    def calcola_consenso_informato(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_consenso_informato.calcola(payload)

    def calcola_diffamazione(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_diffamazione.calcola(payload)

    def calcola_capitalizzazione_rendita(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_capitalizzazione.calcola(payload)

    def calcola_usufrutto(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_usufrutto.calcola(payload, self.norme)

    def calcola_taeg(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_taeg.calcola(payload)

    def calcola_surroga(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_surroga.calcola(payload)

    def calcola_rivalutazione_media(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_rivalutazione_media.calcola(payload, self.norme)

    def calcola_rendimento_bot(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_titoli_rendimenti.calcola_bot(payload)

    def calcola_pronti_contro_termine(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_titoli_rendimenti.calcola_pct(payload)

    def calcola_grado_parentela(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_grado_parentela.calcola(payload)

    def calcola_perfezionamento_notifica(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_perfezionamento_notifica.calcola(payload)

    def calcola_valore_causa(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_valore_causa.calcola(payload)

    def calcola_procedibilita_adr(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_procedibilita_adr.calcola(payload)

    def calcola_reversibilita(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_reversibilita.calcola(payload)

    def calcola_imposte_successione(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_successione_imposte.calcola(payload)

    def calcola_valore_catastale(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_catastale.calcola_valore_catastale(payload)

    def calcola_imu(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_catastale.calcola_imu(payload)

    def calcola_imposte_compravendita(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_compravendita.calcola(payload)

    def calcola_riparto_spese(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_riparto_spese.calcola(payload)

    def tabella_categorie_catastali(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_catastale.tabella_categorie(payload)

    def calcola_irpef_lorda(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_fiscale_irpef.calcola_irpef(payload)

    def calcola_acconto_imposte(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_fiscale_irpef.calcola_acconto(payload)

    def calcola_rateazione_imposte(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_fiscale_irpef.calcola_rateazione(payload)

    def calcola_detrazioni_familiari(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_fiscale_detrazioni.calcola_familiari(payload)

    def calcola_detrazioni_reddito(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_fiscale_detrazioni.calcola_tipo_reddito(payload)

    def calcola_detrazione_canone(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_fiscale_detrazioni.calcola_canone(payload)

    def calcola_regime_forfettario(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_fiscale_regimi.calcola_forfettario(payload)

    def calcola_fattura_agente(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_fiscale_regimi.calcola_fattura_agente(payload)

    def calcola_prestazione_occasionale(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_fiscale_regimi.calcola_prestazione_occasionale(payload)

    def calcola_quote_riserva(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_quote_riserva.calcola(payload)

    def stima_assegno_mantenimento(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_assegno_mantenimento.calcola(payload)

    def verifica_patrocinio_spese_stato(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_patrocinio_spese_stato.calcola(payload, self.norme)

    def calcola_competenza_valore(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_competenza_valore.calcola(payload)

    def calcola_termini_processuali(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_termini_scadenza.calcola(payload)

    def calcola_impugnazione_licenziamento(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return con_stato_di_oggi(calc_impugnazione_licenziamento.calcola(payload))

    def calcola_revoca_dimissioni(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return con_stato_di_oggi(calc_revoca_dimissioni.calcola(payload))

    def calcola_deposito_ricorso_cassazione(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return con_stato_di_oggi(calc_termini_cassazione.calcola_deposito(payload))

    def calcola_controricorso_cassazione(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return con_stato_di_oggi(calc_termini_cassazione.calcola_controricorso(payload))

    def calcola_garanzia_vizi_vendita(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return con_stato_di_oggi(calc_garanzia_vizi.calcola(payload))

    def calcola_indennita_occupazione(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_indennita_occupazione.calcola(payload)

    def calcola_revocatoria_ordinaria(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return con_stato_di_oggi(calc_revocatoria.calcola(payload))

    def calcola_impugnazioni(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_impugnazioni.calcola(payload)

    def calcola_ravvedimento_operoso(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_ravvedimento.calcola(payload, self.norme)

    def calcola_compenso_a_tempo(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_compenso_a_tempo.calcola(payload)

    @staticmethod
    def opzioni_termini_processuali() -> List[Dict[str, str]]:
        """Modelli di termine gia' versionati nel motore ``pct.termini_processuali``."""

        return calc_termini_scadenza.modelli()

    def calcola_indennita_mediazione(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Indennita' dell'organismo di mediazione (D.M. 24 ottobre 2023, n. 150).

        Riusa il motore gia' versionato in ``pct.mediazione_dm150``: scaglioni,
        riduzione per la mediazione obbligatoria/demandata e maggiorazioni per
        accordo sono dati ministeriali gia' presenti nel repository, quindi qui
        non viene introdotto alcun valore nuovo.
        """
        from pct.mediazione_dm150 import (
            ESITO_PRIMO_INCONTRO_CON_ACCORDO,
            ESITO_PRIMO_INCONTRO_SENZA_ACCORDO,
            ESITO_SUCCESSIVI_CON_ACCORDO,
            ESITO_SUCCESSIVI_SENZA_ACCORDO,
            REGIME_OBBLIGATORIA,
            REGIME_VOLONTARIA,
            calcola_costi_mediazione_dm150,
        )

        esiti = {
            ESITO_PRIMO_INCONTRO_SENZA_ACCORDO,
            ESITO_PRIMO_INCONTRO_CON_ACCORDO,
            ESITO_SUCCESSIVI_SENZA_ACCORDO,
            ESITO_SUCCESSIVI_CON_ACCORDO,
        }
        indeterminabile = str(payload.get("med_valore_tipo", "")).strip().lower() == "indeterminabile"
        valore = _safe_float(payload.get("med_valore"))
        if not indeterminabile and valore <= 0:
            raise ValueError("Indica il valore della lite oppure seleziona il valore indeterminabile.")
        regime = str(payload.get("med_regime", "") or REGIME_VOLONTARIA).strip().lower()
        if regime not in {REGIME_VOLONTARIA, REGIME_OBBLIGATORIA}:
            raise ValueError("Regime di mediazione non riconosciuto.")
        esito = str(payload.get("med_esito", "") or ESITO_PRIMO_INCONTRO_SENZA_ACCORDO).strip().lower()
        if esito not in esiti:
            raise ValueError("Esito della mediazione non riconosciuto.")

        risultato = calcola_costi_mediazione_dm150(
            valore,
            regime=regime,
            esito=esito,
            art31_comma3_maggiorazione_20=str(payload.get("med_art31", "")).strip() in {"1", "true", "on", "si"},
            indeterminabile=indeterminabile,
        ).to_dict()
        risultato["sources"] = [
            {"title": risultato.get("riferimento_normativo", ""), "url": risultato.get("riferimento_url", "")},
        ]
        risultato.setdefault("notes", [])
        risultato.setdefault("warnings", [])
        risultato["notes"].append(
            "Importi dovuti all'organismo di mediazione: non comprendono il compenso del difensore, "
            "regolato dal D.M. 55/2014."
        )
        return risultato

    def calcola_pena_riti_alternativi(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return calc_pena_riti_alternativi.calcola(payload)

    def opzioni_pena_riti_alternativi(self) -> Dict[str, Any]:
        return calc_pena_riti_alternativi.opzioni()

    # ── Nuovi strumenti intelligenti ─────────────────────────────────────────

    def calcola_rivalutazione_istat(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Rivalutazione monetaria con l'indice ISTAT FOI."""
        importo = _safe_float(payload.get("riv_importo"))
        tipo_richiesto = _clean_text(payload.get("riv_tipo") or "foi").lower()
        tipo = "foi"
        anno_base = _safe_int(payload.get("riv_anno_base"))
        mese_base = _safe_int(payload.get("riv_mese_base"))
        anno_fine = _safe_int(payload.get("riv_anno_fine"))
        mese_fine = _safe_int(payload.get("riv_mese_fine"))

        if importo <= 0:
            raise ValueError("Inserisci un importo positivo.")
        if not (anno_base and mese_base):
            raise ValueError("Indica anno e mese di riferimento base.")
        indice_finale_automatico = False
        if not (anno_fine and mese_fine):
            # Senza mese finale si usa l'ultimo indice ufficiale pubblicato, dichiarandolo.
            ultimo = self.norme.istat_last_available(tipo)
            if not ultimo:
                raise ValueError("Indica anno e mese di rivalutazione finale.")
            anno_fine, mese_fine = int(ultimo["year"]), int(ultimo["month"])
            indice_finale_automatico = True
        if not (1 <= mese_base <= 12) or not (1 <= mese_fine <= 12):
            raise ValueError("Il mese deve essere compreso tra 1 e 12.")

        indice_base = self.norme.istat_index(tipo, anno_base, mese_base)
        indice_fine = self.norme.istat_index(tipo, anno_fine, mese_fine)

        tipo_label = "FOI (famiglie di operai e impiegati)" if tipo == "foi" else "NIC (intera collettivita nazionale)"
        source_code = "istat_indici_prezzi"
        sources = self._sources_for_codes(source_code, "istat_portale")
        warnings: List[str] = []
        notes: List[str] = []
        if indice_finale_automatico:
            notes.append(
                f"Mese finale non indicato: usato l'ultimo indice ISTAT pubblicato ({mese_fine:02d}/{anno_fine})."
            )

        if indice_base is None:
            raise ValueError(
                _messaggio_indice_istat_mancante(self.norme, tipo, anno_base, mese_base, "periodo di riferimento")
            )
        if indice_fine is None:
            raise ValueError(
                _messaggio_indice_istat_mancante(self.norme, tipo, anno_fine, mese_fine, "periodo di rivalutazione")
            )

        # Variazione «accertata dall'ISTAT»: pubblicata e applicata con un decimale
        # (servizio Rivaluta, comunicati mensili; collaudo normativo del 31/10/2026).
        variazione_perc = round(((indice_fine / indice_base) - 1) * 100, 1)
        importo_rivalutato = round(importo * (1 + variazione_perc / 100.0), 2)
        differenza = round(importo_rivalutato - importo, 2)

        mesi = {1:"gennaio",2:"febbraio",3:"marzo",4:"aprile",5:"maggio",6:"giugno",
                7:"luglio",8:"agosto",9:"settembre",10:"ottobre",11:"novembre",12:"dicembre"}
        notes.append(
            f"Variazione FOI: (({indice_fine} / {indice_base}) − 1) × 100, arrotondata a un decimale: "
            f"{variazione_perc:g}%. Importo rivalutato: {format_euro_it(importo)} × "
            f"(1 + {variazione_perc:g} / 100) = {format_euro_it(importo_rivalutato)}."
        )
        pubblicato_base = self.norme.istat_index_pubblicato(tipo, anno_base, mese_base) or {}
        pubblicato_fine = self.norme.istat_index_pubblicato(tipo, anno_fine, mese_fine) or {}
        notes.append(
            "Indici ISTAT FOI pubblicati: "
            f"{mesi.get(mese_base, mese_base)}/{anno_base} = {pubblicato_base.get('index')} "
            f"(base {pubblicato_base.get('base')}=100), "
            f"{mesi.get(mese_fine, mese_fine)}/{anno_fine} = {pubblicato_fine.get('index')} "
            f"(base {pubblicato_fine.get('base')}=100)."
        )
        if pubblicato_base.get("base") != pubblicato_fine.get("base"):
            notes.append(
                "I due indici appartengono a basi diverse: il rapporto e' calcolato dopo il "
                f"raccordo con il coefficiente ufficiale {self.norme.istat_coefficiente_raccordo(tipo)}, "
                "come indicato nel comunicato ISTAT."
            )
        notes.append(
            "Indice FOI al netto dei tabacchi: e' l'indice prescritto per l'adeguamento dei "
            "canoni di locazione (artt. 32 e 81 L. 392/1978) ed e' usato per la "
            "rivalutazione dei crediti di rilievo giuridico."
        )
        if tipo_richiesto == "nic":
            warnings.append("L'indice NIC non e' disponibile: per la rivalutazione monetaria di rilievo giuridico la legge indica il FOI al netto dei tabacchi (art. 81 L. 392/1978 per le locazioni, art. 150 disp. att. c.p.c. e art. 429, comma 3, c.p.c. per i crediti di lavoro). Il calcolo e' stato eseguito con il FOI.")

        if (anno_fine, mese_fine) < (anno_base, mese_base):
            notes.append(
                "Periodo a ritroso (mese finale anteriore al mese base): e' una devalutazione, cioe' "
                "l'importo espresso in moneta del mese finale."
            )
        elif variazione_perc < 0:
            warnings.append("La variazione è negativa (deflazione nel periodo): l'importo rivalutato è inferiore a quello originale.")

        return {
            "importo_originale": round(importo, 2),
            "importo_rivalutato": importo_rivalutato,
            "differenza": differenza,
            "variazione_perc": variazione_perc,
            "indice_base": indice_base,
            "indice_fine": indice_fine,
            "tipo": tipo,
            "tipo_label": tipo_label,
            "anno_base": anno_base,
            "mese_base": mese_base,
            "anno_fine": anno_fine,
            "mese_fine": mese_fine,
            "notes": notes,
            "warnings": warnings,
            "sources": sources,
        }

    def calcola_adeguamento_canone(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Adeguamento annuale del canone di locazione con indice ISTAT FOI (L. 431/1998)."""
        canone = _safe_float(payload.get("loc_canone"))
        perc_adeguamento = _safe_float(payload.get("loc_perc_adeguamento"), 75.0)
        anno_base = _safe_int(payload.get("loc_anno_base"))
        mese_base = _safe_int(payload.get("loc_mese_base"))
        anno_fine = _safe_int(payload.get("loc_anno_fine"))
        mese_fine = _safe_int(payload.get("loc_mese_fine"))

        if canone <= 0:
            raise ValueError("Inserisci un canone mensile positivo.")
        if not (anno_base and mese_base):
            raise ValueError("Indica anno e mese di stipula o ultimo aggiornamento.")
        if not (anno_fine and mese_fine):
            raise ValueError("Indica anno e mese di calcolo aggiornamento.")
        if not (1 <= mese_base <= 12) or not (1 <= mese_fine <= 12):
            raise ValueError("Il mese deve essere compreso tra 1 e 12.")
        if not (0 < perc_adeguamento <= 100):
            perc_adeguamento = 75.0

        indice_base = self.norme.istat_index("foi", anno_base, mese_base)
        indice_fine = self.norme.istat_index("foi", anno_fine, mese_fine)
        sources = self._sources_for_codes("istat_indici_prezzi", "legge_431_1998_locazioni")
        warnings: List[str] = []
        notes: List[str] = []

        if indice_base is None:
            raise ValueError(
                _messaggio_indice_istat_mancante(self.norme, "foi", anno_base, mese_base, "mese di riferimento del canone")
            )
        if indice_fine is None:
            raise ValueError(
                _messaggio_indice_istat_mancante(self.norme, "foi", anno_fine, mese_fine, "mese di aggiornamento del canone")
            )

        # Art. 32 L. 392/1978: variazione FOI «accertata dall'ISTAT», pubblicata con un decimale.
        variazione_foi = round(((indice_fine / indice_base) - 1) * 100, 1)
        variazione_applicata = round(variazione_foi * perc_adeguamento / 100.0, 4)
        incremento = round(canone * variazione_applicata / 100.0, 2)
        canone_aggiornato = round(canone + incremento, 2)
        canone_annuo = round(canone * 12, 2)
        canone_annuo_aggiornato = round(canone_aggiornato * 12, 2)

        mesi = {1:"gen",2:"feb",3:"mar",4:"apr",5:"mag",6:"giu",
                7:"lug",8:"ago",9:"set",10:"ott",11:"nov",12:"dic"}
        notes.append(
            f"Variazione FOI {mesi.get(mese_base)}/{anno_base}→{mesi.get(mese_fine)}/{anno_fine}: "
            f"{variazione_foi:+.2f}% × {perc_adeguamento:.0f}% = {variazione_applicata:+.2f}% applicato."
        )
        notes.append(
            f"Formula: {format_euro_it(canone)} + ({format_euro_it(canone)} × {variazione_applicata:.4f}/100) = {format_euro_it(canone_aggiornato)}/mese."
        )
        notes.append(
            "Il limite del 75% della variazione FOI è quello dell'art. 32 L. 392/1978 per le locazioni a uso "
            "diverso dall'abitativo. Nelle locazioni abitative a canone libero (art. 2, c. 1, L. 431/1998) "
            "l'aggiornamento è quello pattuito nel contratto; in quelle a canone concordato (art. 2, c. 3) lo "
            "fissano gli accordi territoriali."
        )
        pubblicato_base = self.norme.istat_index_pubblicato("foi", anno_base, mese_base) or {}
        pubblicato_fine = self.norme.istat_index_pubblicato("foi", anno_fine, mese_fine) or {}
        if pubblicato_base and pubblicato_fine and pubblicato_base.get("base") != pubblicato_fine.get("base"):
            coefficiente = self.norme.istat_coefficiente_raccordo("foi")
            notes.append(
                f"Indici FOI pubblicati: {pubblicato_base['index']} (base {pubblicato_base['base']}=100) e "
                f"{pubblicato_fine['index']} (base {pubblicato_fine['base']}=100). "
                f"Il rapporto è calcolato dopo il raccordo con coefficiente ISTAT {coefficiente}."
            )
        if perc_adeguamento > 75.0:
            warnings.append(
                f"Applicato il {perc_adeguamento:.0f}% della variazione FOI: nelle locazioni a uso diverso "
                "l'aumento non può superare il 75% (art. 32 L. 392/1978); verificare il contratto e il tipo di locazione."
            )
        notes.append(
            "Con la cedolare secca l'aggiornamento del canone, anche ISTAT, è sospeso per tutta la durata "
            "dell'opzione (art. 3, c. 11, D.Lgs. 23/2011)."
        )

        if variazione_foi < 0:
            warnings.append("La variazione FOI e negativa: il canone non puo essere ridotto in applicazione dell'adeguamento (salvo patto contrario).")

        return {
            "canone_originale": round(canone, 2),
            "canone_aggiornato": canone_aggiornato,
            "incremento_mensile": incremento,
            "canone_annuo": canone_annuo,
            "canone_annuo_aggiornato": canone_annuo_aggiornato,
            "variazione_foi": variazione_foi,
            "variazione_applicata": variazione_applicata,
            "perc_adeguamento": perc_adeguamento,
            "indice_base": indice_base,
            "indice_fine": indice_fine,
            "anno_base": anno_base,
            "mese_base": mese_base,
            "anno_fine": anno_fine,
            "mese_fine": mese_fine,
            "notes": notes,
            "warnings": warnings,
            "sources": sources,
        }

    def verifica_soglia_usura(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Verifica se un tasso applicato supera la soglia antiusura (L. 108/1996)."""
        tasso_applicato = _safe_float(payload.get("usura_tasso"))
        categoria_input = _clean_text(payload.get("usura_categoria") or "credito_personale")
        categoria = _normalize_usura_category(categoria_input)
        data_operazione = _parse_date(payload.get("usura_data")) or _today()

        if tasso_applicato < 0:
            raise ValueError("Inserisci un tasso percentuale non negativo.")

        soglia_data = self.norme.usura_soglia_per_categoria(categoria, data_operazione)
        categorie_disponibili = self.norme.usura_categorie()
        sources = self._sources_for_codes(
            "legge_108_1996_usura",
            "bancaditalia_tassi_usura",
            "mef_decreto_usura",
            "mef_tassi_usura_2026_q1",
            "mef_tassi_usura_2026_q2",
            "mef_tassi_usura_2026_q3",
            "mef_tassi_usura_2026_q4",
        )
        warnings: List[str] = []
        notes: List[str] = []

        if not soglia_data:
            categorie_labels = [f"{c['category']} — {c['label']}" for c in categorie_disponibili]
            raise ValueError(
                f"Categoria '{categoria_input}' non trovata nella tabella usura. "
                f"Categorie disponibili: {', '.join(categorie_labels[:5])}."
            )

        tegm = float(soglia_data.get("tegm", 0.0))
        soglia = float(soglia_data.get("soglia", 0.0))
        categoria_label = soglia_data.get("label", categoria)
        quarter = soglia_data.get("quarter", "")

        supera_soglia = tasso_applicato > soglia
        margine = round(soglia - tasso_applicato, 4)
        esito = "USURARIO" if supera_soglia else "REGOLARE"
        esito_classe = "danger" if supera_soglia else "success"

        if soglia_data.get("fuori_periodo"):
            # Fonti certe (collaudo del 31/10/2026): la soglia di un altro trimestre non decide
            # l'usurarietà. Senza il decreto del trimestre dell'operazione l'esito non si dà.
            esito = "NON_DETERMINABILE"
            esito_classe = "warning"
            supera_soglia = None
            warnings.append(
                _messaggio_periodo_scaduto(
                    self.norme.periodo_coperto("tasso_usura", data_operazione),
                    "Tassi soglia antiusura",
                    "ogni trimestre con decreto del Ministero dell'economia",
                )
            )
            warnings.append(
                f"Esito non determinabile: le soglie del trimestre dell'operazione non sono caricate. "
                f"I valori mostrati ({quarter}) sono solo di riferimento."
            )

        if categoria_input != categoria:
            notes.append(
                f"Categoria selezionata '{categoria_input}' ricondotta alla categoria ufficiale '{categoria}'."
            )
        notes.append(
            f"TEGM {quarter}: {tegm:.2f}%. Soglia = {tegm:.2f}% × 1,25 + 4 = {soglia:.2f}%."
        )
        notes.append(
            f"Tasso applicato {tasso_applicato:.2f}% {'SUPERA' if supera_soglia else 'rispetta' if supera_soglia is False else 'da confrontare con'} la soglia antiusura di {soglia:.2f}%."
        )

        if supera_soglia is None:
            pass
        elif supera_soglia:
            eccesso = round(tasso_applicato - soglia, 4)
            warnings.append(
                f"Il tasso applicato ({tasso_applicato:.2f}%) supera la soglia usura ({soglia:.2f}%) "
                f"di {eccesso:.2f} punti. Rischio nullita della clausola ex art. 1815 c.c. e L. 108/1996."
            )
        else:
            notes.append(
                f"Margine rispetto alla soglia: {abs(margine):.2f} punti percentuali sotto il limite."
            )

        notes.append(
            "L. 108/1996 come mod. D.L. 70/2011: soglia = TEGM × 1,25 + 4 pp. "
            "Verificare sempre il TEGM vigente al momento della stipula del contratto."
        )

        # Tutte le categorie per confronto
        categorie_rows = [
            {
                "category": c["category"],
                "label": c["label"],
                "tegm": float(c.get("tegm", 0)),
                "soglia": float(c.get("soglia", 0)),
                "is_selected": c["category"] == categoria,
            }
            for c in categorie_disponibili
        ]

        return {
            "tasso_applicato": tasso_applicato,
            "categoria": categoria,
            "categoria_input": categoria_input,
            "categoria_label": categoria_label,
            "tegm": tegm,
            "soglia": soglia,
            "quarter": quarter,
            "supera_soglia": supera_soglia,
            "margine": margine,
            "esito": esito,
            "esito_classe": esito_classe,
            "categorie": categorie_rows,
            "notes": notes,
            "warnings": warnings,
            "sources": sources,
        }

    def calcola_contributi_cassa_forense(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Contributi Cassa Forense secondo il Regolamento unico in vigore dal 2025.

        Calcolo in ``pct.calcolatori.cassa_forense`` (artt. 30-41 Regolamento unico della
        previdenza forense, G.U. n. 238 del 10/10/2024); valori per anno nella tabella
        ``contributi_cassa_forense`` verificata sulla tabella ufficiale Cassa Forense.
        """
        risultato = calc_cassa_forense.calcola(payload, self.norme, anno_corrente=_today().year)
        risultato["sources"] = self._sources_for_codes(
            "cassa_forense_regolamento_unico",
            "cassa_forense_note_mod5_2026",
            "cassa_forense_contributi_2026",
            "cassa_forense_portale",
            "cassa_forense_art11",
        )
        return risultato

    # ------------------------------------------------------------------ #
    #  NUOVO — Calcolo termini di prescrizione                           #
    # ------------------------------------------------------------------ #
    _TIPI_PRESCRIZIONE: Dict[str, Dict] = {
        "ordinaria_10": {
            "label": "Ordinaria — 10 anni",
            "anni": 10,
            "norma": "Art. 2946 c.c.",
            "esempi": "Crediti contrattuali generici, risarcimento danni da reato (se non speciale), azioni reali.",
        },
        "quinquennale_5": {
            "label": "Quinquennale — 5 anni",
            "anni": 5,
            "norma": "Art. 2948 c.c.",
            "esempi": "Canoni di locazione, rate, stipendi, corrispettivi periodici.",
        },
        "extracontrattuale_5": {
            "label": "Extracontrattuale — 5 anni",
            "anni": 5,
            "norma": "Art. 2947 c.c.",
            "esempi": "Risarcimento del danno da fatto illecito (lesioni, danni a cose).",
        },
        "cambiari_3": {
            "label": "Cambiali e assegni — 3 anni",
            "anni": 3,
            "norma": "Art. 94 L.C. / Art. 52 L.A.",
            "esempi": "Azione cartolare del portatore vs traente cambiale; assegni bancari.",
        },
        "assicurazioni_2": {
            "label": "Assicurazioni — 2 anni",
            "anni": 2,
            "norma": "Art. 2952 c.c.",
            "esempi": "Diritti derivanti dal contratto di assicurazione (vita: 10 anni).",
        },
        "breve_1": {
            "label": "Breve — 1 anno",
            "anni": 1,
            "norma": "Art. 2951 c.c.",
            "esempi": "Diritti derivanti da contratto di spedizione, di trasporto, vettori.",
        },
    }

    def calcola_prescrizione(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Calcola termini di prescrizione con gestione atti interruttivi."""
        from datetime import date as _date

        tipo = str(payload.get("presc_tipo", "ordinaria_10")).strip()
        data_decorrenza_raw = payload.get("presc_data_decorrenza", "")
        data_atto_raw = payload.get("presc_atto_interruttivo", "")
        descrizione = _clean_text(payload.get("presc_descrizione", ""))

        tipo_info = self._TIPI_PRESCRIZIONE.get(tipo)
        if not tipo_info:
            raise ValueError(f"Tipo di prescrizione non riconosciuto: {tipo!r}.")

        data_decorrenza = _parse_date(data_decorrenza_raw)
        if not data_decorrenza:
            raise ValueError("Indica la data di decorrenza (dies a quo).")

        anni = tipo_info["anni"]
        oggi = _today()

        def _add_years(d: _date, n: int) -> _date:
            try:
                scadenza = d.replace(year=d.year + n)
            except ValueError:
                # 29 feb su anno non bisestile
                scadenza = d.replace(year=d.year + n, day=28)
            # Art. 2963, c. 3, c.c. (collaudo normativo del 31/10/2026): se il termine scade
            # di domenica o in una festività nazionale è prorogato al primo giorno seguente
            # non festivo; il sabato non è festivo nel diritto civile sostanziale.
            from pct.termini_penali.calendario import festivo as _festivo

            while _festivo(scadenza):
                scadenza += timedelta(days=1)
            return scadenza

        data_scadenza = _add_years(data_decorrenza, anni)
        giorni_residui = (data_scadenza - oggi).days
        scaduta = oggi > data_scadenza

        # Atto interruttivo
        data_atto = _parse_date(data_atto_raw)
        data_scadenza_post = None
        giorni_residui_post = None
        if data_atto:
            data_scadenza_post = _add_years(data_atto, anni)
            giorni_residui_post = (data_scadenza_post - oggi).days

        # Calcola scadenza effettiva (con o senza interruzione)
        scadenza_eff = data_scadenza_post if data_atto else data_scadenza
        giorni_eff = giorni_residui_post if data_atto else giorni_residui
        scaduta_eff = oggi > scadenza_eff if scadenza_eff else scaduta

        warnings: List[str] = []
        notes: List[str] = []

        if scaduta_eff:
            warnings.append("⚠ Il termine di prescrizione risulta SCADUTO in base ai dati inseriti.")
        elif giorni_eff is not None and giorni_eff < 90:
            warnings.append(f"⚠ URGENTE — il termine scade tra {giorni_eff} giorni ({scadenza_eff.strftime('%d/%m/%Y')}). Valuta tempestivamente atti interruttivi.")

        notes.append(tipo_info["esempi"])
        notes.append(
            "La prescrizione si interrompe con qualsiasi atto idoneo: notifica citazione, decreto ingiuntivo, "
            "diffida raccomandata AR, riconoscimento del debitore, PEC con valore legale. "
            "Dalla data dell'atto interruttivo ricomincia a decorrere un nuovo termine integrale."
        )
        if tipo == "extracontrattuale_5":
            notes.append(
                "Se il fatto illecito costituisce reato, la prescrizione è quella del reato se più lunga "
                "(art. 2947 co. 3 c.c.)."
            )

        sources = [
            {"title": tipo_info["norma"], "url": "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:regio.decreto:1942-03-16;262"},
        ]

        return {
            "tipo": tipo,
            "tipo_label": tipo_info["label"],
            "norma": tipo_info["norma"],
            "anni_prescrizione": anni,
            "data_decorrenza": data_decorrenza.isoformat(),
            "data_scadenza": data_scadenza.isoformat(),
            "giorni_residui": giorni_residui,
            "data_atto_interruttivo": data_atto.isoformat() if data_atto else None,
            "data_scadenza_post_interruzione": data_scadenza_post.isoformat() if data_scadenza_post else None,
            "giorni_residui_post_interruzione": giorni_residui_post,
            "scaduta": scaduta_eff,
            "urgente": (not scaduta_eff and giorni_eff is not None and giorni_eff < 90),
            "descrizione": descrizione,
            "notes": notes,
            "warnings": warnings,
            "sources": sources,
        }

    # ------------------------------------------------------------------ #
    #  Liquidazione del danno biologico sulle tabelle vigenti             #
    # ------------------------------------------------------------------ #
    def calcola_danno_biologico(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Delega al pacchetto ``pct.calcolatori.danno_biologico``.

        La scelta della tabella (art. 139 cod. ass., tabella unica nazionale del
        D.P.R. 12/2025, tabelle milanesi) e i valori di liquidazione vivono nel
        pacchetto dedicato: qui resta solo l'ingresso applicativo.
        """
        return calc_danno_biologico.calcola(payload)

    # ------------------------------------------------------------------ #
    #  NUOVO — Imposta di registro atti giudiziari (DPR 131/1986)         #
    # ------------------------------------------------------------------ #
    _TIPI_ATTO_REGISTRO: Dict[str, Dict] = {
        "sentenza_condanna": {
            "label": "Sentenza di condanna (civile/penale)",
            "aliquota": 0.03,
            "minimo": 200.0,
            "fisso": False,
            "norma": "Art. 8 co. 1 lett. b) Tariffa DPR 131/1986",
            "note": "Aliquota del 3% sul valore della condanna (art. 8, comma 1, lett. b, Tariffa). L'atto si registra anche se impugnato o ancora impugnabile, salvo conguaglio o rimborso (art. 8, nota I, Tariffa; art. 37 D.P.R. 131/1986).",
        },
        "sentenza_immobili": {
            "label": "Sentenza su trasferimento immobili",
            "aliquota": 0.09,
            "minimo": 1_000.0,
            "fisso": False,
            "norma": "Art. 1 Tariffa DPR 131/1986 (2ª parte), richiamo art. 8",
            "note": "Per sentenze costitutive di diritti reali su immobili l'aliquota è quella dell'atto (9% su abitazioni, 12% su terreni agricoli).",
        },
        "decreto_ingiuntivo": {
            "label": "Decreto ingiuntivo non ancora esecutivo",
            "aliquota": 0.0,
            "minimo": 0.0,
            "fisso": True,
            "norma": "Art. 8 co. 1 Tariffa DPR 131/1986 (tassa i decreti ingiuntivi esecutivi)",
            "note": "Il decreto ingiuntivo non ancora esecutivo non si registra: l'art. 8 della Tariffa colpisce i decreti ingiuntivi esecutivi. Quando diventa esecutivo (provvisoria esecuzione o mancata opposizione) sconta il 3% sul valore.",
        },
        "decreto_ingiuntivo_definitivo": {
            "label": "Decreto ingiuntivo definitivo (non opposto)",
            "aliquota": 0.03,
            "minimo": 200.0,
            "fisso": False,
            "norma": "Art. 8 co. 1 lett. b) Tariffa DPR 131/1986",
            "note": "Decorsi i termini di opposizione senza impugnazione, il DI è assimilato a sentenza di condanna e sconta il 3%.",
        },
        "verbale_conciliazione": {
            "label": "Verbale di conciliazione (accordo)",
            "aliquota": 0.03,
            "minimo": 200.0,
            "fisso": False,
            "norma": "Art. 9 Tariffa DPR 131/1986 (prestazioni a contenuto patrimoniale); art. 11 se privo di contenuto patrimoniale",
            "note": "Il verbale di conciliazione con prestazioni a contenuto patrimoniale sconta il 3% (art. 9 Tariffa); senza contenuto patrimoniale l'imposta è fissa di €200 (art. 11 Tariffa). Il verbale di accordo raggiunto in mediazione è esente dall'imposta di registro entro il limite di valore di €100.000 (art. 17, comma 3, D.Lgs. 28/2010).",
        },
        "lodo_arbitrale": {
            "label": "Lodo arbitrale",
            "aliquota": 0.03,
            "minimo": 200.0,
            "fisso": False,
            "norma": "Art. 8 co. 1 lett. b) Tariffa DPR 131/1986 (lodo di condanna)",
            "note": "Il lodo sconta l'imposta secondo il contenuto, con le misure dell'art. 8 della Tariffa: 3% se reca condanna (lett. b), 1% se accerta diritti a contenuto patrimoniale (lett. c), €200 negli altri casi (lett. d).",
        },
        "sentenza_separazione": {
            "label": "Sentenza/provvedimento di separazione o divorzio",
            "aliquota": 0.0,
            "minimo": 0.0,
            "fisso": True,
            "norma": "Art. 19 L. 74/1987 — esenzione",
            "note": "Gli atti del procedimento di separazione e divorzio sono esenti da imposte di bollo e registro ex art. 19 L. 74/1987.",
        },
    }

    def calcola_imposta_registro(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Calcola l'imposta di registro per atti giudiziari (DPR 131/1986)."""
        tipo = str(payload.get("reg_tipo_atto", "sentenza_condanna")).strip()
        valore = _safe_float(payload.get("reg_valore", 0))
        parti = _safe_int(payload.get("reg_parti", 2))

        info = self._TIPI_ATTO_REGISTRO.get(tipo)
        if not info:
            raise ValueError(f"Tipo di atto non riconosciuto: {tipo!r}.")

        warnings: List[str] = []
        notes: List[str] = []

        if info.get("fisso"):
            imposta = info["minimo"]
            aliquota_eff = 0.0
        else:
            if valore <= 0 and not info.get("fisso"):
                warnings.append("Nessun valore indicato: verrà applicato il minimo di €200,00.")
                valore = 0.0
            calcolata = round(valore * info["aliquota"], 2) if valore > 0 else 0.0
            imposta = max(calcolata, info["minimo"])
            aliquota_eff = info["aliquota"] * 100

        # Ripartizione tra parti (solidale)
        quota_parte = round(imposta / max(parti, 1), 2)

        if tipo == "sentenza_separazione":
            notes.append("Atto esente da imposta di registro e di bollo (art. 19 L. 74/1987, esteso alla separazione da Corte cost. 154/1999).")
        else:
            notes.append(info["note"])
            notes.append(
                "Gli atti giudiziari si registrano su richiesta della cancelleria (art. 10, lett. c, D.P.R. 131/1986): "
                "la parte non deve chiedere la registrazione, ma paga l'imposta dopo l'avviso di liquidazione "
                "dell'Agenzia delle Entrate."
            )
            notes.append(
                "L'imposta è dovuta in solido da tutte le parti in causa (art. 57 D.P.R. 131/1986): la quota per parte "
                "indica solo la ripartizione interna, non limita quanto l'Agenzia può chiedere a ciascuna."
            )
            if tipo in {"sentenza_condanna", "decreto_ingiuntivo_definitivo", "lodo_arbitrale"}:
                warnings.append(
                    "Se la condanna riguarda corrispettivi di operazioni soggette a IVA, l'imposta di registro è dovuta "
                    "in misura fissa (principio di alternatività, art. 40 D.P.R. 131/1986)."
                )

        if imposta > info["minimo"] and not info.get("fisso"):
            notes.append(f"Importo calcolato: {aliquota_eff:.1f}% × {format_euro_it(valore)} = {format_euro_it(imposta)}.")

        sources = [
            {"title": "DPR 131/1986 — Tariffa Parte I", "url": "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:decreto.del.presidente.della.repubblica:1986-04-26;131"},
            {"title": "Circolare AE n. 2/2014", "url": "https://www.agenziaentrate.gov.it"},
        ]

        return {
            "tipo": tipo,
            "tipo_label": info["label"],
            "norma": info["norma"],
            "valore": round(valore, 2),
            "aliquota_pct": aliquota_eff,
            "imposta": round(imposta, 2),
            "minimo_fisso": info["minimo"],
            "fisso": info.get("fisso", False),
            "parti": parti,
            "quota_parte": quota_parte,
            "notes": notes,
            "warnings": warnings,
            "sources": sources,
        }

    def calcola_tfr(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """TFR con rivalutazione annua ISTAT e trattenuta dello 0,50% (pct/calcolatori/tfr.py)."""
        from pct.calcolatori import tfr as calc_tfr

        risultato = calc_tfr.calcola(payload, self.norme)
        risultato["sources"] = self._sources_for_codes("istat_indici_prezzi", "normattiva_portale")
        return risultato

    def calcola_onorari_forensi(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        materia_key = _clean_text(payload.get("onorari_materia") or "CIVILE_COGN")
        grado_key = _clean_text(payload.get("onorari_grado") or "TRIBUNALE")
        complessita = _clean_text(payload.get("onorari_complessita") or "media").lower()
        valore = _safe_float(payload.get("onorari_valore"))
        bonus_telematico = _safe_bool(payload.get("onorari_bonus_telematico"))
        includi_spese_generali = _safe_bool(payload.get("onorari_includi_spese_generali"), True)
        cliente_qualificato = _safe_bool(payload.get("onorari_cliente_qualificato"))
        convenzione_predisposta_avvocato = _safe_bool(payload.get("onorari_convenzione_predisposta_avvocato"))
        equo_compenso_verificato = _safe_bool(payload.get("onorari_equo_compenso_verificato"))
        informativa_scritta = _safe_bool(payload.get("onorari_informativa_scritta"))
        fasi_keys = _getlist(payload, "onorari_fasi") or ["STUDIO", "INTRODUTTIVA", "ISTRUTTORIA", "DECISIONALE"]

        try:
            materia = Materia[materia_key]
        except KeyError as exc:
            raise ValueError("Materia forense non riconosciuta.") from exc
        try:
            grado = Grado[grado_key]
        except KeyError as exc:
            raise ValueError("Grado forense non riconosciuto.") from exc

        fasi: List[Fase] = []
        for fase_key in fasi_keys:
            if fase_key in Fase.__members__:
                fasi.append(Fase[fase_key])
        if not fasi:
            raise ValueError("Seleziona almeno una fase per il calcolo degli onorari.")

        risultato = calcola_compenso(
            materia=materia,
            grado=grado,
            valore=valore,
            fasi=fasi,
            bonus_telematico=bonus_telematico,
            includi_spese_generali=includi_spese_generali,
            complessita=complessita,
        )

        riepiloghi = {
            "minimo": risultato.riepilogo_livello("minimo"),
            "base": risultato.riepilogo_livello("base"),
            "massimo": risultato.riepilogo_livello("massimo"),
        }
        livello_suggerito = {
            "bassa": "minimo",
            "media": "base",
            "alta": "massimo",
        }.get(complessita, "base")
        fase_rows = [
            {
                "fase": etichetta_fase(fase),
                "minimo": valori[0],
                "base": valori[1],
                "massimo": valori[2],
            }
            for fase, valori in risultato.dettaglio.items()
        ]

        note_parts = [part.strip() for part in risultato.note.split(". ") if part.strip()]
        warnings: List[str] = []
        presidi_deontologici: List[Dict[str, Any]] = [
            {
                "code": "art_27_informazione_cliente",
                "label": "Informativa chiara al cliente",
                "status": "da_documentare" if not informativa_scritta else "documentata",
                "source": "Codice Deontologico Forense art. 27",
            }
        ]
        if cliente_qualificato:
            presidi_deontologici.append(
                {
                    "code": "art_25bis_cliente_qualificato",
                    "label": "Cliente soggetto a equo compenso",
                    "status": "verificato" if equo_compenso_verificato else "da_verificare",
                    "source": "Codice Deontologico Forense art. 25-bis",
                }
            )
            if not equo_compenso_verificato:
                warnings.append(
                    "Cliente qualificato indicato: verificare che il compenso sia giusto, equo, proporzionato e determinato secondo i parametri forensi vigenti."
                )
            if convenzione_predisposta_avvocato:
                presidi_deontologici.append(
                    {
                        "code": "art_25bis_informativa_scritta",
                        "label": "Avviso scritto su equo compenso",
                        "status": "documentato" if informativa_scritta else "da_documentare",
                        "source": "Codice Deontologico Forense art. 25-bis, comma 2",
                    }
                )
                if not informativa_scritta:
                    warnings.append(
                        "Convenzione predisposta dall'avvocato: predisporre avviso scritto sul rispetto dei criteri di equo compenso e conservarlo nel fascicolo."
                    )
        else:
            note_parts.append(
                "Il presidio art. 25-bis CDF è stato valutato come non applicabile ai clienti diversi da banche, assicurazioni, grandi imprese, pubblica amministrazione e società a partecipazione pubblica indicate dalla norma."
            )
        if not informativa_scritta:
            warnings.append(
                "Documentare l'informativa al cliente sul costo prevedibile della prestazione e sulle principali voci economiche."
            )

        return {
            "materia": materia.name,
            "materia_label": risultato.materia,
            "grado": grado.name,
            "grado_label": risultato.grado,
            "complessita": complessita,
            "valore_input": round(valore, 2),
            "valore_calcolo": round(risultato.valore_calcolo, 2),
            "scaglione": risultato.scaglione,
            "bonus_telematico": bonus_telematico,
            "includi_spese_generali": includi_spese_generali,
            "fasi": [fase.value for fase in fasi],
            "fase_rows": fase_rows,
            "riepiloghi": riepiloghi,
            "livello_suggerito": livello_suggerito,
            "riepilogo_suggerito": riepiloghi[livello_suggerito],
            "cliente_qualificato": cliente_qualificato,
            "convenzione_predisposta_avvocato": convenzione_predisposta_avvocato,
            "equo_compenso_verificato": equo_compenso_verificato,
            "informativa_scritta": informativa_scritta,
            "presidi_deontologici": presidi_deontologici,
            "notes": note_parts,
            "warnings": warnings,
            "sources": self._sources_for_codes(
                "legge_forense_247_2012",
                "dm_55_2014_parametri",
                "dm_147_2022_parametri",
                "equo_compenso_49_2023",
                "cnf_portale",
                "codice_deontologico_cnf",
                "cdf_art25bis_gazzetta_2026",
                "cdf_circolare_1c_2026",
            ),
        }

    def calcola_custodia_cautelare(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        data_esecuzione = _parse_date(payload.get("custodia_data_esecuzione"))
        data_istanza_riesame = _parse_date(payload.get("custodia_data_istanza_riesame"))
        data_decisione_riesame = _parse_date(payload.get("custodia_data_decisione_riesame"))
        tipo_misura = _clean_text(payload.get("custodia_tipo_misura") or "carcere")

        if not data_esecuzione:
            raise ValueError("Inserisci una data di esecuzione valida della misura.")

        oggi = _today()
        # Collaudo normativo del 31/10/2026.
        # Art. 172, c. 3, c.p.p.: il termine a giorni che scade di domenica o in giorno festivo
        # è prorogato di diritto al giorno successivo non festivo (il sabato non è festivo).
        from pct.termini_penali.calendario import festivo as _festivo

        def _proroga(giorno: date) -> date:
            while _festivo(giorno):
                giorno += timedelta(days=1)
            return giorno

        # Art. 294, cc. 1 e 1-bis, c.p.p.: interrogatorio entro 5 giorni solo per la custodia
        # in carcere, entro 10 giorni per le altre misure cautelari.
        giorni_interrogatorio = 5 if tipo_misura == "carcere" else 10
        interrogatorio_entra = _proroga(data_esecuzione + timedelta(days=giorni_interrogatorio))
        riesame_entra = _proroga(data_esecuzione + timedelta(days=10))
        # Art. 309, cc. 5 e 9, c.p.p.: i 10 giorni per la decisione decorrono dalla ricezione
        # degli atti, non dall'istanza: la data mostrata è soltanto una stima.
        decisione_entra = _proroga(data_istanza_riesame + timedelta(days=10)) if data_istanza_riesame else None
        deposito_entra = _proroga(data_decisione_riesame + timedelta(days=30)) if data_decisione_riesame else None

        warnings: List[str] = []
        if decisione_entra:
            warnings.append(
                "La data di decisione sul riesame è una stima: i 10 giorni decorrono dalla ricezione "
                "degli atti da parte del tribunale (art. 309, cc. 5 e 9, c.p.p.), non dalla data dell'istanza."
            )
        if oggi > interrogatorio_entra:
            warnings.append("Il termine ordinario per l'interrogatorio di garanzia risulta superato.")
        if oggi > riesame_entra and not data_istanza_riesame:
            warnings.append("La finestra ordinaria per l'istanza di riesame risulta decorso.")
        if decisione_entra and oggi > decisione_entra and not data_decisione_riesame:
            warnings.append("Il termine per la decisione sul riesame appare scaduto rispetto alla data indicata.")

        timeline = [
            {"label": "Esecuzione misura", "date": data_esecuzione.isoformat(), "date_it": _fmt_date_it(data_esecuzione)},
            {"label": "Interrogatorio di garanzia entro", "date": interrogatorio_entra.isoformat(), "date_it": _fmt_date_it(interrogatorio_entra)},
            {"label": "Istanza di riesame entro", "date": riesame_entra.isoformat(), "date_it": _fmt_date_it(riesame_entra)},
        ]
        if data_istanza_riesame:
            timeline.append({"label": "Istanza di riesame depositata", "date": data_istanza_riesame.isoformat(), "date_it": _fmt_date_it(data_istanza_riesame)})
        if decisione_entra:
            timeline.append({"label": "Decisione sul riesame entro (stima)", "date": decisione_entra.isoformat(), "date_it": _fmt_date_it(decisione_entra)})
        if data_decisione_riesame:
            timeline.append({"label": "Decisione sul riesame", "date": data_decisione_riesame.isoformat(), "date_it": _fmt_date_it(data_decisione_riesame)})
        if deposito_entra:
            timeline.append({"label": "Deposito motivazione entro", "date": deposito_entra.isoformat(), "date_it": _fmt_date_it(deposito_entra)})

        misura_label = {
            "carcere": "Custodia in carcere",
            "domiciliari": "Arresti domiciliari",
            "altro": "Altra misura custodiale",
        }.get(tipo_misura, "Misura custodiale")

        return {
            "tipo_misura": tipo_misura,
            "tipo_misura_label": misura_label,
            "data_esecuzione": data_esecuzione.isoformat(),
            "data_esecuzione_it": _fmt_date_it(data_esecuzione),
            "giorni_decorsi": max(0, (oggi - data_esecuzione).days),
            "interrogatorio_entra": interrogatorio_entra.isoformat(),
            "interrogatorio_entra_it": _fmt_date_it(interrogatorio_entra),
            "riesame_entra": riesame_entra.isoformat(),
            "riesame_entra_it": _fmt_date_it(riesame_entra),
            "decisione_entra": decisione_entra.isoformat() if decisione_entra else "",
            "decisione_entra_it": _fmt_date_it(decisione_entra) if decisione_entra else "n/d",
            "deposito_entra": deposito_entra.isoformat() if deposito_entra else "",
            "deposito_entra_it": _fmt_date_it(deposito_entra) if deposito_entra else "n/d",
            "timeline": timeline,
            "notes": [
                "Scansione operativa costruita sui termini essenziali di interrogatorio di garanzia, riesame e deposito motivazione.",
                "Il modulo non sostituisce il controllo sul titolo custodiale concreto, sui termini speciali e sulle eventuali sospensioni processuali.",
            ],
            "warnings": warnings,
            "sources": self._sources_for_codes("normattiva_portale", "cassazione_portale"),
        }

    # Limiti di plausibilita' del calcolo della prescrizione penale. Non sono
    # soglie di legge ma confini oltre i quali l'input non descrive piu' un
    # reato: senza di essi un valore digitato male faceva uscire la data dal
    # calendario e il modulo rispondeva con un errore generico.
    PRESC_MASSIMO_EDITTALE_ANNI = 50
    PRESC_COEFF_MASSIMO = 4.0
    PRESC_SOSPENSIONE_MASSIMA_GIORNI = 7305  # vent'anni

    def calcola_prescrizione_penale(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        data_fatto = _parse_date(payload.get("presc_data_fatto"))
        if not data_fatto:
            raise ValueError("Inserisci una data del fatto valida.")

        ergastolo = _safe_bool(payload.get("presc_ergastolo"))
        contravvenzione = _safe_bool(payload.get("presc_contravvenzione"))
        raddoppio = _safe_bool(payload.get("presc_raddoppio"))
        massimo_anni = max(0, _safe_int(payload.get("presc_massimo_edittale_anni")))
        massimo_mesi = max(0, _safe_int(payload.get("presc_massimo_edittale_mesi")))
        coeff_interruzione = max(1.0, _safe_float(payload.get("presc_coeff_interruzione"), 1.25))
        giorni_sospensione = max(0, _safe_int(payload.get("presc_giorni_sospensione")))

        if massimo_anni > self.PRESC_MASSIMO_EDITTALE_ANNI:
            raise ValueError(
                f"Il massimo edittale indicato ({massimo_anni} anni) non corrisponde a una pena "
                "detentiva temporanea: la reclusione arriva a ventiquattro anni (art. 23 c.p.), "
                "elevabili dalle aggravanti ad effetto speciale. Se il reato e' punito con "
                "l'ergastolo seleziona l'apposita opzione: la prescrizione non lo estingue "
                "(art. 157, ultimo comma, c.p.)."
            )
        if coeff_interruzione > self.PRESC_COEFF_MASSIMO:
            raise ValueError(
                "Coefficiente di interruzione non plausibile. L'art. 161, secondo comma, c.p. "
                "limita l'aumento a un quarto (1,25), alla meta' (1,50), a due terzi (1,67) o al "
                "doppio (2,00) secondo i casi; il limite non opera per i reati dell'art. 51, commi "
                "3-bis e 3-quater, c.p.p."
            )
        if giorni_sospensione > self.PRESC_SOSPENSIONE_MASSIMA_GIORNI:
            raise ValueError(
                "I giorni di sospensione indicati superano i vent'anni: verifica il dato, perche' "
                "la sospensione si somma al termine e ne sposta la scadenza."
            )

        notes: List[str] = []
        warnings: List[str] = []

        if ergastolo:
            # Art. 157, ultimo comma, c.p.: nessuna data da calcolare.
            return {
                "data_fatto": data_fatto.isoformat(),
                "data_fatto_it": _fmt_date_it(data_fatto),
                "contravvenzione": False,
                "regime_label": "Delitto punito con l'ergastolo",
                "imprescrittibile": True,
                "massimo_edittale_anni": 0.0,
                "termine_base_anni": 0.0,
                "coeff_interruzione": round(coeff_interruzione, 2),
                "giorni_sospensione": giorni_sospensione,
                "data_prescrizione_base": "",
                "data_prescrizione_base_it": "",
                "data_prescrizione_massima": "",
                "data_prescrizione_massima_it": "",
                "notes": [
                    "La prescrizione non estingue i reati per i quali la legge prevede la pena "
                    "dell'ergastolo, anche come effetto dell'applicazione di circostanze "
                    "aggravanti (art. 157, ultimo comma, c.p.).",
                ],
                "warnings": [
                    "Verifica che l'ergastolo sia effettivamente previsto per il fatto contestato: "
                    "se la pena e' temporanea il termine va calcolato sul massimo edittale.",
                ],
                "sources": self._sources_for_codes("normattiva_portale", "cassazione_portale"),
            }

        massimo_edittale = massimo_anni + (massimo_mesi / 12.0)
        minimo_legale = 4.0 if contravvenzione else 6.0
        termine_base_anni = max(massimo_edittale, minimo_legale)
        if massimo_edittale < minimo_legale:
            notes.append(
                f"Massimo edittale inferiore al minimo di legge: applicato il termine di "
                f"{minimo_legale:.0f} anni previsto dall'art. 157, primo comma, c.p. "
                f"per {'le contravvenzioni' if contravvenzione else 'i delitti'}."
            )
        if raddoppio:
            # Art. 157, commi 6 e 7, c.p.: il raddoppio opera sul termine, non
            # sul massimo edittale, quindi va applicato dopo il minimo di legge.
            termine_base_anni *= 2
            notes.append(
                "Termine raddoppiato ai sensi dell'art. 157, commi 6 e 7, c.p. (fra gli altri: "
                "artt. 449, 589, commi 2 e 3, 589-bis, 572, delitti del titolo VI-bis, reati "
                "dell'art. 51, commi 3-bis e 3-quater, c.p.p. e reati sessuali ivi richiamati)."
            )

        from fractions import Fraction

        from pct.termini_penali import prescrizione as regimi

        scelta = regimi.coefficiente(payload)
        if scelta is not None:
            coeff_frazione, etichetta_interruzione = scelta
        else:
            coeff_frazione = Fraction(coeff_interruzione).limit_denominator(12)
            etichetta_interruzione = f"Coefficiente indicato: {float(coeff_frazione):.2f}"
        mesi_base = Fraction(round(termine_base_anni * 12 * 1000), 1000)
        data_prescrizione_base = regimi.aggiungi_periodo(data_fatto, mesi_base) + timedelta(days=giorni_sospensione)
        if coeff_frazione is None:
            data_prescrizione_massima = None
            notes.append("Reati dell'art. 51, commi 3-bis e 3-quater, c.p.p.: l'interruzione non ha limite massimo "
                         "(art. 161, secondo comma, c.p.); il termine riparte da ogni atto interruttivo.")
        else:
            data_prescrizione_massima = regimi.aggiungi_periodo(data_fatto, mesi_base * coeff_frazione) + timedelta(days=giorni_sospensione)
        dopo = regimi.dopo_la_sentenza(data_fatto, payload, data_prescrizione_massima)
        if dopo["giorni_aggiunti"] and data_prescrizione_massima:
            data_prescrizione_massima += timedelta(days=dopo["giorni_aggiunti"])
            data_prescrizione_base += timedelta(days=dopo["giorni_aggiunti"])
        notes.extend(
            [
                "Termine base calcolato sul massimo edittale indicato, con la soglia minima di sei "
                "anni per i delitti e quattro per le contravvenzioni (art. 157, primo comma, c.p.).",
                "Anni e mesi si contano a calendario dalla data del fatto; una frazione di mese residua vale "
                "trenta giorni. Il termine massimo applica l'aumento per interruzione e somma le sospensioni "
                "(artt. 159 e 161 c.p.).",
                "Il termine decorre dal giorno della consumazione; per il reato tentato dal giorno "
                "dell'ultimo atto, per il permanente dalla cessazione della permanenza "
                "(art. 158 c.p.): la data indicata va scelta di conseguenza.",
                *dopo["note"],
            ]
        )
        warnings.append(
            "Verificare sempre discipline speciali, recidiva, atti interruttivi effettivi e "
            "sospensioni normativamente tipizzate: il modulo applica i parametri dichiarati, non "
            "ricostruisce il procedimento."
        )
        warnings.extend(dopo["avvisi"])
        if not raddoppio:
            warnings.append(
                "Raddoppio dei termini non applicato: controlla se il reato rientra fra quelli "
                "dell'art. 157, commi 6 e 7, c.p."
            )

        risultato = {
            "data_fatto": data_fatto.isoformat(),
            "data_fatto_it": _fmt_date_it(data_fatto),
            "contravvenzione": contravvenzione,
            "regime_label": "Contravvenzione" if contravvenzione else "Delitto",
            "regime_dopo_sentenza": dopo.get("etichetta", ""),
            "imprescrittibile": False,
            "raddoppio": raddoppio,
            "massimo_edittale_anni": round(massimo_edittale, 2),
            "termine_base_anni": round(termine_base_anni, 2),
            "interruzione": etichetta_interruzione,
            "coeff_interruzione": round(float(coeff_frazione), 2) if coeff_frazione is not None else "senza limite",
            "giorni_sospensione": giorni_sospensione + dopo["giorni_aggiunti"],
            "data_prescrizione_base": data_prescrizione_base.isoformat(),
            "data_prescrizione_base_it": _fmt_date_it(data_prescrizione_base),
            "data_prescrizione_massima": data_prescrizione_massima.isoformat() if data_prescrizione_massima else "",
            "data_prescrizione_massima_it": _fmt_date_it(data_prescrizione_massima) if data_prescrizione_massima else "senza limite",
            "effetto_sentenza_primo_grado": dopo.get("blocco", ""),
            "sospensioni_dopo_condanna": dopo["periodi"],
            "notes": notes,
            "warnings": warnings,
            "sources": self._sources_for_codes("normattiva_portale", "cassazione_portale"),
        }
        if data_prescrizione_massima and not dopo.get("cessata"):
            risultato["scadenze_proposte"] = [{"titolo": "Prescrizione massima del reato (art. 161 c.p.)",
                                               "data": data_prescrizione_massima.isoformat(), "norma": "artt. 157-161 c.p."}]
        return risultato

    def calcola_termini_penali(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        from pct.termini_penali import impugnazioni

        return {**impugnazioni.calcola(payload), "sources": self._sources_for_codes("normattiva_portale", "cassazione_portale")}

    def calcola_indagini_preliminari(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        from pct.termini_penali import indagini

        return {**indagini.calcola(payload), "sources": self._sources_for_codes("normattiva_portale")}

    def calcola_custodia_durata(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        from pct.termini_penali import custodia

        return {**custodia.calcola(payload), "sources": self._sources_for_codes("normattiva_portale", "cassazione_portale")}

    def calcola_improcedibilita_penale(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        from pct.termini_penali import improcedibilita

        return {**improcedibilita.calcola(payload), "sources": self._sources_for_codes("normattiva_portale", "cassazione_portale")}

    def calcola_successione_legittima(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        asse = _safe_float(payload.get("successione_asse"))
        coniuge = _safe_bool(payload.get("successione_coniuge"))
        figli = max(0, _safe_int(payload.get("successione_figli")))
        ascendenti = max(0, _safe_int(payload.get("successione_ascendenti")))
        fratelli = max(0, _safe_int(payload.get("successione_fratelli")))

        if asse <= 0:
            raise ValueError("Inserisci un asse ereditario positivo.")
        if not any([coniuge, figli, ascendenti, fratelli]):
            raise ValueError("Indica almeno una categoria di eredi per il riparto.")

        rows: List[Dict[str, Any]] = []
        notes: List[str] = []

        def _append_row(label: str, quota: float, count: int = 1, detail: str = "") -> None:
            importo = round(asse * quota, 2)
            rows.append(
                {
                    "label": label,
                    "quota_percent": round(quota * 100, 2),
                    "importo": importo,
                    "count": count,
                    "per_testa": round(importo / count, 2) if count else importo,
                    "detail": detail,
                }
            )

        if coniuge and figli == 0 and ascendenti == 0 and fratelli == 0:
            _append_row("Coniuge", 1.0)
        elif figli > 0 and not coniuge:
            _append_row("Figli", 1.0, figli, "Riparto in parti uguali tra i figli.")
        elif coniuge and figli == 1:
            _append_row("Coniuge", 0.5)
            _append_row("Figlio", 0.5)
        elif coniuge and figli > 1:
            _append_row("Coniuge", 1 / 3)
            _append_row("Figli", 2 / 3, figli, "Quota dei figli ripartita in parti uguali.")
        elif coniuge and figli == 0 and (ascendenti > 0 or fratelli > 0):
            _append_row("Coniuge", 2 / 3)
            if ascendenti > 0 and fratelli == 0:
                _append_row("Ascendenti", 1 / 3, ascendenti, "Quota della linea ascendente.")
            elif fratelli > 0 and ascendenti == 0:
                _append_row("Fratelli", 1 / 3, fratelli, "Quota dei collaterali in parti uguali.")
            else:
                # Art. 582 c.c. (collaudo normativo del 31/10/2026): il terzo residuo va ad
                # ascendenti e fratelli secondo l'art. 571 (per capi, ai genitori almeno la metà),
                # salvo in ogni caso agli ascendenti il diritto a un quarto dell'eredità.
                residuo = 1 / 3
                quota_asc = max(residuo * max(ascendenti / (ascendenti + fratelli), 0.5), 1 / 4)
                _append_row("Ascendenti", quota_asc, ascendenti,
                            "Terzo residuo ripartito per capi con i fratelli; agli ascendenti almeno la metà del terzo "
                            "e in ogni caso un quarto dell'eredità (artt. 571 e 582 c.c.).")
                _append_row("Fratelli", residuo - quota_asc, fratelli,
                            "Parte del terzo residuo che resta ai fratelli, in parti uguali (artt. 571 e 582 c.c.).")
        elif not coniuge and figli == 0 and ascendenti > 0 and fratelli == 0:
            _append_row("Ascendenti", 1.0, ascendenti, "Riparto in parti uguali nella linea ascendente indicata.")
        elif not coniuge and figli == 0 and fratelli > 0 and ascendenti == 0:
            _append_row("Fratelli", 1.0, fratelli, "Riparto in parti uguali tra i fratelli indicati.")
        elif not coniuge and figli == 0 and ascendenti > 0 and fratelli > 0:
            # Art. 571, c. 1, c.c. (collaudo normativo del 31/10/2026): genitori e fratelli
            # succedono per capi, ma ai genitori spetta in ogni caso almeno la metà dell'eredità.
            quota_asc = max(ascendenti / (ascendenti + fratelli), 0.5)
            _append_row("Ascendenti", quota_asc, ascendenti,
                        "Riparto per capi con i fratelli; ai genitori almeno la metà dell'eredità (art. 571, c. 1, c.c.).")
            _append_row("Fratelli", 1.0 - quota_asc, fratelli,
                        "Parte che resta ai fratelli, in parti uguali (art. 571, c. 1, c.c.).")
        else:
            _append_row("Ascendenti e fratelli", 1.0, max(1, ascendenti + fratelli), "Riparto aggregato per scenario misto da verificare puntualmente.")
            notes.append("Scenario misto collaterali/ascendenti trattato come quota aggregata per evitare semplificazioni scorrette.")

        quota_tot = round(sum(row["quota_percent"] for row in rows), 2)
        return {
            "asse": round(asse, 2),
            "rows": rows,
            "quota_totale_percent": quota_tot,
            "notes": notes + [
                "Modulo pensato per riparti legittimi standard. Non gestisce rappresentazione, collaterali ulteriori, quote di riserva o istituti successori speciali.",
            ],
            "warnings": [],
            "sources": self._sources_for_codes("normattiva_portale"),
        }

    def calcola_cedolare_secca(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        canone_annuo = _safe_float(payload.get("cedolare_canone_annuo"))
        aliquota = _safe_float(payload.get("cedolare_aliquota"), 21.0)
        annualita = max(1, _safe_int(payload.get("cedolare_annualita"), 1))

        if canone_annuo <= 0:
            raise ValueError("Inserisci un canone annuo positivo.")
        if aliquota <= 0:
            raise ValueError("Indica un'aliquota valida per la cedolare secca.")

        imposta_annua = round(canone_annuo * (aliquota / 100.0), 2)
        totale_periodo = round(imposta_annua * annualita, 2)
        registro_annuo = round(canone_annuo * 0.02, 2)
        registro_evitato = round(registro_annuo * annualita, 2)

        notes = [
            "Aliquota 21% tipica per contratti liberi; aliquota 10% normalmente riferita ai canoni concordati nei limiti di legge.",
            "Il confronto con il regime ordinario qui evidenzia il solo impatto dell'imposta di registro non dovuta.",
        ]

        return {
            "canone_annuo": round(canone_annuo, 2),
            "aliquota": round(aliquota, 2),
            "annualita": annualita,
            "imposta_annua": imposta_annua,
            "totale_periodo": totale_periodo,
            "registro_annuo": registro_annuo,
            "registro_evitato": registro_evitato,
            "notes": notes,
            "warnings": [],
            "sources": [
                {"title": "Art. 3 D.Lgs. 23/2011 — cedolare secca sugli affitti (Normattiva)",
                 "url": "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:decreto.legislativo:2011-03-14;23~art3"},
                *self._sources_for_codes("legge_431_1998_locazioni"),
            ],
        }

    def calcola_indennita_licenziamento(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        retribuzione_mensile = _safe_float(payload.get("lic_retribuzione_mensile"))
        anni_servizio = max(0, _safe_int(payload.get("lic_anni_servizio")))
        mesi_servizio = max(0, _safe_int(payload.get("lic_mesi_servizio")))
        regime = _clean_text(payload.get("lic_regime") or "jobs_act")
        mensilita_preavviso = max(0.0, _safe_float(payload.get("lic_mensilita_preavviso")))

        if retribuzione_mensile <= 0:
            raise ValueError("Inserisci una retribuzione mensile positiva.")
        if mesi_servizio >= 12:
            anni_servizio += mesi_servizio // 12
            mesi_servizio = mesi_servizio % 12
        # Art. 8 D.Lgs. 23/2015 (collaudo normativo del 31/10/2026): le frazioni d'anno si
        # riproporzionano sui mesi esatti; l'anzianità non si arrotonda prima della moltiplicazione.
        anzianita_esatta = anni_servizio + (mesi_servizio / 12.0)
        anzianita = round(anzianita_esatta, 2)

        if regime == "jobs_act":
            mensilita_esatte = min(36.0, max(6.0, anzianita_esatta * 2.0))
            regime_label = "Tutele crescenti"
            notes = ["Calcolo parametrato a 2 mensilita per anno di servizio, con minimo 6 e massimo 36."]
        elif regime == "piccola_impresa":
            # Art. 9, c. 1, D.Lgs. 23/2015 dopo Corte cost. 118/2025 (collaudo normativo del
            # 31/10/2026): importi dell'art. 3 dimezzati, minimo 3 e massimo 18 mensilità;
            # il tetto di 6 mensilità è stato dichiarato illegittimo.
            mensilita_esatte = min(18.0, max(3.0, anzianita_esatta * 1.0))
            regime_label = "Piccola impresa / tutela obbligatoria"
            notes = ["Importi dell'art. 3 dimezzati: 1 mensilita per anno di servizio, con minimo 3 e massimo 18 "
                     "(art. 9, c. 1, D.Lgs. 23/2015; Corte cost. 118/2025)."]
        else:
            mensilita_esatte = mensilita_preavviso
            regime_label = "Indennita sostitutiva del preavviso"
            notes = ["Importo calcolato sulla mensilita di preavviso inserita manualmente."]

        mensilita = round(mensilita_esatte, 2)
        importo = round(retribuzione_mensile * mensilita_esatte, 2)
        return {
            "retribuzione_mensile": round(retribuzione_mensile, 2),
            "anni_servizio": anni_servizio,
            "mesi_servizio": mesi_servizio,
            "anzianita": anzianita,
            "regime": regime,
            "regime_label": regime_label,
            "mensilita": mensilita,
            "importo": importo,
            "notes": notes + ["Verificare sempre disciplina applicabile, causale del recesso e orientamenti giurisprudenziali attuali."],
            "warnings": [],
            "sources": self._sources_for_codes("ministero_lavoro_portale", "normattiva_portale"),
        }

    def calcola_piano_ammortamento(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        capitale = _safe_float(payload.get("amm_capitale"))
        tasso_annuo = _safe_float(payload.get("amm_tasso_annuo"))
        durata_anni = max(1, _safe_int(payload.get("amm_durata_anni"), 10))
        rate_anno = max(1, _safe_int(payload.get("amm_rate_anno"), 12))
        tipo = _clean_text(payload.get("amm_tipo") or "francese")
        data_prima_rata = _parse_date(payload.get("amm_data_prima_rata")) or _today()

        if capitale <= 0:
            raise ValueError("Inserisci un capitale finanziato positivo.")
        n_rate = durata_anni * rate_anno
        periodo = tasso_annuo / 100.0 / rate_anno
        schedule: List[Dict[str, Any]] = []
        residuo = round(capitale, 2)
        totale_interessi = 0.0
        mesi_step = 12 // rate_anno if rate_anno and 12 % rate_anno == 0 else 0

        if tipo == "francese":
            if periodo == 0:
                rata_costante = round(capitale / n_rate, 2)
            else:
                rata_costante = round(capitale * periodo / (1 - math.pow(1 + periodo, -n_rate)), 2)
        else:
            rata_costante = 0.0
            quota_capitale_costante = round(capitale / n_rate, 2)

        for numero in range(1, n_rate + 1):
            quota_interessi = round(residuo * periodo, 2)
            if tipo == "francese":
                quota_capitale = round(rata_costante - quota_interessi, 2)
                rata = rata_costante
            else:
                quota_capitale = quota_capitale_costante
                rata = round(quota_capitale + quota_interessi, 2)

            if numero == n_rate:
                quota_capitale = round(residuo, 2)
                rata = round(quota_capitale + quota_interessi, 2)

            residuo = round(max(0.0, residuo - quota_capitale), 2)
            totale_interessi = round(totale_interessi + quota_interessi, 2)
            scadenza = _add_months(data_prima_rata, (numero - 1) * mesi_step) if mesi_step else None

            schedule.append(
                {
                    "numero": numero,
                    "scadenza": scadenza.isoformat() if scadenza else "",
                    "scadenza_it": _fmt_date_it(scadenza) if scadenza else f"Rata {numero}",
                    "rata": round(rata, 2),
                    "quota_capitale": quota_capitale,
                    "quota_interessi": quota_interessi,
                    "residuo": residuo,
                }
            )

        return {
            "tipo": tipo,
            "tipo_label": "Piano alla francese" if tipo == "francese" else "Piano all'italiana",
            "capitale": round(capitale, 2),
            "tasso_annuo": round(tasso_annuo, 4),
            "durata_anni": durata_anni,
            "rate_anno": rate_anno,
            "numero_rate": n_rate,
            "data_prima_rata": data_prima_rata.isoformat(),
            "data_prima_rata_it": _fmt_date_it(data_prima_rata),
            "rata_iniziale": schedule[0]["rata"] if schedule else 0.0,
            "rata_finale": schedule[-1]["rata"] if schedule else 0.0,
            "totale_interessi": totale_interessi,
            "totale_pagato": round(capitale + totale_interessi, 2),
            "schedule": schedule,
            "preview_schedule": schedule[: min(12, len(schedule))],
            "notes": [
                "Il piano e calcolato con arrotondamento a centesimi per rata e chiusura del residuo sull'ultima scadenza.",
            ],
            "warnings": [],
            "sources": [],
        }

    # Art. 13, comma 1, lett. c), D.P.R. 115/2002: euro 237 per i processi contenziosi di valore
    # indeterminabile di competenza esclusiva del giudice di pace (lett. d: 518 negli altri casi).
    _CU_INDETERMINABILE_GIUDICE_PACE = 237.0
    # Art. 13, comma 1, lett. b), D.P.R. 115/2002: euro 98 per i procedimenti contenziosi
    # di cui all'art. 473-bis.47 c.p.c. (crisi familiare: separazione, divorzio, affidamento).
    _CU_FAMIGLIA_473BIS47 = 98.0

    def _contributo_civile(self, valore: float, *, valore_tipo: str = "determinato", giudice_pace: bool = False) -> float:
        defaults = self.norme.contributo_defaults("civile")
        if valore_tipo == "indeterminabile":
            if giudice_pace:
                return self._CU_INDETERMINABILE_GIUDICE_PACE
            return float(defaults.get("indeterminabile_amount", 518.0))
        if valore_tipo == "non_indicato":
            return float(defaults.get("non_indicato_amount", 1686.0))
        if valore <= 0:
            return float(defaults.get("indeterminabile_amount", 518.0))
        for limite, importo in self.norme.contributo_tiers("civile"):
            if valore <= limite:
                return float(importo)
        return self.norme.contributo_tiers("civile")[-1][1]

    def _contributo_tributario(self, valore: float, *, valore_tipo: str = "determinato") -> float:
        defaults = self.norme.contributo_defaults("tributario")
        if valore_tipo == "indeterminabile":
            return float(defaults.get("indeterminabile_amount", 120.0))
        if valore_tipo == "non_indicato":
            return float(defaults.get("non_indicato_amount", 1500.0))
        if valore <= 0:
            raise ValueError("Per il ricorso tributario indica il valore della controversia.")
        for limite, importo in self.norme.contributo_tiers("tributario"):
            if valore <= limite:
                return float(importo)
        return self.norme.contributo_tiers("tributario")[-1][1]

    def _normalize_cu_value_mode(self, payload: Mapping[str, Any], *, categoria: str, valore: float) -> str:
        raw_mode = _clean_text(payload.get("cu_valore_tipo")).lower()
        if raw_mode in {"determinato", "indeterminabile", "non_indicato"}:
            return raw_mode
        if _clean_text(payload.get("cu_valore")):
            return "determinato"
        if categoria in {"civile_ordinario", "decreto_ingiuntivo", "lavoro", "processo_speciale_libro_iv"}:
            return "indeterminabile"
        if categoria == "tributario":
            return "determinato" if valore > 0 else "indeterminabile"
        return "determinato"
