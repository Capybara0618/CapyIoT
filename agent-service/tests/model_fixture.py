"""Offline model metadata fixture; no real model, generation or API key required."""

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def current_exchange(messages):
    """Ignore completed turns and request-scoped notices during fixture tool loops."""
    start = next(
        (i + 1 for i in range(len(messages) - 1, -1, -1)
         if messages[i]["role"] == "assistant" and not messages[i].get("tool_calls")),
        0,
    )
    current = messages[start:]
    intent = next(
        (str(m.get("content", "")) for m in current if m["role"] == "user"), ""
    )
    return intent, [json.loads(m["content"]) for m in current if m["role"] == "tool"]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        body = json.dumps({"data": [{"id": "offline-fixture"}]}).encode()
        self.send_response(200 if self.path == "/models" else 404)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        intent, results = current_exchange(request["messages"])
        draft_mode = "draft-fixture" in intent
        if "slow-fixture" in intent:
            time.sleep(5)
        if "fail-fixture" in intent:
            self.send_response(503)
            self.end_headers()
            return
        by_name = {result["toolName"]: result for result in results}
        devices = by_name.get("query_devices", {}).get("data", {}).get("items", [])
        root = next(
            (item["deviceId"] for item in devices if item["deviceType"] == "SWITCH"),
            "missing-switch",
        )
        ipc = next(
            (item["deviceId"] for item in devices if item["deviceType"] == "IPC"), "missing-ipc"
        )
        incidents = by_name.get("query_incidents", {}).get("data", {}).get("items", [])
        incident = incidents[0]["incidentId"] if incidents else "missing-incident"
        sequence = [
            ("query_devices", {"keyword": "VIDEO"}),
            ("query_incidents", {}),
            ("get_device_detail", {"deviceId": root}),
            ("get_incident_detail", {"incidentId": incident}),
            ("get_topology_context", {"deviceId": root}),
            ("get_device_status_history", {"deviceId": ipc}),
            ("query_anomalies", {"deviceId": root, "severity": "FAULT"}),
            ("query_work_orders", {"deviceId": root}),
            ("get_maintenance_history", {"deviceId": root}),
        ]
        if draft_mode:
            import re

            incident_match = re.search(r"INCIDENT ([A-Za-z0-9_-]+)", intent)
            evidence = [
                ref["evidenceId"]
                for result in results
                for ref in result.get("evidenceReferences", [])
            ]
            sequence = [("query_devices", {"keyword": "VIDEO"})]
            if incident_match:
                sequence.append(("get_incident_detail", {"incidentId": incident_match.group(1)}))
            else:
                # A directory match is not dispatch evidence. Exercise the same
                # per-device detail requirement as a real manual draft.
                sequence.extend(
                    ("get_device_detail", {"deviceId": device_id}) for device_id in (root, ipc)
                )
            sequence.append(
                (
                    "prepare_work_order",
                    {
                        "sourceType": "INCIDENT" if incident_match else "MANUAL",
                        "incidentId": incident_match.group(1) if incident_match else None,
                        "deviceItems": [
                            {
                                "deviceId": root,
                                "deviceRole": "MAIN",
                                "issueDescription": "交换机连接异常待排查",
                            },
                            {
                                "deviceId": ipc,
                                "deviceRole": "RELATED",
                                "issueDescription": "关联摄像机录像核查",
                            },
                        ],
                        "title": "A区视频设备维修草稿",
                        "description": "根据模拟设备状态核查网络连接与供电，实际原因待现场确认",
                        "expectedResult": "设备连接恢复并核查录像",
                        "workCategory": "设备故障维修",
                        "priority": None if incident_match else "P3",
                        "evidenceReferenceIds": evidence,
                    },
                )
            )
        if len(results) < len(sequence):
            name, arguments = sequence[len(results)]
        else:
            name = next(
                tool["function"]["name"]
                for tool in request["tools"]
                if tool["function"]["name"]
                not in {
                    "query_devices",
                    "query_incidents",
                    "get_device_detail",
                    "get_incident_detail",
                    "get_topology_context",
                    "get_device_status_history",
                    "query_anomalies",
                    "query_work_orders",
                    "get_maintenance_history",
                    "prepare_work_order",
                }
            )

            def selected(tool, kind):
                return [
                    {**field, "evidenceId": ref["evidenceId"]}
                    for ref in by_name[tool]["evidenceReferences"]
                    for field in ref["observations"]
                    if field["kind"] == kind
                ][:1]

            findings = selected("query_devices", "CONNECTIVITY")
            if draft_mode:
                ready = by_name["prepare_work_order"]["status"] == "SUCCEEDED"
                arguments = {
                    "findings": findings,
                    "actions": ["REVIEW_DRAFT"] if ready else ["CHECK_HANDLING"],
                    "gaps": ["ROOT"] if ready else ["DRAFT"],
                }
            else:
                arguments = {
                    "findings": findings
                    + selected("get_incident_detail", "ROOT_CAUSE")
                    + selected("get_topology_context", "COMMON_UPSTREAM"),
                    "actions": ["REVIEW_TOPOLOGY"],
                    "gaps": ["ROOT"],
                }
        body = json.dumps(
            {
                "id": "offline-query-fixture",
                "object": "chat.completion",
                "created": 1,
                "model": "offline-fixture",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call-" + str(len(results)),
                                    "type": "function",
                                    "function": {
                                        "name": name,
                                        "arguments": json.dumps(arguments, ensure_ascii=False),
                                    },
                                }
                            ],
                        },
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8099), Handler).serve_forever()
