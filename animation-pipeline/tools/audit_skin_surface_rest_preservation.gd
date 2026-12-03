#!/usr/bin/env -S godot --headless --script
## Read-only comparison of baked Meshy surface at rest before/after diagnostic rest remap.
extends SceneTree

var failures: Array[String] = []

func _initialize() -> void:
	await _run()

func _run() -> void:
	var args := _args(OS.get_cmdline_user_args())
	for key in ["reference", "candidate", "report"]:
		if not args.has(key):
			_finish(args, false, "missing --%s" % key)
			return
	var reference_root := _load_scene(str(args["reference"]))
	if reference_root == null:
		_finish(args, false, "could not load reference GLB")
		return
	var candidate_root := _load_scene(str(args["candidate"]))
	if candidate_root == null:
		_finish(args, false, "could not load candidate GLB")
		return
	get_root().add_child(reference_root)
	get_root().add_child(candidate_root)
	await process_frame
	await RenderingServer.frame_post_draw
	var reference_skeleton := _find_skeleton(reference_root)
	var candidate_skeleton := _find_skeleton(candidate_root)
	if reference_skeleton == null or candidate_skeleton == null:
		_finish(args, false, "reference or candidate GLB has no Skeleton3D")
		return
	_reset_rest_pose(reference_root, reference_skeleton)
	_reset_rest_pose(candidate_root, candidate_skeleton)
	await process_frame
	await RenderingServer.frame_post_draw
	var arm_rest_deltas: Array = []
	var max_arm_rest_delta := 0.0
	var arm_rest_change_count := 0
	var arm_bones := ["LeftShoulder", "LeftArm", "LeftForeArm", "LeftHand", "RightShoulder", "RightArm", "RightForeArm", "RightHand"]
	for bone_name in arm_bones:
		var reference_index := reference_skeleton.find_bone(bone_name)
		var candidate_index := candidate_skeleton.find_bone(bone_name)
		if reference_index < 0 or candidate_index < 0:
			_finish(args, false, "missing arm bone in reference/candidate: " + bone_name)
			return
		var reference_origin := reference_skeleton.get_bone_rest(reference_index).origin
		var candidate_origin := candidate_skeleton.get_bone_rest(candidate_index).origin
		var delta := reference_origin.distance_to(candidate_origin)
		max_arm_rest_delta = maxf(max_arm_rest_delta, delta)
		if delta > 0.01:
			arm_rest_change_count += 1
		arm_rest_deltas.append({
			"bone": bone_name,
			"reference_local_rest_translation": _vec3_array(reference_origin),
			"candidate_local_rest_translation": _vec3_array(candidate_origin),
			"delta_skeleton_units": delta
		})
	if arm_rest_change_count != arm_bones.size():
		_finish(args, false, "exported GLB did not preserve the diagnostic rest change on all 8 arm bones", {
			"changed_bone_count": arm_rest_change_count,
			"expected_bone_count": arm_bones.size(),
			"arm_rest_deltas": arm_rest_deltas
		})
		return
	var reference_meshes := _mesh_inventory(reference_root)
	var candidate_meshes := _mesh_inventory(candidate_root)
	var ref_paths: Array = reference_meshes.keys()
	var cand_paths: Array = candidate_meshes.keys()
	ref_paths.sort()
	cand_paths.sort()
	if ref_paths != cand_paths:
		_finish(args, false, "MeshInstance3D path inventory differs", {
			"reference_paths": ref_paths,
			"candidate_paths": cand_paths
		})
		return
	var per_mesh: Array = []
	var max_position_error := 0.0
	var mean_position_error_sum := 0.0
	var total_vertices := 0
	var max_normal_angle := 0.0
	var total_normals := 0
	var all_pass := true
	for mesh_path in ref_paths:
		var reference_instance: MeshInstance3D = reference_meshes[mesh_path]
		var candidate_instance: MeshInstance3D = candidate_meshes[mesh_path]
		var reference_baked := _bake_or_use_source_mesh(reference_instance)
		var candidate_baked := _bake_or_use_source_mesh(candidate_instance)
		if reference_baked == null or candidate_baked == null:
			all_pass = false
			per_mesh.append({
				"path": str(mesh_path),
				"pass": false,
				"error": "bake_mesh_from_current_skeleton_pose failed"
			})
			continue
		if reference_baked.get_surface_count() != candidate_baked.get_surface_count():
			all_pass = false
			per_mesh.append({
				"path": str(mesh_path),
				"pass": false,
				"error": "surface count differs",
				"reference_surfaces": reference_baked.get_surface_count(),
				"candidate_surfaces": candidate_baked.get_surface_count()
			})
			continue
		var reference_mesh_world := reference_instance.global_transform
		var candidate_mesh_world := candidate_instance.global_transform
		var mesh_max_position := 0.0
		var mesh_position_sum := 0.0
		var mesh_max_local_position := 0.0
		var mesh_local_position_sum := 0.0
		var mesh_vertex_count := 0
		var mesh_max_normal := 0.0
		var mesh_normal_count := 0
		var surface_rows: Array = []
		for surface_index in reference_baked.get_surface_count():
			var reference_arrays := reference_baked.surface_get_arrays(surface_index)
			var candidate_arrays := candidate_baked.surface_get_arrays(surface_index)
			var reference_vertices: PackedVector3Array = reference_arrays[Mesh.ARRAY_VERTEX]
			var candidate_vertices: PackedVector3Array = candidate_arrays[Mesh.ARRAY_VERTEX]
			if reference_vertices.size() != candidate_vertices.size():
				all_pass = false
				surface_rows.append({
					"surface": surface_index,
					"pass": false,
					"error": "vertex count differs",
					"reference_vertices": reference_vertices.size(),
					"candidate_vertices": candidate_vertices.size()
				})
				continue
			var surface_max_position := 0.0
			var surface_sum_position := 0.0
			var surface_max_local_position := 0.0
			var surface_sum_local_position := 0.0
			for vertex_index in reference_vertices.size():
				var reference_local_vertex := reference_vertices[vertex_index]
				var candidate_local_vertex := candidate_vertices[vertex_index]
				var local_error := reference_local_vertex.distance_to(candidate_local_vertex)
				var reference_world_vertex := reference_mesh_world * reference_local_vertex
				var candidate_world_vertex := candidate_mesh_world * candidate_local_vertex
				var world_error := reference_world_vertex.distance_to(candidate_world_vertex)
				surface_max_position = maxf(surface_max_position, world_error)
				surface_sum_position += world_error
				surface_max_local_position = maxf(surface_max_local_position, local_error)
				surface_sum_local_position += local_error
			var surface_mean_position := surface_sum_position / maxf(float(reference_vertices.size()), 1.0)
			var surface_mean_local_position := surface_sum_local_position / maxf(float(reference_vertices.size()), 1.0)
			mesh_max_position = maxf(mesh_max_position, surface_max_position)
			mesh_position_sum += surface_sum_position
			mesh_max_local_position = maxf(mesh_max_local_position, surface_max_local_position)
			mesh_local_position_sum += surface_sum_local_position
			mesh_vertex_count += reference_vertices.size()
			var normal_max_angle := 0.0
			var normal_count := 0
			var reference_normals: PackedVector3Array = reference_arrays[Mesh.ARRAY_NORMAL]
			var candidate_normals: PackedVector3Array = candidate_arrays[Mesh.ARRAY_NORMAL]
			if reference_normals.size() != candidate_normals.size():
				all_pass = false
				surface_rows.append({
					"surface": surface_index,
					"pass": false,
					"error": "normal count differs",
					"reference_normals": reference_normals.size(),
					"candidate_normals": candidate_normals.size(),
					"max_position_error": surface_max_position,
					"mean_position_error": surface_mean_position
				})
				continue
			for normal_index in reference_normals.size():
				var reference_normal := (reference_mesh_world.basis.inverse().transposed() * reference_normals[normal_index]).normalized()
				var candidate_normal := (candidate_mesh_world.basis.inverse().transposed() * candidate_normals[normal_index]).normalized()
				var angle := rad_to_deg(reference_normal.angle_to(candidate_normal))
				normal_max_angle = maxf(normal_max_angle, angle)
				normal_count += 1
			mesh_max_normal = maxf(mesh_max_normal, normal_max_angle)
			mesh_normal_count += normal_count
			var surface_pass := surface_max_position <= 0.0001 and normal_max_angle <= 0.05
			all_pass = all_pass and surface_pass
			surface_rows.append({
				"surface": surface_index,
				"pass": surface_pass,
				"vertex_count": reference_vertices.size(),
				"normal_count": normal_count,
				"max_position_error_world_m": surface_max_position,
				"mean_position_error_world_m": surface_mean_position,
				"max_position_error_mesh_local": surface_max_local_position,
				"mean_position_error_mesh_local": surface_mean_local_position,
				"max_normal_angle_degrees": normal_max_angle
			})
		var mesh_mean_position := mesh_position_sum / maxf(float(mesh_vertex_count), 1.0)
		var mesh_mean_local_position := mesh_local_position_sum / maxf(float(mesh_vertex_count), 1.0)
		max_position_error = maxf(max_position_error, mesh_max_position)
		mean_position_error_sum += mesh_position_sum
		total_vertices += mesh_vertex_count
		max_normal_angle = maxf(max_normal_angle, mesh_max_normal)
		total_normals += mesh_normal_count
		var mesh_pass := mesh_max_position <= 0.0001 and mesh_max_normal <= 0.05 and surface_rows.size() == reference_baked.get_surface_count()
		per_mesh.append({
			"path": str(mesh_path),
			"pass": mesh_pass,
			"skinned_reference": reference_instance.get_skin() != null,
			"skinned_candidate": candidate_instance.get_skin() != null,
			"surface_count": reference_baked.get_surface_count(),
			"vertex_count": mesh_vertex_count,
			"normal_count": mesh_normal_count,
			"max_position_error_world_m": mesh_max_position,
			"mean_position_error_world_m": mesh_mean_position,
			"max_position_error_mesh_local": mesh_max_local_position,
			"mean_position_error_mesh_local": mesh_mean_local_position,
			"max_normal_angle_degrees": mesh_max_normal,
			"surfaces": surface_rows
		})
		all_pass = all_pass and mesh_pass
	var report := {
		"task": "T3.2_DIAGNOSTIC_ARM_REST_SKIN_SURFACE_PRESERVATION",
		"diagnostic_only": true,
		"production_retargeter_modified": false,
		"animation_keys_created": false,
		"comparison": "reference target GLB baked at rest vs diagnostic arm-rest-remapped GLB baked at rest",
		"reference_glb": str(args["reference"]),
		"candidate_glb": str(args["candidate"]),
		"vertex_position_tolerance_world_m": 0.0001,
		"normal_angle_tolerance_degrees": 0.05,
		"mesh_count": per_mesh.size(),
		"arm_rest_change_count": arm_rest_change_count,
		"max_arm_rest_delta_skeleton_units": max_arm_rest_delta,
		"arm_rest_deltas": arm_rest_deltas,
		"total_vertices": total_vertices,
		"total_normals": total_normals,
		"max_position_error": max_position_error,
		"mean_position_error": mean_position_error_sum / maxf(float(total_vertices), 1.0),
		"max_normal_angle_degrees": max_normal_angle,
		"meshes": per_mesh,
		"pass": all_pass
	}
	_write_report(str(args["report"]), report)
	print("REST SKIN SURFACE PRESERVATION %s" % ("PASS" if all_pass else "FAIL"))
	print("Meshes=%d vertices=%d max_world_position_error=%.9f m mean_world_position_error=%.9f m max_normal_angle=%.6f deg" % [
		per_mesh.size(), total_vertices, max_position_error, report["mean_position_error"], max_normal_angle
	])
	quit(0 if all_pass else 1)

func _load_scene(path: String) -> Node:
	var document := GLTFDocument.new()
	var state := GLTFState.new()
	var error := document.append_from_file(ProjectSettings.globalize_path(path), state)
	if error != OK:
		push_error("Could not load GLB %s: %s" % [path, error_string(error)])
		return null
	return document.generate_scene(state)

func _reset_rest_pose(root: Node, skeleton: Skeleton3D) -> void:
	var queue: Array[Node] = [root]
	while not queue.is_empty():
		var node: Node = queue.pop_back()
		if node is AnimationPlayer:
			node.stop()
		for child in node.get_children():
			queue.append(child)
	skeleton.reset_bone_poses()
	skeleton.force_update_all_bone_transforms()

func _mesh_inventory(root: Node) -> Dictionary:
	var result: Dictionary = {}
	var queue: Array[Node] = [root]
	while not queue.is_empty():
		var node: Node = queue.pop_back()
		if node is MeshInstance3D:
			result[str(root.get_path_to(node))] = node
		for child in node.get_children():
			queue.append(child)
	return result

func _find_skeleton(node: Node) -> Skeleton3D:
	if node is Skeleton3D:
		return node
	for child in node.get_children():
		var found := _find_skeleton(child)
		if found != null:
			return found
	return null

func _bake_or_use_source_mesh(instance: MeshInstance3D) -> ArrayMesh:
	if instance.get_skin() != null:
		return instance.bake_mesh_from_current_skeleton_pose()
	var source_mesh := instance.mesh as ArrayMesh
	return source_mesh

func _vec3_array(value: Vector3) -> Array:
	return [value.x, value.y, value.z]

func _write_report(path: String, report: Dictionary) -> void:
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(path.get_base_dir()))
	var file := FileAccess.open(path, FileAccess.WRITE)
	if file == null:
		push_error("Could not write report: " + path)
		return
	file.store_string(JSON.stringify(report, "\t") + "\n")
	file.close()

func _finish(args: Dictionary, passed: bool, message: String, details: Dictionary = {}) -> void:
	var report := {
		"task": "T3.2_DIAGNOSTIC_ARM_REST_SKIN_SURFACE_PRESERVATION",
		"diagnostic_only": true,
		"pass": passed,
		"error": message,
		"details": details
	}
	if args.has("report"):
		_write_report(str(args["report"]), report)
	push_error(message)
	quit(0 if passed else 1)

func _args(raw: PackedStringArray) -> Dictionary:
	var result: Dictionary = {}
	var index := 0
	while index < raw.size():
		var token := str(raw[index])
		if token.begins_with("--") and index + 1 < raw.size():
			result[token.trim_prefix("--")] = raw[index + 1]
			index += 2
		else:
			index += 1
	return result
