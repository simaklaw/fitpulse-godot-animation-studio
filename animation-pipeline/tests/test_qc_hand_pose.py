import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "animation-pipeline" / "tools"))

from qc_hand_pose import evaluate_report, q_multiply


def qz(degrees):
    import math
    half = math.radians(degrees) / 2.0
    return (0.0, 0.0, math.sin(half), math.cos(half))


class HandPoseQCTests(unittest.TestCase):
    def make_report(self, target_delta_degrees=0.0):
        source_rest = qz(0)
        target_rest = qz(65)
        source_delta = qz(25)
        target_delta = qz(25 + target_delta_degrees)
        source_current = q_multiply(source_delta, source_rest)
        target_current = q_multiply(target_delta, target_rest)
        return {
            "source_rest_pose": {
                "left": {"hand_rotation_skeleton_xyzw": source_rest},
                "right": {"hand_rotation_skeleton_xyzw": source_rest},
            },
            "target_rest_pose": {
                "left": {"hand_rotation_skeleton_xyzw": target_rest},
                "right": {"hand_rotation_skeleton_xyzw": target_rest},
            },
            "samples": [
                {
                    "source": {
                        "left": {"hand_rotation_skeleton_xyzw": source_current},
                        "right": {"hand_rotation_skeleton_xyzw": source_current},
                    },
                    "target": {
                        "left": {"hand_rotation_skeleton_xyzw": target_current},
                        "right": {"hand_rotation_skeleton_xyzw": target_current},
                    },
                } for _ in range(8)
            ],
        }

    def test_rest_pose_offset_is_reported_but_not_confused_with_motion_error(self):
        result = evaluate_report(self.make_report())
        self.assertEqual(result["verdict"], "PASS")
        self.assertAlmostEqual(result["rest_pose_orientation_offsets_deg"]["left"], 65.0, places=3)
        self.assertLessEqual(result["max_motion_delta_error_deg"]["left"], 0.01)

    def test_wrong_hand_motion_is_rejected(self):
        result = evaluate_report(self.make_report(target_delta_degrees=12.0))
        self.assertEqual(result["verdict"], "FAIL")
        self.assertGreater(result["max_motion_delta_error_deg"]["right"], 2.0)

    def test_missing_samples_are_rejected(self):
        report = self.make_report()
        report["samples"] = report["samples"][:2]
        self.assertEqual(evaluate_report(report)["verdict"], "FAIL")


if __name__ == "__main__":
    unittest.main()
