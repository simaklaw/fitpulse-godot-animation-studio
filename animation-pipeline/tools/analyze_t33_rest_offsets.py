#!/usr/bin/env python3
"""Read-only, parent-frame-aligned rest-space comparison for T3.3."""
import argparse, json, math

def _dot(a,b): return sum(x*y for x,y in zip(a,b))
def _transpose(a): return [list(row) for row in zip(*a)]
def _mv(a,v): return [_dot(row,v) for row in a]
def _mm(a,b):
    bt=_transpose(b)
    return [[_dot(row,col) for col in bt] for row in a]
def _sub(a,b): return [x-y for x,y in zip(a,b)]
def _norm(v): return math.sqrt(_dot(v,v))
def _normalize(v):
    n=_norm(v)
    if n<1e-10: raise ValueError("Cannot normalize a zero-length transform basis axis")
    return [x/n for x in v]
def _cross(a,b):
    return [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]]
def _rotation_from_basis(t):
    x_raw,y_raw,z_raw=t["basis_x"],t["basis_y"],t["basis_z"]
    x=_normalize(x_raw)
    yp=[y_raw[i]-_dot(y_raw,x)*x[i] for i in range(3)]
    y=_normalize(yp)
    z=_normalize(_cross(x,y))
    if _dot(z,z_raw)<=0:
        raise ValueError("Transform basis is reflected or degenerate; refusing rotation-only analysis")
    return [[x[0],y[0],z[0]],[x[1],y[1],z[1]],[x[2],y[2],z[2]]]
def _transform(bone):
    t=bone["rest_global_transform"]
    return {"r":_rotation_from_basis(t),"p":list(t["origin"])}
def _inverse_rigid(t):
    rt=_transpose(t["r"])
    return {"r":rt,"p":_mv(rt,[-x for x in t["p"]])}
def _compose(a,b):
    return {"r":_mm(a["r"],b["r"]),"p":[x+y for x,y in zip(_mv(a["r"],b["p"]),a["p"])]}
def _relative(parent,child): return _compose(_inverse_rigid(parent),child)
def _identity():
    return {"r":[[1.,0.,0.],[0.,1.,0.],[0.,0.,1.]],"p":[0.,0.,0.]}
def _angle_degrees(a,b):
    r=_mm(_transpose(a),b)
    c=max(-1.,min(1.,(sum(r[i][i] for i in range(3))-1.)/2.))
    return math.degrees(math.acos(c))

def _root_alignment(mapping,source,target):
    # Source pelvis may have an unmapped helper/root parent. Find the first
    # mapped source bone whose target counterpart is also a target root.
    for sn,tn in mapping.items():
        ancestor=source[sn].get("parent","")
        while ancestor and ancestor not in mapping:
            ancestor=source.get(ancestor,{}).get("parent","")
        target_parent=target[tn].get("parent","")
        if not ancestor and not target_parent:
            return _mm(_transform(target[tn])["r"],_transpose(_transform(source[sn])["r"]))
    return _identity()["r"]

def analyze_mapping(report,mapping,label):
    source={b["name"]:b for b in report["source_skeleton"]["bones"]}
    target={b["name"]:b for b in report["target_skeleton"]["bones"]}
    scale=float(report["landmark_alignment"]["estimated_target_to_source_scale"])
    root_alignment=_root_alignment(mapping,source,target)
    root_translation = [0.0, 0.0, 0.0]
    for root_source, root_target in mapping.items():
        ancestor = source[root_source].get("parent", "")
        while ancestor and ancestor not in mapping:
            ancestor = source.get(ancestor, {}).get("parent", "")
        if not ancestor and not target[root_target].get("parent", ""):
            source_root = _transform(source[root_source])
            target_root = _transform(target[root_target])
            aligned_root_origin = [v * scale for v in _mv(root_alignment, source_root["p"])]
            root_translation = _sub(target_root["p"], aligned_root_origin)
            break
    rows=[]
    for sn,tn in mapping.items():
        if sn not in source or tn not in target:
            rows.append({"source_bone":sn,"target_bone":tn,"status":"BLOCKED_BONE_MISSING"})
            continue
        ancestor=source[sn].get("parent","")
        while ancestor and ancestor not in mapping:
            ancestor=source.get(ancestor,{}).get("parent","")
        tp=target[tn].get("parent","")
        mapped_target=mapping.get(ancestor,"") if ancestor else ""
        parent_ok=mapped_target==tp
        sp_transform=_transform(source[ancestor]) if ancestor else _identity()
        tp_transform=_transform(target[tp]) if tp else _identity()
        source_local=_relative(sp_transform,_transform(source[sn]))
        target_local=_relative(tp_transform,_transform(target[tn]))
        # Convert the source child transform from its mapped-ancestor frame
        # into the target-parent frame before comparing positions/orientations.
        parent_alignment=_mm(_mm(_transpose(tp_transform["r"]),root_alignment),sp_transform["r"])
        aligned_pos=[v*scale for v in _mv(parent_alignment,source_local["p"])]
        aligned_rot=_mm(parent_alignment,source_local["r"])
        if not ancestor and not tp:
            # The root pair establishes the global translation anchor. Without
            # this term its raw origin delta is a coordinate-origin artifact.
            aligned_pos = [v + root_translation[i] for i, v in enumerate(
                [v * scale for v in _mv(root_alignment, source_local["p"])])]

        rows.append({
            "source_bone":sn,"target_bone":tn,
            "source_nearest_mapped_ancestor":ancestor or None,
            "mapped_ancestor_target":mapped_target or None,"target_parent":tp or None,
            "parent_chain_compatible":parent_ok,
            "source_animation_track_count":int(source[sn].get("animation_tracks",0)),
            "aligned_source_local_origin_cm":aligned_pos,
            "target_local_origin_cm":target_local["p"],
            "aligned_local_translation_delta_cm":_norm(_sub(target_local["p"],aligned_pos)),
            "aligned_local_basis_delta_degrees":_angle_degrees(aligned_rot,target_local["r"])
        })
    return {"label":label,"pairs":rows,
                "root_anchor_translation_target_units":root_translation,
                "parent_chain_mismatch_count":sum(not r.get("parent_chain_compatible",False) for r in rows if "parent_chain_compatible" in r)}

def analyze(report):
    current={p["animstack_bone"]:p["meshy_bone"] for p in report["bone_mapping"]["pairs"]}
    candidate=dict(current)
    candidate.pop("spine_02",None); candidate.pop("spine_03",None)
    candidate["spine_04"]="Spine01"; candidate["spine_05"]="Spine"
    current_result=analyze_mapping(report,current,"current bone map")
    candidate_result=analyze_mapping(report,candidate,"spine_01->Spine02, spine_04->Spine01, spine_05->Spine")
    return {
        "schema_version":2,"task":"T3.3_PARENT_FRAME_ALIGNED_REST_SPACE_DIAGNOSTIC","read_only":True,
        "scale_target_units_per_source_unit":report["landmark_alignment"]["estimated_target_to_source_scale"],
        "root_anchor_translation_target_units":current_result["root_anchor_translation_target_units"],
        "current_mapping":current_result,
        "track_preserving_spine_candidate":candidate_result,
        "interpretation":("Source basis scale is removed before rigid-transform math. Source local offsets are rotated "
          "from the source mapped-parent frame into the target-parent frame using the mapped root alignment. "
          "These are rest-space correction measurements, not deformation errors or proof of compatibility. "
          "No skeleton, skin, weights, animation, or production asset is modified.")
    }

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--input",required=True); parser.add_argument("--output",required=True)
    args=parser.parse_args()
    with open(args.input,encoding="utf-8") as f: report=json.load(f)
    result=analyze(report)
    with open(args.output,"w",encoding="utf-8") as f:
        json.dump(result,f,indent=2); f.write("\n")
    print(json.dumps({"read_only":True,"schema_version":result["schema_version"],
      "current_parent_mismatches":result["current_mapping"]["parent_chain_mismatch_count"],
      "candidate_parent_mismatches":result["track_preserving_spine_candidate"]["parent_chain_mismatch_count"],
      "output":args.output},indent=2))
if __name__=="__main__": main()
