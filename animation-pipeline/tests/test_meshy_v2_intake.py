from __future__ import annotations

import hashlib
import json
import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = json.loads((ROOT / "animation-pipeline/catalog/assets_manifest.json").read_text(encoding="utf-8"))
ASSETS = {item["id"]: item for item in MANIFEST["assets"]}


def read_glb(path: Path) -> dict:
    data = path.read_bytes()
    if data[:4] != b"glTF":
        raise AssertionError(f"Not a GLB file: {path}")
    version, declared_length = struct.unpack_from("<II", data, 4)
    chunk_length, chunk_type = struct.unpack_from("<II", data, 12)
    if version != 2 or declared_length != len(data) or chunk_type != 0x4E4F534A:
        raise AssertionError(f"Invalid GLB header: {path}")
    return json.loads(data[20 : 20 + chunk_length].decode("utf-8").rstrip("\0 "))


class MeshyV2IntakeTests(unittest.TestCase):
    def asset(self, asset_id: str) -> tuple[Path, dict]:
        item = ASSETS[asset_id]
        path = ROOT / item["path"]
        data = path.read_bytes()
        self.assertEqual(len(data), item["bytes"], f"byte count mismatch: {asset_id}")
        self.assertEqual(hashlib.sha256(data).hexdigest(), item["sha256"], f"SHA-256 mismatch: {asset_id}")
        return path, read_glb(path)

    def test_static_full_body_is_unrigged_intake_asset(self):
        _, glb = self.asset("meshy_v2_static_candidate")
        self.assertEqual(len(glb.get("meshes", [])), 1)
        self.assertEqual(len(glb.get("skins", [])), 0)
        self.assertEqual(len(glb.get("animations", [])), 0)

    def test_rigged_candidate_is_not_mistaken_for_production_motion(self):
        _, glb = self.asset("meshy_v2_rigged_candidate_with_running")
        self.assertEqual(len(glb.get("skins", [])), 1)
        joints = glb["skins"][0]["joints"]
        names = [glb["nodes"][index].get("name", "") for index in joints]
        self.assertEqual(len(names), 24)
        self.assertFalse(any("finger" in name.lower() or "thumb" in name.lower() for name in names))
        self.assertEqual([a.get("name") for a in glb.get("animations", [])], ["Armature|running|baselayer"])
        entry = ASSETS["meshy_v2_rigged_candidate_with_running"]
        self.assertIsNone(entry["maps_to_exercise"])
        self.assertIn("excluded from production motion", entry["notes_ru"])

    def test_detached_hand_is_not_a_body_or_production_asset(self):
        _, glb = self.asset("owner_hand_v2")
        self.assertEqual(len(glb.get("skins", [])), 0)
        self.assertEqual(len(glb.get("animations", [])), 0)
        self.assertEqual(ASSETS["owner_hand_v2"]["kind"], "other")
        self.assertIsNone(ASSETS["owner_hand_v2"]["maps_to_exercise"])


if __name__ == "__main__":
    unittest.main()
