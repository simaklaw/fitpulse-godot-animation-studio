from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "animation-pipeline" / "tools"))

from qc_arm_pose import evaluate_report  # noqa: E402


def make_report(*, shoulder_error: float = 1.0, elbow_error: float = 1.0, hand_error: float = 0.01, samples: int = 8):
    rows = []
    for _ in range(samples):
        row = {"arms": {}}
        for side in ("l", "r"):
            row["arms"][side] = {
                "source": {
                    "available": True,
                    "upperarm_elevation_deg": -25.0,
                    "elbow_flexion_deg": 120.0,
                    "hand_above_shoulder_m": -0.06,
                },
                "target": {
                    "available": True,
                    "upperarm_elevation_deg": -25.0 + shoulder_error,
                    "elbow_flexion_deg": 120.0 + elbow_error,
                    "hand_above_shoulder_m": -0.06 + hand_error,
                },
            }
        rows.append(row)
    return {"samples": rows}


class ArmPoseQCTests(unittest.TestCase):
    def test_accepts_matching_mocap_arm_pose(self):
        result = evaluate_report(make_report())
        self.assertEqual(result["verdict"], "PASS")
        self.assertTrue(all(gate["pass"] for gate in result["gates"]))

    def test_rejects_bad_shoulder_pose_even_when_other_metrics_pass(self):
        result = evaluate_report(make_report(shoulder_error=4.0))
        shoulder = next(g for g in result["gates"] if g["name"].startswith("max shoulder elevation error"))
        self.assertFalse(shoulder["pass"])
        self.assertEqual(result["verdict"], "FAIL")

    def test_rejects_wrong_elbow_flexion(self):
        result = evaluate_report(make_report(elbow_error=5.0))
        elbow = next(g for g in result["gates"] if g["name"].startswith("max elbow flexion error"))
        self.assertFalse(elbow["pass"])

    def test_rejects_hand_height_error_above_limit(self):
        result = evaluate_report(make_report(hand_error=0.07))
        hand = next(g for g in result["gates"] if g["name"].startswith("max hand height error"))
        self.assertFalse(hand["pass"])

    def test_rejects_insufficient_samples(self):
        result = evaluate_report(make_report(samples=7))
        self.assertEqual(result["verdict"], "FAIL")

    def test_rejects_missing_arm_measurement(self):
        report = make_report()
        del report["samples"][0]["arms"]["r"]
        result = evaluate_report(report)
        self.assertEqual(result["verdict"], "FAIL")


if __name__ == "__main__":
    unittest.main()
