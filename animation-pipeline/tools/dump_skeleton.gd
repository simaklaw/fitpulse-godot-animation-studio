extends SceneTree

func _initialize() -> void:
	var args := OS.get_cmdline_user_args()
	for path in args:
		var packed: PackedScene = load(path) as PackedScene
		if packed == null:
			print("FAIL_LOAD ", path)
			continue
		var root: Node = packed.instantiate()
		get_root().add_child(root)
		await process_frame
		print("FILE ", path)
		_dump(root)
		root.queue_free()
	quit(0)

func _dump(n: Node) -> void:
	if n is Skeleton3D:
		var s := n as Skeleton3D
		print(" SKELETON ", n.name, " bones=", s.get_bone_count())
		for i in s.get_bone_count():
			print("  BONE ", i, " ", s.get_bone_name(i), " parent=", s.get_bone_parent(i))
	if n is AnimationPlayer:
		var p := n as AnimationPlayer
		for ln in p.get_animation_library_list():
			var lib := p.get_animation_library(ln)
			for an in lib.get_animation_list():
				var a := lib.get_animation(an)
				print(" ANIM ", an, " len=", a.length, " tracks=", a.get_track_count())
				for i in a.get_track_count():
					var tp := a.track_get_path(i)
					var tname := "?"
					match a.track_get_type(i):
						Animation.TYPE_POSITION_3D:
							tname = "POS"
						Animation.TYPE_ROTATION_3D:
							tname = "ROT"
						Animation.TYPE_SCALE_3D:
							tname = "SCL"
					print("   TRK ", i, " ", tname, " path=", tp, " keys=", a.track_get_key_count(i))
	for c in n.get_children():
		_dump(c)
