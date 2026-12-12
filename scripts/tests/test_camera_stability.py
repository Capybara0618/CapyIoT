import io
import json
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from camera_stability import Coverage, Cycles, remaining


def state(sampled, status="RUNNING"):
    return {
        "connectivityStatus": "OFFLINE",
        "dataFreshness": "FRESH",
        "cameraObservation": {
            "checkedAt": datetime.fromtimestamp(sampled, UTC).isoformat(),
            "monitoringStatus": status,
            "streamStatus": "NOT_CHECKED",
            "deviceAccess": "UNREACHABLE",
        },
    }


class ObservationIntervals(unittest.TestCase):
    def test_fresh_offline_observation_counts_only_until_expiry(self):
        c = Coverage(100, 10)
        for second in range(0, 100, 10):
            c.observe(second, 1000 + second, state(1000))
        c.advance(100)
        r = c.summary()
        self.assertEqual(r["confirmedCoverageSeconds"], 60)
        self.assertEqual(r["longestUncoveredSeconds"], 40)
        self.assertEqual(r["distinctVisibleSamples"], 1)
        self.assertNotIn("availability", r)

    def test_api_failure_cuts_off_interval_and_gap_is_not_hidden(self):
        c = Coverage(300, 5)
        c.observe(0, 1000, state(1000))
        c.observe(5, 1005, None)
        c.observe(15, 1015, state(1015))
        c.observe(60, 1060, state(1060))
        c.advance(65)
        r = c.summary()
        self.assertEqual(r["confirmedCoverageSeconds"], 20)
        self.assertEqual(r["observerGapSeconds"], 35)
        self.assertEqual(r["longestUncoveredSeconds"], 35)
        self.assertEqual(r["observedSeconds"], 65)
        self.assertEqual(r["confirmedCoverageOfPlan"], round(20 / 300, 8))

    def test_time_skew_stopped_or_missing_monitor_not_healthy(self):
        for obj in (
            {},
            state(1006),
            state(1000, "INTERRUPTED"),
            dict(state(1000), dataFreshness="STALE"),
        ):
            self.assertEqual(remaining(obj, 1000), 0)
        c = Coverage(120, 10)
        c.observe(0, 1000, state(1000))
        c.observe(10, 1800, state(1000))
        c.observe(20, 1810, state(999))
        c.advance(30)
        self.assertEqual(c.summary()["confirmedCoverageSeconds"], 0)
        with self.assertRaises(ValueError):
            c.advance(29)

    def test_monotonic_intervals_aggregated_over_a_synthetic_day(self):
        c = Coverage(86400, 5)
        for tick in range(0, 86400, 5):
            c.observe(
                tick, 1000 + tick, state(1000 + tick - tick % 10), [{"anomalyId": "a"}]
            )
        c.advance(86400)
        summary = c.summary()
        self.assertEqual(summary["confirmedCoverageOfPlan"], 1)
        self.assertEqual(summary["distinctVisibleSamples"], 8640)
        self.assertEqual(summary["activeAnomaliesObserved"], 1)

    def test_cycle_data_reports_ack_and_retry_separately(self):
        c = Cycles()
        row = {k: 0 for k in c.totals}
        row.update(
            schema="camera-cycle-v1",
            camera=1,
            sample=1,
            retries=1,
            publishAcks=2,
            rawStream="AVAILABLE",
            deviceId="private",
        )
        inputs = [row, row, {**row, "sample": 3, "rawStream": "NOT_CHECKED"}]
        raw = io.BytesIO(("\n".join(json.dumps(i) for i in inputs)).encode())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "data.jsonl"
            c.consume(raw, path)
            self.assertNotIn("private", path.read_text())
        totals = c.summary()["totals"]
        self.assertEqual((totals["invalidTelemetry"], totals["telemetryGaps"]), (1, 1))
        self.assertEqual((totals["rtspAttempts"], totals["rtspSkipped"]), (1, 1))
        self.assertEqual((totals["publishAcks"], totals["retries"]), (4, 2))
