"""T7.46: multi-exercise hand/kinematics audit across all 4 captured clips + forma contract matrix.

No procedural motion, no invented keyframes, no IK fixes (AGENTS.md #1).
Evaluates all 4 authorized Godot 4.7 .scn clips in `assets sport/` on the
unified rest-fitted 64-joint Meshy copy (Female & Male donors) and records:
  1. Full-body kinematics: duration, frame count, pelvis/foot/hand ranges,
     max bone-length error, and loop gap (t=0 vs t=end).
  2. Exact inter-digit surface intersections and minimum surface clearances
     (using T7.41 Moller + Ericson surface_audit) plus ring/pinky/middle bend
     angles so open-palm vs curled-grip behaviour is separated quantitatively.
  3. Forma media contract mapping (verified against forma main 2ca7bd55).
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from build_exercise_preview_glb import CLIPS, load_capture
from finger_independence import SIDES, digit_regions, surface_audit
from hand_graft import ROOT, SHA, Sandbox, require
from hand_review import skin_point
from rest_field import FieldRig

OUT = ROOT / "docs/audits/T7.46/multi_exercise_audit.json"

FORMA_CONTRACT = {
    "forma_commit": "2ca7bd5514f706725e60b974082c1c05349affdb",
    "clip_eligibility": {
        "004_Push_ups": {
            "forma_media_key": "pushup",
            "canonical_term": "push up",
            "canonical_exercise_ids": [10, 59],
            "profile_variants_supported": True,
            "target_paths": ["pushup-male.mp4", "pushup-male.png", "pushup-female.mp4", "pushup-female.png"],
            "status": "pilot_candidate_blocked_on_second_body_and_male_hand",
        },
        "001_Squats": {
            "forma_media_key": "squat",
            "canonical_term": "squat",
            "canonical_exercise_ids": [],
            "profile_variants_supported": False,
            "target_paths": ["squat.mp4", "squat.jpg"],
            "status": "fallback_slot_only_and_closed_fist_hand_intersections",
        },
        "044_Standing_Oblique_Twists": {
            "forma_media_key": None,
            "canonical_term": None,
            "canonical_exercise_ids": [],
            "profile_variants_supported": False,
            "target_paths": [],
            "status": "rig_test_only_no_forma_slot",
        },
        "016_Half_Leg_Raises": {
            "forma_media_key": None,
            "canonical_term": None,
            "canonical_exercise_ids": [],
            "profile_variants_supported": False,
            "target_paths": [],
            "status": "rig_test_only_not_pullup_and_bar_grip_intersections",
        },
    },
    "global_blockers_for_T7_44": [
        "Second rigged Meshy body is missing (meshy_textured.glb has skins=0); two donors on one body do not constitute two forma profiles.",
        "Male donor has frozen open-palm intersections in 004/044 and heavier curled-grip intersections in 001/016; needs different finger geometry.",
        "Female donor is 0-intersection clean in open-palm 004/044, but develops curled-grip intersections in 001 (Right fist: middle-ring 3, ring-pinky 40) and 016 (bar grip: middle-ring 5, ring-pinky 40 per hand).",
        "All 117 phalanx tracks across the 4 clips are single-key; dynamic finger curl/release requires multi-key mocap.",
    ],
}


def bend_deg(centers, palette, digit: str, suffix: str) -> float:
    idx = palette.index
    a = centers[idx(f"{digit}_01_{suffix}")]
    b = centers[idx(f"{digit}_02_{suffix}")]
    c = centers[idx(f"{digit}_03_{suffix}")]
    u = [b[k] - a[k] for k in range(3)]
    v = [c[k] - b[k] for k in range(3)]
    denom = math.hypot(*u) * math.hypot(*v)
    if denom <= 1e-12:
        return 0.0
    dot = sum(x * y for x, y in zip(u, v)) / denom
    return round(math.degrees(math.acos(max(-1.0, min(1.0, dot)))), 1)


def audit_donor(profile: str, captures: dict) -> dict:
    model = Sandbox(profile)
    base_rig = FieldRig(model, captures["004_Push_ups"])
    base_rig.fit_rest(captures["004_Push_ups"])
    bind_points = {i: model.points[i] for i in model.used}
    regions_by_side = {side: digit_regions(model, side, sign) for side, _, sign in SIDES}
    graft_verts = {side: sorted({v for f in model.sides[side]["graft"] for v in f}) for side, _, _ in SIDES}

    lh_i = model.palette.index("LeftHand")
    rh_i = model.palette.index("RightHand")
    lf_i = model.palette.index("LeftFoot")
    rf_i = model.palette.index("RightFoot")

    clips_out = {}
    for clip_id, label, _ in CLIPS:
        cap = captures[clip_id]
        rig = FieldRig(model, cap)
        rig.bind = base_rig.bind
        rig.ibm = base_rig.ibm
        rig.points = base_rig.points

        n_frames = round(cap.duration * 30) + 1
        times = [min(cap.duration, i / 30) for i in range(n_frames)]
        pelvis_y, lf_y, rf_y, lh_y, rh_y = [], [], [], [], []
        max_len_err = 0.0
        first_c = last_c = None
        for idx_t, t in enumerate(times):
            _, c = rig.fk(cap.pose(t))
            if idx_t == 0:
                first_c = c
            last_c = c
            pelvis_y.append(c[0][1])
            lf_y.append(c[lf_i][1])
            rf_y.append(c[rf_i][1])
            lh_y.append(c[lh_i][1])
            rh_y.append(c[rh_i][1])
            for j, p in enumerate(rig.parent):
                if p is not None:
                    err = abs(math.dist(c[j], c[p]) - math.dist(rig.bind[j], rig.bind[p]))
                    if err > max_len_err:
                        max_len_err = err
        loop_gap_mm = round(max(math.dist(a, b) for a, b in zip(first_c, last_c)) * 1000, 2)

        # Surface separation audit at t = 0 and t = mid (finger tracks are 1-key so
        # rigid wrist rotation preserves relative finger geometry; two times verify invariance).
        worst_hits = {}
        min_gaps = {}
        bends = {}
        for tlabel, t in (("start", 0.0), ("mid", cap.duration * 0.5)):
            mats, centers = rig.fk(cap.pose(t))
            for side, suffix, _ in SIDES:
                if tlabel == "start":
                    bends[side] = {
                        d: bend_deg(centers, model.palette, d, suffix)
                        for d in ("thumb", "index", "middle", "ring", "pinky")
                    }
                full = {i: skin_point(rig.points[i], rig.weights[i], mats) for i in graft_verts[side]}
                merged = dict(bind_points)
                merged.update(full)
                res = surface_audit(model, side, regions_by_side[side], merged, tlabel)
                for pair, info in res.items():
                    key = f"{side}:{pair}"
                    if info["intersections"] > worst_hits.get(key, 0):
                        worst_hits[key] = info["intersections"]
                    dist_mm = info["min_surface_distance_mm"]
                    if dist_mm is not None and dist_mm < min_gaps.get(key, 9999.0):
                        min_gaps[key] = dist_mm

        intersections = {k: v for k, v in sorted(worst_hits.items()) if v > 0}
        clips_out[clip_id] = {
            "label": label,
            "source_file": cap.path.name,
            "duration_s": round(cap.duration, 4),
            "frames_30hz": len(times),
            "kinematics": {
                "pelvis_y_m": [round(min(pelvis_y), 3), round(max(pelvis_y), 3)],
                "left_foot_y_m": [round(min(lf_y), 3), round(max(lf_y), 3)],
                "right_foot_y_m": [round(min(rf_y), 3), round(max(rf_y), 3)],
                "left_hand_y_m": [round(min(lh_y), 3), round(max(lh_y), 3)],
                "right_hand_y_m": [round(min(rh_y), 3), round(max(rh_y), 3)],
                "max_bone_length_error_m": round(max_len_err, 12),
                "max_joint_loop_gap_mm": loop_gap_mm,
            },
            "finger_bends_deg": bends,
            "hand_surface_clean": len(intersections) == 0,
            "intersections": intersections,
            "min_gaps_mm": {k: round(v, 3) for k, v in sorted(min_gaps.items())},
        }
    return clips_out


def evaluate() -> dict:
    prod = ROOT / "characters/meshy/meshy_rigged.glb"
    prod_sha = hashlib.sha256(prod.read_bytes()).hexdigest()
    require(prod_sha == SHA, "production GLB SHA changed")
    captures = {cid: load_capture(pat) for cid, _, pat in CLIPS}
    return {
        "schema": "T7.46 multi-exercise audit v1",
        "production_glb_sha256": prod_sha,
        "donors": {
            "Female": audit_donor("Female", captures),
            "Male": audit_donor("Male", captures),
        },
        "forma_contract": FORMA_CONTRACT,
    }


if __name__ == "__main__":
    report = evaluate()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1) + chr(10))
    for donor, clips in report["donors"].items():
        print(donor + ":")
        for cid, data in clips.items():
            print(f"  {cid:28s} clean={data['hand_surface_clean']} loop_mm={data['kinematics']['max_joint_loop_gap_mm']} hits={data['intersections']}")
