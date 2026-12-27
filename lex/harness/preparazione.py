"""Vocabolari, indici e pesi che la prima domanda a voce caricherebbe da sola.

Telefonata di prova del 27/12/2026: appena riavviato il programma, la prima domanda di diritto aspettava 7,8 secondi e
le successive meno di uno. Qui si aprono in anticipo gli stessi archivi, con le stesse funzioni della domanda: nessun
modello viene interrogato e nessun dato dello studio viene letto. Lo chiama ``web/services/riscaldamento_avvio.py``.
"""
from __future__ import annotations

import logging
import time
from typing import Callable

_log = logging.getLogger(__name__)
_DOMANDA = "che cos'è la prescrizione?"


def _vocabolario() -> None:
    from legal_ocr.lessico import italiano
    from lex.harness.normalizzazione import normalizza_richiesta

    italiano.vocabolario_completo()
    italiano.conosce("raccomandazione")
    normalizza_richiesta("il vicino a apperto una finestra")


def _argomenti() -> None:
    from lex.harness import argomenti, voce_istituto
    from lex.harness.fattispecie import materia_base, materia_domande_frequenti

    argomenti.schede()
    materia_base.domanda_generale(_DOMANDA)
    materia_domande_frequenti.domanda_frequente(_DOMANDA)
    voce_istituto.regola_chiesta(_DOMANDA)
    voce_istituto.articolo_chiesto(_DOMANDA)


def _latino() -> None:
    from lex.harness import glossario_latino
    from lex.voce_giuridica import latino_sentito

    glossario_latino.chieste("che cosa vuol dire more uxorio?")
    latino_sentito.significato_chiesto("Che cosa vuol dire moroxorio?")


def _norme() -> None:
    from lex.conoscenza import consultazione
    from lex.harness import rubriche

    rubriche.candidati(_DOMANDA)
    consultazione.visibili()


def _decisione() -> None:
    from lex.harness import decisione, vicini

    if decisione.presente():
        decisione.apri()
    if vicini.attivo():
        vicini.apri()


PASSI: tuple[tuple[str, Callable[[], None]], ...] = (
    ("vocabolario", _vocabolario), ("argomenti", _argomenti), ("latino", _latino), ("norme", _norme), ("decisione", _decisione))


def prepara() -> dict[str, float]:
    """Apre tutto, un archivio alla volta; un archivio mancante non ferma gli altri. Restituisce i tempi."""
    tempi: dict[str, float] = {}
    for nome, lavoro in PASSI:
        avvio = time.monotonic()
        try:
            lavoro()
        except Exception:  # la domanda vera caricherà da sola ciò che qui manca
            _log.warning("Preparazione di Lex: passo «%s» non completato", nome, exc_info=True)
        else:
            tempi[nome] = round(time.monotonic() - avvio, 3)
        time.sleep(0)
    return tempi


__all__ = ["PASSI", "prepara"]
