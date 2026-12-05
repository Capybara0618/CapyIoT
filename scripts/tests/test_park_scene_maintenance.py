"""Maintenance planning boundaries, with no application or database mutations."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import park_scene_maintenance as scene


class ParkMaintenanceTest(unittest.TestCase):
    def test_cutoff_requires_timezone_and_normalizes_utc(self):
        self.assertEqual(scene.cutoff_value("2026-12-05T16:00:00+08:00"), "2026-12-05 08:00:00.000")
        with self.assertRaises(ValueError):
            scene.cutoff_value("2026-12-05T16:00:00")

    def test_retained_interval_preserves_its_whole_previous_chain(self):
        with patch.object(scene, "db", side_effect=["incident-1\n", "a\nb\nc\n", "retained\tc\nc\tb\nb\ta\n"]):
            selected = scene.plan("fixture", "2026-12-05T08:00:00Z")
        self.assertEqual(selected["incidents"], ["incident-1"])
        self.assertEqual(selected["anomalies"], [])

    def test_fully_selected_history_chain_can_be_archived(self):
        with patch.object(scene, "db", side_effect=["incident-1\n", "a\nb\nc\n", "c\tb\nb\ta\n"]):
            selected = scene.plan("fixture", "2026-12-05T08:00:00Z")
        self.assertEqual(selected["anomalies"], ["a", "b", "c"])

    def test_cleanup_changes_only_reviewed_records_and_keeps_fk_checks(self):
        sql = scene.cleanup_sql({"incidents": ["i-1"], "anomalies": ["a-1"]})
        self.assertIn("START TRANSACTION", sql)
        self.assertIn("COMMIT", sql)
        self.assertIn("WHERE incident_id IN ('i-1')", sql)
        self.assertIn("WHERE anomaly_id IN ('a-1')", sql)
        for value in ("FOREIGN_KEY_CHECKS", "TRUNCATE", "DROP ", "DELETE FROM device_db", "DELETE FROM workflow_db", "DELETE FROM agent_db", "DELETE FROM platform_db", "DELETE FROM alarm_db.inbox_event", "DELETE FROM alarm_db.fault_observation_cursor"):
            self.assertNotIn(value, sql)
        for value in ([], ["a'; DELETE FROM device_db.device; --"]):
            with self.assertRaises(ValueError):
                scene.quoted(value)

    def test_empty_selection_does_not_delete_anything(self):
        self.assertNotIn("DELETE", scene.cleanup_sql({"incidents": [], "anomalies": []}))


if __name__ == "__main__":
    unittest.main()
