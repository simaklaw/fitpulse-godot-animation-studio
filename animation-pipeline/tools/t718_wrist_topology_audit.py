#!/usr/bin/env python3
"""Read-only local topology/normal-flow inventory around the wrist transition."""
import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t718_topology_metrics import classify_polygon, classify_edge_alignment

SIDES = ("L", "R")
START_M, END_M, BIN_M = -0.020, 0.020, 0.0025
MAX_RADIAL_M = 0.030
SHARP_ANGLE_DEG = 35.0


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


def polygon_normal_angle(a, b):
    dot = max(-1.0, min(1.0, float(a.normalized().dot(b.normalized()))))
    return math.degrees(math.acos(dot))


def audit_side(arm, mesh, side):
    fore = arm.pose.bones.get(f"forearm.{side}")
    hand = arm.pose.bones.get(f"hand.{side}")
    if fore is None or hand is None:
        raise RuntimeError(f"Missing forearm/hand bones for {side}")
    matrix = arm.matrix_world
    fore_head, fore_tail, hand_head = matrix @ fore.head, matrix @ fore.tail, matrix @ hand.head
    joint = (fore_tail + hand_head) * 0.5
    axis = (fore_tail - fore_head).normalized()
    world = mesh.matrix_world
    vertices = [world @ v.co for v in mesh.data.vertices]
    face_rows = []
    edge_faces = {}
    for poly in mesh.data.polygons:
        keys = []
        ids = list(poly.vertices)
        for i in range(len(ids)):
            key = tuple(sorted((ids[i], ids[(i + 1) % len(ids)])))
            keys.append(key)
            edge_faces.setdefault(key, []).append(poly.index)
        center = sum((vertices[i] for i in ids), Vector()) / len(ids)
        offset = center - joint
        longitudinal = float(offset.dot(axis))
        radial = float((offset - axis * longitudinal).length)
        if START_M <= longitudinal < END_M and radial <= MAX_RADIAL_M:
            face_rows.append({
                "index": poly.index,
                "kind": classify_polygon(len(ids)),
                "longitudinal_m": longitudinal,
                "radial_m": radial,
                "normal": world.to_3x3() @ poly.normal,
                "edges": keys,
            })
    if not face_rows:
        raise RuntimeError(f"No wrist-region faces found for {side}")
    selected_ids = {row["index"] for row in face_rows}
    region_edges = {edge for row in face_rows for edge in row["edges"]}
    edge_rows = []
    for edge in region_edges:
        a, b = edge
        delta = vertices[b] - vertices[a]
        if delta.length < 1e-10:
            continue
        alignment = abs(float(delta.normalized().dot(axis)))
        linked = edge_faces.get(edge, [])
        angle = None
        if len(linked) == 2:
            p0 = mesh.data.polygons[linked[0]]
            p1 = mesh.data.polygons[linked[1]]
            n0, n1 = world.to_3x3() @ p0.normal, world.to_3x3() @ p1.normal
            angle = polygon_normal_angle(n0, n1)
        edge_rows.append({
            "key": list(edge),
            "alignment": alignment,
            "linked_face_count_global": len(linked),
            "normal_angle_deg": angle,
        })
    bins = []
    bin_count = int((END_M - START_M) / BIN_M)
    for index in range(bin_count):
        lo, hi = START_M + index * BIN_M, START_M + (index + 1) * BIN_M
        faces = [f for f in face_rows if lo <= f["longitudinal_m"] < hi]
        kinds = [f["kind"] for f in faces]
        bins.append({
            "longitudinal_range_m": [round(lo, 6), round(hi, 6)],
            "face_count": len(faces),
            "triangles": kinds.count("triangles"),
            "quads": kinds.count("quads"),
            "ngons": kinds.count("ngons"),
        })
    kinds = [f["kind"] for f in face_rows]
    boundary = sum(1 for e in edge_rows if e["linked_face_count_global"] == 1)
    nonmanifold = sum(1 for e in edge_rows if e["linked_face_count_global"] != 2)
    angles = [e["normal_angle_deg"] for e in edge_rows if e["normal_angle_deg"] is not None]
    edge_classes = {"longitudinal": 0, "transverse": 0, "oblique": 0}
    for e in edge_rows:
        kind = classify_edge_alignment(e["alignment"])
        edge_classes[kind] += 1
    sharp = sum(1 for angle in angles if angle >= SHARP_ANGLE_DEG)
    return {
        "joint_world_m": [round(float(x), 6) for x in joint],
        "forearm_tail_to_hand_head_mm": round((fore_tail - hand_head).length * 1000, 3),
        "region": {"longitudinal_range_m": [START_M, END_M], "max_radial_m": MAX_RADIAL_M},
        "face_count": len(face_rows),
        "face_types": {kind: kinds.count(kind) for kind in ("triangles", "quads", "ngons")},
        "edge_count": len(edge_rows),
        "edge_orientation": edge_classes,
        "boundary_edges": boundary,
        "nonmanifold_edges": nonmanifold,
        "adjacent_face_normal_angle": {
            "sample_count": len(angles),
            "mean_deg": sum(angles) / len(angles) if angles else None,
            "max_deg": max(angles) if angles else None,
            "over_35_deg_count": sharp,
        },
        "bins": bins,
        "limitations": [
            "Face and edge counts are local mesh topology inventory, not proof of good deformation.",
            "Edge direction is classified relative to the forearm axis; it does not reconstruct named edge loops.",
            "Normal angles use polygon normals, not custom split normals or rendered shading.",
            "Region is selected by face centroid and a cylindrical window; faces crossing its boundary may be omitted.",
            "No topology, normals, weights, actions, poses, or source assets are modified."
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
    arm, mesh = find_rig()
    result = {side: audit_side(arm, mesh, side) for side in SIDES}
    report = {
        "read_only": True,
        "source_file": source.name,
        "source_sha256": source_sha,
        "blender": bpy.app.version_string,
        "armature": arm.name,
        "mesh": mesh.name,
        "method": {"start_m": START_M, "end_m": END_M, "bin_width_m": BIN_M,
                   "max_radial_m": MAX_RADIAL_M, "sharp_normal_angle_deg": SHARP_ANGLE_DEG},
        "sides": result,
    }
    target = output / "t718_wrist_topology_audit.json"
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T718_WRIST_TOPOLOGY " + json.dumps({"output": str(target), "sides": list(result)}))


if __name__ == "__main__":
    main()
