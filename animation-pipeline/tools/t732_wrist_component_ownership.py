#!/usr/bin/env python3
"""Read-only wrist component ownership and inter-shell proximity audit."""
import hashlib, json, sys
from collections import Counter, defaultdict
from pathlib import Path
import bpy
from mathutils import Vector
from mathutils.kdtree import KDTree

EXPECTED = "2a1ecaa9d440ca59e93f88115d80ec5571d07ee8c4290bfa714a0a75393caff1"
RADIUS = 0.060

def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()

def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 2:
        raise SystemExit("usage: blender --python script.py -- source.blend output_dir")
    source, out = map(Path, args)
    out.mkdir(parents=True, exist_ok=True)
    source_sha = sha(source)
    if source_sha != EXPECTED:
        raise RuntimeError(f"Unexpected source SHA: {source_sha}")
    bpy.ops.wm.open_mainfile(filepath=str(source))
    arm = bpy.data.objects.get("Adjustable Mannequin")
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)]
    if arm is None or not meshes:
        raise RuntimeError("Expected rigged mannequin mesh not found")
    mesh = max(meshes, key=lambda o: len(o.data.vertices))
    verts = mesh.data.vertices
    world = [mesh.matrix_world @ v.co for v in verts]

    parent = list(range(len(verts)))
    rank = [0] * len(verts)
    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    def union(a, b):
        a, b = find(a), find(b)
        if a == b: return
        if rank[a] < rank[b]: a, b = b, a
        parent[b] = a
        if rank[a] == rank[b]: rank[a] += 1
    for e in mesh.data.edges:
        union(*e.vertices)
    roots = [find(i) for i in range(len(verts))]
    sizes = Counter(roots)
    ordered = sorted(sizes, key=lambda r: (-sizes[r], r))
    root_id = {r: i for i, r in enumerate(ordered)}
    comp_ids = [root_id[r] for r in roots]
    group_names = {g.index: g.name for g in mesh.vertex_groups}
    sides = {}

    for side in ("L", "R"):
        fore = arm.pose.bones.get(f"forearm.{side}")
        hand = arm.pose.bones.get(f"hand.{side}")
        if fore is None or hand is None:
            raise RuntimeError(f"Missing wrist bones: {side}")
        joint = ((arm.matrix_world @ fore.tail) + (arm.matrix_world @ hand.head)) * 0.5
        local = defaultdict(list)
        for i, p in enumerate(world):
            if (p - joint).length <= RADIUS:
                local[comp_ids[i]].append(i)

        rows = []
        for cid, ids in sorted(local.items(), key=lambda kv: -len(kv[1])):
            counts = Counter()
            for i in ids:
                for assignment in verts[i].groups:
                    if assignment.weight > 0.01:
                        counts[group_names.get(assignment.group, str(assignment.group))] += 1
            pts = [world[i] for i in ids]
            faces = [poly for poly in mesh.data.polygons if any(comp_ids[i] == cid for i in poly.vertices) and sum(1 for i in poly.vertices if comp_ids[i] == cid) == len(poly.vertices)]
            rows.append({
                "component_id": cid,
                "vertex_count_in_wrist_sphere": len(ids),
                "face_count_wholly_in_component": len(faces),
                "bounds_min_world_m": [round(min(p[j] for p in pts), 6) for j in range(3)],
                "bounds_max_world_m": [round(max(p[j] for p in pts), 6) for j in range(3)],
                "dominant_weight_groups_vertex_counts": counts.most_common(12)
            })

        distances = []
        cids = list(local)
        for ai in range(len(cids)):
            for bi in range(ai + 1, len(cids)):
                ca, cb = cids[ai], cids[bi]
                a_ids, b_ids = local[ca], local[cb]
                tree = KDTree(len(b_ids))
                for j, idx in enumerate(b_ids):
                    tree.insert(world[idx], j)
                tree.balance()
                best = None
                for idx in a_ids:
                    co, j, dist = tree.find(world[idx])
                    if best is None or dist < best["distance_m"]:
                        best = {
                            "distance_m": round(float(dist), 7),
                            "component_a_vertex": idx,
                            "component_b_vertex": b_ids[j],
                            "point_a_world_m": [round(float(v), 6) for v in world[idx]],
                            "point_b_world_m": [round(float(v), 6) for v in co]
                        }
                distances.append({"component_a": ca, "component_b": cb, **best})

        sides[side] = {
            "joint_world_m": [round(float(v), 6) for v in joint],
            "sample_radius_m": RADIUS,
            "components": rows,
            "pairwise_nearest_vertex_distances": distances,
            "caution": "Nearest vertex distance is not exact triangle-to-triangle clearance and does not detect all intersections. Face counts include only faces whose vertices all belong to that component."
        }

    report = {
        "read_only": True,
        "source_sha256": source_sha,
        "blender": bpy.app.version_string,
        "mesh": mesh.name,
        "mesh_vertex_count": len(verts),
        "global_connected_component_count": len(sizes),
        "sides": sides,
        "limitations": [
            "Components are defined by shared mesh edges, not by object or material boundaries.",
            "Nearest vertex distance is an approximate proximity measure, not exact surface clearance.",
            "This audit does not modify geometry, weights, modifiers, materials, poses, actions or source file."
        ]
    }
    target = out / "t732_wrist_component_ownership.json"
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T732_COMPONENT_AUDIT " + json.dumps({"global_components": len(sizes), "sides": {s: {"local_components": len(v["components"]), "pairs": len(v["pairwise_nearest_vertex_distances"])} for s, v in sides.items()}}))

if __name__ == "__main__":
    main()
