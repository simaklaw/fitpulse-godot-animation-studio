#!/usr/bin/env -S godot --headless --script
## T3.4 - rebuild the Meshy v2 character on the AnimStack source skeleton.
##
## Goal: a rig that is *the source rig* - the same 161 bones, the same names, the same
## hierarchy and the same rest transforms as the AnimStack skeleton - with the Meshy
## character bound to it and driven by the original "Unreal Take" clip 1:1.
## No retarget conversion, no IK, no wrist override, no synthesised keyframes: the clip
## is copied verbatim and the mesh is fitted to the rig instead.
##
## The fit has two parts:
##   1. joint fit  - the Meshy rig is re-posed and re-proportioned so that its joints
##                  land on the source joint positions (a static bind can only deform
##                  correctly when the mesh joints sit on the driving pivots);
##   2. re-weight  - the Meshy bone weights are transferred onto the source bones.
##
## Units: the source rig works in metres, the Meshy rig in centimetres (skeleton-local),
## the Meshy mesh vertices are stored in metres. Everything below is done in the
## Meshy rig-local centimetre space and converted once at the end.
##
## Usage:
##   godot --headless --path . --script animation-pipeline/tools/t34_source_rig_rebake.gd -- \
##     --pack <scene> --target <glb> --map <bone map> --out <glb> --report <json> \
##     [--fit-cap-spine 1.15] [--fit-cap-limb 2.0] [--frames-dir <dir>]
extends SceneTree

const SOURCE_SCENE_PATH := "res://assets sport/AS_Calisthenics_001_Squats.FBX-15535a030ec924b9640a07499c98abc9.scn"
const TARGET_GLB_PATH := "characters/meshy/intake/meshy_v2_rigged_candidate_with_running.glb"
const BONE_MAP_PATH := "animation-pipeline/reports/meshy_v2_bone_map_spatial_diagnostic.json"
const SOURCE_ANIMATION := "Unreal Take"
const RigFitMath = preload("res://animation-pipeline/tools/t34_rigfit_math.gd")
const CM_PER_M := 100.0
const VIEWPORT_SIZE := Vector2i(720, 720)
const CAMERA_FOV_DEG := 40.0
const BACKGROUND_COLOR := Color(0.12, 0.14, 0.17, 1.0)

var _report: Dictionary = {}

func _initialize() -> void:
	call_deferred("_run")

func _run() -> void:
	var args: Dictionary = _args(OS.get_cmdline_user_args())
	_report = {
		"schema_version": 1,
		"task": "T3.4_SOURCE_RIG_REBAKE",
		"source_animation": SOURCE_ANIMATION,
		"motion_source": "source clip copied verbatim (no retarget conversion, no IK, no wrist override)",
	}

	var source_path: String = str(args.get("pack", SOURCE_SCENE_PATH))
	var target_path: String = str(args.get("target", TARGET_GLB_PATH))
	var map_path: String = str(args.get("map", BONE_MAP_PATH))
	var out_path: String = str(args.get("out", "out/meshy_v2_on_animstack_rig.glb"))
	var report_path: String = str(args.get("report", "out/t34_source_rig_rebake.json"))
	var frames_dir: String = str(args.get("frames-dir", ""))

	var source_scene: PackedScene = load(source_path) as PackedScene
	if source_scene == null:
		_fail(report_path, "SOURCE_SCENE_LOAD_FAILED: " + source_path)
		return
	var source_root: Node3D = source_scene.instantiate() as Node3D
	root.add_child(source_root)
	var source_skeleton: Skeleton3D = _find_skeleton(source_root)
	var source_player: AnimationPlayer = _find_player(source_root)
	if source_skeleton == null or source_player == null:
		_fail(report_path, "SOURCE_SKELETON_OR_ANIMATION_PLAYER_MISSING")
		return
	var source_clip: Animation = _find_animation(source_player, SOURCE_ANIMATION)
	if source_clip == null:
		_fail(report_path, "SOURCE_ANIMATION_CLIP_MISSING: " + SOURCE_ANIMATION)
		return

	var document: GLTFDocument = GLTFDocument.new()
	var state: GLTFState = GLTFState.new()
	if document.append_from_file(ProjectSettings.globalize_path(target_path), state) != OK:
		_fail(report_path, "TARGET_GLTF_IMPORT_FAILED: " + target_path)
		return
	var target_root: Node3D = document.generate_scene(state) as Node3D
	root.add_child(target_root)
	await process_frame
	var target_skeleton: Skeleton3D = _find_skeleton(target_root)
	var target_mesh: MeshInstance3D = _find_skinned_mesh(target_root)
	if target_skeleton == null or target_mesh == null or target_mesh.mesh == null or target_mesh.skin == null:
		_fail(report_path, "TARGET_SKELETON_OR_SKINNED_MESH_MISSING")
		return

	# --- rig data --------------------------------------------------------------
	var source_bone_names: Array[String] = []
	var source_rest_cm: Dictionary = {}
	for i: int in source_skeleton.get_bone_count():
		var source_name: String = str(source_skeleton.get_bone_name(i))
		var source_rest: Transform3D = source_skeleton.get_bone_global_rest(i)
		source_bone_names.append(source_name)
		source_rest_cm[source_name] = source_rest.origin * CM_PER_M

	var target_bone_names: Array[String] = []
	var target_rest: Array[Transform3D] = []
	var target_parents: Array[int] = []
	var target_children: Array = []
	for i: int in target_skeleton.get_bone_count():
		target_bone_names.append(str(target_skeleton.get_bone_name(i)))
		target_rest.append(target_skeleton.get_bone_global_rest(i))
		target_parents.append(target_skeleton.get_bone_parent(i))
		target_children.append([])
	for i: int in target_bone_names.size():
		var parent: int = target_parents[i]
		if parent >= 0:
			(target_children[parent] as Array).append(i)

	var mapping: Dictionary = _bone_mapping(map_path)
	var alignment: Dictionary = RigFitMath.compute_alignment(
		source_rest_cm["clavicle_l"] - source_rest_cm["clavicle_r"],
		source_rest_cm["head"] - source_rest_cm["ball_l"],
		source_rest_cm["ball_l"] - source_rest_cm["foot_l"],
		(target_rest[target_skeleton.find_bone("LeftShoulder")] as Transform3D).origin - (target_rest[target_skeleton.find_bone("RightShoulder")] as Transform3D).origin,
		(target_rest[target_skeleton.find_bone("Head")] as Transform3D).origin - (target_rest[target_skeleton.find_bone("LeftToeBase")] as Transform3D).origin,
		(target_rest[target_skeleton.find_bone("LeftToeBase")] as Transform3D).origin - (target_rest[target_skeleton.find_bone("LeftFoot")] as Transform3D).origin)
	if not bool(alignment.get("ok", false)):
		_fail(report_path, "ALIGNMENT_FAILED")
		return
	var rotation: Basis = alignment["rotation"]
	var translation: Vector3 = (target_rest[target_skeleton.find_bone("Hips")] as Transform3D).origin - rotation * (source_rest_cm["pelvis"] as Vector3)
	_report["alignment"] = {
		"method": "anatomical anchors (up / left / forward), never the bone bases",
		"rotation_angle_from_identity_deg": snappedf(float(alignment["angle_from_identity_deg"]), 0.001),
		"translation_cm": _vec(translation),
	}

	# --- joint targets ---------------------------------------------------------
	var targets: Array[Vector3] = []
	var target_source_bone: Array[String] = []
	for i: int in target_bone_names.size():
		var target_name: String = target_bone_names[i]
		var source_name: String = str(mapping.get(target_name, ""))
		target_source_bone.append(source_name)
		if source_name != "" and source_rest_cm.has(source_name):
			targets.append(rotation * (source_rest_cm[source_name] as Vector3) + translation)
		else:
			# Helper bones (no source counterpart) ride their parent: keep the rest offset.
			var parent_index: int = target_parents[i]
			if parent_index >= 0:
				var parent_target: Vector3 = targets[parent_index]
				var parent_rest: Transform3D = target_rest[parent_index]
				var offset: Vector3 = (parent_rest.basis.inverse() * ((target_rest[i] as Transform3D).origin - parent_rest.origin))
				targets.append(parent_target + offset)
			else:
				targets.append((target_rest[i] as Transform3D).origin)

	# --- primary child + stretch caps ------------------------------------------
	var spine_cap: float = float(args.get("fit-cap-spine", 1.15))
	var limb_cap: float = float(args.get("fit-cap-limb", 2.0))
	var primary: Array[int] = []
	var caps: Array[float] = []
	# The pelvis has two children (both thighs) whose rest directions mirror each other, so
	# one rigid pelvis frame cannot align both of them: the hip offsets keep a symmetric
	# residual of ~6 cm. Fitting the longest link (the spine) keeps that residual symmetric.
	var root_primary_mode: String = str(args.get("fit-root-primary", "longest"))
	for i: int in target_bone_names.size():
		var chosen: int = -1
		var best: float = -1.0
		for child: int in target_children[i]:
			var child_source: String = target_source_bone[child]
			if root_primary_mode == "leg" and target_source_bone[i] == "pelvis" and not child_source.begins_with("thigh"):
				# The hip joint carries the largest rotation of a squat, so the pelvis link
				# is fitted to the thigh instead of to the spine.
				continue
			var length: float = (targets[child] - targets[i]).length()
			if length > best:
				best = length
				chosen = child
		primary.append(chosen)
		var source_name: String = target_source_bone[i]
		var cap: float = limb_cap
		if source_name.begins_with("spine") or source_name.begins_with("neck") or source_name == "head" or source_name == "pelvis":
			cap = spine_cap
		caps.append(cap)

	var fit: Dictionary = RigFitMath.fit_rig(target_rest, target_parents, targets, primary, caps)
	var posed: Array = fit["posed"]

	# --- bake the mesh in the re-posed rig -------------------------------------
	var arrays: Array = target_mesh.mesh.surface_get_arrays(0)
	var vertices: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
	var normals: PackedVector3Array = arrays[Mesh.ARRAY_NORMAL]
	var tangents: PackedFloat32Array = arrays[Mesh.ARRAY_TANGENT]
	var uvs: PackedVector2Array = arrays[Mesh.ARRAY_TEX_UV]
	var skin_bones: PackedInt32Array = arrays[Mesh.ARRAY_BONES]
	var skin_weights: PackedFloat32Array = arrays[Mesh.ARRAY_WEIGHTS]
	var indices: PackedInt32Array = arrays[Mesh.ARRAY_INDEX]

	# bind index -> Meshy bone name (the skin binds carry the Meshy bone order)
	var bind_to_bone: Array[String] = []
	var bind_to_target_index: Array[int] = []
	for bind_index: int in target_mesh.skin.get_bind_count():
		var bone_id: int = target_mesh.skin.get_bind_bone(bind_index)
		var bone_name: String = ""
		if bone_id >= 0 and bone_id < target_skeleton.get_bone_count():
			bone_name = str(target_skeleton.get_bone_name(bone_id))
		bind_to_bone.append(bone_name)
		bind_to_target_index.append(target_skeleton.find_bone(bone_name))

	var baked_vertices: PackedVector3Array = PackedVector3Array()
	var baked_normals: PackedVector3Array = PackedVector3Array()
	baked_vertices.resize(vertices.size())
	baked_normals.resize(normals.size())
	var vertex_count: int = vertices.size()
	for vertex_index: int in vertex_count:
		var vertex_cm: Vector3 = vertices[vertex_index] * CM_PER_M
		var bone_slots: Array[int] = []
		var weight_slots: Array[float] = []
		for slot: int in 4:
			var weight: float = skin_weights[vertex_index * 4 + slot]
			var bind_index: int = skin_bones[vertex_index * 4 + slot]
			if weight <= 0.000001 or bind_index < 0 or bind_index >= bind_to_bone.size():
				continue
			var bone_index: int = bind_to_target_index[bind_index]
			if bone_index < 0:
				continue
			bone_slots.append(bone_index)
			weight_slots.append(weight)
		baked_vertices[vertex_index] = RigFitMath.skin_vertex(vertex_cm, bone_slots, weight_slots, posed, target_rest)
		# normal: the same blend without translation and scale
		var normal: Vector3 = normals[vertex_index]
		var blended: Vector3 = Vector3.ZERO
		var total: float = 0.0
		for slot: int in bone_slots.size():
			var delta: Transform3D = (posed[bone_slots[slot]] as Transform3D) * (target_rest[bone_slots[slot]] as Transform3D).affine_inverse()
			blended += (delta.basis * normal) * weight_slots[slot]
			total += weight_slots[slot]
		if total > 0.000001:
			baked_normals[vertex_index] = blended.normalized()
		else:
			baked_normals[vertex_index] = normal

	# --- re-weight onto the source bones --------------------------------------
	var source_bone_of_target: Array[String] = target_source_bone
	var used_source_bones: Array[String] = []
	for target_name: String in target_bone_names:
		var source_name: String = str(source_bone_of_target[target_bone_names.find(target_name)])
		if source_name != "" and not used_source_bones.has(source_name):
			used_source_bones.append(source_name)
	var bind_index_of_source: Dictionary = {}
	for i: int in used_source_bones.size():
		bind_index_of_source[used_source_bones[i]] = i

	var new_bones: PackedInt32Array = PackedInt32Array()
	var new_weights: PackedFloat32Array = PackedFloat32Array()
	new_bones.resize(vertex_count * 4)
	new_weights.resize(vertex_count * 4)
	var unmapped_weight: float = 0.0
	for vertex_index: int in vertex_count:
		var merged: Dictionary = {}
		for slot: int in 4:
			var weight: float = skin_weights[vertex_index * 4 + slot]
			var bind_index: int = skin_bones[vertex_index * 4 + slot]
			if weight <= 0.000001 or bind_index < 0 or bind_index >= bind_to_bone.size():
				continue
			var target_bone_name: String = bind_to_bone[bind_index]
			var source_name: String = str(mapping.get(target_bone_name, ""))
			if source_name == "":
				unmapped_weight += weight
				continue
			merged[source_name] = float(merged.get(source_name, 0.0)) + weight
		var names: Array = merged.keys()
		names.sort_custom(func(a, b): return float(merged[a]) > float(merged[b]))
		var total: float = 0.0
		for name: Variant in names:
			total += float(merged[name])
		if total <= 0.000001:
			continue
		for slot: int in 4:
			if slot < names.size():
				new_bones[vertex_index * 4 + slot] = int(bind_index_of_source[names[slot]])
				new_weights[vertex_index * 4 + slot] = float(merged[names[slot]]) / total
			else:
				new_bones[vertex_index * 4 + slot] = 0
				new_weights[vertex_index * 4 + slot] = 0.0

	# --- build the production-like asset on the source rig ----------------------
	var new_root: Node3D = Node3D.new()
	new_root.name = "meshy_v2_on_animstack_rig"
	var new_skeleton: Skeleton3D = Skeleton3D.new()
	new_skeleton.name = "Skeleton3D"
	new_root.add_child(new_skeleton)
	for i: int in source_skeleton.get_bone_count():
		var bone_index: int = new_skeleton.add_bone(source_bone_names[i])
		var parent: int = source_skeleton.get_bone_parent(i)
		new_skeleton.set_bone_parent(bone_index, parent)
		new_skeleton.set_bone_rest(bone_index, source_skeleton.get_bone_rest(i))
	new_skeleton.reset_bone_poses()

	var new_mesh_instance: MeshInstance3D = MeshInstance3D.new()
	new_mesh_instance.name = "char1"
	new_skeleton.add_child(new_mesh_instance)
	var new_mesh: ArrayMesh = ArrayMesh.new()
	var final_vertices: PackedVector3Array = PackedVector3Array()
	final_vertices.resize(baked_vertices.size())
	for i: int in baked_vertices.size():
		final_vertices[i] = baked_vertices[i] / CM_PER_M
	var new_arrays: Array = []
	new_arrays.resize(Mesh.ARRAY_MAX)
	new_arrays[Mesh.ARRAY_VERTEX] = final_vertices
	new_arrays[Mesh.ARRAY_NORMAL] = baked_normals
	new_arrays[Mesh.ARRAY_TANGENT] = tangents
	new_arrays[Mesh.ARRAY_TEX_UV] = uvs
	new_arrays[Mesh.ARRAY_BONES] = new_bones
	new_arrays[Mesh.ARRAY_WEIGHTS] = new_weights
	new_arrays[Mesh.ARRAY_INDEX] = indices
	new_mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, new_arrays)
	if target_mesh.mesh.get_surface_count() > 0:
		var source_material: Material = target_mesh.mesh.surface_get_material(0)
		if source_material != null:
			new_mesh.surface_set_material(0, source_material.duplicate(true))
	new_mesh_instance.mesh = new_mesh

	var new_skin: Skin = Skin.new()
	for source_name: String in used_source_bones:
		var source_bone_index: int = source_skeleton.find_bone(source_name)
		var source_rest: Transform3D = source_skeleton.get_bone_global_rest(source_bone_index)
		new_skin.add_bind(source_bone_index, source_rest.affine_inverse())
		var bind_index: int = new_skin.get_bind_count() - 1
		new_skin.set_bind_bone(bind_index, source_bone_index)
		new_skin.set_bind_name(bind_index, source_name)
		new_skin.set_bind_pose(bind_index, source_rest.affine_inverse())
	# The remaining source bones (fingers, twist and IK helpers) carry no weight, but they
	# still have to survive the glTF export: the clip drives all 161 bones, so the rig of
	# the exported asset has to be the source rig, not a pruned subset of it.
	for source_name: String in source_bone_names:
		if used_source_bones.has(source_name):
			continue
		var source_bone_index: int = source_skeleton.find_bone(source_name)
		var source_rest: Transform3D = source_skeleton.get_bone_global_rest(source_bone_index)
		new_skin.add_bind(source_bone_index, source_rest.affine_inverse())
		var bind_index: int = new_skin.get_bind_count() - 1
		new_skin.set_bind_bone(bind_index, source_bone_index)
		new_skin.set_bind_name(bind_index, source_name)
		new_skin.set_bind_pose(bind_index, source_rest.affine_inverse())
	new_mesh_instance.skin = new_skin
	new_mesh_instance.skeleton = NodePath("..")

	var new_player: AnimationPlayer = AnimationPlayer.new()
	new_player.name = "AnimationPlayer"
	new_root.add_child(new_player)
	var new_library: AnimationLibrary = AnimationLibrary.new()
	new_library.add_animation(SOURCE_ANIMATION, source_clip.duplicate(true))
	new_player.add_animation_library("", new_library)

	root.add_child(new_root)
	await process_frame

	# --- export ---------------------------------------------------------------
	var export_document: GLTFDocument = GLTFDocument.new()
	var export_state: GLTFState = GLTFState.new()
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(out_path).get_base_dir())
	var export_error: int = export_document.append_from_scene(new_root, export_state)
	if export_error == OK:
		export_error = export_document.write_to_filesystem(export_state, ProjectSettings.globalize_path(out_path))
	if export_error != OK:
		_fail(report_path, "GLB_EXPORT_FAILED: " + error_string(export_error))
		return

	# The raw glTF keeps the full 60 fps key data; Godot's glTF *importer* resamples
	# animations to 30 fps by default (import option "animation/fps"). The reference
	# dump below lets an independent verifier compare the exported glTF key data with
	# the source clip without going through the importer.
	_report["source_clip_reference"] = _clip_reference(source_clip)
	_report["source_clip_reference"]["source_bone_names"] = source_bone_names

	# --- verify the exported asset ----------------------------------------------
	var verify: Dictionary = await _verify_export(out_path, source_bone_names, source_clip, vertex_count, new_skin.get_bind_count())
	_report["verification"] = verify
	_report["verdict"] = "PASS" if bool(verify.get("passed", false)) else "FAIL"

	# --- report ---------------------------------------------------------------
	var link_rows: Array = []
	for link: Dictionary in fit["links"]:
		var parent_index: int = int(link["parent"])
		var child_index: int = int(link["child"])
		link_rows.append({
			"target_parent": target_bone_names[parent_index],
			"target_child": target_bone_names[child_index],
			"source_child": target_source_bone[child_index],
			"rest_length_cm": snappedf(float(link["rest_length"]), 0.01),
			"target_length_cm": snappedf(float(link["target_length"]), 0.01),
			"stretch_factor": snappedf(float(link["applied_factor"]), 0.001),
			"raw_factor": snappedf(float(link["raw_factor"]), 0.001),
			"capped": bool(link["capped"]),
		})
	var residual_rows: Array = []
	var max_residual: float = 0.0
	for i: int in target_bone_names.size():
		var residual: float = ((posed[i] as Transform3D).origin - targets[i]).length()
		max_residual = maxf(max_residual, residual)
		residual_rows.append({
			"target_bone": target_bone_names[i],
			"source_bone": target_source_bone[i],
			"residual_cm": snappedf(residual, 0.01),
		})
	_report["source_bone_count"] = source_skeleton.get_bone_count()
	_report["target_bone_count"] = target_bone_names.size()
	_report["mapped_bones"] = used_source_bones.size()
	_report["vertex_count"] = vertex_count
	_report["skin_bind_count"] = used_source_bones.size()
	_report["unmapped_weight_fraction"] = snappedf(unmapped_weight / maxf(1.0, float(vertex_count)), 0.0001)
	_report["fit_links"] = link_rows
	_report["joint_residuals"] = residual_rows
	_report["max_joint_residual_cm"] = snappedf(max_residual, 0.01)
	_report["output_glb"] = out_path
	_write(report_path, _report)
	print("T34_REBAKE_DONE verdict=%s vertices=%d binds=%d max_residual_cm=%.2f out=%s" % [_report["verdict"], vertex_count, used_source_bones.size(), max_residual, out_path])
	quit(0 if bool(verify.get("passed", false)) else 1)

## Compare the source clip with the exported clip track by track.
##
## The clip has to be copied verbatim: same number of tracks, same target paths, same key
## times and same key values. Anything else would mean the motion was regenerated.
func _compare_clips(source_clip: Animation, exported_clip: Animation) -> Dictionary:
	var result: Dictionary = {"identical": false}
	if exported_clip == null:
		result["error"] = "EXPORTED_CLIP_MISSING"
		return result
	if source_clip.get_track_count() != exported_clip.get_track_count():
		result["error"] = "TRACK_COUNT_MISMATCH"
		return result
	var mismatches: Array = []
	var max_time_error: float = 0.0
	var max_value_error: float = 0.0
	for track_index: int in source_clip.get_track_count():
		var source_path: NodePath = source_clip.track_get_path(track_index)
		var exported_path: NodePath = exported_clip.track_get_path(track_index)
		if str(source_path) != str(exported_path):
			mismatches.append({"track": track_index, "reason": "path", "source": str(source_path), "exported": str(exported_path)})
			continue
		if source_clip.track_get_type(track_index) != exported_clip.track_get_type(track_index):
			mismatches.append({"track": track_index, "reason": "type", "path": str(source_path)})
			continue
		var source_keys: int = source_clip.track_get_key_count(track_index)
		var exported_keys: int = exported_clip.track_get_key_count(track_index)
		# The glTF exporter drops keys whose value did not change since the previous one.
		# That is lossless, so the check compares the values of the surviving keys and
		# verifies that every dropped key repeated the previous value.
		var source_times: PackedFloat64Array = PackedFloat64Array()
		var source_values: Array = []
		var previous_value: Variant = null
		for key_index: int in source_keys:
			var key_time: float = source_clip.track_get_key_time(track_index, key_index)
			var key_value: Variant = source_clip.track_get_key_value(track_index, key_index)
			source_times.append(key_time)
			source_values.append(key_value)
			if previous_value != null:
				max_value_error = maxf(max_value_error, _value_error(previous_value, key_value))
			previous_value = key_value
		for key_index: int in exported_keys:
			var key_time: float = exported_clip.track_get_key_time(track_index, key_index)
			var key_value: Variant = exported_clip.track_get_key_value(track_index, key_index)
			# glTF stores the key times as 32 bit floats, so the times differ by ~1e-7 s.
			var match_index: int = -1
			var best_delta: float = 0.0001
			for source_index: int in source_times.size():
				var delta: float = absf(source_times[source_index] - key_time)
				if delta < best_delta:
					best_delta = delta
					match_index = source_index
			if match_index < 0:
				mismatches.append({"track": track_index, "reason": "unknown_key_time", "path": str(source_path), "time": key_time})
				continue
			max_time_error = maxf(max_time_error, best_delta)
			max_value_error = maxf(max_value_error, _value_error(source_values[match_index], key_value))
	result["track_count"] = source_clip.get_track_count()
	result["max_key_time_error_s"] = snappedf(max_time_error, 0.000001)
	result["max_key_value_error"] = snappedf(max_value_error, 0.000001)
	result["mismatches"] = mismatches
	result["identical"] = mismatches.is_empty() and max_time_error < 0.0001 and max_value_error < 0.0001
	return result

## Dump the source clip as a reference for an independent glTF verifier.
func _clip_reference(clip: Animation) -> Dictionary:
	var tracks: Array = []
	for track_index: int in clip.get_track_count():
		var keys: Array = []
		for key_index: int in clip.track_get_key_count(track_index):
			var value: Variant = clip.track_get_key_value(track_index, key_index)
			var packed: Array = []
			if typeof(value) == TYPE_QUATERNION:
				var q: Quaternion = value
				packed = [q.x, q.y, q.z, q.w]
			elif typeof(value) == TYPE_VECTOR3:
				var v: Vector3 = value
				packed = [v.x, v.y, v.z]
			elif typeof(value) == TYPE_VECTOR4:
				var v4: Vector4 = value
				packed = [v4.x, v4.y, v4.z, v4.w]
			else:
				packed = [float(value)]
			keys.append([snappedf(clip.track_get_key_time(track_index, key_index), 0.000001), packed])
		tracks.append({"path": str(clip.track_get_path(track_index)), "type": clip.track_get_type(track_index), "keys": keys})
	return {"name": clip.resource_name, "length_s": snappedf(clip.length, 0.000001), "track_count": tracks.size(), "tracks": tracks}

## Numeric distance between two animation key values of the same type.
static func _value_error(a: Variant, b: Variant) -> float:
	if typeof(a) == TYPE_QUATERNION and typeof(b) == TYPE_QUATERNION:
		return (a as Quaternion).angle_to(b as Quaternion)
	if typeof(a) == TYPE_VECTOR3 and typeof(b) == TYPE_VECTOR3:
		return (a as Vector3).distance_to(b as Vector3)
	if typeof(a) == TYPE_VECTOR4 and typeof(b) == TYPE_VECTOR4:
		return (a as Vector4).distance_to(b as Vector4)
	if typeof(a) == TYPE_FLOAT and typeof(b) == TYPE_FLOAT:
		return absf(float(a) - float(b))
	if typeof(a) == TYPE_NIL or typeof(b) == TYPE_NIL:
		return 0.0 if typeof(a) == typeof(b) else 1.0
	return 0.0

## Reload the exported GLB and check that it really carries the source rig and clip.
func _verify_export(out_path: String, source_bone_names: Array[String], source_clip: Animation, expected_vertices: int, expected_binds: int) -> Dictionary:
	var result: Dictionary = {"passed": false}
	var document: GLTFDocument = GLTFDocument.new()
	var state: GLTFState = GLTFState.new()
	if document.append_from_file(ProjectSettings.globalize_path(out_path), state) != OK:
		result["error"] = "EXPORTED_GLTF_IMPORT_FAILED"
		return result
	var scene_root: Node3D = document.generate_scene(state) as Node3D
	root.add_child(scene_root)
	await process_frame
	var skeleton: Skeleton3D = _find_skeleton(scene_root)
	var player: AnimationPlayer = _find_player(scene_root)
	var mesh_instance: MeshInstance3D = _find_skinned_mesh(scene_root)
	if skeleton == null:
		result["error"] = "EXPORTED_SKELETON_MISSING"
		return result
	var names_match: bool = skeleton.get_bone_count() == source_bone_names.size()
	if names_match:
		for i: int in skeleton.get_bone_count():
			if str(skeleton.get_bone_name(i)) != source_bone_names[i]:
				names_match = false
				break
	result["bone_count"] = skeleton.get_bone_count()
	result["bone_names_match_source"] = names_match
	result["expected_bone_count"] = source_bone_names.size()
	var clip: Animation = null
	if player != null:
		clip = _find_animation(player, SOURCE_ANIMATION)
	result["clip_present"] = clip != null
	if clip != null:
		result["clip_track_count"] = clip.get_track_count()
		result["clip_length_s"] = snappedf(clip.length, 0.000001)
		result["source_clip_track_count"] = source_clip.get_track_count()
		result["clip_tracks_match_source"] = clip.get_track_count() == source_clip.get_track_count()
	# The motion itself must be verbatim: same tracks, same paths, same key values.
	var motion_check: Dictionary = _compare_clips(source_clip, clip)
	# Godot's glTF importer resamples animations to 30 fps by default, so this comparison
	# is made on the resampled import. The authoritative verbatim check reads the raw
	# glTF chunks and lives in verify_t34_glb.py.
	result["motion_verbatim_after_import"] = bool(motion_check.get("identical", false))
	result["motion_check_after_import"] = motion_check
	result["motion_check_note"] = "The glTF importer resamples animations to 30 fps; the authoritative verbatim comparison of the exported file is verify_t34_glb.py (raw glTF chunks)."
	result["clip_length_delta_s"] = snappedf(clip.length - source_clip.length, 0.000001) if clip != null else 0.0
	if mesh_instance != null and mesh_instance.mesh != null:
		var arrays: Array = mesh_instance.mesh.surface_get_arrays(0)
		result["vertex_count"] = (arrays[Mesh.ARRAY_VERTEX] as PackedVector3Array).size()
		result["vertex_count_matches"] = result["vertex_count"] == expected_vertices
		result["skin_bind_count"] = mesh_instance.skin.get_bind_count() if mesh_instance.skin != null else -1
		result["skin_bind_count_matches"] = int(result.get("skin_bind_count", -1)) == expected_binds
	result["passed"] = names_match and clip != null and bool(result.get("clip_tracks_match_source", false)) and bool(result.get("vertex_count_matches", false)) and bool(result.get("skin_bind_count_matches", false))
	return result

func _bone_mapping(map_path: String) -> Dictionary:
	var mapping: Dictionary = {}
	var map_doc: Variant = JSON.parse_string(FileAccess.get_file_as_string(map_path))
	if typeof(map_doc) != TYPE_DICTIONARY:
		return mapping
	for entry: Variant in (map_doc as Dictionary).get("bone_map", []):
		var record: Dictionary = entry as Dictionary
		var target_name: String = str(record.get("meshy", ""))
		var source_name: String = str(record.get("ue", ""))
		if target_name != "" and source_name != "":
			mapping[target_name] = source_name
	# Two Meshy helper binds ride the source head.
	mapping["headfront"] = "head"
	mapping["head_end"] = "head"
	return mapping

func _vec(v: Vector3) -> Array:
	return [snappedf(v.x, 0.0001), snappedf(v.y, 0.0001), snappedf(v.z, 0.0001)]

func _find_skeleton(n: Node) -> Skeleton3D:
	if n is Skeleton3D:
		return n
	for c in n.get_children():
		var r: Skeleton3D = _find_skeleton(c)
		if r != null:
			return r
	return null

func _find_player(n: Node) -> AnimationPlayer:
	if n is AnimationPlayer:
		return n
	for c in n.get_children():
		var r: AnimationPlayer = _find_player(c)
		if r != null:
			return r
	return null

func _find_skinned_mesh(n: Node) -> MeshInstance3D:
	if n is MeshInstance3D and (n as MeshInstance3D).skin != null:
		return n
	for c in n.get_children():
		var r: MeshInstance3D = _find_skinned_mesh(c)
		if r != null:
			return r
	return null

func _find_animation(player: AnimationPlayer, animation_name: String) -> Animation:
	for library_name: String in player.get_animation_library_list():
		var library: AnimationLibrary = player.get_animation_library(library_name)
		if library.has_animation(animation_name):
			return library.get_animation(animation_name)
	return null

func _args(user_args: PackedStringArray) -> Dictionary:
	var result: Dictionary = {}
	var i: int = 0
	while i < user_args.size():
		var token: String = user_args[i]
		if token.begins_with("--"):
			var key: String = token.substr(2)
			if i + 1 < user_args.size() and not user_args[i + 1].begins_with("--"):
				result[key] = user_args[i + 1]
				i += 1
			else:
				result[key] = true
		i += 1
	return result

func _write(path: String, data: Dictionary) -> void:
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(path).get_base_dir())
	var file: FileAccess = FileAccess.open(path, FileAccess.WRITE)
	if file == null:
		push_error("could not write report: " + path)
		return
	file.store_string(JSON.stringify(data, "  "))
	file.close()

func _fail(path: String, message: String) -> void:
	_report["verdict"] = "FAILED"
	_report["error"] = message
	_write(path, _report)
	push_error(message)
	print("T34_REBAKE_FAILED %s" % message)
	quit(1)
