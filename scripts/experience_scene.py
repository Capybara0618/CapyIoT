"""Explicit, backed-up maintenance of the small local experience scene.

Not a test fixture and never invoked by application startup or Flyway. Reset is
restricted to the named local experience project, archives open demonstration
records, preserves identities/audit, drains events, then stops every writer.
Provision uses public APIs and saves one-time device credentials only under var/.
"""

import argparse
import json
import ssl
import time
import uuid
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from microservices_common import APPS, ROOT, SCHEMAS, Target, containers, private_path, run, write_json
from microservices_control import db, inventory, lock, offsets, service, snapshot, stop_apps, validate_backup

PARK = "CAMPUS-A"
AREAS = [
    ("ROOM-B", None, "BUILDING", "设备中心"),
    ("ROOM-F", "ROOM-B", "FLOOR", "一层"),
    ("ROOM", "ROOM-F", "AREA", "机房"),
    ("GATE-B", None, "BUILDING", "园区入口"),
    ("GATE-F", "GATE-B", "FLOOR", "地面层"),
    ("GATE", "GATE-F", "AREA", "入口区域"),
    ("OFFICE-B", None, "BUILDING", "办公楼"),
    ("OFFICE-F", "OFFICE-B", "FLOOR", "一层"),
    ("OFFICE", "OFFICE-F", "AREA", "大厅与走廊"),
]
# key, type, label, area, upstream, upstream port, video channel
DEVICES = [
    ("CORE", "SWITCH", "核心交换机", "ROOM", None, None, None),
    ("GATE-SW", "SWITCH", "入口接入交换机", "GATE", "CORE", "1", None),
    ("OFFICE-SW", "SWITCH", "办公楼接入交换机", "OFFICE", "CORE", "2", None),
    ("NVR", "NVR", "录像存储主机", "ROOM", "CORE", "3", None),
    ("GATE-IPC1", "IPC", "入口东侧摄像机", "GATE", "GATE-SW", "1", 1),
    ("GATE-IPC2", "IPC", "入口西侧摄像机", "GATE", "GATE-SW", "2", 2),
    ("OFFICE-IPC1", "IPC", "大厅摄像机", "OFFICE", "OFFICE-SW", "1", 3),
    ("OFFICE-IPC2", "IPC", "东侧走廊摄像机", "OFFICE", "OFFICE-SW", "2", 4),
    ("OFFICE-IPC3", "IPC", "电梯厅摄像机", "OFFICE", "OFFICE-SW", "3", 5),
]
CLEAR = {
    "device_db": "area broker_disconnect_outbox building command_request device device_authentication_attempt device_event device_event_receipt device_fault_position device_runtime_state device_session device_state_history device_state_snapshot device_status_history device_stream_cursor floor inbox_event legacy_location_mapping monitoring_point monitoring_point_binding network_dependency network_link outbox_event power_dependency scenario_run scenario_run_log shedlock video_channel_association".split(),
    "alarm_db": "alarm alarm_device_link alarm_device_version alarm_evidence anomaly anomaly_evidence command_request correlation_candidate fault_applied_position fault_consumer_blocker fault_device_observation fault_health_version fault_observation_cursor fault_pending_review inbox_event incident incident_anomaly_link incident_work_order_gate incident_work_order_projection incident_work_order_reservation issue_work_order_preparation legacy_alarm_mapping outbox_event raw_event topology_checkpoint topology_projection".split(),
    "workflow_db": "acceptance_record inbox_event outbox_event repair_record work_order work_order_comment work_order_device_item work_order_history work_order_operation work_order_operation_device work_order_request workflow_dead_letter workorder_alarm_source workorder_revision".split(),
    "agent_db": "agent_command_outbox agent_run agent_step confirmation_record conversation conversation_message evidence_reference execution_record operation_draft operation_draft_revision tool_call_record".split(),
}
KEEP = {
    "device_db": {"campus", "park", "command_lock", "flyway_schema_history", "camera_connection", "camera_collection_state"},
    "alarm_db": {"command_lock", "flyway_schema_history"},
    "workflow_db": {"command_lock", "flyway_schema_history"},
    "agent_db": {"alembic_version"},
}


def require_target(project):
    if project != "capyiot-ms-experience":
        raise ValueError("Scene maintenance only permits the explicit local experience project")


def reset_sql(tables):
    if any(tables.get("device_db." + name, 0) for name in ("camera_connection", "camera_collection_state")):
        raise ValueError("Physical camera records exist; demo-wide reset is forbidden")
    for schema, names in CLEAR.items():
        actual = {t.split(".", 1)[1] for t in tables if t.startswith(schema + ".")}
        if actual != set(names) | KEEP[schema]:
            raise ValueError("Schema changed; review the explicit cleanup table list first")
    statements = ["SET NAMES utf8mb4", "SET FOREIGN_KEY_CHECKS=0", "START TRANSACTION"]
    statements += ["DELETE FROM " + s + "." + t for s, names in CLEAR.items() for t in names]
    statements += [
        "UPDATE device_db.campus SET topology_version=topology_version+1 WHERE id='CAMPUS-A'",
        "UPDATE device_db.park SET version=version+1 WHERE park_id='CAMPUS-A'",
        "INSERT INTO workflow_db.workorder_revision(campus_id,revision) VALUES('CAMPUS-A',0)",
        "INSERT INTO platform_db.audit_record(actor_type,actor_id,action_code,resource_type,resource_id,park_id,result,source,reason,change_summary) VALUES('SYSTEM','experience-scene-maintenance','ExperienceSceneReset','PARK','CAMPUS-A','CAMPUS-A','SUCCESS','MAINTENANCE','Explicit user-authorized reset; full frozen backup retained','Archived old demonstration assets and workflow records; identities and audit retained')",
        "COMMIT", "SET FOREIGN_KEY_CHECKS=1",
    ]
    return ";\n".join(statements) + ";\n"


def wait_until(predicate, seconds=180):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(2)
    raise TimeoutError("Scene maintenance deadline exceeded; inspect saved state before continuing")


def positions_drained(positions):
    return bool(positions) and all(
        p["offset"] == p["end"] and p["offset"].isdigit()
        or p["offset"] == "-" and p["end"] == "0"
        for p in positions.values()
    )


def archive(target, folder):
    if folder.exists():
        raise ValueError("Use a new reset report directory; never overwrite the backup")
    folder.mkdir(parents=True)
    items = containers(target.project)
    mysql = service(items, "mysql")["id"]
    kafka = service(items, "kafka")["id"]
    before = inventory(mysql)
    reset_sql(before["tables"])
    require_simulated_assets(mysql)
    if db(mysql, "SELECT COUNT(*) FROM device_db.park WHERE park_id<>'CAMPUS-A';").strip() != "0":
        raise ValueError("Another park exists; this cleanup requires an explicit separate design")
    if db(mysql, "SELECT COUNT(*) FROM platform_db.user_access_grant_area;").strip() != "0":
        raise ValueError("Area-scoped grants must be remapped explicitly before deleting areas")
    pending = {
        "agent": "SELECT COUNT(*) FROM agent_db.agent_run WHERE status NOT IN ('SUCCEEDED','FAILED','CANCELLED','EXPIRED');",
        "commands": "SELECT COUNT(*) FROM agent_db.agent_command_outbox WHERE status NOT IN ('SUCCEEDED','FAILED','CANCELLED');",
        "operations": "SELECT COUNT(*) FROM workflow_db.work_order_operation WHERE state NOT IN ('COMMITTED','ABORTED') OR notification_status='PENDING';",
        "reservations": "SELECT COUNT(*) FROM alarm_db.incident_work_order_reservation WHERE status IN ('RESERVED','RECONCILIATION_REQUIRED');",
    }
    if any(db(mysql, query).strip() != "0" for query in pending.values()):
        raise ValueError("Unresolved execution protocol detected; do not erase it")
    write_json(folder / "before.json", {"tables": before["tables"], "openOrdersArchived": db(mysql, "SELECT COUNT(*) FROM workflow_db.work_order WHERE status NOT IN ('CLOSED','CANCELLED');").strip(), "userAuthorizedOldDemoRecordArchive": True})
    # Freeze external publishers first; native consumers/publishers drain existing events.
    external = {"frontend", "gateway", "simulator", "agent-service", "device-ingestion", "emqx"}
    ids = [c["id"] for c in items if c["running"] and c["service"] in external]
    if ids:
        run(["docker", "stop", "--time", "30", *ids])

    def drained():
        pending_outbox = db(mysql, " UNION ALL ".join("SELECT COUNT(*) FROM " + s + ".outbox_event WHERE status<>'SENT'" for s in SCHEMAS if s != "agent_db") + ";")
        positions = offsets(kafka)
        return all(n == "0" for n in pending_outbox.split()) and positions_drained(positions)

    wait_until(drained)
    frozen = stop_apps(target.project)
    snapshot(target, frozen, folder / "backup")
    validate_backup(folder / "backup")
    # No consumer offset or topic reset: old records have been fully consumed.
    if not drained():
        raise ValueError("Backlog appeared during freeze; preserve backup and investigate")
    print("All writers frozen; full backup verified; reset has not run", flush=True)


def reset(target, folder):
    _, backup = validate_backup(folder / "backup")
    bundle = json.loads((folder / "backup/bundle-manifest.json").read_text(encoding="utf8"))
    if bundle["project"] != target.project:
        raise ValueError("Backup belongs to another project")
    items = containers(target.project)
    if any(c["running"] and c["service"] in {*APPS, "frontend", "simulator", "emqx"} for c in items):
        raise ValueError("Every writer must remain frozen after archive")
    mysql = service(items, "mysql")["id"]
    if mysql not in {c["id"] for c in backup["sourceContainers"] if c["service"] == "mysql"}:
        raise ValueError("Backup source database identity differs")
    if not positions_drained(offsets(service(items, "kafka")["id"])):
        raise ValueError("Backlog detected; do not reset")
    before = inventory(mysql)
    require_simulated_assets(mysql)
    if before != backup["inventory"]:
        raise ValueError("Frozen database changed since archive; take a new archive")
    sql = reset_sql(before["tables"])
    db(mysql, sql)
    after = inventory(mysql)
    protected = [t for t in before["tables"] if t.startswith("platform_db.") and t != "platform_db.audit_record"]
    for table in protected:
        if after["checksums"][table] != backup["inventory"]["checksums"][table]:
            raise AssertionError("Protected identity/platform data changed")
    for schema, names in CLEAR.items():
        for table in names:
            expected = 1 if table == "workorder_revision" else 0
            if after["tables"][schema + "." + table] != expected:
                raise AssertionError("Cleanup count mismatch")
    # Reuse the signing/auth infrastructure; credentials for removed devices remain archived.
    old = target.bundle / "video-devices.json"
    if old.exists():
        old.replace(folder / "archived-video-devices.json")
    write_json(old, [])
    write_json(folder / "reset.json", {"passed": True, "backupSqlSha256": backup["sqlSha256"], "accountsAndPermissionsPreserved": True, "auditHistoryPreserved": True, "oldBusinessRecordsArchived": True, "consumerOffsetsReset": False, "volumesDeleted": False, "tablesAfter": after["tables"]})
    print("Frozen backup verified; old demonstration records archived and cleared; identities/audit preserved", flush=True)


class Api:
    def __init__(self, target):
        self.base = "https://localhost:" + target.values["MS_HTTPS_PORT"] + "/api/v1"
        self.tls = ssl.create_default_context(cafile=target.bundle / "pki/edge/ca.pem")
        self.token = None
        password = (target.bundle / "secrets/demo-admin-password").read_text(encoding="utf8")
        self.token = self.call("/auth/login", {"loginName": "supervisor", "password": password})["accessToken"]

    def call(self, path, body=None, method=None, key=None):
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        if key:
            headers["Idempotency-Key"] = "scene-" + str(uuid.uuid5(uuid.NAMESPACE_URL, key))
        request = Request(self.base + path, headers=headers, data=None if body is None else json.dumps(body).encode(), method=method)
        try:
            with urlopen(request, context=self.tls, timeout=25) as response:
                return json.load(response)["data"]
        except HTTPError as error:
            raise RuntimeError("Scene API " + path.split("?")[0] + " HTTP " + str(error.code)) from None


def require_simulated_assets(mysql):
    if db(mysql, "SELECT COUNT(*) FROM device_db.device WHERE managed_source<>'SIMULATOR';").strip() != "0":
        raise ValueError("Non-simulator assets exist; demo-wide reset is forbidden")


def provision(target, folder):
    folder.mkdir(parents=True, exist_ok=True)
    api = Api(target)
    config_file = target.bundle / "video-devices.json"
    saved = {d["assetCode"]: d for d in json.loads(config_file.read_text(encoding="utf8"))}
    try:
        existing_areas = api.call("/areas?parkId=" + PARK)
        if any(not a["areaCode"].startswith("SCENE-") for a in existing_areas):
            raise ValueError("Archive/reset old scene explicitly before provisioning")
        areas = {}
        for key, parent, kind, label in AREAS:
            code = "SCENE-" + key
            row = next((a for a in existing_areas if a["areaCode"] == code), None)
            if not row:
                body = {"parkId": PARK, "parentAreaId": areas[parent]["areaId"] if parent else None, "areaType": kind, "areaCode": code, "name": label}
                created = api.call("/areas", body, key="area/" + key)
                row = {**body, **created}
            if row["name"] != label or row["areaType"] != kind or row.get("parentAreaId") != (areas[parent]["areaId"] if parent else None):
                raise ValueError("Scene area differs; review the intentional change")
            areas[key] = row
        inventory = api.call("/devices?parkId=" + PARK + "&size=100")
        expected = {"SCENE-" + d[0] for d in DEVICES}
        if inventory["total"] > 9 or any(d["assetCode"] not in expected for d in inventory["items"]):
            raise ValueError("Unexpected assets exist; no automatic deletion during provision")
        current = {d["assetCode"]: d for d in inventory["items"]}
        if any(d.get("managedSource") != "SIMULATOR" for d in current.values()):
            raise ValueError("Scene contains non-simulator assets; refusing to provision simulator credentials")
        devices = {}
        for key, kind, label, area, upstream, port, channel in DEVICES:
            code = "SCENE-" + key
            row = current.get(code)
            if not row:
                result = api.call("/devices", {"assetCode": code, "deviceType": kind, "name": label, "areaId": areas[area]["areaId"], "manufacturer": "CapyIoT Simulator", "model": "Virtual " + kind, "capabilities": {"poeInput": True} if kind == "IPC" else {"poeOutput": True} if key.endswith("-SW") else {}, "criticality": "HIGH" if kind in {"SWITCH", "NVR"} else "NORMAL"}, key="device/" + key)
                row = result["device"]
                if not result.get("deviceSecret"):
                    raise ValueError("Recover saved one-time credential; no automatic rotation")
                saved[code] = {"deviceId": row["deviceId"], "assetCode": code, "deviceType": kind, "deviceSecret": result["deviceSecret"]}
                write_json(config_file, list(saved.values()))
            if code not in saved or saved[code]["deviceId"] != row["deviceId"]:
                raise ValueError("Saved scene credential missing or mismatched")
            if row["name"] != label or row["deviceType"] != kind or row["areaId"] != areas[area]["areaId"]:
                raise ValueError("Scene asset differs; refusing silent overwrite")
            if row["assetStatus"] == "REGISTERED":
                row = api.call("/devices/" + row["deviceId"], {"assetStatus": "IN_SERVICE", "expectedVersion": row["version"]}, method="PATCH", key="commission/" + key)
            if row["assetStatus"] != "IN_SERVICE":
                raise ValueError("A stopped/retired asset needs explicit operator review")
            devices[key] = saved[code]
        points = api.call("/monitoring-points?parkId=" + PARK)
        for key, kind, label, area, upstream, port, channel in DEVICES:
            d = devices[key]
            if upstream:
                api.call("/network-dependencies", {"upstreamSwitchId": devices[upstream]["deviceId"], "downstreamDeviceId": d["deviceId"], "upstreamPortRef": port, "reason": "固定园区体验场景：登记网络连接"}, key="network/" + key)
                d["upstreamDeviceId"] = devices[upstream]["deviceId"]
            if kind == "IPC":
                point = next((p for p in points if p["pointCode"] == "SCENE-POINT-" + key), None)
                point = point or api.call("/monitoring-points", {"pointCode": "SCENE-POINT-" + key, "name": label.removesuffix("摄像机"), "areaId": areas[area]["areaId"]}, key="point/" + key)
                bindings = api.call("/monitoring-points/" + point["monitoringPointId"] + "/bindings")
                binding = next((b for b in bindings if b.get("validTo") is None), None)
                if binding and binding["ipcDeviceId"] != d["deviceId"]:
                    raise ValueError("Point bound to another camera")
                if not binding:
                    detail = api.call("/devices/" + d["deviceId"])
                    api.call("/monitoring-points/" + point["monitoringPointId"] + "/bindings", {"ipcDeviceId": d["deviceId"], "reason": "固定园区体验场景：绑定监控点", "expectedPointVersion": point["version"], "expectedDeviceVersion": detail["version"]}, key="binding/" + key)
                d["monitoringPointId"] = point["monitoringPointId"]
                api.call("/power-dependencies", {"poeSwitchId": devices[upstream]["deviceId"], "ipcDeviceId": d["deviceId"], "poePort": port, "reason": "固定园区体验场景：登记供电连接"}, key="power/" + key)
                api.call("/video-channel-associations", {"nvrDeviceId": devices["NVR"]["deviceId"], "ipcDeviceId": d["deviceId"], "channelNo": channel, "reason": "固定园区体验场景：登记录像通道"}, key="video/" + key)
            if kind == "SWITCH":
                d["switchPorts"] = [spec[5] for spec in DEVICES if spec[4] == key]
                d["poePorts"] = d["switchPorts"] if key.endswith("-SW") else []
            if kind == "NVR":
                d["recordingChannels"] = [{"channelNo": spec[6], "ipcDeviceId": devices[spec[0]]["deviceId"]} for spec in DEVICES if spec[1] == "IPC"]
            write_json(config_file, list(devices.values()))
        write_json(folder / "scene.json", {"parkId": PARK, "assets": [{k: v for k, v in d.items() if k != "deviceSecret"} for d in devices.values()], "areas": areas, "networkEdges": 8, "powerEdges": 5, "videoEdges": 5, "defaultScenario": "steady", "faultSwitch": "SCENE-GATE-SW"})
        print("Fixed scene provisioned through public APIs: nine assets, nine area nodes, eight network edges, five power/video edges", flush=True)
    finally:
        api.call("/auth/logout", {})


def validate_simulator_config(config, devices):
    """A retired placeholder may be replaced by a physical asset; never publish for it."""
    known = {"SCENE-" + d[0] for d in DEVICES}
    active = {d["assetCode"]: d["deviceId"] for d in devices
              if d.get("managedSource") == "SIMULATOR" and d.get("assetStatus") == "IN_SERVICE"}
    configured = {d["assetCode"]: d["deviceId"] for d in config}
    if not active or not set(active).issubset(known) or configured != active or len(configured) != len(config):
        raise ValueError("Simulator config must match the park's active simulation assets exactly")


def compose_scene(target, scenario, seconds):
    args = ["--scenario", scenario, "--interval-ms", "5000"]
    if scenario == "switch-outage":
        args += ["--fault-switch", "SCENE-GATE-SW", "--fault-seconds", str(seconds)]
    override = target.bundle / "experience-scene.compose.json"
    write_json(override, {"services": {"simulator": {"command": args}}})
    return target.compose("-f", str(override), "--profile", "public", "--profile", "ingress", "--profile", "simulation", "up", "-d", "--no-deps", "--no-build", "simulator", active=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["archive", "reset", "provision", "steady", "fault"])
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", required=True, type=Path)
    parser.add_argument("--report-dir", required=True, type=Path)
    parser.add_argument("--fault-seconds", type=int, default=60)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    require_target(args.project)
    if not args.execute:
        raise ValueError("Mutations require --execute; reset archives all old demo business records including open orders")
    if not 30 <= args.fault_seconds <= 600:
        raise ValueError("Fault demonstration is bounded to 30–600 seconds")
    target = Target(args.project, ROOT / "compose.microservices.yml", args.env_file)
    target.preflight()
    if target.values["MS_HTTP_PORT"] != "8088" or target.values["MS_HTTPS_PORT"] != "8443":
        raise ValueError("Experience endpoint identity differs")
    folder = private_path(args.report_dir)
    if target.bundle == folder or target.bundle in folder.parents or folder in target.bundle.parents:
        raise ValueError("Keep reports and credentials in separate directories")
    with lock(target.bundle):
        if args.action == "archive":
            archive(target, folder)
        elif args.action == "reset":
            reset(target, folder)
        elif args.action == "provision":
            provision(target, folder)
        else:
            config = json.loads((target.bundle / "video-devices.json").read_text(encoding="utf8"))
            api = Api(target)
            try:
                devices = api.call("/devices?parkId=" + PARK + "&size=100")["items"]
                validate_simulator_config(config, devices)
            finally:
                api.call("/auth/logout", {})
            run(compose_scene(target, "steady" if args.action == "steady" else "switch-outage", args.fault_seconds))
            time.sleep(3)
            live = [c for c in containers(target.project) if c["service"] == "simulator" and c["running"]]
            if len(live) != 1:
                raise RuntimeError("Scene simulator exited during startup; inspect logs and explicitly restore steady mode")
            print("Scene simulator started: " + args.action + "; no model invocation", flush=True)


if __name__ == "__main__":
    main()
