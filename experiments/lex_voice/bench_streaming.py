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
)

class VoskStream:
    def __init__(self):
        from vosk import Model, SetLogLevel

        SetLogLevel(-1)
        self.model = Model(os.environ["LEX_VOICE_VOSK_DIR"])
        self.finish_ms = 0.0
        self.behind_ms = 0.0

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


def resident_kib():
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1])
    raise RuntimeError("RSS unavailable")


def main():
    from test_voice_consultazione import VoiceConsultazioneTests

    profile, = sys.argv[1:]
    if profile not in ("whisper", "vosk"):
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
    engine = Speech(threads=2, beam_size=3) if profile == "whisper" else VoskStream()
    load_ms = round(1000 * (time.perf_counter() - start))
    engine.transcribe(cohorts["paola"]["udienza"])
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
            for item in fixtures:
                bench(fx, profile, engine, clips[item[0]], item, decisions, 0)
                all_after = decisions[profile][0, item[0]][0]
                last_sample_to_final.append(engine.finish_ms if profile == "vosk" else all_after)
            rows = decisions[profile]
            print("STREAM_SUMMARY", json.dumps({
                "engine":profile, "voice":voice, "correct":sum(x[1] for x in rows.values()),
                "count":len(rows), "end_to_final_median_ms":round(median(last_sample_to_final)),
                "end_to_final_max_ms":round(max(last_sample_to_final)),
                "misses":[sample for (_,sample), x in rows.items() if not x[1]],
                "wrong_nonfallback":[sample for (_,sample), x in rows.items() if not x[1] and x[2].status not in {"unsupported", "clarify"}],
                "identical_denials":rows[0,"altro-studio"][2] == rows[0,"inesistente"][2],
            }), flush=True)
    finally:
        fx.doCleanups()


if __name__ == "__main__":
    main()
