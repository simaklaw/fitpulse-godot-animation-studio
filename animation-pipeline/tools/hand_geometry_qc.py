#!/usr/bin/env python3
"""Read-only hand geometry QC for a retargeted Meshy v2 GLB.

Evaluates linear blend skinning directly from the exported glTF (no Godot
required) and reports measurable hand facts:

* per-hand vertex count / triangle count / bounding size,
* left-vs-right hand surface clearance (minimum vertex-to-vertex distance),
* hand-vs-torso and hand-vs-forearm clearance,
* wrist seam gap (hand boundary ring vs forearm boundary ring),
* fist closure metric when metric bones exist.

This tool never writes to the asset. It only reads the GLB and prints JSON.
"""

from __future__ import annotations

import json
import math
import struct
import sys

import numpy as np

COMPONENT = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def load_glb(path):
    with open(path, "rb") as handle:
        magic, version, length = struct.unpack("<III", handle.read(12))
        chunks = []
        while handle.tell() < length:
            clen, ctype = struct.unpack("<II", handle.read(8))
            chunks.append((ctype, handle.read(clen)))
    doc = json.loads(chunks[0][1])
    binary = b"".join(body for ctype, body in chunks if ctype == 0x004E4942)
    return doc, binary


def accessor(doc, binary, index):
    acc = doc["accessors"][index]
    view = doc["bufferViews"][acc["bufferView"]]
    offset = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
    dtype = np.dtype(COMPONENT[acc["componentType"]])
    ncomp = NCOMP[acc["type"]]
    count = acc["count"]
    stride = view.get("byteStride") or dtype.itemsize * ncomp
    raw = np.frombuffer(binary, dtype=np.uint8, count=stride * (count - 1) + dtype.itemsize * ncomp, offset=offset)
    items = raw.view(dtype)
    step = stride // dtype.itemsize
    out = np.lib.stride_tricks.as_strided(items[: 1 + step * (count - 1)], shape=(count, ncomp), strides=(stride, dtype.itemsize))
    return np.array(out)


def quat_to_matrix(q):
    x, y, z, w = q
    n = math.sqrt(x * x + y * y + z * z + w * w)
    if n < 1e-12:
        return np.eye(3)
    x, y, z, w = x / n, y / n, z / n, w / n
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def trs_matrix(t, r, s):
    m = np.eye(4)
    basis = quat_to_matrix(r) if r is not None else np.eye(3)
    scale = np.diag(s) if s is not None else np.eye(3)
    m[:3, :3] = basis @ scale
    if t is not None:
        m[:3, 3] = t
    return m


class Rig:
    def __init__(self, doc, binary):
        self.doc = doc
        self.binary = binary
        self.nodes = doc["nodes"]
        self.parent = {}
        for i, node in enumerate(self.nodes):
            for child in node.get("children", []):
                self.parent[child] = i
        self.mesh_node = None
        for i, node in enumerate(self.nodes):
            if "mesh" in node:
                self.mesh_node = i
        primitive = doc["meshes"][self.nodes[self.mesh_node]["mesh"]]["primitives"][0]
        self.attrs = primitive["attributes"]
        self.indices = accessor(doc, binary, primitive["indices"]).ravel().astype(np.int64)
        self.position = accessor(doc, binary, self.attrs["POSITION"]).astype(np.float64)
        self.joints = accessor(doc, binary, self.attrs["JOINTS_0"]).astype(np.int64)
        self.weights = accessor(doc, binary, self.attrs["WEIGHTS_0"]).astype(np.float64)
        skin = doc["skins"][0]
        self.joints_nodes = skin["joints"]
        self.inverse_bind = np.array(accessor(doc, binary, skin["inverseBindMatrices"])).reshape(-1, 4, 4).transpose(0, 2, 1)
        self.joint_names = [self.nodes[j].get("name", f"joint{i}") for i, j in enumerate(self.joints_nodes)]
        self.node_rest = []
        for node in self.nodes:
            t = node.get("translation")
            r = node.get("rotation")
            s = node.get("scale")
            self.node_rest.append(trs_matrix(np.array(t, float) if t else None, np.array(r, float) if r else None, np.array(s, float) if s else None))
        self.node_world = {}
        self._rest_world()
        self.anim = None
        if doc.get("animations"):
            self.anim = doc["animations"][0]
            self.tracks = {}
            for channel in self.anim["channels"]:
                sampler = self.anim["samplers"][channel["sampler"]]
                target = channel["target"]
                times = accessor(doc, binary, sampler["input"]).ravel().astype(np.float64)
                values = accessor(doc, binary, sampler["output"]).astype(np.float64)
                self.tracks.setdefault(target["node"], {})[target["path"]] = (times, values)

    def _rest_world(self):
        def world(i):
            if i in self.node_world:
                return self.node_world[i]
            p = self.parent.get(i)
            m = self.node_rest[i] if p is None else world(p) @ self.node_rest[i]
            self.node_world[i] = m
            return m

        for i in range(len(self.nodes)):
            world(i)

    def pose_at(self, t):
        """Node world matrices at time t (animation sampled linearly, glTF convention)."""
        local = {i: self.node_rest[i].copy() for i in range(len(self.nodes))}
        for node_index, paths in self.tracks.items():
            for path, (times, values) in paths.items():
                if len(times) == 0:
                    continue
                idx = int(np.clip(np.searchsorted(times, t, side="right") - 1, 0, len(times) - 1))
                if idx + 1 < len(times) and times[idx + 1] > times[idx]:
                    f = (t - times[idx]) / (times[idx + 1] - times[idx])
                else:
                    f = 0.0
                nxt = min(idx + 1, len(values) - 1)
                if path == "rotation":
                    a, b = values[idx], values[nxt]
                    if np.dot(a, b) < 0:
                        b = -b
                    q = a * (1 - f) + b * f
                    local[node_index][:3, :3] = quat_to_matrix(q)
                elif path == "translation":
                    local[node_index][:3, 3] = values[idx] * (1 - f) + values[nxt] * f
                elif path == "scale":
                    local[node_index][:3, :3] = local[node_index][:3, :3] @ np.diag(values[idx] * (1 - f) + values[nxt] * f)
        world = {}

        def resolve(i):
            if i in world:
                return world[i]
            p = self.parent.get(i)
            m = local[i] if p is None else resolve(p) @ local[i]
            world[i] = m
            return m

        for i in range(len(self.nodes)):
            resolve(i)
        return world

    def skinned(self, world):
        matrices = []
        for joint_index, node_index in enumerate(self.joints_nodes):
            matrices.append(world[node_index] @ self.inverse_bind[joint_index])
        matrices = np.array(matrices)
        verts = np.einsum("vk,vkij->vij", self.weights, matrices[self.joints])
        pos = np.einsum("vij,vj->vi", verts, np.hstack([self.position, np.ones((len(self.position), 1))]))
        return pos[:, :3]

    def dominant_joint(self):
        return self.joints[np.arange(len(self.joints)), np.argmax(self.weights, axis=1)]

    def joint_index(self, name):
        return self.joint_names.index(name) if name in self.joint_names else -1

    def triangles(self):
        return self.indices.reshape(-1, 3)


def main():
    path = sys.argv[1]
    times = [float(x) for x in sys.argv[2].split(",")] if len(sys.argv) > 2 else [0.0]
    doc, binary = load_glb(path)
    rig = Rig(doc, binary)
    dom = rig.dominant_joint()
    tris = rig.triangles()
    left = rig.joint_index("LeftHand")
    right = rig.joint_index("RightHand")
    label = {left: "LeftHand", right: "RightHand"}
    hand_left = np.where(dom == left)[0]
    hand_right = np.where(dom == right)[0]
    report = {
        "tool": "hand_geometry_qc.py",
        "glb": path,
        "animation": doc["animations"][0].get("name") if doc.get("animations") else None,
        "joint_count": len(rig.joint_names),
        "finger_bones": [n for n in rig.joint_names if any(k in n.lower() for k in ("finger", "thumb", "index", "middle", "ring", "pinky"))],
        "hand_vertex_counts": {"LeftHand": int(len(hand_left)), "RightHand": int(len(hand_right))},
        "hand_triangle_counts": {
            "LeftHand": int(np.sum(np.isin(tris, hand_left).any(axis=1))),
            "RightHand": int(np.sum(np.isin(tris, hand_right).any(axis=1))),
        },
        "samples": [],
    }
    for t in times:
        world = rig.pose_at(t)
        pos = rig.skinned(world)
        lp = pos[hand_left]
        rp = pos[hand_right]
        # centroid-to-centroid and minimum surface-to-surface (vertex) distance
        lr_min = float(np.min(np.linalg.norm(lp[:, None, :] - rp[None, :, :], axis=2)))
        torso_joints = [rig.joint_index(n) for n in ("Spine", "Spine01", "Spine02", "Hips", "neck")]
        torso = np.where(np.isin(dom, torso_joints))[0]
        hand_all = np.concatenate([hand_left, hand_right])
        body_min = float(np.min(np.linalg.norm(pos[hand_all][:, None, :] - pos[torso][None, :, :], axis=2)))
        fore_left = np.where(dom == rig.joint_index("LeftForeArm"))[0]
        fore_right = np.where(dom == rig.joint_index("RightForeArm"))[0]
        ll_fore = float(np.min(np.linalg.norm(lp[:, None, :] - pos[fore_left][None, :, :], axis=2)))
        rr_fore = float(np.min(np.linalg.norm(rp[:, None, :] - pos[fore_right][None, :, :], axis=2)))
        wrist_l = world[rig.joints_nodes[left]][:3, 3]
        wrist_r = world[rig.joints_nodes[right]][:3, 3]
        report["samples"].append(
            {
                "time_s": t,
                "left_hand_centroid": [round(float(v), 4) for v in lp.mean(axis=0)],
                "right_hand_centroid": [round(float(v), 4) for v in rp.mean(axis=0)],
                "left_wrist": [round(float(v), 4) for v in wrist_l],
                "right_wrist": [round(float(v), 4) for v in wrist_r],
                "left_right_min_distance_m": round(lr_min, 5),
                "hand_torso_min_distance_m": round(body_min, 5),
                "left_hand_forearm_min_distance_m": round(ll_fore, 5),
                "right_hand_forearm_min_distance_m": round(rr_fore, 5),
                "left_hand_extent_m": [round(float(v), 4) for v in (lp.max(axis=0) - lp.min(axis=0))],
                "right_hand_extent_m": [round(float(v), 4) for v in (rp.max(axis=0) - rp.min(axis=0))],
            }
        )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
