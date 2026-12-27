"""«Che cosa prevede il titolo terzo del libro quarto del codice civile?»: libri, titoli e capi degli atti.

Richiesta dell'avvocato del 27/12/2026: Lex deve capire i numeri romani e come si citano i codici. La risposta viene
dall'albero ufficiale di Normattiva (``lex/conoscenza/dati/struttura_atti.json``: rubriche e articoli di 18 atti, con la
data «vigente al»), non dal modello. Risponde anche al contrario: «in quale libro si trova l'articolo 2043?».
"""
from __future__ import annotations

import re
from functools import lru_cache

from .norme import piano

# Nome detto dall'avvocato → atto dell'albero. Dal più lungo: «codice di procedura civile» contiene «civile».
_ATTI = (
    (r"codice\s+di\s+procedura\s+civile|c\s*p\s*c", "cpc", "del codice di procedura civile"),
    (r"codice\s+di\s+procedura\s+penale|c\s*p\s*p", "cpp", "del codice di procedura penale"),
    (r"codice\s+del\s+processo\s+amministrativo|c\s*p\s*a", "cpa", "del codice del processo amministrativo"),
    (r"codice\s+civile|c\s*c", "cc", "del codice civile"),
    (r"codice\s+penale|c\s*p", "cp", "del codice penale"),
    (r"codice\s+del\s+consumo", "dlgs206", "del codice del consumo"),
    (r"codice\s+della\s+strada", "dlgs285", "del codice della strada"),
    (r"codice\s+della\s+crisi(?:\s+(?:di\s+|d\s+)?impresa)?(?:\s+e\s+dell\s+insolvenza)?", "ccii", "del codice della crisi d'impresa"),
    (r"codice\s+(?:della\s+|in\s+materia\s+di\s+protezione\s+dei\s+dati|sulla\s+)?privacy", "privacy", "del codice della privacy"),
    (r"testo\s+unico\s+bancario|tub", "tub", "del testo unico bancario"),
    (r"testo\s+unico\s+della\s+finanza|tuf", "tuf", "del testo unico della finanza"),
    (r"testo\s+unico\s+(?:sull\s+|dell\s+)?immigrazione", "dlgs286", "del testo unico dell'immigrazione"),
    (r"testo\s+unico\s+del\s+pubblico\s+impiego", "dlgs165", "del testo unico del pubblico impiego"),
)
_LIVELLI = ("parte", "libro", "titolo", "capo", "sezione")
_FEMMINILI = {"parte", "sezione"}
_LATINI = "bis|ter|quater|quinquies|sexies"
_NUMERO = r"[ivxl]+|\d{1,2}[ao]?|[a-z]+(?:esim[oa]|prim[oa]|second[oa]|terz[oa]|quart[oa]|quint[oa]|sest[oa]|settim[oa]|ottav[oa]|non[oa]|decim[oa])|prim[oa]|second[oa]|terz[oa]|quart[oa]|quint[oa]|sest[oa]|settim[oa]|ottav[oa]|non[oa]|decim[oa]"
_DOPO = re.compile(rf"\b(parte|libro|titolo|capo|sezione)\s+(?:[oe]\s+|numero\s+)?({_NUMERO})(?:\s+({_LATINI}))?\b")
_PRIMA = re.compile(rf"\b({_NUMERO})\s+(parte|libro|titolo|capo|sezione)\b")
_CHIEDE = re.compile(r"\b(?:che\s+cosa|cosa|che|di\s+che|quali|qual|come|parlami|spiegami|dimmi|elencami|mi\s+(?:dici|spieghi|elenchi|parli)|contenuto|rubrica|dove|quale)\b")
_ARTICOLO = re.compile(rf"\b(?:articolo|art)\s+(\d+(?:\s+(?:{_LATINI}|septies|octies|novies|decies)(?:\s+\d+)?)?)\b")
_DOVE = re.compile(r"\b(?:in\s+(?:che|quale)\s+(?:parte|libro|titolo|capo|sezione)|dove\s+(?:si\s+trova|e\s+(?:collocato|messo)|sta))\b")
_MOSTRATE = 8


def _numero(testo: str) -> int | None:
    from lex.voce_giuridica.numeri import da_romano, ordinale_detto

    t = testo.lower().strip()
    if m := re.fullmatch(r"(\d+)[ao]?", t):
        return int(m[1])
    return da_romano(t.upper()) if re.fullmatch(r"[ivxl]+", t) else ordinale_detto(t)


def _identita(voce: dict) -> tuple[str, int | None, str]:
    """(livello, numero, «bis») di una partizione dell'albero: «TITOLO IV-BIS» → («titolo», 4, «bis»)."""
    pezzi = re.split(r"[\s-]+", voce["numero"].lower())[1:]
    return voce["livello"], _numero(pezzi[0]) if pezzi else None, next((p for p in pezzi[1:] if re.fullmatch(_LATINI, p)), "")


def _atto(testo: str) -> tuple[str, str, str] | None:
    for forme, chiave, nome in _ATTI:
        if m := re.search(rf"\b(?:{forme})\b", testo):
            return chiave, nome, f"{testo[:m.start()]} · {testo[m.end():]}"
    return None


def _richiesta(testo: str) -> dict[str, tuple[int, str]]:
    trovate = {m[1]: (n, m[3] or "") for m in _DOPO.finditer(testo) if (n := _numero(m[2]))}
    for m in _PRIMA.finditer(testo):
        if m[2] not in trovate and (n := _numero(m[1])):
            trovate[m[2]] = (n, "")
    return trovate


@lru_cache(maxsize=32)
def _partizioni(atto: str) -> tuple[dict, ...]:
    from lex.conoscenza.struttura import carica

    dati = carica()["atti"].get(atto) or {}
    return tuple({**p, "chiavi": tuple(_identita(v) for v in p["percorso"])} for p in dati.get("partizioni", ()))


def _nome(voce: dict) -> str:
    """«Titolo III «Dei singoli contratti»»: numero come nella legge, rubrica leggibile."""
    from lex.conoscenza.struttura import accenti, rubrica_leggibile

    numero = " ".join(p.upper() if re.fullmatch(r"[ivxl]+(?:-[a-z]+)?", p.lower()) else p.lower() for p in voce["numero"].split())
    numero = re.sub(r"-(BIS|TER|QUATER|QUINQUIES)$", lambda m: m[0].lower(), numero)
    rubrica = accenti(rubrica_leggibile(voce["rubrica"])).replace("dello stato", "dello Stato")
    return f"{numero}, «{rubrica}»" if rubrica else numero


def _scritto(articolo: str) -> str:
    """«473bis.12» → «473-bis.12»."""
    return re.sub(r"^(\d+)([a-z]+)", r"\1-\2", articolo)


def _nel(voce: dict) -> str:
    return ("nella " if voce["livello"] in _FEMMINILI else "nel ") + _nome(voce)


def _articoli(voci: list[dict]) -> str:
    tutti = [a for p in voci for a in p["articoli"]]
    if not tutti:
        return "senza articoli"
    primo, ultimo = _scritto(tutti[0]), _scritto(tutti[-1])
    return f"articolo {primo}" if len(tutti) == 1 else f"articoli da {primo} a {ultimo}"


def _risposta(testo: str, atto: str, vigente_al: str, url: str):
    from . import RispostaHarness

    return RispostaHarness(testo, "norma", "partizione_codice", 0.95, fonti=[{"title": f"Normattiva — struttura dell'atto, testo vigente al {vigente_al}", "url": url}],
                           registro={"rule": "partizione_codice", "atto": atto})


def rispondi(domanda: str):
    """Contenuto di un libro, titolo o capo di un codice; None se la domanda chiede altro."""
    from lex.conoscenza.struttura import carica

    testo = " ".join(re.sub(r"[^a-z0-9 ]", " ", piano(domanda)).split())
    if len(testo) > 180 or not _CHIEDE.search(testo) or not (trovato := _atto(testo)):
        return None
    atto, nome_atto, resto = trovato
    dati, partizioni = carica()["atti"].get(atto) or {}, _partizioni(atto)
    if not partizioni:
        return None
    vigente, url = dati["vigente_al"], dati["url"]
    if articolo := _ARTICOLO.search(resto):
        return _posizione(articolo[1], resto, nome_atto, partizioni, lambda t: _risposta(t, atto, vigente, url))
    chiesti = _richiesta(resto)
    if not chiesti:
        return None
    fondo = max(chiesti, key=_LIVELLI.index)
    gruppi: dict[tuple, list[dict]] = {}
    for p in partizioni:
        per_livello = {liv: (n, lat) for liv, n, lat in p["chiavi"]}
        if all(per_livello.get(liv) == voluto for liv, voluto in chiesti.items()):
            fin_qui = next(i for i, k in enumerate(p["chiavi"]) if k[0] == fondo) + 1
            gruppi.setdefault(p["chiavi"][:fin_qui], []).append(p)
    if not gruppi:
        return None
    if len(gruppi) > 1:
        righe = [f"{_percorso(voci[0]['percorso'][:len(chiave)])}, {_articoli(voci)}" for chiave, voci in gruppi.items()]
        return _risposta(f"Nella struttura {nome_atto} ce n'è più d'uno. Mi dica quale le interessa: " + _elenco(righe) + ".", atto, vigente, url)
    (chiave, voci), = gruppi.items()
    return _risposta(_contenuto(chiave, voci, nome_atto), atto, vigente, url)


def _percorso(voci: list[dict]) -> str:
    return ", ".join(_nome(v) for v in voci)


def _elenco(righe: list[str]) -> str:
    quante = len(righe) if len(righe) <= _MOSTRATE + 2 else _MOSTRATE
    altri = f"; e altri {len(righe) - quante}" if len(righe) > quante else ""
    return "; ".join(righe[:quante]) + altri


def _contenuto(chiave: tuple, voci: list[dict], nome_atto: str) -> str:
    qui = voci[0]["percorso"][:len(chiave)]
    sopra = ", " + ", ".join(_nel(v) for v in reversed(qui[:-1])) + "," if len(qui) > 1 else ""
    quali = _articoli(voci)
    testo = f"{'La' if qui[-1]['livello'] in _FEMMINILI else 'Il'} {_nome(qui[-1])}{',' if qui[-1]['rubrica'] else ''} {nome_atto}{sopra} comprende {'gli ' if quali.startswith('articoli') else 'il solo '}{quali}."
    sotto: dict[tuple, list[dict]] = {}
    for p in voci:
        if len(p["chiavi"]) > len(chiave):
            sotto.setdefault(p["chiavi"][:len(chiave) + 1], []).append(p)
    if len(sotto) > 1:
        righe = [f"{_nome(v[0]['percorso'][len(chiave)])}, {_articoli(v)}" for v in sotto.values()]
        testo += " Si divide così: " + _elenco(righe) + "."
    return testo + " Se mi dice un articolo, glielo leggo."


def _posizione(numero: str, resto: str, nome_atto: str, partizioni: tuple[dict, ...], risposta):
    """«In quale libro si trova l'articolo 2043 del codice civile?»."""
    if not _DOVE.search(resto):
        return None
    cercato = re.sub(r"^(\d+[a-z]*)\s+(\d+)$", r"\1.\2", re.sub(r"^(\d+)\s+([a-z]+)", r"\1\2", numero))
    trovata = next((p for p in partizioni if cercato in p["articoli"]), None)
    if not trovata:
        return None
    return risposta(f"L'articolo {_scritto(cercato)} {nome_atto} si trova " + ", ".join(_nel(v) for v in trovata["percorso"])
                    + f" ({_articoli([trovata])}).")
