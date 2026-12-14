#!/usr/bin/env python3
"""Read-only recursive inventory of the Cycles Outline shader node graph."""
import hashlib
import json
import sys
from pathlib import Path

import bpy


def plain(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    try:
        return [plain(x) for x in value]
    except TypeError:
        return str(value)


def socket_record(socket):
    record = {
        "name": socket.name,
        "identifier": getattr(socket, "identifier", None),
        "type": getattr(socket, "type", None),
        "enabled": getattr(socket, "enabled", True),
        "is_linked": bool(socket.is_linked),
    }
    if hasattr(socket, "default_value"):
        try:
            record["default_value"] = plain(socket.default_value)
        except Exception as exc:
            record["default_value_error"] = str(exc)
    if hasattr(socket, "hide_value"):
        record["hide_value"] = bool(socket.hide_value)
    return record


def tree_record(tree, seen=None, depth=0):
    if seen is None:
        seen = set()
    if tree is None:
        return None
    ptr = tree.as_pointer()
    if ptr in seen:
        return {"name": tree.name, "recursive_reference": True}
    if depth > 12:
        return {"name": tree.name, "depth_limit": True}
    seen.add(ptr)

    nodes = []
    for node in tree.nodes:
        item = {
            "name": node.name,
            "label": node.label,
            "type": node.bl_idname,
            "mute": bool(node.mute),
            "inputs": [socket_record(s) for s in node.inputs],
            "outputs": [socket_record(s) for s in node.outputs],
        }
        for attr in ("operation", "blend_type", "data_type", "mode", "distribution",
                     "use_clamp", "is_active_output", "target", "surface_render_method"):
            if hasattr(node, attr):
                try:
                    item[attr] = plain(getattr(node, attr))
                except Exception:
                    pass
        if node.type == "GROUP" and getattr(node, "node_tree", None):
            item["nested_tree"] = tree_record(node.node_tree, seen, depth + 1)
        if node.type == "TEX_IMAGE" and getattr(node, "image", None):
            item["image"] = {
                "name": node.image.name,
                "source": node.image.source,
                "filepath": node.image.filepath,
            }
        nodes.append(item)

    links = []
    for link in tree.links:
        links.append({
            "from_node": link.from_node.name,
            "from_socket": link.from_socket.name,
            "to_node": link.to_node.name,
            "to_socket": link.to_socket.name,
            "is_valid": bool(link.is_valid),
            "is_muted": bool(link.is_muted),
        })
    seen.remove(ptr)
    return {
        "name": tree.name,
        "tree_type": getattr(tree, "bl_idname", None),
        "nodes": nodes,
        "links": links,
    }


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 2:
        raise SystemExit("usage: blender --python script.py -- mannequin.blend output_dir")
    source, output = map(Path, args)
    output.mkdir(parents=True, exist_ok=True)
    source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    bpy.ops.wm.open_mainfile(filepath=str(source))

    arms = [o for o in bpy.data.objects if o.type == "ARMATURE" and o.name == "Adjustable Mannequin"]
    if len(arms) != 1:
        raise RuntimeError(f"Expected one Adjustable Mannequin armature, found {len(arms)}")
    arm = arms[0]
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and
              any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)]
    if not meshes:
        raise RuntimeError("No skinned mesh attached to armature")
    mesh = max(meshes, key=lambda o: len(o.data.vertices))

    matches = []
    for index, slot in enumerate(mesh.material_slots):
        material = slot.material
        if material and material.name == "Cycles Outline":
            matches.append((index, material))
    if len(matches) != 1:
        raise RuntimeError(f"Expected one Cycles Outline material slot, found {len(matches)}")
    index, material = matches[0]
    if not material.use_nodes or material.node_tree is None:
        raise RuntimeError("Cycles Outline does not expose a node-based material tree")

    report = {
        "read_only": True,
        "source_file": source.name,
        "source_sha256": source_sha,
        "blender": bpy.app.version_string,
        "armature": arm.name,
        "mesh": mesh.name,
        "material_slot_index": index,
        "material_name": material.name,
        "material_use_nodes": bool(material.use_nodes),
        "material_surface_render_method": getattr(material, "surface_render_method", None),
        "shader_tree": tree_record(material.node_tree),
        "limitations": [
            "This is a static node-graph inventory, not a rendered image.",
            "Node inventory and links describe graph structure; they do not prove final appearance under a specific camera, light path, render engine, or object state.",
            "The source blend was opened read-only and never saved; no nodes, materials, geometry, modifiers, poses, or actions were changed."
        ],
    }
    target = output / "t726_cycles_outline_shader_graph.json"
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T726_CYCLES_OUTLINE_SHADER_GRAPH " + json.dumps({
        "material": material.name,
        "slot": index,
        "node_count": len(material.node_tree.nodes),
        "link_count": len(material.node_tree.links),
        "node_types": [node.bl_idname for node in material.node_tree.nodes],
    }))


if __name__ == "__main__":
    main()
