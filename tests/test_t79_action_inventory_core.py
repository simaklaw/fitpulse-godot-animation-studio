import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "animation-pipeline" / "tools"
sys.path.insert(0, str(TOOLS))

from t79_action_inventory_core import bone_name_from_path, summarize_curves


class ActionFrameSummaryTests(unittest.TestCase):
    def test_extracts_pose_bone_name_from_blender_data_path(self):
        path = 'pose.bones["f_index.01.L"].rotation_quaternion'
        self.assertEqual(bone_name_from_path(path), "f_index.01.L")

    def test_non_pose_path_has_no_bone_name(self):
        self.assertIsNone(bone_name_from_path("location"))

    def test_single_frame_pose_is_not_time_varying(self):
        curves = [
            {"keyframes": [{"frame": 0.0}]},
            {"keyframes": [{"frame": 0.0}]},
        ]
        result = summarize_curves(curves)
        self.assertFalse(result["has_time_varying_keys"])
        self.assertEqual(result["unique_key_frames"], [0.0])
        self.assertEqual(result["keyframe_count"], 2)

    def test_multiframe_action_is_time_varying(self):
        curves = [
            {"keyframes": [{"frame": 1.0}, {"frame": 12.0}]},
            {"keyframes": [{"frame": 1.0}, {"frame": 12.0}]},
        ]
        result = summarize_curves(curves)
        self.assertTrue(result["has_time_varying_keys"])
        self.assertEqual(result["frame_range"], [1.0, 12.0])

    def test_empty_action_has_no_frame_range(self):
        result = summarize_curves([])
        self.assertFalse(result["has_time_varying_keys"])
        self.assertIsNone(result["frame_range"])
        self.assertEqual(result["keyframe_count"], 0)

    def test_duplicate_frames_across_channels_are_deduplicated(self):
        curves = [
            {"keyframes": [{"frame": 0.0}, {"frame": 10.0}]},
            {"keyframes": [{"frame": 0.0}, {"frame": 10.0}]},
            {"keyframes": [{"frame": 10.0}]},
        ]
        result = summarize_curves(curves)
        self.assertEqual(result["unique_key_frames"], [0.0, 10.0])
        self.assertEqual(result["keyframe_count"], 5)


if __name__ == "__main__":
    unittest.main()
