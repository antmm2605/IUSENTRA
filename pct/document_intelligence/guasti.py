"""Classificazione unica dei guasti di lettura: del documento o del sistema.

Regola (docs/REGISTRO_LETTURE.md, «Isolamento dei guasti»): un guasto di UN documento chiude solo quel
documento, con il suo codice e il motivo in italiano; gli altri documenti del fascicolo proseguono. Solo un
guasto di SISTEMA (registro o database non raggiungibili, anche se l'errore arriva avvolto da un'altra
eccezione; connessione rifiutata o interrotta; memoria esaurita; disco pieno, in sola lettura o in errore di
I/O; file system di rete non più valido; troppi file aperti; chiave dei documenti dello studio mancante, o
rifiutata da più cifrati di fila nello stesso giro) interrompe il giro, che la coda riprende da sola.

Default prudente: un'eccezione sconosciuta è del documento. La causa tecnica va nel log e nel campo
``causa`` della ricevuta (audit: art. 20 CAD), mai nel motivo mostrato all'avvocato.

Tutti i lettori (indice documentale, motore documenti, motore PEC, OCR) chiedono a questo modulo:
``publication.system_failure`` e ``archivio_letture_tentativi.errore_di_sistema`` sono solo alias.
"""
from __future__ import annotations

import errno
import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Errori del sistema operativo che non dipendono dal file letto: disco, descrittori, memoria, I/O del
# dispositivo (EIO), file system di rete non più valido (ESTALE), risorsa momentaneamente occupata (EAGAIN).
_ERRNO_DI_SISTEMA = frozenset({
    errno.ENOSPC, errno.EDQUOT, errno.EROFS, errno.EMFILE, errno.ENFILE, errno.ENOMEM,
    errno.EIO, errno.ESTALE, errno.EAGAIN,
})
_MODULI_DATABASE = frozenset({"psycopg", "psycopg2", "psycopg_pool", "sqlalchemy"})
# Nomi delle eccezioni che non sono mai del documento, da qualunque modulo arrivino.
_NOMI_DI_SISTEMA = frozenset({"DocumentAISchemaNotPrepared", "ChiaveDocumentiMancante", "ChiaveRifiutata"})
# Una lettura che fa cadere il lettore (processo ucciso, memoria esaurita, blocco) non si ritenta all'infinito.
TENTATIVI_INTERROTTI_MASSIMI = 3
# Sigillo AES-GCM rifiutato su tanti documenti di fila nello stesso giro: non sono i file a essere rovinati,
# è la chiave dello studio a essere sbagliata o cambiata. Il giro si ferma invece di segnare tutto l'archivio.
CHIAVE_RIFIUTATA_CONSECUTIVI = 3
# Profondità massima della catena di cause esaminata (``raise ... from``, eccezione durante la gestione).
_PROFONDITA_CAUSE = 8

CODICE_GENERICO = "source_processing_failed"
CODICE_SISTEMA = "system_failure"
CODICE_CHIAVE_MANCANTE = "document_key_missing"
CODICE_CHIAVE_RIFIUTATA = "document_key_rejected"
CODICE_LETTORE_CADUTO = "reading_crashed_repeatedly"
# Codici che non descrivono un difetto del documento: la lettura si riprende da sola (configurazione o attesa).
CODICI_RIPROVABILI = frozenset({CODICE_CHIAVE_MANCANTE, CODICE_CHIAVE_RIFIUTATA, CODICE_LETTORE_CADUTO})


def catena(exc: BaseException):
    """L'eccezione e le sue cause (``__cause__``, ``__context__`` non soppresso), senza cicli."""
    visti: set[int] = set()
    corrente: BaseException | None = exc
    while corrente is not None and id(corrente) not in visti and len(visti) < _PROFONDITA_CAUSE:
        visti.add(id(corrente))
        yield corrente
        corrente = corrente.__cause__ or (None if corrente.__suppress_context__ else corrente.__context__)


def _sigillo_rifiutato(exc: BaseException) -> bool:
    return any(type(voce).__name__ == "InvalidTag" for voce in catena(exc))


class ChiaveRifiutata(RuntimeError):
    """Il sigillo AES-GCM è rifiutato da troppi documenti di fila: guasto di sistema che ferma il giro."""

    codice = CODICE_CHIAVE_RIFIUTATA


def eccezione_del_giro(guasto: "Guasto", exc: BaseException) -> BaseException:
    """L'eccezione da far risalire al giro per un guasto di sistema.

    Il sigillo rifiutato di per sé è un errore del documento per chi lo riceve (indicizzatore, coda): quando
    la serie dice che è la chiave, risale come ``ChiaveRifiutata`` (causa: il rifiuto originale).
    """
    if guasto.codice == CODICE_CHIAVE_RIFIUTATA and not isinstance(exc, ChiaveRifiutata):
        errore = ChiaveRifiutata(guasto.motivo)
        errore.__cause__ = exc
        return errore
    return exc


class GiroDiLettura:
    """Memoria di un giro di lettura: quanti documenti di fila hanno rifiutato il sigillo AES-GCM.

    Il guasto di un solo cifrato è del documento; tre di fila nello stesso giro sono della chiave (sistema).
    Lo stato vive in un dizionario del chiamante (anche i conteggi del giro), con un solo campo intero.
    """

    CAMPO = "sigilli_rifiutati_di_fila"

    def __init__(self, stato: dict | None = None) -> None:
        self.stato = stato if stato is not None else {}

    @property
    def rifiutati_di_fila(self) -> int:
        return int(self.stato.get(self.CAMPO) or 0)

    def annota(self, exc: BaseException) -> int:
        """Registra l'esito negativo; restituisce quanti sigilli rifiutati di fila (0 se non è un sigillo)."""
        valore = self.rifiutati_di_fila + 1 if _sigillo_rifiutato(exc) else 0
        if valore:
            self.stato[self.CAMPO] = valore
        else:
            self.stato.pop(self.CAMPO, None)
        return valore

    def interrompi_serie(self) -> None:
        """Un documento letto, o fallito per altro, interrompe la serie: i rifiuti precedenti erano dei file."""
        self.stato.pop(self.CAMPO, None)


@dataclass(frozen=True)
class Guasto:
    """Che cosa è successo: codice stabile, motivo per l'avvocato, causa tecnica per l'audit."""

    codice: str
    motivo: str
    causa: str
    sistema: bool = False
    riprovabile: bool = False

    def esito(self) -> dict[str, str]:
        """I campi della ricevuta negativa nel registro delle letture."""
        return {"error_code": self.codice, "motivo": self.motivo, "causa": self.causa}


def _di_sistema(exc: BaseException) -> bool:
    import sqlite3

    from pct.registro_letture import RegistroLettureError

    if isinstance(exc, (sqlite3.Error, RegistroLettureError, MemoryError)):
        return True
    # Rete verso database, registro o servizi interni. Il tubo rotto di un estrattore (BrokenPipeError) resta
    # del documento: il programma esterno è caduto su quel file.
    if isinstance(exc, ConnectionError) and not isinstance(exc, BrokenPipeError):
        return True
    if isinstance(exc, OSError) and exc.errno in _ERRNO_DI_SISTEMA:
        return True
    if type(exc).__name__ in _NOMI_DI_SISTEMA:
        return True
    return type(exc).__module__.split(".", 1)[0] in _MODULI_DATABASE


def guasto_di_sistema(exc: BaseException) -> bool:
    """Vero solo per i guasti che non si possono attribuire al documento, anche se incapsulati.

    Si risale la catena delle cause: un errore del database avvolto da un'eccezione dell'estrattore o del
    lettore resta un errore del database. ``raise ... from None`` interrompe la catena, come in Python.
    """
    return any(_di_sistema(voce) for voce in catena(exc))


def conta_tentativo(exc: BaseException) -> bool:
    """Guasti di sistema che possono dipendere dal file letto: memoria esaurita, errore di I/O del disco.

    Fermano il giro ma il tentativo si conta sul documento: se si ripetono sempre sullo stesso file (un PDF
    che esaurisce la memoria, un settore illeggibile) al quarto tentativo si chiude lui, non il fascicolo.
    """
    return any(isinstance(voce, MemoryError) or (isinstance(voce, OSError) and voce.errno == errno.EIO)
               for voce in catena(exc))


def _codice(exc: BaseException) -> str:
    import subprocess
    from concurrent.futures import TimeoutError as FuturesTimeout

    dichiarato = str(getattr(exc, "codice", "") or "").strip()
    if dichiarato:
        return dichiarato
    if _sigillo_rifiutato(exc):
        return "encrypted_document_damaged"
    if isinstance(exc, (FileNotFoundError, NotADirectoryError, IsADirectoryError)):
        return "source_unavailable"
    if isinstance(exc, PermissionError):
        return "source_access_denied"
    # Solo i tipi: una parola «timeout» nel messaggio di un'eccezione qualsiasi non dice che cosa è successo.
    if isinstance(exc, (TimeoutError, FuturesTimeout, subprocess.TimeoutExpired)):
        return "reading_timeout"
    if isinstance(exc, OSError):
        return "source_io_error"
    if isinstance(exc, RecursionError):
        return "document_too_complex"
    from .security import DocumentAIValidationError

    if isinstance(exc, DocumentAIValidationError):
        return "file_too_large" if "limite" in str(exc).lower() else "source_validation_failed"
    return CODICE_GENERICO


def _guasto_di_sistema(exc: BaseException, causa: str) -> Guasto:
    if any(type(voce).__name__ == "ChiaveDocumentiMancante" for voce in catena(exc)):
        return Guasto(CODICE_CHIAVE_MANCANTE, "La chiave dei documenti dello studio non è configurata sul server: "
                      "è un guasto di configurazione, non dei documenti. La lettura riprende da sola appena la "
                      "chiave è disponibile.", causa, sistema=True, riprovabile=True)
    return Guasto(CODICE_SISTEMA, "Il servizio di lettura non è disponibile in questo momento: "
                  "la lettura riprende da sola.", causa, sistema=True, riprovabile=True)


def classifica(exc: BaseException, *, giro: GiroDiLettura | None = None) -> Guasto:
    """Il guasto con codice, motivo in italiano e causa tecnica; non solleva mai.

    ``giro``: la memoria del giro in corso. Con ``CHIAVE_RIFIUTATA_CONSECUTIVI`` sigilli AES-GCM rifiutati di
    fila il guasto è della chiave dello studio (sistema), non dell'ennesimo documento.
    """
    from .motivi_lettura import motivo_per_avvocato

    causa = f"{type(exc).__name__}: {exc}"[:300]
    try:
        if guasto_di_sistema(exc):
            return _guasto_di_sistema(exc, causa)
        if giro is not None and giro.annota(exc) >= CHIAVE_RIFIUTATA_CONSECUTIVI:
            return Guasto(CODICE_CHIAVE_RIFIUTATA, "La chiave dei documenti dello studio non apre "
                          f"{giro.rifiutati_di_fila} documenti cifrati di fila: è la chiave a essere sbagliata o "
                          "cambiata, non i documenti. La lettura riprende da sola quando la chiave è corretta.",
                          causa, sistema=True, riprovabile=True)
        codice = _codice(exc)
        messaggio = str(getattr(exc, "messaggio", "") or "") or (str(exc) if codice == "source_validation_failed" else "")
        return Guasto(codice, motivo_per_avvocato(codice, messaggio), causa, riprovabile=codice in CODICI_RIPROVABILI)
    except Exception:  # la classificazione non può diventare essa stessa un guasto del giro
        logger.exception("Classificazione del guasto non riuscita")
        return Guasto(CODICE_GENERICO, motivo_per_avvocato(CODICE_GENERICO), causa)


def registra_nel_log(exc: BaseException, *, fascicolo: str = "", documento: str = "", lettore: str = "",
                     giro: GiroDiLettura | None = None) -> Guasto:
    """Classifica e scrive la traccia completa nel log: all'avvocato arriva solo il motivo."""
    guasto = classifica(exc, giro=giro)
    logger.warning("Guasto %s di lettura (%s) fascicolo=%s documento=%s lettore=%s: %s",
                   "di sistema" if guasto.sistema else "del documento", guasto.codice, fascicolo, documento, lettore,
                   guasto.causa, exc_info=(type(exc), exc, exc.__traceback__))
    return guasto


__all__ = [
    "CHIAVE_RIFIUTATA_CONSECUTIVI", "CODICE_CHIAVE_MANCANTE", "CODICE_CHIAVE_RIFIUTATA", "CODICE_GENERICO",
    "CODICE_LETTORE_CADUTO", "CODICE_SISTEMA", "CODICI_RIPROVABILI", "ChiaveRifiutata", "GiroDiLettura", "Guasto",
    "TENTATIVI_INTERROTTI_MASSIMI", "catena", "classifica", "conta_tentativo", "eccezione_del_giro", "guasto_di_sistema", "registra_nel_log",
]
