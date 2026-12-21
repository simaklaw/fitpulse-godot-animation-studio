"""T7.52: FBX Euler math, all-18 report integrity, and no licensed FBX/GLB in git."""
import hashlib
import json
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from fbx_motion import euler_to_quat
from hand_graft import ROOT, SHA


class FbxAll18Tests(unittest.TestCase):
    def test_euler_zyx_unit_and_axes(self):
        q0 = euler_to_quat((0.0, 0.0, 0.0))
        self.assertAlmostEqual(q0[3], 1.0, places=9)
        qx = euler_to_quat((90.0, 0.0, 0.0))
        self.assertAlmostEqual(qx[0], math.sqrt(0.5), places=7)
        self.assertAlmostEqual(qx[3], math.sqrt(0.5), places=7)
        q = euler_to_quat((-79.2, 17.6, -76.7))
        self.assertAlmostEqual(math.hypot(*q), 1.0, places=9)

    def test_all18_report_frozen_and_complete(self):
        rep_path = ROOT / "docs/audits/T7.52/all18_report.json"
        rep = json.loads(rep_path.read_bytes())
        self.assertEqual(rep["production_glb_sha256"], SHA)
        self.assertEqual(rep["joints"], 64)
        self.assertGreaterEqual(rep["clip_count"], 18)
        self.assertEqual(len(rep["clips"]), rep["clip_count"])
        self.assertEqual(rep["cuff_inward_faces"], 0)
        ids = {c["id"] for c in rep["clips"]}
        for expected in ("001_Squats", "004_Push_ups", "044_Oblique_Twists",
                         "PullUp_004_Chin_Ups", "PullUp_016_Half_Leg_Raises", "PullUp_026_Archers",
                         "DipBars_008_L_Sit", "DipBars_011_Deep_Dips", "DipBars_070_Archer_Dip",
                         "Barbell_003_Back_Squat", "Barbell_024_RDL_Row", "Barbell_044_Bench_Press",
                         "Dumbbell_008_Neutral_Rows", "Dumbbell_041_Alt_Rows", "Dumbbell_045_Suitcase_Squats",
                         "Kettlebell_016_SL_Deadlift", "Kettlebell_023_Windmill", "Kettlebell_050_Clean_Front_Squat"):
            self.assertIn(expected, ids)
        for clip in rep["clips"]:
            self.assertEqual(clip["channels"], 65)
            self.assertLess(clip["max_fk_matrix_error"], 1e-4, clip["id"])
            self.assertGreater(clip["min_quat_dot"], 0.95, clip["id"])
            self.assertEqual(clip["loop_seam_pos_mm"], 0.0, clip["id"])
        # No licensed FBX or intermediate GLB committed under repo
        self.assertEqual(list(ROOT.rglob("*.FBX")), [])
        self.assertEqual([p for p in ROOT.rglob("*.glb") if p.name.startswith("fitpulse_meshy_hands")], [])
        squat = next(c for c in rep["clips"] if c["id"] == "001_Squats")
        self.assertEqual(squat.get("hand_pose_source"), "captured_004_open_palm_symmetric")
        cov = json.loads((ROOT / "docs/audits/T7.53/forma_motion_coverage.json").read_bytes())
        self.assertEqual(len(cov["exercises"]), 12)
        self.assertEqual(hashlib.sha256((ROOT / "characters/meshy/meshy_rigged.glb").read_bytes()).hexdigest(), SHA)


if __name__ == "__main__":
    unittest.main()
