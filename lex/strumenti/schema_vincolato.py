"""Schema JSON della risposta del modello, generato da ``mappa.json``, per la decodifica vincolata di llama.cpp.

Con lo schema in ``response_format`` il server llama.cpp lo converte in grammatica: il modello non può scrivere un nome
di strumento o di calcolatore che non esiste, un parametro o un campo non dichiarato, una scelta fuori dai valori
ammessi, una data che non sia gg/mm/aaaa, un numero scritto come testo. Restano possibili valori ammessi ma sbagliati
per la domanda (per questo la chiamata passa comunque dal validatore e le misure contano gli errori pericolosi).

``schema(ammessi)`` limita le scelte a un elenco di etichette («nome» dello strumento o «calcolo:<calcolatore>»): è il
vincolo della variante E (il modello sceglie solo fra i candidati proposti da regole e vicini).
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from .mappa import mappa

# Giorno 01-31, mese 01-12, anno 1900-2099: il validatore poi esclude i giorni inesistenti (31/02).
DATA = r"^(0[1-9]|[12][0-9]|3[01])/(0[1-9]|1[0-2])/(19|20)[0-9][0-9]$"
ATTO_NUMERATO = r"^(d\.lgs\.|d\.l\.|l\.|d\.p\.r\.|d\.m\.|r\.d\.|d\.p\.c\.m\.) [1-9][0-9]{0,3}/(19|20)[0-9][0-9]$"
_TESTO = {"type": "string", "minLength": 1, "maxLength": 160}


def etichetta(chiamata: dict[str, Any]) -> str:
    """«nome» o «calcolo:<calcolatore>»: l'unità di scelta (un calcolatore sbagliato è un errore diverso)."""
    if chiamata.get("nome") == "calcolo":
        return f"calcolo:{(chiamata.get('parametri') or {}).get('strumento', '')}"
    return str(chiamata.get("nome", ""))


def etichette() -> list[str]:
    nomi = [s["nome"] for s in mappa()["strumenti"] if s["nome"] != "calcolo"]
    return nomi + [f"calcolo:{c}" for c in sorted(mappa()["calcolatori"])]


def _atti() -> list[str]:
    valori = []
    for codice in mappa()["codici_normattiva"]:
        valori += [codice["chiave"], *codice["sinonimi"]]
    return sorted(set(valori))


def _parametro(spec: dict[str, Any]) -> dict[str, Any]:
    tipo = spec.get("tipo")
    if tipo == "data":
        return {"type": "string", "pattern": DATA}
    if tipo == "intero":
        return {"type": "integer"}
    if tipo == "booleano":
        return {"type": "boolean"}
    if tipo == "scelta":
        return {"type": "string", "enum": list(spec.get("valori", []))}
    if spec.get("valori_da") == "codici_normattiva":
        return {"anyOf": [{"type": "string", "enum": _atti()}, {"type": "string", "pattern": ATTO_NUMERATO}]}
    return dict(_TESTO)


def _campo(spec: dict[str, Any]) -> dict[str, Any]:
    tipo = spec.get("tipo")
    if tipo == "select" and spec.get("valori"):
        return {"type": "string", "enum": list(spec["valori"])}
    if tipo == "date":
        return {"type": "string", "pattern": DATA}
    if tipo == "number":
        return {"type": "number"}
    return dict(_TESTO)


def _oggetto(proprieta: dict[str, Any], obbligatori: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": proprieta, "required": obbligatori, "additionalProperties": False}


@lru_cache(maxsize=1)
def _voci() -> dict[str, dict[str, Any]]:
    """Lo schema di una chiamata per ogni etichetta."""
    voci: dict[str, dict[str, Any]] = {}
    for s in mappa()["strumenti"]:
        if s["nome"] == "calcolo":
            continue
        par = {p: _parametro(spec) for p, spec in s["parametri"].items()}
        obbl = [p for p, spec in s["parametri"].items() if spec.get("obbligatorio")]
        voci[s["nome"]] = _oggetto({"nome": {"type": "string", "const": s["nome"]}, "parametri": _oggetto(par, obbl)},
                                   ["nome", "parametri"])
    for ident, calc in sorted(mappa()["calcolatori"].items()):
        campi = _oggetto({c: _campo(spec) for c, spec in calc["campi"].items()}, [])
        par = _oggetto({"strumento": {"type": "string", "const": ident}, "campi": campi}, ["strumento"])
        voci[f"calcolo:{ident}"] = _oggetto({"nome": {"type": "string", "const": "calcolo"}, "parametri": par}, ["nome", "parametri"])
    return voci


def schema(ammessi: list[str] | None = None, *, massimo: int = 3, almeno: int = 0) -> dict[str, Any]:
    """Lo schema della risposta {"strumenti": [...]} con le sole etichette ammesse (tutte se ``ammessi`` è None)."""
    voci = _voci()
    scelte = [voci[e] for e in (ammessi if ammessi is not None else list(voci)) if e in voci]
    elementi: dict[str, Any] = {"anyOf": scelte} if scelte else {"type": "object", "additionalProperties": False}
    lista = {"type": "array", "items": elementi, "minItems": almeno if scelte else 0, "maxItems": massimo if scelte else 0}
    return _oggetto({"strumenti": lista}, ["strumenti"])


def conforme(valore: Any, sch: dict[str, Any]) -> bool:
    """Controllo minimo dello schema (per i test, senza dipendenze): tipi, enum, const, pattern, anyOf, oggetti, liste."""
    if "anyOf" in sch:
        return any(conforme(valore, s) for s in sch["anyOf"])
    tipo = sch.get("type")
    if tipo == "object":
        if not isinstance(valore, dict) or any(k not in valore for k in sch.get("required", [])):
            return False
        prop = sch.get("properties", {})
        if sch.get("additionalProperties") is False and any(k not in prop for k in valore):
            return False
        return all(conforme(v, prop[k]) for k, v in valore.items() if k in prop)
    if tipo == "array":
        return (isinstance(valore, list) and sch.get("minItems", 0) <= len(valore) <= sch.get("maxItems", 10**6)
                and all(conforme(v, sch["items"]) for v in valore))
    if tipo == "string":
        if not isinstance(valore, str) or len(valore) < sch.get("minLength", 0) or len(valore) > sch.get("maxLength", 10**6):
            return False
        if "const" in sch and valore != sch["const"] or "enum" in sch and valore not in sch["enum"]:
            return False
        return "pattern" not in sch or re.search(sch["pattern"], valore) is not None
    if tipo == "integer":
        return isinstance(valore, int) and not isinstance(valore, bool)
    if tipo == "number":
        return isinstance(valore, (int, float)) and not isinstance(valore, bool)
    if tipo == "boolean":
        return isinstance(valore, bool)
    return True


__all__ = ["ATTO_NUMERATO", "DATA", "conforme", "etichetta", "etichette", "schema"]
