"""Il modello di decisione: di quale argomento parla la frase, e con quale percentuale di certezza.

Richiesta dell'avvocato del 26/12/2026: un modello piccolo e veloce che «in base alla percentuale passa la risposta
corretta». Non scrive nulla: sceglie una delle voci già pronte e verificate con le norme.

- certezza alta (``sicura``): Lex risponde subito;
- certezza buona (``probabile``): risponde e in testa dice che cosa ha capito, con le altre voci a disposizione;
- meno: chiede «intende questo o quello?»; se nemmeno le prime sono vicine, dice che non ha capito.

La percentuale nasce da due letture. La prima è una rete di un solo strato sopra il modello dei significati già in uso
(``vicini.embed``), addestrata da ``scripts/addestra_decisione.py`` su migliaia di frasi inventate: nessun dato dello
studio. La frase si legge con tre consegne diverse (``CONSEGNE``) e i tre punteggi si sommano. Se non basta, il modello di
Lex AI (``giudice.pesi``), quando è già in memoria, legge la frase accanto alle nove voci in testa, ognuna con le due
storie di studio più simili, e dà il suo peso a ciascuna. Gli argomenti gemelli (``dati/gemelli.txt``) contano insieme: rispondono alla
stessa domanda. Le soglie e la loro misura su frasi mai viste sono in ``docs/LEX_COLLOQUIO_VOCALE.md``.
"""
from __future__ import annotations

import logging
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

from .vicini import PREFISSO

DATI = Path(__file__).parent / "dati"
PESI = DATI / "decisione.npz"
GEMELLI = DATI / "gemelli.txt"
CONSEGNE = (PREFISSO, "task: classification | query: Problema giuridico raccontato da un cliente all'avvocato: ",
            "title: problema legale | text: ")
CANDIDATI = 9            # le voci lette dal giudice: una cifra ciascuna
STORIE = 2               # le storie di studio più simili accanto a ogni voce
PESO_PRIMA = 0.5         # quando c'è la seconda lettura la prima, troppo sicura di sé, conta la metà
PESO_GIUDICE = 0.5       # quanto conta la seconda lettura
PESO_STORIA = 1.5      # quanto conta, con tre letture, la somiglianza con la storia più vicina
PARTENZA_PRECISI = -0.6  # gli argomenti dei lotti sono casi precisi e più rari: a parità di lettura vince quello comune
NESSUNA = 0.05           # peso di partenza di «nessuno di questi»
# Soglie (certezza alta, certezza buona), misurate su 476 frasi mai viste con 1.296 argomenti (27/12/2026). Certezza alta:
# la prima voce è giusta 99 volte su 100. Certezza buona: 90 volte su 100, 98 contando le due alternative che Lex tiene a
# disposizione. Sotto si chiede. Misure nel documento del colloquio.
UNA_LETTURA = (0.90, 0.55)
DUE_LETTURE = (0.80, 0.50)
CHIEDE = 0.45            # certezza della prima voce rimasta quando un confine toglie quella letta: Lex chiede, non risponde
CONTESA = 0.25           # le regole hanno già delle scelte loro: il modello propone le sue solo da qui
VICINA = 0.06            # sotto, nemmeno la prima voce è vicina: non si propone niente
FUORI = ("_studio", "_vita", "_conversazione")  # agenda e pratiche, fatti di tutti i giorni, battute: non è diritto
_scartate: ContextVar[frozenset[str]] = ContextVar("voci_scartate", default=frozenset())
_log = logging.getLogger(__name__)


@contextmanager
def senza(regole):
    """Dentro il blocco queste voci non si propongono più: chi parla ha detto «nessuna di queste» (27/12/2026)."""
    prima = _scartate.set(frozenset(regole))
    try:
        yield
    finally:
        _scartate.reset(prima)


def scartata(regola: str | None) -> bool:
    return regola in _scartate.get()


@dataclass(frozen=True)
class Decisione:
    """``certezza`` è la probabilità dell'argomento con i suoi gemelli; ``altre`` sono le voci seguenti, senza gemelli."""
    regola: str
    certezza: float
    altre: tuple[tuple[str, float], ...] = ()
    fuori: float = 0.0        # probabilità che non sia una questione di diritto
    due_letture: bool = False
    tolta: str = ""           # la voce letta per prima, se un confine l'ha tolta: le altre sono un ripiego

    @property
    def di_diritto(self) -> bool:
        return self.regola not in FUORI

    @property
    def sicura(self) -> bool:
        """Misurata oltre il 99% di risposte giuste: Lex risponde senza chiedere conferma."""
        return self.certezza >= (DUE_LETTURE if self.due_letture else UNA_LETTURA)[0]

    @property
    def probabile(self) -> bool:
        """Misurata intorno al 90%: Lex risponde dicendo in testa che cosa ha capito, con le alternative."""
        return self.certezza >= (DUE_LETTURE if self.due_letture else UNA_LETTURA)[1]


@lru_cache(maxsize=1)
def _modello():
    """I pesi (consegna, argomento, numeri), gli argomenti e la scala; nel file i pesi stanno in un byte per numero."""
    import numpy as np

    with np.load(PESI, allow_pickle=False) as dati:
        pesi = dati["pesi"].astype(np.float32) * dati["misure"][..., None]
        return pesi, [str(r) for r in dati["regole"]], float(dati["scala"])


@lru_cache(maxsize=1)
def _partenza():
    """Il punteggio di partenza di ogni argomento, prima di leggere la frase (``PARTENZA_PRECISI``)."""
    import numpy as np

    from . import argomenti

    precisi = {regola for _, regola in argomenti.racconti()}
    return np.array([PARTENZA_PRECISI if r in precisi else 0.0 for r in _modello()[1]], dtype=np.float32)


@lru_cache(maxsize=1)
def _storie():
    """Le storie di studio in forma breve: vettori ridotti, argomento di ciascuna, posto fra gli esempi, riduzione."""
    import numpy as np

    with np.load(PESI, allow_pickle=False) as dati:
        return dati["storie"].astype(np.float32), dati["argomento"], dati["posto"], dati["riduzione"].astype(np.float32)


@lru_cache(maxsize=1)
def _testi() -> tuple[str, ...]:
    from .voci_vicine import esempi

    return tuple(t for t, _ in esempi())


@lru_cache(maxsize=1)
def casi() -> dict[str, str]:
    """Per ogni argomento la frase di studio più chiara: accanto al nome della voce aiuta il giudice."""
    import numpy as np

    with np.load(PESI, allow_pickle=False) as dati:
        return {str(r): str(c) for r, c in zip(dati["regole"], dati["casi"], strict=True)}


@lru_cache(maxsize=1)
def gemelli() -> dict[str, frozenset[str]]:
    """Per ogni argomento che ne ha, il gruppo degli argomenti con la stessa risposta (compreso se stesso)."""
    gruppi = (frozenset(r.split()) for r in GEMELLI.read_text(encoding="utf-8").splitlines()
              if r.strip() and not r.startswith("#"))
    return {regola: gruppo for gruppo in gruppi for regola in gruppo}


def _unitari(letture):
    """Le letture della frase, una per consegna, portate alla stessa lunghezza."""
    import numpy as np

    righe = np.atleast_2d(np.asarray(letture, dtype=np.float32))
    return righe / np.maximum(np.linalg.norm(righe, axis=1, keepdims=True), 1e-9)


def simili(lettura, argomenti: list[str]) -> list[list[str]]:
    """Per ogni argomento le storie di studio più simili alla frase (``lettura``: la prima consegna)."""
    storie, di_chi, posto, riduzione = _storie()
    corta = _unitari(lettura)[0] @ riduzione
    vicinanza = storie @ corta
    numero = {r: i for i, r in enumerate(_modello()[1])}
    trovate = []
    for argomento in argomenti:
        sue = (di_chi == numero[argomento]).nonzero()[0]
        migliori = sue[(-vicinanza[sue]).argsort()[:STORIE]]
        trovate.append([_testi()[int(posto[i])] for i in migliori])
    return trovate


def _somiglianza(frase, quanti: int):
    """Per ogni argomento la somiglianza con la sua storia più vicina; chi non ha storie prende la media degli altri."""
    import numpy as np

    storie, di_chi, _, riduzione = _storie()
    corta = _unitari(frase @ riduzione)[0]
    vicine = np.full(quanti, -np.inf, dtype=np.float32)
    np.maximum.at(vicine, di_chi, _storie_unitarie() @ corta)
    conosciute = np.isfinite(vicine)
    return np.where(conosciute, vicine, vicine[conosciute].mean() if conosciute.any() else 0.0)


@lru_cache(maxsize=1)
def _storie_unitarie():
    return _unitari(_storie()[0])


def apri() -> None:
    """Porta in memoria pesi, storie e casi prima della prima domanda (``preparazione.py``)."""
    import numpy as np

    pesi = _modello()[0]
    probabilita(np.ones((pesi.shape[0], pesi.shape[2]), dtype=np.float32))
    _testi()
    casi()
    gemelli()


def probabilita(letture) -> list[tuple[str, float]]:
    """Gli argomenti dal più probabile, con la percentuale della prima lettura; ``letture``: la frase letta con ciascuna
    delle ``CONSEGNE``. Conta anche quanto la frase somiglia alla storia più vicina di ciascun argomento: su 539 frasi mai
    viste il primo posto giusto passa dall'87,6% all'89,4% (27/12/2026). Gli argomenti precisi partono un poco indietro:
    su 1.425 frasi mai viste il primo posto giusto passa dall'86,0% all'86,7% e gli errori sopra il 90% di certezza calano
    dal 2,3% all'1,5%."""
    import numpy as np

    pesi, regole, scala = _modello()
    frasi = _unitari(letture)
    punti = np.einsum("cad,cd->a", pesi[:len(frasi)], frasi) + PESO_STORIA * _somiglianza(frasi[0], len(regole))
    punti = scala / len(frasi) ** 0.5 * punti + _partenza()
    quote = np.exp(punti - punti.max())
    quote /= quote.sum()
    return [(regole[int(i)], float(quote[int(i)])) for i in (-quote).argsort()]


def _insieme(prime: list[tuple[str, float]], pesi: list[float] | None) -> list[tuple[str, float]]:
    """Le percentuali delle due letture unite («nessuno di questi» toglie la sua parte); senza giudice restano le prime."""
    import math

    if pesi is None:
        return prime
    punti = [PESO_PRIMA * math.log(p + 1e-9) + PESO_GIUDICE * g for (_, p), g in zip(prime, pesi[1:], strict=True)]
    punti.append(math.log(NESSUNA) + PESO_GIUDICE * pesi[0])
    massimo = max(punti)
    quote = [math.exp(p - massimo) for p in punti]
    totale = sum(quote)
    return [(r, q / totale) for (r, _), q in zip(prime, quote[:-1], strict=True)]


def fuori_dal_diritto(quote: list[tuple[str, float]]) -> float:
    """Quanto la prima lettura crede che la frase non chieda la legge: agenda, vita quotidiana, battute."""
    return sum(p for r, p in quote if r in FUORI)


def unisci(prime: list[tuple[str, float]], pesi: list[float] | None = None, *, fuori: float = 0.0) -> Decisione | None:
    """La decisione dalle prime voci e, se c'è, dal parere del giudice (``pesi[0]`` è «nessuno di questi»)."""
    if not prime:
        return None
    punti = dict(_insieme(prime, pesi))
    gruppi = gemelli()
    certezze = {r: sum(punti.get(g, 0.0) for g in gruppi.get(r, (r,))) for r in punti}
    ordine = sorted(punti, key=lambda r: (-round(certezze[r], 6), -punti[r]))
    distinte: list[str] = []
    for regola in ordine:
        if not any(regola in gruppi.get(gia, ()) for gia in distinte):
            distinte.append(regola)
    return Decisione(distinte[0], certezze[distinte[0]], tuple((r, certezze[r]) for r in distinte[1:]),
                     fuori, pesi is not None)


def impronta(esempi: list[tuple[str, str]]) -> str:
    """Riconosce se il modello è stato addestrato sulle frasi di oggi."""
    import hashlib

    return hashlib.sha256("\n".join(f"{r}\t{t}" for t, r in esempi).encode()).hexdigest()[:16]


def _nome(regola: str) -> str:
    from .voci_vicine import nome_della_regola

    return {"_studio": "lavoro dello studio legale (agenda, pratiche, clienti)",
            "_vita": "vita di tutti i giorni, nessun problema legale",
            "_conversazione": "battuta della conversazione"}.get(regola) or nome_della_regola(regola)


_ultime: dict[tuple[str, frozenset[str]], Decisione] = {}  # nello stesso turno la stessa frase si decide una volta sola


def _senza_scartate(quote: list[tuple[str, float]]) -> list[tuple[str, float]]:
    """Le percentuali senza le voci che chi parla ha già rifiutato: il resto torna a fare cento."""
    if not _scartate.get():
        return quote
    restano = [(r, p) for r, p in quote if not scartata(r)]
    totale = sum(p for _, p in restano) or 1.0
    return [(r, p / totale) for r, p in restano]


def _dentro_i_confini(domanda: str, quote: list[tuple[str, float]]) -> list[tuple[str, float]]:
    """Senza le voci che con quelle parole non rispondono mai (``dati/confini.txt``: «si spaccia per me» non è spaccio). Le
    altre tengono la loro percentuale: togliere una voce non rende le altre più certe. Se però la voce tolta era quella che
    il modello leggeva («mi è stato rubato il telefono» letto come acquisto di merce rubata), le altre salgono quanto basta
    perché Lex chieda fra quelle, mai fino a rispondere da solo."""
    from .fattispecie.materia_base import confini
    from .norme import piano

    t = piano(domanda)
    restano = [(r, p) for r, p in quote if r not in confini() or not re.search(confini()[r], t)]
    if quote and restano and quote[0] != restano[0] and quote[0][1] >= UNA_LETTURA[1] and restano[0][0] not in FUORI:
        salita = max(1.0, CHIEDE / max(restano[0][1], 1e-9))
        return [(r, p if r in FUORI else p * salita) for r, p in restano]
    return restano


def _voce_tolta(domanda: str, letture) -> str:
    """La voce che il modello leggeva per prima, se i confini l'hanno esclusa; "" altrimenti."""
    quote = _senza_scartate(probabilita(letture))
    if not quote or quote[0][1] < UNA_LETTURA[1]:
        return ""
    restano = _dentro_i_confini(domanda, quote)
    return "" if restano and restano[0][0] == quote[0][0] else quote[0][0]


def presente() -> bool:
    """Il modello di decisione è installato con il programma (lo dice lo stato di Lex)."""
    return PESI.is_file()


def decidi(domanda: str) -> Decisione | None:
    """Di che cosa parla la frase; None se il servizio dei significati non risponde (allora decidono le regole)."""
    from . import giudice, vicini

    chiave, scartate = " ".join(domanda.split()), _scartate.get()
    if not chiave or not presente() or vicini._SERVIZIO.in_pausa():
        return None
    if (gia := _ultime.get((chiave, scartate))) is not None:
        return gia
    try:
        letture = vicini.embed([chiave], timeout=vicini.limite_chat(), priorita="chat", consegne=CONSEGNE)
        quote = _dentro_i_confini(chiave, _senza_scartate(probabilita(letture)))
        prime, fuori = quote[:CANDIDATI], fuori_dal_diritto(quote)
        esito = unisci(prime, fuori=fuori)
        tolta = _voce_tolta(chiave, letture)
        if not esito.sicura:
            voci = [r for r, _ in prime]
            accanto = [s or [casi()[r]] for r, s in zip(voci, simili(letture[0], voci), strict=True)]
            if (pesi := giudice.pesi(chiave, list(zip(map(_nome, voci), accanto, strict=True)))) is not None:
                esito = unisci(prime, pesi, fuori=fuori)
    except (OSError, ValueError, KeyError, IndexError) as exc:
        _log.warning("modello di decisione non disponibile: %s", exc)
        return None
    if esito is not None and tolta:
        esito = replace(esito, tolta=tolta)
    if len(_ultime) >= 64:
        _ultime.clear()
    _ultime[chiave, scartate] = esito
    return esito
