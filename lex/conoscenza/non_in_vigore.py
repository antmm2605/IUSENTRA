"""Modifiche stampate nel testo di Normattiva ma NON ancora in vigore.

Art. 27 d.lgs. 13 luglio 2017, n. 116 (ampliamento della competenza del giudice di pace): l'art. 32, comma 3, dello
stesso decreto, nel testo vigente (da ultimo d.l. 12 giugno 2026, n. 100), dice «Le disposizioni dell'articolo 27
entrano in vigore il 31 ottobre 2027». Normattiva stampa già le parole nuove fra doppie parentesi («((giudice di
pace))») con le note che rinviano l'entrata in vigore. Fino al 30 ottobre 2027 vale il testo anteriore: una scheda che
copia la frase stampata indica il giudice sbagliato (terza revisione giuridica, causa F: art. 485 c.c.).

La tabella qui sotto è presa dal testo vigente dell'art. 27 letto nella biblioteca di consultazione: per ogni articolo
toccato, le parole di oggi e quelle che le sostituiranno. Dal 31 ottobre 2027 il modulo non fa più nulla.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

IN_VIGORE_DAL = date(2027, 10, 31)
FONTE = "artt. 27 e 32, comma 3, d.lgs. 116/2017 (testo vigente: «Le disposizioni dell'articolo 27 entrano in vigore il 31 ottobre 2027»)"
ETICHETTA = "Modifica non ancora in vigore"

_T, _G = "tribunale", "giudice di pace"
# chiave del registro → ((parole oggi in vigore, parole dal 31/10/2027), …). «*» = articolo o comma nuovo per intero.
MODIFICHE: dict[str, tuple[tuple[str, str], ...]] = {
    "cc:485": ((_T, _G),), "cc:620": (("tribunale del circondario", "giudice di pace del luogo"), (_T, _G)),
    "cc:621": (("tribunale del circondario", "giudice di pace del luogo"),), "cc:736": ((_T, _G),),
    "cc:1211": ((_T, _G),), "cc:1514": ((_T, _G),), "cc:1515": (("dal tribunale", "dal giudice di pace"),),
    "cc:1841": ((_T, _G),),
    "cpc:113": (("millecento", "duemilacinquecento"),),
    "cpc:15bis": (("*", "*"),),
    "cpc:513": (("il presidente del tribunale o un giudice da lui delegato", "il giudice di pace"),),
    "cpc:518": ((_T, _G),),
    "cpc:519": (("presidente del tribunale o da un giudice da lui delegato", _G),),
    "cpc:520": ((_T, _G),), "cpc:521bis": ((_T, _G),),
    "cpc:763": (("dal giudice", "dal giudice di pace"),), "cpc:764": (("al giudice", "al giudice di pace"),),
    # Art. 765, secondo comma: «tribunale» → «giudice di pace» e secondo periodo soppresso (ancora in vigore fino al rinvio).
    "cpc:765": ((_T, _G), ("il secondo periodo del secondo comma, ancora in vigore", "periodo soppresso")),
    "cpc:769": ((_T, _G),),
    "dispattcc:57bis": (("tribunale in composizione monocratica", _G),),
    "dispattcc:60bis": (("*", "*"),), "dispattcc:60ter": (("*", "*"),),
    # Artt. 64 e 79 disp. att. c.c.: anche il secondo comma è sostituito (reclamo e forma del provvedimento).
    "dispattcc:64": (("il tribunale", "il giudice di pace"),
                     ("il secondo comma nel testo anteriore", "contro il provvedimento del giudice di pace può essere proposto "
                                                               "reclamo in tribunale entro dieci giorni")),
    "dispattcc:79": (("dal presidente del tribunale", "dal giudice di pace"),
                     ("il secondo comma nel testo anteriore", "il giudice di pace provvede con decreto, sentito il creditore")),
    "dispattcc:77": (("pretore", _G),),
    "l108:17": (("presidente del tribunale", _G),),
    "dlgs150:13": (("la corte di appello", "il tribunale"),), "dlgs150_11:13": (("la corte di appello", "il tribunale"),),
}
# Art. 7 c.p.c. (soglie di valore del giudice di pace e nuove materie) e art. 543 c.p.c. («tribunale» → «giudice») sono
# toccati dallo stesso art. 27, ma il testo stampato riporta ancora le parole di oggi: nessuna voce da correggere.


def _piano(t: str) -> str:
    return " ".join(re.sub(r"[()\[\]«»\"“”]", " ", (t or "").lower()).split())


def attive(oggi: date | None = None) -> bool:
    return (oggi or date.today()) < IN_VIGORE_DAL


def modifiche(chiave: str, oggi: date | None = None) -> tuple[tuple[str, str], ...]:
    return MODIFICHE.get(chiave, ()) if attive(oggi) else ()


def dice_il_testo_futuro(chiave: str, testo: str, oggi: date | None = None) -> bool:
    """La voce riporta, per questo articolo, le parole che entreranno in vigore il 31 ottobre 2027?"""
    t = _piano(testo)
    return any(nuove == "*" or _piano(nuove) in t for _oggi, nuove in modifiche(chiave, oggi))


def voce(chiave: str, fonte: dict[str, Any], oggi: date | None = None) -> dict[str, Any] | None:
    """La regola di oggi, scritta: quali parole valgono fino al 30 ottobre 2027."""
    m = modifiche(chiave, oggi)
    if not m:
        return None
    cit = fonte["citazione"]
    if m[0][0] == "*":
        testo = (f"{cit}: l'articolo è stato introdotto dall'art. 27 d.lgs. 116/2017 ed entra in vigore il 31 ottobre 2027; "
                 f"fino al 30 ottobre 2027 non si applica.")
    else:
        coppie = "; ".join(f"oggi «{a}», dal 31 ottobre 2027 «{b}»" for a, b in m)
        testo = (f"{cit}: le parole stampate nel testo fra doppie parentesi sono una modifica dell'art. 27 d.lgs. 116/2017 "
                 f"che entra in vigore il 31 ottobre 2027. Fino al 30 ottobre 2027 vale il testo anteriore: {coppie}.")
    return {"testo": testo, "etichetta": ETICHETTA, "fonti": [fonte],
            "verifica": f"{FONTE}, letti nella biblioteca di consultazione",
            "provenienza": "entrata in vigore rinviata dalla legge"}
