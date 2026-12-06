"""Read-only timing reconciliation for one normal real-camera observation window.

Uses the selected isolated MySQL databases, never writes business facts or injects
faults. Insertion/update timestamps are durable milestones, not CPU or exact commit
durations. No percentiles or production-capacity claims from this small window.
"""

import argparse
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from microservices_common import ROOT, Target, containers, private_path, run, write_json

MARKS = (
    "collectorCheckedAt",
    "ingressReceivedAt",
    "deviceOutboxInsertedAt",
    "deviceOutboxSentUpdatedAt",
    "faultInboxInsertedAt",
)
SEGMENTS = {
    "collectorToIngressMs": (0, 1),
    "ingressToDeviceOutboxInsertMs": (1, 2),
    "outboxInsertToKafkaAckUpdateMs": (2, 3),
    "outboxInsertToFaultInboxInsertMs": (2, 4),
    "ingressToFaultInboxInsertMs": (1, 4),
}


def parse_row(row):
    event, *timestamps, status, retries = row
    if len(timestamps) != len(MARKS):
        raise ValueError("Unexpected timing projection")
    values = [
        None if value == "NULL" else datetime.fromisoformat(value)
        for value in timestamps
    ]
    result = {
        "eventId": event,
        "marks": dict(zip(MARKS, timestamps)),
        "outboxStatus": status,
        "retryCount": None if retries == "NULL" else int(retries),
    }
    for name, (start, end) in SEGMENTS.items():
        result[name] = (
            None
            if values[start] is None or values[end] is None
            else round((values[end] - values[start]).total_seconds() * 1000, 3)
        )
    return result


def summarize(rows):
    result = {
        "observations": len(rows),
        "missingOutboxOrFaultInbox": sum(
            any(row[name] is None for name in SEGMENTS) for row in rows
        ),
    }
    for name in SEGMENTS:
        samples = [row[name] for row in rows if row[name] is not None]
        result[name] = {
            "observations": len(samples),
            "min": min(samples) if samples else None,
            "max": max(samples) if samples else None,
            "mean": round(sum(samples) / len(samples), 3) if samples else None,
        }
    return result


def query(target, identity, cutoff, count):
    if type(count) is not int or not 1 <= count <= 12:
        raise ValueError("Bounded observation count required")
    if str(uuid.UUID(identity)) != identity:
        raise ValueError("Canonical selected device ID required")
    datetime.fromisoformat(cutoff)
    # cutoff is obtained from this database; constrain its shape before interpolation.
    if any(c not in "0123456789-T:." for c in cutoff):
        raise ValueError("Invalid fixed database observation cutoff")
    sql = (
        """SELECT d.event_id,
        DATE_FORMAT(d.occurred_at,'%Y-%m-%dT%H:%i:%s.%f'),
        DATE_FORMAT(d.received_at,'%Y-%m-%dT%H:%i:%s.%f'),
        DATE_FORMAT(o.created_at,'%Y-%m-%dT%H:%i:%s.%f'),
        DATE_FORMAT(o.sent_at,'%Y-%m-%dT%H:%i:%s.%f'),
        DATE_FORMAT(i.processed_at,'%Y-%m-%dT%H:%i:%s.%f'),o.status,o.retry_count
        FROM (SELECT event_id,device_id,occurred_at,received_at FROM device_db.device_event
          WHERE device_id='"""
        + identity
        + "' AND event_type='CAMERA_REPORT' AND received_at>='"
        + cutoff.replace("T", " ")
        + "' ORDER BY received_at,event_id LIMIT "
        + str(count)
        + """ ) d
        LEFT JOIN device_db.outbox_event o ON o.aggregate_id=d.device_id
          AND o.event_type='DeviceObservationAccepted'
          AND JSON_UNQUOTE(JSON_EXTRACT(o.payload_json,'$.body.eventId'))=d.event_id
        LEFT JOIN alarm_db.inbox_event i ON i.event_id=o.event_id AND i.consumer_group='fault-observation-v1'
        ORDER BY d.received_at,d.event_id"""
    )
    return [parse_row(line.split("\t")) for line in target.sql(sql).splitlines()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--device-id", required=True)
    parser.add_argument("--observations", type=int, default=6, choices=range(1, 13))
    parser.add_argument("--report-dir", type=Path, required=True)
    args = parser.parse_args()
    target = Target(
        args.project,
        ROOT / "compose.microservices.yml",
        args.env_file,
        verification=True,
    )
    target.preflight()
    identity = args.device_id
    if str(uuid.UUID(identity)) != identity:
        raise ValueError("Canonical device ID required")
    if (
        target.sql(
            "SELECT managed_source FROM device_db.device WHERE id='" + identity + "'"
        ).strip()
        != "HIKVISION"
    ):
        raise ValueError("Select the registered physical camera, not a virtual device")
    folder = private_path(args.report_dir)
    folder.mkdir(parents=True, exist_ok=False)
    cutoff = target.sql(
        "SELECT DATE_FORMAT(UTC_TIMESTAMP(3),'%Y-%m-%dT%H:%i:%s.%f')"
    ).strip()
    report = {
        "status": "RUNNING",
        "project": target.project,
        "deviceId": identity,
        "sourceCommit": run(["git", "rev-parse", "HEAD"]).decode().strip(),
        "windowStartDatabaseUtc": cutoff,
        "requestedObservations": args.observations,
        "startedAt": datetime.now(UTC).isoformat(),
        "scope": "normal real-camera window; SQL timestamps identify insert/update milestones, not exact transaction commits; no physical fault injection",
        "clock": "Database stages share one isolated MySQL clock; collector-to-ingress also crosses native-host/container clocks",
        "images": [
            {"service": c["service"], "image": c["image"]}
            for c in containers(target.project)
            if c["running"]
        ],
        "records": [],
    }
    write_json(folder / "report.json", report)
    try:
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            rows = query(target, identity, cutoff, args.observations)
            report["records"], report["summary"] = rows, summarize(rows)
            write_json(folder / "report.json", report)
            if len(rows) == args.observations and all(
                row["outboxStatus"] == "SENT"
                and row["ingressToFaultInboxInsertMs"] is not None
                for row in rows
            ):
                report["status"] = "CAPTURED"
                break
            time.sleep(2)
        else:
            report["status"] = "INCOMPLETE_WINDOW"
    finally:
        report["finishedAt"] = datetime.now(UTC).isoformat()
        write_json(folder / "report.json", report)
    print("Physical pipeline window: " + report["status"])
    raise SystemExit(0 if report["status"] == "CAPTURED" else 1)


if __name__ == "__main__":
    main()
