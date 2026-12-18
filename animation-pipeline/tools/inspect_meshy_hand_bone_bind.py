#!/usr/bin/env python3
"""Read-only detailed hand-bone/vertex-cloud diagnostics for Meshy GLB."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector


def args():
    values = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--glb", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    return parser.parse_args(values)


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def v(x):
    return [float(c) for c in x]


def main():
    opt = args()
    source = opt.glb.resolve()
    before = sha(source)
    opt.out.mkdir(parents=True, exist_ok=True)
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    bpy.ops.import_scene.gltf(filepath=str(source))

    rigs = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
    if len(rigs) != 1:
        raise RuntimeError(f"Expected one armature, got {len(rigs)}")
    rig = rigs[0]
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH" and any(
        m.type == "ARMATURE" and m.object == rig for m in o.modifiers)]
    report = {
        "task": "T7.32 detailed read-only hand bone/bind-space inspection",
        "armature": rig.name,
        "armature_matrix_world": [list(row) for row in rig.matrix_world],
        "bones": [],
        "hands": {},
        "source_sha256_before": before,
        "source_sha256_after": sha(source),
        "source_unchanged": before == sha(source),
        "production_asset_modified": False,
        "human_approved": False,
    }
    for bone in rig.data.bones:
        if any(token in bone.name.lower() for token in ("hand", "forearm", "arm")):
            head = rig.matrix_world @ bone.head_local
            tail = rig.matrix_world @ bone.tail_local
            report["bones"].append({
                "name": bone.name,
                "parent": bone.parent.name if bone.parent else None,
                "use_connect": bool(bone.use_connect),
                "local_head": v(bone.head_local),
                "local_tail": v(bone.tail_local),
                "world_head": v(head),
                "world_tail": v(tail),
                "local_length": float(bone.length),
                "world_length": float((tail-head).length),
                "matrix_local": [list(row) for row in bone.matrix_local],
            })

    for side in ("Left", "Right"):
        name = side + "Hand"
        bone = rig.data.bones.get(name)
        if bone is None:
            continue
        head = rig.matrix_world @ bone.head_local
        tail = rig.matrix_world @ bone.tail_local
        points = []
        groups = []
        for obj in meshes:
            group = obj.vertex_groups.get(name)
            if group is None:
                continue
            count = 0
            for vertex in obj.data.vertices:
                weight = next((g.weight for g in vertex.groups if g.group == group.index), 0.0)
                if weight >= 0.12:
                    p = obj.matrix_world @ vertex.co
                    points.append((p, weight, vertex.index))
                    count += 1
            groups.append({"mesh": obj.name, "group": name, "weighted_vertices": count})
        if not points:
            report["hands"][side.lower()] = {"error": "No weighted vertices"}
            continue
        distances_head = [(p-head).length for p, _, _ in points]
        distances_tail = [(p-tail).length for p, _, _ in points]
        report["hands"][side.lower()] = {
            "weighted_vertex_count": len(points),
            "weight_groups": groups,
            "bone_head_world": v(head),
            "bone_tail_world": v(tail),
            "bone_vector_world": v(tail-head),
            "bone_world_length": float((tail-head).length),
            "nearest_weighted_vertex_to_head_world": min(distances_head),
            "median_weighted_vertex_distance_to_head_world": sorted(distances_head)[len(distances_head)//2],
            "nearest_weighted_vertex_to_tail_world": min(distances_tail),
            "median_weighted_vertex_distance_to_tail_world": sorted(distances_tail)[len(distances_tail)//2],
            "weighted_vertex_world_bounds_min": v(Vector(tuple(min(p[i] for p,_,_ in points) for i in range(3)))),
            "weighted_vertex_world_bounds_max": v(Vector(tuple(max(p[i] for p,_,_ in points) for i in range(3)))),
            "sample_vertices": [
                {"index": idx, "weight": float(w), "world": v(p)}
                for p, w, idx in points[::max(1, len(points)//12)][:12]
            ],
        }
    if not report["source_unchanged"]:
        raise RuntimeError("Source GLB changed during read-only inspection")
    target = opt.out / "meshy_hand_bone_bind_diagnostics.json"
    target.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
