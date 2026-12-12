"""One supervised, real-camera observation window in an isolated verification stack.

This observer never alters the host network, replays data into a live site or
confirms work orders. Use a fresh verification project per attempt. Stop with
{"stop":true} in the run directory's control.json. A shortened run stays partial.
"""

import argparse
import json
import math
import os
import shutil
import socket
import subprocess
import threading
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import URLError

from fault_baseline import ApiError
from microservices_common import ROOT, private_path, run, sha, write_json
from physical_baseline import PhysicalBaseline, public_state, verified_target


def instant(value):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value)
        return stamp.timestamp() if stamp.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def remaining(state, wall_now):
    """Time until the current observation expires. Negative states can be fresh."""
    observation = state.get("cameraObservation") or {}
    sampled = instant(observation.get("checkedAt"))
    if (
        state.get("dataFreshness") != "FRESH"
        or observation.get("monitoringStatus") != "RUNNING"
        or sampled is None
        or sampled > wall_now + 5
    ):
        return 0
    return max(0, min(60, sampled + 60 - wall_now))


class Coverage:
    """Accumulate non-overlapping intervals using the observer's monotonic clock."""

    def __init__(self, duration, poll):
        if not (
            math.isfinite(duration) and math.isfinite(poll) and 0 < poll <= duration
        ):
            raise ValueError("Invalid observation window")
        self.duration = duration
        self.poll = poll
        self.end = 0.0
        self.valid_to = 0.0
        self.last_good_end = 0.0
        self.covered = 0.0
        self.max_blank = 0.0
        self.unobserved = 0.0
        self.previous_wall = None
        self.max_gap = 0.0
        self.last_new = 0.0
        self.new_samples = 0
        self.last_timestamp = None
        self.polls = Counter()
        self.anomalies = set()

    def advance(self, now):
        now = min(now, self.duration)
        if now < self.end:
            raise ValueError("Observation time went backwards")
        cutoff = self.end + 2 * self.poll
        self.unobserved += max(0.0, now - cutoff)
        until = min(self.valid_to, now, cutoff)
        if until > self.end:
            self.covered += until - self.end
            self.last_good_end = until
        self.max_blank = max(self.max_blank, now - self.last_good_end)
        self.end = now

    def observe(self, seconds, wall, state, anomalies=None):
        if seconds > self.duration:
            self.advance(self.duration)
            return
        wall_step = (
            self.previous_wall is not None
            and abs(wall - self.previous_wall - (seconds - self.end)) > 2
        )
        if wall_step:
            self.valid_to = self.end
            self.polls["clockDiscontinuity"] += 1
        self.advance(seconds)
        self.previous_wall = wall
        ttl = remaining(state, wall) if state is not None else 0
        if state is None:
            self.polls["unreachable"] += 1
        elif ttl > 0:
            self.polls["fresh"] += 1
            sampled = instant(state["cameraObservation"]["checkedAt"])
            if self.last_timestamp is None or sampled > self.last_timestamp:
                self.max_gap = max(self.max_gap, seconds - self.last_new)
                self.last_new = seconds
                self.new_samples += 1
                self.last_timestamp = sampled
            elif sampled < self.last_timestamp:
                self.polls["outOfOrder"] += 1
                ttl = 0
        else:
            self.polls["invalidOrExpired"] += 1
        self.valid_to = seconds + ttl
        if anomalies is None:
            self.polls["anomaliesUnavailable"] += 1
        else:
            self.anomalies.update(row["anomalyId"] for row in anomalies)

    def summary(self):
        return {
            "plannedSeconds": self.duration,
            "observedSeconds": round(self.end, 3),
            "confirmedCoverageSeconds": round(self.covered, 3),
            "confirmedCoverageOfPlan": round(self.covered / self.duration, 8),
            "longestUncoveredSeconds": round(self.max_blank, 3),
            "longestNoNewVisibleSampleSeconds": round(
                max(self.max_gap, self.end - self.last_new), 3
            ),
            "distinctVisibleSamples": self.new_samples,
            "observerGapSeconds": round(self.unobserved, 3),
            "polls": dict(self.polls),
            "activeAnomaliesObserved": len(self.anomalies),
        }


class Cycles:
    """Aggregate the opt-in, identifier-free collector telemetry; no payload dumps."""

    totals = (
        "sessionAttempts",
        "sessionSuccesses",
        "renewalAttempts",
        "renewalSuccesses",
        "reconnectAttempts",
        "reconnectSuccesses",
        "publishAttempts",
        "publishAcks",
        "retries",
        "rejected",
        "expired",
        "superseded",
        "overflow",
    )
    peaks = (
        "isapiMs",
        "rtspMs",
        "publishMs",
        "queued",
        "oldestPendingMs",
        "heapUsedBytes",
        "threadCount",
    )

    def __init__(self):
        self.sums = Counter()
        self.maxima = Counter()
        self.last = 0
        self.lock = threading.Lock()

    def accept(self, row):
        if row["schema"] != "camera-cycle-v1" or row["camera"] != 1:
            raise ValueError("Unknown collector")
        number = row["sample"]
        if not isinstance(number, int) or number <= self.last:
            raise ValueError("Duplicate cycle")
        values = {k: row[k] for k in self.totals}
        peaks = {k: row[k] for k in self.peaks if row.get(k) is not None}
        if not all(
            isinstance(x, (int, float)) and math.isfinite(x) and x >= 0
            for x in (*values.values(), *peaks.values())
        ):
            raise ValueError("Invalid counter")
        attempted = row["rawStream"] != "NOT_CHECKED"
        with self.lock:
            self.sums.update(values)
            self.sums["telemetryGaps"] += number - self.last - 1
            self.last = number
            self.sums["cycles"] += 1
            self.sums["rtspAttempts"] += int(attempted)
            self.sums["rtspSuccess"] += int(row["rawStream"] == "AVAILABLE")
            self.sums["rtspSkipped"] += int(not attempted)
            self.sums["cycleErrors"] += int(row.get("error") is not None)
            for k, v in peaks.items():
                self.maxima[k] = max(self.maxima[k], v)

    def consume(self, reader, path):
        with path.open("x", encoding="utf-8") as sink:
            for line in reader:
                try:
                    row = json.loads(line)
                    self.accept(row)
                    keys = (
                        *self.totals,
                        *self.peaks,
                        "sample",
                        "checkedAt",
                        "finishedAt",
                        "lastAckSample",
                        "lastAckCheckedAt",
                        "rawAccess",
                        "rawStream",
                        "deviceAccess",
                        "streamStatus",
                    )
                    sink.write(json.dumps({k: row.get(k) for k in keys}) + "\n")
                    sink.flush()
                except (ValueError, TypeError, KeyError, UnicodeError):
                    with self.lock:
                        self.sums["invalidTelemetry"] += 1

    def summary(self):
        with self.lock:
            return {"totals": dict(self.sums), "peaks": dict(self.maxima)}


def select_java():
    home = os.environ.get("JAVA_HOME")
    name = "java.exe" if os.name == "nt" else "java"
    path = Path(home) / "bin" / name if home else shutil.which(name)
    if not path or not Path(path).is_file():
        raise ValueError("Set JAVA_HOME to JDK 21")
    return str(path)


def verify_route(host):
    # Refuse to transmit device credentials on a default route by accident.
    import ipaddress

    addr = ipaddress.IPv4Address(host)
    if not addr.is_private or addr.is_link_local or addr.is_loopback:
        raise ValueError("Use the directly connected laboratory address")
    if os.name == "nt":
        ps = (
            "(Find-NetRoute -RemoteIPAddress '"
            + str(addr)
            + "' -ErrorAction Stop | Where-Object {$_.DestinationPrefix -and $_.NextHop -eq '0.0.0.0'}).DestinationPrefix"
        )
        if not run(["powershell.exe", "-NoProfile", "-Command", ps]).strip():
            raise ValueError("Missing directly connected camera route")
    else:
        route = json.loads(run(["ip", "-j", "route", "get", str(addr)]))
        if not route or "gateway" in route[0]:
            raise ValueError("Missing directly connected camera route")


class Stability(PhysicalBaseline):
    def __init__(self, *args, duration, poll):
        super().__init__(*args)
        self.duration = duration
        self.interval = poll
        self.cycles = Cycles()
        self.coverage = Coverage(duration, poll)
        self.reader = None
        self.report.update(
            measurement="API visibility, capped by freshness and two observer intervals. Errors and observation gaps never count as verified coverage.",
            observerPollSeconds=poll,
            claims="One device only. No inference of recording, HLS, fault recall or SLA. Anomalies require separate review.",
        )

    def start_collector(self):
        err = (self.folder / "collector-errors.log").open("xb")
        self.logs.append(err)
        self.collector = subprocess.Popen(
            [
                select_java(),
                "-jar",
                str(self.jar),
                str(self.folder / "collector-config.json"),
                "--telemetry",
            ],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=err,
        )
        self.reader = threading.Thread(
            target=self.cycles.consume,
            args=(self.collector.stdout, self.folder / "cycles.jsonl"),
            daemon=True,
        )
        self.reader.start()

    def resources(self):
        try:
            with socket.create_connection(
                (self.camera["host"], self.camera["httpPort"]), timeout=1
            ):
                reachable = True
        except OSError:
            reachable = False
        self.record("tcp_reference", reachable=reachable)
        names = ["device-service", "alarm-service", "device-ingestion", "kafka"]
        try:
            ids = (
                run(
                    [
                        "docker",
                        "ps",
                        "--filter",
                        "label=com.docker.compose.project=" + self.target.project,
                        "--format",
                        '{{.ID}} {{.Label "com.docker.compose.service"}}',
                    ]
                )
                .decode()
                .splitlines()
            )
            services = {
                pair[0]: pair[1]
                for pair in map(str.split, ids)
                if len(pair) == 2 and pair[1] in names
            }
            if services:
                result = subprocess.run(
                    [
                        "docker",
                        "stats",
                        "--no-stream",
                        "--format",
                        "{{json .}}",
                        *services,
                    ],
                    capture_output=True,
                    check=True,
                    timeout=15,
                )
                for raw in result.stdout.splitlines():
                    row = json.loads(raw)
                    self.record(
                        "resources",
                        service=services.get(row["ID"]),
                        memory=row["MemUsage"],
                        cpu=row["CPUPerc"],
                        processes=row["PIDs"],
                    )
        except (
            OSError,
            subprocess.SubprocessError,
            ValueError,
            KeyError,
            RuntimeError,
        ):
            self.record("resources_unavailable")

    def checkpoint(self, status):
        self.report.update(
            status=status,
            coverage=self.coverage.summary(),
            collector=self.cycles.summary(),
            updatedAt=datetime.now(UTC).isoformat(),
        )
        write_json(self.folder / "report.json", self.report)

    def poll_once(self, began):
        state = None
        errors = (ApiError, URLError, TimeoutError, OSError)
        try:
            if not self.api.token or time.monotonic() - self.api.login_at > 600:
                self.api.logout()
                self.api.login()
            state = public_state(self.api.call("/devices/" + self.device_id))
        except errors as error:
            if isinstance(error, ApiError) and error.status == 401:
                self.api.token = None
            self.record("state_unavailable", category=type(error).__name__)
        observed = time.monotonic() - began
        wall = time.time()
        anomalies = None
        try:
            if state is not None:
                anomalies = self.anomalies()
        except errors:
            self.record("anomalies_unavailable")
        self.coverage.observe(observed, wall, state, anomalies)
        self.record(
            "read",
            elapsed=observed,
            wall=wall,
            state=state,
            anomalies=None
            if anomalies is None
            else [
                {"anomalyId": row["anomalyId"], "type": row.get("anomalyType")}
                for row in anomalies
            ],
        )

    def run(self):
        status = "ABORTED"
        began = None
        try:
            verify_route(self.camera["host"])
            self.api.login()
            self.provision()
            self.start_collector()
            self.phase("WARMING_UP")
            self.stable()
            if not self.cycles.summary()["totals"].get("cycles"):
                raise RuntimeError("Missing collector telemetry")
            self.report["warmup"] = self.cycles.summary()
            with self.cycles.lock:
                self.cycles.sums.clear()
                self.cycles.maxima.clear()
            self.report["windowStartUtc"] = datetime.now(UTC).isoformat()
            self.phase("OBSERVING")
            began = time.monotonic()
            next_checkpoint = 60
            self.checkpoint("OBSERVING")
            sample_worker = None
            next_read = 0
            while time.monotonic() - began < self.duration:
                self.cancelled()
                if self.collector.poll() is not None or not self.reader.is_alive():
                    raise RuntimeError("Collector or telemetry reader stopped")
                if time.monotonic() - began >= next_checkpoint:
                    verify_route(self.camera["host"])
                    if not sample_worker or not sample_worker.is_alive():
                        sample_worker = threading.Thread(
                            target=self.resources, daemon=True
                        )
                        sample_worker.start()
                    self.checkpoint("OBSERVING")
                    next_checkpoint = time.monotonic() - began + 60
                self.poll_once(began)
                next_read = max(next_read + self.interval, time.monotonic() - began)
                self.stop.wait(
                    max(0, min(next_read, self.duration) - (time.monotonic() - began))
                )
            status = "WINDOW_FINISHED"
        except InterruptedError:
            status = "CANCELLED"
        except Exception as error:
            self.report["failureCategory"] = type(error).__name__
            raise
        finally:
            if began is not None:
                self.coverage.advance(min(self.duration, time.monotonic() - began))
            try:
                self.stop_collector()
                if self.reader:
                    self.reader.join(timeout=5)
                for stream in self.logs:
                    stream.close()
                self.api.logout()
            except (
                ApiError,
                OSError,
                subprocess.SubprocessError,
                RuntimeError,
                ValueError,
            ) as error:
                self.report["cleanupIssue"] = type(error).__name__
            self.report["finishedAt"] = datetime.now(UTC).isoformat()
            self.checkpoint(status)
        return status == "WINDOW_FINISHED"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--camera-config", type=Path, required=True)
    parser.add_argument("--report-dir", type=Path, required=True)
    parser.add_argument("--build-report", type=Path, required=True)
    parser.add_argument("--duration-seconds", type=int, default=86400)
    parser.add_argument("--poll-seconds", type=int, default=5)
    parser.add_argument("--execute", action="store_true", required=True)
    args = parser.parse_args()
    if not (60 <= args.duration_seconds <= 86400 and 2 <= args.poll_seconds <= 15):
        parser.error(
            "Require 60–86400 observation seconds and 2–15 seconds between polls"
        )
    target, commit, images = verified_target(
        args.project, args.env_file, args.build_report
    )
    folder = private_path(args.report_dir)
    folder.mkdir(parents=True, exist_ok=False)
    probe = Stability(
        target,
        private_path(args.camera_config),
        folder,
        ROOT / "camera-collector/target/camera-collector-0.1.0-SNAPSHOT.jar",
        duration=args.duration_seconds,
        poll=args.poll_seconds,
    )
    probe.report.update(
        sourceCommit=commit, imageIds=images, runnerSha256=sha(Path(__file__))
    )
    raise SystemExit(0 if probe.run() else 1)


if __name__ == "__main__":
    main()
