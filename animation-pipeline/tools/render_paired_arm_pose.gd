#!/usr/bin/env -S godot --headless --script
## Diagnostic-only paired source/target pose renders at timestamps from arm_pose_audit.json.
## Does not change animation data, retarget logic, Skin binds, or exported GLB.
extends SceneTree

const VIEWPORT_SIZE := Vector2i(512, 768)
const CAMERA_FOV_DEG := 40.0
const CAMERA_DISTANCE_IN_TORSO_HEIGHTS := 4.5
const BACKGROUND_COLOR := Color(0.12, 0.14, 0.17, 1.0)

func _initialize() -> void:
	await _run(_args(OS.get_cmdline_user_args()))

func _run(args: Dictionary) -> void:
	for key in ["source", "source-anim", "target", "target-anim", "audit", "out-dir"]:
		if not args.has(key):
			push_error("missing --%s" % key)
			quit(2)
			return

	var audit_path := _absolute_path(str(args["audit"]))
	var audit_text := FileAccess.get_file_as_string(audit_path)
	var audit_value = JSON.parse_string(audit_text)
	if typeof(audit_value) != TYPE_DICTIONARY or not audit_value.has("samples"):
		push_error("invalid paired audit JSON: %s" % audit_path)
		quit(2)
		return
	var samples: Array = audit_value["samples"]
	if samples.is_empty():
		push_error("paired audit contains no samples")
		quit(2)
		return

	var source_scene := load(str(args["source"])) as PackedScene
	if source_scene == null:
		push_error("could not load source PackedScene: %s" % args["source"])
		quit(1)
		return
	var source_root := source_scene.instantiate()

	var target_document := GLTFDocument.new()
	var target_state := GLTFState.new()
	var target_path := _absolute_path(str(args["target"]))
	if target_document.append_from_file(target_path, target_state) != OK:
		push_error("could not load target GLB: %s" % target_path)
		quit(1)
		return
	var target_root := target_document.generate_scene(target_state)

	var viewport := _make_viewport()
	get_root().add_child(viewport)
	viewport.add_child(source_root)
	viewport.add_child(target_root)
	_add_lighting(viewport)
	var camera := _add_camera(viewport)
	_set_render_visible(target_root, false)
	await process_frame

	var source_skeleton := _find_skeleton(source_root)
	var target_skeleton := _find_skeleton(target_root)
	var source_player := _find_player(source_root)
	var target_player := _find_player(target_root)
	if source_skeleton == null or target_skeleton == null or source_player == null or target_player == null:
		push_error("source/target scene is missing Skeleton3D or AnimationPlayer")
		quit(1)
		return

	var source_key := _find_animation_key(source_player, str(args["source-anim"]))
	var target_key := _find_animation_key(target_player, str(args["target-anim"]))
	if source_key == "" or target_key == "":
		push_error("requested animation not found: source='%s', target='%s'" % [source_key, target_key])
		quit(1)
		return
	var source_animation := source_player.get_animation(source_key)
	var target_animation := target_player.get_animation(target_key)
	var source_torso := source_skeleton.find_bone("spine_03")
	var source_hips := source_skeleton.find_bone("pelvis")
	var source_head := source_skeleton.find_bone("head")
	var target_torso := target_skeleton.find_bone("Spine")
	var target_hips := target_skeleton.find_bone("Hips")
	var target_head := target_skeleton.find_bone("Head")
	if source_torso < 0 or source_hips < 0 or source_head < 0 or target_torso < 0 or target_hips < 0 or target_head < 0:
		push_error("required torso/hips/head bones were not found")
		quit(1)
		return

	var max_time := 0.0
	for sample in samples:
		if typeof(sample) != TYPE_DICTIONARY or not sample.has("time_s"):
			push_error("audit sample has no time_s")
			quit(1)
			return
		max_time = maxf(max_time, float(sample["time_s"]))
	if max_time > source_animation.length + 0.0001 or max_time > target_animation.length + 0.0001:
		push_error("audit sample %.6fs exceeds animation duration (source %.6fs, target %.6fs)" % [max_time, source_animation.length, target_animation.length])
		quit(1)
		return

	var source_base_height := _torso_height(source_skeleton, source_hips, source_head)
	var target_base_height := _torso_height(target_skeleton, target_hips, target_head)
	if source_base_height <= 0.0001 or target_base_height <= 0.0001:
		push_error("could not determine positive torso height for camera framing")
		quit(1)
		return
	var source_camera_distance := source_base_height * CAMERA_DISTANCE_IN_TORSO_HEIGHTS
	var target_camera_distance := target_base_height * CAMERA_DISTANCE_IN_TORSO_HEIGHTS

	var output_dir := _absolute_path(str(args["out-dir"]))
	DirAccess.make_dir_recursive_absolute(output_dir)
	var records: Array = []
	for sample_index in samples.size():
		var sample: Dictionary = samples[sample_index]
		var time_s := float(sample["time_s"])
		_seek(source_player, source_key, time_s, source_skeleton)
		_seek(target_player, target_key, time_s, target_skeleton)
		var source_front: Image = await _capture(viewport, camera, source_root, target_root, source_skeleton, source_hips, source_head, Vector3(0, 0, 1), source_camera_distance)
		var target_front: Image = await _capture(viewport, camera, target_root, source_root, target_skeleton, target_hips, target_head, Vector3(0, 0, 1), target_camera_distance)
		var front_file := _save_pair(source_front, target_front, output_dir, sample_index, time_s, "front")
		if front_file == "":
			quit(1)
			return

		var source_side: Image = await _capture(viewport, camera, source_root, target_root, source_skeleton, source_hips, source_head, Vector3(1, 0, 0), source_camera_distance)
		var target_side: Image = await _capture(viewport, camera, target_root, source_root, target_skeleton, target_hips, target_head, Vector3(1, 0, 0), target_camera_distance)
		var side_file := _save_pair(source_side, target_side, output_dir, sample_index, time_s, "side")
		if side_file == "":
			quit(1)
			return
		records.append({"index": sample_index, "landmark": str(sample.get("landmark", "sample")), "time_s": time_s, "front_pair": front_file, "side_pair": side_file})

	var manifest := {
		"diagnostic_only": true,
		"motion_modified": false,
		"retarget_logic_modified": false,
		"layout": "source left, target right; same timestamp and camera projection; each camera distance normalized to its own start torso height",
		"source_animation": source_key,
		"target_animation": target_key,
		"source_torso_height_at_start_m": source_base_height,
		"target_torso_height_at_start_m": target_base_height,
		"camera_fov_degrees": CAMERA_FOV_DEG,
		"camera_distance_in_torso_heights": CAMERA_DISTANCE_IN_TORSO_HEIGHTS,
		"samples": records
	}
	var manifest_file := FileAccess.open(output_dir.path_join("paired_render_manifest.json"), FileAccess.WRITE)
	if manifest_file == null:
		push_error("could not write paired render manifest")
		quit(1)
		return
	manifest_file.store_string(JSON.stringify(manifest, "\t") + "\n")
	manifest_file.close()
	print("PAIRED RENDER OK: %d timestamps; source left, target right" % records.size())
	quit(0)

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
	environment.ambient_light_color = Color(0.6, 0.6, 0.6)
	var world_environment := WorldEnvironment.new()
	world_environment.environment = environment
	viewport.add_child(world_environment)
	var sun := DirectionalLight3D.new()
	sun.rotation_degrees = Vector3(-45, -30, 0)
	sun.light_energy = 1.5
	viewport.add_child(sun)

func _add_camera(viewport: SubViewport) -> Camera3D:
	var camera := Camera3D.new()
	camera.fov = CAMERA_FOV_DEG
	viewport.add_child(camera)
	camera.current = true
	return camera

func _capture(viewport: SubViewport, camera: Camera3D, visible_root: Node, hidden_root: Node, skeleton: Skeleton3D, hips_index: int, head_index: int, direction: Vector3, distance: float) -> Image:
	_set_render_visible(hidden_root, false)
	_set_render_visible(visible_root, true)
	_update_camera(camera, skeleton, hips_index, head_index, direction, distance)
	await process_frame
	await RenderingServer.frame_post_draw
	return viewport.get_texture().get_image()

func _set_render_visible(node: Node, is_visible: bool) -> void:
	if node is VisualInstance3D:
		node.visible = is_visible
	for child in node.get_children():
		_set_render_visible(child, is_visible)

func _update_camera(camera: Camera3D, skeleton: Skeleton3D, hips_index: int, head_index: int, direction: Vector3, distance: float) -> void:
	var hips_position: Vector3 = skeleton.global_transform * skeleton.get_bone_global_pose(hips_index).origin
	var head_position: Vector3 = skeleton.global_transform * skeleton.get_bone_global_pose(head_index).origin
	var center := hips_position.lerp(head_position, 0.5)
	camera.global_position = center + direction.normalized() * distance
	camera.look_at(center, Vector3.UP)

func _torso_height(skeleton: Skeleton3D, hips_index: int, head_index: int) -> float:
	var hips_position: Vector3 = skeleton.global_transform * skeleton.get_bone_global_pose(hips_index).origin
	var head_position: Vector3 = skeleton.global_transform * skeleton.get_bone_global_pose(head_index).origin
	return hips_position.distance_to(head_position)

func _seek(player: AnimationPlayer, key: String, time_s: float, skeleton: Skeleton3D) -> void:
	player.play(key)
	player.seek(time_s, true)
	player.pause()
	skeleton.force_update_all_bone_transforms()

func _save_pair(source_image: Image, target_image: Image, output_dir: String, index: int, time_s: float, view_name: String) -> String:
	if source_image.is_empty() or target_image.is_empty():
		push_error("empty source or target viewport at %.4fs (%s)" % [time_s, view_name])
		return ""
	if _foreground_samples(source_image) < 16 or _foreground_samples(target_image) < 16:
		push_error("empty source or target render at %.4fs (%s)" % [time_s, view_name])
		return ""
	var pair := Image.create(VIEWPORT_SIZE.x * 2, VIEWPORT_SIZE.y, false, Image.FORMAT_RGBA8)
	pair.fill(BACKGROUND_COLOR)
	var rect := Rect2i(Vector2i.ZERO, VIEWPORT_SIZE)
	pair.blit_rect(source_image, rect, Vector2i.ZERO)
	pair.blit_rect(target_image, rect, Vector2i(VIEWPORT_SIZE.x, 0))
	var label := "%02d_t%.4f_source-left_target-right_%s.png" % [index, time_s, _safe_name(view_name)]
	var absolute_output := output_dir.path_join(label)
	if pair.save_png(absolute_output) != OK:
		push_error("could not save paired render: %s" % absolute_output)
		return ""
	print("PAIRED RENDER FRAME %s" % label)
	return label

func _foreground_samples(image: Image) -> int:
	var count := 0
	for y in range(0, image.get_height(), 2):
		for x in range(0, image.get_width(), 2):
			var pixel := image.get_pixel(x, y)
			var difference := absf(pixel.r - BACKGROUND_COLOR.r) + absf(pixel.g - BACKGROUND_COLOR.g) + absf(pixel.b - BACKGROUND_COLOR.b)
			if difference > 0.08:
				count += 1
	return count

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

func _safe_name(value: String) -> String:
	var result := value.strip_edges().replace(" ", "_").replace("/", "_").replace(":", "_")
	return result.to_lower()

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
