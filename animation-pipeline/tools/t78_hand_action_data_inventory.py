#!/usr/bin/env python3
"""Read-only inventory of Blender hand Action data, slots, strips and keyframes."""
import json, sys
from pathlib import Path
import bpy


def safe_attr(obj, name, default=None):
    try:
        value = getattr(obj, name)
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        return str(value)
    except Exception:
        return default


def curve_row(fc):
    points = []
    for kp in getattr(fc, "keyframe_points", []):
        points.append({
            "frame": round(float(kp.co.x), 5),
            "value": round(float(kp.co.y), 7),
            "interpolation": str(kp.interpolation)
        })
    return {
        "data_path": fc.data_path,
        "array_index": int(fc.array_index),
        "keyframe_count": len(points),
        "keyframes": points[:100],
        "modifier_types": [m.type for m in fc.modifiers]
    }


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 2:
        raise SystemExit("usage: blender --python script.py -- mannequin.blend output.json")
    source, output = map(Path, args)
    bpy.ops.wm.open_mainfile(filepath=str(source))
    arm = next((o for o in bpy.data.objects if o.type == "ARMATURE" and o.name == "Adjustable Mannequin"), None)
    if arm is None:
        raise RuntimeError("Adjustable Mannequin armature not found")
    wanted = ("hand - fist", "hand - fingers spread")
    actions = [a for a in bpy.data.actions if any(w in a.name.lower() for w in wanted)]
    report = {
        "read_only": True,
        "blender": bpy.app.version_string,
        "armature": arm.name,
        "actions": [],
        "armature_animation_data": {
            "has_animation_data": bool(arm.animation_data),
            "active_action": arm.animation_data.action.name if arm.animation_data and arm.animation_data.action else None,
            "nla_tracks": [t.name for t in arm.animation_data.nla_tracks] if arm.animation_data else [],
            "drivers": len(arm.animation_data.drivers) if arm.animation_data else 0
        }
    }
    for action in actions:
        row = {
            "name": action.name,
            "id_root": safe_attr(action, "id_root"),
            "frame_range": [round(float(action.frame_range[0]), 5), round(float(action.frame_range[1]), 5)],
            "slots": [],
            "layers": [],
            "legacy_fcurves": [curve_row(fc) for fc in getattr(action, "fcurves", [])],
            "pose_markers": [m.name for m in getattr(action, "pose_markers", [])]
        }
        slots = list(getattr(action, "slots", []))
        for slot in slots:
            row["slots"].append({
                "identifier": safe_attr(slot, "identifier"),
                "name_display": safe_attr(slot, "name_display"),
                "target_id_type": safe_attr(slot, "target_id_type")
            })
        for layer in getattr(action, "layers", []):
            layer_row = {"name": layer.name, "strips": []}
            for strip in getattr(layer, "strips", []):
                strip_row = {
                    "type": safe_attr(strip, "type"),
                    "frame_start": safe_attr(strip, "frame_start"),
                    "frame_end": safe_attr(strip, "frame_end"),
                    "channelbags": []
                }
                for slot in slots:
                    try:
                        bag = strip.channelbag(slot)
                    except Exception:
                        bag = None
                    if bag is None:
                        continue
                    curves = [curve_row(fc) for fc in getattr(bag, "fcurves", [])]
                    strip_row["channelbags"].append({
                        "slot_identifier": safe_attr(slot, "identifier"),
                        "fcurve_count": len(curves),
                        "keyframe_count": sum(c["keyframe_count"] for c in curves),
                        "fcurves": curves
                    })
                layer_row["strips"].append(strip_row)
            row["layers"].append(layer_row)
        row["summary"] = {
            "slot_count": len(row["slots"]),
            "layer_count": len(row["layers"]),
            "strip_count": sum(len(l["strips"]) for l in row["layers"]),
            "fcurve_count": len(row["legacy_fcurves"]) + sum(b["fcurve_count"] for l in row["layers"] for s in l["strips"] for b in s["channelbags"]),
            "keyframe_count": sum(c["keyframe_count"] for c in row["legacy_fcurves"]) + sum(b["keyframe_count"] for l in row["layers"] for s in l["strips"] for b in s["channelbags"])
        }
        report["actions"].append(row)
    if len(actions) != 2:
        raise RuntimeError(f"Expected two named hand actions, found {len(actions)}")
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T78_ACTION_DATA_INVENTORY " + json.dumps({"actions": len(actions), "summary": [a["summary"] for a in report["actions"]]}))


if __name__ == "__main__":
    main()
