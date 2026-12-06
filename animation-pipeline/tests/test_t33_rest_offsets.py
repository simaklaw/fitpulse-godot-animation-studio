#!/usr/bin/env python3
import sys
import unittest

sys.path.insert(0, "animation-pipeline/tools")
from analyze_t33_rest_offsets import analyze_mapping


def bone(name, parent, origin, basis=None, tracks=0):
    basis = basis or [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    return {"name": name, "parent": parent, "animation_tracks": tracks,
            "rest_global_transform": {
                "basis_x": [basis[0][0], basis[1][0], basis[2][0]],
                "basis_y": [basis[0][1], basis[1][1], basis[2][1]],
                "basis_z": [basis[0][2], basis[1][2], basis[2][2]],
                "origin": origin, "determinant": 1.0}}


class RestOffsetTests(unittest.TestCase):
    def report(self):
        return {
            "source_skeleton": {"bones": [
                bone("root", "", [0, 0, 0]), bone("parent", "root", [0, 1, 0]),
                bone("child", "parent", [0, 2, 0], tracks=1)]},
            "target_skeleton": {"bones": [
                bone("hips", "", [0, 0, 0]), bone("spine", "hips", [0, 100, 0]),
                bone("head", "spine", [0, 200, 0])]},
            "landmark_alignment": {"estimated_target_to_source_scale": 100.0}}

    def test_reports_local_offset_in_target_units(self):
        result = analyze_mapping(self.report(), {"parent": "spine", "child": "head"}, "fixture")
        child = result["pairs"][1]
        self.assertEqual(child["source_local_origin_cm"], [0.0, 100.0, 0.0])
        self.assertEqual(child["target_local_origin_cm"], [0, 100, 0])
        self.assertAlmostEqual(child["local_translation_delta_cm"], 0.0)
        self.assertTrue(child["parent_chain_compatible"])

    def test_reports_basis_delta_as_rest_offset_measurement(self):
        r = self.report()
        rotated = [[0, -1, 0], [1, 0, 0], [0, 0, 1]]
        r["target_skeleton"]["bones"][2] = bone("head", "spine", [0, 200, 0], basis=rotated)
        result = analyze_mapping(r, {"parent": "spine", "child": "head"}, "fixture")
        self.assertAlmostEqual(result["pairs"][1]["local_basis_delta_degrees"], 90.0)

    def test_detects_mapped_parent_mismatch(self):
        result = analyze_mapping(self.report(), {"parent": "hips", "child": "head"}, "fixture")
        self.assertFalse(result["pairs"][1]["parent_chain_compatible"])

    def test_preserves_source_track_count(self):
        result = analyze_mapping(self.report(), {"parent": "spine", "child": "head"}, "fixture")
        self.assertEqual(result["pairs"][1]["source_animation_track_count"], 1)


if __name__ == "__main__":
    unittest.main()
