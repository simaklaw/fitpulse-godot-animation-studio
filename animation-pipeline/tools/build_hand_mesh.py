#!/usr/bin/env python3
"""T3.2 Phase 5 — параметрическая артикулированная кисть Meshy v2.

Строит кисть из SDF (ладонь + 4 пальца по 3 фаланги + противопоставленный
большой палец), марширующими кубами и квадричной децимацией. Возвращает OBJ в
канонической системе координат кисти и JSON с раскладкой костей:

    +Y — в сторону пальцев (дистально)
    +Z — нормаль ладони (сгибание пальцев идёт в +Z)
    +X — поперёк кисти, большой палец со стороны -X

Ключевое свойство: и геометрия, и кости выводятся из ОДНОЙ функции цепочек
фаланг, поэтому кости всегда лежат внутри меша.

Использование:
    build_hand_mesh.py out/hand_canon.obj --meta out/hand_canon.json [--res 0.0006]
"""
from __future__ import annotations

import argparse
import json

import numpy as np
import trimesh

# --- пропорции (метры, каноническая кисть) ----------------------------------
L_HAND = 0.170
Y_KNUCKLE = 0.086
PALM_W = 0.0400
PALM_W_WRIST = 0.0330
PALM_T = 0.0160
PALM_T_WRIST = 0.0180
REST_CURL_DEG = 9.0       # естественный полу-сгиб в покое

DIGITS = [
    ("index",  -0.0260, (0.0400, 0.0245, 0.0180), (0.0080, 0.0073, 0.0062), 3.0),
    ("middle", -0.0087, (0.0430, 0.0270, 0.0195), (0.0082, 0.0074, 0.0063), 0.5),
    ("ring",    0.0087, (0.0405, 0.0255, 0.0185), (0.0079, 0.0071, 0.0061), -2.0),
    ("pinky",   0.0260, (0.0330, 0.0205, 0.0155), (0.0072, 0.0065, 0.0056), -5.5),
]

THUMB = {
    "base": (-0.0290, 0.0300, 0.0040),
    "dir": (-0.16, 0.90, 0.34),
    "lengths": (0.0390, 0.0300, 0.0230),
    "radii": (0.0126, 0.0106, 0.0088),
    "curl_deg": (2.0, 4.0),
}


def _unit(v):
    v = np.asarray(v, float)
    return v / (np.linalg.norm(v) + 1e-12)


def _rot_x(v, deg):
    """Поворот вектора вокруг X (поперечная ось) к ладонной стороне (+Z)."""
    a = np.deg2rad(deg)
    c, s = np.cos(a), np.sin(a)
    return np.array([v[0], c * v[1] - s * v[2], s * v[1] + c * v[2]])


def digit_chains():
    """Все цепочки фаланг: {имя: (points[N+1,3], radii[N])}. Источник истины."""
    out = {}
    for (name, x0, lens, radii, spread) in DIGITS:
        ang = np.deg2rad(spread)
        d = np.array([np.sin(ang), np.cos(ang), 0.0])
        top = np.array([x0, Y_KNUCKLE - 0.002, 0.0])
        top[0] += 0.005 * np.sign(x0)
        pts = [top]
        p = top
        for k in range(3):
            d = _unit(_rot_x(d, REST_CURL_DEG if k else REST_CURL_DEG * 0.4))
            p = p + d * lens[k]
            pts.append(p)
        out[name] = (np.array(pts), radii)

    d = _unit(THUMB["dir"])
    p = np.array(THUMB["base"], float)
    pts = [p]
    for k in range(3):
        d = _unit(_rot_x(d, THUMB["curl_deg"][0] if k == 0 else THUMB["curl_deg"][1]))
        p = p + d * THUMB["lengths"][k]
        pts.append(p)
    out["thumb"] = (np.array(pts), THUMB["radii"])
    return out


def _smin(a, b, k):
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return b * (1 - h) + a * h - k * h * (1 - h)


def sd_capsule(p, a, b, ra, rb):
    a = np.asarray(a, float)
    b = np.asarray(b, float)
    pa = p - a
    ba = b - a
    denom = float(ba @ ba) + 1e-12
    h = np.clip((pa @ ba) / denom, 0.0, 1.0)
    d = np.linalg.norm(pa - h[:, None] * ba[None, :], axis=1)
    return d - (ra + (rb - ra) * h)


def sd_ellipsoid(p, c, r):
    q = (p - np.asarray(c, float)) / np.asarray(r, float)
    return (np.linalg.norm(q, axis=1) - 1.0) * min(r)


# профиль ладони по Y: (y, половина ширины, половина толщины)
# ниже -0.032 начинается рукав, который перекрывает срез запястья
PALM_PROFILE = np.array([
    [-0.0580, 0.0450, 0.0370],
    [-0.0400, 0.0450, 0.0370],
    [-0.0230, 0.0350, 0.0240],
    [-0.0080, 0.0332, 0.0195],
    [0.0180, 0.0348, 0.0180],
    [0.0500, 0.0378, 0.0170],
    [Y_KNUCKLE, PALM_W, PALM_T],
    [Y_KNUCKLE + 0.006, PALM_W * 0.99, PALM_T * 0.97],
])


def palm_section(y):
    w = np.interp(y, PALM_PROFILE[:, 0], PALM_PROFILE[:, 1])
    t = np.interp(y, PALM_PROFILE[:, 0], PALM_PROFILE[:, 2])
    return w, t


def build_sdf(p, chains):
    # ладонь + рукав: стопка сплющенных эллипсоидов вдоль Y
    d = None
    ys = np.arange(PALM_PROFILE[0, 0], PALM_PROFILE[-1, 0] + 1e-6, 0.006)
    for y in ys:
        w, t = palm_section(float(y))
        e = sd_ellipsoid(p, (0.0, float(y), 0.0), (w, 0.0075, t))
        d = e if d is None else _smin(d, e, 0.006)

    # пальцы: жёсткое объединение (без сглаживания), чтобы пальцы не слипались
    for name, (pts, radii) in chains.items():
        for k in range(3):
            cap = sd_capsule(p, pts[k], pts[k + 1], radii[k], radii[min(k + 1, 2)])
            d = np.minimum(d, cap)
    return d


def bone_layout(chains):
    bones = []
    for name, (pts, _) in chains.items():
        parent = "hand"
        for k in range(3):
            bn = "%s_0%d" % (name, k + 1)
            bones.append({"name": bn, "parent": parent,
                          "head": pts[k].tolist(), "tail": pts[k + 1].tolist()})
            parent = bn
    return bones


def close_holes(m, max_loop=64):
    """Заваривает дырки, оставшиеся после квадричной децимации."""
    import collections
    V = np.asarray(m.vertices, float)
    F = [list(f) for f in np.asarray(m.faces)]
    filled = 0
    for _ in range(40):
        cnt = collections.Counter()
        for f in F:
            for k in range(3):
                e = tuple(sorted((f[k], f[(k + 1) % 3])))
                cnt[e] += 1
        bnd = [e for e, c in cnt.items() if c == 1]
        if not bnd:
            break
        adj = collections.defaultdict(list)
        for a, b in bnd:
            adj[a].append(b)
            adj[b].append(a)
        seen = set()
        loops = []
        for start in list(adj):
            if start in seen:
                continue
            loop = [start]
            seen.add(start)
            prev, cur = None, start
            while True:
                nxts = [x for x in adj[cur] if x != prev and x not in seen]
                if not nxts:
                    break
                prev, cur = cur, nxts[0]
                seen.add(cur)
                loop.append(cur)
                if cur == start:
                    break
            if len(loop) >= 3 and len(loop) <= max_loop:
                loops.append(loop)
        if not loops:
            break
        added = []
        for loop in loops:
            c = V[loop].mean(0)
            ci = len(V) + len(added)
            added.append(c)
            for k in range(len(loop)):
                a, b = loop[k], loop[(k + 1) % len(loop)]
                F.append([a, b, ci])
        V = np.vstack([V, np.asarray(added)])
        filled += len(loops)
        m = trimesh.Trimesh(vertices=V, faces=np.asarray(F, np.int64), process=True)
        m.merge_vertices(merge_tex=False, digits_vertex=6)
        V = np.asarray(m.vertices, float)
        F = [list(f) for f in np.asarray(m.faces)]
    return m, filled


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--meta", default=None)
    ap.add_argument("--res", type=float, default=0.0006)
    ap.add_argument("--target-tris", type=int, default=3200)
    a = ap.parse_args()

    chains = digit_chains()
    allpts = np.concatenate([pts for pts, _ in chains.values()])
    # границы ОБЯЗАНЫ включать весь рукав, иначе marching cubes оставит открытый торец
    wmax = float(PALM_PROFILE[:, 1].max())
    tmax = float(PALM_PROFILE[:, 2].max())
    lo = np.array([min(allpts[:, 0].min(), -wmax) - 0.012,
                   PALM_PROFILE[0, 0] - 0.012,
                   min(allpts[:, 2].min(), -tmax) - 0.012])
    hi = np.array([max(allpts[:, 0].max(), wmax) + 0.012,
                   allpts[:, 1].max() + 0.012,
                   max(allpts[:, 2].max(), tmax) + 0.012])
    n = np.ceil((hi - lo) / a.res).astype(int)
    xs = lo[0] + np.arange(n[0]) * a.res
    ys = lo[1] + np.arange(n[1]) * a.res
    zs = lo[2] + np.arange(n[2]) * a.res

    from skimage import measure
    Y, Z = np.meshgrid(ys, zs, indexing="ij")
    vol = np.empty(tuple(n), np.float32)
    for i in range(n[0]):
        pts = np.stack([np.full(n[1] * n[2], xs[i]), Y.ravel(), Z.ravel()], 1)
        vol[i] = build_sdf(pts, chains).reshape(n[1], n[2]).astype(np.float32)
    inside = int((vol < 0).sum())
    print("sdf grid %s inside=%d" % (str(vol.shape), inside))

    verts, faces, _, _ = measure.marching_cubes(vol, level=0.0, spacing=(a.res, a.res, a.res))
    verts += lo
    print("marching cubes: %d verts %d tris" % (len(verts), len(faces)))

    m = trimesh.Trimesh(vertices=verts, faces=faces, process=True)
    m.merge_vertices()
    m.update_faces(m.nondegenerate_faces())
    m.update_faces(m.unique_faces())
    m.remove_unreferenced_vertices()

    parts = m.split(only_watertight=False)
    if len(parts) > 1:
        m = max(parts, key=lambda c: len(c.faces))
        print("kept largest component of %d: %d tris" % (len(parts), len(m.faces)))

    target = a.target_tris
    if len(m.faces) > target:
        import pyfqmr
        simp = pyfqmr.Simplify()
        simp.setMesh(np.asarray(m.vertices, np.float64), np.asarray(m.faces, np.int32))
        simp.simplify_mesh(target_count=target, update_rate=1, aggressiveness=6.0,
                           max_iterations=400, verbose=False)
        v1, f1, _ = simp.getMesh()
        m = trimesh.Trimesh(vertices=np.asarray(v1, float), faces=np.asarray(f1, np.int64), process=True)
        m.merge_vertices(merge_tex=False, digits_vertex=6)
        m.remove_unreferenced_vertices()

    m, n_filled = close_holes(m)
    m.fix_normals()
    print("closed holes:", n_filled)
    edges = m.edges_sorted
    uniq, cnt = np.unique(edges, axis=0, return_counts=True)
    boundary = int((cnt == 1).sum())
    print("final: %d verts %d tris watertight=%s boundary_edges=%d volume=%.6f m3" % (
        len(m.vertices), len(m.faces), m.is_watertight, boundary, abs(m.volume)))

    m.export(a.out)
    if a.meta:
        meta = {
            "canonical": {"l_hand": L_HAND, "y_knuckle": Y_KNUCKLE,
                          "palm_half_width": PALM_W, "palm_half_thick": PALM_T,
                          "rest_curl_deg": REST_CURL_DEG},
            "bones": bone_layout(chains),
            "chains": {k: v[0].tolist() for k, v in chains.items()},
            "mesh": {"verts": int(len(m.vertices)), "tris": int(len(m.faces)),
                     "watertight": bool(m.is_watertight), "boundary_edges": boundary,
                     "volume_m3": float(abs(m.volume))},
        }
        with open(a.meta, "w") as f:
            json.dump(meta, f, indent=1)
        print("meta ->", a.meta)


if __name__ == "__main__":
    main()
