#!/usr/bin/env -S godot --headless --script
## Renders frames of a rigged+animated GLB from a skeleton-framed camera.
## Usage:
##   xvfb-run -a godot --path . --display-driver x11 --rendering-method gl_compatibility \
##     --script animation-pipeline/tools/t35_render_rig.gd -- \
##     --glb out/quaternius_male_squats.glb --anim bodyweight_squat --out-dir out/t35_frames --times 0,0.4,0.8,1.2
extends SceneTree

const VIEWPORT_SIZE := Vector2i(720, 900)
const BACKGROUND_COLOR := Color(0.11, 0.13, 0.16, 1.0)

var _camera: Camera3D

func _initialize() -> void:
	call_deferred("_run")

func _run() -> void:
	var args: Dictionary = _args(OS.get_cmdline_user_args())
	var glb_path: String = str(args.get("glb", ""))
	var out_dir: String = str(args.get("out-dir", "out/t35_frames"))
	var anim_name: String = str(args.get("anim", ""))
	var times: Array[float] = [0.0, 0.4, 0.8, 1.2]
	if args.has("times"):
		times.clear()
		for token: String in str(args["times"]).split(","):
			times.append(float(token))
	elif args.has("fps"):
		times.clear()
		var fps: float = float(args["fps"])
		var frame_count: int = int(args.get("frames", 0))
		if frame_count <= 0:
			frame_count = int(ceil(float(args.get("length", 1.567)) * fps))
		for i: int in range(frame_count):
			times.append(float(i) / fps)
	var tag: String = str(args.get("tag", "rig"))

	var document: GLTFDocument = GLTFDocument.new()
	var state: GLTFState = GLTFState.new()
	if document.append_from_file(ProjectSettings.globalize_path(glb_path), state) != OK:
		push_error("could not load GLB: " + glb_path)
		quit(1)
		return
	var scene_root: Node3D = document.generate_scene(state) as Node3D
	root.add_child(scene_root)
	await process_frame

	var skeleton: Skeleton3D = _find_skeleton(scene_root)
	var player: AnimationPlayer = _find_player(scene_root)
	if skeleton == null or player == null:
		push_error("missing Skeleton3D or AnimationPlayer")
		quit(1)
		return
	if anim_name == "":
		for lib_name: String in player.get_animation_library_list():
			var lib: AnimationLibrary = player.get_animation_library(lib_name)
			for an: String in lib.get_animation_list():
				anim_name = an
				break
			if anim_name != "":
				break
	if not player.has_animation(anim_name):
		push_error("animation not found: " + anim_name)
		quit(1)
		return
	print("RENDER_ANIM %s bones=%d" % [anim_name, skeleton.get_bone_count()])

	_setup_viewport()
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(out_dir))
	for time_s: float in times:
		player.play(anim_name)
		player.seek(time_s, true)
		player.advance(0.0)
		skeleton.force_update_all_bone_transforms()
		await process_frame
		await process_frame
		_frame_camera(skeleton)
		await process_frame
		await RenderingServer.frame_post_draw
		var image: Image = root.get_texture().get_image()
		if image == null or image.is_empty():
			push_error("empty frame at " + str(time_s))
			continue
		var path: String = out_dir + "/" + tag + "_%05.0fms.png" % (time_s * 1000.0)
		image.save_png(ProjectSettings.globalize_path(path))
		print("RENDER_SAVED " + path)
	print("RENDER_DONE")
	quit(0)

func _setup_viewport() -> void:
	root.size = VIEWPORT_SIZE
	var environment: Environment = Environment.new()
	environment.background_mode = Environment.BG_COLOR
	environment.background_color = BACKGROUND_COLOR
	environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	environment.ambient_light_color = Color(0.6, 0.62, 0.66)
	environment.ambient_light_energy = 1.2
	var world_environment: WorldEnvironment = WorldEnvironment.new()
	world_environment.environment = environment
	root.add_child(world_environment)
	var key: DirectionalLight3D = DirectionalLight3D.new()
	key.rotation_degrees = Vector3(-40, -35, 0)
	key.light_energy = 2.0
	root.add_child(key)
	var fill: DirectionalLight3D = DirectionalLight3D.new()
	fill.rotation_degrees = Vector3(-10, 145, 0)
	fill.light_energy = 0.9
	root.add_child(fill)
	_camera = Camera3D.new()
	_camera.fov = 38.0
	root.add_child(_camera)
	_camera.current = true

func _frame_camera(skeleton: Skeleton3D) -> void:
	var hips: int = skeleton.find_bone("pelvis")
	if hips < 0:
		hips = skeleton.find_bone("Hips")
	var head: int = skeleton.find_bone("Head")
	if head < 0:
		head = skeleton.find_bone("head")
	if hips < 0 or head < 0:
		return
	# Frame from the rest pose so the camera does not jump during the clip.
	var hips_pos: Vector3 = skeleton.global_transform * skeleton.get_bone_global_rest(hips).origin
	var head_pos: Vector3 = skeleton.global_transform * skeleton.get_bone_global_rest(head).origin
	var foot_pos: Vector3 = hips_pos
	for candidate: String in ["ball_l", "foot_l", "ball_r", "foot_r"]:
		var fi: int = skeleton.find_bone(candidate)
		if fi >= 0:
			foot_pos = skeleton.global_transform * skeleton.get_bone_global_rest(fi).origin
			break
	var center: Vector3 = (foot_pos + head_pos) * 0.5
	var height: float = maxf((head_pos.y - foot_pos.y) * 2.0, 0.8)
	_camera.global_position = center + Vector3(0.18, 0.06, 1.0).normalized() * height
	_camera.look_at(center, Vector3.UP)

func _find_skeleton(n: Node) -> Skeleton3D:
	if n is Skeleton3D:
		return n
	for c in n.get_children():
		var r: Skeleton3D = _find_skeleton(c)
		if r != null:
			return r
	return null

func _find_player(n: Node) -> AnimationPlayer:
	if n is AnimationPlayer:
		return n
	for c in n.get_children():
		var r: AnimationPlayer = _find_player(c)
		if r != null:
			return r
	return null

func _args(user_args: PackedStringArray) -> Dictionary:
	var result: Dictionary = {}
	var i: int = 0
	while i < user_args.size():
		var token: String = user_args[i]
		if token.begins_with("--"):
			var key: String = token.substr(2)
			if i + 1 < user_args.size() and not user_args[i + 1].begins_with("--"):
				result[key] = user_args[i + 1]
				i += 1
			else:
				result[key] = true
		i += 1
	return result
