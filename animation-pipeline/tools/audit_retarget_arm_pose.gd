#!/usr/bin/env -S godot --headless --script
## T3.2 Phase 3 diagnostic-only source/target bone-pose comparison.
## Reads the original AnimStack scene and the already-retargeted GLB; never edits motion or writes GLB.
extends SceneTree

const FPS := 30.0
const KNOWN_WRIST_SAMPLE := 11.0 / FPS
const RetargetMath = preload("res://animation-pipeline/tools/retarget_math.gd")
const ARM_TARGET_BONES := [
	"LeftShoulder", "LeftArm", "LeftForeArm", "LeftHand",
	"RightShoulder", "RightArm", "RightForeArm", "RightHand"
]

func _initialize() -> void:
	await _run(_args(OS.get_cmdline_user_args()))

func _run(args: Dictionary) -> void:
	for key in ["source", "source-anim", "target", "target-anim", "map", "report"]:
		if not args.has(key):
			_fail("missing --%s" % key)
			return

	var source_scene := load(str(args["source"])) as PackedScene
	if source_scene == null:
		_fail("could not load source PackedScene: %s" % args["source"])
		return
	var source_root := source_scene.instantiate()
	get_root().add_child(source_root)
	var source_skeleton := _find_skeleton(source_root)
	var source_player := _find_player(source_root)
	if source_skeleton == null or source_player == null:
		_fail("source scene is missing Skeleton3D or AnimationPlayer")
		return

	var target_document := GLTFDocument.new()
	var target_state := GLTFState.new()
	var target_path := ProjectSettings.globalize_path(str(args["target"]))
	if target_document.append_from_file(target_path, target_state) != OK:
		_fail("could not load target GLB: %s" % target_path)
		return
	var target_root := target_document.generate_scene(target_state)
	get_root().add_child(target_root)
	var target_skeleton := _find_skeleton(target_root)
	var target_player := _find_player(target_root)
	if target_skeleton == null or target_player == null:
		_fail("target GLB is missing Skeleton3D or AnimationPlayer")
		return
	await process_frame
	if not source_skeleton.is_inside_tree() or not target_skeleton.is_inside_tree():
		_fail("source and target skeletons did not enter SceneTree")
		return

	var source_key := _find_animation_key(source_player, str(args["source-anim"]))
	var target_key := _find_animation_key(target_player, str(args["target-anim"]))
	if source_key == "" or target_key == "":
		_fail("requested animation missing; source=%s target=%s" % [source_key, target_key])
		return
	var source_animation := _get_animation(source_player, source_key)
	var target_animation := _get_animation(target_player, target_key)
	var duration := minf(source_animation.length, target_animation.length)
	if duration <= 0.0:
		_fail("common animation duration is not positive")
		return

	var map_text := FileAccess.get_file_as_string(str(args["map"]))
	var map_value = JSON.parse_string(map_text)
	if typeof(map_value) != TYPE_DICTIONARY or not map_value.has("bone_map"):
		_fail("bone map JSON is invalid")
		return
	var map_document: Dictionary = map_value
	var pairs: Array = []
	var arm_pairs: Array = []
	var source_to_target: Dictionary = {}
	for entry in map_document["bone_map"]:
		if entry.get("ue") == null:
			continue
		var source_name := str(entry.get("ue", ""))
		var target_name := str(entry.get("meshy", ""))
		if source_name == "":
			continue
		var source_index := source_skeleton.find_bone(source_name)
		var target_index := target_skeleton.find_bone(target_name)
		if source_index < 0 or target_index < 0:
			_fail("mapped arm bone missing: %s -> %s" % [source_name, target_name])
			return
		var pair := {"source_name": source_name, "source_index": source_index, "target_name": target_name, "target_index": target_index}
		pairs.append(pair)
		source_to_target[source_name] = target_name
		if target_name in ARM_TARGET_BONES:
			arm_pairs.append(pair)
	if arm_pairs.size() != ARM_TARGET_BONES.size() or pairs.size() != int(map_document.get("expected_mapped_count", -1)):
		_fail("expected %d mapped joints including 8 arm-chain joints; got %d total and %d arm" % [map_document.get("expected_mapped_count", -1), pairs.size(), arm_pairs.size()])
		return

	var source_torso_name := "spine_03"
	var target_torso_name := str(source_to_target.get(source_torso_name, "Spine"))
	var source_torso := source_skeleton.find_bone(source_torso_name)
	var source_hips := source_skeleton.find_bone("pelvis")
	var source_head := source_skeleton.find_bone("head")
	var target_torso := target_skeleton.find_bone(target_torso_name)
	var target_hips := target_skeleton.find_bone("Hips")
	var target_head := target_skeleton.find_bone("Head")
	if [source_torso, source_hips, source_head, target_torso, target_hips, target_head].min() < 0:
		_fail("required torso/hips/head reference bone missing")
		return

	var bottom_time: float = await _find_source_hips_minimum(source_player, source_key, source_skeleton, source_hips, duration)
	var recovery_time := duration * 0.8
	var times: Array[float] = [0.0]
	_add_time(times, KNOWN_WRIST_SAMPLE, duration)
	_add_time(times, bottom_time, duration)
	_add_time(times, recovery_time, duration)
	_add_time(times, duration, duration)
	times.sort()
	var unique_times: Array[float] = []
	for time_s in times:
		if unique_times.is_empty() or absf(time_s - unique_times[-1]) > 0.00001:
			unique_times.append(time_s)

	var inventory := {
		"source": _skeleton_inventory(source_root, source_skeleton, pairs, true),
		"target": _skeleton_inventory(target_root, target_skeleton, pairs, false)
	}
	var source_rest_frame := _sample_frame(source_skeleton, source_torso, source_hips, source_head, pairs, true, true)
	var target_rest_frame := _sample_frame(target_skeleton, target_torso, target_hips, target_head, pairs, false, true)
	var rest_pose_comparison := _compare_segments(source_rest_frame, target_rest_frame)
	var rest_joint_position_comparison := _compare_joint_positions(source_rest_frame, target_rest_frame)
	var samples: Array = []
	for time_s in unique_times:
		await _seek(source_player, source_key, time_s, source_skeleton)
		await _seek(target_player, target_key, time_s, target_skeleton)
		var source_frame := _sample_frame(source_skeleton, source_torso, source_hips, source_head, pairs, true)
		var target_frame := _sample_frame(target_skeleton, target_torso, target_hips, target_head, pairs, false)
		samples.append({
			"time_s": time_s,
			"landmark": _landmark(time_s, duration, bottom_time, recovery_time),
			"source": source_frame,
			"target": target_frame,
			"comparison": _compare_segments(source_frame, target_frame),
			"joint_position_comparison": _compare_joint_positions(source_frame, target_frame),
			"expected_vs_actual_retargeted_global_rotations": _compare_global_rotations(source_skeleton, target_skeleton, pairs)
		})

	var report := {
		"task": "T3.2_PHASE3_SOURCE_TARGET_ARM_POSE_AUDIT",
		"diagnostic_only": true,
		"production_motion_modified": false,
		"glb_written": false,
		"source_scene": str(args["source"]),
		"source_scene_sha256": _sha256_file(ProjectSettings.globalize_path(str(args["source"]))),
		"source_animation": source_key,
		"source_torso_anchor_bone": source_torso_name,
		"target_glb": str(args["target"]),
		"target_glb_sha256": _sha256_file(target_path),
		"target_animation": target_key,
		"target_torso_anchor_bone": target_torso_name,
		"common_duration_s": duration,
		"hips_minimum_scan_fps": FPS,
		"sample_times_s": unique_times,
		"source_hips_minimum_time_s": bottom_time,
		"known_source_wrist_sample_s": KNOWN_WRIST_SAMPLE,
		"comparison_method": "Segment directions are normalized joint-to-joint vectors in the common Godot world frame. Joint positions are torso-origin-relative world-axis coordinates normalized by each rig's own hips-to-head distance. Local bone axes are not compared directly across rigs.",
		"mesh_skin_summary": {"source": _scene_skin_summary(source_root, source_skeleton), "target": _scene_skin_summary(target_root, target_skeleton)},
		"mapped_bones": pairs.map(func(pair): return {"source": pair["source_name"], "target": pair["target_name"]}),
		"mapped_arm_chain": arm_pairs.map(func(pair): return _pair_parent_map(source_skeleton, target_skeleton, pair, source_to_target)),
		"skeleton_inventory": inventory,
		"rest_pose": {"source": source_rest_frame, "target": target_rest_frame, "comparison": rest_pose_comparison, "joint_position_comparison": rest_joint_position_comparison},
		"samples": samples,
		"source_animation_track_inventory": _animation_track_inventory(source_animation),
		"target_animation_track_inventory": _animation_track_inventory(target_animation)
	}
	var report_path := ProjectSettings.globalize_path(str(args["report"]))
	var report_file := FileAccess.open(report_path, FileAccess.WRITE)
	if report_file == null:
		_fail("could not open diagnostic report: %s" % report_path)
		return
	report_file.store_string(JSON.stringify(report, "\t"))
	report_file.close()
	print("DIAGNOSTIC-ONLY arm pose audit: %d matched samples, source bottom %.4fs, report=%s" % [samples.size(), bottom_time, report_path])
	quit(0)

func _animation_track_inventory(animation: Animation) -> Array:
	var tracks: Array = []
	for track_index in animation.get_track_count():
		var track_type := animation.track_get_type(track_index)
		var type_name := "OTHER"
		match track_type:
			Animation.TYPE_POSITION_3D:
				type_name = "POSITION_3D"
			Animation.TYPE_ROTATION_3D:
				type_name = "ROTATION_3D"
			Animation.TYPE_SCALE_3D:
				type_name = "SCALE_3D"
			Animation.TYPE_VALUE:
				type_name = "VALUE"
			Animation.TYPE_BLEND_SHAPE:
				type_name = "BLEND_SHAPE"
			Animation.TYPE_METHOD:
				type_name = "METHOD"
			Animation.TYPE_BEZIER:
				type_name = "BEZIER"
			Animation.TYPE_AUDIO:
				type_name = "AUDIO"
			Animation.TYPE_ANIMATION:
				type_name = "ANIMATION"
		tracks.append({
			"index": track_index,
			"type": int(track_type),
			"type_name": type_name,
			"path": str(animation.track_get_path(track_index)),
			"key_count": animation.track_get_key_count(track_index)
		})
	return tracks

func _sample_frame(skeleton: Skeleton3D, torso_index: int, hips_index: int, head_index: int, pairs: Array, is_source: bool, use_rest: bool = false) -> Dictionary:
	var torso_transform := skeleton.get_bone_global_rest(torso_index) if use_rest else skeleton.get_bone_global_pose(torso_index)
	var hips_transform := skeleton.get_bone_global_rest(hips_index) if use_rest else skeleton.get_bone_global_pose(hips_index)
	var head_transform := skeleton.get_bone_global_rest(head_index) if use_rest else skeleton.get_bone_global_pose(head_index)
	var torso_world: Transform3D = skeleton.global_transform * torso_transform
	var hips_world: Transform3D = skeleton.global_transform * hips_transform
	var head_world: Transform3D = skeleton.global_transform * head_transform
	var torso_height_world_m := maxf(hips_world.origin.distance_to(head_world.origin), 0.000001)
	var torso_inverse := torso_world.affine_inverse()
	var hips_in_torso := torso_inverse * hips_world.origin
	var head_in_torso := torso_inverse * head_world.origin
	var torso_height_local := maxf(hips_in_torso.distance_to(head_in_torso), 0.000001)
	var bones: Dictionary = {}
	for pair in pairs:
		var index := int(pair["source_index"] if is_source else pair["target_index"])
		var source_name := str(pair["source_name"])
		var target_name := str(pair["target_name"])
		var bone_local := skeleton.get_bone_rest(index) if use_rest else skeleton.get_bone_pose(index)
		var bone_global := skeleton.get_bone_global_rest(index) if use_rest else skeleton.get_bone_global_pose(index)
		var world_pose: Transform3D = skeleton.global_transform * bone_global
		var torso_relative := torso_inverse * world_pose
		var normalized_position: Vector3 = torso_relative.origin / torso_height_local
		var torso_relative_world_position: Vector3 = (world_pose.origin - torso_world.origin) / torso_height_world_m
		var torso_relative_rotation := (torso_world.basis.get_rotation_quaternion().inverse() * world_pose.basis.get_rotation_quaternion()).normalized()
		bones[target_name] = {
			"bone_name": source_name if is_source else target_name,
			"mapped_source_bone": source_name,
			"index": index,
			"pose_local": _transform_dict(bone_local),
			"pose_local_rotation_xyzw": _quat_array(bone_local.basis.get_rotation_quaternion()),
			"pose_global_skeleton": _transform_dict(bone_global),
			"world_position_m": _vec3_array(world_pose.origin),
			"torso_relative_world_position_in_torso_heights": _vec3_array(torso_relative_world_position),
			"torso_relative_position_in_torso_heights": _vec3_array(normalized_position),
			"torso_relative_rotation_xyzw": _quat_array(torso_relative_rotation)
		}
	var segments := _segment_directions(bones, torso_height_world_m)
	var diagnostic_bones := _sample_diagnostic_bones(skeleton, torso_inverse, torso_height_local, is_source, use_rest)
	return {
		"state": "rest_pose" if use_rest else "evaluated_animation_pose",
		"skeleton_world_transform": _transform_dict(skeleton.global_transform),
		"torso_height_hips_to_head_world_m": torso_height_world_m,
		"torso_height_hips_to_head_local_units": torso_height_local,
		"bones": bones,
		"diagnostic_bones": diagnostic_bones,
		"segments": segments
	}

func _sample_diagnostic_bones(skeleton: Skeleton3D, torso_inverse: Transform3D, torso_height_local: float, is_source: bool, use_rest: bool) -> Dictionary:
	var result: Dictionary = {}
	if not is_source:
		return result
	var names := ["spine_04", "spine_05", "clavicle_scap_l", "clavicle_scap_r", "clavicle_pec_l", "clavicle_pec_r", "clavicle_out_l", "clavicle_out_r", "spine_04_latissimus_l", "spine_04_latissimus_r"]
	for name in names:
		var index := skeleton.find_bone(name)
		if index < 0:
			continue
		var parent_index := skeleton.get_bone_parent(index)
		var local_transform := skeleton.get_bone_rest(index) if use_rest else skeleton.get_bone_pose(index)
		var global_transform := skeleton.get_bone_global_rest(index) if use_rest else skeleton.get_bone_global_pose(index)
		var world_transform: Transform3D = skeleton.global_transform * global_transform
		var torso_relative := torso_inverse * world_transform
		result[name] = {
			"index": index,
			"parent": str(skeleton.get_bone_name(parent_index)) if parent_index >= 0 else null,
			"pose_local": _transform_dict(local_transform),
			"pose_global_skeleton": _transform_dict(global_transform),
			"torso_relative_position_in_torso_heights": _vec3_array(torso_relative.origin / maxf(torso_height_local, 0.000001)),
			"torso_relative_rotation_xyzw": _quat_array(torso_relative.basis.get_rotation_quaternion())
		}
	return result


func _segment_directions(bones: Dictionary, torso_height_world_m: float) -> Dictionary:
	var result: Dictionary = {}
	var suffixes := ["Shoulder", "Arm", "ForeArm", "Hand"]
	for side in ["Left", "Right"]:
		for segment_index in 3:
			var first := str(bones.keys().filter(func(name): return str(name).begins_with(side) and str(name).ends_with(suffixes[segment_index]))[0])
			var second := str(bones.keys().filter(func(name): return str(name).begins_with(side) and str(name).ends_with(suffixes[segment_index + 1]))[0])
			var first_position: Vector3 = _array_vec3(bones[first]["world_position_m"])
			var second_position: Vector3 = _array_vec3(bones[second]["world_position_m"])
			var vector := second_position - first_position
			result["%s_%s_to_%s" % [side, suffixes[segment_index], suffixes[segment_index + 1]]] = {
				"from_bone": first,
				"to_bone": second,
				"direction_world": _vec3_array(vector.normalized()),
				"direction_torso_relative": _vec3_array((_array_vec3(bones[second]["torso_relative_position_in_torso_heights"]) - _array_vec3(bones[first]["torso_relative_position_in_torso_heights"])).normalized()),
				"length_world_m": vector.length(),
				"length_in_torso_heights": vector.length() / torso_height_world_m
			}
	return result

func _compare_segments(source_frame: Dictionary, target_frame: Dictionary) -> Dictionary:
	var comparisons: Dictionary = {}
	for segment_name in source_frame["segments"].keys():
		var source_direction := _array_vec3(source_frame["segments"][segment_name]["direction_world"])
		var target_direction := _array_vec3(target_frame["segments"][segment_name]["direction_world"])
		var dot := clampf(source_direction.dot(target_direction), -1.0, 1.0)
		comparisons[segment_name] = {
			"source_direction_world": _vec3_array(source_direction),
			"target_direction_world": _vec3_array(target_direction),
			"world_angular_difference_deg": rad_to_deg(acos(dot)),
			"source_length_in_torso_heights": source_frame["segments"][segment_name]["length_in_torso_heights"],
			"target_length_in_torso_heights": target_frame["segments"][segment_name]["length_in_torso_heights"]
		}
	return comparisons

func _compare_joint_positions(source_frame: Dictionary, target_frame: Dictionary) -> Dictionary:
	var comparisons: Dictionary = {}
	for bone_name in source_frame["bones"].keys():
		var source_position := _array_vec3(source_frame["bones"][bone_name]["torso_relative_world_position_in_torso_heights"])
		var target_position := _array_vec3(target_frame["bones"][bone_name]["torso_relative_world_position_in_torso_heights"])
		var difference := target_position - source_position
		comparisons[str(bone_name)] = {
			"source_position_world_axes_in_torso_heights": _vec3_array(source_position),
			"target_position_world_axes_in_torso_heights": _vec3_array(target_position),
			"target_minus_source_in_torso_heights": _vec3_array(difference),
			"position_error_in_torso_heights": difference.length()
		}
	return comparisons

func _compare_global_rotations(source_skeleton: Skeleton3D, target_skeleton: Skeleton3D, pairs: Array) -> Dictionary:
	var result: Dictionary = {}
	var source_node_q := source_skeleton.global_transform.basis.get_rotation_quaternion()
	var target_node_q := target_skeleton.global_transform.basis.get_rotation_quaternion()
	for pair in pairs:
		var source_index := int(pair["source_index"])
		var target_index := int(pair["target_index"])
		var source_rest_world := (source_node_q * source_skeleton.get_bone_global_rest(source_index).basis.get_rotation_quaternion()).normalized()
		var target_rest_world := (target_node_q * target_skeleton.get_bone_global_rest(target_index).basis.get_rotation_quaternion()).normalized()
		var rest_offset := RetargetMath.make_rest_offset(source_rest_world, target_rest_world)
		var source_animated_world := (source_node_q * source_skeleton.get_bone_global_pose(source_index).basis.get_rotation_quaternion()).normalized()
		var expected_target_world := RetargetMath.retarget_global(source_animated_world, rest_offset)
		var actual_target_world := (target_node_q * target_skeleton.get_bone_global_pose(target_index).basis.get_rotation_quaternion()).normalized()
		result[str(pair["target_name"])] = {
			"source_bone": str(pair["source_name"]),
			"source_parent": str(source_skeleton.get_bone_name(source_skeleton.get_bone_parent(source_index))) if source_skeleton.get_bone_parent(source_index) >= 0 else null,
			"target_parent": str(target_skeleton.get_bone_name(target_skeleton.get_bone_parent(target_index))) if target_skeleton.get_bone_parent(target_index) >= 0 else null,
			"expected_target_global_world_xyzw": _quat_array(expected_target_world),
			"actual_target_global_world_xyzw": _quat_array(actual_target_world),
			"angular_error_deg": RetargetMath.angular_distance_degrees(expected_target_world, actual_target_world)
		}
	return result

func _pair_parent_map(source_skeleton: Skeleton3D, target_skeleton: Skeleton3D, pair: Dictionary, source_to_target: Dictionary) -> Dictionary:
	var source_parent_index := source_skeleton.get_bone_parent(int(pair["source_index"]))
	var target_parent_index := target_skeleton.get_bone_parent(int(pair["target_index"]))
	var source_parent := str(source_skeleton.get_bone_name(source_parent_index)) if source_parent_index >= 0 else ""
	var target_parent := str(target_skeleton.get_bone_name(target_parent_index)) if target_parent_index >= 0 else ""
	var mapped_source_parent := str(source_to_target.get(source_parent, ""))
	return {
		"source": str(pair["source_name"]),
		"target": str(pair["target_name"]),
		"source_parent": source_parent if source_parent != "" else null,
		"target_parent": target_parent if target_parent != "" else null,
		"source_parent_mapped_to": mapped_source_parent if mapped_source_parent != "" else null,
		"mapped_parent_matches_target_parent": mapped_source_parent != "" and mapped_source_parent == target_parent
	}

func _skeleton_inventory(root: Node, skeleton: Skeleton3D, pairs: Array, is_source: bool) -> Dictionary:
	var bones: Array = []
	var relevant_indices: Dictionary = {}
	for pair in pairs:
		relevant_indices[int(pair["source_index"] if is_source else pair["target_index"])] = true
	for special_name in (["spine_03", "pelvis", "head"] if is_source else ["Spine", "Hips", "Head"]):
		var special_index := skeleton.find_bone(str(special_name))
		if special_index >= 0:
			relevant_indices[special_index] = true
	# Keep the unmapped source shoulder-girdle helper bones in the diagnostic
	# inventory. They affect the source mesh/pose but have no target joints.
	if is_source:
		for diagnostic_name in ["spine_04", "spine_05", "clavicle_scap_l", "clavicle_scap_r", "clavicle_pec_l", "clavicle_pec_r", "clavicle_out_l", "clavicle_out_r", "spine_04_latissimus_l", "spine_04_latissimus_r"]:
			var diagnostic_index := skeleton.find_bone(diagnostic_name)
			if diagnostic_index >= 0:
				relevant_indices[diagnostic_index] = true
	var seed_indices: Array = relevant_indices.keys()
	for seed in seed_indices:
		var ancestor_index := skeleton.get_bone_parent(int(seed))
		while ancestor_index >= 0:
			relevant_indices[ancestor_index] = true
			ancestor_index = skeleton.get_bone_parent(ancestor_index)
	for index in relevant_indices.keys():
		var bone_index := int(index)
		var parent_index := skeleton.get_bone_parent(bone_index)
		var rest := skeleton.get_bone_rest(bone_index)
		var global_rest := skeleton.get_bone_global_rest(bone_index)
		bones.append({
			"name": str(skeleton.get_bone_name(bone_index)),
				"parent": str(skeleton.get_bone_name(parent_index)) if parent_index >= 0 else null,
				"rest_local": _transform_dict(rest),
				"rest_global_skeleton": _transform_dict(global_rest),
				"skin_bind_entries": _skin_bind_entries(root, skeleton, bone_index)
		})
	bones.sort_custom(func(a, b): return str(a["name"]) < str(b["name"]))
	return {"bone_count": skeleton.get_bone_count(), "relevant_bones": bones}

func _skin_bind_entries(root: Node, skeleton: Skeleton3D, bone_index: int) -> Array:
	var entries: Array = []
	var queue: Array[Node] = [root]
	while not queue.is_empty():
		var node: Node = queue.pop_back()
		if node is MeshInstance3D:
			var skin: Skin = node.get_skin()
			if skin != null:
				for bind_index in skin.get_bind_count():
					var bind_bone := skin.get_bind_bone(bind_index)
					var bind_name := str(skin.get_bind_name(bind_index))
					var resolved_index := int(bind_bone)
					var resolution := "bind_bone_index" if bind_bone >= 0 else "unresolved"
					var named_index := skeleton.find_bone(bind_name) if bind_name != "" else -1
					if named_index >= 0:
						if bind_bone < 0:
							resolved_index = named_index
							resolution = "bind_name"
						elif named_index == bind_bone:
							resolution = "index_and_name"
						else:
							resolution = "index_name_conflict"
					if resolved_index == bone_index:
						entries.append({
							"mesh_node": str(node.get_path()),
							"bind_index": bind_index,
							"bind_name": bind_name,
							"bind_bone_index": bind_bone,
							"resolved_skeleton_index": resolved_index,
							"binding_resolution": resolution,
							"bind_transform": _transform_dict(skin.get_bind_pose(bind_index))
						})
		for child in node.get_children():
			queue.append(child)
	return entries

func _scene_skin_summary(root: Node, skeleton: Skeleton3D) -> Dictionary:
	var mesh_count := 0
	var skinned_mesh_count := 0
	var total_bind_count := 0
	var resolved_bind_count := 0
	var unresolved_binds: Array = []
	var bind_conflicts: Array = []
	var meshes: Array = []
	var queue: Array[Node] = [root]
	skeleton.force_update_all_bone_transforms()
	while not queue.is_empty():
		var node: Node = queue.pop_back()
		if node is MeshInstance3D:
			mesh_count += 1
			var skin: Skin = node.get_skin()
			var bind_count := skin.get_bind_count() if skin != null else 0
			var mesh_resolved := 0
			var mesh_unresolved: Array = []
			var mesh_conflicts: Array = []
			var palette_checks: Array = []
			var mesh_to_skeleton: Transform3D = skeleton.global_transform.affine_inverse() * node.global_transform
			if skin != null:
				skinned_mesh_count += 1
				total_bind_count += bind_count
				for bind_index in bind_count:
					var bind_bone := skin.get_bind_bone(bind_index)
					var bind_name := str(skin.get_bind_name(bind_index))
					var named_index := skeleton.find_bone(bind_name) if bind_name != "" else -1
					var index_is_valid := bind_bone >= 0 and bind_bone < skeleton.get_bone_count()
					var resolved_index := -1
					var resolution := "unresolved"
					# Match Godot runtime: a named bind takes precedence over its numeric index.
					if named_index >= 0:
						resolved_index = named_index
						resolution = "bind_name"
					elif index_is_valid:
						resolved_index = bind_bone
						resolution = "bind_bone_index"
					if resolved_index >= 0:
						resolved_bind_count += 1
						mesh_resolved += 1
					if index_is_valid and named_index >= 0 and bind_bone != named_index:
						var conflict := {"mesh_node": str(node.get_path()), "bind_index": bind_index, "bind_name": bind_name, "bind_bone_index": bind_bone, "name_resolved_index": named_index}
						bind_conflicts.append(conflict)
						mesh_conflicts.append(conflict)
					if resolved_index < 0:
						var unresolved := {"mesh_node": str(node.get_path()), "bind_index": bind_index, "bind_name": bind_name, "bind_bone_index": bind_bone}
						unresolved_binds.append(unresolved)
						mesh_unresolved.append(unresolved)
					else:
						var rest_global := skeleton.get_bone_global_rest(resolved_index)
						var bind_pose := skin.get_bind_pose(bind_index)
						# This is the actual Godot rest-pose skin palette transform:
						# global bone rest * inverse bind. It need not be identity:
						# it maps mesh vertex coordinates into Skeleton3D coordinates.
						var rest_palette := rest_global * bind_pose
						palette_checks.append({
							"bind_index": bind_index,
							"bone_name": str(skeleton.get_bone_name(resolved_index)),
						"bind_name": bind_name,
							"resolution": resolution,
							"runtime_rest_palette_transform": _transform_dict(rest_palette),
							"rest_global_skeleton": _transform_dict(rest_global),
							"bind_pose_inverse_bind": _transform_dict(bind_pose)
						})
			var mesh_summary := {
				"node": str(node.get_path()),
				"has_skin_resource": skin != null,
				"skin_bind_count": bind_count,
				"resolved_bind_count": mesh_resolved,
				"unresolved_binds": mesh_unresolved,
				"index_name_conflicts": mesh_conflicts,
				"mesh_local_transform": _transform_dict(node.transform),
				"mesh_global_transform": _transform_dict(node.global_transform),
				"mesh_to_skeleton_node_transform": _transform_dict(mesh_to_skeleton),
				"runtime_rest_palette_checks": palette_checks
			}
			if not palette_checks.is_empty():
				var reference_palette := _dict_transform(palette_checks[0]["runtime_rest_palette_transform"])
				var max_translation_error := 0.0
				var max_rotation_error := 0.0
				var max_scale_error := 0.0
				var max_basis_error := 0.0
				var worst_bone := ""
				for check in palette_checks:
					var actual_palette := _dict_transform(check["runtime_rest_palette_transform"])
					var residual := reference_palette.affine_inverse() * actual_palette
					var error: Dictionary = _identity_transform_error(residual)
					check["cross_bind_palette_residual"] = error
					if float(error["max_abs_basis_element_error"]) > max_basis_error:
						worst_bone = str(check["bone_name"])
					max_translation_error = maxf(max_translation_error, float(error["translation_error_m"]))
					max_rotation_error = maxf(max_rotation_error, float(error["rotation_error_degrees"]))
					max_scale_error = maxf(max_scale_error, float(error["scale_error"]))
					max_basis_error = maxf(max_basis_error, float(error["max_abs_basis_element_error"]))
				mesh_summary["runtime_rest_palette_reference_transform"] = _transform_dict(reference_palette)
				mesh_summary["cross_bind_palette_check_count"] = palette_checks.size()
				mesh_summary["max_cross_bind_palette_translation_error"] = max_translation_error
				mesh_summary["max_cross_bind_palette_rotation_error_degrees"] = max_rotation_error
				mesh_summary["max_cross_bind_palette_scale_error"] = max_scale_error
				mesh_summary["max_cross_bind_palette_basis_error"] = max_basis_error
				mesh_summary["worst_cross_bind_palette_bone"] = worst_bone
			meshes.append(mesh_summary)
		for child in node.get_children():
			queue.append(child)
	return {"mesh_instance_count": mesh_count, "mesh_instances_with_skin": skinned_mesh_count, "total_skin_bind_count": total_bind_count, "resolved_skin_bind_count": resolved_bind_count, "unresolved_binds": unresolved_binds, "index_name_conflicts": bind_conflicts, "mesh_instances": meshes}

func _dict_transform(value: Dictionary) -> Transform3D:
	var scale: Vector3 = _array_vec3(value["scale"])
	var rotation := Quaternion(float(value["rotation_xyzw"][0]), float(value["rotation_xyzw"][1]), float(value["rotation_xyzw"][2]), float(value["rotation_xyzw"][3])).normalized()
	return Transform3D(Basis(rotation).scaled(scale), _array_vec3(value["origin"]))

func _identity_transform_error(value: Transform3D) -> Dictionary:
	var identity := Basis.IDENTITY
	var max_basis_error := 0.0
	for axis_index in 3:
		var actual_axis: Vector3 = value.basis[axis_index]
		var expected_axis: Vector3 = identity[axis_index]
		for component_index in 3:
			max_basis_error = maxf(max_basis_error, absf(actual_axis[component_index] - expected_axis[component_index]))
	return {
		"translation_error_m": value.origin.length(),
		"rotation_error_degrees": RetargetMath.angular_distance_degrees(value.basis.get_rotation_quaternion(), Quaternion.IDENTITY),
		"scale_error": value.basis.get_scale().distance_to(Vector3.ONE),
		"max_abs_basis_element_error": max_basis_error
	}

func _find_source_hips_minimum(player: AnimationPlayer, key: String, skeleton: Skeleton3D, hips_index: int, duration: float) -> float:
	var minimum_y := INF
	var minimum_time := 0.0
	var frame_count := int(floor(duration * FPS)) + 1
	for frame in frame_count:
		var time_s := minf(float(frame) / FPS, duration)
		await _seek(player, key, time_s, skeleton)
		var hips_world: Vector3 = skeleton.global_transform * skeleton.get_bone_global_pose(hips_index).origin
		if hips_world.y < minimum_y:
			minimum_y = hips_world.y
			minimum_time = time_s
	return minimum_time

func _seek(player: AnimationPlayer, key: String, time_s: float, skeleton: Skeleton3D) -> void:
	player.play(key)
	player.seek(time_s, true)
	player.pause()
	await process_frame
	skeleton.force_update_all_bone_transforms()

func _add_time(times: Array[float], time_s: float, duration: float) -> void:
	if time_s >= 0.0 and time_s <= duration:
		times.append(time_s)

func _find_animation_key(player: AnimationPlayer, wanted: String) -> String:
	for library_name in player.get_animation_library_list():
		var library := player.get_animation_library(library_name)
		for animation_name in library.get_animation_list():
			if str(animation_name).to_lower() == wanted.to_lower():
				return str(animation_name) if str(library_name) == "" else str(library_name) + "/" + str(animation_name)
	return ""

func _get_animation(player: AnimationPlayer, key: String) -> Animation:
	return player.get_animation(key)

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

func _landmark(time_s: float, duration: float, bottom_time: float, recovery_time: float) -> String:
	if absf(time_s) < 0.00001: return "start"
	if absf(time_s - KNOWN_WRIST_SAMPLE) < 0.00001: return "known_source_wrist_sample_0.3667s"
	if absf(time_s - bottom_time) < 0.00001: return "source_hips_minimum"
	if absf(time_s - recovery_time) < 0.00001: return "recovery"
	if absf(time_s - duration) < 0.00001: return "common_end"
	return "explicit_sample"

func _transform_dict(transform: Transform3D) -> Dictionary:
	return {
		"origin": _vec3_array(transform.origin),
		"rotation_xyzw": _quat_array(transform.basis.get_rotation_quaternion()),
		"scale": _vec3_array(transform.basis.get_scale())
	}

func _quat_array(value: Quaternion) -> Array:
	var q := value.normalized()
	return [q.x, q.y, q.z, q.w]

func _vec3_array(value: Vector3) -> Array:
	return [value.x, value.y, value.z]

func _array_vec3(value: Array) -> Vector3:
	return Vector3(float(value[0]), float(value[1]), float(value[2]))

func _sha256_file(path: String) -> String:
	if not FileAccess.file_exists(path):
		return ""
	var file := FileAccess.open(path, FileAccess.READ)
	if file == null:
		return ""
	var context := HashingContext.new()
	if context.start(HashingContext.HASH_SHA256) != OK:
		file.close()
		return ""
	while true:
		var chunk := file.get_buffer(1024 * 1024)
		if chunk.is_empty():
			break
		context.update(chunk)
	file.close()
	return context.finish().hex_encode()

func _args(items: PackedStringArray) -> Dictionary:
	var result := {}
	var index := 0
	while index < items.size():
		if items[index].begins_with("--") and index + 1 < items.size():
			result[items[index].substr(2)] = items[index + 1]
			index += 2
		else:
			index += 1
	return result

func _fail(message: String) -> void:
	push_error(message)
	quit(1)
