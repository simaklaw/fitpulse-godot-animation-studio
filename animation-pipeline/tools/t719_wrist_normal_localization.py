#!/usr/bin/env python3
"""Read-only localization of wrist edges with large adjacent polygon-normal angles."""
import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t719_normal_metrics import angle_degrees, project, is_flagged

SIDES = ("L", "R")
START_M, END_M, MAX_RADIAL_M = -0.020, 0.020, 0.030
THRESHOLD_DEG = 35.0
PROJECTIONS = {"XY": (0, 1), "XZ": (0, 2), "YZ": (1, 2)}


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


def write_svg(path, side, vertices_local, edge_rows):
    width, height = 1500, 1080
    panel_w, panel_h = 470, 450
    margin = 30
    panels = [("XY", (0, 1), 0, 0), ("XZ", (0, 2), 500, 0), ("YZ", (1, 2), 1000, 0)]
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
           '<rect width="100%" height="100%" fill="#15191e"/>',
           f'<text x="30" y="34" fill="#ffffff" font-size="24">T7.19 wrist normal-angle map — {side}</text>',
           '<text x="30" y="62" fill="#b9c3cf" font-size="15">Gray: sampled region edges · Red: adjacent polygon-normal angle ≥ 35° · forearm-bone local coordinates</text>']
    for title, axes, ox, oy in panels:
        projected = [project(p, axes) for p in vertices_local]
        xs = [p[0] for p in projected] or [0.0]
        ys = [p[1] for p in projected] or [0.0]
        minx, maxx = min(xs), max(xs)
        miny, maxy = min(ys), max(ys)
        dx, dy = max(maxx-minx, 1e-6), max(maxy-miny, 1e-6)
        inner_x, inner_y = ox + margin, oy + 95
        inner_w, inner_h = panel_w - 2*margin, panel_h - 125
        def xy(point):
            p = project(point, axes)
            return (inner_x + (p[0]-minx)/dx*inner_w,
                    inner_y + inner_h - (p[1]-miny)/dy*inner_h)
        svg.append(f'<rect x="{ox+10}" y="{oy+78}" width="{panel_w-20}" height="{panel_h-90}" fill="#20262d" stroke="#56616d"/>')
        svg.append(f'<text x="{ox+margin}" y="{oy+90}" fill="#ffffff" font-size="18">{title}</text>')
        for row in edge_rows:
            a, b = row["vertices_local"]
            x1, y1 = xy(a); x2, y2 = xy(b)
            color = "#ff665e" if row["flagged"] else "#84909b"
            opacity = "0.95" if row["flagged"] else "0.35"
            stroke = "2.0" if row["flagged"] else "0.8"
            svg.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="{color}" stroke-opacity="{opacity}" stroke-width="{stroke}"/>')
    svg.append('</svg>')
    path.write_text("\n".join(svg), encoding="utf-8")


def audit_side(arm, mesh, side, output):
    fore = arm.pose.bones.get(f"forearm.{side}")
    hand = arm.pose.bones.get(f"hand.{side}")
    if fore is None or hand is None:
        raise RuntimeError(f"Missing forearm/hand bones for {side}")
    arm_world_inv = arm.matrix_world.inverted()
    fore_inv = fore.matrix.inverted()
    matrix = mesh.matrix_world
    world_vertices = [matrix @ v.co for v in mesh.data.vertices]
    local_vertices = [fore_inv @ (arm_world_inv @ p) for p in world_vertices]
    fore_head = arm.matrix_world @ fore.head
    fore_tail = arm.matrix_world @ fore.tail
    hand_head = arm.matrix_world @ hand.head
    joint = (fore_tail + hand_head) * 0.5
    axis = (fore_tail - fore_head).normalized()
    selected_faces = set()
    for poly in mesh.data.polygons:
        center = sum((world_vertices[i] for i in poly.vertices), Vector()) / len(poly.vertices)
        offset = center - joint
        longitudinal = float(offset.dot(axis))
        radial = float((offset - axis * longitudinal).length)
        if START_M <= longitudinal < END_M and radial <= MAX_RADIAL_M:
            selected_faces.add(poly.index)
    region_vertex_ids = {vertex for face_id in selected_faces for vertex in mesh.data.polygons[face_id].vertices}
    edge_faces = {}
    for poly in mesh.data.polygons:
        ids = list(poly.vertices)
        for i in range(len(ids)):
            edge = tuple(sorted((ids[i], ids[(i+1) % len(ids)])))
            edge_faces.setdefault(edge, []).append(poly.index)
    edge_rows = []
    region_edges = set()
    for face_id in selected_faces:
        ids = list(mesh.data.polygons[face_id].vertices)
        for i in range(len(ids)):
            region_edges.add(tuple(sorted((ids[i], ids[(i+1) % len(ids)]))))
    normal_matrix = matrix.to_3x3().inverted().transposed()
    for edge in sorted(region_edges):
        linked = edge_faces.get(edge, [])
        if len(linked) != 2:
            continue
        p0, p1 = (mesh.data.polygons[index] for index in linked)
        n0 = normal_matrix @ p0.normal
        n1 = normal_matrix @ p1.normal
        angle = angle_degrees(tuple(n0), tuple(n1))
        a, b = local_vertices[edge[0]], local_vertices[edge[1]]
        edge_rows.append({
            "edge_vertex_indices": list(edge),
            "linked_face_indices": list(linked),
            "normal_angle_deg": round(angle, 5),
            "flagged": is_flagged(angle, THRESHOLD_DEG),
            "vertices_local": [[round(float(v), 6) for v in a], [round(float(v), 6) for v in b]],
            "midpoint_local": [round(float(v), 6) for v in (a+b)*0.5],
        })
    flagged = [row for row in edge_rows if row["flagged"]]
    report = {
        "side": side,
        "coordinate_space": "forearm pose-bone local coordinates",
        "sampled_face_count": len(selected_faces),
        "sampled_edge_count": len(edge_rows),
        "flagged_edge_count": len(flagged),
        "threshold_deg": THRESHOLD_DEG,
        "flagged_edges": flagged,
        "all_sampled_edges": edge_rows,
        "limitations": [
            "The 35-degree value is a review threshold, not a defect verdict.",
            "Polygon normals are transformed with the inverse-transpose world matrix; custom split normals and rendered shading are not measured.",
            "Edges are selected from faces whose centroids lie in the sampled wrist cylinder; boundary-crossing faces may be omitted.",
            "The map shows projected edge segments in bone-local XY/XZ/YZ planes, not a full 3D interactive view.",
            "No mesh, normals, weights, actions, poses, or source asset are modified."
        ]
    }
    region_vertices_local = [local_vertices[index] for index in sorted(region_vertex_ids)]
    write_svg(output / f"t719_wrist_normal_map_{side}.svg", side, region_vertices_local, edge_rows)
    return report


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 2:
        raise SystemExit("usage: blender --python script.py -- mannequin.blend output_dir")
    source, output = map(Path, args)
    output.mkdir(parents=True, exist_ok=True)
    source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    bpy.ops.wm.open_mainfile(filepath=str(source))
    arm, mesh = find_rig()
    sides = {side: audit_side(arm, mesh, side, output) for side in SIDES}
    report = {
        "read_only": True, "source_file": source.name, "source_sha256": source_sha,
        "blender": bpy.app.version_string, "armature": arm.name, "mesh": mesh.name,
        "sides": sides,
        "summary": {side: {"sampled_edges": data["sampled_edge_count"],
                           "flagged_edges": data["flagged_edge_count"]}
                    for side, data in sides.items()}
    }
    target = output / "t719_wrist_normal_localization.json"
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T719_WRIST_NORMAL_LOCALIZATION " + json.dumps(report["summary"]))


if __name__ == "__main__":
    main()
