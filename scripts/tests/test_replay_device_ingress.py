import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from replay_device_ingress import Publisher, frames, offset, packet


class ReplayTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.cfg = SimpleNamespace(run="test", rounds=3, interval=10, sequence_base=1000,
                                   burst=False, burst_size=1, devices=100,
                                   failure_every=10, duplicate_every=10, stale_every=10)
        self.auth = dict(deviceId="ipc-10", sessionId="boot", sessionToken="private-token")

    def test_fixed_schedule_and_bursts(self):
        self.assertAlmostEqual(9.9, offset(self.cfg, 100, 1))
        self.assertAlmostEqual(10, offset(self.cfg, 1, 2))
        self.cfg.burst_size = 10
        self.assertEqual(offset(self.cfg, 1, 1), offset(self.cfg, 10, 1))
        self.cfg.burst = True
        self.assertEqual(offset(self.cfg, 1, 2), offset(self.cfg, 100, 2))

    def test_loss_recovery_duplicate_and_late_success(self):
        first, fault, recovery = [list(frames(self.cfg, self.auth, 10, i)) for i in (1, 2, 3)]
        self.assertEqual(["PRESENT", "LOST", "PRESENT"],
                         [wave[0][2]["payload"]["value"] for wave in [first, fault, recovery]])
        self.assertEqual(["APPLIED", "DUPLICATE", "IGNORED_STALE"], [r[1] for r in recovery])
        self.assertEqual([1003, 1003, 1002], [r[2]["sequence"] for r in recovery])
        self.assertEqual(recovery[0][2], recovery[1][2])
        self.assertNotEqual(recovery[2][2]["eventId"], fault[0][2]["eventId"])
        self.assertNotIn(self.auth["sessionToken"], json.dumps(recovery))

    async def test_only_exact_qos1_puback_confirms_send(self):
        self.assertEqual(packet(0x32, bytes(128))[:3], b"\x32\x80\x01")

        class Link:
            def write(self, payload):
                self.header = payload[0]

            async def drain(self):
                pass

            async def readexactly(self, n):
                return b"\x40\x02\x00\x01"

        client = Publisher(self.auth)
        client.reader = client.writer = Link()
        frame = next(frames(self.cfg, self.auth, 1, 1))[2]
        result = {}
        await client.publish(frame, result, 1)
        self.assertEqual(client.writer.header, 0x32)
        self.assertEqual(result["status"], "ACKED")
        with self.assertRaises(ConnectionError):
            await client.publish(frame, {}, 1)
