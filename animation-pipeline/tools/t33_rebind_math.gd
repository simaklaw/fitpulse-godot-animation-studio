extends RefCounted
## Pure transform helper for the T3.3 diagnostic-only Skin rebind.
## Godot Skin bind poses are inverse bind matrices: bone_world * IBM = mesh_world at rest.

static func calculate_inverse_bind(bone_world_rest: Transform3D, mesh_world: Transform3D) -> Dictionary:
	var determinant := bone_world_rest.basis.determinant()
	if not is_finite(determinant) or absf(determinant) < 0.0000001:
		return {"ok": false, "error": "bone rest transform is singular"}
	var inverse_bind := bone_world_rest.affine_inverse() * mesh_world
	var reconstructed_mesh_world := bone_world_rest * inverse_bind
	return {
		"ok": true,
		"inverse_bind": inverse_bind,
		"rest_product": reconstructed_mesh_world,
		"translation_error": reconstructed_mesh_world.origin.distance_to(mesh_world.origin),
		"basis_error": _basis_error(reconstructed_mesh_world.basis, mesh_world.basis)
	}

static func _basis_error(a: Basis, b: Basis) -> float:
	return maxf(a.x.distance_to(b.x), maxf(a.y.distance_to(b.y), a.z.distance_to(b.z)))
