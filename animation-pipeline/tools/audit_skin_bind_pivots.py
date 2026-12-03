#!/usr/bin/env python3
"""Read-only T3.2 inverse-bind consistency and arm-chain pivot diagnostic."""
import argparse, json, math
from pathlib import Path

CFG = {
 "source": {"torso":"spine_03","hips":"pelvis","head":"head",
   "chains":{"left":[("spine_05","clavicle_l","Spine","LeftShoulder"),("clavicle_l","upperarm_l","LeftShoulder","LeftArm"),("upperarm_l","lowerarm_l","LeftArm","LeftForeArm"),("lowerarm_l","hand_l","LeftForeArm","LeftHand")],
             "right":[("spine_05","clavicle_r","Spine","RightShoulder"),("clavicle_r","upperarm_r","RightShoulder","RightArm"),("upperarm_r","lowerarm_r","RightArm","RightForeArm"),("lowerarm_r","hand_r","RightForeArm","RightHand")]}},
 "target": {"torso":"Spine","hips":"Hips","head":"Head"}}

def ident(): return [[float(i==j) for j in range(4)] for i in range(4)]
def mm(a,b,n=4): return [[sum(a[i][k]*b[k][j] for k in range(n)) for j in range(n)] for i in range(n)]
def qnorm(q):
 n=math.sqrt(sum(float(x)*float(x) for x in q))
 if n<1e-12: raise ValueError("zero quaternion")
 return [float(x)/n for x in q]
def qmul(a,b):
 x,y,z,w=qnorm(a); X,Y,Z,W=qnorm(b)
 return qnorm([w*X+x*W+y*Z-z*Y,w*Y-x*Z+y*W+z*X,w*Z+x*Y-y*X+z*W,w*W-x*X-y*Y-z*Z])
def qinv(q):
 x,y,z,w=qnorm(q); return [-x,-y,-z,w]
def qrot(q,v):
 x,y,z,w=qnorm(q); vx,vy,vz=v
 tx,ty,tz=2*(y*vz-z*vy),2*(z*vx-x*vz),2*(x*vy-y*vx)
 return [vx+w*tx+y*tz-z*ty,vy+w*ty+z*tx-x*tz,vz+w*tz+x*ty-y*tx]
def qangle(q): return math.degrees(2*math.acos(max(-1,min(1,abs(qnorm(q)[3])))))
def qmat(q):
 x,y,z,w=qnorm(q)
 return [[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)], [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)], [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]]
def tfm(t):
 r=qmat(t["rotation_xyzw"]); s=t["scale"]; o=t["origin"]; m=ident()
 for i in range(3):
  for j in range(3): m[i][j]=r[i][j]*float(s[j])
  m[i][3]=float(o[i])
 return m
def inv3(a):
 d=a[0][0]*(a[1][1]*a[2][2]-a[1][2]*a[2][1])-a[0][1]*(a[1][0]*a[2][2]-a[1][2]*a[2][0])+a[0][2]*(a[1][0]*a[2][1]-a[1][1]*a[2][0])
 if abs(d)<1e-15: raise ValueError("singular basis")
 d=1/d
 return [[(a[1][1]*a[2][2]-a[1][2]*a[2][1])*d,(a[0][2]*a[2][1]-a[0][1]*a[2][2])*d,(a[0][1]*a[1][2]-a[0][2]*a[1][1])*d],[(a[1][2]*a[2][0]-a[1][0]*a[2][2])*d,(a[0][0]*a[2][2]-a[0][2]*a[2][0])*d,(a[0][2]*a[1][0]-a[0][0]*a[1][2])*d],[(a[1][0]*a[2][1]-a[1][1]*a[2][0])*d,(a[0][1]*a[2][0]-a[0][0]*a[2][1])*d,(a[0][0]*a[1][1]-a[0][1]*a[1][0])*d]]
def invt(m):
 a=inv3([r[:3] for r in m[:3]]); o=[m[i][3] for i in range(3)]; out=ident()
 for i in range(3):
  for j in range(3): out[i][j]=a[i][j]
  out[i][3]=-sum(a[i][j]*o[j] for j in range(3))
 return out
def point(m,p): return [sum(m[i][j]*p[j] for j in range(3))+m[i][3] for i in range(3)]
def sub(a,b): return [x-y for x,y in zip(a,b)]
def scale(v,k): return [float(x)*float(k) for x in v]
def norm(v): return math.sqrt(sum(x*x for x in v))
def dist(a,b): return norm(sub(a,b))
def angle(a,b):
 d=sum(x*y for x,y in zip(a,b))/(max(norm(a)*norm(b),1e-12)); return math.degrees(math.acos(max(-1,min(1,d))))
def mean4(ms): return [[sum(m[i][j] for m in ms)/len(ms) for j in range(4)] for i in range(4)]
def m_err(a,b,h):
 return {"translation_error_torso_heights":dist([a[i][3] for i in range(3)],[b[i][3] for i in range(3)])/max(h,1e-12),"max_abs_basis_element_error":max(abs(a[i][j]-b[i][j]) for i in range(3) for j in range(3))}
def matrix_json(m): return {"basis_rows":[[m[i][j] for j in range(3)] for i in range(3)],"origin":[m[i][3] for i in range(3)]}
def getbones(a,side): return {b["name"]:b for b in a["skeleton_inventory"][side]["relevant_bones"]}

def bind_audit(a,side,bones,torso_h):
 groups={}
 for name,b in bones.items():
  rest=tfm(b["rest_global_skeleton"])
  for bind in b.get("skin_bind_entries",[]):
   ibm=tfm(bind["bind_transform"])
   groups.setdefault(bind["mesh_node"],[]).append({"bone":name,"bind_index":bind["bind_index"],"name":bind["bind_name"],"rest_times_ibm":mm(rest,ibm),"ibm_times_rest":mm(ibm,rest)})
 out=[]
 for mesh_row in a["mesh_skin_summary"][side]["mesh_instances"]:
  mesh=mesh_row["node"]; entries=groups.get(mesh,[])
  f=[e["rest_times_ibm"] for e in entries]; r=[e["ibm_times_rest"] for e in entries]
  inferred=None; inferred_err=None; composition=None
  if f:
   mf,mr=mean4(f),mean4(r)
   ef=[m_err(x,mf,torso_h) for x in f]; er=[m_err(x,mr,torso_h) for x in r]
   sf=max(max(x.values()) for x in ef); sr=max(max(x.values()) for x in er)
   use_f=sf<=sr; inferred=mf if use_f else mr; errs=ef if use_f else er
   composition="rest_global_times_inverse_bind" if use_f else "inverse_bind_times_rest_global"
   inferred_err={"max_translation_error_torso_heights":max(x["translation_error_torso_heights"] for x in errs),"max_basis_error":max(x["max_abs_basis_element_error"] for x in errs)}
  checks=mesh_row.get("runtime_rest_palette_checks",[])
  if checks:
   residuals=[c.get("cross_bind_palette_residual",{}) for c in checks]
   cohesion={
    "bind_count_checked":len(checks),
    "max_translation_error":max(float(e.get("translation_error_m",0)) for e in residuals),
    "max_rotation_error_degrees":max(float(e.get("rotation_error_degrees",0)) for e in residuals),
    "max_scale_error":max(float(e.get("scale_error",0)) for e in residuals),
    "max_basis_error":max(float(e.get("max_abs_basis_element_error",0)) for e in residuals),
    "worst_bone":mesh_row.get("worst_cross_bind_palette_bone"),
    "reference_palette_transform":mesh_row.get("runtime_rest_palette_reference_transform")
   }
  else:
   cohesion=None
  out.append({
   "mesh_node":mesh,"relevant_binds_in_skeleton_inventory":len(entries),
   "total_mesh_binds":mesh_row.get("skin_bind_count"),
   "runtime_resolved_binds":mesh_row.get("resolved_bind_count"),
   "composition_order_used_for_relevant_inventory":composition,
   "inferred_common_transform_from_relevant_bones":matrix_json(inferred) if inferred else None,
   "relevant_bone_cross_bind_consistency":inferred_err,
   "mesh_to_skeleton_node_transform":mesh_row.get("mesh_to_skeleton_node_transform"),
   "runtime_rest_palette_cross_bind_consistency":cohesion,
   "interpretation":"The runtime palette B_global_rest * inverse_bind is expected to be a shared mesh-vertex-to-skeleton transform for all binds in one mesh. It is not required to be identity; only per-bind agreement is tested here."
  })
 return out

def pivot_height(bones,side,torso_name=None):
 c=CFG[side]; torso_name=torso_name or c["torso"]; torso=tfm(bones[torso_name]["rest_global_skeleton"]); inv=invt(torso)
 hips=tfm(bones[c["hips"]]["rest_global_skeleton"]); head=tfm(bones[c["head"]]["rest_global_skeleton"])
 return dist(point(inv,[hips[i][3] for i in range(3)]),point(inv,[head[i][3] for i in range(3)]))

def compare_local_offsets(a,sb,tb,hs,ht):
 rows={}; src_node_q=a["rest_pose"]["source"]["skeleton_world_transform"]["rotation_xyzw"]; tgt_node_q=a["rest_pose"]["target"]["skeleton_world_transform"]["rotation_xyzw"]
 defs={"left":[("shoulder_parent_to_joint","spine_05","clavicle_l","Spine","LeftShoulder"),("shoulder_to_upperarm","clavicle_l","upperarm_l","LeftShoulder","LeftArm"),("upperarm_to_forearm","upperarm_l","lowerarm_l","LeftArm","LeftForeArm"),("forearm_to_hand","lowerarm_l","hand_l","LeftForeArm","LeftHand")],
       "right":[("shoulder_parent_to_joint","spine_05","clavicle_r","Spine","RightShoulder"),("shoulder_to_upperarm","clavicle_r","upperarm_r","RightShoulder","RightArm"),("upperarm_to_forearm","upperarm_r","lowerarm_r","RightArm","RightForeArm"),("forearm_to_hand","lowerarm_r","hand_r","RightForeArm","RightHand")]}
 for side,edges in defs.items():
  rows[side]=[]
  for label,spn,sc,tpn,tc in edges:
   spq=qmul(src_node_q,sb[spn]["rest_global_skeleton"]["rotation_xyzw"]); tpq=qmul(tgt_node_q,tb[tpn]["rest_global_skeleton"]["rotation_xyzw"])
   basis=qmul(qinv(tpq),spq)
   sv=[float(x)/hs for x in sb[sc]["rest_local"]["origin"]]; tv=[float(x)/ht for x in tb[tc]["rest_local"]["origin"]]
   mapped=qrot(basis,sv)
   rows[side].append({"segment":label,"source_parent":spn,"source_child":sc,"target_parent":tpn,"target_child":tc,
    "parent_frame_rest_alignment_angle_deg":qangle(basis),"source_translation_in_target_parent_frame":mapped,"target_local_translation":tv,
    "source_length_torso_heights":norm(mapped),"target_length_torso_heights":norm(tv),"target_over_source_length_ratio":norm(tv)/max(norm(mapped),1e-12),
    "pivot_direction_difference_deg":angle(mapped,tv),"pivot_vector_error_torso_heights":dist(mapped,tv)})
 src_torso=tfm(sb["spine_03"]["rest_global_skeleton"]); src_inv=invt(src_torso)
 a3=tfm(sb["spine_03"]["rest_global_skeleton"]); a5=tfm(sb["spine_05"]["rest_global_skeleton"])
 span=dist(point(src_inv,[a3[i][3] for i in range(3)]),point(src_inv,[a5[i][3] for i in range(3)]))/hs
 return {"child_local_translation_comparison":rows,"unmapped_source_spine_03_to_spine_05_span_torso_heights":span}

def torso_relative_shoulder_offsets(a,sb,tb,hs,ht,target_torso_name="Spine"):
 sn=a["rest_pose"]["source"]["skeleton_world_transform"]["rotation_xyzw"]
 tn=a["rest_pose"]["target"]["skeleton_world_transform"]["rotation_xyzw"]
 sq=qmul(sn,sb["spine_03"]["rest_global_skeleton"]["rotation_xyzw"])
 tq=qmul(tn,tb[target_torso_name]["rest_global_skeleton"]["rotation_xyzw"])
 source_to_target=qmul(qinv(tq),sq)
 result={}
 for label,source_bone,target_bone in (("left","clavicle_l","LeftShoulder"),("right","clavicle_r","RightShoulder")):
  s_origin=sub(sb[source_bone]["rest_global_skeleton"]["origin"],sb["spine_03"]["rest_global_skeleton"]["origin"])
  t_origin=sub(tb[target_bone]["rest_global_skeleton"]["origin"],tb[target_torso_name]["rest_global_skeleton"]["origin"])
  s_local=scale(qrot(qinv(sb["spine_03"]["rest_global_skeleton"]["rotation_xyzw"]),s_origin),1.0/hs)
  t_local=scale(qrot(qinv(tb[target_torso_name]["rest_global_skeleton"]["rotation_xyzw"]),t_origin),1.0/ht)
  s_aligned=qrot(source_to_target,s_local)
  result[label]={
   "source_bone":source_bone,"target_bone":target_bone,
   "source_offset_torso_heights_aligned_to_target_torso":s_aligned,
   "target_offset_torso_heights":t_local,
   "source_offset_length_torso_heights":norm(s_aligned),
   "target_offset_length_torso_heights":norm(t_local),
   "position_difference_torso_heights":dist(s_aligned,t_local),
   "direction_difference_degrees":angle(s_aligned,t_local),
   "target_over_source_offset_length_ratio":norm(t_local)/max(norm(s_aligned),1e-12)
  }
 return result

def animated_arm_local_translation_deltas(a,arm_names):
 result={}
 for side in ("source","target"):
  rest=a["rest_pose"][side]["bones"]
  per_bone={}
  h=float(a["rest_pose"][side]["torso_height_hips_to_head_local_units"])
  for target_name in arm_names:
   rest_origin=rest[target_name]["pose_local"]["origin"]
   samples=[]
   for sample in a["samples"]:
    current=sample[side]["bones"][target_name]["pose_local"]["origin"]
    samples.append(dist(current,rest_origin)/max(h,1e-12))
   per_bone[target_name]={"max_delta_torso_heights":max(samples),"per_sample_torso_heights":samples}
  result[side]={"sample_count":len(a["samples"]),"max_local_translation_delta_torso_heights":max(v["max_delta_torso_heights"] for v in per_bone.values()),"by_bone":per_bone}
 return result

def animation_track_summary(a):
 source_names=["clavicle_l","upperarm_l","lowerarm_l","hand_l","clavicle_r","upperarm_r","lowerarm_r","hand_r"]
 target_names=["LeftShoulder","LeftArm","LeftForeArm","LeftHand","RightShoulder","RightArm","RightForeArm","RightHand"]
 result={}
 for side,names in (("source",source_names),("target",target_names)):
  tracks=a.get(side+"_animation_track_inventory",[])
  matched=[]
  for tr in tracks:
   path=str(tr.get("path","")).lower()
   if any(n.lower() in path for n in names):
    matched.append(tr)
  pos=[t for t in matched if t.get("type_name")=="POSITION_3D" or (t.get("type_name")=="VALUE" and "position" in str(t.get("path","")).lower())]
  rot=[t for t in matched if t.get("type_name")=="ROTATION_3D"]
  scale_tracks=[t for t in matched if t.get("type_name")=="SCALE_3D"]
  result[side]={"matching_arm_tracks":matched,"position_tracks":pos,"rotation_tracks":rot,"scale_tracks":scale_tracks,
   "matching_track_count":len(matched),"position_track_count":len(pos),"rotation_track_count":len(rot),"scale_track_count":len(scale_tracks)}
 return result

def source_upper_spine_helper_motion(a):
 rest=a["rest_pose"]["source"].get("diagnostic_bones",{})
 tracks=a.get("source_animation_track_inventory",[])
 names=["spine_04","spine_05","clavicle_scap_l","clavicle_scap_r","clavicle_pec_l","clavicle_pec_r","clavicle_out_l","clavicle_out_r","spine_04_latissimus_l","spine_04_latissimus_r"]
 out={}
 for name in names:
  if name not in rest:
   continue
  r=rest[name]
  local0=r["pose_local"]
  rel0=r["torso_relative_rotation_xyzw"]
  pos0=r["torso_relative_position_in_torso_heights"]
  local_pos0=local0["origin"]
  local_rot0=local0["rotation_xyzw"]
  rows=[]
  for sample in a["samples"]:
   b=sample["source"].get("diagnostic_bones",{}).get(name)
   if not b:
    continue
   local=b["pose_local"]
   qlocal=qmul(qinv(local_rot0),local["rotation_xyzw"])
   qrel=qmul(qinv(rel0),b["torso_relative_rotation_xyzw"])
   ldelta=dist(local["origin"],local_pos0)/max(float(a["rest_pose"]["source"]["torso_height_hips_to_head_local_units"]),1e-12)
   pdelta=dist(b["torso_relative_position_in_torso_heights"],pos0)
   rows.append({"time_s":float(sample["time_s"]),"landmark":sample.get("landmark"),
    "local_translation_delta_torso_heights":ldelta,
    "local_rotation_delta_degrees":qangle(qlocal),
    "torso_relative_position_delta_torso_heights":pdelta,
    "torso_relative_rotation_delta_degrees":qangle(qrel),
    "torso_relative_position":b["torso_relative_position_in_torso_heights"]})
  path_suffix=":"+name.lower()
  matching=[t for t in tracks if str(t.get("path","")).lower().endswith(path_suffix)]
  out[name]={"parent":r.get("parent"),"tracks":matching,"samples":rows,
   "max_local_translation_delta_torso_heights":max([x["local_translation_delta_torso_heights"] for x in rows],default=0.0),
   "max_local_rotation_delta_degrees":max([x["local_rotation_delta_degrees"] for x in rows],default=0.0),
   "max_torso_relative_position_delta_torso_heights":max([x["torso_relative_position_delta_torso_heights"] for x in rows],default=0.0),
   "max_torso_relative_rotation_delta_degrees":max([x["torso_relative_rotation_delta_degrees"] for x in rows],default=0.0)}
 return out

def shoulder_pivot_trajectory(a):
 rows={}
 source_torso_name=a.get("source_torso_anchor_bone","spine_03")
 target_torso_name=a.get("target_torso_anchor_bone","Spine")
 torso_target_key=target_torso_name
 for side in ("left","right"):
  bone="LeftShoulder" if side=="left" else "RightShoulder"
  samples=[]
  for sample in a["samples"]:
   s=sample["source"]["bones"][bone]
   t=sample["target"]["bones"][bone]
   qs=sample["source"]["bones"][torso_target_key]["pose_global_skeleton"]["rotation_xyzw"]
   qt=sample["target"]["bones"][torso_target_key]["pose_global_skeleton"]["rotation_xyzw"]
   qmap=qmul(qinv(qt),qs)
   source_pos=qrot(qmap,s["torso_relative_position_in_torso_heights"])
   target_pos=t["torso_relative_position_in_torso_heights"]
   samples.append({"time_s":float(sample["time_s"]),"landmark":sample.get("landmark"),
    "source_pivot_aligned_to_target_torso":source_pos,"target_pivot":target_pos,
    "position_error_torso_heights":dist(source_pos,target_pos),
    "direction_difference_degrees":angle(source_pos,target_pos)})
  rows[side]={"samples":samples,
   "source_pivot_excursion_torso_heights":max(dist(x["source_pivot_aligned_to_target_torso"],samples[0]["source_pivot_aligned_to_target_torso"]) for x in samples),
   "target_pivot_excursion_torso_heights":max(dist(x["target_pivot"],samples[0]["target_pivot"]) for x in samples),
   "max_source_target_position_error_torso_heights":max(x["position_error_torso_heights"] for x in samples)}
 return rows

def run(a,bm):
 res={}; bones={}
 target_torso_name=next((str(entry["meshy"]) for entry in bm["bone_map"] if entry.get("ue")=="spine_03"),CFG["target"]["torso"])
 source_torso_name="spine_03"
 for side in ("source","target"):
  bones[side]=getbones(a,side)
  required={CFG[side]["hips"],CFG[side]["head"]}
  required.add(source_torso_name if side=="source" else target_torso_name)
  if side=="source": required.update(["spine_04","spine_05","clavicle_l","clavicle_r","upperarm_l","upperarm_r","lowerarm_l","lowerarm_r","hand_l","hand_r"])
  else: required.update(["LeftShoulder","RightShoulder","LeftArm","RightArm","LeftForeArm","RightForeArm","LeftHand","RightHand"])
  missing=sorted(required-set(bones[side]))
  if missing: raise ValueError(f"{side} inventory missing bones: {missing}")
  h=pivot_height(bones[side],side,source_torso_name if side=="source" else target_torso_name)
  res[side]={"inverse_bind_audit":bind_audit(a,side,bones[side],h),"torso_height_rest_skeleton_units":h}
 pivots=compare_local_offsets(a,bones["source"],bones["target"],res["source"]["torso_height_rest_skeleton_units"],res["target"]["torso_height_rest_skeleton_units"])
 arm_names=["LeftShoulder","LeftArm","LeftForeArm","LeftHand","RightShoulder","RightArm","RightForeArm","RightHand"]
 torso_height_source=res["source"]["torso_height_rest_skeleton_units"]
 torso_height_target=res["target"]["torso_height_rest_skeleton_units"]
 return {"task":"T3.2_PHASE3_SKIN_BIND_AND_PIVOT_AUDIT","diagnostic_only":True,"production_retargeter_modified":False,"animation_keys_created":False,"glb_or_fbx_written":False,
  "source_scene_sha256":a.get("source_scene_sha256"),"target_glb_sha256":a.get("target_glb_sha256"),
  "source_torso_anchor_bone":source_torso_name,"target_torso_anchor_bone":target_torso_name,"results":res,
  "parent_chain_finding":{"target_shoulder_parent":"Spine (mapped from source spine_05)" if target_torso_name!="Spine" else "Spine (mapped from source spine_03)","source_clavicle_parent":"spine_05","unmapped_intermediates":["spine_04","spine_05"] if target_torso_name=="Spine" else [],"unmapped_source_spine_03_to_spine_05_span_torso_heights":pivots["unmapped_source_spine_03_to_spine_05_span_torso_heights"]},
  "parent_frame_local_offset_comparison":pivots["child_local_translation_comparison"],
  "effective_shoulder_offsets_relative_to_torso":torso_relative_shoulder_offsets(a,bones["source"],bones["target"],torso_height_source,torso_height_target,target_torso_name),
  "animated_arm_local_translation_deltas":animated_arm_local_translation_deltas(a,arm_names),
  "source_target_arm_animation_track_summary":animation_track_summary(a),
  "unmapped_source_upper_spine_and_helper_motion":source_upper_spine_helper_motion(a),
  "source_target_shoulder_pivot_trajectory":shoulder_pivot_trajectory(a),
  "limits":"Runtime rest-palette consistency tests agreement of B_global_rest * inverse_bind across binds in one mesh. The shared transform need not be identity. This does not measure per-vertex deformation quality. Pivot comparisons use the mapped source spine_03 torso anchor; they do not alone prove the complete cause of the raised-arm animation mismatch."}

def main():
 p=argparse.ArgumentParser(description=__doc__); p.add_argument("--audit",required=True,type=Path); p.add_argument("--bone-map",required=True,type=Path); p.add_argument("--json",required=True,type=Path); a=p.parse_args()
 audit=json.loads(a.audit.read_text()); bone_map=json.loads(a.bone_map.read_text()); report=run(audit,bone_map)
 a.json.parent.mkdir(parents=True,exist_ok=True); a.json.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
 print("SKIN BIND / PIVOT AUDIT GENERATED (diagnostic only; not production acceptance)")
 for side in ("source","target"):
  for m in report["results"][side]["inverse_bind_audit"]:
   pal=m.get("runtime_rest_palette_cross_bind_consistency")
   print(f"{side} {m['mesh_node']}: runtime binds={m['runtime_resolved_binds']}/{m['total_mesh_binds']}; shared palette basis residual={(pal['max_basis_error'] if pal else float('nan')):.8g}; translation residual={(pal['max_translation_error'] if pal else float('nan')):.8g}")
 for side,rows in report["parent_frame_local_offset_comparison"].items():
  for row in rows:
   print(f"{side} {row['segment']}: target/source length={row['target_over_source_length_ratio']:.4f}; pivot angle delta={row['pivot_direction_difference_deg']:.2f} deg; parent frame delta={row['parent_frame_rest_alignment_angle_deg']:.2f} deg")
 for side,row in report["effective_shoulder_offsets_relative_to_torso"].items():
  print(f"{side} shoulder offset: source={row['source_offset_length_torso_heights']:.5f}H; target={row['target_offset_length_torso_heights']:.5f}H; position error={row['position_difference_torso_heights']:.5f}H; direction error={row['direction_difference_degrees']:.2f} deg")
 for side,row in report["source_target_arm_animation_track_summary"].items():
  print(f"{side} arm tracks: {row['matching_track_count']} total; position={row['position_track_count']}; rotation={row['rotation_track_count']}; scale={row['scale_track_count']}")
 print(f"Max sampled local arm translation delta: source={report['animated_arm_local_translation_deltas']['source']['max_local_translation_delta_torso_heights']:.8g}H; target={report['animated_arm_local_translation_deltas']['target']['max_local_translation_delta_torso_heights']:.8g}H")
 for name,row in report["unmapped_source_upper_spine_and_helper_motion"].items():
  tracks=", ".join(f"{t['type_name']}:{t['key_count']}keys" for t in row["tracks"]) or "no animation tracks"
  print(f"unmapped source {name} parent={row['parent']}: {tracks}; max torso-relative rot delta={row['max_torso_relative_rotation_delta_degrees']:.3f} deg; max position delta={row['max_torso_relative_position_delta_torso_heights']:.5f}H")
 for side,row in report["source_target_shoulder_pivot_trajectory"].items():
  print(f"{side} shoulder pivot: source excursion={row['source_pivot_excursion_torso_heights']:.5f}H; target excursion={row['target_pivot_excursion_torso_heights']:.5f}H; max source/target position error={row['max_source_target_position_error_torso_heights']:.5f}H")
 print(f"Unmapped source spine_03->spine_05 span: {report['parent_chain_finding']['unmapped_source_spine_03_to_spine_05_span_torso_heights']:.4f} torso heights")
if __name__=="__main__": main()
