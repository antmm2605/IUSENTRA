"""
pct/storage.py — Backend SQLite per-tenant (studio.db).

Ogni tenant ha un singolo database SQLite in:
    {data_root}/studio.db

Attivazione (due modalità):
    1. Variabile d'ambiente: PCT_SQLITE_MODE=1
    2. Passare studio_db=StudioDB(...) direttamente al costruttore del modulo

Lo schema completo (15 tabelle) è definito in pct.database.SCHEMA_SQL e include:
    clienti, fascicoli, appuntamenti, scadenze, messaggi, utenti, audit_log,
    privacy_trattamenti, notifiche_log, backup_records, backup_config,
    search_documenti (FTS5), search_meta_indice, search_ocr_cache, _meta,
    moduli_dati, moduli_json_records

Pattern di accesso nei moduli:
    - _carica_sqlite() → SELECT dati_json FROM table → deserializza
    - _salva_sqlite()  → BEGIN / DELETE / INSERT batch / COMMIT

Thread-safety:
    - Un'istanza StudioDB per percorso per worker Gunicorn
    - Connessioni per-thread via threading.local
    - FK disabilitate durante i _salva_* (full-reload pattern) per evitare
      CASCADE indesiderati; la consistenza FK è garantita dalla logica Python
"""
from __future__ import annotations

import json
import logging
import sqlite3
import sys
import threading
import time
import weakref
from pathlib import Path
from typing import Any, Dict

from pct.path_security import resolve_sqlite_path

# ------------------------------------------------------------------ importazione lazy schema
# Evita importazione circolare se pct.database importasse pct.storage.
def _schema_sql() -> str:
    from pct.database import SCHEMA_SQL
    return SCHEMA_SQL


# ------------------------------------------------------------------ singleton per-processo

_instances: Dict[str, "StudioDB"] = {}
_instances_lock = threading.Lock()
# Istanze già tolte dalla cache ma ancora in mano a chi le aveva prese (gestori di lunga vita): a ogni nuova
# invalidazione dello stesso percorso si ritirano anche le loro connessioni. Riferimenti deboli: non le tengono in vita.
_sostituite: Dict[str, "weakref.WeakSet[StudioDB]"] = {}
# Connessioni di altri thread trovate con una transazione aperta al momento dell'invalidazione: si chiudono quando
# la transazione finisce, quando il thread finisce oppure, al più tardi, dopo _ATTESA_TRANSAZIONE_S secondi.
_in_attesa: list[tuple[sqlite3.Connection, weakref.ref, float, weakref.ref]] = []
_in_attesa_lock = threading.Lock()
_ATTESA_TRANSAZIONE_S = 30.0
logger = logging.getLogger(__name__)
_SQLITE_BUSY_TIMEOUT_MS = 30000
_SQLITE_WRITE_ATTEMPTS = 8


class _Proprietario:
    """Segno di vita di un thread (o greenlet): vive nel suo threading.local e muore con lui."""

    __slots__ = ("__weakref__",)


def _in_transazione(conn: sqlite3.Connection) -> bool:
    try:
        return bool(conn.in_transaction)
    except sqlite3.Error:  # connessione già chiusa
        return False


def _chiudi_connessione(conn: sqlite3.Connection) -> None:
    try:
        conn.close()
    except sqlite3.Error:
        pass


def _chiudi_rinviate() -> int:
    """Chiude le connessioni rinviate la cui transazione è finita, il cui thread è finito o scadute."""
    if not _in_attesa:
        return 0
    adesso = time.monotonic()
    pronte: list[sqlite3.Connection] = []
    with _in_attesa_lock:
        restano = []
        for voce in _in_attesa:
            conn, proprietario, scadenza, istanza_ref = voce
            if proprietario() is None or not _in_transazione(conn):
                pronte.append(conn)
            elif adesso >= scadenza:
                # Il thread è vivo e la transazione non si è chiusa nel tempo concesso: si annulla (rollback di
                # SQLite alla chiusura) e il thread, al prossimo uso, riceve un errore esplicito.
                istanza = istanza_ref()
                if istanza is not None:
                    istanza._segna_interrotta(conn, proprietario)
                logger.warning(
                    "SQLite tenant %s: transazione ancora aperta %s s dopo l'invalidazione, annullata",
                    getattr(istanza, "db_path", "?"),
                    int(_ATTESA_TRANSAZIONE_S),
                )
                pronte.append(conn)
            else:
                restano.append(voce)
        _in_attesa[:] = restano
    for conn in pronte:
        _chiudi_connessione(conn)
    return len(pronte)


def _is_locked_error(exc: BaseException) -> bool:
    message = str(exc).lower()
    return "database is locked" in message or "database table is locked" in message


def _is_readonly_write_error(exc: BaseException) -> bool:
    message = str(exc).lower()
    return "readonly" in message or "attempt to write" in message


def _requires_delete_journal_for_mount(db_path: Path) -> bool:
    """Evita WAL sui bind mount Windows/9p dove i lock SQLite sono instabili."""
    # Lo stesso studio.db viene aperto sia da Python nativo Windows sia dal
    # container Docker tramite bind mount 9p. Se Windows lo lascia in WAL, il
    # container non riesce piu' ad aprirlo in scrittura. DELETE e' quindi il
    # formato condiviso governato per entrambi i lati del mount.
    if sys.platform == "win32":
        return True
    mounts = Path("/proc/mounts")
    if not mounts.exists():
        return False
    try:
        target = str(db_path.resolve())
        best_mount = ""
        best_type = ""
        for raw_line in mounts.read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = raw_line.split()
            if len(parts) < 3:
                continue
            mount_point = parts[1].replace("\\040", " ")
            if target == mount_point or target.startswith(mount_point.rstrip("/") + "/"):
                if len(mount_point) > len(best_mount):
                    best_mount = mount_point
                    best_type = parts[2].casefold()
        return best_type in {"9p", "drvfs", "vboxsf", "fuse.osxfs"}
    except Exception:
        return False


def configura_journal_mode_governato(conn: sqlite3.Connection, db_path: Path) -> None:
    """Applica la politica journal dello studio a una connessione SQLite.

    Unica sede della regola: WAL dove e' sicuro, DELETE su Windows e sui bind
    mount 9p/drvfs dove il file e' condiviso con il container. Va usata anche
    dai percorsi di migrazione e bootstrap, che aprono `studio.db` con
    `sqlite3.connect` nudo: in journal DELETE ogni statement DDL paga la
    creazione/rimozione del journal con fsync, e la sola creazione dello schema
    passa da 11,8 ms (WAL) a 617,9 ms. La durabilita' non cambia: `synchronous`
    resta quello dichiarato dallo schema.
    """

    if _requires_delete_journal_for_mount(db_path):
        try:
            conn.execute("PRAGMA journal_mode=DELETE")
        except sqlite3.OperationalError as exc:
            if not (_is_locked_error(exc) or "unable to open database file" in str(exc).lower()):
                raise
            logger.warning(
                "SQLite tenant %s: journal DELETE temporaneamente occupato, "
                "proseguo con la modalita' gia' attiva (%s)",
                db_path,
                exc,
            )
        return
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.OperationalError as exc:
        logger.warning(
            "SQLite tenant %s: WAL non disponibile, fallback a modalita' DELETE (%s)",
            db_path,
            exc,
        )
        try:
            conn.execute("PRAGMA journal_mode=DELETE")
        except sqlite3.OperationalError as delete_exc:
            if not _is_locked_error(delete_exc):
                raise
            logger.warning(
                "SQLite tenant %s: fallback DELETE temporaneamente occupato, "
                "proseguo con la modalita' gia' attiva (%s)",
                db_path,
                delete_exc,
            )


# ------------------------------------------------------------------ helpers I/O

def _j(value: Any) -> str:
    """Serializza in JSON compatto."""
    return json.dumps(value, ensure_ascii=False)


def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    """Converte sqlite3.Row in dict."""
    return dict(zip(row.keys(), tuple(row)))


# ================================================================== StudioDB

class StudioDB:
    """
    Gestisce il database SQLite per-tenant.

    Una sola istanza per percorso per worker Gunicorn (singleton via .get()).
    Ogni thread/greenlet ha la propria connessione (threading.local).

    Esempio::

        db = StudioDB.get("/data/tenants/mio_studio/studio.db")
        clienti = db.conn.execute("SELECT dati_json FROM clienti").fetchall()
    """

    def __init__(self, db_path: str, *, initialize_schema: bool = True, readonly: bool = False) -> None:
        if readonly and initialize_schema:
            raise ValueError("Una consultazione non può inizializzare lo schema SQL.")
        self.db_path = resolve_sqlite_path(db_path)
        self._local = threading.local()
        # Tutte le connessioni dei thread, per chiuderle insieme quando il database se ne va (24/11/2026: i
        # controlli operativi del mattino lasciavano aperti decine di studio.db temporanei già cancellati).
        self._connessioni: list[tuple[sqlite3.Connection, weakref.ref]] = []
        self._connessioni_lock = threading.Lock()
        # Cresce a ogni ritiro delle connessioni (invalidate, chiudi_tutte): ogni thread confronta il numero con
        # quello della propria connessione e, se è cambiato, la lascia e ne apre una nuova sul file attuale.
        self._generazione = 0
        # Connessioni chiuse d'autorità con la transazione ancora aperta: il loro thread deve saperlo.
        self._interrotte: list[tuple[sqlite3.Connection, weakref.ref]] = []
        self._readonly_only = bool(readonly)
        self._existing_only = not initialize_schema
        if initialize_schema:
            self._ensure_schema()
            from pct.operational_live import ensure_live_schema
            ensure_live_schema(self.conn)
            from pct.email_mailbox_query_events import install_query_events
            install_query_events(self.conn)
            self.conn.commit()

    def _conn_query_only(self, conn: sqlite3.Connection) -> bool:
        try:
            row = conn.execute("PRAGMA query_only").fetchone()
            return bool(row and int(row[0]) == 1)
        except Exception:
            return False

    def _apri(self, fabbrica) -> sqlite3.Connection:
        """Apre una connessione per il thread corrente e la registra con la generazione letta prima di aprirla."""
        generazione = getattr(self, "_generazione", 0)
        return self._registra_connessione(fabbrica(), generazione)

    def _registra_connessione(self, conn: sqlite3.Connection, generazione: int | None = None) -> sqlite3.Connection:
        self._local._conn = conn
        # Se nel frattempo c'è stata un'invalidazione la connessione nasce già superata: al prossimo uso si riapre.
        self._local._gen = getattr(self, "_generazione", 0) if generazione is None else generazione
        _chiudi_rinviate()
        elenco = getattr(self, "_connessioni", None)
        if elenco is not None:
            proprietario = getattr(self._local, "_proprietario", None)
            if proprietario is None:
                proprietario = self._local._proprietario = _Proprietario()
            with self._connessioni_lock:
                # Le connessioni dei thread già finiti si chiudono qui: tenute nell'elenco restavano aperte per
                # sempre (26/11/2026: lo scheduler arrivò a 1.019 file aperti su 1.024, con un thread nuovo per
                # ogni lettura in sfondo). Va chiusa con close(): lasciata al garbage collector, SQLite chiude
                # il -wal ma tiene aperto il descrittore di studio.db.
                orfane = [voce[0] for voce in elenco if voce[1]() is None]
                elenco[:] = [voce for voce in elenco if voce[1]() is not None]
                elenco.append((conn, weakref.ref(proprietario)))
            for orfana in orfane:
                try:
                    orfana.close()
                except sqlite3.Error:
                    pass
        return conn

    def _dimentica_connessione(self, conn: sqlite3.Connection) -> None:
        elenco = getattr(self, "_connessioni", None)
        if elenco is not None:
            with self._connessioni_lock:
                elenco[:] = [voce for voce in elenco if voce[0] is not conn]

    def _close_thread_connection(self) -> None:
        conn = getattr(self._local, "_conn", None)
        if conn is not None:
            _chiudi_connessione(conn)
            self._dimentica_connessione(conn)
        self._local._conn = None

    def _segna_interrotta(self, conn: sqlite3.Connection, proprietario: weakref.ref) -> None:
        with self._connessioni_lock:
            self._interrotte[:] = [voce for voce in self._interrotte if voce[1]() is not None]
            self._interrotte.append((conn, proprietario))

    def _conn_del_thread(self) -> sqlite3.Connection | None:
        """Connessione valida del thread corrente, oppure None se va aperta.

        Una connessione ritirata (database invalidato o ``chiudi_tutte``) non si riusa: se ha ancora una
        transazione aperta resta al suo thread fino a commit o rollback, poi si chiude e se ne apre una nuova
        sul file attuale. Se la transazione è stata annullata d'autorità il thread riceve un errore esplicito,
        così non prosegue a metà su una connessione nuova credendo salvata la prima parte.
        """
        local = self._local
        conn = getattr(local, "_conn", None)
        if conn is None or getattr(local, "_gen", 0) == getattr(self, "_generazione", 0):
            return conn
        if _in_transazione(conn):
            return conn
        local._conn = None
        _chiudi_connessione(conn)
        self._dimentica_connessione(conn)
        with self._connessioni_lock:
            interrotta = any(voce[0] is conn for voce in self._interrotte)
            self._interrotte[:] = [voce for voce in self._interrotte if voce[0] is not conn]
        if interrotta:
            raise sqlite3.OperationalError(
                f"Transazione annullata: il database {self.db_path} è stato sostituito o chiuso mentre era "
                "aperta. Nessuna modifica della transazione è stata salvata: ripetere l'operazione."
            )
        return None

    def _ritira_connessioni(self, *, rispetta_transazioni: bool) -> int:
        """Ritira le connessioni di tutti i thread; restituisce quante ne ha chiuse subito.

        Con ``rispetta_transazioni`` la connessione di un altro thread ancora vivo che ha una transazione aperta
        non si chiude ora: passa fra le rinviate (vedi ``_chiudi_rinviate``). La connessione del thread che
        chiama si chiude sempre subito: è lui a chiedere la chiusura.
        """
        elenco = getattr(self, "_connessioni", None)
        if elenco is None:
            self.chiudi()
            return 0
        with self._connessioni_lock:
            self._generazione = getattr(self, "_generazione", 0) + 1
            voci, elenco[:] = list(elenco), []
        mia = getattr(self._local, "_conn", None)
        chiuse = 0
        rinviate = []
        scadenza = time.monotonic() + _ATTESA_TRANSAZIONE_S
        for conn, proprietario in voci:
            if rispetta_transazioni and conn is not mia and proprietario() is not None and _in_transazione(conn):
                rinviate.append((conn, proprietario, scadenza, weakref.ref(self)))
                continue
            if _in_transazione(conn):
                if conn is mia:
                    logger.warning(
                        "SQLite tenant %s: chiuso con una transazione aperta nello stesso thread, annullata",
                        self.db_path,
                    )
                elif proprietario() is not None:
                    # Chiusura immediata chiesta in modo esplicito (chiudi_tutte): il thread deve saperlo.
                    self._segna_interrotta(conn, proprietario)
            _chiudi_connessione(conn)
            chiuse += 1
        if rinviate:
            logger.warning(
                "SQLite tenant %s: %s connessioni con transazione aperta, chiusura rinviata alla fine della transazione",
                self.db_path,
                len(rinviate),
            )
            with _in_attesa_lock:
                _in_attesa.extend(rinviate)
        if mia is not None and all(voce[0] is not mia for voce in voci):
            # Già ritirata da un'altra invalidazione e rimasta fra le rinviate: chi chiama la chiude ora.
            _chiudi_connessione(mia)
        self._local._conn = None
        return chiuse

    def chiudi_tutte(self) -> int:
        """Chiude subito le connessioni di tutti i thread (non solo del thread corrente); restituisce quante.

        Chi ha ancora l'istanza in mano non resta con una connessione chiusa: al prossimo ``conn`` ne riceve una
        nuova. Una transazione aperta in un altro thread viene annullata e quel thread riceve un errore esplicito.
        """
        return self._ritira_connessioni(rispetta_transazioni=False)

    def _conn_per_scrittura(self) -> sqlite3.Connection:
        if getattr(self, '_readonly_only', False):
            raise PermissionError("Connessione di consultazione: scrittura non consentita.")
        conn = self._conn_del_thread()
        if conn is not None and not self._conn_query_only(conn):
            return conn
        if conn is not None:
            self._close_thread_connection()
        last_error: sqlite3.OperationalError | None = None
        for attempt in range(8):
            try:
                return self._apri(self._connect_writable)
            except sqlite3.OperationalError as exc:
                last_error = exc
                message = str(exc).lower()
                retryable = _is_locked_error(exc) or "unable to open database file" in message
                if not retryable or attempt == 7:
                    raise
                logger.warning(
                    "SQLite tenant %s: connessione scrivibile occupata, ritento (%s/8): %s",
                    self.db_path,
                    attempt + 2,
                    exc,
                )
                time.sleep(0.25 * (attempt + 1))
        if last_error is not None:
            raise last_error
        raise sqlite3.OperationalError("connessione scrivibile non disponibile")

    @classmethod
    def get(cls, db_path: str) -> "StudioDB":
        """
        Restituisce l'istanza singleton per questo percorso.
        Thread-safe: la creazione è protetta da lock.
        """
        key = str(resolve_sqlite_path(db_path))
        if key not in _instances:
            with _instances_lock:
                if key not in _instances:
                    _instances[key] = cls(key)
        return _instances[key]

    @staticmethod
    def _togli_dalla_cache(chiavi: list[str]) -> tuple[int, list["StudioDB"]]:
        """Toglie le chiavi dalla cache; restituisce quante istanze erano in cache e tutte quelle da ritirare."""
        da_ritirare: list[StudioDB] = []
        in_cache = 0
        with _instances_lock:
            for chiave in chiavi:
                vecchie = _sostituite.get(chiave)
                if vecchie is not None:
                    da_ritirare.extend(vecchie)
                istanza = _instances.pop(chiave, None)
                if istanza is not None:
                    in_cache += 1
                    da_ritirare.append(istanza)
                    if vecchie is None:
                        vecchie = _sostituite[chiave] = weakref.WeakSet()
                    vecchie.add(istanza)
                elif vecchie is not None and not vecchie:
                    del _sostituite[chiave]
        return in_cache, da_ritirare

    @classmethod
    def invalidate(cls, db_path: str) -> None:
        """Toglie dalla cache l'istanza di un database appena sostituito e ne ritira le connessioni di ogni thread.

        Dopo la chiamata nessuna connessione della vecchia istanza resta usabile: quelle ferme si chiudono subito
        (chi ne aveva una in mano riceve «Cannot operate on a closed database»), quelle di altri thread con una
        transazione aperta si chiudono a transazione finita. Chi ha ancora l'istanza in mano riceve da ``conn``
        una connessione nuova, aperta sul file attuale.
        """
        _, istanze = cls._togli_dalla_cache([str(resolve_sqlite_path(db_path))])
        for istanza in istanze:
            istanza._ritira_connessioni(rispetta_transazioni=True)
        _chiudi_rinviate()

    @classmethod
    def invalidate_sotto(cls, cartella: str | Path) -> int:
        """Come ``invalidate`` per tutti i database sotto ``cartella`` (cartelle temporanee dei controlli)."""
        radice = Path(cartella).resolve()
        with _instances_lock:
            chiavi = [k for k in {*_instances, *_sostituite} if Path(k) == radice or radice in Path(k).parents]
        in_cache, istanze = cls._togli_dalla_cache(chiavi)
        for istanza in istanze:
            istanza._ritira_connessioni(rispetta_transazioni=True)
        _chiudi_rinviate()
        return in_cache

    @classmethod
    def from_data_path(cls, any_data_file: str) -> "StudioDB":
        """
        Deriva il percorso studio.db dalla posizione di un qualunque file dati.

        Logica: sale di due livelli (es. clienti/anagrafica.json → root)
        e costruisce {root}/studio.db.

        Esempio::
            StudioDB.from_data_path("/data/clienti/anagrafica.json")
            → StudioDB.get("/data/studio.db")
        """
        p = Path(any_data_file)
        root = p.parent.parent if p.suffix == ".json" else p.parent
        return cls.get(str(root / "studio.db"))

    # ---------------------------------------------------------------- connessione

    @property
    def conn(self) -> sqlite3.Connection:
        """Connessione per-thread. Apre e configura al primo accesso."""
        conn = self._conn_del_thread()
        if conn is None:
            conn = self._apri(self._connect_readonly if getattr(self, '_readonly_only', False) else self._connect)
        return conn

    def _connect(self) -> sqlite3.Connection:
        try:
            return self._connect_writable()
        except sqlite3.OperationalError as exc:
            if not _requires_delete_journal_for_mount(self.db_path):
                raise
            message = str(exc).lower()
            if "unable to open database file" not in message and "database is locked" not in message:
                raise
            logger.warning(
                "SQLite tenant %s: mount locale non compatibile con lock scrivibili, "
                "fallback SQL in sola lettura per le viste React (%s)",
                self.db_path,
                exc,
            )
            return self._connect_readonly()

    def _connect_writable(self) -> sqlite3.Connection:
        if getattr(self, '_readonly_only', False):
            raise PermissionError("Connessione di consultazione: scrittura non consentita.")
        existing_only = getattr(self, '_existing_only', False)
        c = sqlite3.connect(
            self.db_path.resolve().as_uri() + '?mode=rw' if existing_only else str(self.db_path),
            uri=existing_only,
            timeout=30,
            check_same_thread=False,
        )
        try:
            c.row_factory = sqlite3.Row
            c.execute(f"PRAGMA busy_timeout={_SQLITE_BUSY_TIMEOUT_MS}")
            self._configure_journal_mode(c)
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA cache_size=-16000")   # 16 MB page cache
            c.execute("PRAGMA temp_store=MEMORY")
            return c
        except Exception:
            c.close()
            raise

    def _configure_journal_mode(self, conn: sqlite3.Connection) -> None:
        """Configura il journal senza trasformare un lock temporaneo in 500."""

        configura_journal_mode_governato(conn, self.db_path)

    def _connect_readonly(self) -> sqlite3.Connection:
        # Il database è vivo: lettura soltanto, con lock e rilevamento modifiche.
        db_uri = f"file:{self.db_path.resolve().as_posix()}?mode=ro"
        c = sqlite3.connect(
            db_uri,
            uri=True,
            timeout=30,
            check_same_thread=False,
        )
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA query_only=ON")
        c.execute("PRAGMA cache_size=-16000")
        c.execute("PRAGMA temp_store=MEMORY")
        return c

    def fetchall_readonly(self, sql: str, parameters: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        """Esegue una lettura senza tentare configurazioni scrivibili sui mount locali."""

        if not _requires_delete_journal_for_mount(self.db_path):
            return list(self.conn.execute(sql, parameters).fetchall())
        conn = self._connect_readonly()
        try:
            return list(conn.execute(sql, parameters).fetchall())
        finally:
            conn.close()

    # Tabelle che non hanno ancora dati_json nello schema originale.
    # ALTER TABLE ... ADD COLUMN è idempotente (fallisce silenziosamente se già esiste).
    _UPGRADE_ADD_DATI_JSON: tuple = (
        "fascicoli",
        "appuntamenti",
        "scadenze",
        "messaggi",
        "utenti",
    )
    _UPGRADE_ADD_COLUMNS: tuple[tuple[str, str, str], ...] = (
        ("fascicoli", "profilo_deposito_json", "TEXT DEFAULT '{}'"),
        ("preventivi_records", "profilo_deposito_json", "TEXT NOT NULL DEFAULT '{}'"),
        ("conferimenti_records", "profilo_deposito_json", "TEXT NOT NULL DEFAULT '{}'"),
        ("transactional_outbox", "actor_id", "TEXT NOT NULL DEFAULT 'sistema'"),
    )

    def _schema_gia_pronto_su_connessione(self, conn: sqlite3.Connection) -> bool:
        required_tables = {
            "time_tracking_proposals",
            "fascicoli",
            "clienti",
            "appuntamenti",
            "scadenze",
            "moduli_dati",
            "moduli_json_records",
            "settings_config",
            "transactional_outbox",
        }
        tables = {
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if not required_tables.issubset(tables):
            return False
        for table, column, _ddl in self._UPGRADE_ADD_COLUMNS:
            columns = {
                str(row[1])
                for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
            }
            if column not in columns:
                return False
        return True

    def _schema_gia_pronto(self) -> bool:
        if not self.db_path.exists() or self.db_path.stat().st_size <= 4096:
            return False
        try:
            uri = f"file:{self.db_path.as_posix()}?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=5)
            try:
                return self._schema_gia_pronto_su_connessione(conn)
            finally:
                conn.close()
        except Exception:
            return False

    def _ensure_schema(self) -> None:
        """
        Crea il file DB, applica lo schema base e aggiunge le colonne
        dati_json alle tabelle che ne erano prive (upgrade schema idempotente).
        """
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        if self._schema_gia_pronto():
            return
        last_error: sqlite3.OperationalError | None = None
        for attempt in range(5):
            try:
                self._ensure_schema_once()
                return
            except sqlite3.OperationalError as exc:
                last_error = exc
                if not _is_locked_error(exc) or attempt == 4:
                    raise
                logger.warning(
                    "SQLite tenant %s: schema occupato, ritento (%s/5)",
                    self.db_path,
                    attempt + 2,
                )
                time.sleep(0.2 * (attempt + 1))
        if last_error is not None:
            raise last_error

    def _ensure_schema_once(self) -> None:
        conn = self._conn_del_thread()
        if conn is None:
            conn = self._apri(self._connect)
        conn.executescript(_schema_sql())
        from pct.transactional_outbox import ensure_outbox_schema
        ensure_outbox_schema(conn)
        # Upgrade: aggiungi dati_json dove mancante
        for table in self._UPGRADE_ADD_DATI_JSON:
            try:
                conn.execute(
                    f"ALTER TABLE {table} ADD COLUMN dati_json TEXT DEFAULT '{{}}'"
                )
            except Exception:
                pass  # colonna già presente — ok
        for table, column, ddl in self._UPGRADE_ADD_COLUMNS:
            try:
                existing = {
                    row["name"]
                    for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
                }
                if column not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
            except Exception:
                pass
        self._backfill_deposit_profiles(conn)
        # Registra data creazione
        conn.execute(
            "INSERT OR IGNORE INTO _meta VALUES (?,?)",
            ("creato_il", __import__("datetime").datetime.now().isoformat()),
        )
        conn.commit()

    def _backfill_deposit_profiles(
        self,
        conn: sqlite3.Connection,
        *,
        verify_certificates: bool = False,
    ) -> None:
        """Popola i profili deposito mancanti sui record core esistenti."""
        try:
            from pct.deposito_profile_backfill import (
                CORE_DEPOSIT_PROFILE_TABLES,
                build_deposit_profile_for_record,
                deposit_profile_needs_update,
                merge_profile_into_payload,
            )
        except Exception as exc:
            logger.warning("Backfill profilo deposito non disponibile: %s", exc)
            return

        tables = {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        updated = 0
        for table, key_column in CORE_DEPOSIT_PROFILE_TABLES:
            if table not in tables:
                continue
            try:
                columns = {
                    row["name"]
                    for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
                }
            except Exception:
                continue
            if key_column not in columns or "profilo_deposito_json" not in columns:
                continue
            try:
                rows = conn.execute(f"SELECT * FROM {table}").fetchall()
            except Exception:
                continue
            for row in rows:
                row_dict = dict(row)
                record_key = str(row_dict.get(key_column) or "").strip()
                if not record_key:
                    continue
                try:
                    current = json.loads(row_dict.get("profilo_deposito_json") or "{}")
                    if not isinstance(current, dict):
                        current = {}
                except Exception:
                    current = {}
                try:
                    profile, payload = build_deposit_profile_for_record(
                        table,
                        row_dict,
                        verify_certificates=verify_certificates,
                    )
                except Exception as exc:
                    logger.warning(
                        "Backfill profilo deposito saltato per %s/%s: %s",
                        table,
                        record_key,
                        exc,
                    )
                    continue
                if not deposit_profile_needs_update(current, profile):
                    continue
                profile_json = json.dumps(profile, ensure_ascii=False)
                if "dati_json" in columns:
                    payload_json = json.dumps(
                        merge_profile_into_payload(payload, profile),
                        ensure_ascii=False,
                    )
                    conn.execute(
                        f"""
                        UPDATE {table}
                        SET profilo_deposito_json = ?, dati_json = ?
                        WHERE {key_column} = ?
                        """,
                        (profile_json, payload_json, record_key),
                    )
                else:
                    conn.execute(
                        f"UPDATE {table} SET profilo_deposito_json = ? WHERE {key_column} = ?",
                        (profile_json, record_key),
                    )
                updated += 1
        if updated:
            conn.execute(
                "INSERT OR REPLACE INTO _meta VALUES (?,?)",
                (
                    "profilo_deposito_backfill_il",
                    __import__("datetime").datetime.now().isoformat(),
                ),
            )
            logger.info("Backfill profilo deposito SQLite: %s record aggiornati", updated)

    def repair_deposit_profiles(self, *, verify_certificates: bool = False) -> None:
        """Riesegue il backfill profili deposito con opzioni esplicite."""
        conn = self.conn
        self._backfill_deposit_profiles(conn, verify_certificates=verify_certificates)
        conn.commit()

    def ensure_schema(self) -> None:
        """Riallinea lo schema SQLite corrente ai requisiti runtime."""

        conn = self.conn
        if not self._schema_gia_pronto_su_connessione(conn):
            self._ensure_schema_once()
            return
        self._backfill_deposit_profiles(conn)
        conn.commit()

    # ---------------------------------------------------------------- utilità transazione

    def salva_tabella(
        self,
        table: str,
        rows: list,
        inserter,
        delete_all: bool = True,
        *,
        before_commit=None,
    ) -> None:
        """
        Sostituisce atomicamente tutti i record di una tabella.

        1. Disabilita FK (evita CASCADE durante DELETE)
        2. BEGIN
        3. DELETE FROM table (se delete_all=True)
        4. Per ogni elemento di rows chiama inserter(conn, elemento)
        5. COMMIT
        6. Riabilita FK

        Parameters
        ----------
        table:
            Nome tabella SQLite.
        rows:
            Iterable di oggetti da inserire.
        inserter:
            Callable(conn, obj) che esegue la INSERT per un singolo record.
        delete_all:
            Se True (default) cancella tutto e reinserisce (full-replace).
        before_commit:
            Callback SQL opzionale nella stessa transazione, per registrare
            mutazioni da sincronizzare. Può essere ritentata dopo un lock:
            deve usare ID stabili e non produrre effetti esterni.
        """
        last_error: sqlite3.OperationalError | None = None
        for attempt in range(_SQLITE_WRITE_ATTEMPTS):
            conn = self._conn_per_scrittura()
            began = False
            try:
                conn.execute(f"PRAGMA busy_timeout={_SQLITE_BUSY_TIMEOUT_MS}")
                conn.execute("PRAGMA foreign_keys=OFF")
                conn.execute("BEGIN IMMEDIATE")
                began = True
                if delete_all:
                    conn.execute(f"DELETE FROM {table}")
                for row in rows:
                    inserter(conn, row)
                if before_commit is not None:
                    before_commit(conn)
                conn.execute("COMMIT")
                return
            except sqlite3.OperationalError as exc:
                last_error = exc
                if began:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                if _is_readonly_write_error(exc):
                    self._close_thread_connection()
                    if attempt < _SQLITE_WRITE_ATTEMPTS - 1:
                        time.sleep(min(0.35 * (attempt + 1), 2.0))
                        continue
                if not _is_locked_error(exc) or attempt == _SQLITE_WRITE_ATTEMPTS - 1:
                    raise
                self._close_thread_connection()
                logger.warning(
                    "SQLite tenant %s: tabella %s occupata, ritento (%s/%s): %s",
                    self.db_path,
                    table,
                    attempt + 2,
                    _SQLITE_WRITE_ATTEMPTS,
                    exc,
                )
                time.sleep(min(0.35 * (attempt + 1), 2.0))
            except Exception:
                if began:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                raise
            finally:
                try:
                    conn.execute("PRAGMA foreign_keys=ON")
                except sqlite3.Error:
                    pass
        if last_error is not None:
            raise last_error

    def carica_tabella(self, table: str) -> list:
        """
        Legge tutti i record di una tabella come lista di dict.
        Utilizza la colonna dati_json se disponibile (full-object storage).
        """
        try:
            rows = self.conn.execute(
                f"SELECT dati_json FROM {table}"
            ).fetchall()
            result = []
            for row in rows:
                try:
                    result.append(json.loads(row["dati_json"]))
                except (json.JSONDecodeError, KeyError, TypeError):
                    result.append(_row_to_dict(row))
            return result
        except sqlite3.OperationalError:
            return []

    def ha_dati(self, table: str) -> bool:
        """Restituisce True se la tabella ha almeno un record."""
        try:
            row = self.conn.execute(
                f"SELECT COUNT(*) AS n FROM {table}"
            ).fetchone()
            return bool(row and row["n"] > 0)
        except sqlite3.OperationalError:
            return False

    def chiudi(self) -> None:
        """Chiude la connessione del thread corrente."""
        if hasattr(self._local, "_conn") and self._local._conn:
            self._local._conn.close()
            self._dimentica_connessione(self._local._conn)
            self._local._conn = None
