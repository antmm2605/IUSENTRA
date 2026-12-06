from __future__ import annotations

import hashlib
import logging
import os
import re
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any

_log_corpus = logging.getLogger(__name__)


def _secondi_ricerca_sentenze() -> float:
    """Tempo massimo della ricerca a testo pieno nell'archivio delle sentenze (``SENTENZE_RICERCA_SECONDI``, 8 s)."""
    try:
        return max(0.5, float(os.environ.get("SENTENZE_RICERCA_SECONDI", "8")))
    except ValueError:
        return 8.0

SCHEMA_GIURISPRUDENZA_CORPUS = (
    Path(__file__).resolve().parent / "sql" / "20260414_giurisprudenza_corpus.sql"
)


def _clean_spaces(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def _normalize_url(value: Any) -> str:
    text = _clean_spaces(value)
    return text if text.startswith(("http://", "https://")) else ""


def _bool_int(value: Any) -> int:
    return 1 if bool(value) else 0


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _derive_uuid(payload: dict[str, Any]) -> str:
    ecli = _clean_spaces(payload.get("ecli"))
    if ecli:
        return ecli
    provided = _clean_spaces(payload.get("uuid_interno"))
    if provided:
        return provided
    parts = [
        _clean_spaces(payload.get("fonte_codice")),
        _clean_spaces(payload.get("organo_giudicante")),
        _clean_spaces(payload.get("sezione")),
        _clean_spaces(payload.get("numero_sentenza")),
        _clean_spaces(payload.get("anno_sentenza")),
        _clean_spaces(payload.get("data_deposito")),
        _clean_spaces(payload.get("titolo")),
    ]
    stable = "|".join(part for part in parts if part)
    return stable or uuid.uuid4().hex


def _escape_fts_query(value: Any) -> str:
    sanitized = re.sub(r"[^0-9A-Za-zÀ-ÿ]+", " ", _clean_spaces(value))
    words = [token.strip() for token in sanitized.split()]
    cleaned = [token for token in words if token]
    if not cleaned:
        return '""'
    if len(cleaned) == 1:
        return f'"{cleaned[0]}"'
    return " ".join(cleaned[:-1] + [f"{cleaned[-1]}*"])


def _fts_or_query(value: Any) -> str:
    """Query FTS5 in OR: senza stopword e accenti, con prefissi sulla radice (stemming leggero).

    L'indice e' unicode61 sul testo originale, quindi la radice si usa come prefisso della parola
    (``responsabil*`` trova «responsabilita'», «responsabile»). Senza termini utili: query storica.
    """

    termini = _termini_fts(value)
    if not termini:
        return _escape_fts_query(value)
    return " OR ".join(termini)


def _termini_fts(value: Any) -> list[str]:
    """Termini FTS5 della domanda (al massimo 16): radici con prefisso, numeri e parole corte esatte."""

    try:
        from lex.ricerca_giuridica.testo import PAROLE_DOMANDA, STOPWORD, parole, senza_accenti, stem
    except ImportError:  # pragma: no cover - ambienti ridotti
        return []
    termini: list[str] = []
    for parola in parole(_clean_spaces(value)):
        piana = senza_accenti(parola)
        if piana in STOPWORD or piana in PAROLE_DOMANDA or len(piana) < 2:
            continue
        if piana.isdigit() or len(piana) < 4:
            voce = f'"{piana}"'
        else:
            radice = senza_accenti(stem(parola))
            if not piana.startswith(radice):
                radice = piana[: max(4, len(piana) - 2)]
            voce = f'"{radice}"*' if len(radice) >= 3 else f'"{piana}"'
        if voce not in termini:
            termini.append(voce)
    return termini[:16]


def connessione_sola_lettura(db_path: str) -> sqlite3.Connection:
    """Connessione in sola lettura a un archivio della giurisprudenza (nativo o SentenzeWeb).

    Un archivio in modalità WAL in una cartella non scrivibile (montaggio in sola lettura, file di root) non si
    legge con ``mode=ro``: il lettore non può creare il file -shm e ogni interrogazione fallisce con «attempt to
    write a readonly database». In quel caso, senza scrittori in questo processo, si legge l'istantanea immutabile."""
    conn = sqlite3.connect(Path(db_path).as_uri() + "?mode=ro", uri=True, timeout=5)
    try:
        conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
    except sqlite3.OperationalError as exc:
        if "readonly" not in str(exc).lower():
            raise
        conn.close()
        import logging

        logging.getLogger(__name__).warning(
            "Archivio giurisprudenza in WAL non scrivibile (%s): lettura come istantanea immutabile", db_path)
        conn = sqlite3.connect(Path(db_path).as_uri() + "?mode=ro&immutable=1", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    # Con un tempo massimo aperto nel thread (ricerche dell'avvocato) SQLite si interrompe alla scadenza.
    from lex.tempo_ricerca import applica

    return applica(conn)


def derive_corpus_db_path(storage_path: str) -> str:
    target = Path(storage_path)
    stem = target.stem or "giurisprudenza"
    return str(target.with_name(f"{stem}_corpus.db"))



# ---------------------------------------------------------------------------
# Classifica delle ricerche testuali e ricerca per estremi
# ---------------------------------------------------------------------------

_COLONNE_RICERCA = """
    s.id, s.organo_giudicante, s.sezione, s.numero_sentenza, s.anno_sentenza,
    s.data_deposito, s.titolo, s.massima_ufficiale, s.principio_sintetico,
    s.stato_verifica, s.url_pagina_ufficiale, s.url_pdf_ufficiale,
    s.pdf_ufficiale_presente, s.fonte_ufficiale_confermata, s.ecli,
    s.precedente_guida, s.sezioni_unite, s.nomofilattica, s.rilevanza,
    s.tipo_provvedimento, s.relatore, s.data_decisione, s.esito, s.oggetto,
    s.url_html_ufficiale, s.testo_integrale_presente,
    (SELECT codice FROM fonti_giurisprudenza WHERE id=s.fonte_id) AS fonte_codice
"""

_ORDINE_STORICO = """
    CASE s.stato_verifica
        WHEN 'verificata' THEN 3
        WHEN 'parzialmente_verificata' THEN 2
        ELSE 0
    END DESC,
    s.pdf_ufficiale_presente DESC,
    s.fonte_ufficiale_confermata DESC,
    CASE WHEN COALESCE(s.ecli, '') <> '' THEN 1 ELSE 0 END DESC,
    s.precedente_guida DESC,
    s.sezioni_unite DESC,
    s.nomofilattica DESC,
    COALESCE(s.rilevanza, 0) DESC,
    COALESCE(s.data_deposito, '') DESC,
    COALESCE(s.data_pubblicazione, '') DESC,
    COALESCE(s.anno_sentenza, 0) DESC,
    s.id DESC
"""

# Pesi bm25 per colonna (titolo, oggetto, abstract, principio, massima, testo integrale): titoli e
# massime contano piu' del testo integrale, che altrimenti vince per accumulo di termini.
_PESI_BM25 = "3.0, 2.0, 3.0, 2.0, 3.0, 0.5"
# Classifica finale: bm25 relativo al migliore della rosa, copertura dei termini della domanda.
_PESO_BM25 = 0.4
_PESO_COPERTURA = 0.4

# Dispositivo solo processuale: rinvio della trattazione, restituzione degli atti, correzione di
# errore materiale, estinzione del giudizio.
_DISPOSITIVO_PROCESSUALE = re.compile(
    r"^\s*(?:riuniti i giudizi,?\s*)?(?:1\)\s*)?(?:"
    r"rinvia\b|ordina la restituzione|restituisce gli atti|dispone la restituzione"
    r"|dispone (?:che .{0,80})?(?:la )?corre[gz]|corregge\b|dispone la correzione"
    r"|dichiara (?:l'|la )?estin|dichiara estint)",
    re.IGNORECASE,
)
_DOMANDA_PROCESSUALE = re.compile(
    r"\b(?:rinvi|restitu|correzion|errore materiale|estin)", re.IGNORECASE
)

_ECLI_RE = re.compile(r"\bECLI:[A-Z]{2}:[A-Z]+:\d{4}:[0-9A-Z.]+", re.IGNORECASE)
_ESTREMI_RE = re.compile(
    r"(?:\b(?:sent(?:enza|\.)?|ord(?:inanza|\.)?|pronuncia|decisione|cost(?:ituzionale|\.)?|consulta"
    r"|cass(?:azione|\.)?) ?,? ?"
    # Sezione fra organo e numero: «Cass. S.U. n.», «Cass., sez. lav., n.», «Cass. sez. III n.», «Cass. civ. n.».
    r"(?:(?:civ(?:ile|\.)?|pen(?:ale|\.)?|s\. ?u\.|sez(?:ioni|ione|\.)? ?(?:un(?:ite|\.)|lav(?:oro|\.)?|trib(?:utaria|\.)?"
    r"|[ivx]+|\d(?:-\d)?)?\.?) ?,? ?){0,2}"
    r"(?:(?:sent|ord)\. ?)?(?:n\.|nr\.?|numero)? ?)"
    r"(\d{1,6}) ?(?:/| del(?:l'anno)? )((?:19|20)\d{2})\b",
    re.IGNORECASE,
)
_SOLO_ESTREMI_RE = re.compile(r"^ ?(?:n\. ?)?(\d{1,6}) ?/ ?((?:19|20)\d{2}) ?$")
_ATTO_NORMATIVO_PRIMA = re.compile(
    r"(?:\blegge|\bl\.|d\.\s*lgs|d\.\s*l\.|decreto|d\.\s*p\.\s*r|\bdpr|\bart|regolamento|direttiva)\W{0,4}(?:n\.\s*)?$",
    re.IGNORECASE,
)


def estremi_dalla_domanda(value: Any) -> dict[str, Any]:
    """ECLI e coppie (numero, anno) di pronunce citate nella domanda, con l'organo se indicato.

    «sentenza n. 194/2018», «Corte cost. 253/2019», «ord. n. 97 del 2021», «ECLI:IT:COST:2019:253».
    Non sono estremi di pronunce «legge n. 40/2004», «d.lgs. 23/2015», «art. 2/2010».
    """

    testo = _clean_spaces(value)
    ecli = [match.group(0).upper() for match in _ECLI_RE.finditer(testo)]
    coppie: list[tuple[str, int]] = []
    solo = _SOLO_ESTREMI_RE.match(testo)
    if solo:
        coppie.append((str(int(solo.group(1))), int(solo.group(2))))
    for match in _ESTREMI_RE.finditer(testo):
        if _ATTO_NORMATIVO_PRIMA.search(testo[max(0, match.start() - 30):match.start()]):
            continue
        coppia = (str(int(match.group(1))), int(match.group(2)))
        if coppia not in coppie:
            coppie.append(coppia)
    minuscolo = testo.lower()
    organo = ""
    if re.search(r"corte\s+cost|c\.\s*cost|consulta|costituzional|ecli:it:cost", minuscolo):
        organo = "costituzionale"
    elif re.search(r"\bcass", minuscolo):
        organo = "cassazione"
    return {"ecli": ecli, "coppie": coppie, "organo": organo}


def _radici_regex(termini: list[str]) -> list[re.Pattern[str]]:
    regole: list[re.Pattern[str]] = []
    for termine in termini:
        prefisso = termine.endswith("*")
        parola = termine.strip("*").strip('"').lower()
        if not parola:
            continue
        coda = "" if prefisso else r"\b"
        regole.append(re.compile(r"\b" + re.escape(parola) + coda))
    return regole


_SENZA_ACCENTI = str.maketrans(
    "àáâäãèéêëìíîïòóôöõùúûüçÀÁ\u00c2Ä\u00c3ÈÉÊËÌÍÎÏÒÓÔÖÕÙÚÛÜÇ",
    "aaaaaeeeeiiiiooooouuuucaaaaaeeeeiiiiooooouuuuc",
)


def _testo_piano(*valori: Any) -> str:
    """Minuscolo senza accenti (tabella di traduzione: veloce anche su testi lunghi)."""

    return " ".join(str(valore or "") for valore in valori).lower().translate(_SENZA_ACCENTI)


def _copertura(regole: list[re.Pattern[str]], testo: str) -> float:
    if not regole:
        return 0.0
    return sum(1 for regola in regole if regola.search(testo)) / len(regole)


def _e_processuale(row: dict[str, Any]) -> bool:
    dispositivo = _clean_spaces(row.get("esito") or row.get("principio_sintetico"))
    return bool(_DISPOSITIVO_PROCESSUALE.search(dispositivo[:200]))


def _riordina(righe: list[dict[str, Any]], domanda: str, termini: list[str]) -> list[dict[str, Any]]:
    """Classifica: bm25 relativo, copertura dei termini nei campi brevi e nelle massime, sentenze della
    Consulta prima delle ordinanze, pronunce solo processuali in fondo (se la domanda non le cerca)."""

    if not righe:
        return []
    regole = _radici_regex(termini)
    migliore = min((float(row.get("punteggio_bm25") or 0.0) for row in righe), default=0.0)
    penalizza_processuali = not _DOMANDA_PROCESSUALE.search(domanda or "")
    for row in righe:
        bm25 = float(row.get("punteggio_bm25") or 0.0)
        relativo = (bm25 / migliore) if migliore < 0 else 0.0
        testa = _copertura(regole, _testo_piano(row.get("titolo"), row.get("oggetto"), row.get("abstract"), row.get("principio_sintetico")))
        massima = _copertura(regole, _testo_piano(str(row.get("massima_ufficiale") or "")[:6000]))
        punteggio = _PESO_BM25 * relativo + _PESO_COPERTURA * max(testa, massima) + (1 - _PESO_BM25 - _PESO_COPERTURA) * (testa + massima) / 2
        consulta = "costituzional" in str(row.get("organo_giudicante") or "").lower()
        if consulta and str(row.get("tipo_provvedimento") or "") == "sentenza":
            punteggio += 0.08
        if penalizza_processuali and _e_processuale(row):
            punteggio -= 0.3
        if str(row.get("stato_verifica") or "") == "verificata":
            punteggio += 0.01
        row["_punteggio"] = punteggio
    ordinate = sorted(righe, key=lambda row: (-row["_punteggio"], float(row.get("punteggio_bm25") or 0.0)))
    for row in ordinate:
        row.pop("_punteggio", None)
        row.pop("abstract", None)
    return ordinate


_ARTICOLO_NORMA = re.compile(
    r"\bart(?:icol[oi]|t?\.)?\s*(\d+(?:\s*[-]?\s*(?:bis|ter|quater|quinquies|sexies|septies|octies|novies|decies))?)",
    re.IGNORECASE,
)
_COMMA_NORMA = re.compile(r"\bcomm[ai]\s*(\d+(?:\s*[-]?\s*(?:bis|ter|quater))?)", re.IGNORECASE)


def _norma_da_testo(testo: Any) -> dict[str, str]:
    """«art. 2043 c.c.» → articolo 2043, sigla «c.c.»; senza articolo la sigla è il testo."""
    pulito = _clean_spaces(testo)
    articolo = _ARTICOLO_NORMA.search(pulito)
    if not articolo:
        return {"sigla": pulito, "testo_riferimento": pulito}
    comma = _COMMA_NORMA.search(pulito)
    resto = pulito[articolo.end():]
    if comma and comma.start() >= articolo.end():
        resto = pulito[comma.end():]
    sigla = _clean_spaces(re.sub(r"^[\s,;]+", "", resto)) or pulito
    return {
        "articolo": re.sub(r"\s+|-", "", articolo.group(1)).lower(),
        "comma": re.sub(r"\s+|-", "", comma.group(1)).lower() if comma else "",
        "sigla": sigla,
        "testo_riferimento": pulito,
    }

class GestioneCorpusGiurisprudenza:
    def __init__(self, db_path: str, schema_path: Path | None = None, *, read_only: bool = False):
        self.read_only = bool(read_only)
        self.db_path = str(Path(db_path).resolve(strict=True)) if self.read_only else str(db_path)
        self.schema_path = Path(schema_path or SCHEMA_GIURISPRUDENZA_CORPUS)
        if not self.read_only:
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
            self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        if getattr(self, "read_only", False):
            return connessione_sola_lettura(self.db_path)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        return conn

    def _ensure_schema(self) -> None:
        schema_sql = self.schema_path.read_text(encoding="utf-8")
        with self._connect() as conn:
            conn.executescript(schema_sql)
            conn.commit()

    def storage_stats(self) -> dict[str, Any]:
        tables = (
            "fonti_giurisprudenza",
            "sentenze",
            "documenti_sentenza",
            "massime",
            "principi_diritto",
            "norme",
            "sentenza_norme",
            "sentenza_precedenti",
            "verifiche_fonti",
        )
        counts: dict[str, int] = {}
        with self._connect() as conn:
            for table_name in tables:
                counts[table_name] = int(
                    conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
                )
        counts["db_path"] = self.db_path
        return counts

    def _upsert_fonte(self, conn: sqlite3.Connection, payload: dict[str, Any]) -> int:
        codice = _clean_spaces(payload.get("codice") or payload.get("fonte_codice") or "manuale_interno")
        current = conn.execute(
            "SELECT id FROM fonti_giurisprudenza WHERE codice = ?",
            (codice,),
        ).fetchone()
        values = (
            codice,
            _clean_spaces(payload.get("nome") or payload.get("fonte_nome") or codice.replace("_", " ").title()),
            _clean_spaces(payload.get("tipo_fonte") or "altra"),
            _clean_spaces(payload.get("ente")),
            _normalize_url(payload.get("url_home")),
            _normalize_url(payload.get("url_ricerca")),
            _normalize_url(payload.get("url_feed")),
            _clean_spaces(payload.get("paese") or "IT"),
            _bool_int(payload.get("attiva", True)),
            _clean_spaces(payload.get("note")),
        )
        if current:
            conn.execute(
                """
                UPDATE fonti_giurisprudenza
                SET nome = ?, tipo_fonte = ?, ente = ?, url_home = ?, url_ricerca = ?,
                    url_feed = ?, paese = ?, attiva = ?, note = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                values[1:] + (int(current["id"]),),
            )
            return int(current["id"])
        cursor = conn.execute(
            """
            INSERT INTO fonti_giurisprudenza (
                codice, nome, tipo_fonte, ente, url_home, url_ricerca, url_feed,
                paese, attiva, note
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            values,
        )
        return int(cursor.lastrowid)

    def salva_sentenza(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._connect() as conn:
            sentenza_id, _stato = self._salva_in_connessione(conn, payload)
            conn.commit()
        return self.get_sentenza(sentenza_id) or {}

    def salva_sentenze_blocco(
        self,
        payloads: list[dict[str, Any]],
        *,
        salta_invariate: bool = True,
        chiave_naturale: bool = False,
    ) -> dict[str, int]:
        """Scrive molte sentenze in una sola transazione (import massivi).

        Idempotente: la chiave e' ``uuid_interno``/ECLI; con ``chiave_naturale`` si riconosce anche una
        riga gia' presente dello stesso organo con lo stesso numero e anno (es. importata dal vecchio
        sincronizzatore). Con ``salta_invariate`` le righe con lo stesso ``hash_contenuto`` non si toccano.
        """

        conteggi = {"inserite": 0, "aggiornate": 0, "invariate": 0}
        if not payloads:
            return conteggi
        fonti: dict[str, int] = {}
        with self._connect() as conn:
            try:
                for payload in payloads:
                    _id, stato = self._salva_in_connessione(
                        conn,
                        payload,
                        fonti=fonti,
                        salta_invariate=salta_invariate,
                        chiave_naturale=chiave_naturale,
                    )
                    conteggi[stato] += 1
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return conteggi

    def ottimizza_fts(self) -> None:
        """Compatta l'indice FTS dopo un import massivo (facoltativo, idempotente)."""

        with self._connect() as conn:
            conn.execute("INSERT INTO sentenze_fts(sentenze_fts) VALUES ('optimize')")
            conn.commit()
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def registra_importazione(
        self,
        *,
        fonte_codice: str,
        tipo_importazione: str,
        stato: str,
        query_origine: str = "",
        url_origine: str = "",
        file_origine: str = "",
        record_letti: int = 0,
        record_creati: int = 0,
        record_aggiornati: int = 0,
        record_scartati: int = 0,
        log_errore: str = "",
    ) -> None:
        with self._connect() as conn:
            row = conn.execute("SELECT id FROM fonti_giurisprudenza WHERE codice = ?", (fonte_codice,)).fetchone()
            conn.execute(
                """
                INSERT INTO importazioni_giurisprudenza (
                    fonte_id, tipo_importazione, stato, query_origine, url_origine, file_origine,
                    record_letti, record_creati, record_aggiornati, record_scartati, log_errore, finished_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """,
                (
                    int(row["id"]) if row else None,
                    tipo_importazione,
                    stato,
                    query_origine,
                    url_origine,
                    file_origine,
                    int(record_letti),
                    int(record_creati),
                    int(record_aggiornati),
                    int(record_scartati),
                    log_errore,
                ),
            )
            conn.commit()

    def _salva_in_connessione(
        self,
        conn: sqlite3.Connection,
        payload: dict[str, Any],
        *,
        fonti: dict[str, int] | None = None,
        salta_invariate: bool = False,
        chiave_naturale: bool = False,
    ) -> tuple[int, str]:
        normalized = dict(payload or {})
        from lex.evidence_scope import is_private_evidence

        if (is_private_evidence(normalized)
                or is_private_evidence(normalized.get("metadata"))
                or normalized.get("shared_catalog_eligible") is False
                or (normalized.get("metadata") or {}).get("shared_catalog_eligible") is False):
            raise ValueError("Documento privato: conservarlo nel fascicolo, non nel corpus giurisprudenziale.")
        normalized["uuid_interno"] = _derive_uuid(normalized)
        fonte_payload = dict(normalized.get("fonte") or {})
        codice_fonte = _clean_spaces(fonte_payload.get("codice") or normalized.get("fonte_codice") or "manuale_interno")
        if fonti is not None and codice_fonte in fonti:
            fonte_id = fonti[codice_fonte]
        else:
            fonte_id = self._upsert_fonte(
                conn,
                {
                    "codice": fonte_payload.get("codice") or normalized.get("fonte_codice"),
                    "nome": fonte_payload.get("nome") or normalized.get("fonte_nome"),
                    "tipo_fonte": fonte_payload.get("tipo_fonte") or normalized.get("tipo_fonte") or "altra",
                    "ente": fonte_payload.get("ente") or normalized.get("organo_giudicante"),
                    "url_home": fonte_payload.get("url_home") or normalized.get("url_pagina_ufficiale"),
                    "url_ricerca": fonte_payload.get("url_ricerca"),
                    "url_feed": fonte_payload.get("url_feed"),
                    "paese": fonte_payload.get("paese") or "IT",
                    "attiva": fonte_payload.get("attiva", True),
                    "note": fonte_payload.get("note"),
                },
            )
            if fonti is not None:
                fonti[codice_fonte] = fonte_id
        ecli = _clean_spaces(normalized.get("ecli")) or None
        current = conn.execute(
            "SELECT id, hash_contenuto, fonte_id FROM sentenze WHERE uuid_interno = ?",
            (normalized["uuid_interno"],),
        ).fetchone()
        if not current and ecli:
            current = conn.execute(
                "SELECT id, hash_contenuto, fonte_id FROM sentenze WHERE ecli = ?",
                (ecli,),
            ).fetchone()
        numero = _clean_spaces(normalized.get("numero_sentenza"))
        if not numero:
            numero = _clean_spaces(normalized.get("numero_provvedimento"))
        anno = _to_int(normalized.get("anno_sentenza"))
        if not anno and "/" in numero:
            tail = numero.split("/")[-1].strip()
            anno = _to_int(tail if len(tail) == 4 else f"20{tail}", 0)
        organo = _clean_spaces(normalized.get("organo_giudicante")) or "Organo non indicato"
        if not current and chiave_naturale and numero and anno:
            current = conn.execute(
                """
                SELECT id, hash_contenuto, fonte_id FROM sentenze
                WHERE organo_giudicante = ? AND anno_sentenza = ? AND numero_sentenza IN (?, ?)
                ORDER BY id LIMIT 1
                """,
                (organo, anno, numero, f"{numero}/{anno}"),
            ).fetchone()
        hash_nuovo = _clean_spaces(normalized.get("hash_contenuto"))
        if (
            current
            and salta_invariate
            and hash_nuovo
            and _clean_spaces(current["hash_contenuto"]) == hash_nuovo
            and int(current["fonte_id"] or 0) == fonte_id
        ):
            return int(current["id"]), "invariate"
        base_values = (
            fonte_id,
            normalized["uuid_interno"],
            ecli,
            numero,
            anno or None,
            _clean_spaces(normalized.get("numero_ruolo")),
            _clean_spaces(normalized.get("numero_registro")),
            organo,
            _clean_spaces(normalized.get("sezione")),
            _clean_spaces(normalized.get("collegio")),
            _clean_spaces(normalized.get("relatore")),
            _clean_spaces(normalized.get("presidente")),
            _clean_spaces(normalized.get("data_decisione")),
            _clean_spaces(normalized.get("data_deposito")),
            _clean_spaces(normalized.get("data_pubblicazione")),
            _clean_spaces(normalized.get("area_diritto")),
            _clean_spaces(normalized.get("materia_principale")),
            _clean_spaces(normalized.get("sottomateria_principale")),
            _clean_spaces(normalized.get("rito")),
            _clean_spaces(normalized.get("grado_giudizio")),
            _clean_spaces(normalized.get("tipo_provvedimento") or "provvedimento"),
            _clean_spaces(normalized.get("titolo")),
            _clean_spaces(normalized.get("oggetto")),
            _clean_spaces(normalized.get("abstract")),
            _clean_spaces(normalized.get("principio_sintetico")),
            _clean_spaces(normalized.get("massima_ufficiale")),
            _clean_spaces(normalized.get("testo_integrale")),
            _clean_spaces(normalized.get("esito")),
            _clean_spaces(normalized.get("orientamento") or "non_classificato"),
            _to_int(normalized.get("rilevanza"), 0),
            _bool_int(normalized.get("precedente_guida")),
            _bool_int(normalized.get("sezioni_unite")),
            _bool_int(normalized.get("nomofilattica")),
            _clean_spaces(normalized.get("stato_verifica") or "da_verificare"),
            _bool_int(normalized.get("fonte_ufficiale_confermata")),
            _bool_int(normalized.get("pdf_ufficiale_presente")),
            _bool_int(normalized.get("testo_integrale_presente") or normalized.get("testo_integrale")),
            _normalize_url(normalized.get("url_pagina_ufficiale")),
            _normalize_url(normalized.get("url_pdf_ufficiale")),
            _normalize_url(normalized.get("url_html_ufficiale")),
            _clean_spaces(normalized.get("hash_contenuto")),
            _clean_spaces(normalized.get("hash_pdf")),
        )
        if current:
            sentenza_id = int(current["id"])
            conn.execute(
                """
                UPDATE sentenze
                SET fonte_id = ?, uuid_interno = ?, ecli = ?, numero_sentenza = ?, anno_sentenza = ?,
                    numero_ruolo = ?, numero_registro = ?, organo_giudicante = ?, sezione = ?, collegio = ?,
                    relatore = ?, presidente = ?, data_decisione = ?, data_deposito = ?, data_pubblicazione = ?,
                    area_diritto = ?, materia_principale = ?, sottomateria_principale = ?, rito = ?, grado_giudizio = ?,
                    tipo_provvedimento = ?, titolo = ?, oggetto = ?, abstract = ?, principio_sintetico = ?,
                    massima_ufficiale = ?, testo_integrale = ?, esito = ?, orientamento = ?, rilevanza = ?,
                    precedente_guida = ?, sezioni_unite = ?, nomofilattica = ?, stato_verifica = ?,
                    fonte_ufficiale_confermata = ?, pdf_ufficiale_presente = ?, testo_integrale_presente = ?,
                    url_pagina_ufficiale = ?, url_pdf_ufficiale = ?, url_html_ufficiale = ?, hash_contenuto = ?,
                    hash_pdf = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                base_values + (sentenza_id,),
            )
        else:
            cursor = conn.execute(
                """
                INSERT INTO sentenze (
                    fonte_id, uuid_interno, ecli, numero_sentenza, anno_sentenza, numero_ruolo, numero_registro,
                    organo_giudicante, sezione, collegio, relatore, presidente, data_decisione, data_deposito,
                    data_pubblicazione, area_diritto, materia_principale, sottomateria_principale, rito,
                    grado_giudizio, tipo_provvedimento, titolo, oggetto, abstract, principio_sintetico,
                    massima_ufficiale, testo_integrale, esito, orientamento, rilevanza, precedente_guida,
                    sezioni_unite, nomofilattica, stato_verifica, fonte_ufficiale_confermata,
                    pdf_ufficiale_presente, testo_integrale_presente, url_pagina_ufficiale, url_pdf_ufficiale,
                    url_html_ufficiale, hash_contenuto, hash_pdf
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                base_values,
            )
            sentenza_id = int(cursor.lastrowid)
        self._replace_documenti(conn, sentenza_id, normalized.get("documenti") or [])
        self._replace_massime(conn, sentenza_id, normalized.get("massime") or [])
        self._replace_principi(conn, sentenza_id, normalized.get("principi_diritto") or [])
        self._replace_norme(conn, sentenza_id, normalized.get("norme") or [])
        self._replace_precedenti(conn, sentenza_id, normalized.get("precedenti") or [])
        self._replace_verifiche(conn, sentenza_id, fonte_id, normalized.get("verifiche") or [])
        return sentenza_id, ("aggiornate" if current else "inserite")

    def _replace_documenti(self, conn: sqlite3.Connection, sentenza_id: int, rows: list[Any]) -> None:
        public = conn.execute("""SELECT 1 FROM sentenze s JOIN fonti_giurisprudenza f ON f.id=s.fonte_id
            WHERE s.id=? AND f.codice='cassazione_sentenzeweb'""", (sentenza_id,)).fetchone() is not None
        if not public:
            conn.execute("DELETE FROM documenti_sentenza WHERE sentenza_id = ?", (sentenza_id,))
        for row in rows:
            item = {"titolo": row} if isinstance(row, str) else dict(row or {})
            if public:
                existing = conn.execute("""SELECT id,testo_estratto FROM documenti_sentenza
                    WHERE sentenza_id=? AND url_origine=? AND sha256=?""",
                    (sentenza_id, _normalize_url(item.get("url_origine")), _clean_spaces(item.get("sha256")))).fetchone()
                if existing is not None:
                    if existing["testo_estratto"] != _clean_spaces(item.get("testo_estratto")):
                        raise ValueError("Stored public variant differs under the same source digest")
                    conn.execute("UPDATE documenti_sentenza SET valido=?,titolo=? WHERE id=?",
                        (_bool_int(item.get("valido", True)), _clean_spaces(item.get("titolo")), existing["id"]))
                    continue
            conn.execute(
                """
                INSERT INTO documenti_sentenza (
                    sentenza_id, tipo_documento, titolo, nome_file, mime_type, url_origine, path_locale,
                    dimensione_bytes, sha256, testo_estratto, testo_estratto_chars, pages, lingua,
                    ufficiale, scaricato, valido
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sentenza_id,
                    _clean_spaces(item.get("tipo_documento") or "altro"),
                    _clean_spaces(item.get("titolo")),
                    _clean_spaces(item.get("nome_file")),
                    _clean_spaces(item.get("mime_type")),
                    _normalize_url(item.get("url_origine")),
                    _clean_spaces(item.get("path_locale")),
                    _to_int(item.get("dimensione_bytes"), 0) or None,
                    _clean_spaces(item.get("sha256")),
                    _clean_spaces(item.get("testo_estratto")),
                    _to_int(item.get("testo_estratto_chars"), 0),
                    _to_int(item.get("pages"), 0) or None,
                    _clean_spaces(item.get("lingua") or "it"),
                    _bool_int(item.get("ufficiale", True)),
                    _bool_int(item.get("scaricato")),
                    _bool_int(item.get("valido", True)),
                ),
            )

    def _replace_massime(self, conn: sqlite3.Connection, sentenza_id: int, rows: list[Any]) -> None:
        conn.execute("DELETE FROM massime WHERE sentenza_id = ?", (sentenza_id,))
        for index, row in enumerate(rows):
            item = {"testo": row} if isinstance(row, str) else dict(row or {})
            testo = _clean_spaces(item.get("testo"))
            if not testo:
                continue
            conn.execute(
                """
                INSERT INTO massime (
                    sentenza_id, testo, sintetica, ufficiale, fonte_massima, numero_massima, anno_massima,
                    stato_verifica, principale
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sentenza_id,
                    testo,
                    _clean_spaces(item.get("sintetica")),
                    _bool_int(item.get("ufficiale")),
                    _clean_spaces(item.get("fonte_massima")),
                    _clean_spaces(item.get("numero_massima")),
                    _to_int(item.get("anno_massima"), 0) or None,
                    _clean_spaces(item.get("stato_verifica") or "da_verificare"),
                    _bool_int(item.get("principale", index == 0)),
                ),
            )

    def _replace_principi(self, conn: sqlite3.Connection, sentenza_id: int, rows: list[Any]) -> None:
        conn.execute("DELETE FROM principi_diritto WHERE sentenza_id = ?", (sentenza_id,))
        for index, row in enumerate(rows):
            item = {"testo": row} if isinstance(row, str) else dict(row or {})
            testo = _clean_spaces(item.get("testo"))
            if not testo:
                continue
            conn.execute(
                """
                INSERT INTO principi_diritto (
                    sentenza_id, testo, formulazione_breve, ufficiale, estratto_da_testo,
                    livello_affidabilita, tema, sotto_tema, favorevole_tesi_attorea,
                    favorevole_tesi_convenuta, principale
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sentenza_id,
                    testo,
                    _clean_spaces(item.get("formulazione_breve")),
                    _bool_int(item.get("ufficiale")),
                    _bool_int(item.get("estratto_da_testo")),
                    max(0, min(_to_int(item.get("livello_affidabilita"), 50), 100)),
                    _clean_spaces(item.get("tema")),
                    _clean_spaces(item.get("sotto_tema")),
                    _to_int(item.get("favorevole_tesi_attorea"), 0) if item.get("favorevole_tesi_attorea") is not None else None,
                    _to_int(item.get("favorevole_tesi_convenuta"), 0) if item.get("favorevole_tesi_convenuta") is not None else None,
                    _bool_int(item.get("principale", index == 0)),
                ),
            )

    def _replace_norme(self, conn: sqlite3.Connection, sentenza_id: int, rows: list[Any]) -> None:
        conn.execute("DELETE FROM sentenza_norme WHERE sentenza_id = ?", (sentenza_id,))
        for row in rows:
            item = {"testo_riferimento": row} if isinstance(row, str) else dict(row or {})
            if not _clean_spaces(item.get("sigla")) and not _clean_spaces(item.get("articolo")):
                # Riferimento scritto a mano («art. 2043 c.c.»): articolo, comma e atto
                # separati, altrimenti riferimenti diversi finivano sulla stessa norma.
                item = {**_norma_da_testo(item.get("testo_riferimento") or item.get("riferimento") or ""), **{k: v for k, v in item.items() if v}}
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO norme (
                    tipo_norma, sigla, articolo, comma, lettera, rubrica, testo_riferimento,
                    ecli_normativo, url_ufficiale
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    _clean_spaces(item.get("tipo_norma") or "norma"),
                    _clean_spaces(item.get("sigla")),
                    _clean_spaces(item.get("articolo")),
                    _clean_spaces(item.get("comma")),
                    _clean_spaces(item.get("lettera")),
                    _clean_spaces(item.get("rubrica")),
                    _clean_spaces(item.get("testo_riferimento") or item.get("riferimento") or item.get("sigla")),
                    _clean_spaces(item.get("ecli_normativo")),
                    _normalize_url(item.get("url_ufficiale")),
                ),
            )
            # Con INSERT OR IGNORE lastrowid resta quello dell'inserimento precedente:
            # vale solo se la riga è stata davvero inserita.
            if cursor.rowcount and cursor.lastrowid:
                norma_id = int(cursor.lastrowid)
            else:
                norma_id = int(
                    conn.execute(
                        """
                        SELECT id FROM norme
                        WHERE COALESCE(tipo_norma, '') = ?
                          AND COALESCE(sigla, '') = ?
                          AND COALESCE(articolo, '') = ?
                          AND COALESCE(comma, '') = ?
                          AND COALESCE(lettera, '') = ?
                        """,
                        (
                            _clean_spaces(item.get("tipo_norma") or "norma"),
                            _clean_spaces(item.get("sigla")),
                            _clean_spaces(item.get("articolo")),
                            _clean_spaces(item.get("comma")),
                            _clean_spaces(item.get("lettera")),
                        ),
                    ).fetchone()["id"]
                )
            conn.execute(
                """
                INSERT OR IGNORE INTO sentenza_norme (
                    sentenza_id, norma_id, tipo_richiamo, primaria, note
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    sentenza_id,
                    norma_id,
                    _clean_spaces(item.get("tipo_richiamo") or "citata"),
                    _bool_int(item.get("primaria")),
                    _clean_spaces(item.get("note")),
                ),
            )

    def _replace_precedenti(self, conn: sqlite3.Connection, sentenza_id: int, rows: list[Any]) -> None:
        conn.execute("DELETE FROM sentenza_precedenti WHERE sentenza_id = ?", (sentenza_id,))
        for row in rows:
            item = {"riferimento_testuale": row} if isinstance(row, str) else dict(row or {})
            riferimento = _clean_spaces(item.get("riferimento_testuale") or item.get("riferimento"))
            if not riferimento:
                continue
            conn.execute(
                """
                INSERT INTO sentenza_precedenti (
                    sentenza_id, riferimento_testuale, organo_giudicante, sezione, numero_sentenza,
                    anno_sentenza, data_sentenza, ecli, tipo_relazione, verificata
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sentenza_id,
                    riferimento,
                    _clean_spaces(item.get("organo_giudicante")),
                    _clean_spaces(item.get("sezione")),
                    _clean_spaces(item.get("numero_sentenza")),
                    _to_int(item.get("anno_sentenza"), 0) or None,
                    _clean_spaces(item.get("data_sentenza")),
                    _clean_spaces(item.get("ecli")),
                    _clean_spaces(item.get("tipo_relazione") or "citata"),
                    _bool_int(item.get("verificata")),
                ),
            )

    def _replace_verifiche(
        self,
        conn: sqlite3.Connection,
        sentenza_id: int,
        fonte_id: int,
        rows: list[Any],
    ) -> None:
        conn.execute("DELETE FROM verifiche_fonti WHERE sentenza_id = ?", (sentenza_id,))
        for row in rows:
            item = {"tipo_verifica": row} if isinstance(row, str) else dict(row or {})
            tipo = _clean_spaces(item.get("tipo_verifica"))
            if not tipo:
                continue
            conn.execute(
                """
                INSERT INTO verifiche_fonti (
                    sentenza_id, fonte_id, tipo_verifica, esito, dettaglio, checked_at, checked_by
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sentenza_id,
                    fonte_id,
                    tipo,
                    _clean_spaces(item.get("esito") or "warning"),
                    _clean_spaces(item.get("dettaglio")),
                    _clean_spaces(item.get("checked_at")),
                    _clean_spaces(item.get("checked_by") or "system"),
                ),
            )

    def get_sentenza(self, sentenza_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT s.*, f.codice AS fonte_codice, f.nome AS fonte_nome, f.tipo_fonte, f.url_home
                FROM sentenze s
                JOIN fonti_giurisprudenza f ON f.id = s.fonte_id
                WHERE s.id = ?
                """,
                (int(sentenza_id),),
            ).fetchone()
            if not row:
                return None
            record = dict(row)
            record["documenti"] = [dict(item) for item in conn.execute(
                "SELECT * FROM documenti_sentenza WHERE sentenza_id = ? ORDER BY id",
                (int(sentenza_id),),
            ).fetchall()]
            record["massime"] = [dict(item) for item in conn.execute(
                "SELECT * FROM massime WHERE sentenza_id = ? ORDER BY principale DESC, id",
                (int(sentenza_id),),
            ).fetchall()]
            record["principi_diritto"] = [dict(item) for item in conn.execute(
                "SELECT * FROM principi_diritto WHERE sentenza_id = ? ORDER BY principale DESC, id",
                (int(sentenza_id),),
            ).fetchall()]
            record["norme"] = [dict(item) for item in conn.execute(
                """
                SELECT n.*, sn.tipo_richiamo, sn.primaria, sn.note
                FROM sentenza_norme sn
                JOIN norme n ON n.id = sn.norma_id
                WHERE sn.sentenza_id = ?
                ORDER BY sn.primaria DESC, sn.id
                """,
                (int(sentenza_id),),
            ).fetchall()]
            record["precedenti"] = [dict(item) for item in conn.execute(
                "SELECT * FROM sentenza_precedenti WHERE sentenza_id = ? ORDER BY id",
                (int(sentenza_id),),
            ).fetchall()]
            record["verifiche"] = [dict(item) for item in conn.execute(
                "SELECT * FROM verifiche_fonti WHERE sentenza_id = ? ORDER BY id",
                (int(sentenza_id),),
            ).fetchall()]
            return record

    def append_public_transcription(self, sentenza_id, *, identity, text, source_url, text_sha256, source_html, promote_active=False):
        """Append identity-checked public transcription without replacing original IDs."""
        from pct.sentenzeweb_corpus import body_available
        from pct.sentenzeweb_recovery import alternative_url, parse_alternative

        raw = str(text or "")
        if source_url != alternative_url(identity) or hashlib.sha256(raw.encode()).hexdigest() != text_sha256:
            raise ValueError("Transcription source or digest differs")
        if not body_available(raw):
            raise ValueError("A source notice is not a decision transcription")
        verified = parse_alternative(source_html, identity=identity, source_url=source_url)
        if verified["text"] != raw:
            raise ValueError("Transcription differs from preserved source HTML")
        stored = _clean_spaces(raw)
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            parent = connection.execute(
                "SELECT s.*,f.codice AS fonte_codice FROM sentenze s JOIN fonti_giurisprudenza f ON f.id=s.fonte_id WHERE s.id=?",
                (int(sentenza_id),),
            ).fetchone()
            if parent is None or parent["fonte_codice"] != "cassazione_sentenzeweb":
                raise ValueError("Not a shared public decision")
            for name in ("organo_giudicante", "sezione", "numero_sentenza", "anno_sentenza", "data_deposito"):
                if str(parent[name] or "") != str(identity.get(name) or ""):
                    raise ValueError("Transcription belongs to another decision")
            source_id = str(parent["uuid_interno"]).removeprefix("sentenzeweb:")
            receipt = connection.execute(
                """SELECT r.source_version FROM sentenzeweb_receipts r
                JOIN sentenzeweb_aliases a ON a.source_id=r.source_id
                WHERE r.source_id=? AND a.native_uuid=?""", (source_id, parent["uuid_interno"])
            ).fetchone()
            if receipt is None:
                raise ValueError("Official identity receipt is missing")
            connection.execute("""CREATE TABLE IF NOT EXISTS sentenzeweb_recovery_receipts (
                source_id TEXT NOT NULL REFERENCES sentenzeweb_receipts(source_id) ON DELETE RESTRICT,
                source_version INTEGER NOT NULL, provider TEXT NOT NULL,
                native_id INTEGER NOT NULL REFERENCES sentenze(id) ON DELETE RESTRICT,
                source_url TEXT NOT NULL, html_sha256 TEXT NOT NULL, text_sha256 TEXT NOT NULL,
                html_path TEXT NOT NULL, text_path TEXT NOT NULL,
                acquired_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(source_id,provider,html_sha256,text_sha256))""")
            originals = Path(self.db_path).resolve().parent / "recuperi"
            originals.mkdir(mode=0o755, exist_ok=True)
            if originals.is_symlink():
                raise ValueError("Unexpected original recovery directory")
            for digest, suffix, data in (
                (verified["html_sha256"], ".html", source_html),
                (text_sha256, ".txt", raw.encode()),
            ):
                artifact = originals / (digest + suffix)
                if artifact.is_symlink():
                    raise ValueError("Unexpected recovery artifact link")
                try:
                    with artifact.open("xb") as handle:
                        os.chmod(artifact, 0o644)
                        handle.write(data)
                        handle.flush()
                        os.fsync(handle.fileno())
                except FileExistsError:
                    pass
                if hashlib.sha256(artifact.read_bytes()).hexdigest() != digest:
                    raise ValueError("Preserved recovery original differs")
            relative_text = "recuperi/" + text_sha256 + ".txt"
            existing = connection.execute(
                "SELECT id,testo_estratto FROM documenti_sentenza WHERE sentenza_id=? AND url_origine=? AND sha256=?",
                (int(sentenza_id), source_url, text_sha256),
            ).fetchone()
            if existing is not None:
                if existing["testo_estratto"] != stored:
                    raise ValueError("Stored transcription differs under the same digest")
                document_id = existing["id"]
            else:
                cursor = connection.execute(
                    """INSERT INTO documenti_sentenza
                    (sentenza_id,tipo_documento,titolo,mime_type,url_origine,path_locale,dimensione_bytes,sha256,
                     testo_estratto,testo_estratto_chars,ufficiale,scaricato,valido)
                    VALUES(?, 'testo_plain', ?, 'text/plain', ?, ?, ?, ?, ?, ?, 0, 1, 1)""",
                    (int(sentenza_id), "Trascrizione MisterLex — fonte non ufficiale", source_url, relative_text,
                     len(raw.encode()), text_sha256, stored, len(raw)),
                )
                document_id = cursor.lastrowid
            connection.execute(
                """INSERT OR IGNORE INTO sentenzeweb_recovery_receipts
                (source_id,source_version,provider,native_id,source_url,html_sha256,text_sha256,html_path,text_path)
                VALUES(?,?,'misterlex',?,?,?,?,?,?)""",
                (source_id, int(receipt["source_version"]), int(sentenza_id), source_url,
                 verified["html_sha256"], text_sha256, "recuperi/" + verified["html_sha256"] + ".html", relative_text),
            )
            promoted = bool(promote_active and not body_available(parent["testo_integrale"]))
            if promoted:
                connection.execute(
                    """UPDATE sentenze SET testo_integrale=?,testo_integrale_presente=1,
                    hash_contenuto=?,updated_at=CURRENT_TIMESTAMP WHERE id=?""",
                    (stored, hashlib.sha256(stored.encode()).hexdigest(), int(sentenza_id)),
                )
            return {"document_id": int(document_id), "inserted": existing is None,
                    "active_text_updated": promoted, "official": False, "professional_approval": False,
                    "html_sha256": verified["html_sha256"], "text_sha256": text_sha256}

    def cerca_sentenze(
        self,
        *,
        q: str = "",
        organo_giudicante: str = "",
        materia_principale: str = "",
        stato_verifica: str = "",
        solo_con_pdf: bool = False,
        limit: int = 20,
        semantica: bool | None = None,
        solo_contenuto: bool = False,
        fonte_codice: str = "",
    ) -> list[dict[str, Any]]:
        import os
        domanda_esatta = _clean_spaces(q)
        solo_estremi = bool(
            _SOLO_ESTREMI_RE.fullmatch(domanda_esatta)
            or _ECLI_RE.fullmatch(domanda_esatta)
        )
        if solo_estremi:
            semantica = False
        if semantica is None:
            semantica = os.getenv("LEX_GIURISPRUDENZA_SEMANTICA", "0") == "1"
        if semantica and _clean_spaces(q):
            try:
                return self.cerca_sentenze_ibrida(q=q, organo_giudicante=organo_giudicante,
                    materia_principale=materia_principale, stato_verifica=stato_verifica,
                    solo_con_pdf=solo_con_pdf, limit=limit, solo_contenuto=solo_contenuto, fonte_codice=fonte_codice)
            except Exception:
                import logging
                logging.getLogger(__name__).warning("Indice sentenze non disponibile: ricerca testuale", exc_info=True)
        filtri = ""
        filtri_params: list[Any] = []
        if _clean_spaces(fonte_codice):
            filtri += " AND s.fonte_id IN (SELECT id FROM fonti_giurisprudenza WHERE codice=?)"
            filtri_params.append(_clean_spaces(fonte_codice))
        if _clean_spaces(organo_giudicante):
            filtri += " AND s.organo_giudicante = ?"
            filtri_params.append(_clean_spaces(organo_giudicante))
        if _clean_spaces(materia_principale):
            filtri += " AND s.materia_principale = ?"
            filtri_params.append(_clean_spaces(materia_principale))
        if _clean_spaces(stato_verifica):
            filtri += " AND s.stato_verifica = ?"
            filtri_params.append(_clean_spaces(stato_verifica))
        if solo_con_pdf:
            filtri += " AND s.pdf_ufficiale_presente = 1"
        if solo_contenuto:
            filtri += " AND NOT EXISTS (SELECT 1 FROM fonti_giurisprudenza f WHERE f.id=s.fonte_id AND f.codice='openga' AND COALESCE(s.testo_integrale_presente,0)=0)"
        limite = max(1, int(limit))
        domanda = _clean_spaces(q)
        with self._connect() as conn:
            if not domanda:
                sql = f"SELECT {_COLONNE_RICERCA} FROM sentenze s WHERE 1 = 1 {filtri} ORDER BY {_ORDINE_STORICO} LIMIT ?"
                return [dict(row) for row in conn.execute(sql, (*filtri_params, limite)).fetchall()]
            per_estremi = self._righe_per_estremi(conn, domanda, filtri, filtri_params)
            # Un identificativo completo non e una ricerca tematica: nessun
            # risultato di altri anni e nessuna scansione FTS o semantica.
            if solo_estremi:
                return per_estremi[:limite]
            termini = _termini_fts(domanda)
            # Prima tutti i termini (AND), poi almeno uno (OR): le pronunce che li contengono tutti
            # entrano nella rosa anche se il loro bm25 in OR e' inferiore a quello di massime lunghe.
            ricerche = [" AND ".join(termini), " OR ".join(termini)] if len(termini) > 1 else [termini[0] if termini else _escape_fts_query(domanda)]
            rosa = max(limite * 10, 100)
            sql = f"""
                SELECT {_COLONNE_RICERCA}, s.abstract,
                       ROUND(bm25(sentenze_fts, {_PESI_BM25}), 3) AS punteggio_bm25
                FROM sentenze s
                JOIN sentenze_fts fts ON fts.rowid = s.id
                WHERE sentenze_fts MATCH ? {filtri}
                ORDER BY punteggio_bm25 ASC
                LIMIT ?
            """
            candidati: dict[int, dict[str, Any]] = {}
            # Tempo massimo della ricerca a testo pieno (06/12/2026): con l'archivio letto a freddo dal disco una
            # ricerca OR su termini comuni durava oltre un minuto e la risposta di Lex scadeva. Oltre il limite
            # SQLite interrompe la query e si usano i candidati già trovati (prima la ricerca con tutti i termini).
            scadenza = time.monotonic() + _secondi_ricerca_sentenze()
            conn.set_progress_handler(lambda: 1 if time.monotonic() > scadenza else 0, 20000)
            try:
                for indice, ricerca in enumerate(ricerche):
                    # La ricerca «almeno un termine» (OR) su centinaia di migliaia di pronunce costa decine di
                    # secondi con termini comuni: serve solo se quella con tutti i termini non riempie la pagina.
                    if indice and len(candidati) >= limite:
                        break
                    if time.monotonic() > scadenza:
                        break
                    try:
                        for row in conn.execute(sql, (ricerca, *filtri_params, rosa)).fetchall():
                            candidati.setdefault(int(row["id"]), dict(row))
                    except sqlite3.OperationalError as exc:
                        messaggio = str(exc).lower()
                        if "interrupted" in messaggio:
                            _log_corpus.warning("Ricerca sentenze oltre %.0f s: uso i %d candidati già trovati",
                                                _secondi_ricerca_sentenze(), len(candidati))
                            break
                        # Una sintassi FTS non valida si salta; un archivio illeggibile non è «nessun risultato».
                        if "fts5" not in messaggio and "syntax" not in messaggio:
                            raise
                        continue
            finally:
                conn.set_progress_handler(None, 0)
            gia = {int(row["id"]) for row in per_estremi}
            ordinate = _riordina([row for key, row in candidati.items() if key not in gia], domanda, termini)
            from pct.giurisprudenza_richiami import precedenti_richiamati_prima

            ordinate = precedenti_richiamati_prima(conn, ordinate)
            risultato = (per_estremi + ordinate)[:limite]
            self._massime_pertinenti_prima(conn, risultato, termini)
            return risultato

    def cerca_sentenze_ibrida(self, *, q="", embedder=None, folder=None, **filtri):
        """Candidato locale esplicito: stessi filtri e stesse guardie del corpus."""
        from pct.giurisprudenza_semantica import cerca, fondi, preserva_lessicali
        limite = max(1, int(filtri.pop("limit", 20)))
        lessicali = self.cerca_sentenze(q=q, limit=max(100, limite), semantica=False, **filtri)
        if not _clean_spaces(q):
            return lessicali[:limite]
        semantici = cerca(self.db_path, q, embedder=embedder, folder=folder, limit=200)
        ids = [sid for sid, _ in semantici]
        ammessi = {}
        with self._connect() as conn:
            for start in range(0, len(ids), 200):
                part = ids[start:start + 200]
                if not part:
                    continue
                sql = f"SELECT {_COLONNE_RICERCA} FROM sentenze s WHERE s.id IN (" + ",".join("?" for _ in part) + ")"
                params = list(part)
                for key in ("organo_giudicante", "materia_principale", "stato_verifica"):
                    if _clean_spaces(filtri.get(key)):
                        sql += " AND s." + key + "=?"
                        params.append(_clean_spaces(filtri[key]))
                if _clean_spaces(filtri.get("fonte_codice")):
                    sql += " AND s.fonte_id IN (SELECT id FROM fonti_giurisprudenza WHERE codice=?)"
                    params.append(_clean_spaces(filtri["fonte_codice"]))
                if filtri.get("solo_con_pdf"):
                    sql += " AND s.pdf_ufficiale_presente=1"
                if filtri.get("solo_contenuto"):
                    sql += " AND NOT EXISTS (SELECT 1 FROM fonti_giurisprudenza f WHERE f.id=s.fonte_id AND f.codice='openga' AND COALESCE(s.testo_integrale_presente,0)=0)"
                ammessi.update({int(row["id"]):dict(row) for row in conn.execute(sql, params)})
        rows = {int(row["id"]):row for row in lessicali}
        rows.update({sid:row for sid,row in ammessi.items() if sid not in rows})
        ranking = fondi([int(row["id"]) for row in lessicali],
                       [sid for sid,_ in semantici if sid in ammessi], limit=max(100, limite))
        # Gli estremi esatti continuano a precedere la pertinenza semantica.
        esatti = [int(row["id"]) for row in lessicali if row.get("trovata_per_estremi")]
        ranking = list(dict.fromkeys(esatti + ranking))
        ranking = preserva_lessicali(ranking, [int(row["id"]) for row in lessicali], limit=limite)
        return [rows[sid] for sid in ranking]

    def _righe_per_estremi(
        self,
        conn: sqlite3.Connection,
        domanda: str,
        filtri: str,
        filtri_params: list[Any],
    ) -> list[dict[str, Any]]:
        """Pronunce citate per ECLI o per numero e anno: vanno in testa ai risultati."""

        estremi = estremi_dalla_domanda(domanda)
        righe: list[dict[str, Any]] = []
        visti: set[int] = set()

        def _aggiungi(rows: list[sqlite3.Row]) -> None:
            for row in rows:
                if int(row["id"]) not in visti:
                    visti.add(int(row["id"]))
                    record = dict(row)
                    record["punteggio_bm25"] = None
                    record["trovata_per_estremi"] = True
                    righe.append(record)

        for ecli in estremi["ecli"]:
            _aggiungi(conn.execute(
                f"SELECT {_COLONNE_RICERCA} FROM sentenze s WHERE UPPER(s.ecli) = ? {filtri}",
                (ecli, *filtri_params),
            ).fetchall())
        organo_sql = ""
        if estremi["organo"] == "costituzionale":
            organo_sql = " AND LOWER(s.organo_giudicante) LIKE '%costituzional%'"
        elif estremi["organo"] == "cassazione":
            organo_sql = " AND LOWER(s.organo_giudicante) LIKE '%cassazione%'"
        for numero, anno in estremi["coppie"][:4]:
            _aggiungi(conn.execute(
                f"""
                SELECT {_COLONNE_RICERCA} FROM sentenze s
                WHERE s.anno_sentenza = ? AND s.numero_sentenza IN (?, ?, ?, ?) {organo_sql} {filtri}
                ORDER BY {_ORDINE_STORICO}
                LIMIT 5
                """,
                # La Cassazione (SentenzeWeb) scrive il numero con gli zeri iniziali («05425»): l'avvocato cita «5425/2021».
                (anno, numero, numero.zfill(5), numero.zfill(6), f"{numero}/{anno}", *filtri_params),
            ).fetchall())
        return righe

    def _massime_pertinenti_prima(self, conn: sqlite3.Connection, righe: list[dict[str, Any]], termini: list[str]) -> None:
        """Per le pronunce con piu' massime, prima quella con piu' termini della domanda."""

        regole = _radici_regex(termini)
        if not regole or not righe:
            return
        ids = [int(row["id"]) for row in righe]
        segnaposto = ",".join("?" for _ in ids)
        per_sentenza: dict[int, list[str]] = {}
        for row in conn.execute(
            f"SELECT sentenza_id, testo FROM massime WHERE sentenza_id IN ({segnaposto}) ORDER BY id",
            tuple(ids),
        ).fetchall():
            per_sentenza.setdefault(int(row["sentenza_id"]), []).append(str(row["testo"] or ""))
        for row in righe:
            massime = per_sentenza.get(int(row["id"])) or []
            if len(massime) < 2:
                continue
            punteggi = [
                (-_copertura(regole, _testo_piano(testo)), indice, testo)
                for indice, testo in enumerate(massime)
            ]
            row["massima_ufficiale"] = " ".join(testo for _p, _i, testo in sorted(punteggi))

    def can_cite_sentenza(self, record: dict[str, Any] | None) -> bool:
        if not record:
            return False
        from pct.giurisprudenza_evidenze import solo_metadati
        if solo_metadati(record):
            return False  # estremi consultabili, ma nessun contenuto della decisione dimostrato
        stato = _clean_spaces(record.get("stato_verifica"))
        if stato not in {"verificata", "parzialmente_verificata"}:
            return False
        official_url = _normalize_url(record.get("url_pagina_ufficiale") or record.get("url_html_ufficiale"))
        pdf_url = _normalize_url(record.get("url_pdf_ufficiale"))
        ecli = _clean_spaces(record.get("ecli"))
        organo = _clean_spaces(record.get("organo_giudicante"))
        numero = _clean_spaces(record.get("numero_sentenza"))
        anno = _to_int(record.get("anno_sentenza"), 0)
        return bool(official_url or pdf_url or ecli or (organo and numero and anno))

    def can_offer_pdf(self, record: dict[str, Any] | None) -> bool:
        if not record:
            return False
        if not bool(record.get("pdf_ufficiale_presente")):
            return False
        for document in list(record.get("documenti") or []):
            if _clean_spaces(document.get("tipo_documento")) != "pdf_ufficiale":
                continue
            if not bool(document.get("valido", 1)):
                continue
            if _normalize_url(document.get("url_origine")) or _clean_spaces(document.get("path_locale")):
                return True
        return False


__all__ = [
    "SCHEMA_GIURISPRUDENZA_CORPUS",
    "GestioneCorpusGiurisprudenza",
    "derive_corpus_db_path",
]
