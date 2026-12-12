import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from measure_device_visibility import distribution, evaluate, millis


class IngressVisibilityTest(unittest.TestCase):
    def setUp(self):
        at = "2026-10-01T00:00:00Z"
        self.row = dict(
            eventId="one",
            deviceId="d",
            status="ACKED",
            plannedAt=at,
            sentAt=at,
            kind="normal",
            sequence=1,
            occurredAt=at,
            value="LOST",
        )
        self.receipt = dict(
            device="d",
            state="APPLIED",
            sequence=1,
            outbox="SENT",
            at=123,
            created=185,
            processed=188,
        )
        self.poll = {
            "atMs": millis(at) + 222,
            "durationMs": 12,
            "changes": [("d", 123)],
        }

    def score(self, **overrides):
        return evaluate(
            [self.row], {"one": {**self.receipt, **overrides}}, {"d"}, [self.poll], []
        )

    def test_observer_requires_matching_device_and_received_timestamp(self):
        self.assertEqual(self.score()["deviceVisibleMs"]["p95"], 222)
        self.assertEqual(self.score(at=122)["missingSamples"], 1)
        self.assertEqual(self.score(device="other")["invalid"], ["one"])
        self.assertEqual(self.score()["alarmVisibleMs"]["samples"], 0)

    def test_acked_publish_is_not_proof_of_delivery(self):
        self.assertEqual(self.score(processed=None)["invalid"], ["one"])
        self.assertEqual(self.score(outbox="NEW")["invalid"], ["one"])
        self.assertEqual(distribution([])["p95"], None)
        self.assertEqual(distribution(range(1, 21))["p95"], 19)

    def test_a_visible_state_does_not_hide_a_stalled_delivery(self):
        r = self.score(outbox="PENDING", processed=None)
        self.assertEqual(r["invalid"], ["one"])
        self.assertEqual(r["missingSamples"], 0)
        self.assertEqual(r["deviceVisibleMs"]["p95"], 222)
        self.assertEqual(r["outboxInsertToInboxMs"]["samples"], 0)
        self.assertIsNone(self.score(created=None)["ingressToOutboxInsertMs"]["p95"])

    def test_inbox_can_arrive_before_the_relay_records_success(self):
        r = self.score(sentAtMs=191)
        self.assertEqual(r["outboxInsertToSentMs"]["p95"], 6)
        self.assertEqual(r["outboxInsertToInboxMs"]["p95"], 3)

    def test_replay_and_stale_are_not_successful_latency_samples(self):
        duplicate = dict(self.row, kind="duplicate")
        older = dict(self.row, kind="stale", eventId="two")
        ignored = dict(
            self.receipt, state="IGNORED_STALE", created=None, processed=None
        )
        result = evaluate(
            [self.row, duplicate, older],
            {"one": self.receipt, "two": ignored},
            {"d"},
            [self.poll],
            [],
        )
        self.assertFalse(result["invalid"])
        self.assertEqual(result["normal"], 1)
        self.assertEqual(result["deviceVisibleMs"]["samples"], 1)
