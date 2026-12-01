#!/usr/bin/env python3
"""Read-only Blender audit of Meshy hand geometry, armature and skin weights.

This script does not modify or export the source GLB. It reports measurable evidence
for the wrist/hand repair decision before any mesh or rig edits are attempted.
Run: blender --background --python audit_meshy_hands_blender.py -- input.glb report.json
"""
import bpy
import bmesh
import json
import math
import sys
from collections import defaultdict, deque
from pathlib import Path
from mathutils import Vector

def args_after_dash():
    argv = sys.argv
    if "--" not in argv:
        raise SystemExit("expected -- input.glb report.json")
    tail = argv[argv.index("--") + 1:]
    if len(tail) != 2:
        raise SystemExit("expected -- input.glb report.json")
    return Path(tail[0]), Path(tail[1])

def connected_components(mesh):
    adjacency = [[] for _ in mesh.vertices]
    for edge in mesh.edges:
        a, b = edge.vertices
        adjacency[a].append(b)
        adjacency[b].append(a)
    seen = set()
    sizes = []
    for start in range(len(mesh.vertices)):
        if start in seen:
            continue
        queue = [start]
        seen.add(start)
        count = 0
        while queue:
            v = queue.pop()
            count += 1
            for n in adjacency[v]:
                if n not in seen:
                    seen.add(n)
                    queue.append(n)
        sizes.append(count)
    sizes.sort(reverse=True)
    return sizes

def main():
    source, output = args_after_dash()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(source))
    armatures = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    report = {
        "source": source.name,
        "blender_version": bpy.app.version_string,
        "armature_count": len(armatures),
        "mesh_count": len(meshes),
        "armatures": [],
        "meshes": [],
        "critical_findings": [],
    }
    bone_names = set()
    for arm in armatures:
        bones = list(arm.data.bones)
        bone_names.update(b.name for b in bones)
        report["armatures"].append({
            "name": arm.name,
            "bone_count": len(bones),
            "bones": [{
                "name": b.name,
                "parent": b.parent.name if b.parent else None,
                "head_world": list(arm.matrix_world @ b.head_local),
                "tail_world": list(arm.matrix_world @ b.tail_local),
                "length": float(b.length),
            } for b in bones],
        })
    for obj in meshes:
        mesh = obj.data
        bm = bmesh.new()
        bm.from_mesh(mesh)
        nonmanifold = sum(1 for e in bm.edges if not e.is_manifold)
        boundary = sum(1 for e in bm.edges if e.is_boundary)
        bm.free()
        group_by_index = {g.index: g.name for g in obj.vertex_groups}
        group_weight = defaultdict(lambda: {"vertices": 0, "weight_sum": 0.0, "weight_max": 0.0})
        zero_weight = 0
        max_influences = 0
        vertex_weights = []
        for v in mesh.vertices:
            weights = [(group_by_index.get(g.group, str(g.group)), float(g.weight)) for g in v.groups]
            weights = [(n, w) for n, w in weights if w > 1e-6]
            vertex_weights.append(weights)
            if not weights:
                zero_weight += 1
            max_influences = max(max_influences, len(weights))
            for name, weight in weights:
                entry = group_weight[name]
                entry["vertices"] += 1
                entry["weight_sum"] += weight
                entry["weight_max"] = max(entry["weight_max"], weight)
        for value in group_weight.values():
            if value["vertices"]:
                value["weight_mean"] = value["weight_sum"] / value["vertices"]
            value.pop("weight_sum", None)
        hand_groups = {n: v for n, v in group_weight.items()
                       if any(token in n.lower() for token in ("hand", "wrist", "thumb", "index", "middle", "ring", "pinky", "finger"))}
        comps = connected_components(mesh)
        mesh_report = {
            "name": obj.name,
            "vertices": len(mesh.vertices),
            "edges": len(mesh.edges),
            "polygons": len(mesh.polygons),
            "nonmanifold_edges": nonmanifold,
            "boundary_edges": boundary,
            "connected_component_vertex_counts": comps[:20],
            "connected_component_count": len(comps),
            "zero_weight_vertices": zero_weight,
            "max_vertex_influences": max_influences,
            "vertex_group_count": len(obj.vertex_groups),
            "hand_wrist_finger_groups": hand_groups,
        }
        report["meshes"].append(mesh_report)
        if zero_weight:
            report["critical_findings"].append(f"{obj.name}: {zero_weight} vertices have no skin weights")
        if nonmanifold:
            report["critical_findings"].append(f"{obj.name}: {nonmanifold} non-manifold edges")
        if len(comps) > 1:
            report["critical_findings"].append(f"{obj.name}: {len(comps)} disconnected mesh components")
    expected = ["LeftHand", "RightHand", "LeftForeArm", "RightForeArm"]
    report["expected_hand_chain_bones_present"] = {n: n in bone_names for n in expected}
    report["finger_bone_names"] = sorted(n for n in bone_names if any(t in n.lower() for t in ("thumb", "index", "middle", "ring", "pinky", "finger")))
    if not report["finger_bone_names"]:
        report["critical_findings"].append("No finger bones found in the imported armature")
    if len(armatures) != 1:
        report["critical_findings"].append(f"Expected exactly one armature; found {len(armatures)}")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"report": str(output), "armatures": len(armatures), "meshes": len(meshes),
                      "findings": report["critical_findings"]}, ensure_ascii=False))
if __name__ == "__main__":
    main()
