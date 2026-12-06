#!/usr/bin/env python3
import sys
import unittest
sys.path.insert(0,"animation-pipeline/tools")
from analyze_t33_rest_offsets import analyze_mapping, analyze

def bone(name,parent,origin,basis=None,tracks=0):
    basis=basis or [[1,0,0],[0,1,0],[0,0,1]]
    return {"name":name,"parent":parent,"animation_tracks":tracks,"rest_global_transform":{
      "basis_x":[basis[0][0],basis[1][0],basis[2][0]],
      "basis_y":[basis[0][1],basis[1][1],basis[2][1]],
      "basis_z":[basis[0][2],basis[1][2],basis[2][2]],"origin":origin,"determinant":1.0}}

class RestOffsetTests(unittest.TestCase):
    def report(self):
        return {"source_skeleton":{"bones":[bone("root","",[0,0,0]),bone("parent","root",[0,1,0]),bone("child","parent",[0,2,0],tracks=1)]},
          "target_skeleton":{"bones":[bone("hips","",[0,0,0]),bone("spine","hips",[0,100,0]),bone("head","spine",[0,200,0])]},
          "landmark_alignment":{"estimated_target_to_source_scale":100.0}}

    def test_reports_local_offset_in_target_units(self):
        r=analyze_mapping(self.report(),{"parent":"spine","child":"head"},"fixture")
        child=r["pairs"][1]
        self.assertEqual(child["aligned_source_local_origin_cm"],[0.0,100.0,0.0])
        self.assertEqual(child["target_local_origin_cm"],[0,100,0])
        self.assertAlmostEqual(child["aligned_local_translation_delta_cm"],0.0)
        self.assertTrue(child["parent_chain_compatible"])

    def test_removes_uniform_basis_scale_before_rigid_inverse(self):
        r=self.report()
        for b in r["target_skeleton"]["bones"]:
            t=b["rest_global_transform"]
            for axis in ("basis_x","basis_y","basis_z"): t[axis]=[v*100.0 for v in t[axis]]
        pair=analyze_mapping(r,{"parent":"spine","child":"head"},"fixture")["pairs"][1]
        self.assertAlmostEqual(pair["aligned_local_translation_delta_cm"],0.0)
        self.assertAlmostEqual(pair["aligned_local_basis_delta_degrees"],0.0)

    def test_aligns_different_global_skeleton_coordinate_frames(self):
        r=self.report()
        rot=[[0,-1,0],[1,0,0],[0,0,1]]
        r["target_skeleton"]["bones"]=[bone("hips","",[0,0,0],rot),bone("spine","hips",[-100,0,0],rot),bone("head","spine",[-200,0,0],rot)]
        result=analyze_mapping(r,{"root":"hips","parent":"spine","child":"head"},"fixture")
        for pair in result["pairs"]:
            self.assertAlmostEqual(pair["aligned_local_translation_delta_cm"],0.0)
            self.assertAlmostEqual(pair["aligned_local_basis_delta_degrees"],0.0)

    def test_detects_mapped_parent_mismatch(self):
        r=self.report()
        self.assertTrue(analyze_mapping(r,{"parent":"spine","child":"head"},"fixture")["pairs"][1]["parent_chain_compatible"])
        self.assertFalse(analyze_mapping(r,{"parent":"hips","child":"head"},"fixture")["pairs"][1]["parent_chain_compatible"])

    def test_root_translation_is_aligned_at_pelvis_anchor(self):
        r = self.report()
        r["source_skeleton"]["bones"][0]["rest_global_transform"]["origin"] = [1, 0, 0]
        r["target_skeleton"]["bones"][0]["rest_global_transform"]["origin"] = [250, 0, 0]
        result = analyze_mapping(r, {"root": "hips", "parent": "spine", "child": "head"}, "fixture")
        root = result["pairs"][0]
        self.assertAlmostEqual(root["aligned_local_translation_delta_cm"], 0.0)
        self.assertEqual(root["aligned_source_local_origin_cm"], [250.0, 0.0, 0.0])


    def test_analyze_reports_root_translation_without_scope_error(self):
        r = self.report()
        r["source_skeleton"]["bones"][0]["rest_global_transform"]["origin"] = [1, 0, 0]
        r["target_skeleton"]["bones"][0]["rest_global_transform"]["origin"] = [250, 0, 0]
        r["bone_mapping"] = {"pairs": [{"animstack_bone": "root", "meshy_bone": "hips"}]}
        result = analyze(r)
        self.assertEqual(result["root_anchor_translation_target_units"], [150.0, 0.0, 0.0])
        self.assertEqual(result["current_mapping"]["root_anchor_translation_target_units"], [150.0, 0.0, 0.0])

    def test_preserves_source_track_count(self):
        pair=analyze_mapping(self.report(),{"parent":"spine","child":"head"},"fixture")["pairs"][1]
        self.assertEqual(pair["source_animation_track_count"],1)

if __name__=="__main__": unittest.main()
