import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "animation-pipeline" / "tools"
sys.path.insert(0, str(TOOLS))

from t710_action_metrics import split_frame_coordinate, summarize_value_deltas


class FractionalFrameTests(unittest.TestCase):
    def test_fractional_frame_is_split_without_rounding_to_zero(self):
        self.assertEqual(split_frame_coordinate(0.15559), (0, 0.15559))

    def test_exact_integer_frame_has_zero_subframe(self):
        self.assertEqual(split_frame_coordinate(12.0), (12, 0.0))

    def test_negative_fraction_uses_floor_based_frame(self):
        self.assertEqual(split_frame_coordinate(-0.25), (-1, 0.75))


class ValueDeltaTests(unittest.TestCase):
    def test_detects_changed_channels(self):
        result = summarize_value_deltas([(0.0, 0.0), (1.0, 1.25), (-2.0, 2.0)])
        self.assertEqual(result["sample_count"], 3)
        self.assertEqual(result["changed_count"], 2)
        self.assertEqual(result["max_abs_delta"], 4.0)

    def test_unchanged_channels_remain_unchanged(self):
        result = summarize_value_deltas([(0.5, 0.5), (-1.0, -1.0)])
        self.assertEqual(result["changed_count"], 0)
        self.assertEqual(result["mean_abs_delta"], 0.0)

    def test_empty_channel_list_is_safe(self):
        result = summarize_value_deltas([])
        self.assertEqual(result["sample_count"], 0)
        self.assertEqual(result["max_abs_delta"], 0.0)


if __name__ == "__main__":
    unittest.main()
