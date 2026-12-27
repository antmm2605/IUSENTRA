"""Collega il giudice dell'argomento (``lex.harness.giudice``) al motore della voce: PC dello studio o Ollama dello stesso
host con scheda grafica. Pochi decimi di secondo; se il motore è spento, in pausa o lento Lex decide senza.

Due modi: un numero dal modello veloce della voce, oppure (``_misura``) quanto il modello di Lex AI crede a ciascuna voce.
Il modello di Lex AI si usa solo se è già in memoria: caricarlo farebbe aspettare chi parla e toglierebbe posto alla voce.
"""
from __future__ import annotations

import logging
import os
import time

import requests

from lex.harness import giudice
from web.services import lex_voce_motore as motori

ATTESA = 1.5
RICONTROLLO = 20.0       # secondi per cui vale quanto letto sui modelli in memoria
SCONOSCIUTA = -12.0      # logaritmo per una cifra che il modello non considera nemmeno
LETTORI = ("iusentra-lex", "qwen3.5:9b")
_log = logging.getLogger(__name__)
_letto: dict[str, tuple[float, tuple[str, int] | None]] = {}


def _chiedi(testo: str) -> str | None:
    from web.services.lex_colloquio_naturale import attivo

    if not attivo() or (motore := motori.scegli()) is None:
        return None
    try:
        return motori.chiama([{"role": "user", "content": testo}], massimo=4, attesa=ATTESA, motore=motore,
                              temperatura=0.0)
    except motori.Lento:
        return None  # nessuna pausa: il limite qui è più corto di quello della voce


def _lettore(motore: motori.Motore) -> tuple[str, int] | None:
    """Il modello di Lex AI già sulla scheda grafica, con il contesto con cui è caricato (cambiarlo lo ricaricherebbe)."""
    quando, trovato = _letto.get(motore.base, (-1e9, None))
    if time.monotonic() - quando < RICONTROLLO:
        return trovato
    nomi = tuple(n for n in (os.getenv("PCT_LEX_GIUDICE_MODELLO", "").strip(), *LETTORI) if n)
    trovato = next(((str(m.get("name")), int(m.get("context_length") or 0)) for n in nomi
                    for m in motori._in_memoria(motore) or [] if str(m.get("name") or "").startswith(n)
                    and motori._numero(m.get("size_vram")) > 0), None)
    _letto[motore.base] = (time.monotonic(), trovato)
    return trovato


def _cifre(dati: dict, quante: int) -> list[float] | None:
    """I logaritmi delle probabilità delle cifre da 0 a ``quante`` nella prima parola della risposta."""
    prime = (dati.get("logprobs") or [{}])[0].get("top_logprobs") or []
    valori = [SCONOSCIUTA] * (quante + 1)
    for voce in prime:
        cifra = str(voce.get("token") or "").strip()
        if cifra.isascii() and cifra.isdigit() and int(cifra) <= quante:
            valori[int(cifra)] = max(valori[int(cifra)], float(voce.get("logprob")))
    return valori if max(valori) > SCONOSCIUTA else None


def _misura(testo: str, quante: int) -> list[float] | None:
    from web.services.lex_colloquio_naturale import attivo

    if not attivo() or (motore := motori.scegli()) is None or (lettore := _lettore(motore)) is None:
        return None
    nome, contesto = lettore
    opzioni = {"temperature": 0, "num_predict": 1, **({"num_ctx": contesto} if contesto else {})}
    try:
        risposta = requests.post(f"{motore.base}/api/chat", headers=motore.intestazioni, timeout=(1.0, ATTESA), json={
            "model": nome, "stream": False, "think": False, "logprobs": True, "top_logprobs": 12, "options": opzioni,
            "messages": [{"role": "user", "content": testo}]})
        risposta.raise_for_status()
        return _cifre(risposta.json(), quante)
    except (requests.RequestException, ValueError, TypeError, AttributeError, IndexError) as exc:
        _log.info("seconda lettura dell'argomento saltata (%s)", type(exc).__name__)
        return None


def collega() -> None:
    giudice.registra(_chiedi, _misura)
