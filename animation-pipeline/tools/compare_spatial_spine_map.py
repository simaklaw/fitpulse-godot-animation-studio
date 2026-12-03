#!/usr/bin/env python3
"""Compare baseline and diagnostic spatial spine-map arm-pose audits."""
import argparse, json
from pathlib import Path

ARM=("LeftShoulder","LeftArm","LeftForeArm","LeftHand","RightShoulder","RightArm","RightForeArm","RightHand")
SEG=("Left_Shoulder_to_Arm","Left_Arm_to_ForeArm","Left_ForeArm_to_Hand",
     "Right_Shoulder_to_Arm","Right_Arm_to_ForeArm","Right_ForeArm_to_Hand")

def mean(xs): return sum(xs)/len(xs) if xs else 0.0
def summarize(a):
 samples=a["samples"]
 pos={n:[float(s["joint_position_comparison"][n]["position_error_in_torso_heights"]) for s in samples] for n in ARM}
 seg={k:[float(s["comparison"][k]["world_angular_difference_deg"]) for s in samples] for k in samples[0]["comparison"]}
 rotation=[]
 for s in samples:
  rotation.extend(float(x["angular_error_deg"]) for x in s["expected_vs_actual_retargeted_global_rotations"].values())
 parent=[x for x in a["mapped_arm_chain"] if not x["mapped_parent_matches_target_parent"]]
 return {
  "sample_times_s":[float(s["time_s"]) for s in samples],
  "arm_joint_position_errors":{n:{"mean":mean(v),"max":max(v)} for n,v in pos.items()},
  "mean_8_arm_joint_position_error":mean([x for v in pos.values() for x in v]),
  "mean_6_segment_direction_error_degrees":mean([x for v in seg.values() for x in v]),
  "max_6_segment_direction_error_degrees":max([x for v in seg.values() for x in v]),
  "mean_segment_errors_degrees":{k:mean(v) for k,v in seg.items()},
  "max_expected_vs_actual_global_rotation_error_degrees":max(rotation) if rotation else 0.0,
  "mapped_parent_mismatches":[{"source":x["source"],"target":x["target"],"source_parent":x["source_parent"],"target_parent":x["target_parent"],"mapped_source_parent":x["source_parent_mapped_to"]} for x in parent],
  "spine_joint_position_errors":{n:mean([float(s["joint_position_comparison"][n]["position_error_in_torso_heights"]) for s in samples]) for n in ("Spine02","Spine01","Spine") if n in samples[0]["joint_position_comparison"]},
  "rest_spine_joint_position_errors":{n:float(a["rest_pose"]["joint_position_comparison"][n]["position_error_in_torso_heights"]) for n in ("Spine02","Spine01","Spine") if n in a["rest_pose"]["joint_position_comparison"]}
 }

def run(base,alt,arm_rest=None):
 bs=summarize(base); ass=summarize(alt)
 if len(bs["sample_times_s"])!=len(ass["sample_times_s"]) or any(abs(x-y)>0.00015 for x,y in zip(bs["sample_times_s"],ass["sample_times_s"])):
  raise ValueError("baseline and spatial-map audit timestamps differ")
 delta=ass["mean_8_arm_joint_position_error"]-bs["mean_8_arm_joint_position_error"]
 result={
  "task":"T3.2_SPATIAL_SPINE_MAP_DIAGNOSTIC_COMPARISON",
  "diagnostic_only":True,"production_mapping_modified":False,"glb_or_fbx_written":False,
  "baseline_source_to_target_spine_map":{"Spine02":"spine_01","Spine01":"spine_02","Spine":"spine_03"},
  "spatial_hypothesis_source_to_target_spine_map":{"Spine02":"spine_03","Spine01":"spine_04","Spine":"spine_05"},
  "sample_times_s":bs["sample_times_s"],
  "baseline":bs,"spatial_hypothesis":ass,
  "delta_spatial_minus_baseline":{
   "mean_8_arm_joint_position_error":delta,
   "mean_6_segment_direction_error_degrees":ass["mean_6_segment_direction_error_degrees"]-bs["mean_6_segment_direction_error_degrees"],
   "max_6_segment_direction_error_degrees":ass["max_6_segment_direction_error_degrees"]-bs["max_6_segment_direction_error_degrees"]
  },
  "interpretation":"This is a same-source/same-target/same-timestamp diagnostic comparison only. Lower joint-position error does not by itself prove visual or skinning acceptance. No animation keys are synthesized; each GLB is generated from the same source AnimStack using its explicitly stated map."
 }
 if arm_rest is not None:
  ar=summarize(arm_rest)
  if len(bs["sample_times_s"])!=len(ar["sample_times_s"]) or any(abs(x-y)>0.00015 for x,y in zip(bs["sample_times_s"],ar["sample_times_s"])):
   raise ValueError("arm-rest candidate audit timestamps differ")
  result["arm_rest_translation_candidate"]=ar
  result["delta_arm_rest_translation_minus_spatial"]={
   "mean_8_arm_joint_position_error":ar["mean_8_arm_joint_position_error"]-ass["mean_8_arm_joint_position_error"],
   "mean_6_segment_direction_error_degrees":ar["mean_6_segment_direction_error_degrees"]-ass["mean_6_segment_direction_error_degrees"],
   "max_6_segment_direction_error_degrees":ar["max_6_segment_direction_error_degrees"]-ass["max_6_segment_direction_error_degrees"]
  }
  result["interpretation"] += " Optional arm-rest candidate uses source-derived static local rest translation vectors converted to mapped target-parent rest frames; no arm position animation tracks are generated."
 return result

def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument("--baseline",required=True,type=Path)
 p.add_argument("--spatial",required=True,type=Path)
 p.add_argument("--arm-rest",type=Path)
 p.add_argument("--json",required=True,type=Path)
 a=p.parse_args()
 r=run(json.loads(a.baseline.read_text()),json.loads(a.spatial.read_text()),json.loads(a.arm_rest.read_text()) if a.arm_rest else None)
 a.json.parent.mkdir(parents=True,exist_ok=True)
 a.json.write_text(json.dumps(r,ensure_ascii=False,indent=2)+"\n")
 for label,k in (("BASELINE",r["baseline"]),("SPATIAL",r["spatial_hypothesis"])):
  print(f"{label}: mean arm-joint error={k['mean_8_arm_joint_position_error']:.5f}H; mean segment error={k['mean_6_segment_direction_error_degrees']:.3f}deg; max segment error={k['max_6_segment_direction_error_degrees']:.3f}deg; mapped parent mismatches={len(k['mapped_parent_mismatches'])}")
 print("SPATIAL - BASELINE: arm-position delta={:.5f}H; segment-angle delta={:.3f}deg".format(r["delta_spatial_minus_baseline"]["mean_8_arm_joint_position_error"],r["delta_spatial_minus_baseline"]["mean_6_segment_direction_error_degrees"]))
 if "arm_rest_translation_candidate" in r:
  x=r["arm_rest_translation_candidate"]; d=r["delta_arm_rest_translation_minus_spatial"]
  print(f"ARM REST TRANSLATION CANDIDATE: mean arm-joint error={x['mean_8_arm_joint_position_error']:.5f}H; mean segment error={x['mean_6_segment_direction_error_degrees']:.3f}deg; max segment error={x['max_6_segment_direction_error_degrees']:.3f}deg")
  print("ARM REST CANDIDATE - SPATIAL: arm-position delta={:.5f}H; segment-angle delta={:.3f}deg".format(d["mean_8_arm_joint_position_error"],d["mean_6_segment_direction_error_degrees"]))
 print("SPATIAL SPINE MAP DIAGNOSTIC: GENERATED (not production acceptance)")
if __name__=="__main__": main()
