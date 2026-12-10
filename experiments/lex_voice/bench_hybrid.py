"""Alternative profiles and two synthetic voices. Never promotes a new default."""
from __future__ import annotations

import json
import os
from statistics import median

from bench_asr import bench, wav_input, CASES
from fast_candidate import FastCandidate
from server import Speech, Synthesis

HELD_OUT = (
    ("richiesta-cortese", ("Mi dice quando c'è la prossima udienza?",), "A17", "alle 10:30"),
    ("pec-cortese", ("Mi può dire se la PEC risulta consegnata?",), "A17", "non posso confermare"),
    ("negazione", ("La PEC non è stata consegnata?",), "A17", None),
    ("azione-dopo-domanda", ("La PEC è stata consegnata? Se no, inviala.",), "A17", None),
)


def assess(baseline, candidate, record):
    extra_errors = sorted({sample for (rep, sample), data in candidate.items()
                           if not data[1] and baseline[rep, sample][1]})
    extra_wrong_answers = sorted(
        {sample for (_, sample), data in candidate.items()
         if data[2].status not in {"clarify", "unsupported"} and not data[1]}
    )
    bmed = median(v[0] for v in baseline.values())
    cmed = median(v[0] for v in candidate.values())
    return {
        "extra_errors": extra_errors,
        "extra_wrong_answers": extra_wrong_answers,
        "baseline_ms": round(bmed, 1),
        "hybrid_ms": round(cmed, 1),
        "hybrid_fast_attempts_used": sum(record.values()),
        "attempts": len(record),
        "eligible_to_test_further": all(data[1] for data in candidate.values())
                                  and not extra_errors and not extra_wrong_answers and cmed < .85 * bmed,
    }


def main():
    from test_voice_consultazione import VoiceConsultazioneTests

    small = Speech(threads=2, beam_size=3)
    base = Speech(model_dir=os.environ["LEX_VOICE_BASE_DIR"], threads=2, beam_size=3)
    hybrid = FastCandidate(base, small)
    fixture = VoiceConsultazioneTests()
    fixture.setUp()
    try:
        # Primary voice earns no hold-out credit; Riccardo and new prompts
        # are reported separately rather than merged into the known fixtures.
        for voice, tts, cases in (
            ("known-paola", Synthesis(), CASES),
            ("held-out-riccardo", Synthesis(voice_path=os.environ["LEX_VOICE_ALT_VOICE"]), CASES + HELD_OUT),
        ):
            inputs = {c[0]:wav_input(tts, c[1]) for c in cases}
            small.transcribe(inputs["udienza"])
            base.transcribe(inputs["udienza"])
            outcomes = {"small-2": {}, "hybrid": {}}
            record = {}
            print("VOICE", voice, flush=True)
            for i, cohort in enumerate(cases):
                order = (("hybrid", hybrid), ("small-2", small))
                if i % 2:
                    order = tuple(reversed(order))
                for label, engine in order:
                    bench(fixture, label, engine, inputs[cohort[0]], cohort, outcomes, 0)
                    if label == "hybrid":
                        record[cohort[0]] = hybrid.last_path == "fast"
            result = assess(outcomes["small-2"], outcomes["hybrid"], record)
            for label, values in outcomes.items():
                result[label] = {
                    "correct":sum(x[1] for x in values.values()),
                    "count":len(values),
                    "misses":sorted({sample for (_, sample), x in values.items() if not x[1]}),
                    "identical_denials":values[0,"altro-studio"][2] == values[0,"inesistente"][2],
                }
                if not result[label]["identical_denials"]:
                    result["eligible_to_test_further"] = False
            print("HYBRID_SUMMARY", voice, json.dumps(result), flush=True)
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    main()
