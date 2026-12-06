"""Confirm one reviewed Agent draft and exercise the existing isolated repair workflow.

Uses separate supervisor/repairer sessions and existing evidence. Optional virtual
publishers report only healthy states to maintain the prior fixture, never inject
another fault. Records are explicitly test checks, not claims of onsite repairs.
"""

import argparse
import json
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

from fault_baseline import Api, Publisher
from microservices_common import ROOT, Target, private_path, write_json
from verify_supervisor_workflow import Session


def reviewed_draft_matches(saved, current):
    return (
        saved["draftId"] == current["draftId"]
        and saved["revision"] == current["revision"]
        and saved["contentHash"] == current["contentHash"]
        and saved["payload"] == current["payload"]
        and current["status"] == "PENDING_CONFIRMATION"
        and current["execution"] is None
        and current["payload"]["sourceType"] == "INCIDENT"
    )


def verify(target, folder, saved, devices):
    folder.mkdir(parents=True, exist_ok=False)
    report = {
        "status": "RUNNING",
        "project": target.project,
        "draftId": saved["draftId"],
        "startedAt": datetime.now(UTC).isoformat(),
        "modelGenerationRequests": 0,
        "scope": "isolated workflow with existing recovered simulated fault; automated role checks, no onsite repair claim",
        "checks": {},
    }
    stop = threading.Event()
    publishers, failures = [], []
    api, repairer, transport = Session(target), Session(target), Api(target)
    worker = None

    def wait(read, label, seconds=180):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if failures:
                raise RuntimeError("Healthy fixture publisher failed")
            result = read()
            if result:
                return result
            stop.wait(1)
        raise TimeoutError(label)

    def healthy_loop():
        try:
            while not stop.is_set():
                for publisher in publishers:
                    publisher.healthy()
                stop.wait(1)
        except (OSError, RuntimeError, ValueError, KeyError) as error:
            failures.append(type(error).__name__)

    def order_command(path, body):
        order = api.call(prefix)
        return api.call(prefix + path, {**body, "expectedVersion": order["version"]})

    try:
        supervisor = api.login("supervisor")
        technician = repairer.login("repairer")
        if supervisor["userId"] == technician["userId"]:
            raise ValueError("Repairer and acceptor must be different users")
        draft_path = "/agent/drafts/" + saved["draftId"]
        current = api.call(draft_path)
        if not reviewed_draft_matches(saved, current):
            raise ValueError("Draft differs from reviewed pending content")
        incident_id = current["payload"]["incidentId"]
        ids = {item["deviceId"] for item in current["payload"]["deviceItems"]}
        if not ids <= {d["deviceId"] for d in devices}:
            raise ValueError(
                "Draft device is outside the explicitly selected virtual fixture"
            )
        if any(
            api.call("/devices/" + identity).get("managedSource") != "SIMULATOR"
            for identity in ids
        ):
            raise ValueError(
                "Virtual fixture publishing cannot target physical devices"
            )
        linked = api.call("/incidents/" + incident_id)
        if linked["status"] not in {"OPEN", "PROCESSING"}:
            raise ValueError("Use the reviewed existing confirmed fault")
        if api.call("/workorders?incidentId=" + incident_id + "&size=100")["total"]:
            raise ValueError(
                "Selected incident already has an order; reconcile it instead of creating another"
            )
        transport.login()
        publishers = [
            Publisher(transport, device, int(target.values["MS_MQTT_PORT"]))
            for device in devices
        ]
        for publisher in publishers:
            publisher.connect()
            publisher.healthy()
        worker = threading.Thread(target=healthy_loop, daemon=True)
        worker.start()
        before = api.call("/workorders?size=1")["total"]
        body = {"draftRevision": saved["revision"], "contentHash": saved["contentHash"]}
        current = api.call(
            draft_path + "/confirm",
            body,
            expected=(202,),
            key="evaluation-confirm-" + saved["draftId"],
        )
        report["confirmation"] = {
            "revision": saved["revision"],
            "contentHash": saved["contentHash"],
            "actorUserId": supervisor["userId"],
        }
        write_json(folder / "report.json", report)

        def dispatched():
            value = api.call(draft_path)
            execution = value.get("execution") or {}
            if execution.get("status") == "FAILED":
                raise RuntimeError("Draft dispatch failed")
            return (
                value
                if value["status"] == "EXECUTED"
                and execution.get("status") == "SUCCEEDED"
                else None
            )

        current = wait(dispatched, "one confirmed draft execution", 90)
        workorder_id = current["execution"]["workOrderId"]
        prefix = "/workorders/" + workorder_id
        order = api.call(prefix)
        if (
            order["incidentId"] != incident_id
            or {d["deviceId"] for d in order["deviceItems"]} != ids
        ):
            raise AssertionError("Formal order differs from reviewed draft")
        if api.call("/workorders?size=1")["total"] != before + 1:
            raise AssertionError("Expected exactly one newly confirmed order")
        report.update(workOrderId=workorder_id, incidentId=incident_id)
        report["checks"]["oneReviewedDraftCreatesOneOrder"] = True
        if api.call("/incidents/" + incident_id + "/closure-check")["eligible"]:
            raise AssertionError(
                "Unfinished work order unexpectedly permits fault closure"
            )
        report["checks"]["unfinishedOrderBlocksClosure"] = True
        order_command(
            "/assign",
            {
                "assignedRepairerId": technician["userId"],
                "designatedAcceptorId": supervisor["userId"],
            },
        )
        for suffix in ("/accept", "/start"):
            value = repairer.call(prefix)
            repairer.call(prefix + suffix, {"expectedVersion": value["version"]})
        value = repairer.call(prefix)
        repairer.call(
            prefix + "/repair-records",
            {
                "recordType": "DIAGNOSIS",
                "content": "隔离流程验证：复核既有模拟故障、恢复观测及工单设备范围；未执行现场维修或更换设备。",
                "evidenceReferenceIds": [],
                "expectedVersion": value["version"],
            },
        )
        value = repairer.call(prefix)
        repairer.call(
            prefix + "/submit-completion",
            {
                "completionSummary": "隔离流程验证：确认模拟设备持续上报健康观测，提交独立验收；不代表现场维修。",
                "deviceResults": [
                    {"deviceId": identity, "result": "隔离验证：模拟恢复观测持续可见"}
                    for identity in sorted(ids)
                ],
                "expectedVersion": value["version"],
            },
        )
        value = api.call(prefix)
        acceptance = {
            "result": "PASS",
            "comment": "独立角色核对既有故障、模拟恢复观测与工单设备；仅作隔离流程验证。",
            "checkItems": [
                {"name": "设备范围与故障一致", "passed": True},
                {"name": "恢复观测已复核", "passed": True},
            ],
            "expectedVersion": value["version"],
        }
        repairer.call(prefix + "/acceptance", acceptance, expected=(403, 404))
        report["checks"]["repairerCannotAcceptOwnRepair"] = True
        api.call(prefix + "/acceptance", acceptance)
        if api.call(prefix)["status"] != "CLOSED":
            raise AssertionError("Independent acceptance did not close the work order")
        report["checks"]["independentAcceptanceClosesOrder"] = True
        report["checks"]["repairerAndAcceptorDifferent"] = True
        write_json(folder / "report.json", report)

        def closable():
            value = api.call("/incidents/" + incident_id + "/closure-check")
            write_json(folder / "closure-check.json", value)
            return value if value["eligible"] else None

        check = wait(
            closable, "default continuous healthy observation before closure", 300
        )
        api.call(
            "/incidents/" + incident_id + "/close",
            {
                "reason": "隔离验证：恢复观测满足原关闭条件，独立验收通过。",
                "resolvedDisposition": "模拟恢复观测及独立验收完成",
                "expectedVersion": check["incidentVersion"],
            },
        )
        final = api.call("/incidents/" + incident_id)
        if final["status"] != "CLOSED":
            raise AssertionError("Fault did not close")
        report["checks"]["observedRecoveryAndAcceptanceBeforeFaultClosure"] = True
        report.update(status="PASSED", rootCauseStatus=final["rootCauseStatus"])
        write_json(folder / "final-order.json", api.call(prefix))
        write_json(folder / "final-incident.json", final)
    except (OSError, RuntimeError, ValueError, KeyError, AssertionError) as error:
        report.update(status="FAILED", errorCategory=type(error).__name__)
        raise
    finally:
        stop.set()
        if worker:
            worker.join(timeout=10)
        for publisher in publishers:
            publisher.close()
        for session in (api, repairer, transport):
            try:
                session.logout()
            except (OSError, RuntimeError, ValueError, AssertionError):
                report["logoutUnavailable"] = True
        report["finishedAt"] = datetime.now(UTC).isoformat()
        write_json(folder / "report.json", report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--reviewed-draft", type=Path, required=True)
    parser.add_argument("--devices", type=Path, required=True)
    parser.add_argument("--report-dir", type=Path, required=True)
    parser.add_argument("--execute", action="store_true", required=True)
    args = parser.parse_args()
    target = Target(
        args.project,
        ROOT / "compose.microservices.yml",
        args.env_file,
        verification=True,
    )
    target.preflight()
    if target.manifest["modelMode"] != "offline":
        raise ValueError(
            "Confirm only in the explicitly isolated retained verification target"
        )
    device_path = private_path(args.devices)
    if device_path.parent != target.bundle:
        raise ValueError("Device credentials must belong to the selected target")
    verify(
        target,
        private_path(args.report_dir),
        json.loads(private_path(args.reviewed_draft).read_text(encoding="utf-8")),
        json.loads(device_path.read_text(encoding="utf-8")),
    )


if __name__ == "__main__":
    main()
