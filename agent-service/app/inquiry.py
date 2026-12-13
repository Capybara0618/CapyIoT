"""One run's investigation index. References here never authorize a read or a claim."""

import re
from dataclasses import dataclass, field

from app.inquiry_scope import InquiryScope
from app.investigation import Investigation

_TARGETS = {
    "query_devices": "deviceId",
    "get_device_detail": "deviceId",
    "get_device_status_history": "deviceId",
    "query_anomalies": "anomalyId",
    "query_incidents": "incidentId",
    "get_incident_detail": "incidentId",
    "get_topology_context": "deviceId",
    "query_work_orders": "workOrderId",
    "get_maintenance_history": "workOrderId",
}

_CLOCKS = {
    "get_device_status_history": "receivedAt",
    "query_anomalies": "lastObservedAt",
    "query_incidents": "openedAt",
    "query_work_orders": "createdAt",
    "get_maintenance_history": "createdAt",
}


def applicable_actions(findings, gaps):
    """Each next step needs an observed condition or an explicit evidence gap."""
    allowed = {"REVIEW_DRAFT"}
    checks = {
        "VIDEO": "CHECK_STREAM", "MONITORING": "CHECK_MONITORING",
        "PLAYBACK": "CHECK_PLAYER", "RECORDING": "CHECK_RECORDING",
        "HISTORY": "CHECK_HISTORY", "HANDLING": "CHECK_HANDLING",
        "ROOT": "CHECK_HANDLING", "AMBIGUOUS": "CONFIRM_DEVICE",
        "MISSING": "CONFIRM_DEVICE", "TIMEOUT": "RETRY", "UNAVAILABLE": "RETRY",
        "ACCESS": "VERIFY_ACCESS", "DRAFT": "CHECK_HANDLING",
    }
    allowed.update(checks[gap] for gap in gaps if gap in checks)
    for item in findings:
        if item.kind == "STREAM" and item.value != "AVAILABLE":
            allowed.add("CHECK_STREAM")
        if (
            item.kind == "ACCESS" and item.value != "AVAILABLE"
            or item.kind == "STREAM" and item.value == "AUTH_FAILED"
        ):
            allowed.add("VERIFY_ACCESS")
        if item.kind == "MONITORING" and item.value != "RUNNING":
            allowed.add("CHECK_MONITORING")
        if item.kind == "CONNECTIVITY" and item.value != "ONLINE":
            allowed.update({"CHECK_HISTORY", "REVIEW_TOPOLOGY", "CHECK_MONITORING"})
        if item.kind in {"ORDER", "ACCEPTANCE", "DISPOSITION", "INCIDENT", "ORDER_INCIDENT"}:
            allowed.add("CHECK_HANDLING")
        if item.kind in {
            "NETWORK", "COMMON_UPSTREAM", "ANOMALY", "ANOMALY_FIRST", "CONNECTIVITY_CHANGE",
        }:
            allowed.update({"REVIEW_TOPOLOGY", "CHECK_HISTORY"})
        if item.kind == "ROOT_CAUSE" and item.value != "CONFIRMED":
            allowed.update({"REVIEW_TOPOLOGY", "CHECK_HANDLING"})
        if item.kind == "DIAGNOSIS":
            allowed.add({
                "UPSTREAM": "REVIEW_TOPOLOGY", "DEVICE": "VERIFY_ACCESS",
                "STREAM": "CHECK_STREAM", "RECORDING": "CHECK_RECORDING",
                "RECOVERED": "CHECK_HANDLING",
            }.get(item.value, "CHECK_HISTORY"))
    return allowed


@dataclass
class Inquiry:
    """Keep per-subject coverage separate from the evidence book and the user's words."""

    completed: set[str] = field(default_factory=set)
    forbidden: set[str] = field(default_factory=set)
    scope: InquiryScope = field(default_factory=InquiryScope)
    routes: dict = field(default_factory=dict)
    subjects: dict = field(default_factory=dict)
    topology_times: dict = field(default_factory=dict)
    links: dict = field(default_factory=dict)
    windows: list = field(default_factory=list)
    incomplete: set = field(default_factory=set)
    single_matches: set[str] = field(default_factory=set)
    ambiguous: set[str] = field(default_factory=set)
    last_tool: str | None = None
    last_page: tuple[int, int] | None = None
    duplicate: bool = False

    def observe(self, key, tool, args, data, reference):
        self.scope.observe(tool, args, data)
        self.scope.record(tool, data, reference.observations)
        self.last_tool = tool
        self.last_page = (len(data["items"]), data["total"]) if "items" in data else None
        self.duplicate = False
        self.completed.add(key)
        if tool in _CLOCKS and args.get("from") and args.get("to"):
            self.windows.append({
                "filterBy": _CLOCKS[tool], "tool": tool,
                **{k: args[k] for k in ("from", "to", "deviceId", "incidentId", "workOrderId")
                   if k in args},
            })
        for label in ("deviceId", "incidentId", "workOrderId", "monitoringPointId"):
            if identity := args.get(label):
                self.routes.setdefault((label, identity), set()).add(tool)
        if tool == "query_devices" and args.get("keyword"):
            if data["total"] == 1 and len(data["items"]) == 1:
                self.single_matches.add(data["items"][0]["deviceId"])
            elif data["total"] > 1:
                self.ambiguous.add(reference.evidenceId)
        if tool == "get_device_detail":
            self.single_matches.add(data["deviceId"])
        for obs in reference.observations:
            if obs.kind in {"PAGE", "RESULT_COUNT"}:
                continue
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", obs.subjectId):
                continue
            subject = (_TARGETS[tool], obs.subjectId)
            self.subjects.setdefault(subject, set()).add(obs.kind)
            if obs.kind == "ORDER_INCIDENT":
                self.links[subject] = {"incidentId": obs.value}
            elif obs.kind == "LINKED_DEVICES":
                devices = obs.value.split(",")
                if (
                    len(devices) <= 12 and reference.completeness == "COMPLETE"
                    and not reference.truncated
                    and all(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", item) for item in devices)
                ):
                    self.links[subject] = {"deviceIds": devices}
            if reference.completeness != "COMPLETE" or reference.truncated:
                self.incomplete.add(subject)
            if (
                obs.kind == "NETWORK" and not data.get("unknownRelations", True)
                and reference.completeness == "COMPLETE" and not reference.truncated
            ):
                self.topology_times.setdefault(subject, set()).add(obs.at)

    def progress(self):
        """Only tool data may contain business IDs. Operator instructions never copy them."""
        keys = dict.fromkeys([*self.routes, *self.subjects])
        return {
            "targets": [
                {
                    key[0]: key[1],
                    "queried": sorted(self.routes.get(key, ())),
                    "fields": sorted(self.subjects.get(key, ())),
                    "networkAt": sorted(self.topology_times.get(key, ())),
                    "partial": key in self.incomplete,
                    **({"links": self.links[key]} if key in self.links else {}),
                    **({"matchesReference": self.scope.matches(key[1])}
                       if key[0] == "workOrderId" and self.scope.literals else {}),
                }
                for key in list(keys)[:12]
            ],
            "limited": len(keys) > 12,
            "windows": self.windows[-6:],
        }

    def guidance(self):
        if self.duplicate:
            return "本轮已完成相同读取，请使用该次返回的原引用，只补缺失的范围或字段。"
        if self.last_tool == "failed":
            return "本次未取得新证据，只保留独立可核实的结论。不要把失败当作无记录或继续猜测对象。"
        if self.scope.source_order and not self.last_tool:
            return "输入编号指向来源记录，用户要查的是与它有关的故障。"
        if self.scope.ambiguous_time:
            return (
                "上一轮有多个不同的事件时刻，本次尚未指明哪一次。"
                "只重查对应事件，列出候选变化并用 CLARIFY_TIME 请用户确认，不查任一猜测时刻的拓扑。"
            )
        if (
            self.scope.order_links and self.scope.literals
            and not any(self.scope.matches(key) for key in self.scope.order_links)
        ):
            return (
                "现有工单均未匹配用户编号，不可直接引用。确认编号对应的设备或故障，"
                "用相应过滤条件查工单，按需再查维修详情。"
            )
        if not self.last_tool:
            return (
                "按本轮每个子问题要核实的业务事实分别确定编号角色，不根据前缀、形状猜测。"
                "未标类型的编号，问根因、关联设备清单或派修决定，按 incidentId 直查 get_incident_detail；"
                "已知数字工单号直接查 get_maintenance_history。若给出的是资产或故障线索，"
                "按其 deviceId 或 incidentId 查对应工单，不可任取全量工单。问访问、视频或上联按 deviceId 查相应工具。"
                "仅用户明确筛选优先级才填 priority。"
                "本轮另给位置、方位或名称，即使有指代词也须按新线索 query_devices，不能沿用旧 ID。"
                "工具返回的 investigationProgress 仅提示已查对象和可选字段，仍须引用原观察。"
            )
        if self.last_page is not None and not self.last_page[0]:
            if self.last_page[1]:
                return "当前页为空但仍有记录，只有需要明细时才改查有效页。"
            if self.last_tool == "query_devices":
                return "名称无匹配。先核对所问业务对象，根因和当前关联设备需要按故障编号查详情。"
            return "本次筛选无记录。保留范围限定，不能用空结果代替另一种业务证据。"
        notes = {
            "get_device_detail": "已定位。只答所问字段，齐全就收尾。监测中断建议查采集，不能推断离线。用户未问的录像、网页播放或工单不列为缺口或建议。",
            "get_device_status_history": "按所问时刻选择事件发生时间，勿把窗口起点或收件时间作事发时刻。异常恢复另看异常记录。",
            "query_anomalies": "首次观测选 ANOMALY_FIRST，恢复选 ANOMALY 的 RECOVERED。若同时问当前视频，按相应设备核对详情的 STREAM。",
            "get_topology_context": "同一时刻已覆盖目标就不重复查。逐台选 NETWORK，勿只选整组共同上联。优先用户指定时刻。查当前共同上联时按首台的 networkAt 作为其余设备的 asOf。",
            "query_work_orders": "已有工单编号和进度。仅问进度可以收尾；若问维修或验收，以对应工单 ID 查维修历史。",
            "get_maintenance_history": "按工单与 acceptedAt 核对验收。未验收不等于退回或通过。问来源故障先看 ORDER_INCIDENT，再按 incidentId 查详情，不按同设备推测。",
            "query_incidents": "已定位的故障可按编号查详情。只有问及处置、关联设备或缺失根因记录才补查。",
            "get_incident_detail": "仅问关联对象、故障状态、根因或免派决定，直接使用对应字段即可。仅明确问其他维度才查关联设备实时状态、拓扑或维修进度。",
        }
        if self.last_tool == "query_devices":
            if self.last_page and self.last_page[1] > 1:
                return "多项匹配时先按本轮指定条件区分。范围查询逐一回答，单个目标仍不唯一才请用户明确。"
            if self.last_page == (1, 1):
                return "已唯一匹配的设备无需用户再次确认。按对应 deviceId 继续原问题，核实视频、访问或监测须查详情。"
            return "编号类型取决于用户所问的业务记录，勿猜测成设备编号。"
        return notes.get(self.last_tool, "")

    def finish(self, plan: Investigation) -> Investigation:
        """Order a verified selection. Never insert a new fact or change its reference."""
        seen = set()
        findings = []
        for item in plan.findings:
            coordinate = (item.kind, item.subjectId, item.value, item.at)
            if coordinate not in seen:
                findings.append(item)
                seen.add(coordinate)
        support = {"DEVICE_MATCH", "MONITORING", "PAGE"}
        findings.sort(key=lambda item: item.kind in support)
        actions = list(dict.fromkeys(plan.actions))
        if (
            len(self.single_matches) == 1 and not self.ambiguous
            and self.last_tool != "failed" and "CONFIRM_DEVICE" in actions
        ):
            actions.remove("CONFIRM_DEVICE")
        applicable = applicable_actions(findings, plan.gaps)
        actions = [
            action for action in actions if action in applicable
            and (not self.scope.access_blocked or action == "REVIEW_DRAFT")
        ]
        review = ["REVIEW_DRAFT"] if "REVIEW_DRAFT" in actions else []
        others = [action for action in actions if action != "REVIEW_DRAFT"]
        return Investigation(findings=findings, gaps=plan.gaps, actions=review + others[:2])


def make_inquiry() -> Inquiry:
    return Inquiry()
