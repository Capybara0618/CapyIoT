"""Current question anchors. These may restrict a selection, never authorize one."""

import re
from dataclasses import dataclass, field

from app.investigation_goal import PendingGoal, normalized, relative_instant

_TOKEN = re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{1,64}(?![A-Za-z0-9_-])")
_LABEL = re.compile(r"(设备|摄像机|工单|维修单|故障|事件)(?:编号|号|ID)?[ #:]*$", re.I)
_TYPES = {
    "设备": "device", "摄像机": "device", "工单": "order",
    "维修单": "order", "故障": "incident", "事件": "incident",
}
_ORDER = {"ORDER", "ORDER_INCIDENT", "REPAIR", "ACCEPTANCE"}
_INCIDENT = {"INCIDENT", "DISPOSITION", "ROOT_CAUSE", "LINKED_DEVICES", "DIAGNOSIS"}
_RELATIONS = {"NETWORK", "COMMON_UPSTREAM", "POWER", "VIDEO"}
_NUMBER = re.compile(r"(?<![A-Za-z0-9_:/.-])([1-9][0-9]{0,18})(?![A-Za-z0-9_:/.-])")


def identifiers(text):
    """Collect literal references without inferring entity types from ID shape."""
    text = re.sub(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?Z?", " ", text)
    previous, role = None, None
    for match in _TOKEN.finditer(text):
        value = match.group()
        before = text[max(0, match.start() - 14):match.start()]
        if re.search(r"(?:优先级|priority|等级)[ =:]*$", before, re.I) or re.fullmatch(
            r"UTC[-+]?[0-9]+", value, re.I
        ):
            continue
        label = _LABEL.search(before)
        coordinated = previous is not None and re.fullmatch(
            r"\s*(?:和|与|及|、|,|/|以及)\s*", text[previous:match.start()]
        )
        if label or coordinated or (
            re.search("[A-Za-z]", value) and re.search("[0-9]", value)
        ):
            role = _TYPES[label[1]] if label else role if coordinated else None
            previous = match.end()
            yield role, value


def ambiguous_event(text, events):
    """Conservative deictic follow-ups, excluding a supplied time, ordinal or event type."""
    if not re.search(r"当时|那(?:一?刻|个?时候|时|会儿)|同一时刻|该时刻|事发时", text):
        return False
    if re.search(
        r"\d{1,2}:\d\d|[一二两三四五六七八九十\d]+[点时分秒]|第|上次|首次|最后|"
        r"恢复|中断|断开|离线|掉线|断网|上线|重连|转为|变成|通过|退回|维修|验收|分别|各自",
        text,
    ):
        return False
    return len({item["at"] for item in events}) > 1


@dataclass
class InquiryScope:
    literals: set[tuple[str | None, str]] = field(default_factory=set)
    order_links: dict[str, set[tuple[str, str]]] = field(default_factory=dict)
    device_aliases: dict[str, set[str]] = field(default_factory=dict)
    ambiguous_time: bool = False
    access_blocked: bool = False
    pending: PendingGoal | None = None
    instant: str | None = None
    source_order: str | None = None
    resolved: set[str] = field(default_factory=set)
    covered: dict[str, set[str]] = field(default_factory=dict)

    def begin(self, question, history, *, now=None):
        text = normalized(question)
        self.literals = set(identifiers(text))
        pending = getattr(history, "pending", None)
        if pending and pending.active(text):
            self.pending = pending
        if now is not None:
            self.instant = relative_instant(text, now, getattr(history, "prior_instants", ()))
        # A relation has a source and a destination. A bare source may be an
        # order locator, never a fact or a licence to guess after a refusal.
        numbers = [
            match for match in _NUMBER.finditer(text)
            if not re.match(r"\s*(?:号楼|[秒分点时天月年次台条])", text[match.end():])
        ]
        if len(numbers) == 1:
            token = numbers[0]
            tail = text[token.end():]
            if (
                not any(role in {"device", "incident"} and key == token[1]
                        for role, key in self.literals)
                and re.search(r"(?:所属|关联|对应|源自|来源|来自|关联到|挂靠|源头).*?(?:故障|事件)", tail)
            ):
                self.source_order = token[1]
                self.literals.add(("order", token[1]))
        options = getattr(history, "event_options", ())
        mentioned = {key for _, key in self.literals}
        relevant = [item for item in options if item["subjectId"] in mentioned]
        self.ambiguous_time = ambiguous_event(text, relevant or options)

    def guidance(self):
        notes = []
        if self.instant:
            notes.append(f"本轮相对时刻换算为 {self.instant}，查相应关系请原样用作 asOf。")
        if self.pending:
            notes.append(self.pending.reminder())
        if self.source_order:
            notes.append(
                "问题由来源编号追查它关联的故障。先按原编号用 get_maintenance_history 的 "
                "workOrderId 核实来源，再用 ORDER_INCIDENT 给出的 incidentId 查 get_incident_detail。"
                "不能把来源编号直接当成故障号。无关联或来源不明时请澄清，拒绝访问后停止。"
            )
        return "".join(notes)

    def record(self, tool, data, observations):
        if not self.pending:
            return
        if tool == "query_devices" and data["total"] == 1 and len(data["items"]) == 1:
            self.resolved.add(data["items"][0]["deviceId"])
        if tool == "get_device_detail":
            self.resolved.add(data["deviceId"])
        for item in observations:
            if item.subjectId in self.pending.devices:
                self.covered.setdefault(item.subjectId, set()).add(item.kind)

    def observe(self, tool, args, data):
        if tool in {"query_devices", "get_device_detail"}:
            for row in data.get("items", [data]):
                if row.get("deviceId") and row.get("assetCode"):
                    self.device_aliases.setdefault(row["deviceId"], set()).add(row["assetCode"])
        if tool not in {"query_work_orders", "get_maintenance_history"}:
            return
        for row in data.get("items", []):
            order = row["workOrderId"]
            links = self.order_links.setdefault(order, set())
            links.add(("order", order))
            if row.get("workOrderNo"):
                links.add(("order", row["workOrderNo"]))
            if args.get("deviceId"):
                links.add(("device", args["deviceId"]))
            if row.get("sourceType") == "INCIDENT" and row.get("incidentId"):
                links.add(("incident", row["incidentId"]))
            links.update(("device", item["deviceId"]) for item in row.get("deviceItems", []))

    def matches(self, order):
        if not self.literals:
            return True
        for role, key in self.order_links.get(order, ()):
            aliases = self.device_aliases.get(key, ()) if role == "device" else ()
            if any(
                (role, item) in self.literals or (None, item) in self.literals
                for item in (key, *aliases)
            ):
                return True
        return False

    def reject_reason(self, plan):
        if any(item.kind in _ORDER and not self.matches(item.subjectId) for item in plan.findings):
            return (
                "所选工单尚未与本轮指定编号建立关联。用设备或故障条件查询工单，或从工单详情核实关联。"
                "不能从无筛选列表按相似编号猜测。仍无法对应时用 MISSING。"
            )
        if self.source_order:
            incidents = {
                key for role, key in self.order_links.get(self.source_order, ()) if role == "incident"
            }
            if any(
                item.kind in _INCIDENT and item.subjectId not in incidents for item in plan.findings
            ):
                return "所选故障与本轮来源编号缺少有效工单关联，请核实来源或说明缺口。"
        if self.pending and len(self.resolved) == 1 and "CONFLICT" not in plan.gaps:
            subject = next(iter(self.resolved))
            available = self.covered.get(subject, set())
            selected = {f.kind for f in plan.findings if f.subjectId == subject}
            if available.intersection(self.pending.fields) - selected:
                return "已查到澄清前待核实的项目，请补选同一设备相应观测。若证据冲突请说明。"
        if self.ambiguous_time and any(item.kind in _RELATIONS for item in plan.findings):
            return "前轮有多个事发时刻。请重查对应事件并列出选项，使用 CLARIFY_TIME，不猜测其中一个。"
        if self.instant and any(
            item.kind in _RELATIONS and item.at != self.instant for item in plan.findings
        ):
            return "所选关系时刻与相对时间换算不一致，请按已换算的 UTC 时刻复核。"
        return None
