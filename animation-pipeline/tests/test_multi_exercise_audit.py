"""T7.46: frozen multi-exercise hand/kinematics audit across all 4 clips + forma contract."""
import hashlib
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from hand_graft import ROOT, SHA
from multi_exercise_audit import OUT, evaluate


class MultiExerciseAuditTests(unittest.TestCase):
    def test_multi_exercise_audit_frozen_and_honest(self):
        report = evaluate()
        saved = json.loads(OUT.read_bytes())
        self.assertEqual(saved, report)
        self.assertEqual(report["production_glb_sha256"], SHA)
        self.assertEqual(
            hashlib.sha256((ROOT / "characters/meshy/meshy_rigged.glb").read_bytes()).hexdigest(),
            SHA,
        )

        # Female: open-palm exercises clean; curled-grip defects frozen, never hidden.
        fem = report["donors"]["Female"]
        self.assertTrue(fem["004_Push_ups"]["hand_surface_clean"])
        self.assertTrue(fem["044_Standing_Oblique_Twists"]["hand_surface_clean"])
        self.assertEqual(fem["001_Squats"]["intersections"], {"Right:middle-ring": 3, "Right:ring-pinky": 40})
        self.assertEqual(
            fem["016_Half_Leg_Raises"]["intersections"],
            {"Left:middle-ring": 5, "Left:ring-pinky": 40, "Right:middle-ring": 5, "Right:ring-pinky": 40},
        )

        # Male: frozen known intersections across all 4 clips.
        male = report["donors"]["Male"]
        for cid in ("001_Squats", "004_Push_ups", "044_Standing_Oblique_Twists", "016_Half_Leg_Raises"):
            self.assertFalse(male[cid]["hand_surface_clean"])

        # Fixed-length FK invariant and loop stability across all clips & donors.
        for donor_clips in report["donors"].values():
            for cid, data in donor_clips.items():
                self.assertEqual(data["kinematics"]["max_bone_length_error_m"], 0.0, cid)
                self.assertLess(data["kinematics"]["max_joint_loop_gap_mm"], 2.0, cid)

        # Forma contract integrity.
        contract = report["forma_contract"]["clip_eligibility"]
        self.assertEqual(contract["004_Push_ups"]["forma_media_key"], "pushup")
        self.assertEqual(contract["004_Push_ups"]["canonical_exercise_ids"], [10, 59])
        self.assertEqual(contract["001_Squats"]["forma_media_key"], "squat")
        self.assertIsNone(contract["016_Half_Leg_Raises"]["forma_media_key"])
        self.assertIsNone(contract["044_Standing_Oblique_Twists"]["forma_media_key"])


if __name__ == "__main__":
    unittest.main()
