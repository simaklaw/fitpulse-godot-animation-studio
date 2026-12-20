#!/usr/bin/env python3
"""T7.47: Independent binary QC for the 64-joint grafted Meshy GLB (bind + 4-exercise preview).

Follows the studio qc_glb_retarget.py standard (distrusts builder reports and parses
the GLB binary directly) extended for 64 joints (24 body + 40 grafted fingers) and
multi-clip exercise envelopes. Never weakens existing 24-joint qc_glb_retarget.py.
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from pathlib import Path

import audit_raw_gltf_skin as raw
from build_exercise_preview_glb import build_animated_glb
from export_glb import build_glb
from hand_graft import ROOT, SHA, require
from inspect_character_glb import inspect as inspect_glb_file

BONE_MAP_PATH = ROOT / "animation-pipeline/reports/meshy_64joint_bone_map.json"
OUT = ROOT / "docs/audits/T7.47/qc_64joint_report.json"

# Per-exercise world pelvis Y bounds (m): [min_y_lo, min_y_hi, max_y_lo, max_y_hi, amp_lo, amp_hi]
CLIP_ENVELOPES = {
    "001 Squats": (0.25, 0.65, 0.75, 1.15, 0.30, 0.65),
    "004 Push-ups": (0.05, 0.30, 0.30, 0.65, 0.15, 0.50),
    "044 Oblique Twists": (0.75, 1.10, 0.75, 1.15, 0.0, 0.15),
    "016 Half Leg Raises": (0.85, 1.25, 0.90, 1.30, 0.01, 0.25),
}


def qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def qrot(q, v):
    x, y, z, w = q
    vx, vy, vz = v
    tx = 2 * (y * vz - z * vy)
    ty = 2 * (z * vx - x * vz)
    tz = 2 * (x * vy - y * vx)
    return (
        vx + w * tx + y * tz - z * ty,
        vy + w * ty + z * tx - x * tz,
        vz + w * tz + x * ty - y * tx,
    )


def world_trs(nodes, parent, idx):
    chain = []
    j = idx
    while True:
        chain.append(j)
        if j not in parent:
            break
        j = parent[j]
    pos, rot, scl = (0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0), (1.0, 1.0, 1.0)
    for k in reversed(chain):
        n = nodes[k]
        lp = n.get("translation", [0.0, 0.0, 0.0])
        lr = n.get("rotation", [0.0, 0.0, 0.0, 1.0])
        ls = n.get("scale", [1.0, 1.0, 1.0])
        sv = qrot(rot, [scl[c] * lp[c] for c in range(3)])
        pos = tuple(pos[c] + sv[c] for c in range(3))
        rot = qmul(rot, lr)
        scl = tuple(scl[c] * ls[c] for c in range(3))
    return pos, rot, scl


def qc_bytes(glb_bytes: bytes, bone_map: dict, expect_anims: int) -> dict:
    hdr, doc, buf = raw.parse_glb(glb_bytes)
    require(hdr["magic"] == "glTF" and hdr["version"] == 2 and hdr["declared_length"] == len(glb_bytes),
            "invalid GLB header")
    nodes = doc["nodes"]
    names = {i: n.get("name", "") for i, n in enumerate(nodes)}
    parent = {c: i for i, n in enumerate(nodes) for c in n.get("children", [])}
    expected_all = {e["meshy"] for e in bone_map["bone_map"]}
    skins = doc.get("skins", [])
    anims = doc.get("animations", [])

    gates = []
    def gate(name, ok, val):
        gates.append({"name": name, "pass": bool(ok), "value": val})

    gate("skins==1", len(skins) == 1, len(skins))
    joint_indices = skins[0]["joints"] if skins else []
    joint_names = {names[i] for i in joint_indices}
    gate("joints==64", len(joint_indices) == 64, len(joint_indices))
    gate("joint_names==bone_map", joint_names == expected_all, sorted(joint_names ^ expected_all))

    # Bind closure G * IBM = I
    ibm = raw.read_accessor(doc, buf, skins[0]["inverseBindMatrices"])[0]
    _, _, rest = raw.compute_hierarchy(doc)
    closure = max(raw.mat_max_abs_diff_identity(raw.mat_mul(rest[n], list(m)))
                  for n, m in zip(joint_indices, ibm))
    gate("bind_closure<1e-4", closure < 1e-4, float(format(closure, ".3g")))

    hips = next(i for i, n in names.items() if n == "Hips")
    hpos, _, _ = world_trs(nodes, parent, hips)
    ppos, prot, pscl = world_trs(nodes, parent, parent[hips]) if hips in parent else ((0, 0, 0), (0, 0, 0, 1), (1, 1, 1))
    gate("rest_hips_y_[0.6,1.2]m", 0.6 <= hpos[1] <= 1.2, round(hpos[1], 4))
    gate(f"animations=={expect_anims}", len(anims) == expect_anims, len(anims))

    clip_reports = {}
    for anim in anims:
        aname = anim.get("name", "")
        cg = []
        def cgate(name, ok, val):
            cg.append({"name": name, "pass": bool(ok), "value": val})
        cgate("no_running_clip", "running" not in aname.lower(), aname)
        rn, tn, sn = set(), set(), set()
        finite = unit_q = True
        min_q_dot = 1.0
        max_seam_rot = 0.0
        seam_pos = 0.0
        dur = 0.0
        hips_world = None
        for ch in anim["channels"]:
            path = ch["target"]["path"]
            ni = ch["target"]["node"]
            smp = anim["samplers"][ch["sampler"]]
            ts = [v for v, in raw.read_accessor(doc, buf, smp["input"])[0]]
            vs = raw.read_accessor(doc, buf, smp["output"])[0]
            dur = max(dur, ts[-1])
            if not all(math.isfinite(x) for v in vs for x in v):
                finite = False
            if path == "rotation":
                rn.add(ni)
                for v in vs:
                    if abs(math.sqrt(sum(x * x for x in v)) - 1.0) > 1e-3:
                        unit_q = False
                for a, b in zip(vs, vs[1:]):
                    d = sum(x * y for x, y in zip(a, b))
                    if d < min_q_dot:
                        min_q_dot = d
                if len(vs) > 1:
                    d01 = abs(sum(vs[0][k] * vs[-1][k] for k in range(4)))
                    max_seam_rot = max(max_seam_rot, math.degrees(2.0 * math.acos(min(1.0, d01))))
            elif path == "translation":
                tn.add(ni)
                if ni == hips:
                    hips_world = [
                        tuple(ppos[k] + qrot(prot, [pscl[c] * v[c] for c in range(3)])[k] for k in range(3))
                        for v in vs
                    ]
                    if len(hips_world) > 1:
                        seam_pos = math.dist(hips_world[0], hips_world[-1])
            elif path == "scale":
                sn.add(ni)
        cgate("rot==all_64_joints", {names[i] for i in rn} == expected_all, len(rn))
        cgate("trans_only_Hips", {names[i] for i in tn} == {"Hips"}, sorted(names[i] for i in tn))
        cgate("no_scale_channels", len(sn) == 0, len(sn))
        cgate("finite_keys", finite, finite)
        cgate("unit_quaternions", unit_q, unit_q)
        cgate("quat_hemisphere_continuous", min_q_dot > 0.9, round(min_q_dot, 4))
        env_key = next((k for k in CLIP_ENVELOPES if k in aname), None)
        metrics = {
            "duration_s": round(dur, 4),
            "loop_seam_rot_deg": round(max_seam_rot, 3),
            "loop_seam_pos_mm": round(seam_pos * 1000.0, 2),
            "min_quat_dot": round(min_q_dot, 4),
        }
        if hips_world and env_key:
            ys = [p[1] for p in hips_world]
            amp = max(ys) - min(ys)
            step = max(math.dist(hips_world[i], hips_world[i - 1]) for i in range(1, len(hips_world)))
            lo_min, hi_min, lo_max, hi_max, lo_amp, hi_amp = CLIP_ENVELOPES[env_key]
            cgate("hips_min_y_in_envelope", lo_min <= min(ys) <= hi_min, round(min(ys), 4))
            cgate("hips_max_y_in_envelope", lo_max <= max(ys) <= hi_max, round(max(ys), 4))
            cgate("hips_amp_in_envelope", lo_amp <= amp <= hi_amp, round(amp, 4))
            cgate("hips_max_step<0.30m", step < 0.30, round(step, 4))
            cgate("loop_seam_pos<5mm", seam_pos < 0.005, round(seam_pos * 1000.0, 2))
            metrics.update({
                "hips_y_min_m": round(min(ys), 4),
                "hips_y_max_m": round(max(ys), 4),
                "hips_amp_m": round(amp, 4),
                "hips_max_step_m": round(step, 4),
            })
        else:
            cgate("hips_translation_present", False, "missing")
        clip_reports[aname] = {
            "verdict": "PASS" if all(g["pass"] for g in cg) else "FAIL",
            "gates": cg,
            "metrics": metrics,
        }

    all_ok = all(g["pass"] for g in gates) and all(c["verdict"] == "PASS" for c in clip_reports.values())
    return {
        "verdict": "PASS" if all_ok else "FAIL",
        "bytes": len(glb_bytes),
        "gates": gates,
        "clips": clip_reports,
    }


def evaluate() -> dict:
    prod = ROOT / "characters/meshy/meshy_rigged.glb"
    prod_sha = hashlib.sha256(prod.read_bytes()).hexdigest()
    require(prod_sha == SHA, "production GLB SHA changed")
    bone_map = json.loads(BONE_MAP_PATH.read_bytes())
    require(len(bone_map["bone_map"]) == 64, "bone map must have 64 joints")

    bind_glb, bind_stats = build_glb("Female")
    anim_glb, _ = build_animated_glb("Female")

    bind_qc = qc_bytes(bind_glb, bone_map, expect_anims=0)
    anim_qc = qc_bytes(anim_glb, bone_map, expect_anims=4)

    verdict = "PASS" if (bind_qc["verdict"] == "PASS" and anim_qc["verdict"] == "PASS") else "FAIL"
    return {
        "schema": "T7.47 64-joint QC v1",
        "production_glb_sha256": prod_sha,
        "bone_map": "animation-pipeline/reports/meshy_64joint_bone_map.json",
        "bind_glb_sha256": bind_stats["sha256"],
        "verdict": verdict,
        "bind_female_64joint": bind_qc,
        "exercises_female_64joint": anim_qc,
    }


if __name__ == "__main__":
    report = evaluate()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1) + chr(10))
    print("VERDICT:", report["verdict"])
    print("Bind gates:", [(g["name"], g["pass"]) for g in report["bind_female_64joint"]["gates"]])
    for cname, cdata in report["exercises_female_64joint"]["clips"].items():
        print(" ", cname, "->", cdata["verdict"], cdata["metrics"])
    sys.exit(0 if report["verdict"] == "PASS" else 1)
