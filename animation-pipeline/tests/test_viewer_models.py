"""T7.45: real source/experimental GLBs, 4-exercise preview builder, and HTML viewer contract."""
import hashlib
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import audit_raw_gltf_skin as raw
from audit_viewer_models import OUT, SOURCE_SHA
from build_exercise_preview_glb import build_animated_glb
from hand_graft import ROOT


class ViewerModelTests(unittest.TestCase):
    def test_audit_frozen(self):
        data = json.loads(OUT.read_bytes())
        self.assertEqual(data["source"]["sha256_before"], SOURCE_SHA)
        self.assertEqual(data["source"]["sha256_after"], SOURCE_SHA)
        self.assertEqual(data["source"]["joints"], 24)
        self.assertEqual(len(data["source"]["animations"]), 1)
        exp = data["experimental_female"]
        self.assertEqual(exp["sha256"], "c0a85e7daf1778eabe80d00fb2810350864f8f40904d6e8a9f8827c7382829d3")
        self.assertEqual((exp["bytes"], exp["vertices"], exp["triangles"], exp["joints"], exp["nodes"]),
                         (11295700, 152728, 278118, 64, 66))
        self.assertEqual(exp["animations"], [])
        self.assertEqual(exp["serialized_digit_audit_failures"], [])
        ex = data["local_exercise_preview_female"]
        self.assertEqual(ex["joints"], 64)
        self.assertEqual(len(ex["clips"]), 4)
        for clip in ex["clips"]:
            self.assertLess(clip["max_fk_matrix_error"], 1e-4)
        for clip_audit in data["bone_local_normal_audit_female"].values():
            for moment in clip_audit.values():
                self.assertIn("bone_local_normal_flips", moment)
                self.assertLess(moment["pct"], 1.0)

    def test_exercise_preview_builder_roundtrip_and_outside_git(self):
        glb, stats = build_animated_glb("Female")
        hdr, doc, buf = raw.parse_glb(glb)
        self.assertEqual((hdr["magic"], hdr["version"], hdr["declared_length"]), ("glTF", 2, len(glb)))
        skin, = doc["skins"]
        self.assertEqual(len(skin["joints"]), 64)
        self.assertEqual(len(doc["animations"]), 4)
        ibm = raw.read_accessor(doc, buf, skin["inverseBindMatrices"])[0]
        _, _, rest = raw.compute_hierarchy(doc)
        closure = max(raw.mat_max_abs_diff_identity(raw.mat_mul(rest[n], list(m)))
                      for n, m in zip(skin["joints"], ibm))
        self.assertLess(closure, 1e-4)
        for clip in stats["clips"]:
            self.assertLess(clip["max_fk_matrix_error"], 1e-4)
        prims = doc["meshes"][0]["primitives"]
        self.assertEqual(len(prims), 2)
        self.assertIn("TANGENT", prims[0]["attributes"])
        self.assertIn("COLOR_0", prims[1]["attributes"])
        self.assertAlmostEqual(doc["materials"][1]["pbrMetallicRoughness"]["roughnessFactor"], 0.5, places=2)
        self.assertEqual(stats["rig_mode"], "BodyPreservingRig")
        self.assertEqual(stats["big_uv_jumps_at_cut"], 0)
        self.assertEqual(stats["cuff_inward_faces"], 0)
        self.assertAlmostEqual(stats["wrist_cut_m"], 0.728, places=3)
        # Verify T7.49: BodyPreservingRig keeps exact Meshy rest torso/shoulder vertices (zero pinch)
        from build_exercise_preview_glb import BodyPreservingRig, load_capture
        from hand_graft import Sandbox
        model = Sandbox("Female")
        cap004 = load_capture("AS_Calisthenics_004_*.scn")
        bp = BodyPreservingRig(model, cap004)
        bp.fit_rest(cap004)
        self.assertEqual(bp.points, model.points)
        tracked = [p for p in ROOT.rglob("*.glb") if p.name.startswith("fitpulse_meshy_hands")]
        self.assertEqual(tracked, [], "intermediate/animated GLBs must never enter git")

    def test_viewer_is_real_mobile_glb_viewer(self):
        html = (ROOT / "docs/viewer/index.html").read_text()
        for token in ("GLTFLoader", "OrbitControls", "AnimationMixer", "SkeletonHelper",
                      "characters/meshy/meshy_rigged.glb", "drawer", "clipBar", "btnPlayPause",
                      "/local-preview/status.json", "В этом GLB анимаций нет"):
            self.assertIn(token, html)
        self.assertEqual(hashlib.sha256((ROOT / "characters/meshy/meshy_rigged.glb").read_bytes()).hexdigest(), SOURCE_SHA)


if __name__ == "__main__":
    unittest.main()
