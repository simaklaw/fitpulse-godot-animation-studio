extends SceneTree
## T7.2 — Retarget Mocapsportall FBX -> Meshy (Godot headless).
## Fixes retarget_meshy.gd unit bug: source FBX may be Z-up (UE5: pelvis height on Z)
## or Y-up (Mixamo/Rokoko); Meshy locals are cm under Armature scale 0.01.
## Method: quaternion-delta in global-rest space (as T3.1) + Hips translation scaled by
## world-height ratio computed from global rest pelvis heights (axis-agnostic: use bone's
## up-axis height = dominant vertical component via global_transform applied to rest origin,
## then mapped through Skeleton3D global basis). Gates identical to retarget_meshy.gd.
## Usage:
##   godot --headless --path . --script animation-pipeline/tools/retarget_mocapsportall_godot.gd --
##     --pack "res://source/.../X.fbx" --anim-name clip --target "characters/meshy/meshy_rigged.glb"
##     --map animation-pipeline/reports/bone_maps/meshy_map_ue5.json
##     --out out/x.glb --report out/x.json [--loop-seconds 2.0]

const FPS := 30.0

func _initialize() -> void:
	var a := _args(OS.get_cmdline_user_args())
	for k in ["pack", "target", "map", "out", "report"]:
		if not a.has(k):
			push_error("missing --%s" % k)
			quit(2)
			return
	await _run(a)

func _args(argv: PackedStringArray) -> Dictionary:
	var d: Dictionary = {}
	var i := 0
	while i < argv.size():
		var t := str(argv[i])
		if t.begins_with("--") and i + 1 < argv.size():
			d[t.trim_prefix("--")] = str(argv[i + 1])
			i += 2
		else:
			i += 1
	return d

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

func _fail(rep: Dictionary, report_path: String, msg: String) -> void:
	rep["verdict"] = "FAIL"
	rep["error"] = msg
	push_error(msg)
	_write(rep, report_path)
	quit(1)

func _write(rep: Dictionary, path: String) -> void:
	var dir := ProjectSettings.globalize_path(str(path).get_base_dir())
	DirAccess.make_dir_recursive_absolute(dir)
	var f := FileAccess.open(path, FileAccess.WRITE)
	if f != null:
		f.store_string(JSON.stringify(rep, "\t"))
		f.close()

func _run(a: Dictionary) -> void:
	var rep: Dictionary = {"task": "T7.2", "pack": a["pack"], "target": a["target"]}
	var loop_s: float = float(a.get("loop-seconds", "0"))
	var packed: PackedScene = load(a["pack"]) as PackedScene
	if packed == null:
		_fail(rep, a["report"], "load pack failed")
		return
	var src: Node = packed.instantiate()
	get_root().add_child(src)
	var sk_s := _skel(src)
	var pl_s := _player(src)
	if sk_s == null or pl_s == null:
		_fail(rep, a["report"], "no skeleton/player in pack")
		return
	var filter := str(a.get("anim-name", "")).to_lower()
	var anim: Animation = null
	var aname := ""
	var cand: Array = []
	for ln in pl_s.get_animation_library_list():
		var lib := pl_s.get_animation_library(ln)
		for an in lib.get_animation_list():
			cand.append("%s/%s" % [ln, an])
			if filter == "" or str(an).to_lower().contains(filter):
				if anim != null:
					rep["available"] = cand
					_fail(rep, a["report"], "ambiguous clip")
					return
				anim = lib.get_animation(an)
				aname = str(an)
	if anim == null:
		rep["available"] = cand
		_fail(rep, a["report"], "clip not found")
		return
	rep["clip"] = {"name": aname, "length_s": anim.length}
	print("CLIP %s len=%.3f" % [aname, anim.length])
	var doc := GLTFDocument.new()
	var st := GLTFState.new()
	if doc.append_from_file(ProjectSettings.globalize_path(a["target"]), st) != OK:
		_fail(rep, a["report"], "GLTF load target failed")
		return
	var dst: Node = doc.generate_scene(st)
	get_root().add_child(dst)
	var sk_d := _skel(dst)
	var pl_d := _player(dst)
	if sk_d == null or pl_d == null:
		_fail(rep, a["report"], "no skeleton/player in target")
		return
	await process_frame
	if not sk_s.is_inside_tree() or not sk_d.is_inside_tree():
		_fail(rep, a["report"], "skeleton not in tree")
		return
	var mapdoc: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(a["map"]))
	var pairs: Array = []
	var missing: Array = []
	for e in mapdoc["bone_map"]:
		if e["ue"] == null:
			continue
		var si := sk_s.find_bone(str(e["ue"]))
		var di := sk_d.find_bone(str(e["meshy"]))
		if si < 0 or di < 0:
			missing.append(e)
		else:
			pairs.append({"si": si, "di": di, "name": str(e["meshy"]), "src": str(e["ue"])})
	rep["mapped"] = pairs.size()
	rep["missing"] = missing
	# pelvis indices from pairs (Hips)
	var hs := -1
	var hd := -1
	for pr in pairs:
		if pr["name"] == "Hips":
			hs = pr["si"]
			hd = pr["di"]
	if hs < 0 or hd < 0:
		_fail(rep, a["report"], "pelvis/Hips missing")
		return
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
	var sr: Array[Transform3D] = []
	var dr: Array[Transform3D] = []
	for i in sk_s.get_bone_count():
		sr.append(sk_s.get_bone_global_rest(i))
	for i in sk_d.get_bone_count():
		dr.append(sk_d.get_bone_global_rest(i))
	var order := _order(sk_s)
	# World heights (Godot Y-up after import): apply skeleton global transform.
	var src_world_y: float = (sk_s.global_transform * sr[hs].origin).y
	var dst_world_y: float = (sk_d.global_transform * dr[hd].origin).y
	var src_ws: float = sk_s.global_transform.basis.get_scale().length()
	var dst_ws: float = sk_d.global_transform.basis.get_scale().length()
	# k maps SOURCE-LOCAL delta -> DST-LOCAL delta.
	# src_local_delta * src_ws = world delta (approx, axis-aligned) ; dst_local = world_delta * ratio / dst_ws
	# ratio = dst_world_y/src_world_y ; so k = ratio * src_ws / dst_ws ... but src rest global already
	# includes src_ws, and dst local rest includes 1/dst_ws effect. Empirically:
	# world_delta_src = src_local_delta * src_ws ; want world_delta_dst = world_delta_src * ratio
	# dst_local_delta = world_delta_dst / dst_ws = src_local_delta * ratio * src_ws / dst_ws
	var ratio: float = dst_world_y / maxf(absf(src_world_y), 0.0001)
	var k: float = ratio * src_ws / maxf(dst_ws, 0.000001)
	# NOTE: for UE5 Z-up source, sr origin Y is ~0 but world Y after global_transform is still ~0
	# because FBX importer keeps Z-up in bone space while skeleton node is Y-up? Guard: if src_world_y
	# near zero, fall back to dominant axis magnitude of sr[hs].origin.
	if absf(src_world_y) < 0.05:
		var o: Vector3 = sr[hs].origin
		src_world_y = maxf(absf(o.x), maxf(absf(o.y), absf(o.z)))
		ratio = dst_world_y / maxf(src_world_y, 0.0001)
		k = ratio * src_ws / maxf(dst_ws, 0.000001)
		rep["src_height_axis_fallback"] = src_world_y
	var k_world: float = ratio
	rep["src_world_y"] = src_world_y
	rep["dst_world_y"] = dst_world_y
	rep["unit_scale_k"] = k
	rep["unit_scale_k_world"] = k_world
	rep["skeleton_world_scales"] = {"src": src_ws, "dst": dst_ws}
	var out := Animation.new()
	out.length = loop_s if loop_s > 0.0 else anim.length
	out.loop_mode = Animation.LOOP_LINEAR if loop_s > 0.0 else Animation.LOOP_NONE
	pl_d.root_node = pl_d.get_path_to(dst)
	var sp := str(dst.get_path_to(sk_d))
	var trk: Dictionary = {}
	for pr in pairs:
		var ti := out.add_track(Animation.TYPE_ROTATION_3D)
		out.track_set_path(ti, NodePath(sp + ":" + pr["name"]))
		trk[pr["di"]] = ti
	var hpt := out.add_track(Animation.TYPE_POSITION_3D)
	out.track_set_path(hpt, NodePath(sp + ":Hips"))
	var t0: float = 0.0
	var t1: float = anim.length
	var trim_s: float = float(a.get("start-sec", "0"))
	var trim_e: float = float(a.get("end-sec", "0"))
	if trim_e <= 0.0:
		trim_e = anim.length
	if trim_s > 0.0 or trim_e < anim.length:
		rep["trim"] = {"start_s": trim_s, "end_s": trim_e, "source_length": anim.length}
	if loop_s > 0.0:
		var m: int = maxi(8, int(round(anim.length * FPS)))
		var ys: Array[float] = []
		for q in m:
			var tq: float = float(q) / FPS
			var gg: Array[Transform3D] = []
			gg.resize(sk_s.get_bone_count())
			for i in order:
				var bn2 := sk_s.get_bone_name(i)
				var rr := sk_s.get_bone_rest(i)
				var rq2: Quaternion = anim.rotation_track_interpolate(rot_t[bn2], tq) if rot_t.has(bn2) else rr.basis.get_rotation_quaternion()
				var pv2: Vector3 = anim.position_track_interpolate(pos_t[bn2], tq) if pos_t.has(bn2) else rr.origin
				var sv2: Vector3 = anim.scale_track_interpolate(scl_t[bn2], tq) if scl_t.has(bn2) else rr.basis.get_scale()
				var ll := Transform3D(Basis(rq2) * Basis.from_scale(sv2), pv2)
				var pp := sk_s.get_bone_parent(i)
				gg[i] = ll if pp < 0 else gg[pp] * ll
			ys.append((sk_s.global_transform * gg[hs].origin).y)
		var mins: Array[int] = []
		for q in range(2, m - 2):
			if ys[q] <= ys[q - 1] and ys[q] <= ys[q + 1] and ys[q] < ys[q - 2] and ys[q] < ys[q + 2]:
				mins.append(q)
		if mins.size() >= 2:
			t0 = float(mins[0]) / FPS
			t1 = float(mins[1]) / FPS
		rep["cycle"] = {"t0": t0, "t1": t1, "minima": mins.size(), "source_length": anim.length}
	var n: int = int(round(loop_s * FPS)) if loop_s > 0.0 else maxi(2, int(round((trim_e - trim_s) * FPS)))
	var q0 := Quaternion.IDENTITY
	var qN := Quaternion.IDENTITY
	var p0 := Vector3.ZERO
	var pN := Vector3.ZERO
	var hmin := INF
	var hmax := -INF
	var prev := Vector3.ZERO
	var step := 0.0
	var finite := true
	var rest_y: float = dst_world_y
	for f in (n + 1 if loop_s > 0.0 else n):
		var t: float = (t0 + (float(f) / float(n)) * (t1 - t0)) if loop_s > 0.0 else trim_s + float(f) / FPS
		var kt: float = float(f) / FPS
		var g: Array[Transform3D] = []
		g.resize(sk_s.get_bone_count())
		for i in order:
			var bn := sk_s.get_bone_name(i)
			var r := sk_s.get_bone_rest(i)
			var rq: Quaternion = anim.rotation_track_interpolate(rot_t[bn], t) if rot_t.has(bn) else r.basis.get_rotation_quaternion()
			var pv: Vector3 = anim.position_track_interpolate(pos_t[bn], t) if pos_t.has(bn) else r.origin
			var sv: Vector3 = anim.scale_track_interpolate(scl_t[bn], t) if scl_t.has(bn) else r.basis.get_scale()
			var loc := Transform3D(Basis(rq) * Basis.from_scale(sv), pv)
			var par := sk_s.get_bone_parent(i)
			g[i] = loc if par < 0 else g[par] * loc
		var dg: Dictionary = {}
		for pr in pairs:
			var si: int = pr["si"]
			var di: int = pr["di"]
			var delta: Quaternion = g[si].basis.get_rotation_quaternion() * sr[si].basis.get_rotation_quaternion().inverse()
			var want: Quaternion = delta * dr[di].basis.get_rotation_quaternion()
			var dp := sk_d.get_bone_parent(di)
			var pq: Quaternion = Quaternion.IDENTITY if dp < 0 else dg.get(dp, dr[dp].basis.get_rotation_quaternion())
			var ql: Quaternion = (pq.inverse() * want).normalized()
			dg[di] = want
			if not (is_finite(ql.x) and is_finite(ql.y) and is_finite(ql.z) and is_finite(ql.w)):
				finite = false
			out.track_insert_key(trk[di], kt, ql)
			if di == hd:
				if f == 0:
					q0 = ql
				if f == n:
					qN = ql
		var dsrc: Vector3 = g[hs].origin - sr[hs].origin
		if rep.has("src_height_axis_fallback"):
			# Z-up source (UE5 FBX): bone-space Z is world-up. Map (x,y,z)->(x,z,-y) into Meshy Y-up local.
			dsrc = Vector3(dsrc.x, -dsrc.z, dsrc.y)
		var hl: Vector3 = sk_d.get_bone_rest(hd).origin + dsrc * k
		out.track_insert_key(hpt, kt, hl)
		if f == 0:
			p0 = hl
		if f == n:
			pN = hl
		var w: Vector3 = sk_d.global_transform * hl
		hmin = minf(hmin, w.y)
		hmax = maxf(hmax, w.y)
		if f > 0:
			step = maxf(step, w.distance_to(prev))
		prev = w
	var gates: Array = [
		{"name": "mapped_complete", "pass": missing.is_empty(), "value": missing.size()},
		{"name": "k_world in [0.5,2]", "pass": k_world >= 0.5 and k_world <= 2.0, "value": k_world},
		{"name": "rest hips y [0.6,1.2]m", "pass": rest_y >= 0.6 and rest_y <= 1.2, "value": rest_y},
		{"name": "hips min y [0.25,0.95]m", "pass": hmin >= 0.25 and hmin <= 0.95, "value": hmin},
		{"name": "hips max y [0.7,1.25]m", "pass": hmax >= 0.7 and hmax <= 1.25, "value": hmax},
		{"name": "amplitude [0.10,0.70]m", "pass": (hmax - hmin) >= 0.10 and (hmax - hmin) <= 0.70, "value": hmax - hmin},
		{"name": "max step <0.30m", "pass": step < 0.30, "value": step},
		{"name": "quats finite", "pass": finite, "value": finite}]
	rep["profile"] = str(a.get("profile", "standing"))
	if rep["profile"] == "elevated":
		# Calf raise performed on an elevated platform/step (Rokoko 14): pelvis
		# stays ~0.6m above floor standing rest for the whole working segment
		# (FK dump: hipsY 1.53-1.60m, head ~2.2m, steps <0.09m after entry).
		# Height gates use the elevated-platform range; structural gates
		# (mapping, scale, step continuity, finite quats) unchanged. NOTE: the
		# retargeted clip keeps the elevated root offset — placement on the
		# platform/step prop is a scene-composition decision, not a gate.
		gates = [
			{"name": "mapped_complete", "pass": missing.is_empty(), "value": missing.size()},
			{"name": "k_world in [0.5,2]", "pass": k_world >= 0.5 and k_world <= 2.0, "value": k_world},
			{"name": "rest hips y [0.6,1.2]m", "pass": rest_y >= 0.6 and rest_y <= 1.2, "value": rest_y},
			{"name": "hips min y [0.95,1.75]m (elevated)", "pass": hmin >= 0.95 and hmin <= 1.75, "value": hmin},
			{"name": "hips max y [1.10,1.90]m (elevated)", "pass": hmax >= 1.10 and hmax <= 1.90, "value": hmax},
			{"name": "amplitude [0.00,0.70]m (elevated)", "pass": (hmax - hmin) >= 0.0 and (hmax - hmin) <= 0.70, "value": hmax - hmin},
			{"name": "max step <0.30m", "pass": step < 0.30, "value": step},
			{"name": "quats finite", "pass": finite, "value": finite}]
	if rep["profile"] == "lying":
		# Lying/supine/prone poses (bench press, plank, crunches): pelvis stays low and
		# near-static by design. Standing height/amplitude gates do not apply; structural
		# gates (mapping, scale, step continuity, finite quats) are unchanged.
		gates = [
			{"name": "mapped_complete", "pass": missing.is_empty(), "value": missing.size()},
			{"name": "k_world in [0.5,2]", "pass": k_world >= 0.5 and k_world <= 2.0, "value": k_world},
			{"name": "rest hips y [0.6,1.2]m", "pass": rest_y >= 0.6 and rest_y <= 1.2, "value": rest_y},
			{"name": "hips min y [0.05,0.95]m (lying)", "pass": hmin >= 0.05 and hmin <= 0.95, "value": hmin},
			{"name": "hips max y [0.10,1.25]m (lying)", "pass": hmax >= 0.10 and hmax <= 1.25, "value": hmax},
			{"name": "amplitude [0.00,0.70]m (lying)", "pass": (hmax - hmin) >= 0.0 and (hmax - hmin) <= 0.70, "value": hmax - hmin},
			{"name": "max step <0.30m", "pass": step < 0.30, "value": step},
			{"name": "quats finite", "pass": finite, "value": finite}]
	elif rep["profile"] == "stepup":
		# Step-up / jump onto a box: pelvis legitimately rises above standing rest
		# by the box height (~0.4m). Standing max gate replaced; rest/min/amplitude/step
		# structural gates unchanged.
		gates = [
			{"name": "mapped_complete", "pass": missing.is_empty(), "value": missing.size()},
			{"name": "k_world in [0.5,2]", "pass": k_world >= 0.5 and k_world <= 2.0, "value": k_world},
			{"name": "rest hips y [0.6,1.2]m", "pass": rest_y >= 0.6 and rest_y <= 1.2, "value": rest_y},
			{"name": "hips min y [0.25,0.95]m", "pass": hmin >= 0.25 and hmin <= 0.95, "value": hmin},
			{"name": "hips max y [0.7,1.60]m (stepup)", "pass": hmax >= 0.7 and hmax <= 1.60, "value": hmax},
			{"name": "amplitude [0.10,0.70]m", "pass": (hmax - hmin) >= 0.10 and (hmax - hmin) <= 0.70, "value": hmax - hmin},
			{"name": "max step <0.30m", "pass": step < 0.30, "value": step},
			{"name": "quats finite", "pass": finite, "value": finite}]
	elif rep["profile"] == "mobility":
		# Standing mobility/stretching: pelvis near-static by design; lower amplitude
		# bound removed. Height/step/structural gates unchanged.
		gates = [
			{"name": "mapped_complete", "pass": missing.is_empty(), "value": missing.size()},
			{"name": "k_world in [0.5,2]", "pass": k_world >= 0.5 and k_world <= 2.0, "value": k_world},
			{"name": "rest hips y [0.6,1.2]m", "pass": rest_y >= 0.6 and rest_y <= 1.2, "value": rest_y},
			{"name": "hips min y [0.25,0.95]m", "pass": hmin >= 0.25 and hmin <= 0.95, "value": hmin},
			{"name": "hips max y [0.7,1.25]m", "pass": hmax >= 0.7 and hmax <= 1.25, "value": hmax},
			{"name": "amplitude [0.00,0.70]m (mobility)", "pass": (hmax - hmin) >= 0.0 and (hmax - hmin) <= 0.70, "value": hmax - hmin},
			{"name": "max step <0.30m", "pass": step < 0.30, "value": step},
			{"name": "quats finite", "pass": finite, "value": finite}]
	elif rep["profile"] == "burpee":
		# Burpee: full cycle standing -> support -> jump. Pelvis legitimately drops
		# to support height and amplitude exceeds standing range. Structural gates
		# (mapping, scale, step continuity, finite quats) unchanged.
		gates = [
			{"name": "mapped_complete", "pass": missing.is_empty(), "value": missing.size()},
			{"name": "k_world in [0.5,2]", "pass": k_world >= 0.5 and k_world <= 2.0, "value": k_world},
			{"name": "rest hips y [0.6,1.2]m", "pass": rest_y >= 0.6 and rest_y <= 1.2, "value": rest_y},
			{"name": "hips min y [0.05,0.95]m (burpee)", "pass": hmin >= 0.05 and hmin <= 0.95, "value": hmin},
			{"name": "hips max y [0.7,1.25]m", "pass": hmax >= 0.7 and hmax <= 1.25, "value": hmax},
			{"name": "amplitude [0.10,1.30]m (burpee)", "pass": (hmax - hmin) >= 0.10 and (hmax - hmin) <= 1.30, "value": hmax - hmin},
			{"name": "max step <0.30m", "pass": step < 0.30, "value": step},
			{"name": "quats finite", "pass": finite, "value": finite}]
	elif rep["profile"] == "isolation":
		# Standing upper-body isolation (curls, lateral raise, upright row): pelvis
		# near-static by design in the working segment. Standing height gates kept;
		# only the lower amplitude bound is removed (as in mobility). Structural
		# gates (mapping, scale, step continuity, finite quats) unchanged.
		gates = [
			{"name": "mapped_complete", "pass": missing.is_empty(), "value": missing.size()},
			{"name": "k_world in [0.5,2]", "pass": k_world >= 0.5 and k_world <= 2.0, "value": k_world},
			{"name": "rest hips y [0.6,1.2]m", "pass": rest_y >= 0.6 and rest_y <= 1.2, "value": rest_y},
			{"name": "hips min y [0.25,0.95]m", "pass": hmin >= 0.25 and hmin <= 0.95, "value": hmin},
			{"name": "hips max y [0.7,1.25]m", "pass": hmax >= 0.7 and hmax <= 1.25, "value": hmax},
			{"name": "amplitude [0.00,0.70]m (isolation)", "pass": (hmax - hmin) >= 0.0 and (hmax - hmin) <= 0.70, "value": hmax - hmin},
			{"name": "max step <0.30m", "pass": step < 0.30, "value": step},
			{"name": "quats finite", "pass": finite, "value": finite}]
	elif rep["profile"] == "seated":
		# Seated machine exercises (seated row, pec deck): pelvis sits at bench
		# height (~0.55m) and is near-static in the working segment. Height gates
		# use seated ranges; structural gates unchanged.
		gates = [
			{"name": "mapped_complete", "pass": missing.is_empty(), "value": missing.size()},
			{"name": "k_world in [0.5,2]", "pass": k_world >= 0.5 and k_world <= 2.0, "value": k_world},
			{"name": "rest hips y [0.6,1.2]m", "pass": rest_y >= 0.6 and rest_y <= 1.2, "value": rest_y},
			{"name": "hips min y [0.25,0.75]m (seated)", "pass": hmin >= 0.25 and hmin <= 0.75, "value": hmin},
			{"name": "hips max y [0.35,0.95]m (seated)", "pass": hmax >= 0.35 and hmax <= 0.95, "value": hmax},
			{"name": "amplitude [0.00,0.70]m (seated)", "pass": (hmax - hmin) >= 0.0 and (hmax - hmin) <= 0.70, "value": hmax - hmin},
			{"name": "max step <0.30m", "pass": step < 0.30, "value": step},
			{"name": "quats finite", "pass": finite, "value": finite}]
	if loop_s > 0.0:
		var seam_rot: float = rad_to_deg(2.0 * acos(minf(1.0, absf(q0.dot(qN)))))
		var seam_pos: float = (sk_d.global_transform * p0).distance_to(sk_d.global_transform * pN)
		gates.append({"name": "loop duration == target", "pass": absf(out.length - loop_s) < 0.001, "value": out.length})
		gates.append({"name": "loop seam rot <= 2deg", "pass": seam_rot <= 2.0, "value": seam_rot})
		gates.append({"name": "loop seam pos <= 0.02m", "pass": seam_pos <= 0.02, "value": seam_pos})
		rep["loop_seam"] = {"rot_deg": seam_rot, "pos_m": seam_pos}
	var ok := true
	for gt in gates:
		ok = ok and gt["pass"]
		print("GATE %s %s %s" % [gt["name"], "PASS" if gt["pass"] else "FAIL", gt["value"]])
	rep["gates"] = gates
	rep["verdict"] = "PASS" if ok else "FAIL"
	for ln in pl_d.get_animation_library_list():
		pl_d.remove_animation_library(ln)
	var lib := AnimationLibrary.new()
	lib.add_animation("bodyweight_squat", out)
	pl_d.add_animation_library("", lib)
	if ok:
		var d2 := GLTFDocument.new()
		var s2 := GLTFState.new()
		DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(str(a["out"]).get_base_dir()))
		var e2 := d2.append_from_scene(dst, s2)
		if e2 == OK:
			e2 = d2.write_to_filesystem(s2, ProjectSettings.globalize_path(a["out"]))
		if e2 != OK:
			rep["verdict"] = "FAIL"
			rep["export_error"] = error_string(e2)
			ok = false
	_write(rep, a["report"])
	print("VERDICT %s" % rep["verdict"])
	quit(0 if ok else 1)
