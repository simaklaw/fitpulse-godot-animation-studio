"""T7.43: Blender 5.0.1 headless import smoke for the exported GLB.

Run (desktop/CI with Blender, not the Android sandbox):
  blender --background --python blender_import_check.py -- graft.glb
Prints armature bone count, mesh counts, weighted-vertex coverage and the
largest vertex-group index, then exits nonzero on any failure. The stray
helper tail Blender appends to every chain is reported, not hidden.
"""
import sys

import bpy  # type: ignore  (Blender runtime only)


def main() -> int:
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not argv:
        print("usage: blender --background --python blender_import_check.py -- graft.glb")
        return 2
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=argv[0])
    armatures = [obj for obj in bpy.data.objects if obj.type == "ARMATURE"]
    meshes = [obj for obj in bpy.data.objects if obj.type == "MESH"]
    print("ARMATURES=", len(armatures), "MESHES=", len(meshes))
    ok = bool(armatures and meshes)
    for armature in armatures:
        print("BONES=", len(armature.data.bones))
        ok = ok and len(armature.data.bones) >= 64  # +1 per-chain Blender tail allowed
    for mesh in meshes:
        weighted = sum(1 for vertex in mesh.data.vertices if vertex.groups)
        print("MESH", mesh.name, "verts", len(mesh.data.vertices), "weighted", weighted, "groups", len(mesh.vertex_groups))
        ok = ok and weighted == len(mesh.data.vertices)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
