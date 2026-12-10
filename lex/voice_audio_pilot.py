"""Private vertical pilot adapter. The browser never calls the audio worker."""
from dataclasses import dataclass
from time import monotonic
from typing import Callable

from .voice_consultazione import VoiceAnswer, _scope, consulta_trascrizione_voce


class PilotUnavailable(RuntimeError):
    pass


class Superseded(RuntimeError):
    pass


@dataclass(frozen=True)
class VoiceReply:
    answer: VoiceAnswer
    wave: bytes
    elapsed_ms: dict[str, int]


def audio_to_lex(*, wav: bytes, worker, selection: Callable[[], tuple[str, str]],
                 current: Callable[[], bool]) -> VoiceReply:
    """Run inside the synthetic allowlisted request; selection comes from app state.

    The caller must implement an authoritative selection revision and turn
    generation check, scoped to the logged-in user and browser tab. It must
    also check the revision after transport, before playback on the client.
    """
    user, _ = _scope()
    if user is None:
        raise PilotUnavailable
    if not isinstance(wav, bytes) or not 44 < len(wav) <= 1_800_000:
        raise PilotUnavailable
    if not current():
        raise Superseded
    selected = selection()

    def check():
        if not current() or selection() != selected:
            raise Superseded

    check()
    started = monotonic()
    transcript = worker.transcribe(wav)
    recognized = monotonic()
    check()
    answer = consulta_trascrizione_voce(transcript, selected_case=selected[0], selected_presidio=selected[1])
    resolved = monotonic()
    check()
    if answer.status == "disabled":
        raise PilotUnavailable
    wave = worker.synthesize(answer.text)
    check()
    finished = monotonic()
    return VoiceReply(answer, wave, {
        "stt": round((recognized - started) * 1000),
        "lex": round((resolved - recognized) * 1000),
        "tts_with_transport": round((finished - resolved) * 1000),
        "total": round((finished - started) * 1000),
    })
