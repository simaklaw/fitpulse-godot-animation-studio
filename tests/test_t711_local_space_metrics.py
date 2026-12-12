import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "animation-pipeline" / "tools"
sys.path.insert(0, str(TOOLS))

from t711_local_space_metrics import weighted_displacement_metrics


class HandLocalDisplacementTests(unittest.TestCase):
    def test_weighted_mean_and_max_displacement(self):
        result = weighted_displacement_metrics(
            [(0, 0, 0), (1, 0, 0)],
            [(0, 0, 0), (1, 1, 0)],
            [1, 3],
        )
        self.assertEqual(result["sample_count"], 2)
        self.assertAlmostEqual(result["mean_weighted_m"], 0.75)
        self.assertAlmostEqual(result["max_m"], 1.0)

    def test_identical_hand_local_points_have_no_shape_change(self):
        points = [(0.1, 0.2, 0.3), (-0.4, 0.0, 0.7)]
        result = weighted_displacement_metrics(points, points, [2, 5])
        self.assertEqual(result["mean_weighted_m"], 0.0)
        self.assertEqual(result["max_m"], 0.0)

    def test_empty_group_is_safe(self):
        result = weighted_displacement_metrics([], [], [])
        self.assertEqual(result["sample_count"], 0)
        self.assertEqual(result["mean_weighted_m"], 0.0)

    def test_mismatched_arrays_are_rejected(self):
        with self.assertRaises(ValueError):
            weighted_displacement_metrics([(0, 0, 0)], [], [1])


if __name__ == "__main__":
    unittest.main()
