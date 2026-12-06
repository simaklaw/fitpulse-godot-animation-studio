extends SceneTree
## Unit tests for the unified T3.2 quaternion rest-offset convention.

const RetargetMath = preload("res://animation-pipeline/tools/retarget_math.gd")
var failures := 0

func _initialize() -> void:
	_test_rest_identity()
	_test_full_swing_and_twist()
	_test_parent_local_reconstruction()
	_test_offset_accounts_for_skeleton_world_frames()
	_test_offset_is_not_swing_only()
	_test_segment_direction_alignment()
	print("RETARGET MATH TESTS: %s" % ("PASS" if failures == 0 else "FAIL"))
	quit(0 if failures == 0 else 1)

func _check(condition: bool, label: String) -> void:
	if condition:
		print("PASS: " + label)
	else:
		failures += 1
		push_error("FAIL: " + label)

func _test_rest_identity() -> void:
	var source_rest := Quaternion(Vector3.UP,deg_to_rad(17.0))
	var target_rest := Quaternion(Vector3.RIGHT,deg_to_rad(-31.0))
	var offset := RetargetMath.make_rest_offset(source_rest,target_rest)
	var reconstructed := RetargetMath.retarget_global(source_rest,offset)
	_check(RetargetMath.angular_distance_degrees(reconstructed,target_rest) <= 0.5,"rest pose identity <= 0.5 degrees")

func _test_full_swing_and_twist() -> void:
	var source_rest := Quaternion(Vector3.UP,deg_to_rad(12.0))
	var target_rest := Quaternion(Vector3.RIGHT,deg_to_rad(28.0))
	var offset := RetargetMath.make_rest_offset(source_rest,target_rest)
	var swing := Quaternion(Vector3.RIGHT,deg_to_rad(43.0))
	var twist := Quaternion(Vector3.UP,deg_to_rad(67.0))
	var source_animated := (swing * twist * source_rest).normalized()
	var actual := RetargetMath.retarget_global(source_animated,offset)
	var expected := (source_animated * source_rest.inverse() * target_rest).normalized()
	_check(RetargetMath.angular_distance_degrees(actual,expected) <= 0.001,"full quaternion transfer preserves swing + twist")

func _test_parent_local_reconstruction() -> void:
	var parent_global := Quaternion(Vector3.UP,deg_to_rad(39.0))
	var desired_global := Quaternion(Vector3.RIGHT,deg_to_rad(-54.0)) * Quaternion(Vector3.FORWARD,deg_to_rad(21.0))
	var local := RetargetMath.target_local(parent_global,desired_global)
	var reconstructed := (parent_global * local).normalized()
	_check(RetargetMath.angular_distance_degrees(reconstructed,desired_global) <= 0.001,"parent global * local reconstructs desired target global")

func _test_offset_accounts_for_skeleton_world_frames() -> void:
	var source_skeleton_world := Quaternion(Vector3.UP,deg_to_rad(90.0))
	var target_skeleton_world := Quaternion(Vector3.RIGHT,deg_to_rad(-25.0))
	var source_bone_rest := Quaternion(Vector3.FORWARD,deg_to_rad(13.0))
	var target_bone_rest := Quaternion(Vector3.UP,deg_to_rad(52.0))
	var source_rest_world := (source_skeleton_world*source_bone_rest).normalized()
	var target_rest_world := (target_skeleton_world*target_bone_rest).normalized()
	var offset := RetargetMath.make_rest_offset(source_rest_world,target_rest_world)
	var source_motion_local := Quaternion(Vector3.RIGHT,deg_to_rad(38.0))*source_bone_rest
	var source_motion_world := (source_skeleton_world*source_motion_local).normalized()
	var target_motion_world := RetargetMath.retarget_global(source_motion_world,offset)
	var target_motion_local := (target_skeleton_world.inverse()*target_motion_world).normalized()
	var target_world_rebuilt := (target_skeleton_world*target_motion_local).normalized()
	_check(RetargetMath.angular_distance_degrees(target_world_rebuilt,target_motion_world) <= 0.001,"root coordinate frames included in global rest-offset transfer")

func _test_offset_is_not_swing_only() -> void:
	var source_rest := Quaternion(Vector3.UP,deg_to_rad(5.0))
	var target_rest := Quaternion(Vector3.FORWARD,deg_to_rad(36.0))
	var offset := RetargetMath.make_rest_offset(source_rest,target_rest)
	var swing := Quaternion(Vector3.RIGHT,deg_to_rad(30.0))
	var twist := Quaternion(Vector3.UP,deg_to_rad(80.0))
	var animated := (swing * twist * source_rest).normalized()
	var full_result := RetargetMath.retarget_global(animated,offset)
	var swing_only := RetargetMath.retarget_global((swing * source_rest).normalized(),offset)
	_check(RetargetMath.angular_distance_degrees(full_result,swing_only) > 10.0,"twist component is retained (not swing-only)")


func _test_segment_direction_alignment() -> void:
	var target_rest_global := (Quaternion(Vector3.UP, deg_to_rad(28.0)) * Quaternion(Vector3.RIGHT, deg_to_rad(-17.0))).normalized()
	var target_rest_direction := (target_rest_global * Vector3.DOWN).normalized()
	var source_pose_direction := Vector3(0.31, -0.62, 0.72).normalized()
	var aligned_global := RetargetMath.align_bone_global_to_segment(target_rest_direction, source_pose_direction, target_rest_global)
	var target_local_segment := (target_rest_global.inverse() * target_rest_direction).normalized()
	var actual_direction := (aligned_global * target_local_segment).normalized()
	_check(actual_direction.angle_to(source_pose_direction) <= deg_to_rad(0.01), "segment-direction remap aligns target bone axis to source mocap segment")
	_check(absf(aligned_global.length() - 1.0) <= 0.00001, "segment-direction remap returns a normalized quaternion")
