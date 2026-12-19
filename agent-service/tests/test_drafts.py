import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import event, select
from test_repository import database as database

from app.draft_schemas import PrepareWorkOrder
from app.drafts import DraftRepository
from app.errors import ServiceError
from app.models import CommandOutbox, Confirmation, Draft, DraftRevision, Execution
from app.repository import now


def payload(**updates):
    return {
        "sourceType": "MANUAL",
        "deviceItems": [
            {"deviceId": "ipc-1", "deviceRole": "MAIN", "issueDescription": "持续离线"}
        ],
        "title": "入口设备排查",
        "description": "核查连接与供电",
        "expectedResult": "恢复录像并核查",
        "priority": "P3",
        **updates,
    }


@pytest.mark.parametrize(
    "updates",
    [
        {"assignedRepairerId": "attacker"},
        {"createdBy": "attacker"},
        {"sourceType": "LEGACY_ALARM"},
        {"sourceType": "INCIDENT"},
        {"incidentId": "inc-1"},
        {"priority": None},
        {
            "deviceItems": [
                {"deviceId": "ipc-1", "deviceRole": "RELATED", "issueDescription": "核查"}
            ]
        },
    ],
)
def test_draft_arguments_reject_unauthorized_fields_and_invalid_shapes(updates):
    with pytest.raises(ValidationError):
        PrepareWorkOrder.model_validate(payload(**updates))


def running(database):
    repo, owner = DraftRepository(database.sessions), uuid.uuid4().hex
    conversation = repo.create_conversation(owner, "工单草稿")
    run, _ = repo.start_run(
        owner, conversation["conversationId"], "请生成维修草稿", uuid.uuid4().hex, "trace"
    )
    repo.begin_run(owner, run, 60)
    return repo, owner, run


def propose(repo, owner, run, origin="call-1", **updates):
    command = PrepareWorkOrder.model_validate(payload(**updates)).command()
    return repo.propose(owner, run, run + origin, command, [], "park-1", 1800)


async def test_incident_draft_needs_only_incident_query_and_still_revalidates_business(
    database, settings
):
    import httpx
    from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart
    from pydantic_ai.models.function import FunctionModel

    from app.agent import AgentDeps, OpsAgent
    from app.business_client import BusinessApiClient, Principal
    from app.drafts import DraftService
    from app.service_identity import ServiceIdentity
    from app.tools import ToolRunner

    repo, owner, run = running(database)
    config = settings.model_copy(update={"max_model_requests": 3, "max_tool_calls": 5})
    principal = Principal(
        owner,
        "session",
        1,
        frozenset(
            {"agent.use", "incident.read", "device.read", "agent.draft.prepare", "workorder.create"}
        ),
        "test-token",
    )
    requests = []
    incident = {
        "incidentId": "incident-one",
        "incidentNo": "IN-001",
        "title": "通信异常",
        "status": "OPEN",
        "priority": "P2",
        "rootCauseStatus": "UNCONFIRMED",
        "version": 1,
        "candidateRootDeviceId": "ipc-1",
        "anomalyLinks": [{"anomalyId": "anomaly-one", "deviceId": "ipc-1"}],
    }

    def transport(request):
        requests.append((request.method, request.url.path))
        if request.method == "GET" and request.url.path.endswith("/incidents/incident-one"):
            data = incident
        elif request.method == "POST" and request.url.path.endswith("/workorders/validate"):
            data = {"parkId": "park-1", "priority": "P2"}
        else:
            raise AssertionError("Unexpected extra query or formal business command")
        return httpx.Response(200, json={"code": "OK", "data": data})

    def model(messages, info):
        results = [
            part.content
            for message in messages
            for part in message.parts
            if isinstance(part, ToolReturnPart)
        ]
        if not results:
            return ModelResponse(
                parts=[ToolCallPart("get_incident_detail", {"incidentId": "incident-one"})]
            )
        evidence_id = results[0]["evidenceReferences"][0]["evidenceId"]
        if len(results) == 1:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "prepare_work_order",
                        {
                            **payload(sourceType="INCIDENT", incidentId="incident-one"),
                            "evidenceReferenceIds": [evidence_id],
                        },
                    )
                ]
            )
        raise AssertionError("A committed draft must not require another provider response")

    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
        business = BusinessApiClient(http, config, ServiceIdentity(config.service_key_file))
        runner = ToolRunner(config, repo)
        drafts = DraftService(config, repo, runner, business)
        agent = OpsAgent(config, model=FunctionModel(model), tools=(*runner.tools(), drafts.tool()))
        answer = await agent.run(
            "请为指定故障准备维修草稿", AgentDeps(principal, business, run, "trace")
        )
    assert answer.facts and "IN-001" in answer.facts[0].statement
    assert "incident-one" not in answer.facts[0].statement
    assert "尚未正式派修" in answer.recommendations[0]
    view = repo.run_view(owner, run)
    assert view["toolCallCount"] == 2 and view["draftId"]
    assert view["executionStatus"] == "NOT_EXECUTED"
    assert requests == [
        ("GET", "/api/v1/incidents/incident-one"),
        ("GET", "/api/v1/incidents/incident-one"),
        ("POST", "/api/v1/workorders/validate"),
    ]


@pytest.mark.parametrize("allowed", [True, False])
async def test_manual_draft_stops_at_verified_receipt_only(database, settings, allowed):
    from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart
    from pydantic_ai.models.function import FunctionModel

    from app.agent import AgentDeps, OpsAgent
    from app.business_client import Principal
    from app.drafts import DraftService
    from app.tools import ToolRunner

    repo, owner, run = running(database)
    actor = Principal(owner, "session", 1, frozenset({
        "agent.use", "device.read", "agent.draft.prepare", "workorder.create",
    }), "token")

    class Business:
        async def read(self, *_, identity, **kwargs):
            return {"deviceId": identity, "connectivityStatus": "OFFLINE"}

        async def validate_work_order(self, *_):
            if not allowed:
                raise ServiceError("DRAFT_INVALIDATED", 409, "状态变化")
            return {"priority": "P3", "parkId": "site"}

    responses = []

    def model(messages, info):
        results = [
            part.content for message in messages for part in message.parts
            if isinstance(part, ToolReturnPart)
        ]
        responses.append(len(results))
        if not results:
            return ModelResponse(parts=[ToolCallPart("get_device_detail", {"deviceId": "ipc-1"})])
        if len(results) == 1:
            evidence = results[0]["evidenceReferences"][0]["evidenceId"]
            return ModelResponse(parts=[
                ToolCallPart("prepare_work_order", payload(evidenceReferenceIds=[evidence]))
            ])
        assert not allowed and results[-1]["status"] == "REJECTED"
        return ModelResponse(parts=[ToolCallPart(
            info.output_tools[0].name, {"findings": [], "actions": [], "gaps": ["DRAFT"]}
        )])

    runner = ToolRunner(settings, repo)
    business = Business()
    drafts = DraftService(settings, repo, runner, business)
    ops = OpsAgent(settings, model=FunctionModel(model), tools=(*runner.tools(), drafts.tool()))
    deps = AgentDeps(actor, business, run, "trace")
    answer = await ops.run("请准备维修工单草稿，等我确认。", deps)
    repo.finish_run(owner, run, "SUCCEEDED", answer.model_dump(), selection=deps.book.selection)
    saved = repo.run_view(owner, run)
    assert saved["executionStatus"] == "NOT_EXECUTED"
    if allowed:
        assert responses == [0, 1]
        assert saved["status"] == "WAITING_CONFIRMATION" and saved["draftId"]
        assert set(answer.facts[0].evidenceIds) == deps.evidence_ids
        assert "尚未正式派修" in answer.recommendations[0]
    else:
        assert responses == [0, 1, 2] and not saved["draftId"]
        assert answer.unknowns and not answer.recommendations and not answer.facts


def test_draft_tool_idempotency_revision_and_owner(database):
    repo, owner, run = running(database)
    first = propose(repo, owner, run)
    assert first["status"] == "PENDING_CONFIRMATION"
    assert propose(repo, owner, run)["draftId"] == first["draftId"]
    changed = propose(repo, owner, run, "call-2", title="复核后更新描述")
    assert changed["revision"] == 2 and changed["contentHash"] != first["contentHash"]
    with pytest.raises(ServiceError):
        propose(repo, owner, run)
    with pytest.raises(ServiceError) as error:
        repo.draft("another-owner", first["draftId"])
    assert error.value.status == 404
    with database.sessions() as session:
        assert (
            len(
                session.scalars(
                    select(DraftRevision).where(DraftRevision.draft_id == first["draftId"])
                ).all()
            )
            == 2
        )
        for model in (Execution, Confirmation, CommandOutbox):
            assert not session.scalars(
                select(model).where(model.draft_id == first["draftId"])
            ).all()


def test_unconfirmed_expiry_keeps_business_unexecuted(database):
    repo, owner, run = running(database)
    draft = propose(repo, owner, run)
    repo.finish_run(
        owner,
        run,
        "SUCCEEDED",
        {"facts": [], "inferences": [], "recommendations": [], "unknowns": ["待确认"]},
    )
    assert repo.run_view(owner, run)["status"] == "WAITING_CONFIRMATION"
    with database.sessions.begin() as session:
        session.get(Draft, draft["draftId"]).expires_at = now() - timedelta(seconds=1)
    assert repo.draft(owner, draft["draftId"])["status"] == "EXPIRED"
    assert repo.run_view(owner, run)["executionStatus"] == "NOT_EXECUTED"


def decide(repo, owner, draft, action="CONFIRM", key="confirm-1"):
    return repo.decide(
        owner, draft["draftId"], draft["revision"], draft["contentHash"], action, key, "trace"
    )


def test_repeated_and_concurrent_confirmation_queue_one_command(database):
    repo, owner, run = running(database)
    draft = propose(repo, owner, run)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: decide(repo, owner, draft), range(4)))
    ids = {r["execution"]["executionId"] for r in results}
    assert len(ids) == 1
    with database.sessions() as session:
        for model in (Confirmation, Execution, CommandOutbox):
            assert (
                len(session.scalars(select(model).where(model.draft_id == draft["draftId"])).all())
                == 1
            )
        execution = session.scalar(select(Execution).where(Execution.draft_id == draft["draftId"]))
        command = session.scalar(
            select(CommandOutbox).where(CommandOutbox.draft_id == draft["draftId"])
        )
        assert execution.idempotency_key == command.idempotency_key
        assert "token" not in str(command.payload_json).lower()
    assert decide(repo, owner, draft, key="another-key")["execution"]["executionId"] in ids
    with pytest.raises(ServiceError):
        decide(repo, owner, draft, "REJECT", "reject-after-confirm")


def test_confirmation_transaction_rolls_back_all_three_records(database):
    repo, owner, run = running(database)
    draft = propose(repo, owner, run)

    def interrupt(*_):
        raise RuntimeError("simulate process failure before outbox insert")

    event.listen(CommandOutbox, "before_insert", interrupt)
    try:
        with pytest.raises(RuntimeError):
            decide(repo, owner, draft)
    finally:
        event.remove(CommandOutbox, "before_insert", interrupt)
    assert repo.draft(owner, draft["draftId"])["status"] == "PENDING_CONFIRMATION"
    with database.sessions() as session:
        for model in (Confirmation, Execution, CommandOutbox):
            assert not session.scalars(
                select(model).where(model.draft_id == draft["draftId"])
            ).all()


def test_rejection_expiry_revision_and_key_reuse(database):
    repo, owner, run = running(database)
    old = propose(repo, owner, run)
    draft = propose(repo, owner, run, "edited", description="补充现场排查")
    with pytest.raises(ServiceError) as error:
        decide(repo, owner, old)
    assert error.value.code == "DRAFT_REVISION_MISMATCH"
    assert decide(repo, owner, draft, "REJECT")["execution"] is None
    assert decide(repo, owner, draft, "REJECT")["status"] == "REJECTED"
    conversation = repo.create_conversation(owner, "another")
    run2, _ = repo.start_run(owner, conversation["conversationId"], "维修", "new-run", "trace")
    repo.begin_run(owner, run2, 60)
    next_draft = propose(repo, owner, run2)
    with pytest.raises(ServiceError) as error:
        decide(repo, owner, next_draft)
    assert error.value.code == "IDEMPOTENCY_KEY_REUSED"
    with database.sessions.begin() as session:
        session.get(Draft, next_draft["draftId"]).expires_at = now() - timedelta(seconds=1)
    with pytest.raises(ServiceError) as error:
        decide(repo, owner, next_draft, key="expired")
    assert error.value.code == "DRAFT_EXPIRED"
    assert repo.draft(owner, next_draft["draftId"])["status"] == "EXPIRED"


async def test_changed_business_state_invalidates_before_confirmation(database, settings):
    from app.business_client import Principal
    from app.draft_schemas import DraftDecision
    from app.drafts import DraftService

    repo, owner, run = running(database)
    draft = propose(repo, owner, run)

    class Core:
        async def read(self, *_, **__):
            return {"deviceId": "ipc-1", "name": "入口摄像机"}

        async def validate_work_order(self, *_):
            raise ServiceError("CONFLICT", 409, "设备业务状态已变化")

    principal = Principal(
        owner,
        "session",
        1,
        frozenset(
            {
                "agent.use",
                "device.read",
                "workorder.create",
                "agent.draft.prepare",
                "agent.draft.confirm",
            }
        ),
        "not-persisted",
    )
    service = DraftService(settings, repo, None, Core())
    with pytest.raises(ServiceError) as error:
        await service.decision(
            principal,
            draft["draftId"],
            DraftDecision(draftRevision=1, contentHash=draft["contentHash"]),
            "CONFIRM",
            "decision",
            "trace",
        )
    assert error.value.code == "DRAFT_INVALIDATED"
    assert repo.draft(owner, draft["draftId"])["status"] == "INVALIDATED"
    assert repo.run_view(owner, run)["executionStatus"] == "NOT_EXECUTED"


@pytest.mark.parametrize("missing_reference", [False, True])
async def test_changed_evidence_cannot_hide_a_confirmed_receipt_or_bypass_current_access(
    database, settings, monkeypatch, missing_reference
):
    from app.business_client import Principal
    from app.draft_schemas import DraftDecision
    from app.drafts import DraftService
    from app.schemas import DraftView

    repo, owner, run = running(database)
    draft = repo.propose(
        owner,
        run,
        run + "receipt",
        PrepareWorkOrder.model_validate(payload()).command(),
        ["evidence-one", "missing-reference"] if missing_reference else ["evidence-one"],
        "park-1",
        1800,
    )

    class Core:
        denied = False

        async def read(self, *_, **__):
            if self.denied:
                raise ServiceError("FORBIDDEN", 403, "无当前设备访问权")
            return {"deviceId": "ipc-1", "name": "入口摄像机"}

    # Reject an inaccessible source and a partial set whose remaining source is accessible.
    monkeypatch.setattr(repo, "evidence", lambda *_: [{"evidenceId": "evidence-one"}])

    class Tools:
        async def revalidate(self, *_):
            return missing_reference

    principal = Principal(
        owner,
        "session",
        1,
        frozenset({"agent.use", "workorder.create", "agent.draft.confirm"}),
        "token",
    )
    business = Core()
    service = DraftService(settings, repo, Tools(), business)
    with pytest.raises(ServiceError) as error:
        await service.visible(principal, draft["draftId"], "trace")
    assert error.value.code == "DRAFT_EVIDENCE_INVALID"
    confirmed = decide(repo, owner, draft)
    visible = await service.visible(principal, draft["draftId"], "trace")
    assert visible["evidenceStatus"] == "UNAVAILABLE"
    assert DraftView.model_validate(visible).model_dump()["evidenceStatus"] == "UNAVAILABLE"
    assert visible["relatedEvidenceReferences"] == []
    assert visible["execution"]["executionId"] == confirmed["execution"]["executionId"]
    repeated = await service.decision(
        principal,
        draft["draftId"],
        DraftDecision(draftRevision=draft["revision"], contentHash=draft["contentHash"]),
        "CONFIRM",
        "repeat",
        "trace",
    )
    assert repeated["execution"]["executionId"] == confirmed["execution"]["executionId"]
    business.denied = True
    with pytest.raises(ServiceError) as error:
        await service.visible(principal, draft["draftId"], "trace")
    assert error.value.status == 403


async def test_full_length_draft_uses_bounded_audit_and_permission_denials_are_recorded(
    database, settings
):
    import json

    from app.agent import AgentDeps
    from app.business_client import Principal
    from app.drafts import DraftService
    from app.models import ToolCall
    from app.tools import ToolRunner

    repo, owner, run = running(database)

    class Core:
        async def read(self, *_, **__):
            return {"deviceId": "ipc-1", "name": "入口摄像机"}

        async def validate_work_order(self, *_):
            return {"parkId": "park-1", "priority": "P3"}

    principal = Principal(
        owner,
        "session",
        1,
        frozenset({"agent.use", "workorder.create", "agent.draft.prepare"}),
        "not-persisted",
    )
    runner = ToolRunner(settings, repo)
    service = DraftService(settings, repo, runner, Core())
    deps = AgentDeps(principal, service.business, run, "trace")
    missing = await service.prepare(payload(), deps, "missing")
    assert missing["errorCode"] == "DRAFT_TARGET_UNSUPPORTED"
    assert repo.run_view(owner, run)["draftId"] is None
    device = await runner.execute("get_device_detail", {"deviceId": "ipc-1"}, deps)
    result = await service.prepare(
        payload(
            description="检" * 2000,
            evidenceReferenceIds=[device["evidenceReferences"][0]["evidenceId"]],
        ),
        deps,
        "full-length",
    )
    assert result["status"] == "SUCCEEDED"
    assert len(repo.draft(owner, result["data"]["draftId"])["payload"]["description"]) == 2000
    with database.sessions() as session:
        call = session.scalar(
            select(ToolCall).where(
                ToolCall.run_id == run,
                ToolCall.tool_name == "prepare_work_order",
                ToolCall.status == "SUCCEEDED",
            )
        )
        assert len(call.input_summary) < 1000 and json.loads(call.input_summary)["argumentsHash"]
    unauthorized = Principal(owner, "session", 1, frozenset({"agent.use"}), "not-persisted")
    denied = await service.prepare(
        payload(), AgentDeps(unauthorized, service.business, run, "trace"), "denied"
    )
    assert denied["authorization"] == "DENIED"
