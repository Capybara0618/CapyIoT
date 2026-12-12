import pytest
from test_investigation import plan, reference

from app.investigation import EvidenceBook
from app.tool_schemas import IncidentDetail
from app.tools import visibility_hash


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
