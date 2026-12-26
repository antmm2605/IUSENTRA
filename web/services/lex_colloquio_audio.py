"""Trascrizione e lettura in memoria tramite il processo audio isolato di IUSENTRA."""
from __future__ import annotations

import hmac
import logging
import os
import struct
import time
from threading import BoundedSemaphore

from flask import Response, current_app, jsonify, request, session

from lex.voice_demo_host import WORKER_SOCKET, private_socket_ready

_log = logging.getLogger(__name__)

# Due code separate (19/12/2026): prima la sintesi e il riconoscimento dividevano due posti e la terza richiesta
# riceveva subito 429; la chiamata passava allora alla voce di riserva del dispositivo, diversa da quella del server.
# La sintesi (Piper) ha posti suoi e aspetta il proprio turno: non aspetta mai un riconoscimento.
_SLOTS_RICONOSCIMENTO = BoundedSemaphore(2)
_SLOTS_SINTESI = BoundedSemaphore(6)
_ATTESA_SINTESI_SECONDI = 10.0


def _client():
    from experiments.lex_voice.audio_ipc import AudioClient

    # Sul PC dello studio il container gira come root: l'uso del socket di root va chiesto apposta
    # (IUSENTRA_LEX_VOICE_LOCAL_ROOT=1); in produzione la variabile non c'è e root resta rifiutato.
    locale_root = os.environ.get("IUSENTRA_LEX_VOICE_LOCAL_ROOT") == "1"
    if not private_socket_ready(WORKER_SOCKET, os.geteuid(), allow_root=locale_root):
        raise OSError("audio unavailable")
    return AudioClient(WORKER_SOCKET)


def _pcm16(data: bytes) -> bool:
    if len(data) < 44 + 3200 or len(data) % 2:
        return False
    return struct.unpack_from("<4sI4s4sIHHIIHH4sI", data) == (
        b"RIFF", len(data) - 8, b"WAVE", b"fmt ", 16, 1, 1, 16000, 32000, 2, 16, b"data", len(data) - 44,
    )


_VOCE_MASSIMA = 900  # caratteri: oltre, il processo audio supererebbe la durata ammessa per una porzione


def testo_per_la_voce(testo: str) -> str:
    """Testo dato alla sintesi: linguaggio giuridico letto come un avvocato (``lex.voce_giuridica.pronuncia``).

    «art. 2051 c.c.» → «articolo duemilacinquantuno del codice civile». Se la preparazione non riesce o il testo
    diventa troppo lungo per una porzione audio, si legge il testo com'è: la voce non deve mai mancare.
    """
    try:
        from lex.voce_giuridica import pronuncia

        detto = pronuncia(testo)
    except Exception:  # la lettura resta disponibile anche se una regola di pronuncia fallisce
        current_app.logger.warning("Preparazione della pronuncia non riuscita", exc_info=True)
        return testo
    return detto if detto and len(detto) <= _VOCE_MASSIMA else testo


def domanda_riconosciuta(trascrizione: str) -> str:
    """Trascrizione riportata alla grafia giuridica che Lex riconosce (``lex.voce_giuridica.domanda_da_parlato``)."""
    try:
        from lex.voce_giuridica import domanda_da_parlato

        return domanda_da_parlato(trascrizione) or trascrizione
    except Exception:  # la domanda detta arriva comunque a Lex
        current_app.logger.warning("Normalizzazione del parlato giuridico non riuscita", exc_info=True)
        return trascrizione


def audio_response():
    """The calling route must verify the live account or portal grant first."""
    def error(code):
        return Response(status=code, headers={"Cache-Control": "private, no-store"})

    csrf = session.get("_csrf_token")
    supplied = request.headers.get("X-CSRF-Token", "")
    if not csrf or not supplied.isascii() or not hmac.compare_digest(csrf, supplied):
        return error(403)
    if request.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
        return error(403)
    # The fictional pilot has its own authorization and never uses this endpoint.
    # A wider rollout needs explicit app configuration, not just a live worker.
    if current_app.config.get("LEX_GENERAL_SERVER_AUDIO_ENABLED") is not True:
        return error(503)
    limits = {"audio/wav": 480044, "text/plain": 1200}
    if request.mimetype not in limits:
        return error(415)
    if not request.content_length or request.content_length > limits[request.mimetype]:
        return error(413)
    raw = request.get_data(cache=False)
    if request.mimetype == "audio/wav":
        if not _pcm16(raw):
            return error(400)
    else:
        try:
            text = raw.decode("utf-8").strip()
        except UnicodeDecodeError:
            return error(400)
        if not text or len(text) > 400:
            return error(400)
    sintesi = request.mimetype != "audio/wav"
    slots = _SLOTS_SINTESI if sintesi else _SLOTS_RICONOSCIMENTO
    if not (slots.acquire(timeout=_ATTESA_SINTESI_SECONDI) if sintesi else slots.acquire(blocking=False)):
        return error(429)
    inizio = time.monotonic()
    try:
        worker = _client()
        if request.mimetype == "audio/wav":
            response = jsonify(text=domanda_riconosciuta(worker.transcribe(raw).strip())[:300])
        else:
            response = Response(worker.synthesize(testo_per_la_voce(text)), mimetype="audio/wav")
        response.headers["Cache-Control"] = "private, no-store"
        return response
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        # Solo operazione, tipo d'errore, causa e durata: il testo detto o sentito contiene dati dei clienti.
        # Prima il 503 non lasciava traccia (prova a voce del 25/12/2026: voce del PC finita nello swap).
        causa = f" <- {type(exc.__cause__).__name__}" if exc.__cause__ is not None else ""
        _log.warning("Voce del server non disponibile (%s): %s%s dopo %.1f s",
                     "sintesi" if sintesi else "riconoscimento", type(exc).__name__, causa, time.monotonic() - inizio)
        return error(503)
    finally:
        slots.release()
