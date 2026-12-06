import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from complete_agent_workflow import reviewed_draft_matches


class ReviewBoundaryTests(unittest.TestCase):
    def test_reviewed_manual_inspection_draft_does_not_require_a_fake_incident(self):
        saved = {
            "draftId": "manual",
            "revision": 1,
            "contentHash": "hash",
            "payload": {"sourceType": "MANUAL", "incidentId": None},
            "status": "PENDING_CONFIRMATION",
            "execution": None,
        }
        self.assertTrue(reviewed_draft_matches(saved, saved))

    def test_changed_revision_payload_execution_or_status_cannot_reuse_review(self):
        saved = {
            "draftId": "id",
            "revision": 1,
            "contentHash": "hash",
            "payload": {"sourceType": "INCIDENT", "incidentId": "incident"},
            "status": "PENDING_CONFIRMATION",
            "execution": None,
        }
        self.assertTrue(reviewed_draft_matches(saved, saved))
        for key, value in (
            ("revision", 2),
            ("contentHash", "new"),
            ("status", "EXECUTED"),
            ("execution", {"status": "QUEUED"}),
            ("payload", {"sourceType": "MANUAL", "title": "changed"}),
        ):
            current = copy.deepcopy(saved)
            current[key] = value
            self.assertFalse(reviewed_draft_matches(saved, current))


if __name__ == "__main__":
    unittest.main()
