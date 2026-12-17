#!/usr/bin/env python3
"""Experimental finger-rig proof on a disposable copy of the Meshy GLB.

The imported production GLB is treated as read-only. The script duplicates the
armature and mesh objects, adds 30 approximate finger bones only to the copied
armature, rebuilds automatic weights only on copied meshes, and renders review
images. It never writes to the input GLB or any production asset.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from meshy_hand_rig_math import build_digit_chains, derive_hand_landmarks

HAND_NAMES = ("LeftHand", "RightHand")
FINGER_NAMES = ("Thumb", "Index", "Middle", "Ring", "Little")
SEGMENT_NAMES = ("1", "2", "3")


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--glb", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--render-size", type=int, default=1280)
    return parser.parse_args(argv)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def vec_tuple(value: Vector) -> tuple[float, float, float]:
    return (float(value.x), float(value.y), float(value.z))


def mesh_geometry_sha256(mesh):
    digest = hashlib.sha256()
    for vertex in mesh.vertices:
        digest.update(struct.pack("<3f", float(vertex.co.x), float(vertex.co.y), float(vertex.co.z)))
    for polygon in mesh.polygons:
        digest.update(struct.pack("<I", len(polygon.vertices)))
        for index in polygon.vertices:
            digest.update(struct.pack("<I", int(index)))
    return digest.hexdigest()


def snapshot_source(rig, meshes):
    return {
        "armature_name": rig.name,
        "bone_names": [bone.name for bone in rig.data.bones],
        "bone_count": len(rig.data.bones),
        "meshes": [
            {
                "name": obj.name,
                "vertices": len(obj.data.vertices),
                "polygons": len(obj.data.polygons),
                "geometry_sha256": mesh_geometry_sha256(obj.data),
                "vertex_groups": [group.name for group in obj.vertex_groups],
                "world_matrix": [[round(float(v), 9) for v in row] for row in obj.matrix_world],
            }
            for obj in meshes
        ],
    }


def find_rig_and_meshes():
    armatures = [obj for obj in bpy.context.scene.objects if obj.type == "ARMATURE"]
    candidates = [obj for obj in armatures if all(name in obj.data.bones for name in HAND_NAMES)]
    if len(candidates) != 1:
        raise RuntimeError(f"Expected exactly one armature with {HAND_NAMES}; found {len(candidates)}")
    rig = candidates[0]
    meshes = [
        obj for obj in bpy.context.scene.objects
        if obj.type == "MESH" and (
            any(mod.type == "ARMATURE" and mod.object == rig for mod in obj.modifiers)
            or obj.parent == rig
        )
    ]
    if not meshes:
        raise RuntimeError("No mesh objects are attached to the detected Meshy armature")
    return rig, meshes


def hand_weight_points(meshes, group_name, rig):
    result = []
    rig_inverse = rig.matrix_world.inverted()
    for obj in meshes:
        group = obj.vertex_groups.get(group_name)
        if group is None:
            continue
        for vertex in obj.data.vertices:
            for assignment in vertex.groups:
                if assignment.group == group.index and assignment.weight >= 0.12:
                    world = obj.matrix_world @ vertex.co
                    result.append(rig_inverse @ world)
                    break
    return result


def clone_rig_and_meshes(rig, meshes):
    rig_copy = rig.copy()
    rig_copy.data = rig.data.copy()
    rig_copy.name = "SANDBOX_" + rig.name
    rig_copy.data.name = "SANDBOX_" + rig.data.name
    bpy.context.collection.objects.link(rig_copy)
    if rig_copy.animation_data:
        rig_copy.animation_data_clear()

    mesh_copies = []
    for obj in meshes:
        world = obj.matrix_world.copy()
        duplicate = obj.copy()
        duplicate.data = obj.data.copy()
        duplicate.name = "SANDBOX_" + obj.name
        duplicate.data.name = "SANDBOX_" + obj.data.name
        bpy.context.collection.objects.link(duplicate)
        duplicate.parent = None
        duplicate.matrix_world = world
        duplicate.hide_render = False
        duplicate.hide_viewport = False
        for modifier in list(duplicate.modifiers):
            if modifier.type == "ARMATURE":
                duplicate.modifiers.remove(modifier)
        mesh_copies.append(duplicate)
    return rig_copy, mesh_copies


def add_finger_bones(source_rig, rig_copy, source_meshes):
    bpy.ops.object.select_all(action="DESELECT")
    rig_copy.select_set(True)
    bpy.context.view_layer.objects.active = rig_copy
    bpy.ops.object.mode_set(mode="EDIT")
    data = rig_copy.data
    existing = set(data.bones.keys())
    expected_new = {
        f"{side}Hand{digit}{segment}"
        for side in ("Left", "Right")
        for digit in FINGER_NAMES
        for segment in SEGMENT_NAMES
    }
    collisions = sorted(existing & expected_new)
    if collisions:
        raise RuntimeError(f"Finger bone name collisions in source armature: {collisions[:8]}")

    edit = data.edit_bones
    hips = edit.get("Hips")
    head = edit.get("Head")
    if hips is None or head is None:
        raise RuntimeError("Expected Hips and Head bones to derive the anatomical up axis")
    body_up = (head.head - hips.head).normalized()
    if body_up.length < 0.99:
        raise RuntimeError("Could not derive a stable body-up direction")

    placement_report = {}
    for side in ("Left", "Right"):
        hand = edit.get(side + "Hand")
        forearm = edit.get(side + "ForeArm")
        if hand is None or forearm is None:
            raise RuntimeError(f"Missing {side}Hand or {side}ForeArm bone")
        points = hand_weight_points(source_meshes, side + "Hand", source_rig)
        if len(points) < 8:
            raise RuntimeError(f"{side}Hand has only {len(points)} hand-weighted vertices; cannot place finger bones")

        forearm_axis = (forearm.tail - forearm.head)
        if forearm_axis.length < 1e-5:
            raise RuntimeError(f"{side}ForeArm has a degenerate axis")

        landmarks = derive_hand_landmarks(
            [vec_tuple(point) for point in points],
            vec_tuple(forearm.tail),
            vec_tuple(forearm_axis),
            vec_tuple(body_up),
        )
        chains = build_digit_chains(
            landmarks["synthetic_hand_head"],
            landmarks["synthetic_hand_tail"],
            vec_tuple(body_up),
            landmarks["hand_width"],
        )

        for digit in FINGER_NAMES:
            points_for_digit = chains["digits"][digit]["points"]
            parent = hand
            for index in range(3):
                bone_name = f"{side}Hand{digit}{index + 1}"
                bone = edit.new(bone_name)
                bone.head = Vector(points_for_digit[index])
                bone.tail = Vector(points_for_digit[index + 1])
                if (bone.tail - bone.head).length < 1e-5:
                    raise RuntimeError(f"Degenerate generated bone: {bone_name}")
                bone.parent = parent
                bone.use_connect = index > 0
                try:
                    bone.align_roll(body_up)
                except Exception:
                    pass
                parent = bone

        bounds = {
            axis: {
                "min": min(float(point[i]) for point in points),
                "max": max(float(point[i]) for point in points),
            }
            for i, axis in enumerate(("x", "y", "z"))
        }
        original_hand_length = float((hand.tail - hand.head).length)
        placement_report[side] = {
            **landmarks,
            "source_hand_vertex_count": len(points),
            "source_hand_bone_length": original_hand_length,
            "forearm_bone_length": float(forearm_axis.length),
            "original_hand_bone_to_mesh_span_ratio": round(
                original_hand_length / max(landmarks["hand_span"], 1e-8), 3
            ),
            "hand_weighted_vertex_bounds_armature_local": bounds,
            "finger_bones_created": 15,
        }

    bpy.ops.object.mode_set(mode="OBJECT")
    return placement_report

def bind_duplicate_with_auto_weights(rig_copy, mesh_copies):
    results = []
    for obj in mesh_copies:
        # Only the disposable duplicate is cleared. Source mesh groups are untouched.
        for group in list(obj.vertex_groups):
            obj.vertex_groups.remove(group)
        obj.parent = None
        for modifier in list(obj.modifiers):
            if modifier.type == "ARMATURE":
                obj.modifiers.remove(modifier)
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        rig_copy.select_set(True)
        bpy.context.view_layer.objects.active = rig_copy
        result = bpy.ops.object.parent_set(type="ARMATURE_AUTO")
        if "FINISHED" not in result:
            raise RuntimeError(f"Automatic weights did not finish for {obj.name}: {result}")
        armature_modifiers = [m for m in obj.modifiers if m.type == "ARMATURE" and m.object == rig_copy]
        if not armature_modifiers:
            raise RuntimeError(f"Automatic weights did not create an armature modifier for {obj.name}")
        results.append({
            "mesh": obj.name,
            "armature_modifier_count": len(armature_modifiers),
            "vertex_groups": len(obj.vertex_groups),
        })
    return results


def finger_weight_summary(mesh_copies):
    summary = {}
    for side in ("Left", "Right"):
        side_summary = {}
        for digit in FINGER_NAMES:
            for segment in SEGMENT_NAMES:
                name = f"{side}Hand{digit}{segment}"
                total = 0.0
                weighted_vertices = 0
                for obj in mesh_copies:
                    group = obj.vertex_groups.get(name)
                    if group is None:
                        continue
                    for vertex in obj.data.vertices:
                        for assignment in vertex.groups:
                            if assignment.group == group.index and assignment.weight > 1e-5:
                                total += float(assignment.weight)
                                weighted_vertices += 1
                                break
                side_summary[name] = {
                    "weighted_vertex_count": weighted_vertices,
                    "weight_sum": round(total, 6),
                }
        summary[side] = side_summary
    return summary


def pose_fingers_for_review(rig_copy):
    """Apply a diagnostic curl on the duplicate only; never export this pose."""
    for side in ("Left", "Right"):
        for digit in FINGER_NAMES:
            for segment, angle in zip(SEGMENT_NAMES, (0.50, 0.58, 0.42)):
                bone = rig_copy.pose.bones.get(f"{side}Hand{digit}{segment}")
                if bone is None:
                    raise RuntimeError(f"Generated pose bone missing: {side}Hand{digit}{segment}")
                bone.rotation_mode = "XYZ"
                bone.rotation_euler.x = angle


def world_bounds(meshes):
    points = [obj.matrix_world @ Vector(corner) for obj in meshes for corner in obj.bound_box]
    if not points:
        raise RuntimeError("Cannot render: mesh bounds are empty")
    minimum = Vector((min(p.x for p in points), min(p.y for p in points), min(p.z for p in points)))
    maximum = Vector((max(p.x for p in points), max(p.y for p in points), max(p.z for p in points)))
    return minimum, maximum, points


def look_at(obj, target):
    direction = target - obj.location
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def add_area_light(name, location, target, energy, size):
    light_data = bpy.data.lights.new(name, type="AREA")
    light_data.energy = energy
    light_data.shape = "DISK"
    light_data.size = size
    light_obj = bpy.data.objects.new(name, light_data)
    bpy.context.collection.objects.link(light_obj)
    light_obj.location = location
    look_at(light_obj, target)
    return light_obj


def render_review(source_rig, source_meshes, rig_copy, mesh_copies, out_dir, render_size):
    scene = bpy.context.scene
    original_min, original_max, bbox_points = world_bounds(source_meshes)
    center = (original_min + original_max) * 0.5
    left_shoulder = source_rig.data.bones.get("LeftShoulder")
    right_shoulder = source_rig.data.bones.get("RightShoulder")
    if left_shoulder and right_shoulder:
        lateral_local = (left_shoulder.head_local - right_shoulder.head_local).normalized()
    else:
        lateral_local = Vector((1, 0, 0))
    lateral_world = (source_rig.matrix_world.to_3x3() @ lateral_local).normalized()
    headfront = source_rig.data.bones.get("headfront")
    head = source_rig.data.bones.get("Head")
    if headfront and head:
        front_local = headfront.head_local - head.head_local
    else:
        front_local = Vector((0, -1, 0))
    if front_local.length < 1e-5:
        front_local = Vector((0, -1, 0))
    front_world = (source_rig.matrix_world.to_3x3() @ front_local.normalized()).normalized()
    up_local = (source_rig.data.bones["Head"].head_local - source_rig.data.bones["Hips"].head_local).normalized()
    up_world = (source_rig.matrix_world.to_3x3() @ up_local).normalized()
    projected_height = [(point - center).dot(up_world) for point in bbox_points]
    height = max(max(projected_height) - min(projected_height), 1.0)

    # Keep both imported characters in the same rest pose for a fair comparison.
    source_rig.animation_data_clear()
    source_rig.data.pose_position = "REST"
    rig_copy.data.pose_position = "REST"
    moved_matrix = rig_copy.matrix_world.copy()
    moved_matrix.translation = moved_matrix.translation + lateral_world * (height * 1.18)
    rig_copy.matrix_world = moved_matrix

    available_engines = {
        item.identifier for item in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items
    }
    scene.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in available_engines else "BLENDER_EEVEE"
    scene.render.resolution_x = render_size
    scene.render.resolution_y = int(render_size * 0.78)
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.film_transparent = False
    scene.render.filepath = str(out_dir / "body_side_by_side.png")
    scene.render.image_settings.color_mode = "RGBA"
    scene.world.color = (0.035, 0.035, 0.035)

    camera_data = bpy.data.cameras.new("ReviewCamera")
    camera_data.type = "ORTHO"
    camera = bpy.data.objects.new("ReviewCamera", camera_data)
    bpy.context.collection.objects.link(camera)
    scene.camera = camera
    comparison_target = center + lateral_world * (height * 0.59)
    camera.location = comparison_target + front_world * (height * 3.0) + up_world * (height * 0.10)
    camera.data.ortho_scale = height * 2.45
    look_at(camera, comparison_target)

    add_area_light(
        "ReviewKey",
        comparison_target + front_world * (height * 1.7) + up_world * (height * 1.5) - lateral_world * height,
        comparison_target, 1400, height * 1.5,
    )
    add_area_light(
        "ReviewFill",
        comparison_target + front_world * (height * 0.8) - up_world * (height * 0.2) + lateral_world * (height * 1.5),
        comparison_target, 800, height * 1.2,
    )
    add_area_light(
        "ReviewRim",
        comparison_target - front_world * (height * 1.4) + up_world * height,
        comparison_target, 1100, height,
    )
    bpy.context.view_layer.update()
    bpy.ops.render.render(write_still=True)

    # Pose and render each copied hand independently. The target comes from the
    # actual hand-weighted mesh vertices, not from bone tails.
    rig_copy.data.pose_position = "POSE"
    pose_fingers_for_review(rig_copy)
    bpy.context.view_layer.update()
    original_hidden = [obj.hide_render for obj in source_meshes]
    for obj in source_meshes:
        obj.hide_render = True

    for side in ("Left", "Right"):
        hand_points = hand_weight_points(source_meshes, side + "Hand", source_rig)
        if len(hand_points) < 8:
            raise RuntimeError(f"Cannot frame {side} hand: insufficient weighted geometry")
        hand_world = [rig_copy.matrix_world @ Vector(point) for point in hand_points]
        target = sum(hand_world, Vector()) / len(hand_world)
        lateral_values = [(point - target).dot(lateral_world) for point in hand_world]
        vertical_values = [(point - target).dot(up_world) for point in hand_world]
        crop_width = max(lateral_values) - min(lateral_values)
        crop_height = max(vertical_values) - min(vertical_values)
        crop = max(crop_width, crop_height, height * 0.11) * 2.6

        scene.render.resolution_x = render_size
        scene.render.resolution_y = render_size
        scene.render.filepath = str(out_dir / f"{side.lower()}_hand_sandbox_curl.png")
        camera.location = target + front_world * (crop * 3.0) + up_world * (crop * 0.08)
        camera.data.ortho_scale = crop
        look_at(camera, target)
        bpy.context.view_layer.update()

        add_area_light(
            f"{side}HandCloseKey",
            target + front_world * (crop * 1.2) + up_world * (crop * 0.8) - lateral_world * crop * 0.4,
            target, 350, crop * 0.75,
        )
        add_area_light(
            f"{side}HandCloseFill",
            target + front_world * (crop * 0.8) - up_world * (crop * 0.3) + lateral_world * crop * 0.6,
            target, 220, crop * 0.8,
        )
        bpy.context.view_layer.update()
        bpy.ops.render.render(write_still=True)

    for obj, hidden in zip(source_meshes, original_hidden):
        obj.hide_render = hidden

def main():
    args = parse_args()
    source_path = args.glb.resolve()
    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    if not source_path.is_file():
        raise FileNotFoundError(source_path)
    source_hash_before = sha256(source_path)

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    bpy.ops.import_scene.gltf(filepath=str(source_path))
    source_rig, source_meshes = find_rig_and_meshes()
    source_snapshot_before = snapshot_source(source_rig, source_meshes)

    source_bone_count = len(source_rig.data.bones)
    rig_copy, mesh_copies = clone_rig_and_meshes(source_rig, source_meshes)
    placement = add_finger_bones(source_rig, rig_copy, source_meshes)
    sandbox_bone_count = len(rig_copy.data.bones)
    if sandbox_bone_count != source_bone_count + 30:
        raise RuntimeError(
            f"Expected source bones + 30 fingers; got {source_bone_count} + 30 != {sandbox_bone_count}"
        )

    weight_rebuild = bind_duplicate_with_auto_weights(rig_copy, mesh_copies)
    weight_summary = finger_weight_summary(mesh_copies)
    source_snapshot_after = snapshot_source(source_rig, source_meshes)
    source_hash_after = sha256(source_path)
    if source_snapshot_before != source_snapshot_after:
        raise RuntimeError("Source scene objects changed during sandbox operation")
    if source_hash_before != source_hash_after:
        raise RuntimeError("Input GLB SHA-256 changed during the read-only experiment")

    weighted_digit_groups = sum(
        1 for side in weight_summary.values() for info in side.values()
        if info["weighted_vertex_count"] > 0
    )
    verdict = (
        "FINGER_WEIGHTS_ASSIGNED_REQUIRES_VISUAL_REVIEW"
        if weighted_digit_groups >= 20
        else "INSUFFICIENT_FINGER_WEIGHTS"
    )

    render_review(source_rig, source_meshes, rig_copy, mesh_copies, out_dir, args.render_size)
    report = {
        "task": "T7.30 Meshy finger-rig sandbox",
        "read_only_source": True,
        "source_glb": source_path.name,
        "source_glb_sha256_before": source_hash_before,
        "source_glb_sha256_after": source_hash_after,
        "source_armature_bone_count": source_bone_count,
        "sandbox_armature_bone_count": sandbox_bone_count,
        "finger_bones_added_to_sandbox": sandbox_bone_count - source_bone_count,
        "source_snapshot_unchanged": source_snapshot_before == source_snapshot_after,
        "source_snapshot": source_snapshot_before,
        "placement": placement,
        "automatic_weight_rebuild_only_on_sandbox_copy": weight_rebuild,
        "finger_weight_summary": weight_summary,
        "weighted_finger_group_count": weighted_digit_groups,
        "source_geometry_modified": False,
        "new_hand_geometry_created": False,
        "warning": "Bones and weights cannot create missing finger geometry. The pose preview is diagnostic only; manual geometry and weight review remains mandatory.",
        "verdict": verdict,
        "renders": ["body_side_by_side.png", "left_hand_sandbox_curl.png", "right_hand_sandbox_curl.png"],
        "human_approved": False,
    }
    (out_dir / "meshy_hand_rig_sandbox_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(json.dumps({
        key: report[key] for key in (
            "task", "source_glb_sha256_before", "source_armature_bone_count",
            "sandbox_armature_bone_count", "weighted_finger_group_count",
            "source_snapshot_unchanged", "verdict", "human_approved",
        )
    }, indent=2))


if __name__ == "__main__":
    main()
