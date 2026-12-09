"""Risposte certe di Lex: calcoli che hanno una sola risposta giusta.

Termini processuali e contributo unificato non si chiedono a un modello
linguistico: si calcolano con i motori di IUSENTRA, che applicano la norma
(art. 155 c.p.c., sospensione feriale L. 742/1969, festività nazionali,
scaglioni dell'art. 13 D.P.R. 115/2002). Qui Lex riconosce la domanda, estrae
date e importi scritti dall'avvocato e risponde con il calcolo e la sua base
normativa. Se manca un dato necessario lo chiede, invece di supporlo.

Il testo di un articolo di codice o di legge e una sentenza precisa si leggono
dagli archivi ufficiali locali (``lex/testi_ufficiali.py``).

Le domande non riconosciute con certezza tornano al percorso ordinario di Lex.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from lex.testi_ufficiali import collegamento_normattiva

_MESI = {
    "gennaio": 1, "febbraio": 2, "marzo": 3, "aprile": 4, "maggio": 5, "giugno": 6,
    "luglio": 7, "agosto": 8, "settembre": 9, "ottobre": 10, "novembre": 11, "dicembre": 12,
}
_DATA_NUMERICA = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\b")
_DATA_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DATA_SPAZIATA = re.compile(r"\b(\d{1,2})[ \t]+(\d{1,2})[ \t]+(\d{2}|\d{4})\b")
_DATA_LETTERE = re.compile(r"\b(\d{1,2})(?:°|º)?\s+(" + "|".join(_MESI) + r")\s+(\d{4})\b")
_IMPORTO = re.compile(r"(?:€|euro)\s*(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:,\d{1,2})?)|(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:,\d{1,2})?)\s*(?:€|euro)")


@dataclass
class RispostaCerta:
    testo: str
    fonti: list[dict[str, str]] = field(default_factory=list)
    tipo: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"answer": self.testo, "sources": list(self.fonti), "kind": self.tipo, "deterministic": True}


def _norm(testo: str) -> str:
    base = unicodedata.normalize("NFKD", str(testo or "").lower())
    return "".join(c for c in base if not unicodedata.combining(c))


def analizza_date_domanda(testo: str) -> tuple[list[date], list[str]]:
    """Date esplicite e valori impossibili, senza assumere un periodo diverso."""
    trovate: list[tuple[int, date]] = []
    errori: list[str] = []
    t = _norm(testo)
    for m in _DATA_LETTERE.finditer(t):
        try:
            trovate.append((m.start(), date(int(m.group(3)), _MESI[m.group(2)], int(m.group(1)))))
        except ValueError:
            errori.append(m.group())
    for m in _DATA_ISO.finditer(t):
        try:
            trovate.append((m.start(), date(int(m.group(1)), int(m.group(2)), int(m.group(3)))))
        except ValueError:
            errori.append(m.group())
    for m in list(_DATA_NUMERICA.finditer(t)) + list(_DATA_SPAZIATA.finditer(t)):
        if len(m.group(3)) not in {2, 4}:
            errori.append(m.group())
            continue
        anno = int(m.group(3))
        anno = anno + 2000 if anno < 100 else anno
        try:
            trovate.append((m.start(), date(anno, int(m.group(2)), int(m.group(1)))))
        except ValueError:
            errori.append(m.group())
    return [d for _, d in sorted(trovate, key=lambda x: x[0])], errori


def date_nella_domanda(testo: str) -> list[date]:
    return analizza_date_domanda(testo)[0]


def importo_nella_domanda(testo: str) -> float | None:
    m = _IMPORTO.search(_norm(testo))
    if not m:
        return None
    grezzo = (m.group(1) or m.group(2) or "").replace(".", "").replace(",", ".")
    try:
        return float(grezzo)
    except ValueError:
        return None


def _it(d: date) -> str:
    giorni = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]
    return f"{giorni[d.weekday()]} {d.strftime('%d/%m/%Y')}"


def _euro(valore: float) -> str:
    testo = f"{valore:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"€ {testo}"


def _calcola(codice: str, dal: date) -> dict[str, Any]:
    from pct.termini_processuali import DEFAULT_TEMPLATES, ItalianDeadlineCalculator

    modello = next(t for t in DEFAULT_TEMPLATES if t.code == codice)
    return ItalianDeadlineCalculator().calculate_template(dal, modello)


_FONTI_TERMINI = [
    {"title": "Art. 155 c.p.c. — computo dei termini", "url": collegamento_normattiva("urn:nir:stato:regio.decreto:1940-10-28;1443", "155")},
    {"title": "L. 7 ottobre 1969, n. 742 — sospensione feriale", "url": "https://www.normattiva.it/eli/id/1969/11/06/069U0742/CONSOLIDATED"},
]
_AVVERTENZA_TERMINI = (
    "Calcolo del motore dei termini di IUSENTRA: esclude il giorno iniziale, sospende dal 1° al 31 agosto "
    "(L. 742/1969) e proroga al primo giorno non festivo (art. 155 c.p.c.). Verifica che la data di partenza "
    "sia quella giusta per il tuo caso."
)


def chiede_scadenze_memorie(testo: str) -> bool:
    testo = _norm(testo)
    return bool(re.search(r"171[\s-]*ter|memorie integrative", testo) and
                re.search(r"scadenz|scadono|scade|entro quando|calcola|quali sono i termini", testo))


def _risposta_171_ter(testo: str, _date: list[date]) -> RispostaCerta | None:
    if not re.search(r"171[\s-]*ter|memorie integrative", testo):
        return None
    from lex.harness.fattispecie.materia_civile_cautelare import data_memoria, udienza_memorie

    udienza, differita = udienza_memorie(testo)
    if udienza is None:
        return RispostaCerta(
            "Per calcolare le memorie integrative dell'art. 171-ter c.p.c. mi serve la data dell'udienza di prima "
            "comparizione (es. «udienza del 20/01/2027»). Le memorie si depositano almeno 40, 20 e 10 giorni prima "
            "dell'udienza (computo a ritroso).",
            _FONTI_TERMINI, "termini_171_ter",
        )
    righe = [f"Udienza di prima comparizione: {_it(udienza)}.", ""]
    for numero, contenuto in (
        (1, "domande ed eccezioni conseguenti alla riconvenzionale o alle eccezioni altrui; precisazione o modifica delle domande"),
        (2, "replica alle domande ed eccezioni nuove; mezzi di prova e produzioni documentali"),
        (3, "replica alle eccezioni nuove e prova contraria"),
    ):
        righe.append(f"- Memoria n. {numero}: {data_memoria(numero, udienza)} ({contenuto}).")
    if differita:
        righe.append("Per verificare la tempestività della costituzione occorrono la citazione e la data originaria.")
    righe.extend([
        "",
        "Base normativa: art. 171-ter c.p.c. (40, 20 e 10 giorni a ritroso dall'udienza).",
        "Per il calcolo a ritroso, la scadenza festiva o di sabato è anticipata al giorno lavorativo precedente.",
    ])
    return RispostaCerta("\n".join(righe), _FONTI_TERMINI + [{"title": "Art. 171-ter c.p.c.", "url": collegamento_normattiva("urn:nir:stato:regio.decreto:1940-10-28;1443", "171ter")}], "termini_171_ter")


def _risposta_impugnazione(testo: str, date_: list[date]) -> RispostaCerta | None:
    if re.search(r"penal|tar\b|consiglio di stato|tributar|lavoro|amministrativ|\bcontroricors\w*", testo):
        return None
    cassazione = bool(re.search(r"cassazione", testo)) and bool(re.search(r"ricorr|ricorso|impugn|termine|entro", testo))
    appello = bool(re.search(r"\bappell", testo))
    if not (cassazione or appello):
        return None
    if not re.search(r"termin|entro|quando|scad|quanto tempo|giorni", testo):
        return None
    per_nome = "per il ricorso per cassazione" if cassazione else "per l'appello"
    breve = "CIV_CASSAZIONE_BREVE" if cassazione else "CIV_APPELLO_BREVE"
    giorni = 60 if cassazione else 30
    # «non è stata notificata» (testo senza accenti: «non e stata notificata») non è una notificazione.
    notificata = bool(re.search(r"notificat", testo)) and not re.search(r"\bnon (?:e |e' )?(?:stata |stato )?notificat", testo)
    pubblicata = bool(re.search(r"pubblicat|depositat", testo)) and not notificata
    if not date_:
        return RispostaCerta(
            f"Termine {per_nome} (sentenza civile): {giorni} giorni dalla notificazione della sentenza (termine breve, "
            "art. 325 c.p.c.); se la sentenza non è notificata, sei mesi dalla pubblicazione (termine lungo, art. 327 c.p.c.). "
            "Indicami la data di notificazione o di pubblicazione e calcolo la scadenza.",
            _FONTI_TERMINI, "termini_impugnazione",
        )
    if len(date_) != 1 or not (notificata or pubblicata):
        return RispostaCerta(
            "Quale data indica la notificazione della sentenza? Se la sentenza non è stata notificata, "
            "indicami la data di pubblicazione. Il termine cambia a seconda dell'evento.",
            _FONTI_TERMINI, "impugnazione_data_da_chiarire",
        )
    dal = date_[0]
    if pubblicata:
        from pct.termini_processuali import ItalianDeadlineCalculator

        esito = ItalianDeadlineCalculator().calculate(dal, 6, period_type="months", suspend_august=True, template_code="CIV_LUNGO_327", reference_law="Art. 327 c.p.c.")
        righe = [
            f"Sentenza pubblicata il {_it(dal)}, non notificata: termine lungo di sei mesi (art. 327 c.p.c.).",
            f"Scadenza {per_nome}: **{_it(date.fromisoformat(esito['deadline']))}**.",
            f"Se la sentenza viene notificata prima, decorre il termine breve di {giorni} giorni (art. 325 c.p.c.).",
        ]
    else:
        esito = _calcola(breve, dal)
        righe = [
            f"Sentenza notificata il {_it(dal)}: termine breve di {giorni} giorni (art. 325 c.p.c.).",
            f"Scadenza {per_nome}: **{_it(date.fromisoformat(esito['deadline']))}**.",
            "Resta comunque fermo il termine lungo di sei mesi dalla pubblicazione (art. 327 c.p.c.), se scade prima.",
        ]
    righe.extend(["", _AVVERTENZA_TERMINI])
    return RispostaCerta("\n".join(righe), _FONTI_TERMINI, "termini_impugnazione")


def risposta_termine_opposizione(testo: str) -> RispostaCerta | None:
    from lex.harness.fattispecie.monitorio import (
        area_residenza_opposizione, chiede_costituzione_monitoria, chiede_termine_decreto_non_identificato,
        chiede_termine_opposizione,
        esito_fase_monitoria, opposizione_gia_introdotta,
        parametri_opposizione, testo_giudizio_opposizione,
    )

    esito_fase = esito_fase_monitoria(testo)
    if esito_fase is not None:
        risposta, articolo = esito_fase
        fonti = [{"title": f"Art. {articolo} c.p.c.", "url": collegamento_normattiva(
            "urn:nir:stato:regio.decreto:1940-10-28;1443", articolo,
        )}] if articolo else []
        return RispostaCerta(risposta, fonti, "effetti_fase_monitoria")
    richiesta_termine = chiede_termine_opposizione(testo)
    costituzione = chiede_costituzione_monitoria(testo)
    if opposizione_gia_introdotta(testo):
        fonte = {"title": "Art. 645 c.p.c.", "url": collegamento_normattiva(
            "urn:nir:stato:regio.decreto:1940-10-28;1443", "645",
        )}
        risposta = testo_giudizio_opposizione(testo)
        fonte_costituzione = {"title": "Art. 166 c.p.c.", "url": collegamento_normattiva(
            "urn:nir:stato:regio.decreto:1940-10-28;1443", "166",
        )}
        fonti = [fonte, fonte_costituzione] if "art. 166" in risposta else [fonte]
        return RispostaCerta(risposta, fonti, "giudizio_opposizione_pendente")
    if costituzione:
        return RispostaCerta(
            "Per individuare il termine di costituzione, conferma se l'opposizione a decreto ingiuntivo è già stata introdotta, "
            "quale parte assisti e il rito indicato nell'atto.",
            [], "costituzione_monitoria_fase_da_verificare",
        )
    if not richiesta_termine:
        if chiede_termine_decreto_non_identificato(testo):
            return RispostaCerta(
                "Per individuare la scadenza, indica che tipo di decreto hai ricevuto, la data della notifica "
                "e la clausola dell'atto che fissa il termine.",
                [], "termine_decreto_da_identificare",
            )
        return None
    regole = parametri_opposizione()
    if regole is None:
        return RispostaCerta(
            "Il termine non è calcolabile perché l'art. 641 c.p.c. non è verificabile nell'archivio locale.",
            [], "termini_opposizione_di",
        )
    area = area_residenza_opposizione(testo)
    etichette = {"italia": "Italia", "ue": "altro Stato UE", "extra_ue": "Stato extra UE"}
    regimi = ", ".join(
        f"{regole[zona][0]} giorni ({etichette[zona]})" for zona in ([area] if area else regole)
    )
    base = (
        f"Termini ordinari dalla notificazione in base alla residenza dell'intimato (art. 641 c.p.c.): {regimi}. "
        "Verifica il termine fissato nel decreto."
    )
    from lex.harness.comprensione import comprendi
    from lex.harness.fatti import leggi_fatti
    from lex.harness.fattispecie.monitorio import aggiungi_scadenza_opposizione
    from lex.harness.modello import Analisi

    fatti = leggi_fatti(testo)
    analisi = Analisi("opposizione_decreto_ingiuntivo", "monitorio")
    aggiungi_scadenza_opposizione(analisi, comprendi(testo), fatti)
    dettaglio = (
        [punto.testo for punto in analisi.termini]
        or ["Per il calcolo servono: " + "; ".join(analisi.dati_mancanti) + "."]
    )
    fonte = {"title": "Art. 641 c.p.c.", "url": collegamento_normattiva(
        "urn:nir:stato:regio.decreto:1940-10-28;1443", "641",
    )}
    computo = (
        "Il calcolo parte dalla notifica perfezionata per il destinatario. "
        "La sospensione feriale si applica quando prevista per la causa."
    )
    return RispostaCerta("\n\n".join([*dettaglio, base, computo]),
                         [fonte, *_FONTI_TERMINI], "termini_opposizione_di")


_FONTE_CU_REDDITO = {
    "title": "D.P.R. 115/2002, artt. 9 e 76",
    "url": "https://www.normattiva.it/eli/id/2002/06/15/002G0139/CONSOLIDATED",
}
_CU_LAVORO = re.compile(r"\b(?:lavoro|pubblic[oa] impiego|previdenz\w*|assistenza obbligatoria)\b")
_CU_VALORE = (
    r"\b(?:valore(?: (?:della causa|della controversia|in lite))?|"
    r"causa (?:vale|di valore)|domanda (?:vale|di valore))\b"
)
_IMPORTO_ETICHETTATO = re.compile(
    r"(?:€|euro|eur)?\s*(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:,\d{1,2})?)"
    r"(?:\s*(mila|mille|k|milion[ei])\b)?(?:\s*(?:eur(?:o)?\b|€))?(?![\w,]|\.\d)"
)
_SCALA_IMPORTO = {"mila": 1000, "mille": 1000, "k": 1000, "milione": 1000000, "milioni": 1000000}

_CU_REDDITO = (
    r"\breddito(?: (?:personale|imponibile|irpef|annuo|annuale)){0,3}\b"
    r"(?:\s+(?:risultante )?dall ultima dichiarazione)?"
)


def _importo_con_etichetta(testo: str, etichetta: str) -> float | None:
    valori = {
        float(m.group(1).replace(".", "").replace(",", ".")) * _SCALA_IMPORTO.get(m.group(2), 1)
        for campo in re.finditer(etichetta + r"\s*[:=]?\s*(?:(?:e pari a|pari a|di|e)\s+)?", testo)
        if (m := _IMPORTO_ETICHETTATO.match(testo, campo.end())) is not None
    }
    return next(iter(valori)) if len(valori) == 1 else None


def _contributo_lavoro(testo: str, strumenti: Callable[[], Any] | None) -> str:
    """Verifica l'esenzione prima di usare il valore della causa per lo scaglione."""
    reddito = _importo_con_etichetta(testo.replace("'", " ").replace("’", " "), _CU_REDDITO)
    if reddito is None:
        return ("Per verificare l'esenzione indica il reddito imponibile rilevante dell'ultima dichiarazione. "
                "È un dato distinto dal valore della causa. L'art. 9, comma 1-bis, confronta il reddito con "
                "tre volte il limite dell'art. 76 del D.P.R. 115/2002.")
    gestore = (strumenti or _gestore_strumenti)()
    tabella = gestore.verifica_patrocinio_spese_stato({
        "pat_processo": "civile",
        "pat_reddito_richiedente": reddito,
        "pat_solo_reddito_personale": True,
        "pat_data_riferimento": date.today().isoformat(),
    })
    limite = round(3 * tabella["limite_base"], 2)
    if reddito <= limite:
        return (f"Con il reddito imponibile indicato di {_euro(reddito)}, il contributo unificato "
                f"è **€ 0,00** per esenzione reddituale: il reddito non supera la soglia attuale "
                f"di {_euro(limite)} (art. 9, comma 1-bis, D.P.R. 115/2002).")
    return ""


def distinzione_rinvio_ue(domanda: str) -> RispostaCerta | None:
    testo = _norm(domanda)
    if not all(re.search(pattern, testo) for pattern in (
        r"\b(?:cg(u|c)e|tfue)\b|corte di giustizia (?:dell.unione|ue)",
        r"\bvalidita\b|\binvalid\w+\b",
        r"\binterpretazion\w*\b",
        r"\b(?:rinvio pregiudiziale|giudice nazionale|giudice civile|ultimo grado|ultima istanza)\b",
    )) or re.search(r"bozza|redigi|ricorso per annullamento|sospensione cautelare", testo):
        return None

    fonti = [
        {"title": "EUR-Lex — art. 267 TFUE", "url": "https://eur-lex.europa.eu/legal-content/IT/TXT/?uri=CELEX:12016E267"},
        {"title": "CGUE — Foto-Frost, 314/85, punti 14–20", "url": "https://eur-lex.europa.eu/legal-content/IT/TXT/?uri=CELEX:61985CJ0314"},
        {"title": "CGUE — Consorzio Italian Management, C-561/19, punti 32–51",
         "url": "https://eur-lex.europa.eu/legal-content/IT/TXT/?uri=CELEX:62019CJ0561"},
    ]
    return RispostaCerta(
        "**Validità dell’atto UE.** Il giudice nazionale può respingere le censure che ritiene infondate. "
        "Se la questione è decisiva e ritiene fondati i dubbi sulla validità, deve sollevare il rinvio: "
        "la dichiarazione di invalidità spetta alla giurisdizione dell’Unione (Foto-Frost, punti 14–20).\n\n"
        "**Interpretazione.** Quando serve a decidere, il giudice può effettuare il rinvio. "
        "Per il giudice di ultima istanza il rinvio è obbligatorio, salvo che la questione sia irrilevante, "
        "la Corte l’abbia già chiarita oppure l’interpretazione corretta non lasci alcun ragionevole dubbio. "
        "Se omette il rinvio, deve motivare quale condizione ricorre (Consorzio Italian Management, punti 32–51).\n\n"
        "Per inquadrare il caso concreto servono la disposizione UE contestata, la ragione del dubbio "
        "e il nesso con la decisione della causa.",
        fonti, "rinvio_pregiudiziale_ue",
    )


def riparto_coniuge_figli(domanda: str, strumenti: Callable[[], Any] | None = None) -> RispostaCerta | None:
    testo = _norm(domanda)
    if not all(re.search(pattern, testo) for pattern in (
        r"\bsuccessione legittima\b|\bsenza testamento\b", r"\bconiuge\b",
        r"\b(?:ripart\w*|quot\w*)\b",
    )) or re.search(r"rinunci|rappresentazion|disered|donazion|lesion|separazion|divorzi", testo):
        return None

    numero = re.search(r"\b(\d+|un|uno|due|tre|quattro|cinque|sei) figl[io]\b", testo)
    if numero is None:
        return None
    numeri = {"un": 1, "uno": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "sei": 6}
    figli = int(numero[1]) if numero[1].isdigit() else numeri[numero[1]]
    if not figli:
        return None

    from lex.testi_ufficiali import collegamento_normattiva

    codice = "urn:nir:stato:regio.decreto:1942-03-16;262"
    fonti = [{"title": f"Art. {articolo} c.c.", "url": collegamento_normattiva(codice, articolo)}
             for articolo in ("581", "540")]
    base = _importo_con_etichetta(testo, r"asse ereditario(?: netto)?")
    if base is None or base <= 0 or len(list(_IMPORTO.finditer(testo))) != 1:
        return RispostaCerta("Indica il valore netto dell'asse da ripartire, distinto da eventuali altri importi.",
                            fonti, "successione_legittima")
    esito = (strumenti or _gestore_strumenti)().calcola_successione_legittima({
        "successione_asse": base, "successione_coniuge": True, "successione_figli": figli,
    })
    coniuge, discendenti = esito["rows"]
    quota_coniuge, quota_figlio = ("1/2", "1/2") if figli == 1 else ("1/3", f"2/(3 × {figli})")
    righe = [
        f"**Riparto sul valore netto indicato di {_euro(base)}**, a condizione che sia la base effettiva da dividere:",
        f"- Coniuge: {quota_coniuge}, pari a {_euro(coniuge['importo'])}.",
        f"- Ciascun figlio: {quota_figlio}, pari a {_euro(discendenti['per_testa'])}.",
        "Le quote derivano dall’art. 581 c.c. Il diritto di abitazione sulla casa familiare e quello d’uso sui mobili "
        "vanno verificati separatamente ai sensi dell’art. 540, comma 2, c.c., anche in base alla titolarità della casa. "
        "Il calcolo non attribuisce un valore a questi diritti. Se incidono sulla massa da dividere, occorre prima "
        "quantificarli e ricalcolare il riparto.",
    ]
    return RispostaCerta("\n".join(righe), fonti, "successione_legittima")


def confronto_contributo_civile(domanda: str, strumenti: Callable[[], Any] | None = None) -> RispostaCerta | None:
    testo = _norm(domanda)
    if not all(re.search(pattern, testo) for pattern in (
        r"\bcontributo unificato\b", r"\bcivil\w* ordinari\w*", r"\bprim[oa] grad\w*",
        r"\bappello\b", r"\bcassazione\b", r"\b(?:confront\w*|compar\w*|rispettivamente)\b",
    )) or re.search(r"lavoro|previdenz|decreto ingiuntivo|monitorio|esenzion|opposizion", testo):
        return None
    fonte = {"title": "D.P.R. 115/2002, art. 13", "url": _FONTE_CU_REDDITO["url"]}
    valore = _importo_con_etichetta(testo, _CU_VALORE)
    if valore is None or len(list(_IMPORTO.finditer(testo))) != 1:
        return RispostaCerta("Indica un unico valore della causa da usare per il confronto fra i tre gradi.",
                            [fonte], "contributo_unificato")
    gestore = (strumenti or _gestore_strumenti)()
    righe = [f"**Contributo unificato per il processo civile ordinario, valore {_euro(valore)}**"]
    for grado, etichetta in (
        ("primo_grado", "Primo grado (importo dello scaglione)"),
        ("appello", "Appello (aumento della metà)"),
        ("cassazione", "Cassazione (importo doppio)"),
    ):
        try:
            esito = gestore.calcola_contributo_unificato({
                "cu_categoria": "civile_ordinario", "cu_grado": grado, "cu_valore": valore,
            })
            importo = _euro(float(esito["totale"]))
        except (AttributeError, KeyError, TypeError, ValueError):
            return RispostaCerta("Il calcolatore non ha restituito tutti gli importi per il confronto.",
                                [fonte], "contributo_unificato")
        righe.append(f"- {etichetta}: **{importo}**")
    righe.append("Importi del solo contributo unificato. Scaglioni e aumenti: art. 13, commi 1 e 1-bis, D.P.R. 115/2002.")
    return RispostaCerta("\n".join(righe), [fonte], "contributo_unificato")


def _risposta_contributo(testo: str, _date: list[date], strumenti: Callable[[], Any] | None) -> RispostaCerta | None:
    if "contributo unificato" not in testo:
        return None
    lavoro = bool(_CU_LAVORO.search(testo))
    grado = "primo_grado"
    if re.search(r"\bappell", testo):
        grado = "appello"
    if "cassazione" in testo:
        grado = "cassazione"
    if lavoro:
        try:
            esenzione = _contributo_lavoro(testo, strumenti)
        except (AttributeError, KeyError, TypeError, ValueError):
            esenzione = "La soglia reddituale vigente va verificata prima di quantificare il contributo."
        if esenzione:
            return RispostaCerta(esenzione, [_FONTE_CU_REDDITO], "contributo_unificato")
        if grado != "cassazione" and re.search(r"previdenz|assistenza obbligatoria", testo):
            return RispostaCerta(
                "Il reddito indicato supera la soglia di esenzione. Per previdenza e assistenza "
                "obbligatorie si applica la misura prevista dall'art. 13, comma 1, lettera a), "
                "con gli eventuali aumenti per il grado di giudizio.",
                [_FONTE_CU_REDDITO], "contributo_unificato",
            )

    valore = _importo_con_etichetta(testo, _CU_VALORE)
    if valore is None and not lavoro and not re.search(r"\breddito\b", testo) and len(list(_IMPORTO.finditer(testo))) == 1:
        valore = importo_nella_domanda(testo)
    if valore is None:
        return RispostaCerta(
            "Per calcolare il contributo unificato mi servono il valore della causa (es. «42.350 euro») e il tipo di "
            "procedimento (ordinario, decreto ingiuntivo, lavoro, appello, cassazione). Scaglioni: art. 13 D.P.R. 115/2002.",
            [{"title": "D.P.R. 115/2002, art. 13", "url": _FONTE_CU_REDDITO["url"]}],
            "contributo_unificato",
        )
    categoria = "lavoro" if lavoro and grado != "cassazione" else "civile_ordinario"
    if not lavoro and re.search(r"decreto ingiuntivo|monitorio|ingiunzione", testo):
        categoria = "decreto_ingiuntivo"
    try:
        gestore = strumenti() if strumenti else None
        if gestore is None:
            from pct.strumenti_legali import GestioneStrumentiLegali

            gestore = GestioneStrumentiLegali()
        esito = gestore.calcola_contributo_unificato({"cu_categoria": categoria, "cu_grado": grado, "cu_valore": valore})
    except Exception:
        return None
    totale = esito.get("totale", esito.get("importo", esito.get("contributo")))
    if totale is None:
        return None
    etichette = {"civile_ordinario": "processo civile ordinario", "decreto_ingiuntivo": "ricorso per decreto ingiuntivo", "lavoro": "controversia di lavoro"}
    gradi = {"primo_grado": "primo grado", "appello": "appello (+50%)", "cassazione": "cassazione (doppio)"}
    righe = [
        f"Contributo unificato per {etichette['lavoro' if lavoro else categoria]}, {gradi[grado]}, valore {_euro(valore)}: **{_euro(float(totale))}**.",
    ]
    for nota in list(esito.get("notes") or esito.get("note") or [])[:3]:
        righe.append(f"- {nota}")
    righe.extend([
        "",
        "Base normativa: art. 13 D.P.R. 115/2002 (scaglioni vigenti nelle tabelle normative di IUSENTRA). "
        "All'iscrizione a ruolo si aggiunge l'anticipazione forfettaria di € 27,00 (art. 30 D.P.R. 115/2002), "
        "salvo i casi in cui non è dovuta.",
    ])
    return RispostaCerta("\n".join(righe), [{"title": "D.P.R. 115/2002, art. 13", "url": "https://www.normattiva.it/eli/id/2002/06/15/002G0139/CONSOLIDATED"}], "contributo_unificato")


_TERMINE_GIORNI = re.compile(
    r"\b(?:calcol\w*|qual e|quando scade|scadenza|dimmi|indica\w*)?[^.?]{0,40}\btermine (?:di |libero di )?(\d{1,4}) "
    r"(giorni|mesi)\b[^.?]{0,30}?\b(dal|a decorrere dal|decorrente dal|prima del|anteriore al)\s+"
    r"(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})")
_TERMINE_GIORNI_ALTRO = re.compile(
    r"\bcalcol\w*[^.?]{0,30}\b(\d{1,4}) (giorni|mesi)\b[^.?]{0,30}?\b(dal|prima del)\s+(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})")


def risposta_termine_generico(domanda: str) -> RispostaCerta | None:
    """«Calcola il termine di 30 giorni dal 15/12/2026»: computo con l'art. 155 c.p.c., senza ricerche.

    Il giorno iniziale non si computa; se la scadenza cade di sabato o in un giorno festivo è prorogata al primo
    giorno non festivo (art. 155, commi 4 e 5, c.p.c.). Se il periodo tocca agosto si danno i due risultati: con la
    sospensione feriale (l. 742/1969, termini processuali) e senza (termini sostanziali e materie escluse dall'art. 3).
    """
    testo = _norm(domanda)
    m = _TERMINE_GIORNI.search(testo) or _TERMINE_GIORNI_ALTRO.search(testo)
    if not m:
        return None
    quanti, unita, verso, data_testo = int(m.group(1)), m.group(2), m.group(3), m.group(4)
    date_ = date_nella_domanda(data_testo)
    if not date_ or quanti <= 0:
        return None
    dal = date_[0]
    indietro = verso in {"prima del", "anteriore al"}
    from pct.termini_processuali import ItalianDeadlineCalculator

    calc = ItalianDeadlineCalculator()
    direzione = "backward" if indietro else "forward"
    opzioni = {"period_type": "months" if unita == "mesi" else "days"}
    senza = calc.calculate(dal, quanti, direzione, **opzioni)
    con = calc.calculate(dal, quanti, direzione, suspend_august=True, **opzioni)
    scad_senza = date.fromisoformat(str(senza["deadline"])[:10])
    scad_con = date.fromisoformat(str(con["deadline"])[:10])
    verso_testo = "prima del" if indietro else "dal"
    righe = [f"**Termine di {quanti} {unita} {verso_testo} {_it(dal)}** — calcolo del software (art. 155 c.p.c.).", ""]
    if scad_con == scad_senza:
        righe.append(f"- Scadenza: **{_it(scad_senza)}**.")
    else:
        righe += [f"- Termine processuale, con la sospensione feriale dal 1° al 31 agosto (l. 742/1969): **{_it(scad_con)}**.",
                  f"- Termine non soggetto alla sospensione (termini sostanziali, materie escluse dall'art. 3 l. "
                  f"742/1969, come lavoro e procedimenti cautelari): **{_it(scad_senza)}**."]
    righe += ["", "Come si conta:"]
    if indietro:
        righe.append("- per un termine «prima del» si conta a ritroso dal giorno indicato, che non si computa; se la "
                     "scadenza cade di sabato o in un giorno festivo si anticipa al giorno non festivo precedente, "
                     "perché la proroga dell'art. 155 c.p.c. accorcerebbe il termine a ritroso.")
    else:
        righe.append("- il giorno iniziale non si computa; se la scadenza cade di sabato o in un giorno festivo è "
                     "prorogata al primo giorno seguente non festivo (art. 155, commi 4 e 5, c.p.c.).")
    righe += ["", "Per un termine collegato a un atto preciso (appello, opposizione, costituzione) indica l'atto: "
              "alcune norme prevedono termini liberi o decorrenze diverse."]
    fonti = [{"title": "Art. 155 c.p.c.",
              "url": "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:regio.decreto:1940-10-28;1443~art155"},
             {"title": "L. 742/1969 (sospensione feriale)",
              "url": "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:legge:1969-10-07;742"}]
    return RispostaCerta("\n".join(righe), fonti, "termine_generico")


def _gestore_strumenti() -> Any:
    from pct.strumenti_legali import GestioneStrumentiLegali

    return GestioneStrumentiLegali()


def risposta_certa(
    domanda: str,
    *,
    strumenti: Callable[[], Any] | None = None,
    normattiva_db: str = "",
    sentenze: Callable[[], Any] | None = None,
    runtime_catalog: bool = False,
) -> RispostaCerta | None:
    """Calcoli (termini, contributo) e testi ufficiali (articoli, sentenze precise).

    Il testo di un articolo viene dall'archivio Normattiva locale e una sentenza
    precisa dall'archivio giurisprudenza (``lex/testi_ufficiali.py``): se non ci
    sono, la risposta lo dice e indica la fonte ufficiale, senza inventare.
    """
    testo = _norm(domanda)
    if not testo.strip():
        return None
    from lex.calcoli_certi import nuovo_calcolo_richiesto, risposta_calcolatore

    from lex.calcoli_certi.riconoscimento import titolo_di_calcolo_richiesto

    if titolo_di_calcolo_richiesto(domanda):
        return risposta_calcolatore(domanda, strumenti or _gestore_strumenti)
    nuovo = nuovo_calcolo_richiesto(domanda)
    if nuovo and nuovo != "impugnazioni":
        return risposta_calcolatore(domanda, strumenti or _gestore_strumenti, nuovo=nuovo)
    generico = risposta_termine_generico(domanda)
    if generico is not None:
        return generico
    opposizione = risposta_termine_opposizione(domanda)
    if opposizione is not None:
        return opposizione
    riparto = riparto_coniuge_figli(domanda, strumenti)
    if riparto is not None:
        return riparto
    confronto = confronto_contributo_civile(domanda, strumenti)
    if confronto is not None:
        return confronto
    date_ = date_nella_domanda(domanda)
    for gestore in (_risposta_171_ter, _risposta_impugnazione):
        esito = gestore(testo, date_)
        if esito is not None:
            return esito
    esito = _risposta_contributo(testo, date_, strumenti)
    if esito is not None:
        return esito
    # Tutti gli altri calcolatori collaudati sulla norma (V37): il software calcola, non il modello.
    esito = risposta_calcolatore(domanda, strumenti or _gestore_strumenti)
    if esito is not None:
        return esito
    from lex.testi_ufficiali import risposta_articolo, risposta_sentenza

    trovato = risposta_articolo(domanda, normattiva_db, runtime_catalog=runtime_catalog) or risposta_sentenza(domanda, sentenze)
    if trovato is None:
        return None
    return RispostaCerta(trovato["testo"], trovato["fonti"], trovato["tipo"])
