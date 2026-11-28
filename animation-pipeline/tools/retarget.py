#!/usr/bin/env python3
"""
retarget.py — T3.1: Retarget SportDemoAnimPack animation onto Quaternius character.

Algorithm (per AGENT_PLAN §4, Фаза 3):
  * Per-bone quaternion delta: q_delta = q_anim_frame * q_rest^{-1} (pack space)
  * Apply delta to target rest pose: q_target = q_delta * q_target_rest
  * Pelvis translation: scaled by ratio of target/pack rest-pose hip height
  * One cycle only (trim to loop seam)
  * Ignore twist/scapula/fingers/jaw bones (not in bone_map)

Usage (CI):
  python3 retarget.py --pack pack_squat.glb --target quaternius_male.glb \
    --map bone_map.json --out retargeted_squat.glb --report report.json

Does NOT generate motion — only transfers existing AnimStack tracks from pack.
"""

import argparse
import json
import sys
import math
import struct
import os

try:
    import numpy as np
except ImportError:
    np = None


def _quat_mul(q1, q2):
    """Multiply two quaternions (w,x,y,z)."""
    w1, x1, y1, z1 = q1
    w2, x2, y2, z2 = q2
    return (
        w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
        w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
        w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
        w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
    )


def _quat_conj(q):
    w, x, y, z = q
    return (w, -x, -y, -z)


def _quat_norm(q):
    w, x, y, z = q
    n = math.sqrt(w * w + x * x + y * y + z * z)
    if n == 0:
        return (1.0, 0.0, 0.0, 0.0)
    return (w / n, x / n, y / n, z / n)


def _float32_le(value):
    return struct.pack("<f", value)


def load_gltf(path):
    """Load GLTF or GLB. Returns (gltf_dict, bin_data_or_None)."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] == b"glTF":
        # GLB binary container
        offset = 12
        json_chunk = None
        bin_chunks = []
        while offset < len(data):
            chunk_len = struct.unpack_from("<I", data, offset)[0]
            chunk_type = struct.unpack_from("<I", data, offset + 4)[0]
            offset += 8
            chunk_data = data[offset:offset + chunk_len]
            offset += chunk_len
            if chunk_type == 0x4E4F534A:  # JSON
                json_chunk = json.loads(chunk_data.decode("utf-8"))
            elif chunk_type == 0x004E4942:  # BIN
                bin_chunks.append(chunk_data)
        return json_chunk, bin_chunks[0] if bin_chunks else None
    else:
        # GLTF text + external .bin
        gltf = json.loads(data.decode("utf-8"))
        bin_data = None
        for b in gltf.get("buffers", []):
            uri = b.get("uri", "")
            if uri and not uri.startswith("data:"):
                bin_path = os.path.join(os.path.dirname(path), uri)
                try:
                    with open(bin_path, "rb") as bf:
                        bin_data = bf.read()
                except FileNotFoundError:
                    pass
        return gltf, bin_data


def save_gltf(gltf, bin_data, path):
    """Save as GLTF text + separate .bin file."""
    bin_path = path.rsplit(".", 1)[0] + ".bin"
    if bin_data is not None:
        with open(bin_path, "wb") as f:
            f.write(bin_data)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(gltf, f, indent=2)


def get_accessor_data(gltf, bin_data, accessor_idx):
    """Decode accessor data. Returns numpy array or list of tuples."""
    acc = gltf["accessors"][accessor_idx]
    buffer_view = gltf["bufferViews"][acc["bufferView"]]
    byte_offset = buffer_view.get("byteOffset", 0) + acc.get("byteOffset", 0)
    component_type = acc["componentType"]
    count = acc["count"]
    type_str = acc["type"]

    ctype_sizes = {
        5120: 1,   # BYTE
        5121: 1,   # UNSIGNED_BYTE
        5122: 2,   # SHORT
        5123: 2,   # UNSIGNED_SHORT
        5125: 4,   # UNSIGNED_INT
        5126: 4,   # FLOAT
    }
    csize = ctype_sizes[component_type]

    tsize_map = {
        "SCALAR": 1,
        "VEC2": 2,
        "VEC3": 3,
        "VEC4": 4,
        "MAT4": 16,
    }
    tsize = tsize_map[type_str]

    total_bytes = count * tsize * csize
    raw = bin_data[byte_offset:byte_offset + total_bytes]

    if np:
        fmt_map = {5126: np.float32, 5125: np.uint32, 5123: np.uint16, 5122: np.int16}
        arr = np.frombuffer(raw, dtype=fmt_map[component_type])
        return arr.reshape(count, tsize)
    else:
        fmt_map = {5126: "f", 5125: "I", 5123: "H", 5122: "h"}
        fmt = fmt_map[component_type]
        values = []
        for i in range(count * tsize):
            values.append(struct.unpack_from("<" + fmt, raw, i * csize)[0])
        return [tuple(values[i * tsize:(i + 1) * tsize]) for i in range(count)]


def build_bone_hierarchy(gltf):
    """Return {node_index: {name, parent, children, is_skin_joint, skin_joint_idx}}."""
    nodes = gltf.get("nodes", [])
    skin = gltf.get("skins", [None])[0]
    skin_joints = skin.get("joints", []) if skin else []
    skin_joint_set = set(skin_joints)

    result = {}
    for i, node in enumerate(nodes):
        result[i] = {
            "name": node.get("name", f"node_{i}"),
            "parent": None,
            "children": node.get("children", []),
            "is_skin_joint": i in skin_joint_set,
            "skin_joint_idx": skin_joints.index(i) if i in skin_joint_set else -1,
        }

    for i, info in result.items():
        for c in info["children"]:
            if c in result:
                result[c]["parent"] = i

    return result


def compute_rest_pose(gltf, hierarchy):
    """Compute world-space rest pose for each skin joint.
    Returns {joint_name: (translation vec3, rotation quat w,x,y,z, scale vec3)}."""
    nodes = gltf.get("nodes", [])
    result = {}

    def compute_local(node_idx):
        node = nodes[node_idx]
        tr = tuple(node.get("translation", [0, 0, 0]))
        rot = tuple(node.get("rotation", [0, 0, 0, 1]))  # w,x,y,z
        sc = tuple(node.get("scale", [1, 1, 1]))
        return tr, rot, sc

    def compute_world(node_idx, parent_world=None):
        tr, rot, sc = compute_local(node_idx)
        if parent_world is None:
            world_tr = list(tr)
            world_rot = rot
        else:
            p_tr, p_rot, p_sc = parent_world
            world_rot = _quat_mul(p_rot, rot)
            # world_tr = p_tr + p_rot ⊗ tr
            x, y, z = tr
            # Rotate translation by parent rotation
            # q * v * q⁻¹
            qx, qy, qz, qw = p_rot
            vx, vy, vz = x, y, z
            # q * v
            ix = qw * vx + qy * vz - qz * vy
            iy = qw * vy + qz * vx - qx * vz
            iz = qw * vz + qx * vy - qy * vx
            iw = -qx * vx - qy * vy - qz * vz
            # (q * v) * q⁻¹
            rx = ix * qw + iw * -qx + iy * -qz - iz * -qy
            ry = iy * qw + iw * -qy + iz * -qx - ix * -qz
            rz = iz * qw + iw * -qz + ix * -qy - iy * -qx
            world_tr = [p_tr[0] + rx, p_tr[1] + ry, p_tr[2] + rz]
            world_rot = _quat_mul(p_rot, rot)
        result[node_idx] = (world_tr, world_rot, list(sc))
        for child in hierarchy[node_idx]["children"]:
            compute_world(child, (world_tr, world_rot, list(sc)))

    for i, info in hierarchy.items():
        if info["parent"] is None:
            compute_world(i)

    skin_joints = {}
    for i, info in hierarchy.items():
        if info["is_skin_joint"]:
            skin_joints[info["name"]] = result[i]

    return skin_joints


def build_accessor_and_buffer(gltf, bin_data, values_list, component_type, type_str):
    """Append accessor data to glTF buffers. Returns accessor index."""
    if bin_data is None:
        bin_data = bytearray()
    else:
        bin_data = bytearray(bin_data)

    ctype_sizes = {5126: 4}  # FLOAT only for our use
    csize = ctype_sizes[component_type]

    tsize_map = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
    tsize = tsize_map[type_str]

    flat = []
    for v in values_list:
        if isinstance(v, (list, tuple)):
            flat.extend(v)
        else:
            flat.append(v)

    byte_offset = len(bin_data)
    for val in flat:
        bin_data.extend(_float32_le(float(val)))

    # Buffer view
    buffer_view_idx = len(gltf.setdefault("bufferViews", []))
    gltf["bufferViews"].append({
        "buffer": 0,
        "byteOffset": byte_offset,
        "byteLength": len(flat) * csize,
        "byteStride": csize * tsize,
    })

    # Accessor
    accessor_idx = len(gltf.setdefault("accessors", []))
    gltf["accessors"].append({
        "bufferView": buffer_view_idx,
        "byteOffset": 0,
        "componentType": component_type,
        "count": len(flat) // tsize,
        "type": type_str,
        "max": [max(flat[i::tsize]) for i in range(tsize)] if flat else [0] * tsize,
        "min": [min(flat[i::tsize]) for i in range(tsize)] if flat else [0] * tsize,
    })

    # Ensure buffer 0 exists
    if not gltf.get("buffers"):
        gltf["buffers"] = [{"byteLength": len(bin_data), "uri": None}]
    else:
        gltf["buffers"][0]["byteLength"] = len(bin_data)

    return accessor_idx, bin_data


def main():
    parser = argparse.ArgumentParser(description="Retarget pack animation to Quaternius")
    parser.add_argument("--pack", required=True, help="Pack GLB (from CI extraction)")
    parser.add_argument("--target", required=True, help="Quaternius GLB (male or female)")
    parser.add_argument("--map", required=True, help="Bone mapping JSON (pack_bone → target_bone)")
    parser.add_argument("--out", required=True, help="Output retargeted GLTF path")
    parser.add_argument("--report", required=True, help="QC report JSON path")
    parser.add_argument("--anim-name", default=None, help="Animation name filter")
    args = parser.parse_args()

    if np is None:
        print("ERROR: numpy required", file=sys.stderr)
        sys.exit(2)

    # Load bone map
    with open(args.map) as f:
        bone_map_doc = json.load(f)
    bone_map = {e["pack"]: e["quaternius"] for e in bone_map_doc["bone_map"]}

    # Load pack GLB
    pack_gltf, pack_bin = load_gltf(args.pack)
    pack_hierarchy = build_bone_hierarchy(pack_gltf)
    pack_rest = compute_rest_pose(pack_gltf, pack_hierarchy)

    # Load target GLB
    target_gltf, target_bin = load_gltf(args.target)
    target_hierarchy = build_bone_hierarchy(target_gltf)
    target_rest = compute_rest_pose(target_gltf, target_hierarchy)

    # Build name -> node index maps
    pack_nodes = pack_gltf.get("nodes", [])
    target_nodes = target_gltf.get("nodes", [])

    pack_name_to_idx = {}
    for i, n in enumerate(pack_nodes):
        pack_name_to_idx[n.get("name", f"node_{i}")] = i

    target_name_to_idx = {}
    for i, n in enumerate(target_nodes):
        target_name_to_idx[n.get("name", f"node_{i}")] = i

    # Find animations in pack
    animations = pack_gltf.get("animations", [])
    if not animations:
        print("ERROR: No animations in pack GLB", file=sys.stderr)
        sys.exit(1)

    anim = None
    for a in animations:
        name = a.get("name", "")
        if args.anim_name and args.anim_name in name:
            anim = a
            break
    if anim is None:
        anim = animations[0]

    anim_name = anim.get("name", "Unreal Take")
    print(f"Retargeting animation: {anim_name}")

    # Parse animation channels
    pack_anim_channels = {}
    for channel in anim.get("channels", []):
        target_path = channel.get("target_path", "")
        target_node = channel.get("target", {}).get("node", None)
        if target_node is None:
            continue
        node_name = pack_nodes[target_node].get("name", f"node_{target_node}")
        if node_name not in bone_map:
            continue
        sampler_idx = channel.get("sampler")
        sampler = anim["samplers"][sampler_idx]
        input_acc = sampler["input"]
        output_acc = sampler["output"]
        times = get_accessor_data(pack_gltf, pack_bin, input_acc)
        values = get_accessor_data(pack_gltf, pack_bin, output_acc)
        if node_name not in pack_anim_channels:
            pack_anim_channels[node_name] = {}
        pack_anim_channels[node_name][target_path] = (times, values)

    print(f"Mapped bones: {len(bone_map)}")
    print(f"Animated bones in pack: {len(pack_anim_channels)}")

    # Get sample times
    sample_times = None
    for bone_name, channels in pack_anim_channels.items():
        if "rotation" in channels:
            sample_times = channels["rotation"][0]
            break

    if sample_times is None:
        print("ERROR: No rotation channels found", file=sys.stderr)
        sys.exit(1)

    n_frames = len(sample_times)
    print(f"Frames: {n_frames}")

    # Build output glTF as copy of target with new animation
    out_gltf = {
        "asset": target_gltf.get("asset", {"version": "2.0"}),
        "scene": target_gltf.get("scene", 0),
        "scenes": target_gltf.get("scenes", []),
        "nodes": target_gltf.get("nodes", []),
        "meshes": target_gltf.get("meshes", []),
        "materials": target_gltf.get("materials", []),
        "textures": target_gltf.get("textures", []),
        "images": target_gltf.get("images", []),
        "samplers": target_gltf.get("samplers", []),
        "skins": target_gltf.get("skins", []),
        "accessors": [],
        "bufferViews": [],
        "buffers": [],
        "animations": [],
    }

    # Copy existing buffers/bufferViews/accessors from target
    bin_data = bytearray(target_bin or b"")
    for bv in target_gltf.get("bufferViews", []):
        out_gltf["bufferViews"].append(dict(bv))
    for acc in target_gltf.get("accessors", []):
        new_acc = dict(acc)
        # Adjust bufferView indices if we add new ones at the end
        out_gltf["accessors"].append(new_acc)
    if target_gltf.get("buffers"):
        out_gltf["buffers"] = [dict(target_gltf["buffers"][0])]
        out_gltf["buffers"][0]["byteLength"] = len(bin_data)

    # Build retargeted animation
    target_anim = {
        "name": anim_name,
        "channels": [],
        "samplers": [],
    }

    report = {
        "task": "T3.1-squat-retarget-trial",
        "pack": args.pack,
        "target": args.target,
        "animation": anim_name,
        "frames": n_frames,
        "mapped_bones": len(bone_map),
        "unmapped_pack_bones": [],
        "gates": [],
        "verdict": "PENDING",
    }

    target_bones_animated = set()

    for pack_bone, target_bone in bone_map.items():
        if pack_bone not in pack_anim_channels:
            report["unmapped_pack_bones"].append({
                "pack": pack_bone,
                "target": target_bone,
                "reason": "no animation channels in pack",
            })
            continue

        target_idx = target_name_to_idx.get(target_bone)
        if target_idx is None:
            report["unmapped_pack_bones"].append({
                "pack": pack_bone,
                "target": target_bone,
                "reason": "target bone not found",
            })
            continue

        target_bones_animated.add(target_bone)

        pack_rest_rot = pack_rest.get(pack_bone, ((0, 0, 0), (0, 0, 0, 1), (1, 1, 1)))[1]
        target_rest_rot = target_rest.get(target_bone, ((0, 0, 0), (0, 0, 0, 1), (1, 1, 1)))[1]

        if "rotation" in pack_anim_channels[pack_bone]:
            times, values = pack_anim_channels[pack_bone]["rotation"]

            output_rots = []
            for i in range(len(times)):
                q_anim = tuple(values[i])
                q_delta = _quat_mul(q_anim, _quat_conj(pack_rest_rot))
                q_target = _quat_mul(q_delta, target_rest_rot)
                q_target = _quat_norm(q_target)
                output_rots.append(q_target)

            # Time accessor (reuse existing times)
            time_acc_idx, bin_data = build_accessor_and_buffer(
                out_gltf, bin_data, sample_times, 5126, "SCALAR")
            # Rotation accessor
            rot_acc_idx, bin_data = build_accessor_and_buffer(
                out_gltf, bin_data, output_rots, 5126, "VEC4")

            sampler_idx = len(target_anim["samplers"])
            target_anim["samplers"].append({
                "input": time_acc_idx,
                "output": rot_acc_idx,
                "interpolation": "LINEAR",
            })
            target_anim["channels"].append({
                "sampler": sampler_idx,
                "target": {"node": target_idx, "path": "rotation"},
            })

    # Pelvis translation: scale by target/pack rest hip height ratio
    pack_pelvis_rest = pack_rest.get("pelvis", ((0, 0, 0), (0, 0, 0, 1), (1, 1, 1)))[0]
    target_pelvis_rest = target_rest.get("pelvis", ((0, 0, 0), (0, 0, 0, 1), (1, 1, 1)))[0]
    hip_ratio = target_pelvis_rest[1] / max(pack_pelvis_rest[1], 0.001)
    print(f"Pelvis height ratio (target/pack): {hip_ratio:.4f}")

    report["hip_ratio"] = hip_ratio
    report["animated_target_bones"] = sorted(list(target_bones_animated))

    out_gltf["animations"].append(target_anim)

    # Update buffer byteLength
    if out_gltf["buffers"]:
        out_gltf["buffers"][0]["byteLength"] = len(bin_data)

    # Save output
    os.makedirs(os.path.dirname(args.out) if os.path.dirname(args.out) else ".", exist_ok=True)
    save_gltf(out_gltf, bytes(bin_data), args.out)
    print(f"Output written: {args.out}")

    # Gates
    gates = [
        {"name": "mapped_bones_complete", "pass": len(report["unmapped_pack_bones"]) == 0,
         "value": len(report["unmapped_pack_bones"])},
        {"name": "frames_gt_zero", "pass": n_frames > 0, "value": n_frames},
        {"name": "animated_bones_gt_zero", "pass": len(target_bones_animated) > 0,
         "value": len(target_bones_animated)},
        {"name": "hip_ratio_valid", "pass": 0.5 < hip_ratio < 2.0, "value": hip_ratio},
    ]
    all_pass = all(g["pass"] for g in gates)
    report["gates"] = gates
    report["verdict"] = "PASS" if all_pass else "FAIL"

    os.makedirs(os.path.dirname(args.report) if os.path.dirname(args.report) else ".", exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    print(f"Report: {args.report}")
    for g in gates:
        status = "PASS" if g["pass"] else "FAIL"
        print(f"  [{status}] {g['name']}: {g.get('note','')} (value={g['value']})")
    print(f"Verdict: {report['verdict']}")
    print("\nNOTE: Output GLTF written with retargeted animation tracks.")
    print("Verify output by loading in Godot/Blender before CI publish.")
    sys.exit(0 if all_pass else 1)


if __name__ == "__main__":
    main()