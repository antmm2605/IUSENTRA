"""Classificazione unica dei guasti di lettura: del documento o del sistema.

Regola (docs/REGISTRO_LETTURE.md, «Isolamento dei guasti»): un guasto di UN documento chiude solo quel
documento, con il suo codice e il motivo in italiano; gli altri documenti del fascicolo proseguono. Solo un
guasto di SISTEMA (registro o database non raggiungibile, memoria esaurita, disco pieno o in sola lettura,
troppi file aperti) interrompe il giro, che la coda riprende da sola.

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

# Errori del sistema operativo che non dipendono dal file letto.
_ERRNO_DI_SISTEMA = frozenset({
    errno.ENOSPC, errno.EDQUOT, errno.EROFS, errno.EMFILE, errno.ENFILE, errno.ENOMEM,
})
_MODULI_DATABASE = frozenset({"psycopg", "psycopg2", "sqlalchemy"})
# Una lettura che fa cadere il lettore (processo ucciso, memoria esaurita, blocco) non si ritenta all'infinito.
TENTATIVI_INTERROTTI_MASSIMI = 3

CODICE_GENERICO = "source_processing_failed"
CODICE_SISTEMA = "system_failure"
CODICE_CHIAVE_MANCANTE = "document_key_missing"
CODICE_LETTORE_CADUTO = "reading_crashed_repeatedly"
# Codici che non descrivono un difetto del documento: la lettura si riprende da sola (configurazione o attesa).
CODICI_RIPROVABILI = frozenset({CODICE_CHIAVE_MANCANTE})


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


def guasto_di_sistema(exc: BaseException) -> bool:
    """Vero solo per i guasti che non si possono attribuire al documento."""
    import sqlite3

    from pct.registro_letture import RegistroLettureError

    if isinstance(exc, (sqlite3.Error, RegistroLettureError, MemoryError)):
        return True
    if isinstance(exc, OSError) and exc.errno in _ERRNO_DI_SISTEMA:
        return True
    if type(exc).__name__ == "DocumentAISchemaNotPrepared":
        return True
    return type(exc).__module__.split(".", 1)[0] in _MODULI_DATABASE


def _codice(exc: BaseException) -> str:
    import subprocess
    from concurrent.futures import TimeoutError as FuturesTimeout

    dichiarato = str(getattr(exc, "codice", "") or "").strip()
    if dichiarato:
        return dichiarato
    nome = type(exc).__name__
    if nome == "ChiaveDocumentiMancante":
        return CODICE_CHIAVE_MANCANTE
    if nome == "InvalidTag":
        return "encrypted_document_damaged"
    if isinstance(exc, (FileNotFoundError, NotADirectoryError, IsADirectoryError)):
        return "source_unavailable"
    if isinstance(exc, PermissionError):
        return "source_access_denied"
    if isinstance(exc, (TimeoutError, FuturesTimeout, subprocess.TimeoutExpired)) or "timeout" in str(exc).lower():
        return "reading_timeout"
    if isinstance(exc, OSError):
        return "source_io_error"
    if isinstance(exc, RecursionError):
        return "document_too_complex"
    from .security import DocumentAIValidationError

    if isinstance(exc, DocumentAIValidationError):
        return "file_too_large" if "limite" in str(exc).lower() else "source_validation_failed"
    return CODICE_GENERICO


def classifica(exc: BaseException) -> Guasto:
    """Il guasto con codice, motivo in italiano e causa tecnica; non solleva mai."""
    from .motivi_lettura import motivo_per_avvocato

    causa = f"{type(exc).__name__}: {exc}"[:300]
    try:
        if guasto_di_sistema(exc):
            return Guasto(CODICE_SISTEMA, "Il servizio di lettura non è disponibile in questo momento: "
                          "la lettura riprende da sola.", causa, sistema=True, riprovabile=True)
        codice = _codice(exc)
        messaggio = str(getattr(exc, "messaggio", "") or "") or (str(exc) if codice == "source_validation_failed" else "")
        return Guasto(codice, motivo_per_avvocato(codice, messaggio), causa, riprovabile=codice in CODICI_RIPROVABILI)
    except Exception:  # la classificazione non può diventare essa stessa un guasto del giro
        logger.exception("Classificazione del guasto non riuscita")
        return Guasto(CODICE_GENERICO, motivo_per_avvocato(CODICE_GENERICO), causa)


def registra_nel_log(exc: BaseException, *, fascicolo: str = "", documento: str = "", lettore: str = "") -> Guasto:
    """Classifica e scrive la traccia completa nel log: all'avvocato arriva solo il motivo."""
    guasto = classifica(exc)
    logger.warning("Guasto %s di lettura (%s) fascicolo=%s documento=%s lettore=%s: %s",
                   "di sistema" if guasto.sistema else "del documento", guasto.codice, fascicolo, documento, lettore,
                   guasto.causa, exc_info=(type(exc), exc, exc.__traceback__))
    return guasto


__all__ = [
    "CODICE_CHIAVE_MANCANTE", "CODICE_GENERICO", "CODICE_LETTORE_CADUTO", "CODICE_SISTEMA", "CODICI_RIPROVABILI",
    "Guasto", "TENTATIVI_INTERROTTI_MASSIMI", "classifica", "guasto_di_sistema", "registra_nel_log",
]
