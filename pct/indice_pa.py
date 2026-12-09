"""Archivio locale dell'Indice delle Pubbliche Amministrazioni (IndicePA): sede, codice fiscale e PEC degli enti.

I dati vengono dall'elenco pubblico completo dell'IndicePA (dati aperti AgID, art. 6-ter d.lgs. 82/2005), salvato in
``pct/data/indice_pa_enti.json.gz`` da ``scripts/aggiorna_indice_pa.py``: la consultazione è locale, nessun nome di
controparte o di cliente esce dallo studio. Un ente si riconosce solo in modo univoco (codice fiscale, denominazione
esatta o acronimo unico): nel dubbio non si restituisce nulla.
"""
from __future__ import annotations

import gzip
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any

ARCHIVIO = Path(__file__).with_name("data") / "indice_pa_enti.json.gz"


def _chiave(testo: str) -> str:
    testo = unicodedata.normalize("NFKD", str(testo or ""))
    testo = "".join(c for c in testo if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", testo.casefold()).strip()


@lru_cache(maxsize=1)
def _indici() -> dict[str, Any]:
    try:
        archivio = json.loads(gzip.decompress(ARCHIVIO.read_bytes()))
    except (OSError, ValueError):
        return {"meta": {}, "cf": {}, "nome": {}, "acronimo": {}}
    per_cf: dict[str, list[dict]] = {}
    per_nome: dict[str, list[dict]] = {}
    per_acronimo: dict[str, list[dict]] = {}
    for ente in archivio.get("enti", []):
        per_cf.setdefault(ente.get("cf", ""), []).append(ente)
        per_nome.setdefault(_chiave(ente.get("nome", "")), []).append(ente)
        if len(ente.get("acronimo", "")) >= 2:
            per_acronimo.setdefault(ente["acronimo"].upper(), []).append(ente)
    meta = {k: v for k, v in archivio.items() if k != "enti"}
    return {"meta": meta, "cf": per_cf, "nome": per_nome, "acronimo": per_acronimo}


def fonte() -> dict[str, str]:
    """Fonte, URL e data dell'archivio in uso."""
    return dict(_indici()["meta"])


def trova_ente(nome: str = "", cf: str = "") -> dict[str, str] | None:
    """L'ente con quel codice fiscale, o con quella denominazione (o acronimo) se è uno solo."""
    indici = _indici()
    cf = re.sub(r"\s+", "", str(cf or ""))
    if cf and not cf.startswith("["):
        trovati = indici["cf"].get(cf, [])
        if len(trovati) == 1:
            return trovati[0]
        # Più uffici con lo stesso codice fiscale: vale quello che ha anche il nome indicato.
        stessi = [e for e in trovati if _chiave(e["nome"]) == _chiave(nome)]
        if len(stessi) == 1:
            return stessi[0]
    if nome:
        trovati = indici["nome"].get(_chiave(nome), [])
        if len(trovati) == 1:
            return trovati[0]
        if not trovati and re.fullmatch(r"[A-Za-z]{2,10}", nome.strip()):
            trovati = indici["acronimo"].get(nome.strip().upper(), [])
            if len(trovati) == 1:
                return trovati[0]
    return None


def sede(ente: dict[str, str]) -> str:
    """«Viale di Trastevere, 76/A, 00153 Roma (RM)»."""
    localita = " ".join(x for x in (ente.get("cap", ""), ente.get("comune", "")) if x)
    if ente.get("provincia"):
        localita += f" ({ente['provincia']})"
    return ", ".join(x for x in (ente.get("indirizzo", ""), localita.strip()) if x)
