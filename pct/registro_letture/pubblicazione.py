"""Transazioni brevi e prenotazioni contestuali del registro."""
from contextlib import contextmanager
from contextvars import ContextVar
import secrets
import threading
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import algorithms
from cryptography.hazmat.primitives.cmac import CMAC

from .controller_modello import EventoLettura, FonteSuperata, PrenotazionePersa
from .modello import impronta_oggetto
from .lettori import applicabile_lettore

_TRANSAZIONE = ContextVar("letture_transazione", default=None)
_EVENTO = ContextVar("letture_evento", default=None)
_FONTE = ContextVar("letture_fonte", default=None)
_SCHEDA_FINALE = ContextVar("letture_scheda_finale", default=None)
# L'identità serve soltanto ai contesti di questo processo, mai alla persistenza.
# Il MAC AES-256 con chiave casuale evita un'impronta deterministica delle
# credenziali nel DSN, senza cambiare l'identità di istanze equivalenti.
_CHIAVE_IDENTITA = secrets.token_bytes(32)


class ConnessioneControllata:
    """Una connessione del lavoratore verifica il proprietario prima di ogni transazione."""
    def __init__(self, registro, conn):
        self.registro, self.conn = registro, conn

    def __getattr__(self, name):
        return getattr(self.conn, name)

    def __enter__(self):
        self.conn.__enter__()
        try:
            if self.registro.backend_kind != "postgres" and not self.conn.in_transaction:
                self.conn.execute("BEGIN IMMEDIATE")
            verifica_evento(self.registro, self.conn, evento_corrente(self.registro))
            claim = fonte_corrente(self.registro)
            if claim:
                verifica_prenotazione(self.registro, self.conn, claim)
            return self.conn
        except BaseException as exc:
            self.conn.__exit__(type(exc), exc, exc.__traceback__)
            raise

    def __exit__(self, *exc):
        return self.conn.__exit__(*exc)


class ConnessionePrestita:
    """I contesti annidati non confermano o chiudono la transazione proprietaria."""
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __getattr__(self, name):
        if name in {"commit", "rollback", "close"}:
            raise RuntimeError("La transazione appartiene alla pubblicazione")
        return getattr(self.conn, name)


def identita(registro):
    if registro.backend_kind == "postgres":
        mac = CMAC(algorithms.AES256(_CHIAVE_IDENTITA))
        mac.update(registro.postgres_dsn.encode())
        source = mac.finalize().hex()
    else:
        source = str(Path(registro.db_path).resolve())
    return registro.backend_kind, source, threading.get_ident()


def controlla_connessione(registro, conn):
    if not registro.read_only and (evento_corrente(registro) or fonte_corrente(registro)):
        return ConnessioneControllata(registro, conn)
    return conn


def connessione_attiva(registro):
    if registro.read_only:
        return None
    value = _TRANSAZIONE.get()
    return ConnessionePrestita(value[1]) if value and value[0] == identita(registro) else None


@contextmanager
def transazione(registro):
    if registro.read_only:
        raise RuntimeError("Registro aperto in sola lettura")
    active = _TRANSAZIONE.get()
    if active:
        if active[0] != identita(registro):
            raise RuntimeError("Pubblicazione annidata su un registro diverso")
        yield active[1]
        return
    with registro.connection() as conn:
        if registro.backend_kind != "postgres" and not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        token = _TRANSAZIONE.set((identita(registro), conn))
        try:
            yield conn
        finally:
            _TRANSAZIONE.reset(token)


@contextmanager
def evento_in_corso(registro, tenant, fascicolo, worker, generazione):
    event = EventoLettura(str(tenant), str(fascicolo), str(worker), int(generazione))
    token = _EVENTO.set((identita(registro), event))
    try:
        yield event
    finally:
        _EVENTO.reset(token)



def ha_evento_in_corso():
    return _EVENTO.get() is not None


def ha_pubblicazione_in_corso():
    return _TRANSAZIONE.get() is not None


def evento_corrente(registro):
    current = _EVENTO.get()
    return current[1] if current and current[0] == identita(registro) else None


@contextmanager
def preparazione_scheda_evento(registro):
    """Prepara il solo risultato finale del claim, prima di liberare la coda.

    La transazione resta proprietaria della cache e la coda resta ``running``:
    nessun lettore esterno può consumare la scheda della futura conclusione.
    """
    conn, evento = connessione_attiva(registro), evento_corrente(registro)
    if conn is None or evento is None:
        raise PrenotazionePersa("Preparazione della scheda fuori dalla pubblicazione prenotata")
    verifica_evento(registro, conn, evento)
    token = _SCHEDA_FINALE.set((identita(registro), evento, _TRANSAZIONE.get()[1]))
    try:
        yield evento
    finally:
        _SCHEDA_FINALE.reset(token)


def evento_scheda_corrente(registro):
    """Il claim della sola scheda finale, nella sua stessa transazione."""
    corrente, transazione = _SCHEDA_FINALE.get(), _TRANSAZIONE.get()
    if (corrente and transazione and corrente[0] == identita(registro)
            and transazione[0] == corrente[0] and transazione[1] is corrente[2]
            and evento_corrente(registro) == corrente[1] and connessione_attiva(registro) is not None):
        return corrente[1]
    return None


def completa_presidi_evento(registro):
    """Conferma i presidi già eseguiti insieme alla pubblicazione della scheda.

    Il chiamante deve avere completato le verifiche e aperto la transazione di
    pubblicazione. Un errore successivo della cache ripristina anche il claim;
    le richieste arrivate dopo la prenotazione rimangono in pending_presidi.
    """
    conn, evento = connessione_attiva(registro), evento_corrente(registro)
    if conn is None or evento is None:
        raise PrenotazionePersa("Conferma dei presidi fuori dalla pubblicazione prenotata")
    verifica_evento(registro, conn, evento)
    updated = conn.execute(
        "UPDATE letture_eventi SET claimed_presidi=0 "
        "WHERE tenant_id=? AND fascicolo_id=? AND worker_id=? AND claimed_generation=? "
        "AND stato='running' AND lease_until>? RETURNING tenant_id",
        (evento.tenant, evento.fascicolo, evento.worker, evento.generazione, registro._adesso()),
    )
    if updated.fetchone() is None:
        raise PrenotazionePersa("Prenotazione persa prima della conferma dei presidi")


def verifica_evento(registro, conn, evento):
    if evento is None:
        return
    lock = " FOR UPDATE" if registro.backend_kind == "postgres" else ""
    row = conn.execute("SELECT stato,worker_id,claimed_generation,lease_until FROM letture_eventi "
                       "WHERE tenant_id=? AND fascicolo_id=?" + lock,
                       (evento.tenant, evento.fascicolo)).fetchone()
    if (not row or row["stato"] != "running" or row["worker_id"] != evento.worker
            or int(row["claimed_generation"]) != evento.generazione
            or row["lease_until"] <= registro._adesso()):
        raise PrenotazionePersa("Prenotazione del fascicolo persa: risultato non pubblicato")


def verifica_fonte(registro, conn, prenotazione):
    lock = " FOR UPDATE" if registro.backend_kind == "postgres" else ""
    row = conn.execute("SELECT sha256,sha256_archivio,dimensione,presente,origine FROM letture_oggetti "
                       "WHERE tenant_id=? AND fascicolo_id=? AND tipo=? AND oggetto_id=?" + lock,
                       prenotazione.chiave[:4]).fetchone()
    if not row or not row["presente"] or impronta_oggetto(dict(row)) != prenotazione.impronta:
        raise FonteSuperata("La fonte è cambiata: risultato precedente non pubblicato")
    if not applicabile_lettore(prenotazione.lettore, row["origine"]):
        raise FonteSuperata("Il lettore non è applicabile alla provenienza corrente della fonte")


@contextmanager
def lettura_in_corso(registro, prenotazione):
    token = _FONTE.set((identita(registro), prenotazione))
    try:
        yield prenotazione
    finally:
        _FONTE.reset(token)


def fonte_corrente(registro):
    value = _FONTE.get()
    return value[1] if value and value[0] == identita(registro) else None


def verifica_prenotazione(registro, conn, prenotazione):
    if prenotazione.evento and (prenotazione.tenant, prenotazione.fascicolo) != (
            prenotazione.evento.tenant, prenotazione.evento.fascicolo):
        raise PrenotazionePersa("Ambito della fonte diverso dall'evento")
    verifica_evento(registro, conn, prenotazione.evento)
    verifica_fonte(registro, conn, prenotazione)
    lock = " FOR UPDATE" if registro.backend_kind == "postgres" else ""
    row = conn.execute("SELECT stato,token,lease_until FROM letture_lavori WHERE "
                       "tenant_id=? AND fascicolo_id=? AND tipo=? AND oggetto_id=? AND sha256=? AND lettore=?" + lock,
                       prenotazione.chiave).fetchone()
    if (not row or row["stato"] != "running" or row["token"] != prenotazione.token
            or row["lease_until"] <= registro._adesso()):
        raise PrenotazionePersa("Prenotazione della fonte persa: nessuna scrittura")
    return row


def aggiorna_fonte(registro, prenotazione):
    _FONTE.set((identita(registro), prenotazione))


@contextmanager
def pubblicazione_lettura(registro, prenotazione):
    with transazione(registro) as conn:
        row = verifica_prenotazione(registro, conn, prenotazione)
        yield conn
        verifica_evento(registro, conn, prenotazione.evento)
        verifica_fonte(registro, conn, prenotazione)
        if row["lease_until"] <= registro._adesso():
            raise PrenotazionePersa("Prenotazione scaduta durante la pubblicazione: transazione annullata")


@contextmanager
def pubblicazione_evento(registro):
    with transazione(registro) as conn:
        verifica_evento(registro, conn, evento_corrente(registro))
        yield conn
        verifica_evento(registro, conn, evento_corrente(registro))
