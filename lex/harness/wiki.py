"""Riconoscimento dell'istituto dalle schede di istituto (memoria giuridica approvata): varianti W e WM.

L'indice si costruisce con ~/iusentra-controlli/lex/classificatore/wiki/costruisci_indice.py dalle schede del branch
schede-istituto (lettura sola) e da sinonimi e situazioni delle regole collegate; si indica con LEX_WIKI_INDICE (cartella
con vettori.npy e schede.json). Ogni scheda ha più vettori embeddinggemma (titolo, sintesi e sinonimi; ogni situazione da
cliente; frase di esempio; presupposti e rimedi): la somiglianza della scheda è la migliore fra i suoi vettori, sommata
a BM25 sui campi testuali (peso ALFA, BM25 normalizzato sul migliore della domanda). La confidenza è la quota della
prima scheda in un softmax a temperatura T sulle prime cinque. Dalla scheda si passa alle regole collegate.
Senza indice o senza embedding entro LEX_VICINI_TIMEOUT la variante non risponde e decidono le regole.
Taratura sulla validazione del classificatore (863 domande con regola, 25/11): la prima scheda contiene la regola giusta
nel 64,3% dei casi, le prime tre nell'83,1%; ALFA=0,15, T=0,06: confidenza da 0,5 nel 50% delle domande, esatta all'84,6%.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re

from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

_log = logging.getLogger(__name__)

ALFA = float(os.environ.get("LEX_WIKI_ALFA", "0.15"))
T = float(os.environ.get("LEX_WIKI_TEMPERATURA", "0.06"))
SOGLIA_ALTA = float(os.environ.get("LEX_WIKI_SOGLIA", "0.5"))
_VUOTE = frozenset("il lo la i gli le l un una uno di del della dello dei delle degli a al alla ai alle da dal dalla in nel "
                   "nella su sul sulla per con e ed o d che non mi ci si ho ha hanno è sono come cosa quando dove quale "
                   "quali posso devo può mio mia miei mie suo sua".split())


@dataclass(frozen=True)
class Scheda:
    id: str
    titolo: str
    regole: tuple[str, ...]
    breve: str


@dataclass(frozen=True)
class EsitoWiki:
    schede: tuple[Scheda, ...]          # le prime schede, dalla più vicina
    punteggi: tuple[float, ...]
    confidenza: float                   # quota della prima scheda

    @property
    def alta(self) -> bool:
        return bool(self.schede) and self.confidenza >= SOGLIA_ALTA


def _parole(t: str) -> list[str]:
    from .norme import piano

    return [p[:6] for p in re.findall(r"[a-z0-9]+", piano(t)) if p not in _VUOTE and len(p) > 1]


@lru_cache(maxsize=2)
def _indice(cartella: str):
    import numpy as np

    c = Path(cartella)
    dati = json.loads((c / "schede.json").read_text(encoding="utf-8"))
    schede = [Scheda(s["id"], s["titolo"], tuple(s["regole"]), s["breve"]) for s in dati["schede"]]
    vettori = np.load(c / "vettori.npy").astype(np.float32)
    appartiene = np.asarray(dati["vettore_scheda"], dtype=np.int64)
    documenti = [Counter(_parole(s["bm25"])) for s in dati["schede"]]
    df: Counter = Counter()
    for d in documenti:
        df.update(d.keys())
    n = len(documenti)
    idf = {p: math.log(1 + (n - k + 0.5) / (k + 0.5)) for p, k in df.items()}
    lunghezza = [sum(d.values()) for d in documenti]
    media = sum(lunghezza) / max(1, n)
    return schede, vettori, appartiene, documenti, idf, lunghezza, media


def _bm25(domanda: list[str], documenti, idf, lunghezza, media, k1: float = 1.2, b: float = 0.75):
    out = []
    for d, L in zip(documenti, lunghezza):
        s = 0.0
        for p in set(domanda):
            f = d.get(p, 0)
            if f:
                s += idf.get(p, 0.0) * f * (k1 + 1) / (f + k1 * (1 - b + b * L / media))
        out.append(s)
    return out


def classifica_vettore(testo: str, v, indice) -> EsitoWiki:
    import numpy as np

    schede, vettori, appartiene, documenti, idf, lunghezza, media = indice
    sim = vettori @ v
    migliore = np.full(len(schede), -1.0, dtype=np.float32)
    np.maximum.at(migliore, appartiene, sim)
    bm = np.asarray(_bm25(_parole(testo), documenti, idf, lunghezza, media), dtype=np.float32)
    if bm.max() > 0:
        bm = bm / bm.max()
    totale = migliore + ALFA * bm
    ordine = np.argsort(-totale)[:5]
    top = totale[ordine]
    pesi = np.exp((top - top[0]) / T)
    return EsitoWiki(tuple(schede[i] for i in ordine), tuple(round(float(x), 4) for x in top),
                     round(float(pesi[0] / pesi.sum()), 3))


CARTELLE_PREDEFINITE = (Path(__file__).parent / "dati" / "indice_schede", Path("/data/lex/indice_schede"))


def cartella_indice() -> str:
    """LEX_WIKI_INDICE (vuota o «0» per spegnere), altrimenti la prima cartella predefinita che contiene l'indice."""
    indicata = os.environ.get("LEX_WIKI_INDICE")
    if indicata is not None:
        c = indicata.strip()
        return c if c not in ("", "0") and (Path(c) / "schede.json").is_file() else ""
    return next((str(c) for c in CARTELLE_PREDEFINITE if (c / "schede.json").is_file()), "")


def attivo() -> bool:
    return bool(cartella_indice())


@lru_cache(maxsize=512)
def _cerca(testo: str, cartella: str, timeout: float) -> EsitoWiki | None:
    import time

    from .attesa import EMBEDDING
    from .vicini import embed

    inizio = time.monotonic()
    limite = EMBEDDING.limite(timeout)
    try:
        indice = _indice(cartella)
        v = embed([testo], timeout=limite, priorita="chat")[0]
    except (OSError, ValueError, KeyError) as exc:
        EMBEDDING.fallita(exc)
        _log.warning("schede di istituto non disponibili dopo %.1f s (limite %.1f s, LEX_VICINI_TIMEOUT): %s; "
                     "restano le sole regole", time.monotonic() - inizio, limite, exc)
        return None
    EMBEDDING.riuscita()
    return classifica_vettore(testo, v, indice)


def cerca(testo: str) -> EsitoWiki | None:
    from .attesa import EMBEDDING

    if not attivo() or not testo or not testo.strip() or EMBEDDING.in_pausa():
        return None
    from .vicini import limite_chat

    esito = _cerca(testo.strip(), cartella_indice(), limite_chat())
    if esito is None:
        _cerca.cache_clear()
    return esito


def azzera() -> None:
    from .attesa import EMBEDDING

    EMBEDDING.azzera()
    _cerca.cache_clear()
    _indice.cache_clear()
