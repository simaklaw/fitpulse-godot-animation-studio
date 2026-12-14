#!/usr/bin/env python3
"""Read-only exact Auto Smooth modifier socket and threshold audit."""
import hashlib
import json
import sys
from pathlib import Path

import bpy


def safe_value(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "to_list"):
        return value.to_list()
    try:
        return list(value)
    except TypeError:
        return str(value)


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 2:
        raise SystemExit("usage: blender --python script.py -- mannequin.blend output_dir")
    source, output = map(Path, args)
    output.mkdir(parents=True, exist_ok=True)
    source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    bpy.ops.wm.open_mainfile(filepath=str(source))

    objects = [o for o in bpy.data.objects if o.type == "MESH" and o.name == "Adjustable Mannequin Mesh"]
    if len(objects) != 1:
        raise RuntimeError(f"Expected one Adjustable Mannequin Mesh, got {len(objects)}")
    mesh = objects[0]
    modifiers = [m for m in mesh.modifiers if m.type == "NODES" and m.name == "Auto Smooth"]
    if len(modifiers) != 1:
        raise RuntimeError(f"Expected one Auto Smooth Geometry Nodes modifier, got {len(modifiers)}")
    mod = modifiers[0]
    tree = mod.node_group
    sockets = []
    for item in tree.interface.items_tree:
        if getattr(item, "item_type", None) != "SOCKET":
            continue
        identifier = item.identifier
        try:
            instance_value = mod.get(identifier)
        except Exception as exc:
            instance_value = f"READ_ERROR: {exc}"
        sockets.append({
            "name": item.name,
            "identifier": identifier,
            "in_out": item.in_out,
            "socket_type": item.socket_type,
            "interface_default": safe_value(getattr(item, "default_value", None)),
            "modifier_instance_value": safe_value(instance_value),
            "modifier_use_attribute": safe_value(mod.get(identifier + "_use_attribute")),
            "modifier_attribute_name": safe_value(mod.get(identifier + "_attribute_name")),
        })

    compares = []
    for node in tree.nodes:
        if node.bl_idname == "FunctionNodeCompare":
            compares.append({
                "name": node.name,
                "operation": node.operation,
                "data_type": node.data_type,
                "angle_input_default_radians": safe_value(node.inputs.get("Angle").default_value)
                    if node.inputs.get("Angle") else None,
                "angle_input_default_degrees": (
                    float(node.inputs.get("Angle").default_value) * 180.0 / 3.141592653589793
                    if node.inputs.get("Angle") else None
                ),
                "input_links": [
                    {"from_node": link.from_node.name, "from_socket": link.from_socket.name,
                     "to_socket": link.to_socket.name}
                    for link in tree.links if link.to_node == node
                ],
            })
    report = {
        "read_only": True,
        "source_file": source.name,
        "source_sha256": source_sha,
        "blender": bpy.app.version_string,
        "mesh": mesh.name,
        "modifier": {
            "name": mod.name,
            "node_group": tree.name,
            "show_viewport": bool(mod.show_viewport),
            "show_render": bool(mod.show_render),
            "id_property_keys": list(mod.keys()),
            "interface_sockets": sockets,
        },
        "compare_nodes": compares,
        "limitations": [
            "The report reads stored modifier instance values and node defaults; it does not change inputs.",
            "A stored input value is not by itself a visual proof of evaluated shading.",
            "No render, modifier toggle, geometry edit, attribute edit, or source save occurs."
        ],
    }
    (output / "t723_auto_smooth_threshold.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T723_AUTO_SMOOTH_THRESHOLD " + json.dumps({
        "modifier": report["modifier"],
        "compare_nodes": compares,
    }))


if __name__ == "__main__":
    main()
