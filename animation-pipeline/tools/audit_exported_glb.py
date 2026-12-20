"""T7.43: re-run the finger-independence audit on the SERIALIZED GLB.

T7.41 proved independence on the in-memory sandbox. This module loads the
exported bytes back through the independent raw reader, rebuilds the same
per-digit regions from the exported JOINTS_0/WEIGHTS_0 and face list, and
re-checks weight isolation plus exact surface clearance on the shipped
artefact itself: 64 joints, per-digit interior regions, pairwise
intersection counts and minimum gaps in bind pose. A seam check confirms
the exported surface has no degenerate triangles and every exported vertex
is referenced. The report is frozen in docs/audits/T7.43/export_audit.json.
"""
from __future__ import annotations

import json
import math
from collections import defaultdict

import audit_raw_gltf_skin as raw
from export_glb import build_glb
from finger_independence import aabb, aabb_overlap, tri_tri_distance, triangles_intersect
from hand_graft import DIGITS, ROOT, require

OUTPUT = ROOT / "docs/audits/T7.43/export_audit.json"
PAIRS = (("thumb", "index"), ("index", "middle"), ("middle", "ring"),
          ("ring", "pinky"), ("index", "ring"), ("middle", "pinky"))


def exported_model(profile: str = "Female"):
    glb, stats = build_glb(profile)
    _, doc, buf = raw.parse_glb(glb)
    skin, = doc["skins"]
    prim, = doc["meshes"][0]["primitives"]
    points = raw.read_accessor(doc, buf, prim["attributes"]["POSITION"])[0]
    joints = raw.read_accessor(doc, buf, prim["attributes"]["JOINTS_0"])[0]
    weights = raw.read_accessor(doc, buf, prim["attributes"]["WEIGHTS_0"])[0]
    idx = [i for i, in raw.read_accessor(doc, buf, prim["indices"])[0]]
    faces = [tuple(idx[k:k+3]) for k in range(0, len(idx), 3)]
    names = [doc["nodes"][node]["name"] for node in skin["joints"]]
    rows = [{j: w for j, w in zip(jrow, wrow) if w > 0} for jrow, wrow in zip(joints, weights)]
    return points, rows, faces, names, stats


def digit_of(names, joint):
    name = names[joint]
    head = name.split("_")[0]
    return head if head in DIGITS else None


def regions_and_isolation(points, rows, faces, names, suffix):
    """Per-digit interior regions for one hand, from exported data only."""
    own = [i for i, row in enumerate(rows)
           if any(names[j].endswith("_" + suffix) and digit_of(names, j) for j in row)]
    own_set = set(own)
    def vertex_digit(vertex):
        digits = {digit_of(names, j) for j in rows[vertex] if names[j].endswith("_" + suffix)}
        digits.discard(None)
        require(len(digits) <= 1, "exported vertex carries several digits")
        return digits.pop() if digits else None
    regions = {digit: [] for digit in DIGITS}
    bridges = palms = 0
    isolation = {}
    driven = defaultdict(int)
    for i in own:
        for j, w in rows[i].items():
            if digit_of(names, j) and names[j].endswith("_" + suffix):
                driven[names[j]] += 1
    for digit in DIGITS:
        verts = [i for i in own if vertex_digit(i) == digit]
        own_weight = sum(w for i in verts for j, w in rows[i].items() if digit_of(names, j) == digit)
        total = sum(w for i in verts for w in rows[i].values()) or 1.0
        isolation[digit] = {
            "vertices": len(verts),
            "own_chain_share_pct": round(100.0 * own_weight / total, 3),
            "segment_driven_vertices": {seg: driven.get(digit + "_" + seg + "_" + suffix, 0)
                                         for seg in ("01", "02", "03", "04_leaf")},
        }
    for face in faces:
        if not all(v in own_set or vertex_digit(v) is not None for v in face):
            continue
        owners = {vertex_digit(v) for v in face}
        if len(owners) == 1 and None not in owners:
            regions[owners.pop()].append(face)
        elif owners == {None}:
            palms += 1
        else:
            bridges += 1
    return regions, isolation, {"palm_triangles": palms, "bridge_triangles": bridges}


def pair_audit(points, tris_a, tris_b):
    a = [tuple(points[v] for v in face) for face in tris_a]
    b = [tuple(points[v] for v in face) for face in tris_b]
    boxes_b = [aabb(t) for t in b]
    hits = 0
    best = math.inf
    for tri, box in zip(a, [aabb(t) for t in a]):
        for other, other_box in zip(b, boxes_b):
            if not aabb_overlap(box, other_box, best if best != math.inf else 0.05):
                continue
            if triangles_intersect(tri, other):
                hits += 1
                best = 0.0
            else:
                best = min(best, tri_tri_distance(tri, other))
    return {"intersections": hits,
            "min_surface_distance_mm": None if best == math.inf else round(best * 1000, 3)}


def audit(profile: str = "Female") -> dict:
    points, rows, faces, names, stats = exported_model(profile)
    referenced = {v for face in faces for v in face}
    degenerate = sum(1 for a, b, c in faces if len({a, b, c}) < 3)
    report = {"donor": profile, "glb_sha256": stats["sha256"],
              "vertices": len(points), "triangles": len(faces), "joints": len(names),
              "unreferenced_vertices": len(points) - len(referenced),
              "degenerate_triangles": degenerate, "hands": {}}
    failures = []
    for side, suffix in (("Left", "l"), ("Right", "r")):
        regions, isolation, misc = regions_and_isolation(points, rows, faces, names, suffix)
        for digit, data in isolation.items():
            if data["vertices"] == 0:
                failures.append(side + " " + digit + ": no vertices in exported GLB")
            if 0 in data["segment_driven_vertices"].values():
                failures.append(side + " " + digit + ": a phalanx drives nothing in exported GLB")
        surface = {}
        for first, second in PAIRS:
            result = pair_audit(points, regions[first], regions[second])
            surface[first + "-" + second] = result
            if result["intersections"]:
                failures.append(side + " " + first + "-" + second + " exported bind: " +
                                str(result["intersections"]) + " intersections")
        report["hands"][side] = {"digits": isolation,
                                  "region_triangles": {d: len(t) for d, t in regions.items()},
                                  "misc": misc, "surface": surface}
    require(report["unreferenced_vertices"] == 0, "exported vertices unused")
    require(report["degenerate_triangles"] == 0, "degenerate exported triangles")
    report["failures"] = failures
    return report


if __name__ == "__main__":
    data = audit()
    OUTPUT.write_text(json.dumps(data, indent=1) + chr(10))
    print(json.dumps({"failures": data["failures"]}, indent=1))
    for side, hand in data["hands"].items():
        print(side, {k: (v["intersections"], v["min_surface_distance_mm"]) for k, v in hand["surface"].items()})
