"""An isolated, queryable park for evaluating multi-turn investigations.

Only synthesized records. No credentials, real camera names or live service URLs.
Time ranges are half-open. Empty queries differ from permission/transport failures.
"""

from datetime import datetime

from investigation_cases import camera, history, incident, order

from app.errors import ServiceError

CLOCK = "2026-12-08T09:00:00Z"
EARLY = "2026-12-08T07:12:00Z"
LATE = "2026-12-08T07:31:00Z"
CHANGE = "2026-12-08T07:20:00Z"


def stamp(value):
    return datetime.fromisoformat(value)


def contains(start, end, value):
    if not value:
        return not start and not end
    return (not start or stamp(value) >= stamp(start)) and (not end or stamp(value) < stamp(end))


def page(records, filters, time_key=None):
    selected = []
    for r in records:
        if time_key and not contains(filters.get("from"), filters.get("to"), r.get(time_key)):
            continue
        if any(
            r.get(key) != value
            for key, value in filters.items()
            if key not in {"from", "to", "page", "size", "keyword", "deviceId"}
        ):
            continue
        if filters.get("deviceId") and filters["deviceId"] not in related(r):
            continue
        if (term := filters.get("keyword", "").casefold()) and not any(
            term in r.get(k, "").casefold() for k in ("name", "assetCode")
        ):
            continue
        selected.append(r)
    size, number = filters.get("size", 20), filters.get("page", 1)
    return dict(
        page=number,
        size=size,
        total=len(selected),
        items=selected[(number - 1) * size : number * size],
    )


def related(row):
    return {
        row.get("deviceId"),
        *(r["deviceId"] for k in ("anomalyLinks", "deviceItems") for r in row.get(k, [])),
    }


def device(code, name, stream, **options):
    row = camera(code, stream, **options)["data"]
    return dict(
        row, name=name, assetCode="ASSET-" + code, assetStatus="IN_SERVICE", areaId="campus"
    )


def switch(code):
    return dict(
        deviceId=code,
        assetCode="R-" + code,
        name=code,
        deviceType="SWITCH",
        connectivityStatus="ONLINE",
        dataFreshness="FRESH",
        version=1,
        stateVersion=1,
    )


def repair(number, status, verdict, asset, fault):
    row = order(number, status, verdict)["data"]["items"][0]
    row["deviceItems"][0]["deviceId"] = asset
    return dict(row, incidentId=fault, createdAt=LATE)


def fault(number, devices, **values):
    return incident(
        number,
        openedAt=EARLY,
        anomalyLinks=[{"anomalyId": "issue-" + device, "deviceId": device} for device in devices],
        **values,
    )["data"]


class Park:
    def __init__(self):
        rows = [
            device("K7", "东门入口", "UNAVAILABLE"),
            device("P3", "东门出口", "AVAILABLE"),
            device("M2", "南门岗亭", "AUTH_FAILED"),
            device(
                "J9",
                "西楼北侧",
                "AVAILABLE",
                checked=EARLY,
                status="UNKNOWN",
                dataFreshness="STALE",
            ),
            device("X4", "车棚北", "AVAILABLE"),
            device("D6", "车棚南", "VERIFYING"),
            device("A8", "地下通道", "NOT_CHECKED", access="AUTH_FAILED", status="UNKNOWN"),
            switch("SW7"),
            switch("SW3"),
        ]
        self.devices = {r["deviceId"]: r for r in rows}
        self.history = {
            "K7": history(
                "K7",
                ("ONLINE", "OFFLINE", EARLY, "2026-12-08T07:14:00Z"),
                ("OFFLINE", "ONLINE", LATE, LATE),
            )["data"]["items"],
            "P3": history(
                "P3", ("ONLINE", "UNKNOWN", EARLY, EARLY), ("UNKNOWN", "ONLINE", LATE, LATE)
            )["data"]["items"],
        }
        self.edges = [
            ("SW7", "K7", None, None),
            ("SW7", "P3", None, CHANGE),
            ("SW3", "P3", CHANGE, None),
            ("SW3", "M2", None, None),
            ("SW7", "D6", None, None),
        ]
        self.incidents = [
            fault("F81", ["K7", "P3"], candidateRootDeviceId="SW7"),
            fault(
                "F19",
                ["X4"],
                status="CLOSED",
                rootCauseStatus="CONFIRMED",
                confirmedRootCauseText="光纤接头松动",
            ),
            fault("F26", ["M2"], status="PROCESSING"),
        ]
        self.orders = [
            repair("814", "VERIFYING", None, "K7", "F81"),
            repair("196", "CLOSED", "PASS", "X4", "F19"),
            repair("268", "RETURNED", "RETURN", "M2", "F26"),
        ]
        self.issues = [
            dict(
                anomalyId="issue-K7",
                deviceId="K7",
                anomalyType="DEVICE_CONNECTION_LOST",
                resourceKey="device",
                severity="FAULT",
                status="RECOVERED",
                version=3,
                firstObservedAt=EARLY,
                lastObservedAt=LATE,
                recoveredAt=LATE,
            )
        ]

    def topology(self, filters):
        target = filters.get("deviceId")
        if target not in self.devices or filters.get("monitoringPointId"):
            raise ServiceError("NOT_FOUND", 404, "无匹配设备")
        at = filters.get("asOf", CLOCK)
        edges = [(u, v, a, b) for u, v, a, b in self.edges if contains(a, b, at)]
        near = {target}
        for _ in range(filters.get("depth", 2)):
            near |= {i for u, v, _, _ in edges if u in near or v in near for i in (u, v)}
        return dict(
            targetId=target,
            asOf=at,
            completeness="COMPLETE",
            unknownRelations=False,
            nodes=[self.devices[x] for x in sorted(near)],
            relations=[
                dict(
                    relationId=u + "-" + v,
                    relationType="NETWORK",
                    sourceDeviceId=u,
                    targetDeviceId=v,
                    validFrom=a,
                    validTo=b,
                )
                for u, v, a, b in edges
                if u in near and v in near
            ],
        )

    def query(self, tool, identity=None, filters=None):
        f = filters or {}
        if tool == "get_topology_context":
            return self.topology(f)
        if tool == "query_devices":
            return page(self.devices.values(), f)
        if tool == "get_device_status_history" and identity in self.devices:
            return page(self.history.get(identity, []), f, "receivedAt")
        if tool == "get_device_detail" and identity in self.devices:
            return self.devices[identity]
        if tool == "query_incidents":
            return page(self.incidents, f, "openedAt")
        if tool == "query_anomalies":
            return page(self.issues, f, "firstObservedAt")
        if tool in {"query_work_orders", "get_maintenance_history"}:
            return page(
                self.orders, {**f, **({"deviceId": identity} if identity else {})}, "createdAt"
            )
        if tool == "get_incident_detail" and identity == "F52":
            raise ServiceError("FORBIDDEN", 403, "无访问权限")
        for collection, key, name in (
            (self.orders, "workOrderId", "_get_work_order"),
            (self.incidents, "incidentId", "get_incident_detail"),
        ):
            if tool == name:
                for row in collection:
                    if row[key] == identity:
                        return row
        raise ServiceError("NOT_FOUND", 404, "未找到记录")
