import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from physical_baseline import healthy, latency_bounds, public_state


class PhysicalBaselineTest(unittest.TestCase):
    def test_health_requires_real_fresh_stream(self):
        state = {
            "connectivityStatus": "ONLINE",
            "dataFreshness": "FRESH",
            "cameraObservation": {
                "deviceAccess": "AVAILABLE",
                "streamStatus": "AVAILABLE",
                "monitoringStatus": "RUNNING",
            },
        }
        self.assertTrue(healthy(state))
        for field, value in (
            ("deviceAccess", "UNREACHABLE"),
            ("streamStatus", "VERIFYING"),
            ("monitoringStatus", "INTERRUPTED"),
        ):
            changed = {
                **state,
                "cameraObservation": {**state["cameraObservation"], field: value},
            }
            self.assertFalse(healthy(changed))
        self.assertFalse(healthy({**state, "dataFreshness": "STALE"}))

    def test_fault_time_is_bounded(self):
        self.assertEqual(
            latency_bounds(1, 2, 4),
            {
                "fromFirstConfirmedMs": 2000,
                "fromLastOppositeMs": 3000,
                "probeBracketMs": 1000,
            },
        )
        for values in ((2, 1, 4), (1, 4, 3)):
            with self.assertRaises(ValueError):
                latency_bounds(*values)

    def test_reports_exclude_camera_identity_and_secrets(self):
        value = public_state(
            {
                "password": "private",
                "cameraObservation": {
                    "serialNumber": "private",
                    "checkedAt": "2026-12-06",
                    "deviceAccess": "AVAILABLE",
                },
            }
        )
        self.assertNotIn("private", str(value))
        self.assertEqual(value["cameraObservation"]["checkedAt"], "2026-12-06")


if __name__ == "__main__":
    unittest.main()
