import threading
import time
import unittest
from turn_pipeline import StaleTurn, TurnPipeline


class TurnPipelineTests(unittest.TestCase):
    def test_replacement_during_old_tts(self):
        pipe = TurnPipeline()
        old_live = threading.Event()
        old_live.set()
        entered_old_tts, release_old_tts, new_stt = [threading.Event() for _ in range(3)]
        obsolete, answers = [], []

        def hold(text):
            entered_old_tts.set()
            assert release_old_tts.wait(2)
            return b"obsolete"

        def old():
            try:
                pipe.process(current=old_live.is_set, transcribe=lambda: "old",
                    resolve=lambda t:(t, "a"), synthesize=hold)
            except StaleTurn:
                obsolete.append(True)

        def replacement():
            answers.append(pipe.process(current=lambda: True, transcribe=lambda: (new_stt.set() or "new"),
                resolve=lambda t:(t, "a"), synthesize=lambda _:b"new"))

        first = threading.Thread(target=old, daemon=True)
        first.start()
        self.assertTrue(entered_old_tts.wait(1))
        old_live.clear()
        second = threading.Thread(target=replacement, daemon=True)
        second.start()
        try:
            # Fails with a lock held across the entire HTTP turn.
            self.assertTrue(new_stt.wait(.5))
        finally:
            release_old_tts.set()
        first.join(2)
        second.join(2)
        self.assertEqual(obsolete,[True])
        self.assertEqual(answers[0].audio,b"new")
        self.assertEqual(set(answers[0].timings_ms),{"stt_queue","stt","lex","tts_queue","tts"})

    def test_replacement_during_old_stt_never_synthesizes_old(self):
        pipe = TurnPipeline()
        entered, release, old_live = [threading.Event() for _ in range(3)]
        old_live.set()
        heard = []

        def blocked():
            entered.set()
            assert release.wait(2)
            return "obsolete"

        def old():
            try:
                pipe.process(current=old_live.is_set, transcribe=blocked, resolve=lambda t:(t,None),
                    synthesize=lambda t:heard.append(t))
            except StaleTurn:
                pass

        first = threading.Thread(target=old, daemon=True)
        first.start()
        self.assertTrue(entered.wait(1))
        old_live.clear()
        release.set()
        trial = pipe.process(current=lambda: True, transcribe=lambda: "replacement",
            resolve=lambda t:(t,None), synthesize=lambda t: (heard.append(t) or b"replacement"))
        first.join(2)
        self.assertEqual(heard,["replacement"])
        self.assertEqual(trial.audio,b"replacement")

    def test_abandoned_waiter_leaves_without_holding_engine(self):
        pipe = TurnPipeline()
        active = threading.Event()
        active.set()
        done = threading.Event()
        signed = []
        pipe.stt.acquire()

        def run():
            try:
                pipe.process(current=active.is_set, transcribe=lambda: signed.append("ran"),
                    resolve=lambda _:("",None), synthesize=lambda _:b"")
            except StaleTurn:
                done.set()

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        active.clear()
        try:
            self.assertTrue(done.wait(.3))
            self.assertFalse(signed)
        finally:
            pipe.stt.release()
        thread.join(1)


if __name__ == "__main__":
    unittest.main()
