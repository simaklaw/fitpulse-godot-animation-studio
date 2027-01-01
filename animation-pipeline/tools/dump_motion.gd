extends SceneTree
## Dump per-second pelvis world position + arm elevation proxy for trim decisions.
## Usage: godot --headless --path . -s animation-pipeline/tools/dump_motion.gd -- res://...fbx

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
		_dump_motion(root, path)
		root.queue_free()
	quit(0)

func _skel(n: Node) -> Skeleton3D:
	if n is Skeleton3D:
		return n as Skeleton3D
	for c in n.get_children():
		var r := _skel(c)
		if r != null:
			return r
	return null

func _player(n: Node) -> AnimationPlayer:
	if n is AnimationPlayer:
		return n as AnimationPlayer
	for c in n.get_children():
		var r := _player(c)
		if r != null:
			return r
	return null

func _dump_motion(root: Node, path: String) -> void:
	var s := _skel(root)
	var p := _player(root)
	if s == null or p == null:
		print("FAIL_NO_SKEL ", path)
		return
	# pelvis: first bone whose name contains Hips/pelvis
	var hips := -1
	var lw := -1
	var rw := -1
	for i in s.get_bone_count():
		var bn := str(s.get_bone_name(i)).to_lower()
		if hips < 0 and (bn.contains("hips") or bn.contains("pelvis")):
			hips = i
		if bn.contains("leftwrist") or bn.contains("hand_l") or bn.contains("wrist_l"):
			lw = i
		if bn.contains("rightwrist") or bn.contains("hand_r") or bn.contains("wrist_r"):
			rw = i
	print("FILE ", path, " hips_bone=", s.get_bone_name(hips) if hips >= 0 else "?")
	for ln in p.get_animation_library_list():
		var lib := p.get_animation_library(ln)
		for an in lib.get_animation_list():
			var a := lib.get_animation(an)
			if a.track_get_key_count(0) == 0 and a.length < 0.01:
				continue
			print(" ANIM ", an, " len=", a.length)
			var steps: int = maxi(2, int(ceil(a.length)))
			var prev := Vector3.ZERO
			for k in steps + 1:
				var t: float = minf(a.length, float(k))
				p.play(an)
				p.seek(t, true)
				await process_frame
				var hp := Vector3.ZERO
				if hips >= 0:
					hp = s.global_transform * s.get_bone_global_pose(hips).origin
				var step_d: float = hp.distance_to(prev) if k > 0 else 0.0
				prev = hp
				var lwy := -999.0
				var rwy := -999.0
				if lw >= 0:
					lwy = (s.global_transform * s.get_bone_global_pose(lw).origin).y
				if rw >= 0:
					rwy = (s.global_transform * s.get_bone_global_pose(rw).origin).y
				print("  T %6.2f hips=(%.2f,%.2f,%.2f) step=%.3f wristY=(%.2f,%.2f)" % [t, hp.x, hp.y, hp.z, step_d, lwy, rwy])
