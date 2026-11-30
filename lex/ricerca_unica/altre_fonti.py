"""Prassi, Gazzetta Ufficiale, schede di istituto e modelli d'atto nella ricerca unica.

Gli archivi si leggono con le stesse funzioni che usa Lex (``lex.retrieval.archivi_pubblici``): una sola lettura per la
pagina e per Lex. Ogni voce diventa un ``Risultato`` con la sua fonte e il suo link ufficiale.
"""
from __future__ import annotations

import logging
import re
from urllib.parse import urlencode
import threading
from typing import Any

from lex.ricerca_unica.domanda import Domanda
from lex.ricerca_unica.nomi_atti import normalizza
from lex.ricerca_unica.risultato import Fonte, Risultato, chiave_atto, data_italiana

_log = logging.getLogger(__name__)
_MESI = {m: i for i, m in enumerate(("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto",
                                      "settembre", "ottobre", "novembre", "dicembre"), start=1)}


def testo_di_ricerca(d: Domanda) -> str:
    """Le parole utili della domanda; se non ce ne sono, gli estremi o il nome dell'atto."""
    if d.parole:
        return " ".join(d.parole)
    if d.articolo and d.atto and d.atto.numero:
        return f"{d.articolo.split('-')[0]} {d.atto.numero}/{d.atto.data[:4]}"
    if d.atto and d.atto.numero:
        return f"{d.atto.numero}/{d.atto.data[:4]}"
    if d.estremi:
        return f"{d.estremi[1]}/{d.estremi[2]}"
    return ""


def _citazione_estremi(testo: str) -> re.Pattern[str] | None:
    """«81/2008» → citazione della legge: «81/2008», «81/08», «n. 81 del 2008», «n. 81 del 9 aprile 2008»."""
    m = re.fullmatch(r"(?:\d+[a-z-]*\s+)?(\d+)/(\d{4})", testo.strip())
    if not m:
        return None
    numero, anno = m.group(1), m.group(2)
    return re.compile(rf"(?<!\d){numero}\s*/\s*(?:{anno}|{anno[2:]})(?!\d)|\bn\.?\s*{numero}\s*(?:,\s*)?del\s+"
                      rf"(?:\d{{1,2}}°?\s+[a-z]+\s+)?{anno}\b", re.IGNORECASE)


def cerca_prassi(d: Domanda, *, limite: int = 12) -> list[Risultato]:
    from lex.retrieval.archivi_pubblici import cerca_prassi as leggi

    testo = testo_di_ricerca(d)
    if not testo:
        return []
    ente = {"INPS": "inps", "Agenzia delle Entrate": "agenzia_entrate"}.get(d.ente, "")
    righe = leggi(testo, ente=ente, limite=limite * 2)
    citazione = _citazione_estremi(testo) if not d.parole else None
    uscita = []
    for r in righe:
        anno = str(r.get("data") or "")[:4]
        if d.anno and anno != d.anno:
            continue
        if citazione is not None and not citazione.search(" ".join(str(r.get(k) or "") for k in ("oggetto", "brano"))):
            # Cercando una legge per estremi vale solo la prassi che la cita («81/2008», «n. 81 del 2008»), non
            # quella che ha «81» e «2008» in punti diversi («articolo 81 del TUIR … anno 2008»).
            continue
        estremi = f"{r.get('ente', '')}, {str(r.get('tipo', '')).lower()} n. {r.get('numero', '')} del {data_italiana(r.get('data'))}"
        uscita.append(Risultato(
            tipo="prassi", chiave=f"prassi:{normalizza(r.get('id'))}", titolo=str(r.get("oggetto") or estremi),
            estremi=estremi.strip(" ,"), data=data_italiana(r.get("data")), anno=anno,
            brano=" ".join(str(r.get("brano") or "").split())[:500], link_ufficiale=str(r.get("url") or ""),
            link=str(r.get("url_testo") or r.get("url") or ""),
            fonti=[Fonte(f"Prassi — {r.get('ente', '')}", str(r.get("url") or ""))],
            dettagli={"ente": r.get("ente", ""), "id_archivio": r.get("id", "")}))
    return uscita[:limite]


def _data_da_intestazione(intestazione: str) -> tuple[str, str]:
    """«DECRETO LEGISLATIVO 1 marzo 2023, n. 32» → («2023-03-01», «32»)."""
    m = re.search(r"(\d{1,2})\s+([a-zà]+)\s+(\d{4})\s*,\s*n\.\s*(\d+)", str(intestazione or "").lower())
    if not m or m.group(2) not in _MESI:
        return "", ""
    return f"{m.group(3)}-{_MESI[m.group(2)]:02d}-{int(m.group(1)):02d}", m.group(4)


def cerca_gazzetta(d: Domanda, *, limite: int = 10) -> list[Risultato]:
    from lex.retrieval.archivi_pubblici import cerca_gazzetta as leggi

    testo = testo_di_ricerca(d)
    if not testo:
        return []
    dal, al = (f"{d.anno}-01-01", f"{d.anno}-12-31") if d.anno else ("", "")
    uscita = []
    # Per pertinenza (bm25 dell'indice, titolo prima del testo) fra le corrispondenze più pertinenti: «prescrizione»
    # non comincia più dall'ultimo atto pubblicato che la nomina di passaggio. Con l'anno, se la rosa non basta,
    # si completano con i più recenti di quell'anno.
    righe = leggi(testo, dal=dal, al=al, limite=limite, ordine="pertinenza_rapida")
    if len(righe) < limite and (dal or al):
        visti = {r.get("id") for r in righe}
        righe += [r for r in leggi(testo, dal=dal, al=al, limite=limite * 2, ordine="recenti") if r.get("id") not in visti]
    for r in righe[:limite]:
        data_atto, numero = str(r.get("data_atto") or ""), str(r.get("numero_atto") or "")
        if not (data_atto and numero):
            data_atto, numero = _data_da_intestazione(r.get("intestazione"))
        intestazione = " ".join(str(r.get("intestazione") or "").split())
        descrizione = " ".join(str(r.get("descrizione") or "").split())
        gu = f"G.U. {r.get('serie', '')} n. {r.get('numero_gu', '')} del {data_italiana(r.get('data_gu'))}"
        uscita.append(Risultato(
            tipo="gazzetta", chiave=chiave_atto(data_atto, numero) or f"gu:{r.get('id')}",
            titolo=(intestazione.capitalize() if intestazione.isupper() else intestazione) or descrizione[:160],
            estremi=gu, data=data_italiana(r.get("data_gu")), anno=str(r.get("data_gu") or "")[:4],
            brano=descrizione[:500], link_ufficiale=str(r.get("url") or ""),
            link="/ricerca-legale/gazzetta-ufficiale?" + urlencode({"q": testo}),
            fonti=[Fonte("Gazzetta Ufficiale", str(r.get("url") or ""))],
            dettagli={"id_archivio": r.get("id"), "emittente": r.get("emittente") or ""}))
    return uscita


def cerca_schede(d: Domanda, *, limite: int = 8) -> list[Risultato]:
    from lex.conoscenza import consultazione

    testo = " ".join(d.parole) or (f"art {d.articolo}" if d.articolo else "") or (d.atto.nome if d.atto else "")
    if not testo:
        return []
    uscita = []
    for s in consultazione.cerca(testo, limite=limite):
        uscita.append(Risultato(
            tipo="schede", chiave=f"scheda:{s['id']}", titolo=str(s.get("titolo") or ""),
            estremi=f"Scheda di istituto · {s.get('materia', '')}".strip(" ·"),
            data=data_italiana(s.get("ultimo_controllo")), brano=str(s.get("frammento") or s.get("sintesi") or "")[:500],
            link=f"/ricerca-legale/conoscenza?scheda={s['id']}", fonti=[Fonte("Schede di istituto",
                                                                             f"/ricerca-legale/conoscenza?scheda={s['id']}")],
            punteggio=float(s.get("punteggio") or 0), dettagli={"stato": s.get("stato", "")}))
    return uscita


_MODELLI: list[tuple[dict, list[str]]] | None = None
_MODELLI_LOCK = threading.Lock()


def _carica_modelli() -> None:
    global _MODELLI
    if not _MODELLI_LOCK.acquire(blocking=False):
        return  # un solo caricamento alla volta: il catalogo è lungo da preparare (6 s a freddo)
    try:
        if _MODELLI is None:
            from web.services.schede_fonti_runtime import _modelli

            _MODELLI = [(m, normalizza(f"{m.get('codice', '')} {m.get('titolo', '')} {m.get('materia', '')} "
                                       f"{m.get('ricerca', '')}").split()) for m in _modelli()]
    finally:
        _MODELLI_LOCK.release()


def modelli_pronti() -> bool:
    return _MODELLI is not None


def cerca_modelli(d: Domanda, *, limite: int = 8) -> list[Risultato]:
    """Modelli d'atto collegati alle parole o all'atto cercato (catalogo dei modelli con le loro norme)."""
    parole = list(d.parole)
    if d.atto and not d.articolo:
        parole = parole or [d.atto.nome.split(" (")[0]]
    radici = [normalizza(p)[:6] for p in " ".join(parole).split() if len(p) > 2]
    if not radici:
        return []
    if _MODELLI is None:
        threading.Thread(target=_carica_modelli, name="ricerca-unica-modelli", daemon=True).start()
        raise ModelliInPreparazione()
    uscita = []
    visti: set[tuple[str, str]] = set()
    for m, parole_testo in _MODELLI:
        if all(any(w.startswith(r) for w in parole_testo) for r in radici):
            # Lo stesso modello presente nel catalogo con due codici compare una volta sola.
            identita = (normalizza(str(m.get("titolo") or "")), normalizza(str(m.get("materia") or "")))
            if identita in visti:
                continue
            visti.add(identita)
            link = str(m.get("compilazione_url") or f"/ricerca-legale/schede-atti?modello={m.get('codice', '')}")
            uscita.append(Risultato(
                tipo="modelli", chiave=f"modello:{m.get('codice') or m.get('id')}", titolo=str(m.get("titolo") or ""),
                estremi=" · ".join(x for x in (str(m.get("materia") or ""), str(m.get("tipo") or "")) if x),
                brano=f"{m.get('numero_riferimenti', 0)} norme collegate · {m.get('stato_norme', '')}".strip(" ·"),
                link=link, fonti=[Fonte("Modelli d'atto", link)]))
        if len(uscita) >= limite:
            break
    return uscita


class ModelliInPreparazione(RuntimeError):
    """Il catalogo dei modelli si sta preparando: la ricerca lo dice e riprova alla domanda successiva."""


__all__ = ["cerca_gazzetta", "cerca_modelli", "cerca_prassi", "cerca_schede", "testo_di_ricerca"]
