"""Scene integrity and destructive-maintenance boundaries; no live database writes."""

import sys
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import experience_scene as scene


class ExperienceSceneTest(unittest.TestCase):
    def test_physical_records_and_sources_block_demo_reset(self):
        tables = {s + "." + t: 0 for s, names in scene.CLEAR.items() for t in set(names) | scene.KEEP[s]}
        for name in ("camera_connection", "camera_collection_state"):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    scene.reset_sql({**tables, "device_db." + name: 1})
        with patch.object(scene, "db", return_value="1"):
            with self.assertRaises(ValueError):
                scene.require_simulated_assets("fixture")
        with patch.object(scene, "db", return_value="0"):
            scene.require_simulated_assets("fixture")

    def test_uncommitted_empty_partition_is_safe_but_missing_nonempty_offset_is_not(self):
        self.assertTrue(scene.positions_drained({"topic/0": {"offset": "-", "end": "0"}}))
        self.assertFalse(scene.positions_drained({"topic/0": {"offset": "-", "end": "2"}}))
        self.assertFalse(scene.positions_drained({"topic/0": {"offset": "1", "end": "2"}}))
        self.assertFalse(scene.positions_drained({}))

    def test_requires_exact_experience_project(self):
        for name in ["capyiot", "production", "capyiot-ms-verify-scene", "capyiot-ms-experience-copy"]:
            with self.assertRaises(ValueError):
                scene.require_target(name)
        scene.require_target("capyiot-ms-experience")

    def test_cleanup_rejects_unknown_or_missing_tables(self):
        tables = {s + "." + t: 0 for s, names in scene.CLEAR.items() for t in set(names) | scene.KEEP[s]}
        sql = scene.reset_sql(tables)
        self.assertNotIn("TRUNCATE", sql)
        self.assertNotIn("DROP ", sql)
        self.assertIn("START TRANSACTION", sql)
        self.assertNotIn("DELETE FROM platform_db", sql)
        self.assertNotIn("DELETE FROM device_db.park", sql)
        self.assertNotIn("DELETE FROM device_db.campus", sql)
        for s in scene.CLEAR:
            for t in scene.KEEP[s]:
                self.assertNotIn("DELETE FROM " + s + "." + t + ";", sql)
        tables["device_db.new_module"] = 1
        with self.assertRaises(ValueError):
            scene.reset_sql(tables)
        del tables["device_db.new_module"]
        del tables["device_db.device"]
        with self.assertRaises(ValueError):
            scene.reset_sql(tables)

    def test_physical_replacement_is_excluded_from_simulator_config(self):
        devices = [
            {"deviceId": "retired-hall", "assetCode": "SCENE-OFFICE-IPC1", "managedSource": "SIMULATOR", "assetStatus": "RETIRED"},
            {"deviceId": "hall", "assetCode": "REAL-HALL", "managedSource": "HIKVISION", "assetStatus": "IN_SERVICE"},
            {"deviceId": "gate", "assetCode": "SCENE-GATE-IPC1", "managedSource": "SIMULATOR", "assetStatus": "IN_SERVICE"},
        ]
        config = [{"deviceId": "gate", "assetCode": "SCENE-GATE-IPC1"}]
        scene.validate_simulator_config(config, devices)
        for extra in (devices[0], devices[1], config[0], {"deviceId": "wrong", "assetCode": "SCENE-GATE-IPC1"}):
            with self.assertRaises(ValueError):
                scene.validate_simulator_config(config + [extra], devices)
        with self.assertRaises(ValueError):
            scene.validate_simulator_config([], devices)

    def test_fixed_scene_is_one_tree_with_unique_ports_and_channels(self):
        specs = {d[0]: d for d in scene.DEVICES}
        self.assertEqual(len(specs), 9)
        self.assertEqual(sum(d[1] == "IPC" for d in specs.values()), 5)
        self.assertEqual(sum(d[1] == "SWITCH" for d in specs.values()), 3)
        self.assertEqual(sum(d[1] == "NVR" for d in specs.values()), 1)
        self.assertEqual({d[6] for d in specs.values() if d[1] == "IPC"}, set(range(1, 6)))
        ports = set()
        for key, kind, name, area, parent, port, channel in specs.values():
            seen = set()
            current = key
            while specs[current][4]:
                self.assertNotIn(current, seen)
                seen.add(current)
                current = specs[current][4]
            self.assertEqual(current, "CORE")
            if parent:
                self.assertEqual(specs[parent][1], "SWITCH")
                self.assertNotIn((parent, port), ports)
                ports.add((parent, port))

    def test_every_area_is_used_and_has_a_valid_hierarchy(self):
        areas = {a[0]: a for a in scene.AREAS}
        visited = set()
        for d in scene.DEVICES:
            current = d[3]
            self.assertEqual(areas[current][2], "AREA")
            for expected in ["AREA", "FLOOR", "BUILDING"]:
                self.assertEqual(areas[current][2], expected)
                visited.add(current)
                current = areas[current][1]
            self.assertIsNone(current)
        self.assertEqual(visited, set(areas))


if __name__ == "__main__":
    unittest.main()
