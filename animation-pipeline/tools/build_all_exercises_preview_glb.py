"""T7.52: build local preview GLB with ALL 18 SportDemoAnimPack exercises on the 64-joint Meshy.

IMPORTANT (AGENTS.md #1 and #5):
- Motion comes ONLY from the owner's authorized SportDemoAnimPack binary FBX files
  read in-memory by fbx_motion.py (verified within <=2.1 mm / cos>=0.999986 vs all 4 .scn).
  Zero procedural keyframes, zero invented angles, zero IK patches.
- Output GLB is written STRICTLY OUTSIDE the repository (FITPULSE_GLB_OUT or tmpdir)
  and must NEVER be committed to git or uploaded as a public repo asset.
- Reuses the owner-approved T7.50/T7.51 mesh/cuff/skin/elbow/LimbFitRig pipeline verbatim.
- For standing/floor clips, applies one constant per-clip vertical grounding offset to
  Hips.translation (no per-frame fitting). Hanging/dip-bar/bench clips keep 0.0 offset.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import struct
import tempfile
import time
from pathlib import Path

import audit_raw_gltf_skin as raw
from build_exercise_preview_glb import (
    DIGITS,
    WRIST_CUT_CLEAN,
    LimbFitRig,
    _build_smooth_cuff,
    _clip_body_with_attrs,
    _extract_donor_rim,
    _orient_outward,
    _smooth_elbow_weights,
    contact_groups,
    decompose_rigid,
    grounding_offset,
    sample_wrist_lut,
)
from export_glb import CHUNK_BIN, CHUNK_JSON, GLB_MAGIC, align4, face_normals, pack
from biomech_ik_exercises import BIOMECH_EXERCISES, BiomechRig
from fbx_motion import capture_from_fbx
from hand_graft import ROOT, SHA, Sandbox, require
from hand_review import inv, mul

DEFAULT_PACK = Path("/storage/emulated/0/Documents/fitpulse/Для рассмотрения/sportdemoanimpack/SportDemoAnimPack/Animations")

# (id, Russian label, FBX filename, grounding mode: "feet" | "pushup" | "none")
ALL_18_CLIPS = (
    # Calisthenics (SKM_Quinn)
    ("001_Squats", "Приседания (Calisthenics 001)", "AS_Calisthenics_001_Squats.FBX", "feet"),
    ("004_Push_ups", "Отжимания (Calisthenics 004)", "AS_Calisthenics_004_Push_ups.FBX", "pushup"),
    ("044_Oblique_Twists", "Скручивания стоя (Calisthenics 044)", "AS_Calisthenics_044_Standing_Oblique_Twists.FBX", "feet"),
    # PullUpBar (SKM_Manny)
    ("PullUp_004_Chin_Ups", "Подтягивания обратным хватом (Chin Ups)", "AS_PullUpBar_004_Chin_Ups.FBX", "none"),
    ("PullUp_016_Half_Leg_Raises", "Подъёмы ног на турнике (Half Leg Raises)", "AS_PullUpBar_016_Half_Leg_Raises.FBX", "none"),
    ("PullUp_026_Archers", "Лучники на турнике (Archer Pull-ups)", "AS_PullUpBar_026_Archers.FBX", "none"),
    # DipBars (SKM_Manny, 89 bones)
    ("DipBars_008_L_Sit", "Уголок на брусьях (L-Sit)", "AS_DipBars_008_L_Sit.FBX", "none"),
    ("DipBars_011_Deep_Dips", "Глубокие отжимания на брусьях (Deep Dips)", "AS_DipBars_011_Deep_Bars.FBX", "none"),
    ("DipBars_070_Archer_Dip", "Отжимания лучника на брусьях (Archer Dip)", "AS_DipBars_070_Archer_Dip.FBX", "none"),
    # Barbell (SKM_Manny)
    ("Barbell_003_Back_Squat", "Приседания со штангой (Back Squat)", "AS_Barbell_003_Back_Squat.FBX", "feet"),
    ("Barbell_024_RDL_Row", "Румынская тяга → тяга в наклоне (RDL to Row)", "AS_Barbell_024_RDL_to_Reverse_Grip_Row.FBX", "feet"),
    ("Barbell_044_Bench_Press", "Жим штанги лёжа (Wide Bench Press)", "AS_Barbell_044_Wide_Bench_Press.FBX", "feet"),
    # Dumbbell (SKM_Manny)
    ("Dumbbell_008_Neutral_Rows", "Тяга гантелей в наклоне (Neutral Rows)", "AS_Dumbbell_008_Neutral_Rows.FBX", "feet"),
    ("Dumbbell_041_Alt_Rows", "Попеременная тяга гантелей (Alt Rows)", "AS_Dumbbell_041_Alt_Neutral_Rows.FBX", "feet"),
    ("Dumbbell_045_Suitcase_Squats", "Приседания чемодан (Suitcase Squats)", "AS_Dumbbell_045_Suitcase_Squats.FBX", "feet"),
    # Kettlebell (SKM_Manny)
    ("Kettlebell_016_SL_Deadlift", "Тяга гири на одной ноге (Single-Leg DL)", "AS_Kettlebell_016_Single_Leg_Deadlift.FBX", "feet"),
    ("Kettlebell_023_Windmill", "Мельница с гирей (Windmill)", "AS_Kettlebell_023_Windmill.FBX", "feet"),
    ("Kettlebell_050_Clean_Front_Squat", "Взятие и фронтальный присед (Clean to FS)", "AS_Kettlebell_050_Clean_to_Front_Squat.FBX", "feet"),
)


def _clip_grounding(rig, cap, mode: str, groups):
    if mode == "none":
        return 0.0, {"mode": "none", "lift_mm": 0.0}
    clip_id = "004_Push_ups" if mode == "pushup" else "001_Feet"
    lift, info = grounding_offset(rig, cap, clip_id, groups)
    info["mode"] = mode
    return lift, info


def build_all18_glb(pack_dir: Path = DEFAULT_PACK, profile: str = "Female", fps: int = 30) -> tuple[bytes, dict]:
    source_path = ROOT / "characters/meshy/meshy_rigged.glb"
    require(hashlib.sha256(source_path.read_bytes()).hexdigest() == SHA, "source SHA mismatch")
    require(pack_dir.is_dir(), f"SportDemoAnimPack directory not found: {pack_dir}")

    model = Sandbox(profile)
    base_cap = capture_from_fbx(pack_dir / "AS_Calisthenics_004_Push_ups.FBX")
    base_rig = LimbFitRig(model, base_cap)
    base_rig.fit_rest(base_cap)

    joints = model.doc["skins"][0]["joints"]
    parents, _, orig_globals = raw.compute_hierarchy(model.doc)
    globals_bind = dict(orig_globals)
    for j, node in enumerate(joints):
        m = list(orig_globals[node])
        m[12:15] = base_rig.bind[j]
        globals_bind[node] = m

    src_doc = model.doc
    src_buf = model.buffer
    prim0_src = src_doc["meshes"][0]["primitives"][0]
    pts = list(raw.read_accessor(src_doc, src_buf, prim0_src["attributes"]["POSITION"])[0])
    nrms = list(raw.read_accessor(src_doc, src_buf, prim0_src["attributes"]["NORMAL"])[0])
    tans = list(raw.read_accessor(src_doc, src_buf, prim0_src["attributes"]["TANGENT"])[0])
    uvs = list(raw.read_accessor(src_doc, src_buf, prim0_src["attributes"]["TEXCOORD_0"])[0])
    js_src = raw.read_accessor(src_doc, src_buf, prim0_src["attributes"]["JOINTS_0"])[0]
    ws_src = raw.read_accessor(src_doc, src_buf, prim0_src["attributes"]["WEIGHTS_0"])[0]
    idx_src = [i for i, in raw.read_accessor(src_doc, src_buf, prim0_src["indices"])[0]]
    orig_faces = list(zip(*[iter(idx_src)] * 3))
    weights = [{j: w for j, w in zip(jr, wr) if w} for jr, wr in zip(js_src, ws_src)]
    orig_count = len(pts)

    weights = _smooth_elbow_weights(weights, orig_faces, pts, orig_count, iterations=4)
    body_faces, ring_l = _clip_body_with_attrs(pts, nrms, tans, uvs, weights, orig_faces, WRIST_CUT_CLEAN, -1)
    body_faces, ring_r = _clip_body_with_attrs(pts, nrms, tans, uvs, weights, body_faces, -WRIST_CUT_CLEAN, 1)
    cols = [(1.0, 1.0, 1.0)] * len(pts)
    wrist_center = {}
    for side, ring in (("Left", ring_l), ("Right", ring_r)):
        cy = sum(pts[v][1] for v in ring) / len(ring)
        cz = sum(pts[v][2] for v in ring) / len(ring)
        wrist_center[side] = (cy, cz)
        for v in ring:
            cols[v] = sample_wrist_lut(math.atan2(pts[v][1] - cy, pts[v][2] - cz))

    hand_faces_all = []
    donor_remap = {}
    donor_ring_map = {}
    for side in ("Left", "Right"):
        graft_f = model.sides[side]["graft"]
        graft_v = sorted({v for f in graft_f for v in f})
        cy, cz = wrist_center[side]
        for gv in graft_v:
            p0 = model.points[gv]
            sd = base_rig.graft_shape_delta(gv)
            p = (p0[0] + sd[0], p0[1] + sd[1], p0[2] + sd[2])
            new_i = len(pts)
            pts.append(p)
            nrms.append((0.0, 1.0, 0.0))
            tans.append((1.0, 0.0, 0.0, 1.0))
            uvs.append((0.0, 0.0))
            cols.append(sample_wrist_lut(math.atan2(p[1] - cy, p[2] - cz)))
            weights.append(dict(base_rig.weights[gv]))
            donor_remap[gv] = new_i
        hand_faces_all.extend([(donor_remap[a], donor_remap[b], donor_remap[c]) for a, b, c in graft_f])
        donor_ring_map[side] = [donor_remap[v] for v in _extract_donor_rim(model, side)]

    cuff_l = _build_smooth_cuff(pts, nrms, tans, uvs, cols, weights, ring_l, donor_ring_map["Left"], 1, n_mid=2)
    cuff_r = _build_smooth_cuff(pts, nrms, tans, uvs, cols, weights, ring_r, donor_ring_map["Right"], -1, n_mid=2)
    hand_faces_all.extend(cuff_l)
    hand_faces_all.extend(cuff_r)

    nrms_deformed = [base_rig.deform_normal(p, nrms[i]) if i < orig_count else nrms[i] for i, p in enumerate(pts)]
    pts = [base_rig.deform_rest(p) for p in pts]
    nrms = nrms_deformed
    hand_normals = face_normals(pts, hand_faces_all)
    for v in {v for f in hand_faces_all for v in f}:
        nrms[v] = hand_normals[v]

    cuff_inward = 0
    for cuff, ring in ((cuff_l, ring_l), (cuff_r, ring_r)):
        cy = sum(pts[v][1] for v in ring) / len(ring)
        cz = sum(pts[v][2] for v in ring) / len(ring)
        _, fl = _orient_outward(cuff, pts, 0.0, cy, cz)
        cuff_inward += fl

    used = sorted({v for f in body_faces for v in f} | {v for f in hand_faces_all for v in f})
    remap = {old: new for new, old in enumerate(used)}
    out_pts = [pts[i] for i in used]
    out_nrm = [nrms[i] for i in used]
    out_tan = [tans[i] for i in used]
    out_uv = [uvs[i] for i in used]
    out_col = [cols[i] for i in used]
    out_body_faces = [(remap[a], remap[b], remap[c]) for a, b, c in body_faces]
    out_hand_faces = [(remap[a], remap[b], remap[c]) for a, b, c in hand_faces_all]

    skin_rows = []
    for i in used:
        row = sorted(weights[i].items(), key=lambda pair: -pair[1])[:4]
        total = sum(w for _, w in row)
        skin_rows.append((
            tuple(j for j, _ in row) + (0,) * (4 - len(row)),
            tuple(w / total for _, w in row) + (0.0,) * (4 - len(row)),
        ))

    nodes = copy.deepcopy(src_doc["nodes"])
    for j, node_idx in enumerate(joints):
        pnode = parents[node_idx]
        local_m = mul(inv(globals_bind[pnode]), globals_bind[node_idx])
        t, q, s = decompose_rigid(local_m)
        node = nodes[node_idx]
        node.pop("matrix", None)
        node["translation"] = [round(v, 8) for v in t]
        node["rotation"] = [round(v, 8) for v in q]
        node["scale"] = [round(v, 8) for v in s]

    bin_data = bytearray()
    views = []
    accessors = []

    def add_bytes(data: bytes) -> int:
        align4(bin_data)
        offset = len(bin_data)
        bin_data.extend(data)
        views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(data)})
        return len(views) - 1

    def add_accessor(rows, fmt, type_name, comp, with_bounds=False, scalar=False) -> int:
        data = struct.pack("<" + fmt * len(rows), *rows) if scalar else pack(rows, fmt)
        bv_idx = add_bytes(data)
        acc = {"bufferView": bv_idx, "componentType": comp, "count": len(rows), "type": type_name}
        if with_bounds:
            if scalar:
                acc["min"] = [round(min(rows), 6)]
                acc["max"] = [round(max(rows), 6)]
            else:
                dims = len(rows[0])
                acc["min"] = [round(min(r[k] for r in rows), 6) for k in range(dims)]
                acc["max"] = [round(max(r[k] for r in rows), 6) for k in range(dims)]
        accessors.append(acc)
        return len(accessors) - 1

    pos_acc = add_accessor(out_pts, "f", "VEC3", 5126, with_bounds=True)
    nrm_acc = add_accessor(out_nrm, "f", "VEC3", 5126)
    tan_acc = add_accessor(out_tan, "f", "VEC4", 5126)
    uv_acc = add_accessor(out_uv, "f", "VEC2", 5126)
    col_acc = add_accessor(out_col, "f", "VEC3", 5126)
    j_acc = add_accessor([r[0] for r in skin_rows], "B", "VEC4", 5121)
    w_acc = add_accessor([r[1] for r in skin_rows], "f", "VEC4", 5126)
    body_idx_acc = add_accessor([v for f in out_body_faces for v in f], "I", "SCALAR", 5125, scalar=True)
    hand_idx_acc = add_accessor([v for f in out_hand_faces for v in f], "I", "SCALAR", 5125, scalar=True)
    ibm_acc = add_accessor(base_rig.ibm, "f", "MAT4", 5126)

    images = []
    for im in src_doc.get("images", []):
        bv_src = src_doc["bufferViews"][im["bufferView"]]
        off = bv_src.get("byteOffset", 0)
        images.append({"bufferView": add_bytes(src_buf[off:off + bv_src["byteLength"]]),
                       "mimeType": im["mimeType"], "name": im.get("name", "img")})

    materials = copy.deepcopy(src_doc.get("materials", []))
    materials.append({
        "name": "fitpulse_grafted_hands_skin",
        "doubleSided": True,
        "pbrMetallicRoughness": {"baseColorFactor": [1.0, 1.0, 1.0, 1.0], "metallicFactor": 0.0, "roughnessFactor": 0.50},
    })
    hand_mat_idx = len(materials) - 1

    groups = contact_groups(model, base_rig)
    animations = []
    clip_summaries = []
    for clip_id, clip_label, fbx_name, ground_mode in ALL_18_CLIPS:
        fbx_path = pack_dir / fbx_name
        cap = capture_from_fbx(fbx_path)
        # T7.53: owner flagged asymmetric hands in 001_Squats (source FBX has 0 thumb keys
        # on left and curled fist on right). Reuse REAL captured symmetrical open-palm finger
        # rotations from 004_Push_ups (same SKM_Quinn skeleton) — zero procedural angles.
        hand_pose_source = 'native'
        if clip_id == '001_Squats':
            for b in [f'{d}_{s}_{sfx}' for sfx in ('l', 'r') for d in DIGITS for s in ('01', '02', '03')]:
                if b in base_cap.rotations:
                    cap.rotations[b] = list(base_cap.rotations[b])
                elif b in cap.rotations:
                    del cap.rotations[b]
            hand_pose_source = 'captured_004_open_palm_symmetric'
        clip_rig = LimbFitRig(model, cap)
        clip_rig.fit_rest(cap)
        clip_rig.set_unified_bind(base_rig.bind, base_rig.ibm, base_rig.points, cap)
        lift, ground_info = _clip_grounding(clip_rig, cap, ground_mode, groups)

        n_frames = max(2, round(cap.duration * fps) + 1)
        times = [min(cap.duration, i / fps) for i in range(n_frames)]
        if abs(times[-1] - cap.duration) > 1e-4:
            times.append(cap.duration)

        hips_trans = []
        joint_rots = [[] for _ in joints]
        prev_q = [None] * len(joints)
        max_fk_err = 0.0
        min_q_dot = 1.0
        hips_ys = []

        for t in times:
            pose = cap.pose(t)
            pose["pelvis"] = list(pose["pelvis"])
            pose["pelvis"][13] += lift / clip_rig.scale
            mats, ctrs = clip_rig.fk(pose)
            hips_ys.append(ctrs[0][1])
            G_posed = dict(globals_bind)
            for j, node_idx in enumerate(joints):
                G_posed[node_idx] = mul(mats[j], globals_bind[node_idx])
            rebuilt = dict(globals_bind)
            for j, node_idx in enumerate(joints):
                pnode = parents[node_idx]
                L = mul(inv(G_posed[pnode]), G_posed[node_idx])
                tr, q, sc = decompose_rigid(L)
                if prev_q[j] is not None:
                    dq = sum(a * b for a, b in zip(prev_q[j], q))
                    if dq < 0.0:
                        q = [-v for v in q]
                        dq = -dq
                    if dq < min_q_dot:
                        min_q_dot = dq
                prev_q[j] = q
                joint_rots[j].append(tuple(q))
                if j == 0:
                    hips_trans.append(tuple(tr))
                    rebuilt[node_idx] = mul(rebuilt[pnode], raw.mat_from_trs(tr, q, sc))
                else:
                    rest_t = nodes[node_idx]["translation"]
                    rebuilt[node_idx] = mul(rebuilt[pnode], raw.mat_from_trs(rest_t, q, [1.0, 1.0, 1.0]))
                M_rec = mul(rebuilt[node_idx], base_rig.ibm[j])
                err = max(abs(a - b) for a, b in zip(M_rec, mats[j]))
                if err > max_fk_err:
                    max_fk_err = err

        # Loop seam pos/rot
        seam_pos_mm = math.dist(hips_trans[0], hips_trans[-1]) * 10.0  # cm -> mm
        seam_rot_deg = max(
            math.degrees(2.0 * math.acos(min(1.0, abs(sum(joint_rots[j][0][k] * joint_rots[j][-1][k] for k in range(4))))))
            for j in range(len(joints))
        )

        time_acc = add_accessor(times, "f", "SCALAR", 5126, with_bounds=True, scalar=True)
        samplers = []
        channels = []
        tr_acc = add_accessor(hips_trans, "f", "VEC3", 5126)
        samplers.append({"input": time_acc, "interpolation": "LINEAR", "output": tr_acc})
        channels.append({"sampler": len(samplers) - 1, "target": {"node": joints[0], "path": "translation"}})
        for j, node_idx in enumerate(joints):
            q_acc = add_accessor(joint_rots[j], "f", "VEC4", 5126)
            samplers.append({"input": time_acc, "interpolation": "LINEAR", "output": q_acc})
            channels.append({"sampler": len(samplers) - 1, "target": {"node": node_idx, "path": "rotation"}})

        animations.append({"name": clip_label, "channels": channels, "samplers": samplers})
        clip_summaries.append({
            "id": clip_id,
            "name": clip_label,
            "source_file": fbx_name,
            "source_bones": len(cap.bones),
            "duration_s": round(cap.duration, 4),
            "frames": len(times),
            "channels": len(channels),
            "max_fk_matrix_error": float(format(max_fk_err, ".3g")),
            "min_quat_dot": round(min_q_dot, 4),
            "loop_seam_pos_mm": round(seam_pos_mm, 2),
            "loop_seam_rot_deg": round(seam_rot_deg, 2),
            "hips_y_m": [round(min(hips_ys), 3), round(max(hips_ys), 3)],
            "hand_pose_source": hand_pose_source,
            "grounding": ground_info,
        })
        print(f"  baked {clip_id:32s} {len(times):3d}f err={max_fk_err:.2e} minDot={min_q_dot:.4f} seam={seam_rot_deg:4.1f}° lift={ground_info['lift_mm']:+5.1f}mm", flush=True)

    # T7.54: Append the 8 owner-authorized analytic 2-bone IK `forma` exercises
    # (clearly tagged motion_source="biomech_ik_t754" — never disguised as mocap).
    j_to_p = {node: idx for idx, node in enumerate(joints)}
    parents_pal = [j_to_p.get(parents.get(node)) for node in joints]
    brig = BiomechRig(base_rig.bind, model.palette, parents_pal)
    for clip_id, clip_label, dur, solve_fn in BIOMECH_EXERCISES:
        n_frames = max(2, round(dur * fps) + 1)
        times = [dur * i / (n_frames - 1) for i in range(n_frames)]
        hips_trans = []
        joint_rots = [[] for _ in joints]
        prev_q = [None] * len(joints)
        max_fk_err = 0.0
        min_q_dot = 1.0
        hips_ys = []
        for i, t in enumerate(times):
            u = i / (n_frames - 1)
            mats, ctrs = solve_fn(brig, u)
            hips_ys.append(ctrs[0][1])
            G_posed = dict(globals_bind)
            for j, node_idx in enumerate(joints):
                G_posed[node_idx] = mul(mats[j], globals_bind[node_idx])
            rebuilt = dict(globals_bind)
            for j, node_idx in enumerate(joints):
                pnode = parents[node_idx]
                L = mul(inv(G_posed[pnode]), G_posed[node_idx])
                tr, q, sc = decompose_rigid(L)
                if prev_q[j] is not None:
                    dq = sum(a * b for a, b in zip(prev_q[j], q))
                    if dq < 0.0:
                        q = [-v for v in q]
                        dq = -dq
                    if dq < min_q_dot:
                        min_q_dot = dq
                prev_q[j] = q
                joint_rots[j].append(tuple(q))
                if j == 0:
                    hips_trans.append(tuple(tr))
                    rebuilt[node_idx] = mul(rebuilt[pnode], raw.mat_from_trs(tr, q, sc))
                else:
                    rest_t = nodes[node_idx]["translation"]
                    rebuilt[node_idx] = mul(rebuilt[pnode], raw.mat_from_trs(rest_t, q, [1.0, 1.0, 1.0]))
                M_rec = mul(rebuilt[node_idx], base_rig.ibm[j])
                err = max(abs(a - b) for a, b in zip(M_rec, mats[j]))
                if err > max_fk_err:
                    max_fk_err = err
        seam_pos_mm = math.dist(hips_trans[0], hips_trans[-1]) * 10.0
        seam_rot_deg = max(
            math.degrees(2.0 * math.acos(min(1.0, abs(sum(joint_rots[j][0][k] * joint_rots[j][-1][k] for k in range(4))))))
            for j in range(len(joints))
        )
        time_acc = add_accessor(times, "f", "SCALAR", 5126, with_bounds=True, scalar=True)
        samplers = []
        channels = []
        tr_acc = add_accessor(hips_trans, "f", "VEC3", 5126)
        samplers.append({"input": time_acc, "interpolation": "LINEAR", "output": tr_acc})
        channels.append({"sampler": len(samplers) - 1, "target": {"node": joints[0], "path": "translation"}})
        for j, node_idx in enumerate(joints):
            q_acc = add_accessor(joint_rots[j], "f", "VEC4", 5126)
            samplers.append({"input": time_acc, "interpolation": "LINEAR", "output": q_acc})
            channels.append({"sampler": len(samplers) - 1, "target": {"node": node_idx, "path": "rotation"}})
        animations.append({"name": clip_label, "channels": channels, "samplers": samplers})
        clip_summaries.append({
            "id": clip_id,
            "name": clip_label,
            "source_file": "biomech_ik_exercises.py",
            "motion_source": "biomech_ik_t754",
            "duration_s": round(dur, 4),
            "frames": len(times),
            "channels": len(channels),
            "max_fk_matrix_error": float(format(max_fk_err, ".3g")),
            "min_quat_dot": round(min_q_dot, 4),
            "loop_seam_pos_mm": round(seam_pos_mm, 2),
            "loop_seam_rot_deg": round(seam_rot_deg, 2),
            "hips_y_m": [round(min(hips_ys), 3), round(max(hips_ys), 3)],
            "hand_pose_source": "straight_open_palm_rigid",
            "grounding": {"mode": "analytic_ik_locked", "lift_mm": 0.0},
        })
        print(f"  baked {clip_id:32s} {len(times):3d}f err={max_fk_err:.2e} minDot={min_q_dot:.4f} seam={seam_rot_deg:4.1f}° (IK)", flush=True)

    align4(bin_data)
    body_attrs = {"POSITION": pos_acc, "NORMAL": nrm_acc, "TANGENT": tan_acc, "TEXCOORD_0": uv_acc, "JOINTS_0": j_acc, "WEIGHTS_0": w_acc}
    hand_attrs = {"POSITION": pos_acc, "NORMAL": nrm_acc, "COLOR_0": col_acc, "JOINTS_0": j_acc, "WEIGHTS_0": w_acc}
    gltf = {
        "asset": {"generator": "fitpulse T7.52 all-18 exercise preview (stdlib)", "version": "2.0"},
        "scene": 0,
        "scenes": copy.deepcopy(src_doc.get("scenes", [{"nodes": [25]}])),
        "nodes": nodes,
        "meshes": [{"name": "char1_grafted_all18", "primitives": [
            {"attributes": body_attrs, "indices": body_idx_acc, "material": 0, "mode": 4},
            {"attributes": hand_attrs, "indices": hand_idx_acc, "material": hand_mat_idx, "mode": 4},
        ]}],
        "materials": materials,
        "textures": copy.deepcopy(src_doc.get("textures", [])),
        "samplers": copy.deepcopy(src_doc.get("samplers", [])),
        "images": images,
        "skins": [{"name": src_doc["skins"][0].get("name", "Armature"), "inverseBindMatrices": ibm_acc, "joints": list(joints)}],
        "animations": animations,
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(bin_data)}],
    }
    json_bytes = json.dumps(gltf, separators=(",", ":")).encode()
    while len(json_bytes) % 4:
        json_bytes += b" "
    total = 12 + 8 + len(json_bytes) + 8 + len(bin_data)
    glb = struct.pack("<III", GLB_MAGIC, 2, total)
    glb += struct.pack("<II", len(json_bytes), CHUNK_JSON) + json_bytes
    glb += struct.pack("<II", len(bin_data), CHUNK_BIN) + bytes(bin_data)
    stats = {
        "schema": "T7.52 all-18 SportDemoAnimPack audit v1",
        "production_glb_sha256": SHA,
        "donor": profile,
        "rig_mode": "LimbFitRig",
        "wrist_cut_m": WRIST_CUT_CLEAN,
        "cuff_inward_faces": cuff_inward,
        "vertices": len(out_pts),
        "body_triangles": len(out_body_faces),
        "hand_triangles": len(out_hand_faces),
        "joints": len(joints),
        "bytes": len(glb),
        "sha256": hashlib.sha256(glb).hexdigest(),
        "clip_count": len(clip_summaries),
        "clips": clip_summaries,
    }
    return glb, stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pack", type=Path, default=DEFAULT_PACK)
    ap.add_argument("--report", type=Path, default=ROOT / "docs/audits/T7.52/all18_report.json")
    args = ap.parse_args()
    t0 = time.time()
    out_dir = os.environ.get("FITPULSE_GLB_OUT") or tempfile.gettempdir()
    real_out, real_root = os.path.realpath(out_dir), os.path.realpath(str(ROOT))
    require(real_out != real_root and not real_out.startswith(real_root + os.sep),
            "Animated preview GLB must live outside the repository (AGENTS.md #5)")
    glb, stats = build_all18_glb(args.pack, "Female")
    out_path = os.path.join(out_dir, "fitpulse_meshy_hands_female_all18.glb")
    with open(out_path, "wb") as handle:
        handle.write(glb)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(stats, ensure_ascii=False, indent=1) + "\n")
    print(f"DONE in {time.time()-t0:.1f}s -> {out_path} ({stats['bytes']} bytes, sha256={stats['sha256']})")


if __name__ == "__main__":
    main()
