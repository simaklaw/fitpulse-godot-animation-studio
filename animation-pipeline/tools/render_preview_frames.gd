#!/usr/bin/env -S godot --headless --script
## Review-only preview renderer: matching front and side frame sequences of an
## already-retargeted GLB. Never edits animation data, Skin binds or the GLB.
## Usage:
##   godot --headless --script render_preview_frames.gd -- --target out/x.glb \
##     --target-anim bodyweight_squat --out-dir out/preview --fps 24
extends SceneTree

const VIEWPORT_SIZE := Vector2i(512, 768)
const CAMERA_FOV_DEG := 40.0
const BACKGROUND_COLOR := Color(0.12, 0.14, 0.17, 1.0)

func _initialize() -> void:
	await _run(_args(OS.get_cmdline_user_args()))

func _run(args: Dictionary) -> void:
	for key in ["target", "target-anim", "out-dir"]:
		if not args.has(key):
			push_error("missing --%s" % key)
			quit(2)
			return
	var document := GLTFDocument.new()
	var state := GLTFState.new()
	var target_path := _absolute(str(args["target"]))
	if document.append_from_file(target_path, state) != OK:
		push_error("could not load target GLB: %s" % target_path)
		quit(1)
		return
	var scene: Node = document.generate_scene(state)
	var viewport := SubViewport.new()
	viewport.size = VIEWPORT_SIZE
	viewport.transparent_bg = false
	viewport.own_world_3d = true
	viewport.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	get_root().add_child(viewport)
	viewport.add_child(scene)
	_add_lighting(viewport)

	var skeleton := _find_skeleton(scene)
	var player := _find_player(scene)
	if skeleton == null or player == null:
		push_error("target scene is missing Skeleton3D or AnimationPlayer")
		quit(1)
		return
	var key := _find_key(player, str(args["target-anim"]))
	if key == "":
		push_error("target animation not found: %s" % args["target-anim"])
		quit(1)
		return

	# Framing is the proven preview framing from retarget_glb.gd (this rig's
	# skinned mesh node carries a 1/100 authoring scale, so world-space bone
	# positions are not in metres and cannot be used for camera framing).
	var centre := Vector3(0.0, 0.9, 0.0)
	var distance := 3.6
	var camera := Camera3D.new()
	camera.fov = CAMERA_FOV_DEG
	viewport.add_child(camera)
	camera.current = true

	var output_dir := _absolute(str(args["out-dir"]))
	DirAccess.make_dir_recursive_absolute(output_dir)
	var fps := float(args.get("fps", "24"))
	var length: float = player.get_animation(key).length
	var count := maxi(2, int(ceil(length * fps)))
	player.play(key)
	await process_frame
	await RenderingServer.frame_post_draw
	var views := {
		"front": centre + Vector3(0.0, 0.0, distance),
		"side": centre + Vector3(distance, 0.0, 0.0),
	}
	for frame in count:
		player.seek(float(frame) / fps, true)
		for name in views:
			camera.global_position = views[name]
			camera.look_at(centre, Vector3.UP)
			await process_frame
			await RenderingServer.frame_post_draw
			if not _save(viewport, output_dir.path_join("%s_%03d.png" % [name, frame]), "%s_%03d" % [name, frame]):
				quit(1)
				return
	print("PREVIEW FRAMES OK: %d frames x 2 views, fps=%.1f, length=%.4fs" % [count, fps, length])
	quit(0)

func _save(viewport: SubViewport, path: String, label: String) -> bool:
	var image: Image = viewport.get_texture().get_image()
	if image.is_empty():
		push_error("PREVIEW GATE %s: image is empty" % label)
		return false
	var visible := 0
	for y in range(0, image.get_height(), 2):
		for x in range(0, image.get_width(), 2):
			if image.get_pixel(x, y).a > 0.05:
				visible += 1
	if visible < 16:
		push_error("PREVIEW GATE %s: empty frame (samples=%d)" % [label, visible])
		return false
	if image.save_png(path) != OK:
		push_error("PREVIEW GATE %s: save_png failed" % label)
		return false
	return true

func _add_lighting(viewport: SubViewport) -> void:
	var environment := Environment.new()
	environment.background_mode = Environment.BG_COLOR
	environment.background_color = BACKGROUND_COLOR
	environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	environment.ambient_light_color = Color(0.62, 0.62, 0.62)
	var world := WorldEnvironment.new()
	world.environment = environment
	viewport.add_child(world)
	var sun := DirectionalLight3D.new()
	sun.rotation_degrees = Vector3(-45, -30, 0)
	sun.light_energy = 1.6
	viewport.add_child(sun)

func _meshes(node: Node) -> Array:
	var result: Array = []
	if node is MeshInstance3D and (node as MeshInstance3D).is_visible_in_tree():
		result.append(node)
	for child in node.get_children():
		result.append_array(_meshes(child))
	return result

func _find_skeleton(node: Node) -> Skeleton3D:
	if node is Skeleton3D:
		return node as Skeleton3D
	for child in node.get_children():
		var found := _find_skeleton(child)
		if found != null:
			return found
	return null

func _find_player(node: Node) -> AnimationPlayer:
	if node is AnimationPlayer:
		return node as AnimationPlayer
	for child in node.get_children():
		var found := _find_player(child)
		if found != null:
			return found
	return null

func _first_bone(skeleton: Skeleton3D, names: Array) -> int:
	for name in names:
		var index := skeleton.find_bone(str(name))
		if index >= 0:
			return index
	return -1

func _find_key(player: AnimationPlayer, wanted: String) -> String:
	for library in player.get_animation_library_list():
		var animation_library := player.get_animation_library(library)
		for name in animation_library.get_animation_list():
			if str(name) == wanted:
				return str(name)
			if wanted != "" and str(name).ends_with(wanted):
				return str(name)
	return ""

func _absolute(path: String) -> String:
	if path.begins_with("res://") or path.begins_with("user://"):
		return ProjectSettings.globalize_path(path)
	if path.is_absolute_path():
		return path
	return ProjectSettings.globalize_path("res://" + path)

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
