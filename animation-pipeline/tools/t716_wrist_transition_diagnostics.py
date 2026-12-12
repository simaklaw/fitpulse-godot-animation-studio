#!/usr/bin/env python3
"""Read-only wrist/forearm transition geometry and skin-weight diagnostics."""
import hashlib
import json
import sys
from pathlib import Path
import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t716_wrist_metrics import summarize

SIDES = ("L", "R")
ACTIONS = (None, "Hand - Fingers Spread", "Hand - Fist")
RADIUS_M = 0.060
BIN_WIDTH_M = 0.005


def find_rig():
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE" and o.name == "Adjustable Mannequin"]
    if len(arms) != 1:
        raise RuntimeError(f"Expected one Adjustable Mannequin armature, found {len(arms)}")
    arm = arms[0]
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and
              any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)]
    if not meshes:
        raise RuntimeError("No skinned mesh attached to armature")
    return arm, max(meshes, key=lambda o: len(o.data.vertices))


def activate_action(arm, name):
    arm.animation_data_create()
    arm.animation_data.action = None
    if name:
        action = bpy.data.actions.get(name)
        if action is None:
            raise RuntimeError(f"Missing action: {name}")
        slots = list(getattr(action, "slots", []) or [])
        if not slots:
            raise RuntimeError(f"Action has no slots: {name}")
        slot = next((s for s in slots if getattr(s, "target_id_type", None) in ("OBJECT", "ARMATURE")), slots[0])
        arm.animation_data.action = action
        arm.animation_data.action_slot = slot
    bpy.context.scene.frame_set(0)
    bpy.context.view_layer.update()


def get_weights(mesh, names):
    groups = [mesh.vertex_groups.get(n) for n in names]
    indices = [g.index for g in groups if g is not None]
    by_vertex = []
    for vertex in mesh.data.vertices:
        by_index = {a.group: float(a.weight) for a in vertex.groups}
        by_vertex.append(sum(by_index.get(i, 0.0) for i in indices))
    return by_vertex


def evaluated_vertices(mesh):
    evaluated = mesh.evaluated_get(bpy.context.evaluated_depsgraph_get())
    temp = evaluated.to_mesh()
    try:
        matrix = evaluated.matrix_world.copy()
        return [matrix @ v.co for v in temp.vertices]
    finally:
        evaluated.to_mesh_clear()


def one_side(arm, mesh, side, action_name):
    fore = arm.pose.bones.get(f"forearm.{side}")
    hand = arm.pose.bones.get(f"hand.{side}")
    if fore is None or hand is None:
        raise RuntimeError(f"Missing forearm/hand bones for {side}")
    matrix = arm.matrix_world
    fore_head, fore_tail = matrix @ fore.head, matrix @ fore.tail
    hand_head = matrix @ hand.head
    joint = (fore_tail + hand_head) * 0.5
    axis = (fore_tail - fore_head).normalized()
    if axis.length < 1e-8:
        raise RuntimeError(f"Degenerate forearm axis for {side}")

    fore_weights = get_weights(mesh, [f"forearm.{side}"])
    hand_names = [f"hand.{side}"] + [f"palm.{i:02d}.{side}" for i in range(1, 5)]
    hand_weights = get_weights(mesh, hand_names)
    finger_names = [f"thumb.{i:02d}.{side}" for i in (1, 2, 3)]
    for digit in ("index", "middle", "ring", "pinky"):
        finger_names += [f"f_{digit}.{i:02d}.{side}" for i in (1, 2, 3)]
    finger_weights = get_weights(mesh, finger_names)
    points = evaluated_vertices(mesh)

    selected = []
    bins = {}
    for index, point in enumerate(points):
        offset = point - joint
        longitudinal = float(offset.dot(axis))
        radial = (offset - axis * longitudinal).length
        if offset.length > RADIUS_M:
            continue
        row = {
            "vertex": index, "longitudinal_m": longitudinal, "radial_m": radial,
            "forearm_weight": fore_weights[index], "hand_palm_weight": hand_weights[index],
            "finger_weight": finger_weights[index],
        }
        selected.append(row)
        bin_id = int(longitudinal / BIN_WIDTH_M)
        bins.setdefault(str(bin_id), []).append(row)

    if not selected:
        raise RuntimeError(f"No evaluated vertices within {RADIUS_M} m of wrist joint ({side})")

    bin_rows = []
    for key in sorted(bins, key=lambda x: int(x)):
        rows = bins[key]
        bin_rows.append({
            "bin_index": int(key),
            "longitudinal_range_m": [int(key) * BIN_WIDTH_M, (int(key) + 1) * BIN_WIDTH_M],
            "vertex_count": len(rows),
            "radial_extent_m": summarize([r["radial_m"] for r in rows]),
            "forearm_weight": summarize([r["forearm_weight"] for r in rows]),
            "hand_palm_weight": summarize([r["hand_palm_weight"] for r in rows]),
            "finger_weight": summarize([r["finger_weight"] for r in rows]),
        })

    return {
        "side": "left" if side == "L" else "right",
        "joint_world_m": [round(float(x), 6) for x in joint],
        "forearm_axis_world": [round(float(x), 6) for x in axis],
        "forearm_tail_to_hand_head_mm": round((fore_tail - hand_head).length * 1000, 3),
        "sample_radius_m": RADIUS_M,
        "selected_vertex_count": len(selected),
        "overall": {
            "radial_extent_m": summarize([r["radial_m"] for r in selected]),
            "forearm_weight": summarize([r["forearm_weight"] for r in selected]),
            "hand_palm_weight": summarize([r["hand_palm_weight"] for r in selected]),
            "finger_weight": summarize([r["finger_weight"] for r in selected]),
        },
        "longitudinal_bins": bin_rows,
        "interpretation": "World-space weighted-vertex sampling around the forearm/hand joint; not a watertight surface or anatomical measurement."
    }


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 2:
        raise SystemExit("usage: blender --python script.py -- mannequin.blend output_dir")
    source, output = map(Path, args)
    output.mkdir(parents=True, exist_ok=True)
    source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    bpy.ops.wm.open_mainfile(filepath=str(source))
    arm, mesh = find_rig()
    results = {}
    for action_name in ACTIONS:
        activate_action(arm, action_name)
        label = action_name or "rest_no_action"
        results[label] = {side: one_side(arm, mesh, side, action_name) for side in SIDES}
    report = {
        "read_only": True, "source_file": source.name, "source_sha256": source_sha,
        "blender": bpy.app.version_string, "armature": arm.name, "mesh": mesh.name,
        "actions": results,
        "thresholds": {"joint_radius_m": RADIUS_M, "longitudinal_bin_width_m": BIN_WIDTH_M},
        "limitations": [
            "The 60 mm spherical sample includes vertices around the joint and nearby palm/forearm, not a pure wrist ring.",
            "Radial extent is measured relative to the forearm axis and depends on sampled mesh density.",
            "Weights are group-membership summaries, not evaluated per-bone influence after all constraints.",
            "No topology repair, weight editing, pose changes, or source saving occurs."
        ]
    }
    target = output / "t716_wrist_transition_diagnostics.json"
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("T716_WRIST_TRANSITION " + json.dumps({"output": str(target), "actions": list(results)}))


if __name__ == "__main__":
    main()
