"""Dopo ``StudioDB.invalidate`` nessuna connessione della vecchia istanza resta usabile, in nessun thread.

Prima ``invalidate`` chiudeva solo la connessione del thread che la chiamava: quelle degli altri thread
restavano registrate, aperte sul file di prima, e accettavano ancora letture e scritture. Con un database
sostituito voleva dire leggere dati vecchi o scrivere su un file che non è più quello dello studio.

Solo database temporanei (``tmp_path``).
"""

from __future__ import annotations

import os
import queue
import shutil
import sqlite3
import threading
from pathlib import Path

import pytest

from pct import storage
from pct.storage import StudioDB


class _Filo:
    """Un thread che resta vivo ed esegue, uno alla volta, i lavori che gli si passano."""

    def __init__(self) -> None:
        self._lavori: queue.Queue = queue.Queue()
        self._filo = threading.Thread(target=self._gira, daemon=True)
        self._filo.start()

    def _gira(self) -> None:
        while True:
            lavoro, esito = self._lavori.get()
            if lavoro is None:
                return
            try:
                esito.put((True, lavoro()))
            except BaseException as exc:  # l'errore torna a chi ha chiesto il lavoro
                esito.put((False, exc))

    def fai(self, lavoro):
        esito: queue.Queue = queue.Queue()
        self._lavori.put((lavoro, esito))
        riuscito, valore = esito.get(timeout=10)
        if not riuscito:
            raise valore
        return valore

    def fine(self) -> None:
        self._lavori.put((None, None))
        self._filo.join(10)


@pytest.fixture
def filo():
    f = _Filo()
    yield f
    f.fine()


@pytest.fixture(scope="module")
def _modello(tmp_path_factory) -> Path:
    """Uno studio.db con lo schema già pronto, creato una volta sola: i test ne usano una copia (più veloce)."""
    percorso = tmp_path_factory.mktemp("modello") / "studio.db"
    StudioDB(str(percorso)).chiudi_tutte()
    return percorso


@pytest.fixture
def studio(_modello):
    def crea(percorso: Path) -> str:
        percorso.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(_modello, percorso)
        return str(percorso)

    return crea


@pytest.fixture(autouse=True)
def _pulizia(tmp_path):
    yield
    StudioDB.invalidate_sotto(tmp_path)
    storage._chiudi_rinviate()


def _chiusa(conn: sqlite3.Connection) -> bool:
    try:
        conn.execute("SELECT 1")
    except sqlite3.ProgrammingError:
        return True
    return False


def _file_aperti(cartella: Path) -> int:
    if not Path("/proc/self/fd").is_dir():
        pytest.skip("serve /proc/self/fd (Linux)")
    radice, aperti = str(cartella), 0
    for voce in os.listdir("/proc/self/fd"):
        try:
            aperti += os.readlink(f"/proc/self/fd/{voce}").startswith(radice)
        except OSError:
            continue
    return aperti


def _scrivi(db: StudioDB, chiave: str, valore: str) -> None:
    db.conn.execute("INSERT OR REPLACE INTO _meta VALUES (?,?)", (chiave, valore))
    db.conn.commit()


def _leggi(db: StudioDB, chiave: str):
    riga = db.conn.execute("SELECT valore FROM _meta WHERE chiave=?", (chiave,)).fetchone()
    return riga[0] if riga else None


def test_invalidate_chiude_la_connessione_del_thread_ancora_vivo(tmp_path, studio, filo):
    percorso = studio(tmp_path / "studio.db")
    db = StudioDB.get(percorso)
    mia, altra = db.conn, filo.fai(lambda: db.conn)
    assert mia is not altra

    StudioDB.invalidate(percorso)

    assert str(db.db_path) not in storage._instances
    assert _chiusa(mia) and _chiusa(altra)
    assert db._connessioni == []
    assert _file_aperti(tmp_path) == 0
    # Chi ha ancora l'istanza in mano non resta su una connessione chiusa: ne riceve una nuova che funziona.
    nuova = filo.fai(lambda: db.conn)
    assert nuova is not altra
    assert filo.fai(lambda: db.conn.execute("SELECT 1").fetchone()[0]) == 1
    # Lo stesso vale per chiudi_tutte, che lascia l'istanza in cache: prima l'altro thread restava bloccato.
    in_cache = StudioDB.get(percorso)
    prima = filo.fai(lambda: in_cache.conn)
    assert in_cache.chiudi_tutte() == 2 and _chiusa(prima)
    assert filo.fai(lambda: in_cache.conn.execute("SELECT 1").fetchone()[0]) == 1
    assert StudioDB.get(percorso) is in_cache


def test_invalidate_chiude_le_connessioni_dei_thread_finiti_anche_con_scritture_non_salvate(tmp_path, studio):
    percorso = studio(tmp_path / "studio.db")
    db = StudioDB.get(percorso)
    _scrivi(db, "prova", "salvata")
    prese: list[sqlite3.Connection] = []

    def lavoro() -> None:
        db.conn.execute("INSERT OR REPLACE INTO _meta VALUES ('prova','a metà')")  # mai salvata
        prese.append(db.conn)

    finito = threading.Thread(target=lavoro)
    finito.start()
    finito.join(10)

    StudioDB.invalidate(percorso)

    assert _chiusa(prese[0])
    assert storage._in_attesa == []
    assert _file_aperti(tmp_path) == 0
    assert _leggi(StudioDB.get(percorso), "prova") == "salvata"


def test_invalidazioni_ripetute_ritirano_anche_le_connessioni_riaperte_sulla_vecchia_istanza(tmp_path, studio, filo):
    percorso = studio(tmp_path / "studio.db")
    vecchia = StudioDB.get(percorso)
    filo.fai(lambda: vecchia.conn)
    StudioDB.invalidate(percorso)
    StudioDB.invalidate(percorso)  # niente in cache: non deve dare errore

    # Un gestore di lunga vita continua a usare l'istanza di prima, mentre la cache ne ha una nuova.
    riaperta = filo.fai(lambda: vecchia.conn)
    nuova = StudioDB.get(percorso)
    assert nuova is not vecchia
    conn_nuova = nuova.conn

    StudioDB.invalidate(percorso)

    assert _chiusa(riaperta) and _chiusa(conn_nuova)
    assert _file_aperti(tmp_path) == 0
    for _ in range(3):
        StudioDB.invalidate(percorso)
    assert filo.fai(lambda: vecchia.conn.execute("SELECT 1").fetchone()[0]) == 1


def test_database_sostituito_la_nuova_istanza_legge_il_nuovo_contenuto(tmp_path, studio, filo):
    percorso = Path(studio(tmp_path / "studio.db"))
    db = StudioDB.get(str(percorso))
    _scrivi(db, "contenuto", "vecchio")
    conn_altro_thread = filo.fai(lambda: db.conn)
    assert filo.fai(lambda: _leggi(db, "contenuto")) == "vecchio"

    sostituto = tmp_path / "ripristino" / "studio.db"
    altro = StudioDB(studio(sostituto))
    _scrivi(altro, "contenuto", "nuovo")
    altro.chiudi_tutte()

    StudioDB.invalidate(str(percorso))
    # Tutte le connessioni sono chiuse: il -wal del vecchio file è sparito e non può sporcare quello nuovo.
    assert _file_aperti(tmp_path) == 0
    assert not Path(str(percorso) + "-wal").exists()
    os.replace(sostituto, percorso)

    nuova = StudioDB.get(str(percorso))
    assert nuova is not db
    assert _leggi(nuova, "contenuto") == "nuovo"
    assert filo.fai(lambda: _leggi(nuova, "contenuto")) == "nuovo"
    # La vecchia connessione non è più usabile; la vecchia istanza, se qualcuno l'ha ancora, legge il file nuovo.
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        conn_altro_thread.execute("SELECT valore FROM _meta").fetchall()
    assert filo.fai(lambda: _leggi(db, "contenuto")) == "nuovo"


def test_transazione_in_corso_si_conclude_e_poi_la_connessione_si_chiude(tmp_path, studio, filo):
    percorso = studio(tmp_path / "studio.db")
    db = StudioDB.get(percorso)

    def apri_transazione() -> sqlite3.Connection:
        db.conn.execute("BEGIN IMMEDIATE")
        db.conn.execute("INSERT OR REPLACE INTO _meta VALUES ('prova','in transazione')")
        return db.conn

    in_transazione = filo.fai(apri_transazione)
    mia = db.conn

    StudioDB.invalidate(percorso)

    assert _chiusa(mia)
    assert str(db.db_path) not in storage._instances
    assert len(storage._in_attesa) == 1 and in_transazione.in_transaction
    # Il thread prosegue sulla stessa connessione fino al commit: la transazione non si spezza.
    assert filo.fai(lambda: db.conn) is in_transazione
    filo.fai(lambda: db.conn.commit())
    # Finita la transazione la connessione di prima si chiude e il thread ne riceve una nuova.
    dopo = filo.fai(lambda: db.conn)
    assert dopo is not in_transazione and _chiusa(in_transazione)
    assert storage._in_attesa == []
    assert _leggi(StudioDB.get(percorso), "prova") == "in transazione"


def test_transazione_mai_conclusa_viene_annullata_con_errore_esplicito(tmp_path, studio, filo, monkeypatch):
    percorso = studio(tmp_path / "studio.db")
    db = StudioDB.get(percorso)
    _scrivi(db, "prova", "salvata")

    def apri_transazione() -> sqlite3.Connection:
        db.conn.execute("BEGIN IMMEDIATE")
        db.conn.execute("INSERT OR REPLACE INTO _meta VALUES ('prova','a metà')")
        return db.conn

    in_transazione = filo.fai(apri_transazione)
    monkeypatch.setattr(storage, "_ATTESA_TRANSAZIONE_S", 0.0)  # tempo concesso già scaduto

    StudioDB.invalidate(percorso)

    assert _chiusa(in_transazione) and storage._in_attesa == []
    # Il thread non prosegue in silenzio su una connessione nuova: sa che la prima parte non è stata salvata.
    with pytest.raises(sqlite3.OperationalError, match="Transazione annullata"):
        filo.fai(lambda: db.conn.execute("INSERT OR REPLACE INTO _meta VALUES ('seconda','parte')"))
    assert filo.fai(lambda: _leggi(db, "prova")) == "salvata"
    assert filo.fai(lambda: _leggi(db, "seconda")) is None
    assert db._interrotte == []
    # chiudi_tutte chiude subito anche una transazione aperta: stesso errore esplicito per il suo thread.
    filo.fai(apri_transazione)
    db.chiudi_tutte()
    with pytest.raises(sqlite3.OperationalError, match="Transazione annullata"):
        filo.fai(lambda: db.conn)
    assert filo.fai(lambda: _leggi(db, "prova")) == "salvata"


def test_transazione_del_thread_che_invalida_si_chiude_subito_e_lo_scrive_nel_registro(tmp_path, studio, caplog):
    percorso = studio(tmp_path / "studio.db")
    db = StudioDB.get(percorso)
    _scrivi(db, "prova", "salvata")
    mia = db.conn
    mia.execute("INSERT OR REPLACE INTO _meta VALUES ('prova','a metà')")

    with caplog.at_level("WARNING", logger="pct.storage"):
        StudioDB.invalidate(percorso)

    assert _chiusa(mia) and storage._in_attesa == []
    assert "transazione aperta nello stesso thread" in caplog.text
    assert db.conn is not mia and _leggi(db, "prova") == "salvata"


def test_thread_con_chiusura_rinviata_che_invalida_a_sua_volta_chiude_la_propria_connessione(tmp_path, studio, filo):
    percorso = studio(tmp_path / "studio.db")
    db = StudioDB.get(percorso)

    def apri_transazione() -> sqlite3.Connection:
        db.conn.execute("BEGIN IMMEDIATE")
        return db.conn

    in_transazione = filo.fai(apri_transazione)
    StudioDB.invalidate(percorso)
    assert not _chiusa(in_transazione)

    filo.fai(lambda: StudioDB.invalidate(percorso))

    assert _chiusa(in_transazione) and storage._in_attesa == []
    assert _file_aperti(tmp_path) == 0


def test_connessione_aperta_durante_l_invalidazione_non_viene_riusata(tmp_path, studio):
    percorso = studio(tmp_path / "studio.db")
    db = StudioDB.get(percorso)
    db.chiudi()

    def apre_mentre_si_invalida() -> sqlite3.Connection:
        conn = db._connect()
        StudioDB.invalidate(percorso)  # arriva fra l'apertura e la registrazione
        return conn

    nata_superata = db._apri(apre_mentre_si_invalida)
    dopo = db.conn

    assert dopo is not nata_superata and _chiusa(nata_superata)
    assert dopo.execute("SELECT 1").fetchone()[0] == 1
    assert [voce[0] for voce in db._connessioni] == [dopo]


def test_invalidate_sotto_ritira_anche_le_istanze_gia_sostituite_e_conta_solo_quelle_in_cache(tmp_path, studio, filo):
    percorso = studio(tmp_path / "controllo" / "studio.db")
    fuori = StudioDB.get(studio(tmp_path / "studio-vero" / "studio.db"))
    vecchia = StudioDB.get(percorso)
    StudioDB.invalidate(percorso)
    riaperta, conn_fuori = filo.fai(lambda: vecchia.conn), filo.fai(lambda: fuori.conn)
    conn_nuova = StudioDB.get(percorso).conn

    assert StudioDB.invalidate_sotto(tmp_path / "controllo") == 1
    assert _chiusa(riaperta) and _chiusa(conn_nuova) and not _chiusa(conn_fuori)
    assert StudioDB.invalidate_sotto(tmp_path / "controllo") == 0
    assert _file_aperti(tmp_path / "controllo") == 0


def test_invalidare_uno_studio_non_tocca_le_connessioni_dell_altro(tmp_path, studio, filo):
    primo = StudioDB.get(studio(tmp_path / "studio-a" / "studio.db"))
    secondo = StudioDB.get(studio(tmp_path / "studio-b" / "studio.db"))
    _scrivi(secondo, "studio", "b")
    conn_primo = filo.fai(lambda: primo.conn)
    conn_secondo, mia_secondo = filo.fai(lambda: secondo.conn), secondo.conn

    StudioDB.invalidate(str(primo.db_path))

    assert _chiusa(conn_primo)
    assert not _chiusa(conn_secondo) and not _chiusa(mia_secondo)
    assert StudioDB.get(str(secondo.db_path)) is secondo
    assert secondo.conn is mia_secondo and filo.fai(lambda: secondo.conn) is conn_secondo
    assert filo.fai(lambda: _leggi(secondo, "studio")) == "b"
    assert _file_aperti(tmp_path / "studio-a") == 0
    assert _file_aperti(tmp_path / "studio-b") > 0


def test_molti_cicli_di_uso_e_invalidazione_non_fanno_crescere_i_file_aperti(tmp_path, studio, filo):
    percorso = studio(tmp_path / "studio.db")
    prima_istanza = StudioDB.get(percorso)

    def ciclo() -> None:
        db = StudioDB.get(percorso)
        db.conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
        filo.fai(lambda: db.conn.execute("SELECT 1").fetchone())  # thread che resta vivo
        filo.fai(lambda: prima_istanza.conn.execute("SELECT 1").fetchone())  # istanza rimasta in mano
        finito = threading.Thread(target=lambda: db.conn.execute("SELECT 1").fetchone())
        finito.start()
        finito.join(10)
        StudioDB.invalidate(percorso)

    for _ in range(3):
        ciclo()
    dopo_pochi = _file_aperti(tmp_path)
    for _ in range(25):
        ciclo()
    assert _file_aperti(tmp_path) == dopo_pochi == 0
    assert len(storage._sostituite[str(prima_istanza.db_path)]) <= 2
    assert storage._in_attesa == []
