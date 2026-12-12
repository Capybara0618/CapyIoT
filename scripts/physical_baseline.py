"""Real-camera baseline on a fresh isolated target; manual cable operations only.

Control file accepts {"stop": true}. Never changes camera settings or emits fake
camera observations. The local TCP probe brackets link loss/recovery; its timestamps
are not the exact physical action time. Reports stay in ignored var/.
"""

import argparse
import copy
import json
import socket
import subprocess
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import URLError

from fault_baseline import Api, ApiError, validate_build
from microservices_common import (
    ROOT,
    Target,
    containers,
    private_path,
    run,
    sha,
    write_json,
)
from microservices_control import candidate_images


def healthy(state):
    camera = state.get("cameraObservation") or {}
    return (
        state.get("connectivityStatus") == "ONLINE"
        and state.get("dataFreshness") == "FRESH"
        and camera.get("deviceAccess") == "AVAILABLE"
        and camera.get("streamStatus") == "AVAILABLE"
        and camera.get("monitoringStatus") == "RUNNING"
    )


def public_state(state):
    camera = state.get("cameraObservation") or {}
    return {
        "connectivityStatus": state.get("connectivityStatus"),
        "dataFreshness": state.get("dataFreshness"),
        "cameraObservation": {
            key: camera.get(key)
            for key in (
                "deviceAccess",
                "streamStatus",
                "monitoringStatus",
                "checkedAt",
                "receivedAt",
            )
        },
    }


def latency_bounds(last_opposite, first_confirmed, observed):
    if not last_opposite <= first_confirmed <= observed:
        raise ValueError("Non-monotonic observation interval")
    return {
        "fromFirstConfirmedMs": round((observed - first_confirmed) * 1000, 3),
        "fromLastOppositeMs": round((observed - last_opposite) * 1000, 3),
        "probeBracketMs": round((first_confirmed - last_opposite) * 1000, 3),
    }


class PhysicalBaseline:
    def __init__(self, target, source, folder, jar):
        self.target, self.folder, self.jar = target, folder, jar
        self.source = json.loads(source.read_text(encoding="utf-8-sig"))
        if len(self.source["cameras"]) != 1:
            raise ValueError("Select exactly one real camera")
        self.camera = self.source["cameras"][0]
        self.api = Api(target)
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.edges, self.last_link = [], None
        self.started = time.monotonic()
        self.collector = None
        self.logs = []
        self.report = {
            "status": "RUNNING",
            "project": target.project,
            "scope": "one physical Hikvision camera; no synthetic device events or camera configuration changes",
            "realModelCalls": 0,
            "virtualDevices": 0,
            "collectorJarSha256": sha(jar),
            "startedAt": datetime.now(UTC).isoformat(),
            "trials": [],
            "measurement": "Host monotonic TCP transition brackets to API visibility, includes polling/request overhead; watchdogs are not SLAs",
        }

    def record(self, kind, **values):
        row = {
            "kind": kind,
            "seconds": round(time.monotonic() - self.started, 6),
            "at": datetime.now(UTC).isoformat(),
            **values,
        }
        with (
            self.lock,
            (self.folder / "timeline.jsonl").open("a", encoding="utf-8") as output,
        ):
            output.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row

    def phase(self, name):
        self.report["phase"] = name
        write_json(self.folder / "report.json", self.report)
        self.record("phase", name=name)
        print(name, flush=True)

    def cancelled(self):
        path = self.folder / "control.json"
        if (
            path.exists()
            and json.loads(path.read_text(encoding="utf-8")).get("stop") is True
        ):
            self.stop.set()
        if self.stop.is_set():
            raise InterruptedError("Baseline cancelled")

    def wait(self, read, label, seconds=240):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.cancelled()
            if self.collector is not None and self.collector.poll() is not None:
                raise RuntimeError("Owned collector exited")
            try:
                value = read()
                if value:
                    self.record("observed", label=label)
                    return value
            except (ApiError, URLError, TimeoutError) as error:
                if isinstance(error, ApiError) and error.status < 500:
                    raise
                self.record("api_unavailable", category=type(error).__name__)
            self.stop.wait(1)
        raise TimeoutError(label)

    def provision(self):
        if self.api.call("/devices?size=1")["total"] != 0:
            raise ValueError("Provision only into an empty fresh verification target")
        parent = None
        areas = self.api.call("/areas")
        for kind in ("BUILDING", "FLOOR", "AREA"):
            code = "PHYSICAL-BASELINE-" + kind
            area = next((a for a in areas if a["areaCode"] == code), None)
            if area is not None and area.get("parentAreaId") != parent:
                raise ValueError("Retained baseline area has a different parent")
            area = area or self.api.call(
                "/areas",
                {
                    "parentAreaId": parent,
                    "areaType": kind,
                    "areaCode": code,
                    "name": "实机基线" + kind,
                },
                expected=(200, 201),
            )
            parent = area["areaId"]
            # Authorization/area projections are asynchronous after a committed write.
            self.wait(
                lambda identity=parent: any(
                    a["areaId"] == identity for a in self.api.call("/areas")
                ),
                "new area visible to the current supervisor",
            )
        result = self.api.call(
            "/devices",
            {
                "assetCode": "PHYSICAL-BASELINE-IPC",
                "deviceType": "IPC",
                "name": "海康实机基线摄像头",
                "areaId": parent,
                "capabilities": {},
                "criticality": "NORMAL",
            },
            expected=(200, 201),
        )
        device = result["device"]
        self.device_id = device["deviceId"]
        secret = self.folder / "device-secret"
        secret.write_text(result["deviceSecret"], encoding="utf-8")
        secret.chmod(0o600)
        # Preserve the one-time credential before any subsequent API operation.
        write_json(self.folder / "device.json", {"deviceId": self.device_id})
        self.api.call(
            "/devices/" + self.device_id + "/camera-connection",
            {
                "collectorId": "baseline-physical",
                "expectedSerial": self.camera["expectedSerial"],
                "enabled": True,
                "expectedVersion": device["version"],
            },
            method="PUT",
        )
        device = self.api.call("/devices/" + self.device_id)
        self.api.call(
            "/devices/" + self.device_id,
            {"assetStatus": "IN_SERVICE", "expectedVersion": device["version"]},
            method="PATCH",
        )
        config = copy.deepcopy(self.source)
        config.update(
            collectorId="baseline-physical",
            apiUrl=self.api.base.removesuffix("/api/v1"),
            mqttUrl="ssl://localhost:" + self.target.values["MS_MQTT_PORT"],
            caFile=str(self.target.bundle / "pki/edge/ca.pem"),
        )
        config["cameras"][0].update(
            deviceId=self.device_id, deviceSecretFile=str(secret)
        )
        write_json(self.folder / "collector-config.json", config)
        self.report.update(
            deviceId=self.device_id, collectorIntervalSeconds=config["intervalSeconds"]
        )

    def start_collector(self):
        java = next((Path.home() / ".jdks").glob("jdk-21*/bin/java.exe"))
        output = (self.folder / ("collector-" + str(len(self.logs)) + ".log")).open(
            "wb"
        )
        self.logs.append(output)
        self.collector = subprocess.Popen(
            [
                str(java),
                "-jar",
                str(self.jar),
                str(self.folder / "collector-config.json"),
            ],
            cwd=ROOT,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        self.record("collector_started")

    def stop_collector(self):
        if self.collector is not None:
            self.collector.terminate()
            try:
                self.collector.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.collector.kill()
                self.collector.wait(timeout=5)
            self.collector = None
            self.record("collector_stopped")

    def link_loop(self):
        while not self.stop.is_set():
            before = time.monotonic()
            try:
                with socket.create_connection(
                    (self.camera["host"], self.camera["httpPort"]), timeout=0.75
                ):
                    up = True
            except OSError:
                up = False
            after = time.monotonic()
            with self.lock:
                previous = self.last_link
                if previous is not None and previous[0] != up:
                    self.edges.append(
                        {"up": up, "lastOpposite": previous[1], "firstConfirmed": after}
                    )
                self.last_link = (up, after)
            if previous is None or previous[0] != up:
                self.record(
                    "tcp_link", reachable=up, probeMs=round((after - before) * 1000, 3)
                )
            self.stop.wait(0.5)

    def state(self):
        state = self.api.call("/devices/" + self.device_id)
        self.record("device", **public_state(state))
        return state

    def anomalies(self):
        result = self.api.call("/anomalies?status=ACTIVE&size=100")
        if result["total"] > 100:
            raise ValueError("Incomplete anomaly observation")
        return [r for r in result["items"] if r.get("deviceId") == self.device_id]

    def stable(self):
        seen = set()

        def read():
            state = self.state()
            if healthy(state):
                seen.add(state["cameraObservation"]["checkedAt"])
            else:
                seen.clear()
            return len(seen) >= 4 and not self.anomalies()

        self.wait(read, "four distinct healthy real-camera samples")

    def edge(self, up):
        with self.lock:
            return next((dict(e) for e in self.edges if e["up"] == up), None)

    def trial(self, name):
        row = {"scenario": name, "status": "RUNNING"}
        self.report["trials"].append(row)
        return row

    def run(self):
        thread = None
        try:
            self.api.login()
            self.provision()
            self.start_collector()
            thread = threading.Thread(target=self.link_loop, daemon=True)
            thread.start()
            self.phase("SETTLING_REAL_CAMERA")
            self.stable()
            row = self.trial("physical-cable-loss-recovery")
            self.phase("WAIT_DISCONNECT")
            loss = self.wait(lambda: self.edge(False), "physical link loss", 1800)

            def fault():
                state = self.state()
                return state.get("connectivityStatus") == "OFFLINE" and bool(
                    self.anomalies()
                )

            self.wait(fault, "offline state and active anomaly")
            row["faultVisibility"] = latency_bounds(
                loss["lastOpposite"], loss["firstConfirmed"], time.monotonic()
            )
            self.phase("WAIT_RECONNECT")
            recovery = self.wait(
                lambda: self.edge(True), "physical link recovery", 1800
            )
            self.wait(
                lambda: self.state().get("connectivityStatus") == "ONLINE",
                "online after cable restoration",
            )
            row["onlineVisibility"] = latency_bounds(
                recovery["lastOpposite"], recovery["firstConfirmed"], time.monotonic()
            )
            self.wait(
                lambda: healthy(self.state()) and not self.anomalies(),
                "real stream recovered and anomaly cleared",
            )
            row["streamRecoveryVisibility"] = latency_bounds(
                recovery["lastOpposite"], recovery["firstConfirmed"], time.monotonic()
            )
            row["status"] = "PASSED"
            self.report["physicalDeviceFaultsTested"] = True
            self.phase("COLLECTOR_INTERRUPTION")
            row = self.trial("collector-interruption")
            self.stop_collector()
            began = time.monotonic()
            self.wait(
                lambda: (
                    (s := self.state()).get("dataFreshness") == "STALE"
                    and s.get("connectivityStatus") == "UNKNOWN"
                ),
                "collector gap becomes stale unknown",
            )
            if self.anomalies():
                raise AssertionError("Collector gap produced a device fault")
            row["staleUnknownAfterStopMs"] = round((time.monotonic() - began) * 1000, 3)
            row["falseDeviceFaults"] = 0
            self.start_collector()
            self.stable()
            row["status"] = "PASSED"
            self.phase("DEVICE_SERVICE_RESTART")
            row = self.trial("device-service-restart")
            selected = [
                c
                for c in containers(self.target.project)
                if c["service"] == "device-service" and c["running"]
            ]
            if len(selected) != 1:
                raise RuntimeError("Expected one owned device-service container")
            began = time.monotonic()
            run(["docker", "restart", selected[0]["id"]])
            self.stable()
            row.update(
                status="PASSED",
                fourFreshSamplesAfterRestartMs=round(
                    (time.monotonic() - began) * 1000, 3
                ),
            )
            self.report["status"] = "PASSED"
            self.phase("FINISHED")
        except InterruptedError:
            self.report["status"] = "INTERRUPTED"
        except (
            OSError,
            RuntimeError,
            ValueError,
            KeyError,
            AssertionError,
            StopIteration,
        ) as error:
            self.report.update(status="FAILED", errorCategory=type(error).__name__)
            if isinstance(error, ApiError):
                self.report.update(httpStatus=error.status, errorCode=error.code)
        finally:
            self.stop.set()
            if thread:
                thread.join(timeout=3)
            self.stop_collector()
            for output in self.logs:
                output.close()
            for trial in self.report["trials"]:
                if trial["status"] == "RUNNING":
                    trial["status"] = self.report["status"]
            self.report["finishedAt"] = datetime.now(UTC).isoformat()
            write_json(self.folder / "report.json", self.report)
        return self.report["status"] == "PASSED"


def verified_target(project, env_file, build_report):
    target = Target(
        project,
        ROOT / "compose.microservices.yml",
        env_file,
        verification=True,
    )
    target.preflight()
    if target.manifest["modelMode"] != "offline":
        raise ValueError("Baseline requires the offline model fixture")
    commit = run(["git", "rev-parse", "HEAD"]).decode().strip()
    validate_build(
        json.loads(private_path(build_report).read_text()), target.project, commit
    )
    images = candidate_images(target)
    running = set()
    for item in containers(target.project):
        if (
            item["service"] in images
            and item["running"]
            and item["image"] != images[item["service"]]
        ):
            raise ValueError("Running candidate image differs from frozen build")
        if item["running"]:
            running.add(item["service"])
    if not set(images) <= running:
        raise ValueError("Start the complete isolated candidate before measuring")
    return target, commit, images


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--camera-config", type=Path, required=True)
    parser.add_argument("--build-report", type=Path, required=True)
    parser.add_argument("--report-dir", type=Path, required=True)
    args = parser.parse_args()
    target, commit, images = verified_target(
        args.project, args.env_file, args.build_report
    )
    folder = private_path(args.report_dir)
    folder.mkdir(parents=True, exist_ok=False)
    baseline = PhysicalBaseline(
        target,
        private_path(args.camera_config),
        folder,
        ROOT / "camera-collector/target/camera-collector-0.1.0-SNAPSHOT.jar",
    )
    baseline.report.update(sourceCommit=commit, imageIds=images)
    raise SystemExit(0 if baseline.run() else 1)


if __name__ == "__main__":
    main()
