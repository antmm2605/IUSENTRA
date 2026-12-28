"""Norme fiscali che dal 1° gennaio 2027 passano nei testi unici: riscossione, registro e successioni, sanzioni, redditi.

Le corrispondenze vengono dall'indice ufficiale delle abrogazioni differite (``lex/normativa/abrogazioni_differite.py``,
dagli Akoma Ntoso di Normattiva): un test controlla che le due tavole dicano la stessa cosa. Del processo tributario si
occupa ``vigenza_tributaria``.

- prima del 1° gennaio 2027 la risposta cita la norma in vigore e avverte quale articolo la sostituirà;
- da quel giorno cita l'articolo nuovo, solo se vi si leggono le stesse parole (o quelle corrispondenti verificate in
  ``PAROLE_NUOVE``); altrimenti resta un dubbio esplicito.

Le corrispondenze degli articoli citati dagli argomenti (``dati/argomenti``) stanno in ``dati/passaggi_testi_unici.tsv``.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from .modello import Analisi, Punto, Rif
from .norme import NORME, contiene

DECORRENZA = date(2027, 1, 1)
# Articolo di oggi -> articoli del testo unico che lo riprendono (il primo in cui si leggono le parole citate).
CORRISPONDENZE: dict[str, tuple[str, ...]] = {
    "dpr602:19": ("dlgs33:105",), "dpr602:50": ("dlgs33:146",), "dpr602:72ter": ("dlgs33:171",),
    "dpr602:76": ("dlgs33:177",), "dpr602:77": ("dlgs33:178",), "dpr602:86": ("dlgs33:187",),
    "dlgs46:24": ("dlgs33:131",), "dlgs346:28": ("dlgs123:113",), "dlgs346:31": ("dlgs123:116",),
    "dpr131:17": ("dlgs123:21",), "dlgs28:17": ("dlgs123:191",), "dlgs472:13": ("dlgs173:14",),
    "dlgs472:20": ("dlgs173:22",), "dlgs74:2": ("dlgs173:74",), "dlgs74:5": ("dlgs173:77",),
    "dlgs74:10ter": ("dlgs173:83",), "dlgs74:13": ("dlgs173:89",),
    "dlgs23_11:3": ("dlgs117_2026:203", "dlgs117_2026:206"), "dpr917:67": ("dlgs117_2026:76",),
    "dpr917:15": ("dlgs117_2026:14",), "l160_2019:1": ("dlgs117_2026:14",), "dlgs346:7": ("dlgs123:93",), "dlgs346:48": ("dlgs123:130",), "dlgs471:1": ("dlgs173:27",),
    "dlgs471:6": ("dlgs173:31",), "dlgs471:12": ("dlgs173:37",),
    "dpr131:2": ("dlgs123:2",), "dpr131:10": ("dlgs123:10",), "dpr131:13": ("dlgs123:17",),
    "dpr633:26": ("dlgs10_2026:92",), "dpr633:35": ("dlgs10_2026:68",),
}
# Articoli abrogati solo in parte: le parole che non sono nel testo unico restano nell'articolo di oggi.
PARZIALI = frozenset({"dlgs28:17", "dlgs23_11:3", "l160_2019:1"})
# Testo unico -> articolo che ne fissa la decorrenza.
_DECORRENZE = {"dlgs33": "243", "dlgs123": "205", "dlgs173": "102", "dlgs175": "131", "dlgs117_2026": "377", "dlgs10_2026": "171"}
# Stessa regola scritta con altre parole nel testo unico: (articolo di oggi, parole) -> parole nuove.
PAROLE_NUOVE: dict[tuple[str, str], str] = {
    ("l160_2019:1", "la detrazione dall'imposta lorda nella misura del 19 per cento degli oneri indicati nell'articolo 15"):
        "Dall'imposta lorda si detrae un importo pari al 19 per cento dei seguenti oneri sostenuti dal contribuente",
    ("dlgs471:6", "al settanta per cento dell'imposta corrispondente all'importo non memorizzato o trasmesso"):
        "al 70 per cento dell'imposta corrispondente all'importo non memorizzato o trasmesso",
    ("dlgs23_11:3", "per un periodo corrispondente alla durata dell'opzione, la facolta' di chiedere l'aggiornamento del canone"):
        "per un periodo corrispondente alla durata dell'opzione, la facoltà di chiedere l'aggiornamento del canone",
    ("dlgs28:17", "entro il limite di valore di centomila euro"): "entro il limite di valore di 100.000 euro",
    ("dlgs74:10ter", "per un ammontare superiore a euro duecentocinquantamila"): "per un ammontare superiore a euro 250.000",
    ("dlgs74:5", "è superiore, con riferimento a taluna delle singole imposte ad euro cinquantamila"):
        "è superiore, con riferimento a taluna delle singole imposte, ad euro 50.000",
    ("dpr602:50", "procede ad espropriazione forzata quando è inutilmente decorso il termine di sessanta giorni"):
        "procede a espropriazione forzata quando è inutilmente decorso il termine di sessanta giorni",
    ("dpr602:72ter", "in misura pari ad un decimo per importi fino a 2.500 euro"):
        "in misura pari a un decimo per importi fino a 2.500 euro",
    ("dpr602:72ter", "in misura pari ad un decimo per importi fino a 2.500 euro e in misura pari ad un settimo per importi "
                     "superiori a 2.500 euro e non superiori a 5.000 euro"):
        "in misura pari a un decimo per importi fino a 2.500 euro e in misura pari a un settimo per importi superiori a "
        "2.500 euro e non superiori a 5.000 euro",
    ("dpr602:76", "è adibito ad uso abitativo e lo stesso vi risiede anagraficamente"):
        "è adibito a uso abitativo e lo stesso vi risiede anagraficamente",
    ("dpr602:76", "se l'importo complessivo del credito per cui procede supera centoventimila euro"):
        "se l'importo complessivo del credito per cui procede supera 120.000 euro",
    ("dpr602:77", "non sia inferiore complessivamente a ventimila euro"): "non sia inferiore complessivamente a 20.000 euro",
}

PASSAGGI = Path(__file__).with_name("dati") / "passaggi_testi_unici.tsv"


def _dal_file() -> tuple[dict[str, tuple[str, ...]], frozenset[str], dict[tuple[str, str], str]]:
    """Corrispondenze, articoli abrogati solo in parte e parole nuove, dal file degli argomenti."""
    articoli, parziali, parole = {}, set(), {}
    righe = PASSAGGI.read_text(encoding="utf-8").splitlines() if PASSAGGI.is_file() else []
    for campi in (riga.split("\t") for riga in righe if riga.strip() and not riga.startswith("#")):
        if campi[0] == "=":
            parole[campi[1], campi[2]] = campi[3]
            continue
        articoli[campi[0]] = tuple(campi[1].split(","))
        if campi[2:] == ["parziale"]:
            parziali.add(campi[0])
    return articoli, frozenset(parziali), parole


_ARTICOLI, _IN_PARTE, _PAROLE = _dal_file()
CORRISPONDENZE.update(_ARTICOLI)
PARZIALI |= _IN_PARTE
PAROLE_NUOVE.update(_PAROLE)


def _punti(a: Analisi) -> list[Punto]:
    return a.punti() + [x for x in a.avvertenze if isinstance(x, Punto)]


def _nuovo(r: Rif) -> Rif | None:
    """Il riferimento nel testo unico, se dice la stessa cosa."""
    ancora = PAROLE_NUOVE.get((r.chiave, r.ancora), r.ancora)
    return next((Rif(chiave, ancora) for chiave in CORRISPONDENZE[r.chiave]
                 if chiave in NORME and contiene(chiave, ancora)), None)


def _riscrivi(testo: str, passate: dict[str, str]) -> str:
    """Sostituisce la citazione per intero: «art. 7 …» non deve toccare «art. 77 …»."""
    for vecchia, nuova in passate.items():
        testo = re.sub(rf"{re.escape(NORME[vecchia].citazione)}(?!\d)", lambda _: NORME[nuova].citazione, testo)
    return testo


def _decorrenze(nuove: set[str]) -> list[Rif]:
    atti = sorted({chiave.split(":")[0] for chiave in nuove})
    return [Rif(f"{atto}:{_DECORRENZE[atto]}", "1° gennaio 2027") for atto in atti]


def applica(a: Analisi, oggi: date) -> None:
    citate = {r.chiave for p in _punti(a) for r in p.rif if r.chiave in CORRISPONDENZE}
    if not citate:
        return
    if oggi < DECORRENZA:
        coppie = {(r.chiave, nuovo.chiave) for p in _punti(a) for r in p.rif
                  if r.chiave in CORRISPONDENZE and (nuovo := _nuovo(r))}
        passaggi = sorted((NORME[vecchia].citazione, NORME[nuova].citazione) for vecchia, nuova in coppie)
        if passaggi:
            a.avvertenze.append(Punto(
                "Dal 1° gennaio 2027 queste regole passano nei testi unici fiscali: "
                + "; ".join(f"{vecchio} diventa {nuovo}" for vecchio, nuovo in passaggi)
                + ". Gli atti scritti da quella data citano il nuovo articolo.", _decorrenze({nuova for _, nuova in coppie})))
        return
    passate: dict[str, str] = {}
    rimaste: set[str] = set()
    for p in _punti(a):
        nuovi = []
        for r in p.rif:
            nuovo = _nuovo(r) if r.chiave in CORRISPONDENZE else None
            if nuovo:
                passate.setdefault(r.chiave, nuovo.chiave)
            elif r.chiave in PARZIALI:
                rimaste.add(r.chiave)
            elif r.chiave in CORRISPONDENZE:
                a.dubbi.append(f"{NORME[r.chiave].citazione} è abrogato dal 1° gennaio 2027 e la frase corrispondente di "
                               f"{NORME[CORRISPONDENZE[r.chiave][0]].citazione} non è verificata: controllare l'articolo vigente.")
            nuovi.append(nuovo or r)
        p.rif = nuovi
    # Se una parte dell'articolo resta in vigore, il testo della risposta continua a nominarlo.
    passate = {vecchia: nuova for vecchia, nuova in passate.items() if vecchia not in rimaste}
    for p in _punti(a):
        p.testo = _riscrivi(p.testo, passate)
    a.rimedio, a.bozza = _riscrivi(a.rimedio, passate), _riscrivi(a.bozza, passate)
    a.cosa_fare = [_riscrivi(x, passate) for x in a.cosa_fare]
