#!/usr/bin/env python3
"""Read-only connected-surface and local wrist-shell audit."""
import hashlib, json, sys
from collections import Counter, defaultdict
from pathlib import Path
import bpy
from mathutils import Vector

EXPECTED = "2a1ecaa9d440ca59e93f88115d80ec5571d07ee8c4290bfa714a0a75393caff1"
SIDES = ("L", "R")
RADIUS = 0.060


def sha(path):
    h=hashlib.sha256()
    with open(path,"rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()


def find_rig():
    arms=[o for o in bpy.data.objects if o.type=="ARMATURE" and o.name=="Adjustable Mannequin"]
    if len(arms)!=1: raise RuntimeError(f"Expected one armature, found {len(arms)}")
    arm=arms[0]
    meshes=[o for o in bpy.data.objects if o.type=="MESH" and any(m.type=="ARMATURE" and m.object==arm for m in o.modifiers)]
    if not meshes: raise RuntimeError("No skinned mesh")
    return arm,max(meshes,key=lambda o:len(o.data.vertices))


def main():
    args=sys.argv[sys.argv.index("--")+1:]
    if len(args)!=2: raise SystemExit("usage: blender --python script.py -- source.blend output_dir")
    source,out=map(Path,args); out.mkdir(parents=True,exist_ok=True)
    source_sha=sha(source)
    if source_sha!=EXPECTED: raise RuntimeError(f"Unexpected source SHA: {source_sha}")
    bpy.ops.wm.open_mainfile(filepath=str(source))
    arm,mesh=find_rig()
    verts=mesh.data.vertices
    world=[mesh.matrix_world @ v.co for v in verts]
    parent=list(range(len(verts))); rank=[0]*len(verts)
    def find(x):
        while parent[x]!=x:
            parent[x]=parent[parent[x]]; x=parent[x]
        return x
    def union(a,b):
        a=find(a); b=find(b)
        if a==b:return
        if rank[a]<rank[b]:a,b=b,a
        parent[b]=a
        if rank[a]==rank[b]:rank[a]+=1
    for e in mesh.data.edges: union(e.vertices[0],e.vertices[1])
    roots=[find(i) for i in range(len(verts))]
    comp_sizes=Counter(roots)
    root_to_id={r:i for i,r in enumerate(sorted(comp_sizes,key=lambda x:(-comp_sizes[x],x)))}
    global_components=[{"component_id":root_to_id[r],"vertex_count":int(n)} for r,n in sorted(comp_sizes.items(),key=lambda kv:-kv[1])]
    group_names={g.index:g.name for g in mesh.vertex_groups}
    sides={}
    for side in SIDES:
        fore=arm.pose.bones.get(f"forearm.{side}"); hand=arm.pose.bones.get(f"hand.{side}")
        if fore is None or hand is None: raise RuntimeError(f"Missing wrist bones {side}")
        fore_tail=arm.matrix_world @ fore.tail; hand_head=arm.matrix_world @ hand.head
        joint=(fore_tail+hand_head)*0.5
        axis=(fore_tail-fore.head).normalized()
        selected=[]
        component_vertices=defaultdict(set)
        group_counts=Counter()
        for i,p in enumerate(world):
            off=p-joint
            if off.length<=RADIUS:
                cid=root_to_id[roots[i]]
                selected.append(i); component_vertices[cid].add(i)
                for a in verts[i].groups:
                    if a.weight>0.01: group_counts[group_names.get(a.group,str(a.group))]+=1
        # Local face inventory and boundary incidence within the sampled sphere.
        local_faces=[]
        for poly in mesh.data.polygons:
            center=sum((world[i] for i in poly.vertices),Vector())/len(poly.vertices)
            if (center-joint).length<=RADIUS: local_faces.append(poly.index)
        edge_face_count=Counter()
        for poly_id in local_faces:
            ids=list(mesh.data.polygons[poly_id].vertices)
            for k in range(len(ids)):
                edge_face_count[tuple(sorted((ids[k],ids[(k+1)%len(ids)])))]+=1
        local_boundary=sum(1 for e,n in edge_face_count.items() if n==1)
        local_nonmanifold=sum(1 for e,n in edge_face_count.items() if n>2)
        comp_rows=[]
        for cid,ids in sorted(component_vertices.items(),key=lambda kv:-len(kv[1])):
            pts=[world[i] for i in ids]
            comp_rows.append({
                "component_id":cid,"vertices_in_wrist_sphere":len(ids),
                "bounds_min_world_m":[round(min(p[j] for p in pts),6) for j in range(3)],
                "bounds_max_world_m":[round(max(p[j] for p in pts),6) for j in range(3)]
            })
        sides[side]={
            "joint_world_m":[round(float(x),6) for x in joint],
            "sample_radius_m":RADIUS,
            "vertices_in_sphere":len(selected),
            "global_connected_components_present":len(component_vertices),
            "components":comp_rows,
            "local_faces_by_centroid":len(local_faces),
            "local_boundary_edges_by_face_incidence":local_boundary,
            "local_nonmanifold_edges_by_face_incidence":local_nonmanifold,
            "most_common_vertex_groups":group_counts.most_common(20),
            "interpretation":"Global mesh connectivity is computed from shared mesh edges. Local face boundary counts are from a sphere-clipped face subset and can include artificial clipping boundaries; they are not proof of open holes."
        }
    report={
        "read_only":True,"source_sha256":source_sha,"blender":bpy.app.version_string,
        "armature":arm.name,"mesh":mesh.name,"mesh_vertex_count":len(verts),
        "global_connected_component_count":len(comp_sizes),
        "global_components_largest_first":global_components[:30],
        "sides":sides,
        "limitations":[
            "Connectivity is topological edge connectivity, not proof that surfaces are visually welded or free of coincident/overlapping shells.",
            "A single connected component can still contain narrow bridges, intersecting surfaces, poor normals or bad deformation.",
            "The local spherical sample includes nearby palm and forearm; it is not a pure wrist ring.",
            "No mesh, weights, materials, modifiers, actions, pose or source file is modified."
        ]
    }
    target=out/"t731_wrist_surface_connectivity.json"
    target.write_text(json.dumps(report,indent=2),encoding="utf-8")
    print("T731_CONNECTIVITY "+json.dumps({"components":len(comp_sizes),"sides":{k:{"components":v["global_connected_components_present"],"verts":v["vertices_in_sphere"],"local_boundary_edges":v["local_boundary_edges_by_face_incidence"]} for k,v in sides.items()}}))


if __name__=="__main__": main()
