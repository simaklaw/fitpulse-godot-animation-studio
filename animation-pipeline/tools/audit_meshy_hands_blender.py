#!/usr/bin/env python3
"""Read-only spatial audit of Meshy armature, skin weights and hand geometry.

Important: Blender's Bone.tail_local / Bone.length describe the bone's display
shape, not the next joint position in a GLTF skeleton. Segment lengths here are
therefore measured head-to-child-head in world space.
"""
import bpy
import bmesh
import json
import sys
from collections import defaultdict, deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from meshy_rig_metrics import distance3, summarize_weighted_points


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
            vertex = queue.pop()
            count += 1
            for neighbor in adjacency[vertex]:
                if neighbor not in seen:
                    seen.add(neighbor)
                    queue.append(neighbor)
        sizes.append(count)
    sizes.sort(reverse=True)
    return sizes


def matrix_rows(matrix):
    return [[round(float(value), 7) for value in row] for row in matrix]


def object_bounds_world(obj):
    points = [obj.matrix_world @ vertex.co for vertex in obj.data.vertices]
    if not points:
        return None
    return {
        "min": [round(min(p[i] for p in points), 6) for i in range(3)],
        "max": [round(max(p[i] for p in points), 6) for i in range(3)],
    }


def main():
    source, output = args_after_dash()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(source))
    armatures = [obj for obj in bpy.context.scene.objects if obj.type == "ARMATURE"]
    meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    report = {
        "source": source.name,
        "blender_version": bpy.app.version_string,
        "armature_count": len(armatures),
        "mesh_count": len(meshes),
        "armatures": [],
        "meshes": [],
        "structural_findings": [],
        "topology_observations": [],
    }

    bone_names = set()
    for arm in armatures:
        bones = list(arm.data.bones)
        bone_names.update(bone.name for bone in bones)
        joint_positions = {
            bone.name: arm.matrix_world @ bone.head_local for bone in bones
        }
        bone_rows = []
        for bone in bones:
            joint = joint_positions[bone.name]
            parent_joint = joint_positions.get(bone.parent.name) if bone.parent else None
            world_matrix = arm.matrix_world @ bone.matrix_local
            rotation = world_matrix.to_quaternion()
            bone_rows.append({
                "name": bone.name,
                "parent": bone.parent.name if bone.parent else None,
                "joint_origin_world": [round(float(v), 7) for v in joint],
                "parent_to_joint_length_world": (
                    round(distance3(parent_joint, joint), 7) if parent_joint else None
                ),
                "world_rotation_xyzw": [
                    round(rotation.x, 7), round(rotation.y, 7),
                    round(rotation.z, 7), round(rotation.w, 7)
                ],
                # Kept only as explicitly labelled display metadata.
                "display_tail_world": [
                    round(float(v), 7) for v in (arm.matrix_world @ bone.tail_local)
                ],
                "display_length_local": round(float(bone.length), 7),
            })
        report["armatures"].append({
            "name": arm.name,
            "bone_count": len(bones),
            "object_scale": [round(float(v), 7) for v in arm.matrix_world.to_scale()],
            "matrix_world": matrix_rows(arm.matrix_world),
            "bones": bone_rows,
        })

    for obj in meshes:
        mesh = obj.data
        bm = bmesh.new()
        bm.from_mesh(mesh)
        nonmanifold = sum(1 for edge in bm.edges if not edge.is_manifold)
        boundary = sum(1 for edge in bm.edges if edge.is_boundary)
        bm.free()

        group_by_index = {group.index: group.name for group in obj.vertex_groups}
        group_weight = defaultdict(lambda: {"vertices": 0, "weight_sum": 0.0, "weight_max": 0.0})
        group_points = defaultdict(list)
        zero_weight = 0
        max_influences = 0
        for vertex in mesh.vertices:
            weights = [(group_by_index.get(item.group, str(item.group)), float(item.weight))
                       for item in vertex.groups if item.weight > 1e-6]
            if not weights:
                zero_weight += 1
            max_influences = max(max_influences, len(weights))
            world_position = obj.matrix_world @ vertex.co
            for name, weight in weights:
                entry = group_weight[name]
                entry["vertices"] += 1
                entry["weight_sum"] += weight
                entry["weight_max"] = max(entry["weight_max"], weight)
                if weight > 0.05 and any(token in name.lower() for token in
                                         ("hand", "wrist", "forearm", "thumb", "finger")):
                    group_points[name].append((world_position, weight))

        for value in group_weight.values():
            if value["vertices"]:
                value["weight_mean"] = round(value["weight_sum"] / value["vertices"], 7)
            value.pop("weight_sum", None)

        hand_groups = {
            name: value for name, value in group_weight.items()
            if any(token in name.lower() for token in
                   ("hand", "wrist", "forearm", "thumb", "finger"))
        }
        hand_spatial = {
            name: summarize_weighted_points(rows) for name, rows in group_points.items()
        }
        components = connected_components(mesh)
        modifiers = [{
            "name": modifier.name,
            "type": modifier.type,
            "target_armature": modifier.object.name if modifier.type == "ARMATURE" and modifier.object else None,
        } for modifier in obj.modifiers]
        mesh_report = {
            "name": obj.name,
            "vertices": len(mesh.vertices),
            "edges": len(mesh.edges),
            "polygons": len(mesh.polygons),
            "object_scale": [round(float(v), 7) for v in obj.matrix_world.to_scale()],
            "matrix_world": matrix_rows(obj.matrix_world),
            "dimensions_world": [round(float(v), 6) for v in obj.dimensions],
            "bounds_world": object_bounds_world(obj),
            "modifiers": modifiers,
            "nonmanifold_edges": nonmanifold,
            "boundary_edges": boundary,
            "connected_component_vertex_counts_top20": components[:20],
            "connected_component_count": len(components),
            "zero_weight_vertices": zero_weight,
            "max_vertex_influences": max_influences,
            "vertex_group_count": len(obj.vertex_groups),
            "hand_wrist_finger_groups": hand_groups,
            "hand_group_spatial_world": hand_spatial,
        }
        report["meshes"].append(mesh_report)
        # Open boundaries and disconnected shells are measurements, not automatic
        # failures: character assets often contain intentionally separate surfaces.
        if nonmanifold or len(components) > 1:
            report["topology_observations"].append({
                "mesh": obj.name,
                "boundary_edges": boundary,
                "nonmanifold_edges": nonmanifold,
                "connected_components": len(components),
            })
        if zero_weight and len(obj.vertex_groups) > 0:
            report["structural_findings"].append(
                f"{obj.name}: {zero_weight} vertices have no skin weights"
            )

    expected = ["LeftHand", "RightHand", "LeftForeArm", "RightForeArm"]
    report["expected_hand_chain_bones_present"] = {
        name: name in bone_names for name in expected
    }
    report["finger_bone_names"] = sorted(
        name for name in bone_names
        if any(token in name.lower() for token in
               ("thumb", "index", "middle", "ring", "pinky", "finger"))
    )
    if not report["finger_bone_names"]:
        report["structural_findings"].append(
            "No finger bones: each hand is driven as a single rigid skinned region"
        )
    if len(armatures) != 1:
        report["structural_findings"].append(
            f"Expected exactly one armature; found {len(armatures)}"
        )

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({
        "report": str(output),
        "armatures": len(armatures),
        "meshes": len(meshes),
        "structural_findings": report["structural_findings"],
        "topology_observations": report["topology_observations"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
