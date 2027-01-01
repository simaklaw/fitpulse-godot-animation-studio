extends SceneTree
## FK dump: per-second world pelvis pos + wrist heights computed from animation
## tracks directly (same FK as retarget script). For trim decisions.
## Usage: godot --headless --path . -s animation-pipeline/tools/dump_motion_fk.gd -- res://...fbx [clipfilter]

func _initialize() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() < 1:
		push_error("need fbx path")
		quit(2)
		return
	await _run(str(args[0]), args[1] if args.size() > 1 else "")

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

func _order(s: Skeleton3D) -> Array:
	var out: Array = []
	var vis: Dictionary = {}
	var queue: Array = []
	for i in s.get_bone_count():
		if s.get_bone_parent(i) < 0:
			queue.append(i)
	while not queue.is_empty():
		var cur: int = queue.pop_front()
		if vis.has(cur):
			continue
		vis[cur] = true
		out.append(cur)
		for i in s.get_bone_count():
			if s.get_bone_parent(i) == cur:
				queue.append(i)
	if out.size() < s.get_bone_count():
		for i in s.get_bone_count():
			if not vis.has(i):
				out.append(i)
	return out

func _run(path: String, filt: String) -> void:
	var packed: PackedScene = load(path) as PackedScene
	if packed == null:
		push_error("load failed " + path)
		quit(1)
		return
	var src: Node = packed.instantiate()
	get_root().add_child(src)
	await process_frame
	var sk := _skel(src)
	var pl := _player(src)
	if sk == null or pl == null:
		push_error("no skel/player")
		quit(1)
		return
	var hips := -1
	var lw := -1
	var rw := -1
	var head := -1
	for i in sk.get_bone_count():
		var bn := str(sk.get_bone_name(i)).to_lower()
		if hips < 0 and (bn.contains("hips") or bn.contains("pelvis")):
			hips = i
		if bn == "head" or bn.ends_with("head"):
			head = i
		if (bn.contains("wrist") or bn.contains("hand")) and bn.contains("left"):
			lw = i
		if (bn.contains("wrist") or bn.contains("hand")) and bn.contains("right"):
			rw = i
	print("FILE ", path, " hips=", sk.get_bone_name(hips), " lw=", lw, " rw=", rw, " head=", head)
	for ln in pl.get_animation_library_list():
		var lib := pl.get_animation_library(ln)
		for an in lib.get_animation_list():
			if filt != "" and not str(an).to_lower().contains(filt.to_lower()):
				continue
			var anim := lib.get_animation(an)
			var rot_t: Dictionary = {}
			var pos_t: Dictionary = {}
			var scl_t: Dictionary = {}
			for i in anim.get_track_count():
				var p := anim.track_get_path(i)
				if p.get_subname_count() < 1:
					continue
				var bn := String(p.get_subname(0))
				match anim.track_get_type(i):
					Animation.TYPE_ROTATION_3D:
						rot_t[bn] = i
					Animation.TYPE_POSITION_3D:
						pos_t[bn] = i
					Animation.TYPE_SCALE_3D:
						scl_t[bn] = i
			var order := _order(sk)
			print(" ANIM ", an, " len=", anim.length)
			var steps: int = maxi(2, int(ceil(anim.length)))
			var prev := Vector3.ZERO
			for k in steps + 1:
				var t: float = minf(anim.length, float(k))
				var g: Array[Transform3D] = []
				g.resize(sk.get_bone_count())
				for i in order:
					var bn2 := sk.get_bone_name(i)
					var r := sk.get_bone_rest(i)
					var rq: Quaternion = anim.rotation_track_interpolate(rot_t[bn2], t) if rot_t.has(bn2) else r.basis.get_rotation_quaternion()
					var pv: Vector3 = anim.position_track_interpolate(pos_t[bn2], t) if pos_t.has(bn2) else r.origin
					var sv: Vector3 = anim.scale_track_interpolate(scl_t[bn2], t) if scl_t.has(bn2) else r.basis.get_scale()
					var loc := Transform3D(Basis(rq) * Basis.from_scale(sv), pv)
					var par := sk.get_bone_parent(i)
					g[i] = loc if par < 0 else g[par] * loc
				var hp: Vector3 = sk.global_transform * g[hips].origin
				var step_d: float = hp.distance_to(prev) if k > 0 else 0.0
				prev = hp
				var lwy := -999.0
				var rwy := -999.0
				var hy := -999.0
				if lw >= 0:
					lwy = (sk.global_transform * g[lw].origin).y
				if rw >= 0:
					rw_y(g, sk, rw)
					rwy = (sk.global_transform * g[rw].origin).y
				if head >= 0:
					hy = (sk.global_transform * g[head].origin).y
				print("  T %6.2f hipsY=%.3f x=%.2f z=%.2f step=%.3f wristY=(%.2f,%.2f) headY=%.2f" % [t, hp.y, hp.x, hp.z, step_d, lwy, rwy, hy])
	quit(0)

func rw_y(g: Array, sk: Skeleton3D, idx: int) -> void:
	pass
