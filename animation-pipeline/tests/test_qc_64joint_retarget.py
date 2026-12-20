"""T7.47: independent binary QC gate for 64-joint grafted Meshy GLBs."""
import hashlib
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from hand_graft import ROOT, SHA
from qc_64joint_retarget import BONE_MAP_PATH, OUT, evaluate


class Qc64JointRetargetTests(unittest.TestCase):
    def test_bone_map_has_exact_64_unique_joints(self):
        bm = json.loads(BONE_MAP_PATH.read_bytes())
        names = [e["meshy"] for e in bm["bone_map"]]
        self.assertEqual(len(names), 64)
        self.assertEqual(len(set(names)), 64)
        self.assertEqual(bm["source_glb_sha256"], SHA)

    def test_independent_binary_qc_passes_and_matches_frozen_report(self):
        report = evaluate()
        saved = json.loads(OUT.read_bytes())
        self.assertEqual(report["verdict"], "PASS")
        self.assertEqual(saved["verdict"], "PASS")
        self.assertEqual(report["production_glb_sha256"], SHA)
        self.assertEqual(report["bind_glb_sha256"], saved["bind_glb_sha256"])
        self.assertEqual(report["bind_female_64joint"]["bytes"], saved["bind_female_64joint"]["bytes"])
        self.assertGreater(report["exercises_female_64joint"]["bytes"], 30_000_000)

        for section in ("bind_female_64joint", "exercises_female_64joint"):
            self.assertEqual(report[section]["verdict"], "PASS", section)
            self.assertEqual(
                [(g["name"], g["pass"]) for g in report[section]["gates"]],
                [(g["name"], g["pass"]) for g in saved[section]["gates"]],
                section,
            )

        self.assertEqual(
            sorted(report["exercises_female_64joint"]["clips"].keys()),
            sorted(saved["exercises_female_64joint"]["clips"].keys()),
        )
        for cname, cdata in report["exercises_female_64joint"]["clips"].items():
            sdata = saved["exercises_female_64joint"]["clips"][cname]
            self.assertEqual(cdata["verdict"], "PASS", cname)
            self.assertEqual(
                [(g["name"], g["pass"]) for g in cdata["gates"]],
                [(g["name"], g["pass"]) for g in sdata["gates"]],
                cname,
            )
            for mk, mv in cdata["metrics"].items():
                self.assertAlmostEqual(mv, sdata["metrics"][mk], places=3, msg=f"{cname}:{mk}")

        self.assertEqual(
            hashlib.sha256((ROOT / "characters/meshy/meshy_rigged.glb").read_bytes()).hexdigest(),
            SHA,
        )


if __name__ == "__main__":
    unittest.main()
