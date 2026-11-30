#!/usr/bin/env -S godot --headless --script
## Diagnostic only: render the original imported squat mocap scene without retargeting.
## No animation keys are created or modified. Outputs source pose measurements + contact sheets.
extends SceneTree

const VIEW_SIZE := Vector2i(512, 768)
const TILE_SIZE := Vector2i(256, 384)
const SAMPLE_COUNT := 8

func _initialize() -> void:
	var a := _args(OS.get_cmdline_user_args())
	for k in ["pack", "anim-name", "out-dir", "report"]:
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
		"measurements": []
	}

	player.play(wanted)
	for sample in SAMPLE_COUNT:
		var t := clip.length * float(sample) / float(SAMPLE_COUNT - 1)
		player.seek(t, true)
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

		report["measurements"].append(_arm_measurements(skeleton, t))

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

func _arm_measurements(sk: Skeleton3D, time_s: float) -> Dictionary:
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
		var forearm := wrist - elbow
		var horizontal := sqrt(upper.x * upper.x + upper.z * upper.z)
		var elevation := rad_to_deg(atan2(upper.y, horizontal))
		var flexion := 180.0 - rad_to_deg((shoulder - elbow).angle_to(wrist - elbow))
		result["arm_" + side_name] = {
			"available": true,
			"upperarm_elevation_deg": elevation,
			"elbow_flexion_deg": flexion,
			"hand_above_shoulder_m": wrist.y - shoulder.y
		}
	return result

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
