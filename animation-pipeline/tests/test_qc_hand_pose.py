import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "animation-pipeline" / "tools"))

from qc_hand_pose import evaluate, ANATOMICAL_TOL_DEG


def _sample(
    finger_src=None,
    finger_tgt=None,
    palm_src=None,
    palm_tgt=None,
    delta_src=None,
    delta_tgt=None,
):
    s = {}
    if finger_src is not None:
        s["source_finger_dir_world"] = finger_src
        s["target_finger_dir_world"] = finger_tgt
    if palm_src is not None:
        s["source_palm_normal_world"] = palm_src
        s["target_palm_normal_world"] = palm_tgt
    if delta_src is not None:
        s["source_delta_quat"] = delta_src
        s["target_delta_quat"] = delta_tgt
    return s


class HandPoseQCTests(unittest.TestCase):
    def test_anatomical_axes_within_tolerance_pass(self):
        # Identical axes → 0° error
        samples = [
            _sample(
                finger_src=[0, 1, 0],
                finger_tgt=[0, 1, 0],
                palm_src=[1, 0, 0],
                palm_tgt=[1, 0, 0],
            )
        ]
        r = evaluate({"samples": samples})
        self.assertTrue(r["pass"])
        self.assertTrue(r["anatomy_available"])

    def test_large_finger_axis_error_is_rejected(self):
        samples = [
            _sample(
                finger_src=[0, 1, 0],
                finger_tgt=[1, 0, 0],  # 90°
                palm_src=[1, 0, 0],
                palm_tgt=[1, 0, 0],
            )
        ]
        r = evaluate({"samples": samples})
        self.assertFalse(r["pass"])
        self.assertTrue(r["anatomy_available"])

    def test_motion_delta_match_alone_is_not_enough_when_palm_axes_differ(self):
        # Perfect delta but palm normals differ by 90° → must fail anatomical gate
        identity = [1, 0, 0, 0]
        samples = [
            _sample(
                finger_src=[0, 1, 0],
                finger_tgt=[0, 1, 0],
                palm_src=[1, 0, 0],
                palm_tgt=[0, 0, 1],  # 90° palm mismatch
                delta_src=identity,
                delta_tgt=identity,
            )
        ]
        r = evaluate({"samples": samples})
        self.assertFalse(r["pass"])
        self.assertTrue(r["anatomy_available"])

    def test_legacy_report_without_anatomy_keeps_motion_delta_gate(self):
        identity = [1, 0, 0, 0]
        samples = [_sample(delta_src=identity, delta_tgt=identity)]
        r = evaluate({"samples": samples})
        self.assertTrue(r["pass"])
        self.assertFalse(r["anatomy_available"])

    def test_legacy_absolute_copy_fails_without_anatomy(self):
        # No anatomy, no delta → fail
        samples = [{"frame": 0}]
        r = evaluate({"samples": samples})
        self.assertFalse(r["pass"])

    def test_invalid_quaternion_is_rejected(self):
        # Legacy path with bad length
        samples = [_sample(delta_src=[1, 0, 0], delta_tgt=[1, 0, 0, 0])]
        r = evaluate({"samples": samples})
        # missing/invalid treated as no usable delta
        self.assertFalse(r["pass"])

    def test_missing_samples_are_rejected(self):
        r = evaluate({"samples": []})
        self.assertFalse(r["pass"])
        self.assertEqual(r["reason"], "no_samples")


if __name__ == "__main__":
    unittest.main()
