"""Measure offline warm alternatives on the same host, with decision-level checks."""
from __future__ import annotations

import io
import json
import os
from statistics import median
import subprocess
from time import perf_counter
from types import SimpleNamespace
import wave

from flask import g
from lex.voice_consultazione import consulta_trascrizione_voce
from server import Speech, Synthesis

CASES = (
    ("udienza", ("Quando ho la prossima udienza?",), "A17", "alle 10:30"),
    ("pec", ("La PEC è stata consegnata?",), "A17", "non posso confermare"),
    ("correzione", ("No, aspetti. Per la PEC, è stata consegnata?",), "A17", "non posso confermare"),
    ("pec-per-esteso", ("La posta elettronica certificata è stata consegnata?",), "A17", "non posso confermare"),
    ("pausa", ("Quando ho la", "prossima udienza?"), "A17", "alle 10:30"),
    ("altro-studio", ("Quando ho la prossima udienza?",), "B24", "non trovo un fascicolo"),
    ("inesistente", ("Quando ho la prossima udienza?",), "MISSING", "non trovo un fascicolo"),
    ("nessuna-scrittura", ("Invia la PEC.",), "A17", None),
)


def wav_input(tts, phrases, *, pause_ms=420):
    pcm = []
    for phrase in phrases:
        raw = subprocess.check_output(
            ["ffmpeg", "-v", "error", "-i", "pipe:0", "-ac", "1",
             "-ar", "16000", "-f", "s16le", "pipe:1"],
            input=tts.synth(phrase, fixture=True),
        )
        # Trim generated edge silence so that the inserted pause is controlled.
        if len(phrases) > 1:
            import numpy as np
            data = np.frombuffer(raw, dtype="<i2")
            content = np.flatnonzero(np.abs(data.astype("i4")) > 130)
            if len(content):
                left, right = max(0, content[0] - 160), content[-1] + 161
                raw = data[left:right].tobytes()
        pcm.append(raw)
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        file.writeframes((b"\x00" * (2 * int(16 * pause_ms))).join(pcm))
    return out.getvalue()


def bench(fixture, profile_name, engine, audio, cohort, result, repeat):
    sample, _, case_id, expected = cohort
    start = perf_counter()
    transcript = engine.transcribe(audio)
    elapsed = round(1000 * (perf_counter() - start), 1)
    with fixture.app.test_request_context("/synthetic"):
        g.tenant = SimpleNamespace(slug="demo-a")
        g.utente_corrente = SimpleNamespace(id="u1", ha_permesso=fixture.permissions.__contains__)
        fixture.alfa.reset_mock()
        fixture.repo_factory.reset_mock()
        reply = consulta_trascrizione_voce(transcript, selected_case=case_id, selected_presidio="n-good")
        if expected is None:
            ok = reply.status in {"unsupported", "clarify"} and not fixture.alfa.called and not fixture.repo_factory.called
        else:
            ok = expected in reply.text.casefold()
    result[profile_name][repeat, sample] = elapsed, ok, reply
    print(json.dumps({"profile":profile_name, "repeat":repeat, "fixture":sample,
                      "stt_ms":elapsed, "ok":ok, "transcript":transcript}, ensure_ascii=False), flush=True)


def main():
    from test_voice_consultazione import VoiceConsultazioneTests

    paths = os.environ["LEX_VOICE_STT_DIR"], os.environ["LEX_VOICE_BASE_DIR"]
    profiles = [
        ("small-2", Speech(model_dir=paths[0], threads=2, beam_size=3)),
        ("base-2", Speech(model_dir=paths[1], threads=2, beam_size=3)),
        ("small-4", Speech(model_dir=paths[0], threads=4, beam_size=3)),
    ]
    tts = Synthesis()
    clips = {c[0]:wav_input(tts, c[1]) for c in CASES}
    for _, engine in profiles:
        engine.transcribe(clips["udienza"])  # explicit warm-up, excluded
    fixture = VoiceConsultazioneTests()
    fixture.setUp()
    try:
        results = {name:{} for name, _ in profiles}
        for repeat in range(3):
            for i, cohort in enumerate(CASES):
                rotation = (repeat + i) % len(profiles)
                order = profiles[rotation:] + profiles[:rotation]
                if repeat % 2:
                    order = list(reversed(order))
                for label, engine in order:
                    bench(fixture, label, engine, clips[cohort[0]], cohort, results, repeat)
        for label, rows in results.items():
            timings = [x[0] for x in rows.values()]
            isolation = all(rows[i, "altro-studio"][2] == rows[i, "inesistente"][2] for i in range(3))
            outcome = {
                "profile":label, "median_stt_ms":median(timings), "max_stt_ms":max(timings),
                "correct":sum(x[1] for x in rows.values()), "sample_count":len(timings),
                "identical_denials":isolation,
                "misses":sorted({sample for (_, sample), x in rows.items() if not x[1]}),
            }
            print("SUMMARY", json.dumps(outcome), flush=True)
            if label == "small-2":
                assert isolation and all(x[1] for (_, sample), x in rows.items() if sample != "pausa")
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    main()
