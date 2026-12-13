#!/usr/bin/env python3
"""Read-only inspection of wrist-relevant Solidify and material settings."""
import hashlib
import json
import sys
from pathlib import Path

import bpy


def value(v):
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    if hasattr(v, "to_list"):
        return v.to_list()
    try:
        return list(v)
    except TypeError:
        return str(v)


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
        raise RuntimeError(f"Expected one mannequin mesh, got {len(meshes)}")
    obj = meshes[0]

    solidifiers = [m for m in obj.modifiers if m.type == "SOLIDIFY"]
    if len(solidifiers) != 1:
        raise RuntimeError(f"Expected exactly one Solidify modifier, got {len(solidifiers)}")
    m = solidifiers[0]
    props = [
        "thickness", "offset", "use_rim", "use_rim_only", "use_even_offset",
        "use_quality_normals", "use_flip_normals", "use_thickness_angle_clamp",
        "thickness_clamp", "material_offset", "material_offset_rim",
        "vertex_group", "invert_vertex_group", "show_viewport", "show_render",
        "show_in_editmode", "show_on_cage"
    ]
    solidify = {k: value(getattr(m, k, None)) for k in props}

    materials = []
    for slot_index, slot in enumerate(obj.material_slots):
        mat = slot.material
        item = {"slot": slot_index, "slot_name": slot.name, "material_name": mat.name if mat else None}
        if mat:
            item["use_nodes"] = bool(mat.use_nodes)
            nodes = []
            if mat.use_nodes and mat.node_tree:
                for node in mat.node_tree.nodes:
                    entry = {"name": node.name, "type": node.bl_idname, "label": node.label}
                    if node.bl_idname == "ShaderNodeBsdfPrincipled":
                        for key in ("Base Color", "Metallic", "Roughness", "Alpha", "IOR"):
                            sock = node.inputs.get(key)
                            if sock:
                                entry[key.lower().replace(" ", "_")] = value(sock.default_value)
                    nodes.append(entry)
            item["nodes"] = nodes
        materials.append(item)

    report = {
        "read_only": True,
        "source_file": source.name,
        "source_sha256": source_sha,
        "blender": bpy.app.version_string,
        "object": obj.name,
        "modifier_stack_order": [
            {"name": mod.name, "type": mod.type,
             "show_viewport": bool(mod.show_viewport), "show_render": bool(mod.show_render)}
            for mod in obj.modifiers
        ],
        "solidify": solidify,
        "materials": materials,
        "limitations": [
            "This captures stored settings and node defaults; it does not evaluate or render the modifier.",
            "Shader socket defaults do not describe linked texture/procedural inputs or final lighting.",
            "No modifier, mesh, material, render setting, or source file is changed or saved."
        ]
    }
    (output / "t724_solidify_material_audit.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T724_SOLIDIFY_MATERIAL_AUDIT " + json.dumps({"solidify": solidify, "materials": materials}))


if __name__ == "__main__":
    main()
