"""Le categorie di strumenti più vicine a una domanda che Lex non ha saputo attribuire a nessuno strumento.

Quando né le regole né il modello (validato) scelgono uno strumento, Lex non tira a indovinare: dice che non ha
riconosciuto lo strumento e propone 2-3 categorie fra cui l'avvocato sceglie. La vicinanza è deterministica: segnali
delle schede che compaiono nella domanda e parole in comune con titolo, contenuto ed esempio degli strumenti.
"""
from __future__ import annotations

import re
from functools import lru_cache

from .estrazione import normalizza
from .mappa import mappa

ETICHETTE = {
    "calcoli": "Calcoli (termini, interessi, compensi, imposte…)",
    "fonti_pubbliche": "Norme, giurisprudenza e prassi",
    "fascicolo": "Dati del fascicolo",
    "studio": "Dati dello studio (scadenze, agenda, PEC, clienti, economia)",
    "redazione": "Modelli d'atto e procedure guidate",
    "telematico": "Deposito telematico",
    "software": "Pagine del software",
}

_VUOTE = {"il", "lo", "la", "i", "gli", "le", "un", "una", "uno", "di", "del", "della", "dello", "dei", "delle", "degli", "a",
          "al", "alla", "da", "dal", "in", "nel", "nella", "su", "sul", "sulla", "per", "con", "e", "o", "che", "chi", "non", "mi",
          "si", "ci", "come", "cosa", "quale", "quali", "quando", "dove", "mio", "mia", "questo", "questa", "sono", "ho", "ha",
          "e'", "piu", "anche", "tutti", "tutte", "solo", "dimmi", "fammi", "vorrei", "puoi"}


def _parole(testo: str) -> set[str]:
    return {p[:6] for p in re.findall(r"[a-z0-9']+", normalizza(testo)) if p not in _VUOTE and len(p) > 2}


@lru_cache(maxsize=1)
def _profili() -> list[tuple[str, set[str]]]:
    """Un profilo di parole per strumento e per calcolatore (la categoria vale quanto il suo profilo più vicino)."""
    profili = [(s["gruppo"], _parole(f"{s['titolo']} {s['contenuto']} {s.get('esempio') or ''}"))
               for s in mappa()["strumenti"]]
    profili += [("calcoli", _parole(f"{c['titolo']} {c.get('categoria', '')}")) for c in mappa()["calcolatori"].values()]
    return profili


def piu_vicine(domanda: str, quante: int = 3) -> list[dict[str, str]]:
    """Da 2 a ``quante`` categorie, dalla più vicina; con una domanda vuota di segnali, quelle più usate."""
    t = normalizza(domanda)
    parole = _parole(domanda)
    punti: dict[str, float] = {g: 0.0 for g in ETICHETTE}
    for s in mappa()["strumenti"]:
        punti[s["gruppo"]] = punti.get(s["gruppo"], 0.0) + 2.0 * sum(1 for x in s["segnali"] if re.search(x, t))
    vicinanza: dict[str, int] = {}
    for gruppo, profilo in _profili():
        vicinanza[gruppo] = max(vicinanza.get(gruppo, 0), len(parole & profilo))
    for gruppo, n in vicinanza.items():
        punti[gruppo] = punti.get(gruppo, 0.0) + n
    ordine = list(ETICHETTE)  # a parità, l'ordine delle etichette (le categorie chieste più spesso)
    scelte = sorted(punti, key=lambda g: (-punti[g], ordine.index(g) if g in ordine else 99))
    scelte = [g for g in scelte if punti[g] > 0][:quante]
    for g in ordine:
        if len(scelte) >= 2:
            break
        if g not in scelte:
            scelte.append(g)
    return [{"categoria": g, "etichetta": ETICHETTE.get(g, g)} for g in scelte]


__all__ = ["ETICHETTE", "piu_vicine"]
