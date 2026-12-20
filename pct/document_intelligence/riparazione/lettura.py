"""Rilettura sulla copia riparata: l'estrattore prova da sé a riparare un documento che non riesce a leggere.

Il difetto si ripara nel momento in cui si presenta, da qualunque lettore (indice documentale, motori
dell'archivio, anteprime): la copia derivata vive solo in memoria, l'originale e la sua impronta non cambiano.
Il risultato dichiara lo strumento usato fra gli avvisi e nel nome del motore di estrazione.
"""
from __future__ import annotations

import logging
from contextvars import ContextVar
from typing import Any, Callable

from .strumenti import CODICE_PDF_PROTETTO, CopiaLettura, PdfProtetto, copia_riparata

logger = logging.getLogger(__name__)
# Guasti che non dipendono dal contenuto: nessuno strumento sul contenuto può ripararli.
NON_DAL_CONTENUTO = frozenset({"encrypted_document", "file_too_large", "unsupported_file_type", "not_applicable",
                               "encrypted_envelope", "empty_file"})
_PROFONDITA: ContextVar[int] = ContextVar("riparazione_profondita", default=0)
_ESEGUITE: ContextVar[list[dict[str, str]] | None] = ContextVar("riparazioni_eseguite", default=None)
_TENTATIVI_PER_DOCUMENTO = 3


class riparazioni_del_giro:
    """Raccoglie le riparazioni riuscite mentre si legge una fonte: ``with riparazioni_del_giro() as elenco``."""

    def __enter__(self) -> list[dict[str, str]]:
        self._elenco: list[dict[str, str]] = []
        self._gettone = _ESEGUITE.set(self._elenco)
        return self._elenco

    def __exit__(self, *_exc: Any) -> None:
        _ESEGUITE.reset(self._gettone)


def _annota(risultato: Any, copia: CopiaLettura) -> Any:
    avviso = (f"Lettura eseguita su una copia di lettura riparata ({copia.strumento}). "
              "L'originale conservato non è stato modificato." + (f" {copia.nota}" if copia.nota else ""))
    risultato.warnings.insert(0, avviso)
    risultato.extraction_engine = f"{risultato.extraction_engine}+riparazione-{copia.codice}"
    elenco = _ESEGUITE.get()
    if elenco is not None:
        elenco.append(copia.collegamento())
    return risultato


def rileggi_da_copia_riparata(contenuto: bytes, nome: str, tipo: str, fallito: Any,
                              estrai: Callable[[bytes, str, str], Any]) -> Any:
    """Se la lettura è fallita per un difetto del contenuto, ripara una copia e rilegge; altrimenti ``fallito``.

    Non solleva mai: una riparazione che non riesce lascia l'errore originale, con il suo codice.
    """
    if fallito.ok or fallito.error_code in NON_DAL_CONTENUTO or not contenuto or _PROFONDITA.get() >= 2:
        return fallito
    gettone = _PROFONDITA.set(_PROFONDITA.get() + 1)
    try:
        saltati: set[str] = set()
        for _ in range(_TENTATIVI_PER_DOCUMENTO):
            try:
                copia = copia_riparata(contenuto, nome, tipo, salta=frozenset(saltati))
            except PdfProtetto:
                fallito.error_code = CODICE_PDF_PROTETTO
                fallito.error_message = "Il PDF è protetto da una password di apertura."
                return fallito
            if copia is None:
                return fallito
            riletto = estrai(copia.contenuto, copia.nome, copia.tipo)
            if riletto.ok and str(riletto.text or "").strip():
                return _annota(riletto, copia)
            if not copia.codice.startswith("pdf-"):
                return fallito
            saltati.add(copia.codice[4:])  # la copia non si legge: si prova lo strumento successivo
        return fallito
    except Exception as exc:  # la riparazione è un tentativo in più: non deve mai peggiorare l'esito
        logger.warning("Riparazione automatica di %s interrotta: %s", nome, type(exc).__name__, exc_info=True)
        return fallito
    finally:
        _PROFONDITA.reset(gettone)
