#!/usr/bin/env python3
"""Read-only comparison of evaluated wrist geometry with Solidify disabled/enabled."""
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import bpy
from mathutils import Vector

SIDES = ("L", "R")
LONGITUDINAL_MIN_M = -0.020
LONGITUDINAL_MAX_M = 0.020
MAX_RADIAL_M = 0.030


def find_scene_objects():
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE" and o.name == "Adjustable Mannequin"]
    if len(arms) != 1:
        raise RuntimeError(f"Expected one Adjustable Mannequin armature, found {len(arms)}")
    arm = arms[0]
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and
              any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)]
    if not meshes:
        raise RuntimeError("No skinned mesh attached to armature")
    obj = max(meshes, key=lambda o: len(o.data.vertices))
    solidifiers = [m for m in obj.modifiers if m.type == "SOLIDIFY"]
    if len(solidifiers) != 1:
        raise RuntimeError(f"Expected exactly one Solidify modifier, got {len(solidifiers)}")
    return arm, obj, solidifiers[0]


def evaluated_snapshot(obj):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    evaluated = obj.evaluated_get(depsgraph)
    temp = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph)
    try:
        matrix = evaluated.matrix_world.copy()
        rows = []
        for poly in temp.polygons:
            center_local = sum((temp.vertices[i].co for i in poly.vertices), Vector()) / len(poly.vertices)
            center_world = matrix @ center_local
            rows.append({
                "center_world": center_world,
                "material_index": int(poly.material_index),
                "area_local": float(poly.area),
                "vertex_count": len(poly.vertices),
            })
        return {
            "vertex_count": len(temp.vertices),
            "edge_count": len(temp.edges),
            "face_count": len(temp.polygons),
            "rows": rows,
        }
    finally:
        evaluated.to_mesh_clear()


def summarize_snapshot(snapshot, arm):
    overall_material_faces = Counter()
    overall_material_area = defaultdict(float)
    for row in snapshot["rows"]:
        idx = row["material_index"]
        overall_material_faces[idx] += 1
        overall_material_area[idx] += row["area_local"]

    sides = {}
    for side in SIDES:
        fore = arm.pose.bones.get(f"forearm.{side}")
        hand = arm.pose.bones.get(f"hand.{side}")
        if fore is None or hand is None:
            raise RuntimeError(f"Missing forearm/hand bones for {side}")
        fore_head = arm.matrix_world @ fore.head
        fore_tail = arm.matrix_world @ fore.tail
        hand_head = arm.matrix_world @ hand.head
        joint = (fore_tail + hand_head) * 0.5
        axis = (fore_tail - fore_head).normalized()

        local_faces = Counter()
        local_area = defaultdict(float)
        radial_by_material = defaultdict(list)
        for row in snapshot["rows"]:
            offset = row["center_world"] - joint
            longitudinal = float(offset.dot(axis))
            radial = float((offset - axis * longitudinal).length)
            if LONGITUDINAL_MIN_M <= longitudinal < LONGITUDINAL_MAX_M and radial <= MAX_RADIAL_M:
                idx = row["material_index"]
                local_faces[idx] += 1
                local_area[idx] += row["area_local"]
                radial_by_material[idx].append(radial)

        sides[side] = {
            "joint_world_m": [round(float(x), 6) for x in joint],
            "sample_region": {
                "longitudinal_m": [LONGITUDINAL_MIN_M, LONGITUDINAL_MAX_M],
                "max_radial_m": MAX_RADIAL_M,
            },
            "face_count_by_material_index": {str(k): int(v) for k, v in sorted(local_faces.items())},
            "face_area_local_m2_by_material_index": {str(k): round(float(v), 8) for k, v in sorted(local_area.items())},
            "radial_centroid_range_m_by_material_index": {
                str(k): [round(min(v), 6), round(max(v), 6)]
                for k, v in sorted(radial_by_material.items()) if v
            },
            "sampled_face_count": int(sum(local_faces.values())),
        }

    return {
        "vertex_count": snapshot["vertex_count"],
        "edge_count": snapshot["edge_count"],
        "face_count": snapshot["face_count"],
        "face_count_by_material_index": {str(k): int(v) for k, v in sorted(overall_material_faces.items())},
        "face_area_local_m2_by_material_index": {str(k): round(float(v), 8) for k, v in sorted(overall_material_area.items())},
        "wrists": sides,
    }


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 2:
        raise SystemExit("usage: blender --python script.py -- mannequin.blend output_dir")
    source, output = map(Path, args)
    output.mkdir(parents=True, exist_ok=True)
    source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    bpy.ops.wm.open_mainfile(filepath=str(source))
    arm, obj, solidify = find_scene_objects()

    original_viewport = bool(solidify.show_viewport)
    original_render = bool(solidify.show_render)
    try:
        solidify.show_viewport = False
        bpy.context.view_layer.update()
        disabled = summarize_snapshot(evaluated_snapshot(obj), arm)

        solidify.show_viewport = True
        bpy.context.view_layer.update()
        enabled = summarize_snapshot(evaluated_snapshot(obj), arm)
    finally:
        solidify.show_viewport = original_viewport
        solidify.show_render = original_render
        bpy.context.view_layer.update()

    report = {
        "read_only": True,
        "source_file": source.name,
        "source_sha256": source_sha,
        "blender": bpy.app.version_string,
        "armature": arm.name,
        "mesh": obj.name,
        "solidify_modifier": solidify.name,
        "original_modifier_flags_restored_in_memory": {
            "show_viewport": original_viewport,
            "show_render": original_render,
        },
        "material_slots": [
            {"index": i, "name": slot.material.name if slot.material else None}
            for i, slot in enumerate(obj.material_slots)
        ],
        "solidify_disabled": disabled,
        "solidify_enabled_in_memory": enabled,
        "limitations": [
            "The evaluated modifier was toggled only in memory; the source blend was never saved.",
            "Wrist sampling uses face centroids inside a cylinder around the forearm/hand joint, not a watertight surface intersection.",
            "Material index 1 counts identify assigned faces but do not by themselves establish the visible appearance of the shader.",
            "This is geometric evaluation, not a final camera render or proof of the perceived cuff.",
            "No geometry, weights, actions, poses, normals, materials, or source settings were edited."
        ],
    }
    target = output / "t725_solidify_wrist_geometry_comparison.json"
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T725_SOLIDIFY_WRIST_COMPARISON " + json.dumps({
        "disabled_faces": disabled["face_count"],
        "enabled_faces": enabled["face_count"],
        "disabled_wrist_L": disabled["wrists"]["L"],
        "enabled_wrist_L": enabled["wrists"]["L"],
        "disabled_wrist_R": disabled["wrists"]["R"],
        "enabled_wrist_R": enabled["wrists"]["R"],
    }))


if __name__ == "__main__":
    main()
