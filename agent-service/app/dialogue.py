"""Build bounded, non-factual references to previously visible query targets."""

import json
import re

from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, UserPromptPart

from app.business_queries import CONTRACTS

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
})


def _identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value)


def _scope(ref):
    args = ref.get("arguments") or {}
    scope = {key: args[key] for key in OBJECT_FIELDS if _identifier(args.get(key))}
    for key in ("from", "to", "asOf"):
        value = args.get(key)
        if isinstance(value, str) and re.fullmatch(r"[0-9T:Z.+-]{10,40}", value):
            scope[key] = value
    return scope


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
    for key in cited:
        ref = refs[key]
        name = ref.get("toolName")
        if name not in CONTRACTS:
            return None
        query = {"tool": name, **_scope(ref)}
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
        "queries": queries,
    }


def history_messages(turns, settings):
    """Only whole turns. Never silently resolve a pronoun across a suppressed turn."""
    remaining = settings.max_context_chars
    pairs = []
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
        pairs.append((
            ModelRequest(parts=[UserPromptPart(label)]),
            ModelResponse(parts=[TextPart(text)]),
        ))
    return [message for pair in reversed(pairs) for message in pair]
