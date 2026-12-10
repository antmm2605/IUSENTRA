"""Synthetic-only ABBA knob comparison on one model; not a deployment."""
from __future__ import annotations

import io
import json
import os
from statistics import median, quantiles
import wave

import numpy as np

from bench_asr import CASES, bench, wav_input
from bench_hybrid import HELD_OUT
from bench_streaming import EXTRA, cgroup_value
from server import Speech, Synthesis

PROFILES = {
    "baseline": {},
    "text-only": {"without_timestamps": True},
    "text-only-clip": {"without_timestamps": True, "vad_filter": False},
    "text-only-domain": {"without_timestamps": True, "initial_prompt":
        "La PEC, la ricevuta di consegna e la prossima udienza del fascicolo."},
}

class SingleEngine:
    def __init__(self, model, options):
        self.model, self.options = model, options

    def transcribe(self, audio):
        with wave.open(io.BytesIO(audio), "rb") as wav:
            assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (16000, 1, 2)
            pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(np.float32) / 32768
        options = {
            "language":"it", "beam_size":3, "condition_on_previous_text":False,
            "vad_filter":True, "temperature":0,
            "hotwords":"fascicolo, udienza, PEC, ricevuta di consegna",
        }
        options.update(self.options)
        segments, _ = self.model.transcribe(pcm, **options)
        return " ".join(s.text.strip() for s in segments if s.text.strip()).strip()

def silence():
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        wav.writeframes(bytes(32000))
    return out.getvalue()

def summarize(rows):
    timings = [x[0] for x in rows.values()]
    return {"median_ms":round(median(timings)), "p90_ms":round(quantiles(timings, n=10)[-1]),
            "correct":sum(x[1] for x in rows.values()), "count":len(rows),
            "misses":sorted({sample for (_,sample), x in rows.items() if not x[1]}),
            "wrong_read":sorted({sample for (_,sample), x in rows.items() if not x[1] and x[2].status not in {"unsupported","clarify"}})}

def main():
    from test_voice_consultazione import VoiceConsultazioneTests

    small = Speech(threads=2, beam_size=3)
    engines = {name:SingleEngine(small.stt, knobs) for name, knobs in PROFILES.items()}
    sets = CASES + HELD_OUT + EXTRA + (("solo-silenzio", (), "A17", None),)
    fixture = VoiceConsultazioneTests()
    fixture.setUp()
    try:
        for voice, voice_path in (("paola",None), ("riccardo",os.environ["LEX_VOICE_ALT_VOICE"])):
            tts = Synthesis() if voice_path is None else Synthesis(voice_path=voice_path)
            clips = {name:wav_input(tts, phrases, pause_ms=550) if phrases else silence()
                     for name, phrases, _, _ in sets}
            del tts
            for engine in engines.values():
                engine.transcribe(clips["pec"])
            control = small.transcribe(clips["pec"])
            assert engines["baseline"].transcribe(clips["pec"]) == control
            results = {name:{} for name in engines}
            order = tuple(engines)
            for repeat in range(2):
                for i, sample in enumerate(sets):
                    rotation = (i + repeat) % len(order)
                    sequence = order[rotation:] + order[:rotation]
                    if repeat:
                        sequence = sequence[::-1]
                    for name in sequence:
                        bench(fixture, name, engines[name], clips[sample[0]], sample, results, repeat)
            for name, rows in results.items():
                res = summarize(rows)
                res["new_errors"] = sorted({key[1] for key, x in rows.items()
                                           if not x[1] and results["baseline"][key][1]})
                res["identical_denials"] = all(rows[r,"altro-studio"][2] == rows[r,"inesistente"][2]
                                               for r in range(2))
                print("CPU_SUMMARY", voice, name, json.dumps(res), flush=True)
        print("CPU_CGROUP", json.dumps({"peak_bytes":cgroup_value("memory.peak"),
            "events":cgroup_value("memory.events")}), flush=True)
    finally:
        fixture.doCleanups()

if __name__ == "__main__":
    main()
