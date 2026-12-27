"""Dizionario dichiarato della voce giuridica (``dizionario.json``): caricamento, controllo e regole derivate.

Il dizionario è l'unico posto in cui si dichiara come si pronuncia e come si riconosce una sigla, una fonte,
un organo giudicante, un'abbreviazione o un latinismo. Il codice di ``pronuncia`` e ``ascolto`` non contiene
elenchi di parole: legge le voci da qui. Per aggiungere una voce basta una riga nel file JSON; i test
(`tests/test_lex_voce_giuridica_*.py`) controllano la forma del file e la pronuncia per categoria.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

PERCORSO = Path(__file__).with_name("dizionario.json")
CATEGORIE_SIGLE = ("codici", "fonti", "organi", "provvedimenti", "sigle_processo", "abbreviazioni", "titoli")
_NUMERO_DOPO = r"(?=\s*(?:n\.\s*|numero\s+)?(?:\d|[IVX]+\b(?!\.)))"
# «U.S.R.» non è «u.s.» seguito da una R: una sigla puntata finisce dove non comincia un'altra lettera col punto
# (resta ammesso «n.», come in «d.lgs.n. 150»).
_SIGLA_FINITA = r"(?!(?![nN]\.)[A-Za-zÀ-ÿ]\.)"
_DATA_DOPO = r"(?=\s*(?:del\s+)?(?:n\.\s*|numero\s+)?\d)"


@dataclass(frozen=True)
class Voce:
    """Una voce del dizionario: forme scritte, pronuncia, forme parlate e forma scritta canonica."""

    categoria: str
    scritto: tuple[str, ...]
    detto: str
    parlato: tuple[str, ...] = ()
    canonico: str = ""
    # Come la trascrive il riconoscimento vocale quando la sente male («pieci» per PEC, prova a voce del 24/12/2026).
    ascolto: tuple[str, ...] = ()
    prima_di_numero: bool = False
    maiuscole_esatte: bool = False
    prima_di_maiuscola: bool = False
    fine_frase: bool = False


def parti_regola(forma: str, voce: Voce) -> tuple[bool, str, str]:
    """Regola di una forma scritta in tre parti: (va cercata a inizio parola, corpo, condizione su ciò che segue).

    Il punto ammette uno spazio dopo e la forma non sta dentro una parola. Le tre parti servono anche
    all'esportazione per il browser (``esporta.py``), che scrive il confine di parola senza «lookbehind».
    """
    pezzi = []
    for carattere in forma:
        if carattere == ".":
            pezzi.append(r"\.\s?")
        elif carattere == " ":
            pezzi.append(r"\s*")
        else:
            pezzi.append(re.escape(carattere))
    corpo = "".join(pezzi)
    if corpo.endswith(r"\.\s?"):
        corpo = corpo[:-3] + (_SIGLA_FINITA if re.search(r"(?:^|\.)[A-Za-z]\.$", forma) else "")
    else:
        corpo += r"(?![\wÀ-ÿ])"
    dopo = ""
    if voce.prima_di_numero:
        dopo = _DATA_DOPO if voce.categoria in {"fonti", "provvedimenti"} else _NUMERO_DOPO
    elif voce.prima_di_maiuscola:
        dopo = r"(?=\s*[A-ZÀ-Ý])"
    return forma[0].isalnum(), corpo, dopo


def _regola(forma: str, voce: Voce) -> str:
    a_inizio_parola, corpo, dopo = parti_regola(forma, voce)
    return (r"(?<![\wÀ-ÿ.])" if a_inizio_parola else "") + corpo + dopo


@lru_cache(maxsize=1)
def carica() -> dict:
    """Contenuto del file JSON così com'è dichiarato."""
    return json.loads(PERCORSO.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def voci() -> tuple[Voce, ...]:
    """Tutte le voci con forme scritte (codici, fonti, organi, provvedimenti, sigle, abbreviazioni, titoli)."""
    dati = carica()
    elenco = []
    for categoria in CATEGORIE_SIGLE:
        for riga in dati[categoria]:
            elenco.append(Voce(categoria=categoria, scritto=tuple(riga["scritto"]), detto=riga["detto"],
                               parlato=tuple(riga.get("parlato", ())), canonico=riga.get("canonico", ""),
                               ascolto=tuple(riga.get("ascolto", ())),
                               prima_di_numero=bool(riga.get("prima_di_numero")),
                               maiuscole_esatte=bool(riga.get("maiuscole_esatte")),
                               prima_di_maiuscola=bool(riga.get("prima_di_maiuscola")),
                               fine_frase=bool(riga.get("fine_frase", categoria == "codici"))))
    return tuple(elenco)


@lru_cache(maxsize=1)
def regole_scritte() -> tuple[tuple[re.Pattern[str], Voce], ...]:
    """(regola, voce) per ogni forma scritta, dalla più lunga alla più corta: «disp. att. c.p.c.» prima di «c.p.c.»."""
    coppie = []
    for voce in voci():
        for forma in voce.scritto:
            segni = 0 if voce.maiuscole_esatte else re.IGNORECASE
            coppie.append((len(forma), re.compile(_regola(forma, voce), segni), voce))
    coppie.sort(key=lambda c: -c[0])
    return tuple((regola, voce) for _, regola, voce in coppie)


def suffissi() -> dict[str, str]:
    """Suffissi degli articoli («bis», «quinquies»…) con la pronuncia."""
    return dict(carica()["suffissi"])


def sezioni() -> dict[str, str]:
    return dict(carica()["sezioni"])


def preposizioni() -> dict[str, str]:
    """Preposizione articolata che lega l'articolo alla fonte: «articolo 2051 *del* codice civile»."""
    return dict(carica()["preposizioni"])


def latino() -> tuple[dict, ...]:
    """Latinismi dal più lungo al più corto: «fumus boni iuris» prima di «fumus»."""
    return tuple(sorted(carica()["latino"], key=lambda v: -len(v["scritto"])))


def non_letti() -> dict[str, str]:
    """Frasi che sostituiscono a voce codici fiscali, IBAN, targhe, ECLI e collegamenti."""
    return dict(carica()["non_letti"])


def lettere() -> dict[str, str]:
    """Nome italiano delle lettere, per la lettura lettera per lettera su richiesta esplicita."""
    return dict(carica()["lettere"])


def controlla() -> list[str]:
    """Difetti di forma del dizionario (elenco vuoto = dizionario valido). Usato dai test e dal gate."""
    difetti = []
    dati = carica()
    viste: dict[str, str] = {}
    for voce in voci():
        if not voce.detto.strip() or not voce.scritto:
            difetti.append(f"voce senza pronuncia o senza forma scritta: {voce.scritto}")
        for forma in voce.scritto:
            chiave = forma if voce.maiuscole_esatte else forma.lower()
            if viste.get(chiave, voce.detto) != voce.detto:
                difetti.append(f"forma scritta «{forma}» dichiarata con due pronunce")
            viste[chiave] = voce.detto
    scritti = [v["scritto"] for v in dati["latino"]]
    if len(scritti) != len(set(scritti)):
        difetti.append("latinismo dichiarato due volte")
    for voce in dati["latino"]:
        if len(voce["detto"].split()) != len(voce["scritto"].split()):
            difetti.append(f"latinismo «{voce['scritto']}»: la pronuncia deve avere le stesse parole")
    for nome in ("suffissi", "sezioni", "preposizioni", "non_letti", "lettere", "numerali"):
        if not isinstance(dati.get(nome), dict) or not dati[nome]:
            difetti.append(f"sezione «{nome}» mancante")
    return difetti
