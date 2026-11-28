"""Dichiarazioni di illegittimità costituzionale delle norme del registro di Lex, lette nelle note di Normattiva.

Uso:
  python scripts/conoscenza_pronunce_costituzionali.py --db <codici_leggi.sqlite>

Per ogni norma del registro (``lex.harness.norme.NORME``) si legge il testo della biblioteca di consultazione (se manca,
quello del registro) e dalle note «AGGIORNAMENTO (n)» si ricavano, per ogni sentenza della Corte costituzionale:
estremi, dispositivo letterale intero, parte colpita (commi e numeri), se colpisce l'intero articolo, e se il testo
risulta modificato dal legislatore dopo la pronuncia NELLO STESSO COMMA (una nota di un atto legislativo con data
successiva, senza che il testo vigente porti ancora il richiamo alla nota della sentenza, oppure l'articolo sostituito per
intero dall'ultima modifica): solo in quel caso la pronuncia riguarda un testo anteriore e non è una regola attuale. Scrive ``lex/conoscenza/dati/pronunce_costituzionali.json``. Sola lettura della biblioteca, nessuna rete.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
from datetime import date
from pathlib import Path

RADICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RADICE))
os.environ.setdefault("LEX_HARNESS_ARCHIVIO_VIVO", "0")

USCITA = RADICE / "lex" / "conoscenza" / "dati" / "pronunce_costituzionali.json"
_NOTA = re.compile(r"AGGIORNAMENTO\s*\((\d+)\)\s*(.*?)(?=(?:<!\[CDATA\[)?\s*-{4,}|AGGIORNAMENTO\s*\(\d+\)|$)", re.S)
_SENTENZA = re.compile(r"Corte\s+[Cc]o\w{0,2}tituzionale,?\s+con\s+(?:la\s+)?sentenza\s+(?P<data>[^,(]{0,70}?)\s*,?\s*n\.\s*(?P<num>\d+)"
                       r".{0,200}?ha\s+dichiarato\s*(?P<disp>.*)$", re.S)
_ATTO_LEGISLATIVO = re.compile(r"^(?:Successivamente\s+)?(?:Il|La|L')\s*(?:D\.\s?L\.|D\.\s?Lgs\.|L\.|D\.\s?P\.\s?R\.|DECRETO-LEGGE|"
                               r"LEGGE|DECRETO LEGISLATIVO)\s", re.I)
_ORDINALI = {"primo": "1", "prima": "1", "secondo": "2", "seconda": "2", "terzo": "3", "terza": "3", "quarto": "4",
             "quarta": "4", "quinto": "5", "quinta": "5", "sesto": "6", "sesta": "6", "settimo": "7", "ottavo": "8",
             "nono": "9", "decimo": "10", "ultimo": "ultimo"}
_PARZIALE = re.compile(r"\bcomm[ai]\b|\b(?:primo|second[oa]|terz[oa]|quart[oa]|quint[oa]|sest[oa]|settimo|ottavo|nono|decimo|"
                       r"ultimo)\b|\bn\.\s*\d|\bnumer[oi]\b|\blett(?:era|\.)|nella parte|limitatamente|per la parte|in quanto|"
                       r"combinato disposto|\bperiodo\b|\bcapoverso\b|\balinea\b", re.I)


_MESI = {m: i + 1 for i, m in enumerate("gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre "
                                         "dicembre".split())}
_DATA = re.compile(r"(\d{1,2})°?\s+(" + "|".join(_MESI) + r")\s+(\d{4})", re.I)


def _ultima_data(testo: str) -> str:
    """Ultima data scritta per esteso («22 settembre - 14 ottobre 2020» → 2020-10-14)."""
    trovate = [f"{int(a):04d}-{_MESI[m.lower()]:02d}-{int(g):02d}" for g, m, a in _DATA.findall(testo or "")]
    return trovate[-1] if trovate else ""


def _prima_data(testo: str) -> str:
    m = _DATA.search(testo or "")
    return f"{int(m.group(3)):04d}-{_MESI[m.group(2).lower()]:02d}-{int(m.group(1)):02d}" if m else ""


def _oggetto(disp: str, numero_articolo: str) -> str:
    """La parte del dispositivo che dice che cosa è colpito dell'articolo («dell'art. 6, secondo comma,»), senza il
    richiamo all'art. 27 l. 87/1953 e senza gli altri atti citati."""
    d = re.sub(r",?\s*(?:in via consequenziale,?\s*)?(?:ai sensi|a norma|in applicazione) dell['’ ]\s?art(?:icolo|\.)\s*27.{0,60}?n\.\s*87"
               r"(?:\s*\([^)]*\))?,?", " ", disp, flags=re.I)
    m = re.search(rf"presente articolo|\bart(?:icol[oi]|t?\.)\s*{re.escape(numero_articolo)}\b", d, re.I)
    if not m:
        return ""
    prima = d[max(0, m.start() - 45):m.start()]
    dopo = re.split(r"\(|nella parte|limitatamente|per la parte|in quanto|,?\s+del(?:la|lo|l['’])?\s+(?:legge|decreto|codice|d\.|l\.|r\.d|"
                    r"testo|regio|cod\.|c\.)|,\s*\d{2,4}\b|\s+e\s+\d{2,4}\b", d[m.end():m.end() + 90], maxsplit=1, flags=re.I)[0]
    return prima + " " + m.group(0) + " " + dopo


def commi_colpiti(oggetto: str) -> tuple[list[str], list[str]]:
    """(commi, numeri) colpiti: «comma 110», «commi 1 e 2», «secondo comma», «n. 4», «numero 7)»."""
    commi: list[str] = []
    for m in re.finditer(r"\bcomm[ai]\s+((?:\d+(?:-\w+)?(?:\s*,\s*|\s+e\s+)?)+)", oggetto, re.I):
        commi += re.findall(r"\d+(?:-(?:bis|ter|quater|quinquies|sexies))?", m.group(1))
    for m in re.finditer(r"\b(" + "|".join(_ORDINALI) + r")\s+(?:e\s+(" + "|".join(_ORDINALI) + r")\s+)?comma\b", oggetto, re.I):
        commi += [_ORDINALI[x.lower()] for x in m.groups() if x]
    # «n. 4» dopo l'articolo è il numero colpito; «10 maggio 1976, n. 358» è il numero di una legge e non conta.
    senza_leggi = re.sub(r"\b(?:" + "|".join(_MESI) + r")\s+\d{4}\s*,?\s*n\.\s*\d+", " ", oggetto, flags=re.I)
    senza_leggi = re.sub(r"\d{2,4}\s*,\s*n\.\s*\d+\s*(?=\()", " ", senza_leggi)   # anno tagliato: «76, n. 358 (che ha modificato…»
    numeri = re.findall(r"\b(?:n\.|numero)\s*(\d+)\)?", senza_leggi, re.I)
    return list(dict.fromkeys(commi)), list(dict.fromkeys(numeri))


# Pronunce dichiarate «su un testo anteriore» dalla revisione giuridica (terza revisione, §6): l'art. 130 cod. strada è
# colpito solo in combinato con il vecchio art. 120, comma 1, riscritto dalla l. 94/2009.
STORICHE_DICHIARATE: dict[str, set[tuple[str, str]]] = {
    "dlgs285": {("130", "Corte cost. n. 354/1998"), ("130", "Corte cost. n. 427/2000"), ("130", "Corte cost. n. 251/2001"),
                # Art. 126-bis, comma 2: il termine per comunicare i dati del conducente è stato riscritto (oggi sessanta giorni).
                ("126-bis", "Corte cost. n. 27/2005")},
}


_IN_CIFRE = {"cinque": 5, "dieci": 10, "quindici": 15, "venti": 20, "trenta": 30, "quaranta": 40, "cinquanta": 50,
             "sessanta": 60, "novanta": 90, "cento": 100, "centoventi": 120, "centocinquanta": 150, "centottanta": 180,
             "trecentosessanta": 360, "due": 2, "tre": 3, "sei": 6, "dodici": 12, "diciotto": 18}


def _numeri(t: str) -> str:
    """«centocinquanta giorni» → «150 giorni», per confrontare i termini scritti in lettere e in cifre."""
    return re.sub(r"\b(" + "|".join(sorted(_IN_CIFRE, key=len, reverse=True)) + r")\b", lambda m: str(_IN_CIFRE[m.group(1)]), t)


def _senza_segni(t: str) -> str:
    return " ".join(re.sub(r"[()\[\]«»\"“”']", " ", (t or "").lower()).split())


def analizza(testo: str, numero_articolo: str, atto: str = "") -> list[dict]:
    """Le dichiarazioni di illegittimità nelle note del testo di un articolo."""
    testo = " ".join((testo or "").split())
    inizio = testo.find("AGGIORNAMENTO")
    if inizio < 0:
        return []
    corpo, note = testo[:inizio], [(int(m.group(1)), m.group(2).strip()) for m in _NOTA.finditer(testo[inizio:])]
    corpo = re.sub(r"\[AVVISO:[^\]]*\]", " ", corpo)
    dentro = sum(len(x) for x in re.findall(r"\(\((.*?)\)\)", corpo))
    sostituito = len(corpo) > 80 and dentro / max(len(corpo), 1) > 0.8
    out: list[dict] = []
    for n, nota in note:
        m = _SENTENZA.search(nota)
        if not m or "illegittimit" not in m.group("disp")[:400]:
            continue
        anno = re.search(r"(\d{4})\s*$", (m.group("data") or "").strip())
        # Solo il dispositivo che riguarda l'articolo: se la nota prosegue con «Ha inoltre dichiarato», resta tutto.
        disp = re.split(r"\s+(?:TITOLO|CAPO|SEZIONE|LIBRO)\s+[IVX]+\b", m.group("disp"))[0].strip().strip(".").strip()
        estremi = f"Corte cost. n. {m.group('num')}" + (f"/{anno.group(1)}" if anno else "")
        if any(x["estremi"] == estremi for x in out):
            continue
        decisa = _ultima_data(m.group("data"))
        # Atti legislativi annotati sull'articolo con data successiva alla decisione: il testo è stato toccato dopo.
        dopo = [x for _k, x in note if _ATTO_LEGISLATIVO.search(x) and decisa and _prima_data(x[:90]) > decisa]
        # Stesso numero di articolo di un ALTRO testo: l'art. 19 delle disposizioni preliminari non è l'art. 19 del codice.
        if atto in ("cc", "cpc", "cp", "cpp") and re.search(
                rf"\bart(?:icolo|\.)\s*{re.escape(numero_articolo)}\b[^.;]{{0,40}}?(?:disposizioni preliminari|disposizioni sulla legge|"
                r"disposizioni (?:di|per l['’])\s?attuazione|disp\.\s?att|preleggi)", disp, re.I):
            continue
        oggetto = _oggetto(disp, numero_articolo)
        commi, numeri = commi_colpiti(oggetto)
        riguarda = bool(oggetto)
        # Terza revisione, causa C-bis: la pronuncia è «storica» solo se la modifica successiva ha toccato LO STESSO comma.
        # 1) Se il testo vigente porta ancora il richiamo alla nota della sentenza («(38)» accanto alla frase colpita), la
        #    disposizione colpita c'è ancora: la sentenza vale. 2) Se la nota dell'atto successivo dice quali commi ha
        #    toccato e non sono quelli colpiti, la sentenza vale. Nel dubbio la sentenza si riporta.
        richiamata = bool(re.search(rf"\(\(?\s*{n}\s*\)\)?", corpo))
        stesso_comma = []
        for x in dopo:
            toccati = commi_colpiti(x[:400])[0]
            if not commi or not toccati or set(commi) & set(toccati):
                stesso_comma.append(x)
        # 3) Anche con il richiamo ancora nel testo, la sentenza è superata se parla di un termine («centocinquanta
        #    giorni») o di parole («limitatamente alle parole …») che nel testo vigente non ci sono più.
        piano_corpo = _numeri(_senza_segni(corpo))
        termini_detti = set(re.findall(r"\b(\d+) (giorni|mesi|anni)\b", _numeri(_senza_segni(disp))))
        termini_corpo = set(re.findall(r"\b(\d+) (giorni|mesi|anni)\b", piano_corpo))
        # Il termine di cui parla la sentenza non c'è più e al suo posto, nella stessa unità, ce n'è un altro (150 → 90).
        termine_scomparso = bool(stesso_comma) and any(
            t not in termini_corpo and any(u == t[1] for _q, u in termini_corpo) for t in termini_detti)
        parole = [w for w in re.findall(r"limitatamente all[ea] parol[ea]\s*[«\"“]([^»\"”]{8,160})", disp)]
        parole_scomparse = bool(stesso_comma) and bool(parole) and all(_numeri(_senza_segni(w)) not in piano_corpo for w in parole)
        dichiarata = (numero_articolo, estremi) in STORICHE_DICHIARATE.get(atto, set())
        modificata = (bool(stesso_comma) and (not richiamata or termine_scomparso or parole_scomparse)) or dichiarata
        out.append({
            "estremi": estremi, "anno": anno.group(1) if anno else "", "nota": n, "dispositivo": disp,
            "data": decisa, "intero": riguarda and not _PARZIALE.search(oggetto) and not re.search(
                r"nella\s?part[ei]|nelle\s?parti|limitatamente|per la parte|in quanto|combinato disposto|negli stessi limiti|norma "
                r"desumibile|nel testo", disp, re.I),
            "commi": commi, "numeri": numeri,
            "storica": modificata or sostituito, "richiamata_nel_testo": richiamata,
            "motivo_storica": ("dichiarata dalla revisione giuridica: colpisce un testo poi riscritto" if dichiarata else
                               f"il comma colpito risulta modificato dopo la pronuncia ({stesso_comma[0][:70].strip()}…)"
                               if modificata else
                               "l'articolo risulta sostituito per intero dall'ultima modifica" if sostituito else ""),
        })
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, required=True)
    a = ap.parse_args()
    from lex.conoscenza.generatore import fonte_norma
    from lex.harness.norme import NORME, testo_norma

    conn = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    documenti: dict[str, list[int]] = {}
    for did, urn in conn.execute("SELECT id, urn FROM normative_documents ORDER BY vigenza DESC"):
        documenti.setdefault(urn, []).append(did)
    norme: dict[str, list[dict]] = {}
    non_aggiornati: list[str] = []
    conteggi = {"norme": 0, "dalla_biblioteca": 0, "dal_registro": 0, "con_pronunce": 0, "pronunce": 0, "storiche": 0, "intere": 0}
    for chiave in sorted(NORME):
        conteggi["norme"] += 1
        numero = chiave.split(":", 1)[1]
        f = fonte_norma(chiave) or {}
        m = re.search(r"N2Ls\?(urn:[^~!@]+)(?:~art([\w.-]+))?", f.get("url", ""))
        testo, origine = "", ""
        if m and m.group(1) in documenti and m.group(2):
            for did in documenti[m.group(1)]:
                r = conn.execute("SELECT article_text FROM normative_articles WHERE document_id=? AND article_number=? "
                                 "ORDER BY length(article_text) DESC LIMIT 1", (did, m.group(2))).fetchone()
                if r and len(r[0] or "") > len(testo):
                    testo, origine = r[0], "biblioteca di consultazione"
        # Avviso della biblioteca: le note riportano modifiche che il testo stampato può non avere (art. 646 c.p.: la pena
        # stampata è quella anteriore alla l. 3/2019). Le frasi di questi articoli non si copiano nelle schede.
        if "modifiche che potrebbero non risultare nel testo" in testo[:900]:
            non_aggiornati.append(chiave)
        t = testo_norma(chiave)
        if t is not None and "AGGIORNAMENTO" in t.testo and "AGGIORNAMENTO" not in testo:
            testo, origine = t.testo, "registro delle norme di Lex"
        conteggi["dalla_biblioteca" if origine.startswith("biblioteca") else "dal_registro"] += bool(testo)
        atto = chiave.split(":", 1)[0]
        trovate = analizza(testo, re.sub(r"(bis|ter|quater|quinquies|sexies|septies|octies|novies|decies)$", r"-\1", numero)
                           if not numero.isdigit() else numero, atto) or analizza(
            testo, re.match(r"\d+", numero).group(0) if re.match(r"\d+", numero) else numero, atto)
        if trovate:
            for x in trovate:
                x["origine"] = origine
            norme[chiave] = trovate
            conteggi["con_pronunce"] += 1
            conteggi["pronunce"] += len(trovate)
            conteggi["storiche"] += sum(x["storica"] for x in trovate)
            conteggi["intere"] += sum(x["intero"] for x in trovate)
    USCITA.write_text(json.dumps({
        "metodo": "note di aggiornamento di Normattiva (biblioteca di consultazione; in mancanza, registro delle norme di Lex): "
                  "dispositivo letterale intero, parte colpita, pronunce su testi poi modificati",
        "letto_il": date.today().isoformat(), "conteggi": conteggi, "testo_non_aggiornato": sorted(non_aggiornati),
        "norme": norme}, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8")
    print(json.dumps(conteggi, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
