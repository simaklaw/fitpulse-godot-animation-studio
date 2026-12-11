from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "scripts" / "human_asset_audit.py"
SPEC = importlib.util.spec_from_file_location("human_asset_audit", MODULE)
audit = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(audit)


class HumanAssetAuditTests(unittest.TestCase):
    def test_detects_git_lfs_pointer_without_reading_binary_as_asset(self):
        pointer = b"version https://git-lfs.github.com/spec/v1\noid sha256:" + b"a" * 64 + b"\nsize 1234\n"
        self.assertTrue(audit.is_lfs_pointer_bytes(pointer))
        self.assertFalse(audit.is_lfs_pointer_bytes(b"\x7fELF\x00binary"))
        self.assertFalse(audit.is_lfs_pointer_bytes(b""))

    def test_classifies_only_requested_human_model_formats(self):
        self.assertEqual(audit.classify_asset(Path("HUMAN_M.fbx")), "fbx")
        self.assertEqual(audit.classify_asset(Path("HUMAN_F.OBJ")), "obj")
        self.assertEqual(audit.classify_asset(Path("Adjustable Mannequin v1.2.blend")), "blend")
        self.assertEqual(audit.classify_asset(Path("characters/meshy/meshy_rigged.glb")), "glb")
        self.assertIsNone(audit.classify_asset(Path("frames-90/shots/A-day-game-idle-1280.png")))
        self.assertIsNone(audit.classify_asset(Path("Male 02/Textures/JPG/Body_Colour.jpg")))

    def test_manifest_records_hash_and_size_for_real_asset(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sample.fbx"
            path.write_bytes(b"sample-model-data")
            row = audit.file_manifest(path, Path(temp))
            self.assertEqual(row["size_bytes"], len(b"sample-model-data"))
            self.assertEqual(len(row["sha256"]), 64)
            self.assertFalse(row["git_lfs_pointer"])

    def test_lfs_pointer_is_reported_as_unavailable_not_hashed_as_model(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sample.fbx"
            path.write_text("version https://git-lfs.github.com/spec/v1\noid sha256:" + "b" * 64 + "\nsize 99\n")
            row = audit.file_manifest(path, Path(temp))
            self.assertTrue(row["git_lfs_pointer"])
            self.assertEqual(row["asset_status"], "LFS_POINTER_NOT_MATERIALIZED")


if __name__ == "__main__":
    unittest.main()
