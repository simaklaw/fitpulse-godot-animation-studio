#!/usr/bin/env python3
"""Read-only coordinate-space and transform audit for Meshy hand rigs."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector


def parse_args():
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


def vec(value):
    return [float(component) for component in value]


def matrix_rows(matrix):
    return [[float(value) for value in row] for row in matrix]


def stats(values):
    ordered = sorted(float(value) for value in values)
    if not ordered:
        return None
    def percentile(fraction):
        position = (len(ordered) - 1) * fraction
        low = int(position)
        high = min(low + 1, len(ordered) - 1)
        mix = position - low
        return ordered[low] * (1.0 - mix) + ordered[high] * mix
    return {
        "min": ordered[0], "p05": percentile(0.05),
        "median": percentile(0.50), "p95": percentile(0.95),
        "max": ordered[-1], "span": ordered[-1] - ordered[0],
    }


def inspect_hand(side, rig, meshes):
    hand_name = side + "Hand"
    forearm = rig.data.bones.get(side + "ForeArm")
    hand = rig.data.bones.get(hand_name)
    if forearm is None or hand is None:
        raise RuntimeError(f"Missing {side} forearm/hand bones")

    rig_linear = rig.matrix_world.to_3x3()
    forearm_local = forearm.tail_local - forearm.head_local
    forearm_world = (rig_linear @ forearm_local).normalized()
    bone_local_length = (hand.tail_local - hand.head_local).length
    bone_world_head = rig.matrix_world @ hand.head_local
    bone_world_tail = rig.matrix_world @ hand.tail_local
    bone_world_length = (bone_world_tail - bone_world_head).length

    world_points = []
    mesh_entries = []
    for obj in meshes:
        group = obj.vertex_groups.get(hand_name)
        selected = []
        if group is not None:
            for vertex in obj.data.vertices:
                weight = next(
                    (assignment.weight for assignment in vertex.groups
                     if assignment.group == group.index),
                    0.0,
                )
                if weight >= 0.12:
                    selected.append((vertex.index, weight, obj.matrix_world @ vertex.co))
        if selected:
            mesh_entries.append({
                "name": obj.name,
                "selected_vertex_count": len(selected),
                "matrix_world": matrix_rows(obj.matrix_world),
                "matrix_world_3x3_determinant": float(obj.matrix_world.to_3x3().determinant()),
                "scale": vec(obj.matrix_world.to_scale()),
                "dimensions": vec(obj.dimensions),
            })
            world_points.extend(item[2] for item in selected)

    if len(world_points) < 8:
        raise RuntimeError(f"{hand_name}: only {len(world_points)} weighted vertices found")

    projections = [(point - bone_world_head).dot(forearm_world) for point in world_points]
    lateral_axis = Vector((0, 0, 1)).cross(forearm_world)
    if lateral_axis.length < 1e-6:
        lateral_axis = Vector((0, 1, 0)).cross(forearm_world)
    lateral_axis.normalize()
    lateral = [(point - bone_world_head).dot(lateral_axis) for point in world_points]
    cloud_span = max(projections) - min(projections)

    return {
        "weighted_vertex_count": len(world_points),
        "bone_local_length": float(bone_local_length),
        "bone_world_length": float(bone_world_length),
        "weighted_cloud_world_longitudinal_projection": stats(projections),
        "weighted_cloud_world_lateral_projection": stats(lateral),
        "bone_world_to_cloud_world_span_ratio": (
            float(bone_world_length / cloud_span) if cloud_span > 1e-10 else None
        ),
        "bone_world_head": vec(bone_world_head),
        "bone_world_tail": vec(bone_world_tail),
        "forearm_direction_world": vec(forearm_world),
        "mesh_objects": mesh_entries,
        "interpretation": (
            "bone_and_cloud_world_lengths_are_comparable"
            if cloud_span > 1e-10 and 0.25 <= bone_world_length / cloud_span <= 4.0
            else "bone_and_cloud_world_lengths_differ_substantially; inspect transforms_and_bind_space"
        ),
    }


def main():
    options = parse_args()
    glb = options.glb.resolve()
    out = options.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    before = sha256(glb)

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    bpy.ops.import_scene.gltf(filepath=str(glb))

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
        raise RuntimeError("No skinned mesh found")

    scene = bpy.context.scene
    report = {
        "task": "T7.32 read-only Meshy coordinate-space and transform audit",
        "source_glb": glb.name,
        "source_sha256_before": before,
        "source_sha256_after": sha256(glb),
        "source_unchanged": before == sha256(glb),
        "production_asset_modified": False,
        "human_approved": False,
        "scene_unit_settings": {
            "system": scene.unit_settings.system,
            "scale_length": float(scene.unit_settings.scale_length),
        },
        "armature": {
            "name": rig.name,
            "matrix_world": matrix_rows(rig.matrix_world),
            "matrix_world_3x3_determinant": float(rig.matrix_world.to_3x3().determinant()),
            "scale": vec(rig.matrix_world.to_scale()),
            "bone_count": len(rig.data.bones),
        },
        "hands": {
            "left": inspect_hand("Left", rig, meshes),
            "right": inspect_hand("Right", rig, meshes),
        },
        "caution": (
            "All length comparisons use world-space quantities. This audit does not "
            "change transforms, apply scale, rebind, alter weights, or edit geometry. "
            "A length ratio alone cannot establish bind-pose correctness."
        ),
    }
    if not report["source_unchanged"]:
        raise RuntimeError("Read-only transform audit changed source GLB")
    target = out / "meshy_hand_transform_audit.json"
    target.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
