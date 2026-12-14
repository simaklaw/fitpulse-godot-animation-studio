#!/usr/bin/env python3
"""Read-only surface proximity and intersection diagnostics for static hand poses."""
import hashlib
import json
import sys
from itertools import combinations
from pathlib import Path

import bpy
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t713_surface_metrics import face_belongs_to_group, distance_summary, aggregate_segment_weights

SIDES = ("L", "R")
DIGITS = ("thumb", "index", "middle", "ring", "pinky")
ACTIONS = ("Hand - Fingers Spread", "Hand - Fist")
WEIGHT_THRESHOLD = 0.10
REQUIRED_FACE_CORNERS = 2


def side_label(side):
    return "left" if side == "L" else "right"


def segment_group_names(digit, side):
    prefix = digit if digit == "thumb" else f"f_{digit}"
    return [f"{prefix}.{index:02d}.{side}" for index in (1, 2, 3)]


def find_armature():
    matches = [obj for obj in bpy.data.objects if obj.type == "ARMATURE" and obj.name == "Adjustable Mannequin"]
    if len(matches) != 1:
        raise RuntimeError(f"Expected one Adjustable Mannequin armature, found {len(matches)}")
    return matches[0]


def find_mesh(armature):
    matches = [
        obj for obj in bpy.data.objects if obj.type == "MESH"
        and any(mod.type == "ARMATURE" and mod.object == armature for mod in obj.modifiers)
    ]
    if not matches:
        raise RuntimeError("No skinned mesh attached to Adjustable Mannequin")
    return max(matches, key=lambda obj: len(obj.data.vertices))


def activate_action(armature, action_name):
    action = bpy.data.actions.get(action_name)
    if action is None:
        raise RuntimeError(f"Missing action: {action_name}")
    slots = list(getattr(action, "slots", []) or [])
    if not slots:
        raise RuntimeError(f"Action has no Action Slot: {action_name}")
    slot = next((item for item in slots if getattr(item, "target_id_type", None) in ("OBJECT", "ARMATURE")), slots[0])
    armature.animation_data_create()
    armature.animation_data.action = None
    armature.animation_data.action = action
    armature.animation_data.action_slot = slot
    bpy.context.scene.frame_set(0)
    bpy.context.view_layer.update()


def evaluated_world_vertices(mesh):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated = mesh.evaluated_get(depsgraph)
    temporary = evaluated.to_mesh()
    try:
        matrix = evaluated.matrix_world.copy()
        return [matrix @ vertex.co for vertex in temporary.vertices], [tuple(poly.vertices) for poly in temporary.polygons]
    finally:
        evaluated.to_mesh_clear()


def group_surface(mesh, world_vertices, polygons, names):
    groups = [mesh.vertex_groups.get(name) for name in names]
    missing = [name for name, group in zip(names, groups) if group is None]
    if missing:
        raise RuntimeError(f"Missing finger segment vertex groups: {missing}")
    segment_weights = []
    for group in groups:
        weights = [0.0] * len(mesh.data.vertices)
        for vertex in mesh.data.vertices:
            for membership in vertex.groups:
                if membership.group == group.index:
                    weights[vertex.index] = float(membership.weight)
                    break
        segment_weights.append(weights)
    weights = aggregate_segment_weights(segment_weights)

    selected = []
    vertex_ids = set()
    for polygon in polygons:
        if len(polygon) != 3:
            continue
        corner_weights = [weights[index] for index in polygon]
        if face_belongs_to_group(corner_weights, WEIGHT_THRESHOLD, REQUIRED_FACE_CORNERS):
            selected.append(polygon)
            vertex_ids.update(polygon)
    if not selected:
        raise RuntimeError(f"No conservative triangle region found for {name}")

    ordered_ids = sorted(vertex_ids)
    remap = {old: new for new, old in enumerate(ordered_ids)}
    coords = [world_vertices[index] for index in ordered_ids]
    faces = [tuple(remap[index] for index in polygon) for polygon in selected]
    tree = BVHTree.FromPolygons(coords, faces, all_triangles=True)
    if tree is None:
        raise RuntimeError(f"Could not build BVH for {name}")
    return {
        "tree": tree,
        "coords": coords,
        "face_count": len(faces),
        "vertex_count": len(coords),
    }


def pair_metrics(a, b):
    distances = []
    for point in a["coords"]:
        nearest = b["tree"].find_nearest(point)
        if nearest is not None and nearest[3] is not None:
            distances.append(float(nearest[3]))
    for point in b["coords"]:
        nearest = a["tree"].find_nearest(point)
        if nearest is not None and nearest[3] is not None:
            distances.append(float(nearest[3]))
    overlap_pairs = a["tree"].overlap(b["tree"])
    summary = distance_summary(distances)
    minimum = summary["minimum_m"]
    return {
        "surface_distance_samples": summary,
        "bvh_overlap_pair_count": len(overlap_pairs),
        "submillimetre_proximity_candidate": minimum is not None and minimum <= 0.001,
        "interpretation_note": (
            "Distances are symmetric vertex-to-opposing-triangle samples on conservative "
            "vertex-group subregions, not an exact continuous surface-distance proof. "
            "BVH overlap pairs indicate possible triangle intersections; boundary cuts "
            "and shared skin topology can affect the count."
        ),
    }


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 2:
        raise SystemExit("usage: blender --python script.py -- mannequin.blend output_dir")
    source, output = map(Path, args)
    output.mkdir(parents=True, exist_ok=True)
    source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    bpy.ops.wm.open_mainfile(filepath=str(source))
    armature = find_armature()
    mesh = find_mesh(armature)

    results = {}
    for action_name in ACTIONS:
        activate_action(armature, action_name)
        world_vertices, polygons = evaluated_world_vertices(mesh)
        for side in SIDES:
            regions = {
                digit: group_surface(mesh, world_vertices, polygons, segment_group_names(digit, side))
                for digit in DIGITS
            }
            pairs = {}
            for first, second in combinations(DIGITS, 2):
                pairs[f"{first}__{second}"] = pair_metrics(regions[first], regions[second])
            results.setdefault(action_name, {})[side_label(side)] = {
                "digit_regions": {
                    digit: {"vertex_count": region["vertex_count"], "triangle_count": region["face_count"]}
                    for digit, region in regions.items()
                },
                "digit_pair_diagnostics": pairs,
            }

    report = {
        "read_only": True,
        "source_file": source.name,
        "source_sha256": source_sha,
        "blender": bpy.app.version_string,
        "armature": armature.name,
        "mesh": mesh.name,
        "weight_threshold": WEIGHT_THRESHOLD,
        "required_triangle_corners": REQUIRED_FACE_CORNERS,
        "actions": results,
        "interpretation_note": (
            "This is a screening diagnostic, not a certified collision solver. Regions are "
            "selected conservatively from skin weights; proximity samples are vertex-to-triangle "
            "queries, and overlap counts are BVH triangle-pair candidates. No source geometry "
            "or animation is modified or saved."
        ),
    }
    target = output / "t713_finger_surface_diagnostics.json"
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T713_FINGER_SURFACE_DIAGNOSTICS " + json.dumps({
        action: {
            side: {
                pair: {
                    "min_m": values["surface_distance_samples"]["minimum_m"],
                    "overlap_pairs": values["bvh_overlap_pair_count"],
                }
                for pair, values in side_data["digit_pair_diagnostics"].items()
            }
            for side, side_data in sides.items()
        }
        for action, sides in results.items()
    }))


if __name__ == "__main__":
    main()
