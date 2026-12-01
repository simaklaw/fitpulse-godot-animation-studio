#!/usr/bin/env python3
"""Independent QC of hand orientation relative to each forearm in synchronized frames."""
from __future__ import annotations
import argparse
import json
import math
from pathlib import Path


def q_normalize(q):
    length = math.sqrt(sum(float(v) ** 2 for v in q))
    if length <= 1e-12:
        raise ValueError("zero-length quaternion")
    return tuple(float(v) / length for v in q)


def q_inverse(q):
    x, y, z, w = q_normalize(q)
    return (-x, -y, -z, w)


def q_multiply(a, b):
    ax, ay, az, aw = q_normalize(a)
    bx, by, bz, bw = q_normalize(b)
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def q_angle_deg(a, b):
    qa, qb = q_normalize(a), q_normalize(b)
    dot = min(1.0, abs(sum(qa[i] * qb[i] for i in range(4))))
    return math.degrees(2.0 * math.acos(dot))


def evaluate_report(report, tolerance_deg=2.0, minimum_samples=8):
    sides = ("left", "right")
    source_rest = report.get("source_rest_pose", {})
    target_rest = report.get("target_rest_pose", {})
    samples = report.get("samples", [])
    gates = []
    rest_offsets = {}
    maxima = {side: 0.0 for side in sides}
    world_delta_maxima = {side: 0.0 for side in sides}
    measured = {side: 0 for side in sides}

    gates.append({
        "name": "minimum paired samples",
        "pass": len(samples) >= minimum_samples,
        "value": len(samples),
        "threshold": minimum_samples,
    })
    for side in sides:
        try:
            sr = source_rest[side]["hand_rotation_forearm_xyzw"]
            tr = target_rest[side]["hand_rotation_forearm_xyzw"]
            rest_offsets[side] = round(q_angle_deg(sr, tr), 4)
        except (KeyError, TypeError, ValueError):
            gates.append({"name": f"{side} rest hand orientations present", "pass": False, "value": "missing/invalid"})
            continue
        gates.append({"name": f"{side} rest hand orientations present", "pass": True, "value": rest_offsets[side]})

    for index, row in enumerate(samples):
        for side in sides:
            try:
                source_local = row["source"][side]["hand_rotation_forearm_xyzw"]
                target_local = row["target"][side]["hand_rotation_forearm_xyzw"]
                local_error = q_angle_deg(source_local, target_local)
            except (KeyError, TypeError, ValueError):
                gates.append({"name": f"sample {index} {side} local hand orientation present", "pass": False, "value": "missing/invalid"})
                continue
            maxima[side] = max(maxima[side], local_error)
            measured[side] += 1

            # World-space motion delta is retained as a secondary diagnostic. The
            # acceptance gate is parent-relative, which is the palm/wrist relationship.
            try:
                source_rest_world = source_rest[side]["hand_rotation_world_xyzw"]
                target_rest_world = target_rest[side]["hand_rotation_world_xyzw"]
                source_world = row["source"][side]["hand_rotation_world_xyzw"]
                target_world = row["target"][side]["hand_rotation_world_xyzw"]
                source_delta = q_multiply(source_world, q_inverse(source_rest_world))
                target_delta = q_multiply(target_world, q_inverse(target_rest_world))
                world_error = q_angle_deg(source_delta, target_delta)
                world_delta_maxima[side] = max(world_delta_maxima[side], world_error)
            except (KeyError, TypeError, ValueError):
                pass

    for side in sides:
        gates.append({
            "name": f"{side} hand orientation relative to forearm <= {tolerance_deg:g} deg",
            "pass": maxima[side] <= tolerance_deg,
            "value": round(maxima[side], 4),
            "threshold": tolerance_deg,
        })
    gates.append({
        "name": "both hands measured at every sample",
        "pass": all(measured[side] == len(samples) for side in sides),
        "value": measured,
        "expected_per_hand": len(samples),
    })
    return {
        "verdict": "PASS" if all(gate["pass"] for gate in gates) else "FAIL",
        "rest_pose_hand_to_forearm_offset_deg": rest_offsets,
        "max_hand_to_forearm_error_deg": {side: round(value, 4) for side, value in maxima.items()},
        "world_motion_delta_error_deg": {side: round(value, 4) for side, value in world_delta_maxima.items()},
        "sample_count": len(samples),
        "gates": gates,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("report")
    parser.add_argument("--json", default="")
    parser.add_argument("--tolerance-deg", type=float, default=2.0)
    args = parser.parse_args()
    source = json.loads(Path(args.report).read_text(encoding="utf-8"))
    result = evaluate_report(source, tolerance_deg=args.tolerance_deg)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print("HAND ROTATION QC VERDICT", result["verdict"])
    raise SystemExit(0 if result["verdict"] == "PASS" else 1)


if __name__ == "__main__":
    main()
