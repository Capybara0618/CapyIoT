from test_dialogue import turn
from test_inquiry import finding
from test_investigation import reference

from app.dialogue import turn_hint
from app.inquiry import Inquiry
from app.investigation import EvidenceBook, Investigation
from app.tools import visibility_hash


def test_cited_order_yields_only_its_route_not_a_previous_result():
    previous = turn("32")
    ref = previous["evidenceReferences"][0]
    ref["toolName"] = "get_maintenance_history"
    ref["observations"] = [
        dict(kind="ACCEPTANCE", value="RETURN", subjectId="32"),
        dict(kind="ORDER_INCIDENT", value="repair-site", subjectId="32"),
        dict(kind="ORDER_INCIDENT", value="other", subjectId="34"),
    ]
    previous["selection"][0]["kind"] = "ACCEPTANCE"
    hint = turn_hint(previous)
    assert hint["queries"][0]["routesToRecheck"] == [
        {"workOrderId": "32", "incidentId": "repair-site"}
    ]
    assert "RETURN" not in str(hint) and "other" not in str(hint)
    previous["selection"][0]["position"] = 2
    assert "routesToRecheck" not in turn_hint(previous)["queries"][0]
    previous["contentStatus"] = "RECHECK_UNAVAILABLE"
    assert turn_hint(previous) is None


def test_order_progress_distinguishes_creation_window_from_acceptance():
    inquiry = Inquiry()
    ref = reference()
    args = {"from": "2025-01-01T00:00:00Z", "to": "2025-01-02T00:00:00Z"}
    data = {"items": [dict(workOrderId="55", status="RETURNED", sourceType="INCIDENT",
                           incidentId="fault", version=5)], "total": 1}
    tool = "get_maintenance_history"
    ref.observations = EvidenceBook().register(tool, args, data, ref)
    inquiry.observe("k", tool, args, data, ref)
    progress = inquiry.progress()
    assert progress["windows"] == [{"tool": tool, "filterBy": "createdAt", **args}]
    assert progress["targets"][0]["links"] == {"incidentId": "fault"}
    data["items"][0]["sourceType"] = "MANUAL"
    assert not any(
        item.kind == "ORDER_INCIDENT"
        for item in EvidenceBook().register(tool, args, data, ref)
    )


def test_unlinked_membership_breaks_recheck_despite_unchanged_device_id():
    link = dict(deviceId="switch", anomalyId="a")
    changed = dict(link, unlinkedAt="2024-01-01T00:00:00Z")
    assert visibility_hash(dict(anomalyLinks=[link])) != visibility_hash(dict(anomalyLinks=[changed]))


def test_missing_evidence_only_authorizes_relevant_advice():
    plan = Investigation(
        findings=[finding("STREAM", "AVAILABLE")], gaps=["RECORDING"],
        actions=["VERIFY_ACCESS", "CHECK_PLAYER", "CHECK_RECORDING", "REVIEW_TOPOLOGY"],
    )
    assert Inquiry().finish(plan).actions == ["CHECK_RECORDING"]
    assert Inquiry().finish(Investigation(
        findings=[finding("DIAGNOSIS", "UPSTREAM")], gaps=[],
        actions=["CHECK_RECORDING", "REVIEW_TOPOLOGY"],
    )).actions == ["REVIEW_TOPOLOGY"]
