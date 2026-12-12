import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "animation-pipeline" / "tools"))
from t716_wrist_metrics import distance, summarize, classify_weights


class WristMetricsTests(unittest.TestCase):
    def test_distance(self):
        self.assertAlmostEqual(distance((0, 0, 0), (3, 4, 0)), 5)

    def test_summary_empty_and_values(self):
        self.assertIsNone(summarize([])["mean"])
        self.assertEqual(summarize([1, 2, 3])["count"], 3)
        self.assertAlmostEqual(summarize([1, 2, 3])["mean"], 2)

    def test_weight_classification(self):
        self.assertTrue(classify_weights(.7, .2, .1)["forearm_dominant"])
        self.assertTrue(classify_weights(.5, .5, 0)["mixed_forearm_hand"])


if __name__ == "__main__":
    unittest.main()
