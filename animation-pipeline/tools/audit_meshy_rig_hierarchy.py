#!/usr/bin/env python3
"""Read-only detailed Meshy armature hierarchy/rest-pose audit."""
from __future__ import annotations
import argparse, hashlib, json
from pathlib import Path
import bpy

def parse_args():
    import sys
    values = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--glb", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    return p.parse_args(values)

def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def v(x):
    return [float(a) for a in x]

def m(x):
    return [[float(a) for a in row] for row in x]

def bone_record(bone, rig):
    world = rig.matrix_world @ bone.matrix_local
    return {
        "name": bone.name,
        "parent": bone.parent.name if bone.parent else None,
        "connected": bool(bone.use_connect),
        "head_local": v(bone.head_local),
        "tail_local": v(bone.tail_local),
        "head_world": v(rig.matrix_world @ bone.head_local),
        "tail_world": v(rig.matrix_world @ bone.tail_local),
        "length_local": float(bone.length),
        "length_world": float((rig.matrix_world.to_3x3() @ (bone.tail_local-bone.head_local)).length),
        "matrix_local": m(bone.matrix_local),
        "matrix_world": m(world),
        "inherit_scale": str(bone.inherit_scale),
        "use_deform": bool(bone.use_deform),
    }

def main():
    args = parse_args()
    glb = args.glb.resolve()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    before = sha256(glb)
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    rigs = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"
            and "LeftHand" in o.data.bones and "RightHand" in o.data.bones]
    if len(rigs) != 1:
        raise RuntimeError(f"Expected one armature, found {len(rigs)}")
    rig = rigs[0]
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"
              and any(mod.type == "ARMATURE" and mod.object == rig for mod in o.modifiers)]
    if not meshes:
        raise RuntimeError("No skinned mesh bound to selected armature")
    bones = {b.name: b for b in rig.data.bones}
    focus_names = []
    for side in ("Left", "Right"):
        for suffix in ("Shoulder", "Arm", "ForeArm", "Hand"):
            name = side + suffix
            if name in bones:
                focus_names.append(name)
    mesh_data = []
    for obj in meshes:
        groups = {}
        for name in focus_names:
            group = obj.vertex_groups.get(name)
            if group is None:
                groups[name] = {"exists": False, "weighted_vertices_ge_0_12": 0}
                continue
            count = 0
            for vert in obj.data.vertices:
                for assignment in vert.groups:
                    if assignment.group == group.index and assignment.weight >= 0.12:
                        count += 1
                        break
            groups[name] = {"exists": True, "weighted_vertices_ge_0_12": count}
        corners = [obj.matrix_world @ __import__("mathutils").Vector(corner)
                   for corner in obj.bound_box]
        mesh_data.append({
            "name": obj.name,
            "matrix_world": m(obj.matrix_world),
            "scale": v(obj.matrix_world.to_scale()),
            "dimensions": v(obj.dimensions),
            "world_bounds_min": v([min(p[i] for p in corners) for i in range(3)]),
            "world_bounds_max": v([max(p[i] for p in corners) for i in range(3)]),
            "armature_modifiers": [
                {"name": mod.name, "use_vertex_groups": bool(mod.use_vertex_groups),
                 "use_bone_envelopes": bool(mod.use_bone_envelopes),
                 "use_deform_preserve_volume": bool(mod.use_deform_preserve_volume)}
                for mod in obj.modifiers if mod.type == "ARMATURE" and mod.object == rig
            ],
            "focus_vertex_groups": groups,
        })
    focus_bones = {name: bone_record(bones[name], rig) for name in focus_names}
    report = {
        "task": "T7.33 read-only Meshy armature hierarchy and rest-pose audit",
        "source_glb": glb.name,
        "source_sha256_before": before,
        "source_sha256_after": sha256(glb),
        "source_unchanged": before == sha256(glb),
        "production_asset_modified": False,
        "human_approved": False,
        "blender_version": bpy.app.version_string,
        "armature": {
            "name": rig.name,
            "matrix_world": m(rig.matrix_world),
            "scale": v(rig.matrix_world.to_scale()),
            "bone_count": len(bones),
            "focus_bones": focus_bones,
            "all_bones": [bone_record(b, rig) for b in rig.data.bones],
        },
        "meshes": mesh_data,
        "caution": "Read-only structural evidence only. No transforms, weights, bind pose, or geometry were changed. This report does not authorize rig replacement or rebind.",
    }
    if not report["source_unchanged"]:
        raise RuntimeError("Source GLB changed during read-only audit")
    (out / "meshy_rig_hierarchy_audit.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    main()
