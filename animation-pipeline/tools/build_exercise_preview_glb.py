"""T7.45/T7.48/T7.49 local preview builder: grafted Meshy Female (64 joints) + 4 real captured exercises.

IMPORTANT (AGENTS.md #1 and #5):
- Motion comes ONLY from the four authorized Godot 4.7 .scn captures in `assets sport/`
  (001 Squats, 004 Push-ups, 044 Standing Oblique Twists, 016 Half Leg Raises).
  Zero procedural keyframes, zero invented angles, zero IK patches.
- Output GLB is written STRICTLY OUTSIDE the repository (FITPULSE_GLB_OUT or tmpdir)
  and must NEVER be committed to git or uploaded as a public repo asset.
- T7.48 visual polish:
  * Original Meshy body vertices retain authored NORMAL, TANGENT, and TEXCOORD_0 so
    normal maps and smooth upper-arm shading stay intact.
  * Clipped forearm triangles at |x|=0.758 stay in primitive 0 (body texture).
  * Grafted 5-finger hands + seam (primitive 1) receive angular linear RGB vertex colors
    (COLOR_0) sampled from Meshy's actual wrist baseColorTexture (16-bin dorsal/palmar LUT)
    and matched roughnessFactor=0.50.
- T7.49 structural fix (owner screenshot diagnosis):
  * Replaces FieldRig.fit_rest() (which crushed ribcage -44.8 mm, chest -62.9 mm,
    shoulders 413->302 mm, and ballooned hips +21.6 mm) with BodyPreservingRig:
    ALL 24 original Meshy body bone centers and ALL mesh vertices stay untouched
    (0.000000 mm rest diff, ribcage -0.1 mm, shoulder width 414.6 mm, bind closure 6.66e-16).
  * Only the 40 appended finger joint centers (indices >= 24) are anchored rigidly to
    the original wrist centers with capture-fitted finger offsets, preserving 0-intersection
    clean open-palm clearances in 004 Push-ups and 044 Oblique Twists.
  * Wrist seam ring normals are smoothly blended between forearm and donor hand normals
    to soften the shading step at the cuff junction without altering vertex positions.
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
from pathlib import Path

import audit_raw_gltf_skin as raw
from export_glb import CHUNK_BIN, CHUNK_JSON, GLB_MAGIC, align4, face_normals, pack
from exportable_rig import quat_from_matrix
from hand_graft import CUT, ROOT, SHA, Sandbox, require
from hand_review import inv, mul, skin_point
from meshy_fk import FixedRig
from pushup_contact import Capture, origin
from rest_field import FieldRig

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

    used = sorted(model.used)
    remap = {old: new for new, old in enumerate(used)}
    points = [base_rig.points[i] for i in used]

    orig_count = model.original_count
    hand_face_set = set()
    seam_vert_set = set()
    for side in ("Left", "Right"):
        hand_face_set.update(tuple(f) for f in model.sides[side]["graft"])
        hand_face_set.update(tuple(f) for f in model.sides[side]["seam"])
        for f in model.sides[side]["seam"]:
            seam_vert_set.update(f)

    body_faces = []
    hand_faces = []
    for f in model.faces:
        mapped = (remap[f[0]], remap[f[1]], remap[f[2]])
        if tuple(f) in hand_face_set:
            hand_faces.append(mapped)
        else:
            body_faces.append(mapped)

    all_faces = body_faces + hand_faces
    computed_normals = face_normals(points, all_faces)

    prim0_src = model.doc["meshes"][0]["primitives"][0]
    uv_src = raw.read_accessor(model.doc, model.buffer, prim0_src["attributes"]["TEXCOORD_0"])[0]
    nrm_src = raw.read_accessor(model.doc, model.buffer, prim0_src["attributes"]["NORMAL"])[0]
    tan_src = raw.read_accessor(model.doc, model.buffer, prim0_src["attributes"]["TANGENT"])[0]

    wrist_ref = {}
    wrist_center = {}
    for side, sign in (("Left", 1), ("Right", -1)):
        wv = [i for i in range(orig_count)
              if i in model.used and 0.72 <= sign * model.points[i][0] <= CUT and 1.15 <= model.points[i][1] <= 1.55]
        wrist_ref[side] = [(i, model.points[i]) for i in wv]
        cy = sum(model.points[i][1] for i in wv) / len(wv)
        cz = sum(model.points[i][2] for i in wv) / len(wv)
        wrist_center[side] = (cy, cz)

    uvs = []
    normals = []
    tangents = []
    colors = []
    for new_i, old_i in enumerate(used):
        if old_i < orig_count:
            uvs.append(uv_src[old_i])
            normals.append(nrm_src[old_i])
            tangents.append(tan_src[old_i])
            colors.append((1.0, 1.0, 1.0))
        else:
            p_bind = model.points[old_i]
            side = "Left" if p_bind[0] >= 0 else "Right"
            cy, cz = wrist_center[side]
            ang = math.atan2(p_bind[1] - cy, p_bind[2] - cz)
            colors.append(sample_wrist_lut(ang))
            if abs(abs(p_bind[0]) - CUT) < 0.008 or old_i in seam_vert_set:
                best_i = min(wrist_ref[side], key=lambda item: (
                    (item[1][0] - p_bind[0]) ** 2 + (item[1][1] - p_bind[1]) ** 2 + (item[1][2] - p_bind[2]) ** 2
                ))[0]
                uvs.append(uv_src[best_i])
                # Blend seam vertex normals 50/50 with nearest forearm normal to soften cuff shading
                if old_i in seam_vert_set and abs(abs(p_bind[0]) - CUT) >= 0.002:
                    bn = computed_normals[new_i]
                    wn = nrm_src[best_i]
                    normals.append(_unit((bn[0] + wn[0], bn[1] + wn[1], bn[2] + wn[2])))
                else:
                    normals.append(nrm_src[best_i])
                tangents.append(tan_src[best_i])
            else:
                uvs.append((0.0, 0.0))
                normals.append(computed_normals[new_i])
                tangents.append((1.0, 0.0, 0.0, 1.0))

    skin_rows = []
    for i in used:
        row = sorted(base_rig.weights[i].items(), key=lambda pair: -pair[1])[:4]
        total = sum(w for _, w in row)
        j_tuple = tuple(j for j, _ in row) + (0,) * (4 - len(row))
        w_tuple = tuple(w / total for _, w in row) + (0.0,) * (4 - len(row))
        skin_rows.append((j_tuple, w_tuple))

    nodes = copy.deepcopy(model.doc["nodes"])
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

    pos_acc = add_accessor(points, "f", "VEC3", 5126, with_bounds=True)
    nrm_acc = add_accessor(normals, "f", "VEC3", 5126)
    tan_acc = add_accessor(tangents, "f", "VEC4", 5126)
    uv_acc = add_accessor(uvs, "f", "VEC2", 5126)
    col_acc = add_accessor(colors, "f", "VEC3", 5126)
    j_acc = add_accessor([r[0] for r in skin_rows], "B", "VEC4", 5121)
    w_acc = add_accessor([r[1] for r in skin_rows], "f", "VEC4", 5126)
    body_idx_acc = add_accessor([v for f in body_faces for v in f], "I", "SCALAR", 5125, scalar=True)
    hand_idx_acc = add_accessor([v for f in hand_faces for v in f], "I", "SCALAR", 5125, scalar=True)
    ibm_acc = add_accessor(base_rig.ibm, "f", "MAT4", 5126)

    src_doc = model.doc
    src_buf = model.buffer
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
        "asset": {"generator": "fitpulse T7.49 local exercise preview (stdlib)", "version": "2.0"},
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
        "vertices": len(points),
        "body_triangles": len(body_faces),
        "hand_triangles": len(hand_faces),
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
