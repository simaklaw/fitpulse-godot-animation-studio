#!/usr/bin/env python3
"""Read-only comparison of hand hierarchy and weighted hand-region bounds."""
import json, sys
from pathlib import Path
import bpy
from mathutils import Vector

def skinned_mesh(arm):
    rows=[o for o in bpy.data.objects if o.type=="MESH" and any(m.type=="ARMATURE" and m.object==arm for m in o.modifiers)]
    if not rows: raise RuntimeError(f"No skinned mesh for {arm.name}")
    return max(rows,key=lambda o:len(o.data.vertices))

def bounds_for_groups(mesh, names):
    indices={g.index for g in mesh.vertex_groups if g.name in names}
    points=[]
    for v in mesh.data.vertices:
        if any(a.group in indices and a.weight>0 for a in v.groups):
            points.append(mesh.matrix_world @ v.co)
    if not points: return {"vertex_count":0,"dimensions_m":None,"min_m":None,"max_m":None}
    lo=[min(p[i] for p in points) for i in range(3)]
    hi=[max(p[i] for p in points) for i in range(3)]
    return {"vertex_count":len(points),"dimensions_m":[round(hi[i]-lo[i],6) for i in range(3)],
            "min_m":[round(x,6) for x in lo],"max_m":[round(x,6) for x in hi]}

def rig_report(label, arm, mesh, side, hand_names, region_names):
    bones=arm.data.bones
    hand=next((bones.get(n) for n in hand_names if bones.get(n)),None)
    fore=next((bones.get(n) for n in (("forearm.L","LeftForeArm") if side=="left" else ("forearm.R","RightForeArm")) if bones.get(n)),None)
    return {"asset":label,"armature":arm.name,"armature_scale":[round(x,6) for x in arm.matrix_world.to_scale()],
            "mesh":mesh.name,"hand_bone":hand.name if hand else None,
            "hand_parent":hand.parent.name if hand and hand.parent else None,
            "forearm_bone":fore.name if fore else None,
            "forearm_parent":fore.parent.name if fore and fore.parent else None,
            "hand_is_direct_child_of_forearm":bool(hand and fore and hand.parent==fore),
            "weighted_hand_region":bounds_for_groups(mesh,region_names)}

def main():
    args=sys.argv[sys.argv.index("--")+1:]
    if len(args)!=3: raise SystemExit("usage: blender --python script.py -- mannequin.blend meshy.glb out.json")
    mannequin,meshy,out=map(Path,args)
    bpy.ops.wm.open_mainfile(filepath=str(mannequin))
    arm=next(o for o in bpy.data.objects if o.type=="ARMATURE" and o.name=="Adjustable Mannequin")
    mesh=skinned_mesh(arm)
    rows=[]
    for side,suffix in (("left","L"),("right","R")):
        groups=[g.name for g in mesh.vertex_groups if g.name in ([f"hand.{suffix}"]+[f"palm.{i:02d}.{suffix}" for i in range(1,5)]) or
                (g.name.endswith("."+suffix) and (g.name.startswith("f_") or g.name.startswith("thumb.")))]
        rows.append(rig_report("Adjustable Mannequin v1.2",arm,mesh,side,[f"hand.{suffix}"],groups))
    bpy.ops.wm.open_mainfile(filepath=str(mannequin))
    bpy.ops.import_scene.gltf(filepath=str(meshy))
    arm=next(o for o in bpy.data.objects if o.type=="ARMATURE")
    mesh=skinned_mesh(arm)
    for side,prefix in (("left","Left"),("right","Right")):
        hand=f"{prefix}Hand"
        fore=f"{prefix}ForeArm"
        rows.append(rig_report("Meshy production base",arm,mesh,side,[hand],[hand]))
    report={"read_only":True,"blender":bpy.app.version_string,"comparisons":rows,
            "warning":"Bounding boxes are weighted-region envelopes, not anatomical measurements. Different coordinate orientations must be normalized before comparing axis components."}
    out.write_text(json.dumps(report,indent=2),encoding="utf-8")
    print("T75_HAND_RIG_REPORT "+json.dumps({"rows":len(rows),"output":str(out)}))

if __name__=="__main__": main()
