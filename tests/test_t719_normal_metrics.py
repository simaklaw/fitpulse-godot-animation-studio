import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "animation-pipeline" / "tools"))
from t719_normal_metrics import angle_degrees, project, is_flagged


class WristNormalMetricsTests(unittest.TestCase):
    def test_normal_angle(self):
        self.assertAlmostEqual(angle_degrees((1, 0, 0), (0, 1, 0)), 90.0)
        self.assertAlmostEqual(angle_degrees((1, 0, 0), (1, 0, 0)), 0.0)

    def test_zero_normal_rejected(self):
        with self.assertRaises(ValueError):
            angle_degrees((0, 0, 0), (1, 0, 0))

    def test_projection(self):
        self.assertEqual(project((1, 2, 3), (0, 2)), (1.0, 3.0))
        with self.assertRaises(ValueError):
            project((1, 2, 3), (1, 1))

    def test_threshold(self):
        self.assertFalse(is_flagged(34.99))
        self.assertTrue(is_flagged(35.0))


if __name__ == "__main__":
    unittest.main()
