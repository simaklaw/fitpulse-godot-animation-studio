#!/usr/bin/env -S godot --headless --script
## Diagnostic-only in-memory Skin rebind from the Meshy v2 mesh to AnimStack.
## No imported GLB, source scene, skin resource on disk, or production output is modified.
extends SceneTree

const DEFAULT_SOURCE := "res://assets sport/AS_Calisthenics_001_Squats.FBX-15535a030ec924b9640a07499c98abc9.scn"
const DEFAULT_TARGET := "characters/meshy/intake/meshy_v2_rigged_candidate_with_running.glb"
const DEFAULT_MAP := "animation-pipeline/reports/meshy_v2_bone_map.json"
const SCALE := 99.7940252202014
const MAX_REST_VERTEX_DELTA := 0.001

func _initialize() -> void:
	call_deferred("_run")

func _run() -> void:
	var args := _args(OS.get_cmdline_user_args())
	var source_path := str(args.get("pack", DEFAULT_SOURCE))
	var target_path := str(args.get("target", DEFAULT_TARGET))
	var map_path := str(args.get("map", DEFAULT_MAP))
	var source_scene := load(source_path) as PackedScene
	if source_scene == null:
		_fail("SOURCE_SCENE_LOAD_FAILED: " + source_path)
		return
	var source_root := source_scene.instantiate() as Node3D
	if source_root == null:
		_fail("SOURCE_ROOT_NOT_NODE3D")
		return
	root.add_child(source_root)
	var source_skeleton := _find_skeleton(source_root)
	var source_player := _find_player(source_root)
	if source_skeleton == null or source_player == null:
		_fail("SOURCE_SKELETON_OR_ANIMATION_PLAYER_MISSING")
		return
	var source_clip := _find_animation(source_player, str(args.get("anim-name", "Unreal Take")))
	if source_clip == null:
		_fail("SOURCE_ANIMATION_CLIP_MISSING")
		return

	var document := GLTFDocument.new()
	var state := GLTFState.new()
	var absolute_target := ProjectSettings.globalize_path(target_path)
	if document.append_from_file(absolute_target, state) != OK:
		_fail("TARGET_GLTF_IMPORT_FAILED")
		return
	var target_root := document.generate_scene(state) as Node3D
	if target_root == null:
		_fail("TARGET_GLTF_SCENE_GENERATION_FAILED")
		return
	root.add_child(target_root)
	await process_frame

	var target_skeleton := _find_skeleton(target_root)
	var target_mesh := _find_skinned_mesh(target_root)
	if target_skeleton == null or target_mesh == null:
		_fail("TARGET_SKELETON_OR_SKINNED_MESH_MISSING")
		return
	if target_mesh.skin == null or target_mesh.mesh == null:
		_fail("TARGET_MESH_SKIN_RESOURCE_MISSING")
		return

	var map_doc = JSON.parse_string(FileAccess.get_file_as_string(map_path))
	if typeof(map_doc) != TYPE_DICTIONARY:
		_fail("BONE_MAP_JSON_INVALID")
		return
	var target_to_source := {}
	for entry in map_doc.get("bone_map", []):
		var target_name := str(entry.get("meshy", ""))
		var source_name := str(entry.get("ue", ""))
		if target_name != "" and source_name != "":
			target_to_source[target_name] = source_name
	# These two target helper binds have no independent motion. They are
	# aliases to Head for this diagnostic only; their nonzero weights remain.
	target_to_source["headfront"] = "head"
	target_to_source["head_end"] = "head"

	var hips_index := target_skeleton.find_bone("Hips")
	var pelvis_index := source_skeleton.find_bone("pelvis")
	if hips_index < 0 or pelvis_index < 0:
		_fail("ROOT_ANCHOR_BONES_MISSING")
		return

	# Godot 4.6+ defaults MeshInstance3D.skeleton to an empty NodePath.
	# Resolve the path, then inspect both the node-level SkinReference and its
	# RenderingServer RID. A non-null SkinReference alone is not sufficient.
	var target_skeleton_path := target_mesh.get_path_to(target_skeleton)
	target_mesh.skeleton = target_skeleton_path
	await process_frame
	if target_mesh.get_node_or_null(target_mesh.skeleton) != target_skeleton:
		_fail("TARGET_SKELETON_PATH_DID_NOT_RESOLVE: path=%s" % str(target_mesh.skeleton))
		return

	var skin_before_register := _skin_registration_snapshot(target_mesh, target_skeleton)
	# Explicit registration is the supported Skeleton3D API. Keep the returned
	# reference alive and force the skeleton to flush its current bone data.
	var explicitly_registered_ref := target_skeleton.register_skin(target_mesh.skin)
	target_skeleton.force_update_all_bone_transforms()
	await process_frame
	await process_frame
	var skin_after_register := _skin_registration_snapshot(target_mesh, target_skeleton)
	var explicit_rid: RID = explicitly_registered_ref.get_skeleton() if explicitly_registered_ref != null else RID()
	var explicit_rid_bones := RenderingServer.skeleton_get_bone_count(explicit_rid) if explicit_rid.is_valid() else -1

	# If the instance's reference is not the same valid reference, cycle only
	# the in-memory MeshInstance3D skin property to force its setter to resolve
	# the already-registered Skin against the explicit skeleton path.
	var instance_ref := target_mesh.get_skin_reference()
	if explicitly_registered_ref != null and (instance_ref == null or instance_ref.get_skeleton() != explicit_rid):
		var imported_skin := target_mesh.skin
		target_mesh.skin = null
		target_mesh.skin = imported_skin
		await process_frame
		await process_frame
	var skin_after_refresh := _skin_registration_snapshot(target_mesh, target_skeleton)
	var registration_report := {
		"before_explicit_register": skin_before_register,
		"after_explicit_register": skin_after_register,
		"after_instance_refresh": skin_after_refresh,
		"explicit_register_rid_valid": explicit_rid.is_valid(),
		"explicit_register_rendering_server_bone_count": explicit_rid_bones,
		"explicit_register_skin_bind_count": target_mesh.skin.get_bind_count()
	}
	print("T3.3_SKIN_REGISTRATION_DIAGNOSTICS=" + JSON.stringify(registration_report))
	var final_ref := target_mesh.get_skin_reference()
	if final_ref == null:
		_fail("TARGET_SKIN_REFERENCE_NULL_AFTER_EXPLICIT_REGISTER: " + JSON.stringify(registration_report))
		return
	var final_rid := final_ref.get_skeleton()
	if not final_rid.is_valid():
		_fail("TARGET_SKIN_REFERENCE_RID_INVALID_AFTER_EXPLICIT_REGISTER: " + JSON.stringify(registration_report))
		return
	var final_rs_bones := RenderingServer.skeleton_get_bone_count(final_rid)
	if final_rs_bones <= 0 or final_rs_bones < target_mesh.skin.get_bind_count():
		_fail("TARGET_RENDERING_SERVER_SKELETON_BONE_COUNT_INVALID: " + JSON.stringify(registration_report) + " final_rs_bones=%d" % final_rs_bones)
		return

	# Capture the original target mesh's rest deformation before changing its
	# skeleton binding. The imported GLB scene remains an in-memory instance.
	var original_baked := target_mesh.bake_mesh_from_current_skeleton_pose()
	if original_baked == null:
		_fail("ORIGINAL_REST_BAKE_FAILED_AFTER_EXPLICIT_REGISTER: " + JSON.stringify(registration_report))
		return
	var original_vertices := _collect_vertices(original_baked)
	if original_vertices.is_empty():
		_fail("ORIGINAL_REST_BAKE_HAS_NO_VERTICES")
		return

	var target_mesh_world := target_mesh.global_transform
	var target_skeleton_world := target_skeleton.global_transform
	var source_skeleton_relative := source_root.global_transform.affine_inverse() * source_skeleton.global_transform
	var source_pelvis_rest := source_skeleton.get_bone_global_rest(pelvis_index)
	var target_hips_rest := target_skeleton.get_bone_global_rest(hips_index)
	var source_rotation := source_pelvis_rest.basis.orthonormalized()
	var target_rotation := target_hips_rest.basis.orthonormalized()
	var alignment_rotation := target_rotation * source_rotation.inverse()
	if alignment_rotation.determinant() <= 0.0:
		_fail("ROOT_ALIGNMENT_REFLECTION_OR_DEGENERATE")
		return
	var alignment_origin := target_hips_rest.origin - alignment_rotation * (source_pelvis_rest.origin * SCALE)
	var source_to_target := Transform3D(alignment_rotation * SCALE, alignment_origin)
	var desired_source_skeleton_world := target_skeleton_world * source_to_target
	source_root.global_transform = desired_source_skeleton_world * source_skeleton_relative.affine_inverse()
	await process_frame

	# Move only the generated Meshy mesh node to the diagnostic root while
	# preserving its world transform. The original target skeleton stays intact.
	target_mesh.reparent(root, true)
	target_mesh.global_transform = target_mesh_world
	var diagnostic_skin := target_mesh.skin.duplicate(true) as Skin
	if diagnostic_skin == null:
		_fail("SKIN_DUPLICATION_FAILED")
		return

	var bind_records: Array[Dictionary] = []
	var unresolved: Array[String] = []
	for bind_index in diagnostic_skin.get_bind_count():
		var target_bone_index := diagnostic_skin.get_bind_bone(bind_index)
		var target_bone_name := str(target_skeleton.get_bone_name(target_bone_index)) if target_bone_index >= 0 and target_bone_index < target_skeleton.get_bone_count() else ""
		if target_bone_name == "":
			unresolved.append("bind_%d_target_index_%d" % [bind_index, target_bone_index])
			continue
		var source_bone_name := str(target_to_source.get(target_bone_name, ""))
		var source_bone_index := source_skeleton.find_bone(source_bone_name)
		if source_bone_index < 0:
			unresolved.append("%s->%s" % [target_bone_name, source_bone_name])
			continue
		var bone_world_rest := source_skeleton.global_transform * source_skeleton.get_bone_global_rest(source_bone_index)
		if absf(bone_world_rest.basis.determinant()) < 0.0000001:
			_fail("SINGULAR_SOURCE_BONE_REST: " + source_bone_name)
			return
		var new_inverse_bind := bone_world_rest.affine_inverse() * target_mesh_world
		diagnostic_skin.set_bind_bone(bind_index, source_bone_index)
		diagnostic_skin.set_bind_name(bind_index, StringName(source_bone_name))
		diagnostic_skin.set_bind_pose(bind_index, new_inverse_bind)
		bind_records.append({
			"bind_index": bind_index,
			"target_bone": target_bone_name,
			"source_bone": source_bone_name,
			"inverse_bind_determinant": new_inverse_bind.basis.determinant()
		})
	if not unresolved.is_empty():
		_fail("UNRESOLVED_BINDS: " + JSON.stringify(unresolved))
		return
	if bind_records.size() != diagnostic_skin.get_bind_count():
		_fail("INCOMPLETE_BIND_TABLE")
		return

	target_mesh.skin = diagnostic_skin
	target_mesh.skeleton = target_mesh.get_path_to(source_skeleton)
	await process_frame
	target_mesh.force_update_transform()
	var rebound_baked := target_mesh.bake_mesh_from_current_skeleton_pose()
	if rebound_baked == null:
		_fail("REBOUND_REST_BAKE_FAILED")
		return
	var rebound_vertices := _collect_vertices(rebound_baked)
	if rebound_vertices.size() != original_vertices.size():
		_fail("REST_BAKE_VERTEX_COUNT_MISMATCH: original=%d rebound=%d" % [original_vertices.size(), rebound_vertices.size()])
		return
	var max_delta := 0.0
	var sum_squared := 0.0
	for i in original_vertices.size():
		var delta := original_vertices[i].distance_to(rebound_vertices[i])
		max_delta = maxf(max_delta, delta)
		sum_squared += delta * delta
	var rms_delta := sqrt(sum_squared / float(original_vertices.size()))
	var rest_passed := max_delta <= MAX_REST_VERTEX_DELTA
	var report := {
		"schema_version": 1,
		"task": "T3.3_DIAGNOSTIC_IN_MEMORY_SKIN_REBIND",
		"read_only": true,
		"production_asset_created": false,
		"source_scene_modified": false,
		"target_glb_modified": false,
		"original_skin_resource_modified": false,
		"source_animation": str(args.get("anim-name", "Unreal Take")),
		"source_animation_length_s": source_clip.length,
		"source_animation_track_count": source_clip.get_track_count(),
		"source_skeleton_bone_count": source_skeleton.get_bone_count(),
		"target_skeleton_bone_count": target_skeleton.get_bone_count(),
		"target_mesh_path_before_reparent": str(target_mesh.get_path()),
		"target_mesh_vertex_count": original_vertices.size(),
		"target_skin_bind_count": bind_records.size(),
		"source_to_target_scale": SCALE,
		"root_alignment_translation": _vec(alignment_origin),
		"root_alignment_determinant": alignment_rotation.determinant(),
		"mapped_bind_records": bind_records,
		"rest_pose_bake_comparison": {
			"passed": rest_passed,
			"max_vertex_delta": max_delta,
			"rms_vertex_delta": rms_delta,
			"threshold": MAX_REST_VERTEX_DELTA,
			"original_vertex_count": original_vertices.size(),
			"rebound_vertex_count": rebound_vertices.size()
		},
		"assessment": "REST_REBIND_BAKE_PASSED_ANIMATED_DEFORMATION_NOT_YET_TESTED" if rest_passed else "REST_REBIND_BAKE_FAILED",
		"interpretation": "This checks the real imported target mesh against a duplicated in-memory Skin bound to the real AnimStack skeleton. It validates rest-pose vertex preservation only. It does not approve animated deformation, rendering, contact, or production use."
	}
	_write_report(str(args.get("report", "out/t33_rebind_rest_validation.json")), report)
	print("T3.3_REBIND_REPORT=" + JSON.stringify(report))
	if not rest_passed:
		_fail("REST_REBIND_VERTEX_ERROR_EXCEEDS_THRESHOLD")
		return
	print("T3.3 IN-MEMORY REST REBIND PASS; ANIMATED DEFORMATION STILL BLOCKED")
	quit(0)

func _skin_registration_snapshot(mesh_instance: MeshInstance3D, skeleton: Skeleton3D) -> Dictionary:
	var skin_ref := mesh_instance.get_skin_reference()
	var rid := skin_ref.get_skeleton() if skin_ref != null else RID()
	var skin_ref_skin := skin_ref.get_skin() if skin_ref != null else null
	return {
		"mesh_path": str(mesh_instance.get_path()),
		"skeleton_path": str(mesh_instance.skeleton),
		"skeleton_path_resolves_to_expected_node": mesh_instance.get_node_or_null(mesh_instance.skeleton) == skeleton,
		"skeleton_node_bone_count": skeleton.get_bone_count(),
		"mesh_skin_is_null": mesh_instance.skin == null,
		"mesh_skin_bind_count": mesh_instance.skin.get_bind_count() if mesh_instance.skin != null else -1,
		"skin_reference_is_null": skin_ref == null,
		"skin_reference_skin_matches_mesh_skin": skin_ref_skin == mesh_instance.skin,
		"skin_reference_rid_valid": rid.is_valid(),
		"rendering_server_bone_count": RenderingServer.skeleton_get_bone_count(rid) if rid.is_valid() else -1
	}

func _collect_vertices(mesh: Mesh) -> PackedVector3Array:
	var vertices := PackedVector3Array()
	for surface_index in mesh.get_surface_count():
		var arrays := mesh.surface_get_arrays(surface_index)
		if arrays.size() > Mesh.ARRAY_VERTEX and arrays[Mesh.ARRAY_VERTEX] is PackedVector3Array:
			vertices.append_array(arrays[Mesh.ARRAY_VERTEX])
	return vertices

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

func _find_skinned_mesh(node: Node) -> MeshInstance3D:
	if node is MeshInstance3D and node.mesh != null and node.skin != null:
		return node as MeshInstance3D
	for child in node.get_children():
		var found := _find_skinned_mesh(child)
		if found != null:
			return found
	return null

func _find_animation(player: AnimationPlayer, wanted: String) -> Animation:
	for library_name in player.get_animation_library_list():
		var library := player.get_animation_library(library_name)
		for animation_name in library.get_animation_list():
			if str(animation_name).to_lower().contains(wanted.to_lower()):
				return library.get_animation(animation_name)
	return null

func _args(values: PackedStringArray) -> Dictionary:
	var result := {}
	var index := 0
	while index < values.size():
		if str(values[index]).begins_with("--") and index + 1 < values.size():
			result[str(values[index]).substr(2)] = values[index + 1]
			index += 2
		else:
			index += 1
	return result

func _vec(value: Vector3) -> Array:
	return [value.x, value.y, value.z]

func _write_report(path: String, data: Dictionary) -> void:
	var directory := path.get_base_dir()
	if not DirAccess.dir_exists_absolute(directory):
		DirAccess.make_dir_recursive_absolute(directory)
	var file := FileAccess.open(path, FileAccess.WRITE)
	if file != null:
		file.store_string(JSON.stringify(data, "\t") + "\n")
		file.close()

func _fail(message: String) -> void:
	push_error(message)
	quit(1)
