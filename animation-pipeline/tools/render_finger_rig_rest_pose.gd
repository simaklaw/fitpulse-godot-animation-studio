#!/usr/bin/env -S godot --headless --script
## Diagnostic-only stills of a GLB's bind/rest pose. No animations or bone transforms are authored.
extends SceneTree

const VIEW_SIZE := Vector2i(768, 768)

func _initialize() -> void:
	var a := _args(OS.get_cmdline_user_args())
	if not a.has("glb") or not a.has("out-dir"):
		push_error("usage: --glb candidate.glb --out-dir out/rest")
		quit(2)
		return
	await _run(a)

func _run(a: Dictionary) -> void:
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	var load_error := doc.append_from_file(ProjectSettings.globalize_path(str(a["glb"])), state)
	if load_error != OK:
		_fail("GLB load failed: %s" % error_string(load_error))
		return

	var scene := doc.generate_scene(state)
	if scene == null:
		_fail("GLB scene generation failed")
		return

	var vp := SubViewport.new()
	vp.size = VIEW_SIZE
	vp.transparent_bg = true
	vp.own_world_3d = true
	vp.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	get_root().add_child(vp)
	vp.add_child(scene)

	var environment := Environment.new()
	environment.background_mode = Environment.BG_CLEAR_COLOR
	environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	environment.ambient_light_color = Color(0.62, 0.62, 0.62)
	var world := WorldEnvironment.new()
	world.environment = environment
	vp.add_child(world)

	var key_light := DirectionalLight3D.new()
	key_light.rotation_degrees = Vector3(-42.0, -28.0, 0.0)
	key_light.light_energy = 1.7
	vp.add_child(key_light)

	var fill_light := DirectionalLight3D.new()
	fill_light.rotation_degrees = Vector3(-18.0, 145.0, 0.0)
	fill_light.light_energy = 0.55
	vp.add_child(fill_light)

	var camera := Camera3D.new()
	camera.fov = 35.0
	vp.add_child(camera)
	camera.current = true

	var skeleton := _find_skeleton(scene)
	if skeleton == null:
		_fail("no Skeleton3D found in candidate GLB")
		return
	var armature_scale := skeleton.global_transform.basis.get_scale()
	var bone_names: Array[String] = []
	for bone_index in skeleton.get_bone_count():
		bone_names.append(skeleton.get_bone_name(bone_index))

	# Focus coordinates use the character's expected upper-chest region.
	# We only capture the imported GLB rest pose; no keys or procedural motion.
	var out_dir := str(a["out-dir"])
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(out_dir))
	var captures := [
		{"name": "finger_rig_rest_front.png", "camera": Vector3(0.0, 1.30, 1.65), "target": Vector3(0.0, 1.18, 0.0)},
		{"name": "finger_rig_rest_side.png", "camera": Vector3(1.65, 1.30, 0.0), "target": Vector3(0.0, 1.18, 0.0)}
	]
	for capture in captures:
		camera.position = capture["camera"]
		camera.look_at(capture["target"], Vector3.UP)
		await process_frame
		await RenderingServer.frame_post_draw
		var image := vp.get_texture().get_image()
		if image.is_empty():
			_fail("empty rest-pose capture: %s" % capture["name"])
			return
		var path := out_dir.path_join(str(capture["name"]))
		var save_error := image.save_png(ProjectSettings.globalize_path(path))
		if save_error != OK:
			_fail("could not save %s: %s" % [path, error_string(save_error)])
			return

	var report := {
		"task": "T3.2-finger-rig-bind-pose-visual-audit",
		"glb": str(a["glb"]),
		"diagnostic_only": true,
		"animation_tracks_authored": false,
		"bone_count": skeleton.get_bone_count(),
		"armature_world_scale": [armature_scale.x, armature_scale.y, armature_scale.z],
		"finger_bone_count": _count_finger_bones(bone_names),
		"finger_bone_names": bone_names.filter(func(n): return _is_finger_name(n)),
		"outputs": captures.map(func(c): return out_dir.path_join(str(c["name"])))
	}
	var report_path := out_dir.path_join("finger_rig_rest_pose_report.json")
	var file := FileAccess.open(ProjectSettings.globalize_path(report_path), FileAccess.WRITE)
	if file == null:
		_fail("could not write rest-pose report")
		return
	file.store_string(JSON.stringify(report, "\t"))
	file.close()
	print(JSON.stringify(report, "\t"))
	print("FINGER RIG REST-POSE AUDIT OK")
	quit(0)

func _find_skeleton(node: Node) -> Skeleton3D:
	if node is Skeleton3D:
		return node
	for child in node.get_children():
		var found := _find_skeleton(child)
		if found != null:
			return found
	return null

func _is_finger_name(name: String) -> bool:
	var lower := name.to_lower()
	for token in ["thumb", "index", "middle", "ring", "pinky", "little"]:
		if lower.contains(token):
			return true
	return false

func _count_finger_bones(names: Array[String]) -> int:
	var result := 0
	for name in names:
		if _is_finger_name(name):
			result += 1
	return result

func _args(values: PackedStringArray) -> Dictionary:
	var result := {}
	var index := 0
	while index < values.size():
		if values[index].begins_with("--") and index + 1 < values.size():
			result[values[index].substr(2)] = values[index + 1]
			index += 2
		else:
			index += 1
	return result

func _fail(message: String) -> void:
	push_error(message)
	quit(1)
