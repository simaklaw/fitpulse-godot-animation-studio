#!/usr/bin/env python3
"""Read-only render matrix for Solidify and engine-specific material outputs."""
import hashlib
import json
import sys
from pathlib import Path

import bpy


EXPECTED_SOURCE_SHA = "2a1ecaa9d440ca59e93f88115d80ec5571d07ee8c4290bfa714a0a75393caff1"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def find_asset():
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE" and o.name == "Adjustable Mannequin"]
    if len(arms) != 1:
        raise RuntimeError(f"Expected one Adjustable Mannequin armature, found {len(arms)}")
    arm = arms[0]
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and
              any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)]
    if not meshes:
        raise RuntimeError("No skinned mesh attached to armature")
    mesh = max(meshes, key=lambda o: len(o.data.vertices))
    solidifiers = [m for m in mesh.modifiers if m.type == "SOLIDIFY"]
    if len(solidifiers) != 1:
        raise RuntimeError(f"Expected one Solidify modifier on {mesh.name}, found {len(solidifiers)}")
    return arm, mesh, solidifiers[0]


def output_nodes(material):
    if not material or not material.use_nodes or not material.node_tree:
        return []
    out = []
    for node in material.node_tree.nodes:
        if node.bl_idname == "ShaderNodeOutputMaterial":
            out.append({
                "name": node.name,
                "target": getattr(node, "target", None),
                "is_active_output": bool(getattr(node, "is_active_output", False)),
            })
    return out


def render_one(scene, mesh, solidify, engine, solidify_enabled, outdir):
    solidify.show_render = solidify_enabled
    scene.render.engine = engine
    scene.render.resolution_percentage = 50
    if engine == "CYCLES":
        scene.cycles.samples = min(int(scene.cycles.samples), 16)
        scene.cycles.use_denoising = True
    else:
        # Keep the scene's existing EEVEE settings except for the common reduced output resolution.
        pass

    label = f"{'cycles' if engine == 'CYCLES' else 'eevee'}_solidify_{'on' if solidify_enabled else 'off'}"
    target = outdir / f"{label}.png"
    scene.render.filepath = str(target)
    bpy.ops.render.render(write_still=True)
    if not target.is_file() or target.stat().st_size < 1024:
        raise RuntimeError(f"Render output missing or unexpectedly small: {target}")
    return {
        "label": label,
        "engine": engine,
        "solidify_show_render": bool(solidify.show_render),
        "file": target.name,
        "size_bytes": target.stat().st_size,
        "sha256": sha256(target),
        "resolution": [scene.render.resolution_x * scene.render.resolution_percentage // 100,
                       scene.render.resolution_y * scene.render.resolution_percentage // 100],
    }


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 2:
        raise SystemExit("usage: blender --python script.py -- mannequin.blend output_dir")
    source, outdir = map(Path, args)
    outdir.mkdir(parents=True, exist_ok=True)
    source_sha = sha256(source)
    if source_sha != EXPECTED_SOURCE_SHA:
        raise RuntimeError(f"Unexpected source blend SHA-256: {source_sha}")
    bpy.ops.wm.open_mainfile(filepath=str(source))

    arm, mesh, solidify = find_asset()
    scene = bpy.context.scene
    if scene.camera is None:
        raise RuntimeError("Source scene has no active camera")

    original = {
        "engine": scene.render.engine,
        "solidify_show_render": bool(solidify.show_render),
        "solidify_show_viewport": bool(solidify.show_viewport),
        "filepath": scene.render.filepath,
        "resolution_percentage": scene.render.resolution_percentage,
        "cycles_samples": int(scene.cycles.samples) if hasattr(scene, "cycles") else None,
        "cycles_denoising": bool(scene.cycles.use_denoising) if hasattr(scene, "cycles") else None,
    }
    materials = []
    for index, slot in enumerate(mesh.material_slots):
        material = slot.material
        materials.append({
            "slot": index,
            "name": material.name if material else None,
            "outputs": output_nodes(material),
            "surface_render_method": getattr(material, "surface_render_method", None) if material else None,
        })

    report = {
        "read_only": True,
        "source_file": source.name,
        "source_sha256": source_sha,
        "blender": bpy.app.version_string,
        "armature": arm.name,
        "mesh": mesh.name,
        "camera": scene.camera.name,
        "camera_type": scene.camera.data.type,
        "saved_render_engine": original["engine"],
        "saved_solidify_render_enabled": original["solidify_show_render"],
        "saved_solidify_viewport_enabled": original["solidify_show_viewport"],
        "materials": materials,
        "render_matrix": [],
        "restored_state": None,
        "limitations": [
            "The four images use the source scene's original active camera, world, lights, materials, pose, and animation state.",
            "Only the render engine and Solidify.show_render are varied; resolution is reduced to 50 percent and Cycles samples are capped at 16 for a diagnostic comparison.",
            "This is a diagnostic render matrix, not a production-quality render or proof of the user's exact screenshot/camera view.",
            "The source blend is opened read-only and never saved. All temporary state is restored in memory after rendering."
        ],
    }

    try:
        for engine in ("BLENDER_EEVEE", "CYCLES"):
            for enabled in (False, True):
                report["render_matrix"].append(render_one(
                    scene, mesh, solidify, engine, enabled, outdir
                ))
    finally:
        solidify.show_render = original["solidify_show_render"]
        solidify.show_viewport = original["solidify_show_viewport"]
        scene.render.engine = original["engine"]
        scene.render.filepath = original["filepath"]
        scene.render.resolution_percentage = original["resolution_percentage"]
        if original["cycles_samples"] is not None:
            scene.cycles.samples = original["cycles_samples"]
        if original["cycles_denoising"] is not None:
            scene.cycles.use_denoising = original["cycles_denoising"]

    report["restored_state"] = {
        "engine": scene.render.engine,
        "solidify_show_render": bool(solidify.show_render),
        "solidify_show_viewport": bool(solidify.show_viewport),
        "filepath": scene.render.filepath,
        "resolution_percentage": scene.render.resolution_percentage,
        "cycles_samples": int(scene.cycles.samples) if hasattr(scene, "cycles") else None,
        "cycles_denoising": bool(scene.cycles.use_denoising) if hasattr(scene, "cycles") else None,
    }
    report_path = outdir / "t728_solidify_render_matrix.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T728_RENDER_MATRIX " + json.dumps({
        "saved_engine": original["engine"],
        "renders": report["render_matrix"],
        "restored": report["restored_state"],
    }))


if __name__ == "__main__":
    main()
