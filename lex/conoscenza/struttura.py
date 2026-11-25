"""Struttura ufficiale degli atti (libri, titoli, capi, sezioni con le rubriche) dall'albero di Normattiva.

L'albero è quello della pagina pubblica dell'atto vigente su Normattiva (``uri-res/N2Ls?<URN>``): elenca le partizioni
con numero e rubrica e, sotto ciascuna, gli articoli. Il testo degli articoli non si legge da qui ma dalla biblioteca di
consultazione (testo vigente); dall'albero si prende solo la posizione dell'articolo nella partizione, così il nome
dell'istituto deriva dalla rubrica ufficiale della partizione e non dalla memoria.

``dati/struttura_atti.json`` (generato da ``scripts/conoscenza_struttura_atti.py``) conserva per ogni atto l'URL, la
data «vigente al» letta sulla pagina, l'impronta SHA-256 della pagina e le partizioni con gli articoli.
"""
from __future__ import annotations

import html
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from .istituti import DATI

STRUTTURA = DATI / "struttura_atti.json"

# Ordine dei livelli: un'intestazione di livello L chiude le partizioni di livello uguale o inferiore.
LIVELLI = {"parte": 1, "libro": 2, "titolo": 3, "capo": 4, "sezione": 5, "paragrafo": 6}
_ORDINALI = ("(?:PRIM|SECOND|TERZ|QUART|QUINT|SEST|SETTIM|OTTAV|NON|DECIM|UNDICESIM|DODICESIM|TREDICESIM|"
             "QUATTORDICESIM|QUINDICESIM|SEDICESIM|DICIASSETTESIM|DICIOTTESIM|DICIANNOVESIM|VENTESIM|UNIC)[OA]|PRELIMINARE")
_ETICHETTA = re.compile(r"^(PARTE|Parte|LIBRO|Libro|TITOLO|Titolo|CAPO|Capo|SEZIONE|Sezione|PARAGRAFO|Paragrafo|Par\.|§)"
                        r"(?:\s+([IVXLCDM]+|[0-9]+a?|(?i:" + _ORDINALI + r")|[A-Z])"
                        r"(?:[-\s]?(?:bis|ter|quater|quinquies|sexies|septies|octies|novies|decies|"
                        r"BIS|TER|QUATER|QUINQUIES|SEXIES|SEPTIES|OCTIES|NOVIES|DECIES))?)?\.?\s*$")
_TOKEN = re.compile(
    r'data-target="#coll_\d+"[^>]*>(.*?)</a></div><span class="snippets"><div id="coll_\d+" class="collapse show">'
    r'(.*?)</div>'
    r"|showArticle\('/atto/caricaArticolo\?([^']*)'[^>]*class=\"numero_articolo\">([^<]*)</a>", re.S)


def _livello(etichetta: str) -> str | None:
    m = _ETICHETTA.match(etichetta.strip())
    if not m:
        return None
    parola = m.group(1).lower()
    return "paragrafo" if parola in ("§", "par.") else parola


def _pulisci(testo: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", testo)).split())


def numero_articolo(testo: str) -> str:
    """«art. 473-bis.12» → «473bis.12»; «art. 1» → «1» (numerazione della biblioteca)."""
    t = _pulisci(testo).lower().replace("art.", "").replace("articolo", "").strip()
    return t.replace(" ", "").replace("-", "")


def analizza_albero(pagina: str) -> list[dict[str, Any]]:
    """Le partizioni dell'albero nell'ordine della pagina, ciascuna con il percorso completo e gli articoli.

    Ogni elemento: ``{"percorso": [{"livello", "numero", "rubrica"}...], "articoli": [{"numero", "gruppo", "tipo"}]}``.
    Un'intestazione fuori dalla gerarchia (es. il nome di un allegato) apre un livello «allegato» che azzera il resto."""
    partizioni: list[dict[str, Any]] = []
    corrente: list[dict[str, str]] = []
    aperta: dict[str, Any] | None = None
    for etichetta, snippet, query, numero in _TOKEN.findall(pagina):
        if query:
            p = dict(x.split("=", 1) for x in query.strip("&").split("&") if "=" in x)
            if aperta is None:
                aperta = {"percorso": [dict(c) for c in corrente], "articoli": []}
                partizioni.append(aperta)
            aperta["articoli"].append({"numero": numero_articolo(numero), "gruppo": p.get("art.idGruppo", ""),
                                       "tipo": p.get("art.flagTipoArticolo", "")})
            continue
        # Intestazione: l'etichetta del collegamento e, nello snippet, le eventuali intestazioni annidate separate da <br/>.
        # «((…))» segna nell'albero il testo modificato: si toglie il segno, le parole restano.
        righe = [_pulisci(r).replace("((", "").replace("))", "").strip() for r in re.split(r"<br\s*/?>", snippet)]
        righe = [r for r in righe if r]
        voci: list[list[str]] = []
        lab = _pulisci(etichetta).replace("((", " ").replace("))", " ").replace("...", " ").strip()
        sequenza = [lab] + righe
        for j, riga in enumerate(sequenza):
            liv = _livello(riga)
            if liv is not None:
                voci.append([liv, riga, ""])
            elif voci:
                # rubrica della partizione appena aperta, anche se l'albero la spezza su più righe
                voci[-1][2] = (voci[-1][2] + " " + riga).strip()
            elif j == 0:
                # intestazione senza numero (allegato, «Disposizioni sulla legge in generale»): livello radice
                voci.append(["allegato", "", riga])
        for liv, num, rub in voci:
            rango = LIVELLI.get(liv, 0)
            corrente = [c for c in corrente if LIVELLI.get(c["livello"], 0) < rango] if rango else []
            corrente.append({"livello": liv, "numero": num, "rubrica": rub})
        aperta = None
    return partizioni


@lru_cache(maxsize=1)
def carica() -> dict[str, Any]:
    try:
        return json.loads(STRUTTURA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"atti": {}}


def rubrica_leggibile(rubrica: str) -> str:
    """«DELLA RISOLUZIONE DEL CONTRATTO» → «Della risoluzione del contratto» (solo maiuscole: nessuna parola cambia)."""
    r = " ".join(rubrica.split()).strip(" .")
    if r.isupper():
        r = r[:1] + r[1:].lower()
    return r


_ACUTE = {"perche", "poiche", "affinche", "benche", "giacche", "sicche", "purche", "finche", "nonche", "ne", "se", "cosicche"}
_ACCENTO = {"a": "à", "e": "è", "i": "ì", "o": "ò", "u": "ù"}


def accenti(testo: str) -> str:
    """Normattiva scrive le vocali accentate finali con l'apostrofo («e'», «puo'», «liberta'»): per la lettura si
    rimette l'accento (acuto in «perché», «poiché»…). Le parole non cambiano: il confronto con il testo vigente
    (``lex.harness.norme.normalizza``) ignora accenti e apostrofi."""
    def sostituisci(m: re.Match) -> str:
        parola, vocale = m.group(1), m.group(2)
        base = (parola + vocale).lower()
        if vocale.lower() == "e" and base in _ACUTE:
            acc = "é"
        else:
            acc = _ACCENTO[vocale.lower()]
        return parola + (acc.upper() if vocale.isupper() else acc)

    return re.sub(r"\b([A-Za-z]*)([aeiouAEIOU])'(?=[\s,.;:)\]»]|$)", sostituisci, testo)
