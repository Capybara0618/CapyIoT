"""Repeatable, read-only timings after optional fixtures in an isolated verification target.

Never uses the developer .env or a real model. Raw measurements stay in ignored var/.
Run old and new images sequentially against the same retained database and resources.
"""
import argparse
import concurrent.futures
import json
import math
import re
import ssl
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from microservices_common import Target, containers, run, write_json
from microservices_control import db, service


def seed(mysql):
    # These inert fixtures are not provisioned devices and cannot authenticate.
    for n in (0, 120, 1000):
        park, area, user = f"UE-PERF-{n}", f"UE-AREA-{n}", f"UE-USER-{n}"
        sql = [f"INSERT IGNORE INTO device_db.campus(id,name) VALUES('{park}','UE benchmark');",
               f"INSERT IGNORE INTO device_db.park(park_id,park_code,name) VALUES('{park}','{park}','UE benchmark');",
               f"INSERT IGNORE INTO device_db.area(id,name,park_id,area_type,area_code) VALUES('{area}','UE benchmark','{park}','BUILDING','{area}');",
               f"INSERT IGNORE INTO platform_db.app_user(user_id,login_name,display_name) VALUES('{user}','ue-perf-{n}','UE benchmark');",
               f"INSERT IGNORE INTO platform_db.user_credential(user_id,password_hash) SELECT '{user}',c.password_hash FROM platform_db.user_credential c JOIN platform_db.app_user u ON u.user_id=c.user_id WHERE u.login_name='supervisor';",
               f"INSERT IGNORE INTO platform_db.user_access_grant(grant_id,user_id,role_code,scope_type,park_id,scope_key_hash,granted_by) VALUES('UE-GRANT-{n}','{user}','OPS_SUPERVISOR','PARK','{park}',SHA2('{park}',256),'UE-TEST');"]
        for i in range(n):
            ident = f"UE-{n}-{i:04}"
            order = 9000000 + n * 10000 + i
            sql.extend([
                f"INSERT IGNORE INTO device_db.device(id,campus_id,device_code,type,device_type,name,enabled,area_id,password_hash,asset_status) VALUES('{ident}','{park}','{ident}','IPC','IPC','{ident}',FALSE,'{area}','inert-benchmark-fixture','REGISTERED');",
                f"INSERT IGNORE INTO device_db.device_runtime_state(device_id) VALUES('{ident}');",
                f"INSERT IGNORE INTO device_db.device_event(event_id,campus_id,device_id,event_type,session_epoch,seq,occurred_at,received_at,trace_id,source,processing_status,payload_json,envelope_hash,kafka_partition,kafka_offset) VALUES('{ident}','{park}','{ident}','heartbeat',0,0,'2026-11-01','2026-11-01','ue-benchmark','MQTT','APPLIED','{{}}',REPEAT('0',64),0,0);",
                f"INSERT IGNORE INTO alarm_db.anomaly(anomaly_id,park_id,subject_kind,subject_id,device_id,anomaly_type,resource_key,status,severity,first_observed_at,last_observed_at) VALUES('{ident}','{park}','DEVICE','{ident}','{ident}','DEVICE_CONNECTION_LOST','device','ACTIVE','FAULT','2026-11-01','2026-11-01');",
                f"INSERT IGNORE INTO alarm_db.incident(incident_id,incident_no,park_id,title,status,priority,priority_reason,impact_snapshot_json,opened_at,created_by) VALUES('{ident}','{ident}','{park}','{ident}','PENDING_REVIEW','P3','benchmark','{{}}','2026-11-01','UE-TEST');",
                f"INSERT IGNORE INTO alarm_db.incident_anomaly_link(link_id,incident_id,anomaly_id,relation_kind,confidence,linked_at,linked_by,evidence_json) VALUES('{ident}','{ident}','{ident}','PRIMARY',1,'2026-11-01','UE-TEST','[]');",
                f"INSERT IGNORE INTO alarm_db.incident_work_order_gate(incident_id) VALUES('{ident}');",
                f"INSERT IGNORE INTO workflow_db.work_order(id,campus_id,source_business_key,title,priority,status,created_by,work_order_no,source_type,description,work_category,expected_result) VALUES({order},'{park}','{ident}','{ident}','P3','OPEN','UE-TEST','{ident}','MANUAL','benchmark','benchmark','benchmark');",
                f"INSERT IGNORE INTO workflow_db.work_order_device_item(item_id,work_order_id,device_id,asset_code_snapshot,device_name_snapshot,device_type_snapshot,area_id_snapshot,device_role,issue_description) VALUES('{ident}',{order},'{ident}','{ident}','{ident}','IPC','{area}','MAIN','benchmark');",
            ])
        sql.append(f"UPDATE device_db.device_event SET schema_version='1',stream_key='heartbeat',sequence_no=0 WHERE campus_id='{park}' AND event_id=device_id AND schema_version IS NULL;")
        db(mysql, "START TRANSACTION;\n" + "\n".join(sql) + "\nCOMMIT;")
        # Verify INSERT IGNORE did not silently produce a partial dataset.
        for table, column in (("device_db.device", "campus_id"), ("alarm_db.incident", "park_id"), ("workflow_db.work_order", "campus_id")):
            assert int(db(mysql, f"SELECT COUNT(*) FROM {table} WHERE {column}='{park}'").strip()) == n


def summarize(samples):
    ordered = sorted(s["ms"] for s in samples)
    return {"samples": len(samples), "p50Ms": ordered[math.ceil(len(ordered)*.5)-1],
            "p95Ms": ordered[math.ceil(len(ordered)*.95)-1],
            "errors": sum(not s["ok"] for s in samples), "raw": samples}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--project", required=True)
    p.add_argument("--env-file", type=Path, required=True)
    p.add_argument("--report-dir", type=Path, required=True)
    p.add_argument("--variant", choices=("baseline", "current"), required=True)
    p.add_argument("--seed", action="store_true")
    p.add_argument("--samples", type=int, default=40)
    p.add_argument("--paths", nargs="+", choices=("devices", "events", "incidents", "workorders", "summary", "areas"))
    a = p.parse_args()
    if not a.project.startswith("capyiot-ms-verify-") or not 20 <= a.samples <= 200:
        p.error("Use an isolated verification project and 20–200 samples")
    target = Target(a.project, Path("compose.microservices.yml"), a.env_file, verification=True)
    target.preflight()
    if target.manifest["modelMode"] != "offline":
        raise ValueError("Offline fixture target required")
    folder = a.report_dir.resolve()
    if folder.exists() or not folder.is_relative_to(Path("var").resolve()):
        raise ValueError("Choose a new report path under ignored var/")
    folder.mkdir(parents=True)
    mysql = service(containers(a.project), "mysql")["id"]
    device = service(containers(a.project), "device-service")["id"]
    def cache_counters():
        exposition = run(["docker", "exec", device, "curl", "-fsS", "--max-time", "5", "--cacert", "/run/secrets/internal-ca.pem", "https://device-service:8082/actuator/prometheus"]).decode()
        return {match[0]: float(match[1]) for match in re.findall(r'^capyiot_read_cache_total\{result="([^"]+)"\} ([0-9.eE+\-]+)$', exposition, re.MULTILINE)}
    if a.seed:
        seed(mysql)
    password = (target.bundle / "secrets/demo-admin-password").read_text(encoding="utf8").strip()
    context = ssl.create_default_context(cafile=target.bundle / "pki/edge/ca.pem")
    base = "https://localhost:" + target.values["MS_HTTPS_PORT"] + "/api/v1"
    def call(path, token=None, body=None):
        headers = {"Content-Type": "application/json"}
        if token: headers["Authorization"] = "Bearer " + token
        req = Request(base + path, data=json.dumps(body).encode() if body is not None else None, headers=headers)
        with urlopen(req, context=context, timeout=30) as response:
            return json.load(response)["data"], dict(response.headers)
    report = {"variant": a.variant, "startedAt": datetime.now(timezone.utc).isoformat(),
              "samplesPerCase": a.samples, "dataset": "0/120/1000 devices, events, anomalies, incidents and single-device manual orders; inert SQL fixtures",
              "environment": json.loads(run(["docker", "info", "--format", '{{json .MemTotal}}']).decode()),
              "engineCpus": int(run(["docker", "info", "--format", '{{.NCPU}}']).decode()),
              "schemaPolicy": "same retained database including current additive indexes, old application jars from 49a0b94; no concurrent old/new stacks",
              "containers": [{"service": c["service"], "image": json.loads(run(["docker", "inspect", c["id"]]).decode())[0]["Image"], "memoryBytes":json.loads(run(["docker", "inspect", c["id"]]).decode())[0]["HostConfig"]["Memory"]} for c in containers(a.project) if c["running"]],
              "cases": []}
    for n in (0, 120, 1000):
        token = call("/auth/login", body={"loginName": f"ue-perf-{n}", "password": password})[0]["accessToken"]
        for path in ("/devices?page=1&size=20", "/events?page=1&size=20", "/incidents?page=1&size=20", "/workorders?page=1&size=20", "/devices/summary", "/areas?parkId=UE-PERF-" + str(n)):
            endpoint = "summary" if path == "/devices/summary" else path.split("?")[0].lstrip("/")
            if a.paths and endpoint not in a.paths:
                continue
            def sample(_):
                started = time.perf_counter()
                try:
                    data, headers = call(path, token)
                    headers = {key.lower(): value for key, value in headers.items()}
                    ok = data.get("total") == n if isinstance(data, dict) and "total" in data else True
                    return {"ms": round((time.perf_counter()-started)*1000,3), "ok": ok,
                            "generatedAt": headers.get("x-capyiot-generated-at"), "stale": headers.get("x-capyiot-stale")}
                except (HTTPError, TimeoutError, OSError) as error:
                    return {"ms": round((time.perf_counter()-started)*1000,3), "ok": False, "error": getattr(error,"code",type(error).__name__)}
            first = sample(0)
            for concurrency in (1, 4):
                selects = "SELECT COALESCE(SUM(COUNT_STAR),0) FROM performance_schema.events_statements_summary_by_user_by_event_name WHERE USER IS NOT NULL AND USER<>'root' AND EVENT_NAME='statement/sql/select'"
                before = int(db(mysql, selects).strip())
                cache_before = cache_counters()
                with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
                    result = summarize(list(pool.map(sample, range(a.samples))))
                after = int(db(mysql, selects).strip())
                cache_after = cache_counters()
                result.update({"devices": n, "path": path, "concurrency": concurrency, "first": first})
                result["observedAppSelects"] = after-before
                result["cacheCounters"] = {key: cache_after.get(key,0)-cache_before.get(key,0) for key in cache_after.keys() | cache_before.keys()}
                result["sqlCounterScope"] = "all non-root MySQL users during sample window, includes service background reads"
                report["cases"].append(result)
                write_json(folder / "api.json", report)
        call("/auth/logout", token, {})
    report["finishedAt"] = datetime.now(timezone.utc).isoformat()
    write_json(folder / "api.json", report)
    print("Measurements saved privately: " + str(folder / "api.json"))


if __name__ == "__main__":
    main()
