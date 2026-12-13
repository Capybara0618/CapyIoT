"""Stage an upstream outage in a fresh, isolated verification stack.

Use video_devices.py to provision the virtual assets first. Start 'serve' once,
then use 'trigger', 'recover' and 'stop' from another terminal. No direct DB
writes, model calls or physical devices. Keep serving while filming acceptance.
"""

import argparse
import json
import time
from pathlib import Path

from fault_baseline import Api, Publisher
from microservices_common import ROOT, Target, write_json
from microservices_control import lock


class Scene:
    def __init__(self, publishers):
        self.units = publishers
        self.cameras = [p for p in publishers if p.device["deviceType"] == "IPC"]
        switches = [p for p in publishers if p.device["deviceType"] == "SWITCH"]
        if len(switches) != 1 or len(self.cameras) < 2:
            raise ValueError("Need one upstream switch and at least two cameras")
        self.switch = switches[0]
        if any(
            p.device.get("upstreamDeviceId") != self.switch.id for p in self.cameras
        ):
            raise ValueError("Cameras must share the same upstream switch")
        self.fault_id = None

    def trigger(self):
        if self.fault_id is None:
            self.fault_id = self.switch.fault("SWITCH_DEVICE_ERROR")
            for camera in self.cameras:
                camera.paused = True

    def recover(self):
        if self.fault_id is not None:
            self.switch.fault("SWITCH_DEVICE_ERROR", self.fault_id)
            self.fault_id = None
        for camera in self.cameras:
            camera.paused = False

    def tick(self):
        for unit in self.units:
            unit.healthy()


def verify_assets(devices, api):
    if not devices or len({d["deviceId"] for d in devices}) != len(devices):
        raise ValueError("Provision a distinct set of simulator assets first")
    for d in devices:
        asset = api.call("/devices/" + d["deviceId"])
        if (
            asset.get("managedSource") != "SIMULATOR"
            or asset.get("deviceType") != d["deviceType"]
            or asset.get("assetCode") != d["assetCode"]
            or asset.get("assetStatus") != "IN_SERVICE"
        ):
            raise ValueError("Only matching commissioned simulator assets are allowed")


def serve(target, control):
    api = Api(target)
    devices = json.loads(
        (target.bundle / "video-devices.json").read_text(encoding="utf-8")
    )
    units = [Publisher(api, d, int(target.values["MS_MQTT_PORT"])) for d in devices]
    scene = Scene(units)
    status = control / "status.json"

    def report(phase):
        write_json(
            status,
            {"phase": phase, "updated": time.time(), "faultEventId": scene.fault_id},
        )

    with lock(target.bundle):
        for name in ("trigger", "recover", "stop"):
            (control / name).unlink(missing_ok=True)
        report("starting")
        try:
            api.login()
            verify_assets(devices, api)
            while not (control / "stop").exists():
                if (control / "recover").exists():
                    (control / "trigger").unlink(missing_ok=True)
                    scene.recover()
                    (control / "recover").unlink()
                elif (control / "trigger").exists():
                    scene.trigger()
                    (control / "trigger").unlink()
                scene.tick()
                report("holding" if scene.fault_id else "reporting")
                time.sleep(2)
        finally:
            try:
                if scene.fault_id:
                    scene.recover()
                    scene.tick()
            finally:
                for unit in units:
                    unit.close()
                report("stopped")
                api.logout()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument(
        "action", choices=["serve", "trigger", "recover", "stop", "status"]
    )
    args = parser.parse_args()
    target = Target(
        args.project,
        ROOT / "compose.microservices.yml",
        args.env_file,
        verification=True,
    )
    target.preflight()
    control = target.bundle / "rehearsal"
    if args.action == "serve":
        control.mkdir(exist_ok=True)
        serve(target, control)
        return
    state = json.loads((control / "status.json").read_text(encoding="utf-8"))
    if args.action == "status":
        print(json.dumps(state))
        return
    if (
        state["phase"] not in ("holding", "reporting")
        or time.time() - state["updated"] > 30
    ):
        raise RuntimeError("Start a healthy rehearsal publisher first")
    (control / args.action).touch()
    print("Requested", args.action, "- check status and verify observations in the UI.")


if __name__ == "__main__":
    main()
