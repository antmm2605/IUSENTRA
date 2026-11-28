from __future__ import annotations

import copy
import functools
import hashlib
import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional

from pct.tariffario_catalogo import (
    tariffario_audit_rows,
    tariffario_fatturazione_rows,
    tariffario_option_rows,
    tariffario_profile_rows,
    tariffario_reference_rows,
    tariffario_rule_rows,
    tariffario_scaglioni_rows,
)

MAX_SYNC_RUNS = 200
SEED_REVISION = "2026-10-31b"


def _now_iso(now: Optional[datetime] = None) -> str:
    return (now or datetime.now()).replace(microsecond=0).isoformat()


def _parse_date(value: Any) -> Optional[date]:
    if not value:
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def _json_hash(payload: Any) -> str:
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _unique_sources(codes: Iterable[str]) -> List[Dict[str, str]]:
    unique: List[Dict[str, str]] = []
    seen = set()
    for code in codes or []:
        source = FONTI_OPERATIVE.get(code)
        if not source or code in seen:
            continue
        unique.append(source.to_dict())
        seen.add(code)
    return unique


@dataclass(frozen=True)
class FonteOperativa:
    code: str
    title: str
    url: str
    note: str = ""
    monitor_urls: List[str] = field(default_factory=list)
    change_detection: str = "content_hash"

    def to_dict(self) -> Dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class InterestPeriod:
    start: date
    end: date
    rate: float
    label: str
    source: FonteOperativa
    mode: str
    reference_rate: Optional[float] = None


FONTI_OPERATIVE: Dict[str, FonteOperativa] = {
    "normattiva_portale": FonteOperativa(
        code="normattiva_portale",
        title="Normattiva - portale ufficiale",
        url="https://www.normattiva.it/",
        note="Fonte primaria per testi vigenti, multivigenza e riferimenti normativi nazionali.",
    ),
    "gazzetta_ufficiale_portale": FonteOperativa(
        code="gazzetta_ufficiale_portale",
        title="Gazzetta Ufficiale - portale ufficiale",
        url="https://www.gazzettaufficiale.it/",
        note="Fonte primaria per pubblicazione, decorrenza e versioni ufficiali degli atti.",
    ),
    "cnf_portale": FonteOperativa(
        code="cnf_portale",
        title="CNF - portale ufficiale",
        url="https://www.consiglionazionaleforense.it/",
        note="Fonte primaria per professione forense, codice deontologico e riferimenti professionali.",
    ),
    "codice_deontologico_cnf": FonteOperativa(
        code="codice_deontologico_cnf",
        title="Codice Deontologico Forense - sito CNF",
        url="https://codicedeontologico-cnf.it/",
        note="Sito del Consiglio Nazionale Forense dedicato a codice deontologico, massime e aggiornamenti.",
        monitor_urls=[
            "https://codicedeontologico-cnf.it/nuovo-articolo-25-bis-cdf-con-tabella-di-confronto/",
            "https://codicedeontologico-cnf.it/tag/27-ncdf/",
        ],
        change_detection="content_hash",
    ),
    "cdf_art25bis_gazzetta_2026": FonteOperativa(
        code="cdf_art25bis_gazzetta_2026",
        title="G.U. n. 29/2026 - modifica art. 25-bis CDF",
        url=(
            "https://www.gazzettaufficiale.it/atto/vediMenuHTML?"
            "atto.codiceRedazionale=26A00480&atto.dataPubblicazioneGazzetta=2026-02-05"
            "&tipoSerie=serie_generale&tipoVigenza=originario"
        ),
        note="Comunicato CNF sulla delibera n. 959 del 23 gennaio 2026: art. 25-bis CDF in materia di equo compenso.",
    ),
    "cdf_modifiche_gazzetta_2025": FonteOperativa(
        code="cdf_modifiche_gazzetta_2025",
        title="G.U. n. 202/2025 - modifiche Codice Deontologico Forense",
        url=(
            "https://www.gazzettaufficiale.it/atto/vediMenuHTML?"
            "atto.codiceRedazionale=25A04804&atto.dataPubblicazioneGazzetta=2025-09-01"
            "&tipoSerie=serie_generale&tipoVigenza=originario"
        ),
        note="Comunicato CNF sulla delibera n. 636 del 21 marzo 2024: modifiche ad articoli 48, 50, 51, 56, 61, 62, 62-bis e Titolo IV CDF.",
    ),
    "cdf_circolare_1c_2026": FonteOperativa(
        code="cdf_circolare_1c_2026",
        title="CNF - circolare n. 1-C-2026 art. 25-bis CDF",
        url="https://www.ordineforense.re.it/wp-content/uploads/2026/04/N.-1-C-2026-Entrata-in-vigore-art.-25-bis-Codice-Deontologico-Forense.pdf",
        note="Circolare CNF dell'8 aprile 2026 sulla decorrenza e sull'ambito soggettivo del nuovo art. 25-bis CDF.",
        change_detection="availability_only",
    ),
    "registro_mediazione_portale": FonteOperativa(
        code="registro_mediazione_portale",
        title="Ministero della Giustizia - Registro organismi di mediazione",
        url="https://www.giustizia.it/giustizia/it/mg_3_4_15.page",
        note=(
            "Scheda ministeriale del registro organismi di mediazione, con rinvio al portale "
            "mediazione.giustizia.it e indicazioni ufficiali di consultazione."
        ),
    ),
    "registro_mediazione_diretto": FonteOperativa(
        code="registro_mediazione_diretto",
        title="Registro organismi di mediazione - consultazione diretta",
        url="https://mediazione.giustizia.it/ROM/ALBOORGANISMIMEDIAZIONE.ASPX",
        note=(
            "Consultazione diretta del registro ministeriale degli organismi di mediazione. "
            "La scheda ministeriale segnala che la consultazione puo richiedere Microsoft Edge "
            "in modalita compatibilita con Internet Explorer."
        ),
        change_detection="availability_only",
    ),
    "pst_portale": FonteOperativa(
        code="pst_portale",
        title="PST Giustizia - portale ufficiale",
        url="https://pst.giustizia.it/",
        note="Fonte primaria per regole tecniche, servizi web, XSD e note software house.",
    ),
    "giustizia_amministrativa_portale": FonteOperativa(
        code="giustizia_amministrativa_portale",
        title="Giustizia amministrativa - portale ufficiale",
        url="https://www.giustizia-amministrativa.it/",
        note="Fonte primaria per processo amministrativo, decisioni e documentazione tecnica collegata.",
    ),
    "cassazione_portale": FonteOperativa(
        code="cassazione_portale",
        title="Corte di Cassazione - portale ufficiale",
        url="https://www.cortedicassazione.it/",
        note="Fonte primaria per servizi online, massimario e raccolte ufficiali di legittimita.",
    ),
    "corte_costituzionale_portale": FonteOperativa(
        code="corte_costituzionale_portale",
        title="Corte costituzionale - portale ufficiale",
        url="https://www.cortecostituzionale.it/",
        note="Fonte primaria per decisioni, depositi e comunicati costituzionali.",
    ),
    "eur_lex_portale": FonteOperativa(
        code="eur_lex_portale",
        title="EUR-Lex - portale ufficiale",
        url="https://eur-lex.europa.eu/",
        note="Fonte primaria per normativa e giurisprudenza dell'Unione europea.",
    ),
    "legge_forense_247_2012": FonteOperativa(
        code="legge_forense_247_2012",
        title="L. 247/2012 - legge professionale forense",
        url="https://www.gazzettaufficiale.it/eli/id/2013/01/18/13G00018/sg",
        note="Fonte primaria per incarico, informativa sul compenso e principi della professione forense.",
    ),
    "dm_55_2014_parametri": FonteOperativa(
        code="dm_55_2014_parametri",
        title="D.M. 55/2014 - parametri forensi",
        url=(
            "https://www.normattiva.it/atto/caricaDettaglioAtto?"
            "atto.codiceRedazionale=14G00067&atto.dataPubblicazioneGazzetta=2014-04-02"
            "&bloccoAggiornamentoBreadCrumb=true&classica=true&dataVigenza=01%2F04%2F2026"
        ),
        note="Fonte primaria per parametri forensi, fasi e criteri di liquidazione.",
    ),
    "dm_147_2022_parametri": FonteOperativa(
        code="dm_147_2022_parametri",
        title="D.M. 147/2022 - aggiornamento parametri forensi",
        url=(
            "https://www.gazzettaufficiale.it/atto/serie_generale/caricaDettaglioAtto/originario?"
            "atto.codiceRedazionale=22G00157&atto.dataPubblicazioneGazzetta=2022-10-08"
            "&atto.tipoProvvedimento=DECRETO"
        ),
        note="Aggiornamento ufficiale dei parametri forensi e del bonus telematico.",
    ),
    "dm_150_2023_mediazione": FonteOperativa(
        code="dm_150_2023_mediazione",
        title="D.M. 150/2023 - organismi di mediazione",
        url=(
            "https://www.gazzettaufficiale.it/atto/serie_generale/caricaDettaglioAtto/originario?"
            "atto.codiceRedazionale=23G00163&atto.dataPubblicazioneGazzetta=2023-10-31"
            "&atto.tipoProvvedimento=DECRETO"
        ),
        note=(
            "Fonte primaria per spese di avvio, spese del primo incontro, Tabella A e "
            "maggiorazioni dei costi organismo mediazione dopo la riforma Cartabia."
        ),
    ),
    "equo_compenso_49_2023": FonteOperativa(
        code="equo_compenso_49_2023",
        title="L. 49/2023 - equo compenso",
        url=(
            "https://www.gazzettaufficiale.it/atto/serie_generale/caricaDettaglioAtto/originario?"
            "atto.codiceRedazionale=23G00051&atto.dataPubblicazioneGazzetta=2023-05-05"
            "&atto.tipoProvvedimento=LEGGE"
        ),
        note="Fonte primaria per il presidio dell'equo compenso.",
    ),
    "cassa_forense_art11": FonteOperativa(
        code="cassa_forense_art11",
        title="L. 576/1980 - contributo integrativo Cassa Forense",
        url="https://www.normattiva.it/uri-res/N2Ls?urn%3Anir%3Astato%3Alegge%3A1980-09-20%3B576",
        note="Base normativa del contributo integrativo Cassa Forense addebitabile al cliente.",
    ),
    "dpr_633_1972_art15": FonteOperativa(
        code="dpr_633_1972_art15",
        title="D.P.R. 633/1972 - art. 15",
        url="https://www.normattiva.it/uri-res/N2Ls?urn%3Anir%3Astato%3Adecreto.del.presidente.della.repubblica%3A1972-10-26%3B633",
        note="Fonte primaria per anticipazioni e spese vive escluse da imponibile IVA.",
    ),
    "dlgs_127_2015_fatturazione": FonteOperativa(
        code="dlgs_127_2015_fatturazione",
        title="D.Lgs. 127/2015 - fatturazione elettronica",
        url="https://www.normattiva.it/uri-res/N2Ls?urn%3Anir%3Astato%3Adecreto.legislativo%3A2015-08-05%3B127",
        note="Base normativa per fatturazione elettronica e Sistema di Interscambio.",
    ),
    "agenzia_entrate_fec": FonteOperativa(
        code="agenzia_entrate_fec",
        title="Agenzia delle Entrate - Fatturazione elettronica",
        url="https://www.agenziaentrate.gov.it/portale/aree-tematiche/fatturazione-elettronica",
        note="Portale ufficiale per predisposizione, trasmissione e consultazione delle fatture elettroniche.",
    ),
    "fatturapa_specifiche": FonteOperativa(
        code="fatturapa_specifiche",
        title="FatturaPA - tracciato XML ufficiale",
        url="https://www.fatturapa.gov.it/export/documenti/fatturapa/v1.2.2/Rappresentazione_Tabellare_FattOrdinaria_V1.2.2.pdf",
        note="Specifiche ufficiali del tracciato XML FPR12/FPA12 e controlli extra-schema.",
    ),
    "dpr_115_2002": FonteOperativa(
        code="dpr_115_2002",
        title="D.P.R. 115/2002 - art. 13 contributo unificato",
        # Normattiva per URN (verificato il 21/11/2026: risposta 200). Il precedente indirizzo di
        # def.giustiziatributaria.gov.it ha la catena del certificato incompleta: ogni controllo
        # automatico falliva e la scheda «Contributo unificato» risultava «fonte non raggiungibile».
        url="https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:decreto.del.presidente.della.repubblica:2002-05-30;115~art13",
        note=(
            "Fonte ufficiale art. 13 DPR 115/2002: scaglioni CU, impugnazione +50%, Cassazione x2, "
            "sezioni specializzate x2, riduzioni e maggiorazioni per dati obbligatori mancanti."
        ),
        monitor_urls=[
            "https://www.normattiva.it/eli/id/2002/06/15/002G0139/CONSOLIDATED/20241015",
            "https://www.gazzettaufficiale.it/",
        ],
    ),
    "dpr_115_2002_patrocinio": FonteOperativa(
        code="dpr_115_2002_patrocinio",
        title="D.P.R. 115/2002 - art. 76 condizioni per l'ammissione al patrocinio",
        url=(
            "https://www.gazzettaufficiale.it/atto/serie_generale/caricaArticolo?"
            "art.versione=1&art.idGruppo=27&art.flagTipoArticolo=0&art.codiceRedazionale=002G0139"
            "&art.idArticolo=76&art.idSottoArticolo=1&art.idSottoArticolo1=10"
            "&art.dataPubblicazioneGazzetta=2002-06-15&art.progressivo=0"
        ),
        note=(
            "Testo dell'art. 76: limite di reddito imponibile IRPEF dell'ultima dichiarazione, "
            "cumulo dei redditi dei conviventi, rilevanza dei redditi esenti o a imposta sostitutiva, "
            "valutazione del solo reddito personale per i diritti della personalita' e in caso di "
            "conflitto di interessi con i conviventi."
        ),
        monitor_urls=["https://www.normattiva.it/eli/id/2002/06/15/002G0139/CONSOLIDATED"],
    ),
    "dpr_115_2002_art_92": FonteOperativa(
        code="dpr_115_2002_art_92",
        title="D.P.R. 115/2002 - art. 92 elevazione dei limiti nel processo penale",
        url=(
            "https://www.gazzettaufficiale.it/atto/serie_generale/caricaArticolo?"
            "art.versione=1&art.idGruppo=33&art.flagTipoArticolo=0&art.codiceRedazionale=002G0139"
            "&art.idArticolo=92&art.idSottoArticolo=1&art.idSottoArticolo1=10"
            "&art.dataPubblicazioneGazzetta=2002-06-15&art.progressivo=0"
        ),
        note=(
            "Nel processo penale i limiti dell'art. 76, comma 1, sono elevati di euro 1.032,91 "
            "per ognuno dei familiari conviventi."
        ),
        monitor_urls=["https://www.normattiva.it/eli/id/2002/06/15/002G0139/CONSOLIDATED"],
    ),
    "dm_patrocinio_2025": FonteOperativa(
        code="dm_patrocinio_2025",
        title="D.M. 22 aprile 2025 - adeguamento dei limiti di reddito per il patrocinio",
        url="https://www.gazzettaufficiale.it/eli/id/2025/07/11/25A03904/sg",
        note=(
            "Decreto interdirigenziale Giustizia-MEF ex art. 77 D.P.R. 115/2002 (GU Serie Generale "
            "n. 159 dell'11 luglio 2025): l'importo dell'art. 76, comma 1, e' aggiornato a euro "
            "13.659,64 per la variazione ISTAT del biennio 1 luglio 2022 - 30 giugno 2024 (+6,4%). "
            "L'adeguamento e' biennale: la prossima revisione va attesa e verificata in Gazzetta."
        ),
        monitor_urls=["https://www.gazzettaufficiale.it/"],
    ),
    "cpc_competenza_valore": FonteOperativa(
        code="cpc_competenza_valore",
        title="Art. 7 c.p.c. - competenza del giudice di pace per valore",
        url="https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:regio.decreto:1940-10-28;1443",
        note=(
            "Primo comma: cause relative a beni mobili. Secondo comma: risarcimento del danno "
            "prodotto dalla circolazione di veicoli e natanti. Le soglie sono state elevate "
            "dall'art. 3, comma 1, D.Lgs. 149/2022."
        ),
        monitor_urls=["https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:regio.decreto:1940-10-28;1443"],
    ),
    "dlgs_149_2022_competenza": FonteOperativa(
        code="dlgs_149_2022_competenza",
        title="D.Lgs. 149/2022 - art. 3, comma 1: nuove soglie dell'art. 7 c.p.c.",
        url="https://www.gazzettaufficiale.it/eli/id/2022/10/17/22G00158/sg",
        note=(
            "Al primo comma dell'art. 7 c.p.c. la parola «cinquemila» e' sostituita da «diecimila»; "
            "al secondo comma «ventimila» e' sostituita da «venticinquemila» "
            "(GU n. 243 del 17 ottobre 2022, S.O. n. 38)."
        ),
        monitor_urls=["https://www.gazzettaufficiale.it/eli/id/2022/10/17/22G00158/sg"],
    ),
    "l_197_2022_disciplina_transitoria": FonteOperativa(
        code="l_197_2022_disciplina_transitoria",
        title="L. 197/2022 - art. 1, comma 380: disciplina transitoria della riforma Cartabia",
        url="https://www.gazzettaufficiale.it/eli/id/2022/12/29/22G00211/sg",
        note=(
            "Sostituisce l'art. 35 D.Lgs. 149/2022: le disposizioni del decreto, salvo diversa "
            "previsione, hanno effetto dal 28 febbraio 2023 e si applicano ai procedimenti "
            "instaurati successivamente a tale data; ai procedimenti pendenti a quella data si "
            "applicano le disposizioni anteriormente vigenti (GU n. 303 del 29 dicembre 2022, S.O. n. 43)."
        ),
        monitor_urls=["https://www.gazzettaufficiale.it/eli/id/2022/12/29/22G00211/sg"],
    ),
    "cu_viterbo": FonteOperativa(
        code="cu_viterbo",
        title="Portali uffici giudiziari - tabella contributo unificato civile",
        url="https://tribunale-matera.giustizia.it/it/contributo_unificato.page",
        note=(
            "Fonte pratica ufficiale di supporto per iscrizione a ruolo civile e decreti ingiuntivi, "
            "con mirror su portali uffici giudiziari."
        ),
        monitor_urls=["https://www.tribunale.viterbo.giustizia.it/it/Content/Index/58499"],
        change_detection="availability_only",
    ),
    "cu_admin": FonteOperativa(
        code="cu_admin",
        title="Giustizia Amministrativa - Carta dei servizi TAR Calabria",
        url="https://www.giustizia-amministrativa.it/documents/20142/17127638/T.A.R.%2BCalabria_sede%2Bdi%2BCatanzaro%2B-%2BCarta%2Bdei%2Bservizi%2B2022_QRcode.pdf/86de0520-27bb-2db2-733b-a58ac97df323?t=1671443142000",
        note="Importi ufficiali pubblicati per ricorsi ordinari, rito abbreviato, appalti e ottemperanza.",
        change_detection="availability_only",
    ),
    "interesse_legale_2024": FonteOperativa(
        code="interesse_legale_2024",
        title="G.U. n. 288/2023 - saggio degli interessi legali dal 1 gennaio 2024",
        # URL corretto il 31/10/2026: il precedente puntava alla L. 197/2022 (23A00141).
        url=(
            "https://www.gazzettaufficiale.it/atto/vediMenuHTML?"
            "atto.codiceRedazionale=23A06669&atto.dataPubblicazioneGazzetta=2023-12-11"
            "&tipoSerie=serie_generale&tipoVigenza=originario"
        ),
        note=(
            "D.M. MEF 29 novembre 2023: saggio ex art. 1284 c.c. al 2,50% dal 1 gennaio 2024. "
            "G.U. Serie generale n. 288 dell'11 dicembre 2023 (23A06669). Consultato il 2026-10-31."
        ),
    ),
    "interesse_legale_2025": FonteOperativa(
        code="interesse_legale_2025",
        title="G.U. n. 294/2024 - saggio degli interessi legali dal 1 gennaio 2025",
        # URL corretto il 31/10/2026: il precedente puntava alla L. 228/2012 (012G0252).
        url=(
            "https://www.gazzettaufficiale.it/atto/vediMenuHTML?"
            "atto.codiceRedazionale=24A06721&atto.dataPubblicazioneGazzetta=2024-12-16"
            "&tipoSerie=serie_generale&tipoVigenza=originario"
        ),
        note=(
            "D.M. MEF 10 dicembre 2024: saggio ex art. 1284 c.c. al 2% dal 1 gennaio 2025. "
            "G.U. Serie generale n. 294 del 16 dicembre 2024 (24A06721). Consultato il 2026-10-31."
        ),
    ),
    "interesse_legale_2026": FonteOperativa(
        code="interesse_legale_2026",
        title="G.U. - saggio interessi legali 2026",
        url="https://www.gazzettaufficiale.it/atto/vediMenuHTML?atto.codiceRedazionale=25A06705&atto.dataPubblicazioneGazzetta=2025-12-13&tipoSerie=serie_generale&tipoVigenza=originario",
        note="Dal 1 gennaio 2026 il saggio legale e pari all'1,60%.",
    ),
    "mora_231_2025_h1": FonteOperativa(
        code="mora_231_2025_h1",
        title="G.U. - tasso di riferimento 1 gennaio / 30 giugno 2025",
        url="https://www.gazzettaufficiale.it/do/gazzetta/downloadPdf?dataPubblicazioneGazzetta=20250317&edizione=0&estensione=pdf&home=true&numeroGazzetta=63&numeroSupplemento=0&progressivo=0&tipoSerie=SG&tipoSupplemento=GU",
        note="Comunicazione ex art. 5 D.Lgs. 231/2002: tasso di riferimento 3,15%.",
    ),
    "mora_231_2025_h2": FonteOperativa(
        code="mora_231_2025_h2",
        title="G.U. - tasso di riferimento 1 luglio / 31 dicembre 2025",
        url="https://www.gazzettaufficiale.it/do/gazzetta/downloadPdf?dataPubblicazioneGazzetta=20250714&edizione=0&estensione=pdf&home=true&numeroGazzetta=161&numeroSupplemento=0&progressivo=0&tipoSerie=SG&tipoSupplemento=GU",
        note="Comunicazione ex art. 5 D.Lgs. 231/2002: tasso di riferimento 2,15%.",
    ),
    "mora_231_2026_h1": FonteOperativa(
        code="mora_231_2026_h1",
        title="G.U. - tasso di riferimento 1 gennaio / 30 giugno 2026",
        url="https://www.gazzettaufficiale.it/atto/vediMenuHTML?atto.codiceRedazionale=26A00172&atto.dataPubblicazioneGazzetta=2026-01-20&tipoSerie=serie_generale&tipoVigenza=originario",
        note="Comunicazione ex art. 5 D.Lgs. 231/2002: tasso di riferimento 2,15%.",
    ),
    "mora_231_2026_h2": FonteOperativa(
        code="mora_231_2026_h2",
        title="G.U. n. 163/2026 - tasso di riferimento 1 luglio / 31 dicembre 2026",
        url=(
            "https://www.gazzettaufficiale.it/atto/vediMenuHTML?"
            "atto.codiceRedazionale=26A03514&atto.dataPubblicazioneGazzetta=2026-07-16"
            "&tipoSerie=serie_generale&tipoVigenza=originario"
        ),
        note="Comunicato MEF ex art. 5 D.Lgs. 231/2002: tasso di riferimento 2,40%.",
    ),
    "mef_tassi_usura_2026_q3": FonteOperativa(
        code="mef_tassi_usura_2026_q3",
        title="G.U. n. 149/2026 - tassi soglia usura Q3 2026",
        url=(
            "https://www.gazzettaufficiale.it/atto/vediMenuHTML?"
            "atto.codiceRedazionale=26A03259&atto.dataPubblicazioneGazzetta=2026-06-30"
            "&tipoSerie=serie_generale&tipoVigenza=originario"
        ),
        note=(
            "D.M. MEF: rilevazione 1 gennaio - 31 marzo 2026, "
            "applicazione dal 1 luglio al 30 settembre 2026."
        ),
    ),
    "mef_tassi_usura_2026_q4": FonteOperativa(
        code="mef_tassi_usura_2026_q4",
        title="G.U. n. 227/2026 - tassi soglia usura Q4 2026",
        url=(
            "https://www.gazzettaufficiale.it/atto/vediMenuHTML?"
            "atto.codiceRedazionale=26A05180&atto.dataPubblicazioneGazzetta=2026-09-30"
            "&tipoSerie=serie_generale&tipoVigenza=originario"
        ),
        note=(
            "D.M. MEF 28/09/2026: rilevazione 1 aprile - 30 giugno 2026, "
            "applicazione dal 1 ottobre al 31 dicembre 2026."
        ),
    ),
    "interesse_legale_2026_dm": FonteOperativa(
        code="interesse_legale_2026_dm",
        title="G.U. n. 289/2025 - saggio degli interessi legali per il 2026",
        url=(
            "https://www.gazzettaufficiale.it/atto/vediMenuHTML?"
            "atto.codiceRedazionale=25A06705&atto.dataPubblicazioneGazzetta=2025-12-13"
            "&tipoSerie=serie_generale&tipoVigenza=originario"
        ),
        note="D.M. MEF 10 dicembre 2025: saggio ex art. 1284 c.c. all'1,60% dal 1 gennaio 2026.",
    ),
    "dm_onorari_ausiliari_2002": FonteOperativa(
        code="dm_onorari_ausiliari_2002",
        title="D.M. 30 maggio 2002 - onorari degli ausiliari del magistrato",
        url=(
            "https://www.normattiva.it/uri-res/N2Ls?"
            "urn:nir:stato:decreto.del.presidente.della.repubblica:2002-05-30;115~art54"
        ),
        note=(
            "Tabelle degli onorari ex artt. 50 e 54 D.P.R. 115/2002. L'art. 54 prevede "
            "l'adeguamento triennale con decreto dirigenziale del Ministero della giustizia."
        ),
    ),
    "art_545_cpc": FonteOperativa(
        code="art_545_cpc",
        title="Codice di procedura civile - art. 545 (Normattiva)",
        url="https://www.normattiva.it/uri-res/N2Ls?urn%3Anir%3Astato%3Aregio.decreto%3A1940-10-28%3B1443%21vig=",
        note="Pignorabilita di stipendi, salari, pensioni e altre indennita.",
    ),
    "dpr_602_1973": FonteOperativa(
        code="dpr_602_1973",
        title="D.P.R. 602/1973 - art. 72-ter (Normattiva)",
        url="https://www.normattiva.it/uri-res/N2Ls?urn%3Anir%3Astato%3Adecreto.del.presidente.della.repubblica%3A1973-09-29%3B602%21vig=",
        note="Limiti di pignoramento per riscossione esattoriale.",
    ),
    "assegno_sociale_2026": FonteOperativa(
        code="assegno_sociale_2026",
        title="INPS - Allegato perequazione 2026",
        url="https://www.inps.it/content/dam/inps-site/it/scorporati/circolari-e-messaggi/2025/12/Circolare_15109/Allegati/16486_Circolare-numero-153-del-19-12-2025_Allegato-n-2.pdf",
        note="Assegno sociale 2026: € 546,24 mensili.",
    ),
    "l_319_1980": FonteOperativa(
        code="l_319_1980",
        title="L. 319/1980 - onorari a vacazione",
        url="https://www.normattiva.it/uri-res/N2Ls?urn%3Anir%3Astato%3Alegge%3A1980-07-08%3B319%21vig=",
        note="Disciplina generale di periti, consulenti tecnici, interpreti e traduttori.",
    ),
    "dm_30_05_2002": FonteOperativa(
        code="dm_30_05_2002",
        title="D.M. 30 maggio 2002 - adeguamento vacazioni",
        url="https://www.gazzettaufficiale.it/eli/gu/2002/08/05/182/sg/pdf",
        note="Importi vigenti delle vacazioni: € 14,68 la prima e € 8,15 le successive.",
    ),
    # ── Banca d'Italia ──────────────────────────────────────────────────────
    "bancaditalia_portale": FonteOperativa(
        code="bancaditalia_portale",
        title="Banca d'Italia - portale ufficiale",
        url="https://www.bancaditalia.it/",
        note="Fonte primaria per tassi, usura, accertamenti bancari e normativa di settore.",
    ),
    "bancaditalia_tassi_usura": FonteOperativa(
        code="bancaditalia_tassi_usura",
        title="Banca d'Italia - TEGM e soglie antiusura",
        url="https://www.bancaditalia.it/compiti/vigilanza/compiti-vigilanza/tegm/",
        note=(
            "Pubblicazione trimestrale dei TEGM (Tassi Effettivi Globali Medi) e soglie antiusura "
            "ai sensi della L. 108/1996. I tassi soglia = TEGM × 1,25 + 4 punti percentuali. "
            "Rilevante per mutui, leasing, aperture di credito e prestiti personali."
        ),
        change_detection="availability_only",
    ),
    "mef_decreto_usura": FonteOperativa(
        code="mef_decreto_usura",
        title="MEF - rilevazione trimestrale tassi soglia usura",
        url="https://www.dt.mef.gov.it/it/attivita_istituzionali/sistema_bancario_finanziario/anti_usura/categorie_creditizie/",
        note="Sezione MEF Dipartimento del Tesoro con i decreti trimestrali TEGM e soglie antiusura per categoria di operazione.",
        change_detection="availability_only",
    ),
    "mef_tassi_usura_2026_q1": FonteOperativa(
        code="mef_tassi_usura_2026_q1",
        title="G.U. n. 302/2025 - tassi soglia usura Q1 2026",
        url=(
            "https://www.gazzettaufficiale.it/atto/vediMenuHTML?"
            "atto.codiceRedazionale=25A07045&atto.dataPubblicazioneGazzetta=2025-12-31"
            "&tipoSerie=serie_generale&tipoVigenza=originario"
        ),
        note=(
            "D.M. MEF 23 dicembre 2025: rilevazione 1 luglio - 30 settembre 2025, "
            "applicazione dal 1 gennaio al 31 marzo 2026."
        ),
        change_detection="content_hash",
    ),
    "mef_tassi_usura_2026_q2": FonteOperativa(
        code="mef_tassi_usura_2026_q2",
        title="G.U. n. 75/2026 - tassi soglia usura Q2 2026",
        url=(
            "https://www.gazzettaufficiale.it/atto/vediMenuHTML?"
            "atto.codiceRedazionale=26A01653&atto.dataPubblicazioneGazzetta=2026-03-31"
            "&tipoSerie=serie_generale&tipoVigenza=originario"
        ),
        note=(
            "D.M. MEF 27 marzo 2026: rilevazione 1 ottobre - 31 dicembre 2025, "
            "applicazione dal 1 aprile al 30 giugno 2026."
        ),
        change_detection="content_hash",
    ),
    # ── ISTAT ────────────────────────────────────────────────────────────────
    "istat_portale": FonteOperativa(
        code="istat_portale",
        title="ISTAT - portale ufficiale",
        url="https://www.istat.it/",
        note="Fonte primaria per indici dei prezzi al consumo, rivalutazioni monetarie e statistiche nazionali.",
    ),
    "istat_indici_prezzi": FonteOperativa(
        code="istat_indici_prezzi",
        title="ISTAT - indici dei prezzi al consumo (FOI e NIC)",
        url="https://www.istat.it/notizia/indice-dei-prezzi-per-le-rivalutazioni-monetarie/",
        note=(
            "Comunicati mensili ISTAT con indice FOI (famiglie di operai e impiegati, per adeguamento "
            "canoni di locazione ex L. 392/1978) e NIC (per rivalutazioni monetarie generali, assegni "
            "divorzili, liquidazioni). Aggiornati ogni mese intorno al 15. "
            "Dal gennaio 2026 base di riferimento 2025=100 (ECOICOP v2)."
        ),
        change_detection="availability_only",
    ),
    # ── Cassa Forense ────────────────────────────────────────────────────────
    "cassa_forense_portale": FonteOperativa(
        code="cassa_forense_portale",
        title="Cassa Forense - portale ufficiale",
        url="https://www.cassaforense.it/",
        note="Fonte primaria per contributi previdenziali avvocati, aliquote, minimali e comunicati annuali.",
    ),
    "cassa_forense_contributi_2026": FonteOperativa(
        code="cassa_forense_contributi_2026",
        title="Cassa Forense - tabella ufficiale contributi minimi 2012-2026 (consultata il 31/10/2026)",
        url="https://www.cassaforense.it/media/pkxmzmvw/tabella-contributi-minimi.pdf",
        note=(
            "Per anno: minimo soggettivo intero e ridotto, reddito di copertura, aliquota in autoliquidazione, "
            "minimo integrativo intero e ridotto, contributo di maternità e tetto reddituale. "
            "2025: 2.750 (ridotto 1.375), copertura 17.188, 16%, integrativo 350 (175), maternità 57,65, tetto 130.000. "
            "2026: 2.790 (ridotto 1.395), copertura 16.412, 17%, integrativo 355 (177,50), tetto 131.800, "
            "maternità «da definire». Versione PDF consultata il 2026-10-31."
        ),
        change_detection="availability_only",
    ),
    "cassa_forense_regolamento_unico": FonteOperativa(
        code="cassa_forense_regolamento_unico",
        title=(
            "Regolamento unico della previdenza forense in vigore dal 01/01/2025 (delibera Comitato dei Delegati "
            "23/05/2024, ministeriale 27/09/2024, G.U. S.G. n. 238 del 10/10/2024)"
        ),
        url="https://www.cassaforense.it/media/pedlynkt/regolamento-unico-previdenza-forense.pdf",
        note=(
            "Artt. 30 (soggettivo 16% 2025, 17% 2026, 18% dal 2027; 3% oltre il tetto; pensionati 12%), "
            "31 (integrativo 4% sul volume d'affari IVA), 32 (maternità), 34 (rivalutazione minimi e tetto), "
            "37 (minimi, riduzione alla metà per i primi 6 anni se iscritti prima dei 35 anni), "
            "41 (autoliquidazione all'euro più vicino; non dovuta sotto i dieci euro). Consultato il 2026-10-31. "
            "Comunicato di approvazione in G.U.: "
            "https://www.gazzettaufficiale.it/atto/serie_generale/caricaDettaglioAtto/originario?"
            "atto.dataPubblicazioneGazzetta=2024-10-10&atto.codiceRedazionale=24A05286"
        ),
        change_detection="availability_only",
    ),
    "cassa_forense_note_mod5_2026": FonteOperativa(
        code="cassa_forense_note_mod5_2026",
        title="Cassa Forense - note illustrative Mod. 5/2026 (redditi 2025)",
        url="https://www.cassaforense.it/media/btuftmyc/note-illustrative-mod5-2026.pdf",
        note=(
            "Determinazione dei contributi per status professionale: minimo soggettivo fino a 17.188 euro di "
            "reddito, 16% sul reddito eccedente fino a 130.000 euro, 3% oltre; integrativo 4% del volume "
            "d'affari con minimo 350 (175 ridotto). Consultate il 2026-10-31."
        ),
        change_detection="availability_only",
    ),
    # ── Corte dei Conti ──────────────────────────────────────────────────────
    "corte_conti_portale": FonteOperativa(
        code="corte_conti_portale",
        title="Corte dei Conti - portale ufficiale",
        url="https://www.corteconti.it/",
        note="Fonte primaria per giurisprudenza contabile, sezioni regionali e sentenze su responsabilita erariale.",
    ),
    # ── Ministero del Lavoro ──────────────────────────────────────────────────
    "ministero_lavoro_portale": FonteOperativa(
        code="ministero_lavoro_portale",
        title="Ministero del Lavoro e delle Politiche Sociali - portale ufficiale",
        url="https://www.lavoro.gov.it/",
        note=(
            "Fonte primaria per CCNL, circolari lavoro, tutela minori, collocamento disabili "
            "e normativa previdenziale/assistenziale."
        ),
    ),
    # ── ANAC ─────────────────────────────────────────────────────────────────
    "anac_portale": FonteOperativa(
        code="anac_portale",
        title="ANAC - Autorita Nazionale Anticorruzione",
        url="https://www.anticorruzione.it/",
        note=(
            "Fonte primaria per appalti pubblici (D.Lgs. 36/2023 Codice dei Contratti), "
            "commissioni ANAC, bandi tipo e soglie di rilevanza comunitaria."
        ),
    ),
    "anac_soglie_2024": FonteOperativa(
        code="anac_soglie_2024",
        title="ANAC - soglie di rilevanza europea appalti 2024-2025",
        url="https://www.anticorruzione.it/",
        note=(
            "Soglie di rilevanza europea in vigore dal 1 gennaio 2024 (Reg. UE 2023/2469): "
            "lavori € 5.538.000, forniture/servizi PA centrale € 143.000, "
            "altre stazioni appaltanti € 221.000, enti aggiudicatori € 443.000. "
            "Scadute il 31 dicembre 2025 — sostituite dalle soglie 2026-2027."
        ),
    ),
    "anac_soglie_2026": FonteOperativa(
        code="anac_soglie_2026",
        title="ANAC - soglie di rilevanza europea appalti 2026-2027",
        url="https://www.anticorruzione.it/",
        note=(
            "Soglie di rilevanza europea in vigore dal 1 gennaio 2026 (Reg. UE 2025/2150, 2025/2151, 2025/2152): "
            "lavori € 5.404.000, forniture/servizi PA centrale € 140.000, "
            "altre stazioni appaltanti € 216.000, enti aggiudicatori € 432.000. "
            "Aggiornate ogni 2 anni dalla Commissione europea."
        ),
    ),
    # ── Senato ────────────────────────────────────────────────────────────────
    "senato_portale": FonteOperativa(
        code="senato_portale",
        title="Senato della Repubblica - portale ufficiale",
        url="https://www.senato.it/",
        note="Fonte per iter legislativo, disegni di legge, commissioni e testi approvati.",
    ),
    # ── Corte EDU / CEDU ─────────────────────────────────────────────────────
    "cedu_portale": FonteOperativa(
        code="cedu_portale",
        title="Corte europea dei diritti dell'uomo (CEDU)",
        url="https://www.echr.coe.int/",
        note=(
            "Fonte primaria per sentenze CEDU rilevanti per il diritto italiano (equo processo, "
            "liberta personale, privacy, proprieta). Ricerca in HUDOC: https://hudoc.echr.coe.int/"
        ),
    ),
    # ── Normativa antiusura (L. 108/1996) ────────────────────────────────────
    "legge_108_1996_usura": FonteOperativa(
        code="legge_108_1996_usura",
        title="L. 108/1996 - disciplina antiusura",
        url="https://www.normattiva.it/uri-res/N2Ls?urn%3Anir%3Astato%3Alegge%3A1996-03-07%3B108%21vig=",
        note="Base normativa per usura, soglie antiusura e criteri di determinazione dei TEGM.",
    ),
    # ── Normativa canoni di locazione ─────────────────────────────────────────
    "legge_431_1998_locazioni": FonteOperativa(
        code="legge_431_1998_locazioni",
        title="L. 431/1998 - locazioni abitative",
        url="https://www.normattiva.it/uri-res/N2Ls?urn%3Anir%3Astato%3Alegge%3A1998-12-09%3B431%21vig=",
        note="Disciplina delle locazioni ad uso abitativo con aggiornamento ISTAT FOI.",
    ),
    # ── Codice dei Contratti Pubblici ─────────────────────────────────────────
    "dlgs_36_2023_contratti": FonteOperativa(
        code="dlgs_36_2023_contratti",
        title="D.Lgs. 36/2023 - Codice dei contratti pubblici",
        url="https://www.normattiva.it/uri-res/N2Ls?urn%3Anir%3Astato%3Adecreto.legislativo%3A2023-03-31%3B36%21vig=",
        note="Testo vigente del Codice dei contratti pubblici (in vigore dal 1 luglio 2023), rilevante per studi che assistono in appalti e concessioni.",
    ),
}

# Serie storiche dei saggi legale (art. 1284 c.c.) e moratorio commerciale
# (D.Lgs. 231/2002): righe e fonti stanno nel modulo dati versionato
# ``pct/data/tassi_storici.json``, letto dai testi ufficiali di Gazzetta Ufficiale
# e Normattiva il 31/10/2026 (regola delle fonti certe). Se il file manca
# l'import fallisce: niente tabelle tassi senza la loro fonte.
_TASSI_STORICI_PATH = Path(__file__).resolve().parent / "data" / "tassi_storici.json"


def _carica_tassi_storici() -> Dict[str, Any]:
    dati = json.loads(_TASSI_STORICI_PATH.read_text(encoding="utf-8"))
    for code, fonte in dict(dati.get("fonti") or {}).items():
        if code in FONTI_OPERATIVE:
            raise ValueError(f"Fonte storica duplicata in FONTI_OPERATIVE: {code}")
        FONTI_OPERATIVE[code] = FonteOperativa(code=code, **fonte)
    return dati


_TASSI_STORICI: Dict[str, Any] = _carica_tassi_storici()


def _righe_storiche(table_id: str) -> List[Dict[str, Any]]:
    return [dict(row) for row in _TASSI_STORICI.get(table_id) or []]


def _codici_fonte(rows: Iterable[Mapping[str, Any]], *extra: str) -> List[str]:
    codici: List[str] = []
    for code in [*(str(row.get("source_code") or "") for row in rows), *extra]:
        if code and code not in codici:
            codici.append(code)
    return codici


def _slug_component(value: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "_", (value or "").strip().lower())
    return value.strip("_")


def _watch_source_ids_for_url(url: str) -> List[str]:
    value = (url or "").lower()
    source_ids: List[str] = []
    mapping = (
        ("normattiva.it", "normattiva"),
        ("gazzettaufficiale.it", "gazzetta_ufficiale"),
        ("consiglionazionaleforense.it", "cnf"),
        ("codicedeontologico-cnf.it", "cnf"),
        ("mediazione.giustizia.it", "registro_mediazione"),
        ("mg_3_4_15.page", "registro_mediazione"),
        ("registro_organismi_mediazione", "registro_mediazione"),
        ("pst.giustizia.it", "pst_giustizia"),
        ("giustizia-amministrativa.it", "giustizia_amministrativa"),
        ("cortedicassazione.it", "cassazione"),
        ("cortecostituzionale.it", "corte_costituzionale"),
        ("eur-lex.europa.eu", "eur_lex"),
        ("fatturapa.gov.it", "fatturapa"),
        ("agenziaentrate.gov.it", "agenzia_entrate"),
        ("www1.agenziaentrate.gov.it", "agenzia_entrate"),
        ("inps.it", "gazzetta_ufficiale"),
        ("bancaditalia.it", "bancaditalia"),
        ("mef.gov.it", "bancaditalia"),
        ("istat.it", "istat"),
        ("cassaforense.it", "cassa_forense"),
        ("corteconti.it", "corte_conti"),
        ("lavoro.gov.it", "ministero_lavoro"),
        ("anticorruzione.it", "anac"),
        ("senato.it", "senato"),
        ("echr.coe.int", "cedu"),
        ("hudoc.echr.coe.int", "cedu"),
    )
    for needle, source_id in mapping:
        if needle in value and source_id not in source_ids:
            source_ids.append(source_id)
    return source_ids or ["normattiva"]


def _source_codes_for_watch_ids(source_ids: Iterable[str]) -> List[str]:
    mapping = {
        "normattiva": "normattiva_portale",
        "gazzetta_ufficiale": "gazzetta_ufficiale_portale",
        "cnf": "cnf_portale",
        "registro_mediazione": "registro_mediazione_portale",
        "pst_giustizia": "pst_portale",
        "giustizia_amministrativa": "giustizia_amministrativa_portale",
        "cassazione": "cassazione_portale",
        "corte_costituzionale": "corte_costituzionale_portale",
        "eur_lex": "eur_lex_portale",
        "agenzia_entrate": "agenzia_entrate_fec",
        "fatturapa": "fatturapa_specifiche",
        "bancaditalia": "bancaditalia_portale",
        "istat": "istat_portale",
        "cassa_forense": "cassa_forense_portale",
        "corte_conti": "corte_conti_portale",
        "ministero_lavoro": "ministero_lavoro_portale",
        "anac": "anac_portale",
        "senato": "senato_portale",
        "cedu": "cedu_portale",
    }
    rows: List[str] = []
    for source_id in source_ids or []:
        code = mapping.get(source_id)
        if code and code not in rows:
            rows.append(code)
    return rows


def _build_reference_code(title: str, article: str, url: str) -> str:
    base = _slug_component(title) or "riferimento"
    article_part = _slug_component(article)
    url_part = hashlib.sha1((url or title).encode("utf-8")).hexdigest()[:8]
    if article_part:
        return f"{base}_{article_part}_{url_part}"
    return f"{base}_{url_part}"


def canonical_reference_catalog_definition() -> Dict[str, Any]:
    from pct.motore_preventivo import catalogo_riferimenti_normativi

    reference_rows = []
    source_ids: List[str] = []
    source_codes: List[str] = []
    for ref in catalogo_riferimenti_normativi():
        watch_ids = _watch_source_ids_for_url(ref.get("url", ""))
        for source_id in watch_ids:
            if source_id not in source_ids:
                source_ids.append(source_id)
        for code in _source_codes_for_watch_ids(watch_ids):
            if code not in source_codes:
                source_codes.append(code)
        reference_rows.append(
            {
                "reference_code": _build_reference_code(
                    ref.get("title", ""),
                    ref.get("article", ""),
                    ref.get("url", ""),
                ),
                "title": ref.get("title", ""),
                "article": ref.get("article", ""),
                "description": ref.get("description", ""),
                "url": ref.get("url", ""),
                "areas": list(ref.get("areas", []) or []),
                "tipologie_ids": list(ref.get("tipologie_ids", []) or []),
                "tipologie_labels": list(ref.get("tipologie_labels", []) or []),
                "motori": list(ref.get("motori", []) or []),
                "redattori": list(ref.get("redattori", []) or []),
                "watch_source_ids": watch_ids,
            }
        )

    reference_rows.sort(key=lambda item: (item["title"], item["article"], item["url"]))
    return {
        "id": "riferimenti_normativi_catalogo",
        "title": "Catalogo riferimenti normativi ufficiali",
        "category": "riferimenti_normativi",
        "description": (
            "Catalogo centralizzato delle norme ufficiali richiamate dai motori legali, "
            "dal preventivo guidato e dai redattori interni."
        ),
        "strategy": "seed_mirror",
        "source_codes": source_codes or ["normattiva_portale", "gazzetta_ufficiale_portale"],
        "watch_source_ids": source_ids or ["normattiva", "gazzetta_ufficiale"],
        "rows": reference_rows,
        "defaults": {"total_references": len(reference_rows)},
        "published_at": SEED_REVISION,
        "effective_from": SEED_REVISION,
    }


USURA_CATEGORY_ALIASES = {
    "carte_credito_revolving": "credito_revolving",
    "factoring": "factoring_fino_50000",
}


def _normalize_usura_category(category: str) -> str:
    value = (category or "").strip()
    return USURA_CATEGORY_ALIASES.get(value, value)


# Categorie dell'Allegato A dei decreti MEF trimestrali (classificazione D.M. MEF annuale).
USURA_CATEGORIE_ETICHETTE: Dict[str, str] = {
    "aperture_credito_cc_fino_5000": "Aperture di credito in conto corrente fino a € 5.000",
    "aperture_credito_cc_oltre_5000": "Aperture di credito in conto corrente oltre € 5.000",
    "scoperti_senza_affidamento_fino_1500": "Scoperti senza affidamento fino a € 1.500",
    "scoperti_senza_affidamento_oltre_1500": "Scoperti senza affidamento oltre € 1.500",
    "anticipi_sconti_crediti_fino_50000": "Anticipi su crediti e sconti fino a € 50.000",
    "anticipi_sconti_crediti_50000_200000": "Anticipi su crediti e sconti da € 50.000 a € 200.000",
    "anticipi_sconti_crediti_oltre_200000": "Anticipi su crediti e sconti oltre € 200.000",
    "credito_personale": "Credito personale",
    "credito_finalizzato": "Credito finalizzato",
    "factoring_fino_50000": "Factoring fino a € 50.000",
    "factoring_oltre_50000": "Factoring oltre € 50.000",
    "leasing_immobiliare_fisso": "Leasing immobiliare a tasso fisso",
    "leasing_immobiliare_variabile": "Leasing immobiliare a tasso variabile",
    "leasing_aeronavale_autoveicoli_fino_25000": "Leasing aeronavale e su autoveicoli fino a € 25.000",
    "leasing_aeronavale_autoveicoli_oltre_25000": "Leasing aeronavale e su autoveicoli oltre € 25.000",
    "leasing_strumentale_fino_25000": "Leasing strumentale fino a € 25.000",
    "leasing_strumentale_oltre_25000": "Leasing strumentale oltre € 25.000",
    "mutui_ipotecari_fisso": "Mutui con garanzia ipotecaria a tasso fisso",
    "mutui_ipotecari_variabile": "Mutui con garanzia ipotecaria a tasso variabile",
    "cessione_quinto_fino_15000": "Cessione del quinto fino a € 15.000",
    "cessione_quinto_oltre_15000": "Cessione del quinto oltre € 15.000",
    "credito_revolving": "Credito revolving",
    "carte_credito": "Finanziamenti con utilizzo di carte di credito",
    "altri_finanziamenti": "Altri finanziamenti",
}


def _tasso_usura_rows_2026() -> List[Dict[str, Any]]:
    labels = USURA_CATEGORIE_ETICHETTE
    quarters = [
        (
            "2026-Q1",
            "2026-01-01",
            "2026-03-31",
            "mef_tassi_usura_2026_q1",
            [
                ("aperture_credito_cc_fino_5000", 10.54, 17.1750),
                ("aperture_credito_cc_oltre_5000", 8.88, 15.1000),
                ("scoperti_senza_affidamento_fino_1500", 15.65, 23.5625),
                ("scoperti_senza_affidamento_oltre_1500", 15.74, 23.6750),
                ("anticipi_sconti_crediti_fino_50000", 8.05, 14.0625),
                ("anticipi_sconti_crediti_50000_200000", 6.51, 12.1375),
                ("anticipi_sconti_crediti_oltre_200000", 4.99, 10.2375),
                ("credito_personale", 11.46, 18.3250),
                ("credito_finalizzato", 11.03, 17.7875),
                ("factoring_fino_50000", 6.39, 11.9875),
                ("factoring_oltre_50000", 4.72, 9.9000),
                ("leasing_immobiliare_fisso", 5.77, 11.2125),
                ("leasing_immobiliare_variabile", 5.28, 10.6000),
                ("leasing_aeronavale_autoveicoli_fino_25000", 9.26, 15.5750),
                ("leasing_aeronavale_autoveicoli_oltre_25000", 8.20, 14.2500),
                ("leasing_strumentale_fino_25000", 9.88, 16.3500),
                ("leasing_strumentale_oltre_25000", 7.17, 12.9625),
                ("mutui_ipotecari_fisso", 3.96, 8.9500),
                ("mutui_ipotecari_variabile", 4.13, 9.1625),
                ("cessione_quinto_fino_15000", 13.73, 21.1625),
                ("cessione_quinto_oltre_15000", 9.46, 15.8250),
                ("credito_revolving", 15.77, 23.7125),
                ("carte_credito", 11.76, 18.7000),
                ("altri_finanziamenti", 14.54, 22.1750),
            ],
        ),
        (
            "2026-Q4",
            "2026-10-01",
            "2026-12-31",
            "mef_tassi_usura_2026_q4",
            [
                # Allegato A al D.M. MEF 28/09/2026 (G.U. n. 227 del 30/09/2026, pag. 42),
                # rilevazione 1 aprile - 30 giugno 2026.
                ("aperture_credito_cc_fino_5000", 10.80, 17.5000),
                ("aperture_credito_cc_oltre_5000", 9.12, 15.4000),
                ("scoperti_senza_affidamento_fino_1500", 16.08, 24.0800),
                ("scoperti_senza_affidamento_oltre_1500", 16.11, 24.1100),
                ("anticipi_sconti_crediti_fino_50000", 8.30, 14.3750),
                ("anticipi_sconti_crediti_50000_200000", 6.88, 12.6000),
                ("anticipi_sconti_crediti_oltre_200000", 5.31, 10.6375),
                ("credito_personale", 12.08, 19.1000),
                ("credito_finalizzato", 11.30, 18.1250),
                ("factoring_fino_50000", 6.58, 12.2250),
                ("factoring_oltre_50000", 5.38, 10.7250),
                ("leasing_immobiliare_fisso", 6.52, 12.1500),
                ("leasing_immobiliare_variabile", 5.82, 11.2750),
                ("leasing_aeronavale_autoveicoli_fino_25000", 9.51, 15.8875),
                ("leasing_aeronavale_autoveicoli_oltre_25000", 8.40, 14.5000),
                ("leasing_strumentale_fino_25000", 10.27, 16.8375),
                ("leasing_strumentale_oltre_25000", 7.50, 13.3750),
                ("mutui_ipotecari_fisso", 4.52, 9.6500),
                ("mutui_ipotecari_variabile", 4.34, 9.4250),
                ("cessione_quinto_fino_15000", 14.23, 21.7875),
                ("cessione_quinto_oltre_15000", 9.88, 16.3500),
                ("credito_revolving", 16.50, 24.5000),
                ("carte_credito", 12.15, 19.1875),
                ("altri_finanziamenti", 14.41, 22.0125),
            ],
        ),
        (
            "2026-Q3",
            "2026-07-01",
            "2026-09-30",
            "mef_tassi_usura_2026_q3",
            [
                ("aperture_credito_cc_fino_5000", 10.57, 17.2125),
                ("aperture_credito_cc_oltre_5000", 8.90, 15.1250),
                ("scoperti_senza_affidamento_fino_1500", 15.75, 23.6875),
                ("scoperti_senza_affidamento_oltre_1500", 15.88, 23.8500),
                ("anticipi_sconti_crediti_fino_50000", 8.12, 14.1500),
                ("anticipi_sconti_crediti_50000_200000", 6.53, 12.1625),
                ("anticipi_sconti_crediti_oltre_200000", 5.02, 10.2750),
                ("credito_personale", 11.68, 18.6000),
                ("credito_finalizzato", 10.97, 17.7125),
                ("factoring_fino_50000", 6.31, 11.8875),
                ("factoring_oltre_50000", 4.77, 9.9625),
                ("leasing_immobiliare_fisso", 6.36, 11.9500),
                ("leasing_immobiliare_variabile", 5.51, 10.8875),
                ("leasing_aeronavale_autoveicoli_fino_25000", 9.29, 15.6125),
                ("leasing_aeronavale_autoveicoli_oltre_25000", 8.24, 14.3000),
                ("leasing_strumentale_fino_25000", 9.93, 16.4125),
                ("leasing_strumentale_oltre_25000", 7.20, 13.0000),
                ("mutui_ipotecari_fisso", 4.21, 9.2625),
                ("mutui_ipotecari_variabile", 4.07, 9.0875),
                ("cessione_quinto_fino_15000", 13.87, 21.3375),
                ("cessione_quinto_oltre_15000", 9.57, 15.9625),
                ("credito_revolving", 16.21, 24.2100),
                ("carte_credito", 11.86, 18.8250),
                ("altri_finanziamenti", 14.48, 22.1000),
            ],
        ),
        (
            "2026-Q2",
            "2026-04-01",
            "2026-06-30",
            "mef_tassi_usura_2026_q2",
            [
                ("aperture_credito_cc_fino_5000", 10.53, 17.1625),
                ("aperture_credito_cc_oltre_5000", 8.86, 15.0750),
                ("scoperti_senza_affidamento_fino_1500", 15.76, 23.7000),
                ("scoperti_senza_affidamento_oltre_1500", 15.65, 23.5625),
                ("anticipi_sconti_crediti_fino_50000", 8.06, 14.0750),
                ("anticipi_sconti_crediti_50000_200000", 6.50, 12.1250),
                ("anticipi_sconti_crediti_oltre_200000", 4.97, 10.2125),
                ("credito_personale", 11.32, 18.1500),
                ("credito_finalizzato", 10.88, 17.6000),
                ("factoring_fino_50000", 6.41, 12.0125),
                ("factoring_oltre_50000", 4.66, 9.8250),
                ("leasing_immobiliare_fisso", 6.16, 11.7000),
                ("leasing_immobiliare_variabile", 5.43, 10.7875),
                ("leasing_aeronavale_autoveicoli_fino_25000", 9.24, 15.5500),
                ("leasing_aeronavale_autoveicoli_oltre_25000", 8.26, 14.3250),
                ("leasing_strumentale_fino_25000", 9.92, 16.4000),
                ("leasing_strumentale_oltre_25000", 7.21, 13.0125),
                ("mutui_ipotecari_fisso", 4.05, 9.0625),
                ("mutui_ipotecari_variabile", 4.08, 9.1000),
                ("cessione_quinto_fino_15000", 13.85, 21.3125),
                ("cessione_quinto_oltre_15000", 9.44, 15.8000),
                ("credito_revolving", 16.07, 24.0700),
                ("carte_credito", 11.57, 18.4625),
                ("altri_finanziamenti", 14.23, 21.7875),
            ],
        ),
    ]
    rows: List[Dict[str, Any]] = []
    for quarter, start, end, source_code, values in quarters:
        for category, tegm, soglia in values:
            rows.append(
                {
                    "quarter": quarter,
                    "start": start,
                    "end": end,
                    "category": category,
                    "tegm": tegm,
                    "soglia": soglia,
                    "label": labels[category],
                    "source_code": source_code,
                }
            )
    return rows


@functools.lru_cache(maxsize=1)
def _valori_predefiniti_canonici() -> Dict[str, Dict[str, Any]]:
    """Solo i «defaults» delle tabelle canoniche, calcolati una volta per processo.

    get_table() ricostruiva tutte le definizioni (13.398 riferimenti) a ogni tabella letta:
    87 volte per aprire «Cerca norme, sentenze e prassi», circa 1 s di calcolo a vuoto.
    Le definizioni sono costanti del codice; il chiamante riceve una copia.
    """
    return {table_id: dict(definition.get("defaults") or {})
            for table_id, definition in canonical_table_definitions().items()}


def canonical_table_definitions() -> Dict[str, Dict[str, Any]]:
    interesse_legale_rows = _righe_storiche("interesse_legale") + [
        {"start": "2024-01-01", "end": "2024-12-31", "rate": 2.50, "label": "Interesse legale 2024",
         "source_code": "interesse_legale_2024", "decreto": "D.M. MEF 29 novembre 2023",
         "gazzetta": "G.U. Serie generale n. 288 dell'11 dicembre 2023 (23A06669)"},
        {"start": "2025-01-01", "end": "2025-12-31", "rate": 2.00, "label": "Interesse legale 2025",
         "source_code": "interesse_legale_2025", "decreto": "D.M. MEF 10 dicembre 2024",
         "gazzetta": "G.U. Serie generale n. 294 del 16 dicembre 2024 (24A06721)"},
        {"start": "2026-01-01", "end": "2026-12-31", "rate": 1.60, "label": "Interesse legale 2026",
         "source_code": "interesse_legale_2026", "decreto": "D.M. MEF 10 dicembre 2025",
         "gazzetta": "G.U. Serie generale n. 289 del 13 dicembre 2025 (25A06705)"},
    ]
    _magg_8 = "art. 2, lett. e), D.Lgs. 231/2002 come modificato dal D.Lgs. 192/2012 (+8 punti)"
    mora_commerciale_rows = _righe_storiche("mora_commerciale") + [
        {"start": "2025-01-01", "end": "2025-06-30", "rate": 11.15, "reference_rate": 3.15, "maggiorazione": 8.0,
         "label": "Mora commerciale 1 semestre 2025", "source_code": "mora_231_2025_h1",
         "comunicato": "Comunicato MEF, G.U. Serie generale n. 63 del 17 marzo 2025 (25A01696)",
         "norma_maggiorazione": _magg_8},
        {"start": "2025-07-01", "end": "2025-12-31", "rate": 10.15, "reference_rate": 2.15, "maggiorazione": 8.0,
         "label": "Mora commerciale 2 semestre 2025", "source_code": "mora_231_2025_h2",
         "comunicato": "Comunicato MEF, G.U. Serie generale n. 161 del 14 luglio 2025 (25A03971)",
         "norma_maggiorazione": _magg_8},
        {"start": "2026-01-01", "end": "2026-06-30", "rate": 10.15, "reference_rate": 2.15, "maggiorazione": 8.0,
         "label": "Mora commerciale 1 semestre 2026", "source_code": "mora_231_2026_h1",
         "comunicato": "Comunicato MEF, G.U. Serie generale n. 15 del 20 gennaio 2026 (26A00172)",
         "norma_maggiorazione": _magg_8},
        {"start": "2026-07-01", "end": "2026-12-31", "rate": 10.40, "reference_rate": 2.40, "maggiorazione": 8.0,
         "label": "Mora commerciale 2 semestre 2026", "source_code": "mora_231_2026_h2",
         "comunicato": "Comunicato MEF, G.U. Serie generale n. 163 del 16 luglio 2026 (26A03514)",
         "norma_maggiorazione": _magg_8},
    ]
    definitions = {
        "contributo_unificato_civile": {
            "id": "contributo_unificato_civile",
            "title": "Contributo unificato civile",
            "category": "contributi",
            "description": "Scaglioni contributo unificato per il civile ordinario e base di calcolo per il decreto ingiuntivo.",
            "strategy": "seed_mirror",
            "source_codes": ["dpr_115_2002", "cu_viterbo"],
            "watch_source_ids": ["normattiva", "gazzetta_ufficiale"],
            "rows": [
                {"max_value": 1100.0, "amount": 43.0},
                {"max_value": 5200.0, "amount": 98.0},
                {"max_value": 26000.0, "amount": 237.0},
                {"max_value": 52000.0, "amount": 518.0},
                {"max_value": 260000.0, "amount": 759.0},
                {"max_value": 520000.0, "amount": 1214.0},
                {"max_value": None, "amount": 1686.0},
            ],
            "defaults": {
                "indeterminabile_amount": 518.0,
                "non_indicato_amount": 1686.0,
            },
            "published_at": "",
            "effective_from": "2024-01-01",
        },
        "contributo_unificato_tributario": {
            "id": "contributo_unificato_tributario",
            "title": "Contributo unificato tributario",
            "category": "contributi",
            "description": "Scaglioni contributo unificato per il contenzioso tributario.",
            "strategy": "seed_mirror",
            "source_codes": ["dpr_115_2002"],
            "watch_source_ids": ["normattiva", "gazzetta_ufficiale"],
            "rows": [
                {"max_value": 2582.28, "amount": 30.0},
                {"max_value": 5000.0, "amount": 60.0},
                {"max_value": 25000.0, "amount": 120.0},
                {"max_value": 75000.0, "amount": 250.0},
                {"max_value": 200000.0, "amount": 500.0},
                {"max_value": None, "amount": 1500.0},
            ],
            "defaults": {
                "indeterminabile_amount": 120.0,
                "non_indicato_amount": 1500.0,
            },
            "published_at": "",
            "effective_from": "2024-01-01",
        },
        "contributo_unificato_speciali": {
            "id": "contributo_unificato_speciali",
            "title": "Contributo unificato casi speciali",
            "category": "contributi",
            "description": "Importi fissi o speciali per volontaria giurisdizione e amministrativo.",
            "strategy": "seed_mirror",
            "source_codes": ["dpr_115_2002", "cu_admin"],
            "watch_source_ids": ["normattiva", "gazzetta_ufficiale"],
            "rows": [
                {"category": "volontaria_giurisdizione", "amount": 98.0},
                {"category": "separazione_consensuale", "amount": 43.0},
                {"category": "ricerca_beni_492bis", "amount": 43.0},
                {"category": "cittadinanza_italiana", "amount": 600.0},
                {"category": "esecuzione_immobiliare", "amount": 278.0},
                {"category": "altri_processi_esecutivi", "amount": 139.0},
                {"category": "esecuzione_mobiliare_sotto_2500", "amount": 43.0},
                {"category": "opposizione_atti_esecutivi", "amount": 168.0},
                {"category": "procedura_fallimentare", "amount": 851.0},
                {"category": "amministrativo_accesso_soggiorno_cittadinanza", "amount": 300.0},
                {"category": "amministrativo_ordinario", "amount": 650.0},
                {"category": "amministrativo_rito_abbreviato", "amount": 1800.0},
                {"category": "amministrativo_appalti", "max_value": 200000.0, "amount": 2000.0},
                {"category": "amministrativo_appalti", "max_value": 1000000.0, "amount": 4000.0},
                {"category": "amministrativo_appalti", "max_value": None, "amount": 6000.0},
                {"category": "amministrativo_ottemperanza", "amount": 300.0},
            ],
            "published_at": "",
            "effective_from": "2024-01-01",
        },
        "interesse_legale": {
            "id": "interesse_legale",
            "title": "Interessi legali",
            "category": "tassi",
            "description": (
                "Saggi di interesse legale ex art. 1284 c.c. per anno solare dal 19/04/1942: "
                "testo originario (5%), L. 353/1990 (10%), L. 662/1996 (5%) e decreti annuali "
                "del Ministro del tesoro / dell'economia e delle finanze."
            ),
            "strategy": "seed_mirror",
            "source_codes": _codici_fonte(interesse_legale_rows),
            "watch_source_ids": ["gazzetta_ufficiale"],
            "rows": interesse_legale_rows,
            "notes": [
                "Una riga per anno solare (giorni effettivi su 365/366); negli anni senza nuovo decreto "
                "il saggio resta invariato (art. 1284, primo comma, c.c.) e la riga cita il decreto vigente.",
            ],
            "published_at": "2025-12-13",
            "effective_from": "1942-04-19",
        },
        "mora_commerciale": {
            "id": "mora_commerciale",
            "title": "Interessi moratori ex D.Lgs. 231/2002",
            "category": "tassi",
            "description": (
                "Tassi di mora commerciale per semestre: tasso di riferimento BCE comunicato dal MEF in "
                "Gazzetta Ufficiale maggiorato di 7 punti fino al 31/12/2012 e di 8 punti dal 01/01/2013."
            ),
            "strategy": "seed_mirror",
            "source_codes": _codici_fonte(
                mora_commerciale_rows, "dlgs_231_2002_art5_originario", "dlgs_192_2012"
            ),
            "watch_source_ids": ["gazzetta_ufficiale"],
            "rows": mora_commerciale_rows,
            "notes": [
                "Art. 11 D.Lgs. 231/2002: la disciplina si applica ai contratti conclusi dall'8 agosto 2002; "
                "la serie parte da quella data (tasso del 2 semestre 2002 dal comunicato in G.U. n. 33/2003).",
                "Maggiorazione: 7 punti (art. 5 D.Lgs. 231/2002, testo originario) per i semestri fino al "
                "2 semestre 2012; 8 punti dal 1 semestre 2013 (D.Lgs. 192/2012). L'art. 3 D.Lgs. 192/2012 "
                "applica gli 8 punti alle transazioni concluse dal 01/01/2013: per contratti anteriori la "
                "maggiorazione resta di 7 punti anche nei semestri successivi.",
            ],
            "published_at": "2026-07-16",
            "effective_from": "2002-08-08",
        },
        "pignoramento_soglie": {
            "id": "pignoramento_soglie",
            "title": "Soglie pignoramento stipendio e pensione",
            "category": "esecuzioni",
            "description": "Regole operative per quote ordinarie, esattoriali, alimentari e minimo pensionistico.",
            "strategy": "seed_mirror",
            "source_codes": ["art_545_cpc", "dpr_602_1973", "assegno_sociale_2026"],
            "watch_source_ids": ["normattiva", "gazzetta_ufficiale"],
            "rows": [
                {"rule_code": "ordinario_quota", "value": 20.0, "unit": "percent"},
                {"rule_code": "esattoriale_fino_2500", "value": 10.0, "unit": "percent"},
                {"rule_code": "esattoriale_fino_5000", "value": 14.2857, "unit": "percent"},
                {"rule_code": "esattoriale_oltre_5000", "value": 20.0, "unit": "percent"},
                {"rule_code": "alimentare_default", "value": 33.33, "unit": "percent"},
                {"rule_code": "pensione_minimo_multiplier", "value": 2.0, "unit": "multiplier"},
                {"rule_code": "pensione_minimo_assoluto", "value": 1000.0, "unit": "eur"},
            ],
            "published_at": "2025-12-19",
            "effective_from": "2026-01-01",
        },
        "assegno_sociale": {
            "id": "assegno_sociale",
            "title": "Assegno sociale",
            "category": "previdenza",
            "description": "Importo mensile dell'assegno sociale, base del minimo impignorabile di stipendi e pensioni (art. 545 c.p.c.).",
            "strategy": "seed_mirror",
            "source_codes": ["assegno_sociale_2026"],
            "watch_source_ids": ["gazzetta_ufficiale"],
            "rows": [
                {"year": 2026, "monthly_amount": 546.24, "source_code": "assegno_sociale_2026"},
            ],
            "published_at": "2025-12-19",
            "effective_from": "2026-01-01",
        },
        "ctu_vacazioni": {
            "id": "ctu_vacazioni",
            "title": "Vacazioni CTU",
            "category": "compensi_ausiliari",
            "description": "Importi per vacazioni di consulenti tecnici, interpreti e ausiliari.",
            "strategy": "seed_mirror",
            "source_codes": ["l_319_1980", "dm_30_05_2002"],
            "watch_source_ids": ["gazzetta_ufficiale", "normattiva"],
            "rows": [
                {"kind": "prima", "amount": 14.68, "decreto": "D.M. 30 maggio 2002",
                 "note": "Onorario per la prima vacazione. L'art. 54 D.P.R. 115/2002 prevede l'adeguamento triennale con decreto dirigenziale del Ministero della giustizia: verificare l'esistenza di un decreto successivo."},
                {"kind": "successiva", "amount": 8.15, "decreto": "D.M. 30 maggio 2002",
                 "note": "Onorario per ciascuna vacazione successiva alla prima."},
            ],
            "published_at": "2002-08-05",
            "effective_from": "2002-08-05",
        },
        "registro_organismi_mediazione": {
            "id": "registro_organismi_mediazione",
            "title": "Registro organismi di mediazione",
            "category": "registri_ministeriali",
            "description": (
                "Metadata ufficiali del registro ministeriale degli organismi di mediazione, "
                "utili per verifiche operative, checklist ADR e preventivi."
            ),
            "strategy": "seed_mirror",
            "source_codes": ["registro_mediazione_portale", "registro_mediazione_diretto"],
            "watch_source_ids": ["registro_mediazione"],
            "rows": [
                {
                    "registry_code": "rom",
                    "title": "Registro degli organismi di mediazione",
                    "official_info_url": "https://www.giustizia.it/giustizia/it/mg_3_4_15.page",
                    "official_registry_url": "https://mediazione.giustizia.it/ROM/ALBOORGANISMIMEDIAZIONE.ASPX",
                    "consultation_mode": "Microsoft Edge in modalita compatibilita con Internet Explorer",
                    "responsible_office": "Dipartimento per gli affari di giustizia - Reparto IV - Registri e Albi",
                    "support_email": "assistenza.mediazione.dgcivile.dag@giustizia.it",
                    "notes": (
                        "Scheda ministeriale aggiornata al 4 marzo 2026; il portale albi, registri ed elenchi "
                        "risulta aggiornato al 30 marzo 2026."
                    ),
                }
            ],
            "defaults": {"registry_kind": "organismi_mediazione"},
            "published_at": "2026-03-04",
            "effective_from": "2026-03-04",
        },
        "organismi_mediazione_elenco": {
            "id": "organismi_mediazione_elenco",
            "title": "Elenco organismi di mediazione italiani",
            "category": "registri_ministeriali",
            "description": (
                "Elenco consultabile degli organismi di mediazione italiani, sincronizzato quando "
                "il registro ministeriale diretto è disponibile."
            ),
            "strategy": "live_registry",
            "source_codes": ["registro_mediazione_portale", "registro_mediazione_diretto"],
            "watch_source_ids": ["registro_mediazione"],
            "rows": [],
            "defaults": {
                "registry_kind": "organismi_mediazione",
                "official_info_url": "https://www.giustizia.it/giustizia/it/mg_3_4_15.page",
                "official_registry_url": "https://mediazione.giustizia.it/ROM/ALBOORGANISMIMEDIAZIONE.ASPX",
                "consultation_mode": "Microsoft Edge in modalita compatibilita con Internet Explorer",
                "row_count": 0,
            },
            "published_at": "2026-03-04",
            "effective_from": "2026-03-04",
        },
        "mediazione_costi_odm_dm150": {
            "id": "mediazione_costi_odm_dm150",
            "title": "Mediazione civile - costi organismo D.M. 150/2023",
            "category": "adr_mediazione",
            "description": (
                "Scaglioni ufficiali per spese di avvio, spese del primo incontro e importi "
                "minimi Tabella A degli organismi di mediazione ex D.M. 150/2023."
            ),
            "strategy": "seed_mirror",
            "source_codes": ["dm_150_2023_mediazione", "registro_mediazione_portale"],
            "watch_source_ids": ["gazzetta_ufficiale", "registro_mediazione"],
            "rows": [
                {
                    "from_value": 0.0,
                    "to_value": 1000.0,
                    "label": "Fino a € 1.000",
                    "spese_avvio": 40.0,
                    "spese_primo_incontro": 60.0,
                    "tabella_a_minimo": 80.0,
                },
                {
                    "from_value": 1000.01,
                    "to_value": 5000.0,
                    "label": "Da € 1.000,01 a € 5.000",
                    "spese_avvio": 75.0,
                    "spese_primo_incontro": 120.0,
                    "tabella_a_minimo": 160.0,
                },
                {
                    "from_value": 5000.01,
                    "to_value": 10000.0,
                    "label": "Da € 5.000,01 a € 10.000",
                    "spese_avvio": 75.0,
                    "spese_primo_incontro": 120.0,
                    "tabella_a_minimo": 290.0,
                },
                {
                    "from_value": 10000.01,
                    "to_value": 25000.0,
                    "label": "Da € 10.000,01 a € 25.000",
                    "spese_avvio": 75.0,
                    "spese_primo_incontro": 120.0,
                    "tabella_a_minimo": 440.0,
                },
                {
                    "from_value": 25000.01,
                    "to_value": 50000.0,
                    "label": "Da € 25.000,01 a € 50.000",
                    "spese_avvio": 75.0,
                    "spese_primo_incontro": 120.0,
                    "tabella_a_minimo": 720.0,
                },
                {
                    "from_value": 50000.01,
                    "to_value": 150000.0,
                    "label": "Da € 50.000,01 a € 150.000",
                    "spese_avvio": 110.0,
                    "spese_primo_incontro": 170.0,
                    "tabella_a_minimo": 1200.0,
                },
                {
                    "from_value": 150000.01,
                    "to_value": 250000.0,
                    "label": "Da € 150.000,01 a € 250.000",
                    "spese_avvio": 110.0,
                    "spese_primo_incontro": 170.0,
                    "tabella_a_minimo": 1500.0,
                },
                {
                    "from_value": 250000.01,
                    "to_value": 500000.0,
                    "label": "Da € 250.000,01 a € 500.000",
                    "spese_avvio": 110.0,
                    "spese_primo_incontro": 170.0,
                    "tabella_a_minimo": 2500.0,
                },
                {
                    "from_value": 500000.01,
                    "to_value": 1500000.0,
                    "label": "Da € 500.000,01 a € 1.500.000",
                    "spese_avvio": 110.0,
                    "spese_primo_incontro": 170.0,
                    "tabella_a_minimo": 3900.0,
                },
                {
                    "from_value": 1500000.01,
                    "to_value": 2500000.0,
                    "label": "Da € 1.500.000,01 a € 2.500.000",
                    "spese_avvio": 110.0,
                    "spese_primo_incontro": 170.0,
                    "tabella_a_minimo": 4600.0,
                },
                {
                    "from_value": 2500000.01,
                    "to_value": 5000000.0,
                    "label": "Da € 2.500.000,01 a € 5.000.000",
                    "spese_avvio": 110.0,
                    "spese_primo_incontro": 170.0,
                    "tabella_a_minimo": 6500.0,
                },
                {
                    "from_value": 5000000.01,
                    "to_value": None,
                    "label": "Oltre € 5.000.000",
                    "spese_avvio": 110.0,
                    "spese_primo_incontro": 170.0,
                    "tabella_a_minimo_rate_min": 0.002,
                    "tabella_a_minimo_rate_max": 0.003,
                },
                {
                    "from_value": 0.0,
                    "to_value": None,
                    "label": "Valore indeterminabile",
                    "kind": "indeterminabile",
                    "spese_avvio": 110.0,
                    "spese_primo_incontro": 170.0,
                    "tabella_a_minimo": 1200.0,
                },
            ],
            "defaults": {
                "regime_standard": "volontaria",
                "regime_ridotto": "obbligatoria_demandata",
                "riduzione_obbligatoria_multiplier": 0.8,
                "esito_primo_accordo_multiplier": 1.10,
                "esito_successivi_accordo_multiplier": 1.25,
                "maggiorazione_art31_comma3_multiplier": 1.20,
                "indeterminabile_reference_label": "Da € 50.000,01 a € 150.000",
            },
            "published_at": "2023-10-31",
            "effective_from": "2023-11-15",
        },
        "tariffario_forense_scaglioni": {
            "id": "tariffario_forense_scaglioni",
            "title": "Tariffario forense - scaglioni e tabelle",
            "category": "tariffario_forense",
            "description": "Scaglioni tabellari DM 55/2014 aggiornati dal DM 147/2022, distinti per tabella e fase.",
            "strategy": "seed_mirror",
            "source_codes": ["dm_55_2014_parametri", "dm_147_2022_parametri"],
            "watch_source_ids": ["normattiva", "gazzetta_ufficiale"],
            "rows": tariffario_scaglioni_rows(),
            "published_at": "2022-10-08",
            "effective_from": "2022-10-23",
        },
        "tariffario_forense_profili": {
            "id": "tariffario_forense_profili",
            "title": "Tariffario forense - profili di calcolo",
            "category": "tariffario_forense",
            "description": "Profili operativi per materia, grado, fasi, coefficiente e pratica suggerita.",
            "strategy": "seed_mirror",
            "source_codes": ["dm_55_2014_parametri", "dm_147_2022_parametri", "legge_forense_247_2012", "equo_compenso_49_2023"],
            "watch_source_ids": ["normattiva", "gazzetta_ufficiale"],
            "rows": tariffario_profile_rows(),
            "published_at": "2022-10-08",
            "effective_from": "2022-10-23",
        },
        "tariffario_forense_regole": {
            "id": "tariffario_forense_regole",
            "title": "Tariffario forense - regole tariffarie e competenza",
            "category": "tariffario_forense",
            "description": "Regole operative per materia, competenza, grado e pratica guidata condivise tra tariffario e preventivi.",
            "strategy": "seed_mirror",
            "source_codes": ["dm_55_2014_parametri", "dm_147_2022_parametri", "legge_forense_247_2012", "equo_compenso_49_2023"],
            "watch_source_ids": ["normattiva", "gazzetta_ufficiale"],
            "rows": tariffario_rule_rows(),
            "published_at": "2026-04-02",
            "effective_from": "2026-04-02",
        },
        "tariffario_forense_audit": {
            "id": "tariffario_forense_audit",
            "title": "Tariffario forense - audit di conformita",
            "category": "tariffario_forense",
            "description": "Audit strutturato delle regole tariffarie con stato di copertura, snapshot e note di verifica.",
            "strategy": "seed_mirror",
            "source_codes": ["dm_55_2014_parametri", "dm_147_2022_parametri", "legge_forense_247_2012", "equo_compenso_49_2023"],
            "watch_source_ids": ["normattiva", "gazzetta_ufficiale"],
            "rows": tariffario_audit_rows(),
            "published_at": "2026-04-02",
            "effective_from": "2026-04-02",
        },
        "tariffario_forense_opzioni": {
            "id": "tariffario_forense_opzioni",
            "title": "Tariffario forense - opzioni compenso",
            "category": "tariffario_forense",
            "description": "Opzioni compenso e componenti fiscali riusabili in tariffario, preventivi e parcelle.",
            "strategy": "seed_mirror",
            "source_codes": [
                "dm_55_2014_parametri",
                "dm_147_2022_parametri",
                "cassa_forense_art11",
                "dpr_633_1972_art15",
                "equo_compenso_49_2023",
            ],
            "watch_source_ids": ["normattiva", "gazzetta_ufficiale"],
            "rows": tariffario_option_rows(),
            "published_at": "2022-10-08",
            "effective_from": "2022-10-23",
        },
        "tariffario_forense_riferimenti": {
            "id": "tariffario_forense_riferimenti",
            "title": "Tariffario forense - riferimenti ufficiali",
            "category": "tariffario_forense",
            "description": "Catalogo dei riferimenti normativi ufficiali utilizzati dal tariffario e dal flusso economico.",
            "strategy": "seed_mirror",
            "source_codes": [
                "legge_forense_247_2012",
                "dm_55_2014_parametri",
                "dm_147_2022_parametri",
                "equo_compenso_49_2023",
                "cassa_forense_art11",
                "dpr_633_1972_art15",
                "dlgs_127_2015_fatturazione",
                "agenzia_entrate_fec",
                "fatturapa_specifiche",
            ],
            "watch_source_ids": ["normattiva", "gazzetta_ufficiale", "agenzia_entrate", "fatturapa"],
            "rows": tariffario_reference_rows(),
            "published_at": "2026-04-01",
            "effective_from": "2026-04-01",
        },
        "tariffario_forense_fatturazione": {
            "id": "tariffario_forense_fatturazione",
            "title": "Tariffario forense - canali fatturazione",
            "category": "tariffario_forense",
            "description": "Canali operativi che collegano il tariffario a preventivi, parcelle e fatturazione elettronica.",
            "strategy": "seed_mirror",
            "source_codes": ["legge_forense_247_2012", "dlgs_127_2015_fatturazione", "agenzia_entrate_fec", "fatturapa_specifiche"],
            "watch_source_ids": ["normattiva", "agenzia_entrate", "fatturapa"],
            "rows": tariffario_fatturazione_rows(),
            "published_at": "2026-04-01",
            "effective_from": "2026-04-01",
        },
        # ── Tassi usura ───────────────────────────────────────────────────────
        "tasso_usura": {
            "id": "tasso_usura",
            "title": "Tassi usura - soglie antiusura trimestrali",
            "category": "tassi",
            "description": (
                "Soglie antiusura trimestrali per categoria di operazione, calcolate come TEGM × 1,25 + 4 pp "
                "ai sensi della L. 108/1996. Aggiornate trimestralmente da MEF/Banca d'Italia e pubblicate "
                "in Gazzetta Ufficiale. Rilevanti per mutui, leasing, aperture di credito, prestiti personali "
                "e valutazione di nullita di clausole contrattuali per usura."
            ),
            "strategy": "seed_mirror",
            "source_codes": [
                "legge_108_1996_usura",
                "bancaditalia_tassi_usura",
                "mef_decreto_usura",
                "mef_tassi_usura_2026_q1",
                "mef_tassi_usura_2026_q2",
                "mef_tassi_usura_2026_q3",
                "mef_tassi_usura_2026_q4",
            ],
            "watch_source_ids": ["bancaditalia", "gazzetta_ufficiale"],
            "rows": _tasso_usura_rows_2026(),
            "defaults": {
                "note": (
                    "Soglia = TEGM x 1,25 + 4 punti percentuali, con differenza massima "
                    "di 8 punti tra limite e tasso medio (L. 108/1996 come modificata "
                    "dal D.L. 70/2011). Dati Q1-Q4 2026 letti dagli allegati ufficiali "
                    "ai decreti MEF in Gazzetta Ufficiale. Aggiornare ogni trimestre da "
                    "https://www.bancaditalia.it/compiti/vigilanza/compiti-vigilanza/tegm/ "
                    "e relativo decreto MEF in "
                    "https://www.dt.mef.gov.it/it/attivita_istituzionali/sistema_bancario_finanziario/anti_usura/categorie_creditizie/"
                ),
                "formula": "soglia = tegm * 1.25 + 4",
                "aggiornamento": "trimestrale",
            },
            "published_at": "2026-09-30",
            "effective_from": "2026-01-01",
        },
        # ── Tassi BCE ─────────────────────────────────────────────────────────
        "tasso_bce": {
            "id": "tasso_bce",
            "title": "Tassi BCE - operazioni di rifinanziamento principali",
            "category": "tassi",
            "description": (
                "Tassi di interesse BCE sulle operazioni di rifinanziamento principali. "
                "Rilevanti per il calcolo degli interessi moratori ex D.Lgs. 231/2002 "
                "e per la valutazione di clausole di indicizzazione."
            ),
            "strategy": "seed_mirror",
            "source_codes": ["bancaditalia_portale"],
            "watch_source_ids": ["bancaditalia", "gazzetta_ufficiale"],
            "rows": [
                {"start": "2024-06-12", "end": "2024-09-17", "rate": 4.25,
                 "label": "BCE operazioni principali rifinanziamento — dal 12/06/2024"},
                {"start": "2024-09-18", "end": "2024-10-22", "rate": 3.65,
                 "label": "BCE operazioni principali rifinanziamento — dal 18/09/2024"},
                {"start": "2024-10-23", "end": "2024-12-17", "rate": 3.40,
                 "label": "BCE operazioni principali rifinanziamento — dal 23/10/2024"},
                {"start": "2024-12-18", "end": "2025-01-29", "rate": 3.15,
                 "label": "BCE operazioni principali rifinanziamento — dal 18/12/2024"},
                {"start": "2025-01-30", "end": "2025-03-05", "rate": 2.90,
                 "label": "BCE operazioni principali rifinanziamento — dal 30/01/2025"},
                {"start": "2025-03-06", "end": "2025-04-16", "rate": 2.65,
                 "label": "BCE operazioni principali rifinanziamento — dal 06/03/2025"},
                {"start": "2025-04-17", "end": "2025-06-10", "rate": 2.40,
                 "label": "BCE operazioni principali rifinanziamento — dal 17/04/2025"},
                {"start": "2025-06-11", "end": "2026-06-30", "rate": 2.15,
                 "label": "BCE operazioni principali rifinanziamento — dal 11/06/2025"},
                # Il comunicato MEF del 16 luglio 2026 attesta il tasso di riferimento al
                # 2,40% per il secondo semestre 2026. La data della decisione BCE non e'
                # verificabile su una fonte ufficiale raggiungibile: il periodo parte dal
                # 1 luglio 2026, che e' la decorrenza attestata dal comunicato.
                {"start": "2026-07-01", "end": None, "rate": 2.40,
                 "label": "BCE operazioni principali rifinanziamento — riferimento attestato dal 01/07/2026",
                 "source_code": "mora_231_2026_h2"},
            ],
            "defaults": {
                "note": (
                    "Tasso BCE sulle operazioni di rifinanziamento principali. "
                    "Aggiornare dopo ogni decisione del Consiglio direttivo BCE "
                    "da https://www.bancaditalia.it/compiti/politica-monetaria/tassi-interesse/"
                ),
                "aggiornamento": "variabile (decisioni BCE)",
            },
            "published_at": "2025-06-11",
            "effective_from": "2024-06-12",
        },
        # ── ISTAT FOI ─────────────────────────────────────────────────────────
        "istat_foi": {
            "id": "istat_foi",
            "title": "ISTAT - Indice FOI (famiglie di operai e impiegati)",
            "category": "indici_rivalutazione",
            "description": (
                "Indice ISTAT dei prezzi al consumo per le famiglie di operai e impiegati (FOI), "
                "al netto dei tabacchi. Utilizzato per l'aggiornamento dei canoni di locazione "
                "ad uso abitativo (L. 431/1998 e L. 392/1978) e per adeguamenti contrattuali. "
                "Comunicato mensile ISTAT — aggiornato ogni mese intorno al 15."
            ),
            "strategy": "seed_mirror",
            "source_codes": ["istat_indici_prezzi", "legge_431_1998_locazioni"],
            "watch_source_ids": ["istat", "normattiva"],
            "rows": [
                # Serie ricavata dai comunicati mensili ISTAT pubblicati in Gazzetta
                # Ufficiale ai sensi dell'art. 81 L. 392/1978 e dell'art. 54 L. 449/1997:
                # ogni comunicato riporta la tabella dei tredici mesi precedenti.
                # Fra gli altri: G.U. n. 65 del 18/03/2016 (16A02165, che pubblica anche
                # il coefficiente di raccordo fra le basi 2010 e 2015), n. 103 del
                # 04/05/2023 (23A02556), n. 122 del 27/05/2024 (24A02620), n. 117 del
                # 22/05/2025 (25A03038) e n. 201 del 31/08/2026 (26A04494).
                # Basi: 2010=100 fino a dicembre 2015, 2015=100 fino a dicembre 2025,
                # 2025=100 da gennaio 2026. Ogni mese e' stato riscontrato con la
                # variazione tendenziale pubblicata nello stesso comunicato; dove due
                # pubblicazioni divergevano per un refuso della Gazzetta (l'ottobre 2011
                # come 107,6 invece di 103,6, il marzo 2012 come 105,7 invece di 105,2)
                # ha prevalso il valore che quadra con il tendenziale.
                {"year": 2011, "month": 1, "index": 101.2, "variation_yoy": 2.2, "base": 2010},
                {"year": 2011, "month": 2, "index": 101.5, "variation_yoy": 2.3, "base": 2010},
                {"year": 2011, "month": 3, "index": 101.9, "variation_yoy": 2.5, "base": 2010},
                {"year": 2011, "month": 4, "index": 102.4, "variation_yoy": 2.6, "base": 2010},
                {"year": 2011, "month": 5, "index": 102.5, "variation_yoy": 2.6, "base": 2010},
                {"year": 2011, "month": 6, "index": 102.6, "variation_yoy": 2.7, "base": 2010},
                {"year": 2011, "month": 7, "index": 102.9, "variation_yoy": 2.7, "base": 2010},
                {"year": 2011, "month": 8, "index": 103.2, "variation_yoy": 2.8, "base": 2010},
                {"year": 2011, "month": 9, "index": 103.2, "variation_yoy": 3.0, "base": 2010},
                {"year": 2011, "month": 10, "index": 103.6, "variation_yoy": 3.2, "base": 2010},
                {"year": 2011, "month": 11, "index": 103.7, "variation_yoy": 3.2, "base": 2010},
                {"year": 2011, "month": 12, "index": 104.0, "variation_yoy": 3.2, "base": 2010},
                {"year": 2012, "month": 1, "index": 104.4, "variation_yoy": 3.2, "base": 2010},
                {"year": 2012, "month": 2, "index": 104.8, "variation_yoy": 3.3, "base": 2010},
                {"year": 2012, "month": 3, "index": 105.2, "variation_yoy": 3.2, "base": 2010},
                {"year": 2012, "month": 4, "index": 105.7, "variation_yoy": 3.2, "base": 2010},
                {"year": 2012, "month": 5, "index": 105.6, "variation_yoy": 3.0, "base": 2010},
                {"year": 2012, "month": 6, "index": 105.8, "variation_yoy": 3.1, "base": 2010},
                {"year": 2012, "month": 7, "index": 105.9, "variation_yoy": 2.9, "base": 2010},
                {"year": 2012, "month": 8, "index": 106.4, "variation_yoy": 3.1, "base": 2010},
                {"year": 2012, "month": 9, "index": 106.4, "variation_yoy": 3.1, "base": 2010},
                {"year": 2012, "month": 10, "index": 106.4, "variation_yoy": 2.7, "base": 2010},
                {"year": 2012, "month": 11, "index": 106.2, "variation_yoy": 2.4, "base": 2010},
                {"year": 2012, "month": 12, "index": 106.5, "variation_yoy": 2.4, "base": 2010},
                {"year": 2013, "month": 1, "index": 106.7, "variation_yoy": 2.2, "base": 2010},
                {"year": 2013, "month": 2, "index": 106.7, "variation_yoy": 1.8, "base": 2010},
                {"year": 2013, "month": 3, "index": 106.9, "variation_yoy": 1.6, "base": 2010},
                {"year": 2013, "month": 4, "index": 106.9, "variation_yoy": 1.1, "base": 2010},
                {"year": 2013, "month": 5, "index": 106.9, "variation_yoy": 1.2, "base": 2010},
                {"year": 2013, "month": 6, "index": 107.1, "variation_yoy": 1.2, "base": 2010},
                {"year": 2013, "month": 7, "index": 107.2, "variation_yoy": 1.2, "base": 2010},
                {"year": 2013, "month": 8, "index": 107.6, "variation_yoy": 1.1, "base": 2010},
                {"year": 2013, "month": 9, "index": 107.2, "variation_yoy": 0.8, "base": 2010},
                {"year": 2013, "month": 10, "index": 107.1, "variation_yoy": 0.7, "base": 2010},
                {"year": 2013, "month": 11, "index": 106.8, "variation_yoy": 0.6, "base": 2010},
                {"year": 2013, "month": 12, "index": 107.1, "variation_yoy": 0.6, "base": 2010},
                {"year": 2014, "month": 1, "index": 107.3, "variation_yoy": 0.6, "base": 2010},
                {"year": 2014, "month": 2, "index": 107.2, "variation_yoy": 0.5, "base": 2010},
                {"year": 2014, "month": 3, "index": 107.2, "variation_yoy": 0.3, "base": 2010},
                {"year": 2014, "month": 4, "index": 107.4, "variation_yoy": 0.5, "base": 2010},
                {"year": 2014, "month": 5, "index": 107.3, "variation_yoy": 0.4, "base": 2010},
                {"year": 2014, "month": 6, "index": 107.4, "variation_yoy": 0.3, "base": 2010},
                {"year": 2014, "month": 7, "index": 107.3, "variation_yoy": 0.1, "base": 2010},
                {"year": 2014, "month": 8, "index": 107.5, "variation_yoy": -0.1, "base": 2010},
                {"year": 2014, "month": 9, "index": 107.1, "variation_yoy": -0.1, "base": 2010},
                {"year": 2014, "month": 10, "index": 107.2, "variation_yoy": 0.1, "base": 2010},
                {"year": 2014, "month": 11, "index": 107.0, "variation_yoy": 0.2, "base": 2010},
                {"year": 2014, "month": 12, "index": 107.0, "variation_yoy": -0.1, "base": 2010},
                {"year": 2015, "month": 1, "index": 106.5, "variation_yoy": -0.7, "base": 2010},
                {"year": 2015, "month": 2, "index": 106.8, "variation_yoy": -0.4, "base": 2010},
                {"year": 2015, "month": 3, "index": 107.0, "variation_yoy": -0.2, "base": 2010},
                {"year": 2015, "month": 4, "index": 107.1, "variation_yoy": -0.3, "base": 2010},
                {"year": 2015, "month": 5, "index": 107.2, "variation_yoy": -0.1, "base": 2010},
                {"year": 2015, "month": 6, "index": 107.3, "variation_yoy": -0.1, "base": 2010},
                {"year": 2015, "month": 7, "index": 107.2, "variation_yoy": -0.1, "base": 2010},
                {"year": 2015, "month": 8, "index": 107.4, "variation_yoy": -0.1, "base": 2010},
                {"year": 2015, "month": 9, "index": 107.0, "variation_yoy": -0.1, "base": 2010},
                {"year": 2015, "month": 10, "index": 107.2, "variation_yoy": 0.0, "base": 2010},
                {"year": 2015, "month": 11, "index": 107.0, "variation_yoy": 0.0, "base": 2010},
                {"year": 2015, "month": 12, "index": 107.0, "variation_yoy": 0.0, "base": 2010},
                {"year": 2016, "month": 1, "index": 99.7, "variation_yoy": 0.3, "base": 2015},
                {"year": 2016, "month": 2, "index": 99.5, "variation_yoy": -0.2, "base": 2015},
                {"year": 2016, "month": 3, "index": 99.6, "variation_yoy": None, "base": 2015},
                {"year": 2016, "month": 4, "index": 99.6, "variation_yoy": None, "base": 2015},
                {"year": 2016, "month": 5, "index": 99.7, "variation_yoy": None, "base": 2015},
                {"year": 2016, "month": 6, "index": 99.9, "variation_yoy": None, "base": 2015},
                {"year": 2016, "month": 7, "index": 100.0, "variation_yoy": None, "base": 2015},
                {"year": 2016, "month": 8, "index": 100.2, "variation_yoy": None, "base": 2015},
                {"year": 2016, "month": 9, "index": 100.0, "variation_yoy": 0.1, "base": 2015},
                {"year": 2016, "month": 10, "index": 100.0, "variation_yoy": None, "base": 2015},
                {"year": 2016, "month": 11, "index": 100.0, "variation_yoy": 0.1, "base": 2015},
                {"year": 2016, "month": 12, "index": 100.3, "variation_yoy": 0.4, "base": 2015},
                {"year": 2017, "month": 1, "index": 100.6, "variation_yoy": 0.9, "base": 2015},
                {"year": 2017, "month": 2, "index": 101.0, "variation_yoy": 1.5, "base": 2015},
                {"year": 2017, "month": 3, "index": 101.0, "variation_yoy": 1.4, "base": 2015},
                {"year": 2017, "month": 4, "index": 101.3, "variation_yoy": 1.7, "base": 2015},
                {"year": 2017, "month": 5, "index": 101.1, "variation_yoy": 1.4, "base": 2015},
                {"year": 2017, "month": 6, "index": 101.0, "variation_yoy": 1.1, "base": 2015},
                {"year": 2017, "month": 7, "index": 101.0, "variation_yoy": 1.0, "base": 2015},
                {"year": 2017, "month": 8, "index": 101.4, "variation_yoy": 1.2, "base": 2015},
                {"year": 2017, "month": 9, "index": 101.1, "variation_yoy": 1.1, "base": 2015},
                {"year": 2017, "month": 10, "index": 100.9, "variation_yoy": 0.9, "base": 2015},
                {"year": 2017, "month": 11, "index": 100.8, "variation_yoy": 0.8, "base": 2015},
                {"year": 2017, "month": 12, "index": 101.1, "variation_yoy": 0.8, "base": 2015},
                {"year": 2018, "month": 1, "index": 101.5, "variation_yoy": 0.9, "base": 2015},
                {"year": 2018, "month": 2, "index": 101.5, "variation_yoy": 0.5, "base": 2015},
                {"year": 2018, "month": 3, "index": 101.7, "variation_yoy": 0.7, "base": 2015},
                {"year": 2018, "month": 4, "index": 101.7, "variation_yoy": 0.4, "base": 2015},
                {"year": 2018, "month": 5, "index": 102.0, "variation_yoy": 0.9, "base": 2015},
                {"year": 2018, "month": 6, "index": 102.2, "variation_yoy": 1.2, "base": 2015},
                {"year": 2018, "month": 7, "index": 102.5, "variation_yoy": 1.5, "base": 2015},
                {"year": 2018, "month": 8, "index": 102.9, "variation_yoy": 1.5, "base": 2015},
                {"year": 2018, "month": 9, "index": 102.4, "variation_yoy": 1.3, "base": 2015},
                {"year": 2018, "month": 10, "index": 102.4, "variation_yoy": 1.5, "base": 2015},
                {"year": 2018, "month": 11, "index": 102.2, "variation_yoy": 1.4, "base": 2015},
                {"year": 2018, "month": 12, "index": 102.1, "variation_yoy": 1.0, "base": 2015},
                {"year": 2019, "month": 1, "index": 102.2, "variation_yoy": 0.7, "base": 2015},
                {"year": 2019, "month": 2, "index": 102.3, "variation_yoy": 0.8, "base": 2015},
                {"year": 2019, "month": 3, "index": 102.5, "variation_yoy": 0.8, "base": 2015},
                {"year": 2019, "month": 4, "index": 102.6, "variation_yoy": 0.9, "base": 2015},
                {"year": 2019, "month": 5, "index": 102.7, "variation_yoy": 0.7, "base": 2015},
                {"year": 2019, "month": 6, "index": 102.7, "variation_yoy": 0.5, "base": 2015},
                {"year": 2019, "month": 7, "index": 102.7, "variation_yoy": 0.2, "base": 2015},
                {"year": 2019, "month": 8, "index": 103.2, "variation_yoy": 0.3, "base": 2015},
                {"year": 2019, "month": 9, "index": 102.5, "variation_yoy": 0.1, "base": 2015},
                {"year": 2019, "month": 10, "index": 102.4, "variation_yoy": 0.0, "base": 2015},
                {"year": 2019, "month": 11, "index": 102.3, "variation_yoy": 0.1, "base": 2015},
                {"year": 2019, "month": 12, "index": 102.5, "variation_yoy": 0.4, "base": 2015},
                {"year": 2020, "month": 1, "index": 102.7, "variation_yoy": 0.5, "base": 2015},
                {"year": 2020, "month": 2, "index": 102.5, "variation_yoy": 0.2, "base": 2015},
                {"year": 2020, "month": 3, "index": 102.6, "variation_yoy": 0.1, "base": 2015},
                {"year": 2020, "month": 4, "index": 102.5, "variation_yoy": -0.1, "base": 2015},
                {"year": 2020, "month": 5, "index": 102.3, "variation_yoy": -0.4, "base": 2015},
                {"year": 2020, "month": 6, "index": 102.4, "variation_yoy": -0.3, "base": 2015},
                {"year": 2020, "month": 7, "index": 102.3, "variation_yoy": -0.4, "base": 2015},
                {"year": 2020, "month": 8, "index": 102.5, "variation_yoy": -0.7, "base": 2015},
                {"year": 2020, "month": 9, "index": 101.9, "variation_yoy": -0.6, "base": 2015},
                {"year": 2020, "month": 10, "index": 102.0, "variation_yoy": -0.4, "base": 2015},
                {"year": 2020, "month": 11, "index": 102.0, "variation_yoy": -0.3, "base": 2015},
                {"year": 2020, "month": 12, "index": 102.3, "variation_yoy": -0.2, "base": 2015},
                {"year": 2021, "month": 1, "index": 102.9, "variation_yoy": 0.2, "base": 2015},
                {"year": 2021, "month": 2, "index": 103.0, "variation_yoy": 0.5, "base": 2015},
                {"year": 2021, "month": 3, "index": 103.3, "variation_yoy": 0.7, "base": 2015},
                {"year": 2021, "month": 4, "index": 103.7, "variation_yoy": 1.2, "base": 2015},
                {"year": 2021, "month": 5, "index": 103.6, "variation_yoy": 1.3, "base": 2015},
                {"year": 2021, "month": 6, "index": 103.8, "variation_yoy": 1.4, "base": 2015},
                {"year": 2021, "month": 7, "index": 104.2, "variation_yoy": 1.9, "base": 2015},
                {"year": 2021, "month": 8, "index": 104.7, "variation_yoy": 2.1, "base": 2015},
                {"year": 2021, "month": 9, "index": 104.5, "variation_yoy": 2.6, "base": 2015},
                {"year": 2021, "month": 10, "index": 105.1, "variation_yoy": 3.0, "base": 2015},
                {"year": 2021, "month": 11, "index": 105.7, "variation_yoy": 3.6, "base": 2015},
                {"year": 2021, "month": 12, "index": 106.2, "variation_yoy": 3.8, "base": 2015},
                {"year": 2022, "month": 1, "index": 107.7, "variation_yoy": 4.7, "base": 2015},
                {"year": 2022, "month": 2, "index": 108.8, "variation_yoy": 5.6, "base": 2015},
                {"year": 2022, "month": 3, "index": 109.9, "variation_yoy": 6.4, "base": 2015},
                {"year": 2022, "month": 4, "index": 109.7, "variation_yoy": 5.8, "base": 2015},
                {"year": 2022, "month": 5, "index": 110.6, "variation_yoy": 6.8, "base": 2015},
                {"year": 2022, "month": 6, "index": 111.9, "variation_yoy": 7.8, "base": 2015},
                {"year": 2022, "month": 7, "index": 112.3, "variation_yoy": 7.8, "base": 2015},
                {"year": 2022, "month": 8, "index": 113.2, "variation_yoy": 8.1, "base": 2015},
                {"year": 2022, "month": 9, "index": 113.5, "variation_yoy": 8.6, "base": 2015},
                {"year": 2022, "month": 10, "index": 117.2, "variation_yoy": 11.5, "base": 2015},
                {"year": 2022, "month": 11, "index": 117.9, "variation_yoy": 11.5, "base": 2015},
                {"year": 2022, "month": 12, "index": 118.2, "variation_yoy": 11.3, "base": 2015},
                {"year": 2023, "month": 1, "index": 118.3, "variation_yoy": 9.8, "base": 2015},
                {"year": 2023, "month": 2, "index": 118.5, "variation_yoy": 8.9, "base": 2015},
                {"year": 2023, "month": 3, "index": 118.0, "variation_yoy": 7.4, "base": 2015},
                {"year": 2023, "month": 4, "index": 118.4, "variation_yoy": 7.9, "base": 2015},
                {"year": 2023, "month": 5, "index": 118.6, "variation_yoy": 7.2, "base": 2015},
                {"year": 2023, "month": 6, "index": 118.6, "variation_yoy": 6.0, "base": 2015},
                {"year": 2023, "month": 7, "index": 118.7, "variation_yoy": 5.7, "base": 2015},
                {"year": 2023, "month": 8, "index": 119.1, "variation_yoy": 5.2, "base": 2015},
                {"year": 2023, "month": 9, "index": 119.3, "variation_yoy": 5.1, "base": 2015},
                {"year": 2023, "month": 10, "index": 119.2, "variation_yoy": 1.7, "base": 2015},
                {"year": 2023, "month": 11, "index": 118.7, "variation_yoy": 0.7, "base": 2015},
                {"year": 2023, "month": 12, "index": 118.9, "variation_yoy": 0.6, "base": 2015},
                {"year": 2024, "month": 1, "index": 119.3, "variation_yoy": 0.8, "base": 2015},
                {"year": 2024, "month": 2, "index": 119.3, "variation_yoy": 0.7, "base": 2015},
                {"year": 2024, "month": 3, "index": 119.4, "variation_yoy": 1.2, "base": 2015},
                {"year": 2024, "month": 4, "index": 119.3, "variation_yoy": 0.8, "base": 2015},
                {"year": 2024, "month": 5, "index": 119.5, "variation_yoy": 0.8, "base": 2015},
                {"year": 2024, "month": 6, "index": 119.5, "variation_yoy": 0.8, "base": 2015},
                {"year": 2024, "month": 7, "index": 120.0, "variation_yoy": 1.1, "base": 2015},
                {"year": 2024, "month": 8, "index": 120.1, "variation_yoy": 0.8, "base": 2015},
                {"year": 2024, "month": 9, "index": 120.0, "variation_yoy": 0.6, "base": 2015},
                {"year": 2024, "month": 10, "index": 120.1, "variation_yoy": 0.8, "base": 2015},
                {"year": 2024, "month": 11, "index": 120.1, "variation_yoy": 1.2, "base": 2015},
                {"year": 2024, "month": 12, "index": 120.2, "variation_yoy": 1.1, "base": 2015},
                {"year": 2025, "month": 1, "index": 120.9, "variation_yoy": 1.3, "base": 2015},
                {"year": 2025, "month": 2, "index": 121.1, "variation_yoy": 1.5, "base": 2015},
                {"year": 2025, "month": 3, "index": 121.4, "variation_yoy": 1.7, "base": 2015},
                {"year": 2025, "month": 4, "index": 121.3, "variation_yoy": 1.7, "base": 2015},
                {"year": 2025, "month": 5, "index": 121.2, "variation_yoy": 1.4, "base": 2015},
                {"year": 2025, "month": 6, "index": 121.3, "variation_yoy": 1.5, "base": 2015},
                {"year": 2025, "month": 7, "index": 121.8, "variation_yoy": 1.5, "base": 2015},
                {"year": 2025, "month": 8, "index": 121.8, "variation_yoy": 1.4, "base": 2015},
                {"year": 2025, "month": 9, "index": 121.7, "variation_yoy": 1.4, "base": 2015},
                {"year": 2025, "month": 10, "index": 121.4, "variation_yoy": 1.1, "base": 2015},
                {"year": 2025, "month": 11, "index": 121.3, "variation_yoy": 1.0, "base": 2015},
                {"year": 2025, "month": 12, "index": 121.5, "variation_yoy": 1.1, "base": 2015},
                {"year": 2026, "month": 1, "index": 100.4, "variation_yoy": 0.8, "base": 2025},
                {"year": 2026, "month": 2, "index": 100.9, "variation_yoy": 1.1, "base": 2025},
                {"year": 2026, "month": 3, "index": 101.5, "variation_yoy": 1.5, "base": 2025},
                {"year": 2026, "month": 4, "index": 102.5, "variation_yoy": 2.6, "base": 2025},
                {"year": 2026, "month": 5, "index": 102.8, "variation_yoy": 3.0, "base": 2025},
                {"year": 2026, "month": 6, "index": 102.8, "variation_yoy": 2.9, "base": 2025},
                # Luglio-ottobre 2026: servizio dati ufficiale ISTAT (esploradati.istat.it, SDMX,
                # flusso 169_748_DF_DCSP_FOI1B2025_1, indice senza tabacchi), letto il 19/11/2026.
                # Riscontro: ottobre 2026 105,4 x 1,214 = 127,96 = ottobre 2025 (121,4) x 1,054.
                {"year": 2026, "month": 7, "index": 103.1, "variation_yoy": 2.8, "base": 2025},
                {"year": 2026, "month": 8, "index": 103.7, "variation_yoy": 3.4, "base": 2025},
                {"year": 2026, "month": 9, "index": 104.3, "variation_yoy": 4.0, "base": 2025},
                {"year": 2026, "month": 10, "index": 105.4, "variation_yoy": 5.4, "base": 2025},
            ],
            "defaults": {
                "base_year": 2015,
                "base_year_corrente": 2025,
                "coefficiente_raccordo_2015_2025": 1.214,
                # Coefficienti pubblicati dall'ISTAT a ogni cambio di base: convertono
                # un indice della base nuova in uno della base vecchia (il 2015 vale
                # 107,1 in base 2010 e 100 in base 2015).
                "coefficienti_raccordo": {"2010_2015": 1.071, "2015_2025": 1.214},
                "fonti_raccordo": {
                    "2010_2015": "G.U. Serie Generale n. 65 del 18/03/2016, comunicato ISTAT 16A02165",
                    "2015_2025": "G.U. Serie Generale n. 201 del 31/08/2026, comunicato ISTAT 26A04494",
                },
                "medie_annue": {2020: 102.3, 2021: 104.2, 2022: 112.6, 2023: 118.7, 2024: 119.7, 2025: 121.4},
                # Verificate il 31/10/2026 sugli indici mensili ufficiali (servizio SDMX ISTAT, flusso
                # IT1,169_745_DF_DCSP_FOI1B2015_1, FOI senza tabacchi 00ST, base 2015): la media dei
                # dodici mesi arrotondata a un decimale coincide per ogni anno.
                "fonte_medie_annue": "https://esploradati.istat.it/SDMXWS/rest/data/IT1,169_745_DF_DCSP_FOI1B2015_1,1.0/?startPeriod=2020&format=csv",
                "note": (
                    "Indice al netto dei tabacchi, come pubblicato dai comunicati ISTAT in "
                    "Gazzetta Ufficiale ai sensi dell'art. 81 L. 392/1978 e dell'art. 54 "
                    "L. 449/1997. La serie copre da gennaio 2011 e attraversa due cambi di "
                    "base: da gennaio 2016 da 2010=100 a 2015=100 (coefficiente di raccordo "
                    "1,071) e da gennaio 2026 da 2015=100 a 2025=100 (coefficiente 1,214). "
                    "Gli indici sono riportati alla base 2015=100 prima di ogni confronto."
                ),
                "aggiornamento": "mensile",
            },
            "published_at": "2026-08-31",
            "effective_from": "2011-01-01",
        },
        # ── ISTAT NIC ─────────────────────────────────────────────────────────
        "istat_nic": {
            "id": "istat_nic",
            "title": "ISTAT - Indice NIC (prezzi al consumo per l'intera collettivita nazionale)",
            "category": "indici_rivalutazione",
            "description": (
                "Serie non disponibile. Per la rivalutazione monetaria di rilievo giuridico la "
                "legge indica il FOI al netto dei tabacchi: art. 81 L. 392/1978 e art. 54 "
                "L. 449/1997 per le locazioni, art. 150 disp. att. c.p.c. e art. 429, comma 3, "
                "c.p.c. per i crediti di lavoro. Il NIC non e' pubblicato in Gazzetta Ufficiale "
                "e la serie non e' quindi verificabile su una fonte ufficiale accessibile: la "
                "tabella resta vuota invece di esporre valori non riscontrabili."
            ),
            "strategy": "seed_mirror",
            "source_codes": ["istat_indici_prezzi"],
            "watch_source_ids": ["istat"],
            "rows": [],
            "defaults": {
                "note": (
                    "Tabella intenzionalmente vuota: usare il FOI, che e' l'indice prescritto "
                    "per la rivalutazione monetaria nei casi di rilievo giuridico."
                ),
                "aggiornamento": "non disponibile",
            },
            "published_at": "2026-09-13",
            "effective_from": "2026-09-13",
        },
        # ── Contributi Cassa Forense ───────────────────────────────────────────
        "contributi_cassa_forense": {
            "id": "contributi_cassa_forense",
            "title": "Contributi Cassa Forense",
            "category": "previdenza",
            "description": (
                "Minimi, soglie di copertura, aliquote e tetti reddituali Cassa Forense per anno di competenza "
                "(Regolamento unico della previdenza forense in vigore dal 2025). Comprende contributo "
                "soggettivo, contributo integrativo (4% del volume d'affari IVA, ripetibile verso il cliente) "
                "e contributo di maternità. Fonte: tabella ufficiale contributi minimi Cassa Forense, "
                "consultata il 31/10/2026."
            ),
            "strategy": "seed_mirror",
            "source_codes": [
                "cassa_forense_contributi_2026",
                "cassa_forense_regolamento_unico",
                "cassa_forense_note_mod5_2026",
                "cassa_forense_portale",
                "cassa_forense_art11",
            ],
            "watch_source_ids": ["cassa_forense", "gazzetta_ufficiale"],
            # Valori verificati il 31/10/2026 su
            # https://www.cassaforense.it/media/pkxmzmvw/tabella-contributi-minimi.pdf (righe 2025 e 2026)
            # e sugli artt. 30, 31, 37 del Regolamento unico
            # (https://www.cassaforense.it/media/pedlynkt/regolamento-unico-previdenza-forense.pdf).
            # Correzione del 31/10/2026: il seed precedente indicava per il 2025 aliquota 15%, minimo
            # soggettivo 2.625, minimo integrativo 700 e maternità 183, valori senza riscontro nelle fonti.
            "rows": [
                {
                    "year": 2025,
                    "tipo": "soggettivo",
                    "aliquota": 16.0,
                    "minimo_eur": 2750.0,
                    "minimo_ridotto_eur": 1375.0,
                    "copertura_eur": 17188.0,
                    "tetto_eur": 130000.0,
                    "aliquota_oltre_tetto": 3.0,
                    "aliquota_pensionati": 12.0,
                    "base": "reddito_netto_professionale",
                    "label": "Contributo soggettivo 2025",
                    "note": "Art. 30, c. 1, e art. 37 Regolamento unico; tabella ufficiale: minimo 2.750 (ridotto 1.375) fino a 17.188 euro di reddito, 16% oltre fino al tetto di 130.000, 3% oltre il tetto.",
                },
                {
                    "year": 2025,
                    "tipo": "integrativo",
                    "aliquota": 4.0,
                    "minimo_eur": 350.0,
                    "minimo_ridotto_eur": 175.0,
                    "base": "volume_affari_iva",
                    "label": "Contributo integrativo 2025",
                    "note": "Art. 31, c. 7, e art. 37 Regolamento unico: 4% del volume d'affari IVA, minimo 350 (ridotto 175).",
                },
                {
                    "year": 2025,
                    "tipo": "maternita_assistenza",
                    "aliquota": 0.0,
                    "minimo_eur": 57.65,
                    "base": "importo_fisso",
                    "label": "Contributo di maternità 2025",
                    "note": "Art. 32 Regolamento unico; importo 2025 di 57,65 euro dalla tabella ufficiale Cassa Forense.",
                },
                {
                    "year": 2026,
                    "tipo": "soggettivo",
                    "aliquota": 17.0,
                    "minimo_eur": 2790.0,
                    "minimo_ridotto_eur": 1395.0,
                    "copertura_eur": 16412.0,
                    "tetto_eur": 131800.0,
                    "aliquota_oltre_tetto": 3.0,
                    "aliquota_pensionati": 12.0,
                    "base": "reddito_netto_professionale",
                    "label": "Contributo soggettivo 2026",
                    "note": "Art. 30, c. 2, lett. a), Regolamento unico (17% per il 2026); tabella ufficiale: minimo 2.790 (ridotto 1.395) fino a 16.412 euro di reddito, tetto 131.800, 3% oltre il tetto.",
                },
                {
                    "year": 2026,
                    "tipo": "integrativo",
                    "aliquota": 4.0,
                    "minimo_eur": 355.0,
                    "minimo_ridotto_eur": 177.5,
                    "base": "volume_affari_iva",
                    "label": "Contributo integrativo 2026",
                    "note": "Art. 31, c. 7, e art. 37 Regolamento unico: 4% del volume d'affari IVA; tabella ufficiale: minimo 355 (ridotto 177,50).",
                },
                {
                    "year": 2026,
                    "tipo": "maternita_assistenza",
                    "aliquota": 0.0,
                    "minimo_eur": 0.0,
                    "status": "da_definire",
                    "base": "importo_fisso",
                    "label": "Contributo di maternità 2026",
                    "note": "Indicato «DA DEFINIRE» nella tabella ufficiale Cassa Forense consultata il 31/10/2026: non applicato.",
                },
            ],
            "defaults": {
                "note": (
                    "Aggiornare ogni anno dalla tabella ufficiale "
                    "https://www.cassaforense.it/media/pkxmzmvw/tabella-contributi-minimi.pdf "
                    "(minimi e tetto rivalutati ex art. 34 Regolamento unico)."
                ),
                "aggiornamento": "annuale",
                "verificato_il": "2026-10-31",
            },
            "published_at": "2026-10-31",
            "effective_from": "2025-01-01",
        },
        # ── Soglie appalti pubblici (ANAC) ────────────────────────────────────
        "soglie_appalti_anac": {
            "id": "soglie_appalti_anac",
            "title": "Soglie di rilevanza europea - appalti pubblici",
            "category": "appalti_pubblici",
            "description": (
                "Soglie di rilevanza europea per contratti pubblici di lavori, servizi e forniture "
                "ai sensi del D.Lgs. 36/2023 (Codice dei Contratti Pubblici). "
                "Aggiornate ogni due anni dalla Commissione europea con regolamento delegato UE. "
                "Rilevanti per studi che assistono imprese in gare pubbliche, concessioni e appalti."
            ),
            "strategy": "seed_mirror",
            "source_codes": ["anac_portale", "anac_soglie_2024", "anac_soglie_2026", "dlgs_36_2023_contratti"],
            "watch_source_ids": ["anac", "eur_lex", "gazzetta_ufficiale"],
            "rows": [
                # Soglie 2024-2025 (Reg. UE 2023/2469) — scadute il 31/12/2025
                {"category": "lavori", "threshold_eur": 5538000.0,
                 "start": "2024-01-01", "end": "2025-12-31",
                 "label": "Lavori - soglia rilevanza europea 2024-2025",
                 "note": "Art. 14 co. 1 lett. a D.Lgs. 36/2023 — Reg. UE 2023/2469"},
                {"category": "forniture_servizi_pa_centrale", "threshold_eur": 143000.0,
                 "start": "2024-01-01", "end": "2025-12-31",
                 "label": "Forniture e servizi - PA centrale 2024-2025",
                 "note": "Art. 14 co. 1 lett. b D.Lgs. 36/2023 — Reg. UE 2023/2469"},
                {"category": "forniture_servizi_altre_sa", "threshold_eur": 221000.0,
                 "start": "2024-01-01", "end": "2025-12-31",
                 "label": "Forniture e servizi - altre stazioni appaltanti 2024-2025",
                 "note": "Art. 14 co. 1 lett. c D.Lgs. 36/2023 — Reg. UE 2023/2469"},
                {"category": "forniture_servizi_enti_aggiudicatori", "threshold_eur": 443000.0,
                 "start": "2024-01-01", "end": "2025-12-31",
                 "label": "Forniture e servizi - enti aggiudicatori 2024-2025",
                 "note": "Art. 114 co. 1 D.Lgs. 36/2023 — Reg. UE 2023/2469"},
                {"category": "concessioni", "threshold_eur": 5538000.0,
                 "start": "2024-01-01", "end": "2025-12-31",
                 "label": "Concessioni di lavori e servizi 2024-2025",
                 "note": "Art. 177 co. 1 D.Lgs. 36/2023 — Reg. UE 2023/2469"},
                # Soglie 2026-2027 (Reg. UE 2025/2150, 2025/2151, 2025/2152) — in vigore dal 01/01/2026
                {"category": "lavori", "threshold_eur": 5404000.0,
                 "start": "2026-01-01", "end": None,
                 "label": "Lavori - soglia rilevanza europea 2026-2027",
                 "note": "Art. 14 co. 1 lett. a D.Lgs. 36/2023 — Reg. UE 2025/2150"},
                {"category": "forniture_servizi_pa_centrale", "threshold_eur": 140000.0,
                 "start": "2026-01-01", "end": None,
                 "label": "Forniture e servizi - PA centrale 2026-2027",
                 "note": "Art. 14 co. 1 lett. b D.Lgs. 36/2023 — Reg. UE 2025/2151"},
                {"category": "forniture_servizi_altre_sa", "threshold_eur": 216000.0,
                 "start": "2026-01-01", "end": None,
                 "label": "Forniture e servizi - altre stazioni appaltanti 2026-2027",
                 "note": "Art. 14 co. 1 lett. c D.Lgs. 36/2023 — Reg. UE 2025/2151"},
                {"category": "forniture_servizi_enti_aggiudicatori", "threshold_eur": 432000.0,
                 "start": "2026-01-01", "end": None,
                 "label": "Forniture e servizi - enti aggiudicatori 2026-2027",
                 "note": "Art. 114 co. 1 D.Lgs. 36/2023 — Reg. UE 2025/2152"},
                {"category": "concessioni", "threshold_eur": 5404000.0,
                 "start": "2026-01-01", "end": None,
                 "label": "Concessioni di lavori e servizi 2026-2027",
                 "note": "Art. 177 co. 1 D.Lgs. 36/2023 — Reg. UE 2025/2150"},
                # Servizi sociali (soglia nazionale, invariata)
                {"category": "servizi_sociali", "threshold_eur": 750000.0,
                 "start": "2024-01-01", "end": None,
                 "label": "Servizi sociali e specifici",
                 "note": "Art. 14 co. 6 D.Lgs. 36/2023 — soglia nazionale invariata"},
                # Sotto-soglia ANAC (affidamenti diretti / procedure negoziate — soglie nazionali, invariate)
                {"category": "affidamento_diretto_lavori", "threshold_eur": 150000.0,
                 "start": "2024-01-01", "end": None,
                 "label": "Affidamento diretto - lavori",
                 "note": "Art. 50 co. 1 lett. a D.Lgs. 36/2023"},
                {"category": "affidamento_diretto_forniture_servizi", "threshold_eur": 140000.0,
                 "start": "2024-01-01", "end": None,
                 "label": "Affidamento diretto - forniture e servizi",
                 "note": "Art. 50 co. 1 lett. b D.Lgs. 36/2023"},
            ],
            "defaults": {
                "note": (
                    "Soglie vigenti dal 1 gennaio 2026 (Reg. UE 2025/2150-2152). "
                    "Aggiornare ogni 2 anni con il regolamento delegato UE e comunicato ANAC da "
                    "https://www.anticorruzione.it/"
                ),
                "aggiornamento": "biennale",
            },
            "published_at": "2026-01-01",
            "effective_from": "2026-01-01",
        },
        "patrocinio_limiti_reddito": {
            "id": "patrocinio_limiti_reddito",
            "title": "Patrocinio a spese dello Stato - limiti di reddito",
            "category": "patrocinio",
            "description": (
                "Importo dell'art. 76, comma 1, D.P.R. 115/2002 come aggiornato dai decreti "
                "interdirigenziali biennali previsti dall'art. 77 dello stesso testo unico."
            ),
            "strategy": "seed_mirror",
            "source_codes": ["dpr_115_2002_patrocinio", "dpr_115_2002_art_92", "dm_patrocinio_2025"],
            "watch_source_ids": ["normattiva", "gazzetta_ufficiale"],
            # Una riga per decreto di adeguamento: il calcolatore sceglie quella
            # vigente alla data di riferimento e si ferma se la data precede la
            # copertura, invece di applicare una soglia non piu' (o non ancora) vigente.
            "rows": [
                {
                    "effective_from": "2023-06-06",
                    "amount": 12838.01,
                    "decreto": "D.M. 10 maggio 2023",
                    "gazzetta": "GU Serie Generale n. 130 del 6 giugno 2023",
                    "note": (
                        "Variazione ISTAT del biennio 1 luglio 2020 - 30 giugno 2022, "
                        "richiamata nelle premesse del D.M. 22 aprile 2025."
                    ),
                },
                {
                    "effective_from": "2025-07-11",
                    "amount": 13659.64,
                    "decreto": "D.M. 22 aprile 2025",
                    "gazzetta": "GU Serie Generale n. 159 dell'11 luglio 2025",
                    "note": "Variazione ISTAT del biennio 1 luglio 2022 - 30 giugno 2024, pari al 6,4%.",
                },
            ],
            "defaults": {
                # Art. 92 D.P.R. 115/2002: importo fissato dal testo unico, non toccato
                # dai decreti di adeguamento biennale dell'art. 77.
                "incremento_familiare_penale": 1032.91,
                "aggiornamento": "biennale",
                "note": (
                    "Adeguamento biennale ex art. 77 D.P.R. 115/2002 con decreto del Ministero "
                    "della giustizia di concerto con il MEF, pubblicato in Gazzetta Ufficiale."
                ),
            },
            "published_at": "2025-07-11",
            "effective_from": "2023-06-06",
        },
    }
    reference_definition = canonical_reference_catalog_definition()
    definitions[reference_definition["id"]] = reference_definition
    return definitions


class GestioneTabelleNormative:
    def __init__(self, db_path: str = "./intelligence/tabelle_normative.json"):
        self.db_path = db_path
        self._data: Dict[str, Any] = {"tables": {}, "sync_runs": [], "source_checks": {}}
        self._load()
        self._ensure_seeded()

    def _load(self) -> None:
        from pct import cache as _cache
        try:
            raw = _cache.load(self.db_path, default={})
            self._data["tables"] = dict(raw.get("tables") or {})
            self._data["sync_runs"] = list(raw.get("sync_runs") or [])
            self._data["source_checks"] = dict(raw.get("source_checks") or {})
        except Exception:
            self._data = {"tables": {}, "sync_runs": [], "source_checks": {}}

    def _save(self) -> None:
        from pct import cache as _cache
        # indent=None: file fino a 6 MB, non serve leggibilità umana
        _cache.save(self.db_path, self._data, indent=None)

    def _ensure_seeded(self) -> None:
        seed_time = datetime.now()
        existing_tables = self._data.setdefault("tables", {})
        created_tables: List[str] = []
        for table_id, definition in canonical_table_definitions().items():
            if table_id not in existing_tables:
                existing_tables[table_id] = self._build_table_payload(definition, seed_time, created=True)
                created_tables.append(table_id)
            elif self._seed_da_riallineare(existing_tables[table_id], definition):
                self._riallinea_al_seed(existing_tables[table_id], definition, seed_time)
                created_tables.append(table_id)
        if created_tables:
            self._append_sync_run(
                {
                    "id": uuid.uuid4().hex,
                    "created_at": _now_iso(seed_time),
                    "status": "bootstrap" if len(created_tables) == len(existing_tables) else "bootstrap_incrementale",
                    "processed_tables": len(canonical_table_definitions()),
                    "created": len(created_tables),
                    "updated": 0,
                    "review_required": 0,
                    "tables": created_tables,
                }
            )
            self._save()

    def _seed_da_riallineare(self, table: Mapping[str, Any], definition: Mapping[str, Any]) -> bool:
        """La tabella salvata su disco e' rimasta indietro rispetto al seed?

        Le tabelle ``seed_mirror`` rispecchiano dati ufficiali versionati nel
        codice: se il seed viene corretto — un indice ISTAT sbagliato, un
        importo di legge aggiornato — l'installazione che ha gia' il file su
        disco deve riceverne la correzione, altrimenti continuerebbe a
        calcolare sui vecchi valori. Le tabelle aggiornate da una sincronia
        esterna restano invece intoccate.
        """
        if str(definition.get("strategy") or "seed_mirror") != "seed_mirror":
            return False
        versioni = list(table.get("versions") or [])
        if any(str(v.get("origin") or "") not in ("seed", "bootstrap", "sync_seed") for v in versioni):
            return False
        attesa = _json_hash(list(definition.get("rows") or []))
        corrente = str((self._active_version(table) or {}).get("data_hash") or "")
        return bool(attesa) and attesa != corrente

    def _riallinea_al_seed(
        self, table: Dict[str, Any], definition: Mapping[str, Any], now: datetime
    ) -> None:
        """Pubblica una nuova versione della tabella con i dati del seed corretto."""
        versione = self._build_version_payload(definition, now, origin="sync_seed")
        versione["label"] = f"Allineamento al seed {SEED_REVISION}"
        for precedente in table.get("versions") or []:
            precedente["status"] = "superseded"
        table.setdefault("versions", []).append(versione)
        table["rows"] = list(versione.get("rows") or [])
        table["defaults"] = dict(definition.get("defaults") or {})
        table["description"] = definition.get("description", table.get("description", ""))
        table["source_codes"] = list(definition.get("source_codes") or [])
        table["sync_status"] = "sincronizzata"
        table["last_synced_at"] = _now_iso(now)

    def _append_sync_run(self, payload: Dict[str, Any]) -> None:
        self._data.setdefault("sync_runs", []).append(payload)
        if len(self._data["sync_runs"]) > MAX_SYNC_RUNS:
            self._data["sync_runs"] = self._data["sync_runs"][-MAX_SYNC_RUNS:]

    def _build_version_payload(
        self,
        definition: Mapping[str, Any],
        now: datetime,
        *,
        origin: str = "seed",
    ) -> Dict[str, Any]:
        rows = list(definition.get("rows") or [])
        data_hash = _json_hash(rows)
        return {
            "id": f"{definition['id']}:{SEED_REVISION}:{data_hash[:12]}",
            "label": f"Seed ufficiale {SEED_REVISION}",
            "created_at": _now_iso(now),
            "effective_from": definition.get("effective_from", ""),
            "effective_to": "",
            "published_at": definition.get("published_at", ""),
            "acquired_at": _now_iso(now),
            "status": "active",
            "origin": origin,
            "data_hash": data_hash,
            "rows": rows,
            "notes": list(definition.get("notes") or []),
        }

    def _build_dynamic_version_payload(
        self,
        *,
        table_id: str,
        rows: Iterable[Mapping[str, Any]],
        now: datetime,
        label: str = "",
        effective_from: str = "",
        published_at: str = "",
        notes: Optional[Iterable[str]] = None,
        origin: str = "sync",
    ) -> Dict[str, Any]:
        normalized_rows = [dict(row) for row in rows or []]
        data_hash = _json_hash(normalized_rows)
        return {
            "id": f"{table_id}:{(effective_from or now.date().isoformat())}:{data_hash[:12]}",
            "label": label or f"Aggiornamento {now.date().isoformat()}",
            "created_at": _now_iso(now),
            "effective_from": effective_from or now.date().isoformat(),
            "effective_to": "",
            "published_at": published_at,
            "acquired_at": _now_iso(now),
            "status": "active",
            "origin": origin,
            "data_hash": data_hash,
            "rows": normalized_rows,
            "notes": list(notes or []),
        }

    def _build_table_payload(
        self,
        definition: Mapping[str, Any],
        now: datetime,
        *,
        created: bool = False,
    ) -> Dict[str, Any]:
        version = self._build_version_payload(definition, now, origin="bootstrap" if created else "sync")
        return {
            "id": definition["id"],
            "title": definition["title"],
            "category": definition.get("category", ""),
            "description": definition.get("description", ""),
            "strategy": definition.get("strategy", "seed_mirror"),
            "defaults": dict(definition.get("defaults") or {}),
            "source_codes": list(definition.get("source_codes") or []),
            "watch_source_ids": list(definition.get("watch_source_ids") or []),
            "sync_status": "sincronizzata",
            "last_synced_at": _now_iso(now),
            "last_source_change_at": "",
            "last_warning": "",
            "rows": list(version.get("rows") or []),
            "versions": [version],
        }

    def _active_version(self, table: Mapping[str, Any], on_date: Optional[date] = None) -> Optional[Dict[str, Any]]:
        versions = list(table.get("versions") or [])
        versions.sort(key=lambda item: (item.get("effective_from", ""), item.get("created_at", "")), reverse=True)
        if on_date:
            for version in versions:
                start = _parse_date(version.get("effective_from"))
                end = _parse_date(version.get("effective_to"))
                if start and on_date < start:
                    continue
                if end and on_date > end:
                    continue
                return version
        return next((version for version in versions if version.get("status") == "active"), versions[0] if versions else None)

    def catalogo_fonti(self) -> List[Dict[str, str]]:
        return [source.to_dict() for source in FONTI_OPERATIVE.values()]

    def source_checks(self) -> Dict[str, Dict[str, Any]]:
        return dict(self._data.get("source_checks") or {})

    def relevant_source_codes(self, source_ids: Optional[Iterable[str]] = None) -> List[str]:
        watched_ids = set(source_ids or [])
        rows: List[str] = []
        for definition in canonical_table_definitions().values():
            watch_source_ids = set(definition.get("watch_source_ids") or [])
            if watched_ids and not (watch_source_ids & watched_ids):
                continue
            for code in definition.get("source_codes") or []:
                if code not in rows:
                    rows.append(code)
        return rows

    def get_table(self, table_id: str, on_date: Optional[date] = None) -> Dict[str, Any]:
        table = self._data.get("tables", {}).get(table_id)
        if not table:
            raise KeyError(f"Tabella normativa non trovata: {table_id}")
        active = self._active_version(table, on_date=on_date)
        merged_defaults = copy.deepcopy(_valori_predefiniti_canonici().get(table_id) or {})
        merged_defaults.update(table.get("defaults") or {})
        return {
            "id": table["id"],
            "title": table.get("title", table_id),
            "category": table.get("category", ""),
            "description": table.get("description", ""),
            "strategy": table.get("strategy", ""),
            "defaults": merged_defaults,
            "sync_status": table.get("sync_status", "sconosciuta"),
            "last_synced_at": table.get("last_synced_at", ""),
            "last_source_change_at": table.get("last_source_change_at", ""),
            "last_warning": table.get("last_warning", ""),
            "sources": _unique_sources(table.get("source_codes") or []),
            "watch_source_ids": list(table.get("watch_source_ids") or []),
            "active_version": dict(active or {}),
            "versions_count": len(table.get("versions") or []),
        }

    def rows(self, table_id: str, on_date: Optional[date] = None) -> List[Dict[str, Any]]:
        table = self.get_table(table_id, on_date=on_date)
        return list((table.get("active_version") or {}).get("rows") or [])

    def update_table_rows(
        self,
        table_id: str,
        rows: Iterable[Mapping[str, Any]],
        *,
        now: Optional[datetime] = None,
        published_at: str = "",
        effective_from: str = "",
        label: str = "",
        notes: Optional[Iterable[str]] = None,
        defaults: Optional[Mapping[str, Any]] = None,
        sync_status: str = "sincronizzata",
        warning: str = "",
        origin: str = "sync",
        source_changed: bool = False,
    ) -> Dict[str, Any]:
        current_time = now or datetime.now()
        definitions = canonical_table_definitions()
        definition = definitions.get(table_id)
        table = self._data.setdefault("tables", {}).get(table_id)
        if table is None:
            if definition is None:
                raise KeyError(f"Tabella normativa non trovata: {table_id}")
            table = self._build_table_payload(definition, current_time, created=True)
            self._data["tables"][table_id] = table

        normalized_rows = [dict(row) for row in rows or []]
        new_version = self._build_dynamic_version_payload(
            table_id=table_id,
            rows=normalized_rows,
            now=current_time,
            label=label,
            effective_from=effective_from,
            published_at=published_at,
            notes=notes,
            origin=origin,
        )
        active = self._active_version(table)
        changed = not active or active.get("data_hash") != new_version.get("data_hash")
        if changed:
            for version in table.get("versions") or []:
                if version.get("status") == "active":
                    version["status"] = "superseded"
                    version["effective_to"] = effective_from or current_time.date().isoformat()
            table.setdefault("versions", []).append(new_version)

        if defaults is not None:
            table["defaults"] = dict(defaults)
        elif table.get("defaults") is None:
            table["defaults"] = {}
        table["rows"] = normalized_rows
        table["sync_status"] = sync_status
        table["last_warning"] = warning
        table["last_synced_at"] = _now_iso(current_time)
        if source_changed:
            table["last_source_change_at"] = _now_iso(current_time)
        self._save()
        return {
            "table_id": table_id,
            "updated": changed,
            "rows": len(normalized_rows),
            "sync_status": sync_status,
            "warning": warning,
        }

    def set_table_sync_status(
        self,
        table_id: str,
        *,
        sync_status: str,
        warning: str = "",
        now: Optional[datetime] = None,
        source_changed: bool = False,
    ) -> Dict[str, Any]:
        current_time = now or datetime.now()
        table = self._data.setdefault("tables", {}).get(table_id)
        if table is None:
            definition = canonical_table_definitions().get(table_id)
            if definition is None:
                raise KeyError(f"Tabella normativa non trovata: {table_id}")
            table = self._build_table_payload(definition, current_time, created=True)
            self._data["tables"][table_id] = table
        table["sync_status"] = sync_status
        table["last_warning"] = warning
        table["last_synced_at"] = _now_iso(current_time)
        if source_changed:
            table["last_source_change_at"] = _now_iso(current_time)
        self._save()
        return {
            "table_id": table_id,
            "sync_status": sync_status,
            "warning": warning,
        }

    def catalogo_riferimenti_normativi(self) -> List[Dict[str, Any]]:
        try:
            rows = list(self.rows("riferimenti_normativi_catalogo"))
        except KeyError:
            return []
        rows.sort(key=lambda item: (item.get("title", ""), item.get("article", "")))
        return rows

    def catalogo_tabelle(self) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        for table_id in sorted(self._data.get("tables", {})):
            table = self.get_table(table_id)
            active = table.get("active_version") or {}
            rows.append(
                {
                    "id": table["id"],
                    "title": table["title"],
                    "category": table["category"],
                    "description": table["description"],
                    "sync_status": table["sync_status"],
                    "last_synced_at": table["last_synced_at"],
                    "last_source_change_at": table["last_source_change_at"],
                    "last_warning": table["last_warning"],
                    "versions_count": table["versions_count"],
                    "data_hash": active.get("data_hash", ""),
                    "sources": table["sources"],
                    "watch_source_ids": table["watch_source_ids"],
                }
            )
        return rows

    def snapshot(self) -> Dict[str, Any]:
        catalogo = self.catalogo_tabelle()
        riferimenti = self.catalogo_riferimenti_normativi()
        return {
            "totali": len(catalogo),
            "sincronizzate": sum(1 for row in catalogo if row["sync_status"] == "sincronizzata"),
            "verifica_richiesta": sum(1 for row in catalogo if row["sync_status"] == "verifica_richiesta"),
            "fonte_non_raggiungibile": sum(1 for row in catalogo if row["sync_status"] == "fonte_non_raggiungibile"),
            "riferimenti_normativi_totali": len(riferimenti),
            "riferimenti_normativi": riferimenti[:20],
            "tabelle": catalogo,
            "recent_sync_runs": list(reversed(self._data.get("sync_runs", [])[-8:])),
        }

    def tariffario_scaglioni(self) -> List[Dict[str, Any]]:
        return self.rows("tariffario_forense_scaglioni")

    def tariffario_profili(self) -> List[Dict[str, Any]]:
        return self.rows("tariffario_forense_profili")

    def tariffario_regole(self) -> List[Dict[str, Any]]:
        return self.rows("tariffario_forense_regole")

    def tariffario_audit(self) -> List[Dict[str, Any]]:
        return self.rows("tariffario_forense_audit")

    def tariffario_opzioni(self) -> List[Dict[str, Any]]:
        return self.rows("tariffario_forense_opzioni")

    def tariffario_riferimenti(self) -> List[Dict[str, Any]]:
        return self.rows("tariffario_forense_riferimenti")

    def tariffario_fatturazione(self) -> List[Dict[str, Any]]:
        return self.rows("tariffario_forense_fatturazione")

    def interest_periods(self, mode: str) -> List[InterestPeriod]:
        table_id = "interesse_legale" if mode == "legali" else "mora_commerciale"
        periods: List[InterestPeriod] = []
        for row in self.rows(table_id):
            source = FONTI_OPERATIVE[row["source_code"]]
            periods.append(
                InterestPeriod(
                    start=_parse_date(row["start"]) or date.today(),
                    end=_parse_date(row["end"]) or date.today(),
                    rate=float(row["rate"]),
                    label=str(row.get("label", table_id)),
                    source=source,
                    mode=mode,
                    reference_rate=float(row["reference_rate"]) if row.get("reference_rate") is not None else None,
                )
            )
        return periods

    def contributo_tiers(self, kind: str) -> List[tuple[float, float]]:
        table_id = "contributo_unificato_civile" if kind == "civile" else "contributo_unificato_tributario"
        tiers: List[tuple[float, float]] = []
        for row in self.rows(table_id):
            limit = float(row["max_value"]) if row.get("max_value") is not None else float("inf")
            tiers.append((limit, float(row["amount"])))
        return tiers

    def contributo_defaults(self, kind: str) -> Dict[str, Any]:
        table_id = "contributo_unificato_civile" if kind == "civile" else "contributo_unificato_tributario"
        return dict(self.get_table(table_id).get("defaults") or {})

    def contributo_speciale(self, category: str, value: float = 0.0) -> float:
        rows = [row for row in self.rows("contributo_unificato_speciali") if row.get("category") == category]
        if not rows:
            raise KeyError(f"Categoria contributo speciale non trovata: {category}")
        if any(row.get("max_value") is not None for row in rows):
            ordered = sorted(rows, key=lambda row: float(row["max_value"]) if row.get("max_value") is not None else float("inf"))
            for row in ordered:
                limit = float(row["max_value"]) if row.get("max_value") is not None else float("inf")
                if value <= limit:
                    return float(row["amount"])
            return float(ordered[-1]["amount"])
        return float(rows[0]["amount"])

    def assegno_sociale(self, year: Optional[int] = None) -> float:
        rows = sorted(self.rows("assegno_sociale"), key=lambda row: int(row.get("year", 0)))
        if not rows:
            raise ValueError("Tabella assegno sociale non disponibile.")
        if year is not None:
            candidates = [row for row in rows if int(row.get("year", 0)) <= year]
            if candidates:
                return float(candidates[-1]["monthly_amount"])
        return float(rows[-1]["monthly_amount"])

    def pignoramento_rules(self) -> Dict[str, Dict[str, Any]]:
        return {row["rule_code"]: dict(row) for row in self.rows("pignoramento_soglie")}

    def ctu_vacazioni(self) -> Dict[str, float]:
        amounts = {row["kind"]: float(row["amount"]) for row in self.rows("ctu_vacazioni")}
        return {
            "prima": amounts.get("prima", 0.0),
            "successiva": amounts.get("successiva", 0.0),
        }

    # ── Helper: Cassa Forense ────────────────────────────────────────────────

    def cassa_forense_aliquota_integrativa(self, year: Optional[int] = None) -> float:
        """Aliquota contributo integrativo Cassa Forense per l'anno indicato (default: anno corrente).
        Restituisce la percentuale (es. 4.0 per il 4%).
        Fallback: 4.0% se tabella non disponibile."""
        try:
            rows = self.rows("contributi_cassa_forense")
            target_year = year or date.today().year
            candidates = [r for r in rows if int(r.get("year", 0)) == target_year and r.get("tipo") == "integrativo"]
            if not candidates:
                candidates = [r for r in rows if r.get("tipo") == "integrativo"]
                if candidates:
                    candidates.sort(key=lambda r: int(r.get("year", 0)), reverse=True)
            if candidates:
                return float(candidates[0].get("aliquota", 4.0))
        except Exception:
            pass
        return 4.0

    def cassa_forense_minimo_integrativo(self, year: Optional[int] = None) -> float:
        """Minimo del contributo integrativo Cassa Forense per l'anno (art. 37 Regolamento unico).

        Solo l'anno esatto della tabella ufficiale: 0.0 se l'anno non è pubblicato, mai un
        importo di ripiego (il vecchio ripiego di 700 euro non aveva riscontro nelle fonti).
        """
        try:
            rows = self.rows("contributi_cassa_forense")
            target_year = year or date.today().year
            candidates = [r for r in rows if int(r.get("year", 0)) == target_year and r.get("tipo") == "integrativo"]
            if candidates:
                return float(candidates[0].get("minimo_eur") or 0.0)
        except Exception:
            pass
        return 0.0

    def contributi_cassa_forense_anno(self, year: Optional[int] = None) -> List[Dict[str, Any]]:
        """Tutti i contributi Cassa Forense per l'anno indicato."""
        try:
            rows = self.rows("contributi_cassa_forense")
            target_year = year or date.today().year
            candidates = [r for r in rows if int(r.get("year", 0)) == target_year]
            if candidates:
                return candidates
            # Ultimo anno disponibile
            candidates = sorted(rows, key=lambda r: int(r.get("year", 0)), reverse=True)
            if candidates:
                max_year = int(candidates[0].get("year", 0))
                return [r for r in candidates if int(r.get("year", 0)) == max_year]
        except Exception:
            pass
        return []

    # ── Helper: ISTAT ────────────────────────────────────────────────────────

    def _riga_istat(self, kind: str, year: int, month: int) -> Optional[Dict[str, Any]]:
        table_id = "istat_foi" if kind == "foi" else "istat_nic"
        try:
            for row in self.rows(table_id):
                if int(row.get("year", 0)) == year and int(row.get("month", 0)) == month:
                    return dict(row)
        except Exception:
            pass
        return None

    def istat_coefficiente_raccordo(self, kind: str) -> float:
        """Coefficiente che raccorda la base corrente alla base storica 2015=100."""
        table_id = "istat_foi" if kind == "foi" else "istat_nic"
        try:
            defaults = self.get_table(table_id).get("defaults") or {}
            return float(defaults.get("coefficiente_raccordo_2015_2025") or 1.0)
        except Exception:
            return 1.0

    def istat_fattore_verso_2015(self, kind: str, base: int) -> float:
        """Fattore che porta un indice di quella base alla base 2015=100.

        A ogni cambio di base l'ISTAT pubblica in Gazzetta Ufficiale un
        «coefficiente di raccordo tra le basi» che converte un indice della base
        NUOVA in un indice della base VECCHIA: il 2015 valeva 107,1 in base
        2010=100 e 100 in base 2015=100, quindi il coefficiente 1,071 moltiplica
        i valori in base 2015 per riportarli in base 2010. Per normalizzare tutta
        la serie sulla base 2015 si moltiplica quando la base e' piu' recente e
        si divide quando e' piu' vecchia.

        Senza questa conversione il rapporto fra due indici a cavallo di un
        cambio di base sbaglia di un fattore intero, e la rivalutazione con esso.
        """
        if base == 2015:
            return 1.0
        table_id = "istat_foi" if kind == "foi" else "istat_nic"
        try:
            defaults = self.get_table(table_id).get("defaults") or {}
            coefficienti = dict(defaults.get("coefficienti_raccordo") or {})
        except Exception:
            coefficienti = {}
        if not coefficienti:
            # Compatibilita' con le tabelle che dichiarano il solo raccordo 2015-2025.
            return self.istat_coefficiente_raccordo(kind) if base == 2025 else 1.0
        if base > 2015:
            coefficiente = coefficienti.get(f"2015_{base}")
            return float(coefficiente) if coefficiente else 1.0
        coefficiente = coefficienti.get(f"{base}_2015")
        return 1.0 / float(coefficiente) if coefficiente else 1.0

    def istat_index_pubblicato(self, kind: str, year: int, month: int) -> Optional[Dict[str, Any]]:
        """Indice come pubblicato, con la base a cui si riferisce."""
        riga = self._riga_istat(kind, year, month)
        if riga is None:
            return None
        return {"index": float(riga["index"]), "base": int(riga.get("base", 2015))}

    def istat_index(self, kind: str, year: int, month: int) -> Optional[float]:
        """Indice ISTAT riportato alla base 2015=100, confrontabile su tutta la serie.

        Da gennaio 2026 l'ISTAT pubblica il FOI in base 2025=100. Un rapporto fra
        un indice della vecchia base e uno della nuova sarebbe sbagliato di un
        fattore pari al coefficiente di raccordo: la conversione avviene qui, una
        volta sola, cosi' che tutti i calcoli di rivalutazione restino corretti a
        cavallo del cambio di base.
        """
        riga = self._riga_istat(kind, year, month)
        if riga is None:
            return None
        valore = float(riga["index"])
        base = int(riga.get("base", 2015))
        if base != 2015:
            valore *= self.istat_fattore_verso_2015(kind, base)
        return round(valore, 4)

    def istat_media_annua(self, kind: str, year: int) -> Optional[float]:
        """Media annua pubblicata dall'ISTAT, riportata alla base 2015=100.

        L'ISTAT calcola la media sui dati non arrotondati: dove la media
        ufficiale esiste va preferita a quella ricavata dai dodici indici
        mensili gia' arrotondati.
        """
        table_id = "istat_foi" if kind == "foi" else "istat_nic"
        try:
            medie = (self.get_table(table_id).get("defaults") or {}).get("medie_annue") or {}
            valore = medie.get(year, medie.get(str(year)))
            return float(valore) if valore is not None else None
        except Exception:
            return None

    def istat_last_available(self, kind: str) -> Optional[Dict[str, Any]]:
        """Ultimo indice ISTAT disponibile nella tabella."""
        table_id = "istat_foi" if kind == "foi" else "istat_nic"
        try:
            rows = self.rows(table_id)
            if rows:
                return max(rows, key=lambda r: (int(r.get("year", 0)), int(r.get("month", 0))))
        except Exception:
            pass
        return None

    def istat_variation_yoy(self, kind: str, year: int, month: int) -> Optional[float]:
        """Variazione annua % ISTAT per il mese indicato."""
        table_id = "istat_foi" if kind == "foi" else "istat_nic"
        try:
            for row in self.rows(table_id):
                if int(row.get("year", 0)) == year and int(row.get("month", 0)) == month:
                    return float(row.get("variation_yoy", 0.0))
        except Exception:
            pass
        return None

    # ── Helper: Tassi usura ───────────────────────────────────────────────────

    def usura_categorie(self) -> List[Dict[str, Any]]:
        """Elenco categorie di credito con TEGM e soglia usura (dati più recenti per ogni categoria)."""
        try:
            rows = self.rows("tasso_usura")
            if not rows:
                return []
            # Prendi il quarter più recente
            latest_quarter = max(rows, key=lambda r: r.get("quarter", ""), default=None)
            if not latest_quarter:
                return []
            quarter = latest_quarter["quarter"]
            return [r for r in rows if r.get("quarter") == quarter]
        except Exception:
            return []

    def usura_soglia_per_categoria(self, category: str, on_date: Optional[date] = None) -> Optional[Dict[str, Any]]:
        """Soglia usura per la categoria e data indicata."""
        try:
            category = _normalize_usura_category(category)
            rows = self.rows("tasso_usura")
            if not rows:
                return None
            target = on_date or date.today()
            # Filtra per data
            valid = [
                r for r in rows
                if r.get("category") == category
                and (_parse_date(r.get("start")) or date.min) <= target
                and (not r.get("end") or (_parse_date(r.get("end")) or date.max) >= target)
            ]
            if valid:
                return valid[0]
            # Nessun trimestre copre la data: si ripiega sul piu' recente, ma la
            # riga viene marcata perche' chi la usa possa dirlo all'avvocato
            # invece di spacciare per vigente un trimestre superato.
            candidates = [r for r in rows if r.get("category") == category]
            if candidates:
                recente = dict(max(candidates, key=lambda r: r.get("quarter", "")))
                recente["fuori_periodo"] = True
                return recente
        except Exception:
            pass
        return None

    def periodo_coperto(self, table_id: str, on_date: Optional[date] = None) -> Dict[str, Any]:
        """Dice se la tabella copre la data e qual e' l'ultimo periodo caricato.

        Le tabelle a periodi — trimestri dell'usura, semestri della mora
        commerciale, anni del saggio legale — invecchiano da sole: senza questo
        controllo lo strumento continuerebbe a rispondere con l'ultimo periodo
        caricato senza segnalare che non e' piu' quello vigente.
        """
        target = on_date or date.today()
        try:
            rows = self.rows(table_id)
        except Exception:
            rows = []
        if not rows:
            return {"coperto": False, "ultimo_inizio": None, "ultimo_fine": None, "righe": 0}
        copre = any(
            (_parse_date(r.get("start")) or date.min) <= target
            and (not r.get("end") or (_parse_date(r.get("end")) or date.max) >= target)
            for r in rows
        )
        ultima = max(rows, key=lambda r: str(r.get("start") or ""))
        return {
            "coperto": copre,
            "ultimo_inizio": ultima.get("start"),
            "ultimo_fine": ultima.get("end"),
            "righe": len(rows),
        }

    # ── Helper: Tassi BCE ─────────────────────────────────────────────────────

    def tasso_bce(self, on_date: Optional[date] = None) -> Optional[Dict[str, Any]]:
        """Tasso BCE operazioni principali di rifinanziamento per la data indicata."""
        try:
            rows = self.rows("tasso_bce")
            if not rows:
                return None
            target = on_date or date.today()
            valid = [
                r for r in rows
                if (_parse_date(r.get("start")) or date.min) <= target
                and (not r.get("end") or (_parse_date(r.get("end")) or date.max) >= target)
            ]
            if valid:
                return valid[0]
            # Più recente
            return max(rows, key=lambda r: r.get("start", ""))
        except Exception:
            pass
        return None

    def sync_from_canonical(
        self,
        *,
        source_runs: Optional[Mapping[str, Any]] = None,
        source_code_runs: Optional[Mapping[str, Any]] = None,
        source_ids: Optional[Iterable[str]] = None,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        current_time = now or datetime.now()
        watched_ids = set(source_ids or [])
        definitions = canonical_table_definitions()
        source_runs = dict(source_runs or {})
        source_code_runs = dict(source_code_runs or {})
        if source_code_runs:
            self._data.setdefault("source_checks", {}).update(source_code_runs)

        processed = 0
        created = 0
        updated = 0
        review_required = 0
        warnings: List[Dict[str, str]] = []
        touched_tables: List[Dict[str, Any]] = []

        for table_id, definition in definitions.items():
            watch_source_ids = set(definition.get("watch_source_ids") or [])
            if watched_ids and not (watch_source_ids & watched_ids):
                continue

            processed += 1
            table = self._data["tables"].get(table_id)
            canonical_hash = self._build_version_payload(definition, current_time)["data_hash"]
            table_changed = False
            if not table:
                table = self._build_table_payload(definition, current_time, created=True)
                self._data["tables"][table_id] = table
                created += 1
                table_changed = True
            else:
                table["title"] = definition["title"]
                table["category"] = definition.get("category", "")
                table["description"] = definition.get("description", "")
                table["strategy"] = definition.get("strategy", "seed_mirror")
                table["defaults"] = dict(definition.get("defaults") or {})
                table["source_codes"] = list(definition.get("source_codes") or [])
                table["watch_source_ids"] = list(definition.get("watch_source_ids") or [])
                active_version = self._active_version(table)
                # Il seed contiene solo la base iniziale: l'aggiornamento SDMX
                # è la serie ufficiale più recente, con controlli propri.
                origine = (active_version or {}).get("origin")
                usa_versione_ufficiale = (
                    (table_id == "istat_foi" and origine == "istat_sdmx")
                    or (table_id == "organismi_mediazione_elenco" and origine == "live_registry")
                )
                if not active_version or (not usa_versione_ufficiale and active_version.get("data_hash") != canonical_hash):
                    for version in table.get("versions") or []:
                        if version.get("status") == "active":
                            version["status"] = "superseded"
                            version["effective_to"] = current_time.date().isoformat()
                    version = self._build_version_payload(definition, current_time, origin="sync")
                    table.setdefault("versions", []).append(version)
                    table["rows"] = list(version.get("rows") or [])
                    updated += 1
                    table_changed = True
                elif "rows" not in table:
                    table["rows"] = list(active_version.get("rows") or [])

            relevant_runs = {
                source_id: source_runs[source_id]
                for source_id in definition.get("watch_source_ids") or []
                if source_id in source_runs
            }
            relevant_code_runs = {
                code: source_code_runs[code]
                for code in definition.get("source_codes") or []
                if code in source_code_runs
            }
            use_specific_sources = bool(source_code_runs) and bool(definition.get("source_codes") or [])
            changed_codes = [code for code, run in relevant_code_runs.items() if bool((run or {}).get("changed"))]
            failed_codes = [code for code, run in relevant_code_runs.items() if str((run or {}).get("status", "")) not in {"", "ok"}]
            changed_sources = [source_id for source_id, run in relevant_runs.items() if bool((run or {}).get("changed"))]
            failed_sources = [source_id for source_id, run in relevant_runs.items() if str((run or {}).get("status", "")) not in {"", "ok"}]
            effective_changed = changed_codes if use_specific_sources else changed_sources
            effective_failed = failed_codes if use_specific_sources else failed_sources
            if effective_failed:
                source_labels = [
                    (FONTI_OPERATIVE.get(code).title if code in FONTI_OPERATIVE else code)
                    for code in effective_failed
                ]
                if not use_specific_sources:
                    source_labels = list(effective_failed)
                table["sync_status"] = "fonte_non_raggiungibile"
                table["last_warning"] = f"Fonte monitorata non raggiungibile: {', '.join(source_labels)}."
                warnings.append({"table_id": table_id, "warning": table["last_warning"]})
            elif effective_changed and not table_changed:
                source_labels = [
                    (FONTI_OPERATIVE.get(code).title if code in FONTI_OPERATIVE else code)
                    for code in effective_changed
                ]
                if not use_specific_sources:
                    source_labels = list(effective_changed)
                table["sync_status"] = "verifica_richiesta"
                table["last_warning"] = (
                    "Fonte ufficiale specifica della tabella variata ma nessuna tabella strutturata e stata aggiornata automaticamente. "
                    f"Verificare: {', '.join(source_labels)}."
                )
                review_required += 1
                warnings.append({"table_id": table_id, "warning": table["last_warning"]})
            else:
                table["sync_status"] = "sincronizzata"
                table["last_warning"] = ""
            table["last_synced_at"] = _now_iso(current_time)
            if effective_changed:
                table["last_source_change_at"] = _now_iso(current_time)
            touched_tables.append(
                {
                    "id": table_id,
                    "title": table.get("title", table_id),
                    "sync_status": table.get("sync_status", "sincronizzata"),
                    "updated": table_changed,
                }
            )

        report = {
            "ok": True,
            "processed_tables": processed,
            "created": created,
            "updated": updated,
            "review_required": review_required,
            "warnings": warnings,
            "tables": touched_tables,
            "checked_source_ids": sorted(watched_ids) if watched_ids else [],
        }
        self._append_sync_run(
            {
                "id": uuid.uuid4().hex,
                "created_at": _now_iso(current_time),
                "status": "ok",
                **report,
            }
        )
        self._save()
        return report
