#!/usr/bin/env python3
"""Read-only comparison of hand hierarchy and weighted hand-region bounds."""
import json
import sys
from pathlib import Path
import bpy


def norm(name):
    return "".join(ch.lower() for ch in name.split(":")[-1] if ch.isalnum())


def find_bone(arm, candidates):
    wanted = {norm(x) for x in candidates}
    return next((b for b in arm.data.bones if norm(b.name) in wanted), None)


def skinned_mesh(arm, allowed_objects=None):
    objects = list(allowed_objects) if allowed_objects is not None else list(bpy.data.objects)
    rows = [
        o for o in objects if o.type == "MESH"
        and any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)
    ]
    if not rows:
        raise RuntimeError(
            f"No skinned mesh attached to imported armature {arm.name!r}; "
            f"candidate objects={[o.name + ':' + o.type for o in objects]}"
        )
    return max(rows, key=lambda o: len(o.data.vertices))


def bounds_for_groups(mesh, names):
    wanted = {norm(n) for n in names}
    indices = {g.index for g in mesh.vertex_groups if norm(g.name) in wanted}
    points = []
    for v in mesh.data.vertices:
        if any(a.group in indices and a.weight > 0 for a in v.groups):
            points.append(mesh.matrix_world @ v.co)
    if not points:
        return {"vertex_count": 0, "dimensions_m": None, "min_m": None, "max_m": None}
    lo = [min(p[i] for p in points) for i in range(3)]
    hi = [max(p[i] for p in points) for i in range(3)]
    return {
        "vertex_count": len(points),
        "dimensions_m": [round(hi[i] - lo[i], 6) for i in range(3)],
        "min_m": [round(x, 6) for x in lo],
        "max_m": [round(x, 6) for x in hi],
    }


def rig_report(label, arm, mesh, side, hand_candidates, region_names):
    hand = find_bone(arm, hand_candidates)
    fore_candidates = ["forearm.L", "LeftForeArm"] if side == "left" else ["forearm.R", "RightForeArm"]
    fore = find_bone(arm, fore_candidates)
    if not hand:
        raise RuntimeError(
            f"{label}: {side} hand bone not found. "
            f"Available bones={[b.name for b in arm.data.bones]}"
        )
    region = bounds_for_groups(mesh, region_names)
    if region["vertex_count"] == 0:
        raise RuntimeError(
            f"{label}: no weighted vertices for {side} hand groups {region_names}. "
            f"Available groups={[g.name for g in mesh.vertex_groups]}"
        )
    return {
        "asset": label,
        "armature": arm.name,
        "armature_scale": [round(x, 6) for x in arm.matrix_world.to_scale()],
        "mesh": mesh.name,
        "hand_bone": hand.name,
        "hand_parent": hand.parent.name if hand.parent else None,
        "forearm_bone": fore.name if fore else None,
        "forearm_parent": fore.parent.name if fore and fore.parent else None,
        "hand_is_direct_child_of_forearm": bool(fore and hand.parent == fore),
        "weighted_hand_region": region,
    }


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 3:
        raise SystemExit("usage: blender --python script.py -- mannequin.blend meshy.glb out.json")
    mannequin, meshy, out = map(Path, args)

    bpy.ops.wm.open_mainfile(filepath=str(mannequin))
    mannequin_arm = next(
        o for o in bpy.data.objects
        if o.type == "ARMATURE" and o.name == "Adjustable Mannequin"
    )
    mannequin_mesh = skinned_mesh(mannequin_arm)
    rows = []
    for side, suffix in (("left", "L"), ("right", "R")):
        groups = [
            g.name for g in mannequin_mesh.vertex_groups
            if g.name in ([f"hand.{suffix}"] + [f"palm.{i:02d}.{suffix}" for i in range(1, 5)])
            or (g.name.endswith("." + suffix) and
                (g.name.startswith("f_") or g.name.startswith("thumb.")))
        ]
        rows.append(rig_report(
            "Adjustable Mannequin v1.2", mannequin_arm, mannequin_mesh, side,
            [f"hand.{suffix}"], groups
        ))

    # Import GLB into a clean scene, then select ONLY objects created by that import.
    bpy.ops.wm.read_factory_settings(use_empty=True)
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(meshy))
    imported = [o for o in bpy.data.objects if o not in before]
    imported_armatures = [o for o in imported if o.type == "ARMATURE"]
    if len(imported_armatures) != 1:
        raise RuntimeError(
            f"Expected exactly one Meshy armature, found {len(imported_armatures)}; "
            f"imported objects={[o.name + ':' + o.type for o in imported]}"
        )
    meshy_arm = imported_armatures[0]
    meshy_mesh = skinned_mesh(meshy_arm, imported)
    for side, candidates in (
        ("left", ["LeftHand", "mixamorig:LeftHand"]),
        ("right", ["RightHand", "mixamorig:RightHand"]),
    ):
        hand = find_bone(meshy_arm, candidates)
        if not hand:
            raise RuntimeError(
                f"Meshy {side} hand bone not found; "
                f"available bones={[b.name for b in meshy_arm.data.bones]}"
            )
        rows.append(rig_report(
            "Meshy production base", meshy_arm, meshy_mesh, side,
            candidates, [hand.name]
        ))

    report = {
        "read_only": True,
        "blender": bpy.app.version_string,
        "comparisons": rows,
        "mesh_import_objects": [o.name + ":" + o.type for o in imported],
        "warning": (
            "Bounding boxes are weighted-region envelopes, not anatomical measurements. "
            "Different coordinate orientations must be normalized before comparing axis components."
        ),
    }
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T75_HAND_RIG_REPORT " + json.dumps({"rows": len(rows), "output": str(out)}))


if __name__ == "__main__":
    main()
