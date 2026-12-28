"""Istantanea delle norme delle fattispecie per materia dalla biblioteca di consultazione (testo vigente Normattiva).

Uso: python scripts/lex_harness_norme_materie.py <codici_leggi.sqlite>
     python scripts/lex_harness_norme_materie.py <codici_leggi.sqlite> --solo chiave,chiave   (aggiunge o aggiorna solo
                                                  quelle voci nell'istantanea esistente, senza rileggere le altre)

I testi ufficiali dell'Unione che la biblioteca non contiene (trattati, regolamento di procedura del Tribunale) stanno in
``lex/harness/dati/testi_ufficiali_ue.json``, scaricati dall'Ufficio delle pubblicazioni dell'Unione con indirizzo, data
di consultazione e impronta: entrano nell'istantanea con la loro fonte, senza passare dalla biblioteca.

Per ogni voce di ``lex/harness/norme_materie.py`` legge, in sola lettura, l'edizione più recente dell'atto (prima le
edizioni «VIGENTE_AL:<data>» acquisite con ``scripts/biblioteca_vigente.py aggiorna``, poi quella con più articoli) e
l'articolo con il numero indicato; scrive ``lex/harness/dati/norme_vigenti_materie.json`` con testo, URN Normattiva,
data della vigenza, impronta SHA-256. Un articolo abrogato o non trovato va fra i «mancanti»: l'harness non lo afferma.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
from datetime import date
from pathlib import Path

RADICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RADICE))

from lex.harness.norme import ISTANTANEA_MATERIE  # noqa: E402
from lex.harness.norme_materie import NORME_MATERIE  # noqa: E402


def _documento(conn: sqlite3.Connection, urn: str) -> tuple[int, str] | None:
    if urn == "regio.decreto:1942-03-16;262:1":  # preleggi: nella biblioteca hanno l'estremo del codice civile
        riga = conn.execute("SELECT id, coalesce(vigenza,'') FROM normative_documents WHERE collection_name='Lex fonti: preleggi' "
                            "AND urn LIKE '%regio.decreto:1942-03-16;262' ORDER BY id DESC").fetchone()
        return (riga[0], riga[1]) if riga else None
    righe = conn.execute(
        "SELECT d.id, coalesce(d.vigenza,''), count(a.id) n FROM normative_documents d JOIN normative_articles a "
        "ON a.document_id=d.id WHERE d.urn LIKE ? GROUP BY d.id", (f"%{urn}",)).fetchall()
    if not righe:
        return None
    # edizione «VIGENTE_AL» più recente; a parità, quella con più articoli
    migliore = max(righe, key=lambda r: (r[1].startswith("VIGENTE_AL:"), r[1] if r[1].startswith("VIGENTE_AL:") else "", r[2]))
    return migliore[0], migliore[1]


_FONTI_NON_NORMATTIVA = {
    # Disposizioni della Banca d'Italia sull'ABF: testo consolidato pubblicato dalla Banca d'Italia.
    "banca.italia:provvedimento:2009-06-18;abf": "https://www.bancaditalia.it/compiti/vigilanza/normativa/archivio-norme/"
                                                 "disposizioni/disposizioni/SMD_Disposizioni_ABF.pdf",
}


def _url(urn: str, numero: str) -> str:
    if urn in _FONTI_NON_NORMATTIVA:
        return _FONTI_NON_NORMATTIVA[urn]
    if urn == "unione.europea:regolamento:2006-12-12;1896":
        return "https://eur-lex.europa.eu/legal-content/IT/TXT/?uri=CELEX:32006R1896"
    if urn.startswith("unione"):
        return ""
    if urn.startswith("ministero."):   # i decreti dei ministri su Normattiva non hanno «stato» nell'estremo
        return f"https://www.normattiva.it/uri-res/N2Ls?urn:nir:{urn}~art{numero}"
    return f"https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:{urn}~art{numero}"


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    db = Path(sys.argv[1])
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    norme, mancanti = {}, {}
    anteriori_file = Path(__file__).resolve().parents[1] / "lex" / "harness" / "dati" / "testi_anteriori_materie.json"
    anteriori = json.loads(anteriori_file.read_text(encoding="utf-8"))["norme"] if anteriori_file.is_file() else {}
    ue_file = anteriori_file.with_name("testi_ufficiali_ue.json")
    ufficiali_ue = json.loads(ue_file.read_text(encoding="utf-8"))["norme"] if ue_file.is_file() else {}
    solo = set(sys.argv[sys.argv.index("--solo") + 1].split(",")) if "--solo" in sys.argv else set()
    if solo:
        precedente = json.loads(ISTANTANEA_MATERIE.read_text(encoding="utf-8"))
        norme, mancanti = dict(precedente.get("norme", {})), dict(precedente.get("mancanti", {}))
    for voce in NORME_MATERIE:
        chiave, _estremi, citazione, _rubrica, urn, numero = voce[:6]
        if solo and chiave not in solo:
            continue
        mancanti.pop(chiave, None)
        if chiave in ufficiali_ue:   # testo della Gazzetta ufficiale dell'Unione, con fonte e data di consultazione
            u = ufficiali_ue[chiave]
            if hashlib.sha256(u["testo"].encode()).hexdigest() != u["sha256"]:
                mancanti[chiave] = "testo ufficiale dell'Unione con impronta diversa da quella registrata"
                continue
            norme[chiave] = {"citazione": citazione, "testo": u["testo"], "url": u["url"], "titolo_atto": u["fonte"],
                             "aggiornamento": u["consultato_il"], "vigente": True,
                             "origine": f"Gazzetta ufficiale dell'Unione europea ({u['fonte']}; consultato il {u['consultato_il']})",
                             "sha256": u["sha256"]}
            continue
        if chiave in anteriori:   # testo anteriore a una riforma, scaricato da Normattiva in multivigenza
            a = anteriori[chiave]
            if a.get("stato") != "testo anteriore":
                mancanti[chiave] = a.get("stato", "testo anteriore non registrato")
                continue
            norme[chiave] = {"citazione": citazione, "testo": a["testo"], "url": a["url"], "titolo_atto": "",
                             "aggiornamento": a["vigente_al"], "vigente": False,
                             "origine": f"testo anteriore vigente al {a['vigente_al']} (Normattiva, multivigenza)",
                             "sha256": hashlib.sha256(a["testo"].encode()).hexdigest()}
            continue
        # (inizio, fine), o più coppie: solo i commi utili di un articolo molto lungo
        estratto = voce[6] if len(voce) > 6 else ()
        coppie = (estratto,) if estratto and isinstance(estratto[0], str) else estratto
        doc = _documento(conn, urn)
        if doc is None:
            mancanti[chiave] = "atto non presente nella biblioteca"
            continue
        r = conn.execute("SELECT id, article_text FROM normative_articles WHERE document_id=? AND article_number=? "
                         "ORDER BY length(article_text) DESC LIMIT 1", (doc[0], numero)).fetchone()
        if r is None:
            mancanti[chiave] = f"articolo {numero} non trovato nell'edizione {doc[0]}"
            continue
        testo = " ".join((r[1] or "").split())
        if coppie:
            limiti = [(testo.find(inizio), testo.find(fine)) for inizio, fine in coppie]
            if any(i < 0 or j <= i for i, j in limiti):
                mancanti[chiave] = f"commi {estratto} non trovati nell'articolo"
                continue
            testo = " (…) ".join(testo[i:j].strip() for i, j in limiti)
        if re.search(r"\(\(\s*(?:ARTICOLO|PROVVEDIMENTO) ABROGAT", testo[:200]):
            mancanti[chiave] = "articolo abrogato nel testo vigente"
            continue
        titolo = conn.execute("SELECT titolo FROM normative_documents WHERE id=?", (doc[0],)).fetchone()[0] or ""
        vig = doc[1][len("VIGENTE_AL:"):] if doc[1].startswith("VIGENTE_AL:") else ""
        agg = date.fromisoformat(vig).strftime("%d/%m/%Y") if vig else ""
        norme[chiave] = {"citazione": citazione, "testo": testo, "url": _url(urn, numero),
                         "titolo_atto": titolo, "aggiornamento": agg, "vigente": True, "document_id": str(doc[0]),
                         "article_id": str(r[0]), "origine": "biblioteca di consultazione (testo vigente Normattiva)",
                         "sha256": hashlib.sha256(testo.encode()).hexdigest()}
    if solo:
        uscita = {**precedente, "norme": norme, "mancanti": mancanti}
    else:
        uscita = {"generata_il": date.today().isoformat(), "archivio": str(db), "norme": norme, "mancanti": mancanti}
    ISTANTANEA_MATERIE.write_text(json.dumps(uscita, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(norme)} norme, {len(mancanti)} mancanti")
    for k, v in mancanti.items():
        print("  MANCA", k, v)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
