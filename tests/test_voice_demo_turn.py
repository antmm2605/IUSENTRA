from io import BytesIO
import wave
import unittest

from lex.voice_demo_release import DEMO_CASE
from lex.voice_demo_turn import DemoTurnUnavailable, run_demo_turn


def _fixture_wav():
    f = BytesIO()
    with wave.open(f, "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        w.writeframes(b"\x00\x00" * 100)
    return f.getvalue()


class Worker:
    def __init__(self):
        self.stt, self.tts = [], []
    def transcribe(self, wav):
        self.stt.append(wav)
        return "La PEC è stata consegnata?"
    def synthesize(self, text):
        self.tts.append(text)
        return b"fixture audio"


class VoiceDemoTurnTests(unittest.TestCase):
    def run_turn(self, worker, *, checks=(True,)*4, fixture=DEMO_CASE, wav=None):
        sequence = iter(checks)
        return run_demo_turn(_fixture_wav() if wav is None else wav, fixture=fixture,
                             worker=worker, classify=lambda _: "consegna_pec",
                             still_current=lambda: next(sequence, False))

    def test_only_synthetic_answer_is_sent_for_synthesis(self):
        w = Worker()
        answer, sound = self.run_turn(w)
        self.assertIn("non una ricevuta di consegna", answer)
        self.assertEqual(sound, b"fixture audio")
        self.assertEqual(w.tts, [answer])

    def test_denial_and_wrong_fixture_do_not_touch_audio_engine(self):
        for kwargs in ({"checks": (False,)}, {"fixture": "real-case"}, {"wav": b"not audio"}):
            w = Worker()
            with self.assertRaises(DemoTurnUnavailable):
                self.run_turn(w, **kwargs)
            self.assertEqual((w.stt, w.tts), ([], []))

    def test_superseded_after_recognition_or_synthesis_is_discarded(self):
        for checks, tts_calls in (((True, False), 0), ((True, True, True, False), 1)):
            w = Worker()
            with self.assertRaises(DemoTurnUnavailable):
                self.run_turn(w, checks=checks)
            self.assertEqual(len(w.stt), 1)
            self.assertEqual(len(w.tts), tts_calls)
