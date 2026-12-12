import json
from types import SimpleNamespace

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import FunctionModel
from test_tools import ToolRepository, principal

from app.agent import AgentDeps, OpsAgent
from app.dialogue import history_messages
from app.investigation import EvidenceBook, Finding, Investigation
from app.tool_schemas import EvidenceView
from app.tools import ToolRunner

AT = "2026-06-12T03:30:00Z"


def ref(identity, *, complete=True):
    return EvidenceView(
        evidenceId=identity,
        sourceId=identity,
        sourceContext="device",
        retrievedAt=AT,
        freshnessStatus="UNKNOWN",
        completeness="COMPLETE" if complete else "INCOMPLETE",
        summary="核对来源",
    )


def check_plan(*keys, gaps=(), actions=()):
    return Investigation(findings=list(keys), gaps=list(gaps), actions=list(actions))


def test_ambiguous_candidates_are_identifiable_but_not_authority_to_prepare_a_draft(settings):
    book = EvidenceBook()
    reference = ref("match")
    observed = book.register(
        "query_devices",
        {"keyword": "大堂"},
        {
            "total": 2,
            "items": [
                {"deviceId": key, "name": "大堂", "connectivityStatus": "ONLINE"}
                for key in ("west", "east")
            ],
        },
        reference,
    )
    answer = book.render(check_plan(gaps=["AMBIGUOUS"], actions=["CONFIRM_DEVICE"]))
    assert len(answer.facts) == 2 and not answer.recommendations
    assert all("大堂" in claim.statement for claim in answer.facts)
    draft = SimpleNamespace(
        evidenceReferenceIds=["match"], incidentId=None, deviceItems=[SimpleNamespace(deviceId="east")]
    )
    assert not book.covers_draft(draft)
    turn = {
        "contentStatus": "VISIBLE",
        "answer": answer.model_dump(),
        "selection": book.selection,
        "evidenceReferences": [{
            "evidenceId": "match",
            "toolName": "query_devices",
            "observations": [item.model_dump() for item in observed],
        }],
    }
    messages = history_messages([turn], settings)
    assert "west" in str(messages) and "east" in str(messages)
    assert "大堂" not in str(messages) and "ONLINE" not in str(messages)


def edge(book, target, *, at=AT, kind="NETWORK", complete=True, source="switch"):
    reference = ref(target + source, complete=complete)
    result = book.register(
        "get_topology_context",
        {"deviceId": target, "asOf": at},
        {
            "asOf": at,
            "unknownRelations": False,
            "nodes": [{"deviceId": source}, {"deviceId": target}],
            "relations": [{
                "sourceDeviceId": source, "targetDeviceId": target, "relationType": kind,
            }],
        },
        reference,
    )
    return Finding(evidenceId=reference.evidenceId, **result[0].model_dump())


@pytest.mark.parametrize(
    "change",
    [{}, {"kind": "POWER"}, {"at": "2026-06-12T03:31:00Z"}, {"complete": False}, {"source": "other"}],
)
def test_common_link_requires_both_sources_same_clock_complete_and_network(change):
    book = EvidenceBook()
    plan = check_plan(edge(book, "left"), edge(book, "right", **change))
    assert book.reject_reason(plan) is None
    answer = book.render(plan)
    if change:
        assert not answer.inferences
    else:
        assert len(answer.inferences) == 1
        assert answer.inferences[0].evidenceIds == ["leftswitch", "rightswitch"]
        assert "无法确认根因" in answer.inferences[0].statement
        edge(book, "right", source="elsewhere")
        assert book.reject_reason(plan)


def test_status_history_is_filtered_by_receipt_but_describes_actual_event_time():
    book = EvidenceBook()
    end = "2026-06-12T03:31:00Z"
    query = {"deviceId": "door", "from": AT, "to": end}
    occurred = "2026-06-12T03:29:00Z"
    fields = book.register(
        "get_device_status_history", query,
        {"total": 2, "items": [
            {
                "oldValue": "OFFLINE", "newValue": "ONLINE",
                "stateDimension": "CONNECTIVITY", "occurredAt": occurred, "receivedAt": received,
            }
            for received in [AT, end]
        ]},
        ref("log"),
    )
    assert len(fields) == 1 and fields[0].at == occurred
    assert "PARTIAL" in book.conditions
    claim = book.render(check_plan(Finding(evidenceId="log", **fields[0].model_dump()))).facts[0]
    assert AT in claim.statement and occurred in claim.statement


async def test_wrong_query_target_is_not_misrepresented_as_a_permission_denial(settings):
    class Client:
        async def read(self, *_args, **_kwargs):
            return {"deviceId": "unexpected", "connectivityStatus": "ONLINE"}

    deps = AgentDeps(principal(), Client(), "run", "trace")
    runner = ToolRunner(settings, ToolRepository())
    calls = []

    def model(messages, info):
        calls.append(messages)
        if len(calls) == 1:
            return ModelResponse(parts=[ToolCallPart("get_device_detail", {"deviceId": "chosen"})])
        return ModelResponse(parts=[
            ToolCallPart(info.output_tools[0].name, {"findings": [], "actions": [], "gaps": ["MISSING"]})
        ])

    agent = OpsAgent(settings, model=FunctionModel(model), tools=runner.tools())
    answer = await agent.run("查询 chosen", deps)
    assert not answer.facts and not deps.evidence_ids and len(calls) == 2
    assert deps.book.conditions == {"INVALID_QUERY"}
    assert len(answer.unknowns) == 1 and "校验" in answer.unknowns[0]


async def test_two_sdk_runs_resolve_displayed_ordinal_but_requery_after_status_changed(settings):
    """A deterministic SDK wiring test, not a measurement of model comprehension."""
    calls, references = [], []

    class Client:
        async def read(self, name, *_, identity=None, **_kwargs):
            calls.append((name, identity))
            if name == "query_devices":
                return {
                    "page": 1, "size": 20, "total": 2,
                    "items": [
                        {"deviceId": key, "name": "一楼", "connectivityStatus": "OFFLINE"}
                        for key in ("first-in-api", "second-in-api")
                    ],
                }
            assert name == "get_device_detail"
            return {"deviceId": identity, "connectivityStatus": "ONLINE"}

    def model(messages, info):
        replies = [
            part.content for message in messages for part in message.parts
            if isinstance(part, ToolReturnPart)
        ]
        if not replies and not calls:
            return ModelResponse(parts=[ToolCallPart("query_devices", {"keyword": "一楼"})])
        if not replies:
            assert "OFFLINE" not in str(messages) and references[0]["evidenceId"] not in str(messages)
            previous = next(message for message in messages if isinstance(message, ModelResponse))
            selected = json.loads(previous.parts[0].content)["displayOrder"][1]
            return ModelResponse(parts=[ToolCallPart("get_device_detail", selected)])
        result = replies[-1]
        ref = result["evidenceReferences"][0]
        references.append({**ref, "toolName": result["toolName"]})
        chosen = [
            {**entry, "evidenceId": ref["evidenceId"]}
            for entry in reversed(ref["observations"]) if entry["kind"] == "CONNECTIVITY"
        ]
        return ModelResponse(parts=[ToolCallPart(
            info.output_tools[0].name, {"findings": chosen, "actions": [], "gaps": []}
        )])

    runner = ToolRunner(settings, ToolRepository())
    ops = OpsAgent(settings, model=FunctionModel(model), tools=runner.tools())
    first = AgentDeps(principal(), Client(), "first-run", "trace")
    response = await ops.run("一楼的设备连接状态如何？", first)
    assert "second-in-api" in response.facts[0].statement
    history = history_messages([{
        "contentStatus": "VISIBLE",
        "answer": response.model_dump(),
        "evidenceReferences": references,
        "selection": first.book.selection,
    }], settings)
    second = AgentDeps(principal(), Client(), "second-run", "trace")
    checked = await ops.run("第二台现在呢？", second, history=history)
    assert calls == [("query_devices", None), ("get_device_detail", "first-in-api")]
    assert len(checked.facts) == 1 and "在线" in checked.facts[0].statement
    assert set(checked.facts[0].evidenceIds) == second.evidence_ids
    assert not first.evidence_ids.intersection(second.evidence_ids)
