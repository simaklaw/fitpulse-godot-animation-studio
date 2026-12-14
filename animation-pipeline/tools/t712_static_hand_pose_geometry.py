#!/usr/bin/env python3
"""Read-only comparison of static fist and spread finger poses."""
import hashlib
import json
import math
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t712_pose_geometry import angle_degrees, distance

FINGERS = ("thumb", "index", "middle", "ring", "pinky")
SIDES = ("L", "R")
ACTIONS = ("Hand - Fingers Spread", "Hand - Fist")


def side_label(s):
    return "left" if s == "L" else "right"


def find_armature():
    found = [o for o in bpy.data.objects if o.type == "ARMATURE" and o.name == "Adjustable Mannequin"]
    if len(found) != 1:
        raise RuntimeError(f"Expected one Adjustable Mannequin armature, found {len(found)}")
    return found[0]


def find_mesh(arm):
    found = [o for o in bpy.data.objects if o.type == "MESH" and
             any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)]
    if not found:
        raise RuntimeError("No skinned mesh attached to mannequin armature")
    return max(found, key=lambda o: len(o.data.vertices))


def set_action(arm, action):
    slots = list(getattr(action, "slots", []) or [])
    if not slots:
        raise RuntimeError(f"Action {action.name} has no Action Slot")
    chosen = slots[0]
    for slot in slots:
        if getattr(slot, "target_id_type", None) in ("OBJECT", "ARMATURE"):
            chosen = slot
            break
    arm.animation_data_create()
    arm.animation_data.action = None
    arm.animation_data.action = action
    arm.animation_data.action_slot = chosen
    bpy.context.view_layer.update()
    return chosen


def local_point(hand_inverse, arm, point):
    return hand_inverse @ (arm.matrix_world @ point)


def sample_pose(arm, scene, action_name):
    action = bpy.data.actions.get(action_name)
    if action is None:
        raise RuntimeError(f"Action not found: {action_name}")
    slot = set_action(arm, action)
    scene.frame_set(0)
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    eval_arm = arm.evaluated_get(deps)
    pose = {}
    for side in SIDES:
        hand = eval_arm.pose.bones.get(f"hand.{side}")
        if hand is None:
            raise RuntimeError(f"Missing hand.{side}")
        hand_world = eval_arm.matrix_world @ hand.matrix
        hand_inverse = hand_world.inverted_safe()
        finger_data = {}
        tips = {}
        for finger in FINGERS:
            segment_rows = []
            for index in (1, 2, 3):
                name = f"{finger}.{index:02d}.{side}" if finger == "thumb" else f"f_{finger}.{index:02d}.{side}"
                pb = eval_arm.pose.bones.get(name)
                if pb is None:
                    raise RuntimeError(f"Missing finger bone: {name}")
                head = hand_inverse @ (eval_arm.matrix_world @ pb.head)
                tail = hand_inverse @ (eval_arm.matrix_world @ pb.tail)
                vector = tail - head
                segment_rows.append({
                    "bone": name,
                    "head_local": tuple(float(x) for x in head),
                    "tail_local": tuple(float(x) for x in tail),
                    "direction": tuple(float(x) for x in vector),
                    "length_m": float(vector.length),
                })
            flexions = []
            for a, b in zip(segment_rows, segment_rows[1:]):
                flexions.append(angle_degrees(a["direction"], b["direction"]))
            tips[finger] = segment_rows[-1]["tail_local"]
            finger_data[finger] = {
                "segments": segment_rows,
                "joint_direction_angles_degrees": [round(x, 5) for x in flexions],
                "mean_joint_direction_angle_degrees": round(sum(flexions) / len(flexions), 5),
            }
        thumb_tip = tips["thumb"]
        distances = {
            finger: round(distance(thumb_tip, tips[finger]), 6)
            for finger in ("index", "middle", "ring", "pinky")
        }
        pose[side_label(side)] = {
            "hand_origin_local": (0.0, 0.0, 0.0),
            "fingers": finger_data,
            "tip_positions_local_m": tips,
            "thumb_to_other_fingertip_distances_m": distances,
        }
    return {
        "action": action.name,
        "slot_identifier": getattr(slot, "identifier", None),
        "pose": pose,
    }


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 2:
        raise SystemExit("usage: blender --python script.py -- mannequin.blend output_dir")
    source, output = map(Path, args)
    output.mkdir(parents=True, exist_ok=True)
    source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    bpy.ops.wm.open_mainfile(filepath=str(source))
    arm = find_armature()
    mesh = find_mesh(arm)
    scene = bpy.context.scene
    results = {}
    for action_name in ACTIONS:
        results[action_name] = sample_pose(arm, scene, action_name)
    comparison = {}
    for side in ("left", "right"):
        comparison[side] = {}
        fist = results["Hand - Fist"]["pose"][side]
        spread = results["Hand - Fingers Spread"]["pose"][side]
        for finger in FINGERS:
            a = spread["fingers"][finger]["mean_joint_direction_angle_degrees"]
            b = fist["fingers"][finger]["mean_joint_direction_angle_degrees"]
            comparison[side][finger] = {
                "spread_mean_joint_direction_angle_degrees": a,
                "fist_mean_joint_direction_angle_degrees": b,
                "fist_minus_spread_degrees": round(b - a, 5),
            }
    report = {
        "read_only": True,
        "source_file": source.name,
        "source_sha256": source_sha,
        "blender": bpy.app.version_string,
        "armature": arm.name,
        "skinned_mesh": mesh.name,
        "actions": results,
        "fist_vs_spread": comparison,
        "interpretation_note": (
            "Angles are between consecutive head-to-tail finger-bone direction vectors "
            "in each hand-bone local frame. They are geometric descriptors, not clinical "
            "joint flexion angles. Thumb-to-tip distances are local-space landmarks, not "
            "proof of surface contact."
        ),
    }
    (output / "t712_static_hand_pose_geometry.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T712_STATIC_HAND_POSE_GEOMETRY " + json.dumps(comparison))


if __name__ == "__main__":
    main()
