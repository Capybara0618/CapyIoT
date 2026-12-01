"""Review or execute an explicit legacy acceptance handoff plan after platform V5.

Plan: {handoffs: [{workOrderId, expectedVersion, designatedAcceptorId, reason}],
       disableUsers: [{userId, expectedVersion}]}. Keep this plan private/local.
No automatic assignee selection, history deletion, or credential reset.
"""

import argparse
import json
import uuid
from pathlib import Path

from microservices_common import ROOT, Target, write_json
from verify_supervisor_workflow import Session


def execute(target, plan, execute_changes=False):
    supervisor, admin = Session(target), Session(target)
    report = {"executed": execute_changes, "handoffs": [], "disabledUsers": []}
    try:
        supervisor.login("supervisor")
        admin.login("admin")
        # Preflight the complete plan before any change. Backend repeats every
        # scope, version and role check when committing individual commands.
        for item in plan.get("handoffs", []):
            order = supervisor.call("/workorders/" + item["workOrderId"])
            if order["version"] != item["expectedVersion"] or not item["reason"].strip():
                raise ValueError("Stale handoff version or empty reason")
            candidates = supervisor.call(
                "/workorder-assignees?deviceIds="
                + ",".join(d["deviceId"] for d in order["deviceItems"])
            )
            if not any(
                p["userId"] == item["designatedAcceptorId"]
                and p["roleCode"] == "OPS_SUPERVISOR"
                and p["userId"] != order["assignedRepairerId"]
                for p in candidates
            ):
                raise ValueError("Handoff supervisor does not cover the whole order")
        for item in plan.get("disableUsers", []):
            user = admin.call("/users/" + item["userId"])
            if user["version"] != item["expectedVersion"] or user.get("grants"):
                raise ValueError("Stale account version or account still has active grants")
        if not execute_changes:
            return {**report, "preflight": "PASSED"}
        namespace = uuid.UUID("f57c4b8d-5e07-419a-9393-4e6350b8a726")
        for item in plan.get("handoffs", []):
            key = str(uuid.uuid5(namespace, json.dumps(item, sort_keys=True)))
            result = supervisor.call(
                "/workorders/" + item["workOrderId"] + "/change-acceptor",
                {k: v for k, v in item.items() if k != "workOrderId"}, key=key,
            )
            report["handoffs"].append(result["workOrderId"])
        for item in plan.get("disableUsers", []):
            # Do not retire an identity while any unfinished order still names it.
            pending = target.sql(
                "SELECT COUNT(*) FROM workflow_db.work_order WHERE designated_acceptor_id=CONVERT(0x"
                + item["userId"].encode().hex()
                + " USING utf8mb4) AND status NOT IN ('CLOSED','CANCELLED');"
            )
            if int(pending.strip()):
                raise ValueError("Unfinished acceptance tasks still require explicit handoff")
            admin.call(
                "/users/" + item["userId"],
                {"status": "DISABLED", "expectedVersion": item["expectedVersion"]},
                method="PATCH",
                key=str(uuid.uuid5(namespace, "disable:" + json.dumps(item, sort_keys=True))),
            )
            report["disabledUsers"].append(item["userId"])
        return report
    finally:
        supervisor.logout()
        admin.logout()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    target = Target(args.project, ROOT / "compose.microservices.yml", args.env_file)
    target.preflight()
    result = execute(target, json.loads(args.plan.read_text(encoding="utf-8")), args.execute)
    write_json(args.report, result)
    print("Three-role plan completed; report saved locally")


if __name__ == "__main__":
    main()
