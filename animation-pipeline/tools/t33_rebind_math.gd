extends RefCounted
## Pure transform helpers for the T3.3 diagnostic-only Skin rebind.
##
## Godot 4.7 composes skinning as (scene/3d/skeleton_3d.cpp):
##   rs->skeleton_bone_set_transform(skeleton, i, bone_global_pose_local * skin_bind_pose)
## so a bind pose maps mesh space into the driving skeleton bone space.
##
## The FitPulse pair uses different units: the AnimStack source skeleton is in metres,
## the Meshy skeleton (and the Meshy skin bind poses) are in centimetres, therefore the
## conversion factor between the two spaces has to be explicit.

## Classic inverse bind matrix of a single bind:
##   bone_world_rest * inverse_bind == mesh_world
static func calculate_inverse_bind(bone_world_rest: Transform3D, mesh_world: Transform3D) -> Dictionary:
	var determinant: float = bone_world_rest.basis.determinant()
	if not is_finite(determinant) or absf(determinant) < 0.0000001:
		return {"ok": false, "error": "bone rest transform is singular"}
	var inverse_bind: Transform3D = bone_world_rest.affine_inverse() * mesh_world
	var reconstructed_mesh_world: Transform3D = bone_world_rest * inverse_bind
	return {
		"ok": true,
		"inverse_bind": inverse_bind,
		"rest_product": reconstructed_mesh_world,
		"translation_error": reconstructed_mesh_world.origin.distance_to(mesh_world.origin),
		"basis_error": _basis_error(reconstructed_mesh_world.basis, mesh_world.basis)
	}

## Rebind bind pose that drives the target mesh from the source skeleton.
##
## source_bone_rest: source bone rest transform, source skeleton units (metres)
## target_bone_rest: target bone rest transform, target skeleton units (centimetres)
## original_bind: the target skin bind pose (mesh space -> target bone space)
## root_alignment: source root frame -> target root frame, expressed in target units
## unit: target units per source unit (100.0 for metres -> centimetres)
##
## The returned bind pose maps mesh space into the source bone space, so that Godot's
## rest product (source_bone_rest * bind_pose) reproduces the target rest placement
## after the unit and root alignment are undone.
static func calculate_rebind_bind_pose(source_bone_rest: Transform3D, target_bone_rest: Transform3D, original_bind: Transform3D, root_alignment: Transform3D, unit: float) -> Dictionary:
	var source_determinant: float = source_bone_rest.basis.determinant()
	if not is_finite(source_determinant) or absf(source_determinant) < 0.0000001:
		return {"ok": false, "error": "source bone rest transform is singular"}
	if unit <= 0.0:
		return {"ok": false, "error": "unit factor must be positive"}
	var unit_inverse: Transform3D = Transform3D(Basis().scaled(Vector3.ONE / unit), Vector3.ZERO)
	var bind_pose: Transform3D = source_bone_rest.affine_inverse() * (unit_inverse * (root_alignment.affine_inverse() * (target_bone_rest * original_bind)))
	var rest_product: Transform3D = source_bone_rest * bind_pose
	var expected_rest: Transform3D = unit_inverse * (root_alignment.affine_inverse() * (target_bone_rest * original_bind))
	return {
		"ok": true,
		"bind_pose": bind_pose,
		"rest_product": rest_product,
		"expected_rest_product": expected_rest,
		"translation_error": rest_product.origin.distance_to(expected_rest.origin),
		"basis_error": _basis_error(rest_product.basis, expected_rest.basis),
		"determinant": bind_pose.basis.determinant()
	}

static func _basis_error(a: Basis, b: Basis) -> float:
	return maxf(a.x.distance_to(b.x), maxf(a.y.distance_to(b.y), a.z.distance_to(b.z)))
