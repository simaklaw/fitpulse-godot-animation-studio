extends RefCounted
## Pure helpers for the T3.4 source-rig rebake.
##
## The AnimStack source rig and the Meshy v2 rig are two different skeletons:
##   * source: 161 bones (root/pelvis/spine_01..05/clavicle/upperarm/.../thigh/...),
##     A-pose, metres, the clip "Unreal Take" drives it directly;
##   * Meshy:  24 bones (Hips/Spine02/Spine01/Spine/neck/Head/.../LeftUpLeg/...),
##     T-pose, centimetres in skeleton-local space.
##
## T3.4 rebuilds the character on the source rig: the Meshy mesh is re-posed and
## re-proportioned onto the source joint positions, re-weighted onto the source bones
## and driven by the original clip without any retarget conversion.
##
## Every helper works in rig-local units so no node scale factor leaks into the maths.

## Shortest-arc rotation that takes `from` onto `to` (both unit vectors).
static func swing_between(from: Vector3, to: Vector3) -> Quaternion:
	var a: Vector3 = from.normalized()
	var b: Vector3 = to.normalized()
	var dot: float = clampf(a.dot(b), -1.0, 1.0)
	if dot > 0.999999:
		return Quaternion.IDENTITY
	if dot < -0.999999:
		var axis: Vector3 = a.cross(Vector3.RIGHT)
		if axis.length_squared() < 0.000001:
			axis = a.cross(Vector3.UP)
		return Quaternion(axis.normalized(), PI)
	var axis: Vector3 = a.cross(b)
	if axis.length_squared() < 0.000001:
		return Quaternion.IDENTITY
	return Quaternion(axis.normalized(), acos(dot))

## Basis that stretches by `factor` along `axis` and leaves the perpendicular plane alone.
##
## S = I + (factor - 1) * (axis axis^T): the axis is stretched, the perpendicular plane is
## kept. A diagonal scale would be wrong for a bone that points in an arbitrary direction.
static func scale_along(axis: Vector3, factor: float) -> Basis:
	var n: Vector3 = axis.normalized()
	var k: float = factor - 1.0
	var basis: Basis = Basis.IDENTITY
	basis.x = Vector3(1, 0, 0) + n * (k * n.x)
	basis.y = Vector3(0, 1, 0) + n * (k * n.y)
	basis.z = Vector3(0, 0, 1) + n * (k * n.z)
	return basis

## Right-handed orthonormal frame built from three anatomical directions.
##
## The forward anchor of a rig is the toe direction, which points downwards as well as
## forwards, so it is projected onto the horizontal plane of the frame first.
static func frame_from_directions(right: Vector3, up: Vector3, forward: Vector3) -> Basis:
	var r0: Vector3 = right.normalized()
	var u0: Vector3 = up.normalized()
	var r: Vector3 = (r0 - u0 * r0.dot(u0)).normalized()
	var u: Vector3 = (u0 - r * u0.dot(r)).normalized()
	var f: Vector3 = forward - u * forward.dot(u)
	f = (f - r * f.dot(r)).normalized()
	return Basis(r, u, f)

## Rotation that maps the target anatomy onto the source anatomy.
##
## The bone axes of the two rigs use different conventions (the source rig keeps the UE
## mannequin axis order, the Meshy rig a Y-up glTF order), so the alignment is derived
## from anatomy - up, left and forward - and never from the bone bases.
static func compute_alignment(source_right: Vector3, source_up: Vector3, source_forward: Vector3, target_right: Vector3, target_up: Vector3, target_forward: Vector3) -> Dictionary:
	var source_frame: Basis = frame_from_directions(source_right, source_up, source_forward)
	var target_frame: Basis = frame_from_directions(target_right, target_up, target_forward)
	var rotation: Basis = source_frame * target_frame.transposed()
	var angle_deg: float = rad_to_deg(rotation.get_rotation_quaternion().angle_to(Quaternion.IDENTITY))
	return {
		"ok": true,
		"rotation": rotation,
		"angle_from_identity_deg": angle_deg,
		"source_frame": source_frame,
		"target_frame": target_frame,
	}

## Fit the target rig onto the joint targets of the source rig.
##
## rest_globals: Array[Transform3D] - target bone rest transforms (rig-local units).
## parents:     Array[int]        - parent bone index (-1 for the root).
## targets:     Array[Vector3]    - desired position of every target bone.
## primary:     Array[int]        - per bone the child whose target the bone has to reach
##                                (-1 when the bone drives no target).
## caps:        Array[float]       - per bone the maximum stretch of the link to its
##                                primary child (1.0 means "no stretch allowed").
##
## The returned pose holds the posed global transforms of the target rig plus the
## per-link diagnostics: the applied stretch factor, the joint residual it leaves behind
## and the surface distortion it introduces.
static func fit_rig(rest_globals: Array, parents: Array, targets: Array, primary: Array, caps: Array) -> Dictionary:
	var count: int = rest_globals.size()
	var posed: Array = []
	var links: Array = []
	for i: int in count:
		var parent: int = int(parents[i])
		var rest: Transform3D = rest_globals[i]
		var target: Vector3 = targets[i]
		var rest_basis: Basis = rest.basis.orthonormalized()
		var posed_basis: Basis = rest_basis
		var posed_origin: Vector3 = target
		if parent >= 0:
			var parent_rest: Transform3D = rest_globals[parent]
			var parent_posed: Transform3D = posed[parent]
			var rest_offset: Vector3 = parent_rest.basis.inverse() * (rest.origin - parent_rest.origin)
			posed_origin = parent_posed.origin + parent_posed.basis * rest_offset
		var child: int = int(primary[i])
		if child >= 0:
				var child_rest: Transform3D = rest_globals[child]
				var child_target: Vector3 = targets[child]
				var child_offset: Vector3 = rest_basis.inverse() * (child_rest.origin - rest.origin)
				var rest_length: float = child_offset.length()
				var target_length: float = (child_target - target).length()
				if rest_length > 0.000001 and target_length > 0.000001:
					var local_target: Vector3 = rest_basis.inverse() * (child_target - target)
					var swing: Quaternion = swing_between(child_offset, local_target)
					var raw_factor: float = target_length / rest_length
					var cap: float = maxf(float(caps[i]), 1.0)
					var factor: float = clampf(raw_factor, 1.0 / cap, cap)
					var local: Basis = Basis(swing) * scale_along(child_offset.normalized(), factor)
					posed_basis = rest_basis * local
					links.append({
						"parent": i,
						"child": child,
						"rest_length": rest_length,
						"target_length": target_length,
						"raw_factor": raw_factor,
						"applied_factor": factor,
						"cap": cap,
						"capped": absf(factor - raw_factor) > 0.0005,
					})
		posed.append(Transform3D(posed_basis, posed_origin))
	return {"ok": true, "posed": posed, "links": links}

## Linear blend skinning of one vertex.
##
## `posed` and `rest` are the posed / rest global transforms of the driving bones,
## `bones` and `weights` the skin indices and weights of the vertex.
static func skin_vertex(vertex: Vector3, bones: Array[int], weights: Array[float], posed: Array, rest: Array) -> Vector3:
	var result: Vector3 = Vector3.ZERO
	var total: float = 0.0
	for slot: int in mini(bones.size(), weights.size()):
		var weight: float = weights[slot]
		if weight <= 0.000001:
			continue
		var bone: int = bones[slot]
		if bone < 0 or bone >= posed.size():
			continue
		var delta: Transform3D = (posed[bone] as Transform3D) * (rest[bone] as Transform3D).affine_inverse()
		result += (delta.basis * vertex + delta.origin) * weight
		total += weight
	if total > 0.000001:
		return result / total
	return vertex
