"""Domande senza un calcolatore coerente: risposta ordinaria, calcolo legale mancante o calcolo estraneo.

I calcoli di Lex passano sempre dai calcolatori del software (Strumenti legali, ``mappa()["calcolatori"]``): Lex non
calcola mai da sola. Quando nessun calcolatore è coerente con la domanda:

1. la domanda non chiede un calcolo (una norma, un parere, una procedura): passa alla risposta ordinaria, cioè la
   ricerca unica e gli strumenti legali, senza dire «non è di mia competenza»;
2. la domanda chiede un calcolo legale che il software non ha: Lex lo dice («questo calcolo non è ancora tra gli
   strumenti di IUSENTRA») e lo registra fra i calcolatori mancanti, con la domanda resa anonima e la norma di
   riferimento se è citata; non improvvisa un numero;
3. la domanda chiede un calcolo che non è giuridico (calorie, ricette, conversioni): fuori ambito;
4. la domanda chiede il termine di un istituto che per legge non ha un termine fisso (``SENZA_TERMINE``): Lex lo
   spiega con la norma, non registra un calcolatore mancante e non inventa una data.

Elenco dei calcolatori mancanti: un file JSONL in ``LEX_CALCOLATORI_MANCANTI`` (percorso) o, se manca, in
``<PCT_DATA_DIR>/lex/calcolatori_mancanti.jsonl``; senza nessuno dei due non si scrive nulla. Nessun dato dello studio:
nomi, numeri, date, codici fiscali, indirizzi PEC ed e-mail diventano segnaposto.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import estrazione as ex

CALCOLO_MANCANTE = "Questo calcolo non è ancora tra gli strumenti di IUSENTRA: l'ho registrato fra i calcolatori da aggiungere."
FUORI_AMBITO = "Il calcolo richiesto non è un calcolo giuridico e non è fra gli strumenti di IUSENTRA."
RISPOSTA_ORDINARIA = "Nessuno strumento di calcolo serve qui: rispondo con la ricerca unica e gli strumenti legali."

# Parole del diritto: un calcolo che le nomina è un calcolo legale (termini, sanzioni, imposte, crediti, danni…).
_LEGALE = re.compile(
    r"\btermin[ei]\b|scadenz\w*|\bimpugn\w*|\bricors\w*|\bopposizion\w*|\bappell\w*|\bsentenz\w*|\bdecreto\b|\bprecetto\b|"
    r"\bcausa\b|\bgiudic\w*|\btribunale\b|\bcorte\b|\bnotific\w*|licenziament\w*|\blavorat\w*|\bdatore\b|\bcontratt\w*|"
    r"\bcredit\w*|\bdebit\w*|\binteress\w*|\bsanzion\w*|\bmulta\b|\bimpost\w*|\btass[ae]\b|\btribut\w*|\bcanon\w*|"
    r"\blocazion\w*|\beredit\w*|\bsuccession\w*|risarc\w*|\bdanno\b|indennit\w*|\bassegno\b|\bpena\b|\breat\w*|"
    r"\bprescri\w*|decadenz\w*|\bcondomin\w*|\bdelibera\b|\bart\.? ?\d|\bc\.?c\.?\b|\bc\.?p\.?c\b|\bc\.?p\.?p\b|"
    r"\bd\.?lgs\b|\blegge\b|\bavvocat\w*|\bonorari\w*|\bcompens\w*|\bcontribut\w*|\bpension\w*|\bmantenimento\b|"
    r"\bpatrocinio\b|\bperizia\b|\besecuzion\w*|\bpignor\w*|\bfallimento\b|liquidazione giudiziale|\bconcordato\b|"
    r"\bazion\w*|revocatori\w*|\batto\b|\batti\b|dimission\w*|\bquerel\w*|\bverbal\w*|\bimmobil\w*|\bconduttor\w*|\blocator\w*|"
    r"\bappalt\w*|\bvizi\b|\bdenunci\w*|\bgaranzi\w*")
# Istituti senza un termine fisso da calcolare: la spiegazione viene dal testo vigente (Normattiva, consultato il
# 30/11/2026). Art. 221 c.p.c.: la querela di falso si propone «in qualunque stato e grado di giudizio, finché la
# verità del documento non sia stata accertata con sentenza passata in giudicato».
SENZA_TERMINE: tuple[tuple[str, str], ...] = (
    (r"querel\w* di falso",
     "La querela di falso non ha un termine fisso da calcolare: si può proporre in via principale o in corso di causa, in "
     "qualunque stato e grado del giudizio, finché la verità del documento non sia stata accertata con sentenza passata "
     "in giudicato (art. 221, primo comma, c.p.c.). Si propone personalmente o con procuratore speciale, con citazione o "
     "con dichiarazione a verbale d'udienza, indicando a pena di nullità gli elementi e le prove della falsità."),
)
_NON_GIURIDICO = re.compile(r"\bcalori\w*|ricett\w*|\bcucin\w*|\bdieta\b|\bmeteo\b|\bpeso forma\b|\bchilometri\b|"
                            r"\bvaluta estera\b|\bcambio (?:euro|dollar)|\bborsa\b|\bcriptovalut\w*|\boroscop\w*")


def spiegazione_senza_termine(domanda: str) -> str:
    """La spiegazione con la norma se la domanda chiede il termine di un istituto che non ne ha uno fisso."""
    t = ex.normalizza(domanda)
    if not re.search(r"\btermin\w*|entro quando|scadenz\w*|fino a quando|\bentro\b|quanto tempo", t):
        return ""
    return next((testo for schema, testo in SENZA_TERMINE if re.search(schema, t)), "")


def tipo_senza_calcolatore(domanda: str) -> str:
    """«ordinaria» (non chiede un calcolo), «mancante» (calcolo legale senza calcolatore), «senza_termine» (istituto
    senza un termine fisso, si spiega con la norma), «fuori_ambito»."""
    from .scelta_calcoli import RICHIESTA_DI_CALCOLO

    t = ex.normalizza(domanda)
    if spiegazione_senza_termine(domanda):
        return "senza_termine"
    if not RICHIESTA_DI_CALCOLO.search(t):
        return "ordinaria"
    if _NON_GIURIDICO.search(t) or not _LEGALE.search(t):
        return "fuori_ambito"
    return "mancante"


def anonima(domanda: str) -> str:
    """La domanda senza dati personali o dello studio: e-mail, codici fiscali, date, numeri e nomi propri diventano
    segnaposto (le norme citate restano, perché dicono quale calcolo manca)."""
    t = re.sub(r"\S+@\S+", "[email]", domanda)
    t = re.sub(r"\b[A-Za-z]{6}\d{2}[A-Za-z]\d{2}[A-Za-z]\d{3}[A-Za-z]\b", "[codice fiscale]", t)
    t = re.sub(r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b", "[data]", t)
    # i numeri degli articoli e delle leggi restano («art. 6 l. 604/1966»), gli altri no
    t = re.sub(r"(?<!art\. )(?<!art )(?<!articolo )(?<!n\. )(?<![/\d])\b\d[\d.,]*\b(?!/\d{4})", "[numero]", t)
    # nomi propri: parole con l'iniziale maiuscola non a inizio frase, salvo sigle e nomi di norme e uffici
    t = re.sub(r"(?<=[a-zà-ù,;:] )(?!(?:Cassazione|Consulta|Tribunale|Corte|Stato|Repubblica|Agenzia|Entrate|INPS|TAR|IRPEF|IMU|IVA|TFR)\b)"
               r"[A-Z][a-zà-ù]+(?: [A-Z][a-zà-ù]+)?", "[nome]", t)
    return t


def norma_citata(domanda: str) -> str:
    citato = ex.articolo_citato(domanda)
    if citato:
        return f"art. {citato[0]} {citato[1]}".strip()
    m = re.search(r"\b(?:d\.?\s?lgs\.?|l\.|legge|d\.?p\.?r\.?|d\.?l\.?)\s*(?:n\.\s*)?\d+/\d{4}", ex.normalizza(domanda))
    return m.group(0) if m else ""


def _file() -> Path | None:
    percorso = os.environ.get("LEX_CALCOLATORI_MANCANTI", "").strip()
    if percorso:
        return Path(percorso)
    radice = os.environ.get("PCT_DATA_DIR", "").strip()
    return Path(radice) / "lex" / "calcolatori_mancanti.jsonl" if radice else None


def registra(domanda: str) -> dict[str, str]:
    """Registra la richiesta di un calcolo legale mancante (anonima) e la restituisce; non scrive senza un percorso."""
    voce = {"domanda": anonima(domanda), "norma": norma_citata(domanda),
            "data": datetime.now(ZoneInfo("Europe/Rome")).strftime("%d/%m/%Y")}
    percorso = _file()
    if percorso is not None:
        try:
            percorso.parent.mkdir(parents=True, exist_ok=True)
            with percorso.open("a", encoding="utf-8") as f:
                f.write(json.dumps(voce, ensure_ascii=False) + "\n")
        except OSError:
            pass  # l'elenco è un aiuto per lo sviluppo: non deve mai fermare la risposta
    return voce


__all__ = ["CALCOLO_MANCANTE", "FUORI_AMBITO", "RISPOSTA_ORDINARIA", "SENZA_TERMINE", "anonima", "norma_citata", "registra",
           "spiegazione_senza_termine", "tipo_senza_calcolatore"]
