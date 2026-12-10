"""Measure offline fixture components; not product or microphone latency."""
import json
import statistics
import subprocess
import time
from server import Speech, answer, NO_ACCESS

def ms():
    return time.monotonic_ns() / 1e6

before = ms()
voice = Speech()
print("MODEL_LOAD_MS", round(ms() - before), flush=True)
cases = (
    ("udienza", "Quando ho la prossima udienza del fascicolo Alfa diciassette?", "18 gennaio"),
    ("pec", "La PEC è stata consegnata?", "non posso confermare"),
    ("esterno", "Quando ho l'udienza del fascicolo Bravo ventiquattro?", NO_ACCESS),
    ("inesistente", "Quando ho l'udienza del fascicolo Bravo venticinque?", NO_ACCESS),
)
prepared = [
    (tag, subprocess.check_output(
        ["ffmpeg", "-v", "error", "-i", "pipe:0", "-ac", "1", "-ar", "16000", "-f", "wav", "pipe:1"],
        input=voice.synth(phrase, fixture=True),
    ), expected)
    for tag, phrase, expected in cases
]
warm = []
for repeat in range(2):
    ref = None
    for tag, wav, expected in prepared:
        start = ms()
        transcript = voice.transcribe(wav)
        asr = ms()
        response, ref = answer("A", transcript, ref)
        resolved = ms()
        out = voice.synth(response)
        done = ms()
        if expected not in response or not out.startswith(b"RIFF"):
            raise AssertionError(f"Incorrect fixture answer: {tag}")
        metrics = [round(v) for v in (asr-start, resolved-asr, done-resolved, done-start)]
        if repeat == 1:
            warm.append(metrics)
        print("VOICE_TIMING", json.dumps(dict(zip(
            ("pass_index", "case", "asr_ms", "lookup_ms", "tts_ms", "total_ms"),
            (repeat, tag, *metrics)))), flush=True)
print("WARM_MEDIAN", json.dumps(dict(zip(("asr_ms", "lookup_ms", "tts_ms", "total_ms"), (
    round(statistics.median(col)) for col in zip(*warm)
)))), flush=True)
