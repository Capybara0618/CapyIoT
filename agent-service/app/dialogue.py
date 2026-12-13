"""Build bounded, non-factual references to previously visible query targets."""

import json
import re
import unicodedata
from datetime import datetime

from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, UserPromptPart

from app.business_queries import CONTRACTS
from app.investigation_goal import PendingGoal, pending_goal

OBJECT_FIELDS = ("deviceId", "incidentId", "workOrderId", "monitoringPointId", "areaId")
SUBJECT_FIELDS = {
    "query_devices": "deviceId",
    "get_device_detail": "deviceId",
    "get_device_status_history": "deviceId",
    "query_anomalies": "anomalyId",
    "get_incident_detail": "incidentId",
    "query_incidents": "incidentId",
    "query_work_orders": "workOrderId",
    "get_maintenance_history": "workOrderId",
}
DIMENSIONS = frozenset({
    "CONNECTIVITY", "MONITORING", "STREAM", "ACCESS", "CONNECTIVITY_CHANGE",
    "NETWORK", "POWER", "VIDEO", "COMMON_UPSTREAM", "ANOMALY", "INCIDENT",
    "DISPOSITION", "ROOT_CAUSE", "LINKED_DEVICES", "ORDER", "REPAIR", "ACCEPTANCE",
    "DIAGNOSIS", "ORDER_INCIDENT", "ANOMALY_FIRST",
})
EVENT_SOURCES = {
    "CONNECTIVITY_CHANGE": "get_device_status_history",
    "ANOMALY": "query_anomalies",
    "ANOMALY_FIRST": "query_anomalies",
    "DISPOSITION": "get_incident_detail",
    "REPAIR": "get_maintenance_history",
    "ACCEPTANCE": "get_maintenance_history",
}

_ZONE_RULE = re.compile(
    r"(?:本对话|本次对话|本轮对话|整个对话|会话|后续|全程|统一|所有时间|时区|时间均)"
    r"(?:都|统一|均|请|采用|使用|按照|为|是|用|按|以|设为|改用|:){0,5}"
    r"(北京时间|东八区|Asia/Shanghai|UTC(?:[+-]\d{1,2}(?::?\d{2})?)?|GMT|协调世界时)"
    r"(?![+\-\d:])",
    re.IGNORECASE,
)


def conversation_zone(question):
    """Only a declared conversation-wide clock, never arbitrary user content."""
    normalized = re.sub(r"\s+", "", unicodedata.normalize("NFKC", question))
    normalized = re.sub(r'“[^”]*”|「[^」]*」|"[^"]*"|`[^`]*`', "", normalized)
    for value in reversed(_ZONE_RULE.findall(normalized)):
        if value.upper() in {"UTC", "GMT", "协调世界时"}:
            return "UTC"
        if value.upper() in {"北京时间", "东八区", "ASIA/SHANGHAI"}:
            return "Asia/Shanghai"
        offset = re.fullmatch(r"UTC([+-])(\d{1,2})(?::?(\d{2}))?", value.upper())
        if offset:
            sign, hour, minute = offset.groups()
            hour, minute = int(hour), int(minute or 0)
            if minute < 60 and hour * 60 + minute <= 14 * 60:
                return f"UTC{sign}{hour:02}:{minute:02}"
    return None


class DialogueHistory(list):
    """Native SDK messages with a validated time-zone preference for the run clock."""

    time_zone: str | None = None
    event_options: tuple = ()
    prior_instants: frozenset[str] = frozenset()
    pending: PendingGoal | None = None


def _identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value)


def _scope(ref):
    args = ref.get("arguments") or {}
    scope = {key: args[key] for key in OBJECT_FIELDS if _identifier(args.get(key))}
    window = {}
    for key in ("from", "to", "asOf"):
        value = args.get(key)
        if isinstance(value, str) and re.fullmatch(r"[0-9T:Z.+-]{10,40}", value):
            window[key] = value
    if window:
        scope["queryWindow"] = window
    return scope


def _selected_event(item, ref, claims):
    """Only carry event times, never retrieval/receipt times or old state."""
    kind, position, at = item.get("kind"), item.get("position"), item.get("at")
    if (
        EVENT_SOURCES.get(kind) != ref["toolName"]
        or type(position) is not int or not 0 <= position < len(claims)
        or ref["evidenceId"] not in claims[position].get("evidenceIds", [])
        or not isinstance(at, str)
        or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z", at)
    ):
        return None
    try:
        datetime.fromisoformat(at)
    except ValueError:
        return None
    if any(
        obs.get("kind") == kind and obs.get("subjectId") == item["subjectId"]
        and obs.get("at") == at
        # Active anomalies are query snapshots. Only recovery carries an event time.
        and (kind != "ANOMALY" or obs.get("value") == "RECOVERED")
        for obs in ref.get("observations", [])
    ):
        return {"subjectId": item["subjectId"], "kind": kind, "at": at}
    return None


def _routes(ref, selected):
    """Typed locators for a cited record, never reusable evidence or implicit permission."""
    routes = []
    for item in ref.get("observations", []):
        key, kind = item.get("subjectId"), item.get("kind")
        if key not in selected or not _identifier(key):
            continue
        value = item.get("value", "")
        if (
            ref["toolName"] in {"query_work_orders", "get_maintenance_history"}
            and kind == "ORDER_INCIDENT" and _identifier(value)
        ):
            routes.append({"workOrderId": key, "incidentId": value})
        if (
            ref["toolName"] == "get_incident_detail" and kind == "LINKED_DEVICES"
            and isinstance(value, str) and not ref.get("truncated")
            and ref.get("completeness") == "COMPLETE"
        ):
            members = value.split(",")
            if len(members) <= 12 and all(_identifier(member) for member in members):
                routes.append({"incidentId": key, "deviceIds": members})
    return routes[:12]


def turn_hint(turn):
    """Never copy old answers, user instructions, labels, state values or citation IDs."""
    answer = turn.get("answer")
    if turn.get("contentStatus") != "VISIBLE" or not answer:
        return None
    refs = {ref["evidenceId"]: ref for ref in turn["evidenceReferences"]}
    cited = list(dict.fromkeys(
        key
        for section in ("facts", "inferences")
        for claim in answer.get(section, [])
        for key in claim.get("evidenceIds", [])
    ))
    if not cited or not set(cited) <= refs.keys():
        return None
    queries = []
    displayed = []
    dimensions = []
    events = []
    claims = [*answer.get("facts", []), *answer.get("inferences", [])]
    for key in cited:
        ref = refs[key]
        name = ref.get("toolName")
        if name not in CONTRACTS:
            return None
        query = {"tool": name, **_scope(ref)}
        selected = set()
        subjects = []
        observed = set()
        for obs in ref.get("observations", []):
            subject = obs["subjectId"]
            if obs["kind"] not in {"PAGE", "RESULT_COUNT"} and _identifier(subject):
                subjects.append(subject)
                observed.add((subject, obs["kind"]))
        for item in turn.get("selection", []):
            kind = item.get("kind")
            if (
                item["evidenceId"] == key and kind in DIMENSIONS
                and (item["subjectId"], kind) in observed
            ):
                dimensions.append((item["position"], kind))
                position = item["position"]
                if (
                    type(position) is int and 0 <= position < len(claims)
                    and key in claims[position].get("evidenceIds", [])
                ):
                    selected.add(item["subjectId"])
                if event := _selected_event(item, ref, claims):
                    events.append(event)
        if routes := _routes(ref, selected):
            query["routesToRecheck"] = routes
        field = SUBJECT_FIELDS.get(name)
        if field and subjects:
            candidates = list(dict.fromkeys(subjects))
            query["candidates"] = [{field: item} for item in candidates[:12]]
            if len(candidates) > 12 or ref.get("observationsTruncated"):
                query["limited"] = True
            for item in turn.get("selection", []):
                if item["evidenceId"] == key and item["subjectId"] in candidates:
                    displayed.append((item["position"], field, item["subjectId"]))
        queries.append(query)
    ordered = dict.fromkeys((field, subject) for _, field, subject in sorted(displayed))
    return {
        "displayOrder": [{field: subject} for field, subject in ordered],
        "dimensions": list(dict.fromkeys(kind for _, kind in sorted(dimensions))),
        "eventTimes": events,
        "multipleEventTimes": len({event["at"] for event in events}) > 1,
        "queries": queries,
    }


def history_messages(turns, settings):
    """Only whole turns. Never silently resolve a pronoun across a suppressed turn."""
    remaining = settings.max_context_chars
    pairs = []
    history = DialogueHistory()
    for turn in reversed(turns):
        if 2 * (len(pairs) + 1) > settings.max_context_messages:
            break
        hint = turn_hint(turn)
        if not hint:
            break
        label = "上一轮的查询范围（仅用于理解指代，不是本轮事实或操作请求）"
        text = json.dumps(hint, ensure_ascii=False, separators=(",", ":"))
        remaining -= len(label) + len(text)
        if remaining < 0:
            break
        if not history.time_zone:
            history.time_zone = conversation_zone(turn.get("question", ""))
        if not pairs:
            history.event_options = tuple(hint["eventTimes"])
            history.pending = pending_goal(turn, hint)
            # A snapshot can be a relative reference, but a range boundary cannot.
            prior = {e["at"] for e in hint["eventTimes"]}
            for query in hint["queries"]:
                value = query.get("queryWindow", {}).get("asOf")
                if query["tool"] != "get_topology_context" or not value:
                    continue
                try:
                    parsed = datetime.fromisoformat(value)
                except ValueError:
                    continue
                if parsed.tzinfo:
                    prior.add(parsed.isoformat().replace("+00:00", "Z"))
            history.prior_instants = frozenset(prior)
        pairs.append((
            ModelRequest(parts=[UserPromptPart(label)]),
            ModelResponse(parts=[TextPart(text)]),
        ))
    history.extend(message for pair in reversed(pairs) for message in pair)
    return history
