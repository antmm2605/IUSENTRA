#!/usr/bin/env python3
"""Controlla i lotti di argomenti (``lex/harness/dati/argomenti``): norme esistenti e vigenti, parole alla lettera, numeri, racconti.

    python scripts/controlla_argomenti.py [lotto.txt …]

Per ogni parola di norma che non torna stampa il passo più simile dell'articolo vigente, così si corregge sul testo vero.
Un numero detto nella risposta e assente dalla norma citata è un avviso, da guardare: può essere un calcolo o un esempio.
"""
from __future__ import annotations

import difflib
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

RACCONTI_MINIMI = 8
_UNITA = ("zero uno due tre quattro cinque sei sette otto nove dieci undici dodici tredici quattordici quindici sedici "
          "diciassette diciotto diciannove").split()
_DECINE = "venti trenta quaranta cinquanta sessanta settanta ottanta novanta".split()


def in_lettere(n: int) -> str:
    """Il numero come si scrive nelle risposte («centotrentacinque», «quattromila»)."""
    if n < 20:
        return _UNITA[n]
    if n < 100:
        decina, unita = _DECINE[n // 10 - 2], n % 10
        return decina if not unita else (decina[:-1] if unita in (1, 8) else decina) + _UNITA[unita]
    base, resto = ("cento", n % 100) if n < 1000 else ("mila", n % 1000)
    quante = n // 100 if n < 1000 else n // 1000
    testa = ("cento" if n < 1000 else "mille") if quante == 1 else in_lettere(quante) + base
    return testa + (in_lettere(resto) if resto else "")


_NUMERI = {in_lettere(n): n for n in (*range(2, 1000), *range(1000, 1_000_000, 1000), *range(1500, 100_000, 1000))}


def numeri(testo: str) -> set[int]:
    """I numeri detti in lettere o in cifre; uno, due e cento sono parole comuni e non contano."""
    from lex.harness.norme import piano

    trovati = {_NUMERI.get(p) for p in re.findall(r"[a-z]+", piano(testo))}
    trovati |= {int(p.replace(".", "").split(",")[0] or 0) for p in re.findall(r"\d[\d.,]*", testo)}
    return {n for n in trovati if n is not None} - {0, 1, 2, 100}


def passo_simile(testo: str, parole: str) -> str:
    """Il pezzo dell'articolo che somiglia di più alle parole citate, con qualche parola in più ai lati."""
    pezzi, lungo = re.sub(r"\s+", " ", testo).split(" "), len(parole.split())
    voluti = set(re.findall(r"\w+", parole.lower()))
    def punti(i: int) -> float:
        finestra = " ".join(pezzi[i:i + lungo + 2]).lower()
        return len(voluti & set(re.findall(r"\w+", finestra))) + difflib.SequenceMatcher(None, finestra, parole.lower()).ratio()
    migliore = max(range(max(1, len(pezzi) - lungo + 1)), key=punti)
    return " ".join(pezzi[max(0, migliore - 6):migliore + lungo + 12])


def main(nomi: list[str]) -> int:
    from lex.harness import argomenti, voci_vicine
    from lex.harness.fattispecie.materia_base import NOMI
    from lex.harness.norme import NORME, contiene, piano, testo_norma

    tutti = [(f.name, a) for f in sorted(argomenti.CARTELLA.glob("*.txt")) for a in argomenti.leggi(f.read_text(encoding="utf-8"))]
    errori: list[str] = []
    avvisi: set[str] = set()
    for che, conta in (("identificativo", Counter(a.regola for _, a in tutti)), ("nome", Counter(piano(a.nome) for _, a in tutti)),
                       ("racconto", Counter(piano(t).strip(" .?!") for _, a in tutti for t in a.racconti))):
        errori += [f"{che} ripetuto: {x}" for x, n in conta.items() if n > 1]
    gia_nomi = {piano(n): r for r, n in NOMI.items()}
    gia_frasi = {piano(t).strip(" .?!"): r for t, r in (*voci_vicine.racconti(), *voci_vicine.domande_comuni())}
    for lotto, a in tutti:
        if nomi and lotto not in nomi:
            continue
        dove = f"{lotto} {a.regola}"
        if a.regola in NOMI or piano(a.nome) in gia_nomi:
            errori.append(f"{dove}: esiste già come {gia_nomi.get(piano(a.nome), a.regola)}")
        if len(a.racconti) < RACCONTI_MINIMI:
            errori.append(f"{dove}: solo {len(a.racconti)} racconti")
        errori += [f"{dove}: frase già di {gia_frasi[k]}: {t}" for t in a.racconti if (k := piano(t).strip(' .?!')) in gia_frasi]
        if not a.frasi:
            errori.append(f"{dove}: nessuna risposta")
        for punto in a.frasi:
            leggi = " ".join(n.testo for rif in punto.rif if rif.chiave in NORME and (n := testo_norma(rif.chiave)))
            if assenti := sorted(numeri(punto.testo) - numeri(leggi)):
                avvisi.add(f"{dove}: numeri che la norma citata non dice {assenti}: {punto.testo[:90]}")
            for rif in punto.rif:
                if rif.chiave not in NORME:
                    errori.append(f"{dove}: norma fuori catalogo {rif.chiave}")
                elif not contiene(rif.chiave, rif.ancora):
                    n = testo_norma(rif.chiave)
                    errori.append(f"{dove}: {rif.chiave} non dice «{rif.ancora}»\n      → {passo_simile(n.testo, rif.ancora) if n else 'testo non letto'}")
            for rif in punto.rif:
                n = testo_norma(rif.chiave) if rif.chiave in NORME else None
                if n and (corte := re.search(r"\[AVVISO[^\]]*\(([^)]*Corte cost[^)]*)\)", n.testo)):
                    avvisi.add(f"{dove}: {rif.chiave} toccato da {corte[1]}: leggere la nota")
    print("\n".join([*errori, *sorted(avvisi)]))
    print(f"{len(tutti)} argomenti, {sum(len(a.racconti) for _, a in tutti)} racconti, {len(errori)} errori")
    return 1 if errori else 0


if __name__ == "__main__":
    raise SystemExit(main([Path(x).name for x in sys.argv[1:]]))
