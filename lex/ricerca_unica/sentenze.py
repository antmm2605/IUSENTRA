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


def _vicine(parole: list[str], distanza: int = 4) -> str:
    """Le parole a poche parole l'una dall'altra (FTS5 NEAR): «trattamento dei dati personali»."""
    return "NEAR(" + " ".join('"' + p.replace('"', "") + '"' for p in parole[:6]) + f", {distanza})"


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
        citazione = regola_citazione(citazioni)
        if citazioni:
            # Sentenze che citano l'articolo: le frasi della citazione («art. 2051 c.c.», «articolo 2051 del codice
            # civile»...) di lex/normativa/citazioni_norma.py, le stesse del lettore di «Codici e leggi».
            ids: set[int] = set()
            for espressione in citazioni:
                try:
                    ids.update(r[0] for r in conn.execute(
                        "SELECT rowid FROM sentenze_fts WHERE sentenze_fts MATCH ? ORDER BY rowid DESC LIMIT 60", (espressione,)))
                except sqlite3.OperationalError as exc:
                    if "interrupt" not in str(exc).lower():
                        continue  # frase non valida per l'indice: si passa alla successiva
                    if not ids:
                        raise
                    # Tempo finito con alcune citazioni già trovate (le frasi con «c d s» leggono molto indice
                    # a disco freddo): si mostrano quelle, con mezzo secondo per leggerne i dati.
                    fine = time.monotonic() + 0.5
                    conn.set_progress_handler(lambda: 1 if time.monotonic() > fine else 0, 10000)
                    break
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
                ids = []
                if len(d.parole) > 1:
                    # Prima le pronunce in cui le parole sono vicine («trattamento dei dati personali»), poi quelle
                    # che le contengono sparse nel testo («trattamento sanzionatorio» … «dati» … «personali»).
                    try:
                        ids = [r[0] for r in conn.execute(
                            "SELECT rowid FROM sentenze_fts WHERE sentenze_fts MATCH ? ORDER BY rowid DESC LIMIT ?",
                            (_vicine(d.parole), _ROSA)).fetchall()]
                    except sqlite3.OperationalError as exc:
                        if "interrupt" not in str(exc).lower():
                            raise
                vicine = set(ids)
                if len(ids) < limite:
                    ids += [r[0] for r in conn.execute(
                        "SELECT rowid FROM sentenze_fts WHERE sentenze_fts MATCH ? ORDER BY rowid DESC LIMIT ?",
                        (domanda, _ROSA)).fetchall() if r[0] not in vicine]
            righe = conn.execute(f"SELECT {_COLONNE} FROM sentenze s WHERE s.id IN ({','.join('?' for _ in ids)})",
                                 ids).fetchall() if ids else []
        voci = [dict(r) for r in righe]
        vicine = locals().get("vicine") or set()
        for voce in voci:
            voce["_pertinenza"] = _pertinenza(voce, d.parole) + (4 if voce["id"] in vicine else 0)
        voci.sort(key=lambda v: (-v["_pertinenza"], -int(str(v.get("anno_sentenza") or 0)[:4] or 0)))
        voci = voci[:limite]
        try:
            _completa(conn, voci, d.parole, citazione=citazione)
        except sqlite3.OperationalError as exc:
            if "interrupt" not in str(exc).lower():
                raise  # tempo finito mentre si leggono i brani: le pronunce trovate restano, senza brano
        if citazione is not None:
            # Le citazioni dell'articolo nel brano mostrato, perché la pagina le evidenzi.
            for voce in voci:
                testo = " ".join(str(voce.get("brano_citazione") or voce.get("massima_ufficiale")
                                     or voce.get("principio_sintetico") or voce.get("brano_testo") or "").split())
                voce["evidenzia"] = sorted({m.group(0) for m in citazione.finditer(testo)}, key=len, reverse=True)
            # Prima le pronunce in cui la citazione si vede nel passo mostrato, poi le più recenti.
            voci.sort(key=lambda v: (not v["evidenzia"], -int(str(v.get("data_deposito") or v.get("anno_sentenza") or 0)
                                                               .replace("-", "")[:8] or 0)))
        conn.set_progress_handler(None, 0)
    return voci, totale


def _completa(conn: sqlite3.Connection, voci: list[dict], parole: list[str], *,
              citazione: re.Pattern[str] | None = None) -> None:
    """Indirizzi ufficiali e, se manca la massima, un brano del testo vicino alle parole cercate.

    Per un articolo cercato (``citazione``) il brano è il passo che cita l'articolo, ovunque sia nel testo (anche a
    30.000 caratteri dall'inizio): l'intestazione con parti, difensori e domicili non dice nulla all'avvocato.
    """
    # Il passo con le parole cercate può essere lontano dall'intestazione: si legge fino a 60.000 caratteri.
    lunghezza = _TESTO_CITAZIONE if citazione is not None else _TESTO_PAROLE
    for voce in voci:
        sintesi = " ".join(str(voce.get(k) or "") for k in ("massima_ufficiale", "principio_sintetico"))
        # Con un articolo cercato si legge il testo anche se c'è la massima, quando la massima non lo cita.
        serve_testo = not sintesi.strip() or (citazione is not None and not cita_articolo(sintesi, citazione))
        riga = conn.execute("SELECT url_pagina_ufficiale, url_html_ufficiale, "
                            "CASE WHEN ? THEN substr(testo_integrale,1,?) ELSE '' END FROM sentenze WHERE id=?",
                            (1 if serve_testo else 0, lunghezza, voce["id"])).fetchone()
        if riga is None:
            continue
        voce["url_pagina_ufficiale"], voce["url_html_ufficiale"] = riga[0], riga[1]
        if riga[2]:
            brano = _brano_testo(str(riga[2]), parole, citazione=citazione)
            if citazione is not None and cita_articolo(brano, citazione) and sintesi.strip():
                voce["brano_citazione"] = brano  # la massima non cita l'articolo: si mostra il passo che lo cita
            else:
                voce["brano_testo"] = brano


_TESTO_PAROLE = 60_000
_TESTO_CITAZIONE = 200_000  # caratteri letti per trovare la citazione: le sentenze più lunghe dell'archivio ci stanno
# Inizio della motivazione nelle sentenze e ordinanze (Cassazione, merito): da qui, se manca la citazione.
_MOTIVAZIONE = re.compile(r"(?:FATTI DI CAUSA|SVOLGIMENTO DEL PROCESSO|RAGIONI DELLA DECISIONE|MOTIVI DELLA DECISIONE|"
                          r"CONSIDERATO IN DIRITTO|RILEVATO CHE|PREMESSO CHE|CONSIDERATO CHE)")


# Fine di frase: punto o punto e virgola dopo una parola, seguiti da una maiuscola («… applicabile. La …», anche
# senza spazio nei testi estratti: «L’Aquila.E’ denunciata»); non «art. 2051» né «n. 12».
_FINE_FRASE = re.compile(r"(?<=[a-zà-ù)\]»’'])[.;]\s*(?=[A-ZÀ-Ù«][a-zà-ù’' ])")


def regola_citazione(espressioni: Iterable[str]) -> re.Pattern[str] | None:
    """Espressione regolare equivalente alle frasi FTS della citazione («"2051 c c"» → «2051 c.c.», «2051 c. c.»).

    Le parole della frase devono essere consecutive, separate solo da punteggiatura o spazi, e il numero
    dell'articolo non deve far parte di un numero più lungo o di un estremo («prot. 2051/2004» non è l'art. 2051).
    """
    alternative = []
    for espressione in espressioni:
        parole = re.findall(r"\w+", str(espressione or ""))
        if len(parole) < 2:
            continue
        alternative.append(r"\W{1,4}".join(re.escape(p) for p in parole))
    if not alternative:
        return None
    return re.compile(r"(?:\bart(?:icol[oi]|t)?\.?\s*)?(?<![0-9/])(?:" + "|".join(alternative) + r")(?!\w)\.?",
                      re.IGNORECASE)


def cita_articolo(testo: str, citazione: re.Pattern[str] | None) -> bool:
    return bool(citazione and citazione.search(" ".join(str(testo or "").split())))


def _brano_testo(testo: str, parole: list[str], lunghezza: int = 420, *,
                 citazione: re.Pattern[str] | None = None) -> str:
    pulito = " ".join(testo.split())
    basso = pulito.lower()
    inizio = 0
    m = citazione.search(pulito) if citazione is not None else None
    if m:
        # Dall'inizio della frase che contiene la citazione (al più 200 caratteri prima).
        base = max(0, m.start() - 200)
        fini = list(_FINE_FRASE.finditer(pulito, base, m.start()))
        if fini:
            inizio = fini[-1].end()
        else:  # nessuna fine di frase vicina: dall'inizio di una parola, mai a metà
            spazio = pulito.find(" ", max(0, m.start() - 120), m.start())
            inizio = spazio + 1 if spazio >= 0 else max(0, m.start() - 120)
    else:
        motivazione = _MOTIVAZIONE.search(pulito)
        posizione = _passo_con_le_parole(basso, parole, motivazione.start() if motivazione else 0)
        if posizione >= 0:
            # Dall'inizio della frase (al più 160 caratteri prima), mai a metà di una parola.
            fini = list(_FINE_FRASE.finditer(pulito, max(0, posizione - 160), posizione))
            if fini:
                inizio = fini[-1].end()
            else:
                spazio = pulito.find(" ", max(0, posizione - 120), posizione)
                inizio = spazio + 1 if spazio >= 0 else max(0, posizione - 120)
        else:
            # Senza le parole nel testo letto: dalla motivazione, non dall'intestazione con parti e difensori.
            inizio = motivazione.start() if motivazione else 0
    return ("…" if inizio else "") + pulito[inizio:inizio + lunghezza] + ("…" if len(pulito) > inizio + lunghezza else "")


def _passo_con_le_parole(basso: str, parole: list[str], motivazione: int) -> int:
    """Dove mostrare il brano: il punto in cui compaiono più parole cercate a breve distanza (200 caratteri),
    preferendo la motivazione all'intestazione (dove le parole compaiono spesso nei nomi delle parti); -1 se assenti."""
    parole = [p for p in parole if len(p) > 2] or parole
    occorrenze = sorted((m.start(), p) for p in parole for m in re.finditer(re.escape(p), basso))
    if not occorrenze:
        return -1
    migliore, punti_migliori = -1, -1
    for posizione, _parola in occorrenze[:400]:
        vicine = {p for q, p in occorrenze if posizione <= q <= posizione + 200}
        punti = len(vicine) * 2 + (1 if posizione >= motivazione else 0)
        if punti > punti_migliori:
            migliore, punti_migliori = posizione, punti
    return migliore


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
    numero = numero.lstrip("0") or numero  # SentenzeWeb: «00080» → «80», come nella citazione
    nome = {"cassazione": "Cass.", "consulta": "Corte cost."}.get(corte, organo or "Sentenza")
    if re.fullmatch(r"[CTF]-\d+/\d{2}(?:\s*P)?", numero):
        # Corte di giustizia e Tribunale UE: il numero è quello della causa, l'anno della decisione va a parte
        # («Corte di giustizia dell'Unione europea, sentenza 2025, causa C-143/23»).
        return ", ".join([nome, f"{tipo or 'sentenza'} {anno}".strip(), f"causa {numero}"])
    pezzi = [nome]
    if sezione and corte == "cassazione":
        pezzi.append(f"sez. {sezione}" if not sezione.lower().startswith("sez") else sezione)
    pezzi.append(f"{tipo or 'n.'} {'n. ' if tipo else ''}{numero}/{anno}".strip())
    return ", ".join(pezzi)


def risultato_da_riga(voce: dict, *, nome_fonte: str) -> Risultato:
    corte = corte_di(voce.get("organo_giudicante"), voce.get("fonte_codice"))
    numero, anno = voce.get("numero_sentenza"), str(voce.get("anno_sentenza") or "")[:4]
    # La massima o il principio di diritto; se mancano (SentenzeWeb), il brano del testo vicino alle parole cercate.
    sintesi = " ".join(str(voce.get("brano_citazione") or voce.get("massima_ufficiale") or voce.get("principio_sintetico")
                           or voce.get("brano_testo") or voce.get("oggetto") or "").split())
    materia = " ".join(str(voce.get("oggetto") or "").split())
    link = str(voce.get("url_pagina_ufficiale") or voce.get("url_html_ufficiale") or "")
    fonte_codice = str(voce.get("fonte_codice") or "")
    # Lettore interno: archivio dello studio (/giurisprudenza/<id>) o archivio condiviso della Cassazione (SentenzeWeb).
    interno = (f"/giurisprudenza/{voce['id']}" if nome_fonte.startswith("Archivio dello studio") else
               f"/giurisprudenza/?sentenzeweb={voce['id']}" if "SentenzeWeb" in nome_fonte else "")
    return Risultato(
        tipo="sentenze", chiave=chiave_sentenza(corte, numero, anno) or f"{nome_fonte}:{voce.get('id')}",
        titolo=_estremi(voce, corte),
        estremi=" · ".join(x for x in (str(voce.get("organo_giudicante") or ""),
                                       f"materia: {materia.lower()}" if materia and materia != sintesi and len(materia) < 120 else "") if x),
        data=data_italiana(voce.get("data_deposito")), anno=anno, corte=corte,
        brano=(sintesi[:600] + ("…" if len(sintesi) > 600 else "")) if sintesi else str(voce.get("titolo") or "")[:300],
        link=interno, link_ufficiale=link, fonti=[Fonte(nome_fonte, link)],
        dettagli={"ecli": voce.get("ecli") or "", "fonte_codice": fonte_codice, "id_archivio": voce.get("id"),
                  "sezione": str(voce.get("sezione") or ""), "tipo_provvedimento": str(voce.get("tipo_provvedimento") or ""),
                  "evidenzia": list(voce.get("evidenzia") or []), "organo": str(voce.get("organo_giudicante") or ""),
                  "materia": materia if materia and materia != sintesi and len(materia) < 120 else "",
                  "passo": "citazione" if voce.get("evidenzia") else ("massima" if (voce.get("massima_ufficiale") or
                                                                                    voce.get("principio_sintetico")) else "testo")},
        punteggio=float(voce.get("_pertinenza") or 0) + (5 if voce.get("evidenzia") else 0),
    )


def risultato_ga(voce: dict, parole: list[str] | None = None) -> Risultato:
    """Testo archiviato della giustizia amministrativa (``pct.giustizia_amministrativa_testi``).

    Con le parole della domanda: la decisione il cui oggetto non ne nomina nessuna («cedolare secca» → «permesso di
    soggiorno») va dietro le pronunce che ne trattano, senza sparire (il testo integrale le contiene)."""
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
        fonti=[Fonte("Giustizia amministrativa — testi archiviati", str(voce.get("url") or ""))],
        punteggio=3.0 if not parole or any(p in normalizza(oggetto) for p in parole) else 0.1)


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
        # Articolo cercato per estremi: vale solo la decisione che cita l'articolo di quell'atto («art. 2051 c.c.»),
        # non quella che ha il numero 2051 altrove (protocollo, ricorso, importo).
        citazione = regola_citazione(interrogazioni_articolo(d)) if d.articolo and d.atto else None

        def pertinente(r: Risultato) -> bool:
            return citazione is None or cita_articolo(f"{r.titolo} {r.estremi} {r.brano}", citazione)

        if ga is not None:
            lavori["Testi della giustizia amministrativa"] = lambda: (
                [x for x in (risultato_ga(r, d.parole) for r in ga()) if pertinente(x)], 0)
        if openga is not None:
            lavori["Catalogo OpenGA della giustizia amministrativa"] = lambda: (
                [x for x in (risultato_openga(r) for r in openga()) if pertinente(x)], 0)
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


__all__ = ["archivi_sentenze", "cerca_in_archivio", "cerca_sentenze", "cita_articolo", "corte_di", "regola_citazione",
           "risultato_da_riga", "risultato_ga", "risultato_openga"]
