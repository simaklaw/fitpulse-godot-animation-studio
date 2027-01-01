extends SceneTree
## Load a GLB via GLTFDocument and print structure (mesh tris, bones, anims).
## Usage: godot --headless --path . -s animation-pipeline/tools/check_glb.gd -- out/x.glb

func _initialize() -> void:
	var args := OS.get_cmdline_user_args()
	var rel := "out/decimation/meshy_rigged_25k.glb"
	if args.size() > 0:
		rel = str(args[0])
	var path := ProjectSettings.globalize_path(rel)
	var doc := GLTFDocument.new()
	var st := GLTFState.new()
	var err := doc.append_from_file(path, st)
	print("append err=", err, " path=", path)
	if err == OK:
		var sc: Node = doc.generate_scene(st)
		get_root().add_child(sc)
		await process_frame
		print("scene root=", sc.name, " children=", sc.get_child_count())
		_walk(sc, 0)
	quit(0)

func _walk(n: Node, d: int) -> void:
	print("  ".repeat(d), n.get_class(), " ", n.name)
	if n is MeshInstance3D:
		var m := (n as MeshInstance3D).mesh
		if m != null and m.get_surface_count() > 0:
			var arrs := m.surface_get_arrays(0)
			var verts: Array = arrs[Mesh.ARRAY_VERTEX]
			print("  ".repeat(d), " surfaces=", m.get_surface_count(), " verts=", verts.size())
	if n is Skeleton3D:
		print("  ".repeat(d), " bones=", (n as Skeleton3D).get_bone_count())
	if n is AnimationPlayer:
		for ln in (n as AnimationPlayer).get_animation_library_list():
			print("  ".repeat(d), " animlib '", ln, "' count=", (n as AnimationPlayer).get_animation_library(ln).get_animation_list().size(), " names=", (n as AnimationPlayer).get_animation_library(ln).get_animation_list())
	for c in n.get_children():
		_walk(c, d + 1)
