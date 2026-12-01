"""Independent QC of wrist motion deltas relative to each rig's own bind pose."""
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
    malformed = []

    gates.append({
        "name": "minimum paired samples",
        "pass": len(samples) >= minimum_samples,
        "value": len(samples),
        "threshold": minimum_samples,
    })

    rest_quats = {}
    for side in sides:
        try:
            source_local_rest = source_rest[side]["hand_rotation_forearm_xyzw"]
            target_local_rest = target_rest[side]["hand_rotation_forearm_xyzw"]
            rest_offsets[side] = round(q_angle_deg(source_local_rest, target_local_rest), 4)
            rest_quats[side] = (
                q_normalize(source_local_rest),
                q_normalize(target_local_rest),
            )
            gates.append({
                "name": f"{side} bind-pose wrist orientations present",
                "pass": True,
                "value": rest_offsets[side],
            })
        except (KeyError, TypeError, ValueError):
            malformed.append(f"{side}: missing or invalid bind-pose wrist orientation")
            gates.append({
                "name": f"{side} bind-pose wrist orientations present",
                "pass": False,
                "value": "missing/invalid",
            })

    for index, row in enumerate(samples):
        for side in sides:
            if side not in rest_quats:
                continue
            try:
                source_local = row["source"][side]["hand_rotation_forearm_xyzw"]
                target_local = row["target"][side]["hand_rotation_forearm_xyzw"]
                source_world_rest = source_rest[side]["hand_rotation_world_xyzw"]
                target_world_rest = target_rest[side]["hand_rotation_world_xyzw"]
                source_world = row["source"][side]["hand_rotation_world_xyzw"]
                target_world = row["target"][side]["hand_rotation_world_xyzw"]
                source_rest_local, target_rest_local = rest_quats[side]

                # Compare the motion applied on top of each rig's own bind pose.
                # Absolute local quaternions are not comparable when the rigs have
                # different wrist rolls in their respective rest poses.
                source_delta = q_multiply(source_local, q_inverse(source_rest_local))
                target_delta = q_multiply(target_local, q_inverse(target_rest_local))
                local_error = q_angle_deg(source_delta, target_delta)
            except (KeyError, TypeError, ValueError):
                malformed.append(f"sample {index} {side}: missing or invalid wrist quaternion")
                continue

            maxima[side] = max(maxima[side], local_error)
            measured[side] += 1

            # Retain world-space motion comparison as an additional diagnostic.
            try:
                source_world_delta = q_multiply(source_world, q_inverse(source_world_rest))
                target_world_delta = q_multiply(target_world, q_inverse(target_world_rest))
                world_error = q_angle_deg(source_world_delta, target_world_delta)
                world_delta_maxima[side] = max(world_delta_maxima[side], world_error)
            except (KeyError, TypeError, ValueError):
                pass

    for side in sides:
        gates.append({
            "name": f"{side} wrist motion delta relative to bind pose <= {tolerance_deg:g} deg",
            "pass": (
                measured[side] == len(samples)
                and len(samples) >= minimum_samples
                and maxima[side] <= tolerance_deg
            ),
            "value": round(maxima[side], 4),
            "threshold": tolerance_deg,
        })

    all_samples_measured = (
        all(measured[side] == len(samples) for side in sides)
        and not malformed
    )
    gates.append({
        "name": "both wrists measured at every sample",
        "pass": all_samples_measured,
        "value": {side: measured[side] for side in sides},
        "expected_per_hand": len(samples),
        "errors": malformed[:20],
    })

    return {
        "verdict": "PASS" if all(gate["pass"] for gate in gates) else "FAIL",
        "bind_pose_wrist_offset_deg": rest_offsets,
        "max_wrist_motion_delta_error_deg": {
            side: round(value, 4) for side, value in maxima.items()
        },
        # Backward-compatible key; now contains the stricter rest-relative delta.
        "max_hand_to_forearm_error_deg": {
            side: round(value, 4) for side, value in maxima.items()
        },
        "world_motion_delta_error_deg": {
            side: round(value, 4) for side, value in world_delta_maxima.items()
        },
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
        Path(args.json).write_text(
            json.dumps(result, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    print("HAND MOTION DELTA QC VERDICT", result["verdict"])
    raise SystemExit(0 if result["verdict"] == "PASS" else 1)


if __name__ == "__main__":
    main()
