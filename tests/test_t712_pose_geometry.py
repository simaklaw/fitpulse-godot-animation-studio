import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "animation-pipeline" / "tools"
sys.path.insert(0, str(TOOLS))

from t712_pose_geometry import angle_degrees, distance


class PoseGeometryTests(unittest.TestCase):
    def test_right_angle(self):
        self.assertAlmostEqual(angle_degrees((1, 0, 0), (0, 1, 0)), 90.0)

    def test_parallel_and_opposite(self):
        self.assertAlmostEqual(angle_degrees((1, 0, 0), (2, 0, 0)), 0.0)
        self.assertAlmostEqual(angle_degrees((1, 0, 0), (-1, 0, 0)), 180.0)

    def test_distance(self):
        self.assertAlmostEqual(distance((0, 0, 0), (3, 4, 0)), 5.0)

    def test_zero_vector_is_safe(self):
        self.assertEqual(angle_degrees((0, 0, 0), (1, 0, 0)), 0.0)


if __name__ == "__main__":
    unittest.main()
