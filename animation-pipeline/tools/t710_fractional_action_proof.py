#!/usr/bin/env python3
"""Read-only endpoint evaluation of the fractional Standing - Golf Stance action."""
import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t710_action_metrics import split_frame_coordinate, summarize_value_deltas

TERMS = ("thumb", "index", "middle", "ring", "pinky", "pinkie", "little")


def is_finger(name):
    low = name.lower()
    return any(term in low for term in TERMS)


def side_of(name):
    low = name.lower()
    if low.endswith(".l") or "left" in low:
        return "left"
    if low.endswith(".r") or "right" in low:
        return "right"
    return "unknown"


def find_armature():
    matches = [o for o in bpy.data.objects if o.type == "ARMATURE" and o.name == "Adjustable Mannequin"]
    if len(matches) != 1:
        raise RuntimeError("Expected exactly one Adjustable Mannequin armature")
    return matches[0]


def find_mesh(arm):
    rows = [o for o in bpy.data.objects if o.type == "MESH" and
            any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)]
    if not rows:
        raise RuntimeError("No skinned mesh attached to Adjustable Mannequin")
    return max(rows, key=lambda o: len(o.data.vertices))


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


def set_frame(scene, coordinate):
    frame, subframe = split_frame_coordinate(coordinate)
    scene.frame_set(frame, subframe=subframe)
    bpy.context.view_layer.update()
    return {"frame": frame, "subframe": subframe, "coordinate": round(float(coordinate), 7)}


def evaluated_vertices(mesh):
    deps = bpy.context.evaluated_depsgraph_get()
    obj = mesh.evaluated_get(deps)
    evaluated = obj.to_mesh()
    try:
        return [obj.matrix_world @ v.co for v in evaluated.vertices]
    finally:
        obj.to_mesh_clear()


def group_delta_rows(mesh, start, end):
    if len(start) != len(end):
        raise RuntimeError("Evaluated mesh vertex count changed between endpoints")
    rows = []
    for group in mesh.vertex_groups:
        if not is_finger(group.name):
            continue
        members = []
        for vertex in mesh.data.vertices:
            weight = next((g.weight for g in vertex.groups if g.group == group.index), 0.0)
            if weight > 0:
                members.append((vertex.index, weight))
        if not members:
            continue
        total = sum(w for _, w in members)
        distances = [(end[i] - start[i]).length for i, _ in members]
        weighted_mean = sum(d * w for d, (_, w) in zip(distances, members)) / max(total, 1e-12)
        rows.append({
            "group": group.name,
            "side": side_of(group.name),
            "weighted_vertices": len(members),
            "mean_displacement_m": round(weighted_mean, 8),
            "max_displacement_m": round(max(distances, default=0.0), 8),
        })
    return rows


def pose_snapshot(arm, bone_names):
    deps = bpy.context.evaluated_depsgraph_get()
    obj = arm.evaluated_get(deps)
    rows = {}
    for name in bone_names:
        pb = obj.pose.bones.get(name)
        if pb is not None:
            rows[name] = {
                "head": obj.matrix_world @ pb.head,
                "tail": obj.matrix_world @ pb.tail,
                "rotation": pb.matrix.to_3x3().to_quaternion(),
            }
    return rows


def pose_delta_rows(start, end):
    rows = []
    for name in sorted(set(start) & set(end)):
        a, b = start[name], end[name]
        rows.append({
            "bone": name,
            "side": side_of(name),
            "head_displacement_m": round((b["head"] - a["head"]).length, 8),
            "tail_displacement_m": round((b["tail"] - a["tail"]).length, 8),
            "rotation_delta_degrees": round(math.degrees(a["rotation"].rotation_difference(b["rotation"]).angle), 6),
        })
    return rows


def render_endpoint(mesh, arm, scene, coordinate, side, output, label):
    set_frame(scene, coordinate)
    finger_bones = [pb for pb in arm.pose.bones if is_finger(pb.name) and side_of(pb.name) == side]
    hand = arm.pose.bones.get("hand.L" if side == "left" else "hand.R")
    points = []
    if hand is not None:
        points.extend((arm.matrix_world @ hand.head, arm.matrix_world @ hand.tail))
    for pb in finger_bones:
        points.extend((arm.matrix_world @ pb.head, arm.matrix_world @ pb.tail))
    if len(points) < 4:
        raise RuntimeError(f"Insufficient {side} hand landmarks")
    center = sum(points, Vector()) / len(points)
    extent = max(max((p - center).length for p in points), 0.025)

    camera_data = bpy.data.cameras.new("T710_camera")
    camera = bpy.data.objects.new("T710_camera", camera_data)
    scene.collection.objects.link(camera)
    direction = Vector((2.4, -3.2, 1.8)).normalized()
    camera.location = center + direction * extent * 4.2
    camera.rotation_euler = (center - camera.location).to_track_quat("-Z", "Y").to_euler()
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = extent * 4.8
    camera_data.clip_start = 0.001
    camera_data.clip_end = max(extent * 100.0, 10.0)

    light_data = bpy.data.lights.new("T710_light", "AREA")
    light = bpy.data.objects.new("T710_light", light_data)
    scene.collection.objects.link(light)
    light.location = center + direction * extent * 3.5 + Vector((0, 0, extent * 1.5))
    light.rotation_euler = (center - light.location).to_track_quat("-Z", "Y").to_euler()
    light_data.energy = 12.0
    light_data.shape = "DISK"
    light_data.size = extent * 2.0

    previous = {
        "camera": scene.camera,
        "engine": scene.render.engine,
        "resolution": (scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage),
        "filepath": scene.render.filepath,
        "hidden": {o.name: o.hide_render for o in bpy.data.objects},
        "override": bpy.context.view_layer.material_override,
    }
    neutral = bpy.data.materials.new("T710_Neutral_Matte")
    neutral.diffuse_color = (0.38, 0.42, 0.46, 1.0)
    neutral.use_nodes = True
    bsdf = neutral.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (0.38, 0.42, 0.46, 1.0)
        bsdf.inputs["Roughness"].default_value = 0.78
        bsdf.inputs["Metallic"].default_value = 0.0
    try:
        for obj in bpy.data.objects:
            obj.hide_render = obj not in (mesh, arm, camera, light)
        scene.camera = camera
        available_engines = set(
            item.identifier
            for item in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items
        )
        if "BLENDER_EEVEE_NEXT" in available_engines:
            scene.render.engine = "BLENDER_EEVEE_NEXT"
        elif "BLENDER_EEVEE" in available_engines:
            scene.render.engine = "BLENDER_EEVEE"
        elif "BLENDER_WORKBENCH" in available_engines:
            scene.render.engine = "BLENDER_WORKBENCH"
        else:
            raise RuntimeError(f"No supported diagnostic render engine found: {sorted(available_engines)}")
        scene.render.resolution_x = 900
        scene.render.resolution_y = 700
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = "PNG"
        scene.render.filepath = str(output / f"golf_stance_{side}_{label}.png")
        bpy.context.view_layer.material_override = neutral
        bpy.ops.render.render(write_still=True)
        return scene.render.filepath
    finally:
        bpy.context.view_layer.material_override = previous["override"]
        scene.camera = previous["camera"]
        scene.render.engine = previous["engine"]
        scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = previous["resolution"]
        scene.render.filepath = previous["filepath"]
        for obj in bpy.data.objects:
            if obj.name in previous["hidden"]:
                obj.hide_render = previous["hidden"][obj.name]
        bpy.data.objects.remove(camera, do_unlink=True)
        bpy.data.objects.remove(light, do_unlink=True)
        bpy.data.cameras.remove(camera_data)
        bpy.data.lights.remove(light_data)
        bpy.data.materials.remove(neutral, do_unlink=True)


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
    curve_pairs = []
    finger_pairs = []
    per_bone = {}
    key_frames = set()
    for curve in curves:
        points = sorted(list(curve.keyframe_points), key=lambda p: p.co.x)
        for p in points:
            key_frames.add(round(float(p.co.x), 7))
        if len(points) < 2:
            continue
        pair = (float(points[0].co.y), float(points[-1].co.y))
        curve_pairs.append(pair)
        bone = bone_from_path(curve.data_path)
        if bone in finger_bones:
            finger_pairs.append(pair)
            per_bone.setdefault(bone, []).append(pair)
    key_frames = sorted(key_frames)
    if len(key_frames) < 2:
        raise RuntimeError(f"Expected at least two unique keyframes, found {key_frames}")
    start_frame, end_frame = key_frames[0], key_frames[-1]

    scene = bpy.context.scene
    set_frame(scene, start_frame)
    start_vertices = evaluated_vertices(mesh)
    start_pose = pose_snapshot(arm, finger_bones)
    set_frame(scene, end_frame)
    end_vertices = evaluated_vertices(mesh)
    end_pose = pose_snapshot(arm, finger_bones)

    bone_rows = pose_delta_rows(start_pose, end_pose)
    group_rows = group_delta_rows(mesh, start_vertices, end_vertices)
    channel_stats = {
        "all_channels": summarize_value_deltas(curve_pairs),
        "finger_channels": summarize_value_deltas(finger_pairs),
        "finger_channels_by_bone": {
            name: summarize_value_deltas(pairs) for name, pairs in sorted(per_bone.items())
        },
    }

    renders = {}
    for side in ("left", "right"):
        renders[side] = {
            "start": render_endpoint(mesh, arm, scene, start_frame, side, output, "start"),
            "end": render_endpoint(mesh, arm, scene, end_frame, side, output, "end"),
        }

    fps = float(scene.render.fps) / max(float(scene.render.fps_base), 1e-9)
    report = {
        "read_only": True,
        "source_file": source.name,
        "source_sha256": source_sha,
        "blender": bpy.app.version_string,
        "armature": arm.name,
        "mesh": mesh.name,
        "action": action.name,
        "action_slot": {
            "identifier": getattr(chosen, "identifier", None),
            "name": getattr(chosen, "name_display", None),
            "target_id_type": str(getattr(chosen, "target_id_type", None)),
        },
        "key_frames": key_frames,
        "frame_span": round(end_frame - start_frame, 7),
        "scene_fps": fps,
        "duration_seconds": round((end_frame - start_frame) / fps, 8),
        "curve_count": len(curves),
        "finger_bone_count": len(finger_bones),
        "channel_value_deltas": channel_stats,
        "finger_bone_pose_deltas": bone_rows,
        "finger_bones_with_pose_change": sum(
            r["head_displacement_m"] > 1e-7 or r["tail_displacement_m"] > 1e-7 or r["rotation_delta_degrees"] > 1e-5
            for r in bone_rows
        ),
        "finger_group_mesh_displacements": group_rows,
        "finger_groups_with_mesh_change": sum(r["mean_displacement_m"] > 1e-7 for r in group_rows),
        "renders": renders,
        "warning": "Endpoint deltas are diagnostic only. This fractional-frame range is not presumed to be a usable production clip.",
    }
    (output / "t710_fractional_action_proof.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T710_FRACTIONAL_ACTION_PROOF " + json.dumps({
        "action": action.name,
        "frame_span": report["frame_span"],
        "duration_seconds": report["duration_seconds"],
        "changed_finger_channels": channel_stats["finger_channels"]["changed_count"],
        "finger_bones_with_pose_change": report["finger_bones_with_pose_change"],
        "finger_groups_with_mesh_change": report["finger_groups_with_mesh_change"],
    }))
    if not channel_stats["finger_channels"]["changed_count"]:
        print("T7.10 note: no changing finger channel values found between action endpoints.")


if __name__ == "__main__":
    main()
