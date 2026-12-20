"""T7.45 diagnostic raster proof from real GLB geometry, stdlib only.

These are flat-shaded orthographic point-cloud/triangle projections of the
real source/experimental GLB bind geometry plus skeleton joint centers.
Not a substitute for the interactive HTML viewer and not video frames.
"""
import json, math, struct, zlib
from pathlib import Path
import audit_raw_gltf_skin as raw
from export_glb import build_glb
from hand_graft import ROOT
OUT=ROOT/"docs/audits/T7.45"

def png(rows):
    h=len(rows); w=len(rows[0])//3; data=b"".join(b"\x00"+bytes(r) for r in rows)
    def chunk(tag,payload): return struct.pack(">I",len(payload))+tag+payload+struct.pack(">I",zlib.crc32(tag+payload)&0xffffffff)
    return b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,2,0,0,0))+chunk(b"IDAT",zlib.compress(data,6))+chunk(b"IEND",b"")

def load(profile):
    data=(ROOT/"characters/meshy/meshy_rigged.glb").read_bytes() if profile=="source" else build_glb("Female")[0]
    _,doc,buf=raw.parse_glb(data); skin=doc["skins"][0]; prim=doc["meshes"][0]["primitives"][0]
    pos=raw.read_accessor(doc,buf,prim["attributes"]["POSITION"])[0]
    idx=[i for i, in raw.read_accessor(doc,buf,prim["indices"])[0]]
    _,_,rest=raw.compute_hierarchy(doc); joints=[tuple(rest[n][12:15]) for n in skin["joints"]]; names=[doc["nodes"][n]["name"] for n in skin["joints"]]
    return pos,idx,joints,names,doc

def render(pos,idx,joints,bounds,size=520,skeleton=False):
    rows=[bytearray((18,24,34)*size) for _ in range(size)]; depth=[[-1e9]*size for _ in range(size)]
    xmin,xmax,ymin,ymax=bounds; sx=(size-20)/(xmax-xmin); sy=(size-20)/(ymax-ymin); s=min(sx,sy)
    def xy(p): return (10+(p[0]-xmin)*s, size-10-(p[1]-ymin)*s, p[2])
    for k in range(0,len(idx),3):
        tri=[xy(pos[i]) for i in idx[k:k+3]]; det=(tri[1][0]-tri[0][0])*(tri[2][1]-tri[0][1])-(tri[2][0]-tri[0][0])*(tri[1][1]-tri[0][1])
        if abs(det)<1e-8: continue
        l=max(0,math.ceil(min(x for x,y,z in tri))); r=min(size-1,int(max(x for x,y,z in tri))); t=max(0,math.ceil(min(y for x,y,z in tri))); b=min(size-1,int(max(y for x,y,z in tri)))
        for y in range(t,b+1):
            for x in range(l,r+1):
                f=((x-tri[0][0])*(tri[2][1]-tri[0][1])-(y-tri[0][1])*(tri[2][0]-tri[0][0]))/det; g=((tri[1][0]-tri[0][0])*(y-tri[0][1])-(tri[1][1]-tri[0][1])*(x-tri[0][0]))/det
                if min(f,g,1-f-g)>=-1e-8:
                    z=tri[0][2]+f*(tri[1][2]-tri[0][2])+g*(tri[2][2]-tri[0][2])
                    if z>depth[y][x]: depth[y][x]=z; rows[y][3*x:3*x+3]=bytes((170,190,215))
    if skeleton:
        for p in joints:
            x,y,z=xy(p); x,y=int(x),int(y)
            for yy in range(max(0,y-2),min(size,y+3)):
                for xx in range(max(0,x-2),min(size,x+3)): rows[yy][3*xx:3*xx+3]=bytes((255,90,80))
    return png(rows)

def main():
    out={}
    for profile in ("source","experimental"):
        pos,idx,joints,names,doc=load(profile); xs=[p[0] for p in pos]; ys=[p[1] for p in pos]
        full=(min(xs),max(xs),min(ys),max(ys)); jy=[p[1] for p in joints]
        hand_names=[n for n in names if "Hand" in n or n.split("_")[0] in ("thumb","index","middle","ring","pinky")]
        hp=[joints[names.index(n)] for n in hand_names]; cx=sum(p[0] for p in hp)/len(hp); cy=sum(p[1] for p in hp)/len(hp)
        # Closeup is both hands combined in bind T-pose coordinates; jointly centered viewport.
        close=(cx-.28,cx+.28,cy-.28,cy+.28)
        for label,bounds,sk in (("full",full,False),("hands",close,False),("skeleton",full,True)):
            name=profile+"_"+label+".png"; data=render(pos,idx,joints,bounds,skeleton=sk); (OUT/name).write_bytes(data); out[name]=len(data)
    print(json.dumps(out,indent=1))

if __name__=="__main__": main()
