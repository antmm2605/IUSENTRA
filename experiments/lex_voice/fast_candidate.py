"""Experimental, not the default: only fast-path a high-confidence closed read."""
import math
import re

_READ = re.compile(
    r"quando (?:(?:ho|è|sarà|c[’']è) )?la prossima udienza"
    r"|qual è la prossima udienza"
    r"|la (?:pec|posta elettronica certificata) (?:è stata |risulta )consegnata"
)


def use_fast(result):
    transcript, minimum_logprob, maximum_no_speech = result
    if not (math.isfinite(minimum_logprob) and minimum_logprob >= -.7
            and 0 <= maximum_no_speech <= .4):
        return False
    # Do not use homophone repairs, preambles, references or partial phrases
    # on the fast path. The unchanged scoped consultation still follows.
    canonical = " ".join(re.sub(r"[.!?,;:…]", " ", transcript.casefold()).split())
    return bool(_READ.fullmatch(canonical))


class FastCandidate:
    def __init__(self, fast, baseline):
        self.fast = fast
        self.baseline = baseline
        self.last_path = None

    def transcribe(self, audio):
        result = self.fast.recognize(audio)
        if use_fast(result):
            self.last_path = "fast"
            return result[0]
        self.last_path = "fallback"
        return self.baseline.transcribe(audio)
