"""Persistenza del registro delle letture (SQLite tenant-aware o PostgreSQL).

Whitelist di tabelle, colonne, filtri e ordinamenti: nessun identificatore
interpolato dall'esterno. Il repository non legge file né avvia letture: dice
che cosa manca e registra che cosa è stato fatto.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from pct.postgres_runtime_support import PostgresRepositoryBackend
from pct.sqlite_connection import ClosingSQLiteConnection

from .consegne import COLONNE_CONSEGNE, ConsegneMixin
from .controller_modello import FonteSuperata, PrenotazionePersa
from . import pubblicazione as _pubblicazione
from . import prenotazioni as _prenotazioni
from .event_retry import (
    ERRORE_SOSPESA,
    ERRORE_TEMPO_STORICO,
    LEASE_SECONDS,
    MAX_ATTEMPTS,
    MAX_INTERRUZIONI,
    deadline,
    retry_deadline,
    require_prepared,
)
from .fatti_repository import CATEGORIE, COLONNE_FATTI, FattiMixin
from .sintesi import COLONNE_SINTESI, SintesiMixin
from .lettori import LETTORI, applicabile_lettore, etichetta_lettore, livello_lettore, su_richiesta_lettore, tipi_lettore, versione_lettore
from .modello import (
    GRAVITA,
    STATI_ANOMALIA,
    STATI_LETTURA,
    TIPI,
    Anomalia,
    Lettura,
    Oggetto,
    StatoFascicolo,
    StatoLettore,
    errore_storico_scadenze_pdf,
    impronta_inventario,
    impronta_oggetto,
)

SCHEMA_SQLITE = Path(__file__).resolve().parent.parent / "sql" / "20260915_registro_letture.sql"
SCHEMA_POSTGRES = Path(__file__).resolve().parent.parent / "sql" / "20260915_registro_letture_postgres.sql"

logger = logging.getLogger(__name__)
# Archivi SQLite già preparati (schema e WAL) in questo processo.
_SQLITE_PRONTI: set[str] = set()

TABELLE = ("letture_oggetti", "letture", "letture_fascicoli", "letture_viste", "letture_anomalie", "letture_fatti", "letture_consegne", "letture_payload_cache", "letture_eventi", "letture_eventi_esiti", "letture_sintesi_fascicolo")
_TABELLA_SQL = {tabella: f'"{tabella}"' for tabella in TABELLE}
COLONNE: dict[str, tuple[str, ...]] = {
    "letture_oggetti": (
        "id", "tenant_id", "fascicolo_id", "tipo", "oggetto_id", "nome", "sha256", "sha256_archivio",
        "dimensione", "cliente", "numero_rg", "anno_rg", "origine", "data_oggetto", "presente",
        "censito_il", "aggiornato_il", "rimosso_il",
    ),
    "letture": (
        "id", "tenant_id", "fascicolo_id", "tipo", "oggetto_id", "sha256", "lettore", "versione_lettore",
        "stato", "esito_json", "durata_ms", "letto_il", "aggiornato_il",
    ),
    "letture_fascicoli": (
        "id", "tenant_id", "fascicolo_id", "lettore", "versione_lettore", "impronta", "oggetti_totali",
        "oggetti_letti", "stato", "esito_json", "aggiornato_il",
    ),
    "letture_viste": ("id", "tenant_id", "fascicolo_id", "utente_id", "impronta", "inventario_json", "visto_il"),
    "letture_anomalie": (
        "id", "tenant_id", "fascicolo_id", "tipo", "oggetto_id", "sha256", "lettore", "campo", "valore_letto",
        "valore_proposto", "valore_confermato", "contesto", "motivo", "codice", "gravita", "stato", "creata_il",
        "risolta_il", "risolta_da",
    ),
    "letture_fatti": COLONNE_FATTI,
    "letture_consegne": COLONNE_CONSEGNE,
    "letture_payload_cache": ("id", "tenant_id", "fascicolo_id", "cache_key", "payload_json", "expires_at", "creato_il", "aggiornato_il"),
    "letture_eventi": ("id", "tenant_id", "fascicolo_id", "generation", "claimed_generation", "stato", "pending_force", "claimed_force", "pending_presidi", "claimed_presidi", "priorita", "attempts", "available_at", "last_error", "last_error_code", "worker_id", "lease_until", "creato_il", "aggiornato_il"),
    "letture_eventi_esiti": ("id", "tenant_id", "fascicolo_id", "generation", "attempt", "worker_id", "stato", "error_code", "errore", "iniziato_il", "concluso_il"),
    "letture_sintesi_fascicolo": COLONNE_SINTESI,
}
_COLONNA_SQL = {colonna: f'"{colonna}"' for colonne in COLONNE.values() for colonna in colonne}
_FILTRI_SQL = {
    "tenant_id = ? AND fascicolo_id = ?": '"tenant_id" = ? AND "fascicolo_id" = ?',
    "tenant_id = ? AND fascicolo_id = ? AND presente = 1": '"tenant_id" = ? AND "fascicolo_id" = ? AND "presente" = 1',
    "tenant_id = ? AND fascicolo_id = ? AND tipo = ? AND oggetto_id = ?": '"tenant_id" = ? AND "fascicolo_id" = ? AND "tipo" = ? AND "oggetto_id" = ?',
    "tenant_id = ? AND tipo = ? AND sha256_archivio = ?": '"tenant_id" = ? AND "tipo" = ? AND "sha256_archivio" = ?',
    "tenant_id = ? AND fascicolo_id = ? AND lettore = ?": '"tenant_id" = ? AND "fascicolo_id" = ? AND "lettore" = ?',
    # Lo studio intero in una lettura sola: serve alla panoramica delle letture,
    # che con trecento fascicoli non puo' interrogarli uno per uno.
    "tenant_id = ?": '"tenant_id" = ?',
    "tenant_id = ? AND lettore = ?": '"tenant_id" = ? AND "lettore" = ?',
    "tenant_id = ? AND tipo = ? AND oggetto_id = ? AND sha256 = ? AND lettore = ?": '"tenant_id" = ? AND "tipo" = ? AND "oggetto_id" = ? AND "sha256" = ? AND "lettore" = ?',
    "tenant_id = ? AND fascicolo_id = ? AND utente_id = ?": '"tenant_id" = ? AND "fascicolo_id" = ? AND "utente_id" = ?',
    "tenant_id = ? AND fascicolo_id = ? AND stato = ?": '"tenant_id" = ? AND "fascicolo_id" = ? AND "stato" = ?',
    "tenant_id = ? AND id = ?": '"tenant_id" = ? AND "id" = ?',
    "tenant_id = ? AND id = ? AND fascicolo_id = ?": '"tenant_id" = ? AND "id" = ? AND "fascicolo_id" = ?',
    "tenant_id = ? AND fascicolo_id = ? AND cache_key = ?": '"tenant_id" = ? AND "fascicolo_id" = ? AND "cache_key" = ?',
    "tenant_id = ? AND tipo = ? AND oggetto_id = ? AND sha256 = ? AND lettore = ? AND campo = ? AND valore_letto = ?": '"tenant_id" = ? AND "tipo" = ? AND "oggetto_id" = ? AND "sha256" = ? AND "lettore" = ? AND "campo" = ? AND "valore_letto" = ?',
}
_ORDINI_SQL = {
    "aggiornato_il DESC": '"aggiornato_il" DESC',
    "creata_il DESC": '"creata_il" DESC',
    "tipo, nome": '"tipo", "nome"',
    "fascicolo_id": '"fascicolo_id"',
}


class RegistroLettureError(ValueError):
    """Errore controllato del registro delle letture."""


def _adesso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _nuovo_id(prefisso: str) -> str:
    return f"{prefisso}_{uuid.uuid4().hex}"


def _json(valore: Any) -> str:
    return json.dumps(valore if valore is not None else {}, ensure_ascii=False, sort_keys=True, default=str)


def _carica_json(valore: Any, default: Any) -> Any:
    testo = str(valore or "").strip()
    if not testo:
        return default
    try:
        return json.loads(testo)
    except (TypeError, ValueError):
        return default


def _riga(row: Any) -> dict[str, Any]:
    if row is None:
        return {}
    try:
        return dict(row)
    except Exception:
        return {}


def _testo(valore: Any) -> str:
    return " ".join(str(valore or "").split()).strip()


def _tipo(valore: str) -> str:
    tipo = _testo(valore)
    if tipo not in TIPI:
        raise RegistroLettureError("Tipo di oggetto non valido.")
    return tipo


def _lettore(valore: str) -> str:
    lettore = _testo(valore)
    if lettore not in LETTORI:
        raise RegistroLettureError("Lettore non censito nel registro.")
    return lettore


def _vecchio_vincolo_ricevute(conn: sqlite3.Connection) -> bool:
    """Lettura senza blocco: esiste ancora l'indice univoco delle ricevute senza il fascicolo?"""
    vecchie = {"tenant_id", "tipo", "oggetto_id", "sha256", "lettore"}
    for index in conn.execute("PRAGMA main.index_list(letture)").fetchall():
        if not index[2]:
            continue
        escaped = str(index[1]).replace('"', '""')
        colonne = [entry[2] for entry in conn.execute(f'PRAGMA main.index_info("{escaped}")')]
        if len(colonne) == len(vecchie) and set(colonne) == vecchie:
            return True
    return False


# Attesa massima di chi scrive sul registro occupato: la lettura notturna e i presìdi scrivono insieme
# mentre l'AI locale satura il processore; 30 secondi non bastavano (verifica del 01/11/2026).
ATTESA_SCRITTURA_MS = 120_000


def _verifica_assenza_riferimenti_esterni(conn: sqlite3.Connection, tabella: str) -> None:
    """Ogni ricostruzione deve precedere DROP con questa verifica, anche a FK disattivate."""
    if conn.execute("SELECT 1 FROM sqlite_temp_master WHERE type IN ('view','trigger') OR lower(name) IN "
                    "('letture','letture_fatti','letture_identita_nuova',"
                    "'letture_fatti_categorie_nuove','letture_fatti_scope_tmp') LIMIT 1").fetchone():
        raise RegistroLettureError("Viste, trigger o nomi temporanei presenti: migrazione dedicata necessaria.")
    for table in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
        escaped = str(table[0]).replace('"', '""')
        if any(str(fk[2]).casefold() == tabella.casefold()
               for fk in conn.execute(f'PRAGMA main.foreign_key_list("{escaped}")')):
            raise RegistroLettureError("Tabella con riferimenti esterni: migrazione dedicata necessaria.")


def _sostituisci_tabella_sqlite(conn: sqlite3.Connection, tabella: str, temporanea: str,
                               indici: Iterable[str]) -> None:
    """Swap dopo copia verificata; DDL dipendente conservato nella transazione del chiamante."""
    consentite = {
        ("letture", "letture_identita_nuova"),
        ("letture_fatti", "letture_fatti_categorie_nuove"),
        ("letture_fatti", "letture_fatti_scope_tmp"),
    }
    if (tabella, temporanea) not in consentite:
        raise RegistroLettureError("Ricostruzione della tabella non autorizzata.")
    if not conn.in_transaction:
        raise RegistroLettureError("Ricostruzione senza transazione: nessuna sostituzione.")
    _verifica_assenza_riferimenti_esterni(conn, tabella)
    riferimenti = [tuple(row) for row in conn.execute(f'PRAGMA main.foreign_key_list("{tabella}")')]
    nuovi_riferimenti = [tuple(row) for row in conn.execute(f'PRAGMA main.foreign_key_list("{temporanea}")')]
    if riferimenti != nuovi_riferimenti:
        raise RegistroLettureError("Relazioni della tabella non conservate: migrazione dedicata necessaria.")
    # Un trigger di un'altra tabella o una vista può leggere il target: durante
    # DROP/RENAME SQLite lo vedrebbe assente. Si sospende il DDL, senza riscriverlo
    # né cercare dipendenze con un parser parziale. Nessuna DML in questa finestra.
    dipendenze = conn.execute("SELECT type,name,sql FROM main.sqlite_master "
                             "WHERE type IN ('trigger','view') AND sql IS NOT NULL ORDER BY rowid").fetchall()
    conn.execute("SAVEPOINT letture_schema_swap")
    try:
        for tipo in ("trigger", "view"):
            for oggetto in dipendenze:
                if oggetto[0] == tipo:
                    nome = str(oggetto[1]).replace('"', '""')
                    conn.execute('DROP ' + tipo.upper() + ' main."' + nome + '"')
        conn.execute('DROP TABLE "' + tabella + '"')
        conn.execute('ALTER TABLE "' + temporanea + '" RENAME TO "' + tabella + '"')
        for statement in indici:
            conn.execute(statement)
        # Tutte le viste precedono i trigger, compresi gli INSTEAD OF sulle viste.
        for tipo in ("view", "trigger"):
            for oggetto in dipendenze:
                if oggetto[0] == tipo:
                    conn.execute(oggetto[2])
    except BaseException:
        conn.execute("ROLLBACK TO SAVEPOINT letture_schema_swap")
        conn.execute("RELEASE SAVEPOINT letture_schema_swap")
        raise
    conn.execute("RELEASE SAVEPOINT letture_schema_swap")


def _allinea_identita_ricevute(conn: sqlite3.Connection, schema: str) -> None:
    """Migra il vecchio vincolo senza confermare la transazione del preparatore."""
    if not _vecchio_vincolo_ricevute(conn):
        return  # migrazione già fatta: nessun blocco in scrittura all'apertura del registro
    propria = not conn.in_transaction
    if propria:
        conn.execute("BEGIN IMMEDIATE")
    try:
        old_columns = ("tenant_id", "tipo", "oggetto_id", "sha256", "lettore")
        old_indexes = {}
        for index in conn.execute("PRAGMA main.index_list(letture)").fetchall():
            if not index[2]:
                continue
            escaped = str(index[1]).replace('"', '""')
            columns = tuple(entry[2] for entry in conn.execute(f'PRAGMA main.index_info("{escaped}")'))
            if len(columns) == len(old_columns) and set(columns) == set(old_columns):
                if index[4]:
                    raise RegistroLettureError("Indice univoco parziale delle ricevute: migrazione dedicata necessaria.")
                terms = []
                for entry in conn.execute(f'PRAGMA main.index_xinfo("{escaped}")'):
                    if not entry[5]:
                        continue
                    name = str(entry[2]).replace('"', '""')
                    collation = str(entry[4] or "BINARY").replace('"', '""')
                    direction = "DESC" if entry[3] else "ASC"
                    terms.append(f'"{name}" COLLATE "{collation}" {direction}')
                    if entry[2] == "tenant_id":
                        terms.append('"fascicolo_id"')
                old_indexes[str(index[1])] = f'CREATE UNIQUE INDEX "{escaped}" ON letture (' + ", ".join(terms) + ")"
        if not old_indexes:
            if propria:
                conn.commit()
            return
        create = re.search(r"CREATE TABLE IF NOT EXISTS letture \(.*?\n\);", schema, re.S)
        if create is None:
            raise RegistroLettureError("Schema delle ricevute non disponibile per la migrazione.")
        _verifica_assenza_riferimenti_esterni(conn, "letture")
        auxiliaries = [old_indexes.get(r[0], r[1]) for r in conn.execute("SELECT name, sql FROM sqlite_master WHERE tbl_name='letture' AND type='index' AND sql IS NOT NULL")]
        conn.execute(create.group(0).replace('IF NOT EXISTS letture (', 'letture_identita_nuova (', 1))
        columns = [entry[1] for entry in conn.execute("PRAGMA table_info(letture)")]
        new_columns = {entry[1] for entry in conn.execute("PRAGMA table_info(letture_identita_nuova)")}
        if set(columns) != new_columns:
            raise RegistroLettureError("Colonne delle ricevute non compatibili: migrazione annullata.")
        names = ", ".join('"' + str(column).replace('"', '""') + '"' for column in columns)
        conn.execute(f"INSERT INTO letture_identita_nuova ({names}) SELECT {names} FROM letture")
        if conn.execute(f"SELECT {names} FROM letture EXCEPT SELECT {names} FROM letture_identita_nuova").fetchone() or conn.execute(f"SELECT {names} FROM letture_identita_nuova EXCEPT SELECT {names} FROM letture").fetchone():
            raise RegistroLettureError("Confronto delle ricevute non riuscito: migrazione annullata.")
        _sostituisci_tabella_sqlite(conn, "letture", "letture_identita_nuova", auxiliaries)
        if propria:
            conn.commit()
    except Exception:
        if propria:
            conn.rollback()
        raise


def _allinea_vincolo_categorie(conn: sqlite3.Connection, schema: str) -> None:
    """Porta gli archivi SQLite già creati al vincolo delle categorie attuale.

    `CREATE TABLE IF NOT EXISTS` non tocca una tabella esistente: un archivio
    nato prima della 2.408.0 rifiutava la categoria «parte» e con lei l'intero
    gruppo di fatti letti da un documento. SQLite non modifica un CHECK: la
    tabella si ricostruisce con lo schema corrente, conservando le righe.
    """
    riga = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'letture_fatti'").fetchone()
    if not riga or all(f"'{categoria}'" in str(riga[0] or "") for categoria in CATEGORIE):
        return
    crea = re.search(r"CREATE TABLE IF NOT EXISTS letture_fatti \(.*?\n\);", schema, re.S)
    if not crea:
        return
    _verifica_assenza_riferimenti_esterni(conn, "letture_fatti")
    columns = [r[1] for r in conn.execute("PRAGMA table_info(letture_fatti)").fetchall()]
    colonne = ", ".join('"' + str(name).replace('"', '""') + '"' for name in columns)
    auxiliaries = [r[0] for r in conn.execute(
        "SELECT sql FROM sqlite_master WHERE tbl_name='letture_fatti' AND type='index' AND sql IS NOT NULL"
    ).fetchall()]
    propria = not conn.in_transaction
    if propria:
        conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(crea.group(0).replace("IF NOT EXISTS letture_fatti (", "letture_fatti_categorie_nuove (", 1))
        new_columns = {r[1] for r in conn.execute("PRAGMA table_info(letture_fatti_categorie_nuove)").fetchall()}
        if set(columns) != new_columns:
            raise RegistroLettureError("Colonne dei fatti non compatibili: migrazione annullata.")
        conn.execute(f"INSERT INTO letture_fatti_categorie_nuove ({colonne}) SELECT {colonne} FROM letture_fatti")
        if conn.execute(f"SELECT {colonne} FROM letture_fatti EXCEPT SELECT {colonne} FROM letture_fatti_categorie_nuove").fetchone() or conn.execute(f"SELECT {colonne} FROM letture_fatti_categorie_nuove EXCEPT SELECT {colonne} FROM letture_fatti").fetchone():
            raise RegistroLettureError("Confronto dei fatti non riuscito: migrazione annullata.")
        _sostituisci_tabella_sqlite(conn, "letture_fatti", "letture_fatti_categorie_nuove", auxiliaries)
        if propria:
            conn.commit()
    except Exception:
        if propria:
            conn.rollback()
        raise


class RegistroLetture(FattiMixin, ConsegneMixin, SintesiMixin):
    """Il registro delle letture di uno studio (con l'archivio dei fatti letti dai motori)."""

    def __init__(self, db_path: str | Path = "", *, postgres_dsn: str = "", read_only: bool = False) -> None:
        self.read_only = bool(read_only)
        self.postgres_dsn = _testo(postgres_dsn)
        self.backend_kind = "postgres" if self.postgres_dsn else "sqlite"
        self.db_path = Path(db_path or "./data/intelligence/registro_letture.db")
        self._pg: PostgresRepositoryBackend | None = None
        if self.postgres_dsn:
            from .controller_schema import esiste, install, require_prepared
            self._pg = PostgresRepositoryBackend(
                self.postgres_dsn, SCHEMA_POSTGRES, initialize_schema=False, read_only=self.read_only)
            if not self.read_only:
                with self.connection() as conn:
                    if esiste(conn, "letture_oggetti", postgres=True):
                        require_prepared(conn, postgres=True)
                    else:
                        conn.executescript(SCHEMA_POSTGRES.read_text(encoding="utf-8"))
                        install(conn, postgres=True)
        elif self.read_only:
            if not self.db_path.is_file():
                raise FileNotFoundError(self.db_path)
        else:
            self._prepara_sqlite()

    def _prepara_sqlite(self) -> None:
        """Schema e modalità WAL una volta per processo, non a ogni richiesta.

        Verifica del 01/11/2026: senza WAL una scrittura lunga (lettura dei fascicoli, recupero completo) bloccava
        ogni lettura del registro oltre l'attesa di 5 secondi, e lo schema rieseguito a ogni apertura faceva
        fallire la Panoramica, le discordanze e le stesse letture con «database is locked». Con il WAL chi legge
        non attende chi scrive (stessa scelta degli altri archivi SQLite: scheduler, OCR, telematico).
        """
        chiave = str(self.db_path.resolve())
        if chiave in _SQLITE_PRONTI and self.db_path.is_file():
            return
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        schema = SCHEMA_SQLITE.read_text(encoding="utf-8")
        conn = sqlite3.connect(str(self.db_path), timeout=30)
        try:
            from .controller_schema import esiste, install, require_prepared
            existed = esiste(conn, "letture_oggetti")
            if existed:
                require_prepared(conn)
                _SQLITE_PRONTI.add(chiave)
                return
            conn.execute("PRAGMA busy_timeout = 30000")
            try:
                conn.execute("PRAGMA journal_mode = WAL")
            except sqlite3.OperationalError as exc:  # un'altra connessione la imposterà al prossimo avvio
                logger.warning("Registro delle letture: modalità WAL non impostata ora (%s)", exc)
            with conn:
                conn.executescript(schema)
                colonne_eventi = {row[1] for row in conn.execute('PRAGMA table_info(letture_eventi)')}
                for campo in ("pending_presidi", "claimed_presidi", "priorita"):
                    if campo not in colonne_eventi:
                        try:
                            conn.execute(f'ALTER TABLE letture_eventi ADD COLUMN {campo} INTEGER NOT NULL DEFAULT 0')
                        except sqlite3.OperationalError as exc:
                            if "duplicate column" not in str(exc).lower():
                                raise
                _allinea_vincolo_categorie(conn, schema)
                _allinea_identita_ricevute(conn, schema)
                if not existed:
                    install(conn)
        finally:
            conn.close()
        _SQLITE_PRONTI.add(chiave)

    # ---- primitive ---------------------------------------------------------

    @staticmethod
    def _adesso() -> str:
        return _adesso()

    @staticmethod
    def _nuovo_id(prefisso: str) -> str:
        return _nuovo_id(prefisso)

    def connection(self):
        shared = _pubblicazione.connessione_attiva(self)
        if shared is not None:
            return shared
        if self._pg is not None:
            return _pubblicazione.controlla_connessione(self, self._pg.connection())
        timeout = 30 if self.read_only else ATTESA_SCRITTURA_MS / 1000
        path = self.db_path.resolve().as_uri() + "?mode=ro" if self.read_only else str(self.db_path)
        conn = sqlite3.connect(path, uri=self.read_only, timeout=timeout, factory=ClosingSQLiteConnection)
        try:
            conn.row_factory = sqlite3.Row
            if self.read_only:
                conn.execute("PRAGMA query_only = ON")
        except BaseException:
            conn.close()
            raise
        return _pubblicazione.controlla_connessione(self, conn)

    def close(self) -> None:
        if _pubblicazione.connessione_attiva(self) is None and self._pg is not None:
            self._pg.close()

    def transazione_pubblicazione(self):
        return _pubblicazione.transazione(self)

    def pubblicazione_lettura(self, prenotazione):
        return _pubblicazione.pubblicazione_lettura(self, prenotazione)

    def pubblicazione_evento(self):
        return _pubblicazione.pubblicazione_evento(self)

    def evento_in_corso(self, tenant, fascicolo, worker, generazione):
        return _pubblicazione.evento_in_corso(self, tenant, fascicolo, worker, generazione)

    def evento_corrente(self):
        return _pubblicazione.evento_corrente(self)

    def verifica_evento_corrente(self, conn, *, tenant_id=None, fascicolo_id=None):
        evento = self.evento_corrente()
        if evento and ((tenant_id is not None and str(tenant_id) != evento.tenant)
                       or (fascicolo_id is not None and str(fascicolo_id) != evento.fascicolo)):
            raise PrenotazionePersa("Ambito della pubblicazione diverso dall'evento")
        _pubblicazione.verifica_evento(self, conn, evento)

    def lettura_in_corso(self, prenotazione):
        return _pubblicazione.lettura_in_corso(self, prenotazione)

    def lettura_corrente(self):
        return _pubblicazione.fonte_corrente(self)

    def prenota_lettura(self, tenant, fascicolo, oggetto, lettore):
        return _prenotazioni.prenota(self, tenant, fascicolo, oggetto, lettore)

    def rinnova_lettura(self, prenotazione):
        return _prenotazioni.rinnova(self, prenotazione)

    def rilascia_lettura(self, prenotazione, *, incolpevole=True):
        return _prenotazioni.chiudi_interrotto(self, prenotazione, incolpevole=incolpevole)

    def prepara_recupero(self, tenant, fascicolo, generazione):
        from .recuperi import prepara_conn
        with self.transazione_pubblicazione() as conn:
            self.verifica_evento_corrente(conn, tenant_id=tenant, fascicolo_id=fascicolo)
            return prepara_conn(self, conn, tenant, fascicolo, generazione)

    @staticmethod
    def _tabella(tabella: str) -> str:
        sql = _TABELLA_SQL.get(tabella)
        if not sql:
            raise RegistroLettureError("Tabella non valida.")
        return sql

    @staticmethod
    def _colonne(tabella: str, valori: dict[str, Any]) -> tuple[str, ...]:
        ammesse = COLONNE.get(tabella) or ()
        if not ammesse or any(colonna not in ammesse for colonna in valori):
            raise RegistroLettureError("Colonna non valida.")
        return tuple(colonna for colonna in ammesse if colonna in valori)

    @staticmethod
    def _filtro(filtro: str) -> str:
        sql = _FILTRI_SQL.get(filtro)
        if sql is None:
            raise RegistroLettureError("Filtro non valido.")
        return sql

    def _seleziona(self, tabella: str, filtro: str, parametri: Iterable[Any], *, ordine: str = "") -> list[dict[str, Any]]:
        sql = f"SELECT * FROM {self._tabella(tabella)} WHERE {self._filtro(filtro)}"
        if ordine:
            ordine_sql = _ORDINI_SQL.get(ordine)
            if ordine_sql is None:
                raise RegistroLettureError("Ordinamento non valido.")
            sql += f" ORDER BY {ordine_sql}"
        with self.connection() as conn:
            righe = conn.execute(sql, tuple(parametri)).fetchall()
        return [_riga(riga) for riga in righe]

    def _inserisci(self, conn: Any, tabella: str, valori: dict[str, Any]) -> None:
        if tabella != "letture_payload_cache":
            self._prepare_live_write(conn)
        colonne = self._colonne(tabella, valori)
        nomi = ", ".join(_COLONNA_SQL[colonna] for colonna in colonne)
        segnaposto = ", ".join("?" for _ in colonne)
        conn.execute(f"INSERT INTO {self._tabella(tabella)} ({nomi}) VALUES ({segnaposto})", tuple(valori[colonna] for colonna in colonne))

    def _aggiorna(self, conn: Any, tabella: str, valori: dict[str, Any], filtro: str, parametri: Iterable[Any]) -> None:
        if not valori:
            return
        if tabella != "letture_payload_cache":
            self._prepare_live_write(conn)
        colonne = self._colonne(tabella, valori)
        assegnazioni = ", ".join(f"{_COLONNA_SQL[colonna]} = ?" for colonna in colonne)
        conn.execute(
            f"UPDATE {self._tabella(tabella)} SET {assegnazioni} WHERE {self._filtro(filtro)}",
            (*(valori[colonna] for colonna in colonne), *tuple(parametri)),
        )

    def _elimina(self, conn: Any, tabella: str, filtro: str, parametri: Iterable[Any]) -> None:
        if tabella != "letture_payload_cache":
            self._prepare_live_write(conn)
        conn.execute(f"DELETE FROM {self._tabella(tabella)} WHERE {self._filtro(filtro)}", tuple(parametri))

    def _prepare_live_write(self, conn: Any) -> None:
        if self.read_only:
            raise RegistroLettureError("Archivio delle letture aperto in sola lettura.")
        from pct.operational_live import ensure_tenant_live_schema
        ensure_tenant_live_schema(conn, "letture", postgres=self._pg is not None)

    # ---- inventario --------------------------------------------------------

    def registra_inventario(self, tenant_id: str, fascicolo_id: str, oggetti: Iterable[Oggetto], *, tipi: Iterable[str] | None = None) -> dict[str, int]:
        """Allinea l'inventario del fascicolo: nuovi, cambiati, invariati, rimossi.

        `tipi` limita l'allineamento ai tipi passati (es. solo documenti): gli
        oggetti di altri tipi già censiti non vengono toccati.
        """
        tenant = _testo(tenant_id)
        fascicolo = _testo(fascicolo_id)
        adesso = _adesso()
        elenco = list(oggetti)
        tipi_gestiti = set(_tipo(tipo) for tipo in (tipi if tipi is not None else {o.tipo for o in elenco}))
        conteggi = {"nuovi": 0, "cambiati": 0, "invariati": 0, "rimossi": 0, "ripristinati": 0}
        visti: set[tuple[str, str]] = set()
        with self.transazione_pubblicazione() as conn:
            self.verifica_evento_corrente(conn, tenant_id=tenant, fascicolo_id=fascicolo)
            lock = " FOR UPDATE" if self.backend_kind == "postgres" else ""
            esistenti = {(r["tipo"], r["oggetto_id"]): dict(r) for r in conn.execute(
                "SELECT * FROM letture_oggetti WHERE tenant_id=? AND fascicolo_id=?" + lock,
                (tenant, fascicolo)).fetchall()}
            for oggetto in elenco:
                tipo = _tipo(oggetto.tipo)
                chiave = (tipo, _testo(oggetto.oggetto_id))
                if not chiave[1]:
                    continue
                visti.add(chiave)
                valori = {
                    "nome": _testo(oggetto.nome),
                    "sha256": _testo(oggetto.sha256).lower(),
                    "sha256_archivio": _testo(oggetto.sha256_archivio).lower(),
                    "dimensione": int(oggetto.dimensione or 0),
                    "cliente": _testo(oggetto.cliente),
                    "numero_rg": _testo(oggetto.numero_rg),
                    "anno_rg": _testo(oggetto.anno_rg),
                    "origine": _testo(oggetto.origine),
                    "data_oggetto": _testo(oggetto.data_oggetto),
                    "presente": 1,
                    "rimosso_il": "",
                }
                riga = esistenti.get(chiave)
                if riga is None:
                    conteggi["nuovi"] += 1
                    self._inserisci(conn, "letture_oggetti", {
                        "id": _nuovo_id("ogg"), "tenant_id": tenant, "fascicolo_id": fascicolo, "tipo": tipo,
                        "oggetto_id": chiave[1], "censito_il": adesso, "aggiornato_il": adesso, **valori,
                    })
                    continue
                # A lightweight inventory must not erase the plaintext hash
                # learned from this exact stored file. A changed stored hash
                # invalidates the association and must be read again.
                if not valori["sha256"] and valori["sha256_archivio"] and valori["sha256_archivio"] == str(riga.get("sha256_archivio") or ""):
                    valori["sha256"] = str(riga.get("sha256") or "")
                if not int(riga.get("presente") or 0):
                    conteggi["ripristinati"] += 1
                elif impronta_oggetto(riga) != impronta_oggetto(valori):
                    conteggi["cambiati"] += 1
                else:
                    conteggi["invariati"] += 1
                    # Solo i metadati leggeri (nome, cliente, ruolo) possono essere cambiati.
                    if all(str(riga.get(k) or "") == str(v) for k, v in valori.items() if k not in {"presente", "rimosso_il"}):
                        continue
                self._aggiorna(conn, "letture_oggetti", {**valori, "aggiornato_il": adesso},
                               "tenant_id = ? AND fascicolo_id = ? AND tipo = ? AND oggetto_id = ?", (tenant, fascicolo, tipo, chiave[1]))
            for chiave, riga in esistenti.items():
                if chiave in visti or chiave[0] not in tipi_gestiti or not int(riga.get("presente") or 0):
                    continue
                conteggi["rimossi"] += 1
                self._aggiorna(conn, "letture_oggetti", {"presente": 0, "rimosso_il": adesso, "aggiornato_il": adesso},
                               "tenant_id = ? AND fascicolo_id = ? AND tipo = ? AND oggetto_id = ?", (tenant, fascicolo, chiave[0], chiave[1]))
        return conteggi

    def oggetti(self, tenant_id: str, fascicolo_id: str, *, solo_presenti: bool = True) -> list[Oggetto]:
        filtro = "tenant_id = ? AND fascicolo_id = ? AND presente = 1" if solo_presenti else "tenant_id = ? AND fascicolo_id = ?"
        return [self._oggetto(riga) for riga in self._seleziona("letture_oggetti", filtro, (_testo(tenant_id), _testo(fascicolo_id)), ordine="tipo, nome")]

    def nomi_documenti_per_fascicoli(self, tenant_id: str, fascicolo_ids: Iterable[str]) -> dict[tuple[str, str], str]:
        """Soli nomi delle fonti per un elenco: nessun allegato o testo documentale."""
        ids = list(dict.fromkeys(_testo(fid) for fid in fascicolo_ids if _testo(fid)))
        result: dict[tuple[str, str], str] = {}
        with self.connection() as conn:
            for start in range(0, len(ids), 400):
                block = ids[start:start + 400]
                rows = conn.execute(
                    'SELECT "fascicolo_id", "oggetto_id", "nome" FROM "letture_oggetti" '
                    'WHERE "tenant_id" = ? AND "tipo" = ? AND "fascicolo_id" IN ('
                    + ", ".join("?" for _ in block) + ")",
                    (_testo(tenant_id), "documento", *block),
                ).fetchall()
                for row in rows:
                    value = dict(row)
                    result[(str(value["fascicolo_id"]), str(value["oggetto_id"]))] = str(value["nome"] or "")
        return result

    @staticmethod
    def _oggetto(riga: dict[str, Any]) -> Oggetto:
        return Oggetto(
            tipo=str(riga.get("tipo") or ""), oggetto_id=str(riga.get("oggetto_id") or ""), nome=str(riga.get("nome") or ""),
            sha256=str(riga.get("sha256") or ""), sha256_archivio=str(riga.get("sha256_archivio") or ""),
            dimensione=int(riga.get("dimensione") or 0), origine=str(riga.get("origine") or ""),
            data_oggetto=str(riga.get("data_oggetto") or ""), cliente=str(riga.get("cliente") or ""),
            numero_rg=str(riga.get("numero_rg") or ""), anno_rg=str(riga.get("anno_rg") or ""),
            presente=bool(int(riga.get("presente") or 0)),
        )

    def oggetto(self, tenant_id: str, fascicolo_id: str, tipo: str, oggetto_id: str) -> Oggetto | None:
        righe = self._seleziona("letture_oggetti", "tenant_id = ? AND fascicolo_id = ? AND tipo = ? AND oggetto_id = ?", (_testo(tenant_id), _testo(fascicolo_id), _tipo(tipo), _testo(oggetto_id)))
        return self._oggetto(righe[0]) if righe else None

    def rimuovi_oggetto(self, tenant_id: str, fascicolo_id: str, tipo: str, oggetto_id: str) -> bool:
        adesso = _adesso()
        with self.connection() as conn:
            self._aggiorna(conn, "letture_oggetti", {"presente": 0, "rimosso_il": adesso, "aggiornato_il": adesso},
                           "tenant_id = ? AND fascicolo_id = ? AND tipo = ? AND oggetto_id = ?", (_testo(tenant_id), _testo(fascicolo_id), _tipo(tipo), _testo(oggetto_id)))
        return True

    # ---- impronte del contenuto (evita di decifrare per ricalcolare) -----------

    def impronta_contenuto(self, tenant_id: str, tipo: str, sha256_archivio: str) -> str:
        """L'impronta in chiaro già nota per un file conservato; vuota se mai letta."""
        archivio = _testo(sha256_archivio).lower()
        if not archivio:
            return ""
        return self.impronte_contenuto_per_archivi(tenant_id, tipo, [archivio]).get(archivio, "")

    def impronte_contenuto_per_archivi(self, tenant_id: str, tipo: str, archivi: Iterable[str]) -> dict[str, str]:
        """Legge soltanto le impronte richieste, con limiti SQL e indice nativo."""
        richiesti = sorted({_testo(value).lower() for value in archivi if _testo(value)})
        if not richiesti:
            return {}
        tenant, tipo = _testo(tenant_id), _tipo(tipo)
        result: dict[str, str] = {}
        with self.connection() as conn:
            for start in range(0, len(richiesti), 400):
                gruppo = richiesti[start:start + 400]
                placeholders = ",".join("?" for _ in gruppo)
                rows = conn.execute(
                    f'SELECT sha256_archivio, sha256 FROM {self._tabella("letture_oggetti")} '
                    f'WHERE tenant_id=? AND tipo=? AND sha256_archivio IN ({placeholders})',
                    (tenant, tipo, *gruppo),
                ).fetchall()
                for row in rows:
                    archive, clear = _testo(row["sha256_archivio"]).lower(), _testo(row["sha256"]).lower()
                    if not clear or clear == archive:
                        continue
                    if archive in result and result[archive] != clear:
                        raise RegistroLettureError(
                            "Impronte di contenuto discordanti per la stessa fonte archiviata."
                        )
                    result[archive] = clear
        return result

    def registra_impronta_contenuto(self, tenant_id: str, fascicolo_id: str, tipo: str, oggetto_id: str, *, sha256: str, sha256_archivio: str, dimensione: int = 0) -> None:
        """Associa il chiaro solo al file conservato realmente letto, con CAS."""
        from dataclasses import replace
        tenant, fascicolo = _testo(tenant_id), _testo(fascicolo_id)
        digest, archive = _testo(sha256).lower(), _testo(sha256_archivio).lower()
        if not all(len(h) == 64 and all(c in "0123456789abcdef" for c in h) for h in (digest, archive)):
            raise RegistroLettureError("Impronta del contenuto o dell'archivio non valida.")
        key = (tenant, fascicolo, _tipo(tipo), _testo(oggetto_id))
        claim = self.lettura_corrente()
        with self.transazione_pubblicazione() as conn:
            self.verifica_evento_corrente(conn, tenant_id=tenant, fascicolo_id=fascicolo)
            lock = " FOR UPDATE" if self.backend_kind == "postgres" else ""
            row = conn.execute("SELECT * FROM letture_oggetti WHERE tenant_id=? AND fascicolo_id=? "
                               "AND tipo=? AND oggetto_id=?" + lock, key).fetchone()
            if not row or not row["presente"] or str(row["sha256_archivio"] or "") != archive:
                raise FonteSuperata("Il file conservato è cambiato: impronta in chiaro non associata.")
            known = str(row["sha256"] or "")
            if known and known not in {archive, digest}:
                raise FonteSuperata("La stessa fonte conservata ha un'impronta in chiaro diversa.")
            if claim:
                if claim.chiave[:4] != key:
                    raise FonteSuperata("L'impronta appartiene a un'altra fonte.")
                _pubblicazione.verifica_prenotazione(self, conn, claim)
            values = {"sha256": digest, "aggiornato_il": _adesso()}
            if dimensione:
                values["dimensione"] = int(dimensione)
            self._aggiorna(conn, "letture_oggetti", values,
                           "tenant_id = ? AND fascicolo_id = ? AND tipo = ? AND oggetto_id = ?", key)
            if claim and claim.impronta != digest:
                conn.execute("UPDATE letture_lavori SET sha256=? WHERE " + _prenotazioni.FILTRO + " AND token=?",
                             (digest, *claim.chiave, claim.token))
                _pubblicazione.aggiorna_fonte(self, replace(claim, impronta=digest))

    # ---- letture -----------------------------------------------------------

    def letture(self, tenant_id: str, fascicolo_id: str, *, lettore: str = "") -> list[Lettura]:
        if lettore:
            righe = self._seleziona("letture", "tenant_id = ? AND fascicolo_id = ? AND lettore = ?", (_testo(tenant_id), _testo(fascicolo_id), _lettore(lettore)))
        else:
            righe = self._seleziona("letture", "tenant_id = ? AND fascicolo_id = ?", (_testo(tenant_id), _testo(fascicolo_id)))
        return [self._lettura(riga) for riga in righe]

    @staticmethod
    def _lettura(riga: dict[str, Any]) -> Lettura:
        esito = _carica_json(riga.get("esito_json"), {})
        stato = str(riga.get("stato") or "")
        if errore_storico_scadenze_pdf(riga.get("lettore"), stato, esito):
            stato = "errore"  # Proiezione consultiva; persistenza solo al recupero esplicito.
        return Lettura(
            tipo=str(riga.get("tipo") or ""), oggetto_id=str(riga.get("oggetto_id") or ""), sha256=str(riga.get("sha256") or ""),
            lettore=str(riga.get("lettore") or ""), versione_lettore=str(riga.get("versione_lettore") or ""),
            stato=stato, esito=esito,
            durata_ms=int(riga.get("durata_ms") or 0), letto_il=str(riga.get("letto_il") or ""),
        )

    def da_leggere(self, tenant_id: str, fascicolo_id: str, lettore: str, *, versione: str | None = None, oggetti: Iterable[Oggetto] | None = None, tipi: Iterable[str] | None = None) -> list[Oggetto]:
        """Restituisce le fonti presenti senza un esito per l'impronta corrente.

        Un errore resta visibile nel registro e richiede un recupero esplicito;
        un cambio del lettore non riavvia da solo la lettura della stessa fonte.
        """
        lettore = _lettore(lettore)
        elenco = list(oggetti) if oggetti is not None else self.oggetti(tenant_id, fascicolo_id)
        tipi_ammessi = {_tipo(t) for t in tipi} if tipi else None
        letti = {
            (lettura.tipo, lettura.oggetto_id, lettura.sha256): lettura for lettura in self.letture(tenant_id, fascicolo_id, lettore=lettore)
        }
        richiesti = _prenotazioni.richiesti(self, tenant_id, fascicolo_id, lettore)
        mancanti: list[Oggetto] = []
        for oggetto in elenco:
            if (not oggetto.presente or not applicabile_lettore(lettore, oggetto.origine)
                    or (tipi_ammessi and oggetto.tipo not in tipi_ammessi)):
                continue
            lettura = letti.get((oggetto.tipo, oggetto.oggetto_id, oggetto.impronta))
            # «in_corso» non è un esito: è la fonte riaperta (es. testo OCR
            # pronto, `accoda_testo_ocr`) in attesa della lettura nel contesto
            # dello studio. Escluderla la lascerebbe «da leggere» per sempre.
            if lettura is None or lettura.stato == "in_corso" or (
                    lettura.stato != "letto" and (oggetto.tipo, oggetto.oggetto_id, oggetto.impronta) in richiesti):
                mancanti.append(oggetto)
        # Le fonti ritentate dopo un errore vanno dopo il lavoro mai tentato.
        mancanti.sort(key=lambda item: (richiesti.get((item.tipo, item.oggetto_id, item.impronta), ""),
                                       item.tipo, item.oggetto_id))
        return mancanti

    def superati(self, tenant_id: str, fascicolo_id: str, lettore: str, *, versione: str, tipi: Iterable[str] | None = None) -> list[Oggetto]:
        """Fonti presenti lette con esito positivo da una versione del lettore diversa da quella corrente.

        Servono alla rilettura graduale: le regole nuove (date, parti, importi, natura del documento)
        arrivano anche ai documenti già letti. Le decisioni dell'avvocato sui fatti restano intatte.
        """
        from .lettori import versioni_compatibili_lettore

        lettore = _lettore(lettore)
        # Una lettura di una versione dichiarata compatibile non impone la rilettura (lettori.py).
        valide = set(versioni_compatibili_lettore(lettore, versione)) | {versione}
        tipi_ammessi = {_tipo(t) for t in tipi} if tipi else None
        presenti = {(o.tipo, o.oggetto_id, o.impronta): o for o in self.oggetti(tenant_id, fascicolo_id)
                    if o.presente and applicabile_lettore(lettore, o.origine)
                    and (not tipi_ammessi or o.tipo in tipi_ammessi)}
        return [
            presenti[(lettura.tipo, lettura.oggetto_id, lettura.sha256)]
            for lettura in self.letture(tenant_id, fascicolo_id, lettore=lettore)
            if lettura.stato == "letto" and lettura.versione_lettore not in valide
            and (lettura.tipo, lettura.oggetto_id, lettura.sha256) in presenti
        ]

    def da_confermare(self, tenant_id: str, fascicolo_id: str, lettore: str, *, oggetti: Iterable[Oggetto]) -> list[Oggetto]:
        """Fonti per cui una prova già acquisita può aggiornare la ricevuta.

        Questa funzione non avvia la lettura. L'assenza di una ricevuta riuscita
        include errori e tentativi interrotti, che restano distinti dal successo
        fino a quando il chiamante non dispone di un riscontro positivo.
        """
        lettore = _lettore(lettore)
        letture = {
            (voce.tipo, voce.oggetto_id, voce.sha256): voce
            for voce in self.letture(tenant_id, fascicolo_id, lettore=lettore)
        }
        return [oggetto for oggetto in oggetti if oggetto.presente and (
            (esito := letture.get((oggetto.tipo, oggetto.oggetto_id, oggetto.impronta))) is None
            or esito.stato != "letto"
        )]

    def segna_letto(self, tenant_id: str, fascicolo_id: str, oggetto: Oggetto, lettore: str, *, versione: str | None = None, stato: str = "letto", esito: dict[str, Any] | None = None, durata_ms: int = 0) -> Lettura:
        claim = _pubblicazione.fonte_corrente(self)
        key = (_testo(tenant_id), _testo(fascicolo_id), oggetto.tipo, oggetto.oggetto_id,
               oggetto.impronta, _lettore(lettore))
        if claim is not None and claim.chiave != key:
            raise FonteSuperata("La ricevuta non appartiene alla fonte prenotata")
        context = self.pubblicazione_lettura(claim) if claim else self.pubblicazione_evento()
        with context as conn:
            self.verifica_evento_corrente(conn, tenant_id=tenant_id, fascicolo_id=fascicolo_id)
            if claim is None:
                from .controller_modello import Prenotazione
                expected = Prenotazione(*key, token="")
                _pubblicazione.verifica_fonte(self, conn, expected)
                active = conn.execute("SELECT token,lease_until FROM letture_lavori WHERE " + _prenotazioni.FILTRO
                                      + " AND stato='running'", key).fetchone()
                if active and active["lease_until"] > _adesso():
                    raise PrenotazionePersa("Fonte prenotata da un altro lavoratore")
                previous = conn.execute("SELECT * FROM letture WHERE " + _prenotazioni.FILTRO, key).fetchone()
                if previous and previous["stato"] == "letto":
                    return self._lettura(dict(previous))
            result = self._salva_ricevuta(tenant_id, fascicolo_id, oggetto, lettore,
                                         versione=versione, stato=stato, esito=esito, durata_ms=durata_ms)
            if claim is not None:
                _prenotazioni.concludi(conn, self, claim, stato, esito)
            return result

    def _salva_ricevuta(self, tenant_id: str, fascicolo_id: str, oggetto: Oggetto, lettore: str, *, versione: str | None = None, stato: str = "letto", esito: dict[str, Any] | None = None, durata_ms: int = 0) -> Lettura:
        lettore = _lettore(lettore)
        if stato not in STATI_LETTURA:
            raise RegistroLettureError("Stato di lettura non valido.")
        # La sola dimensione non identifica il contenuto: due file diversi
        # possono avere lo stesso numero di byte. Senza un digest affidabile
        # non possiamo confermare una lettura né riutilizzarla in seguito.
        if stato == "letto":
            digest = str(oggetto.sha256 or oggetto.sha256_archivio or "").strip()
            if len(digest) != 64 or not all(char in "0123456789abcdefABCDEF" for char in digest):
                raise RegistroLettureError("Impronta SHA-256 assente o non valida: lettura non confermata.")
        versione_corrente = versione if versione is not None else versione_lettore(lettore)
        tenant = _testo(tenant_id)
        adesso = _adesso()
        tipo, oggetto_id, digest = _tipo(oggetto.tipo), _testo(oggetto.oggetto_id), oggetto.impronta
        with self.connection() as conn:
            conn.execute(
                'INSERT INTO letture (id,tenant_id,fascicolo_id,tipo,oggetto_id,sha256,lettore,'
                'versione_lettore,stato,esito_json,durata_ms,letto_il,aggiornato_il) '
                'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) '
                'ON CONFLICT(tenant_id,fascicolo_id,tipo,oggetto_id,sha256,lettore) DO UPDATE SET '
                'versione_lettore=excluded.versione_lettore,stato=excluded.stato,esito_json=excluded.esito_json,'
                'durata_ms=excluded.durata_ms,letto_il=excluded.letto_il,aggiornato_il=excluded.aggiornato_il',
                (_nuovo_id("let"),tenant,_testo(fascicolo_id),tipo,oggetto_id,digest,lettore,
                 str(versione_corrente or ""),stato,_json(esito or {}),int(durata_ms or 0),adesso,adesso),
            )
        return Lettura(tipo=tipo, oggetto_id=oggetto_id, sha256=digest, lettore=lettore, versione_lettore=str(versione_corrente or ""), stato=stato, esito=dict(esito or {}), durata_ms=int(durata_ms or 0), letto_il=adesso)

    def registra_controllo_metadati(self, tenant_id: str, fascicolo_id: str, oggetto: Oggetto, *, versione: str, esito: dict[str, Any]) -> None:
        """Checkpoint puntuale sul testo già letto; preserva stato e data della lettura."""
        key = (_testo(tenant_id), _testo(fascicolo_id), _tipo(oggetto.tipo), _testo(oggetto.oggetto_id), oggetto.impronta, "motore_documenti")
        for _ in range(3):
            with self.connection() as conn:
                row = conn.execute(
                    'SELECT id,esito_json FROM "letture" WHERE tenant_id=? AND fascicolo_id=? AND tipo=? AND oggetto_id=? AND sha256=? AND lettore=? AND stato=?',
                    (*key, "letto"),
                ).fetchone()
                if row is None:
                    raise RegistroLettureError("Lettura corrente assente: controllo metadati non confermato.")
                previous = row["esito_json"]
                payload = _carica_json(previous, {})
                payload["controllo_metadati"] = {"versione": versione, **esito}
                updated = conn.execute(
                    'UPDATE "letture" SET esito_json=?,aggiornato_il=? WHERE id=? AND tenant_id=? AND esito_json=? RETURNING id',
                    (_json(payload), _adesso(), row["id"], key[0], previous),
                ).fetchone()
                if updated is not None:
                    return
        raise RegistroLettureError("Lettura modificata contemporaneamente: controllo metadati da riprendere.")

    def segna_letti(self, tenant_id: str, fascicolo_id: str, oggetti: Iterable[Oggetto], lettore: str, *, versione: str | None = None, stato: str = "letto", esito: dict[str, Any] | None = None) -> int:
        conteggio = 0
        for oggetto in oggetti:
            self.segna_letto(tenant_id, fascicolo_id, oggetto, lettore, versione=versione, stato=stato, esito=esito)
            conteggio += 1
        return conteggio

    # ---- stato del fascicolo per lettore -------------------------------------

    def impronta_fascicolo(self, tenant_id: str, fascicolo_id: str, lettore: str) -> dict[str, Any]:
        righe = self._seleziona("letture_fascicoli", "tenant_id = ? AND fascicolo_id = ? AND lettore = ?", (_testo(tenant_id), _testo(fascicolo_id), _lettore(lettore)))
        return righe[0] if righe else {}

    def righe_fascicoli(self, tenant_id: str, *, lettore: str = "") -> list[dict[str, Any]]:
        """Lo stato registrato di tutti i fascicoli, in una lettura sola.

        Serve a guardare lo studio intero senza aprire un fascicolo alla volta:
        con trecento fascicoli, chiedere riga per riga significa trecento
        interrogazioni e nessuna risposta utile prima di qualche minuto.
        """
        if _testo(lettore):
            return self._seleziona(
                "letture_fascicoli", "tenant_id = ? AND lettore = ?",
                (_testo(tenant_id), _lettore(lettore)), ordine="fascicolo_id",
            )
        return self._seleziona("letture_fascicoli", "tenant_id = ?", (_testo(tenant_id),), ordine="fascicolo_id")

    def conteggi_letture(self, tenant_id: str, *, lettore: str = "") -> dict[str, dict[str, int]]:
        """Quante letture per fascicolo, divise per stato, in una lettura sola."""
        filtro = "tenant_id = ?"
        parametri: list[Any] = [_testo(tenant_id)]
        if _testo(lettore):
            filtro += " AND lettore = ?"
            parametri.append(_lettore(lettore))
        esito: dict[str, dict[str, int]] = {}
        for riga in self._seleziona("letture", filtro, parametri):
            per_fascicolo = esito.setdefault(_testo(riga.get("fascicolo_id")), {})
            stato = _testo(riga.get("stato")) or "letto"
            if errore_storico_scadenze_pdf(riga.get("lettore"), stato, riga.get("esito_json")):
                stato = "errore"
            per_fascicolo[stato] = per_fascicolo.get(stato, 0) + 1
        return esito

    def fascicolo_invariato(self, tenant_id: str, fascicolo_id: str, lettore: str, impronta: str, *, versione: str | None = None) -> bool:
        """Vero se il lettore ha già completato il fascicolo con questa impronta."""
        riga = self.impronta_fascicolo(tenant_id, fascicolo_id, lettore)
        if not riga or str(riga.get("stato") or "") != "completa":
            return False
        return _testo(riga.get("impronta")) == _testo(impronta)

    def segna_fascicolo(self, tenant_id: str, fascicolo_id: str, lettore: str, *, impronta: str, oggetti_totali: int, oggetti_letti: int, stato: str = "completa", versione: str | None = None, esito: dict[str, Any] | None = None, riconferma: bool = False) -> None:
        """La ricevuta del giro del lettore sul fascicolo.

        Un esito identico non si riscrive, salvo ``riconferma``: il giro forzato (per esempio dopo una
        decisione del catalogo) deve lasciare la data del ciclo successiva a ciò che lo ha richiesto.
        """
        lettore = _lettore(lettore)
        if stato not in {"completa", "parziale", "errore"}:
            raise RegistroLettureError("Stato del fascicolo non valido.")
        tenant, fascicolo = _testo(tenant_id), _testo(fascicolo_id)
        valori = {
            "versione_lettore": str(versione if versione is not None else versione_lettore(lettore)), "impronta": _testo(impronta),
            "oggetti_totali": int(oggetti_totali), "oggetti_letti": int(oggetti_letti), "stato": stato, "esito_json": _json(esito or {}), "aggiornato_il": _adesso(),
        }
        with self.pubblicazione_evento() as conn:
            self.verifica_evento_corrente(conn, tenant_id=tenant, fascicolo_id=fascicolo)
            esistente = conn.execute(
                f"SELECT * FROM {self._tabella('letture_fascicoli')} WHERE {self._filtro('tenant_id = ? AND fascicolo_id = ? AND lettore = ?')}", (tenant, fascicolo, lettore)
            ).fetchone()
            if esistente:
                precedente = _riga(esistente)
                if not riconferma and all(precedente.get(campo) == valore for campo, valore in valori.items() if campo != "aggiornato_il"):
                    return  # stesso esito: nessuna scrittura o nuova revisione del fascicolo
                self._aggiorna(conn, "letture_fascicoli", valori, "tenant_id = ? AND fascicolo_id = ? AND lettore = ?", (tenant, fascicolo, lettore))
            else:
                self._inserisci(conn, "letture_fascicoli", {"id": _nuovo_id("lf"), "tenant_id": tenant, "fascicolo_id": fascicolo, "lettore": lettore, **valori})

    def stato_fascicolo(self, tenant_id: str, fascicolo_id: str, *, lettori: Iterable[str] | None = None,
                        letture_salvate: Iterable[Lettura] | None = None) -> StatoFascicolo:
        tenant, fascicolo = _testo(tenant_id), _testo(fascicolo_id)
        oggetti = self.oggetti(tenant, fascicolo)
        letture = self.letture(tenant, fascicolo) if letture_salvate is None else letture_salvate
        per_chiave: dict[tuple[str, str, str, str], Lettura] = {(lettura.tipo, lettura.oggetto_id, lettura.sha256, lettura.lettore): lettura for lettura in letture}
        precedenti = {(lettura.tipo, lettura.oggetto_id, lettura.lettore) for lettura in per_chiave.values()}
        elenco_lettori = [_lettore(nome) for nome in (lettori if lettori is not None else LETTORI)]
        stati: list[StatoLettore] = []
        per_oggetto: list[dict[str, Any]] = []
        stato_oggetti: dict[tuple[str, str], dict[str, str]] = {(o.tipo, o.oggetto_id): {} for o in oggetti}
        tutto_letto = True
        impronta_corrente = impronta_inventario(oggetti)
        for lettore in elenco_lettori:
            versione = versione_lettore(lettore)
            letti = errori = mancanti = 0
            ultima = ""
            tipi = set(tipi_lettore(lettore))
            propri = [o for o in oggetti if o.tipo in tipi and applicabile_lettore(lettore, o.origine)]
            su_richiesta = su_richiesta_lettore(lettore)
            if livello_lettore(lettore) == "fascicolo":
                # Il lettore esamina il fascicolo intero: conta l'impronta dell'ultimo giro completo.
                riga = self.impronta_fascicolo(tenant, fascicolo, lettore)
                impronta_propria = impronta_inventario(propri)
                completa = bool(riga) and str(riga.get("stato") or "") == "completa" and _testo(riga.get("impronta")) in {impronta_propria, impronta_corrente}
                if su_richiesta and not riga:
                    # Il lettore non ha mai avuto lavoro su questo fascicolo: nulla è suo da leggere.
                    stati.append(StatoLettore(lettore=lettore, etichetta=etichetta_lettore(lettore), versione=versione, letti=0, da_leggere=0, errori=0, ultima_lettura="", completa=True))
                    continue
                if propri and not completa:
                    tutto_letto = False
                ultima = str(riga.get("aggiornato_il") or "") if riga else ""
                stati.append(StatoLettore(lettore=lettore, etichetta=etichetta_lettore(lettore), versione=versione, letti=len(propri) if completa else 0, da_leggere=0 if completa or not propri else len(propri), errori=0, ultima_lettura=ultima, completa=completa or not propri))
                for oggetto in propri:
                    stato_oggetti[(oggetto.tipo, oggetto.oggetto_id)][lettore] = "letto" if completa else "da_leggere"
                continue
            for oggetto in propri:
                lettura = per_chiave.get((oggetto.tipo, oggetto.oggetto_id, oggetto.impronta, lettore))
                if lettura is None and su_richiesta and (oggetto.tipo, oggetto.oggetto_id, lettore) not in precedenti:
                    continue  # mai richiesto; una revisione cambiata di una fonte già letta resta dovuta
                if lettura is None:
                    stato = "da_leggere"
                    mancanti += 1
                elif lettura.stato == "letto":
                    stato = "letto"
                    letti += 1
                    ultima = max(ultima, lettura.letto_il)
                elif lettura.stato == "non_leggibile":
                    stato = "non_leggibile"
                    errori += 1
                else:
                    stato = lettura.stato
                    errori += 1 if lettura.stato == "errore" else 0
                    mancanti += 1 if lettura.stato == "in_corso" else 0
                stato_oggetti[(oggetto.tipo, oggetto.oggetto_id)][lettore] = stato
            completa = mancanti == 0 and errori == 0
            if propri and not completa:
                tutto_letto = False
            stati.append(StatoLettore(lettore=lettore, etichetta=etichetta_lettore(lettore), versione=versione, letti=letti, da_leggere=mancanti, errori=errori, ultima_lettura=ultima, completa=completa))
        for oggetto in oggetti:
            per_oggetto.append({**oggetto.to_dict(), "letture": dict(stato_oggetti[(oggetto.tipo, oggetto.oggetto_id)])})
        anomalie = len(self.anomalie(tenant, fascicolo, stato="aperta"))
        return StatoFascicolo(fascicolo_id=fascicolo, impronta=impronta_inventario(oggetti), oggetti=len(oggetti), lettori=stati, per_oggetto=per_oggetto, anomalie_aperte=anomalie, tutto_letto=tutto_letto)


    # ---- cache persistente payload lettura -----------------------------------

    def payload_cache_get(self, tenant_id: str, fascicolo_id: str, cache_key: str, *, now: str | None = None) -> str | None:
        """Payload JSON già calcolato per la Lettura del fascicolo, se non scaduto."""
        tenant, fascicolo, key = _testo(tenant_id), _testo(fascicolo_id), _testo(cache_key)
        if not tenant or not fascicolo or not key:
            return None
        righe = self._seleziona("letture_payload_cache", "tenant_id = ? AND fascicolo_id = ? AND cache_key = ?", (tenant, fascicolo, key))
        if not righe:
            return None
        riga = righe[0]
        expires_at = _testo(riga.get("expires_at"))
        if expires_at and expires_at < _testo(now or _adesso()):
            self.payload_cache_delete(tenant, fascicolo, cache_key=key)
            return None
        return _testo(riga.get("payload_json"))

    def payload_cache_set(self, tenant_id: str, fascicolo_id: str, cache_key: str, payload_json: str, *, expires_at: str) -> None:
        tenant, fascicolo, key = _testo(tenant_id), _testo(fascicolo_id), _testo(cache_key)
        if not tenant or not fascicolo or not key:
            return
        adesso = _adesso()
        valori = {
            "payload_json": str(payload_json or "{}"),
            "expires_at": _testo(expires_at),
            "aggiornato_il": adesso,
        }
        with self.connection() as conn:
            # Le chiavi includono la revisione: quelle scadute non verranno più richieste.
            conn.execute(
                f"DELETE FROM {self._tabella('letture_payload_cache')} "
                "WHERE tenant_id = ? AND fascicolo_id = ? AND expires_at <> '' AND expires_at < ?",
                (tenant, fascicolo, adesso),
            )
            esistente = conn.execute(
                f"SELECT id FROM {self._tabella('letture_payload_cache')} WHERE {self._filtro('tenant_id = ? AND fascicolo_id = ? AND cache_key = ?')}",
                (tenant, fascicolo, key),
            ).fetchone()
            if esistente:
                self._aggiorna(conn, "letture_payload_cache", valori, "tenant_id = ? AND fascicolo_id = ? AND cache_key = ?", (tenant, fascicolo, key))
            else:
                self._inserisci(conn, "letture_payload_cache", {
                    "id": _nuovo_id("lpc"), "tenant_id": tenant, "fascicolo_id": fascicolo, "cache_key": key,
                    "creato_il": adesso, **valori,
                })

    def payload_cache_delete(self, tenant_id: str, fascicolo_id: str, *, cache_key: str = "") -> int:
        tenant, fascicolo, key = _testo(tenant_id), _testo(fascicolo_id), _testo(cache_key)
        if not tenant or not fascicolo:
            return 0
        with self.connection() as conn:
            if key:
                cur = conn.execute(
                    f"DELETE FROM {self._tabella('letture_payload_cache')} WHERE {self._filtro('tenant_id = ? AND fascicolo_id = ? AND cache_key = ?')}",
                    (tenant, fascicolo, key),
                )
            else:
                cur = conn.execute(
                    f"DELETE FROM {self._tabella('letture_payload_cache')} WHERE {self._filtro('tenant_id = ? AND fascicolo_id = ?')}",
                    (tenant, fascicolo),
                )
        return int(getattr(cur, "rowcount", 0) or 0)

    # ---- coda persistente delle letture puntuali -------------------------------

    def _require_event_retry(self, conn):
        if not getattr(self, '_event_retry_prepared', False):
            require_prepared(conn, postgres=self.backend_kind == 'postgres')
            self._event_retry_prepared = True

    def esito_evento(self, tenant_id: str, fascicolo_id: str) -> dict[str, Any]:
        """Stato ed esito corrente, senza leggere documenti o avviare lavori."""
        with self.connection() as conn:
            self._require_event_retry(conn)
            row = conn.execute(
                'SELECT stato,generation,attempts,available_at,last_error,last_error_code FROM letture_eventi '
                'WHERE tenant_id=? AND fascicolo_id=?', (_testo(tenant_id), _testo(fascicolo_id)),
            ).fetchone()
        result = dict(row) if row else dict(stato='idle',generation=0,attempts=0,available_at='',last_error='',last_error_code='')
        if result['stato'] == 'idle' and result['last_error']:
            result['stato'] = 'failed'
        return result

    def azzera_errore_evento(self, tenant_id: str, fascicolo_id: str) -> bool:
        """Un giro successivo ha letto tutto il fascicolo: l'errore di un tentativo precedente non vale più.

        Senza questa chiusura il pannello mostrava «elaborazione automatica non conclusa» per sempre, anche a
        fascicolo letto per intero dal giro ordinario.
        """
        with self.connection() as conn:
            self._require_event_retry(conn)
            self._prepare_live_write(conn)
            cursore = conn.execute(
                "UPDATE letture_eventi SET last_error='', last_error_code='', attempts=0, aggiornato_il=? "
                "WHERE tenant_id=? AND fascicolo_id=? AND stato='idle' AND last_error<>''",
                (_adesso(), _testo(tenant_id), _testo(fascicolo_id)),
            )
            return cursore.fetchone() is not None

    def stato_evento(self, tenant_id: str, fascicolo_id: str) -> str:
        return self.esito_evento(tenant_id, fascicolo_id)['stato']

    def accoda_evento(self, tenant_id: str, fascicolo_id: str, *, forza: bool = False, presidi: bool = False,
                      prioritario: bool = False, solo_se_fermo: bool = False) -> int:
        """Registra una generazione per un solo fascicolo, anche se è già in lavoro.

        ``prioritario``: l'evento nasce da un'azione dell'avvocato (documento caricato o modificato, PEC
        collegata) e passa davanti agli eventi di recupero e riletture di massa.
        """
        tenant, fascicolo = _testo(tenant_id), _testo(fascicolo_id)
        if not tenant or not fascicolo:
            return 0
        adesso = _adesso()
        with self.connection() as conn:
            return self._accoda_evento_conn(conn, tenant, fascicolo, forza, adesso, presidi=presidi, prioritario=prioritario, solo_se_fermo=solo_se_fermo)

    def richiedi_recupero(self, tenant_id: str, fascicolo_id: str, *, generation: int) -> dict[str, Any]:
        """Nuova richiesta esplicita: bersagli negativi correnti, mai i successi."""
        from .recuperi import prepara_conn
        tenant, fascicolo = _testo(tenant_id), _testo(fascicolo_id)
        if not tenant or not fascicolo or type(generation) is not int or generation < 0:
            raise RegistroLettureError("Contesto o generazione del recupero non validi.")
        now = _adesso()
        with self.transazione_pubblicazione() as conn:
            self._require_event_retry(conn)
            self._prepare_live_write(conn)
            row = conn.execute(
                "INSERT INTO letture_eventi(id,tenant_id,fascicolo_id,generation,stato,creato_il,aggiornato_il) "
                "SELECT ?,?,?,1,'pending',?,? WHERE ?=0 OR EXISTS "
                "(SELECT 1 FROM letture_eventi WHERE tenant_id=? AND fascicolo_id=?) "
                "ON CONFLICT(tenant_id,fascicolo_id) DO UPDATE SET generation=letture_eventi.generation+1,"
                "stato='pending',attempts=0,available_at='',last_error='',last_error_code='',"
                "worker_id='',lease_until='',claimed_force=0,claimed_presidi=0,aggiornato_il=excluded.aggiornato_il "
                "WHERE letture_eventi.stato='idle' AND letture_eventi.generation=? RETURNING generation",
                (_nuovo_id('lev'),tenant,fascicolo,now,now,generation,tenant,fascicolo,generation)).fetchone()
            if row is not None:
                prepara_conn(self, conn, tenant, fascicolo, int(row["generation"]))
        return self.esito_evento(tenant, fascicolo)

    def richiedi_recupero_lettore(self, tenant_id: str, fascicolo_id: str, lettore: str, *,
                                  tipi: Iterable[str] = ("documento",), solo_interrotte: bool = False,
                                  oggetti: Iterable[str] | None = None) -> dict[str, int]:
        """«Riprova errori»: bersagli delle sole fonti in errore di un lettore, anche con un evento in attesa.

        Non cambia lo stato né la generazione dell'evento del fascicolo e non riapre i successi: chi legge
        (richiesta o worker) trova i bersagli in ``letture_lavori`` e prenota soltanto quelli.
        """
        from .recuperi import richiedi_lettore
        tenant, fascicolo = _testo(tenant_id), _testo(fascicolo_id)
        if not tenant or not fascicolo:
            raise RegistroLettureError("Contesto del recupero non valido.")
        with self.transazione_pubblicazione() as conn:
            self._prepare_live_write(conn)
            return richiedi_lettore(self, conn, tenant, fascicolo, _lettore(lettore), tuple(_tipo(t) for t in tipi),
                                    solo_interrotte=solo_interrotte,
                                    oggetti=None if oggetti is None else {_testo(o) for o in oggetti})

    def fascicoli_con_letture_interrotte(self, tenant_id: str, lettore: str, *, limite: int = 4) -> list[str]:
        """Fascicoli con letture non concluse ancora da riprendere (recupero notturno), senza aprire file."""
        from .recuperi import fascicoli_con_letture_interrotte
        return fascicoli_con_letture_interrotte(self, _testo(tenant_id), _lettore(lettore), limite=limite)

    def presidi_in_corso(self, tenant_id: str, fascicolo_id: str) -> bool:
        """Il riscontro condiviso dei soli controlli richiesti, senza leggere fonti."""
        with self.connection() as conn:
            row = conn.execute(
                'SELECT stato,pending_presidi,claimed_presidi FROM "letture_eventi" WHERE tenant_id=? AND fascicolo_id=?',
                (_testo(tenant_id), _testo(fascicolo_id)),
            ).fetchone()
        return bool(row and row["stato"] in {"pending", "running"} and (row["pending_presidi"] or row["claimed_presidi"]))

    def _accoda_evento_conn(self, conn: Any, tenant: str, fascicolo: str, forza: bool, adesso: str, *, presidi: bool = False,
                            prioritario: bool = False, solo_se_fermo: bool = False) -> int:
        self._require_event_retry(conn)
        self._prepare_live_write(conn)
        aggiornato = conn.execute(
                'INSERT INTO "letture_eventi" '
                '(id, tenant_id, fascicolo_id, generation, claimed_generation, stato, pending_force, claimed_force, pending_presidi, claimed_presidi, priorita, worker_id, lease_until, creato_il, aggiornato_il) '
                'VALUES (?, ?, ?, 1, 0, \'pending\', ?, 0, ?, 0, ?, \'\', \'\', ?, ?) '
                'ON CONFLICT (tenant_id, fascicolo_id) DO UPDATE SET '
                'generation = letture_eventi.generation + 1, '
                'stato = CASE WHEN letture_eventi.stato = \'running\' THEN \'running\' ELSE \'pending\' END, '
                'pending_force = CASE WHEN letture_eventi.pending_force = 1 OR excluded.pending_force = 1 THEN 1 ELSE 0 END, '
                'pending_presidi = CASE WHEN letture_eventi.pending_presidi = 1 OR excluded.pending_presidi = 1 THEN 1 ELSE 0 END, '
                'priorita = CASE WHEN letture_eventi.priorita = 1 OR excluded.priorita = 1 THEN 1 ELSE 0 END, '
                "attempts=0, available_at='', last_error='', last_error_code='', "
                # Un evento già in coda conserva il suo posto: la coda si serve per aggiornato_il e
                # riaccodarlo a ogni apertura del fascicolo lo rimandava in fondo per sempre
                # (verifica del 03/11/2026: fascicoli «in coda» dal 21/09 e dal 13/10).
                'aggiornato_il = CASE WHEN letture_eventi.stato = \'pending\' THEN letture_eventi.aggiornato_il '
                'ELSE excluded.aggiornato_il END '"WHERE ?=0 OR letture_eventi.stato='idle'",
                (_nuovo_id("lev"), tenant, fascicolo, 1 if forza else 0, 1 if presidi else 0, 1 if prioritario else 0, adesso, adesso, int(solo_se_fermo)),
            )
        if solo_se_fermo and aggiornato.rowcount == 0:
            return 0
        riga = conn.execute(
                'SELECT generation FROM "letture_eventi" WHERE tenant_id = ? AND fascicolo_id = ?',
                (tenant, fascicolo),
            ).fetchone()
        if forza and riga:
            from .recuperi import prepara_conn
            prepara_conn(self, conn, tenant, fascicolo, int(riga["generation"]))
        return int(riga["generation"] if riga else 0)

    def accoda_testo_ocr(self, tenant_id: str, fascicolo_id: str, oggetto: Oggetto) -> int:
        """Riapre soltanto il documento OCR e accoda il contesto dello studio, atomicamente."""
        tenant, fascicolo = _testo(tenant_id), _testo(fascicolo_id)
        if not tenant or not fascicolo:
            raise RegistroLettureError("Contesto studio o fascicolo assente per il testo OCR.")
        adesso = _adesso()
        with self.transazione_pubblicazione() as conn:
            self.verifica_evento_corrente(conn, tenant_id=tenant, fascicolo_id=fascicolo)
            row = conn.execute(
                'SELECT sha256,sha256_archivio,dimensione FROM "letture_oggetti" WHERE tenant_id=? AND fascicolo_id=? '
                'AND tipo=? AND oggetto_id=? AND presente=1' + (' FOR UPDATE' if self._pg is not None else ''),
                (tenant, fascicolo, oggetto.tipo, oggetto.oggetto_id),
            ).fetchone()
            if row is None:
                raise RegistroLettureError("Documento OCR non presente nel fascicolo dello studio.")
            if impronta_oggetto(dict(row)) != oggetto.impronta:
                raise RegistroLettureError("La fonte OCR è stata sostituita: nessuna lettura corrente sovrascritta.")
            self._prepare_live_write(conn)
            conn.execute(
                'INSERT INTO "letture" (id,tenant_id,fascicolo_id,tipo,oggetto_id,sha256,lettore,'
                'versione_lettore,stato,esito_json,durata_ms,letto_il,aggiornato_il) '
                'VALUES (?,?,?,?,?,?,?,?,?,?,0,?,?) '
                'ON CONFLICT (tenant_id,fascicolo_id,tipo,oggetto_id,sha256,lettore) DO UPDATE SET '
                'stato=excluded.stato,esito_json=excluded.esito_json,aggiornato_il=excluded.aggiornato_il '
                "WHERE letture.stato<>'letto'",
                (_nuovo_id("let"), tenant, fascicolo, oggetto.tipo, oggetto.oggetto_id,
                 oggetto.impronta, "motore_documenti", versione_lettore("motore_documenti"),
                 "in_corso", _json({"origine": "ocr", "motivo": "Testo pronto: verifica nel contesto del fascicolo in attesa."}), adesso, adesso),
            )
            # Nuovo testo OCR verificato: rende riprendibile soltanto il motore
            # di questa fonte. Non riapre successi né altri documenti.
            conn.execute("UPDATE letture_lavori SET stato='pending',token='',lease_until='',"
                         "ultimo_errore='',disponibile_dal='',aggiornato_il=? WHERE "
                         "tenant_id=? AND fascicolo_id=? AND tipo=? AND oggetto_id=? AND sha256=? "
                         "AND lettore='motore_documenti' AND stato='failed' AND NOT EXISTS ("
                         "SELECT 1 FROM letture WHERE tenant_id=? AND fascicolo_id=? AND tipo=? "
                         "AND oggetto_id=? AND sha256=? AND lettore='motore_documenti' AND stato='letto')",
                         (adesso, tenant, fascicolo, oggetto.tipo, oggetto.oggetto_id, oggetto.impronta,
                          tenant, fascicolo, oggetto.tipo, oggetto.oggetto_id, oggetto.impronta))
            return self._accoda_evento_conn(conn, tenant, fascicolo, False, adesso, presidi=True)

    def riapri_lettura(self, tenant_id: str, fascicolo_id: str, oggetto: Oggetto, lettore: str, *, motivo: str) -> bool:
        """Riapre una sola lettura riuscita perché una regola nuova la legge diversamente (rilettura mirata).

        Solo se la fonte è ancora presente con la stessa impronta e la lettura è «letto»: la riga torna
        «in_corso» con il motivo e ``rilettura_mirata`` (si rilegge dal testo salvato). La versione resta
        quella registrata finché la rilettura non la riscrive. Le decisioni dell'avvocato sui fatti
        restano (``registra_fatti``). Nessun evento accodato: chi riapre legge nello stesso giro.
        """
        tenant, fascicolo, lettore = _testo(tenant_id), _testo(fascicolo_id), _lettore(lettore)
        if not tenant or not fascicolo:
            return False
        adesso = _adesso()
        with self.connection() as conn:
            row = conn.execute(
                'SELECT sha256,sha256_archivio,dimensione FROM "letture_oggetti" WHERE tenant_id=? AND fascicolo_id=? '
                'AND tipo=? AND oggetto_id=? AND presente=1',
                (tenant, fascicolo, oggetto.tipo, oggetto.oggetto_id),
            ).fetchone()
            if row is None or impronta_oggetto(dict(row)) != oggetto.impronta:
                return False
            self._prepare_live_write(conn)
            cursore = conn.execute(
                'UPDATE "letture" SET stato=?, esito_json=?, aggiornato_il=? WHERE tenant_id=? AND fascicolo_id=? '
                'AND tipo=? AND oggetto_id=? AND sha256=? AND lettore=? AND stato=? RETURNING "id"',
                ("in_corso", _json({"rilettura_mirata": True, "motivo": _testo(motivo)[:300]}), adesso,
                 tenant, fascicolo, oggetto.tipo, oggetto.oggetto_id, oggetto.impronta, lettore, "letto"),
            )
            return cursore.fetchone() is not None

    def reclama_evento(self, tenant_id: str, fascicolo_id: str, worker_id: str, *, lease_seconds: int = LEASE_SECONDS) -> dict[str, Any] | None:
        """Prenota la lettura del fascicolo per un lavoratore, con una scadenza (lease).

        Il budget di tre tentativi conta solo i giri falliti senza avanzamento. Una
        prenotazione scaduta perché il servizio è stato riavviato non è un tentativo
        fallito (fino a ``MAX_INTERRUZIONI`` per generazione): i documenti già letti
        sono salvati e il giro riprende da lì.
        """
        tenant, fascicolo, worker = _testo(tenant_id), _testo(fascicolo_id), _testo(worker_id)
        if not tenant or not fascicolo or not worker:
            return None
        now = _adesso()
        with self.connection() as conn:
            self._require_event_retry(conn)
            if self.backend_kind != 'postgres' and not conn.in_transaction:
                conn.execute('BEGIN IMMEDIATE')
            self._prepare_live_write(conn)
            row = conn.execute('SELECT * FROM letture_eventi WHERE tenant_id=? AND fascicolo_id=?'
                               + (' FOR UPDATE' if self.backend_kind == 'postgres' else ''), (tenant,fascicolo)).fetchone()
            if row is None:
                return None
            expired = row['stato'] == 'running' and row['lease_until'] < now
            eligible = row['stato'] == 'pending' and (not row['available_at'] or row['available_at'] <= now)
            if not expired and not eligible:
                return None
            attempts = int(row['attempts'])
            if expired:
                conn.execute("UPDATE letture_eventi_esiti SET stato='expired',error_code='LeaseExpired',"
                             "errore='Il servizio di lettura si è interrotto prima della fine del giro.',concluso_il=? WHERE tenant_id=? AND fascicolo_id=? "
                             "AND worker_id=? AND generation=? AND stato='running'",
                             (now,tenant,fascicolo,row['worker_id'],int(row['claimed_generation'])))
                interruzioni = conn.execute("SELECT COUNT(*) AS n FROM letture_eventi_esiti WHERE tenant_id=? AND fascicolo_id=? "
                                            "AND generation=? AND stato='expired'",
                                            (tenant,fascicolo,int(row['claimed_generation']))).fetchone()
                if int(interruzioni['n'] or 0) <= MAX_INTERRUZIONI:
                    # Riavvio o deploy: il tentativo prenotato non si è concluso, non è fallito.
                    attempts = max(0, attempts - 1)
            if attempts >= MAX_ATTEMPTS:
                conn.execute("UPDATE letture_eventi SET stato='idle',worker_id='',lease_until='',available_at='',attempts=?,"
                             "pending_force=CASE WHEN claimed_force=1 THEN 1 ELSE pending_force END,"
                             "pending_presidi=CASE WHEN claimed_presidi=1 THEN 1 ELSE pending_presidi END,"
                             "claimed_force=0,claimed_presidi=0,last_error=?,"
                             "last_error_code='LeaseExpired',aggiornato_il=? WHERE tenant_id=? AND fascicolo_id=?",
                             (attempts,ERRORE_SOSPESA,now,tenant,fascicolo))
                return None
            attempt = attempts + 1
            claimed = conn.execute("UPDATE letture_eventi SET stato='running',claimed_generation=generation,attempts=?,priorita=0,"
                "claimed_force=CASE WHEN pending_force=1 OR (stato='running' AND claimed_force=1) THEN 1 ELSE 0 END,pending_force=0,"
                "claimed_presidi=CASE WHEN pending_presidi=1 OR (stato='running' AND claimed_presidi=1) THEN 1 ELSE 0 END,pending_presidi=0,"
                "worker_id=?,lease_until=?,available_at='',aggiornato_il=? WHERE tenant_id=? AND fascicolo_id=? "
                'RETURNING claimed_generation,claimed_force,claimed_presidi',
                (attempt,worker,deadline(now,max(60,int(lease_seconds))),now,tenant,fascicolo)).fetchone()
            if claimed["claimed_force"]:
                from .recuperi import prepara_conn
                prepara_conn(self, conn, tenant, fascicolo, int(claimed["claimed_generation"]))
            # Lo storico numera le prenotazioni della generazione: dopo un riavvio
            # o un giro che avanza il budget torna indietro, il numero no.
            progressivo = conn.execute('SELECT COALESCE(MAX(attempt),0) AS n FROM letture_eventi_esiti '
                                       'WHERE tenant_id=? AND fascicolo_id=? AND generation=?',
                                       (tenant,fascicolo,int(claimed['claimed_generation']))).fetchone()
            conn.execute('INSERT INTO letture_eventi_esiti '
                '(id,tenant_id,fascicolo_id,generation,attempt,worker_id,stato,iniziato_il) VALUES (?,?,?,?,?,?,?,?)',
                (_nuovo_id('lea'),tenant,fascicolo,int(claimed['claimed_generation']),int(progressivo['n'] or 0) + 1,worker,'running',now))
        result = dict(generation=int(claimed['claimed_generation']),forza=bool(claimed['claimed_force']))
        if claimed['claimed_presidi']:
            result['presidi'] = True
        if row['last_error_code'] == 'PresidiNonDisponibili':
            result['solo_presidi'] = True
        return result

    def rinnova_evento(self, tenant_id: str, fascicolo_id: str, worker_id: str, generation: int, *,
                       lease_seconds: int = LEASE_SECONDS, progresso: bool = False) -> bool:
        """Il lavoratore è vivo: proroga la prenotazione; con ``progresso`` il budget dei tentativi riparte.

        Un giro che ha salvato letture non è un tentativo fallito: i documenti letti
        restano letti e il fascicolo avanza a pezzi. Restituisce False se la
        prenotazione non è più di questo lavoratore.
        """
        tenant, fascicolo, worker = _testo(tenant_id), _testo(fascicolo_id), _testo(worker_id)
        now = _adesso()
        with self.connection() as conn:
            self._require_event_retry(conn)
            self._prepare_live_write(conn)
            row = conn.execute("UPDATE letture_eventi SET lease_until=?,attempts=CASE WHEN ?=1 THEN 0 ELSE attempts END,"
                               "aggiornato_il=? WHERE tenant_id=? AND fascicolo_id=? AND worker_id=? AND claimed_generation=? "
                               "AND stato='running' AND lease_until>? RETURNING fascicolo_id",
                               (deadline(now,max(60,int(lease_seconds))),int(bool(progresso)),now,tenant,fascicolo,worker,int(generation),now)).fetchone()
        return row is not None

    def sospendi_evento(self, tenant_id: str, fascicolo_id: str, worker_id: str, generation: int) -> bool:
        """Chiude la prenotazione a metà lavoro, senza errore: il fascicolo torna in coda e riprende da dove è arrivato.

        Serve al fascicolo grande che ha esaurito il tempo di un turno: libera il posto
        (LETTURE_CONCORRENTI) agli altri fascicoli e al turno successivo legge solo ciò che manca.
        """
        tenant, fascicolo, worker = _testo(tenant_id), _testo(fascicolo_id), _testo(worker_id)
        now = _adesso()
        with self.connection() as conn:
            self._require_event_retry(conn)
            self._prepare_live_write(conn)
            row = conn.execute("UPDATE letture_eventi SET stato='pending',available_at='',attempts=0,last_error='',last_error_code='',"
                               "pending_presidi=CASE WHEN claimed_presidi=1 OR pending_presidi=1 THEN 1 ELSE 0 END,"
                               "worker_id='',lease_until='',claimed_force=0,claimed_presidi=0,aggiornato_il=? "
                               "WHERE tenant_id=? AND fascicolo_id=? AND worker_id=? AND claimed_generation=? AND stato='running' AND lease_until>? "
                               'RETURNING fascicolo_id', (now,tenant,fascicolo,worker,int(generation),now)).fetchone()
            if row is None:
                return False
            conn.execute("UPDATE letture_eventi_esiti SET stato='partial',concluso_il=? "
                         "WHERE tenant_id=? AND fascicolo_id=? AND worker_id=? AND generation=? AND stato='running'",
                         (now,tenant,fascicolo,worker,int(generation)))
        return True

    def riprendi_letture_ferme(self, tenant_id: str, *, limite: int = 20, solo_tempo_esaurito: bool = False,
                               ferme_da_secondi: int = 0) -> list[str]:
        """Rimette in coda i fascicoli fermi in errore, a lotti e senza rileggere ciò che è già letto.

        ``solo_tempo_esaurito``: i soli fascicoli fermati dal vecchio conteggio dei riavvii
        (``ERRORE_TEMPO_STORICO``), da riprendere subito. Altrimenti tutti gli eventi in
        errore fermi da almeno ``ferme_da_secondi``: il nuovo turno notturno con un budget
        nuovo. Idempotente: la ripresa azzera l'errore, una seconda chiamata non trova nulla.
        """
        tenant = _testo(tenant_id)
        now = _adesso()
        # Senza studio (installazione singola) la coda del registro è una sola, come in eventi_da_riprendere.
        condizioni = ("tenant_id=? AND " if tenant else "") + "stato='idle' AND last_error<>''"
        parametri: list[Any] = [tenant] if tenant else []
        if solo_tempo_esaurito:
            condizioni += " AND last_error=?"
            parametri.append(ERRORE_TEMPO_STORICO)
        if ferme_da_secondi > 0:
            condizioni += " AND aggiornato_il<=?"
            parametri.append(deadline(now, -int(ferme_da_secondi)))
        ripresi: list[str] = []
        with self.connection() as conn:
            self._require_event_retry(conn)
            righe = conn.execute('SELECT tenant_id,fascicolo_id,generation FROM letture_eventi WHERE ' + condizioni
                                 + ' ORDER BY aggiornato_il ASC LIMIT ?', (*parametri, max(1, int(limite)))).fetchall()
            if not righe:
                return ripresi
            self._prepare_live_write(conn)
            for riga in righe:
                aggiornata = conn.execute(
                    "UPDATE letture_eventi SET generation=generation+1,stato='pending',attempts=0,available_at='',"
                    "last_error='',last_error_code='',worker_id='',lease_until='',aggiornato_il=? "
                    "WHERE tenant_id=? AND fascicolo_id=? AND generation=? AND stato='idle' AND last_error<>'' "
                    'RETURNING fascicolo_id', (now,riga['tenant_id'],riga['fascicolo_id'],int(riga['generation']))).fetchone()
                if aggiornata is not None:
                    ripresi.append(_testo(aggiornata['fascicolo_id']))
        return ripresi

    def concludi_evento(self, tenant_id: str, fascicolo_id: str, worker_id: str, generation: int, *,
                       riuscito: bool = True, errore: str = '', codice_errore: str = '', terminale: bool = False) -> bool:
        tenant,fascicolo,worker = _testo(tenant_id),_testo(fascicolo_id),_testo(worker_id)
        now = _adesso()
        error = '' if riuscito else (_testo(errore)[:1000] or 'Elaborazione non completata.')
        code = '' if riuscito else (_testo(codice_errore)[:100] or 'ReadingEventFailed')
        with self.transazione_pubblicazione() as conn:
            self._require_event_retry(conn)
            self._prepare_live_write(conn)
            row = conn.execute('SELECT attempts FROM letture_eventi WHERE tenant_id=? AND fascicolo_id=? '
                               "AND worker_id=? AND claimed_generation=? AND stato='running' AND lease_until>?"
                               + (' FOR UPDATE' if self.backend_kind == 'postgres' else ''),
                               (tenant,fascicolo,worker,int(generation),now)).fetchone()
            if row is None:
                raise PrenotazionePersa("Evento non più posseduto: conclusione rifiutata")
            if terminale and not riuscito:
                conn.execute("UPDATE letture_eventi SET attempts=? WHERE tenant_id=? AND fascicolo_id=?",
                             (MAX_ATTEMPTS,tenant,fascicolo))
            next_try = retry_deadline(now,int(row['attempts']))
            updated = conn.execute("UPDATE letture_eventi SET "
                "stato=CASE WHEN generation>claimed_generation THEN 'pending' WHEN ?=1 OR attempts>=? THEN 'idle' ELSE 'pending' END,"
                "available_at=CASE WHEN generation>claimed_generation OR ?=1 OR attempts>=? THEN '' ELSE ? END,"
                "last_error=CASE WHEN generation>claimed_generation THEN '' ELSE ? END,"
                "last_error_code=CASE WHEN generation>claimed_generation THEN '' ELSE ? END,"
                "pending_force=CASE WHEN ?=0 AND claimed_force=1 THEN 1 ELSE pending_force END,"
                "pending_presidi=CASE WHEN ?=0 AND claimed_presidi=1 THEN 1 ELSE pending_presidi END,"
                "attempts=CASE WHEN generation>claimed_generation THEN 0 ELSE attempts END,"
                "worker_id='',lease_until='',claimed_force=0,claimed_presidi=0,aggiornato_il=? "
                'WHERE tenant_id=? AND fascicolo_id=? AND worker_id=? AND claimed_generation=? RETURNING stato',
                (int(riuscito),MAX_ATTEMPTS,int(riuscito),MAX_ATTEMPTS,next_try,error,code,int(riuscito),int(riuscito),
                 now,tenant,fascicolo,worker,int(generation))).fetchone()
            if updated is None:
                raise PrenotazionePersa("Evento sostituito durante la conclusione")
            conn.execute('UPDATE letture_eventi_esiti SET stato=?,error_code=?,errore=?,concluso_il=? '
                         "WHERE tenant_id=? AND fascicolo_id=? AND worker_id=? AND generation=? AND stato='running'",
                         ('succeeded' if riuscito else 'failed',code,error,now,tenant,fascicolo,worker,int(generation)))
        return updated['stato'] == 'pending'

    def eventi_aperti(self, tenant_id: str = '') -> int:
        """Conta il lavoro persistito, incluse le prenotazioni e i tentativi in attesa."""
        tenant = _testo(tenant_id)
        filtro_studio = ' AND tenant_id=?' if tenant else ''
        params = (tenant,) if tenant else ()
        with self.connection() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM letture_eventi WHERE stato IN ('pending','running')" + filtro_studio,
                params,
            ).fetchone()
        return int(row[0])

    def eventi_da_riprendere(self, tenant_id: str = '', *, limite: int = 20, escludi: Iterable[str] = (),
                             solo_prioritari: bool = False) -> list[dict[str, Any]]:
        tenant,now = _testo(tenant_id),_adesso()
        scope = 'tenant_id=? AND ' if tenant else ''
        parameters = ([tenant] if tenant else []) + [MAX_ATTEMPTS,now,now,max(1,int(limite))]
        condizione = ('SELECT * FROM letture_eventi WHERE ' + scope +
                      "((stato='pending' AND attempts<? AND (available_at='' OR available_at<=?)) "
                      "OR (stato='running' AND lease_until<?))")
        esclusi = tuple(escludi)
        if esclusi:
            condizione += " AND fascicolo_id NOT IN (" + ",".join("?" for _ in esclusi) + ")"
            parameters[-1:-1] = esclusi
        with self.connection() as conn:
            self._require_event_retry(conn)
            # Prima i documenti e le PEC dell'avvocato (priorita=1), poi il resto per anzianità. Senza fame:
            # con almeno due posti uno va sempre all'evento più vecchio, e la priorità vale una sola prenotazione.
            limite_n = max(1, int(limite))
            prioritari = conn.execute(condizione + " AND priorita=1 ORDER BY aggiornato_il ASC LIMIT ?",
                                      tuple(parameters[:-1]) + (limite_n if solo_prioritari else max(1, limite_n - 1),)).fetchall()
            if solo_prioritari:
                return [_riga(row) for row in prioritari]
            ordinari = conn.execute(condizione + " ORDER BY aggiornato_il ASC LIMIT ?",
                                    tuple(parameters[:-1]) + (limite_n,)).fetchall()
        scelti: list[Any] = []
        visti: set[tuple[str, str]] = set()
        for row in [*prioritari, *ordinari]:
            chiave = (row["tenant_id"], row["fascicolo_id"])
            if chiave not in visti and len(scelti) < limite_n:
                visti.add(chiave)
                scelti.append(row)
        if limite_n > 1 and ordinari and (ordinari[0]["tenant_id"], ordinari[0]["fascicolo_id"]) not in {(r["tenant_id"], r["fascicolo_id"]) for r in scelti}:
            scelti[-1] = ordinari[0]
        return [_riga(row) for row in scelti]

    # ---- viste dell'avvocato ---------------------------------------------------

    def novita_e_segna_visto(self, tenant_id: str, fascicolo_id: str, utente_id: str, *, segna: bool = True) -> dict[str, Any]:
        """Confronta l'inventario con l'ultima versione consultata da questo utente."""
        tenant, fascicolo, utente = _testo(tenant_id), _testo(fascicolo_id), _testo(utente_id)
        oggetti = self.oggetti(tenant, fascicolo)
        righe = self._seleziona("letture_viste", "tenant_id = ? AND fascicolo_id = ? AND utente_id = ?", (tenant, fascicolo, utente))
        precedente = righe[0] if righe else {}
        visti = {}
        for voce in _carica_json(precedente.get("inventario_json"), []) or []:
            if isinstance(voce, dict):
                visti[(str(voce.get("tipo") or ""), str(voce.get("oggetto_id") or ""))] = str(voce.get("impronta") or "")
        nuovi = [o.to_dict() for o in oggetti if (o.tipo, o.oggetto_id) not in visti]
        cambiati = [o.to_dict() for o in oggetti if (o.tipo, o.oggetto_id) in visti and visti[(o.tipo, o.oggetto_id)] not in {o.impronta, o.sha256_archivio}]
        presenti = {(o.tipo, o.oggetto_id) for o in oggetti}
        rimossi = [{"tipo": tipo, "oggetto_id": oggetto_id} for (tipo, oggetto_id) in visti if (tipo, oggetto_id) not in presenti]
        prima_vista = not precedente
        if segna and (prima_vista or nuovi or cambiati or rimossi):
            inventario = [{"tipo": o.tipo, "oggetto_id": o.oggetto_id, "impronta": o.impronta} for o in oggetti]
            valori = {"impronta": impronta_inventario(oggetti), "inventario_json": _json(inventario), "visto_il": _adesso()}
            with self.connection() as conn:
                if precedente:
                    self._aggiorna(conn, "letture_viste", valori, "tenant_id = ? AND fascicolo_id = ? AND utente_id = ?", (tenant, fascicolo, utente))
                else:
                    self._inserisci(conn, "letture_viste", {"id": _nuovo_id("vis"), "tenant_id": tenant, "fascicolo_id": fascicolo, "utente_id": utente, **valori})
        return {
            "prima_vista": prima_vista,
            "visto_il": str(precedente.get("visto_il") or ""),
            "nuovi": [] if prima_vista else nuovi,
            "cambiati": cambiati,
            "rimossi": rimossi,
        }

    # ---- anomalie -------------------------------------------------------------

    def registra_anomalie(self, tenant_id: str, fascicolo_id: str, oggetto: Oggetto, lettore: str, anomalie: Iterable[dict[str, Any]]) -> list[Anomalia]:
        """Registra le anomalie di una lettura; quelle già presenti (stesso campo e valore) restano com'erano."""
        lettore = _lettore(lettore)
        tenant, fascicolo = _testo(tenant_id), _testo(fascicolo_id)
        registrate: list[Anomalia] = []
        adesso = _adesso()
        with self.connection() as conn:
            for voce in anomalie:
                campo = _testo(voce.get("campo"))
                valore = _testo(voce.get("valore_letto"))
                gravita = _testo(voce.get("gravita")) or "media"
                if gravita not in GRAVITA or not campo:
                    continue
                chiave = (tenant, _tipo(oggetto.tipo), _testo(oggetto.oggetto_id), oggetto.impronta, lettore, campo, valore)
                esistente = conn.execute(
                    f"SELECT * FROM {self._tabella('letture_anomalie')} WHERE {self._filtro('tenant_id = ? AND tipo = ? AND oggetto_id = ? AND sha256 = ? AND lettore = ? AND campo = ? AND valore_letto = ?')}",
                    chiave,
                ).fetchone()
                if esistente:
                    registrate.append(self._anomalia(_riga(esistente)))
                    continue
                riga = {
                    "id": _nuovo_id("ano"), "tenant_id": tenant, "fascicolo_id": fascicolo, "tipo": chiave[1], "oggetto_id": chiave[2],
                    "sha256": chiave[3], "lettore": lettore, "campo": campo, "valore_letto": valore,
                    "valore_proposto": _testo(voce.get("valore_proposto")), "valore_confermato": "", "contesto": _testo(voce.get("contesto"))[:300],
                    "motivo": _testo(voce.get("motivo")) or "Dato da verificare.", "codice": _testo(voce.get("codice")) or "generica",
                    "gravita": gravita, "stato": "aperta", "creata_il": adesso, "risolta_il": "", "risolta_da": "",
                }
                self._inserisci(conn, "letture_anomalie", riga)
                registrate.append(self._anomalia(riga))
        return registrate

    @staticmethod
    def _anomalia(riga: dict[str, Any]) -> Anomalia:
        return Anomalia(
            id=str(riga.get("id") or ""), tipo=str(riga.get("tipo") or ""), oggetto_id=str(riga.get("oggetto_id") or ""),
            sha256=str(riga.get("sha256") or ""), lettore=str(riga.get("lettore") or ""), campo=str(riga.get("campo") or ""),
            valore_letto=str(riga.get("valore_letto") or ""), valore_proposto=str(riga.get("valore_proposto") or ""),
            contesto=str(riga.get("contesto") or ""), motivo=str(riga.get("motivo") or ""), codice=str(riga.get("codice") or ""),
            gravita=str(riga.get("gravita") or ""), stato=str(riga.get("stato") or ""), valore_confermato=str(riga.get("valore_confermato") or ""),
            creata_il=str(riga.get("creata_il") or ""), risolta_il=str(riga.get("risolta_il") or ""), risolta_da=str(riga.get("risolta_da") or ""),
        )

    def anomalie(self, tenant_id: str, fascicolo_id: str, *, stato: str = "") -> list[Anomalia]:
        if stato:
            if stato not in STATI_ANOMALIA:
                raise RegistroLettureError("Stato anomalia non valido.")
            righe = self._seleziona("letture_anomalie", "tenant_id = ? AND fascicolo_id = ? AND stato = ?", (_testo(tenant_id), _testo(fascicolo_id), stato), ordine="creata_il DESC")
        else:
            righe = self._seleziona("letture_anomalie", "tenant_id = ? AND fascicolo_id = ?", (_testo(tenant_id), _testo(fascicolo_id)), ordine="creata_il DESC")
        return [self._anomalia(riga) for riga in righe]

    def risolvi_anomalia(self, tenant_id: str, anomalia_id: str, *, esito: str, utente_id: str, valore: str = "", fascicolo_id: str = "") -> Anomalia:
        """`confermata` (il dato letto è giusto), `corretta` (con il valore giusto) o `ignorata`."""
        if esito not in {"confermata", "corretta", "ignorata"}:
            raise RegistroLettureError("Esito non valido.")
        tenant = _testo(tenant_id)
        if _testo(fascicolo_id):
            righe = self._seleziona("letture_anomalie", "tenant_id = ? AND id = ? AND fascicolo_id = ?", (tenant, _testo(anomalia_id), _testo(fascicolo_id)))
        else:
            righe = self._seleziona("letture_anomalie", "tenant_id = ? AND id = ?", (tenant, _testo(anomalia_id)))
        if not righe:
            raise RegistroLettureError("Anomalia non trovata.")
        riga = righe[0]
        valore_confermato = _testo(valore) if esito == "corretta" else (_testo(riga.get("valore_letto")) if esito == "confermata" else "")
        if esito == "corretta" and not valore_confermato:
            raise RegistroLettureError("Per correggere serve il valore giusto.")
        valori = {"stato": esito, "valore_confermato": valore_confermato, "risolta_il": _adesso(), "risolta_da": _testo(utente_id)}
        with self.connection() as conn:
            self._aggiorna(conn, "letture_anomalie", valori, "tenant_id = ? AND id = ?", (tenant, _testo(anomalia_id)))
        anomalia = self._anomalia({**riga, **valori})
        try:
            self.allinea_fatti_da_anomalia(tenant, anomalia, utente_id=_testo(utente_id))
        except Exception:
            pass
        return anomalia

    def chiudi_anomalie_superate(self, tenant_id: str, fascicolo_id: str, *, contesto: dict[str, Any]) -> list[Anomalia]:
        """Chiude le anomalie aperte che le regole correnti non produrrebbero più.

        La chiusura è registrata, non cancellata: resta il valore letto, il
        contesto e il motivo che dichiara quale regola l'ha superata, con
        l'autore «riconvalida automatica» per distinguerla da una decisione
        dell'avvocato.
        """
        from .riconvalida import AUTORE_RICONVALIDA, anomalie_superate

        tenant, fascicolo = _testo(tenant_id), _testo(fascicolo_id)
        chiuse: list[Anomalia] = []
        adesso = _adesso()
        superate = anomalie_superate(self.anomalie(tenant, fascicolo, stato="aperta"), contesto=contesto)
        if not superate:
            return chiuse
        with self.connection() as conn:
            for anomalia, motivo in superate:
                valori = {"stato": "ignorata", "motivo": motivo[:600], "risolta_il": adesso, "risolta_da": AUTORE_RICONVALIDA}
                self._aggiorna(conn, "letture_anomalie", valori, "tenant_id = ? AND id = ?", (tenant, anomalia.id))
                chiuse.append(self._anomalia({**anomalia.to_dict(), **valori}))
        return chiuse

    def correzioni(self, tenant_id: str, fascicolo_id: str) -> dict[tuple[str, str, str], str]:
        """Le correzioni dell'avvocato: (oggetto_id, campo, valore_letto) → valore giusto."""
        esito: dict[tuple[str, str, str], str] = {}
        for anomalia in self.anomalie(tenant_id, fascicolo_id):
            if anomalia.stato in {"corretta", "confermata"} and anomalia.valore_confermato:
                esito[(anomalia.oggetto_id, anomalia.campo, anomalia.valore_letto)] = anomalia.valore_confermato
        return esito

    def statistiche(self) -> dict[str, int]:
        conteggi: dict[str, int] = {}
        with self.connection() as conn:
            for tabella in TABELLE:
                riga = conn.execute(f"SELECT COUNT(*) AS n FROM {self._tabella(tabella)}").fetchone()
                conteggi[tabella] = int(_riga(riga).get("n") or 0)
        return conteggi


__all__ = ["COLONNE", "RegistroLetture", "RegistroLettureError", "SCHEMA_POSTGRES", "SCHEMA_SQLITE", "TABELLE"]
