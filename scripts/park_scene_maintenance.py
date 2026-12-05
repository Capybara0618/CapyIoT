"""Back up and prune recovered, unassigned simulation noise in the local park.

Keeps the complete park, physical bindings, accounts, work orders, Agent records,
and transport ledgers. Does not reset topics, offsets, credentials or projections.
"""
import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from experience_scene import require_target, positions_drained, wait_until
from microservices_common import ROOT, SCHEMAS, Target, containers, private_path, run, write_json
from microservices_control import db, service, inventory, offsets, snapshot, stop_apps, validate_backup, lock

PARK = "CAMPUS-A"
CHANGED = {"alarm_db." + t for t in (
    "incident", "incident_anomaly_link", "incident_work_order_gate", "correlation_candidate",
    "anomaly", "anomaly_evidence",
)} | {"platform_db.audit_record"}


def quoted(ids):
    if not ids or any(not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", i) for i in ids):
        raise ValueError("Expected a nonempty explicit list of validated record IDs")
    return ",".join("'" + i + "'" for i in ids)


def cutoff_value(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("The maintenance cutoff requires a time zone")
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")[:23]


def plan(mysql, cutoff):
    at = cutoff_value(cutoff)
    # Never remove records beneath an in-progress action or a historical work order.
    incidents = db(mysql, f"""
SELECT i.incident_id FROM alarm_db.incident i
WHERE i.park_id='{PARK}' AND i.created_at<='{at}' AND i.created_by='fault-correlation'
AND i.status IN ('PENDING_REVIEW','REJECTED','NO_DISPATCH')
AND EXISTS(SELECT 1 FROM alarm_db.incident_anomaly_link l WHERE l.incident_id=i.incident_id)
AND NOT EXISTS(SELECT 1 FROM alarm_db.incident_anomaly_link l
 LEFT JOIN alarm_db.anomaly a ON a.anomaly_id=l.anomaly_id
 LEFT JOIN device_db.device d ON d.id=a.device_id
 WHERE l.incident_id=i.incident_id AND (a.status NOT IN ('RECOVERED','DISMISSED') OR d.managed_source IS NULL OR d.managed_source<>'SIMULATOR'))
AND NOT EXISTS(SELECT 1 FROM workflow_db.work_order w WHERE w.incident_id=i.incident_id)
AND NOT EXISTS(SELECT 1 FROM workflow_db.work_order_operation w WHERE w.incident_id=i.incident_id)
AND NOT EXISTS(SELECT 1 FROM alarm_db.incident_work_order_reservation r WHERE r.incident_id=i.incident_id)
AND NOT EXISTS(SELECT 1 FROM alarm_db.issue_work_order_preparation p WHERE p.incident_id=i.incident_id)
AND NOT EXISTS(SELECT 1 FROM alarm_db.incident_work_order_projection p WHERE p.incident_id=i.incident_id)
AND NOT EXISTS(SELECT 1 FROM alarm_db.legacy_alarm_mapping m WHERE m.target_id=i.incident_id)
ORDER BY i.incident_id;
""").split()
    excluded_links = "" if not incidents else " AND l.incident_id NOT IN (" + quoted(incidents) + ")"
    anomalies = db(mysql, f"""
SELECT a.anomaly_id FROM alarm_db.anomaly a JOIN device_db.device d ON d.id=a.device_id
WHERE a.park_id='{PARK}' AND a.created_at<='{at}' AND a.status IN ('RECOVERED','DISMISSED')
AND d.managed_source='SIMULATOR'
AND NOT EXISTS(SELECT 1 FROM alarm_db.incident_anomaly_link l WHERE l.anomaly_id=a.anomaly_id {excluded_links})
AND NOT EXISTS(SELECT 1 FROM alarm_db.legacy_alarm_mapping m WHERE m.target_id=a.anomaly_id)
ORDER BY a.anomaly_id;
""").split()
    # A retained interval must not lose the previous interval it references.
    parents = [line.split("\t") for line in db(mysql, "SELECT anomaly_id,previous_anomaly_id FROM alarm_db.anomaly WHERE previous_anomaly_id IS NOT NULL;").splitlines()]
    candidates = set(anomalies)
    while True:
        retained_parents = {parent for child, parent in parents if child not in candidates}
        next_ids = candidates - retained_parents
        if next_ids == candidates:
            break
        candidates = next_ids
    return {"parkId": PARK, "cutoff": cutoff, "incidents": incidents, "anomalies": sorted(candidates)}


def cleanup_sql(selected):
    parts = ["SET NAMES utf8mb4", "START TRANSACTION"]
    if selected["incidents"]:
        ids = quoted(selected["incidents"])
        for table in ("correlation_candidate", "incident_anomaly_link", "incident_work_order_gate"):
            parts.append(f"DELETE FROM alarm_db.{table} WHERE incident_id IN ({ids})")
        parts.append(f"DELETE FROM alarm_db.incident WHERE incident_id IN ({ids})")
    if selected["anomalies"]:
        ids = quoted(selected["anomalies"])
        parts.append(f"DELETE FROM alarm_db.anomaly_evidence WHERE anomaly_id IN ({ids})")
        parts.append(f"DELETE FROM alarm_db.anomaly WHERE anomaly_id IN ({ids})")
    parts.append("INSERT INTO platform_db.audit_record(actor_type,actor_id,action_code,resource_type,resource_id,park_id,result,source,reason,change_summary) VALUES('SYSTEM','park-scene-maintenance','ParkSimulationNoisePruned','PARK','CAMPUS-A','CAMPUS-A','SUCCESS','MAINTENANCE','User-authorized cleanup of recovered, unassigned simulation history; frozen backup retained','Park assets, real camera, work orders, Agent and message positions preserved')")
    parts.append("COMMIT")
    return ";\n".join(parts) + ";\n"


def assert_no_native_collector():
    import os
    import subprocess
    if os.name == "nt":
        result = subprocess.run(["powershell", "-NoProfile", "-Command",
            "@(Get-CimInstance Win32_Process -Filter \"Name = 'java.exe'\" | Where-Object { $_.CommandLine -like '*camera-collector*' }).Count"],
            capture_output=True, text=True, check=True)
        if result.stdout.strip() != "0":
            raise ValueError("Stop the native camera collector before freezing writers")


def drained(mysql, kafka):
    pending = db(mysql, " UNION ALL ".join("SELECT COUNT(*) FROM " + s + ".outbox_event WHERE status<>'SENT'" for s in SCHEMAS if s != "agent_db") + ";")
    return all(v == "0" for v in pending.split()) and positions_drained(offsets(kafka))


def archive(target, folder, cutoff):
    if folder.exists():
        raise ValueError("Use a new archive directory")
    assert_no_native_collector()
    folder.mkdir(parents=True)
    items = containers(target.project)
    mysql, kafka = service(items, "mysql")["id"], service(items, "kafka")["id"]
    # Agent is not being changed; exclude dangling references to its saved evidence.
    if db(mysql, "SELECT COUNT(*) FROM agent_db.conversation;").strip() != "0":
        raise ValueError("Saved Agent references require a separate reference review")
    external = {"frontend", "gateway", "simulator", "agent-service", "device-ingestion", "emqx"}
    ids = [c["id"] for c in items if c["running"] and c["service"] in external]
    if ids:
        run(["docker", "stop", "--time", "30", *ids])
    wait_until(lambda: drained(mysql, kafka))
    frozen = stop_apps(target.project)
    backup = snapshot(target, frozen, folder / "backup")
    validate_backup(folder / "backup")
    # Native secrets are private backup material, never included in public reports.
    import shutil
    for name in ("credentials",):
        source = ROOT / "var/camera-local" / name
        if source.exists():
            shutil.copytree(source, folder / "native-camera" / name)
    source = ROOT / "var/camera-local/config.json"
    if source.exists():
        (folder / "native-camera").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, folder / "native-camera/config.json")
    selected = plan(mysql, cutoff)
    write_json(folder / "plan.json", selected)
    write_json(folder / "archive.json", {"backupSqlSha256": backup["sqlSha256"], "frozen": True})
    print("Frozen park backup saved; cleanup plan prepared; no records deleted", flush=True)


def prune(target, folder):
    assert_no_native_collector()
    _, backup = validate_backup(folder / "backup")
    manifest = json.loads((folder / "backup/bundle-manifest.json").read_text(encoding="utf-8"))
    if manifest["project"] != target.project:
        raise ValueError("Backup belongs to another project")
    items = containers(target.project)
    if any(c["running"] and c["service"] not in {"mysql", "redis", "kafka", "prometheus", "grafana", "jaeger", "model-fixture"} for c in items):
        raise ValueError("Application and ingress writers must remain frozen")
    mysql, kafka = service(items, "mysql")["id"], service(items, "kafka")["id"]
    if mysql not in {c["id"] for c in backup["sourceContainers"] if c["service"] == "mysql"}:
        raise ValueError("Database container differs from the backup")
    if inventory(mysql) != backup["inventory"] or not drained(mysql, kafka):
        raise ValueError("Frozen state changed; take a new archive")
    selected = json.loads((folder / "plan.json").read_text(encoding="utf-8"))
    if selected != plan(mysql, selected["cutoff"]):
        raise ValueError("Cleanup candidates changed")
    db(mysql, cleanup_sql(selected))
    after = inventory(mysql)
    for table, checksum in backup["inventory"]["checksums"].items():
        if table not in CHANGED and after["checksums"].get(table) != checksum:
            raise AssertionError("Protected table changed: " + table)
    if offsets(kafka) != backup["offsets"]:
        raise AssertionError("Consumer positions changed")
    write_json(folder / "cleanup.json", {"passed": True, "removedIncidents": len(selected["incidents"]), "removedAnomalies": len(selected["anomalies"]), "protectedTablesUnchanged": True, "consumerOffsetsUnchanged": True, "backupSqlSha256": backup["sqlSha256"]})
    print("Recovered simulation noise pruned; park, physical device and business infrastructure retained", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["archive", "prune"])
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", required=True, type=Path)
    parser.add_argument("--report-dir", required=True, type=Path)
    parser.add_argument("--cutoff", required=True, help="ISO-8601 timestamp with timezone")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    require_target(args.project)
    cutoff_value(args.cutoff)
    if not args.execute:
        raise ValueError("Explicit maintenance execution required")
    target = Target(args.project, ROOT / "compose.microservices.yml", args.env_file)
    folder = private_path(args.report_dir)
    if folder == target.bundle or folder in target.bundle.parents or target.bundle in folder.parents:
        raise ValueError("Archive must be separate from the deployment bundle")
    with lock(target.bundle):
        if args.action == "archive":
            archive(target, folder, args.cutoff)
        else:
            prune(target, folder)


if __name__ == "__main__":
    main()
