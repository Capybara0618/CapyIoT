import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from profile_device_pipeline import parse_row, query, summarize


class PipelineTimingTests(unittest.TestCase):
    def test_missing_downstream_record_stays_missing_not_zero(self):
        row = parse_row(
            [
                "event",
                "2026-12-06T00:00:00.000000",
                "2026-12-06T00:00:00.002000",
                "2026-12-06T00:00:00.030000",
                "NULL",
                "NULL",
                "PENDING",
                "0",
            ]
        )
        self.assertEqual(row["ingressToDeviceOutboxInsertMs"], 28)
        self.assertIsNone(row["ingressToFaultInboxInsertMs"])
        self.assertEqual(summarize([row])["missingOutboxOrFaultInbox"], 1)

    def test_cross_stage_time_does_not_add_overlapping_intervals(self):
        row = parse_row(
            [
                "event",
                "2026-12-06T00:00:00",
                "2026-12-06T00:00:00.002000",
                "2026-12-06T00:00:00.030000",
                "2026-12-06T00:00:00.300000",
                "2026-12-06T00:00:00.320000",
                "SENT",
                "0",
            ]
        )
        self.assertEqual(row["ingressToFaultInboxInsertMs"], 318)
        self.assertEqual(row["outboxInsertToFaultInboxInsertMs"], 290)

    def test_unsafe_device_or_timestamp_rejected_before_sql(self):
        target = SimpleNamespace(sql=Mock())
        for identity, cutoff in (
            ("x'; DROP TABLE device", "2026-12-06T00:00:00"),
            ("00000000-0000-0000-0000-000000000000", "2026-12-06T00:00:00';--"),
        ):
            with self.assertRaises(ValueError):
                query(target, identity, cutoff, 6)
        target.sql.assert_not_called()


if __name__ == "__main__":
    unittest.main()
