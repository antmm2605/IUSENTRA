"""«Poi la riporta»: il documento letto dalla fonte ufficiale entra nell'archivio locale del suo genere.

Ogni genere usa il metodo d'importazione che l'archivio ha già:

- prassi (Agenzia delle Entrate, INPS, INAIL, Garante) → ``pct.prassi.archivio.ArchivioPrassi`` (``aggiungi`` +
  ``salva_testo``: indirizzo ufficiale, data di lettura, impronta SHA-256);
- pronunce della Corte costituzionale → ``GestioneCorpusGiurisprudenza.salva_sentenze_blocco`` con il record di
  ``pct.corte_costituzionale_opendata.componi_record`` e ``registra_importazione``;
- atti normativi (Normattiva vigente, atti dell'Unione) → biblioteca Normattiva del software (``PCT_NORMATTIVA_DB``)
  con le stesse funzioni dell'importazione (``insert_document``, ``insert_articles_and_chunks``, indice FTS);
- atti della Gazzetta Ufficiale dal 2022 → ``ArchivioGazzetta.salva_testo`` sull'atto già in sommario.

Un registro (``fonti_riportate.sqlite``) annota per ogni documento riportato: estremi, fonte, indirizzo, data di
lettura, impronta e archivio di destinazione. Alla domanda successiva Lex legge il testo dall'archivio locale.
Solo documenti di siti ufficiali arrivano qui: i connettori leggono soltanto gli host di ``rete.HOST_UFFICIALI``.
"""
from __future__ import annotations

import logging
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from .connettori_norme import numero_articolo
from .documento import Documento, adesso_iso
from .richiesta import Richiesta

_LOG = logging.getLogger(__name__)
COLLEZIONE = "Fonti riportate dalla ricerca ufficiale"
_ENTE_PRASSI = {"ade": "Agenzia delle Entrate", "inps": "INPS", "inail": "INAIL", "garante": "Garante privacy"}
_TIPO_GAZZETTA = {"D.M.": ("dm", "decreto_altro"), "D.P.C.M.": ("dpcm",), "D.P.R.": ("dpr",), "L.": ("legge",),
                  "D.L.": ("decreto_legge",), "D.Lgs.": ("decreto_legislativo",)}
_PREFISSI_BIBLIOTECA = {"D.M.": ("DECRETO MINISTERIALE", "DECRETO"), "L.": ("LEGGE",), "D.Lgs.": ("DECRETO LEGISLATIVO",),
                        "D.L.": ("DECRETO-LEGGE",), "D.P.R.": ("DECRETO DEL PRESIDENTE DELLA REPUBBLICA",
                                                               "DECRETO_DEL_PRESIDENTE_DELLA_REPUBBLICA"),
                        "D.P.C.M.": ("DECRETO DEL PRESIDENTE DEL CONSIGLIO DEI MINISTRI",),
                        "R.D.": ("REGIO DECRETO",), "L. cost.": ("LEGGE COSTITUZIONALE",)}


# --- percorsi ----------------------------------------------------------------------------------------------------

def _radice_dati() -> Path:
    return Path(os.environ.get("PCT_DATA_ROOT") or os.environ.get("PCT_DATA_DIR") or "/data")


def percorso_registro() -> Path:
    return Path(os.environ.get("LEX_FONTI_RIPORTATE_DB") or _radice_dati() / "intelligence" / "fonti_riportate.sqlite")


def percorso_biblioteca() -> Path | None:
    valore = os.environ.get("PCT_NORMATTIVA_DB") or os.environ.get("PCT_LEX_NORMATTIVA_DB") or ""
    return Path(valore) if valore else None


def percorso_prassi() -> Path:
    from lex.retrieval.archivi_pubblici import percorso_prassi as p

    return Path(p())


def percorso_gazzetta() -> Path:
    from lex.retrieval.archivi_pubblici import percorso_gazzetta as p

    return Path(p())


def percorsi_corpus() -> list[Path]:
    """Corpus delle pronunce: quello generale e quello di ogni studio che ne ha già uno."""
    from pct.giurisprudenza_corpus import derive_corpus_db_path

    generale = Path(derive_corpus_db_path(os.environ.get("PCT_GIURISPRUDENZA_DB")
                                          or str(_radice_dati() / "intelligence" / "giurisprudenza.json")))
    studi = sorted((_radice_dati() / "tenants").glob("*/intelligence/giurisprudenza_corpus.db"))
    return [generale, *[p for p in studi if p != generale]]


def _sola_lettura(percorso: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{percorso}?mode=ro", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


# --- registro delle fonti riportate ------------------------------------------------------------------------------

_SCHEMA_REGISTRO = """CREATE TABLE IF NOT EXISTS riportate (
    chiave TEXT PRIMARY KEY, fonte TEXT NOT NULL, ente TEXT NOT NULL, tipo TEXT NOT NULL, numero TEXT NOT NULL,
    anno TEXT NOT NULL, data TEXT NOT NULL DEFAULT '', titolo TEXT NOT NULL, oggetto TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL, url_testo TEXT NOT NULL, versione TEXT NOT NULL DEFAULT '', letto_il TEXT NOT NULL,
    sha256 TEXT NOT NULL, archivio TEXT NOT NULL, archivio_percorso TEXT NOT NULL, archivio_id TEXT NOT NULL,
    riportato_il TEXT NOT NULL)"""


# Ricerche senza esito: non si ripetono subito (cortesia verso i siti e risposta immediata).
_SCHEMA_SENZA_ESITO = """CREATE TABLE IF NOT EXISTS senza_esito (
    chiave TEXT PRIMARY KEY, stato TEXT NOT NULL, motivo TEXT NOT NULL, quando REAL NOT NULL)"""
DURATA_SENZA_ESITO = {"non_trovata": 6 * 3600.0, "non_raggiungibile": 15 * 60.0}


def senza_esito_recente(richiesta: Richiesta, adesso: float) -> dict[str, Any] | None:
    try:
        conn = _registro()
        if conn is None:
            return None
        with closing(conn):
            riga = conn.execute("SELECT stato, motivo, quando FROM senza_esito WHERE chiave=?", (_chiave_passo(richiesta),)).fetchone()
    except sqlite3.Error:
        return None
    if riga and adesso - float(riga["quando"]) < DURATA_SENZA_ESITO.get(riga["stato"], 0.0):
        return dict(riga)
    return None


def annota_senza_esito(richiesta: Richiesta, stato: str, motivo: str, adesso: float) -> None:
    try:
        conn = _registro(scrittura=True)
        with closing(conn):
            conn.execute("INSERT OR REPLACE INTO senza_esito VALUES (?,?,?,?)", (_chiave_passo(richiesta), stato, motivo[:300], adesso))
            conn.commit()
    except (sqlite3.Error, OSError):
        pass


def _chiave_passo(richiesta: Richiesta) -> str:
    return f"{richiesta.chiave}|{richiesta.data}|{richiesta.emittente}"


def _registro(scrittura: bool = False) -> sqlite3.Connection | None:
    percorso = percorso_registro()
    if not scrittura:
        return _sola_lettura(percorso) if percorso.is_file() else None
    percorso.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(percorso), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute(_SCHEMA_REGISTRO)
    conn.execute(_SCHEMA_SENZA_ESITO)
    return conn


def riportata(richiesta: Richiesta) -> dict[str, Any] | None:
    """La riga del registro se il documento è già stato riportato dalla fonte ufficiale."""
    try:
        conn = _registro()
        if conn is None:
            return None
        with closing(conn):
            riga = conn.execute("SELECT * FROM riportate WHERE chiave=?", (richiesta.chiave,)).fetchone()
        return dict(riga) if riga else None
    except sqlite3.Error:
        return None


def elenco_riportate() -> list[dict[str, Any]]:
    conn = _registro()
    if conn is None:
        return []
    with closing(conn):
        return [dict(r) for r in conn.execute("SELECT * FROM riportate ORDER BY riportato_il")]


def _annota(richiesta: Richiesta, documento: Documento, archivio: str, percorso: Path, ident: str) -> None:
    conn = _registro(scrittura=True)
    with closing(conn):
        conn.execute(
            "INSERT OR REPLACE INTO riportate VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (richiesta.chiave, documento.fonte, documento.ente, documento.tipo, documento.numero, documento.anno,
             documento.data, documento.titolo, documento.oggetto[:1000], documento.url, documento.url_testo,
             documento.versione, documento.letto_il, documento.sha256, archivio, str(percorso), ident, adesso_iso()))
        conn.execute("DELETE FROM senza_esito WHERE chiave LIKE ?", (richiesta.chiave + "|%",))
        conn.commit()


# --- presenza negli archivi locali -------------------------------------------------------------------------------

def presente_in_locale(richiesta: Richiesta) -> bool:
    """Il documento chiesto è già negli archivi locali (biblioteca, Gazzetta, prassi, pronunce)?

    Un archivio che non si apre vale come «non so»: la ricerca ufficiale parte lo stesso.
    """
    try:
        if richiesta.fonte in _ENTE_PRASSI:
            return _prassi_presente(richiesta)
        if richiesta.fonte == "consulta":
            return _pronuncia_presente(richiesta)
        if richiesta.fonte == "eurlex":
            return _biblioteca_presente(richiesta, ue=True)
        if richiesta.fonte in {"normattiva", "gazzetta"}:
            return _biblioteca_presente(richiesta) or _gazzetta_presente(richiesta)
    except sqlite3.Error as exc:
        _LOG.info("Archivio locale non leggibile per %s: %s", richiesta.fonte, type(exc).__name__)
    return False


def _prassi_presente(richiesta: Richiesta) -> bool:
    percorso = percorso_prassi()
    if not percorso.is_file():
        return False
    with closing(_sola_lettura(percorso)) as conn:
        if richiesta.fonte == "garante":
            return conn.execute("SELECT 1 FROM documenti WHERE ente=? AND numero=? AND stato='letto'",
                                (_ENTE_PRASSI["garante"], richiesta.numero)).fetchone() is not None
        return conn.execute(
            "SELECT 1 FROM documenti WHERE ente=? AND lower(tipo)=? AND numero IN (?,?) AND substr(data,1,4)=? AND stato='letto'",
            (_ENTE_PRASSI[richiesta.fonte], richiesta.tipo.lower(), richiesta.numero, f"{richiesta.numero}/E",
             richiesta.anno)).fetchone() is not None


def _pronuncia_presente(richiesta: Richiesta) -> bool:
    percorso = percorsi_corpus()[0]
    if not percorso.is_file():
        return False
    with closing(_sola_lettura(percorso)) as conn:
        return conn.execute(
            "SELECT 1 FROM sentenze WHERE lower(organo_giudicante) LIKE '%costituzional%' AND numero_sentenza=? "
            "AND anno_sentenza=? AND testo_integrale_presente=1", (richiesta.numero, int(richiesta.anno))).fetchone() is not None


def _biblioteca_presente(richiesta: Richiesta, *, ue: bool = False) -> bool:
    percorso = percorso_biblioteca()
    if percorso is None or not percorso.is_file():
        return False
    intervallo = (f"{richiesta.anno}-01-01", f"{int(richiesta.anno) + 1}-01-01")
    with closing(_sola_lettura(percorso)) as conn:
        if ue:
            sigla = "regolamento" if richiesta.celex[5] == "R" else "direttiva"
            return conn.execute(
                "SELECT 1 FROM normative_documents WHERE numero=? AND lower(tipo_atto) LIKE ? AND "
                "(data_atto>=? AND data_atto<? OR urn LIKE ?)",
                (richiesta.numero, f"{sigla}%", *intervallo, f"%:{richiesta.anno}-%;{richiesta.numero}")).fetchone() is not None
        prefissi = _PREFISSI_BIBLIOTECA.get(richiesta.tipo, ())
        if not prefissi:
            return False
        filtro = " OR ".join("xml_entry LIKE ? ESCAPE '\\'" for _ in prefissi)
        return conn.execute(
            f"SELECT 1 FROM normative_documents WHERE numero=? AND data_atto>=? AND data_atto<? AND ({filtro})",
            (richiesta.numero, *intervallo, *(p.replace("_", "\\_") + "\\_%" for p in prefissi))).fetchone() is not None


def _gazzetta_presente(richiesta: Richiesta) -> bool:
    percorso, tipi = percorso_gazzetta(), _TIPO_GAZZETTA.get(richiesta.tipo, ())
    if not percorso.is_file() or not tipi:
        return False
    with closing(_sola_lettura(percorso)) as conn:
        segnaposto = ",".join("?" for _ in tipi)
        return conn.execute(
            f"SELECT 1 FROM atti a JOIN testi t ON t.id=a.id WHERE a.numero_atto=? AND substr(a.data_atto,1,4)=? "
            f"AND a.tipo IN ({segnaposto})", (richiesta.numero, richiesta.anno, *tipi)).fetchone() is not None


def leggi_locale(richiesta: Richiesta) -> Documento | None:
    """Il documento già negli archivi locali per altra via (lavori di acquisizione), per la prassi e per le pronunce
    della Corte costituzionale. Per le norme risponde il resto di Lex (norma citata, testo vigente): qui None."""
    try:
        if richiesta.fonte in _ENTE_PRASSI:
            return _prassi_locale(richiesta)
        if richiesta.fonte == "consulta":
            return _pronuncia_locale(richiesta)
    except (sqlite3.Error, ValueError, OSError) as exc:
        _LOG.info("Documento locale non leggibile (%s): %s", richiesta.fonte, type(exc).__name__)
    return None


def _prassi_locale(richiesta: Richiesta) -> Documento | None:
    import zlib

    percorso = percorso_prassi()
    if not percorso.is_file():
        return None
    with closing(_sola_lettura(percorso)) as conn:
        if richiesta.fonte == "garante":
            r = conn.execute("SELECT * FROM documenti WHERE ente=? AND numero=? AND stato='letto'",
                             (_ENTE_PRASSI["garante"], richiesta.numero)).fetchone()
        else:
            r = conn.execute(
                "SELECT * FROM documenti WHERE ente=? AND lower(tipo)=? AND numero IN (?,?) AND substr(data,1,4)=? "
                "AND stato='letto' ORDER BY data DESC", (_ENTE_PRASSI[richiesta.fonte], richiesta.tipo.lower(),
                                                         richiesta.numero, f"{richiesta.numero}/E", richiesta.anno)).fetchone()
    if r is None or not r["testo_z"]:
        return None
    testo = zlib.decompress(r["testo_z"]).decode("utf-8")
    g, m, a = r["data"][8:10], r["data"][5:7], r["data"][:4]
    return Documento(fonte=richiesta.fonte, ente=r["ente"], titolo=f"{r['tipo']} {r['ente']} n. {r['numero']} del {g}/{m}/{a}",
                     tipo=r["tipo"], numero=str(r["numero"]), anno=a, data=r["data"], url=r["url"],
                     url_testo=r["url_testo"] or r["url"], testo=testo, versione="", oggetto=r["oggetto"] or "",
                     letto_il=r["letto_il"] or "", extra={"archivio": "archivio della prassi"})


def _pronuncia_locale(richiesta: Richiesta) -> Documento | None:
    percorso = percorsi_corpus()[0]
    if not percorso.is_file():
        return None
    with closing(_sola_lettura(percorso)) as conn:
        r = conn.execute(
            "SELECT titolo, tipo_provvedimento, data_deposito, data_decisione, url_pagina_ufficiale, testo_integrale, ecli, "
            "principio_sintetico, data_importazione FROM sentenze WHERE lower(organo_giudicante) LIKE '%costituzional%' "
            "AND numero_sentenza=? AND anno_sentenza=? AND testo_integrale_presente=1",
            (richiesta.numero, int(richiesta.anno))).fetchone()
    if r is None or not str(r["testo_integrale"] or "").strip() or not r["url_pagina_ufficiale"]:
        return None
    return Documento(fonte="consulta", ente="Corte costituzionale", titolo=r["titolo"],
                     tipo=str(r["tipo_provvedimento"] or "pronuncia").capitalize(), numero=richiesta.numero, anno=richiesta.anno,
                     data=r["data_deposito"] or r["data_decisione"] or "", url=r["url_pagina_ufficiale"],
                     url_testo=r["url_pagina_ufficiale"], testo=r["testo_integrale"], versione="",
                     oggetto=r["principio_sintetico"] or "", letto_il=str(r["data_importazione"] or ""),
                     extra={"archivio": "archivio delle sentenze", "ecli": r["ecli"] or ""})


# --- importazione ------------------------------------------------------------------------------------------------

def riporta(richiesta: Richiesta, documento: Documento) -> dict[str, str]:
    """Importa il documento nell'archivio del suo genere e lo annota nel registro.

    Restituisce ``{"archivio": nome leggibile, "esito": "riportato" | "non_riportato", "motivo": ...}``.
    """
    try:
        if documento.fonte in _ENTE_PRASSI:
            archivio, percorso, ident = _riporta_prassi(documento)
        elif documento.fonte == "consulta":
            archivio, percorso, ident = _riporta_pronuncia(documento)
        elif documento.fonte in {"normattiva", "eurlex"}:
            archivio, percorso, ident = _riporta_biblioteca(documento)
        elif documento.fonte == "gazzetta":
            archivio, percorso, ident = _riporta_gazzetta(documento)
        else:
            return {"archivio": "", "esito": "non_riportato", "motivo": "genere di documento senza archivio locale"}
        _annota(richiesta, documento, archivio, percorso, ident)
        return {"archivio": archivio, "esito": "riportato", "motivo": ""}
    except _NonRiportabile as exc:
        return {"archivio": "", "esito": "non_riportato", "motivo": str(exc)}
    except Exception as exc:  # noqa: BLE001 - l'importazione non riuscita non toglie la risposta letta dalla fonte
        _LOG.warning("Fonte ufficiale letta ma non riportata nell'archivio (%s): %s", documento.fonte, exc)
        return {"archivio": "", "esito": "non_riportato", "motivo": f"archivio locale non scrivibile ({type(exc).__name__})"}


class _NonRiportabile(RuntimeError):
    pass


def _riporta_prassi(documento: Documento) -> tuple[str, Path, str]:
    from pct.prassi.archivio import ArchivioPrassi, identificativo

    voce = dict(documento.extra["voce"])
    percorso = percorso_prassi()
    archivio = ArchivioPrassi(percorso)
    archivio.aggiungi([voce])
    ident = identificativo(voce["ente"], voce["tipo"], voce["numero"], voce["data"])
    archivio.salva_testo(ident, documento.testo)
    return "archivio della prassi", percorso, ident


def _riporta_pronuncia(documento: Documento) -> tuple[str, Path, str]:
    from pct.corte_costituzionale_opendata import FONTE_CODICE, IMPORT_PARZIALE
    from pct.giurisprudenza_corpus import GestioneCorpusGiurisprudenza

    record = documento.extra["record"]
    scritti = []
    for posizione, percorso in enumerate(percorsi_corpus()):
        try:
            gestore = GestioneCorpusGiurisprudenza(str(percorso))
            conteggi = gestore.salva_sentenze_blocco([record], chiave_naturale=True)
            gestore.registra_importazione(
                fonte_codice=FONTE_CODICE, tipo_importazione="api", stato="completata",
                query_origine=f"{IMPORT_PARZIALE}:ricerca_ufficiale:{documento.anno}/{documento.numero}",
                url_origine=documento.url_testo, record_letti=1, record_creati=conteggi["inserite"],
                record_aggiornati=conteggi["aggiornate"])
            scritti.append(percorso)
        except Exception as exc:  # noqa: BLE001
            if posizione == 0:
                raise                   # il corpus generale deve riuscire; quello di uno studio si allinea al giro settimanale
            _LOG.info("Corpus dello studio non aggiornato con la pronuncia riportata (%s): %s", percorso.parent.parent.name,
                      type(exc).__name__)
    return "archivio delle sentenze", scritti[0], str(record["ecli"])


def _riporta_gazzetta(documento: Documento) -> tuple[str, Path, str]:
    from pct.gazzetta.archivio import ArchivioGazzetta

    percorso = percorso_gazzetta()
    if not percorso.is_file():
        raise _NonRiportabile("l'archivio della Gazzetta Ufficiale non è installato")
    with closing(_sola_lettura(percorso)) as conn:
        riga = conn.execute("SELECT id FROM atti WHERE codice_redazionale=? AND serie='SG' ORDER BY data_gu LIMIT 1",
                            (documento.extra["codice_redazionale"],)).fetchone()
    if riga is None:
        raise _NonRiportabile("l'archivio della Gazzetta Ufficiale parte dal 2022 e questo atto è anteriore")
    ArchivioGazzetta(percorso).salva_testo(
        riga["id"], testo=documento.testo, intestazione=str(documento.extra.get("intestazione") or documento.titolo),
        sha256=documento.sha256, url_testo=documento.url_testo, articoli=int(documento.extra.get("articoli_contati") or 0),
        letto_il=documento.letto_il, fonte="ricerca ufficiale su richiesta")
    return "archivio della Gazzetta Ufficiale", percorso, str(riga["id"])


def _riporta_biblioteca(documento: Documento) -> tuple[str, Path, str]:
    from lex.normativa.integrazione_leggi import _rimuovi_documento
    from lex.normativa.normattiva_importer import (
        ArticleRecord, DocumentRecord, ensure_schema, insert_articles_and_chunks, insert_document,
    )
    from lex.ricerca_giuridica.indice_fts import sincronizza_fts

    percorso = percorso_biblioteca()
    if percorso is None or not percorso.is_file():
        raise _NonRiportabile("la biblioteca Normattiva del software non è installata")
    if not documento.articoli:
        raise _NonRiportabile("l'atto non ha articoli leggibili")
    ue = documento.fonte == "eurlex"
    giorno = documento.data.replace("-", "") or f"{documento.anno}0101"
    if ue:
        sigla = "regolamento" if documento.extra["celex"][5] == "R" else "direttiva"
        tipo, vigenza = documento.tipo, "ORIGINALE"
        urn = f"urn:nir:unione.europea:{sigla}:{documento.data or documento.anno};{documento.numero}"
        voce = f"{sigla.upper()}_(UE)_{giorno}_{documento.numero}/ricerca-ufficiale_GUUE_{documento.letto_il[:10]}.xhtml"
        titolo = f"{documento.titolo} — testo pubblicato nella GUUE, non consolidato"
    else:
        tipo, vigenza, urn = str(documento.extra["tipo_ufficiale"]).capitalize(), "VIGENTE", str(documento.extra["urn"])
        voce = (f"{str(documento.extra['tipo_ufficiale']).upper()}_{giorno}_{documento.numero}/"
                f"ricerca-ufficiale_VIGENZA_{documento.extra['vigenza']}.xml")
        titolo = str(documento.extra.get("titolo_atto") or documento.titolo)
    articoli = [ArticleRecord(article_number=str(a.get("intestazione") or f"Art. {a['numero']}"),
                              article_title=a.get("rubrica") or None, article_text=a["testo"], topics=[],
                              relevance_score=5.0) for a in documento.articoli]
    record = DocumentRecord(
        collection_name=COLLEZIONE, zip_path=f"ricerca_ufficiale:{documento.url_testo}", xml_entry=voce, tipo_atto=tipo,
        numero=documento.numero, data_atto=documento.data or None, data_pubblicazione=None, titolo=titolo[:500], urn=urn,
        redazione_id=None, vigenza=vigenza, xml_sha256=documento.sha256, text_content=documento.testo,
        topics=["ricerca_ufficiale"], relevance_score=5.0, is_relevant=True, articles=articoli)
    conn = sqlite3.connect(str(percorso), timeout=60)
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        ensure_schema(conn)
        for riga in conn.execute("SELECT id, xml_sha256 FROM normative_documents WHERE urn=? AND collection_name=?",
                                 (urn, COLLEZIONE)).fetchall():
            if str(riga[1]) == record.xml_sha256:
                return "biblioteca delle norme", percorso, str(riga[0])
            _rimuovi_documento(conn, int(riga[0]))
        ident = insert_document(conn, record, store_full_text=False)
        if ident is None:
            raise _NonRiportabile("la biblioteca ha già un atto con la stessa impronta")
        indice = percorso.parent / "index" / "ricerca_ufficiale_chunks.jsonl"
        try:
            indice.parent.mkdir(parents=True, exist_ok=True)
            flusso = indice.open("a", encoding="utf-8")
        except OSError:
            flusso = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115 - chiuso sotto
        with flusso:
            insert_articles_and_chunks(conn, ident, record, jsonl_file=flusso, max_chunk_chars=1800,
                                       only_relevant_articles=False)
        conn.commit()
        sincronizza_fts(conn)
        conn.commit()
        return "biblioteca delle norme", percorso, str(ident)
    finally:
        conn.close()


# --- lettura dall'archivio locale di ciò che è stato riportato ---------------------------------------------------

def leggi_riportata(riga: dict[str, Any]) -> Documento | None:
    """Il documento riportato, riletto dall'archivio locale in cui è stato importato (None se non c'è più)."""
    percorso, ident, archivio = Path(riga["archivio_percorso"]), riga["archivio_id"], riga["archivio"]
    if not percorso.is_file():
        return None
    testo, articoli = "", []
    try:
        if archivio == "archivio della prassi":
            from pct.prassi.archivio import ArchivioPrassi

            testo = ArchivioPrassi(percorso, sola_lettura=True).testo(ident)
        elif archivio == "archivio della Gazzetta Ufficiale":
            from pct.gazzetta.archivio import ArchivioGazzetta

            from .connettori_norme import _articoli_gu

            testo = str((ArchivioGazzetta(percorso, sola_lettura=True).testo(ident) or {}).get("testo") or "")
            articoli = _articoli_gu(testo)
        elif archivio == "archivio delle sentenze":
            with closing(_sola_lettura(percorso)) as conn:
                r = conn.execute("SELECT testo_integrale FROM sentenze WHERE upper(ecli)=?", (str(ident).upper(),)).fetchone()
            testo = str(r[0] or "") if r else ""
        elif archivio == "biblioteca delle norme":
            with closing(_sola_lettura(percorso)) as conn:
                righe = conn.execute("SELECT article_number, article_title, article_text FROM normative_articles "
                                     "WHERE document_id=? ORDER BY id", (int(ident),)).fetchall()
            articoli = [{"numero": numero_articolo(r[0]), "rubrica": str(r[1] or ""), "intestazione": str(r[0] or ""),
                         "testo": str(r[2] or "")} for r in righe]
            articoli = [a for a in articoli if a["numero"] and a["testo"]]
            testo = "\n\n".join(f"{a['intestazione']} {a['rubrica']}\n{a['testo']}".strip() for a in articoli)
    except (sqlite3.Error, ValueError, OSError) as exc:
        _LOG.info("Fonte riportata non rileggibile dall'archivio locale: %s", type(exc).__name__)
        return None
    if not re.sub(r"\s+", "", testo):
        return None
    return Documento(fonte=riga["fonte"], ente=riga["ente"], titolo=riga["titolo"], tipo=riga["tipo"], numero=riga["numero"],
                     anno=riga["anno"], data=riga["data"], url=riga["url"], url_testo=riga["url_testo"], testo=testo,
                     versione=riga["versione"], articoli=articoli, oggetto=riga["oggetto"], letto_il=riga["letto_il"],
                     extra={"archivio": archivio, "sha256_alla_lettura": riga["sha256"]})


__all__ = ["COLLEZIONE", "annota_senza_esito", "elenco_riportate", "leggi_locale", "leggi_riportata", "presente_in_locale", "riporta", "riportata", "senza_esito_recente"]
