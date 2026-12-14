#!/usr/bin/env python3
"""Read-only socket-index audit of the Cycles Outline shader graph."""
import hashlib
import json
import sys
from pathlib import Path

import bpy


def socket_default(socket):
    if not hasattr(socket, "default_value"):
        return None
    try:
        value = socket.default_value
        if hasattr(value, "__iter__") and not isinstance(value, (str, bytes)):
            return [float(x) for x in value]
        if isinstance(value, (int, float, bool)):
            return value
        return str(value)
    except Exception as exc:
        return {"error": str(exc)}


def socket_index(sockets, target):
    for i, socket in enumerate(sockets):
        if socket == target:
            return i
    return None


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
            "is_active_output": getattr(node, "is_active_output", None),
            "target": getattr(node, "target", None),
            "inputs": [],
            "outputs": [],
        }
        for i, socket in enumerate(node.inputs):
            sources = []
            for link in tree.links:
                if link.to_socket == socket:
                    sources.append({
                        "node": link.from_node.name,
                        "socket": link.from_socket.name,
                        "socket_identifier": getattr(link.from_socket, "identifier", None),
                        "socket_index": socket_index(link.from_node.outputs, link.from_socket),
                    })
            item["inputs"].append({
                "index": i,
                "name": socket.name,
                "identifier": getattr(socket, "identifier", None),
                "type": getattr(socket, "type", None),
                "enabled": getattr(socket, "enabled", True),
                "is_linked": bool(socket.is_linked),
                "default_value": socket_default(socket),
                "sources": sources,
            })
        for i, socket in enumerate(node.outputs):
            item["outputs"].append({
                "index": i,
                "name": socket.name,
                "identifier": getattr(socket, "identifier", None),
                "type": getattr(socket, "type", None),
                "is_linked": bool(socket.is_linked),
            })
        if node.type == "GROUP" and getattr(node, "node_tree", None):
            item["nested_tree"] = tree_record(node.node_tree, seen, depth + 1)
        nodes.append(item)

    links = []
    for link in tree.links:
        links.append({
            "from_node": link.from_node.name,
            "from_socket": link.from_socket.name,
            "from_socket_identifier": getattr(link.from_socket, "identifier", None),
            "from_socket_index": socket_index(link.from_node.outputs, link.from_socket),
            "to_node": link.to_node.name,
            "to_socket": link.to_socket.name,
            "to_socket_identifier": getattr(link.to_socket, "identifier", None),
            "to_socket_index": socket_index(link.to_node.inputs, link.to_socket),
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


def summarize_mix_shaders(tree_recorded):
    found = []
    for node in tree_recorded.get("nodes", []):
        if node.get("type") == "ShaderNodeMixShader":
            fac = next((s for s in node["inputs"] if s["index"] == 0), None)
            shader_inputs = [s for s in node["inputs"] if s["type"] == "SHADER"]
            found.append({
                "tree": tree_recorded["name"],
                "node": node["name"],
                "factor": fac,
                "shader_inputs_in_socket_order": shader_inputs,
                "blender_mix_shader_rule": "Factor 0.0 selects first Shader input; Factor 1.0 selects second Shader input.",
            })
        nested = node.get("nested_tree")
        if nested:
            found.extend(summarize_mix_shaders(nested))
    return found


def find_scene_asset():
    armatures = [o for o in bpy.data.objects if o.type == "ARMATURE" and o.name == "Adjustable Mannequin"]
    if len(armatures) != 1:
        raise RuntimeError(f"Expected one Adjustable Mannequin armature, found {len(armatures)}")
    arm = armatures[0]
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and
              any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)]
    if not meshes:
        raise RuntimeError("No skinned mesh attached to armature")
    mesh = max(meshes, key=lambda o: len(o.data.vertices))
    materials = [(i, s.material) for i, s in enumerate(mesh.material_slots)
                 if s.material and s.material.name == "Cycles Outline"]
    if len(materials) != 1:
        raise RuntimeError(f"Expected one Cycles Outline slot, found {len(materials)}")
    return arm, mesh, materials[0][0], materials[0][1]


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 2:
        raise SystemExit("usage: blender --python script.py -- mannequin.blend output_dir")
    source, output = map(Path, args)
    output.mkdir(parents=True, exist_ok=True)
    source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    bpy.ops.wm.open_mainfile(filepath=str(source))

    arm, mesh, material_index, material = find_scene_asset()
    if not material.use_nodes or material.node_tree is None:
        raise RuntimeError("Cycles Outline material has no node tree")

    graph = tree_record(material.node_tree)
    active_outputs = [
        {"name": n["name"], "target": n.get("target"), "is_active_output": n.get("is_active_output")}
        for n in graph["nodes"] if n["type"] == "ShaderNodeOutputMaterial"
    ]
    scene = bpy.context.scene
    camera = scene.camera
    render = {
        "engine": scene.render.engine,
        "resolution_x": scene.render.resolution_x,
        "resolution_y": scene.render.resolution_y,
        "resolution_percentage": scene.render.resolution_percentage,
        "film_transparent": scene.render.film_transparent,
        "active_camera": camera.name if camera else None,
        "camera_type": camera.data.type if camera else None,
        "camera_lens_mm": float(camera.data.lens) if camera and camera.data.type == "PERSP" else None,
        "camera_ortho_scale": float(camera.data.ortho_scale) if camera and camera.data.type == "ORTHO" else None,
        "cycles_samples": int(scene.cycles.samples) if hasattr(scene, "cycles") else None,
        "cycles_denoising": bool(scene.cycles.use_denoising) if hasattr(scene, "cycles") else None,
        "view_transform": scene.view_settings.view_transform,
    }

    report = {
        "read_only": True,
        "source_file": source.name,
        "source_sha256": source_sha,
        "blender": bpy.app.version_string,
        "armature": arm.name,
        "mesh": mesh.name,
        "material_slot_index": material_index,
        "material_name": material.name,
        "active_material_output_nodes": active_outputs,
        "scene_render_context": render,
        "shader_tree": graph,
        "mix_shader_socket_audit": summarize_mix_shaders(graph),
        "limitations": [
            "The report records socket indexes and actual link endpoints; it does not render the shader.",
            "A Mix Shader factor of 0 selects its first Shader input and 1 selects its second Shader input; linked factor values can vary per ray.",
            "The source blend was opened read-only and never saved; no nodes, materials, geometry, modifiers, poses, or actions were changed."
        ],
    }
    target = output / "t727_cycles_outline_socket_wiring.json"
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T727_CYCLES_OUTLINE_SOCKET_AUDIT " + json.dumps({
        "engine": render["engine"],
        "active_outputs": active_outputs,
        "mix_nodes": [
            {"tree": m["tree"], "node": m["node"], "factor_input": m["factor"],
             "shader_inputs": [{"index": s["index"], "identifier": s["identifier"], "sources": s["sources"]}
                               for s in m["shader_inputs_in_socket_order"]]}
            for m in report["mix_shader_socket_audit"]
        ],
    }))


if __name__ == "__main__":
    main()
