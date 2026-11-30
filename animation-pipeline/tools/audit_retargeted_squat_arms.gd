#!/usr/bin/env -S godot --headless --script
## Diagnostic only: compare retargeted Meshy arm pose with the source mocap report.
## Reads the temporary GLB generated in the same CI job; never writes or uploads the GLB.
extends SceneTree

func _initialize() -> void:
	var a := _args(OS.get_cmdline_user_args())
	for key in ["glb", "source-report", "report"]:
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

	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	var glb_path := ProjectSettings.globalize_path(str(a["glb"]))
	if doc.append_from_file(glb_path, state) != OK:
		_fail("could not load temporary retargeted GLB")
		return
	var root := doc.generate_scene(state)
	if root == null:
		_fail("could not instantiate temporary retargeted GLB")
		return
	get_root().add_child(root)
	await process_frame

	var skeleton := _skeleton(root)
	var player := _player(root)
	if skeleton == null or player == null:
		_fail("retargeted GLB has no Skeleton3D or AnimationPlayer")
		return

	var animation_name := "bodyweight_squat"
	if not player.has_animation(animation_name):
		_fail("retargeted animation not found: %s; available=%s" % [animation_name, _available(player)])
		return
	var clip := player.get_animation(animation_name)
	var source_length := float(source_report.get("clip_length_s", 0.0))
	if source_length <= 0.0:
		_fail("source report has invalid clip length")
		return

	var report := {
		"task": "T3.1-retargeted-arm-pose-audit",
		"verdict": "DIAGNOSTIC_ONLY",
		"diagnostic_only": true,
		"retargeted_glb_uploaded": false,
		"animation": animation_name,
		"source_length_s": source_length,
		"target_length_s": clip.length,
		"target_skeleton_bones": skeleton.get_bone_count(),
		"rest_pose": _arm_measurements(skeleton, true),
		"samples": []
	}

	var source_samples: Array = source_report.get("measurements", [])
	if source_samples.is_empty():
		_fail("source report has no pose samples")
		return

	for source_sample in source_samples:
		var source_time := float(source_sample["time_s"])
		var target_time := clip.length * clampf(source_time / source_length, 0.0, 1.0)
		player.play(animation_name)
		player.seek(target_time, true)
		player.pause()
		await process_frame
		var target_arms := _arm_measurements(skeleton, false)
		var sample_result := {
			"source_time_s": source_time,
			"target_time_s": target_time,
			"arms": {},
			"target_minus_source": {}
		}
		for side in ["l", "r"]:
			var source_arm: Dictionary = source_sample["arm_" + side]
			var target_arm: Dictionary = target_arms["arm_" + side]
			sample_result["arms"][side] = {
				"source": source_arm,
				"target": target_arm
			}
			var delta: Dictionary = {}
			for metric in ["upperarm_elevation_deg", "elbow_flexion_deg", "hand_above_shoulder_m"]:
				delta[metric] = float(target_arm[metric]) - float(source_arm[metric])
			sample_result["target_minus_source"][side] = delta
		report["samples"].append(sample_result)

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

func _arm_measurements(sk: Skeleton3D, rest_pose: bool) -> Dictionary:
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
