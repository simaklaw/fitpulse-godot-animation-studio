"""T7.43 stage 2: serialize the in-memory grafted rig to a binary GLB.

The artefact is written OUTSIDE the repository (default $TMPDIR) and is
never committed: intermediate GLBs belong to Cloudflare R2 (AGENTS.md #5).
Rigid companions (finger nodes) are decomposed to TRS because Blender/Godot
animators expect TRS; the recomposition error is asserted < 1e-6.
Unused body vertices are compacted; original body vertices keep their UV
(shared Meshy texture atlas), grafted hand vertices get a neutral corner
UV (they ship with the plain material, not the photo atlas). Video textures
from the production file are never embedded.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import struct
import tempfile

import audit_raw_gltf_skin as raw
from exportable_rig import quat_from_matrix
from hand_graft import ROOT, SHA, Sandbox, require

GLB_MAGIC = 0x46546C67
CHUNK_JSON = 0x4E4F534A
CHUNK_BIN = 0x004E4942


def decompose(matrix):
    """Return (translation, quaternion, scale) for a rigid+uniform-scale matrix."""
    scale = [math.sqrt(matrix[k] ** 2 + matrix[k+1] ** 2 + matrix[k+2] ** 2) for k in (0, 4, 8)]
    require(min(scale) > 1e-12, "singular node matrix")
    require(max(scale) - min(scale) < 1e-5, "non-uniform node scale cannot decompose")
    mean = sum(scale) / 3.0
    rotation = list(matrix)
    for col, factor in zip((0, 4, 8), scale):
        for row in range(3):
            rotation[col+row] /= factor
    quat = quat_from_matrix(rotation)
    rebuilt = raw.mat_from_trs(matrix[12:15], list(quat), [mean] * 3)
    error = max(abs(a - b) for a, b in zip(rebuilt, matrix))
    require(error < 1e-6, "TRS recomposition error " + str(error))
    return list(matrix[12:15]), list(quat), [mean] * 3


def face_normals(points, faces):
    normals = [[0.0, 0.0, 0.0] for _ in points]
    for a, b, c in faces:
        u = [points[b][k] - points[a][k] for k in range(3)]
        v = [points[c][k] - points[a][k] for k in range(3)]
        n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
        for index in (a, b, c):
            for k in range(3):
                normals[index][k] += n[k]
    result = []
    for n in normals:
        length = math.hypot(*n)
        result.append(tuple(x / length for x in n) if length else (0.0, 1.0, 0.0))
    return result


def pack(rows, fmt):
    flat = [value for row in rows for value in row]
    return struct.pack("<" + fmt * len(flat), *flat)


def align4(data: bytearray):
    while len(data) % 4:
        data.append(0)
    return data


def build_glb(profile: str = "Female") -> tuple[bytes, dict]:
    model = Sandbox(profile)
    require(hashlib.sha256((ROOT / "characters/meshy/meshy_rigged.glb").read_bytes()).hexdigest() == SHA, "source SHA")
    used = sorted(model.used)
    remap = {old: new for new, old in enumerate(used)}
    points = [model.points[i] for i in used]
    faces = [tuple(remap[i] for i in face) for face in model.faces]
    normals = face_normals(points, faces)
    # UV: original body indices keep the atlas UV; appended vertices clip-cut or
    # donor geometry share a neutral corner outside the painted atlas.
    prim = model.doc["meshes"][0]["primitives"][0]
    uv_src = raw.read_accessor(model.doc, model.buffer, prim["attributes"]["TEXCOORD_0"])[0]
    uvs = [uv_src[i] if i < len(uv_src) else (0.0, 0.0) for i in used]
    skin_rows = []
    for i in used:
        row = sorted(model.weights[i].items(), key=lambda pair: -pair[1])[:4]
        total = sum(w for _, w in row)
        joints = tuple(j for j, _ in row) + (0,) * (4 - len(row))
        weights = tuple(w / total for _, w in row) + (0.0,) * (4 - len(row))
        skin_rows.append((joints, weights))
    # Nodes: deep copy, strip animations/materials later; finger matrix nodes -> TRS.
    def round_floats(value):
        if isinstance(value, float):
            return round(value, 8)
        if isinstance(value, list):
            return [round_floats(v) for v in value]
        if isinstance(value, dict):
            return {k: round_floats(v) for k, v in value.items()}
        return value
    nodes = round_floats(copy.deepcopy(model.doc["nodes"]))
    decomposed = 0
    for node in nodes:
        if "matrix" in node:
            t, q, s = decompose(node.pop("matrix"))
            node["translation"] = [round(v, 8) for v in t]
            node["rotation"] = [round(v, 8) for v in q]
            node["scale"] = [round(v, 8) for v in s]
            decomposed += 1
    bin_data = bytearray()
    accessors, views = [], []

    def add_rows(rows, fmt, type_name, component, with_bounds=False):
        align4(bin_data)
        data = pack(rows, fmt)
        views.append({"buffer": 0, "byteOffset": len(bin_data), "byteLength": len(data)})
        accessor = {"bufferView": len(views) - 1, "componentType": component, "count": len(rows), "type": type_name}
        if with_bounds:
            accessor["min"] = [round(min(row[k] for row in rows), 6) for k in range(3)]
            accessor["max"] = [round(max(row[k] for row in rows), 6) for k in range(3)]
        bin_data.extend(data)
        accessors.append(accessor)
        return len(accessors) - 1
    pos_acc = add_rows(points, "f", "VEC3", 5126, with_bounds=True)
    nrm_acc = add_rows(normals, "f", "VEC3", 5126)
    uv_acc = add_rows(uvs, "f", "VEC2", 5126)
    j_acc = add_rows([row[0] for row in skin_rows], "B", "VEC4", 5121)
    w_acc = add_rows([row[1] for row in skin_rows], "f", "VEC4", 5126)
    align4(bin_data)
    index_data = pack([tuple(face) for face in faces], "I")
    views.append({"buffer": 0, "byteOffset": len(bin_data), "byteLength": len(index_data)})
    accessors.append({"bufferView": len(views) - 1, "componentType": 5125, "count": len(faces) * 3, "type": "SCALAR"})
    idx_acc = len(accessors) - 1
    bin_data.extend(index_data)
    align4(bin_data)
    ibm_data = struct.pack("<" + "f" * 16 * len(model.ibm), *[v for m in model.ibm for v in m])
    views.append({"buffer": 0, "byteOffset": len(bin_data), "byteLength": len(ibm_data)})
    accessors.append({"bufferView": len(views) - 1, "componentType": 5126, "count": len(model.ibm), "type": "MAT4"})
    ibm_acc = len(accessors) - 1
    bin_data.extend(ibm_data)
    align4(bin_data)
    gltf = {
        "asset": {"generator": "fitpulse T7.43 export_glb (stdlib)", "version": "2.0"},
        "scene": 0,
        "scenes": copy.deepcopy(model.doc.get("scenes", [{"nodes": [25]}])),
        "nodes": nodes,
        "meshes": [{"name": "char1_grafted", "primitives": [{
            "attributes": {"POSITION": pos_acc, "NORMAL": nrm_acc, "TEXCOORD_0": uv_acc,
                            "JOINTS_0": j_acc, "WEIGHTS_0": w_acc},
            "indices": idx_acc, "material": 0, "mode": 4}]}],
        "materials": [{"name": "fitpulse_graft_preview", "doubleSided": True,
                        "pbrMetallicRoughness": {"baseColorFactor": [0.72, 0.62, 0.55, 1.0],
                                                  "metallicFactor": 0.0, "roughnessFactor": 0.85}}],
        "skins": [{"name": model.doc["skins"][0].get("name", "Armature"),
                    "inverseBindMatrices": ibm_acc, "joints": list(model.doc["skins"][0]["joints"])}],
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
    stats = {"donor": profile, "vertices": len(points), "triangles": len(faces),
             "joints": len(model.palette), "nodes": len(nodes), "decomposed_nodes": decomposed,
             "bytes": len(glb), "sha256": hashlib.sha256(glb).hexdigest(),
             "bind_error": model.error, "used_original_vertices": sum(1 for i in used if i < len(uv_src))}
    return glb, stats


def write_glb(profile: str = "Female") -> tuple[str, dict]:
    glb, stats = build_glb(profile)
    out_dir = os.environ.get("FITPULSE_GLB_OUT") or tempfile.gettempdir()
    try:
        require(os.path.realpath(out_dir) != os.path.realpath(str(ROOT)) and
                not os.path.realpath(out_dir).startswith(os.path.realpath(str(ROOT)) + os.sep),
                "GLB output must live outside the repository")
    except ValueError:
        raise
    path = os.path.join(out_dir, "fitpulse_meshy_hands_" + profile.lower() + ".glb")
    with open(path, "wb") as handle:
        handle.write(glb)
    return path, stats


if __name__ == "__main__":
    written, info = write_glb()
    print(written)
    print(json.dumps(info, indent=1))
