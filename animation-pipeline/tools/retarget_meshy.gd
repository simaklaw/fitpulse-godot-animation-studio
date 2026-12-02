#!/usr/bin/env -S godot --headless --script
## retarget_meshy.gd — T3.2. НЕ генерирует движение.
## Анатомические оси кисти из source finger bones + translation Hips с нормализацией единиц.
## Retarget: godot --headless --path . --script animation-pipeline/tools/retarget_meshy.gd --
##   --pack "res://assets sport/AS_...scn" --anim-name Squats --target characters/meshy/meshy_rigged.glb
##   --map animation-pipeline/reports/meshy_bone_map.json --out out/squat.glb --report out/report.json
## Preview:  ... --render out/squat.glb --render-dir out/frames [--preview-fps 15]
extends SceneTree
const FPS := 30.0

func _initialize() -> void:
	var a := _args(OS.get_cmdline_user_args())
	if a.has("render"): await _render(a)
	else: await _retarget(a)

func _retarget(a: Dictionary) -> void:
	for k in ["pack","target","map","out","report"]:
		if not a.has(k): push_error("missing --%s"%k); quit(2); return
	var rep: Dictionary = {"task":"T3.2","pack":a["pack"],"target":a["target"]}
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
	var sk_d := _skel(dst)
	if sk_d == null:
		_fail(rep, a["report"], "no Skeleton3D in target")
		return
	var pl_d := _player(dst)
	var created_target_animation_player := false
	if pl_d == null:
		# Preview candidates exported by Blender may intentionally contain a rig
		# and skin but no animation player. The retargeter owns the new animation,
		# so create the missing runtime container rather than requiring stale clips.
		pl_d = AnimationPlayer.new()
		pl_d.name = "AnimationPlayer"
		dst.add_child(pl_d)
		pl_d.owner = dst
		created_target_animation_player = true
	rep["target_animation_player_created"] = created_target_animation_player
	# Nodes added during SceneTree._initialize are not guaranteed to have entered the tree yet.
	# Wait one frame before reading global_transform; otherwise Godot returns identity and loses Armature scale.
	await process_frame
	if not sk_s.is_inside_tree() or not sk_d.is_inside_tree():
		_fail(rep,a["report"],"source/target Skeleton3D did not enter SceneTree")
		return
	rep["scene_tree_ready"] = true
	var pairs: Array = []; var missing: Array = []
	var finger_bone_names: Array[String] = []
	var map_doc: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(a["map"]))
	for e in map_doc["bone_map"]:
		if e["ue"] == null: continue
		var si := sk_s.find_bone(str(e["ue"])); var di := sk_d.find_bone(str(e["meshy"]))
		if si < 0 or di < 0:
			missing.append(e)
		else:
			var bone_name := str(e["meshy"])
			var is_finger_chain := str(e.get("chain", "")).begins_with("finger_")
			pairs.append({
				"si":si,
				"di":di,
				"name":bone_name,
				"finger_chain":is_finger_chain
			})
			if is_finger_chain:
				finger_bone_names.append(bone_name)
	rep["mapped"]=pairs.size(); rep["missing"]=missing
	var hs := sk_s.find_bone("pelvis"); var hd := sk_d.find_bone("Hips")
	if hs < 0 or hd < 0: _fail(rep,a["report"],"pelvis/Hips missing"); return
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

	# Measure the real skinned Meshy hand surface once in bind/rest pose. The
	# imported hand-bone axes are not identical to the hand mesh's anatomical axes.
	# Retargeting must compensate for this local offset or the bone QC can pass while
	# the visible palms/fingers remain rotated away from the source anatomy.
	var target_hand_geometry_frames: Dictionary = {}
	var target_hand_geometry_report: Dictionary = {}
	for side in ["l", "r"]:
		var hand_name: String = "LeftHand" if side == "l" else "RightHand"
		var hand_index: int = sk_d.find_bone(hand_name)
		var geometry: Dictionary = _target_hand_geometry_basis(dst, sk_d, hand_index)
		if not bool(geometry.get("available", false)):
			_fail(rep, a["report"], "target hand mesh anatomy unavailable (%s): %s" % [side, geometry.get("error", "unknown")])
			return
		target_hand_geometry_frames[hand_index] = geometry["basis"]
		target_hand_geometry_report[hand_name] = geometry["axes_local"]
	rep["target_hand_geometry_axes_local"] = target_hand_geometry_report
	var order := _order(sk_s)

	# These four mapped bones control the two visible limb segments on each arm.
	# Their source and target rest vectors differ, so a shared global quaternion delta
	# does not preserve the anatomical segment direction. Align each target rest vector
	# to the current source mocap vector while retaining the target bone length.
	var arm_segment_names := ["LeftArm", "LeftForeArm", "RightArm", "RightForeArm"]
	var arm_segment_children: Dictionary = {}
	var missing_arm_segments: Array[String] = []
	for arm_name in arm_segment_names:
		var parent_pair_found := false
		for pr in pairs:
			if String(pr["name"]) != arm_name:
				continue
			parent_pair_found = true
			var source_parent: int = int(pr["si"])
			var target_parent: int = int(pr["di"])
			var child_found := false
			for child_pr in pairs:
				if sk_s.get_bone_parent(int(child_pr["si"])) == source_parent and sk_d.get_bone_parent(int(child_pr["di"])) == target_parent:
					arm_segment_children[target_parent] = {
						"source_child": int(child_pr["si"]),
						"target_child": int(child_pr["di"])
					}
					child_found = true
					break
			if not child_found:
				missing_arm_segments.append(arm_name)
			break
		if not parent_pair_found:
			missing_arm_segments.append(arm_name)
	if not missing_arm_segments.is_empty():
		rep["missing_arm_segments"] = missing_arm_segments
		_fail(rep, a["report"], "arm segment parent/child map incomplete")
		return
	rep["arm_segment_alignment_bones"] = arm_segment_names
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
	var arm_segment_vectors_finite := true
	var arm_segment_alignments := 0
	var hand_anatomical_orientation_keys := 0
	var hand_anatomy_failures: Array[Dictionary] = []
	var finger_rotation_frame_alignment_keys := 0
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
		var dg: Dictionary={}
		for pr in pairs:
			var si:int=pr["si"]; var di:int=pr["di"]
			var delta: Quaternion = g[si].basis.get_rotation_quaternion() * sr[si].basis.get_rotation_quaternion().inverse()
			if bool(pr.get("finger_chain", false)):
				# Finger chains are hierarchical on both rigs. Their animation is a
				# local rotation relative to the parent digit joint, not the accumulated
				# world/global rotation stored in g[si]. Using the global delta here
				# double-counts parent wrist/finger rotations and can fold the skinned
				# digits back across the palm. Convert the source LOCAL rest-relative
				# delta into the target bone's actual local rest frame.
				var source_finger_name: String = sk_s.get_bone_name(si)
				var source_local_rotation: Quaternion = (
					anim.rotation_track_interpolate(rot_t[source_finger_name], t)
					if rot_t.has(source_finger_name)
					else sr[si].basis.get_rotation_quaternion()
				)
				delta = (
					source_local_rotation
					* sr[si].basis.get_rotation_quaternion().inverse()
				).normalized()
				# Animation rotation tracks are bone-local. The source/target
				# rest-frame conversion must therefore use LOCAL rest bases too;
				# global rest bases include every ancestor's orientation and apply
				# those parent transforms a second time down a finger chain.
				var source_local_rest: Basis = sk_s.get_bone_rest(si).basis.orthonormalized()
				var target_local_rest: Basis = sk_d.get_bone_rest(di).basis.orthonormalized()
				var source_to_target_bone_frame: Basis = (
					target_local_rest * source_local_rest.inverse()
				).orthonormalized()
				var frame_q := source_to_target_bone_frame.get_rotation_quaternion()
				delta = (frame_q * delta * frame_q.inverse()).normalized()
				finger_rotation_frame_alignment_keys += 1
			var want: Quaternion = delta * dr[di].basis.get_rotation_quaternion()
			if String(pr["name"]) == "LeftHand" or String(pr["name"]) == "RightHand":
				var side := "l" if String(pr["name"]) == "LeftHand" else "r"
				var anatomy: Dictionary = _source_hand_anatomy_basis(sk_s, g, side)
				if anatomy.get("available", false):
					# Retarget the anatomical frame, not the source wrist quaternion.
					# Source frame columns are X=palm normal, Y=finger direction, Z=index-to-pinky spread.
					# Convert source skeleton-local directions into target skeleton-local space.
					var source_to_target_basis: Basis = (
						sk_d.global_transform.basis.inverse() * sk_s.global_transform.basis
					).orthonormalized()
					var source_anatomy_basis: Basis = anatomy["basis"]
					var target_surface_frame: Basis = target_hand_geometry_frames[di]
					# The surface frame columns are the target mesh's actual palm normal,
					# finger direction and index-to-pinky spread, expressed in hand-bone local
					# coordinates. Map that frame to the source anatomy, then solve the bone
					# orientation that makes the skinned mesh—not merely the bone axes—match.
					var desired_surface_basis: Basis = (
						source_to_target_basis * source_anatomy_basis
					).orthonormalized()
					var corrected_hand_basis: Basis = (
						desired_surface_basis * target_surface_frame.inverse()
				).orthonormalized()
					want = corrected_hand_basis.get_rotation_quaternion()
					hand_anatomical_orientation_keys += 1
				else:
					hand_anatomy_failures.append({
						"side": side,
						"frame": f,
						"reason": str(anatomy.get("error", "unknown anatomy error"))
					})
					arm_segment_vectors_finite = false
			if arm_segment_children.has(di):
				var child_info: Dictionary = arm_segment_children[di]
				var source_segment: Vector3 = g[int(child_info["source_child"])].origin - g[si].origin
				var target_rest_segment: Vector3 = dr[int(child_info["target_child"])].origin - dr[di].origin
				if source_segment.length() <= 0.0001 or target_rest_segment.length() <= 0.0001:
					arm_segment_vectors_finite = false
				else:
					var segment_swing := Quaternion(target_rest_segment.normalized(), source_segment.normalized())
					want = (segment_swing * dr[di].basis.get_rotation_quaternion()).normalized()
					arm_segment_alignments += 1
			var dp := sk_d.get_bone_parent(di)
			var pq: Quaternion = Quaternion.IDENTITY if dp < 0 else dg.get(dp, dr[dp].basis.get_rotation_quaternion())
			var ql: Quaternion = (pq.inverse()*want).normalized(); dg[di]=want
			if not (is_finite(ql.x) and is_finite(ql.y) and is_finite(ql.z) and is_finite(ql.w)): finite=false
			out.track_insert_key(trk[di], kt, ql)
			if di == hd:
				if f == 0: q0 = ql
				if f == n: qN = ql
		var dsrc: Vector3 = g[hs].origin - sr[hs].origin
		var hl: Vector3 = sk_d.get_bone_rest(hd).origin + dsrc*k
		out.track_insert_key(hpt, kt, hl)
		if f == 0: p0 = hl
		if f == n: pN = hl
		var w: Vector3 = sk_d.global_transform * hl
		hmin=minf(hmin,w.y); hmax=maxf(hmax,w.y)
		if f>0: step=maxf(step, w.distance_to(prev))
		prev=w
	var gates: Array = [
		{"name":"mapped_complete","pass":missing.is_empty(),"value":missing.size()},
		{"name":"k_world in [0.5,2]","pass":k_world>=0.5 and k_world<=2.0,"value":k_world},
		{"name":"rest hips y [0.6,1.2]m","pass":rest_y>=0.6 and rest_y<=1.2,"value":rest_y},
		{"name":"hips min y [0.25,0.95]m","pass":hmin>=0.25 and hmin<=0.95,"value":hmin},
		{"name":"hips max y [0.7,1.25]m","pass":hmax>=0.7 and hmax<=1.25,"value":hmax},
		{"name":"amplitude [0.10,0.70]m","pass":(hmax-hmin)>=0.10 and (hmax-hmin)<=0.70,"value":hmax-hmin},
		{"name":"max step <0.30m","pass":step<0.30,"value":step},
		{"name":"quats finite","pass":finite,"value":finite},
		{"name":"arm segment vectors finite","pass":arm_segment_vectors_finite,"value":arm_segment_vectors_finite}]
	var expected_arm_alignments: int = arm_segment_children.size() * (n + 1 if loop_s > 0.0 else n)
	gates.append({"name":"arm segment alignment keys complete","pass":arm_segment_alignments == expected_arm_alignments,"value":{"actual":arm_segment_alignments,"expected":expected_arm_alignments}})
	var expected_hand_keys: int = 2 * (n + 1 if loop_s > 0.0 else n)
	gates.append({"name":"hand anatomical orientation keys complete","pass":hand_anatomical_orientation_keys == expected_hand_keys and hand_anatomy_failures.is_empty(),"value":{"actual":hand_anatomical_orientation_keys,"expected":expected_hand_keys,"failures":hand_anatomy_failures}})
	var expected_finger_alignment_keys: int = finger_bone_names.size() * (n + 1 if loop_s > 0.0 else n)
	gates.append({
		"name":"finger rotation frame alignment keys complete",
		"pass":finger_rotation_frame_alignment_keys == expected_finger_alignment_keys,
		"value":{"actual":finger_rotation_frame_alignment_keys,"expected":expected_finger_alignment_keys}
	})
	rep["arm_segment_alignment"] = {"bones":arm_segment_names,"key_count":arm_segment_alignments}
	rep["hand_anatomical_orientation_transfer"] = {"bones":["LeftHand","RightHand"],"key_count":hand_anatomical_orientation_keys,"failures":hand_anatomy_failures,"axis_convention":"X=palm normal, Y=finger direction, Z=index-to-pinky spread"}
	rep["finger_rotation_frame_alignment"] = {
		"bones":finger_bone_names,
		"key_count":finger_rotation_frame_alignment_keys,
		"expected_key_count":expected_finger_alignment_keys
	}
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
	var lib := AnimationLibrary.new(); lib.add_animation("bodyweight_squat", out)
	pl_d.add_animation_library("", lib)
	if ok:
		var d2 := GLTFDocument.new(); var s2 := GLTFState.new()
		DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(str(a["out"]).get_base_dir()))
		var e2 := d2.append_from_scene(dst, s2)
		if e2 == OK: e2 = d2.write_to_filesystem(s2, ProjectSettings.globalize_path(a["out"]))
		if e2 != OK: rep["verdict"]="FAIL"; rep["export_error"]=error_string(e2); ok=false
	_write(rep, a["report"]); print("VERDICT %s"%rep["verdict"]); quit(0 if ok else 1)

func _source_hand_anatomy_basis(sk: Skeleton3D, pose: Array[Transform3D], side: String) -> Dictionary:
	var hand_index := sk.find_bone("hand_" + side)
	var middle_index := sk.find_bone("middle_03_" + side)
	var index_index := sk.find_bone("index_metacarpal_" + side)
	var pinky_index := sk.find_bone("pinky_metacarpal_" + side)
	var thumb_index := sk.find_bone("thumb_01_" + side)
	if hand_index < 0 or middle_index < 0 or index_index < 0 or pinky_index < 0:
		return {"available": false, "error": "source hand/finger landmark missing"}
	if hand_index >= pose.size() or middle_index >= pose.size() or index_index >= pose.size() or pinky_index >= pose.size():
		return {"available": false, "error": "source hand/finger pose index out of range"}
	var wrist_origin: Vector3 = pose[hand_index].origin
	var finger_dir: Vector3 = (pose[middle_index].origin - wrist_origin).normalized()
	if finger_dir.length() < 0.0001:
		return {"available": false, "error": "source finger direction is degenerate"}
	var spread_raw: Vector3 = pose[index_index].origin - pose[pinky_index].origin
	var spread_dir: Vector3 = (spread_raw - finger_dir * spread_raw.dot(finger_dir)).normalized()
	if spread_dir.length() < 0.0001:
		return {"available": false, "error": "source finger spread is degenerate"}
	var thumb_spread_sign := 1.0
	if thumb_index >= 0 and thumb_index < pose.size():
		var thumb_projection: float = (pose[thumb_index].origin - wrist_origin).dot(spread_dir)
		var index_projection: float = (pose[index_index].origin - wrist_origin).dot(spread_dir)
		# The thumb base belongs to the index side of the palm. Use it to disambiguate
		# the transverse-axis sign, rather than an arbitrary 180-degree wrist flip.
		if absf(thumb_projection) > 0.0001 and absf(index_projection) > 0.0001 and thumb_projection * index_projection < 0.0:
			spread_dir = -spread_dir
			thumb_spread_sign = -1.0
	var palm_normal: Vector3 = finger_dir.cross(spread_dir).normalized()
	if palm_normal.length() < 0.0001:
		return {"available": false, "error": "source palm normal is degenerate"}
	var anatomy_basis := Basis(palm_normal, finger_dir, spread_dir).orthonormalized()
	return {
		"available": true,
		"basis": anatomy_basis,
		"finger_dir": finger_dir,
		"palm_normal": palm_normal,
		"spread_dir": spread_dir,
		"thumb_spread_sign": thumb_spread_sign
	}

func _target_hand_geometry_basis(root: Node, sk: Skeleton3D, hand_index: int) -> Dictionary:
	if hand_index < 0:
		return {"available": false, "error": "target hand bone missing"}
	var points: Array[Vector3] = []
	var selected_weight_threshold := 0.05
	for threshold in [0.9, 0.75, 0.5, 0.25, 0.05]:
		var candidate_points: Array[Vector3] = []
		_collect_hand_surface_points_rest(root, sk, hand_index, candidate_points, float(threshold))
		if candidate_points.size() >= 500 or (threshold == 0.05 and candidate_points.size() >= 100):
			points = candidate_points
			selected_weight_threshold = float(threshold)
			break
	if points.size() < 100:
		return {"available": false, "error": "insufficient skinned hand vertices", "count": points.size()}
	var hand_rest_world: Transform3D = sk.global_transform * sk.get_bone_global_rest(hand_index)
	var hand_basis: Basis = hand_rest_world.basis.orthonormalized()
	var centroid := Vector3.ZERO
	for point in points:
		centroid += point
	centroid /= float(points.size())
	var finger_world := _principal_axis(points)
	if finger_world.length() <= 0.0001:
		return {"available": false, "error": "target finger axis is degenerate"}
	if finger_world.dot(centroid - hand_rest_world.origin) < 0.0:
		finger_world = -finger_world
	var spread_world := _secondary_axis(points, finger_world)
	if spread_world.length() <= 0.0001:
		return {"available": false, "error": "target spread axis is degenerate"}
	var finger_local: Vector3 = (hand_basis.inverse() * finger_world).normalized()
	var spread_local: Vector3 = hand_basis.inverse() * spread_world
	spread_local = (spread_local - finger_local * spread_local.dot(finger_local)).normalized()
	if spread_local.length() <= 0.0001:
		return {"available": false, "error": "target local spread axis is degenerate"}
	# _secondary_axis has a deterministic sign (same as the audit's fit report).
	# The source-side thumb sign is handled by _source_hand_anatomy_basis per frame.
	var palm_local: Vector3 = finger_local.cross(spread_local).normalized()
	if palm_local.length() <= 0.0001:
		return {"available": false, "error": "target palm normal is degenerate"}
	var anatomy_frame := Basis(palm_local, finger_local, spread_local).orthonormalized()
	return {
		"available": true,
		"basis": anatomy_frame,
		"axes_local": {
			"finger_dir": [finger_local.x, finger_local.y, finger_local.z],
			"spread_dir": [spread_local.x, spread_local.y, spread_local.z],
			"palm_normal": [palm_local.x, palm_local.y, palm_local.z]
		},
		"surface_vertices": points.size(),
		"hand_weight_threshold": selected_weight_threshold
	}

func _is_bone_descendant_of(sk: Skeleton3D, bone_index: int, ancestor_index: int) -> bool:
	var parent_index := sk.get_bone_parent(bone_index)
	while parent_index >= 0:
		if parent_index == ancestor_index:
			return true
		parent_index = sk.get_bone_parent(parent_index)
	return false

func _collect_hand_surface_points_rest(node: Node, sk: Skeleton3D, hand_index: int, points: Array[Vector3], min_hand_weight: float = 0.05) -> void:
	if node is MeshInstance3D and node.mesh != null and node.skin != null:
		var skin: Skin = node.skin
		for surface_index in node.mesh.get_surface_count():
			var arrays: Array = node.mesh.surface_get_arrays(surface_index)
			if arrays.size() <= Mesh.ARRAY_WEIGHTS or arrays[Mesh.ARRAY_BONES] == null or arrays[Mesh.ARRAY_WEIGHTS] == null:
				continue
			var bind_indices: PackedInt32Array = arrays[Mesh.ARRAY_BONES]
			var weights: PackedFloat32Array = arrays[Mesh.ARRAY_WEIGHTS]
			var vertices: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
			if vertices.is_empty() or weights.size() != bind_indices.size() or weights.size() % vertices.size() != 0:
				continue
			var influences: int = weights.size() / vertices.size()
			for vertex_index in vertices.size():
				var hand_weight := 0.0
				var skinned_world_position := Vector3.ZERO
				var total_weight := 0.0
				for slot in influences:
					var offset: int = vertex_index * influences + slot
					var bind_index: int = bind_indices[offset]
					var weight: float = weights[offset]
					if weight <= 0.000001 or bind_index < 0 or bind_index >= skin.get_bind_count():
						continue
					var bone_index: int = skin.get_bind_bone(bind_index)
					if bone_index < 0 or bone_index >= sk.get_bone_count():
						bone_index = sk.find_bone(String(skin.get_bind_name(bind_index)))
					if bone_index < 0 or bone_index >= sk.get_bone_count():
						continue
					# Include articulated finger descendants when the candidate rig
					# replaces distal LeftHand/RightHand weights with finger groups.
					# The base 24-bone rig is unchanged because it has no such children.
					if bone_index == hand_index or _is_bone_descendant_of(sk, bone_index, hand_index):
						hand_weight = maxf(hand_weight, weight)
					var skin_matrix: Transform3D = (
						sk.global_transform
						* sk.get_bone_global_rest(bone_index)
						* skin.get_bind_pose(bind_index)
					)
					skinned_world_position += (skin_matrix * vertices[vertex_index]) * weight
					total_weight += weight
				if hand_weight >= min_hand_weight and total_weight > 0.000001:
					points.append(skinned_world_position / total_weight)
	for child in node.get_children():
		_collect_hand_surface_points_rest(child, sk, hand_index, points, min_hand_weight)

func _principal_axis(points: Array[Vector3]) -> Vector3:
	if points.size() < 3:
		return Vector3.ZERO
	var centroid := Vector3.ZERO
	for point in points:
		centroid += point
	centroid /= float(points.size())
	var axis := (points[0] - centroid).normalized()
	if axis.length() <= 0.0001:
		axis = Vector3.RIGHT
	for iteration in 16:
		var next_axis := Vector3.ZERO
		for point in points:
			var delta := point - centroid
			next_axis += delta * delta.dot(axis)
		if next_axis.length() <= 0.0000001:
			return Vector3.ZERO
		axis = next_axis.normalized()
	return axis

func _secondary_axis(points: Array[Vector3], primary_axis: Vector3) -> Vector3:
	if points.size() < 3 or primary_axis.length() <= 0.0001:
		return Vector3.ZERO
	var centroid := Vector3.ZERO
	for point in points:
		centroid += point
	centroid /= float(points.size())
	var axis := Vector3.UP - primary_axis * Vector3.UP.dot(primary_axis)
	if axis.length() <= 0.0001:
		axis = Vector3.RIGHT - primary_axis * Vector3.RIGHT.dot(primary_axis)
	axis = axis.normalized()
	for iteration in 16:
		var next_axis := Vector3.ZERO
		for point in points:
			var delta := point - centroid
			var projected := delta - primary_axis * delta.dot(primary_axis)
			next_axis += projected * projected.dot(axis)
		if next_axis.length() <= 0.0000001:
			return Vector3.ZERO
		axis = next_axis.normalized()
	return axis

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
	# Dedicated upper-body closeups for hand, elbow and forearm review.
	# Capture three representative phases from both front and side cameras.
	var closeup_times: Array[float] = [0.0, length * 0.5, length * 0.9]
	cam.fov = 32.0
	for closeup_index in closeup_times.size():
		pl.seek(closeup_times[closeup_index], true)
		cam.position = Vector3(0, 1.2, 2.3)
		cam.look_at(Vector3(0, 1.18, 0), Vector3.UP)
		await process_frame
		await RenderingServer.frame_post_draw
		if not _save_visible_frame(vp, dir+"/hand_forearm_front_%02d.png"%closeup_index, "hand_forearm_front_%02d"%closeup_index):
			quit(1); return
		cam.position = Vector3(2.3, 1.2, 0)
		cam.look_at(Vector3(0, 1.18, 0), Vector3.UP)
		await process_frame
		await RenderingServer.frame_post_draw
		if not _save_visible_frame(vp, dir+"/hand_forearm_side_%02d.png"%closeup_index, "hand_forearm_side_%02d"%closeup_index):
			quit(1); return
	print("RENDER OK frames=%d closeups=%d"%[n, closeup_times.size() * 2]); quit(0)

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
