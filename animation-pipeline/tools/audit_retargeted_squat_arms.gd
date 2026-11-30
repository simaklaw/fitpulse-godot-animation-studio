#!/usr/bin/env -S godot --headless --script
## Diagnostic only: compare retargeted Meshy arm pose with source mocap and expected global-rest deltas.
## Reads the temporary GLB generated in the same CI job; never writes or uploads the GLB.
extends SceneTree

func _initialize() -> void:
	var a := _args(OS.get_cmdline_user_args())
	for key in ["glb", "pack", "map", "source-report", "report"]:
		if not a.has(key):
			push_error("missing --%s" % key)
			quit(2)
			return
	await _run(a)

func _run(a: Dictionary) -> void:
	var source_report: Variant = JSON.parse_string(FileAccess.get_file_as_string(str(a["source-report"])))
	if typeof(source_report) != TYPE_DICTIONARY:
		_fail("source report is missing or invalid")
		return

	var source_packed := load(str(a["pack"])) as PackedScene
	if source_packed == null:
		_fail("could not load source PackedScene")
		return
	var source_root := source_packed.instantiate()
	get_root().add_child(source_root)

	var source_skeleton := _skeleton(source_root)
	var source_player := _player(source_root)
	if source_skeleton == null or source_player == null:
		_fail("source scene has no Skeleton3D or AnimationPlayer")
		return
	var source_clip := _find_animation(source_player, "Unreal Take")
	if source_clip == null:
		_fail("source clip Unreal Take was not found")
		return

	var gltf := GLTFDocument.new()
	var gltf_state := GLTFState.new()
	var glb_path := ProjectSettings.globalize_path(str(a["glb"]))
	if gltf.append_from_file(glb_path, gltf_state) != OK:
		_fail("could not load temporary retargeted GLB")
		return
	var target_root := gltf.generate_scene(gltf_state)
	if target_root == null:
		_fail("could not instantiate temporary retargeted GLB")
		return
	get_root().add_child(target_root)
	await process_frame

	var target_skeleton := _skeleton(target_root)
	var target_player := _player(target_root)
	if target_skeleton == null or target_player == null:
		_fail("retargeted GLB has no Skeleton3D or AnimationPlayer")
		return

	var animation_name := "bodyweight_squat"
	if not target_player.has_animation(animation_name):
		_fail("retargeted animation not found: %s; available=%s" % [animation_name, _available(target_player)])
		return
	var target_clip := target_player.get_animation(animation_name)
	var source_length := float(source_report.get("clip_length_s", 0.0))
	if source_length <= 0.0:
		_fail("source report has invalid clip length")
		return

	var map_doc: Variant = JSON.parse_string(FileAccess.get_file_as_string(str(a["map"])))
	if typeof(map_doc) != TYPE_DICTIONARY or not map_doc.has("bone_map"):
		_fail("bone map is invalid")
		return
	var pairs: Array = []
	var missing: Array = []
	for entry in map_doc["bone_map"]:
		if entry.get("ue") == null:
			continue
		var source_index := source_skeleton.find_bone(str(entry["ue"]))
		var target_index := target_skeleton.find_bone(str(entry["meshy"]))
		if source_index < 0 or target_index < 0:
			missing.append({"source": entry["ue"], "target": entry["meshy"]})
		else:
			pairs.append({
				"source_index": source_index,
				"target_index": target_index,
				"source_name": str(entry["ue"]),
				"target_name": str(entry["meshy"])
			})
	if not missing.is_empty():
		_fail("mapped source/target bones are missing: %s" % JSON.stringify(missing))
		return

	var source_rotation_tracks := {}
	var source_position_tracks := {}
	var source_scale_tracks := {}
	for track_index in source_clip.get_track_count():
		var track_path := source_clip.track_get_path(track_index)
		if track_path.get_subname_count() < 1:
			continue
		var track_bone := String(track_path.get_subname(0))
		match source_clip.track_get_type(track_index):
			Animation.TYPE_ROTATION_3D:
				source_rotation_tracks[track_bone] = track_index
			Animation.TYPE_POSITION_3D:
				source_position_tracks[track_bone] = track_index
			Animation.TYPE_SCALE_3D:
				source_scale_tracks[track_bone] = track_index

	var source_rest: Array[Transform3D] = []
	var target_rest: Array[Transform3D] = []
	for bone_index in source_skeleton.get_bone_count():
		source_rest.append(source_skeleton.get_bone_global_rest(bone_index))
	for bone_index in target_skeleton.get_bone_count():
		target_rest.append(target_skeleton.get_bone_global_rest(bone_index))

	var report := {
		"task": "T3.1-retargeted-arm-pose-audit",
		"verdict": "DIAGNOSTIC_ONLY",
		"diagnostic_only": true,
		"retargeted_glb_uploaded": false,
		"animation": animation_name,
		"source_length_s": source_length,
		"target_length_s": target_clip.length,
		"source_skeleton_bones": source_skeleton.get_bone_count(),
		"target_skeleton_bones": target_skeleton.get_bone_count(),
		"mapped_bones": pairs.size(),
		"source_rest_pose": _source_rest_arm_measurements(source_skeleton),
		"target_rest_pose": _arm_measurements(target_skeleton, true),
		"orientation_samples": [],
		"samples": []
	}

	var source_samples: Array = source_report.get("measurements", [])
	if source_samples.is_empty():
		_fail("source report has no pose samples")
		return

	var max_target_orientation_error := 0.0
	for source_sample in source_samples:
		var source_time := float(source_sample["time_s"])
		var target_time := target_clip.length * clampf(source_time / source_length, 0.0, 1.0)

		target_player.play(animation_name)
		target_player.seek(target_time, true)
		target_player.pause()
		await process_frame

		var source_global := _reconstruct_source_globals(
			source_skeleton, source_clip, source_time,
			source_rotation_tracks, source_position_tracks, source_scale_tracks
		)
		var orientation_rows: Array = []
		for pair in pairs:
			var source_index: int = pair["source_index"]
			var target_index: int = pair["target_index"]
			var source_delta: Quaternion = source_global[source_index].basis.get_rotation_quaternion() * source_rest[source_index].basis.get_rotation_quaternion().inverse()
			var expected_target_global: Quaternion = source_delta * target_rest[target_index].basis.get_rotation_quaternion()
			var actual_target_global: Quaternion = target_skeleton.get_bone_global_pose(target_index).basis.get_rotation_quaternion()
			var dot_value := minf(1.0, absf(expected_target_global.normalized().dot(actual_target_global.normalized())))
			var error_degrees := rad_to_deg(2.0 * acos(dot_value))
			max_target_orientation_error = maxf(max_target_orientation_error, error_degrees)
			orientation_rows.append({
				"source_bone": pair["source_name"],
				"target_bone": pair["target_name"],
				"expected_global_rotation": _quat_dict(expected_target_global),
				"actual_global_rotation": _quat_dict(actual_target_global),
				"rotation_error_deg": error_degrees
			})
		report["orientation_samples"].append({
			"source_time_s": source_time,
			"target_time_s": target_time,
			"mapped_bone_errors": orientation_rows
		})

		var target_arms := _arm_measurements(target_skeleton, false)
		var candidate_global: Dictionary = {}
		for pair in pairs:
			var source_index: int = pair["source_index"]
			var target_index: int = pair["target_index"]
			# Candidate B: transfer the animation delta in the source bone's local rest frame,
			# then re-embed it in the target bone's global rest frame.
			var source_anim_q: Quaternion = source_global[source_index].basis.get_rotation_quaternion()
			var candidate_target_q: Quaternion = target_rest[target_index].basis.get_rotation_quaternion() * source_rest[source_index].basis.get_rotation_quaternion().inverse() * source_anim_q
			candidate_global[target_index] = candidate_target_q.normalized()
		for pair in pairs:
			var target_index: int = pair["target_index"]
			var target_parent: int = target_skeleton.get_bone_parent(target_index)
			var parent_q: Quaternion = Quaternion.IDENTITY if target_parent < 0 else candidate_global.get(target_parent, target_rest[target_parent].basis.get_rotation_quaternion())
			var desired_q: Quaternion = candidate_global[target_index]
			target_skeleton.set_bone_pose_rotation(target_index, (parent_q.inverse() * desired_q).normalized())
		await process_frame
		var candidate_b_arms := _arm_measurements(target_skeleton, false)

		# Reset to the production animation before evaluating candidate C.
		target_player.play(animation_name)
		target_player.seek(target_time, true)
		target_player.pause()
		await process_frame
		var candidate_c_global: Dictionary = {}
		for pair in pairs:
			var source_index: int = pair["source_index"]
			var target_index: int = pair["target_index"]
			var source_delta: Quaternion = source_global[source_index].basis.get_rotation_quaternion() * source_rest[source_index].basis.get_rotation_quaternion().inverse()
			var desired_q: Quaternion = source_delta * target_rest[target_index].basis.get_rotation_quaternion()
			# For upper-arm and forearm bones, align the rest-space segment directions,
			# then conjugate the source swing into the target segment frame.
			if String(pair["target_name"]) in ["LeftArm", "LeftForeArm", "RightArm", "RightForeArm"]:
				var source_child := -1
				var target_child := -1
				for child_pair in pairs:
					if source_skeleton.get_bone_parent(int(child_pair["source_index"])) == source_index and target_skeleton.get_bone_parent(int(child_pair["target_index"])) == target_index:
						source_child = int(child_pair["source_index"])
						target_child = int(child_pair["target_index"])
						break
				if source_child >= 0 and target_child >= 0:
					var source_rest_vector := source_rest[source_child].origin - source_rest[source_index].origin
					var source_anim_vector := source_global[source_child].origin - source_global[source_index].origin
					var target_rest_vector := target_rest[target_child].origin - target_rest[target_index].origin
					if source_rest_vector.length() > 0.0001 and source_anim_vector.length() > 0.0001 and target_rest_vector.length() > 0.0001:
						var target_to_source := Quaternion(target_rest_vector.normalized(), source_rest_vector.normalized())
						var source_swing := Quaternion(source_rest_vector.normalized(), source_anim_vector.normalized())
						var target_swing := target_to_source.inverse() * source_swing * target_to_source
						desired_q = target_swing * target_rest[target_index].basis.get_rotation_quaternion()
			candidate_c_global[target_index] = desired_q.normalized()
		for pair in pairs:
			var target_index: int = pair["target_index"]
			var target_parent: int = target_skeleton.get_bone_parent(target_index)
			var parent_q: Quaternion = Quaternion.IDENTITY if target_parent < 0 else candidate_c_global.get(target_parent, target_rest[target_parent].basis.get_rotation_quaternion())
			var desired_q: Quaternion = candidate_c_global[target_index]
			target_skeleton.set_bone_pose_rotation(target_index, (parent_q.inverse() * desired_q).normalized())
		await process_frame
		var candidate_c_arms := _arm_measurements(target_skeleton, false)

		# Candidate D: align each target limb segment directly to the source segment direction.
		target_player.play(animation_name)
		target_player.seek(target_time, true)
		target_player.pause()
		await process_frame
		var candidate_d_global: Dictionary = {}
		for pair in pairs:
			var source_index: int = pair["source_index"]
			var target_index: int = pair["target_index"]
			var source_delta: Quaternion = source_global[source_index].basis.get_rotation_quaternion() * source_rest[source_index].basis.get_rotation_quaternion().inverse()
			var desired_q: Quaternion = source_delta * target_rest[target_index].basis.get_rotation_quaternion()
			if String(pair["target_name"]) in ["LeftArm", "LeftForeArm", "RightArm", "RightForeArm"]:
				var source_child := -1
				var target_child := -1
				for child_pair in pairs:
					if source_skeleton.get_bone_parent(int(child_pair["source_index"])) == source_index and target_skeleton.get_bone_parent(int(child_pair["target_index"])) == target_index:
						source_child = int(child_pair["source_index"])
						target_child = int(child_pair["target_index"])
						break
				if source_child >= 0 and target_child >= 0:
					var source_segment := source_global[source_child].origin - source_global[source_index].origin
					var target_rest_segment := target_rest[target_child].origin - target_rest[target_index].origin
					if source_segment.length() > 0.0001 and target_rest_segment.length() > 0.0001:
						var direct_swing := Quaternion(target_rest_segment.normalized(), source_segment.normalized())
						desired_q = direct_swing * target_rest[target_index].basis.get_rotation_quaternion()
			candidate_d_global[target_index] = desired_q.normalized()
		for pair in pairs:
			var target_index: int = pair["target_index"]
			var target_parent: int = target_skeleton.get_bone_parent(target_index)
			var parent_q: Quaternion = Quaternion.IDENTITY if target_parent < 0 else candidate_d_global.get(target_parent, target_rest[target_parent].basis.get_rotation_quaternion())
			var desired_q: Quaternion = candidate_d_global[target_index]
			target_skeleton.set_bone_pose_rotation(target_index, (parent_q.inverse() * desired_q).normalized())
		await process_frame
		var candidate_d_arms := _arm_measurements(target_skeleton, false)

		var sample_result := {
			"source_time_s": source_time,
			"target_time_s": target_time,
			"arms": {},
			"target_minus_source": {},
			"rest_aligned_candidate_arms": {},
			"rest_aligned_candidate_minus_source": {},
			"segment_swing_candidate_arms": {},
			"segment_swing_candidate_minus_source": {},
			"direct_segment_candidate_arms": {},
			"direct_segment_candidate_minus_source": {}
		}
		for side in ["l", "r"]:
			var source_arm: Dictionary = source_sample["arm_" + side]
			var target_arm: Dictionary = target_arms["arm_" + side]
			var candidate_b_arm: Dictionary = candidate_b_arms["arm_" + side]
			var candidate_c_arm: Dictionary = candidate_c_arms["arm_" + side]
			var candidate_d_arm: Dictionary = candidate_d_arms["arm_" + side]
			sample_result["arms"][side] = {
				"source": source_arm,
				"target": target_arm
			}
			var delta: Dictionary = {}
			var candidate_b_delta: Dictionary = {}
			var candidate_c_delta: Dictionary = {}
			var candidate_d_delta: Dictionary = {}
			for metric in ["upperarm_elevation_deg", "elbow_flexion_deg", "hand_above_shoulder_m"]:
				delta[metric] = float(target_arm[metric]) - float(source_arm[metric])
				candidate_b_delta[metric] = float(candidate_b_arm[metric]) - float(source_arm[metric])
				candidate_c_delta[metric] = float(candidate_c_arm[metric]) - float(source_arm[metric])
				candidate_d_delta[metric] = float(candidate_d_arm[metric]) - float(source_arm[metric])
			sample_result["target_minus_source"][side] = delta
			sample_result["rest_aligned_candidate_arms"][side] = candidate_b_arm
			sample_result["rest_aligned_candidate_minus_source"][side] = candidate_b_delta
			sample_result["segment_swing_candidate_arms"][side] = candidate_c_arm
			sample_result["segment_swing_candidate_minus_source"][side] = candidate_c_delta
			sample_result["direct_segment_candidate_arms"][side] = candidate_d_arm
			sample_result["direct_segment_candidate_minus_source"][side] = candidate_d_delta
		report["samples"].append(sample_result)

	report["orientation_summary"] = {
		"max_mapped_global_rotation_error_deg": max_target_orientation_error,
		"comparison": "actual target Skeleton3D global pose vs source global animation delta applied to target global rest rotation"
	}

	var output_path := ProjectSettings.globalize_path(str(a["report"]))
	DirAccess.make_dir_recursive_absolute(output_path.get_base_dir())
	var file := FileAccess.open(output_path, FileAccess.WRITE)
	if file == null:
		_fail("could not write report: %s" % a["report"])
		return
	file.store_string(JSON.stringify(report, "\t"))
	file.close()
	print(JSON.stringify(report, "\t"))
	print("RETARGETED ARM AUDIT OK")
	quit(0)

func _reconstruct_source_globals(sk: Skeleton3D, clip: Animation, time_s: float, rotation_tracks: Dictionary, position_tracks: Dictionary, scale_tracks: Dictionary) -> Array[Transform3D]:
	var result: Array[Transform3D] = []
	result.resize(sk.get_bone_count())
	for bone_index in _bone_order(sk):
		var bone_name := sk.get_bone_name(bone_index)
		var rest := sk.get_bone_rest(bone_index)
		var rotation: Quaternion = clip.rotation_track_interpolate(rotation_tracks[bone_name], time_s) if rotation_tracks.has(bone_name) else rest.basis.get_rotation_quaternion()
		var position: Vector3 = clip.position_track_interpolate(position_tracks[bone_name], time_s) if position_tracks.has(bone_name) else rest.origin
		var scale: Vector3 = clip.scale_track_interpolate(scale_tracks[bone_name], time_s) if scale_tracks.has(bone_name) else rest.basis.get_scale()
		var local_transform := Transform3D(Basis(rotation) * Basis.from_scale(scale), position)
		var parent_index := sk.get_bone_parent(bone_index)
		result[bone_index] = local_transform if parent_index < 0 else result[parent_index] * local_transform
	return result

func _source_rest_arm_measurements(sk: Skeleton3D) -> Dictionary:
	return _arm_measurements_named(sk, true, "upperarm_l", "lowerarm_l", "hand_l", "upperarm_r", "lowerarm_r", "hand_r")

func _arm_measurements(sk: Skeleton3D, rest_pose: bool) -> Dictionary:
	return _arm_measurements_named(sk, rest_pose, "LeftArm", "LeftForeArm", "LeftHand", "RightArm", "RightForeArm", "RightHand")

func _arm_measurements_named(sk: Skeleton3D, rest_pose: bool, upper_l: String, lower_l: String, hand_l: String, upper_r: String, lower_r: String, hand_r: String) -> Dictionary:
	var result := {}
	for side in ["l", "r"]:
		var shoulder_name := upper_l if side == "l" else upper_r
		var elbow_name := lower_l if side == "l" else lower_r
		var hand_name := hand_l if side == "l" else hand_r
		var shoulder_index := sk.find_bone(shoulder_name)
		var elbow_index := sk.find_bone(elbow_name)
		var hand_index := sk.find_bone(hand_name)
		if shoulder_index < 0 or elbow_index < 0 or hand_index < 0:
			result["arm_" + side] = {"available": false}
			continue
		var shoulder_transform := sk.get_bone_global_rest(shoulder_index) if rest_pose else sk.get_bone_global_pose(shoulder_index)
		var elbow_transform := sk.get_bone_global_rest(elbow_index) if rest_pose else sk.get_bone_global_pose(elbow_index)
		var hand_transform := sk.get_bone_global_rest(hand_index) if rest_pose else sk.get_bone_global_pose(hand_index)
		var shoulder := sk.global_transform * shoulder_transform.origin
		var elbow := sk.global_transform * elbow_transform.origin
		var hand := sk.global_transform * hand_transform.origin
		var upper := elbow - shoulder
		var horizontal := sqrt(upper.x * upper.x + upper.z * upper.z)
		var elevation := rad_to_deg(atan2(upper.y, horizontal))
		var flexion := 180.0 - rad_to_deg((shoulder - elbow).angle_to(hand - elbow))
		result["arm_" + side] = {
			"available": true,
			"upperarm_elevation_deg": elevation,
			"elbow_flexion_deg": flexion,
			"hand_above_shoulder_m": hand.y - shoulder.y
		}
	return result

func _bone_order(sk: Skeleton3D) -> Array:
	var result: Array = []
	for bone_index in sk.get_bone_count():
		result.append(bone_index)
	result.sort_custom(func(a, b): return _bone_depth(sk, a) < _bone_depth(sk, b))
	return result

func _bone_depth(sk: Skeleton3D, bone_index: int) -> int:
	var depth := 0
	var parent_index := sk.get_bone_parent(bone_index)
	while parent_index >= 0:
		depth += 1
		parent_index = sk.get_bone_parent(parent_index)
	return depth

func _find_animation(player: AnimationPlayer, exact_name: String) -> Animation:
	for library_name in player.get_animation_library_list():
		var library := player.get_animation_library(library_name)
		for name in library.get_animation_list():
			if str(name) == exact_name:
				return library.get_animation(name)
	return null

func _quat_dict(q: Quaternion) -> Dictionary:
	var n := q.normalized()
	return {"x": n.x, "y": n.y, "z": n.z, "w": n.w}

func _skeleton(node: Node) -> Skeleton3D:
	if node is Skeleton3D:
		return node
	for child in node.get_children():
		var found := _skeleton(child)
		if found != null:
			return found
	return null

func _player(node: Node) -> AnimationPlayer:
	if node is AnimationPlayer:
		return node
	for child in node.get_children():
		var found := _player(child)
		if found != null:
			return found
	return null

func _available(player: AnimationPlayer) -> Array:
	var result: Array = []
	for library_name in player.get_animation_library_list():
		var library := player.get_animation_library(library_name)
		for name in library.get_animation_list():
			result.append(str(name))
	return result

func _args(user_args: PackedStringArray) -> Dictionary:
	var result := {}
	var index := 0
	while index < user_args.size():
		if user_args[index].begins_with("--") and index + 1 < user_args.size():
			result[user_args[index].substr(2)] = user_args[index + 1]
			index += 2
		else:
			index += 1
	return result

func _fail(message: String) -> void:
	push_error(message)
	quit(1)
