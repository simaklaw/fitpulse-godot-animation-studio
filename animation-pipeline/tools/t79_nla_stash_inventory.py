#!/usr/bin/env python3
"""Read-only inventory of every action and NLA strip on the Adjustable Mannequin."""
import hashlib
import json
import re
import sys
from pathlib import Path

import bpy

def bone_name_from_path(data_path):
    """Return a pose-bone name from a Blender RNA data path, or None."""
    marker = 'pose.bones["'
    start = data_path.find(marker)
    if start < 0:
        return None
    start += len(marker)
    end = data_path.find('"]', start)
    return data_path[start:end] if end >= 0 else None


def summarize_curves(curves):
    """Summarize keyframe time coverage across serialized F-curve rows."""
    rows = list(curves or [])
    frame_values = set()
    keyframe_count = 0
    for curve in rows:
        for key in curve.get("keyframes", []) or []:
            if "frame" not in key:
                continue
            frame_values.add(round(float(key["frame"]), 5))
            keyframe_count += 1
    unique_frames = sorted(frame_values)
    return {
        "curve_count": len(rows),
        "keyframe_count": keyframe_count,
        "unique_key_frames": unique_frames,
        "frame_range": [unique_frames[0], unique_frames[-1]] if unique_frames else None,
        "has_time_varying_keys": len(unique_frames) >= 2,
    }


def safe_value(obj, name, default=None):
    try:
        value = getattr(obj, name)
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        return str(value)
    except Exception:
        return default


def curve_row(fc):
    return {
        "data_path": str(fc.data_path),
        "array_index": int(fc.array_index),
        "keyframes": [
            {"frame": round(float(kp.co.x), 5), "value": round(float(kp.co.y), 7)}
            for kp in getattr(fc, "keyframe_points", [])
        ],
    }


def action_curves(action):
    """Read both Blender 5 layered Actions and legacy F-curves without mutating."""
    rows = []
    layers = list(getattr(action, "layers", []) or [])
    slots = list(getattr(action, "slots", []) or [])

    if layers:
        for layer in layers:
            for strip in getattr(layer, "strips", []):
                for slot in slots:
                    try:
                        bag = strip.channelbag(slot)
                    except Exception:
                        bag = None
                    if bag is not None:
                        rows.extend(curve_row(fc) for fc in getattr(bag, "fcurves", []))

    if not rows:
        try:
            rows = [curve_row(fc) for fc in getattr(action, "fcurves", [])]
        except Exception:
            rows = []

    return rows


def action_summary(action, finger_bone_names):
    curves = action_curves(action)
    finger_curves = [
        row for row in curves
        if bone_name_from_path(row["data_path"]) in finger_bone_names
    ]
    bone_names = sorted({
        name for name in (bone_name_from_path(row["data_path"]) for row in curves)
        if name is not None
    })
    finger_bones_targeted = sorted({
        name for name in (bone_name_from_path(row["data_path"]) for row in finger_curves)
        if name is not None
    })
    return {
        "name": action.name,
        "frame_range": [
            round(float(action.frame_range[0]), 5),
            round(float(action.frame_range[1]), 5),
        ],
        "slot_count": len(getattr(action, "slots", []) or []),
        "layer_count": len(getattr(action, "layers", []) or []),
        "curve_summary": summarize_curves(curves),
        "bone_curve_count": len(bone_names),
        "targeted_pose_bones": bone_names,
        "finger_curve_summary": summarize_curves(finger_curves),
        "finger_bones_targeted": finger_bones_targeted,
    }


def strip_row(strip, action_by_pointer):
    action = getattr(strip, "action", None)
    action_summary_row = action_by_pointer.get(action.as_pointer()) if action is not None else None
    slot = getattr(strip, "action_slot", None)
    return {
        "name": strip.name,
        "type": safe_value(strip, "type"),
        "frame_start": safe_value(strip, "frame_start"),
        "frame_end": safe_value(strip, "frame_end"),
        "action_frame_start": safe_value(strip, "action_frame_start"),
        "action_frame_end": safe_value(strip, "action_frame_end"),
        "scale": safe_value(strip, "scale"),
        "repeat": safe_value(strip, "repeat"),
        "blend_type": safe_value(strip, "blend_type"),
        "influence": safe_value(strip, "influence"),
        "mute": safe_value(strip, "mute"),
        "action_name": action.name if action is not None else None,
        "action_slot_identifier": safe_value(slot, "identifier") if slot is not None else None,
        "action_slot_name": safe_value(slot, "name_display") if slot is not None else None,
        "action_time_coverage": (
            action_summary_row["curve_summary"] if action_summary_row else None
        ),
        "finger_time_coverage": (
            action_summary_row["finger_curve_summary"] if action_summary_row else None
        ),
    }


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 2:
        raise SystemExit("usage: blender --python script.py -- mannequin.blend output.json")
    source, output = map(Path, args)
    bpy.ops.wm.open_mainfile(filepath=str(source))

    arm = next(
        (obj for obj in bpy.data.objects
         if obj.type == "ARMATURE" and obj.name == "Adjustable Mannequin"),
        None,
    )
    if arm is None:
        raise RuntimeError("Adjustable Mannequin armature not found")

    finger_bone_names = sorted({
        bone.name for bone in arm.data.bones
        if re.search(r"(?i)(thumb|index|middle|ring|pinky|pinkie|little|finger)", bone.name)
    })

    actions = list(bpy.data.actions)
    action_by_pointer = {}
    action_summaries = []
    for action in actions:
        row = action_summary(action, set(finger_bone_names))
        action_by_pointer[action.as_pointer()] = row
        action_summaries.append(row)

    animation_data = arm.animation_data
    tracks = []
    strip_count = 0
    referenced_action_names = set()
    if animation_data:
        for track in animation_data.nla_tracks:
            strips = [strip_row(strip, action_by_pointer) for strip in track.strips]
            strip_count += len(strips)
            referenced_action_names.update(
                row["action_name"] for row in strips if row["action_name"]
            )
            tracks.append({
                "name": track.name,
                "mute": safe_value(track, "mute"),
                "is_solo": safe_value(track, "is_solo"),
                "lock": safe_value(track, "lock"),
                "strip_count": len(strips),
                "strips": strips,
            })

    action_summaries.sort(key=lambda row: row["name"].lower())
    referenced = set(referenced_action_names)
    action_summaries = [
        dict(row, referenced_by_nla=(row["name"] in referenced))
        for row in action_summaries
    ]

    report = {
        "read_only": True,
        "source_file": source.name,
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "blender": bpy.app.version_string,
        "armature": arm.name,
        "finger_bone_names": finger_bone_names,
        "all_action_count": len(actions),
        "actions": action_summaries,
        "armature_animation_data": {
            "has_animation_data": bool(animation_data),
            "active_action": animation_data.action.name if animation_data and animation_data.action else None,
            "nla_track_count": len(tracks),
            "nla_strip_count": strip_count,
            "referenced_action_names": sorted(referenced_action_names),
            "unresolved_nla_action_names": sorted(
                name for name in referenced_action_names
                if name not in {row["name"] for row in action_summaries}
            ),
            "nla_tracks": tracks,
            "driver_count": len(animation_data.drivers) if animation_data else 0,
        },
    }

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T79_NLA_ACTION_INVENTORY " + json.dumps({
        "action_count": len(actions),
        "nla_track_count": len(tracks),
        "nla_strip_count": strip_count,
        "referenced_action_count": len(referenced_action_names),
        "finger_bone_count": len(finger_bone_names),
        "finger_actions_with_time_varying_keys": [
            row["name"] for row in action_summaries
            if row["finger_curve_summary"]["has_time_varying_keys"]
        ],
    }))


if __name__ == "__main__":
    main()
