"""Numeri romani, quote e intervalli detti a voce (richiesta dell'avvocato del 27/12/2026).

«sez. III» lo legge ``pronuncia``; qui ci sono le altre forme degli atti: «IV sezione», «comma II», «i motivi I, II e
III», «Vittorio Emanuele II», «XX Settembre», «1/3 dell'eredità», «pagg. 3-7». Un gruppo di maiuscole è un numero solo
se è scritto bene (``da_romano``) e se le parole vicine lo confermano: «VI È», «parte XXX» e «I motivi» restano parole.
I nomi che reggono un numero romano sono dichiarati nel dizionario (``numerali``).
"""
from __future__ import annotations

import re
from functools import lru_cache

from lex.voce_giuridica import dizionario
from lex.voce_giuridica.numeri import da_romano, in_lettere, ordinale

_MESI = "gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|settembre|ottobre|novembre|dicembre"
_R = r"[IVXLC]{1,9}"
_PRIMA = r"(?<![\wÀ-ÿ.'’/-])"
_DOPO = r"(?![\wÀ-ÿ'’/]|\.\w|[-–][IVXLC])"
# Parole scritte in maiuscolo, omissis e sigle di una o due lettere che somigliano a un numero.
_NON_NUMERI = frozenset({"C", "L", "CC", "CI", "LI", "VI", "XX", "XXX", "CCC", "CV", "CIV", "LIV", "CX", "CL", "LC", "XL"})


@lru_cache(maxsize=1)
def _nomi() -> dict:
    """Nomi dichiarati: genere, plurali, nomi che si leggono con il numero semplice e nomi di persona."""
    dati = dizionario.carica()["numerali"]
    genere = {}
    for chiave, femminile in (("maschili", False), ("femminili", True)):
        for singolare, plurale in dati[chiave].items():
            genere[singolare] = genere[plurale] = femminile
    return {"genere": genere, "singolari": set(dati["maschili"]) | set(dati["femminili"]),
            "cardinali": set(dati["cardinali"]), "sovrani": dati["sovrani"]}


def _in_alternativa(parole) -> str:
    return "|".join(re.escape(p) for p in sorted(parole, key=len, reverse=True))


def _detto(romano: str, femminile: bool, semplice: bool = False) -> str:
    valore = da_romano(romano)
    if valore is None or romano in {"C", "L", "XXX"}:  # «la parte XXX» è un nome omesso, non la trentesima
        return romano
    return in_lettere(valore) if semplice else ordinale(valore, femminile=femminile)


@lru_cache(maxsize=1)
def _regole() -> tuple[re.Pattern[str], ...]:
    nomi = _nomi()
    tutti, singolari = _in_alternativa(nomi["genere"]), _in_alternativa(nomi["singolari"])
    dopo_il_nome = re.compile(r"\b((?i:" + tutti + r"))\s+(" + _R + r"(?:(?:,\s*|\s+ed?\s+)" + _R + r")*)" + _DOPO)
    prima_del_nome = re.compile(_PRIMA + "(" + _R + r")\s?[°º^ª]?\s+(?=(?i:" + singolari + r")\b)")
    cifra_elevata = re.compile(r"(?<![\w.,/])(\d{1,2})\^\s*(?=((?i:" + singolari + r"))\b)")
    giorno = re.compile(_PRIMA + "(" + _R + r")\s+((?i:" + _MESI + r"))\b")
    sovrano = re.compile(r"\b(" + _in_alternativa(nomi["sovrani"]) + r")\s+(" + _R + ")" + _DOPO)
    nome_proprio = re.compile(r"\b([A-ZÀ-Ý][a-zà-ÿ]+|[A-ZÀ-Ý]{4,})\s+(" + _R + ")" + _DOPO)
    da_solo = re.compile(_PRIMA + "(" + _R + ")" + _DOPO)
    return dopo_il_nome, prima_del_nome, cifra_elevata, giorno, sovrano, nome_proprio, da_solo


def leggi_romani(testo: str) -> str:
    """Scioglie i numeri romani confermati dalle parole vicine, dal caso più certo al più generico."""
    if not re.search(r"[IVXLC]|\^", testo):
        return testo
    nomi = _nomi()
    dopo_il_nome, prima_del_nome, cifra_elevata, giorno, sovrano, nome_proprio, da_solo = _regole()
    testo = re.sub(_PRIMA + "((?:" + _R + r"\s?[-–/]\s?)?" + _R + r")(\s?[°º^ª]?\s+)[Ss]ez\.\s*", lambda m: f"{m[1]}{m[2]}sezione ", testo)
    # «IV-V sezione» → «IV e V sezione».
    testo = re.sub(_PRIMA + "(" + _R + r")\s?[-–/]\s?(?=" + _R + r"\s+(?:sezione|motivo|comma|titolo|secolo|grado)\b)", r"\1 e ", testo)

    def nome_e_numero(m: re.Match) -> str:
        nome = m[1].lower()
        return f"{m[1]} " + re.sub(_R, lambda r: _detto(r[0], nomi["genere"][nome], nome in nomi["cardinali"]), m[2])

    testo = dopo_il_nome.sub(nome_e_numero, testo)

    def genere_dopo(m: re.Match) -> bool:
        seguente = re.match(r"[A-Za-zÀ-ÿ]+", m.string[m.end():])
        return bool(seguente and nomi["genere"].get(seguente[0].lower()))

    testo = re.sub(_PRIMA + "(" + _R + ") e (?=(" + _R + r")\s+([a-z]+))", lambda m: _detto(m[1], nomi["genere"][m[3]]) + " e "
                   if m[3] in nomi["singolari"] and len(m[1] + m[2]) > 1 else m[0], testo)
    testo = prima_del_nome.sub(lambda m: _detto(m[1], genere_dopo(m)) + " ", testo)
    testo = cifra_elevata.sub(lambda m: ordinale(int(m[1]), femminile=nomi["genere"][m[2].lower()]) + " ", testo)
    testo = giorno.sub(lambda m: f"{'primo' if m[1] == 'I' else _detto(m[1], False, True)} {m[2].lower()}", testo)
    testo = sovrano.sub(lambda m: f"{m[1]} {_detto(m[2], nomi['sovrani'][m[1]])}", testo)
    testo = nome_proprio.sub(lambda m: m[0] if len(m[2]) < 2 or m[2] in _NON_NUMERI else f"{m[1]} {_detto(m[2], False)}", testo)
    return da_solo.sub(lambda m: m[1] if len(m[1]) < 2 or m[1] in _NON_NUMERI else _detto(m[1], False, True), testo)


_FRAZIONE = re.compile(
    r"(?<![\d/.,])(\d{1,2})/(\d{1,3})(?![\d/])(?=\s+(?:del\b|dell|dei\b|degli\b|delle\b|ciascun|indivis|pro indiviso|a testa|e\s+\d{1,2}/))")
_FRAZIONE_DOPO = re.compile(r"(?i)\b((?:quot[ae]|misura|ragione|pari a|parte)(?:\s+(?:di|del|pari a))?\s+)(\d{1,2})/(\d{1,3})(?![\d/])")


def _frazione(sopra: str, sotto: str) -> str | None:
    n, d = int(sopra), int(sotto)
    if not 0 < n <= d or d < 2:
        return None
    parte = "mezzo" if d == 2 else ordinale(d)
    return f"un {parte}" if n == 1 else f"{in_lettere(n)} {parte[:-1]}i"


def leggi_quote(testo: str) -> str:
    """«la quota di 1/3», «2/3 dell'eredità» → «un terzo», «due terzi»: le quote ereditarie e di comproprietà."""
    testo = _FRAZIONE_DOPO.sub(lambda m: m[1] + (_frazione(m[2], m[3]) or f"{m[2]}/{m[3]}"), testo)
    return _FRAZIONE.sub(lambda m: _frazione(m[1], m[2]) or m[0], testo)


_INTERVALLO = re.compile(r"\b((?i:articoli|commi|pagine|allegati|documenti|numeri|punti|paragrafi|righe|fogli))\s+(\d{1,4})\s?[-–]\s?(\d{1,4})(?![\w/.-]*\d)")


def leggi_intervalli(testo: str) -> str:
    """«pagine 3-7» → «pagine da 3 a 7»."""
    return _INTERVALLO.sub(lambda m: f"{m[1]} da {m[2]} a {m[3]}" if int(m[2]) < int(m[3]) else m[0], testo)
