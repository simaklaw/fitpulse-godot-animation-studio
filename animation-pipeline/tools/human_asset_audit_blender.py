#!/usr/bin/env python3
"""Read-only Blender inventory for candidate human models. Never saves source assets."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import traceback
from pathlib import Path

import bpy
from mathutils import Vector


FINGER_TERMS = ("finger", "thumb", "index", "middle", "ring", "pinky", "little", "metacarp")
# The FBX files in this intake store dimensions in centimeters; matching OBJ
# files are in meter-scale coordinates. A 100x import scale makes both agree.
FBX_IMPORT_SCALE = 100.0


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def connected_components(mesh):
    parent = list(range(len(mesh.vertices)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for edge in mesh.edges:
        union(edge.vertices[0], edge.vertices[1])
    return len({find(i) for i in range(len(parent))}) if parent else 0


def mesh_bounds(obj):
    points = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
    mins = [min(p[i] for p in points) for i in range(3)]
    maxs = [max(p[i] for p in points) for i in range(3)]
    return {"min": mins, "max": maxs, "dimensions": [maxs[i] - mins[i] for i in range(3)]}


def inspect_scene(asset_path: Path, output_dir: Path, output_key: str) -> dict:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    suffix = asset_path.suffix.lower()
    importer_name = None
    if suffix == ".fbx":
        # Blender 5 ships a new C++ FBX importer. The legacy Python operator
        # import_scene.fbx currently raises AttributeError for its file-list
        # property in the CI Blender 5.0.1 package, so prefer the new API.
        if bpy.app.version >= (5, 0, 0) and hasattr(bpy.ops.wm, "fbx_import"):
            result = bpy.ops.wm.fbx_import(
                filepath=str(asset_path),
                use_anim=True,
                use_custom_normals=True,
                global_scale=FBX_IMPORT_SCALE,
            )
            importer_name = f"wm.fbx_import (Blender C++ importer, scale={FBX_IMPORT_SCALE:g})"
        else:
            result = bpy.ops.import_scene.fbx(filepath=str(asset_path), global_scale=FBX_IMPORT_SCALE)
            importer_name = f"import_scene.fbx (legacy importer, scale={FBX_IMPORT_SCALE:g})"
        if "CANCELLED" in result or "FINISHED" not in result:
            raise RuntimeError(f"FBX importer did not finish: {sorted(result)}")
    elif suffix == ".obj":
        bpy.ops.wm.obj_import(filepath=str(asset_path))
    elif suffix == ".glb":
        bpy.ops.import_scene.gltf(filepath=str(asset_path))
    elif suffix == ".blend":
        with bpy.data.libraries.load(str(asset_path), link=False) as (data_from, data_to):
            data_to.objects = list(data_from.objects)
        for obj in data_to.objects:
            if obj is not None:
                bpy.context.scene.collection.objects.link(obj)
    else:
        raise ValueError(f"unsupported format: {suffix}")

    objects = list(bpy.context.scene.objects)
    meshes = [obj for obj in objects if obj.type == "MESH"]
    armatures = [obj for obj in objects if obj.type == "ARMATURE"]
    mesh_rows = []
    for obj in meshes:
        groups = []
        group_lookup = {group.index: group.name for group in obj.vertex_groups}
        totals = {name: 0.0 for name in group_lookup.values()}
        weighted_vertices = {name: 0 for name in group_lookup.values()}
        for vertex in obj.data.vertices:
            for assignment in vertex.groups:
                name = group_lookup.get(assignment.group)
                if name is not None and assignment.weight > 0:
                    totals[name] += float(assignment.weight)
                    weighted_vertices[name] += 1
        finger_groups = [
            {"name": name, "weight_sum": round(totals[name], 5), "weighted_vertex_count": weighted_vertices[name]}
            for name in group_lookup.values() if any(term in name.lower() for term in FINGER_TERMS)
        ]
        mesh_rows.append({
            "name": obj.name,
            "vertices": len(obj.data.vertices),
            "edges": len(obj.data.edges),
            "polygons": len(obj.data.polygons),
            "connected_components": connected_components(obj.data) if len(obj.data.vertices) <= 150000 else None,
            "world_bounds": mesh_bounds(obj),
            "object_scale": [round(float(v), 8) for v in obj.scale],
            "vertex_group_count": len(obj.vertex_groups),
            "vertex_groups": list(group_lookup.values()),
            "finger_related_vertex_groups": finger_groups,
            "armature_modifiers": [
                {"name": mod.name, "target": mod.object.name if mod.object else None}
                for mod in obj.modifiers if mod.type == "ARMATURE"
            ],
        })

    armature_rows = []
    for arm in armatures:
        bones = []
        for bone in arm.data.bones:
            bones.append({
                "name": bone.name,
                "parent": bone.parent.name if bone.parent else None,
                "use_deform": bool(bone.use_deform),
                "head": [round(float(v), 6) for v in bone.head_local],
                "tail": [round(float(v), 6) for v in bone.tail_local],
            })
        finger_bones = [bone["name"] for bone in bones if any(term in bone["name"].lower() for term in FINGER_TERMS)]
        armature_rows.append({
            "name": arm.name,
            "scale": [round(float(v), 6) for v in arm.scale],
            "world_bounds": mesh_bounds(arm) if arm.type == "MESH" else None,
            "bone_count": len(bones),
            "deform_bone_count": sum(1 for bone in bones if bone["use_deform"]),
            "finger_related_bones": finger_bones,
            "bones": bones,
            "actions": sorted({action.name for action in bpy.data.actions}),
        })

    report = {
        "asset_path": str(asset_path),
        "asset_sha256": sha256(asset_path),
        "blender_version": bpy.app.version_string,
        "importer": importer_name,
        "object_count": len(objects),
        "objects": [{"name": obj.name, "type": obj.type} for obj in objects],
        "mesh_count": len(meshes),
        "armature_count": len(armatures),
        "meshes": mesh_rows,
        "armatures": armature_rows,
        "hand_rig_evidence": {
            "finger_bone_names_found": sum(len(a["finger_related_bones"]) for a in armature_rows),
            "finger_vertex_groups_found": sum(len(m["finger_related_vertex_groups"]) for m in mesh_rows),
            "warning": "Name-based evidence only; visual and weight-deformation validation is still required.",
        },
        "read_only": True,
    }
    try:
        report["preview_subject"] = render_preview(asset_path, meshes, output_dir, output_key)
    except Exception as exc:
        report["preview_error"] = str(exc)
    return report


def render_preview(asset_path: Path, meshes, output_dir: Path, output_key: str):
    if not meshes:
        return None
    scene = bpy.context.scene
    # For the modular limb kit, prefer a complete hand mesh over a higher-poly foot.
    hand_meshes = [obj for obj in meshes if obj.name.lower().startswith("hand")]
    candidates = hand_meshes if "limbkit" in output_key.lower() and hand_meshes else meshes
    # Frame the principal character/hand mesh, not UI controls or helper objects.
    primary = max(candidates, key=lambda obj: len(obj.data.polygons))
    for obj in meshes:
        obj.hide_render = obj != primary
    # Some source .blend objects are hidden by design; explicitly reveal only the audit subject.
    primary.hide_render = False
    points = [primary.matrix_world @ Vector(corner) for corner in primary.bound_box]
    low = Vector(tuple(min(p[i] for p in points) for i in range(3)))
    high = Vector(tuple(max(p[i] for p in points) for i in range(3)))
    center = (low + high) * 0.5
    extent = max(high - low)
    if extent <= 0:
        extent = 1.0

    camera_data = bpy.data.cameras.new("T73_Audit_Camera")
    camera = bpy.data.objects.new("T73_Audit_Camera", camera_data)
    scene.collection.objects.link(camera)
    camera.location = center + Vector((extent * 2.8, -extent * 3.8, extent * 2.2))
    direction = center - camera.location
    camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = extent * 1.9
    # Close near clipping adaptively so small/centimeter-scale models still render.
    camera_data.clip_start = max(extent * 0.0005, 0.000001)
    camera_data.clip_end = max(extent * 1000.0, 100.0)
    scene.camera = camera

    light_data = bpy.data.lights.new("T73_Audit_Key", "AREA")
    light = bpy.data.objects.new("T73_Audit_Key", light_data)
    scene.collection.objects.link(light)
    light.location = center + Vector((extent * 2, -extent * 2, extent * 3))
    light_data.energy = 1800
    light_data.shape = "DISK"
    light_data.size = extent * 2.0
    light.rotation_euler = (center - light.location).to_track_quat("-Z", "Y").to_euler()

    scene.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items.keys() else "BLENDER_EEVEE"
    scene.render.resolution_x = 900
    scene.render.resolution_y = 900
    scene.render.resolution_percentage = 70
    scene.render.image_settings.file_format = "PNG"
    scene.render.film_transparent = False
    scene.render.filepath = str(output_dir / (output_key + "_preview.png"))
    if scene.world is None:
        scene.world = bpy.data.worlds.new("T73_Audit_World")
    scene.world.color = (0.08, 0.08, 0.08)
    bpy.ops.render.render(write_still=True)
    return primary.name


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    root = args.root.resolve()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    candidates = [
        "HUMAN_M.fbx", "HUMAN_F.fbx", "HUMAN_S.fbx",
        "HUMAN_M.OBJ", "HUMAN_F.OBJ", "HUMAN_S.OBJ",
        "Male 02/FBX/Body.fbx", "Male 02/FBX/Body_Decimated_750k.fbx",
        "Adjustable Mannequin v1.2.blend", "limbKit_02.blend",
        "characters/meshy/meshy_rigged.glb",
    ]
    reports = []
    for rel in candidates:
        path = root / rel
        if not path.is_file():
            continue
        # Keep identical stems with different source formats separate (e.g. HUMAN_M.fbx / HUMAN_M.OBJ).
        output_key = str(Path(rel).with_suffix("")).replace("/", "_").replace(" ", "_")
        output_key += "_" + path.suffix.lower().lstrip(".")
        try:
            row = inspect_scene(path, out, output_key)
            row["status"] = "IMPORTED"
        except Exception as exc:
            row = {
                "asset_path": rel,
                "asset_sha256": sha256(path),
                "status": "IMPORT_FAILED",
                "error": str(exc),
                "traceback": traceback.format_exc(),
                "read_only": True,
            }
        reports.append(row)
        (out / (output_key + "_inventory.json")).write_text(
            json.dumps(row, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"T73_ASSET_RESULT {rel}: {row['status']}", flush=True)

    # Compare each paired FBX/OBJ import to catch unit-scale drift.
    report_by_path = {Path(r.get("asset_path", "")).name: r for r in reports}
    cross_format_comparisons = []
    for profile in ("HUMAN_M", "HUMAN_F", "HUMAN_S"):
        fbx_row = next((r for r in reports if r.get("asset_path", "").endswith(profile + ".fbx")), None)
        obj_row = next((r for r in reports if r.get("asset_path", "").endswith(profile + ".OBJ")), None)
        if not fbx_row or not obj_row or not fbx_row.get("meshes") or not obj_row.get("meshes"):
            continue
        fbx_dims = fbx_row["meshes"][0]["world_bounds"]["dimensions"]
        obj_dims = obj_row["meshes"][0]["world_bounds"]["dimensions"]
        errors = [
            abs(fbx_dims[i] - obj_dims[i]) / max(abs(obj_dims[i]), 1e-9)
            for i in range(3)
        ]
        cross_format_comparisons.append({
            "profile": profile,
            "fbx_dimensions": fbx_dims,
            "obj_dimensions": obj_dims,
            "axis_relative_errors": errors,
            "max_relative_error": max(errors),
            "pass": max(errors) <= 0.005,
        })

    summary = {
        "schema_version": 1,
        "audit": "T7.3 human asset comparative audit",
        "source_commit": __import__("os").environ.get("GITHUB_SHA", "unknown"),
        "blender_version": bpy.app.version_string,
        "assets_attempted": len(reports),
        "assets_imported": sum(1 for r in reports if r.get("status") == "IMPORTED"),
        "assets_failed": sum(1 for r in reports if r.get("status") != "IMPORTED"),
        "cross_format_comparisons": cross_format_comparisons,
        "cross_format_comparisons_passed": bool(cross_format_comparisons) and all(c["pass"] for c in cross_format_comparisons),
        "reports": reports,
        "scope_limitations": [
            "Finger detection is name-based and is not proof of correct deformation.",
            "No pose, weights, topology, materials, or source file is modified.",
            "Visual hand close-up and actual deformation tests remain manual review steps.",
        ],
    }
    (out / "human_asset_comparative_audit.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if not reports or summary["assets_failed"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
