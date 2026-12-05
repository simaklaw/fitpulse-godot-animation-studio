#!/usr/bin/env -S godot --headless --script
## Read-only isolation of source helper-bone deformation contribution at matched timestamps.
## No GLB/FBX export, no animation edits, no procedural keys.
extends SceneTree

const HELPER_NAMES := [
	"clavicle_scap_l", "clavicle_scap_r",
	"clavicle_pec_l", "clavicle_pec_r",
	"clavicle_out_l", "clavicle_out_r",
	"spine_04_latissimus_l", "spine_04_latissimus_r"
]
const SAMPLE_TIMES := [0.0, 0.3666667, 0.8666667, 1.2266667, 1.5333333]

func _initialize() -> void:
	await _run(_args(OS.get_cmdline_user_args()))

func _run(args: Dictionary) -> void:
	for key in ["source", "source-anim", "report"]:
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
	var player := _find_player(root)
	if skeleton == null or player == null:
		_fail(args, "source scene missing Skeleton3D or AnimationPlayer")
		return
	var animation_key := _find_animation_key(player, str(args["source-anim"]))
	if animation_key == "":
		_fail(args, "source animation not found")
		return
	var animation := player.get_animation(animation_key)
	var helper_indices: Dictionary = {}
	for helper_name in HELPER_NAMES:
		var index := skeleton.find_bone(helper_name)
		if index < 0:
			_fail(args, "source helper bone missing: " + helper_name)
			return
		helper_indices[helper_name] = index
	var meshes := _skinned_meshes(root)
	if meshes.is_empty():
		_fail(args, "source scene has no skinned MeshInstance3D")
		return
	if not _register_mesh_skins(meshes, skeleton):
		_fail(args, "could not register source MeshInstance3D skins with the located Skeleton3D")
		return
	await process_frame
	var samples: Array = []
	for time_s in SAMPLE_TIMES:
		if float(time_s) > animation.length + 0.0001:
			_fail(args, "sample time exceeds source animation duration")
			return
		await _seek(player, animation_key, float(time_s), skeleton)
		var full_pose := _bake_all(meshes)
		if full_pose.is_empty():
			_fail(args, "could not bake full source pose at %.4f" % time_s)
			return
		for helper_name in HELPER_NAMES:
			skeleton.reset_bone_pose(int(helper_indices[helper_name]))
		skeleton.force_update_all_bone_transforms()
		await process_frame
		var no_helpers_pose := _bake_all(meshes)
		var all_helpers_delta := _compare_pose_maps(meshes, full_pose, no_helpers_pose)
		var individual: Array = []
		for helper_name in HELPER_NAMES:
			await _seek(player, animation_key, float(time_s), skeleton)
			var before_single := _bake_all(meshes)
			skeleton.reset_bone_pose(int(helper_indices[helper_name]))
			skeleton.force_update_all_bone_transforms()
			await process_frame
			var after_single := _bake_all(meshes)
			individual.append({
				"helper_bone": helper_name,
				"deformation_delta": _compare_pose_maps(meshes, before_single, after_single)
			})
		samples.append({
			"time_s": float(time_s),
			"all_helpers_reset_to_rest": all_helpers_delta,
			"individual_helper_reset": individual
		})
	var report := {
		"task": "T3.2_SOURCE_HELPER_BONE_DEFORMATION_IMPACT",
		"diagnostic_only": true,
		"pass": true,
		"source_scene": str(args["source"]),
		"source_animation": animation_key,
		"source_animation_length_s": animation.length,
		"helper_bones": HELPER_NAMES,
		"sample_times_s": SAMPLE_TIMES,
		"method": "Bake actual skinned source mesh with source animation active, then reset selected helper bone pose(s) to rest and bake again. Compare corresponding mesh vertices in world coordinates. No exported asset is written.",
		"production_motion_modified": false,
		"glb_or_fbx_written": false,
		"samples": samples
	}
	_write_report(str(args["report"]), report)
	print("SOURCE HELPER DEFORMATION AUDIT: %d timestamps; %d helper bones; diagnostic only" % [samples.size(), HELPER_NAMES.size()])
	for sample in samples:
		var d: Dictionary = sample["all_helpers_reset_to_rest"]
		print("t=%.4fs all-helper reset: mean=%.6fmm p95=%.6fmm p99=%.6fmm max=%.6fmm; vertices >5mm=%d" % [
			sample["time_s"], d["mean_displacement_m"] * 1000.0, d["p95_displacement_m"] * 1000.0,
			d["p99_displacement_m"] * 1000.0, d["max_displacement_m"] * 1000.0, d["vertices_over_5mm"]
		])
	quit(0)

func _register_mesh_skins(meshes: Array, skeleton: Skeleton3D) -> bool:
	for instance_value in meshes:
		var mesh_instance: MeshInstance3D = instance_value as MeshInstance3D
		if mesh_instance == null or mesh_instance.get_skin() == null:
			push_error("source MeshInstance3D has no Skin resource")
			return false
		var expected_path: NodePath = mesh_instance.get_path_to(skeleton)
		if expected_path.is_empty():
			push_error("could not derive a relative Skeleton3D path for " + str(mesh_instance.get_path()))
			return false
		# Rebind explicitly after scene instantiation: imported .scn Skin resources can
		# exist while the MeshInstance3D has no valid SkinReference attached to its Skeleton3D.
		mesh_instance.set_skeleton_path(expected_path)
		var resolved_skeleton: Node = mesh_instance.get_node_or_null(mesh_instance.get_skeleton_path())
		if resolved_skeleton != skeleton:
			push_error("MeshInstance3D skeleton path did not resolve to the source Skeleton3D: " + str(mesh_instance.get_path()))
			return false
		if mesh_instance.get_skin_reference() == null:
			push_error("MeshInstance3D SkinReference was not registered after skeleton rebinding: " + str(mesh_instance.get_path()))
			return false
		print("SKIN REGISTERED: %s -> %s" % [mesh_instance.get_path(), expected_path])
	return true

func _bake_all(meshes: Array) -> Dictionary:
	var result: Dictionary = {}
	for instance_value in meshes:
		var mesh_instance: MeshInstance3D = instance_value as MeshInstance3D
		var baked: ArrayMesh = mesh_instance.bake_mesh_from_current_skeleton_pose()
		if baked == null:
			return {}
		result[str(mesh_instance.get_path())] = baked
	return result

func _compare_pose_maps(meshes: Array, before: Dictionary, after: Dictionary) -> Dictionary:
	var all_displacements: Array[float] = []
	var max_displacement := 0.0
	var vertices_over_1mm := 0
	var vertices_over_5mm := 0
	var vertices_over_10mm := 0
	var mesh_rows: Array = []
	for instance_value in meshes:
		var mesh_instance: MeshInstance3D = instance_value as MeshInstance3D
		var key := str(mesh_instance.get_path())
		if not before.has(key) or not after.has(key):
			continue
		var mesh_a: ArrayMesh = before[key]
		var mesh_b: ArrayMesh = after[key]
		var mesh_max := 0.0
		var mesh_sum := 0.0
		var mesh_count := 0
		for surface_index in mini(mesh_a.get_surface_count(), mesh_b.get_surface_count()):
			var arrays_a := mesh_a.surface_get_arrays(surface_index)
			var arrays_b := mesh_b.surface_get_arrays(surface_index)
			var vertices_a: PackedVector3Array = arrays_a[Mesh.ARRAY_VERTEX]
			var vertices_b: PackedVector3Array = arrays_b[Mesh.ARRAY_VERTEX]
			if vertices_a.size() != vertices_b.size():
				continue
			for vertex_index in vertices_a.size():
				var mesh_world_transform: Transform3D = mesh_instance.global_transform
				var world_a: Vector3 = mesh_world_transform * vertices_a[vertex_index]
				var world_b: Vector3 = mesh_world_transform * vertices_b[vertex_index]
				var displacement: float = world_a.distance_to(world_b)
				all_displacements.append(displacement)
				max_displacement = maxf(max_displacement, displacement)
				mesh_max = maxf(mesh_max, displacement)
				mesh_sum += displacement
				mesh_count += 1
				if displacement > 0.001:
					vertices_over_1mm += 1
				if displacement > 0.005:
					vertices_over_5mm += 1
				if displacement > 0.01:
					vertices_over_10mm += 1
		mesh_rows.append({
			"mesh_node": key,
			"vertex_count": mesh_count,
			"mean_displacement_m": mesh_sum / maxf(float(mesh_count), 1.0),
			"max_displacement_m": mesh_max
		})
	all_displacements.sort()
	var count := all_displacements.size()
	var sum := 0.0
	for value in all_displacements:
		sum += value
	return {
		"vertex_count": count,
		"mean_displacement_m": sum / maxf(float(count), 1.0),
		"p95_displacement_m": _percentile(all_displacements, 0.95),
		"p99_displacement_m": _percentile(all_displacements, 0.99),
		"max_displacement_m": max_displacement,
		"vertices_over_1mm": vertices_over_1mm,
		"vertices_over_5mm": vertices_over_5mm,
		"vertices_over_10mm": vertices_over_10mm,
		"meshes": mesh_rows
	}

func _percentile(values: Array[float], fraction: float) -> float:
	if values.is_empty():
		return 0.0
	var index := clampi(int(ceil(fraction * float(values.size()))) - 1, 0, values.size() - 1)
	return values[index]

func _skinned_meshes(root: Node) -> Array:
	var result: Array = []
	var queue: Array[Node] = [root]
	while not queue.is_empty():
		var node: Node = queue.pop_back()
		if node is MeshInstance3D and node.get_skin() != null and node.mesh != null:
			result.append(node)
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

func _find_player(node: Node) -> AnimationPlayer:
	if node is AnimationPlayer:
		return node
	for child in node.get_children():
		var found := _find_player(child)
		if found != null:
			return found
	return null

func _find_animation_key(player: AnimationPlayer, wanted: String) -> String:
	for library_name in player.get_animation_library_list():
		var library := player.get_animation_library(library_name)
		for animation_name in library.get_animation_list():
			if str(animation_name).to_lower() == wanted.to_lower():
				return str(animation_name) if str(library_name) == "" else str(library_name) + "/" + str(animation_name)
	return ""

func _seek(player: AnimationPlayer, key: String, time_s: float, skeleton: Skeleton3D) -> void:
	player.play(key)
	player.seek(time_s, true)
	player.pause()
	await process_frame
	skeleton.force_update_all_bone_transforms()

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

func _fail(args: Dictionary, message: String) -> void:
	_write_report(str(args.get("report", "out/source_helper_deformation_report.json")), {
		"task": "T3.2_SOURCE_HELPER_BONE_DEFORMATION_IMPACT",
		"diagnostic_only": true,
		"pass": false,
		"error": message
	})
	push_error(message)
	quit(1)
