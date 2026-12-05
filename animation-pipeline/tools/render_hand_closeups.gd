#!/usr/bin/env -S godot --headless --script
## Review-only hand close-up renders for one GLB + one animation.
## Does not change animation data, skeleton, skin binds or the exported asset.
## Usage:
##   godot --headless --path . --script animation-pipeline/tools/render_hand_closeups.gd -- \
##     --target out/x.glb --target-anim bodyweight_squat \
##     --times "0.0,0.8667" --out-dir out/hands [--distance 0.42]
extends SceneTree

const VIEWPORT_SIZE := Vector2i(640, 640)
const CAMERA_FOV_DEG := 35.0
const BACKGROUND_COLOR := Color(0.12, 0.14, 0.17, 1.0)

func _initialize() -> void:
	await _run(_args(OS.get_cmdline_user_args()))

func _run(args: Dictionary) -> void:
	for key in ["target", "target-anim", "times", "out-dir"]:
		if not args.has(key):
			push_error("missing --%s" % key)
			quit(2)
			return
	var distance := float(args.get("distance", "0.42"))
	var document := GLTFDocument.new()
	var state := GLTFState.new()
	var target_path := _absolute_path(str(args["target"]))
	if document.append_from_file(target_path, state) != OK:
		push_error("could not load GLB: %s" % target_path)
		quit(1)
		return
	var root := document.generate_scene(state)
	var viewport := _make_viewport()
	get_root().add_child(viewport)
	viewport.add_child(root)
	_add_lighting(viewport)
	var camera := _add_camera(viewport)
	await process_frame

	var skeleton := _find_skeleton(root)
	var player := _find_player(root)
	if skeleton == null or player == null:
		push_error("scene is missing Skeleton3D or AnimationPlayer")
		quit(1)
		return
	var key := _find_animation_key(player, str(args["target-anim"]))
	if key == "":
		push_error("animation not found: %s" % str(args["target-anim"]))
		quit(1)
		return

	var output_dir := _absolute_path(str(args["out-dir"]))
	DirAccess.make_dir_recursive_absolute(output_dir)
	var times: Array = []
	for raw in str(args["times"]).split(",", false):
		times.append(float(raw))
	var records: Array = []
	for time_s in times:
		_seek(player, key, time_s, skeleton)
		for hand in ["LeftHand", "RightHand"]:
			var bone := skeleton.find_bone(hand)
			if bone < 0:
				continue
			# Wrist origin plus half a hand length forward gives a centred close-up.
			var wrist: Vector3 = skeleton.global_transform * skeleton.get_bone_global_pose(bone).origin
			var child := _child_bone(skeleton, bone)
			var forward := Vector3.UP
			if child >= 0:
				var child_pos: Vector3 = skeleton.global_transform * skeleton.get_bone_global_pose(child).origin
				if wrist.distance_to(child_pos) > 0.0001:
					forward = (child_pos - wrist).normalized()
			var center := wrist + forward * distance * 0.28
			for view in [{"name": "front", "dir": Vector3(0, 0, 1)}, {"name": "side", "dir": Vector3(1, 0, 0)}, {"name": "top", "dir": Vector3(0, 1, 0.001)}]:
				camera.global_position = center + (view["dir"] as Vector3).normalized() * distance
				camera.look_at(center, Vector3.UP if view["name"] != "top" else Vector3(0, 0, -1))
				await process_frame
				await RenderingServer.frame_post_draw
				var image: Image = viewport.get_texture().get_image()
				var file := "%s_t%.4f_%s.png" % [hand.to_lower(), time_s, str(view["name"])]
				image.save_png(output_dir.path_join(file))
				print("HAND CLOSEUP %s foreground=%d" % [file, _foreground_samples(image)])
				records.append({"hand": hand, "time_s": time_s, "view": view["name"], "file": file})
	var manifest := {"review_only": true, "motion_modified": false, "target": target_path, "animation": key, "distance_m": distance, "renders": records}
	var f := FileAccess.open(output_dir.path_join("manifest.json"), FileAccess.WRITE)
	f.store_string(JSON.stringify(manifest, "\t") + "\n")
	f.close()
	print("HAND CLOSEUP OK: %d renders" % records.size())
	quit(0)

func _child_bone(skeleton: Skeleton3D, bone: int) -> int:
	for i in skeleton.get_bone_count():
		if skeleton.get_bone_parent(i) == bone:
			return i
	return -1

func _make_viewport() -> SubViewport:
	var viewport := SubViewport.new()
	viewport.size = VIEWPORT_SIZE
	viewport.transparent_bg = false
	viewport.own_world_3d = true
	viewport.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	return viewport

func _add_lighting(viewport: SubViewport) -> void:
	var environment := Environment.new()
	environment.background_mode = Environment.BG_COLOR
	environment.background_color = BACKGROUND_COLOR
	environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	environment.ambient_light_color = Color(0.65, 0.65, 0.68)
	var world := WorldEnvironment.new()
	world.environment = environment
	viewport.add_child(world)
	var sun := DirectionalLight3D.new()
	sun.rotation_degrees = Vector3(-40, -25, 0)
	sun.light_energy = 1.6
	viewport.add_child(sun)
	var fill := DirectionalLight3D.new()
	fill.rotation_degrees = Vector3(-10, 150, 0)
	fill.light_energy = 0.55
	viewport.add_child(fill)

func _add_camera(viewport: SubViewport) -> Camera3D:
	var camera := Camera3D.new()
	camera.fov = CAMERA_FOV_DEG
	viewport.add_child(camera)
	camera.current = true
	return camera

func _foreground_samples(image: Image) -> int:
	var count := 0
	for y in range(0, image.get_height(), 3):
		for x in range(0, image.get_width(), 3):
			var pixel := image.get_pixel(x, y)
			if absf(pixel.r - BACKGROUND_COLOR.r) + absf(pixel.g - BACKGROUND_COLOR.g) + absf(pixel.b - BACKGROUND_COLOR.b) > 0.08:
				count += 1
	return count

func _seek(player: AnimationPlayer, key: String, time_s: float, skeleton: Skeleton3D) -> void:
	player.play(key)
	player.seek(time_s, true)
	player.pause()
	skeleton.force_update_all_bone_transforms()

func _find_animation_key(player: AnimationPlayer, wanted: String) -> String:
	for library_name in player.get_animation_library_list():
		var library := player.get_animation_library(library_name)
		for animation_name in library.get_animation_list():
			if str(animation_name).to_lower() == wanted.to_lower():
				return str(animation_name) if str(library_name) == "" else str(library_name) + "/" + str(animation_name)
	return ""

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

func _absolute_path(path: String) -> String:
	return ProjectSettings.globalize_path(path) if not path.is_absolute_path() else path

func _args(raw: PackedStringArray) -> Dictionary:
	var result := {}
	var index := 0
	while index < raw.size():
		var item := str(raw[index])
		if item.begins_with("--"):
			var key := item.trim_prefix("--")
			if index + 1 < raw.size() and not str(raw[index + 1]).begins_with("--"):
				result[key] = str(raw[index + 1])
				index += 1
			else:
				result[key] = true
		index += 1
	return result
