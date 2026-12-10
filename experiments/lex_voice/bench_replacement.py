"""Controlled scheduling comparison, not a model or voice-quality benchmark."""
from concurrent.futures import ThreadPoolExecutor
from statistics import median
from threading import Event, Lock
from time import monotonic, sleep

from turn_pipeline import StaleTurn, TurnPipeline


def run(global_lock: bool) -> float:
    p, lock = TurnPipeline(), Lock()
    entered, stale = Event(), Event()

    def tts_old(_):
        entered.set()
        sleep(.3)
        return b"old"

    def run_turn(old):
        def call():
            return p.process(
                current=lambda: not old or not stale.is_set(),
                transcribe=(lambda:"old") if old else (lambda:sleep(.16) or "new"),
                resolve=lambda t:(t,"fixture"),
                synthesize=tts_old if old else (lambda _:sleep(.08) or b"new"),
            )
        try:
            if global_lock:
                with lock:
                    return call()
            return call()
        except StaleTurn:
            if not old:
                raise
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        old = pool.submit(run_turn, True)
        assert entered.wait(1)
        stale.set()
        t = monotonic()
        new = pool.submit(run_turn, False).result(timeout=2)
        elapsed = (monotonic() - t) * 1000
        assert new.audio == b"new"
        assert old.result(timeout=1) is None
        return elapsed


if __name__ == "__main__":
    for global_lock in (True,False):
        samples = [run(global_lock) for _ in range(5)]
        print(("turn-wide lock" if global_lock else "per-engine lock"),
              "samples", [round(n,1) for n in samples], "median",round(median(samples),1),"ms")
