"""Independent QC of hand anatomical axes (finger direction + palm normal).

When samples include finger_dir_world / palm_normal_world (T3.2+ diagnostics),
gates require those axes to match the source within a tight angular tolerance.
Motion-delta residual is retained only as a diagnostic; it is no longer the
pass/fail criterion (rest-frame roll mismatch of ~68° made pure delta pass while
palms faced the chest).
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


ANATOMICAL_TOL_DEG = 12.0
MOTION_DELTA_DIAG_TOL_DEG = 5.0


def _angle_deg(a: List[float], b: List[float]) -> float:
    """Unsigned angle between two 3-vectors in degrees."""
    if len(a) != 3 or len(b) != 3:
        return 180.0
    dot = a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
    na = math.sqrt(a[0] ** 2 + a[1] ** 2 + a[2] ** 2)
    nb = math.sqrt(b[0] ** 2 + b[1] ** 2 + b[2] ** 2)
    if na < 1e-8 or nb < 1e-8:
        return 180.0
    c = max(-1.0, min(1.0, dot / (na * nb)))
    return math.degrees(math.acos(c))


def _quat_angle_deg(q1: List[float], q2: List[float]) -> float:
    """Smallest rotation angle between two unit quaternions (w,x,y,z)."""
    if len(q1) != 4 or len(q2) != 4:
        return 180.0
    w = q1[0] * q2[0] + q1[1] * q2[1] + q1[2] * q2[2] + q1[3] * q2[3]
    w = abs(w)
    w = max(-1.0, min(1.0, w))
    return math.degrees(2.0 * math.acos(w))


def evaluate(report: Dict[str, Any]) -> Dict[str, Any]:
    samples = report.get("samples") or report.get("hand_samples") or []
    if not samples:
        return {
            "pass": False,
            "reason": "no_samples",
            "anatomy_available": False,
            "gates": [],
        }

    anatomy_available = False
    finger_errors: List[float] = []
    palm_errors: List[float] = []
    delta_errors: List[float] = []
    missing = 0
    samples_with_anatomy = 0

    for s in samples:
        src_f = s.get("source_finger_dir_world") or s.get("finger_dir_world_src")
        tgt_f = s.get("target_finger_dir_world") or s.get("finger_dir_world_tgt")
        src_p = s.get("source_palm_normal_world") or s.get("palm_normal_world_src")
        tgt_p = s.get("target_palm_normal_world") or s.get("palm_normal_world_tgt")

        has_anatomy = bool(src_f and tgt_f and src_p and tgt_p)
        if has_anatomy:
            anatomy_available = True
            samples_with_anatomy += 1
            finger_errors.append(_angle_deg(src_f, tgt_f))
            palm_errors.append(_angle_deg(src_p, tgt_p))

        src_dq = s.get("source_delta_quat") or s.get("src_delta")
        tgt_dq = s.get("target_delta_quat") or s.get("tgt_delta")
        if src_dq and tgt_dq:
            delta_errors.append(_quat_angle_deg(src_dq, tgt_dq))

        if not has_anatomy and not (src_dq and tgt_dq):
            missing += 1

    gates = []
    overall = True

    if missing > 0:
        gates.append({"name": "samples_complete", "pass": False, "value": {"missing": missing}})
        overall = False
    else:
        gates.append({"name": "samples_complete", "pass": True, "value": {"missing": 0}})

    if anatomy_available and samples_with_anatomy < len(samples):
        gates.append({
            "name": "anatomy_complete_coverage",
            "pass": False,
            "value": {"with_anatomy": samples_with_anatomy, "total": len(samples)},
        })
        overall = False
    elif anatomy_available:
        gates.append({
            "name": "anatomy_complete_coverage",
            "pass": True,
            "value": {"with_anatomy": samples_with_anatomy, "total": len(samples)},
        })

    if anatomy_available:
        max_f = max(finger_errors) if finger_errors else 180.0
        max_p = max(palm_errors) if palm_errors else 180.0
        mean_f = sum(finger_errors) / len(finger_errors) if finger_errors else 180.0
        mean_p = sum(palm_errors) / len(palm_errors) if palm_errors else 180.0
        pass_f = max_f <= ANATOMICAL_TOL_DEG
        pass_p = max_p <= ANATOMICAL_TOL_DEG
        gates.append({
            "name": "finger_dir_within_tol",
            "pass": pass_f,
            "value": {"max_deg": round(max_f, 2), "mean_deg": round(mean_f, 2), "tol": ANATOMICAL_TOL_DEG},
        })
        gates.append({
            "name": "palm_normal_within_tol",
            "pass": pass_p,
            "value": {"max_deg": round(max_p, 2), "mean_deg": round(mean_p, 2), "tol": ANATOMICAL_TOL_DEG},
        })
        if not (pass_f and pass_p):
            overall = False
    else:
        if delta_errors:
            max_d = max(delta_errors)
            mean_d = sum(delta_errors) / len(delta_errors)
            pass_d = max_d <= MOTION_DELTA_DIAG_TOL_DEG
            gates.append({
                "name": "motion_delta_within_tol_legacy",
                "pass": pass_d,
                "value": {"max_deg": round(max_d, 2), "mean_deg": round(mean_d, 2), "tol": MOTION_DELTA_DIAG_TOL_DEG},
            })
            if not pass_d:
                overall = False
        else:
            gates.append({"name": "no_anatomy_no_delta", "pass": False, "value": {}})
            overall = False

    if delta_errors:
        max_d = max(delta_errors)
        mean_d = sum(delta_errors) / len(delta_errors)
        gates.append({
            "name": "motion_delta_diagnostic",
            "pass": True,
            "value": {"max_deg": round(max_d, 2), "mean_deg": round(mean_d, 2)},
        })

    return {
        "pass": overall,
        "anatomy_available": anatomy_available,
        "gates": gates,
        "summary": {
            "n_samples": len(samples),
            "n_finger": len(finger_errors),
            "n_palm": len(palm_errors),
            "n_delta": len(delta_errors),
        },
    }


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="QC hand anatomical orientation")
    p.add_argument("report", type=Path, help="hand_transfer_diagnostic.json")
    p.add_argument("--json", type=Path, help="write QC result JSON")
    args = p.parse_args(argv)

    data = json.loads(args.report.read_text())
    result = evaluate(data)
    text = json.dumps(result, indent=2)
    print(text)
    if args.json:
        args.json.write_text(text)
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
