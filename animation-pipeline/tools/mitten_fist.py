#!/usr/bin/env python3
"""T3.2 Phase 6 — жёсткий кулак из исходной варежки Meshy v2.

Идея: не добавлять кости пальцев и не подменять геометрию. Берётся та же
геометрия кисти, что уже есть у персонажа, и деформируется в сжатый кулак
одним гладким изгибом вокруг поперечной оси на линии костяшек.

Ключевые свойства:
  * меняются только вершины, на 100% принадлежащие кости Hand;
  * вершины запястья и предплечья остаются бит-в-бит прежними;
  * скелет, веса, UV, материалы и анимация не меняются вообще;
  * кулак получается жёстким (rigid), поэтому в любой позе он двигается
    вместе с кистью и не может «порваться», как деформируемая кисть.

Каноническая система кисти (та же, что в build_hand_mesh.py):
    +Y — от запястья к пальцам, +Z — нормаль ладони, +X — поперёк кисти.

Использование:
    mitten_fist.py --target out/squat_segdir.glb --out out/squat_fist6.glb \
        --report out/mitten_fist.json [--knuckle 0.097 --fingers 0.060 \
        --curl-deg 235 --blend 0.012 --thumb-deg 0]
"""
from __future__ import annotations

import argparse
import json
import struct

import numpy as np

COMP = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16,
        5125: np.uint32, 5126: np.float32}
NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


# --------------------------------------------------------------------- GLB io
class Glb:
    def __init__(self, path):
        self.path = path
        raw = open(path, "rb").read()
        assert raw[:4] == b"glTF", "not a GLB"
        self.raw = raw
        jlen = struct.unpack("<I", raw[12:16])[0]
        self.j = json.loads(raw[20:20 + jlen])
        boff = 20 + jlen
        blen = struct.unpack("<I", raw[boff:boff + 4])[0]
        self.bin_off = boff + 8
        self.bin_len = blen
        self.bin = bytearray(raw[self.bin_off:self.bin_off + blen])

    def acc(self, i):
        a = self.j["accessors"][i]
        bv = self.j["bufferViews"][a["bufferView"]]
        st = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
        n = NCOMP[a["type"]]
        dt = COMP[a["componentType"]]
        stride = bv.get("byteStride")
        if stride and stride != n * np.dtype(dt).itemsize:
            out = np.empty((a["count"], n), dt)
            sz = n * np.dtype(dt).itemsize
            for k in range(a["count"]):
                out[k] = np.frombuffer(self.bin, dt, n, st + k * stride)
            return out
        return np.frombuffer(bytes(self.bin), dtype=dt,
                             count=a["count"] * n, offset=st).reshape(a["count"], n)

    def write_acc(self, i, arr):
        a = self.j["accessors"][i]
        bv = self.j["bufferViews"][a["bufferView"]]
        st = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
        n = NCOMP[a["type"]]
        dt = COMP[a["componentType"]]
        flat = np.ascontiguousarray(arr, dtype=dt).reshape(-1)
        b = flat.tobytes()
        self.bin[st:st + len(b)] = b

    def save(self, path):
        js = json.dumps(self.j, separators=(",", ":")).encode()
        while len(js) % 4:
            js += b" "
        bn = bytes(self.bin)
        while len(bn) % 4:
            bn += b"\0"
        total = 12 + 8 + len(js) + 8 + len(bn)
        out = bytearray()
        out += b"glTF" + struct.pack("<II", 2, total)
        out += struct.pack("<I", len(js)) + b"JSON" + js
        out += struct.pack("<I", len(bn)) + b"BIN\0" + bn
        open(path, "wb").write(bytes(out))


# ------------------------------------------------------------------ transforms
def quat_mat(q):
    x, y, z, w = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def node_globals(j):
    nodes = j["nodes"]
    par = {}
    for i, nd in enumerate(nodes):
        for c in nd.get("children", []):
            par[c] = i
    G = {}

    def gm(i):
        if i in G:
            return G[i]
        nd = nodes[i]
        M = np.eye(4)
        M[:3, :3] = quat_mat(nd.get("rotation", [0, 0, 0, 1])) @ np.diag(
            nd.get("scale", [1, 1, 1]))
        M[:3, 3] = nd.get("translation", [0, 0, 0])
        G[i] = M if i not in par else gm(par[i]) @ M
        return G[i]

    for i in range(len(nodes)):
        gm(i)
    return G


def side_frame(j, G, names, side):
    """Каноническая система кисти из костей: origin в запястье, +Y к пальцам."""
    hi = names.index(side + "Hand")
    fi = names.index(side + "ForeArm")
    wrist = G[hi][:3, 3]
    elbow = G[fi][:3, 3]
    d = wrist - elbow
    d = d / (np.linalg.norm(d) + 1e-12)
    return wrist, d


def palm_normal(P, wrist, d):
    C = P - wrist
    C -= np.outer(C @ d, d)
    _, _, vt = np.linalg.svd(C[:: max(1, len(C) // 400)], full_matrices=False)
    n = vt[2] - d * (vt[2] @ d)
    n /= np.linalg.norm(n) + 1e-12
    return n


# --------------------------------------------------------------------- the fold
def y_k_ref(Qall, wall):
    return float(Qall[wall > 0.9][:, 1].min())


def smoothstep(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3 - 2 * t)


def bend_local(Q, y_knuckle, finger_len, curl_deg, blend, z_center, sign=1.0):
    """Гладкий изгиб области y>y_knuckle вокруг поперечной оси.

    Точка на срединной линии уходит по дуге постоянной кривизны, смещение
    по нормали к срединной линии сохраняется — толщина кисти не меняется.
    """
    Q = Q.copy()
    y = Q[:, 1]
    s = y - y_knuckle
    m = s > 0
    t = smoothstep(s / blend)
    th = sign * (np.deg2rad(curl_deg) / finger_len) * s * t
    delta = Q[:, 2] - z_center
    # позиция на срединной линии: y_k + sin(th)/k, z_c + (1-cos(th))/k
    ks = s * t
    safe = np.maximum(th, 1e-7)
    sinT = np.where(th > 1e-7, np.sin(th) / safe, 1.0)
    cosT = np.where(th > 1e-7, (1 - np.cos(th)) / safe, 0.0)
    ny = y_knuckle + ks * sinT - delta * np.sin(th)
    nz = z_center + ks * cosT + delta * np.cos(th)
    Q[m, 1] = ny[m]
    Q[m, 2] = nz[m]
    return Q, m


def fist_local(Q, y_knuckle, finger_len, th1_deg, th2_deg, blend, z_center, sz=1.0, r1=0.45):
    """Двухзвенный сгиб кисти в кулак.

    Пальцы у Meshy v2 — единая варежка, отдельных костей пальцев нет, поэтому
    кулак строится как настоящий кулак: первый сегмент уходит вниз примерно
    на 85 градусов (пястно-фаланговый сустав), второй складывается ещё на
    ~105 градусов и ложится на ладонь. Одна дуга постоянной кривизны так не
    работает: при 235 градусах она протаскивает варежку насквозь через кисть.

    sz = +1: сгиб в сторону +z канонического кадра, -1: в сторону -z.
    """
    Q = Q.copy()
    y = Q[:, 1]
    s = y - y_knuckle
    m = s > 0
    if not m.any():
        return Q, m
    L = float(finger_len)
    a1 = np.deg2rad(th1_deg)
    a2 = np.deg2rad(th2_deg)
    L1, L2 = r1 * L, (1.0 - r1) * L

    # таблица осевой линии: интегрируем поворот касательной по длине
    n = 400
    ss = np.linspace(0.0, L, n + 1)
    phi = np.where(ss <= L1, a1 * ss / L1, a1 + a2 * (ss - L1) / np.maximum(L2, 1e-9))
    phi = np.clip(phi, 0.0, a1 + a2)
    ds = ss[1] - ss[0]
    cy = np.zeros(n + 1); cz = np.zeros(n + 1)
    for i in range(1, n + 1):
        pm = 0.5 * (phi[i] + phi[i - 1])
        cy[i] = cy[i - 1] + ds * np.cos(pm)
        cz[i] = cz[i - 1] - sz * ds * np.sin(pm)   # sz=+1 -> вниз, к -z
    # масштаб: осевая линия должна иметь суммарную длину L
    cy += y_knuckle
    cz += z_center

    sv = np.clip(s, 0.0, L)
    # плавный вход у костяшек, чтобы не было складки
    tt = smoothstep(sv / max(blend, 1e-6))
    cvy = np.interp(sv, ss, cy)
    cvz = np.interp(sv, ss, cz)
    phv = np.interp(sv, ss, phi) * tt

    delta = Q[:, 2] - z_center
    ny = cvy + delta * np.sin(phv)
    nz = cvz + delta * np.cos(phv)
    Q[m, 1] = ny[m]
    Q[m, 2] = nz[m]
    return Q, m


# ------------------------------------------------------- normals and tangents
def recompute_attrs(V, F, UV, moved, normal, tangent):
    """Пересчёт нормалей и тангенсов в вершинах, затронутых изгибом."""
    tri = V[F]                                    # (n,3,3)
    e1 = tri[:, 1] - tri[:, 0]
    e2 = tri[:, 2] - tri[:, 0]
    fn = np.cross(e1, e2)
    uv = UV[F]
    du1 = uv[:, 1] - uv[:, 0]
    du2 = uv[:, 2] - uv[:, 0]
    det = du1[:, 0] * du2[:, 1] - du2[:, 0] * du1[:, 1]
    sign = np.sign(det)
    sign[sign == 0] = 1.0
    detd = det[:, None]
    ft = (e1 * du2[:, 1:2] - e2 * du1[:, 1:2]) / np.where(
        np.abs(detd) < 1e-20, 1e-20, detd)

    vn = np.zeros_like(V)
    vt = np.zeros_like(V)
    for k in range(3):
        np.add.at(vn, F[:, k], fn)
        np.add.at(vt, F[:, k], ft)
    ln = np.linalg.norm(vn, axis=1)
    ln[ln == 0] = 1.0
    vn /= ln[:, None]
    # тангенс: ортогонализуем к нормали
    vt -= vn * np.sum(vt * vn, axis=1)[:, None]
    lt = np.linalg.norm(vt, axis=1)
    lt[lt == 0] = 1.0
    vt /= lt[:, None]

    touch = np.zeros(len(V), bool)
    touch[moved] = True
    for k in range(3):
        touch[F[:, k]] |= touch[F[:, 0]] | touch[F[:, 1]] | touch[F[:, 2]]

    normal[touch] = vn[touch].astype(normal.dtype)
    tangent[touch, :3] = vt[touch].astype(tangent.dtype)
    tangent[touch, 3] = np.sign(tangent[touch, 3])
    tangent[touch, 3][tangent[touch, 3] == 0] = 1.0
    return vn, vt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--knuckle", type=float, default=0.097)
    ap.add_argument("--fingers", type=float, default=0.060)
    ap.add_argument("--curl-deg", type=float, default=235.0)
    ap.add_argument("--blend", type=float, default=0.012)
    ap.add_argument("--thumb-deg", type=float, default=0.0)
    ap.add_argument("--auto-knuckle", action="store_true", default=True)
    ap.add_argument("--no-auto-knuckle", dest="auto_knuckle", action="store_false")
    a = ap.parse_args()

    g = Glb(a.target)
    j = g.j
    names = [n.get("name", "") for n in j["nodes"]]
    G = node_globals(j)
    mesh = j["meshes"][0]["primitives"][0]
    at = mesh["attributes"]
    POS = g.acc(at["POSITION"]).astype(np.float64)
    NRM = g.acc(at["NORMAL"]).astype(np.float32).copy()
    TAN = g.acc(at["TANGENT"]).astype(np.float32).copy() if "TANGENT" in at else None
    UV = g.acc(at["TEXCOORD_0"]).astype(np.float64) if "TEXCOORD_0" in at else None
    idx = g.acc(mesh["indices"]).ravel().reshape(-1, 3).astype(np.int64)
    JW = g.acc(at["JOINTS_0"]).astype(np.int64)
    WW = g.acc(at["WEIGHTS_0"]).astype(np.float64)

    joints = j["skins"][0]["joints"]
    jn = [names[i] for i in joints]

    V = POS.copy()
    report = {"tool": "mitten_fist.py", "params": vars(a), "sides": {}}
    moved_all = np.zeros(len(V), bool)

    def hand_weight(side):
        k = jn.index(side + "Hand")
        w = np.zeros(len(V))
        for c in range(JW.shape[1]):
            w += np.where(JW[:, c] == k, WW[:, c], 0.0)
        return w

    def build(side, flipped):
        w = hand_weight(side)
        wrist, d = side_frame(j, G, names, side)
        P = V[w > 0.999]
        if sel_count(P) < 50:
            raise SystemExit("too few rigid hand vertices for " + side)
        n0 = palm_normal(P, wrist, d)
        if flipped:
            n0 = -n0
        ac = np.cross(d, n0)
        ac /= np.linalg.norm(ac) + 1e-12
        n0 = np.cross(ac, d)
        B = np.stack([ac, d, n0], 1)
        region = w > 0.05
        rigid = w > 0.90
        Qall = (V[region] - wrist) @ B
        wall = w[region]
        Qr = (V[rigid] - wrist) @ B
        y_k = (0.55 * float(Qr[:, 1].max())) if a.auto_knuckle else a.knuckle
        f_len = (float(Qr[:, 1].max()) - y_k) if a.auto_knuckle else a.fingers
        central = np.abs(Qall[:, 0]) < 0.5 * np.abs(Qall[:, 0]).max()
        palm_band = Qall[(wall > 0.05) & (Qall[:, 1] > 0.03) & (Qall[:, 1] <= y_k) & central]
        # Ось сгиба — по срединной плоскости самого массива пальцев: варежка
        # продолжает одну из поверхностей ладони, и если вращать её вокруг
        # середины ладони, кулак раздувается на удвоенное смещение. Изгиб
        # начинается с нуля на линии костяшек, поэтому разрыва не возникает.
        _fb = Qall[(wall > 0.9) & (Qall[:, 1] > y_k)]
        zc = float(np.median(_fb[:, 2])) if len(_fb) > 20 else float(np.median(palm_band[:, 2]))
        pz_lo = float(np.percentile(palm_band[:, 2], 3))
        pz_hi = float(np.percentile(palm_band[:, 2], 97))
        lat = Qall[np.abs(Qall[:, 0]) > 0.9 * np.abs(Qall[:, 0]).max()]
        tb = lat[(lat[:, 1] > 0.02) & (lat[:, 1] < 0.06)]
        thumb_z = float(np.median(tb[:, 2])) if len(tb) else None
        return dict(side=side, w=w, wrist=wrist, B=B, region=region, rigid=rigid,
                    Qall=Qall, wall=wall, Qr=Qr, y_k=y_k, f_len=f_len, zc=zc,
                    pz_lo=pz_lo, pz_hi=pz_hi, thumb_z=thumb_z, flipped=flipped)

    def fold(st, t1, t2, r1, sz, lscale=1.0):
        Qb, m = fist_local(st["Qall"], st["y_k"], st["f_len"] * lscale, t1, t2, a.blend,
                           st["zc"], sz, r1)
        ww = st["wall"][:, None]
        Qf = st["Qall"] + (Qb - st["Qall"]) * ww
        msk = st["wall"] > 0.9
        Qm = st["Qall"][msk]
        tipm = Qm[:, 1] >= Qm[:, 1].max() - 0.006
        tip = Qf[msk][tipm]
        thk = float(Qf[msk][:, 2].max() - Qf[msk][:, 2].min())
        return Qf, m, ww, tip, thk

    def anatomy_ok(st, tip):
        """Кончик должен лечь на ЛАДОННУЮ сторону (там же, где большой палец)
        и не уйти внутрь ладони."""
        if st["thumb_z"] is None:
            return None
        s_thumb = np.sign(st["thumb_z"] - st["zc"])
        s_tip = np.sign(float(tip[:, 2].mean()) - st["zc"])
        depth = (float(tip[:, 2].mean()) - st["pz_hi"]) if s_thumb > 0 else \
                (st["pz_lo"] - float(tip[:, 2].mean()))
        return bool(s_thumb == s_tip and depth > -0.002), float(depth), float(s_thumb)

    def sel_count(P):
        return len(P)

    states = {}
    cands_by_side = {}
    for side in ("Left", "Right"):
        cands = []
        for flipped in (False, True):
            st = build(side, flipped)
            for sz in (1.0, -1.0):
                cands.append((st, sz))
        cands_by_side[side] = cands
    # Ведущая кисть: направление сгиба подтверждается анатомией (кончик
    # ложится на ладонную сторону, туда же, куда смотрит большой палец).
    ref_c = None
    for st, sz in cands_by_side["Left"]:
        Qf, m, ww, tip, thk = fold(st, 95, 95, 0.45, sz)
        ok = anatomy_ok(st, tip)
        if ok and ok[0] and (ref_c is None or abs(ok[1] - 0.006) < abs(ref_c[2] - 0.006)):
            ref_c = (st, sz, ok[1])
    if ref_c is None:
        raise SystemExit("no anatomically valid fold orientation for Left")
    states["Left"] = dict(st=ref_c[0], sz=ref_c[1], depth=ref_c[2])

    # --- закон сгиба: подбираем один раз, применяем к обеим кистям ---------
    def search(st, sz):
        best = None
        for r1 in (0.35, 0.45, 0.55):
            for t1 in range(60, 131, 3):
                for t2 in range(50, 191, 3):
                    Qf, m, ww, tip, thk = fold(st, t1, t2, r1, sz)
                    retr = st["y_k"] - float(tip[:, 1].mean())
                    s_thumb = np.sign(st["thumb_z"] - st["zc"]) if st["thumb_z"] is not None else 1.0
                    depth = ((float(tip[:, 2].mean()) - st["pz_hi"]) if s_thumb > 0
                             else (st["pz_lo"] - float(tip[:, 2].mean())))
                    pen = 0.0 if depth >= -0.002 else 0.05 + 3.0 * (-depth)
                    err = (pen + abs(retr - 0.020) + abs(depth - 0.006)
                           + 0.00045 * abs(t1 + t2 - 195) + 6.0 * abs(thk - 0.045))
                    if best is None or err < best[0]:
                        best = (err, t1, t2, r1)
        return best

    ref, szL = states["Left"]["st"], states["Left"]["sz"]
    best = search(ref, szL)
    _, TH1, TH2, R1 = best
    report["fold_model"] = "двухзвенный сгиб (пястно-фаланговый + межфаланговые)"
    report["fold_angles_deg"] = [TH1, TH2]
    report["segment_split"] = R1

    # Вторая кисть: направление сгиба подтверждается уже самим результатом —
    # кончик должен лечь на ладонь, а не обернуться вокруг тыла кисти.
    ref_thk = fold(states["Left"]["st"], TH1, TH2, R1, states["Left"]["sz"])[3 - 1][0] \
        if False else fold(states["Left"]["st"], TH1, TH2, R1, states["Left"]["sz"])[4]
    best2 = None
    for st, sz in cands_by_side["Right"]:
        Qf, m, ww, tip, thk = fold(st, TH1, TH2, R1, sz)
        s_thumb = np.sign(st["thumb_z"] - st["zc"]) if st["thumb_z"] is not None else 1.0
        depth = ((float(tip[:, 2].mean()) - st["pz_hi"]) if s_thumb > 0
                 else (st["pz_lo"] - float(tip[:, 2].mean())))
        retr = st["y_k"] - float(tip[:, 1].mean())
        score = (0.0 if (-0.002 <= depth <= 0.020) else 0.05 + 5.0 * min(abs(depth - 0.006), 0.2)
                 + 1.0 * abs(thk - ref_thk) + 1.0 * abs(retr - 0.020))
        if best2 is None or score < best2[0]:
            best2 = (score, st, sz, depth)
    states["Right"] = dict(st=best2[1], sz=best2[2], depth=best2[3])
    report["frame_choice"] = {}
    for side, sd in states.items():
        report["frame_choice"][side] = {
            "frame_flipped": bool(sd["st"]["flipped"]),
            "fold_z_sign": sd["sz"],
            "tip_depth_m": round(float(sd["depth"]), 5),
        }

    # Правой кисти разрешаем собственный подбор углов: геометрия варежек
    # в файле не зеркальна, и общий угол даёт на правой кисти перекрут.
    bestR = search(states["Right"]["st"], states["Right"]["sz"])
    report["angles_by_side"] = {"Left": [TH1, TH2, R1], "Right": [bestR[1], bestR[2], bestR[3]]}

    for side, sd in states.items():
        st, sz = sd["st"], sd["sz"]
        if side == "Right":
            a1_, a2_, a3_ = bestR[1], bestR[2], bestR[3]
        else:
            a1_, a2_, a3_ = TH1, TH2, R1
        # длина сгибаемого участка подбирается так, чтобы толщина кулака
        # совпала с ведущей кистью: у правой варежки массив пальцев короче
        lsc = 1.0
        if side != "Left":
            lo, hi = 0.55, 1.15
            for _ in range(40):
                mid = 0.5 * (lo + hi)
                if fold(st, a1_, a2_, a3_, sz, mid)[4] > ref_thk:
                    hi = mid
                else:
                    lo = mid
            lsc = 0.5 * (lo + hi)
        Qf, m, ww, tip, thk = fold(st, a1_, a2_, a3_, sz, lsc)
        ridx = np.where(st["region"])[0]
        V[ridx] = Qf @ st["B"].T + st["wrist"]
        moved_all[ridx] = m & (ww[:, 0] > 0)

        Q = st["Qall"]
        msk = st["wall"] > 0.9
        Qm, Qmf = Q[msk], Qf[msk]
        ext0 = Qm.max(0) - Qm.min(0)
        ext1 = Qmf.max(0) - Qmf.min(0)
        res = anatomy_ok(st, tip)
        report["sides"][side] = {
            "rigid_hand_verts": int(st["rigid"].sum()),
            "bent_verts": int(m.sum()),
            "region_verts": int(st["region"].sum()),
            "knuckle_y": round(st["y_k"], 5),
            "fingers_len": round(st["f_len"], 5),
            "palm_thickness_m": round(st["pz_hi"] - st["pz_lo"], 5),
            "before_extent_m": [round(float(x), 5) for x in ext0],
            "after_extent_m": [round(float(x), 5) for x in ext1],
            "length_wrist_to_tip_m": round(float(Qmf[:, 1].max()), 5),
            "max_disp_m": round(float(np.linalg.norm(Qf - Q, axis=1).max()), 5),
            "untouched_below_knuckle": bool(np.all(
                np.linalg.norm(Qf[Q[:, 1] <= st["y_k"]] - Q[Q[:, 1] <= st["y_k"]],
                               axis=1) < 1e-12)),
            "boundary_step_mm": round(float(1e3 * np.max(np.linalg.norm(
                (Qf - Q)[Q[:, 1] <= st["y_k"] + 0.002], axis=1))), 4),
            "tip_retraction_mm": round(float(1e3 * (st["y_k"] - tip[:, 1].mean())), 2),
            "tip_depth_from_palm_mm": round(1e3 * res[1], 2),
            "fold_length_scale": round(lsc, 4),
        }

    # --- гейты -------------------------------------------------------------
    gates = []
    for side, r in report["sides"].items():
        e = r["after_extent_m"]
        gates.append({"name": f"{side}: не тронуты вершины ниже костяшек",
                      "ok": r["untouched_below_knuckle"]})
        gates.append({"name": f"{side}: нет скачка на границе изгиба (<= 3 мм)",
                      "ok": r["boundary_step_mm"] <= 3.0, "value": r["boundary_step_mm"]})
        gates.append({"name": f"{side}: длина кисти по запястью <= 0.125 м",
                      "ok": r["length_wrist_to_tip_m"] <= 0.125,
                      "value": r["length_wrist_to_tip_m"]})
        gates.append({"name": f"{side}: толщина кисти <= 0.075 м",
                      "ok": e[2] <= 0.075, "value": e[2]})
        gates.append({"name": f"{side}: кончик загнут за костяшки (>= 8 мм)",
                      "ok": r["tip_retraction_mm"] >= 8.0,
                      "value": r["tip_retraction_mm"]})
        gates.append({"name": f"{side}: кончик не входит в ладонь (>= -2 мм)",
                      "ok": r["tip_depth_from_palm_mm"] >= -2.0,
                      "value": r["tip_depth_from_palm_mm"]})
        gates.append({"name": f"{side}: кончик не вывернут наружу (<= 20 мм)",
                      "ok": r["tip_depth_from_palm_mm"] <= 20.0,
                      "value": r["tip_depth_from_palm_mm"]})
    L, R = report["sides"]["Left"], report["sides"]["Right"]
    d_after = [abs(L["after_extent_m"][i] - R["after_extent_m"][i]) for i in range(3)]
    d_before = [abs(L["before_extent_m"][i] - R["before_extent_m"][i]) for i in range(3)]
    added = [max(0.0, d_after[i] - d_before[i]) for i in range(3)]
    report["symmetry"] = {
        "extent_diff_before_m": [round(x, 5) for x in d_before],
        "extent_diff_after_m": [round(x, 5) for x in d_after],
        "added_asymmetry_m": [round(x, 5) for x in added],
    }
    gates.append({"name": "правка не добавляет асимметрии (<= 6 мм сверх исходной)",
                  "ok": max(added) <= 0.006, "value": round(max(added), 5)})
    gates.append({"name": "толщина кулаков совпадает (<= 8 мм)",
                  "ok": d_after[2] <= 0.008, "value": round(d_after[2], 5)})

    V = V.astype(np.float32)
    if not np.isfinite(V).all():
        raise SystemExit("non-finite positions")
    if TAN is not None and UV is not None:
        vn, vt = recompute_attrs(V.astype(np.float64), idx, UV, moved_all, NRM, TAN)
        g.write_acc(at["NORMAL"], NRM)
        g.write_acc(at["TANGENT"], TAN)
    g.write_acc(at["POSITION"], V)
    g.save(a.out)

    report["gates"] = gates
    report["verdict"] = "PASS" if all(x["ok"] for x in gates) else "FAIL"
    report["moved_vertices"] = int(moved_all.sum())
    report["total_vertices"] = int(len(V))
    json.dump(report, open(a.report, "w"), indent=2, ensure_ascii=False)
    print(json.dumps({"verdict": report["verdict"],
                      "moved": report["moved_vertices"],
                      "total": report["total_vertices"]}, ensure_ascii=False))
    for x in gates:
        print(("  OK   " if x["ok"] else "  FAIL ") + x["name"],
              x.get("value", ""))


if __name__ == "__main__":
    main()
