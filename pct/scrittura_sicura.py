"""Scrittura sicura dei file dello studio: o il file nuovo c'è per intero, o resta quello di prima.

Regole (art. 20 CAD, art. 3 D.M. 44/2011: integrità dei documenti informatici):

1. **Atomica**: si scrive un file provvisorio nella stessa cartella, lo si porta sul disco (``fsync``) e solo
   allora prende il nome definitivo (``os.replace``). Un'interruzione a metà non lascia mai un documento
   troncato.
2. **Solo byte**: nessuna apertura in modalità testo, nessuna ricodifica. Chi ha un testo lo codifica da sé.
3. **Leggibile dall'app**: il file provvisorio nasce riservato (0600); prima di prendere il nome definitivo
   riceve i permessi del file che sostituisce (o quelli ordinari dello studio) e, se scrive un processo
   amministratore (scheduler e OCR sul server girano come root), il proprietario della cartella: l'app, che
   gira con un altro utente, deve poterlo leggere e sostituire. Se la cartella è dell'amministratore il file
   resta suo, ma mai riservato: almeno 0640 con il gruppo dell'app (``IUSENTRA_WEB_UID_GID``), altrimenti
   0644, qualunque sia la maschera dei permessi del processo.
5. **Nessun collegamento come destinazione**: se il nome definitivo è un collegamento simbolico la scrittura
   è rifiutata; il collegamento non si sostituisce e il suo bersaglio non si tocca.
4. **Proprietà solo su ciò che si è appena creato**: il proprietario si cambia soltanto sul descrittore del
   file o della cartella che questo processo ha creato in quel momento. Mai per nome, mai in modo ricorsivo,
   mai su file esistenti: in una cartella scrivibile dall'app un cambio per nome fatto da un amministratore
   si può deviare con un collegamento verso file altrui. La sistemazione dei file già esistenti è
   un'operazione di amministrazione esplicita, non codice dell'app.
"""

from __future__ import annotations

import logging
import os
import stat
import tempfile
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

MODO_FILE = 0o644
_BLOCCO_MASCHERA = threading.Lock()


def _leggi_maschera() -> int:
    # os.umask si legge solo cambiandola: si fa una volta, all'import, sotto blocco, e la si rimette subito.
    with _BLOCCO_MASCHERA:
        corrente = os.umask(0o022)
        os.umask(corrente)
    return corrente


_MASCHERA = _leggi_maschera()


def _maschera() -> int:
    return _MASCHERA


def utente_app_dichiarato() -> tuple[int, int] | None:
    """``(uid, gid)`` dell'app dalla configurazione del server (``IUSENTRA_WEB_UID_GID``), se c'è."""
    valore = str(os.getenv("IUSENTRA_WEB_UID_GID") or "").strip()
    if not valore:
        return None
    uid, _, gid = valore.partition(":")
    try:
        return int(uid), int(gid or uid)
    except ValueError:
        logger.warning("IUSENTRA_WEB_UID_GID non valido: %r", valore)
        return None


class DestinazioneNonAmmessa(PermissionError):
    """Il nome definitivo è un collegamento simbolico (o non è un file): la scrittura è rifiutata."""


def _amministratore() -> bool:
    return hasattr(os, "geteuid") and os.geteuid() == 0


def _affida_cartella_creata(nuova: Path) -> None:
    """Dà alla cartella appena creata dal processo amministratore il proprietario della cartella che la contiene.

    Sicurezza: la cartella madre è scrivibile dall'utente dell'app, che potrebbe sostituire il nome appena
    creato con un collegamento. Per questo non si usa mai il nome: si apre la voce senza seguire collegamenti,
    si verifica sul descrittore che sia una cartella ancora dell'amministratore e si cambia il proprietario di
    quel descrittore. Nessun cambio ricorsivo, mai su file già esistenti.
    """
    try:
        genitore_fd = os.open(nuova.parent, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return
    try:
        genitore = os.fstat(genitore_fd)
        if genitore.st_uid == 0:
            return  # cartella dell'amministratore: niente da affidare
        descrittore = os.open(nuova.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=genitore_fd)
        try:
            stato = os.fstat(descrittore)
            if stat.S_ISDIR(stato.st_mode) and stato.st_uid == 0:
                os.fchown(descrittore, genitore.st_uid, genitore.st_gid)
        finally:
            os.close(descrittore)
    except OSError as exc:
        logger.warning("Proprietario non assegnato alla cartella %s: %s", nuova, exc)
    finally:
        os.close(genitore_fd)


def crea_cartella(percorso: str | os.PathLike[str]) -> Path:
    """Crea la cartella (e quelle mancanti sopra); se le crea un amministratore le affida allo studio."""
    cartella = Path(percorso)
    if cartella.is_dir():
        return cartella
    mancanti: list[Path] = []
    corrente = cartella
    while not corrente.exists() and corrente != corrente.parent:
        mancanti.append(corrente)
        corrente = corrente.parent
    for nuova in reversed(mancanti):
        try:
            os.mkdir(nuova)
        except FileExistsError:
            continue  # creata nel frattempo da un altro processo: non è nostra
        if _amministratore():
            _affida_cartella_creata(nuova)
    return cartella


_AVVISO_DATO = False


def _avvisa_gruppo_sconosciuto(destinazione: Path) -> None:
    global _AVVISO_DATO
    if not _AVVISO_DATO:
        _AVVISO_DATO = True
        logger.warning("IUSENTRA_WEB_UID_GID assente: i file scritti dall'amministratore in cartelle "
                       "dell'amministratore restano non leggibili dall'app (es. %s).", destinazione)


def scrivi_atomico(percorso: str | os.PathLike[str], contenuto: bytes, *, modo: int | None = None) -> Path:
    """Scrive ``contenuto`` in ``percorso`` senza mai lasciare un file a metà; restituisce il percorso."""
    if not isinstance(contenuto, (bytes, bytearray, memoryview)):
        raise TypeError("scrivi_atomico accetta solo byte: il testo va codificato da chi lo scrive.")
    destinazione = Path(percorso)
    cartella = destinazione.parent
    try:
        precedente = os.lstat(destinazione)  # mai seguire un collegamento: i permessi sarebbero del bersaglio
    except OSError:
        precedente = None
    if precedente is not None and not stat.S_ISREG(precedente.st_mode):
        raise DestinazioneNonAmmessa(f"La destinazione non è un file ordinario (collegamento o cartella): {destinazione}")
    if modo is None:
        modo = (precedente.st_mode & 0o777) if precedente is not None else (MODO_FILE & ~_maschera())
    descrittore, provvisorio = tempfile.mkstemp(prefix=f".{destinazione.name[:80]}.", suffix=".tmp", dir=cartella)
    try:
        with os.fdopen(descrittore, "wb") as flusso:
            flusso.write(contenuto)
            flusso.flush()
            os.fsync(flusso.fileno())
            gruppo = -1
            if _amministratore():
                riferimento = os.stat(cartella)  # il proprietario è quello della cartella dello studio
                if riferimento.st_uid != 0:
                    os.fchown(flusso.fileno(), riferimento.st_uid, riferimento.st_gid)
                    modo |= 0o400
                else:
                    # Cartella dell'amministratore: il file resta suo, ma l'app deve poterlo leggere.
                    app = utente_app_dichiarato()
                    if app is not None and app[0] != 0:
                        gruppo = app[1]
                        modo |= 0o640
                    else:
                        # Gruppo dell'app sconosciuto: mai aprire il file a «tutti» (dati riservati dei clienti).
                        # Resta il modo prudente; il controllo d'integrità notturno lo segnala come non leggibile.
                        _avvisa_gruppo_sconosciuto(destinazione)
            if gruppo >= 0:
                os.fchown(flusso.fileno(), -1, gruppo)
            if hasattr(os, "fchmod"):
                os.fchmod(flusso.fileno(), modo)
        try:
            attuale = os.lstat(destinazione)
        except OSError:
            attuale = None
        if attuale is not None and not stat.S_ISREG(attuale.st_mode):
            raise DestinazioneNonAmmessa(f"La destinazione è diventata un collegamento: {destinazione}")
        os.replace(provvisorio, destinazione)
    except BaseException:
        try:
            os.unlink(provvisorio)
        except OSError:
            pass
        raise
    try:  # il cambio di nome deve arrivare sul disco; non tutti i sistemi lo consentono sulle cartelle
        cartella_fd = os.open(cartella, os.O_RDONLY)
        try:
            os.fsync(cartella_fd)
        finally:
            os.close(cartella_fd)
    except OSError:
        pass
    return destinazione


def copia_atomica(origine: str | os.PathLike[str], destinazione: str | os.PathLike[str]) -> Path:
    """Copia un file byte per byte con le stesse garanzie di :func:`scrivi_atomico`."""
    return scrivi_atomico(destinazione, Path(origine).read_bytes())


def leggi_file_proprio(percorso: str | os.PathLike[str]) -> bytes:
    """Legge un file provvisorio creato da questo processo, rifiutando collegamenti e file di altri utenti."""
    descrittore = os.open(percorso, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(descrittore, "rb") as flusso:
        stato = os.fstat(flusso.fileno())
        if not stat.S_ISREG(stato.st_mode) or stato.st_nlink != 1 or (hasattr(os, "geteuid") and stato.st_uid != os.geteuid()):
            raise PermissionError(f"File provvisorio non attendibile: {percorso}")
        return flusso.read()


__all__ = [
    "DestinazioneNonAmmessa", "copia_atomica", "crea_cartella", "leggi_file_proprio", "scrivi_atomico",
    "utente_app_dichiarato",
]
