import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rehearse_fault import Scene, verify_assets


def unit(name, kind):
    return Mock(
        id=name,
        device={
            "deviceId": name,
            "assetCode": name,
            "deviceType": kind,
            "upstreamDeviceId": "s",
        },
        paused=False,
    )


class RehearsalTest(unittest.TestCase):
    def setUp(self):
        self.switch = unit("s", "SWITCH")
        self.a = unit("a", "IPC")
        self.b = unit("b", "IPC")
        self.recorder = unit("n", "NVR")
        self.units = [self.switch, self.a, self.b, self.recorder]

    def test_hold_and_restore_one_fault(self):
        scene = Scene(self.units)
        scene.trigger()
        scene.trigger()
        self.switch.fault.assert_called_once_with("SWITCH_DEVICE_ERROR")
        self.assertEqual([u.paused for u in self.units], [False, True, True, False])
        scene.recover()
        scene.recover()
        self.assertEqual(self.switch.fault.call_count, 2)
        self.switch.fault.assert_called_with(
            "SWITCH_DEVICE_ERROR", self.switch.fault.return_value
        )
        self.assertFalse(any(u.paused for u in self.units))

    def test_no_unrelated_cameras(self):
        self.a.device["upstreamDeviceId"] = "different"
        with self.assertRaises(ValueError):
            Scene(self.units)

    def test_no_physical_or_unknown_assets(self):
        api = Mock()
        for source in ("HIKVISION", None):
            api.call.return_value = {
                **self.a.device,
                "assetStatus": "IN_SERVICE",
                "managedSource": source,
            }
            with self.assertRaises(ValueError):
                verify_assets([self.a.device], api)
