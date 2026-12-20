extends SceneTree
# T7.43: headless import smoke for the exported graft GLB (Godot 4.7.x).
# Usage: godot --headless --script res://animation-pipeline/tools/godot_import_check.gd -- res://path/to/graft.glb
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
	var skeletons: Array[Skeleton3D] = []
	var meshes: Array[MeshInstance3D] = []
	_collect(scene, skeletons, meshes)
	print("SKELETONS=", skeletons.size(), " MESHES=", meshes.size())
	for skel in skeletons:
		print("BONES=", skel.get_bone_count())
	for mi in meshes:
		if mi.mesh != null:
			print("SURFACES=", mi.mesh.get_surface_count(), " SKIN=", mi.skin != null)
	quit(0 if skeletons.size() == 1 and not meshes.is_empty() else 1)

func _collect(node: Node, skeletons: Array[Skeleton3D], meshes: Array[MeshInstance3D]) -> void:
	if node is Skeleton3D:
		skeletons.append(node)
	if node is MeshInstance3D:
		meshes.append(node)
	for child in node.get_children():
		_collect(child, skeletons, meshes)
