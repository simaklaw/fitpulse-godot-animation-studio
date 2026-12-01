import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "animation-pipeline" / "tools"))

from meshy_rig_metrics import connected_component_membership, distance3, summarize_weighted_points


class MeshyRigMetricsTests(unittest.TestCase):
    def test_joint_distance_uses_joint_origins_not_display_bone_tail(self):
        hips = (0.0, 0.0, 0.93)
        spine = (0.0, 0.0, 1.08)
        self.assertAlmostEqual(distance3(hips, spine), 0.15, places=6)

    def test_weighted_point_summary_reports_world_bounds_and_centroid(self):
        summary = summarize_weighted_points([
            ((0.0, 0.0, 0.0), 1.0),
            ((2.0, 0.0, 0.0), 1.0),
            ((10.0, 0.0, 0.0), 0.0),
        ])
        self.assertEqual(summary["vertex_count"], 2)
        self.assertEqual(summary["bounds_min"], [0.0, 0.0, 0.0])
        self.assertEqual(summary["bounds_max"], [2.0, 0.0, 0.0])
        self.assertEqual(summary["weighted_centroid"], [1.0, 0.0, 0.0])

    def test_empty_weight_group_is_reported_without_division_error(self):
        self.assertEqual(summarize_weighted_points([])["vertex_count"], 0)

    def test_connected_components_include_isolated_vertices(self):
        components = connected_component_membership(6, [(0, 1), (1, 2), (3, 4)])
        self.assertEqual([len(component) for component in components], [3, 2, 1])
        self.assertEqual(set(components[0]), {0, 1, 2})
        self.assertEqual(set(components[1]), {3, 4})
        self.assertEqual(components[2], [5])


if __name__ == "__main__":
    unittest.main()
