#!/usr/bin/env python3
"""Read-only close-up EEVEE Solidify comparison for both mannequin wrists."""
import hashlib
import json
from pathlib import Path
import bpy
from mathutils import Vector

EXPECTED_SOURCE_SHA = "2a1ecaa9d440ca59e93f88115d80ec5571d07ee8c4290bfa714a0a75393caff1"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    args = __import__("sys").argv[__import__("sys").argv.index("--") + 1:]
    if len(args) != 2:
        raise SystemExit("usage: blender --python script.py -- mannequin.blend output_dir")
    source, outdir = map(Path, args)
    outdir.mkdir(parents=True, exist_ok=True)
    source_sha = sha256(source)
    if source_sha != EXPECTED_SOURCE_SHA:
        raise RuntimeError(f"Unexpected source blend SHA-256: {source_sha}")
    bpy.ops.wm.open_mainfile(filepath=str(source))

    arm = bpy.data.objects.get("Adjustable Mannequin")
    if arm is None or arm.type != "ARMATURE":
        raise RuntimeError("Expected Adjustable Mannequin armature")
    mesh = next((o for o in bpy.data.objects if o.type == "MESH" and
                 any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)), None)
    if mesh is None:
        raise RuntimeError("No skinned mannequin mesh found")
    solidifiers = [m for m in mesh.modifiers if m.type == "SOLIDIFY"]
    if len(solidifiers) != 1:
        raise RuntimeError(f"Expected one Solidify modifier, found {len(solidifiers)}")
    solidify = solidifiers[0]
    scene = bpy.context.scene
    original_camera = scene.camera
    if original_camera is None:
        raise RuntimeError("Source scene has no active camera")

    original = {
        "engine": scene.render.engine,
        "camera": original_camera.name,
        "solidify_show_render": bool(solidify.show_render),
        "solidify_show_viewport": bool(solidify.show_viewport),
        "filepath": scene.render.filepath,
        "resolution_percentage": scene.render.resolution_percentage,
    }
    # Use a temporary orthographic camera aimed at each palm. The source camera,
    # mesh, pose, lights, materials and modifier settings are otherwise retained.
    source_view = (original_camera.matrix_world.to_quaternion() @ Vector((0.0, 0.0, 1.0))).normalized()
    if source_view.length < 1e-8:
        source_view = Vector((0.0, -1.0, 0.0))
    temp_data = bpy.data.cameras.new("T730_Wrist_Diagnostic_Camera")
    temp_camera = bpy.data.objects.new("T730_Wrist_Diagnostic_Camera", temp_data)
    scene.collection.objects.link(temp_camera)
    temp_data.type = "ORTHO"
    temp_data.ortho_scale = 0.30
    temp_data.lens = original_camera.data.lens
    results = []
    try:
        scene.render.engine = "BLENDER_EEVEE"
        scene.render.resolution_x = 2160
        scene.render.resolution_y = 2160
        scene.render.resolution_percentage = 100
        scene.camera = temp_camera
        for side in ("L", "R"):
            hand = arm.pose.bones.get(f"hand.{side}")
            if hand is None:
                raise RuntimeError(f"Missing hand.{side} pose bone")
            target = arm.matrix_world @ ((hand.head + hand.tail) * 0.5)
            temp_camera.location = target + source_view * 0.65
            direction = target - temp_camera.location
            temp_camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
            temp_data.ortho_scale = 0.30
            for enabled in (False, True):
                solidify.show_render = enabled
                label = f"eevee_wrist_{side.lower()}_solidify_" + ("on" if enabled else "off")
                target_file = outdir / f"{label}.png"
                scene.render.filepath = str(target_file)
                bpy.ops.render.render(write_still=True)
                if not target_file.is_file() or target_file.stat().st_size < 4096:
                    raise RuntimeError(f"Missing or too-small render: {target_file}")
                results.append({
                    "label": label,
                    "side": side,
                    "engine": "BLENDER_EEVEE",
                    "solidify_show_render": enabled,
                    "file": target_file.name,
                    "size_bytes": target_file.stat().st_size,
                    "sha256": sha256(target_file),
                    "resolution": [scene.render.resolution_x, scene.render.resolution_y],
                    "camera": "temporary orthographic wrist close-up",
                    "ortho_scale_m": temp_data.ortho_scale,
                    "target_world_m": [float(v) for v in target],
                })
    finally:
        scene.camera = original_camera
        solidify.show_render = original["solidify_show_render"]
        solidify.show_viewport = original["solidify_show_viewport"]
        scene.render.engine = original["engine"]
        scene.render.filepath = original["filepath"]
        scene.render.resolution_percentage = original["resolution_percentage"]
        bpy.data.objects.remove(temp_camera, do_unlink=True)
        bpy.data.cameras.remove(temp_data)

    restored = {
        "engine": scene.render.engine,
        "camera": scene.camera.name,
        "solidify_show_render": bool(solidify.show_render),
        "solidify_show_viewport": bool(solidify.show_viewport),
        "filepath": scene.render.filepath,
        "resolution_percentage": scene.render.resolution_percentage,
    }
    report = {
        "read_only": True,
        "source_sha256": source_sha,
        "blender": bpy.app.version_string,
        "armature": arm.name,
        "mesh": mesh.name,
        "original_state": original,
        "restored_state": restored,
        "renders": results,
        "limitations": [
            "The temporary orthographic camera is aimed at each hand bone midpoint; the 0.30 m framing includes the hand and adjacent wrist but is not an anatomical palm/back view guarantee.",
            "Only EEVEE Solidify.show_render is toggled. Mesh, pose, materials, lights and source file are not edited or saved.",
            "The four images are diagnostic renders, not production output."
        ],
    }
    (outdir / "t730_wrist_closeups.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T730_WRIST_CLOSEUPS " + json.dumps({"renders": results, "restored": restored}))


if __name__ == "__main__":
    main()
