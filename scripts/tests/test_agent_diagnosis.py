import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from compare_agent_diagnosis import blind_cards, score, verify_inputs, versions


class PairedEvaluation(unittest.TestCase):
    def setUp(self):
        self.inputs = [
            {
                "name": "site-a",
                "content": "Question",
                "requiredFacts": ["ok"],
                "forbiddenClaims": [],
                "allowedActions": [],
                "expectedRefusal": False,
                "observations": [],
                "candidate": {"shouldNotAppear": "no"},
            }
        ]
        self.outputs = {
            v: {"site-a": {"status": "SUCCEEDED", "answer": {"facts": ["yes"]}}}
            for v in versions(0)
        }

    def test_comparison_requires_identical_cases(self):
        verify_inputs(self.inputs, self.inputs)
        self.assertEqual(versions(0), tuple(reversed(versions(1))))
        for right in ([], self.inputs * 2, [dict(self.inputs[0], content="Changed")]):
            with self.assertRaises(ValueError):
                verify_inputs(self.inputs, right)

    def test_blind_review_has_no_version_or_candidate(self):
        cards, mapping = blind_cards(self.inputs, self.outputs, 7)
        self.assertEqual(len(cards), 2)
        for card in cards:
            self.assertNotIn("candidate", card)
            self.assertNotIn("version", card)
        grades = {
            k: {
                "verdict": "PASS" if v[0] == "after" else "MISSING",
                "reason": "reviewed",
            }
            for k, v in mapping.items()
        }
        self.assertEqual(score(self.outputs, mapping, grades)["improved"], 1)
        self.outputs["after"]["site-a"]["status"] = "FAILED"
        with self.assertRaises(ValueError):
            score(self.outputs, mapping, grades)
        with self.assertRaises(ValueError):
            score(self.outputs, mapping, {})
