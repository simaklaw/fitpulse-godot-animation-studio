#!/usr/bin/env -S godot --headless --script
## Diagnostic only: render the original imported squat mocap scene without retargeting.
## No animation keys are created or modified. Outputs source pose measurements + contact sheets.
extends SceneTree

const VIEW_SIZE := Vector2i(512, 768)
const TILE_SIZE := Vector2i(256, 384)
const SAMPLE_COUNT := 8

func _initialize() -> void:
	var a := _args(OS.get_cmdline_user_args())
	for k in ["pack", "anim-name", "map", "out-dir", "report"]:
		if not a.has(k):
			push_error("missing --%s" % k)
			quit(2)
			return
	await _run(a)

func _run(a: Dictionary) -> void:
	var packed := load(str(a["pack"])) as PackedScene
	if packed == null:
		_fail("could not load source PackedScene: %s" % a["pack"])
		return

	var scene := packed.instantiate()
	var vp := SubViewport.new()
	vp.size = VIEW_SIZE
	vp.transparent_bg = true
	vp.own_world_3d = true
	vp.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	get_root().add_child(vp)
	vp.add_child(scene)

	var env := Environment.new()
	env.background_mode = Environment.BG_CLEAR_COLOR
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.ambient_light_color = Color(0.6, 0.6, 0.6)
	var world := WorldEnvironment.new()
	world.environment = env
	vp.add_child(world)

	var sun := DirectionalLight3D.new()
	sun.rotation_degrees = Vector3(-45, -30, 0)
	sun.light_energy = 1.5
	vp.add_child(sun)

	var cam := Camera3D.new()
	cam.fov = 40.0
	vp.add_child(cam)
	cam.current = true

	await process_frame
	var player := _player(scene)
	var skeleton := _skeleton(scene)
	if player == null or skeleton == null:
		_fail("source scene is missing AnimationPlayer or Skeleton3D")
		return

	var wanted := str(a["anim-name"])
	var found := false
	var clip: Animation
	for lib_name in player.get_animation_library_list():
		var lib := player.get_animation_library(lib_name)
		for anim_name in lib.get_animation_list():
			if str(anim_name) == wanted:
				clip = lib.get_animation(anim_name)
				found = true
	if not found or clip == null:
		_fail("source clip not found: %s; available=%s" % [wanted, _available(player)])
		return

	# Resolve the exact source bones that the existing Meshy retarget map consumes.
	var map_doc: Variant = JSON.parse_string(FileAccess.get_file_as_string(str(a["map"])))
	if typeof(map_doc) != TYPE_DICTIONARY or not map_doc.has("bone_map"):
		_fail("invalid source/target bone map: %s" % a["map"])
		return
	var source_bones: Array[String] = []
	for entry in map_doc["bone_map"]:
		if entry.get("ue") == null:
			continue
		var bone_name := str(entry["ue"])
		if skeleton.find_bone(bone_name) >= 0 and not source_bones.has(bone_name):
			source_bones.append(bone_name)

	var rotation_tracks: Dictionary = {}
	var position_tracks: Dictionary = {}
	var scale_tracks: Dictionary = {}
	for track_index in clip.get_track_count():
		var track_path := clip.track_get_path(track_index)
		if track_path.get_subname_count() < 1:
			continue
		var track_bone := String(track_path.get_subname(0))
		match clip.track_get_type(track_index):
			Animation.TYPE_ROTATION_3D:
				rotation_tracks[track_bone] = track_index
			Animation.TYPE_POSITION_3D:
				position_tracks[track_bone] = track_index
			Animation.TYPE_SCALE_3D:
				scale_tracks[track_bone] = track_index

	var out_dir := str(a["out-dir"])
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(out_dir))
	var front := Image.create(TILE_SIZE.x * 4, TILE_SIZE.y * 2, false, Image.FORMAT_RGBA8)
	var side := Image.create(TILE_SIZE.x * 4, TILE_SIZE.y * 2, false, Image.FORMAT_RGBA8)
	var report := {
		"task": "T3.1-source-squat-arm-audit",
		"source_scene": str(a["pack"]),
		"clip": wanted,
		"clip_length_s": clip.length,
		"sample_count": SAMPLE_COUNT,
		"skeleton_bone_count": skeleton.get_bone_count(),
		"diagnostic_only": true,
		"motion_was_modified": false,
		"reconstruction_method": "retarget_meshy.gd raw-track forward-kinematics compared with Godot evaluated Skeleton3D pose",
		"mapped_source_bones": source_bones,
		"measurements": []
	}

	player.play(wanted)
	for sample in SAMPLE_COUNT:
		var t := clip.length * float(sample) / float(SAMPLE_COUNT - 1)
		player.play(wanted)
		player.seek(t, true)
		player.pause()
		await process_frame
		await RenderingServer.frame_post_draw

		var front_img := await _capture(vp, cam, Vector3(0, 1.0, 3.6))
		if front_img.is_empty():
			_fail("front render is empty at sample %d" % sample)
			return
		var front_tile := front_img
		front_tile.resize(TILE_SIZE.x, TILE_SIZE.y, Image.INTERPOLATE_LANCZOS)
		front.blit_rect(front_tile, Rect2i(0, 0, TILE_SIZE.x, TILE_SIZE.y),
			Vector2i((sample % 4) * TILE_SIZE.x, int(sample / 4) * TILE_SIZE.y))

		var side_img := await _capture(vp, cam, Vector3(3.6, 1.0, 0))
		if side_img.is_empty():
			_fail("side render is empty at sample %d" % sample)
			return
		var side_tile := side_img
		side_tile.resize(TILE_SIZE.x, TILE_SIZE.y, Image.INTERPOLATE_LANCZOS)
		side.blit_rect(side_tile, Rect2i(0, 0, TILE_SIZE.x, TILE_SIZE.y),
			Vector2i((sample % 4) * TILE_SIZE.x, int(sample / 4) * TILE_SIZE.y))

		var reconstructed := _reconstruct_skeleton(skeleton, clip, t, rotation_tracks, position_tracks, scale_tracks)
		report["measurements"].append(_arm_measurements(skeleton, t, reconstructed, source_bones))

	var max_rotation_error := 0.0
	var max_position_error := 0.0
	for sample_result in report["measurements"]:
		for bone_error in sample_result["reconstruction_error"]:
			max_rotation_error = maxf(max_rotation_error, float(bone_error["rotation_error_deg"]))
			max_position_error = maxf(max_position_error, float(bone_error["position_error_m"]))
	report["reconstruction_summary"] = {
		"max_rotation_error_deg": max_rotation_error,
		"max_position_error_m": max_position_error
	}

	var front_path := out_dir.path_join("source_front_contact.png")
	var side_path := out_dir.path_join("source_side_contact.png")
	if front.save_png(ProjectSettings.globalize_path(front_path)) != OK:
		_fail("could not save front contact sheet")
		return
	if side.save_png(ProjectSettings.globalize_path(side_path)) != OK:
		_fail("could not save side contact sheet")
		return
	report["outputs"] = [front_path, side_path]
	var f := FileAccess.open(str(a["report"]), FileAccess.WRITE)
	if f == null:
		_fail("could not write report: %s" % a["report"])
		return
	f.store_string(JSON.stringify(report, "\t"))
	f.close()
	print(JSON.stringify(report, "\t"))
	print("SOURCE AUDIT OK: %s" % wanted)
	quit(0)

func _capture(vp: SubViewport, cam: Camera3D, position: Vector3) -> Image:
	cam.position = position
	cam.look_at(Vector3(0, 0.9, 0), Vector3.UP)
	await process_frame
	await RenderingServer.frame_post_draw
	return vp.get_texture().get_image()

func _arm_measurements(sk: Skeleton3D, time_s: float, reconstructed: Array[Transform3D], source_bones: Array[String]) -> Dictionary:
	var result := {"time_s": time_s}
	for side_name in ["l", "r"]:
		var shoulder_i := sk.find_bone("upperarm_" + side_name)
		var elbow_i := sk.find_bone("lowerarm_" + side_name)
		var wrist_i := sk.find_bone("hand_" + side_name)
		if shoulder_i < 0 or elbow_i < 0 or wrist_i < 0:
			result["arm_" + side_name] = {"available": false}
			continue
		var shoulder := sk.get_bone_global_pose(shoulder_i).origin
		var elbow := sk.get_bone_global_pose(elbow_i).origin
		var wrist := sk.get_bone_global_pose(wrist_i).origin
		var upper := elbow - shoulder
		var horizontal := sqrt(upper.x * upper.x + upper.z * upper.z)
		var elevation := rad_to_deg(atan2(upper.y, horizontal))
		var flexion := 180.0 - rad_to_deg((shoulder - elbow).angle_to(wrist - elbow))
		result["arm_" + side_name] = {
			"available": true,
			"upperarm_elevation_deg": elevation,
			"elbow_flexion_deg": flexion,
			"hand_above_shoulder_m": wrist.y - shoulder.y
		}

	var errors: Array = []
	var world_scale := sk.global_transform.basis.get_scale().x
	for bone_name in source_bones:
		var bone_index := sk.find_bone(bone_name)
		if bone_index < 0:
			continue
		var actual := sk.get_bone_global_pose(bone_index)
		var rebuilt := reconstructed[bone_index]
		var actual_q := actual.basis.get_rotation_quaternion()
		var rebuilt_q := rebuilt.basis.get_rotation_quaternion()
		var q_dot := minf(1.0, absf(actual_q.dot(rebuilt_q)))
		errors.append({
			"bone": bone_name,
			"rotation_error_deg": rad_to_deg(2.0 * acos(q_dot)),
			"position_error_m": (actual.origin - rebuilt.origin).length() * world_scale
		})
	result["reconstruction_error"] = errors
	return result

func _reconstruct_skeleton(sk: Skeleton3D, clip: Animation, time_s: float, rotation_tracks: Dictionary, position_tracks: Dictionary, scale_tracks: Dictionary) -> Array[Transform3D]:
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

func _available(player: AnimationPlayer) -> Array:
	var result: Array = []
	for lib_name in player.get_animation_library_list():
		var lib := player.get_animation_library(lib_name)
		for anim_name in lib.get_animation_list():
			result.append(str(anim_name))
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

func _args(user_args: PackedStringArray) -> Dictionary:
	var result := {}
	var i := 0
	while i < user_args.size():
		if user_args[i].begins_with("--") and i + 1 < user_args.size():
			result[user_args[i].substr(2)] = user_args[i + 1]
			i += 2
		else:
			i += 1
	return result

func _fail(message: String) -> void:
	push_error(message)
	quit(1)
