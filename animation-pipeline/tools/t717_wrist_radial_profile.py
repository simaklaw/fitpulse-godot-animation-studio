#!/usr/bin/env python3
"""Read-only robust radial profile of the wrist/palm transition."""
import hashlib
import json
import sys
from pathlib import Path
import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t717_wrist_profile_metrics import profile_summary

SIDES = ("L", "R")
ACTIONS = (None, "Hand - Fingers Spread", "Hand - Fist")
START_M, END_M, BIN_M = -0.025, 0.015, 0.0025
FINGER_WEIGHT_MAX = 0.10


def find_rig():
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE" and o.name == "Adjustable Mannequin"]
    if len(arms) != 1:
        raise RuntimeError(f"Expected one Adjustable Mannequin armature, found {len(arms)}")
    arm = arms[0]
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and
              any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)]
    if not meshes:
        raise RuntimeError("No skinned mesh attached to armature")
    return arm, max(meshes, key=lambda o: len(o.data.vertices))


def activate_action(arm, name):
    arm.animation_data_create()
    arm.animation_data.action = None
    if name:
        action = bpy.data.actions.get(name)
        slots = list(getattr(action, "slots", []) or []) if action else []
        if not slots:
            raise RuntimeError(f"Missing action or slots: {name}")
        slot = next((s for s in slots if getattr(s, "target_id_type", None) in ("OBJECT", "ARMATURE")), slots[0])
        arm.animation_data.action = action
        arm.animation_data.action_slot = slot
    bpy.context.scene.frame_set(0)
    bpy.context.view_layer.update()


def group_weights(mesh, names):
    indices = [g.index for n in names if (g := mesh.vertex_groups.get(n)) is not None]
    result = []
    for vertex in mesh.data.vertices:
        memberships = {a.group: float(a.weight) for a in vertex.groups}
        result.append(sum(memberships.get(i, 0.0) for i in indices))
    return result


def evaluated_vertices(mesh):
    obj = mesh.evaluated_get(bpy.context.evaluated_depsgraph_get())
    temp = obj.to_mesh()
    try:
        matrix = obj.matrix_world.copy()
        return [matrix @ v.co for v in temp.vertices]
    finally:
        obj.to_mesh_clear()


def profile_side(arm, mesh, side):
    fore = arm.pose.bones.get(f"forearm.{side}")
    hand = arm.pose.bones.get(f"hand.{side}")
    if fore is None or hand is None:
        raise RuntimeError(f"Missing forearm/hand bones for {side}")
    matrix = arm.matrix_world
    head, tail, hand_head = matrix @ fore.head, matrix @ fore.tail, matrix @ hand.head
    joint = (tail + hand_head) * 0.5
    axis = (tail - head).normalized()
    finger_names = [f"thumb.{i:02d}.{side}" for i in (1, 2, 3)]
    for digit in ("index", "middle", "ring", "pinky"):
        finger_names += [f"f_{digit}.{i:02d}.{side}" for i in (1, 2, 3)]
    finger_weights = group_weights(mesh, finger_names)
    points = evaluated_vertices(mesh)
    bins = {}
    excluded = 0
    for i, point in enumerate(points):
        offset = point - joint
        longitudinal = float(offset.dot(axis))
        if longitudinal < START_M or longitudinal >= END_M:
            continue
        if finger_weights[i] >= FINGER_WEIGHT_MAX:
            excluded += 1
            continue
        radial = float((offset - axis * longitudinal).length)
        index = int((longitudinal - START_M) / BIN_M)
        bins.setdefault(index, []).append(radial)
    rows = []
    total = 0
    for index in range(int((END_M - START_M) / BIN_M)):
        values = bins.get(index, [])
        total += len(values)
        rows.append({
            "longitudinal_range_m": [round(START_M + index * BIN_M, 6), round(START_M + (index + 1) * BIN_M, 6)],
            "radial_profile_m": profile_summary(values)
        })
    return {
        "joint_world_m": [round(float(x), 6) for x in joint],
        "forearm_tail_to_hand_head_mm": round((tail - hand_head).length * 1000, 3),
        "finger_weight_excluded_vertex_count": excluded,
        "profile_vertex_count": total,
        "bins": rows
    }


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 2:
        raise SystemExit("usage: blender --python script.py -- mannequin.blend output_dir")
    source, output = map(Path, args)
    output.mkdir(parents=True, exist_ok=True)
    source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    bpy.ops.wm.open_mainfile(filepath=str(source))
    arm, mesh = find_rig()
    actions = {}
    for action in ACTIONS:
        activate_action(arm, action)
        label = action or "rest_no_action"
        actions[label] = {side: profile_side(arm, mesh, side) for side in SIDES}
    report = {
        "read_only": True, "source_file": source.name, "source_sha256": source_sha,
        "blender": bpy.app.version_string, "armature": arm.name, "mesh": mesh.name,
        "profile": {"start_m": START_M, "end_m": END_M, "bin_width_m": BIN_M,
                    "max_finger_group_weight": FINGER_WEIGHT_MAX},
        "actions": actions,
        "limitations": [
            "Profiles use mesh-vertex radial percentiles, not a fitted closed cross-section.",
            "Vertices with summed finger-group weight >= 0.10 are excluded; palm vertices can still influence the distal bins.",
            "Percentiles depend on mesh tessellation density and are comparative descriptors, not anatomical dimensions.",
            "No topology, normals, weights, poses, or source assets are modified."
        ]
    }
    target = output / "t717_wrist_radial_profile.json"
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T717_WRIST_PROFILE " + json.dumps({"output": str(target), "actions": list(actions)}))


if __name__ == "__main__":
    main()
