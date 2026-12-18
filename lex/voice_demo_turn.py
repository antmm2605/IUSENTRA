"""Non-routed Lex demo turn runner. Does not import archives or account storage."""
from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from .voice_demo_release import DEMO_CASE, answer_demo_intent

MAX_WAV_BYTES = 800_044  # Mono PCM16 at 16 kHz, at most 25 seconds plus header.


class DemoTurnUnavailable(RuntimeError):
    """The selected demo, audio engine or turn is unavailable."""


class _AudioWorker(Protocol):
    def transcribe(self, audio: bytes) -> str: ...
    def synthesize(self, text: str) -> bytes: ...


def run_demo_turn(
    wav: bytes,
    *,
    fixture: str,
    worker: _AudioWorker,
    classify: Callable[[str], str],
    still_current: Callable[[], bool],
) -> tuple[str, bytes]:
    """Fail closed before any speech work and again after each blocking stage."""
    if (fixture != DEMO_CASE or not isinstance(wav, bytes)
            or not 44 < len(wav) <= MAX_WAV_BYTES
            or wav[:4] != b"RIFF" or wav[8:12] != b"WAVE" or not still_current()):
        raise DemoTurnUnavailable()
    try:
        phrase = worker.transcribe(wav)
        if not still_current():
            raise DemoTurnUnavailable()
        intent = classify(phrase) if isinstance(phrase, str) and 1 <= len(phrase) <= 480 else ""
        if not still_current():
            raise DemoTurnUnavailable()
        answer = answer_demo_intent(fixture=fixture, intent=intent if isinstance(intent, str) else "", worker=worker)
    except Exception:
        # Worker failures must not forward exception details, speech or transcript.
        raise DemoTurnUnavailable() from None
    if answer is None or not still_current():
        raise DemoTurnUnavailable()
    return answer
