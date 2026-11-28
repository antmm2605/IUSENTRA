"""Censimento degli articoli stampati senza l'ultima modifica, su tutta la biblioteca (sola lettura).

Uso:
  python scripts/biblioteca_note_vigenti_censimento.py DB.sqlite [DB2.sqlite ...] [--json uscita.json] [--esempi N]

Per ogni articolo con note di aggiornamento applica ``lex.normativa.note_vigenti.consolida`` (la stessa funzione che
usano la pagina «Codici e leggi» e Lex) e conta, per atto:
- «consolidati»: le parole vigenti ricavate dalla nota con certezza;
- «solo avviso»: le parole che la nota dice introdotte mancano dal testo stampato, ma la sostituzione non è certa;
- «superate»: note senza richiamo nel testo che riguardano parole non più presenti (testo poi sostituito per intero).
Criterio prudente: conta solo le istruzioni testuali con parole fra virgolette («le parole … sono sostituite dalle
seguenti …», «sono soppresse», «sono inserite») e le sentenze sostitutive della Corte costituzionale sullo stesso
articolo. I database si aprono in sola lettura (``mode=ro``): nessuna scrittura.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lex.normativa.note_vigenti import consolida


def censisci(percorso: Path) -> dict:
    conn = sqlite3.connect(percorso.resolve().as_uri() + "?mode=ro", uri=True)
    righe = conn.execute(
        "SELECT d.id, d.urn, d.titolo, a.id, a.article_number, a.article_text FROM normative_articles a "
        "JOIN normative_documents d ON d.id = a.document_id WHERE a.article_text LIKE '%AGGIORNAMENTO%'")
    atti: dict[str, dict] = defaultdict(lambda: {"titolo": "", "edizioni": set(), "articoli": {}})
    totale_righe = 0
    for documento_id, urn, titolo, articolo_id, numero, testo in righe:
        totale_righe += 1
        esito = consolida(testo, numero or "", urn or "")
        if not (esito.modifiche or esito.avvisi or esito.superate):
            continue
        chiave = (urn or f"documento {documento_id}").split("~")[0]
        atto = atti[chiave]
        atto["titolo"] = atto["titolo"] or (titolo or "").split(" (")[0][:120]
        atto["edizioni"].add(documento_id)
        stato = "consolidato" if esito.modifiche and not esito.avvisi else (
            "consolidato_con_avviso" if esito.modifiche else ("solo_avviso" if esito.avvisi else "superata"))
        voce = atto["articoli"].setdefault(str(numero), {"stato": stato, "esempio": articolo_id, "documento": documento_id,
                                                          "etichetta": esito.etichetta(), "avvisi": esito.avvisi,
                                                          "superate": esito.superate})
        ordine = ["superata", "consolidato", "consolidato_con_avviso", "solo_avviso"]
        if ordine.index(stato) > ordine.index(voce["stato"]):
            voce.update(stato=stato, esempio=articolo_id, documento=documento_id, etichetta=esito.etichetta(),
                        avvisi=esito.avvisi, superate=esito.superate)
    conn.close()
    uscita = {}
    for chiave, atto in sorted(atti.items(), key=lambda v: -len(v[1]["articoli"])):
        conteggi = defaultdict(int)
        for voce in atto["articoli"].values():
            conteggi[voce["stato"]] += 1
        uscita[chiave] = {"titolo": atto["titolo"], "edizioni": sorted(atto["edizioni"]), "conteggi": dict(conteggi),
                          "articoli": atto["articoli"]}
    return {"database": str(percorso), "articoli_con_note": totale_righe, "atti": uscita}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("db", nargs="+", type=Path)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    risultati = []
    for percorso in args.db:
        esito = censisci(percorso)
        risultati.append(esito)
        totale = defaultdict(int)
        for atto in esito["atti"].values():
            for stato, numero in atto["conteggi"].items():
                totale[stato] += numero
        print(f"\n{percorso}: {esito['articoli_con_note']} articoli con note (tutte le edizioni)")
        print("  articoli distinti per atto: " + ", ".join(f"{k} {v}" for k, v in sorted(totale.items())))
        for urn, atto in list(esito["atti"].items())[:40]:
            print(f"  {atto['titolo'][:70]:70} {json.dumps(atto['conteggi'], ensure_ascii=False)}")
    if args.json:
        args.json.write_text(json.dumps(risultati, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
