"""T7.45–T7.51: real source/experimental GLBs, 4-exercise preview builder, grounding, HTML viewer."""
import hashlib
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import audit_raw_gltf_skin as raw
from audit_viewer_models import OUT, SOURCE_SHA
from build_exercise_preview_glb import (BodyPreservingRig, LimbFitRig, build_animated_glb,
                                         contact_groups, load_capture)
from hand_graft import ROOT, Sandbox
from pushup_contact import origin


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
        self.assertEqual(stats["rig_mode"], "LimbFitRig")
        self.assertEqual(stats["big_uv_jumps_at_cut"], 0)
        self.assertEqual(stats["cuff_inward_faces"], 0)
        self.assertAlmostEqual(stats["wrist_cut_m"], 0.728, places=3)
        lifts = {c["id"]: c["grounding"]["lift_mm"] for c in stats["clips"]}
        self.assertEqual(lifts["016_Half_Leg_Raises"], 0.0)
        for cid in ("001_Squats", "004_Push_ups", "044_Standing_Oblique_Twists"):
            self.assertGreater(lifts[cid], 10.0)
            self.assertLess(lifts[cid], 100.0)
            ref_lo, ref_hi = next(c["grounding"]["per_frame_ref_mm"] for c in stats["clips"] if c["id"] == cid)
            lift = lifts[cid]
            self.assertLessEqual(max(abs(ref_lo + lift), abs(ref_hi + lift)), 12.0, cid)
        prims = doc["meshes"][0]["primitives"]
        self.assertEqual(len(prims), 2)
        self.assertIn("TANGENT", prims[0]["attributes"])
        self.assertIn("COLOR_0", prims[1]["attributes"])
        self.assertAlmostEqual(doc["materials"][1]["pbrMetallicRoughness"]["roughnessFactor"], 0.5, places=2)
        tracked = [p for p in ROOT.rglob("*.glb") if p.name.startswith("fitpulse_meshy_hands")]
        self.assertEqual(tracked, [], "intermediate/animated GLBs must never enter git")

    def test_limb_fit_grounding_and_torso_preservation(self):
        model = Sandbox("Female")
        cap = load_capture("AS_Calisthenics_001_*.scn")
        bp = BodyPreservingRig(model, cap)
        bp.fit_rest(cap)
        self.assertEqual(bp.points, model.points)

        rig = LimbFitRig(model, cap)
        rig.fit_rest(cap)
        # Torso central vertices stay exactly Meshy original (no ribcage pinch)
        torso_ids = [i for i in model.used if abs(model.points[i][0]) <= 0.22 and 0.99 <= model.points[i][1] <= 1.45]
        self.assertTrue(torso_ids)
        max_torso_shift = max(max(abs(rig.points[i][k] - model.points[i][k]) for k in range(3)) for i in torso_ids)
        self.assertLess(max_torso_shift, 1e-9)
        # Both FK foot and toe joints match the captured source heights within 1 mm
        pose = cap.pose(0.0)
        mats, centers = rig.fk(pose)
        for mn, sn in (("LeftFoot", "foot_l"), ("RightFoot", "foot_r"),
                       ("LeftToeBase", "ball_l"), ("RightToeBase", "ball_r")):
            j = model.palette.index(mn)
            src_y = origin(pose[sn])[1] * rig.scale
            self.assertLess(abs(centers[j][1] - src_y) * 1000.0, 1.0, mn)
        # Grounding offset is one constant per clip and keeps contact residual bounded
        groups = contact_groups(model, rig)
        self.assertLess(len(groups["LFoot"]), 1000)
        self.assertLess(len(groups["RFoot"]), 1000)
        rig.set_unified_bind(rig.bind, rig.ibm, rig.points, cap)
        lifts = {}
        for cid, pat in (("001_Squats", "AS_Calisthenics_001_*.scn"), ("004_Push_ups", "AS_Calisthenics_004_*.scn")):
            c = load_capture(pat)
            r = LimbFitRig(model, c)
            r.fit_rest(c)
            r.set_unified_bind(rig.bind, rig.ibm, rig.points, c)
            from build_exercise_preview_glb import grounding_offset
            lift, info = grounding_offset(r, c, cid, groups)
            lifts[cid] = lift
            ref_lo, ref_hi = info["per_frame_ref_mm"]
            self.assertLessEqual(max(abs(ref_lo + lift * 1000), abs(ref_hi + lift * 1000)), 12.0, cid)
        self.assertGreater(lifts["001_Squats"], 0.02)
        self.assertGreater(lifts["004_Push_ups"], 0.01)

    def test_rendered_preview_artifacts_exist(self):
        report_path = ROOT / "docs/audits/T7.51/renders_report.json"
        report = json.loads(report_path.read_bytes())
        self.assertEqual(report["glb_sha256"], "5ccad0965732ee1dd0e563e0bde6f09bd3a9ae76eebfed34999cf5dd65e38a54")
        self.assertEqual(len(report["clips"]), 4)
        for clip in report["clips"]:
            for key in ("gif", "mp4", "sheet"):
                f = report_path.parent / clip[key]
                self.assertTrue(f.is_file(), clip[key])
                self.assertGreater(f.stat().st_size, 10000, clip[key])

    def test_viewer_is_real_mobile_glb_viewer(self):
        html = (ROOT / "docs/viewer/index.html").read_text()
        for token in ("GLTFLoader", "OrbitControls", "AnimationMixer", "SkeletonHelper",
                      "characters/meshy/meshy_rigged.glb", "drawer", "clipBar", "btnPlayPause",
                      "/local-preview/status.json", "В этом GLB анимаций нет"):
            self.assertIn(token, html)
        self.assertEqual(hashlib.sha256((ROOT / "characters/meshy/meshy_rigged.glb").read_bytes()).hexdigest(), SOURCE_SHA)


if __name__ == "__main__":
    unittest.main()
