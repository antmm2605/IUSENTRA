"""Bound each audio engine independently; never return stale audio."""

from dataclasses import dataclass
from threading import Lock
from time import monotonic
from typing import Callable


class StaleTurn(Exception):
    pass


class AudioBusy(Exception):
    pass


@dataclass(frozen=True)
class AudioTurn:
    answer: str
    case: str | None
    audio: bytes
    timings_ms: dict[str, int]


class TurnPipeline:
    def __init__(self) -> None:
        self.stt = Lock()
        self.tts = Lock()

    @staticmethod
    def _active(current):
        if not current():
            raise StaleTurn

    def _compute(self, lock, work, current, spans, label):
        began = monotonic()
        # Check cancellation while waiting, not just after a global timeout.
        while True:
            self._active(current)
            remaining = 10 - (monotonic() - began)
            if remaining <= 0:
                raise AudioBusy
            if lock.acquire(timeout=min(.05, remaining)):
                break
        try:
            spans[label + "_queue"] = round((monotonic() - began) * 1000)
            self._active(current)
            phase = monotonic()
            result = work()
            spans[label] = round((monotonic() - phase) * 1000)
            self._active(current)
            return result
        finally:
            lock.release()

    def process(self, *, current: Callable[[], bool], transcribe, resolve, synthesize) -> AudioTurn:
        timings: dict[str, int] = {}
        recognized = self._compute(self.stt, transcribe, current, timings, "stt")
        began = monotonic()
        self._active(current)
        reply, case = resolve(recognized)
        timings["lex"] = round((monotonic() - began) * 1000)
        self._active(current)
        wave = self._compute(self.tts, lambda:synthesize(reply), current, timings, "tts")
        return AudioTurn(reply, case, wave, timings)
