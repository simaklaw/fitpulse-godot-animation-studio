#!/usr/bin/env -S godot --headless --script
## retarget_glb.gd — T3.2 Phase 3. No procedural motion: transfers source AnimStack tracks only.
## One global rest-offset convention; full quaternion transfer (swing + twist), no wrist overrides.
extends SceneTree
const FPS := 30.0
const RetargetMath = preload("res://animation-pipeline/tools/retarget_math.gd")

func _initialize() -> void:
	var a := _args(OS.get_cmdline_user_args())
	if a.has("render"): await _render(a)
	else: await _retarget(a)

func _retarget(a: Dictionary) -> void:
	for k in ["pack","target","map","out","report"]:
		if not a.has(k): push_error("missing --%s"%k); quit(2); return
	var rep: Dictionary = {"task":"T3.2_PHASE3","pack":a["pack"],"target":a["target"],"retarget_math":"source_global_animated * (source_global_rest.inverse() * target_global_rest); full quaternion swing+twist; target local from parent global", "wrist_overrides":false}
	var loop_s: float = float(a.get("loop-seconds","0"))
	var packed: PackedScene = load(a["pack"]) as PackedScene
	if packed == null: _fail(rep,a["report"],"load(.scn) failed"); return
	var src: Node = packed.instantiate(); get_root().add_child(src)
	var sk_s := _skel(src); var pl_s := _player(src)
	if sk_s == null or pl_s == null: _fail(rep,a["report"],"no skeleton/player in pack"); return
	var filter := str(a.get("anim-name","")).to_lower()
	var anim: Animation = null; var aname := ""; var cand: Array = []
	for ln in pl_s.get_animation_library_list():
		var lib := pl_s.get_animation_library(ln)
		for an in lib.get_animation_list():
			cand.append("%s/%s"%[ln,an])
			if filter == "" or str(an).to_lower().contains(filter):
				if anim != null: rep["available"]=cand; _fail(rep,a["report"],"ambiguous clip"); return
				anim = lib.get_animation(an); aname = str(an)
	if anim == null: rep["available"]=cand; _fail(rep,a["report"],"clip not found"); return
	rep["clip"]={"name":aname,"length_s":anim.length}
	print("CLIP %s len=%.3f"%[aname,anim.length])
	var doc := GLTFDocument.new(); var st := GLTFState.new()
	if doc.append_from_file(ProjectSettings.globalize_path(a["target"]), st) != OK:
		_fail(rep,a["report"],"GLTF load target failed"); return
	var dst: Node = doc.generate_scene(st); get_root().add_child(dst)
	var sk_d := _skel(dst); var pl_d := _player(dst)
	if sk_d == null or pl_d == null: _fail(rep,a["report"],"no skeleton/player in target"); return
	# Nodes added during SceneTree._initialize are not guaranteed to have entered the tree yet.
	# Wait one frame before reading global_transform; otherwise Godot returns identity and loses Armature scale.
	await process_frame
	if not sk_s.is_inside_tree() or not sk_d.is_inside_tree():
		_fail(rep,a["report"],"source/target Skeleton3D did not enter SceneTree")
		return
	rep["scene_tree_ready"] = true
	var map_text := FileAccess.get_file_as_string(a["map"])
	var map_value = JSON.parse_string(map_text)
	if typeof(map_value) != TYPE_DICTIONARY:
		_fail(rep,a["report"],"bone map JSON must be an object")
		return
	var map_doc: Dictionary = map_value
	var target_sha := _sha256_file(ProjectSettings.globalize_path(a["target"]))
	if target_sha == "":
		_fail(rep,a["report"],"could not hash target GLB")
		return
	rep["target_sha256"] = target_sha
	if target_sha != str(map_doc.get("target_glb_sha256", "")):
		_fail(rep,a["report"],"target GLB SHA-256 does not match the v2 bone-map lock")
		return
	var expected_names: Array = map_doc.get("expected_joint_names", [])
	if expected_names.size() != sk_d.get_bone_count():
		_fail(rep,a["report"],"target joint count differs from locked v2 skeleton")
		return
	var expected_name_set: Dictionary = {}
	for expected_name in expected_names:
		expected_name_set[str(expected_name)] = true
		if sk_d.find_bone(str(expected_name)) < 0:
			_fail(rep,a["report"],"target joint missing from locked skeleton: "+str(expected_name))
			return
	for i in sk_d.get_bone_count():
		if not expected_name_set.has(str(sk_d.get_bone_name(i))):
			_fail(rep,a["report"],"unexpected target joint: "+sk_d.get_bone_name(i))
			return
	var map_entries: Array = map_doc.get("bone_map", [])
	var mapped_meshy: Dictionary = {}
	var source_entries: Dictionary = {}
	var pairs: Array = []
	var missing: Array = []
	for e in map_entries:
		var mesh_name := str(e.get("meshy", ""))
		if mesh_name == "" or mapped_meshy.has(mesh_name):
			_fail(rep,a["report"],"bone map has empty or duplicate Meshy bone name")
			return
		mapped_meshy[mesh_name] = true
		if sk_d.find_bone(mesh_name) < 0:
			_fail(rep,a["report"],"bone map references missing target bone: "+mesh_name)
			return
		if e.get("ue") == null:
			continue
		var source_name := str(e["ue"])
		if source_entries.has(source_name):
			_fail(rep,a["report"],"bone map has duplicate source bone: "+source_name)
			return
		source_entries[source_name] = true
		var si := sk_s.find_bone(source_name)
		var di := sk_d.find_bone(mesh_name)
		if si < 0 or di < 0:
			missing.append(e)
		else:
			pairs.append({"si":si,"di":di,"name":mesh_name})
	if mapped_meshy.size() != expected_name_set.size():
		_fail(rep,a["report"],"bone map does not enumerate every target joint exactly once")
		return
	pairs.sort_custom(func(x,y): return _depth(sk_d,int(x["di"])) < _depth(sk_d,int(y["di"])))
	rep["mapped"] = pairs.size()
	rep["missing"] = missing
	rep["target_joint_count"] = sk_d.get_bone_count()
	var finger_bones: Array = []
	for expected_name in expected_names:
		var lower := str(expected_name).to_lower()
		if lower.contains("finger") or lower.contains("thumb") or lower.contains("pinky") or lower.contains("index") or lower.contains("middle") or lower.contains("ring"):
			finger_bones.append(str(expected_name))
	rep["finger_bones"] = finger_bones
	var hs := sk_s.find_bone("pelvis"); var hd := sk_d.find_bone("Hips")
	if hs < 0 or hd < 0:
		_fail(rep,a["report"],"pelvis/Hips missing")
		return
	if sk_d.get_bone_parent(hd) >= 0:
		_fail(rep,a["report"],"target Hips must be the target skeleton root for this bone map")
		return
	var rot_t: Dictionary={}; var pos_t: Dictionary={}; var scl_t: Dictionary={}
	for i in anim.get_track_count():
		var p := anim.track_get_path(i)
		if p.get_subname_count() < 1: continue
		var bn := String(p.get_subname(0))
		match anim.track_get_type(i):
			Animation.TYPE_ROTATION_3D: rot_t[bn]=i
			Animation.TYPE_POSITION_3D: pos_t[bn]=i
			Animation.TYPE_SCALE_3D: scl_t[bn]=i
	var sr: Array[Transform3D]=[]; var dr: Array[Transform3D]=[]
	for i in sk_s.get_bone_count(): sr.append(sk_s.get_bone_global_rest(i))
	for i in sk_d.get_bone_count(): dr.append(sk_d.get_bone_global_rest(i))
	# Convert both rigs into a shared world orientation frame before computing one rest offset.
	# This accounts for rotations on the source/target Skeleton3D nodes, not only their internal bones.
	var source_skeleton_world_q: Quaternion = sk_s.global_transform.basis.get_rotation_quaternion()
	var target_skeleton_world_q: Quaternion = sk_d.global_transform.basis.get_rotation_quaternion()
	rep["skeleton_world_rotations"] = {
		"source":_quat_array(source_skeleton_world_q),
		"target":_quat_array(target_skeleton_world_q),
		"source_to_target":_quat_array((target_skeleton_world_q.inverse()*source_skeleton_world_q).normalized())
	}
	var rest_identity_max_deg := 0.0
	var rest_offset_report: Array = []
	for pr in pairs:
		var source_rest_local_q: Quaternion = sr[int(pr["si"])].basis.get_rotation_quaternion()
		var target_rest_local_q: Quaternion = dr[int(pr["di"])].basis.get_rotation_quaternion()
		var source_rest_world_q: Quaternion = (source_skeleton_world_q*source_rest_local_q).normalized()
		var target_rest_world_q: Quaternion = (target_skeleton_world_q*target_rest_local_q).normalized()
		var rest_offset: Quaternion = RetargetMath.make_rest_offset(source_rest_world_q,target_rest_world_q)
		var reconstructed: Quaternion = RetargetMath.retarget_global(source_rest_world_q,rest_offset)
		var rest_error := RetargetMath.angular_distance_degrees(reconstructed,target_rest_world_q)
		rest_identity_max_deg = maxf(rest_identity_max_deg,rest_error)
		pr["rest_offset"] = rest_offset
		rest_offset_report.append({
			"target_bone":pr["name"],
			"source_rest_global_world":_quat_array(source_rest_world_q),
			"target_rest_global_world":_quat_array(target_rest_world_q),
			"rest_offset_world":_quat_array(rest_offset),
			"identity_error_deg":rest_error
		})
	rep["rest_identity_max_deg"] = rest_identity_max_deg
	rep["rest_offsets"] = rest_offset_report
	var order := _order(sk_s)
	var k: float = dr[hd].origin.y / maxf(sr[hs].origin.y, 0.0001)
	var src_ws: float = sk_s.global_transform.basis.get_scale().x
	var dst_ws: float = sk_d.global_transform.basis.get_scale().x
	var k_world: float = k * (dst_ws / maxf(src_ws, 0.000001))
	rep["unit_scale_k"]=k
	rep["unit_scale_k_world"]=k_world
	rep["skeleton_world_scales"]={"src":src_ws,"dst":dst_ws}
	var out := Animation.new(); out.length = loop_s if loop_s > 0.0 else anim.length; out.loop_mode = Animation.LOOP_LINEAR if loop_s > 0.0 else Animation.LOOP_NONE
	pl_d.root_node = pl_d.get_path_to(dst)
	var sp := str(dst.get_path_to(sk_d)); var trk: Dictionary={}
	for pr in pairs:
		var ti := out.add_track(Animation.TYPE_ROTATION_3D)
		out.track_set_path(ti, NodePath(sp+":"+pr["name"])); trk[pr["di"]]=ti
	var hpt := out.add_track(Animation.TYPE_POSITION_3D)
	out.track_set_path(hpt, NodePath(sp+":Hips"))
	var t0: float = 0.0
	var t1: float = anim.length
	if loop_s > 0.0:
		var m: int = maxi(8, int(round(anim.length*FPS)))
		var ys: Array[float] = []
		for q in m:
			var tq: float = float(q)/FPS
			var gg: Array[Transform3D] = []; gg.resize(sk_s.get_bone_count())
			for i in order:
				var bn2 := sk_s.get_bone_name(i); var rr := sk_s.get_bone_rest(i)
				var rq2: Quaternion = anim.rotation_track_interpolate(rot_t[bn2],tq) if rot_t.has(bn2) else rr.basis.get_rotation_quaternion()
				var pv2: Vector3 = anim.position_track_interpolate(pos_t[bn2],tq) if pos_t.has(bn2) else rr.origin
				var sv2: Vector3 = anim.scale_track_interpolate(scl_t[bn2],tq) if scl_t.has(bn2) else rr.basis.get_scale()
				var ll := Transform3D(Basis(rq2)*Basis.from_scale(sv2), pv2)
				var pp := sk_s.get_bone_parent(i)
				gg[i] = ll if pp < 0 else gg[pp]*ll
			ys.append((sk_s.global_transform * gg[hs].origin).y)
		var mins: Array[int] = []
		for q in range(2, m-2):
			if ys[q] <= ys[q-1] and ys[q] <= ys[q+1] and ys[q] < ys[q-2] and ys[q] < ys[q+2]:
				mins.append(q)
		if mins.size() >= 2:
			t0 = float(mins[0])/FPS; t1 = float(mins[1])/FPS
		rep["cycle"] = {"t0":t0,"t1":t1,"minima":mins.size(),"source_length":anim.length}
	var n: int = int(round(loop_s*FPS)) if loop_s > 0.0 else maxi(2, int(round(anim.length*FPS)))
	var q0 := Quaternion.IDENTITY; var qN := Quaternion.IDENTITY
	var p0 := Vector3.ZERO; var pN := Vector3.ZERO
	var hmin := INF; var hmax := -INF; var prev := Vector3.ZERO; var step := 0.0; var finite := true
	var rest_y: float = (sk_d.global_transform * dr[hd].origin).y
	for f in (n+1 if loop_s > 0.0 else n):
		var t: float = (t0 + (float(f)/float(n))*(t1-t0)) if loop_s > 0.0 else float(f)/FPS
		var kt: float = float(f)/FPS
		var g: Array[Transform3D]=[]; g.resize(sk_s.get_bone_count())
		for i in order:
			var bn := sk_s.get_bone_name(i); var r := sk_s.get_bone_rest(i)
			var rq: Quaternion = anim.rotation_track_interpolate(rot_t[bn],t) if rot_t.has(bn) else r.basis.get_rotation_quaternion()
			var pv: Vector3 = anim.position_track_interpolate(pos_t[bn],t) if pos_t.has(bn) else r.origin
			var sv: Vector3 = anim.scale_track_interpolate(scl_t[bn],t) if scl_t.has(bn) else r.basis.get_scale()
			var loc := Transform3D(Basis(rq)*Basis.from_scale(sv), pv)
			var par := sk_s.get_bone_parent(i)
			g[i] = loc if par < 0 else g[par]*loc
		var target_frame_globals: Array[Quaternion] = []
		for target_rest in dr:
			target_frame_globals.append(target_rest.basis.get_rotation_quaternion())
		for pr in pairs:
			var si:int=pr["si"]; var di:int=pr["di"]
			var source_animated_global_world: Quaternion = (source_skeleton_world_q*g[si].basis.get_rotation_quaternion()).normalized()
			var target_animated_global_world: Quaternion = RetargetMath.retarget_global(source_animated_global_world,pr["rest_offset"])
			var want: Quaternion = (target_skeleton_world_q.inverse()*target_animated_global_world).normalized()
			var dp := sk_d.get_bone_parent(di)
			var parent_global_q: Quaternion = Quaternion.IDENTITY if dp < 0 else target_frame_globals[dp]
			var ql: Quaternion = RetargetMath.target_local(parent_global_q,want)
			target_frame_globals[di] = want
			if not (is_finite(ql.x) and is_finite(ql.y) and is_finite(ql.z) and is_finite(ql.w)): finite=false
			out.track_insert_key(trk[di], kt, ql)
			if di == hd:
				if f == 0: q0 = ql
				if f == n: qN = ql
		var dsrc: Vector3 = g[hs].origin - sr[hs].origin
		var dsrc_world_direction: Vector3 = source_skeleton_world_q*dsrc
		var target_local_direction: Vector3 = target_skeleton_world_q.inverse()*dsrc_world_direction
		var hl: Vector3 = sk_d.get_bone_rest(hd).origin + target_local_direction*k
		out.track_insert_key(hpt, kt, hl)
		if f == 0: p0 = hl
		if f == n: pN = hl
		var w: Vector3 = sk_d.global_transform * hl
		hmin=minf(hmin,w.y); hmax=maxf(hmax,w.y)
		if f>0: step=maxf(step, w.distance_to(prev))
		prev=w
	var gates: Array = [
		{"name":"mapped_complete","pass":missing.is_empty() and pairs.size() == int(map_doc.get("expected_mapped_count", -1)),"value":pairs.size()},
		{"name":"target skeleton locked to 24 exact joints","pass":sk_d.get_bone_count()==24 and mapped_meshy.size()==expected_name_set.size(),"value":sk_d.get_bone_count()},
		{"name":"finger bones absent (Phase 2B path)","pass":finger_bones.is_empty(),"value":finger_bones},
		{"name":"rest identity <= 0.5deg","pass":rest_identity_max_deg<=0.5,"value":rest_identity_max_deg},
		{"name":"k_world in [0.5,2]","pass":k_world>=0.5 and k_world<=2.0,"value":k_world},
		{"name":"rest hips y [0.6,1.2]m","pass":rest_y>=0.6 and rest_y<=1.2,"value":rest_y},
		{"name":"hips min y [0.25,0.95]m","pass":hmin>=0.25 and hmin<=0.95,"value":hmin},
		{"name":"hips max y [0.7,1.25]m","pass":hmax>=0.7 and hmax<=1.25,"value":hmax},
		{"name":"amplitude [0.10,0.70]m","pass":(hmax-hmin)>=0.10 and (hmax-hmin)<=0.70,"value":hmax-hmin},
		{"name":"max step <0.30m","pass":step<0.30,"value":step},
		{"name":"quats finite","pass":finite,"value":finite}]
	if loop_s > 0.0:
		var seam_rot: float = rad_to_deg(2.0*acos(minf(1.0, absf(q0.dot(qN)))))
		var seam_pos: float = (sk_d.global_transform*p0).distance_to(sk_d.global_transform*pN)
		gates.append({"name":"loop duration == target","pass":absf(out.length-loop_s)<0.001,"value":out.length})
		gates.append({"name":"loop seam rot <= 2deg","pass":seam_rot<=2.0,"value":seam_rot})
		gates.append({"name":"loop seam pos <= 0.02m","pass":seam_pos<=0.02,"value":seam_pos})
		rep["loop_seam"]={"rot_deg":seam_rot,"pos_m":seam_pos}
	var ok := true
	for gt in gates:
		ok = ok and gt["pass"]; print("GATE %s %s %s"%[gt["name"],"PASS" if gt["pass"] else "FAIL",gt["value"]])
	rep["gates"]=gates; rep["verdict"]="PASS" if ok else "FAIL"
	rep["loop_note"]="T3.4: один цикл из mocap (minima hips), ретайм в loop-seconds; пороги не ослаблены"
	for ln in pl_d.get_animation_library_list(): pl_d.remove_animation_library(ln)
	var exercise_id := str(a.get("exercise-id","bodyweight_squat"))
	var lib := AnimationLibrary.new(); lib.add_animation(exercise_id, out)
	pl_d.add_animation_library("", lib)
	if ok:
		var d2 := GLTFDocument.new(); var s2 := GLTFState.new()
		DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(str(a["out"]).get_base_dir()))
		var e2 := d2.append_from_scene(dst, s2)
		if e2 == OK: e2 = d2.write_to_filesystem(s2, ProjectSettings.globalize_path(a["out"]))
		if e2 != OK: rep["verdict"]="FAIL"; rep["export_error"]=error_string(e2); ok=false
	rep["exercise_id"] = str(a.get("exercise-id","bodyweight_squat"))
	_write(rep, a["report"]); print("VERDICT %s"%rep["verdict"]); quit(0 if ok else 1)

func _render(a: Dictionary) -> void:
	var dir: String = a.get("render-dir","out/frames")
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(dir))
	var doc := GLTFDocument.new(); var st := GLTFState.new()
	if doc.append_from_file(ProjectSettings.globalize_path(a["render"]), st) != OK: push_error("render load fail"); quit(1); return
	var sc: Node = doc.generate_scene(st)
	var vp := SubViewport.new()
	vp.size = Vector2i(512,768)
	vp.transparent_bg = true
	vp.own_world_3d = true
	# This viewport is captured offline and is not embedded in a visible UI texture.
	# UPDATE_WHEN_VISIBLE (the default) therefore leaves the render target transparent.
	vp.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	get_root().add_child(vp)
	vp.add_child(sc)
	var env := Environment.new(); env.background_mode = Environment.BG_CLEAR_COLOR
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR; env.ambient_light_color = Color(0.6,0.6,0.6)
	var we := WorldEnvironment.new(); we.environment = env; vp.add_child(we)
	var sun := DirectionalLight3D.new(); sun.rotation_degrees = Vector3(-45,-30,0); sun.light_energy = 1.5; vp.add_child(sun)
	var cam := Camera3D.new(); cam.fov = 40
	cam.position = Vector3(0,1.0,3.6); cam.look_at(Vector3(0,0.9,0),Vector3.UP)
	vp.add_child(cam); cam.current = true
	var pl := _player(sc)
	if pl == null: push_error("no player"); quit(1); return
	var an := ""
	for ln in pl.get_animation_library_list():
		var l := pl.get_animation_library(ln)
		if l.get_animation_list().size() > 0: an = str(l.get_animation_list()[0]); break
	if an == "": push_error("no animation for preview"); quit(1); return
	pl.play(an); var length: float = pl.get_animation(an).length
	var pfps := float(a.get("preview-fps","15")); var n := maxi(2,int(ceil(length*pfps)))
	await process_frame
	await RenderingServer.frame_post_draw
	for f in n:
		pl.seek(float(f)/pfps, true)
		await process_frame; await RenderingServer.frame_post_draw
		if not _save_visible_frame(vp, dir+"/front_%03d.png"%f, "front_%03d"%f):
			quit(1); return
	for s in 4:
		pl.seek(length*float(s)/4.0, true)
		cam.position = Vector3(0,1.0,3.6); cam.look_at(Vector3(0,0.9,0),Vector3.UP)
		await process_frame; await RenderingServer.frame_post_draw
		if not _save_visible_frame(vp, dir+"/still_%d.png"%s, "still_%d"%s):
			quit(1); return
		cam.position = Vector3(3.6,1.0,0); cam.look_at(Vector3(0,0.9,0),Vector3.UP)
		await process_frame; await RenderingServer.frame_post_draw
		if not _save_visible_frame(vp, dir+"/still_%d.png"%(s+4), "still_%d"%(s+4)):
			quit(1); return
	print("RENDER OK frames=%d"%n); quit(0)

func _save_visible_frame(vp: SubViewport, path: String, label: String) -> bool:
	var img: Image = vp.get_texture().get_image()
	if img.is_empty():
		push_error("RENDER GATE %s: image is empty"%label)
		return false
	var visible := 0
	# Sample every second pixel; a real full-body subject should occupy far more than 16 samples.
	for y in range(0, img.get_height(), 2):
		for x in range(0, img.get_width(), 2):
			if img.get_pixel(x,y).a > 0.05: visible += 1
	if visible < 16:
		push_error("RENDER GATE %s: transparent/empty frame (alpha samples=%d)"%[label,visible])
		return false
	var err := img.save_png(path)
	if err != OK:
		push_error("RENDER GATE %s: save_png failed (%s)"%[label,error_string(err)])
		return false
	print("RENDER FRAME %s alpha_samples=%d"%[label,visible])
	return true
func _sha256_file(path: String) -> String:
	if not FileAccess.file_exists(path):
		return ""
	var file := FileAccess.open(path,FileAccess.READ)
	if file == null:
		return ""
	var context := HashingContext.new()
	if context.start(HashingContext.HASH_SHA256) != OK:
		file.close()
		return ""
	while true:
		var chunk := file.get_buffer(1024*1024)
		if chunk.is_empty():
			break
		context.update(chunk)
	file.close()
	return context.finish().hex_encode()

func _quat_array(q: Quaternion) -> Array:
	return [q.x,q.y,q.z,q.w]

func _fail(rep: Dictionary, path: String, msg: String) -> void:
	rep["verdict"]="FAIL"; rep["error"]=msg; _write(rep,path); push_error(msg); quit(1)
func _write(rep: Dictionary, path: String) -> void:
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(path.get_base_dir()))
	var f := FileAccess.open(path, FileAccess.WRITE)
	if f: f.store_string(JSON.stringify(rep,"\t")); f.close()
func _order(sk: Skeleton3D) -> Array:
	var o: Array=[]; for i in sk.get_bone_count(): o.append(i)
	o.sort_custom(func(x,y): return _depth(sk,x)<_depth(sk,y)); return o
func _depth(sk: Skeleton3D, i: int) -> int:
	var d:=0; var p:=sk.get_bone_parent(i)
	while p>=0: d+=1; p=sk.get_bone_parent(p)
	return d
func _skel(n: Node) -> Skeleton3D:
	if n is Skeleton3D: return n
	for c in n.get_children(): var r:=_skel(c); if r: return r
	return null
func _player(n: Node) -> AnimationPlayer:
	if n is AnimationPlayer: return n
	for c in n.get_children(): var r:=_player(c); if r: return r
	return null
func _args(u: PackedStringArray) -> Dictionary:
	var o: Dictionary={}; var i:=0
	while i<u.size():
		if u[i].begins_with("--") and i+1<u.size(): o[u[i].substr(2)]=u[i+1]; i+=2
		else: i+=1
	return o
