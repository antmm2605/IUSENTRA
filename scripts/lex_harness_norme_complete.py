"""Articoli salvati nel motore di Lex senza una lettera o un comma: si completano dalla biblioteca di consultazione.

Uso:
  python scripts/lex_harness_norme_complete.py --db <codici_leggi.sqlite> [--prova]

Il 28/12/2026 si è visto che la prima lettura della biblioteca aveva perso gli elementi di elenco che Normattiva apre con
il segno di modifica «((», per esempio la lettera c) dell'art. 25-novies del codice della crisi (debiti IVA) e la lettera
e) dell'art. 546 c.p.p. (motivazione della sentenza). La biblioteca di oggi li contiene.

Lo script corregge i due file che conservano i testi (registro degli istituti e testi integrali dei codici) e solo quando
la correzione è certa: ogni parola del testo salvato c'è anche nella biblioteca, nello stesso ordine, e la biblioteca ha in
più almeno una lettera o un comma numerato. Un testo diverso per altre ragioni (edizione più nuova, titolo del capo stampato
in coda all'articolo) non si tocca. Lo script si può rilanciare: un articolo già completo non cambia.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path

RADICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RADICE))
DATI = RADICE / "lex" / "harness" / "dati"
REGISTRO = DATI / "norme_vigenti_istituti.json.gz"
TESTI = DATI / "testi_codici.json.gz"
_SUFFISSO = r"(?:bis|ter|quater|quinquies|sexies|septies|octies|novies|decies)"
_VOCE = re.compile(rf"(?:(?<=[\s;:.(,])|^)([a-z]{{1,2}}(?:-{_SUFFISSO})?)\)\s|(?<=[\s.;(])(\d{{1,2}}(?:-{_SUFFISSO})?)\.\s(?=[A-Z(«])")
_URN_ARTICOLO = re.compile(r":(\d{4}-\d{2}-\d{2};\d+)[^~]*~art([0-9a-z.]+)")


_AVVISO = re.compile(r"\s*\[AVVISO:[^\]]{0,600}\]")
_INTESTAZIONE = re.compile(rf"^\W*Art\.?\s*\d+(?:[\s\-]*{_SUFFISSO})?(?:\.\d+)?\.?\s*", re.IGNORECASE)
# Il titolo del capo o della sezione che segue, stampato in coda all'ultimo articolo di quella prima.
_TITOLO_IN_CODA = re.compile(rf"(?<=[.;)])\s+(?:Capo|Sezione|Titolo|Parte|Libro)\s+[IVXLC]+(?:[\s\-]*{_SUFFISSO})?\b[^.;]{{0,300}}$", re.IGNORECASE)
_TITOLO_MAIUSCOLO = re.compile(r"\s+(?:CAPO|SEZIONE|TITOLO)\s+[IVXLC]+\b[^.;a-z]{0,300}$")
# Sotto questa misura la differenza è un segno di stampa (un numero di nota, un apostrofo), non una lettera dell'elenco.
PAROLE_DI_UNA_VOCE = 8


def pulito(testo: str) -> str:
    """Il testo dell'articolo senza segni di modifica «((…))», numeri di nota e note di aggiornamento."""
    corpo = re.split(r"\s-{5,}|\sAGGIORNAMENTO", str(testo or ""), maxsplit=1)[0]
    corpo = _AVVISO.sub("", re.sub(r"\(\(\d{1,3}\)\)", " ", corpo))
    corpo = re.sub(r"\s+([;,.])", r"\1", " ".join(corpo.replace("((", " ").replace("))", " ").split()))
    return _TITOLO_MAIUSCOLO.sub("", _TITOLO_IN_CODA.sub("", corpo))


def voci(testo: str) -> dict[str, int]:
    """Quante volte compare ogni lettera o comma: «c)», «f-bis)», «2.»; il numero dell'articolo non conta."""
    conta: dict[str, int] = {}
    for m in _VOCE.finditer(_INTESTAZIONE.sub("", testo)):
        segno = m.group(1) or m.group(2)
        conta[segno] = conta.get(segno, 0) + 1
    return conta


def _parole(testo: str) -> list[str]:
    piano = testo.lower().translate(str.maketrans("àèéìòùÀÈÉÌÒÙ", "aeeiouaeeiou"))
    return re.findall(r"[a-z0-9]+", re.sub(r"\(\d{1,3}\)", " ", piano).replace("'", " ").replace("’", " "))


def manca_una_voce(salvato: str, biblioteca: str) -> bool:
    """Vero se la biblioteca ha tutto il testo salvato, nello stesso ordine, e in più una lettera o un comma."""
    salvato = pulito(salvato)
    prima, dopo = voci(salvato), voci(biblioteca)
    if not any(n > prima.get(segno, 0) for segno, n in dopo.items()):
        return False
    parole = _parole(salvato)
    intere = _parole(biblioteca)
    if len(intere) - len(parole) < PAROLE_DI_UNA_VOCE:
        return False
    resto = iter(intere)
    return all(parola in resto for parola in parole)


class Biblioteca:
    """Tutti gli articoli della biblioteca, letti una volta: per ogni atto e numero il testo più lungo fra le edizioni."""

    def __init__(self, percorso: Path) -> None:
        conn = sqlite3.connect(f"file:{percorso}?mode=ro", uri=True)
        self._testi: dict[tuple[str, str], str] = {}
        for urn, numero, testo in conn.execute(
                "SELECT d.urn, a.article_number, a.article_text FROM normative_articles a "
                "JOIN normative_documents d ON a.document_id = d.id"):
            atto = re.search(r"\d{4}-\d{2}-\d{2};\d+", str(urn or ""))
            if not atto or not testo:
                continue
            chiave = (atto.group(0), re.sub(r"[.\-\s]", "", str(numero or "").lower().replace("art.", "")))
            if len(testo) > len(self._testi.get(chiave, "")):
                self._testi[chiave] = testo

    def articolo(self, atto: str, numero: str) -> str:
        """«1942-03-16;262», «2697» → testo pulito, o stringa vuota se l'articolo non c'è."""
        return pulito(self._testi.get((atto, re.sub(r"[.\-\s]", "", numero.lower())), ""))


def completa_registro(biblioteca: Biblioteca) -> tuple[dict, list[str]]:
    dati = json.loads(gzip.decompress(REGISTRO.read_bytes()).decode("utf-8"))
    completate = []
    for chiave, voce in dati["norme"].items():
        m = _URN_ARTICOLO.search(str(voce.get("url") or ""))
        if not m or not voce.get("testo") or not voce.get("vigente"):
            continue
        testo = biblioteca.articolo(m.group(1), m.group(2))
        if testo and manca_una_voce(voce["testo"], testo):
            dati["norme"][chiave] = {**voce, "testo": testo, "sha256": hashlib.sha256(testo.encode()).hexdigest()}
            completate.append(chiave)
    return dati, completate


def completa_codici(biblioteca: Biblioteca) -> tuple[dict, list[str]]:
    from lex.ricerca_unica.nomi_atti import ATTI_NOTI

    dati = json.loads(gzip.decompress(TESTI.read_bytes()).decode("utf-8"))
    code = {"cc": "1942-03-16;262", "cpc": "1940-10-28;1443", "cp": "1930-10-19;1398", "cpp": "1988-09-22;447"}
    code.update({n.chiave: f"{n.data};{n.numero}" for n in ATTI_NOTI if n.chiave not in code and getattr(n, "data", "")})
    completate = []
    for sigla, articoli in dati["testi"].items():
        for numero, salvato in articoli.items():
            testo = biblioteca.articolo(code[sigla], numero) if sigla in code else ""
            if testo and manca_una_voce(salvato, testo):
                articoli[numero] = testo
                completate.append(f"{sigla}:{numero}")
    return dati, completate


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, required=True)
    ap.add_argument("--prova", action="store_true", help="dice che cosa cambierebbe, senza scrivere")
    a = ap.parse_args()
    biblioteca = Biblioteca(a.db)
    for nome, file, completa in (("registro", REGISTRO, completa_registro), ("codici", TESTI, completa_codici)):
        dati, completate = completa(biblioteca)
        print(f"{nome}: {len(completate)} articoli completati", *completate, sep="\n  ")
        if completate and not a.prova:
            contenuto = json.dumps(dati, ensure_ascii=False, sort_keys=file is TESTI).encode("utf-8")
            file.write_bytes(gzip.compress(contenuto, compresslevel=9, mtime=0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
