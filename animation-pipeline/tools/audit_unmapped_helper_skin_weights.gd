#!/usr/bin/env -S godot --headless --script
## Read-only audit of source helper-bone skin weights omitted by the 24-joint Meshy target.
extends SceneTree

const MAPPED_SPINE_NAMES := ["spine_04", "spine_05"]
const HELPER_NAMES := [
	"clavicle_scap_l", "clavicle_scap_r",
	"clavicle_pec_l", "clavicle_pec_r",
	"clavicle_out_l", "clavicle_out_r",
	"spine_04_latissimus_l", "spine_04_latissimus_r"
]

func _initialize() -> void:
	await _run(_args(OS.get_cmdline_user_args()))

func _run(args: Dictionary) -> void:
	for key in ["source", "report"]:
		if not args.has(key):
			_fail(args, "missing --%s" % key)
			return
	var packed := load(str(args["source"])) as PackedScene
	if packed == null:
		_fail(args, "could not load source PackedScene")
		return
	var root := packed.instantiate()
	get_root().add_child(root)
	await process_frame
	var skeleton := _find_skeleton(root)
	if skeleton == null:
		_fail(args, "source scene has no Skeleton3D")
		return
	var mesh_rows: Array = []
	var totals: Dictionary = {}
	var unknown_influence_slots := 0
	var nonzero_influence_slots := 0
	var queue: Array[Node] = [root]
	while not queue.is_empty():
		var node: Node = queue.pop_back()
		if node is MeshInstance3D:
			var instance := node as MeshInstance3D
			var mesh := instance.mesh
			var skin := instance.get_skin()
			if mesh != null and skin != null:
				var mesh_row := _audit_mesh(instance, skeleton, skin)
				mesh_rows.append(mesh_row)
				unknown_influence_slots += int(mesh_row["unknown_nonzero_influence_slots"])
				nonzero_influence_slots += int(mesh_row["nonzero_influence_slots"])
				for bone_name in mesh_row["bones"]:
					var row: Dictionary = mesh_row["bones"][bone_name]
					var aggregate: Dictionary = totals.get(bone_name, {
						"nonzero_influence_slots": 0,
						"weighted_vertex_count": 0,
						"total_weight": 0.0,
						"max_single_vertex_weight": 0.0
					})
					aggregate["nonzero_influence_slots"] += int(row["nonzero_influence_slots"])
					aggregate["weighted_vertex_count"] += int(row["weighted_vertex_count"])
					aggregate["total_weight"] += float(row["total_weight"])
					aggregate["max_single_vertex_weight"] = maxf(float(aggregate["max_single_vertex_weight"]), float(row["max_single_vertex_weight"]))
					totals[bone_name] = aggregate
		for child in node.get_children():
			queue.append(child)
	if mesh_rows.is_empty():
		_fail(args, "no skinned MeshInstance3D with bone/weight arrays found")
		return
	var helper_rows: Array = []
	var mapped_spine_rows: Array = []
	var all_weight := 0.0
	var helper_weight := 0.0
	var mapped_spine_weight := 0.0
	for bone_name in totals:
		all_weight += float(totals[bone_name]["total_weight"])
	for mapped_name in MAPPED_SPINE_NAMES:
		var mapped_row: Dictionary = totals.get(mapped_name, {
			"nonzero_influence_slots": 0,
			"weighted_vertex_count": 0,
			"total_weight": 0.0,
			"max_single_vertex_weight": 0.0
		})
		mapped_spine_weight += float(mapped_row["total_weight"])
		mapped_spine_rows.append({
			"bone": mapped_name,
			"mapped_in_spatial_map": true,
			"weighted_vertex_count": mapped_row["weighted_vertex_count"],
			"nonzero_influence_slots": mapped_row["nonzero_influence_slots"],
			"total_weight": mapped_row["total_weight"],
			"share_of_all_nonzero_weight": float(mapped_row["total_weight"]) / maxf(all_weight, 0.000001),
			"max_single_vertex_weight": mapped_row["max_single_vertex_weight"]
		})
	for helper_name in HELPER_NAMES:
		var row: Dictionary = totals.get(helper_name, {
			"nonzero_influence_slots": 0,
			"weighted_vertex_count": 0,
			"total_weight": 0.0,
			"max_single_vertex_weight": 0.0
		})
		helper_weight += float(row["total_weight"])
		helper_rows.append({
			"bone": helper_name,
			"present_in_skeleton": skeleton.find_bone(helper_name) >= 0,
			"nonzero_influence_slots": row["nonzero_influence_slots"],
			"weighted_vertex_count": row["weighted_vertex_count"],
			"total_weight": row["total_weight"],
			"share_of_all_nonzero_weight": float(row["total_weight"]) / maxf(all_weight, 0.000001),
			"max_single_vertex_weight": row["max_single_vertex_weight"]
		})
	var report := {
		"task": "T3.2_SOURCE_UNMAPPED_HELPER_SKIN_WEIGHT_AUDIT",
		"diagnostic_only": true,
		"source_scene": str(args["source"]),
		"source_skeleton_bone_count": skeleton.get_bone_count(),
		"mesh_count": mesh_rows.size(),
		"nonzero_influence_slots": nonzero_influence_slots,
		"unknown_nonzero_influence_slots": unknown_influence_slots,
		"all_resolved": unknown_influence_slots == 0,
		"total_nonzero_weight": all_weight,
		"mapped_spine_bones": mapped_spine_rows,
		"total_mapped_spine_weight": mapped_spine_weight,
		"mapped_spine_share_of_all_nonzero_weight": mapped_spine_weight / maxf(all_weight, 0.000001),
		"helper_bones": helper_rows,
		"total_helper_weight": helper_weight,
		"helper_share_of_all_nonzero_weight": helper_weight / maxf(all_weight, 0.000001),
		"meshes": mesh_rows
	}
	_write_report(str(args["report"]), report)
	print("SOURCE HELPER SKIN WEIGHTS: %d unmapped helpers, total helper weight %.6f / %.6f (%.3f%%); mapped spine share=%.3f%%; unresolved slots=%d/%d" % [
		helper_rows.size(), helper_weight, all_weight, 100.0 * helper_weight / maxf(all_weight, 0.000001),
		100.0 * mapped_spine_weight / maxf(all_weight, 0.000001), unknown_influence_slots, nonzero_influence_slots
	])
	for row in helper_rows:
		print("%s: weighted_vertices=%d influence_slots=%d weight_share=%.4f%%" % [
			row["bone"], row["weighted_vertex_count"], row["nonzero_influence_slots"], 100.0 * row["share_of_all_nonzero_weight"]
		])
	quit(0 if unknown_influence_slots == 0 else 1)

func _audit_mesh(instance: MeshInstance3D, skeleton: Skeleton3D, skin: Skin) -> Dictionary:
	var bones: Dictionary = {}
	var nonzero_slots := 0
	var unknown_slots := 0
	var surface_rows: Array = []
	for surface_index in instance.mesh.get_surface_count():
		var arrays := instance.mesh.surface_get_arrays(surface_index)
		var vertices: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
		var bone_indices: PackedInt32Array = arrays[Mesh.ARRAY_BONES]
		var weights: PackedFloat32Array = arrays[Mesh.ARRAY_WEIGHTS]
		if bone_indices.is_empty() or weights.is_empty():
			surface_rows.append({"surface": surface_index, "vertex_count": vertices.size(), "has_bone_weights": false})
			continue
		if bone_indices.size() != weights.size() or bone_indices.size() % maxi(vertices.size(), 1) != 0:
			return {
				"node": str(instance.get_path()),
				"pass": false,
				"error": "bone/weight array lengths are incompatible",
				"surface": surface_index,
				"vertices": vertices.size(),
				"bone_indices": bone_indices.size(),
				"weights": weights.size()
			}
		var influences_per_vertex := bone_indices.size() / maxi(vertices.size(), 1)
		var per_surface: Dictionary = {}
		for slot in bone_indices.size():
			var weight := float(weights[slot])
			if weight <= 0.000001:
				continue
			nonzero_slots += 1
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
			var row: Dictionary = per_surface.get(bone_name, {
				"nonzero_influence_slots": 0,
				"weighted_vertex_indices": {},
				"total_weight": 0.0,
				"max_single_vertex_weight": 0.0
			})
			row["nonzero_influence_slots"] += 1
			row["weighted_vertex_indices"][int(slot / influences_per_vertex)] = true
			row["total_weight"] += weight
			row["max_single_vertex_weight"] = maxf(float(row["max_single_vertex_weight"]), weight)
			per_surface[bone_name] = row
		for bone_name in per_surface:
			var surface_row: Dictionary = per_surface[bone_name]
			var aggregate: Dictionary = bones.get(bone_name, {
				"nonzero_influence_slots": 0,
				"weighted_vertex_count": 0,
				"total_weight": 0.0,
				"max_single_vertex_weight": 0.0
			})
			aggregate["nonzero_influence_slots"] += int(surface_row["nonzero_influence_slots"])
			aggregate["weighted_vertex_count"] += surface_row["weighted_vertex_indices"].size()
			aggregate["total_weight"] += float(surface_row["total_weight"])
			aggregate["max_single_vertex_weight"] = maxf(float(aggregate["max_single_vertex_weight"]), float(surface_row["max_single_vertex_weight"]))
			bones[bone_name] = aggregate
		surface_rows.append({
			"surface": surface_index,
			"vertex_count": vertices.size(),
			"influences_per_vertex": influences_per_vertex,
			"nonzero_influence_slots": nonzero_slots,
			"resolved_bone_count": per_surface.size()
		})
	return {
		"node": str(instance.get_path()),
		"pass": unknown_slots == 0,
		"skin_bind_count": skin.get_bind_count(),
		"nonzero_influence_slots": nonzero_slots,
		"unknown_nonzero_influence_slots": unknown_slots,
		"bones": bones,
		"surfaces": surface_rows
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
	_write_report(str(args.get("report", "out/helper_skin_weight_report.json")), {
		"task": "T3.2_SOURCE_UNMAPPED_HELPER_SKIN_WEIGHT_AUDIT",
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
