import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from finger_rig_geometry import (
    finger_bone_names,
    hand_weight_for_finger,
    nearest_digit_segment,
    weight_for_group,
    point_segment_distance,
)


class FingerRigGeometryTests(unittest.TestCase):
    def test_each_hand_has_nineteen_source_compatible_finger_bones(self):
        left = finger_bone_names("l")
        right = finger_bone_names("r")
        self.assertEqual(len(left), 19)
        self.assertEqual(len(right), 19)
        self.assertIn("thumb_03_l", left)
        self.assertIn("index_metacarpal_r", right)
        self.assertEqual(len(set(left + right)), 38)

    def test_rejects_unknown_side(self):
        with self.assertRaises(ValueError):
            finger_bone_names("left")

    def test_point_segment_distance_clamps_to_segment_ends(self):
        distance, ratio = point_segment_distance((2, 1, 0), (0, 0, 0), (1, 0, 0))
        self.assertAlmostEqual(distance, 2 ** 0.5)
        self.assertAlmostEqual(ratio, 1.0)

    def test_degenerate_segment_is_measured_as_a_point(self):
        distance, ratio = point_segment_distance((1, 0, 0), (0, 0, 0), (0, 0, 0))
        self.assertAlmostEqual(distance, 1.0)
        self.assertEqual(ratio, 0.0)

    def test_nearest_segment_returns_digit_and_bone_identity(self):
        segments = [
            ("index", "index_01_l", (0, 0, 0), (1, 0, 0)),
            ("middle", "middle_01_l", (0, 1, 0), (1, 1, 0)),
        ]
        result = nearest_digit_segment((0.5, 0.9, 0), segments)
        self.assertEqual(result["digit"], "middle")
        self.assertEqual(result["bone"], "middle_01_l")
        self.assertAlmostEqual(result["ratio"], 0.5)

    def test_group_weight_lookup_returns_existing_assignment(self):
        assignments = [(2, 0.15), (5, 0.65), (7, 0.20)]
        self.assertAlmostEqual(weight_for_group(assignments, 5), 0.65)

    def test_group_weight_lookup_returns_zero_when_group_is_absent(self):
        assignments = [(2, 0.15), (5, 0.65)]
        self.assertEqual(weight_for_group(assignments, 9), 0.0)

    def test_untrusted_vertices_keep_the_original_hand_weight(self):
        self.assertAlmostEqual(hand_weight_for_finger(0.7, 0.020, 0.020), 0.7)
        self.assertEqual(hand_weight_for_finger(0.7, 0.021, 0.020), 0.0)
        self.assertEqual(hand_weight_for_finger(0.7, 0.010, 0.0), 0.0)


if __name__ == "__main__":
    unittest.main()
