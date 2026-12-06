#!/usr/bin/env python3
"""T3.2-FINAL Phase 0 — инспекция кисти в GLB (только numpy/scipy/PIL, без Blender).

Что считает (всё по реальной геометрии, без PCA-угадываний «где какой палец»):
  * связные оболочки (после склейки совпадающих вершин);
  * манифолдность: рёбра с 1 / 2 / >2 треугольниками;
  * сечения плоскостью поперёк оси кисти: сколько отдельных «долей» (контуров) в каждом
    сечении. Пять отдельных пальцев => где-то есть сечения минимум с 5 долями.
    Варежка => 1–2 доли везде;
  * просвет между пальцами (мм-эквивалент в единицах модели) в сечении с максимумом долей;
  * как далеко от кончиков пальцы разделены (глубина «перепонки»).

Вердикт геометрии — только про форму: FINGERS-SEPARATED / PARTIAL / MITTEN.
Наличие костей/весов проверяется отдельно (поле rig).

Использование:
  inspect_hand_mesh.py model.glb --out out/dir [--bones LeftHand] [--axis auto|x|y|z] [--no-render]
Код выхода всегда 0 (это диагностика, не gate).
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import struct
import sys
from pathlib import Path

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

COMP = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


# ----------------------------------------------------------------------------- GLB
def read_glb(path: Path) -> tuple[dict, bytes]:
    data = path.read_bytes()
    if data[:4] != b"glTF":
        raise SystemExit(f"not a GLB: {path}")
    off = 12
    js = None
    blob = b""
    while off + 8 <= len(data):
        clen, ctype = struct.unpack_from("<I4s", data, off)
        body = data[off + 8 : off + 8 + clen]
        if ctype == b"JSON":
            js = json.loads(body)
        elif ctype == b"BIN\x00":
            blob = body
        off += 8 + clen
    if js is None:
        raise SystemExit("GLB without JSON chunk")
    return js, blob


def read_accessor(js: dict, blob: bytes, idx: int) -> np.ndarray:
    a = js["accessors"][idx]
    bv = js["bufferViews"][a["bufferView"]]
    comp = np.dtype(COMP[a["componentType"]])
    n = NCOMP[a["type"]]
    count = int(a["count"])
    base = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    stride = bv.get("byteStride") or comp.itemsize * n
    raw = np.frombuffer(blob, dtype=np.uint8)
    cols = np.arange(comp.itemsize * n)[None, :]
    rows = np.arange(count)[:, None] * stride
    arr = raw[base + rows + cols].copy().view(comp).reshape(count, n)
    if a.get("normalized"):
        if comp == np.uint8:
            arr = arr.astype(np.float32) / 255.0
        elif comp == np.uint16:
            arr = arr.astype(np.float32) / 65535.0
    return arr if n > 1 else arr[:, 0]


def _node_matrix(node: dict) -> np.ndarray:
    if "matrix" in node:
        return np.array(node["matrix"], dtype=np.float64).reshape(4, 4).T
    m = np.eye(4)
    t = node.get("translation", [0, 0, 0])
    r = node.get("rotation", [0, 0, 0, 1])
    s = node.get("scale", [1, 1, 1])
    x, y, z, w = r
    rot = np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )
    m[:3, :3] = rot * np.array(s)[None, :]
    m[:3, 3] = t
    return m


def load_mesh(path: Path) -> dict:
    """Собирает все примитивы в один набор. Для скиннутых узлов трансформ узла не применяется
    (вершины уже в bind-пространстве, как у T2.3-отчёта); для нескиннутых — применяется."""
    js, blob = read_glb(path)
    if "KHR_draco_mesh_compression" in (js.get("extensionsRequired") or []) or "EXT_meshopt_compression" in (
        js.get("extensionsRequired") or []
    ):
        raise SystemExit("compressed geometry (draco/meshopt) is not supported by this tool")
    nodes = js.get("nodes", [])
    parent = {}
    for i, nd in enumerate(nodes):
        for c in nd.get("children", []):
            parent[c] = i

    def world(i: int) -> np.ndarray:
        m = _node_matrix(nodes[i])
        while i in parent:
            i = parent[i]
            m = _node_matrix(nodes[i]) @ m
        return m

    P_all, N_all, UV_all, F_all, J_all, W_all = [], [], [], [], [], []
    voff = 0
    skin_joint_names: list[str] = []
    for skin in js.get("skins", [])[:1]:
        skin_joint_names = [str(nodes[j].get("name", f"node_{j}")) for j in skin["joints"]]
    first_tex = None
    for ni, nd in enumerate(nodes):
        if "mesh" not in nd:
            continue
        skinned = "skin" in nd
        M = np.eye(4) if skinned else world(ni)
        for pr in js["meshes"][nd["mesh"]]["primitives"]:
            if pr.get("mode", 4) != 4:
                continue
            at = pr["attributes"]
            P = read_accessor(js, blob, at["POSITION"]).astype(np.float64)
            P = (np.c_[P, np.ones(len(P))] @ M.T)[:, :3]
            N = read_accessor(js, blob, at["NORMAL"]).astype(np.float64) if "NORMAL" in at else np.zeros_like(P)
            if "NORMAL" in at:
                N = N @ M[:3, :3].T
            UV = read_accessor(js, blob, at["TEXCOORD_0"]).astype(np.float64) if "TEXCOORD_0" in at else None
            F = read_accessor(js, blob, pr["indices"]).astype(np.int64).reshape(-1, 3) if "indices" in pr else np.arange(len(P)).reshape(-1, 3)
            J = read_accessor(js, blob, at["JOINTS_0"]).astype(np.int64) if "JOINTS_0" in at else None
            W = read_accessor(js, blob, at["WEIGHTS_0"]).astype(np.float64) if "WEIGHTS_0" in at else None
            P_all.append(P); N_all.append(N); F_all.append(F + voff)
            UV_all.append(UV if UV is not None else np.zeros((len(P), 2)))
            J_all.append(J if J is not None else np.zeros((len(P), 4), np.int64))
            W_all.append(W if W is not None else np.zeros((len(P), 4)))
            voff += len(P)
            if first_tex is None and pr.get("material") is not None:
                mat = js.get("materials", [])[pr["material"]]
                bc = mat.get("pbrMetallicRoughness", {}).get("baseColorTexture")
                if bc is not None:
                    first_tex = bc["index"]
    if not P_all:
        raise SystemExit("no triangle meshes found")
    texture = None
    if first_tex is not None:
        try:
            from PIL import Image

            t = js["textures"][first_tex]
            src = t.get("source", t.get("extensions", {}).get("EXT_texture_webp", {}).get("source"))
            bv = js["bufferViews"][js["images"][src]["bufferView"]]
            o = bv.get("byteOffset", 0)
            texture = np.asarray(Image.open(io.BytesIO(blob[o : o + bv["byteLength"]])).convert("RGB"))
        except Exception as exc:  # текстура — только для картинок
            print(f"[warn] texture not decoded: {exc}", file=sys.stderr)
    return {
        "js": js,
        "P": np.vstack(P_all),
        "N": np.vstack(N_all),
        "UV": np.vstack(UV_all),
        "F": np.vstack(F_all),
        "J": np.vstack(J_all),
        "W": np.vstack(W_all),
        "joint_names": skin_joint_names,
        "texture": texture,
    }


# ----------------------------------------------------------------------------- топология
def weld(P: np.ndarray, F: np.ndarray, tol: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Склейка вершин с одинаковой позицией (шов UV/нормалей). Возвращает (Pw, inv, Fw)."""
    q = np.round(P / tol).astype(np.int64)
    _, first, inv = np.unique(q, axis=0, return_index=True, return_inverse=True)
    inv = inv.reshape(-1)
    Pw = P[first]
    return Pw, inv, inv[F]


def components(Fw: np.ndarray, n: int) -> tuple[int, np.ndarray]:
    e = np.vstack([Fw[:, [0, 1]], Fw[:, [1, 2]], Fw[:, [2, 0]]])
    g = coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(n, n))
    return connected_components(g, directed=False)


def edge_use(Fw: np.ndarray) -> dict:
    e = np.sort(np.vstack([Fw[:, [0, 1]], Fw[:, [1, 2]], Fw[:, [2, 0]]]), axis=1)
    _, cnt = np.unique(e[:, 0] * (e.max() + 1) + e[:, 1], return_counts=True)
    return {
        "boundary_edges": int((cnt == 1).sum()),
        "manifold_edges": int((cnt == 2).sum()),
        "nonmanifold_edges": int((cnt > 2).sum()),
    }


def spatial_crop_face_mask(
    P: np.ndarray,
    F: np.ndarray,
    J: np.ndarray,
    W: np.ndarray,
    joint_names: list[str],
    bone_name: str,
    weight_threshold: float = 0.05,
    padding_ratio: float = 1.0,
) -> tuple[np.ndarray, dict]:
    """Select the whole mesh surface around a weighted hand anchor, not just hand-weighted faces.

    The selected joint is used only to locate a spatial crop. Every triangle intersecting
    that crop is retained regardless of its per-vertex skin weights, so fingers whose
    vertices are weighted to the forearm are still measured.
    """
    if bone_name not in joint_names:
        raise ValueError(f"joint {bone_name!r} not found in skin joints: {joint_names}")
    if not 0.0 <= weight_threshold <= 1.0:
        raise ValueError("weight_threshold must be between 0 and 1")
    if padding_ratio < 0.0:
        raise ValueError("padding_ratio must be non-negative")

    joint_index = joint_names.index(bone_name)
    anchors_mask = np.any((J == joint_index) & (W >= weight_threshold), axis=1)
    if not anchors_mask.any():
        raise ValueError(f"no vertices have {bone_name!r} weight >= {weight_threshold}")

    anchors = P[anchors_mask]
    lo = anchors.min(axis=0)
    hi = anchors.max(axis=0)
    spans = hi - lo
    longest_span = float(spans.max())
    padding = max(longest_span * padding_ratio, 1e-6)
    crop_lo = lo - padding
    crop_hi = hi + padding

    tri_min = P[F].min(axis=1)
    tri_max = P[F].max(axis=1)
    face_mask = np.all(tri_max >= crop_lo[None, :], axis=1) & np.all(
        tri_min <= crop_hi[None, :], axis=1
    )
    if not face_mask.any():
        raise ValueError(
            f"spatial crop around {bone_name!r} selected no triangles "
            f"(padding_ratio={padding_ratio})"
        )

    metadata = {
        "mode": "spatial_crop_from_hand_weight_anchor",
        "anchor_bone": bone_name,
        "weight_threshold": weight_threshold,
        "padding_ratio": padding_ratio,
        "anchor_vertices": int(anchors_mask.sum()),
        "anchor_bounds_min": lo.round(6).tolist(),
        "anchor_bounds_max": hi.round(6).tolist(),
        "padding": round(float(padding), 8),
        "crop_bounds_min": crop_lo.round(6).tolist(),
        "crop_bounds_max": crop_hi.round(6).tolist(),
        "selected_faces": int(face_mask.sum()),
        "selection_rule": "triangle AABB intersects crop; selected faces are independent of skin weights",
    }
    return face_mask, metadata


# ----------------------------------------------------------------------------- сечения
def section_loops(Pw: np.ndarray, Fw: np.ndarray, axis: np.ndarray, pos: float) -> list[np.ndarray]:
    """Контуры сечения плоскостью (n·x = pos). Возвращает список массивов точек (K,3) по контурам."""
    s = Pw @ axis - pos
    sv = s[Fw]  # (T,3)
    neg = sv < 0
    cross = neg.any(axis=1) & (~neg).any(axis=1)
    if not cross.any():
        return []
    T = Fw[cross]
    out_pts: dict[tuple[int, int], np.ndarray] = {}
    edge_ids: dict[tuple[int, int], int] = {}
    pairs = []
    for tri in T:
        hits = []
        for a, b in ((tri[0], tri[1]), (tri[1], tri[2]), (tri[2], tri[0])):
            if (s[a] < 0) != (s[b] < 0):
                key = (a, b) if a < b else (b, a)
                if key not in edge_ids:
                    edge_ids[key] = len(edge_ids)
                    t = s[key[0]] / (s[key[0]] - s[key[1]])
                    out_pts[key] = Pw[key[0]] + t * (Pw[key[1]] - Pw[key[0]])
                hits.append(edge_ids[key])
        if len(hits) == 2:
            pairs.append(hits)
    if not pairs:
        return []
    pairs = np.array(pairs)
    n = len(edge_ids)
    g = coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(n, n))
    nc, lab = connected_components(g, directed=False)
    pts = np.zeros((n, 3))
    for k, i in edge_ids.items():
        pts[i] = out_pts[k]
    return [pts[lab == c] for c in range(nc)]


def loop_stats(loops: list[np.ndarray], axis: np.ndarray) -> list[dict]:
    res = []
    for L in loops:
        c = L.mean(axis=0)
        # приблизительный «диаметр» контура = макс. расстояние до центра *2 (устойчиво, без упорядочивания точек)
        r = np.linalg.norm(L - c, axis=1)
        res.append({"center": c.round(5).tolist(), "points": int(len(L)), "approx_diameter": float(2 * r.max())})
    return res


def min_gap(loops: list[np.ndarray]) -> float | None:
    if len(loops) < 2:
        return None
    best = np.inf
    trees = [cKDTree(L) for L in loops]
    for i in range(len(loops)):
        for j in range(i + 1, len(loops)):
            d, _ = trees[i].query(loops[j])
            best = min(best, float(d.min()))
    return best


def detect_axis(V: np.ndarray, mode: str) -> np.ndarray:
    if mode in ("x", "y", "z"):
        a = np.zeros(3)
        a["xyz".index(mode)] = 1.0
        return a
    c = V - V.mean(axis=0)
    w, v = np.linalg.eigh(np.cov(c.T))
    return v[:, np.argmax(w)]


def analyse_sections(Pw: np.ndarray, Fw: np.ndarray, axis: np.ndarray, steps: int = 120, fingers_end_override: str | None = None) -> dict:
    proj = Pw @ axis
    lo, hi = float(proj.min()), float(proj.max())
    poss = np.linspace(lo, hi, steps + 2)[1:-1]
    profile = []
    all_loops = {}
    for p in poss:
        loops = section_loops(Pw, Fw, axis, float(p))
        # игнорируем микро-контуры (шум): диаметр < 1% длины
        L = [x for x in loops if len(x) >= 4]
        profile.append({"pos": float(p), "loops": len(L)})
        all_loops[float(p)] = L
    counts = np.array([r["loops"] for r in profile])
    # конец с пальцами — где доли множатся: сравним сумму долей в первой/второй половине
    half = len(counts) // 2
    if fingers_end_override not in (None, "+axis", "-axis"):
        raise ValueError("fingers_end_override must be '+axis', '-axis', or None")
    fingers_at_high = (
        fingers_end_override == "+axis"
        if fingers_end_override is not None
        else counts[half:].sum() >= counts[:half].sum()
    )
    max_l = int(counts.max())
    # слой максимума в «пальцевой» половине
    rng = range(half, len(counts)) if fingers_at_high else range(0, half)
    best_i = max(rng, key=lambda i: (counts[i], -abs(i - (len(counts) * (0.75 if fingers_at_high else 0.25)))))
    best_pos = profile[best_i]["pos"]
    best_loops = all_loops[best_pos]
    tip_end = hi if fingers_at_high else lo
    # где доли впервые «сливаются» в одну при движении от кончиков: глубина разделения
    step_dir = -1 if fingers_at_high else 1
    j = len(counts) - 1 if fingers_at_high else 0
    while 0 <= j < len(counts) and counts[j] < 2:
        j += step_dir  # пропуск зоны за кончиками
    k = j
    while 0 <= k < len(counts) and counts[k] >= 2:
        k += step_dir
    split_span = abs(profile[min(max(k, 0), len(profile) - 1)]["pos"] - tip_end)
    return {
        "axis": axis.round(5).tolist(),
        "fingers_end": "+axis" if fingers_at_high else "-axis",
        "span": hi - lo,
        "profile": profile,
        "max_lobes": max_l,
        "lobes_at_best": len(best_loops),
        "best_slice_pos": best_pos,
        "best_slice_loops": loop_stats(best_loops, axis),
        "min_gap_at_best": min_gap(best_loops),
        "slices_with_5plus": int((counts >= 5).sum()),
        "slices_with_4plus": int((counts >= 4).sum()),
        "split_depth_from_tip": split_span,
        "split_depth_fraction": split_span / (hi - lo) if hi > lo else None,
    }


def digit_branches(Pw: np.ndarray, Fw: np.ndarray, axis: np.ndarray, fingers_end: str, min_persistence: float = 0.04) -> dict:
    """Считает «отростки» (пальцы) по геодезическому расстоянию от запястного конца.

    Для каждого локального максимума расстояния («кончик») считаем устойчивость (persistence):
    насколько надо «отступить» от кончика к запястью, пока его ветка не сольётся с более длинной.
    Палец = ветка с устойчивостью >= min_persistence * (макс. расстояние). Мелкий рельеф/шум даёт
    ничтожную устойчивость. Метод не требует, чтобы кончики были на одной высоте (большой палец
    короче и торчит вбок — поперечные сечения его с остальными не ловят).
    """
    from scipy.sparse.csgraph import dijkstra

    n = len(Pw)
    e = np.vstack([Fw[:, [0, 1]], Fw[:, [1, 2]], Fw[:, [2, 0]]])
    e = np.unique(np.sort(e, axis=1), axis=0)
    w = np.linalg.norm(Pw[e[:, 0]] - Pw[e[:, 1]], axis=1)
    G = coo_matrix((np.r_[w, w], (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), shape=(n, n)).tocsr()
    proj = Pw @ axis
    lo, hi = proj.min(), proj.max()
    wrist = np.where(proj <= lo + 0.03 * (hi - lo))[0] if fingers_end == "+axis" else np.where(proj >= hi - 0.03 * (hi - lo))[0]
    dist = dijkstra(G, directed=False, indices=wrist, min_only=True)
    dist[~np.isfinite(dist)] = 0.0
    dmax = float(dist.max())
    order = np.argsort(-dist, kind="stable")
    parent = np.arange(n)
    top = np.arange(n)  # вершина-максимум компоненты (по корню)
    done = np.zeros(n, bool)
    indptr, indices = G.indptr, G.indices

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    pers = []  # (persistence, tip_vertex)
    for v in order:
        done[v] = True
        for u in indices[indptr[v] : indptr[v + 1]]:
            if not done[u]:
                continue
            ra, rb = find(v), find(u)
            if ra == rb:
                continue
            if dist[top[ra]] < dist[top[rb]]:
                ra, rb = rb, ra
            pers.append((float(dist[top[rb]] - dist[v]), int(top[rb])))
            parent[rb] = ra
    root = find(order[0])
    pers.append((float("inf"), int(top[root])))
    pers.sort(key=lambda r: -r[0])
    thr = min_persistence * dmax
    digits = [(p, t) for p, t in pers if p >= thr]
    return {
        "max_digits": len(digits),
        "min_persistence_abs": thr,
        "geodesic_max": dmax,
        "tips": [
            {"tip": Pw[t].round(5).tolist(), "geodesic_from_wrist": float(dist[t]), "persistence": (None if p == float("inf") else round(p, 4))}
            for p, t in digits
        ],
        "next_candidates_persistence": [round(p, 4) for p, _ in pers if p < thr][:5],
    }


def verdict_from_sections(sec: dict, digits: dict | None = None) -> str:
    """FINGERS-SEPARATED: пять отдельных отростков и разделение заметной глубины; MITTEN: ≤2 отростка."""
    d = digits["max_digits"] if digits else sec["max_lobes"]
    if d >= 5 and (sec["max_lobes"] >= 4 or digits is None):
        return "FINGERS-SEPARATED"
    if d >= 3:
        return "PARTIAL"
    return "MITTEN"


# ----------------------------------------------------------------------------- картинки
def raster(P, N, UV, F, tex, view, size=(640, 900), margin=0.04):
    from PIL import Image

    iu, su, iv, sv, idp, sd = view
    u = P[:, iu] * su
    v = P[:, iv] * sv
    d = P[:, idp] * sd
    W, H = size
    used = np.unique(F)  # рамка кадра — только по выбранным треугольникам (не по всему телу)
    umin, umax, vmin, vmax = u[used].min(), u[used].max(), v[used].min(), v[used].max()
    pad = margin * max(umax - umin, vmax - vmin)
    umin -= pad; umax += pad; vmin -= pad; vmax += pad
    sc = min(W / (umax - umin), H / (vmax - vmin))
    x = (u - umin) * sc
    y = (vmax - v) * sc
    img = np.full((H, W, 3), 245, np.uint8)
    zb = np.full((H, W), -np.inf)
    shade = np.clip(0.3 + 0.7 * np.abs(N[:, idp] * sd), 0, 1)
    for t in F:
        xs, ys = x[t], y[t]
        x0, x1 = int(max(xs.min(), 0)), int(min(xs.max() + 1, W - 1))
        y0, y1 = int(max(ys.min(), 0)), int(min(ys.max() + 1, H - 1))
        if x1 < x0 or y1 < y0:
            continue
        den = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
        if abs(den) < 1e-12:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        a = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / den
        b = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / den
        c = 1 - a - b
        m = (a >= -1e-6) & (b >= -1e-6) & (c >= -1e-6)
        if not m.any():
            continue
        z = a * d[t[0]] + b * d[t[1]] + c * d[t[2]]
        sub = zb[y0 : y1 + 1, x0 : x1 + 1]
        up = m & (z > sub)
        sub[up] = z[up]
        s = a * shade[t[0]] + b * shade[t[1]] + c * shade[t[2]]
        if tex is not None:
            uu = a * UV[t[0], 0] + b * UV[t[1], 0] + c * UV[t[2], 0]
            vv = a * UV[t[0], 1] + b * UV[t[1], 1] + c * UV[t[2], 1]
            tx = np.clip((uu % 1.0) * (tex.shape[1] - 1), 0, tex.shape[1] - 1).astype(int)
            ty = np.clip((vv % 1.0) * (tex.shape[0] - 1), 0, tex.shape[0] - 1).astype(int)
            col = (tex[ty, tx][up] * (0.55 + 0.45 * s[up])[:, None]).astype(np.uint8)
        else:
            g = (s[up] * 210).astype(np.uint8)
            col = np.stack([g, g, np.minimum(g + 12, 255)], -1)
        img[y0 : y1 + 1, x0 : x1 + 1][up] = col
    return Image.fromarray(img)


def render_all(mesh: dict, sel_faces: np.ndarray, sec: dict, out: Path, stem: str) -> list[str]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from PIL import Image, ImageDraw

    P, N, UV, tex = mesh["P"], mesh["N"], mesh["UV"], mesh["texture"]
    F = sel_faces
    axis = np.array(sec["axis"])
    # ориентируем «длину» кисти по вертикали картинки, пальцы вниз
    up = axis if sec["fingers_end"] == "-axis" else -axis
    helper = np.array([0, 0, 1.0]) if abs(up[2]) < 0.9 else np.array([1.0, 0, 0])
    right = np.cross(up, helper); right /= np.linalg.norm(right)
    depth = np.cross(right, up)
    R = np.stack([right, up, depth])  # строки: u, v, depth
    Pr = P @ R.T
    Nr = N @ R.T
    views = {
        "view_A": (0, 1, 1, 1, 2, 1),
        "view_B_opposite": (0, -1, 1, 1, 2, -1),
        "view_side": (2, 1, 1, 1, 0, 1),
        "view_top": (0, 1, 2, 1, 1, -1),
    }
    paths = []
    tiles = []
    for name, v in views.items():
        for kind, tx in (("shaded", None), ("textured", tex)):
            if kind == "textured" and tex is None:
                continue
            im = raster(Pr, Nr, UV, F, tx, v, size=(520, 780))
            ImageDraw.Draw(im).text((8, 8), f"{stem} {name} {kind}", fill=(200, 0, 0))
            p = out / f"{stem}_{name}_{kind}.png"
            im.save(p)
            paths.append(p.name)
            if kind == "shaded" or tx is None:
                tiles.append(im)
            elif name in ("view_A", "view_B_opposite"):
                tiles.append(im)
    # контактный лист
    w = sum(t.width for t in tiles[:3])
    sheet = Image.new("RGB", (max(w, 1), 780 * ((len(tiles) + 2) // 3)), (255, 255, 255))
    for i, t in enumerate(tiles):
        sheet.paste(t, ((i % 3) * 520, (i // 3) * 780))
    sheet_path = out / f"{stem}_contact_sheet.png"
    sheet.save(sheet_path)
    paths.append(sheet_path.name)
    # профиль долей
    pos = np.array([r["pos"] for r in sec["profile"]])
    cnt = np.array([r["loops"] for r in sec["profile"]])
    fig, ax = plt.subplots(figsize=(5.2, 4))
    ax.plot(pos, cnt, drawstyle="steps-mid")
    ax.axhline(5, color="g", ls="--", lw=0.8)
    ax.set_xlabel("позиция вдоль оси кисти"); ax.set_ylabel("число долей в сечении")
    ax.set_title(f"{stem}: макс. долей = {sec['max_lobes']}")
    pp = out / f"{stem}_lobe_profile.png"
    fig.tight_layout(); fig.savefig(pp, dpi=110); plt.close(fig)
    paths.append(pp.name)
    return paths


# ----------------------------------------------------------------------------- основной
def inspect(path: Path, out: Path, bones: list[str], axis_mode: str, render: bool, steps: int, crop_bone: str | None = None, crop_padding_ratio: float = 1.0, weight_threshold: float = 0.05, fingers_end_override: str | None = None) -> dict:
    mesh = load_mesh(path)
    P, F = mesh["P"], mesh["F"]
    n_tris_raw = int(len(F))
    if bones and crop_bone:
        raise SystemExit("--bones and --crop-bone are mutually exclusive")
    region_selection = {"mode": "whole_mesh"}
    region = "whole_mesh"
    if crop_bone:
        face_ok, region_selection = spatial_crop_face_mask(
            P, F, mesh["J"], mesh["W"], mesh["joint_names"],
            crop_bone, weight_threshold, crop_padding_ratio,
        )
        region = (
            f"spatial crop around {crop_bone} weights>={weight_threshold} "
            f"padding={crop_padding_ratio}"
        )
    elif bones:
        names = mesh["joint_names"]
        want = {i for i, nm in enumerate(names) if nm in bones}
        if not want:
            raise SystemExit(f"bones {bones} not found in skin joints {names}")
        dom = mesh["J"][np.arange(len(P)), mesh["W"].argmax(axis=1)]
        sel = np.isin(dom, list(want))
        face_ok = sel[F].all(axis=1)
        region = f"dominant_joint in {sorted(bones)}"
        region_selection = {"mode": "dominant_joint", "bones": sorted(bones)}
    else:
        face_ok = np.ones(len(F), dtype=bool)
    Fsel = F[face_ok]
    if len(Fsel) == 0:
        raise SystemExit(f"no triangles selected for region {region!r}")
    used = np.unique(Fsel)
    extent = float((P[used].max(axis=0) - P[used].min(axis=0)).max())
    tol = max(extent * 1e-6, 1e-9)
    Pw, inv, Fw = weld(P, Fsel, tol)
    keep = np.unique(Fw)
    remap = -np.ones(len(Pw), np.int64)
    remap[keep] = np.arange(len(keep))
    Pw2, Fw2 = Pw[keep], remap[Fw]
    nc, lab = components(Fw2, len(Pw2))
    sizes = np.bincount(lab)
    comps = []
    for c in np.argsort(-sizes)[:20]:
        m = lab == c
        comps.append({"id": int(c), "welded_vertices": int(sizes[c]), "bbox_min": Pw2[m].min(0).round(5).tolist(), "bbox_max": Pw2[m].max(0).round(5).tolist()})
    # Оси, сечения и ветви считаем только по крупнейшей связной оболочке.
    # Мелкие отделённые детали одежды/аксессуаров не должны добавлять «пальцы».
    main = int(np.argmax(sizes))
    main_mask = lab == main
    main_remap = -np.ones(len(Pw2), dtype=np.int64)
    main_remap[main_mask] = np.arange(int(main_mask.sum()))
    Fmain = main_remap[Fw2]
    Fmain = Fmain[np.all(Fmain >= 0, axis=1)]
    Pmain = Pw2[main_mask]
    axis = detect_axis(Pmain, axis_mode)
    sec = analyse_sections(Pmain, Fmain, axis, steps=steps, fingers_end_override=fingers_end_override)
    digits = digit_branches(Pmain, Fmain, axis, sec["fingers_end"])
    verdict = verdict_from_sections(sec, digits)
    has_skin = bool(mesh["js"].get("skins"))
    rep = {
        "tool": "inspect_hand_mesh.py (T3.2-FINAL Phase 0)",
        "file": str(path),
        "size_bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "generator": (mesh["js"].get("asset") or {}).get("generator"),
        "region": region,
        "region_selection": region_selection,
        "analysis_component": {
            "id": main,
            "vertices": int(main_mask.sum()),
            "triangles": int(len(Fmain)),
        },
        "triangles_total": n_tris_raw,
        "triangles_in_region": int(len(Fsel)),
        "vertices_raw_in_region": int(len(used)),
        "vertices_welded": int(len(Pw2)),
        "extent_max_dimension": extent,
        "components": {"count": int(nc), "largest": comps},
        "edges": edge_use(Fw2),
        "sections": sec,
        "digits": digits,
        "rig": {"has_skin": has_skin, "joints": len(mesh["joint_names"]), "finger_bones_in_names": [n for n in mesh["joint_names"] if any(k in n.lower() for k in ("thumb", "index", "middle", "ring", "pinky", "little", "finger"))]},
        "verdict_geometry": verdict,
        "note": "Вердикт — только про форму меша. L/R и ладонь/тыл по этому отчёту не определяются; знак поперечной оси кисти привязывается к большому пальцу отдельным диагностическим инструментом (D5).",
    }
    out.mkdir(parents=True, exist_ok=True)
    stem = path.stem[:40].replace(" ", "_")
    if render:
        # рендерим только выбранные треугольники (в исходной индексации вершин)
        rep["images"] = render_all(mesh, Fsel, sec, out, stem)
    (out / f"{stem}_hand_inspection.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2))
    return rep


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("glb", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--bones", nargs="*", default=[], help="режим legacy: брать только вершины с доминирующей указанной костью")
    ap.add_argument("--crop-bone", default=None, help="найти участок по весам этой кости, но измерить всю поверхность в пространственном crop")
    ap.add_argument("--crop-padding-ratio", type=float, default=1.0, help="отступ crop относительно наибольшего размера группы-якоря (default: 1.0)")
    ap.add_argument("--weight-threshold", type=float, default=0.05, help="минимальный вес кости-якоря (default: 0.05)")
    ap.add_argument("--fingers-end", choices=["+axis", "-axis"], default=None, help="анатомически заданный конец пальцев; исключает эвристику по сумме сечений")
    ap.add_argument("--axis", default="auto", choices=["auto", "x", "y", "z"])
    ap.add_argument("--no-render", action="store_true")
    ap.add_argument("--steps", type=int, default=120, help="число сечений вдоль оси")
    a = ap.parse_args()
    if a.bones and a.crop_bone:
        ap.error("--bones and --crop-bone are mutually exclusive")
    if a.crop_padding_ratio < 0:
        ap.error("--crop-padding-ratio must be non-negative")
    rep = inspect(
        a.glb, a.out, a.bones, a.axis, not a.no_render, a.steps,
        a.crop_bone, a.crop_padding_ratio, a.weight_threshold, a.fingers_end,
    )
    s = rep["sections"]
    print(
        json.dumps(
            {
                "verdict_geometry": rep["verdict_geometry"],
                "components": rep["components"]["count"],
                "edges": rep["edges"],
                "max_lobes": s["max_lobes"],
                "max_digits": rep["digits"]["max_digits"],
                "digit_tips": [round(t["geodesic_from_wrist"], 3) for t in rep["digits"]["tips"]],
                "min_gap_at_best": s["min_gap_at_best"],
                "split_depth_fraction": s["split_depth_fraction"],
                "triangles_in_region": rep["triangles_in_region"],
                "rig": rep["rig"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
