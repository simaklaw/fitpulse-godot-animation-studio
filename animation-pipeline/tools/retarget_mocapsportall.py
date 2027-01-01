"""
T7.1 — Batch retarget Mocapsportall FBX -> Meshy rigged GLB (Blender headless).

Source FBX are licensed mocap and live ONLY in gitignored source/mocap-sportall/
(or R2 fitpulse-studio-raw/pack-anim/). Outputs (retargeted GLB) also stay out of git
per AGENTS.md rule 5; only renders/reports/manifests are published.

Usage (Blender 4.x):
  blender -b --python animation-pipeline/tools/retarget_mocapsportall.py -- \
    --meshy characters/meshy/meshy_rigged.glb \
    --src-dir source/mocap-sportall/pack-b-rokoko/rokoko-default \
    --out-dir /tmp/retarget-out --rig rokoko
Rigs: mixamo | rokoko | ue5 | iclone
Bone maps extend animation-pipeline/reports/meshy_bone_map.json (UE names).
Meshy has no fingers/twist/scapula - intentionally unmapped.
Units: Meshy Armature scale 0.01, bone translations in cm -> normalize root motion to meters.
"""
import argparse, os, sys, bpy

# Meshy bone -> source bone name per rig (core 22-bone chain, no fingers)
MAPS = {
 "ue5": {"Hips":"pelvis","Spine02":"spine_01","Spine01":"spine_02","Spine":"spine_03","neck":"neck_01","Head":"head",
   "LeftShoulder":"clavicle_l","LeftArm":"upperarm_l","LeftForeArm":"lowerarm_l","LeftHand":"hand_l",
   "RightShoulder":"clavicle_r","RightArm":"upperarm_r","RightForeArm":"lowerarm_r","RightHand":"hand_r",
   "LeftUpLeg":"thigh_l","LeftLeg":"calf_l","LeftFoot":"foot_l","LeftToeBase":"ball_l",
   "RightUpLeg":"thigh_r","RightLeg":"calf_r","RightFoot":"foot_r","RightToeBase":"ball_r"},
 "mixamo": {"Hips":"mixamorig:Hips","Spine02":"mixamorig:Spine","Spine01":"mixamorig:Spine1","Spine":"mixamorig:Spine2",
   "neck":"mixamorig:Neck","Head":"mixamorig:Head",
   "LeftShoulder":"mixamorig:LeftShoulder","LeftArm":"mixamorig:LeftArm","LeftForeArm":"mixamorig:LeftForeArm","LeftHand":"mixamorig:LeftHand",
   "RightShoulder":"mixamorig:RightShoulder","RightArm":"mixamorig:RightArm","RightForeArm":"mixamorig:RightForeArm","RightHand":"mixamorig:RightHand",
   "LeftUpLeg":"mixamorig:LeftUpLeg","LeftLeg":"mixamorig:LeftLeg","LeftFoot":"mixamorig:LeftFoot","LeftToeBase":"mixamorig:LeftToeBase",
   "RightUpLeg":"mixamorig:RightUpLeg","RightLeg":"mixamorig:RightLeg","RightFoot":"mixamorig:RightFoot","RightToeBase":"mixamorig:RightToeBase"},
 "rokoko": {"Hips":"Hips","Spine02":"Spine","Spine01":"Spine1","Spine":"Spine2","neck":"Neck","Head":"Head",
   "LeftShoulder":"LeftShoulder","LeftArm":"LeftArm","LeftForeArm":"LeftForeArm","LeftHand":"LeftHand",
   "RightShoulder":"RightShoulder","RightArm":"RightArm","RightForeArm":"RightForeArm","RightHand":"RightHand",
   "LeftUpLeg":"LeftUpLeg","LeftLeg":"LeftLeg","LeftFoot":"LeftFoot","LeftToeBase":"LeftToeBase",
   "RightUpLeg":"RightUpLeg","RightLeg":"RightLeg","RightFoot":"RightFoot","RightToeBase":"RightToeBase"},
}
MAPS["iclone"] = MAPS["mixamo"]

def clean():
    bpy.ops.wm.read_factory_settings(use_empty=True)

def retarget_one(fbx, meshy_path, rig, out_path):
    clean()
    bpy.ops.import_scene.fbx(filepath=fbx)
    src = next((o for o in bpy.data.objects if o.type=='ARMATURE'), None)
    if not src: raise RuntimeError(f"no armature in {fbx}")
    bpy.ops.import_scene.gltf(filepath=meshy_path)
    dst = max((o for o in bpy.data.objects if o.type=='ARMATURE' and o!=src), key=lambda o: len(o.data.bones))
    if not dst: raise RuntimeError("no Meshy armature")
    # action from source
    act = src.animation_data.action if src.animation_data else None
    if not act: raise RuntimeError(f"no action in {fbx}")
    cmap = MAPS[rig]
    # copy pose bone rotations (world-space correction via pose matrices is handled in Blender trial T3.1;
    # here we copy local rotation_quaternion/euler + Hips location, normalized cm->m)
    dst.animation_data_create(); dst.animation_data.action = act.copy(); dst.animation_data.action.name = os.path.splitext(os.path.basename(fbx))[0]
    newact = dst.animation_data.action
    # strip all fcurves, re-add mapped ones sampled frame-by-frame
    for fc in list(newact.fcurves):
        newact.fcurves.remove(fc)
    src_bones = {v:k for k,v in cmap.items()}  # src -> meshy
    scene = bpy.context.scene
    for fr in range(int(act.frame_range[0]), int(act.frame_range[1])+1):
        scene.frame_set(fr)
        for meshy_name, src_name in cmap.items():
            if src_name not in src.data.bones or meshy_name not in dst.data.bones: continue
            sp = src.pose.bones[src_name]; dp = dst.pose.bones[meshy_name]
            dp.rotation_mode = sp.rotation_mode
            if sp.rotation_mode=='QUATERNION': dp.rotation_quaternion = sp.rotation_quaternion
            else: dp.rotation_euler = sp.rotation_euler
            if meshy_name=="Hips":
                loc = sp.location.copy()
                if rig in ("mixamo","iclone"): loc = loc*0.01  # cm->m
                dp.location = loc
            dp.keyframe_insert("rotation_quaternion" if dp.rotation_mode=='QUATERNION' else "rotation_euler", frame=fr)
            if meshy_name=="Hips": dp.keyframe_insert("location", frame=fr)
    # export only Meshy mesh+armature with retargeted action (intermediate -> R2, NOT git)
    bpy.ops.object.select_all(action='DESELECT')
    for o in bpy.data.objects:
        if o.type in ('ARMATURE','MESH') and (o==dst or o.parent==dst): o.select_set(True)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    bpy.ops.export_scene.gltf(filepath=out_path, export_format='GLB', use_selection=True, export_animations=True, export_frame_range=True)
    print(f"OK {out_path}")

def main():
    argv = sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser(); p.add_argument("--meshy", required=True); p.add_argument("--src-dir", required=True)
    p.add_argument("--out-dir", required=True); p.add_argument("--rig", choices=list(MAPS), required=True)
    a = p.parse_args(argv)
    for f in sorted(os.listdir(a.src_dir)):
        if f.lower().endswith(".fbx"):
            retarget_one(os.path.join(a.src_dir,f), a.meshy, a.rig, os.path.join(a.out_dir, os.path.splitext(f)[0]+".glb"))

if __name__=="__main__": main()
