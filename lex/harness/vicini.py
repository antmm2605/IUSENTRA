"""Riconoscimento dello strumento per vicini più prossimi (variante F): embeddinggemma e voto pesato sugli esempi.

L'indice contiene gli esempi etichettati del classificatore (regole.jsonl + materie.jsonl: testo, regola, lato), già
filtrati dai nomi dello studio e dai banchi del valutatore; si costruisce con
~/iusentra-controlli/lex/classificatore/vicini/costruisci_indice.py e si indica con LEX_VICINI_INDICE (cartella con
vettori.npy ed etichette.json). Senza indice, o senza risposta dal servizio di embedding entro LEX_VICINI_TIMEOUT
(predefinito LIMITE_CHAT, misurato sotto carico), la variante non risponde e decidono le regole, e il log lo dice. Non può inventare: propone solo regole degli esempi.

Voto: i K vicini più simili (coseno) votano con peso sim**P; la confidenza è la quota del voto della prima regola, ma
vale zero se il vicino migliore è sotto SOGLIA_SIMILITUDINE (domanda lontana da ogni esempio). I negativi degli esempi
(domande vaghe o fuori materia) votano per «nessuna regola». Taratura sulla validazione del classificatore (934 frasi,
indice dei soli esempi di addestramento, 25/11): K=12, P=8; prima regola esatta 67,6%, giusta fra le prime tre 84,9%;
con confidenza da 0,5 in su (35% delle domande) esatta all'87,8%.
"""
from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request

from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

_log = logging.getLogger(__name__)

PREFISSO = "task: sentence similarity | query: "
K = int(os.environ.get("LEX_VICINI_K", "12"))
P = float(os.environ.get("LEX_VICINI_POTENZA", "8"))
SOGLIA_SIMILITUDINE = float(os.environ.get("LEX_VICINI_SOGLIA_SIM", "0.55"))
SOGLIA_ALTA = float(os.environ.get("LEX_VICINI_SOGLIA", "0.50"))
#: Limite della chiamata di embedding per una domanda in chat, servizio caldo (LEX_VICINI_TIMEOUT lo cambia).
#: Misura del 09/12/2026 sull'8080 (RTX 3060, embeddinggemma:300m e iusentra-lex:9b caricati, OLLAMA_NUM_PARALLEL=2,
#: gateway Docker con 2 posti): a GPU libera 30-100 ms; con il 9B che scrive e lotti di embedding in corso fino a 6 s,
#: per cui il vecchio limite di 2 s faceva tornare Lex alle sole regole. Il gateway risponde 503 quando i posti sono
#: occupati: si ritenta entro lo stesso limite invece di rinunciare (e un 503 non mette il servizio in pausa).
LIMITE_CHAT = 10.0
from .attesa import EMBEDDING as _SERVIZIO  # noqa: E402  (avvio a freddo, ritardi e pausa del servizio di embedding)


@dataclass(frozen=True)
class EsitoVicini:
    regola: str | None
    lato: str | None
    confidenza: float
    candidati: tuple[str, ...]           # le regole successive per voto (id esistenti), in ordine
    similitudine: float                  # coseno del vicino migliore
    quote: tuple[float, ...] = ()        # quota del voto di ogni candidato, nello stesso ordine dei candidati
    senza_regola: float = 0.0            # quota del voto degli esempi negativi (domande vaghe o fuori materia)

    @property
    def alta(self) -> bool:
        return self.regola is not None and self.confidenza >= SOGLIA_ALTA


def url() -> str:
    """L'indirizzo del servizio di significato: quello indicato, altrimenti l'Ollama dell'installazione.

    In produzione ``LEX_EMBED_URL`` è vuota e il servizio è l'Ollama dello stesso stack (``PCT_LOCAL_AI_BASE_URL``): prima
    si cercava su 127.0.0.1 dentro il contenitore e il riconoscimento per significato non rispondeva mai (26/12/2026)."""
    for nome in ("LEX_VICINI_URL", "LEX_EMBED_URL", "PCT_LOCAL_AI_BASE_URL", "OLLAMA_BASE_URL", "OLLAMA_URL"):
        if valore := os.environ.get(nome, "").strip():
            return valore.rstrip("/").split("/api", 1)[0]
    return "http://127.0.0.1:11434"


def limite_chat() -> float:
    """Secondi per l'embedding di una domanda in chat: LEX_VICINI_TIMEOUT, altrimenti LIMITE_CHAT."""
    from .in_chiamata import significati

    try:
        return significati(float(os.environ.get("LEX_VICINI_TIMEOUT", "") or LIMITE_CHAT))
    except ValueError:
        return significati(LIMITE_CHAT)


def embed(testi: list[str], timeout: float = 30.0, *, priorita: str = "", consegne: tuple[str, ...] = (PREFISSO,)):
    """Vettori normalizzati dei testi. ``timeout`` vale per tutta la chiamata; se il servizio risponde «occupato» (503)
    si ritenta entro lo stesso tempo. ``priorita="chat"`` chiede al gateway di passare davanti ai lotti in sfondo.
    ``consegne``: come il modello deve leggere le frasi; con più consegne escono prima tutte le frasi con la prima, poi
    tutte con la seconda e così via, in una sola chiamata."""
    import numpy as np

    da_leggere = [consegna + t.strip() for consegna in consegne for t in testi]
    vettori = []
    fine = time.monotonic() + timeout
    intestazioni = {"Content-Type": "application/json"}
    if priorita:
        intestazioni["X-Iusentra-Priorita"] = priorita
    for i in range(0, len(da_leggere), 32):
        corpo = {"model": os.environ.get("LEX_VICINI_MODELLO", "embeddinggemma:300m"),
                 "input": da_leggere[i:i + 32]}
        dati = json.dumps(corpo).encode("utf-8")
        while True:
            resto = fine - time.monotonic()
            if resto <= 0:
                raise TimeoutError(f"embedding non arrivato entro {timeout:g} s")
            req = urllib.request.Request(url() + "/api/embed", data=dati, headers=intestazioni)
            try:
                with urllib.request.urlopen(req, timeout=resto) as r:
                    vettori += json.loads(r.read())["embeddings"]
                break
            except urllib.error.HTTPError as exc:
                if exc.code != 503:
                    raise
                exc.close()
                time.sleep(min(0.2, max(fine - time.monotonic(), 0.0)))
    m = np.asarray(vettori, dtype=np.float32)
    return m / np.maximum(np.linalg.norm(m, axis=1, keepdims=True), 1e-9)


@lru_cache(maxsize=2)
def _indice(cartella: str):
    import numpy as np

    c = Path(cartella)
    vettori = np.load(c / "vettori.npy").astype(np.float32)
    etichette = json.loads((c / "etichette.json").read_text(encoding="utf-8"))
    return vettori, etichette["regole"], etichette["lati"]


# Dove si cerca l'indice se LEX_VICINI_INDICE non è indicata: nel codice (se viene distribuito con l'applicazione), nei
# dati dell'applicazione. Il primo che esiste vale; nessuno: la variante non risponde (sole regole).
CARTELLE_PREDEFINITE = (Path(__file__).parent / "dati" / "indice_vicini", Path("/data/lex/indice_vicini"))


def cartella_indice() -> str:
    """La cartella dell'indice: LEX_VICINI_INDICE (anche vuota o «0» per spegnere), altrimenti la prima predefinita che c'è."""
    indicata = os.environ.get("LEX_VICINI_INDICE")
    if indicata is not None:
        c = indicata.strip()
        return c if c not in ("", "0") and (Path(c) / "vettori.npy").is_file() else ""
    return next((str(c) for c in CARTELLE_PREDEFINITE if (c / "vettori.npy").is_file()), "")


def attivo() -> bool:
    return bool(cartella_indice())


def apri() -> None:
    """Porta in memoria l'indice degli esempi prima della prima domanda (``preparazione.py``)."""
    _indice(cartella_indice())


@lru_cache(maxsize=2)
def _regole_note(cartella: str) -> frozenset[str]:
    return frozenset(r for r in _indice(cartella)[1] if r)


def conosce(regola: str) -> bool:
    """L'indice ha esempi etichettati con questa regola? Una regola aggiunta al catalogo dopo la costruzione dell'indice
    non ne ha: i vicini non possono votarla né smentirla. Senza indice o con l'indice illeggibile non si può dire che
    manchi: True (nel dubbio i vicini restano un segnale)."""
    cartella = cartella_indice()
    if not cartella:
        return True
    try:
        return regola in _regole_note(cartella)
    except (OSError, ValueError, KeyError):
        return True


def vota(vettore, vettori, regole, lati, validi: frozenset[str] | None = None) -> EsitoVicini:
    import numpy as np

    sim = vettori @ vettore
    k = min(K, len(sim))
    migliori = np.argpartition(-sim, k - 1)[:k]
    voti: dict[str | None, float] = defaultdict(float)
    for i in migliori:
        r = regole[i]
        if validi is not None and r is not None and r not in validi:
            continue
        voti[r] += max(float(sim[i]), 0.0) ** P
    if not voti:
        return EsitoVicini(None, None, 0.0, (), float(sim.max()))
    ordine = sorted(voti.items(), key=lambda kv: -kv[1])
    totale = sum(voti.values()) or 1.0
    primo, peso = ordine[0]
    massimo = float(sim[migliori].max())
    conf = peso / totale if massimo >= SOGLIA_SIMILITUDINE else 0.0
    altri = [(r, p) for r, p in ordine if r is not None and r != primo][:4]
    return EsitoVicini(primo, lati.get(primo) if primo else None, round(conf, 3), tuple(r for r, _ in altri), round(massimo, 3),
                       tuple(round(p / totale, 3) for _, p in altri), round(voti.get(None, 0.0) / totale, 3))


@lru_cache(maxsize=512)
def _riconosci(testo: str, cartella: str, timeout: float) -> EsitoVicini | None:
    from .classificatore import _id_validi

    inizio = time.monotonic()
    limite = _SERVIZIO.limite(timeout)
    try:
        vettori, regole, lati = _indice(cartella)
        v = embed([testo], timeout=limite, priorita="chat")[0]
    except (OSError, ValueError, KeyError) as exc:
        _SERVIZIO.fallita(exc)
        _log.warning("vicini più prossimi non disponibili dopo %.1f s (limite %.1f s, LEX_VICINI_TIMEOUT): %s; "
                     "restano le sole regole", time.monotonic() - inizio, limite, exc)
        return None
    _SERVIZIO.riuscita()
    return vota(v, vettori, regole, lati, _id_validi())


def riconosci(testo: str) -> EsitoVicini | None:
    """L'esito dei vicini più prossimi, o None se l'indice o il servizio di embedding non ci sono."""
    if not attivo() or not testo or not testo.strip() or _SERVIZIO.in_pausa():
        return None
    esito = _riconosci(testo.strip(), cartella_indice(), limite_chat())
    if esito is None:
        _riconosci.cache_clear()
    return esito


def azzera() -> None:
    _SERVIZIO.azzera()
    _riconosci.cache_clear()
    _indice.cache_clear()
