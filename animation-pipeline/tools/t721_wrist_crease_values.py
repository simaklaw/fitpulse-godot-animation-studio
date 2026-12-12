#!/usr/bin/env python3
"""Read-only exact crease values and modifier-stack inventory around both wrists."""
import hashlib
import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t719_normal_metrics import angle_degrees
from t721_crease_metrics import summarize, pearson_correlation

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


def modifier_info(obj):
    rows = []
    for mod in obj.modifiers:
        row = {"name": mod.name, "type": mod.type,
               "show_viewport": bool(mod.show_viewport), "show_render": bool(mod.show_render)}
        if mod.type == "SUBSURF":
            row.update({
                "subdivision_type": getattr(mod, "subdivision_type", None),
                "levels": getattr(mod, "levels", None),
                "render_levels": getattr(mod, "render_levels", None),
                "boundary_smooth": getattr(mod, "boundary_smooth", None),
            })
        rows.append(row)
    return rows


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
            edge_faces.setdefault(tuple(sorted((ids[i], ids[(i+1) % len(ids)]))), []).append(poly.index)
    region_edges = set()
    for face_id in selected_faces:
        ids = list(mesh.polygons[face_id].vertices)
        for i in range(len(ids)):
            region_edges.add(tuple(sorted((ids[i], ids[(i+1) % len(ids)]))))
    edge_index_by_key = {tuple(sorted(e.vertices)): e.index for e in mesh.edges}
    crease = mesh.attributes.get("crease_edge")
    crease_values = [float(item.value) for item in crease.data] if crease and crease.domain == "EDGE" else None
    normal_matrix = world.to_3x3().inverted().transposed()
    rows = []
    for key in sorted(region_edges):
        linked = edge_faces.get(key, [])
        if len(linked) != 2:
            continue
        p0, p1 = (mesh.polygons[i] for i in linked)
        angle = angle_degrees(tuple(normal_matrix @ p0.normal), tuple(normal_matrix @ p1.normal))
        edge_index = edge_index_by_key[key]
        crease_value = crease_values[edge_index] if crease_values is not None else None
        rows.append({
            "edge_index": edge_index,
            "face_indices": list(linked),
            "normal_angle_deg": round(angle, 5),
            "crease_value": crease_value,
            "high_angle": angle >= THRESHOLD_DEG,
        })
    high = [r for r in rows if r["high_angle"]]
    all_vals = [r["crease_value"] for r in rows if r["crease_value"] is not None]
    high_vals = [r["crease_value"] for r in high if r["crease_value"] is not None]
    all_pairs = [(r["crease_value"], r["normal_angle_deg"]) for r in rows if r["crease_value"] is not None]
    high_hist = {}
    for value in high_vals:
        label = f"{value:.3f}"
        high_hist[label] = high_hist.get(label, 0) + 1
    return {
        "side": side,
        "sampled_face_count": len(selected_faces),
        "sampled_edge_count": len(rows),
        "high_angle_threshold_deg": THRESHOLD_DEG,
        "crease_attribute_present": crease is not None and crease.domain == "EDGE",
        "all_region_crease_values": summarize(all_vals),
        "high_angle_crease_values": summarize(high_vals),
        "high_angle_crease_value_histogram": high_hist,
        "crease_vs_normal_angle_pearson_r": pearson_correlation(
            [p[0] for p in all_pairs], [p[1] for p in all_pairs]
        ),
        "high_angle_edge_count": len(high),
        "high_angle_edges": high,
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
        "modifier_stack": modifier_info(obj), "sides": sides,
        "limitations": [
            "Crease values are read from the mesh EDGE-domain crease_edge attribute.",
            "The correlation is descriptive and does not prove that crease values caused the visible cuff.",
            "No temporary modifier changes, attribute edits, rendering, or source saves occur."
        ]
    }
    target = output / "t721_wrist_crease_values.json"
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T721_WRIST_CREASE_VALUES " + json.dumps({
        "modifier_stack": report["modifier_stack"],
        "sides": {s: {"high_angle_crease_values": d["high_angle_crease_values"],
                      "histogram": d["high_angle_crease_value_histogram"],
                      "correlation": d["crease_vs_normal_angle_pearson_r"]}
                  for s, d in sides.items()}
    }))


if __name__ == "__main__":
    main()
