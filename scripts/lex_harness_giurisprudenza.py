"""Precalcola le pronunce per norma per la fase 5 dell'harness (lex/harness/dati/giurisprudenza_per_norma.json.gz).

Per ogni norma del catalogo cerca nei corpus (Cassazione SentenzeWeb e archivio dello studio, in sola lettura) le
pronunce che la citano, con gli estremi, il passo che cita l'articolo («brano») e il collegamento alla pagina leggibile
della sentenza nel lettore di IUSENTRA (``/giurisprudenza/?sentenzeweb=<id>`` per la Cassazione,
``/giurisprudenza/<id>`` per l'archivio dello studio). Nella richiesta l'harness legge solo il file e ordina i
candidati per pertinenza al tema della domanda (lex/harness/giurisprudenza.per_norme): il passo serve a quello.

Si esegue fuori dalle richieste (di notte o a mano), dove i corpus sono leggibili. Una norma senza risultati resta con
l'elenco vuoto («nessuna pronuncia trovata»), così la fase non torna a interrogare l'archivio.

Uso: python scripts/lex_harness_giurisprudenza.py [--solo chiave1,chiave2] [--secondi 120] [--limite 8]
        [--studio <giurisprudenza_corpus.db>] [--parte 1/3] [--uscita <file.json.gz>]
     python scripts/lex_harness_giurisprudenza.py --unisci parte1.json.gz parte2.json.gz ... [--uscita <file>]
Con l'archivio lento: SENTENZE_RICERCA_SECONDI=60 e --secondi 180 --pausa 5 (una norma alla volta).
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
from datetime import date
from pathlib import Path

RADICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RADICE))

from lex.harness.giurisprudenza import _PRECALCOLATE, _riga, archivi, cerca  # noqa: E402
from lex.harness.norme import NORME  # noqa: E402

LUNGHEZZA_BRANO = int(__import__("os").environ.get("LEX_BRANO_CARATTERI", "900"))


def brano_che_cita(testo: str, citazione: str) -> str:
    """Il passo della sentenza intorno alla citazione dell'articolo (prima occorrenza nella motivazione)."""
    m = re.match(r"art\.\s*([\d]+(?:-?[a-z]+)?)", citazione.lower())
    if not testo or not m:
        return ""
    numero = re.escape(m.group(1)).replace(r"\-", "-?")
    trovato = re.search(rf"\bart(?:t|icol[oi])?\.?\s*(?:[\d\w-]+\s*(?:,|e)\s*){{0,4}}{numero}\b", testo, flags=re.I)
    if not trovato:
        return ""
    inizio = max(0, trovato.start() - LUNGHEZZA_BRANO // 2)
    fine = inizio + LUNGHEZZA_BRANO
    # Parole intere ai bordi: «ondominio» non trova «condominio».
    while inizio > 0 and testo[inizio - 1].isalnum():
        inizio -= 1
    while fine < len(testo) and testo[fine].isalnum():
        fine += 1
    return " ".join(testo[inizio:fine].split())


def _testo(corpus, ident) -> str:
    try:
        record = corpus.get_sentenza(ident) or {}
    except Exception:  # noqa: BLE001 - un testo non leggibile lascia il candidato senza passo, non ferma il calcolo
        return ""
    return str(record.get("testo_integrale") or "")


def _studio(percorso: str):
    from pct.giurisprudenza_corpus import GestioneCorpusGiurisprudenza

    return ("archivio dello studio (Consulta e fonti pubbliche)", GestioneCorpusGiurisprudenza(percorso, read_only=True))


def _leggi(p: Path) -> dict:
    if not p.is_file():
        return {"norme": {}}
    dati = gzip.decompress(p.read_bytes()) if p.suffix == ".gz" else p.read_bytes()
    return json.loads(dati.decode("utf-8"))


def _scrivi(p: Path, indice: dict) -> None:
    testo = json.dumps(indice, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    p.write_bytes(gzip.compress(testo, mtime=0) if p.suffix == ".gz" else testo)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--solo", default="")
    ap.add_argument("--secondi", type=float, default=120.0)
    ap.add_argument("--limite", type=int, default=8)
    ap.add_argument("--studio", default="")
    ap.add_argument("--parte", default="1/1")
    ap.add_argument("--uscita", default=str(_PRECALCOLATE))
    ap.add_argument("--unisci", nargs="*")
    ap.add_argument("--pausa", type=float, default=0.0, help="secondi di pausa fra una norma e l'altra")
    args = ap.parse_args()
    uscita = Path(args.uscita)
    if args.unisci:
        indice = {"norme": {}}
        for parte in args.unisci:
            dati = _leggi(Path(parte))
            indice["norme"].update(dati.get("norme", {}))
            indice.update({k: v for k, v in dati.items() if k != "norme"})
        _scrivi(uscita, indice)
        print(f"norme {len(indice['norme'])} → {uscita}")
        return 0
    n_parte, di = (int(x) for x in args.parte.split("/"))
    chiavi = [k for k in (args.solo.split(",") if args.solo else sorted(NORME)) if k in NORME]
    chiavi = chiavi[n_parte - 1::di]
    sorgenti = archivi() + ([_studio(args.studio)] if args.studio else [])
    indice = _leggi(uscita)
    indice.setdefault("norme", {})
    for numero, k in enumerate(chiavi, 1):
        n = NORME[k]
        if any(p.get("brano") is not None for p in indice["norme"].get(k, [])):
            continue                               # già calcolata in un giro precedente (ripresa)
        voci = []
        errori = []
        for nome, corpus in sorgenti:
            esito = cerca(f"{n.citazione} {n.rubrica}", limite=args.limite, secondi=args.secondi,
                          sorgenti=lambda nome=nome, corpus=corpus: [(nome, corpus)], grezze=True)
            errori += esito.errori
            for riga in esito.righe:
                p = _riga(nome, riga)
                p.brano = brano_che_cita(_testo(corpus, riga.get("id")), n.citazione)
                voci.append(vars(p))
        if errori and not voci:
            print(f"{k}: non consultabile ({'; '.join(errori)})")
            continue
        indice["norme"][k] = voci
        if args.pausa:
            __import__("time").sleep(args.pausa)       # archivio condiviso: una richiesta alla volta, con respiro
        if numero % 25 == 0:
            _scrivi(uscita, indice)
            print(f"{numero}/{len(chiavi)} {k}: {len(voci)} pronunce", flush=True)
    indice.update({"generato_il": date.today().strftime("%d/%m/%Y"), "archivi": [s for s, _ in sorgenti],
                   "metodo": "pronunce che citano la norma (fino a {} per archivio) con il passo che la cita; "
                             "nella richiesta si ordinano per pertinenza al tema della domanda".format(args.limite)})
    _scrivi(uscita, indice)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
