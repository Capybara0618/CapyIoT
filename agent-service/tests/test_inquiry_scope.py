from types import SimpleNamespace

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart, is_retry
from pydantic_ai.models.function import FunctionModel
from test_inquiry import finding
from test_tools import ToolRepository, principal

from app.agent import AgentDeps, OpsAgent
from app.inquiry import Inquiry
from app.inquiry_scope import InquiryScope
from app.investigation import Investigation
from app.tools import ToolRunner


def page(*rows):
    return dict(items=list(rows), page=1, size=20, total=len(rows))


def order(number, incident):
    return dict(
        workOrderId=number, workOrderNo="wo-" + number, incidentId=incident,
        sourceType="INCIDENT", title="排查", status="ASSIGNED", priority="P3", version=1,
    )


def test_unrelated_order_or_partial_id_cannot_substitute_for_target():
    scope = InquiryScope()
    scope.begin("设备 cam-73 的工单？", None)
    row = order("73", "cam-73")
    scope.observe("query_work_orders", {}, page(row))
    assert not scope.matches("73")
    scope.observe("get_maintenance_history", {}, page({
        **row, "deviceItems": [{"deviceId": "cam-732"}],
    }))
    assert not scope.matches("73")
    scope.observe("query_work_orders", {"deviceId": "cam-73"}, page(order("217", "alarm")))
    assert scope.matches("217")


def test_multiple_explicit_orders_and_asset_aliases_remain_eligible():
    scope = InquiryScope()
    scope.begin("查工单 130 和 297，还有摄像机 ABC-23 的验收结果", None)
    scope.observe("query_devices", {}, page(dict(deviceId="d", assetCode="ABC-23")))
    scope.observe("query_work_orders", {}, page(order("130", "b"), order("297", "a")))
    scope.observe("query_work_orders", {"deviceId": "d"}, page(order("455", "e")))
    assert all(scope.matches(key) for key in ("130", "297", "455"))
    assert not scope.matches("45")


def test_priority_and_clock_are_not_object_ids():
    scope = InquiryScope()
    scope.begin("2026-05-03T09:45:00Z 前的优先级 P3 工单", None)
    assert not scope.literals


@pytest.mark.parametrize(("question", "ambiguous"), [
    ("当时走的哪个上联？", True),
    ("恢复那一刻呢？", False),
    ("凌晨三点当时呢？", False),
    ("指定 08:39 那时呢？", False),
    ("两次分别连哪台？", False),
    ("改看现在。", False),
])
def test_time_selection_needs_one_basis(question, ambiguous):
    history = SimpleNamespace(event_options=tuple(
        dict(subjectId="shed", at=f"2025-06-01T{time}:00Z") for time in ["05:41", "08:39"]
    ))
    scope = InquiryScope()
    scope.begin(question, history)
    plan = Investigation(findings=[finding("NETWORK", "old")], gaps=[], actions=[])
    assert bool(scope.reject_reason(plan)) == ambiguous
    assert not scope.reject_reason(Investigation(
        findings=[finding("CONNECTIVITY_CHANGE", "ONLINE>UNKNOWN")],
        gaps=["CLARIFY_TIME"], actions=[],
    ))


def test_access_denial_does_not_suggest_operations_on_hidden_objects():
    inquiry = Inquiry()
    inquiry.scope.access_blocked = True
    plan = Investigation(findings=[], gaps=["ACCESS"], actions=["VERIFY_ACCESS", "RETRY"])
    assert not inquiry.finish(plan).actions


async def test_sdk_rejects_well_cited_but_unrelated_order_then_accepts_filtered_order(settings):
    class Orders:
        async def read(self, tool, *_, filters, **kwargs):
            assert tool == "query_work_orders"
            if filters.get("deviceId") == "Gate-91":
                return page(order("34", "alarm"))
            return page(order("91", "other"))

    def model(messages, info):
        parts = [part for message in messages for part in message.parts]
        results = [p.content for p in parts if isinstance(p, ToolReturnPart) and not is_retry(p)]
        if not results:
            return ModelResponse(parts=[ToolCallPart("query_work_orders", {})])
        if len(results) == 1 and any(is_retry(p) for p in parts):
            return ModelResponse(parts=[ToolCallPart("query_work_orders", {"deviceId": "Gate-91"})])
        ref = results[-1]["evidenceReferences"][0]
        item = next(o for o in ref["observations"] if o["kind"] == "ORDER")
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {
            "findings": [{**item, "evidenceId": ref["evidenceId"]}], "gaps": [], "actions": [],
        })])

    runner = ToolRunner(settings, ToolRepository())
    agent = OpsAgent(settings, model=FunctionModel(model), tools=runner.tools())
    deps = AgentDeps(principal(), Orders(), "run", "trace")
    answer = await agent.run("Gate-91 维修单进度如何？", deps)
    assert len(deps.evidence_ids) == 2 and len(answer.facts) == 1
    assert "34" in answer.facts[0].statement
