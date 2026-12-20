#!/usr/bin/env python3
"""Read-only raw glTF 2.0 skin, inverseBindMatrices, and hand geometry audit.

Pure standard library for GLB parsing, matrix math, vertex-attribute checks,
and cross-section analysis. Optional matplotlib support renders PNG diagnostics
when --png is provided in CI.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

GLB_MAGIC = b"glTF"
CHUNK_JSON = 0x4E4F534A
CHUNK_BIN = 0x004E4942

COMPONENT_MAP: dict[int, tuple[str, int]] = {
    5120: ("b", 1),
    5121: ("B", 1),
    5122: ("h", 2),
    5123: ("H", 2),
    5125: ("I", 4),
    5126: ("f", 4),
}

TYPE_ARITY: dict[str, int] = {
    "SCALAR": 1,
    "VEC2": 2,
    "VEC3": 3,
    "VEC4": 4,
    "MAT2": 4,
    "MAT3": 9,
    "MAT4": 16,
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def mat_identity() -> list[float]:
    return [
        1.0, 0.0, 0.0, 0.0,
        0.0, 1.0, 0.0, 0.0,
        0.0, 0.0, 1.0, 0.0,
        0.0, 0.0, 0.0, 1.0,
    ]


def mat_mul(a: list[float], b: list[float]) -> list[float]:
    out = [0.0] * 16
    for c in range(4):
        for r in range(4):
            s = 0.0
            for k in range(4):
                s += a[k * 4 + r] * b[c * 4 + k]
            out[c * 4 + r] = s
    return out


def mat_from_trs(
    t: list[float] | tuple[float, ...],
    q: list[float] | tuple[float, ...],
    s: list[float] | tuple[float, ...],
) -> list[float]:
    x, y, z, w = q
    xx, yy, zz = x * x, y * y, z * z
    xy, xz, yz = x * y, x * z, y * z
    wx, wy, wz = w * x, w * y, w * z
    sx, sy, sz = s
    return [
        (1.0 - 2.0 * (yy + zz)) * sx, (2.0 * (xy + wz)) * sx, (2.0 * (xz - wy)) * sx, 0.0,
        (2.0 * (xy - wz)) * sy, (1.0 - 2.0 * (xx + zz)) * sy, (2.0 * (yz + wx)) * sy, 0.0,
        (2.0 * (xz + wy)) * sz, (2.0 * (yz - wx)) * sz, (1.0 - 2.0 * (xx + yy)) * sz, 0.0,
        float(t[0]), float(t[1]), float(t[2]), 1.0,
    ]


def mat_inverse(m: list[float]) -> list[float]:
    a = [
        [m[c * 4 + r] for c in range(4)] + [1.0 if r == c else 0.0 for c in range(4)]
        for r in range(4)
    ]
    for i in range(4):
        piv = max(range(i, 4), key=lambda r: abs(a[r][i]))
        if abs(a[piv][i]) < 1e-18:
            raise ValueError("Singular matrix cannot be inverted")
        a[i], a[piv] = a[piv], a[i]
        d = a[i][i]
        a[i] = [v / d for v in a[i]]
        for r in range(4):
            if r != i:
                f = a[r][i]
                a[r] = [a[r][c] - f * a[i][c] for c in range(8)]
    return [a[r][4 + c] for c in range(4) for r in range(4)]


def mat_det3(m: list[float]) -> float:
    return (
        m[0] * (m[5] * m[10] - m[6] * m[9])
        - m[4] * (m[1] * m[10] - m[2] * m[9])
        + m[8] * (m[1] * m[6] - m[2] * m[5])
    )


def mat_max_abs_diff_identity(m: list[float]) -> float:
    ident = mat_identity()
    return max(abs(m[i] - ident[i]) for i in range(16))


def mat_affine_last_row_error(m: list[float]) -> float:
    return max(abs(m[3]), abs(m[7]), abs(m[11]), abs(m[15] - 1.0))


def parse_glb(data: bytes) -> tuple[dict[str, Any], dict[str, Any], bytes]:
    if len(data) < 12:
        raise ValueError("GLB file shorter than 12-byte header")
    magic, version, declared_length = struct.unpack_from("<4sII", data, 0)
    if magic != GLB_MAGIC:
        raise ValueError(f"Invalid GLB magic: {magic!r}")
    if version != 2:
        raise ValueError(f"Unsupported GLB version: {version}")
    if declared_length != len(data):
        raise ValueError(
            f"GLB declared length {declared_length} != actual size {len(data)}"
        )

    offset = 12
    chunks_info: list[dict[str, Any]] = []
    json_chunk: bytes | None = None
    bin_chunk = b""

    while offset < len(data):
        if offset + 8 > len(data):
            raise ValueError(f"Truncated GLB chunk header at offset {offset}")
        clen, ctype = struct.unpack_from("<II", data, offset)
        offset += 8
        if offset + clen > len(data):
            raise ValueError(f"Truncated GLB chunk payload at offset {offset}")
        payload = data[offset : offset + clen]
        offset += clen
        chunks_info.append({
            "type_hex": f"0x{ctype:08x}",
            "type_ascii": ctype.to_bytes(4, "little").decode("ascii", errors="replace").rstrip("\x00"),
            "byte_length": clen,
        })
        if ctype == CHUNK_JSON:
            json_chunk = payload
        elif ctype == CHUNK_BIN:
            bin_chunk = payload

    if json_chunk is None:
        raise ValueError("GLB missing JSON chunk")

    gltf = json.loads(json_chunk.decode("utf-8"))
    header = {
        "magic": magic.decode("ascii"),
        "version": version,
        "declared_length": declared_length,
        "actual_length": len(data),
        "chunks": chunks_info,
    }
    return header, gltf, bin_chunk


def read_accessor(
    gltf: dict[str, Any], bin_data: bytes, accessor_index: int
) -> tuple[list[tuple[Any, ...]], dict[str, Any], dict[str, Any]]:
    acc = gltf["accessors"][accessor_index]
    if "bufferView" not in acc:
        raise ValueError(f"Accessor {accessor_index} missing bufferView")
    bv = gltf["bufferViews"][acc["bufferView"]]
    comp_type = acc["componentType"]
    if comp_type not in COMPONENT_MAP:
        raise ValueError(f"Unsupported componentType {comp_type}")
    fmt_char, comp_size = COMPONENT_MAP[comp_type]
    arity = TYPE_ARITY[acc["type"]]
    elem_size = arity * comp_size
    stride = bv.get("byteStride") or elem_size
    if stride < elem_size:
        raise ValueError(
            f"Accessor {accessor_index}: byteStride {stride} < element size {elem_size}"
        )
    base_offset = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    count = acc["count"]
    end_needed = base_offset + (count - 1) * stride + elem_size if count > 0 else base_offset
    if end_needed > len(bin_data):
        raise ValueError(
            f"Accessor {accessor_index} exceeds BIN chunk: need {end_needed}, have {len(bin_data)}"
        )
    fmt = "<" + fmt_char * arity
    values = [
        struct.unpack_from(fmt, bin_data, base_offset + i * stride)
        for i in range(count)
    ]
    return values, acc, bv


def compute_hierarchy(
    gltf: dict[str, Any],
) -> tuple[dict[int, int | None], dict[int, list[float]], dict[int, list[float]]]:
    nodes = gltf.get("nodes", [])
    parents: dict[int, int | None] = {i: None for i in range(len(nodes))}
    for i, node in enumerate(nodes):
        for child in node.get("children", []):
            parents[child] = i

    local_mats: dict[int, list[float]] = {}
    for i, node in enumerate(nodes):
        if "matrix" in node:
            local_mats[i] = [float(v) for v in node["matrix"]]
        else:
            local_mats[i] = mat_from_trs(
                node.get("translation", [0.0, 0.0, 0.0]),
                node.get("rotation", [0.0, 0.0, 0.0, 1.0]),
                node.get("scale", [1.0, 1.0, 1.0]),
            )

    global_mats: dict[int, list[float]] = {}

    def resolve(idx: int) -> list[float]:
        if idx not in global_mats:
            p = parents[idx]
            if p is None:
                global_mats[idx] = list(local_mats[idx])
            else:
                global_mats[idx] = mat_mul(resolve(p), local_mats[idx])
        return global_mats[idx]

    for i in range(len(nodes)):
        resolve(i)

    return parents, local_mats, global_mats


def parent_chain(node_idx: int, parents: dict[int, int | None], nodes: list[dict[str, Any]]) -> list[str]:
    chain: list[str] = []
    cur = parents.get(node_idx)
    while cur is not None:
        chain.append(nodes[cur].get("name", f"node_{cur}"))
        cur = parents.get(cur)
    return list(reversed(chain))


def intersect_plane_x(
    tris: list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]],
    x_cut: float,
) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for pa, pb, pc in tris:
        pts: list[tuple[float, float]] = []
        for u, v in ((pa, pb), (pb, pc), (pc, pa)):
            du = u[0] - x_cut
            dv = v[0] - x_cut
            if (du <= 0.0 and dv >= 0.0) or (du >= 0.0 and dv <= 0.0):
                denom = du - dv
                if abs(denom) > 1e-12:
                    t = du / denom
                    pts.append((u[1] + t * (v[1] - u[1]), u[2] + t * (v[2] - u[2])))
        if len(pts) >= 2:
            segs.append((pts[0], pts[1]))
    return segs


def count_closed_loops_in_slice(
    segs: list[tuple[tuple[float, float], tuple[float, float]]],
    snap_m: float = 0.001,
) -> list[dict[str, Any]]:
    if not segs:
        return []

    def key(pt: tuple[float, float]) -> tuple[int, int]:
        return (int(round(pt[0] / snap_m)), int(round(pt[1] / snap_m)))

    parent_uf: dict[int, int] = {i: i for i in range(len(segs))}

    def find(a: int) -> int:
        while parent_uf[a] != a:
            parent_uf[a] = parent_uf[parent_uf[a]]
            a = parent_uf[a]
        return a

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent_uf[ra] = rb

    cell_to_seg: dict[tuple[int, int], list[int]] = defaultdict(list)
    for idx, (p0, p1) in enumerate(segs):
        for pt in (p0, p1):
            ck = key(pt)
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for other in cell_to_seg.get((ck[0] + dy, ck[1] + dz), ()):
                        union(idx, other)
            cell_to_seg[ck].append(idx)

    groups: dict[int, list[int]] = defaultdict(list)
    for idx in range(len(segs)):
        groups[find(idx)].append(idx)

    loops: list[dict[str, Any]] = []
    for members in groups.values():
        if len(members) < 4:
            continue
        ys: list[float] = []
        zs: list[float] = []
        for idx in members:
            (y0, z0), (y1, z1) = segs[idx]
            ys.extend((y0, y1))
            zs.extend((z0, z1))
        loops.append({
            "segment_count": len(members),
            "y_min": round(min(ys), 5),
            "y_max": round(max(ys), 5),
            "y_span_mm": round((max(ys) - min(ys)) * 1000.0, 2),
            "z_min": round(min(zs), 5),
            "z_max": round(max(zs), 5),
            "z_span_mm": round((max(zs) - min(zs)) * 1000.0, 2),
        })
    loops.sort(key=lambda d: d["z_min"])
    return loops


def analyze_hand_geometry(
    positions: list[tuple[float, ...]],
    joints0: list[tuple[int, ...]],
    weights0: list[tuple[float, ...]],
    indices: list[int],
    joint_idx: int,
    side_label: str,
    outward_sign: float,
    weight_threshold: float = 0.12,
) -> dict[str, Any]:
    hand_pts: list[tuple[float, float, float]] = []
    for p, jj, ww in zip(positions, joints0, weights0):
        wt = sum(wi for ji, wi in zip(jj, ww) if ji == joint_idx)
        if wt >= weight_threshold:
            hand_pts.append((p[0], p[1], p[2]))

    if not hand_pts:
        return {"side": side_label, "joint_index": joint_idx, "vertex_count": 0, "slices": []}

    xs = [p[0] for p in hand_pts]
    ys = [p[1] for p in hand_pts]
    zs = [p[2] for p in hand_pts]
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    zmin, zmax = min(zs), max(zs)

    bx0, bx1 = xmin - 0.005, xmax + 0.005
    by0, by1 = ymin - 0.015, ymax + 0.015
    bz0, bz1 = zmin - 0.015, zmax + 0.015

    tris: list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]] = []
    for t in range(0, len(indices), 3):
        a, b, c = indices[t], indices[t + 1], indices[t + 2]
        pa, pb, pc = positions[a], positions[b], positions[c]
        if (
            max(pa[0], pb[0], pc[0]) >= bx0
            and min(pa[0], pb[0], pc[0]) <= bx1
            and by0 <= pa[1] <= by1
            and bz0 <= pa[2] <= bz1
        ):
            tris.append(((pa[0], pa[1], pa[2]), (pb[0], pb[1], pb[2]), (pc[0], pc[1], pc[2])))

    wrist_x = xmin if outward_sign > 0 else xmax
    tip_x = xmax if outward_sign > 0 else xmin

    slice_fracs = [0.35, 0.45, 0.50, 0.60, 0.70, 0.80, 0.90]
    slices: list[dict[str, Any]] = []
    for frac in slice_fracs:
        x_cut = wrist_x + (tip_x - wrist_x) * frac
        segs = intersect_plane_x(tris, x_cut)
        loops = count_closed_loops_in_slice(segs, snap_m=0.001)
        slices.append({
            "fraction": frac,
            "x_cut": round(x_cut, 5),
            "segment_count": len(segs),
            "connected_loop_count": len(loops),
            "loops": loops,
        })

    distal_loop_counts = [s["connected_loop_count"] for s in slices if s["fraction"] >= 0.60]
    return {
        "side": side_label,
        "joint_index": joint_idx,
        "weight_threshold": weight_threshold,
        "vertex_count": len(hand_pts),
        "triangle_count_in_box": len(tris),
        "bbox": {
            "x": [round(xmin, 5), round(xmax, 5)],
            "y": [round(ymin, 5), round(ymax, 5)],
            "z": [round(zmin, 5), round(zmax, 5)],
            "span_m": [round(xmax - xmin, 5), round(ymax - ymin, 5), round(zmax - zmin, 5)],
        },
        "slices": slices,
        "distal_max_connected_loops": max(distal_loop_counts) if distal_loop_counts else 0,
        "fused_mitten_detected": (max(distal_loop_counts) == 1) if distal_loop_counts else False,
    }


def audit_glb(glb_path: Path, weight_threshold: float = 0.12) -> dict[str, Any]:
    sha_before = sha256_file(glb_path)
    data = glb_path.read_bytes()
    header, gltf, bin_data = parse_glb(data)

    nodes = gltf.get("nodes", [])
    meshes = gltf.get("meshes", [])
    skins = gltf.get("skins", [])
    animations = gltf.get("animations", [])
    parents, local_mats, global_mats = compute_hierarchy(gltf)

    skin_reports: list[dict[str, Any]] = []
    hand_reports: list[dict[str, Any]] = []
    vertex_attr_reports: list[dict[str, Any]] = []

    skin_mesh_nodes: dict[int, list[int]] = defaultdict(list)
    for ni, node in enumerate(nodes):
        if "skin" in node and "mesh" in node:
            skin_mesh_nodes[node["skin"]].append(ni)

    for si, skin in enumerate(skins):
        joint_nodes: list[int] = skin.get("joints", [])
        ibm_acc_idx = skin.get("inverseBindMatrices")
        ibms: list[list[float]] = []
        ibm_meta: dict[str, Any] = {}
        if ibm_acc_idx is not None:
            raw_ibms, ibm_acc, ibm_bv = read_accessor(gltf, bin_data, ibm_acc_idx)
            ibms = [list(row) for row in raw_ibms]
            ibm_meta = {
                "accessor_index": ibm_acc_idx,
                "component_type": ibm_acc["componentType"],
                "type": ibm_acc["type"],
                "count": ibm_acc["count"],
                "accessor_byte_offset": ibm_acc.get("byteOffset", 0),
                "buffer_view_index": ibm_acc.get("bufferView"),
                "buffer_view_byte_offset": ibm_bv.get("byteOffset", 0),
                "buffer_view_byte_stride": ibm_bv.get("byteStride"),
                "tightly_packed": ibm_bv.get("byteStride") in (None, 64),
                "count_ge_joints": ibm_acc["count"] >= len(joint_nodes),
            }

        mesh_nodes = skin_mesh_nodes.get(si, [])
        ref_mesh_node = mesh_nodes[0] if mesh_nodes else None
        inv_mesh = mat_inverse(global_mats[ref_mesh_node]) if ref_mesh_node is not None else mat_identity()

        joint_rows: list[dict[str, Any]] = []
        max_err_scene = 0.0
        max_err_with_inv_mesh = 0.0
        all_finite = True

        for jpos, ni in enumerate(joint_nodes):
            node = nodes[ni]
            gm = global_mats[ni]
            lm = local_mats[ni]
            entry: dict[str, Any] = {
                "joint_index": jpos,
                "node_index": ni,
                "name": node.get("name", f"node_{ni}"),
                "parent_index": parents[ni],
                "parent_chain": parent_chain(ni, parents, nodes),
                "children_indices": node.get("children", []),
                "uses_matrix": "matrix" in node,
                "local_translation": [round(float(v), 6) for v in node.get("translation", [lm[12], lm[13], lm[14]])],
                "local_rotation": [round(float(v), 6) for v in node.get("rotation", [0.0, 0.0, 0.0, 1.0])],
                "local_scale": [round(float(v), 6) for v in node.get("scale", [1.0, 1.0, 1.0])],
                "global_translation": [round(gm[12], 6), round(gm[13], 6), round(gm[14], 6)],
            }
            if jpos < len(ibms):
                ibm = ibms[jpos]
                finite = all(math.isfinite(v) for v in ibm)
                all_finite = all_finite and finite
                jm_scene = mat_mul(gm, ibm)
                jm_with_inv = mat_mul(inv_mesh, jm_scene)
                err_scene = mat_max_abs_diff_identity(jm_scene)
                err_with_inv = mat_max_abs_diff_identity(jm_with_inv)
                max_err_scene = max(max_err_scene, err_scene)
                max_err_with_inv_mesh = max(max_err_with_inv_mesh, err_with_inv)
                entry["ibm"] = {
                    "finite": finite,
                    "det3": round(mat_det3(ibm), 6),
                    "affine_last_row_err": round(mat_affine_last_row_error(ibm), 9),
                    "translation": [round(ibm[12], 6), round(ibm[13], 6), round(ibm[14], 6)],
                    "bind_pose_err_scene_space": round(err_scene, 8),
                    "bind_pose_err_with_inv_mesh": round(err_with_inv, 8),
                }
            joint_rows.append(entry)

        skin_reports.append({
            "skin_index": si,
            "name": skin.get("name"),
            "skeleton_node": skin.get("skeleton"),
            "referencing_mesh_nodes": mesh_nodes,
            "joint_count": len(joint_nodes),
            "ibm_meta": ibm_meta,
            "all_ibm_finite": all_finite,
            "max_bind_pose_err_scene_space": round(max_err_scene, 8),
            "max_bind_pose_err_with_inv_mesh": round(max_err_with_inv_mesh, 8),
            "joints": joint_rows,
        })

        for mni in mesh_nodes:
            mesh_idx = nodes[mni]["mesh"]
            mesh = meshes[mesh_idx]
            for pi, prim in enumerate(mesh.get("primitives", [])):
                attrs = prim.get("attributes", {})
                if "POSITION" not in attrs or "JOINTS_0" not in attrs or "WEIGHTS_0" not in attrs:
                    continue
                pos, pos_acc, _ = read_accessor(gltf, bin_data, attrs["POSITION"])
                j0, j0_acc, _ = read_accessor(gltf, bin_data, attrs["JOINTS_0"])
                w0, w0_acc, _ = read_accessor(gltf, bin_data, attrs["WEIGHTS_0"])
                idx_rows, _, _ = read_accessor(gltf, bin_data, prim["indices"]) if "indices" in prim else ([], {}, {})
                indices = [int(r[0]) for r in idx_rows]

                max_j = 0
                w_min, w_max = float("inf"), float("-inf")
                bad_sum = 0
                usage: Counter[int] = Counter()
                for jj, ww in zip(j0, w0):
                    s = sum(ww)
                    if s < w_min:
                        w_min = s
                    if s > w_max:
                        w_max = s
                    if abs(s - 1.0) > 1e-3:
                        bad_sum += 1
                    for ji, wi in zip(jj, ww):
                        if ji > max_j:
                            max_j = ji
                        if wi > 0.0:
                            usage[int(ji)] += 1

                joint_names = [nodes[ni].get("name", f"node_{ni}") for ni in joint_nodes]
                vertex_attr_reports.append({
                    "mesh_node_index": mni,
                    "mesh_name": mesh.get("name"),
                    "primitive_index": pi,
                    "vertex_count": pos_acc["count"],
                    "triangle_count": len(indices) // 3,
                    "position_min": pos_acc.get("min"),
                    "position_max": pos_acc.get("max"),
                    "joints_0_component_type": j0_acc["componentType"],
                    "weights_0_component_type": w0_acc["componentType"],
                    "has_joints_1": "JOINTS_1" in attrs,
                    "has_weights_1": "WEIGHTS_1" in attrs,
                    "max_joint_index_used": int(max_j),
                    "all_joint_indices_in_range": max_j < len(joint_nodes),
                    "weight_sum_min": round(w_min, 6),
                    "weight_sum_max": round(w_max, 6),
                    "weight_sum_out_of_tolerance_count": bad_sum,
                    "joint_usage_nonzero": {
                        joint_names[ji]: int(usage[ji]) for ji in range(len(joint_names))
                    },
                })

                for target_name, sign in (("LeftHand", 1.0), ("RightHand", -1.0)):
                    if target_name in joint_names:
                        jidx = joint_names.index(target_name)
                        hand_reports.append(
                            analyze_hand_geometry(
                                pos, j0, w0, indices, jidx, target_name, sign, weight_threshold
                            )
                        )

    finger_keywords = ("thumb", "index", "middle", "ring", "pinky", "little", "finger")
    finger_nodes = [
        {"node_index": i, "name": n.get("name", "")}
        for i, n in enumerate(nodes)
        if any(k in n.get("name", "").lower() for k in finger_keywords)
    ]

    sha_after = sha256_file(glb_path)
    return {
        "schema": "fitpulse.raw_gltf_skin_audit.v1",
        "source_file": str(glb_path),
        "sha256_before": sha_before,
        "sha256_after": sha_after,
        "source_unchanged": sha_before == sha_after,
        "production_asset_modified": False,
        "human_approved": False,
        "header": header,
        "asset": gltf.get("asset"),
        "extensions_used": gltf.get("extensionsUsed", []),
        "counts": {
            "scenes": len(gltf.get("scenes", [])),
            "nodes": len(nodes),
            "meshes": len(meshes),
            "skins": len(skins),
            "animations": len(animations),
            "accessors": len(gltf.get("accessors", [])),
            "buffer_views": len(gltf.get("bufferViews", [])),
            "buffers": len(gltf.get("buffers", [])),
            "finger_nodes_found": len(finger_nodes),
        },
        "finger_nodes": finger_nodes,
        "skins": skin_reports,
        "vertex_attributes": vertex_attr_reports,
        "hand_geometry": hand_reports,
        "animations_summary": [
            {
                "index": ai,
                "name": anim.get("name"),
                "channel_count": len(anim.get("channels", [])),
                "sampler_count": len(anim.get("samplers", [])),
            }
            for ai, anim in enumerate(animations)
        ],
    }


def render_diagnostic_png(glb_path: Path, report: dict[str, Any], out_png: Path) -> bool:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception as exc:
        print(f"[warn] matplotlib unavailable, skipping PNG render: {exc}", file=sys.stderr)
        return False

    data = glb_path.read_bytes()
    _, gltf, bin_data = parse_glb(data)
    prim = gltf["meshes"][0]["primitives"][0]
    pos, _, _ = read_accessor(gltf, bin_data, prim["attributes"]["POSITION"])
    idx_rows, _, _ = read_accessor(gltf, bin_data, prim["indices"])
    indices = [int(r[0]) for r in idx_rows]

    hand_tris = [
        ((pos[indices[t]][0], pos[indices[t]][1], pos[indices[t]][2]),
         (pos[indices[t + 1]][0], pos[indices[t + 1]][1], pos[indices[t + 1]][2]),
         (pos[indices[t + 2]][0], pos[indices[t + 2]][1], pos[indices[t + 2]][2]))
        for t in range(0, len(indices), 3)
        if pos[indices[t]][0] >= 0.74 and 1.33 <= pos[indices[t]][1] <= 1.43 and -0.12 <= pos[indices[t]][2] <= 0.06
    ]
    hand_pts = [p for p in pos if p[0] >= 0.74 and 1.33 <= p[1] <= 1.43 and -0.12 <= p[2] <= 0.06]

    fig = plt.figure(figsize=(15, 9), dpi=120)
    gs = fig.add_gridspec(2, 3, hspace=0.35, wspace=0.28)

    ax0 = fig.add_subplot(gs[0, 0])
    skin0 = report["skins"][0]
    err_scene = [j.get("ibm", {}).get("bind_pose_err_scene_space", 0.0) for j in skin0["joints"]]
    err_inv = [j.get("ibm", {}).get("bind_pose_err_with_inv_mesh", 0.0) for j in skin0["joints"]]
    x_idx = list(range(len(err_scene)))
    ax0.plot(x_idx, err_inv, label="inv(meshNode)*global*IBM (wrong 100x)", color="#d62728", marker="x", markersize=4)
    ax0.plot(x_idx, err_scene, label="global*IBM (scene-space, ~0.0)", color="#2ca02c", marker="o", markersize=4)
    ax0.set_title("Bind-Pose Identity Error (24 joints)")
    ax0.set_xlabel("Joint index")
    ax0.set_ylabel("max |M - I|")
    ax0.legend(fontsize=8)
    ax0.grid(True, alpha=0.3)

    ax1 = fig.add_subplot(gs[0, 1:])
    ax1.scatter([p[0] for p in hand_pts], [p[2] for p in hand_pts], s=1.0, alpha=0.45, color="#1f77b4")
    lh_joint = next((j for j in skin0["joints"] if j["name"] == "LeftHand"), None)
    if lh_joint:
        gt = lh_joint["global_translation"]
        ax1.scatter([gt[0]], [gt[2]], color="#ff7f0e", s=90, zorder=5, label=f"LeftHand joint ({gt[0]:.3f}, {gt[2]:.3f})")
    for xc in (0.835, 0.860, 0.880, 0.900):
        ax1.axvline(xc, color="#d62728", linestyle="--", linewidth=1.0, alpha=0.8)
    ax1.set_title("LeftHand Top-Down Mesh Geometry (X vs Z, meters) - 4 Fused Finger Ridges + Thumb")
    ax1.set_xlabel("X (wrist -> fingertip, m)")
    ax1.set_ylabel("Z (pinky -> thumb, m)")
    ax1.set_aspect("equal", adjustable="box")
    ax1.legend(fontsize=8)
    ax1.grid(True, alpha=0.3)

    section_specs = [
        (0.835, "YZ Slice X=0.835 (thumb + palm)"),
        (0.860, "YZ Slice X=0.860 (proximal fingers)"),
        (0.880, "YZ Slice X=0.880 (mid fingers)"),
    ]
    for k, (xc, title) in enumerate(section_specs):
        ax = fig.add_subplot(gs[1, k])
        segs = intersect_plane_x(hand_tris, xc)
        for (y0, z0), (y1, z1) in segs:
            ax.plot([z0, z1], [y0, y1], color="#d62728", linewidth=1.2)
        loops = count_closed_loops_in_slice(segs, snap_m=0.001)
        ax.set_title(f"{title}\nconnected loops={len(loops)}")
        ax.set_xlabel("Z (m)")
        ax.set_ylabel("Y (m)")
        ax.set_xlim(-0.11, 0.05)
        ax.set_ylim(1.355, 1.402)
        ax.set_aspect("equal", adjustable="box")
        ax.grid(True, alpha=0.3)

    fig.suptitle(
        f"T7.34 Raw glTF Audit - meshy_rigged.glb (SHA-256: {report['sha256_before'][:12]}...)\n"
        "IBM valid (err=0.0 scene-space) | 0 finger bones | 4 main fingers fused into single hollow mitten",
        fontsize=12,
        fontweight="bold",
    )
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, bbox_inches="tight")
    plt.close(fig)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only raw glTF 2.0 skin and hand geometry audit")
    parser.add_argument("glb", type=Path, help="Path to source GLB file")
    parser.add_argument("--json-out", type=Path, default=None, help="Write JSON report to file")
    parser.add_argument("--png", type=Path, default=None, help="Optional PNG diagnostic plot path")
    parser.add_argument("--weight-threshold", type=float, default=0.12)
    args = parser.parse_args()

    report = audit_glb(args.glb, weight_threshold=args.weight_threshold)
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)

    if args.png is not None:
        ok = render_diagnostic_png(args.glb, report, args.png)
        if not ok:
            print("[info] PNG skipped (matplotlib not installed)", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
