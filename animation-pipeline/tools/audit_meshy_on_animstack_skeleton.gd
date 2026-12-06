#!/usr/bin/env -S godot --headless --script
## Read-only audit: can Meshy geometry be rebound to the AnimStack skeleton?
extends SceneTree
func _initialize() -> void:
 var a := _args(OS.get_cmdline_user_args())
 for k in ["pack","target","map","report"]:
  if not a.has(k): push_error("missing --"+k); quit(2); return
 var packed := load(str(a.pack)) as PackedScene
 if packed == null: _fail(a,"AnimStack PackedScene load failed"); return
 var src := packed.instantiate(); root.add_child(src)
 var ss := _find_skeleton(src); var player := _find_player(src)
 if ss == null or player == null: _fail(a,"AnimStack Skeleton3D/AnimationPlayer missing"); return
 var doc := GLTFDocument.new(); var state := GLTFState.new()
 if doc.append_from_file(ProjectSettings.globalize_path(str(a.target)),state) != OK: _fail(a,"Meshy GLB import failed"); return
 var dst := doc.generate_scene(state); root.add_child(dst); await process_frame
 var ts := _find_skeleton(dst)
 if ts == null: _fail(a,"Meshy Skeleton3D missing"); return
 var map_doc = JSON.parse_string(FileAccess.get_file_as_string(str(a.map)))
 if typeof(map_doc) != TYPE_DICTIONARY: _fail(a,"Bone map JSON invalid"); return
 var source_index := {}; var target_index := {}
 for i in ss.get_bone_count(): source_index[str(ss.get_bone_name(i))] = i
 for i in ts.get_bone_count(): target_index[str(ts.get_bone_name(i))] = i
 var clip := _find_animation(player,str(a.get("anim-name","Unreal Take")))
 if clip == null: _fail(a,"Source animation clip not found"); return
 var track_paths: Array[String] = []
 for i in clip.get_track_count(): track_paths.append(str(clip.track_get_path(i)))
 var source_bones: Array = []; var finger_bones: Array = []; var finger_track_count := 0; var source_track_counts := {}
 var tokens := ["thumb","index","middle","ring","pinky","finger"]
 for i in ss.get_bone_count():
  var name := str(ss.get_bone_name(i)); var pi := ss.get_bone_parent(i)
  var parent_name := "" if pi < 0 else str(ss.get_bone_name(pi))
  var tracks: Array[String] = []
  for path in track_paths:
   if path.ends_with(":"+name): tracks.append(path)
  var lower := name.to_lower(); var is_finger := false
  for token in tokens:
   if lower.contains(token): is_finger = true
  var item := {"name":name,"index":i,"parent":parent_name,"rest_local_origin":_vec(ss.get_bone_rest(i).origin),"rest_global_origin":_vec(ss.get_bone_global_rest(i).origin),"rest_global_transform":_transform(ss.get_bone_global_rest(i)),"animation_tracks":tracks.size(),"track_paths":tracks}
  source_bones.append(item)
  source_track_counts[name] = tracks.size()
  if is_finger: finger_bones.append(item); finger_track_count += tracks.size()
 var pairs: Array = []; var missing_source: Array[String] = []; var missing_target: Array[String] = []
 var source_to_target := {}
 for entry in map_doc.get("bone_map",[]):
  var mt = entry.get("meshy", null); var st = entry.get("ue", null)
  if mt != null and st != null and str(mt) != "" and str(st) != "": source_to_target[str(st)] = str(mt)
 for entry in map_doc.get("bone_map",[]):
  # Entries with ue=null are intentionally unmapped helper bones, not missing joints.
  var raw_target = entry.get("meshy", null); var raw_source = entry.get("ue", null)
  if raw_target == null or raw_source == null: continue
  var tn := str(raw_target); var sn := str(raw_source)
  if tn == "" or sn == "": continue
  var sok := source_index.has(sn); var tok := target_index.has(tn)
  if not sok: missing_source.append(sn)
  if not tok: missing_target.append(tn)
  var sp := ""; var tp := ""
  if sok:
   var p := ss.get_bone_parent(int(source_index[sn]))
   if p >= 0: sp = str(ss.get_bone_name(p))
  if tok:
   var p := ts.get_bone_parent(int(target_index[tn]))
   if p >= 0: tp = str(ts.get_bone_name(p))
  var expected_target_parent := ""
  var nearest_mapped_source_ancestor := ""
  var collapsed_source_ancestors: Array[String] = []
  var parent_status := "UNVERIFIED"
  if sok:
   var cursor := ss.get_bone_parent(int(source_index[sn]))
   while cursor >= 0:
    var ancestor_name := str(ss.get_bone_name(cursor))
    if source_to_target.has(ancestor_name):
     nearest_mapped_source_ancestor = ancestor_name
     expected_target_parent = str(source_to_target[ancestor_name])
     break
    collapsed_source_ancestors.append(ancestor_name)
    cursor = ss.get_bone_parent(cursor)
  if sp == "root" and tp == "":
   parent_status = "ROOT_MATCH"
  elif nearest_mapped_source_ancestor != "":
   parent_status = "MATCH" if expected_target_parent == tp else "MISMATCH"
  elif sp == "" and tp == "":
   parent_status = "ROOT_MATCH"
  else:
   parent_status = "GAP_UNMAPPED_SOURCE_PARENT"
  pairs.append({"meshy_bone":tn,"animstack_bone":sn,"source_exists":sok,"target_exists":tok,"source_parent":sp,"target_parent":tp,"nearest_mapped_source_ancestor":nearest_mapped_source_ancestor,"collapsed_source_ancestors":collapsed_source_ancestors,"expected_target_parent":expected_target_parent,"parent_chain_status":parent_status,"parent_name_matches":sp==tp})
 var parent_chain_ok := 0; var parent_chain_gaps: Array = []; var parent_chain_mismatches: Array = []
 for pair in pairs:
  if pair.parent_chain_status == "MATCH" or pair.parent_chain_status == "ROOT_MATCH": parent_chain_ok += 1
  elif pair.parent_chain_status == "GAP_UNMAPPED_SOURCE_PARENT": parent_chain_gaps.append({"animstack_bone":pair.animstack_bone,"meshy_bone":pair.meshy_bone,"source_parent":pair.source_parent,"target_parent":pair.target_parent})
  elif pair.parent_chain_status == "MISMATCH": parent_chain_mismatches.append({"animstack_bone":pair.animstack_bone,"meshy_bone":pair.meshy_bone,"expected_target_parent":pair.expected_target_parent,"actual_target_parent":pair.target_parent})
 var rest_metrics := _rest_segment_metrics(pairs,source_index,target_index,ss,ts,source_to_target)
 var landmark_metrics := _landmark_alignment_metrics(pairs,source_index,target_index,ss,ts,source_track_counts)
 var source_meshes := _mesh_inventory(src,ss); var target_meshes := _mesh_inventory(dst,ts)
 var target_animation_metrics := _target_animation_inventory(dst)
 var target_to_source:Dictionary={}
 for pair in pairs:
  if pair.source_exists and pair.target_exists:
   target_to_source[str(pair.meshy_bone)]=str(pair.animstack_bone)
 var headfront_collapse := _headfront_parent_collapse_assessment(dst,ts,target_to_source,target_animation_metrics)
 var skin_mapping_metrics:=_weighted_skin_mapping_assessment(target_meshes,target_to_source)
 var map_ok := missing_source.is_empty() and missing_target.is_empty()
 var report := {
  "schema_version":1,"task":"T3.3_MESHY_ON_ANIMSTACK_SKELETON_READ_ONLY_AUDIT","read_only":true,
  "source_pack":str(a.pack),"target_glb":str(a.target),
  "animation":{"name":str(a.get("anim-name","Unreal Take")),"length_s":clip.length,"track_count":clip.get_track_count(),"track_paths":track_paths},
  "source_skeleton":{"bone_count":ss.get_bone_count(),"bones":source_bones,"finger_bone_count":finger_bones.size(),"finger_bones_with_animation_tracks":finger_track_count,"finger_bones":finger_bones},
  "target_skeleton":{"bone_count":ts.get_bone_count(),"bones":_bone_inventory(ts)},"target_animation":target_animation_metrics,"headfront_collapse_assessment":headfront_collapse,
  "bone_mapping":{"mapped_pairs":pairs.size(),"all_source_bones_present":missing_source.is_empty(),"all_target_bones_present":missing_target.is_empty(),"missing_source_bones":missing_source,"missing_target_bones":missing_target,"parent_name_match_count":_parent_match_count(pairs),"parent_chain_compatible_count":parent_chain_ok,"parent_chain_gaps":parent_chain_gaps,"parent_chain_mismatches":parent_chain_mismatches,"pairs":pairs},
  "rest_segment_metrics":rest_metrics,
  "landmark_alignment":landmark_metrics,
  "mesh_inventory":{"animstack":source_meshes,"meshy":target_meshes},
  "skin_rebind_mapping":skin_mapping_metrics,
  "assessment":{"mapped_skeleton_compatibility":"POTENTIALLY_COMPATIBLE" if map_ok else "BLOCKED_MISSING_BONES","skin_rebind_compatibility":skin_mapping_metrics.status,"finger_animation_available":finger_track_count>0,"geometry_rebind_performed":false,"skin_weights_modified":false,"animation_modified":false,"production_asset_created":false}
 }
 _write(str(a.report),report)
 print("T3.3 AUDIT ",report.assessment.mapped_skeleton_compatibility)
 print("BONES source=",ss.get_bone_count()," target=",ts.get_bone_count()," finger=",finger_bones.size()," finger_tracks=",finger_track_count)
 print("MAP pairs=",pairs.size()," missing source=",missing_source.size()," missing target=",missing_target.size())
 print("MISSING_SOURCE_BONES=",JSON.stringify(missing_source))
 print("MISSING_TARGET_BONES=",JSON.stringify(missing_target))
 print("T3.3_REPORT_JSON_BEGIN")
 print(JSON.stringify(report, "\\t"))
 print("T3.3_REPORT_JSON_END")
 # A completed audit is successful even when its compatibility verdict is BLOCKED.
 quit(0)
func _args(args:PackedStringArray)->Dictionary:
 var d := {}; var i := 0
 while i < args.size():
  if str(args[i]).begins_with("--") and i+1 < args.size(): d[str(args[i]).substr(2)] = args[i+1]; i += 2
  else: i += 1
 return d
func _find_skeleton(n:Node)->Skeleton3D:
 if n is Skeleton3D: return n
 for c in n.get_children():
  var found := _find_skeleton(c)
  if found != null: return found
 return null
func _find_player(n:Node)->AnimationPlayer:
 if n is AnimationPlayer: return n
 for c in n.get_children():
  var found := _find_player(c)
  if found != null: return found
 return null
func _find_animation(p:AnimationPlayer,wanted:String)->Animation:
 for ln in p.get_animation_library_list():
  var lib := p.get_animation_library(ln)
  for nm in lib.get_animation_list():
   if str(nm).to_lower().contains(wanted.to_lower()): return lib.get_animation(nm)
 return null
func _bone_inventory(s:Skeleton3D)->Array:
 var out:Array=[]
 for i in s.get_bone_count():
  var p:=s.get_bone_parent(i)
  out.append({"name":str(s.get_bone_name(i)),"index":i,"parent":"" if p<0 else str(s.get_bone_name(p)),"rest_local_origin":_vec(s.get_bone_rest(i).origin),"rest_global_origin":_vec(s.get_bone_global_rest(i).origin),"rest_global_transform":_transform(s.get_bone_global_rest(i))})
 return out
func _mesh_inventory(n:Node,skeleton:Skeleton3D)->Array:
 var out:Array=[]
 if n is MeshInstance3D:
  var m:=n as MeshInstance3D
  var skin_report:Dictionary={"available":false,"reason":"mesh missing"}
  if m.mesh!=null:
   skin_report=_skin_weight_inventory(m.mesh,m.skin,skeleton)
  out.append({"path":str(n.get_path()),"surface_count":0 if m.mesh==null else m.mesh.get_surface_count(),"has_skin_resource":m.skin!=null,"skeleton_path":str(m.skeleton),"skin_weight_inventory":skin_report})
 for c in n.get_children(): out.append_array(_mesh_inventory(c,skeleton))
 return out
func _target_animation_inventory(n:Node)->Dictionary:
 var p:=_find_player(n)
 var names:Array[String]=[]
 var headfront_tracks:Array[String]=[]
 var head_tracks:Array[String]=[]
 var all_tracks:Array[String]=[]
 if p!=null:
  for library_name in p.get_animation_library_list():
   var lib:=p.get_animation_library(library_name)
   for animation_name in lib.get_animation_list():
    var clip:=lib.get_animation(animation_name)
    names.append(str(library_name)+"/"+str(animation_name))
    for track_index in clip.get_track_count():
     var path:=str(clip.track_get_path(track_index))
     all_tracks.append(path)
     if path.ends_with(":headfront"): headfront_tracks.append(str(animation_name)+":"+path)
     if path.ends_with(":Head") or path.ends_with(":head"): head_tracks.append(str(animation_name)+":"+path)
 return {"animation_player_found":p!=null,"animation_count":names.size(),"animation_names":names,"track_count":all_tracks.size(),"headfront_track_count":headfront_tracks.size(),"headfront_tracks":headfront_tracks,"head_track_count":head_tracks.size(),"head_tracks":head_tracks,"interpretation":"Target GLB animation inventory; zero headfront tracks means the helper has no independent animated channel in the imported target scene."}
func _find_skin_bind(n:Node,skeleton:Skeleton3D,bone_name:String)->Dictionary:
 if n is MeshInstance3D:
  var m:=n as MeshInstance3D
  if m.skin!=null:
   for bind_index in m.skin.get_bind_count():
    var bone_index:=m.skin.get_bind_bone(bind_index)
    var bind_name:=str(m.skin.get_bind_name(bind_index))
    var resolved:=skeleton.find_bone(StringName(bind_name)) if bind_name!="" else bone_index
    if resolved>=0 and resolved<skeleton.get_bone_count() and str(skeleton.get_bone_name(resolved))==bone_name:
     return {"available":true,"mesh_path":str(m.get_path()),"bind_index":bind_index,"pose":m.skin.get_bind_pose(bind_index)}
 for child in n.get_children():
  var found:=_find_skin_bind(child,skeleton,bone_name)
  if found.get("available",false): return found
 return {"available":false}
func _headfront_parent_collapse_assessment(n:Node,skeleton:Skeleton3D,target_to_source:Dictionary,target_animation:Dictionary)->Dictionary:
 var head_index:=skeleton.find_bone("Head")
 var front_index:=skeleton.find_bone("headfront")
 if head_index<0 or front_index<0:
  return {"status":"BLOCKED_REQUIRED_BONE_MISSING","head_bone_found":head_index>=0,"headfront_bone_found":front_index>=0}
 var parent_index:=skeleton.get_bone_parent(front_index)
 var parent_is_head:=parent_index==head_index
 var head_bind:=_find_skin_bind(n,skeleton,"Head")
 var front_bind:=_find_skin_bind(n,skeleton,"headfront")
 var bind_composition_match:=false
 var head_composition:Transform3D=Transform3D.IDENTITY
 var front_composition:Transform3D=Transform3D.IDENTITY
 var origin_error:=INF
 var basis_error:=INF
 if head_bind.get("available",false) and front_bind.get("available",false):
  head_composition=skeleton.get_bone_global_rest(head_index)*head_bind.pose
  front_composition=skeleton.get_bone_global_rest(front_index)*front_bind.pose
  origin_error=head_composition.origin.distance_to(front_composition.origin)
  basis_error=max(head_composition.basis.x.distance_to(front_composition.basis.x),max(head_composition.basis.y.distance_to(front_composition.basis.y),head_composition.basis.z.distance_to(front_composition.basis.z)))
  bind_composition_match=origin_error<=0.001 and basis_error<=0.001
 var no_independent_animation=int(target_animation.get("headfront_track_count",0))==0
 var safe_candidate:bool=parent_is_head and bool(head_bind.get("available",false)) and bool(front_bind.get("available",false)) and bind_composition_match and no_independent_animation
 return {"status":"CANDIDATE_SAFE_TO_COLLAPSE_TO_HEAD" if safe_candidate else "BLOCKED_COLLAPSE_VALIDATION","head_bone_found":true,"headfront_bone_found":true,"headfront_parent":"Head" if parent_is_head else str(skeleton.get_bone_name(parent_index)),"parent_is_head":parent_is_head,"head_skin_bind_available":head_bind.get("available",false),"headfront_skin_bind_available":front_bind.get("available",false),"headfront_independent_track_count":int(target_animation.get("headfront_track_count",0)),"headfront_has_no_independent_animation":no_independent_animation,"bind_rest_composition_match":bind_composition_match,"bind_rest_origin_error":origin_error,"bind_rest_basis_max_axis_error":basis_error,"head_rest_times_bind":_transform(head_composition),"headfront_rest_times_bind":_transform(front_composition),"proposed_source_bone":str(target_to_source.get("Head","")),"interpretation":"Algebraic candidate only: the static child helper may follow Head without independent motion, and both bind/rest compositions match. This does not perform a rebind or replace animated deformation/render QA."}
func _weighted_skin_mapping_assessment(meshes:Array,target_to_source:Dictionary)->Dictionary:
 var available_skin_meshes:=0
 var unresolved_bind_count:=0
 var weighted_bind_count:=0
 var mapped_weighted_bind_count:=0
 var unmapped_weight_mass:=0.0
 var total_weight_mass:=0.0
 var unmapped_weighted_binds:Array=[]
 var unavailable_mesh_paths:Array=[]
 for mesh_entry in meshes:
  var inventory:Dictionary=mesh_entry.get("skin_weight_inventory",{})
  if not inventory.get("available",false):
   unavailable_mesh_paths.append(str(mesh_entry.get("path","")))
   continue
  available_skin_meshes+=1
  unresolved_bind_count+=inventory.get("unresolved_skin_bind_indices",[]).size()
  for binding in inventory.get("skin_bindings",[]):
   var affected_vertices:=int(binding.get("weighted_vertex_count",0))
   var weight_mass:=float(binding.get("total_weight",0.0))
   total_weight_mass+=weight_mass
   if affected_vertices<=0:
    continue
   weighted_bind_count+=1
   var target_bone_name:=str(binding.get("resolved_skeleton_bone_name",""))
   if target_to_source.has(target_bone_name):
    mapped_weighted_bind_count+=1
   else:
    unmapped_weight_mass+=weight_mass
    unmapped_weighted_binds.append({"target_mesh_path":str(mesh_entry.get("path","")),"bind_index":int(binding.get("bind_index",-1)),"target_bone":target_bone_name,"weighted_vertex_count":affected_vertices,"nonzero_influence_count":int(binding.get("nonzero_influence_count",0)),"total_weight":weight_mass,"average_weight_per_affected_vertex":0.0 if affected_vertices==0 else weight_mass/float(affected_vertices),"source_bone_mapping":null})
 var status:="WEIGHTED_BINDS_MAPPED_REQUIRES_REST_BIND_VALIDATION"
 if available_skin_meshes==0:
  status="BLOCKED_SKIN_DATA_UNAVAILABLE"
 elif unresolved_bind_count>0:
  status="BLOCKED_UNRESOLVED_SKIN_BIND"
 elif not unmapped_weighted_binds.is_empty():
  status="BLOCKED_UNMAPPED_WEIGHTED_BIND"
 var fraction:=0.0 if total_weight_mass<=0.000001 else unmapped_weight_mass/total_weight_mass
 return {"available":available_skin_meshes>0,"available_skin_mesh_count":available_skin_meshes,"unavailable_skin_mesh_paths":unavailable_mesh_paths,"target_weighted_bind_count":weighted_bind_count,"mapped_weighted_bind_count":mapped_weighted_bind_count,"unmapped_weighted_bind_count":unmapped_weighted_binds.size(),"unresolved_target_bind_count":unresolved_bind_count,"unmapped_weighted_binds":unmapped_weighted_binds,"total_weight_mass":total_weight_mass,"unmapped_weight_mass":unmapped_weight_mass,"unmapped_weight_mass_fraction":fraction,"unmapped_weight_mass_percent":fraction*100.0,"status":status,"interpretation":"Every target Skin bind that influences at least one vertex must map to a source bone. Unused binds do not block this coverage check. WEIGHTED_BINDS_MAPPED_REQUIRES_REST_BIND_VALIDATION is not a rebind approval."}
func _skin_weight_inventory(mesh:Mesh,skin:Skin,skeleton:Skeleton3D)->Dictionary:
 if skin==null:
  return {"available":false,"reason":"Skin resource missing","surface_count":mesh.get_surface_count()}
 var bind_count:=skin.get_bind_count()
 var bind_records:Array=[]
 var bind_resolved:Array[bool]=[]
 var bind_stats:Array=[]
 for bind_index in bind_count:
  var bind_bone_index:=skin.get_bind_bone(bind_index)
  var bind_name:=str(skin.get_bind_name(bind_index))
  var resolved_index:=-1
  if bind_name!="":
   resolved_index=skeleton.find_bone(StringName(bind_name))
  elif bind_bone_index>=0 and bind_bone_index<skeleton.get_bone_count():
   resolved_index=bind_bone_index
  var resolved_name:=""
  if resolved_index>=0:
   resolved_name=str(skeleton.get_bone_name(resolved_index))
  var bind_pose:=skin.get_bind_pose(bind_index)
  bind_records.append({"bind_index":bind_index,"bind_bone_index":bind_bone_index,"bind_name":bind_name,"resolved_skeleton_bone_index":resolved_index,"resolved_skeleton_bone_name":resolved_name,"resolves_to_skeleton_bone":resolved_index>=0,"bind_pose_origin":_vec(bind_pose.origin),"bind_pose_basis_determinant":bind_pose.basis.determinant(),"bind_pose_transform":_transform(bind_pose)})
  bind_resolved.append(resolved_index>=0)
  bind_stats.append({"bind_index":bind_index,"weighted_vertex_count":0,"nonzero_influence_count":0,"total_weight":0.0})
 var surfaces:Array=[]
 var total_vertices:=0
 var total_weighted_vertices:=0
 var vertices_without_weights:=0
 var total_nonzero_influences:=0
 var invalid_bone_index_count:=0
 var unresolved_bound_influence_count:=0
 var invalid_weight_value_count:=0
 var non_normalized_weight_sum_vertex_count:=0
 var weight_sum_min:float=INF
 var weight_sum_max:float=0.0
 var weight_sum_total:float=0.0
 var max_influences_per_vertex:=0
 var has_any_skin_arrays:=false
 for surface_index in mesh.get_surface_count():
  var format:int=mesh.surface_get_format(surface_index)
  var has_bones:bool=(format & Mesh.ARRAY_FORMAT_BONES)!=0
  var has_weights:bool=(format & Mesh.ARRAY_FORMAT_WEIGHTS)!=0
  var influences_per_vertex:int=8 if (format & Mesh.ARRAY_FLAG_USE_8_BONE_WEIGHTS)!=0 else 4
  var arrays:Array=mesh.surface_get_arrays(surface_index)
  var vertices:Variant=arrays[Mesh.ARRAY_VERTEX] if arrays.size()>Mesh.ARRAY_VERTEX else null
  var vertex_count:int=vertices.size() if vertices is PackedVector3Array else 0
  var bone_values:Variant=arrays[Mesh.ARRAY_BONES] if arrays.size()>Mesh.ARRAY_BONES else null
  var weight_values:Variant=arrays[Mesh.ARRAY_WEIGHTS] if arrays.size()>Mesh.ARRAY_WEIGHTS else null
  var bone_array_size:int=0 if bone_values==null else bone_values.size()
  var weight_array_size:int=0 if weight_values==null else weight_values.size()
  var expected_array_size:int=vertex_count*influences_per_vertex
  var arrays_match:bool=has_bones and has_weights and bone_array_size==expected_array_size and weight_array_size==expected_array_size
  var surface_weighted_vertices:int=0
  var surface_influences:int=0
  var surface_invalid_indices:int=0
  var surface_unresolved_binds:int=0
  var surface_invalid_weights:int=0
  if has_bones or has_weights:
   has_any_skin_arrays=true
  var safe_slots:int=mini(bone_array_size,weight_array_size)
  for vertex_index in vertex_count:
   var vertex_weight_sum:float=0.0
   var vertex_influences:int=0
   var vertex_bind_seen:Dictionary={}
   for slot in influences_per_vertex:
    var offset:int=vertex_index*influences_per_vertex+slot
    if offset>=safe_slots:
     continue
    var weight:float=float(weight_values[offset])
    if not is_finite(weight) or weight < -0.000001 or weight > 1.000001:
     invalid_weight_value_count+=1
     surface_invalid_weights+=1
     continue
    if weight<=0.000001:
     continue
    vertex_weight_sum+=weight
    vertex_influences+=1
    total_nonzero_influences+=1
    surface_influences+=1
    var raw_bone:float=float(bone_values[offset])
    var bone_index:int=int(round(raw_bone))
    if abs(raw_bone-float(bone_index))>0.0001 or bone_index<0 or bone_index>=bind_count:
     invalid_bone_index_count+=1
     surface_invalid_indices+=1
     continue
    if not bind_resolved[bone_index]:
     unresolved_bound_influence_count+=1
     surface_unresolved_binds+=1
    var stat:Dictionary=bind_stats[bone_index]
    stat.nonzero_influence_count=int(stat.nonzero_influence_count)+1
    stat.total_weight=float(stat.total_weight)+weight
    if not vertex_bind_seen.has(bone_index):
     stat.weighted_vertex_count=int(stat.weighted_vertex_count)+1
     vertex_bind_seen[bone_index]=true
    bind_stats[bone_index]=stat
   if vertex_influences>0:
    surface_weighted_vertices+=1
    total_weighted_vertices+=1
    weight_sum_min=min(weight_sum_min,vertex_weight_sum)
    weight_sum_max=max(weight_sum_max,vertex_weight_sum)
    weight_sum_total+=vertex_weight_sum
    if abs(vertex_weight_sum-1.0)>0.02:
     non_normalized_weight_sum_vertex_count+=1
   else:
    vertices_without_weights+=1
   max_influences_per_vertex=max(max_influences_per_vertex,vertex_influences)
  total_vertices+=vertex_count
  surfaces.append({"surface_index":surface_index,"vertex_count":vertex_count,"has_bone_indices":has_bones,"has_bone_weights":has_weights,"influences_per_vertex":influences_per_vertex,"bone_array_size":bone_array_size,"weight_array_size":weight_array_size,"expected_array_size":expected_array_size,"array_lengths_match":arrays_match,"weighted_vertex_count":surface_weighted_vertices,"nonzero_influence_count":surface_influences,"invalid_bone_index_count":surface_invalid_indices,"unresolved_bound_influence_count":surface_unresolved_binds,"invalid_weight_value_count":surface_invalid_weights})
 var bindings_with_usage:Array=[]
 var unused_bindings:Array=[]
 var unresolved_bindings:Array=[]
 for bind_index in bind_count:
  var record:Dictionary=bind_records[bind_index]
  var stat:Dictionary=bind_stats[bind_index]
  record["weighted_vertex_count"]=stat.weighted_vertex_count
  record["nonzero_influence_count"]=stat.nonzero_influence_count
  record["total_weight"]=stat.total_weight
  bindings_with_usage.append(record)
  if int(stat.weighted_vertex_count)==0:
   unused_bindings.append(bind_index)
  if not bool(record.resolves_to_skeleton_bone):
   unresolved_bindings.append(bind_index)
 var invalid_surface_arrays:=0
 for surface in surfaces:
  if not surface.array_lengths_match:
   invalid_surface_arrays+=1
 return {"available":true,"surface_count":mesh.get_surface_count(),"skin_bind_count":bind_count,"skin_bindings":bindings_with_usage,"used_skin_bind_count":bind_count-unused_bindings.size(),"unused_skin_bind_indices":unused_bindings,"unresolved_skin_bind_indices":unresolved_bindings,"surface_skin_arrays_present":has_any_skin_arrays,"surfaces":surfaces,"total_vertex_count":total_vertices,"weighted_vertex_count":total_weighted_vertices,"vertices_without_nonzero_weights":vertices_without_weights,"nonzero_influence_count":total_nonzero_influences,"max_influences_per_vertex":max_influences_per_vertex,"weight_sum_min":0.0 if total_weighted_vertices==0 else weight_sum_min,"weight_sum_max":weight_sum_max,"weight_sum_average":0.0 if total_weighted_vertices==0 else weight_sum_total/float(total_weighted_vertices),"vertices_with_weight_sum_outside_0_98_to_1_02":non_normalized_weight_sum_vertex_count,"invalid_bone_index_count":invalid_bone_index_count,"unresolved_bound_influence_count":unresolved_bound_influence_count,"invalid_weight_value_count":invalid_weight_value_count,"surface_array_length_mismatch_count":invalid_surface_arrays,"interpretation":"Read-only inventory of existing surface bone/weight arrays and Skin bind table; no vertex, bind pose, or weight data is changed."}
func _parent_match_count(pairs:Array)->int:
 var n:=0
 for p in pairs:
  if p.parent_name_matches: n+=1
 return n
func _rest_segment_metrics(pairs:Array,source_index:Dictionary,target_index:Dictionary,ss:Skeleton3D,ts:Skeleton3D,source_to_target:Dictionary)->Dictionary:
 var segments:Array=[]; var ratios:Array[float]=[]
 for pair in pairs:
  var source_name:=str(pair.animstack_bone)
  var si:=int(source_index[source_name]); var source_parent:=ss.get_bone_parent(si)
  if source_parent < 0: continue
  var source_parent_name:=str(ss.get_bone_name(source_parent))
  if not source_to_target.has(source_parent_name): continue
  var target_name:=str(pair.meshy_bone); var target_parent_name:=str(source_to_target[source_parent_name])
  if not target_index.has(target_name) or not target_index.has(target_parent_name): continue
  var source_length:=ss.get_bone_global_rest(si).origin.distance_to(ss.get_bone_global_rest(source_parent).origin)
  var target_length:=ts.get_bone_global_rest(int(target_index[target_name])).origin.distance_to(ts.get_bone_global_rest(int(target_index[target_parent_name])).origin)
  if source_length <= 0.000001 or target_length <= 0.000001: continue
  var ratio:=target_length/source_length
  ratios.append(ratio)
  segments.append({"animstack_bone":source_name,"meshy_bone":target_name,"source_parent":source_parent_name,"target_parent":target_parent_name,"source_length":source_length,"target_length":target_length,"target_to_source_scale_ratio":ratio})
 ratios.sort()
 var median:=0.0
 if ratios.size()>0:
  var mid:=int(ratios.size()/2)
  median=ratios[mid] if ratios.size()%2==1 else (ratios[mid-1]+ratios[mid])/2.0
 var deviations:Array=[]
 if median>0.0:
  for ratio in ratios: deviations.append(abs(ratio/median-1.0))
 deviations.sort()
 var max_deviation:=0.0
 if deviations.size()>0: max_deviation=float(deviations[deviations.size()-1])
 return {"method":"Euclidean distance between mapped global rest origins; only directly mapped parent-child pairs; no axis assumptions","segment_count":segments.size(),"median_target_to_source_scale_ratio":median,"max_relative_deviation_from_median":max_deviation,"segments":segments}
func _landmark_alignment_metrics(pairs:Array,source_index:Dictionary,target_index:Dictionary,ss:Skeleton3D,ts:Skeleton3D,source_track_counts:Dictionary)->Dictionary:
 var source_anchor:="pelvis"; var source_head:="head"; var target_anchor:="Hips"; var target_head:="Head"
 if not source_index.has(source_anchor) or not source_index.has(source_head) or not target_index.has(target_anchor) or not target_index.has(target_head):
  return {"available":false,"reason":"pelvis/head landmarks missing"}
 var source_a:=ss.get_bone_global_rest(int(source_index[source_anchor])).origin
 var source_h:=ss.get_bone_global_rest(int(source_index[source_head])).origin
 var target_a:=ts.get_bone_global_rest(int(target_index[target_anchor])).origin
 var target_h:=ts.get_bone_global_rest(int(target_index[target_head])).origin
 var source_height:=source_a.distance_to(source_h); var target_height:=target_a.distance_to(target_h)
 if source_height<=0.000001 or target_height<=0.000001:
  return {"available":false,"reason":"invalid landmark distance"}
 var scale:=target_height/source_height
 var translation:=target_a-source_a*scale
 var current:Array=[]
 for pair in pairs:
  var sn:=str(pair.animstack_bone); var tn:=str(pair.meshy_bone)
  if source_index.has(sn) and target_index.has(tn):
   current.append(_landmark_pair(sn,tn,source_index,target_index,ss,ts,scale,translation,source_track_counts))
 var source_spine_names:Array[String]=["spine_01","spine_02","spine_03","spine_04","spine_05"]
 var target_spine_names:Array[String]=["Spine02","Spine01","Spine"]
 var available_spine_names:Array[String]=[]
 var available_spine_track_count:=0
 var available_animated_spine_bones:=0
 for sn in source_spine_names:
  if source_index.has(sn):
   available_spine_names.append(sn)
   var track_count:=int(source_track_counts.get(sn,0))
   available_spine_track_count+=track_count
   if track_count>0: available_animated_spine_bones+=1
 var spine_candidates:Array=[]
 var best_track_preserving:Dictionary={}
 var best_position_fit:Dictionary={}
 for i in range(available_spine_names.size()-2):
  for j in range(i+1,available_spine_names.size()-1):
   for k in range(j+1,available_spine_names.size()):
    var selected:Array[String]=[available_spine_names[i],available_spine_names[j],available_spine_names[k]]
    var residual_items:Array=[]
    var mapping_items:Array=[]
    var squared_error:=0.0
    var selected_track_count:=0
    var selected_animated_bones:=0
    var valid:=true
    for target_i in range(target_spine_names.size()):
     var sn:=selected[target_i]; var tn:=target_spine_names[target_i]
     if not target_index.has(tn):
      valid=false
      break
     var item:=_landmark_pair(sn,tn,source_index,target_index,ss,ts,scale,translation,source_track_counts)
     residual_items.append(item)
     mapping_items.append({"animstack_bone":sn,"meshy_bone":tn})
     squared_error+=float(item.residual_distance)*float(item.residual_distance)
     selected_track_count+=int(item.source_track_count)
     if int(item.source_track_count)>0: selected_animated_bones+=1
    if not valid: continue
    var rms_error:=sqrt(squared_error/float(target_spine_names.size()))
    var candidate:Dictionary={"mapping":mapping_items,"residuals":residual_items,"source_track_count":selected_track_count,"animated_bone_count":selected_animated_bones,"rms_residual":rms_error,"preserves_all_available_tracks":selected_track_count==available_spine_track_count}
    spine_candidates.append(candidate)
    if best_track_preserving.is_empty() or selected_track_count>int(best_track_preserving.source_track_count) or (selected_track_count==int(best_track_preserving.source_track_count) and rms_error<float(best_track_preserving.rms_residual)):
     best_track_preserving=candidate
    if best_position_fit.is_empty() or rms_error<float(best_position_fit.rms_residual):
     best_position_fit=candidate
 var candidate_mapping_residuals:Array=[]
 if not best_track_preserving.is_empty():
  for pair in pairs:
   var sn:=str(pair.animstack_bone); var tn:=str(pair.meshy_bone)
   if source_spine_names.has(sn): continue
   if source_index.has(sn) and target_index.has(tn):
    candidate_mapping_residuals.append(_landmark_pair(sn,tn,source_index,target_index,ss,ts,scale,translation,source_track_counts))
  candidate_mapping_residuals.append_array(best_track_preserving.residuals)
 var current_spine:Array=[]; var candidate_spine:Array=[]
 for item in current:
  if str(item.animstack_bone).begins_with("spine_"): current_spine.append(item)
 if not best_track_preserving.is_empty():
  candidate_spine=best_track_preserving.residuals
 return {"available":true,"method":"uniform scale from pelvis-to-head rest distance; translation aligns pelvis; 3D rest-position residual only; no rotations, skin weights or mesh deformation evaluated","estimated_target_to_source_scale":scale,"current_mapping_pairs":current,"candidate_spine_mapping":[] if best_track_preserving.is_empty() else best_track_preserving.mapping,"candidate_spine_residuals":candidate_spine,"current_spine_residuals":current_spine,"candidate_mapping_residuals":candidate_mapping_residuals,"candidate_selection_method":"maximize mapped source spine animation-track count; tie-break by lowest positional RMS residual","available_animated_spine_bones":available_animated_spine_bones,"available_spine_track_count":available_spine_track_count,"candidate_track_coverage":{"animated_bone_count":0 if best_track_preserving.is_empty() else best_track_preserving.animated_bone_count,"source_track_count":0 if best_track_preserving.is_empty() else best_track_preserving.source_track_count,"preserves_all_available_tracks":false if best_track_preserving.is_empty() else best_track_preserving.preserves_all_available_tracks},"spine_mapping_candidates":spine_candidates,"best_position_fit_spine_mapping":[] if best_position_fit.is_empty() else best_position_fit.mapping,"best_position_fit_spine_residuals":[] if best_position_fit.is_empty() else best_position_fit.residuals,"best_position_fit_track_coverage":{"animated_bone_count":0 if best_position_fit.is_empty() else best_position_fit.animated_bone_count,"source_track_count":0 if best_position_fit.is_empty() else best_position_fit.source_track_count}}
func _landmark_pair(source_name:String,target_name:String,source_index:Dictionary,target_index:Dictionary,ss:Skeleton3D,ts:Skeleton3D,scale:float,translation:Vector3,source_track_counts:Dictionary)->Dictionary:
 var source_pos:=ss.get_bone_global_rest(int(source_index[source_name])).origin
 var target_pos:=ts.get_bone_global_rest(int(target_index[target_name])).origin
 var predicted:=source_pos*scale+translation
 var delta:=target_pos-predicted
 return {"animstack_bone":source_name,"meshy_bone":target_name,"source_track_count":int(source_track_counts.get(source_name,0)),"predicted_target_origin":_vec(predicted),"actual_target_origin":_vec(target_pos),"residual_vector":_vec(delta),"residual_distance":delta.length()}
func _vec(v:Vector3)->Array: return [v.x,v.y,v.z]
func _transform(t:Transform3D)->Dictionary: return {"basis_x":_vec(t.basis.x),"basis_y":_vec(t.basis.y),"basis_z":_vec(t.basis.z),"origin":_vec(t.origin),"determinant":t.basis.determinant()}
func _write(path:String,data:Dictionary)->void:
 var f:=FileAccess.open(path,FileAccess.WRITE)
 if f: f.store_string(JSON.stringify(data,"  "))
func _fail(a:Dictionary,msg:String)->void:
 push_error(msg); _write(str(a.get("report","out/audit.json")),{"verdict":"FAIL","error":msg}); quit(1)
