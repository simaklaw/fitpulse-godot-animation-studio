#!/usr/bin/env python3
"""Read-only topology inspection of Meshy hand-weighted geometry."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
from meshy_hand_geometry_math import connected_component_sizes, cross_section_run_counts
from meshy_hand_rig_math import derive_hand_landmarks


def args():
    values = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--glb", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    return parser.parse_args(values)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_source():
    rigs = [
        obj for obj in bpy.context.scene.objects
        if obj.type == "ARMATURE"
        and "LeftHand" in obj.data.bones and "RightHand" in obj.data.bones
    ]
    if len(rigs) != 1:
        raise RuntimeError(f"Expected one Meshy armature, found {len(rigs)}")
    rig = rigs[0]
    meshes = [
        obj for obj in bpy.context.scene.objects
        if obj.type == "MESH" and any(
            modifier.type == "ARMATURE" and modifier.object == rig
            for modifier in obj.modifiers
        )
    ]
    if not meshes:
        raise RuntimeError("No skinned mesh found for Meshy armature")
    return rig, meshes


def inspect_hand(side, rig, meshes):
    group_name = side + "Hand"
    rig_inverse = rig.matrix_world.inverted()
    points = []
    selected_by_mesh = []
    edge_pairs = []
    vertex_offset = 0

    for obj in meshes:
        group = obj.vertex_groups.get(group_name)
        selected = set()
        if group is not None:
            for vertex in obj.data.vertices:
                if any(
                    assignment.group == group.index and assignment.weight >= 0.12
                    for assignment in vertex.groups
                ):
                    selected.add(vertex.index)
                    world = obj.matrix_world @ vertex.co
                    points.append(rig_inverse @ world)
        selected_by_mesh.append((obj, selected, vertex_offset))
        edge_pairs.extend(
            (vertex_offset + edge.vertices[0], vertex_offset + edge.vertices[1])
            for edge in obj.data.edges
        )
        vertex_offset += len(obj.data.vertices)

    selected_global = set()
    for obj, selected, offset in selected_by_mesh:
        selected_global.update(offset + index for index in selected)

    if len(points) < 8:
        raise RuntimeError(f"{group_name} has only {len(points)} weighted vertices")

    hand_bone = rig.data.bones[group_name]
    forearm = rig.data.bones[side + "ForeArm"]
    hips = rig.data.bones.get("Hips")
    head = rig.data.bones.get("Head")
    if hips is None or head is None:
        raise RuntimeError("Hips/Head bones required for body-up reference")

    forearm_direction = forearm.tail_local - forearm.head_local
    body_up = head.head_local - hips.head_local
    point_tuples = [tuple(float(value) for value in point) for point in points]
    landmarks = derive_hand_landmarks(
        point_tuples,
        tuple(float(value) for value in forearm_direction),
        tuple(float(value) for value in body_up),
    )
    component_sizes = connected_component_sizes(
        vertex_count=vertex_offset,
        edges=edge_pairs,
        selected_vertices=selected_global,
    )
    section_runs = cross_section_run_counts(
        point_tuples,
        landmarks["forward"],
        landmarks["spread"],
        fractions=(0.60, 0.70, 0.80, 0.90),
        bins=100,
        min_occupancy=1,
    )

    return {
        "weighted_vertex_count": len(points),
        "hand_bone_length": float((hand_bone.tail_local - hand_bone.head_local).length),
        "weighted_vertex_component_sizes": component_sizes,
        "component_count": len(component_sizes),
        "cross_section_run_counts_at_60_70_80_90_percent": section_runs,
        "max_distal_lateral_runs": max(section_runs),
        "interpretation": (
            "geometry_contains_multiple_separated_distal_branches; inspect PNG before conclusions"
            if max(section_runs) >= 3
            else "no_evidence_of_three_or_more_separated_distal_branches_in_sampled_sections"
        ),
        "landmarks": {
            "wrist_source": landmarks["wrist_source"],
            "hand_span": landmarks["hand_span"],
            "hand_width": landmarks["hand_width"],
            "forward": landmarks["forward"],
            "spread": landmarks["spread"],
        },
        "caution": (
            "Connected components and cross-section runs are topology diagnostics, "
            "not a semantic finger count. A single connected component can still "
            "contain five anatomically separate digits joined at the palm."
        ),
    }


def main():
    options = args()
    glb = options.glb.resolve()
    out = options.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    before = sha256(glb)

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    rig, meshes = find_source()
    report = {
        "task": "T7.31 read-only Meshy hand geometry topology inspection",
        "source_glb": glb.name,
        "source_sha256_before": before,
        "source_sha256_after": sha256(glb),
        "source_unchanged": before == sha256(glb),
        "source_armature_bones": len(rig.data.bones),
        "source_meshes": [obj.name for obj in meshes],
        "hands": {
            "left": inspect_hand("Left", rig, meshes),
            "right": inspect_hand("Right", rig, meshes),
        },
        "human_approved": False,
        "production_asset_modified": False,
    }
    if not report["source_unchanged"]:
        raise RuntimeError("Read-only geometry inspection changed the source GLB")
    path = out / "meshy_hand_geometry_topology_report.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
