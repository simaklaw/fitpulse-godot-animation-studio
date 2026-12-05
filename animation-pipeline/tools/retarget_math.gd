extends RefCounted
## Unified source-global to target-global quaternion retarget convention.
## Quaternion multiplication order is explicit and preserves full swing + twist.

static func make_rest_offset(source_rest_global: Quaternion, target_rest_global: Quaternion) -> Quaternion:
	return (source_rest_global.inverse() * target_rest_global).normalized()

static func retarget_global(source_animated_global: Quaternion, rest_offset: Quaternion) -> Quaternion:
	return (source_animated_global * rest_offset).normalized()

static func target_local(parent_global: Quaternion, desired_global: Quaternion) -> Quaternion:
	return (parent_global.inverse() * desired_global).normalized()

static func align_bone_global_to_segment(target_rest_direction_world: Vector3, source_pose_direction_world: Vector3, target_rest_global_world: Quaternion) -> Quaternion:
	# Rotate the target bone's rest orientation by the shortest world-space swing
	# that aligns its rest segment direction with the current source mocap segment.
	# The target bone length is unchanged; no position keys or procedural motion are added.
	if target_rest_direction_world.length_squared() <= 0.00000001 or source_pose_direction_world.length_squared() <= 0.00000001:
		return target_rest_global_world.normalized()
	var swing := Quaternion(target_rest_direction_world.normalized(), source_pose_direction_world.normalized())
	return (swing * target_rest_global_world).normalized()

static func angular_distance_degrees(a: Quaternion, b: Quaternion) -> float:
	var dot := clampf(absf(a.normalized().dot(b.normalized())), 0.0, 1.0)
	return rad_to_deg(2.0 * acos(dot))
