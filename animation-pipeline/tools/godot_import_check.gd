extends SceneTree
# T7.43: headless import smoke for the exported graft GLB (Godot 4.7.2).
# Usage:
# godot --headless --path <repo> --script res://animation-pipeline/tools/godot_import_check.gd -- /tmp/graft.glb
#
# Unskinned helper meshes are reported but allowed. At least one real skinned
# MeshInstance3D and one Skeleton3D with the expected joint palette are required.

func _init() -> void:
	var args := OS.get_cmdline_user_args()
	if args.is_empty():
		push_error("pass the GLB path as the last argument")
		quit(2)
		return

	var state := GLTFState.new()
	var doc := GLTFDocument.new()
	var err := doc.append_from_file(args[-1], state)
	if err != OK:
		push_error("GLTF append_from_file failed: %d" % err)
		quit(1)
		return

	var scene := doc.generate_scene(state)
	if scene == null:
		push_error("GLTF generate_scene returned null")
		doc = null
		state = null
		quit(1)
		return

	var skeletons: Array[Skeleton3D] = []
	var meshes: Array[MeshInstance3D] = []
	_collect(scene, skeletons, meshes)

	print("SKELETONS=", skeletons.size(), " MESHES=", meshes.size())
	var ok := skeletons.size() == 1 and not meshes.is_empty()
	for skel in skeletons:
		var bone_count := skel.get_bone_count()
		print("BONES=", bone_count)
		ok = ok and bone_count >= 64

	var skinned_count := 0
	for mi in meshes:
		if mi.mesh == null:
			print("EMPTY_MESH=", mi.name)
			ok = false
			continue
		var surfaces := mi.mesh.get_surface_count()
		if mi.skin != null:
			skinned_count += 1
			print("SKINNED_MESH=", mi.name, " SURFACES=", surfaces, " SKIN=true")
			ok = ok and surfaces > 0
		else:
			print("AUXILIARY_MESH=", mi.name, " SURFACES=", surfaces, " SKIN=false")

	print("SKINNED_MESHES=", skinned_count)
	ok = ok and skinned_count >= 1

	# Explicitly release imported nodes and references before exiting. This
	# keeps headless CI from reporting leaked dummy-renderer resources.
	skeletons.clear()
	meshes.clear()
	scene.free()
	scene = null
	doc = null
	state = null
	quit(0 if ok else 1)


func _collect(node: Node, skeletons: Array[Skeleton3D], meshes: Array[MeshInstance3D]) -> void:
	if node is Skeleton3D:
		skeletons.append(node)
	if node is MeshInstance3D:
		meshes.append(node)
	for child in node.get_children():
		_collect(child, skeletons, meshes)
