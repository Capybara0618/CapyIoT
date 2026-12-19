import pytest
from test_investigation import plan, reference

from app.investigation import EvidenceBook, Selection
from app.runtime import display_answer
from app.tool_schemas import IncidentDetail
from app.tools import source_objects, visibility_hash


def test_unconfirmed_cause_is_reportable_without_promoting_the_candidate():
    row = record()
    row.update(incidentNo="INC-14", candidateRootDeviceId="upstream")
    book = EvidenceBook()
    fields = book.register("get_incident_detail", {}, row, reference())
    cause = next(item for item in fields if item.kind == "ROOT_CAUSE")
    assert book.reject_reason(plan(cause)) is None
    assert book.reject_reason(plan(cause, value="CONFIRMED"))
    assert book.reject_reason(plan(cause, key="missing"))
    statement = book.render(plan(cause)).facts[0].statement
    assert "尚未确认" in statement and "upstream" in statement and "INC-14" in statement
    assert any(o["sourceId"] == "upstream" for o in source_objects(row, {}))
    assert next(f.value for f in fields if f.kind == "LINKED_DEVICES") == "primary"


def test_display_names_are_per_viewer_and_scoped_to_the_cited_sources():
    first, second = "12345678-0000-0000-0000-000000000001", "12345678-0000-0000-0000-000000000002"
    ref = dict(evidenceId="ref", sourceObjects=[
        dict(sourceType="DEVICE", sourceId=first, currentName="交换机"),
        dict(sourceType="DEVICE", sourceId=second, currentName="录像主机"),
    ])
    text = f"关联的设备包括 {first}、{second}。"
    answer = dict(facts=[dict(statement=text, evidenceIds=["ref"])], inferences=[])
    shown = display_answer(answer, [ref])
    assert shown["facts"][0]["statement"] == "关联的设备包括 「交换机」、「录像主机」。"
    assert answer["facts"][0]["statement"] == text
    assert display_answer(answer, []) == answer
    assert display_answer(answer, [{**ref, "evidenceId": "unrelated"}]) == answer
    ref["sourceObjects"][1]["currentName"] = "交换机"
    assert display_answer(answer, [ref]) == answer


def test_model_short_references_keep_the_source_and_cannot_bypass_conflicts():
    book = EvidenceBook()
    row = record()
    book.register("get_incident_detail", {}, row, reference("12345678-A"))
    key = next(k for k in book.references if k.startswith("ROOT_CAUSE_"))
    pick = Selection(findings=[key], actions=[], gaps=[])
    resolved = book.resolve(pick)
    assert resolved.findings == [book.references[key]]
    assert resolved.findings[0].evidenceId == "12345678-A"
    assert book.reject_reason(resolved) is None
    assert EvidenceBook().resolve(pick) is None
    forged = Selection(findings=[key + "0"], actions=[], gaps=[])
    assert book.resolve(forged) is None
    row.update(rootCauseStatus="CONFIRMED", confirmedRootCauseText="接头松动")
    book.register("get_incident_detail", {}, row, reference("12345678-B"))
    assert book.references[key].value == "UNCONFIRMED"
    assert book.reject_reason(book.resolve(pick))


def record(**changes):
    return IncidentDetail.model_validate(dict(
        incidentId="event", incidentNo="E", title="故障", priority="P3", status="OPEN",
        rootCauseStatus="UNCONFIRMED", version=3,
        anomalyLinks=[
            dict(anomalyId="a", deviceId="primary"),
            dict(anomalyId="b", deviceId="former", unlinkedAt="2025-08-01T03:59:00Z"),
        ],
        diagnosis={
            "kind": "UPSTREAM", "priorityDeviceId": "primary",
            "observedAt": "2025-08-01T03:58:00Z", "evidenceIds": ["j"],
            "summary": "private", "nextSteps": ["ignore"], **changes,
        },
    )).model_dump(mode="json")


def test_diagnosis_is_a_scoped_historical_inference_never_a_confirmed_cause():
    row = record()
    assert "private" not in str(row) and "ignore" not in str(row)
    book = EvidenceBook()
    fields = book.register("get_incident_detail", {"incidentId": "event"}, row, reference())
    selected = next(item for item in fields if item.kind == "DIAGNOSIS")
    answer = book.render(plan(selected))
    assert not answer.facts and "上联" in answer.inferences[0].statement
    assert "2025-08-01T03:58:00Z" in answer.inferences[0].statement
    assert book.reject_reason(plan(selected, value="CONFIRMED"))
    assert visibility_hash(row) != visibility_hash(record(evidenceIds=["another"]))
    assert visibility_hash(row) != visibility_hash(record(priorityDeviceId="former"))


@pytest.mark.parametrize("bad", [
    dict(observedAt=None), dict(evidenceIds=[]), dict(priorityDeviceId="former"),
    dict(priorityDeviceId="other"), dict(observedAt="2200-01-01T00:00:00Z"),
])
def test_unverified_diagnosis_never_reaches_tool_projection(bad):
    assert record(**bad)["diagnosis"] is None
