"""T7.54: analytic 2-bone IK solver invariants and all-26 report check (18 mocap + 8 forma IK)."""
import hashlib
import json
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from biomech_ik_exercises import (BIOMECH_EXERCISES, BiomechRig, rot_from_to,
                                  rot_to_quat, solve_two_bone_ik, vdist if False else vlen, vsub)
from hand_graft import ROOT, SHA


class BiomechIkTests(unittest.TestCase):
    def test_two_bone_ik_exact_lengths(self):
        for target in ((0.0, 0.25, 0.15), (0.1, 0.55, 0.05), (0.0, 0.72, 0.0)):
            mid, end = solve_two_bone_ik((0.0, 0.85, 0.0), target, 0.43, 0.39, (0.0, 0.5, 0.6))
            self.assertAlmostEqual(vlen(vsub(mid, (0.0, 0.85, 0.0))), 0.43, places=6)
            self.assertAlmostEqual(vlen(vsub(end, mid)), 0.39, places=6)

    def test_rot_from_to_unit_quaternion(self):
        for a, b in (((1, 0, 0), (0, 1, 0)), ((0, -1, 0), (0, 0, 1)), ((1, 0, 0), (-1, 0, 0))):
            q = rot_to_quat(rot_from_to(a, b))
            self.assertAlmostEqual(math.hypot(*q), 1.0, places=9)

    def test_all26_report_frozen_and_honestly_tagged(self):
        rep = json.loads((ROOT / "docs/audits/T7.52/all18_report.json").read_bytes())
        self.assertEqual(rep["production_glb_sha256"], SHA)
        self.assertEqual(rep["clip_count"], 26)
        self.assertEqual(len(rep["clips"]), 26)
        ik_clips = [c for c in rep["clips"] if c.get("motion_source") == "biomech_ik_t754"]
        self.assertEqual(len(ik_clips), 8)
        expected_ik = {cid for cid, _, _, _ in BIOMECH_EXERCISES}
        self.assertEqual({c["id"] for c in ik_clips}, expected_ik)
        for c in rep["clips"]:
            self.assertEqual(c["channels"], 65)
            self.assertLess(c["max_fk_matrix_error"], 1e-4, c["id"])
            self.assertGreater(c["min_quat_dot"], 0.96, c["id"])
            self.assertEqual(c["loop_seam_pos_mm"], 0.0, c["id"])
        for c in ik_clips:
            self.assertEqual(c["loop_seam_rot_deg"], 0.0, c["id"])
            self.assertEqual(c["hand_pose_source"], "straight_open_palm_rigid")
        self.assertEqual(list(ROOT.rglob("*.FBX")), [])
        self.assertEqual([p for p in ROOT.rglob("*.glb") if p.name.startswith("fitpulse_meshy_hands")], [])
        self.assertEqual(hashlib.sha256((ROOT / "characters/meshy/meshy_rigged.glb").read_bytes()).hexdigest(), SHA)


if __name__ == "__main__":
    unittest.main()
