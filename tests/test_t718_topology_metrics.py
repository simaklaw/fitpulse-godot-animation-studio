import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "animation-pipeline" / "tools"))
from t718_topology_metrics import (
    classify_polygon, classify_edge_alignment, summarize_counts, summarize_edge_classes,
)


class TopologyMetricTests(unittest.TestCase):
    def test_polygon_classes(self):
        self.assertEqual(classify_polygon(3), "triangles")
        self.assertEqual(classify_polygon(4), "quads")
        self.assertEqual(classify_polygon(5), "ngons")
        with self.assertRaises(ValueError):
            classify_polygon(2)

    def test_edge_alignment_classes(self):
        self.assertEqual(classify_edge_alignment(0.9), "longitudinal")
        self.assertEqual(classify_edge_alignment(0.1), "transverse")
        self.assertEqual(classify_edge_alignment(0.5), "oblique")
        with self.assertRaises(ValueError):
            classify_edge_alignment(1.1)

    def test_polygon_count_summary(self):
        self.assertEqual(
            summarize_counts(["quads", "quads", "triangles"]),
            {"count": 3, "triangles": 1, "quads": 2, "ngons": 0},
        )

    def test_edge_class_summary(self):
        self.assertEqual(
            summarize_edge_classes(["longitudinal", "transverse", "oblique"]),
            {"count": 3, "longitudinal": 1, "transverse": 1, "oblique": 1},
        )


if __name__ == "__main__":
    unittest.main()
