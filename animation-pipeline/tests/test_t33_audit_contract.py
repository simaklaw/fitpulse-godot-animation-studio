#!/usr/bin/env python3
"""Contract tests for the T3.3 read-only compatibility report."""
import unittest


def skin_rebind_status(mapping):
    if not mapping.get("available"):
        return "BLOCKED_SKIN_DATA_UNAVAILABLE"
    if mapping.get("unresolved_target_bind_count", 0) > 0:
        return "BLOCKED_UNRESOLVED_SKIN_BIND"
    if mapping.get("unmapped_weighted_bind_count", 0) > 0:
        return "BLOCKED_UNMAPPED_WEIGHTED_BIND"
    return "WEIGHTED_BINDS_MAPPED_REQUIRES_REST_BIND_VALIDATION"


def assert_landmark_track_counts(report):
    """Ensure every reported mapped-track count matches the source inventory."""
    alignment = report["landmark_alignment"]
    if not alignment.get("available"):
        return
    inventory = {
        bone["name"]: bone["animation_tracks"]
        for bone in report["source_skeleton"]["bones"]
    }
    fields = (
        "current_mapping_pairs",
        "current_spine_residuals",
        "candidate_spine_residuals",
        "candidate_mapping_residuals",
        "best_position_fit_spine_residuals",
    )
    for field in fields:
        for pair in alignment.get(field, []):
            name = pair["animstack_bone"]
            assert name in inventory, f"{field}: unknown source bone {name}"
            assert pair["source_track_count"] == inventory[name], (
                f"{field}: incorrect track count for {name}"
            )


def assess(report):
    assert report.get("read_only") is True
    assert report["source_skeleton"]["bone_count"] > 0
    assert report["target_skeleton"]["bone_count"] > 0
    assert report["animation"]["track_count"] > 0
    mapping = report["bone_mapping"]
    assert mapping["mapped_pairs"] > 0
    if mapping["missing_source_bones"] or mapping["missing_target_bones"]:
        return "BLOCKED_MISSING_BONES"
    assert "parent_chain_compatible_count" in mapping
    assert "parent_chain_gaps" in mapping
    assert "rest_segment_metrics" in report
    assert "landmark_alignment" in report
    assert "rest_global_transform" in report.get("target_skeleton", {}).get("bones", [{}])[0]
    assert "bind_pose_transform" in report.get("mesh_inventory", {}).get("meshy", [{}])[0].get("skin_weight_inventory", {}).get("skin_bindings", [{}])[0]
    assert "target_animation" in report
    assert "headfront_collapse_assessment" in report
    collapse = report["headfront_collapse_assessment"]
    if collapse.get("status") == "CANDIDATE_SAFE_TO_COLLAPSE_TO_HEAD":
        assert collapse["parent_is_head"] is True
        assert collapse["headfront_has_no_independent_animation"] is True
        assert collapse["bind_rest_composition_match"] is True
        assert collapse["head_skin_bind_available"] is True
        assert collapse["headfront_skin_bind_available"] is True
    assert "skin_rebind_mapping" in report
    assert report["assessment"]["skin_rebind_compatibility"] == report["skin_rebind_mapping"]["status"]
    assert report["skin_rebind_mapping"]["status"] == skin_rebind_status(report["skin_rebind_mapping"])
    assert "skin_weight_inventory" in report.get("mesh_inventory", {}).get("meshy", [{}])[0]
    skin = report["mesh_inventory"]["meshy"][0]["skin_weight_inventory"]
    if skin.get("available"):
        assert skin["skin_bind_count"] == len(skin["skin_bindings"])
        assert skin["used_skin_bind_count"] + len(skin["unused_skin_bind_indices"]) == skin["skin_bind_count"]
        assert skin["invalid_bone_index_count"] >= 0
        assert skin["surface_array_length_mismatch_count"] >= 0
    assert_landmark_track_counts(report)
    return "POTENTIALLY_COMPATIBLE"


class AuditContractTests(unittest.TestCase):
    def make_report(self, missing_source=None, read_only=True):
        bones = [
            {"name": "pelvis", "animation_tracks": 2},
            {"name": "spine_01", "animation_tracks": 1},
            {"name": "spine_02", "animation_tracks": 0},
            {"name": "spine_03", "animation_tracks": 0},
            {"name": "spine_04", "animation_tracks": 1},
            {"name": "spine_05", "animation_tracks": 0},
        ]
        candidate_rows = [
            {"animstack_bone": "spine_01", "meshy_bone": "Spine02", "source_track_count": 1, "residual_distance": 12.0},
            {"animstack_bone": "spine_04", "meshy_bone": "Spine01", "source_track_count": 1, "residual_distance": 6.0},
            {"animstack_bone": "spine_05", "meshy_bone": "Spine", "source_track_count": 0, "residual_distance": 4.0},
        ]
        return {
            "read_only": read_only,
            "assessment": {"skin_rebind_compatibility": "WEIGHTED_BINDS_MAPPED_REQUIRES_REST_BIND_VALIDATION"},
            "source_skeleton": {"bone_count": 161, "bones": bones},
            "target_skeleton": {"bone_count": 24, "bones": [{"name": "Head", "rest_global_transform": {"basis_x": [1, 0, 0], "basis_y": [0, 1, 0], "basis_z": [0, 0, 1], "origin": [0, 1, 0], "determinant": 1.0}}]},
            "target_animation": {"animation_player_found": False, "animation_count": 0, "headfront_track_count": 0},
            "headfront_collapse_assessment": {"status": "BLOCKED_REQUIRED_BONE_MISSING"},
            "animation": {"track_count": 228},
            "bone_mapping": {
                "mapped_pairs": 22,
                "missing_source_bones": missing_source or [],
                "missing_target_bones": [],
                "parent_chain_compatible_count": 22,
                "parent_chain_gaps": [],
            },
            "rest_segment_metrics": {"segment_count": 17, "median_target_to_source_scale_ratio": 100.0},
            "mesh_inventory": {"animstack": [], "meshy": [{"has_skin_resource": True, "surface_count": 1, "skin_weight_inventory": {"available": True, "skin_bind_count": 2, "skin_bindings": [{"resolved_skeleton_bone_name": "Head", "bind_pose_transform": {"basis_x": [1, 0, 0], "basis_y": [0, 1, 0], "basis_z": [0, 0, 1], "origin": [0, 1, 0], "determinant": 1.0}}, {"resolved_skeleton_bone_name": "Spine", "bind_pose_transform": {"basis_x": [1, 0, 0], "basis_y": [0, 1, 0], "basis_z": [0, 0, 1], "origin": [0, 0.5, 0], "determinant": 1.0}}], "used_skin_bind_count": 2, "unused_skin_bind_indices": [], "invalid_bone_index_count": 0, "surface_array_length_mismatch_count": 0}}]},
            "skin_rebind_mapping": {"available": True, "status": "WEIGHTED_BINDS_MAPPED_REQUIRES_REST_BIND_VALIDATION", "target_weighted_bind_count": 1, "mapped_weighted_bind_count": 1, "unmapped_weighted_bind_count": 0, "unresolved_target_bind_count": 0, "unmapped_weighted_binds": []},
            "landmark_alignment": {
                "available": True,
                "current_mapping_pairs": candidate_rows,
                "current_spine_residuals": candidate_rows[:1],
                "candidate_spine_mapping": candidate_rows,
                "candidate_spine_residuals": candidate_rows,
                "candidate_mapping_residuals": candidate_rows,
                "best_position_fit_spine_mapping": candidate_rows,
                "best_position_fit_spine_residuals": candidate_rows,
                "candidate_selection_method": "maximize mapped source spine animation-track count; tie-break by lowest positional RMS residual",
                "candidate_track_coverage": {
                    "animated_bone_count": 2,
                    "source_track_count": 2,
                    "preserves_all_available_tracks": True,
                },
                "spine_mapping_candidates": [{"mapping": candidate_rows, "rms_residual": 8.0}],
            },
        }

    def test_complete_map_is_only_potentially_compatible(self):
        self.assertEqual(assess(self.make_report()), "POTENTIALLY_COMPATIBLE")

    def test_missing_source_bone_blocks_rebind(self):
        self.assertEqual(assess(self.make_report(["hand_l"])), "BLOCKED_MISSING_BONES")

    def test_audit_must_be_read_only(self):
        with self.assertRaises(AssertionError):
            assess(self.make_report(read_only=False))

    def test_landmark_track_counts_match_source_inventory(self):
        report = self.make_report()
        self.assertEqual(assess(report), "POTENTIALLY_COMPATIBLE")
        report["landmark_alignment"]["candidate_spine_residuals"][0]["source_track_count"] = 0
        with self.assertRaises(AssertionError):
            assess(report)

    def test_weighted_unmapped_helper_blocks_skin_rebind(self):
        report = self.make_report()
        report["skin_rebind_mapping"].update({
            "status": "BLOCKED_UNMAPPED_WEIGHTED_BIND",
            "target_weighted_bind_count": 2,
            "mapped_weighted_bind_count": 1,
            "unmapped_weighted_bind_count": 1,
            "unmapped_weighted_binds": [{
                "target_bone": "headfront",
                "weighted_vertex_count": 2699,
                "total_weight": 77.12,
            }],
        })
        report["assessment"]["skin_rebind_compatibility"] = "BLOCKED_UNMAPPED_WEIGHTED_BIND"
        self.assertEqual(
            report["assessment"]["skin_rebind_compatibility"],
            report["skin_rebind_mapping"]["status"],
        )
        self.assertEqual(
            skin_rebind_status(report["skin_rebind_mapping"]),
            "BLOCKED_UNMAPPED_WEIGHTED_BIND",
        )
        self.assertEqual(
            report["skin_rebind_mapping"]["unmapped_weighted_binds"][0]["target_bone"],
            "headfront",
        )

    def test_spine_candidate_search_is_reported(self):
        alignment = self.make_report()["landmark_alignment"]
        self.assertIn("spine_mapping_candidates", alignment)
        self.assertIn("candidate_selection_method", alignment)
        self.assertIn("best_position_fit_spine_mapping", alignment)
        self.assertIn("candidate_track_coverage", alignment)


if __name__ == "__main__":
    unittest.main()
