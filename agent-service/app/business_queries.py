"""Read-only tool contracts and projections shared by the MCP service and Agent."""

import json
from datetime import datetime

from app import tool_schemas as s
from app.errors import ServiceError

CONTRACTS = {
    "query_devices": (
        s.QueryDevices,
        s.Page[s.Device],
        "device",
        "按名称或资产编码定位设备，keyword 不匹配 deviceId。列表仅支持连接判断，不能核实取流、访问或监测。空结果仅表示筛选无匹配。",
    ),
    "get_device_detail": (
        s.DeviceIdentity,
        s.DeviceDetail,
        "device",
        "已知 deviceId 时直接查详情。摄像机当前的访问、视频取流、鉴权错误、采集状态与采样时间以这里的 cameraObservation 为准。在线不能证明录像正常。",
    ),
    "get_device_status_history": (
        s.StatusHistory,
        s.Page[s.StateChange],
        "device",
        "按平台收件区间查询状态变化。发生时刻取 occurredAt，设备重新上线不能证明异常记录已恢复。",
    ),
    "query_anomalies": (
        s.QueryAnomalies,
        s.Page[s.Anomaly],
        "fault",
        "查询设备异常、首次观测和恢复时间。首次发现用 firstObservedAt，恢复用 recoveredAt，连接历史不能替代。",
    ),
    "get_incident_detail": (
        s.IncidentIdentity,
        s.IncidentDetail,
        "fault",
        "按 incidentId 读故障、关联设备和处置决定。DIAGNOSIS 是事发取证方向，不代表根因确认或当前状态。当前关联设备以仍有效的 anomalyLinks 为准。",
    ),
    "query_incidents": (
        s.QueryIncidents,
        s.Page[s.Incident],
        "fault",
        "查询当前可见故障，按状态、优先级、设备或区域筛选。",
    ),
    "get_topology_context": (
        s.TopologyQuery,
        s.Topology,
        "device",
        "读取网络、供电、录像关系及历史关系时刻；节点状态仍为当前状态，拓扑只提供关联线索。",
    ),
    "query_work_orders": (
        s.QueryOrders,
        s.Page[s.Order],
        "workorder",
        "按设备或故障查询工单进度。工单状态不能替代验收记录，验收请查维修历史。",
    ),
    "get_maintenance_history": (
        s.MaintenanceQuery,
        s.Page[s.Maintenance],
        "workorder",
        "按 deviceId 或 workOrderId 查关联故障编号、维修与验收。已知工单号直接查，按 acceptedAt 判断最近一次验收结果。",
    ),
}


def bounded_projection(value, limit=100):
    truncated = False

    def visit(item):
        nonlocal truncated
        if isinstance(item, str) and len(item) > 1000:
            truncated = True
            return item[:1000]
        if isinstance(item, list):
            if len(item) > limit:
                truncated = True
            return [visit(child) for child in item[:limit]]
        if isinstance(item, dict):
            return {key: visit(child) for key, child in item.items()}
        return item

    return visit(value), lambda: truncated


class BusinessQueries:
    def __init__(self, settings):
        self.settings = settings

    async def fetch(self, name, raw_arguments, principal, business, correlation):
        if name not in CONTRACTS:
            raise ServiceError("TOOL_NOT_ALLOWED", 403, "工具未开放")
        arguments = CONTRACTS[name][0].model_validate(raw_arguments)
        values = arguments.model_dump(mode="json", by_alias=True, exclude_none=True)
        if isinstance(arguments, s.TimeRange):
            values.pop("from", None)
            values.pop("to", None)
            values.update(arguments.bounded(self.settings.max_query_days))
        identity = None
        if name in {"get_device_detail", "get_device_status_history"}:
            identity = values.pop("deviceId")
        if name == "get_incident_detail":
            identity = values.pop("incidentId")
        if name == "get_maintenance_history":
            device, order = values.pop("deviceId", None), values.pop("workOrderId", None)
            if order:
                row = await business.read("_get_work_order", principal, correlation, identity=order)
                if str(row.get("workOrderId")) != order:
                    raise ValueError("Business response target mismatch")
                matches = not device or any(
                    item.get("deviceId") == device for item in row.get("deviceItems", [])
                )
                date = (
                    datetime.fromisoformat(row["createdAt"].replace("Z", "+00:00"))
                    if row.get("createdAt")
                    else None
                )
                if values.get("from") and (
                    date is None
                    or not datetime.fromisoformat(values["from"])
                    <= date
                    < datetime.fromisoformat(values["to"])
                ):
                    matches = False
                rows = [row] if matches and values["page"] == 1 else []
                raw = {
                    "items": rows,
                    "total": 1 if matches else 0,
                    "page": values["page"],
                    "size": values["size"],
                }
            else:
                raw = await business.read(
                    name, principal, correlation, identity=device, filters=values
                )
        else:
            raw = await business.read(
                name, principal, correlation, identity=identity, filters=values
            )
        # Validate the typed projection before it enters model context. Raw payload fields are dropped.
        recent_evidence_cut = False
        if name == "get_incident_detail" and isinstance(raw.get("evidenceReferences"), list):
            # The domain returns chronological observations. Keep the newest evidence,
            # including recovery, rather than filling model context with old repeats.
            references = raw["evidenceReferences"]
            recent_evidence_cut = len(references) > 100
            raw = {**raw, "evidenceReferences": references[-100:]}
        if name == "get_incident_detail" and raw.get("diagnosis") is not None:
            # Never clip a supporting ID set and silently present a partial basis.
            diagnosis = raw["diagnosis"]
            ids = diagnosis.get("evidenceIds") if isinstance(diagnosis, dict) else None
            if not isinstance(ids, list) or not 1 <= len(ids) <= 100:
                raw = {**raw, "diagnosis": None}
        clipped, truncated = bounded_projection(raw)
        projected = CONTRACTS[name][1].model_validate(clipped).model_dump(mode="json")
        if (name == "get_device_detail" and identity != projected["deviceId"]) or (
            name == "get_incident_detail" and identity != projected["incidentId"]
        ) or (
            name == "get_topology_context"
            and (arguments.monitoringPointId or arguments.deviceId) != projected["targetId"]
        ) or (
            name == "query_anomalies" and arguments.deviceId
            and any(row["deviceId"] != arguments.deviceId for row in projected["items"])
        ) or (
            name == "query_work_orders" and arguments.incidentId
            and any(row["incidentId"] != arguments.incidentId for row in projected["items"])
        ):
            raise ValueError("Business response target mismatch")
        cut = truncated() or recent_evidence_cut
        if len(json.dumps(projected, ensure_ascii=False)) > self.settings.max_tool_result_chars:
            key = (
                "items"
                if "items" in projected
                else "nodes"
                if "nodes" in projected
                else "businessEvidenceReferences"
                if name == "get_incident_detail"
                else None
            )
            if key:
                while (
                    projected[key]
                    and len(json.dumps(projected, ensure_ascii=False))
                    > self.settings.max_tool_result_chars
                ):
                    projected[key].pop(0 if key == "businessEvidenceReferences" else -1)
                if key == "nodes":
                    ids = {node["deviceId"] for node in projected["nodes"]}
                    projected["relations"] = [
                        r
                        for r in projected["relations"]
                        if r["sourceDeviceId"] in ids and r["targetDeviceId"] in ids
                    ]
                cut = True
            if len(json.dumps(projected, ensure_ascii=False)) > self.settings.max_tool_result_chars:
                raise ServiceError("TOOL_RESULT_TOO_LARGE", 502, "查询结果过大，请缩小范围")
        completeness = projected.get("completeness", "COMPLETE")
        if cut or completeness not in {"COMPLETE", "INCOMPLETE"}:
            completeness = "INCOMPLETE" if cut else "UNKNOWN"
        if "items" in projected and projected["total"] > len(projected["items"]):
            completeness = "INCOMPLETE"
        nodes = projected.get("items", projected.get("nodes", [projected]))
        if any(row.get("healthAvailability") not in {None, "AVAILABLE"} for row in nodes):
            completeness = "INCOMPLETE"
        freshness = "UNKNOWN"
        if any(row.get("dataFreshness") in {"STALE", "NO_DATA"} for row in nodes):
            freshness = "INSUFFICIENT"
        elif nodes and all(row.get("dataFreshness") == "FRESH" for row in nodes):
            freshness = "FRESH"
        if (
            name == "get_device_detail"
            and projected.get("managedSource") == "HIKVISION"
            and (projected.get("cameraObservation") or {}).get("monitoringStatus") != "RUNNING"
        ):
            freshness = "INSUFFICIENT"
        effective = arguments.model_dump(mode="json", by_alias=True, exclude_none=True)
        if isinstance(arguments, s.TimeRange):
            effective.update({key: value for key, value in values.items() if key in {"from", "to"}})
        return projected, completeness, freshness, cut, effective
