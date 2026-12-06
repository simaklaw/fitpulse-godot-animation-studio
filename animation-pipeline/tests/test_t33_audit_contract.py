#!/usr/bin/env python3
"""Contract tests for the T3.3 read-only compatibility report."""
import unittest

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
    return "POTENTIALLY_COMPATIBLE"

class AuditContractTests(unittest.TestCase):
    def make_report(self, missing_source=None, read_only=True):
        return {"read_only":read_only,"source_skeleton":{"bone_count":161},
                "target_skeleton":{"bone_count":24},"animation":{"track_count":80},
                "bone_mapping":{"mapped_pairs":22,"missing_source_bones":missing_source or [],
                                "missing_target_bones":[],"parent_chain_compatible_count":18,"parent_chain_gaps":[]},
                "rest_segment_metrics":{"segment_count":17,"median_target_to_source_scale_ratio":100.0},
                "landmark_alignment":{"available":True,"candidate_spine_mapping":[["spine_01","Spine02"],["spine_04","Spine01"],["spine_05","Spine"]]}}
    def test_complete_map_is_only_potentially_compatible(self):
        self.assertEqual(assess(self.make_report()),"POTENTIALLY_COMPATIBLE")
    def test_missing_source_bone_blocks_rebind(self):
        self.assertEqual(assess(self.make_report(["hand_l"])),"BLOCKED_MISSING_BONES")
    def test_audit_must_be_read_only(self):
        with self.assertRaises(AssertionError):
            assess(self.make_report(read_only=False))

if __name__ == "__main__":
    unittest.main()
