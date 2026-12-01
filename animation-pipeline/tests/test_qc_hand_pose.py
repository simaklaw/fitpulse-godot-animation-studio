import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "animation-pipeline" / "tools"))

from qc_hand_pose import evaluate_report, q_multiply


def qz(degrees):
    half = math.radians(degrees) / 2.0
    return (0.0, 0.0, math.sin(half), math.cos(half))


def _pose(rotation):
    return {
        "hand_rotation_forearm_xyzw": rotation,
        "hand_rotation_world_xyzw": rotation,
    }


def make_report(target_error_degrees=0.0, legacy_absolute_copy=False):
    source_rest = qz(0.0)
    target_rest = qz(68.0)
    source_delta = qz(25.0)
    source_current = q_multiply(source_delta, source_rest)
    target_delta = qz(25.0 + target_error_degrees)
    target_current = (
        source_current
        if legacy_absolute_copy
        else q_multiply(target_delta, target_rest)
    )

    return {
        "source_rest_pose": {
            side: _pose(source_rest) for side in ("left", "right")
        },
        "target_rest_pose": {
            side: _pose(target_rest) for side in ("left", "right")
        },
        "samples": [
            {
                "source": {
                    side: _pose(source_current) for side in ("left", "right")
                },
                "target": {
                    side: _pose(target_current) for side in ("left", "right")
                },
            }
            for _ in range(8)
        ],
    }


class HandPoseQCTests(unittest.TestCase):
    def test_absolute_source_local_rotation_is_rejected_when_bind_rests_differ(self):
        # Regression: old QC saw identical absolute local quaternions and returned
        # PASS, despite the target rest wrist being rotated 68 degrees from source.
        result = evaluate_report(make_report(legacy_absolute_copy=True))
        self.assertEqual(result["verdict"], "FAIL")
        self.assertAlmostEqual(
            result["max_wrist_motion_delta_error_deg"]["left"], 68.0, places=2
        )

    def test_rest_rebased_wrist_motion_passes(self):
        result = evaluate_report(make_report())
        self.assertEqual(result["verdict"], "PASS")
        self.assertAlmostEqual(
            result["bind_pose_wrist_offset_deg"]["left"], 68.0, places=3
        )
        self.assertLessEqual(
            result["max_wrist_motion_delta_error_deg"]["right"], 0.01
        )

    def test_wrong_wrist_motion_delta_is_rejected(self):
        result = evaluate_report(make_report(target_error_degrees=12.0))
        self.assertEqual(result["verdict"], "FAIL")
        self.assertGreater(
            result["max_wrist_motion_delta_error_deg"]["right"], 2.0
        )

    def test_missing_samples_are_rejected(self):
        report = make_report()
        report["samples"] = report["samples"][:2]
        self.assertEqual(evaluate_report(report)["verdict"], "FAIL")

    def test_invalid_quaternion_is_rejected(self):
        report = make_report()
        report["samples"][0]["target"]["left"][
            "hand_rotation_forearm_xyzw"
        ] = (0.0, 0.0, 0.0, 0.0)
        self.assertEqual(evaluate_report(report)["verdict"], "FAIL")


if __name__ == "__main__":
    unittest.main()
