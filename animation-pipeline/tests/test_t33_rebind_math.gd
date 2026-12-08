extends SceneTree
## Runtime tests for the inverse-bind matrix calculations used by T3.3.

const RebindMath = preload("res://animation-pipeline/tools/t33_rebind_math.gd")
var failures: Array[String] = []

func _initialize() -> void:
	_test_identity_bind()
	_test_rotated_scaled_world_transforms()
	_test_skeleton_alignment_and_mesh_world_transform()
	_test_singular_bone_transform_is_rejected()
	_test_rebind_bind_pose_identity()
	_test_rebind_bind_pose_converts_metres_to_centimetres()
	_test_rebind_bind_pose_preserves_root_alignment()
	_test_rebind_bind_pose_rejects_singular_source()
	if failures.is_empty():
		print("T33_REBIND_MATH_TESTS: PASS")
		quit(0)
	else:
		for failure: String in failures:
			push_error(failure)
		quit(1)

func _test_identity_bind() -> void:
	var result: Dictionary = RebindMath.calculate_inverse_bind(Transform3D.IDENTITY, Transform3D.IDENTITY)
	_expect(bool(result.get("ok", false)), "identity transforms should produce an inverse bind")
	if bool(result.get("ok", false)):
		_expect(float(result.translation_error) <= 0.000001, "identity translation residual should be zero")
		_expect(float(result.basis_error) <= 0.000001, "identity basis residual should be zero")

func _test_rotated_scaled_world_transforms() -> void:
	var bone_basis: Basis = Basis(Vector3(0.3, 0.7, 0.2).normalized(), 0.83).scaled(Vector3(1.2, 0.9, 1.1))
	var mesh_basis: Basis = Basis(Vector3(0.1, 0.2, 0.9).normalized(), -0.41).scaled(Vector3(0.7, 1.4, 1.05))
	var bone_world: Transform3D = Transform3D(bone_basis, Vector3(3.0, -2.0, 7.0))
	var mesh_world: Transform3D = Transform3D(mesh_basis, Vector3(-4.0, 5.0, 2.0))
	var result: Dictionary = RebindMath.calculate_inverse_bind(bone_world, mesh_world)
	_expect(bool(result.get("ok", false)), "rotated/scaled transforms should produce an inverse bind")
	if bool(result.get("ok", false)):
		_expect(float(result.translation_error) <= 0.00001, "rotated/scaled translation residual should be near zero")
		_expect(float(result.basis_error) <= 0.00001, "rotated/scaled basis residual should be near zero")

func _test_skeleton_alignment_and_mesh_world_transform() -> void:
	var source_bone_local: Transform3D = Transform3D(Basis(Vector3.UP, 0.25), Vector3(0.0, 1.7, 0.2))
	var source_skeleton_world: Transform3D = Transform3D(Basis(Vector3.RIGHT, -0.3).scaled(Vector3.ONE * 99.794), Vector3(14.0, 21.0, -8.0))
	var target_skeleton_world: Transform3D = Transform3D(Basis(Vector3.FORWARD, 0.7), Vector3(-3.0, 4.0, 6.0))
	var root_alignment: Basis = Basis(Vector3.UP, -0.52).scaled(Vector3.ONE * 99.794)
	var pelvis_translation: Vector3 = Vector3(97.0, -105.0, 3.0)
	var source_to_target: Transform3D = Transform3D(root_alignment, pelvis_translation)
	var aligned_bone_world: Transform3D = target_skeleton_world * source_to_target * source_bone_local
	var mesh_world: Transform3D = Transform3D(Basis(Vector3.UP, 0.12), Vector3(2.0, 0.5, -1.0))
	var result: Dictionary = RebindMath.calculate_inverse_bind(aligned_bone_world, mesh_world)
	_expect(bool(result.get("ok", false)), "aligned source bone should produce an inverse bind")
	if bool(result.get("ok", false)):
		_expect(float(result.translation_error) <= 0.0001, "aligned source rest should reconstruct mesh world translation")
		_expect(float(result.basis_error) <= 0.0001, "aligned source rest should reconstruct mesh world basis")

func _test_singular_bone_transform_is_rejected() -> void:
	var singular: Transform3D = Transform3D(Basis(Vector3.ZERO, Vector3.ZERO, Vector3.ZERO), Vector3.ZERO)
	var result: Dictionary = RebindMath.calculate_inverse_bind(singular, Transform3D.IDENTITY)
	_expect(not bool(result.get("ok", false)), "singular bone rest transform must be rejected")

func _test_rebind_bind_pose_identity() -> void:
	var result: Dictionary = RebindMath.calculate_rebind_bind_pose(Transform3D.IDENTITY, Transform3D.IDENTITY, Transform3D.IDENTITY, Transform3D.IDENTITY, 1.0)
	_expect(bool(result.get("ok", false)), "identity rebind should succeed")
	if bool(result.get("ok", false)):
		_expect(float(result.translation_error) <= 0.000001, "identity rebind translation residual should be zero")
		_expect(float(result.basis_error) <= 0.000001, "identity rebind basis residual should be zero")
		var bind_pose: Transform3D = result["bind_pose"]
		_expect(bind_pose.origin.distance_to(Vector3.ZERO) <= 0.000001, "identity rebind bind pose should be at the origin")

func _test_rebind_bind_pose_converts_metres_to_centimetres() -> void:
	# Source bone 1 m above the source root, target bone 100 cm above the target root,
	# Meshy skin bind pose converts mesh metres into target bone centimetres.
	var source_bone_rest: Transform3D = Transform3D(Basis(), Vector3(0.0, 1.0, 0.0))
	var target_bone_rest: Transform3D = Transform3D(Basis(), Vector3(0.0, 100.0, 0.0))
	var original_bind: Transform3D = Transform3D(Basis().scaled(Vector3.ONE * 100.0), Vector3.ZERO)
	var result: Dictionary = RebindMath.calculate_rebind_bind_pose(source_bone_rest, target_bone_rest, original_bind, Transform3D.IDENTITY, 100.0)
	_expect(bool(result.get("ok", false)), "unit converting rebind should succeed")
	if bool(result.get("ok", false)):
		_expect(float(result.translation_error) <= 0.000001, "unit converting rebind translation residual should be zero")
		_expect(float(result.basis_error) <= 0.000001, "unit converting rebind basis residual should be zero")
		# A mesh vertex at the mesh origin sits on the bone, so the bind pose keeps it there.
		var bind_pose: Transform3D = result["bind_pose"]
		_expect(bind_pose.origin.distance_to(Vector3.ZERO) <= 0.000001, "unit converting rebind should keep the mesh origin on the source bone")
		# At rest Godot computes source_bone_rest * bind_pose, which lands on the source bone.
		var rest_product: Transform3D = result["rest_product"]
		_expect(rest_product.origin.distance_to(Vector3(0.0, 1.0, 0.0)) <= 0.000001, "unit converting rebind rest product should sit on the source bone")

func _test_rebind_bind_pose_preserves_root_alignment() -> void:
	var root_alignment: Transform3D = Transform3D(Basis(Vector3.UP, 0.5), Vector3(3.0, 0.0, -2.0))
	var source_bone_rest: Transform3D = Transform3D(Basis(Vector3.FORWARD, 0.2), Vector3(0.0, 0.9, 0.1))
	var target_bone_rest: Transform3D = Transform3D(Basis(Vector3.RIGHT, -0.3), Vector3(1.0, 90.0, -4.0))
	var original_bind: Transform3D = Transform3D(Basis().scaled(Vector3.ONE * 100.0), Vector3(2.0, 0.0, 0.0))
	var result: Dictionary = RebindMath.calculate_rebind_bind_pose(source_bone_rest, target_bone_rest, original_bind, root_alignment, 100.0)
	_expect(bool(result.get("ok", false)), "root aligned rebind should succeed")
	if bool(result.get("ok", false)):
		_expect(float(result.translation_error) <= 0.000001, "root aligned rebind translation residual should be zero")
		_expect(float(result.basis_error) <= 0.000001, "root aligned rebind basis residual should be zero")
		var determinant: float = absf(float(result.determinant))
		_expect(determinant > 0.000001, "root aligned rebind bind pose must not be singular")

func _test_rebind_bind_pose_rejects_singular_source() -> void:
	var singular: Transform3D = Transform3D(Basis(Vector3.ZERO, Vector3.ZERO, Vector3.ZERO), Vector3.ZERO)
	var result: Dictionary = RebindMath.calculate_rebind_bind_pose(singular, Transform3D.IDENTITY, Transform3D.IDENTITY, Transform3D.IDENTITY, 100.0)
	_expect(not bool(result.get("ok", false)), "singular source bone rest must be rejected")

func _expect(condition: bool, message: String) -> void:
	if not condition:
		failures.append(message)
