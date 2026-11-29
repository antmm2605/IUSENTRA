"""Sentenze nella ricerca unica: Cassazione (SentenzeWeb), Corte costituzionale e merito (archivio dello studio),
giustizia amministrativa (testi archiviati e catalogo OpenGA).

La stessa sentenza in due archivi (stessa corte, numero e anno) è un solo risultato con le due fonti.
Ricerca veloce: l'indice FTS restituisce le pronunce che contengono tutte le parole, dalla più recente; fra queste
vengono prima quelle che hanno le parole nell'oggetto, nella massima o nel principio di diritto. L'ordinamento per
pertinenza su tutto l'archivio (bm25 su 430.000 pronunce) costava fino a 54 secondi per «prescrizione» (misura del
28/11/2026) e non si usa più nella richiesta dell'avvocato. Ogni archivio ha un tempo massimo; oltre, lo si dice.
Fonti: SentenzeWeb (italgiure.giustizia.it), open data della Corte costituzionale, giustizia-amministrativa.it.
"""
from __future__ import annotations

import logging
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Callable, Iterable

from lex.ricerca_unica.domanda import Domanda
from lex.ricerca_unica.nomi_atti import normalizza
from lex.ricerca_unica.risultato import Fonte, Risultato, chiave_sentenza, data_italiana

_log = logging.getLogger(__name__)
_ROSA = 150  # pronunce più recenti con tutte le parole, fra cui si scelgono le più pertinenti

# Solo le colonne che precedono il testo integrale nella tabella: quelle dopo (indirizzi ufficiali) obbligano SQLite a
# scorrere tutto il testo della sentenza; si leggono dopo, per le sole pronunce mostrate.
_COLONNE = ("s.id, s.organo_giudicante, s.sezione, s.numero_sentenza, s.anno_sentenza, s.data_deposito, s.titolo, "
            "substr(s.massima_ufficiale,1,1500) AS massima_ufficiale, substr(s.principio_sintetico,1,1500) AS "
            "principio_sintetico, substr(s.oggetto,1,600) AS oggetto, s.tipo_provvedimento, s.ecli, "
            "(SELECT codice FROM fonti_giurisprudenza WHERE id=s.fonte_id) AS fonte_codice")


def corte_di(organo: Any, fonte_codice: Any = "") -> str:
    testo = normalizza(f"{organo or ''} {fonte_codice or ''}")
    if "costituzional" in testo:
        return "consulta"
    if "cassazione" in testo or "sentenzeweb" in testo:
        return "cassazione"
    if any(p in testo for p in ("consiglio di stato", "tar ", "tribunale amministrativo", "giustizia amministrativa",
                                "openga", "cga", "consiglio di giustizia")) or testo.startswith("tar"):
        return "amministrativa"
    return "merito" if testo.strip() else ""


def _termini(parole: list[str]) -> str:
    return " AND ".join('"' + p.replace('"', "") + '"' for p in parole[:8])


def _connetti(percorso: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{percorso}?mode=ro", uri=True, timeout=3)
    conn.row_factory = sqlite3.Row
    return conn


def cerca_in_archivio(percorso: Path, d: Domanda, *, nome_fonte: str, scadenza: float,
                      limite: int = 10) -> tuple[list[dict], int]:
    """Righe dell'archivio sentenze (schema ``pct.giurisprudenza_corpus``) e quante pronunce contengono le parole."""
    with closing(_connetti(percorso)) as conn:
        conn.set_progress_handler(lambda: 1 if time.monotonic() > scadenza else 0, 10000)
        filtri, parametri = [], []
        if d.anno:
            # Confronto numerico: usa l'indice (anno, numero) dell'archivio (0,3 s invece di scorrere le pronunce).
            filtri.append("s.anno_sentenza=?")
            parametri.append(int(d.anno))
        if d.sentenza:
            numero, anno = d.sentenza
            righe = conn.execute(
                f"SELECT {_COLONNE} FROM sentenze s WHERE CAST(s.anno_sentenza AS TEXT)=? AND "
                "ltrim(CAST(s.numero_sentenza AS TEXT),'0')=? LIMIT 20", (anno, numero.lstrip("0"))).fetchall()
            voci = [dict(r) for r in righe]
            try:
                _completa(conn, voci, [])
            except sqlite3.OperationalError as exc:
                if "interrupt" not in str(exc).lower():
                    raise
            return voci, len(voci)
        dove = (" AND " + " AND ".join(filtri)) if filtri else ""
        citazioni = interrogazioni_articolo(d)
        if citazioni:
            # Sentenze che citano l'articolo: le frasi della citazione («art. 2051 c.c.», «articolo 2051 del codice
            # civile»...) di lex/normativa/citazioni_norma.py, le stesse del lettore di «Codici e leggi».
            ids: set[int] = set()
            for espressione in citazioni:
                try:
                    ids.update(r[0] for r in conn.execute(
                        "SELECT rowid FROM sentenze_fts WHERE sentenze_fts MATCH ? ORDER BY rowid DESC LIMIT 60", (espressione,)))
                except sqlite3.OperationalError as exc:
                    if "interrupt" in str(exc).lower():
                        raise
            scelti = sorted(ids, reverse=True)[:200]
            if not scelti:
                return [], 0
            righe = conn.execute(f"SELECT {_COLONNE} FROM sentenze s WHERE s.id IN ({','.join('?' for _ in scelti)}){dove}",
                                 (*scelti, *parametri)).fetchall()
            totale = len(ids)
        elif not d.parole:
            return [], 0
        else:
            domanda = _termini(d.parole)
            totale = conn.execute("SELECT count(*) FROM (SELECT rowid FROM sentenze_fts WHERE sentenze_fts MATCH ? LIMIT 1001)",
                                  (domanda,)).fetchone()[0]
            # Prima solo gli identificativi (indice FTS e indice dell'anno, senza leggere le pronunce), poi i dati
            # delle sole pronunce scelte: ogni riga letta è un accesso al disco dell'archivio (8,7 GB).
            if filtri:
                ids = [r[0] for r in conn.execute(
                    f"SELECT s.id FROM sentenze s WHERE s.id IN (SELECT rowid FROM sentenze_fts WHERE sentenze_fts MATCH ?)"
                    f"{dove} ORDER BY s.id DESC LIMIT ?", (domanda, *parametri, _ROSA)).fetchall()]
            else:
                ids = [r[0] for r in conn.execute(
                    "SELECT rowid FROM sentenze_fts WHERE sentenze_fts MATCH ? ORDER BY rowid DESC LIMIT ?",
                    (domanda, _ROSA)).fetchall()]
            righe = conn.execute(f"SELECT {_COLONNE} FROM sentenze s WHERE s.id IN ({','.join('?' for _ in ids)})",
                                 ids).fetchall() if ids else []
        voci = [dict(r) for r in righe]
        for voce in voci:
            voce["_pertinenza"] = _pertinenza(voce, d.parole)
        voci.sort(key=lambda v: (-v["_pertinenza"], -int(str(v.get("anno_sentenza") or 0)[:4] or 0)))
        voci = voci[:limite]
        try:
            _completa(conn, voci, d.parole)
        except sqlite3.OperationalError as exc:
            if "interrupt" not in str(exc).lower():
                raise  # tempo finito mentre si leggono i brani: le pronunce trovate restano, senza brano
        conn.set_progress_handler(None, 0)
    return voci, totale


def _completa(conn: sqlite3.Connection, voci: list[dict], parole: list[str]) -> None:
    """Indirizzi ufficiali e, se manca la massima, un brano del testo vicino alle parole cercate."""
    for voce in voci:
        riga = conn.execute("SELECT url_pagina_ufficiale, url_html_ufficiale, "
                            "CASE WHEN ? THEN substr(testo_integrale,1,8000) ELSE '' END FROM sentenze WHERE id=?",
                            (0 if (voce.get("massima_ufficiale") or voce.get("principio_sintetico")) else 1, voce["id"])
                            ).fetchone()
        if riga is None:
            continue
        voce["url_pagina_ufficiale"], voce["url_html_ufficiale"] = riga[0], riga[1]
        if riga[2]:
            voce["brano_testo"] = _brano_testo(str(riga[2]), parole)


def _brano_testo(testo: str, parole: list[str], lunghezza: int = 420) -> str:
    pulito = " ".join(testo.split())
    basso = pulito.lower()
    posizioni = [basso.find(p) for p in parole if basso.find(p) >= 0]
    inizio = max(0, min(posizioni) - 120) if posizioni else 0
    return ("…" if inizio else "") + pulito[inizio:inizio + lunghezza] + ("…" if len(pulito) > inizio + lunghezza else "")


def interrogazioni_articolo(d: Domanda) -> list[str]:
    """Espressioni FTS che trovano le citazioni dell'articolo cercato; vuota se la domanda non è un articolo."""
    if not (d.articolo and d.atto and d.atto.numero):
        return []
    try:
        from lex.normativa.citazioni_norma import interrogazioni
        from web.services.normativa_sentenze import _citazione

        _testo, chiave, estremi = _citazione({"number": d.articolo, "urn": d.atto.urn, "data_atto": d.atto.data,
                                               "numero": d.atto.numero})
        return list(interrogazioni(chiave, f"art. x {estremi}" if estremi else "")) if chiave else []
    except Exception:
        _log.debug("Citazioni dell'articolo non disponibili", exc_info=True)
        return []


def _pertinenza(voce: dict, parole: list[str]) -> int:
    punti = 0
    sintesi = normalizza(" ".join(str(voce.get(k) or "") for k in ("massima_ufficiale", "principio_sintetico", "oggetto")))
    titolo = normalizza(voce.get("titolo"))
    for p in parole:
        punti += 3 if p in sintesi else 0
        punti += 1 if p in titolo else 0
    return punti + (2 if sintesi else 0)


def _estremi(voce: dict, corte: str) -> str:
    organo = str(voce.get("organo_giudicante") or "").strip()
    sezione = str(voce.get("sezione") or "").strip()
    tipo = str(voce.get("tipo_provvedimento") or "").strip().lower()
    numero, anno = str(voce.get("numero_sentenza") or "").strip(), str(voce.get("anno_sentenza") or "").strip()
    if corte == "amministrativa" and len(numero) == 9 and numero.startswith(anno):
        numero = numero[4:].lstrip("0")
    nome = {"cassazione": "Cass.", "consulta": "Corte cost."}.get(corte, organo or "Sentenza")
    pezzi = [nome]
    if sezione and corte == "cassazione":
        pezzi.append(f"sez. {sezione}" if not sezione.lower().startswith("sez") else sezione)
    pezzi.append(f"{tipo or 'n.'} {'n. ' if tipo else ''}{numero}/{anno}".strip())
    return ", ".join(pezzi)


def risultato_da_riga(voce: dict, *, nome_fonte: str) -> Risultato:
    corte = corte_di(voce.get("organo_giudicante"), voce.get("fonte_codice"))
    numero, anno = voce.get("numero_sentenza"), str(voce.get("anno_sentenza") or "")[:4]
    # La massima o il principio di diritto; se mancano (SentenzeWeb), il brano del testo vicino alle parole cercate.
    sintesi = " ".join(str(voce.get("massima_ufficiale") or voce.get("principio_sintetico") or voce.get("brano_testo")
                           or voce.get("oggetto") or "").split())
    materia = " ".join(str(voce.get("oggetto") or "").split())
    link = str(voce.get("url_pagina_ufficiale") or voce.get("url_html_ufficiale") or "")
    fonte_codice = str(voce.get("fonte_codice") or "")
    interno = f"/giurisprudenza/{voce['id']}" if nome_fonte.startswith("Archivio dello studio") else ""
    return Risultato(
        tipo="sentenze", chiave=chiave_sentenza(corte, numero, anno) or f"{nome_fonte}:{voce.get('id')}",
        titolo=_estremi(voce, corte),
        estremi=" · ".join(x for x in (str(voce.get("organo_giudicante") or ""),
                                       f"materia: {materia.lower()}" if materia and materia != sintesi and len(materia) < 120 else "") if x),
        data=data_italiana(voce.get("data_deposito")), anno=anno, corte=corte,
        brano=(sintesi[:600] + ("…" if len(sintesi) > 600 else "")) if sintesi else str(voce.get("titolo") or "")[:300],
        link=interno, link_ufficiale=link, fonti=[Fonte(nome_fonte, link)], punteggio=float(voce.get("_pertinenza") or 0),
        dettagli={"ecli": voce.get("ecli") or "", "fonte_codice": fonte_codice, "id_archivio": voce.get("id")},
    )


def risultato_ga(voce: dict) -> Risultato:
    """Testo archiviato della giustizia amministrativa (``pct.giustizia_amministrativa_testi``)."""
    numero, anno = str(voce.get("numero") or ""), str(voce.get("anno") or "")
    breve = numero[4:].lstrip("0") if len(numero) == 9 and numero.startswith(anno) else numero
    sede = str(voce.get("nome_sede") or "Giustizia amministrativa")
    from urllib.parse import urlencode

    lettore = "/api/v1/ui/giustizia-amministrativa/testo/pagina?" + urlencode(
        {"organo": sede, "anno": anno, "numero": numero, "ricorso": voce.get("ricorso") or ""})
    oggetto = " ".join(str(voce.get("oggetto") or voce.get("brano") or "").split())
    return Risultato(
        tipo="sentenze", chiave=chiave_sentenza("amministrativa", numero, anno, _sede(sede)),
        titolo=f"{sede}, {str(voce.get('tipo') or 'sentenza').lower()} n. {breve}/{anno}", estremi=sede,
        data=data_italiana(voce.get("pubblicato_il")), anno=anno, corte="amministrativa",
        brano=oggetto[:600].capitalize(), link=lettore, link_ufficiale=str(voce.get("url") or ""),
        fonti=[Fonte("Giustizia amministrativa — testi archiviati", str(voce.get("url") or ""))], punteggio=3.0)


def risultato_openga(riga: dict) -> Risultato:
    """Decisione dal catalogo OpenGA (solo estremi, oggetto ed esito: ``web.services.ricerca_legale_altre_corti``)."""
    numero, anno = str(riga.get("registro") or "/").split("/")[0], str(riga.get("published_at") or "")[:4]
    titolo = str(riga.get("title") or "")
    sede = titolo.split(",")[0]
    return Risultato(
        tipo="sentenze", chiave=chiave_sentenza("amministrativa", numero, anno, _sede(sede)),
        titolo=titolo.split(" — ")[0], estremi=sede, anno=anno, corte="amministrativa",
        brano=str(riga.get("content") or ""), link=str(riga.get("reader_href") or ""),
        link_ufficiale=str(riga.get("official_url") or ""), fonti=[Fonte("Giustizia amministrativa — OpenGA",
                                                                         str(riga.get("official_url") or ""))],
        punteggio=2.0)


def _sede(nome: str) -> str:
    testo = normalizza(nome)
    if "consiglio di stato" in testo:
        return "cds"
    if "giustizia amministrativa per la regione siciliana" in testo or testo.startswith("cga"):
        return "cga"
    return re.sub(r"[^a-z]", "", testo.replace("tar", "", 1))[:20] or "ga"


def filtra(risultati: Iterable[Risultato], d: Domanda, corte: str = "", anno: str = "") -> list[Risultato]:
    corte = corte or d.corte
    anno = anno or d.anno
    return [r for r in risultati if (not corte or r.corte == corte) and (not anno or r.anno == anno)]


def archivi_sentenze(config: dict[str, Any], corpus_studio: Path | None) -> list[tuple[str, Path]]:
    """Archivi locali con lo schema del corpus giurisprudenza: SentenzeWeb pubblico e archivio dello studio."""
    archivi: list[tuple[str, Path]] = []
    try:
        from pct.sentenzeweb_corpus import configured_corpus

        pubblico = configured_corpus(config)
        if pubblico is not None:
            archivi.append(("Corte di cassazione — SentenzeWeb", Path(pubblico.db_path)))
    except Exception:
        _log.warning("Archivio SentenzeWeb non configurato", exc_info=True)
    if corpus_studio is not None and Path(corpus_studio).is_file():
        archivi.append(("Archivio dello studio (Cassazione, Corte costituzionale, merito)", Path(corpus_studio)))
    return archivi


def cerca_sentenze(d: Domanda, *, archivi: list[tuple[str, Path]], scadenza: float, limite: int = 12,
                   ga: Callable[[], list[dict]] | None = None, openga: Callable[[], list[dict]] | None = None,
                   ) -> tuple[list[Risultato], list[str], int]:
    """Sentenze di tutti gli archivi, insieme e senza doppioni; avvisi per gli archivi che non hanno risposto in tempo.

    Gli archivi si interrogano in parallelo: un archivio lento non fa perdere i risultati degli altri.
    """
    from concurrent.futures import ThreadPoolExecutor, TimeoutError as Scaduto

    from lex.ricerca_unica.risultato import unisci

    lavori: dict[str, Callable[[], tuple[list[Risultato], int]]] = {}
    if d.corte != "amministrativa":
        for nome, percorso in archivi:
            def archivio(nome=nome, percorso=percorso):
                righe, n = cerca_in_archivio(percorso, d, nome_fonte=nome, scadenza=scadenza, limite=limite)
                return [risultato_da_riga(r, nome_fonte=nome) for r in righe], n
            lavori[nome] = archivio
    if d.corte in ("", "amministrativa"):
        if ga is not None:
            lavori["Testi della giustizia amministrativa"] = lambda: ([risultato_ga(r) for r in ga()], 0)
        if openga is not None:
            lavori["Catalogo OpenGA della giustizia amministrativa"] = lambda: ([risultato_openga(r) for r in openga()], 0)
    risultati: list[Risultato] = []
    avvisi: list[str] = []
    totale = 0
    if not lavori:
        return [], [], 0
    esecutore = ThreadPoolExecutor(max_workers=len(lavori), thread_name_prefix="ricerca-sentenze")
    futuri = {nome: esecutore.submit(lavoro) for nome, lavoro in lavori.items()}
    esecutore.shutdown(wait=False)
    for nome, futuro in futuri.items():
        try:
            trovati, n = futuro.result(timeout=max(0.05, scadenza - time.monotonic()))
            risultati.extend(trovati)
            totale = max(totale, n)
        except Scaduto:
            avvisi.append(f"{nome}: non ha risposto in tempo; restringi con l'anno o la corte, oppure apri l'archivio completo.")
        except sqlite3.OperationalError as exc:
            testo = str(exc).lower()
            if "interrupt" in testo:
                avvisi.append(f"{nome}: non ha risposto in tempo; restringi con l'anno o la corte, oppure apri l'archivio completo.")
            elif "fts5" not in testo and "syntax" not in testo:
                _log.warning("Archivio sentenze %s non leggibile", nome, exc_info=True)
                avvisi.append(f"{nome}: archivio non leggibile in questo momento.")
        except Exception:
            _log.warning("Archivio sentenze %s non disponibile", nome, exc_info=True)
            avvisi.append(f"{nome}: non disponibile in questo momento.")
    uniti = filtra(unisci(risultati), d)
    uniti.sort(key=lambda r: (-r.punteggio, -(int(r.anno) if r.anno.isdigit() else 0)))
    return uniti[:limite], avvisi, max(totale, len(uniti))


__all__ = ["archivi_sentenze", "cerca_in_archivio", "cerca_sentenze", "corte_di", "risultato_da_riga", "risultato_ga",
           "risultato_openga"]
