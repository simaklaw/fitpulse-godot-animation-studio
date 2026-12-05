#!/usr/bin/env python3
"""Independent QC of retargeted GLB (Meshy). Reads the GLB itself, distrusts retarget report.
Usage: python3 qc_glb_retarget.py <glb> <bone_map.json> [--exercise ID] [--json out.json]"""
import argparse, json, math, struct, sys
from pathlib import Path
def read_glb(p):
    d=Path(p).read_bytes(); assert d[:4]==b"glTF"
    off,doc,b=12,None,None
    while off<len(d):
        ln,ty=struct.unpack_from("<I4s",d,off); off+=8; ch=d[off:off+ln]; off+=ln
        if ty==b"JSON": doc=json.loads(ch)
        elif ty==b"BIN\x00": b=ch
    assert doc and b is not None; return doc,b
def acc(doc,b,i):
    a=doc["accessors"][i]; assert a["componentType"]==5126
    bv=doc["bufferViews"][a["bufferView"]]; n={"SCALAR":1,"VEC2":2,"VEC3":3,"VEC4":4}[a["type"]]
    base=bv.get("byteOffset",0)+a.get("byteOffset",0); stride=bv.get("byteStride",n*4)
    return [struct.unpack_from("<%df"%n,b,base+k*stride) for k in range(a["count"])]
def qmul(a,b):
    ax,ay,az,aw=a; bx,by,bz,bw=b
    return (aw*bx+ax*bw+ay*bz-az*by,aw*by-ax*bz+ay*bw+az*bx,aw*bz+ax*by-ay*bx+az*bw,aw*bw-ax*bx-ay*by-az*bz)
def qrot(q,v):
    x,y,z,w=q; vx,vy,vz=v
    tx=2*(y*vz-z*vy); ty=2*(z*vx-x*vz); tz=2*(x*vy-y*vx)
    return (vx+w*tx+y*tz-z*ty,vy+w*ty+z*tx-x*tz,vz+w*tz+x*ty-y*tx)
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("glb"); ap.add_argument("bone_map")
    ap.add_argument("--exercise",default="bodyweight_squat"); ap.add_argument("--json",default="")
    ap.add_argument("--finger-rig",action="store_true",
                    help="Phase 5 contract: 24 locked body joints plus exactly 30 declared finger joints "
                         "(15 per hand, order index/middle/ring/pinky/thumb x 1..3). Nothing is relaxed: "
                         "the body joint set must still match exactly and every extra joint must be declared.")
    a=ap.parse_args(); doc,b=read_glb(a.glb); nodes=doc["nodes"]
    name={i:n.get("name","") for i,n in enumerate(nodes)}
    parent={c:i for i,n in enumerate(nodes) for c in n.get("children",[])}
    def world(idx):
        chain=[]; j=idx
        while True:
            chain.append(j)
            if j not in parent: break
            j=parent[j]
        pos=(0.,0.,0.); rot=(0.,0.,0.,1.); scl=(1.,1.,1.)
        for j in reversed(chain):
            n=nodes[j]; lp=n.get("translation",[0,0,0]); lr=n.get("rotation",[0,0,0,1]); ls=n.get("scale",[1,1,1])
            # A node translation is transformed by its accumulated parent scale.
            sv=qrot(rot,[scl[k]*lp[k] for k in range(3)])
            pos=tuple(pos[k]+sv[k] for k in range(3)); rot=qmul(rot,lr); scl=tuple(scl[k]*ls[k] for k in range(3))
        return pos,rot,scl
    hips=next((i for i,n in name.items() if n=="Hips"),None); assert hips is not None
    hpos,_,_=world(hips); ppos,prot,pscl=world(parent[hips]) if hips in parent else ((0,0,0),(0,0,0,1),(1,1,1))
    bone_map_doc=json.loads(Path(a.bone_map).read_text())
    expected={e["meshy"] for e in bone_map_doc["bone_map"] if e.get("ue")}
    expected_joint_names=set(bone_map_doc.get("expected_joint_names", []))
    gates=[]; metrics={}
    def gate(nm,ok,val): gates.append({"name":nm,"pass":bool(ok),"value":val}); print("GATE %s %s %s"%(nm,"PASS" if ok else "FAIL",val))
    skins=doc.get("skins",[]); anims=doc.get("animations",[])
    gate("skins==1",len(skins)==1,len(skins))
    if a.finger_rig:
        declared_fingers={"%s%s%d"%(f,s,k) for f in ("Index","Middle","Ring","Pinky","Thumb")
                          for s in ("Left","Right") for k in (1,2,3)}
        joint_list=[name[i] for i in skins[0]["joints"]] if skins else []
        body_names=[nm for nm in joint_list if nm not in declared_fingers]
        actual_joint_names=set(joint_list)
        gate("joints==24+30",bool(skins) and len(joint_list)==54,len(joint_list))
        gate("exact locked target joint names (body)",set(body_names)==expected_joint_names,
             sorted(set(body_names)^expected_joint_names))
        gate("declared finger joints exact (30)",(actual_joint_names-declared_fingers)==set(body_names)
             and len(actual_joint_names&declared_fingers)==30,
             sorted(actual_joint_names^declared_fingers^expected_joint_names))
        gate("first 24 joints keep the body order",joint_list[:24]==[nm for nm in joint_list if nm in expected_joint_names],
             len([nm for nm in joint_list if nm in expected_joint_names]))
    else:
        gate("joints==24",bool(skins) and len(skins[0]["joints"])==24,len(skins[0]["joints"]) if skins else 0)
        actual_joint_names={name[i] for i in skins[0]["joints"]} if skins else set()
        gate("exact locked target joint names",actual_joint_names==expected_joint_names,sorted(actual_joint_names ^ expected_joint_names))
        finger_joint_names=sorted(nm for nm in actual_joint_names if any(part in nm.lower() for part in ("finger","thumb","pinky","index","middle","ring")))
        gate("no extra finger joints (Phase 2B)",not finger_joint_names,finger_joint_names)
    gate("animations==1",len(anims)==1,len(anims))
    if len(anims)==1:
        an=anims[0]
        gate("name has exercise",a.exercise in an.get("name",""),an.get("name",""))
        gate("no running","running" not in an.get("name","").lower(),an.get("name",""))
        rn=set(); tn=set(); sn=set(); fin=True; norm=True; dur=0.0; hw=None; sr=0.0; sp=0.0
        for ch in an["channels"]:
            p=ch["target"]["path"]; ni=ch["target"].get("node"); s=an["samplers"][ch["sampler"]]
            ts=acc(doc,b,s["input"]); vs=acc(doc,b,s["output"]); dur=max(dur,ts[-1][0])
            if not all(math.isfinite(x) for v in vs for x in v): fin=False
            if p=="rotation":
                rn.add(ni)
                for v in vs:
                    if abs(math.sqrt(sum(x*x for x in v))-1)>1e-3: norm=False
                if len(vs)>1:
                    d=abs(sum(vs[0][k]*vs[-1][k] for k in range(4))); sr=max(sr,math.degrees(2*math.acos(min(1.0,d))))
            elif p=="translation":
                tn.add(ni)
                if ni==hips:
                    hw=[tuple(ppos[k]+qrot(prot,[pscl[k]*v[k] for k in range(3)])[k] for k in range(3)) for v in vs]
                    if len(hw)>1: sp=math.dist(hw[0],hw[-1])
            elif p=="scale": sn.add(ni)
        rot_names={name[i] for i in rn}
        if a.finger_rig:
            # every mapped body bone must be rotated; the only extra rotation channels
            # allowed are the declared finger joints, and they must all be present
            gate("rot==mapped body",rot_names&expected==expected,sorted((rot_names&expected)^expected))
            gate("rot channels only mapped + declared fingers",
                 (rot_names-expected)==declared_fingers,
                 sorted((rot_names-expected)^declared_fingers))
        else:
            gate("rot==mapped",rot_names==expected,sorted(rot_names^expected))
        gate("trans only Hips",{name[i] for i in tn}=={"Hips"},sorted(name[i] for i in tn))
        gate("no scale",not sn,len(sn)); gate("finite",fin,fin); gate("normalized",norm,norm)
        gate("rest y [0.6,1.2]m",0.6<=hpos[1]<=1.2,round(hpos[1],4))
        if hw:
            ys=[p[1] for p in hw]; amp=max(ys)-min(ys)
            st=max(math.dist(hw[i],hw[i-1]) for i in range(1,len(hw))) if len(hw)>1 else 0
            gate("min y [0.25,0.95]m",0.25<=min(ys)<=0.95,round(min(ys),4))
            gate("max y [0.7,1.25]m",0.7<=max(ys)<=1.25,round(max(ys),4))
            gate("amp [0.10,0.70]m",0.10<=amp<=0.70,round(amp,4))
            gate("step <0.30m",st<0.30,round(st,4))
        else: gate("Hips translation",False,"missing")
        metrics={"duration_s":dur,"loop_seam_rot_deg":round(sr,3),"loop_seam_pos_m":round(sp,4)}
    ok=all(g["pass"] for g in gates)
    rep={"verdict":"PASS" if ok else "FAIL","gates":gates,"metrics":metrics}
    if a.json: Path(a.json).write_text(json.dumps(rep,indent=2,ensure_ascii=False))
    print("QC VERDICT",rep["verdict"]); sys.exit(0 if ok else 1)
if __name__=="__main__": main()
