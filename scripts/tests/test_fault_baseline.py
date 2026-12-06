"""Measurement semantics and safeguards; no Docker, network or real model."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fault_baseline import (
    Baseline,
    Publisher,
    default_policy,
    distribution,
    summarize,
    validate_build,
    validate_policy,
)


class PolicyTests(unittest.TestCase):
    def test_defaults_are_bounded_and_do_not_shorten_business_detection_window(self):
        policy = validate_policy(default_policy())
        self.assertEqual(policy["repetitions"], 1)
        self.assertEqual(len(policy["scenarios"]), 7)
        self.assertNotIn("heartbeatTimeoutSeconds", policy)

    def test_boolean_nan_fractional_counts_and_unknown_scenarios_rejected(self):
        for key, value in (
            ("repetitions", True),
            ("repetitions", 2.5),
            ("pollIntervalSeconds", float("nan")),
            ("querySamples", 0),
            ("scenarios", ["arbitrary-http"]),
            ("scenarios", ["camera-offline"] * 2),
        ):
            with self.subTest(key=key, value=value):
                policy = {**default_policy(), key: value}
                with self.assertRaises(ValueError):
                    validate_policy(policy)

    def test_unknown_policy_fields_are_not_silently_accepted(self):
        with self.assertRaises(ValueError):
            validate_policy({**default_policy(), "targetUrl": "http://production"})

    def test_build_report_must_match_project_commit_and_successful_image_build(self):
        good = {
            "project": "capyiot-ms-verify-baseline",
            "commit": "source",
            "status": "PASSED_SELECTED_GROUPS",
            "groups": ["build"],
            "steps": [{"name": "images", "exitCode": 0}],
        }
        validate_build(good, good["project"], "source")
        for changes in (
            {"commit": "old"},
            {"project": "experience"},
            {"status": "FAILED"},
            {"groups": ["runtime"]},
            {"steps": [{"name": "images", "exitCode": 1}]},
        ):
            with self.assertRaises(ValueError):
                validate_build({**good, **changes}, good["project"], "source")


class MeasurementTests(unittest.TestCase):
    def test_one_observation_does_not_claim_percentiles(self):
        self.assertEqual(distribution([12.3456]), {"samples": 1, "observedMs": 12.346})

    def test_empty_observations_are_not_fabricated_zero_latencies(self):
        self.assertIsNone(distribution([]))

    def test_small_sample_percentiles_use_nearest_rank(self):
        self.assertEqual(
            distribution([3, 1, 2]),
            {"samples": 3, "p50": 2, "p95": 3, "p99": 3, "max": 3},
        )

    def test_failures_and_setup_errors_remain_in_attempt_counts(self):
        rows = [
            {
                "scenario": "camera-offline",
                "status": "PASSED",
                "metrics": {"detectionMs": 200},
            },
            {
                "scenario": "camera-offline",
                "status": "FAILED",
                "metrics": {"detectionMs": 180000},
            },
            {"scenario": "camera-offline", "status": "SETUP_FAILED", "metrics": {}},
        ]
        report = summarize(rows)["camera-offline"]
        self.assertEqual(
            (
                report["attempted"],
                report["passed"],
                report["failed"],
                report["setupFailed"],
            ),
            (3, 1, 1, 1),
        )
        self.assertEqual(
            report["successfulTrialLatencyMs"]["detectionMs"]["samples"], 1
        )

    def test_cases_not_executed_are_not_reported_as_passed(self):
        self.assertEqual(summarize([]), {})

    def test_receipt_reconciliation_rejects_non_uuid_before_sql(self):
        runner = Baseline.__new__(Baseline)
        runner.target = SimpleNamespace(sql=Mock())
        with self.assertRaises(ValueError):
            runner.receipts(["x'; DROP TABLE device"])
        runner.target.sql.assert_not_called()

    def test_mutation_actions_only_allow_selected_recovery_services(self):
        runner = Baseline.__new__(Baseline)
        with self.assertRaises(ValueError):
            runner.container_action("restart", "mysql")
        with self.assertRaises(ValueError):
            runner.container_action("rm", "device-service")

    def test_event_stream_sequences_are_independent(self):
        publisher = Publisher(None, {"deviceId": "owned", "deviceType": "IPC"}, 28883)
        first = publisher.envelope("HEARTBEAT", "HEARTBEAT", {})
        status = publisher.envelope(
            "STATUS_OBSERVATION", "STATUS/DEVICE/device/OPERATING_MODE", {}
        )
        second = publisher.envelope("HEARTBEAT", "HEARTBEAT", {})
        self.assertEqual(
            (first["sequence"], status["sequence"], second["sequence"]), (1, 1, 2)
        )
        self.assertNotEqual(first["eventId"], second["eventId"])

    def test_recovery_container_selection_is_project_owned(self):
        runner = Baseline.__new__(Baseline)
        runner.target = SimpleNamespace(project="capyiot-ms-verify-baseline")
        with (
            patch("fault_baseline.containers", return_value=[]) as lookup,
            patch("fault_baseline.run") as command,
        ):
            with self.assertRaises(ValueError):
                runner.container_action("restart", "device-service")
            lookup.assert_called_once_with("capyiot-ms-verify-baseline")
            command.assert_not_called()


if __name__ == "__main__":
    unittest.main()
