"""Repeatable fault baselines on an explicit, fresh, offline verification target.

No production data resets, real model calls, device control or performance promises.
All mutation uses public APIs or an allowlisted container in the selected project.
"""

import argparse
import json
import math
import socket
import ssl
import struct
import sys
import threading
import time
import uuid
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from microservices_common import (
    APPS,
    ROOT,
    Target,
    containers,
    private_path,
    run,
    sha,
    write_json,
)
from microservices_control import candidate_images
from video_protocol_smoke import encoded, packet, receive

SCENARIOS = (
    "camera-offline",
    "online-video-loss",
    "upstream-switch",
    "independent-faults",
    "jitter-replay-reorder",
    "dispatch-consistency",
    "pipeline-recovery",
)


def default_policy():
    return {
        "schemaVersion": 1,
        "repetitions": 3,
        "publishIntervalSeconds": 1.0,
        "pollIntervalSeconds": 0.5,
        "observationDeadlineSeconds": 180,
        "recoveryDeadlineSeconds": 180,
        "jitterSeconds": 5,
        "settleSeconds": 5,
        "pauseSeconds": 5,
        "backlogEvents": 10,
        "querySamples": 20,
        "queryWarmup": 3,
        "scenarios": list(SCENARIOS),
        "interpretation": "Local simulated scenarios; deadlines are watchdogs, not performance SLAs. Offline model only.",
    }


def validate_policy(policy):
    expected = set(default_policy())
    if (
        set(policy) != expected
        or type(policy["schemaVersion"]) is not int
        or policy["schemaVersion"] != 1
    ):
        raise ValueError("Unknown baseline policy schema or keys")
    limits = {
        "repetitions": (1, 10),
        "publishIntervalSeconds": (0.5, 5),
        "pollIntervalSeconds": (0.2, 5),
        "observationDeadlineSeconds": (60, 300),
        "recoveryDeadlineSeconds": (60, 300),
        "jitterSeconds": (1, 10),
        "settleSeconds": (3, 30),
        "pauseSeconds": (1, 10),
        "backlogEvents": (2, 30),
        "querySamples": (10, 100),
        "queryWarmup": (0, 10),
    }
    for key, (low, high) in limits.items():
        value = policy[key]
        if (
            type(value) not in {int, float}
            or not math.isfinite(value)
            or not low <= value <= high
        ):
            raise ValueError("Invalid bounded policy field: " + key)
    for key in ("repetitions", "backlogEvents", "querySamples", "queryWarmup"):
        if type(policy[key]) is not int:
            raise ValueError("Expected integer policy field: " + key)
    cases = policy["scenarios"]
    if (
        not isinstance(cases, list)
        or not cases
        or len(set(cases)) != len(cases)
        or not set(cases) <= set(SCENARIOS)
    ):
        raise ValueError("Select unique known scenarios")
    return policy


def distribution(samples):
    if not samples:
        return None
    ordered = sorted(samples)
    return {
        "samples": len(ordered),
        **{
            key: round(ordered[math.ceil(len(ordered) * q) - 1], 3)
            for key, q in (("p50", 0.5), ("p95", 0.95), ("p99", 0.99))
        },
        "max": round(ordered[-1], 3),
    }


def summarize(trials):
    result = {}
    for name in SCENARIOS:
        rows = [r for r in trials if r["scenario"] == name]
        if not rows:
            continue
        metrics = defaultdict(list)
        for row in rows:
            if row["status"] == "PASSED":
                for key, value in row.get("metrics", {}).items():
                    if key.endswith("Ms") and type(value) in {float, int}:
                        metrics[key].append(value)
        result[name] = {
            "attempted": len(rows),
            "passed": sum(r["status"] == "PASSED" for r in rows),
            "failed": sum(r["status"] == "FAILED" for r in rows),
            "setupFailed": sum(r["status"] == "SETUP_FAILED" for r in rows),
            "successfulTrialLatencyMs": {
                key: distribution(values) for key, values in metrics.items()
            },
        }
    return result


def validate_build(report, project, commit):
    if (
        report.get("project") != project
        or report.get("commit") != commit
        or report.get("status") != "PASSED_SELECTED_GROUPS"
        or report.get("groups") != ["build"]
        or not any(
            s.get("name") == "images" and s.get("exitCode") == 0
            for s in report.get("steps", [])
        )
    ):
        raise ValueError(
            "Require a successful build-only report for this exact project and commit"
        )


class ApiError(RuntimeError):
    def __init__(self, status, code):
        self.status, self.code = status, code
        super().__init__(f"HTTP {status}")


class Api:
    def __init__(self, target):
        self.target = target
        self.base = "https://localhost:" + target.values["MS_HTTPS_PORT"] + "/api/v1"
        self.tls = ssl.create_default_context(cafile=target.bundle / "pki/edge/ca.pem")
        self.token = None
        self.login_at = 0

    def call(self, path, body=None, *, key=None, expected=(200,), method=None):
        headers = {
            "Content-Type": "application/json",
            "X-Correlation-Id": uuid.uuid4().hex,
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        if body is not None:
            headers["Idempotency-Key"] = key or uuid.uuid4().hex
        request = Request(
            self.base + path,
            headers=headers,
            method=method,
            data=None if body is None else json.dumps(body).encode(),
        )
        try:
            response = urlopen(request, context=self.tls, timeout=15)
        except HTTPError as error:
            response = error
        with response:
            value = json.load(response)
            if response.status not in expected:
                raise ApiError(response.status, value.get("code", "UNKNOWN"))
            return value.get("data", value)

    def login(self):
        password = (self.target.bundle / "secrets/demo-admin-password").read_text(
            encoding="utf-8"
        )
        self.token = self.call(
            "/auth/login", {"loginName": "supervisor", "password": password}
        )["accessToken"]
        self.login_at = time.monotonic()

    def logout(self):
        if self.token:
            try:
                self.call("/auth/logout", {})
            finally:
                self.token = None


class Publisher:
    """One session and independently sequenced event streams per owned virtual device."""

    def __init__(self, api, device, port):
        self.api, self.device, self.port = api, device, port
        self.id = device["deviceId"]
        self.session = uuid.uuid4().hex
        self.sequence = defaultdict(int)
        self.lock = threading.RLock()
        self.connection = None
        self.expires = 0
        self.packet_id = 0
        self.paused = False
        self.video = "PRESENT"
        self.sent = 0

    def connect(self):
        with self.lock:
            result = self.api.call(
                "/device-sessions",
                {
                    "deviceId": self.id,
                    "sessionId": self.session,
                    "secret": self.device["deviceSecret"],
                },
            )
            self.close()
            raw = socket.create_connection(("localhost", self.port), timeout=5)
            self.connection = self.api.tls.wrap_socket(raw, server_hostname="localhost")
            self.connection.settimeout(5)
            body = (
                encoded("MQTT")
                + bytes([4, 194])
                + struct.pack("!H", 0)
                + encoded(self.id)
            )
            body += encoded(self.id) + encoded(result["sessionToken"])
            self.connection.sendall(packet(0x10, body))
            kind, ack = receive(self.connection)
            if kind != 0x20 or ack != b"\x00\x00":
                raise RuntimeError("MQTT session rejected")
            self.expires = datetime.fromisoformat(result["expiresAt"]).timestamp()

    def close(self):
        with self.lock:
            if self.connection:
                self.connection.close()
                self.connection = None

    def envelope(self, kind, stream, payload):
        self.sequence[stream] += 1
        return {
            "eventId": str(uuid.uuid4()),
            "schemaVersion": 1,
            "deviceId": self.id,
            "sessionId": self.session,
            "eventType": kind,
            "streamKey": stream,
            "sequence": self.sequence[stream],
            "occurredAt": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "payload": payload,
        }

    def send(self, event):
        with self.lock:
            if self.connection is None or time.time() > self.expires - 60:
                self.connect()
            self.packet_id = self.packet_id % 65535 + 1
            topic = f"capyiot/v1/devices/{self.id}/sessions/{self.session}/events"
            self.connection.sendall(
                packet(
                    0x32,
                    encoded(topic)
                    + struct.pack("!H", self.packet_id)
                    + json.dumps(event).encode(),
                )
            )
            kind, ack = receive(self.connection)
            if kind != 0x40 or ack != struct.pack("!H", self.packet_id):
                raise RuntimeError("Publisher acknowledgement missing")
            self.sent += 1
            return event["eventId"]

    def status(self, observation, value, *, resource="DEVICE", key="device"):
        with self.lock:
            event = self.envelope(
                "STATUS_OBSERVATION",
                f"STATUS/{resource}/{key}/{observation}",
                {
                    "resourceType": resource,
                    "resourceKey": key,
                    "observationType": observation,
                    "value": value,
                    "quality": "GOOD",
                },
            )
            self.send(event)
            return event

    def fault(self, code, related=None):
        with self.lock:
            payload = {
                "resourceType": "DEVICE",
                "resourceKey": "device",
                "faultCode": code,
            }
            if related:
                payload.update(
                    relatedFaultEventId=related,
                    recoveryEvidence="baseline controlled restoration",
                )
            event = self.envelope(
                "DEVICE_RECOVERED" if related else "DEVICE_FAULT",
                "EVENT/DEVICE/device",
                payload,
            )
            self.send(event)
            return event["eventId"]

    def healthy(self):
        with self.lock:
            if self.paused:
                return
            self.send(self.envelope("HEARTBEAT", "HEARTBEAT", {"bootId": self.session}))
            self.status("OPERATING_MODE", "NORMAL")
            if self.device["deviceType"] == "IPC":
                self.status("VIDEO_SIGNAL", self.video)
            if self.device["deviceType"] == "NVR":
                for n in (1, 2):
                    self.status(
                        "RECORDING_STATUS",
                        "RECORDING",
                        resource="VIDEO_CHANNEL",
                        key=f"channel:{n}",
                    )


class Baseline:
    def __init__(self, target, devices, policy, folder, clock=time.monotonic):
        self.target, self.policy, self.folder, self.clock = (
            target,
            policy,
            folder,
            clock,
        )
        self.api = Api(target)
        self.publishers = [
            Publisher(self.api, d, int(target.values["MS_MQTT_PORT"])) for d in devices
        ]
        self.ids = {p.id for p in self.publishers}
        self.ipcs = [p for p in self.publishers if p.device["deviceType"] == "IPC"]
        self.switch = next(
            p for p in self.publishers if p.device["deviceType"] == "SWITCH"
        )
        if len(self.ipcs) != 2 or len(self.publishers) != 4:
            raise ValueError(
                "Baseline requires exactly two IPCs, one switch and one NVR"
            )
        if any(p.device.get("upstreamDeviceId") != self.switch.id for p in self.ipcs):
            raise ValueError("Expected a provisioned common-upstream topology")
        self.stop = threading.Event()
        self.publisher_failure = None
        self.thread = None
        self.started = clock()
        self.timeline = None
        self.resume = set()
        self.current = None
        self.report = {
            "schemaVersion": 1,
            "status": "RUNNING",
            "project": target.project,
            "plannedTrials": len(policy["scenarios"]) * policy["repetitions"],
            "sourceCommit": run(["git", "rev-parse", "HEAD"]).decode().strip(),
            "runnerSha256": sha(Path(__file__)),
            "trials": [],
            "modelMode": "OFFLINE_FIXTURE",
            "realModelCalls": 0,
            "physicalDeviceFaultsTested": False,
            "latencyScope": "host monotonic trigger/publish to successful API observation; includes polling and request overhead",
            "startedAt": datetime.now(UTC).isoformat(),
        }

    def record(self, kind, **data):
        row = {
            "kind": kind,
            "elapsedSeconds": round(self.clock() - self.started, 6),
            "at": datetime.now(UTC).isoformat(),
            **data,
        }
        if self.timeline:
            self.timeline.write(json.dumps(row, ensure_ascii=False) + "\n")
            self.timeline.flush()
        return row

    def wait(self, read, label, *, recovery=False):
        limit = self.policy[
            "recoveryDeadlineSeconds" if recovery else "observationDeadlineSeconds"
        ]
        deadline = self.clock() + limit
        while self.clock() < deadline:
            if self.publisher_failure:
                raise RuntimeError(
                    "Controlled publisher failed: " + self.publisher_failure
                )
            try:
                result = read()
                if result:
                    self.record("observed", label=label)
                    return result
            except (ApiError, URLError, TimeoutError) as error:
                if isinstance(error, ApiError) and error.status < 500:
                    raise
                self.record(
                    "probe_unavailable", label=label, category=type(error).__name__
                )
            self.stop.wait(self.policy["pollIntervalSeconds"])
        self.record("observation_timeout", label=label, deadlineSeconds=limit)
        raise TimeoutError(label)

    def anomalies(self):
        result = self.api.call("/anomalies?status=ACTIVE&size=100")
        if result["total"] > 100:
            raise RuntimeError(
                "Fixture anomaly count exceeds complete observation page"
            )
        return [row for row in result["items"] if row.get("deviceId") in self.ids]

    def states(self):
        return {p.id: self.api.call("/devices/" + p.id) for p in self.publishers}

    def reset(self):
        for p in self.publishers:
            with p.lock:
                p.paused, p.video = False, "PRESENT"
        self.wait(
            lambda: not self.anomalies(),
            "all injected anomalies recovered",
            recovery=True,
        )
        self.wait(
            lambda: all(
                row.get("connectivityStatus") == "ONLINE"
                for row in self.states().values()
            ),
            "all fixture devices online",
            recovery=True,
        )
        self.stop.wait(self.policy["settleSeconds"])
        if self.anomalies():
            raise AssertionError("Unhealthy fixture after settling")

    def publish_loop(self):
        while not self.stop.is_set():
            started = self.clock()
            try:
                for publisher in self.publishers:
                    publisher.healthy()
            except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
                self.publisher_failure = type(error).__name__
                return
            self.stop.wait(
                max(0, self.policy["publishIntervalSeconds"] - (self.clock() - started))
            )

    def receipts(self, ids):
        for value in ids:
            if str(uuid.UUID(value)) != value:
                raise ValueError("Use canonical generated event IDs")
        clause = ",".join("'" + v + "'" for v in ids)
        raw = self.target.sql(
            "SELECT event_id,processing_status FROM device_db.device_event_receipt WHERE event_id IN ("
            + clause
            + ")"
        )
        rows = [line.split("\t") for line in raw.strip().splitlines() if line]
        if len(rows) != len({row[0] for row in rows}):
            raise AssertionError("One event has multiple processing receipts")
        return dict(rows)

    def container_action(self, action, service):
        if service not in {"device-ingestion", "device-service"} or action not in {
            "pause",
            "unpause",
            "restart",
        }:
            raise ValueError("Container action is not part of this baseline")
        owned = [c for c in containers(self.target.project) if c["service"] == service]
        if len(owned) != 1:
            raise ValueError("Expected exactly one project-owned service")
        if action == "pause":
            self.resume.add(owned[0]["id"])
        run(["docker", action, owned[0]["id"]])
        if action == "unpause":
            self.resume.discard(owned[0]["id"])
        self.record("container_action", action=action, service=service)

    def offline(self, publishers):
        for p in publishers:
            with p.lock:
                p.paused = True
        began = self.clock()
        expected = {p.id for p in publishers}
        self.record(
            "fault_injected", fault="heartbeat_suspension", deviceIds=sorted(expected)
        )

        def found():
            rows = self.anomalies()
            lost = {
                r["deviceId"]
                for r in rows
                if r["anomalyType"] == "DEVICE_CONNECTION_LOST"
            }
            if lost - expected:
                raise AssertionError("Unexpected fixture device marked offline")
            return rows if expected <= lost else None

        rows = self.wait(found, "expected offline devices visible")
        return began, rows

    def camera_offline(self):
        began, rows = self.offline(self.ipcs[:1])
        self.current["metrics"]["faultToAnomalyVisibleMs"] = (
            self.clock() - began
        ) * 1000
        assert (
            len([r for r in rows if r["anomalyType"] == "DEVICE_CONNECTION_LOST"]) == 1
        )
        self.current["checks"]["unaffectedDevicesRemainOnline"] = True

    def video_loss(self):
        ipc = self.ipcs[0]
        began = self.clock()
        with ipc.lock:
            ipc.video = "LOST"
            event = ipc.status("VIDEO_SIGNAL", "LOST")
        self.record(
            "fault_injected",
            fault="simulated_video_signal_loss",
            eventId=event["eventId"],
            deviceIds=[ipc.id],
        )
        rows = self.wait(
            lambda: [
                r
                for r in self.anomalies()
                if r["deviceId"] == ipc.id and r["anomalyType"] == "CAMERA_NO_VIDEO"
            ],
            "online video anomaly visible",
        )
        assert len(rows) == 1
        assert self.api.call("/devices/" + ipc.id)["connectivityStatus"] == "ONLINE"
        self.current["metrics"]["injectedObservationToAnomalyVisibleMs"] = (
            self.clock() - began
        ) * 1000
        self.current["checks"]["onlineDoesNotMeanVideoHealthy"] = True
        return rows[0]

    def upstream(self):
        began = self.clock()
        fault_id = self.switch.fault("SWITCH_DEVICE_ERROR")
        try:
            _, _rows = self.offline(self.ipcs)
            self.current["metrics"]["faultToAnomalyVisibleMs"] = (
                self.clock() - began
            ) * 1000
            expected = {p.id for p in self.ipcs} | {self.switch.id}

            def correlated():
                issues = self.api.call("/issues?stage=ACTIVE&size=100")["items"]
                for row in issues:
                    if (
                        row["sourceType"] == "incident"
                        and {d["deviceId"] for d in row["devices"]} == expected
                    ):
                        detail = self.api.call("/issues/" + row["issueKey"])["detail"]
                        active_ids = {r["anomalyId"] for r in self.anomalies()}
                        linked = {r["anomalyId"] for r in detail["anomalyLinks"]}
                        if len(linked & active_ids) == 3:
                            assert detail["rootCauseStatus"] != "CONFIRMED"
                            return row
                return None

            issue = self.wait(correlated, "exact expected topology group")
            self.current["metrics"].update(
                faultToAssociationVisibleMs=(self.clock() - began) * 1000,
                groupedAnomalies=3,
                resultingIssues=1,
            )
            self.current["checks"].update(
                correctAssociation=True, rootCauseRemainsUnconfirmed=True
            )
            self.record(
                "association", issueId=issue["sourceId"], deviceIds=sorted(expected)
            )
        finally:
            self.switch.fault("SWITCH_DEVICE_ERROR", fault_id)

    def independent(self):
        began, rows = self.offline(self.ipcs)
        self.current["metrics"]["faultToAnomalyVisibleMs"] = (
            self.clock() - began
        ) * 1000
        active_ids = {r["anomalyId"] for r in rows}
        self.stop.wait(self.policy["settleSeconds"])
        issues = self.api.call("/issues?stage=ACTIVE&size=100")["items"]
        for row in issues:
            if row["sourceType"] == "incident":
                detail = self.api.call("/issues/" + row["issueKey"])["detail"]
                assert not active_ids.intersection(
                    r["anomalyId"] for r in detail["anomalyLinks"]
                )
        self.current["checks"]["independentFaultsNotMerged"] = True

    def jitter(self):
        ipc = self.ipcs[0]
        with ipc.lock:
            ipc.paused = True
        self.record("fault_injected", fault="short_heartbeat_gap", deviceIds=[ipc.id])
        self.stop.wait(self.policy["jitterSeconds"])
        assert not self.anomalies()
        with ipc.lock:
            ipc.paused = False
            fresh = ipc.status("OPERATING_MODE", "NORMAL")
        self.wait(
            lambda: (
                self.receipts([fresh["eventId"]]).get(fresh["eventId"]) == "APPLIED"
            ),
            "fresh event applied",
        )
        with ipc.lock:
            ipc.send(fresh)
            stale = {
                **fresh,
                "eventId": str(uuid.uuid4()),
                "sequence": fresh["sequence"] - 1,
                "payload": {**fresh["payload"], "value": "LOW_POWER"},
            }
            ipc.send(stale)
            ids = [fresh["eventId"], stale["eventId"]]
        statuses = self.wait(
            lambda: self.receipts(ids) if len(self.receipts(ids)) == 2 else None,
            "duplicate and reordered event receipts",
        )
        assert statuses[fresh["eventId"]] == "APPLIED"
        assert statuses[stale["eventId"]] == "IGNORED_STALE"
        with ipc.lock:
            ipc.close()
            ipc.session, ipc.sequence = uuid.uuid4().hex, defaultdict(int)
            ipc.connect()
            ipc.healthy()
        self.wait(
            lambda: self.api.call("/devices/" + ipc.id)["operatingMode"] == "NORMAL",
            "new session remains normal",
        )
        assert not self.anomalies()
        self.current["checks"].update(
            noFalseOfflineOnShortGap=True,
            duplicateAppliedOnce=True,
            staleStateRejected=True,
            reconnectRecovered=True,
        )

    def dispatch(self):
        anomaly = self.video_loss()
        issues = self.api.call("/issues?stage=ACTIVE&size=100")["items"]
        issue = next(
            r
            for r in issues
            if r["sourceType"] == "anomaly" and r["sourceId"] == anomaly["anomalyId"]
        )
        detail = self.api.call("/issues/" + issue["issueKey"])
        before = self.api.call("/workorders?size=20")["total"]
        payload = {
            "issueKey": issue["issueKey"],
            "expectedVersion": detail["version"],
            "reason": "隔离基线：视频异常派修一致性",
            "order": {
                "sourceType": "MANUAL",
                "incidentId": None,
                "title": "BASELINE 视频异常维修",
                "description": "模拟状态观测故障，非现场维修",
                "priority": issue["priority"],
                "workCategory": "视频维修",
                "expectedResult": "取流恢复后独立验收",
                "deviceItems": [
                    {
                        "deviceId": self.ipcs[0].id,
                        "deviceRole": "MAIN",
                        "issueDescription": "核查视频信号",
                    }
                ],
            },
        }
        key = uuid.uuid4().hex
        began = self.clock()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(
                    lambda _: self.api.call(
                        "/workorder-requests/from-issue", payload, key=key
                    ),
                    range(2),
                )
            )
        replay = self.api.call("/workorder-requests/from-issue", payload, key=key)
        assert len({str(r["workOrderId"]) for r in [*results, replay]}) == 1
        assert self.api.call("/workorders?size=20")["total"] == before + 1
        incident_id = replay["incidentId"]
        check = self.api.call("/incidents/" + incident_id + "/closure-check")
        assert not check["eligible"]
        self.api.call(
            "/incidents/" + incident_id + "/close",
            {
                "reason": "隔离基线：应拒绝活动故障关闭",
                "resolvedDisposition": "负向校验",
                "expectedVersion": check["incidentVersion"],
            },
            expected=(409,),
        )
        self.current["metrics"]["concurrentDispatchAndReceiptMs"] = (
            self.clock() - began
        ) * 1000
        self.current["checks"].update(
            oneOrderAcrossConcurrentAndReplayedRequests=True,
            activeFaultCloseRejected=True,
        )
        self.record(
            "dispatch_receipt",
            workOrderId=replay["workOrderId"],
            incidentId=incident_id,
        )

    def pipeline(self):
        ipc = self.ipcs[0]
        self.container_action("pause", "device-ingestion")
        ids = []
        try:
            for _ in range(self.policy["backlogEvents"]):
                ids.append(ipc.status("OPERATING_MODE", "NORMAL")["eventId"])
            self.stop.wait(self.policy["pauseSeconds"])
        finally:
            began = self.clock()
            self.container_action("unpause", "device-ingestion")
        self.wait(
            lambda: (
                len(self.receipts(ids)) == len(ids)
                and all(v == "APPLIED" for v in self.receipts(ids).values())
            ),
            "paused ingress backlog fully applied",
            recovery=True,
        )
        self.current["metrics"]["ingestionResumeToBacklogAppliedMs"] = (
            self.clock() - began
        ) * 1000
        self.current["metrics"]["backlogEvents"] = len(ids)
        began = self.clock()
        self.container_action("restart", "device-service")
        self.wait(
            lambda: all(
                r.get("connectivityStatus") == "ONLINE" for r in self.states().values()
            ),
            "device service restarted with current observations",
            recovery=True,
        )
        self.current["metrics"]["deviceRestartToCurrentStateMs"] = (
            self.clock() - began
        ) * 1000
        assert not self.anomalies()
        self.current["checks"].update(
            backlogComplete=True, restartDoesNotInventOffline=True
        )

    def query_samples(self):
        result = {}
        for path in (
            "/devices?page=1&size=20",
            "/issues?stage=ACTIVE&size=20",
            "/workorders?page=1&size=20",
        ):
            samples = []
            for _ in range(self.policy["queryWarmup"]):
                self.api.call(path)
            for _ in range(self.policy["querySamples"]):
                began = self.clock()
                try:
                    self.api.call(path)
                    samples.append({"ms": (self.clock() - began) * 1000, "ok": True})
                except (ApiError, URLError, TimeoutError):
                    samples.append({"ms": (self.clock() - began) * 1000, "ok": False})
            result[path] = {
                "requests": len(samples),
                "concurrency": 1,
                "warmupRequests": self.policy["queryWarmup"],
                "errors": sum(not r["ok"] for r in samples),
                "successfulLatencyMs": distribution(
                    [r["ms"] for r in samples if r["ok"]]
                ),
                "samples": samples,
            }
        return result

    def execute(self):
        self.folder.mkdir(parents=True, exist_ok=False)
        write_json(self.folder / "policy.json", self.policy)
        write_json(self.folder / "report.json", self.report)
        owned = containers(self.target.project)
        if not set(APPS) <= {c["service"] for c in owned if c["running"]}:
            self.report["status"] = "SETUP_FAILED"
            write_json(self.folder / "report.json", self.report)
            raise ValueError(
                "Selected target must have all seven candidate applications running"
            )
        frozen_images = candidate_images(self.target)
        if any(
            c["service"] in frozen_images and c["image"] != frozen_images[c["service"]]
            for c in owned
        ):
            raise ValueError(
                "Running application differs from the frozen candidate image"
            )
        inspected = json.loads(run(["docker", "inspect", *[c["id"] for c in owned]]))
        self.report["environment"] = {
            "images": [{"service": c["service"], "imageId": c["image"]} for c in owned],
            "devices": [
                {
                    k: p.device.get(k)
                    for k in ("deviceId", "deviceType", "upstreamDeviceId")
                }
                for p in self.publishers
            ],
            "resources": [
                {
                    "service": c["Config"]["Labels"].get("com.docker.compose.service"),
                    "memoryLimitBytes": c["HostConfig"]["Memory"],
                    "nanoCpus": c["HostConfig"]["NanoCpus"],
                }
                for c in inspected
            ],
            "frozenImages": frozen_images,
            "configuredWindows": {
                "heartbeatTimeoutSeconds": 45,
                "deviceSweepMs": 5000,
                "correlationWindowSeconds": 120,
                "faultHealthObservationSeconds": 120,
                "scope": "current source defaults; any explicitly set override is recorded below",
            },
            "windowOverrides": [
                {
                    "service": c["Config"]["Labels"].get("com.docker.compose.service"),
                    "settings": [
                        e
                        for e in c["Config"]["Env"]
                        if e.split("=", 1)[0]
                        in {
                            "CAPYIOT_DEVICE_RUNTIME_HEARTBEAT_TIMEOUT_SECONDS",
                            "CAPYIOT_DEVICE_RUNTIME_SWEEP_MS",
                            "CAPYIOT_FAULTS_CORRELATION_WINDOW_SECONDS",
                            "CAPYIOT_FAULTS_HEALTH_OBSERVATION_SECONDS",
                        }
                    ],
                }
                for c in inspected
            ],
            "docker": json.loads(run(["docker", "info", "--format", "{{json .}}"])),
        }
        self.report["environment"]["docker"] = {
            k: self.report["environment"]["docker"].get(k)
            for k in ("NCPU", "MemTotal", "ServerVersion", "KernelVersion")
        }
        handlers = dict(
            zip(
                SCENARIOS,
                (
                    self.camera_offline,
                    self.video_loss,
                    self.upstream,
                    self.independent,
                    self.jitter,
                    self.dispatch,
                    self.pipeline,
                ),
            )
        )
        try:
            self.api.login()
            for p in self.publishers:
                p.connect()
                p.healthy()
            self.thread = threading.Thread(target=self.publish_loop, daemon=True)
            self.thread.start()
            for name in self.policy["scenarios"]:
                for repetition in range(1, self.policy["repetitions"] + 1):
                    row = {
                        "scenario": name,
                        "repetition": repetition,
                        "status": "SETUP_FAILED",
                        "metrics": {},
                        "checks": {},
                    }
                    self.current = row
                    self.report["trials"].append(row)
                    print(f"Baseline {name} repetition {repetition}", flush=True)
                    with (self.folder / f"{name}-{repetition}.jsonl").open(
                        "x", encoding="utf-8"
                    ) as timeline:
                        self.timeline = timeline
                        try:
                            if time.monotonic() - self.api.login_at > 300:
                                self.api.login()
                            self.reset()
                            row["status"] = "FAILED"
                            self.record(
                                "trial_started", scenario=name, repetition=repetition
                            )
                            began = self.clock()
                            handlers[name]()
                            for p in self.publishers:
                                with p.lock:
                                    p.paused, p.video = False, "PRESENT"
                            restored = self.clock()
                            self.reset()
                            row["metrics"]["restorationToSettledHealthyMs"] = (
                                self.clock() - restored
                            ) * 1000
                            row["elapsedMs"] = (self.clock() - began) * 1000
                            row["status"] = "PASSED"
                        except (
                            AssertionError,
                            OSError,
                            RuntimeError,
                            ValueError,
                            KeyError,
                            TypeError,
                        ) as error:
                            row["failureType"] = type(error).__name__
                            if isinstance(error, ApiError):
                                row["httpStatus"], row["errorCode"] = (
                                    error.status,
                                    error.code,
                                )
                            self.record("trial_failed", category=type(error).__name__)
                            # Retain failure, recover only our controlled injections, then continue.
                            try:
                                self.reset()
                            except (
                                AssertionError,
                                OSError,
                                RuntimeError,
                                ValueError,
                                KeyError,
                                TypeError,
                            ):
                                self.report["status"] = "BLOCKED_UNHEALTHY_FIXTURE"
                                return
                        finally:
                            self.timeline = None
                            self.report["summary"] = summarize(self.report["trials"])
                            write_json(self.folder / "report.json", self.report)
            self.report["queryBaseline"] = self.query_samples()
            self.report["status"] = (
                "PASSED_SCENARIOS"
                if all(r["status"] == "PASSED" for r in self.report["trials"])
                else "FAILED_SCENARIOS"
            )
        except Exception as error:
            self.report["status"] = (
                "FAILED_EXECUTION" if self.report["trials"] else "SETUP_FAILED"
            )
            self.report["failureType"] = type(error).__name__
            raise
        finally:
            for container in tuple(self.resume):
                try:
                    run(["docker", "unpause", container])
                except RuntimeError:
                    self.report["cleanupFailure"] = "OWNED_CONTAINER_UNPAUSE_FAILED"
            self.stop.set()
            if self.thread:
                self.thread.join(timeout=20)
            for p in self.publishers:
                p.close()
            try:
                self.api.logout()
            except (OSError, RuntimeError, ValueError):
                self.report["logoutUnavailable"] = True
            self.report["finishedAt"] = datetime.now(UTC).isoformat()
            self.report["publishedMessages"] = sum(p.sent for p in self.publishers)
            self.report["notAttemptedTrials"] = self.report["plannedTrials"] - len(
                self.report["trials"]
            )
            self.report["summary"] = summarize(self.report["trials"])
            write_json(self.folder / "report.json", self.report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-policy", type=Path)
    parser.add_argument("--project")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--devices", type=Path)
    parser.add_argument("--policy", type=Path)
    parser.add_argument("--build-report", type=Path)
    parser.add_argument("--provision", action="store_true")
    parser.add_argument("--report-dir", type=Path)
    args = parser.parse_args()
    if args.write_policy:
        path = private_path(args.write_policy)
        if path.exists():
            raise ValueError("Policy already exists")
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, default_policy())
        print("Created bounded policy; no runtime action taken")
        return
    if args.provision:
        if not all((args.project, args.env_file, args.report_dir)):
            parser.error(
                "Provisioning requires project, env-file and a fresh report-dir"
            )
        target = Target(
            args.project,
            ROOT / "compose.microservices.yml",
            args.env_file,
            verification=True,
        )
        target.preflight()
        if target.manifest["modelMode"] != "offline":
            raise ValueError("Provision only in an offline isolated target")
        folder = private_path(args.report_dir)
        folder.mkdir(parents=True, exist_ok=False)
        credential_file = folder / "provision.env"
        credential_file.write_text(
            "\n".join(
                key
                + "="
                + (target.bundle / "secrets" / key.lower().replace("_", "-"))
                .read_text(encoding="utf-8")
                .strip()
                for key in ("DEMO_ADMIN_PASSWORD", "DEMO_OPERATOR_PASSWORD")
            )
            + "\n",
            encoding="utf-8",
        )
        credential_file.chmod(0o600)
        run(
            [
                sys.executable,
                ROOT / "scripts/video_devices.py",
                "--base-url",
                "https://localhost:" + str(int(target.values["MS_HTTPS_PORT"])),
                "--ca-file",
                target.bundle / "pki/edge/ca.pem",
                "--env-file",
                credential_file,
                "--prefix",
                "VIDEO-BASELINE",
                "--output",
                target.bundle / "video-devices.json",
            ]
        )
        print("Provisioned baseline virtual devices; credentials remain local")
        return
    if not all(
        (
            args.project,
            args.env_file,
            args.devices,
            args.policy,
            args.report_dir,
            args.build_report,
        )
    ):
        parser.error(
            "Provide project, env-file, devices, policy, build-report and a fresh report-dir"
        )
    target = Target(
        args.project,
        ROOT / "compose.microservices.yml",
        args.env_file,
        verification=True,
    )
    target.preflight()
    if target.manifest["modelMode"] != "offline":
        raise ValueError("First fault baseline requires offline model mode")
    policy = validate_policy(
        json.loads(private_path(args.policy).read_text(encoding="utf-8"))
    )
    build_report = private_path(args.build_report)
    validate_build(
        json.loads(build_report.read_text(encoding="utf-8")),
        target.project,
        run(["git", "rev-parse", "HEAD"]).decode().strip(),
    )
    devices_path = private_path(args.devices)
    if devices_path.parent != target.bundle:
        raise ValueError("Device credentials must belong to this target bundle")
    runner = Baseline(
        target,
        json.loads(devices_path.read_text(encoding="utf-8")),
        policy,
        private_path(args.report_dir),
    )
    runner.report["buildReportSha256"] = sha(build_report)
    runner.execute()
    print("Baseline report: " + runner.report["status"])
    if runner.report["status"] != "PASSED_SCENARIOS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
