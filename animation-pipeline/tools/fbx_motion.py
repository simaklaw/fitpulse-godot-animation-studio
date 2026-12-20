"""Read-only parser for SportDemoAnimPack binary FBX animations (no Blender/Godot needed).

Outputs the same pose structure as hand_motion.cjs --pose so the existing Capture /
LimbFitRig pipeline can consume .fbx motion directly, without writing licensed keys
to the repository (JSON goes to stdout only when requested).

Coordinate convention matches Godot 4.7 FBX import observed in the four .scn captures:
- root bone rest = -90 deg rotation around X (FBX Z-up -> Godot Y-up);
- bone local translations are FBX cm / 100 (metres), axes unchanged;
- Euler angles use order Z*Y*X (q = qz * qy * qx), verified against .scn captures.
"""
from __future__ import annotations

import argparse
import json
import math
import struct
import sys
import zlib
from pathlib import Path

FBX_TIME_UNIT = 46186158000.0
ROOT_REST_QUAT = (-0.7071067811865475, 0.0, 0.0, 0.7071067811865475)


def _read_prop(buf, pos):
    t = chr(buf[pos]); pos += 1
    if t == "Y": return struct.unpack_from("<h", buf, pos)[0], pos + 2
    if t == "C": return bool(buf[pos]), pos + 1
    if t == "I": return struct.unpack_from("<i", buf, pos)[0], pos + 4
    if t == "F": return struct.unpack_from("<f", buf, pos)[0], pos + 4
    if t == "D": return struct.unpack_from("<d", buf, pos)[0], pos + 8
    if t == "L": return struct.unpack_from("<q", buf, pos)[0], pos + 8
    if t in "fdlib":
        n, enc, clen = struct.unpack_from("<III", buf, pos); pos += 12
        raw = buf[pos:pos + clen]; pos += clen
        if enc == 1: raw = zlib.decompress(raw)
        fmt = {"f": "f", "d": "d", "l": "q", "i": "i", "b": "b"}[t]
        return list(struct.unpack("<" + fmt * n, raw)), pos
    if t in "SR":
        n = struct.unpack_from("<I", buf, pos)[0]; pos += 4
        raw = buf[pos:pos + n]; pos += n
        return (raw.decode("utf-8", "replace") if t == "S" else raw), pos
    raise ValueError("unknown FBX property type " + t)


def _parse_node(data, pos, end):
    if pos + 13 <= end and data[pos:pos + 13] == b"\x00" * 13:
        return None, pos + 13
    end_off, num_props, _prop_len = struct.unpack_from("<III", data, pos); pos += 12
    name_len = data[pos]; pos += 1
    name = data[pos:pos + name_len].decode("utf-8", "replace"); pos += name_len
    props = []
    for _ in range(num_props):
        val, pos = _read_prop(data, pos); props.append(val)
    children = []
    while pos < end_off:
        child, pos = _parse_node(data, pos, end_off)
        if child is None: break
        children.append(child)
    return {"name": name, "props": props, "children": children}, end_off


def _load_tree(path):
    data = Path(path).read_bytes()
    if not data.startswith(b"Kaydara FBX Binary"):
        raise ValueError("not a binary FBX: " + str(path))
    top = {}
    pos = 27
    while pos < len(data) - 13:
        node, pos = _parse_node(data, pos, len(data))
        if node is None: break
        top[node["name"]] = node
    return top


def _kids(node, name):
    return [c for c in node["children"] if c["name"] == name]


def _qmul(a, b):
    ax, ay, az, aw = a; bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz)


def euler_to_quat(euler_deg):
    """FBX Z*Y*X Euler (degrees) to quaternion (x, y, z, w)."""
    x, y, z = [math.radians(v) * 0.5 for v in euler_deg]
    qx = (math.sin(x), 0.0, 0.0, math.cos(x))
    qy = (0.0, math.sin(y), 0.0, math.cos(y))
    qz = (0.0, 0.0, math.sin(z), math.cos(z))
    return _qmul(_qmul(qz, qy), qx)


def _sample_axis(kt, kv, t):
    if not kt: return 0.0
    lo, hi = 0, len(kt) - 1
    if t <= kt[0]: return kv[0]
    if t >= kt[-1]: return kv[-1]
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if kt[mid] <= t: lo = mid
        else: hi = mid
    t0, t1 = kt[lo], kt[hi]
    f = (t - t0) / (t1 - t0) if t1 > t0 else 0.0
    return kv[lo] + f * (kv[hi] - kv[lo])


def parse_fbx(path):
    top = _load_tree(path)
    objects = top["Objects"]
    models = {}
    curve_nodes = {}
    curves = {}
    for c in objects["children"]:
        if c["name"] == "Model":
            uid = c["props"][0]
            name = c["props"][1].split("\x00")[0]
            mtype = c["props"][2] if len(c["props"]) > 2 else ""
            props = {}
            p70 = _kids(c, "Properties70")
            if p70:
                for p in p70[0]["children"]:
                    if p["name"] == "P":
                        props[p["props"][0]] = p["props"][4:]
            models[uid] = {"name": name, "type": mtype, "props": props}
        elif c["name"] == "AnimationCurveNode":
            curve_nodes[c["props"][0]] = True
        elif c["name"] == "AnimationCurve":
            kt = kv = None
            for ch in c["children"]:
                if ch["name"] == "KeyTime": kt = ch["props"][0]
                elif ch["name"] == "KeyValueFloat": kv = ch["props"][0]
            curves[c["props"][0]] = (kt, kv)
    parent_id = {}
    cn_to_model = {}
    curve_to_cn = {}
    for c in top.get("Connections", {"children": []})["children"]:
        if c["name"] != "C": continue
        typ = c["props"][0]
        child, par = c["props"][1], c["props"][2]
        prop = c["props"][3] if len(c["props"]) > 3 else None
        if typ == "OO":
            if child in models and par in models and models[par]["type"] in ("Root", "LimbNode", "Null"):
                parent_id[child] = par
        elif typ == "OP":
            if child in curve_nodes and par in models:
                cn_to_model[child] = (par, prop)
            elif child in curves and par in curve_nodes:
                curve_to_cn[child] = (par, prop)
    tracks = {}
    for cid, (mid, prop) in cn_to_model.items():
        name = models[mid]["name"]
        axes = {}
        for curve_id, (cn_id, axis) in curve_to_cn.items():
            if cn_id == cid:
                axes[axis] = curves[curve_id]
        if axes:
            tracks.setdefault(name, {})[prop] = axes

    bones = {}
    for uid, info in models.items():
        name = info["name"]
        if info["type"] not in ("Root", "LimbNode", "Null"):
            continue
        props = info["props"]
        tr = props.get("Lcl Translation", [0.0, 0.0, 0.0])
        ro = props.get("Lcl Rotation", [0.0, 0.0, 0.0])
        if name == "root":
            rest = list(ROOT_REST_QUAT)
            origin = [0.0, 0.0, 0.0]
        else:
            rest = list(euler_to_quat(ro))
            origin = [tr[0] / 100.0, tr[1] / 100.0, tr[2] / 100.0]
        parent = None
        pid = parent_id.get(uid)
        if pid in models and models[pid]["type"] in ("Root", "LimbNode", "Null"):
            parent = models[pid]["name"]
        bones[name] = {"rest": rest, "origin": origin}
        if parent is not None:
            bones[name]["parent"] = parent
    # Drop non-bone mesh/root helper models that are not parents of any bone
    valid = set(bones)
    changed = True
    while changed:
        changed = False
        for name in list(valid):
            par = bones[name].get("parent")
            if par is not None and par not in valid:
                valid.discard(name); changed = True
    for name in list(bones):
        if name not in valid: del bones[name]

    rotations = {}
    positions = {}
    duration = 0.0
    for name in bones:
        if name == "root":
            continue
        tr = tracks.get(name, {})
        rest = bones[name]["rest"]
        origin = bones[name]["origin"]
        rot_axes = tr.get("Lcl Rotation", {})
        if all("d|" + ax in rot_axes for ax in ("X", "Y", "Z")):
            xs, ys, zs = [rot_axes["d|" + ax] for ax in ("X", "Y", "Z")]
            kt = xs[0]
            times = [k / FBX_TIME_UNIT for k in kt]
            duration = max(duration, times[-1])
            samples = []
            prev = None
            for idx, t in enumerate(times):
                e = [xs[1][idx], ys[1][idx], zs[1][idx]]
                q = list(euler_to_quat(e))
                if prev is not None and sum(a * b for a, b in zip(prev, q)) < 0.0:
                    q = [-v for v in q]
                prev = q
                samples.append([t] + q)
            # include if varying or differs from rest
            varying = any(abs(abs(sum(a * b for a, b in zip(s[1:], samples[0][1:]))) - 1.0) > 1e-7 for s in samples)
            rest_dot = abs(sum(a * b for a, b in zip(rest, samples[0][1:])))
            if varying or rest_dot < 0.999999:
                rotations[name] = samples
        pos_axes = tr.get("Lcl Translation", {})
        if all("d|" + ax in pos_axes for ax in ("X", "Y", "Z")):
            xs, ys, zs = [pos_axes["d|" + ax] for ax in ("X", "Y", "Z")]
            kt = xs[0]
            times = [k / FBX_TIME_UNIT for k in kt]
            duration = max(duration, times[-1])
            samples = [[t, xs[1][idx] / 100.0, ys[1][idx] / 100.0, zs[1][idx] / 100.0] for idx, t in enumerate(times)]
            varying = any(max(abs(s[k] - samples[0][k]) for k in range(1, 4)) > 1e-6 for s in samples)
            rest_diff = max(abs(samples[0][k] - origin[k - 1]) for k in range(1, 4))
            if varying or rest_diff > 1e-6:
                positions[name] = samples
    return {"bones": bones, "positions": positions, "rotations": rotations, "duration": duration}


def capture_from_fbx(path):
    from pushup_contact import Capture
    data = parse_fbx(path)
    cap = object.__new__(Capture)
    cap.path = Path(path)
    cap.bones = data["bones"]
    cap.positions = data["positions"]
    cap.rotations = data["rotations"]
    cap.duration = data["duration"]
    cap.rest = cap.pose(None)
    return cap


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("fbx", type=Path)
    ap.add_argument("--pose", action="store_true")
    args = ap.parse_args()
    data = parse_fbx(args.fbx)
    out = {"bones": data["bones"], "positions": data["positions"],
           "rotations": [{"bone": k, "samples": v} for k, v in data["rotations"].items()]}
    json.dump(out, sys.stdout)


if __name__ == "__main__":
    main()
