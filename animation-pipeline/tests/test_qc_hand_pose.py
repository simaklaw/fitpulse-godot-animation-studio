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
    def make_report(self, target_error_degrees=0.0):
        source_rest = qz(0)
        target_rest = qz(68)
        source_current = qz(25)
        target_current = qz(25 + target_error_degrees)
        source_world_rest = qz(10)
        target_world_rest = qz(80)
        source_world_current = q_multiply(qz(12), source_world_rest)
        target_world_current = q_multiply(qz(12), target_world_rest)
        return {
            "source_rest_pose": {
                side: {
                    "hand_rotation_forearm_xyzw": source_rest,
                    "hand_rotation_world_xyzw": source_world_rest,
                } for side in ("left", "right")
            },
            "target_rest_pose": {
                side: {
                    "hand_rotation_forearm_xyzw": target_rest,
                    "hand_rotation_world_xyzw": target_world_rest,
                } for side in ("left", "right")
            },
            "samples": [
                {
                    "source": {
                        side: {
                            "hand_rotation_forearm_xyzw": source_current,
                            "hand_rotation_world_xyzw": source_world_current,
                        } for side in ("left", "right")
                    },
                    "target": {
                        side: {
                            "hand_rotation_forearm_xyzw": target_current,
                            "hand_rotation_world_xyzw": target_world_current,
                        } for side in ("left", "right")
                    },
                } for _ in range(8)
            ],
        }

    def test_corrected_local_hand_pose_passes_even_when_bind_rest_offset_exists(self):
        result = evaluate_report(self.make_report())
        self.assertEqual(result["verdict"], "PASS")
        self.assertAlmostEqual(result["rest_pose_hand_to_forearm_offset_deg"]["left"], 68.0, places=3)
        self.assertLessEqual(result["max_hand_to_forearm_error_deg"]["left"], 0.01)

    def test_wrong_palm_orientation_is_rejected(self):
        result = evaluate_report(self.make_report(target_error_degrees=12.0))
        self.assertEqual(result["verdict"], "FAIL")
        self.assertGreater(result["max_hand_to_forearm_error_deg"]["right"], 2.0)

    def test_missing_samples_are_rejected(self):
        report = self.make_report()
        report["samples"] = report["samples"][:2]
        self.assertEqual(evaluate_report(report)["verdict"], "FAIL")


if __name__ == "__main__":
    unittest.main()
