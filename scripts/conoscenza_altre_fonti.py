"""Passaggi della giustizia amministrativa e della prassi (Agenzia delle Entrate, INPS) per le schede di istituto.

Uso: python scripts/conoscenza_altre_fonti.py --ga ga_testi.sqlite --prassi prassi.sqlite [--copia DIR]

Gli archivi sono scritti dallo scheduler mentre si leggono: si legge SOLO da una copia coerente fatta con l'API di
backup di SQLite (``--copia``, cartella su D:). Se l'archivio appartiene a un altro utente e non si apre dall'esterno,
la copia si fa dentro il container dello scheduler (``docker exec``, archivio montato in /data) e si porta fuori.

Per le norme degli istituti delle materie amministrative, tributarie e previdenziali si cerca la CITAZIONE della norma
come frase negli indici a testo pieno (stesse interrogazioni di ``scripts/sentenze_per_norma.py``) e si legge il testo
del provvedimento o del documento di prassi: entra solo chi cita QUELL'articolo di QUELL'atto, con il passaggio letto
(stessa espressione di ``lex/conoscenza/citazioni.modello_citazione``). Gli archivi si aprono in sola lettura
(immutabili); si scrivono estremi, indirizzo ufficiale, data, passaggio e impronta del testo letto in
``lex/conoscenza/dati/passaggi_altre_fonti.json``. Nessuna classificazione favorevole/contraria.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import zlib
from datetime import date
from pathlib import Path

RADICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RADICE))

from scripts.conoscenza_passaggi_pronunce import passaggio  # noqa: E402

USCITA = RADICE / "lex" / "conoscenza" / "dati" / "passaggi_altre_fonti.json"
PER_NORMA = 3
MATERIE_GA = {"amministrativo", "esecuzione contro la PA", "pubblico impiego", "immigrazione"}
MATERIE_PRASSI = {"tributario", "previdenza", "crisi d'impresa e sovraindebitamento", "lavoro", "pubblico impiego"}


def _apri(percorso: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{percorso}?mode=ro&immutable=1", uri=True)


DATI_HOST, DATI_CONTAINER, SCHEDULER = "/home/antmm2605/iusentra-local-2440/data", "/data", "iusentra-scheduler"


def copia_coerente(sorgente: Path, cartella: Path) -> Path:
    """Copia coerente con l'API di backup di SQLite (mai la lettura diretta dell'archivio mentre lo scheduler scrive)."""
    import subprocess

    cartella.mkdir(parents=True, exist_ok=True)
    dest = cartella / sorgente.name
    dest.unlink(missing_ok=True)
    try:
        src = sqlite3.connect(f"file:{sorgente}?mode=ro", uri=True)
        src.execute("SELECT count(*) FROM sqlite_master").fetchone()
        with sqlite3.connect(dest) as d:
            src.backup(d)
        src.close()
        return dest
    except sqlite3.OperationalError:
        pass
    interno = str(sorgente).replace(DATI_HOST, DATI_CONTAINER, 1)
    tmp = f"/tmp/copia-{sorgente.name}"
    codice = (f"import sqlite3;s=sqlite3.connect('file:{interno}?mode=ro',uri=True);d=sqlite3.connect('{tmp}');"
              f"s.backup(d);d.close();print(d)")
    subprocess.run(["docker", "exec", SCHEDULER, "python", "-c", codice], check=True, capture_output=True)
    subprocess.run(["docker", "cp", f"{SCHEDULER}:{tmp}", str(dest)], check=True, capture_output=True)
    subprocess.run(["docker", "exec", SCHEDULER, "rm", "-f", tmp], check=False, capture_output=True)
    with sqlite3.connect(dest) as c:
        if c.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError(f"copia di {sorgente.name} non coerente")
    return dest


def _testo(blob) -> str:
    if not blob:
        return ""
    try:
        return zlib.decompress(blob).decode("utf-8", "replace")
    except (zlib.error, TypeError):
        return blob.decode("utf-8", "replace") if isinstance(blob, bytes) else str(blob)


def norme_per_fonte() -> tuple[list[str], list[str]]:
    from lex.conoscenza.istituti import carica

    ga, prassi = [], []
    for i in carica()[1]:
        for n in i.norme:
            if (i.materia in MATERIE_GA or n.chiave.startswith("cpa:")) and n.chiave not in ga:
                ga.append(n.chiave)
            if (i.materia in MATERIE_PRASSI or n.chiave.startswith("dlgs546:")) and n.chiave not in prassi:
                prassi.append(n.chiave)
    return ga, prassi


def cerca(conn, tabella_fts: str, chiave: str) -> set[str]:
    from lex.harness.norme import NORME
    from lex.normativa.citazioni_norma import interrogazioni

    ids: set[str] = set()
    for domanda in interrogazioni(chiave, NORME[chiave].estremi):
        try:
            ids.update(r[0] for r in conn.execute(f"SELECT id FROM {tabella_fts} WHERE {tabella_fts} MATCH ?", (domanda,)))
        except sqlite3.OperationalError:
            continue
    return ids


def leggi_ga(conn, chiavi: list[str]) -> dict[str, list[dict]]:
    from lex.conoscenza.citazioni import modello_citazione
    from lex.harness.norme import NORME

    out: dict[str, list[dict]] = {}
    for k in chiavi:
        rx = modello_citazione(NORME[k].citazione)
        if not rx:
            continue
        ids = cerca(conn, "provvedimenti_fts", k)
        righe = []
        for ident in ids:
            r = conn.execute("SELECT id, nome_sede, tipo, numero, anno, url, testo_z, sha256, pubblicato_il, oggetto "
                             "FROM provvedimenti WHERE id=?", (ident,)).fetchone()
            if r:
                righe.append(r)
        righe.sort(key=lambda r: (r[4], r[3]), reverse=True)
        trovati = []
        for r in righe:
            t = passaggio(_testo(r[6]), rx)
            if not t:
                continue
            numero = str(r[3])
            trovati.append({"fonte": "giustizia amministrativa", "organo": r[1], "tipo": r[2].lower(), "numero": numero,
                            "anno": str(r[4]), "data": r[8], "url": r[5], "oggetto": (r[9] or "")[:200],
                            "estremi": f"{r[1]}, {r[2].lower()} n. {numero[-5:].lstrip('0') if len(numero) > 6 else numero}/{r[4]}",
                            "citazione_norma": NORME[k].citazione, "passaggio": t, "tipo_testo": "testo integrale",
                            "versione": (r[7] or hashlib.sha256(t.encode()).hexdigest())[:16]})
            if len(trovati) >= PER_NORMA:
                break
        if trovati:
            out[k] = trovati
        print(f"GA {k}: {len(ids)} citazioni, {len(trovati)} passaggi", flush=True)
    return out


def leggi_prassi(conn, chiavi: list[str]) -> dict[str, list[dict]]:
    from lex.conoscenza.citazioni import modello_citazione
    from lex.harness.norme import NORME

    out: dict[str, list[dict]] = {}
    for k in chiavi:
        rx = modello_citazione(NORME[k].citazione)
        if not rx:
            continue
        ids = cerca(conn, "documenti_fts", k)
        righe = [conn.execute("SELECT id, ente, tipo, numero, data, oggetto, url, testo_z, sha256 FROM documenti WHERE id=?",
                              (i,)).fetchone() for i in ids]
        righe = sorted([r for r in righe if r], key=lambda r: r[4], reverse=True)
        trovati = []
        for r in righe:
            t = passaggio(_testo(r[7]), rx)
            if not t:
                continue
            anno = (r[4] or "")[:4]
            trovati.append({"fonte": "prassi", "ente": r[1], "tipo": r[2], "numero": str(r[3]), "anno": anno, "data": r[4],
                            "url": r[6], "oggetto": (r[5] or "")[:200],
                            "estremi": f"{r[1]}, {r[2].lower()} n. {r[3]} del {'/'.join(reversed((r[4] or '').split('-')))}",
                            "citazione_norma": NORME[k].citazione, "passaggio": t, "tipo_testo": "documento di prassi",
                            "versione": (r[8] or hashlib.sha256(t.encode()).hexdigest())[:16]})
            if len(trovati) >= PER_NORMA:
                break
        if trovati:
            out[k] = trovati
        print(f"PRASSI {k}: {len(ids)} citazioni, {len(trovati)} passaggi", flush=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ga", type=Path, required=True)
    ap.add_argument("--prassi", type=Path, required=True)
    ap.add_argument("--copia", type=Path, required=True, help="cartella delle copie coerenti (su D:)")
    a = ap.parse_args()
    a.ga, a.prassi = copia_coerente(a.ga, a.copia), copia_coerente(a.prassi, a.copia)
    ga, prassi = norme_per_fonte()
    dati = {"metodo": __doc__.split("\n\n")[1].replace("\n", " "), "letto_il": date.today().isoformat(),
            "archivi": {"giustizia amministrativa": a.ga.name, "prassi": a.prassi.name},
            "giustizia_amministrativa": leggi_ga(_apri(a.ga), ga), "prassi": leggi_prassi(_apri(a.prassi), prassi)}
    USCITA.write_text(json.dumps(dati, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"norme_ga": len(dati["giustizia_amministrativa"]), "norme_prassi": len(dati["prassi"]),
                      "passaggi": sum(len(v) for v in dati["giustizia_amministrativa"].values()) +
                      sum(len(v) for v in dati["prassi"].values())}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
