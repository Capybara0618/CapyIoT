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
        and current["payload"]["sourceType"] in {"INCIDENT", "MANUAL"}
    )


def verify(target, folder, saved, devices, existing_order=None):
    folder.mkdir(parents=True, exist_ok=False)
    report = {
        "status": "RUNNING",
        "project": target.project,
        "draftId": saved["draftId"] if saved else None,
        "startedAt": datetime.now(UTC).isoformat(),
        "modelGenerationRequests": 0,
        "scope": "isolated role workflow; explicitly selected existing order or reviewed Agent draft; no onsite repair claim",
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
        if existing_order:
            if not existing_order.isdigit():
                raise ValueError("Explicit numeric existing order ID required")
            order = api.call("/workorders/" + existing_order)
            if order["status"] != "OPEN":
                raise ValueError("Reconcile the existing order state before continuing")
            payload = order
            draft_path = None
        else:
            draft_path = "/agent/drafts/" + saved["draftId"]
            current = api.call(draft_path)
            if not reviewed_draft_matches(saved, current):
                raise ValueError("Draft differs from reviewed pending content")
            payload = current["payload"]
        incident_id = payload.get("incidentId")
        ids = {item["deviceId"] for item in payload["deviceItems"]}
        if incident_id:
            linked = api.call("/incidents/" + incident_id)
            if linked["status"] not in {"OPEN", "PROCESSING"}:
                raise ValueError(
                    "Use the existing confirmed fault before pending closure"
                )
            if (
                not existing_order
                and api.call("/workorders?incidentId=" + incident_id + "&size=100")[
                    "total"
                ]
            ):
                raise ValueError(
                    "Existing incident order must be reconciled, not duplicated"
                )
        if devices:
            if not ids <= {d["deviceId"] for d in devices}:
                raise ValueError("Order device is outside the selected virtual fixture")
            for device in devices:
                if (
                    api.call("/devices/" + device["deviceId"]).get("managedSource")
                    != "SIMULATOR"
                ):
                    raise ValueError(
                        "Virtual publishing cannot target physical devices"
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
            report["observationScope"] = "SIMULATED_HEALTHY_FIXTURE"
        else:
            from physical_baseline import healthy

            if not all(healthy(api.call("/devices/" + identity)) for identity in ids):
                raise ValueError(
                    "Physical evidence must be fresh and available before confirmation"
                )
            report["observationScope"] = "PHYSICAL_CAMERA_RTP"
        before = api.call("/workorders?size=1")["total"]
        if not existing_order:
            body = {
                "draftRevision": saved["revision"],
                "contentHash": saved["contentHash"],
            }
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

        if existing_order:
            workorder_id = existing_order
        else:
            current = wait(dispatched, "one confirmed draft execution", 90)
            workorder_id = current["execution"]["workOrderId"]
        prefix = "/workorders/" + workorder_id
        order = api.call(prefix)
        if (
            order["incidentId"] != incident_id
            or {d["deviceId"] for d in order["deviceItems"]} != ids
        ):
            raise AssertionError("Formal order differs from reviewed draft")
        if api.call("/workorders?size=1")["total"] != before + (
            0 if existing_order else 1
        ):
            raise AssertionError("Unexpected work order count change")
        report.update(workOrderId=workorder_id, incidentId=incident_id)
        report["checks"][
            "existingOrderReused"
            if existing_order
            else "oneReviewedDraftCreatesOneOrder"
        ] = True
        if incident_id:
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
                "content": "隔离流程验证：通过平台复核既有观测及工单设备范围；未执行现场维修或更换设备。",
                "evidenceReferenceIds": [],
                "expectedVersion": value["version"],
            },
        )
        value = repairer.call(prefix)
        repairer.call(
            prefix + "/submit-completion",
            {
                "completionSummary": "隔离流程验证：确认所选设备当前观测可用，提交独立角色复核；不代表现场维修。",
                "deviceResults": [
                    {"deviceId": identity, "result": "隔离验证：平台当前观测已复核"}
                    for identity in sorted(ids)
                ],
                "expectedVersion": value["version"],
            },
        )
        value = api.call(prefix)
        acceptance = {
            "result": "PASS",
            "comment": "独立角色核对既有观测与工单设备；仅作隔离流程验证，不代表录像或现场维修验收。",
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
        write_json(folder / "final-order.json", api.call(prefix))
        if not incident_id:
            report["status"] = "PASSED"
            return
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
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--reviewed-draft", type=Path)
    selection.add_argument("--existing-order")
    parser.add_argument("--devices", type=Path)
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
    device_path = private_path(args.devices) if args.devices else None
    if device_path and device_path.parent != target.bundle:
        raise ValueError("Device credentials must belong to the selected target")
    verify(
        target,
        private_path(args.report_dir),
        json.loads(private_path(args.reviewed_draft).read_text(encoding="utf-8"))
        if args.reviewed_draft
        else None,
        json.loads(device_path.read_text(encoding="utf-8")) if device_path else [],
        args.existing_order,
    )


if __name__ == "__main__":
    main()
