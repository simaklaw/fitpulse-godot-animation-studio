#!/usr/bin/env -S godot --headless --script
## Renders the T3.4 rebaked character (and the source reference) from the same camera.
##
## Usage:
##   xvfb-run -a godot --path . --display-driver x11 --rendering-method gl_compatibility \
##     --script animation-pipeline/tools/t34_render_rebaked.gd -- \
##     --glb out/meshy_v2_on_animstack_rig.glb --source "res://assets sport/....scn" \
##     --out-dir out/t34_frames --times 0,0.4,0.8,1.2
extends SceneTree

const SOURCE_ANIMATION := "Unreal Take"
const VIEWPORT_SIZE := Vector2i(720, 720)
const CAMERA_FOV_DEG := 40.0
const BACKGROUND_COLOR := Color(0.12, 0.14, 0.17, 1.0)

var _camera: Camera3D
var _out_dir: String = "out/t34_frames"
var _target_root: Node3D
var _source_root: Node3D
var _target_skeleton: Skeleton3D
var _source_skeleton: Skeleton3D
var _target_player: AnimationPlayer
var _source_player: AnimationPlayer
var _records: Array = []

func _initialize() -> void:
	call_deferred("_run")

func _run() -> void:
	var args: Dictionary = _args(OS.get_cmdline_user_args())
	_out_dir = str(args.get("out-dir", _out_dir))
	var glb_path: String = str(args.get("glb", "out/meshy_v2_on_animstack_rig.glb"))
	var source_path: String = str(args.get("source", "res://assets sport/AS_Calisthenics_001_Squats.FBX-15535a030ec924b9640a07499c98abc9.scn"))
	var times: Array[float] = [0.0, 0.4, 0.8, 1.2]
	if args.has("times"):
		times.clear()
		for token: String in str(args["times"]).split(","):
			times.append(float(token))

	var document: GLTFDocument = GLTFDocument.new()
	var state: GLTFState = GLTFState.new()
	if document.append_from_file(ProjectSettings.globalize_path(glb_path), state) != OK:
		push_error("could not load rebaked GLB: " + glb_path)
		quit(1)
		return
	_target_root = document.generate_scene(state) as Node3D
	root.add_child(_target_root)

	var source_scene: PackedScene = load(source_path) as PackedScene
	if source_scene == null:
		push_error("could not load source scene")
		quit(1)
		return
	_source_root = source_scene.instantiate() as Node3D
	root.add_child(_source_root)
	await process_frame

	_target_skeleton = _find_skeleton(_target_root)
	_source_skeleton = _find_skeleton(_source_root)
	_target_player = _find_player(_target_root)
	_source_player = _find_player(_source_root)
	if _target_skeleton == null or _source_skeleton == null or _target_player == null or _source_player == null:
		push_error("missing skeleton or animation player")
		quit(1)
		return
	if not _target_player.has_animation(SOURCE_ANIMATION):
		push_error("rebaked GLB does not carry the source clip")
		quit(1)
		return

	_setup_viewport()
	for time_s: float in times:
		_set_visible(_source_root, false)
		_set_visible(_target_root, true)
		var target_path: String = await _capture(_target_root, _target_player, _target_skeleton, time_s, "target_%05.0fms.png" % (time_s * 1000.0))
		_set_visible(_target_root, false)
		_set_visible(_source_root, true)
		var source_path_out: String = await _capture(_source_root, _source_player, _source_skeleton, time_s, "source_%05.0fms.png" % (time_s * 1000.0))
		_records.append({"time_s": time_s, "target": target_path, "source": source_path_out})
	print("T34_RENDER_DONE frames=%d dir=%s" % [_records.size(), _out_dir])
	quit(0)

func _setup_viewport() -> void:
	root.size = VIEWPORT_SIZE
	var environment: Environment = Environment.new()
	environment.background_mode = Environment.BG_COLOR
	environment.background_color = BACKGROUND_COLOR
	environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	environment.ambient_light_color = Color(0.6, 0.6, 0.6)
	var world_environment: WorldEnvironment = WorldEnvironment.new()
	world_environment.environment = environment
	root.add_child(world_environment)
	var sun: DirectionalLight3D = DirectionalLight3D.new()
	sun.rotation_degrees = Vector3(-45, -30, 0)
	sun.light_energy = 1.5
	root.add_child(sun)
	_camera = Camera3D.new()
	_camera.fov = CAMERA_FOV_DEG
	root.add_child(_camera)
	_camera.current = true

func _capture(scene_root: Node3D, player: AnimationPlayer, skeleton: Skeleton3D, time_s: float, file_name: String) -> String:
	if not player.has_animation(SOURCE_ANIMATION):
		return ""
	player.play(SOURCE_ANIMATION)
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
		return ""
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(_out_dir))
	var path: String = _out_dir + "/" + file_name
	image.save_png(ProjectSettings.globalize_path(path))
	return path

func _frame_camera(skeleton: Skeleton3D) -> void:
	var hips: int = skeleton.find_bone("pelvis")
	var head: int = skeleton.find_bone("head")
	if hips < 0:
		hips = skeleton.find_bone("Hips")
		head = skeleton.find_bone("Head")
	if hips < 0 or head < 0:
		return
	var hips_position: Vector3 = skeleton.global_transform * skeleton.get_bone_global_pose(hips).origin
	var head_position: Vector3 = skeleton.global_transform * skeleton.get_bone_global_pose(head).origin
	var center: Vector3 = hips_position.lerp(head_position, 0.5)
	var height: float = maxf(hips_position.distance_to(head_position) * 1.9, 0.5)
	var distance: float = height * 2.1
	_camera.global_position = center + Vector3(0.0, 0.15, 1.0).normalized() * distance
	_camera.look_at(center, Vector3.UP)

func _set_visible(scene_root: Node3D, visible: bool) -> void:
	for child: Node in scene_root.get_children():
		if child is Node3D:
			(child as Node3D).visible = visible
		_set_visible_recursive(scene_root, visible)

func _set_visible_recursive(node: Node, visible: bool) -> void:
	for child: Node in node.get_children():
		if child is Node3D:
			(child as Node3D).visible = visible
		_set_visible_recursive(child, visible)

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
