extends SceneTree
## Runtime tests for the T3.4 rig-fit maths (joint fit onto the source rig).

const RigFitMath = preload("res://animation-pipeline/tools/t34_rigfit_math.gd")
var failures: Array[String] = []

func _initialize() -> void:
	_test_swing_between_same_vector()
	_test_swing_between_perpendicular()
	_test_swing_between_opposite()
	_test_scale_along_axis()
	_test_frame_from_directions_is_orthonormal()
	_test_compute_alignment_identity()
	_test_compute_alignment_rotated()
	_test_fit_rig_places_primary_child()
	_test_fit_rig_respects_the_stretch_cap()
	_test_fit_rig_root_receives_its_pose()
	_test_skin_vertex_at_rest_is_identity()
	_test_skin_vertex_follows_a_bone()
	if failures.is_empty():
		print("T34_RIGFIT_MATH_TESTS: PASS")
		quit(0)
	else:
		for failure: String in failures:
			push_error(failure)
		quit(1)

func _expect(condition: bool, message: String) -> void:
	if not condition:
		failures.append(message)

func _test_swing_between_same_vector() -> void:
	var swing: Quaternion = RigFitMath.swing_between(Vector3(0, 1, 0), Vector3(0, 1, 0))
	_expect(swing.angle_to(Quaternion.IDENTITY) < 0.000001, "swing between equal vectors must be the identity")

func _test_swing_between_perpendicular() -> void:
	var swing: Quaternion = RigFitMath.swing_between(Vector3(1, 0, 0), Vector3(0, 1, 0))
	var rotated: Vector3 = swing * Vector3(1, 0, 0)
	_expect(rotated.distance_to(Vector3(0, 1, 0)) < 0.0001, "swing must rotate onto the target direction")

func _test_swing_between_opposite() -> void:
	var swing: Quaternion = RigFitMath.swing_between(Vector3(1, 0, 0), Vector3(-1, 0, 0))
	var rotated: Vector3 = swing * Vector3(1, 0, 0)
	_expect(rotated.distance_to(Vector3(-1, 0, 0)) < 0.0001, "swing must handle a 180 degree flip")

func _test_scale_along_axis() -> void:
	var axis: Vector3 = Vector3(0, 1, 0)
	var scaled: Basis = RigFitMath.scale_along(axis, 2.0)
	_expect(absf((scaled * Vector3(0, 1, 0)).length() - 2.0) < 0.0001, "the axis must be stretched by the factor")
	var perpendicular: Vector3 = Vector3(1, 0, 0)
	_expect((scaled * perpendicular).length() - 1.0 < 0.0001, "the perpendicular plane must stay untouched")
	# An arbitrary axis must not degrade into a diagonal scale.
	var oblique: Basis = RigFitMath.scale_along(Vector3(0.6, 0.8, 0.0), 1.5)
	var along: Vector3 = Vector3(0.6, 0.8, 0.0)
	_expect(absf((oblique * along).length() - 1.5) < 0.0001, "an oblique axis must be stretched along itself")
	var side: Vector3 = Vector3(-0.8, 0.6, 0.0)
	_expect(absf((oblique * side).length() - 1.0) < 0.0001, "the plane orthogonal to an oblique axis must stay untouched")

func _test_frame_from_directions_is_orthonormal() -> void:
	var frame: Basis = RigFitMath.frame_from_directions(Vector3(1, 0, 0), Vector3(0, 1, 0), Vector3(0, 0, 1))
	_expect(frame.x.length() > 0.999 and frame.y.length() > 0.999 and frame.z.length() > 0.999, "the frame axes must be unit length")
	_expect(frame.x.dot(frame.y) < 0.0001 and frame.x.dot(frame.z) < 0.0001 and frame.y.dot(frame.z) < 0.0001, "the frame axes must be orthogonal")
	_expect(frame.x.cross(frame.y).dot(frame.z) > 0.999, "the frame must be right handed")

func _test_compute_alignment_identity() -> void:
	var alignment: Dictionary = RigFitMath.compute_alignment(
		Vector3(1, 0, 0), Vector3(0, 1, 0), Vector3(0, 0, 1),
		Vector3(1, 0, 0), Vector3(0, 1, 0), Vector3(0, 0, 1))
	_expect(float(alignment["angle_from_identity_deg"]) < 0.001, "identical anatomy must give an identity alignment")

func _test_compute_alignment_rotated() -> void:
	var alignment: Dictionary = RigFitMath.compute_alignment(
		Vector3(1, 0, 0), Vector3(0, 1, 0), Vector3(0, 0, 1),
		Vector3(0, 0, 1), Vector3(0, 1, 0), Vector3(-1, 0, 0))
	_expect(absf(float(alignment["angle_from_identity_deg"]) - 90.0) < 0.01, "a 90 degree yaw must be detected")

func _test_fit_rig_places_primary_child() -> void:
	var rest: Array[Transform3D] = [
		Transform3D(Basis.IDENTITY, Vector3(0, 100, 0)),
		Transform3D(Basis.IDENTITY, Vector3(10, 90, 0)),
	]
	var parents: Array[int] = [-1, 0]
	var targets: Array[Vector3] = [Vector3(0, 100, 0), Vector3(15, 95, 0)]
	var primary: Array[int] = [1, -1]
	var caps: Array[float] = [2.0, 1.0]
	var fit: Dictionary = RigFitMath.fit_rig(rest, parents, targets, primary, caps)
	var posed: Array = fit["posed"]
	_expect(((posed[1] as Transform3D).origin - targets[1]).length() < 0.0001, "the primary child must land on its target joint")

func _test_fit_rig_respects_the_stretch_cap() -> void:
	var rest: Array[Transform3D] = [
		Transform3D(Basis.IDENTITY, Vector3(0, 100, 0)),
		Transform3D(Basis.IDENTITY, Vector3(0, 80, 0)),
	]
	var parents: Array[int] = [-1, 0]
	var targets: Array[Vector3] = [Vector3(0, 100, 0), Vector3(0, 40, 0)]
	var primary: Array[int] = [1, -1]
	var caps: Array[float] = [1.2, 1.0]
	var fit: Dictionary = RigFitMath.fit_rig(rest, parents, targets, primary, caps)
	var links: Array = fit["links"]
	_expect(float(links[0]["applied_factor"]) <= 1.2 + 0.0001, "the stretch factor must respect the cap")
	_expect(bool(links[0]["capped"]), "a capped link must be reported as capped")
	var posed: Array = fit["posed"]
	var residual: float = ((posed[1] as Transform3D).origin - targets[1]).length()
	_expect(residual > 0.0, "a capped link must leave a joint residual")

func _test_fit_rig_root_receives_its_pose() -> void:
	var rest: Array[Transform3D] = [
		Transform3D(Basis.IDENTITY, Vector3(0, 100, 0)),
		Transform3D(Basis.IDENTITY, Vector3(10, 90, 0)),
	]
	var parents: Array[int] = [-1, 0]
	var targets: Array[Vector3] = [Vector3(0, 100, 0), Vector3(15, 95, 0)]
	var primary: Array[int] = [1, -1]
	var caps: Array[float] = [2.0, 1.0]
	var fit: Dictionary = RigFitMath.fit_rig(rest, parents, targets, primary, caps)
	var posed: Array = fit["posed"]
	var root_basis: Basis = (posed[0] as Transform3D).basis
	_expect(not root_basis.is_equal_approx(Basis.IDENTITY), "the root bone must receive its own pose rotation")

func _test_skin_vertex_at_rest_is_identity() -> void:
	var rest: Array[Transform3D] = [Transform3D(Basis.IDENTITY, Vector3.ZERO)]
	var vertex: Vector3 = RigFitMath.skin_vertex(Vector3(1, 2, 3), [0], [1.0], rest, rest)
	_expect(vertex.distance_to(Vector3(1, 2, 3)) < 0.0001, "a vertex at rest must not move")

func _test_skin_vertex_follows_a_bone() -> void:
	var rest: Array[Transform3D] = [Transform3D(Basis.IDENTITY, Vector3.ZERO)]
	var posed: Array[Transform3D] = [Transform3D(Basis(Vector3(0, 0, 1), PI * 0.5), Vector3.ZERO)]
	var vertex: Vector3 = RigFitMath.skin_vertex(Vector3(1, 0, 0), [0], [1.0], posed, rest)
	_expect(vertex.distance_to(Vector3(0, 1, 0)) < 0.0001, "a vertex must follow the bone rotation")
