"""Aggiorna l'archivio locale dell'Indice delle Pubbliche Amministrazioni (IndicePA, dati aperti AgID).

Scarica l'elenco pubblico completo degli enti (nessuna ricerca per nome: nessun dato dei fascicoli esce dallo
studio) e scrive ``pct/data/indice_pa_enti.json.gz`` con denominazione, acronimo, codice fiscale, sede (indirizzo,
CAP, comune e provincia dal codice ISTAT) e PEC di ogni pubblica amministrazione e gestore di pubblici servizi.

Fonte: https://indicepa.gov.it/ipa-dati/dataset/enti (licenza CC-BY 4.0), art. 6-ter d.lgs. 82/2005 (CAD).
Uso: python scripts/aggiorna_indice_pa.py [--file enti.xlsx]
"""
from __future__ import annotations

import argparse
import gzip
import json
import sqlite3
import sys
import urllib.request
import zipfile
from datetime import date
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET

RADICE = Path(__file__).resolve().parents[1]
URL = ("https://indicepa.gov.it/ipa-dati/dataset/5baa3eb8-266e-455a-8de8-b1f434c279b2/resource/"
       "d09adf99-dc10-4349-8c53-27b1e5aa97b6/download/enti.xlsx")
PAGINA = "https://indicepa.gov.it/ipa-dati/dataset/enti"
USCITA = RADICE / "pct" / "data" / "indice_pa_enti.json.gz"
TIPOLOGIE = {"Pubbliche Amministrazioni", "Gestori di Pubblici Servizi"}
_NS = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def righe_xlsx(dati: bytes) -> list[list[str]]:
    """Le righe del primo foglio di un file xlsx, con la sola libreria standard."""
    with zipfile.ZipFile(BytesIO(dati)) as z:
        condivise = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("x:si", _NS):
                condivise.append("".join(t.text or "" for t in si.iter(f"{{{_NS['x']}}}t")))
        foglio = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
    righe = []
    for riga in foglio.iter(f"{{{_NS['x']}}}row"):
        valori: dict[int, str] = {}
        for cella in riga.findall("x:c", _NS):
            colonna = "".join(c for c in cella.get("r", "") if c.isalpha())
            indice = 0
            for c in colonna:
                indice = indice * 26 + ord(c) - 64
            v = cella.find("x:v", _NS)
            testo = cella.find("x:is/x:t", _NS)
            valore = v.text if v is not None else (testo.text if testo is not None else "")
            if cella.get("t") == "s" and valore:
                valore = condivise[int(valore)]
            valori[indice - 1] = str(valore or "").strip()
        if valori:
            righe.append([valori.get(i, "") for i in range(max(valori) + 1)])
    return righe


def comuni_istat() -> dict[str, tuple[str, str]]:
    db = RADICE / "pct" / "data" / "territorio_italia.sqlite"
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as conn:
        return {str(r[0]): (str(r[1]), str(r[2])) for r in
                conn.execute("SELECT codice_istat, nome, sigla_provincia FROM comuni")}


def enti(righe: list[list[str]]) -> list[dict[str, str]]:
    intestazione, *dati = righe
    col = {nome: i for i, nome in enumerate(intestazione)}
    comuni = comuni_istat()

    def v(riga: list[str], nome: str) -> str:
        i = col.get(nome)
        return riga[i].strip() if i is not None and i < len(riga) else ""

    out = []
    for riga in dati:
        if v(riga, "Tipologia") not in TIPOLOGIE:
            continue
        pec = next((v(riga, f"Mail{n}") for n in range(1, 6)
                    if v(riga, f"Tipo_Mail{n}").lower() == "pec" and v(riga, f"Mail{n}")), "")
        comune, provincia = comuni.get(v(riga, "Codice_comune_ISTAT").zfill(6), ("", ""))
        out.append({"ipa": v(riga, "Codice_IPA"), "nome": v(riga, "Denominazione_ente"), "acronimo": v(riga, "Acronimo"),
                    "cf": v(riga, "Codice_fiscale_ente"), "tipologia": v(riga, "Tipologia"),
                    "indirizzo": v(riga, "Indirizzo"), "cap": v(riga, "CAP"), "comune": comune, "provincia": provincia,
                    "pec": pec.lower(), "aggiornato": v(riga, "Data_aggiornamento")})
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--file", help="enti.xlsx già scaricato dall'IndicePA")
    args = parser.parse_args()
    if args.file:
        dati = Path(args.file).read_bytes()
    else:
        richiesta = urllib.request.Request(URL, headers={"User-Agent": "IUSENTRA-archivio-IndicePA"})
        with urllib.request.urlopen(richiesta, timeout=600) as risposta:  # noqa: S310 - URL ufficiale fisso
            dati = risposta.read()
    elenco = enti(righe_xlsx(dati))
    if len(elenco) < 1000:
        print(f"Elenco troppo corto ({len(elenco)} enti): archivio non sostituito.", file=sys.stderr)
        return 1
    archivio = {"fonte": "Indice delle Pubbliche Amministrazioni (IndicePA), dati aperti AgID, licenza CC-BY 4.0",
                "url": PAGINA, "file": URL, "scaricato_il": date.today().isoformat(), "enti": elenco}
    USCITA.write_bytes(gzip.compress(json.dumps(archivio, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9))
    print(f"{len(elenco)} enti scritti in {USCITA.relative_to(RADICE)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
