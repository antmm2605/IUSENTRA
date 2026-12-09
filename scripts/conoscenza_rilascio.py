"""Rilascio delle schede di istituto: quali si mostrano all'avvocato e a Lex (lex/conoscenza/rilascio.py).

Uso:
  python scripts/conoscenza_rilascio.py nuove     # genera le schede dei soli istituti nuovi del catalogo
  python scripts/conoscenza_rilascio.py calcola   # ricalcola dati/rilascio_graduale.json (esposte ed escluse con motivo)
  python scripts/conoscenza_rilascio.py escluse   # elenca le schede escluse con il motivo

Si esegue dopo ogni generazione o riconvalida delle schede; poi si ricostruisce l'indice delle schede per Lex se le
schede esposte con regole di Lex sono cambiate.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

RADICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RADICE))
os.environ.setdefault("LEX_HARNESS_GIURISPRUDENZA", "0")
os.environ.setdefault("LEX_HARNESS_ARCHIVIO_VIVO", "0")  # versioni riproducibili: istantanea delle norme del prodotto


def main(argv: list[str]) -> int:
    from lex.conoscenza import deposito, rilascio

    passo = argv[1] if len(argv) > 1 else "calcola"
    if passo == "nuove":
        from lex.conoscenza.generatore import genera_scheda
        from lex.conoscenza.istituti import carica

        _, istituti = carica()
        presenti = set(deposito.leggi_archivio().get("schede", {}))
        nuove = [genera_scheda(i) for i in istituti if i.id_scheda not in presenti]
        print(json.dumps(deposito.aggiungi_nuove(nuove), ensure_ascii=False))
        return 0
    if passo == "calcola":
        r = rilascio.calcola(precedente=deposito.rilascio_dichiarato())
        rilascio.scrivi(r)
        print(json.dumps({"esposte": len(r["schede"]), "escluse": len(r["escluse"]), "materie": r["materie"]},
                         ensure_ascii=False, indent=1))
        return 0
    if passo == "escluse":
        for ident, x in sorted(deposito.rilascio_dichiarato().get("escluse", {}).items()):
            print(f"- {ident} ({x['materia']}): {'; '.join(x['motivi'])}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
