import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from forearm_profile import expansion_factor, forearm_profile


class ForearmProfileTests(unittest.TestCase):
    def test_profile_is_zero_at_elbow_and_wrist_boundaries(self):
        self.assertAlmostEqual(forearm_profile(0.0), 0.0)
        self.assertAlmostEqual(forearm_profile(1.0), 0.0)

    def test_profile_targets_proximal_and_distal_zones(self):
        self.assertGreater(forearm_profile(0.28), 0.95)
        self.assertGreater(forearm_profile(0.86), 0.95)

    def test_middle_zone_is_preserved_relative_to_peak_zones(self):
        self.assertLess(forearm_profile(0.50), 0.30)
        self.assertLess(forearm_profile(0.50), forearm_profile(0.28))

    def test_expansion_respects_vertex_skin_weight(self):
        self.assertAlmostEqual(expansion_factor(0.28, 0.0), 1.0)
        self.assertAlmostEqual(expansion_factor(0.28, 1.0), 1.18)
        self.assertAlmostEqual(expansion_factor(0.28, 0.5), 1.09)

    def test_profile_clamps_out_of_range_t(self):
        self.assertAlmostEqual(forearm_profile(-1.0), 0.0)
        self.assertAlmostEqual(forearm_profile(2.0), 0.0)


if __name__ == "__main__":
    unittest.main()
