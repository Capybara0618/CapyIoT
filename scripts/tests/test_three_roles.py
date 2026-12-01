import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import migrate_three_roles as migration


class ThreeRoleHandoffTest(unittest.TestCase):
    def sessions(self):
        supervisor, admin = Mock(), Mock()
        supervisor.call.side_effect = lambda path, *a, **k: (
            [{"userId": "s2", "roleCode": "OPS_SUPERVISOR"}]
            if path.startswith("/workorder-assignees")
            else {"workOrderId": "12", "version": 4, "assignedRepairerId": "r1",
                  "deviceItems": [{"deviceId": "d1"}]}
        )
        admin.call.return_value = {"version": 2, "grants": []}
        return supervisor, admin

    def plan(self):
        return {"handoffs": [{"workOrderId": "12", "expectedVersion": 4,
                "designatedAcceptorId": "s2", "reason": "主管轮班"}],
                "disableUsers": [{"userId": "legacy", "expectedVersion": 2}]}

    def test_review_is_read_only_and_execution_uses_original_version(self):
        target = Mock()
        target.sql.return_value = "0\n"
        supervisor, admin = self.sessions()
        with patch.object(migration, "Session", side_effect=[supervisor, admin]):
            migration.execute(target, self.plan())
        self.assertTrue(all(len(c.args) == 1 for c in supervisor.call.call_args_list))
        self.assertTrue(all(len(c.args) == 1 for c in admin.call.call_args_list))
        supervisor, admin = self.sessions()
        with patch.object(migration, "Session", side_effect=[supervisor, admin]):
            result = migration.execute(target, self.plan(), True)
        self.assertEqual(result["disabledUsers"], ["legacy"])
        command = supervisor.call.call_args_list[-1]
        self.assertEqual(command.args[1]["expectedVersion"], 4)
        self.assertEqual(admin.call.call_args.kwargs["method"], "PATCH")

    def test_unfinished_order_in_any_park_prevents_disabling_identity(self):
        supervisor, admin = self.sessions()
        target = Mock()
        target.sql.return_value = "1\n"
        with patch.object(migration, "Session", side_effect=[supervisor, admin]):
            with self.assertRaisesRegex(ValueError, "Unfinished"):
                migration.execute(target, {"disableUsers": self.plan()["disableUsers"]}, True)
        self.assertTrue(all(len(c.args) == 1 for c in admin.call.call_args_list))

    def test_stale_plan_does_not_apply_any_handoff(self):
        supervisor, admin = self.sessions()
        plan = self.plan()
        plan["handoffs"][0]["expectedVersion"] = 3
        with patch.object(migration, "Session", side_effect=[supervisor, admin]):
            with self.assertRaisesRegex(ValueError, "Stale"):
                migration.execute(Mock(), plan, True)
        self.assertTrue(all(len(c.args) == 1 for c in supervisor.call.call_args_list))


if __name__ == "__main__":
    unittest.main()
