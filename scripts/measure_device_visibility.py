"""Short, opt-in video fleet benchmark, restricted to a private fresh verification stack.

Create per-IPC identities over the same public APIs used by the simulator. The
supervisor observer uses the public device list, not the publisher's PUBACK.
Poll timestamps are client-side upper bounds, including observer request time.
The SQL read after each run checks every publication and downstream receipt.
Registration and session acquisition are excluded from the measured interval.
"""

import argparse
import concurrent.futures
import http.client
import json
import math
import os
import re
import ssl
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from microservices_common import ROOT, Target, private_path, write_json


def millis(iso):
    if not iso:
        return None
    value = datetime.fromisoformat(iso)
    if value.tzinfo is None:
        raise ValueError("UTC offset required")
    return round(value.timestamp() * 1000)


def distribution(values):
    seq = sorted(values)
    return {
        "samples": len(seq),
        **{
            name: seq[math.ceil(p * len(seq)) - 1] if seq else None
            for p, name in ((0.5, "p50"), (0.95, "p95"), (1, "max"))
        },
    }


def private_json(path, data):
    tmp = path.with_suffix(".pending")
    with open(
        tmp, "w", encoding="utf8", opener=lambda p, flags: os.open(p, flags, 0o600)
    ) as f:
        json.dump(data, f)
    tmp.replace(path)


class Fleet:
    def __init__(self, target, folder):
        self.target, self.folder = target, folder
        self.ca = target.bundle / "pki/edge/ca.pem"
        self.tls = ssl.create_default_context(cafile=str(self.ca))
        self.local = threading.local()
        self.token = None
        self.login()

    def login(self):
        password = (
            (self.target.bundle / "secrets/demo-admin-password")
            .read_text("utf8")
            .strip()
        )
        self.token = self.api(
            "/auth/login", {"loginName": "supervisor", "password": password}
        )["accessToken"]

    def api(self, path, body=None, command=None, method=None):
        headers = {"Content-Type": "application/json"}
        if self.token and path not in ("/auth/login", "/device-sessions"):
            headers["Authorization"] = "Bearer " + self.token
        if command:
            headers["Idempotency-Key"] = "fleet-" + str(
                uuid.uuid5(uuid.NAMESPACE_URL, command)
            )
        data = None if body is None else json.dumps(body).encode()
        for trial in range(4):
            if getattr(self.local, "client", None) is None:
                self.local.client = http.client.HTTPSConnection(
                    "localhost",
                    int(self.target.values["MS_HTTPS_PORT"]),
                    context=self.tls,
                    timeout=20,
                )
            c = self.local.client
            try:
                c.request(
                    method or ("POST" if body else "GET"),
                    "/api/v1" + path,
                    data,
                    headers,
                )
                res = c.getresponse()
                buf = res.read()
                if 200 <= res.status < 300:
                    return json.loads(buf)["data"]
                if res.status == 429 and path == "/device-sessions":
                    time.sleep(61 - time.time() % 60)
                    continue
                if res.status not in (502, 503, 504):
                    raise RuntimeError(
                        f"Fleet API {path.split('?')[0]} returned HTTP {res.status}"
                    )
            except (http.client.HTTPException, OSError):
                c.close()
                self.local.client = None
                if trial == 3:
                    raise
            time.sleep(1 + trial)
        raise RuntimeError("Fleet API not ready or over quota")

    def prepare(self, count):
        folder = self.folder / "private"
        folder.mkdir(mode=0o700, exist_ok=True)
        areas = self.api("/areas?parkId=CAMPUS-A")
        code = "BENCH-FLEET"
        area = next((a for a in areas if a["areaCode"] == code), None)
        if not area:
            area = self.api(
                "/areas",
                {
                    "areaCode": code,
                    "name": "模拟负载楼",
                    "areaType": "BUILDING",
                    "parentAreaId": None,
                },
                code,
            )

        def register(idx):
            path = folder / f"unit-{idx}.json"
            if path.exists():
                unit = json.loads(path.read_text("utf8"))
            else:
                ident = ("SAMPLE-" if idx % 10 == 0 else "LOAD-") + f"{idx:04d}"
                entry = self.api(
                    "/devices",
                    {
                        "assetCode": "FLEET-" + ident,
                        "deviceType": "IPC",
                        "name": "模拟视频点位 " + ident,
                        "areaId": area["areaId"],
                        "capabilities": {},
                        "criticality": "NORMAL",
                    },
                    "add/" + ident,
                )
                unit = dict(
                    deviceId=entry["device"]["deviceId"],
                    version=entry["device"]["version"],
                    secret=entry["deviceSecret"],
                    sessionId=str(uuid.uuid4()),
                )
                if not unit["secret"]:
                    raise RuntimeError("Missing one-time test credential")
                private_json(path, unit)
            if not unit.get("ready"):
                self.api(
                    "/devices/" + unit["deviceId"],
                    {"assetStatus": "IN_SERVICE", "expectedVersion": unit["version"]},
                    "commission/" + unit["deviceId"],
                    "PATCH",
                )
                unit["ready"] = True
                private_json(path, unit)
            if (
                millis(unit.get("expiresAt")) is None
                or millis(unit["expiresAt"]) < time.time() * 1000 + 180000
            ):
                result = self.api(
                    "/device-sessions",
                    {k: unit[k] for k in ("deviceId", "sessionId", "secret")},
                )
                unit.update(
                    sessionToken=result["sessionToken"], expiresAt=result["expiresAt"]
                )
                private_json(path, unit)
            return {k: unit[k] for k in ("deviceId", "sessionId", "sessionToken")}

        credentials = []
        with concurrent.futures.ThreadPoolExecutor(6) as pool:
            for i in range(0, count, 20):
                credentials.extend(
                    pool.map(register, range(i + 1, min(count, i + 20) + 1))
                )
                private_json(folder / "sessions.json", credentials)
                print("Fleet ready:", len(credentials), flush=True)

    def observe(self, stop, samples, mode):
        seen = set()
        while not stop.is_set():
            before = time.monotonic()
            uri = (
                "/devices?keyword=FLEET-SAMPLE-&size=100"
                if mode == "devices"
                else "/anomalies?anomalyType=CAMERA_NO_VIDEO&size=100"
            )
            result = self.api(uri)
            now = time.time_ns() // 1000000
            changes = []
            for row in result["items"]:
                at = (
                    row.get("lastBusinessDataReceivedAt")
                    if mode == "devices"
                    else row.get("firstObservedAt")
                )
                if at:
                    key = row["deviceId"], millis(at)
                    if key not in seen:
                        changes.append(key)
                        seen.add(key)
            samples.append(
                dict(
                    atMs=now,
                    changes=changes,
                    durationMs=round(1000 * (time.monotonic() - before)),
                )
            )
            stop.wait(
                max(
                    0,
                    (0.1 if mode == "devices" else 0.25) - (time.monotonic() - before),
                )
            )


def read_receipts(target, ids):
    # Never interpolate externally supplied text into SQL.
    allowed = ",".join("'" + str(uuid.UUID(key)) + "'" for key in ids)
    rows = target.sql(f"""
      SET time_zone='+00:00';
      SELECT d.event_id,d.device_id,d.processing_status,ROUND(UNIX_TIMESTAMP(d.received_at)*1000),
             ROUND(UNIX_TIMESTAMP(o.created_at)*1000),ROUND(UNIX_TIMESTAMP(i.processed_at)*1000),
             o.status,d.sequence_no,ROUND(UNIX_TIMESTAMP(o.sent_at)*1000)
      FROM device_db.device_event d
      LEFT JOIN device_db.outbox_event o ON o.aggregate_id=d.device_id
       AND o.event_type='DeviceObservationAccepted'
       AND JSON_UNQUOTE(JSON_EXTRACT(o.payload_json,'$.body.eventId'))=d.event_id
      LEFT JOIN alarm_db.inbox_event i ON i.event_id=o.event_id AND i.consumer_group='fault-observation-v1'
      WHERE d.event_id IN ({allowed})
    """)
    receipts = {}
    for line in rows.splitlines():
        event, dev, state, at, created, processed, outbox, seq, sent_at = line.split("\t")
        if event in receipts:
            raise ValueError("Duplicate downstream observation")
        receipts[event] = dict(
            device=dev,
            state=state,
            at=int(at),
            sequence=int(seq),
            outbox=outbox,
            created=None if created == "NULL" else int(created),
            sentAtMs=None if sent_at == "NULL" else int(sent_at),
            processed=None if processed == "NULL" else int(processed),
        )
    return receipts


def evaluate(sent, receipts, selected, samples, faults):
    visible = {
        (dev, at): poll["atMs"] for poll in samples for dev, at in poll["changes"]
    }
    alerts = {(dev, at): poll["atMs"] for poll in faults for dev, at in poll["changes"]}
    eligible = [s for s in sent if s["kind"] == "normal"]
    delays, alarm_delays, dispatch, stored, finished = [], [], [], [], []
    relay, downstream = [], []
    invalid, matches = [], []
    for row in sent:
        key = row["eventId"]
        data = receipts.get(key)
        applied = row["kind"] != "stale"
        if (
            row["status"] != "ACKED"
            or not data
            or data["device"] != row["deviceId"]
            or data["sequence"] != row["sequence"]
            or data["state"] != ("APPLIED" if applied else "IGNORED_STALE")
            or (not applied and data["created"] is not None)
        ):
            invalid.append(key)
            continue
        # An API sample can be valid while the relay or rule engine is behind.
        # Keep that observation, but still fail delivery verification on timeout.
        if applied and (
            data["processed"] is None
            or data["created"] is None
            or data["outbox"] != "SENT"
        ):
            invalid.append(key)
        if row["kind"] != "normal":
            continue
        start = millis(row["sentAt"])
        dispatch.append(start - millis(row["plannedAt"]))
        if data["created"] is not None:
            stored.append(data["created"] - data["at"])
            if data.get("sentAtMs") is not None:
                relay.append(data["sentAtMs"] - data["created"])
            if data["processed"] is not None:
                downstream.append(data["processed"] - data["created"])
        if data["processed"] is not None:
            finished.append(data["processed"] - data["at"])
        if data["device"] in selected:
            seen = visible.get((data["device"], data["at"]))
            if seen is not None:
                delays.append(seen - start)
                matches.append(dict(eventId=key, seenMs=seen, latencyMs=seen - start))
        if row.get("value") == "LOST":
            found = alerts.get((data["device"], millis(row["occurredAt"])))
            if found is not None:
                alarm_delays.append(found - start)
    expected = sum(row["deviceId"] in selected for row in eligible)
    return dict(
        normal=len(eligible),
        publications=len(sent),
        expectedSamples=expected,
        invalid=invalid,
        missingSamples=expected - len(delays),
        alarmsExpected=sum(row.get("value") == "LOST" for row in eligible),
        alarmVisibleMs=distribution(alarm_delays),
        deviceVisibleMs=distribution(delays),
        pollingHttpMs=distribution([r["durationMs"] for r in samples]),
        publisherDriftMs=distribution(dispatch),
        ingressToOutboxInsertMs=distribution(stored),
        # SENT is recorded *after* the broker ack. The subscriber may already
        # have consumed the message then, so never subtract SENT from Inbox.
        outboxInsertToSentMs=distribution(relay),
        outboxInsertToInboxMs=distribution(downstream),
        ingressToInboxInsertMs=distribution(finished),
        matches=matches,
    )


def audit_run(fleet, args):
    path = fleet.folder / args.run
    path.mkdir()
    credentials = fleet.folder / "private/sessions.json"
    devices = json.loads(credentials.read_text("utf8"))[: args.devices]
    if len(devices) != args.devices:
        raise ValueError("Complete fleet preparation first")
    selected = {d["deviceId"] for d in devices[9::10]}
    cmd = [
        sys.executable,
        ROOT / "scripts/replay_device_ingress.py",
        "--sessions",
        credentials,
        "--output",
        path / "sent.jsonl",
        "--ca",
        fleet.ca,
        "--host",
        "127.0.0.1",
        "--server-name",
        "emqx",
        "--port",
        fleet.target.values["MS_MQTT_PORT"],
    ]
    for key in (
        "interval",
        "run",
        "rounds",
        "devices",
        "sequence_base",
        "burst_size",
        "failure_every",
        "duplicate_every",
        "stale_every",
        "reconnect_every",
    ):
        cmd += ["--" + key.replace("_", "-"), str(getattr(args, key))]
    stop = threading.Event()
    samples, alarms = [], []
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        watchers = [pool.submit(fleet.observe, stop, samples, "devices")]
        if args.failure_every:
            watchers.append(pool.submit(fleet.observe, stop, alarms, "alarms"))
        try:
            status = subprocess.run(cmd, check=False, timeout=240)
            sent = [
                json.loads(r)
                for r in (path / "sent.jsonl").read_text("utf8").splitlines()
            ]
            if not sent:
                raise RuntimeError("No publications recorded")
            publish_done = time.monotonic()
            deadline = publish_done + 60
            drain = []
            ids = {row["eventId"] for row in sent}
            while True:
                receipts = read_receipts(fleet.target, ids)
                result = evaluate(sent, receipts, selected, samples, alarms)
                drain.append(
                    dict(
                        afterPublishMs=round((time.monotonic() - publish_done) * 1000),
                        missingEvents=len(ids - receipts.keys()),
                        pendingOutbox=sum(
                            r["outbox"] != "SENT"
                            for r in receipts.values() if r["state"] == "APPLIED"
                        ),
                        pendingInbox=sum(
                            r["processed"] is None
                            for r in receipts.values() if r["state"] == "APPLIED"
                        ),
                        missingSamples=result["missingSamples"],
                    )
                )
                if (
                    not result["invalid"]
                    and not result["missingSamples"]
                    and result["alarmsExpected"] == result["alarmVisibleMs"]["samples"]
                ):
                    break
                if time.monotonic() > deadline or status.returncode:
                    break
                time.sleep(1)
        finally:
            stop.set()
            write_json(path / "observations.json", dict(state=samples, alarms=alarms))
        for watcher in watchers:
            watcher.result()
    result["publicationExitCode"] = status.returncode
    write_json(path / "drain.json", drain)
    result["schedule"] = list(map(str, cmd[14:]))
    write_json(path / "receipts.json", receipts)
    write_json(path / "results.json", result)
    print(
        {k: v for k, v in result.items() if k not in ("matches", "invalid")}, flush=True
    )
    if (
        status.returncode
        or result["invalid"]
        or len([s for s in sent if s["kind"] == "normal"]) != args.devices * args.rounds
    ):
        raise RuntimeError("Missing, unexpected or unacknowledged deliveries")
    if (
        result["missingSamples"]
        or result["alarmsExpected"] != result["alarmVisibleMs"]["samples"]
    ):
        raise RuntimeError(
            "Incomplete visibility sample; do not report a success-only percentile"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", required=True, type=Path)
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--devices", required=True, type=int)
    parser.add_argument("--interval", type=float, default=10)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--sequence-base", type=int, default=0)
    parser.add_argument("--burst-size", type=int, default=1)
    for kind in ("duplicate", "stale", "reconnect", "failure"):
        parser.add_argument("--" + kind + "-every", type=int, default=0)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--prepare", action="store_true")
    action.add_argument("--run")
    args = parser.parse_args()
    if (
        not 10 <= args.devices <= 1000
        or args.run
        and not re.fullmatch("[a-zA-Z0-9_-]+", args.run)
    ):
        parser.error("Use 10-1000 devices and a new run name")
    target = Target(
        args.project,
        ROOT / "compose.microservices.yml",
        args.env_file,
        verification=True,
    )
    target.preflight()
    folder = private_path(args.directory)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    marker = folder / "target"
    if not marker.exists():
        with marker.open("x", encoding="utf8") as f:
            f.write(target.project)
    if marker.read_text("utf8") != target.project:
        raise ValueError("Do not mix verification projects")
    fleet = Fleet(target, folder)
    if args.prepare:
        fleet.prepare(args.devices)
    else:
        audit_run(fleet, args)


if __name__ == "__main__":
    main()
