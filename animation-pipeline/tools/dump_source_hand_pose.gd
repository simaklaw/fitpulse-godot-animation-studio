#!/usr/bin/env -S godot --headless --script
## Read-only dump of source mocap hand/finger bone poses at given times.
extends SceneTree

func _initialize() -> void:
	var args := _args(OS.get_cmdline_user_args())
	var scene := load(str(args["source"])) as PackedScene
	var root := scene.instantiate()
	get_root().add_child(root)
	var skeleton := _find_skeleton(root)
	var player := _find_player(root)
	var key := _find_animation_key(player, str(args.get("anim", "Unreal Take")))
	var time_s := float(args.get("time", "0.0"))
	player.play(key)
	player.seek(time_s, true)
	player.pause()
	skeleton.force_update_all_bone_transforms()
	print("BONES ", skeleton.get_bone_count())
	for i in skeleton.get_bone_count():
		var name := skeleton.get_bone_name(i)
		var pose := skeleton.get_bone_global_pose(i)
		var parent := skeleton.get_bone_name(skeleton.get_bone_parent(i)) if skeleton.get_bone_parent(i) >= 0 else "-"
		print("%s parent=%s origin=%s basis_x=%s basis_y=%s basis_z=%s" % [name, parent, _v(pose.origin), _v(pose.basis.x), _v(pose.basis.y), _v(pose.basis.z)])
	quit(0)

func _v(v: Vector3) -> String:
	return "(%.4f,%.4f,%.4f)" % [v.x, v.y, v.z]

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

func _find_animation_key(player: AnimationPlayer, wanted: String) -> String:
	for library_name in player.get_animation_library_list():
		var library := player.get_animation_library(library_name)
		for animation_name in library.get_animation_list():
			if str(animation_name).to_lower() == wanted.to_lower():
				return str(animation_name) if str(library_name) == "" else str(library_name) + "/" + str(animation_name)
	return ""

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
