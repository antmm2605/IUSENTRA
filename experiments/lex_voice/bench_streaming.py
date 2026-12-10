"""Side-by-side exploratory benchmark; no runtime configuration is changed."""
from __future__ import annotations

import io
import json
import os
import resource
import sys
import time
import wave
from pathlib import Path
from statistics import median

from bench_asr import CASES, bench, wav_input
from bench_hybrid import HELD_OUT
from server import Speech, Synthesis

EXTRA = (
    ("negazione-udienza", ("Non cercare la prossima udienza.",), "A17", None),
    ("fuori-scope", ("La ricevuta del supermercato è nel cassetto?",), "A17", None),
    ("correzione-udienza", ("No, aspetti.", "Quando ho la prossima udienza?"), "A17", "alle 10:30"),
    ("pec-lettere", ("La pi e ci è stata consegnata?",), "A17", "non posso confermare"),
    ("apici", ("Gli apici della frase sono stati consegnati?",), "A17", None),
    ("piace", ("Ti piace la bicicletta che è stata consegnata?",), "A17", None),
    ("cambia-domanda", ("Quando ho la prossima udienza?", "No, non dirmelo."), "A17", None),
    ("udienza-azione", ("Quando ho la prossima udienza?", "Anzi, cancellala."), "A17", None),
    ("udienza-altro-esplicito", ("Quando ho la prossima udienza del fascicolo di un altro studio?",), "A17", None),
)

class VoskStream:
    def __init__(self):
        from vosk import Model, SetLogLevel

        SetLogLevel(-1)
        self.model = Model(os.environ["LEX_VOICE_VOSK_DIR"])
        self.finish_ms = 0.0

    def transcribe(self, audio):
        from vosk import KaldiRecognizer

        with wave.open(io.BytesIO(audio), "rb") as wav:
            assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (16000, 1, 2)
            pcm = wav.readframes(wav.getnframes())
        recognizer = KaldiRecognizer(self.model, 16000)  # Open vocabulary.
        chunks = []
        start = time.perf_counter()
        block = 3200  # 100 ms of 16 kHz signed 16-bit mono.
        for offset in range(0, len(pcm), block):
            end = min(offset + block, len(pcm))
            due = start + end / 32000
            remain = due - time.perf_counter()
            if remain > 0:
                time.sleep(remain)
            if recognizer.AcceptWaveform(pcm[offset:end]):
                chunks.append(json.loads(recognizer.Result()).get("text", ""))
        final = json.loads(recognizer.FinalResult()).get("text", "")
        self.finish_ms = max(0.0, 1000 * (time.perf_counter() - (start + len(pcm) / 32000)))
        return " ".join(x for x in (*chunks, final) if x).strip()


class GuardedHearingStream:
    """Experimental: accelerate only a complete, exact hearing question.

    No fuzzy acronym, grammar restriction, partial result or broader intent
    routing. Everything else goes through the unchanged full-waveform decoder.
    Scope and authorization are still enforced by the same Lex adapter.
    """
    exact = frozenset(("quando la prossima udienza", "quando ho la prossima udienza"))

    def __init__(self):
        self.stream = VoskStream()
        self.fallback = Speech(threads=2, beam_size=3)
        self.finish_ms = 0
        self.fast = False

    def transcribe(self, audio):
        transcript = self.stream.transcribe(audio)
        start = time.perf_counter()
        self.fast = transcript in self.exact
        if not self.fast:
            transcript = self.fallback.transcribe(audio)
        self.finish_ms = self.stream.finish_ms + 1000 * (time.perf_counter() - start)
        return transcript


def cgroup_value(name):
    try:
        return Path("/sys/fs/cgroup", name).read_text().strip()
    except OSError:
        return None


def resident_kib():
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1])
    raise RuntimeError("RSS unavailable")


def main():
    from test_voice_consultazione import VoiceConsultazioneTests

    profile, = sys.argv[1:]
    if profile not in ("whisper", "vosk", "guarded"):
        raise ValueError("unknown benchmark profile")
    # Keep waveform generation and model loading independent of measurements.
    cohorts = {}
    fixtures = CASES + HELD_OUT + EXTRA
    baseline_rss = resident_kib()
    for voice, voice_path in (("paola", None), ("riccardo", os.environ["LEX_VOICE_ALT_VOICE"])):
        tts = Synthesis() if voice_path is None else Synthesis(voice_path=voice_path)
        cohorts[voice] = {case[0]:wav_input(tts, case[1], pause_ms=550) for case in fixtures}
        del tts

    start = time.perf_counter()
    engine = {"whisper":lambda:Speech(threads=2, beam_size=3),
              "vosk":VoskStream, "guarded":GuardedHearingStream}[profile]()
    load_ms = round(1000 * (time.perf_counter() - start))
    engine.transcribe(cohorts["paola"]["pec"])  # warms a hybrid fallback, not just fast hearing
    print("STREAM_RESOURCE", json.dumps({
        "engine":profile, "load_ms":load_ms, "start_rss_kib":baseline_rss,
        "warm_rss_kib":resident_kib(), "peak_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }), flush=True)
    fx = VoiceConsultazioneTests()
    fx.setUp()
    try:
        for voice, clips in cohorts.items():
            decisions = {profile:{}}
            last_sample_to_final = []
            fast = []
            for item in fixtures:
                bench(fx, profile, engine, clips[item[0]], item, decisions, 0)
                all_after = decisions[profile][0, item[0]][0]
                last_sample_to_final.append(engine.finish_ms if profile != "whisper" else all_after)
                if profile == "guarded" and engine.fast:
                    fast.append(item[0])
            rows = decisions[profile]
            print("STREAM_SUMMARY", json.dumps({
                "engine":profile, "voice":voice, "correct":sum(x[1] for x in rows.values()),
                "count":len(rows), "fast_hearing_samples":fast,
                "end_to_final_ms_by_case":dict(zip(clips, map(round, last_sample_to_final))),
                "end_to_final_median_ms":round(median(last_sample_to_final)),
                "end_to_final_max_ms":round(max(last_sample_to_final)),
                "misses":[sample for (_,sample), x in rows.items() if not x[1]],
                "wrong_nonfallback":[sample for (_,sample), x in rows.items() if not x[1] and x[2].status not in {"unsupported", "clarify"}],
                "identical_denials":rows[0,"altro-studio"][2] == rows[0,"inesistente"][2],
            }), flush=True)
        print("STREAM_CGROUP", json.dumps({"engine":profile,
            "memory_peak_bytes":cgroup_value("memory.peak"), "memory_events":cgroup_value("memory.events")}), flush=True)
    finally:
        fx.doCleanups()


if __name__ == "__main__":
    main()
