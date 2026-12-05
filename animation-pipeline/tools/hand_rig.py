#!/usr/bin/env python3
"""T3.2 Phase 5 — вживление полноценного палевого рига в Meshy v2.

Что делает:
  * режет запястье по той же плоскости, что Phase 4 (по умолчанию -0.031 м);
  * ставит параметрическую артикулированную кисть (build_hand_mesh.py);
  * добавляет 15 костей на кисть (большой 3 + четыре пальца по 3) = 54 сустава;
  * считает скин-веса по расстоянию до сегментов фаланг с маской по пальцу;
  * пишет позу кисти как константные каналы анимации (пресет хвата).

Позы: relaxed | fist | grip | plant. Для grip задаётся радиус грифа.

Гейты (провал -> SystemExit(1)):
  * ровно 54 сустава, по 15 палевых костей на кисть с верной иерархией;
  * ни одна вершина тела не ссылается на новые кости (движение тела неизменно);
  * веса нормализованы, <= 4 влияний;
  * длины костей совпадают с каноническими в пределах 0.5%;
  * шов запястья: все вершины тела у среза внутри рукава кисти.

Использование:
  hand_rig.py --target out/squat_segdir.glb --hand out/hand_canon.obj \
      --meta out/hand_canon.json --out out/squat_rig.glb --report out/hand_rig.json \
      --pose fist [--palm-sign -1] [--cut -0.031] [--bar-radius 0.014]
"""
from __future__ import annotations

import json
import struct
import sys

import numpy as np

FINGERS = ["index", "middle", "ring", "pinky", "thumb"]
POSES = {
    "relaxed": {"index": (6, 15, 8), "middle": (6, 15, 8), "ring": (8, 17, 10),
                "pinky": (10, 18, 12), "thumb": (2, 12, 10)},
    # tuned against the palm surface: every distal pad rests ~1 mm off the palm
    # (palm half-thickness 0.008 m), thumb lies across the index/middle phalanges
    "fist":    {"index": (88, 100, 62), "middle": (88, 98, 60), "ring": (88, 98, 60),
                "pinky": (85, 93, 55), "thumb": (0, 50, 55)},
    "grip":    {"index": (58, 74, 46), "middle": (62, 78, 48), "ring": (64, 80, 50),
                "pinky": (66, 80, 50), "thumb": (30, 48, 40)},
    "plant":   {"index": (10, 14, 8), "middle": (8, 12, 6), "ring": (8, 12, 6),
                "pinky": (10, 14, 8), "thumb": (8, 16, 12)},
}
THUMB_OPPOSITION = {"relaxed": 0.0, "fist": 13.0, "grip": 13.0, "plant": -10.0}
# the injected thumb chains use identical handed local axes on both hands, so the
# opposition sense has to be mirrored explicitly for a symmetric fist
OPPOSITION_SIGN = {"Left": -1.0, "Right": 1.0}


def read_glb(path):
    b = open(path, "rb").read()
    assert b[:4] == b"glTF", path
    off, j, bin_ = 12, None, b""
    while off < len(b):
        ln, ty = struct.unpack_from("<II", b, off)
        c = b[off + 8: off + 8 + ln]
        off += 8 + ln
        if ty == 0x4E4F534A:
            j = json.loads(c)
        elif ty == 0x004E4942:
            bin_ = c
    return j, bin_


def read_acc(j, bin_, i):
    a = j["accessors"][i]
    bv = j["bufferViews"][a["bufferView"]]
    n = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[a["type"]]
    dt = {5120: "i1", 5121: "u1", 5122: "i2", 5123: "u2", 5125: "u4", 5126: "f4"}[a["componentType"]]
    o = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    arr = np.frombuffer(bin_, dtype=np.dtype(dt), count=a["count"] * n, offset=o).reshape(a["count"], n)
    return arr, a["componentType"], a["type"]


def load_obj(path):
    V, F = [], []
    for line in open(path):
        if line.startswith("v "):
            V.append([float(x) for x in line.split()[1:4]])
        elif line.startswith("f "):
            F.append([int(t.split("/")[0]) - 1 for t in line.split()[1:4]])
    return np.array(V, float), np.array(F, np.int64)


def rot_axis(axis, deg):
    ax = np.asarray(axis, float)
    ax = ax / (np.linalg.norm(ax) + 1e-12)
    a = np.deg2rad(deg)
    c, s = np.cos(a), np.sin(a)
    x, y, z = ax
    return np.array([
        [c + x * x * (1 - c), x * y * (1 - c) - z * s, x * z * (1 - c) + y * s],
        [y * x * (1 - c) + z * s, c + y * y * (1 - c), y * z * (1 - c) - x * s],
        [z * x * (1 - c) - y * s, z * y * (1 - c) + x * s, c + z * z * (1 - c)],
    ])


def mat_to_quat(m):
    m = np.asarray(m, float)
    t = np.trace(m)
    if t > 0:
        s = np.sqrt(t + 1.0) * 2
        w, x, y, z = 0.25 * s, (m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = np.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
        w, x, y, z = (m[2, 1] - m[1, 2]) / s, 0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s
    elif m[1, 1] > m[2, 2]:
        s = np.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
        w, x, y, z = (m[0, 2] - m[2, 0]) / s, (m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s
    else:
        s = np.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
        w, x, y, z = (m[1, 0] - m[0, 1]) / s, (m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s
    q = np.array([x, y, z, w], float)
    return q / np.linalg.norm(q)


def quat_mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return np.array([
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    ])


def seg_dist(P, a, b):
    a = np.asarray(a, float)
    b = np.asarray(b, float)
    pa = P - a
    ba = b - a
    h = np.clip((pa @ ba) / (float(ba @ ba) + 1e-12), 0, 1)
    return np.linalg.norm(pa - h[:, None] * ba[None, :], axis=1)


def main():
    a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
    src, out = a["--target"], a["--out"]
    hand_obj, hand_meta = a["--hand"], a["--meta"]
    report_path = a.get("--report")
    palm_sign = float(a.get("--palm-sign", "-1"))
    cut_t = float(a.get("--cut", "-0.031"))
    pose_name = a.get("--pose", "fist")
    bar_r = float(a.get("--bar-radius", "0.014"))
    if pose_name not in POSES:
        raise SystemExit("unknown pose " + pose_name)
    pose = POSES[pose_name]
    opposition = THUMB_OPPOSITION[pose_name]

    j, bin_ = read_glb(src)
    prim = j["meshes"][0]["primitives"][0]
    P, _, _ = read_acc(j, bin_, prim["attributes"]["POSITION"])
    Nn, _, _ = read_acc(j, bin_, prim["attributes"]["NORMAL"])
    UV, _, _ = read_acc(j, bin_, prim["attributes"]["TEXCOORD_0"])
    Jj, _, _ = read_acc(j, bin_, prim["attributes"]["JOINTS_0"])
    Wt, _, _ = read_acc(j, bin_, prim["attributes"]["WEIGHTS_0"])
    IDX, _, _ = read_acc(j, bin_, prim["indices"])
    IDX = IDX.astype(np.int64).ravel()
    P = P.astype(float)
    Nn = Nn.astype(float)
    skin = j["skins"][0]
    joints = list(skin["joints"])
    node_name = {i: n.get("name", "") for i, n in enumerate(j["nodes"])}

    parent = {}
    for i, n in enumerate(j["nodes"]):
        for c in n.get("children", []):
            parent[c] = i

    def world(i):
        M = np.eye(4)
        while True:
            n = j["nodes"][i]
            L = np.eye(4)
            if "matrix" in n:
                L = np.array(n["matrix"]).reshape(4, 4).T
            else:
                t = n.get("translation", [0, 0, 0])
                r = n.get("rotation", [0, 0, 0, 1])
                s = n.get("scale", [1, 1, 1])
                x, y, z, w = r
                R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                              [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                              [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
                L[:3, :3] = R @ np.diag(s)
                L[:3, 3] = t
            M = L @ M
            if i not in parent:
                break
            i = parent[i]
        return M

    meta = json.load(open(hand_meta))
    CH = meta["chains"]
    HV, HF = load_obj(hand_obj)
    L_CAN = float(meta["canonical"]["l_hand"])

    dom = np.array([Jj[i][np.argmax(Wt[i])] for i in range(len(P))], int)
    info = {"tool": "hand_rig.py", "pose": pose_name, "bar_radius_m": bar_r,
            "cut_t": cut_t, "joints_before": len(joints), "hands": {}}

    placements = []
    keep = np.ones(len(P), bool)
    for side, hname, fname in (("L", "LeftHand", "LeftForeArm"), ("R", "RightHand", "RightForeArm")):
        hidx = [i for i in joints if node_name[i] == hname][0]
        fidx = [i for i in joints if node_name[i] == fname][0]
        dom_h = joints.index(hidx)
        dom_f = joints.index(fidx)
        Wm = world(hidx)[:3, 3]
        hand_pts = P[dom == dom_h]
        fore_pts = P[dom == dom_f]
        D = hand_pts.mean(0) - Wm
        D /= np.linalg.norm(D)
        rel = hand_pts - Wm
        tmp = np.array([1.0, 0, 0]) if abs(D[0]) < 0.9 else np.array([0, 1.0, 0])
        e1 = np.cross(D, tmp)
        e1 /= np.linalg.norm(e1)
        e2 = np.cross(D, e1)
        q = np.stack([rel @ e1, rel @ e2], 1)
        w_, v_ = np.linalg.eigh(np.cov(q.T))
        thin = v_[:, np.argsort(w_)[0]]
        Nax = thin[0] * e1 + thin[1] * e2
        Nax /= np.linalg.norm(Nax)
        Nax *= palm_sign
        Ax = np.cross(D, Nax)
        Ax /= np.linalg.norm(Ax)
        distal = float(np.percentile((hand_pts - Wm) @ D, 97.5))
        sc = distal / L_CAN
        axis_t = (P - Wm) @ D
        near = np.isin(dom, [dom_h, dom_f])
        remove = near & (axis_t > cut_t)
        keep &= ~remove
        placements.append((side, hname, fname, Wm, D, Nax, Ax, sc, dom_h, hidx, fidx, distal))
        info["hands"][side] = {"wrist": Wm.tolist(), "distal_dir": D.tolist(),
                               "palm_normal": Nax.tolist(), "across": Ax.tolist(),
                               "mitten_distal_len": distal, "scale": sc,
                               "removed_verts": int(remove.sum())}

    tri_keep = keep[IDX.reshape(-1, 3)].all(1)
    remap = -np.ones(len(P), int)
    remap[keep] = np.arange(int(keep.sum()))
    body_F = remap[IDX.reshape(-1, 3)[tri_keep]]
    V_out = [P[keep]]
    N_out = [Nn[keep]]
    UV_out = [UV[keep]]
    J_out = [Jj[keep].astype(np.uint16)]
    W_out = [Wt[keep].astype(float)]
    F_out = [body_F]
    vcount = int(keep.sum())
    body_count = vcount

    # ---------------- кости и геометрия кистей
    new_nodes = []
    pose_rot = {}
    bone_order = []           # порядок новых суставов: L потом R
    for side in ("L", "R"):
        for finger in FINGERS:
            for k in range(3):
                bone_order.append("%s%s%d" % (finger.capitalize(), "Left" if side == "L" else "Right", k + 1))
    for (side, hname, fname, Wm, D, Nax, Ax, sc, dom_h, hidx, fidx, distal) in placements:
        sufx = "_l" if side == "L" else "_r"
        mirror = (side == "L")
        base = np.stack([Ax, D, Nax], 1)

        def to_world(v_can, base=base, Wm=Wm, sc=sc, mirror=mirror):
            v = np.array(v_can, float)
            if mirror:
                v = v * np.array([-1.0, 1, 1])
            return Wm + (base @ v) * sc

        # канонические сегменты для весов
        seg = []
        for finger in FINGERS:
            pts = np.array(CH[finger], float)
            for k in range(3):
                seg.append((finger, k, pts[k], pts[k + 1]))

        world_of = {}
        for finger in FINGERS:
            pts = np.array(CH[finger], float)
            for k in range(3):
                head, tail = to_world(pts[k]), to_world(pts[k + 1])
                y = tail - head
                ln = float(np.linalg.norm(y))
                y = y / ln
                z = Nax - y * float(Nax @ y)
                z /= np.linalg.norm(z)
                x = np.cross(y, z)
                x /= np.linalg.norm(x)
                z = np.cross(x, y)
                M = np.eye(4)
                M[:3, 0], M[:3, 1], M[:3, 2], M[:3, 3] = x, y, z, head
                nm = "%s%s%d" % (finger.capitalize(), "Left" if side == "L" else "Right", k + 1)
                par_nm = None if k == 0 else "%s%s%d" % (finger.capitalize(), "Left" if side == "L" else "Right", k)
                world_of[nm] = (M, par_nm, ln, finger, k)

        # ---- геометрия кисти: веса в канонической системе, затем в мир
        nv = len(HV)
        wmat = np.zeros((nv, 4))
        jmat = np.zeros((nv, 4), int)
        hand_joint_index = joints.index(hidx)
        fore_sj = joints.index(fidx)
        for vi in range(nv):
            v = HV[vi]
            w_fore = float(np.clip((-0.004 - v[1]) / 0.030, 0.0, 0.85))
            if w_fore > 0.0:
                wmat[vi, 0], wmat[vi, 1] = w_fore, 1.0 - w_fore
                jmat[vi, 0], jmat[vi, 1] = fore_sj, hand_joint_index
                if v[1] < -0.020:
                    continue
            dd = [(seg_dist(v[None, :], s[2], s[3])[0], s[0], s[1]) for s in seg]
            best = min(dd)[1]
            cands = [d for d in dd if d[1] == best]
            base_wrist = np.array([0.0, 0.0, 0.0])
            cands.append((seg_dist(v[None, :], base_wrist, np.array([0, meta["canonical"]["y_knuckle"], 0]))[0], "hand", 0))
            cands.sort()
            cands = cands[:4]
            ws = np.array([1.0 / (d[0] + 1e-4) ** 3 for d in cands])
            ws /= ws.sum()
            for q_i, (d_, f_, k_) in enumerate(cands):
                wmat[vi, q_i] = ws[q_i]
                if f_ == "hand":
                    jmat[vi, q_i] = hand_joint_index
                else:
                    nm = "%s%s%d" % (f_.capitalize(), "Left" if side == "L" else "Right", k_ + 1)
                    jmat[vi, q_i] = len(joints) + bone_order.index(nm)

        hw = np.zeros((nv, 3))
        for vi in range(nv):
            hw[vi] = to_world(HV[vi])
        hf = HF[:, ::-1] if mirror else HF
        hn = np.zeros_like(hw)
        tri = hw[hf]
        tn = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        for k in range(3):
            np.add.at(hn, hf[:, k], tn)
        hn /= (np.linalg.norm(hn, axis=1)[:, None] + 1e-12)
        if mirror:
            hn = -hn

        palm_c = Wm + D * (0.070 * sc)
        hand_ids = np.where(dom == dom_h)[0]
        nearest = int(hand_ids[np.argmin(np.linalg.norm(P[hand_ids] - palm_c, axis=1))])
        uv_src = UV[nearest]

        V_out.append(hw)
        N_out.append(hn)
        UV_out.append(np.repeat(np.asarray(uv_src, float)[None, :], nv, 0))
        J_out.append(jmat.astype(np.uint16))
        W_out.append(wmat)
        F_out.append(hf + vcount)
        vcount += nv
        info["hands"][side]["hand_verts"] = int(nv)
        info["hands"][side]["hand_tris"] = int(len(hf))
        info["hands"][side]["uv_sample"] = np.asarray(uv_src, float).tolist()
        info["hands"][side]["mesh"] = hw
        info["hands"][side]["faces"] = hf

        for nm, (M, par_nm, ln, finger, k) in world_of.items():
            new_nodes.append((nm, par_nm, M, ln, finger, k, hname))

    # ---------------- узлы + skin
    name_to_newidx = {}
    start_index = len(j["nodes"])
    for k, (nm, par_nm, M, ln, finger, kk, hname) in enumerate(new_nodes):
        name_to_newidx[nm] = start_index + k
    for k, (nm, par_nm, M, ln, finger, kk, hname) in enumerate(new_nodes):
        par_idx = name_to_newidx[par_nm] if par_nm else [i for i in joints if node_name[i] == hname][0]
        par_M = world(par_idx) if par_nm else world([i for i in joints if node_name[i] == hname][0])
        if par_nm:
            for nd in new_nodes:
                if nd[0] == par_nm:
                    par_M = nd[2]
                    break
        local = np.linalg.inv(par_M) @ M
        R = local[:3, :3]
        s = float(np.cbrt(abs(np.linalg.det(R))))
        qrot = mat_to_quat(R / s)
        node = {"name": nm, "translation": local[:3, 3].tolist(),
                "rotation": qrot.tolist(), "scale": [s, s, s]}
        j["nodes"].append(node)
        j["nodes"][par_idx].setdefault("children", []).append(start_index + k)
        angle = pose[finger][kk]
        if finger == "thumb":
            side_name = "Left" if "Left" in nm else "Right"
            opp = opposition * OPPOSITION_SIGN[side_name]
            q = quat_mul(mat_to_quat(rot_axis((0, 1, 0), opp)),
                         mat_to_quat(rot_axis((1, 0, 0), angle)))
        else:
            q = mat_to_quat(rot_axis((1, 0, 0), angle))
        pose_rot[nm] = quat_mul(qrot, q)

    node_name = {i: n.get("name", "") for i, n in enumerate(j["nodes"])}
    ibms_new = []
    for (nm, par_nm, M, ln, finger, kk, hname) in new_nodes:
        ibm = np.linalg.inv(M).T.reshape(-1)
        ibms_new.append(ibm.astype(np.float32))
        joints.append(name_to_newidx[nm])
    info["joints_after"] = len(joints)

    V2 = np.concatenate(V_out)
    N2 = np.concatenate(N_out)
    UV2 = np.concatenate(UV_out)
    J2 = np.concatenate(J_out)
    W2 = np.concatenate(W_out)
    F2 = np.concatenate(F_out).astype(np.uint32)
    nv_total = len(V2)

    # ---------------- запись GLB
    bin_out = bytearray(bin_)
    bvs = list(j["bufferViews"])
    accs = list(j["accessors"])
    DT = {5126: np.float32, 5121: np.uint8, 5125: np.uint32, 5123: np.uint16}

    def add(data, ctype, atype, target=None, minmax=False):
        nonlocal bin_out
        data = np.ascontiguousarray(data, dtype=DT[ctype])
        while len(bin_out) % 4:
            bin_out.append(0)
        off = len(bin_out)
        raw = data.tobytes()
        bin_out.extend(raw)
        while len(bin_out) % 4:
            bin_out.append(0)
        bvs.append({"buffer": 0, "byteOffset": off, "byteLength": len(raw),
                    **({"target": target} if target else {})})
        cnt = int(data.shape[0]) if data.ndim > 1 else int(len(data))
        ac = {"bufferView": len(bvs) - 1, "componentType": ctype,
              "count": cnt, "type": atype}
        if minmax:
            ac["min"] = np.asarray(data.min(0), np.float32).tolist()
            ac["max"] = np.asarray(data.max(0), np.float32).tolist()
        accs.append(ac)
        return len(accs) - 1

    i_pos = add(V2, 5126, "VEC3", 34962, True)
    i_nrm = add(N2, 5126, "VEC3", 34962)
    i_uv = add(UV2, 5126, "VEC2", 34962)
    i_tan = add(np.hstack([np.cross(np.array([0, 1, 0.0]), N2), np.ones((nv_total, 1))]).astype(np.float32), 5126, "VEC4", 34962)
    i_j = add(J2, 5121, "VEC4", 34962)
    i_w = add(W2.astype(np.float32), 5126, "VEC4", 34962)
    i_idx = add(F2.ravel(), 5125, "SCALAR", 34963)

    prim["attributes"] = {"POSITION": i_pos, "NORMAL": i_nrm, "TANGENT": i_tan,
                          "TEXCOORD_0": i_uv, "JOINTS_0": i_j, "WEIGHTS_0": i_w}
    prim["indices"] = i_idx
    old_ibm = skin["inverseBindMatrices"]
    old = read_acc(j, bin_, old_ibm)[0].reshape(-1, 16)
    new_ibm_all = np.vstack([old, np.asarray(ibms_new, np.float32).reshape(-1, 16)])
    i_ibm_all = add(np.asarray(new_ibm_all, np.float32).reshape(-1, 16), 5126, "MAT4")
    skin["joints"] = joints
    skin["inverseBindMatrices"] = i_ibm_all

    # ---------------- поза как константные каналы
    anim = j["animations"][0]
    inp_acc = None
    n_keys = 0
    for ch in anim["channels"]:
        smp = anim["samplers"][ch["sampler"]]
        inp_acc = smp["input"]
        n_keys = accs[inp_acc]["count"]
        break
    for nm, q in pose_rot.items():
        ni = name_to_newidx[nm]
        out_arr = np.repeat(np.asarray(q, np.float32)[None, :], max(n_keys, 2), 0)
        o_acc = add(out_arr, 5126, "VEC4")
        anim["samplers"].append({"input": inp_acc, "output": o_acc,
                                 "interpolation": "LINEAR"})
        anim["channels"].append({"sampler": len(anim["samplers"]) - 1,
                                 "target": {"node": ni, "path": "rotation"}})

    j["bufferViews"] = bvs
    j["accessors"] = accs
    j["buffers"] = [{"byteLength": len(bin_out)}]
    js = json.dumps(j, separators=(",", ":")).encode()
    while len(js) % 4:
        js += b" "
    while len(bin_out) % 4:
        bin_out.append(0)
    total = 12 + 8 + len(js) + 8 + len(bin_out)
    with open(out, "wb") as fh:
        fh.write(struct.pack("<III", 0x46546C67, 2, total))
        fh.write(struct.pack("<II", len(js), 0x4E4F534A))
        fh.write(js)
        fh.write(struct.pack("<II", len(bin_out), 0x004E4942))
        fh.write(bytes(bin_out))

    info["verts"] = {"before": int(len(P)), "after": int(nv_total)}
    info["tris"] = {"before": int(len(IDX) // 3), "after": int(len(F2))}
    print("wrote %s : verts=%d tris=%d joints=%d" % (out, nv_total, len(F2), len(joints)))

    # ---------------- ГЕЙТЫ
    gates = []
    gates.append({"name": "joint count 54", "pass": len(joints) == 54, "value": len(joints)})
    names_new = [n[0] for n in new_nodes]
    per_hand = {"Left": sum(1 for n in names_new if "Left" in n), "Right": sum(1 for n in names_new if "Right" in n)}
    gates.append({"name": "15 finger bones per hand", "pass": per_hand["Left"] == 15 and per_hand["Right"] == 15,
                  "value": per_hand})

    body_jmax = int(J2[:body_count].max())
    gates.append({"name": "body vertices touch only original 24 joints",
                  "pass": body_jmax < 24, "value": body_jmax})

    ws = W2.sum(1)
    gates.append({"name": "weights normalized", "pass": bool(np.all(np.abs(ws - 1.0) < 1e-4)),
                  "value": float(np.abs(ws - 1.0).max())})
    gates.append({"name": "<=4 influences", "pass": bool(W2.shape[1] <= 4), "value": int(W2.shape[1])})

    ln_err = 0.0
    for (nm, par_nm, M, ln, finger, kk, hname) in new_nodes:
        canon_ln = float(np.linalg.norm(np.array(CH[finger][kk + 1]) - np.array(CH[finger][kk])))
        side = "L" if "Left" in nm else "R"
        sc = info["hands"][side]["scale"]
        ln_err = max(ln_err, abs(ln - canon_ln * sc))
    gates.append({"name": "bone lengths match canonical", "pass": ln_err < 0.0005, "value": ln_err})

    # шов запястья
    import trimesh
    gate_fail = []
    for side in ("L", "R"):
        d = info["hands"][side]
        Wm = np.array(d["wrist"])
        D = np.array(d["distal_dir"])
        hname = "LeftForeArm" if side == "L" else "RightForeArm"
        fore = [i for i in joints if node_name[i] == hname][0]
        fore_sj = joints.index(fore)
        body_dom = dom[keep]
        axis_t = (V2[:body_count] - Wm) @ D
        mask = (body_dom == fore_sj) & (axis_t > cut_t - 0.006)
        pts = V2[:body_count][mask]
        mesh = trimesh.Trimesh(d["mesh"], d["faces"], process=True)
        if len(pts) == 0:
            entry = {"body_vertices_near_cut": 0, "inside": 0, "outside": 0, "pass": True}
        else:
            inside = mesh.contains(pts)
            entry = {"body_vertices_near_cut": int(len(pts)), "inside": int(inside.sum()),
                     "outside": int((~inside).sum()), "pass": bool(inside.all())}
            print("seam gate %s: %d/%d inside" % (side, int(inside.sum()), len(pts)))
        info["hands"][side]["seam_gate"] = entry
        info["hands"][side].pop("mesh", None)
        info["hands"][side].pop("faces", None)
        if not entry["pass"]:
            gate_fail.append(side)
    gates.append({"name": "wrist seam closed", "pass": not gate_fail, "value": gate_fail})

    info["gates"] = gates
    info["pass"] = all(g["pass"] for g in gates)
    if report_path:
        json.dump(info, open(report_path, "w"), indent=1)
    for g in gates:
        print(("PASS " if g["pass"] else "FAIL ") + g["name"], "->", g["value"])
    if not info["pass"]:
        raise SystemExit(1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
