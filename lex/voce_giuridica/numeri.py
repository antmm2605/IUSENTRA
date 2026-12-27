"""Numeri detti a voce e numeri riconosciuti dal parlato (italiano).

``in_lettere(2051)`` → «duemilacinquantuno»; ``da_lettere(["duemila", "cinquantuno"])`` → 2051.
Servono alla pronuncia delle norme («i numeri delle norme sempre per intero») e alla comprensione
del parlato («articolo duemila cinquantuno» → «art. 2051»). Nessuna dipendenza esterna.
"""
from __future__ import annotations

import re
import unicodedata

_UNITA = ("zero uno due tre quattro cinque sei sette otto nove dieci undici dodici tredici quattordici quindici "
          "sedici diciassette diciotto diciannove").split()
_DECINE = ("", "", "venti", "trenta", "quaranta", "cinquanta", "sessanta", "settanta", "ottanta", "novanta")
ORDINALI = {1: "primo", 2: "secondo", 3: "terzo", 4: "quarto", 5: "quinto", 6: "sesto", 7: "settimo", 8: "ottavo",
            9: "nono", 10: "decimo", 11: "undicesimo", 12: "dodicesimo", 13: "tredicesimo", 14: "quattordicesimo",
            15: "quindicesimo", 16: "sedicesimo", 17: "diciassettesimo", 18: "diciottesimo", 19: "diciannovesimo",
            20: "ventesimo"}
ROMANI = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10, "XI": 11,
          "XII": 12, "XIII": 13, "XIV": 14, "XV": 15, "XVI": 16, "XVII": 17, "XVIII": 18, "XIX": 19, "XX": 20}
MASSIMO = 999_999_999_999


def _sotto_mille(n: int) -> str:
    if n < 20:
        return _UNITA[n]
    if n < 100:
        decina, resto = _DECINE[n // 10], n % 10
        if resto in (1, 8):
            decina = decina[:-1]
        return decina + (_UNITA[resto] if resto else "")
    centinaia, resto = n // 100, n % 100
    base = ("" if centinaia == 1 else _UNITA[centinaia]) + ("cent" if resto // 10 == 8 else "cento")
    return base + (_sotto_mille(resto) if resto else "")


def _accento(parola: str) -> str:
    """«ventitré», «centotré»: il tre finale dei composti porta l'accento; «tre» da solo no."""
    return parola[:-1] + "é" if parola.endswith("tre") and parola != "tre" else parola


def in_lettere(numero: int | str) -> str:
    """Numero intero come si dice: 2051 → «duemilacinquantuno», 1000000 → «un milione»."""
    n = int(numero)
    if n < 0 or n > MASSIMO:
        raise ValueError("numero fuori dall'intervallo pronunciabile")
    if n < 1000:
        return _accento(_sotto_mille(n))
    parti = []
    miliardi, n = divmod(n, 1_000_000_000)
    milioni, n = divmod(n, 1_000_000)
    migliaia, resto = divmod(n, 1000)
    if miliardi:
        parti.append("un miliardo" if miliardi == 1 else f"{_accento(_sotto_mille(miliardi))} miliardi")
    if milioni:
        parti.append("un milione" if milioni == 1 else f"{_accento(_sotto_mille(milioni))} milioni")
    coda = ""
    if migliaia:
        coda = "mille" if migliaia == 1 else _sotto_mille(migliaia) + "mila"
    if resto:
        coda += _sotto_mille(resto)
    if coda:
        parti.append(_accento(coda))
    return " ".join(parti)


def cifre(testo: str) -> str:
    """Sequenza letta cifra per cifra («0805551234» → «zero otto zero cinque…»)."""
    return " ".join(_UNITA[int(c)] for c in testo if c.isdigit())


def ordinale(n: int, femminile: bool = False) -> str:
    """«terzo», «ventitreesimo», «quarantunesima»; oltre mille resta il numero semplice."""
    parola = ORDINALI.get(n)
    if parola is None:
        if not 0 < n <= 1000:
            return in_lettere(n)
        base = _accento_tolto(in_lettere(n))
        parola = (base if base.endswith(("tre", "sei")) else base[:-1]) + "esimo"
    return parola[:-1] + "a" if femminile else parola


def _accento_tolto(parola: str) -> str:
    return parola.replace("é", "e")


_VALORI_ROMANI = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}
_SCRITTURA_ROMANA = re.compile(r"C{0,3}(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})")


def da_romano(romano: str) -> int | None:
    """Valore di un numero romano scritto correttamente, da I a CCCXCIX; None per ogni altro gruppo di lettere."""
    if not romano or not _SCRITTURA_ROMANA.fullmatch(romano):
        return None
    valori = [_VALORI_ROMANI[c] for c in romano]
    return sum(-v if i + 1 < len(valori) and v < valori[i + 1] else v for i, v in enumerate(valori))


def _piano(parola: str) -> str:
    testo = unicodedata.normalize("NFKD", parola.lower())
    return "".join(c for c in testo if not unicodedata.combining(c))


_SOTTO_MILLE = {_piano(_sotto_mille(n)): n for n in range(1, 1000)}
_SOTTO_MILLE["zero"] = 0
_SOTTO_MILLE["un"] = 1
_SOTTO_MILLE["una"] = 1
_ORDINALI_DETTI = {}
for _n, _parola in ORDINALI.items():
    _ORDINALI_DETTI[_parola] = _n
    _ORDINALI_DETTI[_parola[:-1] + "a"] = _n


def valore_parola(parola: str) -> int | None:
    """Valore di una sola parola-numero («duemilacinquantuno», «mille», «2051»); ``None`` se non è un numero."""
    p = _piano(parola)
    if p.isdigit():
        return int(p) if len(p) <= 9 else None
    if p in _SOTTO_MILLE:
        return _SOTTO_MILLE[p]
    if p.startswith("mille"):
        resto = p[5:]
        return 1000 if not resto else (1000 + _SOTTO_MILLE[resto] if resto in _SOTTO_MILLE else None)
    if "mila" in p:
        testa, _, resto = p.partition("mila")
        if testa in _SOTTO_MILLE and _SOTTO_MILLE[testa] > 1 and (not resto or resto in _SOTTO_MILLE):
            return _SOTTO_MILLE[testa] * 1000 + (_SOTTO_MILLE[resto] if resto else 0)
    return None


def ordinale_detto(parola: str) -> int | None:
    """«secondo», «terza» → 2, 3 (fino a venti)."""
    return _ORDINALI_DETTI.get(_piano(parola))


def da_lettere(parole: list[str]) -> tuple[int | None, int]:
    """Numero detto in una o più parole dall'inizio dell'elenco: (valore, parole consumate).

    «duemila cinquantuno» → 2051; «quattrocento settantatré» → 473; «mille duecento trentaquattro» → 1234;
    «due mila uno» → 2001. Due numeri completi in fila («trenta due» no, «venti dieci» no) non si sommano.
    """
    if not parole:
        return None, 0
    totale = valore_parola(parole[0])
    if totale is None:
        return None, 0
    scritto_in_cifre = _piano(parole[0]).isdigit()
    usate = 1
    while usate < len(parole) and not scritto_in_cifre:
        p = _piano(parole[usate])
        if p == "mila" and 1 < totale < 1000:
            totale *= 1000
            usate += 1
            continue
        prossimo = None if p.isdigit() else valore_parola(p)
        if prossimo is None or prossimo == 0:
            break
        if totale >= 1000 and totale % 1000 == 0 and prossimo < 1000:
            totale += prossimo
        elif totale % 1000 >= 100 and totale % 100 == 0 and prossimo < 100:
            totale += prossimo
        else:
            break
        usate += 1
    return totale, usate
