"""Scarica TUE, TFUE e Carta dei diritti fondamentali (versioni consolidate, GUUE C 202 del 07/06/2016) e scrive il
pacchetto della biblioteca «Codici e leggi» (vedi lex/normativa/ue_trattati.py).

Uso:
    python scripts/eurlex_trattati_a_jsonl.py --cache CARTELLA --pacchetto lex/normativa/integrazioni/biblioteca_AAAAMMGG
    python scripts/eurlex_trattati_a_jsonl.py --cache CARTELLA --pacchetto ... --offline   # solo la cache

Un atto che non passa i controlli (numerazione, articoli vuoti, ultimo articolo atteso) non viene scritto e il codice
di uscita è 1. Importazione, con backup automatico del database:
    python -m lex.normativa.consultazione --source PACCHETTO --db /data/normativa/codici_leggi.sqlite --updated-at AAAA-MM-GG
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

RADICE = Path(__file__).resolve().parent.parent
if str(RADICE) not in sys.path:
    sys.path.insert(0, str(RADICE))

from lex.normativa.ue_trattati import TRATTATI, controlla_trattato, dividi_trattato, righe_jsonl  # noqa: E402


def scarica(uri: str, destinazione: Path) -> None:
    import requests

    risposta = requests.get(uri, headers={"Accept": "application/xhtml+xml", "Accept-Language": "ita"}, timeout=300)
    if risposta.status_code != 200 or len(risposta.content) < 10_000 or "html" not in risposta.headers.get("Content-Type", ""):
        raise RuntimeError(f"{uri}: HTTP {risposta.status_code}, {len(risposta.content)} byte")
    destinazione.write_bytes(risposta.content)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cache", required=True)
    parser.add_argument("--pacchetto", required=True)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--raccolto-il", default=dt.date.today().isoformat())
    args = parser.parse_args(argv)
    cache, atti = Path(args.cache), Path(args.pacchetto) / "atti"
    cache.mkdir(parents=True, exist_ok=True)
    atti.mkdir(parents=True, exist_ok=True)
    resoconto, errori = [], 0
    for trattato in TRATTATI:
        file = cache / f"{trattato.celex.replace('/', '_')}.xhtml"
        if not file.is_file() and not args.offline:
            scarica(trattato.uri_pubblicazioni, file)
        if not file.is_file():
            resoconto.append({"atto": trattato.sigla, "errori": ["non in cache"]})
            errori += 1
            continue
        atto = dividi_trattato(file.read_bytes(), trattato)
        problemi = controlla_trattato(atto, trattato)
        resoconto.append({"atto": trattato.sigla, "celex": trattato.celex, "articoli": len(atto.articoli), "errori": problemi})
        if problemi:
            errori += 1
            continue
        righe = righe_jsonl(atto, trattato, raccolto_il=args.raccolto_il)
        (atti / f"{trattato.chiave}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in righe), encoding="utf-8")
    print(json.dumps(resoconto, ensure_ascii=False, indent=1))
    return 1 if errori else 0


if __name__ == "__main__":
    raise SystemExit(main())
