import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "animation-pipeline" / "tools"))
from t717_wrist_profile_metrics import percentile, profile_summary


class WristProfileTests(unittest.TestCase):
    def test_percentile_interpolates(self):
        self.assertAlmostEqual(percentile([0, 10], .25), 2.5)

    def test_empty(self):
        self.assertIsNone(percentile([], .5))
        self.assertEqual(profile_summary([])["count"], 0)

    def test_profile_summary(self):
        result = profile_summary([1, 2, 3, 4, 100])
        self.assertEqual(result["count"], 5)
        self.assertAlmostEqual(result["p50"], 3)
        self.assertAlmostEqual(result["p90"], 61.6)
        self.assertEqual(result["max"], 100)

    def test_invalid_percentile(self):
        with self.assertRaises(ValueError):
            percentile([1], 1.1)


if __name__ == "__main__":
    unittest.main()
