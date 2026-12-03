#!/usr/bin/env -S godot --headless --script
## T3.2-FINAL Phase 0 diagnostic only.
## Reads source AnimStack .scn clips, measures existing tracks and renders review sheets.
## Never writes or exports modified animation data.
extends SceneTree

const SAMPLE_COUNT := 16
const TILE_SIZE := Vector2i(256, 384)
const CLOSEUP_COUNT := 6
const FINGER_TERMS := ["finger", "thumb", "index", "middle", "ring", "pinky", "little", "metacarpal"]

func _initialize() -> void:
	var args := _args(OS.get_cmdline_user_args())
	for key in ["pack", "anim-name", "out-dir", "report"]:
		if not args.has(key):
			_fail("missing --%s" % key)
			return
	await _run(args)

func _run(args: Dictionary) -> void:
	var packed := load(str(args["pack"])) as PackedScene
	if packed == null:
		_fail("could not load source PackedScene: %s" % args["pack"])
		return
	var scene := packed.instantiate()
	var viewport := SubViewport.new()
	viewport.size = Vector2i(512, 768)
	viewport.transparent_bg = true
	viewport.own_world_3d = true
	viewport.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	get_root().add_child(viewport)
	viewport.add_child(scene)

	var env := Environment.new()
	env.background_mode = Environment.BG_CLEAR_COLOR
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.ambient_light_color = Color(0.62, 0.62, 0.62)
	var world := WorldEnvironment.new()
	world.environment = env
	viewport.add_child(world)
	var light := DirectionalLight3D.new()
	light.rotation_degrees = Vector3(-45, -30, 0)
	light.light_energy = 1.5
	viewport.add_child(light)
	var camera := Camera3D.new()
	camera.fov = 40.0
	viewport.add_child(camera)
	camera.current = true
	await process_frame

	var player := _find_player(scene)
	var skeleton := _find_skeleton(scene)
	if player == null or skeleton == null:
		_fail("source scene is missing AnimationPlayer or Skeleton3D")
		return
	var wanted := str(args["anim-name"])
	var clip: Animation = _find_animation(player, wanted)
	if clip == null:
		_fail("animation not found: %s; available=%s" % [wanted, _available(player)])
		return

	var rotation_tracks: Dictionary = {}
	var finger_tracks: Array = []
	for i in clip.get_track_count():
		if clip.track_get_type(i) != Animation.TYPE_ROTATION_3D:
			continue
		var path := clip.track_get_path(i)
		if path.get_subname_count() == 0:
			continue
		var bone := String(path.get_subname(0))
		rotation_tracks[bone] = i
		if _is_finger_name(bone):
			finger_tracks.append({"bone": bone, "track": i, "key_count": clip.track_get_key_count(i)})

	var uniform_times: Array[float] = []
	for sample in SAMPLE_COUNT:
		uniform_times.append(clip.length * float(sample) / float(SAMPLE_COUNT - 1))
	var finger_results: Array = []
	var animated_finger_count := 0
	for item in finger_tracks:
		var max_delta := _max_track_delta(clip, int(item["track"]), uniform_times)
		var animated := max_delta > 0.1
		if animated:
			animated_finger_count += 1
		finger_results.append({
				"bone": item["bone"],
				"key_count": item["key_count"],
				"max_rotation_delta_deg_16_samples": max_delta,
				"animated_over_0_1_deg": animated
			})

	var hands := _find_hand_bones(skeleton)
	var proximity: Array = []
	if hands["left"] >= 0 and hands["right"] >= 0:
		var frame_count := maxi(2, int(ceil(clip.length * 30.0)) + 1)
		for frame in frame_count:
			var t := clip.length * float(frame) / float(frame_count - 1)
			await _seek(player, wanted, t)
			var left := skeleton.global_transform * skeleton.get_bone_global_pose(hands["left"]).origin
			var right := skeleton.global_transform * skeleton.get_bone_global_pose(hands["right"]).origin
			proximity.append({"time_s": t, "distance_m": left.distance_to(right), "midpoint": (left + right) * 0.5})
	proximity.sort_custom(func(a, b): return float(a["distance_m"]) < float(b["distance_m"]))

	var out_dir := str(args["out-dir"])
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(out_dir))
	var front_sheet := Image.create(TILE_SIZE.x * 4, TILE_SIZE.y * 4, false, Image.FORMAT_RGBA8)
	var side_sheet := Image.create(TILE_SIZE.x * 4, TILE_SIZE.y * 4, false, Image.FORMAT_RGBA8)
	for sample in SAMPLE_COUNT:
		var t := uniform_times[sample]
		await _seek(player, wanted, t)
		var front := await _capture(viewport, camera, Vector3(0, 1.0, 3.6), Vector3(0, 0.9, 0))
		var side := await _capture(viewport, camera, Vector3(3.6, 1.0, 0), Vector3(0, 0.9, 0))
		front.resize(TILE_SIZE.x, TILE_SIZE.y, Image.INTERPOLATE_LANCZOS)
		side.resize(TILE_SIZE.x, TILE_SIZE.y, Image.INTERPOLATE_LANCZOS)
		var tile := Vector2i(sample % 4, int(sample / 4))
		front_sheet.blit_rect(front, Rect2i(Vector2i.ZERO, TILE_SIZE), tile * TILE_SIZE)
		side_sheet.blit_rect(side, Rect2i(Vector2i.ZERO, TILE_SIZE), tile * TILE_SIZE)

	var front_path := out_dir.path_join("source_front_16.png")
	var side_path := out_dir.path_join("source_side_16.png")
	if front_sheet.save_png(ProjectSettings.globalize_path(front_path)) != OK or side_sheet.save_png(ProjectSettings.globalize_path(side_path)) != OK:
		_fail("failed to save source contact sheets")
		return

	var closeup_sheet := Image.create(TILE_SIZE.x * 3, TILE_SIZE.y * 2, false, Image.FORMAT_RGBA8)
	var closeup_times: Array[float] = []
	var closest_hand_samples: Array = []
	if not proximity.is_empty():
		for entry in proximity:
			var t := float(entry["time_s"])
			if closest_hand_samples.size() < CLOSEUP_COUNT:
				closest_hand_samples.append({"time_s": t, "distance_m": float(entry["distance_m"])})
			var distinct := true
			for existing in closeup_times:
				if absf(existing - t) < 0.12:
					distinct = false
					break
			if distinct:
				closeup_times.append(t)
			if closeup_times.size() >= CLOSEUP_COUNT:
				break
	for i in closeup_times.size():
		var t := closeup_times[i]
		await _seek(player, wanted, t)
		var midpoint := _hand_midpoint(skeleton, hands)
		var image := await _capture(viewport, camera, midpoint + Vector3(0.15, 0.05, 1.0), midpoint, 24.0)
		image.resize(TILE_SIZE.x, TILE_SIZE.y, Image.INTERPOLATE_LANCZOS)
		var tile := Vector2i(i % 3, int(i / 3))
		closeup_sheet.blit_rect(image, Rect2i(Vector2i.ZERO, TILE_SIZE), tile * TILE_SIZE)
	var closeup_path := out_dir.path_join("source_hands_nearest_6.png")
	if closeup_sheet.save_png(ProjectSettings.globalize_path(closeup_path)) != OK:
		_fail("failed to save hand closeup sheet")
		return

	var finger_total := finger_tracks.size()
	var report := {
		"task": "T3.2-FINAL Phase 0 source hand pose survey",
		"source_scene": str(args["pack"]),
		"clip": wanted,
		"clip_length_s": clip.length,
		"skeleton_bone_count": skeleton.get_bone_count(),
		"track_count": clip.get_track_count(),
		"uniform_samples": SAMPLE_COUNT,
		"uniform_sample_times_s": uniform_times,
		"finger_rotation_track_count": finger_total,
		"animated_finger_rotation_count": animated_finger_count,
		"finger_rotation_tracks": finger_results,
		"wrist_bone_indices": hands,
		"hand_proximity_scan_fps": 30,
		"closest_hand_samples": closest_hand_samples,
		"closeup_sample_times_s": closeup_times,
		"diagnostic_only": true,
		"motion_was_modified": false,
		"exported_animation": false,
		"outputs": [front_path, side_path, closeup_path]
	}
	var report_path := ProjectSettings.globalize_path(str(args["report"]))
	var f := FileAccess.open(report_path, FileAccess.WRITE)
	if f == null:
		_fail("could not write report: %s" % report_path)
		return
	f.store_string(JSON.stringify(report, "\t"))
	f.close()
	print(JSON.stringify(report, "\t"))
	print("SOURCE HAND SURVEY OK: %s" % wanted)
	quit(0)

func _seek(player: AnimationPlayer, animation: String, time_s: float) -> void:
	player.play(animation)
	player.seek(time_s, true)
	player.pause()
	await process_frame
	await RenderingServer.frame_post_draw

func _capture(vp: SubViewport, cam: Camera3D, position: Vector3, target: Vector3, fov: float = 40.0) -> Image:
	cam.fov = fov
	cam.position = position
	cam.look_at(target, Vector3.UP)
	await process_frame
	await RenderingServer.frame_post_draw
	return vp.get_texture().get_image()

func _max_track_delta(clip: Animation, track: int, times: Array[float]) -> float:
	if times.is_empty():
		return 0.0
	var baseline: Quaternion = clip.rotation_track_interpolate(track, times[0]).normalized()
	var maximum := 0.0
	for t in times:
		var q: Quaternion = clip.rotation_track_interpolate(track, t).normalized()
		var dot := clampf(absf(baseline.dot(q)), 0.0, 1.0)
		maximum = maxf(maximum, rad_to_deg(2.0 * acos(dot)))
	return maximum

func _find_hand_bones(sk: Skeleton3D) -> Dictionary:
	var left := -1
	var right := -1
	for i in sk.get_bone_count():
		var name := sk.get_bone_name(i).to_lower().replace(" ", "_")
		if name == "hand_l" or name == "lefthand" or name == "left_hand":
			left = i
		elif name == "hand_r" or name == "righthand" or name == "right_hand":
			right = i
	return {"left": left, "right": right}

func _hand_midpoint(sk: Skeleton3D, hands: Dictionary) -> Vector3:
	if int(hands["left"]) < 0 or int(hands["right"]) < 0:
		return Vector3(0, 1.1, 0)
	var l := sk.global_transform * sk.get_bone_global_pose(int(hands["left"])).origin
	var r := sk.global_transform * sk.get_bone_global_pose(int(hands["right"])).origin
	return (l + r) * 0.5

func _is_finger_name(name: String) -> bool:
	var lower := name.to_lower()
	for term in FINGER_TERMS:
		if lower.contains(term):
			return true
	return false

func _find_animation(player: AnimationPlayer, wanted: String) -> Animation:
	for lib_name in player.get_animation_library_list():
		var lib := player.get_animation_library(lib_name)
		for anim_name in lib.get_animation_list():
			if str(anim_name) == wanted:
				return lib.get_animation(anim_name)
	return null

func _available(player: AnimationPlayer) -> Array:
	var result: Array = []
	for lib_name in player.get_animation_library_list():
		var lib := player.get_animation_library(lib_name)
		for anim_name in lib.get_animation_list():
			result.append(str(anim_name))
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

func _args(items: PackedStringArray) -> Dictionary:
	var out := {}
	var i := 0
	while i < items.size():
		var item := items[i]
		if item.begins_with("--") and i + 1 < items.size():
			out[item.substr(2)] = items[i + 1]
			i += 2
		else:
			i += 1
	return out

func _fail(message: String) -> void:
	push_error(message)
	quit(1)
