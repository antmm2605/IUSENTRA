import unittest
from unittest.mock import Mock

from fast_candidate import FastCandidate, use_fast


class FastCandidateTests(unittest.TestCase):
    def test_exact_queries_only(self):
        for phrase in ("Quando è la prossima udienza?", "La PEC è stata consegnata?"):
            self.assertTrue(use_fast((phrase, -.45, .05)), phrase)
        for phrase in ("Invia la PEC.", "La PEC non è stata consegnata.",
                       "La PEC è stata consegnata? Inviala.", "La piegi è stata consegnata",
                       "No, aspetti. La PEC è stata consegnata?", "La PEC?", "Del fascicolo B24"):
            self.assertFalse(use_fast((phrase, -.35, .01)), phrase)

    def test_silence_low_confidence_or_non_finite_scores_fall_back(self):
        for conf, silence in ((-.9,.2),(-.4,.51),(float("nan"),.2),(-.3,float("nan"))):
            self.assertFalse(use_fast(("La PEC è stata consegnata?",conf,silence)))

    def test_one_baseline_call_only_if_needed(self):
        candidate = Mock()
        baseline = Mock()
        stage = FastCandidate(candidate, baseline)
        candidate.recognize.return_value = ("Quando è la prossima udienza?", -.3, .02)
        self.assertIn("udienza", stage.transcribe(b"fixture"))
        self.assertEqual(stage.last_path, "fast")
        baseline.transcribe.assert_not_called()
        candidate.recognize.return_value = ("la piegi", -.4, .05)
        self.assertEqual(stage.transcribe(b"fixture"), baseline.transcribe.return_value)
        self.assertEqual(stage.last_path, "fallback")
        baseline.transcribe.assert_called_once_with(b"fixture")
