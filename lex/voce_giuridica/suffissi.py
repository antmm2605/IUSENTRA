"""Suffissi latini degli articoli inseriti dopo («bis», «undecies», «vicies semel»), come li scrive la legge.

Un solo elenco per chi legge un articolo detto o scritto. Con un elenco incompleto «articolo 281 undecies c.p.c.»
veniva letto come articolo 281 e la risposta riguardava un'altra norma (trovato il 28/12/2026).

Base: forme realmente usate negli atti pubblicati su Normattiva (``lex/conoscenza/dati/struttura_atti.json``): lo
verifica ``tests/test_lex_suffissi_articoli.py`` su tutti gli articoli dell'albero.
"""
from __future__ import annotations

import re

SUFFISSI = (
    "bis", "ter", "quater", "quinquies", "sexies", "septies", "octies", "novies", "nonies", "decies", "undecies", "duodecies",
    "terdecies", "quaterdecies", "quinquiesdecies", "quindecies", "sexiesdecies", "sexdecies", "septiesdecies", "octiesdecies",
    "duodevicies", "noviesdecies", "undevicies", "bisdecies", "vicies", "tricies",
)
_AGGIUNTE = "semel|bis|ter|quater|quinquies|sexies|septies|octies|novies"
# I più lunghi davanti: «quinquiesdecies» non si ferma a «quinquies».
ALTERNATIVE = rf"(?:vicies|tricies)\s?(?:{_AGGIUNTE})|" + "|".join(sorted(SUFFISSI, key=len, reverse=True))
# «281 undecies», «473 bis 12», «135 vicies semel»: come escono dal riconoscimento della voce, senza segni.
ARTICOLO_DETTO = rf"\d{{1,5}}(?:\s(?:{ALTERNATIVE})(?:\s\d{{1,2}})?)?"


# Lo stesso numero ha due nomi: la Gazzetta stampa «2545-sexiesdecies», l'indice di Normattiva «2545-sexdecies».
_DUE_NOMI = {"quinquiesdecies": "quindecies", "sexiesdecies": "sexdecies", "octiesdecies": "duodevicies", "noviesdecies": "undevicies"}


def nomi_articolo(chiave: str) -> tuple[str, ...]:
    """Tutti i nomi con cui un archivio può avere questo articolo: «2545quinquiesdecies» e «2545quindecies»."""
    doppi = {**_DUE_NOMI, **{corto: lungo for lungo, corto in _DUE_NOMI.items()}}
    return tuple(dict.fromkeys((chiave, re.sub(r"[a-z]+", lambda m: doppi.get(m[0], m[0]), chiave))))


def stesso_articolo(uno: str, altro: str) -> bool:
    """«2545sexiesdecies» e «2545sexdecies» sono lo stesso articolo."""
    def unico(chiave: str) -> str:
        return re.sub(r"[a-z]+", lambda m: _DUE_NOMI.get(m[0], m[0]), chiave)

    return bool(uno) and unico(uno) == unico(altro)


def attaccato(articolo: str) -> str:
    """«473 bis 12» → «473bis.12», «135 vicies semel» → «135viciessemel»: la forma usata negli archivi."""
    return re.sub(r"^(\d+[a-z]+)(\d+)$", r"\1.\2", re.sub(r"\s+", "", articolo))
