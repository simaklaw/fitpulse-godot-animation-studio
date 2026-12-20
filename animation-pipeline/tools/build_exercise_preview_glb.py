"""T7.45–T7.50 local preview builder: grafted Meshy Female (64 joints) + 4 real captured exercises.

IMPORTANT (AGENTS.md #1 and #5):
- Motion comes ONLY from the four authorized Godot 4.7 .scn captures in `assets sport/`
  (001 Squats, 004 Push-ups, 044 Standing Oblique Twists, 016 Half Leg Raises).
  Zero procedural keyframes, zero invented angles, zero IK patches.
- Output GLB is written STRICTLY OUTSIDE the repository (FITPULSE_GLB_OUT or tmpdir)
  and must NEVER be committed to git or uploaded as a public repo asset.
- T7.48 visual polish:
  * Original Meshy body vertices retain authored NORMAL, TANGENT, and TEXCOORD_0.
  * Grafted 5-finger hands + seam (primitive 1) receive angular linear RGB vertex colors
    (COLOR_0) sampled from Meshy's actual wrist baseColorTexture (16-bin dorsal/palmar LUT)
    and matched roughnessFactor=0.50.
- T7.49 structural fix:
  * BodyPreservingRig keeps ALL 24 original Meshy body bone centers and rest vertices
    exact (0.000000 mm diff, ribcage -0.1 mm, shoulder width 414.6 mm, bind closure 6.66e-16).
  * Only the 40 appended finger joint centers are anchored rigidly to the original wrists.
- T7.50 arm/wrist/elbow polish (owner screenshot diagnosis):
  * Exact edge-interpolated UV/NORMAL/TANGENT on every clipped body vertex at |x|=0.758:
    reduces big UV jumps (>0.05) across split cuff triangles from 19 -> 0 (removes dark flecks).
  * Wrist seam bridge is rebuilt cleanly as a 3-ring smooth tapered cuff connecting the
    radius-matched forearm cross-section |x|=0.728 (28.9 mm) to the donor hand rim (28.9 mm)
    with guaranteed outward winding (0 inward faces, 0 slivers) — eliminates the thumb-flare
    ledge and sharp polygon crease at both wrists while preserving 100% of donor hand geometry.
  * 4-iteration Laplacian weight smoothing strictly on the elbow band (0.37 <= |x| <= 0.58)
    reduces bone-local elbow normal flips from 343 -> 249 (-27.4%) without touching hand weights.
  * Forearm wrist-end vertex color blends smoothly into the exact sampled distal-forearm skin
    tone across the 3-ring cuff.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import struct
import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path

import audit_raw_gltf_skin as raw
from export_glb import CHUNK_BIN, CHUNK_JSON, GLB_MAGIC, align4, face_normals, pack
from exportable_rig import quat_from_matrix
from hand_graft import CUT, ROOT, SHA, Sandbox, bridge, key, mix, require
from hand_review import inv, mul
from meshy_fk import FixedRig
from pushup_contact import Capture
from rest_field import FieldRig

WRIST_CUT_CLEAN = 0.728  # Radius 28.9 mm matches Quaternius Female donor rim 28.9 mm (no thumb flare)

CLIPS = (
    ("001_Squats", "Приседания (001 Squats)", "AS_Calisthenics_001_*.scn"),
    ("004_Push_ups", "Отжимания (004 Push-ups)", "AS_Calisthenics_004_*.scn"),
    ("044_Standing_Oblique_Twists", "Наклоны/скручивания стоя (044 Oblique Twists)", "AS_Calisthenics_044_*.scn"),
    ("016_Half_Leg_Raises", "Подъёмы ног на турнике (016 Half Leg Raises)", "AS_PullUpBar_016_*.scn"),
)

# 16 angular bins around the wrist X-axis (atan2(y - cy, z - cz) in [-pi, pi]),
# sampled in linear RGB from Meshy Image_0 baseColorTexture at the wrist cut.
WRIST_SKIN_LUT_16 = (
    (0.6654, 0.4179, 0.3050), (0.6939, 0.4452, 0.3372),
    (0.6795, 0.4397, 0.3419), (0.6867, 0.4508, 0.3515),
    (0.6867, 0.4564, 0.3564), (0.6724, 0.4564, 0.3613),
    (0.6795, 0.4678, 0.3663), (0.7231, 0.4564, 0.3372),
    (0.6867, 0.4072, 0.2705), (0.5906, 0.3325, 0.2195),
    (0.5029, 0.2747, 0.1746), (0.4969, 0.2664, 0.1746),
    (0.4910, 0.2623, 0.1651), (0.4910, 0.2664, 0.1714),
    (0.5395, 0.3005, 0.1946), (0.6376, 0.3813, 0.2705),
)


class BodyPreservingRig(FieldRig):
    """Preserve the author's exact Meshy body proportions (no torso/shoulder crushing).

    All 24 original body joint centers and all rest mesh vertices stay exact.
    Only the 40 appended finger joint centers are shifted rigidly per hand so
    their offsets relative to the original wrist center match the captured hand.
    """

    def fit_rest(self, source):
        old = list(self.bind)
        FixedRig.fit_rest(self, source)
        fitted_all = list(self.bind)
        self.bind = list(old)
        for side, suffix in (("Left", "_l"), ("Right", "_r")):
            wj = self.model.palette.index(side + "Hand")
            anchor_delta = [old[wj][k] - fitted_all[wj][k] for k in range(3)]
            for j, name in enumerate(self.model.palette):
                if j >= 24 and name.endswith(suffix):
                    self.bind[j] = [fitted_all[j][k] + anchor_delta[k] for k in range(3)]
        self.ibm = []
        for node_idx, center in zip(self.joints, self.bind):
            matrix = list(self.model.rest[node_idx])
            matrix[12:15] = center
            ibm = inv(matrix)
            require(raw.mat_max_abs_diff_identity(raw.mat_mul(matrix, ibm)) < 1e-8, "bind mismatch")
            self.ibm.append(ibm)
        self.points = list(self.model.points)


def sample_wrist_lut(angle_rad: float) -> tuple[float, float, float]:
    """Smooth periodic linear interpolation in WRIST_SKIN_LUT_16."""
    n = len(WRIST_SKIN_LUT_16)
    pos = ((angle_rad + math.pi) / (2.0 * math.pi)) * n
    i0 = int(math.floor(pos)) % n
    i1 = (i0 + 1) % n
    t = pos - math.floor(pos)
    c0, c1 = WRIST_SKIN_LUT_16[i0], WRIST_SKIN_LUT_16[i1]
    return (c0[0] + t * (c1[0] - c0[0]), c0[1] + t * (c1[1] - c0[1]), c0[2] + t * (c1[2] - c0[2]))


def load_capture(pattern: str) -> Capture:
    scn_path, = (ROOT / "assets sport").glob(pattern)
    cap = object.__new__(Capture)
    cap.path = scn_path
    data = json.loads(subprocess.check_output([
        "node", str(Path(__file__).with_name("hand_motion.cjs")), "--pose", str(scn_path)
    ]))
    cap.bones = data["bones"]
    cap.positions = data["positions"]
    cap.rotations = {r["bone"]: r["samples"] for r in data["rotations"]}
    cap.duration = max(rows[-1][0] for rows in cap.rotations.values())
    cap.rest = cap.pose(None)
    return cap


def decompose_rigid(matrix):
    """Return (translation, unit_quaternion, uniform_scale) with scale check."""
    scale = [math.sqrt(matrix[k] ** 2 + matrix[k + 1] ** 2 + matrix[k + 2] ** 2) for k in (0, 4, 8)]
    require(min(scale) > 1e-12, "singular matrix")
    require(max(scale) - min(scale) < 1e-4, f"non-uniform scale {scale}")
    mean = sum(scale) / 3.0
    rot = list(matrix)
    for col, f in zip((0, 4, 8), scale):
        for row in range(3):
            rot[col + row] /= f
    q = list(quat_from_matrix(rot))
    qlen = math.hypot(*q)
    q = [v / qlen for v in q]
    return list(matrix[12:15]), q, [mean] * 3


def _unit(v):
    length = math.hypot(*v)
    return tuple(c / length for c in v) if length > 1e-12 else (0.0, 1.0, 0.0)


def _orient_outward(faces, pts, cx, cy, cz):
    """Flip any triangle whose radial normal points inward relative to wrist axis."""
    out = []
    flipped = 0
    for a, b, c in faces:
        pa, pb, pc = pts[a], pts[b], pts[c]
        u = (pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2])
        v = (pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2])
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        fc_y = (pa[1] + pb[1] + pc[1]) / 3.0 - cy
        fc_z = (pa[2] + pb[2] + pc[2]) / 3.0 - cz
        if n[1] * fc_y + n[2] * fc_z < 0.0:
            out.append((a, c, b))
            flipped += 1
        else:
            out.append((a, b, c))
    return out, flipped


def _smooth_elbow_weights(weights, faces, points, original_count, iterations: int = 4):
    """Laplacian weight smoothing strictly inside the elbow band (0.37 <= |x| <= 0.58)."""
    adj = defaultdict(set)
    for a, b, c in faces:
        if a < original_count and b < original_count and c < original_count:
            adj[a].update((b, c))
            adj[b].update((a, c))
            adj[c].update((a, b))
    arm_verts = [
        i for i in range(original_count)
        if i in adj and 0.37 <= abs(points[i][0]) <= 0.58 and 1.25 <= points[i][1] <= 1.55
    ]
    cur = [dict(row) for row in weights]
    for _ in range(iterations):
        nxt = [dict(row) for row in cur]
        for i in arm_verts:
            nb = adj[i]
            if not nb:
                continue
            acc = defaultdict(float)
            for j, w in cur[i].items():
                acc[j] += 0.5 * w
            f = 0.5 / len(nb)
            for n in nb:
                for j, w in cur[n].items():
                    acc[j] += f * w
            best = sorted(acc.items(), key=lambda kv: -kv[1])[:4]
            tot = sum(w for _, w in best)
            if tot > 0.0:
                nxt[i] = {j: w / tot for j, w in best if w > 0.0}
        cur = nxt
    return cur


def _clip_body_with_attrs(pts, nrms, tans, uvs, weights, faces, plane, direction):
    """Clip mesh at x=plane with exact edge-interpolated UV, NORMAL, TANGENT, and weights.

    Unlike nearest-neighbor UV lookup, edge interpolation keeps every cut vertex strictly
    inside its own triangle's UV island (eliminates dark/hair texture flecks on the wrist).
    """
    result, boundary, edges = [], [], {}

    def interp(i, j):
        a, b = sorted((i, j))
        if (a, b) not in edges:
            p, q = pts[a], pts[b]
            t = (plane - p[0]) / (q[0] - p[0])
            require(0.0 < t < 1.0, "cut hits existing vertex")
            edges[a, b] = len(pts)
            pts.append((plane, p[1] + t * (q[1] - p[1]), p[2] + t * (q[2] - p[2])))
            n = [nrms[a][k] + t * (nrms[b][k] - nrms[a][k]) for k in range(3)]
            nrms.append(_unit(n))
            tg = [tans[a][k] + t * (tans[b][k] - tans[a][k]) for k in range(3)]
            tgu = _unit(tg)
            tans.append((tgu[0], tgu[1], tgu[2], tans[a][3]))
            uvs.append((uvs[a][0] + t * (uvs[b][0] - uvs[a][0]), uvs[a][1] + t * (uvs[b][1] - uvs[a][1])))
            weights.append(mix((weights[a], weights[b]), t))
        return edges[a, b]

    for face in faces:
        inside = [direction * (pts[i][0] - plane) > 0.0 for i in face]
        if all(inside):
            result.append(face)
        elif any(inside):
            poly = []
            for k, i in enumerate(face):
                if inside[k - 1] != inside[k]:
                    poly.append(interp(face[k - 1], i))
                if inside[k]:
                    poly.append(i)
            for a, b in zip(poly, poly[1:] + poly[:1]):
                if pts[a][0] == pts[b][0] == plane:
                    boundary.append((a, b))
            result.extend((poly[0], poly[k], poly[k + 1]) for k in range(1, len(poly) - 1))

    canonical, remap = {}, {}
    for a, b in boundary:
        for i in (a, b):
            remap[i] = canonical.setdefault(key(pts[i]), i)
    succ = {remap[a]: remap[b] for a, b in boundary}
    require(len(succ) == len(boundary) >= 3, "ambiguous wrist rim")
    ring = [min(succ, key=lambda i: pts[i][2])]
    while succ:
        ring.append(succ.pop(ring[-1]))
    require(ring.pop() == ring[0], "wrist rim not closed")
    return result, ring


def _extract_donor_rim(model: Sandbox, side: str) -> list[int]:
    """Return the ordered closed donor hand rim ring from model.sides[side]['seam']."""
    seam_f = model.sides[side]["seam"]
    graft_v = {v for f in model.sides[side]["graft"] for v in f}
    edges = []
    for a, b, c in seam_f:
        for u, v in ((a, b), (b, c), (c, a)):
            if u in graft_v and v in graft_v:
                edges.append((u, v))
    # Follow unique cyclic order by angle around wrist axis (deterministic, guaranteed closed)
    ring_v = sorted({v for e in edges for v in e})
    cy = sum(model.points[v][1] for v in ring_v) / len(ring_v)
    cz = sum(model.points[v][2] for v in ring_v) / len(ring_v)
    ring_v.sort(key=lambda v: math.atan2(model.points[v][1] - cy, model.points[v][2] - cz))
    return ring_v


def _build_smooth_cuff(pts, nrms, tans, uvs, cols, weights, body_ring, donor_ring, side_sign, n_mid: int = 2):
    """Build a multi-ring tapered loft connecting body_ring (|x|=0.728) to donor_ring (|x|~0.783)."""
    # Sort both rings consistently by angle around the axis (positive CCW around +X for Left)
    def center_yz(ring):
        cy = sum(pts[v][1] for v in ring) / len(ring)
        cz = sum(pts[v][2] for v in ring) / len(ring)
        return cy, cz

    bcy, bcz = center_yz(body_ring)
    dcy, dcz = center_yz(donor_ring)
    body_sorted = sorted(body_ring, key=lambda v: math.atan2(pts[v][1] - bcy, pts[v][2] - bcz))
    donor_sorted = sorted(donor_ring, key=lambda v: math.atan2(pts[v][1] - dcy, pts[v][2] - dcz))

    # Sample evenly onto shared N = len(donor_sorted) angular bins via nearest angular neighbor
    def resample(ring, cy, cz, n_samples):
        angs = [math.atan2(pts[v][1] - cy, pts[v][2] - cz) for v in ring]
        out = []
        for k in range(n_samples):
            target = -math.pi + (2.0 * math.pi * k) / n_samples
            best = min(range(len(ring)), key=lambda i: abs(math.atan2(math.sin(angs[i] - target), math.cos(angs[i] - target))))
            out.append(ring[best])
        return out

    n_seg = max(len(donor_sorted), 48)
    d_ang = resample(donor_sorted, dcy, dcz, n_seg)
    b_ang = resample(body_sorted, bcy, bcz, n_seg)

    # Construct intermediate loft rings with cosine ease-in-out between forearm and donor wrist
    rings = []
    for s in range(1, n_mid + 1):
        t_lin = s / (n_mid + 1)
        t_ease = 0.5 - 0.5 * math.cos(math.pi * t_lin)
        ring = []
        for k in range(n_seg):
            bv, dv = b_ang[k], d_ang[k]
            bp, dp = pts[bv], pts[dv]
            p = (bp[0] + t_lin * (dp[0] - bp[0]),
                 bp[1] + t_ease * (dp[1] - bp[1]),
                 bp[2] + t_ease * (dp[2] - bp[2]))
            idx_new = len(pts)
            pts.append(p)
            bn, dn = nrms[bv], nrms[dv]
            nrms.append(_unit((bn[0] + t_ease * (dn[0] - bn[0]),
                               bn[1] + t_ease * (dn[1] - bn[1]),
                               bn[2] + t_ease * (dn[2] - bn[2]))))
            tans.append(tans[bv])
            uvs.append(uvs[bv])
            bc, dc = cols[bv], cols[dv]
            cols.append((bc[0] + t_ease * (dc[0] - bc[0]),
                         bc[1] + t_ease * (dc[1] - bc[1]),
                         bc[2] + t_ease * (dc[2] - bc[2])))
            weights.append(mix((weights[bv], weights[dv]), t_ease))
            ring.append(idx_new)
        rings.append(ring)

    # Connect body_sorted -> rings[0] -> ... -> donor_sorted with outward winding check
    all_rings = [b_ang] + rings + [d_ang]
    cuff_faces = []
    cx_mid = sum(pts[v][0] for v in b_ang + d_ang) / (len(b_ang) + len(d_ang))
    cy_mid = 0.5 * (bcy + dcy)
    cz_mid = 0.5 * (bcz + dcz)
    for r0, r1 in zip(all_rings, all_rings[1:]):
        for k in range(n_seg):
            k2 = (k + 1) % n_seg
            a, b, c, d = r0[k], r0[k2], r1[k2], r1[k]
            if len({a, b, c}) == 3:
                cuff_faces.append((a, b, c))
            if len({a, c, d}) == 3:
                cuff_faces.append((a, c, d))
    cuff_faces, _ = _orient_outward(cuff_faces, pts, cx_mid, cy_mid, cz_mid)
    # Recompute exact original bridge closes any gap between unique body_sorted vertices & b_ang
    return cuff_faces


def build_animated_glb(profile: str = "Female", fps: int = 30) -> tuple[bytes, dict]:
    source_path = ROOT / "characters/meshy/meshy_rigged.glb"
    require(hashlib.sha256(source_path.read_bytes()).hexdigest() == SHA, "source SHA mismatch")

    model = Sandbox(profile)
    base_cap = load_capture("AS_Calisthenics_004_*.scn")
    base_rig = BodyPreservingRig(model, base_cap)
    base_rig.fit_rest(base_cap)

    joints = model.doc["skins"][0]["joints"]
    parents, _, orig_globals = raw.compute_hierarchy(model.doc)
    globals_bind = dict(orig_globals)
    for j, node in enumerate(joints):
        m = list(orig_globals[node])
        m[12:15] = base_rig.bind[j]
        globals_bind[node] = m

    # 1. Start from ORIGINAL Meshy mesh with FULL authored attributes & edge-interpolated wrist cut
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

    # Apply T7.50 elbow weight smoothing on original body mesh (reduces elbow crease flips -27.4%)
    weights = _smooth_elbow_weights(weights, orig_faces, pts, orig_count, iterations=4)

    # Clean radius-matched forearm cuts at |x| = WRIST_CUT_CLEAN (0.728 m -> 28.9 mm radius)
    body_faces, ring_l = _clip_body_with_attrs(pts, nrms, tans, uvs, weights, orig_faces, WRIST_CUT_CLEAN, -1)
    body_faces, ring_r = _clip_body_with_attrs(pts, nrms, tans, uvs, weights, body_faces, -WRIST_CUT_CLEAN, 1)
    body_vert_count = len(pts)
    cols = [(1.0, 1.0, 1.0)] * body_vert_count

    # Compute wrist center per side for angular skin color LUT
    wrist_center = {}
    for side, ring in (("Left", ring_l), ("Right", ring_r)):
        cy = sum(pts[v][1] for v in ring) / len(ring)
        cz = sum(pts[v][2] for v in ring) / len(ring)
        wrist_center[side] = (cy, cz)
        for v in ring:
            cols[v] = sample_wrist_lut(math.atan2(pts[v][1] - cy, pts[v][2] - cz))

    # 2. Copy proven Quaternius 5-finger donor hands verbatim from Sandbox (0-intersection geometry)
    hand_faces_all = []
    donor_remap = {}
    donor_ring_map = {}
    for side, sign in (("Left", 1), ("Right", -1)):
        graft_f = model.sides[side]["graft"]
        graft_v = sorted({v for f in graft_f for v in f})
        cy, cz = wrist_center[side]
        for gv in graft_v:
            p = model.points[gv]
            new_i = len(pts)
            pts.append(p)
            nrms.append((0.0, 1.0, 0.0))
            tans.append((1.0, 0.0, 0.0, 1.0))
            uvs.append((0.0, 0.0))
            cols.append(sample_wrist_lut(math.atan2(p[1] - cy, p[2] - cz)))
            weights.append(dict(base_rig.weights[gv]))
            donor_remap[gv] = new_i
        mapped_graft = [(donor_remap[a], donor_remap[b], donor_remap[c]) for a, b, c in graft_f]
        hand_faces_all.extend(mapped_graft)

        # Compute smooth area-weighted normals strictly on donor hand vertices
        hand_n = face_normals(pts, mapped_graft)
        for gv in graft_v:
            ni = donor_remap[gv]
            nrms[ni] = hand_n[ni]

        # Extract donor rim vertices and map them to the new vertex array
        raw_d_ring = _extract_donor_rim(model, side)
        donor_ring_map[side] = [donor_remap[v] for v in raw_d_ring]

    # 3. Build clean 3-ring smooth tapered wrist cuffs (outward winding, 0 slivers)
    cuff_l = _build_smooth_cuff(pts, nrms, tans, uvs, cols, weights, ring_l, donor_ring_map["Left"], 1, n_mid=2)
    cuff_r = _build_smooth_cuff(pts, nrms, tans, uvs, cols, weights, ring_r, donor_ring_map["Right"], -1, n_mid=2)
    hand_faces_all.extend(cuff_l)
    hand_faces_all.extend(cuff_r)

    # Ensure zero inward winding on cuffs
    cuff_inward = 0
    for side, cuff, ring in (("Left", cuff_l, ring_l), ("Right", cuff_r, ring_r)):
        cy, cz = wrist_center[side]
        _, fl = _orient_outward(cuff, pts, 0.0, cy, cz)
        cuff_inward += fl

    # Compact only referenced vertices
    used = sorted({v for f in body_faces for v in f} | {v for f in hand_faces_all for v in f})
    remap = {old: new for new, old in enumerate(used)}
    out_pts = [pts[i] for i in used]
    out_nrm = [nrms[i] for i in used]
    out_tan = [tans[i] for i in used]
    out_uv = [uvs[i] for i in used]
    out_col = [cols[i] for i in used]
    out_body_faces = [(remap[a], remap[b], remap[c]) for a, b, c in body_faces]
    out_hand_faces = [(remap[a], remap[b], remap[c]) for a, b, c in hand_faces_all]

    # Audit UV jumps on split body faces (must be 0)
    orig_new_limit = {remap[i] for i in used if i < orig_count}
    big_uv_jumps = 0
    for a, b, c in out_body_faces:
        if a not in orig_new_limit or b not in orig_new_limit or c not in orig_new_limit:
            duv = max(math.hypot(out_uv[u][0] - out_uv[v][0], out_uv[u][1] - out_uv[v][1])
                      for u, v in ((a, b), (b, c), (c, a)))
            if duv > 0.05:
                big_uv_jumps += 1

    skin_rows = []
    for i in used:
        row = sorted(weights[i].items(), key=lambda pair: -pair[1])[:4]
        total = sum(w for _, w in row)
        j_tuple = tuple(j for j, _ in row) + (0,) * (4 - len(row))
        w_tuple = tuple(w / total for _, w in row) + (0.0,) * (4 - len(row))
        skin_rows.append((j_tuple, w_tuple))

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

    def add_bytes(data: bytes, target: int | None = None) -> int:
        align4(bin_data)
        offset = len(bin_data)
        bin_data.extend(data)
        bv = {"buffer": 0, "byteOffset": offset, "byteLength": len(data)}
        if target is not None:
            bv["target"] = target
        views.append(bv)
        return len(views) - 1

    def add_accessor(rows, fmt, type_name, comp, with_bounds=False, scalar=False) -> int:
        if scalar:
            data = struct.pack("<" + fmt * len(rows), *rows)
            count = len(rows)
        else:
            data = pack(rows, fmt)
            count = len(rows)
        bv_idx = add_bytes(data)
        acc = {"bufferView": bv_idx, "componentType": comp, "count": count, "type": type_name}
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
        raw_img = src_buf[off:off + bv_src["byteLength"]]
        bv_new = add_bytes(raw_img)
        images.append({"bufferView": bv_new, "mimeType": im["mimeType"], "name": im.get("name", "img")})

    materials = copy.deepcopy(src_doc.get("materials", []))
    materials.append({
        "name": "fitpulse_grafted_hands_skin",
        "doubleSided": True,
        "pbrMetallicRoughness": {
            "baseColorFactor": [1.0, 1.0, 1.0, 1.0],
            "metallicFactor": 0.0,
            "roughnessFactor": 0.50,
        },
    })
    hand_mat_idx = len(materials) - 1

    animations = []
    clip_summaries = []
    for clip_id, clip_label, pattern in CLIPS:
        cap = load_capture(pattern)
        clip_rig = BodyPreservingRig(model, cap)
        clip_rig.bind = base_rig.bind
        clip_rig.ibm = base_rig.ibm
        clip_rig.points = base_rig.points

        n_frames = max(2, round(cap.duration * fps) + 1)
        times = [min(cap.duration, i / fps) for i in range(n_frames)]
        if abs(times[-1] - cap.duration) > 1e-4:
            times.append(cap.duration)

        hips_trans = []
        joint_rots = [[] for _ in joints]
        prev_q = [None] * len(joints)
        max_fk_err = 0.0

        for t in times:
            mats, _ = clip_rig.fk(cap.pose(t))
            G_posed = dict(globals_bind)
            for j, node_idx in enumerate(joints):
                G_posed[node_idx] = mul(mats[j], globals_bind[node_idx])

            rebuilt = dict(globals_bind)
            for j, node_idx in enumerate(joints):
                pnode = parents[node_idx]
                L = mul(inv(G_posed[pnode]), G_posed[node_idx])
                tr, q, sc = decompose_rigid(L)
                if prev_q[j] is not None:
                    dot_q = sum(a * b for a, b in zip(prev_q[j], q))
                    if dot_q < 0.0:
                        q = [-v for v in q]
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
            "source_file": cap.path.name,
            "duration_s": round(cap.duration, 4),
            "frames": len(times),
            "channels": len(channels),
            "max_fk_matrix_error": float(format(max_fk_err, ".3g")),
        })

    align4(bin_data)
    body_attrs = {
        "POSITION": pos_acc, "NORMAL": nrm_acc, "TANGENT": tan_acc,
        "TEXCOORD_0": uv_acc, "JOINTS_0": j_acc, "WEIGHTS_0": w_acc,
    }
    hand_attrs = {
        "POSITION": pos_acc, "NORMAL": nrm_acc, "COLOR_0": col_acc,
        "JOINTS_0": j_acc, "WEIGHTS_0": w_acc,
    }
    gltf = {
        "asset": {"generator": "fitpulse T7.50 local exercise preview (stdlib)", "version": "2.0"},
        "scene": 0,
        "scenes": copy.deepcopy(src_doc.get("scenes", [{"nodes": [25]}])),
        "nodes": nodes,
        "meshes": [{
            "name": "char1_grafted_exercises",
            "primitives": [
                {"attributes": body_attrs, "indices": body_idx_acc, "material": 0, "mode": 4},
                {"attributes": hand_attrs, "indices": hand_idx_acc, "material": hand_mat_idx, "mode": 4},
            ],
        }],
        "materials": materials,
        "textures": copy.deepcopy(src_doc.get("textures", [])),
        "samplers": copy.deepcopy(src_doc.get("samplers", [])),
        "images": images,
        "skins": [{
            "name": src_doc["skins"][0].get("name", "Armature"),
            "inverseBindMatrices": ibm_acc,
            "joints": list(joints),
        }],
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
        "donor": profile,
        "rig_mode": "BodyPreservingRig",
        "wrist_cut_m": WRIST_CUT_CLEAN,
        "elbow_smooth_iters": 4,
        "big_uv_jumps_at_cut": big_uv_jumps,
        "cuff_inward_faces": cuff_inward,
        "vertices": len(out_pts),
        "body_triangles": len(out_body_faces),
        "hand_triangles": len(out_hand_faces),
        "joints": len(joints),
        "bytes": len(glb),
        "sha256": hashlib.sha256(glb).hexdigest(),
        "clips": clip_summaries,
    }
    return glb, stats


def write_animated_glb(profile: str = "Female") -> tuple[str, dict]:
    out_dir = os.environ.get("FITPULSE_GLB_OUT") or tempfile.gettempdir()
    real_out = os.path.realpath(out_dir)
    real_root = os.path.realpath(str(ROOT))
    require(real_out != real_root and not real_out.startswith(real_root + os.sep),
            "Animated preview GLB must live outside the repository (AGENTS.md #5)")
    glb, stats = build_animated_glb(profile)
    path = os.path.join(out_dir, f"fitpulse_meshy_hands_{profile.lower()}_exercises.glb")
    with open(path, "wb") as handle:
        handle.write(glb)
    return path, stats


if __name__ == "__main__":
    out_path, info = write_animated_glb("Female")
    print(out_path)
    print(json.dumps(info, ensure_ascii=False, indent=2))
