#!/usr/bin/env python3
"""Read-only inventory of Auto Smooth Geometry Nodes and crease-data dependencies."""
import hashlib
import json
import sys
from pathlib import Path

import bpy


def socket_value(sock):
    value = getattr(sock, "default_value", None)
    if value is None:
        return None
    if hasattr(value, "to_list"):
        return value.to_list()
    if isinstance(value, (str, int, float, bool)):
        return value
    try:
        return list(value)
    except TypeError:
        return str(value)


def tree_inventory(tree, seen=None, depth=0):
    seen = seen or set()
    if tree is None or tree.as_pointer() in seen:
        return {"name": getattr(tree, "name", None), "recursive": True, "nodes": []}
    seen.add(tree.as_pointer())
    nodes = []
    for node in tree.nodes:
        item = {
            "name": node.name,
            "label": node.label,
            "type": node.bl_idname,
            "operation": getattr(node, "operation", None),
            "data_type": getattr(node, "data_type", None),
            "inputs": [{"name": s.name, "identifier": s.identifier,
                        "default_value": socket_value(s)} for s in node.inputs],
            "outputs": [{"name": s.name, "identifier": s.identifier} for s in node.outputs],
            "links": [],
        }
        for link in tree.links:
            if link.from_node == node or link.to_node == node:
                item["links"].append({
                    "from_node": link.from_node.name,
                    "from_socket": link.from_socket.name,
                    "to_node": link.to_node.name,
                    "to_socket": link.to_socket.name,
                })
        child = getattr(node, "node_tree", None)
        if child is not None and depth < 8:
            item["nested_tree"] = tree_inventory(child, seen, depth + 1)
        nodes.append(item)
    return {
        "name": tree.name,
        "tree_type": tree.bl_idname,
        "interface": [
            {"name": item.name, "identifier": item.identifier,
             "in_out": item.in_out, "socket_type": item.socket_type,
             "default_value": socket_value(item)}
            for item in getattr(tree.interface, "items_tree", [])
            if getattr(item, "item_type", None) == "SOCKET"
        ],
        "nodes": nodes,
    }


def walk_nodes(tree, prefix=""):
    for node in tree.get("nodes", []):
        path = f"{prefix}/{node['name']}"
        yield path, node
        if "nested_tree" in node:
            yield from walk_nodes(node["nested_tree"], path)


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 2:
        raise SystemExit("usage: blender --python script.py -- mannequin.blend output_dir")
    source, output = map(Path, args)
    output.mkdir(parents=True, exist_ok=True)
    source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    bpy.ops.wm.open_mainfile(filepath=str(source))
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and o.name == "Adjustable Mannequin Mesh"]
    if len(meshes) != 1:
        raise RuntimeError(f"Expected one Adjustable Mannequin Mesh, got {len(meshes)}")
    mesh = meshes[0]
    modifiers = []
    for mod in mesh.modifiers:
        if mod.type != "NODES":
            continue
        tree = getattr(mod, "node_group", None)
        inv = tree_inventory(tree) if tree else None
        relevant = []
        if inv:
            for path, node in walk_nodes(inv):
                combined = " ".join(str(node.get(k, "")) for k in ("name", "label", "type"))
                if any(term in combined.lower() for term in ("crease", "sharp", "normal", "smooth")):
                    relevant.append({"path": path, "type": node["type"], "label": node["label"]})
        modifiers.append({
            "name": mod.name,
            "node_group": tree.name if tree else None,
            "show_viewport": bool(mod.show_viewport),
            "show_render": bool(mod.show_render),
            "interface_values": [
                {"identifier": key, "value": socket_value(value)}
                for key, value in mod.items() if isinstance(key, str)
            ],
            "tree": inv,
            "relevant_nodes": relevant,
        })
    report = {
        "read_only": True,
        "source_file": source.name,
        "source_sha256": source_sha,
        "blender": bpy.app.version_string,
        "mesh": mesh.name,
        "geometry_nodes_modifiers": modifiers,
        "mesh_attributes": [
            {"name": a.name, "domain": a.domain, "data_type": a.data_type}
            for a in mesh.data.attributes
        ],
        "limitations": [
            "This is a static node-graph inventory; it does not prove evaluated visual contribution.",
            "Node groups are inspected recursively, but external dependencies/drivers are not evaluated.",
            "No node inputs, modifier settings, mesh data, or source file are changed."
        ],
    }
    target = output / "t722_auto_smooth_node_graph.json"
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T722_AUTO_SMOOTH_NODE_GRAPH " + json.dumps({
        "modifier_groups": [m["node_group"] for m in modifiers],
        "relevant_nodes": [m["relevant_nodes"] for m in modifiers],
        "attribute_names": [a["name"] for a in report["mesh_attributes"]],
    }))


if __name__ == "__main__":
    main()
