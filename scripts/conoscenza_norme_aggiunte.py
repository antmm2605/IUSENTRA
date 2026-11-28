"""Aggiunge al registro delle norme degli istituti (lex/harness/dati/norme_vigenti_istituti.json.gz) gli articoli che
servono alle schede e che il registro non ha ancora.

Uso:
  python scripts/conoscenza_norme_aggiunte.py --db <codici_leggi.sqlite>

Fonti, in quest'ordine: la biblioteca di consultazione (testo vigente Normattiva già acquisito); se l'atto non è in
biblioteca, Normattiva in formato Akoma Ntoso (lex.normativa.biblioteca.normattiva_akn.scarica), con l'URL dell'articolo
e la data dell'edizione letta. Un articolo già presente non si riscrive. Nessuna norma si inventa: se il testo non si
legge, l'articolo non entra e lo script lo dice.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sqlite3
import sys
from datetime import date
from pathlib import Path

RADICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RADICE))
REGISTRO = RADICE / "lex" / "harness" / "dati" / "norme_vigenti_istituti.json.gz"

# chiave → (URN dell'atto, numero dell'articolo, estremi, citazione, rubrica)
AGGIUNTE: dict[str, tuple[str, str, str, str, str]] = {
    # Contratti agrari (terza revisione: affitto di fondi rustici senza la legge speciale).
    "l203:1": ("urn:nir:stato:legge:1982-05-03;203", "1", "art. 1 l. 203/1982", "art. 1 l. 203/1982", "Affitto a coltivatore diretto"),
    "l203:4": ("urn:nir:stato:legge:1982-05-03;203", "4", "art. 4 l. 203/1982", "art. 4 l. 203/1982", "Rinnovazione tacita"),
    "l203:22": ("urn:nir:stato:legge:1982-05-03;203", "22", "art. 22 l. 203/1982", "art. 22 l. 203/1982",
                "Durata dei contratti di affitto a conduttore non coltivatore diretto"),
    "l203:45": ("urn:nir:stato:legge:1982-05-03;203", "45", "art. 45 l. 203/1982", "art. 45 l. 203/1982", "Efficacia degli accordi"),
    "dlgs150:11": ("urn:nir:stato:decreto.legislativo:2011-09-01;150", "11", "art. 11 d.lgs. 150/2011", "art. 11 d.lgs. 150/2011",
                   "Delle controversie agrarie"),
    # Apprendisti e legge sui licenziamenti (Corte cost. 14/1970 e 169/1973).
    "l604:10": ("urn:nir:stato:legge:1966-07-15;604", "10", "art. 10 l. 604/1966", "art. 10 l. 604/1966", "Ambito di applicazione"),
    # Atti persecutori: ammonimento del questore e procedibilità d'ufficio per il soggetto ammonito (quarta revisione).
    "dl11_2009:8": ("urn:nir:stato:decreto.legge:2009-02-23;11", "8", "art. 8 d.l. 11/2009", "art. 8 d.l. 11/2009",
                    "Ammonimento"),
    # Clausole vessatorie: la clausola negoziata individualmente non è vessatoria (quarta revisione, foro del consumatore).
    "dlgs206:34": ("urn:nir:stato:decreto.legislativo:2005-09-06;206", "34", "art. 34 d.lgs. 206/2005",
                   "art. 34 d.lgs. 206/2005 (codice del consumo)", "Accertamento della vessatorieta' delle clausole"),
}


def _dalla_biblioteca(conn: sqlite3.Connection, urn: str, numero: str) -> tuple[str, str, str] | None:
    migliore = None
    for did, in conn.execute("SELECT id FROM normative_documents WHERE urn = ? ORDER BY vigenza DESC", (urn,)):
        r = conn.execute("SELECT id, article_text FROM normative_articles WHERE document_id=? AND article_number=? "
                         "ORDER BY length(article_text) DESC LIMIT 1", (did, numero)).fetchone()
        if r and (migliore is None or len(r[1] or "") > len(migliore[2])):
            migliore = (str(did), str(r[0]), " ".join((r[1] or "").split()))
    return migliore


def _da_normattiva(urn: str, numeri: list[str]) -> tuple[dict[str, str], str]:
    from lxml import etree

    from lex.normativa.biblioteca.normattiva_akn import NS, _numero, _testo, scarica

    atto = scarica(urn, date.today().strftime("%Y%m%d"))
    radice = etree.fromstring(atto.xml, etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True))
    articoli = {}
    for el in radice.iter("{%s}article" % NS["a"]):
        num = el.find("a:num", NS)
        if num is not None:
            articoli.setdefault(_numero(_testo(num)), " ".join(_testo(el).split()))
    return {n: articoli[n] for n in numeri if n in articoli}, atto.data_espressione or ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, required=True)
    a = ap.parse_args()
    with gzip.open(REGISTRO, "rt", encoding="utf-8") as f:
        dati = json.load(f)
    conn = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    mancanti: dict[str, list[str]] = {}
    aggiunte = 0
    for chiave, (urn, numero, estremi, citazione, rubrica) in AGGIUNTE.items():
        if chiave in dati["norme"]:
            continue
        r = _dalla_biblioteca(conn, urn, numero)
        if r is None:
            mancanti.setdefault(urn, []).append(chiave)
            continue
        dati["norme"][chiave] = {
            "estremi": estremi, "citazione": citazione, "rubrica": rubrica, "testo": r[2],
            "url": f"https://www.normattiva.it/uri-res/N2Ls?{urn}~art{numero}", "aggiornamento": "", "vigente": True,
            "document_id": r[0], "article_id": r[1], "origine": "biblioteca di consultazione (testo vigente Normattiva)",
            "sha256": hashlib.sha256(r[2].encode()).hexdigest()}
        aggiunte += 1
        print(f"{chiave}: letto dalla biblioteca ({len(r[2])} caratteri)")
    for urn, chiavi in mancanti.items():
        testi, edizione = _da_normattiva(urn, [AGGIUNTE[k][1] for k in chiavi])
        for k in chiavi:
            _urn, numero, estremi, citazione, rubrica = AGGIUNTE[k]
            if numero not in testi:
                print(f"{k}: articolo non trovato su Normattiva, non aggiunto")
                continue
            dati["norme"][k] = {
                "estremi": estremi, "citazione": citazione, "rubrica": rubrica, "testo": testi[numero],
                "url": f"https://www.normattiva.it/uri-res/N2Ls?{urn}~art{numero}",
                "aggiornamento": date.fromisoformat(edizione).strftime("%d/%m/%Y") if edizione else "", "vigente": True,
                "origine": f"Normattiva, testo vigente letto il {date.today().strftime('%d/%m/%Y')} (Akoma Ntoso)",
                "sha256": hashlib.sha256(testi[numero].encode()).hexdigest()}
            aggiunte += 1
            print(f"{k}: letto da Normattiva ({len(testi[numero])} caratteri, edizione {edizione})")
    if aggiunte:
        dati["norme"] = dict(sorted(dati["norme"].items()))
        with gzip.GzipFile(REGISTRO, "wb", mtime=0) as g:
            g.write(json.dumps(dati, ensure_ascii=False).encode("utf-8"))
    print(f"aggiunte: {aggiunte}; norme nel registro: {len(dati['norme'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
