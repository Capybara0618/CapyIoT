"""Development examples for the field-level answer contract, independent of evaluation labels."""

import logging
from datetime import UTC, datetime, timedelta

import pytest
from investigation_eval import retry_reasons
from pydantic import ValidationError
from pydantic_ai.messages import ModelResponse, RetryInfo, ToolCallPart, ToolReturnPart, is_retry
from pydantic_ai.models.function import FunctionModel
from test_tools import ToolRepository, principal

from app.agent import AgentDeps, OpsAgent
from app.draft_schemas import PrepareWorkOrder
from app.investigation import EvidenceBook, Finding, Investigation
from app.runtime import QueryRuntime
from app.tool_schemas import DeviceDetail, EvidenceView
from app.tools import ToolRunner, visibility_hash


def reference(key="source1"):
    return EvidenceView(
        evidenceId=key,
        sourceId="call1",
        sourceContext="device",
        retrievedAt=datetime.now(UTC).isoformat(),
        freshnessStatus="FRESH",
        completeness="COMPLETE",
        summary="本轮查询",
    )


def test_first_observation_is_distinct_from_recovery_and_query_time():
    book = EvidenceBook()
    row = dict(
        deviceId="cam-7", anomalyId="a7", anomalyType="DEVICE_CONNECTION_LOST",
        firstObservedAt="2026-03-01T09:00:00+08:00", recoveredAt="2026-03-01T01:05:00Z",
        status="RECOVERED", version=2,
    )
    book.register("query_anomalies", {}, {"items": [row], "total": 1}, reference())
    first = next(key for key in book.entries if key.kind == "ANOMALY_FIRST")
    assert (first.subjectId, first.value, first.at) == (
        "a7", "DEVICE_CONNECTION_LOST", "2026-03-01T01:00:00Z",
    )
    assert "cam-7" in book.entries[first][0] and "失联" in book.entries[first][0]
    recovery = next(key for key in book.entries if key.kind == "ANOMALY")
    assert recovery.at == "2026-03-01T01:05:00Z"
    wrong = first.model_copy(update={"at": recovery.at})
    assert book.reject_reason(Investigation(findings=[wrong], actions=[], gaps=[]))
    book = EvidenceBook()
    row.update(firstObservedAt=None, status="ACTIVE", recoveredAt=None)
    book.register("query_anomalies", {}, {"items": [row], "total": 1}, reference())
    assert not any(key.kind == "ANOMALY_FIRST" for key in book.entries)


def camera(book, *, key="source1", device="ipc-q", stream="AVAILABLE", age=2):
    row = DeviceDetail.model_validate(
        {
            "deviceId": device,
            "managedSource": "HIKVISION",
            "connectivityStatus": "ONLINE",
            "dataFreshness": "FRESH",
            "stateVersion": 8,
            "cameraObservation": {
                "deviceAccess": "AVAILABLE",
                "streamStatus": stream,
                "checkedAt": datetime.now(UTC) - timedelta(seconds=age),
                "monitoringStatus": "RUNNING",
            },
        }
    )
    return book.register(
        "get_device_detail", {"deviceId": device}, row.model_dump(mode="json"), reference(key)
    )


def plan(observation, key="source1", **overrides):
    chosen = Finding.model_validate({**observation.model_dump(), "evidenceId": key, **overrides})
    return Investigation(findings=[chosen], actions=[], gaps=[])


def test_valid_query_id_cannot_substitute_for_target_time_or_field():
    book = EvidenceBook()
    first = camera(book, stream="VERIFYING")
    camera(book, device="ipc-z", key="source2")
    video = next(obs for obs in first if obs.kind == "STREAM")
    assert book.reject_reason(plan(video)) is None
    rendered = book.render(plan(video))
    assert "仍在核验" in rendered.facts[0].statement
    assert "收到视频" not in rendered.facts[0].statement
    for overrides in [
        {"value": "AVAILABLE"},
        {"subjectId": "ipc-z"},
        {"kind": "RECORDING"},
        {"at": "2026-03-08T01:00:00Z"},
        {"key": "source2"},
    ]:
        assert book.reject_reason(plan(video, **overrides))
    with pytest.raises(ValidationError):
        plan(video, statement="允许直接派修")


@pytest.mark.parametrize("age", [60, 80, -10])
def test_stale_or_invalid_samples_cannot_support_online_or_access(age):
    fields = camera(EvidenceBook(), age=age)
    assert [(obs.kind, obs.value) for obs in fields] == [("MONITORING", "INTERRUPTED")]


def test_missing_evidence_does_not_cancel_observed_facts_on_other_devices():
    book = EvidenceBook()
    values = camera(book, device="station-left")
    camera(book, key="source2", device="station-right", stream="UNKNOWN")
    selected = [plan(v).findings[0] for v in values if v.kind in {"MONITORING", "STREAM"}]
    result = Investigation(findings=selected, actions=[], gaps=["VIDEO", "MONITORING"])
    assert book.reject_reason(result) is None
    answer = book.render(result)
    assert "列出的设备和采样时刻" in answer.unknowns[0]
    assert "无法证明期间一直正常" in answer.unknowns[1]
    assert all("station-left" in fact.statement for fact in answer.facts)


@pytest.mark.parametrize(("age", "why"), [(61, "已过期"), (-20, "晚于查询时间")])
def test_monitoring_explains_the_time_limit_without_guessing_outage(age, why):
    book = EvidenceBook()
    (observed,) = camera(book, age=age)
    text = book.render(plan(observed)).facts[0].statement
    assert why in text
    assert "物理故障" not in text


def test_conflicting_version_is_blocked_but_older_independent_snapshots_keep_their_time():
    book = EvidenceBook()
    row = {
        "items": [{"deviceId": "lab-d", "connectivityStatus": "OFFLINE", "stateVersion": 8}],
        "total": 1,
    }
    before = book.register("query_devices", {}, row, reference("list"))[0]
    current = camera(book, device="lab-d")
    assert book.reject_reason(plan(before, key="list"))
    assert book.reject_reason(plan(current[0]))
    assert (
        book.reject_reason(Investigation(findings=[], gaps=["CONFLICT"], actions=["RETRY"])) is None
    )
    next_snapshot = reference("new")
    next_snapshot.retrievedAt = (datetime.now(UTC) + timedelta(seconds=1)).isoformat()
    row["items"][0].update(stateVersion=9, connectivityStatus="ONLINE")
    latest = book.register("query_devices", {}, row, next_snapshot)[0]
    assert book.reject_reason(plan(latest, key="new")) is None


def test_empty_query_arguments_are_not_draft_target_evidence():
    book = EvidenceBook()
    book.register("query_devices", {"keyword": "private"}, {"items": [], "total": 0}, reference())
    draft = PrepareWorkOrder.model_validate(
        {
            "title": "检查",
            "description": "现场核查",
            "expectedResult": "恢复",
            "sourceType": "MANUAL",
            "priority": "P3",
            "evidenceReferenceIds": ["source1"],
            "deviceItems": [
                {"deviceId": "private", "issueDescription": "核查", "deviceRole": "MAIN"}
            ],
        }
    )
    assert not book.covers_draft(draft)
    camera(book, device="private", key="source2")
    assert not book.covers_draft(draft)
    draft.evidenceReferenceIds = ["source2"]
    assert book.covers_draft(draft)
    assert book.reject_reason(Investigation(findings=[], actions=["REVIEW_DRAFT"], gaps=["ROOT"]))


def test_approval_refuses_evidence_from_a_different_incident_or_ended_link():
    book = EvidenceBook()
    incident = {
        "incidentId": "f-2",
        "version": 1,
        "status": "OPEN",
        "rootCauseStatus": "UNKNOWN",
        "anomalyLinks": [{"deviceId": "camera", "unlinkedAt": "2025-05-04T10:00:00Z"}],
    }
    book.register("get_incident_detail", {"incidentId": "f-2"}, incident, reference())
    draft = PrepareWorkOrder.model_validate(
        {
            "sourceType": "INCIDENT",
            "incidentId": "f-2",
            "evidenceReferenceIds": ["source1"],
            "title": "检查",
            "description": "现场核查",
            "expectedResult": "恢复",
            "deviceItems": [
                {"deviceId": "camera", "deviceRole": "MAIN", "issueDescription": "中断"}
            ],
        }
    )
    assert not book.covers_draft(draft)
    incident["anomalyLinks"][0]["unlinkedAt"] = None
    incident["incidentId"] = "f-3"
    book.register("get_incident_detail", {"incidentId": "f-3"}, incident, reference("source2"))
    draft.evidenceReferenceIds = ["source1", "source2"]
    assert not book.covers_draft(draft)


def test_removal_of_an_acceptance_record_hides_the_historical_reference():
    order = {"workOrderId": "15", "acceptanceRecords": [{"acceptanceId": "a"}]}
    assert visibility_hash(order) != visibility_hash({**order, "acceptanceRecords": []})


async def test_missing_citation_suppresses_whole_history_and_logs_only_recheck_metadata(
    settings, caplog
):
    class Repository:
        def run_view(self, *_):
            return {
                "answer": {
                    "facts": [
                        {
                            "statement": "private-business-content",
                            "evidenceIds": ["remaining", "gone"],
                        }
                    ]
                }
            }

        def evidence(self, *_):
            return [{"evidenceId": "remaining"}]

    class Tools:
        async def visibility_status(self, *_):
            return "VISIBLE"

    runtime = QueryRuntime(settings, Repository(), Tools(), None, None, None)
    with caplog.at_level(logging.INFO, logger="capyiot.agent.runtime"):
        view = await runtime.visible_run(principal(), "test", "trace")
    assert not view["answer"] and not view["evidenceReferences"]
    assert view["contentStatus"] == "REDACTED_BY_CURRENT_AUTHORIZATION"
    assert "evidence_recheck run=test stage=read" in caplog.text
    assert "private-business-content" not in caplog.text


async def test_model_can_recover_by_selecting_a_supported_observation_after_retry(settings):
    class Core:
        async def read(self, *_, **__):
            return {"deviceId": "door", "connectivityStatus": "UNKNOWN"}

    def answer(messages, info):
        parts = [part for message in messages for part in message.parts]
        results = [
            part.content
            for part in parts
            if isinstance(part, ToolReturnPart) and not is_retry(part)
        ]
        if not results:
            return ModelResponse(parts=[ToolCallPart("get_device_detail", {"deviceId": "door"})])
        ref = results[0]["evidenceReferences"][0]
        selected = {**ref["observations"][0], "evidenceId": ref["evidenceId"]}
        if not any(is_retry(part) for part in parts):
            selected["value"] = "OFFLINE"
        else:
            reasons = retry_reasons(parts, info.output_tools[0].name)
            assert len(reasons) == 1 and "不匹配" in reasons[0]
        return ModelResponse(
            parts=[
                ToolCallPart(
                    info.output_tools[0].name,
                    {"findings": [selected], "actions": ["CHECK_MONITORING"], "gaps": ["MISSING"]},
                )
            ]
        )

    repo = ToolRepository()
    runner = ToolRunner(settings, repo)
    agent = OpsAgent(settings, model=FunctionModel(answer), tools=runner.tools())
    deps = AgentDeps(principal(), Core(), "single-run", "trace")
    result = await agent.run("这台设备是不是坏了？", deps)
    assert len(repo.started) == 1 and "未知" in result.facts[0].statement
    assert "离线" not in result.facts[0].statement
    assert set(result.model_dump()) == {"facts", "inferences", "recommendations", "unknowns"}


def test_protocol_or_business_retries_do_not_count_as_candidate_rejections():
    parts = [
        ToolReturnPart("query_devices", {"items": []}),
        ToolReturnPart(
            "query_devices", "retry query", outcome="retried", retry=RetryInfo(cause="model_retry")
        ),
        ToolReturnPart(
            "answer", "error detail", outcome="retried", retry=RetryInfo(cause="validation_error")
        ),
    ]
    assert retry_reasons(parts, "answer") == ["SCHEMA_ERROR", "SCHEMA_ERROR"]


async def test_repeat_diagnostics_never_cache_an_authorization_result(settings, caplog):
    class Core:
        calls = 0

        async def read(self, *_, **__):
            self.calls += 1
            return {"items": [], "total": 0, "page": 1, "size": 20}

    runner = ToolRunner(settings, ToolRepository())
    deps = AgentDeps(principal(), Core(), "scope", "trace")
    with caplog.at_level(logging.INFO, logger="capyiot.agent.tools"):
        for _ in range(2):
            await runner.execute("query_devices", {"keyword": "unlogged-business-name"}, deps)
    assert deps.business.calls == 2
    assert "repeated_query=True" in caplog.text
    assert "unlogged-business-name" not in caplog.text
