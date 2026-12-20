"""T7.43: Blender 5.0.1 headless import smoke for the exported GLB.

A GLB may contain auxiliary, unskinned mesh nodes (for example a helper
primitive) alongside the character mesh. Validate every mesh actually bound
to an imported armature; report auxiliary meshes without treating them as
failed character skinning.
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
        bone_count = len(armature.data.bones)
        print("ARMATURE", armature.name, "BONES=", bone_count)
        ok = ok and bone_count >= 64

    skinned_count = 0
    for mesh in meshes:
        armature_modifiers = [
            modifier for modifier in mesh.modifiers
            if modifier.type == "ARMATURE" and modifier.object in armatures
        ]
        if not armature_modifiers:
            print(
                "AUXILIARY_MESH", mesh.name,
                "verts", len(mesh.data.vertices),
                "groups", len(mesh.vertex_groups),
                "status=UNSKINNED_REPORTED",
            )
            # A mesh with vertex groups but no matching armature binding is
            # suspicious; an empty helper primitive without groups is allowed.
            if len(mesh.vertex_groups) > 0:
                ok = False
            continue

        skinned_count += 1
        weighted = sum(1 for vertex in mesh.data.vertices if vertex.groups)
        print(
            "SKINNED_MESH", mesh.name,
            "verts", len(mesh.data.vertices),
            "weighted", weighted,
            "groups", len(mesh.vertex_groups),
            "armature", armature_modifiers[0].object.name,
        )
        ok = ok and weighted == len(mesh.data.vertices)
        ok = ok and len(mesh.vertex_groups) >= 64

    print("SKINNED_MESHES=", skinned_count)
    ok = ok and skinned_count >= 1
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
