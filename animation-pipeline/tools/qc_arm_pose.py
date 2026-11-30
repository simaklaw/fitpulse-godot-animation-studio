#!/usr/bin/env python3
"""Independent arm-pose gates for retargeted squat GLBs.

Consumes measurements from audit_retargeted_squat_arms.gd. It compares the
actual target Skeleton3D pose to the original source mocap at normalized times.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

LIMITS = {
    "upperarm_elevation_deg": ("max shoulder elevation error", 2.0, "deg"),
    "elbow_flexion_deg": ("max elbow flexion error", 2.0, "deg"),
    "hand_above_shoulder_m": ("max hand height error", 0.05, "m"),
}
SIDES = ("l", "r")


def evaluate_report(report: dict[str, Any], *, min_samples: int = 8) -> dict[str, Any]:
    """Return PASS only when both arms match the source across all audit frames."""
    gates: list[dict[str, Any]] = []
    samples = report.get("samples")
    if not isinstance(samples, list):
        samples = []

    sample_count = len(samples)
    gates.append(
        {
            "name": "minimum paired samples",
            "pass": sample_count >= min_samples,
            "value": sample_count,
            "limit": min_samples,
        }
    )

    maxima = {
        side: {metric: 0.0 for metric in LIMITS}
        for side in SIDES
    }
    complete = True
    malformed: list[str] = []

    for sample_index, sample in enumerate(samples):
        arms = sample.get("arms") if isinstance(sample, dict) else None
        if not isinstance(arms, dict):
            complete = False
            malformed.append(f"sample {sample_index}: missing arms object")
            continue
        for side in SIDES:
            pair = arms.get(side)
            if not isinstance(pair, dict):
                complete = False
                malformed.append(f"sample {sample_index}: missing {side} arm")
                continue
            source = pair.get("source")
            target = pair.get("target")
            if not isinstance(source, dict) or not isinstance(target, dict):
                complete = False
                malformed.append(f"sample {sample_index}: invalid {side} source/target pair")
                continue
            if source.get("available") is not True or target.get("available") is not True:
                complete = False
                malformed.append(f"sample {sample_index}: {side} arm not available")
                continue

            for metric in LIMITS:
                try:
                    src = float(source[metric])
                    dst = float(target[metric])
                except (KeyError, TypeError, ValueError):
                    complete = False
                    malformed.append(f"sample {sample_index}: missing {side}.{metric}")
                    continue
                if not math.isfinite(src) or not math.isfinite(dst):
                    complete = False
                    malformed.append(f"sample {sample_index}: non-finite {side}.{metric}")
                    continue
                maxima[side][metric] = max(maxima[side][metric], abs(dst - src))

    gates.append(
        {
            "name": "both arms measured at every sample",
            "pass": complete,
            "value": "complete" if complete else malformed[:20],
        }
    )

    metrics: dict[str, Any] = {"sample_count": sample_count, "max_abs_error": {}}
    for side in SIDES:
        metrics["max_abs_error"][side] = {}
        for metric, (label, limit, unit) in LIMITS.items():
            value = maxima[side][metric]
            metrics["max_abs_error"][side][metric] = value
            gates.append(
                {
                    "name": f"{label} ({side})",
                    "pass": complete and sample_count >= min_samples and value <= limit,
                    "value": round(value, 6),
                    "limit": limit,
                    "unit": unit,
                }
            )

    return {
        "verdict": "PASS" if all(gate["pass"] for gate in gates) else "FAIL",
        "gates": gates,
        "metrics": metrics,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", help="retargeted_arm_pose_report.json")
    parser.add_argument("--json", default="", help="optional path to write QC summary")
    parser.add_argument("--min-samples", type=int, default=8)
    args = parser.parse_args()

    try:
        report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: cannot read arm-pose report: {exc}", file=sys.stderr)
        return 2

    result = evaluate_report(report, min_samples=args.min_samples)
    for gate in result["gates"]:
        status = "PASS" if gate["pass"] else "FAIL"
        print(f"GATE {gate['name']} {status} {gate['value']}")
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print("ARM POSE QC VERDICT", result["verdict"])
    return 0 if result["verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
