from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import FunctionModel
from test_tools import ToolRepository, principal

from app.agent import AgentDeps, OpsAgent
from app.errors import ServiceError
from app.inquiry import Inquiry
from app.investigation import Finding, Investigation
from app.tools import ToolRunner


def finding(kind, value, subject="bay-4", at="2026-05-01T09:00:00Z", source="one"):
    return Finding(kind=kind, subjectId=subject, at=at, value=value, evidenceId=source)


def test_subjects_keep_their_roles_and_snapshot_times_separate():
    inquiry = Inquiry()
    record = SimpleNamespace(
        observations=[finding("NETWORK", "private-upstream")], completeness="COMPLETE",
        truncated=False,
    )
    inquiry.observe("topology", "get_topology_context", {"deviceId": "bay-4"},
                    {"unknownRelations": False}, record)
    record.observations = [finding("ORDER", "CLOSED")]
    inquiry.observe("order", "query_work_orders", {"deviceId": "bay-4"}, {}, record)
    progress = inquiry.progress()
    assert len(progress["targets"]) == 2
    device, order = progress["targets"]
    assert device["deviceId"] == order["workOrderId"] == "bay-4"
    assert device["networkAt"] == ["2026-05-01T09:00:00Z"] and order["networkAt"] == []
    assert "private-upstream" not in str(progress) and "CLOSED" not in str(progress)
    assert order["fields"] == ["ORDER"] and device["fields"] == ["NETWORK"]


def test_finish_keeps_independent_targets_without_redundant_clarification_or_checklist():
    inquiry = Inquiry(single_matches={"bay-4"})
    streaming = finding("STREAM", "AVAILABLE")
    plan = Investigation(
        findings=[
            finding("MONITORING", "RUNNING"), streaming,
            streaming.model_copy(update={"evidenceId": "other"}),
        ],
        gaps=[], actions=["CHECK_PLAYER", "CONFIRM_DEVICE", "REVIEW_TOPOLOGY"],
    )
    answer = inquiry.finish(plan)
    assert answer.findings == [streaming, plan.findings[0]]
    assert not answer.actions and len(plan.findings) == 3
    plan.findings.extend([
        finding("STREAM", "AVAILABLE", subject="other"),
        finding("STREAM", "UNAVAILABLE", at="2026-05-01T10:00:00Z"),
    ])
    assert len(inquiry.finish(plan).findings) == 4


class DeviceService:
    def __init__(self):
        self.calls = []
        self.fail = False

    async def read(self, name, *_, identity=None, **_kwargs):
        self.calls.append((name, identity))
        if self.fail:
            raise ServiceError("UPSTREAM_TIMEOUT", 504, "timeout")
        return {"deviceId": identity, "connectivityStatus": "ONLINE"}


async def test_duplicate_success_does_not_refetch_cache_access_or_skip_audit(settings):
    client = DeviceService()
    repo = ToolRepository()
    runner = ToolRunner(settings, repo)

    async def read(deps, identity="repair-bay"):
        return await runner.execute("get_device_detail", {"deviceId": identity}, deps)

    deps = AgentDeps(principal(), client, "run", "trace", inquiry=Inquiry())
    first = await read(deps)
    duplicate = await read(deps)
    assert duplicate["errorCode"] == "QUERY_ALREADY_COMPLETED"
    assert not duplicate["data"] and not duplicate["evidenceReferences"]
    assert len(client.calls) == 1 and len(repo.finished) == 2 and not deps.incomplete
    assert deps.evidence_ids == {first["evidenceReferences"][0]["evidenceId"]}
    await read(deps, "workshop")
    await read(AgentDeps(principal(), client, "next", "trace", inquiry=Inquiry()))
    assert len(client.calls) == 3
    client.fail = True
    assert (await read(deps, "garage"))["status"] == "TIMED_OUT"
    client.fail = False
    assert (await read(deps, "garage"))["status"] == "SUCCEEDED"


async def test_denied_repeat_is_audited_without_a_second_read_or_cross_run_grant(settings):
    class Client(DeviceService):
        async def read(self, name, *args, identity=None, **kwargs):
            reply = await super().read(name, *args, identity=identity, **kwargs)
            if len(self.calls) == 1:
                raise ServiceError("FORBIDDEN", 403, "blocked")
            return reply

    repo = ToolRepository()
    client = Client()
    runner = ToolRunner(settings, repo)
    deps = AgentDeps(principal(), client, "run", "trace", inquiry=Inquiry())
    args = {"deviceId": "station"}
    first = await runner.execute("get_device_detail", args, deps)
    second = await runner.execute("get_device_detail", args, deps)
    assert first["errorCode"] == "FORBIDDEN" and second["errorCode"] == "QUERY_ALREADY_DENIED"
    assert second["authorization"] == "DENIED" and second["status"] == "REJECTED"
    assert len(repo.finished) == 2 and len(client.calls) == 1
    assert not second["data"] and not deps.evidence_ids and deps.book.conditions == {"ACCESS"}
    other = await runner.execute("get_device_detail", {"deviceId": "another"}, deps)
    assert other["status"] == "SUCCEEDED"
    next_run = AgentDeps(principal(), client, "next", "trace", inquiry=Inquiry())
    assert (await runner.execute("get_device_detail", args, next_run))["status"] == "SUCCEEDED"
    assert len(client.calls) == 3


@pytest.mark.parametrize("planning", [False, True])
async def test_optional_planning_in_harness_preserves_tools_and_citation_checks(settings, planning):
    client = DeviceService()
    runner = ToolRunner(settings, ToolRepository())
    deps = AgentDeps(principal(), client, "run", "trace")

    def model(messages, info):
        replies = [
            part.content for message in messages for part in message.parts
            if isinstance(part, ToolReturnPart)
        ]
        if not replies:
            return ModelResponse(parts=[ToolCallPart("get_device_detail", {"deviceId": "P2"})])
        result = replies[-1]
        assert ("investigationProgress" in result) == planning
        ref = result["evidenceReferences"][0]
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {
            "findings": [{**ref["observations"][0], "evidenceId": ref["evidenceId"]}],
            "gaps": [], "actions": ["CONFIRM_DEVICE"],
        })])

    ops = OpsAgent(settings, model=FunctionModel(model), tools=runner.tools())
    with patch("app.agent.make_inquiry", return_value=Inquiry() if planning else None):
        answer = await ops.run("设备 P2 在线吗？", deps)
    assert client.calls == [("get_device_detail", "P2")]
    assert set(answer.facts[0].evidenceIds) == deps.evidence_ids
    assert bool(answer.recommendations) != planning
