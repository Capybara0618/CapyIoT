"""Current question anchors. These may restrict a selection, never authorize one."""

import re
import unicodedata
from dataclasses import dataclass, field

_TOKEN = re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{1,64}(?![A-Za-z0-9_-])")
_LABEL = re.compile(r"(设备|摄像机|工单|维修单|故障|事件)(?:编号|号|ID)?[ #:]*$", re.I)
_TYPES = {
    "设备": "device", "摄像机": "device", "工单": "order",
    "维修单": "order", "故障": "incident", "事件": "incident",
}
_ORDER = {"ORDER", "ORDER_INCIDENT", "REPAIR", "ACCEPTANCE"}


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

    def begin(self, question, history):
        text = unicodedata.normalize("NFKC", question)
        self.literals = set(identifiers(text))
        options = getattr(history, "event_options", ())
        mentioned = {key for _, key in self.literals}
        relevant = [item for item in options if item["subjectId"] in mentioned]
        self.ambiguous_time = ambiguous_event(text, relevant or options)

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
        if self.ambiguous_time and any(
            item.kind in {"NETWORK", "COMMON_UPSTREAM", "POWER", "VIDEO"}
            for item in plan.findings
        ):
            return "前轮有多个事发时刻。请重查对应事件并列出选项，使用 CLARIFY_TIME，不猜测其中一个。"
        return None
