#!/usr/bin/env -S godot --headless --script
## Diagnostic only: compare complete hand pose and wrist geometry between source mocap and Meshy.
## Does not alter either animation or export a model.
extends SceneTree

const SAMPLE_COUNT := 8

func _initialize() -> void:
	var a := _args(OS.get_cmdline_user_args())
	for key in ["pack", "anim-name", "glb", "report"]:
		if not a.has(key):
			push_error("missing --%s" % key)
			quit(2)
			return
	await _run(a)

func _run(a: Dictionary) -> void:
	var packed := load(str(a["pack"])) as PackedScene
	if packed == null:
		_fail("source PackedScene load failed")
		return
	var source_root := packed.instantiate()
	get_root().add_child(source_root)

	var gltf := GLTFDocument.new()
	var state := GLTFState.new()
	if gltf.append_from_file(ProjectSettings.globalize_path(str(a["glb"])), state) != OK:
		_fail("retargeted GLB load failed")
		return
	var target_root := gltf.generate_scene(state)
	if target_root == null:
		_fail("retargeted GLB instantiate failed")
		return
	get_root().add_child(target_root)
	await process_frame

	var source_skeleton := _find_skeleton(source_root)
	var target_skeleton := _find_skeleton(target_root)
	var source_player := _find_player(source_root)
	var target_player := _find_player(target_root)
	if source_skeleton == null or target_skeleton == null or source_player == null or target_player == null:
		_fail("source/target skeleton or animation player missing")
		return

	var source_clip: Animation = null
	for library_name in source_player.get_animation_library_list():
		var library := source_player.get_animation_library(library_name)
		for animation_name in library.get_animation_list():
			if str(animation_name) == str(a["anim-name"]):
				source_clip = library.get_animation(animation_name)
	if source_clip == null:
		_fail("source animation not found")
		return
	const TARGET_ANIMATION := "bodyweight_squat"
	if not target_player.has_animation(TARGET_ANIMATION):
		_fail("target bodyweight_squat animation missing")
		return
	var target_clip := target_player.get_animation(TARGET_ANIMATION)

	var report := {
		"task": "T3.2-hand-anatomy-diagnostic",
		"diagnostic_only": true,
		"source_clip": str(a["anim-name"]),
		"source_length_s": source_clip.length,
		"target_length_s": target_clip.length,
		"source_bones": _arm_bone_indices(source_skeleton),
		"target_bones": _arm_bone_indices(target_skeleton),
		"source_skeleton_frame": _frame_info(source_skeleton.global_transform),
		"target_skeleton_frame": _frame_info(target_skeleton.global_transform),
		"source_torso_rest_frame": _frame_info(source_skeleton.get_bone_global_rest(source_skeleton.find_bone("spine_03"))),
		"target_torso_rest_frame": _frame_info(target_skeleton.get_bone_global_rest(target_skeleton.find_bone("Spine"))),
		"source_hand_skin_weights": _hand_skin_weights(source_root, source_skeleton, true),
		"target_hand_skin_weights": _hand_skin_weights(target_root, target_skeleton),
		"source_skin_bind_audit": _skin_bind_audit(source_root, source_skeleton),
		"target_skin_bind_audit": _skin_bind_audit(target_root, target_skeleton),
		"source_forearm_geometry": _forearm_geometry_report(source_root, source_skeleton, true),
		"target_forearm_geometry": _forearm_geometry_report(target_root, target_skeleton, false),
		"source_finger_tracks": _finger_track_report(source_skeleton, source_clip),
		"finger_geometry_fit": _finger_geometry_fit_report(source_root, target_root, source_skeleton, target_skeleton, str(a["report"]).get_base_dir()),
		"source_rest_pose": _measure_hands(source_skeleton, ["spine_03"], ["upperarm_l", "lowerarm_l", "hand_l"], ["upperarm_r", "lowerarm_r", "hand_r"], true),
		"target_rest_pose": _measure_hands(target_skeleton, ["Spine"], ["LeftArm", "LeftForeArm", "LeftHand"], ["RightArm", "RightForeArm", "RightHand"], true),
		"hand_anatomy_axis_convention": "source: middle_03 + index_metacarpal/pinky_metacarpal; target Meshy: PCA axes from actual skinned hand surface",
		"hand_samples": [],
		"samples": []
	}

	for sample_index in SAMPLE_COUNT:
		var ratio := float(sample_index) / float(SAMPLE_COUNT - 1)
		source_player.play(str(a["anim-name"]))
		source_player.seek(source_clip.length * ratio, true)
		source_player.pause()
		target_player.play(TARGET_ANIMATION)
		target_player.seek(target_clip.length * ratio, true)
		target_player.pause()
		await process_frame

		var source_pose := _measure_hands(source_skeleton, ["spine_03"], ["upperarm_l", "lowerarm_l", "hand_l"], ["upperarm_r", "lowerarm_r", "hand_r"], false)
		var target_pose := _measure_hands(target_skeleton, ["Spine"], ["LeftArm", "LeftForeArm", "LeftHand"], ["RightArm", "RightForeArm", "RightHand"], false)
		report["samples"].append({
			"ratio": ratio,
			"source_time_s": source_clip.length * ratio,
			"target_time_s": target_clip.length * ratio,
			"source": source_pose,
			"target": target_pose
		})

		# Three representative frames: top, near the bottom of the squat, and cycle end.
		if sample_index == 0 or sample_index == SAMPLE_COUNT / 2 - 1 or sample_index == SAMPLE_COUNT - 1:
			var frame_report: Dictionary = report["samples"][report["samples"].size() - 1]
			frame_report["source_forearm_geometry_pose"] = _forearm_geometry_report(source_root, source_skeleton, true, true)
			frame_report["target_forearm_geometry_pose"] = _forearm_geometry_report(target_root, target_skeleton, false, true)
			report["samples"][report["samples"].size() - 1] = frame_report

		for side in ["l", "r"]:
			var source_axes := _hand_anatomy_axes(source_root, source_skeleton, side, true, false)
			var target_axes := _hand_anatomy_axes(target_root, target_skeleton, side, false, false)
			var hand_sample := {
				"ratio": ratio,
				"side": side,
				"source_available": bool(source_axes.get("available", false)),
				"target_available": bool(target_axes.get("available", false))
			}
			if source_axes.get("available", false):
				hand_sample["source_finger_dir_world"] = source_axes["finger_dir_world"]
				hand_sample["source_palm_normal_world"] = source_axes["palm_normal_world"]
				hand_sample["source_spread_dir_world"] = source_axes["spread_dir_world"]
				hand_sample["source_thumb_spread_sign"] = source_axes["thumb_spread_sign"]
			if target_axes.get("available", false):
				hand_sample["target_finger_dir_world"] = target_axes["finger_dir_world"]
				hand_sample["target_palm_normal_world"] = target_axes["palm_normal_world"]
			report["hand_samples"].append(hand_sample)

	var output_path := ProjectSettings.globalize_path(str(a["report"]))
	DirAccess.make_dir_recursive_absolute(output_path.get_base_dir())
	var file := FileAccess.open(output_path, FileAccess.WRITE)
	if file == null:
		_fail("cannot write report")
		return
	file.store_string(JSON.stringify(report, "\t"))
	file.close()
	print(JSON.stringify(report, "\t"))
	print("HAND TRANSFER DIAGNOSTIC OK")
	quit(0)



func _finger_geometry_fit_report(source_root: Node, target_root: Node, source_sk: Skeleton3D, target_sk: Skeleton3D, debug_dir: String) -> Dictionary:
	# Read-only fit test: place source finger joint centers relative to each target wrist,
	# then measure how much target hand surface lies near the candidate finger segments.
	var report := {"method": "source_rest_joint_offsets_rebased_to_target_hand_world_space", "placement_basis": "source bind/rest joint positions; source clip rotations are reported separately", "distance_units": "meters", "sides": {}}
	for side in ["l", "r"]:
		var source_hand_index := source_sk.find_bone("hand_" + side)
		var target_hand_index := target_sk.find_bone("LeftHand" if side == "l" else "RightHand")
		if source_hand_index < 0 or target_hand_index < 0:
			report["sides"][side] = {"available": false, "error": "hand bone missing"}
			continue

		var target_points: Array[Vector3] = []
		_collect_hand_surface_points(target_root, target_sk, target_hand_index, target_points)
		if target_points.size() < 100:
			report["sides"][side] = {"available": false, "error": "insufficient hand-weighted mesh vertices", "vertex_count": target_points.size()}
			continue

		var source_hand_rest := source_sk.get_bone_global_rest(source_hand_index)
		var source_hand_rest_world := source_sk.global_transform * source_hand_rest
		var source_hand_group_bones: Dictionary = {source_hand_index: true}
		for source_bone_index in source_sk.get_bone_count():
			var source_bone_name := String(source_sk.get_bone_name(source_bone_index)).to_lower()
			if source_bone_name.ends_with("_" + side) and _is_finger_bone_name(source_bone_name):
				source_hand_group_bones[source_bone_index] = true
		var source_hand_points: Array[Vector3] = []
		_collect_hand_group_surface_points(source_root, source_sk, source_hand_group_bones, source_hand_points)
		if source_hand_points.size() < 100:
			report["sides"][side] = {
				"available": false,
				"error": "source skinned hand surface could not be resolved",
				"source_hand_group_bones": source_hand_group_bones.size(),
				"source_hand_surface_vertices": source_hand_points.size()
			}
			continue
		var source_mesh_centroid_world := Vector3.ZERO
		for point in source_hand_points:
			source_mesh_centroid_world += point
		source_mesh_centroid_world /= float(source_hand_points.size())
		var source_mesh_centroid_local := source_hand_rest_world.affine_inverse() * source_mesh_centroid_world
		var source_mesh_radius := 0.0
		for point in source_hand_points:
			source_mesh_radius = maxf(source_mesh_radius, point.distance_to(source_mesh_centroid_world))

		var target_hand_rest_world_raw := target_sk.global_transform * target_sk.get_bone_global_rest(target_hand_index)
		# Mesh world vertices are already in meters (the inverse bind matrices cancel
		# the Armature 0.01 scale). Keep only wrist rotation when placing source offsets;
		# carrying the root scale here would shrink every finger joint 100x.
		var target_hand_rest_world := Transform3D(
			target_hand_rest_world_raw.basis.orthonormalized(),
			target_hand_rest_world_raw.origin
		)
		var target_mesh_centroid_world := Vector3.ZERO
		for point in target_points:
			target_mesh_centroid_world += point
		target_mesh_centroid_world /= float(target_points.size())
		var target_mesh_centroid_local := target_hand_rest_world.affine_inverse() * target_mesh_centroid_world
		var target_radius := 0.0
		for point in target_points:
			target_radius = maxf(target_radius, point.distance_to(target_mesh_centroid_world))
		var wrist_origin_radius := 0.0
		for point in target_points:
			wrist_origin_radius = maxf(wrist_origin_radius, point.distance_to(target_hand_rest_world.origin))

		var source_finger_names: Array = [
			"thumb_01_" + side, "thumb_02_" + side, "thumb_03_" + side,
			"index_metacarpal_" + side, "index_01_" + side, "index_02_" + side, "index_03_" + side,
			"middle_metacarpal_" + side, "middle_01_" + side, "middle_02_" + side, "middle_03_" + side,
			"ring_metacarpal_" + side, "ring_01_" + side, "ring_02_" + side, "ring_03_" + side,
			"pinky_metacarpal_" + side, "pinky_01_" + side, "pinky_02_" + side, "pinky_03_" + side
		]
		var source_max_radius := 0.0
		var source_relative_origins: Dictionary = {}
		var source_relative_transforms: Dictionary = {}
		for bone_name in source_finger_names:
			var bone_index := source_sk.find_bone(str(bone_name))
			if bone_index < 0:
				continue
			var relative := source_hand_rest.affine_inverse() * source_sk.get_bone_global_rest(bone_index)
			source_relative_origins[bone_name] = relative.origin
			source_relative_transforms[bone_name] = relative
			source_max_radius = maxf(source_max_radius, relative.origin.length())
		if source_max_radius <= 0.0001 or target_radius <= 0.0001:
			report["sides"][side] = {"available": false, "error": "invalid source/target hand dimensions"}
			continue

		var scale := target_radius / maxf(source_mesh_radius, 0.0001)
		# Build a full 3D hand-local frame from two independent directions:
		# wrist-to-fingertips (longitudinal) and pinky-to-index (transverse).
		# The transverse PCA axis has an ambiguous sign, so evaluate both variants.
		var source_axis_sum := Vector3.ZERO
		for tip_name in ["index_03_" + side, "middle_03_" + side, "ring_03_" + side, "pinky_03_" + side]:
			if source_relative_origins.has(tip_name):
				source_axis_sum += source_relative_origins[tip_name]
		if source_axis_sum.length() <= 0.0001:
			report["sides"][side] = {"available": false, "error": "source finger axis could not be measured"}
			continue
		var source_finger_axis_local := source_axis_sum.normalized()
		var target_finger_axis_world := _principal_axis(target_points)
		if target_finger_axis_world.length() <= 0.0001:
			report["sides"][side] = {"available": false, "error": "target mesh finger axis could not be measured"}
			continue
		var target_centroid := Vector3.ZERO
		for point in target_points:
			target_centroid += point
		target_centroid /= float(target_points.size())
		if target_finger_axis_world.dot(target_centroid - target_hand_rest_world.origin) < 0.0:
			target_finger_axis_world = -target_finger_axis_world
		var target_finger_axis_local := (target_hand_rest_world.basis.inverse() * target_finger_axis_world).normalized()

		if not source_relative_origins.has("index_metacarpal_" + side) or not source_relative_origins.has("pinky_metacarpal_" + side):
			report["sides"][side] = {"available": false, "error": "source transverse finger axis could not be measured"}
			continue
		var source_spread_raw: Vector3 = source_relative_origins["index_metacarpal_" + side] - source_relative_origins["pinky_metacarpal_" + side]
		var source_spread_axis := (source_spread_raw - source_finger_axis_local * source_spread_raw.dot(source_finger_axis_local)).normalized()
		if source_spread_axis.length() <= 0.0001:
			report["sides"][side] = {"available": false, "error": "source finger spread axis is degenerate"}
			continue
		var source_normal := source_finger_axis_local.cross(source_spread_axis).normalized()
		var source_frame := Basis(source_finger_axis_local, source_spread_axis, source_normal).orthonormalized()

		var target_spread_world := _secondary_axis(target_points, target_finger_axis_world)
		if target_spread_world.length() <= 0.0001:
			report["sides"][side] = {"available": false, "error": "target mesh finger spread axis could not be measured"}
			continue
		var target_spread_local_raw := (target_hand_rest_world.basis.inverse() * target_spread_world).normalized()
		var target_spread_local := (target_spread_local_raw - target_finger_axis_local * target_spread_local_raw.dot(target_finger_axis_local)).normalized()
		if target_spread_local.length() <= 0.0001:
			report["sides"][side] = {"available": false, "error": "target mesh finger spread axis is degenerate"}
			continue

		var alignment_variants: Dictionary = {}
		var best_score: int = -1
		var best_thumb_score: int = -1
		var best_variant: String = ""
		var best_bone_origins: Dictionary = {}
		var best_bone_rotations: Dictionary = {}
		var best_digit_reports: Dictionary = {}
		var inverse_target_hand := target_hand_rest_world.affine_inverse()
		var thumb_root_name: String = "thumb_01_" + side
		var thumb_chain_names: Array[String] = ["thumb_01_" + side, "thumb_02_" + side, "thumb_03_" + side]
		for spread_sign in [-1, 1]:
			var target_spread_candidate := target_spread_local * float(spread_sign)
			var target_normal := target_finger_axis_local.cross(target_spread_candidate).normalized()
			var target_frame := Basis(target_finger_axis_local, target_spread_candidate, target_normal).orthonormalized()
			var alignment_basis := target_frame * source_frame.inverse()
			var candidate_origins: Dictionary = {}
			for bone_name in source_relative_origins:
				var relative_origin: Vector3 = source_relative_origins[bone_name]
				var centered_source_origin := relative_origin - source_mesh_centroid_local
				var aligned_origin := alignment_basis * centered_source_origin
				var mapped_target_origin := target_mesh_centroid_local + aligned_origin * scale
				var candidate := target_hand_rest_world * Transform3D(Basis.IDENTITY, mapped_target_origin)
				candidate_origins[bone_name] = candidate.origin

			# The four long fingers share one frame, but the thumb has a distinct
			# opposition axis. Evaluate the original mapping and a 180-degree
			# thumb-only flip around the longitudinal palm axis, anchored at CMC.
			for thumb_flip_value in [false, true]:
				var thumb_flip_180: bool = bool(thumb_flip_value)
				var tested_origins: Dictionary = candidate_origins.duplicate(true)
				var tested_bases: Dictionary = {}
				for bone_name in source_relative_transforms:
					var source_relative: Transform3D = source_relative_transforms[bone_name]
					tested_bases[bone_name] = (alignment_basis * source_relative.basis).orthonormalized()
				if thumb_flip_180 and tested_origins.has(thumb_root_name):
					var thumb_base_local: Vector3 = inverse_target_hand * tested_origins[thumb_root_name]
					var thumb_flip := Quaternion(target_finger_axis_local, PI)
					var thumb_flip_basis := Basis(thumb_flip)
					for thumb_bone_name in thumb_chain_names:
						if not tested_origins.has(thumb_bone_name):
							continue
						var thumb_joint_local: Vector3 = inverse_target_hand * tested_origins[thumb_bone_name]
						var thumb_offset_local := thumb_joint_local - thumb_base_local
						var flipped_joint_local := thumb_base_local + thumb_flip * thumb_offset_local
						tested_origins[thumb_bone_name] = (target_hand_rest_world * Transform3D(Basis.IDENTITY, flipped_joint_local)).origin
						if tested_bases.has(thumb_bone_name):
							tested_bases[thumb_bone_name] = (thumb_flip_basis * tested_bases[thumb_bone_name]).orthonormalized()

				var candidate_fit: Dictionary = _finger_surface_fit(
					tested_origins,
					target_points,
					side,
					target_hand_rest_world.origin,
					target_finger_axis_world,
					target_radius
				)
				var score: int = int(candidate_fit["minimum_assigned_within_10mm_across_five_digits"])
				var thumb_metrics: Dictionary = candidate_fit.get("digits", {}).get("thumb", {})
				var thumb_score: int = int(thumb_metrics.get("assigned_within_10mm", 0))
				var variant_key: String = "spread_sign_" + str(spread_sign) + ("_thumb_flip_180" if thumb_flip_180 else "_thumb_default")
				alignment_variants[variant_key] = {
					"minimum_assigned_within_10mm_across_five_digits": score,
					"thumb_assigned_within_10mm": thumb_score,
					"thumb_flip_180": thumb_flip_180,
					"source_spread_axis_local": _vec3(source_spread_axis),
					"target_spread_axis_local": _vec3(target_spread_candidate),
					"alignment_angle_deg": rad_to_deg(Quaternion.IDENTITY.angle_to(alignment_basis.get_rotation_quaternion())),
					"digit_surface_fit": candidate_fit
				}
				if score > best_score or (score == best_score and thumb_score > best_thumb_score):
					best_score = score
					best_thumb_score = thumb_score
					best_variant = variant_key
					best_bone_origins = tested_origins
					best_bone_rotations = tested_bases
					best_digit_reports = candidate_fit
		var candidate_origins_hand_local: Dictionary = {}
		var candidate_rotations_hand_local: Dictionary = {}
		for bone_name in best_bone_origins:
			var candidate_origin: Vector3 = best_bone_origins[bone_name]
			candidate_origins_hand_local[bone_name] = _vec3(inverse_target_hand * candidate_origin)
			var candidate_basis: Basis = best_bone_rotations[bone_name]
			var candidate_rotation: Quaternion = candidate_basis.get_rotation_quaternion()
			candidate_rotations_hand_local[bone_name] = [
				candidate_rotation.x, candidate_rotation.y, candidate_rotation.z, candidate_rotation.w
			]
		var overlay_path := _render_finger_fit_debug_png(
			target_points,
			target_hand_rest_world,
			target_mesh_centroid_local,
			best_bone_origins,
			side,
			debug_dir
		)
		report["sides"][side] = {
			"available": true,
			"source_finger_axis_local": _vec3(source_finger_axis_local),
			"target_mesh_finger_axis_local": _vec3(target_finger_axis_local),
			"primary_axis_alignment_angle_deg": rad_to_deg(source_finger_axis_local.angle_to(target_finger_axis_local)),
			"source_spread_axis_local": _vec3(source_spread_axis),
			"target_mesh_spread_axis_local": _vec3(target_spread_local),
			"hand_weighted_vertices": target_points.size(),
			"source_hand_group_bones": source_hand_group_bones.size(),
			"source_hand_surface_vertices": source_hand_points.size(),
			"source_hand_mesh_centroid_local": _vec3(source_mesh_centroid_local),
			"target_hand_mesh_centroid_local": _vec3(target_mesh_centroid_local),
			"source_hand_mesh_radius_m": source_mesh_radius,
			"target_hand_mesh_radius_m": target_radius,
			"target_hand_radius_from_wrist_m": wrist_origin_radius,
			"previous_source_radius_from_wrist_units": source_max_radius,
			"uniform_fit_scale": scale,
			"best_variant_by_10mm_coverage": best_variant,
			"best_variant_minimum_assigned_10mm": best_score,
			"debug_overlay_path": overlay_path,
			"alignment_variants": alignment_variants,
			"candidate_joint_origins_target_skeleton": best_bone_origins,
			"candidate_joint_origins_target_hand_local": candidate_origins_hand_local,
			"candidate_joint_rest_rotations_target_hand_local": candidate_rotations_hand_local,
			"digit_surface_fit": best_digit_reports
		}
	return report

func _is_bone_descendant_of(sk: Skeleton3D, bone_index: int, ancestor_index: int) -> bool:
	if bone_index < 0 or ancestor_index < 0 or bone_index >= sk.get_bone_count():
		return false
	var parent_index := sk.get_bone_parent(bone_index)
	while parent_index >= 0:
		if parent_index == ancestor_index:
			return true
		parent_index = sk.get_bone_parent(parent_index)
	return false


func _collect_hand_surface_points(node: Node, sk: Skeleton3D, hand_index: int, points: Array[Vector3], min_hand_weight: float = 0.05) -> void:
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
			var influences := weights.size() / vertices.size()
			for vertex_index in vertices.size():
				var hand_weight := 0.0
				var skinned_world_position := Vector3.ZERO
				var total_weight := 0.0
				for slot in influences:
					var offset := vertex_index * influences + slot
					var bind_index := bind_indices[offset]
					var weight := weights[offset]
					if weight <= 0.000001 or bind_index < 0 or bind_index >= skin.get_bind_count():
						continue
					var bone_index := _resolve_skin_bind_bone(skin, sk, bind_index)
					if bone_index < 0 or bone_index >= sk.get_bone_count():
						continue
					if bone_index == hand_index or _is_bone_descendant_of(sk, bone_index, hand_index):
						hand_weight = maxf(hand_weight, weight)
					var skin_matrix: Transform3D = (
						sk.global_transform
						* sk.get_bone_global_pose(bone_index)
						* skin.get_bind_pose(bind_index)
					)
					skinned_world_position += (skin_matrix * vertices[vertex_index]) * weight
					total_weight += weight
				if hand_weight >= min_hand_weight and total_weight > 0.000001:
					points.append(skinned_world_position / total_weight)
	for child in node.get_children():
		_collect_hand_surface_points(child, sk, hand_index, points, min_hand_weight)


 
func _collect_hand_group_surface_points(node: Node, sk: Skeleton3D, selected_bones: Dictionary, points: Array[Vector3]) -> void:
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
			var influences := weights.size() / vertices.size()
			for vertex_index in vertices.size():
				var selected_weight := 0.0
				var skinned_world_position := Vector3.ZERO
				var total_weight := 0.0
				for slot in influences:
					var offset := vertex_index * influences + slot
					var bind_index := bind_indices[offset]
					var weight := weights[offset]
					if weight <= 0.000001 or bind_index < 0 or bind_index >= skin.get_bind_count():
						continue
					var bone_index := _resolve_skin_bind_bone(skin, sk, bind_index)
					if bone_index < 0 or bone_index >= sk.get_bone_count():
						continue
					if selected_bones.has(bone_index):
						selected_weight = maxf(selected_weight, weight)
					var skin_matrix: Transform3D = (
						sk.global_transform
						* sk.get_bone_global_pose(bone_index)
						* skin.get_bind_pose(bind_index)
					)
					skinned_world_position += (skin_matrix * vertices[vertex_index]) * weight
					total_weight += weight
				if selected_weight > 0.05 and total_weight > 0.000001:
					points.append(skinned_world_position / total_weight)
	for child in node.get_children():
		_collect_hand_group_surface_points(child, sk, selected_bones, points)


func _render_finger_fit_debug_png(
	target_points: Array[Vector3],
	hand_world: Transform3D,
	hand_centroid_local: Vector3,
	bone_origins_world: Dictionary,
	side: String,
	debug_dir: String
) -> String:
	# Read-only diagnostic image: real skinned Meshy hand vertices in blue,
	# candidate source-derived finger bone chains in individual colors.
	const PANEL_W := 512
	const IMAGE_H := 640
	const MARGIN_X := 36
	const MARGIN_Y := 34
	const PLOT_W := 440
	const PLOT_H := 560
	var image := Image.create(PANEL_W * 2, IMAGE_H, false, Image.FORMAT_RGBA8)
	image.fill(Color(0.97, 0.975, 0.985, 1.0))
	var local_points: Array[Vector3] = []
	var inverse_hand := hand_world.affine_inverse()
	for point in target_points:
		local_points.append(inverse_hand * point)

	var chains := {
		"thumb": ["thumb_01_" + side, "thumb_02_" + side, "thumb_03_" + side],
		"index": ["index_metacarpal_" + side, "index_01_" + side, "index_02_" + side, "index_03_" + side],
		"middle": ["middle_metacarpal_" + side, "middle_01_" + side, "middle_02_" + side, "middle_03_" + side],
		"ring": ["ring_metacarpal_" + side, "ring_01_" + side, "ring_02_" + side, "ring_03_" + side],
		"pinky": ["pinky_metacarpal_" + side, "pinky_01_" + side, "pinky_02_" + side, "pinky_03_" + side]
	}
	var colors := {
		"thumb": Color(0.95, 0.42, 0.12, 1.0),
		"index": Color(0.08, 0.42, 0.88, 1.0),
		"middle": Color(0.08, 0.62, 0.30, 1.0),
		"ring": Color(0.58, 0.28, 0.78, 1.0),
		"pinky": Color(0.86, 0.16, 0.20, 1.0)
	}
	var projections := [[0, 1], [2, 1]]
	for panel_index in projections.size():
		var axes: Array = projections[panel_index]
		var axis_a := int(axes[0])
		var axis_b := int(axes[1])
		var min_a := INF
		var max_a := -INF
		var min_b := INF
		var max_b := -INF
		for point in local_points:
			var a_value := _debug_axis_value(point, axis_a)
			var b_value := _debug_axis_value(point, axis_b)
			min_a = minf(min_a, a_value)
			max_a = maxf(max_a, a_value)
			min_b = minf(min_b, b_value)
			max_b = maxf(max_b, b_value)
		for bone_name in bone_origins_world:
			var local_bone: Vector3 = inverse_hand * bone_origins_world[bone_name]
			min_a = minf(min_a, _debug_axis_value(local_bone, axis_a))
			max_a = maxf(max_a, _debug_axis_value(local_bone, axis_a))
			min_b = minf(min_b, _debug_axis_value(local_bone, axis_b))
			max_b = maxf(max_b, _debug_axis_value(local_bone, axis_b))
		min_a -= 0.006
		max_a += 0.006
		min_b -= 0.006
		max_b += 0.006
		var x_offset := panel_index * PANEL_W
		for point in local_points:
			var screen := _debug_project_point(point, axis_a, axis_b, min_a, max_a, min_b, max_b, x_offset, MARGIN_X, MARGIN_Y, PLOT_W, PLOT_H)
			_debug_draw_dot(image, screen, Color(0.31, 0.48, 0.68, 0.85), 1)
		# Draw source-derived digit chains over the actual target surface.
		for digit in chains:
			var digit_points: Array[Vector3] = []
			for bone_name in chains[digit]:
				if bone_origins_world.has(bone_name):
					digit_points.append(inverse_hand * bone_origins_world[bone_name])
			if digit_points.size() < 2:
				continue
			var color: Color = colors[digit]
			for segment_index in range(digit_points.size() - 1):
				var p0 := _debug_project_point(digit_points[segment_index], axis_a, axis_b, min_a, max_a, min_b, max_b, x_offset, MARGIN_X, MARGIN_Y, PLOT_W, PLOT_H)
				var p1 := _debug_project_point(digit_points[segment_index + 1], axis_a, axis_b, min_a, max_a, min_b, max_b, x_offset, MARGIN_X, MARGIN_Y, PLOT_W, PLOT_H)
				_debug_draw_line(image, p0, p1, color, 3)
				_debug_draw_dot(image, p0, color, 4)
			var last_index := digit_points.size() - 1
			var previous_length := digit_points[last_index].distance_to(digit_points[last_index - 1])
			var tip_direction := (digit_points[last_index] - digit_points[last_index - 1]).normalized()
			var tip := digit_points[last_index] + tip_direction * previous_length * 0.75
			var tip_screen := _debug_project_point(tip, axis_a, axis_b, min_a, max_a, min_b, max_b, x_offset, MARGIN_X, MARGIN_Y, PLOT_W, PLOT_H)
			var last_screen := _debug_project_point(digit_points[last_index], axis_a, axis_b, min_a, max_a, min_b, max_b, x_offset, MARGIN_X, MARGIN_Y, PLOT_W, PLOT_H)
			_debug_draw_line(image, last_screen, tip_screen, color, 3)
			_debug_draw_dot(image, tip_screen, color, 4)
		# Mark the target mesh centroid in black.
		var center_screen := _debug_project_point(hand_centroid_local, axis_a, axis_b, min_a, max_a, min_b, max_b, x_offset, MARGIN_X, MARGIN_Y, PLOT_W, PLOT_H)
		_debug_draw_dot(image, center_screen, Color(0.05, 0.05, 0.05, 1.0), 5)

	var output_path := debug_dir.path_join("finger_fit_" + side + ".png")
	var absolute_path := ProjectSettings.globalize_path(output_path)
	DirAccess.make_dir_recursive_absolute(absolute_path.get_base_dir())
	var save_error := image.save_png(absolute_path)
	if save_error != OK:
		push_error("finger fit debug image save failed: " + error_string(save_error))
		return ""
	return output_path

func _debug_axis_value(point: Vector3, axis_index: int) -> float:
	match axis_index:
		0: return point.x
		1: return point.y
		_: return point.z

func _debug_project_point(
	point: Vector3,
	axis_a: int,
	axis_b: int,
	min_a: float,
	max_a: float,
	min_b: float,
	max_b: float,
	x_offset: int,
	margin_x: int,
	margin_y: int,
	plot_w: int,
	plot_h: int
) -> Vector2i:
	var a_ratio := clampf((_debug_axis_value(point, axis_a) - min_a) / maxf(max_a - min_a, 0.0001), 0.0, 1.0)
	var b_ratio := clampf((_debug_axis_value(point, axis_b) - min_b) / maxf(max_b - min_b, 0.0001), 0.0, 1.0)
	return Vector2i(x_offset + margin_x + int(round(a_ratio * float(plot_w))), margin_y + plot_h - int(round(b_ratio * float(plot_h))))

func _debug_draw_dot(image: Image, center: Vector2i, color: Color, radius: int) -> void:
	for y in range(-radius, radius + 1):
		for x in range(-radius, radius + 1):
			if x * x + y * y > radius * radius:
				continue
			var px := center.x + x
			var py := center.y + y
			if px >= 0 and py >= 0 and px < image.get_width() and py < image.get_height():
				image.set_pixel(px, py, color)

func _debug_draw_line(image: Image, start: Vector2i, finish: Vector2i, color: Color, thickness: int) -> void:
	var x0 := start.x
	var y0 := start.y
	var x1 := finish.x
	var y1 := finish.y
	var dx := absi(x1 - x0)
	var sx := 1 if x0 < x1 else -1
	var dy := -absi(y1 - y0)
	var sy := 1 if y0 < y1 else -1
	var error_value := dx + dy
	while true:
		_debug_draw_dot(image, Vector2i(x0, y0), color, thickness)
		if x0 == x1 and y0 == y1:
			break
		var twice_error := 2 * error_value
		if twice_error >= dy:
			error_value += dy
			x0 += sx
		if twice_error <= dx:
			error_value += dx
			y0 += sy


func _finger_surface_fit(
	target_bone_origins: Dictionary,
	target_points: Array[Vector3],
	side: String,
	wrist_origin_world: Vector3,
	target_finger_axis_world: Vector3,
	target_radius: float
) -> Dictionary:
	var chains := {
		"thumb": ["thumb_01_" + side, "thumb_02_" + side, "thumb_03_" + side],
		"index": ["index_metacarpal_" + side, "index_01_" + side, "index_02_" + side, "index_03_" + side],
		"middle": ["middle_metacarpal_" + side, "middle_01_" + side, "middle_02_" + side, "middle_03_" + side],
		"ring": ["ring_metacarpal_" + side, "ring_01_" + side, "ring_02_" + side, "ring_03_" + side],
		"pinky": ["pinky_metacarpal_" + side, "pinky_01_" + side, "pinky_02_" + side, "pinky_03_" + side]
	}
	var segments_by_digit: Dictionary = {}
	var distances_by_digit: Dictionary = {}
	var assigned_within_5 := {}
	var assigned_within_10 := {}
	var assigned_within_20 := {}
	var assigned_vertices := {}
	for digit in chains:
		var names: Array = chains[digit]
		var points: Array[Vector3] = []
		for bone_name in names:
			if target_bone_origins.has(bone_name):
				points.append(target_bone_origins[bone_name])
		if points.size() < 2:
			segments_by_digit[digit] = []
		else:
			var segments: Array = []
			for i in range(points.size() - 1):
				segments.append([points[i], points[i + 1]])
			var last_index := points.size() - 1
			var previous_segment_length: float = points[last_index].distance_to(points[last_index - 1])
			var distal_direction: Vector3 = (points[last_index] - points[last_index - 1]).normalized()
			segments.append([points[last_index], points[last_index] + distal_direction * previous_segment_length * 0.75])
			segments_by_digit[digit] = segments
		distances_by_digit[digit] = []
		assigned_within_5[digit] = 0
		assigned_within_10[digit] = 0
		assigned_within_20[digit] = 0
		assigned_vertices[digit] = 0

	# Assign each distal hand-surface vertex to exactly one candidate finger chain:
	# whichever chain is geometrically closest. Exclude the proximal wrist/palm zone.
	var proximal_cutoff := target_radius * 0.25
	var distal_points := 0
	for vertex_point in target_points:
		var longitudinal := (vertex_point - wrist_origin_world).dot(target_finger_axis_world)
		if longitudinal < proximal_cutoff:
			continue
		distal_points += 1
		var closest_digit := ""
		var closest_distance := INF
		for digit in chains:
			var segments: Array = segments_by_digit[digit]
			for segment in segments:
				var distance := _point_segment_distance(vertex_point, segment[0], segment[1])
				if distance < closest_distance:
					closest_distance = distance
					closest_digit = digit
		if closest_digit == "":
			continue
		distances_by_digit[closest_digit].append(closest_distance)
		assigned_vertices[closest_digit] += 1
		if closest_distance <= 0.005: assigned_within_5[closest_digit] += 1
		if closest_distance <= 0.010: assigned_within_10[closest_digit] += 1
		if closest_distance <= 0.020: assigned_within_20[closest_digit] += 1

	var digit_reports := {}
	var minimum_assigned_within_10 := 2147483647
	for digit in chains:
		var distances: Array = distances_by_digit[digit]
		distances.sort()
		var count: int = assigned_vertices[digit]
		minimum_assigned_within_10 = mini(minimum_assigned_within_10, int(assigned_within_10[digit]))
		digit_reports[digit] = {
			"available": count > 0,
			"assigned_surface_vertices": count,
			"assigned_fraction_of_distal_surface": float(count) / maxf(float(distal_points), 1.0),
			"assigned_within_5mm": assigned_within_5[digit],
			"assigned_within_10mm": assigned_within_10[digit],
			"assigned_within_20mm": assigned_within_20[digit],
			"median_assigned_distance_m": distances[int(distances.size() / 2)] if not distances.is_empty() else null,
			"p90_assigned_distance_m": distances[int(floor(float(distances.size() - 1) * 0.90))] if not distances.is_empty() else null
		}
	return {
		"distal_surface_vertices_after_palm_cutoff": distal_points,
		"minimum_assigned_within_10mm_across_five_digits": minimum_assigned_within_10 if minimum_assigned_within_10 != 2147483647 else 0,
		"digits": digit_reports
	}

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

func _point_segment_distance(point: Vector3, segment_start: Vector3, segment_end: Vector3) -> float:
	var segment := segment_end - segment_start
	var denominator := segment.length_squared()
	if denominator <= 0.0000001:
		return point.distance_to(segment_start)
	var ratio := clampf((point - segment_start).dot(segment) / denominator, 0.0, 1.0)
	return point.distance_to(segment_start + segment * ratio)

func _finger_track_report(sk: Skeleton3D, clip: Animation) -> Dictionary:
	var rotation_tracks: Dictionary = {}
	for track_index in clip.get_track_count():
		if clip.track_get_type(track_index) != Animation.TYPE_ROTATION_3D:
			continue
		var path: NodePath = clip.track_get_path(track_index)
		if path.get_subname_count() > 0:
			rotation_tracks[String(path.get_subname(0))] = track_index

	var result := {
		"finger_bone_count": 0,
		"finger_rotation_track_count": 0,
		"animated_finger_rotation_count": 0,
		"sample_count": SAMPLE_COUNT,
		"bones": []
	}
	for bone_index in sk.get_bone_count():
		var bone_name := String(sk.get_bone_name(bone_index))
		if not _is_finger_bone_name(bone_name):
			continue
		result["finger_bone_count"] += 1
		var parent_index := sk.get_bone_parent(bone_index)
		var row := {
			"name": bone_name,
			"parent": sk.get_bone_name(parent_index) if parent_index >= 0 else "",
			"rotation_track": false,
			"key_count": 0,
			"max_rest_relative_rotation_deg": 0.0
		}
		if rotation_tracks.has(bone_name):
			var track_index := int(rotation_tracks[bone_name])
			row["rotation_track"] = true
			row["key_count"] = clip.track_get_key_count(track_index)
			result["finger_rotation_track_count"] += 1
			var rest_q := sk.get_bone_rest(bone_index).basis.get_rotation_quaternion()
			var max_delta := 0.0
			for sample_index in SAMPLE_COUNT:
				var ratio := float(sample_index) / float(SAMPLE_COUNT - 1)
				var current_q := clip.rotation_track_interpolate(track_index, clip.length * ratio)
				var delta_q := (current_q * rest_q.inverse()).normalized()
				var angle := rad_to_deg(2.0 * acos(minf(1.0, absf(delta_q.dot(Quaternion.IDENTITY)))))
				max_delta = maxf(max_delta, angle)
			row["max_rest_relative_rotation_deg"] = max_delta
			if max_delta > 0.5:
				result["animated_finger_rotation_count"] += 1
		result["bones"].append(row)
	return result

func _is_finger_bone_name(bone_name: String) -> bool:
	var lower := bone_name.to_lower()
	for token in ["thumb", "index", "middle", "ring", "pinky", "little", "finger"]:
		if lower.contains(token):
			return true
	return false

func _hand_anatomy_axes(root: Node, sk: Skeleton3D, side: String, is_source: bool, rest_pose: bool) -> Dictionary:
	var hand_name := ("hand_" + side) if is_source else ("LeftHand" if side == "l" else "RightHand")
	var hand_index := sk.find_bone(hand_name)
	if hand_index < 0:
		return {"available": false, "error": "hand bone missing: " + hand_name}
	var hand_transform := sk.global_transform * _bone_transform(sk, hand_index, rest_pose)
	if not is_source:
		# Meshy has no finger bones. Measure the actual deformed surface, not the
		# hand-bone quaternion written by retargeting. The principal axis follows
		# the fingers; the transverse PCA axis resolves the palm normal.
		var target_points: Array[Vector3] = []
		var selected_weight_threshold := 0.05
		for threshold in [0.9, 0.75, 0.5, 0.25, 0.05]:
			var candidate_points: Array[Vector3] = []
			_collect_hand_surface_points(root, sk, hand_index, candidate_points, float(threshold))
			if candidate_points.size() >= 500 or (threshold == 0.05 and candidate_points.size() >= 100):
				target_points = candidate_points
				selected_weight_threshold = float(threshold)
				break
		if target_points.size() < 100:
			return {"available": false, "error": "insufficient skinned target hand surface", "surface_vertices": target_points.size()}
		var centroid := Vector3.ZERO
		for point in target_points:
			centroid += point
		centroid /= float(target_points.size())
		var target_finger := _principal_axis(target_points)
		if target_finger.length() < 0.0001:
			return {"available": false, "error": "target surface finger axis is degenerate"}
		if target_finger.dot(centroid - hand_transform.origin) < 0.0:
			target_finger = -target_finger
		var target_spread := _secondary_axis(target_points, target_finger)
		if target_spread.length() < 0.0001:
			return {"available": false, "error": "target surface spread axis is degenerate"}
		var target_palm := target_finger.cross(target_spread).normalized()
		if target_palm.length() < 0.0001:
			return {"available": false, "error": "target surface palm normal is degenerate"}
		return {
			"available": true,
			"measurement": "skinned_hand_surface_pca",
			"surface_vertices": target_points.size(),
			"hand_weight_threshold": selected_weight_threshold,
			"finger_dir_world": _vec3(target_finger),
			"spread_dir_world": _vec3(target_spread),
			"palm_normal_world": _vec3(target_palm)
		}

	var middle_index := sk.find_bone("middle_03_" + side)
	var index_index := sk.find_bone("index_metacarpal_" + side)
	var pinky_index := sk.find_bone("pinky_metacarpal_" + side)
	var thumb_index := sk.find_bone("thumb_01_" + side)
	if middle_index < 0 or index_index < 0 or pinky_index < 0:
		return {"available": false, "error": "source finger landmarks missing"}
	var middle_world := sk.global_transform * _bone_transform(sk, middle_index, rest_pose)
	var index_world := sk.global_transform * _bone_transform(sk, index_index, rest_pose)
	var pinky_world := sk.global_transform * _bone_transform(sk, pinky_index, rest_pose)
	var finger_dir := (middle_world.origin - hand_transform.origin).normalized()
	if finger_dir.length() < 0.0001:
		return {"available": false, "error": "source finger direction is degenerate"}
	var spread_raw := index_world.origin - pinky_world.origin
	var spread_dir := (spread_raw - finger_dir * spread_raw.dot(finger_dir)).normalized()
	if spread_dir.length() < 0.0001:
		return {"available": false, "error": "source spread direction is degenerate"}
	var thumb_spread_sign := 1.0
	if thumb_index >= 0:
		var thumb_world := sk.global_transform * _bone_transform(sk, thumb_index, rest_pose)
		var thumb_projection := (thumb_world.origin - hand_transform.origin).dot(spread_dir)
		var index_projection := (index_world.origin - hand_transform.origin).dot(spread_dir)
		if absf(thumb_projection) > 0.0001 and absf(index_projection) > 0.0001 and thumb_projection * index_projection < 0.0:
			spread_dir = -spread_dir
			thumb_spread_sign = -1.0
	var palm_normal := finger_dir.cross(spread_dir).normalized()
	if palm_normal.length() < 0.0001:
		return {"available": false, "error": "source palm normal is degenerate"}
	return {
		"available": true,
		"finger_dir_world": _vec3(finger_dir),
		"spread_dir_world": _vec3(spread_dir),
		"palm_normal_world": _vec3(palm_normal),
		"thumb_spread_sign": thumb_spread_sign
	}

func _measure_hands(sk: Skeleton3D, torso_names: Array, left_names: Array, right_names: Array, rest_pose: bool) -> Dictionary:
	var torso_i := sk.find_bone(str(torso_names[0]))
	var li := _indices(sk, left_names)
	var ri := _indices(sk, right_names)
	if torso_i < 0 or li.has(-1) or ri.has(-1):
		return {"available": false}

	var torso := _bone_transform(sk, torso_i, rest_pose)
	var torso_inverse := torso.affine_inverse()
	var left_shoulder := _bone_transform(sk, li[0], rest_pose).origin
	var right_shoulder := _bone_transform(sk, ri[0], rest_pose).origin
	var shoulder_width := maxf(left_shoulder.distance_to(right_shoulder), 0.0001)
	var left := _one_hand(sk, torso_inverse, li, shoulder_width, rest_pose)
	var right := _one_hand(sk, torso_inverse, ri, shoulder_width, rest_pose)
	var left_hand := _bone_transform(sk, li[2], rest_pose)
	var right_hand := _bone_transform(sk, ri[2], rest_pose)
	var gap := left_hand.origin.distance_to(right_hand.origin) / shoulder_width
	var midpoint := torso_inverse * ((left_hand.origin + right_hand.origin) * 0.5)
	return {
		"available": true,
		"shoulder_width_skeleton_units": shoulder_width,
		"left": left,
		"right": right,
		"hands_gap_shoulder_widths": gap,
		"hands_midpoint_torso_normalized": _vec3(midpoint / shoulder_width)
	}

func _one_hand(sk: Skeleton3D, torso_inverse: Transform3D, indices: Array, shoulder_width: float, rest_pose: bool) -> Dictionary:
	var shoulder := _bone_transform(sk, indices[0], rest_pose)
	var elbow := _bone_transform(sk, indices[1], rest_pose)
	var forearm := _bone_transform(sk, indices[1], rest_pose)
	var hand := _bone_transform(sk, indices[2], rest_pose)
	var local_hand := torso_inverse * hand
	var forearm_inverse := forearm.affine_inverse()
	var hand_in_forearm := forearm_inverse * hand
	var torso_q := local_hand.basis.get_rotation_quaternion()
	var forearm_q := hand_in_forearm.basis.get_rotation_quaternion()
	var hand_world := sk.global_transform * hand
	var forearm_world := sk.global_transform * forearm
	var hand_world_q := hand_world.basis.get_rotation_quaternion()
	var forearm_world_q := forearm_world.basis.get_rotation_quaternion()
	return {
		"hand_position_torso_normalized": _vec3(local_hand.origin / shoulder_width),
		"hand_rotation_torso_xyzw": [torso_q.x, torso_q.y, torso_q.z, torso_q.w],
		"hand_rotation_forearm_xyzw": [forearm_q.x, forearm_q.y, forearm_q.z, forearm_q.w],
		"hand_rotation_skeleton_xyzw": [hand.basis.get_rotation_quaternion().x, hand.basis.get_rotation_quaternion().y, hand.basis.get_rotation_quaternion().z, hand.basis.get_rotation_quaternion().w],
		"hand_rotation_world_xyzw": [hand_world_q.x, hand_world_q.y, hand_world_q.z, hand_world_q.w],
		"forearm_rotation_world_xyzw": [forearm_world_q.x, forearm_world_q.y, forearm_world_q.z, forearm_world_q.w],
		"upper_arm_length_shoulder_widths": shoulder.origin.distance_to(elbow.origin) / shoulder_width,
		"forearm_length_shoulder_widths": elbow.origin.distance_to(hand.origin) / shoulder_width
	}

func _bone_transform(sk: Skeleton3D, index: int, rest_pose: bool) -> Transform3D:
	return sk.get_bone_global_rest(index) if rest_pose else sk.get_bone_global_pose(index)

func _frame_info(transform: Transform3D) -> Dictionary:
	var q := transform.basis.get_rotation_quaternion()
	var scale := transform.basis.get_scale()
	return {
		"rotation_xyzw": [q.x, q.y, q.z, q.w],
		"scale": [scale.x, scale.y, scale.z],
		"origin": _vec3(transform.origin)
	}

func _resolve_skin_bind_bone(skin: Skin, sk: Skeleton3D, bind_index: int) -> int:
	if bind_index < 0 or bind_index >= skin.get_bind_count():
		return -1
	# Bind names are the stable identity across imported FBX/GLB skeletons.
	# Prefer exact skeleton-name resolution; use the stored numeric index only
	# as a fallback for assets whose bind name is empty or non-canonical.
	var bind_name := String(skin.get_bind_name(bind_index)).strip_edges()
	if not bind_name.is_empty():
		var by_name := sk.find_bone(bind_name)
		if by_name >= 0:
			return by_name
	var by_index := skin.get_bind_bone(bind_index)
	if by_index >= 0 and by_index < sk.get_bone_count():
		return by_index
	return -1

func _skin_bind_audit(root: Node, sk: Skeleton3D) -> Array[Dictionary]:
	var report: Array[Dictionary] = []
	_collect_skin_bind_audit(root, sk, report)
	return report

func _collect_skin_bind_audit(node: Node, sk: Skeleton3D, report: Array[Dictionary]) -> void:
	if node is MeshInstance3D and node.mesh != null and node.skin != null:
		var skin: Skin = node.skin
		for bind_index in skin.get_bind_count():
			var bind_name := String(skin.get_bind_name(bind_index))
			var numeric_bone := skin.get_bind_bone(bind_index)
			var resolved_bone := _resolve_skin_bind_bone(skin, sk, bind_index)
			report.append({
				"mesh": str(node.get_path()),
				"bind_index": bind_index,
				"bind_name": bind_name,
				"skin_bone_index": numeric_bone,
				"resolved_bone_index": resolved_bone,
				"resolved_bone_name": String(sk.get_bone_name(resolved_bone)) if resolved_bone >= 0 else ""
			})
	for child in node.get_children():
		_collect_skin_bind_audit(child, sk, report)

func _hand_skin_weights(root: Node, sk: Skeleton3D, is_source: bool = false) -> Dictionary:
	var result := {"mesh_instances": 0, "surfaces": 0, "left_hand_weighted_vertices": 0, "right_hand_weighted_vertices": 0, "left_forearm_weighted_vertices": 0, "right_forearm_weighted_vertices": 0}
	var lh := sk.find_bone("hand_l") if is_source else sk.find_bone("LeftHand")
	var rh := sk.find_bone("hand_r") if is_source else sk.find_bone("RightHand")
	var left_forearm_bones: Dictionary = {}
	var right_forearm_bones: Dictionary = {}
	var left_names := ["lowerarm_l", "lowerarm_twist_01_l", "lowerarm_twist_02_l", "lowerarm_correctiveRoot_l", "lowerarm_in_l", "lowerarm_out_l", "lowerarm_fwd_l", "lowerarm_bck_l"] if is_source else ["LeftForeArm"]
	var right_names := ["lowerarm_r", "lowerarm_twist_01_r", "lowerarm_twist_02_r", "lowerarm_correctiveRoot_r", "lowerarm_in_r", "lowerarm_out_r", "lowerarm_fwd_r", "lowerarm_bck_r"] if is_source else ["RightForeArm"]
	for bone_name in left_names:
		var bone_index := sk.find_bone(str(bone_name))
		if bone_index >= 0:
			left_forearm_bones[bone_index] = true
	for bone_name in right_names:
		var bone_index := sk.find_bone(str(bone_name))
		if bone_index >= 0:
			right_forearm_bones[bone_index] = true
	_count_skin_weights(root, sk, result, lh, rh, left_forearm_bones, right_forearm_bones)
	return result

func _forearm_geometry_report(root: Node, sk: Skeleton3D, is_source: bool, use_current_pose: bool = false) -> Dictionary:
	var result := {
		"available": true,
		"units": "meters",
		"method": "skinned surface p95 radial distance per forearm zone; normalized by elbow-to-wrist segment length",
		"pose": "current_animation_pose" if use_current_pose else "bind_rest",
		"forearm_weight_min": 0.15,
		"sides": {}
	}
	for side in ["l", "r"]:
		var forearm_name: String = ("lowerarm_" + str(side)) if is_source else ("LeftForeArm" if side == "l" else "RightForeArm")
		var hand_name: String = ("hand_" + str(side)) if is_source else ("LeftHand" if side == "l" else "RightHand")
		var forearm_index := sk.find_bone(forearm_name)
		var hand_index := sk.find_bone(hand_name)
		if forearm_index < 0 or hand_index < 0:
			result["sides"][side] = {"available": false, "error": "forearm/hand bone missing"}
			continue
		var elbow_local: Transform3D = sk.get_bone_global_pose(forearm_index) if use_current_pose else sk.get_bone_global_rest(forearm_index)
		var wrist_local: Transform3D = sk.get_bone_global_pose(hand_index) if use_current_pose else sk.get_bone_global_rest(hand_index)
		var elbow_world := (sk.global_transform * elbow_local).origin
		var wrist_world := (sk.global_transform * wrist_local).origin
		var segment := wrist_world - elbow_world
		var segment_length := segment.length()
		if segment_length <= 0.0001:
			result["sides"][side] = {"available": false, "error": "forearm segment length is degenerate"}
			continue
		var axis := segment / segment_length
		var forearm_group_indices: Dictionary = {forearm_index: true}
		if is_source:
			for group_bone_name in ["lowerarm_twist_01_" + str(side), "lowerarm_twist_02_" + str(side), "lowerarm_correctiveRoot_" + str(side), "lowerarm_in_" + str(side), "lowerarm_out_" + str(side), "lowerarm_fwd_" + str(side), "lowerarm_bck_" + str(side)]:
				var group_bone_index := sk.find_bone(group_bone_name)
				if group_bone_index >= 0:
					forearm_group_indices[group_bone_index] = true
		var points: Array[Vector3] = []
		var point_weights: Array[float] = []
		_collect_bone_weighted_surface_points(root, sk, forearm_group_indices, points, point_weights, use_current_pose)
		if points.size() < 30:
			result["sides"][side] = {
				"available": false,
				"error": "insufficient forearm-weighted surface vertices",
				"weighted_vertices": points.size(),
				"segment_length_m": segment_length
			}
			continue
		var zones: Array[Dictionary] = [
			{"name": "proximal", "min": 0.10, "max": 0.30},
			{"name": "middle", "min": 0.40, "max": 0.60},
			{"name": "distal", "min": 0.70, "max": 0.90}
		]
		var zone_reports := {}
		for zone in zones:
			var slice_points: Array[Vector3] = []
			var slice_weights: Array[float] = []
			for point_index in points.size():
				var point: Vector3 = points[point_index]
				var t := (point - elbow_world).dot(axis) / segment_length
				if t >= float(zone["min"]) and t < float(zone["max"]):
					slice_points.append(point)
					slice_weights.append(point_weights[point_index])
			if slice_points.size() < 12:
				zone_reports[zone["name"]] = {
					"available": false,
					"surface_vertices": slice_points.size()
				}
				continue
			var centroid := Vector3.ZERO
			for point in slice_points:
				centroid += point
			centroid /= float(slice_points.size())
			var radii: Array[float] = []
			for point in slice_points:
				var offset := point - centroid
				var radial := offset - axis * offset.dot(axis)
				radii.append(radial.length())
			radii.sort()
			var p50_index := int(floor(float(radii.size() - 1) * 0.50))
			var p90_index := int(floor(float(radii.size() - 1) * 0.90))
			var p95_index := int(floor(float(radii.size() - 1) * 0.95))
			var p95_radius := radii[p95_index]
			var mean_forearm_weight := 0.0
			for forearm_weight in slice_weights:
				mean_forearm_weight += forearm_weight
			mean_forearm_weight /= float(maxi(slice_weights.size(), 1))
			zone_reports[zone["name"]] = {
				"available": true,
				"surface_vertices": slice_points.size(),
				"mean_forearm_weight": mean_forearm_weight,
				"p50_radius_m": radii[p50_index],
				"p90_radius_m": radii[p90_index],
				"p95_radius_m": p95_radius,
				"p95_radius_over_segment_length": p95_radius / segment_length
			}
		result["sides"][side] = {
			"available": true,
			"forearm_bone": forearm_name,
			"forearm_group_bones": forearm_group_indices.keys().map(func(index): return String(sk.get_bone_name(int(index)))),
			"segment_length_m": segment_length,
			"forearm_weighted_surface_vertices": points.size(),
			"zones": zone_reports
		}
	return result


func _collect_bone_weighted_surface_points(node: Node, sk: Skeleton3D, target_bone_indices: Dictionary, points: Array[Vector3], point_weights: Array[float], use_current_pose: bool) -> void:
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
			var influences := weights.size() / vertices.size()
			for vertex_index in vertices.size():
				var forearm_weight := 0.0
				var skinned_world_position := Vector3.ZERO
				var total_weight := 0.0
				for slot in influences:
					var offset := vertex_index * influences + slot
					var bind_index := bind_indices[offset]
					var weight := weights[offset]
					if weight <= 0.000001 or bind_index < 0 or bind_index >= skin.get_bind_count():
						continue
					var bone_index := _resolve_skin_bind_bone(skin, sk, bind_index)
					if bone_index < 0 or bone_index >= sk.get_bone_count():
						continue
					if target_bone_indices.has(bone_index):
						forearm_weight += weight
					var bone_transform: Transform3D = sk.get_bone_global_pose(bone_index) if use_current_pose else sk.get_bone_global_rest(bone_index)
					var skin_matrix: Transform3D = (
						sk.global_transform
						* bone_transform
						* skin.get_bind_pose(bind_index)
					)
					skinned_world_position += (skin_matrix * vertices[vertex_index]) * weight
					total_weight += weight
				if forearm_weight >= 0.15 and total_weight > 0.000001:
					points.append(skinned_world_position / total_weight)
					point_weights.append(forearm_weight)
	for child in node.get_children():
		_collect_bone_weighted_surface_points(child, sk, target_bone_indices, points, point_weights, use_current_pose)


func _count_skin_weights(node: Node, sk: Skeleton3D, result: Dictionary, lh: int, rh: int, left_forearm_bones: Dictionary, right_forearm_bones: Dictionary) -> void:
	if node is MeshInstance3D and node.mesh != null:
		result["mesh_instances"] += 1
		for surface in node.mesh.get_surface_count():
			result["surfaces"] += 1
			var arrays: Array = node.mesh.surface_get_arrays(surface)
			if arrays.size() <= Mesh.ARRAY_WEIGHTS or arrays[Mesh.ARRAY_BONES] == null or arrays[Mesh.ARRAY_WEIGHTS] == null:
				continue
			var bones: PackedInt32Array = arrays[Mesh.ARRAY_BONES]
			var weights: PackedFloat32Array = arrays[Mesh.ARRAY_WEIGHTS]
			var vertices: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
			var skin: Skin = node.skin
			if weights.size() > 0 and bones.size() == weights.size() and vertices.size() > 0 and weights.size() % vertices.size() == 0:
				var influences := weights.size() / vertices.size()
				for vertex in vertices.size():
					var left_hand_weighted := false
					var right_hand_weighted := false
					var left_forearm_weighted := false
					var right_forearm_weighted := false
					for slot in influences:
						var offset := vertex * influences + slot
						var bind_index := bones[offset]
						var weight := weights[offset]
						if weight <= 0.05:
							continue
						var bone_index := _resolve_skin_bind_bone(skin, sk, bind_index) if skin != null and bind_index >= 0 and bind_index < skin.get_bind_count() else -1
						if bone_index == lh or _is_bone_descendant_of(sk, bone_index, lh):
							left_hand_weighted = true
						if bone_index == rh or _is_bone_descendant_of(sk, bone_index, rh):
							right_hand_weighted = true
						if left_forearm_bones.has(bone_index): left_forearm_weighted = true
						if right_forearm_bones.has(bone_index): right_forearm_weighted = true
					if left_hand_weighted:
						result["left_hand_weighted_vertices"] += 1
					if right_hand_weighted:
						result["right_hand_weighted_vertices"] += 1
					if left_forearm_weighted:
						result["left_forearm_weighted_vertices"] += 1
					if right_forearm_weighted:
						result["right_forearm_weighted_vertices"] += 1
	for child in node.get_children():
		_count_skin_weights(child, sk, result, lh, rh, left_forearm_bones, right_forearm_bones)

func _indices(sk: Skeleton3D, names: Array) -> Array:
	var result: Array = []
	for name in names:
		result.append(sk.find_bone(str(name)))
	return result

func _arm_bone_indices(sk: Skeleton3D) -> Dictionary:
	return {
		"left": _indices(sk, ["LeftShoulder", "LeftArm", "LeftForeArm", "LeftHand", "clavicle_l", "upperarm_l", "lowerarm_l", "hand_l"]),
		"right": _indices(sk, ["RightShoulder", "RightArm", "RightForeArm", "RightHand", "clavicle_r", "upperarm_r", "lowerarm_r", "hand_r"])
	}

func _vec3(v: Vector3) -> Array:
	return [v.x, v.y, v.z]

func _find_skeleton(node: Node) -> Skeleton3D:
	if node is Skeleton3D: return node
	for child in node.get_children():
		var found := _find_skeleton(child)
		if found != null: return found
	return null

func _find_player(node: Node) -> AnimationPlayer:
	if node is AnimationPlayer: return node
	for child in node.get_children():
		var found := _find_player(child)
		if found != null: return found
	return null

func _args(user_args: PackedStringArray) -> Dictionary:
	var result := {}
	var index := 0
	while index < user_args.size():
		if user_args[index].begins_with("--") and index + 1 < user_args.size():
			result[user_args[index].substr(2)] = user_args[index + 1]
			index += 2
		else:
			index += 1
	return result

func _fail(message: String) -> void:
	push_error(message)
	quit(1)