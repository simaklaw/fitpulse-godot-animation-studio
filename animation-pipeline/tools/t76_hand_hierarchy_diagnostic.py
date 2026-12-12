#!/usr/bin/env python3
"""Read-only diagnostic of mannequin hand/forearm hierarchy, constraints and rest continuity."""
import json, sys
from pathlib import Path
import bpy
from mathutils import Vector


def vec(v):
    return [round(float(x), 6) for x in v]


def constraint_info(owner):
    rows = []
    for c in owner.constraints:
        target = getattr(c, "target", None)
        rows.append({
            "name": c.name,
            "type": c.type,
            "influence": round(float(c.influence), 6),
            "mute": bool(c.mute),
            "target": target.name if target else None,
            "subtarget": getattr(c, "subtarget", None),
            "owner_space": getattr(c, "owner_space", None),
            "target_space": getattr(c, "target_space", None),
        })
    return rows


def bone_info(arm, side):
    suffix = "L" if side == "left" else "R"
    hand = arm.data.bones.get(f"hand.{suffix}")
    fore = arm.data.bones.get(f"forearm.{suffix}")
    upper = arm.data.bones.get(f"upper_arm.{suffix}")
    if not hand or not fore or not upper:
        raise RuntimeError(f"Missing expected {side} arm bones")
    pose = arm.pose.bones
    hand_pose, fore_pose, upper_pose = pose[hand.name], pose[fore.name], pose[upper.name]
    fore_tail = arm.matrix_world @ fore.tail_local
    hand_head = arm.matrix_world @ hand.head_local
    hand_parent_chain = []
    p = hand.parent
    while p:
        hand_parent_chain.append(p.name)
        p = p.parent
    drivers = []
    ad = arm.animation_data
    if ad:
        for d in ad.drivers:
            path = d.data_path
            if any(name in path for name in (hand.name, fore.name, upper.name)):
                drivers.append({
                    "data_path": path,
                    "array_index": d.array_index,
                    "driver_type": d.driver.type,
                    "expression": d.driver.expression if d.driver.type == "SCRIPTED" else None,
                    "muted": bool(d.mute),
                })
    return {
        "side": side,
        "bones": {
            "upper_arm": {
                "name": upper.name, "parent": upper.parent.name if upper.parent else None,
                "head_world_m": vec(arm.matrix_world @ upper.head_local),
                "tail_world_m": vec(arm.matrix_world @ upper.tail_local),
                "length_m": round(float(upper.length * arm.matrix_world.to_scale().length / 3**0.5), 6),
                "use_connect": bool(upper.use_connect),
                "use_deform": bool(upper.use_deform),
                "pose_constraints": constraint_info(upper_pose),
            },
            "forearm": {
                "name": fore.name, "parent": fore.parent.name if fore.parent else None,
                "head_world_m": vec(arm.matrix_world @ fore.head_local),
                "tail_world_m": vec(fore_tail),
                "length_m": round(float(fore.length * arm.matrix_world.to_scale().length / 3**0.5), 6),
                "use_connect": bool(fore.use_connect),
                "use_deform": bool(fore.use_deform),
                "pose_constraints": constraint_info(fore_pose),
            },
            "hand": {
                "name": hand.name, "parent": hand.parent.name if hand.parent else None,
                "parent_chain": hand_parent_chain,
                "head_world_m": vec(hand_head),
                "tail_world_m": vec(arm.matrix_world @ hand.tail_local),
                "length_m": round(float(hand.length * arm.matrix_world.to_scale().length / 3**0.5), 6),
                "use_connect": bool(hand.use_connect),
                "use_deform": bool(hand.use_deform),
                "pose_constraints": constraint_info(hand_pose),
            },
        },
        "forearm_tail_to_hand_head_distance_m": round(float((fore_tail - hand_head).length), 6),
        "drivers_referencing_arm_chain": drivers,
    }


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 2:
        raise SystemExit("usage: blender --python script.py -- mannequin.blend output.json")
    blend, out = map(Path, args)
    bpy.ops.wm.open_mainfile(filepath=str(blend))
    arm = next((o for o in bpy.data.objects if o.type == "ARMATURE" and o.name == "Adjustable Mannequin"), None)
    if not arm:
        raise RuntimeError("Adjustable Mannequin armature not found")
    report = {
        "read_only": True,
        "blender": bpy.app.version_string,
        "armature": arm.name,
        "object_scale": vec(arm.matrix_world.to_scale()),
        "object_constraints": constraint_info(arm),
        "sides": [bone_info(arm, "left"), bone_info(arm, "right")],
        "note": "Rest-space connectivity and constraints are diagnostics only; they do not prove evaluated motion compatibility."
    }
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T76_HAND_HIERARCHY_REPORT " + json.dumps({"sides": 2, "output": str(out)}))


if __name__ == "__main__":
    main()
