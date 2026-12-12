#!/usr/bin/env python3
"""Read-only inventory of sharp/seam/bevel/crease/material/smoothing data around T7.19 edges."""
import hashlib
import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t719_normal_metrics import angle_degrees
from t720_shading_metrics import summarize_edge_flags, summarize_smooth_flags

SIDES = ("L", "R")
START_M, END_M, MAX_RADIAL_M = -0.020, 0.020, 0.030
THRESHOLD_DEG = 35.0


def find_rig():
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE" and o.name == "Adjustable Mannequin"]
    if len(arms) != 1:
        raise RuntimeError(f"Expected one Adjustable Mannequin armature, found {len(arms)}")
    arm = arms[0]
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and
              any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)]
    if not meshes:
        raise RuntimeError("No skinned mesh attached to armature")
    return arm, max(meshes, key=lambda o: len(o.data.vertices))


def attr_values(mesh, name, domain):
    attr = mesh.attributes.get(name)
    if attr is None or attr.domain != domain:
        return None
    return [getattr(item, "value", None) for item in attr.data]


def edge_bool(edge, attr, index, legacy_name):
    if attr is not None and index < len(attr):
        return bool(attr[index])
    return bool(getattr(edge, legacy_name, False))


def audit_side(arm, obj, side):
    mesh = obj.data
    fore, hand = arm.pose.bones.get(f"forearm.{side}"), arm.pose.bones.get(f"hand.{side}")
    if fore is None or hand is None:
        raise RuntimeError(f"Missing forearm/hand bones for {side}")
    world = obj.matrix_world
    vertices = [world @ v.co for v in mesh.vertices]
    fore_head, fore_tail, hand_head = arm.matrix_world @ fore.head, arm.matrix_world @ fore.tail, arm.matrix_world @ hand.head
    joint = (fore_tail + hand_head) * 0.5
    axis = (fore_tail - fore_head).normalized()
    selected_faces = set()
    for poly in mesh.polygons:
        center = sum((vertices[i] for i in poly.vertices), Vector()) / len(poly.vertices)
        offset = center - joint
        longitudinal = float(offset.dot(axis))
        radial = float((offset - axis * longitudinal).length)
        if START_M <= longitudinal < END_M and radial <= MAX_RADIAL_M:
            selected_faces.add(poly.index)
    edge_faces = {}
    for poly in mesh.polygons:
        ids = list(poly.vertices)
        for i in range(len(ids)):
            key = tuple(sorted((ids[i], ids[(i+1) % len(ids)])))
            edge_faces.setdefault(key, []).append(poly.index)
    region_edges = set()
    for face_id in selected_faces:
        ids = list(mesh.polygons[face_id].vertices)
        for i in range(len(ids)):
            region_edges.add(tuple(sorted((ids[i], ids[(i+1) % len(ids)]))))
    sharp_attr = attr_values(mesh, "sharp_edge", "EDGE")
    seam_attr = attr_values(mesh, "uv_seam", "EDGE")
    bevel_attr = attr_values(mesh, "bevel_weight_edge", "EDGE")
    crease_attr = attr_values(mesh, "crease_edge", "EDGE")
    edge_index_by_key = {tuple(sorted(e.vertices)): e.index for e in mesh.edges}
    normal_matrix = world.to_3x3().inverted().transposed()
    all_rows, flagged_rows = [], []
    for key in sorted(region_edges):
        linked = edge_faces.get(key, [])
        if len(linked) != 2:
            continue
        p0, p1 = (mesh.polygons[i] for i in linked)
        n0, n1 = normal_matrix @ p0.normal, normal_matrix @ p1.normal
        angle = angle_degrees(tuple(n0), tuple(n1))
        edge_index = edge_index_by_key[key]
        edge = mesh.edges[edge_index]
        row = {
            "edge_index": edge_index,
            "vertices": list(key),
            "face_indices": list(linked),
            "normal_angle_deg": round(angle, 5),
            "sharp": edge_bool(edge, sharp_attr, edge_index, "use_edge_sharp"),
            "seam": edge_bool(edge, seam_attr, edge_index, "use_seam"),
            "bevel_weight_nonzero": bool(bevel_attr is not None and abs(float(bevel_attr[edge_index] or 0.0)) > 1e-8),
            "crease_nonzero": bool(crease_attr is not None and abs(float(crease_attr[edge_index] or 0.0)) > 1e-8),
            "smooth_face_mismatch": bool(p0.use_smooth != p1.use_smooth),
            "material_boundary": bool(p0.material_index != p1.material_index),
            "adjacent_faces_smooth": [bool(p0.use_smooth), bool(p1.use_smooth)],
            "adjacent_material_indices": [int(p0.material_index), int(p1.material_index)],
        }
        all_rows.append(row)
        if angle >= THRESHOLD_DEG:
            flagged_rows.append(row)
    smooth_values = [mesh.polygons[i].use_smooth for i in selected_faces]
    return {
        "side": side,
        "sampled_face_count": len(selected_faces),
        "sampled_edge_count": len(all_rows),
        "high_angle_threshold_deg": THRESHOLD_DEG,
        "high_angle_edge_count": len(flagged_rows),
        "mesh_has_custom_normals": getattr(mesh, "has_custom_normals", None),
        "mesh_polygon_smoothing": summarize_smooth_flags(smooth_values),
        "all_region_edge_metadata": summarize_edge_flags(all_rows),
        "high_angle_edge_metadata": summarize_edge_flags(flagged_rows),
        "high_angle_edges": flagged_rows,
        "attribute_presence": {
            "sharp_edge": sharp_attr is not None,
            "uv_seam": seam_attr is not None,
            "bevel_weight_edge": bevel_attr is not None,
            "crease_edge": crease_attr is not None,
        },
        "limitations": [
            "The 35-degree cutoff is a diagnostic threshold, not a defect criterion.",
            "Polygon smooth flags and edge attributes do not fully describe final shader/rendered shading.",
            "The Blender custom-normal property is reported only if the running version exposes it.",
            "The sampled region uses face centroids inside the same wrist cylinder as T7.18/T7.19.",
            "No mesh, normals, attributes, weights, actions, poses, or source asset are modified."
        ]
    }


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 2:
        raise SystemExit("usage: blender --python script.py -- mannequin.blend output_dir")
    source, output = map(Path, args)
    output.mkdir(parents=True, exist_ok=True)
    source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    bpy.ops.wm.open_mainfile(filepath=str(source))
    arm, obj = find_rig()
    sides = {side: audit_side(arm, obj, side) for side in SIDES}
    report = {
        "read_only": True, "source_file": source.name, "source_sha256": source_sha,
        "blender": bpy.app.version_string, "armature": arm.name, "mesh": obj.name,
        "sides": sides
    }
    target = output / "t720_wrist_shading_metadata.json"
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T720_WRIST_SHADING_METADATA " + json.dumps({
        side: {"high_angle_edges": row["high_angle_edge_count"],
               "high_angle_metadata": row["high_angle_edge_metadata"]}
        for side, row in sides.items()
    }))


if __name__ == "__main__":
    main()
