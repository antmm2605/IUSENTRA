"""Strumenti comuni delle regole: date ed importi cercati nei fatti, per parola chiave, senza supporre nulla."""
from __future__ import annotations

import re
from datetime import date

from ..fatti import Evento, Fatti
from ..norme import piano

_DATA = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
_IMPORTO = re.compile(r"(?:euro\s*|€\s*)(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:,\d{1,2})?)|(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:,\d{1,2})?)\s*(?:euro|€)", re.I)


def date_in(testo: str) -> list[date]:
    out = []
    for m in _DATA.finditer(testo):
        try:
            out.append(date(int(m.group(3)), int(m.group(2)), int(m.group(1))))
        except ValueError:
            continue
    return out


def importi_in(testo: str) -> list[float]:
    out = []
    for m in _IMPORTO.finditer(testo):
        grezzo = (m.group(1) or m.group(2) or "").replace(".", "").replace(",", ".")
        try:
            out.append(float(grezzo))
        except ValueError:
            continue
    return out


def frasi(f: Fatti) -> list[str]:
    """Le frasi dei fatti. Nel racconto strutturato l'intestazione (data di oggi, parti, richiesta) non è un fatto:
    si legge dopo «Fatti del fascicolo»; ogni riga datata («12/01/2026 - …») è una frase a sé."""
    testo = f.testo
    righe = getattr(f, "righe", None) or []
    i_fatti = next((i for i, r in enumerate(righe) if re.match(r"(?i)(?:fatti del fascicolo|fatti|i fatti)\s*:?\s*$", r)), None)
    if i_fatti is not None:
        # Testo libero con «Fatti:» e l'elenco puntato: ogni voce è una frase, l'intestazione non è un fatto.
        testo = " ".join(r.lstrip("-•* ").rstrip(".;") + "." for r in righe[i_fatti + 1:])
    m = re.search(r"fatti del fascicolo\s*:?\s*", testo, re.I)
    if m:
        testo = testo[m.end():]
    testo = re.sub(r"\s+(?=\d{1,2}/\d{1,2}/\d{4}\s+-\s)", ". ", testo)
    # non si spezza dopo le abbreviazioni («n. 711/2026», «art. 1385», «c. 2»)
    return [x.strip() for x in re.split(r"(?<=[.;])(?<!\bn\.)(?<!\bnn\.)(?<!\bart\.)(?<!\bartt\.)(?<!\bc\.)(?<!\blett\.)(?<!\bsig\.)(?<!\bsigg\.)(?<!\bdott\.)(?<!\bavv\.)(?<!\bgeom\.)"
                                         r"\s+(?=[A-ZÀ-Ý0-9])", testo) if x.strip()]


def frase(f: Fatti, espr: str) -> str:
    """La prima frase dei fatti che contiene l'espressione (testo senza accenti, minuscolo)."""
    return next((x for x in frasi(f) if re.search(espr, piano(x))), "")


def evento(f: Fatti, espr: str) -> Evento | None:
    return next((e for e in f.eventi if re.search(espr, piano(e.testo))), None)


def _piu_vicino(testo: str, espr: str, trovati: list[tuple[int, int, object]]):
    """Fra più date o importi della frase, quello scritto più vicino all'espressione (senza un punto e virgola in mezzo);
    a pari distanza fra due valori diversi nessuno: il legame non è certo."""
    m = re.search(espr, piano(testo))
    if not m or not trovati:
        return None
    def distanza(inizio: int, fine: int) -> int:
        return inizio - m.end() if inizio >= m.end() else (m.start() - fine if fine <= m.start() else 0)
    ordinati = sorted((distanza(i, j), k) for k, (i, j, _v) in enumerate(trovati))
    if len(ordinati) > 1 and ordinati[0][0] == ordinati[1][0] and trovati[ordinati[0][1]][2] != trovati[ordinati[1][1]][2]:
        return None
    return trovati[ordinati[0][1]][2]


def data_di(f: Fatti, espr: str, *, ultima: bool = False) -> date | None:
    """Data della frase che contiene l'espressione; ``ultima`` per la data più a destra («datata 01/09, ricevuta il 02/09»).
    Se la frase ha più date diverse vale quella scritta più vicino all'espressione, non la prima del racconto."""
    x = frase(f, espr)
    d = date_in(x)
    if not d:
        return None
    if ultima or len(set(d)) == 1:
        return d[-1] if ultima else d[0]
    trovate = [(m.start(), m.end(), date_in(m.group(0))[0]) for m in re.finditer(r"\d{1,2}/\d{1,2}/\d{4}", piano(x))
               if date_in(m.group(0))]
    return _piu_vicino(x, espr, trovate)


def data_dopo(f: Fatti, espr: str) -> date | None:
    """Data scritta subito dopo l'espressione («notificato il 04/12/2026»), nei soli fatti."""
    m = re.search(espr + r"[^0-9]{0,25}(\d{1,2}/\d{1,2}/\d{4})", piano(" ".join(frasi(f))))
    d = date_in(m.group(1)) if m else []
    return d[0] if d else None


def data_evento(f: Fatti, espr: str) -> date | None:
    """Data esplicitamente associata all'evento, se l'associazione è univoca."""
    date_rilevate = set()
    for frase in frasi(f):
        testo = piano(frase)
        for evento in re.finditer(espr, testo):
            prima = testo[:evento.start()]
            if re.search(r"\bnon (?:ancora |e |mai |stata |stato |sono )*$", prima):
                continue
            dopo = testo[evento.end():]
            if re.search(r"\bnon\b", evento.group()) or re.match(r"\s+non\b", dopo):
                continue
            diretta = re.match(r"[^0-9.;!?]{0,30}(\d{1,2}/\d{1,2}/\d{4})", dopo)
            cronologia = (re.match(r"(\d{1,2}/\d{1,2}/\d{4})\s*[-–:]", prima)
                          if len(date_in(prima)) == 1 else None)
            legame = diretta or cronologia
            if legame:
                date_rilevate.update(date_in(legame.group(1)))
    return next(iter(date_rilevate)) if len(date_rilevate) == 1 else None


def importo_di(f: Fatti, espr: str) -> float | None:
    """Importo della frase che contiene l'espressione; fra più importi diversi quello scritto più vicino a essa."""
    x = frase(f, espr)
    v = importi_in(x)
    if not v or len(set(v)) == 1:
        return v[0] if v else None
    t = piano(x)
    trovati = [(m.start(), m.end(), y) for m in _IMPORTO.finditer(t) for y in importi_in(m.group(0))]
    return _piu_vicino(x, espr, trovati)


def mesi_fra(dal: date, al: date) -> int:
    return (al.year - dal.year) * 12 + al.month - dal.month - (1 if al.day < dal.day else 0)


def forma(c) -> str:
    return "atto" if c.tipo == "redazione" else "parere (consulenza)"
