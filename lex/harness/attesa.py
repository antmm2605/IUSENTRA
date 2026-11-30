"""Attesa dei servizi esterni del riconoscimento (embedding dei vicini e delle schede, classificatore): avvio a freddo.

Un modello appena caricato risponde alla prima chiamata in molti secondi, poi in decimi. Con un solo limite corto la prima
domanda dopo l'avvio scadeva, il servizio veniva dato per spento per sessanta secondi e Lex tornava alle sole regole
proprio mentre il servizio si stava scaldando (misura del 28/11/2026: a freddo, con le sole regole, l'impugnazione del
licenziamento al posto dell'appello di lavoro). Lo schema, uguale per tutti i servizi:

- la prima chiamata, e la prima dopo un ritardo, ha un limite largo (LEX_SERVIZI_LIMITE_FREDDO, predefinito 20 secondi);
  a servizio caldo vale il limite corto del servizio;
- dopo un ritardo si ritenta alla domanda successiva: nessuna pausa;
- la pausa (LEX_SERVIZI_PAUSA, predefinito 60 secondi) scatta solo dopo RITARDI_DI_FILA ritardi consecutivi oppure se il
  server è spento (connessione rifiutata): lì non c'è nulla da aspettare.
"""
from __future__ import annotations

import os
import socket
import time
import urllib.error

RITARDI_DI_FILA = 3


def _numero(variabile: str, predefinito: float) -> float:
    try:
        return float(os.environ.get(variabile, "") or predefinito)
    except ValueError:
        return predefinito


def e_un_ritardo(exc: BaseException) -> bool:
    """Il servizio c'è ma non ha risposto in tempo (diverso dal server spento o dalla risposta non valida)."""
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return True
    motivo = getattr(exc, "reason", None)
    return isinstance(exc, urllib.error.URLError) and (isinstance(motivo, (TimeoutError, socket.timeout))
                                                       or "timed out" in str(motivo).lower())


class Servizio:
    """Stato di un servizio: caldo o freddo, ritardi di fila, pausa."""

    def __init__(self, nome: str) -> None:
        self.nome = nome
        self.azzera()

    def azzera(self) -> None:
        self.caldo = False
        self.ritardi = 0
        self.in_pausa_fino = 0.0
        self.ultimo_errore = False

    def in_pausa(self) -> bool:
        return time.monotonic() < self.in_pausa_fino

    def limite(self, corto: float) -> float:
        """Secondi di attesa per la prossima chiamata: largo a freddo o dopo un ritardo, corto a servizio caldo."""
        return corto if self.caldo else max(corto, _numero("LEX_SERVIZI_LIMITE_FREDDO", 20.0))

    def riuscita(self) -> None:
        self.caldo, self.ritardi, self.ultimo_errore = True, 0, False

    def fallita(self, exc: BaseException) -> None:
        self.ultimo_errore = True
        self.caldo = False
        if e_un_ritardo(exc):
            self.ritardi += 1
            if self.ritardi < RITARDI_DI_FILA:
                return                                   # si ritenta alla domanda successiva, con il limite largo
        self.ritardi = 0
        self.in_pausa_fino = time.monotonic() + _numero("LEX_SERVIZI_PAUSA", 60.0)


EMBEDDING = Servizio("embedding")            # vicini più prossimi e schede di istituto usano lo stesso servizio
CLASSIFICATORE = Servizio("classificatore")
