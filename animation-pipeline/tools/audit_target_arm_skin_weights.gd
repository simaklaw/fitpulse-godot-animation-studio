#!/usr/bin/env -S godot --headless --script
## Read-only audit of Meshy v2 target skin weights on mapped arm and torso bones.
extends SceneTree

const TARGET_BONES := [
	"Spine02", "Spine01", "Spine",
	"LeftShoulder", "LeftArm", "LeftForeArm", "LeftHand",
	"RightShoulder", "RightArm", "RightForeArm", "RightHand"
]
const ARM_CHILD_BONES := {
	"LeftShoulder": "LeftArm",
	"LeftArm": "LeftForeArm",
	"LeftForeArm": "LeftHand",
	"RightShoulder": "RightArm",
	"RightArm": "RightForeArm",
	"RightForeArm": "RightHand",
	"Spine02": "Spine01",
	"Spine01": "Spine"
}

func _initialize() -> void:
	await _run(_args(OS.get_cmdline_user_args()))

func _run(args: Dictionary) -> void:
	for key in ["target", "report"]:
		if not args.has(key):
			_fail(args, "missing --%s" % key)
			return
	var document := GLTFDocument.new()
	var state := GLTFState.new()
	var target_path := ProjectSettings.globalize_path(str(args["target"]))
	if document.append_from_file(target_path, state) != OK:
		_fail(args, "could not load target GLB")
		return
	var root := document.generate_scene(state)
	if root == null:
		_fail(args, "could not generate target GLB scene")
		return
	get_root().add_child(root)
	await process_frame
	var skeleton := _find_skeleton(root)
	if skeleton == null:
		_fail(args, "target GLB has no Skeleton3D")
		return
	var totals: Dictionary = {}
	var mesh_rows: Array = []
	var total_nonzero_slots := 0
	var unknown_slots := 0
	var total_weight := 0.0
	var target_skin: Skin = null
	var queue: Array[Node] = [root]
	while not queue.is_empty():
		var node: Node = queue.pop_back()
		if node is MeshInstance3D:
			var instance := node as MeshInstance3D
			var skin := instance.get_skin()
			if instance.mesh != null and skin != null:
				if target_skin == null:
					target_skin = skin
				var mesh_result := _audit_mesh(instance, skeleton, skin)
				mesh_rows.append(mesh_result)
				total_nonzero_slots += int(mesh_result["nonzero_influence_slots"])
				unknown_slots += int(mesh_result["unknown_nonzero_influence_slots"])
				total_weight += float(mesh_result["total_nonzero_weight"])
				for bone_name in mesh_result["bones"]:
					var row: Dictionary = mesh_result["bones"][bone_name]
					var aggregate: Dictionary = totals.get(bone_name, {
						"nonzero_influence_slots": 0,
						"weighted_vertex_indices": {},
						"total_weight": 0.0,
						"max_single_vertex_weight": 0.0,
						"weighted_position_sum": Vector3.ZERO,
						"min_position": Vector3(INF, INF, INF),
						"max_position": Vector3(-INF, -INF, -INF)
					})
					aggregate["nonzero_influence_slots"] += int(row["nonzero_influence_slots"])
					for vertex_key in row["weighted_vertex_indices"]:
						aggregate["weighted_vertex_indices"][vertex_key] = true
					aggregate["total_weight"] += float(row["total_weight"])
					aggregate["max_single_vertex_weight"] = maxf(float(aggregate["max_single_vertex_weight"]), float(row["max_single_vertex_weight"]))
					aggregate["weighted_position_sum"] = aggregate["weighted_position_sum"] + row["weighted_position_sum"]
					aggregate["min_position"] = Vector3(
						minf(aggregate["min_position"].x, row["min_position"].x),
						minf(aggregate["min_position"].y, row["min_position"].y),
						minf(aggregate["min_position"].z, row["min_position"].z)
					)
					aggregate["max_position"] = Vector3(
						maxf(aggregate["max_position"].x, row["max_position"].x),
						maxf(aggregate["max_position"].y, row["max_position"].y),
						maxf(aggregate["max_position"].z, row["max_position"].z)
					)
					totals[bone_name] = aggregate
		for child in node.get_children():
			queue.append(child)
	if mesh_rows.is_empty():
		_fail(args, "no skinned target MeshInstance3D found")
		return
	var hips_index := skeleton.find_bone("Hips")
	var head_index := skeleton.find_bone("Head")
	var torso_height := 0.0
	if hips_index >= 0 and head_index >= 0:
		torso_height = skeleton.get_bone_global_rest(hips_index).origin.distance_to(skeleton.get_bone_global_rest(head_index).origin)
	var bone_rows: Array = []
	for bone_name in TARGET_BONES:
		var row: Dictionary = totals.get(bone_name, {
			"nonzero_influence_slots": 0,
			"weighted_vertex_indices": {},
			"total_weight": 0.0,
			"max_single_vertex_weight": 0.0,
			"weighted_position_sum": Vector3.ZERO,
			"min_position": Vector3.ZERO,
			"max_position": Vector3.ZERO
		})
		var vertex_count: int = int(row["weighted_vertex_indices"].size())
		var centroid := Vector3.ZERO
		if float(row["total_weight"]) > 0.000001:
			centroid = row["weighted_position_sum"] / float(row["total_weight"])
		var bone_index := skeleton.find_bone(bone_name)
		var bind_index := _find_bind_index(target_skin, skeleton, bone_index) if target_skin != null and bone_index >= 0 else -1
		var pivot_alignment: Dictionary = {"available": false}
		if bind_index >= 0 and float(row["total_weight"]) > 0.000001:
			var bone_rest_global := skeleton.get_bone_global_rest(bone_index)
			var rest_palette := bone_rest_global * target_skin.get_bind_pose(bind_index)
			var centroid_skeleton := rest_palette * centroid
			var pivot_offset := centroid_skeleton - bone_rest_global.origin
			var child_length := 0.0
			var child_name := str(ARM_CHILD_BONES.get(bone_name, ""))
			if child_name != "":
				var child_index := skeleton.find_bone(child_name)
				if child_index >= 0:
					child_length = bone_rest_global.origin.distance_to(skeleton.get_bone_global_rest(child_index).origin)
			pivot_alignment = {
				"available": true,
				"skin_bind_index": bind_index,
				"bone_rest_pivot_skeleton": _vec3_array(bone_rest_global.origin),
				"weighted_centroid_skeleton": _vec3_array(centroid_skeleton),
				"pivot_to_weighted_centroid_offset_skeleton_units": _vec3_array(pivot_offset),
				"pivot_to_weighted_centroid_distance_skeleton_units": pivot_offset.length(),
				"pivot_to_weighted_centroid_distance_in_torso_heights": pivot_offset.length() / maxf(torso_height, 0.000001),
				"child_bone": child_name if child_name != "" else null,
				"child_segment_length_skeleton_units": child_length,
				"offset_to_child_segment_length_ratio": pivot_offset.length() / child_length if child_length > 0.000001 else null,
				"rest_palette_transform": _transform_dict(rest_palette)
			}
		bone_rows.append({
			"bone": bone_name,
			"present_in_skeleton": bone_index >= 0,
			"nonzero_influence_slots": row["nonzero_influence_slots"],
			"weighted_vertex_count": vertex_count,
			"total_weight": row["total_weight"],
			"share_of_all_nonzero_weight": float(row["total_weight"]) / maxf(total_weight, 0.000001),
			"max_single_vertex_weight": row["max_single_vertex_weight"],
			"weighted_vertex_centroid_mesh_local": _vec3_array(centroid),
			"weighted_vertex_min_mesh_local": _vec3_array(row["min_position"]),
			"weighted_vertex_max_mesh_local": _vec3_array(row["max_position"]),
			"pivot_alignment": pivot_alignment
		})
	var report := {
		"task": "T3.2_MESHY_V2_TARGET_ARM_SKIN_WEIGHT_AUDIT",
		"diagnostic_only": true,
		"target_glb": str(args["target"]),
		"target_skeleton_bone_count": skeleton.get_bone_count(),
		"target_torso_height_skeleton_units": torso_height,
		"mesh_count": mesh_rows.size(),
		"nonzero_influence_slots": total_nonzero_slots,
		"unknown_nonzero_influence_slots": unknown_slots,
		"all_resolved": unknown_slots == 0,
		"total_nonzero_weight": total_weight,
		"mapped_arm_and_torso_bones": bone_rows,
		"meshes": mesh_rows
	}
	_write_report(str(args["report"]), report)
	print("MESHY TARGET ARM SKIN WEIGHTS: all_resolved=%s; %d mapped arm/torso bones; unknown=%d/%d" % [
		str(report["all_resolved"]), bone_rows.size(), unknown_slots, total_nonzero_slots
	])
	for row in bone_rows:
		print("%s: weighted_vertices=%d; share=%.4f%%; max_weight=%.4f" % [
			row["bone"], row["weighted_vertex_count"], 100.0 * row["share_of_all_nonzero_weight"], row["max_single_vertex_weight"]
		])
	quit(0 if unknown_slots == 0 else 1)

func _audit_mesh(instance: MeshInstance3D, skeleton: Skeleton3D, skin: Skin) -> Dictionary:
	var bones: Dictionary = {}
	var nonzero_slots := 0
	var unknown_slots := 0
	var total_weight := 0.0
	for surface_index in instance.mesh.get_surface_count():
		var arrays := instance.mesh.surface_get_arrays(surface_index)
		var vertices: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
		var bone_indices: PackedInt32Array = arrays[Mesh.ARRAY_BONES]
		var weights: PackedFloat32Array = arrays[Mesh.ARRAY_WEIGHTS]
		if bone_indices.is_empty() or weights.is_empty():
			continue
		if bone_indices.size() != weights.size() or bone_indices.size() % maxi(vertices.size(), 1) != 0:
			return {
				"node": str(instance.get_path()),
				"pass": false,
				"error": "bone/weight array lengths are incompatible",
				"nonzero_influence_slots": 0,
				"unknown_nonzero_influence_slots": 1,
				"total_nonzero_weight": 0.0,
				"bones": {}
			}
		var influences_per_vertex := bone_indices.size() / maxi(vertices.size(), 1)
		for slot in bone_indices.size():
			var weight := float(weights[slot])
			if weight <= 0.000001:
				continue
			nonzero_slots += 1
			total_weight += weight
			var bind_index := int(bone_indices[slot])
			var bone_name := ""
			if bind_index >= 0 and bind_index < skin.get_bind_count():
				bone_name = str(skin.get_bind_name(bind_index))
				if bone_name == "":
					var resolved_bone := skin.get_bind_bone(bind_index)
					if resolved_bone >= 0 and resolved_bone < skeleton.get_bone_count():
						bone_name = str(skeleton.get_bone_name(resolved_bone))
			if bone_name == "":
				unknown_slots += 1
				continue
			var vertex_index := int(slot / influences_per_vertex)
			var position := vertices[vertex_index]
			var row: Dictionary = bones.get(bone_name, {
				"nonzero_influence_slots": 0,
				"weighted_vertex_indices": {},
				"total_weight": 0.0,
				"max_single_vertex_weight": 0.0,
				"weighted_position_sum": Vector3.ZERO,
				"min_position": Vector3(INF, INF, INF),
				"max_position": Vector3(-INF, -INF, -INF)
			})
			row["nonzero_influence_slots"] += 1
			row["weighted_vertex_indices"][vertex_index] = true
			row["total_weight"] += weight
			row["max_single_vertex_weight"] = maxf(float(row["max_single_vertex_weight"]), weight)
			row["weighted_position_sum"] = row["weighted_position_sum"] + position * weight
			row["min_position"] = Vector3(
				minf(row["min_position"].x, position.x),
				minf(row["min_position"].y, position.y),
				minf(row["min_position"].z, position.z)
			)
			row["max_position"] = Vector3(
				maxf(row["max_position"].x, position.x),
				maxf(row["max_position"].y, position.y),
				maxf(row["max_position"].z, position.z)
			)
			bones[bone_name] = row
	return {
		"node": str(instance.get_path()),
		"pass": unknown_slots == 0,
		"skin_bind_count": skin.get_bind_count(),
		"nonzero_influence_slots": nonzero_slots,
		"unknown_nonzero_influence_slots": unknown_slots,
		"total_nonzero_weight": total_weight,
		"bones": bones
	}

func _find_bind_index(skin: Skin, skeleton: Skeleton3D, bone_index: int) -> int:
	for bind_index in skin.get_bind_count():
		var bind_name := str(skin.get_bind_name(bind_index))
		var named_index := skeleton.find_bone(bind_name) if bind_name != "" else -1
		var bind_bone := skin.get_bind_bone(bind_index)
		if named_index >= 0 and named_index == bone_index:
			return bind_index
		if named_index < 0 and bind_bone == bone_index:
			return bind_index
	return -1

func _transform_dict(value: Transform3D) -> Dictionary:
	return {
		"origin": _vec3_array(value.origin),
		"rotation_xyzw": [value.basis.get_rotation_quaternion().x, value.basis.get_rotation_quaternion().y, value.basis.get_rotation_quaternion().z, value.basis.get_rotation_quaternion().w],
		"scale": _vec3_array(value.basis.get_scale())
	}

func _find_skeleton(node: Node) -> Skeleton3D:
	if node is Skeleton3D:
		return node
	for child in node.get_children():
		var found := _find_skeleton(child)
		if found != null:
			return found
	return null

func _fail(args: Dictionary, message: String) -> void:
	_write_report(str(args.get("report", "out/target_arm_skin_weight_report.json")), {
		"task": "T3.2_MESHY_V2_TARGET_ARM_SKIN_WEIGHT_AUDIT",
		"diagnostic_only": true,
		"pass": false,
		"error": message
	})
	push_error(message)
	quit(1)

func _write_report(path: String, report: Dictionary) -> void:
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(path.get_base_dir()))
	var file := FileAccess.open(path, FileAccess.WRITE)
	if file == null:
		push_error("could not write report: " + path)
		return
	file.store_string(JSON.stringify(report, "\t") + "\n")
	file.close()

func _vec3_array(value: Vector3) -> Array:
	return [value.x, value.y, value.z]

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
