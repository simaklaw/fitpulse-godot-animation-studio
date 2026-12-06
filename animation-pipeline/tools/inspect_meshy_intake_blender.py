#!/usr/bin/env python3
"""Read-only Blender audit and review renders for owner-supplied Meshy GLB intake."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import bpy
import bmesh
from mathutils import Vector


def arguments() -> tuple[Path, Path, Path]:
    argv = sys.argv
    if "--" not in argv:
        raise SystemExit("usage: blender -b --python inspect_meshy_intake_blender.py -- input.glb report.json out_dir")
    tail = argv[argv.index("--") + 1 :]
    if len(tail) != 3:
        raise SystemExit("expected: input.glb report.json out_dir")
    return Path(tail[0]), Path(tail[1]), Path(tail[2])


def matrix_point(obj, point):
    return obj.matrix_world @ point


def connected_component_count(mesh):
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
        union(int(edge.vertices[0]), int(edge.vertices[1]))
    return len({find(i) for i in range(len(parent))}) if parent else 0


def object_metrics(obj):
    mesh = obj.data
    bm = bmesh.new()
    bm.from_mesh(mesh)
    nonmanifold = sum(not edge.is_manifold for edge in bm.edges)
    boundary = sum(edge.is_boundary for edge in bm.edges)
    bm.free()
    groups = {g.index: g.name for g in obj.vertex_groups}
    sums = []
    influence_counts = []
    zero = 0
    for vertex in mesh.vertices:
        weights = [float(g.weight) for g in vertex.groups if g.weight > 1e-6]
        if not weights:
            zero += 1
        sums.append(sum(weights))
        influence_counts.append(len(weights))
    bounds = [matrix_point(obj, Vector(corner)) for corner in obj.bound_box]
    return {
        "name": obj.name,
        "vertices": len(mesh.vertices),
        "triangles": sum(max(0, len(poly.vertices) - 2) for poly in mesh.polygons),
        "connected_components": connected_component_count(mesh),
        "boundary_edges": boundary,
        "nonmanifold_edges": nonmanifold,
        "world_bounds_min": [round(min(p[i] for p in bounds), 6) for i in range(3)],
        "world_bounds_max": [round(max(p[i] for p in bounds), 6) for i in range(3)],
        "vertex_group_count": len(obj.vertex_groups),
        "skinning": {
            "weighted_vertices": len(sums) - zero,
            "zero_weight_vertices": zero,
            "max_influences": max(influence_counts, default=0),
            "weight_sum_min": round(min(sums), 8) if sums else None,
            "weight_sum_mean": round(sum(sums) / len(sums), 8) if sums else None,
            "weight_sum_max": round(max(sums), 8) if sums else None,
            "rows_outside_1_plus_minus_1e_3": sum(abs(value - 1.0) > 1e-3 for value in sums if value > 0),
            "groups": sorted(groups.values()),
        },
    }


def weighted_group_summary(meshes, group_name, threshold=0.05):
    points = []
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for obj in meshes:
        group = obj.vertex_groups.get(group_name)
        if group is None:
            continue
        evaluated_obj = obj.evaluated_get(depsgraph)
        evaluated_mesh = evaluated_obj.to_mesh()
        try:
            for index, vertex in enumerate(evaluated_mesh.vertices):
                if index < len(obj.data.vertices) and any(
                    item.group == group.index and item.weight >= threshold
                    for item in obj.data.vertices[index].groups
                ):
                    points.append(evaluated_obj.matrix_world @ vertex.co)
        finally:
            evaluated_obj.to_mesh_clear()
    if not points:
        return {"weighted_vertices": 0, "world_bounds_min": None, "world_bounds_max": None, "center": None}
    lo = [min(point[i] for point in points) for i in range(3)]
    hi = [max(point[i] for point in points) for i in range(3)]
    return {
        "weighted_vertices": len(points),
        "minimum_group_weight": threshold,
        "world_bounds_min": [round(float(value), 6) for value in lo],
        "world_bounds_max": [round(float(value), 6) for value in hi],
        "center": [round(float((lo[i] + hi[i]) * 0.5), 6) for i in range(3)],
    }


def weighted_group_topology(meshes, group_name, threshold=0.05):
    """Measure connectivity of the hand-weighted vertex subset without modifying the mesh."""
    summaries = []
    for obj in meshes:
        group = obj.vertex_groups.get(group_name)
        if group is None:
            continue
        selected = {
            vertex.index
            for vertex in obj.data.vertices
            if any(item.group == group.index and item.weight >= threshold for item in vertex.groups)
        }
        if not selected:
            continue
        adjacency = {index: set() for index in selected}
        selected_edges = []
        for edge in obj.data.edges:
            a, b = map(int, edge.vertices)
            if a in selected and b in selected:
                adjacency[a].add(b)
                adjacency[b].add(a)
                selected_edges.append((a, b))
        remaining = set(selected)
        component_sizes = []
        while remaining:
            seed = remaining.pop()
            stack = [seed]
            size = 0
            while stack:
                current = stack.pop()
                size += 1
                neighbours = adjacency[current] & remaining
                remaining.difference_update(neighbours)
                stack.extend(neighbours)
            component_sizes.append(size)
        selected_face_edge_use = {}
        selected_faces = 0
        for polygon in obj.data.polygons:
            vertices = [int(index) for index in polygon.vertices]
            if len(vertices) >= 3 and all(index in selected for index in vertices):
                selected_faces += 1
                for i, a in enumerate(vertices):
                    b = vertices[(i + 1) % len(vertices)]
                    key = (min(a, b), max(a, b))
                    selected_face_edge_use[key] = selected_face_edge_use.get(key, 0) + 1
        summaries.append({
            "mesh": obj.name,
            "threshold": threshold,
            "weighted_vertices": len(selected),
            "induced_edges": len(selected_edges),
            "connected_components": len(component_sizes),
            "largest_component_sizes": sorted(component_sizes, reverse=True)[:12],
            "isolated_vertices": sum(not neighbours for neighbours in adjacency.values()),
            "fully_selected_faces": selected_faces,
            "selected_face_boundary_edges": sum(count == 1 for count in selected_face_edge_use.values()),
            "selected_face_nonmanifold_edges": sum(count > 2 for count in selected_face_edge_use.values()),
        })
    return summaries



def spatial_group_surface_topology(meshes, group_name, threshold=0.05, padding_ratio=0.25):
    """Measure actual faces in a spatial hand crop, independent of vertex-group membership.

    The hand group is used only to locate the crop. Faces and connectivity are then
    measured from the original mesh surface, so sparse skin weights cannot split
    an otherwise continuous hand into artificial islands.
    """
    summaries = []
    for obj in meshes:
        group = obj.vertex_groups.get(group_name)
        if group is None:
            continue
        weighted_points = [
            obj.matrix_world @ vertex.co
            for vertex in obj.data.vertices
            if any(item.group == group.index and item.weight >= threshold for item in vertex.groups)
        ]
        if not weighted_points:
            summaries.append({
                "mesh": obj.name,
                "threshold": threshold,
                "status": "NO_HAND_WEIGHTED_VERTICES",
                "selected_faces": 0,
                "surface_components": 0,
            })
            continue

        lo = [min(point[i] for point in weighted_points) for i in range(3)]
        hi = [max(point[i] for point in weighted_points) for i in range(3)]
        longest_span = max(hi[i] - lo[i] for i in range(3))
        padding = max(longest_span * padding_ratio, 0.01)
        crop_lo = [lo[i] - padding for i in range(3)]
        crop_hi = [hi[i] + padding for i in range(3)]

        bm = bmesh.new()
        bm.from_mesh(obj.data)
        bm.verts.ensure_lookup_table()
        adjacency = {}
        selected_vertices = set()
        edge_face_use = {}
        actual_boundary_edges = set()
        actual_nonmanifold_edges = set()
        selected_faces = 0

        for face in bm.faces:
            world_center = sum(
                (obj.matrix_world @ vertex.co for vertex in face.verts),
                Vector((0.0, 0.0, 0.0)),
            ) / len(face.verts)
            if not all(crop_lo[i] <= world_center[i] <= crop_hi[i] for i in range(3)):
                continue
            selected_faces += 1
            vertex_ids = [vertex.index for vertex in face.verts]
            for vertex_id in vertex_ids:
                selected_vertices.add(vertex_id)
                adjacency.setdefault(vertex_id, set())
            for edge in face.edges:
                a, b = sorted((edge.verts[0].index, edge.verts[1].index))
                key = (a, b)
                edge_face_use[key] = edge_face_use.get(key, 0) + 1
                adjacency.setdefault(a, set()).add(b)
                adjacency.setdefault(b, set()).add(a)
                if edge.is_boundary:
                    actual_boundary_edges.add(key)
                if not edge.is_manifold:
                    actual_nonmanifold_edges.add(key)

        remaining = set(selected_vertices)
        component_sizes = []
        while remaining:
            seed = remaining.pop()
            stack = [seed]
            size = 0
            while stack:
                current = stack.pop()
                size += 1
                neighbours = adjacency.get(current, set()) & remaining
                remaining.difference_update(neighbours)
                stack.extend(neighbours)
            component_sizes.append(size)
        bm.free()

        summaries.append({
            "mesh": obj.name,
            "threshold": threshold,
            "status": "MEASURED",
            "crop_padding_ratio": padding_ratio,
            "weighted_anchor_vertices": len(weighted_points),
            "crop_bounds_min": [round(float(value), 6) for value in crop_lo],
            "crop_bounds_max": [round(float(value), 6) for value in crop_hi],
            "selected_faces": selected_faces,
            "selected_surface_vertices": len(selected_vertices),
            "surface_components": len(component_sizes),
            "largest_surface_component_sizes": sorted(component_sizes, reverse=True)[:12],
            "crop_border_edges": sum(count == 1 for count in edge_face_use.values()),
            "true_mesh_boundary_edges_in_crop": len(actual_boundary_edges),
            "true_nonmanifold_edges_in_crop": len(actual_nonmanifold_edges),
        })
    return summaries


def set_camera(scene, target, position, ortho_scale, output_path):
    output_path = output_path.resolve()
    camera_data = bpy.data.cameras.new("ReviewCamera")
    camera = bpy.data.objects.new("ReviewCamera", camera_data)
    scene.collection.objects.link(camera)
    camera.location = position
    direction = Vector(target) - camera.location
    camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = ortho_scale
    scene.camera = camera
    scene.render.filepath = str(output_path)
    bpy.ops.render.render(write_still=True)
    rendered_image = bpy.data.images.load(str(output_path), check_existing=False)
    try:
        pixels = rendered_image.pixels
        red_samples = [float(pixels[i]) for i in range(0, len(pixels), 4 * 32)]
        contrast_range = round(max(red_samples) - min(red_samples), 5) if red_samples else 0.0
    finally:
        bpy.data.images.remove(rendered_image)
    if "_hand_" in output_path.name and contrast_range < 0.02:
        raise RuntimeError(f"empty or nearly uniform hand render: {output_path.name} ({contrast_range})")
    bpy.data.objects.remove(camera, do_unlink=True)
    bpy.data.cameras.remove(camera_data)
    return contrast_range


def configure_render(scene):
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x = 1000
    scene.render.resolution_y = 1000
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.film_transparent = False
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "MATERIAL"
    scene.display.shading.background_type = "WORLD"
    scene.display.shading.show_cavity = True
    scene.display.shading.cavity_type = "BOTH"
    scene.display.shading.show_shadows = True
    scene.display.shading.show_specular_highlight = True
    if scene.world is None:
        scene.world = bpy.data.worlds.new("ReviewWorld")
    scene.world.color = (0.76, 0.76, 0.76)


def render_views(scene, meshes, armatures, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    all_points = [obj.matrix_world @ Vector(corner) for obj in meshes for corner in obj.bound_box]
    if not all_points:
        return [], {}
    lo = Vector(tuple(min(p[i] for p in all_points) for i in range(3)))
    hi = Vector(tuple(max(p[i] for p in all_points) for i in range(3)))
    center = (lo + hi) * 0.5
    dims = hi - lo
    span = max(dims.x, dims.y, dims.z, 0.1)
    outputs = []
    render_contrast = {}
    name = "full_body_front.png"
    render_contrast[name] = set_camera(scene, center, center + Vector((0, -span * 2.5, 0)), max(dims.x, dims.z) * 1.18, out_dir / name)
    outputs.append(name)
    name = "full_body_side.png"
    render_contrast[name] = set_camera(scene, center, center + Vector((span * 2.5, 0, 0)), max(dims.y, dims.z) * 1.18, out_dir / name)
    outputs.append(name)

    for side in ("Left", "Right"):
        geometry = weighted_group_summary(meshes, f"{side}Hand")
        if geometry["center"] is None:
            if armatures:
                raise RuntimeError(f"rigged intake has no weighted mesh vertices for {side}Hand; close-up cannot be rendered")
            continue
        focus = Vector(geometry["center"])
        lo = Vector(geometry["world_bounds_min"])
        hi = Vector(geometry["world_bounds_max"])
        hand_span = max((hi - lo).x, (hi - lo).y, (hi - lo).z, 0.08)
        scale = max(hand_span * 2.2, 0.18)
        views = (
            ("front", focus + Vector((0, -scale * 3, 0))),
            ("side", focus + Vector((scale * 2.2, -scale * 2.2, scale * 1.0))),
            ("top", focus + Vector((0, 0, scale * 3))),
        )
        for name, position in views:
            filename = f"{side.lower()}_hand_{name}.png"
            render_contrast[filename] = set_camera(scene, focus, position, scale, out_dir / filename)
            outputs.append(filename)
    return outputs, render_contrast


def set_scene_to_armature_rest_pose(scene, armatures):
    """Render the imported mesh in its authored bind/rest pose, never in a Meshy preview clip."""
    disabled_actions = []
    for obj in list(scene.objects):
        animation_data = obj.animation_data
        if animation_data is None:
            continue
        if animation_data.action is not None:
            disabled_actions.append({
                "object": obj.name,
                "action": animation_data.action.name,
            })
            animation_data.action = None
        for track in animation_data.nla_tracks:
            track.mute = True

    for armature in armatures:
        armature.data.pose_position = "REST"

    # Evaluate object transforms at the first scene frame after animations are disabled.
    scene.frame_set(scene.frame_start)
    return disabled_actions


def main():
    source, report_path, out_dir = arguments()
    source = source.resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(source))
    meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    armatures = [obj for obj in bpy.context.scene.objects if obj.type == "ARMATURE"]
    bones = []
    if armatures:
        bones = [bone.name for bone in armatures[0].data.bones]
    mesh_data = [object_metrics(obj) for obj in meshes]
    scene = bpy.context.scene
    configure_render(scene)
    disabled_actions = set_scene_to_armature_rest_pose(scene, armatures)
    images, render_contrast = render_views(scene, meshes, armatures, out_dir)
    report = {
        "source": source.name,
        "source_sha256": digest,
        "source_bytes": source.stat().st_size,
        "blender_version": bpy.app.version_string,
        "diagnostic_only": True,
        "source_asset_modified": False,
        "production_animation_created": False,
        "render_pose": {
            "mode": "REST",
            "scene_frame": scene.frame_current,
            "disabled_actions": disabled_actions,
            "diagnostic_only": True,
        },
        "mesh_object_count": len(meshes),
        "armature_count": len(armatures),
        "joints": len(bones),
        "joint_names": bones,
        "finger_bone_names": [name for name in bones if any(token in name.lower() for token in ("finger", "thumb", "index", "middle", "ring", "pinky", "little", "metacarpal"))],
        "hand_geometry_by_weight_group": {
            side: weighted_group_summary(meshes, f"{side}Hand") for side in ("Left", "Right")
        },
        "hand_topology_by_weight_group": {
            side: weighted_group_topology(meshes, f"{side}Hand") for side in ("Left", "Right")
        },
        "hand_surface_topology_spatial_crop": {
            side: spatial_group_surface_topology(meshes, f"{side}Hand") for side in ("Left", "Right")
        },
        "meshes": mesh_data,
        "images": images,
        "render_contrast_range": render_contrast,
    }
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(report_path), "meshes": len(meshes), "armatures": len(armatures), "joints": len(bones), "finger_bones": report["finger_bone_names"], "images": images}, ensure_ascii=False))


if __name__ == "__main__":
    main()
