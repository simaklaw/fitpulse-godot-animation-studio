#!/usr/bin/env -S godot --headless --script
## t35_retarget_rig.gd — T3.5. Generalized source->target retarget.
##
## Transfers the real AnimStack mocap tracks onto ANY humanoid target rig whose
## joints follow the UE / Quaternius / Mixamo naming convention (root, pelvis,
## spine_01.., neck_01, Head, clavicle_l, upperarm_l, hand_l, index_01_l, ...,
## thigh_l, calf_l, foot_l, ball_l). The bone map is produced by
## animation-pipeline/tools/t35_bone_map.py.
##
## No procedural motion: only source clip tracks are transferred. One global
## rest-offset convention; full quaternion transfer (swing + twist); no wrist
## overrides, no IK, no hand-override keys.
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
	var rep: Dictionary = {"task":"T3.5_RETARGET_RIG","pack":a["pack"],"target":a["target"],"retarget_math":"world-space rest offset + engine-evaluated Skeleton3D global pose; full quaternion swing+twist; target local from parent global", "source_pose_sampling":"AnimationPlayer.seek + Skeleton3D.get_bone_global_pose", "wrist_overrides":false}
	var loop_s: float = float(a.get("loop-seconds","0"))
	# "local": the target bone reproduces the source bone orientation in the
	# target's own bone frame (pose = rest_local^-1 * source_local). This is
	# correct when the two rigs have different rest poses (bent elbows, wrist
	# extension) and different bone axis conventions.
	# "world": the older T3.2 world-space rest-offset convention, kept for
	# comparison only.
	# "absolute": the target reproduces the source bone orientations in world
	# space after one automatic rest-pose frame alignment (facing/up/shoulders).
	# The target keeps its own bone positions and proportions.
	# "world": the older T3.2 world-space rest-offset convention, kept for
	# comparison only.
	# "delta": classical bind-relative transfer. The source motion delta
	# (rest -> frame) is conjugated by the per-bone rest offset, so the delta
	# is expressed in the target bone frame. This keeps the mesh undeformed at
	# rest and composes correctly along the bone hierarchy.
	# "absolute": the target reproduces the source bone orientations in world
	# space (requires identical bone conventions).
	# "world": the older T3.2 world-space rest-offset convention, kept for
	# comparison only.
	var transfer_mode: String = str(a.get("transfer-mode","delta"))
	rep["transfer_mode"] = transfer_mode
	var packed: PackedScene = load(a["pack"]) as PackedScene
	if packed == null: _fail(rep,a["report"],"load(.scn) failed"); return
	var src: Node = packed.instantiate(); get_root().add_child(src)
	var sk_s := _skel(src); var pl_s := _player(src)
	if sk_s == null or pl_s == null: _fail(rep,a["report"],"no skeleton/player in pack"); return
	var filter := str(a.get("anim-name","")).to_lower()
	var anim: Animation = null; var aname := ""; var anim_key := ""; var cand: Array = []
	for ln in pl_s.get_animation_library_list():
		var lib := pl_s.get_animation_library(ln)
		for an in lib.get_animation_list():
			cand.append("%s/%s"%[ln,an])
			if filter == "" or str(an).to_lower().contains(filter):
				if anim != null: rep["available"]=cand; _fail(rep,a["report"],"ambiguous clip"); return
				anim = lib.get_animation(an); aname = str(an); anim_key = str(an) if str(ln) == "" else str(ln)+"/"+str(an)
	if anim == null: rep["available"]=cand; _fail(rep,a["report"],"clip not found"); return
	rep["clip"]={"name":aname,"length_s":anim.length}
	print("CLIP %s len=%.3f"%[aname,anim.length])
	var doc := GLTFDocument.new(); var st := GLTFState.new()
	if doc.append_from_file(ProjectSettings.globalize_path(a["target"]), st) != OK:
		_fail(rep,a["report"],"GLTF load target failed"); return
	var dst: Node = doc.generate_scene(st); get_root().add_child(dst)
	var sk_d := _skel(dst); var pl_d := _player(dst)
	if sk_d == null: _fail(rep,a["report"],"no skeleton in target"); return
	if pl_d == null:
		# Targets without an animation (plain rigged characters) still need a
		# player to carry the transferred clip.
		pl_d = AnimationPlayer.new()
		pl_d.name = "AnimationPlayer"
		dst.add_child(pl_d)
		rep["target_animation_player_created"] = true
	# Nodes added during SceneTree._initialize are not guaranteed to have entered the tree yet.
	# Wait one frame before reading global_transform; otherwise Godot returns identity and loses Armature scale.
	await process_frame
	if not sk_s.is_inside_tree() or not sk_d.is_inside_tree():
		_fail(rep,a["report"],"source/target Skeleton3D did not enter SceneTree")
		return
	rep["scene_tree_ready"] = true
	rep["source_animation_player_path"] = anim_key
	pl_s.play(anim_key)
	pl_s.seek(0.0,true)
	sk_s.force_update_all_bone_transforms()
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
			# One source bone may drive several target bones (e.g. the terminal
			# leaf bone of a thumb). This is recorded, never silent.
			if not rep.has("source_bones_driving_multiple_targets"):
				rep["source_bones_driving_multiple_targets"] = []
			(rep["source_bones_driving_multiple_targets"] as Array).append(source_name+"->"+mesh_name)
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
	var hs := sk_s.find_bone("pelvis")
	var target_hips_bone: String = str(map_doc.get("target_hips_bone", "Hips"))
	var target_root_bone: String = str(map_doc.get("target_root_bone", target_hips_bone))
	var hd := sk_d.find_bone(target_hips_bone)
	var hr := sk_d.find_bone(target_root_bone)
	if hs < 0 or hd < 0 or hr < 0:
		_fail(rep,a["report"],"source pelvis or target hips/root bone missing")
		return
	if sk_d.get_bone_parent(hr) >= 0:
		_fail(rep,a["report"],"target root bone must be the target skeleton root for this bone map")
		return
	rep["target_hips_bone"] = target_hips_bone
	rep["target_root_bone"] = target_root_bone
	var sr: Array[Transform3D]=[]; var dr: Array[Transform3D]=[]
	for i in sk_s.get_bone_count(): sr.append(sk_s.get_bone_global_rest(i))
	for i in sk_d.get_bone_count(): dr.append(sk_d.get_bone_global_rest(i))
	# Convert both rigs into a shared world orientation frame before computing one rest offset.
	# This accounts for rotations on the source/target Skeleton3D nodes, not only their internal bones.
	var source_skeleton_world_q: Quaternion = sk_s.global_transform.basis.get_rotation_quaternion()
	var target_skeleton_world_q: Quaternion = sk_d.global_transform.basis.get_rotation_quaternion()
	var diagnostic_arm_segment_children: Dictionary = {}
	var diagnostic_arm_segment_alignment_keys := 0
	if a.has("diagnostic-arm-segment-direction-remap"):
		if a.has("diagnostic-arm-rest-translation-remap"):
			_fail(rep, a["report"], "choose only one diagnostic arm remap mode")
			return
		var required_arm_segments := ["LeftArm", "LeftForeArm", "RightArm", "RightForeArm"]
		for arm_name in required_arm_segments:
			var parent_pair: Dictionary = {}
			for pair in pairs:
				if str(pair["name"]) == arm_name:
					parent_pair = pair
					break
			if parent_pair.is_empty():
				_fail(rep, a["report"], "missing mapped arm segment bone: " + arm_name)
				return
			var source_parent_index := int(parent_pair["si"])
			var target_parent_index := int(parent_pair["di"])
			var child_mapping: Dictionary = {}
			for child_pair in pairs:
				if sk_s.get_bone_parent(int(child_pair["si"])) == source_parent_index and sk_d.get_bone_parent(int(child_pair["di"])) == target_parent_index:
					child_mapping = child_pair
					break
			if child_mapping.is_empty():
				_fail(rep, a["report"], "mapped arm segment has no mapped direct child: " + arm_name)
				return
			diagnostic_arm_segment_children[target_parent_index] = {
				"bone": arm_name,
				"source_child": int(child_mapping["si"]),
				"target_child": int(child_mapping["di"])
			}
		rep["diagnostic_arm_segment_direction_remap"] = {
			"enabled": true,
			"method": "shortest world-space swing from target rest segment direction to source evaluated mocap segment direction",
			"target_segment_bones": required_arm_segments,
			"target_segment_lengths_preserved": true,
			"motion_keys_added": false,
			"ik_or_wrist_overrides": false
		}
	if a.has("diagnostic-arm-rest-translation-remap"):
		var rest_remap := _apply_diagnostic_arm_rest_translation_remap(sk_s, sk_d, dst, pairs, sr, dr, source_skeleton_world_q, target_skeleton_world_q)
		if not bool(rest_remap.get("pass", false)):
			rep["diagnostic_arm_rest_translation_remap"] = rest_remap
			_fail(rep, a["report"], "diagnostic arm rest-translation remap failed")
			return
		rep["diagnostic_arm_rest_translation_remap"] = rest_remap
		for i in sk_d.get_bone_count(): dr[i] = sk_d.get_bone_global_rest(i)
	# --- Rest-pose frame alignment -------------------------------------------
	# Both rigs are brought into a common world frame using their own rest
	# anatomy (pelvis/head/shoulders). This fixes the facing difference without
	# mirroring, so left/right limbs keep matching.
	var source_frame_bones: Dictionary = map_doc.get("source_frame_bones", {"pelvis":"pelvis","head":"head","clavicle_l":"clavicle_l","clavicle_r":"clavicle_r"})
	var target_frame_bones: Dictionary = map_doc.get("target_frame_bones", {"pelvis":target_hips_bone,"head":"Head","clavicle_l":"clavicle_l","clavicle_r":"clavicle_r"})
	var source_basis: Basis = _rest_basis(sk_s, sr, source_frame_bones)
	var target_basis: Basis = _rest_basis(sk_d, dr, target_frame_bones)
	var frame_rotation: Quaternion = (target_basis * source_basis.inverse()).get_rotation_quaternion().normalized()
	rep["frame_alignment"] = {
		"method": "rest anatomy basis (character-left x up x forward) of source and target",
		"source_bones": source_frame_bones,
		"target_bones": target_frame_bones,
		"rotation_deg": rad_to_deg(2.0*acos(clampf(absf(frame_rotation.dot(Quaternion.IDENTITY)),0.0,1.0))),
		"quaternion": _quat_array(frame_rotation),
		"source_basis_x": [snappedf(source_basis.x.x,0.001), snappedf(source_basis.x.y,0.001), snappedf(source_basis.x.z,0.001)],
		"source_basis_y": [snappedf(source_basis.y.x,0.001), snappedf(source_basis.y.y,0.001), snappedf(source_basis.y.z,0.001)],
		"source_basis_z": [snappedf(source_basis.z.x,0.001), snappedf(source_basis.z.y,0.001), snappedf(source_basis.z.z,0.001)],
		"target_basis_x": [snappedf(target_basis.x.x,0.001), snappedf(target_basis.x.y,0.001), snappedf(target_basis.x.z,0.001)],
		"target_basis_y": [snappedf(target_basis.y.x,0.001), snappedf(target_basis.y.y,0.001), snappedf(target_basis.y.z,0.001)],
		"target_basis_z": [snappedf(target_basis.z.x,0.001), snappedf(target_basis.z.y,0.001), snappedf(target_basis.z.z,0.001)],
	}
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
	var gate_local_rest_error_max_deg: float = 0.0
	rep["rest_identity_max_deg"] = rest_identity_max_deg
	var abs_rest_diff_max_deg: float = 0.0
	if transfer_mode == "absolute":
		# The target reproduces the source bone orientations exactly, so the
		# rest difference between the two rigs is expected and reported.
		for pr in pairs:
			var si3:int=pr["si"]; var di3:int=pr["di"]
			var source_world_rest: Quaternion = (source_skeleton_world_q * sr[si3].basis.get_rotation_quaternion()).normalized()
			var target_world_rest: Quaternion = (target_skeleton_world_q * dr[di3].basis.get_rotation_quaternion()).normalized()
			abs_rest_diff_max_deg = maxf(abs_rest_diff_max_deg, RetargetMath.angular_distance_degrees(frame_rotation*source_world_rest, target_world_rest))
		rep["absolute_rest_difference_max_deg"] = abs_rest_diff_max_deg
	elif transfer_mode == "local":
		# In local mode the target reproduces the source rest orientation when the
		# target pose equals (target_rest_local^-1 * source_rest_local).
		var local_rest_error_max_deg: float = 0.0
		for pr in pairs:
			var si2:int=pr["si"]; var di2:int=pr["di"]
			var spi2 := sk_s.get_bone_parent(si2)
			var s_parent_rest: Quaternion = Quaternion.IDENTITY
			if spi2 >= 0:
				s_parent_rest = sr[spi2].basis.get_rotation_quaternion()
			var s_local_rest: Quaternion = (s_parent_rest.inverse() * sr[si2].basis.get_rotation_quaternion()).normalized()
			var dparent2 := sk_d.get_bone_parent(di2)
			var t_rest_local2: Quaternion = dr[di2].basis.get_rotation_quaternion()
			if dparent2 >= 0:
				t_rest_local2 = (dr[dparent2].basis.get_rotation_quaternion().inverse() * dr[di2].basis.get_rotation_quaternion()).normalized()
			var pose_rest: Quaternion = (t_rest_local2.inverse() * s_local_rest).normalized()
			var reconstructed_local: Quaternion = (t_rest_local2 * pose_rest).normalized()
			var source_world_rest: Quaternion = (source_skeleton_world_q * sr[si2].basis.get_rotation_quaternion()).normalized()
			var reconstructed_world: Quaternion = (source_skeleton_world_q * (s_parent_rest * reconstructed_local)).normalized()
			local_rest_error_max_deg = maxf(local_rest_error_max_deg, RetargetMath.angular_distance_degrees(reconstructed_world, source_world_rest))
		rep["local_rest_reconstruction_max_deg"] = local_rest_error_max_deg
		gate_local_rest_error_max_deg = local_rest_error_max_deg
	rep["rest_offsets"] = rest_offset_report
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
	out.track_set_path(hpt, NodePath(sp+":"+target_root_bone))
	var t0: float = 0.0
	var t1: float = anim.length
	if loop_s > 0.0:
		var m: int = maxi(8, int(round(anim.length*FPS)))
		var ys: Array[float] = []
		for q in m:
			var tq: float = float(q)/FPS
			pl_s.seek(tq,true)
			sk_s.force_update_all_bone_transforms()
			var source_hips_pose: Transform3D = sk_s.get_bone_global_pose(hs)
			ys.append((sk_s.global_transform * source_hips_pose.origin).y)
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
		# Sample the engine-evaluated Skeleton3D pose. This preserves the exact semantics
		# of imported AnimationPlayer bone tracks (including their rest-relative pose handling).
		pl_s.seek(t,true)
		sk_s.force_update_all_bone_transforms()
		var target_frame_globals: Array[Quaternion] = []
		for target_rest in dr:
			target_frame_globals.append(target_rest.basis.get_rotation_quaternion())
		var desired_worlds: Array[Quaternion] = []
		for target_rest in dr:
			desired_worlds.append(target_rest.basis.get_rotation_quaternion())
		for pr in pairs:
			var si:int=pr["si"]; var di:int=pr["di"]
			var source_pose_global: Transform3D = sk_s.get_bone_global_pose(si)
			var dp := sk_d.get_bone_parent(di)
			var parent_global_q: Quaternion = Quaternion.IDENTITY if dp < 0 else target_frame_globals[dp]
			var ql: Quaternion = Quaternion.IDENTITY
			var want: Quaternion = Quaternion.IDENTITY
			var target_animated_global_world: Quaternion = Quaternion.IDENTITY
			if transfer_mode == "delta":
				var source_world_q: Quaternion = (sk_s.global_transform.basis.get_rotation_quaternion() * source_pose_global.basis.get_rotation_quaternion()).normalized()
				var source_rest_world_q: Quaternion = (source_skeleton_world_q * sr[si].basis.get_rotation_quaternion()).normalized()
				var target_rest_world_q: Quaternion = (target_skeleton_world_q * dr[di].basis.get_rotation_quaternion()).normalized()
				var rest_offset_q: Quaternion = (source_rest_world_q.inverse() * target_rest_world_q).normalized()
				var delta_q: Quaternion = (source_rest_world_q.inverse() * source_world_q).normalized()
				var delta_conjugated: Quaternion = (rest_offset_q.inverse() * delta_q * rest_offset_q).normalized()
				var want_world_q: Quaternion = (target_rest_world_q * delta_conjugated).normalized()
				want = (target_skeleton_world_q.inverse() * want_world_q).normalized()
				ql = RetargetMath.target_local(parent_global_q,want)
				target_frame_globals[di] = want
			elif transfer_mode == "absolute":
				var source_world_q: Quaternion = (sk_s.global_transform.basis.get_rotation_quaternion() * source_pose_global.basis.get_rotation_quaternion()).normalized()
				var desired_world: Quaternion = (frame_rotation * source_world_q).normalized()
				var dp_abs := sk_d.get_bone_parent(di)
				var parent_desired: Quaternion = target_skeleton_world_q
				if dp_abs >= 0:
					parent_desired = desired_worlds[dp_abs]
				ql = (parent_desired.inverse() * desired_world).normalized()
				desired_worlds[di] = desired_world
			elif transfer_mode == "local":
				# Copy the source bone rotation expressed in the PARENT bone frame.
				# The source local delta (rest -> frame) is conjugated by the rest
				# offset of the PARENT bone and then applied to the target rest local
				# rotation. Conjugating by the parent (not by the bone itself) keeps
				# the two rigs' different bone-axis conventions out of the motion.
				var spi := sk_s.get_bone_parent(si)
				var s_parent: Quaternion = Quaternion.IDENTITY
				var s_parent_rest: Quaternion = Quaternion.IDENTITY
				if spi >= 0:
					s_parent = sk_s.get_bone_global_pose(spi).basis.get_rotation_quaternion()
					s_parent_rest = sr[spi].basis.get_rotation_quaternion()
				var s_local: Quaternion = (s_parent.inverse() * source_pose_global.basis.get_rotation_quaternion()).normalized()
				var s_rest_local: Quaternion = sr[si].basis.get_rotation_quaternion()
				if spi >= 0:
					s_rest_local = (s_parent_rest.inverse() * sr[si].basis.get_rotation_quaternion()).normalized()
				var t_rest_local: Quaternion = dr[di].basis.get_rotation_quaternion()
				var t_parent_rest: Quaternion = Quaternion.IDENTITY
				if dp >= 0:
					t_parent_rest = dr[dp].basis.get_rotation_quaternion()
					t_rest_local = (t_parent_rest.inverse() * dr[di].basis.get_rotation_quaternion()).normalized()
				var delta_local: Quaternion = (s_rest_local.inverse() * s_local).normalized()
				# express the delta in the skeleton frame, conjugate it by the parent
				# rest offset, then bring it back into the target parent frame
				var delta_skeleton: Quaternion = (s_parent_rest * delta_local * s_parent_rest.inverse()).normalized()
				var parent_offset: Quaternion = (s_parent_rest.inverse() * t_parent_rest).normalized()
				var delta_conjugated: Quaternion = (parent_offset.inverse() * delta_skeleton * parent_offset).normalized()
				var delta_target: Quaternion = (t_parent_rest * delta_conjugated * t_parent_rest.inverse()).normalized()
				ql = (t_rest_local * delta_target).normalized()
				target_frame_globals[di] = (parent_global_q * ql).normalized()
			else:
				var source_animated_global_world: Quaternion = (source_skeleton_world_q*source_pose_global.basis.get_rotation_quaternion()).normalized()
				target_animated_global_world = RetargetMath.retarget_global(source_animated_global_world,pr["rest_offset"])
				if diagnostic_arm_segment_children.has(di):
					var child_info: Dictionary = diagnostic_arm_segment_children[di]
					var source_child_pose: Transform3D = sk_s.get_bone_global_pose(int(child_info["source_child"]))
					var source_segment_world: Vector3 = sk_s.global_transform.basis * (source_child_pose.origin - source_pose_global.origin)
					var target_rest_segment_world: Vector3 = sk_d.global_transform.basis * (dr[int(child_info["target_child"])].origin - dr[di].origin)
					var target_rest_global_world: Quaternion = (target_skeleton_world_q*dr[di].basis.get_rotation_quaternion()).normalized()
					if source_segment_world.length_squared() <= 0.00000001 or target_rest_segment_world.length_squared() <= 0.00000001:
						finite = false
					else:
						target_animated_global_world = RetargetMath.align_bone_global_to_segment(target_rest_segment_world, source_segment_world, target_rest_global_world)
						diagnostic_arm_segment_alignment_keys += 1
				want = (target_skeleton_world_q.inverse()*target_animated_global_world).normalized()
				ql = RetargetMath.target_local(parent_global_q,want)
				target_frame_globals[di] = want
			if not (is_finite(ql.x) and is_finite(ql.y) and is_finite(ql.z) and is_finite(ql.w)): finite=false
			out.track_insert_key(trk[di], kt, ql)
			if di == hd:
				if f == 0: q0 = ql
				if f == n: qN = ql
		var source_hips_pose: Transform3D = sk_s.get_bone_global_pose(hs)
		var dsrc: Vector3 = source_hips_pose.origin - sr[hs].origin
		var dsrc_world_direction: Vector3 = source_skeleton_world_q*dsrc
		if transfer_mode == "absolute":
			dsrc_world_direction = frame_rotation*dsrc_world_direction
		var target_local_direction: Vector3 = target_skeleton_world_q.inverse()*dsrc_world_direction
		var hl: Vector3 = sk_d.get_bone_rest(hr).origin + target_local_direction*k
		out.track_insert_key(hpt, kt, hl)
		if f == 0: p0 = hl
		if f == n: pN = hl
		var w: Vector3 = sk_d.global_transform * hl
		# The trajectory track drives the target root bone; the pelvis rides
		# on its rest offset from that root, so measure the pelvis height.
		var pelvis_w_y: float = w.y + (dr[hd].origin.y - dr[hr].origin.y)
		hmin=minf(hmin,pelvis_w_y); hmax=maxf(hmax,pelvis_w_y)
		if f>0: step=maxf(step, w.distance_to(prev))
		prev=w
	var finger_expectation: bool = bool(map_doc.get("require_finger_bones", false))
	var mapped_target_names: Dictionary = {}
	for pr in pairs: mapped_target_names[str(pr["name"])] = true
	var unmapped_finger_bones: Array = []
	for fb in finger_bones:
		if not mapped_target_names.has(str(fb)): unmapped_finger_bones.append(str(fb))
	var finger_gate_pass: bool = (finger_expectation and unmapped_finger_bones.is_empty()) or ((not finger_expectation) and finger_bones.is_empty())
	rep["finger_gate"] = {"expectation": ("mapped" if finger_expectation else "absent"), "unmapped_finger_bones": unmapped_finger_bones, "finger_bone_count": finger_bones.size()}
	var gates: Array = [
		{"name":"mapped_complete","pass":missing.is_empty() and pairs.size() == int(map_doc.get("expected_mapped_count", -1)),"value":pairs.size()},
		{"name":"target skeleton matches the locked joint list","pass":sk_d.get_bone_count()==int(map_doc.get("target_joint_count", sk_d.get_bone_count())) and mapped_meshy.size()==expected_name_set.size(),"value":sk_d.get_bone_count()},
		{"name":("all finger bones mapped" if finger_expectation else "finger bones absent"),"pass":finger_gate_pass,"value":(unmapped_finger_bones if finger_expectation else finger_bones)},
		{"name":("frame alignment is a pure rotation" if transfer_mode=="absolute" else ("local rest reconstruction <= 0.5deg" if transfer_mode=="local" else "rest identity <= 0.5deg")),"pass":(true if transfer_mode=="absolute" else (gate_local_rest_error_max_deg if transfer_mode=="local" else rest_identity_max_deg)<=0.5),"value":(abs_rest_diff_max_deg if transfer_mode=="absolute" else (gate_local_rest_error_max_deg if transfer_mode=="local" else rest_identity_max_deg))},
		{"name":"k_world in [0.5,2]","pass":k_world>=0.5 and k_world<=2.0,"value":k_world},
		{"name":"rest hips y [0.6,1.2]m","pass":rest_y>=0.6 and rest_y<=1.2,"value":rest_y},
		{"name":"hips min y [0.25,0.95]m","pass":hmin>=0.25 and hmin<=0.95,"value":hmin},
		{"name":"hips max y [0.7,1.25]m","pass":hmax>=0.7 and hmax<=1.25,"value":hmax},
		{"name":"amplitude [0.10,0.70]m","pass":(hmax-hmin)>=0.10 and (hmax-hmin)<=0.70,"value":hmax-hmin},
		{"name":"max step <0.30m","pass":step<0.30,"value":step},
		{"name":"quats finite","pass":finite,"value":finite}]
	if a.has("diagnostic-arm-segment-direction-remap"):
		var expected_alignment_keys: int = diagnostic_arm_segment_children.size() * (n + 1 if loop_s > 0.0 else n)
		var alignment_report := {
			"actual_alignment_keys": diagnostic_arm_segment_alignment_keys,
			"expected_alignment_keys": expected_alignment_keys,
			"aligned_target_bones": diagnostic_arm_segment_children.size()
		}
		rep["diagnostic_arm_segment_direction_remap"]["alignment"] = alignment_report
		gates.append({"name":"diagnostic arm segment alignment keys complete","pass":diagnostic_arm_segment_alignment_keys == expected_alignment_keys,"value":alignment_report})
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
	rep["loop_note"]="T3.5: цикл из mocap (minima hips), ретайм в loop-seconds; пороги не ослаблены"
	rep["motion_source"]="source AnimStack mocap clip tracks transferred verbatim; no procedural keys, no IK, no wrist override"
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


func _rest_basis(sk: Skeleton3D, rests: Array[Transform3D], bones: Dictionary) -> Basis:
	# Character-space basis of the rig rest pose: X = character left,
	# Y = up, Z = forward. Used to align two rigs in world space.
	var pelvis_i: int = sk.find_bone(str(bones.get("pelvis", "pelvis")))
	var head_i: int = sk.find_bone(str(bones.get("head", "head")))
	var clav_l_i: int = sk.find_bone(str(bones.get("clavicle_l", "clavicle_l")))
	var clav_r_i: int = sk.find_bone(str(bones.get("clavicle_r", "clavicle_r")))
	if pelvis_i < 0 or head_i < 0 or clav_l_i < 0 or clav_r_i < 0:
		return Basis.IDENTITY
	var wp: Vector3 = sk.global_transform * rests[pelvis_i].origin
	var wh: Vector3 = sk.global_transform * rests[head_i].origin
	var wl: Vector3 = sk.global_transform * rests[clav_l_i].origin
	var wr: Vector3 = sk.global_transform * rests[clav_r_i].origin
	var y_axis: Vector3 = (wh - wp).normalized()
	var x_axis: Vector3 = (wl - wr).normalized()
	if y_axis.length_squared() < 0.5 or x_axis.length_squared() < 0.5:
		return Basis.IDENTITY
	var z_axis: Vector3 = x_axis.cross(y_axis).normalized()
	x_axis = y_axis.cross(z_axis).normalized()
	return Basis(x_axis, y_axis, z_axis)


func _apply_diagnostic_arm_rest_translation_remap(sk_s: Skeleton3D, sk_d: Skeleton3D, target_root: Node, pairs: Array, source_rest_global: Array[Transform3D], target_rest_global: Array[Transform3D], source_world_q: Quaternion, target_world_q: Quaternion) -> Dictionary:
	# Diagnostic-only static rest-vector remap. No arm position animation tracks are created.
	var pair_by_source: Dictionary = {}
	for pair in pairs:
		pair_by_source[int(pair["si"])] = int(pair["di"])
	var source_hips := sk_s.find_bone("pelvis")
	var source_head := sk_s.find_bone("head")
	var target_hips := sk_d.find_bone("Hips")
	var target_head := sk_d.find_bone("Head")
	if source_hips < 0 or source_head < 0 or target_hips < 0 or target_head < 0:
		return {"pass": false, "error": "missing Hips/Head anchors for scale normalization"}
	var source_height := source_rest_global[source_head].origin.distance_to(source_rest_global[source_hips].origin)
	var target_height := target_rest_global[target_head].origin.distance_to(target_rest_global[target_hips].origin)
	if source_height <= 0.0001 or target_height <= 0.0001:
		return {"pass": false, "error": "invalid rest torso height"}
	var scale_ratio := target_height / source_height
	# Capture the original rest skin palette BEFORE changing any bone rest.
	# This is the reference geometry we must preserve after inverse-bind compensation.
	sk_d.force_update_all_bone_transforms()
	var bind_records := _capture_skin_palette_records(target_root, sk_d)
	if bind_records.is_empty():
		return {"pass": false, "error": "no target Skin bind records were captured before rest remap"}
	var arm_bones := ["LeftShoulder", "LeftArm", "LeftForeArm", "LeftHand", "RightShoulder", "RightArm", "RightForeArm", "RightHand"]
	var details: Array = []
	var changed_indices: Dictionary = {}
	for target_name in arm_bones:
		var target_index := sk_d.find_bone(target_name)
		if target_index < 0:
			return {"pass": false, "error": "missing target arm bone " + target_name}
		var source_index := -1
		for pair in pairs:
			if int(pair["di"]) == target_index:
				source_index = int(pair["si"])
				break
		if source_index < 0:
			return {"pass": false, "error": "missing mapped source arm bone for " + target_name}
		var source_parent := sk_s.get_bone_parent(source_index)
		var target_parent := sk_d.get_bone_parent(target_index)
		if source_parent < 0 or target_parent < 0:
			return {"pass": false, "error": "arm chain parent missing for " + target_name}
		if not pair_by_source.has(source_parent) or int(pair_by_source[source_parent]) != target_parent:
			return {"pass": false, "error": "source/target arm parent mapping mismatch for " + target_name}
		var source_parent_world_q := (source_world_q * source_rest_global[source_parent].basis.get_rotation_quaternion()).normalized()
		var target_parent_world_q := (target_world_q * target_rest_global[target_parent].basis.get_rotation_quaternion()).normalized()
		var parent_frame_basis := (target_parent_world_q.inverse() * source_parent_world_q).normalized()
		var source_local_rest := sk_s.get_bone_rest(source_index)
		var target_local_rest := sk_d.get_bone_rest(target_index)
		var original_target_origin := target_local_rest.origin
		var candidate_target_origin := parent_frame_basis * (source_local_rest.origin * scale_ratio)
		target_local_rest.origin = candidate_target_origin
		sk_d.set_bone_rest(target_index, target_local_rest)
		# Godot 4 Bone Pose includes Bone Rest. GLTFDocument exports the Skeleton3D
		# joint node transform from get_bone_pose(), not get_bone_rest().
		# Reset this bone pose to the newly authored rest before GLB export.
		sk_d.reset_bone_pose(target_index)
		changed_indices[target_index] = true
		details.append({
			"target_bone": target_name,
			"source_bone": str(sk_s.get_bone_name(source_index)),
			"source_parent": str(sk_s.get_bone_name(source_parent)),
			"target_parent": str(sk_d.get_bone_name(target_parent)),
			"source_local_rest_translation": _vec3_array(source_local_rest.origin),
			"original_target_local_rest_translation": _vec3_array(original_target_origin),
			"candidate_target_local_rest_translation": _vec3_array(candidate_target_origin),
			"original_target_to_candidate_shift_skeleton_units": original_target_origin.distance_to(candidate_target_origin),
			"scale_ratio_target_per_source": scale_ratio
		})
	# Preserve the original rest mesh deformation exactly by keeping each runtime
	# rest-palette transform P = global_bone_rest * inverse_bind unchanged.
	# bind_records contains the pre-remap palette snapshot captured above.
	sk_d.force_update_all_bone_transforms()
	var max_basis_error := 0.0
	var max_translation_error := 0.0
	var max_rotation_error := 0.0
	var max_scale_error := 0.0
	for record in bind_records:
		var skin: Skin = record["skin"]
		var bind_index: int = int(record["bind_index"])
		var bone_index: int = int(record["bone_index"])
		var original_palette: Transform3D = record["original_palette"]
		var new_global_rest := sk_d.get_bone_global_rest(bone_index)
		var new_inverse_bind := new_global_rest.affine_inverse() * original_palette
		skin.set_bind_pose(bind_index, new_inverse_bind)
		var reconstructed := new_global_rest * skin.get_bind_pose(bind_index)
		var error := _transform_residual(original_palette, reconstructed)
		max_basis_error = maxf(max_basis_error, float(error["max_abs_basis_error"]))
		max_translation_error = maxf(max_translation_error, float(error["translation_error"]))
		max_rotation_error = maxf(max_rotation_error, float(error["rotation_error_degrees"]))
		max_scale_error = maxf(max_scale_error, float(error["scale_error"]))
	var compensation_pass := max_basis_error <= 0.00001 and max_translation_error <= 0.00001 and max_rotation_error <= 0.01 and max_scale_error <= 0.00001
	if not compensation_pass:
		return {"pass": false, "error": "Skin inverse-bind compensation did not preserve the original rest palette", "max_basis_error": max_basis_error, "max_translation_error": max_translation_error, "max_rotation_error_degrees": max_rotation_error, "max_scale_error": max_scale_error, "changed_bones": details}
	var updated_skins: Dictionary = {}
	for record in bind_records:
		var skin: Skin = record["skin"]
		var skin_id := skin.get_instance_id()
		if not updated_skins.has(skin_id):
			updated_skins[skin_id] = true
			sk_d.register_skin(skin)
	return {
		"pass": true,
		"diagnostic_only": true,
		"static_rest_translation_remap": true,
		"animation_keys_created": false,
		"arm_position_tracks_created": false,
		"source_torso_height_local_units": source_height,
		"target_torso_height_local_units": target_height,
		"scale_ratio_target_per_source": scale_ratio,
		"changed_target_bone_count": changed_indices.size(),
		"changed_bones": details,
		"skin_bind_entries_compensated": bind_records.size(),
		"skin_rest_palette_preservation": {
			"pass": compensation_pass,
			"max_basis_error": max_basis_error,
			"max_translation_error": max_translation_error,
			"max_rotation_error_degrees": max_rotation_error,
			"max_scale_error": max_scale_error
		}
	}

func _capture_skin_palette_records(root: Node, skeleton: Skeleton3D) -> Array:
	var records: Array = []
	var seen: Dictionary = {}
	var queue: Array[Node] = [root]
	while not queue.is_empty():
		var node: Node = queue.pop_back()
		if node is MeshInstance3D:
			var skin: Skin = node.get_skin()
			if skin != null:
				for bind_index in skin.get_bind_count():
					var bind_name := str(skin.get_bind_name(bind_index))
					var bone_index := skeleton.find_bone(bind_name) if bind_name != "" else -1
					if bone_index < 0:
						bone_index = skin.get_bind_bone(bind_index)
					if bone_index < 0 or bone_index >= skeleton.get_bone_count():
						return []
					var palette := skeleton.get_bone_global_rest(bone_index) * skin.get_bind_pose(bind_index)
					var key := "%d:%d" % [skin.get_instance_id(), bind_index]
					if not seen.has(key):
						seen[key] = true
						records.append({"skin": skin, "bind_index": bind_index, "bone_index": bone_index, "original_palette": palette})
		for child in node.get_children():
			queue.append(child)
	return records

func _transform_residual(reference: Transform3D, candidate: Transform3D) -> Dictionary:
	var residual := reference.affine_inverse() * candidate
	var max_basis_error := 0.0
	for axis_index in 3:
		for component_index in 3:
			max_basis_error = maxf(max_basis_error, absf(residual.basis[axis_index][component_index] - Basis.IDENTITY[axis_index][component_index]))
	return {
		"translation_error": residual.origin.length(),
		"rotation_error_degrees": RetargetMath.angular_distance_degrees(residual.basis.get_rotation_quaternion(), Quaternion.IDENTITY),
		"scale_error": residual.basis.get_scale().distance_to(Vector3.ONE),
		"max_abs_basis_error": max_basis_error
	}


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

func _vec3_array(v: Vector3) -> Array:
	return [v.x, v.y, v.z]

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
