#!/usr/bin/env python3
"""Build a temporary mesh-only forearm-thickening candidate; never edits source GLB."""
import bpy
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from forearm_profile import expansion_factor


def args_after_dash():
    if "--" not in sys.argv:
        raise SystemExit("expected -- --input source.glb --output candidate.glb --report report.json")
    args = sys.argv[sys.argv.index("--") + 1:]
    result = {}
    index = 0
    while index < len(args):
        if args[index].startswith("--") and index + 1 < len(args):
            result[args[index][2:]] = args[index + 1]
            index += 2
        else:
            index += 1
    for key in ("input", "output", "report"):
        if key not in result:
            raise SystemExit(f"missing --{key}")
    return result


def main():
    args = args_after_dash()
    source = Path(args["input"]).resolve()
    output = Path(args["output"]).resolve()
    report_path = Path(args["report"]).resolve()
    if not source.is_file():
        raise SystemExit(f"source GLB not found: {source}")

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(source))
    armatures = [obj for obj in bpy.context.scene.objects if obj.type == "ARMATURE"]
    meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    if len(armatures) != 1 or not meshes:
        raise SystemExit(f"expected one armature and at least one mesh; got {len(armatures)} and {len(meshes)}")
    armature = armatures[0]
    reports = []
    total_changed = 0
    peak_expansion = 0.18

    for side in ("Left", "Right"):
        bone_name = side + "ForeArm"
        bone = armature.data.bones.get(bone_name)
        if bone is None:
            raise SystemExit(f"missing expected forearm bone: {bone_name}")
        elbow_world = armature.matrix_world @ bone.head_local
        hand_bone = armature.data.bones.get(side + "Hand")
        if hand_bone is None:
            raise SystemExit(f"missing expected hand bone: {side}Hand")
        wrist_world = armature.matrix_world @ hand_bone.head_local
        axis = wrist_world - elbow_world
        segment_length = axis.length
        if segment_length <= 1e-6:
            raise SystemExit(f"degenerate forearm segment: {bone_name}")
        axis.normalize()
        side_changed = 0
        side_weighted = 0
        side_in_segment = 0
        side_max = 1.0

        for mesh_obj in meshes:
            group = mesh_obj.vertex_groups.get(bone_name)
            if group is None:
                continue
            inverse_world = mesh_obj.matrix_world.inverted()
            for vertex in mesh_obj.data.vertices:
                weight = 0.0
                for assignment in vertex.groups:
                    if assignment.group == group.index:
                        weight = assignment.weight
                        break
                if weight <= 0.05:
                    continue
                side_weighted += 1
                world_position = mesh_obj.matrix_world @ vertex.co
                along = (world_position - elbow_world).dot(axis)
                t = along / segment_length
                if t <= 0.0 or t >= 1.0:
                    continue
                side_in_segment += 1
                axis_point = elbow_world + axis * along
                radial = world_position - axis_point
                factor = expansion_factor(t, weight, peak_expansion)
                if factor <= 1.0001:
                    continue
                new_world = axis_point + radial * factor
                vertex.co = inverse_world @ new_world
                side_changed += 1
                side_max = max(side_max, factor)
        total_changed += side_changed
        reports.append({
            "side": side.lower(),
            "bone": bone_name,
            "segment_length_m": round(segment_length, 6),
            "weighted_vertices_considered": side_weighted,
            "weighted_vertices_inside_forearm_segment": side_in_segment,
            "vertices_modified": side_changed,
            "max_radial_expansion_factor": round(side_max, 5),
        })

    if total_changed < 100:
        raise SystemExit(f"too few vertices modified: {total_changed}")
    output.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(filepath=str(output), export_format="GLB", export_apply=False)
    report = {
        "source": source.name,
        "candidate": output.name,
        "method": "mesh-vertex radial expansion around forearm bone axis; skin weights retained; bones and animation unchanged",
        "peak_expansion": peak_expansion,
        "total_vertices_modified": total_changed,
        "sides": reports,
        "source_asset_modified": False,
        "human_approved": False,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
