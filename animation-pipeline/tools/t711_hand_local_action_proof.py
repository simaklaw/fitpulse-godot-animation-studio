#!/usr/bin/env python3
"""Read-only comparison of Golf Stance finger geometry in each hand's local space."""
import hashlib
import json
import math
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t710_action_metrics import split_frame_coordinate, summarize_value_deltas
from t711_local_space_metrics import weighted_displacement_metrics

FINGER_TERMS = ("thumb", "index", "middle", "ring", "pinky", "pinkie", "little")


def is_finger(name):
    low = name.lower()
    return any(term in low for term in FINGER_TERMS)


def side_of(name):
    low = name.lower()
    if low.endswith(".l") or "left" in low:
        return "left"
    if low.endswith(".r") or "right" in low:
        return "right"
    return "unknown"


def find_armature():
    found = [o for o in bpy.data.objects if o.type == "ARMATURE" and o.name == "Adjustable Mannequin"]
    if len(found) != 1:
        raise RuntimeError(f"Expected exactly one Adjustable Mannequin armature, found {len(found)}")
    return found[0]


def find_mesh(arm):
    found = [
        o for o in bpy.data.objects if o.type == "MESH"
        and any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)
    ]
    if not found:
        raise RuntimeError("No skinned mesh attached to Adjustable Mannequin")
    return max(found, key=lambda o: len(o.data.vertices))


def fcurves_for(action):
    rows = []
    slots = list(getattr(action, "slots", []) or [])
    for layer in getattr(action, "layers", []) or []:
        for strip in getattr(layer, "strips", []) or []:
            for slot in slots:
                try:
                    bag = strip.channelbag(slot)
                except Exception:
                    bag = None
                if bag is not None:
                    rows.extend(list(getattr(bag, "fcurves", []) or []))
    if not rows:
        rows = list(getattr(action, "fcurves", []) or [])
    return rows


def bone_from_path(path):
    marker = 'pose.bones["'
    start = path.find(marker)
    if start < 0:
        return None
    start += len(marker)
    end = path.find('"]', start)
    return path[start:end] if end >= 0 else None


def inspect_curves(curves, finger_bones):
    all_pairs = []
    finger_pairs = []
    changed_paths = []
    changed_by_bone = {}
    for curve in curves:
        points = sorted(list(curve.keyframe_points), key=lambda p: p.co.x)
        if len(points) < 2:
            continue
        first, last = points[0], points[-1]
        pair = (float(first.co.y), float(last.co.y))
        all_pairs.append(pair)
        bone = bone_from_path(curve.data_path)
        if bone in finger_bones:
            finger_pairs.append(pair)
        delta = abs(pair[1] - pair[0])
        if delta > 1e-8:
            changed_paths.append({
                "data_path": curve.data_path,
                "bone": bone,
                "array_index": int(curve.array_index),
                "start_value": round(pair[0], 8),
                "end_value": round(pair[1], 8),
                "abs_delta": round(delta, 8),
                "is_finger_channel": bone in finger_bones,
            })
            changed_by_bone.setdefault(bone or "<non-bone>", 0)
            changed_by_bone[bone or "<non-bone>"] += 1
    return {
        "all_channels": summarize_value_deltas(all_pairs),
        "finger_channels": summarize_value_deltas(finger_pairs),
        "changed_channel_paths": changed_paths,
        "changed_channels_by_bone": changed_by_bone,
    }


def set_frame(scene, coordinate):
    frame, subframe = split_frame_coordinate(coordinate)
    scene.frame_set(frame, subframe=subframe)
    bpy.context.view_layer.update()
    return {"frame": frame, "subframe": subframe, "coordinate": round(float(coordinate), 7)}


def sample_local_state(scene, arm, mesh, coordinate, sides, finger_bone_names):
    set_frame(scene, coordinate)
    deps = bpy.context.evaluated_depsgraph_get()
    eval_arm = arm.evaluated_get(deps)
    eval_mesh = mesh.evaluated_get(deps)
    evaluated_mesh = eval_mesh.to_mesh()
    try:
        mesh_world_points = [eval_mesh.matrix_world @ v.co for v in evaluated_mesh.vertices]
    finally:
        eval_mesh.to_mesh_clear()

    states = {}
    for side in sides:
        hand_name = "hand.L" if side == "left" else "hand.R"
        hand_pb = eval_arm.pose.bones.get(hand_name)
        if hand_pb is None:
            raise RuntimeError(f"Hand anchor {hand_name} not found")
        hand_world = eval_arm.matrix_world @ hand_pb.matrix
        hand_inverse = hand_world.inverted_safe()
        local_points = [hand_inverse @ point for point in mesh_world_points]

        finger_rows = {}
        for name in sorted(finger_bone_names):
            if side_of(name) != side:
                continue
            pb = eval_arm.pose.bones.get(name)
            if pb is None:
                continue
            relative = hand_inverse @ (eval_arm.matrix_world @ pb.matrix)
            finger_rows[name] = {
                "head_local": hand_inverse @ (eval_arm.matrix_world @ pb.head),
                "tail_local": hand_inverse @ (eval_arm.matrix_world @ pb.tail),
                "rotation_local": relative.to_3x3().to_quaternion(),
            }
        states[side] = {
            "hand_origin_world": hand_world.translation.copy(),
            "hand_rotation_world": hand_world.to_3x3().to_quaternion(),
            "local_points": local_points,
            "finger_bones": finger_rows,
        }
    return states


def compare_bones(start, end):
    rows = []
    for name in sorted(set(start) & set(end)):
        a, b = start[name], end[name]
        rows.append({
            "bone": name,
            "side": side_of(name),
            "head_local_displacement_m": round((b["head_local"] - a["head_local"]).length, 9),
            "tail_local_displacement_m": round((b["tail_local"] - a["tail_local"]).length, 9),
            "rotation_local_delta_degrees": round(math.degrees(
                a["rotation_local"].rotation_difference(b["rotation_local"]).angle
            ), 7),
        })
    return rows


def compare_groups(mesh, start_points, end_points, finger_bone_names, side):
    rows = []
    for group in mesh.vertex_groups:
        if group.name not in finger_bone_names or side_of(group.name) != side:
            continue
        members = []
        for vertex in mesh.data.vertices:
            weight = next((g.weight for g in vertex.groups if g.group == group.index), 0.0)
            if weight > 0:
                members.append((vertex.index, float(weight)))
        if not members:
            continue
        start = [tuple(start_points[index]) for index, _ in members]
        end = [tuple(end_points[index]) for index, _ in members]
        weights = [weight for _, weight in members]
        metric = weighted_displacement_metrics(start, end, weights)
        rows.append({
            "group": group.name,
            "side": side_of(group.name),
            "weighted_vertices": len(members),
            "mean_local_displacement_m": round(metric["mean_weighted_m"], 9),
            "max_local_displacement_m": round(metric["max_m"], 9),
        })
    return rows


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
    action = bpy.data.actions.get("Standing - Golf Stance")
    if action is None:
        raise RuntimeError("Standing - Golf Stance action not found")
    slots = list(getattr(action, "slots", []) or [])
    if not slots:
        raise RuntimeError("Standing - Golf Stance has no Action Slot")
    chosen = slots[0]
    for slot in slots:
        if getattr(slot, "target_id_type", None) in ("OBJECT", "ARMATURE"):
            chosen = slot
            break
    arm.animation_data_create()
    arm.animation_data.action = None
    arm.animation_data.action = action
    arm.animation_data.action_slot = chosen

    curves = fcurves_for(action)
    finger_bones = {b.name for b in arm.data.bones if is_finger(b.name)}
    curve_info = inspect_curves(curves, finger_bones)
    key_frames = sorted({
        round(float(point.co.x), 7)
        for curve in curves for point in curve.keyframe_points
    })
    if len(key_frames) < 2:
        raise RuntimeError(f"Expected at least two unique keyframes, found {key_frames}")
    start_frame, end_frame = key_frames[0], key_frames[-1]

    sides = ("left", "right")
    scene = bpy.context.scene
    start = sample_local_state(scene, arm, mesh, start_frame, sides, finger_bones)
    end = sample_local_state(scene, arm, mesh, end_frame, sides, finger_bones)

    bone_rows = []
    group_rows = []
    hand_global_rows = []
    for side in sides:
        bone_rows.extend(compare_bones(start[side]["finger_bones"], end[side]["finger_bones"]))
        group_rows.extend(compare_groups(
            mesh, start[side]["local_points"], end[side]["local_points"], finger_bones, side
        ))
        hand_global_rows.append({
            "side": side,
            "hand_origin_world_displacement_m": round((
                end[side]["hand_origin_world"] - start[side]["hand_origin_world"]
            ).length, 8),
            "hand_global_rotation_delta_degrees": round(math.degrees(
                start[side]["hand_rotation_world"].rotation_difference(
                    end[side]["hand_rotation_world"]
                ).angle
            ), 7),
        })

    fps = float(scene.render.fps) / max(float(scene.render.fps_base), 1e-9)
    report = {
        "read_only": True,
        "source_file": source.name,
        "source_sha256": source_sha,
        "blender": bpy.app.version_string,
        "armature": arm.name,
        "mesh": mesh.name,
        "action": action.name,
        "action_slot_identifier": getattr(chosen, "identifier", None),
        "key_frames": key_frames,
        "frame_span": round(end_frame - start_frame, 7),
        "scene_fps": fps,
        "duration_seconds": round((end_frame - start_frame) / fps, 8),
        "finger_bone_count": len(finger_bones),
        "curve_values": curve_info,
        "hand_global_motion": hand_global_rows,
        "finger_bones_in_hand_local_space": bone_rows,
        "finger_bones_with_local_shape_change": sum(
            r["head_local_displacement_m"] > 1e-5
            or r["tail_local_displacement_m"] > 1e-5
            or r["rotation_local_delta_degrees"] > 0.05
            for r in bone_rows
        ),
        "finger_groups_in_hand_local_space": group_rows,
        "finger_groups_with_local_mesh_change": sum(
            r["mean_local_displacement_m"] > 1e-5 for r in group_rows
        ),
        "shape_change_thresholds": {
            "bone_position_m": 1e-5,
            "bone_rotation_degrees": 0.05,
            "weighted_mesh_mean_m": 1e-5,
        },
        "interpretation_note": (
            "Global hand motion is reported separately. Finger shape change is measured "
            "after transforming bone and weighted mesh positions into the corresponding "
            "hand-bone local coordinate system, removing whole-hand translation/rotation."
        ),
    }
    (output / "t711_hand_local_action_proof.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T711_HAND_LOCAL_ACTION_PROOF " + json.dumps({
        "action": action.name,
        "finger_curve_changes": curve_info["finger_channels"]["changed_count"],
        "changed_nonfinger_channels": sum(
            1 for row in curve_info["changed_channel_paths"] if not row["is_finger_channel"]
        ),
        "hand_global_motion": hand_global_rows,
        "finger_bones_with_local_shape_change": report["finger_bones_with_local_shape_change"],
        "finger_groups_with_local_mesh_change": report["finger_groups_with_local_mesh_change"],
    }))


if __name__ == "__main__":
    main()
