#!/usr/bin/env python3
"""Build an experimental, non-destructive Meshy finger-rig candidate from a Godot hand audit.

The source GLB is only imported. New bones and single-bone vertex assignments are
written to a separate candidate GLB; the source model and app assets are untouched.
"""
import argparse
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Quaternion, Vector

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from finger_rig_geometry import DIGIT_CHAINS, finger_bone_names, nearest_digit_segment


MAX_SURFACE_DISTANCE_M = 0.020
MIN_HAND_WEIGHT = 0.05
PALM_CUTOFF_FRACTION = 0.25


def arguments():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--diagnostic", required=True)
    parser.add_argument("--map-input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--map-output", required=True)
    parser.add_argument("--report", required=True)
    return parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])


def required_vec3(value, label):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise SystemExit(f"{label}: expected three numeric coordinates")
    result = tuple(float(v) for v in value)
    if not all(math.isfinite(v) for v in result):
        raise SystemExit(f"{label}: non-finite coordinate")
    return result


def required_quaternion_xyzw(value, label):
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise SystemExit(f"{label}: expected quaternion [x, y, z, w]")
    x, y, z, w = (float(v) for v in value)
    if not all(math.isfinite(v) for v in (x, y, z, w)):
        raise SystemExit(f"{label}: non-finite quaternion")
    q = Quaternion((w, x, y, z))
    if q.magnitude < 1e-6:
        raise SystemExit(f"{label}: degenerate quaternion")
    q.normalize()
    return q


def find_scene_objects():
    armatures = [obj for obj in bpy.context.scene.objects if obj.type == "ARMATURE"]
    meshes = [
        obj for obj in bpy.context.scene.objects
        if obj.type == "MESH" and any(mod.type == "ARMATURE" for mod in obj.modifiers)
    ]
    if len(armatures) != 1 or len(meshes) != 1:
        raise SystemExit(
            f"expected one armature and one skinned mesh; got {len(armatures)} armatures, {len(meshes)} skinned meshes"
        )
    return armatures[0], meshes[0]


def side_data(report, side):
    data = report.get("finger_geometry_fit", {}).get("sides", {}).get(side)
    if not isinstance(data, dict) or not data.get("available"):
        raise SystemExit(f"finger geometry fit is unavailable for side {side}")
    positions = data.get("candidate_joint_origins_target_hand_local")
    rotations = data.get("candidate_joint_rest_rotations_target_hand_local")
    if not isinstance(positions, dict) or not isinstance(rotations, dict):
        raise SystemExit(
            f"Godot audit is missing hand-local candidate transforms for side {side}; "
            "run the updated audit_hand_transfer.gd first"
        )
    expected = finger_bone_names(side)
    missing = [name for name in expected if name not in positions or name not in rotations]
    if missing:
        raise SystemExit(f"side {side}: missing candidate finger transforms: {missing}")
    return data, positions, rotations


def make_chain_segments(side, positions):
    segments = []
    chain_positions = {}
    for digit, stems in DIGIT_CHAINS.items():
        names = [f"{stem}_{side}" for stem in stems]
        points = [Vector(required_vec3(positions[name], name)) for name in names]
        for index in range(len(names) - 1):
            segments.append((digit, names[index], points[index], points[index + 1]))
        last_length = (points[-1] - points[-2]).length
        if last_length <= 0.003:
            raise SystemExit(f"{names[-1]}: preceding finger segment is degenerate")
        direction = (points[-1] - points[-2]).normalized()
        segments.append((digit, names[-1], points[-1], points[-1] + direction * last_length * 0.75))
        chain_positions[digit] = (names, points)
    return segments, chain_positions


def create_finger_bones(armature, side, hand_bone, positions, rotations):
    edit_bones = armature.data.edit_bones
    hand_edit = edit_bones.get(hand_bone)
    if hand_edit is None:
        raise SystemExit(f"missing hand parent bone {hand_bone}")
    # Blender stores this armature in centimetre-like local units under a 0.01
    # object scale. Godot's audit exports hand-local candidate positions in metres.
    armature_scale = armature.matrix_world.to_scale()
    if min(armature_scale) <= 0.0 or max(armature_scale) - min(armature_scale) > 1e-5:
        raise SystemExit(f"expected a positive uniform armature scale, got {tuple(armature_scale)}")
    hand_matrix = hand_edit.matrix.copy()
    hand_basis = hand_matrix.to_3x3().normalized()
    created = []
    axis_deviations = []

    for digit, stems in DIGIT_CHAINS.items():
        names = [f"{stem}_{side}" for stem in stems]
        points_local_m = [Vector(required_vec3(positions[name], name)) for name in names]
        points_local = [
            Vector((point.x / armature_scale.x, point.y / armature_scale.y, point.z / armature_scale.z))
            for point in points_local_m
        ]
        points_armature = [hand_matrix @ point for point in points_local]
        parent = hand_edit
        for index, name in enumerate(names):
            head = points_armature[index]
            if index + 1 < len(points_armature):
                tail = points_armature[index + 1]
            else:
                previous_length = (points_armature[index] - points_armature[index - 1]).length
                direction = (points_armature[index] - points_armature[index - 1]).normalized()
                tail = head + direction * previous_length * 0.75
            length_local = (tail - head).length
            length_m = length_local * armature_scale.x
            if length_m < 0.003 or length_m > 0.08:
                raise SystemExit(f"{name}: implausible candidate bone length {length_m:.5f}m")

            local_rotation = required_quaternion_xyzw(rotations[name], name)
            desired_basis = (hand_basis @ local_rotation.to_matrix()).normalized()
            desired_y = (desired_basis @ Vector((0.0, 1.0, 0.0))).normalized()
            segment_y = (tail - head).normalized()
            deviation = math.degrees(desired_y.angle(segment_y))
            axis_deviations.append({"bone": name, "y_axis_vs_segment_deg": round(deviation, 3)})

            bone = edit_bones.new(name)
            bone.head = head
            bone.tail = tail
            bone.parent = parent
            bone.use_connect = False
            bone.use_deform = True
            desired_z = desired_basis @ Vector((0.0, 0.0, 1.0))
            bone.align_roll(desired_z)
            parent = bone
            created.append(name)

    return created, axis_deviations


def safe_group_weight(group, vertex_index):
    try:
        return float(group.weight(vertex_index))
    except RuntimeError:
        return 0.0


def build_segments_in_hand_space(side, positions):
    segments, _ = make_chain_segments(side, positions)
    return [
        (digit, bone, tuple(start), tuple(end))
        for digit, bone, start, end in segments
    ]


def assign_finger_weights(mesh_obj, armature, side, geometry, positions):
    hand_name = "LeftHand" if side == "l" else "RightHand"
    hand_group = mesh_obj.vertex_groups.get(hand_name)
    if hand_group is None:
        raise SystemExit(f"mesh has no existing hand vertex group {hand_name}")

    hand_bone = armature.data.bones.get(hand_name)
    if hand_bone is None:
        raise SystemExit(f"armature has no hand bone {hand_name}")
    hand_matrix_inverse = hand_bone.matrix_local.inverted()
    armature_world_inverse = armature.matrix_world.inverted()
    armature_scale = armature.matrix_world.to_scale()
    mesh_world = mesh_obj.matrix_world
    axis = Vector(required_vec3(geometry["target_mesh_finger_axis_local"], f"{side} finger axis")).normalized()
    radius = float(geometry["target_hand_mesh_radius_m"])
    if not math.isfinite(radius) or radius <= 0.01:
        raise SystemExit(f"{side}: implausible hand surface radius {radius}")
    cutoff = radius * PALM_CUTOFF_FRACTION
    segments = build_segments_in_hand_space(side, positions)
    finger_groups = {
        name: mesh_obj.vertex_groups.new(name=name)
        for name in finger_bone_names(side)
    }
    summary = {
        digit: {"vertices_reassigned": 0, "distance_samples_m": []}
        for digit in DIGIT_CHAINS
    }
    considered = 0
    outside_radius = 0
    palm_kept = 0

    for vertex in mesh_obj.data.vertices:
        hand_weight = safe_group_weight(hand_group, vertex.index)
        if hand_weight < MIN_HAND_WEIGHT:
            continue
        world_point = mesh_world @ vertex.co
        armature_point = armature_world_inverse @ world_point
        hand_local_arm_units = hand_matrix_inverse @ armature_point
        hand_local_point = Vector((
            hand_local_arm_units.x * armature_scale.x,
            hand_local_arm_units.y * armature_scale.y,
            hand_local_arm_units.z * armature_scale.z,
        ))
        if hand_local_point.dot(axis) < cutoff:
            palm_kept += 1
            continue
        considered += 1
        nearest = nearest_digit_segment(tuple(hand_local_point), segments)
        if nearest is None or nearest["distance"] > MAX_SURFACE_DISTANCE_M:
            outside_radius += 1
            continue
        bone_name = nearest["bone"]
        # Replace, rather than add to, the old hand influence. This keeps each
        # vertex's total skin weight and influence count unchanged.
        finger_groups[bone_name].add([vertex.index], hand_weight, "REPLACE")
        hand_group.remove([vertex.index])
        summary[nearest["digit"]]["vertices_reassigned"] += 1
        summary[nearest["digit"]]["distance_samples_m"].append(float(nearest["distance"]))

    for digit, row in summary.items():
        distances = sorted(row.pop("distance_samples_m"))
        row["median_distance_m"] = (
            round(distances[len(distances) // 2], 6) if distances else None
        )
        row["p90_distance_m"] = (
            round(distances[int((len(distances) - 1) * 0.90)], 6) if distances else None
        )
        row["bone_groups"] = [
            name for name in finger_bone_names(side)
            if any(name == stem + "_" + side for stem in DIGIT_CHAINS[digit])
        ]
        if row["vertices_reassigned"] < 20:
            raise SystemExit(
                f"{side}/{digit}: only {row['vertices_reassigned']} vertices assigned; "
                "refusing to export a misleading finger rig"
            )

    return {
        "hand_group": hand_name,
        "distal_vertices_considered": considered,
        "palm_vertices_kept_on_hand_bone": palm_kept,
        "distal_vertices_outside_20mm_kept_on_hand_bone": outside_radius,
        "max_surface_distance_m": MAX_SURFACE_DISTANCE_M,
        "digits": summary,
        "total_vertices_reassigned": sum(v["vertices_reassigned"] for v in summary.values()),
    }


def main():
    args = arguments()
    source = Path(args.input).resolve()
    diagnostic_path = Path(args.diagnostic).resolve()
    map_input = Path(args.map_input).resolve()
    output = Path(args.output).resolve()
    map_output = Path(args.map_output).resolve()
    report_path = Path(args.report).resolve()
    for path in (source, diagnostic_path, map_input):
        if not path.is_file():
            raise SystemExit(f"required input file not found: {path}")

    diagnostic = json.loads(diagnostic_path.read_text(encoding="utf-8"))
    map_doc = json.loads(map_input.read_text(encoding="utf-8"))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(source))
    armature, mesh_obj = find_scene_objects()

    existing_bones = {bone.name for bone in armature.data.bones}
    expected_fingers = finger_bone_names("l") + finger_bone_names("r")
    conflicts = sorted(existing_bones.intersection(expected_fingers))
    if conflicts:
        raise SystemExit(f"source rig unexpectedly already contains candidate finger bones: {conflicts}")

    side_inputs = {}
    for side, hand_name in (("l", "LeftHand"), ("r", "RightHand")):
        geometry, positions, rotations = side_data(diagnostic, side)
        side_inputs[side] = (geometry, positions, rotations)

    bpy.context.view_layer.objects.active = armature
    bpy.ops.object.select_all(action="DESELECT")
    armature.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    edit_reports = {}
    for side, hand_name in (("l", "LeftHand"), ("r", "RightHand")):
        geometry, positions, rotations = side_inputs[side]
        created, deviations = create_finger_bones(
            armature, side, hand_name, positions, rotations
        )
        edit_reports[side] = {
            "created_bone_count": len(created),
            "created_bones": created,
            "max_y_axis_vs_segment_deg": max(row["y_axis_vs_segment_deg"] for row in deviations),
            "orientation_deviations": deviations,
        }
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.update()

    weight_reports = {}
    for side in ("l", "r"):
        geometry, positions, _ = side_inputs[side]
        weight_reports[side] = assign_finger_weights(
            mesh_obj, armature, side, geometry, positions
        )

    new_bones = expected_fingers
    armature_bone_names = {bone.name for bone in armature.data.bones}
    missing_bones = sorted(set(new_bones) - armature_bone_names)
    if missing_bones:
        raise SystemExit(f"Blender armature lost new finger bones: {missing_bones}")

    base_map_names = {
        row.get("meshy") for row in map_doc.get("bone_map", []) if row.get("meshy")
    }
    for side in ("l", "r"):
        for name in finger_bone_names(side):
            if name in base_map_names:
                raise SystemExit(f"bone map already contains finger entry {name}")
            map_doc.setdefault("bone_map", []).append({
                "meshy": name,
                "ue": name,
                "chain": "finger_l" if side == "l" else "finger_r",
            })
    map_doc["target_skeleton_style"] = "Meshy with source-compatible articulated finger chains (preview candidate)"

    output.parent.mkdir(parents=True, exist_ok=True)
    map_output.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(
        filepath=str(output),
        export_format="GLB",
        export_skins=True,
        export_animations=False,
        export_apply=False,
    )
    map_output.write_text(json.dumps(map_doc, indent=2, ensure_ascii=False), encoding="utf-8")

    report = {
        "source": source.name,
        "candidate": output.name,
        "method": (
            "38 source-compatible deform bones placed from source-derived hand-local rest transforms; "
            "distal hand vertices within 20mm of the nearest digit segment are reassigned from the "
            "existing hand group to exactly one finger segment group"
        ),
        "bone_count_before": len(existing_bones),
        "finger_bones_added": len(new_bones),
        "bone_count_after": len(armature.data.bones),
        "vertex_count": len(mesh_obj.data.vertices),
        "max_surface_distance_m": MAX_SURFACE_DISTANCE_M,
        "palm_cutoff_fraction": PALM_CUTOFF_FRACTION,
        "bone_placement": edit_reports,
        "weight_assignment": weight_reports,
        "source_asset_modified": False,
        "human_approved": False,
        "limitations": [
            "preview-only candidate; no approval or production asset replacement",
            "single-segment weights intentionally preserve the original influence count; joint blending is not yet applied",
            "source finger tracks are mostly one-key static pose tracks; this does not create a new thumbs-up grip",
        ],
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
