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
		"task": "T3.1-hand-transfer-diagnostic",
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
		"source_hand_skin_weights": _hand_skin_weights(source_root, source_skeleton),
		"target_hand_skin_weights": _hand_skin_weights(target_root, target_skeleton),
		"source_finger_tracks": _finger_track_report(source_skeleton, source_clip),
		"finger_geometry_fit": _finger_geometry_fit_report(source_root, target_root, source_skeleton, target_skeleton),
		"source_rest_pose": _measure_hands(source_skeleton, ["spine_03"], ["upperarm_l", "lowerarm_l", "hand_l"], ["upperarm_r", "lowerarm_r", "hand_r"], true),
		"target_rest_pose": _measure_hands(target_skeleton, ["Spine"], ["LeftArm", "LeftForeArm", "LeftHand"], ["RightArm", "RightForeArm", "RightHand"], true),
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



func _finger_geometry_fit_report(source_root: Node, target_root: Node, source_sk: Skeleton3D, target_sk: Skeleton3D) -> Dictionary:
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
		for bone_name in source_finger_names:
			var bone_index := source_sk.find_bone(str(bone_name))
			if bone_index < 0:
				continue
			var relative := source_hand_rest.affine_inverse() * source_sk.get_bone_global_rest(bone_index)
			source_relative_origins[bone_name] = relative.origin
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
		var best_score := -1
		var best_variant := ""
		var best_bone_origins: Dictionary = {}
		var best_digit_reports: Dictionary = {}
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
			var candidate_fit := _finger_surface_fit(
				candidate_origins,
				target_points,
				side,
				target_hand_rest_world.origin,
				target_finger_axis_world,
				target_radius
			)
			var score := int(candidate_fit["minimum_assigned_within_10mm_across_five_digits"])
			var variant_key := "spread_sign_" + str(spread_sign)
			alignment_variants[variant_key] = {
				"vertices_within_10mm_total": score,
				"source_spread_axis_local": _vec3(source_spread_axis),
				"target_spread_axis_local": _vec3(target_spread_candidate),
				"alignment_angle_deg": rad_to_deg(Quaternion.IDENTITY.angle_to(alignment_basis.get_rotation_quaternion())),
				"digit_surface_fit": candidate_fit
			}
			if score > best_score:
				best_score = score
				best_variant = variant_key
				best_bone_origins = candidate_origins
				best_digit_reports = candidate_fit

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
			"alignment_variants": alignment_variants,
			"candidate_joint_origins_target_skeleton": best_bone_origins,
			"digit_surface_fit": best_digit_reports
		}
	return report

func _collect_hand_surface_points(node: Node, sk: Skeleton3D, hand_index: int, points: Array[Vector3]) -> void:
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
					var bone_index := skin.get_bind_bone(bind_index)
					if bone_index < 0 or bone_index >= sk.get_bone_count():
						var bind_name := String(skin.get_bind_name(bind_index))
						bone_index = sk.find_bone(bind_name)
					if bone_index < 0 or bone_index >= sk.get_bone_count():
						continue
					if bone_index == hand_index:
						hand_weight = maxf(hand_weight, weight)
					var skin_matrix: Transform3D = (
						sk.global_transform
						* sk.get_bone_global_pose(bone_index)
						* skin.get_bind_pose(bind_index)
					)
					skinned_world_position += (skin_matrix * vertices[vertex_index]) * weight
					total_weight += weight
				if hand_weight > 0.05 and total_weight > 0.000001:
					points.append(skinned_world_position / total_weight)
	for child in node.get_children():
		_collect_hand_surface_points(child, sk, hand_index, points)


 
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
					var bone_index := skin.get_bind_bone(bind_index)
					if bone_index < 0 or bone_index >= sk.get_bone_count():
						var bind_name := String(skin.get_bind_name(bind_index))
						bone_index = sk.find_bone(bind_name)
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

func _hand_skin_weights(root: Node, sk: Skeleton3D) -> Dictionary:
	var result := {"mesh_instances": 0, "surfaces": 0, "left_hand_weighted_vertices": 0, "right_hand_weighted_vertices": 0, "left_forearm_weighted_vertices": 0, "right_forearm_weighted_vertices": 0}
	var lh := sk.find_bone("LeftHand")
	var rh := sk.find_bone("RightHand")
	var lf := sk.find_bone("LeftForeArm")
	var rf := sk.find_bone("RightForeArm")
	_count_skin_weights(root, sk, result, lh, rh, lf, rf)
	return result

func _count_skin_weights(node: Node, sk: Skeleton3D, result: Dictionary, lh: int, rh: int, lf: int, rf: int) -> void:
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
					for slot in influences:
						var offset := vertex * influences + slot
						var bind_index := bones[offset]
						var weight := weights[offset]
						if weight <= 0.05:
							continue
						var bone_index := skin.get_bind_bone(bind_index) if skin != null and bind_index >= 0 and bind_index < skin.get_bind_count() else bind_index
						if bone_index == lh: result["left_hand_weighted_vertices"] += 1
						if bone_index == rh: result["right_hand_weighted_vertices"] += 1
						if bone_index == lf: result["left_forearm_weighted_vertices"] += 1
						if bone_index == rf: result["right_forearm_weighted_vertices"] += 1
	for child in node.get_children():
		_count_skin_weights(child, sk, result, lh, rh, lf, rf)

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
