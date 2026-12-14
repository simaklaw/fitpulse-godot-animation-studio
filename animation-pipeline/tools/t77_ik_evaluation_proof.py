#!/usr/bin/env python3
"""Read-only proof that mannequin forearm IK constraints affect evaluated poses."""
import json
import sys
from pathlib import Path
import bpy
from mathutils import Vector


def vec(v):
    return [round(float(x), 7) for x in v]


def world_bone_points(arm, name):
    pb = arm.pose.bones[name]
    return (arm.matrix_world @ pb.head, arm.matrix_world @ pb.tail)


def bind_action(arm, action):
    arm.animation_data_create()
    arm.animation_data.action = action
    slots = list(getattr(action, "slots", []))
    chosen = next((s for s in slots if getattr(s, "target_id_type", None) in ("OBJECT", "ARMATURE")), None)
    if chosen is None and slots:
        chosen = slots[0]
    if chosen is not None:
        arm.animation_data.action_slot = chosen
    return getattr(chosen, "identifier", None)


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 2:
        raise SystemExit("usage: blender --python script.py -- mannequin.blend output.json")
    source, out = map(Path, args)
    bpy.ops.wm.open_mainfile(filepath=str(source))
    arm = next((o for o in bpy.data.objects if o.type == "ARMATURE" and o.name == "Adjustable Mannequin"), None)
    if arm is None:
        raise RuntimeError("Adjustable Mannequin armature not found")
    actions = [a for a in bpy.data.actions if a.name.lower() in ("hand - fist", "hand - fingers spread")]
    if len(actions) < 2:
        raise RuntimeError("Expected existing Hand - Fist and Hand - Fingers Spread actions")
    scene = bpy.context.scene
    report = {"read_only": True, "blender": bpy.app.version_string, "armature": arm.name, "actions": []}
    for action in actions:
        slot = bind_action(arm, action)
        start, end = int(action.frame_range[0]), int(action.frame_range[1])
        frames = sorted(set((start, (start + end) // 2, end)))
        action_row = {"name": action.name, "frame_range": [start, end], "selected_slot": slot, "sides": []}
        for side in ("L", "R"):
            fore_name = f"forearm.{side}"
            hand_name = f"hand.{side}"
            fore = arm.pose.bones.get(fore_name)
            if fore is None or arm.pose.bones.get(hand_name) is None:
                raise RuntimeError(f"Missing expected bones for side {side}")
            ik = next((c for c in fore.constraints if c.type == "IK" and not c.mute), None)
            if ik is None:
                raise RuntimeError(f"No active IK constraint on {fore_name}")
            config = {
                "name": ik.name, "influence": round(float(ik.influence), 6),
                "target": ik.target.name if ik.target else None,
                "subtarget": ik.subtarget, "chain_count": int(ik.chain_count),
                "use_tail": bool(ik.use_tail), "iterations": int(ik.iterations)
            }
            samples = []
            original_mute = ik.mute
            try:
                for frame in frames:
                    scene.frame_set(frame)
                    bpy.context.view_layer.update()
                    on_head, on_tail = world_bone_points(arm, fore_name)
                    hand_on_head, hand_on_tail = world_bone_points(arm, hand_name)
                    ik.mute = True
                    bpy.context.view_layer.update()
                    off_head, off_tail = world_bone_points(arm, fore_name)
                    hand_off_head, hand_off_tail = world_bone_points(arm, hand_name)
                    head_delta = (on_head - off_head).length
                    tail_delta = (on_tail - off_tail).length
                    hand_delta = (hand_on_head - hand_off_head).length
                    samples.append({
                        "frame": frame,
                        "forearm_head_with_ik_m": vec(on_head),
                        "forearm_head_without_ik_m": vec(off_head),
                        "forearm_tail_with_ik_m": vec(on_tail),
                        "forearm_tail_without_ik_m": vec(off_tail),
                        "forearm_head_delta_m": round(float(head_delta), 7),
                        "forearm_tail_delta_m": round(float(tail_delta), 7),
                        "hand_head_delta_m": round(float(hand_delta), 7)
                    })
                    ik.mute = original_mute
                    bpy.context.view_layer.update()
            finally:
                ik.mute = original_mute
                bpy.context.view_layer.update()
            action_row["sides"].append({"side": side, "ik": config, "samples": samples})
        report["actions"].append(action_row)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T77_IK_EVALUATION " + json.dumps({"actions": len(report["actions"]), "sides_per_action": 2}))
    for action in report["actions"]:
        for side in action["sides"]:
            maximum = max((max(s["forearm_head_delta_m"], s["forearm_tail_delta_m"]) for s in side["samples"]), default=0.0)
            if maximum <= 0.00001:
                raise SystemExit(f"IK had no measurable effect: {action['name']} {side['side']}")


if __name__ == "__main__":
    main()
