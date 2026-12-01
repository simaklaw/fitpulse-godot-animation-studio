#!/usr/bin/env -S godot --headless --script
## Diagnostic only: compare complete hand pose and wrist geometry between source mocap and Meshy.
## Does not alter either animation or export a model.
extends SceneTree

const SAMPLE_COUNT := 8

func _initialize() -> void:
	var a := _args(OS.get_cmdline_user_args())
	for key in ["pack", "anim-name", "glb", "report"]:
		if not a.has(key):
			push_error("missing --%s" % key)
			quit(2)
			return
	await _run(a)

func _run(a: Dictionary) -> void:
	var packed := load(str(a["pack"])) as PackedScene
	if packed == null:
		_fail("source PackedScene load failed")
		return
	var source_root := packed.instantiate()
	get_root().add_child(source_root)

	var gltf := GLTFDocument.new()
	var state := GLTFState.new()
	if gltf.append_from_file(ProjectSettings.globalize_path(str(a["glb"])), state) != OK:
		_fail("retargeted GLB load failed")
		return
	var target_root := gltf.generate_scene(state)
	if target_root == null:
		_fail("retargeted GLB instantiate failed")
		return
	get_root().add_child(target_root)
	await process_frame

	var source_skeleton := _find_skeleton(source_root)
	var target_skeleton := _find_skeleton(target_root)
	var source_player := _find_player(source_root)
	var target_player := _find_player(target_root)
	if source_skeleton == null or target_skeleton == null or source_player == null or target_player == null:
		_fail("source/target skeleton or animation player missing")
		return

	var source_clip: Animation = null
	for library_name in source_player.get_animation_library_list():
		var library := source_player.get_animation_library(library_name)
		for animation_name in library.get_animation_list():
			if str(animation_name) == str(a["anim-name"]):
				source_clip = library.get_animation(animation_name)
	if source_clip == null:
		_fail("source animation not found")
		return
	const TARGET_ANIMATION := "bodyweight_squat"
	if not target_player.has_animation(TARGET_ANIMATION):
		_fail("target bodyweight_squat animation missing")
		return
	var target_clip := target_player.get_animation(TARGET_ANIMATION)

	var report := {
		"task": "T3.1-hand-transfer-diagnostic",
		"diagnostic_only": true,
		"source_clip": str(a["anim-name"]),
		"source_length_s": source_clip.length,
		"target_length_s": target_clip.length,
		"source_bones": _arm_bone_indices(source_skeleton),
		"target_bones": _arm_bone_indices(target_skeleton),
		"source_skeleton_frame": _frame_info(source_skeleton.global_transform),
		"target_skeleton_frame": _frame_info(target_skeleton.global_transform),
		"source_torso_rest_frame": _frame_info(source_skeleton.get_bone_global_rest(source_skeleton.find_bone("spine_03"))),
		"target_torso_rest_frame": _frame_info(target_skeleton.get_bone_global_rest(target_skeleton.find_bone("Spine"))),
		"source_hand_skin_weights": _hand_skin_weights(source_root, source_skeleton),
		"target_hand_skin_weights": _hand_skin_weights(target_root, target_skeleton),
		"source_finger_tracks": _finger_track_report(source_skeleton, source_clip),
		"source_rest_pose": _measure_hands(source_skeleton, ["spine_03"], ["upperarm_l", "lowerarm_l", "hand_l"], ["upperarm_r", "lowerarm_r", "hand_r"], true),
		"target_rest_pose": _measure_hands(target_skeleton, ["Spine"], ["LeftArm", "LeftForeArm", "LeftHand"], ["RightArm", "RightForeArm", "RightHand"], true),
		"samples": []
	}

	for sample_index in SAMPLE_COUNT:
		var ratio := float(sample_index) / float(SAMPLE_COUNT - 1)
		source_player.play(str(a["anim-name"]))
		source_player.seek(source_clip.length * ratio, true)
		source_player.pause()
		target_player.play(TARGET_ANIMATION)
		target_player.seek(target_clip.length * ratio, true)
		target_player.pause()
		await process_frame

		var source_pose := _measure_hands(source_skeleton, ["spine_03"], ["upperarm_l", "lowerarm_l", "hand_l"], ["upperarm_r", "lowerarm_r", "hand_r"], false)
		var target_pose := _measure_hands(target_skeleton, ["Spine"], ["LeftArm", "LeftForeArm", "LeftHand"], ["RightArm", "RightForeArm", "RightHand"], false)
		report["samples"].append({
			"ratio": ratio,
			"source_time_s": source_clip.length * ratio,
			"target_time_s": target_clip.length * ratio,
			"source": source_pose,
			"target": target_pose
		})

	var output_path := ProjectSettings.globalize_path(str(a["report"]))
	DirAccess.make_dir_recursive_absolute(output_path.get_base_dir())
	var file := FileAccess.open(output_path, FileAccess.WRITE)
	if file == null:
		_fail("cannot write report")
		return
	file.store_string(JSON.stringify(report, "\t"))
	file.close()
	print(JSON.stringify(report, "\t"))
	print("HAND TRANSFER DIAGNOSTIC OK")
	quit(0)


func _finger_track_report(sk: Skeleton3D, clip: Animation) -> Dictionary:
	var rotation_tracks: Dictionary = {}
	for track_index in clip.get_track_count():
		if clip.track_get_type(track_index) != Animation.TYPE_ROTATION_3D:
			continue
		var path: NodePath = clip.track_get_path(track_index)
		if path.get_subname_count() > 0:
			rotation_tracks[String(path.get_subname(0))] = track_index

	var result := {
		"finger_bone_count": 0,
		"finger_rotation_track_count": 0,
		"animated_finger_rotation_count": 0,
		"sample_count": SAMPLE_COUNT,
		"bones": []
	}
	for bone_index in sk.get_bone_count():
		var bone_name := String(sk.get_bone_name(bone_index))
		if not _is_finger_bone_name(bone_name):
			continue
		result["finger_bone_count"] += 1
		var parent_index := sk.get_bone_parent(bone_index)
		var row := {
			"name": bone_name,
			"parent": sk.get_bone_name(parent_index) if parent_index >= 0 else "",
			"rotation_track": false,
			"key_count": 0,
			"max_rest_relative_rotation_deg": 0.0
		}
		if rotation_tracks.has(bone_name):
			var track_index := int(rotation_tracks[bone_name])
			row["rotation_track"] = true
			row["key_count"] = clip.track_get_key_count(track_index)
			result["finger_rotation_track_count"] += 1
			var rest_q := sk.get_bone_rest(bone_index).basis.get_rotation_quaternion()
			var max_delta := 0.0
			for sample_index in SAMPLE_COUNT:
				var ratio := float(sample_index) / float(SAMPLE_COUNT - 1)
				var current_q := clip.rotation_track_interpolate(track_index, clip.length * ratio)
				var delta_q := (current_q * rest_q.inverse()).normalized()
				var angle := rad_to_deg(2.0 * acos(minf(1.0, absf(delta_q.dot(Quaternion.IDENTITY)))))
				max_delta = maxf(max_delta, angle)
			row["max_rest_relative_rotation_deg"] = max_delta
			if max_delta > 0.5:
				result["animated_finger_rotation_count"] += 1
		result["bones"].append(row)
	return result

func _is_finger_bone_name(bone_name: String) -> bool:
	var lower := bone_name.to_lower()
	for token in ["thumb", "index", "middle", "ring", "pinky", "little", "finger"]:
		if lower.contains(token):
			return true
	return false

func _measure_hands(sk: Skeleton3D, torso_names: Array, left_names: Array, right_names: Array, rest_pose: bool) -> Dictionary:
	var torso_i := sk.find_bone(str(torso_names[0]))
	var li := _indices(sk, left_names)
	var ri := _indices(sk, right_names)
	if torso_i < 0 or li.has(-1) or ri.has(-1):
		return {"available": false}

	var torso := _bone_transform(sk, torso_i, rest_pose)
	var torso_inverse := torso.affine_inverse()
	var left_shoulder := _bone_transform(sk, li[0], rest_pose).origin
	var right_shoulder := _bone_transform(sk, ri[0], rest_pose).origin
	var shoulder_width := maxf(left_shoulder.distance_to(right_shoulder), 0.0001)
	var left := _one_hand(sk, torso_inverse, li, shoulder_width, rest_pose)
	var right := _one_hand(sk, torso_inverse, ri, shoulder_width, rest_pose)
	var left_hand := _bone_transform(sk, li[2], rest_pose)
	var right_hand := _bone_transform(sk, ri[2], rest_pose)
	var gap := left_hand.origin.distance_to(right_hand.origin) / shoulder_width
	var midpoint := torso_inverse * ((left_hand.origin + right_hand.origin) * 0.5)
	return {
		"available": true,
		"shoulder_width_skeleton_units": shoulder_width,
		"left": left,
		"right": right,
		"hands_gap_shoulder_widths": gap,
		"hands_midpoint_torso_normalized": _vec3(midpoint / shoulder_width)
	}

func _one_hand(sk: Skeleton3D, torso_inverse: Transform3D, indices: Array, shoulder_width: float, rest_pose: bool) -> Dictionary:
	var shoulder := _bone_transform(sk, indices[0], rest_pose)
	var elbow := _bone_transform(sk, indices[1], rest_pose)
	var forearm := _bone_transform(sk, indices[1], rest_pose)
	var hand := _bone_transform(sk, indices[2], rest_pose)
	var local_hand := torso_inverse * hand
	var forearm_inverse := forearm.affine_inverse()
	var hand_in_forearm := forearm_inverse * hand
	var torso_q := local_hand.basis.get_rotation_quaternion()
	var forearm_q := hand_in_forearm.basis.get_rotation_quaternion()
	var hand_world := sk.global_transform * hand
	var forearm_world := sk.global_transform * forearm
	var hand_world_q := hand_world.basis.get_rotation_quaternion()
	var forearm_world_q := forearm_world.basis.get_rotation_quaternion()
	return {
		"hand_position_torso_normalized": _vec3(local_hand.origin / shoulder_width),
		"hand_rotation_torso_xyzw": [torso_q.x, torso_q.y, torso_q.z, torso_q.w],
		"hand_rotation_forearm_xyzw": [forearm_q.x, forearm_q.y, forearm_q.z, forearm_q.w],
		"hand_rotation_skeleton_xyzw": [hand.basis.get_rotation_quaternion().x, hand.basis.get_rotation_quaternion().y, hand.basis.get_rotation_quaternion().z, hand.basis.get_rotation_quaternion().w],
		"hand_rotation_world_xyzw": [hand_world_q.x, hand_world_q.y, hand_world_q.z, hand_world_q.w],
		"forearm_rotation_world_xyzw": [forearm_world_q.x, forearm_world_q.y, forearm_world_q.z, forearm_world_q.w],
		"upper_arm_length_shoulder_widths": shoulder.origin.distance_to(elbow.origin) / shoulder_width,
		"forearm_length_shoulder_widths": elbow.origin.distance_to(hand.origin) / shoulder_width
	}

func _bone_transform(sk: Skeleton3D, index: int, rest_pose: bool) -> Transform3D:
	return sk.get_bone_global_rest(index) if rest_pose else sk.get_bone_global_pose(index)

func _frame_info(transform: Transform3D) -> Dictionary:
	var q := transform.basis.get_rotation_quaternion()
	var scale := transform.basis.get_scale()
	return {
		"rotation_xyzw": [q.x, q.y, q.z, q.w],
		"scale": [scale.x, scale.y, scale.z],
		"origin": _vec3(transform.origin)
	}

func _hand_skin_weights(root: Node, sk: Skeleton3D) -> Dictionary:
	var result := {"mesh_instances": 0, "surfaces": 0, "left_hand_weighted_vertices": 0, "right_hand_weighted_vertices": 0, "left_forearm_weighted_vertices": 0, "right_forearm_weighted_vertices": 0}
	var lh := sk.find_bone("LeftHand")
	var rh := sk.find_bone("RightHand")
	var lf := sk.find_bone("LeftForeArm")
	var rf := sk.find_bone("RightForeArm")
	_count_skin_weights(root, sk, result, lh, rh, lf, rf)
	return result

func _count_skin_weights(node: Node, sk: Skeleton3D, result: Dictionary, lh: int, rh: int, lf: int, rf: int) -> void:
	if node is MeshInstance3D and node.mesh != null:
		result["mesh_instances"] += 1
		for surface in node.mesh.get_surface_count():
			result["surfaces"] += 1
			var arrays: Array = node.mesh.surface_get_arrays(surface)
			if arrays.size() <= Mesh.ARRAY_WEIGHTS or arrays[Mesh.ARRAY_BONES] == null or arrays[Mesh.ARRAY_WEIGHTS] == null:
				continue
			var bones: PackedInt32Array = arrays[Mesh.ARRAY_BONES]
			var weights: PackedFloat32Array = arrays[Mesh.ARRAY_WEIGHTS]
			var vertices: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
			if weights.size() > 0 and bones.size() == weights.size() and vertices.size() > 0 and weights.size() % vertices.size() == 0:
				var influences := weights.size() / vertices.size()
				for vertex in vertices.size():
					for slot in influences:
						var offset := vertex * influences + slot
						var bone_index := bones[offset]
						var weight := weights[offset]
						if weight <= 0.05:
							continue
						if bone_index == lh: result["left_hand_weighted_vertices"] += 1
						if bone_index == rh: result["right_hand_weighted_vertices"] += 1
						if bone_index == lf: result["left_forearm_weighted_vertices"] += 1
						if bone_index == rf: result["right_forearm_weighted_vertices"] += 1
	for child in node.get_children():
		_count_skin_weights(child, sk, result, lh, rh, lf, rf)

func _indices(sk: Skeleton3D, names: Array) -> Array:
	var result: Array = []
	for name in names:
		result.append(sk.find_bone(str(name)))
	return result

func _arm_bone_indices(sk: Skeleton3D) -> Dictionary:
	return {
		"left": _indices(sk, ["LeftShoulder", "LeftArm", "LeftForeArm", "LeftHand", "clavicle_l", "upperarm_l", "lowerarm_l", "hand_l"]),
		"right": _indices(sk, ["RightShoulder", "RightArm", "RightForeArm", "RightHand", "clavicle_r", "upperarm_r", "lowerarm_r", "hand_r"])
	}

func _vec3(v: Vector3) -> Array:
	return [v.x, v.y, v.z]

func _find_skeleton(node: Node) -> Skeleton3D:
	if node is Skeleton3D: return node
	for child in node.get_children():
		var found := _find_skeleton(child)
		if found != null: return found
	return null

func _find_player(node: Node) -> AnimationPlayer:
	if node is AnimationPlayer: return node
	for child in node.get_children():
		var found := _find_player(child)
		if found != null: return found
	return null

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
