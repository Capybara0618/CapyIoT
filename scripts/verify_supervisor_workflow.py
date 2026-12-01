"""Exercise the supervisor issue workflow only in a fresh, offline isolated stack.

Requires video_devices.py and a bounded switch-outage simulator. Uses public APIs,
preserves original command keys, and never invokes a real model or edits SQL facts.
"""

import argparse
import json
import ssl
import statistics
import time
import uuid
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from microservices_common import ROOT, Target, private_path, write_json


class Session:
    def __init__(self, target):
        self.target = target
        self.base = "https://localhost:" + target.values["MS_HTTPS_PORT"] + "/api/v1"
        self.tls = ssl.create_default_context(cafile=target.bundle / "pki/edge/ca.pem")
        self.token = None

    def call(self, path, body=None, *, expected=(200,), key=None, method=None):
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        if body is not None:
            headers["Idempotency-Key"] = key or str(uuid.uuid4())
        request = Request(
            self.base + path,
            headers=headers, method=method,
            data=None if body is None else json.dumps(body).encode(),
        )
        try:
            response = urlopen(request, context=self.tls, timeout=30)
        except HTTPError as error:
            response = error
        with response:
            result = json.load(response)
            if response.status not in expected:
                raise AssertionError(
                    f"{request.get_method()} {path.split('?')[0]} HTTP {response.status} "
                    + result.get("code", "UNKNOWN")
                )
            return result.get("data", result)

    def login(self, name):
        self.token = None
        secret = "demo-admin-password" if name in {"admin", "supervisor"} else "demo-operator-password"
        password = (self.target.bundle / "secrets" / secret).read_text(encoding="utf-8")
        self.token = self.call("/auth/login", {"loginName": name, "password": password})[
            "accessToken"
        ]
        return self.call("/auth/me")

    def logout(self):
        if self.token:
            self.call("/auth/logout", {})
            self.token = None


def wait(read, description, seconds=180):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = read()
        if result:
            return result
        time.sleep(2)
    raise AssertionError("Timed out: " + description)


def verify(target, folder):
    if target.manifest["modelMode"] != "offline":
        raise ValueError("This acceptance runner only permits the offline fixture")
    target.preflight()
    folder.mkdir(parents=True, exist_ok=False)
    report = {"status": "RUNNING", "project": target.project, "realModelInvoked": False}
    api, operator = Session(target), Session(target)
    try:
        api.login("supervisor")
        operator.login("repairer")

        def active_sources():
            rows = api.call("/issues?stage=ACTIVE&size=100&parkId=CAMPUS-A")["items"]
            active={r['anomalyId'] for r in api.call('/anomalies?status=ACTIVE&size=100')['items']}
            grouped=None
            for row in rows:
                if row['sourceType']=='incident' and row['affectedCount']>=3:
                    candidate=api.call('/issues/'+row['issueKey'])
                    if len(active.intersection(r['anomalyId'] for r in candidate['detail']['anomalyLinks']))>=3:
                        grouped=row
                        break
            single = next(
                (
                    r
                    for r in rows
                    if r["sourceType"] == "anomaly" and r['sourceId'] in active
                    and any("录像" in d["name"] for d in r["devices"])
                ),
                None,
            )
            return (rows, grouped, single) if grouped and single else None

        rows, grouped, single = wait(active_sources, "correlated and standalone sources")
        group_key, single_key = grouped["issueKey"], single["issueKey"]
        group_path = "/issues/" + quote(group_key, safe=":")
        single_path = "/issues/" + quote(single_key, safe=":")
        detail = api.call(group_path)
        linked = {"anomaly:" + r["anomalyId"] for r in detail["detail"]["anomalyLinks"]}
        assert not linked.intersection(r["issueKey"] for r in rows)
        assert all(d["areaPath"] and "/" in d["areaPath"] for d in grouped["devices"])
        assert api.call("/issues?parkId=NOT-AUTHORIZED", expected=(403,))["code"] != "OK"
        report["completeQueueAndDeduplication"] = True

        # One explicit decision retains the active anomaly and the same historical links.
        disposition = {
            "reason": "隔离验收：现场已核查，本次无需派修",
            "expectedVersion": single["version"],
            "acknowledgeActive": False,
        }
        operator.call(single_path + "/no-dispatch", disposition, expected=(403, 404))
        api.call(single_path + "/no-dispatch", disposition, expected=(400,))
        disposition["acknowledgeActive"] = True
        decision_key = str(uuid.uuid4())
        ended = api.call(single_path + "/no-dispatch", disposition, key=decision_key)
        replay = api.call(single_path + "/no-dispatch", disposition, key=decision_key)
        assert ended["incidentId"] == replay["incidentId"]
        assert api.call("/anomalies/" + single["sourceId"])["status"] == "ACTIVE"
        retained_path = "/issues/" + quote(ended["issueKey"], safe=":")
        retained = api.call(retained_path)
        assert retained["nativeStatus"] == "NO_DISPATCH" and retained["stage"] == "ENDED"
        assert retained["detail"]["noDispatchReason"] == disposition["reason"]
        assert any(h["type"] == "IssueNoDispatch" for h in retained["handlingHistory"])
        history = api.call("/issues?stage=ENDED&size=100")["items"]
        assert ended["issueKey"] in {r["issueKey"] for r in history}
        api.call(
            retained_path + "/reopen",
            {"reason": "隔离验收：重新安排处理", "expectedVersion": retained["version"]},
        )
        reopened = api.call(retained_path)
        assert reopened["sourceId"] == ended["incidentId"]
        assert reopened["detail"]["noDispatchReason"] == disposition["reason"]
        report["noDispatchReplayActiveFactsHistoryAndReopen"] = True

        # The test explicitly selects the switch as the main device; the product never does.
        main = next(d for d in grouped["devices"] if "交换机" in d["name"])
        payload = {
            "issueKey": group_key,
            "expectedVersion": detail["version"],
            "reason": "隔离验收：主管决定安排通信维修",
            "order": {
                "sourceType": "MANUAL",
                "incidentId": None,
                "title": "SR统一异常入口维修闭环",
                "description": "入口交换机及下联摄像机通信异常，现场逐台核查",
                "priority": grouped["priority"],
                "workCategory": "网络维修",
                "expectedResult": "通信与业务状态恢复并由独立人员验收",
                "deviceItems": [
                    {
                        "deviceId": d["deviceId"],
                        "deviceRole": "MAIN" if d == main else "RELATED",
                        "issueDescription": "核查通信及业务状态",
                    }
                    for d in grouped["devices"]
                ],
            },
        }
        command_key = str(uuid.uuid4())
        created = api.call("/workorder-requests/from-issue", payload, key=command_key)
        replay = api.call("/workorder-requests/from-issue", payload, key=command_key)
        assert created["workOrderId"] == replay["workOrderId"]
        assert created["incidentId"] == grouped["sourceId"]
        assert api.call(group_path)["detail"]["rootCauseStatus"] != "CONFIRMED"
        api.call("/workorder-requests/from-issue", payload, expected=(409,))
        current = api.call(group_path)
        api.call(
            group_path + "/no-dispatch",
            {
                "reason": "有工单不可无需派修",
                "expectedVersion": current["version"],
                "acknowledgeActive": True,
            },
            expected=(409,),
        )
        assert not api.call("/incidents/" + grouped["sourceId"] + "/closure-check")["eligible"]
        report["oneClickDispatchReplayVersionAndClosureGates"] = True

        prefix = "/workorders/" + created["workOrderId"]
        people = api.call(
            "/workorder-assignees?deviceIds=" + ",".join(d["deviceId"] for d in grouped["devices"])
        )
        repairer = next(p for p in people if p["roleCode"] == "REPAIR_TECH")
        acceptor = next(
            p
            for p in people
            if p["roleCode"] == "OPS_SUPERVISOR" and p["userId"] != repairer["userId"]
        )
        api.call(
            prefix + "/assign",
            {
                "assignedRepairerId": repairer["userId"],
                "designatedAcceptorId": acceptor["userId"],
                "expectedVersion": 0,
            },
        )
        api.logout()
        api.login("repairer")
        api.call(prefix + "/accept", {"expectedVersion": 1})
        api.call(prefix + "/start", {"expectedVersion": 2})
        api.call(
            prefix + "/repair-records",
            {
                "recordType": "DIAGNOSIS",
                "content": "逐台核查链路及设备状态",
                "evidenceReferenceIds": [],
                "expectedVersion": 3,
            },
        )
        api.call(
            prefix + "/submit-completion",
            {
                "completionSummary": "逐台核查恢复状态",
                "deviceResults": [
                    {"deviceId": d["deviceId"], "result": "现场核查完成"}
                    for d in grouped["devices"]
                ],
                "expectedVersion": 4,
            },
        )
        acceptance = {
            "result": "PASS",
            "comment": "独立核查设备及维修结果",
            "checkItems": [{"name": "逐台核查", "passed": True}],
            "expectedVersion": 5,
        }
        api.call(prefix + "/acceptance", acceptance, expected=(403, 404))
        api.logout()
        api.login("supervisor")
        api.call(prefix + "/acceptance", acceptance)
        api.logout()
        api.login("supervisor")
        assert api.call(prefix)["status"] == "CLOSED"

        def ready():
            check = api.call("/incidents/" + grouped["sourceId"] + "/closure-check")
            return check if check["eligible"] else None

        check = wait(ready, "real heartbeat recovery and continuous healthy observation", 360)
        api.call(
            "/incidents/" + grouped["sourceId"] + "/close",
            {
                "reason": "隔离验收：通信恢复、独立验收通过",
                "resolvedDisposition": "恢复并完成独立验收",
                "expectedVersion": check["incidentVersion"],
            },
        )
        assert api.call(group_path)["stage"] == "ENDED"
        report["independentAcceptanceAndObservedRecoveryClosure"] = True

        samples = []
        for _ in range(20):
            start = time.perf_counter()
            api.call("/issues?stage=ACTIVE&size=20&parkId=CAMPUS-A")
            samples.append((time.perf_counter() - start) * 1000)
        ordered = sorted(samples)
        report["readLatencyMs"] = {
            "samples": len(samples),
            "p50": round(statistics.median(samples), 2),
            "p95": round(ordered[18], 2),
            "max": round(max(samples), 2),
            "scope": "isolated small fixture, sequential HTTPS, no production SLA",
        }
        report["status"] = "PASSED"
    except Exception as error:
        report["status"] = "FAILED"
        report["failureType"] = type(error).__name__
        raise
    finally:
        write_json(folder / "report.json", report)
        operator.logout()
        api.logout()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--report-dir", required=True)
    args = parser.parse_args()
    target = Target(
        args.project, ROOT / "compose.microservices.yml", args.env_file, verification=True
    )
    verify(target, private_path(args.report_dir))
    print("Supervisor issue workflow acceptance passed; evidence retained locally")


if __name__ == "__main__":
    main()
