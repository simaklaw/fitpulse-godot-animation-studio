
#!/usr/bin/env python3
"""Contract tests for the T3.5 source->target bone map generator."""
import json
import os
import subprocess
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOL = os.path.join(REPO, "animation-pipeline", "tools", "t35_bone_map.py")
SOURCE_BONES = os.path.join(REPO, "animation-pipeline", "reports", "animstack_source_bones.json")
TARGETS = [
    ("characters/quaternius/Superhero_Male_FullBody.gltf", "animation-pipeline/reports/quaternius_male_bone_map.json"),
    ("characters/quaternius/Superhero_Female_FullBody.gltf", "animation-pipeline/reports/quaternius_female_bone_map.json"),
]


class BoneMapContract(unittest.TestCase):
    def setUp(self):
        self.source = json.load(open(SOURCE_BONES, encoding="utf-8"))["source_bone_names"]

    def test_committed_maps_cover_every_target_joint_once(self):
        for target, map_path in TARGETS:
            with self.subTest(target=target):
                doc = json.load(open(os.path.join(REPO, map_path), encoding="utf-8"))
                names = [e["meshy"] for e in doc["bone_map"]]
                self.assertEqual(len(names), len(set(names)), "duplicate target joint in map")
                self.assertEqual(sorted(names), sorted(doc["expected_joint_names"]))
                self.assertEqual(doc["expected_joint_count"], len(names))
                self.assertEqual(doc["expected_mapped_count"],
                                 len([e for e in doc["bone_map"] if e["ue"]]))

    def test_mapped_sources_exist_in_the_mocap_rig(self):
        for target, map_path in TARGETS:
            with self.subTest(target=target):
                doc = json.load(open(os.path.join(REPO, map_path), encoding="utf-8"))
                for entry in doc["bone_map"]:
                    if entry["ue"]:
                        self.assertIn(entry["ue"], self.source,
                                      "source bone %s is not in the mocap rig" % entry["ue"])

    def test_every_finger_bone_of_the_target_is_driven(self):
        for target, map_path in TARGETS:
            with self.subTest(target=target):
                doc = json.load(open(os.path.join(REPO, map_path), encoding="utf-8"))
                finger_words = ("index", "middle", "ring", "pinky", "thumb")
                for entry in doc["bone_map"]:
                    if any(w in entry["meshy"] for w in finger_words):
                        self.assertIsNotNone(entry["ue"],
                                             "finger bone %s is not driven" % entry["meshy"])

    def test_generator_reproduces_the_committed_map(self):
        for target, map_path in TARGETS:
            with self.subTest(target=target):
                out = "/tmp/t35_map_test.json"
                subprocess.run([sys.executable, TOOL, "--source-bones", SOURCE_BONES,
                                "--target", os.path.join(REPO, target), "--out", out],
                               check=True, capture_output=True)
                regenerated = json.load(open(out, encoding="utf-8"))
                committed = json.load(open(os.path.join(REPO, map_path), encoding="utf-8"))
                self.assertEqual(regenerated["bone_map"], committed["bone_map"])
                self.assertEqual(regenerated["target_gltf_sha256"], committed["target_gltf_sha256"])


if __name__ == "__main__":
    unittest.main()
