#!/usr/bin/env python3
"""Verify the exported T3.4 glTF against the source clip reference.

The Godot glTF *importer* resamples animations to 30 fps by default, so re-importing
the exported file cannot prove that the motion is verbatim. This verifier reads the raw
glTF chunks instead and compares the exported animation key data with the reference dump
that the rebake tool writes next to it.

Usage:
  python3 verify_t34_glb.py --glb out/meshy_v2_on_animstack_rig.glb \
      --report out/t34_report.json --out out/t34_glb_verification.json
"""
import argparse
import json
import math
import struct
import sys

FLOAT = 5126
COMPONENT_SIZE = {FLOAT: 4}
TYPE_COMPONENTS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
TRACK_TYPE_BY_PATH = {"rotation": "QUATERNION", "translation": "VECTOR3", "scale": "VECTOR4"}
# Godot Animation track type -> glTF channel path.
# Godot 4.7 reports the FBX import tracks as: 1 = position, 2 = rotation,
# 3 = scale (the twist/corrective helper bones carry scale payload in method tracks).
# The mapping is confirmed by the exporter output: 69 translation, 123 rotation,
# 36 scale channels for a source clip with 69/123/36 tracks of these types.
GLTF_PATH_BY_GODOT_TYPE = {0: "rotation", 1: "translation", 2: "rotation", 3: "scale"}


def read_glb(path):
    with open(path, "rb") as handle:
        magic, version, _length = struct.unpack("<III", handle.read(12))
        if magic != 0x46546C67:
            raise ValueError("not a glb file: %s" % path)
        document = None
        binary = b""
        while True:
            header = handle.read(8)
            if len(header) < 8:
                break
            chunk_length, chunk_type = struct.unpack("<II", header)
            payload = handle.read(chunk_length)
            if chunk_type == 0x4E4F534A:
                document = json.loads(payload.decode("utf-8"))
            elif chunk_type == 0x004E4942:
                binary = payload
        return document, binary


def accessor_values(document, binary, index):
    accessor = document["accessors"][index]
    components = TYPE_COMPONENTS[accessor["type"]]
    component_type = accessor["componentType"]
    if component_type != FLOAT:
        raise ValueError("unsupported component type %s" % component_type)
    count = accessor["count"]
    if "bufferView" not in accessor:
        return [tuple([0.0] * components) for _ in range(count)]
    view = document["bufferViews"][accessor["bufferView"]]
    offset = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    stride = view.get("byteStride", components * COMPONENT_SIZE[component_type])
    values = []
    for item in range(count):
        start = offset + item * stride
        chunk = binary[start:start + components * COMPONENT_SIZE[component_type]]
        values.append(struct.unpack("<%df" % components, chunk))
    return values


def quaternion_angle(a, b):
    dot = abs(sum(x * y for x, y in zip(a, b)))
    dot = min(1.0, dot)
    return 2.0 * math.acos(dot)


def quaternion_component_error(a, b):
    """Component-wise distance of two quaternions.

    The angular distance amplifies float rounding (acos near 1), so the comparison
    uses the component distance and keeps the angle as a diagnostic only.
    """
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def vector_distance(a, b):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def compare_values(expected, actual):
    if len(expected) == 4:
        return quaternion_component_error(expected, actual)
    return vector_distance(expected, actual)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--glb", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--tolerance", type=float, default=0.00001)
    arguments = parser.parse_args()

    with open(arguments.report, "r", encoding="utf-8") as handle:
        rebake = json.load(handle)
    reference = rebake["source_clip_reference"]
    document, binary = read_glb(arguments.glb)

    result = {
        "task": "T3.4_GLB_VERBATIM_VERIFICATION",
        "glb": arguments.glb,
        "reference_report": arguments.report,
        "tolerance": arguments.tolerance,
    }
    failures = []

    nodes = document.get("nodes", [])
    node_names = [node.get("name", "") for node in nodes]
    source_bone_names = reference.get("source_bone_names", [])
    missing_bones = [name for name in source_bone_names if name not in node_names]
    result["source_bone_count"] = len(source_bone_names)
    result["bones_present"] = len(source_bone_names) - len(missing_bones)
    result["missing_bones"] = missing_bones
    if missing_bones:
        failures.append("missing source bones in the exported glTF")

    skins = document.get("skins", [])
    result["skin_count"] = len(skins)
    result["skin_joint_count"] = len(skins[0]["joints"]) if skins else 0
    if not skins or len(skins[0]["joints"]) != len(source_bone_names):
        failures.append("the exported skin does not reference every source bone")

    meshes = document.get("meshes", [])
    vertex_count = 0
    if meshes:
        for primitive in meshes[0]["primitives"]:
            vertex_count += document["accessors"][primitive["attributes"]["POSITION"]]["count"]
    result["vertex_count"] = vertex_count
    if vertex_count != rebake.get("vertex_count"):
        failures.append("the exported mesh has a different vertex count")

    animations = document.get("animations", [])
    result["animation_count"] = len(animations)
    if len(animations) != 1:
        failures.append("the exported glTF must carry exactly one animation")
    else:
        animation = animations[0]
        result["animation_name"] = animation.get("name")
        channels = animation["channels"]
        result["channel_count"] = len(channels)
        if len(channels) != reference["track_count"]:
            failures.append("the exported animation has a different track count")
        max_time_error = 0.0
        max_value_error = 0.0
        compared_tracks = 0
        # The exporter groups the channels by node and orders translation before
        # rotation, so the tracks are matched by (bone, channel kind) and not by index.
        expected_by_key = {}
        for expected_track in reference["tracks"]:
            expected_path = expected_track["path"]
            expected_bone = expected_path.split(":")[-1]
            expected_kind = GLTF_PATH_BY_GODOT_TYPE.get(int(expected_track["type"]))
            if expected_kind is None:
                failures.append({"reason": "unsupported_track_type", "type": expected_track["type"]})
                continue
            expected_by_key[(expected_bone, expected_kind)] = expected_track
        seen_keys = set()
        for channel in channels:
            target = channel["target"]
            path = target.get("path")
            node_name = node_names[target["node"]] if target.get("node") is not None else ""
            key = (node_name, path)
            expected_track = expected_by_key.get(key)
            if expected_track is None:
                failures.append({
                    "reason": "unexpected_channel",
                    "exported": "%s:%s" % (node_name, path),
                })
                continue
            seen_keys.add(key)
            sampler = animation["samplers"][channel["sampler"]]
            times = [item[0] for item in accessor_values(document, binary, sampler["input"])]
            values = accessor_values(document, binary, sampler["output"])
            expected_keys = expected_track["keys"]
            if len(times) != len(expected_keys):
                failures.append({
                    "reason": "key_count",
                    "expected": len(expected_keys),
                    "exported": len(times),
                    "channel": "%s:%s" % (node_name, path),
                })
                continue
            for key_index, expected_key in enumerate(expected_keys):
                max_time_error = max(max_time_error, abs(expected_key[0] - times[key_index]))
                max_value_error = max(max_value_error, compare_values(expected_key[1], values[key_index]))
            compared_tracks += 1
        for key in expected_by_key:
            if key not in seen_keys:
                failures.append({"reason": "missing_channel", "expected": "%s:%s" % key})
        result["tracks_compared"] = compared_tracks
        result["max_key_time_error_s"] = max_time_error
        result["max_key_value_error"] = max_value_error
        if max_time_error > arguments.tolerance:
            failures.append("key times differ from the source clip")
        if max_value_error > arguments.tolerance:
            failures.append("key values differ from the source clip")

    result["failures"] = failures
    result["passed"] = not failures
    result["verdict"] = "PASS" if not failures else "FAIL"
    with open(arguments.out, "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2)
    print(json.dumps({k: v for k, v in result.items() if k != "failures"}, indent=2))
    if failures:
        print("FAILURES:")
        for failure in failures[:20]:
            print("  ", failure)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
