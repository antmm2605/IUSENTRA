"""Struttura ufficiale degli atti per le schede di istituto: albero di Normattiva → ``lex/conoscenza/dati/struttura_atti.json``.

Uso:
  python scripts/conoscenza_struttura_atti.py scarica --cartella DIR   # una pagina per atto, salvata con l'impronta
  python scripts/conoscenza_struttura_atti.py analizza --cartella DIR --db codici_leggi.sqlite

«scarica» legge la pagina pubblica ``uri-res/N2Ls?<URN>`` di Normattiva (atto vigente alla data, con l'albero delle
partizioni) una alla volta, con pausa; non usa sessioni autenticate. «analizza» estrae libri, titoli, capi e sezioni con
le rubriche e collega ogni articolo dell'albero all'articolo della biblioteca di consultazione (testo vigente): un
articolo dell'albero che la biblioteca non ha resta fuori e si conta.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
import time
from datetime import date
from pathlib import Path

RADICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RADICE))

from lex.conoscenza.struttura import STRUTTURA, analizza_albero  # noqa: E402

# chiave del registro → (URN, sigla, tipo di articolo dell'albero da usare: «2» è il testo del codice allegato)
ATTI: dict[str, tuple[str, str, str]] = {
    "cc": ("regio.decreto:1942-03-16;262", "c.c.", ""),
    "cpc": ("regio.decreto:1940-10-28;1443", "c.p.c.", ""),
    "cp": ("regio.decreto:1930-10-19;1398", "c.p.", ""),
    "cpp": ("decreto.del.presidente.della.repubblica:1988-09-22;447", "c.p.p.", ""),
    "cpa": ("decreto.legislativo:2010-07-02;104", "c.p.a.", "2"),
    "dlgs206": ("decreto.legislativo:2005-09-06;206", "cod. consumo", ""),
    "ccii": ("decreto.legislativo:2019-01-12;14", "CCII", ""),
    "tub": ("decreto.legislativo:1993-09-01;385", "TUB", ""),
    "tuf": ("decreto.legislativo:1998-02-24;58", "TUF", ""),
    "privacy": ("decreto.legislativo:2003-06-30;196", "cod. privacy", ""),
    "dlgs285": ("decreto.legislativo:1992-04-30;285", "cod. strada", ""),
    "dlgs286": ("decreto.legislativo:1998-07-25;286", "TUI", ""),
    "dlgs165": ("decreto.legislativo:2001-03-30;165", "d.lgs. 165/2001", ""),
    "dlgs546": ("decreto.legislativo:1992-12-31;546", "d.lgs. 546/1992", ""),
    "tu175": ("decreto.legislativo:2024-11-14;175", "TU giustizia tributaria", ""),
    "dlgs28": ("decreto.legislativo:2010-03-04;28", "d.lgs. 28/2010", ""),
    "l392": ("legge:1978-07-27;392", "l. 392/1978", ""),
    "l431": ("legge:1998-12-09;431", "l. 431/1998", ""),
}
BASE = "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:"
AGENTE = "IUSENTRA-biblioteca-normativa/1.0 (studio legale)"


def scarica(cartella: Path) -> None:
    import urllib.request
    from http.cookiejar import CookieJar

    cartella.mkdir(parents=True, exist_ok=True)
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
    opener.addheaders = [("User-Agent", AGENTE)]
    for chiave, (urn, _sigla, _tipo) in ATTI.items():
        dest = cartella / f"{chiave}.html"
        if dest.is_file() and dest.stat().st_size > 10000:
            continue
        for tentativo in range(3):
            try:
                dati = opener.open(BASE + urn, timeout=120).read()
                break
            except Exception as exc:  # noqa: BLE001 - connessione interrotta: si riprova con pausa crescente
                print(chiave, "riprovo", type(exc).__name__)
                time.sleep(5 * (tentativo + 1))
        else:
            print(chiave, "NON SCARICATO")
            continue
        dest.write_bytes(dati)
        print(chiave, len(dati), hashlib.sha256(dati).hexdigest()[:16])
        time.sleep(3)


def _documento(conn: sqlite3.Connection, urn: str) -> int | None:
    # Stessa scelta dell'istantanea delle norme (scripts/lex_harness_norme_materie.py): edizione «VIGENTE_AL» più
    # recente, altrimenti quella con più articoli.
    righe = conn.execute(
        "SELECT d.id, coalesce(d.vigenza,''), count(a.id) n FROM normative_documents d JOIN normative_articles a "
        "ON a.document_id=d.id WHERE d.urn LIKE ? GROUP BY d.id", (f"%{urn}",)).fetchall()
    if not righe:
        return None
    return max(righe, key=lambda r: (r[1].startswith("VIGENTE_AL:"), r[1] if r[1].startswith("VIGENTE_AL:") else "", r[2]))[0]


def analizza(cartella: Path, db: Path) -> dict:
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    uscita: dict = {"generata_il": date.today().isoformat(), "fonte": "albero dell'atto vigente su Normattiva",
                    "atti": {}}
    for chiave, (urn, sigla, tipo) in ATTI.items():
        f = cartella / f"{chiave}.html"
        if not f.is_file():
            uscita["atti"][chiave] = {"errore": "pagina non scaricata"}
            continue
        dati = f.read_bytes()
        pagina = dati.decode("utf-8", "replace")
        vig = (re.search(r"vigente al</small>\s*<span[^>]*>(\d{2}/\d{2}/\d{4})", pagina)
               or re.search(r'name="dataVigenza"[^>]*value="(\d{2}/\d{2}/\d{4})"', pagina))
        partizioni = analizza_albero(pagina)
        tipi: dict[str, int] = {}
        for p in partizioni:
            for a in p["articoli"]:
                tipi[a["tipo"]] = tipi.get(a["tipo"], 0) + 1
        scelto = tipo or max(tipi, key=tipi.get)
        doc = _documento(conn, urn)
        presenti = {r[0] for r in conn.execute("SELECT article_number FROM normative_articles WHERE document_id=?",
                                               (doc,))} if doc else set()
        parti, fuori = [], []
        for p in partizioni:
            articoli = [a["numero"] for a in p["articoli"] if a["tipo"] == scelto and re.match(r"^\d", a["numero"])]
            if not articoli:
                continue
            nella = [a for a in articoli if a in presenti]
            fuori += [a for a in articoli if a not in presenti]
            # Il nome di un allegato (es. «Disposizioni sulla legge in generale») resta aperto nell'albero fino al successivo:
            # per gli articoli del testo scelto non è una partizione e si toglie dal percorso.
            percorso = [c for c in p["percorso"] if c["livello"] != "allegato"]
            parti.append({"percorso": percorso, "articoli": nella})
        uscita["atti"][chiave] = {"urn": f"urn:nir:stato:{urn}", "sigla": sigla, "url": BASE + urn,
                                  "vigente_al": vig.group(1) if vig else "", "sha256_pagina": hashlib.sha256(dati).hexdigest(),
                                  "documento_biblioteca": doc, "tipo_articoli": scelto, "partizioni": parti,
                                  "articoli_fuori_biblioteca": fuori}
        print(chiave, "partizioni", len(parti), "articoli", sum(len(p["articoli"]) for p in parti), "fuori", len(fuori),
              "vigente al", uscita["atti"][chiave]["vigente_al"])
    STRUTTURA.write_text(json.dumps(uscita, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return uscita


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("passo", choices=("scarica", "analizza"))
    ap.add_argument("--cartella", type=Path, required=True)
    ap.add_argument("--db", type=Path)
    a = ap.parse_args()
    if a.passo == "scarica":
        scarica(a.cartella)
    else:
        analizza(a.cartella, a.db)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
