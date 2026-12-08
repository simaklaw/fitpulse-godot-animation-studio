#!/usr/bin/env -S godot --headless --script
## Diagnostic-only in-memory Skin rebind from the Meshy v2 mesh to the AnimStack skeleton.
##
## Requires a real renderer. Godot's --headless display driver forces the dummy
## rasterizer, where every RenderingServer skeleton RID is invalid, so no Skin can
## ever be registered and bake_mesh_from_current_skeleton_pose() always fails with
## "The source mesh must have its skin registered with a valid skeleton.".
## Run it like the other 3D workflows in this repository:
##   xvfb-run -a godot --path . --display-driver x11 --rendering-method gl_compatibility --script ...
##
## Nothing on disk is modified: the Meshy GLB, the AnimStack scene, the bone map and
## every production asset are only read. The rebind lives in memory and is discarded.
##
## Godot 4.7 skinning convention (scene/3d/skeleton_3d.cpp):
##   rs->skeleton_bone_set_transform(skeleton, i, bone_global_pose_local * skin_bind_pose)
## so a bind pose maps mesh space into the bone rest space of the driving skeleton.
## The source AnimStack skeleton is in metres, the Meshy skeleton is in centimetres,
## therefore every conversion between the two spaces is explicit here.
extends SceneTree

const SOURCE_SCENE_PATH := "res://assets sport/AS_Calisthenics_001_Squats.FBX-15535a030ec924b9640a07499c98abc9.scn"
const TARGET_GLB_PATH := "characters/meshy/intake/meshy_v2_rigged_candidate_with_running.glb"
const BONE_MAP_PATH := "animation-pipeline/reports/meshy_v2_bone_map.json"
const ANIMATION_NAME := "Unreal Take"
const RebindMath = preload("res://animation-pipeline/tools/t33_rebind_math.gd")
const UNIT_SOURCE_TO_TARGET := 100.0
const SAMPLE_FRACTIONS: Array[float] = [0.0, 0.125, 0.25, 0.375, 0.5, 0.625, 0.75, 0.875, 1.0]
const VIEWPORT_SIZE := Vector2i(720, 720)
const CAMERA_FOV_DEG := 40.0
const BACKGROUND_COLOR := Color(0.12, 0.14, 0.17, 1.0)
const REST_POS_TOLERANCE_CM := 0.001
const RIG_POSITION_TOLERANCE_CM := 12.0
const RIG_ORIENTATION_TOLERANCE_DEG := 25.0
const RIG_LENGTH_TOLERANCE := 0.25
const ANIMATION_MOTION_MIN_CM := 5.0
# A rebind that re-poses the Meshy mesh by more than this is not usable as a character:
# the geometry is torn between the driving bones (the two rigs rest in different poses).
const REST_RESHAPE_TOLERANCE_CM := 5.0

var _report: Dictionary = {}
var _stages: Dictionary = {}
var _source_skeleton: Skeleton3D
var _source_player: AnimationPlayer
var _target_skeleton: Skeleton3D
var _target_mesh: MeshInstance3D
var _source_clip: Animation
var _original_skin: Skin
var _original_vertices: PackedVector3Array
var _rebound_vertices: PackedVector3Array
var _hand_vertex_ids: Array[int] = []
var _foot_vertex_ids: Array[int] = []
var _camera: Camera3D
var _frames_dir: String = ""
var _last_vertices: PackedVector3Array = PackedVector3Array()

func _initialize() -> void:
	call_deferred("_run")

func _run() -> void:
	var args: Dictionary = _args(OS.get_cmdline_user_args())
	_report = {
		"schema_version": 2,
		"task": "T3.3_DIAGNOSTIC_IN_MEMORY_SKIN_REBIND",
		"read_only": true,
		"production_asset_created": false,
		"source_scene_modified": false,
		"target_glb_modified": false,
		"original_skin_resource_modified": false,
		"source_animation": ANIMATION_NAME,
		"unit_convention": "source skeleton metres, Meshy skeleton centimetres, factor %s" % UNIT_SOURCE_TO_TARGET,
		"stages": {}
	}
	_stages = {}

	if not await _load_assets(args):
		_finish(false)
		return

	var registration: Dictionary = await _stage_skin_registration()
	_stages["skin_registration"] = registration
	if not bool(registration.get("passed", false)):
		_finish(false)
		return

	var mapping: Dictionary = _bone_mapping()
	var root_alignment: Transform3D = _root_alignment()
	_stages["rig_compatibility"] = _stage_rig_compatibility(mapping, root_alignment)

	var rebind: Dictionary = await _rebind(mapping, root_alignment)
	if not bool(rebind.get("ok", false)):
		_stages["rest_rebind"] = {"passed": false, "error": str(rebind.get("error", "REBIND_FAILED"))}
		_finish(false)
		return
	_stages["rest_rebind"] = rebind.get("stage", {})

	_stages["animated_deformation"] = await _stage_animated_deformation()
	_stages["visual_review"] = {
		"passed": false,
		"verdict": "PENDING_HUMAN_REVIEW",
		"note": "PNG frames are evidence only. human_approved is set by the owner after visual inspection."
	}
	_report["stages"] = _stages
	_finish(_overall_passed())

# --- assets ----------------------------------------------------------------

func _load_assets(args: Dictionary) -> bool:
	var source_path: String = str(args.get("pack", SOURCE_SCENE_PATH))
	var target_path: String = str(args.get("target", TARGET_GLB_PATH))
	var map_path: String = str(args.get("map", BONE_MAP_PATH))
	_frames_dir = str(args.get("frames-dir", "out/t33_frames"))
	_report["report_path"] = str(args.get("report", "out/t33_rebind_rest_validation.json"))

	var source_scene: PackedScene = load(source_path) as PackedScene
	if source_scene == null:
		_push_failure("SOURCE_SCENE_LOAD_FAILED: " + source_path)
		return false
	var source_root: Node3D = source_scene.instantiate() as Node3D
	if source_root == null:
		_push_failure("SOURCE_ROOT_NOT_NODE3D")
		return false
	root.add_child(source_root)
	_source_skeleton = _find_skeleton(source_root)
	_source_player = _find_player(source_root)
	if _source_skeleton == null or _source_player == null:
		_push_failure("SOURCE_SKELETON_OR_ANIMATION_PLAYER_MISSING")
		return false
	_source_clip = _find_animation(_source_player, ANIMATION_NAME)
	if _source_clip == null:
		_push_failure("SOURCE_ANIMATION_CLIP_MISSING: " + ANIMATION_NAME)
		return false

	var document: GLTFDocument = GLTFDocument.new()
	var state: GLTFState = GLTFState.new()
	if document.append_from_file(ProjectSettings.globalize_path(target_path), state) != OK:
		_push_failure("TARGET_GLTF_IMPORT_FAILED: " + target_path)
		return false
	var target_root: Node3D = document.generate_scene(state) as Node3D
	if target_root == null:
		_push_failure("TARGET_GLTF_SCENE_GENERATION_FAILED")
		return false
	root.add_child(target_root)
	await process_frame

	_target_skeleton = _find_skeleton(target_root)
	_target_mesh = _find_skinned_mesh(target_root)
	if _target_skeleton == null or _target_mesh == null:
		_push_failure("TARGET_SKELETON_OR_SKINNED_MESH_MISSING")
		return false
	if _target_mesh.skin == null or _target_mesh.mesh == null:
		_push_failure("TARGET_MESH_SKIN_RESOURCE_MISSING")
		return false
	_original_skin = _target_mesh.skin
	_report["source_skeleton_bone_count"] = _source_skeleton.get_bone_count()
	_report["target_skeleton_bone_count"] = _target_skeleton.get_bone_count()
	_report["source_animation_length_s"] = _source_clip.length
	_report["source_animation_track_count"] = _source_clip.get_track_count()
	return true

# --- stage 1: skin registration --------------------------------------------

func _stage_skin_registration() -> Dictionary:
	var stage: Dictionary = {"passed": false, "verdict": "FAIL"}
	_target_mesh.skeleton = _target_mesh.get_path_to(_target_skeleton)
	await process_frame
	if _target_mesh.get_node_or_null(_target_mesh.skeleton) != _target_skeleton:
		stage["error"] = "TARGET_SKELETON_PATH_DID_NOT_RESOLVE"
		return stage
	var registered: SkinReference = _target_skeleton.register_skin(_original_skin)
	_target_skeleton.force_update_all_bone_transforms()
	await process_frame
	await process_frame
	var rid: RID = RID()
	if registered != null:
		rid = registered.get_skeleton()
	var bone_count: int = -1
	if rid.is_valid():
		bone_count = RenderingServer.skeleton_get_bone_count(rid)
	stage["mesh_path"] = str(_target_mesh.get_path())
	stage["skeleton_path"] = str(_target_mesh.skeleton)
	stage["skeleton_node_bone_count"] = _target_skeleton.get_bone_count()
	stage["skin_bind_count"] = _original_skin.get_bind_count()
	stage["skin_reference_is_null"] = registered == null
	stage["skin_reference_rid_valid"] = rid.is_valid()
	stage["rendering_server_bone_count"] = bone_count
	stage["expected_rendering_server_bone_count"] = _original_skin.get_bind_count()
	if registered == null or not rid.is_valid():
		stage["error"] = "TARGET_SKIN_REFERENCE_RID_INVALID"
		stage["hint"] = "Godot --headless forces the dummy rasterizer, where RenderingServer skeleton RIDs are invalid. Run this step under xvfb-run with --display-driver x11 --rendering-method gl_compatibility."
		return stage
	if bone_count <= 0 or bone_count < _original_skin.get_bind_count():
		stage["error"] = "TARGET_RENDERING_SERVER_SKELETON_BONE_COUNT_INVALID"
		return stage
	var original_baked: ArrayMesh = _target_mesh.bake_mesh_from_current_skeleton_pose()
	if original_baked == null:
		stage["error"] = "ORIGINAL_REST_BAKE_FAILED"
		return stage
	_original_vertices = _collect_vertices(original_baked)
	if _original_vertices.is_empty():
		stage["error"] = "ORIGINAL_REST_BAKE_HAS_NO_VERTICES"
		return stage
	stage["original_vertex_count"] = _original_vertices.size()
	stage["passed"] = true
	stage["verdict"] = "PASS"
	return stage

# --- rig compatibility ------------------------------------------------------

func _bone_mapping() -> Dictionary:
	var map_doc: Variant = JSON.parse_string(FileAccess.get_file_as_string(BONE_MAP_PATH))
	var mapping: Dictionary = {}
	if typeof(map_doc) != TYPE_DICTIONARY:
		return mapping
	for entry: Variant in (map_doc as Dictionary).get("bone_map", []):
		var record: Dictionary = entry as Dictionary
		var target_name: String = str(record.get("meshy", ""))
		var source_name: String = str(record.get("ue", ""))
		if target_name != "" and source_name != "":
			mapping[target_name] = source_name
	# Two Meshy helper binds have no independent motion; they ride the source head.
	mapping["headfront"] = "head"
	mapping["head_end"] = "head"
	return mapping

func _root_alignment() -> Transform3D:
	var hips: int = _target_skeleton.find_bone("Hips")
	var pelvis: int = _source_skeleton.find_bone("pelvis")
	var hips_rest: Transform3D = _target_skeleton.get_bone_global_rest(hips)
	var pelvis_rest: Transform3D = _source_skeleton.get_bone_global_rest(pelvis)
	var rotation: Basis = hips_rest.basis.orthonormalized() * pelvis_rest.basis.orthonormalized().inverse()
	var origin: Vector3 = hips_rest.origin - rotation * (pelvis_rest.origin * UNIT_SOURCE_TO_TARGET)
	return Transform3D(rotation, origin)

func _stage_rig_compatibility(mapping: Dictionary, root_alignment: Transform3D) -> Dictionary:
	var current: Dictionary = _bone_residuals(mapping, root_alignment)
	var alternative: Dictionary = mapping.duplicate(true)
	alternative.erase("Spine02")
	alternative.erase("Spine01")
	alternative.erase("Spine")
	alternative["Spine02"] = "spine_01"
	alternative["Spine01"] = "spine_04"
	alternative["Spine"] = "spine_05"
	var candidate: Dictionary = _bone_residuals(alternative, root_alignment)
	var worst_position: float = float(current.get("max_position_delta_cm", 0.0))
	var worst_orientation: float = float(current.get("max_orientation_delta_deg", 0.0))
	var worst_length: float = float(current.get("max_length_ratio_deviation", 0.0))
	var passed: bool = worst_position <= RIG_POSITION_TOLERANCE_CM and worst_orientation <= RIG_ORIENTATION_TOLERANCE_DEG and worst_length <= RIG_LENGTH_TOLERANCE
	return {
		"passed": passed,
		"verdict": "PASS" if passed else "REVIEW",
		"unit": "centimetres / degrees",
		"current_bone_map": current,
		"track_preserving_spine_candidate": candidate,
		"note": "Bone map is not modified by this diagnostic. The candidate is reported for the owner to decide."
	}

func _bone_residuals(mapping: Dictionary, root_alignment: Transform3D) -> Dictionary:
	var rows: Array = []
	var max_position: float = 0.0
	var sum_position: float = 0.0
	var max_orientation: float = 0.0
	var max_length: float = 0.0
	for target_name: String in mapping.keys():
		var source_name: String = str(mapping[target_name])
		var target_index: int = _target_skeleton.find_bone(target_name)
		var source_index: int = _source_skeleton.find_bone(source_name)
		if target_index < 0 or source_index < 0:
			continue
		var target_rest: Transform3D = _target_skeleton.get_bone_global_rest(target_index)
		var source_rest: Transform3D = _source_skeleton.get_bone_global_rest(source_index)
		var aligned_position: Vector3 = root_alignment * (source_rest.origin * UNIT_SOURCE_TO_TARGET)
		var position_delta: float = aligned_position.distance_to(target_rest.origin)
		var aligned_basis: Basis = root_alignment.basis.orthonormalized() * source_rest.basis.orthonormalized()
		var orientation_delta: float = rad_to_deg(aligned_basis.get_rotation_quaternion().angle_to(target_rest.basis.orthonormalized().get_rotation_quaternion()))
		var source_length: float = 0.0
		var target_length: float = 0.0
		var source_parent: int = _source_skeleton.get_bone_parent(source_index)
		if source_parent >= 0:
			source_length = (source_rest.origin - _source_skeleton.get_bone_global_rest(source_parent).origin).length() * UNIT_SOURCE_TO_TARGET
		var target_parent: int = _target_skeleton.get_bone_parent(target_index)
		if target_parent >= 0:
			target_length = (target_rest.origin - _target_skeleton.get_bone_global_rest(target_parent).origin).length()
		var ratio: float = 0.0
		if target_length > 0.0001:
			ratio = source_length / target_length
		rows.append({
			"meshy_bone": target_name,
			"source_bone": source_name,
			"aligned_source_position_cm": _vec(aligned_position),
			"meshy_position_cm": _vec(target_rest.origin),
			"position_delta_cm": snappedf(position_delta, 0.001),
			"orientation_delta_deg": snappedf(orientation_delta, 0.01),
			"source_segment_cm": snappedf(source_length, 0.01),
			"meshy_segment_cm": snappedf(target_length, 0.01),
			"segment_ratio": snappedf(ratio, 0.001)
		})
		max_position = maxf(max_position, position_delta)
		sum_position += position_delta
		max_orientation = maxf(max_orientation, orientation_delta)
		if ratio > 0.0001:
			max_length = maxf(max_length, absf(ratio - 1.0))
	return {
		"bone_count": rows.size(),
		"max_position_delta_cm": snappedf(max_position, 0.001),
		"mean_position_delta_cm": snappedf(sum_position / float(maxi(rows.size(), 1)), 0.001),
		"max_orientation_delta_deg": snappedf(max_orientation, 0.01),
		"max_length_ratio_deviation": snappedf(max_length, 0.001),
		"bones": rows
	}

# --- stage 2: rest rebind ---------------------------------------------------

func _rebind(mapping: Dictionary, root_alignment: Transform3D) -> Dictionary:
	var result: Dictionary = {"ok": false}
	var rebind_skin: Skin = _original_skin.duplicate(true) as Skin
	if rebind_skin == null:
		result["error"] = "SKIN_DUPLICATION_FAILED"
		return result
	var records: Array = []
	var unresolved: Array[String] = []
	for bind_index: int in rebind_skin.get_bind_count():
		var target_index: int = rebind_skin.get_bind_bone(bind_index)
		var target_name: String = ""
		if target_index >= 0 and target_index < _target_skeleton.get_bone_count():
			target_name = str(_target_skeleton.get_bone_name(target_index))
		if target_name == "":
			unresolved.append("bind_%d_target_index_%d" % [bind_index, target_index])
			continue
		var source_name: String = str(mapping.get(target_name, ""))
		var source_index: int = _source_skeleton.find_bone(source_name)
		if source_index < 0:
			unresolved.append("%s->%s" % [target_name, source_name])
			continue
		var source_rest: Transform3D = _source_skeleton.get_bone_global_rest(source_index)
		var target_rest: Transform3D = _target_skeleton.get_bone_global_rest(target_index)
		var original_bind: Transform3D = _original_skin.get_bind_pose(bind_index)
		# Godot composes: bone_global_pose_local * bind_pose. The bind pose therefore has
		# to map mesh space into the driving skeleton bone space, expressed in the source
		# skeleton units (metres): mesh metres -> Meshy bone cm -> root alignment -> metres.
		var bind_result: Dictionary = RebindMath.calculate_rebind_bind_pose(source_rest, target_rest, original_bind, root_alignment, UNIT_SOURCE_TO_TARGET)
		if not bool(bind_result.get("ok", false)):
			unresolved.append("%s->%s (%s)" % [target_name, source_name, str(bind_result.get("error", "BIND_FAILED"))])
			continue
		var new_bind: Transform3D = bind_result["bind_pose"]
		rebind_skin.set_bind_bone(bind_index, source_index)
		rebind_skin.set_bind_name(bind_index, StringName(source_name))
		rebind_skin.set_bind_pose(bind_index, new_bind)
		records.append({
			"bind_index": bind_index,
			"meshy_bone": target_name,
			"source_bone": source_name,
			"bind_determinant": new_bind.basis.determinant()
		})
	if not unresolved.is_empty():
		result["error"] = "UNRESOLVED_BINDS: " + JSON.stringify(unresolved)
		return result
	if records.size() != rebind_skin.get_bind_count():
		result["error"] = "INCOMPLETE_BIND_TABLE"
		return result

	# The rebound drives the Meshy geometry from the source skeleton, whose poses are in
	# metres, so the mesh instance keeps a unit world scale instead of the Meshy 0.01.
	_target_mesh.reparent(root, true)
	_target_mesh.global_transform = Transform3D.IDENTITY
	_target_mesh.skin = rebind_skin
	_target_mesh.skeleton = _target_mesh.get_path_to(_source_skeleton)
	await process_frame
	_target_mesh.force_update_transform()
	_source_skeleton.force_update_all_bone_transforms()
	await process_frame
	await process_frame

	var reference: SkinReference = _target_mesh.get_skin_reference()
	var rid: RID = RID()
	if reference != null:
		rid = reference.get_skeleton()
	if not rid.is_valid():
		result["error"] = "REBOUND_SKIN_REFERENCE_RID_INVALID"
		return result
	var bone_count: int = RenderingServer.skeleton_get_bone_count(rid)
	if bone_count < rebind_skin.get_bind_count():
		result["error"] = "REBOUND_RENDERING_SERVER_BONE_COUNT_INVALID"
		return result

	var baked: ArrayMesh = _target_mesh.bake_mesh_from_current_skeleton_pose()
	if baked == null:
		result["error"] = "REBOUND_REST_BAKE_FAILED"
		return result
	_rebound_vertices = _collect_vertices(baked)
	if _rebound_vertices.size() != _original_vertices.size():
		result["error"] = "REST_BAKE_VERTEX_COUNT_MISMATCH"
		return result
	# The Meshy rest bake is in centimetres (its own skin space), the rebound bake is in
	# metres (source skeleton space). Compare them in one unit.
	var rebound_in_cm: PackedVector3Array = PackedVector3Array()
	for vertex: Vector3 in _rebound_vertices:
		rebound_in_cm.append(vertex * UNIT_SOURCE_TO_TARGET)
	var comparison: Dictionary = _compare(_original_vertices, rebound_in_cm)
	_collect_region_vertices()
	var stage: Dictionary = {
		"passed": true,
		"verdict": "PASS",
		"bind_count": records.size(),
		"rendering_server_bone_count": bone_count,
		"vertex_count": _rebound_vertices.size(),
		"rest_reshaping_vs_meshy_rest_cm": comparison,
		"note": "The Meshy rest shape is re-posed onto the source rig by design; the numbers above are that reshaping, not a pass/fail gate.",
		"mapped_bind_records": records
	}
	# The bind table itself must be numerically sound.
	var max_determinant_error: float = 0.0
	for record: Dictionary in records:
		var determinant: float = absf(float(record.get("bind_determinant", 0.0)))
		if determinant < 0.000001:
			max_determinant_error = 1.0
	stage["bind_determinant_sane"] = max_determinant_error < 0.5
	if not bool(stage["bind_determinant_sane"]):
		stage["passed"] = false
		stage["verdict"] = "FAIL"
	# The bind table can be numerically perfect and still be useless as a character:
	# the source rig rests in a different pose than the Meshy rig, so re-posing the Meshy
	# mesh onto the source rig tears the surface between the driving bones.
	var reshape_max: float = float(comparison.get("max", 0.0))
	var reshape_usable: bool = reshape_max <= REST_RESHAPE_TOLERANCE_CM
	stage["geometry_usable"] = reshape_usable
	stage["rest_reshape_tolerance_cm"] = REST_RESHAPE_TOLERANCE_CM
	if not reshape_usable:
		stage["verdict"] = "MECHANISM_OK_CHARACTER_REJECTED"
		stage["note"] = "The bind table and the animation transfer are numerically correct, but the Meshy mesh is re-posed onto the source rig by %.2f cm (tolerance %.2f cm). The two rigs rest in different poses (T-pose Meshy vs A-pose AnimStack, orientation deltas up to 179 deg), so the surface is torn between the driving bones. A static bind cannot carry the per-bone swing/twist conversion that the T3.2 retarget path applies; use the retarget path for the character." % [reshape_max, REST_RESHAPE_TOLERANCE_CM]
	result["ok"] = bool(stage["passed"])
	result["stage"] = stage
	return result

func _collect_region_vertices() -> void:
	_hand_vertex_ids.clear()
	_foot_vertex_ids.clear()
	var hand_bind: int = -1
	var foot_bind: int = -1
	for bind_index: int in _original_skin.get_bind_count():
		var target_index: int = _original_skin.get_bind_bone(bind_index)
		if target_index < 0:
			continue
		var bone_name: String = str(_target_skeleton.get_bone_name(target_index))
		if bone_name == "LeftHand":
			hand_bind = bind_index
		elif bone_name == "LeftFoot":
			foot_bind = bind_index
	if hand_bind < 0 and foot_bind < 0:
		return
	var arrays: Array = _target_mesh.mesh.surface_get_arrays(0)
	var bones: PackedInt32Array = arrays[Mesh.ARRAY_BONES]
	var weights: PackedFloat32Array = arrays[Mesh.ARRAY_WEIGHTS]
	for vertex_index: int in _original_vertices.size():
		var best: int = 0
		var best_weight: float = 0.0
		for slot: int in 4:
			var weight: float = weights[vertex_index * 4 + slot]
			if weight > best_weight:
				best_weight = weight
				best = bones[vertex_index * 4 + slot]
		if best_weight <= 0.5:
			continue
		if best == hand_bind:
			_hand_vertex_ids.append(vertex_index)
		elif best == foot_bind:
			_foot_vertex_ids.append(vertex_index)

# --- stage 3: animated deformation -----------------------------------------

func _stage_animated_deformation() -> Dictionary:
	var samples: Array = []
	var clip_length: float = _source_clip.length
	var base_hand: Vector3 = Vector3.ZERO
	var base_foot: Vector3 = Vector3.ZERO
	var base_source_hand: Vector3 = Vector3.ZERO
	var base_source_foot: Vector3 = Vector3.ZERO
	var first: bool = true
	var max_motion: float = 0.0
	var hand_match: Array = []
	for fraction: float in SAMPLE_FRACTIONS:
		var time_s: float = fraction * clip_length
		_source_player.play(ANIMATION_NAME)
		_source_player.seek(time_s, true)
		_source_player.advance(0.0)
		_source_skeleton.force_update_all_bone_transforms()
		await process_frame
		await process_frame
		var baked: ArrayMesh = _target_mesh.bake_mesh_from_current_skeleton_pose()
		if baked == null:
			samples.append({"time_s": snappedf(time_s, 0.001), "bake": "FAILED"})
			continue
		var vertices: PackedVector3Array = _collect_vertices(baked)
		_last_vertices = vertices
		var motion: Dictionary = _compare(_rebound_vertices, vertices)
		var motion_max_cm: float = float(motion.get("max", 0.0)) * UNIT_SOURCE_TO_TARGET
		var motion_rms_cm: float = float(motion.get("rms", 0.0)) * UNIT_SOURCE_TO_TARGET
		max_motion = maxf(max_motion, motion_max_cm)
		var hand_center: Vector3 = _centroid(vertices, _hand_vertex_ids)
		var foot_center: Vector3 = _centroid(vertices, _foot_vertex_ids)
		var source_hand: Vector3 = _source_bone_world("hand_l")
		var source_foot: Vector3 = _source_bone_world("foot_l")
		if first:
			base_hand = hand_center
			base_foot = foot_center
			base_source_hand = source_hand
			base_source_foot = source_foot
			first = false
		var source_hand_delta: Vector3 = (source_hand - base_source_hand) * UNIT_SOURCE_TO_TARGET
		var source_foot_delta: Vector3 = (source_foot - base_source_foot) * UNIT_SOURCE_TO_TARGET
		var hand_delta: Vector3 = (hand_center - base_hand) * UNIT_SOURCE_TO_TARGET
		var foot_delta: Vector3 = (foot_center - base_foot) * UNIT_SOURCE_TO_TARGET
		hand_match.append({
			"time_s": snappedf(time_s, 0.001),
			"source_hand_delta_cm": _vec(source_hand_delta),
			"meshy_hand_delta_cm": _vec(hand_delta),
			"source_foot_delta_cm": _vec(source_foot_delta),
			"meshy_foot_delta_cm": _vec(foot_delta)
		})
		var sample: Dictionary = {
			"time_s": snappedf(time_s, 0.001),
			"vertex_count": vertices.size(),
			"max_delta_vs_rest_cm": snappedf(motion_max_cm, 0.001),
			"rms_delta_vs_rest_cm": snappedf(motion_rms_cm, 0.001)
		}
		samples.append(sample)
		if _frames_dir != "":
			var path: String = await _save_frame(time_s)
			sample["frame_png"] = path
	var moved: bool = max_motion >= ANIMATION_MOTION_MIN_CM
	var hand_follows: bool = _hand_follows_source(hand_match)
	return {
		"passed": moved and hand_follows,
		"verdict": "PASS" if (moved and hand_follows) else "REVIEW",
		"clip": ANIMATION_NAME,
		"clip_length_s": clip_length,
		"max_vertex_motion_cm": snappedf(max_motion, 0.001),
		"motion_detected": moved,
		"hand_tracks_source": hand_follows,
		"samples": samples,
		"joint_tracking": hand_match
	}

func _hand_follows_source(rows: Array) -> bool:
	if rows.is_empty():
		return false
	var worst_ratio: float = 0.0
	for row: Dictionary in rows:
		var source: Vector3 = _vec_to_vector3(row.get("source_hand_delta_cm", []))
		var meshy: Vector3 = _vec_to_vector3(row.get("meshy_hand_delta_cm", []))
		var source_length: float = source.length()
		if source_length < 5.0:
			continue
		var ratio: float = meshy.length() / source_length
		if ratio < 1.0:
			ratio = 1.0 / ratio
		worst_ratio = maxf(worst_ratio, ratio)
	return worst_ratio <= 2.5

# --- rendering --------------------------------------------------------------

func _setup_viewport() -> void:
	# The rebound mesh has to stay where it is: reparenting it would invalidate the
	# MeshInstance3D skin reference that points at the source skeleton.
	root.size = VIEWPORT_SIZE
	var environment: Environment = Environment.new()
	environment.background_mode = Environment.BG_COLOR
	environment.background_color = BACKGROUND_COLOR
	environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	environment.ambient_light_color = Color(0.6, 0.6, 0.6)
	var world_environment: WorldEnvironment = WorldEnvironment.new()
	world_environment.environment = environment
	root.add_child(world_environment)
	var sun: DirectionalLight3D = DirectionalLight3D.new()
	sun.rotation_degrees = Vector3(-45, -30, 0)
	sun.light_energy = 1.5
	root.add_child(sun)
	_camera = Camera3D.new()
	_camera.fov = CAMERA_FOV_DEG
	root.add_child(_camera)
	_camera.current = true

func _save_frame(time_s: float) -> String:
	if _camera == null:
		_setup_viewport()
	_update_camera()
	await process_frame
	await RenderingServer.frame_post_draw
	var image: Image = root.get_texture().get_image()
	if image == null or image.is_empty():
		return ""
	var directory: String = _frames_dir
	if not DirAccess.dir_exists_absolute(ProjectSettings.globalize_path(directory)):
		DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(directory))
	var file_name: String = "%s/frame_%05.0fms.png" % [directory, time_s * 1000.0]
	var error: int = image.save_png(ProjectSettings.globalize_path(file_name))
	if error != OK:
		return ""
	return file_name

func _update_camera() -> void:
	# Frame the deformed character from its own bounds so no limb is cropped.
	if _last_vertices.is_empty():
		return
	var minimum: Vector3 = _last_vertices[0]
	var maximum: Vector3 = _last_vertices[0]
	for vertex: Vector3 in _last_vertices:
		minimum = Vector3(minf(minimum.x, vertex.x), minf(minimum.y, vertex.y), minf(minimum.z, vertex.z))
		maximum = Vector3(maxf(maximum.x, vertex.x), maxf(maximum.y, vertex.y), maxf(maximum.z, vertex.z))
	var center: Vector3 = (minimum + maximum) * 0.5
	var height: float = maxf(maximum.y - minimum.y, 0.5)
	var distance: float = height * 1.9
	_camera.global_position = center + Vector3(0.0, 0.0, 1.0).normalized() * distance
	_camera.look_at(center, Vector3.UP)

# --- helpers ----------------------------------------------------------------

func _compare(a: PackedVector3Array, b: PackedVector3Array) -> Dictionary:
	if a.size() != b.size():
		return {"error": "count mismatch", "a": a.size(), "b": b.size()}
	var max_delta: float = 0.0
	var sum_squared: float = 0.0
	for index: int in a.size():
		var delta: float = a[index].distance_to(b[index])
		max_delta = maxf(max_delta, delta)
		sum_squared += delta * delta
	return {
		"max": snappedf(max_delta, 0.000001),
		"rms": snappedf(sqrt(sum_squared / float(a.size())), 0.000001),
		"count": a.size(),
		"tolerance_cm": REST_POS_TOLERANCE_CM
	}

func _centroid(vertices: PackedVector3Array, ids: Array[int]) -> Vector3:
	if ids.is_empty():
		return Vector3.ZERO
	var total: Vector3 = Vector3.ZERO
	for index: int in ids:
		total += vertices[index]
	return total / float(ids.size())

func _source_bone_world(bone_name: String) -> Vector3:
	var index: int = _source_skeleton.find_bone(bone_name)
	if index < 0:
		return Vector3.ZERO
	return (_source_skeleton.global_transform * _source_skeleton.get_bone_global_pose(index)).origin

func _collect_vertices(mesh: Mesh) -> PackedVector3Array:
	var vertices: PackedVector3Array = PackedVector3Array()
	for surface_index: int in mesh.get_surface_count():
		var arrays: Array = mesh.surface_get_arrays(surface_index)
		if arrays.size() > Mesh.ARRAY_VERTEX and arrays[Mesh.ARRAY_VERTEX] is PackedVector3Array:
			vertices.append_array(arrays[Mesh.ARRAY_VERTEX])
	return vertices

func _vec(value: Vector3) -> Array:
	return [snappedf(value.x, 0.001), snappedf(value.y, 0.001), snappedf(value.z, 0.001)]

func _vec_to_vector3(value: Variant) -> Vector3:
	if typeof(value) != TYPE_ARRAY:
		return Vector3.ZERO
	var parts: Array = value as Array
	if parts.size() < 3:
		return Vector3.ZERO
	return Vector3(float(parts[0]), float(parts[1]), float(parts[2]))

func _args(values: PackedStringArray) -> Dictionary:
	var result: Dictionary = {}
	var index: int = 0
	while index < values.size():
		if str(values[index]).begins_with("--") and index + 1 < values.size():
			result[str(values[index]).substr(2)] = values[index + 1]
			index += 2
		else:
			index += 1
	return result

func _find_skeleton(node: Node) -> Skeleton3D:
	if node is Skeleton3D:
		return node as Skeleton3D
	for child: Node in node.get_children():
		var found: Skeleton3D = _find_skeleton(child)
		if found != null:
			return found
	return null

func _find_player(node: Node) -> AnimationPlayer:
	if node is AnimationPlayer:
		return node as AnimationPlayer
	for child: Node in node.get_children():
		var found: AnimationPlayer = _find_player(child)
		if found != null:
			return found
	return null

func _find_skinned_mesh(node: Node) -> MeshInstance3D:
	if node is MeshInstance3D and node.mesh != null and node.skin != null:
		return node as MeshInstance3D
	for child: Node in node.get_children():
		var found: MeshInstance3D = _find_skinned_mesh(child)
		if found != null:
			return found
	return null

func _find_animation(player: AnimationPlayer, wanted: String) -> Animation:
	for library_name: String in player.get_animation_library_list():
		var library: AnimationLibrary = player.get_animation_library(library_name)
		for animation_name: String in library.get_animation_list():
			if animation_name.to_lower().contains(wanted.to_lower()):
				return library.get_animation(animation_name)
	return null

func _overall_passed() -> bool:
	for key: String in ["skin_registration", "rest_rebind", "animated_deformation"]:
		var stage: Dictionary = _stages.get(key, {})
		if not bool(stage.get("passed", false)):
			return false
	return true

func _finish(passed: bool) -> void:
	_report["stages"] = _stages
	_report["overall_passed"] = passed
	var usable: bool = bool(_stages.get("rest_rebind", {}).get("geometry_usable", false))
	_report["character_usable"] = usable
	_report["recommendation"] = "T3.2 retarget path (per-bone swing/twist on the Meshy rig) for the character; the direct 1:1 rebind stays a diagnostic because the two rigs rest in different poses." if not usable else "Direct rebind is geometrically within tolerance; visual review still required."
	_report["assessment"] = "T33_REBIND_MECHANISM_VERIFIED_AWAITING_VISUAL_REVIEW" if passed else "T33_REBIND_DIAGNOSTIC_FAILED"
	if passed and not usable:
		_report["assessment"] = "T33_REBIND_MECHANISM_VERIFIED_CHARACTER_NOT_USABLE"
	_report["interpretation"] = "Diagnostic only. It proves Skin registration and rest rebind in a real renderer and measures how the real AnimStack clip deforms the Meshy mesh. It does not approve the character, the bone map, or the animated deformation for production."
	var report_path: String = str(_report.get("report_path", "out/t33_rebind_rest_validation.json"))
	_write_report(report_path, _report)
	print("T3.3_REBIND_REPORT=" + JSON.stringify(_report))
	quit(0 if passed else 1)

func _write_report(path: String, data: Dictionary) -> void:
	var directory: String = path.get_base_dir()
	if not DirAccess.dir_exists_absolute(ProjectSettings.globalize_path(directory)):
		DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(directory))
	var file: FileAccess = FileAccess.open(path, FileAccess.WRITE)
	if file != null:
		file.store_string(JSON.stringify(data, "\t") + "\n")
		file.close()

func _push_failure(message: String) -> void:
	push_error(message)
	_report["error"] = message
