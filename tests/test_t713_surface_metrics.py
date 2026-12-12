import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "animation-pipeline" / "tools"
sys.path.insert(0, str(TOOLS))

from t713_surface_metrics import face_belongs_to_group, distance_summary


class FingerSurfaceMetricTests(unittest.TestCase):
    def test_triangle_requires_two_meaningfully_weighted_corners(self):
        self.assertTrue(face_belongs_to_group([0.8, 0.4, 0.0], 0.1, 2))
        self.assertFalse(face_belongs_to_group([0.8, 0.05, 0.0], 0.1, 2))

    def test_triangle_rejects_non_triangle_input(self):
        with self.assertRaises(ValueError):
            face_belongs_to_group([0.2, 0.3], 0.1, 2)

    def test_distance_summary_reports_interpolated_percentiles(self):
        result = distance_summary([0.004, 0.001, 0.003, 0.002])
        self.assertEqual(result["sample_count"], 4)
        self.assertAlmostEqual(result["minimum_m"], 0.001)
        self.assertAlmostEqual(result["median_m"], 0.0025)
        self.assertAlmostEqual(result["maximum_m"], 0.004)

    def test_empty_distance_set_is_explicit(self):
        result = distance_summary([])
        self.assertEqual(result["sample_count"], 0)
        self.assertIsNone(result["minimum_m"])

    def test_aggregate_segment_weights_into_one_digit_region(self):
        from t713_surface_metrics import aggregate_segment_weights
        self.assertEqual(
            aggregate_segment_weights([[0.2, 0.0, 0.4], [0.6, 0.1, 0.0], [0.0, 0.3, 0.2]]),
            [0.6, 0.3, 0.4],
        )

    def test_aggregate_rejects_mismatched_segment_lengths(self):
        from t713_surface_metrics import aggregate_segment_weights
        with self.assertRaises(ValueError):
            aggregate_segment_weights([[0.2, 0.3], [0.1]])


if __name__ == "__main__":
    unittest.main()
