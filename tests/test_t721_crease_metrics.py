import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "animation-pipeline" / "tools"))
from t721_crease_metrics import summarize, pearson_correlation


class CreaseMetricsTests(unittest.TestCase):
    def test_summary(self):
        self.assertEqual(summarize([0, .5, 1]), {
            "count": 3, "min": 0.0, "max": 1.0, "mean": .5, "nonzero": 2
        })
        self.assertEqual(summarize([])["count"], 0)

    def test_perfect_correlation(self):
        self.assertAlmostEqual(pearson_correlation([1, 2, 3], [2, 4, 6]), 1.0)

    def test_constant_or_short_data(self):
        self.assertIsNone(pearson_correlation([1], [2]))
        self.assertIsNone(pearson_correlation([1, 1], [2, 3]))

    def test_mismatched_data_rejected(self):
        with self.assertRaises(ValueError):
            pearson_correlation([1, 2], [1])


if __name__ == "__main__":
    unittest.main()
