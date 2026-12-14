#!/usr/bin/env python3
"""Read-only proof of existing Adjustable Mannequin hand actions.

Loads the source .blend without saving it, evaluates existing actions, measures
weighted finger-vertex displacement, and renders hand close-ups for review.
No action keys or source geometry are created or modified.
"""
from __future__ import annotations
import json, math, os, re, sys, traceback
from pathlib import Path
import bpy
from mathutils import Vector

FINGER = ("thumb", "index", "middle", "ring", "pinky", "little")
SIDE = ("left", "right", ".l", ".r", "_l", "_r")

def side_of(name):
    n = name.lower()
    if any(x in n for x in ("left", ".l", "_l")): return "left"
    if any(x in n for x in ("right", ".r", "_r")): return "right"
    return "unknown"

def get_armature():
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms: raise RuntimeError("No armature found in source blend")
    return max(arms, key=lambda a: len(a.data.bones))

def get_skinned_mesh(arm):
    rows = []
    for obj in bpy.data.objects:
        if obj.type != "MESH": continue
        if any(m.type == "ARMATURE" and m.object == arm for m in obj.modifiers):
            rows.append(obj)
    if not rows: raise RuntimeError("No mesh with an armature modifier targeting the selected rig")
    return max(rows, key=lambda o: len(o.data.vertices))

def eval_vertices(mesh):
    deps = bpy.context.evaluated_depsgraph_get()
    obj = mesh.evaluated_get(deps)
    evaluated = obj.to_mesh()
    try:
        return [obj.matrix_world @ v.co for v in evaluated.vertices]
    finally:
        obj.to_mesh_clear()

def group_indices(mesh, group):
    gi = group.index
    return [(v.index, next((a.weight for a in v.groups if a.group == gi), 0.0))
            for v in mesh.data.vertices if any(a.group == gi and a.weight > 0 for a in v.groups)]

def measure_groups(mesh, baseline, current):
    result = []
    for group in mesh.vertex_groups:
        name = group.name
        low = name.lower()
        if not any(term in low for term in FINGER): continue
        weighted = group_indices(mesh, group)
        if not weighted: continue
        total = sum(w for _, w in weighted)
        avg = sum((current[i] - baseline[i]).length * w for i, w in weighted) / max(total, 1e-9)
        peak = max(((current[i] - baseline[i]).length for i, w in weighted if w > 0), default=0.0)
        result.append({"group": name, "side": side_of(name), "weighted_vertices": len(weighted),
                       "mean_displacement_m": round(avg, 7), "max_displacement_m": round(peak, 7)})
    return result

def render_hand(mesh, arm, action_name, frame, output, side, view_name="oblique", neutral_material=False):
    scene = bpy.context.scene
    bpy.context.view_layer.objects.active = arm
    scene.frame_set(frame)
    # Choose the wrist/hand anchor nearest the requested side by bone-name evidence.
    candidates = []
    for pb in arm.pose.bones:
        n = pb.name.lower()
        if "hand" in n or "wrist" in n:
            s = side_of(n)
            if s == side: candidates.append(pb)
    if not candidates:
        candidates = [pb for pb in arm.pose.bones if "hand" in pb.name.lower()]
    if not candidates: return None
    anchor = candidates[0]
    # Restrict framing to this hand. The previous all-rig extent included the
    # opposite hand and torso, making the supposed close-up show the full body.
    finger_bones = [pb for pb in arm.pose.bones
                    if any(t in pb.name.lower() for t in FINGER)
                    and side_of(pb.name) == side]
    if not finger_bones:
        raise RuntimeError(f"No {side} finger bones found for close-up")
    points = [arm.matrix_world @ anchor.head, arm.matrix_world @ anchor.tail]
    for pb in finger_bones:
        points.extend((arm.matrix_world @ pb.head, arm.matrix_world @ pb.tail))
    center = sum(points, Vector()) / len(points)
    extent = max((p - center).length for p in points)
    extent = max(extent, 0.025)
    cam_data = bpy.data.cameras.new("T74_camera")
    cam = bpy.data.objects.new("T74_camera", cam_data)
    scene.collection.objects.link(cam)
    view_vectors = {"oblique": Vector((2.4, -3.2, 1.8)), "axis_x": Vector((1.0, 0.0, 0.0)),
                    "axis_y": Vector((0.0, -1.0, 0.0)), "axis_z": Vector((0.0, 0.0, 1.0))}
    direction = view_vectors.get(view_name, view_vectors["oblique"]).normalized()
    cam.location = center + direction * extent * 4.2
    cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam_data.type = "ORTHO"; cam_data.ortho_scale = extent * 4.8
    cam_data.clip_start = 0.001; cam_data.clip_end = max(extent * 100, 10)
    scene.camera = cam
    light_data = bpy.data.lights.new("T74_light", "AREA")
    light = bpy.data.objects.new("T74_light", light_data)
    scene.collection.objects.link(light)
    light.location = center + direction * extent * 3.5 + Vector((0.0, 0.0, extent * 1.5))
    light_data.energy = 12; light_data.shape = "DISK"; light_data.size = extent * 2
    # The source blend enables stylized outline rendering and bright studio
    # settings. Disable outlines and use a restrained AgX view for shape review.
    if hasattr(scene.render, "use_freestyle"):
        scene.render.use_freestyle = False
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.view_settings.exposure = -2.0
    scene.view_settings.gamma = 1.0
    # The source scene includes a white presentation plane and UI helpers.
    # Hide those only during this diagnostic render so the hand silhouette
    # reads against a neutral dark world rather than clipping into white.
    world = scene.world
    previous_world_color = tuple(world.color) if world else None
    previous_world_nodes = world.use_nodes if world else None
    previous_background = None
    if world:
        world.color = (0.055, 0.065, 0.08)
        if world.use_nodes and world.node_tree:
            bg = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None)
            if bg:
                previous_background = tuple(bg.inputs["Color"].default_value)
                bg.inputs["Color"].default_value = (0.055, 0.065, 0.08, 1.0)
                bg.inputs["Strength"].default_value = 0.35
    previous_hidden = {o.name: o.hide_render for o in bpy.data.objects}
    for obj in bpy.data.objects:
        if obj not in (mesh, arm, cam, light):
            obj.hide_render = True
    light.rotation_euler = (center - light.location).to_track_quat("-Z", "Y").to_euler()
    scene.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items.keys() else "BLENDER_EEVEE"
    scene.render.resolution_x = 900; scene.render.resolution_y = 700
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    suffix = "_neutral" if neutral_material else ""
    scene.render.filepath = str(output / f"{safe(action_name)}_{side}_{view_name}{suffix}.png")
    # Optional diagnostic render: override the source toon materials only for
    # this render, so silhouette and joint shape can be judged without styling.
    view_layer = bpy.context.view_layer
    previous_override = view_layer.material_override
    neutral = None
    try:
        if neutral_material:
            neutral = bpy.data.materials.new("T74_Neutral_Matte_Diagnostic")
            neutral.diffuse_color = (0.38, 0.42, 0.46, 1.0)
            neutral.use_nodes = True
            bsdf = neutral.node_tree.nodes.get("Principled BSDF")
            if bsdf:
                bsdf.inputs["Base Color"].default_value = (0.38, 0.42, 0.46, 1.0)
                bsdf.inputs["Roughness"].default_value = 0.78
                bsdf.inputs["Metallic"].default_value = 0.0
                if "Coat Weight" in bsdf.inputs:
                    bsdf.inputs["Coat Weight"].default_value = 0.0
            view_layer.material_override = neutral
        bpy.ops.render.render(write_still=True)
    finally:
        view_layer.material_override = previous_override
        for obj in bpy.data.objects:
            if obj.name in previous_hidden:
                obj.hide_render = previous_hidden[obj.name]
        if world:
            world.color = previous_world_color
            if previous_background is not None:
                bg = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None)
                if bg:
                    bg.inputs["Color"].default_value = previous_background
        if neutral is not None:
            bpy.data.materials.remove(neutral, do_unlink=True)
        bpy.data.objects.remove(cam, do_unlink=True)
        bpy.data.objects.remove(light, do_unlink=True)
    return scene.render.filepath

def safe(value):
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", value).strip("_").lower()

def main():
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(args) != 2: raise SystemExit("usage: blender --python script.py -- <source.blend> <output_dir>")
    source, output = Path(args[0]).resolve(), Path(args[1]).resolve()
    output.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=str(source))
    arm = get_armature(); mesh = get_skinned_mesh(arm)
    scene = bpy.context.scene
    actions = [a for a in bpy.data.actions if any(k in a.name.lower() for k in ("hand - fist", "hand - fingers spread"))]
    if not actions:
        actions = [a for a in bpy.data.actions if "hand" in a.name.lower()]
    if not actions: raise RuntimeError("No existing hand action found")
    arm.animation_data_create()
    arm.animation_data.action = None
    scene.frame_set(scene.frame_start)
    baseline = eval_vertices(mesh)
    report = {"source": str(source), "blender": bpy.app.version_string, "armature": arm.name,
              "mesh": mesh.name, "vertex_count": len(mesh.data.vertices), "read_only": True,
              "mesh_objects": [{"name": o.name, "vertex_count": len(o.data.vertices),
                                "materials": [m.name if m else None for m in o.data.materials],
                                "hide_render": bool(o.hide_render),
                                "modifiers": [m.type for m in o.modifiers]}
                               for o in bpy.data.objects if o.type == "MESH"],
              "source_materials": [{"name": m.name, "use_nodes": bool(m.use_nodes),
                                    "diffuse_color": [round(float(v), 4) for v in m.diffuse_color],
                                    "node_types": [n.bl_idname for n in m.node_tree.nodes] if m.use_nodes and m.node_tree else []}
                                   for m in bpy.data.materials],
              "actions": []}
    for action in actions:
        arm.animation_data.action = action
        # Blender 4.4+ layered actions need an explicit slot binding.
        slot_rows = []
        chosen_slot = None
        for slot in getattr(action, 'slots', []):
            row = {'identifier': getattr(slot, 'identifier', ''), 'name': getattr(slot, 'name_display', getattr(slot, 'name', '')), 'target_id_type': str(getattr(slot, 'target_id_type', ''))}
            slot_rows.append(row)
            if chosen_slot is None:
                chosen_slot = slot
            if getattr(slot, 'target_id_type', None) in ('OBJECT', 'ARMATURE'):
                chosen_slot = slot
                break
        if chosen_slot is not None:
            arm.animation_data.action_slot = chosen_slot
        start, end = int(action.frame_range[0]), int(action.frame_range[1])
        samples = sorted(set((start, (start + end) // 2, end)))
        sample_rows = []
        for frame in samples:
            scene.frame_set(frame)
            current = eval_vertices(mesh)
            groups = measure_groups(mesh, baseline, current)
            changed = [g for g in groups if g["mean_displacement_m"] > 0.00001]
            sample_rows.append({"frame": frame, "changed_finger_groups": len(changed),
                                "finger_groups": groups,
                                "max_mean_displacement_m": max((g["mean_displacement_m"] for g in groups), default=0.0)})
        mid = samples[len(samples)//2]
        renders = {}
        neutral_renders = {}
        for side in ("left", "right"):
            renders[side] = {}
            neutral_renders[side] = {}
            for view_name in ("oblique", "axis_x", "axis_y", "axis_z"):
                try: renders[side][view_name] = render_hand(mesh, arm, action.name, mid, output, side, view_name=view_name)
                except Exception as exc: renders[side][view_name] = "RENDER_FAILED: " + str(exc)
                try: neutral_renders[side][view_name] = render_hand(mesh, arm, action.name, mid, output, side, view_name=view_name, neutral_material=True)
                except Exception as exc: neutral_renders[side][view_name] = "RENDER_FAILED: " + str(exc)
        report["actions"].append({"name": action.name, "frame_range": [start, end],
                                  "slots": slot_rows, "selected_slot": getattr(chosen_slot, "identifier", None),
                                  "samples": sample_rows, "renders": renders,
                                  "neutral_renders": neutral_renders})
    (output / "t74_finger_deformation_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T74_REPORT " + json.dumps({"actions": len(actions), "armature": arm.name, "mesh": mesh.name}, sort_keys=True))
    if not any(any(s["changed_finger_groups"] for s in a["samples"]) for a in report["actions"]):
        raise SystemExit("No measurable finger deformation found in existing hand actions")

if __name__ == "__main__":
    main()
