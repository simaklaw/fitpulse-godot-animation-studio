#!/usr/bin/env -S godot --headless --script
## Diagnostic-only arm pose comparison for the production retargeted GLB.
## The GLB is read in-place and is never written or exported by this script.
extends SceneTree

func _initialize() -> void:
	var args := _args(OS.get_cmdline_user_args())
	for key in ["glb", "source-report", "report"]:
		if not args.has(key):
			push_error("missing --%s" % key)
			quit(2)
			return
	await _run(args)

func _run(args: Dictionary) -> void:
	var source_report: Variant = JSON.parse_string(
		FileAccess.get_file_as_string(str(args["source-report"]))
	)
	if typeof(source_report) != TYPE_DICTIONARY:
		_fail("source pose report is missing or invalid")
		return

	var gltf := GLTFDocument.new()
	var state := GLTFState.new()
	var glb_path := ProjectSettings.globalize_path(str(args["glb"]))
	if gltf.append_from_file(glb_path, state) != OK:
		_fail("could not load temporary retargeted GLB")
		return
	var root := gltf.generate_scene(state)
	if root == null:
		_fail("could not instantiate temporary retargeted GLB")
		return
	get_root().add_child(root)
	await process_frame

	var skeleton := _find_skeleton(root)
	var player := _find_player(root)
	if skeleton == null or player == null:
		_fail("retargeted GLB has no Skeleton3D or AnimationPlayer")
		return

	const ANIMATION_NAME := "bodyweight_squat"
	if not player.has_animation(ANIMATION_NAME):
		_fail("animation bodyweight_squat not found; available=%s" % _available_animations(player))
		return
	var clip := player.get_animation(ANIMATION_NAME)
	var source_length := float(source_report.get("clip_length_s", 0.0))
	if source_length <= 0.0:
		_fail("source clip length in report is invalid")
		return

	var source_samples: Array = source_report.get("measurements", [])
	if source_samples.size() < 8:
		_fail("source report contains fewer than eight samples")
		return

	var report := {
		"task": "T3.1-production-arm-pose-verification",
		"diagnostic_only": true,
		"retargeted_glb_uploaded": false,
		"source_clip": str(source_report.get("clip", "")),
		"target_animation": ANIMATION_NAME,
		"source_length_s": source_length,
		"target_length_s": clip.length,
		"target_skeleton_bones": skeleton.get_bone_count(),
		"target_rest_pose": _measure_arms(skeleton, true),
		"samples": []
	}

	for source_sample in source_samples:
		var source_time := float(source_sample["time_s"])
		var target_time := clip.length * clampf(source_time / source_length, 0.0, 1.0)

		player.play(ANIMATION_NAME)
		player.seek(target_time, true)
		player.pause()
		await process_frame

		var target_arms := _measure_arms(skeleton, false)
		var sample_result := {
			"source_time_s": source_time,
			"target_time_s": target_time,
			"arms": {}
		}
		for side in ["l", "r"]:
			var source_arm: Dictionary = source_sample.get("arm_" + side, {})
			var target_arm: Dictionary = target_arms.get("arm_" + side, {})
			sample_result["arms"][side] = {
				"source": source_arm,
				"target": target_arm
			}
		report["samples"].append(sample_result)

	var output_path := ProjectSettings.globalize_path(str(args["report"]))
	DirAccess.make_dir_recursive_absolute(output_path.get_base_dir())
	var file := FileAccess.open(output_path, FileAccess.WRITE)
	if file == null:
		_fail("could not write report: %s" % args["report"])
		return
	file.store_string(JSON.stringify(report, "\t"))
	file.close()
	print(JSON.stringify(report, "\t"))
	print("PRODUCTION ARM POSE AUDIT OK")
	quit(0)

func _measure_arms(sk: Skeleton3D, rest_pose: bool) -> Dictionary:
	var result := {}
	for side in ["l", "r"]:
		var shoulder_name := "LeftArm" if side == "l" else "RightArm"
		var elbow_name := "LeftForeArm" if side == "l" else "RightForeArm"
		var hand_name := "LeftHand" if side == "l" else "RightHand"
		var shoulder_index := sk.find_bone(shoulder_name)
		var elbow_index := sk.find_bone(elbow_name)
		var hand_index := sk.find_bone(hand_name)
		if shoulder_index < 0 or elbow_index < 0 or hand_index < 0:
			result["arm_" + side] = {"available": false}
			continue

		var shoulder_pose := sk.get_bone_global_rest(shoulder_index) if rest_pose else sk.get_bone_global_pose(shoulder_index)
		var elbow_pose := sk.get_bone_global_rest(elbow_index) if rest_pose else sk.get_bone_global_pose(elbow_index)
		var hand_pose := sk.get_bone_global_rest(hand_index) if rest_pose else sk.get_bone_global_pose(hand_index)
		var shoulder := sk.global_transform * shoulder_pose.origin
		var elbow := sk.global_transform * elbow_pose.origin
		var hand := sk.global_transform * hand_pose.origin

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

func _available_animations(player: AnimationPlayer) -> Array:
	var result: Array = []
	for library_name in player.get_animation_library_list():
		var library := player.get_animation_library(library_name)
		for animation_name in library.get_animation_list():
			result.append(str(animation_name))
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
