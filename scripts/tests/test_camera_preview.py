"""No device/network operations: validate private relay inputs and no-recording defaults."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prepare_camera_preview import configuration


class CameraPreviewTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        secret = Path(self.temp.name) / "password"
        secret.write_text("fixture:p@ss", encoding="utf-8")
        self.camera = {"deviceId": "real-1", "host": "192.168.1.64", "rtspPort": 554,
                       "rtspPath": "/Streaming/Channels/101", "username": "admin",
                       "passwordFile": str(secret)}

    def test_credentials_are_encoded_and_every_recording_route_is_disabled(self):
        config = configuration([self.camera])
        self.assertIn("fixture%3Ap%40ss", config["paths"]["real-1"]["source"])
        for key in ("api", "playback", "metrics", "pprof", "dumpPackets", "rtsp", "webrtc"):
            self.assertFalse(config[key])
        self.assertEqual(config["hlsDirectory"], "")
        self.assertFalse(config["pathDefaults"]["record"])
        self.assertFalse(config["paths"]["real-1"]["record"])
        self.assertTrue(config["paths"]["real-1"]["sourceOnDemand"])

    def test_arbitrary_hosts_paths_and_duplicate_devices_are_rejected(self):
        for change in ({"host": "8.8.8.8"}, {"host": "example.com"}, {"host": "0.0.0.0"},
                       {"deviceId": "../camera"}, {"rtspPath": "/other?secret=1"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                configuration([{**self.camera, **change}])
        with self.assertRaises(ValueError):
            configuration([self.camera, self.camera])


if __name__ == "__main__":
    unittest.main()
