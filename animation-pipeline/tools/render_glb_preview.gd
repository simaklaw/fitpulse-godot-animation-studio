#!/usr/bin/env -S godot --headless --script
## Generic preview renderer for arbitrary GLB files (no skeleton required).
## Usage:
##   xvfb-run -a godot --path . --display-driver x11 --rendering-method gl_compatibility \
##     --script animation-pipeline/tools/render_glb_preview.gd -- \
##     --glb path/to.glb --out-dir out/preview --tag name
extends SceneTree

const VIEWPORT_SIZE := Vector2i(760, 900)
const BACKGROUND_COLOR := Color(0.13, 0.15, 0.18, 1.0)

var _camera: Camera3D

func _initialize() -> void:
	call_deferred("_run")

func _run() -> void:
	var args: Dictionary = _args(OS.get_cmdline_user_args())
	var glb_path: String = str(args.get("glb", ""))
	var out_dir: String = str(args.get("out-dir", "out/preview"))
	var tag: String = str(args.get("tag", "preview"))
	if glb_path == "":
		push_error("missing --glb")
		quit(1)
		return

	var document: GLTFDocument = GLTFDocument.new()
	var state: GLTFState = GLTFState.new()
	if document.append_from_file(ProjectSettings.globalize_path(glb_path), state) != OK:
		push_error("could not load GLB: " + glb_path)
		quit(1)
		return
	var scene_root: Node3D = document.generate_scene(state) as Node3D
	root.add_child(scene_root)
	await process_frame

	var meshes: Array[MeshInstance3D] = []
	_collect_meshes(scene_root, meshes)
	if meshes.is_empty():
		push_error("no mesh instances in GLB")
		quit(1)
		return

	var aabb: AABB = AABB()
	var first: bool = true
	for m: MeshInstance3D in meshes:
		var box: AABB = m.global_transform * m.mesh.get_aabb()
		if first:
			aabb = box
			first = false
		else:
			aabb = aabb.merge(box)
	print("PREVIEW bbox min=%s max=%s size=%s" % [aabb.position, aabb.end, aabb.size])

	_setup_viewport()
	var center: Vector3 = aabb.get_center()
	var radius: float = maxf(aabb.size.length() * 0.5, 0.5)

	# front view (camera on +Z)
	await _shot(center, radius, Vector3(0, 0, 1), out_dir + "/" + tag + "_front.png")
	# side view (camera on +X)
	await _shot(center, radius, Vector3(1, 0, 0), out_dir + "/" + tag + "_side.png")
	# 3/4 view
	await _shot(center, radius, Vector3(0.75, 0.25, 1).normalized(), out_dir + "/" + tag + "_three_quarter.png")
	print("PREVIEW_DONE tag=" + tag)
	quit(0)

func _setup_viewport() -> void:
	root.size = VIEWPORT_SIZE
	var environment: Environment = Environment.new()
	environment.background_mode = Environment.BG_COLOR
	environment.background_color = BACKGROUND_COLOR
	environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	environment.ambient_light_color = Color(0.55, 0.57, 0.6)
	environment.ambient_light_energy = 1.1
	var world_environment: WorldEnvironment = WorldEnvironment.new()
	world_environment.environment = environment
	root.add_child(world_environment)
	var key: DirectionalLight3D = DirectionalLight3D.new()
	key.rotation_degrees = Vector3(-35, -40, 0)
	key.light_energy = 2.2
	root.add_child(key)
	var fill: DirectionalLight3D = DirectionalLight3D.new()
	fill.rotation_degrees = Vector3(-15, 140, 0)
	fill.light_energy = 1.0
	root.add_child(fill)
	_camera = Camera3D.new()
	_camera.fov = 35.0
	root.add_child(_camera)
	_camera.current = true

func _shot(center: Vector3, radius: float, direction: Vector3, path: String) -> void:
	_camera.global_position = center + direction * (radius * 3.2)
	_camera.look_at(center, Vector3.UP)
	await process_frame
	await RenderingServer.frame_post_draw
	var image: Image = root.get_texture().get_image()
	if image == null or image.is_empty():
		push_error("empty image for " + path)
		return
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(path.get_base_dir()))
	image.save_png(ProjectSettings.globalize_path(path))
	print("PREVIEW_SAVED " + path)

func _collect_meshes(node: Node, out: Array[MeshInstance3D]) -> void:
	if node is MeshInstance3D:
		out.append(node as MeshInstance3D)
	for c: Node in node.get_children():
		_collect_meshes(c, out)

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
