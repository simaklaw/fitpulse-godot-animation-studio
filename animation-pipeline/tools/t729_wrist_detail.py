#!/usr/bin/env python3
"""Read-only high-resolution EEVEE comparison for the original mannequin wrists."""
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

    armatures = [o for o in bpy.data.objects if o.type == "ARMATURE" and o.name == "Adjustable Mannequin"]
    if len(armatures) != 1:
        raise RuntimeError(f"Expected one mannequin armature, found {len(armatures)}")
    arm = armatures[0]
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and
              any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)]
    if not meshes:
        raise RuntimeError("No skinned mesh found")
    mesh = max(meshes, key=lambda o: len(o.data.vertices))
    solidifiers = [m for m in mesh.modifiers if m.type == "SOLIDIFY"]
    if len(solidifiers) != 1:
        raise RuntimeError(f"Expected one Solidify modifier, found {len(solidifiers)}")
    solidify = solidifiers[0]
    scene = bpy.context.scene
    if scene.camera is None:
        raise RuntimeError("Source scene has no active camera")

    original = {
        "engine": scene.render.engine,
        "solidify_show_render": bool(solidify.show_render),
        "solidify_show_viewport": bool(solidify.show_viewport),
        "filepath": scene.render.filepath,
        "resolution_percentage": scene.render.resolution_percentage,
    }
    results = []
    try:
        scene.render.engine = "BLENDER_EEVEE"
        scene.render.resolution_percentage = 200
        for enabled in (False, True):
            solidify.show_render = enabled
            label = "eevee_wrist_detail_solidify_" + ("on" if enabled else "off")
            target = outdir / (label + ".png")
            scene.render.filepath = str(target)
            bpy.ops.render.render(write_still=True)
            if not target.is_file() or target.stat().st_size < 4096:
                raise RuntimeError(f"Missing or too-small render: {target}")
            results.append({
                "label": label,
                "engine": "BLENDER_EEVEE",
                "solidify_show_render": enabled,
                "file": target.name,
                "size_bytes": target.stat().st_size,
                "sha256": sha256(target),
                "resolution": [scene.render.resolution_x * 2, scene.render.resolution_y * 2],
            })
    finally:
        solidify.show_render = original["solidify_show_render"]
        solidify.show_viewport = original["solidify_show_viewport"]
        scene.render.engine = original["engine"]
        scene.render.filepath = original["filepath"]
        scene.render.resolution_percentage = original["resolution_percentage"]

    restored = {
        "engine": scene.render.engine,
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
        "camera": scene.camera.name,
        "original_state": original,
        "restored_state": restored,
        "renders": results,
        "limitations": [
            "The original scene camera and pose are retained; only EEVEE Solidify.show_render and render resolution are varied.",
            "The two images are high-resolution diagnostic renders, not production output.",
            "The source blend is never saved; temporary settings are restored in memory."
        ],
    }
    (outdir / "t729_wrist_detail.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T729_WRIST_DETAIL " + json.dumps({"renders": results, "restored": restored}))


if __name__ == "__main__":
    main()
