"""T7.45: audit the real source, experimental Female bind GLB, and 4-exercise preview builder.

Does not alter the production file. Intermediate/animated GLBs are written only
outside the repository (FITPULSE_GLB_OUT or tmpdir) and never committed to git.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from pathlib import Path

import audit_raw_gltf_skin as raw
from audit_exported_glb import audit as audit_exported
from build_exercise_preview_glb import build_animated_glb, load_capture
from export_glb import write_glb
from hand_graft import ROOT, Sandbox
from hand_review import skin_point
from rest_field import FieldRig

SOURCE_SHA = "4523b5f9f568148f5f14b14d293d9b23130dd046f0a0263b2bb3d5fc52b71aab"
EXP_SHA = "c0a85e7daf1778eabe80d00fb2810350864f8f40904d6e8a9f8827c7382829d3"
OUT = ROOT / "docs/audits/T7.45/model_audit.json"


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def glb_summary(data):
    _, doc, _ = raw.parse_glb(data)
    skins = doc.get("skins", [])
    joints = len(skins[0]["joints"]) if skins else 0
    names = [doc["nodes"][n].get("name", "") for n in skins[0]["joints"]] if skins else []
    info = {
        "nodes": len(doc.get("nodes", [])),
        "meshes": len(doc.get("meshes", [])),
        "skins": len(skins),
        "joints": joints,
        "bone_names": names,
        "animations": [{
            "name": a.get("name"),
            "channels": len(a.get("channels", [])),
            "samplers": len(a.get("samplers", [])),
        } for a in doc.get("animations", [])],
    }
    total_v = total_i = skinned_nodes = 0
    for node in doc.get("nodes", []):
        if "skin" in node:
            skinned_nodes += 1
    info["skinned_nodes"] = skinned_nodes
    for mesh in doc.get("meshes", []):
        for prim in mesh.get("primitives", []):
            pos = prim["attributes"]["POSITION"]
            total_v = max(total_v, doc["accessors"][pos]["count"])
            if "indices" in prim:
                total_i += doc["accessors"][prim["indices"]]["count"]
    info["vertices"] = total_v
    info["indices"] = total_i
    info["triangles"] = total_i // 3
    return info


def bone_local_normal_audit(profile: str, pattern: str):
    """Check face normal flips in bone-local frame (not world-space body tilt)."""
    cap = load_capture(pattern)
    model = Sandbox(profile)
    rig = FieldRig(model, cap)
    rig.fit_rest(cap)

    def normal(pts, f):
        a, b, c = (pts[i] for i in f)
        u = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        v = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
        return (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])

    def rot_vec(m, v):
        return (
            m[0] * v[0] + m[4] * v[1] + m[8] * v[2],
            m[1] * v[0] + m[5] * v[1] + m[9] * v[2],
            m[2] * v[0] + m[6] * v[1] + m[10] * v[2],
        )

    base = {i: rig.points[i] for i in model.used}
    faces = [f for f in model.faces if all(i in base for i in f)]
    out = {}
    for label, t in (("start", 0.0), ("mid", cap.duration / 2), ("end", cap.duration)):
        mats, _ = rig.fk(cap.pose(t))
        posed = {i: skin_point(rig.points[i], rig.weights[i], mats) for i in base}
        flips = hand_flips = checked = 0
        by_bone = Counter()
        for f in faces:
            na = normal(base, f)
            nb = normal(posed, f)
            if math.hypot(*na) < 1e-15 or math.hypot(*nb) < 1e-15:
                continue
            checked += 1
            wsum = {}
            for v in f:
                for j, w in rig.weights[v].items():
                    wsum[j] = wsum.get(j, 0.0) + w / 3.0
            M = [0.0] * 16
            for j, w in wsum.items():
                mj = mats[j]
                for k in range(16):
                    M[k] += w * mj[k]
            na_rot = rot_vec(M, na)
            if sum(x * y for x, y in zip(na_rot, nb)) < 0:
                flips += 1
                dom = model.palette[max(wsum, key=wsum.get)]
                by_bone[dom] += 1
                if any(k in dom for k in ("Hand", "thumb", "index", "middle", "ring", "pinky")):
                    hand_flips += 1
        out[label] = {
            "faces_checked": checked,
            "bone_local_normal_flips": flips,
            "hand_flips": hand_flips,
            "pct": round(100.0 * flips / checked, 3) if checked else 0.0,
            "top_regions": dict(by_bone.most_common(5)),
        }
    return out


def main():
    source = ROOT / "characters/meshy/meshy_rigged.glb"
    before = sha(source)
    exp_path, stats = write_glb("Female")
    exp_bytes = Path(exp_path).read_bytes()
    source_bytes = source.read_bytes()
    exp_audit = audit_exported("Female")
    _, ex_stats = build_animated_glb("Female")
    result = {
        "schema": "T7.45 model audit v2",
        "source": {
            "file": "characters/meshy/meshy_rigged.glb",
            "sha256_before": before,
            "sha256_after": sha(source),
            "expected_sha256": SOURCE_SHA,
            "changed": before != sha(source),
            **glb_summary(source_bytes),
        },
        "experimental_female": {
            "bytes": len(exp_bytes),
            "sha256": hashlib.sha256(exp_bytes).hexdigest(),
            "expected_sha256": EXP_SHA,
            "stats": stats,
            **glb_summary(exp_bytes),
            "serialized_digit_audit_failures": exp_audit["failures"],
            "bind_pair_clearances_mm": {
                side: {k: v["min_surface_distance_mm"] for k, v in hand["surface"].items()}
                for side, hand in exp_audit["hands"].items()
            },
            "region_triangles": {side: hand["region_triangles"] for side, hand in exp_audit["hands"].items()},
        },
        "local_exercise_preview_female": {
            "storage": "Built outside git in FITPULSE_GLB_OUT/tmp by build_exercise_preview_glb.py; never committed",
            "vertices": ex_stats["vertices"],
            "body_triangles": ex_stats["body_triangles"],
            "hand_triangles": ex_stats["hand_triangles"],
            "joints": ex_stats["joints"],
            "clips": ex_stats["clips"],
        },
        "bone_local_normal_audit_female": {
            "004_Push_ups": bone_local_normal_audit("Female", "AS_Calisthenics_004_*.scn"),
            "001_Squats": bone_local_normal_audit("Female", "AS_Calisthenics_001_*.scn"),
        },
        "known_004_surface": {
            "Female": "T7.41 production path clean at start/mid/end (0 inter-digit intersections)",
            "Male": "T7.41 known defect frozen: Left thumb-index 24, Right 37, ring-pinky 12 intersections in every sampled 004 pose; Male is not exported as default",
        },
        "limitations": [
            "Experimental bind GLB (c0a85e7d) contains 0 embedded animations; the 4-exercise preview GLB is generated outside git and served locally by serve_viewer.cjs (never committed per AGENTS.md #5).",
            "Earlier v1 audit reported 4652/45906/4652 normal flips because it compared world-space standing rest normals against horizontal push-up normals (body tilt >90 deg). Corrected bone-local LBS check shows 0.24% (675/278118) joint-crease flips in 004 mid and 0.52% (1455/278118) in 001 mid, concentrated at shoulder/hip/knee bends.",
            "All 117 phalanx tracks in the four captured .scn clips are single-key; fingers hold their captured pose without temporal curl/open motion.",
            "GitHub Pages serves only static files in repo; direct browser loading of experimental/exercise GLBs over public internet requires R2 publication.",
        ],
    }
    assert before == SOURCE_SHA == result["source"]["sha256_after"]
    assert result["experimental_female"]["sha256"] == EXP_SHA
    assert result["experimental_female"]["joints"] == 64
    assert result["experimental_female"]["serialized_digit_audit_failures"] == []
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1) + chr(10))
    print(json.dumps({
        "source_sha": before,
        "experimental_sha": result["experimental_female"]["sha256"],
        "exercise_clips": len(ex_stats["clips"]),
        "normal_004_mid": result["bone_local_normal_audit_female"]["004_Push_ups"]["mid"],
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
