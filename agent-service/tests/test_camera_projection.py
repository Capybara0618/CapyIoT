from datetime import UTC, datetime, timedelta

from app.tool_schemas import DeviceDetail


def test_camera_evidence_is_scoped_and_does_not_leak_credentials():
    result = DeviceDetail.model_validate(
        {
            "deviceId": "camera-one",
            "managedSource": "HIKVISION",
            "cameraConnection": {"expectedSerial": "private-serial", "password": "never-expose"},
            "cameraObservation": {
                "deviceAccess": "AVAILABLE",
                "streamStatus": "AUTH_FAILED",
                "checkedAt": datetime.now(UTC).isoformat(),
                "monitoringStatus": "RUNNING",
                "serialNumber": "private-serial",
            },
        }
    ).model_dump_json()
    assert "AUTH_FAILED" in result
    assert "VIDEO_RTP_ONLY" in result
    assert "private-serial" not in result
    assert "never-expose" not in result


def test_old_successful_camera_observation_cannot_be_presented_as_current_evidence():
    result = DeviceDetail.model_validate(
        {
            "deviceId": "camera-one",
            "cameraObservation": {
                "deviceAccess": "AVAILABLE",
                "streamStatus": "AVAILABLE",
                "checkedAt": (datetime.now(UTC) - timedelta(seconds=61)).isoformat(),
                "monitoringStatus": "RUNNING",
            },
        }
    )
    assert result.cameraObservation.monitoringStatus == "INTERRUPTED"
    assert result.cameraObservation.deviceAccess == "UNKNOWN"
    assert result.cameraObservation.streamStatus == "UNKNOWN"
