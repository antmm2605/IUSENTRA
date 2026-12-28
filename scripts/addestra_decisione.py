#!/usr/bin/env python3
"""Addestra il modello di decisione della voce (``lex/harness/dati/decisione.npz``).

Impara da ``voci_vicine.esempi()``: nomi delle voci, domande comuni e racconti, tutti inventati; nessun dato dello studio.
Si rilancia dopo ogni modifica alle voci, ai racconti o alle domande comuni (un test confronta l'impronta):

    LEX_EMBED_URL=http://127.0.0.1:11434 nice -n 19 python scripts/addestra_decisione.py
"""
from __future__ import annotations

import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

os.environ["OPENBLAS_NUM_THREADS"] = "1"  # il lavoro si divide già fra i FILI di ``addestra``: due divisioni si ostacolano
os.environ["NUMPY_MADVISE_HUGEPAGE"] = "0"  # con la memoria del computer già piena le pagine grandi rallentano tutto di venti volte

import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

GIRI = 60
PASSO = 0.003
FRENO = 1e-3         # peso che tiene i numeri piccoli: argomenti con poche frasi non imparano a memoria
SCALA = 20.0
RUMORE = 0.02        # le frasi si spostano un poco a ogni giro: vale come dirle con parole vicine
DUBBIO = 0.05        # nessuna frase è certa al cento per cento
LOTTO = 64
FILI = 8             # parti di frasi lavorate insieme; il risultato non dipende da quanto è occupato il computer
NUMERI_STORIA = 128
MINIMO = 0.5         # sotto questa quota di frasi di studio riconosciute l'addestramento è andato male


def leggi(testi: list[str], consegna: str = "") -> np.ndarray:
    """I vettori delle frasi, lette con la ``consegna`` data (vuota: quella solita); con ``LEX_FRASI_LETTE`` quelle già lette si riprendono dal file, e a ogni lotto di argomenti si
    leggono solo le nuove."""
    deposito = Path(os.environ.get("LEX_FRASI_LETTE") or "/nessuno")
    lette: dict[str, np.ndarray] = {}
    if deposito.is_file():
        with np.load(deposito) as dati:
            lette = {t: v for t, v in zip(dati["testi"].tolist(), dati["vettori"]) if _intero(v)}
    chiavi = [consegna + t for t in testi]
    if nuove := {c: t for c, t in zip(chiavi, testi) if c not in lette}:
        lette.update(zip(nuove, _leggi(list(nuove.values()), consegna)))
        if deposito.parent.is_dir() and deposito.name != "nessuno":
            _deposita(deposito, lette)
    return np.stack([lette[c] for c in chiavi])


def _intero(vettore: np.ndarray) -> bool:
    """Un vettore letto bene è lungo uno: un file rovinato lascia numeri enormi o vuoti, e ne basta uno per guastare tutto (28/12/2026)."""
    with np.errstate(over="ignore", invalid="ignore"):
        return bool(abs(float(vettore @ vettore) - 1) < 1e-3)


def _deposita(deposito: Path, lette: dict[str, np.ndarray]) -> None:
    """Si scrive su un file a parte e poi si sostituisce: due lavori insieme non mescolano le loro scritture (28/12/2026)."""
    nuovo = deposito.with_name(f"{deposito.stem}.{os.getpid()}.npz")
    try:
        np.savez(nuovo, testi=np.array(list(lette)), vettori=np.stack(list(lette.values())))
        nuovo.replace(deposito)
    finally:
        nuovo.unlink(missing_ok=True)


def _leggi(testi: list[str], consegna: str) -> np.ndarray:
    from lex.harness import vicini

    def lotto(frasi: list[str], prove: int = 5) -> list[list[float]]:
        """Con il PC carico Ollama può rifiutare un lotto o non rispondere più: si riprova, senza buttare
        quanto già letto."""
        try:
            return vicini.embed(frasi, timeout=90, consegne=(consegna or vicini.PREFISSO,))
        except OSError:
            if prove <= 1:
                raise
            time.sleep(10)
            return lotto(frasi, prove - 1)

    blocchi = [lotto(testi[i:i + LOTTO]) for i in range(0, len(testi), LOTTO)]
    vettori = np.vstack([np.asarray(b, dtype=np.float32) for b in blocchi])
    return vettori / np.linalg.norm(vettori, axis=1, keepdims=True)


class _Parte:
    """Una parte delle frasi con la sua memoria già pronta: chiederla di nuovo a ogni giro costava più del calcolo (27/12/2026)."""

    def __init__(self, vettori: np.ndarray, classi: np.ndarray, peso: np.ndarray, quante: int, seme: int):
        self.vettori, self.classi, self.peso, self.righe = vettori, classi, peso, np.arange(len(classi))
        self.caso = np.random.default_rng(seme)
        self.frasi = np.empty_like(vettori)
        self.errore = np.empty((len(classi), quante), np.float32)
        self.verso = np.empty((quante, vettori.shape[1]), np.float32)

    def spinta(self, pesi: np.ndarray) -> np.ndarray:
        """Di quanto queste frasi vogliono spostare i pesi, somma non ancora divisa per il numero di frasi."""
        frasi, errore = self.frasi, self.errore
        self.caso.standard_normal(dtype=np.float32, out=frasi)
        frasi *= RUMORE
        frasi += self.vettori
        np.matmul(frasi, pesi.T, out=errore)
        errore *= SCALA
        errore -= errore.max(1, keepdims=True)
        np.exp(errore, out=errore)
        errore /= errore.sum(1, keepdims=True)
        errore[self.righe, self.classi] -= 1 - DUBBIO
        errore -= DUBBIO / len(pesi)
        errore *= self.peso
        return np.matmul(errore.T, frasi, out=self.verso)


def addestra(vettori: np.ndarray, classi: np.ndarray, quante: int) -> np.ndarray:
    """Un solo strato, partendo dalla frase media di ogni argomento; gli argomenti con meno frasi pesano di più."""
    pesi = np.zeros((quante, vettori.shape[1]), np.float32)
    np.add.at(pesi, classi, vettori)
    pesi /= np.linalg.norm(pesi, axis=1, keepdims=True) + 1e-9
    media, quadrati = np.zeros_like(pesi), np.zeros_like(pesi)
    peso = 1 / np.sqrt(np.bincount(classi, minlength=quante)[classi])
    peso = (peso / peso.mean()).astype(np.float32)[:, None]
    parti = [_Parte(vettori[p], classi[p], peso[p], quante, i) for i, p in enumerate(np.array_split(np.arange(len(classi)), FILI))]
    with ThreadPoolExecutor(FILI) as fili:
        for giro in range(1, GIRI + 1):
            verso = SCALA * sum(fili.map(_Parte.spinta, parti, [pesi] * FILI)) / len(classi) + FRENO * pesi
            media = 0.9 * media + 0.1 * verso
            quadrati = 0.999 * quadrati + 0.001 * verso * verso
            pesi = pesi - PASSO * (media / (1 - 0.9 ** giro)) / (np.sqrt(quadrati / (1 - 0.999 ** giro)) + 1e-8)
    return pesi.astype(np.float32)


def casi_chiari(punti: np.ndarray, classi: np.ndarray, testi: list[str]) -> list[str]:
    """Per ogni argomento la frase che il modello riconosce meglio; se ci sono racconti, non il solo nome della voce."""
    from lex.harness import voci_vicine

    raccontate = {t for t, _ in (*voci_vicine.racconti(), *voci_vicine.domande_comuni())}
    netto = punti[np.arange(len(classi)), classi] - np.sort(punti, axis=1)[:, -2]
    scelti = []
    for argomento in range(punti.shape[1]):
        righe = np.flatnonzero(classi == argomento)
        preferite = [i for i in righe if testi[i] in raccontate] or list(righe)
        scelti.append(testi[max(preferite, key=lambda i: netto[i])])
    return scelti


def in_un_byte(numeri: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Ogni riga in numeri interi da -127 a 127 con la sua misura: il file resta piccolo anche con migliaia di argomenti."""
    misure = np.maximum(np.abs(numeri).max(-1), 1e-9) / 127
    return np.rint(numeri / misure[..., None]).astype(np.int8), misure.astype(np.float32)


def storie_in_breve(vettori: np.ndarray, classi: np.ndarray, esempi: list[tuple[str, str]]) -> dict[str, np.ndarray]:
    """Le storie raccontate (non i nomi delle voci) ridotte a ``NUMERI_STORIA`` numeri: bastano a trovare le più simili."""
    from lex.harness import argomenti, voci_vicine

    raccontate = {*voci_vicine.racconti(), *voci_vicine.domande_comuni(), *argomenti.racconti()}
    posto = np.array([i for i, e in enumerate(esempi) if e in raccontate], dtype=np.int32)
    _, assi = np.linalg.eigh(vettori.T @ vettori)
    riduzione = assi[:, ::-1][:, :NUMERI_STORIA].astype(np.float32)
    brevi = vettori[posto] @ riduzione
    brevi /= np.linalg.norm(brevi, axis=1, keepdims=True)
    return {"storie": np.rint(brevi * 127).astype(np.int8), "argomento": classi[posto].astype(np.int32), "posto": posto,
            "riduzione": riduzione.astype(np.float16)}


def controlla(punti: np.ndarray, classi: np.ndarray) -> float:
    """La quota di frasi di studio riconosciute; se il modello è guasto si ferma tutto prima di sostituire quello buono."""
    quota = float(np.mean(punti.argmax(1) == classi))
    if not np.isfinite(punti).all() or quota < MINIMO:
        raise SystemExit(f"Addestramento non riuscito: riconosciute {quota:.1%} delle frasi di studio. Il modello di prima resta al suo posto.")
    return quota


def main() -> int:
    from lex.harness import decisione, voci_vicine

    esempi = voci_vicine.esempi()
    regole = sorted({r for _, r in esempi})
    posto = {r: i for i, r in enumerate(regole)}
    classi = np.array([posto[r] for _, r in esempi])
    testi = [t for t, _ in esempi]
    vettori = [leggi(testi, "" if i == 0 else consegna) for i, consegna in enumerate(decisione.CONSEGNE)]
    pesi = [addestra(v, classi, len(regole)) for v in vettori]
    punti = sum(v @ p.T for v, p in zip(vettori, pesi, strict=True))
    quota = controlla(punti, classi)
    corti, misure = in_un_byte(np.stack(pesi))
    np.savez_compressed(
        decisione.PESI, pesi=corti, misure=misure, regole=np.array(regole), scala=np.float32(SCALA),
        casi=np.array(casi_chiari(punti, classi, testi)), impronta=np.array(decisione.impronta(esempi)),
        **storie_in_breve(vettori[0], classi, esempi))
    print(f"{len(esempi)} frasi, {len(regole)} argomenti, {decisione.PESI.stat().st_size // 1024} KB, "
          f"frasi di studio riconosciute {quota:.1%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
