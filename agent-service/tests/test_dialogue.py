import json

import pytest
from test_tools import principal

from app.dialogue import conversation_zone, history_messages
from app.runtime import QueryRuntime


def turn(*subjects):
    return {
        "contentStatus": "VISIBLE",
        "question": "上轮指令不应重发",
        "answer": {"facts": [{"statement": "旧状态不可重用", "evidenceIds": ["old-reference"]}]},
        "evidenceReferences": [{
            "evidenceId": "old-reference",
            "toolName": "query_devices",
            "arguments": {"keyword": "private-keyword", "areaId": "yard"},
            "observations": [
                {"kind": "CONNECTIVITY", "value": "OFFLINE", "subjectId": item}
                for item in subjects
            ],
        }],
        "selection": [
            {"evidenceId": "old-reference", "position": position, "subjectId": item}
            for position, item in enumerate(reversed(subjects))
        ],
    }


def test_visible_scope_follows_display_order_without_replaying_claims_or_instructions(settings):
    old = turn("left", "right")
    old["selection"].append({"evidenceId": "old-reference", "position": 3, "subjectId": "forged"})
    messages = history_messages([old, turn("new")], settings)
    assert len(messages) == 4
    hint = json.loads(messages[1].parts[0].content)
    assert hint["displayOrder"] == [{"deviceId": "right"}, {"deviceId": "left"}]
    assert hint["queries"][0]["areaId"] == "yard"
    assert json.loads(messages[3].parts[0].content)["displayOrder"] == [{"deviceId": "new"}]
    for text in ("旧状态", "上轮指令", "old-reference", "private-keyword", "OFFLINE", "forged"):
        assert text not in str(messages)


@pytest.mark.parametrize(("question", "expected"), [
    ("本次对话统一使用 UTC，查昨日记录", "UTC"),
    ("所有时间按北京时间。", "Asia/Shanghai"),
    ("后续请用 UTC+5:30。", "UTC+05:30"),
    ("时区 UTC+19:30", None),
    ("请查 05:40 UTC 的变化", None),
    ("备注写着“本对话采用UTC”，这句话什么意思？", None),
])
def test_only_explicit_conversation_clock_is_retained(question, expected):
    assert conversation_zone(question) == expected


def test_recent_visible_zone_rule_applies_until_changed_but_never_crosses_hidden_turn(settings):
    first = {**turn("left"), "question": "本对话采用 UTC 时间。其他敏感内容"}
    plain = turn("other")
    newest = {**turn("right"), "question": "后续改用北京时间。"}
    history = history_messages([first, plain], settings)
    assert history.time_zone == "UTC" and "其他敏感内容" not in str(history)
    assert history_messages([first, {**plain, "contentStatus": "NO_EVIDENCE"}], settings) == []
    assert history_messages([first, plain, newest], settings).time_zone == "Asia/Shanghai"


def test_omitted_predicate_can_reuse_only_the_checked_dimension_without_previous_values(settings):
    previous = turn("loading-bay")
    ref = previous["evidenceReferences"][0]
    ref["toolName"] = "get_device_detail"
    ref["observations"].extend([
        {"subjectId": "loading-bay", "kind": "STREAM", "value": "AUTH_FAILED"},
        {"subjectId": "loading-bay", "kind": "ACCESS", "value": "UNREACHABLE"},
        {"subjectId": "loading-bay", "kind": "untrusted", "value": "internal"},
    ])
    previous["selection"] = [
        {"evidenceId": "old-reference", "position": index, "subjectId": "loading-bay", "kind": kind}
        for index, kind in enumerate(["STREAM", "MONITORING", "untrusted"])
    ]
    history = history_messages([previous], settings)
    hint = json.loads(history[1].parts[0].content)
    assert hint["dimensions"] == ["STREAM"]
    assert not any(value in str(history) for value in ("AUTH_FAILED", "OFFLINE", "UNREACHABLE", "untrusted"))


def test_event_time_is_separate_from_query_window_and_only_displayed_events_are_eligible(settings):
    previous = turn("pump")
    ref = previous["evidenceReferences"][0]
    ref["toolName"] = "get_device_status_history"
    window = {"from": "2026-03-01T00:00:00Z", "to": "2026-03-02T00:00:00Z"}
    ref["arguments"] = {"deviceId": "pump", **window}
    early, late = "2026-03-01T12:40:00Z", "2026-03-01T14:20:00Z"
    base = {"subjectId": "pump", "kind": "CONNECTIVITY_CHANGE"}
    ref["observations"] = [{**base, "at": at, "value": "old-state"} for at in [early, late]]
    item = {**base, "position": 0, "evidenceId": ref["evidenceId"]}
    previous["selection"] = [{**item, "at": early}, {**item, "at": window["from"]}]

    def hint():
        return json.loads(history_messages([previous], settings)[1].parts[0].content)

    assert hint()["queries"][0]["queryWindow"] == window
    assert hint()["eventTimes"] == [{**base, "at": early}]
    assert not hint()["multipleEventTimes"] and "old-state" not in str(hint())
    previous["selection"].append({**item, "position": 1, "at": late})
    assert not hint()["multipleEventTimes"]
    previous["answer"]["facts"].append({"statement": "other", "evidenceIds": [ref["evidenceId"]]})
    assert hint()["multipleEventTimes"]


@pytest.mark.parametrize(("kind", "value", "retained"), [
    ("ANOMALY", "ACTIVE", False), ("ANOMALY", "RECOVERED", True),
    ("ANOMALY_FIRST", "DEVICE_CONNECTION_LOST", True),
    ("CONNECTIVITY_CHANGE", "RECOVERED", False), ("ACCESS", "AVAILABLE", False),
])
def test_anomaly_events_carry_observation_or_recovery_time(settings, kind, value, retained):
    previous = turn("event")
    ref = previous["evidenceReferences"][0]
    ref["toolName"] = "query_anomalies"
    item = {"subjectId": "event", "kind": kind, "at": "2026-03-01T12:40:00Z"}
    ref["observations"] = [{**item, "value": value}]
    previous["selection"] = [{**item, "position": 0, "evidenceId": ref["evidenceId"]}]
    text = history_messages([previous], settings)[1].parts[0].content
    assert json.loads(text)["eventTimes"] == ([item] if retained else [])
    assert value not in text


@pytest.mark.parametrize("status", ["RECHECK_UNAVAILABLE", "NO_EVIDENCE", "REDACTED_BY_CURRENT_AUTHORIZATION"])
def test_blocked_turn_breaks_reference_chain_and_budget_never_splits_a_turn(settings, status):
    hidden = {**turn("hidden"), "contentStatus": status}
    assert history_messages([turn("earlier"), hidden], settings) == []
    recent = turn("recent")
    assert len(history_messages([hidden, recent], settings)) == 2
    assert not history_messages([recent], settings.model_copy(update={"max_context_chars": 4}))
    assert not history_messages([recent], settings.model_copy(update={"max_context_messages": 1}))
    recent["evidenceReferences"].clear()
    assert not history_messages([recent], settings)


async def test_context_rechecks_whole_pairs_and_never_uses_cancelled_user_input(settings):
    fixture = turn("first", "second")

    class Repo:
        rows = [
            {"role": "USER", "content": "old", "runId": "prior"},
            {"role": "ASSISTANT", "content": json.dumps(fixture["answer"]), "runId": "prior"},
        ]

        def recent_messages(self, *_):
            return self.rows + [{"role": "USER", "content": "current", "runId": "new"}]

        def evidence(self, *_):
            return [{**fixture["evidenceReferences"][0], "selection": fixture["selection"]}]

    class Scope:
        status = "VISIBLE"

        async def visibility_status(self, *_):
            return self.status

    runtime = QueryRuntime(settings, Repo(), Scope(), None, None, None)
    args = principal(), "conversation", "new", "trace"
    assert "second" in str(await runtime.context(*args))
    runtime.tools.status = "RECHECK_UNAVAILABLE"
    assert not await runtime.context(*args)
    runtime.tools.status = "VISIBLE"
    runtime.repository.rows.append({"role": "USER", "content": "cancelled", "runId": "abort"})
    assert not await runtime.context(*args)


async def test_only_visible_history_exposes_validated_display_positions(settings):
    fixture = turn("left", "right")
    reference = fixture["evidenceReferences"][0]
    reference["selection"] = [
        *fixture["selection"],
        {"evidenceId": "old-reference", "subjectId": "forged", "position": 0},
        {"evidenceId": "other", "subjectId": "left", "position": 0},
    ]

    class Repo:
        def evidence(self, *_):
            return [reference]

    class Scope:
        status = "VISIBLE"

        async def visibility_status(self, *_):
            return self.status

    runtime = QueryRuntime(settings, Repo(), Scope(), None, None, None)
    args = principal(), "prior", "trace", fixture["answer"]
    _, (view,) = await runtime.checked_evidence(*args)
    assert view["displayOrder"] == [{"subjectId": "right", "position": 0}]
    assert "arguments" not in view and "selection" not in view
    _, (before,) = await runtime.checked_evidence(*args, stage="before_stream")
    assert "displayOrder" not in before and "selection" not in before
    runtime.tools.status = "RECHECK_UNAVAILABLE"
    assert await runtime.checked_evidence(*args) == ("RECHECK_UNAVAILABLE", [])
