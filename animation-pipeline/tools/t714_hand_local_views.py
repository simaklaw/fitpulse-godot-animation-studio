#!/usr/bin/env python3
"""Read-only hand-local orthographic views for static mannequin hand poses."""
import hashlib
import json
import re
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t714_view_basis import normalize, orthogonalize

ACTIONS = ("Hand - Fingers Spread", "Hand - Fist")
SIDES = ("L", "R")
VIEWS = (
    ("local_x_positive", 0, 1),
    ("local_x_negative", 0, -1),
    ("local_y_positive", 1, 1),
    ("local_y_negative", 1, -1),
    ("local_z_positive", 2, 1),
    ("local_z_negative", 2, -1),
)


def safe(value):
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", value).strip("_").lower()


def find_rig():
    arms = [obj for obj in bpy.data.objects if obj.type == "ARMATURE" and obj.name == "Adjustable Mannequin"]
    if len(arms) != 1:
        raise RuntimeError(f"Expected one Adjustable Mannequin armature, found {len(arms)}")
    arm = arms[0]
    meshes = [obj for obj in bpy.data.objects if obj.type == "MESH" and any(
        mod.type == "ARMATURE" and mod.object == arm for mod in obj.modifiers)]
    if not meshes:
        raise RuntimeError("No skinned mesh found for Adjustable Mannequin")
    return arm, max(meshes, key=lambda obj: len(obj.data.vertices))


def activate_action(arm, name):
    action = bpy.data.actions.get(name)
    if action is None:
        raise RuntimeError(f"Missing action {name}")
    slots = list(getattr(action, "slots", []) or [])
    if not slots:
        raise RuntimeError(f"Action {name} has no Action Slot")
    slot = next((item for item in slots if getattr(item, "target_id_type", None) in ("OBJECT", "ARMATURE")), slots[0])
    arm.animation_data_create()
    arm.animation_data.action = None
    arm.animation_data.action = action
    arm.animation_data.action_slot = slot
    bpy.context.scene.frame_set(0)
    bpy.context.view_layer.update()


def hand_points(arm, side):
    hand = arm.pose.bones.get(f"hand.{side}")
    if hand is None:
        raise RuntimeError(f"Missing hand.{side} pose bone")
    finger_names = [f"thumb.01.{side}"] + [
        f"f_{digit}.01.{side}" for digit in ("index", "middle", "ring", "pinky")
    ]
    fingers = [arm.pose.bones.get(name) for name in finger_names]
    missing = [name for name, bone in zip(finger_names, fingers) if bone is None]
    if missing:
        raise RuntimeError(f"Missing finger base bones: {missing}")
    points = [arm.matrix_world @ hand.head, arm.matrix_world @ hand.tail]
    for bone in fingers:
        points.extend((arm.matrix_world @ bone.head, arm.matrix_world @ bone.tail))
    center = sum(points, Vector()) / len(points)
    extent = max((point - center).length for point in points)
    return hand, center, max(extent, 0.02)


def local_axes(arm, hand):
    matrix = arm.matrix_world @ hand.matrix
    axes = [matrix.to_3x3().col[index].normalized() for index in range(3)]
    return axes


def render_view(scene, mesh, arm, center, extent, direction, up, filepath):
    camera_data = bpy.data.cameras.new("T714_camera")
    camera = bpy.data.objects.new("T714_camera", camera_data)
    scene.collection.objects.link(camera)
    direction = Vector(normalize(direction))
    _, camera_up = orthogonalize(direction, up)
    camera_up = Vector(camera_up)
    camera_right = camera_up.cross(direction).normalized()
    camera_rotation = Matrix((camera_right, camera_up, direction)).transposed().to_quaternion()
    camera.location = center + direction * extent * 3.5
    camera.rotation_euler = camera_rotation.to_euler()
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = extent * 2.8
    camera_data.clip_start = 0.001
    camera_data.clip_end = max(extent * 30, 5)
    previous_camera = scene.camera
    scene.camera = camera

    light_data = bpy.data.lights.new("T714_light", "AREA")
    light = bpy.data.objects.new("T714_light", light_data)
    scene.collection.objects.link(light)
    light.location = center + direction * extent * 2.2 + up * extent * 1.4
    light.rotation_euler = (center - light.location).to_track_quat("-Z", "Y").to_euler()
    light_data.energy = 3
    light_data.shape = "DISK"
    light_data.size = extent * 2.2

    previous_hidden = {obj.name: obj.hide_render for obj in bpy.data.objects}
    for obj in bpy.data.objects:
        if obj not in (mesh, arm, camera, light):
            obj.hide_render = True
    previous_override = bpy.context.view_layer.material_override
    previous_world = scene.world
    diagnostic_world = bpy.data.worlds.new("T714_Diagnostic_World")
    diagnostic_world.use_nodes = True
    world_background = diagnostic_world.node_tree.nodes.get("Background")
    if world_background:
        world_background.inputs["Color"].default_value = (0.16, 0.18, 0.22, 1.0)
        world_background.inputs["Strength"].default_value = 0.35
    scene.world = diagnostic_world
    neutral = bpy.data.materials.new("T714_Neutral_Matte_Diagnostic")
    neutral.diffuse_color = (0.18, 0.21, 0.25, 1.0)
    neutral.use_nodes = True
    bsdf = neutral.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (0.18, 0.21, 0.25, 1.0)
        bsdf.inputs["Roughness"].default_value = 0.78
        bsdf.inputs["Metallic"].default_value = 0.0
    bpy.context.view_layer.material_override = neutral
    previous_path = scene.render.filepath
    previous_format = scene.render.image_settings.file_format
    previous_res = (scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage)
    previous_engine = scene.render.engine
    previous_view_transform = scene.view_settings.view_transform
    previous_look = scene.view_settings.look
    previous_exposure = scene.view_settings.exposure
    previous_gamma = scene.view_settings.gamma
    previous_freestyle = getattr(scene.render, "use_freestyle", None)
    try:
        if previous_freestyle is not None:
            scene.render.use_freestyle = False
        scene.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items.keys() else "BLENDER_EEVEE"
        scene.view_settings.view_transform = "Standard"
        scene.view_settings.look = "Medium High Contrast"
        scene.view_settings.exposure = -0.5
        scene.view_settings.gamma = 1.0
        scene.render.resolution_x = 900
        scene.render.resolution_y = 700
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = "PNG"
        scene.render.filepath = str(filepath)
        bpy.ops.render.render(write_still=True)
    finally:
        bpy.context.view_layer.material_override = previous_override
        scene.world = previous_world
        bpy.data.worlds.remove(diagnostic_world, do_unlink=True)
        bpy.data.materials.remove(neutral, do_unlink=True)
        for obj in bpy.data.objects:
            if obj.name in previous_hidden:
                obj.hide_render = previous_hidden[obj.name]
        scene.render.filepath = previous_path
        scene.render.image_settings.file_format = previous_format
        scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = previous_res
        scene.render.engine = previous_engine
        scene.view_settings.view_transform = previous_view_transform
        scene.view_settings.look = previous_look
        scene.view_settings.exposure = previous_exposure
        scene.view_settings.gamma = previous_gamma
        if previous_freestyle is not None:
            scene.render.use_freestyle = previous_freestyle
        scene.camera = previous_camera
        bpy.data.objects.remove(camera, do_unlink=True)
        bpy.data.objects.remove(light, do_unlink=True)


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 2:
        raise SystemExit("usage: blender --python script.py -- mannequin.blend output_dir")
    source, output = map(Path, args)
    output.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=str(source))
    arm, mesh = find_rig()
    scene = bpy.context.scene
    report = {
        "read_only": True,
        "source_file": source.name,
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "blender": bpy.app.version_string,
        "views": {},
        "diagnostic_render_style": {"base_color": [0.18, 0.21, 0.25, 1.0], "area_light_energy": 3, "world_color": [0.16, 0.18, 0.22, 1.0], "world_strength": 0.35, "exposure": -0.5, "look": "Medium High Contrast"},
        "interpretation_note": (
            "Views are aligned to the hand pose-bone local X/Y/Z axes, not anatomically named "
            "palmar/dorsal/radial/ulnar directions. This avoids assigning anatomical labels "
            "before the rig's local-axis convention is independently established."
        ),
    }
    for action_name in ACTIONS:
        activate_action(arm, action_name)
        for side in SIDES:
            hand, center, extent = hand_points(arm, side)
            axes = local_axes(arm, hand)
            key = f"{safe(action_name)}_{side}"
            report["views"][key] = {
                "hand_bone": hand.name,
                "hand_local_axes_world": [[round(float(v), 7) for v in axis] for axis in axes],
                "renders": {},
            }
            for view_name, axis_index, sign in VIEWS:
                direction = axes[axis_index] * sign
                up = axes[(axis_index + 1) % 3]
                filename = f"{key}_{view_name}.png"
                render_view(scene, mesh, arm, center, extent, direction, up, output / filename)
                report["views"][key]["renders"][view_name] = filename
    (output / "t714_hand_local_views.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T714_HAND_LOCAL_VIEWS " + json.dumps({
        "action_count": len(ACTIONS), "side_count": len(SIDES),
        "render_count": sum(len(item["renders"]) for item in report["views"].values()),
    }))


if __name__ == "__main__":
    main()
