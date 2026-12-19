"""Il passo letterale da citare: l'articolo (o il comma), il dispositivo della pronuncia, l'oggetto e l'apertura
del documento di prassi. Il passo è sempre un tratto continuo del testo letto: lo verifica ``letterale``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

LUNGHEZZA = 1500
_LATINI = (r"(?:quinquiesdecies|sexiesdecies|septiesdecies|octiesdecies|quaterdecies|terdecies|duodecies|undecies|"
           r"nonies|quinquies|septies|sexies|octies|novies|decies|quater|bis|ter)")


@dataclass(frozen=True)
class Passo:
    testo: str          # tratto letterale
    che_cosa: str       # «art. 5», «dispositivo», «apertura del documento»
    troncato: bool      # il documento (o l'articolo) prosegue oltre il passo


def _spazi(testo: str) -> str:
    return " ".join(str(testo or "").split())


def letterale(passo: str, testo: str) -> bool:
    """Il passo è un tratto continuo del testo letto (a parità di spazi e a capo)."""
    p = _spazi(passo)
    return bool(p) and p in _spazi(testo)


def _taglia(testo: str, limite: int = LUNGHEZZA) -> tuple[str, bool]:
    testo = _spazi(testo)
    if len(testo) <= limite:
        return testo, False
    tratto = testo[:limite]
    fine = max(tratto.rfind(". "), tratto.rfind("; "), tratto.rfind(": "))
    return (tratto[: fine + 1] if fine > limite // 2 else tratto.rsplit(" ", 1)[0]), True


def _comma(testo_articolo: str, comma: str) -> str:
    """Il comma numerato «N.» dell'articolo, fino al comma successivo."""
    m = re.fullmatch(r"(\d+)(" + _LATINI + r")?", comma)
    if not m:
        return ""
    etichetta = m.group(1) + (r"\s*-\s*" + m.group(2) if m.group(2) else "")
    testo = "\n" + testo_articolo
    inizio = re.search(rf"\n\s*(?:\(\(\s*)?{etichetta}\.(?!\d)\s", testo)
    if not inizio:
        return ""
    seguente = re.search(rf"\n\s*(?:\(\(\s*)?\d+(?:\s*-\s*{_LATINI})?\.(?!\d)\s", testo[inizio.end():])
    return testo[inizio.start(): inizio.end() + seguente.start() if seguente else len(testo)].strip()


def _finestra(testo: str, parole: tuple[str, ...]) -> str:
    """Il capoverso che contiene più parole della domanda (radici di cinque lettere), con quello che segue."""
    radici = [p[:5] for p in parole if len(p) >= 5]
    if not radici:
        return ""
    capoversi = [c for c in testo.split("\n") if c.strip()]
    punti = [sum(1 for r in radici if r in c.lower()) for c in capoversi]
    if not punti or max(punti) < min(2, len(radici)):
        return ""
    i = punti.index(max(punti))
    return "\n".join(capoversi[i: i + 6])


def scegli(documento, *, articolo: str = "", comma: str = "", parole: tuple[str, ...] = ()) -> Passo | None:
    """Il passo pertinente del documento; None se l'articolo chiesto non c'è (non si ripiega su un altro)."""
    testo = documento.testo
    if documento.articoli:
        voluto = articolo or documento.articoli[0]["numero"]
        scelto = next((a for a in documento.articoli if a["numero"] == voluto), None)
        if scelto is None:
            return None
        corpo, che_cosa = scelto["testo"], f"art. {_leggibile(voluto)}"
        if articolo and comma:
            tratto = _comma(corpo, comma)
            if tratto:
                corpo, che_cosa = tratto, f"art. {_leggibile(voluto)}, comma {_leggibile(comma)}"
        passo, troncato = _taglia(corpo)
        return Passo(passo, che_cosa, troncato) if letterale(passo, testo) else None
    if documento.fonte == "consulta":
        segno = list(re.finditer(r"(?i)per\s+questi\s+motivi", testo))
        if segno:
            passo, troncato = _taglia(testo[segno[-1].start():])
            if letterale(passo, testo):
                return Passo(passo, "dispositivo", troncato)
    pertinente = _finestra(testo, parole)
    if pertinente:
        passo, troncato = _taglia(pertinente)
        if letterale(passo, testo):
            return Passo(passo, "passo pertinente", True)
    oggetto = re.search(r"(?i)\boggetto\s*:", testo[:6000])
    passo, troncato = _taglia(testo[oggetto.start():] if oggetto else testo)
    return Passo(passo, "apertura del documento", troncato) if letterale(passo, testo) else None


def _leggibile(numero: str) -> str:
    m = re.fullmatch(r"(\d+)([a-z]+)?", numero)
    return f"{m.group(1)}-{m.group(2)}" if m and m.group(2) else numero


__all__ = ["Passo", "letterale", "scegli"]
