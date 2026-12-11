"""The private demo's narrow classifier, independent of real legal data."""
import re

# Only discard these conversational openers. In particular, never strip a bare
# "no" from the actual question or match an authorized phrase inside a command.
_VOICE_OPENERS = re.compile(
    r"^(?:no (?:aspetti?|un attimo)|aspetti?|senti|senta|scusa|scusi|e invece|invece|mi dici(?: se)?|mi dice(?: se)?|mi può dire(?: se)?) "
)
_VOICE_INCOMPLETE = re.compile(r"(?:e )?(?:la pec|per la pec|l[’']udienza|è stata consegnata)")
# The offline Italian engine sometimes spells this acronym as the homophone
# "piaccia". Accept it only in a complete delivery question on the selected
# notice, never as a topic/identifier or as part of a write command.
_PEC_VOCALE = r"(?:pec|p e c|piaccia|pecca|pieci|posta elettronica certificata)"
_VOICE_PEC = re.compile(
    rf"(?:la )?{_PEC_VOCALE} (?:è stata |risulta )?(?:consegnata|consennata)"
    rf"|(?:è stata |risulta )?(?:consegnata|consennata) la {_PEC_VOCALE}"
    rf"|(?:per|quanto a) la {_PEC_VOCALE} (?:è stata |risulta )?(?:consegnata|consennata)"
)

def classify_voice_intent(transcript: str) -> str:
    """Recognize only the pilot intents; this does not read any record."""
    if not isinstance(transcript, str) or not 1 <= len(transcript) <= 480:
        return "voice_incomplete"
    question = re.sub(r"[.!?,;:…]+", " ", transcript.casefold()).strip()
    question = " ".join(question.split())
    for _ in range(3):
        question = _VOICE_OPENERS.sub("", question, count=1)
    question = re.sub(r"\s+(?:(?:nel|del) fascicolo aperto|per favore)$", "", question)
    # Observed after a natural pause: only normalize the complete hearing
    # question; never replace the word "là" elsewhere in a transcript.
    if question == "quando là prossima udienza":
        question = "quando la prossima udienza"
    if re.fullmatch(r"(?:quando (?:ho|c[’']è|è|sarà) l[’']udienza|quando (?:ho|c[’']è|è|sarà) la prossima udienza|quando la prossima udienza|qual è la prossima udienza|prossima udienza)", question):
        intent = "prossima_udienza"
    elif _VOICE_PEC.fullmatch(question):
        intent = "consegna_pec"
    elif _VOICE_INCOMPLETE.fullmatch(question):
        intent = "voice_incomplete"
    else:
        intent = "voice_unsupported"
    return intent
