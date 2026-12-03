#!/usr/bin/env python3
"""Read-only fixed parent-chain rest-axis equivalence diagnostic.

Consumes arm_pose_audit.json and the locked bone map. It does not load/write
GLB or FBX, change animation keys, or modify production retargeting.
"""
import argparse
import json
import math
from pathlib import Path

ARM = ("LeftShoulder", "LeftArm", "LeftForeArm", "LeftHand",
       "RightShoulder", "RightArm", "RightForeArm", "RightHand")
SEGMENTS = (("Shoulder", "Arm"), ("Arm", "ForeArm"), ("ForeArm", "Hand"))
TIMES = (0.0, 0.3666666667, 0.8666666667, 1.2266666667, 1.5333333333)
EPS = 1e-10

def qn(q):
    n = math.sqrt(sum(float(x) ** 2 for x in q))
    if n < EPS:
        raise ValueError("zero quaternion")
    return [float(x) / n for x in q]

def qm(a, b):
    x, y, z, w = qn(a)
    X, Y, Z, W = qn(b)
    return qn([w*X+x*W+y*Z-z*Y, w*Y-x*Z+y*W+z*X,
               w*Z+x*Y-y*X+z*W, w*W-x*X-y*Y-z*Z])

def qi(q):
    x, y, z, w = qn(q)
    return [-x, -y, -z, w]

def qr(q, v):
    x, y, z, w = qn(q)
    vx, vy, vz = v
    tx, ty, tz = 2*(y*vz-z*vy), 2*(z*vx-x*vz), 2*(x*vy-y*vx)
    return [vx+w*tx+y*tz-z*ty, vy+w*ty+z*tx-x*tz, vz+w*tz+x*ty-y*tx]

def qa(a, b):
    d = abs(sum(x*y for x, y in zip(qn(a), qn(b))))
    return math.degrees(2*math.acos(max(0.0, min(1.0, d))))

def sub(a, b): return [x-y for x, y in zip(a, b)]
def add(a, b): return [x+y for x, y in zip(a, b)]
def scale(v, k): return [x*k for x in v]
def norm(v): return math.sqrt(sum(x*x for x in v))
def dist(a, b): return norm(sub(a, b))
def va(a, b):
    d = sum(x*y for x, y in zip(a, b))/(norm(a)*norm(b))
    return math.degrees(math.acos(max(-1.0, min(1.0, d))))

def rot(t): return qn(t["rotation_xyzw"])
def pos(t): return [float(x) for x in t["origin"]]
def transform_point(t, p):
    return add(pos(t), qr(rot(t), [p[i]*float(t["scale"][i]) for i in range(3)]))

def depth(name, parents):
    n, seen, d = name, {name}, 0
    while parents.get(n) is not None:
        n = parents[n]
        if n in seen or n not in parents: raise ValueError("invalid parent chain: "+name)
        seen.add(n); d += 1
    return d

def nearest(name, parents, mapped):
    n, seen = parents.get(name), {name}
    while n is not None:
        if n in seen or n not in parents: raise ValueError("invalid ancestor chain: "+name)
        if n in mapped: return n
        seen.add(n); n = parents[n]
    return None

def calculate(audit, bone_map):
    samples = audit["samples"]
    if len(samples) != 5 or any(abs(float(s["time_s"])-t) > 0.00015 for s,t in zip(samples,TIMES)):
        raise ValueError("audit does not contain the five required timestamps")
    si = {b["name"]: b for b in audit["skeleton_inventory"]["source"]["relevant_bones"]}
    ti = {b["name"]: b for b in audit["skeleton_inventory"]["target"]["relevant_bones"]}
    sp = {n:b.get("parent") for n,b in si.items()}
    tp = {n:b.get("parent") for n,b in ti.items()}
    mapping = {str(e["meshy"]):str(e["ue"]) for e in bone_map["bone_map"] if e.get("meshy") and e.get("ue")}
    if len(mapping) != int(bone_map["expected_mapped_count"]): raise ValueError("bone map count mismatch")
    mt, ms = set(mapping), set(mapping.values())
    if mt-set(ti) or ms-set(si): raise ValueError("bone inventory incomplete")
    src_node_t = audit["rest_pose"]["source"]["skeleton_world_transform"]
    tgt_node_t = audit["rest_pose"]["target"]["skeleton_world_transform"]
    src_node_q, tgt_node_q = rot(src_node_t), rot(tgt_node_t)

    def sr(name):
        return src_node_q if name is None else qm(src_node_q, rot(si[name]["rest_global_skeleton"]))
    def tr(name):
        return tgt_node_q if name is None else qm(tgt_node_q, rot(ti[name]["rest_global_skeleton"]))

    # A_j is fixed from the two nearest corresponding mapped-ancestor rest frames.
    ordered = sorted(mt, key=lambda n: depth(n,tp))
    parent_info, axes = {}, {}
    for tn in ordered:
        sn = mapping[tn]
        sa, ta = nearest(sn,sp,ms), nearest(tn,tp,mt)
        if (mapping.get(ta) if ta else None) != sa:
            raise ValueError("source/target nearest mapped ancestors do not correspond: "+tn)
        parent_info[tn] = (sa,ta)
        axes[tn] = qm(qi(tr(ta)), sr(sa))

    rows, max_rot, max_pos_shift = [], 0.0, 0.0
    for sample in samples:
        sb, tb = sample["source"]["bones"], sample["target"]["bones"]
        scur = {mapping[tn]: qm(src_node_q,rot(sb[tn]["pose_global_skeleton"])) for tn in ordered}
        candidate, residuals = {}, {}
        for tn in ordered:
            sn = mapping[tn]
            sa, ta = parent_info[tn]
            qsp = scur[sa] if sa else src_node_q
            qsc = scur[sn]
            qsp0, qsc0 = sr(sa), sr(sn)
            qtp0, qtc0 = tr(ta), tr(tn)
            qtp = candidate[ta] if ta else tgt_node_q
            src_delta = qm(qi(qsp),qsc)
            src_rest_delta = qm(qi(qsp0),qsc0)
            tgt_rest_delta = qm(qi(qtp0),qtc0)
            target_delta = qm(qm(qm(qm(axes[tn],src_delta),qi(src_rest_delta)),qi(axes[tn])),tgt_rest_delta)
            candidate[tn] = qm(qtp,target_delta)
            actual = qm(tgt_node_q,rot(tb[tn]["pose_global_skeleton"]))
            residuals[tn] = qa(candidate[tn],actual)
        max_rot = max(max_rot,max(residuals.values()))

        # Rebuild candidate joint positions from the existing target-local translations.
        cpos = {}
        for tn in sorted(ti,key=lambda n:depth(n,tp)):
            rec = tb.get(tn)
            local = pos(rec["pose_local"]) if rec else pos(ti[tn]["rest_local"])
            parent = tp[tn]
            cpos[tn] = local if parent is None else add(cpos[parent],qr(candidate.get(parent, tr(parent)),local))
        cworld = {n:transform_point(tgt_node_t,p) for n,p in cpos.items()}
        actual_pos = {n:pos({"origin":tb[n]["world_position_m"]}) for n in ARM}
        source_pos = {n:pos({"origin":sb[n]["world_position_m"]}) for n in ARM}
        candidate_pos = {n:cworld[n] for n in ARM}

        src_torso_q = qm(src_node_q,rot(sb["Spine"]["pose_global_skeleton"]))
        tgt_torso_q = qm(tgt_node_q,rot(tb["Spine"]["pose_global_skeleton"]))
        src_torso_p = pos({"origin":sb["Spine"]["world_position_m"]})
        tgt_torso_p = pos({"origin":tb["Spine"]["world_position_m"]})
        can_torso_q, can_torso_p = candidate["Spine"], cworld["Spine"]
        src_h = float(sample["source"]["torso_height_hips_to_head_world_m"])
        tgt_h = float(sample["target"]["torso_height_hips_to_head_world_m"])
        can_h = dist(cworld["Hips"],cworld["Head"])
        torso_axis = qm(qi(tr("Spine")),sr("spine_03"))
        basis_residual = qa(qm(qi(tgt_torso_q),src_torso_q),torso_axis)

        def metrics(target_positions,target_torso_p,target_torso_q,target_h):
            seg_world,seg_local=[],[]
            for side in ("Left","Right"):
                for a,b in SEGMENTS:
                    u,v=side+a,side+b
                    sv=scale(sub(source_pos[v],source_pos[u]),1/src_h)
                    tv=scale(sub(target_positions[v],target_positions[u]),1/target_h)
                    seg_world.append(va(sv,tv))
                    seg_local.append(va(qr(qm(torso_axis,qi(src_torso_q)),sv),qr(qi(target_torso_q),tv)))
            joint_world,joint_local=[],[]
            joint_rows={}
            for n in ARM:
                sv=scale(sub(source_pos[n],src_torso_p),1/src_h)
                tv=scale(sub(target_positions[n],target_torso_p),1/target_h)
                ew=dist(sv,tv)
                el=dist(qr(qm(torso_axis,qi(src_torso_q)),sv),qr(qi(target_torso_q),tv))
                joint_world.append(ew); joint_local.append(el)
                joint_rows[n]={"world_axis":ew,"torso_local_rest_axis_aligned":el}
            return {
                "six_segment_mean_world_deg":sum(seg_world)/6,
                "six_segment_max_world_deg":max(seg_world),
                "six_segment_mean_torso_local_deg":sum(seg_local)/6,
                "six_segment_max_torso_local_deg":max(seg_local),
                "eight_joint_mean_world_torso_heights":sum(joint_world)/8,
                "eight_joint_max_world_torso_heights":max(joint_world),
                "eight_joint_mean_torso_local_torso_heights":sum(joint_local)/8,
                "eight_joint_max_torso_local_torso_heights":max(joint_local),
                "joint_errors":joint_rows,
            }

        before=metrics(actual_pos,tgt_torso_p,tgt_torso_q,tgt_h)
        after=metrics(candidate_pos,can_torso_p,can_torso_q,can_h)
        shifts=[]
        for n in ARM:
            a=scale(sub(actual_pos[n],tgt_torso_p),1/tgt_h)
            b=scale(sub(candidate_pos[n],can_torso_p),1/can_h)
            shifts.append(dist(a,b))
        max_pos_shift=max(max_pos_shift,max(shifts))
        rows.append({
            "time_s":float(sample["time_s"]),
            "max_mapped_global_rotation_residual_deg":max(residuals.values()),
            "max_arm_global_rotation_residual_deg":max(residuals[n] for n in ARM),
            "max_hand_global_rotation_residual_deg":max(residuals[n] for n in ("LeftHand","RightHand")),
            "source_target_torso_basis_residual_deg":basis_residual,
            "before_existing_global_rest_offset":before,
            "after_fixed_local_rest_axis_candidate":after,
            "candidate_vs_existing_position_shift_torso_heights":{"mean":sum(shifts)/8,"max":max(shifts)},
        })
    # This is a method-equivalence diagnostic, not an animation-quality gate.
    # Fail closed if the fixed local formulation diverges from the existing global-rest-offset result.
    if max_rot > 0.1 or max_pos_shift > 0.001:
        raise ValueError(f"equivalence check failed: rotation residual={max_rot:.6f} deg, position shift={max_pos_shift:.8f} torso heights")

    return {
        "diagnostic_only":True,"production_retargeter_modified":False,
        "glb_written":False,"animation_keys_created":False,
        "method":"For each mapped bone, A_j = inverse(target nearest-mapped-ancestor rest world rotation) * source nearest-mapped-ancestor rest world rotation. The same A_j is held constant at all five times. Source effective child delta relative to the nearest mapped ancestor includes any intervening unmapped source bones; it is rest-normalized, conjugated through A_j, then composed onto the target mapped ancestor.",
        "sample_times_s":[float(s["time_s"]) for s in samples],
        "fixed_rest_axis_basis_per_bone":{n:{
            "source_bone":mapping[n],"source_nearest_mapped_ancestor":parent_info[n][0],
            "target_nearest_mapped_ancestor":parent_info[n][1],
            "basis_xyzw":axes[n],"basis_angle_deg":qa([0,0,0,1],axes[n])
        } for n in ordered},
        "sample_results":rows,
        "maximum_candidate_vs_existing_target_global_rotation_residual_deg":max_rot,
        "maximum_candidate_vs_existing_target_joint_position_shift_torso_heights":max_pos_shift,
        "interpretation":"The fixed parent-chain rest-axis candidate reproduces the existing global-rest-offset target pose to numerical precision. It is a coordinate-space reformulation, not a correction; segment and joint-position errors remain unchanged.",
    }

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--audit",required=True,type=Path)
    p.add_argument("--bone-map",required=True,type=Path)
    p.add_argument("--json",required=True,type=Path)
    a=p.parse_args()
    report=calculate(json.loads(a.audit.read_text()),json.loads(a.bone_map.read_text()))
    a.json.parent.mkdir(parents=True,exist_ok=True)
    a.json.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    print("FIXED PARENT-CHAIN REST-AXIS EQUIVALENCE: PASS (numerical sanity gate only; not production acceptance)")
    print("Max mapped rotation residual: %.6f deg" % report["maximum_candidate_vs_existing_target_global_rotation_residual_deg"])
    for r in report["sample_results"]:
        b,c=r["before_existing_global_rest_offset"],r["after_fixed_local_rest_axis_candidate"]
        print("%.4fs segment mean %.3f -> %.3f deg; arm-joint mean %.6f -> %.6f; hand rot residual %.6f deg; max joint-position shift %.8f" % (
            r["time_s"],b["six_segment_mean_world_deg"],c["six_segment_mean_world_deg"],
            b["eight_joint_mean_world_torso_heights"],c["eight_joint_mean_world_torso_heights"],
            r["max_hand_global_rotation_residual_deg"],r["candidate_vs_existing_position_shift_torso_heights"]["max"]))
if __name__=="__main__": main()
