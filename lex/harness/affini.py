"""Quanto uno strumento c'entra con quello che il modello di decisione ha capito.

Gli strumenti nati per i casi scritti (ricorsi, opposizioni, separazione giudiziale) non sono argomenti del modello, che
quindi non può né confermarli né smentirli. Gli esempi dell'indice dei vicini, tutti inventati, dicono però di quali
argomenti parlano: qui il modello li legge e ricava gli argomenti affini di ogni strumento. Se la frase («Ho divorziato in
Germania, vale anche qui?») non ha niente a che fare con gli affini dello strumento trovato dalle parole, lo strumento è
estraneo e Lex chiede invece di rispondere. Senza indice valgono i soli gemelli; di uno strumento sconosciuto non si dice
nulla (prova del 27/12/2026 su 710 storie: gli errori rimasti erano quasi tutti strumenti che il modello non conosceva).
"""
from __future__ import annotations

from functools import lru_cache

AFFINE = 0.02     # un argomento è affine se negli esempi dello strumento vale in media almeno tanto
ESTRANEO = 0.05   # la frase è estranea allo strumento se tutti gli affini insieme valgono meno


@lru_cache(maxsize=2048)
def _dagli_esempi(regola: str, cartella: str) -> frozenset[str]:
    """Gli argomenti di cui parlano gli esempi dello strumento; vuoto se l'indice non ne ha."""
    import numpy as np

    from . import decisione, vicini

    vettori, regole, _ = vicini._indice(cartella)
    righe = [i for i, r in enumerate(regole) if r == regola]
    if not righe:
        return frozenset()
    pesi, nomi, scala = decisione._modello()
    punti = scala * vettori[righe] @ pesi[0].T
    quote = np.exp(punti - punti.max(1, keepdims=True))
    medie = (quote / quote.sum(1, keepdims=True)).mean(0)
    return frozenset(nomi[int(i)] for i in np.flatnonzero(medie >= AFFINE))


def affini(regola: str) -> frozenset[str]:
    """Gli argomenti del modello che c'entrano con lo strumento, con i loro gemelli; vuoto se non si sa."""
    from . import decisione, vicini

    gruppi, noti = decisione.gemelli(), frozenset(decisione._modello()[1])
    trovati = set(gruppi.get(regola, (regola,))) & noti
    if cartella := vicini.cartella_indice():
        try:
            trovati |= _dagli_esempi(regola, cartella)
        except (OSError, ValueError, KeyError):
            pass  # indice illeggibile: restano i gemelli, e lo stato degli indici lo segnala
    return frozenset(g for r in trovati for g in gruppi.get(r, (r,)))


def estraneo(regola: str, presa) -> bool:
    """Nessuna delle voci lette dal modello c'entra con lo strumento; False anche quando dello strumento non si sa nulla."""
    vicini_suoi = affini(regola)
    if not vicini_suoi:
        return False
    return sum(p for r, p in ((presa.regola, presa.certezza), *presa.altre) if r in vicini_suoi) < ESTRANEO
