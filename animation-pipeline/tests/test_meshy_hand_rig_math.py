#!/usr/bin/env python3
"""Unit tests for non-destructive finger-bone placement math."""
from __future__ import annotations

import math
import unittest
from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))

from meshy_hand_rig_math import build_digit_chains, derive_hand_landmarks, estimate_projected_width
from meshy_hand_geometry_math import connected_component_sizes, cross_section_run_counts


class MeshyHandRigMathTests(unittest.TestCase):
    def test_builds_five_three_segment_digits_from_bone_axis(self) -> None:
        result = build_digit_chains((1, 0, 1), (2, 0, 1), (0, 0, 1), 0.4)
        self.assertEqual(set(result["digits"]), {"Thumb", "Index", "Middle", "Ring", "Little"})
        for digit in result["digits"].values():
            self.assertEqual(len(digit["points"]), 4)
            self.assertGreater(digit["length"], 0)

    def test_basis_is_orthonormal_when_hand_axis_is_not_global_x(self) -> None:
        result = build_digit_chains((0, 0, 0), (1, 1, 0), (0, 0, 1), 0.5)
        forward, up, spread = result["forward"], result["up"], result["spread"]
        dot = lambda a, b: sum(x * y for x, y in zip(a, b))
        self.assertAlmostEqual(dot(forward, up), 0.0, places=7)
        self.assertAlmostEqual(dot(forward, spread), 0.0, places=7)
        self.assertAlmostEqual(dot(up, spread), 0.0, places=7)
        for axis in (forward, up, spread):
            self.assertAlmostEqual(math.sqrt(dot(axis, axis)), 1.0, places=7)

    def test_digit_chains_progress_outward_from_the_palm(self) -> None:
        result = build_digit_chains((0, 0, 0), (1, 0, 0), (0, 0, 1), 0.5)
        tail = result["digits"]["Middle"]["points"][-1]
        root = result["digits"]["Middle"]["points"][0]
        self.assertGreater(tail[0], root[0])

    def test_thumb_has_a_distinct_diagonal_direction(self) -> None:
        result = build_digit_chains((0, 0, 0), (1, 0, 0), (0, 0, 1), 0.5)
        finger = result["digits"]["Middle"]["points"][-1]
        thumb = result["digits"]["Thumb"]["points"][-1]
        self.assertNotAlmostEqual(thumb[1], finger[1], places=5)

    def test_rejects_zero_length_hand_bone(self) -> None:
        with self.assertRaisesRegex(ValueError, "hand bone length"):
            build_digit_chains((1, 2, 3), (1, 2, 3), (0, 0, 1), 0.4)

    def test_rejects_body_up_parallel_to_hand_axis(self) -> None:
        with self.assertRaisesRegex(ValueError, "body-up perpendicular"):
            build_digit_chains((0, 0, 0), (0, 0, 1), (0, 0, 1), 0.4)

    def test_hand_width_comes_from_weighted_vertices_when_available(self) -> None:
        points = [(0, -0.2, 0), (0, 0.2, 0), (1, -0.1, 0), (1, 0.1, 0)] * 4
        width, source = estimate_projected_width(points, (0, 1, 0), 0.3)
        self.assertAlmostEqual(width, 0.4)
        self.assertEqual(source, "hand_vertex_group_projection")

    def test_hand_width_falls_back_when_hand_group_has_too_few_vertices(self) -> None:
        width, source = estimate_projected_width([(0, 0, 0)], (0, 1, 0), 0.25)
        self.assertAlmostEqual(width, 0.25)
        self.assertEqual(source, "bone_proportion_fallback_insufficient_hand_vertices")

    def test_hand_landmarks_infer_wrist_from_proximal_edge_of_weighted_cloud(self) -> None:
        points = [(x, y, z) for x in (74.97, 80.0, 86.0, 92.77) for y in (-4.6, 10.4) for z in (134.9, 140.7)] * 2
        landmarks = derive_hand_landmarks(points, (1, -0.1, -0.06), (0, 0, 1))
        self.assertGreater(landmarks["hand_span"], 17.0)
        self.assertLess(landmarks["hand_span"], 20.0)
        self.assertLess(landmarks["wrist"][0], landmarks["centroid"][0])
        self.assertGreater(landmarks["forward"][0], 0.99)
        self.assertEqual(landmarks["wrist_source"], "proximal_extreme_of_hand_weighted_vertex_cloud")

    def test_hand_landmarks_preserve_forearm_direction_without_unrelated_bone_position(self) -> None:
        points = [(x, y, z) for x in (0.02, 0.06, 0.10) for y in (-0.02, 0.02) for z in (-0.01, 0.01)] * 2
        landmarks = derive_hand_landmarks(points, (1, 0, 0), (0, 0, 1))
        self.assertGreater(landmarks["forward"][0], 0.99)
        self.assertAlmostEqual(landmarks["wrist"][0], 0.02, places=5)

    def test_hand_landmarks_reject_cloud_without_longitudinal_span(self) -> None:
        points = [(0, y, z) for y in (-0.02, 0.02) for z in (-0.01, 0.01)] * 4
        with self.assertRaisesRegex(ValueError, "no measurable longitudinal span"):
            derive_hand_landmarks(points, (1, 0, 0), (0, 0, 1))


    def test_connected_components_ignore_vertices_outside_hand_group(self) -> None:
        edges = [(0, 1), (1, 2), (3, 4), (5, 6)]
        sizes = connected_component_sizes(vertex_count=7, edges=edges, selected_vertices={0, 1, 2, 3, 4})
        self.assertEqual(sizes, [3, 2])

    def test_cross_sections_detect_five_separated_digit_branches(self) -> None:
        points = []
        for center_y in (-0.8, -0.4, 0.0, 0.4, 0.8):
            for x in (0.65, 0.75, 0.85, 0.95):
                for offset_y in (-0.035, 0.0, 0.035):
                    points.append((x, center_y + offset_y, 0.0))
        result = cross_section_run_counts(
            points, longitudinal_axis=(1, 0, 0), lateral_axis=(0, 1, 0),
            fractions=(0.70, 0.80, 0.90), bins=100, min_occupancy=1,
        )
        self.assertEqual(result, [5, 5, 5])

    def test_cross_sections_do_not_split_one_solid_palm_into_fake_digits(self) -> None:
        points = [
            (x, y, z)
            for x in (0.0, 0.2, 0.4, 0.6)
            for y in (-0.3, -0.1, 0.1, 0.3)
            for z in (-0.1, 0.1)
        ]
        result = cross_section_run_counts(
            points, longitudinal_axis=(1, 0, 0), lateral_axis=(0, 1, 0),
            fractions=(0.70, 0.80, 0.90), bins=40, min_occupancy=1,
        )
        self.assertEqual(result, [1, 1, 1])


if __name__ == "__main__":
    unittest.main(verbosity=2)
