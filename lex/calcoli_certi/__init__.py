"""Calcoli certi di Lex con i calcolatori di Strumenti legali (V37).

Il modello non calcola: per importi, tassi, scaglioni e date Lex chiede al software.
Flusso:

1. ``riconoscimento``: quale calcolatore serve, solo se univoco e se si chiede un calcolo;
2. collaudo normativo (``pct.calcolatori.collaudo``): solo i calcolatori i cui casi di
   riferimento coincidono con la norma rispondono al posto del modello; gli altri
   vengono indicati con il collegamento alla pagina, senza risultato;
3. ``estrazione``: i dati dalla domanda; le scelte non indicate sono dichiarate come ipotesi;
4. il calcolatore stesso dice cosa manca (messaggio del dominio): Lex lo chiede;
5. ``presentazione``: risultato, dettaglio, note, avvertenze e fonti ufficiali.

Base: art. 13 D.P.R. 115/2002, art. 1284 c.c. e le altre norme dichiarate da ogni
calcolatore nelle sue fonti; regola delle fonti certe (AGENTS.md).
"""
from __future__ import annotations

import re

from collections.abc import Callable
from typing import Any
from urllib.parse import quote

from lex.calcoli_certi import presentazione
from lex.calcoli_certi.estrazione import DatiEstratti, estrai
from lex.calcoli_certi.riconoscimento import scegli_strumento, titolo_di_calcolo_richiesto
from lex.risposte_certe import RispostaCerta

_COLLAUDATI: dict[int, frozenset[str]] = {}


def _collaudati(gestore: Any) -> frozenset[str]:
    """Il collaudo si esegue una volta per processo (pochi millisecondi) e resta in memoria."""
    from pct.calcolatori.collaudo import strumenti_collaudati

    chiave = id(type(gestore))
    if chiave not in _COLLAUDATI:
        try:
            _COLLAUDATI[chiave] = strumenti_collaudati(gestore)
        except Exception:
            _COLLAUDATI[chiave] = frozenset()
    return _COLLAUDATI[chiave]


def _campi(tool: str, opzioni: dict[str, list[dict[str, str]]]) -> list[dict[str, Any]]:
    from pct.calcolatori.schema import schema_calcolatore

    campi: list[dict[str, Any]] = []
    for campo in (schema_calcolatore(tool) or {}).get("campi", []):
        risolto = dict(campo)
        sorgente = str(risolto.pop("options_from", "") or "")
        if sorgente:
            risolto["options"] = [
                {"value": str(v.get("value")), "label": str(v.get("label") or v.get("value"))}
                for v in opzioni.get(sorgente, []) if v.get("value")
            ]
        campi.append(risolto)
    return campi


def _collegamento(tool: str) -> str:
    return f"/strumenti-legali/?tool={quote(tool)}"


_QUOTA_PERCENTUALE = re.compile(
    r"^(?:calcola(?:mi)?|quanto (?:fa|e)) (?:il )?"
    r"(?P<percento>\d+(?:,\d+)?)\s*(?:%|per cento)\s+di\s+(?:€\s*)?"
    r"(?P<base>\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?)(?:\s*(?:euro|€))?[.?!]?$"
)


_SCONTO_PERCENTUALE = re.compile(
    r"\bsconto (?:del |di )?(?P<percento>\d+(?:,\d+)?)\s*(?:%|per cento)"
    r"\s+(?:su|di)\s+(?:€\s*)?(?P<base>\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?)"
    r"(?:\s*(?:euro|€))?(?![\d.,])"
)


_PARENTALE_CON_DATI = re.compile(
    r"^calcola il danno da perdita parentale: (?P<rapporto>genitore|figlio|coniuge|fratello|sorella|nonno|nipote), "
    r"vittima di (?P<vittima>\d{1,3}) anni, superstite di (?P<superstite>\d{1,3}) anni, "
    r"(?P<convivenza>conviventi|non conviventi), (?P<altri>\d{1,2}) altri superstiti, "
    r"relazione (?P<qualita>massima|molto intensa|intensa|ordinaria|debole|assente)[.?!]?$"
)
_MANTENIMENTO_FIGLIO_CON_BILANCIO = re.compile(
    r"^calcola il mantenimento dei figli: redditi mensili netti a (?P<a>[\d.,]+) euro, b (?P<b>[\d.,]+) euro; "
    r"spese ordinarie mensili del figlio pagate da a (?P<spese_a>[\d.,]+) euro, "
    r"da b (?P<spese_b>[\d.,]+) euro[.?!]?$"
)
_LITE_TEMERARIA_CON_PROVA = re.compile(
    r"^calcola la lite temeraria: compenso difensivo ipotizzato (?P<compenso>[\d.,]+) euro; "
    r"danno documentato (?P<danno>[\d.,]+) euro; voce: (?P<voce>[^;]+); "
    r"prova: (?P<prova>[^;]+); nesso: (?P<nesso>[^;]+)$"
)


_FASCE_DANNO = {
    "consenso_informato": (r"(?:per omesso )?consenso informato", "ci", "lieve|media|grave"),
    "diffamazione": (r"(?:per )?diffamazione a mezzo stampa", "df", "tenue|modesta|media|elevata"),
}
_IMPROCEDIBILITA_CASO_BASE = re.compile(
    r"^calcola l.improcedibilita in (?P<grado>appello|cassazione): "
    r"fatto del \d{1,2}/\d{1,2}/\d{4}, sentenza del \d{1,2}/\d{1,2}/\d{4} "
    r"con motivazione contestuale, impugnazione del \d{1,2}/\d{1,2}/\d{4}, "
    r"senza proroghe o sospensioni[.?!]?$"
)
_PREAVVISO = re.compile(
    r"^calcola l.indennita di licenziamento per mancato preavviso di (?P<mese>\d+(?:,\d+)?) "
    r"mensilita con retribuzione mensile di (?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{1,2})? euro[.?!]?$"
)


def _fascia_danno(testo: str, tool: str) -> re.Match[str] | None:
    tema, _, fasce = _FASCE_DANNO[tool]
    return re.fullmatch(
        rf"calcola (?:il danno )?{tema}: fascia (?P<fascia>{fasce}), "
        r"posizione (?P<posizione>\d{1,3}(?:,\d+)?)%[.?!]?",
        testo,
    )


_ADR_CONDOMINIO = re.compile(
    r"^(?:calcola|verifica) la condizione di procedibilita(?:[: ]+mediazione o negoziazione)? "
    r"per una controversia di condominio[.?!]?$"
)
_CODICE_FISCALE_ANAGRAFICA = re.compile(
    r"^calcola il codice fiscale (?:fittizio )?di (?P<nome>[a-z'’-]+) (?P<cognome>[a-z'’-]+), "
    r"sesso (?P<sesso>maschile|femminile), nat[oa] a (?P<comune>[a-z'’ -]+) (?:\((?P<provincia>[a-z]{2})\) )?"
    r"il \d{1,2}/\d{1,2}/\d{4}[.?!]?$"
)

_NOTIFICA_PEC_STESSO_GIORNO = re.compile(
    r"^calcola il perfezionamento della notifica per pec con ricevuta di accettazione il "
    r"\d{1,2}/\d{1,2}/\d{4} ore (?P<invio>\d{1,2}:\d{2}) e consegna lo stesso giorno "
    r"ore (?P<consegna>\d{1,2}:\d{2})[.?!]?$"
)
_CUSTODIA_INIZIALE = re.compile(
    r"^calcola la durata massima della custodia cautelare per un delitto punito con massimo "
    r"(?P<anni>[1-9]\d*) anni di reclusione, custodia iniziata il "
    r"\d{1,2}/\d{1,2}/\d{4}, fase indagini preliminari[.?!]?$"
)
_APPELLO_PENALE_CONTESTUALE = re.compile(
    r"^calcola il termine per (?:le impugnazioni e opposizioni penali: )?appello "
    r"(?:penale )?(?:della |contro la )sentenza con motivazione contestuale, "
    r"(?:pronunciata|letta in udienza) il \d{1,2}/\d{1,2}/\d{4}, "
    r"con imputato presente[.?!]?$"
)


_TABELLA_TASSI_ANNO = re.compile(
    r"^(?:mostrami |mostra )?(?:la )?tabella (?:dei )?tassi di interesse "
    r"(?P<tipo>legale|moratorio|di mora commerciale) (?:per il|del) (?P<anno>[12]\d{3})[.?!]?$"
)
_TABELLA_ISTAT_MESE = re.compile(
    r"^(?:mostrami |mostra )?(?:la )?tabella (?:degli )?indici istat foi "
    r"(?:di |per )?(?P<mese>[a-z]+) (?P<anno>[12]\d{3})[.?!]?$"
)
_MESI_ISTAT = ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno",
               "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre")


_REVERSIBILITA_SOLO_CONIUGE = re.compile(
    r"^calcola (?:la )?pensione di reversibilita per il solo coniuge con pensione lorda "
    r"(?P<periodo>mensile|annua) del defunto di (?P<importo>(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{1,2})?) euro "
    r"e nessun reddito proprio[.?!]?$"
)
_RISERVA_CONIUGE_FIGLI = re.compile(
    r"^calcola (?:le )?quote di (?:riserva|legittima)(?: dei legittimari)? per (?:il )?coniuge "
    r"e (?P<figli>un|uno|due|tre|[1-9]\d*) figli[oa]? su una massa "
    r"(?:netta )?di (?P<massa>(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{1,2})?) euro[.?!]?$"
)


_CATEGORIE_CATASTALI_GRUPPO = re.compile(r"\bcategorie catastali (?:del )?gruppo ([a-f])\b")
_RATEAZIONE_IMPOSTE = re.compile(r"\brateazion\w* (?:delle )?impost\w*\b")
_UFFICIO_PER_COMUNE = re.compile(
    r"\buffici giudiziari (?:sono )?competenti per (?:il )?comune di (?P<comune>[a-z][a-z'’ -]*)(?=[.?!,;]|$)"
)
_TERMINE_CIVILE_GIORNI = re.compile(
    r"^calcola (?:il )?termine processuale civile di (?P<giorni>[1-9]\d{0,3}) giorni "
    r"dal \d{1,2}/\d{1,2}/\d{4} con sospensione feriale[.?!]?$"
)


_PARENTELA_TIPICA = (
    (r"(?:zi[oa] (?:e|a) nipote|nipote (?:e|a) zi[oa])", "zio_nipote"),
    (r"(?:nonn[oa] (?:e|a) nipote|nipote (?:e|a) nonn[oa])", "nonno_nipote"),
    (r"(?:genitore (?:e|a) figli[oa]|figli[oa] (?:e|a) genitore)", "genitore_figlio"),
    (r"(?:due )?(?:fratelli|sorelle)", "fratelli"),
)


def _relazione_tipica(testo: str) -> str:
    domanda = re.search(r"\bgrado di parentela (?:tra|fra) (.+?)\s*[.?!]?$", testo.strip())
    if domanda is None:
        return ""
    return next((relazione for schema, relazione in _PARENTELA_TIPICA if re.fullmatch(schema, domanda[1])), "")


_RIESAME_CUSTODIA = re.compile(
    r"^calcola (?:il )?termine per (?:proporre (?:il )?)?riesame dell[ae] "
    r"(?:custodia cautelare in (?P<carcere>carcere)|arresti (?P<domiciliari>domiciliari)) "
    r"eseguit[ai] (?:il )?\d"
)


_COMPENSO_ORARIO = re.compile(
    r"^calcola (?:il )?compenso a tempo a (?P<tariffa>\d+(?:,\d+)?) euro all.ora "
    r"per (?P<ore>\d+) ore e (?P<minuti>\d+) minuti,? "
    r"contando un.ora intera per la frazione oltre 30 minuti\. "
    r"aggiungi (?:il )?(?P<spese>\d+(?:,\d+)?)\s*% di spese generali[.!]?$"
)


_VACAZIONI_CTU = re.compile(
    r"^(?:calcola(?:mi)?|quanto (?:vale|e)) (?:l.onorario|il compenso) "
    r"(?:del|di un) ctu per (?P<vacazioni>[1-9]\d*) vacazion[ei]\s*,? "
    r"senza spese,? iva (?:o|e) contributi[.?!]?$"
)


_PIGNORAMENTO_STIPENDIO = re.compile(
    r"^(?:simula|calcola) il pignoramento ordinario presso il datore di lavoro "
    r"di uno stipendio netto mensile di [\d.,]+ euro,? senza altri pignoramenti o cessioni"
    r"(?:\. indica la quota mensile)?[.?!]?$"
)


_TAEG_SENZA_SPESE = re.compile(
    r"^calcola il taeg di un finanziamento da [\d.,]+ euro al tan del (?P<tan>\d+(?:,\d+)?)%, "
    r"in (?P<anni>un|uno|\d+) ann[oi] con (?P<rate>\d+) rate mensili, "
    r"senza spese iniziali, periodiche o per rata[.?!]?$"
)


_SURROGA_MENSILE = re.compile(
    r"^(?:simula|calcola) la surroga del mutuo con debito residuo di [\d.,]+ euro, "
    r"(?P<residui>\d+) anni residui al tan attuale del (?P<attuale>\d+(?:,\d+)?)%, "
    r"nuovo tan del (?P<nuovo>\d+(?:,\d+)?)% per (?P<anni>\d+) anni e rate mensili"
    r"(?:\. confronta le rate)?[.?!]?$"
)


_RIPARTO_MILLESIMI = re.compile(
    r"^calcola il riparto delle spese condominiali di [\d.,]+ euro per millesimi:\s*"
    r"(?P<quote>[a-z][\w -]*:\s*\d+(?:,\d+)?(?:\s*;\s*[a-z][\w -]*:\s*\d+(?:,\d+)?)+)"
    r"(?:\. indica gli importi)?[.?!]?$", re.IGNORECASE
)


def nuovo_calcolo_richiesto(domanda: str) -> str:
    from lex.strumenti.scelta import scegli
    from lex.strumenti.scelta_calcoli import DATE_DEI_NUOVI_CALCOLI

    from lex.strumenti.estrazione import normalizza

    testo = normalizza(domanda)
    if re.search(r"\bscorpor\w*.{0,16}\biva\b", testo) and re.search(r"\d", testo):
        return "scorporo_iva"

    if re.match(r"^(?:conta|calcola) (?:il numero de[il] |i )?giorni (?:tra|fra) ", testo.strip()):
        return "conta_giorni"

    if _QUOTA_PERCENTUALE.fullmatch(testo.strip()):
        return "percentuali"

    if re.match(r"^(?:calcol\w*|quant\w*)\b", testo.strip()) and len(list(_SCONTO_PERCENTUALE.finditer(testo))) == 1:
        return "percentuali"

    if _relazione_tipica(testo):
        return "grado_parentela"

    if _RIESAME_CUSTODIA.match(testo.strip()):
        return "custodia_cautelare"

    if _COMPENSO_ORARIO.fullmatch(testo.strip()):
        return "compenso_a_tempo"

    if _VACAZIONI_CTU.fullmatch(testo.strip()):
        return "ctu"

    if re.match(r"^calcola (?:la )?rivalutazione (?:monetaria )?istat\b", testo.strip()) and not re.search(
        r"\b(?:canon\w*|locazion\w*|affitt\w*|crediti? di lavoro)\b", testo,
    ):
        return "rivalutazione_istat"

    if _PIGNORAMENTO_STIPENDIO.fullmatch(testo.strip()):
        return "pignoramento"

    if re.search(r"tra privati", testo) and re.search(r"calcola i termini di denuncia e prescrizione.*garanzia per vizi", testo):
        return "garanzia_vizi_vendita"

    if re.match(r"^calcola il termine di prescrizione per la revocatoria ordinaria\b", testo.strip()):
        return "revocatoria_ordinaria"

    if re.match(r"^calcola il tfr teorico lordo maturato in un solo anno con retribuzione utile annua", testo.strip()) and "nessun montante pregresso" in testo:
        return "tfr"

    from lex.calcoli_certi.riconoscimento import chiede_un_calcolo

    if chiede_un_calcolo(testo) and re.search(r"\birpef lorda\b", testo) and not re.search(
        r"\b(?:accont[oi]|detrazion\w*|rateazion\w*|confront\w*)\b", testo,
    ):
        return "irpef"

    if chiede_un_calcolo(testo) and re.search(
        r"\b(?:lavoro autonomo occasionale|prestazione occasionale)\b", testo,
    ) and re.search(r"\b(?:ritenuta|ricevuta|netto|bollo)\b", testo):
        return "prestazione_occasionale"

    if chiede_un_calcolo(testo) and re.search(r"\bimu\b", testo) and re.search(r"\bseconda casa\b", testo):
        return "imu"

    if chiede_un_calcolo(testo) and re.search(r"\bimpost[ae] (?:di |sulla )successione\b", testo):
        return "imposte_successione"

    if re.match(r"^calcola (?:il )?danno (?:da )?premorienza\b", testo.strip()):
        return "danno_premorienza"
    if re.match(r"^calcola (?:il )?danno terminale\b", testo.strip()):
        return "danno_terminale"

    if chiede_un_calcolo(testo) and re.search(r"\bdanno biologico\b", testo) and re.search(
        r"\b(?:rca|circolazione stradale|sinistro stradale)\b", testo,
    ):
        return "danno_biologico"

    if chiede_un_calcolo(testo) and re.search(
        r"\b(?:adeguament\w*|aggiornament\w*|rivalut\w*) del canone(?: di locazione)?\b", testo,
    ):
        return "canone_locazione"

    if chiede_un_calcolo(testo) and re.search(r"\busufrutto vitalizio\b", testo) and re.search(
        r"\b(?:nuda proprieta|valore dell.usufrutto)\b", testo,
    ):
        return "usufrutto"

    if _UFFICIO_PER_COMUNE.search(testo):
        return "uffici_competenti"
    if _TERMINE_CIVILE_GIORNI.fullmatch(testo.strip()):
        return "termini_processuali"
    if re.search(r"\bacconto irpef\b", testo) and chiede_un_calcolo(testo):
        return "acconto_imposte"
    if re.search(r"\bonorari forensi medi\b", testo) and chiede_un_calcolo(testo) and all(
        parola in testo for parola in ("causa civile", "giudice di pace", "tutte le fasi")
    ):
        return "onorari_forensi"

    if chiede_un_calcolo(testo) and re.search(r"\bprescrizione penale\b", testo):
        return "prescrizione_penale"

    if _PARENTALE_CON_DATI.fullmatch(testo.strip()):
        return "danno_parentale"
    if _MANTENIMENTO_FIGLIO_CON_BILANCIO.fullmatch(testo.strip()):
        return "assegno_mantenimento"
    if _LITE_TEMERARIA_CON_PROVA.fullmatch(testo.strip()):
        return "lite_temeraria"
    for tool in _FASCE_DANNO:
        if _fascia_danno(testo.strip(), tool):
            return tool
    if _IMPROCEDIBILITA_CASO_BASE.fullmatch(testo.strip()):
        return "improcedibilita_penale"
    if _PREAVVISO.fullmatch(testo.strip()):
        return "indennita_licenziamento"
    if _ADR_CONDOMINIO.fullmatch(testo.strip()):
        return "procedibilita_adr"
    if _CODICE_FISCALE_ANAGRAFICA.fullmatch(testo.strip()):
        return "codice_fiscale"
    if _NOTIFICA_PEC_STESSO_GIORNO.fullmatch(testo.strip()):
        return "perfezionamento_notifica"
    if _CUSTODIA_INIZIALE.fullmatch(testo.strip()):
        return "custodia_durata"
    if _APPELLO_PENALE_CONTESTUALE.fullmatch(testo.strip()):
        return "termini_penali"
    if _TABELLA_TASSI_ANNO.fullmatch(testo.strip()):
        return "tabella_tassi"
    mese_foi = _TABELLA_ISTAT_MESE.fullmatch(testo.strip())
    if mese_foi and mese_foi["mese"] in _MESI_ISTAT:
        return "tabella_istat"

    if _REVERSIBILITA_SOLO_CONIUGE.fullmatch(testo.strip()):
        return "reversibilita"
    if _RISERVA_CONIUGE_FIGLI.fullmatch(testo.strip()):
        return "quote_riserva"

    if _CATEGORIE_CATASTALI_GRUPPO.search(testo):
        return "categorie_catastali"
    if _RATEAZIONE_IMPOSTE.search(testo) and chiede_un_calcolo(testo):
        return "rateazione_imposte"
    if re.search(r"\bpatrocinio a spese dello stato\b", testo) and re.search(r"\b(?:calcola|verifica|limite)\b", testo):
        return "patrocinio_spese_stato"

    if _TAEG_SENZA_SPESE.fullmatch(testo.strip()):
        return "taeg"

    if _SURROGA_MENSILE.fullmatch(testo.strip()):
        return "surroga"

    if _RIPARTO_MILLESIMI.fullmatch(domanda.strip()):
        return "riparto_spese"

    scelte = [c.parametri.get("strumento") for c in scegli(domanda) if c.nome == "calcolo"]
    if len(scelte) != 1:
        return ""
    strumento = scelte[0]
    if strumento in DATE_DEI_NUOVI_CALCOLI:
        return strumento
    if strumento == "impugnazioni":
        if re.search(r"\bsentenza civile\b", testo) and re.search(r"\b(?:appello|ricorso per cassazione)\b", testo):
            return strumento
    return ""


def risposta_calcolatore(domanda: str, gestore_factory: Callable[[], Any], *, nuovo: str = "") -> RispostaCerta | None:
    from pct.calcolatori.metodi import TOOL_METHODS, sorgenti_opzioni
    from pct.strumenti_legali import GestioneStrumentiLegali

    titoli = {voce["id"]: voce["title"] for voce in GestioneStrumentiLegali.catalogo_moduli() if voce["id"] in TOOL_METHODS}
    solo_titolo = titolo_di_calcolo_richiesto(domanda)
    tool = nuovo or solo_titolo or scegli_strumento(domanda, titoli)
    if not tool:
        return None
    titolo = titoli[tool]
    gestore = gestore_factory()
    if tool not in _collaudati(gestore):
        return RispostaCerta(
            f"Per questo calcolo c'è lo strumento «{titolo}» in Strumenti legali ({_collegamento(tool)}). "
            "Non è ancora tra i calcolatori collaudati sulla norma per le risposte di Lex: aprilo dalla pagina "
            "e verifica i dati; non ti do un numero che non posso garantire.",
            [], f"calcolatore_non_collaudato:{tool}",
        )
    try:
        opzioni = sorgenti_opzioni(gestore)
    except Exception:
        opzioni = {}
    from lex.strumenti.estrazione import normalizza

    testo_calcolo = normalizza(domanda).strip()
    campi = _campi(tool, opzioni)
    # Il solo titolo seleziona il modulo. I valori iniziali della pagina non sono dati della pratica.
    if solo_titolo == tool and campi and tool not in {"categorie_catastali", "tabella_istat", "tabella_tassi"}:
        etichette = ", ".join(str(c.get("label") or c["name"]) for c in campi)
        return RispostaCerta(
            f"Per «{titolo}» indicami i dati che vuoi usare. Il modulo accetta: {etichette}. "
            f"Puoi scriverli qui o aprire Strumenti legali ({_collegamento(tool)}).",
            [], f"calcolatore_dati_mancanti:{tool}",
        )
    if nuovo and tool not in {"rivalutazione_istat", "irpef"}:
        from lex.strumenti.estrazione import date_it
        from lex.strumenti.scelta_calcoli import campi as campi_espliciti

        if tool == "deposito_ricorso_cassazione" and len(date_it(domanda)) > 1:
            return RispostaCerta(
                "Indica nel calcolatore le date di perfezionamento delle singole notificazioni del ricorso: "
                f"il termine del deposito dipende dall'ultima ({_collegamento(tool)}).",
                [], f"calcolatore_dati_mancanti:{tool}",
            )
        if tool == "tabella_tassi":
            richiesta_tabella = _TABELLA_TASSI_ANNO.fullmatch(testo_calcolo)
            valori = {"tassi_vista": "legali" if richiesta_tabella["tipo"] == "legale" else "moratori"}
        elif tool == "tabella_istat":
            richiesta_tabella = _TABELLA_ISTAT_MESE.fullmatch(testo_calcolo)
            valori = {"istat_tipo": "FOI", "istat_anni": "1", "istat_anno_fine": richiesta_tabella["anno"]}
        elif tool == "reversibilita":
            from decimal import Decimal

            caso = _REVERSIBILITA_SOLO_CONIUGE.fullmatch(testo_calcolo)
            if caso:
                pensione = Decimal(caso["importo"].replace(".", "").replace(",", "."))
                valori = {
                    "rev_pensione_annua": str(pensione * (13 if caso["periodo"] == "mensile" else 1)),
                    "rev_coniuge": "1",
                    "rev_reddito_beneficiario": "0",
                }
        elif tool == "quote_riserva":
            caso = _RISERVA_CONIUGE_FIGLI.fullmatch(testo_calcolo)
            if caso:
                numero_figli = {"un": "1", "uno": "1", "due": "2", "tre": "3"}
                valori = {
                    "ris_patrimonio": caso["massa"].replace(".", "").replace(",", "."),
                    "ris_coniuge": "1",
                    "ris_figli": numero_figli.get(caso["figli"], caso["figli"]),
                }
        elif tool in {"danno_premorienza", "danno_terminale"}:
            valori = estrai(domanda, campi).valori
            if tool == "danno_premorienza":
                durata = re.search(r"\b([1-9]\d*) anni di sopravvivenza\b", testo_calcolo)
                if durata:
                    valori["pm_anni"] = durata[1]
            if len(re.findall(r"\d+(?:,\d+)?\s*%", testo_calcolo)) > (1 if tool == "danno_premorienza" else 0):
                return RispostaCerta(
                    f"Indica la funzione di ciascuna percentuale nel calcolatore ({_collegamento(tool)}).",
                    [], f"calcolatore_dati_mancanti:{tool}",
                )
            if "personalizzazione" in testo_calcolo:
                return RispostaCerta(
                    f"Per inserire e motivare una personalizzazione, usa il calcolatore ({_collegamento(tool)}).",
                    [], f"calcolatore_dati_mancanti:{tool}",
                )
        elif tool == "danno_parentale":
            dati_parentela = _PARENTALE_CON_DATI.fullmatch(testo_calcolo)
            valori = {
                "dp_categoria": "nucleo_primario" if dati_parentela["rapporto"] in {"genitore", "figlio", "coniuge"} else "fratello_nipote",
                "dp_eta_vittima": dati_parentela["vittima"], "dp_eta_congiunto": dati_parentela["superstite"],
                "dp_convivenza": "convivenza" if dati_parentela["convivenza"] == "conviventi" else "nessuna",
                "dp_superstiti": dati_parentela["altri"], "dp_qualita_relazione": dati_parentela["qualita"].replace(" ", "_"),
            }
        elif tool in {"assegno_mantenimento", "lite_temeraria"}:
            from lex.strumenti.estrazione import importi

            somme = importi(domanda)
            if tool == "assegno_mantenimento" and len(somme) == 4:
                reddito_a, reddito_b, spese_a, spese_b = somme
                valori = {
                    "man_percorso": "figli", "mf_reddito_a": reddito_a, "mf_reddito_b": reddito_b,
                    "mf_voci": f"Spese sostenute da A; {spese_a}; ordinaria; A\nSpese sostenute da B; {spese_b}; ordinaria; B",
                }
            elif tool == "lite_temeraria" and len(somme) == 2:
                danno = _LITE_TEMERARIA_CON_PROVA.fullmatch(testo_calcolo)
                compenso, importo_danno = somme
                valori = {
                    "lt_compenso": compenso, "lt_compenso_origine": "ipotizzato",
                    "lt_danni": f'{danno["voce"]}; {importo_danno}; importo dichiarato; {danno["prova"]}; {danno["nesso"]}; incluso',
                }
            else:
                return RispostaCerta("Completa gli importi in euro per la simulazione.", [],
                                    f"calcolatore_dati_mancanti:{tool}")
        elif tool in _FASCE_DANNO:
            fascia = _fascia_danno(testo_calcolo, tool)
            _, prefisso, _ = _FASCE_DANNO[tool]
            posizione = float(fascia["posizione"].replace(",", "."))
            if not 0 <= posizione <= 100:
                return RispostaCerta("Indica una posizione compresa tra 0 e 100%.", [],
                                    f"calcolatore_dati_mancanti:{tool}")
            valori = {f"{prefisso}_fascia": fascia["fascia"], f"{prefisso}_posizione": posizione}
        elif tool == "improcedibilita_penale":
            date = date_it(domanda)
            caso = _IMPROCEDIBILITA_CASO_BASE.fullmatch(testo_calcolo)
            if len(date) != 3:
                return RispostaCerta("Indica tre date distinte: fatto, sentenza, impugnazione.", [],
                                    "calcolatore_dati_mancanti:improcedibilita_penale")
            valori = dict(zip(("imp_data_fatto", "imp_data_pronuncia", "imp_data_impugnazione"), date))
            valori.update({"imp_grado": caso["grado"], "imp_giorni_motivazione": "0"})
        elif tool == "indennita_licenziamento":
            preavviso = _PREAVVISO.fullmatch(testo_calcolo)
            valori = estrai(domanda, campi).valori
            valori.update({"lic_regime": "preavviso", "lic_mensilita_preavviso": preavviso["mese"]})
        elif tool == "procedibilita_adr":
            valori = {"adr_materia": "condominio", "adr_procedimento": "ordinario"}
        elif tool == "codice_fiscale":
            anagrafica = _CODICE_FISCALE_ANAGRAFICA.fullmatch(testo_calcolo)
            giorni = date_it(domanda)
            if not anagrafica or len(giorni) != 1:
                return RispostaCerta("Indica nome, cognome, sesso, Comune e data di nascita.", [],
                                    "calcolatore_dati_mancanti:codice_fiscale")
            valori = {
                "cf_nome": anagrafica["nome"], "cf_cognome": anagrafica["cognome"],
                "cf_sesso": "M" if anagrafica["sesso"] == "maschile" else "F",
                "cf_luogo": anagrafica["comune"], "cf_data_nascita": "-".join(reversed(giorni[0].split("/"))),
                "cf_provincia": (anagrafica["provincia"] or "").upper(),
            }
        elif tool in {"perfezionamento_notifica", "custodia_durata", "termini_penali"}:
            giorni = date_it(domanda)
            if len(giorni) != 1:
                return RispostaCerta("Indica una sola data valida.", [], f"calcolatore_dati_mancanti:{tool}")
            giorno = giorni[0]
            if tool == "perfezionamento_notifica":
                orari = _NOTIFICA_PEC_STESSO_GIORNO.fullmatch(testo_calcolo)
                valori = {
                    "not_canale": "pec", "not_data_invio": giorno, "not_data_consegna": giorno,
                    "not_ora_invio": orari["invio"], "not_ora_consegna": orari["consegna"],
                }
            elif tool == "custodia_durata":
                pena = _CUSTODIA_INIZIALE.fullmatch(testo_calcolo)
                valori = {
                    "cus_fase": "indagini", "cus_data_inizio_fase": giorno,
                    "cus_data_inizio_esecuzione": giorno, "cus_pena_massima_anni": pena["anni"],
                }
            else:
                valori = {"tp_atto": "impugnazione_sentenza", "tp_data_evento": giorno, "tp_motivazione": "contestuale"}
        elif tool == "scorporo_iva":
            from lex.strumenti.estrazione import importi, percentuali

            somme, aliquote = importi(domanda), percentuali(domanda)
            if len(somme) != 1 or len(aliquote) != 1:
                return RispostaCerta(
                    "Per scorporare l’IVA indica un solo importo lordo in euro e una sola aliquota percentuale.",
                    [], "calcolatore_dati_mancanti:scorporo_iva",
                )
            valori = {"iva_verso": "scorporo", "iva_importo": somme[0], "iva_aliquota": aliquote[0]}
        elif tool == "conta_giorni":
            from lex.risposte_certe import analizza_date_domanda

            date, errori = analizza_date_domanda(domanda)
            if errori or len(date) != 2:
                return RispostaCerta("Indica esattamente due date valide da confrontare.",
                                    [], "calcolatore_dati_mancanti:conta_giorni")
            valori = {"giorni_data_inizio": date[0].isoformat(), "giorni_data_fine": date[1].isoformat()}
        elif tool == "percentuali":
            from lex.strumenti.estrazione import normalizza

            testo = normalizza(domanda).strip()
            sconto = _SCONTO_PERCENTUALE.search(testo)
            quota = _QUOTA_PERCENTUALE.fullmatch(testo) or sconto
            if quota is None:
                return None
            if sconto and float(quota["percento"].replace(",", ".")) > 100:
                return RispostaCerta("Per uno sconto indica una percentuale non superiore al 100%.",
                                    [], "calcolatore_dati_mancanti:percentuali")
            valori = {
                "perc_base": float(quota["base"].replace(".", "").replace(",", ".")),
                "perc_percento": float(quota["percento"].replace(",", ".")),
            }
        elif tool == "grado_parentela":
            from lex.strumenti.estrazione import normalizza

            relazione = _relazione_tipica(normalizza(domanda))
            if not relazione:
                return None
            valori = {"par_relazione": relazione}
        elif tool == "custodia_cautelare":
            from lex.risposte_certe import analizza_date_domanda
            from lex.strumenti.estrazione import normalizza

            testo = normalizza(domanda).strip()
            misura = _RIESAME_CUSTODIA.match(testo)
            date, errori = analizza_date_domanda(domanda)
            if errori or len(date) != 1 or re.search(r"\bdifensor|notific|sospension", testo):
                return RispostaCerta(
                    "Per il termine dalla data di esecuzione indica una sola data valida. "
                    "Se chiedi il termine per il difensore, occorre verificare la notificazione dell’avviso.",
                    [], "calcolatore_dati_mancanti:custodia_cautelare",
                )
            valori = {"custodia_tipo_misura": misura.lastgroup, "custodia_data_esecuzione": date[0].isoformat()}
        elif tool == "compenso_a_tempo":
            from lex.strumenti.estrazione import normalizza

            dati_orari = _COMPENSO_ORARIO.fullmatch(normalizza(domanda).strip())
            valori = {
                "cat_tariffa_oraria": dati_orari["tariffa"].replace(",", "."),
                "cat_ore": dati_orari["ore"],
                "cat_minuti": dati_orari["minuti"],
                "cat_criterio": "ora_frazione_oltre_30",
                "cat_spese_generali_percent": dati_orari["spese"].replace(",", "."),
            }
        elif tool == "ctu":
            from lex.strumenti.estrazione import normalizza

            vacazioni = _VACAZIONI_CTU.fullmatch(normalizza(domanda).strip())
            valori = {
                "ctu_modalita": "vacazioni",
                "ctu_vacazioni": vacazioni["vacazioni"],
                "ctu_spese": "0",
                "ctu_cpa_perc": "0",
                "ctu_iva_perc": "0",
            }
        elif tool == "riparto_spese":
            from lex.risposte_certe import importo_nella_domanda

            riparto = _RIPARTO_MILLESIMI.fullmatch(domanda.strip())
            valori = {"rip_importo": importo_nella_domanda(domanda), "rip_criterio": "millesimi",
                      "rip_quote": riparto["quote"]}
        elif tool == "surroga":
            from lex.risposte_certe import importo_nella_domanda
            from lex.strumenti.estrazione import normalizza

            piano = _SURROGA_MENSILE.fullmatch(normalizza(domanda).strip())
            valori = {
                "sur_debito_residuo": importo_nella_domanda(domanda), "sur_anni_residui": piano["residui"],
                "sur_tan_attuale": piano["attuale"].replace(",", "."), "sur_tan_nuovo": piano["nuovo"].replace(",", "."),
                "sur_anni_nuovi": piano["anni"], "sur_rate_anno": "12",
            }
        elif tool == "prestazione_occasionale":
            from lex.strumenti.estrazione import importi, normalizza

            testo = normalizza(domanda)
            somme = importi(domanda)
            privato = re.search(r"\b(?:committente privato|non (?:e )?sostituto d.imposta)\b", testo)
            sostituto = re.search(r"\bcommittente (?:e )?sostituto d.imposta\b", testo)
            senza_rimborsi = re.search(r"\b(?:senza rimborsi|nessun rimborso|zero rimborsi)\b", testo)
            cita_rimborsi = re.search(r"\b(?:rimbors\w*|anticipazion\w*)\b", testo)
            if len(somme) != 1 or (not privato and not sostituto) or (cita_rimborsi and not senza_rimborsi):
                return RispostaCerta(
                    "Per il calcolo di base indica il compenso lordo in euro e se il committente "
                    "è sostituto d’imposta. Se sono previsti rimborsi, indica gli importi nel "
                    f"calcolatore ({_collegamento(tool)}).",
                    [], "calcolatore_dati_mancanti:prestazione_occasionale",
                )
            valori = {"occ_compenso": somme[0], "occ_sostituto": "0" if privato else "1"}
        elif tool == "imu":
            from lex.strumenti.estrazione import importi, normalizza

            testo = normalizza(domanda)
            categorie = re.findall(r"\ba/([1-9])\b", testo)
            rendita = importi(domanda)
            aliquote = re.findall(r"\baliquota(?: comunale)? (?:dell'|del )?(\d+(?:,\d+)?)\s*%", testo)
            quote = re.findall(r"\b(?:proprieta|possesso|quota) (?:al |del |di )?(\d+(?:,\d+)?)\s*%", testo)
            mesi = re.findall(r"\b(\d{1,2}) mesi\b", testo)
            if not all(len(voci) == 1 for voci in (categorie, rendita, aliquote, quote, mesi)) or re.search(
                r"\b(?:comodato|inagibil\w*|storico|canone concordato|agevolazion\w*|riduzion\w*)\b", testo,
            ):
                return RispostaCerta(
                    "Per il calcolo ordinario della seconda casa indica una categoria abitativa, la rendita catastale "
                    "in euro, l’aliquota comunale in percentuale, la quota di possesso e il numero di mesi. "
                    f"Per verificare le altre fattispecie apri lo strumento IMU ({_collegamento(tool)}).",
                    [], "calcolatore_dati_mancanti:imu",
                )
            valori = {
                "imu_gruppo": "a_non_a10", "imu_rendita": rendita[0],
                "imu_aliquota": aliquote[0].replace(",", "."), "imu_quota": quote[0].replace(",", "."),
                "imu_mesi": mesi[0], "imu_abitazione_principale": "0",
            }
        elif tool == "imposte_successione":
            from lex.strumenti.estrazione import importi, normalizza

            testo = normalizza(domanda)
            somme = importi(domanda)
            coniuge = re.search(r"\bconiuge (?:unic[oa] erede|beneficiari[oa])\b", testo)
            quota = re.search(r"\b(?:quota (?:netta|devoluta)|patrimonio netto)\b", testo)
            if (len(somme) != 1 or not coniuge or not quota or "senza immobili" not in testo
                    or re.search(r"\b(?:disabilita|handicap|donazion\w*|rinunci\w*)\b", testo)):
                return RispostaCerta(
                    "Per il calcolo servono la quota netta del singolo beneficiario, il rapporto con il defunto "
                    "e l’indicazione degli immobili o di eventuali franchigie speciali. "
                    f"Puoi compilare tutti i dati nello strumento ({_collegamento(tool)}).",
                    [], "calcolatore_dati_mancanti:imposte_successione",
                )
            valori = {"succ_quota": somme[0], "succ_rapporto": "coniuge_linea_retta", "succ_valore_immobili": "0"}
        elif tool == "danno_biologico":
            from lex.strumenti.estrazione import normalizza

            testo = normalizza(domanda)
            valori = estrai(domanda, campi).valori
            eta = re.findall(r"\b(?:persona di|eta di) (\d{1,3}) anni\b", testo)
            if len(eta) == 1:
                valori.setdefault("db_eta", eta[0])
            valori["db_ambito"] = "circolazione"
            punti = re.findall(r"\b(\d{1,3}) punti di invalidita permanente\b", testo)
            valori.pop("db_perc_ip", None)
            if len(punti) == 1:
                valori["db_perc_ip"] = punti[0]
            if not re.search(r"\b(?:data (?:del )?sinistro|sinistro del)\s*[:=]?\s*\d", testo):
                valori.pop("db_data_sinistro", None)
            parziale = re.search(r"\b(\d+) giorni di inabilita (?:temporanea )?parziale al (\d+)\s*%", testo)
            if parziale and parziale[2] in {"25", "50", "75"}:
                valori["db_giorni_itp"], valori["db_perc_itp"] = parziale.groups()
            elif "parziale" in testo:
                return RispostaCerta(
                    "Per l’inabilità parziale indica giorni e percentuale (25%, 50% o 75%), "
                    f"oppure usa il calcolatore ({_collegamento(tool)}).",
                    [], "calcolatore_dati_mancanti:danno_biologico",
                )
            if not {"db_eta", "db_perc_ip", "db_data_sinistro"} <= valori.keys():
                return RispostaCerta(
                    "Per calcolare il danno biologico RCA indica la data del sinistro, l’età alla data del "
                    f"sinistro e i punti di invalidità permanente ({_collegamento(tool)}).",
                    [], "calcolatore_dati_mancanti:danno_biologico",
                )
        elif tool == "canone_locazione":
            from lex.strumenti.estrazione import importi, normalizza, percentuali

            testo = normalizza(domanda)
            somme, aliquote = importi(domanda), percentuali(domanda)
            valori = estrai(domanda, campi).valori
            if len(somme) != 1 or len(aliquote) != 1 or not {
                "loc_anno_base", "loc_mese_base", "loc_anno_fine", "loc_mese_fine",
            } <= valori.keys() or "mensile" not in testo:
                return RispostaCerta(
                    "Per l’adeguamento indica il canone mensile in euro, la percentuale pattuita della "
                    f"variazione FOI e i due mesi con l’anno ({_collegamento(tool)}).",
                    [], "calcolatore_dati_mancanti:canone_locazione",
                )
            valori.update(loc_canone=somme[0], loc_perc_adeguamento=aliquote[0])
        elif tool == "usufrutto":
            from lex.strumenti.estrazione import importi, normalizza, percentuali

            testo = normalizza(domanda)
            somme, quote = importi(domanda), percentuali(domanda)
            eta = re.findall(r"\busufruttuari[oa] di (\d{1,3}) anni\b", testo)
            if len(somme) != 1 or len(eta) != 1 or len(quote) > 1 or (quote and "quota" not in testo):
                return RispostaCerta(
                    "Indica il valore della piena proprietà, l’età dell’usufruttuario e, se riguarda solo "
                    f"una parte dell’immobile, la quota percentuale ({_collegamento(tool)}).",
                    [], "calcolatore_dati_mancanti:usufrutto",
                )
            valori = {"usu_valore_piena": somme[0], "usu_eta": eta[0], "usu_quota_perc": quote[0] if quote else 100}
        elif tool == "uffici_competenti":
            from lex.strumenti.estrazione import normalizza

            testo = normalizza(domanda)
            comune = _UFFICIO_PER_COMUNE.search(testo)["comune"].strip()
            valori = {"comune": comune, "includi_speciali": "0"}
        elif tool == "termini_processuali":
            from lex.risposte_certe import analizza_date_domanda
            from lex.strumenti.estrazione import normalizza

            termine = _TERMINE_CIVILE_GIORNI.fullmatch(normalizza(domanda).strip())
            date, errori = analizza_date_domanda(domanda)
            if errori or len(date) != 1:
                return RispostaCerta("Indica una sola data iniziale valida.", [], "calcolatore_dati_mancanti:termini_processuali")
            valori = {"term_modello": "CIV_TERMINE_GIORNI", "term_data_evento": date[0].isoformat(),
                      "term_valore_personalizzato": termine["giorni"]}
        elif tool == "acconto_imposte":
            from lex.strumenti.estrazione import importi, normalizza

            testo = normalizza(domanda)
            somme = importi(domanda)
            non_isa = re.search(r"\bnon (?:soggetto )?isa\b", testo)
            isa = re.search(r"\b(?:soggetto isa|forfettari[oa])\b", testo)
            if len(somme) != 1 or "rigo differenza" not in testo or not (non_isa or isa):
                return RispostaCerta(
                    "Per l’acconto IRPEF indica l’importo del rigo differenza e se il contribuente "
                    f"rientra nel riparto ISA o forfettario ({_collegamento(tool)}).",
                    [], "calcolatore_dati_mancanti:acconto_imposte",
                )
            valori = {"acc_rigo_differenza": somme[0], "acc_imposta": "irpef", "acc_isa": "0" if non_isa else "1"}
        elif tool == "onorari_forensi":
            from lex.strumenti.estrazione import importi, normalizza

            somme = importi(domanda)
            testo = normalizza(domanda)
            if len(somme) != 1:
                return RispostaCerta("Indica il valore della causa in euro.", [], "calcolatore_dati_mancanti:onorari_forensi")
            valori = {"onorari_valore": somme[0], "onorari_materia": "CIVILE_COGN", "onorari_grado": "GIUDICE_DI_PACE",
                      "onorari_complessita": "media",
                      "onorari_includi_spese_generali": "0" if "senza spese generali" in testo else "1"}
        elif tool == "prescrizione_penale":
            from lex.risposte_certe import analizza_date_domanda
            from lex.strumenti.estrazione import normalizza

            testo = normalizza(domanda)
            date, errori = analizza_date_domanda(domanda)
            pena = re.search(r"\b(delitto|contravvenzione) con (?:pena massima|massimo edittale) di ([1-9]\d?) anni\b", testo)
            if (not pena or errori or len(date) != 1
                    or not re.search(r"\bsenza sospensioni (?:o|e) interruzioni\b", testo)
                    or re.search(r"\b(?:raddoppi\w*|sentenz\w*|ergastolo|aggravat\w*|recidiv\w*)\b", testo)):
                return RispostaCerta(
                    "Per una simulazione con pena temporanea indica tipo di reato, massimo edittale, "
                    "data di consumazione e se ci sono sospensioni o interruzioni. Per i regimi speciali "
                    f"o le date delle sentenze usa i campi dedicati ({_collegamento(tool)}).",
                    [], "calcolatore_dati_mancanti:prescrizione_penale",
                )
            valori = {"presc_data_fatto": date[0].isoformat(), "presc_massimo_edittale_anni": pena[2],
                      "presc_ergastolo": "0", "presc_contravvenzione": "1" if pena[1] == "contravvenzione" else "0",
                      "presc_raddoppio": "0", "presc_giorni_sospensione": "0", "presc_coeff_interruzione": "1"}
        elif tool == "categorie_catastali":
            from lex.strumenti.estrazione import normalizza

            gruppo = _CATEGORIE_CATASTALI_GRUPPO.search(normalizza(domanda))[1].upper()
            valori = {"catcat_gruppo": gruppo}
        elif tool == "rateazione_imposte":
            from lex.strumenti.estrazione import importi, normalizza

            testo = normalizza(domanda)
            somme = importi(domanda)
            rate = re.search(r"\bin ([2-7]) rate\b", testo)
            prima = re.search(r"\bprima rata (?:al|il) 30 giugno\b", testo)
            if len(somme) != 1 or not rate or not prima:
                return RispostaCerta(
                    "Per il piano ordinario indica l’importo, da 2 a 7 rate e se la prima scade il "
                    f"30 giugno. Per scadenze diverse verifica il calendario applicabile ({_collegamento(tool)}).",
                    [], "calcolatore_dati_mancanti:rateazione_imposte",
                )
            valori = {"rate_importo": somme[0], "rate_numero": rate[1]}
        elif tool == "patrocinio_spese_stato":
            from lex.risposte_certe import analizza_date_domanda
            from lex.strumenti.estrazione import importi, normalizza

            testo = normalizza(domanda)
            somme = importi(domanda)
            date, errori = analizza_date_domanda(domanda)
            processo = re.search(r"\b(?:processo|materia) (civile|penale)\b", testo)
            if len(somme) != 1 or len(date) != 1 or errori or not processo or "senza familiari conviventi" not in testo:
                return RispostaCerta(
                    "Per simulare il requisito reddituale indica il reddito imponibile, la data di "
                    "riferimento, il tipo di processo e se ci sono familiari conviventi. Se ci sono, "
                    f"verifica i loro redditi e le eccezioni nel calcolatore ({_collegamento(tool)}).",
                    [], "calcolatore_dati_mancanti:patrocinio_spese_stato",
                )
            valori = {"pat_processo": processo[1], "pat_reddito_richiedente": somme[0],
                      "pat_redditi_conviventi": "0", "pat_familiari_conviventi": "0",
                      "pat_data_riferimento": date[0].isoformat()}
        elif tool == "taeg":
            from lex.risposte_certe import importo_nella_domanda
            from lex.strumenti.estrazione import normalizza

            piano = _TAEG_SENZA_SPESE.fullmatch(normalizza(domanda).strip())
            anni = 1 if piano["anni"] in {"un", "uno"} else int(piano["anni"])
            if int(piano["rate"]) != anni * 12:
                return RispostaCerta("Durata e numero di rate mensili non coincidono. Quale dato devo usare?",
                                    [], "calcolatore_dati_mancanti:taeg")
            valori = {"taeg_capitale": importo_nella_domanda(domanda), "taeg_tan": piano["tan"].replace(",", "."),
                      "taeg_durata_anni": anni, "taeg_rate_anno": 12, "taeg_spese_iniziali": 0,
                      "taeg_spese_rata": 0, "taeg_spese_annue": 0}
        elif tool == "tfr":
            from lex.risposte_certe import importo_nella_domanda

            valori = {"tfr_anni_servizio": 1, "tfr_retribuzione_annua": importo_nella_domanda(domanda)}
        elif tool == "pignoramento":
            from lex.risposte_certe import importo_nella_domanda

            valori = {"pig_tipo_reddito": "stipendio", "pig_tipo_credito": "ordinario",
                      "pig_importo_netto": importo_nella_domanda(domanda)}
        else:
            valori = campi_espliciti(tool, domanda)
        if tool == "garanzia_vizi_vendita" and "gv_regime" not in valori:
            return RispostaCerta(
                "La vendita è tra privati o imprese, oppure un consumatore ha acquistato da un professionista? "
                f"Il regime cambia i termini ({_collegamento(tool)}).",
                [], f"calcolatore_dati_mancanti:{tool}",
            )
        dati = DatiEstratti(valori=valori)
        if tool == "usufrutto" and not quote:
            dati.ipotesi.append("Intera proprietà")
        if tool == "prescrizione_penale":
            dati.ipotesi.append("Simulazione del termine base, senza raddoppio e senza sentenza di primo grado")
        if tool == "imposte_successione":
            dati.ipotesi.append("Franchigia ordinaria per il coniuge")
        if tool == "prestazione_occasionale" and not senza_rimborsi:
            dati.ipotesi.append("Nessun rimborso o anticipazione indicato")
    else:
        dati = estrai(domanda, campi)
    if dati.incerte:
        # Regime non indicato o indicato in due modi: si chiede, non si calcola con la prima opzione del modulo.
        _nome, etichetta, opzioni = dati.incerte[0]
        return RispostaCerta(
            f"Per il calcolo «{titolo}» devo sapere quale {etichetta.lower()} applicare: "
            + "; ".join(opzioni) + ". Il risultato cambia con il regime: indicalo e rifaccio il calcolo "
            f"(oppure compila il calcolatore: {_collegamento(tool)}).",
            [], f"calcolatore_dati_mancanti:{tool}",
        )
    if tool == "reversibilita":
        if not nuovo and ("mensile" in testo_calcolo or "rev_reddito_beneficiario" not in dati.valori):
            return RispostaCerta(
                "Per calcolare la reversibilità indica la pensione lorda annua del defunto, "
                "quali superstiti hanno diritto e il reddito annuo del beneficiario. "
                f"Puoi anche compilare il calcolatore ({_collegamento(tool)}).",
                [], "calcolatore_dati_mancanti:reversibilita",
            )
        if nuovo and caso and caso["periodo"] == "mensile":
            dati.ipotesi.append("Pensione mensile del defunto corrisposta per 13 mensilità")
    if tool == "quote_riserva" and nuovo:
        dati.ipotesi.append("La massa indicata include già il calcolo di debiti e donazioni")
    if tool == "prescrizione_penale" and not nuovo:
        return RispostaCerta(
            "Indica distintamente il massimo edittale, il tipo di reato, la data del fatto e gli eventi "
            f"che incidono sul termine, oppure completa il calcolatore ({_collegamento(tool)}).",
            [], "calcolatore_dati_mancanti:prescrizione_penale",
        )
    if tool in {"regime_forfettario", "fattura_agente", "rivalutazione_media"}:
        from lex.strumenti.estrazione import importi

        somme = importi(domanda)
        if tool == "regime_forfettario":
            ricavi = re.search(r"([\d.,]+) euro di (?:ricavi|compensi)", testo_calcolo)
            contributi = re.search(r"([\d.,]+) euro di contributi previdenziali", testo_calcolo)
            if ricavi and contributi and len(somme) == 2 and importi(ricavi[0]) and importi(contributi[0]):
                dati.valori["forf_ricavi"] = importi(ricavi[0])[0]
                dati.valori["forf_contributi"] = importi(contributi[0])[0]
            elif len(somme) > 1 or ("contribut" in testo_calcolo and "senza contribut" not in testo_calcolo):
                return RispostaCerta(
                    "Indica separatamente i ricavi o compensi incassati e i contributi previdenziali versati, entrambi in euro.",
                    [], "calcolatore_dati_mancanti:regime_forfettario",
                )
        elif tool == "fattura_agente" and len(somme) == 1 and "provvigioni" in testo_calcolo:
            dati.valori["age_provvigioni"] = somme[0]
        elif tool == "rivalutazione_media":
            anni = re.search(r"\bdall[ae] (?:media )?([12]\d{3}) all[ae] (?:media )?([12]\d{3})\b", testo_calcolo)
            if anni:
                dati.valori["rivm_anno_base"], dati.valori["rivm_anno_target"] = anni.groups()

    if tool == "impugnazione_licenziamento" and re.fullmatch(
        r"entro quando devo impugnare (?:un |il )?licenziamento comunicato per iscritto il "
        r"\d{1,2}/\d{1,2}/\d{4}[.?!]?", testo_calcolo,
    ):
        from lex.risposte_certe import date_nella_domanda

        giorni = date_nella_domanda(domanda)
        if len(giorni) == 1:
            dati.valori["lic_imp_data_comunicazione"] = giorni[0].isoformat()
            dati.ipotesi.append("La data indicata coincide con la ricezione della comunicazione scritta")
    if tool == "indennita_licenziamento" and not nuovo:
        anzianita = re.search(r"\b(\d+) anni di (?:anzianita|servizio)\b", testo_calcolo)
        if anzianita:
            dati.valori["lic_anni_servizio"] = anzianita[1]
        if dati.valori.get("lic_regime") != "preavviso":
            return RispostaCerta(
                "Per stimare l'indennità occorre distinguere causa del licenziamento, tipo di tutela, "
                f"dimensione del datore e data di assunzione. Dettagli nello strumento ({_collegamento(tool)}).",
                [], "calcolatore_dati_mancanti:indennita_licenziamento",
            )
    if tool == "nota_credito":
        for segmento in domanda.split(";")[1:]:
            etichetta, separatore, valore = segmento.partition(":")
            if not separatore or not valore.strip():
                continue
            campo = next((
                c for c in campi
                if c.get("type") == "text" and c.get("label", "").casefold() == etichetta.strip().casefold()
            ), None)
            if campo is not None:
                dati.valori[campo["name"]] = valore.strip().rstrip(".")
    if tool == "lite_temeraria" and not nuovo and re.search(r"\bdann[oi]\b", testo_calcolo):
        return RispostaCerta(
            "Per valutare i danni dei commi 1 e 2 servono le singole voci, il relativo importo, "
            f"la prova e il nesso con la condotta. Puoi inserirli nel calcolatore ({_collegamento(tool)}).",
            [], "calcolatore_dati_mancanti:lite_temeraria",
        )

    if tool == "ravvedimento_operoso":
        from lex.strumenti.estrazione import importi

        somme = importi(domanda)
        if len(somme) == 1 and re.search(r"\bversamento\b", testo_calcolo):
            dati.valori["rav_imposta"] = somme[0]
    if tool == "capitalizzazione_rendita":
        anni = re.findall(r"\b([1-9]\d?) anni di perdita\b", testo_calcolo)
        eta = re.findall(r"\b(?:uomo|donna) di (\d{1,3}) anni\b", testo_calcolo)
        if len(eta) == 1:
            dati.valori["cr_eta"] = eta[0]
        if len(anni) == 1:
            dati.valori["cr_anni"] = anni[0]
        if re.search(r"\btasso\b", testo_calcolo):
            return RispostaCerta(
                "Il calcolatore risarcitorio usa coefficienti attuariali, non un tasso scelto nella domanda. "
                f"Per usarlo indica età, sesso, reddito annuo perso e durata ({_collegamento(tool)}).",
                [], "calcolatore_dati_mancanti:capitalizzazione_rendita",
            )

    if tool == "interessi_acconti":
        from lex.risposte_certe import date_nella_domanda
        from lex.strumenti.estrazione import normalizza

        testo = normalizza(domanda)
        # Each payment clause must supply its own amount and date.
        pagamenti = re.split(r"\bacconto\b", testo)
        righe = []
        for pagamento in pagamenti[1:]:
            importi = re.findall(r"(?<![\d.,])(\d[\d.,]*)\s*(?:euro|€)", pagamento)
            date = date_nella_domanda(pagamento)
            if len(importi) == len(date) == 1:
                importo = importi[0].replace(".", "")
                righe.append(f"{date[0].isoformat()} {importo}")
        date_periodo = date_nella_domanda(pagamenti[0])
        if righe and len(righe) == len(pagamenti) - 1 and len(date_periodo) == 2:
            dati.valori["acc_data_inizio"], dati.valori["acc_data_fine"] = (
                giorno.isoformat() for giorno in date_periodo
            )
            dati.valori["acc_acconti"] = "\n".join(righe)
        elif len(pagamenti) > 1 or not re.search(r"\bsenza acconti\b", testo):
            return RispostaCerta(
                "Indica per ogni acconto l'importo in euro e la data di pagamento, "
                "oppure specifica «senza acconti».",
                [], "calcolatore_dati_mancanti:interessi_acconti",
            )
    if tool == "rendimento_bot":
        from lex.strumenti.estrazione import normalizza

        testo = normalizza(domanda)
        prezzo = re.search(r"\bprezzo (\d+(?:,\d+)?) per 100 (?:di )?nominale\b", testo)
        nominale = re.search(r"\bnominale (\d[\d.,]*) euro\b", testo)
        if prezzo and nominale:
            dati.valori["bot_prezzo"] = prezzo[1].replace(",", ".")
            dati.valori["bot_nominale"] = nominale[1].replace(".", "").replace(",", ".")
            if re.search(r"\b(?:zero commissioni|senza commissioni)\b", testo):
                dati.valori["bot_commissioni"] = "0"
    if tool == "piano_ammortamento":
        from lex.strumenti.estrazione import normalizza

        testo = normalizza(domanda)
        durata = re.search(r"\b(?:in|per|durata di) (un|uno|\d+) ann[oi]\b", testo)
        if durata is None:
            return RispostaCerta(
                "Indica la durata del piano in anni per calcolare le rate.",
                [], "calcolatore_dati_mancanti:piano_ammortamento",
            )
        dati.valori["amm_durata_anni"] = "1" if durata[1] in {"un", "uno"} else durata[1]
        if "rate mensili" in testo:
            dati.valori["amm_rate_anno"] = "12"
            dati.ipotesi = [i for i in dati.ipotesi if not i.startswith("Rate per anno:")]
    try:
        risultato = getattr(gestore, TOOL_METHODS[tool])(dict(dati.valori))
        if nuovo and tool == "tabella_tassi":
            anno = richiesta_tabella["anno"]
            righe = [
                riga for chiave in ("tassi_legali", "tassi_moratori") for riga in risultato[chiave]
                if riga["dal"][:4] <= anno <= riga["al"][:4]
            ]
            if not righe:
                raise ValueError(f"Nessun tasso disponibile per il {anno}.")
            risultato = {"righe": righe, "sources": [riga["fonte"] for riga in righe]}
        if nuovo and tool == "tabella_istat":
            mese = _MESI_ISTAT.index(richiesta_tabella["mese"]) + 1
            anno = int(richiesta_tabella["anno"])
            righe = [riga for riga in risultato["righe"] if riga["anno"] == anno and riga["mese"] == mese]
            if not righe:
                raise ValueError("Il mese richiesto non è disponibile nella tabella FOI.")
            for riga in righe:
                riga["base"] = f'{riga["base"]} = 100'
                riga["variazione_annua_percent"] = riga.pop("variazione_annua")
            risultato = {"tipo": "FOI", "righe": righe, "notes": risultato["notes"]}
        if nuovo and tool == "percentuali" and sconto and "quota" in risultato:
            risultato["importo_da_pagare"] = round(dati.valori["perc_base"] - risultato["quota"], 2)
    except ValueError as exc:
        etichette = ", ".join(str(c.get("label") or c["name"]) for c in campi if c["name"] not in dati.valori)
        return RispostaCerta(
            f"Per il calcolo «{titolo}» mi manca un dato: {exc}"
            + (f"\nDati che posso usare: {etichette}." if etichette else "")
            + f"\nPuoi scriverli qui o compilarli in Strumenti legali ({_collegamento(tool)}).",
            [], f"calcolatore_dati_mancanti:{tool}",
        )
    except Exception:
        return None
    if not isinstance(risultato, dict):
        return None
    if tool == "categorie_catastali":
        # Il gruppo può avere più di sei voci: conserva l’intero elenco del gruppo.
        righe_dettaglio = 15
        risultato = {("numero_categorie" if k == "totale" else k): v for k, v in risultato.items()}
    else:
        righe_dettaglio = 6
    if tool == "uffici_competenti":
        dettagli = [
            {k: ufficio[k] for k in ("name", "address", "city", "pec", "email") if ufficio.get(k)}
            for ufficio in risultato.get("offices", [])
        ]
        fonte = risultato.get("source")
        risultato = {**risultato, "offices": dettagli, "sources": [fonte] if isinstance(fonte, dict) else []}
    scheda = risultato.get("scheda_di_calcolo") if isinstance(risultato.get("scheda_di_calcolo"), dict) else None
    if scheda is not None:
        # Stima motivata: conti sui dati e sulle ipotesi, non un importo stabilito dalla legge.
        righe = [f"**{titolo}** — stima motivata del software (metodo {scheda.get('metodo', '')}, versione "
                 f"{scheda.get('versione', '')}): conti sui dati e sulle ipotesi dichiarate, non un importo stabilito dalla legge.", ""]
    else:
        righe = [f"**{titolo}** — calcolo del software con le tabelle normative vigenti:", ""]
    righe += presentazione.righe_sintetiche(risultato)
    dettaglio = presentazione.tabella_dettaglio(risultato, massimo=righe_dettaglio)
    if dettaglio:
        righe += ["", *dettaglio]
    da_completare = [str(v) for v in (scheda or {}).get("da_completare") or []]
    if da_completare:
        righe += ["", "Da completare prima di una proposta:", *[f"- {v}" for v in da_completare[:6]]]
    if dati.ipotesi:
        righe += ["", "Ho considerato (correggimi se diverso): " + "; ".join(dati.ipotesi) + "."]
    note = presentazione.testi(risultato, "notes")[:4]
    avvertenze = presentazione.testi(risultato, "warnings")[:4]
    if note:
        righe += ["", "Note:", *[f"- {n}" for n in note]]
    if avvertenze:
        righe += ["", "Avvertenze:", *[f"- {a}" for a in avvertenze]]
    righe += ["", f"Dettaglio e modifica dei dati: Strumenti legali ({_collegamento(tool)})."]
    return RispostaCerta("\n".join(righe), presentazione.fonti(risultato), f"calcolatore:{tool}")


__all__ = ["risposta_calcolatore"]
