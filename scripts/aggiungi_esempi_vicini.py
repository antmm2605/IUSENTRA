#!/usr/bin/env python3
"""Aggiunge all'indice dei vicini di Lex (modalità S) gli esempi scritti a mano di lex/harness/dati/esempi_aggiunti_vicini.jsonl.

Gli esempi (una riga: {"testo": domanda come la scrive l'avvocato, "regola": id del catalogo}) correggono le confusioni
viste nelle misure: impugnazioni civili e penali, precetto pignoramento e opposizioni, comparsa di risposta e monitorio,
tributario dal lato del contribuente, annullamento del contratto, vizi dell'appalto, cose in custodia, privacy,
negoziazione assistita, patteggiamento, diffamazione e querela. Il lato di ogni esempio è quello del catalogo.

Non tocca l'indice di partenza: scrive un indice nuovo (vettori.npy, etichette.json) con gli esempi in coda. È ripetibile:
riparte sempre dai soli vettori dell'indice base (etichette.json dell'indice nuovo ricorda quanti erano).

Uso (serve il servizio di embedding di lex/harness/vicini.py, Ollama con embeddinggemma:300m):
  python scripts/aggiungi_esempi_vicini.py [--base <indice>] [--uscita <indice nuovo>] [--controlla]
  predefiniti: base ~/iusentra-controlli/lex/classificatore/vicini/completo, uscita <base>-aggiunte
  --controlla: verifica solo il file degli esempi (regole del catalogo, testi non ripetuti), senza embedding.
Poi: LEX_VICINI_INDICE=<indice nuovo>, oppure scripts/installa_indice_vicini.py con la nuova sorgente.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

RADICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RADICE))
ESEMPI = RADICE / "lex" / "harness" / "dati" / "esempi_aggiunti_vicini.jsonl"
BASE = Path.home() / "iusentra-controlli" / "lex" / "classificatore" / "vicini" / "completo"


def leggi_esempi(percorso: Path = ESEMPI) -> list[dict]:
    """Gli esempi con il lato del catalogo. Errore se una regola non esiste o un testo è ripetuto."""
    from lex.harness.fattispecie import REGOLE
    from lex.harness.significato import voci

    valide = {r[0] for r in REGOLE}
    lati = {v.regola: v.lato for v in voci()}
    esempi, visti = [], set()
    for n, riga in enumerate(percorso.read_text(encoding="utf-8").splitlines(), 1):
        if not riga.strip():
            continue
        e = json.loads(riga)
        testo, regola = " ".join(str(e["testo"]).split()), e["regola"]
        if regola not in valide:
            raise ValueError(f"riga {n}: regola inesistente nel catalogo: {regola}")
        if len(testo) < 30 or testo.lower() in visti:
            raise ValueError(f"riga {n}: testo troppo corto o ripetuto")
        visti.add(testo.lower())
        esempi.append({"testo": testo, "regola": regola, "lato": lati.get(regola)})
    return esempi


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", type=Path, default=BASE)
    ap.add_argument("--uscita", type=Path)
    ap.add_argument("--controlla", action="store_true")
    a = ap.parse_args()
    esempi = leggi_esempi()
    if a.controlla:
        print(f"{len(esempi)} esempi validi su {len({e['regola'] for e in esempi})} regole")
        return 0
    import numpy as np

    from lex.harness.vicini import embed

    uscita = a.uscita or a.base.with_name(a.base.name + "-aggiunte")
    vettori = np.load(a.base / "vettori.npy")
    etichette = json.loads((a.base / "etichette.json").read_text(encoding="utf-8"))
    quanti = int(etichette.get("base", len(etichette["regole"])))          # la base può essere già un indice con aggiunte
    vettori, regole = vettori[:quanti], list(etichette["regole"][:quanti])
    nuovi = embed([e["testo"] for e in esempi], timeout=120).astype(vettori.dtype)
    lati = dict(etichette["lati"])
    for e in esempi:
        lati.setdefault(e["regola"], e["lato"])
    uscita.mkdir(parents=True, exist_ok=True)
    np.save(uscita / "vettori.npy", np.concatenate([vettori, nuovi]))
    (uscita / "etichette.json").write_text(json.dumps(
        {"regole": regole + [e["regola"] for e in esempi], "lati": lati, "base": quanti, "aggiunti": len(esempi)},
        ensure_ascii=False), encoding="utf-8")
    print(f"indice scritto in {uscita}: {quanti} esempi della base + {len(esempi)} aggiunti")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
