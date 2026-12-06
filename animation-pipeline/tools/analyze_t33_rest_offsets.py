#!/usr/bin/env python3
"""Read-only local-rest-space comparison for T3.3 audit JSON."""
import argparse
import json
import math


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _mat(t):
    return [[t["basis_x"][0], t["basis_y"][0], t["basis_z"][0]],
            [t["basis_x"][1], t["basis_y"][1], t["basis_z"][1]],
            [t["basis_x"][2], t["basis_y"][2], t["basis_z"][2]]]


def _transpose(a):
    return [list(row) for row in zip(*a)]


def _mv(a, v):
    return [_dot(row, v) for row in a]


def _mm(a, b):
    bt = _transpose(b)
    return [[_dot(row, col) for col in bt] for row in a]


def _sub(a, b):
    return [x - y for x, y in zip(a, b)]


def _norm(v):
    return math.sqrt(_dot(v, v))


def _transform(bone):
    t = bone["rest_global_transform"]
    return {"r": _mat(t), "p": list(t["origin"])}


def _inverse_rigid(t):
    rt = _transpose(t["r"])
    return {"r": rt, "p": _mv(rt, [-x for x in t["p"]])}


def _compose(a, b):
    return {"r": _mm(a["r"], b["r"]),
            "p": [x + y for x, y in zip(_mv(a["r"], b["p"]), a["p"])]}


def _relative(parent, child):
    return _compose(_inverse_rigid(parent), child)


def _identity():
    return {"r": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            "p": [0.0, 0.0, 0.0]}


def _angle_degrees(a, b):
    relative = _mm(_transpose(a), b)
    cosine = max(-1.0, min(1.0, (sum(relative[i][i] for i in range(3)) - 1.0) / 2.0))
    return math.degrees(math.acos(cosine))


def analyze_mapping(report, mapping, label):
    source = {b["name"]: b for b in report["source_skeleton"]["bones"]}
    target = {b["name"]: b for b in report["target_skeleton"]["bones"]}
    scale = float(report["landmark_alignment"]["estimated_target_to_source_scale"])
    rows = []
    for source_name, target_name in mapping.items():
        if source_name not in source or target_name not in target:
            rows.append({"source_bone": source_name, "target_bone": target_name,
                         "status": "BLOCKED_BONE_MISSING"})
            continue
        ancestor = source[source_name].get("parent", "")
        while ancestor and ancestor not in mapping:
            ancestor = source.get(ancestor, {}).get("parent", "")
        target_parent = target[target_name].get("parent", "")
        mapped_ancestor_target = mapping.get(ancestor, "") if ancestor else ""
        parent_ok = mapped_ancestor_target == target_parent
        source_parent_transform = _transform(source[ancestor]) if ancestor else _identity()
        target_parent_transform = _transform(target[target_parent]) if target_parent else _identity()
        source_local = _relative(source_parent_transform, _transform(source[source_name]))
        target_local = _relative(target_parent_transform, _transform(target[target_name]))
        source_cm = [x * scale for x in source_local["p"]]
        delta = _sub(target_local["p"], source_cm)
        rows.append({
            "source_bone": source_name,
            "target_bone": target_name,
            "source_nearest_mapped_ancestor": ancestor or None,
            "mapped_ancestor_target": mapped_ancestor_target or None,
            "target_parent": target_parent or None,
            "parent_chain_compatible": parent_ok,
            "source_animation_track_count": int(source[source_name].get("animation_tracks", 0)),
            "source_local_origin_cm": source_cm,
            "target_local_origin_cm": target_local["p"],
            "local_translation_delta_cm": _norm(delta),
            "local_basis_delta_degrees": _angle_degrees(source_local["r"], target_local["r"]),
        })
    return {"label": label, "pairs": rows,
            "parent_chain_mismatch_count": sum(not r.get("parent_chain_compatible", False)
                                               for r in rows if "parent_chain_compatible" in r)}


def analyze(report):
    current = {p["animstack_bone"]: p["meshy_bone"]
               for p in report["bone_mapping"]["pairs"]}
    candidate = dict(current)
    candidate.pop("spine_02", None)
    candidate.pop("spine_03", None)
    candidate["spine_04"] = "Spine01"
    candidate["spine_05"] = "Spine"
    return {
        "schema_version": 1,
        "task": "T3.3_LOCAL_REST_SPACE_DIAGNOSTIC",
        "read_only": True,
        "scale_target_units_per_source_unit": report["landmark_alignment"]["estimated_target_to_source_scale"],
        "current_mapping": analyze_mapping(report, current, "current bone map"),
        "track_preserving_spine_candidate": analyze_mapping(
            report, candidate, "spine_01->Spine02, spine_04->Spine01, spine_05->Spine"),
        "interpretation": (
            "These are relative rest-space offsets between each source bone and its nearest mapped "
            "source ancestor, compared with the target bone and its target parent. Translation and "
            "basis deltas describe the rest correction required by the mapping; they are not by "
            "themselves deformation errors or proof of incompatibility. No skeleton, skin, weights, "
            "animation, or production asset is modified."
        ),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    with open(args.input, encoding="utf-8") as f:
        report = json.load(f)
    result = analyze(report)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
        f.write("\n")
    print(json.dumps({"read_only": True,
                      "current_parent_mismatches": result["current_mapping"]["parent_chain_mismatch_count"],
                      "candidate_parent_mismatches": result["track_preserving_spine_candidate"]["parent_chain_mismatch_count"],
                      "output": args.output}, indent=2))


if __name__ == "__main__":
    main()
