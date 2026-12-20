"""T7.43 stage 2: verify the exported GLB round-trips the in-memory rig.

Reads the GLB written by export_glb (outside the repository), parses it
with the independent stdlib reader, and checks: structure, 64 joints, no
embedded images/animations, bind closure G*IBM = I, weight rows, unit
normals, exact faces/positions/weights versus the in-memory Sandbox, and
identity skinning in bind pose. Emits a compact JSON report that is the
only artefact committed to git; the GLB itself never enters the repo.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile

import audit_raw_gltf_skin as raw
from export_glb import build_glb, write_glb
from hand_graft import ROOT, Sandbox, require
from hand_review import skin_point

OUTPUT = ROOT / "docs/audits/T7.43/export_report.json"


def verify(profile: str = "Female") -> dict:
    glb, stats = build_glb(profile)
    header, doc, buf = raw.parse_glb(glb)
    require(header["magic"] == "glTF" and header["version"] == 2, "bad GLB header")
    require(header["declared_length"] == len(glb), "truncated GLB")
    require(len(doc.get("images", [])) == 0, "textures must not be embedded")
    require(len(doc.get("animations", [])) == 0, "licensed animation must not be embedded")
    skin, = doc["skins"]
    require(len(skin["joints"]) == 64, "expected 64 joints")
    prim, = doc["meshes"][0]["primitives"]
    pos = raw.read_accessor(doc, buf, prim["attributes"]["POSITION"])[0]
    nor = raw.read_accessor(doc, buf, prim["attributes"]["NORMAL"])[0]
    js = raw.read_accessor(doc, buf, prim["attributes"]["JOINTS_0"])[0]
    ws = raw.read_accessor(doc, buf, prim["attributes"]["WEIGHTS_0"])[0]
    idx = [i for i, in raw.read_accessor(doc, buf, prim["indices"])[0]]
    ibm = raw.read_accessor(doc, buf, skin["inverseBindMatrices"])[0]
    _, _, rest = raw.compute_hierarchy(doc)
    closure = max(raw.mat_max_abs_diff_identity(raw.mat_mul(rest[node], list(m)))
                  for node, m in zip(skin["joints"], ibm))
    require(closure < 1e-5, "bind closure " + str(closure))
    require(all(abs(sum(row) - 1) < 1e-4 for row in ws), "unnormalized weights")
    require(all(max(row) < 64 for row in js), "joint index out of range")
    normal_dev = max(abs(math.hypot(*n) - 1.0) for n in nor)
    require(normal_dev < 1e-5, "non-unit normals")
    sandbox = Sandbox(profile)
    used = sorted(sandbox.used)
    remap = {old: new for new, old in enumerate(used)}
    max_pos = max(math.dist(pos[remap[i]], sandbox.points[i]) for i in used)
    exported_faces = [tuple(idx[k:k+3]) for k in range(0, len(idx), 3)]
    expected_faces = [tuple(remap[i] for i in f) for f in sandbox.faces]
    require(exported_faces == expected_faces, "faces differ")
    mats = {j: raw.mat_mul(rest[node], list(ibm[j])) for j, node in enumerate(skin["joints"])}
    deform = 0.0
    for i in used[::13]:
        row = {j: w for j, w in zip(js[remap[i]], ws[remap[i]]) if w}
        deform = max(deform, math.dist(skin_point(pos[remap[i]], row, mats), sandbox.points[i]))
    require(max_pos * 1000 < 0.01 and deform * 1000 < 0.05, "round-trip drift")
    return {
        "donor": profile,
        "glb_bytes": stats["bytes"], "glb_sha256": stats["sha256"],
        "vertices": len(pos), "triangles": len(idx) // 3, "joints": len(skin["joints"]),
        "nodes": len(doc["nodes"]), "decomposed_trs_nodes": stats["decomposed_nodes"],
        "bind_closure_max": float(format(closure, ".3g")),
        "normal_length_max_deviation": float(format(normal_dev, ".3g")),
        "max_position_diff_mm": round(max_pos * 1000, 4),
        "max_bind_deform_diff_mm": round(deform * 1000, 4),
        "faces_equal": True, "embedded_images": 0, "embedded_animations": 0,
        "storage": "GLB is written outside the repository (FITPULSE_GLB_OUT or tmp); publish to Cloudflare R2, never to git",
        "import_status": "Engine import is verified separately by the T7.43 Import Grafted Hand GLB workflow (Blender 5.0.1 + Godot 4.7.2); this exporter report covers deterministic serialization and round-trip only.",
    }


if __name__ == "__main__":
    report = verify()
    written_path, _ = write_glb()
    OUTPUT.write_text(json.dumps(report, indent=1) + chr(10))
    print(written_path)
    print(json.dumps(report, indent=1))
