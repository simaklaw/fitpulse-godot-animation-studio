extends RefCounted
## Unified source-global to target-global quaternion retarget convention.
## Quaternion multiplication order is explicit and preserves full swing + twist.

static func make_rest_offset(source_rest_global: Quaternion, target_rest_global: Quaternion) -> Quaternion:
	return (source_rest_global.inverse() * target_rest_global).normalized()

static func retarget_global(source_animated_global: Quaternion, rest_offset: Quaternion) -> Quaternion:
	return (source_animated_global * rest_offset).normalized()

static func target_local(parent_global: Quaternion, desired_global: Quaternion) -> Quaternion:
	return (parent_global.inverse() * desired_global).normalized()

static func angular_distance_degrees(a: Quaternion, b: Quaternion) -> float:
	var dot := clampf(absf(a.normalized().dot(b.normalized())), 0.0, 1.0)
	return rad_to_deg(2.0 * acos(dot))
