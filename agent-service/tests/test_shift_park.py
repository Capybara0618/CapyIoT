"""Fast contract checks; never contact a provider or inspect a live environment."""

import pytest
from shift_eval import HANDOVERS, contains
from shift_park import EARLY, LATE, Park
from shift_questions import DIALOGUES

from app.errors import ServiceError


def test_filters_and_pagination_work_independently_of_wording():
    site = Park()
    page = site.query("query_devices", filters={"keyword": "东门", "page": 2, "size": 1})
    assert page["total"] == 2
    assert page["items"][0]["deviceId"] == "P3"
    window = site.query("get_device_status_history", "K7", {"from": EARLY, "to": LATE})
    assert window["total"] == 1
    assert window["items"][0]["newValue"] == "OFFLINE"
    assert site.query("query_work_orders", filters={"incidentId": "F81"})["total"] == 1
    assert site.query("get_maintenance_history", "K7")["items"][0]["status"] == "VERIFYING"
    with pytest.raises(ServiceError) as e:
        site.query("get_incident_detail", "F52")
    assert e.value.status == 403


def test_historical_edges_and_time_scoring():
    site = Park()

    def upstream(at):
        data = site.query(
            "get_topology_context", filters={"deviceId": "P3", "asOf": at, "depth": 1}
        )
        return [r["sourceDeviceId"] for r in data["relations"]]

    assert upstream(EARLY) == ["SW7"]
    assert upstream(LATE) == ["SW3"]
    data = [dict(kind="COMMON_UPSTREAM", subjectId="SW7", value="K7,P3", at=EARLY)]
    assert contains(data, "NETWORK P3 SW7 07:12")
    assert not contains(data, "NETWORK P3 SW7 07:31")
    assert not contains(data, "NETWORK P SW7 07:12")
    assert not contains([], "NETWORK P3 SW7")
    assert len(DIALOGUES) % 2 == 0
    assert len(HANDOVERS) % 2 == 0


def test_intended_transition_time_cannot_be_replaced_by_start_of_filter():
    wrong_window = [
        dict(kind="COMMON_UPSTREAM", subjectId="SW7", value="D6,K7,P3", at="2026-12-08T00:00:00Z")
    ]
    assert not contains(wrong_window, "NETWORK K7 SW7 07:12")
    assert not contains(
        [dict(kind="CONNECTIVITY_CHANGE", subjectId="K7", value="OFFLINE>ONLINE", at=LATE)],
        "ANOMALY issue-K7 RECOVERED 07:31",
    )
