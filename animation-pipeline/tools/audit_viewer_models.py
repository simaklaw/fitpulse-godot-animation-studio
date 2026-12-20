"""T7.45: audit the real source and reproducible experimental GLBs for the HTML viewer.

This does not alter the production file. The experimental GLB is rebuilt
outside git into FITPULSE_GLB_OUT/tmp and parsed independently.
"""
from __future__ import annotations
import hashlib, json, math
from pathlib import Path
import audit_raw_gltf_skin as raw
from audit_exported_glb import audit as audit_exported
from export_glb import write_glb
from hand_graft import ROOT, Sandbox
from rest_field import FieldRig
from pushup_contact import Capture
from hand_review import skin_point

SOURCE_SHA="4523b5f9f568148f5f14b14d293d9b23130dd046f0a0263b2bb3d5fc52b71aab"
EXP_SHA="c0a85e7daf1778eabe80d00fb2810350864f8f40904d6e8a9f8827c7382829d3"
OUT=ROOT/"docs/audits/T7.45/model_audit.json"

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def glb_summary(data):
    _,doc,buf=raw.parse_glb(data)
    skins=doc.get("skins",[])
    joints=len(skins[0]["joints"]) if skins else 0
    names=[doc["nodes"][n].get("name","") for n in skins[0]["joints"]] if skins else []
    versions={"nodes":len(doc.get("nodes",[])),"meshes":len(doc.get("meshes",[])),"skins":len(skins),"joints":joints,"bone_names":names,"animations":[{"name":a.get("name"),"channels":len(a.get("channels",[])),"samplers":len(a.get("samplers",[]))} for a in doc.get("animations",[])]}
    total_v=total_i=0; skinned_nodes=0
    for node in doc.get("nodes",[]):
        if "skin" in node: skinned_nodes+=1
    versions["skinned_nodes"]=skinned_nodes
    for mesh in doc.get("meshes",[]):
        for prim in mesh.get("primitives",[]):
            pos=prim["attributes"]["POSITION"]; total_v+=doc["accessors"][pos]["count"]
            if "indices" in prim: total_i+=doc["accessors"][prim["indices"]]["count"]
    versions["vertices"]=total_v; versions["indices"]=total_i; versions["triangles"]=total_i//3
    return versions

def normal_reversals_004(profile):
    """Use the validated T7.38 captured-004 FK; no invented finger keys."""
    src=Capture(); rig=FieldRig(Sandbox(profile),src); rig.fit_rest(src)
    out={}
    def normal(pts,f):
        a,b,c=(pts[i] for i in f); u=[b[k]-a[k] for k in range(3)]; v=[c[k]-a[k] for k in range(3)]
        return (u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0])
    base={i:rig.points[i] for i in rig.model.used}
    faces=[f for f in rig.model.faces if all(i in base for i in f)]
    for label,t in (("004_start",0.0),("004_mid",src.duration/2),("004_end",src.duration)):
        mats,_=rig.fk(src.pose(t)); posed={i:skin_point(rig.points[i],rig.weights[i],mats) for i in base}
        flips=checked=0
        for f in faces:
            a=normal(base,f); b=normal(posed,f)
            if math.hypot(*a)<1e-15 or math.hypot(*b)<1e-15: continue
            checked+=1; flips += sum(x*y for x,y in zip(a,b))<0
        out[label]={"faces_checked":checked,"normal_reversals":flips}
    return out

def main():
    source=ROOT/"characters/meshy/meshy_rigged.glb"
    before=sha(source)
    exp_path, stats = write_glb("Female")
    exp_path=Path(exp_path); exp_bytes=exp_path.read_bytes()
    source_bytes=source.read_bytes()
    exp_audit=audit_exported("Female")
    result={
      "schema":"T7.45 model audit v1",
      "source":{"file":"characters/meshy/meshy_rigged.glb","sha256_before":before,"sha256_after":sha(source),"expected_sha256":SOURCE_SHA,"changed":before!=sha(source),**glb_summary(source_bytes)},
      "experimental_female":{"path_outside_repo":str(exp_path),"bytes":len(exp_bytes),"sha256":hashlib.sha256(exp_bytes).hexdigest(),"expected_sha256":EXP_SHA,"stats":stats,**glb_summary(exp_bytes),"serialized_digit_audit_failures":exp_audit["failures"],"bind_pair_clearances_mm":{side:{k:v["min_surface_distance_mm"] for k,v in hand["surface"].items()} for side,hand in exp_audit["hands"].items()},"region_triangles":{side:hand["region_triangles"] for side,hand in exp_audit["hands"].items()}},
      "known_004_surface":{"Female":"T7.41 production path clean at start/mid/end","Male":"T7.41 known defect frozen: Left thumb-index 24, Right 37, ring-pinky 12 intersections in every sampled 004 pose; Male is not exported as the experimental default"},
      "normal_reversals_captured_004_female":normal_reversals_004("Female"),
      "limitations":["Experimental Female GLB contains no embedded animation; viewer reports this honestly.","Source Meshy GLB contains one running animation and 24 joints; its hand geometry is still the original Meshy mitten-like shells, not the grafted hands.","GitHub Actions artifact files are ZIP downloads and cannot be loaded directly as a browser GLB URL without separate static publication."],
    }
    assert before==SOURCE_SHA==result["source"]["sha256_after"]
    assert result["experimental_female"]["sha256"]==EXP_SHA
    assert result["experimental_female"]["joints"]==64
    assert result["experimental_female"]["serialized_digit_audit_failures"]==[]
    OUT.parent.mkdir(parents=True,exist_ok=True); OUT.write_text(json.dumps(result,indent=1)+chr(10))
    print(json.dumps({"source_sha":before,"experimental":str(exp_path),"experimental_sha":result["experimental_female"]["sha256"],"animations":result["source"]["animations"]},indent=1))

if __name__=="__main__": main()
