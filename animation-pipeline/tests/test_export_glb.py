"""T7.43 stage 2: exported GLB round-trip is frozen evidence."""
import hashlib
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from export_glb import build_glb
from hand_graft import ROOT, SHA
from verify_export import OUTPUT, verify


class ExportGlbTests(unittest.TestCase):
    def test_report_matches(self):
        report = verify("Female")
        saved = json.loads(OUTPUT.read_bytes())
        for key, value in report.items():
            if isinstance(value, float):
                self.assertAlmostEqual(saved[key], value, places=7, msg=key)
            else:
                self.assertEqual(saved[key], value, key)
        self.assertEqual(report["joints"], 64)
        self.assertTrue(report["faces_equal"])

    def test_glb_is_deterministic_and_outside_git(self):
        first, stats = build_glb("Female")
        second, _ = build_glb("Female")
        self.assertEqual(first, second)
        self.assertEqual(hashlib.sha256(first).hexdigest(), stats["sha256"])
        tracked = [p for p in ROOT.rglob("*.glb") if p.name.startswith("fitpulse_meshy_hands")]
        self.assertEqual(tracked, [], "intermediate GLB must never enter the repository")
        production = ROOT / "characters/meshy/meshy_rigged.glb"
        self.assertEqual(hashlib.sha256(production.read_bytes()).hexdigest(), SHA)


if __name__ == "__main__":
    unittest.main()
