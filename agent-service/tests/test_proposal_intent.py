from types import SimpleNamespace

import pytest
from test_tools import principal

from app.agent import AgentDeps, QueryGuidance
from app.draft_intent import requested_proposal


@pytest.mark.parametrize("question", [
    "这台需要安排维修吗？",
    "能否查下为什么已经创建工单？",
    "若设备仍未恢复，请准备维修工单。",
    "解释“为仓库设备生成维修工单草稿”的含义",
    "查看工单记录，先别派修",
    "请为门厅生成工单草稿。算了，取消派修。",
    "查询工单进度",
])
def test_non_actions_stay_read_only(question):
    assert not requested_proposal(question)


@pytest.mark.parametrize("question", [
    "为这台设备安排维修，等我确认",
    "请生成对应故障的维修工单草稿，不得自动创建正式工单。",
    "请为指定故障准备维修草稿",
    "为设备生成手工工单草稿。等待主管审阅。",
])
def test_current_message_can_request_a_proposal(question):
    assert requested_proposal(question)


async def test_draft_is_advertised_only_for_this_turn_with_permission_and_once():
    deps = AgentDeps(
        principal({"agent.use", "agent.draft.prepare", "workorder.create"}), None, "run", "trace"
    )
    tools = [SimpleNamespace(name="query_devices"), SimpleNamespace(name="prepare_work_order")]
    ctx = SimpleNamespace(deps=deps)
    capability = QueryGuidance()
    assert await capability.prepare_tools(ctx, tools) == tools[:1]
    deps.draft_requested = True
    assert await capability.prepare_tools(ctx, tools) == tools
    deps.book.draft_ready = True
    assert await capability.prepare_tools(ctx, tools) == tools[:1]
    deps.book.draft_ready = False
    deps.principal = principal()
    assert await capability.prepare_tools(ctx, tools) == tools[:1]
